import hashlib
import json
import unittest
from types import SimpleNamespace

import pocket
from discovery import HOSTS


class SaveMetadata(unittest.TestCase):
    source = 'https://page.example/watch?id=42&lang=en'
    media = 'https://cdn.example/media.mp4?token=private'

    def item(self,page,suffix=''):
        # These are the two userscript digests. The video digest includes
        # its separator even when the selected file has no discriminator.
        web = hashlib.sha256((page+'\n'+suffix).encode()).hexdigest()
        digest = hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
        info = dict(id='web'+web[:61],sourceId='src'+digest,sourcePage=page,
                    title='A sample',description='Description',author='Author',published='2024-02-29',
                    tags=['example'],duration='PT1M',heights=[720,1080],views=0)
        return dict(info=info,best=dict(url=self.media,height=1080,ext='mp4'))

    def submit(self,item,export=False):
        cfg = pocket.settings(dict(minimum=720,parallel=1,kib=0,metadata=True,exportSource=export))
        job = pocket.validate(item,cfg,reviewed=True)
        job.update(savedAt=100,filename='Sample.mp4',occurrence='0'*16,elapsedMs=1250,received=400)
        return job

    def test_default_and_explicit_output_with_exact_page_identity(self):
        for page in (self.source,'https://page.example/watch?lang=en&id=42',
                     'https://page.example/watch?id=43&lang=en',
                     'https://page.example/abc12/video/sample+video+title'):
            item = self.item(page)
            for opt_in in (True,False):
                with self.subTest(page=page,export=opt_in):
                    job = self.submit(item,opt_in)
                    measured = dict(height=720,width=1280,bytes=400,codec_name='h264',avg_frame_rate='30/1',
                                    durationSeconds=1.5,container='mov,mp4',private=self.media)
                    details = pocket.save_details(job,measured)
                    self.assertEqual(details['sourceId'],item['info']['sourceId'])
                    self.assertEqual(details['sourcePage'],page)
                    self.assertEqual((details['selectedHeight'],details['measuredHeight']),(1080,720))
                    self.assertEqual(details['elapsedMs'],1250)
                    self.assertEqual(details,pocket.restored_details(details,job['id'],100))
                    doc = json.loads(pocket.sidecar(job,measured))
                    self.assertEqual(doc.get('sourcePage'),page if opt_in else None)
                    self.assertEqual(doc['sourceId'],details['sourceId'])
                    self.assertEqual(doc['published'],'2024-02-29')
                    self.assertEqual((doc['tags'],doc['views'],doc['heights']),(['example'],0,[720,1080]))
                    self.assertEqual(doc['measured'],{k:v for k,v in measured.items() if k!='private'})
                    self.assertNotIn('occurrence',doc)
                    self.assertNotIn('ticket',doc)

    def test_unsafe_locators_omitted_as_a_whole(self):
        for page in ('https://user:pw@page.example/watch?id=42','https://page.example/watch?id=42&token=bad',
                     'https://page.example/watch?id=42&unknown=12','https://page.example/watch?id=bad',
                     'https://page.example/watch?id=42&id=43','https://page.example/watch.m3u8?id=42',
                     'https://page.example/token/path','https://page.example/protected.key',
                     'https://page.example/watch/%74oken','https://page.example/'+('a'*64),
                     'https://page.example/watch?%69d=42'):
            with self.subTest(page=page):
                job = self.submit(self.item(page),True)
                self.assertNotIn('sourcePage',job['info'])
                details = pocket.save_details(job,dict(height=1080))
                doc = json.loads(pocket.sidecar(job,dict(height=1080)))
                self.assertNotIn(page,json.dumps([details,doc]))
                self.assertTrue(details['sourceWithheld'])
                self.assertNotIn('sourceWithheld',doc)
                self.assertEqual(doc['sourceId'],self.item(page)['info']['sourceId'])
                self.assertTrue(details['multiple'])
                private = self.item(page)
                del private['info']['sourcePage']
                self.assertEqual(pocket.save_details(self.submit(private),{})['sourceId'],details['sourceId'])

    def test_extensionless_media_and_withheld_short_id_never_reopen(self):
        item = self.item('https://media.example/serve')
        item['best']['url'] = item['info']['sourcePage']+'?signature=private'
        details = pocket.save_details(self.submit(item,True),dict(height=720))
        self.assertTrue(details['sourceWithheld'])
        self.assertNotIn('sourcePage',details)
        item['info'] = dict(id='a',sourceWithheld=True,title='Example')
        details = pocket.save_details(self.submit(item),dict(height=720))
        self.assertTrue(pocket.restored_details(details,'a',100)['sourceWithheld'])
        self.assertNotIn('sourceId',details)

    def test_verified_portrait_keeps_pixel_height_separate(self):
        job = self.submit(self.item(self.source))
        job.update(hls=SimpleNamespace(manifests=()),height=720)
        measured = dict(width=720,height=1280)
        details = pocket.save_details(job,measured)
        self.assertEqual(details['measuredHeight'],1280)
        self.assertEqual(details['verifiedQuality'],720)
        self.assertEqual(pocket.restored_details(details,job['id'],100)['verifiedQuality'],720)
        self.assertNotIn('verifiedQuality',pocket.restored_details(dict(details,verifiedQuality=2160),job['id'],100))
        job['hls'] = None
        self.assertEqual(pocket.verified_quality(job,measured),1280)

    def test_binding_and_ambiguous_saved_discriminators(self):
        item = self.item(self.source,self.media)
        item['info']['multiple'] = True
        details = pocket.save_details(self.submit(item),dict(height=720))
        self.assertEqual(details['sourcePage'],self.source)
        restored = pocket.restored_details(details,item['info']['id'],100)
        self.assertEqual(restored['sourceId'],details['sourceId'])
        self.assertTrue(restored['multiple'])
        self.assertNotIn('sourcePage',restored)
        other = self.item(self.source.replace('42','43'))['info']
        item['info'].update(sourcePage=other['sourcePage'],sourceId=other['sourceId'])
        self.assertNotIn('sourceId',self.submit(item)['info'])
        item = self.item(self.source)
        item['info']['sourceId'] = other['sourceId']
        self.assertNotIn('sourceId',self.submit(item)['info'])
        self.assertIsNone(pocket.restored_details(details,'different',100))
        self.assertIsNone(pocket.restored_details(details,item['info']['id'],101))

    def test_reviewed_same_origin_legacy_redirect(self):
        page = f'https://{HOSTS["sb"]}/a/video/example'
        item = self.item(page)
        info = item['info']
        info.update(id='a',originalPage=f'https://{HOSTS["sb"]}/a/video/')
        details = pocket.save_details(self.submit(item),dict(height=720))
        self.assertEqual(details['originalPage'],info['originalPage'])
        tags=pocket.embedding_tags(self.submit(item,True),dict(height=720),'detailed',True)
        embedded=json.loads(tags[pocket.STRUCTURED_TAG])
        self.assertEqual(embedded['sourcePage'],page)
        self.assertEqual(embedded['originalPage'],info['originalPage'])
        for original in (f'https://{HOSTS["sb"]}/b/video/','https://other.example/a/video/',
                         f'https://{HOSTS["sb"]}/a/video/?token=bad'):
            info['originalPage'] = original
            doc = json.loads(pocket.sidecar(self.submit(item,True),dict(height=720)))
            self.assertNotIn('originalPage',doc)
            self.assertNotIn('sourcePage',doc)

    def test_reproject_arbitrary_state_at_output(self):
        job = self.submit(self.item(self.source))
        job['info'].update(title='Authorization: Bearer private',author={'nested':'private'},
                           description=self.media,unexpected='private',tags=[self.media,'safe'],
                           categories=[{'url':self.media}],published='2025-02-31',
                           views=True,playlist='https://page.example',heights=[self.media])
        job['info']['sourcePage'] = 'https://unrelated.example/path'
        doc = json.loads(pocket.sidecar(job,dict(height=720,codec_name=self.media,opaque='private')))
        for field in ('title','author','description','unexpected','categories','views','playlist',
                      'heights','published','sourcePage','sourceId'):
            self.assertNotIn(field,doc)
        self.assertEqual(doc['tags'],['safe'])
        self.assertEqual(doc['measured'],dict(height=720))
        self.assertNotIn('private',json.dumps(doc))
        self.assertNotIn('private',json.dumps(pocket.save_details(job,dict(height=720))))
        tags=pocket.embedding_tags(job,dict(height=720),'detailed',True)
        embedded=json.loads(tags[pocket.STRUCTURED_TAG])
        for field in ('title','author','description','unexpected','categories','views','playlist',
                      'heights','published','sourcePage','sourceId','occurrence','ticket'):
            self.assertNotIn(field,embedded)
        self.assertEqual(embedded['tags'],['safe'])
        self.assertNotIn('private',json.dumps(tags))

        for title in ('Title '+self.media,'{"cookie":"private"}','["private"]'):
            item = self.item(self.source)
            item['info']['title'] = title
            self.assertEqual(self.submit(item)['title'],'Video')
        for title,expected in (('x'*501,'x'*500),('Concert {live}','Concert {live}'),('[Final] Show','[Final] Show')):
            item = self.item(self.source)
            item['info']['title'] = title
            self.assertEqual(self.submit(item)['title'],expected)

    def test_legacy_export_fields_and_measured_types(self):
        item = self.item(self.source)
        info = item['info']
        info.update(site='page.example',headline='Example headline',duration='PT1M2.4S',
                    license='https://creativecommons.org/licenses/by/4.0/',genre='Dance',
                    language='en-GB',playlist='Playlist',likes=1,comments=0,
                    categories=['Category'],published='2024-02-29T12:34:56.123+01:30')
        doc = json.loads(pocket.sidecar(self.submit(item),dict(bytes=12)))
        for key in ('id','title','site','headline','description','author','published','duration','tags',
                    'genre','language','license','views','heights','likes','comments','categories','playlist'):
            self.assertEqual(doc[key],info[key],key)
        self.assertEqual(doc['savedUTC'],'1970-01-01T00:01:40+00:00')

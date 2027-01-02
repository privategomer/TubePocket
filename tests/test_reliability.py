import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import pocket
from discovery import HOSTS
from hls import Problem

PAGE=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=abc123'
OLD='https://cdn.example.org/old.mp4?expires=1700000000'
NEW='https://cdn.example.org/new.mp4'


def row(page=PAGE, url=OLD, height=1080, fixed=False):
    key=hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
    return dict(info=dict(id='web'+key,title='Example',sourcePage=page,sourceId='src'+key),
                best=dict(height=height,url=url,ext='mp4'),editedTags=['edited'],fixedQuality=fixed)


class Reliability(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.q=pocket.Queue(self.root,clock=lambda:1700000001,browser=lambda:False)
        self.q.action(dict(op='settings',rights=True,metadata=False,embeddingMode='off',parallel=1))
        self.q.paused=True

    def submit(self,*rows):
        return self.q.action(dict(op='submit',version=3,approved=True,destination=str(self.root),rows=list(rows)))

    def test_numeric_playlist_context_only_for_public_members(self):
        member=PAGE+'&pkey=123'
        self.assertTrue(pocket.session_video(member))
        self.assertIsNone(pocket.source_address(member))
        for value in (member+'#x',member+'&token=x',PAGE+'&pkey=private',
                      member.replace(HOSTS['ph'],'example.org'),PAGE+'&pkey=1&pkey=2'):
            self.assertFalse(pocket.session_video(value))

    def test_public_numeric_slug_and_gone_page(self):
        page=f'https://{HOSTS["xh"]}/videos/a-long-synthetic-title-with-a-legacy-id-12345678'
        self.assertIsNotNone(pocket.source_address(page))
        for unsafe in (page+'?token=test',page.replace('a-long','token-long'),
                       page.replace(HOSTS['xh'],'example.org'),page.replace('12345678','abc')):
            self.assertIsNone(pocket.source_address(unsafe))
        with patch.object(pocket.discovery,'read',side_effect=Problem('Gone',status=410)):
            with self.assertRaises(Problem) as failed:
                self.q.discover(None,page)
        self.assertEqual(failed.exception.issue,dict(status=410,stage='page',sourcePageFailed=True))

    def test_limits(self):
        self.assertEqual(self.q.config['maxReview'],250)
        for invalid in (True,0,-1,2.2,'398',None):
            with self.assertRaisesRegex(Problem,'maxReview'):
                self.q.action(dict(op='settings',maxReview=invalid))
        for count in (249,250,251,398,601):
            rows=[row('https://example.org/video/'+str(n)) for n in range(count)]
            if count>250:
                with self.assertRaisesRegex(Problem,f'{count}.*250.*Settings'):
                    self.submit(*rows)
                self.q.action(dict(op='settings',maxReview=count))
            self.assertEqual(len(self.submit(*rows)['added']),count)
            self.assertEqual(len(self.q.action(dict(op='compareNames',names=[['x']]*count))['matches']),count)
            self.q.waiting.clear()
            self.q.action(dict(op='settings',maxReview=250))

    def test_saved_preferences_survive_restart_without_approval(self):
        prefs=self.root/'settings.json'
        self.q=pocket.Queue(self.root,prefs=prefs,browser=lambda:False)
        self.q.action(dict(op='settings',rights=True))
        self.q.action(dict(op='pause',paused=True))
        page=f'https://{HOSTS["xh"]}/videos/synthetic-example-xh12345'
        item=row(page=page,height=720,fixed=True)
        item.update(fixedAudio=False,playlistMeta=dict(title='Collection',tags=['Space']))
        key=item['info']['id']
        ticket,=self.submit(item)['added']
        doc=json.loads(self.q.session_path.read_text())
        saved,=doc['choices']
        self.assertEqual(saved['fixedQuality'],True)
        self.assertEqual(saved['playlistMeta'],item['playlistMeta'])
        self.assertEqual(saved['editedTags'],['edited'])
        for private in (ticket,item['best']['url'],'choice','thumbnail'):
            self.assertNotIn(private,json.dumps(saved))
        legacy={'id':'old','height':1080,'title':'Old'}
        doc['choices'].append(legacy)
        pocket.save_json(self.q.session_path,doc)
        again=pocket.Queue(self.root,prefs=prefs,browser=lambda:False)
        for _ in range(2):
            status=again.action(dict(op='status'))
            self.assertEqual(status['pendingPreferences'],{key:dict(fixedQuality=True,playlistMeta=item['playlistMeta'])})
            self.assertEqual(status['pendingTags'][key],['edited'])
            self.assertEqual(status['pendingSources'][key]['sourcePage'],page)
            self.assertIn(dict(id='old',height=1080),status['pending'])
            self.assertFalse(status['jobs'] or again.receipts or again.choices)
            again.checkpoint()
            again=pocket.Queue(self.root,prefs=prefs,browser=lambda:False)
        current=again.action(dict(op='status'))
        again.action(dict(op='clearPending',pending=current['pending'],revision=current['pendingRevision']))
        self.assertEqual(again.pending_preferences,{})

    def test_verification_failure_rediscovery_is_bounded_and_uses_different_file(self):
        self.submit(dict(row(url=NEW,fixed=True),fixedAudio=False))
        self.q.fetch=lambda job,path,pacer:path.write_bytes(b'invalid video')
        updated=NEW+'?new'
        result=dict(files=[dict(url=url,height=1080,ext='mp4') for url in (NEW,updated)],streams=[])
        job=self.q.waiting.popleft()
        self.q.active[job['id']]=job
        error=Problem('FFprobe could not verify this file',reason='verification_failed')
        with patch.object(self.q,'discover',return_value=result) as discover,patch.object(pocket,'review_direct') as probe, \
             patch.object(pocket.random,'uniform',return_value=0),patch.object(pocket,'verify',side_effect=error) as verify:
            self.q.run(job)
        self.assertEqual(verify.call_count,2)
        self.assertEqual(discover.call_count,2)
        self.assertEqual(probe.call_args.args[1],updated)
        self.assertEqual(self.q.summary(job)['directFailure']['stage'],'verification')
        self.assertFalse(self.q.records or list(self.root.glob('*.mp4')))

    def test_direct_review_failed_media_and_recovery_page_stages(self):
        with patch.object(pocket,'review_direct',side_effect=Problem('HTTP 404',status=404)):
            with self.assertRaises(Problem) as failure:
                self.q.action(dict(op='reviewDirect',version=3,approved=True,id='example',url=NEW))
        self.assertEqual((failure.exception.issue['stage'],failure.exception.issue['status']),('media',404))
        self.submit(row())
        with patch.object(pocket.discovery,'read',side_effect=Problem('Missing public page',status=404)):
            job=self.run_job()
        report=self.q.summary(job)['directFailure']
        self.assertEqual(report,dict(stage='page',status=404,reason='http_error'))
        pocket.log_entry(dict(event='transfer_direct',**report),0)
        self.submit(row(url=NEW))
        def gone(job,path,pacer):
            job['httpStatus']=410
            raise Problem('Gone',status=410)
        self.q.fetch=gone
        with patch.object(self.q,'discover',side_effect=pocket.Denied('Source list denied',stage='source_list',status=403)):
            job=self.run_job()
        self.assertEqual(self.q.summary(job)['directFailure'],dict(stage='source_list',status=403,reason='denied'))

    def test_sanitized_independent_metadata(self):
        item=row()
        info=item['info']
        info.update(author='Artist',uploader='Channel',published='1990-06-02',
                    uploaded='2020-03-01',thumbnail='https://cdn.example.org/poster.jpg')
        job=pocket.validate(item,self.q.config,reviewed=True)
        for record in (job['info'],pocket.save_details(job,{}),json.loads(pocket.sidecar(job,{})),
                       json.loads(pocket.embedding_tags(job,{},'detailed',False)[pocket.STRUCTURED_TAG])):
            self.assertEqual({k:record[k] for k in ('author','uploader','published','uploaded')},
                             {k:info[k] for k in ('author','uploader','published','uploaded')})
            self.assertNotIn('thumbnail',record)
        self.assertEqual(pocket.page_metadata(dict(uploaded='2000-02-29',published='1900-02-29',
            author='https://cdn.example.org/secret',uploader='Channel')),dict(uploaded='2000-02-29',uploader='Channel'))

    def test_direct_failure_can_replace_same_resolution_and_excludes_failed_direct(self):
        from test_hls import FakeHTTPS
        direct=NEW+'?token=private'
        stream='https://cdn.example.org/new.m3u8'
        part='https://cdn.example.org/video.ts'
        manifest=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nvideo.ts\n#EXT-X-ENDLIST\n'
        for alt_height in (720,1080):
            with self.subTest(alt_height=alt_height):
                item=dict(row(url=direct,fixed=True),fixedAudio=False)
                job_id=item['info']['id']
                ticket,=self.submit(item)['added']
                location=self.q.waiting[0]['location']
                def transfer(job,path,pacer):
                    raise Problem('Direct host temporarily unavailable',status=503)
                self.q.fetch=transfer
                result=dict(files=[dict(url=direct,height=1080,ext='mp4')],
                            streams=[dict(url=stream,height=alt_height)])
                net=FakeHTTPS({stream:manifest,part:b'video'})
                with patch.object(self.q,'discover',return_value=result) as discover, \
                     patch.object(pocket,'DirectConnection',net),patch.object(pocket.hls,'verify'), \
                     patch.object(pocket.hls,'assemble',side_effect=lambda job,path,*a:path.write_bytes(b'verified')):
                    job=self.run_job()
                self.assertEqual(discover.call_count,1 if alt_height==1080 else 4)
                self.assertIs(job['location'],location)
                self.assertEqual(job['ticket'],ticket)
                self.assertEqual(job['height'],1080)
                self.assertEqual(job['info']['tags'],['edited'])
                self.assertEqual(bool(job.get('filename')),alt_height==1080,job['state'])
                if alt_height==1080:
                    self.assertEqual(len(self.q.records[job_id]),1)
                    self.assertEqual(len(self.q.history),1)
                    self.assertTrue(job['hls'])
                else:
                    self.assertFalse(self.q.records)
                    hold, = self.q.action(dict(op='status'))['providerHolds']
                    self.assertTrue(hold['manual'])
                    self.q.action(dict(op='resumeSite',site=hold['site'],revision=hold['revision']))
                    self.q.action(dict(op='cancel',id=job_id,ticket=ticket))

    def test_fixed_audio_validation(self):
        for flag in ('false',0,None,True):
            with self.subTest(flag=flag),self.assertRaisesRegex(Problem,'fixedAudio'):
                self.submit(dict(row(fixed=True),fixedAudio=flag))

    def test_restart_rechecks_public_page_without_replaying_failed_hls(self):
        from test_hls import FakeHTTPS, TRACK
        old='https://cdn.example.org/old.m3u8?token=private'
        net=FakeHTTPS({old:TRACK})
        for mode in ('expired','verified_failure','gone','unavailable','revoked','ambiguous'):
            with self.subTest(mode=mode),patch.object(pocket,'DirectConnection',net):
                item=dict(row(page=f'https://{HOSTS["xh"]}/videos/test-case-xhA1234',fixed=True),fixedAudio=False)
                key=item['info']['id']
                if mode=='ambiguous':
                    item['info']['multiple']=True
                src=dict(op='reviewHls',version=3,approved=True,id=key,url=old,height=720)
                option=self.q.action(src)['options'][0]
                item['best']=dict(kind='hls',ext='mp4',height=720,choice=option['choice'])
                ticket,=self.submit(item)['added']
                failed=self.q.waiting.popleft()
                if mode=='verified_failure':
                    failed['segmentsDone']=failed['hls'].segments
                elif mode=='gone':
                    failed['hlsFailure']=dict(status=410)
                else:
                    failed['expires']=self.q.clock()
                self.q.finish(failed,'Transfer failed')
                retry=dict(op='retry',version=3,id=key,ticket=ticket)
                summary,=self.q.action(dict(op='status'))['jobs']
                self.assertNotIn('token=private',json.dumps(summary))
                if mode=='revoked':
                    for rights in (False,True):
                        self.q.action(dict(op='settings',rights=rights))
                if mode in ('revoked','ambiguous'):
                    if mode=='ambiguous':
                        self.assertNotIn('sourcePage',summary)
                    with self.assertRaises(Problem):
                        self.q.action(retry)
                    self.q.action(dict(op='clearQueue',tickets=[ticket]))
                    continue
                self.assertEqual(summary['sourcePage'],item['info']['sourcePage'])
                net.requests.clear()
                fresh,=self.q.action(retry)['added']
                self.assertNotEqual(ticket,fresh)
                self.assertFalse(self.q.action(retry)['added'])
                heights=[1080] if mode=='unavailable' else [1080,720]
                files=[dict(height=h,url=NEW+'?height='+str(h),ext='mp4') for h in heights]
                self.q.fetch=lambda job,path,pacer:path.write_bytes(b'complete')
                with patch.object(self.q,'discover',return_value=dict(files=files,streams=[])) as read, \
                     patch.object(pocket.hls,'transfer',side_effect=AssertionError('Replayed stale HLS')):
                    job=self.run_job()
                self.assertEqual(read.call_args.args[1],summary['sourcePage'])
                self.assertFalse(net.requests)
                self.assertEqual(job['location'],failed['location'])
                self.assertEqual(job['editedTags'],['edited'])
                if mode=='unavailable':
                    self.assertFalse(self.q.history)
                    self.assertEqual(self.q.summary(job)['sourcePage'],summary['sourcePage'])
                    self.q.action(dict(op='clearQueue',tickets=[fresh]))
                else:
                    self.assertEqual((job['url'],job['height']),(NEW+'?height=720',720))
                    self.assertEqual([j['ticket'] for j in self.q.history],[fresh])
                    self.q.clear_history('all')

    def test_fixed_resolution_with_automatic_audio_replaces_hls(self):
        from test_hls import FakeHTTPS, MASTER, ROOT, TRACK
        net=FakeHTTPS({ROOT:MASTER,'https://cdn.example.org/watch/mid.m3u8':TRACK,
                       'https://audio.example.org/en.m3u8':TRACK})
        with patch.object(pocket,'DirectConnection',net):
            item=dict(row(fixed=True),fixedAudio=False)
            src=dict(op='reviewHls',version=3,approved=True,id=item['info']['id'])
            option=self.q.action(dict(src,url=ROOT))['options'][1]
            picked=self.q.action(dict(src,choice=option['choice']))['options'][0]
            item['best']=dict(kind='hls',ext='mp4',height=720,choice=picked['choice'])
            self.submit(item)
            net.files[ROOT]=MASTER.replace(b'English',b'Other')
            self.q.fetch=lambda job,path,pacer:path.write_bytes(b'complete')
            result=dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[])
            with patch.object(self.q,'discover',return_value=result):
                job=self.run_job()
            self.assertIn('filename',job,job['state'])
            self.assertEqual((job['height'],job['hls']),(720,None))

    def test_recovery_keeps_only_the_individually_approved_minimum_override(self):
        for height,minimum,allowed in [(480,720,True),(360,720,False),(480,1080,False)]:
            with self.subTest(height=height,minimum=minimum):
                self.q.action(dict(op='settings',minimum=720))
                self.submit(dict(row(height=480),override=True))
                self.q.action(dict(op='settings',minimum=minimum))
                transferred=[]
                def transfer(job,path,pacer):
                    transferred.append(job['height'])
                    path.write_bytes(b'complete')
                self.q.fetch=transfer
                result=dict(files=[dict(url=NEW,height=height,ext='mp4'),dict(url=NEW+'?other',height=576,ext='mp4')],streams=[])
                with patch.object(self.q,'discover',return_value=result):
                    job=self.run_job()
                self.assertEqual(bool(job.get('filename')),allowed,job['state'])
                self.assertEqual(transferred,[height] if allowed else [])
                if allowed:
                    self.assertTrue(job['override'])
                    self.q.clear_history('all')

    def test_refresh_behind_another_job(self):
        started,release=threading.Event(),threading.Event()
        now=[1699999999]
        self.q.clock=lambda:now[0]
        calls=[]
        def transfer(job,path,pacer):
            calls.append(job['url'])
            if len(calls)==1:
                started.set()
                release.wait(3)
            path.write_bytes(b'complete')
        self.q.fetch=transfer
        first=row('https://example.org/video/one','https://cdn.example.org/first.mp4')
        tickets=self.submit(first,row())['added']
        with patch.object(self.q,'discover',return_value=dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[])), \
             patch.object(pocket,'review_direct',return_value=dict(available=True)), \
             patch.object(pocket,'verify',return_value=dict(width=1280,height=720,codec_name='h264',duration=1)):
            self.q.pause_queue(False)
            self.q.pump()
            self.assertTrue(started.wait(2))
            now[0]+=2
            release.set()
            for _ in range(300):
                with self.q.guard:
                    if not self.q.active and not self.q.waiting:
                        break
                threading.Event().wait(.01)
        self.assertEqual(calls,[first['best']['url'],NEW])
        self.assertEqual([j['ticket'] for j in self.q.history],tickets[::-1])
        self.assertIn('Link refreshed',self.q.history[0]['state'])
        self.assertEqual(len(self.q.records[row()['info']['id']]),1)
        self.assertEqual(len(list(self.root.glob('*.mp4'))),2)

    def run_job(self):
        job=self.q.waiting[0]
        now=self.q.monotonic()
        with patch.object(pocket.random,'uniform',return_value=0),patch.object(pocket,'review_direct'), \
             patch.object(self.q,'monotonic',side_effect=lambda:now), \
             patch.object(pocket,'verify',side_effect=lambda *a,**kw:dict(height=job['height'],width=1920,codec_name='h264')):
            for _ in range(12):
                hold = self.q.site_holds.get(job['site'])
                if hold and hold.manual:
                    break
                now = max(now,job.get('checkAfter',0),hold.until if hold else 0)
                self.assertTrue(self.q.may_start(job))
                if hold:
                    hold.trial,hold.preferred = job['ticket'],None
                self.q.waiting.remove(job)
                self.q.active[job['id']]=job
                self.q.run(job)
                if job not in self.q.waiting:
                    break
            else:
                self.fail('The fixture exceeded its recovery budget')
        return job

    def test_provider_alias_admits_once(self):
        alias=PAGE.replace('www.','')
        self.assertEqual(len(self.submit(row(),row(alias))['added']),1)
        self.q.fetch=lambda job,path,pacer:path.write_bytes(b'ok')
        with patch.object(self.q,'discover',return_value=dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[])):
            self.run_job()
        self.assertEqual(self.submit(row(alias))['added'],[])

    def test_selection_and_duplicate(self):
        for fixed,heights,minimum,duplicate,expected in [
            (False,[720,1440],720,None,1440),(True,[1080,1440],720,None,1080),
            (True,[720],720,None,'unavailable'),(False,[720],1080,None,'minimum'),
            (False,[720],720,720,'equal or better'),(False,[1080],720,720,1080)]:
            with self.subTest(fixed=fixed,heights=heights,minimum=minimum,duplicate=duplicate):
                self.q.action(dict(op='settings',minimum=minimum))
                transfers=[]
                def transfer(job,path,pacer):
                    transfers.append(job['height'])
                    path.write_bytes(b'ok')
                self.q.fetch=transfer
                item=row(fixed=fixed)
                self.submit(item)
                choices=dict(files=[dict(url=NEW,height=h,ext='mp4') for h in heights],streams=[])
                with patch.object(self.q,'discover',return_value=choices),patch.object(self.q,'index_quality',return_value=duplicate):
                    job=self.run_job()
                if isinstance(expected,str):
                    self.assertIn(expected,job['state'])
                    self.assertEqual(transfers,[])
                    self.assertNotIn('filename',job)
                else:
                    self.assertEqual(job['height'],expected)
                    self.assertIn('filename',job)
                    self.assertEqual(job['info']['tags'],['edited'])
                self.q.clear_history('all')

    def test_stale_retry_bounds_and_single_source_check_after_denial(self):
        self.submit(row())
        with patch.object(self.q,'discover',side_effect=Problem('missing',status=404)) as read:
            self.assertIn('missing',self.run_job()['state'])
            self.assertEqual(read.call_count,1+len(pocket.MISSING_DELAYS))
        self.submit(row(url=NEW))
        def denied(*args):
            raise pocket.Denied('Denied',status=403)
        self.q.fetch=denied
        with patch.object(self.q,'discover',return_value=dict(page=PAGE,identified=True,files=[],streams=[])) as read:
            self.assertIn('No usable replacement',self.run_job()['state'])
            read.assert_called_once()

    def test_revoked_or_cancelled_during_discovery(self):
        for action in ('cancel','revoke'):
            self.submit(row())
            def refresh(client,page):
                if action=='revoke':
                    self.q.action(dict(op='settings',rights=False))
                else:
                    self.q.active[row()['info']['id']]['cancel'].set()
                client.check()
                self.fail('the discovery gate must stop the request')
            with patch.object(self.q,'discover',side_effect=refresh):
                job=self.run_job()
            self.assertNotIn('filename',job)
            self.assertFalse(self.q.history)

    def test_expired_replacement_does_not_hide_viable_stream(self):
        self.submit(row())
        self.q.fetch=lambda job,path,pacer:path.write_bytes(b'ok')
        result=dict(files=[dict(url=OLD,height=1080,ext='mp4'),dict(url=NEW,height=720,ext='mp4')],streams=[])
        with patch.object(self.q,'discover',return_value=result) as read:
            job=self.run_job()
        self.assertEqual(read.call_count,1)
        self.assertEqual(job['url'],NEW)
        self.assertIn('filename',job,job['state'])

    def test_changed_identity(self):
        self.submit(row())
        with patch.object(self.q,'discover',return_value=dict(page=PAGE+'b',files=[],streams=[])):
            self.assertIn('identity',self.run_job()['state'])

    def test_partial_restarted(self):
        self.submit(row(url=NEW))
        attempts=[]
        def transfer(job,path,pacer):
            attempts.append(path)
            if len(attempts)==1:
                path.write_bytes(b'unverified')
                job.update(received=10,total=100,etag='"initial"')
                raise Problem('Gone',status=410)
            self.assertFalse(path.exists())
            self.assertEqual(job['received'],0)
            path.write_bytes(b'complete')
        self.q.fetch=transfer
        fresh=dict(url=NEW+'?new',height=1080,ext='mp4')
        with patch.object(self.q,'discover',return_value=dict(files=[fresh],streams=[])):
            job=self.run_job()
        self.assertEqual((self.root/job['filename']).read_bytes(),b'complete')
        self.assertEqual(len(self.q.history),1)
        self.assertEqual(len(list(self.root.glob('*.mp4'))),1)

    def test_hls_expiry_at_each_request_keeps_explicit_audio(self):
        from test_hls import FakeHTTPS, Response, MASTER, ROOT, TRACK
        mid='https://cdn.example.org/watch/mid.m3u8'
        audio='https://audio.example.org/en.m3u8'
        new='https://fresh.example.org/list.m3u8'
        original={ROOT:MASTER,mid:TRACK,audio:TRACK}
        for stage in [ROOT,mid,audio,'https://cdn.example.org/watch/start.mp4',
                      'https://cdn.example.org/segment.m4s','https://audio.example.org/start.mp4',
                      'https://audio.example.org/segment.m4s']:
            with self.subTest(stage=stage):
                item=row(fixed=True)
                net=FakeHTTPS(dict(original))
                src=dict(op='reviewHls',version=3,approved=True,id=item['info']['id'])
                with patch.object(pocket,'DirectConnection',net):
                    option=self.q.action(dict(src,url=ROOT))['options'][1]
                    picked=self.q.action(dict(src,choice=option['choice']))['options'][0]
                    item['best']=dict(kind='hls',ext='mp4',height=720,choice=picked['choice'])
                    receipt,=self.submit(item)['added']
                    net.files.update({url:b'old' for url in ['https://cdn.example.org/watch/start.mp4',
                        'https://cdn.example.org/segment.m4s','https://audio.example.org/start.mp4',
                        'https://audio.example.org/segment.m4s']})
                    net.files[stage]=lambda:Response(b'',410)
                    net.files[new]=MASTER.replace(b'https://audio.example.org/en.m3u8',b'en.m3u8')
                    for name in ['mid.m3u8','en.m3u8']:
                        net.files['https://fresh.example.org/'+name]=TRACK.replace(b'../',b'./')
                    for name in ['start.mp4','segment.m4s']:
                        net.files['https://fresh.example.org/'+name]=b'new'
                    def assemble(job,path,*args):
                        for name in ['track0','track1']:
                            self.assertEqual(path.with_name(name).read_bytes(),b'newnew')
                        path.write_bytes(b'assembled')
                    result=dict(files=[],streams=[dict(url=new,height=None)])
                    with patch.object(self.q,'discover',return_value=result),patch.object(pocket.hls,'verify'), \
                         patch.object(pocket.hls,'assemble',side_effect=assemble):
                        job=self.run_job()
                    self.assertIn('filename',job,job['state'])
                    self.assertEqual(job['hls'].variant.audio,'English')
                    self.assertEqual(job['ticket'],receipt)
                    self.assertEqual(len(self.q.records[job['id']]),1)
                    self.assertEqual(len(self.q.history),1)
                    self.q.clear_history('all')

    def queue_stream(self,url,*,fixed=False,site=None):
        item=row(fixed=fixed)
        option=self.q.action(dict(op='reviewHls',version=3,approved=True,id=item['info']['id'],
                                  url=url,height=1080,retryOrigin=site,retry410=bool(site)))['options'][0]
        item['best']=dict(kind='hls',ext='mp4',height=1080,choice=option['choice'])
        return self.submit(item)['added'][0]

    def test_refresh_reuses_conditional_review_only_for_validated_site(self):
        from test_hls import FakeHTTPS,Response
        site=f'https://www.{HOSTS["ph"]}'
        old='https://cdn.example.org/old.m3u8'
        new='https://cdn.example.org/new.m3u8'
        part='https://cdn.example.org/new.ts'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nold.ts\n#EXT-X-ENDLIST\n'
        for status,origin in [(412,site),(410,site),(412,None),(410,None),(412,'https://other.example.org')]:
            with self.subTest(status=status,origin=origin):
                net=FakeHTTPS({old:track})
                challenge=new if status==412 else part
                def respond():
                    if not net.sent[-1][1]:
                        return Response(b'',status)
                    return Response(track.replace(b'old.ts',b'new.ts') if status==412 else b'media')
                with patch.object(pocket,'DirectConnection',net),patch.object(pocket.hls,'retry_pause'):
                    ticket=self.queue_stream(old,site=origin)
                    net.files['https://cdn.example.org/old.ts']=lambda:Response(b'',404)
                    net.files[new]=track.replace(b'old.ts',b'new.ts')
                    net.files[part]=b'media'
                    net.files[challenge]=respond
                    def expected(url):
                        if origin==site and challenge in net.requests and (url==challenge or status==412):
                            return site
                    net.origin=expected
                    result=dict(files=[],streams=[dict(url=new,height=1080)],identified=True)
                    with patch.object(self.q,'discover',return_value=result),patch.object(pocket.hls,'verify'), \
                         patch.object(pocket.hls,'assemble',side_effect=lambda job,path,*a:path.write_bytes(b'ok')):
                        job=self.run_job()
                    self.assertEqual(job['ticket'],ticket)
                    self.assertEqual([v for u,v in net.sent if u==challenge][:2],[None,site] if origin==site else [None])
                    if origin==site:
                        self.assertIn('filename',job,job['state'])
                        self.q.clear_history('all')
                    else:
                        self.assertNotIn('filename',job)
                        self.assertIn('HTTP '+str(status),job['state'])
                        self.assertEqual(job['hlsFailure']['status'],status)

    def test_hls_recovery_remembers_failed_renditions_across_attempts(self):
        from test_hls import FakeHTTPS,Response
        base='https://cdn.example.org/'
        for failures in (1,2):
            with self.subTest(failures=failures):
                streams=[]
                bodies={}
                def timeout():
                    raise TimeoutError
                for index in range(failures+1):
                    playlist=base+f'{index}.m3u8'
                    part=f'{index}.ts'
                    streams.append(dict(url=playlist,height=1080))
                    bodies[playlist]=f'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{part}\n#EXT-X-ENDLIST\n'.encode()
                    bodies[base+part]=b'good'
                    if index<failures:
                        bodies[base+part]=timeout if index else lambda:Response(b'',503)
                net=FakeHTTPS(bodies)
                def assemble(job,path,*args):
                    self.assertEqual(path.with_name('track0').read_bytes(),b'good')
                    path.write_bytes(b'verified')
                with patch.object(pocket,'DirectConnection',net),patch.object(pocket.hls,'verify',return_value=0), \
                     patch.object(pocket.hls,'assemble',side_effect=assemble), \
                     patch.object(self.q,'discover',return_value=dict(files=[],streams=streams)) as read:
                    ticket=self.queue_stream(streams[0]['url'],fixed=True)
                    location=self.q.waiting[0]['location']
                    before=set(self.root.glob('*.mp4'))
                    job=self.run_job()
                self.assertIn('filename',job,job['state'])
                self.assertEqual(read.call_count,failures)
                self.assertEqual([u for u in net.requests if u.endswith('.ts')],[base+f'{n}.ts' for n in range(failures+1)])
                self.assertEqual(set(self.root.glob('*.mp4'))-before,{self.root/job['filename']})
                self.assertIs(job['location'],location)
                self.assertEqual(job['ticket'],ticket)
                self.assertEqual(len(self.q.records[job['id']]),1)
                self.assertEqual(len(self.q.history),1)
                self.q.clear_history('all')

    def test_changed_media_playlist_can_recover_at_the_same_address(self):
        from test_hls import FakeHTTPS,Response
        url='https://cdn.example.org/list.m3u8'
        manifest=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nold.ts\n#EXT-X-ENDLIST\n'
        old='https://cdn.example.org/old.ts'
        fresh='https://cdn.example.org/new.ts'
        net=FakeHTTPS({url:manifest,old:lambda:Response(b'',503),fresh:b'renewed'})
        def refresh(client,page):
            net.files[url]=manifest.replace(b'old.ts',b'new.ts')
            return dict(files=[],streams=[dict(url=url,height=1080)])
        with patch.object(pocket,'DirectConnection',net),patch.object(self.q,'discover',side_effect=refresh), \
             patch.object(pocket.hls,'verify',return_value=0), \
             patch.object(pocket.hls,'assemble',side_effect=lambda job,path,*a:path.write_bytes(path.with_name('track0').read_bytes())):
            self.queue_stream(url,fixed=True)
            job=self.run_job()
        self.assertEqual([u for u in net.requests if u.endswith('.ts')],[old,fresh])
        self.assertEqual((self.root/job['filename']).read_bytes(),b'renewed')

    def test_proven_quiet_tail_keeps_the_requested_height(self):
        import subprocess
        from test_hls import FakeHTTPS
        self.q.action(dict(op='settings',diagnostics=True))
        old='https://cdn.example.org/old.m3u8'
        new='https://cdn.example.org/new.m3u8'
        net=FakeHTTPS({})
        for h,d,url in ((1080,3.25,old),(720,3.79,new)):
            name=str(h)+'.ts'
            net.files[url]=('#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:3.789,\n'+name+'\n#EXT-X-ENDLIST\n').encode()
            net.files['https://cdn.example.org/'+name]=subprocess.check_output([
                '/usr/bin/ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                'color=s=%dx%d:r=24:d=%s'%(h*16//9,h,d),'-f','lavfi','-t','3.789','-i',
                'anullsrc=r=48000:cl=stereo','-c:v','libx264','-threads','2','-preset','ultrafast','-bf','0',
                '-c:a','aac','-f','mpegts','pipe:1'])
        result=dict(files=[],streams=[dict(url=old,height=1080),dict(url=new,height=720)])
        with patch.object(pocket,'DirectConnection',net),patch.object(self.q,'discover',return_value=result), \
             patch.object(pocket.random,'uniform',return_value=0):
            ticket=self.queue_stream(old)
            job=self.q.waiting.popleft()
            self.q.active[job['id']]=job
            self.q.run(job)
        self.assertIn('Verified source timing',job['state'])
        self.assertNotIn(new,net.requests)
        self.assertEqual(job['ticket'],ticket)
        self.assertEqual(job['height'],1080)
        self.assertEqual(len(self.q.history),1)
        saved,=self.root.glob('*.mp4')
        self.assertEqual(pocket.verify(saved,1080)['height'],1080)

    def test_video_duration_fallback_skips_failed_media_on_rediscovery(self):
        from test_hls import FakeHTTPS
        old='https://cdn.example.org/old.m3u8'
        new='https://cdn.example.org/new.m3u8'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nvideo.ts\n#EXT-X-ENDLIST\n'
        for mode in ('success','repeat','fixed','same','alias','below','duplicate','audio'):
            with self.subTest(mode=mode):
                alternate = track if mode=='alias' else track.replace(b'video.ts',b'independent.ts')
                net=FakeHTTPS({old:track,new:alternate,'https://cdn.example.org/video.ts':b'media',
                               'https://cdn.example.org/independent.ts':b'other media'})
                def mismatch():
                    return Problem('Video timeline · duration off by -539 ms',reason='duration_mismatch',
                                   track='audio' if mode=='audio' else 'video',deltaMs=-539)
                other=1080 if mode=='same' else 360 if mode=='below' else 720
                result=dict(files=[],streams=[dict(url=old,height=1080),dict(url=new,height=other)])
                with patch.object(pocket,'DirectConnection',net),patch.object(self.q,'discover',return_value=result) as read, \
                     patch.object(pocket.hls,'assemble',side_effect=lambda job,path,*a:path.write_bytes(b'ok')), \
                     patch.object(pocket.hls,'verify',side_effect=[mismatch(),mismatch() if mode=='repeat' else None]) as verify:
                    ticket=self.queue_stream(old,fixed=mode=='fixed')
                    with patch.object(self.q,'index_quality',return_value=720 if mode=='duplicate' else None):
                        job=self.run_job()
                self.assertEqual(job['ticket'],ticket)
                self.assertEqual(read.call_count,2 if mode in ('repeat','fixed','alias','below','duplicate') else 1)
                self.assertEqual(verify.call_count,2 if mode in ('success','same','audio','repeat') else 1)
                if mode in ('success','same','audio'):
                    self.assertIn('filename',job,job['state'])
                    self.assertEqual(job['height'],other)
                    self.assertEqual(job['info']['tags'],['edited'])
                    self.assertEqual(len(self.q.history),1)
                    self.assertIn(f'{other}p',job['state'])
                    self.q.clear_history('all')
                else:
                    self.assertNotIn('filename',job)
                    self.assertFalse(self.q.history)
                    if mode in ('below','duplicate'):
                        self.assertIn('minimum' if mode=='below' else 'equal or better',job['state'])
                    else:
                        self.assertIn('-539 ms',job['state'])

    def test_missing_explicit_audio(self):
        from test_hls import FakeHTTPS, MASTER, ROOT, TRACK
        net=FakeHTTPS({ROOT:MASTER,'https://cdn.example.org/watch/mid.m3u8':TRACK,
                       'https://audio.example.org/en.m3u8':TRACK})
        with patch.object(pocket,'DirectConnection',net):
            item=row(fixed=True)
            src=dict(op='reviewHls',version=3,approved=True,id=item['info']['id'])
            option=self.q.action(dict(src,url=ROOT))['options'][1]
            picked=self.q.action(dict(src,choice=option['choice']))['options'][0]
            item['best']=dict(kind='hls',ext='mp4',height=720,choice=picked['choice'])
            self.submit(item)
            net.files[ROOT]=MASTER.replace(b'English',b'Other')
            result=dict(files=[],streams=[dict(url=ROOT,height=None)])
            with patch.object(self.q,'discover',return_value=result):
                job=self.run_job()
            self.assertIn('audio unavailable',job['state'])
            self.assertFalse(self.q.records)

    def test_fresh_manifest_can_still_point_to_missing_segment(self):
        from test_hls import FakeHTTPS,Response
        url='https://cdn.example.org/list.m3u8'
        part='https://cdn.example.org/missing.ts'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n'
        net=FakeHTTPS({url:track,part:lambda:Response(b'missing',404)})
        item=row()
        with patch.object(pocket,'DirectConnection',net):
            choice=self.q.action(dict(op='reviewHls',version=3,approved=True,id=item['info']['id'],
                                      url=url,height=1080))['options'][0]
            item['best']=dict(kind='hls',ext='mp4',height=1080,choice=choice['choice'])
            self.submit(item)
            self.q.fetch=lambda job,path,pacer:path.write_bytes(b'complete')
            result=dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[dict(url=url,height=1080)])
            with patch.object(self.q,'discover',return_value=result):
                job=self.run_job()
        self.assertIn('filename',job,job['state'])
        self.assertEqual(job['height'],720)
        self.assertEqual(len(self.q.history),1)

    def test_recovery_does_not_cycle_direct_files_or_lose_initial_failure(self):
        first=NEW+'?token=private'
        second=NEW+'?v=2'
        third=NEW+'?v=3'
        item=row(url=first)
        item['info']['heights']=[1080,720]
        self.submit(item)
        transfers=[]
        def transfer(job,path,pacer):
            transfers.append(job['url'])
            if job['url']!=third:
                raise Problem('Failed '+job['url'],status=404,stage='direct_file')
            path.write_bytes(b'ok')
        self.q.fetch=transfer
        files=[dict(url=url,height=height,ext='mp4') for url,height in
               [(first,1080),(second,1080),(third,720)]]
        with patch.object(self.q,'discover',return_value=dict(files=files,streams=[])):
            job=self.run_job()
        self.assertEqual(transfers,[first,second,third])
        self.assertIn('filename',job)
        summary=self.q.history[0]
        self.assertEqual(summary['listedHeights'],[1080,720])
        self.assertFalse(summary['fixedQuality'])
        self.assertEqual(summary['initialHeight'],1080)
        self.assertEqual(summary['measuredHeight'],720)
        self.assertIn('HTTP 404',summary['sourceChecks'][0])
        self.assertIn('720p',summary['sourceChecks'][-1])
        self.assertNotIn('private',json.dumps(summary['sourceChecks']))

    def test_best_refresh_keeps_highest_eligible_quality(self):
        self.submit(row(url=NEW))
        def transfer(job,path,pacer):
            if job['url']==NEW:
                raise Problem('Gone',status=410)
            path.write_bytes(b'ok')
        self.q.fetch=transfer
        files=[dict(url=NEW+str(h),height=h,ext='mp4') for h in (720,1080,1440)]
        with patch.object(self.q,'discover',return_value=dict(files=files,streams=[])):
            job=self.run_job()
        self.assertIn('filename',job)
        self.assertEqual(job['height'],1440)
        self.assertEqual(job['initialHeight'],1080)

    def test_empty_segment_body_never_becomes_the_replacement(self):
        from test_hls import FakeHTTPS,Response
        base='https://cdn.example.org/'
        old,new=base+'old.m3u8',base+'new.m3u8'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n'
        net=FakeHTTPS({old:track,base+'missing.ts':lambda:Response(b'',404),
                       new:track.replace(b'missing',b'empty'),
                       base+'empty.ts':lambda:Response(b'',**{'Content-Length':'999'})})
        result=dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[dict(url=new,height=1080)])
        self.q.fetch=lambda job,path,pacer:path.write_bytes(b'ok')
        with patch.object(pocket,'DirectConnection',net):
            self.queue_stream(old)
            with patch.object(self.q,'discover',return_value=result) as read:
                job=self.run_job()
        self.assertEqual(read.call_count,1)
        self.assertEqual(net.requests.count(base+'empty.ts'),1)
        self.assertEqual(job['height'],720)
        self.assertIn('filename',job)
        self.assertIn('incomplete segment',' '.join(job['sourceChecks']))

    def test_unavailable_fixed_stream_preserves_failed_request_and_refreshes_on_restart(self):
        from test_hls import FakeHTTPS,Response
        base='https://cdn.example.org/'
        url=base+'source.m3u8'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n'
        net=FakeHTTPS({url:track,base+'missing.ts':lambda:Response(b'',404)})
        result=dict(files=[],streams=[dict(url=base+'low.m3u8',height=720)])
        net.files[base+'low.m3u8']=track
        with patch.object(pocket,'DirectConnection',net),patch.object(self.q,'discover',return_value=result):
            ticket=self.queue_stream(url,fixed=True)
            job=self.run_job()
        summary=self.q.summary(job)
        self.assertEqual(summary['received'],0)
        self.assertIn('Explicit quality',summary['state'])
        self.assertIn('HTTP 404',summary['state'])
        issue=summary['hlsFailure']
        self.assertEqual((issue['stage'],issue['status'],issue['segment']),('video_segment',404,1))
        self.assertNotIn('example.org',str(issue))
        self.q.action(dict(op='retry',version=3,id=job['id'],ticket=ticket))
        self.assertTrue(self.q.waiting[0]['refreshOnRetry'])

    def test_missing_segment_and_rejected_alternative_are_both_visible(self):
        from test_hls import FakeHTTPS,Response
        base='https://cdn.example.org/'
        url=base+'old.m3u8'
        track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nmissing.ts\n#EXT-X-ENDLIST\n'
        net=FakeHTTPS({url:track,base+'missing.ts':lambda:Response(b'',404)})
        with patch.object(pocket,'DirectConnection',net):
            self.queue_stream(url)
            result=dict(files=[dict(url=NEW,height=360,ext='mp4')],streams=[])
            with patch.object(self.q,'discover',return_value=result):
                job=self.run_job()
        summary=self.q.summary(job)
        self.assertNotIn('filename',job)
        self.assertNotIn('measuredHeight',summary)
        self.assertIn('segment 1',summary['sourceChecks'][0])
        self.assertIn('HTTP 404',summary['sourceChecks'][0])
        self.assertIn('below minimum',summary['sourceChecks'][-1])

    def test_refresh_ranks_comparable_fps_and_bitrate(self):
        self.submit(row())
        self.q.fetch=lambda job,path,pacer:path.write_bytes(b'complete')
        files=[dict(url=NEW+str(index),height=1080,ext='mp4',codec='h264',fps=fps,average=rate)
               for index,(fps,rate) in enumerate([(30,4000),(60,2000),(60,3000)])]
        with patch.object(self.q,'discover',return_value=dict(files=files,streams=[])):
            job=self.run_job()
        self.assertEqual(job['url'],NEW+'2')

    def test_pause_while_refreshing(self):
        self.submit(row())
        entered,finished=threading.Event(),threading.Event()
        def discover(client,page):
            self.q.pause_queue(True)
            entered.set()
            client.check()
            return dict(files=[dict(url=NEW,height=720,ext='mp4')],streams=[])
        self.q.fetch=lambda job,path,pacer:(path.write_bytes(b'complete'),finished.set())
        with patch.object(self.q,'discover',side_effect=discover),patch.object(pocket.random,'uniform',return_value=0), \
             patch.object(pocket,'review_direct'),patch.object(pocket,'verify',return_value=dict(height=720,width=1280,codec_name='h264')):
            self.q.pause_queue(False)
            self.q.pump()
            self.assertTrue(entered.wait(2))
            job=next(iter(self.q.active.values()))
            self.assertFalse(job['ready'].is_set())
            self.assertEqual(self.q.summary(job)['state'],'Paused')
            self.assertFalse(finished.is_set())
            self.q.pause_queue(False)
            self.assertTrue(finished.wait(3))
            for _ in range(300):
                with self.q.guard:
                    if not self.q.active:
                        break
                threading.Event().wait(.01)
            self.assertEqual(len(self.q.history),1)

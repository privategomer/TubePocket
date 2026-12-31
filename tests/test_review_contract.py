import unittest

import pocket
from discovery import HOSTS


class ReviewContract(unittest.TestCase):
    def test_review_removal_is_exact_repeatable_and_does_not_edit_the_queue(self):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            queue = pocket.Queue(Path(tmp))
            rows = [['joi','solo','outdoor'], ['solobbw','studio'], ['joi','solobbw','studio'],
                    ['solo','studio'], ['JOI','soloBBW','joi=1','type=solo','artist=Solo'],
                    ['joi','joi','type = solo','artist=solo'], ['type=solo','type=old']]
            edit = dict(mode='remove',tags=['joi','solobbw','artist=solo','type=old','type=other'])
            def preview(values):
                return queue.action(dict(op='previewTags',tags=values,edit=edit))['tags']
            expected = [['solo','outdoor'], ['studio'], ['studio'], ['solo','studio'],
                        ['JOI','soloBBW','joi=1','type=solo','artist=Solo'], ['type=solo'], []]
            self.assertEqual(preview(rows), expected)
            self.assertEqual(preview(expected), expected)
            self.assertFalse(queue.waiting)
            self.assertFalse(queue.pending)
            with self.assertRaisesRegex(pocket.Problem,'mode.*remove'):
                queue.action(dict(op='previewTags',tags=rows,edit=dict(mode='subtract',tags=[])))
            with self.assertRaisesRegex(pocket.Problem,'key and a value'):
                queue.action(dict(op='previewTags',tags=rows,edit=dict(mode='remove',tags=['type='])))

    def test_queue_receipt_names_accepted_request_rows(self):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            queue=pocket.Queue(Path(tmp))
            queue.action(dict(op='pause',paused=True))
            state=queue.action(dict(op='settings',rights=True))
            def row(key,tab):
                return dict(info=dict(id=key,title=key),tab=tab,
                            best=dict(url=f'https://media.{HOSTS["sb_cdn"]}/video.mp4',height=720,ext='mp4'))
            def submit(*rows):
                return queue.action(dict(op='submit',version=3,approved=True,
                                         destination=state['destination']['path'],rows=list(rows)))

            middle,=submit(row('b','b'*32))['added']
            reply=submit(row('a','a'*32),row('b','b'*32),row('c','c'*32))
            first,last=reply['added']
            self.assertEqual(reply['accepted'],[dict(index=0,ticket=first),dict(index=2,ticket=last)])
            self.assertEqual(reply['watch'],{'a'*32:first,'c'*32:last})
            self.assertEqual({job['id']:job['ticket'] for job in reply['jobs']},
                             dict(a=first,b=middle,c=last))
            skipped=submit(row('a','a'*32),row('b','b'*32),row('c','c'*32))
            self.assertEqual((skipped['added'],skipped['watch'],skipped['accepted']),([],{},[]))

    def test_public_xv_slug_does_not_relax_opaque_path_checks(self):
        page=f'https://www.{HOSTS["xv"]}/video.abc123/a_word_separated_synthetic_very_long_video_name'
        self.assertTrue(pocket.session_video(page))
        for value in (page+'?token=secret', page.replace(HOSTS['xv'],'example.org'),
                      page.replace('a_word','token_word'), page.rsplit('/',1)[0]+'/'+'x'*45):
            self.assertIsNone(pocket.source_address(value))

    def test_thumbnail_opt_in_is_validated_and_inspectable(self):
        settings=dict(minimum=720,parallel=2,kib=0,metadata=True)
        self.assertIs(pocket.settings(settings)['showThumbnails'],False)
        self.assertIs(pocket.settings(dict(settings,showThumbnails=True))['showThumbnails'],True)
        with self.assertRaisesRegex(pocket.Problem,'showThumbnails received 1.*true or false'):
            pocket.settings(dict(settings,showThumbnails=1))

    def test_thumbnail_gate_size_and_anonymous_transport(self):
        import base64
        from pathlib import Path
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp, patch.object(pocket,'DirectConnection') as connect:
            q=pocket.Queue(Path(tmp))
            data=dict(op='thumbnail',approved=True,version=3,url='https://media.example.org/p.jpg')
            q.action(dict(op='settings',rights=True))
            with self.assertRaises(pocket.Problem):
                q.action(data)
            q.action(dict(op='settings',showThumbnails=True))
            for invalid in (dict(approved=False),dict(url='https://127.0.0.1/p.jpg'),
                            dict(url='https://media.example.org/ads/banner.jpg')):
                with self.assertRaises(pocket.Problem):
                    q.action(dict(data,**invalid))
            connect.assert_not_called()
            response=connect.return_value.getresponse.return_value
            response.status=200
            response.getheader.side_effect={'Content-Type':'image/jpeg'}.get
            raw=b'\xff\xd8\xff'+b'x'*100
            response.read1.side_effect=[raw,b'']
            self.assertEqual(q.action(data)['image'],'data:image/jpeg;base64,'+base64.b64encode(raw).decode())
            self.assertEqual(connect.return_value.request.call_args.args,('GET','/p.jpg'))
            self.assertEqual(set(connect.return_value.request.call_args.kwargs['headers']),
                             {'User-Agent','Accept-Encoding','Accept'})
            for bad in (b'<svg/>',raw*20000):
                response.read1.side_effect=[bad,b'']
                with self.assertRaises(pocket.Problem):
                    q.action(data)
            response.status=302
            response.read1.side_effect=[raw,b""]
            with self.assertRaises(pocket.Problem):
                q.action(data)
            self.assertEqual(connect.call_count,4)
            q.action(dict(op='settings',rights=False))
            with self.assertRaises(pocket.Problem):
                q.action(data)
            self.assertEqual(connect.call_count,4)

    def test_xv_header_count_is_a_hint_only(self):
        page=f'https://www.{HOSTS["xv"]}/favorite/123/collection'
        html=('<h1><span class="playlist-name">A</span><span class="label">72 videos</span></h1>'
              '<aside class="related"><span class="label">50 videos</span></aside>'
              '<div class="thumb-block"><a href="/video.abc/title">One</a></div>')
        result=pocket.discovery.playlist(page,html,self.fail,250)
        self.assertEqual(result['reported'],72)
        action=html.replace('<h1>','<a class="random-play-btn">').replace('</h1>','</a>').replace('72 videos','Play all 71 videos')
        self.assertEqual(pocket.discovery.playlist(page,action,self.fail,250)['reported'],71)
        self.assertEqual(result['urls'],[f'https://www.{HOSTS["xv"]}/video.abc/title'])

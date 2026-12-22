"""No remote connections. All manifests, segment bytes and transports are synthetic."""
import errno
import gzip
import io
import json
import re
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hls
import pocket

ROOT = 'https://cdn.example.org/watch/root.m3u8?private=1'
MASTER = b"""#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="English",URI="https://audio.example.org/en.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="French",URI="fr.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080,CODECS="avc1.640029,mp4a.40.2"
hi.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,AUDIO="a"
mid.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360
low.m3u8
"""
TRACK = b"""#EXTM3U
#EXT-X-TARGETDURATION:2
#EXT-X-MAP:URI="start.mp4"
#EXTINF:1.5,
../segment.m4s
#EXT-X-ENDLIST
"""


class Playlists(unittest.TestCase):
    def test_master_audio_and_map(self):
        choices = hls.parse(MASTER,ROOT)
        self.assertEqual([(v.height,v.audio) for v in choices],
                         [(1080,'Included'),(720,'English'),(720,'French'),(360,'Included')])
        self.assertEqual(choices[1].urls,('https://cdn.example.org/watch/mid.m3u8','https://audio.example.org/en.m3u8'))
        self.assertEqual(hls.parse(TRACK,ROOT),hls.Track('https://cdn.example.org/watch/start.mp4',
                         ('https://cdn.example.org/segment.m4s',),1.5))

    def test_legacy_cache_declaration(self):
        for playlist in (MASTER,TRACK):
            def with_hint(value):
                return playlist.replace(b'#EXTM3U',b'#EXTM3U\n#EXT-X-ALLOW-CACHE:'+value)
            for value in (b'YES',b'NO'):
                self.assertEqual(hls.parse(with_hint(value),ROOT),hls.parse(playlist,ROOT))
            for value in (b'',b'MAYBE',b'YES\n#EXT-X-ALLOW-CACHE:NO'):
                with self.assertRaises(hls.Problem):
                    hls.parse(with_hint(value),ROOT)
            with self.assertRaisesRegex(hls.Problem,'Encrypted'):
                hls.parse(with_hint(b'YES\n#EXT-X-KEY:METHOD=AES-128,URI="key"'),ROOT)

    def test_reject_unsafe_or_incomplete(self):
        for extra in [b'#EXT-X-KEY:METHOD=AES-128,URI="key"',b'#EXT-X-KEY:METHOD=SAMPLE-AES',
                      b'#EXT-X-KEY:METHOD=UNKNOWN',b'#EXT-X-SESSION-KEY:METHOD=NONE',b'#EXT-X-PART:URI="part"',
                      b'#EXT-X-GAP',b'#EXT-X-DISCONTINUITY',b'#EXT-X-MAP:URI="other"',b'#EXT-X-BYTERANGE:32',
                      b'#EXT-X-PLAYLIST-TYPE:EVENT',b'#EXT-X-OTHER:URI="secret"',b'undeclared']:
            with self.subTest(extra=extra),self.assertRaises(hls.Problem):
                hls.parse(TRACK.replace(b'#EXTINF',extra+b'\n#EXTINF'),ROOT)
        for ref in [b'http://cdn.example.org/x',b'//user@cdn.example.org/x',b'//127.0.0.1/x',b'//host.local/x',
                    b'//example.org:443/x',b'back\\slash',b'x\x01y',b'//[',b'root.m3u8?private=1',b'{$var}']:
            with self.subTest(ref=ref),self.assertRaises(hls.Problem):
                hls.parse(TRACK.replace(b'../segment.m4s',ref),ROOT)
        for bad in [b'',b'\xff',TRACK.split(b'#EXT-X-ENDLIST')[0],TRACK.replace(b'1.5',b'0'),
                    MASTER.replace(b'RESOLUTION=',b'FRAME-RATE='),MASTER.replace(b'AUDIO="a"',b'AUDIO="b"'),
                    MASTER.replace(b'NAME="French"',b'NAME="English"'),MASTER+TRACK[8:]]:
            with self.subTest(bad=bad),self.assertRaises(hls.Problem):
                hls.parse(bad,ROOT)

    def test_limits(self):
        for n in [-1,0,1]:
            hosts = [f'https://s{i}.example.org/video' for i in range(hls.MAX_HOSTS+n)]
            if n>0:
                with self.assertRaises(hls.Problem):
                    hls.hosts(hosts)
            else:
                self.assertEqual(len(hls.hosts(hosts)),len(hosts))
            for raw in [TRACK+b'#'+b'x'*(hls.MAX_PLAYLIST-len(TRACK)-1+n),
                        TRACK.replace(b'1.5',str(hls.MAX_SECONDS+n).encode()),
                        b'#EXTM3U\n'+b'#EXT-X-STREAM-INF:BANDWIDTH=3,RESOLUTION=2x2\nv.m3u8\n'*(hls.MAX_VARIANTS+n),
                        b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n'+b''.join(
                            f'#EXTINF:1,\n{i}.ts\n'.encode() for i in range(hls.MAX_SEGMENTS+n))+b'#EXT-X-ENDLIST\n']:
                if n>0:
                    with self.assertRaises(hls.Problem):
                        hls.parse(raw,ROOT)
                else:
                    self.assertTrue(hls.parse(raw,ROOT))
            url=ROOT+'x'*(8192-len(ROOT)+n)
            if n>0:
                with self.assertRaises(hls.Problem):
                    hls.public_url(url,playlist=True)
            else:
                self.assertTrue(hls.public_url(url,playlist=True))


class Response(io.BytesIO):
    def __init__(self, raw, status=200, **headers):
        super().__init__(raw)
        self.status = status
        self.headers = {'Content-Length':str(len(raw)),**headers}

    def getheader(self, name, default=None):
        return self.headers.get(name,default)


class FakeHTTPS:
    def __init__(self, files):
        self.files = files
        self.requests = []

    def __call__(self, host, timeout):
        fixture = self
        class Connection:
            def request(self, method, target, headers):
                assert method=='GET' and set(headers)=={'User-Agent','Accept-Encoding'}
                self.url = 'https://'+host+target
                fixture.requests.append(self.url)

            def getresponse(self):
                data = fixture.files[self.url]
                return data() if callable(data) else Response(data)

            def close(self):
                pass
        return Connection()


class Reviews(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.library = self.directory/'library'
        self.now = 0
        self.browser = True
        self.queue = pocket.Queue(self.library,prefs=self.directory/'settings.json',
                                  clock=lambda:self.now,browser=lambda:self.browser)
        self.queue.action(dict(op='pause',paused=True))
        self.queue.action(dict(op='settings',rights=True))
        self.mid = 'https://cdn.example.org/watch/mid.m3u8'
        self.audio = 'https://audio.example.org/en.m3u8'
        self.net = FakeHTTPS({ROOT:MASTER,self.mid:TRACK,self.audio:TRACK})
        mock = patch.object(pocket,'DirectConnection',self.net)
        mock.start()
        self.addCleanup(mock.stop)
        self.approval = dict(version=3,approved=True)
        self.source = dict(op='reviewHls',id='example',url=ROOT,**self.approval)

    def select(self, index=1):
        options = self.queue.action(self.source)['options']
        option = options[index]
        if not option['segments']:
            option = self.queue.action(dict(op='reviewHls',id='example',choice=option['choice'],
                                            **self.approval))['options'][0]
        return option

    def submit(self, option, **kwargs):
        best = dict(kind='hls',ext='mp4',height=option['height'],choice=option['choice'])
        item = dict(info=dict(title='Example',id='example',tags=['test']),best=best,tab='a'*32,**kwargs)
        return dict(op='submit',rows=[item],destination=str(self.library),**self.approval)

    def test_only_explicit_requests(self):
        for change in [dict(version=2),dict(approved=1),dict(url='http://example.org/root'),dict(id='')]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(self.source,**change))
        self.queue.action(dict(op='settings',rights=False))
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.source)
        self.assertFalse(self.net.requests)
        self.queue.action(dict(op='settings',rights=True))
        options = self.queue.action(self.source)['options']
        self.assertEqual(self.net.requests,[ROOT])
        self.assertEqual(options[1]['hosts'],['audio.example.org','cdn.example.org'])
        self.assertNotIn('private',json.dumps(options))
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.submit(options[1]))
        self.assertFalse(self.queue.waiting)
        self.net.files[self.audio]=TRACK.replace(b'#EXTINF',b'#EXT-X-KEY:METHOD=AES-128,URI="key"\n#EXTINF')
        with self.assertRaisesRegex(pocket.Problem,'Encrypted'):
            self.select()
        self.assertEqual(self.net.requests,[ROOT,ROOT,self.mid,self.audio])

    def test_invalid_responses_and_reset(self):
        for status, headers in [(302,{}),(401,{}),(403,{}),(429,{}),(200,{'Content-Encoding':'gzip'}),
                                (200,{'Content-Length':'9999'}),(200,{'Transfer-Encoding':'chunked'})]:
            self.net.files[ROOT] = lambda:Response(MASTER,status,**headers)
            with self.assertRaises(pocket.Problem):
                self.queue.action(self.source)
        def reset():
            self.assertFalse(self.queue.guard._is_owned())
            self.queue.action(dict(op='settings',rights=False))
            self.queue.action(dict(op='settings',rights=True))
            return Response(MASTER)
        self.net.files[ROOT] = reset
        with self.assertRaisesRegex(pocket.Problem,'cancelled'):
            self.queue.action(self.source)
        self.assertFalse(self.queue.choices)

    def test_identify_feature_without_echoing_the_playlist(self):
        for tag,expected in [(b'#EXT-X-BYTERANGE','EXT-X-BYTERANGE'),(b'#EXT-X-SECRET','unknown')]:
            self.net.files[ROOT]=TRACK.replace(b'#EXTINF',tag+b':private=1\n#EXTINF')
            with self.assertRaisesRegex(pocket.Problem,'line 4') as failure:
                self.queue.action(self.source)
            self.assertEqual(failure.exception.issue,dict(reason='unsupported_tag',tag=expected,line=4))
            self.assertIn(expected,str(failure.exception))
            self.assertNotIn('private',str(failure.exception))
            self.assertNotIn('SECRET',str(failure.exception))
        self.assertEqual(self.net.requests,[ROOT,ROOT])

    def test_response_diagnostics(self):
        for status,headers,reason in [
                (302,{'Location':'https://private.example.org/'},'redirect'),
                (403,{},'denied'),(404,{},'http_error'),(206,{},'partial'),
                (200,{'Content-Range':'bytes 0-9/20'},'partial'),
                (200,{'Content-Encoding':'private-value'},'encoding')]:
            self.net.files[ROOT]=lambda:Response(MASTER,status,**headers)
            with self.assertRaises(pocket.Problem) as failure:
                self.queue.action(self.source)
            self.assertEqual(failure.exception.issue['reason'],reason)
            self.assertEqual(failure.exception.issue['status'],status)
            self.assertNotIn('private',str(failure.exception)+str(failure.exception.issue))
            if status!=200:
                self.assertIn(str(status),str(failure.exception))
        self.assertEqual(self.net.requests,[ROOT]*6)

    def test_server_precondition_failure(self):
        response=Response(b'private',412)
        self.net.files[ROOT]=lambda:response
        with self.assertRaisesRegex(pocket.Problem,'HTTP 412.*[Pp]recondition') as failure:
            self.queue.action(self.source)
        self.assertEqual(failure.exception.issue,dict(status=412,reason='http_error'))
        self.assertNotIn('private',str(failure.exception))
        self.assertEqual(self.net.requests,[ROOT])
        self.assertEqual(response.tell(),0)
        self.assertFalse(self.queue.choices)

    def test_bounded_gzip_review_and_recheck(self):
        def compressed(raw):
            return lambda:Response(gzip.compress(raw,mtime=0),**{'Content-Encoding':'GZip'})
        for url,data in [(ROOT,MASTER),(self.mid,TRACK),(self.audio,TRACK)]:
            self.net.files[url]=compressed(data)
        option=self.select()
        self.assertEqual(option['height'],720)
        self.queue.action(self.submit(option))
        reviewed=self.queue.waiting[0]['hls']
        self.net.files[ROOT]=MASTER
        self.assertEqual(len(hls.Client(self.net,'test').recheck(reviewed)),2)
        self.net.files[ROOT]=compressed(MASTER+b'# change\n')
        with self.assertRaisesRegex(pocket.Problem,'changed'):
            hls.Client(self.net,'test').recheck(reviewed)
        exact=MASTER+b'#'+b'x'*(hls.MAX_PLAYLIST-len(MASTER)-1)
        self.net.files[ROOT]=compressed(exact)
        self.assertEqual(len(self.queue.action(self.source)['options']),4)
        self.net.files[ROOT]=compressed(exact+b'x')
        with self.assertRaisesRegex(pocket.Problem,'too large'):
            self.queue.action(self.source)
        zipped=gzip.compress(MASTER,mtime=0)
        for data in [zipped[:-1],zipped+zipped,zipped+b'x',b'bad']:
            self.net.files[ROOT]=lambda:Response(data,**{'Content-Encoding':'gzip'})
            with self.assertRaises(pocket.Problem):
                self.queue.action(self.source)
        media=ROOT.replace('root.m3u8','piece.ts')
        self.net.files[media]=compressed(TRACK)
        with self.assertRaises(pocket.Problem):
            hls.Client(self.net,'test').get(media,consume=lambda *args:self.fail())

    def test_timeout_nested_and_unsafe_playlists(self):
        with patch.object(hls.time,'monotonic',return_value=0) as clock:
            client=hls.Client(self.net,'test')
            clock.return_value=39.99
            client.check()
            for value in [40,41]:
                clock.return_value=value
                with self.assertRaisesRegex(pocket.Problem,'timed out'):
                    client.review('example',ROOT,None)
        self.assertFalse(self.net.requests)
        for data in [MASTER,TRACK.replace(b'start.mp4',b'//x.local/init'),TRACK.replace(b'../segment.m4s',b'//localhost/x')]:
            self.net.files[self.mid]=data
            with self.assertRaises(pocket.Problem):
                self.select()
        self.assertEqual(self.net.requests,[ROOT,self.mid]*3)

    def test_binding_expiry_and_permission(self):
        option = self.select()
        self.assertEqual(option['segments'],2)
        request = self.submit(option)
        item = request['rows'][0]
        for change in [dict(choice='bogus'),dict(height=1080),dict(ext='webm'),dict(url=ROOT),dict(kind='direct')]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(request,rows=[dict(item,best=dict(item['best'],**change))]))
        for change in [dict(version=2),dict(destination='/'),dict(minimum=480),
                       dict(rows=[dict(item,info=dict(item['info'],id='different'))])]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(request,**change))
        self.now = hls.REVIEW_SECONDS
        with self.assertRaisesRegex(pocket.Problem,'expired'):
            self.queue.action(request)
        request = self.submit(self.select())
        self.queue.action(dict(op='settings',rights=False))
        self.queue.action(dict(op='settings',rights=True))
        with self.assertRaisesRegex(pocket.Problem,'expired'):
            self.queue.action(request)
        self.assertFalse(self.queue.waiting)

    def test_mixed_queue_restart(self):
        request = self.submit(self.select())
        direct = dict(info=dict(title='Another',id='direct'),
                      best=dict(height=720,ext='mp4',url='https://cdn.example.org/direct.mp4'))
        request['rows'].append(direct)
        for expected in (2,0):
            reply = self.queue.action(request)
            self.assertEqual(len(reply['added']),expected)
            self.assertNotIn('private',json.dumps(reply))
        self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio])
        self.browser = False
        self.queue.tick(1)
        self.queue.tick(pocket.IDLE_SECONDS+2)
        self.assertTrue(self.queue.stopping)
        recovered = pocket.Queue(self.library,prefs=self.queue.prefs)
        self.assertEqual(recovered.action(dict(op='status'))['pending'],
                         [dict(id='example',height=720),dict(id='direct',height=720)])
        self.assertFalse(recovered.active or recovered.waiting or recovered.choices)
        with self.assertRaises(pocket.Problem):
            recovered.action(request)
        for path in self.directory.glob('*.json'):
            self.assertNotIn('https:',path.read_text())

    def run_next(self):
        job = self.queue.waiting.popleft()
        self.queue.active[job['id']] = job
        self.queue.run(job)
        return job

    def test_unknown_media_needs_its_own_override(self):
        self.net.files[ROOT] = TRACK
        for invalid in (0,False,-1,8641,'480'):
            with self.subTest(height=invalid),self.assertRaises(pocket.Problem):
                self.queue.action(dict(self.source,height=invalid))
        self.source['height'] = None
        option = self.select(0)
        self.assertIsNone(option['height'])
        self.assertEqual(option['segments'],1)
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.submit(option))
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.submit(dict(option,height=720),override=True))
        self.assertFalse(self.queue.waiting)
        self.queue.action(self.submit(option,override=True))
        job, = self.queue.waiting
        self.assertTrue(job['override'])
        self.assertIsNone(job['height'])
        self.assertEqual(job['minimum'],1)
        self.assertEqual(self.queue.config['minimum'],720)
        self.assertEqual(self.net.requests,[ROOT])
        self.browser = False
        self.queue.tick(1)
        self.queue.tick(pocket.IDLE_SECONDS+2)
        self.assertTrue(self.queue.stopping)
        recovered = pocket.Queue(self.library,prefs=self.queue.prefs)
        self.assertEqual(recovered.action(dict(op='status'))['pending'],[dict(id='example',height=None)])
        self.assertFalse(recovered.waiting or recovered.choices)
        with self.assertRaises(pocket.Problem):
            recovered.action(self.submit(option,override=True))

    def test_low_media(self):
        self.net.files[ROOT] = TRACK
        self.source['height'] = 360
        low = self.select(0)
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.submit(low))
        self.queue.action(self.submit(low,override=True))
        self.assertEqual(self.queue.waiting[0]['minimum'],360)

    def test_changed_before_media(self):
        request = self.submit(self.select())
        self.queue.action(dict(op='settings',preallocate=True))
        self.queue.action(request)
        self.net.requests.clear()
        self.net.files[self.mid] = TRACK+b'# changed'
        job = self.run_next()
        self.assertIn('changed',job['state'])
        self.assertEqual(self.net.requests,[ROOT,self.mid])
        self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
        self.now = hls.REVIEW_SECONDS
        with self.assertRaisesRegex(pocket.Problem,'Review HLS'):
            self.queue.action(dict(op='retry',id=job['id'],ticket=job['ticket'],version=3))

    def test_reserve_each_track_before_read(self):
        bodies = []
        def response(data):
            def send():
                bodies.append(Response(data))
                return bodies[-1]
            return send
        self.net.files.update({
            self.mid.replace('mid.m3u8','start.mp4'):response(b'init'),
            'https://cdn.example.org/segment.m4s':response(b'frames'),
            'https://audio.example.org/start.mp4':response(b'map'),
            'https://audio.example.org/segment.m4s':response(b'audio')})
        self.queue.action(self.submit(self.select()))
        ticket = self.queue.waiting[0]['ticket']
        self.queue.action(dict(op='settings',preallocate=True))
        calls = []
        def reserve(fd,start,size):
            calls.append((start,size,bodies[-1].tell()))
            if len(calls)==4:
                raise OSError(errno.EDQUOT,'fixture')
        # Let the worker run synchronously, starting with the queue unpaused.
        self.queue.pause_queue(False)
        with patch.object(hls.os,'posix_fallocate',reserve),patch.object(self.queue,'pump'):
            job = self.run_next()
        self.assertEqual(calls,[(0,4,0),(4,6,0),(0,3,0),(3,5,0)])
        self.assertEqual([body.tell() for body in bodies],[4,6,3,0])
        self.assertIn('quota',job['spaceError'])
        self.assertTrue(self.queue.paused)
        self.assertEqual(self.queue.waiting[0]['ticket'],ticket)
        self.assertNotIn('partial',job)
        self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
        self.queue.action(dict(op='settings',preallocate=False))
        with patch.object(hls.os,'posix_fallocate') as allocate,patch.object(
                hls.subprocess,'run',side_effect=OSError) as assemble:
            job = self.run_next()
        allocate.assert_not_called()
        assemble.assert_called_once()
        self.assertEqual(job['received'],18)
        self.assertEqual([body.tell() for body in bodies[4:]],[4,6,3,5])

    def test_space_limit_cancel_and_retry(self):
        self.source.update(url=self.mid,height=720)
        init = self.mid.replace('mid.m3u8','start.mp4')
        segment = 'https://cdn.example.org/segment.m4s'
        self.net.files.update({init:b'init',segment:b'data'})
        self.queue.action(self.submit(self.select(0)))
        with patch.object(hls.os,'statvfs',return_value=SimpleNamespace(f_bavail=11,f_frsize=1)):
            job = self.run_next()
        self.assertIn('space',job['spaceError'])
        self.assertTrue(self.queue.paused)
        self.assertNotIn('partial',job)
        self.assertEqual(job['received'],4)
        for limit in (7,8,9):
            self.net.requests.clear()
            with patch.object(hls,'MAX_MEDIA',limit),patch.object(hls.subprocess,'run',
                    side_effect=OSError) as assemble,patch.object(self.queue.pacer,'reserve',
                    wraps=self.queue.pacer.reserve) as reserve:
                job = self.run_next()
            self.assertEqual(self.net.requests,[self.mid,init,segment])
            self.assertEqual(job['received'],4 if limit<8 else 8)
            self.assertEqual(reserve.call_count,1 if limit<8 else 2)
            self.assertEqual(assemble.called,limit>=8)
            self.assertNotIn('partial',job)
            retry=dict(op='retry',version=3,id='example',ticket=job['ticket'])
            self.queue.action(retry)
            self.queue.action(retry)
            self.assertEqual(len(self.queue.waiting),1)
            self.assertEqual(self.queue.waiting[0]['received'],0)
        self.net.requests.clear()
        def cancel():
            self.queue.active['example']['cancel'].set()
            return Response(b'init')
        self.net.files[init]=cancel
        self.queue.action(dict(op='settings',preallocate=True))
        with patch.object(hls.os,'posix_fallocate') as allocate:
            job=self.run_next()
        allocate.assert_not_called()
        self.assertEqual(job['state'],'Cancelled')
        self.assertEqual(self.net.requests,[self.mid,init])
        self.assertEqual(job['received'],0)
        self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())

    def ffmpeg(self, *args):
        return subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error','-n',*args],
                                       cwd=self.directory,timeout=40)

    def fixtures(self):
        for height in (720,1080):
            self.ffmpeg('-f','lavfi','-i',f'testsrc2=size={height*16//9}x{height}:rate=12:duration=4',
                        '-f','lavfi','-i','sine=frequency=523:sample_rate=48000:duration=4',
                        '-c:v','libx264','-threads:v','2','-preset','ultrafast','-g','12','-bf','0',
                        '-sc_threshold','0','-pix_fmt','yuv420p','-c:a','aac',f'{height}.mp4')
        for name, height, maps, fmt in [('hi',1080,['-map','0'],'mpegts'),('mid',720,['-an'],'fmp4'),
                                        ('en',720,['-vn'],'fmp4'),('mux',720,['-map','0'],'fmp4')]:
            self.ffmpeg('-i',f'{height}.mp4',*maps,'-c','copy','-f','hls','-hls_time','1',
                        '-hls_playlist_type','vod','-hls_segment_type',fmt,
                        '-hls_fmp4_init_filename',name+'-init.mp4',name+'.m3u8')
            base = 'https://audio.example.org/' if name=='en' else 'https://cdn.example.org/watch/'
            for file in self.directory.glob(name+'*'):
                self.net.files[base+file.name] = file.read_bytes()

    def test_assembly(self):
        self.fixtures()
        high=self.mid.replace('mid.m3u8','hi.m3u8')
        packed=gzip.compress(self.net.files[high],mtime=0)
        self.net.files[high]=lambda:Response(packed,**{'Content-Encoding':'gzip'})
        self.queue.action(dict(op='settings',embedTags=True,preallocate=True))
        for index,height,segments in [(1,720,9),(0,1080,4),(0,720,4),(0,None,4)]:
            if len(self.queue.history)==2:
                self.source.update(url=self.mid.replace('mid','mux'),height=720)
            if height is None:
                self.source['height']=None
                self.queue.action(dict(op='settings',minimum=1080,pattern='{title} [{quality}]'))
            self.now += 1
            choice = self.select(index)
            self.assertEqual(choice['segments'],segments)
            self.queue.action(self.submit(choice,repeat=self.now-1,override=height is None))
            job = self.run_next()
            self.assertIn('tags embedded',job['state'])
            self.assertEqual(job['segmentsDone'],segments)
            self.assertEqual(self.queue.receipts[-1],('example',job['ticket'],'a'*32))
            target = self.library/job['filename']
            expected=height if height is not None else 720
            self.assertEqual(pocket.verify(target,1)['height'],expected)
            if height is None:
                self.assertEqual(target.name,'Example [720p].mp4')
                self.assertEqual(self.queue.history[0]['height'],720)
                data=json.loads(target.with_suffix('.json').read_text())
                self.assertIsNone(data['selectedHeight'])
                self.assertEqual(data['measured']['height'],720)
                self.assertEqual(self.queue.config['minimum'],1080)
            # Compare every decoded frame and the encoded AAC including priming.
            for args in [('-map','0:v:0','-f','framemd5'),('-map','0:a:0','-c','copy','-f','adts')]:
                def payload(file):
                    out = self.ffmpeg('-i',file,*args,'-')
                    if args[-1]=='adts':
                        return out
                    frames = [line.split(b',')[-1] for line in out.splitlines() if not line.startswith(b'#')]
                    self.assertEqual(len(frames),48)
                    return frames
                self.assertEqual(payload(target),payload(f'{expected}.mp4'))
            self.assertNotIn('https:',target.with_suffix('.json').read_text())

    def test_assembly_failures(self):
        self.fixtures()
        self.source.update(url=self.mid,height=720)
        middle = self.mid.replace('mid.m3u8','mid1.m4s')
        original = self.net.files[middle]
        for failure in ('no audio','wrong height','gap','early EOF','denial'):
            with self.subTest(failure=failure):
                if failure=='wrong height':
                    self.source.update(url=self.mid.replace('mid','mux'),height=1080)
                if failure=='gap':
                    self.source.update(url=self.mid.replace('mid','mux'),height=720)
                    # Omit an interior segment while keeping the total four-second label.
                    url = self.source['url']
                    self.net.files[url] = re.sub(rb'#EXTINF:[^\n]*\nmux1.m4s\n',b'',self.net.files[url]).replace(
                        b'#EXTINF:1.',b'#EXTINF:2.',1).replace(b'TARGETDURATION:1',b'TARGETDURATION:2')
                    self.assertNotIn(b'mux1.m4s',self.net.files[url])
                if failure in ('early EOF','denial'):
                    self.source.update(url=self.mid,height=720)
                    self.net.files[middle] = (lambda:Response(original[:-1],**{'Content-Length':str(len(original))})
                                              if failure=='early EOF' else Response(original,403))
                self.queue.action(self.submit(self.select(0)))
                job = self.run_next()
                self.assertTrue(job.get('retry'),job['state'])
                self.assertNotIn('partial',job)
                self.assertFalse(self.library.exists() or self.queue.history or self.queue.receipts or self.queue.records)
                expected = {'no audio':'assemble','wrong height':'height','early EOF':'Incomplete','denial':'403',
                            'gap':'timeline'}
                self.assertIn(expected[failure],job['state'])

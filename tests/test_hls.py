"""No remote connections. All manifests, segment bytes and transports are synthetic."""
import errno
import gzip
import http.server
import io
import json
import re
import socket
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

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
    def test_transport_clock_evidence(self):
        first=[b'video,0,90000,3600,0',b'audio,1,90000,1920,20',b'audio,1,91920,1920,N/A']
        reset=[b'video,0,0,3600,100',b'audio,1,0,1920,120']
        def matches(lines,ends=(100,200)):
            return hls.clock_repair(lines,ends,{},lambda:None)
        self.assertEqual(matches(first+reset),hls.ClockRepair('segments'))
        self.assertFalse(matches(first+reset,(100,200,300)))
        self.assertFalse(matches(first+reset,(101,200)))
        self.assertFalse(matches([b'video,0,90000,3600,-1',*first[1:],*reset]))
        self.assertFalse(matches(first+[b'video,0,0,3600,40',b'audio,1,0,1920,60',
                                        b'video,0,3600,3600,100',b'audio,1,1920,1920,120']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,1,93840,1920,120']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,1,12000,1920,120']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,2,0,1920,120']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,1,0,1920,200']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,1,0,1920,N/A']))
        self.assertFalse(matches(first+reset[:1]+[b'audio,1,0,0,120']))
        # Each individual reset fits within a packet per track. Their sum does not.
        early=[b'video,0,86000,3600,100',b'audio,1,90000,1920,120',b'audio,1,91920,1920,N/A']
        self.assertTrue(matches(first+early))
        self.assertFalse(matches(first+early+[b'video,0,82000,3600,200',b'audio,1,90000,1920,220'],(100,200,300)))
        with self.assertRaisesRegex(hls.Problem,'Cancelled'):
            hls.clock_repair(first+reset,[100,200],{},Mock(side_effect=hls.Problem('Cancelled')))

    def test_aac_clock_requires_temporary_audio_only_errors(self):
        def plan(peak=-3060,end=0,span=1920,rate=48000,video=93600):
            # An interior audio jump, then a return to the sample clock.
            lines=[b'video,0,90000,3600,0',b'audio,1,90000,1920,20',
                   f'audio,1,{91920+peak},{span},40'.encode(),
                   f'video,0,{video},3600,100'.encode(),f'audio,1,{93840+end},1920,120'.encode()]
            detail={}
            mode=hls.clock_repair(lines,[100,200],detail,lambda:None,rate)
            return mode,detail
        mode,detail=plan()
        self.assertEqual(mode,hls.ClockRepair('aac'))
        self.assertEqual(detail,dict(track='audio',segment=1,deltaMs=-34,
                                     aacRateHz=48000,aacPeakMs=-34,aacEndMs=0))
        self.assertEqual(plan(peak=-9000,end=900)[0],hls.ClockRepair('aac'))
        for changes in [dict(peak=-9001),dict(end=-901),dict(end=901),dict(peak=0),
                        dict(span=1918),dict(rate=None),dict(rate=44100),dict(video=90000)]:
            with self.subTest(changes=changes):
                self.assertFalse(plan(**changes)[0])

    def test_aac_start_requires_one_late_group_and_a_stable_remainder(self):
        def repair(delay=6120,first_error=0,second_pos=40,prior_pos='N/A',later_error=0,end_error=0):
            lines=[b'video,0,90000,3600,0',
                   f'audio,1,{90000+delay},1920,20'.encode(),
                   f'audio,1,{91920+delay+first_error},1920,{prior_pos}'.encode(),
                   f'audio,1,93840,1920,{second_pos}'.encode(),
                   f'audio,1,{95760+later_error},1920,N/A'.encode(),
                   b'video,0,93600,3600,100',
                   f'audio,1,{97680+end_error},1920,150'.encode()]
            return hls.clock_repair(lines,[100,200],{},lambda:None,48000)

        self.assertEqual(repair(delay=9000),hls.ClockRepair('aac',start_shift_ticks=-9000))
        self.assertEqual(repair(later_error=1,end_error=-1),hls.ClockRepair('aac',start_shift_ticks=-6120))
        for changes in [dict(delay=9001),dict(first_error=2),dict(prior_pos=30),dict(second_pos=120),
                        dict(second_pos='N/A'),dict(later_error=2),dict(end_error=1920)]:
            with self.subTest(changes=changes):
                self.assertIsNone(repair(**changes))

    def test_aac_clock_needs_one_known_audio_stream(self):
        audio=dict(codec_name='aac',sample_rate='44100',time_base='1/90000')
        for streams in ([],[audio,audio],[{}],[dict(audio,sample_rate='0')],[dict(audio,sample_rate='bad')],
                        [dict(audio,sample_rate='96001')],[dict(audio,codec_name='mp3')],
                        [dict(audio,time_base='1/48000')],[audio]):
            with self.subTest(streams=streams),patch.object(subprocess,'check_output',
                    return_value=json.dumps(dict(streams=streams))) as probe:
                self.assertEqual(hls.aac_rate([],Path('input')),44100 if streams==[audio] else None)
                self.assertLessEqual(probe.call_args.kwargs['timeout'],10)
        with patch.object(subprocess,'check_output',side_effect=subprocess.TimeoutExpired('probe',10)):
            with self.assertRaises(hls.Problem) as timed_out:
                hls.aac_rate([],Path('input'))
            self.assertEqual(timed_out.exception.issue['reason'],'processing_timeout')
            self.assertFalse(pocket.Queue.media_failure(timed_out.exception))

    def test_aac_clock_needs_complete_probe_and_video(self):
        audio=[b'audio,1,90000,1920,20',b'audio,1,88860,1920,40',b'audio,1,93840,1920,120']
        self.assertIsNone(hls.clock_repair(audio,[100,200],{},lambda:None,48000))
        path=Path('track0')
        with patch.object(hls,'aac_rate',return_value=48000),patch.object(subprocess,'Popen') as spawn:
            proc=spawn.return_value.__enter__.return_value
            proc.stdout=[b'video,0,90000,3600,0',*audio,b'video,0,93600,3600,100']
            proc.wait.return_value=1
            self.assertIsNone(hls.inspect_clocks(path,[(100,None),(200,None)],{},lambda:None))
            proc.wait.return_value=0
            self.assertEqual(hls.inspect_clocks(path,[(100,None),(200,None)],{},lambda:None),hls.ClockRepair('aac'))

    def test_aac_rate_needs_full_audio_and_video_agreement(self):
        def repair(frames=1000,video_extra=0,video_gap=0,jump=-3060,span=2089,rate=44100):
            count=frames*16//25+video_extra
            lines=[f'video,0,{90000+i*3000+(video_gap if i>=100 else 0)},3000,{100*(2*i>=count)}'.encode()
                   for i in range(count)]
            for i in range(frames):
                dts=94500+i*1920+(jump if i==200 else 0)
                lines.append(f'audio,1,{dts},{span},{20+100*(2*i>=frames)}'.encode())
            detail={}
            result=hls.clock_repair(lines,[100,200],detail,lambda:None,rate)
            return result,detail
        mode,detail=repair()
        self.assertEqual(mode,hls.ClockRepair('rate',94500,1000))
        self.assertEqual((detail['aacRateHz'],detail['aac48PeakMs']),(44100,-34))
        pocket.log_entry(dict(event='transfer_hls',timingMode='rate',**detail),0)
        for change in [dict(jump=-9001),dict(frames=500),dict(span=2095),dict(rate=32000,span=2880),
                       dict(video_extra=4),dict(video_extra=-4),dict(video_gap=1000),dict(jump=0)]:
            with self.subTest(change=change):
                self.assertIsNone(repair(**change)[0])

    def test_correct_adts_only_changes_frequency_index(self):
        frame=bytes.fromhex('ff f1 50 80 01 1f fc 77')
        valid=bytes.fromhex('ff f1 4c 80 01 1f fc 77')
        output=io.BytesIO()
        self.assertTrue(hls.correct_adts(io.BytesIO(frame*2),output,2,lambda:None))
        self.assertEqual(output.getvalue(),valid*2)
        bad=[b'',frame[:-1],frame+frame,b'1234567',valid]
        for index,value in [(0,0),(1,0xf0),(2,0x10),(3,0),(3,0x40),(4,0),(6,0xfd)]:
            bad.append(frame[:index]+bytes([value])+frame[index+1:])
        for tail in bad:
            with self.subTest(tail=tail):
                self.assertFalse(hls.correct_adts(io.BytesIO(frame+tail),io.BytesIO(),2,lambda:None))
        with self.assertRaisesRegex(hls.Problem,'Cancelled'):
            hls.correct_adts(io.BytesIO(frame),io.BytesIO(),1,Mock(side_effect=hls.Problem('Cancelled')))

    def test_corrected_aac_must_verify_rate_and_frames(self):
        for rate,count in [('44100','1000'),('48000','999')]:
            probe=dict(streams=[{},dict(sample_rate=rate,nb_frames=count)])
            with patch.object(subprocess,'check_output',return_value=json.dumps(probe)):
                with self.assertRaisesRegex(hls.Problem,'Corrected AAC') as caught:
                    hls.verify('output',720,21,aac_frames_48=1000)
                pocket.log_entry(dict(event='transfer_hls',**caught.exception.issue),0)

    def test_relative_paths_keep_empty_components(self):
        base='https://cdn.example.org/a//h/index.m3u8?list=x'
        for ref,path in [('v//one.ts?piece=y','/a//h/v//one.ts?piece=y'),('../one.ts','/a//one.ts'),
                         ('./.././v//two.ts','/a//v//two.ts'),('/v//one.ts','/v//one.ts'),
                         ('%2F.ts?x=//','/a//h/%2F.ts?x=//')]:
            self.assertEqual(hls.resolve(base,ref),'https://cdn.example.org'+path)
        self.assertEqual(hls.resolve('https://cdn.example.org//other.example.org/index.m3u8','part.ts'),
                         'https://cdn.example.org//other.example.org/part.ts')
        self.assertEqual(hls.resolve(base,'//other.example.org/a//b.ts'),'https://other.example.org/a//b.ts')
        for ref in ('///other.example.org/b.ts','http://other.example.org/v.ts','//127.0.0.1/v.ts'):
            with self.assertRaises(hls.Problem):
                hls.resolve(base,ref)

    def test_master_audio_and_map(self):
        choices = hls.parse(MASTER,ROOT)
        self.assertEqual([(v.height,v.audio) for v in choices],
                         [(1080,'Included'),(720,'English'),(720,'French'),(360,'Included')])
        self.assertEqual(choices[1].urls,('https://cdn.example.org/watch/mid.m3u8','https://audio.example.org/en.m3u8'))
        track=hls.parse(TRACK,ROOT)
        self.assertEqual((track.init,tuple(track.segments),track.duration),
                         ('https://cdn.example.org/watch/start.mp4',('https://cdn.example.org/segment.m4s',),1.5))

    def test_long_playlist_directory_is_shared_without_changing_addresses(self):
        directory='https://cdn.example.org/'+'a'*7900+'/'
        base=directory+'index.m3u8?x=/'
        raw=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\na.ts\n#EXTINF:1,\nb.ts?x=/\n#EXT-X-ENDLIST\n'
        urls=hls.parse(raw,base).segments
        self.assertEqual(list(urls),[directory+'a.ts',directory+'b.ts?x=/'])
        self.assertIs(urls.parts[0][0],urls.parts[1][0])
        with self.assertRaisesRegex(hls.Problem,'Repeated'):
            hls.parse(raw.replace(b'b.ts?x=/',(directory+'a.ts').encode()),base)

    def test_variant_metadata_keeps_the_declared_video_and_audio(self):
        legacy = MASTER.replace(b'BANDWIDTH=',b'PROGRAM-ID=1,BANDWIDTH=')
        self.assertEqual(hls.parse(legacy,ROOT),hls.parse(MASTER,ROOT))
        decorated = MASTER.replace(b'BANDWIDTH=',b'PROGRAM-ID=1, NAME="Test, 240p", BANDWIDTH = ')
        decorated = decorated.replace(b'TYPE=AUDIO,',b'TYPE=AUDIO, ASSOC-LANGUAGE="en", CHARACTERISTICS="test", ')
        self.assertEqual(hls.parse(decorated,ROOT),hls.parse(MASTER,ROOT))
        for bad in [decorated.replace(b'PROGRAM-ID=1',b'PROGRAM-ID=x'),
                    decorated.replace(b'RESOLUTION=',b'FRAME-RATE='),
                    decorated.replace(b'BANDWIDTH = ',b'HDCP-LEVEL=TYPE-0,BANDWIDTH='),
                    decorated+b'#EXT-X-SESSION-KEY:METHOD=AES-128,URI="key"\n']:
            with self.subTest(bad=bad),self.assertRaises(hls.Problem):
                hls.parse(bad,ROOT)

    def test_variant_codec_declarations(self):
        for name,expected in [('avc1','h264'),('avc3','h264'),('hvc1','hevc'),('hev1','hevc'),
                              ('av01','av1'),('vp09','vp9'),('vp9','vp9')]:
            with self.subTest(name=name):
                choices=hls.parse(MASTER.replace(b'avc1',name.encode()),ROOT)
                self.assertEqual(choices[0].codec,expected)
                self.assertIsNone(choices[1].codec)
        for name in (b'avc1abc',b'avc1,hev1',b'av01,opus',b'mp4a',b'unknown'):
            self.assertEqual(hls.parse(MASTER.replace(b'avc1',name),ROOT)[0].height,720)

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
        def rejected(raw):
            with self.assertRaises(hls.Problem) as failure:
                hls.parse(raw,ROOT)
            issue=failure.exception.issue
            self.assertNotIn(issue.get('reason'),(None,'refused'))
            pocket.log_entry(dict(event='check_source',**issue),0)

        for extra in [b'#EXT-X-KEY:METHOD=AES-128,URI="key"',b'#EXT-X-KEY:METHOD=SAMPLE-AES',
                      b'#EXT-X-KEY:METHOD=UNKNOWN',b'#EXT-X-SESSION-KEY:METHOD=NONE',b'#EXT-X-PART:URI="part"',
                      b'#EXT-X-GAP',b'#EXT-X-DISCONTINUITY',b'#EXT-X-MAP:URI="other"',b'#EXT-X-BYTERANGE:32',
                      b'#EXT-X-PLAYLIST-TYPE:EVENT',b'#EXT-X-OTHER:URI="secret"',b'undeclared']:
            with self.subTest(extra=extra):
                rejected(TRACK.replace(b'#EXTINF',extra+b'\n#EXTINF'))
        for ref in [b'http://cdn.example.org/x',b'//user@cdn.example.org/x',b'//127.0.0.1/x',b'//host.local/x',
                    b'//example.org:443/x',b'back\\slash',b'x\x01y',b'//[',b'root.m3u8?private=1',b'{$var}']:
            with self.subTest(ref=ref):
                rejected(TRACK.replace(b'../segment.m4s',ref))
        for bad in [b'',b'\xff',TRACK.split(b'#EXT-X-ENDLIST')[0],TRACK.replace(b'1.5',b'0'),
                    MASTER.replace(b'RESOLUTION=',b'FRAME-RATE='),MASTER.replace(b'AUDIO="a"',b'AUDIO="b"'),
                    MASTER.replace(b'NAME="French"',b'NAME="English"'),MASTER+TRACK[8:]]:
            with self.subTest(bad=bad):
                rejected(bad)

    def test_rendition_reason_hides_private_values(self):
        with self.assertRaises(hls.Problem) as failure:
            hls.parse(MASTER.replace(b'French',b'English'),ROOT)
        self.assertEqual(failure.exception.issue,dict(reason='invalid_rendition',tag='EXT-X-MEDIA',line=3))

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
        self.origin = None
        self.sent = []

    def __call__(self, host, timeout, *, context=None):
        fixture = self
        class Connection:
            def request(self, method, target, headers):
                expected={'User-Agent','Accept-Encoding'}
                self.url = 'https://'+host+target
                site=fixture.origin(self.url) if callable(fixture.origin) else fixture.origin
                if site:
                    expected.update(('Origin','Referer'))
                    assert headers.get('Origin')==site and headers.get('Referer')==site+'/'
                assert method=='GET' and set(headers)==expected
                fixture.sent.append((self.url,headers.get('Origin')))
                fixture.requests.append(self.url)

            def getresponse(self):
                data = fixture.files[self.url]
                return data() if callable(data) else Response(data)

            def close(self):
                pass
        return Connection()


class OriginRequests(unittest.TestCase):
    def test_retry_only_the_host_that_returned_412(self):
        origin='https://watch.example.org'
        calls=[]
        denied=set()
        class Site:
            def __init__(self,host,timeout):
                self.host=host
            def request(self,method,target,headers):
                self.target=target
                self.sent=(headers.get('Origin'),headers.get('Referer'))
                calls.append((self.host,self.sent))
            def getresponse(self):
                if self.host in denied and not self.sent[0]:
                    return Response(b'private',412)
                return Response(MASTER if 'root' in self.target else TRACK)
            def close(self):
                pass

        cdn,audio='cdn.example.org','audio.example.org'
        private=(None,None)
        shared=(origin,origin+'/')
        for blocked in (set(),{cdn},{audio},{cdn,audio}):
            calls.clear()
            denied=blocked
            with self.subTest(blocked=blocked),patch.object(hls,'retry_pause') as pause:
                def client():
                    return hls.Client(Site,'test',retry_origin=origin)
                variant=client().review('example',ROOT,None)[1]
                self.assertEqual(variant.retry_origin,origin if cdn in blocked else None)
                ready=client().confirm(variant)
                self.assertEqual(pause.call_count,len(blocked))
                self.assertEqual(ready.display('test')['sharedHosts'],sorted(blocked))
                self.assertEqual(ready.retry_origin,origin if blocked else None)
                def first(host):
                    return [(host,private)]+([(host,shared)] if host in blocked else [])
                def later(host):
                    return (host,shared if host in blocked else private)
                self.assertEqual(calls,first(cdn)+[later(cdn)]+first(audio))
                if blocked:
                    with self.assertRaises(hls.Problem):
                        hls.Client(Site,'test').recheck(ready)
                    with self.assertRaises(hls.Problem):
                        hls.Client(Site,'test',retry_origin='https://other.example.org').recheck(ready)
                calls.clear()
                worker=hls.Client(Site,'test',retry_origin=ready.retry_origin)
                worker.recheck(ready)
                worker.get('https://pieces.example.org/piece.ts',consume=lambda *_:None)
                self.assertEqual(calls,[later(cdn),later(cdn),later(audio),('pieces.example.org',private)])
                # No new disclosures from a queued job, even if a host
                # changes policy after the download click.
                denied={'pieces.example.org'}
                with self.assertRaisesRegex(hls.Problem,'412'):
                    worker.get('https://pieces.example.org/index.m3u8',playlist=True)
                self.assertEqual(calls[4:],[('pieces.example.org',private)])
                self.assertEqual(pause.call_count,len(blocked))

    def test_loopback_request_headers(self):
        origin='https://watch.example.org'
        requests=[]
        class Endpoint(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_GET(self):
                headers=dict(self.headers)
                requests.append((self.path,headers))
                ok=headers.get('Origin')==origin and headers.get('Referer')==origin+'/'
                self.send_response(200 if ok else 412)
                self.send_header('Content-Length',str(len(TRACK) if ok else 0))
                self.end_headers()
                if ok:
                    self.wfile.write(TRACK)

        # Exercise HTTP serialization and parsing with no DNS or live TLS.
        with http.server.HTTPServer(('127.0.0.1',0),Endpoint) as server:
            class Loopback(pocket.DirectConnection):
                def connect(self):
                    self.sock=socket.create_connection(server.server_address,timeout=3)

            worker=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
            worker.start()
            try:
                with self.assertRaisesRegex(hls.Problem,'412'):
                    hls.Client(Loopback,'test').review('example',ROOT,None)
                selected,=hls.Client(Loopback,'test',origin=origin).review('example',ROOT,None)
                self.assertEqual(selected.segments,1)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual([path for path,_ in requests],['/watch/root.m3u8?private=1']*2)
        plain=dict(Host='cdn.example.org',**{'User-Agent':'TubePocket/test','Accept-Encoding':'gzip, identity'})
        self.assertEqual(requests[0][1],plain)
        self.assertEqual(requests[1][1],dict(plain,Origin=origin,Referer=origin+'/'))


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

    def test_portrait_quality_needs_a_matching_single_resolution_label(self):
        for size,label,expected in [
                ('500x1080',1080,1080),('608x1080',1080,1080),('332x720',720,720),
                ('500x1080',None,500),('500x1080',720,500),('1080x500',1080,500),
                ('1080x1920',1080,1080),('720x1280',None,720)]:
            with self.subTest(size=size,label=label):
                self.net.files[ROOT]=f'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION={size}\nmid.m3u8\n'.encode()
                self.source['height']=label
                self.assertEqual(self.select(0)['height'],expected)
        self.net.files[ROOT]=MASTER.replace(b'1920x1080',b'500x1080').replace(b'1280x720',b'332x720')
        self.source['height']=1080
        self.assertEqual([v['height'] for v in self.queue.action(self.source)['options']],[500,360,332,332])

    def test_bound_review_requires_exact_rendition_and_item(self):
        self.net.files[ROOT]=MASTER.replace(b'1280x720',b'720x1280,FRAME-RATE=59.94,AVERAGE-BANDWIDTH=1234')
        self.net.files[self.mid.replace('mid','fr')]=TRACK
        source=dict(self.source,budgetMs=40000)
        options=self.queue.action(source)['options']
        a,b=options[1:3]
        self.assertEqual((a['height'],a['fps'],a['average']),(720,59.94,1234))
        def confirm(option, **change):
            args=dict(op='reviewHls',id='example',choice=option['choice'],rendition=option['rendition'],
                      budgetMs=2000,**self.approval)
            return self.queue.action(dict(args,**change))['options'][0]
        for change in [dict(id='other'),dict(choice=b['choice']),dict(rendition=None)]:
            with self.assertRaises(pocket.Problem):
                confirm(a,**change)
        self.assertEqual(self.net.requests,[ROOT])
        first,second=confirm(a),confirm(b)
        # The exact same display name and height under a different master cannot be substituted.
        other=ROOT.replace('root','other')
        self.net.files[other]=self.net.files[ROOT]
        alternate=confirm(self.queue.action(dict(source,url=other))['options'][1])
        self.assertNotEqual(first['rendition'],alternate['rendition'])
        req=self.submit(first)
        best=req['rows'][0]['best']
        with self.assertRaises(pocket.Problem):
            self.queue.action(req)
        best['rendition']=second['rendition']
        with self.assertRaises(pocket.Problem):
            self.queue.action(req)
        self.assertFalse(self.queue.waiting)
        best['rendition']=first['rendition']
        for token in [alternate['choice'],self.select()['choice']]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(
                    dict(req,rows=[dict(req['rows'][0],best=dict(best,choice=token))]))
        self.queue.action(req)
        self.assertEqual(self.queue.waiting[0]['hls'].variant.urls,(self.mid,self.audio))
        self.assertNotIn('private',json.dumps(first))

    def test_review_deadline_and_permission_cross_track_boundaries(self):
        now=[10.]
        with patch.object(hls.time,'monotonic',lambda:now[0]):
            option=self.queue.action(dict(self.source,budgetMs=500))['options'][1]
            request=dict(self.approval,op='reviewHls',id='example',budgetMs=500,
                         choice=option['choice'],rendition=option['rendition'])
            def late():
                now[0]+=.5
                return Response(TRACK)
            self.net.files[self.mid]=late
            with self.assertRaises(pocket.Problem) as caught:
                self.queue.action(request)
            self.assertEqual(caught.exception.issue['reason'],'request_timeout')
            self.assertEqual(self.net.requests,[ROOT,self.mid])
            def revoked():
                self.queue.action(dict(op='settings',rights=False))
                return Response(TRACK)
            self.net.files[self.mid]=revoked
            with self.assertRaisesRegex(pocket.Problem,'cancelled'):
                self.queue.action(request)
            self.assertEqual(self.net.requests,[ROOT,self.mid,self.mid])
            self.assertFalse(self.queue.choices or self.queue.waiting)

    def test_direct_review_headers_range_and_denial(self):
        url='https://cdn.example.org/file.mp4?private=1'
        request=dict(self.source,op='reviewDirect',url=url,budgetMs=500)
        calls=[]
        replies=[]
        class Connection:
            def __init__(self,host,timeout):
                assert host=='cdn.example.org' and 0<timeout<=.5
            def request(self,method,target,headers):
                calls.append((method,headers.get('Range')))
                assert not {'Origin','Referer','Cookie'} & headers.keys()
            def getresponse(self):
                return replies.pop(0)
            def close(self):
                pass
        def response(status=200,**headers):
            reply=Response(b'x',status,**{'Content-Type':'video/mp4',**headers})
            message=http.client.HTTPMessage()
            for key,value in reply.headers.items():
                message[key]=value
            reply.headers=message
            return reply
        with patch.object(pocket,'DirectConnection',Connection):
            for ms in [0,-1,True,40001]:
                with self.assertRaisesRegex(pocket.Problem,'budgetMs'):
                    self.queue.action(dict(request,budgetMs=ms))
            self.assertFalse(calls)
            replies.append(response())
            self.queue.action(request)
            self.assertEqual(calls,[('HEAD',None)])
            replies.extend([response(405),response(206,**{'Content-Range':'bytes 0-0/32'})])
            self.queue.action(request)
            self.assertEqual(calls[1:],[('HEAD',None),('GET','bytes=0-0')])
            for status in [401,403,429,404,410]:
                replies.append(response(status))
                with self.assertRaises(pocket.Problem) as caught:
                    self.queue.action(request)
                self.assertEqual(caught.exception.issue['status'],status)
            self.assertEqual(len(calls),8)
            for headers in [{'Content-Type':'text/html'},{'Content-Length':'0'},{'Content-Encoding':'gzip'}]:
                replies[:]=[response(405),response(**headers)]
                with self.assertRaises(pocket.Problem):
                    self.queue.action(request)

    def test_origin_is_bound_to_selected_manifests_and_media(self):
        origin='https://watch.example.org'
        for invalid in ['http://watch.example.org','https://watch.example.org/',
                        origin+'?private',origin+'/watch',origin+'#private',origin+':443',
                        'https://user@watch.example.org','https://127.0.0.1',origin+'\r\nX: private',
                        'https://test.local',True,12,'']:
            with self.subTest(invalid=invalid),self.assertRaises(pocket.Problem):
                self.queue.action(dict(self.source,pageOrigin=invalid))
        self.assertFalse(self.net.requests)
        self.net.origin=origin
        source=dict(self.source,pageOrigin=origin)
        variant=self.queue.action(source)['options'][1]
        request=dict(op='reviewHls',id='example',choice=variant['choice'],**self.approval)
        for change in [{},dict(pageOrigin='https://other.example.org')]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(request,**change))
        self.assertEqual(self.net.requests,[ROOT])
        selected,=self.queue.action(dict(request,pageOrigin=origin))['options']
        self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio])
        self.assertNotIn(origin,json.dumps(selected))
        reply=self.queue.action(self.submit(selected))
        self.assertNotIn(origin,json.dumps(reply))
        self.assertNotIn(origin,self.queue.prefs.read_text())
        for host in ('cdn','audio'):
            self.net.files[f'https://{host}.example.org/segment.m4s']=b'segment'
        self.net.files['https://cdn.example.org/watch/start.mp4']=b'init'
        self.net.files['https://audio.example.org/start.mp4']=b'init'
        with patch.object(hls,'run_assembly',side_effect=subprocess.CalledProcessError(1,'ffmpeg')):
            job=self.run_next()
        self.assertIn('assemble',job['state'])
        self.assertEqual(self.net.requests[3:],[ROOT,self.mid,self.audio,
                         'https://cdn.example.org/watch/start.mp4','https://cdn.example.org/segment.m4s',
                         'https://audio.example.org/start.mp4','https://audio.example.org/segment.m4s'])
        self.net.origin=None
        self.queue.action(self.source)
        self.assertEqual(self.net.requests[-1],ROOT)
        self.browser=False
        self.queue.tick(1)
        self.queue.tick(pocket.IDLE_SECONDS+2)
        self.assertEqual(json.loads(self.queue.pending_path.read_text()),{'example':720})

    def test_review_lists_all_origin_recipients_before_saving(self):
        self.fixtures()
        origin='https://watch.example.org'
        master='https://lists.example.org/start.m3u8'
        high=self.mid.replace('mid.m3u8','hi.m3u8')
        self.net.files[master]=lambda:Response(b'private',412)
        source=dict(self.source,url=master,height=1080)
        with self.assertRaisesRegex(pocket.Problem,'412'):
            self.queue.action(source)
        self.assertEqual(self.net.requests,[master])

        self.net.origin=origin
        self.net.files[master]=(b'#EXTM3U\n#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=4000000,'
                                b'RESOLUTION=1920x1080,FRAME-RATE=12\n'+high.encode()+b'\n')
        high_track=self.net.files[high]
        for url in hls.parse(high_track,high).segments:
            target=url.replace('cdn.example.org','pieces.example.org')
            self.net.files[target]=self.net.files[url]
            high_track=high_track.replace(url.rsplit('/',1)[1].encode(),target.encode())
        self.net.files[high]=high_track
        first,=self.queue.action(dict(source,pageOrigin=origin))['options']
        self.assertEqual(first['hosts'],['cdn.example.org','lists.example.org'])
        self.assertEqual(self.net.requests,[master,master])
        ready,=self.queue.action(dict(op='reviewHls',id='example',choice=first['choice'],
                                      pageOrigin=origin,**self.approval))['options']
        self.assertEqual(ready['hosts'],['cdn.example.org','lists.example.org','pieces.example.org'])
        self.assertEqual(self.net.requests,[master,master,high])
        self.queue.action(self.submit(ready))
        reviewed=self.queue.waiting[0]['hls']
        with self.assertRaisesRegex(pocket.Problem,'sharing changed'):
            hls.Client(self.net,'test').recheck(reviewed)
        self.assertEqual(self.net.requests,[master,master,high])
        job=self.run_next()
        self.assertEqual(self.net.requests[3:5],[master,high])
        self.assertCountEqual(self.net.requests[5:],hls.parse(high_track,high).segments)
        target=self.library/job['filename']
        self.assertEqual(pocket.verify(target,1)['height'],1080)
        self.assertNotIn(origin,target.with_suffix('.json').read_text())
        self.assertNotIn(origin,json.dumps(list(self.queue.history)))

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

    def test_playback_identity_requires_a_declared_master(self):
        for invalid in (12,'',None,'a/b'):
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(self.source,masterId=invalid))
        self.assertFalse(self.net.requests)
        self.source.update(masterId='stream')
        choice=self.queue.action(self.source)['options'][1]['choice']
        check=dict(op='reviewHls',choice=choice,id='stream',**self.approval)
        for change in (dict(id='example'),dict(masterId='another')):
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(check,**change))
        option,=self.queue.action(check)['options']
        self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio])
        with self.assertRaises(pocket.Problem):
            self.queue.action(self.submit(option))
        self.source.update(url=self.mid,height=720)
        option=self.select(0)
        self.assertEqual(self.queue.choices[option['choice']][1].video_id,'example')
        self.queue.action(self.submit(option))
        self.assertEqual(self.queue.waiting[0]['id'],'example')

    def test_seek_tracks_do_not_hide_normal_variants_or_fetch_extra_resources(self):
        hint=b'#EXT-X-I-FRAME-STREAM-INF:BANDWIDTH=11000,RESOLUTION=3840x2160,CODECS="avc1.4d401e",URI="seek.m3u8"\n'
        decorated=MASTER+hint
        self.assertEqual(hls.parse(decorated,ROOT),hls.parse(MASTER,ROOT))
        self.net.files[ROOT]=decorated
        self.assertEqual(self.select()['height'],720)
        self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio])
        for bad in [b'#EXTM3U\n'+hint,TRACK.replace(b'#EXTINF',hint+b'#EXTINF'),
                    MASTER+hint.replace(b'BANDWIDTH=11000,',b''),
                    MASTER+hint.replace(b'URI="seek.m3u8"',b'URI=""'),
                    MASTER+hint.replace(b'seek.m3u8',b'http://127.0.0.1/key'),
                    MASTER+hint.replace(b'URI=',b'URI="other",URI='),
                    MASTER+hint*(hls.MAX_VARIANTS+1),decorated+b'other.m3u8\n',
                    decorated+b'#EXT-X-SESSION-KEY:METHOD=AES-128,URI="key"\n',
                    TRACK.replace(b'#EXTINF',b'#EXT-X-I-FRAMES-ONLY\n#EXTINF')]:
            with self.subTest(bad=bad[:80]),self.assertRaises(hls.Problem):
                hls.parse(bad,ROOT)

    def test_segment_badge_counts_completed_parts_until_published(self):
        self.queue.action(self.submit(self.select()))
        job=self.queue.waiting.popleft()
        self.queue.active[job['id']]=job
        self.assertEqual(job['hls'].segments,2)
        for parts,expected in [(0,0),(1,50),(2,99)]:
            job.update(segmentsDone=parts,received=1000,total=None)
            self.assertEqual(self.queue.action(dict(op='badge'))['percent'],expected)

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
            self.assertEqual(failure.exception.issue,dict(reason='unsupported_tag',tag=expected,line=4,stage='media'))
            self.assertIn(expected,str(failure.exception))
            self.assertNotIn('private',str(failure.exception))
            self.assertNotIn('SECRET',str(failure.exception))
        self.assertEqual(self.net.requests,[ROOT,ROOT])

    def test_attribute_errors_are_specific_and_private(self):
        stream='EXT-X-STREAM-INF'
        for raw,reason,tag,line,attribute in [
                (MASTER.replace(b'BANDWIDTH=',b'SUBTITLES="private",BANDWIDTH='),
                 'unsupported_attribute',stream,4,'SUBTITLES'),
                (MASTER.replace(b'BANDWIDTH=',b'BANDWIDTH=1,BANDWIDTH='),
                 'duplicate_attribute',stream,4,'BANDWIDTH'),
                (MASTER.replace(b'NAME="English"',b'NAME="private'),
                 'malformed_attribute','EXT-X-MEDIA',2,'NAME'),
                (MASTER.replace(b'BANDWIDTH=',b'X-PERSONAL=private,BANDWIDTH='),
                 'unsupported_attribute',stream,4,'unknown'),
                (TRACK.replace(b'URI=',b'BYTERANGE="private",URI='),
                 'unsupported_attribute','EXT-X-MAP',3,'BYTERANGE'),
                (TRACK.replace(b'start.mp4"',b'private",'),
                 'malformed_attribute','EXT-X-MAP',3,'URI')]:
            with self.subTest(attribute=attribute):
                self.net.files[ROOT]=raw
                with self.assertRaises(pocket.Problem) as failure:
                    self.queue.action(self.source)
                error=failure.exception
                self.assertEqual(error.issue,dict(reason=reason,tag=tag,line=line,attribute=attribute,stage='media'))
                record=pocket.log_entry(dict(event='check_source',preload=True,**error.issue),0)
                for token in (reason.split('_')[0].capitalize(),tag,'line '+str(line),attribute):
                    self.assertIn(token,str(error))
                for token in ('private','PERSONAL','example.org'):
                    self.assertNotIn(token,str(error)+record.decode())
        self.assertEqual(self.net.requests,[ROOT]*6)
        self.assertFalse(self.queue.choices)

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
        self.assertEqual(failure.exception.issue,dict(status=412,reason='http_error',stage='media'))
        self.assertNotIn('private',str(failure.exception))
        self.assertEqual(self.net.requests,[ROOT])
        self.assertEqual(response.tell(),0)
        self.assertFalse(self.queue.choices)

    def test_automatic_origin_retry_stops_on_second_failure(self):
        origin='https://watch.example.org'
        for bad in [dict(retryOrigin=origin+'/item'),dict(retryOrigin=True),
                    dict(retryOrigin=origin,pageOrigin=origin)]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(self.source,**bad))
        self.assertEqual(self.net.requests,[])
        for code in [412,401,403,429,302,404,503]:
            self.net.requests.clear()
            self.net.origin=None
            def refuse():
                if code==412:
                    self.net.origin=origin
                return Response(b'private',code)
            self.net.files[ROOT]=refuse
            with self.subTest(code=code),patch.object(hls,'retry_pause') as pause:
                with self.assertRaises(pocket.Problem) as error:
                    self.queue.action(dict(self.source,retryOrigin=origin))
                retries=int(code==412)
                self.assertEqual(pause.call_count,retries)
                self.assertEqual(error.exception.issue.get('retries412',0),retries)
                self.assertEqual(self.net.requests,[ROOT]*(1+retries))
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

    def test_active_group_keeps_only_live_confirmed_renditions(self):
        master=self.queue.action(dict(self.source,budgetMs=40000))['options'][1]
        confirmed=self.queue.action(dict(op='reviewHls',id='example',choice=master['choice'],
            rendition=master['rendition'],budgetMs=40000,**self.approval))['options'][0]
        other=self.select()
        choices=[item['choice'] for item in (master,confirmed,other)]
        request=dict(op='status',reviewChoices=choices)
        self.now=hls.REVIEW_SECONDS//2
        before=list(self.net.requests)
        for invalid in ('not-a-list', [choices[1],None], [choices[1]]*(self.queue.config['maxReview']+1)):
            with self.assertRaisesRegex(pocket.Problem,'reviewChoices'):
                self.queue.action(dict(request,reviewChoices=invalid))
        self.assertEqual(self.queue.choices[choices[1]][0],hls.REVIEW_SECONDS)
        self.queue.action(request)
        self.assertEqual(self.net.requests,before)
        self.now=hls.REVIEW_SECONDS+1
        expired=self.queue.action(dict(op='expiredReviews',choices=choices))['expired']
        self.assertEqual(expired,[master['choice'],other['choice']])
        submit=self.submit(confirmed)
        submit['rows'][0]['best']['rendition']=confirmed['rendition']
        self.assertEqual(len(self.queue.action(submit)['added']),1)
        self.assertEqual(self.queue.action(submit)['added'],[])
        self.assertEqual(self.net.requests,before)
        self.now+=hls.REVIEW_SECONDS
        self.queue.action(request)
        self.assertEqual(self.queue.action(dict(op='expiredReviews',choices=choices))['expired'],choices)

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

    def run_next(self,*,alternative=False):
        job = self.queue.waiting.popleft()
        if alternative:
            job['mediaRecovery'] = True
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

    def test_queued_404_reports_the_exact_request(self):
        original=self.net.files.copy()
        init='https://cdn.example.org/watch/start.mp4'
        part='https://cdn.example.org/segment.m4s'
        audio_init='https://audio.example.org/start.mp4'
        audio_part='https://audio.example.org/segment.m4s'
        for url,stage,label in [(ROOT,'master','Master playlist'),
                                (self.mid,'video_playlist','Video playlist'),
                                (self.audio,'audio_playlist','Audio playlist'),
                                (init,'video_init','Video initialization'),
                                (part,'video_segment','Video segment 1'),
                                (audio_init,'audio_init','Audio initialization'),
                                (audio_part,'audio_segment','Audio segment 1')]:
            with self.subTest(stage=stage):
                self.net.files=dict(original)
                self.net.files.update({key:b'fixture' for key in (init,part,audio_init,audio_part)})
                self.queue.action(self.submit(self.select()))
                self.net.requests.clear()
                self.net.files[url]=lambda:Response(b'private',404)
                job=self.run_next()
                self.assertEqual(self.net.requests[-1],url)
                self.assertEqual(self.net.requests.count(url),1)
                self.assertTrue(job['retry'])
                self.assertIn('HTTP 404',job['state'])
                self.assertIn(label,job['state'])
                issue=self.queue.action(dict(op='status'))['jobs'][0]['hlsFailure']
                self.assertEqual(issue['stage'],stage)
                self.assertEqual(issue.get('segment'),1 if stage.endswith('segment') else None)
                self.assertFalse(issue['sentOrigin'])
                self.assertEqual(issue['otherHost'],url==self.audio)
                self.assertEqual(issue['hasQuery'],url==ROOT)
                self.assertEqual(issue['status'],404)
                log=pocket.log_entry(dict(event='transfer_hls',result='failed',**issue),0)
                for private in ('example.org','private','https:',job['ticket']):
                    self.assertNotIn(private,log.decode()+job['state'])
                self.assertFalse(self.queue.history or self.queue.receipts or self.library.exists())

    def test_first_segment_site_retry_and_resume(self):
        site='https://page.example.org'
        first,second,_=self.segment_fixture(3)
        third='https://other.example.org/p2.ts'
        self.net.files[self.mid]=self.net.files[self.mid].replace(b'p2.ts',third.encode())
        self.source.update(retryOrigin=site,retry410=True)
        self.queue.action(dict(op='settings',hlsParallel=1))
        self.net.origin=lambda url:site if url in (first,second) and first in self.net.requests else None
        self.net.files[first]=lambda:Response(b'first',410 if self.net.requests.count(first)==1 else 200)
        self.net.files[second]=lambda:Response(b'error',503)
        self.net.files[third]=b'third'
        self.queue.action(self.submit(self.select(0)))
        self.assertEqual(self.net.sent,[(self.mid,None)])
        with patch.object(hls,'retry_pause') as pause:
            failed=self.run_next()
            pause.assert_called_once()
        self.assertEqual(self.net.sent,[(self.mid,None)]*2+[(first,None),(first,site),(second,site)])
        self.assertTrue(self.queue.summary(failed)['retried410'])
        self.assertEqual((failed['segmentsDone'],failed['received']),(1,5))
        self.net.files[second]=b'second'
        self.retry(failed)
        with patch.object(hls,'run_assembly',side_effect=OSError) as assemble:
            resumed=self.run_next()
            assemble.assert_called_once()
        self.assertEqual(self.net.sent[-3:],[(self.mid,None),(second,site),(third,None)])
        self.assertTrue(self.queue.summary(resumed)['retried410'])
        self.assertNotIn(site,json.dumps(self.queue.summary(resumed)))

    def test_first_segment_retry_after_master_renders_verified_save(self):
        first,=self.segment_fixture(1)
        site='https://page.example.org'
        video=self.video_segment('320x240')
        self.net.files[ROOT]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=400000,RESOLUTION=320x240\nmid.m3u8\n'
        self.net.files[first]=lambda:Response(b'gone',410) if self.net.requests.count(first)==1 else Response(video)
        self.net.origin=lambda url:site if url==first and first in self.net.requests else None
        self.queue.action(dict(op='settings',minimum=1,hlsParallel=10))
        self.source.update(url=ROOT,retryOrigin=site,retry410=True)
        variant,=self.queue.action(self.source)['options']
        selected,=self.queue.action(dict(self.approval,op='reviewHls',choice=variant['choice'],
                                         id='example',retryOrigin=site,retry410=True))['options']
        self.assertFalse(selected['sharedHosts'])
        self.assertEqual(self.net.requests,[ROOT,self.mid])
        self.queue.action(self.submit(selected))
        with patch.object(hls,'retry_pause') as pause:
            saved=self.run_next()
            pause.assert_called_once()
        self.assertIn('filename',saved,saved['state'])
        self.assertEqual(self.net.sent,[(ROOT,None),(self.mid,None)]*2+[(first,None),(first,site)])
        self.assertEqual(len(self.queue.receipts),1)
        self.assertTrue(self.queue.history[0]['retried410'])
        self.assertEqual(pocket.verify(self.library/saved['filename'],1)['height'],240)

    def test_first_segment_retry_boundaries(self):
        site='https://page.example.org'
        for field in (dict(retry410=True),dict(retry410=1,retryOrigin=site),dict(retry410=True,pageOrigin=site)):
            with self.assertRaisesRegex(hls.Problem,'retry410'):
                self.queue.action(dict(self.source,**field))
        self.assertFalse(self.net.requests)
        for case in ('off','other','late','init','404','denied','repeat'):
            with self.subTest(case=case),patch.object(hls,'retry_pause') as pause:
                self.net.sent.clear()
                self.net.requests.clear()
                first,second=self.segment_fixture(2)
                self.queue.action(dict(op='settings',hlsParallel=10 if case=='repeat' else 1))
                self.source.update(retryOrigin=site,retry410=case!='off')
                target=first
                if case=='other':
                    target='https://other.example.org/p0.ts'
                    self.net.files[self.mid]=self.net.files[self.mid].replace(b'p0.ts',target.encode())
                if case=='late':
                    self.net.files[first]=b'data'
                    target=second
                if case=='init':
                    self.net.files[self.mid]=self.net.files[self.mid].replace(b'#EXTINF:1,',b'#EXT-X-MAP:URI="init.mp4"\n#EXTINF:1,',1)
                    self.net.files[self.mid.replace('mid.m3u8','init.mp4')]=b'init'
                self.net.origin=lambda url:site if case=='repeat' and self.net.requests.count(url) and url==target else None
                status={'denied':403,'404':404}.get(case,410)
                self.net.files[target]=lambda:Response(b'gone',status)
                self.queue.action(self.submit(self.select(0)))
                # Do not retain an origin for a destination that cannot
                # qualify, even though the transfer has a second guard.
                expected_site=None if case in ('off','other','init') else site
                self.assertEqual(self.queue.waiting[0]['hls'].segment_origin,expected_site)
                job=self.run_next()
                expected=int(case=='repeat')
                self.assertEqual(pause.call_count,expected)
                self.assertEqual(self.net.requests.count(target),1+expected)
                self.assertEqual(job['hlsFailure']['status'],status)
                self.assertEqual(job['hlsFailure']['sentOrigin'],bool(expected))
                self.assertEqual([s for _,s in self.net.sent if s],[site]*expected)
                if case=='repeat':
                    self.assertNotIn(second,self.net.requests)
                    self.assertTrue(self.select(0).get('gone'))
                self.queue.action(dict(op='clearInactive',tickets=[job['ticket']]))

    def test_gone_segment_survives_playlist_alias_but_not_a_new_address(self):
        url=self.mid.replace('mid.m3u8','clip.ts?sig=one')
        self.net.files[self.mid]=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\na.ts\n#EXTINF:1,\nclip.ts?sig=one\n#EXT-X-ENDLIST\n'
        self.net.files[self.mid.replace('mid.m3u8','a.ts')]=b'a'
        self.net.files[url]=lambda:Response(b'gone',410)
        self.source.update(url=self.mid,height=720,retryOrigin='https://page.example.org')
        self.queue.action(dict(op='settings',hlsParallel=1))
        self.queue.action(self.submit(self.select(0)))
        failed=self.run_next()
        self.assertIn('HTTP 410',failed['state'])
        self.assertIn('Video segment 2',failed['state'])
        self.assertEqual(self.net.requests.count(url),1)
        issue=self.queue.summary(failed)['hlsFailure']
        self.assertEqual((issue['status'],issue['segment'],issue['sentOrigin']),(410,2,False))
        self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
        self.net.requests.clear()
        self.source.update(url=self.mid+'?new=1')
        self.net.files[self.source['url']]=self.net.files[self.mid]
        same=self.select(0)
        self.assertTrue(same.get('gone'))
        self.assertNotIn('sig=',json.dumps([same,self.queue.summary(failed)]))
        self.net.origin=self.source.pop('retryOrigin')
        self.source.update(pageOrigin=self.net.origin)
        self.assertFalse(self.select(0).get('gone'))
        self.net.origin=None
        self.source.pop('pageOrigin')
        self.net.files[self.source['url']]=self.net.files[self.mid].replace(b'sig=one',b'sig=two')
        self.assertFalse(self.select(0).get('gone'))
        self.queue.action(dict(op='clearInactive',tickets=[failed['ticket']]))
        self.net.files[self.source['url']]=self.net.files[self.mid]
        self.assertFalse(self.select(0).get('gone'))
        self.assertEqual(self.net.requests,[self.source['url']]*4)

    def test_parallel_404_preserves_failing_segment_and_origin_scope(self):
        self.source.update(url=self.mid,height=720,pageOrigin='https://watch.example.org')
        self.net.origin=self.source['pageOrigin']
        self.net.files[self.mid]=(b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\na.ts\n'
            b'#EXTINF:1,\nhttps://parts.example.org/b.ts?private=1\n#EXT-X-ENDLIST\n')
        self.net.files['https://cdn.example.org/watch/a.ts']=b'a'
        self.net.files['https://parts.example.org/b.ts?private=1']=lambda:Response(b'missing',404)
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertIn('Video segment 2',job['state'])
        issue=pocket.Queue.summary(job)['hlsFailure']
        self.assertEqual(issue['segment'],2)
        self.assertTrue(issue['sentOrigin'] and issue['otherHost'] and issue['hasQuery'])
        self.assertFalse(issue['playlistQuery'])
        self.assertNotIn('private',json.dumps(issue))
        # The other parallel reader may have committed a contiguous prefix
        # before the 404 arrived. Only that completed byte can survive.
        if job['received']:
            self.assertEqual((job['received'],job['segmentsDone']),(1,1))
            self.assertEqual((Path(job['partial'].name)/'track0').read_bytes(),b'a')
        else:
            self.assertNotIn('partial',job)
        self.assertNotIn('hlsFailure',self.queue.action(dict(op='retry',version=3,id=job['id'],
                                                           ticket=job['ticket']))['jobs'][0])

    def test_assembly_keeps_relative_segment_path(self):
        self.fixtures()
        base='https://cdn.example.org/watch/'
        url=base+'v//hi.m3u8?list=x'
        self.source.update(url=url,height=1080)
        self.net.files[url]=re.sub(rb'(hi\d+.ts)',rb'parts//\1?piece=y',self.net.files[base+'hi.m3u8'])
        for i in range(4):
            name=f'hi{i}.ts'
            self.net.files[base+'v//parts//'+name+'?piece=y']=self.net.files[base+name]
            self.net.files[base+'v/parts/'+name+'?piece=y']=lambda:Response(b'missing',404)
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertIn('filename',job,job['state'])
        self.assertEqual(job['segmentsDone'],4)
        self.assertEqual(pocket.verify(self.library/job['filename'],1)['height'],1080)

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
        estimates = []
        def reserve(fd,start,size):
            job, = self.queue.active.values()
            estimates.append((job.get('projectedBytes'),job.get('projectedVideoBytes')))
            calls.append((start,size,bodies[-1].tell()))
            if len(calls)==4:
                raise OSError(errno.EDQUOT,'fixture')
        # Let the worker run synchronously, starting with the queue unpaused.
        self.queue.pause_queue(False)
        with patch.object(hls.os,'posix_fallocate',reserve),patch.object(self.queue,'pump'):
            job = self.run_next()
        self.assertEqual(calls,[(0,4,0),(4,6,0),(0,3,0),(3,5,0)])
        self.assertEqual(estimates,[(None,None)]*4)
        self.assertEqual([body.tell() for body in bodies],[4,6,3,0])
        self.assertIn('quota',job['spaceError'])
        self.assertTrue(self.queue.paused)
        self.assertEqual(self.queue.waiting[0]['ticket'],ticket)
        self.assertNotIn('partial',job)
        self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
        self.queue.action(dict(op='settings',preallocate=False))
        with patch.object(hls.os,'posix_fallocate') as allocate,patch.object(
                hls,'run_assembly',side_effect=OSError) as assemble:
            job = self.run_next()
        allocate.assert_not_called()
        assemble.assert_called_once()
        self.assertEqual(job['received'],18)
        self.assertEqual(job['projectedBytes'],18)
        self.assertNotIn('projectedVideoBytes',job)
        self.assertEqual([body.tell() for body in bodies[4:]],[4,6,3,5])

    def segment_fixture(self,count):
        self.source.update(url=self.mid,height=720)
        self.net.files[self.mid]=(b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n'+
            b''.join(f'#EXTINF:1,\np{i}.ts\n'.encode() for i in range(count))+b'#EXT-X-ENDLIST\n')
        return list(hls.parse(self.net.files[self.mid],self.mid).segments)

    def test_video_eta_does_not_predict_audio_lengths(self):
        estimates = []
        queue = self.queue
        class Part(Response):
            def read1(self,n):
                job, = queue.active.values()
                row = queue.summary(job)
                estimates.append((row.get('projectedVideoBytes'),row.get('projectedBytes')))
                return super().read1(n)
        playlist = TRACK.replace(b'../segment.m4s',b'p0.m4s\n#EXTINF:1.5,\np1.m4s\n#EXTINF:1.5,\np2.m4s')
        for url,sizes in ((self.mid,(4,100,200,60)),(self.audio,(3,10,20,6))):
            self.net.files[url] = playlist
            track = hls.parse(playlist,url)
            for piece,size in zip((track.init,*track.segments),sizes):
                self.net.files[piece] = lambda size=size:Part(b'x'*size)
        queue.action(dict(op='settings',hlsParallel=1))
        queue.action(self.submit(self.select()))
        with patch.object(hls,'run_assembly',side_effect=OSError):
            job = self.run_next()
        self.assertEqual(estimates,[(None,None),(304,None),(454,None),(364,None),
                                    (None,None),(None,397),(None,412),(None,403)])
        self.assertEqual(job['received'],403)

    def test_estimated_size_uses_segment_headers_without_counting_inflight_bytes_twice(self):
        urls = self.segment_fixture(3)
        projections = []
        queue = self.queue
        class Part(Response):
            def read1(self,n):
                job, = queue.active.values()
                projections.append(queue.summary(job).get('projectedBytes'))
                return super().read1(n)
        for url,size in zip(urls,(100,200,60)):
            self.net.files[url] = lambda size=size:Part(b'x'*size)
        self.queue.action(dict(op='settings',hlsParallel=1))
        self.queue.action(self.submit(self.select(0)))
        with patch.object(hls,'run_assembly',side_effect=OSError):
            job = self.run_next()
        self.assertEqual(projections,[300,450,360])
        self.assertEqual(job['received'],360)
        self.assertNotIn('projectedBytes',self.queue.summary(job))

    def test_parallel_segment_window_and_ordered_reservations(self):
        for workers in (1,2,10):
            urls=self.segment_fixture(workers+2)
            chunks=[bytes([i])*(i+1) for i in range(len(urls))]
            expected=b''.join(chunks)
            entered=[]
            finished=[]
            allocations=[]
            lock=threading.Lock()
            wave=threading.Barrier(workers,timeout=4)
            released=threading.Event()
            class Piece(Response):
                def read1(self,n):
                    i=self.getvalue()[0]
                    with lock:
                        entered.append((i,len(allocations)))
                    if i<workers:
                        try:
                            wave.wait()
                        except threading.BrokenBarrierError:
                            raise AssertionError('Too few active readers') from None
                        if i==0 and workers>1 and not released.wait(4):
                            raise AssertionError('No overlapping segment')
                    with lock:
                        finished.append(i)
                    if i==workers-1:
                        released.set()
                    return super().read1(n)
            for url,data in zip(urls,chunks):
                self.net.files[url]=lambda data=data:Piece(data)
            def inspect(args,**kwargs):
                self.assertEqual(Path(args[args.index('-i')+1]).read_bytes(),expected)
                raise OSError('stop after assembled input')
            with self.subTest(workers=workers):
                self.queue.action(self.submit(self.select(0)))
                self.queue.action(dict(op='settings',hlsParallel=workers,preallocate=True))
                with patch.object(hls.threading,'Thread',wraps=threading.Thread) as threads, \
                        patch.object(pocket,'reserve_video',lambda f,start,end:allocations.append((start,end))), \
                        patch.object(hls,'run_assembly',side_effect=inspect), \
                        patch.object(pocket,'tls_context',wraps=pocket.tls_context) as contexts, \
                        patch.object(self.queue.pacer,'reserve',wraps=self.queue.pacer.reserve) as pacing:
                    job=self.run_next()
                contexts.assert_called_once_with()
                self.assertEqual({call.args[1] for call in pacing.call_args_list},{workers})
                self.assertEqual(threads.call_count,workers-1)
                self.assertIn('assemble',job['state'])
                self.assertEqual(sorted(finished),list(range(len(chunks))))
                self.assertTrue(all(n>i for i,n in entered))
                self.assertEqual(sorted(i for i,n in entered[:workers]),list(range(workers)))
                if workers>1:
                    self.assertLess(finished.index(workers-1),finished.index(0))
                self.assertEqual(allocations,[(sum(map(len,chunks[:i])),sum(map(len,chunks[:i+1])))
                                               for i in range(len(chunks))])
                self.assertEqual(job['received'],len(expected))
                self.assertEqual(job['segmentsDone'],len(chunks))
                self.assertEqual(job['projectedBytes'],len(expected))
                self.assertEqual(pocket.Queue.summary(job)['hlsParallel'],workers)

    def test_parallel_resume_drops_completed_ranges_after_a_hole(self):
        urls=self.segment_fixture(4)
        later=threading.Event()
        class Gap(Response):
            def read1(self,n):
                if self.tell():
                    if not later.wait(4):
                        raise AssertionError('Expected the third segment to finish')
                    raise ConnectionResetError()
                return super().read1(1)
        def last():
            # With two workers and the second response held open, the
            # fourth request proves that the third finished writing.
            later.set()
            return Response(b'four')
        self.net.files.update(dict(zip(urls,[b'first',lambda:Gap(b'second'),b'third',last])))
        self.queue.action(dict(op='settings',hlsParallel=2,preallocate=True))
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertTrue(later.is_set())
        self.assertEqual(job['hlsFailure']['segment'],2)
        self.assertEqual((job['segmentsDone'],job['received']),(1,5))
        folder=Path(job['partial'].name)
        self.assertEqual((folder/'track0').read_bytes(),b'first')
        self.retry(job)
        self.net.requests.clear()
        self.net.files[urls[1]]=b'second'
        def inspect(args,**kwargs):
            self.assertEqual((folder/'track0').read_bytes(),b'firstsecondthirdfour')
            raise OSError('stop at assembly')
        with patch.object(hls,'run_assembly',side_effect=inspect) as assemble:
            self.run_next()
            assemble.assert_called_once()
        self.assertCountEqual(self.net.requests,[self.mid,*urls[1:]])
        self.assertFalse(folder.exists())

    def test_parallel_pause_and_cancel(self):
        for cancel in (False,True):
            urls=self.segment_fixture(4)
            arrived=threading.Barrier(3,timeout=5)
            release=threading.Event()
            held=threading.Event()
            paused=set()
            lock=threading.Lock()
            class Ready(threading.Event):
                def wait(self,timeout=None):
                    with lock:
                        paused.add(threading.get_ident())
                        if len(paused)==2:
                            held.set()
                    return super().wait(timeout)
            class Piece(Response):
                def read1(self,n):
                    if self.tell()==0:
                        arrived.wait()
                        release.wait(5)
                    return super().read1(1)
            for index,url in enumerate(urls):
                self.net.files[url]=(lambda:Piece(b'ab')) if index<2 else b'cd'
            self.queue.action(self.submit(self.select(0)))
            self.net.requests.clear()
            job,=self.queue.waiting
            ready=job['ready']=Ready()
            ready.set()
            thread=threading.Thread(target=self.run_next)
            with self.subTest(cancel=cancel),patch.object(hls,'run_assembly',side_effect=OSError) as assemble:
                thread.start()
                try:
                    arrived.wait()
                    ready.clear()
                    release.set()
                    self.assertTrue(held.wait(5))
                    self.assertEqual(job['received'],2)
                    self.assertEqual(job['segmentsDone'],0)
                    self.assertCountEqual(self.net.requests,[self.mid,*urls[:2]])
                    if cancel:
                        job['cancel'].set()
                    else:
                        ready.set()
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
                finally:
                    release.set()
                    ready.set()
                    thread.join(5)
                self.assertEqual(job['received'],2 if cancel else 8)
                self.assertEqual(job['segmentsDone'],0 if cancel else 4)
                self.assertEqual(assemble.called,not cancel)
                self.assertNotIn('partial',job)

    def test_parallel_preallocation_counts_reserved_bytes_once(self):
        urls=self.segment_fixture(2)
        self.queue.action(dict(op='settings',hlsParallel=2,preallocate=True))
        self.queue.action(self.submit(self.select(0)))
        release=threading.Event()
        class Waiting(Response):
            def read1(self,n):
                release.wait(4)
                return super().read1(n)
        self.net.files.update({urls[0]:lambda:Waiting(b'a'*40),urls[1]:b'b'*10})
        free=[100]
        checks=[]
        def allocate(fd,start,length):
            free[0]-=length
        def capacity(path,required):
            checks.append((required,free[0]))
            if len(checks)==2:
                release.set()
            if required>free[0]:
                raise hls.ReservationError('insufficient space')
        with patch.object(hls,'capacity',capacity),patch.object(hls.os,'posix_fallocate',allocate), \
                patch.object(hls,'run_assembly',side_effect=OSError):
            self.run_next()
        self.assertEqual(checks,[(80,100),(60,60),(50,50)])

    def test_parallel_space_and_size_limits_include_inflight_segments(self):
        urls=self.segment_fixture(3)
        for maximum in (7,8):
            started=threading.Event()
            release=threading.Event()
            class Waiting(Response):
                def read1(self,n):
                    started.set()
                    release.wait(5)
                    return super().read1(n)
            second=Response(b'5678')
            def respond():
                self.assertTrue(started.wait(5))
                return second
            self.net.files.update({urls[0]:lambda:Waiting(b'1234'),urls[1]:respond,urls[2]:b'9'})
            self.queue.action(self.submit(self.select(0)))
            # Keep the first read in flight until its sibling has reported failure.
            class Job(dict):
                def __setitem__(self,key,value):
                    super().__setitem__(key,value)
                    if key=='segmentFailed':
                        release.set()
            self.queue.waiting[0]=job=Job(self.queue.waiting[0])
            def free_space(path,required):
                if required>15:
                    raise hls.ReservationError('space for assembly')
            with self.subTest(maximum=maximum),patch.object(hls,'MAX_MEDIA',maximum), \
                    patch.object(hls,'capacity',free_space):
                self.run_next()
            self.assertTrue(release.is_set())
            self.assertEqual(second.tell(),0)
            self.assertNotIn(urls[2],self.net.requests)
            self.assertNotIn('partial',job)
            if maximum==7:
                self.assertIn('size limit',job['state'])
            else:
                self.assertIn('space',job['spaceError'])
                self.assertIs(self.queue.waiting[0],job)

    def test_short_reads_spend_each_bandwidth_reservation_once(self):
        # A single TLS read may deliver only a fraction of the allowed slice.
        raw=bytes(range(256))*1024
        class ShortRead(Response):
            def read1(self,n):
                return super().read1(min(n,16384))

        self.source.update(url=self.mid,height=720)
        self.net.files[self.mid]=TRACK.replace(b'#EXT-X-MAP:URI="start.mp4"\n',b'')
        self.net.files['https://cdn.example.org/segment.m4s']=lambda:ShortRead(raw)
        self.queue.action(self.submit(self.select(0)))
        job=self.queue.waiting[0]
        self.queue.pacer=pocket.Pacer(clock=lambda:self.now)
        self.queue.pacer.set_rate(2048)
        def wait(delay):
            self.now+=delay
            return False
        def inspect(args,**kwargs):
            self.assertEqual(Path(args[args.index('-i')+1]).read_bytes(),raw)
            raise OSError('stop before assembly')
        with patch.object(job['cancel'],'wait',wait),patch.object(hls,'run_assembly',side_effect=inspect):
            result=self.run_next()
        self.assertIn('assemble',result['state'])
        self.assertEqual(result['received'],len(raw))
        self.assertEqual(self.now,len(raw)/(2048*1024))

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
        # No retained bytes means the next attempt starts at zero.
        self.assertEqual(job['received'],0)
        self.assertEqual(job['segmentsDone'],0)
        for limit in (7,8,9):
            self.net.requests.clear()
            with patch.object(hls,'MAX_MEDIA',limit),patch.object(hls,'run_assembly',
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
                        '-f','lavfi','-i','sine=frequency=523:sample_rate=48000:duration=4,afade=t=out:st=3.75:d=0.1',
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

    def retry(self,job):
        return self.queue.action(dict(op='retry',id=job['id'],ticket=job['ticket'],version=3))

    def test_resume_verified_tracks_after_interruptions(self):
        self.fixtures()
        self.queue.action(dict(op='settings',hlsParallel=1,preallocate=True))
        self.queue.action(self.submit(self.select()))
        video=hls.parse(self.net.files[self.mid],self.mid)
        audio=hls.parse(self.net.files[self.audio],self.audio)
        for track,index in [(video,2),(audio,1)]:
            url=track.segments[index]
            part=self.net.files[url]
            self.net.files[url]=lambda:Response(part[:-8],**{'Content-Length':str(len(part))})
            job=self.run_next()
            self.net.files[url]=part
            completed=[video.init,*video.segments[:2]] if track is video else [
                video.init,*video.segments,audio.init,audio.segments[0]]
            retained=sum(len(self.net.files[k]) for k in completed)
            self.assertTrue(self.queue.summary(job)['resumable'],job['state'])
            self.assertEqual(job['received'],retained)
            self.assertEqual(job['segmentsDone'],2 if track is video else 5)
            self.assertEqual(sum(p.stat().st_size for p in Path(job['partial'].name).iterdir()),retained)
            if track is audio:
                self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio,*video.segments[2:],audio.init,*audio.segments[:2]])
            self.now+=hls.REVIEW_SECONDS+1
            self.net.requests.clear()
            resumed,=self.retry(job)['jobs']
            self.assertEqual(resumed['received'],retained)
            self.assertFalse(self.retry(job)['added'])
        job=self.run_next()
        self.assertIn('filename',job,job['state'])
        self.assertEqual(self.net.requests,[ROOT,self.mid,self.audio,*audio.segments[1:]])
        self.assertEqual(job['segmentsDone'],job['hls'].segments)
        self.assertNotIn('partial',job)

    def interrupted(self):
        urls=self.segment_fixture(3)
        self.queue.action(dict(op='settings',hlsParallel=1))
        self.net.files.update(dict(zip(urls,[b'abc',lambda:Response(b'stop',502),b'end'])))
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertTrue(self.queue.summary(job)['resumable'],job['state'])
        self.net.requests.clear()
        return job

    def test_503_resumes_verified_hls_prefix_on_the_original_ticket(self):
        urls = self.segment_fixture(3)
        self.queue.action(dict(op='settings',hlsParallel=1))
        now = 100
        self.queue.monotonic = lambda:now
        self.queue.random_fraction = lambda:0
        self.net.files.update(dict(zip(urls,[b'abc',lambda:Response(b'wait',503),b'end'])))
        ticket, = self.queue.action(self.submit(self.select(0)))['added']
        job = self.run_next()
        self.assertEqual((job['state'],job['received'],job['segmentsDone']),('Queued',3,1))
        self.assertEqual(list(self.queue.waiting),[job])
        self.assertFalse(self.queue.failed or self.queue.active)
        self.assertEqual((Path(job['partial'].name)/'track0').read_bytes(),b'abc')
        self.net.files[urls[1]] = b'middle'
        self.net.requests.clear()
        self.queue.pause_queue(False)
        now += 29
        self.queue.pump()
        self.assertFalse(self.queue.active)
        now += 1
        with patch.object(pocket.threading.Thread,'start'):
            self.queue.pump()
        def assemble(item,path,*args):
            path.write_bytes(path.with_name('track0').read_bytes())
        with patch.object(hls,'assemble',side_effect=assemble),patch.object(hls,'verify'), \
             patch.object(pocket,'verify',return_value=dict(height=720,width=1280,codec_name='h264')):
            self.queue.run(job)
        self.assertEqual(self.net.requests,[self.mid,*urls[1:]])
        self.assertEqual((self.library/job['filename']).read_bytes(),b'abcmiddleend')
        self.assertEqual([item['ticket'] for item in self.queue.history],[ticket])
        self.assertFalse(self.queue.failed or self.queue.site_holds)

    def test_init_checkpoint_and_approved_unknown_height_survive_site_retry(self):
        self.source.update(url=self.mid,height=None)
        self.queue.action(dict(op='settings',hlsParallel=1))
        now = 100
        self.queue.monotonic = lambda:now
        self.queue.random_fraction = lambda:0
        init,segment = 'https://cdn.example.org/watch/start.mp4','https://cdn.example.org/segment.m4s'
        self.net.files.update({init:b'init',segment:lambda:Response(b'wait',429)})
        self.queue.action(self.submit(self.select(0),override=True))
        job = self.run_next()
        self.assertEqual((job['state'],job['received'],job['segmentsDone']),('Queued',4,0))
        self.assertEqual((Path(job['partial'].name)/'track0').read_bytes(),b'init')
        self.net.files[segment] = b'frames'
        self.net.requests.clear()
        now += 30
        self.queue.pause_queue(False)
        with patch.object(pocket.threading.Thread,'start'):
            self.queue.pump()
        with patch.object(hls,'assemble',side_effect=lambda j,p,*args:p.write_bytes(p.with_name('track0').read_bytes())), \
             patch.object(hls,'verify'),patch.object(hls,'sample_segment',return_value=None), \
             patch.object(pocket,'verify',return_value=dict(height=360,width=640,codec_name='h264')):
            self.queue.run(job)
        self.assertEqual(self.net.requests,[self.mid,segment])
        self.assertIn('filename',job,job['state'])
        self.assertEqual((self.library/job['filename']).read_bytes(),b'initframes')
        self.assertIsNone(job['height'])
        self.assertEqual(self.queue.history[0]['height'],360)

    def test_resume_rejects_changed_playlist_bytes_and_permission(self):
        for change in ('playlist','bytes','permission'):
            job=self.interrupted()
            folder=Path(job['partial'].name)
            if change=='permission':
                for rights in (False,True):
                    self.queue.action(dict(op='settings',rights=rights))
                with self.assertRaisesRegex(pocket.Problem,'Review HLS'):
                    self.retry(job)
                self.queue.action(dict(op='clearInactive',tickets=[job['ticket']]))
            else:
                if change=='playlist':
                    self.net.files[self.mid]+=b'#different'
                else:
                    (folder/'track0').write_bytes(b'xyz')
                self.retry(job)
                result=self.run_next()
                self.assertIn('changed',result['state'])
                self.assertFalse(self.queue.summary(result)['resumable'])
                self.assertEqual(self.net.requests,[self.mid])
            self.assertFalse(folder.exists())
            self.assertFalse(self.queue.history or self.queue.receipts)

    def test_exit_releases_partial_tracks_after_persisting_only_the_choice(self):
        job=self.interrupted()
        folder=Path(job['partial'].name)
        self.browser=False
        self.queue.tick(1)
        self.queue.tick(62)
        self.assertTrue(self.queue.stopping)
        self.assertFalse(folder.exists())
        self.assertEqual(json.loads((self.directory/'pending.json').read_text()),{'example':720})

    def test_clear_partials_preserves_attempts_and_protects_newer_work(self):
        job=self.interrupted()
        folder=Path(job['partial'].name)
        clear=dict(op='clearPartials',tickets=[job['ticket']])
        for invalid in [clear,dict(clear,approved=False),dict(clear,approved=1),dict(clear,approved=True,path='other')]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(invalid)
            self.assertTrue(folder.exists())
        clear['approved']=True
        new,=self.retry(job)['jobs']
        self.assertEqual(self.queue.action(clear)['jobs'][0]['partialBytes'],3)
        self.assertTrue(folder.exists())
        clear.update(tickets=[new['ticket']])
        active=self.queue.waiting.popleft()
        self.queue.active[active['id']]=active
        self.queue.action(clear)
        self.assertTrue(folder.exists())
        self.queue.waiting.append(self.queue.active.pop(active['id']))
        for _ in range(2):
            row,=self.queue.action(clear)['jobs']
            self.assertEqual((row['received'],row['segmentsDone'],row['partialBytes']),(0,0,0))
            self.assertFalse(row['resumable'] or folder.exists())
        again=self.run_next()
        self.assertEqual(self.net.requests[1],self.mid.replace('mid.m3u8','p0.ts'))
        self.assertTrue(self.queue.summary(again)['resumable'])
        clear['tickets']=[again['ticket']]
        failed,=self.queue.action(clear)['jobs']
        self.assertTrue(failed['retry'])
        self.assertFalse(failed['resumable'] or failed['partialBytes'])

    def test_first_segment_sample(self):
        self.fixtures()
        for name,height,audio in [('hi',1080,True),('mux',720,True),('mid',720,False),('en',None,True)]:
            with self.subTest(name=name):
                url=self.audio if name=='en' else self.mid.replace('mid.m3u8',name+'.m3u8')
                self.source.update(url=url,height=None)
                self.net.requests.clear()
                choice=self.select(0)
                if name!='en':
                    self.assertEqual(choice['segments'],4)
                self.queue.action(self.submit(choice,override=True))
                job,=self.queue.waiting
                self.assertNotIn('sample',pocket.Queue.summary(job))
                track=hls.parse(self.net.files[url],url)
                seen=[]
                def second_segment():
                    seen.append(pocket.Queue.summary(job))
                    raise OSError('stop synthetic transfer')
                self.net.files[track.segments[1]]=second_segment
                self.run_next()
                sample,=seen
                self.assertEqual(sample['segmentsDone'],1)
                self.assertIsNone(sample['height'])
                self.assertEqual(sample.get('sample'),dict(height=height,audio=audio))
                prefix=[url,url]+([track.init] if track.init else [])+[track.segments[0]]
                self.assertEqual(self.net.requests[:len(prefix)],prefix)
                pending=self.net.requests[len(prefix):]
                self.assertIn(track.segments[1],pending)
                self.assertLessEqual(len(pending),2)
                self.assertTrue(set(pending)<=set(track.segments[1:3]))
                self.assertFalse(self.queue.history or self.queue.receipts or self.queue.records)

    def test_sample_is_bounded_and_optional(self):
        path=self.directory/'track0'
        path.write_bytes(b'x'*(4*1024*1024+1))
        with patch.object(subprocess,'check_output',side_effect=subprocess.TimeoutExpired('ffprobe',3)) as probe:
            self.assertIsNone(hls.sample_segment(path,'mpegts'))
            args=probe.call_args.args[0]
            self.assertEqual(args[args.index('-protocol_whitelist')+1],'pipe')
            self.assertEqual(args[-1],'pipe:0')
            self.assertEqual(len(probe.call_args.kwargs['input']),4*1024*1024)
            self.assertLessEqual(probe.call_args.kwargs['timeout'],3)
        with patch.object(subprocess,'check_output',return_value=b'not json'):
            self.assertIsNone(hls.sample_segment(path,'mpegts'))
        with patch.object(subprocess,'check_output',return_value=b'{"streams":[{"codec_type":"video","height":0}]}'):
            self.assertIsNone(hls.sample_segment(path,'mpegts'))

    def test_assembly_diagnostics_are_bounded_and_private(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            hls.run_assembly(['/usr/bin/python3','-c',
                "import sys; sys.stderr.buffer.write(b'first'+b'x'*1048576+b'No space left on device'); sys.exit(17)"])
        error=caught.exception
        self.assertEqual(error.returncode,17)
        self.assertLessEqual(len(error.stderr),16384)
        self.assertTrue(error.stderr.startswith(b'first'))
        self.assertEqual(hls.assembly_error(error.stderr),'space')
        for message,reason in [(b"Stream map '0:V' matches no streams.",'missing_video'),
                               (b"Stream map '1:a' matches no streams.",'missing_audio'),
                               (b'Permission denied','access'),(b'Invalid DTS','timing'),
                               (b'Packet corrupt','corrupt'),(b'Could not find tag for codec','codec'),
                               (b'moov atom not found','format'),(b'private','unknown')]:
            with self.subTest(reason=reason):
                self.assertEqual(hls.assembly_error(message),reason)
        url,=self.segment_fixture(1)
        self.net.files[url]=b'content'
        for failure,kind,code in [(subprocess.TimeoutExpired('private',600),'timeout',None),
                                  (OSError('private'),'launch',None),
                                  (subprocess.CalledProcessError(5,'private',stderr=b'/private/file.mp4'),'unknown',5),
                                  (error,'space',17)]:
            self.queue.action(self.submit(self.select(0)))
            with self.subTest(kind=kind),patch.object(hls,'run_assembly',side_effect=failure):
                job=self.run_next()
                issue=self.queue.summary(job)['hlsFailure']
                self.assertEqual((issue['stage'],issue['assembly'],issue['videoFormat']),('assembly',kind,'mpegts'))
                self.assertEqual(issue.get('ffmpegExit'),code)
                record=pocket.log_entry(dict(event='transfer_hls',result='failed',**issue),0)
                self.assertNotIn('private',record.decode()+job['state'])
                self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
        for key,value in [('assembly','private'),('videoFormat','private'),('audioFormat','private'),
                          ('ffmpegExit',256),('ffmpegExit',True),('gone',1),('timingMode','private'),
                          ('aacRateHz',7999),('aacRateHz',96001),('aacPeakMs',True),
                          ('aacEndMs',hls.MAX_SECONDS*1000+1),('aac48PeakMs',True)]:
            with self.subTest(key=key),self.assertRaises(pocket.Problem):
                pocket.log_entry({'event':'transfer_hls',key:value},0)

    def test_transport_stream_with_initialization_tables(self):
        self.fixtures()
        high=self.mid.replace('mid.m3u8','hi.m3u8')
        first=high.replace('hi.m3u8','hi0.ts')
        data=self.net.files[first]
        self.assertEqual([data[i] for i in (0,188,376,564)],[0x47]*4)
        # FFmpeg places an SDT before the PAT and PMT. Put the two
        # initialization packets in a map and keep all PES packets.
        self.assertEqual(data[189:191],b'\x40\x00')
        self.net.files[high.replace('hi.m3u8','tables.bin')]=data[188:564]
        self.net.files[first]=data[564:]
        self.net.files[high]=self.net.files[high].replace(b'#EXTINF:',b'#EXT-X-MAP:URI="tables.bin"\n#EXTINF:',1)
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertIn('filename',job,job['state'])
        saved=self.library/job['filename']
        self.assertEqual(pocket.verify(saved,1)['height'],1080)
        for params in [('-map','0:v:0','-f','framemd5'),('-map','0:a:0','-c','copy','-f','adts')]:
            def payload(path):
                raw=self.ffmpeg('-i',path,*params,'-')
                return raw if params[-1]=='adts' else [s.split(b',')[-1] for s in raw.splitlines() if not s.startswith(b'#')]
            self.assertEqual(payload(saved),payload(self.directory/'1080.mp4'))

    # The success fixtures fade to silence before the final picture. AAC padding
    # and the deliberate offset in the repair cases can extend past it.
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
            if height is not None:
                self.assertNotIn('sample',job)
            self.assertNotIn('sample',self.queue.history[0])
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
                self.assertNotIn('sample',data)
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

    def test_copy_additional_video_codecs_and_verify_after_tags(self):
        self.queue.action(dict(op='settings',embedTags=True,minimum=1))
        for codec,encoder,height,opts in [
            ('hevc','libx265',2160,['-preset','ultrafast','-x265-params','pools=none:frame-threads=1:log-level=error']),
            ('av1','libaom-av1',360,['-cpu-used','8','-usage','realtime']),
            ('vp9','libvpx-vp9',360,['-deadline','realtime'])
        ]:
            with self.subTest(codec=codec):
                name=codec+'.m3u8'
                width=height*16//9
                self.ffmpeg('-f','lavfi','-i',f'color=c=blue:s={width}x{height}:r=8:duration=1',
                            '-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=1,afade=t=out:st=0.75:d=0.1',
                            '-c:v',encoder,'-threads:v','2',*opts,'-bf','0','-c:a','aac','-f','hls',
                            '-hls_time','1','-hls_playlist_type','vod','-hls_segment_type','fmp4',
                            '-hls_fmp4_init_filename',codec+'-init.mp4',name)
                for file in self.directory.glob(codec+'*'):
                    self.net.files['https://cdn.example.org/watch/'+file.name]=file.read_bytes()
                source=self.mid.replace('mid.m3u8',name)
                self.source.update(url=source,height=height)
                self.now+=1
                self.queue.action(self.submit(self.select(0),repeat=self.now-1))
                job=self.run_next()
                self.assertIn('tags embedded',job['state'])
                self.assertEqual(self.queue.history[0]['hlsCodec'],codec)
                final=self.library/job['filename']
                measured=pocket.verify(final,1)
                self.assertEqual((measured['codec_name'],measured['height']),(codec,height))
                track=hls.parse(self.net.files[source],source)
                original=self.directory/'original.mp4'
                original.write_bytes(b''.join(self.net.files[u] for u in (track.init,*track.segments)))
                def hashes(file):
                    packets=self.ffmpeg('-i',file,'-map','0:v','-map','0:a','-c','copy','-f','framehash','-')
                    return [line.split(b',')[-1] for line in packets.splitlines() if not line.startswith(b'#')]
                result=hashes(final)
                self.assertEqual(hashes(original),result)
                self.assertGreater(len(result),8)
                with self.assertRaisesRegex(hls.Problem,'codec mismatch'):
                    hls.verify(final,height,1,'h264')

    def video_segment(self,size):
        return self.ffmpeg('-f','lavfi','-i',f'testsrc2=size={size}:rate=25:duration=1',
                           '-f','lavfi','-i','sine=duration=1:sample_rate=48000,afade=t=out:st=0.75:d=0.1',
                           '-c:v','libx264','-threads:v','2','-preset','ultrafast','-g','25','-bf','0',
                           '-c:a','aac','-output_ts_offset','1','-f','mpegts','-')

    def test_portrait_labeled_by_pixel_height_passes_minimum_and_saves(self):
        segment,=self.segment_fixture(1)
        self.net.files[segment]=self.video_segment('500x1080')
        self.net.files[ROOT]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=500x1080\nmid.m3u8\n'
        self.source.update(url=ROOT,height=1080)
        option=self.select(0)
        self.assertEqual(option['height'],1080)
        self.queue.action(self.submit(option))
        job=self.run_next()
        self.assertEqual((job['height'],job['measuredWidth'],job['measuredHeight']),(1080,500,1080))
        self.assertEqual(self.queue.quality_history()[job['id']]['highest'],1080)

    def test_portrait_quality_preserves_dimensions_and_tags(self):
        self.queue.action(dict(op='settings',embeddingMode='detailed',pattern='{quality}-{height}'))
        segment,=self.segment_fixture(1)
        self.net.files[segment]=self.video_segment('1080x1920')
        self.net.files[ROOT]=MASTER.replace(b'hi.m3u8',b'mid.m3u8')
        self.source.update(url=ROOT,height=None)
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next()
        self.assertIn('tags embedded',job['state'])
        self.assertEqual(job['filename'],'1080p-1920.mp4')
        doc=json.loads((self.library/'1080p-1920.json').read_text())
        self.assertEqual((doc['selectedHeight'],doc['measured']['width'],doc['measured']['height']),(1080,1080,1920))
        saved,=self.queue.history
        self.assertEqual((saved['height'],saved['measuredWidth'],saved['measuredHeight']),(1080,1080,1920))
        self.assertEqual(doc['verifiedQuality'],1080)
        self.assertEqual(self.queue.quality_history()[job['id']]['highest'],1080)
        path=self.library/job['filename']
        embedded=json.loads(pocket.container_tags(path,[pocket.STRUCTURED_TAG])[pocket.STRUCTURED_TAG])
        self.assertEqual((embedded['selectedHeight'],embedded['measuredHeight'],embedded['verifiedQuality']),
                         (1080,1920,1080))
        hls.verify(path,1080,1)
        for height,width in [(720,None),(1080,1280),(1080,1080)]:
            with self.subTest(height=height,width=width):
                with self.assertRaises(hls.Problem) as caught:
                    hls.verify(path,height,1,expected_width=width)
                self.assertEqual(caught.exception.issue['reason'],'height_mismatch')
                self.assertEqual(caught.exception.issue['measuredWidth'],1080)
                pocket.log_entry(dict(event='transfer_hls',result='failed',**caught.exception.issue),0)

    def test_local_timestamp_repair_preserves_payload_and_rejects_jumps(self):
        self.queue.action(dict(op='settings',minimum=1))
        segment,=self.segment_fixture(1)
        self.source.update(height=240)
        original=self.video_segment('320x240')
        source=self.directory/'source.ts'
        source.write_bytes(original)
        # No B frames. Alter just one five-byte presentation timestamp in
        # a generated transport stream without changing its video payload.
        offsets=[]
        for pos in range(0,len(original),188):
            if not original[pos+1]&0x40:
                continue
            pes=pos+(5+original[pos+4] if original[pos+3]&32 else 4)
            if original[pes:pes+4]==b'\0\0\1\xe0':
                self.assertEqual(original[pes+7]&0xc0,0x80)
                offsets.append(pes+9)
        self.assertEqual(len(offsets),25)
        for distance in (4,1):
            data=bytearray(original)
            start,prior=offsets[8],offsets[8-distance]
            data[start:start+5]=original[prior:prior+5]
            self.net.files[segment]=bytes(data)
            self.net.requests.clear()
            self.queue.action(self.submit(self.select(0)))
            with patch.object(hls,'run_assembly',wraps=hls.run_assembly) as assemble:
                job=self.run_next()
            self.assertEqual(self.net.requests,[self.mid,self.mid,segment])
            self.assertEqual(assemble.call_count,2)
            for call in assemble.call_args_list:
                self.assertIn('-xerror',call.args[0])
                self.assertIn('-copyts',call.args[0])
            self.assertTrue(self.queue.summary(job)['timingRetry'])
            if distance==4:
                self.assertNotIn('filename',job)
                self.assertEqual(job['hlsFailure']['assembly'],'timing')
                self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
                continue
            self.assertIn('filename',job,job['state'])
            final=self.library/job['filename']
            for params in [('-map','0:v:0','-f','framemd5'),('-map','0:a:0','-c','copy','-f','adts')]:
                def payload(path):
                    raw=self.ffmpeg('-i',path,*params,'-')
                    return raw if params[-1]=='adts' else [s.split(b',')[-1] for s in raw.splitlines() if not s.startswith(b'#')]
                self.assertEqual(payload(final),payload(source))

    # Move a group of AAC frames early by editing only the PTS in its
    # transport header. The next group resumes the original sample clock.
    def early_audio(self,segment,ms):
        data=bytearray(segment)
        for pos in range(0,len(data),188):
            if not data[pos+1]&0x40:
                continue
            pes=pos+(5+data[pos+4] if data[pos+3]&32 else 4)
            if data[pes:pes+4]!=b'\0\0\1\xc0':
                continue
            self.assertEqual(data[pes+7]&0xc0,0x80)
            a,b,c,d,e=data[pes+9:pes+14]
            pts=((a&14)<<29)+(b<<22)+((c>>1)<<15)+(d<<7)+(e>>1)-ms*90
            data[pes+9:pes+14]=bytes([0x21|((pts>>29)&14),(pts>>22)&255,
                                      ((pts>>14)&254)|1,(pts>>7)&255,((pts<<1)&254)|1])
            return bytes(data)
        self.fail('Missing audio in generated segment')

    def test_first_aac_segment_repairs_start_without_moving_tracks(self):
        self.queue.action(dict(op='settings',hlsParallel=1))
        urls=self.segment_fixture(3)
        self.ffmpeg('-f','lavfi','-i','testsrc2=size=1280x720:rate=12:duration=3',
                    '-itsoffset','0.075','-f','lavfi','-i','sine=sample_rate=48000:duration=3,afade=t=out:st=2.75:d=0.1',
                    '-c:v','libx264','-threads:v','2','-preset','ultrafast','-g','12','-bf','0',
                    '-sc_threshold','0','-c:a','aac','-f','hls','-hls_time','1',
                    '-hls_playlist_type','vod','start.m3u8')
        parts=[(self.directory/f'start{i}.ts').read_bytes() for i in range(3)]
        clean=self.directory/'clean.ts'
        clean.write_bytes(b''.join(parts))

        self.net.files.update(zip(urls,parts))

        def transfer(delay_ms):
            # A delayed first PES makes the next one jump backwards.
            self.net.files[urls[0]]=self.early_audio(parts[0],-delay_ms)
            self.net.requests.clear()
            self.queue.action(self.submit(self.select(0)))
            with patch.object(hls,'run_assembly',wraps=hls.run_assembly) as assemble:
                job=self.run_next(alternative=True)
            self.assertTrue(job['timingRetry'])
            self.assertEqual(assemble.call_count,2)
            self.assertEqual(self.net.requests,[self.mid,self.mid,*urls])
            return job

        with patch.object(self.queue,'publish',wraps=self.queue.publish) as publish:
            failed=transfer(134)
            publish.assert_not_called()
            issue=failed['hlsFailure']
            self.assertEqual((issue['assembly'],issue['track'],issue['segment'],issue['deltaMs']),
                             ('timing','audio',1,-134))
            self.assertFalse(self.library.exists() or self.queue.records or self.queue.receipts)
            job=transfer(68)
            self.assertIn('filename',job,job.get('hlsFailure'))
            publish.assert_called_once()
        final=self.library/job['filename']
        self.assertEqual(list(self.library.glob('*.mp4')),[final])
        self.assertEqual(len(self.queue.records),1)
        hls.verify(final,720,3,'h264',1280)

        def decoded(path,track):
            raw=self.ffmpeg('-xerror','-i',path,'-map',f'0:{track}:0','-f','framemd5','-')
            return [line.split(b',')[-1] for line in raw.splitlines() if not line.startswith(b'#')]

        for track in ('v','a'):
            self.assertEqual(decoded(final,track),decoded(clean,track))
        self.assertEqual(self.ffmpeg('-i',final,'-map','0:a:0','-c','copy','-f','adts','-'),
                         self.ffmpeg('-i',clean,'-map','0:a:0','-c','copy','-f','adts','-'))

        def packet_times(path):
            raw=subprocess.check_output(['/usr/bin/ffprobe','-v','error','-show_entries',
                'packet=stream_index,pts_time,dts_time','-of','json',path],timeout=10)
            packets=json.loads(raw)['packets']
            # Normalize both tracks to video, retaining the intended audio delay.
            origin=next(float(p['dts_time']) for p in packets if p['stream_index']==0)
            return [[(float(p['pts_time'])-origin,float(p['dts_time'])-origin)
                     for p in packets if p['stream_index']==index] for index in (0,1)]

        expected=packet_times(clean)
        self.assertEqual([len(track) for track in expected],[36,142])
        self.assertAlmostEqual(expected[1][0][0],.053667,delta=.001)
        for actual,source in zip(packet_times(final),expected):
            self.assertEqual(len(actual),len(source))
            for (pts,dts),(source_pts,source_dts) in zip(actual,source):
                self.assertAlmostEqual(pts,source_pts,delta=.001)
                self.assertAlmostEqual(dts,source_dts,delta=.001)

    def test_aac_clock_repairs_later_overlaps_without_changing_packets(self):
        self.queue.action(dict(op='settings',minimum=1,hlsParallel=1))
        urls=self.segment_fixture(10)
        self.source.update(height=90)
        for rate in (44100,48000):
            name=f'audio-{rate}'
            self.ffmpeg('-f','lavfi','-i','testsrc2=size=160x90:rate=25:duration=10',
                        '-f','lavfi','-i',f'sine=duration=10:sample_rate={rate},afade=t=out:st=9.75:d=0.1',
                        '-c:v','libx264','-threads:v','1','-preset','ultrafast','-g','25','-bf','0',
                        '-c:a','aac','-output_ts_offset','1','-f','hls','-hls_time','1',
                        '-hls_playlist_type','vod',name+'.m3u8')
            parts=[(self.directory/f'{name}{i}.ts').read_bytes() for i in range(10)]
            source=self.directory/(name+'.ts')
            source.write_bytes(b''.join(parts))
            self.net.files.update(zip(urls,parts))
            self.net.files[urls[7]]=self.early_audio(parts[7],34)
            self.net.files[urls[8]]=self.early_audio(parts[8],68)
            self.net.requests.clear()
            self.queue.action(self.submit(self.select(0)))
            with patch.object(hls,'run_assembly',wraps=hls.run_assembly) as assemble:
                job=self.run_next()
            self.assertEqual(assemble.call_count,2)
            self.assertEqual(self.net.requests,[self.mid,self.mid,*urls])
            self.assertIn('filename',job,job.get('hlsFailure'))
            retry=assemble.call_args.args[0]
            self.assertIn('-copyts',retry)
            self.assertIn('-xerror',retry)
            self.assertNotIn('-bsf:v',retry)
            final=self.library/job['filename']
            hls.verify(final,90,10)
            def media(path):
                audio=self.ffmpeg('-i',path,'-map','0:a:0','-c','copy','-f','adts','-')
                raw=self.ffmpeg('-i',path,'-map','0:v:0','-f','framemd5','-')
                return audio,[s.split(b',')[-1] for s in raw.splitlines() if not s.startswith(b'#')]
            self.assertEqual(media(final),media(source))
            def offset(path):
                raw=subprocess.check_output(['/usr/bin/ffprobe','-v','error','-show_entries',
                                             'stream=start_time','-of','json',path])
                video,audio=json.loads(raw)['streams']
                return float(video['start_time'])-float(audio['start_time'])
            self.assertAlmostEqual(offset(final),offset(source),delta=.001)
            self.queue.action(dict(op='clearHistory',period='all'))
        # Keep the first symptom identical but exceed the correction limit later.
        self.net.files[urls[8]]=self.early_audio(parts[8],134)
        self.queue.action(self.submit(self.select(0)))
        failed=self.run_next()
        self.assertNotIn('filename',failed)
        self.assertFalse(self.queue.records)
        issue=self.queue.summary(failed)['hlsFailure']
        self.assertEqual((issue['assembly'],issue['segment'],issue['track'],issue['deltaMs']),
                         ('timing',8,'audio',-34))
        self.assertEqual((issue['timingMode'],issue['aacRateHz'],issue['aacPeakMs'],issue['aacEndMs']),
                         ('packet',48000,-134,0))
        record=pocket.log_entry(dict(event='transfer_hls',result='failed',**issue),0)
        self.assertEqual(json.loads(record)['aacPeakMs'],-134)

    def test_mislabeled_aac_rate_preserves_media_and_offset(self):
        self.queue.action(dict(op='settings',minimum=1,hlsParallel=1,embedTags=True))
        urls=self.segment_fixture(20)
        self.source.update(height=90)
        original=self.ffmpeg('-f','lavfi','-i','sine=duration=20:sample_rate=48000,afade=t=out:st=19.75:d=0.1',
                             '-ac','2','-c:a','aac','-b:a','128k','-f','adts','-')
        # Put a 44.1 kHz label on every 48 kHz frame without changing its payload.
        raw=bytearray(original)
        pos=0
        while pos<len(raw):
            self.assertEqual(raw[pos:pos+2],b'\xff\xf1')
            self.assertEqual(raw[pos+2]>>2&15,3)
            raw[pos+2]+=4
            size=(int.from_bytes(raw[pos+3:pos+6],'big')>>5)&8191
            self.assertGreater(size,7)
            pos+=size
        (self.directory/'wrong.aac').write_bytes(raw)
        self.ffmpeg('-f','lavfi','-i','testsrc2=size=160x90:rate=30:duration=20',
                    '-itsoffset','0.05','-f','aac','-i','wrong.aac','-c:v','libx264','-threads:v','1',
                    '-preset','ultrafast','-g','30','-bf','0','-c:a','copy',
                    '-bsf:a','setts=dts=STARTDTS+N*1024/48000/TB:pts=STARTPTS+N*1024/48000/TB:duration=1024/48000/TB',
                    '-f','hls','-hls_time','1','-hls_playlist_type','vod','mixed.m3u8')
        parts=[(self.directory/f'mixed{i}.ts').read_bytes() for i in range(20)]
        # Force a backwards step where the next group of audio frames starts.
        parts[7]=self.early_audio(parts[7],21)
        source=self.directory/'input.ts'
        source.write_bytes(b''.join(parts))
        self.net.files.update(zip(urls,parts))
        self.net.requests.clear()
        self.queue.action(self.submit(self.select(0)))
        job=self.run_next(alternative=True)
        self.assertEqual(self.net.requests,[self.mid,self.mid,*urls])
        self.assertTrue(job.get('filename'),job.get('hlsFailure'))
        self.assertIn('corrected AAC rate to 48 kHz',job['state'])
        self.assertIn('tags embedded',job['state'])
        saved=self.library/job['filename']
        raw=self.ffmpeg('-i',saved,'-map','0:a:0','-c','copy','-f','adts','-')
        self.assertEqual(raw,original)
        def frames(path):
            data=self.ffmpeg('-i',path,'-map','0:v:0','-f','framemd5','-')
            return [s.split(b',')[-1] for s in data.splitlines() if not s.startswith(b'#')]
        self.assertEqual(frames(saved),frames(source))
        def streams(path):
            return json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error','-show_entries',
                'stream=start_time,sample_rate,nb_frames','-of','json',path]))['streams']
        video,audio=streams(saved)
        before,wrong=streams(source)
        self.assertGreater(float(wrong['start_time'])-float(before['start_time']),.04)
        self.assertEqual((wrong['sample_rate'],audio['sample_rate']),('44100','48000'))
        self.assertAlmostEqual(float(audio['start_time'])-float(video['start_time']),
                               float(wrong['start_time'])-float(before['start_time']),delta=.001)

    def test_transport_clock_reset_only_at_matching_segment_boundaries(self):
        self.queue.action(dict(op='settings',minimum=1,hlsParallel=1))
        first,second=self.segment_fixture(2)
        self.source.update(height=240)
        segment=self.video_segment('320x240')
        # Join independent clocks without introducing unrelated TS packet loss.
        data=bytearray(segment+segment)
        counters={}
        for i in range(0,len(data),188):
            pid=int.from_bytes(data[i+1:i+3],'big')&8191
            if data[i+3]&16:
                counters[pid]=(counters.get(pid,-1)+1)%16
            data[i+3]=(data[i+3]&240)|counters.get(pid,0)
        for offset in (188*120,0):
            boundary=len(segment)+offset
            self.net.files[first]=bytes(data[:boundary])
            self.net.files[second]=bytes(data[boundary:])
            self.net.requests.clear()
            self.queue.action(self.submit(self.select(0)))
            with patch.object(hls,'run_assembly',wraps=hls.run_assembly) as assemble:
                job=self.run_next(alternative=True)
            self.assertEqual(assemble.call_count,2)
            self.assertEqual(self.net.requests,[self.mid,self.mid,first,second])
            if offset:
                self.assertNotIn('filename',job)
                issue=job['hlsFailure']
                self.assertEqual((issue['stage'],issue['assembly'],issue.get('segment'),issue.get('track')),
                                 ('assembly','timing',1,'video'))
                self.assertEqual(issue['deltaMs'],-1000)
                pocket.log_entry(dict(event='transfer_hls',result='failed',**issue),0)
                self.assertFalse(self.queue.records or self.queue.receipts or self.library.exists())
                continue
            self.assertIn('filename',job,job['state'])
            path=self.library/job['filename']
            self.assertTrue(job['timingRetry'])
            hls.verify(path,240,2)
            original=self.directory/'one.ts'
            original.write_bytes(segment)
            def frames(source):
                raw=self.ffmpeg('-i',source,'-map','0:v:0','-f','framemd5','-')
                return [line.split(b',')[-1] for line in raw.splitlines() if not line.startswith(b'#')]
            def audio(source):
                return self.ffmpeg('-i',source,'-map','0:a:0','-c','copy','-f','adts','-')
            self.assertEqual(frames(path),frames(original)*2)
            self.assertEqual(audio(path),audio(original)*2)

    def test_verify_distinguishes_height_codecs_and_timing(self):
        for key,value,reason,expected in [
                ('height',720,'height_mismatch','expected 1080p, measured 720p'),
                ('codec_name','hevc','video_codec','HEVC'),
                ('codec_name','private','video_codec','unknown'),
                ('audio','opus','audio_codec','Opus'),
                ('duration','3.5','duration_mismatch','Video timeline'),
                ('start_time','0.45','start_mismatch','Video timeline')]:
            with self.subTest(reason=reason):
                video=dict(codec_name='h264',width=1920,height=1080,start_time='0',duration='4')
                audio=dict(codec_name='aac',start_time='0',duration='4')
                if key=='audio':
                    audio['codec_name']=value
                else:
                    video[key]=value
                raw=json.dumps(dict(streams=[video,audio]))
                with patch.object(hls.subprocess,'check_output',return_value=raw),self.assertRaises(hls.Problem) as caught:
                    hls.verify('private',1080,4,'h264')
                self.assertIn(expected,str(caught.exception))
                issue=caught.exception.issue
                self.assertEqual(issue['reason'],reason)
                self.assertNotIn('private',str(caught.exception)+pocket.log_entry(
                    dict(event='transfer_hls',stage='verification',result='failed',**issue),0).decode())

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
                    # The resume assertion needs a complete first segment before the next read fails.
                    self.queue.action(dict(op='settings',hlsParallel=1 if failure=='early EOF' else 2))
                    self.source.update(url=self.mid,height=720)
                    self.net.files[middle] = (lambda:Response(original[:-1],**{'Content-Length':str(len(original))})
                                              if failure=='early EOF' else Response(original,403))
                self.queue.action(self.submit(self.select(0)))
                job = self.run_next()
                self.assertTrue(job.get('retry'),job['state'])
                if failure=='early EOF':
                    self.assertTrue(self.queue.summary(job)['resumable'])
                    self.assertEqual(job['segmentsDone'],1)
                elif failure!='denial':
                    self.assertNotIn('partial',job)
                self.assertFalse(self.library.exists() or self.queue.history or self.queue.receipts or self.queue.records)
                expected = {'no audio':'assemble','wrong height':'height','early EOF':'Incomplete','denial':'403',
                            'gap':'timeline'}
                self.assertIn(expected[failure],job['state'])
                issue=pocket.Queue.summary(job)['hlsFailure']
                self.assertEqual(issue['stage'],{'no audio':'assembly','wrong height':'verification',
                    'gap':'verification','early EOF':'video_segment','denial':'video_segment'}[failure])
                if failure=='no audio':
                    self.assertEqual(issue['assembly'],'missing_audio')
                    self.assertEqual(issue['videoFormat'],'mov')
                    self.assertIn('no audio',job['state'])
                if failure=='wrong height':
                    self.assertEqual(issue['reason'],'height_mismatch')
                    self.assertEqual(issue['measuredHeight'],720)
                    self.assertIn('expected 1080p, measured 720p',job['state'])
                if failure=='denial':
                    self.assertEqual(issue['status'],403)
                    self.assertFalse(self.queue.waiting)
                    self.assertIn('refused',{hold.reason for hold in self.queue.site_holds.values()})
                pocket.log_entry(dict(event='transfer_hls',result='failed',**issue),0)

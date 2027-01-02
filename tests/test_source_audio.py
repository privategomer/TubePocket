"""Exercise original HLS timestamps through the same queue and FFmpeg as a download."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import hls
import pocket
from discovery import HOSTS
from test_hls import FakeHTTPS, Response
from test_reliability import row


class SourceAudio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root/'library'
        self.queue = pocket.Queue(self.library,browser=lambda:False)
        self.queue.action(dict(op='settings',rights=True,minimum=1,metadata=False,embeddingMode='detailed'))
        self.queue.paused = True
        self.net = FakeHTTPS({})
        self.streams = []
        self.page = f'https://{HOSTS["xh"]}/videos/synthetic-example-xh12345'
        for mock in (patch.object(pocket,'DirectConnection',self.net),
                     patch.object(pocket.random,'uniform',return_value=0),
                     patch.object(self.queue,'discover',return_value=dict(files=[],streams=self.streams))):
            mock.start()
            self.addCleanup(mock.stop)

    def stream(self,name,missing=0,height=120,audio_seconds=3.75,sound='anullsrc=r=48000:cl=stereo',audio_codec='aac',width=160):
        # 99 video frames at 24 Hz and 177 AAC frames at 48 kHz differ by 349 ms.
        # Dropping interior packets leaves the same end timestamps in every file.
        url = 'https://cdn.example.org/'+name
        args = ['/usr/bin/ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                f'color=s={width}x{height}:r=24:d=4.125','-f','lavfi','-i',
                f'{sound}:d={audio_seconds}','-c:v','libx264','-threads','1',
                '-preset','ultrafast','-bf','0','-c:a',audio_codec,'-pes_payload_size','1']
        if missing:
            args += ['-bsf:a',f"noise=drop='between(n,70,{69+missing})'"]
        self.net.files[url+'.ts'] = subprocess.check_output([*args,'-f','mpegts','pipe:1'])
        self.net.files[url+'.m3u8'] = (
            f'#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:4.125,\n{name}.ts\n#EXT-X-ENDLIST\n').encode()
        self.streams.append(dict(url=url+'.m3u8',height=height))
        return url+'.m3u8'

    def queue_job(self,url,fixed=True,**review_options):
        item = row(page=self.page,height=120,fixed=fixed)
        option, = self.queue.action(dict(op='reviewHls',version=3,approved=True,id=item['info']['id'],
                                         url=url,height=120,**review_options))['options']
        if not option['segments']:
            option, = self.queue.action(dict(op='reviewHls',version=3,approved=True,id=item['info']['id'],
                                             choice=option['choice'],**review_options))['options']
        item['best'] = dict(kind='hls',ext='mp4',height=120,choice=option['choice'])
        ticket, = self.queue.action(dict(op='submit',version=3,approved=True,
                                         destination=str(self.library),rows=[item]))['added']
        job = self.queue.waiting.popleft()
        self.queue.active[job['id']] = job
        self.queue.run(job)
        self.assertEqual(job['ticket'],ticket)
        return job

    def split_recovery_streams(self, replacement_height=120, replacement_audio='English', missing=0,
                               audio_seconds=3.75):
        base = 'https://cdn.example.org/'
        old = self.stream('split-bad',1,audio_seconds=audio_seconds)
        new = self.stream('split-new',missing,audio_seconds=audio_seconds)
        self.streams.clear()
        for name,source,selector in (('shared-video',old,'0:v:0'),('bad-audio',old,'0:a:0'),
                                     ('new-audio',new,'0:a:0')):
            original = self.root/(name+'-source.ts')
            original.write_bytes(self.net.files[source.replace('.m3u8','.ts')])
            self.net.files[base+name+'.ts'] = subprocess.check_output([
                '/usr/bin/ffmpeg','-v','error','-copyts','-i',original,'-map',selector,'-c','copy',
                '-mpegts_copyts','1','-f','mpegts','pipe:1'])
            duration = 4.125 if selector=='0:v:0' else audio_seconds
            self.net.files[base+name+'.m3u8'] = (
                f'#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:{duration},\n{name}.ts\n#EXT-X-ENDLIST\n').encode()
        for name,audio,language,height in (('old','bad-audio','English',120),
                                            ('new','new-audio',replacement_audio,replacement_height)):
            master = base+name+'.m3u8'
            self.net.files[master] = (
                f'#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="{language}",DEFAULT=YES,'
                f'URI="{audio}.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=160x{height},'
                'AUDIO="a"\nshared-video.m3u8\n').encode()
            self.streams.append(dict(url=master,height=height))
        return base+'old.m3u8',base+'shared-video.ts'

    def test_split_audio_recovery_fetches_shared_video_once(self):
        old,video = self.split_recovery_streams()
        audio = video.replace('shared-video','new-audio')
        payload = self.net.files[audio]
        snapshots = []
        def new_audio():
            job, = self.queue.active.values()
            snapshots.append(self.queue.summary(job))
            return Response(payload)
        self.net.files[audio] = new_audio
        job = self.queue_job(old)
        self.assertIn('verified alternative source at 120p',job['state'])
        self.assertEqual(job['audioEvidence']['audioFrames'],177)
        self.assertEqual([Path(u).name for u in self.net.requests if u.endswith('.ts')],
                         ['shared-video.ts','bad-audio.ts','new-audio.ts'])
        progress, = snapshots
        self.assertEqual((progress['segments'],progress['segmentsDone'],progress['received']),
                         (2,1,len(self.net.files[video])))
        self.assertEqual(progress['recoveryStage'],'reuse')
        self.assertEqual(progress['recoveryStatus'],'Reusing downloaded video · Downloading replacement audio')
        self.assertEqual(job['received'],len(self.net.files[video])+len(payload))
        self.assertNotIn('recoveryStatus',self.queue.summary(job))

    def test_sub_packet_audible_tail_saves_and_updates_quality_history_before_recovery(self):
        prefs = self.root/'settings.json'
        self.queue.session_path = prefs.with_name('session.json')
        self.queue.records_path = prefs.with_name('history.json')
        self.queue.clock = lambda:1700000001
        original = self.stream('bounded-tail',audio_seconds=4.13,sound='sine=frequency=440:sample_rate=48000')
        self.stream('unused-alternative')
        job = self.queue_job(original)
        self.assertTrue(job['state'].startswith('Saved · tags embedded'),job['state'])
        self.assertNotIn('unverifiedReason',job)
        self.assertGreater(self.queue.summary(job)['audioEvidence']['acceptedTailUs'],0)
        self.assertEqual(self.queue.quality_history()[job['id']]['highest'],120)
        self.queue.discover.assert_not_called()
        self.assertNotIn('recoveryStatus',self.queue.summary(job))
        restarted = pocket.Queue(self.library,prefs=prefs,browser=lambda:False)
        self.assertEqual(restarted.history[0]['audioEvidence'],job['audioEvidence'])
        corrupted = dict(restarted.history[0],audioEvidence=dict(job['audioEvidence'],
                         acceptedTailUs=999999,acceptedDriftUs='invalid',private='discard'))
        self.assertNotIn('audioEvidence',pocket.session_row(corrupted,completed=True))

    def change_staged_video(self):
        job, = self.queue.active.values()
        path = Path(job['partial'].name)/'track0'
        before = path.read_bytes()
        path.write_bytes(before[:-1]+bytes([before[-1]^1]))

    def test_split_audio_recovery_redownloads_changed_manifest_or_staged_bytes(self):
        for change in ('manifest','bytes'):
            with self.subTest(change=change):
                self.net.requests.clear()
                old,video = self.split_recovery_streams()
                result = self.queue.discover.return_value
                def discover(*args,**kwargs):
                    if change=='manifest':
                        self.net.files[video.replace('.ts','.m3u8')] += b'# A changed video playlist\n'
                    else:
                        self.change_staged_video()
                    return result
                with patch.object(self.queue,'discover',side_effect=discover):
                    job = self.queue_job(old)
                self.assertIn('verified alternative source',job['state'])
                self.assertEqual(self.net.requests.count(video),2)
                self.queue.clear_history('all')

    def test_split_audio_fetch_failure_can_keep_complete_video(self):
        old,video = self.split_recovery_streams(audio_seconds=4)
        audio = video.replace('shared-video','bad-audio')
        self.net.files[audio] = lambda:Response(b'fixture missing',status=404)
        job = self.queue_job(old)
        self.assertEqual(list(self.queue.waiting),[job])
        self.assertEqual(job['state'],'Queued')
        self.queue.pause_queue(False)
        with patch.object(self.queue,'monotonic',return_value=job['checkAfter']), \
             patch.object(pocket.threading.Thread,'start'):
            self.queue.pump()
        self.assertIs(self.queue.active[job['id']],job)
        self.queue.run(job)
        self.assertIn('filename',job,job['state'])
        self.assertEqual(self.net.requests.count(video),1)
        self.assertEqual(job['audioEvidence']['audioFrames'],189)
        self.assertEqual(self.net.requests.count(audio),1)
        # The existing 404 recovery probes the corresponding replacement segment.
        self.assertEqual(self.net.requests.count(audio.replace('bad-audio','new-audio')),2)

    def test_split_audio_recovery_checks_effective_video_request_permissions(self):
        old,video = self.split_recovery_streams()
        site = self.page.partition('/videos/')[0]
        payload = self.net.files[video]
        old_audio = video.replace('shared-video','bad-audio')
        self.net.origin = lambda url: site if (url==video and self.net.requests.count(video)==1
                                              or url==old_audio) else None
        def segment():
            return Response(payload,status=410 if self.net.requests.count(video)==1 else 200)
        self.net.files[video] = segment
        job = self.queue_job(old,retryOrigin=site,retry410=True)
        self.assertIn('verified alternative source',job['state'])
        self.assertEqual([origin for url,origin in self.net.sent if url==video],[None,site,None])
        self.assertTrue(all(origin is None for url,origin in self.net.sent if url.endswith('.m3u8')))

    def test_split_audio_recovery_rejects_changed_video_after_validation(self):
        old,video = self.split_recovery_streams()
        audio = video.replace('shared-video','new-audio')
        payload = self.net.files[audio]
        def change_during_audio():
            self.change_staged_video()
            return Response(payload)
        self.net.files[audio] = change_during_audio
        job = self.queue_job(old)
        self.assertIn('Reused video changed during download',job['state'])
        self.assertFalse(self.queue.history or list(self.library.glob('*.mp4')))

    def test_split_audio_recovery_cancels_while_hashing_reuse(self):
        old,video = self.split_recovery_streams()
        original = hls.check_prefix
        def cancel(client,output,pieces):
            job, = self.queue.active.values()
            job['cancel'].set()
            read_guard = Mock(wraps=output)
            read_guard.read.side_effect = AssertionError('Read the staged video after cancellation')
            return original(client,read_guard,pieces)
        with patch.object(hls,'check_prefix',side_effect=cancel):
            job = self.queue_job(old)
        self.assertEqual(job['state'],'Cancelled')
        self.assertEqual(self.net.requests.count(video),1)
        self.assertNotIn(video.replace('shared-video','new-audio'),self.net.requests)
        self.assertFalse(self.queue.history or list(self.library.glob('*.mp4')))
        self.assertNotIn('partial',job)

    def test_split_audio_recovery_keeps_fixed_quality_and_audio_limits(self):
        for options in (dict(replacement_height=144),dict(replacement_audio='Spanish')):
            with self.subTest(**options):
                self.net.requests.clear()
                old,video = self.split_recovery_streams(**options)
                job = self.queue_job(old)
                self.assertIn('No other source for explicit quality or audio',job['state'])
                self.assertEqual(self.net.requests.count(video),1)
                self.assertNotIn(video.replace('shared-video','new-audio'),self.net.requests)
                self.assertFalse(self.queue.history or list(self.library.glob('*.mp4')))

    def test_reused_video_still_requires_replacement_audio_to_verify(self):
        old,video = self.split_recovery_streams(missing=5)
        job = self.queue_job(old)
        self.assertEqual(self.queue.discover.call_count,2)
        self.assertEqual(self.net.requests.count(video),1)
        self.assertIn('Incomplete audio',job['state'])
        self.assertFalse(self.queue.history or list(self.library.glob('*.mp4')))

    def test_short_source_survives_embedding_without_losing_frames(self):
        url = self.stream('continuous')
        job = self.queue_job(url)
        self.assertIn('tags embedded',job['state'])
        self.assertIn('verified source audio',job['state'])
        path = self.library/job['filename']
        video,audio = json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error',
            '-show_entries','stream=duration,nb_frames,start_time','-of','json',path]))['streams']
        self.assertEqual((video['nb_frames'],audio['nb_frames']),('99','177'))
        self.assertEqual(round(1000*(float(audio['duration'])-float(video['duration']))),-349)
        self.assertEqual(job['audioEvidence']['sourceGapMs'],0)

    def test_embedded_file_with_one_lost_frame_keeps_verified_original(self):
        url = self.stream('continuous')
        self.stream('broken',1)
        damaged = self.root/'broken.ts'
        damaged.write_bytes(self.net.files['https://cdn.example.org/broken.ts'])
        original_embed = pocket.embed_tags
        def lose_frame(stage,job,tags,measured,**options):
            path,result = original_embed(stage,job,tags,measured,**options)
            subprocess.run(['/usr/bin/ffmpeg','-y','-v','error','-copyts','-i',damaged,'-map','0:v',
                            '-map','0:a','-c','copy','-avoid_negative_ts','make_zero','-f','mp4',path],check=True)
            return path,result
        with patch.object(pocket,'embed_tags',side_effect=lose_frame):
            job = self.queue_job(url)
        self.assertIn('tag embedding failed, original kept',job['state'])
        path = self.library/job['filename']
        frames = subprocess.check_output(['/usr/bin/ffprobe','-v','error','-select_streams','a:0',
                                          '-show_entries','stream=nb_frames','-of','csv=p=0',path])
        self.assertEqual(frames.strip(),b'177')

    def test_interior_loss_with_identical_duration_is_never_published(self):
        for lost,ms in ((1,21),(5,107),(15,320)):
            with self.subTest(lost=lost):
                self.streams.clear()
                url = self.stream('damaged'+str(lost),lost)
                job = self.queue_job(url)
                self.assertNotIn('filename',job)
                self.assertIn('original AAC packets',job['state'])
                issue = job['hlsFailure']
                self.assertEqual((issue['reason'],issue['deltaMs'],issue['sourceGapMs'],issue['audioFrames']),
                                 ('incomplete_audio',-349,ms,177-lost))
                self.assertNotIn('https:',pocket.log_entry(dict(event='transfer_hls',**issue),0).decode())
                self.assertFalse(list(self.library.glob('*.mp4')) or self.queue.history)

    def test_one_independent_source_prefers_same_quality_and_verifies_again(self):
        old = self.stream('bad',1)
        self.stream('higher',height=144)
        self.stream('same')
        job = self.queue_job(old,fixed=False)
        self.assertEqual(job['height'],120)
        self.assertIn('alternative source',job['state'])
        self.assertIn('tags embedded',job['state'])
        self.assertEqual(job['info']['tags'],['edited'])
        self.assertEqual([Path(u).name for u in self.net.requests if u.endswith('.ts')],['bad.ts','same.ts'])

    def test_failed_alternative_continues_to_third_healthy_source(self):
        old = self.stream('first',1)
        self.stream('second',5)
        self.stream('third')
        job = self.queue_job(old)
        self.assertTrue((self.library/job['filename']).is_file())
        self.assertEqual(self.queue.discover.call_count,2)
        self.assertEqual([Path(u).name for u in self.net.requests if u.endswith('.ts')],
                         ['first.ts','second.ts','third.ts'])

    def test_split_playlists_keep_their_independent_lengths_and_segment_evidence(self):
        url = self.stream('original')
        original = self.root/'original.ts'
        original.write_bytes(self.net.files[url.replace('.m3u8','.ts')])
        base = 'https://cdn.example.org/'
        for name,selector in (('video','0:v:0'),('audio','0:a:0')):
            subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',original,'-map',selector,'-c','copy','-f','hls',
                            '-hls_time','1','-hls_playlist_type','vod',name+'.m3u8'],cwd=self.root,check=True)
            for part in self.root.glob(name+'*'):
                self.net.files[base+part.name] = part.read_bytes()
        master = base+'master.m3u8'
        self.net.files[master] = (b'#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="English",DEFAULT=YES,'
                                  b'URI="audio.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=160x120,'
                                  b'AUDIO="a"\nvideo.m3u8\n')
        self.streams.clear()
        job = self.queue_job(master)
        self.assertIn('tags embedded',job['state'])
        self.assertEqual(job['audioEvidence']['audioFrames'],177)
        self.assertGreater(job['segmentsDone'],2)
        self.queue.clear_history('all')
        # The same complete bytes cannot substantiate an external playlist that advertises more audio.
        audio = self.net.files[base+'audio.m3u8']
        self.net.files[base+'audio.m3u8'] = audio.replace(b'#EXTINF:1.',b'#EXTINF:1.3',1)
        job = self.queue_job(master)
        self.assertNotIn('filename',job)
        self.assertIn('own playlist',job['state'])

    def test_alternative_with_one_hidden_frame_loss_inside_old_tolerance(self):
        old = self.stream('bad',1)
        self.stream('apparently-aligned',1,audio_seconds=4)
        job = self.queue_job(old)
        self.assertNotIn('filename',job)
        self.assertEqual(job['hlsFailure']['sourceGapMs'],21)
        self.assertLess(abs(job['hlsFailure']['deltaMs']),250)

    def test_assembly_format_failure_recovers_once_on_synthetic_provider_page(self):
        old = self.stream('unreadable')
        self.net.files[old.replace('.m3u8','.ts')] = b'invalid synthetic segment'
        self.stream('sound')
        job = self.queue_job(old)
        self.assertIn('verified alternative source at 120p',job['state'])
        self.assertIn('tags embedded',job['state'])
        self.assertEqual([Path(u).name for u in self.net.requests if u.endswith('.ts')],
                         ['unreadable.ts','sound.ts'])

    def test_missing_video_map_on_unreadable_segment_can_recover(self):
        # FFmpeg 6 reports a missing stream map for the same invalid input
        # that newer versions identify as a demuxing error.
        old = self.stream('damaged')
        self.stream('usable')
        assemble = hls.run_assembly
        attempts = 0
        def missing_map(args):
            nonlocal attempts
            attempts += 1
            if attempts==1:
                raise subprocess.CalledProcessError(1,'ffmpeg',stderr=b"Stream map '0:V' matches no streams.")
            return assemble(args)
        with patch.object(hls,'run_assembly',side_effect=missing_map):
            job = self.queue_job(old)
        self.assertEqual(attempts,2)
        self.assertIn('verified alternative source at 120p',job['state'])

    def test_storage_and_permission_errors_do_not_rediscover(self):
        for text,kind in ((b'No space left on device','space'),(b'Permission denied','access')):
            with self.subTest(kind=kind):
                old = self.stream('storage')
                error = subprocess.CalledProcessError(1,'ffmpeg',stderr=text)
                with patch.object(hls,'run_assembly',side_effect=error), patch.object(self.queue,'discover') as search:
                    job = self.queue_job(old)
                search.assert_not_called()
                self.assertEqual(job['hlsFailure']['assembly'],kind)
                self.assertNotIn('filename',job)

    def test_equal_frame_count_still_requires_the_same_audio_payload(self):
        old = self.stream('silence')
        self.stream('noise',sound='anoisesrc=r=48000:seed=42')
        substitute = self.root/'substitute.ts'
        substitute.write_bytes(self.net.files['https://cdn.example.org/noise.ts'])
        original_embed = pocket.embed_tags
        def change_audio(stage,job,tags,measured,**options):
            path,result = original_embed(stage,job,tags,measured,**options)
            subprocess.run(['/usr/bin/ffmpeg','-y','-v','error','-copyts','-i',substitute,'-map','0:v',
                            '-map','0:a','-c','copy','-avoid_negative_ts','make_zero','-f','mp4',path],check=True)
            return path,result
        with patch.object(pocket,'embed_tags',side_effect=change_audio):
            job = self.queue_job(old)
        self.assertIn('tag embedding failed, original kept',job['state'])

    def test_direct_alternative_must_have_usable_audio(self):
        for usable in (False,True):
            with self.subTest(usable=usable):
                old = self.stream('damaged',1)
                replacement = 'https://cdn.example.org/direct.mp4'
                self.queue.discover.return_value['files'] = [dict(url=replacement,height=120,ext='mp4')]
                args = ['/usr/bin/ffmpeg','-v','error','-y','-f','lavfi','-i','color=s=160x120:r=24:d=4']
                if usable:
                    args += ['-f','lavfi','-i','anullsrc=r=48000:d=4','-c:a','aac']
                path = self.root/'direct.mp4'
                subprocess.run([*args,'-c:v','libx264','-threads','1',path],check=True)
                self.queue.fetch = lambda job,stage,pacer:stage.write_bytes(path.read_bytes())
                with patch.object(pocket,'review_direct'):
                    job = self.queue_job(old,fixed=False)
                if usable:
                    self.assertIn('tags embedded',job['state'])
                    self.assertIn('verified alternative source',job['state'])
                else:
                    self.assertNotIn('filename',job)
                    self.assertIn('Incomplete audio',job['state'])


class SourceBounds(unittest.TestCase):
    def test_signed_alias_exclusion_keeps_distinct_query_selected_encodings(self):
        def fingerprint(query):
            url = 'https://cdn.example.org/segment?'+query
            return hls.media_identity(hls.Track('',(url,),1))
        self.assertEqual(fingerprint('quality=720&sig=a'),fingerprint('sig=b&quality=720'))
        self.assertNotEqual(fingerprint('quality=720&token=a'),fingerprint('quality=1080&token=b'))

    def test_source_ending_and_alignment_inclusive_bounds(self):
        for difference,start,accepted in ((3,0,True),(3.00001,0,False),(.349,.1,True),(.349,.10001,False)):
            with self.subTest(difference=difference,start=start):
                video = hls.PacketTimeline(frames=96,start=2.3,end=6.3)
                audio = hls.PacketTimeline(frames=170,start=2.3+start,end=6.3-difference)
                source = hls.SourceTiming(Path('stage'),[hls.Track('',(),4)],{'videoFormat':'mpegts'},{0:[]},
                                          lambda:None,False)
                source.original = video,audio,b'same'
                measured_video = dict(start_time=0,duration=4,nb_frames=96)
                measured_audio = dict(start_time=start,duration=4-difference-start,nb_frames=170,sample_rate=48000)
                with patch.object(hls,'audio_hash',return_value=b'same'):
                    if accepted:
                        source.verify_audio('output',measured_video,measured_audio,-difference-start,True)
                    else:
                        with self.assertRaisesRegex(hls.Problem,'source-difference limits'):
                            source.verify_audio('output',measured_video,measured_audio,-difference-start,True)

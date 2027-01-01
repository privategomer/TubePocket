"""Source timing proofs use synthetic media and local tools only."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import threading

import pocket

import hls


class FragmentProof(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.stage = self.root/'assembled.mp4'

    def fixture(self, video_seconds, audio_seconds, *, sound='anullsrc=r=48000:cl=stereo',
                color='red',bframes=0,size='64x48',audio_filter=()):
        original = self.root/'track0'
        subprocess.run(['/usr/bin/ffmpeg','-nostdin','-y','-v','error','-f','lavfi','-i',
                        f'color=c={color}:s={size}:r=25:d={video_seconds}','-f','lavfi','-t',
                        str(audio_seconds),'-i',sound,'-c:v','libx264','-threads:v','1','-bf',str(bframes),
                        '-g','25','-c:a','aac',*audio_filter,'-movflags','delay_moov+frag_keyframe+default_base_moof',
                        '-f','mp4',original],check=True)
        raw = original.read_bytes()
        ends = []
        position = 0
        while position<len(raw):
            size,kind = struct.unpack_from('>I4s',raw,position)
            if kind==b'moof':
                ends.append(position)
            position += size
        ends.append(len(raw))
        checkpoints = [(end,None) for end in ends]
        segments = tuple(f'{n}.m4s' for n in range(len(ends)-1))
        track = hls.Track('init.mp4',segments,max(video_seconds,audio_seconds))
        subprocess.run(['/usr/bin/ffmpeg','-nostdin','-y','-v','error','-copyts','-i',original,'-map','0:V',
                        '-map','0:a','-c','copy','-avoid_negative_ts','make_zero',self.stage],check=True)
        return hls.SourceTiming(self.stage,[track],{'videoFormat':'mov'},{0:checkpoints},lambda:None,False)

    def audible_sub_packet_tail(self):
        # 2.048 s at 48 kHz fills exactly 96 AAC frames before priming.
        # A partial final packet makes the measured overhang depend on FFprobe.
        proof = self.fixture(2.04,2.048,sound='sine=frequency=440:sample_rate=48000')
        measured = pocket.verify(self.stage,1)
        video,audio = measured['_headers']
        overhang = (float(audio['start_time'])+float(audio['duration'])
                    -float(video['start_time'])-float(video['duration']))
        self.assertGreater(overhang,0)
        self.assertLessEqual(overhang,1024/int(audio['sample_rate']))
        self.assertFalse(hls.quiet_audio_tail(self.stage,video,audio,proof.tracks[0].duration,source_proof=True))
        return proof,measured

    def test_missing_first_audio_span_requires_a_measured_next_decode_time(self):
        # FFprobe 6 omits the first fragmented AAC duration and reports nominal
        # frame lengths even when the decode clock advances by a larger amount.
        def rows(data):
            with patch.object(subprocess,'check_output',return_value=b'1/48000\n'), \
                 patch.object(subprocess,'Popen') as spawn:
                process = spawn.return_value.__enter__.return_value
                process.stdout = data
                process.wait.return_value = 0
                return list(hls.packet_rows(self.stage,'mov','a:0',lambda:None,ends=(100,),phase='original'))
        first = b'-1024,-1024,N/A,10'
        second = b'0,0,1024,30'
        self.assertAlmostEqual(rows([first,second])[0][2],1024/48000)
        with self.assertRaisesRegex(hls.Problem,'packet 1 · duration unmeasurable'):
            rows([first])
        with self.assertRaisesRegex(hls.Problem,'packet 2 · duration 1.490521 s outside packet limits'):
            rows([first,second,b'71545,71545,1024,50'])
        with self.assertRaisesRegex(hls.Problem,'nonmonotonic'):
            rows([first,b'-1024,-1024,1024,30'])

    def test_real_last_video_sample_loss_cannot_match_an_edit_list_offset(self):
        proof = self.fixture(4,2)
        hls.verify(self.stage,48,proof)
        # A shifted MP4 can report a shorter last packet. Its raw sample must
        # still match the original even if the duration difference equals the shift.
        damaged = self.root/'short.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-copyts','-i',self.stage,'-map','0','-c','copy',
                        '-bsf:v',r'setts=pts=PTS:dts=DTS:duration=if(eq(N\,99)\,243\,DURATION)',damaged],
                       check=True)
        # FFprobe 6 may infer a nominal duration once subtraction would
        # produce a negative span. Both the sample table and total must agree.
        self.assertTrue(proof.raw_video_tail_matches(self.stage))
        self.assertFalse(proof.raw_video_tail_matches(damaged))
        with self.assertRaisesRegex(hls.Problem,'Original and assembled video timeline did not verify'):
            hls.verify(damaged,48,proof)

    def test_apparent_edit_list_shortening_requires_independent_raw_proof(self):
        proof = self.fixture(4,2)
        hls.verify(self.stage,48,proof)
        original = hls.packet_rows
        def shortened(path,fmt,selector,check,**options):
            for number,(pts,dts,span,segment) in enumerate(original(path,fmt,selector,check,**options),1):
                if number==1:
                    first_dts = dts
                if path==self.stage and number==100 and not options.get('ignore_editlist'):
                    span = proof.original[0].last_span-first_dts
                yield pts,dts,span,segment
        with patch.object(hls,'packet_rows',shortened), patch.object(proof,'raw_video_tail_matches',return_value=False):
            with self.assertRaisesRegex(hls.Problem,'Video packet 100 timing changed'):
                proof.verify_picture(self.stage,'h264',True)

    def test_tagging_preserves_reordered_picture_timestamps(self):
        proof = self.fixture(4,3.6,bframes=2)
        hls.verify(self.stage,48,proof)
        measured = pocket.verify(self.stage,1)
        tagged,_ = pocket.embed_tags(self.stage,dict(ext='mp4',minimum=1),
                                     {'title':'Example'},measured,timing=proof)
        hls.verify(tagged,48,proof)
        def times(path):
            return subprocess.check_output(['/usr/bin/ffprobe','-v','error','-select_streams','v:0',
                '-show_entries','packet=pts_time,dts_time','-of','csv=p=0',path])
        self.assertEqual(times(tagged),times(self.stage))

    def test_short_audible_tail_cannot_skip_quiet_check(self):
        proof = self.fixture(2,2.15,sound='sine=frequency=440:sample_rate=48000')
        with self.assertRaisesRegex(hls.Problem,'quiet'):
            hls.verify(self.stage,48,proof)

    def test_sub_packet_audible_tail_verifies_before_and_after_tagging(self):
        proof,measured = self.audible_sub_packet_tail()
        self.assertIsNone(hls.verify(self.stage,48,proof))
        before = proof.metrics['acceptedTailUs']
        self.assertGreater(before,0)
        self.assertLessEqual(before,21333)
        tagged,_ = pocket.embed_tags(self.stage,dict(ext='mp4',minimum=1),
                                     {'title':'Example'},measured,timing=proof)
        self.assertIsNone(hls.verify(tagged,48,proof))
        self.assertEqual(proof.metrics['acceptedTailUs'],before)

    def test_one_packet_limit_uses_actual_sample_rate(self):
        for rate,accepted in ((32000,True),(96000,False)):
            with self.subTest(rate=rate):
                proof = self.fixture(2,2.016,sound=f'sine=frequency=440:sample_rate={rate}')
                if accepted:
                    hls.verify(self.stage,48,proof)
                    self.assertGreater(proof.metrics['acceptedTailUs'],10667)
                else:
                    with self.assertRaisesRegex(hls.Problem,'quiet'):
                        hls.verify(self.stage,48,proof)

    def test_cumulative_drift_boundary_with_continuous_aac_packets(self):
        for ticks,accepted in ((25,True),(32,True),(33,False)):
            with self.subTest(ticks=ticks):
                # Spread the shift across three packets. Even the failing
                # cumulative shift has individual steps of less than 1 ms.
                shift = rf'min(N\,3)*{ticks}'
                proof = self.fixture(2,1.98,audio_filter=(
                    '-bsf:a',f'setts=pts=PTS+{shift}:dts=DTS+{shift}'))
                source,fmt,ends = proof.sources[0]
                timeline = hls.packet_timeline(source,fmt,'a:0',lambda:None,ends=ends,
                                               frame_seconds=1024/48000,phase='original')
                self.assertAlmostEqual(timeline.drift,3*ticks/48000,places=7)
                self.assertLess(abs(timeline.gap),.001)
                if accepted:
                    hls.verify(self.stage,48,proof)
                    self.assertAlmostEqual(proof.metrics['acceptedDriftUs'],3*ticks/48000*1_000_000,delta=1)
                    tagged,_ = pocket.embed_tags(self.stage,dict(ext='mp4',minimum=1),
                                                 {'title':'Example'},pocket.verify(self.stage,1),timing=proof)
                    hls.verify(tagged,48,proof)
                    self.assertAlmostEqual(proof.metrics['acceptedDriftUs'],3*ticks/48000*1_000_000,delta=1)
                    tagged.unlink()
                else:
                    with self.assertRaisesRegex(hls.Problem,'clock drift|Gap or overlap'):
                        hls.verify(self.stage,48,proof)

    def test_audible_tail_requires_complete_original_and_assembled_proof(self):
        proof,_ = self.audible_sub_packet_tail()
        with (
            patch.object(hls,'audio_hash',side_effect=[b'original',b'different']),
            self.assertRaisesRegex(hls.Problem,'changed the delivered frames')
        ):
            hls.verify(self.stage,48,proof)
        proof.original = None
        decode = hls.decode_streams
        def fail_assembled(path,*args):
            if path==self.stage:
                raise hls.Problem('Decode failed')
            return decode(path,*args)
        with (
            patch.object(hls,'decode_streams',fail_assembled),
            self.assertRaisesRegex(hls.Problem,'Decode failed')
        ):
            hls.verify(self.stage,48,proof)
        source,fmt,ends = proof.sources[0]
        proof.sources[0] = source,fmt,(*ends[:-1],ends[-1]+1)
        with self.assertRaisesRegex(hls.Problem,'Incomplete original media segments'):
            hls.verify(self.stage,48,proof)
        proof.sources[0] = source,fmt,ends
        # A remux can keep header counts and duration even after changing
        # timestamps or dropping an actual packet.
        packet_rows = hls.packet_rows
        for change,expected in (('time','AAC packet 10 timing changed'),('count','changed audio packet count')):
            with self.subTest(change=change):
                def altered(path,fmt,selector,check,**options):
                    for number,(pts,dts,span,segment) in enumerate(packet_rows(path,fmt,selector,check,**options),1):
                        if path==self.stage and selector=='a:0':
                            if change=='count' and number==proof.original[1].frames:
                                continue
                            if change=='time' and number==10:
                                pts += .0015
                                dts += .0015
                        yield pts,dts,span,segment
                with patch.object(hls,'packet_rows',altered), self.assertRaisesRegex(hls.Problem,expected):
                    hls.verify(self.stage,48,proof)

    def test_quiet_tail_uses_the_sample_interval_passed_to_atrim(self):
        rate = 48000
        video = dict(start_time=0,duration=(96000+.6)/rate)
        audio = dict(start_time=0,duration=(96000+2.4)/rate,channels=1,sample_rate=rate,codec_name='aac')
        for pcm,accepted in ((b'\0\0',True),(b'',False),(b'\x21\0',False)):
            with self.subTest(pcm=pcm),patch.object(subprocess,'check_output',return_value=pcm) as command:
                self.assertEqual(hls.quiet_audio_tail(self.stage,video,audio,2,source_proof=True),accepted)
                self.assertIn('atrim=start_pts=96001:end_pts=96002',command.call_args.args[0])

    def test_long_quiet_tail_requires_original_and_embedded_proof(self):
        proof = self.fixture(2,2.54)
        self.assertGreater(hls.verify(self.stage,48,proof),500)
        copied = self.root/'embedded.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',self.stage,'-map','0','-c','copy',
                        *proof.embedding_filters(),copied],check=True)
        self.assertGreater(hls.verify(copied,48,proof),500)
        self.assertTrue(proof.timing_note)

    def test_audible_early_part_of_tail_fails_even_when_final_half_second_is_quiet(self):
        proof = self.fixture(2,3.5,sound="aevalsrc=if(between(t\\,2.1\\,2.4)\\,0.1\\,0):s=48000")
        with self.assertRaisesRegex(hls.Problem,'quiet') as failure:
            hls.verify(self.stage,48,proof)
        # A longer video may cover this very same audio without an overhang.
        self.assertNotIn('track',failure.exception.issue)

    def test_large_source_end_difference_only_qualifies_as_playable(self):
        proof = self.fixture(13,1.85)
        with self.assertRaisesRegex(hls.Problem,'source-difference limits'):
            hls.verify(self.stage,48,proof)
        proof.verify_playable(self.stage)
        self.stage.write_bytes(b'incomplete')
        with self.assertRaises(hls.Problem):
            proof.verify_playable(self.stage)
        self.stage.unlink()
        with self.assertRaises(hls.Problem):
            proof.verify_playable(self.stage)

    def test_equal_count_and_timing_do_not_authorize_substituted_picture(self):
        proof = self.fixture(4,2)
        hls.verify(self.stage,48,proof)
        self.fixture(4,2,color='blue')
        with self.assertRaisesRegex(hls.Problem,'video payload'):
            hls.verify(self.stage,48,proof)

    def test_fragment_packet_failure_identifies_track_segment_field_and_value(self):
        for track,selector,packet,segment,field,expected in (
            ('video','V:0',51,3,'dts','nonmonotonic (-0.080000 s)'),('audio','a:0',49,2,'duration','1.490521 s outside packet limits')):
            with self.subTest(track=track):
                proof = self.fixture(4,4)
                source,fmt,ends = proof.sources[0]
                raw = bytearray(source.read_bytes())
                if track=='video':
                    box = raw.index(b'tfdt',ends[1])
                    timestamp, = struct.unpack_from('>Q',raw,box+8)
                    struct.pack_into('>Q',raw,box+8,timestamp-1536)
                else:
                    video_header = raw.index(b'tfhd',ends[0])
                    audio_header = raw.index(b'tfhd',video_header+4)
                    struct.pack_into('>I',raw,audio_header+12,71545)
                source.write_bytes(raw)
                with self.assertRaises(hls.Problem) as failure:
                    hls.packet_timeline(source,fmt,selector,lambda:None,ends=ends,phase='original')
                self.assertEqual(failure.exception.issue,dict(reason='packet_timing',track=track,segment=segment))
                self.assertTrue(failure.exception.bad_fragment)
                self.assertEqual(str(failure.exception),
                                 f'{track.title()} segment {segment} packet {packet} · {field} {expected}')

    def test_extra_unchecked_track_cannot_enter_playable_retention(self):
        original = self.fixture(4,2)
        extra = self.root/'extra.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',self.stage,'-map','0:V:0',
                        '-map','0:a:0','-map','0:a:0','-c','copy',extra],check=True)
        ends = original.sources[0][2]
        proof = hls.SourceTiming(extra,original.tracks,{'videoFormat':'mov'},
                                 {0:[(0,None),*((end,None) for end in ends)]},lambda:None,False)
        with self.assertRaisesRegex(hls.Problem,'one video and one audio'):
            proof.verify_playable(extra)

    def test_same_packet_counts_cannot_preserve_substituted_playable_media(self):
        proof = self.fixture(4,2)
        for digest in ('video_hash','audio_hash'):
            with self.subTest(digest=digest),patch.object(hls,digest,side_effect=[b'source',b'changed']):
                with self.assertRaisesRegex(hls.Problem,'differs from the source'):
                    proof.verify_playable(self.stage)

    def test_tagged_playable_mp4_keeps_its_actual_final_sample_and_start_offset(self):
        proof = self.fixture(4,1)
        codecs = proof.verify_playable(self.stage)
        measured = pocket.verify(self.stage,1)
        tagged,_ = pocket.embed_tags(self.stage,dict(ext='mp4',minimum=1),{'title':'Example'},
                                     measured,playable_check=lambda:None)
        hls.verify_playable_remux(self.stage,tagged,codecs,lambda:None)
        def bounds(path,raw):
            packets = list(hls.packet_rows(path,'mov','V:0',lambda:None,ignore_editlist=raw))
            return packets[0][1],packets[-1][2],len(packets)
        self.assertGreater(bounds(self.stage,False)[0],.01)
        self.assertEqual(bounds(self.stage,False),bounds(tagged,False))
        self.assertEqual(bounds(self.stage,True),bounds(tagged,True))

    def test_playable_tagging_preserves_only_independently_measured_final_samples(self):
        for change in ('offset','raw shortened','different count','raw origin','different DTS','different PTS','unrelated offset','unmeasurable'):
            with self.subTest(change=change):
                def packets(path,fmt,selector,check,*,ignore_editlist=False):
                    if selector=='a:0':
                        yield 0,0,.024,0
                        return
                    if change=='unmeasurable' and not ignore_editlist:
                        raise hls.Problem('First packet duration unmeasurable')
                    start = 0 if ignore_editlist else .021
                    first_dts = -.01 if ignore_editlist and change=='raw origin' else start
                    yield start,first_dts,.04,0
                    if ignore_editlist and change=='different count':
                        yield .02,.02,.02,0
                    raw_span = .019 if change=='raw shortened' else .04
                    span = raw_span if ignore_editlist else (.01 if change=='unrelated offset' else .019)
                    pts = .08 if ignore_editlist and change=='different PTS' else .04
                    dts = .08 if ignore_editlist and change=='different DTS' else .04
                    yield start+pts,start+dts,span,0
                with patch.object(hls,'packet_rows',packets):
                    if change=='unmeasurable':
                        with self.assertRaisesRegex(hls.Problem,'unmeasurable'):
                            hls.playable_embedding_filters(self.stage,lambda:None)
                    else:
                        filters = hls.playable_embedding_filters(self.stage,lambda:None)
                        self.assertEqual(filters,hls.last_sample_filter('v',2,.04) if change=='offset' else [])

    def test_playable_remux_rejects_changed_audio_timing_payload_count_or_decode(self):
        original,tagged = self.root/'original',self.root/'tagged'
        for change in ('timing','payload','count','decode','none'):
            with self.subTest(change=change):
                def packets(path,fmt,selector,check):
                    for i in range(2):
                        if path==tagged and selector=='a:0':
                            if change=='count' and i==1:
                                return
                            if change=='timing':
                                yield .10+i,.10+i,.01,0
                                continue
                        yield i,i,.01,0
                def audio(path,fmt,codec):
                    return b'changed' if path==tagged and change=='payload' else b'original'
                def decode(*args):
                    if change=='decode':
                        raise hls.Problem('decode failed')
                with patch.object(hls,'packet_rows',packets),patch.object(hls,'audio_hash',audio), \
                     patch.object(hls,'video_hash',return_value=b'original'),patch.object(hls,'decode_streams',decode):
                    if change=='none':
                        hls.verify_playable_remux(original,tagged,dict(video='h264',audio='aac'),lambda:None)
                    else:
                        with self.assertRaises(hls.Problem):
                            hls.verify_playable_remux(original,tagged,dict(video='h264',audio='aac'),lambda:None)

    def test_complete_packet_counts_do_not_qualify_undecodable_video(self):
        original = self.fixture(4,2)
        probe = subprocess.check_output(['/usr/bin/ffprobe','-v','error','-select_streams','V:0',
                                         '-show_entries','packet=pos,size','-of','json',self.stage])
        packet = json.loads(probe)['packets'][0]
        data = bytearray(self.stage.read_bytes())
        pos,size = int(packet['pos']),int(packet['size'])
        data[pos:pos+size] = bytes(size)
        self.stage.write_bytes(data)
        ends = original.sources[0][2]
        checkpoints = {0:[(0,None),*((end,None) for end in ends)]}
        proof = hls.SourceTiming(self.stage,original.tracks,{'videoFormat':'mov'},checkpoints,lambda:None,False)
        with self.assertRaisesRegex(hls.Problem,'decode completely'):
            proof.verify_playable(self.stage)


    def test_changed_addresses_cannot_repeat_the_same_broken_fragment(self):
        from test_hls import FakeHTTPS
        net = FakeHTTPS({})
        client = hls.Client(net,'fixture')
        job = dict(cancel=threading.Event(),meter=pocket.Meter(),height=720,hlsParallel=1)
        def transfer(alias,init='init',parts='abcdef'):
            net.requests.clear()
            base = 'https://cdn.example.org/'+alias+'/'
            variant = hls.Variant(720,'Included',(base+'playlist.m3u8',))
            job.update(checkpoints={},received=0,segmentsDone=0,hls=hls.Choice('id',variant,(),()))
            job['meter'].begin(0)
            path = self.root/'candidate'
            path.unlink(missing_ok=True)
            track = hls.Track(base+'init',tuple(base+str(i) for i in range(6)),6)
            net.files[track.init] = init.encode()
            net.files.update((url,part.encode()) for url,part in zip(track.segments,parts))
            hls.download_track(client,job,self.stage,pocket.Pacer(),None,track,path,0)
            return track
        track = transfer('first')
        error = hls.Problem('Audio segment 2 packet duration',reason='packet_timing',segment=2,track='audio')
        error.bad_fragment = True
        hls.remember_rejected_prefix(job,[track],error)
        with self.assertRaisesRegex(hls.Problem,'same rejected') as caught:
            transfer('second')
        self.assertEqual(len(net.requests),4)
        self.assertEqual(caught.exception.issue,dict(error.issue,stage='verification'))
        for options in (dict(init='different'),dict(parts='axcdef')):
            transfer('third',**options)
            self.assertEqual(len(net.requests),7)

    def test_original_backward_clock_can_only_keep_a_complete_flagged_copy(self):
        from test_source_audio import SourceAudio
        fixture = SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        proof = self.fixture(4,4,size='160x120')
        source,_,ends = proof.sources[0]
        data = bytearray(source.read_bytes())
        box = data.index(b'tfdt',ends[1])
        timestamp, = struct.unpack_from('>Q',data,box+8)
        struct.pack_into('>Q',data,box+8,timestamp-1536)
        source.write_bytes(data)
        base = 'https://cdn.example.org/'
        init = data.index(b'moof')-4
        fixture.net.files[base+'init.mp4'] = bytes(data[:init])
        lines = ['#EXTM3U','#EXT-X-TARGETDURATION:1','#EXT-X-MAP:URI="init.mp4"']
        for i,end in enumerate(ends):
            part = str(i)+'.m4s'
            fixture.net.files[base+part] = bytes(data[init:end])
            lines.extend(['#EXTINF:1,',part])
            init = end
        url = base+'original.m3u8'
        fixture.net.files[url] = ('\n'.join([*lines,'#EXT-X-ENDLIST',''])).encode()
        q = fixture.queue
        for enabled in (False,True):
            q.action(dict(op='settings',keepUnverified=enabled))
            job = fixture.queue_job(url)
            self.assertNotIn('filename',job)
            self.assertIn('nonmonotonic',job['state'])
            self.assertFalse(q.history or q.records)
            self.assertEqual('unverifiedPath' in job,enabled,job['state'])
            if enabled:
                kept = Path(job['unverifiedPath'])
                for selector in ('V:0','a:0'):
                    self.assertEqual(hls.packet_count(kept,'mov',selector),hls.packet_count(source,'mov',selector))
                self.assertEqual(hls.video_hash(kept,'mov','h264'),hls.video_hash(source,'mov','h264'))
                self.assertEqual(hls.audio_hash(kept,'mov'),hls.audio_hash(source,'mov'))

        for digest in ('video_hash','audio_hash'):
            with patch.object(hls,digest,side_effect=[b'original',b'changed']):
                failed = fixture.queue_job(url)
            self.assertNotIn('unverifiedPath',failed)
            self.assertFalse(q.history or q.records)
        self.assertEqual(list(kept.parent.iterdir()),[kept])

"""All playback and transfer inputs are synthetic."""
from pathlib import Path
import unittest
from unittest.mock import patch

import pocket
import hls
import test_source_audio
import test_reliability


class Recovery(unittest.TestCase):
    def test_unchanged_first_page_does_not_hide_second_representation(self):
        fixture = test_reliability.Reliability()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.q
        old = test_reliability.NEW
        new = old+'?encoding=2'
        fixture.submit(test_reliability.row(url=old,fixed=True))
        def fetch(job,path,pacer):
            if job['url']==old:
                raise hls.Problem('Gone',status=404)
            path.write_bytes(b'ok')
        q.fetch = fetch
        responses = [dict(files=[dict(url=url,height=1080,ext='mp4')],streams=[]) for url in (old,new)]
        with patch.object(q,'discover',side_effect=responses) as discover:
            job = fixture.run_job()
        self.assertEqual(discover.call_count,2)
        self.assertEqual(job.get('url'),new)
        self.assertIn('filename',job)

    def test_unknown_timing_failure_cannot_blacklist_shared_audio(self):
        tracks = [hls.Track('',('v',),1),hls.Track('',('a',),1)]
        issue = hls.Problem('Not measured',reason='invalid_timing')
        pocket.Queue.exclude_failed_media(issue,tracks)
        self.assertIsNone(getattr(issue,'failed_media',None))

    def test_long_gap_opt_in_keeps_playable_result_separate(self):
        for enabled,alternative in [(False,False),(True,False),(True,True)]:
            with self.subTest(enabled=enabled,alternative=alternative):
                fixture = test_source_audio.SourceAudio()
                fixture.setUp()
                try:
                    q = fixture.queue
                    q.action(dict(op='settings',keepUnverified=enabled,diagnostics=True))
                    old = fixture.stream('short',audio_seconds=1)
                    if alternative:
                        fixture.stream('replacement')
                    job = fixture.queue_job(old)
                    self.assertEqual('filename' in job,alternative,job['state'])
                    self.assertEqual('unverifiedPath' in job,enabled and not alternative,job['state'])
                    self.assertEqual(bool(q.history or q.records or q.batch_saved),alternative)
                    if 'unverifiedPath' in job:
                        path = Path(job['unverifiedPath'])
                        self.assertTrue(path.is_file())
                        self.assertEqual(path.parent,fixture.library/'TubePocket Unverified')
                        self.assertIn(str(path),job['state'])
                        self.assertIn('Unverified',job['state'])
                        self.assertTrue(any('Unverified' in event for event in q.events))
                        self.assertFalse(any(str(path) in event for event in q.events))
                        self.assertNotIn(job['ticket'],path.name)
                        self.assertIn(job['id'],q.failed)
                        self.assertNotIn('publication',job)
                finally:
                    fixture.doCleanups()

    def test_best_can_advance_past_equal_copy_to_higher_alternative(self):
        fixture = test_reliability.Reliability()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.q
        fixture.submit(test_reliability.row(url=test_reliability.NEW))
        job = q.waiting[0]
        files = [dict(url=test_reliability.NEW+str(h),height=h,ext='mp4') for h in (1080,1440)]
        failure = hls.Problem('timing',reason='packet_timing')
        client = hls.Client(None,'1')
        with patch.object(q,'discover',return_value=dict(files=files,streams=[])), \
             patch.object(q,'index_quality',return_value=1080),patch.object(pocket,'review_direct'):
            replacement = q.replacement(job,client,failure,set())
        self.assertEqual(replacement['height'],1440)

    def test_flagged_file_never_replaces_an_original_or_follows_a_symlink(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',keepUnverified=True))
        old = fixture.stream('short',audio_seconds=1)
        fixture.library.mkdir(exist_ok=True)
        original = fixture.library/'Original.mp4'
        original.write_bytes(b'preserve')
        elsewhere = fixture.root/'other'
        elsewhere.mkdir()
        (fixture.library/pocket.UNVERIFIED_FOLDER).symlink_to(elsewhere,target_is_directory=True)
        with patch.object(q,'finish_upgrade',side_effect=AssertionError('cleanup attempted')):
            job = fixture.queue_job(old)
        self.assertFalse(list(elsewhere.iterdir()))
        self.assertNotIn('unverifiedPath',job)
        self.assertEqual(original.read_bytes(),b'preserve')
        self.assertFalse(q.history or q.records)

    def test_fixed_quality_probes_matching_stream_before_unrelated_manifests(self):
        from test_hls import FakeHTTPS
        fixture = test_reliability.Reliability()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.q
        fixture.submit(test_reliability.row(url=test_reliability.NEW,fixed=True))
        job = q.waiting[0]
        base = 'https://cdn.example.org/'
        lower,target = base+'low.m3u8',base+'high.m3u8'
        media = b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhigh.ts\n#EXT-X-ENDLIST\n'
        master = b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1920x1080\nalt.m3u8\n'
        net = FakeHTTPS({target:media,lower:master,base+'alt.m3u8':media})
        result = dict(files=[],streams=[dict(url=lower,height=240),dict(url=target,height=1080)])
        with patch.object(q,'discover',return_value=result):
            def replace(excluded):
                return q.replacement(job,hls.Client(net,'fixture'),hls.Problem('Gone',status=404),excluded)
            first = replace(set())
            self.assertEqual(first['hls'].variant.urls,(target,))
            self.assertNotIn(lower,net.requests)
            # A lower advertised hint can still name a master with a valid alternative.
            again = replace({q.track_identity(first['hls'])})
            self.assertEqual(again['hls'].variant.urls,(base+'alt.m3u8',))

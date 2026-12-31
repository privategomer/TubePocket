"""All playback and transfer inputs are synthetic."""
import json
import os
from pathlib import Path
import tempfile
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
                        self.assertTrue(any('No usable alternative · Keeping playable copy for review' in event
                                            for event in q.events))
                        self.assertFalse(any(str(path) in event for event in q.events))
                        self.assertNotIn(job['ticket'],path.name)
                        self.assertIn(job['id'],q.failed)
                        self.assertNotIn('publication',job)
                finally:
                    fixture.doCleanups()

    def test_boolean_migration_and_supported_mode_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefs = root/'settings.json'
            legacy = dict(minimum=720,parallel=2,kib=0,metadata=False)
            for enabled,expected in ((None,'off'),(False,'off'),(True,'separate')):
                prefs.write_text(json.dumps(legacy if enabled is None else dict(legacy,keepUnverified=enabled)))
                q = pocket.Queue(root,prefs=prefs)
                self.assertEqual(q.action(dict(op='status'))['settings']['unverifiedMode'],expected)
            for mode in ('completed','separate','off','completed'):
                q.action(dict(op='settings',unverifiedMode=mode))
                q = pocket.Queue(root,prefs=prefs)
                self.assertEqual(q.config['unverifiedMode'],mode)
                self.assertEqual(q.config['keepUnverified'],mode!='off')
            q.action(dict(op='settings',keepUnverified=True))
            self.assertEqual(q.config['unverifiedMode'],'completed')
            for value in ('normal',None,True,1,{}):
                with self.assertRaisesRegex(pocket.Problem,'unverifiedMode received .*off, separate or completed'):
                    q.action(dict(op='settings',unverifiedMode=value))

    def test_separate_retains_first_candidates_measurements_after_another_source_fails(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',unverifiedMode='separate',metadata=True,exportSource=True,
                      pattern='{title} [{quality}] {height}',nameLimit=64))
        old = fixture.stream('first',height=120,audio_seconds=1)
        fixture.stream('second',height=144,audio_seconds=.5)
        separate = fixture.library/pocket.UNVERIFIED_FOLDER
        separate.mkdir(parents=True)
        (separate/'Example [120p] 120.json').write_text('keep this collision')
        job = fixture.queue_job(old,fixed=False)
        self.assertIn('unverifiedPath',job,job['state'])
        path = Path(job['unverifiedPath'])
        self.assertEqual(path,separate/'Example [120p] 120 (2).mp4')
        self.assertIn('second.ts',[Path(u).name for u in fixture.net.requests])
        exported = json.loads(path.with_suffix('.json').read_text())
        self.assertEqual(q.action(dict(op='status'))['jobs'][0]['measuredHeight'],120)
        self.assertEqual(exported['measuredHeight'],120)
        self.assertEqual(exported['selectedHeight'],120)
        self.assertEqual(exported['sourcePage'],fixture.page)
        self.assertEqual(exported['tags'],['edited'])
        self.assertNotIn('verifiedQuality',exported)
        self.assertEqual(exported['unverifiedReason'],job['unverifiedReason'])
        self.assertEqual(exported['measured']['bytes'],path.stat().st_size)
        self.assertEqual((separate/'Example [120p] 120.json').read_text(),'keep this collision')
        self.assertFalse(q.records or q.history or q.batch_saved)

    def test_changed_retained_candidate_or_revoked_permission_blocks_publication(self):
        for change in ('rewrite','rewrite after tagging','revoke','off'):
            with self.subTest(change=change):
                fixture = test_source_audio.SourceAudio()
                fixture.setUp()
                try:
                    q = fixture.queue
                    q.action(dict(op='settings',unverifiedMode='completed',
                                  embeddingMode='detailed' if change=='rewrite after tagging' else 'off'))
                    url = fixture.stream('short',audio_seconds=1)
                    keep = q.keep_unverified
                    def changed(job,library,candidate):
                        def rewrite(*args):
                            path = candidate[0]
                            stamp = path.stat()
                            with path.open('r+b') as media:
                                media.write(b'changed')
                            os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
                        if change=='rewrite after tagging':
                            with patch.object(q,'index_quality',side_effect=rewrite):
                                return keep(job,library,candidate)
                        if change=='rewrite':
                            rewrite()
                        else:
                            q.action(dict(op='settings',**(
                                {'rights':False} if change=='revoke' else {'unverifiedMode':'off'})))
                        return keep(job,library,candidate)
                    with patch.object(q,'keep_unverified',side_effect=changed) as intercepted:
                        job = fixture.queue_job(url)
                    intercepted.assert_called_once()
                    self.assertNotIn('filename',job)
                    self.assertFalse(q.records or q.history)
                    self.assertFalse(list(fixture.library.glob('*.mp4')))
                finally:
                    fixture.doCleanups()

    def test_playable_non_aac_source_keeps_its_audio_and_tags(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',unverifiedMode='completed'))
        url = fixture.stream('mp3',audio_seconds=1,audio_codec='libmp3lame')
        job = fixture.queue_job(url)
        self.assertIn('filename',job,job['state'])
        self.assertIn('tags embedded',job['state'])
        self.assertIn('unverifiedReason',q.history[0])
        self.assertIsNone(q.quality_history()[job['id']]['highest'])
        path = fixture.library/job['filename']
        self.assertEqual(hls.playable_codecs(path)['audio'],'mp3')
        self.assertEqual(pocket.container_tags(path,['keywords'])['keywords'],'edited')

    def test_changed_candidate_after_destination_checks_is_never_linked(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',unverifiedMode='completed',embeddingMode='off'))
        url = fixture.stream('short',audio_seconds=1)
        publish = q.publish_files
        def changed(job,stage,*args,**options):
            stage.write_bytes(b'changed before link')
            return publish(job,stage,*args,**options)
        with patch.object(q,'publish_files',side_effect=changed):
            job = fixture.queue_job(url)
        self.assertIn('changed before publication',job['state'])
        self.assertNotIn('filename',job)
        self.assertFalse(list(fixture.library.glob('*.mp4')) or q.records or q.history)

    def test_failed_tagging_keeps_decoded_original_and_warning(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',unverifiedMode='completed',metadata=True))
        url = fixture.stream('short',audio_seconds=1)
        with patch.object(pocket,'embed_tags',side_effect=pocket.Problem('tag failure')):
            job = fixture.queue_job(url)
        self.assertIn('tag embedding failed, original kept',job['state'])
        self.assertIsNone(q.quality_history()[job['id']]['highest'])
        path = fixture.library/job['filename']
        hls.decode_streams(path,'mov',('V:0','a:0'),lambda:None)
        self.assertEqual(json.loads(path.with_suffix('.json').read_text())['unverifiedReason'],job['unverifiedReason'])

    def test_sidecar_error_keeps_completed_warning_and_respects_filename_limit(self):
        fixture = test_source_audio.SourceAudio()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.queue
        q.action(dict(op='settings',unverifiedMode='completed',metadata=True,embeddingMode='off',
                      pattern='{quality} '+'x'*65+'{title}',nameLimit=64))
        url = fixture.stream('short',audio_seconds=1)
        with patch.object(pocket,'sidecar',side_effect=OSError('metadata unavailable')):
            job = fixture.queue_job(url)
        path = fixture.library/job['filename']
        self.assertEqual(len(path.stem.encode()),64)
        self.assertTrue(path.name.startswith('120p '))
        self.assertTrue(path.is_file())
        self.assertFalse(path.with_suffix('.json').exists())
        self.assertIn('metadata failed',q.history[0]['state'])
        self.assertFalse(q.history[0]['hasMetadata'])
        self.assertEqual(q.history[0]['unverifiedReason'],job['unverifiedReason'])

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

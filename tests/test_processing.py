import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import hls
import pocket
from test_pocket import batch, clip


class Processing(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.custom = self.root/'selected'
        self.custom.mkdir()
        self.library = self.root/'downloads'
        self.prefs = self.root/'settings.json'
        self.prefs.write_text(json.dumps(dict(minimum=720,parallel=2,kib=0,metadata=True)))
        self.queue = pocket.Queue(self.library,prefs=self.prefs,browser=lambda:False)
        self.queue.paused = True

    def run_job(self):
        job = self.queue.waiting.popleft()
        self.queue.active[job['id']] = job
        self.queue.run(job)
        return job

    def test_effective_storage_at_download_and_legacy_preferences(self):
        q = self.queue
        with patch.dict(os.environ,TMPDIR=str(self.root)):
            self.assertEqual(q.action(dict(op='status'))['temporaryStorage']['path'],str(self.root))
            q.action(dict(op='settings',temporaryFolder=str(self.custom)))
            q = self.queue = pocket.Queue(self.library,prefs=self.prefs)
            q.paused = True
            result = q.action(batch('a'))['temporaryStorage']
            self.assertEqual(result['path'],str(self.custom))
            self.assertGreater(result['availableBytes'],0)
            source = self.root/'clip.mp4'
            clip(source)
            directories = []
            def fetch(job,path,pacer):
                directories.append(path.parent)
                self.assertEqual(path.parent.stat().st_mode & 0o777,0o700)
                job['received'] = job['total'] = path.write_bytes(source.read_bytes())
            q.fetch = fetch
            self.run_job()
            self.assertEqual(directories[0].parent,self.custom)
            self.assertFalse(directories[0].exists())
            self.assertTrue((self.library/q.history[0]['filename']).exists())
            times = q.history[0]['stageTimes']
            self.assertTrue({'verify','tags','tagged','publish','waiting'}<=times.keys())
            self.assertEqual(pocket.Queue(self.library,prefs=self.prefs).history[0]['stageTimes'],times)
            auto = q.action(dict(op='settings',temporaryFolder=''))['temporaryStorage']
            self.assertEqual((auto['path'],auto['source']),(str(self.root),'TMPDIR'))
            del os.environ['TMPDIR']
            self.assertEqual(q.action(dict(op='status'))['temporaryStorage']['path'],'/var/tmp')

    def test_invalid_override_and_missing_storage_never_redirect(self):
        q = self.queue
        for value in ('relative','/test/../invalid',True,None):
            with self.assertRaisesRegex(pocket.Problem,'temporaryFolder received'):
                q.action(dict(op='settings',temporaryFolder=value))
        missing = str(self.root/'absent')
        self.assertIn(missing,q.action(batch('a',temporaryFolder=missing))['temporaryStorage']['error'])
        q.fetch = Mock()
        self.assertIn(missing,self.run_job()['state'])
        q.fetch.assert_not_called()
        self.assertFalse(self.library.exists())

    def test_cleanup_cannot_take_the_lock_of_a_stage_being_created(self):
        create = tempfile.mkdtemp

        def racing_scan(*args, **kwargs):
            path = create(*args, **kwargs)
            # Pause a second worker's cleanup while it owns any lock it took
            # between the creator's mkdir and flock. A duplicate holds the lock.
            def hold_lock(candidate, fd):
                self.addCleanup(os.close, os.dup(fd))
            with patch.object(pocket, 'remove_stage', side_effect=hold_lock):
                pocket.clean_abandoned(self.custom)
            return path

        with patch.object(tempfile, 'mkdtemp', side_effect=racing_scan):
            stage = pocket.staging_folder(self.custom)
        self.addCleanup(stage.cleanup)
        self.assertTrue((Path(stage.name)/pocket.STAGE_MARKER).is_file())

    def test_only_abandoned_private_marked_directories_are_removed(self):
        live = pocket.staging_folder(self.custom)
        self.addCleanup(live.cleanup)
        orphan = pocket.staging_folder(self.custom)
        path = Path(orphan.name)
        (path/'video').write_bytes(b'partial')
        os.close(orphan.fd)
        orphan.fd = None
        other = self.custom/(pocket.STAGE_PREFIX+'abcdefgh')
        other.mkdir(mode=0o700)
        (other/'video').write_bytes(b'keep')
        link = self.custom/(pocket.STAGE_PREFIX+'ijklmnop')
        link.symlink_to(other)
        for _ in range(2):
            pocket.clean_abandoned(self.custom)
            self.assertFalse(path.exists())
            self.assertTrue(Path(live.name).is_dir())
            self.assertTrue(link.is_symlink())
            self.assertEqual((other/'video').read_bytes(),b'keep')

    def test_insufficient_space_before_and_after_transfer(self):
        q = self.queue
        q.action(batch('a',temporaryFolder=str(self.custom)))
        q.fetch = Mock()
        with patch.object(pocket,'free_bytes',return_value=0):
            job = self.run_job()
        q.fetch.assert_not_called()
        self.assertIn('space',job['spaceError'])
        def fetch(job,path,pacer):
            self.assertEqual(job['received'],0)
            job['received'] = job['total'] = path.write_bytes(b'complete')
        q.fetch = fetch
        with patch.object(pocket,'verify',return_value=dict(height=720,width=1280)),patch.object(
                q,'publish',side_effect=pocket.ReservationError('No destination space')):
            q.config['embeddingMode']='off'
            self.run_job()
        self.assertEqual(job['received'],0)
        self.assertIsNone(job['total'])
        self.assertNotIn('partial',job)
        self.assertIs(q.waiting[0],job)
        self.assertFalse(list(self.custom.iterdir()))

    def test_local_deadlines_do_not_trigger_alternative_downloads(self):
        path = self.root/'video'
        path.write_bytes(b'fixture')
        for probe in (lambda:pocket.verify(path,1),lambda:hls.verify(path,720,10)):
            with patch.object(subprocess,'check_output',side_effect=subprocess.TimeoutExpired('ffprobe',40)):
                with self.assertRaises(pocket.Problem) as error:
                    probe()
            self.assertEqual(error.exception.issue['reason'],'processing_timeout')
            self.assertFalse(self.queue.media_failure(error.exception))
        q = self.queue
        q.action(batch('a'))
        def fetch(job,path,pacer):
            path.write_bytes(b'fixture')
        q.fetch = Mock(side_effect=fetch)
        with patch.object(subprocess,'check_output',side_effect=subprocess.TimeoutExpired('ffprobe',40)):
            job = self.run_job()
        self.assertEqual(job['directFailure']['reason'],'processing_timeout')
        self.assertEqual(q.fetch.call_count,1)

    def test_stage_elapsed_is_live_and_accumulates_across_attempts(self):
        q = self.queue
        q.action(batch('a'))
        job = q.waiting[0]
        with patch.object(q,'monotonic',side_effect=[1,2,4,5]):
            q.stage(job,'verify')
            q.stage(job,'tags')
            q.stage(job,'verify')
            live = q.summary(job,4.5)
            self.assertEqual(live['stageMs'],500)
            self.assertEqual(live['stageTimes'],dict(verify=1500,tags=2000))
            q.stage(job,None)
        self.assertEqual(q.summary(job)['stageTimes'],dict(verify=2000,tags=2000))

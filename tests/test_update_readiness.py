"""Offline lifecycle contracts. No service manager, real browser or media source."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock, patch

import engine
import pocket
import update
from test_pocket import row


class Readiness(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root/'library'
        self.library.mkdir()
        self.prefs = self.root/'limits.json'
        self.now = 100
        self.queue = pocket.Queue(self.library,Mock(),self.prefs,monotonic=lambda:self.now)
        self.queue.action(dict(op='settings',rights=True))
        self.queue.action(dict(op='pause',paused=True))
        self.queue.action(dict(op='submit',version=3,approved=True,destination=str(self.library),
                               rows=[row('first'),row('second')]))
        self.controller = Mock()
        self.state = engine.Startup(running=True)
        self.controller.inspect.side_effect = lambda:(self.state,self.queue.control(b'status'))

    def test_empty_pause_survives_update_and_explicit_resume(self):
        prefs = self.root/'empty'/'limits.json'
        prefs.parent.mkdir()
        for paused in (True, False):
            queue = pocket.Queue(self.library, Mock(), prefs)
            queue.action(dict(op='pause', paused=paused))
            self.assertEqual(queue.control(b'update'), dict(note='Stopping'))
            restored = pocket.Queue(self.library, Mock(), prefs)
            self.assertEqual(restored.paused, paused)
            self.assertFalse(restored.pending)

    def test_paused_preflight_read_only_then_atomic_checkpoint(self):
        before = self.queue.session_path.stat().st_mtime_ns
        self.assertEqual(update.ready(self.controller),self.state)
        self.assertEqual(self.queue.session_path.stat().st_mtime_ns,before)
        self.assertEqual(self.queue.control(b'status')['updateReadiness'],'paused')
        with patch.object(pocket,'save_json',side_effect=OSError('full')):
            self.assertIn('not saved',self.queue.control(b'update')['error'])
        self.assertFalse(self.queue.stopping)
        with self.assertRaises(update.BusyError):
            update.ready(self.controller,discard_partials=True)
        self.queue.checkpoint()
        self.assertEqual(self.queue.control(b'update'),dict(note='Stopping'))
        again = pocket.Queue(self.library,Mock(),self.prefs)
        self.assertTrue(again.paused)
        self.assertEqual(list(again.pending),['first','second'])
        self.queue.fetch.assert_not_called()

    def test_late_submission_and_cross_tab_review_lease(self):
        update.ready(self.controller)
        with self.queue.admission:
            self.assertIn('submission',self.queue.control(b'update')['error'])
        self.queue.action(dict(op='status',reviewing=True))
        self.queue.action(dict(op='status',reviewing=False))
        refusal = self.queue.control(b'update-discard')
        self.assertIn('review', refusal['error'])
        with patch.object(engine.socket, 'socket') as socket, patch.object(engine, 'peer', return_value=1):
            channel = socket.return_value.__enter__.return_value
            channel.recv.return_value = json.dumps(refusal).encode()
            with self.assertRaises(engine.UpdateDeferred):
                engine.request(self.root, 'update')
            channel.recv.return_value = b'{"error":"connection failure"}'
            with self.assertRaises(engine.ControlError) as failure:
                engine.request(self.root, 'update')
            self.assertNotIsInstance(failure.exception, engine.UpdateDeferred)
        self.now += 11
        self.assertEqual(self.queue.control(b'update'),dict(note='Stopping'))
        with self.assertRaisesRegex(pocket.Problem,'stopping'):
            self.queue.action(dict(op='submit',approved=True,rows=[row('late')]))

    def test_retry_and_progress_require_conscious_local_discard(self):
        update.ready(self.controller)
        job = self.queue.waiting.popleft()
        self.queue.finish(job,'Network timeout')
        with self.assertRaisesRegex(update.BusyError,'discard-partials'):
            update.ready(self.controller)
        self.assertIn('error',self.queue.control(b'update'))
        self.assertIn('error',self.queue.control(b'update-discard',local=False))
        self.assertFalse(self.queue.stopping)
        self.assertEqual(update.ready(self.controller,discard_partials=True),self.state)
        self.assertEqual(self.queue.control(b'update-discard'),dict(note='Stopping'))
        self.assertEqual(set(pocket.Queue(self.library,Mock(),self.prefs).pending),{'first','second'})

    def test_legacy_feedback_and_unknown_status_fail_closed(self):
        self.controller.inspect.side_effect = None
        for reply,reason in [({'failed':1},'local stop'),({'updateReadiness':'unexpected'},'queue')]:
            self.controller.inspect.return_value = self.state,reply
            with self.assertRaisesRegex(update.BusyError,reason):
                update.ready(self.controller,discard_partials=True)


class Settings(unittest.TestCase):
    def test_fixed_packaged_argv_and_separate_activation(self):
        with patch.object(Path,'is_file',return_value=True), patch.object(pocket.subprocess,'run') as run:
            for value in ['restart','--other',None,[]]:
                with self.assertRaises(pocket.Problem):
                    pocket.update_settings(dict(action=value,approved=True))
            with self.assertRaises(pocket.Problem):
                pocket.update_settings(dict(action='return-to-stable'))
            run.assert_not_called()
            run.return_value.stdout = json.dumps(dict(state='up-to-date'))
            self.assertEqual(pocket.update_settings(dict(action='status',browserVersion=pocket.DISPLAY_VERSION)),
                             dict(state='up-to-date'))
            self.assertEqual(run.call_args.args[0][-2:],['--browser-version',pocket.VERSION])
            self.assertEqual(pocket.update_settings(dict(action='check',approved=True,history='private')),
                             dict(scheduled=True))
            args = run.call_args.args[0]
            self.assertEqual(args[0],'/usr/bin/systemd-run')
            self.assertEqual(args[-4:],['/usr/lib/tubepocket/stable.py','--root',str(pocket.ROOT),'check'])
            self.assertNotIn('private',args)

    def test_package_absent_in_source_only_install(self):
        with patch.object(Path,'is_file',return_value=False):
            self.assertIsNone(pocket.update_settings(dict(action='status'))['automatic'])
            with self.assertRaisesRegex(pocket.Problem,'native package'):
                pocket.update_settings(dict(action='check',approved=True))

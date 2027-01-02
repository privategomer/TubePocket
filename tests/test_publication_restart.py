"""Process loss at each filesystem publication boundary."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket
from test_candidate_tagging import page_info


class Interrupted(BaseException):
    """Leave disk state intact, as if the helper process exited."""


class PublicationRestart(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.library = self.root/'out'
        self.library.mkdir()
        self.queue = q = self.restart()
        q.action(dict(op='settings',rights=True,metadata=False))
        q.action(dict(op='pause',paused=True))
        item = dict(info=page_info('https://example.org/watch/test'),
                    best=dict(height=720,ext='mp4',url='https://cdn.example.org/test.mp4?signature=private'))
        self.job = job = pocket.validate(item,q.config,reviewed=True)
        self.key = job['id']
        job.update(location=q.action(dict(op='status'))['destination'],epoch=q.permission_epoch)
        q.freeze_download(job,'1'*32)
        q.enqueue(job)
        q.checkpoint()
        self.stage = self.root/'video'
        self.stage.write_bytes(b'verified data')

    def restart(self):
        return pocket.Queue(self.library,prefs=self.root/'limits.json',clock=lambda:100)

    def publish(self):
        return self.queue.publish(self.job,self.stage,dict(height=720,bytes=self.stage.stat().st_size))

    def test_before_link_can_resume(self):
        with patch.object(os,'link',side_effect=Interrupted),self.assertRaises(Interrupted):
            self.publish()
        restored = self.restart()
        self.assertEqual([job['ticket'] for job in restored.waiting],[self.job['ticket']])
        self.assertFalse(restored.records)
        self.assertFalse(list(self.library.iterdir()))

    def test_after_link_recovers_one_occurrence_even_on_another_restart(self):
        with patch.object(self.queue,'record_publication',side_effect=Interrupted), self.assertRaises(Interrupted):
            self.publish()
        self.assertNotIn('signature', (self.root/'session.json').read_text())
        data = json.loads(self.queue.session_path.read_text())
        data['choices'].append(None)
        data['completed'].append(None)
        data['recovery']['rows'].append(None)
        self.queue.session_path.write_text(json.dumps(data))
        for _ in range(2):
            restored = self.restart()
            self.assertFalse(restored.session_error)
            self.assertEqual(restored.records,{self.key:[100]})
            self.assertEqual(len(restored.history),1)
            self.assertFalse(restored.waiting or restored.pending)
            self.assertEqual(restored.history[0]['occurrence'],self.job['occurrence'])
            self.assertNotIn('savedFileId',restored.details[self.key][0])
            self.assertFalse(restored.publications)
        self.assertEqual(len(list(self.library.iterdir())),1)

    def test_history_wins_over_stale_intent_with_equal_clock(self):
        self.queue.records[self.key] = [100]
        self.queue.details[self.key] = [None]
        self.publish()
        restored = self.restart()
        self.assertFalse(restored.waiting or restored.pending)
        self.assertEqual(restored.records,{self.key:[100,100]})
        self.assertEqual(restored.details[self.key][1]['verifiedQuality'],720)
        self.assertEqual(restored.history[0]['occurrence'],self.job['occurrence'])

    def test_blocked_publication_does_not_stop_a_later_download(self):
        q = self.queue
        item = dict(info=page_info('https://example.org/watch/next'),
                    best=dict(height=720,ext='mp4',url='https://cdn.example.org/next.mp4'))
        other = pocket.validate(item,q.config,reviewed=True)
        other.update(location=self.job['location'],epoch=q.permission_epoch)
        q.freeze_download(other,'2'*32)
        q.enqueue(other)
        with patch.object(q,'record_publication',side_effect=Interrupted), self.assertRaises(Interrupted):
            self.publish()
        entered,release = threading.Event(),threading.Event()
        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Startup waited for an unresponsive mount')
            return True
        try:
            with patch.object(pocket.Queue,'probe_publication',side_effect=blocked), patch.object(pocket,'FOLDER_SECONDS',0.2):
                restored = self.restart()
            self.assertTrue(entered.is_set())
            self.assertIn(self.key,restored.pending)
            self.assertEqual([j['id'] for j in restored.waiting],[other['id']])
            self.assertFalse(restored.records)
        finally:
            release.set()

    def test_replacement_is_never_adopted_or_published_again(self):
        with patch.object(self.queue,'record_publication',side_effect=Interrupted), self.assertRaises(Interrupted):
            self.publish()
        path = self.library/self.job['filename']
        path.unlink()
        path.write_bytes(b'another file')
        restored = self.restart()
        self.assertFalse(restored.records or restored.waiting)
        self.assertIn(self.key,restored.pending)
        self.assertEqual(path.read_bytes(),b'another file')
        restored.checkpoint()
        self.assertIsNone(json.loads(restored.session_path.read_text())['instructions'][self.key])

    def test_history_failure_keeps_intent_until_durable_retry(self):
        with patch.object(pocket,'save_history',side_effect=OSError):
            self.publish()
            self.queue.checkpoint()
        self.assertIn(self.key,json.loads(self.queue.session_path.read_text())['publishing'])
        self.queue.retry_history()
        self.queue.checkpoint()
        self.assertNotIn('publishing',json.loads(self.queue.session_path.read_text()))
        self.assertEqual(self.restart().records,{self.key:[100]})

    def test_separate_copy_cannot_create_history_or_replay_after_link(self):
        q = self.queue
        folder = self.library/pocket.UNVERIFIED_FOLDER
        folder.mkdir()
        fd = os.open(folder,os.O_DIRECTORY)
        self.addCleanup(os.close,fd)
        stamp = pocket.file_stamp(self.stage.stat())
        saved = dict(self.job,unverifiedReason='Check timing')
        original = os.link
        def interrupted(*args,**kwargs):
            original(*args,**kwargs)
            raise Interrupted
        with q.delivery(saved,self.stage,fd,stamp,folder) as delivery, q.guard, \
                patch.object(os,'link',side_effect=interrupted), self.assertRaises(Interrupted):
            q.publish_files(saved,self.stage,dict(height=720),folder,fd,pocket.file_identity(os.fstat(fd))[:2],
                            completed=False,expected_stamp=stamp,delivery=delivery,live=self.job)
        self.assertEqual(len(list(folder.iterdir())),1)
        for _ in range(2):
            restored = self.restart()
            self.assertFalse(restored.records or restored.history or restored.waiting or restored.session_error)
            self.assertIn(self.key,restored.pending)
            restored.checkpoint()

    def test_history_clear_cannot_resurrect_a_failed_write(self):
        with patch.object(pocket,'save_history',side_effect=OSError):
            self.publish()
            self.queue.checkpoint()
        self.assertTrue(self.queue.history_error)
        # Stop immediately after clearing history, before the ordinary final
        # action checkpoint can hide an incorrect write order.
        self.queue.clear_history('all')
        restored = self.restart()
        self.assertFalse(restored.records or restored.history or restored.waiting)
        self.assertEqual(len(list(self.library.iterdir())),1)

    def test_failed_checkpoint_cannot_expose_a_file(self):
        with patch.object(pocket,'save_json',side_effect=OSError),self.assertRaises(pocket.Problem):
            self.publish()
        self.assertFalse(list(self.library.iterdir()))
        self.assertFalse(self.queue.records)

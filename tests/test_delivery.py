"""Delivery stays private until complete and never authorizes cleanup on failure."""
import errno
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket
import test_upgrades
from test_pocket import row


class Delivery(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.library = self.root/'out'
        self.library.mkdir()
        self.q = pocket.Queue(self.library)
        self.job = pocket.validate(row(),self.q.config)
        self.job.update(location=pocket.destination(self.library,'Custom folder'),number=1)
        self.media = b'0123456789'*120000

    def prepare(self,where='/dev/shm'):
        partial = tempfile.TemporaryDirectory(dir=where)
        self.addCleanup(partial.cleanup)
        self.job['partial'] = partial
        self.source = Path(partial.name)/'movie'
        self.source.write_bytes(self.media)
        self.job['verifiedStageStamp'] = pocket.file_stamp(self.source.stat())

    def publish(self):
        return self.q.publish(self.job,self.source,dict(height=720,bytes=len(self.media)))

    def test_same_mount_publishes_exact_inode(self):
        self.prepare(self.root)
        before = self.source.stat()
        self.assertEqual(self.publish(),'Saved')
        target = self.library/self.job['filename']
        self.assertTrue(os.path.samestat(before,target.stat()))
        self.assertNotIn('copyBytes',self.job)
        self.assertEqual(target.stat().st_nlink,1)
        self.assertEqual(self.job['publishedStamp'],pocket.file_stamp(target.stat()))

    def test_changed_source_cannot_replace_verified_stage(self):
        self.prepare(self.root)
        self.source.write_bytes(self.media[::-1])
        with self.assertRaises(pocket.Problem):
            self.publish()
        self.assertFalse(list(self.library.iterdir()))

    def test_copy_under_collision_with_named_fallback(self):
        self.prepare()
        self.q.records_path = self.root/'history.json'
        existing = self.library/(pocket.stem_for(self.job,dict(height=720))+'.mp4')
        existing.write_bytes(b'existing')
        calls = []
        create = os.open
        write = os.write
        def fallback(path,flags,*args,**kwargs):
            if flags & os.O_TMPFILE == os.O_TMPFILE:
                raise OSError(errno.EOPNOTSUPP,'Unsupported')
            return create(path,flags,*args,**kwargs)
        def observe(fd,chunk):
            calls.append(len(chunk))
            self.assertEqual(list(self.library.glob('*.mp4')),[existing])
            self.assertEqual(os.fstat(fd).st_mode & 0o777,0o600)
            return write(fd,chunk)
        mask = os.umask(0o022)
        try:
            with patch.object(os,'open',side_effect=fallback),patch.object(os,'write',side_effect=observe):
                self.assertEqual(self.publish(),'Saved')
        finally:
            os.umask(mask)
        target = self.library/self.job['filename']
        self.assertEqual(sum(calls),len(self.media))
        self.assertEqual((self.job['copyBytes'],self.job['copyTotal']),(len(self.media),)*2)
        self.assertIn(' (2).',target.name)
        self.assertEqual(target.read_bytes(),self.media)
        self.assertNotIn(self.q.COPY_MARKER,os.listxattr(target))
        self.assertFalse(list(self.root.glob('.tube-copy-*.lock')))
        self.assertEqual(target.with_suffix('.json').stat().st_mode & 0o777,0o600)
        self.assertEqual(existing.read_bytes(),b'existing')
        self.assertEqual(self.job['publishedStamp'],pocket.file_stamp(target.stat()))
        self.assertEqual(target.stat().st_nlink,1)
        self.assertFalse(list(self.library.glob('.*')))

    def test_only_abandoned_private_receipts_with_matching_markers_are_reclaimed(self):
        self.q.records_path = self.root/'history.json'
        directory = os.open(self.library,os.O_DIRECTORY)
        self.addCleanup(os.close,directory)
        create = os.open
        def fallback(path,flags,*args,**kwargs):
            if flags & os.O_TMPFILE == os.O_TMPFILE:
                raise OSError(errno.EOPNOTSUPP,'Unsupported')
            return create(path,flags,*args,**kwargs)
        with patch.object(os,'open',side_effect=fallback),self.q.delivery_file(directory,self.library) as active:
            fd,name,marked = active
            if not marked:
                self.skipTest('Filesystem does not support extended attributes')
            receipt = self.root/(name+'.lock')
            key,inode,token = json.loads(receipt.read_text())
            self.assertEqual(os.getxattr(fd,self.q.COPY_MARKER),token.encode())
            self.q.reclaim_copies(directory,self.library)
            self.assertTrue((self.library/name).exists())
        self.assertFalse(receipt.exists())
        self.assertFalse((self.library/name).exists())
        for kind in ('unrelated','replaced','folder','owned'):
            with self.subTest(kind=kind):
                path = self.library/name
                path.write_bytes(b'partial')
                path.chmod(0o600)
                if kind!='replaced':
                    os.setxattr(path,self.q.COPY_MARKER,token.encode())
                if kind!='unrelated':
                    # Simulate immediate reuse of the inode by a new file.
                    receipt.write_text(json.dumps([key if kind!='folder' else 'different',
                                                   path.stat().st_ino,token]))
                    receipt.chmod(0o600)
                self.q.reclaim_copies(directory,self.library)
                self.assertEqual(path.exists(),kind!='owned')
                self.assertEqual(receipt.exists(),kind in ('replaced','folder'))
                path.unlink(missing_ok=True)
                receipt.unlink(missing_ok=True)

    def test_revocation_and_faults_do_not_expose_a_filename(self):
        self.prepare()
        write = os.write
        for kind in ('cancel','folder','short','sync','space','truncate','source'):
            with self.subTest(kind=kind):
                self.job['cancel'].clear()
                def inject(fd,chunk):
                    if kind=='cancel':
                        def cancel():
                            with self.q.guard:
                                self.job['cancel'].set()
                        worker = threading.Thread(target=cancel)
                        worker.start()
                        worker.join(timeout=3)
                        self.assertFalse(worker.is_alive(),'copy blocked Queue controls')
                    elif kind=='folder' and self.library.exists() and not (self.root/'moved').exists():
                        self.library.rename(self.root/'moved')
                        self.library.mkdir()
                    elif kind=='short':
                        return 0
                    elif kind=='source':
                        self.source.write_bytes(self.media[::-1])
                    amount = write(fd,chunk)
                    if kind=='truncate':
                        os.ftruncate(fd,0)
                    return amount
                with patch.object(os,'write',side_effect=inject), \
                     patch.object(os,'fsync',side_effect=OSError('sync failed') if kind=='sync' else None), \
                     patch.object(pocket,'require_space',side_effect=pocket.Problem('full') if kind=='space' else None), \
                     self.assertRaises((pocket.Problem,OSError)):
                    self.publish()
                self.assertFalse(self.q.records)
                self.assertFalse(list(self.library.iterdir()))
                if kind=='folder':
                    self.library.rmdir()
                    (self.root/'moved').rename(self.library)
                    self.assertFalse(list(self.library.iterdir()))


class UpgradeDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_upgrades.VerifiedUpgrade.setUpClass()
        cls.addClassCleanup(test_upgrades.VerifiedUpgrade.doClassCleanups)

    def exercise(self,kind):
        fixture = test_upgrades.VerifiedUpgrade()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        q = fixture.q
        q.action(fixture.request())
        write,sync = os.write,os.fsync
        called = []
        def copy(fd,chunk):
            called.append(fd)
            return write(fd,b'X'+chunk[1:] if kind=='corrupt' else chunk)
        def finish(fd):
            if kind=='sync' and fd in called:
                raise OSError('sync failed')
            sync(fd)
        remove = q.remove_older
        def race(job,*args):
            if kind in ('video','sidecar'):
                path = fixture.output/job['filename']
                if kind=='sidecar':
                    path = path.with_suffix('.json')
                stamp = path.stat()
                data = path.read_bytes()
                path.write_bytes(data[:-1]+bytes([data[-1]^1]))
                os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            return remove(job,*args)
        link = os.link
        linked = []
        def change_after_link(source,name,**kwargs):
            link(source,name,**kwargs)
            if kind.startswith('link') and name.endswith('.mp4'):
                path = fixture.output/name
                info = path.stat()
                with path.open('r+b') as output:
                    offset = output.read().index(b'mdat')+50
                    output.seek(offset)
                    output.write(bytes(500))
                os.utime(path,ns=(info.st_atime_ns,info.st_mtime_ns))
                linked.append(path)
        partial = tempfile.TemporaryDirectory(dir=fixture.base if kind=='linkLocal' else '/dev/shm')
        self.addCleanup(partial.cleanup)
        q.waiting[0]['partial'] = partial
        with patch.object(os,'write',side_effect=copy),patch.object(os,'fsync',side_effect=finish), \
             patch.object(q,'remove_older',side_effect=race),patch.object(os,'link',side_effect=change_after_link):
            job = fixture.execute()
        self.assertEqual(bool(called),kind!='linkLocal',job['state'])
        self.assertEqual(bool(linked),kind.startswith('link'))
        if kind=='success':
            self.assertFalse(fixture.path.exists(),job['cleanup'])
            self.assertIn('Removed',job['cleanup'][0]['result'])
        else:
            self.assertTrue(fixture.path.exists())
            self.assertEqual(fixture.path.read_bytes(),fixture.low.read_bytes())
            self.assertIn('Kept',job['cleanup'][0]['result'])
            if kind.startswith('link'):
                slot = q.details[job['id']][-1]
                self.assertIn('unverifiedReason',slot)
                self.assertNotIn('verifiedQuality',slot)
                self.assertNotIn('savedFileId',slot)
            elif kind in ('video','sidecar'):
                self.assertIn('filename',job)
                self.assertIn('changed',job['cleanup'][0]['result'])
            else:
                self.assertIsNone(job.get('filename'))
                self.assertFalse(list(fixture.output.iterdir()))

    def test_removal_only_after_successful_delivery(self):
        for kind in ('success','corrupt','sync','video','sidecar','linkLocal','linkCopy'):
            with self.subTest(kind=kind):
                self.exercise(kind)

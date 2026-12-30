import base64
from contextlib import contextmanager
import gzip
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

import engine
import pocket
import update


class SimulatedEngine:
    def __init__(self, state):
        self.state = state
        self.calls = []

    def inspect(self):
        return self.state, None

    @contextmanager
    def stopped(self, previous, *, updating):
        assert previous == self.state and updating
        self.calls.append('stop')
        self.state = engine.Startup(previous.managed)
        yield

    def restore(self, state):
        self.calls.append('restore')
        self.state = state


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base/'installation'
        self.source = self.base/'source'
        for name in update.RUNTIME:
            for directory in (self.root, self.source):
                dest = directory/name
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(update.ROOT/name, dest)
        self.private = self.root/'private'
        self.private.mkdir(mode=0o700)
        (self.private/'key').write_text('a'*64)
        (self.private/'nested'/'empty').mkdir(parents=True)
        (self.private/'nested/state').write_bytes(b'\x00\xff')
        (self.private/'limits.json').write_text('{"folder":"/synthetic"}')
        (self.private/'history.json').write_text('{"a":[100]}')
        subprocess.run(['/usr/bin/python3','-B','pocket.py','prepare'], cwd=self.root,
                       check=True, capture_output=True)
        self.original = update.inventory(self.root)
        self.engine = SimulatedEngine(engine.Startup(True, True, True, True))
        self.update = update.Update(self.root, self.engine)
        quiet = patch('builtins.print')
        self.output = quiet.start()
        self.addCleanup(quiet.stop)

    def package(self, tag='A'):
        path = self.base/(tag+'.tar.gz')
        with (self.source/'pocket.template.js').open('a') as stream:
            stream.write('\n// test build ' + tag + '\n')
        update.package(self.source, path)
        return path

    def test_three_builds_and_exact_rollback(self):
        builds = set()
        for tag in 'ABC':
            previous = self.engine.state
            self.update.run(self.package(tag))
            self.assertEqual(self.engine.state, previous)
            if tag == 'A':
                protected = update.checksum(self.update.original/'backup.zip')
            self.assertEqual(protected, update.checksum(self.update.original/'backup.zip'))
            self.assertEqual(update.verify_backup(self.update.original), self.original)
            self.assertFalse(self.update.work.exists())
            self.assertEqual((self.private/'key').read_bytes(), b'a'*64)
            self.assertEqual((self.private/'limits.json').read_text(), '{"folder":"/synthetic"}')
            script = (self.root/update.SCRIPT).read_text()
            identifier = (self.root/update.BUILD).read_text().strip()
            builds.add(identifier)
            packed = re.search(r'const packed="([^"]+)";', script)[1]
            panel = gzip.decompress(base64.b64decode(packed)).decode()
            self.assertIn('v' + pocket.VERSION + ' · Dev ' + identifier, panel)
            self.assertRegex(script, r'// @version +'+re.escape(pocket.VERSION)+r'\n')
            self.assertIn('// test build ' + tag, script)
            self.assertIn('a'*64, script)
            (self.private/'history.json').write_text('{"a":[100,200]}')
            (self.private/'extra').write_text(tag)
            (self.private/'nested/state').unlink(missing_ok=True)
            self.engine.state = (engine.Startup(True, True, True) if tag == 'A' else
                                 engine.Startup(True) if tag == 'B' else engine.Startup(running=True))
        self.assertEqual(len(builds), 3)
        self.update.run()
        self.assertEqual(update.inventory(self.root), self.original)
        self.assertFalse(self.update.original.exists())
        self.assertEqual(self.engine.state, engine.Startup(running=True))
        recovered, = self.update.state.glob('recovered-*')
        self.assertEqual((recovered/'extra').read_text(), 'C')
        self.assertEqual((recovered/'history.json').read_text(), '{"a":[100,200]}')
        self.assertFalse((recovered/'pocket.py').exists())
        with self.assertRaisesRegex(update.UpdateError, 'No protected original'):
            self.update.run()

    def test_package_rejections_precede_stop(self):
        path = self.package()
        files = update.read_package(path)
        self.assertEqual(set(files), {*update.RUNTIME, update.MANIFEST})
        for name, kind in (('../x', tarfile.REGTYPE), ('private/key', tarfile.REGTYPE),
                           ('VERSION', tarfile.SYMTYPE), ('VERSION', tarfile.REGTYPE)):
            with tarfile.open(path, 'w:gz') as archive:
                for entry, data in [*files.items(), (name, b'X')]:
                    member = tarfile.TarInfo(entry)
                    member.type = kind if data == b'X' else tarfile.REGTYPE
                    member.size = len(data)
                    archive.addfile(member, BytesIO(data))
            with self.assertRaises(update.UpdateError):
                self.update.run(path)
        with tarfile.open(path, 'w:gz') as archive:
            for name, data in dict(files, VERSION=b'2.0.0').items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
        with self.assertRaisesRegex(update.UpdateError, 'checksum'):
            self.update.run(path)
        path.write_bytes(path.read_bytes()[:-5])
        with self.assertRaises(EOFError):
            self.update.run(path)
        self.assertEqual(self.engine.calls, [])
        self.assertEqual(update.inventory(self.root), self.original)

    def test_missing_or_corrupt_backup_never_replaced(self):
        self.update.run(self.package())
        version = update.inventory(self.root)
        backup = self.update.original/'backup.zip'
        backup.chmod(0o600)
        backup.write_bytes(b'broken')
        second = self.package('B')
        for request in (second, None):
            with self.assertRaisesRegex(update.UpdateError, 'checksum'):
                self.update.run(request)
            self.assertEqual(update.inventory(self.root), version)
            self.assertEqual(backup.read_bytes(), b'broken')
        shutil.rmtree(self.update.original)
        with self.assertRaisesRegex(update.UpdateError, 'Missing original'):
            self.update.run(second)

    def test_backup_space_and_prepare_failure(self):
        previous = self.engine.state
        package = self.package()
        with patch.object(shutil, 'disk_usage', return_value=Mock(free=12)):
            with self.assertRaisesRegex(update.UpdateError, 'Insufficient'):
                self.update.run(package)
        self.assertFalse(self.update.original.exists())
        self.assertEqual(self.engine.state, previous)
        self.assertEqual(update.inventory(self.root), self.original)
        (self.source/'pocket.template.js').write_text('incomplete')
        with self.assertRaisesRegex(update.UpdateError, 'preparation failed'):
            self.update.run(self.package('broken'))
        self.assertEqual(self.engine.state, previous)
        self.assertEqual(update.inventory(self.root), self.original)

    def test_linked_private_and_runtime_refused(self):
        package = self.package()
        for name in ('private/linked', 'art'):
            path = self.root/name
            if path.exists():
                path.rename(self.base/'art')
            path.symlink_to(self.base/'art')
            with self.assertRaises(update.UpdateError):
                self.update.run(package)
            self.assertTrue(path.is_symlink())
            path.unlink()
        self.assertFalse(self.update.original.exists())

    def interrupt(self, package, after, failure):
        replace = update.replace_file
        def inject(source, destination):
            replace(source, destination)
            if destination == self.root/after and 'next' in source.parts:
                raise failure
        with patch.object(update, 'replace_file', inject), self.assertRaises(type(failure)):
            self.update.run(package)

    def test_replace_failure_undo_and_interrupted_apply(self):
        previous = self.engine.state
        package = self.package()
        self.interrupt(package, update.SCRIPT, OSError('full'))
        self.assertEqual(update.inventory(self.root), self.original)
        self.assertEqual(self.engine.state, previous)
        self.assertFalse(self.update.transaction.exists())
        self.interrupt(package, 'pocket.template.js', KeyboardInterrupt())
        self.assertTrue(self.update.transaction.exists())
        with self.assertRaisesRegex(update.UpdateError, 'recover'):
            self.update.run(package)
        with self.assertRaisesRegex(engine.ControlError, 'recover'), engine.lifetime(self.root):
            self.fail('activated during update')
        self.update.recover()
        self.assertEqual(update.inventory(self.root), self.original)
        self.assertEqual(self.engine.state, previous)

    def test_interrupted_rollback_restores_development_state(self):
        self.update.run(self.package())
        (self.private/'extra').write_text('new')
        before = update.inventory(self.root)
        self.interrupt(None, 'private', KeyboardInterrupt())
        self.update.recover()
        self.assertEqual(update.inventory(self.root), before)
        self.assertEqual(update.verify_backup(self.update.original), self.original)
        self.update.run()
        self.assertEqual(update.inventory(self.root), self.original)

    def test_busy_update_never_switches_or_stops(self):
        package = self.package()
        for key in ('active', 'held', 'waiting', 'failed', 'reviewing', 'sessionError'):
            with patch.object(self.engine, 'inspect', return_value=(self.engine.state, {key:1})):
                with self.assertRaisesRegex(update.UpdateError, 'Finish retries'):
                    self.update.run(package)
        self.assertFalse(self.engine.calls)
        self.assertFalse(self.update.transaction.exists())
        self.assertFalse(self.update.original.exists())
        self.assertEqual(update.inventory(self.root), self.original)

    def test_recover_restore_after_restart_error(self):
        previous = self.engine.state
        with patch.object(self.engine, 'restore', side_effect=engine.ControlError('restart')):
            with self.assertRaises(engine.ControlError):
                self.update.run(self.package())
        self.assertTrue(self.update.resume.exists())
        self.update.recover()
        self.assertEqual(self.engine.state, previous)
        self.assertFalse(self.update.resume.exists())
        self.assertTrue((self.root/update.BUILD).exists())

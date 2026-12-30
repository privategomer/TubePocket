"""Synthetic replacements only. Never contact a real socket or service manager."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import deploy
import engine
import update


class Deployment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.kit = Path(temp.name).resolve()/'kit'
        with patch('builtins.print'):
            update.kit(update.ROOT, cls.kit)
        cls.digest = deploy.verify(cls.kit)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        self.base = Path(temp.name).resolve()
        self.root = self.base/'Paired TubePocket'
        self.private = self.root/'private'
        self.private.mkdir(parents=True)
        for name in update.RUNTIME:
            if name in update.TOOLS:
                continue
            dest = self.root/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(update.ROOT/name, dest)
        (self.root/'pocket.py').write_text('# Older TubePocket helper\n')
        (self.private/'key').write_bytes(b'a'*64)
        (self.root/update.SCRIPT).write_bytes(b'const key = "' + b'a'*64 + b'";')
        (self.private/'history.json').write_bytes(b'{"sample":[100]}')
        self.before = update.inventory(self.root)
        self.mock(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.base/'config')))
        self.output = self.mock(patch('builtins.print'))
        self.ctl = self.mock(patch.object(engine, 'systemctl', side_effect=AssertionError('real service')))
        self.channel = self.mock(patch.object(engine, 'request', return_value=None))
        self.port = self.mock(patch.object(engine, 'port_free'))

    def mock(self, obj):
        self.addCleanup(obj.stop)
        return obj.start()

    def run_kit(self, *args):
        with patch.object(deploy, '__file__', str(self.kit/'deploy.py')), \
                patch.object(sys, 'argv', ['deploy.py', *args]), patch.object(sys, 'path', sys.path[:]), \
                patch.object(sys, 'dont_write_bytecode', True), patch.object(Path, 'cwd', return_value=self.root):
            deploy.main()

    def test_existing_installation_replaced_and_rolled_back_exactly(self):
        self.run_kit('--check')
        self.assertFalse((self.root/'.tubepocket').exists())
        self.run_kit()
        self.output.assert_any_call(str(self.root/update.SCRIPT))
        self.assertNotIn(str(self.kit/update.SCRIPT), str(self.output.call_args_list))
        state = self.root/'.tubepocket'
        original = state/'original'
        self.assertEqual(update.verify_backup(original), self.before)
        self.assertTrue(all((self.root/name).exists() for name in update.TOOLS))
        self.assertEqual((self.private/'history.json').read_bytes(), b'{"sample":[100]}')
        self.assertIn(b'a'*64, (self.root/update.SCRIPT).read_bytes())
        self.assertEqual((self.root/update.BUILD).read_text().strip(),
                         update.build(update.read_package(self.kit/update.ARCHIVE)))
        saved = update.checksum(original/'backup.zip')
        self.run_kit()
        self.assertEqual(update.checksum(original/'backup.zip'), saved)
        self.output.reset_mock()
        update.Update(self.root, engine.Engine(self.root, engine.ADDRESS)).run()
        self.output.assert_any_call(str(self.root/update.SCRIPT))
        recovered, = state.glob('recovered-*')
        self.assertIn(str(recovered), str(self.output.call_args_list))
        self.assertEqual(update.inventory(self.root), self.before)
        self.assertFalse(any((self.root/name).exists() for name in update.TOOLS))
        self.ctl.assert_not_called()

    def test_legacy_service_wait_then_idle(self):
        running = engine.Startup(True, True, True, True)
        idle = engine.Startup(True, True, True)
        with patch.object(engine.Engine, 'units', side_effect=[running, idle, idle]), \
                patch.object(update.time, 'sleep') as wait:
            self.run_kit('--check')
        wait.assert_called_once()
        self.assertFalse((self.root/'.tubepocket').exists())
        with patch.object(engine.Engine, 'units', return_value=running), patch.object(update.time, 'sleep'):
            with self.assertRaisesRegex(update.UpdateError, 'still active'):
                update.deploy(self.root, self.kit, self.digest)
        self.assertEqual(update.inventory(self.root), self.before)
        self.assertFalse((self.root/'.tubepocket').exists())

    def test_managed_replacement_restores_listener_after_verification(self):
        files = engine.unit_files(self.root, engine.ADDRESS)
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        service, listener = files
        changes = []
        enabled = listening = True

        def manager(action, *args):
            nonlocal enabled, listening
            if action == 'show':
                path = service if args[0] == service.name else listener
                active = path == listener and listening
                return (f'FragmentPath={path}\nDropInPaths=\nLoadState=loaded\nNeedDaemonReload=no\n'
                        f'ActiveState={"active" if active else "inactive"}\n'
                        f'UnitFileState={"enabled" if enabled else "disabled"}\n')
            changes.append((action, *args))
            if action == 'disable':
                self.assertEqual(update.inventory(self.root), self.before)
                enabled = listening = False
            elif action == 'enable':
                self.assertEqual(update.verify_backup(self.root/'.tubepocket/original'), self.before)
                self.assertTrue((self.root/update.BUILD).is_file())
                enabled = True
            elif action == 'start' and args == (listener.name,):
                listening = True
            else:
                self.fail('Unexpected service change')

        self.ctl.side_effect = manager
        self.run_kit()
        self.assertEqual(changes, [('disable', '--now', listener.name),
                                   ('enable', listener.name), ('start', listener.name)])
        self.assertEqual({path:path.read_text() for path in files}, files)
        self.assertTrue(enabled and listening)

    def test_other_registered_copy_refused_before_writes(self):
        for path, content in engine.unit_files(self.base/'other', engine.ADDRESS).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        with self.assertRaisesRegex(engine.ControlError, 'Conflicting unit'):
            update.deploy(self.root, self.kit, self.digest)
        self.assertFalse((self.root/'.tubepocket').exists())
        self.assertEqual(update.inventory(self.root), self.before)
        self.channel.assert_not_called()

    def test_missing_pairing_and_incomplete_tools_refused(self):
        with self.assertRaisesRegex(update.UpdateError, 'existing paired'):
            update.deploy(self.base, self.kit, self.digest)
        self.assertFalse((self.base/'.tubepocket').exists())
        (self.root/update.SCRIPT).write_text('wrong key')
        with self.assertRaisesRegex(update.UpdateError, 'pairing key'):
            update.deploy(self.root, self.kit, self.digest)
        (self.root/'engine.py').write_text('local file')
        with self.assertRaisesRegex(update.UpdateError, 'Incomplete updater'):
            update.deploy(self.root, self.kit, self.digest)
        self.assertEqual((self.root/'engine.py').read_text(), 'local file')
        self.assertFalse((self.root/'.tubepocket').exists())

    def test_interrupt_before_tools_written_recovers_using_kit(self):
        original = update.replace_file
        def interrupt(source, target):
            original(source, target)
            if target == self.root/'engine.py':
                raise KeyboardInterrupt
        with patch.object(update, 'replace_file', interrupt), self.assertRaises(KeyboardInterrupt):
            self.run_kit()
        self.assertFalse((self.root/'update.py').exists())
        self.assertTrue((self.root/'engine.py').exists())
        self.run_kit('--recover')
        self.output.assert_any_call(str(self.root/update.SCRIPT))
        self.assertEqual(update.inventory(self.root), self.before)
        self.assertFalse((self.root/'.tubepocket'/'transaction.json').exists())

    def test_checksum_before_tool_import_and_archive_recheck(self):
        kit = self.base/'corrupt'
        shutil.copytree(self.kit, kit)
        (kit/'engine.py').write_text('raise AssertionError("unexpected import")')
        result = subprocess.run(['/usr/bin/python3', '-I', kit/'deploy.py'], cwd=self.root,
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('checksum mismatch', result.stderr)
        with self.assertRaisesRegex(update.UpdateError, 'archive checksum'):
            update.deploy(self.root, self.kit, '0'*64)
        self.assertFalse((self.root/'.tubepocket').exists())
        self.channel.assert_not_called()

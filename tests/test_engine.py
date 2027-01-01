import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

import engine
import pocket


class EngineChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.umask, os.umask(0o077))
        self.root = Path(temp.name)
        self.private = self.root/'private'
        self.private.mkdir()
        self.patch(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root)))
        self.patch(patch.object(pocket, 'ROOT', self.root))
        self.patch(patch.object(pocket, 'PRIVATE', self.private))
        self.controller = engine.Engine(self.root, engine.ADDRESS)
        self.service, self.listener = self.controller.files
        self.service.parent.mkdir(parents=True)
        for path, content in self.controller.files.items():
            path.write_text(content)
        self.active = self.enabled = self.listening = True
        self.changes = []
        self.refuse = False
        self.patch(patch.object(engine, 'systemctl', side_effect=self.manager))
        self.control = self.patch(patch.object(engine, 'request', side_effect=self.request))
        self.port = self.patch(patch.object(engine, 'port_free'))
        self.client = self.patch(patch.object(pocket, 'client', side_effect=AssertionError('HTTP wakeup')))
        self.prepare = self.patch(patch.object(pocket, 'prepare'))
        self.printed = self.patch(patch('builtins.print'))
        self.patch(patch.object(engine.time, 'sleep'))

    def patch(self, target):
        self.addCleanup(target.stop)
        return target.start()

    def manager(self, command, *args):
        if command == 'show':
            service = args[0] == self.service.name
            path = self.service if service else self.listener
            active = self.active if service else self.listening
            return (f'FragmentPath={path}\nDropInPaths=\nLoadState=loaded\nNeedDaemonReload=no\n'
                    f'ActiveState={"active" if active else "inactive"}\n'
                    f'UnitFileState={"enabled" if self.enabled else "disabled"}\n')
        self.changes.append((command, *args))
        if command == 'start' and args == (self.service.name,):
            self.assertTrue(self.listening)
            self.active = True
        elif command == 'start' and args == (self.listener.name,):
            self.listening = True
        elif command == 'enable':
            self.enabled = True
        elif command == 'disable' and args == ('--now', self.listener.name):
            self.assertFalse(self.active)
            self.enabled = self.listening = False
        else:
            self.fail(f'Unexpected manager change {command} {args}')

    def request(self, root, command='status'):
        self.assertEqual(root, self.root)
        if not self.active:
            return None
        if command in ('stop','update'):
            if self.refuse:
                raise engine.ControlError('Busy')
            self.active = False
            return dict(note='Stopping')
        return dict(version='1.6.0 · Dev abcdef01', onDemand=True, paused=False, active=0,
                    waiting=0, completed=0, pending=0, sessionError=False, policy='keep')

    def test_idle_status_never_connects_or_prepares(self):
        self.active = False
        pocket.main('status')
        self.assertIn('Idle', str(self.printed.call_args_list))
        self.assertIn(str(self.private/'TubePocket.user.js'), str(self.printed.call_args_list))
        self.assertIn('On demand', str(self.printed.call_args_list))
        self.assertFalse(self.changes)
        self.port.assert_not_called()
        self.prepare.assert_not_called()
        self.client.assert_not_called()

    def test_persistent_stop_start_and_restart(self):
        pocket.main('stop')
        self.assertEqual(self.changes, [('disable', '--now', self.listener.name)])
        self.assertFalse(self.enabled or self.listening or self.active)
        self.port.assert_called_with(engine.ADDRESS)
        # Simulate a new login and an independent command process.
        self.listening = self.enabled
        pocket.main('status')
        self.assertIn('Suspended', str(self.printed.call_args_list))
        pocket.main('stop')
        self.assertEqual(len(self.changes), 1)
        pocket.main('start')
        self.assertTrue(self.enabled and self.active and self.listening)
        self.assertIn('Dev abcdef01', str(self.printed.call_args_list))
        expected = [('disable', '--now', self.listener.name), ('enable', self.listener.name),
                    ('start', self.listener.name), ('start', self.service.name)]
        self.assertEqual(self.changes, expected)
        pocket.main('restart')
        self.assertEqual(self.changes, expected * 2)

    def test_refusal_or_unverified_release_prevents_restart(self):
        self.refuse = True
        for command in ('stop', 'restart'):
            with self.assertRaisesRegex(engine.ControlError, 'Busy'):
                pocket.main(command)
        self.assertFalse(self.changes)
        self.refuse = False
        self.port.side_effect = engine.ControlError('port in use')
        with self.assertRaisesRegex(engine.ControlError, 'port in use'):
            pocket.main('restart')
        self.assertEqual(self.changes, [('disable','--now',self.listener.name)])
        self.prepare.assert_not_called()
        self.printed.assert_not_called()

    def test_conflicting_unit_manual_process_and_override(self):
        self.service.write_text(self.service.read_text().replace(str(self.root), '/other'))
        for command in ('start','stop','restart','status','enable'):
            with self.assertRaisesRegex((engine.ControlError, pocket.Problem), 'Conflicting unit'):
                pocket.main(command)
        self.service.write_text(self.controller.files[self.service])
        with patch.object(engine, 'systemctl', return_value='FragmentPath=/other\n'):
            with self.assertRaisesRegex(engine.ControlError, 'Cannot verify'):
                pocket.main('stop')
        self.service.unlink()
        self.listener.unlink()
        self.active = False
        self.port.side_effect = engine.ControlError('unknown listener')
        with self.assertRaisesRegex(engine.ControlError, 'unknown listener'):
            pocket.main('stop')
        self.assertEqual(self.changes, [])
        self.prepare.assert_not_called()
        self.client.assert_not_called()

    def test_fedora_shutdown_policy_never_authorizes_a_service_override(self):
        vendor = '/usr/lib/systemd/user/service.d/10-timeout-abort.conf'
        policy = '# systemd policy\n[Service]\nTimeoutStopFailureMode=abort\n'
        info = Mock(st_mode=0o100644, st_uid=0)
        with patch.object(Path, 'lstat', return_value=info), patch.object(Path, 'read_text', return_value=policy) as read:
            self.assertTrue(engine.supported_overrides(self.service, vendor))
            self.assertFalse(engine.supported_overrides(self.listener, vendor))
            self.assertFalse(engine.supported_overrides(self.service, vendor+' /another.conf'))
            self.assertFalse(engine.supported_overrides(self.service, None))
            read.return_value += 'ExecStart=/another\n'
            self.assertFalse(engine.supported_overrides(self.service, vendor))
            read.return_value = policy
            info.st_uid = 1000
            self.assertFalse(engine.supported_overrides(self.service, vendor))
            info.st_uid, info.st_mode = 0, 0o100666
            self.assertFalse(engine.supported_overrides(self.service, vendor))

    def test_real_controller_preserves_idle_and_suspended_mode(self):
        self.active = False
        for enabled in (True, False):
            self.enabled = self.listening = enabled
            before, _ = self.controller.inspect()
            with self.controller.stopped(before, updating=True):
                self.assertFalse(self.listening or self.active or self.enabled)
            self.controller.restore(before)
            self.assertEqual(self.controller.inspect()[0], before)
        self.assertNotIn(('start', self.service.name), self.changes)

    def test_manual_engine_does_not_register_units(self):
        self.service.unlink()
        self.listener.unlink()
        self.active = False
        def launch(*args, **kwargs):
            self.control.side_effect = None
            self.control.return_value = dict(self.request_after_launch, onDemand=False)
        self.active = True
        self.request_after_launch = self.request(self.root)
        self.active = False
        with patch.object(engine.subprocess, 'Popen', side_effect=launch) as start:
            pocket.main('start')
            start.assert_called_once()
            self.assertIn('serve', start.call_args.args[0])
        self.assertFalse(self.changes)

    def test_uncommitted_activation_does_not_accept_browser_work(self):
        state = engine.state_directory(self.root)
        (state/'resume.json').write_text(json.dumps(dict(phase='applied',privateUndo=True)))
        server = Mock()
        server.queue = pocket.Queue(self.root/'library', prefs=self.private/'limits.json')
        server.queue.draft_error = True
        self.assertTrue(server.queue.control(b'status')['sessionError'])
        self.assertIn('error',server.queue.control(b'update'))
        with patch.object(engine.socket, 'socket') as socket_factory, patch.object(engine, 'peer'):
            listener = socket_factory.return_value.__enter__.return_value
            channel = listener.accept.return_value = (Mock(), None)
            channel[0].__enter__ = Mock(return_value=channel[0])
            channel[0].__exit__ = Mock(return_value=False)
            channel[0].recv.return_value = b'update'
            def select(readers, *args):
                self.assertEqual(readers,[listener])
                self.assertFalse((state/'transaction.json').exists())
                (state/'transaction.json').write_text('{}')
                return [listener], [], []
            with patch.object(engine.select,'select',side_effect=select):
                engine.serve(server,self.root)
        server.handle_request.assert_not_called()
        self.assertTrue(server.queue.stopping)

    def test_shutdown_guard_and_late_submission(self):
        queue = pocket.Queue(self.root/'library', prefs=self.private/'limits.json')
        for field, value in [('active', {'a':{}}), ('waiting', [{}]), ('reviewing', 1),
                             ('pending_error', True), ('failed', {'retry':{}})]:
            with patch.object(queue, field, value):
                self.assertIn('error', queue.control(b'update'))
                if field != 'failed':
                    self.assertIn('error', queue.control(b'stop'))
                self.assertFalse(queue.stopping)
        queue.history_error = True
        with patch.object(pocket, 'save_history', side_effect=OSError('full')):
            self.assertIn('not saved', queue.control(b'stop')['error'])
            self.assertFalse(queue.stopping)
        queue.session_error = True
        with patch.object(pocket, 'save_json', side_effect=OSError('full')):
            self.assertIn('not saved', queue.control(b'stop')['error'])
        with patch.object(queue, 'session_path', None):
            self.assertIn('not saved', queue.control(b'update')['error'])
        self.assertFalse(queue.stopping)
        self.assertEqual(queue.control(b'update'), {'note':'Stopping'})
        self.assertTrue(queue.stopping)
        self.assertTrue(queue.scan_revoked.is_set())
        with self.assertRaisesRegex(pocket.Problem, 'stopping'):
            queue.action(dict(op='pause', paused=True))

    def test_exclusive_operation_and_activation_gate(self):
        with engine.lock(self.root), self.assertRaises(engine.ControlError):
            pocket.main('restart')
        self.active = False
        with self.controller.stopped(engine.Startup(True,True,True)):
            with self.assertRaises(engine.ControlError), engine.lifetime(self.root):
                self.fail('activation during maintenance')
        with engine.lifetime(self.root):
            pass

    def test_status_channel_never_uses_browser_address(self):
        with patch.object(socket, 'socket') as transport:
            channel = transport.return_value.__enter__.return_value
            channel.connect.side_effect = ConnectionRefusedError
            self.control.side_effect = self.real_request
            self.active = False
            pocket.main('status')
            transport.assert_called_once_with(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            channel.connect.assert_called_once_with(engine.control_address(self.root))
            channel.sendall.assert_not_called()

    def test_same_owner_control_drains_before_http(self):
        server = Mock()
        server.queue = pocket.Queue(self.root/'library', prefs=self.private/'limits.json')
        with patch.object(engine.socket, 'socket') as transport, patch.object(engine, 'peer'), \
                patch.object(engine.select, 'select') as ready:
            listener = transport.return_value.__enter__.return_value
            channel = Mock()
            channel.__enter__ = Mock(return_value=channel)
            channel.__exit__ = Mock(return_value=False)
            listener.accept.return_value = (channel, None)
            channel.recv.side_effect = [b'status', b'update']
            ready.side_effect = [([listener], [], []), ([listener, server], [], [])]
            engine.serve(server, self.root)
        status, stop = [json.loads(call.args[0]) for call in channel.sendall.call_args_list]
        self.assertEqual(status['version'], pocket.DISPLAY_VERSION)
        self.assertEqual(stop, {'note':'Stopping'})
        server.handle_request.assert_not_called()
        self.assertFalse(server.daemon_threads)

    def test_legacy_restoration_uses_registered_service(self):
        self.active = self.enabled = self.listening = False
        self.controller.restore(engine.Startup(True,True,True,True), legacy=True)
        self.assertTrue(self.active and self.enabled and self.listening)
        self.control.assert_not_called()
        self.client.assert_not_called()

    def test_enable_does_not_strand_manual_helper(self):
        self.service.unlink()
        self.listener.unlink()
        self.port.side_effect = engine.ControlError('occupied')
        with self.assertRaisesRegex(engine.ControlError, 'occupied'):
            pocket.main('enable')
        self.assertFalse(self.service.exists() or self.listener.exists())
        self.prepare.assert_not_called()

    real_request = staticmethod(engine.request)

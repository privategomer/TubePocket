from contextlib import contextmanager, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE/'packaging'))
import build as native_build
import launcher


class NativeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.scratch = Path(directory.name)
        environment = patch.dict(os.environ, dict(
            XDG_STATE_HOME=str(self.scratch/'state'),
            XDG_DATA_HOME=str(self.scratch/'data'),
            XDG_CONFIG_HOME=str(self.scratch/'config'),
        ))
        environment.start()
        self.addCleanup(environment.stop)
        mode = os.umask(0o077)
        self.addCleanup(os.umask, mode)
        self.bundle = self.scratch/'package'
        self.bundle.mkdir()
        self.app = launcher.Installation(self.bundle)

    def bundle_runtime(self):
        archive = self.bundle/launcher.ARCHIVE
        with redirect_stdout(StringIO()):
            launcher.update.package(SOURCE, archive)
        (self.bundle/'TubePocket-runtime.sha256').write_text(launcher.update.checksum(archive) + '\n')
        shutil.copyfile(SOURCE/'VERSION', self.bundle/'VERSION')

    def paired(self, root, version='1.9.0'):
        root.mkdir(parents=True, mode=0o700)
        (root/'VERSION').write_text(version + '\n')
        (root/'pocket.py').write_text('# Synthetic TubePocket helper\n')
        (root/'private').mkdir(mode=0o700)
        (root/'private/key').write_text('0' * 64)
        (root/launcher.PAIRING_SCRIPT).write_text('// Paired script fixture\n')
        (root/'private/history.json').write_text('{"saved": ["Live at Pompeii"]}\n')
        return root

    def test_fresh_setup_generates_private_pairing_and_repeats_without_reset(self):
        self.bundle_runtime()
        real_run = self.app.run_runtime

        def runtime(root, action, **kwargs):
            if action == 'prepare':
                return real_run(root, action, **kwargs)
            self.assertEqual(action, 'enable')
            self.assertEqual(root, self.app.default)
            self.assertTrue((root/launcher.PAIRING_SCRIPT).is_file())

        with patch.object(launcher, 'media_support', return_value=['HEVC']), \
                patch.object(launcher.engine, 'port_free') as port, \
                patch.object(launcher.engine, 'systemctl') as manager, \
                patch.object(self.app, 'run_runtime', side_effect=runtime) as runner:
            root, missing_codecs, warning = self.app.setup()
            self.assertEqual((root, missing_codecs, warning), (self.app.default, ['HEVC'], ''))
            before = (root/'private/key').read_text()
            self.assertIn(before, (root/launcher.PAIRING_SCRIPT).read_text())
            (root/'private/history.json').write_text('{"saved": ["Pulse"]}')
            self.assertEqual(self.app.setup()[0], root)
        self.assertEqual((root/'private/key').read_text(), before)
        self.assertEqual((root/'private/history.json').read_text(), '{"saved": ["Pulse"]}')
        self.assertFalse((root/launcher.update.MANIFEST).exists())
        self.assertFalse((root/'DEV_BUILD').exists())
        self.assertEqual(self.app.selection(), launcher.Selection(root, 'active'))
        self.assertEqual(self.app.registration.stat().st_mode & 0o077, 0)
        self.assertEqual(runner.call_count, 2)
        port.assert_called_once_with(launcher.engine.ADDRESS)
        manager.assert_any_call('enable', '--now', launcher.TIMER)

    def test_failed_enable_retries_with_the_same_key(self):
        self.bundle_runtime()
        real_run = self.app.run_runtime

        def runtime(root, action, **kwargs):
            if action == 'enable':
                raise launcher.SetupError('Synthetic user service failure')
            return real_run(root, action, **kwargs)

        with patch.object(launcher, 'media_support', return_value=[]), \
                patch.object(launcher.engine, 'port_free'), \
                patch.object(launcher.engine, 'systemctl', side_effect=launcher.engine.ControlError('offline')):
            with patch.object(self.app, 'run_runtime', side_effect=runtime):
                with self.assertRaisesRegex(launcher.SetupError, 'Synthetic user service failure'):
                    self.app.setup()
            root = self.app.default
            before = (root/'private/key').read_bytes()
            self.assertEqual(self.app.selection(), launcher.Selection(root, 'setup'))
            with patch.object(self.app, 'run_runtime') as runner:
                self.assertIn('when opened', self.app.setup()[2])
                runner.assert_called_once_with(root, 'enable')
            self.assertEqual((root/'private/key').read_bytes(), before)

    def test_unrelated_listener_blocks_fresh_setup_before_writes(self):
        with patch.object(launcher, 'media_support', return_value=[]), \
                patch.object(self.app, 'populate_runtime') as populate, \
                patch.object(self.app, 'run_runtime'), \
                patch.object(launcher.engine, 'port_free', side_effect=launcher.engine.ControlError('Port already in use')):
            with self.assertRaisesRegex(launcher.engine.ControlError, 'Port already in use'):
                self.app.setup()
            populate.assert_not_called()
        self.assertFalse(self.app.default.exists())
        self.assertIsNone(self.app.selection())

    def test_adoption_uses_registered_path_without_switching_startup_mode(self):
        self.bundle_runtime()
        root = self.paired(self.scratch/'Existing "TubePocket" 20%')
        controller = launcher.engine.Engine(root, launcher.engine.ADDRESS)
        for path, content in controller.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        before = (root/'private/history.json').read_bytes()
        self.assertEqual(self.app.candidates(), (None, root))
        with patch.object(launcher, 'media_support', return_value=[]), \
                patch.object(launcher.engine, 'systemctl'), \
                patch.object(launcher.update, 'apply_stable') as apply, \
                patch.object(self.app, 'run_runtime') as runner:
            with self.assertRaisesRegex(launcher.SetupError, 'Use your existing installation'):
                self.app.setup()
            self.assertEqual(self.app.setup(root)[0], root)
            apply.assert_called_once_with(root, *self.app.packaged_runtime())
            runner.assert_not_called()
        self.assertEqual((root/'private/history.json').read_bytes(), before)
        self.assertFalse(self.app.default.exists())

    def test_repair_of_newer_runtime_or_dev_regenerates_without_replacement(self):
        self.bundle_runtime()
        root = self.paired(self.scratch/'existing', '99.0.0')
        launcher.ensure_private_directory(self.app.state)
        self.app.remember(root, 'active')
        with patch.object(launcher, 'media_support', return_value=[]), \
                patch.object(launcher.engine, 'systemctl'), \
                patch.object(launcher.engine.Engine, 'inspect'), \
                patch.object(launcher.update, 'apply_stable') as apply, \
                patch.object(self.app, 'run_runtime') as runner:
            self.app.repair()
            (root/'VERSION').write_bytes((SOURCE/'VERSION').read_bytes())
            (root/'DEV_BUILD').write_text('abc12345\n')
            self.app.repair()
            apply.assert_not_called()
            self.assertEqual(runner.call_count, 2)
            runner.assert_called_with(root, 'prepare')

    def test_matching_package_repairs_code_and_preserves_pairing_and_history(self):
        self.bundle_runtime()
        root = self.app.default
        self.app.populate_runtime(root)
        launcher.ensure_private_directory(self.app.state)
        self.app.remember(root, 'active')
        script = root/'pocket.py'
        expected = script.read_bytes()
        script.write_bytes(expected + b'\nsynthetic broken code!\n')
        (root/'hls.py').unlink()
        (root/launcher.PAIRING_SCRIPT).unlink()
        before = (root/'private/key').read_bytes()
        history = root/'private/history.json'
        history.write_text('{"saved": {"saved": [100]}}\n')
        with patch.object(launcher, 'media_support', return_value=[]), \
                patch.object(launcher.engine, 'systemctl'), \
                patch.object(launcher.engine, 'port_free'), redirect_stdout(StringIO()):
            self.assertEqual(self.app.repair()[0], root)
        self.assertEqual(script.read_bytes(), expected)
        self.assertEqual((root/'hls.py').read_bytes(), (SOURCE/'hls.py').read_bytes())
        self.assertIn(before, (root/launcher.PAIRING_SCRIPT).read_bytes())
        self.assertEqual((root/'private/key').read_bytes(), before)
        self.assertEqual(history.read_text(), '{"saved": {"saved": [100]}}\n')
        self.assertFalse((root/'DEV_BUILD').exists())

    def test_safe_removal_preserves_private_data_and_can_be_repeated(self):
        root = self.paired(self.scratch/'existing')
        launcher.ensure_private_directory(self.app.state)
        self.app.remember(root, 'active')
        controller = launcher.engine.Engine(root, launcher.engine.ADDRESS)
        for path, content in controller.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

        with patch.object(launcher.engine.Engine, 'inspect', return_value=(object(), None)), \
                patch.object(launcher.engine.Engine, 'stopped', side_effect=launcher.engine.ControlError('Partial transfer')):
            with self.assertRaisesRegex(launcher.engine.ControlError, 'Partial transfer'):
                self.app.remove()
        self.assertEqual(self.app.selection(), launcher.Selection(root, 'active'))
        self.assertTrue(all(path.exists() for path in controller.files))

        @contextmanager
        def safe_stop(previous, *, updating):
            self.assertTrue(updating)
            yield

        before = {path.name: path.read_bytes() for path in (root/'private').iterdir()}
        with patch.object(launcher.engine.Engine, 'inspect', return_value=(object(), None)), \
                patch.object(launcher.engine.Engine, 'stopped', side_effect=safe_stop) as stop, \
                patch.object(launcher.engine, 'port_free'), \
                patch.object(launcher.engine, 'systemctl') as manager:
            self.assertEqual(self.app.remove(), root)
            self.assertEqual(self.app.remove(), root)
            stop.assert_called_once()
            manager.assert_any_call('disable', '--now', launcher.TIMER)
        self.assertFalse(any(path.exists() for path in controller.files))
        self.assertEqual(self.app.selection(), launcher.Selection(root, 'removed'))
        self.assertEqual({path.name: path.read_bytes() for path in (root/'private').iterdir()}, before)

    @unittest.skipUnless(shutil.which('gpg') and shutil.which('gpgconf'), 'GnuPG needed for disposable signatures')
    def test_signed_upgrade_failed_startup_and_dev_return_with_real_helper(self):
        self.bundle_runtime()
        root = self.app.default
        self.app.populate_runtime(root)
        private = root/'private'
        (private/'history.json').write_text('{"film":{"saved":[100]}}')
        (private/'session.json').write_text('{"version":1,"paused":true,"choices":[],"completed":[]}')
        saved = {name:(private/name).read_bytes() for name in ('key','history.json','session.json')}
        stable, update = native_build.stable, launcher.update
        key_home = self.scratch/'gnupg'
        key_home.mkdir(mode=0o700)

        def gpg(*args):
            return subprocess.run(['gpg','--no-options','--homedir',str(key_home),'--batch',
                                   '--pinentry-mode','loopback','--passphrase','',*args],
                                  check=True, capture_output=True, timeout=30).stdout

        self.addCleanup(subprocess.run, ['gpgconf','--homedir',str(key_home),'--kill','gpg-agent'],
                        capture_output=True, timeout=10)
        gpg('--quick-generate-key','Offline fixture <fixture@example.invalid>','ed25519','sign','0')
        (self.bundle/'release-key.gpg').write_bytes(gpg('--export'))
        release = self.scratch/'release'
        release.mkdir()
        major, minor, patch_number = stable.version_key((root/'VERSION').read_text().strip())
        offered = f'{major}.{minor}.{patch_number+1}'
        assets = [stable.MANIFEST,stable.SIGNATURE,stable.ARCHIVE]

        def fetch(url, hosts, output, limit, **kwargs):
            stable.allowed_url(url, hosts)
            if url == stable.LATEST:
                output.write(json.dumps(dict(tag_name=offered, prerelease=False, draft=False,
                                             assets=[dict(name=x) for x in assets])).encode())
            else:
                output.write((release/url.rsplit('/',1)[-1]).read_bytes())
            return True

        channel = stable.StableUpdates(root, package=self.bundle, clock=lambda:100, fetcher=fetch)
        before = update.inventory(root)
        for broken in (True, False):
            source = self.scratch/('broken' if broken else 'fixed')
            shutil.copytree(root, source, ignore=shutil.ignore_patterns('private','.tubepocket'))
            (source/'VERSION').write_text(offered+'\n')
            if broken:
                helper = source/'pocket.py'
                helper.write_text(helper.read_text().replace('server.key = pairing_key()', 'raise SystemExit(7)'))
            archive = release/stable.ARCHIVE
            archive.unlink(missing_ok=True)
            with redirect_stdout(StringIO()):
                update.package(source, archive)
            manifest = release/stable.MANIFEST
            manifest.write_bytes(stable.encode_manifest(stable.create_manifest(archive,'b'*40)))
            gpg('--yes','--output',str(release/stable.SIGNATURE),'--detach-sign',str(manifest))
            with patch.object(update.engine.Engine, 'stopped',
                              side_effect=update.engine.UpdateDeferred('Review just started')):
                channel.run('apply')
            self.assertEqual(channel.status()['state'],'ready-when-idle')
            self.assertEqual((channel.stage/stable.ARCHIVE).read_bytes(),archive.read_bytes())
            self.assertFalse(channel.recovery_pending())
            self.assertEqual(update.inventory(root),before)
            with patch.object(channel, 'fetch', side_effect=AssertionError('Unexpected download')):
                channel.run('automatic')
            if broken:
                self.assertEqual(channel.status()['state'],'failed')
                self.assertIn('Activation',channel.status()['message'])
                self.assertEqual(update.inventory(root),before)
        self.assertEqual(stable.installed(root),(offered,''))
        self.assertEqual(channel.status()['state'],'browser-update-required')
        kit = self.scratch/'kit'
        with redirect_stdout(StringIO()):
            update.kit(SOURCE, kit)
            update.deploy(root,kit,update.checksum(kit/update.ARCHIVE))
        self.assertTrue(stable.installed(root)[1])
        channel.run('automatic')
        self.assertTrue(stable.installed(root)[1])
        channel.run('return-to-stable')
        self.assertEqual(stable.installed(root),(offered,''))
        self.assertEqual({name:(private/name).read_bytes() for name in saved},saved)
        self.assertFalse(channel.recovery_pending())

    def test_update_timer_targets_only_active_registration(self):
        self.assertIsNone(self.app.automatic())
        self.assertFalse(self.app.state.exists())
        root = self.paired(self.scratch/'existing')
        launcher.ensure_private_directory(self.app.state)
        with patch.object(launcher, 'command', return_value='{"state": "up-to-date"}') as run:
            self.app.remember(root, 'removed')
            self.assertIsNone(self.app.automatic())
            run.assert_not_called()
            self.app.remember(root, 'active')
            self.assertIn('up-to-date', self.app.automatic())
            run.assert_called_once_with('/usr/bin/python3', '-I', '-B', str(self.bundle/'stable.py'),
                                        '--root', str(root), 'automatic', timeout=840)

    def test_codec_checks_report_missing_decoders_and_accept_standard_aliases(self):
        output = ' V....D libopenh264\n V....D libdav1d\n A....D aac\n A....D opus\n'
        with patch.object(launcher, 'command', side_effect=['ffprobe', 'gpgv', output]):
            self.assertEqual(launcher.media_support(), ['HEVC', 'VP9'])
        with patch.object(launcher, 'command', return_value='No usable decoder'):
            with self.assertRaisesRegex(launcher.SetupError, 'reported no decoders'):
                launcher.media_support()

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb is required to inspect the Ubuntu package')
    def test_deb_contains_separate_runtime_and_verifier(self):
        key = self.scratch/'release-key.gpg'
        # The package shape test never signs or verifies with this placeholder.
        key.write_bytes(b'public-key-fixture')
        assets = self.scratch/'assets'
        previous = os.umask(0o022)
        try:
            with patch.object(native_build, 'public_key'), redirect_stdout(StringIO()):
                native_build.build(assets, key, 'A' * 40, 'deb')
        finally:
            os.umask(previous)
        deb = assets/'TubePocket.deb'
        control = subprocess.check_output(['dpkg-deb', '--field', deb], text=True, timeout=20)
        for required in ('Architecture: all', 'python3-gi', 'gir1.2-gtk-3.0', 'ffmpeg', 'gpgv', 'systemd'):
            self.assertIn(required, control)
        extracted = self.scratch/'extracted'
        subprocess.run(['dpkg-deb', '--extract', deb, extracted], check=True, timeout=20)
        bundle = extracted/'usr/lib/tubepocket'
        files = launcher.update.read_package(bundle/launcher.ARCHIVE, expected=(
            bundle/'TubePocket-runtime.sha256').read_text().strip())
        self.assertTrue({'pocket.py', 'update.py', 'VERSION'} <= files.keys())
        self.assertFalse(any(name.startswith('private/') or name == 'DEV_BUILD' for name in files))
        self.assertEqual((bundle/'release-key.gpg').read_bytes(), key.read_bytes())
        self.assertEqual((bundle/'release-key.gpg').stat().st_mode & 0o777, 0o644)
        self.assertTrue((bundle/'stable.py').is_file())
        self.assertEqual((extracted/'usr/bin/tubepocket').stat().st_mode & 0o777, 0o755)
        self.assertTrue((extracted/'usr/share/doc/tubepocket/copyright').is_file())
        self.assertTrue((extracted/'usr/share/doc/tubepocket/NOTICE').is_file())

    @unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb is required to build the release fixture')
    def test_release_uses_the_exported_revision_for_runtime_and_editable_source(self):
        revision = 'a' * 40
        key = self.scratch/'release-key.gpg'
        key.write_bytes(b'public-key-fixture')
        assets = self.scratch/'release'
        version = (SOURCE/'VERSION').read_text().strip()
        expected = (SOURCE/'pocket.py').read_bytes() + b'\n# Synthetic approved source revision\n'
        names = {*launcher.update.runtime(SOURCE), 'stable.py', 'LICENSE', 'NOTICE'}
        names.update(str(path.relative_to(SOURCE)) for path in (SOURCE/'packaging').iterdir() if path.is_file())
        exported = BytesIO()
        with tarfile.open(fileobj=exported, mode='w:') as archive:
            for name in sorted(names):
                data = expected if name == 'pocket.py' else (SOURCE/name).read_bytes()
                info = tarfile.TarInfo(f'TubePocket-{version}/{name}')
                info.size = len(data)
                archive.addfile(info, BytesIO(data))

        real_command = native_build.command

        def command(name, *args, **kwargs):
            if name != 'git':
                return real_command(name, *args, **kwargs)
            return {'rev-parse': revision.encode(), 'status': b'', 'archive': exported.getvalue()}[args[0]]

        previous = os.umask(0o022)
        try:
            with patch.object(native_build, 'public_key'), patch.object(native_build, 'command', side_effect=command), \
                    redirect_stdout(StringIO()):
                native_build.build(assets, key, 'A' * 40, 'deb', revision)
        finally:
            os.umask(previous)
        with tarfile.open(assets/'TubePocket-source.tar.gz') as source:
            self.assertEqual(source.extractfile(f'TubePocket-{version}/pocket.py').read(), expected)
        release = json.loads((assets/native_build.stable.MANIFEST).read_text())
        runtime = assets/launcher.ARCHIVE
        self.assertEqual(release['revision'], revision)
        self.assertEqual(release['runtime']['size'], runtime.stat().st_size)
        files = launcher.update.read_package(runtime, expected=release['runtime']['sha256'])
        self.assertEqual(files['pocket.py'], expected)


if __name__ == '__main__':
    unittest.main()

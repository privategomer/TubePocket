import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import engine
import stable
import update


# Offline release fixture made with a disposable RSA key. Only the synthetic
# archive, exported public key and detached signature are retained.
SIGNED_ARCHIVE = (
    'H4sICJf/N2sC/2ZpeHR1cmUudGFyAO3azY6bMBQFYNbzFEjdI1//wnIWldpFW6mosx0Z23TcZkgEpErevp6OFKXp'
    'qhHORMr5NiAkLgs4vjbw8P5r+/HL5yInlmgp/2yT021ijvZfjhtGvChZcQHbabZjumRxm6giVtFdAbfJx8mtf4Vx'
    'X232b5Z/If/OPzHBBfJ/Ce/Kdj/MT2GOrhy3wxyfQ9nH3bwdAwaFG9DHMfTr3eMUpimuhyyjwP/nnxQn5B/5h9ye'
    'VlPGzn9m/pkhhvk/8g/ZrWI32nH/GAcfdplGgjP6P0mD/CP/kNtm7X6GuZrD82Zl51D9mK4i/8Ig/8g/ZBeG73EI'
    'eZcAZ8z/lcb6H/mHS/X/a8u/Zsg/8g/5H/+Nf5n2X13/Nxr5R/4ht/bDPVe6/fapfbP8k2DiNP9cKuT/Eohqw5Tn'
    'pJi2vqu9cWlHESnddaqRjdGm6dPd6ztpg/Aku67rndBaS0FcluXD6x9kd9LXwRubzkolnJK8qQX3VDfeC+ZZaLwN'
    'tnPWcReEozpdmJgWmmkmaq59WR7/i7JAucPSdoFa/34mX6Do67e3BQqdvsRfoORhXbBcraN3jAsUPUxc0KYAAAAA'
    'AAAAAAAAAAAAAAAAAADg9vwGwOZFwQBQAAA='
)
SIGNED_KEY = (
    'xv8AAAENBF4L4QABCACyEy6UDO85UP613Qxq8qXMotJas8VDV8xj2n4MeI6ycXtzUYfbrMYBHc7zOD+LuZr5mTvq'
    'iXtW22WbwpWRdkXZfaq/0A+MglF/ISzS8aabSzvCLaIzrFkmXFYEYTHlp72Q3kzi83kYYds3uAuS0aKxtQGvdz51'
    'gyai9VECH60HNqIMwPovt6LyhQrRCJeLCojuRKN0Jxb8ukyexLxuAPI268URJ1mzzZgGQ0xTh2PvpehsAw06a0rQ'
    'R7L1CYSEiLxPuRDmsKrTulaiykb8k8VQ2JYXy0AQWiT8g1skACWIMgHdRmt9aRnW4re4s7KdnEbfRAXCJi9XJW2l'
    'L2Wm1lafABEBAAHN/wAAADtUdWJlUG9ja2V0IE9mZmxpbmUgRml4dHVyZSA8c2lnbmVkLWZpeHR1cmVAZXhhbXBs'
    'ZS5pbnZhbGlkPsL/AAABNgQTAQgAIAUCXgvhABYhBLRo5e9YNNW3mM/0VF7L+TmxA3NIAhsDAAoJEF7L+TmxA3NI'
    'btcIAKrLk1T2LRlBy+VLrVMmW4SVk4BqYp3vu6vKy7yMEIRGPfC//24bDuMIVA8god937lAqQTbZevUsYR66KSrQ'
    'NquNgNTkhhXC7boLdzf6LjuxE8z6grCiQsykJOM+8HPNkeXjvsD3OoCnZ0OsFnwODoMFuM2VH0xk55KwqpDbgEpO'
    'qdxlO1cgY+EWkegDhN/O+9/BoVRILQpsUyS7R6f3doswcrjwGFDfzt+/KxrEjKvSW7ukWkCqorUgtFA+lMaDE3dE'
    'jXpn8ZYHKM5dJlGKTQwQsuWM58p6+zzqLIZrJjvMYfgzGlsC5WKtbBBTvpvuBzzsxjKOzQCLfYpQMzBHHYM='
)
SIGNED_SIGNATURE = (
    'wv8AAAEzBAABCAAdBQJeC+EAFiEEtGjl71g01beYz/RUXsv5ObEDc0gACgkQXsv5ObEDc0gpBAf/eBT/2snugnNp'
    'HGlvo4OzDvKlSmgpMdbfHcKvTWrx11tBPf8OzY2Hrxf4LAvNy6ydkahgcIJ6sb5dpT6X6xDn6e2tb9aIEyd9lYau'
    'R6k7egCm2Z6GediQZhbemBTRE0joh6Smzf+KO7bKahbVpDtGwxYR9rYQpjqqnr+Na2YUSuZyxAV3KkmK5pB8+Wub'
    'jncW+PPPJOc4AIMRK5SZY9V6eudFKMUutKlvVSMcmsMpcK37rY9/mLdoML6JzousGpZHsD3A4xJC2u8LDb1CWre/'
    'avstrvnyjWHpQsBpXTL44Tvd1Y1VTD2B3IdEwiio8jS5eRfD6NT0IZyqLUIohKGRJQ=='
)


class StableUpdatesTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='tp-stable-')
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base/'runtime'
        self.root.mkdir()
        (self.root/'VERSION').write_text('1.10.0\n')
        (self.root/'private').mkdir()
        self.history = self.root/'private'/'history.json'
        self.history.write_text('{"example": [7]}')
        self.package = self.base/'package'
        self.package.mkdir()
        (self.package/'VERSION').write_text('1.10.0\n')
        (self.package/'release-key.gpg').write_bytes(base64.b64decode(SIGNED_KEY))
        self.now = 123
        self.calls = []
        self.missing = False
        self.on_asset = lambda _name: None
        self.channel = stable.StableUpdates(self.root, package=self.package, clock=lambda: self.now, fetcher=self.fetch)
        archive = self.base/'signed-runtime.tar.gz'
        archive.write_bytes(base64.b64decode(SIGNED_ARCHIVE))
        self.manifest = stable.create_manifest(archive, 'a'*40)
        self.assets = {stable.MANIFEST: stable.encode_manifest(self.manifest),
                       stable.SIGNATURE: base64.b64decode(SIGNED_SIGNATURE),
                       stable.ARCHIVE: archive.read_bytes()}
        self.release = dict(tag_name='v1.10.1', draft=False, prerelease=False, assets=[
            dict(name=name, browser_download_url='https://untrusted.example/ignore') for name in self.assets])
        mock = patch.object(update, 'apply_stable', side_effect=self.install)
        self.apply = mock.start()
        self.addCleanup(mock.stop)

    def fetch(self, url, hosts, output, limit, *, missing=False):
        self.calls.append(url)
        stable.allowed_url(url, hosts)
        if url == stable.LATEST:
            self.assertTrue(missing)
            if self.missing:
                return False
            output.write(json.dumps(self.release).encode())
        else:
            name = url.rsplit('/', 1)[-1]
            self.on_asset(name)
            output.write(self.assets[name])
        return True

    def install(self, root, archive, digest, *, expected_identity):
        self.assertEqual(stable.installed(root), expected_identity)
        self.assertEqual(root, self.root)
        files = update.read_package(archive, expected=digest)
        self.assertEqual(self.channel.status()['state'], 'updating')
        (root/'VERSION').write_bytes(files['VERSION'])
        (root/update.BUILD).unlink(missing_ok=True)

    def write_manifest(self):
        self.assets[stable.MANIFEST] = stable.encode_manifest(self.manifest)

    def mock_verifier(self):
        return patch.object(stable, 'verified_manifest', side_effect=lambda directory, _key: stable.validate_manifest(
            stable.document((directory/stable.MANIFEST).read_bytes())))

    def assert_status(self, status, *, message=None):
        result = self.channel.status()
        self.assertEqual(result['state'], status, result)
        if message:
            self.assertIn(message, result['message'])
        return result

    def assert_no_archive(self):
        self.assertFalse(any(url.endswith(stable.ARCHIVE) for url in self.calls))
        self.apply.assert_not_called()

    def test_signed_update_applies_once_and_reports_browser_step(self):
        self.channel.run('automatic')
        first = self.assert_status('browser-update-required')
        self.assertEqual(first['installedVersion'], '1.10.1')
        self.assertEqual(first['availableVersion'], '1.10.1')
        self.assertEqual(first['lastCheck'], 123)
        self.assertEqual(first['history'][0]['version'], '1.10.1')
        self.assertEqual(self.channel.status('1.10.1')['state'], 'up-to-date')
        self.assertEqual(self.history.read_text(), '{"example": [7]}')
        self.assertFalse(self.channel.stage.exists())
        self.channel.run('automatic')
        self.assertEqual(len(self.calls), 4)
        self.apply.assert_called_once()
        self.now += stable.DAY_SECONDS
        self.channel.run('automatic')
        self.assert_status('browser-update-required')
        self.assertEqual(len(self.calls), 7)
        self.apply.assert_called_once()

    def test_tampered_manifest_fails_before_archive_request(self):
        self.manifest['revision'] = 'b'*40
        self.write_manifest()
        self.channel.run('check')
        self.assert_status('failed', message='signature is invalid')
        self.assert_no_archive()
        self.assertFalse(self.channel.incoming.exists())

    def test_tampered_archive_fails_before_activation(self):
        archive = self.assets[stable.ARCHIVE]
        self.assets[stable.ARCHIVE] = archive[:-1] + bytes([archive[-1] ^ 1])
        self.channel.run('check')
        self.assert_status('failed', message='archive failed integrity checks')
        self.apply.assert_not_called()
        self.assertFalse(self.channel.stage.exists())

    def test_signed_manifest_cannot_install_wrong_archive_version(self):
        self.release['tag_name'] = 'v1.10.2'
        self.manifest['version'] = '1.10.2'
        self.write_manifest()
        with self.mock_verifier():
            self.channel.run('check')
        self.assert_status('failed', message='runtime version differs')
        self.apply.assert_not_called()

    def test_signed_archive_rejects_unexpected_member(self):
        archive = self.base/'unexpected.tar.gz'
        with tarfile.open(archive, 'w:gz') as output:
            member = tarfile.TarInfo('../outside')
            member.size = 3
            output.addfile(member, BytesIO(b'bad'))
        payload = archive.read_bytes()
        self.assets[stable.ARCHIVE] = payload
        self.manifest['runtime'].update(size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        self.write_manifest()
        with self.mock_verifier():
            self.channel.run('apply')
        self.assert_status('failed', message='archive failed integrity checks')
        self.apply.assert_not_called()
        self.assertFalse((self.base/'outside').exists())

    def test_busy_engine_defers_and_retries_same_signed_archive(self):
        self.apply.side_effect = [update.BusyError('A review is open.'), update.BusyError('A review is open.')]
        self.channel.run('automatic')
        result = self.assert_status('ready-when-idle', message='A review is open')
        self.assertEqual(result['history'], [])
        self.assertEqual(stable.installed(self.root), ('1.10.0', ''))
        self.channel.run('automatic')
        self.assert_status('ready-when-idle')
        self.assertEqual(len(self.calls), 4)
        self.apply.side_effect = self.install
        self.channel.run('automatic')
        self.assert_status('browser-update-required')
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.apply.call_count, 3)

    def test_busy_release_is_reverified_before_retry(self):
        self.apply.side_effect = update.BusyError('A transfer is active.')
        self.channel.run('automatic')
        (self.channel.stage/stable.SIGNATURE).write_bytes(b'corrupt after staging')
        self.channel.run('automatic')
        self.assert_status('failed', message='signature is invalid')
        self.apply.assert_called_once()

    def test_interrupted_download_leaves_no_stage_and_manual_retry_works(self):
        def interruption(name):
            if name == stable.ARCHIVE:
                self.assert_status('downloading')
                raise stable.StableError('Connection interrupted.')

        self.on_asset = interruption
        self.channel.run('automatic')
        self.assert_status('failed', message='Connection interrupted')
        self.assertFalse(self.channel.incoming.exists())
        self.assertFalse(self.channel.stage.exists())
        self.apply.assert_not_called()
        self.on_asset = lambda _name: None
        self.channel.run('check')
        self.assert_status('browser-update-required')
        self.apply.assert_called_once()

    def test_opt_out_blocks_automatic_check_but_allows_manual_install(self):
        self.channel.set_automatic(False)
        self.channel.run('automatic')
        self.assertEqual(self.calls, [])
        self.channel.run('check')
        result = self.assert_status('update-available')
        self.assertFalse(result['automatic'])
        self.assert_no_archive()
        self.channel.run('apply')
        self.assert_status('browser-update-required')
        self.apply.assert_called_once()

    def test_opt_out_clears_authorization_for_pending_automatic_release(self):
        self.apply.side_effect = update.BusyError('A transfer is active.')
        self.channel.run('automatic')
        self.channel.set_automatic(False)
        self.assert_status('update-available')
        self.assertFalse(self.channel.stage.exists())
        self.channel.run('automatic')
        self.apply.assert_called_once()

    def test_explicit_install_retries_when_automatic_updating_is_disabled(self):
        self.channel.set_automatic(False)
        self.apply.side_effect = update.BusyError('A transfer is active.')
        self.channel.run('apply')
        self.assert_status('ready-when-idle')
        self.apply.side_effect = self.install
        self.channel.run('automatic')
        self.assert_status('browser-update-required')
        self.assertEqual(len(self.calls), 4)

    def test_dev_build_stays_pinned_until_explicit_signed_return(self):
        (self.root/'VERSION').write_text('1.12.0\n')
        (self.root/update.BUILD).write_text('feca9876\n')
        self.channel.run('automatic')
        self.assertEqual(self.calls, [])
        self.assert_status('development')
        self.channel.run('check')
        self.assertEqual(self.assert_status('development')['availableVersion'], '1.10.1')
        self.assert_no_archive()
        self.channel.run('return-to-stable')
        self.assertIsNone(self.assert_status('browser-update-required')['devId'])
        self.assertEqual(self.history.read_text(), '{"example": [7]}')
        self.apply.assert_called_once()
        self.channel.run('return-to-stable')
        self.assertEqual(self.calls.count(stable.LATEST), 2)

    def test_downgrade_is_refused_for_stable_and_dev_runtime(self):
        (self.root/'VERSION').write_text('1.10.12\n')
        self.channel.run('check')
        self.assert_status('failed', message='downgrade was refused')
        (self.root/update.BUILD).write_text('abc12345\n')
        (self.root/'VERSION').write_text('1.9.0\n')
        (self.channel.directory.parent/'stable-floor').write_text('1.10.12\n')
        self.channel.run('return-to-stable')
        self.assert_status('failed', message='downgrade was refused')
        self.assertEqual(self.calls, [stable.LATEST]*2)
        self.apply.assert_not_called()

    def test_incompatible_launcher_does_not_download_runtime(self):
        self.manifest['minimumLauncher'] += 1
        self.write_manifest()
        with self.mock_verifier():
            self.channel.run('check')
        self.assert_status('launcher-update-required')
        self.assert_no_archive()

    def test_release_tag_must_match_signed_version(self):
        self.release['tag_name'] = 'v1.10.2'
        self.channel.run('check')
        self.assert_status('failed', message='differs from the signed manifest')
        self.assert_no_archive()

    def test_only_published_stable_releases_are_processed(self):
        for field in ('draft', 'prerelease'):
            with self.subTest(field=field):
                self.release[field] = True
                self.channel.run('check')
                self.assert_status('up-to-date', message='No published stable release')
                self.release[field] = False
        self.missing = True
        self.channel.run('check')
        self.assert_status('up-to-date', message='No published stable release')
        self.assertEqual(self.calls, [stable.LATEST]*3)
        self.apply.assert_not_called()

    def test_failed_activation_preserves_status_history_and_retry_requires_new_check(self):
        self.apply.side_effect = update.UpdateError('Activation failed. Restored the previous runtime.')
        self.channel.run('check')
        result = self.assert_status('failed', message='Restored the previous runtime')
        self.assertEqual(result['installedVersion'], '1.10.0')
        self.assertEqual(result['history'][0]['version'], '1.10.1')
        self.assertFalse(self.channel.stage.exists())
        self.channel.run('automatic')
        self.apply.assert_called_once()

    def test_lock_protects_operations_and_interruption_is_visible(self):
        self.channel.open_directory()
        with engine.lock(self.channel.directory):
            self.channel.save(self.channel.state(), 'checking', 'Checking for updates.')
            self.assert_status('checking')
            with self.assertRaises(engine.ControlError):
                self.channel.set_automatic(False)
        self.assert_status('failed', message='interrupted')

    def test_interrupted_activation_requires_recovery_even_after_version_switched(self):
        self.apply.side_effect = update.BusyError('A transfer is active.')
        self.channel.run('automatic')
        self.channel.save(self.channel.state(), 'updating', 'Activating the verified release.')
        (self.root/'VERSION').write_text('1.10.1\n')
        journal = self.channel.directory.parent/'resume.json'
        journal.write_text('{}')
        self.assert_status('failed', message='Activation was interrupted')
        self.channel.run('automatic')
        self.assert_status('failed', message='update.py recover')
        self.assertTrue(journal.exists())
        self.apply.assert_called_once()

    def test_status_command_runs_isolated_and_persists_policy(self):
        args = ['/usr/bin/python3', '-I', '-B', str(stable.PACKAGE/'stable.py'), '--root', str(self.root)]
        isolated = subprocess.run([*args, 'status'], check=True, capture_output=True, timeout=10)
        self.assertTrue(json.loads(isolated.stdout)['automatic'])
        self.assertEqual(json.loads(isolated.stdout)['state'], 'unchecked')
        self.assertFalse(self.channel.directory.exists())
        subprocess.run([*args, 'set-automatic', 'off'], check=True, capture_output=True, timeout=10)
        repeated = subprocess.run([*args, 'status'], check=True, capture_output=True, timeout=10)
        self.assertFalse(json.loads(repeated.stdout)['automatic'])

    def test_reject_redirect_to_other_hosts_and_credentials(self):
        for url in ('http://github.com/file', 'https://github.com@evil.example/file',
                    'https://secret@github.com/file', 'https://evil.example/file'):
            with self.subTest(url=url), self.assertRaises(stable.StableError):
                stable.allowed_url(url, stable.DOWNLOAD_HOSTS)
        self.assertEqual(stable.allowed_url('https://release-assets.githubusercontent.com/file?token=123',
                                            stable.DOWNLOAD_HOSTS).path, '/file')

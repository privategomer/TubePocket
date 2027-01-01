"""Create signed offline fixtures and verify a disposable native installation."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parents[1]
BUNDLE = Path('/usr/lib/tubepocket')
HISTORY = {'syntheticFilm': {'saved': [100]}}
PAUSED_QUEUE = {'version': 1, 'paused': True, 'choices': [], 'completed': []}
CODECS = (
    ('H.264', 'libx264', 'h264.mp4', False),
    ('HEVC', 'libx265', 'hevc.mp4', False),
    ('AV1', 'libaom-av1', 'av1.mkv', False),
    ('VP9', 'libvpx-vp9', 'vp9.webm', False),
    ('AAC', 'aac', 'aac.m4a', True),
    ('Opus', 'libopus', 'opus.ogg', True),
)
ACTIVATION_WITNESS = 'activated-history-was-changed'


def run(*args, capture=False, cwd=None):
    return subprocess.run(args, check=True, timeout=240, cwd=cwd,
                          stdout=subprocess.PIPE if capture else None).stdout



def encode_media(destination):
    destination.mkdir()
    for _, encoder, name, audio in CODECS:
        source = ('sine=frequency=440:sample_rate=48000' if audio
                  else 'testsrc2=size=64x64:rate=8')
        extra = ['-x265-params', 'pools=none:frame-threads=1:log-level=error'] if encoder == 'libx265' else []
        run('ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
            '-i', source, '-t', '1', '-threads', '1', '-c:a' if audio else '-c:v',
            encoder, *extra, destination/name)
    verify_media(destination, [])


def verify_media(directory, missing):
    for label, _, name, _ in CODECS:
        fixture = directory/name
        assert fixture.is_file() and fixture.stat().st_size, fixture
        decoded = subprocess.run(
            ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', fixture, '-f', 'null', '-'],
            capture_output=True, text=True, timeout=30,
        )
        if label in missing:
            assert decoded.returncode and 'decoder' in decoded.stderr.lower(), decoded.stderr
            print(f'UNAVAILABLE {label} ({name})', flush=True)
        else:
            assert not decoded.returncode and not decoded.stderr, decoded.stderr
            print(f'PASS decoded {label} ({name})', flush=True)


def next_versions(stable, source):
    major, minor, patch = stable.version_key((source/'VERSION').read_text().strip())
    return [f'{major}.{minor}.{patch + offset}' for offset in (1, 2)]


def build_assets(destination, package_format, lifecycle=False):
    sys.path.insert(0, str(SOURCE))
    import stable
    import update

    revision = run('git', '-C', SOURCE, 'rev-parse', 'HEAD', capture=True).decode().strip()
    with tempfile.TemporaryDirectory(prefix='tube-ci-signing-') as directory:
        key_home = Path(directory)
        gpg = ('gpg', '--no-options', '--homedir', key_home, '--batch',
               '--pinentry-mode', 'loopback', '--passphrase', '')
        public = destination/'fixture-public.gpg'

        def sign(file, signature):
            run(*gpg, '--output', signature, '--detach-sign', file)
            run('gpgv', '--homedir', key_home, '--keyring', public, signature, file)

        try:
            run(*gpg, '--quick-generate-key', 'TubePocket CI <fixture@example.invalid>', 'ed25519', 'sign', '0')
            public.write_bytes(run(*gpg, '--export', capture=True))
            records = run(*gpg, '--with-colons', '--list-keys', capture=True).decode().splitlines()
            fingerprint = next(row.split(':')[9] for row in records if row.startswith('fpr:'))
            packages = destination/'packages'
            run(sys.executable, '-I', '-B', SOURCE/'packaging/build.py', '--release-key', public,
                '--fingerprint', fingerprint, '--format', package_format, '--revision', revision,
                '--output', packages)
            sums = packages/'SHA256SUMS'
            if lifecycle and package_format == 'rpm':
                # Fedora verifies an embedded signature on installation. Signing
                # changes the package bytes, so refresh its digest before sealing the list.
                run('sha256sum', '-c', sums.name, cwd=packages)
                (destination/'fixture-public.asc').write_bytes(run(*gpg, '--armor', '--export', capture=True))
                run('env', f'GNUPGHOME={key_home}', 'rpmsign', '--define',
                    f'_openpgp_sign_id {fingerprint}', '--addsign', packages/'TubePocket.rpm')
                digest = run('sha256sum', 'TubePocket.rpm', cwd=packages, capture=True).decode()
                sums.write_text(''.join(digest if line.endswith('  TubePocket.rpm\n') else line
                                        for line in sums.read_text().splitlines(keepends=True)))
            sign(sums, packages/'SHA256SUMS.sig')
            run('sha256sum', '-c', sums.name, cwd=packages)
            sign(packages/stable.MANIFEST, packages/stable.SIGNATURE)
            manifest = stable.verified_manifest(packages, public)
            assert manifest == stable.create_manifest(packages/stable.ARCHIVE, revision)
            if package_format in {'deb', 'both'}:
                run('dpkg-deb', '--info', packages/'TubePocket.deb')
            if package_format in {'rpm', 'both'}:
                run('rpm', '-qp', packages/'TubePocket.rpm')
            if lifecycle:
                update.kit(SOURCE, destination/'dev')
                for version, broken in zip(next_versions(stable, SOURCE), (False, True), strict=True):
                    assets = destination/version
                    assets.mkdir()
                    with tempfile.TemporaryDirectory(prefix='tube-ci-update-') as source_dir:
                        source = Path(source_dir)
                        for name in update.runtime(SOURCE):
                            target = source/name
                            target.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(SOURCE/name, target)
                        (source/'VERSION').write_text(version + '\n')
                        if broken:
                            helper = source/'pocket.py'
                            code = helper.read_text()
                            marker = "        automatic = cmd == 'activated'\n"
                            # Fail only after the real updater reaches service activation.
                            assert code.count(marker) == 1, 'The failed activation fixture needs a new injection point'
                            injection = (
                                '        if automatic:\n'
                                "            (PRIVATE/'history.json').write_text('{}')\n"
                                f"            (Path.home()/{ACTIVATION_WITNESS!r}).touch()\n"
                                '            raise SystemExit(9)\n'
                            )
                            helper.write_text(code.replace(marker, marker + injection))
                        archive = assets/stable.ARCHIVE
                        update.package(source, archive)
                    manifest = assets/stable.MANIFEST
                    manifest.write_bytes(stable.encode_manifest(stable.create_manifest(archive, revision)))
                    sign(manifest, assets/stable.SIGNATURE)
        finally:
            run('gpgconf', '--homedir', key_home, '--kill', 'gpg-agent')


def rehearse(fixtures, phase):
    if (SOURCE != Path('/fixture/source') or fixtures.resolve() != Path('/fixture/assets')
            or os.getuid() != 1201 or Path.home() != Path('/home/fixture')):
        raise SystemExit('Run installed acceptance through tests/platform_check.sh in its disposable container.')
    sys.path.insert(0, str(BUNDLE))
    import launcher
    import engine
    import stable
    import update
    import gi

    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk

    assert Gtk.MAJOR_VERSION == 3
    codecs = launcher.media_support()
    print(f'GTK {Gtk.MAJOR_VERSION}, missing decoders {codecs}', flush=True)
    allowed_gap = {'HEVC'} if Path('/etc/fedora-release').is_file() else set()
    assert set(codecs) <= allowed_gap, codecs
    if phase == 'fresh':
        verify_media(Path('/fixture/media'), codecs)
    app = launcher.Installation()
    key_copy = Path.home()/'expected-pairing'
    good, broken = next_versions(stable, BUNDLE)

    def setup():
        root, missing, warning = app.setup()
        assert missing == codecs and not warning, (missing, warning)
        return root

    def verify_running(root):
        for unit in ('tubepocket.socket', 'tubepocket-update.timer'):
            assert engine.systemctl('is-active', unit).strip() == 'active'
            assert engine.systemctl('is-enabled', unit).strip() == 'enabled'
        verify_retained(root)

    def verify_retained(root):
        private = root/'private'
        key = (private/'key').read_bytes()
        assert key == key_copy.read_bytes()
        assert key in (root/launcher.PAIRING_SCRIPT).read_bytes()
        assert json.loads((private/'history.json').read_text()) == HISTORY
        assert json.loads((private/'session.json').read_text())['paused'] is True

    def activate(root, version, operation):
        assets = fixtures/version

        def fetch(url, hosts, output, limit, **kwargs):
            stable.allowed_url(url, hosts)
            if url == stable.LATEST:
                data = json.dumps(dict(tag_name=version, prerelease=False, draft=False,
                                       assets=[dict(name=path.name) for path in assets.iterdir()])).encode()
            else:
                data = (assets/url.rsplit('/', 1)[-1]).read_bytes()
            assert len(data) <= limit
            output.write(data)
            return True

        channel = stable.StableUpdates(root, fetcher=fetch)
        channel.run(operation)
        result = channel.status()
        print(operation, version, result['state'], result['message'], flush=True)
        return result

    def remove(root):
        assert app.remove() == root
        assert app.remove() == root
        assert not engine.request(root)
        assert not any(os.path.lexists(path) for path in engine.Engine(root, engine.ADDRESS).files)
        timer = subprocess.run(['/usr/bin/systemctl', '--user', 'is-active', '--quiet', launcher.TIMER],
                               check=False, timeout=15)
        assert timer.returncode != 0, 'The update timer survived removal'
        verify_retained(root)

    if phase == 'fresh':
        root = setup()
        private = root/'private'
        key_copy.write_bytes((private/'key').read_bytes())
        (private/'history.json').write_text(json.dumps(HISTORY))
        (private/'session.json').write_text(json.dumps(PAUSED_QUEUE))
        assert setup() == root
        verify_running(root)
        assert activate(root, good, 'apply')['state'] == 'browser-update-required'
        reply = engine.request(root)
        assert reply and reply['paused'] and reply['version'] == good, reply
        before = update.inventory(root)
        failure = activate(root, broken, 'apply')
        assert failure['state'] == 'failed', failure
        assert (Path.home()/ACTIVATION_WITNESS).is_file(), 'The failed helper never reached the history write'
        verify_retained(root)
        assert not stable.StableUpdates(root).recovery_pending()
        assert engine.request(root)['version'] == good
        assert update.inventory(root) == before
        verify_running(root)
        kit = fixtures/'dev'
        run('sha256sum', '-c', 'SHA256SUMS', cwd=kit)
        for _ in range(2):
            command = (sys.executable, '-I', '-B', kit/'deploy.py')
            run(*command, '--check', cwd=root)
            run(*command, cwd=root)
            assert stable.installed(root)[1]
            assert engine.request(root)['paused']
            verify_running(root)
        assert activate(root, good, 'return-to-stable')['state'] == 'browser-update-required'
        assert stable.installed(root) == (good, '')
        verify_running(root)
        print('PASS setup, signed upgrade, failed startup recovery, repeat dev deployment and return')
    elif phase == 'reinstall':
        root = app.selection().root
        verify_running(root)
        repaired, missing, warning = app.repair()
        assert repaired == root and missing == codecs and not warning, (repaired, missing, warning)
        verify_running(root)
        remove(root)
        print('PASS package reinstall, repair and repeated assistant removal')
    else:
        root = setup()
        verify_running(root)
        remove(root)
        print('PASS package removal followed by setup with retained state')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    modes.add_parser('build-only')
    media = modes.add_parser('media-fixtures')
    media.add_argument('destination', type=Path)
    prepare = modes.add_parser('prepare')
    prepare.add_argument('destination', type=Path)
    prepare.add_argument('format', choices=['deb', 'rpm'])
    installed = modes.add_parser('installed')
    installed.add_argument('fixtures', type=Path)
    installed.add_argument('phase', choices=['fresh', 'reinstall', 'restore'])
    args = parser.parse_args()
    os.umask(0o077)
    if args.mode == 'build-only':
        with tempfile.TemporaryDirectory(prefix='tube-ci-build-') as directory:
            build_assets(Path(directory), 'both')
    elif args.mode == 'media-fixtures':
        encode_media(args.destination)
    elif args.mode == 'prepare':
        args.destination.mkdir()
        build_assets(args.destination, args.format, lifecycle=True)
    else:
        rehearse(args.fixtures, args.phase)


if __name__ == '__main__':
    main()

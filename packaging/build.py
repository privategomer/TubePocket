#!/usr/bin/python3
"""Build TubePocket's native packages and, from the exact release commit, release assets."""

import argparse
import gzip
from io import BytesIO
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


PACKAGING = Path(__file__).resolve().parent
SOURCE = PACKAGING.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE))
import stable
import update


APP_ID = 'io.github.privategomer.TubePocket'
URL = 'https://github.com/privategomer/TubePocket'
SUMMARY = 'Set up TubePocket for Firefox'
DESCRIPTION = 'Review and save videos from Firefox with the user-owned TubePocket helper.'
DEB_DEPENDS = ('python3 (>= 3.10), python3-gi, gir1.2-gtk-3.0, ffmpeg, '
               'gpgv, ca-certificates, systemd, dbus-user-session')
RPM_DEPENDS = 'python3 >= 3.10, python3-gobject, gobject-introspection, gtk3, ffmpeg-free, /usr/bin/gpgv, ca-certificates, systemd'


class BuildError(Exception):
    pass


def command(name, *args, timeout=180, cwd=None):
    executable = shutil.which(name)
    if executable is None:
        raise BuildError(f'Install {name} on the package build machine and retry.')
    result = subprocess.run([executable, *args], check=False, capture_output=True, cwd=cwd, timeout=timeout)
    if result.returncode:
        raise BuildError(f'{name} failed ({result.returncode}). {result.stderr.decode(errors="replace").strip()}')
    return result.stdout


def public_key(path, fingerprint, scratch):
    # A disposable GnuPG home keeps the build independent of the owner's key store.
    home = scratch/'gnupg'
    home.mkdir(mode=0o700)
    rows = command('gpg', '--batch', '--no-options', '--homedir', str(home), '--with-colons',
                   '--import-options', 'show-only', '--dry-run', '--import', str(path)).decode().splitlines()
    records = [row.split(':') for row in rows]
    primary_keys = [row for row in records if row[0] == 'pub']
    fingerprints = [row[9] for row in records if row[0] == 'fpr']
    if (len(primary_keys) != 1 or not fingerprints or fingerprints[0] != fingerprint or
            any(row[0] in ('sec', 'ssb', 'secret') for row in records)):
        raise BuildError('Supply a public export containing only the specified release signing key.')
    if not path.read_bytes()[0] & 0x80:
        raise BuildError('Export the binary public key with gpg --export. Omit --armor.')


def payload(source, destination, archive, key, version):
    def put(source, target, mode=0o644):
        path = destination/target
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        path.chmod(mode)

    bundle = Path('usr/lib/tubepocket')
    for name in ('VERSION', 'engine.py', 'stable.py', 'update.py'):
        put(source/name, bundle/name)
    packaging = source/'packaging'
    for name in ('launcher.py', 'assistant.py'):
        put(packaging/name, bundle/name)
    put(archive, bundle/stable.ARCHIVE)
    put(key, bundle/'release-key.gpg')
    (destination/bundle/'TubePocket-runtime.sha256').write_text(update.checksum(archive) + '\n')
    put(packaging/'tubepocket', 'usr/bin/tubepocket', mode=0o755)
    for kind in ('service', 'timer'):
        name = f'tubepocket-update.{kind}'
        put(packaging/name, Path('usr/lib/systemd/user')/name)
    put(packaging/f'{APP_ID}.desktop', f'usr/share/applications/{APP_ID}.desktop')
    put(source/'NOTICE', 'usr/share/doc/tubepocket/NOTICE')
    icon = source/'art/professional/icons/icon-48.png'
    if icon.is_file():
        put(icon, f'usr/share/icons/hicolor/48x48/apps/{APP_ID}.png')
    if (destination/bundle/'VERSION').read_text().strip() != version:
        raise BuildError('The source version changed during the build.')


def deb(root, destination, version, license_file):
    control = root/'DEBIAN'
    control.mkdir(mode=0o755)
    (control/'control').write_text(f'''Package: tubepocket
Version: {version}
Section: net
Priority: optional
Architecture: all
Maintainer: TubePocket maintainers <privategomer@users.noreply.github.com>
Homepage: {URL}
Depends: {DEB_DEPENDS}
Description: {SUMMARY}
 {DESCRIPTION}
''')
    copyright_path = root/'usr/share/doc/tubepocket/copyright'
    copyright_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(license_file, copyright_path)
    command('dpkg-deb', '--root-owner-group', '--build', str(root), str(destination))


def rpm(root, destination, version, license_file, scratch):
    top = scratch/'rpm'
    sources = top/'SOURCES'
    sources.mkdir(parents=True)
    shutil.copytree(root, sources/'payload')
    installed_license = sources/'payload/usr/share/licenses/tubepocket/LICENSE'
    installed_license.parent.mkdir(parents=True)
    shutil.copyfile(license_file, installed_license)
    icon = f'/usr/share/icons/hicolor/48x48/apps/{APP_ID}.png'
    icon_entry = icon + '\n' if (root/icon.lstrip('/')).exists() else ''
    spec = top/'tubepocket.spec'
    spec.write_text(f'''Name: tubepocket
Version: {version}
Release: 1%{{?dist}}
Summary: {SUMMARY}
License: LicenseRef-Freely-Given-1.0
URL: {URL}
BuildArch: noarch
AutoReqProv: no
Requires: {RPM_DEPENDS}

%description
{DESCRIPTION}

%install
mkdir -p "%{{buildroot}}"
cp -a "%{{_sourcedir}}/payload/." "%{{buildroot}}/"

%files
%license /usr/share/licenses/tubepocket/LICENSE
%doc /usr/share/doc/tubepocket/NOTICE
/usr/bin/tubepocket
/usr/lib/tubepocket
/usr/lib/systemd/user/tubepocket-update.service
/usr/lib/systemd/user/tubepocket-update.timer
/usr/share/applications/{APP_ID}.desktop
{icon_entry}''')
    command('rpmbuild', '-bb', '--define', f'_topdir {top}', str(spec))
    builds = list((top/'RPMS/noarch').glob('tubepocket-*.noarch.rpm'))
    if len(builds) != 1:
        raise BuildError('Expected one architecture-independent RPM package.')
    shutil.copyfile(builds[0], destination)


def matching_checkout(revision):
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise BuildError('--revision must be the full lowercase release commit SHA.')
    if (command('git', 'rev-parse', 'HEAD', cwd=SOURCE).decode().strip() != revision or
            command('git', 'status', '--porcelain=v1', '--untracked-files=all', cwd=SOURCE)):
        raise BuildError('Build release assets from a clean checkout of --revision.')


def build(output, key, fingerprint, package_format, revision=None):
    if output.is_relative_to(SOURCE) or os.path.lexists(output) or not output.parent.is_dir():
        raise BuildError('Choose a new output directory outside the source tree with an existing parent.')
    version = (SOURCE/'VERSION').read_text().strip()
    if not stable.VERSION.fullmatch(version):
        raise BuildError('Set VERSION to a three-part release number such as 1.10.0.')
    if key.is_symlink() or not key.is_file() or not 0 < key.stat().st_size <= 1024 * 1024:
        raise BuildError('Supply an ordinary binary public release key export of at most 1 MiB.')
    if not re.fullmatch(r'(?:[A-F0-9]{40}|[A-F0-9]{64})', fingerprint):
        raise BuildError('--fingerprint must be the release key’s full hexadecimal fingerprint.')
    if revision:
        matching_checkout(revision)
    with tempfile.TemporaryDirectory(prefix='.tubepocket-build-', dir=output.parent) as work:
        scratch = Path(work)
        release_key = scratch/'release-key.gpg'
        shutil.copyfile(key, release_key)
        public_key(release_key, fingerprint, scratch)
        files = scratch/'assets'
        files.mkdir()
        archive = files/stable.ARCHIVE if revision else scratch/stable.ARCHIVE
        source = SOURCE
        if revision:
            source = scratch/f'TubePocket-{version}'
            exported = command('git', 'archive', '--format=tar', f'--prefix={source.name}/', revision, cwd=SOURCE)
            with gzip.GzipFile(files/'TubePocket-source.tar.gz', 'xb', mtime=0) as packed:
                packed.write(exported)
            # Build from the same archive supplied to recipients of the release.
            with tarfile.open(fileobj=BytesIO(exported), mode='r:') as exported_tar:
                exported_tar.extractall(scratch, filter='data')
        update.package(source, archive)
        if revision:
            manifest = stable.create_manifest(archive, revision, stable.LAUNCHER_ABI)
            (files/stable.MANIFEST).write_bytes(stable.encode_manifest(manifest))
        root = scratch/'payload'
        payload(source, root, archive, release_key, version)
        if package_format in ('both', 'rpm'):
            rpm(root, files/'TubePocket.rpm', version, source/'LICENSE', scratch)
        if package_format in ('both', 'deb'):
            deb(root, files/'TubePocket.deb', version, source/'LICENSE')
        sums = ''.join(f'{update.checksum(path)}  {path.name}\n' for path in sorted(files.iterdir()))
        (files/'SHA256SUMS').write_text(sums)
        if revision:
            matching_checkout(revision)
        files.rename(output)
    print(f'TubePocket {version} artifacts in {output}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path, help='New directory outside the source tree')
    parser.add_argument('--release-key', required=True, type=Path, help='Binary GPG public key export')
    parser.add_argument('--fingerprint', required=True, help='Full owner release signing key fingerprint')
    parser.add_argument('--format', choices=('both', 'deb', 'rpm'), default='both')
    parser.add_argument('--revision', help='Exact clean release checkout commit for the manifest and source')
    args = parser.parse_args()
    os.umask(0o022)
    try:
        build(args.output.resolve(), args.release_key.absolute(), args.fingerprint.upper(),
              args.format, args.revision)
    except (BuildError, stable.StableError, update.UpdateError, OSError, subprocess.SubprocessError,
            tarfile.TarError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()

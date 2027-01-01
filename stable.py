#!/usr/bin/python3
"""Discover and activate signed TubePocket releases from the packaged launcher."""
import argparse
import hashlib
from http import client
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlsplit
import zipfile

PACKAGE = Path(__file__).resolve().parent
# Native entry points run in isolated Python mode.
sys.path.insert(0, str(PACKAGE))
import engine
import update


REPOSITORY = 'privategomer/TubePocket'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
DOWNLOAD_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
MANIFEST = 'TubePocket-release.json'
SIGNATURE = MANIFEST + '.sig'
ARCHIVE = 'TubePocket-runtime.tar.gz'
LAUNCHER_ABI = 1
GPGV = '/usr/bin/gpgv'
DAY_SECONDS = 86400
DOCUMENT_LIMIT = 256 * 1024
MANIFEST_LIMIT = 16 * 1024
HISTORY_LIMIT = 24
CONNECT_SECONDS = 8
READ_SECONDS = 12
FETCH_SECONDS = 90
VERSION = re.compile(r'(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})')
SHA256 = re.compile('[0-9a-f]{64}')
REVISION = re.compile('[0-9a-f]{40}')
DEV_ID = re.compile('[0-9a-f]{8}')
TRANSIENT = {'checking', 'downloading', 'updating'}
INTERRUPTED = 'An update check was interrupted. Check again in Updates.'
RECOVERY_REQUIRED = 'Activation was interrupted. Run /usr/bin/python3 update.py recover from the installation folder.'
BROWSER_REQUIRED = 'Replace the paired Tampermonkey script and reload Firefox tabs.'
OPERATIONS = ('automatic', 'check', 'apply', 'return-to-stable')
PACKAGE_ERRORS = (OSError, ValueError, EOFError, SyntaxError, subprocess.SubprocessError,
                  tarfile.TarError, zipfile.BadZipFile)


class StableError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise StableError(message)


def version_key(value):
    require(isinstance(value, str) and VERSION.fullmatch(value),
            'Expected a stable version in major.minor.patch format.')
    return tuple(map(int, value.split('.')))


def unique_fields(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, f'Duplicate update field {name!r}.')
        result[name] = value
    return result


def document(data):
    try:
        result = json.loads(data, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise StableError('Invalid update document.') from None
    require(isinstance(result, dict), 'Expected an update document object.')
    return result


def file_bytes(path, limit):
    # Bound reads through the same descriptor used for file validation.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_size <= limit,
                f'Invalid update file {path.name}.')
        data = stream.read(limit + 1)
    require(len(data) <= limit, f'Update file {path.name} exceeds its size limit.')
    return data


def installed(root):
    version = file_bytes(root/'VERSION', 64).decode('ascii').strip()
    version_key(version)
    try:
        dev = file_bytes(root/update.BUILD, 64).decode('ascii').strip()
    except FileNotFoundError:
        dev = ''
    else:
        require(DEV_ID.fullmatch(dev), 'Invalid Dev ID. Repair the installation before updating.')
    return version, dev


def allowed_url(url, hosts):
    parts = urlsplit(url)
    require(parts.scheme == 'https' and parts.netloc in hosts and not parts.fragment,
            'The stable release download redirected outside GitHub.')
    return parts


def fetch(url, hosts, output, limit, *, missing=False):
    deadline = time.monotonic() + FETCH_SECONDS
    for _ in range(4):
        parts = allowed_url(url, hosts)
        target = parts.path + ('?' + parts.query if parts.query else '')
        connection = client.HTTPSConnection(parts.hostname, timeout=CONNECT_SECONDS)
        try:
            require(time.monotonic() < deadline, 'The stable release download timed out. Check again later.')
            connection.connect()
            connection.sock.settimeout(READ_SECONDS)
            accept = 'application/vnd.github+json' if parts.hostname == 'api.github.com' else '*/*'
            connection.request('GET', target, headers={'User-Agent': 'TubePocket stable updater', 'Accept': accept})
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    url = response.getheader('Location', '')
                    continue
                if missing and response.status == 404:
                    return False
                require(response.status == 200,
                        f'GitHub returned HTTP {response.status}. Check again later.')
                size = 0
                while block := response.read1(64 * 1024):
                    size += len(block)
                    require(size <= limit, 'The stable release download exceeds its size limit.')
                    require(time.monotonic() < deadline, 'The stable release download timed out. Check again later.')
                    try:
                        output.write(block)
                    except OSError:
                        raise StableError('Could not save the stable runtime. Check disk space and permissions.') from None
                return True
        except (OSError, client.HTTPException):
            raise StableError('Could not download the stable release. Check your Internet connection and try again.') from None
        finally:
            connection.close()
    raise StableError('Too many redirects while downloading the stable release.')


def release(fetcher):
    with BytesIO() as output:
        if not fetcher(LATEST, {'api.github.com'}, output, DOCUMENT_LIMIT, missing=True):
            return None
        data = document(output.getvalue())
    require(type(data.get('draft')) is bool and type(data.get('prerelease')) is bool,
            'GitHub returned invalid release metadata.')
    if data['draft'] or data['prerelease']:
        return None
    tag = data.get('tag_name')
    require(isinstance(tag, str), 'GitHub returned an invalid stable tag.')
    version = tag.removeprefix('v')
    version_key(version)
    assets = data.get('assets')
    require(isinstance(assets, list), 'GitHub returned invalid release assets.')
    names = [asset.get('name') for asset in assets if isinstance(asset, dict)]
    require(all(names.count(name) == 1 for name in (MANIFEST, SIGNATURE, ARCHIVE)),
            'GitHub is missing stable release files. Check again after the release is complete.')
    # Build URLs from the fixed repository and validated tag. The API also
    # carries asset URLs and release notes, neither of which controls requests.
    return version, f'https://github.com/{REPOSITORY}/releases/download/{tag}'


def validate_manifest(data):
    require(data.keys() == {'schema', 'version', 'revision', 'minimumLauncher', 'runtime'}
            and type(data['schema']) is int and data['schema'] == 1,
            'Unsupported stable manifest schema. Update the native TubePocket package.')
    version_key(data['version'])
    require(isinstance(data['revision'], str) and REVISION.fullmatch(data['revision']),
            'Invalid source revision in the stable manifest.')
    require(type(data['minimumLauncher']) is int and 1 <= data['minimumLauncher'] <= 999999,
            'Invalid launcher requirement in the stable manifest.')
    runtime = data['runtime']
    require(isinstance(runtime, dict) and runtime.keys() == {'name', 'size', 'sha256'}
            and runtime['name'] == ARCHIVE and type(runtime['size']) is int
            and 0 < runtime['size'] <= update.LIMIT and isinstance(runtime['sha256'], str)
            and SHA256.fullmatch(runtime['sha256']), 'Invalid runtime entry in the stable manifest.')
    return data


def encode_manifest(data):
    return (json.dumps(validate_manifest(data), sort_keys=True, indent=2) + '\n').encode('utf-8')


def create_manifest(archive, revision, minimum_launcher=LAUNCHER_ABI):
    archive = Path(archive)
    packed = file_bytes(archive, update.LIMIT)
    sha256 = hashlib.sha256(packed).hexdigest()
    files = update.read_package(archive, expected=sha256)
    require(update.BUILD not in files, 'The stable runtime contains a Dev ID.')
    return validate_manifest(dict(schema=1, version=files['VERSION'].decode('ascii').strip(),
                                  revision=revision, minimumLauncher=minimum_launcher,
                                  runtime=dict(name=ARCHIVE, size=len(packed), sha256=sha256)))


def verified_manifest(directory, keyring):
    key = 'Reinstall the native TubePocket package to restore its release verifier.'
    require(keyring.is_file() and not keyring.is_symlink(), key)
    manifest = directory/MANIFEST
    signature = directory/SIGNATURE
    file_bytes(signature, MANIFEST_LIMIT)
    data = file_bytes(manifest, MANIFEST_LIMIT)
    try:
        # Verify the exact manifest bytes that schema validation will consume.
        result = subprocess.run([GPGV, '--homedir', str(directory), '--keyring', str(keyring),
                                 '--', str(signature), '-'], input=data, check=False, timeout=10,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise StableError(key) from None
    require(result.returncode == 0, 'The stable release signature is invalid. Check again later.')
    return validate_manifest(document(data))


def verify_archive(directory, manifest):
    archive = directory/ARCHIVE
    info = archive.lstat()
    runtime = manifest['runtime']
    require(stat.S_ISREG(info.st_mode) and info.st_size == runtime['size'],
            'The runtime archive size differs from the signed release manifest. Check again.')
    try:
        files = update.read_package(archive, expected=runtime['sha256'])
    except (update.UpdateError, *PACKAGE_ERRORS):
        raise StableError('The runtime archive failed integrity checks. Check again to download it.') from None
    require(files['VERSION'].decode('ascii').strip() == manifest['version'] and update.BUILD not in files,
            'The runtime version differs from the signed stable release. Check again.')


def owner_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            f'Expected an owner-only {path.name} directory. Repair the TubePocket installation.')


def default_state():
    return dict(schema=1, automatic=True, lastCheck=None, availableVersion=None,
                state='unchecked', message='', history=[], pending=None)


class StableUpdates:
    def __init__(self, root, *, package=PACKAGE, clock=time.time, fetcher=fetch):
        self.root = Path(root).resolve(strict=True)
        self.package = Path(package).resolve(strict=True)
        self.directory = self.root/'.tubepocket'/'stable'
        self.state_path = self.directory/'state.json'
        self.keyring = self.package/'release-key.gpg'
        self.stage = self.directory/'staged'
        self.incoming = self.directory/'incoming'
        self.clock = clock
        self.fetch = fetcher

    def state(self):
        try:
            owner_directory(self.directory.parent)
            owner_directory(self.directory)
            state = document(file_bytes(self.state_path, DOCUMENT_LIMIT))
        except FileNotFoundError:
            return default_state()
        require(state.keys() == default_state().keys() and state['schema'] == 1
                and type(state['automatic']) is bool and isinstance(state['history'], list)
                and (state['lastCheck'] is None or type(state['lastCheck']) is int)
                and (state['pending'] is None or isinstance(state['pending'], dict)),
                'Invalid update settings. Repair the native TubePocket installation.')
        return state

    def save(self, state, status, message, *, event=False, **fields):
        state.update(fields, state=status, message=message)
        if event:
            state['history'] = [dict(time=int(self.clock()), state=status,
                                     version=state['availableVersion'], message=message),
                                *state['history'][:HISTORY_LIMIT - 1]]
        update.write_record(self.state_path, state)

    def status(self, browser_version=None):
        version, dev = installed(self.root)
        state = self.state()
        phase, message = state['state'], state['message']
        if phase in TRANSIENT:
            try:
                with engine.lock(self.directory):
                    # A terminated process releases its lock, even when a phase
                    # was already committed to disk before it stopped.
                    phase = 'failed'
                    message = RECOVERY_REQUIRED if self.recovery_pending() else INTERRUPTED
            except engine.ControlError:
                pass
        elif dev and not state['pending'] and phase in {'unchecked', 'up-to-date', 'browser-update-required'}:
            phase, message = 'development', 'Development build is pinned. Choose Return to stable to switch.'
        elif not dev and phase in {'up-to-date', 'browser-update-required'}:
            activated = next((item for item in state['history'] if isinstance(item, dict)
                              and item.get('state') == 'browser-update-required'), None)
            if activated and activated['version'] == version and browser_version != version:
                phase, message = 'browser-update-required', activated['message']
            elif phase == 'browser-update-required':
                phase, message = 'up-to-date', ''
        return dict(state=phase, installedVersion=version, availableVersion=state['availableVersion'],
                    lastCheck=state['lastCheck'], automatic=state['automatic'], devId=dev or None,
                    message=message, history=state['history'])

    def set_automatic(self, enabled):
        require(type(enabled) is bool, 'Automatic updates must be on or off.')
        installed(self.root)
        self.open_directory()
        with engine.lock(self.directory):
            state = self.state()
            state['automatic'] = enabled
            if not enabled and state['pending'] and state['pending']['operation'] == 'automatic':
                state['pending'] = None
                self.remove_stage(self.stage)
                self.save(state, 'update-available', 'Automatic updates are off. Choose Install update to continue.')
            else:
                update.write_record(self.state_path, state)

    def open_directory(self):
        engine.state_directory(self.root)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        owner_directory(self.directory)

    def remove_stage(self, path):
        try:
            owner_directory(path)
        except FileNotFoundError:
            return
        shutil.rmtree(path)

    def download(self, directory, base, name, limit):
        with (directory/name).open('xb') as output:
            self.fetch(f'{base}/{name}', DOWNLOAD_HOSTS, output, limit)
            output.flush()
            os.fsync(output.fileno())

    def floor(self, identity):
        packaged = file_bytes(self.package/'VERSION', 64).decode('ascii').strip()
        version, dev = identity
        floor = version_key(packaged) if dev else max(version_key(packaged), version_key(version))
        try:
            prior = file_bytes(self.directory.parent/'stable-floor', 64).decode('ascii').strip()
        except FileNotFoundError:
            return floor
        return max(floor, version_key(prior))

    def activate(self, state, identity, manifest):
        version = manifest['version']
        require(version_key(version) >= self.floor(identity), 'A stable downgrade was refused. Keep the current runtime.')
        require(manifest['minimumLauncher'] <= LAUNCHER_ABI,
                'Install the newer native TubePocket package to continue.')
        self.save(state, 'updating', 'Activating the verified stable release.', availableVersion=version)
        try:
            update.apply_stable(self.root, self.stage/ARCHIVE, manifest['runtime']['sha256'],
                                expected_identity=identity)
        except update.BusyError as exc:
            self.save(state, 'ready-when-idle', str(exc))
            return
        self.save(state, 'browser-update-required', BROWSER_REQUIRED, pending=None, event=True)
        self.remove_stage(self.stage)

    def recovery_pending(self):
        return any(os.path.lexists(self.directory.parent/name) for name in ('transaction.json', 'resume.json'))

    def retry(self, state, identity):
        pending = state['pending']
        require(pending.keys() == {'identity', 'operation', 'manifest'}
                and pending['operation'] in {'automatic', 'apply', 'return-to-stable'}
                and isinstance(pending['manifest'], dict),
                'Invalid staged update record. Check again to download the release.')
        validate_manifest(pending['manifest'])
        require(not self.recovery_pending(), RECOVERY_REQUIRED)
        if pending['identity'] != list(identity):
            if state['state'] == 'updating' and identity == (pending['manifest']['version'], ''):
                self.save(state, 'browser-update-required', BROWSER_REQUIRED, pending=None, event=True)
            else:
                self.save(state, 'development' if identity[1] else 'up-to-date', '', pending=None)
            self.remove_stage(self.stage)
            return
        owner_directory(self.stage)
        manifest = verified_manifest(self.stage, self.keyring)
        require(manifest == pending['manifest'], 'The staged release changed. Check again to download it.')
        verify_archive(self.stage, manifest)
        self.activate(state, identity, manifest)

    def check(self, state, identity, operation):
        self.save(state, 'checking', 'Looking for a published stable release.',
                  lastCheck=int(self.clock()), availableVersion=None)
        latest = release(self.fetch)
        if latest is None:
            if operation == 'return-to-stable':
                raise StableError('No published stable release is available. Check again later.')
            self.save(state, 'up-to-date', 'No published stable release is available yet.')
            return
        version, base = latest
        require(version_key(version) >= self.floor(identity),
                'A stable downgrade was refused. Keep the current runtime.')
        self.incoming.mkdir(mode=0o700)
        try:
            self.download(self.incoming, base, MANIFEST, MANIFEST_LIMIT)
            self.download(self.incoming, base, SIGNATURE, MANIFEST_LIMIT)
            manifest = verified_manifest(self.incoming, self.keyring)
            require(manifest['version'] == version, 'GitHub release version differs from the signed manifest.')
            state['availableVersion'] = version
            current, dev = identity
            if dev and operation != 'return-to-stable':
                self.save(state, 'development', 'Development build is pinned. Choose Return to stable to switch.')
            elif not dev and version == current:
                self.save(state, 'up-to-date', 'The installed stable runtime is current.')
            elif manifest['minimumLauncher'] > LAUNCHER_ABI:
                self.save(state, 'launcher-update-required', 'Install the newer native TubePocket package to continue.')
            elif operation == 'check' and not state['automatic']:
                self.save(state, 'update-available', 'A stable release is available. Choose Install update to continue.')
            else:
                self.save(state, 'downloading', 'Downloading the signed stable runtime.')
                self.download(self.incoming, base, ARCHIVE, manifest['runtime']['size'])
                verify_archive(self.incoming, manifest)
                update.sync(self.incoming)
                self.remove_stage(self.stage)
                self.incoming.rename(self.stage)
                update.sync(self.directory)
                approval = operation if operation in {'apply', 'return-to-stable'} else 'automatic'
                self.save(state, 'ready-when-idle', 'Verified release is ready for activation.',
                          pending=dict(identity=list(identity), operation=approval, manifest=manifest))
                self.activate(state, identity, manifest)
        finally:
            self.remove_stage(self.incoming)

    def run(self, operation):
        require(operation in OPERATIONS, 'Unknown stable update operation.')
        installed(self.root)
        self.open_directory()
        with engine.lock(self.directory):
            state = self.state()
            identity = installed(self.root)
            self.remove_stage(self.incoming)
            _, dev = identity
            checking = False
            try:
                require(not self.recovery_pending(), RECOVERY_REQUIRED)
                if operation == 'automatic':
                    now = int(self.clock())
                    last = state['lastCheck']
                    due = last is None or not 0 <= now - last < DAY_SECONDS
                    pending = state['pending']
                    if pending:
                        approval = pending.get('operation')
                        if approval == 'return-to-stable' or not dev and (
                                approval == 'apply' or state['automatic'] and (not due or state['state'] == 'updating')):
                            self.retry(state, identity)
                            return
                    if dev or not state['automatic'] or not due:
                        return
                if operation == 'return-to-stable' and not dev:
                    return
                require(operation != 'apply' or not dev, 'Choose Return to stable to switch a development build.')
                checking = True
                self.check(state, identity, operation)
            except (StableError, engine.ControlError, update.UpdateError) as exc:
                self.fail(state, str(exc), checking)
            except PACKAGE_ERRORS:
                self.fail(state, 'Check the runtime archive, free space and local file permissions, then retry.', checking)

    def fail(self, state, message, checking):
        # A failed refresh leaves a previously verified candidate available.
        # A failed activation must require an explicit new attempt.
        if checking and state['state'] in {'checking', 'downloading'} and state['pending']:
            self.save(state, 'failed', message, event=True)
        else:
            self.save(state, 'failed', message, pending=None, event=True)
            self.remove_stage(self.stage)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('status').add_argument('--browser-version')
    commands.add_parser('set-automatic').add_argument('enabled', choices=['on', 'off'])
    for operation in OPERATIONS:
        commands.add_parser(operation)
    manifest = commands.add_parser('manifest')
    manifest.add_argument('--archive', type=Path, required=True)
    manifest.add_argument('--revision', required=True)
    manifest.add_argument('--minimum-launcher', type=int, default=LAUNCHER_ABI)
    args = parser.parse_args()
    if args.action == 'manifest':
        sys.stdout.buffer.write(encode_manifest(create_manifest(args.archive, args.revision, args.minimum_launcher)))
        return
    if args.root is None:
        parser.error('--root must identify the active installation')
    channel = StableUpdates(args.root)
    if args.action == 'set-automatic':
        channel.set_automatic(args.enabled == 'on')
    elif args.action in OPERATIONS:
        channel.run(args.action)
    print(json.dumps(channel.status(getattr(args, 'browser_version', None))))


if __name__ == '__main__':
    try:
        main()
    except (StableError, engine.ControlError, update.UpdateError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except PACKAGE_ERRORS:
        sys.exit('Check the TubePocket installation, update files and available disk space.')

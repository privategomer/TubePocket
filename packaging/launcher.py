#!/usr/bin/python3
"""Manage a user-owned TubePocket installation from the system launcher."""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


BUNDLE = Path(__file__).resolve().parent
# The desktop launcher uses Python isolated mode and loads only bundled tools.
sys.path.insert(0, str(BUNDLE))
import engine
import update


APP_ID = 'io.github.privategomer.TubePocket'
ARCHIVE = 'TubePocket-runtime.tar.gz'
TIMER = 'tubepocket-update.timer'
PAIRING_SCRIPT = Path('private/TubePocket.user.js')


class SetupError(Exception):
    pass


def command(*args, timeout=20, cwd=None):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError(f'Could not complete {args[0]}. Check that it is installed and retry.') from exc
    if result.returncode:
        raise SetupError(result.stderr.strip() or result.stdout.strip() or
                         f'{args[0]} exited with status {result.returncode}.')
    return result.stdout


def media_support():
    command('/usr/bin/ffprobe', '-version')
    command('/usr/bin/gpgv', '--version')
    output = command('/usr/bin/ffmpeg', '-hide_banner', '-decoders')
    decoders = {match[1] for match in re.finditer(r'^\s*[AVS][.A-Z]{5}\s+(\S+)', output, re.M)}
    if not decoders:
        raise SetupError('FFmpeg reported no decoders. Reinstall the FFmpeg package with your system software installer.')
    codecs = {'H.264': {'h264', 'libopenh264'}, 'HEVC': {'hevc'}, 'AV1': {'av1', 'libdav1d', 'libaom-av1'},
              'VP9': {'vp9', 'libvpx-vp9'}, 'AAC': {'aac', 'libfdk_aac'}, 'Opus': {'opus', 'libopus'}}
    return [label for label, names in codecs.items() if names.isdisjoint(decoders)]


def xdg(name, default):
    value = os.environ.get(name)
    path = Path(value) if value else Path.home()/default
    if not path.is_absolute():
        raise SetupError(f'{name} received {value!r}. Set an absolute path or leave it unset.')
    return path


def ensure_private_directory(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SetupError(f'Expected an owner-only directory at {path}. Check owner and permissions.')


def version(path):
    value = path.read_text().strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value):
        raise SetupError(f'Invalid TubePocket version in {path}. Recover the installation before retrying.')
    return tuple(int(part) for part in value.split('.'))


def runtime_path(root):
    if not root.is_absolute() or root != root.resolve() or not str(root).isprintable():
        raise SetupError(f'Choose the actual installation folder using an absolute path: {root}')
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise SetupError(f'Choose a TubePocket folder you own and other users cannot write: {root}')


def check_paired(root, *, repair=False):
    runtime_path(root)
    for name in ('pocket.py', 'VERSION', 'private/key'):
        if repair and name=='pocket.py' and not os.path.lexists(root/name):
            continue
        path = root/name
        if path.resolve() != path or not path.is_file() or path.stat().st_uid != os.getuid():
            raise SetupError(f'Choose an existing paired TubePocket installation with its own {name}: {root}')
    private = (root/'private').stat()
    if private.st_mode & 0o077 or not re.fullmatch(rb'[a-f0-9]{64}', (root/'private/key').read_bytes()):
        raise SetupError(f'Check the owner-only pairing data in {root / "private"}.')


def registered_engine():
    # The existing local engine unit identifies the registered installation.
    probe = engine.unit_files(Path('/'), engine.ADDRESS)
    service = next(path for path in probe if path.suffix == '.service')
    if not any(os.path.lexists(path) for path in probe):
        return None
    if service.is_file() and not service.is_symlink():
        content = service.read_text()
        for line in content.splitlines():
            match = re.fullmatch(r'ExecStart=:/usr/bin/python3 (".*") activated', line)
            if match:
                try:
                    script = Path(json.loads(match[1].replace('%%', '%')))
                except (ValueError, TypeError):
                    break
                if script.is_absolute() and script.name == 'pocket.py':
                    root = script.parent
                    if engine.unit_files(root, engine.ADDRESS)[service] == content:
                        return root
    raise SetupError(f'Check your existing TubePocket systemd configuration at {service} before setup.')


@dataclass(frozen=True)
class Selection:
    root: Path
    phase: str


class Installation:
    def __init__(self, bundle=BUNDLE):
        self.bundle = bundle
        self.state = xdg('XDG_STATE_HOME', '.local/state')/'tubepocket'
        self.default = xdg('XDG_DATA_HOME', '.local/share').resolve()/'tubepocket'/'runtime'
        self.registration = self.state/'installation.json'

    def selection(self):
        if not os.path.lexists(self.registration):
            return None
        ensure_private_directory(self.state)
        info = self.registration.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 8192):
            raise SetupError(f'Check the private setup record at {self.registration}.')
        try:
            data = json.loads(self.registration.read_text())
            root = Path(data['root'])
            phase = data['phase']
        except (ValueError, KeyError, TypeError) as exc:
            raise SetupError(f'Check the private setup record at {self.registration}.') from exc
        if not root.is_absolute() or phase not in ('setup', 'active', 'removing', 'removed'):
            raise SetupError(f'Check the private setup record at {self.registration}.')
        return Selection(root, phase)

    def remember(self, root, phase):
        update.write_record(self.registration, {'root': str(root), 'phase': phase})

    def candidates(self):
        selection = self.selection()
        if selection:
            return selection, None
        candidate = registered_engine()
        if candidate is None and os.path.lexists(self.default):
            candidate = self.default
        return None, candidate

    def run_runtime(self, root, action, *, timeout=60):
        return command('/usr/bin/python3', '-E', '-s', '-B', str(root/'pocket.py'), action,
                       timeout=timeout, cwd=root)

    def packaged_runtime(self):
        archive = self.bundle/ARCHIVE
        checksum = (self.bundle/'TubePocket-runtime.sha256').read_text().strip()
        if not re.fullmatch(r'[a-f0-9]{64}', checksum):
            raise SetupError('Reinstall the TubePocket system package to restore its runtime checksum.')
        return archive, checksum

    def populate_runtime(self, root):
        ensure_private_directory(root.parent)
        archive, checksum = self.packaged_runtime()
        files = update.read_package(archive, expected=checksum)
        with tempfile.TemporaryDirectory(prefix='.tube-stage-', dir=root.parent) as directory:
            staged = Path(directory)/'runtime'
            staged.mkdir(mode=0o700)
            for name, data in files.items():
                if name == update.MANIFEST:
                    continue
                path = staged/name
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                path.write_bytes(data)
            self.run_runtime(staged, 'prepare')
            check_paired(staged)
            for directory, _, names in os.walk(staged, topdown=False):
                for name in names:
                    update.sync(Path(directory)/name)
                update.sync(directory)
            if os.path.lexists(root):
                raise SetupError(f'{root} appeared during setup. Open it as an existing installation.')
            staged.rename(root)
            update.sync(root.parent)

    def allow_updates(self):
        try:
            engine.systemctl('daemon-reload')
            engine.systemctl('enable', '--now', TIMER)
        except engine.ControlError:
            return 'The daily timer could not start. TubePocket will check for updates when opened.'
        return ''

    def setup(self, existing=None):
        codecs = media_support()
        ensure_private_directory(self.state)
        with engine.lock(self.state):
            selection, candidate = self.candidates()
            if selection and selection.phase == 'active':
                if existing is not None and existing != selection.root:
                    raise SetupError(f'TubePocket already uses {selection.root}.')
                return selection.root, codecs, self.allow_updates()
            if selection and selection.phase == 'removing':
                raise SetupError('Finish removing TubePocket before setting it up again.')
            if selection:
                root = selection.root
                if existing is not None and existing != root:
                    raise SetupError(f'TubePocket already uses {root}.')
                if root == self.default and not os.path.lexists(root):
                    engine.port_free(engine.ADDRESS)
                    self.remember(root, 'setup')
                    self.populate_runtime(root)
                check_paired(root)
                self.run_runtime(root, 'enable')
            elif existing is None:
                if candidate:
                    raise SetupError(f'Use your existing installation at {candidate} to keep its pairing and history.')
                root = self.default
                engine.port_free(engine.ADDRESS)
                self.remember(root, 'setup')
                self.populate_runtime(root)
                self.run_runtime(root, 'enable')
            else:
                root = existing
                if candidate and candidate != root:
                    raise SetupError(f'TubePocket is registered at {candidate}. Choose that folder to adopt it.')
                check_paired(root)
                # Verify the helper and listener belong to this installation before adopting.
                controller = engine.Engine(root, engine.ADDRESS)
                if version(root/'VERSION') < version(self.bundle/'VERSION') and not (root/'DEV_BUILD').exists():
                    if not (root/PAIRING_SCRIPT).is_file():
                        self.run_runtime(root, 'prepare')
                    update.apply_stable(root, *self.packaged_runtime())
                else:
                    controller.inspect()
                    self.run_runtime(root, 'prepare')
            self.remember(root, 'active')
            return root, codecs, self.allow_updates()

    def repair(self):
        with engine.lock(self.state):
            current = self.selection()
            if not current or current.phase != 'active':
                raise SetupError('Complete setup before repairing TubePocket.')
            root = current.root
            runtime_path(root)
            controller = engine.Engine(root, engine.ADDRESS)
            if any((root/'.tubepocket'/name).exists() for name in ('transaction.json', 'resume.json')):
                with engine.lock(root):
                    update.Update(root, controller).recover()
            check_paired(root, repair=True)
            installed = version(root/'VERSION')
            bundled = version(self.bundle/'VERSION')
            if not os.path.lexists(root/'DEV_BUILD') and installed <= bundled:
                update.apply_stable(root, *self.packaged_runtime(), repair=installed==bundled)
            else:
                check_paired(root)
                self.run_runtime(root, 'prepare')
            controller.inspect()
            return root, media_support(), self.allow_updates()

    def finish_removal(self, root, controller):
        engine.port_free(engine.ADDRESS)
        for path, expected in controller.files.items():
            if os.path.lexists(path) and (path.is_symlink() or not path.is_file() or
                                          path.read_bytes() != expected.encode()):
                raise SetupError(f'Check the modified TubePocket unit at {path}. Setup kept it intact.')
        for path in controller.files:
            path.unlink(missing_ok=True)
        engine.systemctl('daemon-reload')
        self.remember(root, 'removed')

    def remove(self):
        if not self.selection():
            return None
        with engine.lock(self.state):
            current = self.selection()
            root = current.root
            if current.phase == 'setup' and not os.path.lexists(root):
                self.remember(root, 'removed')
            elif current.phase != 'removed':
                runtime_path(root)
                controller = engine.Engine(root, engine.ADDRESS)
                with engine.lock(root):
                    if current.phase == 'removing':
                        self.finish_removal(root, controller)
                    else:
                        previous, _ = controller.inspect()
                        with controller.stopped(previous, updating=True):
                            self.remember(root, 'removing')
                            self.finish_removal(root, controller)
            # The registration disables checks even when no user manager is available.
            try:
                engine.systemctl('disable', '--now', TIMER)
            except engine.ControlError:
                pass
            return root

    def automatic(self):
        if not self.selection():
            return
        with engine.lock(self.state):
            current = self.selection()
            if current.phase != 'active':
                return
            runtime_path(current.root)
            return command('/usr/bin/python3', '-I', '-B', str(self.bundle/'stable.py'),
                           '--root', str(current.root), 'automatic', timeout=840)


ERRORS = (SetupError, engine.ControlError, update.UpdateError, OSError, ValueError)


def main():
    options = argparse.ArgumentParser(description=__doc__)
    group = options.add_mutually_exclusive_group()
    group.add_argument('--check-updates', action='store_true', help='Run the daily update check if due')
    group.add_argument('--remove', action='store_true', help='Stop TubePocket and keep its private data and runtime')
    args = options.parse_args()
    os.umask(0o077)
    try:
        if os.geteuid() == 0:
            raise SetupError('Launch TubePocket as your regular desktop user.')
        installation = Installation()
        if args.check_updates:
            installation.automatic()
        elif args.remove:
            root = installation.remove()
            if root:
                print(f'TubePocket stopped. The installation and private data remain in {root}.')
            print('You can now remove the TubePocket package in your system software installer.')
        else:
            from assistant import run
            return run(installation)
    except ERRORS as exc:
        options.exit(1, f'TubePocket: {exc}\n')


if __name__ == '__main__':
    sys.modules['launcher'] = sys.modules[__name__]
    sys.exit(main())

#!/usr/bin/python3
"""Build, apply and roll back trusted local TubePocket development packages."""
import argparse
from dataclasses import asdict
import gzip
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

import engine


ROOT = Path(__file__).resolve().parent
CORE = ('VERSION', 'discovery.py', 'firefox_session.py', 'hls.py', 'library_index.py',
        'pocket.template.js', 'engine.py', 'pocket.py', 'update.py')
ART_FILES = ('icons/icon-48.png', 'poster-560.png', 'theme.ini')
THEME_ID = re.compile('[a-z][a-z0-9_-]{0,39}')


def resource(name):
    parts = name.split('/', 2)
    return (len(parts)==3 and parts[0]=='art' and THEME_ID.fullmatch(parts[1])
            and parts[2] in ART_FILES)


def runtime(root):
    # The deployment kit contains no unpacked art. Derive membership from
    # each tree or archive being examined, never from the installer itself.
    art = root/'art'
    names = list(CORE)
    if art.is_dir() and not art.is_symlink():
        for folder in sorted(art.iterdir()):
            if THEME_ID.fullmatch(folder.name) and not folder.is_symlink() and folder.is_dir():
                names.extend(f'art/{folder.name}/{file}' for file in ART_FILES
                             if os.path.lexists(folder/file))
    return tuple(names)


RUNTIME = runtime(ROOT)
SCRIPT = 'private/TubePocket.user.js'
TOOLS = ('engine.py', 'update.py')
ARCHIVE = 'TubePocket-dev.tar.gz'
BUILD = 'DEV_BUILD'
LIMIT = 32 * 1024 * 1024
MANIFEST = 'SHA256SUMS'


class UpdateError(Exception):
    pass


class BusyError(UpdateError):
    pass


def require(condition, message):
    if not condition:
        raise UpdateError(message)


def digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        result.update(block)
    return result.hexdigest()


def checksum(path):
    with path.open('rb') as stream:
        return digest(stream)


def manifest(files):
    return ''.join(f'{hashlib.sha256(files[name]).hexdigest()}  {name}\n'
                   for name in sorted(files.keys() - {MANIFEST})).encode()


def build(files):
    return hashlib.sha256(manifest(files)).hexdigest()[:8]


def package(root, output):
    program(root)
    files = {name: (root/name).read_bytes() for name in runtime(root)}
    files[MANIFEST] = manifest(files)
    with output.open('xb') as stream, tarfile.open(fileobj=stream, mode='w:gz') as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, BytesIO(data))
    read_package(output)
    print(f'Dev {build(files)} · SHA-256 {checksum(output)}')


def kit(root, destination):
    """Keep the deploy command outside the installation it replaces."""
    destination.mkdir(mode=0o700)
    package(root, destination/ARCHIVE)
    files = read_package(destination/ARCHIVE)
    for name in TOOLS:
        (destination/name).write_bytes(files[name])
    shutil.copyfile(root/'deploy.py', destination/'deploy.py')
    names = (ARCHIVE, *TOOLS, 'deploy.py')
    (destination/MANIFEST).write_text(''.join(f'{checksum(destination/name)}  {name}\n' for name in names))


def read_package(path, *, expected=None):
    # Bound expansion including headers. Never extract caller-controlled paths.
    require(path.is_file() and path.stat().st_size <= LIMIT, 'Invalid development package size')
    with path.open('rb') as stream:
        packed = stream.read(LIMIT + 1)
    require(len(packed) <= LIMIT, 'Development package too large')
    if expected is not None:
        require(hashlib.sha256(packed).hexdigest() == expected, 'Development archive checksum mismatch')
    with gzip.GzipFile(fileobj=BytesIO(packed)) as source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT, 'Development package too large')
    files = {}
    expected = set(CORE) | {MANIFEST}
    with tarfile.open(fileobj=BytesIO(data), mode='r:') as archive:
        for member in archive:
            require((member.name in expected or resource(member.name)) and member.name not in files and
                    member.type in (tarfile.REGTYPE, tarfile.AREGTYPE) and not member.sparse
                    and 0 < member.size <= LIMIT, 'Unexpected package member')
            files[member.name] = archive.extractfile(member).read()
    require(expected <= files.keys() and files[MANIFEST] == manifest(files), 'Package checksum mismatch')
    require(re.fullmatch(rb'[0-9]+\.[0-9]+\.[0-9]+', files['VERSION'].strip()), 'Invalid release version')
    for name in CORE:
        if name.endswith('.py'):
            compile(files[name], name, 'exec')
    return files


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_record(path, record):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        json.dump(record, output)
    sync(temp)
    os.replace(temp, path)
    sync(path.parent)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            'Expected ordinary unlinked program and private files')
    return info


def program(root):
    require(not (root/'art').is_symlink(), 'Linked artwork folder')
    names = list(runtime(root))
    present = [name for name in TOOLS if os.path.lexists(root/name)]
    require(len(present) in (0, len(TOOLS)), 'Incomplete updater files. Check the installation')
    if not present:
        names = [name for name in names if name not in TOOLS]
    if os.path.lexists(root/BUILD):
        names.append(BUILD)
    for name in names:
        path = root/name
        require(path.resolve() == path, 'Linked program paths are unsupported')
        regular(path)
    if not present:
        require(BUILD not in names and b'import engine' not in (root/'pocket.py').read_bytes(),
                'Missing required updater files')
    return names


def inventory(root):
    # Include empty directories and modes. A rollback replaces private/ as a unit.
    result = {}
    for name in program(root):
        path = root/name
        result[name] = [stat.S_IMODE(path.stat().st_mode), checksum(path)]

    def visit(path):
        info = path.lstat()
        name = str(path.relative_to(root))
        require(info.st_dev == root.stat().st_dev, 'Keep private files on the installation filesystem')
        if stat.S_ISDIR(info.st_mode):
            result[name + '/'] = [stat.S_IMODE(info.st_mode), None]
            for child in path.iterdir():
                visit(child)
        else:
            regular(path)
            result[name] = [stat.S_IMODE(info.st_mode), checksum(path)]

    visit(root/'private')
    require(SCRIPT in result and 'private/key' in result, 'Expected an existing paired installation')
    require(re.fullmatch(rb'[a-f0-9]{64}', (root/'private/key').read_bytes()), 'Invalid pairing key')
    return result


def check_space(directory, size):
    require(shutil.disk_usage(directory).free >= size + 1024 * 1024, 'Insufficient backup or staging space')


def verify_backup(directory, target=None):
    path = directory/'backup.zip'
    regular(path)
    regular(directory/'sha256')
    require(checksum(path) == (directory/'sha256').read_text(), 'Protected backup checksum mismatch')
    result = {}
    with zipfile.ZipFile(path) as archive:
        if target:
            check_space(target, sum(info.file_size for info in archive.infolist()))
        for info in archive.infolist():
            name = info.filename
            relative = Path(name)
            require(name not in result and not relative.is_absolute() and '..' not in relative.parts and
                    (name in CORE or resource(name) or name.startswith('private/')) and
                    name == str(relative) + ('/' if info.is_dir() else ''), 'Invalid backup member')
            mode = stat.S_IMODE(info.external_attr >> 16)
            if info.is_dir():
                if target:
                    (target/name).mkdir(mode=0o700, parents=True, exist_ok=True)
                result[name] = [mode, None]
                continue
            with archive.open(info) as source:
                if target:
                    dest = target/name
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with dest.open('xb') as output:
                        shutil.copyfileobj(source, output)
                    dest.chmod(mode)
                    sync(dest)
                    value = checksum(dest)
                else:
                    value = digest(source)
            result[name] = [mode, value]
    require(set(CORE) - result.keys() in (set(), set(TOOLS)) and
            SCRIPT in result and 'private/key' in result,
            'Incomplete protected backup')
    if target:
        for name in reversed(result):
            if name.endswith('/'):
                (target/name).chmod(result[name][0])
                sync(target/name)
        require(inventory(target) == result, 'Staged restore verification failed')
    return result


def protect(root, work, original, before):
    if os.path.lexists(original):
        require(not original.is_symlink(), 'Linked backup directory')
        verify_backup(original)
        return
    require(BUILD not in before, 'Missing original backup. Refusing to protect a development build')
    check_space(work, sum((root/name).stat().st_size + 256 for name in before))
    staging = work/'backup'
    staging.mkdir()
    path = staging/'backup.zip'
    with zipfile.ZipFile(path, 'x', strict_timestamps=False) as archive:
        for name in before:
            archive.write(root/name, name)
    path.chmod(0o400)
    sync(path)
    (staging/'sha256').write_text(checksum(path))
    sync(staging/'sha256')
    require(verify_backup(staging) == before, 'Original backup verification failed')
    sync(staging)
    staging.rename(original)
    sync(original.parent)


def prepare(root, staged, files, *, stable=False):
    names = files.keys() - {MANIFEST}
    for name in names:
        require((root/name).resolve()==root/name, 'Linked program paths are unsupported')
        path = staged/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[name])
        mode = (root/name).stat().st_mode if (root/name).exists() else 0o600
        path.chmod(mode & 0o777)
    if not stable:
        (staged/BUILD).write_text(build(files) + '\n')
    (staged/'private').mkdir(mode=0o700)
    shutil.copyfile(root/'private/key', staged/'private/key')
    # Use the incoming renderer and artwork, without exposing history or settings.
    result = subprocess.run(['/usr/bin/python3', '-B', 'pocket.py', 'prepare'], cwd=staged,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    require(not result.returncode, 'Development userscript preparation failed')
    key = (root/'private/key').read_bytes()
    require(key in (staged/SCRIPT).read_bytes() and (staged/'private/key').read_bytes() == key,
            'Development script pairing failed')
    require(all((staged/name).read_bytes() == files[name] for name in names),
            'Staged program verification failed')
    for name in (*program(staged), SCRIPT):
        sync(staged/name)


def check_activation(root, staged):
    # Exercise the incoming server with copies. A startup migration or a
    # broken helper must never change the live queue just to prove readiness.
    for name in ('limits.json', 'session.json', 'history.json', 'pending.json', 'review-draft.json'):
        source = root/'private'/name
        if source.exists():
            regular(source)
            shutil.copyfile(source, staged/'private'/name)
    history = staged/'private/history.json'
    if not history.exists():
        history.write_text('{}')
    version = (staged/'VERSION').read_text().strip()
    with subprocess.Popen(['/usr/bin/python3', '-E', '-s', '-B', 'pocket.py', 'probe'],
                          cwd=staged, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 30
            while process.poll() is None and time.monotonic() < deadline:
                reply = engine.request(staged)
                if reply is not None:
                    require(reply.get('pid') == process.pid and reply.get('version') == version and
                            reply.get('updateReadiness') == 'idle' and reply.get('sessionError') is False,
                            'Activation check failed. Check the saved queue and private settings')
                    engine.request(staged, 'stop')
                    require(process.wait(timeout=5) == 0, 'Activation check failed to drain')
                    return
                time.sleep(0.05)
            raise UpdateError('Activation failed. The new helper did not answer. Kept the previous runtime')
        finally:
            if process.poll() is None:
                process.kill()


def replace_file(source, destination):
    # Timestamp-based Python caches use whole seconds and byte count. Two
    # same-sized builds in one second must never share cached runtime code.
    if destination.suffix == '.py' and destination.exists():
        old, new = destination.stat(), source.stat()
        if old.st_size == new.st_size and int(old.st_mtime) == int(new.st_mtime):
            os.utime(source, (new.st_atime, int(old.st_mtime) + 1))
            sync(source)
    os.replace(source, destination)
    sync(destination.parent)


def ready(controller, *, discard_partials=False):
    state, reply = controller.inspect()
    if not reply:
        return state
    if 'updateReadiness' in reply:
        readiness = reply['updateReadiness']
        if readiness in ('idle', 'paused') or (discard_partials and readiness=='partials'):
            return state
        raise BusyError(reply.get('updateMessage') or 'Check the queue before updating')
    if any(reply.get(field) for field in ('active','held','waiting','failed','reviewing','sessionError')):
        raise BusyError('Finish retries, reviews and unsaved queue changes before updating. '
                        'This older helper requires a local stop for a paused queue. '
                        'Stopping loses partial downloads and retry tickets')
    return state


def apply_stable(root, archive, sha256, *, expected_identity=None, repair=False):
    """Only the packaged verifier or installer supplies the trusted digest."""
    files = read_package(archive, expected=sha256)
    with engine.lock(root):
        version = (root/'VERSION').read_text().strip()
        dev = (root/BUILD).read_text().strip() if (root/BUILD).exists() else ''
        if expected_identity is not None:
            require((version, dev)==expected_identity, 'Installation changed. Check for updates again')
        elif dev:
            raise UpdateError('Development build active. Choose Return to stable in Settings')
        floor = root/'.tubepocket'/'stable-floor'
        minimum = floor.read_text().strip() if dev and floor.exists() else '0.0.0' if dev else version
        target = files['VERSION'].decode().strip()
        require(tuple(map(int, target.split('.'))) >= tuple(map(int, minimum.split('.'))),
                'A newer stable version was already installed')
        controller = engine.Engine(root, engine.ADDRESS)
        ready(controller)
        require(not repair or (not dev and version==target), 'Repair requires a matching stable package')
        Update(root, controller).install(files, stable=True, repair=repair)


def show_script(root):
    print('Open this file and copy its entire contents into the existing Tampermonkey entry.')
    print(str(root/SCRIPT))
    print('Save the entry and reload open tabs.')


def deploy(root, directory, expected, *, check=False, recover=False, discard_partials=False):
    """Replace only the paired installation selected by the working directory."""
    controller = engine.Engine(root, engine.ADDRESS)
    with engine.lock(root):
        state_dir = root/'.tubepocket'
        if os.path.lexists(state_dir):
            engine.state_directory(root)
        pending = any(os.path.lexists(state_dir/name) for name in ('transaction.json', 'resume.json'))
        if recover:
            require(pending, 'No interrupted deployment')
            controller.units()
            Update(root, controller).recover()
            print('Recovery complete. Check the installed version.')
            show_script(root)
            return
        require(not pending, 'Interrupted deployment. Run the same deploy command with --recover')
        require(not os.path.lexists(state_dir/'work'), 'Unexpected update staging directory')
        files = read_package(directory/ARCHIVE, expected=expected)
        require(all(files[name] == (directory/name).read_bytes() for name in TOOLS),
                'Deployment tools do not match the build')
        require(root != directory and root not in directory.parents,
                'Keep the development kit outside the installation')
        require((root/'pocket.py').is_file() and (root/'private').is_dir() and
                not (root/'private').is_symlink(), 'Run from an existing paired TubePocket folder')
        names = program(root)
        regular(root/'private/key')
        regular(root/SCRIPT)
        key = (root/'private/key').read_bytes()
        require(re.fullmatch(rb'[a-f0-9]{64}', key) and
                b'const key = "' + key + b'";' in (root/SCRIPT).read_bytes(),
                'Installed script and pairing key do not match')
        original = state_dir/'original'
        if os.path.lexists(original):
            require(not original.is_symlink(), 'Linked backup directory')
            verify_backup(original)
        else:
            require(BUILD not in names, 'Missing original backup. Refusing to protect a development build')

        # Older helpers have no independent control channel. Let the registered
        # service drain naturally. Never use the browser listener to check it.
        if b'import engine' not in (root/'pocket.py').read_bytes() and controller.units().running:
            print('Waiting for the older service to go idle. Close TubePocket panels.', flush=True)
            for _ in range(45):
                time.sleep(2)
                if not controller.units().running:
                    break
            else:
                raise UpdateError('Older helper still active. Leave the installation intact and retry when idle')
        state = ready(controller, discard_partials=discard_partials)
        print(f'Existing installation {root} · {"systemd" if state.managed else "manual"} · Dev {build(files)}')
        if check:
            print('Preflight passed. No engine or installation changes.')
            return
        Update(root, controller).install(files, discard_partials=discard_partials)


class Update:
    def __init__(self, root, controller):
        self.root = root
        self.engine = controller
        self.state = engine.state_directory(root)
        self.original = self.state/'original'
        self.work = self.state/'work'
        self.transaction = self.state/'transaction.json'
        self.resume = self.state/'resume.json'

    def finish(self):
        record = json.loads(self.resume.read_text())
        state = engine.Startup(**record['startup'])
        if record['phase'] == 'applied' and record.get('stable'):
            # A listening socket alone cannot prove the installed service
            # starts. Wake it once and let its ordinary idle timer drain it.
            # A suspended installation stays suspended after the staged probe.
            desired = engine.Startup(state.managed, state.enabled, state.listening,
                                     state.running or state.listening)
            try:
                reply = self.engine.restore(desired)
                if desired.running:
                    expected = (self.root/'VERSION').read_text().strip()
                    require(reply and reply.get('version') == expected and reply.get('sessionError') is False,
                            'Installed helper could not confirm activation')
            except (engine.ControlError, OSError, subprocess.SubprocessError, ValueError, UpdateError):
                if not (self.work/'undo').is_dir():
                    raise
                # Recovery uses this same gate after an interrupted restart.
                # Journal reversal before touching any installed files.
                record['phase'] = 'switch'
                write_record(self.transaction, record)
                self.recover()
                raise UpdateError('Activation failed. Restored the previous runtime') from None
            # An interruption during cleanup must never try a partial undo.
            record['phase'] = 'verified'
            write_record(self.resume, record)
        elif record['phase'] == 'restored' and b'import engine' not in (self.root/'pocket.py').read_bytes():
            self.engine.restore(state, legacy=True)
        elif record['phase'] != 'verified':
            self.engine.restore(state)
        if self.work.exists():
            shutil.rmtree(self.work)
        if record['phase'] == 'restored' and self.original.exists():
            # Only retire the protected archive after an exact verified restore.
            self.original.rename(self.work)
            sync(self.state)
            shutil.rmtree(self.work)
        # Only retire empty directories after the undo copies are no
        # longer needed. Leave unrelated assets in place.
        for name in record.get('program', ()):
            if resource(name) and not (self.root/name).exists():
                folder = (self.root/name).parent
                while folder != self.root/'art' and folder.resolve()==folder:
                    try:
                        folder.rmdir()
                    except OSError:
                        break
                    folder = folder.parent
        self.resume.unlink()
        sync(self.state)

    def undo(self, record):
        before = record['before']
        undo = self.work/'undo'
        recovered = self.state/record['recovered']
        if record.get('privateUndo') and (undo/'private').exists():
            # A failed installed helper may already have migrated private data.
            # Retain its writes, then restore this transaction's exact snapshot.
            private = self.root/'private'
            if os.path.lexists(private):
                require(not os.path.lexists(recovered), 'Recovery folder already exists')
                private.rename(recovered)
                sync(self.state)
                sync(self.root)
            replace_file(undo/'private', private)
            sync(undo)
        if record['rollback'] and recovered.exists():
            private = self.root/'private'
            if private.exists():
                private.rename(self.work/'rejected')
            recovered.rename(private)
            sync(self.root)
        for name in (*record.get('program', runtime(self.root)), BUILD, SCRIPT):
            require(name in CORE or resource(name) or name in (BUILD, SCRIPT), 'Invalid recovery path')
            require((self.root/name).resolve()==self.root/name, 'Linked recovery path')
            if name not in before:
                (self.root/name).unlink(missing_ok=True)
            elif (undo/name).exists():
                replace_file(undo/name, self.root/name)
        require(inventory(self.root) == before, 'Undo incomplete. Keep the recovery folder intact')

    def recover(self):
        if self.transaction.exists():
            record = json.loads(self.transaction.read_text())
            require(re.fullmatch('recovered-[0-9a-f]{16}', record['recovered']), 'Invalid recovery record')
            if record['phase'] == 'switch':
                current, _ = self.engine.inspect()
                with self.engine.stopped(current, updating=True):
                    self.undo(record)
            replace_file(self.transaction, self.resume)
        require(self.resume.exists(), 'No interrupted update')
        self.finish()

    def switch(self, record, files):
        rollback = record['rollback']
        if record.get('repair'):
            # A missing mandatory file prevents inventory. Only fill holes in
            # this exact registered version, under the normal shutdown gate.
            # A crash leaves a repeatable repair and never overwrites a file.
            missing = [name for name in (*CORE, SCRIPT) if not os.path.lexists(self.root/name)]
            if missing:
                repair = self.work/'repair'
                repair.mkdir()
                prepare(self.root, repair, files, stable=True)
                for name in missing:
                    target = self.root/name
                    require(target.resolve()==target, 'Linked repair path')
                    os.link(repair/name, target)
                    (repair/name).unlink()
                    sync(target.parent)
        before = inventory(self.root)
        staged = self.work/'next'
        staged.mkdir()
        if rollback:
            require(not self.original.is_symlink(), 'Linked backup directory')
            expected = verify_backup(self.original, staged)
        else:
            check_space(self.work, sum(len(data) for data in files.values()))
            prepare(self.root, staged, files, stable=record["stable"])
            if record['stable']:
                check_activation(self.root, staged)
            protect(self.root, self.work, self.original, before)
            expected = {name:value for name,value in before.items() if name.startswith('private/')}
            for name, value in inventory(staged).items():
                if not name.startswith('private/') or name == SCRIPT:
                    expected[name] = value
            if BUILD not in before and not record['stable']:
                # Remember the trusted lower bound even if the local revision
                # has an unrelated (possibly lower) version number.
                floor = self.state/'stable-floor'
                with tempfile.NamedTemporaryFile(dir=self.state, delete=False) as f:
                    f.write((self.root/'VERSION').read_bytes())
                sync(Path(f.name))
                replace_file(Path(f.name), floor)

        # A stable service starts before the transaction commits. Its first
        # writes must be reversible independently of the first-install backup.
        undo = self.work/'undo'
        names = program(self.root)
        if record['stable']:
            record['privateUndo'] = True
            names.extend(name for name in before if name.startswith('private/'))
        elif not rollback:
            names.append(SCRIPT)
        check_space(self.work, sum((self.root/name).stat().st_size for name in names))
        for name in names:
            dest = undo/name
            if name.endswith('/'):
                dest.mkdir(parents=True, exist_ok=True)
                dest.chmod(before[name][0])
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.root/name, dest)
            sync(dest)
            require(checksum(dest) == before[name][1], 'Undo verification failed')
        if record.get('privateUndo'):
            require(inventory(undo) == before, 'Activation backup verification failed')
        for directory, _, _ in os.walk(undo, topdown=False):
            sync(directory)
        sync(self.work)
        require(inventory(self.root) == before, 'Installation changed during update')
        union = list(dict.fromkeys((*runtime(self.root), *runtime(staged))))
        for name in union:
            require((self.root/name).resolve()==self.root/name, 'Linked program paths are unsupported')
        record.update(phase='switch', before=before, program=union)
        write_record(self.transaction, record)
        for name in union:
            destination = self.root/name
            if name in expected:
                destination.parent.mkdir(parents=True, exist_ok=True)
                replace_file(staged/name, destination)
            elif name in before:
                # Retire only known program files. Never remove an entire
                # resource tree, which could contain unrelated user files.
                destination.unlink()
                sync(destination.parent)
        if rollback:
            (self.root/BUILD).unlink(missing_ok=True)
            (self.root/'private').rename(self.state/record['recovered'])
            sync(self.state)
            replace_file(staged/'private', self.root/'private')
        else:
            if record['stable']:
                (self.root/BUILD).unlink(missing_ok=True)
                sync(self.root)
            else:
                replace_file(staged/BUILD, self.root/BUILD)
            replace_file(staged/SCRIPT, self.root/SCRIPT)
        require(inventory(self.root) == expected, 'Installed files differ from staged files')
        if rollback:
            require(expected == verify_backup(self.original), 'Restored files differ from backup')
        record.update(phase='restored' if rollback else 'applied')
        write_record(self.transaction, record)

    def run(self, package_path=None):
        self.install(read_package(package_path) if package_path is not None else None)

    def install(self, files, *, stable=False, discard_partials=False, repair=False):
        require(not self.transaction.exists() and not self.resume.exists(),
                'Interrupted update. Run python3 update.py recover')
        if files is None:
            require(self.original.is_dir() and not self.original.is_symlink(), 'No protected original')
            verify_backup(self.original)
        require(not os.path.lexists(self.work), 'Unexpected update staging directory')
        state = ready(self.engine, discard_partials=discard_partials)
        record = dict(phase='preparing', stable=stable, repair=repair, rollback=files is None, startup=asdict(state),
                      recovered='recovered-' + secrets.token_hex(8))
        require(not os.path.lexists(self.state/record['recovered']), 'Recovery folder already exists')
        write_record(self.transaction, record)
        try:
            options = {'discard_partials': True} if discard_partials else {}
            with self.engine.stopped(state, updating=True, **options):
                self.work.mkdir()
                self.switch(record, files)
        except engine.UpdateDeferred as exc:
            # A review started after preflight. Keep the verified release for retry.
            self.recover()
            raise BusyError(str(exc)) from exc
        except Exception:
            self.recover()
            raise
        replace_file(self.transaction, self.resume)
        self.finish()
        if stable:
            return
        if files is None:
            print('Original restored. Newer private data saved in', self.state/record['recovered'])
        else:
            print(f"TubePocket {files['VERSION'].decode().strip()} · Dev {build(files)} applied")
            print('Original backup verified in', self.original)
        show_script(self.root)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('kit').add_argument('directory', type=Path)
    for action in ('package', 'apply'):
        commands.add_parser(action).add_argument('archive', type=Path)
    commands.add_parser('rollback')
    commands.add_parser('recover')
    args = parser.parse_args()
    if args.action == 'kit':
        return kit(ROOT, args.directory)
    if args.action == 'package':
        return package(ROOT, args.archive)
    with engine.lock(ROOT):
        operation = Update(ROOT, engine.Engine(ROOT, engine.ADDRESS))
        if args.action == 'recover':
            operation.recover()
            print('Recovery complete. Check the installed version.')
            show_script(ROOT)
        else:
            operation.run(getattr(args, 'archive', None))


if __name__ == '__main__':
    try:
        main()
    except (engine.ControlError, UpdateError, OSError, EOFError, ValueError, SyntaxError,
            tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        if isinstance(exc, (engine.ControlError, UpdateError)):
            print(exc, file=sys.stderr)
        else:
            print('Check package integrity, free space and local file permissions.', file=sys.stderr)
        if any((ROOT/'.tubepocket'/name).exists() for name in ('transaction.json', 'resume.json')):
            print('Recovery pending. Keep', ROOT/'.tubepocket', 'intact.', file=sys.stderr)
            print('Run the deployment kit with --recover from', ROOT, file=sys.stderr)
        sys.exit(1)

"""Linux engine lifecycle. Only the browser uses the activation socket."""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import stat
import struct
import subprocess
import time


ADDRESS = ('127.0.0.1', 38647)


class ControlError(Exception):
    pass


class UpdateDeferred(ControlError):
    """The helper explicitly refused shutdown because work became active."""


@contextmanager
def lock(path, *, gate=False, wait=False):
    flags = os.O_WRONLY | os.O_CREAT if gate else os.O_DIRECTORY
    fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + (10 if wait else 0)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ControlError('Engine still draining' if wait else
                                       'Another TubePocket operation is in progress') from None
                time.sleep(0.1)
        yield
    finally:
        os.close(fd)


def state_directory(root):
    path = root/'.tubepocket'
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ControlError('Expected an owner-only .tubepocket directory')
    return path


def control_address(root):
    # Linux abstract sockets disappear with the last descriptor, even on a crash.
    return b'\0tubepocket-' + hashlib.sha256(os.fsencode(root)).hexdigest().encode()


def peer(sock):
    pid, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        raise ControlError('Unexpected engine owner')
    return pid


def request(root, command='status'):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
        channel.settimeout(4)
        try:
            channel.connect(control_address(root))
        except ConnectionRefusedError:
            return None
        pid = peer(channel)
        channel.sendall(command.encode())
        reply = json.loads(channel.recv(4096))
        if 'error' in reply:
            if command in ('update', 'update-discard') and reply.get('updateReadiness') == 'busy':
                raise UpdateDeferred(reply['error'])
            raise ControlError(reply['error'])
        return dict(reply, pid=pid)


def serve(server, root):
    server.timeout = 0.25
    server.daemon_threads = False
    # Until the updater commits startup, accept only local control requests.
    # Rollback can then stop a failed migration without abandoning user work.
    resume = root/'.tubepocket/resume.json'
    record = json.loads(resume.read_text()) if resume.exists() else {}
    activating = record.get('phase')=='applied' and record.get('privateUndo')
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(control_address(root))
        listener.listen()
        while not server.queue.stopping:
            activating = activating and resume.exists()
            ready, _, _ = select.select([listener] if activating else [listener, server], [], [], server.timeout)
            if listener in ready:
                channel, _ = listener.accept()
                with channel:
                    channel.settimeout(1)
                    try:
                        peer(channel)
                        command = channel.recv(32)
                        if activating and command==b'update' and resume.with_name('transaction.json').exists():
                            server.queue.stopping = True
                            result = dict(note='Stopping uncommitted activation')
                        else:
                            result = server.queue.control(command)
                        channel.sendall(json.dumps(result).encode())
                    except (OSError, ControlError):
                        pass
            if activating:
                continue
            if server in ready and not server.queue.stopping:
                server.handle_request()
            server.queue.tick()


def unit_files(root, address):
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    if not config.is_absolute():
        raise ControlError('Use an absolute XDG_CONFIG_HOME or leave it unset')
    units = config/'systemd'/'user'
    script = str(root/'pocket.py')
    if not script.isprintable():
        raise ControlError('Use an installation folder without control characters')
    quoted = json.dumps(script, ensure_ascii=False).replace('%', '%%')
    return {
        units/'tubepocket.service': f"""[Unit]
Description=TubePocket helper

[Service]
ExecStart=:/usr/bin/python3 {quoted} activated
UMask=0077
""",
        units/'tubepocket.socket': f"""[Unit]
Description=TubePocket local listener

[Socket]
ListenStream={address[0]}:{address[1]}
Accept=no

[Install]
WantedBy=sockets.target
"""
    }


def systemctl(*args):
    try:
        result = subprocess.run(['/usr/bin/systemctl', '--user', *args], timeout=15,
                                capture_output=True, text=True)
    except (OSError, subprocess.TimeoutExpired):
        raise ControlError('Cannot verify the systemd user session') from None
    if result.returncode:
        raise ControlError(f'Check your systemd user session and TubePocket units ({args[0]} failed)')
    return result.stdout


@dataclass(frozen=True)
class Startup:
    managed: bool = False
    enabled: bool = False
    listening: bool = False
    running: bool = False


def port_free(address):
    # Never send the pairing key, or even a connection, to an unknown listener.
    try:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(address)
            probe.listen()
    except OSError:
        raise ControlError(f'Cannot reserve port {address[1]}. Check for another installation or process') from None


def supported_overrides(unit, paths):
    if paths == '':
        return True
    # Fedora supplies this shutdown policy for all services. Accept only
    # that vendor directive, never a user override or a changed command.
    if unit.suffix != '.service' or paths != '/usr/lib/systemd/user/service.d/10-timeout-abort.conf':
        return False
    path = Path(paths)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        return False
    settings = [line.strip() for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
    return settings == ['[Service]', 'TimeoutStopFailureMode=abort']


class Engine:
    def __init__(self, root, address):
        self.root = root
        self.address = address
        self.files = unit_files(root, address)

    def units(self):
        if not any(os.path.lexists(path) for path in self.files):
            return Startup()
        details = []
        for path, expected in self.files.items():
            if path.is_symlink() or not path.is_file() or path.read_bytes() != expected.encode():
                if path.suffix == '.service' and path.is_file() and not path.is_symlink():
                    for line in path.read_text().splitlines():
                        if line.startswith('ExecStart=:/usr/bin/python3 ') and line.endswith(' activated'):
                            script = line.removeprefix('ExecStart=:/usr/bin/python3 ').removesuffix(' activated')
                            raise ControlError(f'Conflicting unit {path}. Registered script {script}')
                raise ControlError(f'Conflicting unit {path}. Check which installation is registered')
            for _ in range(20):
                output = systemctl('show', path.name, '--all', '--property=FragmentPath,DropInPaths,'
                                   'NeedDaemonReload,ActiveState,LoadState,UnitFileState')
                info = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
                if info.get('ActiveState') not in ('activating', 'deactivating'):
                    break
                time.sleep(0.1)
            if (info.get('FragmentPath') != str(path) or not supported_overrides(path, info.get('DropInPaths')) or
                    info.get('NeedDaemonReload') != 'no' or info.get('LoadState') != 'loaded' or
                    info.get('ActiveState') not in ('active', 'inactive', 'failed')):
                raise ControlError(f'Cannot verify loaded {path.name}. Check the registered installation')
            details.append(info)
        service, listener = details
        if listener.get('UnitFileState') not in ('enabled', 'disabled'):
            raise ControlError('Unexpected TubePocket socket startup configuration')
        return Startup(True, listener['UnitFileState'] == 'enabled',
                       listener['ActiveState'] == 'active', service['ActiveState'] == 'active')

    def inspect(self):
        state = self.units()
        reply = request(self.root)
        if state.managed:
            if state.running != bool(reply) or (reply and not reply['onDemand']):
                raise ControlError('Cannot verify the registered engine. Check for an older or manual helper')
        elif reply and reply['onDemand']:
            raise ControlError('Cannot locate the running engine’s systemd units')
        if not state.listening and not reply:
            port_free(self.address)
        return Startup(state.managed, state.enabled, state.listening, bool(reply)), reply

    @contextmanager
    def stopped(self, previous, *, updating=False, discard_partials=False):
        # The lifetime lock is held through server_close and the last request.
        # Block fresh activations while the original process drains.
        directory = state_directory(self.root)
        with lock(directory/'gate', gate=True):
            if previous.running:
                command = 'update-discard' if discard_partials else 'update'
                request(self.root, command if updating else 'stop')
            with lock(directory, wait=True):
                if previous.managed:
                    for _ in range(30):
                        current = self.units()
                        if not current.running:
                            break
                        time.sleep(0.1)
                    if not current.managed or current.running:
                        raise ControlError('Cannot verify engine shutdown')
                    if current.enabled or current.listening:
                        systemctl('disable', '--now', 'tubepocket.socket')
                    if self.units() != Startup(managed=True):
                        raise ControlError('Socket shutdown or persistent disable failed')
                port_free(self.address)
                yield

    def restore(self, state, *, legacy=False):
        process = None
        if state.managed:
            current = self.units()
            if not current.managed:
                raise ControlError('TubePocket registration changed')
            if state.enabled != current.enabled:
                systemctl('enable' if state.enabled else 'disable', 'tubepocket.socket')
            if state.listening and not current.listening:
                systemctl('start', 'tubepocket.socket')
            if state.running and not current.running:
                systemctl('start', 'tubepocket.service')
        elif state.running and not request(self.root):
            port_free(self.address)
            process = subprocess.Popen(
                ['/usr/bin/python3', '-B', str(self.root/'pocket.py'), 'serve'],
                cwd=self.root, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if legacy:
            # An exact rollback can restore a helper predating the control socket.
            # Never send credentials or a stop request to a legacy listener.
            if state.managed:
                if self.units() != state:
                    raise ControlError('Check restored systemd service and socket')
            elif process:
                for _ in range(60):
                    if process.poll() is not None:
                        break
                    try:
                        with socket.create_connection(self.address, timeout=0.25):
                            if process.poll() is None:
                                return
                    except ConnectionRefusedError:
                        time.sleep(0.1)
                raise ControlError('Restored manual helper did not start')
            else:
                port_free(self.address)
            return
        if state.running:
            for _ in range(60):
                if request(self.root):
                    break
                time.sleep(0.1)
            else:
                raise ControlError('Engine did not become ready. Check the local port and private files')
        actual, reply = self.inspect()
        # A browser may legitimately activate a just-restored idle socket.
        if actual != state and not (state.listening and not state.running and
                                    actual == Startup(True, state.enabled, True, True)):
            raise ControlError('Could not verify the restored startup state')
        return reply


@contextmanager
def lifetime(root):
    directory = state_directory(root)
    with lock(directory):
        with lock(directory/'gate', gate=True):
            if (directory/'transaction.json').exists():
                raise ControlError('Update interrupted. Run python3 update.py recover')
        yield

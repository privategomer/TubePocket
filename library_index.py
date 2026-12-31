"""Private, disposable inspection results and progress for approved local folders."""
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time
import weakref


def mount_number(fd):
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as fields:
        for line in fields:
            if line.startswith('mnt_id:'):
                return line.split()[1]
    raise OSError('Cannot identify the open mount')


def nfs_mount(fd, path):
    """Resolve the actual open mount, including nested mounts and bind-mounted exports."""
    mount_id = mount_number(fd)
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as mounts:
        for line in mounts:
            before, _, after = line.rstrip('\n').partition(' - ')
            parts = before.split()
            if parts[0] != mount_id:
                continue
            fs, source, *_ = after.split()
            if fs not in ('nfs', 'nfs4'):
                return None
            def unescape(value):
                return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), value)
            mount_path = Path(unescape(parts[4]))
            try:
                relative = Path(path).relative_to(mount_path)
            except ValueError:
                break
            return dict(source=unescape(source), root=str(Path(unescape(parts[3])) / relative))
    raise OSError('Could not identify the open comparison mount')


def approved_device(root, info, mount):
    if info.st_ino != root['ino']:
        return False
    if 'nfs' in root:
        return root['nfs'] == mount
    return info.st_dev == root['dev']


def configured_export(path, mount, lines):
    """Require the most specific configured mount to match the complete live export."""
    candidates=[]
    folder=Path(path)
    for line in lines:
        fields=line.partition('#')[0].split()
        if len(fields)<3 or not fields[1].startswith('/'):
            continue
        source,point,kind=fields[:3]
        target=Path(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),point))
        if folder.is_relative_to(target):
            expected=dict(source=source,root=str(Path('/')/folder.relative_to(target)))
            candidates.append((len(target.parts),kind in ('nfs','nfs4') and mount==expected))
    if not candidates:
        return False
    deepest=max(depth for depth,_ in candidates)
    return [matches for depth,matches in candidates if depth==deepest]==[True]


def registered_nfs(path, mount, prefs):
    # A device number can rotate before the first upgraded run. Only trust a
    # system mapping that already existed when this installation was paired.
    if not prefs:
        return False
    try:
        before=min(prefs.stat().st_mtime_ns,prefs.with_name('key').stat().st_mtime_ns)
        with open('/etc/fstab',encoding='utf-8') as table:
            info=os.fstat(table.fileno())
            if info.st_uid or info.st_mode & 0o022 or info.st_ctime_ns>before:
                return False
            return configured_export(path,mount,table)
    except (OSError,UnicodeError):
        return False


class InspectionStore:
    """A fresh walk must validate scope, path, access and file stamp before each hit."""
    def __init__(self, path):
        self.lock = threading.Lock()
        self.path = path
        self.db = None
        self.error = False
        try:
            tool = os.stat('/usr/bin/ffprobe')
            self.tool = (tool.st_ino, tool.st_size, tool.st_mtime_ns)
        except OSError:
            self.tool = None

    def connect(self):
        if self.db is None:
            if self.path:
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
                try:
                    info = os.fstat(fd)
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                            or info.st_mode & 0o077 or info.st_nlink != 1):
                        raise PermissionError('Inspection cache must be a private regular file')
                finally:
                    os.close(fd)
            db = sqlite3.connect(self.path or ':memory:', isolation_level=None, check_same_thread=False)
            try:
                # Each successful inspection can be rebuilt from the original media.
                db.execute('PRAGMA synchronous = OFF')
                db.execute('CREATE TABLE IF NOT EXISTS inspections_v1 '
                           '(root BLOB, path BLOB, stamp TEXT, evidence TEXT, PRIMARY KEY(root,path))')
            except sqlite3.Error:
                db.close()
                raise
            weakref.finalize(self, db.close)
            self.db = db
        return self.db

    def address(self, root, filename, stamp):
        identity = root.get('nfs', root['dev'])
        return (os.fsencode(root['path']), os.fsencode(filename),
                json.dumps([self.tool, identity, root['ino'], *stamp[1:]]))

    def read(self, address):
        with self.lock:
            if self.error:
                return None
            try:
                row = self.connect().execute(
                    'SELECT evidence FROM inspections_v1 WHERE root=? AND path=? AND stamp=?', address).fetchone()
                if row:
                    return {tuple(key) for key in json.loads(row[0])}
            except (OSError, sqlite3.Error, ValueError, TypeError):
                self.error = True
            return None

    def write(self, address, keys, check):
        with self.lock:
            check()
            if self.error:
                return
            try:
                self.connect().execute('INSERT OR REPLACE INTO inspections_v1 VALUES (?,?,?,?)',
                                       (*address, json.dumps(list(keys))))
            except (OSError, sqlite3.Error):
                self.error = True

    def retain_roots(self, options):
        allowed = {os.fsencode(path) for path, flags in options.items() if flags.get('embedded')}
        with self.lock:
            if self.error:
                return
            try:
                if self.db is None and (not self.path or not self.path.exists()):
                    return
                db = self.connect()
                roots = db.execute('SELECT DISTINCT root FROM inspections_v1').fetchall()
                db.executemany('DELETE FROM inspections_v1 WHERE root=?',
                               ((root,) for root, in roots if root not in allowed))
            except (OSError, sqlite3.Error):
                self.error = True

    def prune(self, root, paths, revoked):
        with self.lock:
            if self.error or self.db is None or revoked.is_set():
                return
            try:
                root = os.fsencode(root)
                saved = self.db.execute('SELECT path FROM inspections_v1 WHERE root=?', (root,)).fetchall()
                self.db.executemany('DELETE FROM inspections_v1 WHERE root=? AND path=?',
                                    ((root, path) for path, in saved if path not in paths))
            except sqlite3.Error:
                self.error = True


class FolderPass:
    """A worker publishes a consistent snapshot while scanning independently of the request."""
    def __init__(self, revoked, remember):
        self.revoked = revoked
        self.remember = remember
        self.lock = threading.Lock()
        self.entries = self.eligible = self.inspected = self.cached = self.failed = 0
        self.failures = {}
        self.files = {}
        self.exact = {}
        self.watching = {}
        self.paths = set()
        self.activity = time.monotonic()
        self.finished = None
        self.checked_at = None
        self.reported = False
        self.task = None

    def is_set(self):
        return self.revoked.is_set()

    def failure(self, reason):
        with self.lock:
            self.failures[reason] = self.failures.get(reason, 0) + 1

    def inspected_file(self, status, cached=False):
        with self.lock:
            self.activity = time.monotonic()
            if status == 'checked':
                self.inspected += 1
                self.cached += int(cached)
            else:
                self.failed += 1
                reason = status.removeprefix('partial-')
                self.failures[reason] = self.failures.get(reason, 0) + 1

    def record(self, key, hit, limit):
        with self.lock:
            if isinstance(key, tuple) and key[0] == 'embedded-exact':
                self.exact.setdefault(key[1:3], []).append((key[3], hit))
            first = self.files.setdefault(key, hit)
            if first is hit:
                return
            if not isinstance(first, list):
                self.files[key] = [first, hit]
            elif len(first) < limit:
                first.append(hit)
            elif len(first) == limit:
                first.append(None)

    def has_quality_hits(self, ident, source):
        with self.lock:
            return (ident, source) in self.exact

    def quality_hits(self, ident, source):
        with self.lock:
            return sorted(self.exact.get((ident, source), ()), key=lambda pair: pair[0], reverse=True)

    def snapshot(self):
        with self.lock:
            # Only collisions contain mutable lists.
            return {key: list(value) if isinstance(value, list) else value for key, value in self.files.items()}

    def finish(self, now, checked_at):
        with self.lock:
            if self.finished is None:
                self.finished = now
                self.checked_at = checked_at

    def progress(self, root, state):
        with self.lock:
            failures = dict(self.failures)
            if state not in ('checked', 'indexing', 'incomplete') and not failures:
                failures[state.removeprefix('partial-')] = 1
            return dict(root=root, state=state, entries=self.entries, eligible=self.eligible,
                        inspected=self.inspected, cached=self.cached, failed=self.failed, failures=failures,
                        complete=state != 'indexing', checkedAt=self.checked_at if state != 'indexing' else None)

    def reset(self):
        # FolderChecks can retry an automount lookup. Discard evidence from its failed walk.
        with self.lock:
            self.files.clear()
            self.exact.clear()
            self.paths.clear()
            self.failures.clear()
            self.entries = self.eligible = self.inspected = self.cached = self.failed = 0

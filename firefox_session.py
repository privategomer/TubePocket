"""Read the current runtime checkpoint of one live Firefox profile on Linux."""

import configparser
import hashlib
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit


_MAGIC = b'mozLz40\0'
_MAX_CHECKPOINT_BYTES = 64 * 1024 * 1024
_OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FIREFOX = (b'firefox', b'firefox-bin', b'firefox-esr')


def _registered_profiles(home):
    config = Path(os.environ.get('XDG_CONFIG_HOME') or home/'.config') if home == Path.home() else home/'.config'
    roots = (
        config/'mozilla/firefox',
        home/'.mozilla/firefox',
        home/'snap/firefox/common/.mozilla/firefox',
        home/'.var/app/org.mozilla.firefox/.mozilla/firefox',
        home/'.var/app/org.mozilla.firefox/config/mozilla/firefox',
    )
    for root in roots:
        profiles = configparser.ConfigParser(interpolation=None)
        try:
            profiles.read(root/'profiles.ini', encoding='utf-8')
        except (ValueError, configparser.Error):
            continue
        for name in profiles.sections():
            if name.startswith('Profile') and profiles[name].get('Path'):
                yield root/profiles[name]['Path']


def _profile_argument(process):
    try:
        args = (process/'cmdline').read_bytes().split(b'\0')[1:]
        for index, argument in enumerate(args):
            option, equals, inline = argument.partition(b'=')
            if option.lower() not in (b'-profile', b'--profile'):
                continue
            if not equals and index + 1 >= len(args):
                return None
            value = inline if equals else args[index + 1]
            if not value:
                return None
            path = Path(os.fsdecode(value))
            return path if path.is_absolute() else (process/'cwd').readlink()/path
    except OSError:
        pass


def _file_id(info):
    return os.major(info.st_dev), os.minor(info.st_dev), info.st_ino


def _firefox_locks(proc):
    # The legacy Firefox symlink can outlive Firefox or carry a reused PID.
    # Use the kernel's record of who is currently holding the POSIX lock.
    try:
        with (proc/'locks').open(encoding='ascii') as locks:
            for line in locks:
                fields = line.split()
                if (len(fields) != 8 or fields[1:4] != ['POSIX', 'ADVISORY', 'WRITE']
                        or fields[6:] != ['0', 'EOF'] or not fields[4].isdecimal()):
                    continue
                process = proc/fields[4]
                try:
                    if process.stat().st_uid != os.getuid() or (process/'comm').read_bytes().strip() not in _FIREFOX:
                        continue
                    state = (process/'stat').read_bytes().rpartition(b') ')[2][:1]
                    if state and state not in (b'X', b'Z'):
                        major, minor, inode = fields[5].split(':')
                        yield (int(major, 16), int(minor, 16), int(inode)), process
                except (OSError, ValueError):
                    continue
    except (OSError, UnicodeError):
        pass


def _descriptor_profiles(locks):
    # New Firefox profile groups may not register each member in profiles.ini.
    for process in set(locks.values()):
        try:
            for descriptor in (process/'fd').iterdir():
                try:
                    if locks.get(_file_id(descriptor.stat())) != process:
                        continue
                    path = descriptor.readlink()
                    if path.is_absolute() and path.name == '.parentlock':
                        yield path.parent
                except OSError:
                    continue
        except OSError:
            continue


def _active_profiles(home, proc):
    locks = dict(_firefox_locks(proc))
    if not locks:
        return {}, False
    candidates = set(_registered_profiles(home))
    candidates.update(path for process in set(locks.values()) if (path := _profile_argument(process)))
    candidates.update(_descriptor_profiles(locks))
    active = {}
    owners = set()
    for path in candidates:
        try:
            profile = path.resolve(strict=True)
            info = (profile/'.parentlock').lstat()
            owner = locks.get(_file_id(info))
            if stat.S_ISREG(info.st_mode) and owner is not None:
                active[profile] = info
                owners.add(owner)
        except (OSError, RuntimeError):
            continue
    # A caller in an unrecognized second instance must not see the known instance's addresses.
    unresolved = bool(set(locks.values()) - owners)
    return active, unresolved


def _read_checkpoint(profile, lock):
    profile_fd = os.open(profile, _OPEN_DIRECTORY)
    try:
        current_lock = os.stat('.parentlock', dir_fd=profile_fd, follow_symlinks=False)
        if not os.path.samestat(current_lock, lock) or current_lock.st_mtime_ns != lock.st_mtime_ns:
            raise ValueError('Firefox profile lock changed')
        backups_fd = os.open('sessionstore-backups', _OPEN_DIRECTORY, dir_fd=profile_fd)
        try:
            # Firefox writes this path atomically. Older restore and backup files
            # can contain closed tabs or a checkpoint from a previous browser run.
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open('recovery.jsonlz4', flags, dir_fd=backups_fd)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_CHECKPOINT_BYTES
                        or info.st_mtime_ns < lock.st_mtime_ns):
                    raise ValueError('Firefox runtime checkpoint is unavailable')
                data = stream.read(info.st_size + 1)
                if len(data) != info.st_size:
                    raise ValueError('Firefox runtime checkpoint changed')
                return data
        finally:
            os.close(backups_fd)
    finally:
        os.close(profile_fd)


def _lz4_length(data, position, length):
    if length == 15:
        while True:
            extra = data[position]
            position += 1
            length += extra
            if extra != 255:
                break
    return length, position


def _decode_checkpoint(data):
    if not data.startswith(_MAGIC) or not 12 < len(data) <= _MAX_CHECKPOINT_BYTES:
        raise ValueError('Invalid Firefox checkpoint header')
    expected = int.from_bytes(data[8:12], 'little')
    if not 0 < expected <= _MAX_CHECKPOINT_BYTES:
        raise ValueError('Invalid Firefox checkpoint size')

    # Firefox prefixes a raw LZ4 block with its uncompressed size, not an LZ4 frame.
    position = 12
    output = bytearray()
    while position < len(data):
        token = data[position]
        literals, position = _lz4_length(data, position + 1, token >> 4)
        end = position + literals
        if end > len(data) or len(output) + literals > expected:
            raise ValueError('Invalid Firefox checkpoint literal length')
        output.extend(data[position:end])
        position = end
        if position == len(data):
            break
        distance = data[position] | data[position + 1] << 8
        match, position = _lz4_length(data, position + 2, token & 15)
        count = match + 4
        if not 0 < distance <= len(output) or len(output) + count > expected:
            raise ValueError('Invalid Firefox checkpoint match')
        pattern = output[-distance:][:count]
        copies, tail = divmod(count, len(pattern))
        output.extend(pattern * copies)
        output.extend(pattern[:tail])

    if len(output) != expected:
        raise ValueError('Incomplete Firefox checkpoint')
    state = json.loads(output)
    if not isinstance(state, dict) or not isinstance(state.get('windows'), list):
        raise ValueError('Invalid Firefox checkpoint windows')
    return state['windows']


def _normal_open(record):
    return (isinstance(record, dict) and not record.get('isPrivate')
            and not {'closedAt', 'closedId'}.intersection(record))


def _current_url(tab):
    if not _normal_open(tab):
        return None
    entries = tab.get('entries')
    if not isinstance(entries, list):
        return None
    # The index is one-based. Firefox uses the final entry when the index is absent.
    index = tab.get('index', len(entries))
    if type(index) is not int or not 1 <= index <= len(entries):
        return None
    entry = entries[index - 1]
    url = entry.get('url') if isinstance(entry, dict) else None
    if not isinstance(url, str) or '\\' in url or not url.isprintable() or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.port == 0):
            return None
    except ValueError:
        return None
    return url.partition('#')[0]


def collect(home, eligible, *, proc=Path('/proc')):
    """Return unique eligible HTTPS addresses from the latest normal-tab checkpoint."""
    active, unresolved = _active_profiles(home, proc)
    if not active:
        return dict(urls=[], status='no-active-profile', revision=None)
    if len(active) != 1 or unresolved:
        return dict(urls=[], status='ambiguous-profile', revision=None)
    profile, lock = next(iter(active.items()))
    try:
        windows = _decode_checkpoint(_read_checkpoint(profile, lock))
    except (OSError, ValueError, IndexError, RecursionError):
        return dict(urls=[], status='unavailable', revision=None)
    urls = {}
    for window in windows:
        if not _normal_open(window) or not isinstance(window.get('tabs'), list):
            continue
        for tab in window['tabs']:
            url = _current_url(tab)
            if url and url not in urls and eligible(url):
                urls[url] = None
    urls = list(urls)
    # Unrelated browsing changes should not affect the review revision.
    revision = hashlib.sha256(json.dumps(urls).encode()).hexdigest()
    return dict(urls=urls, status='ready', revision=revision)

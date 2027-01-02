#!/usr/bin/python3
"""Private TubePocket helper. Standard library, FFprobe and optional FFmpeg."""
from collections import deque
from concurrent.futures import Future, TimeoutError as FutureTimeout
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from functools import partial
import base64
import configparser
import datetime
from email.utils import parsedate_to_datetime
import errno
import fcntl
import gzip
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import ipaddress
import itertools
import json
import math
import os
from pathlib import Path
import re
import select
import secrets
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import urlsplit
import zlib
import hls
import discovery
from discovery import HOSTS
import firefox_session
import engine
import random
from library_index import FolderPass, InspectionStore, approved_device, mount_number, nfs_mount, registered_nfs
from hls import Problem, Denied, ReservationError

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / 'private'
LIBRARY = Path.home() / 'Downloads' / 'TubeArr'
ADDRESS = engine.ADDRESS
HOST = '%s:%d' % ADDRESS
MAX_BODY = 4_000_000
MAX_LOG_BYTES = 64 * 1024
IDLE_SECONDS = 60
# On-demand helpers may sleep before a long review expires. A new helper
# reopens each file and can reuse the inspection, never an old approval.
REVIEW_IDLE_GRACE_SECONDS = 600
try:
    VERSION = (ROOT/'VERSION').read_text().strip()
except OSError:
    sys.exit('Missing VERSION. Extract the full TubePocket folder before running the helper.')
if not re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+',VERSION):
    sys.exit(f'VERSION received {VERSION[:40]!r}. Use three numbers such as 1.0.0.')


BUILD = (ROOT/'DEV_BUILD').read_text().strip() if (ROOT/'DEV_BUILD').exists() else ''
if BUILD and not re.fullmatch('[a-f0-9]{8}', BUILD):
    sys.exit('Invalid development build identifier')
DISPLAY_VERSION = VERSION + (' · Dev ' + BUILD if BUILD else '')

TOKENS = ('title','id','author','uploader','published','date','uploaddate','quality','height',
          'playlist','site','headline','duration','tags','genre','language','views','likes','comments','categories')
PATTERN_PARTS = re.compile(r'(\{\?|\{[a-z]+(?:\|\|[a-z]+)*\}|[{}])')


THEME_ID = re.compile(r'[a-z][a-z0-9_-]{0,39}')


def theme_file(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Expected a regular theme file')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Theme file exceeds its size limit')
    return data


def theme_png(path, width, height):
    png = theme_file(path, 4 * 1024 * 1024)
    dimensions = width.to_bytes(4, 'big') + height.to_bytes(4, 'big')
    # Shipped art uses ordinary 8-bit RGB or RGBA PNGs. Check the image stream
    # before offering a selector whose icon or poster cannot be decoded.
    if not png.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' + dimensions) or png[24:29] not in (
            b'\x08\x02\0\0\0', b'\x08\x06\0\0\0'):
        raise ValueError('Unexpected theme PNG format or dimensions')
    offset = 8
    compressed = bytearray()
    image_ended = False
    while offset + 12 <= len(png):
        size = int.from_bytes(png[offset:offset+4], 'big')
        end = offset + 12 + size
        if end > len(png) or zlib.crc32(png[offset+4:end-4]) != int.from_bytes(png[end-4:end], 'big'):
            break
        kind = png[offset+4:offset+8]
        if kind == b'IDAT':
            if image_ended:
                break
            compressed.extend(png[offset+8:end-4])
        elif kind == b'IEND' and not size and end == len(png):
            row = 1 + width * (4 if png[25] == 6 else 3)
            decoder = zlib.decompressobj()
            pixels = decoder.decompress(compressed, row * height + 1)
            if decoder.eof and not decoder.unused_data and len(pixels) == row * height and max(pixels[::row]) <= 4:
                return png
            break
        elif (kind == b'IHDR' and offset == 8) or (kind == b'PLTE' and not compressed):
            pass
        elif kind[:1].islower():
            image_ended = bool(compressed)
        else:
            break
        offset = end
    raise ValueError('Invalid theme PNG')


def load_theme(folder):
    if folder.is_symlink() or (folder/'icons').is_symlink():
        raise ValueError('Theme directories must be local')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(theme_file(folder/'theme.ini', 4096).decode('utf-8'))
    if parser.sections() != ['theme'] or parser.defaults():
        raise ValueError('Expected one theme section')
    values = parser['theme']
    if set(values) - {'name', 'tagline', 'accent', 'downloadaccent', 'decorativetext'}:
        raise ValueError('Unexpected theme field')
    theme = {}
    for key, limit in (('name', 32), ('tagline', 90), ('decorativeText', 120)):
        value = values.get(key, '')
        if len(value) > limit or (value and not value.isprintable()) or (not value and key != 'decorativeText'):
            raise ValueError(f'Invalid theme {key}')
        if value:
            theme[key] = value
    for key in ('accent', 'downloadAccent'):
        value = values.get(key, '')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError(f'Invalid theme {key}')
        theme[key] = value
    theme['icon'] = base64.b64encode(theme_png(folder/'icons'/'icon-48.png', 48, 48)).decode('ascii')
    return theme, theme_png(folder/'poster-560.png', 560, 512)


THEME_ERRORS = (OSError, ValueError, configparser.Error, zlib.error)


def themes(root, *, local=False):
    art = root/'private/themes' if local else root/'art'
    if art.is_symlink() or local and (root/'private').is_symlink():
        return {}
    try:
        folders = sorted(art.iterdir(), key=lambda folder: (folder.name != 'professional', folder.name))
    except OSError:
        return {}
    available = {}
    for folder in folders:
        if not THEME_ID.fullmatch(folder.name):
            continue
        # A private drop-in cannot replace or shadow a packaged theme.
        if local and os.path.lexists(root/'art'/folder.name):
            continue
        with suppress(*THEME_ERRORS):
            theme, poster = load_theme(folder)
            if local:
                theme['posterRevision'] = hashlib.sha256(poster).hexdigest()
            available[folder.name] = theme
    return available


def artwork(name):
    if isinstance(name, str) and THEME_ID.fullmatch(name) and not (ROOT/'art').is_symlink():
        folder = ROOT/'art'/name
        if not os.path.lexists(folder):
            if (ROOT/'private').is_symlink() or (ROOT/'private/themes').is_symlink():
                raise Problem('Artwork requires a local theme directory')
            folder = ROOT/'private/themes'/name
        with suppress(*THEME_ERRORS):
            _, poster = load_theme(folder)
            return base64.b64encode(poster).decode('ascii')
    raise Problem(f'Artwork received {str(name)[:40]!r}. Choose an available theme under Tabs & appearance')


def parse_pattern(value):
    if not isinstance(value,str) or not 1 <= len(value) <= 180:
        raise ValueError('Enter 1 to 180 characters')
    if re.search(r'[\ud800-\udfff]',value):
        raise ValueError('Use complete Unicode characters')
    parts = current = []
    for part in filter(None,PATTERN_PARTS.split(value)):
        if part == '{?':
            if current is not parts:
                raise ValueError('Optional groups cannot be nested')
            current = []
        elif part == '}':
            if current is parts:
                raise ValueError('Unexpected closing brace')
            if not any(isinstance(item,tuple) for item in current):
                raise ValueError('An optional group needs at least one field')
            parts.append(current)
            current = parts
        elif part == '{':
            raise ValueError('Use a field like {title} or {author||site}')
        elif part.startswith('{'):
            keys = tuple(part[1:-1].split('||'))
            for key in keys:
                if key not in TOKENS:
                    raise ValueError(f'Unknown field {key}')
            current.append(keys)
        else:
            current.append(part)
    if current is not parts:
        raise ValueError('Close the optional group with a brace')
    if all(isinstance(item,str) for item in parts):
        raise ValueError('Include at least one field, such as {title}')
    return parts


def validate_pattern(value):
    try:
        parse_pattern(value)
    except ValueError as exc:
        raise Problem(f'Filename pattern received {str(value)[:180]!r}. {exc}. '
                      'Available fields are ' + ', '.join('{'+key+'}' for key in TOKENS)) from exc
    return value


def stem_for(job, measured, limit=None):
    info = job['info']
    height = measured['height']
    quality = job['height'] if job.get('hls') and job['height'] else height
    fields = dict(info, height=height, quality=f'{quality}p',
                  date=str(info.get('published') or '')[:10],
                  uploaddate=str(info.get('uploaded') or '')[:10])

    def formatted(key):
        value = fields.get(key)
        if isinstance(value,list):
            return ', '.join(text for part in value if (text:=str(part)).strip())
        return '' if value is None else str(value)

    def render(parts, optional=False):
        output = []
        for part in parts:
            if isinstance(part,str):
                output.append(part)
            elif isinstance(part,list):
                output.append(render(part,optional=True))
            else:
                text = next((text for key in part if (text:=formatted(key)).strip()),None)
                if text is None and optional:
                    return ''
                output.append('Unknown' if text is None else text)
        return ''.join(output)

    return safe_title(render(parse_pattern(job['pattern'])),limit)


SCAN_BOUNDS = {'scanDepth': (0, 24, 128), 'scanEntries': (1, 20000, 100000)}
COMPARISON_SCOPE = ('compareFolders', 'compareOptions', *SCAN_BOUNDS)
COMPARE_LIMIT = 8
COMPARE_SECONDS = 60
INDEX_FRESH_SECONDS = 300
CANDIDATES_PER_ROW = 8
CANDIDATE_RESPONSE_BYTES = 256 * 1024
CANDIDATE_TOKENS = 4096
UNVERIFIED_FOLDER = 'TubePocket Unverified'
DISCOVERY_ATTEMPTS = 2
DISCOVERY_SECONDS = 90
MISSING_DELAYS = (5,10,20,40)
MISSING_SECONDS = 300
SITE_DELAYS = (30,60,120,240)
# Leave room for the last 40 s probe and response before the panel timeout.
MANUAL_OPERATION_SECONDS = 120
MANUAL_REVIEW_SECONDS = 600
DIRECTORY_FLAGS = os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
FOLDER_SECONDS = 2
MOUNT_RETRY_SECONDS = .3
SIDECAR_LIMIT = 65536
COMPARE_OPTIONS = ('subfolders','metadata','embedded')
DETAIL_LIMITS = dict(site=255,id=128,title=500,author=500)


def folder_issue(exc):
    if isinstance(exc,TimeoutError):
        return 'timeout'
    if isinstance(exc,PermissionError) or exc.errno==errno.EROFS:
        return 'permission'
    if exc.errno in (errno.ENOENT,errno.ENOTDIR,errno.ENODEV):
        return 'missing'
    if exc.errno in (errno.ENETUNREACH,errno.EHOSTUNREACH,errno.ENETDOWN,errno.EHOSTDOWN,
                     errno.ENOTCONN,errno.ECONNREFUSED,errno.ECONNRESET):
        return 'network'
    if exc.errno==errno.ESTALE:
        return 'stale'
    return 'unavailable'


DOWNLOAD_FOLDER_SETTING = 'Settings → Folders & filenames → Download folder'
TAG_ROUTE_SETTING = 'Settings → Folders & filenames → Route downloads by tag'
REVIEW_LIMIT_SETTING = 'Settings → Video quality & review → Advanced → Maximum videos per review'
RESERVE_SPACE_SETTING = 'Settings → Queue & speed → Advanced → Reserve disk space before each download'
REFRESH_FOLDERS_SETTING = 'Settings → Duplicates & upgrades → Refresh'


def folder_problem(label, exc, setting):
    reason = dict(timeout='timed out',permission='access denied or read-only',network='network unavailable',
                  missing='not found or not mounted',stale='stale mount',unavailable='I/O error')
    return Problem(f'{label} {reason[folder_issue(exc)]}. Check the path and access under {setting}, then retry.')


class FolderChecks:
    """A stuck kernel call can outlast its caller. Bound workers and never join one on shutdown."""
    def __init__(self):
        self.lock = threading.Lock()
        self.running = {}

    def start(self,key,probe,*args,scope=None,seconds=FOLDER_SECONDS,share=True):
        with self.lock:
            if key in self.running:
                task = self.running[key]
                return task if share and task[2] is scope else None
            if len(self.running)>=COMPARE_LIMIT+1:
                return None
            task = (Future(),time.monotonic()+seconds,scope)
            self.running[key] = task

        def run():
            future,deadline,_ = task
            failure = None
            try:
                try:
                    result = probe(*args,deadline)
                except OSError as exc:
                    # A first lookup can trigger an automount before its directory is visible.
                    if folder_issue(exc) not in ('missing','network','stale') or time.monotonic()+MOUNT_RETRY_SECONDS>=deadline:
                        raise
                    time.sleep(MOUNT_RETRY_SECONDS)
                    if time.monotonic()>=deadline:
                        raise TimeoutError from None
                    result = probe(*args,deadline)
                if time.monotonic()>deadline:
                    raise TimeoutError
            except Exception as exc:
                failure = exc
            with self.lock:
                del self.running[key]
            if failure is None:
                future.set_result(result)
            else:
                future.set_exception(failure)
        try:
            threading.Thread(target=run,daemon=True).start()
        except RuntimeError:
            with self.lock:
                del self.running[key]
            return None
        return task

    @staticmethod
    def result(task):
        if task is None:
            raise TimeoutError
        future,deadline,_ = task
        try:
            return future.result(timeout=max(0,deadline-time.monotonic()))
        except FutureTimeout:
            # On Python 3.10 a future deadline raises a different exception from filesystem timeouts.
            raise TimeoutError from None


def checked_roots(roots):
    # Persist identity so a remounted or replaced path cannot silently expand consent.
    if not isinstance(roots,list) or len(roots)>COMPARE_LIMIT:
        raise Problem(f'compareFolders received {str(roots)[:80]!r}. Use a list of up to {COMPARE_LIMIT} folders')
    paths = set()
    for root in roots:
        if (not isinstance(root,dict) or set(root)-{'path','dev','ino','nfs'} or not {'path','dev','ino'}<=set(root)
                or not isinstance(root['path'],str) or not root['path'].startswith('/')
                or '\x00' in root['path'] or '..' in Path(root['path']).parts or root['path'] in paths
                or any(type(root[k]) is not int or root[k]<0 for k in ('dev','ino'))):
            raise Problem(f'compareFolders received {str(root)[:80]!r}. Use distinct absolute paths with device and inode')
        mount = root.get('nfs')
        if 'nfs' in root and (not isinstance(mount,dict) or set(mount)!={'source','root'}
                or any(not isinstance(value,str) or not value or len(value)>4096 for value in mount.values())
                or not mount['root'].startswith('/')):
            raise Problem('compareFolders has an invalid NFS source or mount-relative root. Reapprove this folder.')
        paths.add(root['path'])
    return roots


def comparison_root(path,deadline):
    if isinstance(path,str) and path.startswith(('/','~/')) and len(path)<=4096 and '..' not in Path(path).parts:
        try:
            folder = Path(path).expanduser()
            if folder==folder.resolve(strict=True):
                with os.scandir(folder):
                    info = folder.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) and os.access(folder,os.R_OK|os.X_OK):
                        fd = open_directory_chain(folder,lambda:None)
                        try:
                            if os.path.samestat(os.fstat(fd),info):
                                root = dict(path=str(folder),dev=info.st_dev,ino=info.st_ino)
                                mount = nfs_mount(fd,folder)
                                if mount:
                                    root['nfs'] = mount
                                return root
                        finally:
                            os.close(fd)
        except (ValueError,RuntimeError):
            pass
    raise Problem(f'compareFolders received {str(path)[:120]!r}. Choose a readable folder starting with / or ~/ without links or ..')


def name_key(stem):
    return unicodedata.normalize('NFC',stem).casefold()


def filename_words(text):
    return re.sub(r'[\W_]+',' ',name_key(text)).strip()


def title_filename_keys(info):
    # Keep filename hints separate from verified identities and quality.
    title = filename_words(info.get('title',''))
    if title.count(' ')<2:
        return
    author = filename_words(info.get('author',''))
    prefixes = (author+' ','') if author else ('',)
    for prefix in prefixes:
        yield ('words',prefix+title)
    # Older names may end mid-word. Require six complete title words, at
    # least 40 characters and two thirds of the title. Never cut a number
    # (part 1 vs part 12) or discard a whole suffix (a sequel or edition).
    minimum = max(40,(2*len(title)+2)//3)
    for end in range(len(title)-1,minimum-1,-1):
        if title.count(' ',0,end)<6:
            break
        if title[end-1].isalpha() and title[end].isalpha():
            for prefix in prefixes:
                yield ('words',prefix+title[:end])


def detail_keys(info):
    def field(key):
        value = info.get(key)
        if isinstance(value,str) and len(value)<=DETAIL_LIMITS[key]:
            return value.strip()
    site,ident = field('site'),field('id')
    title,author = field('title'),field('author')
    if site and ident:
        yield ('source',name_key(site),ident)
    if title and author:
        yield ('title',name_key(title),name_key(author))


def sidecar_keys(fd,name,size,check):
    # Only inspect a regular, adjacent sidecar for a nonempty video of the recorded size.
    info = os.stat(name,dir_fd=fd,follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=SIDECAR_LIMIT:
        return (),None
    check()
    file = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    try:
        if file_stamp(info)!=file_stamp(os.fstat(file)):
            return (),None
        check()
        try:
            doc = json.loads(os.read(file,SIDECAR_LIMIT))
            if (not isinstance(doc,dict) or not isinstance(doc.get('id'),str)
                    or not re.fullmatch('[a-zA-Z0-9]{1,64}',doc['id'])
                    or not datetime.datetime.fromisoformat(doc['savedUTC']).tzinfo
                    or (doc['selectedHeight'] is not None and type(doc['selectedHeight']) is not int)):
                return (),None
        except (KeyError,TypeError,ValueError,RecursionError,OverflowError):
            return (),None
        measured = doc.get('measured')
        if isinstance(measured,dict) and type(measured.get('bytes')) is int and measured['bytes']==size:
            if file_stamp(info)==file_stamp(os.stat(name,dir_fd=fd,follow_symlinks=False)):
                return tuple(detail_keys(doc)),file_stamp(info)
        return (),None
    finally:
        os.close(file)


# Descriptor protocol keeps the demuxer on the already opened local file.
EMBEDDED_PROBES = threading.BoundedSemaphore(2)
INDEX_RESPONSE_SECONDS = .12
PROBE_OUTPUT = 256 * 1024


def probe_embedded(file,check):
    argv = ['/usr/bin/ffprobe','-v','error','-nofind_stream_info','-max_alloc','16777216',
            '-protocol_whitelist','fd','-format_whitelist','mov,matroska,webm,avi',
            '-select_streams','V:0','-show_entries',
            'stream=width,height:format_tags=title,artist,'+STRUCTURED_TAG,
            '-of','json','fd:']
    deadline = time.monotonic()+1
    output = bytearray()
    check()
    with subprocess.Popen(argv,stdin=file,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as process:
        try:
            while True:
                check()
                remaining = deadline-time.monotonic()
                if remaining<=0:
                    raise TimeoutError
                if not select.select([process.stdout],[],[],min(.05,remaining))[0]:
                    continue
                chunk = os.read(process.stdout.fileno(),min(16384,PROBE_OUTPUT+1-len(output)))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output)>PROBE_OUTPUT:
                    raise ValueError
            if process.wait(timeout=max(0,deadline-time.monotonic())):
                raise ValueError
        finally:
            if process.poll() is None:
                process.kill()
    return embedded_keys(json.loads(output,object_pairs_hook=unique_fields))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError('Duplicate embedded field')
    return result


def invalid_tag_number(value):
    raise ValueError('Expected a finite JSON number')


def embedded_keys(doc):
    if not isinstance(doc,dict) or not isinstance(doc.get('format'),dict):
        raise ValueError
    tags = doc['format'].get('tags',{})
    if not isinstance(tags,dict):
        raise ValueError
    tags = unique_fields([(k.casefold(),v) for k,v in tags.items()])
    keys = {('embedded-title',*k[1:]) for k in detail_keys(dict(title=tags.get('title'),author=tags.get('artist')))}
    raw = tags.get(STRUCTURED_TAG)
    if raw is None:
        return keys
    if not isinstance(raw,str) or len(raw.encode())>128*1024:
        raise ValueError
    data = json.loads(raw,object_pairs_hook=unique_fields,parse_constant=invalid_tag_number)
    if not isinstance(data,dict) or type(data.get('version')) is not int or data['version']!=1:
        return keys
    ident,source = data.get('id'),data.get('sourceId')
    if isinstance(ident,str) and re.fullmatch('[a-zA-Z0-9]{1,64}',ident):
        keys.add(('embedded-id',ident))
    if isinstance(source,str) and re.fullmatch('src[0-9a-f]{61}',source):
        keys.add(('embedded-source',source))
    streams = doc.get('streams')
    stream = streams[0] if isinstance(streams,list) and len(streams)==1 and isinstance(streams[0],dict) else {}
    measured = save_measurements(data)
    quality = measured.get('verifiedQuality')
    selected = data.get('selectedHeight')
    if 'selectedHeight' not in data or (selected is not None and 'selectedHeight' not in measured):
        return keys
    if 'sourcePage' in data or 'originalPage' in data:
        validated = source_fields(data,ident)
        if (not validated.get('sourcePage') or validated.get('multiple')
                or ('originalPage' in data and not isinstance(data['originalPage'],str))):
            return keys
    if (quality and isinstance(ident,str) and isinstance(source,str)
            and data.get('multiple',False) is False and ('embedded-id',ident) in keys
            and ('embedded-source',source) in keys and type(stream.get('height')) is int
            and type(stream.get('width')) is int and stream['width']>0
            and (stream['width'],stream['height'])==(measured.get('measuredWidth'),measured.get('measuredHeight'))):
        keys.add(('embedded-exact',ident,source,quality))
    return keys


def file_stamp(info):
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


class EmbeddedCache:
    def __init__(self,path):
        self.store = InspectionStore(path)
        self.failures = {}
        self.lock = threading.Lock()

    def inspect(self,root,fd,name,directory,check,expected):
        check()
        if not stat.S_ISREG(expected.st_mode) or expected.st_dev!=root['dev'] or not expected.st_size:
            return 'partial-mount',(),False
        stamp = file_stamp(expected)
        relative = (directory/name).relative_to(root['path'])
        address = self.store.address(root,relative,stamp)
        file = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            if mount_number(file)!=mount_number(fd):
                return 'partial-mount',(),False
            def current():
                check()
                root_now = os.stat(root['path'],follow_symlinks=False)
                return ((root_now.st_dev,root_now.st_ino)==(root['dev'],root['ino'])
                        and os.path.samestat(os.stat(directory,follow_symlinks=False),os.fstat(fd))
                        and file_stamp(os.fstat(file))==stamp
                        and file_stamp(os.stat(name,dir_fd=fd,follow_symlinks=False))==stamp)
            if not current():
                return 'changed',(),False
            with self.lock:
                failed = self.failures.get(address)
                if failed and time.monotonic()<failed[0]:
                    return failed[1],(),False
                self.failures.pop(address,None)
            cached = self.store.read(address)
            if cached is not None:
                return ('checked',cached,True) if current() else ('changed',(),False)
            while not EMBEDDED_PROBES.acquire(timeout=.05):
                check()
            try:
                if not current():
                    return 'changed',(),False
                try:
                    keys = probe_embedded(file,check)
                    state = 'checked'
                except (TimeoutError,subprocess.TimeoutExpired):
                    state = 'partial-timeout'
                except (ValueError,RecursionError):
                    state = 'incomplete'
                except OSError as exc:
                    state = 'partial-'+folder_issue(exc)
            finally:
                EMBEDDED_PROBES.release()
            if not current():
                return 'changed',(),False
            if state!='checked':
                with self.lock:
                    if len(self.failures)>=1024:
                        self.failures.pop(next(iter(self.failures)))
                    self.failures[address] = (time.monotonic()+2,state)
                return state,(),False
            self.store.write(address,keys,check)
            return 'checked',keys,False
        finally:
            os.close(file)


@dataclass(frozen=True,slots=True)
class ComparisonDirectory:
    name: str
    identity: str
    parent: 'ComparisonDirectory | None'

    def location(self):
        # Share ancestry across the index. Build the absolute path only for reported hits.
        parts,identities = [],[]
        directory = self
        while directory is not None:
            parts.append(directory.name)
            identities.append(directory.identity)
            directory = directory.parent
        return Path(*reversed(parts)),tuple(reversed(identities))


@dataclass(frozen=True,slots=True)
class ComparisonFile:
    directory: ComparisonDirectory
    name: str
    stamp: tuple
    sidecar: tuple | None = None


@dataclass(slots=True)
class CandidateReview:
    index: int
    hit: ComparisonFile
    expires: float
    measured: dict | None = None


def open_directory_chain(path,check,identities=()):
    # Opening every component relative to its parent also rejects links above the approved root.
    parts = path.parts
    expected = dict(zip(range(len(parts)-len(identities),len(parts)),identities))
    fd = None
    try:
        for index,name in enumerate(parts):
            check()
            child = os.open(name,os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            if fd is not None:
                os.close(fd)
            fd = child
            if index in expected and folder_identity(os.fstat(fd))!=expected[index]:
                raise NotADirectoryError(errno.ENOTDIR,'Comparison folder changed')
        return fd
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise


def filesystem(fd,path):
    # Device numbers are local to one mount lifetime. Bind the export and
    # relative root without exposing server names in destination tokens.
    info = os.fstat(fd)
    mount = nfs_mount(fd,path)
    return info,mount,nfs_key(mount,info.st_ino) if mount else folder_identity(info)


def nfs_key(mount,inode):
    encoded = json.dumps(mount,sort_keys=True).encode()
    return f'nfs:{hashlib.sha256(encoded).hexdigest()}:{inode}'


def restore_mount(slot,roots):
    # A legacy device alone is insufficient. Require an approved mapping
    # from that device and resolve the exact relative path on its export.
    if not slot or 'savedMount' in slot or 'savedFolderId' not in slot:
        return
    device,inode = map(int,slot['savedFolderId'].split(':'))
    path = Path(slot['savedFolder'])
    matches = [r for r in roots if path.is_relative_to(r['path'])]
    if len(matches)==1:
        root, = matches
        if 'nfs' in root and root['dev']==device and (str(path)!=root['path'] or root['ino']==inode):
            mount = root['nfs']
            relative = path.relative_to(root['path'])
            slot['savedMount'] = nfs_key(dict(mount,root=str(Path(mount['root'])/relative)),inode)


def approved_root(root,fd,remember=None):
    info,mount,key = filesystem(fd,root['path'])
    if mount and 'nfs' not in root and remember and info.st_ino==root['ino']:
        remember(root,mount,info.st_dev)
    if not approved_device(root,info,mount):
        raise NotADirectoryError(errno.ENOTDIR,'Approved folder or export changed. Reconnect the original share.')
    return info,key


def on_device(stamp,device):
    return (device,*stamp[1:])


def current_hit(root,hit,check):
    # Translate the device only after reopening the approved export. Each
    # directory and the complete file stamp still have to match independently.
    path,folders = hit.directory.location()
    base = Path(root['path'])
    if not path.is_relative_to(base) or len(folders)!=1+len(path.relative_to(base).parts):
        raise NotADirectoryError(errno.ENOTDIR,'Comparison folder changed')
    fd = open_directory_chain(base,check)
    try:
        info,_ = approved_root(root,fd)
        number = mount_number(fd)
        directory = None
        for name,expected in zip((str(base),*path.relative_to(base).parts),folders):
            if directory:
                check()
                child = os.open(name,DIRECTORY_FLAGS,dir_fd=fd)
                os.close(fd)
                fd = child
            actual = os.fstat(fd)
            expected_id = f'{hit.stamp[0]}:{actual.st_ino}'
            if (expected!=expected_id or mount_number(fd)!=number or actual.st_dev!=info.st_dev
                    or 'nfs' not in root and hit.stamp[0]!=actual.st_dev):
                raise NotADirectoryError(errno.ENOTDIR,'Folder changed or nested mount found. Refresh matches.')
            directory = ComparisonDirectory(name,folder_identity(actual),directory)
        return replace(hit,directory=directory,stamp=on_device(hit.stamp,info.st_dev),
                       sidecar=on_device(hit.sidecar,info.st_dev) if hit.sidecar else None)
    finally:
        os.close(fd)


def scan_names(root,options,bounds,revoked,deadline,*,inspect=None):
    run = revoked if isinstance(revoked,FolderPass) else FolderPass(revoked,None)
    run.reset()
    visited = set()
    limits = set()
    state = 'checked'
    max_depth,remaining = bounds

    def check():
        if revoked.is_set() or time.monotonic()>=deadline:
            raise TimeoutError

    def record(key,hit):
        run.record(key,hit,CANDIDATES_PER_ROW)

    def walk(fd,depth,path,parent):
        nonlocal remaining,state
        info = os.fstat(fd)
        if UNVERIFIED_FOLDER in path.parts:
            return
        if info.st_dev!=root['dev'] or depth and mount_number(fd)!=number:
            run.failure('mount')
            state = 'partial-mount'
            return
        if info.st_ino in visited:
            return
        if depth>max_depth:
            limits.add('scanDepth')
            return
        visited.add(info.st_ino)
        directory = ComparisonDirectory(path.name if depth else str(path),folder_identity(info),parent)
        videos,sidecars = {},set()
        check()
        with os.scandir(fd) as entries:
            for entry in entries:
                check()
                if not remaining:
                    limits.add('scanEntries')
                    break
                remaining -= 1
                run.entries += 1
                run.activity = time.monotonic()
                if entry.name.startswith('.'):
                    continue
                try:
                    if options.get('subfolders') and entry.is_dir(follow_symlinks=False):
                        check()
                        child = os.open(entry.name,DIRECTORY_FLAGS,dir_fd=fd)
                        try:
                            walk(child,depth+1,path/entry.name,directory)
                        finally:
                            os.close(child)
                        continue
                    stem,ext = os.path.splitext(entry.name)
                    if options.get('metadata') and ext=='.json':
                        sidecars.add(stem)
                        continue
                    if (ext.lower() not in ('.mp4','.m4v','.webm','.mov','.mkv','.avi')
                            or stem.lower().endswith(('.tmp','.part','.partial','.crdownload'))
                            or not entry.is_file(follow_symlinks=False)):
                        continue
                    media = entry.stat(follow_symlinks=False)
                    if not stat.S_ISREG(media.st_mode) or not media.st_size:
                        continue
                    if media.st_dev!=root['dev']:
                        state = 'partial-mount'
                        run.failure('mount')
                        continue
                    run.eligible += 1
                    hit = ComparisonFile(directory,entry.name,file_stamp(media))
                    if inspect:
                        run.paths.add(os.fsencode((path/entry.name).relative_to(root['path'])))
                        try:
                            status,keys,cached = inspect(root,fd,entry.name,path,check,media)
                        except OSError as exc:
                            status,keys,cached = 'partial-'+folder_issue(exc),(),False
                        run.inspected_file(status,cached)
                        for key in keys:
                            record(key,hit)
                        if status!='checked':
                            state = status
                        continue
                    run.inspected += 1
                    key = name_key(stem)
                    record(key,hit)
                    numbered = re.sub(r' \([0-9]+\)$','',key)
                    if numbered!=key:
                        record(numbered,hit)
                    # Index once so each review looks up possible spellings
                    # without comparing every title with every library file.
                    record(('words',filename_words(numbered)),hit)
                    if options.get('metadata'):
                        # Two containers sharing a stem make ownership of one JSON ambiguous.
                        videos[stem] = None if stem in videos else hit
                except TimeoutError:
                    raise
                except OSError as exc:
                    state = 'partial-'+folder_issue(exc)
                    run.failure(folder_issue(exc))
        for stem in sidecars.intersection(videos):
            check()
            if videos[stem] is None:
                continue
            try:
                hit = videos[stem]
                keys,stamp = sidecar_keys(fd,stem+'.json',hit.stamp[2],check)
                if keys and file_stamp(os.stat(hit.name,dir_fd=fd,follow_symlinks=False))==hit.stamp:
                    hit = replace(hit,sidecar=stamp)
                    for key in keys:
                        record(key,hit)
            except TimeoutError:
                raise
            except OSError as exc:
                state = 'partial-'+folder_issue(exc)
                run.failure(folder_issue(exc))

    check()
    path = Path(root['path'])
    root_fd = open_directory_chain(path,check)
    try:
        fd = os.open('.',DIRECTORY_FLAGS,dir_fd=root_fd)
    finally:
        os.close(root_fd)
    try:
        try:
            live,_ = approved_root(root,fd,run.remember)
        except NotADirectoryError:
            return 'changed',{},[]
        number = mount_number(fd)
        root = dict(root,dev=live.st_dev)
        walk(fd,0,path,None)
        if not os.path.samestat(os.fstat(fd),os.stat(root['path'],follow_symlinks=False)):
            return 'changed',{},[]
    finally:
        os.close(fd)
    return ('incomplete' if limits and state=='checked' else state),run.snapshot(),sorted(limits)


def candidate_evidence(lookups):
    files = {}
    overflow = False
    for index,keys,reason,key,quality in lookups:
        match = keys.get(key)
        for hit in match if isinstance(match,list) else (match,) if match else ():
            if hit is None:
                overflow = True
                continue
            directory,_ = hit.directory.location()
            path = str(directory/hit.name)
            previous = files.get(path)
            if previous is None:
                if len(files)==CANDIDATES_PER_ROW:
                    overflow = True
                    continue
                try:
                    path.encode('utf-8')
                except UnicodeEncodeError:
                    overflow = True
                    continue
                previous = files[path] = [index,hit,[],None]
            if hit.stamp!=previous[1].stamp:
                continue
            if hit.sidecar and not previous[1].sidecar:
                previous[:2] = index,hit
            if reason not in previous[2]:
                previous[2].append(reason)
            if quality is not None:
                previous[3] = max(quality,previous[3] or 0)
    return files,overflow


def verified_candidate_parent(root,hit,deadline,*,read_media=False):
    def check():
        if time.monotonic()>=deadline:
            raise TimeoutError
    hit = current_hit(root,hit,check)
    path,identities = hit.directory.location()
    fd = open_directory_chain(path,check,identities)
    try:
        check()
        info = os.stat(hit.name,dir_fd=fd,follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or file_stamp(info)!=hit.stamp:
            raise FileNotFoundError(errno.ENOENT,'Candidate changed')
        if read_media:
            # A server can revoke read access without changing the cached file's metadata.
            file = os.open(hit.name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=fd)
            try:
                if mount_number(file)!=mount_number(fd) or file_stamp(os.fstat(file))!=hit.stamp:
                    raise FileNotFoundError(errno.ENOENT,'Candidate changed')
            finally:
                os.close(file)
        if hit.sidecar:
            sidecar = Path(hit.name).with_suffix('.json').name
            if file_stamp(os.stat(sidecar,dir_fd=fd,follow_symlinks=False))!=hit.sidecar:
                raise FileNotFoundError(errno.ENOENT,'Candidate evidence changed')
        if os.readlink(f'/proc/self/fd/{fd}')!=str(path):
            raise NotADirectoryError(errno.ENOTDIR,'Comparison folder changed')
        return str(path)
    finally:
        os.close(fd)


def settings(data):
    if not isinstance(data, dict):
        raise Problem('Expected an object of download limits')
    maximum=data.get('maxReview',250)
    if type(maximum) is not int or not 1<=maximum<=2**53-1:
        raise Problem(f'maxReview received {str(maximum)[:30]!r}. Use a positive whole number up to {2**53-1}')
    limits = dict(maxReview=maximum)
    integers = {'minimum': (1, None, 8640), 'parallel': (1, None, 6), 'kib': (0, None, 1048576),
                'reviewDelayMs': (250, 1000, 30000), 'hlsParallel': (1, 2, 10),
                'fileReviewMinutes': (10, 120, 1440), **SCAN_BOUNDS}
    for key,(low,default,high) in integers.items():
        value = data.get(key,default)
        if type(value) is not int or not low <= value <= high:
            raise Problem(f'{key} received {str(value)[:30]}. Use an integer from {low} to {high}')
        limits[key] = value
    if type(data.get('metadata')) is not bool:
        raise Problem('metadata must be true or false')
    for field in ('diagnostics','embedTags','rights','wide','preallocate','exportSource','showThumbnails',
                  'removeOlderCopies','keepUnverified','skipSavedPlaylistVideos'):
        value = data.get(field, field in ('removeOlderCopies','skipSavedPlaylistVideos'))
        if type(value) is not bool:
            raise Problem(f'{field} received {str(value)[:30]}. Use true or false')
        limits[field] = value
    retention = data.get('unverifiedMode','separate' if limits['keepUnverified'] else 'off')
    if retention not in ('off','separate','completed'):
        raise Problem(f'unverifiedMode received {str(retention)[:30]!r}. Use off, separate or completed')
    limits.update(unverifiedMode=retention,keepUnverified=retention!='off')
    mode = data.get('embeddingMode', ('keywords' if data['embedTags'] else 'off')
                    if 'embedTags' in data else 'detailed')
    if mode not in ('detailed','keywords','off'):
        raise Problem(f'embeddingMode received {str(mode)[:30]!r}. Use detailed, keywords or off')
    limits.update(embeddingMode=mode,embedTags=mode!='off')
    close = data.get('closePolicy','keep')
    if close not in ('keep','pause','finish'):
        raise Problem(f'closePolicy received {str(close)[:30]!r}. Use keep, pause or finish')
    limits['closePolicy'] = close
    dock = data.get('dock','float')
    if dock not in ('float','left','right'):
        raise Problem(f'dock received {str(dock)[:30]!r}. Use float, left or right')
    limits['dock'] = dock
    limit = data.get('nameLimit',0)
    if type(limit) is not int or limit not in (0,64,128,220):
        raise Problem(f'nameLimit received {str(limit)[:30]}. Use 0 (maximum), 64, 128 or 220 bytes')
    folder = data.get('folder','')
    if (not isinstance(folder, str) or len(folder)>4096 or re.search(r'[\x00-\x1f]',folder)
            or (folder and not folder.startswith(('/', '~/'))) or '..' in Path(folder).parts):
        raise Problem(f'folder received {str(folder)[:60]!r}. Use an absolute path, ~/folder or leave blank')
    temporary = data.get('temporaryFolder','')
    if (not isinstance(temporary,str) or len(temporary)>4096 or re.search(r'[\x00-\x1f]',temporary)
            or (temporary and not temporary.startswith(('/', '~/'))) or '..' in Path(temporary).parts):
        raise Problem(f'temporaryFolder received {str(temporary)[:60]!r}. Use an absolute path, ~/folder or leave blank')
    limits['temporaryFolder'] = temporary
    roots = checked_roots(data.get('compareFolders',[]))
    options = data.get('compareOptions',{})
    if (not isinstance(options,dict) or not set(options)<={r['path'] for r in roots}
            or any(not isinstance(v,dict) or not set(v)<=set(COMPARE_OPTIONS)
                   or any(type(flag) is not bool for flag in v.values()) for v in options.values())):
        raise Problem(f'compareOptions received {str(options)[:80]!r}. Use subfolders, metadata or embedded booleans for selected folders')
    return dict(limits, compareFolders=roots,compareOptions=options,
                tagRoutes=checked_routes(data.get('tagRoutes',[])),
                metadata=data['metadata'], pattern=validate_pattern(data.get('pattern', '{title}')),
                nameLimit=limit, folder=folder)


def updated_settings(previous, changes):
    combined = {**previous, **changes}
    # Older scripts echo the legacy boolean in submissions. An unchanged
    # echo must preserve Detailed, while an explicit settings edit migrates.
    if ('embeddingMode' not in changes and 'embedTags' in changes
            and (changes.get('op')!='submit' or changes.get('version') not in (2,3)
                 or changes['embedTags']!=previous['embedTags'])):
        combined.pop('embeddingMode',None)
    if ('unverifiedMode' not in changes and 'keepUnverified' in changes
            and changes['keepUnverified']!=previous['keepUnverified']):
        combined.pop('unverifiedMode',None)
    return settings(combined)


def safe_title(value, limit=None):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', '_', value)
    text = ' '.join(text.split()).strip('. ') or 'Video'
    if re.match(r'^(con|prn|aux|nul|com\d|lpt\d)(\.|$)', text, re.I):
        text = '_' + text
    # Keep trailing quality/ID tokens intact where possible.
    raw = text.encode()
    if limit is not None and len(raw) > limit:
        if limit < 8:
            raise Problem('Download folder cannot fit the filename and extension')
        tail = min(40, limit//4)
        return raw[:limit-tail-3].decode(errors='ignore') + '…' + raw[-tail:].decode(errors='ignore')
    return text


def system_folder(home, kind='DOWNLOAD'):
    fallback = home / ('Desktop' if kind=='DESKTOP' else 'Downloads')
    directory = Path(os.environ.get('XDG_CONFIG_HOME') or home/'.config') if home==Path.home() else home/'.config'
    try:
        for line in (directory/'user-dirs.dirs').read_text().splitlines():
            if line.startswith(f'XDG_{kind}_DIR='):
                value = json.loads(line.partition('=')[2])
                if value.startswith('$HOME/'):
                    return home / value[6:]
                if Path(value).is_absolute():
                    return Path(value)
    except (OSError, ValueError, AttributeError):
        pass
    return fallback


def firefox_running(proc=Path('/proc')):
    # Tab unload, background throttling and closing the last matching page are not browser exit.
    try:
        uid = os.getuid()
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
                if (entry/'comm').read_bytes().strip() in (b'firefox',b'firefox-bin',b'firefox-esr'):
                    state = (entry/'stat').read_bytes().rpartition(b') ')[2][:1]
                    if state and state not in (b'X',b'Z'):
                        return True
            except (FileNotFoundError, ProcessLookupError):
                continue
        return False
    except OSError:
        return None


def firefox_profile(home):
    profiles, defaults, active = set(), set(), set()
    for base in (home/'.config/mozilla/firefox', home/'.mozilla/firefox',
                 home/'snap/firefox/common/.mozilla/firefox', home/'.var/app/org.mozilla.firefox/.mozilla/firefox',
                 home/'.var/app/org.mozilla.firefox/config/mozilla/firefox'):
        ini = configparser.ConfigParser(interpolation=None)
        try:
            ini.read(base/'profiles.ini', encoding='utf8')
        except (ValueError,configparser.Error):
            continue
        for name in ini.sections():
            section = ini[name]
            if name.startswith('Install') and section.get('Default'):
                defaults.add(base/section['Default'])
            if name.startswith('Profile') and section.get('Path'):
                path = base/section['Path']
                if (path/'prefs.js').is_file():
                    profiles.add(path)
                    if (path/'lock').is_symlink():
                        active.add(path)
                    if section.get('Default')=='1':
                        defaults.add(path)
    candidates = active or (profiles & defaults) or profiles
    if len(candidates)==1:
        return candidates.pop()


def firefox_folder(home):
    profile = firefox_profile(home)
    if profile:
        # Read only the two download preferences. Never execute preferences as JavaScript.
        prefs = {}
        try:
            with (profile/'prefs.js').open(encoding='utf8') as f:
                for line in f:
                    m = re.fullmatch(r'user_pref\("browser\.download\.(folderList|dir)", (.+)\);',line.strip())
                    if m:
                        prefs[m[1]] = json.loads(m[2])
            mode = prefs.get('folderList',1)
            if mode==0:
                return system_folder(home,'DESKTOP'), 'Firefox desktop'
            if mode==1:
                return system_folder(home), 'Firefox downloads'
            if mode==2 and isinstance(prefs.get('dir'),str) and Path(prefs['dir']).is_absolute():
                return Path(prefs['dir']), 'Firefox custom folder'
        except (OSError,ValueError):
            pass
    return system_folder(home), 'Linux Downloads fallback'


def folder_identity(info):
    # Encode as text because device and inode numbers can exceed JavaScript's safe integers.
    return f'{info.st_dev}:{info.st_ino}'


def destination(path, source, deadline=None):
    setting = TAG_ROUTE_SETTING if source=='Tag route' else DOWNLOAD_FOLDER_SETTING
    try:
        # Keep the resolved path on each queued job, even if the preference later changes.
        try:
            path = path.resolve(strict=True)
            check = path
        except FileNotFoundError:
            if source in ('Custom folder','Firefox custom folder','Tag route') or path.is_symlink():
                raise
            check = path.parent.resolve(strict=True)
            path = check/path.name
        info = check.stat()
        if not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(errno.ENOTDIR,'Folder required')
        if not os.access(check,os.W_OK|os.X_OK):
            raise PermissionError(errno.EACCES,'Write access required')
        limit = os.pathconf(check, 'PC_NAME_MAX')
        if limit <= 0:
            raise Problem(f'Cannot determine the filename limit for this folder. Check the path under {setting}')
        key = None
        if path==check:
            fd = open_directory_chain(path,lambda:None)
            try:
                current,_,key = filesystem(fd,path)
                if not os.path.samestat(current,info):
                    raise Problem('Download folder changed during inspection. Check the folder and retry.')
            finally:
                os.close(fd)
        return dict(path=str(path),source=source,maxBytes=limit,folderId=key)
    except OSError as exc:
        if deadline is not None:
            raise
        raise folder_problem('Download folder', exc, setting) from None
    except (ValueError,RuntimeError):
        raise Problem(f'Check the path under {setting} and its permissions') from None


def route_problem(path, reason):
    return Problem(f'Tag destination {str(path)!r}: {reason}. Check the path, mount and permissions under {TAG_ROUTE_SETTING}, then retry.')


@dataclass(frozen=True,slots=True)
class RouteFolder:
    path: Path
    ancestors: tuple
    max_bytes: int
    folder_id: str | None

    @property
    def missing(self):
        return len(self.path.parts)-len(self.ancestors)

    def location(self):
        return dict(path=str(self.path),source='Tag route',maxBytes=self.max_bytes,folderId=self.folder_id)

    def preview(self):
        return dict(self.location(),missing=self.missing)

    def accepts(self, current):
        if not self.missing:
            return self==current
        # A concurrent approval may have made some or all of the missing
        # suffix. It cannot change the reviewed prefix or cross to a new mount.
        return (self.path==current.path and self.max_bytes==current.max_bytes
                and self.ancestors==current.ancestors[:len(self.ancestors)]
                and all(mount==self.ancestors[-1][1] for _,mount in current.ancestors[len(self.ancestors):]))


def missing_route_mount(path, ancestors):
    try:
        lines = Path('/etc/fstab').read_text(encoding='utf-8',errors='surrogateescape').splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        fields = line.partition('#')[0].split()
        if len(fields)<3 or not fields[1].startswith('/'):
            continue
        mount = Path(re.sub(r'\\([0-7]{3})',lambda match: chr(int(match[1],8)),fields[1]))
        index = len(mount.parts)-1
        if index and path.is_relative_to(mount) and (
                index>=len(ancestors) or ancestors[index][1]==ancestors[index-1][1]):
            return mount


def walk_route(path, deadline, *, expected=None, approve=None):
    fd = None
    ancestors = []
    try:
        for index,name in enumerate(path.parts):
            if time.monotonic()>=deadline:
                raise TimeoutError
            try:
                child = os.open(name,os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            except FileNotFoundError:
                if expected is not None and index<len(expected.ancestors):
                    raise route_problem(path,'a reviewed parent is missing')
                parent = Path(*path.parts[:index])
                if not os.access('.',os.W_OK|os.X_OK,dir_fd=fd):
                    raise route_problem(parent,'write and search permission required')
                mountpoint = missing_route_mount(path,ancestors)
                if mountpoint:
                    raise route_problem(mountpoint,'the configured filesystem is not mounted')
                if approve is None:
                    break
                approve()
                # Recheck the name after approval before using the pinned parent descriptor.
                # A renamed parent must not redirect creation into a replacement.
                live = open_directory_chain(parent,lambda:None)
                try:
                    if (not os.path.samestat(os.fstat(fd),os.fstat(live))
                            or mount_number(fd)!=mount_number(live)):
                        raise route_problem(parent,'the parent changed during creation')
                finally:
                    os.close(live)
                # The filesystem check may have blocked while settings changed.
                approve()
                if time.monotonic()>=deadline:
                    raise TimeoutError
                try:
                    os.mkdir(name,dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(name,os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            if fd is not None:
                os.close(fd)
            fd = child
            info,mount = os.fstat(fd),mount_number(fd)
            identity = (folder_identity(info),mount)
            if expected is not None:
                matches = (identity==expected.ancestors[index] if index<len(expected.ancestors)
                           else mount==expected.ancestors[-1][1])
                if not matches:
                    raise route_problem(path,'a reviewed folder or mount changed')
            ancestors.append(identity)
        missing = path.parts[len(ancestors):]
        if not missing and not os.access('.',os.W_OK|os.X_OK,dir_fd=fd):
            raise route_problem(path,'write and search permission required')
        limit = os.fpathconf(fd,'PC_NAME_MAX')
        if limit<=0 or any(len(os.fsencode(name))>limit for name in missing):
            raise route_problem(path,'a folder name exceeds the filesystem limit or the limit is unavailable')
        folder_id = filesystem(fd,path)[2] if not missing else None
        return RouteFolder(path,tuple(ancestors),limit,folder_id)
    finally:
        if fd is not None:
            os.close(fd)


def inspect_route(target, deadline):
    try:
        path = target.resolve(strict=True)
    except FileNotFoundError:
        # The descriptor walk rejects links in a path that needs creation,
        # including dangling links. Existing aliases still resolve normally.
        path = target
    except RuntimeError:
        raise route_problem(target,'a symbolic link could not be resolved') from None
    return walk_route(path,deadline)


def check_relative_route(route, base):
    root = Path(base['path'])
    if route.path==root or not route.path.is_relative_to(root):
        raise route_problem(route.path,f'use a subfolder of {root} or approve an absolute route')
    index = len(root.parts)-1
    identity = base['folderId']
    if not identity or index>=len(route.ancestors):
        raise route_problem(root,'the download folder must exist for a relative route')
    root_id,mount = route.ancestors[index]
    if identity.startswith('nfs:'):
        fd = open_directory_chain(root,lambda:None,(root_id,))
        try:
            if filesystem(fd,root)[2]!=identity or mount_number(fd)!=mount:
                raise route_problem(root,'the download folder changed')
        finally:
            os.close(fd)
    elif root_id!=identity:
        raise route_problem(root,'the download folder changed')
    if any(number!=mount for _,number in route.ancestors[index+1:]):
        raise route_problem(route.path,'a relative route crosses a mount; use the absolute path to that mount')


def create_route(expected, approve, deadline):
    current = walk_route(expected.path,deadline,expected=expected,approve=approve)
    # Reopen the completed path to detect a parent that was replaced while a
    # child descriptor was held, before assigning the identity to a job.
    live = walk_route(expected.path,deadline)
    if current!=live or not expected.accepts(live):
        raise route_problem(expected.path,'a reviewed folder or mount changed during creation')
    return live


def temporary_storage(config,deadline=None):
    override = config['temporaryFolder']
    env = os.environ.get('TMPDIR')
    source = 'Settings' if override else 'TMPDIR' if env else 'Linux default'
    value = override or env or '/var/tmp'
    result = dict(path=value,source=source)
    try:
        path = Path(value).expanduser() if override else Path(value)
        if not path.is_absolute():
            raise ValueError
        path = path.resolve(strict=True)
        result['path'] = str(path)
        if not path.is_dir() or not os.access(path,os.W_OK|os.X_OK):
            raise PermissionError
        result['availableBytes'] = free_bytes(path)
    except (OSError,RuntimeError,ValueError):
        result['error'] = (f'Temporary processing folder unavailable ({source} · {value}). '
                           'Choose an existing writable absolute path in Settings → Folders & filenames.')
    return result


def free_bytes(path):
    disk = os.fstatvfs(path) if isinstance(path,int) else os.statvfs(path)
    return disk.f_bavail * disk.f_frsize


def require_space(path,required):
    if free_bytes(path)<required:
        raise ReservationError('Not enough disk space. Free space in the '+(
            'destination folder' if isinstance(path,int) else 'temporary processing folder'))


STAGE_FILES = {'video','track0','track1','tagged','unverified.mp4','candidate'}
STAGE_PREFIX = f'.tubepocket-{os.getuid()}-'
STAGE_MARKER = '.processing-v1'


def remove_stage(path,fd):
    # A path prefix is not deletion authority. Never descend into directories
    # or follow links, even inside our own locked, marked working directory.
    if not os.path.samestat(path.lstat(),os.fstat(fd)):
        return
    names = set(os.listdir(fd))
    extra = names-STAGE_FILES-{STAGE_MARKER}
    if STAGE_MARKER not in names or any(not re.fullmatch('audio-[a-z0-9_]{8}',n) for n in extra):
        return
    if any(not stat.S_ISREG(os.stat(n,dir_fd=fd,follow_symlinks=False).st_mode) for n in names):
        return
    for name in names-{STAGE_MARKER}:
        os.unlink(name,dir_fd=fd)
    os.unlink(STAGE_MARKER,dir_fd=fd)
    path.rmdir()


def clean_abandoned(root):
    for path in root.glob(STAGE_PREFIX+'????????'):
        try:
            fd = os.open(path,DIRECTORY_FLAGS)
            try:
                info = os.fstat(fd)
                if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
                    continue
                # A creator locks the directory before writing its marker. A
                # concurrent scan must not win that lock just after mkdir.
                # remove_stage rechecks the marker and contents under the lock.
                if not stat.S_ISREG(os.stat(STAGE_MARKER,dir_fd=fd,follow_symlinks=False).st_mode):
                    continue
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                remove_stage(path,fd)
            finally:
                os.close(fd)
        except OSError:
            # Live stages hold an exclusive lock across retry attempts.
            continue


class ProcessingDirectory:
    def __init__(self,root):
        self.fd = None
        self.name = tempfile.mkdtemp(prefix=STAGE_PREFIX,dir=root)
        try:
            self.fd = os.open(self.name,DIRECTORY_FLAGS)
            info = os.fstat(self.fd)
            if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
                raise PermissionError('Temporary directory is not private')
            # A default POSIX ACL overrides the helper umask on new files.
            # A same-mount link would carry that access into the library.
            if 'system.posix_acl_default' in os.listxattr(self.fd):
                os.removexattr(self.fd,'system.posix_acl_default')
            fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            os.close(os.open(STAGE_MARKER,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600,dir_fd=self.fd))
        except OSError:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            with suppress(OSError):
                os.rmdir(self.name)
            raise

    def cleanup(self):
        if self.fd is not None:
            try:
                remove_stage(Path(self.name),self.fd)
            finally:
                os.close(self.fd)
                self.fd = None

    def __del__(self):
        with suppress(OSError):
            self.cleanup()


def staging_folder(root):
    try:
        require_space(root,1)
        return ProcessingDirectory(root)
    except OSError as exc:
        if exc.errno in SPACE_ERRORS:
            raise
        raise Problem(f'Cannot create private temporary processing folder in {root}. Check Settings and permissions.') from None


WEB_ID = re.compile(r'web[0-9a-f]{61}')


def source_address(value):
    """Accept a whole browser-normalized page address or omit the locator."""
    if (not isinstance(value,str) or len(value)>2048 or not value.isascii()
            or re.search(r'[\s\x00-\x1f\x7f\\#]',value)):
        return None
    try:
        url = urlsplit(value)
        loopback = url.scheme=='http' and url.hostname in ('127.0.0.1','localhost')
        if (not loopback and (url.scheme!='https' or not hls.DOMAIN.fullmatch(url.netloc)
                or url.netloc.endswith(('.local','.localhost','.internal','.home.arpa')))):
            return None
        if loopback and not re.fullmatch(r'(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?',url.netloc):
            return None
        url.port  # Reject an out-of-range port before persisting a loopback address.
        if not value.startswith(url.scheme+'://') or not url.path.startswith('/'):
            return None
        path = url.path
    except ValueError:
        return None
    # Only the public provider ID may qualify a retained player URL.
    if url.scheme=='https' and discovery.provider(url.hostname)==HOSTS['ph'] and url.path=='/view_video.php':
        return url if re.fullmatch('viewkey=[a-zA-Z0-9]{4,32}',url.query) else None
    if (url.scheme=='https' and discovery.provider(url.hostname)==HOSTS['xh']
            and '?' not in value and re.fullmatch(
                r'/videos/(?:[a-zA-Z0-9]{1,24}-){3,}(?:xh[a-zA-Z0-9]{4,16}|[0-9]{4,16})/?',path)
            and not re.search(r'/(?:token|auth|session|signed|signature|password|bearer|apikey|secret)-',path,re.I)):
        return url
    # Only a recognizable public title after the numeric or dotted ID may
    # exceed the opaque path limit. Keep the ordinary query and secret checks.
    if (url.scheme=='https' and discovery.provider(url.hostname)==HOSTS['xv']
            and '?' not in value and re.fullmatch(
                r'/video(?:\.[A-Za-z0-9]{1,32}|[0-9]{1,16})/(?:[A-Za-z0-9]{1,24}[_-]{1,3}){3,}[A-Za-z0-9]{1,24}/?',path)
            and not re.search(r'/(?:token|auth|session|signed|signature|password|bearer|apikey|secret)[_-]',path,re.I)):
        return url
    # Literal plus is valid in video slugs and must survive source retention.
    if (not re.fullmatch(r'[A-Za-z0-9/_~.+-]+',path)
            or any(part in ('.','..') for part in path.split('/'))
            or re.search(r'(?:^|/)(?:[A-Za-z0-9_-]{40,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)(?:/|$)',path)
            or re.search(r'\.(?:mp4|m4v|webm|m3u8|mpd|ts|m4s|mov|mkv|aac|mp3|key)(?:[/\.]|$)',path,re.I)
            or re.search(r'(?:^|/)(?:token|auth|session|signed|signature|password|bearer|apikey|secret)(?:[/_.-]|$)',path,re.I)):
        return None
    # Opaque and unknown parameters can carry credentials even on HTML routes.
    # Never strip one to manufacture a different source. Keep accepted order.
    if '?' in value:
        names = set()
        for pair in url.query.split('&'):
            name,sep,part = pair.partition('=')
            if (not sep or name in names or
                    not ((name in ('id','v','video','video_id','page','part','chapter','episode','season')
                          and re.fullmatch(r'[0-9]{1,16}',part)) or
                         (name=='lang' and re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z]{2,4})?',part)))):
                return None
            names.add(name)
    return url


def legacy_source_id(url):
    if discovery.provider(url.hostname)==HOSTS['sb']:
        match = (re.match(r'^/([a-z0-9]+)/(?:video|play|embed)(?:/|$)',url.path,re.I)
                 or re.match(r'^/[a-z0-9]+-([a-z0-9]+)/playlist/',url.path,re.I))
        if match:
            return match[1]


def source_fields(info,video_id,discriminators=()):
    result = {'multiple':True} if info.get('multiple') is True else {}
    if info.get('sourceWithheld') is True:
        result['sourceWithheld'] = True
    blocked = dict(result,sourceWithheld=True,multiple=True) if any(
        k in info for k in ('sourcePage','sourceId','originalPage','sourceWithheld')) else result
    if info.get('id')!=video_id:
        return blocked
    page = info.get('sourcePage')
    digest = info.get('sourceId')
    if page is None and isinstance(video_id,str) and WEB_ID.fullmatch(video_id) and digest=='src'+video_id[3:]:
        return dict(result,sourceId=digest,multiple=True,sourceWithheld=True)
    if not isinstance(page,str) or len(page)>8192 or not page.isascii() or not page.isprintable() or '#' in page:
        return blocked
    try:
        url = urlsplit(page)
        if url.scheme not in ('https','http') or not url.hostname or (info.get('site') and info['site']!=url.hostname):
            return blocked
    except ValueError:
        return blocked
    identity = 'src'+hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
    if digest!=identity:
        return blocked
    def web_id(suffix):
        return 'web'+hashlib.sha256((page+'\n'+suffix).encode()).hexdigest()[:61]
    short = legacy_source_id(url)
    if video_id!=short and not any(video_id==web_id(s) for s in ('','hls',*discriminators)):
        return blocked
    if source_address(page) is None or result.get('sourceWithheld'):
        result.update(sourceWithheld=True,multiple=True)
        if video_id=='web'+identity[3:]:
            result['sourceId'] = identity
        return result
    original = info.get('originalPage')
    if original is not None and original!=page:
        prior = source_address(original)
        if (prior is None or short!=video_id or prior.netloc!=url.netloc or prior.scheme!=url.scheme
                or prior.path!='/'+short+'/video/' or prior.query or url.query):
            return dict(sourceId=identity,multiple=True,sourceWithheld=True)
        result['originalPage'] = original
    return dict(result,sourcePage=page,sourceId=identity)


def stored_source(info,video_id):
    # Only persisted references reproducible without an ephemeral media URL
    # can authorize a reopen after a restart.
    source = source_fields(info,video_id)
    digest = info.get('sourceId')
    if ('sourceId' not in source and info.get('id')==video_id and isinstance(digest,str)
            and re.fullmatch('src[0-9a-f]{61}',digest)):
        source.update(sourceId=digest,multiple=True,sourceWithheld=True)
    return source


def job_source(job):
    info = job['info']
    # validate() makes this assignment only after checking the submitted
    # address against both IDs. Keep only the digest past that boundary.
    verified = job.get('privateSourceId')
    if (not info.get('sourcePage') and job.get('id')==info.get('id')
            and isinstance(verified,str) and re.fullmatch('src[0-9a-f]{61}',verified)):
        return dict(sourceId=verified,multiple=True,sourceWithheld=True)
    direct = job.get('url')
    choice = job.get('hls')
    suffixes = ['hls\n'+url for url,_ in choice.manifests] if choice else []
    media = {url for url,_ in choice.manifests} if choice else set()
    if isinstance(direct,str):
        suffixes.append(direct)
        media.add(direct)
    # Some servers use the same extensionless route with separate parameters
    # for playback and authorization. Removing the query cannot prove a page.
    paths = {address.partition('?')[0] for address in media}
    if any(isinstance(info.get(k),str) and info[k].partition('?')[0] in paths
           for k in ('originalPage','sourcePage')):
        return dict(sourceWithheld=True,multiple=True)
    return source_fields(info,job.get('id',info.get('id')),suffixes)


def provider_key(info):
    page=info.get('sourcePage')
    if not page or info.get('multiple') or not page.startswith('https://'):
        return None
    return discovery.identity(page)


def metadata_text(value,limit):
    if not isinstance(value,str) or len(value)>limit:
        return None
    # A page can place a signed URL, request header or serialized state in
    # a nominally descriptive field. Dropping that field preserves the rest.
    if (re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]|://|//[a-z0-9.-]+/|<[/!a-z][^>]*>',value,re.I)
            or re.search(r'\b(?:https?|ftp)(?::|%3a)(?:[/\\]|%2f)|\b[\w.-]+:[^\s@]+@[\w.-]+',value,re.I)
            or re.search(r'\[\s*(?:[{["\x27]|-?\d+\s*,)|{\s*["\x27]?[A-Za-z0-9_ -]+["\x27]?\s*:|\b(?:blob|data|javascript):',value,re.I)
            or re.search(r'\b(?:authorization|cookie|bearer|token|password|secret|signature|api[_-]?key|session(?:id)?)\s*[:=]|\bBearer\s+\S+',value,re.I)
            or re.search(r'\S+[?&][^ ]+=\S+',value)):
        return None
    return ' '.join(value.split()) or None


MAX_TAGS = 100
MAX_TAG_LENGTH = 100


def validate_tags(tags, field):
    if not isinstance(tags,list) or len(tags)>MAX_TAGS or any(
            not isinstance(tag,str) or len(tag)>MAX_TAG_LENGTH or '\x00' in tag for tag in tags):
        raise Problem(f'{field} must be a list of up to {MAX_TAGS} text tags, '
                      f'each at most {MAX_TAG_LENGTH} characters with no NUL')


def normalize_tags(tags, *, user):
    for index, raw in enumerate(tags,1):
        tag = metadata_text(raw,MAX_TAG_LENGTH)
        if tag is None:
            if user and raw.strip():
                raise Problem(f'Tag {index} contains unsupported text')
            continue
        key, separator, value = tag.partition('=')
        if separator:
            key, value = key.strip(), value.strip()
            if not key or not value:
                if user:
                    raise Problem(f'Tag {index} needs both a key and a value')
                continue
            yield key, key+'='+value
        else:
            yield None, tag


def tag_edit(edit, *, waiting=False):
    modes = ('merge','replace','remove')
    if waiting:
        modes += ('reset',)
    if not isinstance(edit,dict) or set(edit)!={'mode','tags'} or edit['mode'] not in modes:
        mode = edit.get('mode') if isinstance(edit,dict) else None
        raise Problem(f"Tag edit mode received {mode!r}. Use a mode of {' or '.join(modes)} and a tags list")
    validate_tags(edit['tags'],'User tags')
    if edit['mode']=='reset' and edit['tags']:
        raise Problem('Tag edit mode reset requires an empty tags list')
    return edit['mode'], list(normalize_tags(edit['tags'],user=True))


def resolve_tags(detected, edit):
    mode, user = edit
    plain, keyed = {}, {}
    if mode=='remove':
        return remove_tags(detected,user)[0]
    baseline = normalize_tags(detected,user=False) if mode=='merge' else ()
    for key, tag in itertools.chain(baseline,user):
        if key is None:
            plain[tag] = None
        else:
            keyed[key] = tag
    result = [*plain,*keyed.values()]
    validate_tags(result,'Effective tags')
    return result


def remove_tags(detected, user):
    # Resolve duplicate keys first so removing the visible value cannot
    # silently restore an older value from the same metadata.
    current = resolve_tags(detected, ('merge', []))
    removed = {tag for _, tag in user}
    result = [tag for tag in current if tag not in removed]
    return result, len(current)-len(result)


def checked_edited_tags(tags):
    if resolve_tags([],tag_edit(dict(mode='replace',tags=tags)))!=tags:
        raise Problem('Edited tags changed. Apply the edit again')
    return tags.copy()


def checked_route_path(folder,label):
    if (not isinstance(folder,str) or not folder.strip() or len(folder)>4096
            or re.search(r'[\x00-\x1f\x7f\ud800-\udfff]',folder) or folder.startswith('~')
            or '..' in Path(folder).parts or Path(folder)==Path('.')):
        raise Problem(f'{label} received {str(folder)[:60]!r}. Use a relative subfolder or absolute path')
    return folder


def checked_routes(rules):
    if not isinstance(rules,list) or len(rules)>MAX_TAGS:
        raise Problem(f'tagRoutes received {str(rules)[:60]!r}. Use up to {MAX_TAGS} tag and folder pairs')
    result = []
    for index,rule in enumerate(rules,1):
        label = f'tagRoutes[{index}]'
        if not isinstance(rule,dict) or set(rule)!={'tag','folder'}:
            raise Problem(f'{label} received {str(rule)[:60]!r}. Use a tag and folder')
        tag, folder = rule['tag'], rule['folder']
        try:
            tags = resolve_tags([],tag_edit(dict(mode='replace',tags=[tag])))
        except Problem:
            tags = []
        if not tags:
            raise Problem(f'{label}.tag received {str(tag)[:60]!r}. Use a plain tag or key=value')
        pair = dict(tag=tags[0],folder=checked_route_path(folder,f'{label}.folder'))
        if pair not in result:
            result.append(pair)
    return result


def page_metadata(info):
    result = {}
    ident = info.get('id')
    if isinstance(ident,str) and re.fullmatch('[a-zA-Z0-9]{1,64}',ident):
        result['id'] = ident
    for key,limit in (('title',500),('headline',500),('description',4000),('author',500),('uploader',500),
                      ('genre',320),('language',64),('playlist',320),('duration',64),('license',320)):
        value = metadata_text(info.get(key),limit)
        if value:
            result[key] = value
    if 'title' not in result:
        # Open Graph fallback titles can contain up to 4000 characters.
        # Check the whole string before taking the display-sized prefix.
        title = metadata_text(info.get('title'),4000)
        if title:
            result['title'] = title[:500].rstrip()
    license_url = info.get('license')
    if isinstance(license_url,str) and re.fullmatch(r'https?://creativecommons\.org/(?:licenses|publicdomain)/[a-z-]+/[0-9.]+/?',license_url):
        result['license'] = license_url
    site = info.get('site')
    if isinstance(site,str) and len(site)<=253 and re.fullmatch(r'[A-Za-z0-9.-]+',site):
        result['site'] = site
    for key in ('published','uploaded'):
        value=info.get(key)
        if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d\d-\d\d(?:T\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?',value):
            continue
        try:
            datetime.datetime.fromisoformat(value.replace('Z','+00:00'))
            result[key] = value
        except ValueError:
            pass
    for key,limit in (('tags',MAX_TAGS),('categories',20)):
        values = info.get(key)
        if isinstance(values,list) and len(values)<=limit:
            safe = [text for item in values if (text:=metadata_text(item,MAX_TAG_LENGTH))]
            if safe:
                result[key] = safe
    heights = info.get('heights')
    if isinstance(heights,list) and 0<len(heights)<=100 and all(type(h) is int and 1<=h<=8640 for h in heights):
        result['heights'] = heights.copy()
    for key in ('views','likes','comments'):
        if type(info.get(key)) is int and 0<=info[key]<2**53:
            result[key] = info[key]
    return result


def media_url(value, *, direct=False):
    if direct:
        return hls.public_url(value)
    url = hls.address(value)
    if url.scheme != 'https' or not re.fullmatch(
            rf'(?:[a-z0-9-]+\.)*(?:{re.escape(HOSTS["sb"])}|{re.escape(HOSTS["sb_cdn"])})', url.netloc):
        raise Problem('Unapproved media host or protocol')
    return url


def playlist_context(value):
    if not isinstance(value,dict) or set(value)!={'title','tags'} or not isinstance(value['title'],str):
        raise Problem('playlistMeta requires a title and a list of tags')
    validate_tags(value['tags'],'Playlist tags')
    safe=page_metadata(dict(playlist=value['title'],tags=value['tags']))
    return dict(title=safe.get('playlist',''),tags=safe.get('tags',[]))


def navigation_pages(source):
    if (source.get('multiple') or source.get('sourceWithheld')
            or not source.get('sourcePage','').startswith('https://')):
        return {}
    return {key:source[key] for key in ('sourcePage','originalPage') if key in source}


def retry_page(job):
    return navigation_pages(job_source(job)).get('sourcePage')


def validate(item, config, *, reviewed=False, resolve_choice=None, refresh_saved=False):
    if not isinstance(item, dict) or not isinstance(item.get('info'), dict) or not isinstance(item.get('best'), dict):
        raise Problem('Expected reviewed video details')
    info, best = item['info'], item['best']
    if not isinstance(info.get('id'), str) or not re.fullmatch('[a-zA-Z0-9]{1,64}', info['id']):
        raise Problem('Missing or invalid video ID')
    title = info.get('title')
    if not isinstance(title, str) or not title.strip():
        raise Problem('Missing page title')
    height = best.get('height')
    if 'override' in item and (not reviewed or type(item['override']) is not bool):
        raise Problem('Expected a reviewed height override of true or false')
    override = item.get('override',False)
    if override and 'height' in best and height is None:
        minimum = 1
    elif type(height) is not int or not 1 <= height <= 8640 or (height < config['minimum'] and not override):
        raise Problem(f"Height {height} must be at least {config['minimum']}p and at most 8640p")
    else:
        minimum = min(height, config['minimum'])
    if best.get('ext') not in ('mp4', 'webm', 'm4v'):
        raise Problem('Expected an MP4, M4V or WebM file')
    choice = None
    if best.get('kind')=='hls':
        if (not reviewed or not resolve_choice or best['ext']!='mp4' or
                set(best)-{'rendition'}!={'kind','choice','ext','height'}):
            raise Problem('Expected a reviewed HLS choice')
        choice = resolve_choice(best['choice'],info['id'])
        if (not choice.segments or choice.variant.height!=height or
                not choice.matches(best.get('rendition'))):
            raise Problem('Check the selected HLS variant again')
    elif 'kind' in best or 'choice' in best:
        raise Problem('Unknown media choice')
    elif not refresh_saved:
        media_url(best.get('url'),direct=reviewed)
    fixed=item.get('fixedQuality',False)
    if type(fixed) is not bool or (fixed and (not reviewed or height is None)):
        raise Problem('fixedQuality requires a reviewed height and true or false')
    # Older scripts used the resolution picker to approve a particular HLS track.
    audio=item.get('fixedAudio',bool(fixed and choice))
    if type(audio) is not bool or (audio and not choice):
        raise Problem('fixedAudio requires true for a reviewed HLS track or false for automatic audio')
    edited = {}
    if 'playlistMeta' in item:
        if not reviewed:
            raise Problem('Playlist context requires a reviewed submission')
        edited['playlistMeta']=playlist_context(item['playlistMeta'])
    if 'editedTags' in item:
        if not reviewed:
            raise Problem('Tag edits require a reviewed submission')
        edited['editedTags'] = checked_edited_tags(item['editedTags'])
    validate_tags(info.get('tags',[]),'Detected tags')
    tab = item.get('tab')
    if tab is not None and (not isinstance(tab,str) or not re.fullmatch('[a-f0-9]{32}', tab)):
        raise Problem('Invalid tab reference. Reload the video page')
    source = job_source(dict(id=info['id'],info=info,hls=choice,url=best.get('url'))) if reviewed else {}
    info = dict(page_metadata(info),**source)
    # A malformed title must not prevent saving an otherwise reviewed file.
    info.setdefault('title','Video')
    if 'editedTags' in edited:
        info['tags'] = edited['editedTags']
    return dict(tab=tab, id=info['id'], title=info['title'], height=height, ext=best['ext'],
                url=best.get('url'), hls=choice, info=info, minimum=minimum, allowRedirects=reviewed,
                override=minimum<config['minimum'] or height is None, metadata=config['metadata'],
                pattern=config['pattern'], nameLimit=config['nameLimit'],
                exportSource=config.get('exportSource') is True,
                privateSourceId=source.get('sourceId') if 'sourcePage' not in source else None,
                initialHeight=height, fixedQuality=fixed, fixedAudio=(choice.variant.audio,choice.variant.language) if audio else None,
                reviewMinimum=config['minimum'],
                ticket=secrets.token_hex(8), **edited,
                state='Queued', received=0, total=None, cancel=threading.Event(),
                meter=Meter())


class Meter:
    # Samples belong to the transfer, so opening another tab cannot reset the speed.
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.samples = deque(maxlen=16)
        self.last = self.started = None
        self.average = None
        self.kind = self.track = None
        self.completed = False
        self.readers = 0
        self.timings = {}
        self.inflight = {}

    def begin_attempt(self, kind, track=None):
        with self.lock:
            self.started = self.last = self.average = None
            self.kind, self.track = kind, track
            self.completed = False
            self.timings.clear()

    def select_track(self, track):
        with self.lock:
            self.track = track

    @contextmanager
    def reader(self):
        with self.lock:
            self.readers += 1
        try:
            yield
        finally:
            with self.lock:
                self.readers -= 1

    @contextmanager
    def measure(self, field):
        # Keep only totals and in-flight operations. Concurrent readers can
        # wait in the same operation, so each span gets its own start time.
        token = object()
        with self.lock:
            self.inflight[token] = (field, self.clock())
        try:
            yield
        finally:
            with self.lock:
                _, started = self.inflight.pop(token)
                self.timings[field] = self.timings.get(field, 0) + (self.clock() - started)

    def _diagnostics(self, bandwidth_bps, now):
        seconds = self.timings.copy()
        for field, started in self.inflight.values():
            seconds[field] = seconds.get(field, 0) + (now - started)
        return dict(kind=self.kind, track=self.track, bandwidthBps=bandwidth_bps,
                    activeReaders=0 if self.completed else self.readers,
                    completed=self.completed,
                    **{field:round(duration*1000) for field,duration in seconds.items()})

    def begin(self, offset=0):
        with self.lock:
            self.average = None
            self.completed = False
            self.samples.clear()
            self.started = self.last = self.clock()
            self.offset = offset
            self.samples.append((self.started, offset))

    def record(self, count):
        with self.lock:
            self.last = self.clock()
            if self.last - self.samples[-1][0] >= 0.25:
                self.samples.append((self.last, count))

    def end(self, count):
        with self.lock:
            self.completed = True
            if self.started is not None:
                elapsed = self.clock() - self.started
                if elapsed > 0 and count > self.offset:
                    self.average = round((count - self.offset) / elapsed)

    def read(self, count):
        speed, idle, _ = self.snapshot(count)
        return speed, idle

    def snapshot(self, count, bandwidth_bps=None):
        with self.lock:
            now = self.clock()
            speed, idle = self._speed(count, now)
            diagnostics = (self._diagnostics(bandwidth_bps, now)
                           if bandwidth_bps is not None and self.kind is not None else None)
            return speed, idle, diagnostics

    def _speed(self, count, now):
        if self.started is None:
            return None, None
        if self.completed or self.average is not None:
            return self.average, None
        idle = max(0, int(now - self.last))
        if idle >= 5:
            return 0, idle
        start, base = self.samples[0]
        for t, n in self.samples:
            if t > now - 3:
                break
            start, base = t, n
        return (round((count-base)/(now-start)) if count > self.offset and now-start >= 0.25 else None), idle



class Pacer:
    """All workers reserve small slices on a single monotonic timeline."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.rate = 0
        self.next_time = 0

    def set_rate(self, kib):
        with self.lock:
            if self.rate != kib * 1024:
                self.rate = kib * 1024
                self.next_time = self.clock()

    def limit(self):
        with self.lock:
            return self.rate

    def reserve(self, remaining, readers=1):
        with self.lock:
            if not self.rate:
                return min(remaining, 65536), 0
            # Split one video's slice among its parallel segment readers.
            chunk = min(remaining, max(1, min(65536, self.rate // 20) // readers))
            now = self.clock()
            self.next_time = max(now, self.next_time) + chunk / self.rate
            return chunk, self.next_time - now


# VLC reads the QuickTime key in MP4. Keep the general key for other readers.
QUICKTIME_KEYWORDS = 'com.apple.quicktime.keywords'
STRUCTURED_TAG = 'com.tubepocket.metadata'


def verify(path, minimum, keywords=None, *, ext=None, expected_tags=None):
    try:
        stamp = file_stamp(path.lstat())
        args = ['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
                '-format_whitelist','mov,matroska,webm']
        keys = expected_tags or ('keywords',QUICKTIME_KEYWORDS,'title','artist','comment','description',
                                 'date','genre','language','com.apple.quicktime.artist',
                                 'com.apple.quicktime.description','com.apple.quicktime.creationdate',
                                 'com.apple.quicktime.genre')
        fields = ('stream=codec_type,codec_name,width,height,avg_frame_rate,duration,start_time,sample_rate,'
                  'nb_frames,channels,time_base:stream_disposition=attached_pic,timed_thumbnails,still_image:'
                  'format=duration,format_name:format_tags='+','.join(keys))
        data = json.loads(subprocess.check_output([*args,'-show_entries',fields,'-of','json',path],
                                                  timeout=40,stderr=subprocess.DEVNULL))
        headers = data['streams']
        videos = [s for s in headers if s.get('codec_type')=='video']
        if len(videos)==1 and not any(videos[0].get('disposition',{}).values()):
            stream = videos[0]
        else:
            # Delegate cover art and ambiguous video selection to FFprobe.
            stream = json.loads(subprocess.check_output([*args,'-select_streams','V:0','-show_entries',
                'stream=width,height,codec_name,avg_frame_rate','-of','json',path],
                timeout=40,stderr=subprocess.DEVNULL))['streams'][0]
        tags = {k.lower():v for k,v in data['format'].get('tags',{}).items()}
        expected = 'mp4' if ext=='m4v' else ext
        if expected and expected not in data['format']['format_name'].split(','):
            raise Problem(f"Media container does not match .{ext}. Review the file choice again",reason='verification_failed')
        if keywords is not None:
            mp4 = 'mp4' in data['format']['format_name'].split(',')
            if tags.get('keywords') != keywords or (mp4 and tags.get(QUICKTIME_KEYWORDS) != keywords):
                raise Problem('Embedded keywords did not verify')
        if expected_tags:
            # An empty FFmpeg metadata assignment removes the field.
            if any(tags.get(k,'')!=v for k,v in expected_tags.items()):
                raise Problem('Embedded metadata did not verify')
        duration = float(data['format']['duration'])
        if not math.isfinite(duration) or duration <= 0 or stream['width'] <= 0:
            raise ValueError
        if stream['height'] < minimum:
            raise Problem(f"Skipped after verification ({stream['height']}p)",reason='below_minimum',
                          measuredHeight=stream['height'])
        if file_stamp(path.lstat())!=stamp:
            raise Problem('Media changed during inspection')
        return dict(stream, durationSeconds=duration, bytes=stamp[2],_stamp=stamp,_headers=headers,
                    _tags=tags,container=data['format']['format_name'])
    except subprocess.TimeoutExpired:
        raise hls.processing_timeout() from None
    except (OSError, subprocess.SubprocessError, KeyError, IndexError, ValueError):
        raise Problem('FFprobe could not verify this file',reason='verification_failed') from None


def embedding_tags(job, measured, mode, export):
    """Project the helper-validated page and verified transfer into container tags."""
    page = page_metadata(job['info'])
    tags = {}
    if mode == 'off':
        return tags
    if page.get('tags') or 'editedTags' in job:
        tags['keywords'] = ', '.join(page.get('tags',[]))
        if job['ext'] not in ('webm','mkv'):
            tags[QUICKTIME_KEYWORDS] = tags['keywords']
    if mode == 'keywords':
        return tags
    for field, tag in (('title','title'),('author','artist'),('description','comment'),
                       ('description','description'),('published','date'),('genre','genre'),
                       ('language','language')):
        if field in page:
            tags[tag] = page[field]
    details = save_details(job,measured)
    fields = ('id','sourceId','multiple','selectedHeight','measuredHeight','measuredWidth','verifiedQuality','unverifiedReason')
    if export:
        fields += ('sourcePage','originalPage')
    structured = dict(page,version=1)
    structured.update({key:details[key] for key in fields if key in details})
    tags[STRUCTURED_TAG] = json.dumps(structured,ensure_ascii=False,separators=(',',':'))
    return tags


def container_tags(path, keys):
    data = json.loads(subprocess.check_output([
        '/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
        '-format_whitelist','mov,matroska,webm','-show_entries',
        'format_tags='+','.join(keys),'-of','json',path], timeout=40,stderr=subprocess.DEVNULL))
    return {k.lower():v for k,v in data['format'].get('tags',{}).items()}


def stream_layout(path,measured=None):
    if measured and '_headers' in measured:
        if file_stamp(path.lstat())!=measured['_stamp']:
            raise Problem('Verified media changed before embedding')
        fields = ('codec_type','codec_name','width','height','sample_rate','channels')
        return [{k:s[k] for k in fields if k in s} for s in measured['_headers']]
    # Independently retained playable files can lack a header snapshot.
    data = json.loads(subprocess.check_output([
        '/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
        '-format_whitelist','mov,matroska,webm','-show_entries',
        'stream=codec_type,codec_name,width,height,sample_rate,channels',
        '-of','json',path], timeout=40,stderr=subprocess.DEVNULL))
    return data['streams']


def embed_tags(stage, job, tags, measured, *, timing=None, playable_check=None):
    target = stage.with_name('tagged')
    require_space(stage.parent,stage.stat().st_size)
    if STRUCTURED_TAG in tags:
        # Retain meaningful existing conventional descriptions. The structured
        # tag still contains the reviewed page values for future matching.
        conventional = [k for k in tags if k!=STRUCTURED_TAG]
        # VLC 3 reads these QuickTime names from the same mdta container.
        aliases = {field:'com.apple.quicktime.'+name for field,name in
                   (('artist','artist'),('description','description'),('date','creationdate'),('genre','genre'))
                   if field in tags and job['ext']!='webm'}
        keys = conventional + list(aliases.values())
        existing = {}
        if keys and 'upgradeCopies' not in job:
            existing = measured['_tags'].copy() if '_tags' in measured else container_tags(stage,keys)
        if 'editedTags' in job:
            # Reviewed edits also own the fields read by players such as VLC.
            existing.pop('keywords',None)
            existing.pop(QUICKTIME_KEYWORDS,None)
        tags = {k: (existing.get(k) or v) if k!=STRUCTURED_TAG
                else v for k,v in tags.items()}
        for field,alias in aliases.items():
            tags[alias] = existing.get(alias) or tags[field]
    output = ['-f', 'webm'] if job['ext']=='webm' else [
        '-movflags', 'use_metadata_tags', '-f', 'mp4']
    metadata = [arg for k,v in tags.items() for arg in ('-metadata',k+'='+v)]
    filters = timing.embedding_filters() if timing else []
    if playable_check:
        filters = hls.playable_embedding_filters(stage,playable_check)
    timestamps = ['-copyts'] if filters else []
    subprocess.run(['/usr/bin/ffmpeg', '-nostdin', '-v', 'error', '-n', *timestamps,
                    '-protocol_whitelist', 'file', '-format_whitelist', 'mov,matroska,webm',
                    '-i', stage, '-map', '0', '-c', 'copy', *filters, *metadata,
                    *output, target], check=True, timeout=600, stderr=subprocess.DEVNULL)
    if report:=job.get('reportStage'):
        report('tagged')
    result = verify(target,job['minimum'],ext=job['ext'],expected_tags=tags)
    if (any(result[key]!=measured[key] for key in ('width','height','codec_name'))
            or abs(result['durationSeconds']-measured['durationSeconds'])>.1
            or stream_layout(stage,measured)!=stream_layout(target,result)):
        raise Problem('Embedding changed verified media')
    return target, result


def media_headers(fd):
    os.lseek(fd,0,os.SEEK_SET)
    raw = subprocess.check_output([
        '/usr/bin/ffprobe','-v','error','-protocol_whitelist','fd','-format_whitelist','mov,matroska,webm,avi',
        '-show_entries','stream=codec_type,codec_name,width,height,sample_rate,channels,extradata_hash:'
        'stream_disposition:stream_tags:chapter:format=duration,format_name:format_tags',
        '-show_data_hash','sha256','-of','json','fd:'],stdin=fd,stderr=subprocess.DEVNULL,timeout=40)
    return json.loads(raw,object_pairs_hook=unique_fields)


def media_tags(fields):
    # These fields are regenerated by the muxer.
    return unique_fields([(k.casefold(),v) for k,v in fields.items()
                          if k.casefold() not in ('encoder','duration','major_brand','minor_version','compatible_brands')])


def candidate_media(fd,ext):
    doc = media_headers(fd)
    streams = doc['streams']
    videos = [s for s in streams if s['codec_type']=='video']
    duration = float(doc['format']['duration'])
    fmt = {'mkv':'matroska','m4v':'mp4'}.get(ext,ext)
    if (fmt not in doc['format']['format_name'].split(',') or not math.isfinite(duration) or duration<=0
            or doc.get('chapters') or len(videos)!=1 or videos[0]['disposition']['attached_pic']
            or any(s['codec_type'] not in ('video','audio') for s in streams)):
        raise Problem('Tagging needs a matching container with one video, optional audio and no chapters or attachments.')
    video = videos[0]
    if not (1<=video['height']<=8640 and 1<=video['width']<=99999):
        raise Problem('Could not measure this video.')
    for stream in streams:
        stream['tags'] = media_tags(stream.get('tags',{}))
    return streams,duration,media_tags(doc['format'].get('tags',{})),video


def inspect_media(fd,ext,info,*,manual=False):
    doc = media_headers(fd)
    streams = doc['streams']
    videos = [s for s in streams if s['codec_type']=='video' and not s['disposition']['attached_pic']]
    audio = [s for s in streams if s['codec_type']=='audio']
    duration = float(doc['format']['duration'])
    if not videos or not math.isfinite(duration) or duration<=0:
        raise Problem('No measurable video or duration.')
    video = videos[0]
    if not (1<=video['height']<=8640 and 1<=video['width']<=99999):
        raise Problem('Could not measure this video.')
    tags = media_tags(doc['format'].get('tags',{}))
    container = {'mkv':'matroska','m4v':'mp4'}.get(ext,ext)
    exact = False
    conflict = False
    quality = video['height']
    if STRUCTURED_TAG in tags:
        matches = [key for key in embedded_keys(dict(doc,streams=videos))
                   if key[0]=='embedded-exact' and key[1:3]==(info.get('id'),info.get('sourceId'))]
        if matches:
            exact = True
            quality = matches[0][3]
        else:
            conflict = True
    unsupported = (len(videos)!=1 or len(streams)!=1+len(audio) or bool(doc.get('chapters')))
    mismatch = container not in doc['format']['format_name'].split(',')
    reason = ('Different or incomplete embedded identity' if conflict else
              'Multiple video tracks' if len(videos)!=1 else
              'Container and extension disagree' if mismatch else '')
    tag_issue = reason or ('Source already linked' if exact else
                           'Unsupported tagging format' if ext not in ('mp4','m4v','webm','mkv') else
                           'Extra tracks or chapters' if unsupported else '')
    return dict(quality=quality,height=video['height'],width=video['width'],durationSeconds=duration,
                tracks=[s['codec_type']+' '+s.get('codec_name','unknown') for s in streams],
                chapters=len(doc.get('chapters',[])),**({'chapterInfo':doc.get('chapters',[])} if manual else {}),
                container=container if not mismatch else doc['format']['format_name'],
                exact=exact,blocked=reason,tagIssue=tag_issue),streams,tags


@contextmanager
def candidate_reader(root,hit):
    hit = current_hit(root,hit,lambda:None)
    verified_candidate_parent(root,hit,time.monotonic()+FOLDER_SECONDS,read_media=True)
    path,identities = hit.directory.location()
    parent = open_directory_chain(path,lambda:None,identities)
    try:
        with os.fdopen(os.open(hit.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent),'rb') as source:
            if (mount_number(source.fileno())!=mount_number(parent)
                    or file_stamp(os.fstat(source.fileno()))!=hit.stamp):
                raise Problem(f'Candidate changed. Run {REFRESH_FOLDERS_SETTING}.')
            yield source.fileno()
            if file_stamp(os.fstat(source.fileno()))!=hit.stamp:
                raise Problem(f'Candidate changed. Run {REFRESH_FOLDERS_SETTING}.')
    finally:
        os.close(parent)


@dataclass(frozen=True)
class UpgradeCopy:
    root: dict
    hit: ComparisonFile
    quality: int

    @property
    def path(self):
        return str(self.hit.directory.location()[0]/self.hit.name)


INSPECTION_VERSION = 1


def review_stamp(hit,root):
    # Bind the evidence behind a match, including its directory chain and
    # sidecar. A remounted NFS export can have a different device number.
    mount = root.get('nfs')
    scope = mount or hit.stamp[0]
    folders = [identity.split(':')[-1] for identity in hit.directory.location()[1]]
    evidence = [scope,folders,hit.stamp[1:],hit.sidecar and hit.sidecar[1:]]
    return hashlib.sha256(json.dumps(evidence,sort_keys=True).encode()).hexdigest()


def read_copy(root,hit,info,cache=None):
    with candidate_reader(root,hit) as fd:
        # Even a cache hit must open the approved path, check access and match
        # both stamps. Upgrade metadata and final removal always re-read media.
        if cache:
            store,clock,lifetime = cache
            path = hit.directory.location()[0]/hit.name
            source = (INSPECTION_VERSION,info.get('id'),info.get('sourceId'),info.get('sourcePage'))
            # The same path can be reviewed against more than one card.
            key = os.fsencode(path)+b'\0'+hashlib.sha256(repr(source).encode()).digest()
            address = store.address(root,key,hit.stamp)
            entries = store.read(address)
            if entries:
                try:
                    (completed,raw), = entries
                    saved = json.loads(raw)
                    if (0<=clock()-completed<lifetime and isinstance(saved,dict)
                            and saved.get('blocked')=='' and type(saved.get('quality')) is int
                            and 1<=saved['quality']<=8640 and type(saved.get('exact')) is bool):
                        return dict(saved,reused=True,checkedAt=completed),None,None
                except (TypeError,ValueError):
                    pass
        result,streams,tags = inspect_media(fd,Path(hit.name).suffix.lower()[1:],info)
        if cache and not result['blocked']:
            # Publish only after the final stamp and permission checks.
            result['_reviewAddress'] = address
        return result,streams,tags


def upgrade_tags(job,tags):
    # Preserve compatible descriptions without letting local keywords redirect
    # the approved download or change its filename.
    preserved = {}
    keywords = []
    for original in job['upgradeCopies']:
        try:
            data,_,existing = read_copy(original.root,original.hit,job['info'])
            if data['blocked'] or data['quality']!=original.quality:
                continue
            for key,value in existing.items():
                if key in ('keywords',QUICKTIME_KEYWORDS):
                    keywords.extend(t for raw in value.split(',') if (t:=metadata_text(raw,MAX_TAG_LENGTH)))
                elif key=='creation_time' and re.fullmatch(
                        r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.000000Z',value):
                    preserved.setdefault(key,value)
                elif key in DESCRIPTION_TAGS and metadata_text(value,4000)==value:
                    preserved.setdefault(key,value)
            if STRUCTURED_TAG in existing:
                old = json.loads(existing[STRUCTURED_TAG])
                keywords.extend(page_metadata(old).get('tags',[]))
        except MEDIA_ERRORS:
            # A vanished original cannot veto a verified download.
            continue
    try:
        merged = resolve_tags(keywords,tag_edit(dict(mode='merge',tags=job['info'].get('tags',[]))))
    except Problem:
        merged = job['info'].get('tags',[])
    if merged:
        details = json.loads(tags[STRUCTURED_TAG])
        details['tags'] = merged
        tags[STRUCTURED_TAG] = json.dumps(details,ensure_ascii=False,separators=(',',':'))
        tags['keywords'] = ', '.join(merged)
        if job['ext']!='webm':
            tags[QUICKTIME_KEYWORDS] = tags['keywords']
    return tags | preserved


DESCRIPTION_TAGS = {'title','artist','album','album_artist','comment','description','date','genre',
                    'language','copyright','composer','synopsis','track','disc','grouping','publisher',
                    'com.apple.quicktime.artist','com.apple.quicktime.description',
                    'com.apple.quicktime.creationdate','com.apple.quicktime.genre'}
MEDIA_ERRORS = (Problem,OSError,ValueError,KeyError,TypeError,IndexError,OverflowError,
                RecursionError,subprocess.SubprocessError)


def upgrade_track_tags(stream):
    """Keep descriptive and unknown tags. Rendition statistics describe only the old stream."""
    tags = media_tags(stream.get('tags',{}))
    default = 'VideoHandler' if stream['codec_type']=='video' else 'SoundHandler'
    for key,value in [('language','und'),('vendor_id','[0][0][0][0]'),('handler_name',default)]:
        if tags.get(key)==value:
            del tags[key]
    if re.fullmatch('[0-9]{1,12}',tags.get('variant_bitrate','')):
        del tags['variant_bitrate']
    # Require the complete generated block. Never let a file declare arbitrary
    # keys disposable via its own _STATISTICS_TAGS list.
    counts = ('bps','number_of_frames','number_of_bytes')
    if (tags.get('_statistics_tags')=='BPS DURATION NUMBER_OF_FRAMES NUMBER_OF_BYTES'
            and tags.get('_statistics_writing_app','').startswith(('mkvmerge v','mkvpropedit v'))
            and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}',
                             tags.get('_statistics_writing_date_utc',''))
            and all(re.fullmatch('[0-9]{1,20}',tags.get(k,'')) for k in counts)):
        for key in (*counts,'_statistics_tags','_statistics_writing_app','_statistics_writing_date_utc'):
            del tags[key]
    return tags


def copy_record(original,result='Kept · Awaiting manual review'):
    return dict(path=original.path,stamp=list(original.hit.stamp),quality=original.quality,
                root=dict(original.root),
                folders=list(original.hit.directory.location()[1]),hadSidecar=bool(original.hit.sidecar),result=result)


def manual_quality(slot):
    height = slot['measuredHeight']
    width = slot['measuredWidth']
    return width if 0<width<height and width==slot.get('selectedHeight') else height


def restore_manual(slot,record):
    # Never turn malformed new evidence into a legacy path-only selection.
    if not isinstance(record,dict) or record.get('version')!=1 or type(record.get('accepted')) is not bool:
        return
    if 'remove' in record and type(record['remove']) is not bool:
        return
    originals = record.get('originals')
    if not isinstance(originals,list) or len(originals)>2*CANDIDATES_PER_ROW:
        return
    paths = set()
    for copy in originals:
        if not isinstance(copy,dict):
            return
        path,result = copy.get('path'),copy.get('result')
        if (not isinstance(path,str) or not path.startswith('/') or '\0' in path or '..' in Path(path).parts
                or str(Path(path))!=path or path in paths or not isinstance(result,str)
                or not (result=='Removed after verified upgrade' or result.startswith(('Kept · ','Removal pending · ')))):
            return
        paths.add(path)
        if set(copy)=={'path','result'}:
            continue
        if 'root' in copy and type(copy.get('hadSidecar')) is not bool:
            return
        if 'root' in copy:
            try:
                checked_roots([copy['root']])
            except Problem:
                return
        stamp,folders = copy.get('stamp'),copy.get('folders')
        if (not isinstance(stamp,list) or len(stamp)!=5 or any(type(n) is not int for n in stamp)
                or not isinstance(folders,list) or not folders
                or not all(isinstance(f,str) and re.fullmatch(r'[0-9]+:[0-9]+',f) for f in folders)
                or type(copy.get('quality')) is not int or not 1<=copy['quality']<=8640):
            return
    slot['manual'] = record
    if record['accepted'] and slot.get('measuredHeight') and slot.get('measuredWidth'):
        slot['verifiedQuality'] = manual_quality(slot)


def upgrade_pending(record):
    return record.get('remove') is not False and any(
        copy['result']!='Removed after verified upgrade' for copy in record.get('originals',()))


def manual_display(row,slot):
    record = slot.get('manual') or {}
    if record.get('originals'):
        row['upgradePending'] = upgrade_pending(record)
        row['cleanup'] = [dict(path=c['path'],result=c['result']) for c in record['originals']]
    if record.get('accepted'):
        row['manualVerified'] = True
        row['state'] = 'Verified by you'
    elif slot.get('unverifiedReason') and not row['state'].startswith('Unverified · '):
        row['state'] = 'Unverified · '+row['state']


def reviewed_original(path,cfg,stage=None):
    target = Path(path)
    if (not target.is_absolute() or '..' in target.parts or str(target)!=path
            or UNVERIFIED_FOLDER in target.parts or target.suffix.lower() not in
            ('.mp4','.m4v','.webm','.mkv','.mov','.avi')):
        raise Problem('Invalid original path')
    roots = [r for r in cfg['compareFolders'] if target.parent.is_relative_to(r['path'])]
    if len(roots)!=1:
        raise Problem('Approve exactly one comparison folder containing this original.')
    root, = roots
    sub = target.parent.relative_to(root['path']).parts
    if (len(sub)>cfg['scanDepth'] or any(part.startswith('.') for part in (*sub,target.name))
            or sub and not cfg['compareOptions'].get(root['path'],{}).get('subfolders')):
        raise Problem('Outside the approved folder scope')
    parent = None
    fd = open_directory_chain(Path(root['path']),lambda:None)
    try:
        try:
            live,_ = approved_root(root,fd)
        except NotADirectoryError as exc:
            raise Problem(exc.strerror) from None
        number = mount_number(fd)
        for name in (root['path'],*sub):
            if parent:
                child = os.open(name,DIRECTORY_FLAGS,dir_fd=fd)
                os.close(fd)
                fd = child
            info = os.fstat(fd)
            if info.st_dev!=live.st_dev or mount_number(fd)!=number:
                raise Problem('Unexpected nested mount. Restore the approved comparison folder.')
            parent = ComparisonDirectory(name,folder_identity(info),parent)
        if stage:
            try:
                os.stat(stage,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise Problem('Check the pending removal beside the original.')
        info = os.stat(target.name,dir_fd=fd,follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_dev!=live.st_dev or info.st_nlink!=1:
            raise Problem('Original is linked or unavailable')
        check_removal_path(fd,target.name,file_stamp(info))
        return root,ComparisonFile(parent,target.name,file_stamp(info))
    finally:
        os.close(fd)


def check_adjacent_json(parent,name):
    try:
        os.stat(Path(name).with_suffix('.json'),dir_fd=parent,follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise Problem('Adjacent JSON may contain additional metadata')


def check_removal_path(parent,name,stamp):
    if not os.access(name,os.R_OK|os.W_OK,dir_fd=parent,follow_symlinks=False):
        raise Problem('File permission changed')
    check_adjacent_json(parent,name)
    current = os.stat(name,dir_fd=parent,follow_symlinks=False)
    if file_stamp(current)!=stamp or current.st_mode & 0o7000 or current.st_nlink!=1:
        raise Problem('File changed or uses special permissions')


def manual_differences(old,new):
    data,streams,tags = old
    saved,tracks,written = new
    if (data['blocked'] or data['quality']>=saved['quality'] or data['width']>saved['width']
            or data['height']>saved['height']):
        raise Problem(data['blocked'] or 'Replacement is not a higher resolution')
    differences = []
    if abs(data['durationSeconds']-saved['durationSeconds'])>.25:
        differences.append('Duration differs by more than 250 ms')
    def layout(stream):
        return (stream['codec_type'],stream.get('codec_name'),stream.get('channels'),
                stream.get('sample_rate'),stream.get('disposition'))
    if data['chapterInfo']!=saved['chapterInfo']:
        differences.append(f"Chapters differ · {data['chapters']} original, {saved['chapters']} replacement")
    def describe(stream):
        flags = ', '.join(k for k,v in stream['disposition'].items() if v)
        audio = (f" · {stream['channels']} channels · {stream['sample_rate']} Hz"
                 if stream['codec_type']=='audio' else '')
        return stream['codec_type']+' '+stream.get('codec_name','unknown')+audio+(' · '+flags if flags else '')
    if list(map(layout,streams))!=list(map(layout,tracks)):
        differences.append('Tracks · '+', '.join(map(describe,streams))+' → '+', '.join(map(describe,tracks)))
    def fields(label,before,after):
        changed = sorted(k for k in before.keys()|after.keys() if before.get(k)!=after.get(k))
        if changed:
            differences.append(label+' metadata differs · '+', '.join(changed))
    def descriptive(tags):
        values = tags.copy()
        if STRUCTURED_TAG in values:
            structured = json.loads(values.pop(STRUCTURED_TAG),object_pairs_hook=unique_fields)
            for key,value in structured.items():
                if key not in ('selectedHeight','measuredWidth','measuredHeight','verifiedQuality','unverifiedReason'):
                    values['embedded '+key] = value
        return values
    fields('File',descriptive(tags),descriptive(written))
    for i,(before,after) in enumerate(itertools.zip_longest(streams,tracks),1):
        fields(f'Track {i}',upgrade_track_tags(before) if before else {},upgrade_track_tags(after) if after else {})
    if sum(map(len,differences))>8192:
        raise Problem('Too many differences to review safely')
    return differences


def sync_directory(path,*,parent=None):
    # open_directory_chain returns O_PATH handles. Reopen the pinned directory
    # for reading so fsync covers its entries as well as the files we synced.
    fd = os.open(path,DIRECTORY_FLAGS,dir_fd=parent)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def saved_parent(slot):
    path = Path(slot['savedFolder'])
    fd = open_directory_chain(path,lambda:None)
    try:
        info,mount,key = filesystem(fd,path)
        if 'savedMount' not in slot and mount and folder_identity(info)!=slot['savedFolderId']:
            raise Problem('Cannot link this older save to the current NFS export. Check the original download folder and approved share.',
                          reason='saved_folder_changed')
        if (key if 'savedMount' in slot else folder_identity(info))!=slot.get('savedMount',slot['savedFolderId']):
            raise Problem('Saved folder changed. Reconnect the original download folder or NFS export.',reason='saved_folder_changed')
        return fd
    except BaseException:
        os.close(fd)
        raise


def saved_stamp(parent,stamp):
    return on_device(stamp,os.fstat(parent).st_dev)


def replacement_file(slot,*,inspect=False):
    path,name = Path(slot['savedFolder']),slot['filename']
    parent = saved_parent(slot)
    try:
        fd = os.open(name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=parent)
        try:
            info = os.fstat(fd)
            if (mount_number(fd)!=mount_number(parent) or not stat.S_ISREG(info.st_mode)
                    or info.st_nlink!=1 or file_stamp(info)!=saved_stamp(parent,slot['savedFileId'])
                    or not os.access(name,os.R_OK,dir_fd=parent,follow_symlinks=False)):
                raise Problem('Saved video changed')
            if inspect:
                media = inspect_media(fd,Path(name).suffix.lower()[1:],slot,manual=True)
                data,streams,tags = media
                if ((data['height'],data['width'])!=(slot['measuredHeight'],slot['measuredWidth'])
                        or len(streams)!=2 or sorted(s['codec_type'] for s in streams)!=['audio','video']
                        or data['container']!='mp4'):
                    raise Problem('Saved media no longer matches its measurements')
                # An unverified tag intentionally lacks automatic verifiedQuality.
                # The private occurrence and stamp are the identity anchor here.
                if STRUCTURED_TAG in tags:
                    tag = json.loads(tags[STRUCTURED_TAG],object_pairs_hook=unique_fields)
                    if not isinstance(tag,dict) or any(tag.get(k)!=slot.get(k) for k in
                            ('id','sourceId','measuredHeight','measuredWidth','unverifiedReason')):
                        raise Problem('Conflicting saved video identity')
                elif data['blocked']:
                    raise Problem(data['blocked'])
                data['quality'] = manual_quality(slot)
                if file_stamp(os.fstat(fd))!=file_stamp(info):
                    raise Problem('Replacement changed during inspection')
                return media
            os.fsync(fd)
        finally:
            os.close(fd)
        sidecar = Path(name).with_suffix('.json').name
        try:
            side = os.open(sidecar,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        except FileNotFoundError:
            sync_directory('.',parent=parent)
            if file_stamp(os.stat(name,dir_fd=parent,follow_symlinks=False))!=file_stamp(info):
                raise Problem('Replacement changed')
            return None
        try:
            meta = os.fstat(side)
            if mount_number(side)!=mount_number(parent) or not stat.S_ISREG(meta.st_mode) or meta.st_size>1024*1024:
                raise Problem('Replacement sidecar cannot be checked')
            doc = json.loads(os.read(side,meta.st_size),object_pairs_hook=unique_fields)
            if (not isinstance(doc,dict) or any(doc.get(k)!=slot.get(k) for k in
                    ('id','sourceId','filename','savedAt','measuredHeight','measuredWidth','unverifiedReason'))
                    or file_stamp(os.fstat(side))!=file_stamp(meta)):
                raise Problem('Replacement sidecar does not match')
            os.fsync(side)
            sync_directory('.',parent=parent)
            if (file_stamp(os.stat(sidecar,dir_fd=parent,follow_symlinks=False))!=file_stamp(meta)
                    or file_stamp(os.stat(name,dir_fd=parent,follow_symlinks=False))!=file_stamp(info)):
                raise Problem('Replacement or sidecar changed')
            return file_stamp(meta)
        finally:
            os.close(side)
    finally:
        os.close(parent)


def preservation_issue(old,new):
    saved,streams,tags = new
    return retention_reason(old,(dict(saved,exact=True),streams,tags))


def retention_reason(old,new):
    data,streams,tags = old
    saved,tracks,written = new
    if data['blocked'] or not saved['exact'] or data['quality']>=saved['quality']:
        return data['blocked'] or 'Identity or higher quality could not be verified'
    if abs(data['durationSeconds']-saved['durationSeconds'])>.25:
        return 'Duration differs by more than 250 ms'
    if saved['width']<data['width'] or saved['height']<data['height']:
        return 'Video dimensions are smaller'
    if data['chapters'] or any(s['codec_type'] not in ('video','audio') for s in streams):
        return 'Chapters, subtitles, attachments or other tracks'
    if len(streams)>2 or any(s['disposition']['attached_pic'] for s in streams):
        return 'Additional audio or video tracks'
    for stream in streams:
        kind = stream['codec_type']
        matches = [s for s in tracks if s['codec_type']==kind and not s['disposition']['attached_pic']]
        if len(matches)!=1 or (kind=='audio' and (stream['channels']>matches[0]['channels']
                or int(stream['sample_rate'])>int(matches[0]['sample_rate']))):
            return 'Track layout differs'
        target = matches[0]
        if any(v and k!='default' and not target['disposition'].get(k) for k,v in stream['disposition'].items()):
            return 'Track flags differ'
        written_track = media_tags(target.get('tags',{}))
        for key,value in upgrade_track_tags(stream).items():
            if written_track.get(key)!=value:
                field = ' · '+key if key in ('title','language','variant_bitrate','handler_name','vendor_id') else ''
                return kind.capitalize()+' track metadata differs'+field
    for key,value in tags.items():
        if key==STRUCTURED_TAG:
            if key not in written:
                return 'Embedded description is missing'
            before,after = json.loads(value),json.loads(written[key])
            regenerated = {'selectedHeight','measuredWidth','measuredHeight','verifiedQuality',
                           'heights','views','comments','likes','tags'}
            for field in before.keys()-regenerated:
                if before[field]!=after.get(field):
                    return 'Embedded description differs'
            if not isinstance(before.get('tags',[]),list) or not set(before.get('tags',[]))<=set(after.get('tags',[])):
                return 'Embedded tags differ'
        elif key in ('keywords',QUICKTIME_KEYWORDS):
            if not {part.strip() for part in value.split(',')}<=set(written.get('keywords','').split(', ')):
                return 'Keywords could not be preserved'
        elif written.get(key)!=value:
            return 'Descriptive metadata could not be preserved'
    return ''


def candidate_streams(fd,target=None,ext=None,tags=None):
    # Restrict reads to the pinned file. Hash every encoded stream during
    # copying and again from disk, without decoding or re-encoding media.
    os.lseek(fd,0,os.SEEK_SET)
    args = ['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror','-protocol_whitelist','fd',
            '-format_whitelist','mov,matroska,webm','-i','fd:']
    if target is not None:
        fmt = {'mkv':'matroska','m4v':'mp4'}.get(ext,ext)
        args += ['-map','0','-c','copy','-map_metadata','0']
        args += [arg for k,v in tags.items() for arg in ('-metadata',k+'='+v)]
        if fmt=='mp4':
            args += ['-movflags','use_metadata_tags']
        args += ['-f',fmt,'-y',f'/proc/self/fd/{target}']
    args += ['-map','0','-c','copy','-f','streamhash','-hash','sha256','pipe:1']
    return subprocess.check_output(args,stdin=fd,pass_fds=(() if target is None else (target,)),
                                   stderr=subprocess.DEVNULL,timeout=600)


def tag_copy(source,target,ext,info,export):
    streams,duration,existing,video = candidate_media(source,ext)
    quality = video['height']
    expected = ('embedded-exact',info['id'],info['sourceId'],quality)
    def indexed(fd):
        os.lseek(fd,0,os.SEEK_SET)
        return expected in probe_embedded(fd,lambda:None)
    if STRUCTURED_TAG in existing:
        if indexed(source):
            return quality,False
        raise Problem('This file already has different or incomplete TubePocket metadata.')
    job = dict(id=info['id'],info=info,height=quality,ext=ext)
    tags = embedding_tags(job,video,'detailed',export)
    # Never overwrite conventional descriptions or keywords already in the file.
    additions = {k:v for k,v in tags.items() if k not in existing}
    hashes = candidate_streams(source,target,ext,additions)
    after,seconds,written,_ = candidate_media(target,ext)
    if (streams!=after or abs(seconds-duration)>.1 or len(hashes.splitlines())!=len(streams)
            or hashes!=candidate_streams(target)
            or any(written.get(k)!=v for k,v in (existing|additions).items())):
        raise Problem('Media or tags did not verify. Original kept.')
    if not indexed(target):
        raise Problem('The embedded check could not verify the source and resolution. Original kept.')
    return quality,True


def wait_for_transfer(job):
    # Keep the socket and partial file open. Cancellation must still work while held.
    ready = job.get('ready')
    check = job.get('checkPermission')
    while True:
        if check:
            check()
        if job['cancel'].is_set() or job.get('segmentFailed'):
            raise Problem('Cancelled')
        if ready is None or ready.is_set():
            return
        ready.wait(.2)


def public_address(value):
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
        return False
    if ip.version==6:
        return (ip in ipaddress.ip_network('2000::/3') and not ip.is_site_local
                and not ip.sixtofour and not ip.teredo and ip not in ipaddress.ip_network('3fff::/20'))
    return ip not in ipaddress.ip_network('192.0.0.0/24')


def tls_context():
    context = ssl.create_default_context()
    # System defaults vary. Keep a stricter configured minimum if present.
    if context.minimum_version < ssl.TLSVersion.TLSv1_2:
        context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class DirectConnection(http.client.HTTPSConnection):
    def __init__(self, host, *, timeout, context=None):
        if context is None:
            context = tls_context()
        super().__init__(host,timeout=timeout,context=context)
        self.tls = context

    def connect(self):
        # Validate every answer, then connect to the numeric address without
        # resolving the name again. TLS must still authenticate the requested host.
        answers = socket.getaddrinfo(self.host,443,type=socket.SOCK_STREAM)
        if not answers or not all(public_address(addr[0]) for *_,addr in answers):
            raise Problem('Media host must resolve only to public addresses')
        for index,(family,kind,proto,_,addr) in enumerate(answers):
            raw = socket.socket(family,kind,proto)
            try:
                raw.settimeout(self.timeout)
                raw.connect(addr)
            except OSError:
                raw.close()
                if index==len(answers)-1:
                    raise
                continue
            with raw:
                self.sock = self.tls.wrap_socket(raw,server_hostname=self.host)
            return


class ReviewConnection:
    """Honor a provider's wait before discovery or a probe can try another URL."""
    def __init__(self, queue, host, **options):
        self.queue = queue
        self.site = discovery.provider(host) or host
        self.connection = DirectConnection(host,**options)

    def request(self,*args,**kwargs):
        self.queue.check_server_wait(self.site)
        self.connection.request(*args,**kwargs)

    def getresponse(self):
        response = self.connection.getresponse()
        if response.status>=300:
            self.queue.check_server_wait(self.site,response.status,response.getheader('Retry-After'))
        return response

    def close(self):
        self.connection.close()


SPACE_ERRORS = {errno.ENOSPC:'Not enough disk space',errno.EDQUOT:'Disk quota exceeded'}


def reserve_video(dest, offset, total):
    try:
        os.posix_fallocate(dest.fileno(),offset,total-offset)
    except OSError as exc:
        if exc.errno in SPACE_ERRORS:
            message = SPACE_ERRORS[exc.errno]
        elif exc.errno in (errno.EOPNOTSUPP,errno.ENOSYS,errno.EINVAL):
            message = f'Storage does not support preallocation. Turn off {RESERVE_SPACE_SETTING}'
        else:
            message = 'Cannot reserve space · '+errno.errorcode.get(exc.errno,'storage error')
        raise ReservationError(message) from None
    except (AttributeError,OverflowError):
        raise ReservationError(f'Cannot reserve this file. Check the size or turn off {RESERVE_SPACE_SETTING}') from None


MAX_DIRECT_REDIRECTS = 3


@contextmanager
def direct_response(job, *, review=None, probe=False):
    meter = job.get('meter') if review is None else None
    measure = meter.measure if meter is not None else nullcontext
    value = job['url']
    visited = set()
    refused = review.refused_urls if review else job.get('refusedUrls',())
    while True:
        if value in refused:
            raise Problem('Previously refused media address')
        url = media_url(value,direct=True)
        visited.add(value)
        # An ETag is scoped to one resource. A renewed link must return a
        # full file even if another host happens to use the same validator.
        resume = job['received'] and value==job.get('resumeUrl',job['url'])
        headers = {'User-Agent':f'TubePocket/{VERSION}', 'Accept-Encoding':'identity'}
        if resume:
            headers.update({'Range':f"bytes={job['received']}-",'If-Range':job['etag']})
        if review:
            review.check()
            if probe:
                headers['Range']='bytes=0-0'
        else:
            wait_for_transfer(job)
        timeout = review.timeout(10) if review else 30
        connect = review.connection if review else DirectConnection
        with measure('requestSetupMs'):
            client = connect(url.hostname,timeout=timeout)
        try:
            target = (url.path or '/') + ('?'+url.query if url.query else '')
            with measure('requestSetupMs'):
                client.request('HEAD' if review and not probe else 'GET',target,headers=headers)
                response = client.getresponse()
            status = job['httpStatus'] = response.status
            if status not in (301,302,303,307,308) or not job.get('allowRedirects'):
                try:
                    yield response,value,resume
                except Denied as exc:
                    exc.media = (value,None)
                    raise
                return
            if len(visited)>MAX_DIRECT_REDIRECTS:
                raise Problem(f'HTTP {status} · Too many redirects. Choose a different file')
            locations = response.headers.get_all('Location',[])
            response.close()
            try:
                if len(locations)!=1:
                    raise Problem('Expected one destination')
                # Some file servers leave literal spaces in a download
                # name. Preserve all existing escapes and signed parameters.
                target = locations[0].strip(' ').replace(' ','%20')
                value = hls.resolve(value,target)
            except Problem:
                raise Problem(f'HTTP {status} · Unusable or unsafe redirect. Choose a different file') from None
            if value in visited:
                raise Problem(f'HTTP {status} · File redirect loop. Choose a different file')
            job['redirects'] = len(visited)
            if media_url(value,direct=True).hostname!=url.hostname:
                job['redirectHostChanged'] = True
        except (ConnectionError,TimeoutError,socket.gaierror,ssl.SSLError,http.client.HTTPException) as exc:
            reason='request_timeout' if isinstance(exc,TimeoutError) else 'request_failed'
            raise Problem('Direct connection interrupted',reason=reason,stage='media' if review else 'transfer') from None
        finally:
            client.close()


def direct_length(response):
    if response.getheader('Content-Encoding') not in (None, 'identity'):
        raise Problem('Unsupported response encoding')
    kind = response.headers.get_content_type()
    if kind not in ('video/mp4','video/webm','video/x-m4v','application/octet-stream','binary/octet-stream'):
        raise Problem('Server did not return a direct video')
    length = response.getheader('Content-Length')
    if not re.fullmatch('[0-9]{1,18}',length or '') or int(length)<=0 or response.getheader('Transfer-Encoding'):
        raise Problem('No reliable file length')
    return int(length)


def review_direct(client,value):
    job = dict(url=value,received=0,allowRedirects=True)
    for probe in (False,True):
        with direct_response(job,review=client,probe=probe) as (response,_,_):
            client.check()
            status = response.status
            if status in (401,403,429):
                raise hls.http_failure(response,f'HTTP {status}. Direct request denied',reason='denied')
            if not probe and status in (405,501):
                continue
            if status!=200 and not (probe and status==206):
                raise hls.http_failure(response,f'HTTP {status}. Direct file request failed',reason='http_error')
            if not probe and (not response.getheader('Content-Type') or not response.getheader('Content-Length')):
                continue
            size = direct_length(response)
            content_range = response.getheader('Content-Range')
            if status==206:
                if size!=1 or not re.fullmatch(r'bytes 0-0/[1-9][0-9]{0,17}',content_range or ''):
                    raise Problem('Unexpected probe range')
            elif content_range:
                raise Problem('Unexpected partial response')
            # A server can ignore Range. Never drain a complete video during review.
            if probe and not response.read(1):
                raise Problem('Empty direct file')
            client.check()
            return dict(available=True)


def session_video(value):
    if not discovery.single(value):
        return False
    url=urlsplit(value)
    if discovery.MEDIA.search(url.path):
        return not url.query and source_address(value.rsplit('.',1)[0]) is not None
    # The browser drops this public playlist context before discovery and storage.
    if (discovery.provider(url.hostname)==HOSTS['ph'] and url.path=='/view_video.php'
            and re.fullmatch(r'viewkey=[a-zA-Z0-9]{4,32}&pkey=[0-9]{1,16}',url.query) and '#' not in value):
        value=value.partition('&')[0]
    return source_address(value) is not None


def probe_resolution(client,value):
    # FFprobe receives bounded bytes on stdin, never a remote URL or external references.
    client.check()
    if value in client.refused_urls:
        raise Problem('Previously refused media address')
    url=media_url(value,direct=True)
    connection=client.connection(url.hostname,timeout=client.timeout(8))
    try:
        connection.request('GET',url.path+('?'+url.query if url.query else ''),headers={
            'User-Agent':f'TubePocket/{VERSION}','Range':'bytes=0-1048575','Accept-Encoding':'identity'})
        response=connection.getresponse()
        if response.status in (401,403,429):
            error = hls.http_failure(response,'Resolution request denied',reason='denied')
            error.media = (value,None)
            raise error
        if response.status==503:
            raise hls.http_failure(response,'Resolution temporarily unavailable',reason='http_error')
        if response.status not in (200,206):
            return None
        data=response.read(1048576)
        client.check()
        output=subprocess.run(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','pipe',
            '-format_whitelist','mov,matroska,webm,mpegts','-select_streams','V:0',
            '-show_entries','stream=height','-of','json','pipe:0'],input=data,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,timeout=client.timeout(5))
        height=json.loads(output.stdout)['streams'][0]['height']
        if type(height) is int and 1<=height<=8640:
            return height
    except (OSError,http.client.HTTPException,ValueError,IndexError,KeyError,subprocess.SubprocessError):
        return None
    finally:
        connection.close()



def transfer(job, path, pacer):
    offset = job['received']
    def check_partial(info):
        # A matching ETag validates the remote bytes only. Recheck the local
        # prefix after connecting, before either appending or truncating.
        if (not info or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=offset
                or not job.get('etag') or ('directStamp' in job and file_stamp(info)!=job['directStamp'])):
            job.pop('etag',None)
            raise Problem('Partial file changed. Retry from the beginning')

    if offset:
        check_partial(path.lstat() if path.exists() else None)
    meter = job['meter']
    meter.begin_attempt('direct', 'file')
    with meter.reader(), direct_response(job) as (response,value,resume):
        if response.status in (401, 403, 429):
            raise hls.http_failure(response,f'HTTP {response.status} · Direct request denied',reason='denied')
        if response.status==410:
            raise hls.http_failure(response,'HTTP 410 · Direct file link is gone')
        if response.status == 416 and offset:
            job.pop('etag', None)
            raise Problem('Range rejected. Retry from the beginning')
        if response.status != 200 and not (resume and response.status == 206):
            raise hls.http_failure(response,f'HTTP {response.status} · Direct file request failed')
        length = direct_length(response)
        tag = response.getheader('ETag') or ''
        if response.status == 206:
            # Never concatenate different versions, overlapping ranges or gaps.
            total = job['total']
            expected = f'bytes {offset}-{total-1}/{total}'
            if (response.getheader('Content-Range') != expected or
                    int(length) != total-offset or tag != job['etag']):
                job.pop('etag', None)
                raise Problem('Range mismatch. Retry from the beginning')
            # Append mode would write beyond the reserved tail on a range retry.
            mode = 'r+b'
            job['state'] = 'Resuming'
        else:
            if response.getheader('Content-Range'):
                raise Problem('Unexpected partial response')
            mode = 'r+b' if offset else 'xb'
            job['state'] = 'Restarting · server sent the full file' if offset else 'Downloading'
            total = int(length)
        require_space(path.parent,total-offset)
        with open(path,mode,buffering=0,opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)) as dest:
            if offset:
                check_partial(os.fstat(dest.fileno()))
            if response.status == 200:
                if offset:
                    dest.truncate(0)
                job['received'] = 0
                job['total'] = total
                job['resumeUrl'] = value
                job['etag'] = tag if re.fullmatch(r'"[!#-~]*"', tag) else None
            try:
                if job.get('preallocate'):
                    with meter.measure('diskWriteMs'):
                        reserve_video(dest,job['received'],total)
                dest.seek(job['received'])
                meter.begin(job['received'])
                check_at = job['received']+16*1024*1024
                while job['received'] < total:
                    wait_for_transfer(job)
                    if not job.get('preallocate') and job['received']>=check_at:
                        require_space(path.parent,total-job['received'])
                        check_at = job['received']+16*1024*1024
                    size, delay = pacer.reserve(total - job['received'])
                    with meter.measure('pacingMs'):
                        if job['cancel'].wait(delay):
                            raise Problem('Cancelled')
                    wait_for_transfer(job)
                    with meter.measure('networkReadMs'):
                        part = response.read(size)
                    if not part:
                        raise Problem('Transfer ended early',reason='request_failed')
                    with meter.measure('diskWriteMs'):
                        if dest.write(part)!=len(part):
                            raise Problem('Incomplete disk write')
                    job['received'] += len(part)
                    meter.record(job['received'])
                if complete:=job.get('transferComplete'):
                    complete()
                with meter.measure('diskWriteMs'):
                    os.fsync(dest.fileno())
                job['syncedStage'] = file_stamp(os.fstat(dest.fileno()))
            finally:
                # A retry trusts the actual file length. Never retain unwritten
                # reservation bytes after a cancellation, timeout or failed read.
                if job['received']<total:
                    with meter.measure('diskWriteMs'):
                        dest.truncate(job['received'])
                        job['directStamp'] = file_stamp(os.fstat(dest.fileno()))


def save_measurements(item):
    result = {}
    for key in ('received','total','elapsedMs','bytes','bps','measuredWidth'):
        value = item.get(key)
        if type(value) is int and 0<=value<2**63:
            result[key] = value
    for key in ('selectedHeight','measuredHeight'):
        value = item.get(key)
        if key=='selectedHeight' and value is None:
            result[key] = None
        elif type(value) is int and 1<=value<=8640:
            result[key] = value
    actual = result.get('measuredHeight')
    width = result.get('measuredWidth')
    if 'unverifiedReason' in item:
        result['unverifiedReason'] = metadata_text(item['unverifiedReason'],1024) or 'Media verification failed'
    quality = None if 'unverifiedReason' in result else item.get('verifiedQuality')
    if type(quality) is int and actual and (quality==actual or
            (quality==width==result.get('selectedHeight') and 0<quality<actual)):
        result['verifiedQuality'] = quality
    filename = metadata_text(item.get('filename'),255)
    if filename and filename==item['filename'] and Path(filename).name==filename and '\\' not in filename:
        result['filename'] = filename
    return result


def verified_quality(job,measured):
    height = measured.get('height')
    if type(height) is not int or not 1<=height<=8640:
        return None
    width = measured.get('width')
    if job.get('hls') and type(width) is int and width==job['height'] and 0<width<height:
        # HLS verification accepts transposed dimensions for a portrait variant.
        return width
    return height


SAVE_PAGE_FIELDS=('id','title','description','author','uploader','published','uploaded')


def save_details(job,measured):
    page = page_metadata(job['info'])
    details = {key:page[key] for key in SAVE_PAGE_FIELDS if key in page}
    details.update(job_source(job))
    details.update(save_measurements(dict(job,selectedHeight=job.get('height'),measuredWidth=measured.get('width'),
                                          measuredHeight=measured.get('height'),bytes=measured.get('bytes'),
                                          verifiedQuality=verified_quality(job,measured))))
    stamp = job.get('savedAt')
    if type(stamp) in (int,float) and math.isfinite(stamp):
        details['savedAt'] = stamp
    occurrence = job.get('occurrence')
    if isinstance(occurrence,str) and re.fullmatch('[0-9a-f]{16}',occurrence):
        details['occurrence'] = occurrence
    return details


def restored_details(item,video_id,stamp):
    if (not isinstance(item,dict) or item.get('id')!=video_id
            or type(item.get('savedAt')) not in (int,float) or item['savedAt']!=stamp
            or not isinstance(item.get('occurrence'),str) or not re.fullmatch('[0-9a-f]{16}',item['occurrence'])):
        return None
    page = page_metadata(item)
    result = {key:page[key] for key in SAVE_PAGE_FIELDS if key in page}
    result.update(save_measurements(item),**stored_source(item,video_id))
    result.update(savedAt=stamp,occurrence=item['occurrence'])
    # Only private history holds this pair. Never accept it from a session row,
    # copy it into exported metadata or infer it from today's routing rules.
    path, identity = item.get('savedFolder'), item.get('savedFolderId')
    if (isinstance(path,str) and path.startswith('/') and '\0' not in path
            and '..' not in Path(path).parts and str(Path(path))==path
            and isinstance(identity,str) and re.fullmatch(r'[0-9]+:[0-9]+',identity)):
        if 'savedMount' in item:
            key = item['savedMount']
            if not isinstance(key,str) or not re.fullmatch(r'nfs:[a-f0-9]{64}:'+identity.split(':')[1],key):
                return result
            result['savedMount'] = key
        result.update(savedFolder=path,savedFolderId=identity)
        saved = item.get('savedFileId')
        if (isinstance(saved,list) and len(saved)==5 and all(type(n) is int for n in saved)
                and result.get('filename','').lower().endswith(('.mp4','.m4v','.webm'))):
            if str(saved[0])==identity.split(':')[0]:
                result['savedFileId'] = saved
    if result.get('unverifiedReason') and 'manual' in item:
        result['manual'] = None
        restore_manual(result,item['manual'])
    return result


def sidecar(job, video):
    # Recheck the projection here even if another producer bypassed submit.
    doc = page_metadata(job['info'])
    details = save_details(job,video)
    details.pop('occurrence',None)
    details.pop('sourceWithheld',None)
    if job.get('exportSource') is not True:
        details.pop('sourcePage',None)
        details.pop('originalPage',None)
    doc.update(details)
    measured = {}
    for field in ('height','width','bytes'):
        if type(video.get(field)) is int and 0<=video[field]<2**63:
            measured[field] = video[field]
    duration = video.get('durationSeconds')
    if type(duration) in (float,int) and 0<duration<2**53:
        measured['durationSeconds'] = duration
    for key,pattern in (('codec_name','[A-Za-z0-9_]{1,32}'),('avg_frame_rate','[0-9]{1,16}/[0-9]{1,16}'),
                        ('container','[a-z0-9,]{1,64}')):
        if isinstance(video.get(key),str) and re.fullmatch(pattern,video[key]):
            measured[key] = video[key]
    saved = datetime.datetime.fromtimestamp(details['savedAt'],datetime.timezone.utc) if 'savedAt' in details else datetime.datetime.now(datetime.timezone.utc)
    doc.update(measured=measured,savedUTC=saved.isoformat())
    return json.dumps(doc, ensure_ascii=False, indent=2) + '\n'


def save_json(path, data):
    if not path:
        return
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        try:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def save_history(path, records, details=None):
    # A stable page reference, independent of titles, playlist routes and temporary CDN tokens.
    data = {}
    for key,times in records.items():
        entry = data[key] = {'saved':times}
        slots = (details or {}).get(key,())
        if any(slots):
            entry['details'] = slots
        if not WEB_ID.fullmatch(key) and not any(slot and
                (slot.get('sourceId') or slot.get('sourceWithheld')) for slot in slots):
            entry['url'] = f'https://{HOSTS["sb"]}/{key}/video/'
    save_json(path, data)


def file_identity(info):
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns


def remove_publication(publication, commit, *, before_move=None, effects=None):
    # Work inside the original directory. Move the exact files aside before
    # committing history so a racing replacement is never blindly unlinked.
    library,folder,files = publication
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = open_directory_chain(library,lambda:None) if before_move else os.open(library,flags)
    effects = {} if effects is None else effects
    temp = effects.get('stage') or '.tube-delete-'+secrets.token_hex(12)
    def check(directory,name,expected):
        info = os.stat(name,dir_fd=directory,follow_symlinks=False)
        stamp = file_stamp(info)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or stamp[:len(expected)]!=expected:
            raise Problem('A saved file changed. Check the video and metadata in the download folder.')
        return stamp
    try:
        identity = folder_identity(os.fstat(parent)) if before_move else file_identity(os.fstat(parent))[:2]
        if identity!=folder:
            raise Problem('The original download folder changed. Files kept.')
        for name,expected in files.items():
            check(parent,name,expected)
        os.mkdir(temp,0o700,dir_fd=parent)
        staged = os.open(temp,flags,dir_fd=parent)
        moved = []
        staged_stamps = {}
        try:
            if before_move:
                before_move(parent)
            for name,expected in files.items():
                check(parent,name,expected)
                os.rename(name,name,src_dir_fd=parent,dst_dir_fd=staged)
                moved.append(name)
                effects['moved'] = True
                # Rename changes ctime. Verify identity across the move and
                # record the new stamp for subsequent checks in staging.
                staged_stamps[name] = check(staged,name,expected[:4])
            if not before_move:
                for name in moved:
                    check(staged,name,staged_stamps[name])
                commit()
            else:
                # A single upgrade copy can still be restored if unlink fails.
                name = moved[0]
                check(staged,name,files[name])
                with os.fdopen(os.open(name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=staged),'rb') as file:
                    stamp = file_stamp(os.fstat(file.fileno()))
                    if stamp[:4]!=files[name] or os.listxattr(file.fileno()):
                        raise Problem('Original changed during removal')
                    commit()
                    check_removal_path(staged,name,stamp)
                    check_adjacent_json(parent,name)
                    check(staged,name,files[name])
                    try:
                        os.unlink(name,dir_fd=staged)
                    except OSError:
                        # Own the rollback while the inspected inode is pinned.
                        # Restore without overwriting, and only refresh ctime for
                        # the very file that survived the failed unlink.
                        if file_stamp(os.fstat(file.fileno()))==stamp:
                            os.link(name,name,src_dir_fd=staged,dst_dir_fd=parent,follow_symlinks=False)
                            moved.clear()
                            os.unlink(name,dir_fd=staged)
                            restored = file_stamp(os.fstat(file.fileno()))
                            if restored[:4]==files[name]:
                                check_removal_path(parent,name,restored)
                                effects['restored'] = list(restored)
                        raise
                    moved.clear()
                    # Unlink is irreversible even if persisting it fails.
                    effects['removed'] = True
                    os.fsync(staged)
                    sync_directory('.',parent=parent)
        except (OSError,Problem):
            # Never overwrite a new file that arrived during rollback.
            for name in moved:
                expected = files[name]
                unchanged = (len(expected)==5 and
                             file_stamp(os.stat(name,dir_fd=staged,follow_symlinks=False))==staged_stamps.get(name))
                os.link(name,name,src_dir_fd=staged,dst_dir_fd=parent,follow_symlinks=False)
                os.unlink(name,dir_fd=staged)
                if before_move:
                    restored = file_stamp(os.stat(name,dir_fd=parent,follow_symlinks=False))
                    if restored[:4]==files[name]:
                        check_removal_path(parent,name,restored)
                        effects['restored'] = list(restored)
                elif unchanged:
                    # Only this rollback can renew the in-memory deletion
                    # stamp. An edit to the staged inode leaves approval stale.
                    files[name] = check(parent,name,expected[:4])
            raise
        else:
            for name in moved:
                check(staged,name,staged_stamps[name])
                os.unlink(name,dir_fd=staged)
        finally:
            os.close(staged)
            try:
                os.rmdir(temp,dir_fd=parent)
                if before_move:
                    sync_directory('.',parent=parent)
            except OSError:
                raise Problem(f'File cleanup incomplete. Check {temp} in the original download folder.') from None
    finally:
        os.close(parent)


def prior_saves(library):
    # Only on first upgrade. A deliberately cleared history stays empty.
    records = {}
    if library.is_symlink():
        return records
    for path in library.glob('*.json'):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BODY:
                continue
            doc = json.loads(path.read_text())
            if (not isinstance(doc, dict) or not isinstance(doc.get('id'), str)
                    or not re.fullmatch('[a-zA-Z0-9]{1,64}',doc['id'])
                    or type(doc.get('selectedHeight')) is not int or not isinstance(doc.get('measured'),dict)):
                continue
            when = datetime.datetime.fromisoformat(doc['savedUTC'])
            if not when.tzinfo:
                continue
            for ext in ('.mp4','.m4v','.webm'):
                video = path.with_suffix(ext)
                if (not video.is_symlink() and video.is_file()
                        and video.stat().st_size == doc['measured'].get('bytes')):
                    records.setdefault(doc['id'], []).append(when.timestamp())
                    break
        except (OSError, KeyError, ValueError, TypeError, RecursionError, OverflowError):
            continue
    return records


LOG_CHOICES = {
    'event': ('start','redetect','check_source','check_quality','submit_hls','submit_direct',
              'choose_source','choose_quality','site_sharing','select_hls','hls_settings',
              'transfer_hls','retry_hls','find_stream','select_direct','transfer_direct','retry_direct','tab_close',
              'collect_tabs','review_group','review_playlist','review_pending','review_files'),
    'outcome': ('complete','cancelled','http_error','unavailable','timeout','too_many'),
    'tabLink': ('off','unavailable','unlinked','linked','ambiguous','unconfirmed','changed',
                'requested','stayed_open','no_receipt','check_failed','skipped'),
    'trigger': ('automatic','button','menu','playback','quality'),
    'result': ('failed','ready','qualities','queued','skipped','saved'),
    'stage': (*hls.REQUEST_STAGES,'queue','preparation','recheck','media','assembly','verification','publication',
              'direct_file','page','source_list','transfer'),
    'track': ('video','audio'),
    'videoFormat': ('mov','mpegts'),
    'audioFormat': ('mov','mpegts'),
    'assembly': tuple(hls.ASSEMBLY_ERRORS),
    'timingMode': ('packet','segments','aac','rate'),
    'codec': tuple(hls.CODECS),
    'reason': ('denied','redirect','http_error','partial','encoding','invalid_gzip','size_limit',
               'encrypted','unsupported_tag','incomplete_vod','no_variant','no_height',
               'malformed_attribute','duplicate_attribute','unsupported_attribute',
               'invalid_address','unsafe_address','invalid_reference','recursive_reference',
               'invalid_utf8','invalid_header','malformed_playlist','unexpected_resource',
               'variant_limit','track_limit','missing_resource','unsupported_variant',
               'invalid_rendition','changing_map','invalid_duration','duplicate_tag',
               'incomplete_playlist','repeated_resource','mixed_playlist','missing_audio',
               'invalid_choices','host_limit','request_timeout','invalid_length','nested_master',
               'track_mismatch','request_failed','offline','refused','playlist_changed','incomplete_segment',
               'transfer_failed','cancelled','below_minimum','assembly_failed','verification_failed',
               'height_mismatch','video_codec','audio_codec','duration_mismatch','start_mismatch',
               'invalid_timing','packet_timing','incomplete_timeline','incomplete_audio','processing_timeout'),
    'tag': hls.REPORT_TAGS,
    'attribute': hls.REPORT_ATTRIBUTES,
    'encoding': ('br','deflate','zstd','gzip','unknown')
}
LOG_RANGES = {'sources':(0,64),'source':(1,64),'line':(1,hls.MAX_PLAYLIST),
              **{key:(0,86400000) for key in ('readMs','networkMs','paceMs','renderMs','submissionMs',
                                                'firstReadyMs','destinationMs','reviewRequests','destinationChecks','reviewRetries')},
              'probed':(0,65535),'total':(0,250),'reviewed':(0,250),'streamOnly':(0,65535),'multiple':(0,250),
              'noFile':(0,250),'reused':(0,250),'skipped':(0,250),'missingPages':(0,250),
              'redirects':(1,MAX_DIRECT_REDIRECTS),'measuredWidth':(1,99999),
              'directRows':(0,250),'directFiles':(0,250),'playbackSources':(0,16),
              'activePlayers':(0,250),'players':(0,250),
              'status':(100,599),'segments':(1,2*hls.MAX_SEGMENTS),'added':(0,250),
              'session':(0,2**32-1),'step':(1,65536),'variant':(1,hls.MAX_VARIANTS),
              'retries412':(0,3),'elapsedMs':(0,86400000),'attempt':(1,65536),
              'segment':(1,hls.MAX_SEGMENTS),'segmentsDone':(0,2*hls.MAX_SEGMENTS),'hlsParallel':(1,10),
              'ffmpegExit':(-255,255),'aacRateHz':(8000,96000),'audioFrames':(1,hls.MAX_SECONDS*96000//hls.AAC_SAMPLES+1),
              **{key:(-1000*hls.MAX_SECONDS,1000*hls.MAX_SECONDS)
                 for key in ('deltaMs','aacPeakMs','aacEndMs','aac48PeakMs','sourceGapMs','sourceDriftMs')}}


def log_entry(data, now, limit=250):
    # Never serialize a request, a playlist line or exception text. Validate
    # again here because the paired client is outside the helper process.
    def height(value):
        return type(value) is int and 1<=value<=8640
    def direct(choice):
        return (isinstance(choice,dict) and set(choice)=={'row','via','height','codec','selected'} and
                type(choice['row']) is int and 1<=choice['row']<=limit and
                choice['via'] in ('Player','Link','Player list','Page script','JSON-LD','Open Graph') and
                (choice['height'] is None or height(choice['height'])) and
                choice['codec'] in (None,'av1','hevc','h264','vp9') and type(choice['selected']) is bool)
    if 'event' not in data:
        raise Problem('Missing troubleshooting event')
    fields = {}
    for key,value in data.items():
        if key in ('op','approved'):
            continue
        if key in LOG_CHOICES:
            valid = isinstance(value,str) and value in LOG_CHOICES[key]
        elif key in LOG_RANGES:
            low,high = LOG_RANGES[key]
            if high==250:
                high=max(high,limit)
                if data['event']=='review_files' and key in ('total','reviewed','reused'):
                    high = max(high,2*CANDIDATES_PER_ROW*limit)
            valid = type(value) is int and low<=value<=high
        elif key in ('decoded','direct','height','measuredHeight'):
            valid = value is None or height(value)
        elif key=='heights':
            valid = isinstance(value,list) and len(value)<=hls.MAX_VARIANTS and all(map(height,value))
        elif key=='directChoices':
            valid = isinstance(value,list) and len(value)<=16 and all(map(direct,value))
        elif key in ('playback','preload','shareOrigin','reserveDisk','autoHls','retryHls','selected','override',
                    'sentOrigin','otherHost','hasQuery','playlistQuery','resumable','gone',
                    'redirectHostChanged','retried410','timingRetry'):
            valid = type(value) is bool
        else:
            raise Problem('Unknown troubleshooting field')
        if not valid:
            raise Problem(f'Invalid troubleshooting field {key}')
        fields[key] = value
    stamp = datetime.datetime.fromtimestamp(now,datetime.timezone.utc).isoformat(timespec='seconds')
    record = dict(log='TubePocket',version=VERSION,timeUTC=stamp,**fields)
    return (json.dumps(record,separators=(',',':'))+'\n').encode()


def write_report(path, entry):
    # Never follow links or append to an unrelated file in the install folder.
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_APPEND | os.O_NONBLOCK
    try:
        created = False
        try:
            fd = os.open(path,flags)
        except FileNotFoundError:
            if entry is None:
                return
            fd = os.open(path,flags | os.O_CREAT | os.O_EXCL,0o600)
            created = True
        with os.fdopen(fd,'r+b',buffering=0) as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or
                    info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600):
                raise Problem('Check ownership and permissions of TubePocket-debug.log')
            prefix = b'{"log":"TubePocket",'
            if not created and stream.read(len(prefix))!=prefix:
                raise Problem('Unrecognized TubePocket-debug.log. Move it aside first')
            if entry is None:
                path.unlink()
            elif info.st_size+len(entry)>MAX_LOG_BYTES:
                raise Problem('Troubleshooting log full. Use Settings → Privacy & diagnostics → Clear troubleshooting log to continue')
            elif stream.write(entry)!=len(entry):
                raise Problem('Incomplete troubleshooting log entry. Check disk space')
    except OSError:
        raise Problem('Cannot access TubePocket-debug.log. Check the installation folder') from None


def session_row(item, completed=False):
    # Never serialize a job, a status response or a capability to act on a file.
    key, height = item['id'], item['height']
    if not re.fullmatch('[a-zA-Z0-9]{1,64}',key) or (
            height is not None and (type(height) is not int or not 1<=height<=8640)):
        raise ValueError('Invalid saved selection')
    title = re.sub(r'https?://\S+', '', item.get('title',''), flags=re.I)
    row = dict(id=key,height=height,title=(metadata_text(title,500) or '')[:320])
    row.update(stored_source(item.get('info',item),key))
    if not completed:
        try:
            if 'editedTags' in item:
                row['editedTags'] = checked_edited_tags(item['editedTags'])
            if 'playlistMeta' in item:
                row['playlistMeta']=playlist_context(item['playlistMeta'])
        except Problem as exc:
            raise ValueError('Invalid saved tag or playlist context') from exc
        if 'fixedQuality' in item:
            fixed=item['fixedQuality']
            if type(fixed) is not bool or (fixed and height is None):
                raise ValueError('Invalid saved resolution preference')
            row['fixedQuality']=fixed
    if completed:
        occurrence = item.get('occurrence')
        if isinstance(occurrence,str) and re.fullmatch('[0-9a-f]{16}',occurrence):
            row['occurrence'] = occurrence
        filename = item['filename']
        saved = item['savedAt']
        if (not isinstance(filename,str) or not filename or Path(filename).name!=filename
                or type(saved) not in (int,float) or not math.isfinite(saved)):
            raise ValueError('Invalid saved file')
        row.update(filename=filename,savedAt=saved)
        # Keep display-only outcomes with this occurrence. Never restore a
        # candidate token or an instruction to remove a file.
        outcomes = item.get('cleanup')
        if 'occurrence' in row and isinstance(outcomes,list) and 0<len(outcomes)<=2*CANDIDATES_PER_ROW:
            clean = []
            for outcome in outcomes:
                if not isinstance(outcome,dict):
                    break
                path,result = outcome.get('path'),outcome.get('result')
                if (not isinstance(path,str) or not path.startswith('/') or '\0' in path or '://' in path
                        or not metadata_text(result,1024) or not (
                            result=='Removed after verified upgrade' or result.startswith(('Kept · ','Removal pending · ')))):
                    break
                clean.append(dict(path=path,result=result))
            else:
                row['cleanup'] = clean
        if type(item['number']) is not int or item['number']<1:
            raise ValueError('Invalid saved queue number')
        for field in ('number','received','total','elapsedMs','transferMs','processingMs','recoveryMs','measuredWidth','measuredHeight','segments','bps'):
            value = item.get(field)
            if value is not None:
                if type(value) is not int or value<0:
                    raise ValueError('Invalid saved measurement')
                row[field] = value
        times = item.get('stageTimes')
        if isinstance(times,dict):
            row['stageTimes'] = {k:ms for k,ms in times.items()
                                 if k in ('waiting','assembly','verify','tags','tagged','publish','copy','cleanup')
                                 and type(ms) is int and 0<=ms<2**53}
        audio = item.get('audioEvidence')
        if isinstance(audio,dict):
            fields = ('aacRateHz','audioFrames','deltaMs','sourceGapMs','sourceDriftMs')
            measured = {key:audio[key] for key in fields if type(audio.get(key)) is int
                        and LOG_RANGES[key][0]<=audio[key]<=LOG_RANGES[key][1]}
            if 'aacRateHz' in measured and 'audioFrames' in measured:
                tail,drift = audio.get('acceptedTailUs'),audio.get('acceptedDriftUs')
                if type(tail) is int and 0<tail<=round(hls.AAC_SAMPLES*1_000_000/measured['aacRateHz']):
                    measured['acceptedTailUs'] = tail
                if type(drift) is int and 0<abs(drift)<=round(hls.MAX_VERIFIED_AAC_DRIFT*1_000_000):
                    measured['acceptedDriftUs'] = drift
                if 'acceptedTailUs' in measured or 'acceptedDriftUs' in measured:
                    row['audioEvidence'] = measured
        for flag in ('resumed','retried410','timingRetry'):
            if item.get(flag) is True:
                row[flag] = True
        notes = item.get('state','').split(' · ')
        row['state'] = ' · '.join(note for note in notes if note in (
            'Saved','Saved video','metadata failed','tags embedded',
            'tag embedding failed, original kept','corrected AAC rate to 48 kHz','corrected packet timestamps')
            or note=='Verified source timing'
            or re.fullmatch(r'audio starts [+-][0-9]{1,3} ms and ends [+-][0-9]{1,4} ms relative to video',note)
            or re.fullmatch(r'verified source audio ended (?:[0-9]{1,3}|[12][0-9]{3}|3000) ms earlier',note)
            or re.fullmatch(r'verified alternative source at [1-9][0-9]{0,3}p',note)) or 'Saved'
    return row


def session_data(jobs, pending, completed, paused, seen):
    choices = {}
    for item in jobs:
        row = session_row(item)
        choices[row['id']] = dict(row,lastSave=seen(row['id']))
    for item in pending:
        choices.setdefault(item['id'],dict(session_row(item),lastSave=seen(item['id'])))
    return dict(version=1,choices=list(choices.values()),paused=paused,
                completed=[session_row(item,True) for item in completed])


def capture_session():
    status = client(pairing_key(),'status')
    if status.get('helperVersion'):
        if status.get('sessionError'):
            raise Problem('Check private/session.json before upgrading')
        print(f"Current helper {status['helperVersion']} saves automatically · "
              f"{len(status['jobs'])} jobs · {len(status['pending'])} awaiting review · "
              f"{len(status['completed'])} completed")
        print('No older session captured. After the old helper exits, its in-memory display is unavailable.')
        return
    path = PRIVATE/'session.json'
    data = session_data(status['jobs'],status.get('pending',[]),status['completed'],
                        status['paused'],status['seen'].get)
    if path.exists():
        if json.loads(path.read_text())!=data:
            raise Problem('A different private/session.json already exists. Keep a backup before replacing it')
    else:
        save_json(path,data)
    print(f"Session saved · Queue {len(data['choices'])} · Completed {len(data['completed'])}")


SUBMISSION_LIMIT = 4096


def review_id(value):
    return isinstance(value,str) and bool(re.fullmatch('[a-zA-Z0-9-]{16,64}',value))


def validate_draft(draft):
    """Only display data and choices may survive. Never serialize a live review object."""
    if draft is None:
        return
    def require(ok):
        if not ok:
            raise Problem('Invalid or newer review draft. Keep the existing draft and check the script version.')

    def fields(item,names):
        require(isinstance(item,dict) and set(item)<=set(names.split()))
        for key,value in item.items():
            if key in ('tags','heights','base','omitted','removed','keys','copies','items','rows',
                       'dismissed','submitted','batchTags','itemTags','upgrades','submissions','refused','attentionPages'):
                require(isinstance(value,list))
            elif key not in ('info','edit') and not (item is draft and key=='playlist'):
                require(not isinstance(value,(list,dict)))

    def strings(items):
        require(isinstance(items,list) and all(isinstance(s,str) for s in items))

    def safe(value,field='',depth=0):
        require(depth<10)
        if isinstance(value,dict):
            for key,v in value.items():
                safe(v,key,depth+1)
        elif isinstance(value,list):
            for v in value:
                safe(v,field,depth+1)
        elif field in ('sourcePage','attentionPages'):
            require(value is None or source_address(value) is not None)
        elif field in ('path','destination'):
            require(isinstance(value,str) and value.startswith('/') and '\x00' not in value and '://' not in value)
        elif isinstance(value,str):
            require(not value or metadata_text(value,8192) is not None or (
                len(value)<200 and re.fullmatch(r'\["[a-zA-Z0-9]{1,64}",(?:"[a-zA-Z0-9]{1,64}"|null)\]',value)))
        elif isinstance(value,float):
            require(math.isfinite(value))

    fields(draft,'version id sourcePage mode merged inProgress reported partial playlist items rows '
                 'previouslyDownloaded reviewAll '
                 'dismissed submitted batchTags itemTags upgrades submissions refused attentionPages')
    require(type(draft.get('version')) is int and draft['version']==1 and review_id(draft.get('id')))
    require(draft.get('mode') in ('page','group','tabs','saved'))
    require(isinstance(draft.get('items'),list) and isinstance(draft.get('rows'),list))
    if draft.get('playlist') is not None:
        fields(draft['playlist'],'title tags')
        strings(draft['playlist'].get('tags',[]))
    for item in draft['items']:
        fields(item,'sourcePage id title height fixedQuality done')
    if 'previouslyDownloaded' in draft or 'reviewAll' in draft:
        skipped = draft.get('previouslyDownloaded',0)
        review_all = draft.get('reviewAll',False)
        require(draft['mode']=='page' and type(skipped) is int and type(review_all) is bool)
        require(0<=skipped<=sum(item.get('done') is True for item in draft['items']))
        require(not (skipped and review_all))
    for row in draft['rows']:
        fields(row,'info height quality checked ignored destination error sourceUnavailable')
        if 'sourceUnavailable' in row:
            require(type(row['sourceUnavailable']) is bool)
            if row['sourceUnavailable']:
                require(row.get('error') is True and row.get('checked') is False)
        fields(row.get('info'),'id sourceId sourcePage title author site duration tags heights multiple sourceWithheld playlist')
        require(isinstance(row['info'].get('id'),str))
        require(all(type(height) is int and 1<=height<=8640 for height in row['info'].get('heights',[])))
        if 'tags' in row['info']:
            strings(row['info']['tags'])
    refused = set()
    for pair in draft.get('refused',[]):
        require(isinstance(pair,list) and len(pair)==2)
        provider,status = pair
        require(isinstance(provider,str) and provider in discovery.PROVIDERS and provider not in refused)
        require(type(status) is int and status in (401,403,407,429,451,503))
        refused.add(provider)
    for key in ('dismissed','submitted','attentionPages'):
        strings(draft.get(key,[]))
    for name in ('batchTags','itemTags','upgrades','submissions'):
        require(isinstance(draft.get(name,[]),list))
    for entry in itertools.chain(draft.get('batchTags',[]),draft.get('itemTags',[])):
        require(isinstance(entry,list) and len(entry)==2 and isinstance(entry[0],str))
        tags = entry[1]
        fields(tags,'tags omitted removed base edit')
        for key in ('tags','base','removed','omitted'):
            strings(tags.get(key,[]))
        if 'edit' in tags:
            fields(tags['edit'],'mode tags')
            strings(tags['edit'].get('tags'))
    for upgrade in draft.get('upgrades',[]):
        fields(upgrade,'key selected copies')
        require(isinstance(upgrade.get('copies'),list))
        for copy in upgrade['copies']:
            fields(copy,'path selected')
    for submission in draft.get('submissions',[]):
        fields(submission,'id keys')
        require(review_id(submission.get('id')))
        strings(submission.get('keys'))
    safe(draft)


def restored_receipts(data):
    receipts = data.get('reviewReceipts',{})
    if not isinstance(receipts,dict) or len(receipts)>SUBMISSION_LIMIT:
        raise ValueError('Invalid receipt history')
    for key,receipt in receipts.items():
        if (not review_id(key) or set(receipt)!={'digest','accepted'}
                or not re.fullmatch('[a-f0-9]{64}',receipt['digest']) or not isinstance(receipt['accepted'],list)):
            raise ValueError('Invalid receipt')
        used = set()
        for row in receipt['accepted']:
            if (set(row)!={'index','ticket'} or type(row['index']) is not int or row['index']<0
                    or row['index'] in used or not re.fullmatch('[a-f0-9]{16}',row['ticket'])):
                raise ValueError('Invalid accepted row')
            used.add(row['index'])
    return receipts


def recovery_destination(value):
    if not isinstance(value,dict):
        raise ValueError('Missing destination')
    path,key = value['path'],value['folderId']
    if (not isinstance(path,str) or not path.startswith('/') or '\0' in path or '://' in path
            or key is not None and (not isinstance(key,str) or
            not re.fullmatch(r'(?:nfs:[0-9a-f]{64}|[0-9]+):[0-9]+',key))):
        raise ValueError('Invalid recovery folder')
    return dict(path=path,folderId=key)


class RefusedAddresses:
    # Recovery needs membership only. A signed address must never reach disk.
    def __init__(self,digests=()):
        self.digests = set(digests)

    def __contains__(self,address):
        return isinstance(address,str) and hashlib.sha256(address.encode()).hexdigest() in self.digests

    def add(self,address):
        self.digests.add(hashlib.sha256(address.encode()).hexdigest())

    def update(self,addresses):
        for address in addresses:
            self.add(address)

    def __bool__(self):
        return bool(self.digests)

    def copy(self):
        return RefusedAddresses(self.digests)


FROZEN_SETTINGS = ('minimum','metadata','pattern','nameLimit','embeddingMode','exportSource',
                   'unverifiedMode','temporaryFolder','preallocate','hlsParallel')


def original_instruction(copy):
    return dict(copy_record(copy),sidecar=list(copy.hit.sidecar) if copy.hit.sidecar else None)


def restored_originals(saved,record):
    # Bind the complete directory chain and both stamps to the inspected digest.
    parsed = {}
    restore_manual(parsed,dict(version=1,accepted=False,originals=saved))
    if 'manual' not in parsed or len(saved)!=len(record['copies']):
        raise ValueError('Invalid saved originals')
    copies = []
    for entry,approval in zip(saved,record['copies']):
        root = entry['root']
        path = Path(entry['path'])
        parts = (root['path'],*path.parent.relative_to(root['path']).parts)
        if len(parts)!=len(entry['folders']):
            raise ValueError('Invalid original directory')
        directory = None
        for part,identity in zip(parts,entry['folders']):
            directory = ComparisonDirectory(part,identity,directory)
        sidecar = entry['sidecar']
        if sidecar is not None and (not isinstance(sidecar,list) or len(sidecar)!=5 or
                                    any(type(n) is not int for n in sidecar)):
            raise ValueError('Invalid original sidecar')
        hit = ComparisonFile(directory,path.name,tuple(entry['stamp']),tuple(sidecar) if sidecar else None)
        copy = UpgradeCopy(root,hit,entry['quality'])
        if approval!=dict(path=copy.path,quality=copy.quality,stamp=review_stamp(hit,root)):
            raise ValueError('Original evidence changed')
        copies.append(copy)
    return copies


def recovery_copies(job):
    return [dict(path=c.path,stamp=review_stamp(c.hit,c.root),quality=c.quality) for c in job['upgradeCopies']]


def restored_recovery(data, *, isolate=False):
    saved = data.get('recovery',dict(version=1,rows=[]))
    if (set(saved)!={'version','rows'} or type(saved['version']) is not int or saved['version']!=1
            or not isinstance(saved['rows'],list)):
        raise ValueError('Invalid recovery version')
    records = {}
    for row in saved['rows']:
        try:
            key = row['id']
            if not isinstance(key,str) or not re.fullmatch('[a-zA-Z0-9]{1,64}',key):
                raise ValueError('Invalid recovery ID')
            if (key in records or not review_id(row['batchId']) or
                    row['state'] not in ('approved','waiting','paused','failed','interrupted','saved') or
                    set(row)-{'id','batchId','destination','state','copies','remove','upgrade','mode',
                              'override','folderRepeat','audio','minimum'} or
                    any(type(row[k]) is not bool for k in ('upgrade','remove','override','folderRepeat') if k in row)
                    or row.get('mode') not in (None,'repeat','upgrade')
                    or type(row['minimum']) is not int
                    or 'audio' in row and (not isinstance(row['audio'],list) or len(row['audio'])!=2
                        or any(v not in (None,'') and metadata_text(v,500)!=v for v in row['audio']))
                    or recovery_destination(row['destination'])!=row['destination']):
                raise ValueError('Invalid recovery selection')
            copies = row.get('copies',[])
            if (not isinstance(copies,list) or len(copies)>2*CANDIDATES_PER_ROW
                    or bool(copies)!=row.get('upgrade',False) or bool(copies)!=('remove' in row)):
                raise ValueError('Invalid recovery copies')
            for copy in copies:
                if (set(copy)!={'path','stamp','quality'} or not copy['path'].startswith('/')
                        or '\0' in copy['path'] or '://' in copy['path'] or not re.fullmatch('[0-9a-f]{64}',copy['stamp'])
                        or type(copy['quality']) is not int or not 1<=copy['quality']<=8640):
                    raise ValueError('Invalid recovery file')
            records[key] = row
        except (ValueError, KeyError, TypeError, AttributeError):
            if not isolate:
                raise
            if isinstance(row,dict) and isinstance(row.get('id'),str):
                records[row['id']] = None
    return records


class EqualCopy(Problem):
    """This height is ineligible but a higher representation may qualify."""


class NoReplacement(Problem):
    """The public page was checked, but all candidates failed review."""


STABLE_LAUNCHER = Path('/usr/lib/tubepocket/stable.py')


def update_settings(data):
    """Only run fixed commands from the native package, never browser text."""
    action = data.get('action')
    commands = {'status': ['status'], 'check': ['check'], 'apply': ['apply'],
                'return-to-stable': ['return-to-stable'],
                'enable': ['set-automatic','on'], 'disable': ['set-automatic','off']}
    if not isinstance(action,str) or action not in commands:
        raise Problem(f"Update action received {str(action)[:32]!r}. Choose {', '.join(commands)}")
    if action!='status' and data.get('approved') is not True:
        raise Problem('Confirm the update action under Settings → Updates')
    if not STABLE_LAUNCHER.is_file():
        if action!='status':
            raise Problem('Install the native package to manage stable updates')
        return dict(state='launcher-update-required',installedVersion=VERSION,devId=BUILD or None,
                    message='Install the native TubePocket package to manage stable updates.',
                    automatic=None,history=[])
    args = ['/usr/bin/python3','-I','-B',str(STABLE_LAUNCHER),'--root',str(ROOT),*commands[action]]
    if action=='status' and data.get('browserVersion')==DISPLAY_VERSION and not BUILD:
        args.extend(['--browser-version',VERSION])
    launch = action in ('check','apply','return-to-stable')
    if launch:
        # An updater in the helper service's cgroup would be killed when
        # shutting down the very helper that requested the replacement.
        args = ['/usr/bin/systemd-run','--user','--quiet','--collect','--on-active=2s',
                '--property=StandardOutput=null','--property=UMask=0077',*args]
    try:
        result = subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,
                                timeout=5,check=True)
        if launch:
            return dict(scheduled=True)
        return json.loads(result.stdout)
    except (OSError,ValueError,subprocess.SubprocessError):
        raise Problem('Open TubePocket from Applications to check the update service and repair setup') from None


@dataclass
class SiteHold:
    reason: str
    attempt: int = 0
    until: float = 0
    server_until: float = 0
    manual: bool = False
    preferred: str | None = None
    trial: str | None = None
    refused: set = field(default_factory=set)
    durable: bool = False
    revision: str = field(default_factory=lambda:secrets.token_hex(8))


class Queue:
    def __init__(self, library=None, fetch=transfer, prefs=None, clock=time.time, browser=firefox_running,
                 on_demand=False, debug_path=None, monotonic=time.monotonic, random_fraction=random.random):
        self.monotonic = monotonic
        self.random_fraction = random_fraction
        self.scan_guard = threading.Lock()
        self.scan_revoked = threading.Event()
        self.scan_checks = FolderChecks()
        self.embedded_checks = FolderChecks()
        self.embedded_cache = EmbeddedCache(prefs.with_name('comparison-index.sqlite3') if prefs else None)
        self.folder_runs = {}
        self.next_index = 0
        self.delivery_checks = FolderChecks()
        self.temporary_checks = FolderChecks()
        self.scanned_storage = set()
        self.name_cache = None
        self.candidate_reviews = {}
        self.manual_reviews = {}
        self.cleanup_lock = threading.Lock()
        self.candidate_inspections = 0
        self.file_reviews = InspectionStore(prefs.with_name('file-reviews.sqlite3') if prefs else None)
        self.legacy_panel = False
        self.candidate_opens = {}
        self.candidate_tokens = {}
        self.tagging = threading.Lock()
        self.folder_version = secrets.token_hex(8)
        self.route_version = secrets.token_hex(8)
        self.route_previews = {}
        self.on_demand = on_demand
        self.debug_path = debug_path
        self.log_guard = threading.Lock()
        self.library = library
        self.default_folder = None
        self.observed_folder = None
        self.folder_error = None
        self.refresh_at = 0
        self.fetch = fetch
        self.pacer = Pacer()
        self.guard = threading.RLock()
        self.config = settings(dict(minimum=720, parallel=2, kib=0, metadata=True))
        self.source_export_epoch = 0
        self.failed = {}
        self.events = deque(maxlen=100)
        self.serial = 0
        self.batch_saved = 0
        self.browser = browser
        self.browser_hold = None
        self.next_poll = 0
        self.idle_since = None
        self.pending_error = False
        self.pending_path = prefs.with_name('pending.json') if prefs else None
        self.pending = {}
        if self.pending_path and self.pending_path.exists():
            try:
                pending = json.loads(self.pending_path.read_text())
            except (OSError,ValueError,RecursionError):
                raise Problem('Cannot read private/pending.json. Check the saved queue') from None
            if not isinstance(pending,dict):
                raise Problem('Invalid private/pending.json. Expected video IDs and heights from 1 to 8640 or null')
            for key,height in pending.items():
                if re.fullmatch('[a-zA-Z0-9]{1,64}',key):
                    self.pending[key] = height if type(height) is int and 1<=height<=8640 else None
        self.solo = None
        self.recent = set()
        self.active = {}
        self.capacity = threading.Condition(self.guard)
        self.recoveries = deque()
        self.site_holds = {}
        self.waiting = deque()
        self.history = deque(maxlen=100)
        self.publications = {}
        self.publishing = {}
        self.cleanup_pending = {}
        self.cleanup_replay = deque()
        self.cleanup_running = False
        # Only successful, explicitly linked attempts get a short-lived receipt.
        self.receipts = deque(maxlen=500)
        self.clock = clock
        self.wall_offset = clock()-monotonic()
        self.choices = {}
        self.reviewing = 0
        self.requests_in_flight = 0
        self.review_until = 0
        self.page_starts = {}
        self.server_waits = {}
        # Slow artwork must never occupy either of the two media review slots.
        self.thumbnail_slots = threading.BoundedSemaphore(3)
        self.permission_epoch = 0
        self.records_path = prefs.with_name('history.json') if prefs else None
        self.records = {}
        self.details = {}
        self.seen_version = secrets.token_hex(16)
        self.history_counts_cache = None
        self.history_error = False
        if self.records_path:
            if self.records_path.exists():
                raw = json.loads(self.records_path.read_text())
                if not isinstance(raw, dict) or not all(isinstance(item, dict) for item in raw.values()):
                    raise Problem('Check the private history.json file before restarting')
                self.records = {key:item.get('saved') for key,item in raw.items()}
                if any(
                        not re.fullmatch('[a-zA-Z0-9]{1,64}',key) or not isinstance(times,list)
                        or not times or not all(type(t) in (int,float) and math.isfinite(t) for t in times)
                        for key,times in self.records.items()):
                    raise Problem('Invalid private history. Check history.json before restarting')
                for key, entry in raw.items():
                    slots = entry.get('details')
                    if slots is None:
                        continue
                    if not isinstance(slots,list) or len(slots)!=len(self.records[key]):
                        raise Problem('Invalid private save metadata. Check history.json before restarting')
                    self.details[key] = [restored_details(slot,key,stamp) if slot is not None else None
                                         for slot,stamp in zip(slots,self.records[key])]
            else:
                self.records = prior_saves(library or LIBRARY)
                save_history(self.records_path, self.records)
        self.stopping = False
        self.paused = False
        self.prefs = prefs
        # These private generations survive a revoke, restart and later regrant.
        self.grants = {scope:'0'*32 for scope in ('rights','copies','export')}
        if prefs and prefs.exists():
            saved_settings = json.loads(prefs.read_text())
            self.config = settings(saved_settings)
            if '_queueGrants' in saved_settings:
                grants = saved_settings['_queueGrants']
                if not isinstance(grants,dict) or set(grants)!=set(self.grants) or not all(map(review_id,grants.values())):
                    raise Problem('Invalid saved queue permissions in private/limits.json')
                self.grants = grants
            self.pacer.set_rate(self.config['kib'])
        for slots in self.details.values():
            for slot in slots:
                restore_mount(slot,self.config['compareFolders'])
        self.embedded_cache.store.retain_roots(self.config['compareOptions'])
        self.session_path = prefs.with_name('session.json') if prefs else None
        self.session_error = False
        self.last_session = None
        self.admission = threading.Lock()
        self.review_receipts = {}
        self.recovery_records = {}
        self.legacy_resume = set()
        self.saved_instructions = {}
        self.persistent_stage = None
        self.recovery_epoch = secrets.token_hex(16)
        self.recovery_stage = None
        self.draft_path = prefs.with_name('review-draft.json') if prefs else None
        self.draft = None
        self.draft_error = False
        # A helper may sleep after a tab reads an empty draft and before
        # the first edit. A persisted save or discard always rotates this.
        self.draft_revision = '0'*32
        if self.draft_path and self.draft_path.exists():
            try:
                saved = json.loads(self.draft_path.read_text())
                if (set(saved)!={'version','revision','draft'} or saved['version']!=1
                        or not review_id(saved['revision'])):
                    raise ValueError
                validate_draft(saved['draft'])
                self.draft,self.draft_revision = saved['draft'],saved['revision']
            except (OSError,ValueError,TypeError,KeyError,RecursionError,Problem):
                self.draft_error = True
        self.pending_titles = {}
        self.pending_sources = {}
        self.pending_tags = {}
        self.pending_preferences = {}
        if self.session_path and self.session_path.exists():
            try:
                self.restore_session(json.loads(self.session_path.read_text()))
            except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError, AttributeError):
                self.session_error = True
                self.session_path = None  # Keep unreadable or newer data for recovery.

    def last_save(self, key):
        return max(self.records[key]) if key in self.records else None

    def quality_history(self):
        # A batch and unchanged status polls reuse the summary until a save, delete or clear.
        if getattr(self,'quality_version',None)==self.seen_version:
            return self.quality_snapshot
        result = {}
        owners = {}
        revisions = {}
        for key,times in self.records.items():
            slots = self.details.get(key,())
            known = [s for s in slots if s and s.get('verifiedQuality') is not None]
            sources = {s['sourceId'] for s in slots if s and s.get('sourceId')}
            for source in sources:
                owners.setdefault(source,[]).append(key)
            # Include occurrence IDs so equal clock readings cannot conceal replacement.
            revision = hashlib.sha256(json.dumps([times,slots],sort_keys=True).encode()).hexdigest()
            revisions[key] = revision
            prior = result[key] = dict(highest=max((s['verifiedQuality'] for s in known),default=None),
                unknown=len(known)!=len(times),revision=revision,
                ambiguous=len(sources)>1 or any(s and s.get('multiple') for s in slots))
            if sources:
                # An older safe locator remains reopenable after later advisory evidence.
                pages = {}
                for slot in slots:
                    if slot and slot.get('sourcePage'):
                        source = stored_source(slot,key)
                        if source.get('sourcePage'):
                            pages[source['sourcePage']] = source
                if len(sources)==1:
                    prior['sourceId'] = next(iter(sources))
                    if pages:
                        prior.update(next(reversed(pages.values())))
                else:
                    prior['sourceIds'] = sorted(sources)
                if len(sources)>1 and pages:
                    prior['sourcePages'] = list(pages)
        for source,keys in owners.items():
            if len(keys)>1:
                membership = hashlib.sha256(''.join(revisions[k] for k in sorted(keys)).encode()).hexdigest()
                for key in keys:
                    result[key]['ambiguous'] = True
                    result[key]['revision'] = hashlib.sha256((result[key]['revision']+membership).encode()).hexdigest()
        self.saved_providers = {}
        for key,entry in result.items():
            if identity:=provider_key(entry):
                self.saved_providers.setdefault(identity,key)
        self.quality_snapshot = result
        self.quality_version = self.seen_version
        return result

    def playlist_history(self,data):
        pages = data.get('pages')
        with self.guard:
            if (self.stopping or not self.config['rights'] or data.get('version')!=3
                    or data.get('approved') is not True):
                raise Problem('Confirm permission before reviewing media')
            if (not isinstance(pages,list) or len(pages)>self.config['maxReview']
                    or any(not isinstance(page,str) for page in pages)):
                raise Problem(f'Expected playlist pages within the limit in {REVIEW_LIMIT_SETTING}')
            if not self.config['skipSavedPlaylistVideos'] or self.history_error:
                return dict(previouslyDownloaded=[])
            history = self.quality_history()
            by_source, by_provider = {}, {}
            for key,prior in history.items():
                for source in prior.get('sourceIds',(prior.get('sourceId'),)):
                    if source:
                        by_source.setdefault(source,set()).add(key)
                for page in prior.get('sourcePages',(prior.get('sourcePage'),)):
                    if page and page.startswith('https://') and (identity:=discovery.playlist_video_identity(urlsplit(page))):
                        by_provider.setdefault(identity,set()).add(key)
            saved = []
            for index,page in enumerate(pages):
                url = source_address(page)
                if not url or discovery.playlist_alias(url):
                    continue
                source = hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
                identity = discovery.playlist_video_identity(url) if url.scheme=='https' else None
                keys = by_source.get('src'+source,set()) | by_provider.get(identity,set())
                # Older history can still prove an exact page hash. A short
                # legacy ID by itself could have been saved from a list alias.
                legacy = 'web'+source
                if legacy in history:
                    keys.add(legacy)
                if len(keys)!=1:
                    continue
                key = keys.pop()
                prior = history[key]
                if (prior['ambiguous'] or (key==legacy and prior.get('sourceId') not in (None,'src'+source)
                                           and key not in by_provider.get(identity,()))):
                    continue
                slots = self.details.get(key,())
                if slots and all(slot and slot.get('unverifiedReason') and not slot.get('verifiedQuality')
                                 for slot in slots):
                    continue
                saved.append(index)
            return dict(previouslyDownloaded=saved)

    def job_setting(self,job,key):
        return job.get('frozen',self.config)[key]

    def check_decision(self,job,decision,repeat,*,actual=...):
        minimum = self.job_setting(job,'minimum')
        error = 'Saved quality or reviewed selection changed. Review the video again.'
        if not isinstance(decision,dict) or set(decision)-{'mode','revision','height','minimum','matchedId'}:
            raise Problem(error)
        key = decision.get('matchedId',job['id'])
        if not isinstance(key,str):
            raise Problem(error)
        prior = self.quality_history().get(key)
        if (not prior or decision.get('revision')!=prior['revision']
                or type(repeat) not in (int,float) or repeat!=self.last_save(key)
                or type(decision.get('minimum')) is not int or decision['minimum']!=minimum
                or 'height' not in decision or type(decision['height']) is not type(job['height'])
                or decision['height']!=job['height']):
            raise Problem(error)
        mode = decision.get('mode')
        source = job['info'].get('sourceId')
        if key!=job['id'] and (mode!='repeat' or job['id'] in self.records or
                               not source or (source!=prior.get('sourceId') and source not in prior.get('sourceIds',()))):
            raise Problem(error)
        if mode=='repeat':
            return
        if (mode!='upgrade' or prior['unknown'] or prior['ambiguous'] or job['info'].get('multiple')
                or (prior.get('sourceId') and source!=prior['sourceId'])
                or job['height'] is None or job['height']<minimum
                or job['height']<=prior['highest']):
            raise Problem(error)
        if actual is not ... and (type(actual) is not int or actual<=prior['highest'] or actual<minimum):
            raise Problem('Verified quality did not exceed the previous save at the current minimum. Review to repeat.')

    def prepare_publication(self,job,measured,library,name,video,completed):
        # A crash after link(2) must not turn a finished transfer into "name (2)".
        # The inode and occurrence identify this attempt even if the clock repeats.
        key = job['id']
        job.update(savedAt=self.clock(),occurrence=secrets.token_hex(8))
        self.publishing[key] = dict(
            destination=dict(path=str(library),folderId=job['publicationFolderId']),
            video=list(video), number=job['number'], completed=completed,
            details=save_details(dict(job,filename=name),measured))
        try:
            self.checkpoint(force=True)
            if self.session_error or not self.session_path:
                raise Problem('Cannot checkpoint publication. Check private/session.json.')
            sync_directory(self.session_path.parent)
        except (OSError,Problem):
            self.publishing.pop(key,None)
            raise

    @staticmethod
    def probe_publication(target,name,expected,deadline):
        # A hung mount must not keep unrelated downloads from starting.
        path = Path(target['path'])
        def check():
            if time.monotonic()>=deadline:
                raise TimeoutError
        fd = open_directory_chain(path,check)
        try:
            if filesystem(fd,path)[2]!=target['folderId']:
                raise ValueError('Changed publication folder')
            try:
                info = os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                return False  # The original folder is present and link did not commit.
            if not stat.S_ISREG(info.st_mode) or list(file_identity(info))!=expected:
                raise ValueError('Changed publication file')
        finally:
            os.close(fd)
        return True

    def reconcile_publication(self,key,intent):
        details = intent['details']
        stamp = details['savedAt']
        # Never restore open, delete or upgrade authority from a session record.
        slot = restored_details({k:v for k,v in details.items()
                                 if k not in ('savedFolder','manual')},key,stamp)
        if not slot or not math.isfinite(stamp):
            raise ValueError('Invalid publication')
        occurrence = slot['occurrence']
        number = intent['number']
        if type(number) is not int or number<1:
            raise ValueError('Invalid publication number')
        item = dict(slot,height=slot.get('measuredHeight'),number=number,state='Saved')
        completed = session_row(item,True)
        if any(d and d.get('occurrence')==occurrence for d in self.details.get(key,())):
            return completed
        target = recovery_destination(intent['destination'])
        task = self.delivery_checks.start(('publication',key),self.probe_publication,
                                          target,slot['filename'],intent['video'],seconds=FOLDER_SECONDS)
        if not self.delivery_checks.result(task):
            return None
        if intent.get('completed') is not True:
            # A separate unverified copy belongs outside history. Keep the
            # decision in Videos rather than downloading the same bytes again.
            raise ValueError('Separate copy retained')
        # The helper may have died before readback or sidecar verification.
        # Recover the occurrence once, without assuming cleanup is safe.
        slot.pop('verifiedQuality',None)
        slot['unverifiedReason'] = 'Interrupted during publication. Check the saved file.'
        times = self.records.setdefault(key,[])
        self.details.setdefault(key,[None]*len(times)).append(slot)
        times.append(stamp)
        self.history_error = True
        return completed

    def restore_publications(self,data):
        for key,intent in data.get('publishing',{}).items():
            try:
                completed = self.reconcile_publication(key,intent)
            except (OSError,Problem,ValueError,KeyError,TypeError,AttributeError,OverflowError):
                # Keep a changed or inaccessible result for an individual decision.
                data.setdefault('instructions',{})[key] = None
                self.events.append('Publication could not be confirmed. Check the saved file in Videos.')
                continue
            if completed is None:
                continue
            self.pending.pop(key,None)
            data['choices'] = [r for r in data['choices'] if isinstance(r,dict) and r.get('id')!=key]
            data.get('instructions',{}).pop(key,None)
            if 'recovery' in data:
                saved = data['recovery']
                saved['rows'] = [r for r in saved['rows'] if isinstance(r,dict) and r.get('id')!=key]
            if not any(isinstance(r,dict) and r.get('occurrence')==completed['occurrence']
                       for r in data['completed']):
                data['completed'] = [completed,*data['completed'][:99]]
            if self.history_error:
                self.publishing[key] = intent
        self.retry_history()
        if not self.history_error:
            self.publishing.clear()

    def restore_session(self, data):
        if (type(data['version']) is not int or data['version']!=1 or type(data['paused']) is not bool
                or not isinstance(data['choices'],list) or not isinstance(data['completed'],list)
                or len(data['completed'])>100):
            raise ValueError('Invalid session')
        previous_pending = self.pending.copy()
        self.restore_publications(data)
        # pending.json remains authoritative for bare legacy choices. A
        # versioned approval is newer than its pre-admission legacy entry.
        recovery = restored_recovery(data,isolate=True)
        instructions = data.get('instructions',{})
        if not isinstance(instructions,dict):
            raise ValueError('Invalid download instructions')
        legacy = {k:v for k,v in self.pending.items() if k not in recovery}
        choices = {}
        titles = {}
        sources = {}
        tags = {}
        preferences = {}
        seen_choices = set()
        for item in data['choices']:
            try:
                row = session_row(item)
            except (ValueError,KeyError,TypeError,AttributeError,Problem):
                key = item.get('id') if isinstance(item,dict) else None
                if not isinstance(key,str) or not re.fullmatch('[a-zA-Z0-9]{1,64}',key):
                    continue
                row = dict(id=key,title='',height=None)
                instructions[key] = None
            key = row['id']
            if key in seen_choices:
                instructions[key] = None
            seen_choices.add(key)
            # A save may have reached history after an upgrade capture or before a crash.
            if 'lastSave' in item and self.last_save(key)!=item['lastSave']:
                continue
            choices[key] = row['height']
            if key not in legacy or legacy[key]==row['height']:
                source = stored_source(row,key)
                if source:
                    sources[key] = source
                if 'editedTags' in row:
                    tags[key] = row['editedTags']
                preference={field:row[field] for field in ('fixedQuality','playlistMeta') if field in row}
                if preference:
                    preferences[key]=preference
            if row['title']:
                titles[key] = row['title']
        history = deque(maxlen=100)
        used = set()
        for item in data['completed']:
            try:
                row = session_row(item,True)
            except (ValueError,KeyError,TypeError,AttributeError,Problem):
                continue
            key = row['id']
            slots = self.details.get(key,())
            # A stale checkpoint can include a deleted save with the same timestamp.
            surviving = next((i for i,t in enumerate(self.records.get(key,())) if t==row['savedAt']
                              and (key,i) not in used and
                              ((slots[i].get('occurrence') if i<len(slots) and slots[i] else None)==row.get('occurrence'))),None)
            if surviving is not None:
                used.add((key,surviving))
                slot = (slots[surviving] or {}) if surviving<len(slots) else {}
                row.update(navigation_pages(stored_source(slot,key)))
                if slot.get('unverifiedReason'):
                    row['unverifiedReason'] = slot['unverifiedReason']
                    manual_display(row,slot)
                if slot.get('savedFolder'):
                    row['canOpenFolder'] = True
                    if slot.get('savedFileId') and slot.get('filename')==row['filename']:
                        row['canOpenFile'] = True
                history.append(dict(row,ticket=secrets.token_hex(8),state=row['state']+' · previous session',
                                    retry=False,idle=None,resumable=False))
        self.review_receipts = restored_receipts(data)
        if previous_pending!=legacy:
            # Remove superseded legacy entries while the complete versioned
            # session is still on disk. They must not return after cancellation.
            save_json(self.pending_path,legacy)
        self.recovery_records = {key:row for key,row in recovery.items() if row and key in choices}
        self.history = history
        self.pending = {**choices,**legacy}
        self.pending_titles = titles
        self.pending_sources = sources
        self.pending_tags = tags
        self.pending_preferences = preferences
        self.paused = data['paused']
        self.legacy_resume = {key for key in self.recovery_records if key not in instructions}
        self.saved_instructions = {key:value for key,value in instructions.items() if key in choices}
        self.restore_downloads()
        cleanups = data.get('cleanups',{})
        if isinstance(cleanups,dict):
            self.cleanup_pending = cleanups
            self.cleanup_replay = deque(cleanups)
        held_sites = data.get('heldSites',{})
        if not isinstance(held_sites,dict):
            held_sites = {}
        for site in held_sites:
            if not isinstance(site,str) or (site not in discovery.PROVIDERS and not hls.DOMAIN.fullmatch(site)):
                continue
            try:
                self.site_holds[site] = self.restore_site_hold(held_sites[site])
            except (ValueError,TypeError,KeyError):
                self.site_holds[site] = SiteHold('unavailable',manual=True,durable=True)

    def restore_site_hold(self,saved):
        if (saved['reason'] not in ('refused','pageRefused','rateLimited','unavailable')
                or type(saved['manual']) is not bool or type(saved['attempt']) is not int or saved['attempt']<0
                or not isinstance(saved['refused'],list) or not all(re.fullmatch('[0-9a-f]{64}',k) for k in saved['refused'])
                or not all(type(saved[k]) in (int,float) and math.isfinite(saved[k]) for k in ('until','serverUntil'))):
            raise ValueError('Invalid provider hold')
        preferred = saved.get('preferred')
        if preferred and not any(j['ticket']==preferred for j in self.waiting):
            preferred = None
        return SiteHold(saved['reason'],manual=saved['manual'],attempt=saved['attempt'],
                        until=saved['until']-self.wall_offset,server_until=saved['serverUntil']-self.wall_offset,
                        preferred=preferred,refused=set(saved['refused']),durable=True)

    def restore_downloads(self):
        # Hydrate queue state only. The normal engine tick owns worker startup.
        if not self.config['rights']:
            return
        self.quality_history()
        owners = dict(self.saved_providers)
        for item in list(self.pending_details()):
            key = item['id']
            record = self.recovery_records.get(key)
            if not record or record['state']=='failed' or key not in self.saved_instructions:
                continue
            try:
                job = self.restore_download(item,record,self.saved_instructions[key])
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,Problem):
                self.saved_instructions[key] = None
                continue
            identity = provider_key(job['info'])
            if not identity or owners.setdefault(identity,key)==key:
                self.enqueue(job)
            self.retire_saved_choice(key)

    def retire_saved_choice(self,key):
        for mapping in (self.pending,self.pending_titles,self.pending_preferences,self.pending_sources,
                        self.pending_tags,self.recovery_records,self.saved_instructions):
            mapping.pop(key,None)
        self.legacy_resume.discard(key)

    def download_instruction(self,job):
        permission = job['grants']
        if job.get('unverifiedPath') or permission['rights']!=self.grants['rights']:
            return None
        # Never serialize transient media addresses, request headers or a tab.
        # Only the validated page identity and ordinary metadata can be reopened.
        result = dict(version=1,info=page_metadata(job['info']),settings=job['frozen'],ext=job['ext'],
                      ticket=job['ticket'],grants=permission,held=bool(job.get('manual_hold')),
                      runPaused=bool(job.get('run_paused')),source=job['location']['source'])
        choice = job.get('hls')
        policy = choice.refresh_policy if choice else job.get('refreshPolicy')
        page = retry_page(job)
        if page and policy and policy[0]=='https://'+urlsplit(page).netloc:
            result['refresh410'] = policy[1]
        for key in ('decision','repeat','originals'):
            if key in job:
                result[key] = job[key]
        refused = job.get('refusedUrls')
        if refused:
            result['refused'] = sorted(refused.digests)
        if problem:=job.get('sourceFailure'):
            result['status'] = problem.issue.get('status')
        for key in ('checkAfter','missingDeadline'):
            if key in job:
                result[key] = self.wall_offset+job[key]
        for key in ('missingAttempt','refusalChecked'):
            if key in job:
                result[key] = job[key]
        return result

    def restore_download(self,item,record,saved):
        key = item['id']
        page = navigation_pages(stored_source(item,key))
        if (not page or not isinstance(saved,dict) or saved['version']!=1 or
                saved['grants']['rights']!=self.grants['rights'] or
                set(saved['settings'])!=set(FROZEN_SETTINGS) or
                not re.fullmatch('[0-9a-f]{16}',saved['ticket']) or
                saved['info'].get('id')!=key or type(saved['held']) is not bool or
                type(saved['runPaused']) is not bool or not isinstance(saved['source'],str)):
            raise ValueError('Incomplete saved download')
        cfg = settings({**self.config,**saved['settings']})
        info = dict(page_metadata(saved['info']),**stored_source(item,key))
        info.setdefault('title',item['title'] or 'Video')
        request = dict(info=info,best=dict(height=item['height'],ext=saved['ext']),
                       override=record.get('override',False))
        request.update((k,item[k]) for k in ('fixedQuality','editedTags','playlistMeta') if k in item)
        job = validate(request,cfg,reviewed=True,refresh_saved=True)
        target = recovery_destination(record['destination'])
        job.update(epoch=self.permission_epoch,ticket=saved['ticket'],refreshOnRetry=True,
                   manual_hold=saved['held'],run_paused=saved['runPaused'],grants=dict(saved['grants']),
                   frozen={k:cfg[k] for k in FROZEN_SETTINGS},resumeRecord=record,
                   location=dict(target,source=saved['source']))
        refused = saved.get('refused',[])
        if not isinstance(refused,list) or not all(re.fullmatch('[0-9a-f]{64}',digest) for digest in refused):
            raise ValueError('Invalid saved media refusals')
        job['refusedUrls'] = RefusedAddresses(refused)
        if 'status' in saved:
            status = saved['status']
            if type(status) is not int or status not in (401,403,404,410,429,503):
                raise ValueError('Invalid saved recovery status')
            self.remember_source(job,Problem('Checking previously unavailable media',status=status))
        for field in ('missingDeadline','checkAfter'):
            if field in saved:
                if type(saved[field]) not in (int,float) or not math.isfinite(saved[field]):
                    raise ValueError('Invalid saved recovery deadline')
                job[field] = saved[field]-self.wall_offset
        if 'missingAttempt' in saved:
            if type(saved['missingAttempt']) is not int or not 0<=saved['missingAttempt']<=len(MISSING_DELAYS):
                raise ValueError('Invalid saved recovery attempt')
            job['missingAttempt'] = saved['missingAttempt']
        if saved.get('refusalChecked') is True:
            job['refusalChecked'] = True
        if saved['grants']['export']!=self.grants['export']:
            job['exportSource'] = False
        if 'refresh410' in saved:
            if type(saved['refresh410']) is not bool:
                raise ValueError('Invalid saved source policy')
            job['refreshPolicy'] = ('https://'+urlsplit(page['sourcePage']).netloc,saved['refresh410'])
        if record.get('audio') is not None:
            job['fixedAudio'] = tuple(record['audio'])
        if record.get('folderRepeat') and saved['grants']['copies']==self.grants['copies']:
            job['folderRepeat'] = self.folder_version
        if record.get('mode')!=saved.get('decision',{}).get('mode'):
            raise ValueError('Incomplete duplicate decision')
        if 'decision' in saved:
            self.check_decision(job,saved['decision'],saved['repeat'])
            job['decision'] = saved['decision']
        if 'repeat' in saved:
            job['repeat'] = saved['repeat']
        if record.get('upgrade'):
            copies = restored_originals(saved['originals'],record)
            if not job['fixedQuality'] or job['override'] or any(c.quality>=job['height'] for c in copies):
                raise ValueError('Invalid upgrade quality')
            live = saved['grants']['copies']==self.grants['copies'] and all(
                c.root in self.config['compareFolders'] for c in copies)
            job.update(originals=saved['originals'],upgradeCopies=copies,removeCopies=record['remove'],
                       upgradeHeight=job['height'],upgradeSource=info['sourceId'],
                       upgradeVersion=self.folder_version if live else None)
        return job

    def freeze_download(self,job,batch):
        job['frozen'] = {key:self.config[key] for key in FROZEN_SETTINGS}
        job['grants'] = self.grants.copy()
        job['refusedUrls'] = RefusedAddresses()
        record = dict(id=job['id'],batchId=batch,destination=recovery_destination(job['location']),
                      minimum=job['reviewMinimum'],override=job['override'],folderRepeat=bool(job.get('folderRepeat')))
        if 'upgradeCopies' in job:
            job['originals'] = [original_instruction(copy) for copy in job['upgradeCopies']]
            record.update(upgrade=True,copies=recovery_copies(job),remove=job['removeCopies'])
        if 'decision' in job:
            record['mode'] = job['decision']['mode']
        if job['fixedAudio'] is not None:
            record['audio'] = list(job['fixedAudio'])
        job['resumeRecord'] = record

    def migrate_legacy(self):
        # A legacy destination was display data. Independently check current
        # authority before using it. Old file-removal and repeat decisions lack
        # full evidence and remain individual choices.
        keys,self.legacy_resume = self.legacy_resume,set()
        if not keys or not self.config['rights'] or self.grants['rights']!='0'*32:
            return
        try:
            base = self.folder(self.config)
        except Problem:
            return
        self.quality_history()
        owners = dict(self.saved_providers)
        owners.update((provider_key(j['info']),j['id']) for j in itertools.chain(self.active.values(),self.waiting))
        for item in list(self.pending_details()):
            key = item['id']
            record = self.recovery_records.get(key)
            if (key not in keys or not record or record.get('mode') or record.get('upgrade') or
                    record.get('folderRepeat') or record['state'] in ('failed','paused') or self.last_save(key) is not None or
                    not record['destination']['folderId'] or record['destination']!=recovery_destination(base)):
                continue
            cfg = {k:self.config[k] for k in FROZEN_SETTINGS}
            cfg['minimum'] = record['minimum']
            # Old rows carry no export permission.
            cfg['exportSource'] = False
            saved = dict(version=1,info=dict(id=key,title=item['title']),settings=cfg,ext='mp4',
                         grants=self.grants.copy(),held=False,runPaused=False,ticket=secrets.token_hex(8),
                         source=base['source'])
            try:
                job = self.restore_download(item,record,saved)
            except (Problem,ValueError,TypeError,KeyError):
                continue
            identity = provider_key(job['info'])
            if not identity or owners.setdefault(identity,key)==key:
                self.enqueue(job)
            self.retire_saved_choice(key)
        self.checkpoint()

    def pending_details(self):
        for key,height in self.pending.items():
            row = dict(id=key,height=height,title=self.pending_titles.get(key,''),
                       **self.pending_sources.get(key,{}),**self.pending_preferences.get(key,{}))
            if key in self.pending_tags:
                row['editedTags'] = self.pending_tags[key]
            yield row

    def checkpoint(self,*,admitting=(),receipts=None,force=False):
        if not self.session_path or self.stopping:
            return
        incoming = {job['id'] for job in admitting}
        jobs = [*self.active.values(),*self.waiting,*admitting,
                *(job for job in reversed(self.failed.values()) if job['id'] not in incoming)]
        # A new explicit Videos approval replaces the failed choice for this
        # ID. Keep the old partial in memory until the new job is admitted.
        jobs = [job for job in jobs if not job.get('discard') and not job.get('userCancelled')
                and not job.get('filename') and not (job.get('retry') and job['id'] in self.recovery_records)]
        try:
            data = session_data(jobs,self.pending_details(),self.history,self.paused,self.last_save)
            records = [dict(job['resumeRecord'],state=self.recovery_state(job) or 'interrupted')
                       for job in jobs if 'resumeRecord' in job]
            records.extend(self.recovery_records[key] for key in self.pending
                           if key in self.recovery_records and key not in incoming)
            if records:
                data['recovery'] = dict(version=1,rows=records)
            instructions = {key:self.saved_instructions[key] for key in self.pending
                            if key not in incoming and key in self.saved_instructions}
            instructions.update((job['id'],self.download_instruction(job)) for job in jobs if 'frozen' in job)
            if instructions:
                data['instructions'] = instructions
            sites = {job.get('site') for job in jobs if 'frozen' in job}
            holds = {site:dict(reason=h.reason,manual=h.manual,attempt=h.attempt,
                               until=h.until+self.wall_offset,serverUntil=h.server_until+self.wall_offset,
                               preferred=h.preferred or h.trial,refused=sorted(h.refused))
                     for site,h in self.site_holds.items()
                     if site in sites or h.durable and (h.manual or h.until>self.monotonic())}
            if holds:
                data['heldSites'] = holds
            saved = self.review_receipts if receipts is None else receipts
            if saved:
                data['reviewReceipts'] = saved
            if self.cleanup_pending:
                data['cleanups'] = dict(self.cleanup_pending)
            if self.publishing:
                data['publishing'] = dict(self.publishing)
            if force or data!=self.last_session or self.session_error:
                save_json(self.session_path,data)
                if instructions or self.cleanup_pending:
                    sync_directory(self.session_path.parent)
                self.last_session = data
            self.session_error = False
        except (OSError,ValueError):
            self.session_error = True

    def check_destination(self,path,source,scope=None):
        if self.library and source=='Test folder':
            return destination(path,source)
        try:
            # An explicit open needs a new probe, even during an older status check.
            # Keep one bounded worker for that path and reject overlapping opens.
            task = self.delivery_checks.start((path,source,scope is not None),destination,path,source,scope=scope)
            return self.delivery_checks.result(task)
        except OSError as exc:
            setting = TAG_ROUTE_SETTING if source=='Tag route' else DOWNLOAD_FOLDER_SETTING
            raise folder_problem('Download folder', exc, setting) from None

    def folder(self, cfg, refresh=False, scope=None):
        if cfg['folder']:
            return self.check_destination(Path(cfg['folder']).expanduser(), 'Custom folder',scope)
        if self.library:
            return self.check_destination(self.library, 'Test folder',scope)
        if refresh or not self.default_folder or time.monotonic() >= self.refresh_at:
            self.default_folder = firefox_folder(Path.home())
            self.refresh_at = time.monotonic() + 5
        return self.check_destination(*self.default_folder,scope)

    def observe_folder(self,location):
        if not location.get('folderId'):
            return
        prior = self.observed_folder
        if prior and prior['path']==location['path'] and prior['folderId']!=location['folderId']:
            raise Problem(f'Download folder changed. Check the mount and reselect the folder under {DOWNLOAD_FOLDER_SETTING}.')
        self.observed_folder = location

    def check_route(self, path, task):
        try:
            return self.delivery_checks.result(task)
        except OSError as exc:
            if exc.errno in (errno.ELOOP,errno.ENOTDIR):
                reason = 'a component is a file or symbolic link'
            elif exc.errno==errno.ENOSPC:
                reason = 'the filesystem is full'
            else:
                reason = {'timeout':'the filesystem check timed out','permission':'access denied or read-only',
                          'network':'network unavailable','missing':'a folder is missing or unmounted',
                          'stale':'stale mount','unavailable':'I/O error'}[folder_issue(exc)]
            raise route_problem(path,reason) from None

    def route_folder(self,base,folder,checked):
        source = Path(folder)
        target = Path('/',*source.parts[1:]) if source.is_absolute() else Path(base['path'])/source
        if target not in checked:
            try:
                task = self.delivery_checks.start(('route',target),inspect_route,target)
                checked[target] = self.check_route(target,task)
            except Problem as exc:
                checked[target] = exc
        result = checked[target]
        if isinstance(result,Problem):
            raise result
        if not source.is_absolute():
            try:
                check_relative_route(result,base)
            except OSError as exc:
                raise route_problem(target,'the download folder or its mount changed') from exc
        return result

    def ensure_route(self, expected, approve, scope, checked):
        if expected not in checked:
            if expected.missing:
                task = self.delivery_checks.start(('create route',expected),create_route,expected,approve,scope=scope)
                current = self.check_route(expected.path,task)
            else:
                current = expected
            checked[expected] = current.location()
        return checked[expected]

    def route_reviews(self,rows,config,base,version):
        # Probe each matching folder once per request, outside the queue lock.
        checked = {}
        reviews,plans = [],{}
        for row in rows:
            info = row.get('info') if isinstance(row,dict) else None
            if (not isinstance(info,dict) or not isinstance(info.get('id'),str)
                    or not re.fullmatch('[a-zA-Z0-9]{1,64}',info['id'])):
                raise Problem('Expected video ID and tags for destination review')
            validate_tags(info.get('tags',[]),'Detected tags')
            tags = (checked_edited_tags(row['editedTags']) if 'editedTags' in row
                    else page_metadata(info).get('tags',[]))
            options = {}
            try:
                for rule in config['tagRoutes']:
                    if rule['tag'] in tags:
                        route = self.route_folder(base,rule['folder'],checked)
                        options.setdefault(route.folder_id or route.path,route)
            except Problem as exc:
                reviews.append(dict(error=str(exc)))
                continue
            routes = tuple(options.values()) or (None,)
            locations = [route.preview() if route else base for route in routes]
            # A choice expires even if a changed tag or another option
            # would still lead to the same path.
            context = [version,info['id'],tags,base]
            ancestors = [route.ancestors if route else () for route in routes]
            revision = hashlib.sha256(json.dumps([context,locations,ancestors],sort_keys=True).encode()).hexdigest()
            plans[revision] = (context,routes)
            reviews.append(dict(options=[dict(loc,choice=f'{revision}:{i}')
                                         for i,loc in enumerate(locations)]))
        return reviews,plans

    def approved_routes(self, rows, reviews, plans):
        selected = []
        for row,review in zip(rows,reviews):
            if 'error' in review:
                raise Problem(review['error'])
            options = review['options']
            revision = options[0]['choice'].split(':')[0]
            context,current = plans[revision]
            choice = re.fullmatch(r'([a-f0-9]{64}):(0|[1-9][0-9]?)',str(row.get('route')))
            if choice:
                prior,index = choice[1],int(choice[2])
                approved = plans[revision] if prior==revision else self.route_previews.get(prior)
                if (approved and approved[0]==context and index<len(current)
                        and len(approved[1])==len(current) and all(a.accepts(b) if a and b else a is b
                        for a,b in zip(approved[1],current))):
                    selected.append((approved[1][index],current[index]))
                    continue
            raise Problem('Tag destination changed or missing. Review and choose a folder for this item.')
        return selected

    def open_download_folder(self,data):
        changed = f'Download folder changed. Refresh Completed or reselect the folder under {DOWNLOAD_FOLDER_SETTING}.'
        if set(data)!={'op','folder','destination','folderId'}:
            raise Problem('Invalid open folder request. Refresh Completed.')
        with self.guard:
            previous = self.config
            if self.stopping or data.get('folder') != previous['folder']:
                raise Problem(changed)
        try:
            location = self.folder(previous,refresh=True,scope=object())
        except Problem as exc:
            raise Problem(f'{exc} Refresh Completed and try again.') from None
        with self.guard:
            if (self.stopping or previous is not self.config or not location['folderId']
                    or location['path'] != data.get('destination')
                    or location['folderId'] != data.get('folderId')):
                raise Problem(changed)
            self.observe_folder(location)
            process = self.start_folder_opener(location['path'])
        return self.folder_opened(process,'download folder')

    def open_completed_folder(self,data):
        opening_file = data['op']=='openCompletedFile'
        target = self.completed_request(data)
        with self.guard:
            _,slot = self.completed_slot(target)
            path = slot['savedFolder']
            if opening_file and not slot.get('savedFileId'):
                raise Problem('The original saved file could not be identified.',reason='saved_file_changed')

        def verify(deadline):
            if opening_file:
                self.check_saved_stamp(slot)
            else:
                os.close(self.completed_parent(slot))
        try:
            task = self.scan_checks.start(('open',path),verify,share=False)
            self.scan_checks.result(task)
        except OSError as exc:
            raise self.completed_folder_problem(exc) from None
        with self.guard:
            if self.completed_slot(target)[1] is not slot:
                raise self.stale_completed()
            try:
                if opening_file:
                    self.check_saved_stamp(slot)
                    process = self.start_file_opener(str(Path(path)/slot['filename']))
                else:
                    os.close(self.completed_parent(slot))
                    process = self.start_folder_opener(path)
            except OSError as exc:
                raise self.completed_folder_problem(exc) from None
        return self.folder_opened(process,'saved video' if opening_file else 'saved folder')

    @staticmethod
    def start_file_opener(path):
        return Queue.desktop_open(path,'default video player')

    @staticmethod
    def start_folder_opener(path):
        return Queue.desktop_open(path,'desktop folder opener')

    @staticmethod
    def desktop_open(path,application):
        try:
            return subprocess.Popen(['/usr/bin/xdg-open',path],
                                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,start_new_session=True)
        except OSError:
            raise Problem(f'Could not start the {application}. Check xdg-open.') from None

    @staticmethod
    def folder_opened(process,label):
        try:
            if process.wait(timeout=.25):
                raise Problem(f'Could not open the {label}. Check your desktop file manager.')
        except subprocess.TimeoutExpired:
            threading.Thread(target=process.wait,daemon=True).start()
        return dict(note=f'Requested opening the {label}.')

    def open_candidate_folder(self,data):
        changed = f'Duplicate candidate changed or expired. Run {REFRESH_FOLDERS_SETTING}.'
        if set(data)!={'op','token'} or not isinstance(data['token'],str) or len(data['token'])!=32:
            raise Problem(changed)
        token = data['token']
        with self.guard:
            scan = self.name_cache
            evidence = self.candidate_opens.get(token)
            if self.stopping or not scan or self.monotonic()>=scan[0] or evidence is None:
                raise Problem(changed)
            _,index,hit = evidence
            root = self.config['compareFolders'][index]
        try:
            task = self.scan_checks.start(('open',root['path']),verified_candidate_parent,root,hit,share=False)
            path = self.scan_checks.result(task)
        except OSError:
            raise Problem(changed) from None
        with self.guard:
            if (self.stopping or self.name_cache is not scan or self.monotonic()>=scan[0]
                    or self.candidate_opens.get(token) is not evidence):
                raise Problem(changed)
            process = self.start_folder_opener(path)
        return self.folder_opened(process,'candidate folder')

    def check_review_scope(self,version):
        if self.stopping or not self.config['rights']:
            raise Problem('Connect to the helper and confirm permission.',reason='review_scope_changed')
        if version!=self.folder_version:
            raise Problem('Helper or comparison folders changed. Review the current folder matches.',reason='review_scope_changed')

    def inspection_target(self,data,*,renew=False):
        self.check_review_scope(data.get('folderVersion'))
        token = data.get('token')
        review = self.candidate_reviews.get(token) if isinstance(token,str) else None
        if not review or (not renew and self.monotonic()>=review.expires):
            raise Problem('File review expired. Refresh matches and confirm the file again.',reason='file_review_expired')
        return self.config['compareFolders'][review.index],review.hit,self.permission_epoch

    def accepted_candidate(self,ident,source,hit,key):
        # The unchanged embedded warning travels with copies. Private acceptance
        # applies only to the exact saved file and never enters the shared probe cache.
        folder = str(hit.directory.location()[0])
        for slot in self.details.get(ident,()):
            if (slot and (slot.get('manual') or {}).get('accepted') and slot.get('verifiedQuality')
                    and not slot.get('multiple') and slot.get('sourceId')==source.get('sourceId')
                    and slot.get('savedFolder')==folder and slot.get('filename')==hit.name
                    and slot.get('savedFileId') and tuple(slot['savedFileId'][1:])==hit.stamp[1:]
                    and (slot['savedMount']==key if 'savedMount' in slot else
                         slot.get('savedFolderId')==hit.directory.identity and slot['savedFileId'][0]==hit.stamp[0])):
                return slot['verifiedQuality']

    def inspect_candidate(self,data):
        info = data.get('info')
        if (set(data)!={'op','token','info','version','folderVersion'} or data['version']!=3
                or not isinstance(info,dict)):
            raise Problem('Choose a candidate with the updated script.')
        ident = page_metadata(info).get('id')
        source = source_fields(info,ident)
        with self.guard:
            target = self.inspection_target(data,renew=True)
            lifetime = self.config['fileReviewMinutes']*60
            if self.candidate_inspections >= 2:
                raise Problem('Two duplicate quality checks are running. Try again when one finishes.')
            self.candidate_inspections += 1
            self.reviewing += 1
        try:
            result,_,_ = read_copy(*target[:2],dict(source,id=ident),(self.file_reviews,self.clock,lifetime))
            folder = target[1].directory.location()[0]
            parent = open_directory_chain(folder,lambda:None)
            try:
                _,_,key = filesystem(parent,folder)
            finally:
                os.close(parent)
            with self.guard:
                if target!=self.inspection_target(data,renew=True):
                    raise Problem(f'Candidate changed. Run {REFRESH_FOLDERS_SETTING}.')
                if not source.get('sourcePage') or not ident or source.get('multiple'):
                    result['blocked'] = 'Review a single video with a public source page'
                review = self.candidate_reviews[data['token']]
                now = self.clock()
                address = result.pop('_reviewAddress',None)
                if address and not result['blocked']:
                    self.file_reviews.write(address,[(now,json.dumps(result))],lambda:None)
                if not result['blocked'] or result['blocked']=='Different or incomplete embedded identity':
                    if quality:=self.accepted_candidate(ident,source,review.hit,key):
                        result.update(exact=True,quality=quality,blocked='',tagIssue='Verified by you')
                completed = result.pop('checkedAt',now)
                remaining = lifetime-max(0,now-completed)
                if remaining<=0:
                    raise Problem('File review expired. Check this file again.',reason='file_review_expired')
                result.update(expiresAt=round((now+remaining)*1000),fileStamp=review_stamp(review.hit,target[0]),
                              inspectionVersion=INSPECTION_VERSION,reused=result.get('reused',False))
                if not result['blocked']:
                    # Several cards can refer to one path. Checking another
                    # source cannot renew or displace this card's approval.
                    checked = self.monotonic()
                    by_source = {k:v for k,v in (review.measured or {}).items() if v[1]>checked}
                    by_source[ident,source['sourceId'],target[2]] = result['quality'],checked+remaining
                    review.measured = by_source
                    review.expires = max(end for _,end in by_source.values())
            return result
        except Problem:
            raise
        except MEDIA_ERRORS as exc:
            raise Problem(f'Cannot measure this candidate. Check file access and run {REFRESH_FOLDERS_SETTING}.') from exc
        finally:
            with self.guard:
                self.reviewing -= 1
                self.candidate_inspections -= 1

    def recheck_upgrade_paths(self,job):
        def verify(deadline):
            for copy in job['upgradeCopies']:
                with self.guard:
                    self.check_review_scope(job['upgradeVersion'])
                verified_candidate_parent(copy.root,copy.hit,deadline,read_media=True)
        try:
            self.scan_checks.result(self.scan_checks.start(('upgrade paths',job['ticket']),verify))
        except OSError as exc:
            if isinstance(exc,NotADirectoryError) and exc.strerror:
                raise Problem(exc.strerror) from exc
            raise Problem('An approved file changed or is unavailable. Refresh matches and review it again.') from exc

    @staticmethod
    def completed_request(data,*,refresh=False):
        fields = set(data)-{'op'}
        if refresh:
            fields.discard('reviewToken')
        if fields=={'ticket'}:
            key,value = 'ticket',data['ticket']
        elif fields=={'id','occurrence'} and isinstance(data['id'],str) and re.fullmatch('[a-zA-Z0-9]{1,64}',data['id']):
            key,value = data['id'],data['occurrence']
        else:
            raise Problem('Choose one saved result.')
        if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{16}',value):
            raise Problem('Choose one saved result.')
        return fields=={'ticket'},key,value

    @staticmethod
    def stale_completed():
        return Problem('This saved result is no longer in the current list or history. Refresh Completed.',
                       reason='completed_stale')

    def completed_slot(self,target):
        legacy,key,value = target
        if self.stopping:
            raise self.stale_completed()
        if legacy:
            row = next((r for r in self.history if r['ticket']==value),None)
            if not row:
                raise self.stale_completed()
            key,value = row['id'],row.get('occurrence')
        else:
            row = next((r for r in self.history if (r['id'],r.get('occurrence'))==(key,value)),None)
        slots = [s for s in self.details.get(key,()) if s and s['occurrence']==value]
        if len(slots)!=1 or row and (slots[0]['savedAt']!=row['savedAt'] or slots[0].get('filename')!=row['filename']):
            raise self.stale_completed()
        if not slots[0].get('savedFolder'):
            raise Problem('The original download folder could not be identified.',reason='saved_folder_inaccessible')
        return row,slots[0]

    @staticmethod
    def history_review_row(slot):
        row = {k:slot[k] for k in ('id','occurrence','savedAt','unverifiedReason','filename') if k in slot}
        row['state'] = 'Saved with warning'
        row['canOpenFile'] = bool(slot.get('savedFileId') and slot.get('savedFolder'))
        row['filename'] = row.get('filename') or slot.get('title') or 'Saved video'
        manual_display(row,slot)
        return row

    def history_review_items(self):
        for slots in self.details.values():
            for slot in slots:
                if slot and slot.get('unverifiedReason'):
                    record = slot.get('manual') or {}
                    yield slot,not record.get('accepted'),upgrade_pending(record)

    def history_review_counts(self):
        cached = self.history_counts_cache
        if cached and cached[0]==self.seen_version:
            return cached[1]
        unverified = upgrades = 0
        for _,pending,upgrade in self.history_review_items():
            unverified += pending
            upgrades += upgrade
        counts = dict(unverified=unverified,upgrades=upgrades)
        self.history_counts_cache = self.seen_version,counts
        return counts

    def completed_history(self,data):
        kind,offset = data.get('kind'),data.get('offset')
        if (set(data)!={'op','kind','offset'} or kind not in ('unverified','upgrades')
                or type(offset) is not int or offset<0):
            raise Problem('Choose a page of unverified saves or unfinished upgrades.')
        with self.guard:
            matches = [slot for slot,pending,upgrade in self.history_review_items()
                       if (pending if kind=='unverified' else upgrade)]
            matches.sort(key=lambda s:(s['savedAt'],s['occurrence']),reverse=True)
            return dict(items=[self.history_review_row(s) for s in matches[offset:offset+20]],total=len(matches))

    def manual_slot(self,target):
        row,slot = self.completed_slot(target)
        if not slot.get('unverifiedReason') or not slot.get('savedFileId'):
            raise Problem('Refresh Completed and choose a saved unverified video.',reason='completed_stale')
        return row,slot

    def review_manual(self,target,review_token=None):
        deadline = self.monotonic()+MANUAL_OPERATION_SECONDS
        with self.guard:
            version = self.folder_version
            self.check_review_scope(version)
            row,slot = self.manual_slot(target)
            known = self.manual_reviews.get(review_token)
            if (known and (known['slot'] is not slot or known['record'] is not slot.get('manual')
                           or known['version']!=version or self.monotonic()>=known['expires'])):
                known = None
            cfg = self.config
            record = slot.get('manual')
            if 'manual' in slot and not record:
                raise Problem('Check the private manual verification record')
            # Dev be0d0ce1 stored the exact selected paths as display-only outcomes.
            originals = record['originals'] if record else [c for c in (row or {}).get('cleanup',[])
                if c['result'] in ('Kept · Upgrade did not complete','Kept · Awaiting manual review')]
            if record and record.get('remove') is False:
                originals = []
        if known and not known['blockedCopies']:
            try:
                self.check_saved_stamp(slot,known if known['choices'] else None)
                for i,(copy,_) in known['choices'].items():
                    root,hit = reviewed_original(copy.path,cfg,originals[i].get('stage'))
                    if root!=copy.root or hit!=copy.hit:
                        raise Problem('Original changed since inspection')
            except MEDIA_ERRORS:
                pass  # Show current evidence before the browser can verify or remove anything.
            else:
                with self.guard:
                    if self.manual_reviews.get(review_token) is known:
                        self.check_manual(known)
                        return dict(token=review_token,evidence=known['evidence'])
        replacement = self.inspect_saved_replacement(slot)
        blocked = ''
        side = None
        if originals:
            try:
                side = replacement_file(slot)
                expected = record.get('sidecar') if record else None
                if side and slot.get('savedMount') and isinstance(expected,list):
                    expected = list(on_device(expected,side[0]))
                if record and 'sidecar' in record and expected!=(list(side) if side else None):
                    raise Problem('Replacement sidecar changed or could not be saved')
                if not slot.get('sourceId') or slot.get('multiple'):
                    raise Problem('Ambiguous replacement identity')
            except MEDIA_ERRORS as exc:
                blocked = str(exc) if isinstance(exc,Problem) else 'Check the replacement and sidecar'
        choices,display = {},[]
        for i,old in enumerate(originals):
            if self.monotonic()>=deadline:
                raise Problem('File review timed out. Check the comparison folders and retry.')
            if old['result']=='Removed after verified upgrade':
                continue
            item = dict(index=i,path=old['path'])
            display.append(item)
            try:
                if blocked:
                    raise Problem(blocked)
                stage = None
                if old['result'].startswith('Removal pending'):
                    stage = old.get('stage')
                    if not isinstance(stage,str) or not re.fullmatch(r'\.tube-delete-[a-f0-9]{24}',stage):
                        raise Problem('Original may have changed. '+old['result'])
                    # An interruption before a move leaves the exact original
                    # and no staging entry. Never infer success from absence.
                if old.get('hadSidecar'):
                    raise Problem('Original selection included an adjacent JSON file')
                root,hit = reviewed_original(old['path'],cfg,stage)
                if 'stamp' in old:
                    approved = old.get('root',root)
                    if (approved['path']!=root['path'] or approved['ino']!=root['ino']
                            or approved.get('nfs')!=root.get('nfs')):
                        raise Problem('Approved export changed. Restore the original comparison folder.')
                    stamp = old['stamp']
                    folders = list(hit.directory.location()[1])
                    if 'nfs' in approved:
                        folders = [str(stamp[0])+':'+f.split(':')[1] for f in folders]
                        stamp = on_device(stamp,hit.stamp[0])
                    if hit.stamp!=tuple(stamp) or folders!=old['folders']:
                        raise Problem('Original changed since selection')
                with candidate_reader(root,hit) as fd:
                    media = inspect_media(fd,Path(hit.name).suffix.lower()[1:],slot,manual=True)
                    if os.listxattr(fd):
                        raise Problem('Extended file attributes may contain additional metadata')
                item.update({k:v for k,v in media[0].items() if k!='chapterInfo'})
                copy = UpgradeCopy(root,hit,media[0]['quality'])
                if old.get('quality',copy.quality)!=copy.quality:
                    raise Problem('Original resolution changed')
                differences = manual_differences(media,replacement)
                # The original approval binds this exact file even without embedded
                # tags. A manual acceptance binds the private replacement occurrence.
                reason = preservation_issue(media,replacement)
                automatic = bool(record and record.get('remove') is True and old.get('root')
                                 and not reason and not old['result'].startswith('Removal pending'))
                if reason and reason not in differences:
                    differences.append(reason)
                item.update(differences=differences,automatic=automatic,
                            confirmIdentity='stamp' not in old or not media[0]['exact'])
                choices[i] = (copy,item)
            except MEDIA_ERRORS as exc:
                if old['result'].startswith('Removal pending'):
                    item['blocked'] = 'Original may have changed. '+old['result']
                elif isinstance(exc,OSError):
                    item['blocked'] = str(folder_problem('Original folder',exc,'Settings → Duplicates & upgrades'))
                else:
                    item['blocked'] = str(exc) if isinstance(exc,Problem) else 'File changed or not measurable'
        with self.guard:
            self.check_review_scope(version)
            if self.manual_slot(target)[1] is not slot or slot.get('manual') is not record:
                raise Problem('Saved verification changed. Refresh and review again.',reason='completed_review_changed')
            now = self.monotonic()
            self.manual_reviews = {k:v for k,v in self.manual_reviews.items() if v['expires']>now}
            if len(self.manual_reviews)>=200:
                del self.manual_reviews[next(iter(self.manual_reviews))]
            token = secrets.token_hex(16)
            # Compare refreshed evidence across helper lifetimes. Permissions and
            # temporary tokens remain local to the helper that issued them.
            evidence = hashlib.sha256(json.dumps([
                [slot.get(k) for k in ('id','occurrence','savedFolder','savedFolderId','savedMount','savedFileId')],
                record,replacement[0],side,display,[(i,copy_record(copy)) for i,(copy,_) in choices.items()]
            ],sort_keys=True).encode()).hexdigest()
            self.manual_reviews[token] = dict(target=target,ticket=row['ticket'] if row else None,
                slot=slot,record=record,version=version,evidence=evidence,
                originals=originals,side=side,choices=choices,blockedCopies=any(item.get('blocked') for item in display),
                expires=now+min(MANUAL_REVIEW_SECONDS,cfg['fileReviewMinutes']*60))
            return dict(token=token,evidence=evidence,verified=bool(record and record['accepted']),
                        replacementPath=str(Path(slot['savedFolder'])/slot['filename']),
                        replacement={k:v for k,v in replacement[0].items() if k!='chapterInfo'},copies=display)

    def check_manual(self,review):
        self.check_review_scope(review['version'])
        row,slot = self.manual_slot(review['target'])
        if self.monotonic()>=review['expires']:
            raise self.expired_manual_approval()
        if slot is not review['slot'] or slot.get('manual') is not review['record']:
            raise Problem('Saved verification changed. Refresh and review again.',reason='completed_review_changed')
        return row,slot

    @staticmethod
    def expired_manual_approval():
        return Problem('Removal approval expired. Refresh the review and check the selected copies before verifying.',
                       reason='removal_approval_expired')

    def save_manual(self,review,originals,*,removed=False):
        # A completed unlink must be recorded even if the grant just expired.
        # The caller holds the same guard through the move and this checkpoint.
        row,slot = self.manual_slot(review['target']) if removed else self.check_manual(review)
        record = dict(review['record'] or {},version=1,accepted=True,originals=originals)
        prior = slot.copy()
        slot.update(manual=record,verifiedQuality=manual_quality(slot))
        try:
            save_history(self.records_path,self.records,self.details)
            if removed:
                sync_directory(self.records_path.parent)
        except OSError:
            if not removed:
                slot.clear()
                slot.update(prior)
                raise Problem('Could not save acceptance. Check private history and available space.') from None
            self.history_error = True
        review['record'] = record
        self.seen_version = secrets.token_hex(16)
        if row is not None:
            manual_display(row,slot)
            if row.get('canDelete'):
                # A confirmation from before verification or cleanup cannot
                # authorize deleting a replacement after its originals go.
                row['deleteTicket'] = secrets.token_hex(8)
        self.checkpoint()
        if self.history_error:
            raise Problem('Cleanup changed. Check private history before continuing.')

    @staticmethod
    def completed_folder_problem(exc):
        problem = folder_problem('Saved folder',exc,DOWNLOAD_FOLDER_SETTING)
        return Problem(str(problem),reason='saved_folder_inaccessible')

    @staticmethod
    def completed_parent(slot):
        parent = saved_parent(slot)
        try:
            if not os.access('.',os.R_OK|os.X_OK,dir_fd=parent):
                raise PermissionError(errno.EACCES,'Access denied')
        except BaseException:
            os.close(parent)
            raise
        return parent

    @classmethod
    def inspect_saved_replacement(cls,slot):
        cls.check_saved_stamp(slot)
        return replacement_file(slot,inspect=True)

    @classmethod
    def check_saved_stamp(cls,slot,review=None):
        parent = cls.completed_parent(slot)
        try:
            try:
                current = os.stat(slot['filename'],dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:
                raise Problem('Saved file is missing from its original folder.',reason='saved_file_missing') from None
            if file_stamp(current)!=saved_stamp(parent,slot['savedFileId']) or not stat.S_ISREG(current.st_mode):
                raise Problem('Saved file changed. Check the original saved file.',reason='saved_file_changed')
            if not os.access(slot['filename'],os.R_OK,dir_fd=parent,follow_symlinks=False):
                raise Problem('Saved file is inaccessible. Check its read permissions.',reason='saved_file_inaccessible')
            if review is not None:
                name = Path(slot['filename']).with_suffix('.json').name
                try:
                    side = file_stamp(os.stat(name,dir_fd=parent,follow_symlinks=False))
                except FileNotFoundError:
                    side = None
                if side!=(saved_stamp(parent,review['side']) if review['side'] else None):
                    raise Problem('Replacement sidecar changed')
        finally:
            os.close(parent)

    def complete_manual(self,review,selections,automatic=()):
        choices = review['choices']
        selected = {}
        if not isinstance(selections,list):
            raise Problem('Select the exact copies to remove')
        for choice in selections:
            i = choice.get('index') if isinstance(choice,dict) else None
            if type(i) is not int or i not in choices or i in selected:
                raise Problem('Choose each available original only once')
            original,item = choices[i]
            if (choice.get('confirmed') is not True or choice.get('differences')!=item['differences']
                    or item['confirmIdentity'] and choice.get('identity') is not True):
                raise Problem('Confirm the identity and all listed differences for each copy')
            selected[i] = original
        slot = review['slot']
        replacement = self.inspect_saved_replacement(slot)
        originals = list((review['record'] or {}).get('originals',review['originals']))
        # Pin legacy paths before any move. A later retry cannot adopt a
        # different inode under the same name, even after a partial failure.
        stages = {i:'.tube-delete-'+secrets.token_hex(12) for i in selected}
        for i,original in selected.items():
            originals[i] = dict(copy_record(original,
                f'Removal pending · Outcome uncertain. Check {stages[i]} beside the original before retrying'),
                stage=stages[i])
        with self.guard:
            self.check_manual(review)
            if self.history_error:
                raise Problem('Check private history before continuing')
            self.check_saved_stamp(slot)
            if not selected and (review['record'] or {}).get('accepted'):
                return dict(accepted=True,alreadyAccepted=True,
                            cleanup=[dict(path=c['path'],result=c['result']) for c in originals])
            self.save_manual(review,originals)
        def outcome(index,result,**updates):
            nonlocal originals
            originals = originals.copy()
            originals[index] = dict(originals[index],result=result,**updates)
            originals[index].pop('stage',None)
            self.save_manual(review,originals,removed=result.startswith('Removed'))

        for i,original in selected.items():
            job = dict(manualReview=review,info=slot,automatic=i in automatic,differences=choices[i][1]['differences'],
                       effects=dict(stage=stages[i]),removed=partial(outcome,i,'Removed after verified upgrade'))
            try:
                self.remove_older(job,original,replacement)
            except MEDIA_ERRORS as exc:
                if (originals[i]['result'].startswith('Removed')
                        or job['effects'].get('moved') and 'restored' not in job['effects']):
                    raise
                with self.guard:
                    stamp = job['effects'].get('restored',originals[i]['stamp'])
                    reason = str(exc) if isinstance(exc,Problem) else 'File changed, inaccessible or unavailable'
                    outcome(i,'Kept · '+reason,stamp=stamp)
        return dict(accepted=True,cleanup=[dict(path=c['path'],result=c['result']) for c in originals])

    def finish_upgrades(self,data):
        entries = data.get('entries')
        if (set(data)!={'op','approved','entries'} or data['approved'] is not True
                or not isinstance(entries,list) or not 1<=len(entries)<=100):
            raise Problem('Confirm the selected videos and permanent removal count.')
        # Validate the whole selection before consuming a token or moving a file.
        # Only the helper can classify a removal as previously authorized.
        pending,targets,paths = [],set(),set()
        # Bind aliases too. Device numbers can differ across mounts of the
        # same export, so conservatively reject matching inode and file stamps.
        replacement_stamps,original_stamps = set(),set()
        with self.guard:
            for entry in entries:
                if not isinstance(entry,dict) or set(entry)!={'token','automatic','remove'}:
                    raise Problem('Choose reviewed videos and exact copies.')
                token = entry['token']
                review = self.manual_reviews.get(token) if isinstance(token,str) else None
                if not review:
                    raise self.expired_manual_approval()
                _,slot = self.check_manual(review)
                target = str(Path(slot['savedFolder'])/slot['filename'])
                stamp = tuple(slot['savedFileId'][1:])
                if target in targets or stamp in replacement_stamps:
                    raise Problem('Choose each replacement only once.')
                targets.add(target)
                replacement_stamps.add(stamp)
                automatic,explicit = entry['automatic'],entry['remove']
                if (not isinstance(automatic,list) or not isinstance(explicit,list)
                        or len(automatic)+len(explicit)>len(review['choices'])):
                    raise Problem('Choose the exact copies to remove.')
                selections = []
                for i in automatic+explicit:
                    if type(i) is not int or i not in review['choices']:
                        raise Problem('Original unavailable. Review the files again.')
                    copy,item = review['choices'][i]
                    if i in automatic and not item['automatic']:
                        raise Problem('Review the identity and differences before removing this original.')
                    if copy.path in paths or copy.hit.stamp[1:] in original_stamps:
                        raise Problem('Select each original only once.')
                    paths.add(copy.path)
                    original_stamps.add(copy.hit.stamp[1:])
                    selections.append(dict(index=i,confirmed=True,identity=True,differences=item['differences']))
                pending.append((token,review,selections,automatic))
            if targets & paths or replacement_stamps & original_stamps:
                raise Problem('A selected original is also a selected replacement. Exclude it from removal.')
            for token,_,_,_ in pending:
                del self.manual_reviews[token]
        removed,results = 0,[]
        for _,review,selections,automatic in pending:
            try:
                result = self.complete_manual(review,selections,automatic)
            except MEDIA_ERRORS as exc:
                # A later copy can fail after earlier unlinks and verification
                # are durable. Report exactly what was committed for this row.
                record = review['record'] or {}
                result = dict(accepted=record.get('accepted',False),
                              cleanup=[dict(path=c['path'],result=c['result']) for c in record.get('originals',[])],
                              error=str(exc) if isinstance(exc,Problem) else
                              'Check access to the saved video and comparison folder, then retry.')
            removed += sum(c['index']<len(result['cleanup']) and
                           result['cleanup'][c['index']]['result']=='Removed after verified upgrade'
                           for c in selections)
            results.append(dict(result,ticket=review['ticket'],occurrence=review['slot']['occurrence']))
        return dict(results=results,removed=removed)

    def manual_action(self,data):
        op = data['op']
        with self.guard:
            if self.reviewing>=2:
                raise Problem('Two reviews are running. Try again when one finishes.')
            self.reviewing += 1
        try:
            if op=='finishUpgrades':
                with self.cleanup_lock:
                    return self.finish_upgrades(data)
            if op=='reviewUnverified':
                target = self.completed_request(data,refresh=True)
                token = data.get('reviewToken')
                if token is not None and (not isinstance(token,str) or not re.fullmatch('[a-f0-9]{32}',token)):
                    raise Problem('Choose one saved review.')
                return self.review_manual(target,token)
            token = data.get('token')
            with self.guard:
                review = self.manual_reviews.get(token) if isinstance(token,str) else None
                if not review:
                    raise self.expired_manual_approval()
                self.check_manual(review)
                if op=='verifyCompleted' and set(data)=={'op','token','approved','remove'} and data['approved'] is True:
                    del self.manual_reviews[token]
                    review['expires'] = min(review['expires'],self.monotonic()+MANUAL_OPERATION_SECONDS)
                elif (op=='openOriginal' and set(data)=={'op','token','index'}
                      and type(data['index']) is int and data['index'] in review['choices']):
                    original,_ = review['choices'][data['index']]
                else:
                    raise Problem('Confirm an exact saved video and selected originals.')
            if op=='openOriginal':
                with candidate_reader(original.root,original.hit):
                    with self.guard:
                        self.check_manual(review)
                        process = self.start_file_opener(original.path)
                return self.folder_opened(process,'original video')
            with self.cleanup_lock:
                return self.complete_manual(review,data['remove'])
        except Problem:
            raise
        except OSError as exc:
            raise self.completed_folder_problem(exc) from None
        except MEDIA_ERRORS:
            raise Problem('File changed or inaccessible. Refresh Completed and review again.') from None
        finally:
            with self.guard:
                self.reviewing -= 1

    def approve_upgrade(self,job,request):
        approval = request.get('upgrade')
        info = job['info']
        tokens = approval.get('tokens') if isinstance(approval,dict) else None
        if (not isinstance(tokens,list) or not 1<=len(tokens)<=2*CANDIDATES_PER_ROW
                or any(not isinstance(token,str) for token in tokens) or len(set(tokens))!=len(tokens)
                or set(approval)!={'approved','id','sourceId','height','tokens','remove'}
                or approval['approved'] is not True or type(approval['remove']) is not bool
                or not job['fixedQuality'] or job['override'] or type(approval['height']) is not int
                or approval['height']!=job['height'] or approval['id']!=job['id']
                or not info.get('sourcePage') or info.get('multiple') or approval['sourceId']!=info['sourceId']
                or not os.access('/usr/bin/ffmpeg',os.X_OK)):
            raise Problem('Confirm the exact upgrade, source and copies with the updated script and FFmpeg.')
        copies = []
        for token in tokens:
            root,hit,epoch = self.inspection_target(dict(token=token,folderVersion=request.get('folderVersion')))
            by_source = self.candidate_reviews[token].measured or {}
            measured = by_source.get((job['id'],info['sourceId'],epoch))
            if not measured or self.monotonic()>=measured[1] or measured[0]>=job['height']:
                raise Problem('Check each lower-quality copy for this video again.')
            copies.append(UpgradeCopy(dict(root),hit,measured[0]))
        if len({copy.path for copy in copies})!=len(copies):
            raise Problem('Choose each upgrade copy only once.')
        job.update(upgradeCopies=copies,removeCopies=approval['remove'],upgradeVersion=self.folder_version,
                   upgradeSource=info['sourceId'],upgradeHeight=job['height'])

    def approve_persistent_upgrade(self,job,row,data):
        approval = row.get('upgrade')
        if not isinstance(approval,dict) or set(approval)!={'tokens','remove'}:
            raise Problem('Confirm the exact upgrade and reviewed copies.')
        self.approve_upgrade(job,dict(folderVersion=data.get('folderVersion'),upgrade=dict(
            approval,approved=True,id=job['id'],height=job['height'],sourceId=job['info'].get('sourceId'))))

    def check_upgrade(self,job):
        if 'manualReview' in job:
            self.check_manual(job['manualReview'])
            return
        self.authorized(job)
        if self.cleanup_pending.get(job.get('occurrence'),{}).get('cancelled'):
            raise Problem('Cancelled')
        if 'cleanupSlot' in job and not any(slot is job['cleanupSlot'] for slot in self.details.get(job['id'],())):
            raise Problem('Saved occurrence changed')
        if (job['upgradeVersion']!=self.folder_version or job['height']!=job['upgradeHeight']
                or job_source(job).get('sourceId')!=job['upgradeSource'] or job['info'].get('multiple')):
            raise Problem('Approved folders or video changed')

    @staticmethod
    def publication_device(job,fd):
        library,folder,_ = job['publication']
        info,_,key = filesystem(fd,library)
        if key!=job.get('publicationFolderId',f'{folder[0]}:{folder[1]}'):
            raise Problem('Publication folder changed. Check the original download folder or export.')
        return info.st_dev

    def verify_publication(self,job):
        if 'manualReview' in job:
            review = job['manualReview']
            self.check_saved_stamp(review['slot'],review)
            return
        library,folder,files = job['publication']
        parent = open_directory_chain(library,lambda:None)
        try:
            device = self.publication_device(job,parent)
            for name,identity in files.items():
                current = os.stat(name,dir_fd=parent,follow_symlinks=False)
                if file_identity(current)!=on_device(identity,device) or not stat.S_ISREG(current.st_mode):
                    raise Problem('Published file changed')
                if name==job['filename'] and file_stamp(current)!=on_device(job['publishedStamp'],device):
                    raise Problem('Published video changed')
                if name!=job['filename'] and file_stamp(current)!=on_device(job['sidecarStamp'],device):
                    raise Problem('Published sidecar changed')
        finally:
            os.close(parent)

    def published_media(self,job):
        library,folder,files = job['publication']
        self.verify_publication(job)
        directory = os.open(library,DIRECTORY_FLAGS)
        try:
            device = self.publication_device(job,directory)
            for name,identity in files.items():
                fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
                try:
                    if mount_number(fd)!=mount_number(directory) or file_identity(os.fstat(fd))!=on_device(identity,device):
                        raise Problem('Published file changed')
                    if name!=job['filename']:
                        os.fsync(fd)
                    else:
                        # The video was synced before linking. Only the header
                        # comparison against the originals is still required.
                        result = inspect_media(fd,job['ext'],job['info'])
                        if not result[0]['exact'] or result[0]['quality']!=job['upgradeHeight']:
                            raise Problem('Published identity or quality did not verify')
                finally:
                    os.close(fd)
            os.fsync(directory)
        finally:
            os.close(directory)
        self.verify_publication(job)
        return result

    def remove_older(self,job,original,published):
        root = original.root
        hit = current_hit(root,original.hit,lambda:None)
        path,_ = hit.directory.location()
        with self.guard:
            self.check_upgrade(job)
        with candidate_reader(root,hit) as fd:
            old = inspect_media(fd,Path(hit.name).suffix.lower()[1:],job['info'],
                                **({'manual':True} if 'manualReview' in job else {}))
            if old[0]['quality']!=original.quality:
                raise Problem('Measured quality changed')
            if 'manualReview' in job:
                differences = manual_differences(old,published)
                reason = preservation_issue(old,published)
                if reason and reason not in differences:
                    differences.append(reason)
                if differences!=job['differences'] or job.get('automatic') and reason:
                    raise Problem('Comparison changed. Review differences again.')
            else:
                reason = retention_reason(old,published)
                if reason:
                    raise Problem(reason)
            if os.listxattr(fd):
                raise Problem('Extended file attributes may contain additional metadata')
        # Probe and sync outside the queue lock. Compare both pinned stamps
        # again on either side of the move, while the grant is still live.
        if 'manualReview' in job:
            review = job['manualReview']
            live_side = replacement_file(review['slot'])
            expected = review['side']
            if live_side and expected and review['slot'].get('savedMount'):
                expected = on_device(expected,live_side[0])
            if live_side!=expected:
                raise Problem('Replacement sidecar changed')
        def check_before_move(parent):
            verified_candidate_parent(root,hit,time.monotonic()+FOLDER_SECONDS,read_media=True)
            self.check_upgrade(job)
            self.verify_publication(job)
            check_removal_path(parent,hit.name,hit.stamp)
        def commit():
            if current_hit(root,hit,lambda:None)!=hit:
                raise Problem('Original mount changed during removal. Check the original folder.')
            self.check_upgrade(job)
            self.verify_publication(job)
        with self.guard:
            if 'manualReview' in job:
                # The pending recovery record was atomically renamed. Persist
                # that name before removing a copy on another filesystem.
                if not self.records_path:
                    raise Problem('Private history unavailable')
                sync_directory(self.records_path.parent)
            publication = path,hit.directory.identity,{hit.name:hit.stamp[:4]}
            effects = job.setdefault('effects',{})
            try:
                remove_publication(publication,commit,before_move=check_before_move,effects=effects)
            finally:
                # An empty staging directory can outlive a successful unlink.
                if effects.get('removed') and 'manualReview' in job:
                    job['removed']()
            # Removing a link changes the inode stamp for every alias. Other files keep their reviews.
            for token,review in list(self.candidate_reviews.items()):
                if review.hit.stamp[:2]==hit.stamp[:2]:
                    del self.candidate_reviews[token]
            self.clear_candidate_scan(keep_reviews=True)
            for kind in ('names','embedded'):
                self.folder_runs.pop((kind,root['path']),None)
            self.next_index = 0

    def prepare_cleanup(self,job,slot):
        if (not job.get('taggedUpgrade') or not job.get('removeCopies') or slot.get('unverifiedReason')
                or 'savedFileId' not in slot or job['metadata'] and 'sidecarStamp' not in job
                or job['upgradeVersion']!=self.folder_version or job['cancel'].is_set()):
            return
        occurrence = job['occurrence']
        self.cleanup_pending[occurrence] = dict(id=job['id'],ticket=job['ticket'],number=job['number'],
            sourceId=job['upgradeSource'],height=job['upgradeHeight'],video=slot['savedFileId'],
            sidecar=job.get('sidecarStamp'),originals=job['originals'],copies=recovery_copies(job),
            grants=job['grants'],stages={},outcomes={})
        # Persist the removal proof before committing history. A crash before
        # history cannot authorize removal of any original.
        self.checkpoint(force=True)
        if self.session_error:
            self.cleanup_pending.pop(occurrence,None)

    def replay_cleanup(self,occurrence):
        with self.guard:
            saved = self.cleanup_pending[occurrence]
            key = saved['id']
            slot = next((s for s in self.details.get(key,()) if s and s['occurrence']==occurrence),None)
            if (not slot or not slot.get('savedFolder') or slot.get('savedFileId')!=saved['video']
                    or not slot.get('verifiedQuality') or slot.get('unverifiedReason')
                    or slot['verifiedQuality']!=saved['height'] or slot.get('sourceId')!=saved['sourceId']
                    or not navigation_pages(stored_source(slot,key))):
                raise ValueError('Publication proof unavailable')
            copies = restored_originals(saved['originals'],saved)
            if not copies or any(c.quality>=saved['height'] for c in copies):
                raise ValueError('Invalid original quality')
            for i,stage in saved['stages'].items():
                if not i.isdecimal() or not re.fullmatch(r'\.tube-delete-[0-9a-f]{24}',stage):
                    raise ValueError('Invalid staged removal')
            for i,result in saved['outcomes'].items():
                if not i.isdecimal() or not isinstance(result,str) or not result.startswith(('Kept · ','Removed after verified upgrade','Removal pending · ')):
                    raise ValueError('Invalid removal outcome')
            name = slot['filename']
            files = {name:tuple(saved['video'][:4])}
            side = saved['sidecar']
            if side is not None:
                if not isinstance(side,list) or len(side)!=5 or any(type(n) is not int for n in side):
                    raise ValueError('Invalid published sidecar')
                files[Path(name).with_suffix('.json').name] = tuple(side[:4])
            folder = tuple(map(int,slot['savedFolderId'].split(':')))
            permitted = (not saved.get('cancelled') and self.config['rights'] and all(saved['grants'][k]==self.grants[k] for k in ('rights','copies'))
                         and all(c.root in self.config['compareFolders'] for c in copies))
            job = dict(id=key,ticket=saved['ticket'],number=saved['number'],info=slot,height=saved['height'],
                       filename=name,ext=Path(name).suffix[1:],epoch=self.permission_epoch,cancel=threading.Event(),
                       upgradeHeight=saved['height'],upgradeSource=saved['sourceId'],upgradeCopies=copies,
                       removeCopies=True,upgradeVersion=self.folder_version if permitted else None,
                       occurrence=occurrence,cleanupSlot=slot,publication=(Path(slot['savedFolder']),folder,files),
                       publicationFolderId=slot.get('savedMount',slot['savedFolderId']),
                       publishedStamp=tuple(saved['video']),sidecarStamp=side)
        with self.cleanup_lock:
            self.finish_upgrade(job,True)
        with self.guard:
            row = next((r for r in self.history if r.get('occurrence')==occurrence),None)
            if row is None:
                row = dict(session_row(dict(slot,height=job['height'],number=job['number'],state='Saved'),True),
                           ticket=job['ticket'],retry=False,resumable=False,idle=None)
                self.history.appendleft(row)
            row['cleanup'] = job['cleanup']

    def resume_cleanups(self):
        try:
            while True:
                with self.guard:
                    if self.stopping or self.session_error or self.history_error or not self.cleanup_replay:
                        return
                    occurrence = self.cleanup_replay[0]
                try:
                    self.replay_cleanup(occurrence)
                except (OSError,Problem,ValueError,KeyError,TypeError,AttributeError):
                    self.events.appendleft('Could not verify the interrupted upgrade. Check the saved file.')
                with self.guard:
                    if self.session_error:
                        return
                    self.cleanup_replay.popleft()
                    self.cleanup_pending.pop(occurrence,None)
                    self.checkpoint(force=True)
        finally:
            with self.guard:
                self.cleanup_running = False

    def finish_upgrade(self,job,verified):
        job['state'] = 'Checking older copies'
        self.stage(job,'cleanup')
        reason = ''
        if not job['removeCopies']:
            reason = 'Removal disabled'
        elif not verified or 'frozen' in job and job.get('occurrence') not in self.cleanup_pending:
            reason = 'Metadata or publication could not be verified'
        else:
            try:
                published = self.published_media(job)
            except MEDIA_ERRORS:
                reason = 'Published file could not be verified'
        outcomes = []
        journal = self.cleanup_pending.get(job.get('occurrence'))
        for i,original in enumerate(job['upgradeCopies']):
            index = str(i)
            if journal and index in journal['outcomes']:
                outcomes.append(dict(path=original.path,result=journal['outcomes'][index]))
                continue
            message = 'Kept · '+reason
            if not reason:
                try:
                    if journal:
                        self.check_upgrade(job)
                        stage = journal['stages'].get(index)
                        if stage:
                            # The previous worker may have moved the original.
                            # Reuse its stage only when the original is intact.
                            try:
                                verified_candidate_parent(original.root,original.hit,time.monotonic()+FOLDER_SECONDS)
                                parent = open_directory_chain(Path(original.path).parent,lambda:None)
                                try:
                                    os.stat(stage,dir_fd=parent,follow_symlinks=False)
                                finally:
                                    os.close(parent)
                            except FileNotFoundError as exc:
                                if exc.filename!=stage:
                                    raise Problem('Interrupted removal. Check '+stage+' beside the original.')
                            else:
                                raise Problem('Interrupted removal. Check '+stage+' beside the original.')
                        else:
                            stage = '.tube-delete-'+secrets.token_hex(12)
                            with self.guard:
                                journal['stages'][index] = stage
                                self.checkpoint(force=True)
                                if self.session_error:
                                    raise Problem('Could not save the removal decision')
                        job['effects'] = dict(stage=stage)
                    self.remove_older(job,original,published)
                    message = 'Removed after verified upgrade'
                except Problem as exc:
                    message = ('Removal pending · '+str(exc) if str(exc).startswith('Interrupted removal.')
                               else 'Kept · '+str(exc))
                except MEDIA_ERRORS:
                    message = 'Kept · File changed, inaccessible or could not be verified'
                if job.pop('effects',{}).get('removed') and message.startswith('Kept'):
                    self.event(job,message.removeprefix('Kept · '))
                    message = 'Removed after verified upgrade'
            outcomes.append(dict(path=original.path,result=message))
            if journal:
                with self.guard:
                    journal['outcomes'][index] = message
                    self.checkpoint(force=True)
                    if self.session_error:
                        reason = 'Could not save the removal outcome'
        with self.guard:
            job['cleanup'] = outcomes
            for outcome in outcomes:
                self.event(job,outcome['result'])

    def tag_candidate(self,data):
        info = data.get('info')
        token = data.get('token')
        if (set(data)!={'op','token','info','approved','version','folderVersion','exportSource'}
                or data.get('approved') is not True or data.get('version')!=3
                or not isinstance(token,str) or not isinstance(info,dict)):
            raise Problem('Confirm one file and its source page before tagging.')
        page = page_metadata(info)
        source = source_fields(info,page.get('id'))
        if (not page.get('id') or not page.get('title') or not source.get('sourcePage')
                or source.get('multiple') or info.get('sourceWithheld')):
            raise Problem('Tagging requires a single video with a validated source page.')
        page.update(source)
        with self.guard:
            scan = self.name_cache
            evidence = self.candidate_opens.get(token)
            if not scan or not evidence or self.monotonic()>=scan[0]:
                raise Problem(f'Candidate expired. Run {REFRESH_FOLDERS_SETTING}.')
            _,index,hit = evidence
            root = self.config['compareFolders'][index]
            epoch = self.permission_epoch,self.source_export_epoch
            export = data['exportSource']
            def check():
                if (self.stopping or not self.config['rights'] or self.folder_version!=data['folderVersion']
                        or export is not self.config['exportSource']
                        or epoch!=(self.permission_epoch,self.source_export_epoch)):
                    raise Problem('Permission or settings changed. Review the file again.')
            check()
            if not self.tagging.acquire(blocking=False):
                raise Problem('Another file is being tagged. Wait for it to finish.')
            self.reviewing += 1
        try:
            return self.write_candidate(root,hit,page,export,check)
        except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError) as exc:
            raise Problem('Could not safely tag the file. Check access, space and the folder scan.') from exc
        finally:
            with self.guard:
                self.reviewing -= 1
                self.tagging.release()

    def write_candidate(self,root,hit,page,export,check):
        hit = current_hit(root,hit,check)
        ext = Path(hit.name).suffix.lower()[1:]
        if ext not in ('mkv','mp4','m4v','webm'):
            raise Problem('Choose an MKV, MP4, M4V or WebM file.')
        def verify_location():
            verified_candidate_parent(root,hit,time.monotonic()+FOLDER_SECONDS,read_media=True)
        verify_location()
        path,identities = hit.directory.location()
        parent = open_directory_chain(path,lambda:None,identities)
        temp = '.tubepocket-'+secrets.token_hex(16)+'.tmp'
        try:
            def unchanged():
                if file_stamp(os.stat(hit.name,dir_fd=parent,follow_symlinks=False))!=hit.stamp:
                    raise Problem(f'Candidate changed. Run {REFRESH_FOLDERS_SETTING}.')
                try:
                    os.stat(Path(hit.name).with_suffix('.json'),dir_fd=parent,follow_symlinks=False)
                except FileNotFoundError:
                    return
                raise Problem('This file has an adjacent JSON file that would become stale.')
            unchanged()
            # Require write access to the file itself as well as its directory.
            with os.fdopen(os.open(hit.name,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent),'r+b') as original:
                src = original.fileno()
                before = os.fstat(src)
                if file_stamp(before)!=hit.stamp or before.st_nlink!=1 or before.st_mode & 0o7000:
                    raise Problem('File changed, has hard links or uses special permissions.')
                fd = os.open(temp,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600,dir_fd=parent)
                try:
                    quality,changed = tag_copy(src,fd,ext,page,export)
                    if changed:
                        staged = os.fstat(fd)
                        if (staged.st_uid,staged.st_gid)!=(before.st_uid,before.st_gid):
                            os.fchown(fd,before.st_uid,before.st_gid)
                        for key in os.listxattr(src):
                            os.setxattr(fd,key,os.getxattr(src,key))
                        os.fchmod(fd,stat.S_IMODE(before.st_mode))
                        os.fsync(fd)
                        verified = file_stamp(os.fstat(fd))
                    verify_location()
                    with self.guard:
                        check()
                        unchanged()
                        if changed:
                            if file_stamp(os.stat(temp,dir_fd=parent,follow_symlinks=False))!=verified:
                                raise Problem('Temporary output changed. Original kept.')
                            os.replace(temp,hit.name,src_dir_fd=parent,dst_dir_fd=parent)
                            temp = None
                            self.clear_candidate_scan()
                            for kind in ('names','embedded'):
                                self.folder_runs.pop((kind,root['path']),None)
                            self.next_index = 0
                    return dict(quality=quality,changed=changed)
                finally:
                    # A replaced pathname belongs to someone else. Only
                    # clean up the temporary inode created by this request.
                    try:
                        if temp and os.path.samestat(os.fstat(fd),os.stat(temp,dir_fd=parent,follow_symlinks=False)):
                            os.unlink(temp,dir_fd=parent)
                    finally:
                        os.close(fd)
        finally:
            os.close(parent)

    def present_candidates(self,rows,scan):
        now = self.monotonic()
        measured = {(review.index,review.hit):token for token,review in self.candidate_reviews.items()
                    if review.measured and review.expires>now}
        candidates = [list(files.items()) for files,_ in rows]
        output = [[] for _ in rows]
        overflow = [flag for _,flag in rows]
        remaining = CANDIDATE_RESPONSE_BYTES
        # Give each row a chance to show its first path before spending the remaining budget.
        for position in range(CANDIDATES_PER_ROW):
            for i,entries in enumerate(candidates):
                if position>=len(entries):
                    continue
                path,(index,hit,evidence,quality) = entries[position]
                identity = (path,hit.stamp)
                token = self.candidate_tokens.get(identity) or secrets.token_hex(16)
                candidate = dict(path=path,evidence=evidence,token=token,fileStamp=review_stamp(hit,self.config['compareFolders'][index]))
                # Progress polls can cross the scan deadline. Preserve a measurement
                # only for an identical file, without extending folder or tag access.
                reviewed = measured.get((index,hit))
                if reviewed and reviewed!=token:
                    candidate['reviewToken'] = reviewed
                if quality is not None:
                    candidate['quality'] = quality
                size = len(json.dumps(candidate))+2
                if size>remaining:
                    overflow[i] = True
                    continue
                remaining -= size
                output[i].append(candidate)
                prior = self.candidate_opens.get(token)
                if prior is None:
                    if len(self.candidate_opens)>=CANDIDATE_TOKENS:
                        expired,_,_ = self.candidate_opens.pop(next(iter(self.candidate_opens)))
                        self.candidate_tokens.pop(expired)
                    self.candidate_tokens[identity] = token
                # The passes share a token only for the same checked file. Keep its
                # sidecar check when the embedded pass adds evidence for that file.
                if prior is None or (hit.sidecar and not prior[2].sidecar):
                    self.candidate_opens[token] = (identity,index,hit)
                if token not in self.candidate_reviews:
                    if len(self.candidate_reviews)>=CANDIDATE_TOKENS:
                        self.candidate_reviews.pop(next(iter(self.candidate_reviews)))
                    self.candidate_reviews[token] = CandidateReview(index,hit,now+self.config['fileReviewMinutes']*60)
                elif hit.sidecar and not self.candidate_reviews[token].hit.sidecar:
                    self.candidate_reviews[token].hit = hit
        return dict(candidates=output,candidateOverflow=overflow,candidateScan=scan[3])

    def clear_candidate_scan(self,*,keep_reviews=False):
        self.name_cache = None
        if not keep_reviews:
            self.candidate_reviews.clear()
        self.candidate_opens.clear()
        self.candidate_tokens.clear()

    def update(self, config):
        if self.prefs and config != self.config:
            grants = self.grants.copy()
            if self.config['rights'] and not config['rights']:
                grants['rights'] = secrets.token_hex(16)
            if self.config['exportSource'] and not config['exportSource']:
                grants['export'] = secrets.token_hex(16)
            if any(self.config[key]!=config[key] for key in COMPARISON_SCOPE):
                grants['copies'] = secrets.token_hex(16)
            try:
                save_json(self.prefs,dict(config,_queueGrants=grants))
                if grants!=self.grants:
                    sync_directory(self.prefs.parent)
                self.grants = grants
            except OSError:
                raise Problem('Could not save download limits')
        if not config['diagnostics']:
            self.events.clear()
        changed = config['closePolicy'] != self.config['closePolicy']
        if config['rights']!=self.config['rights']:
            self.permission_epoch += 1
            self.recovery_stage = self.persistent_stage = None
            self.choices.clear()
            if not config['rights']:
                self.legacy_resume.clear()
            self.clear_candidate_scan()
            self.folder_version = secrets.token_hex(8)
        if self.config['folder']!=config['folder']:
            self.observed_folder = self.folder_error = None
        route_changed = any(self.config[key]!=config[key] for key in ('tagRoutes','folder'))
        if route_changed:
            self.route_version = secrets.token_hex(8)
        if route_changed or self.config['rights']!=config['rights']:
            self.route_previews.clear()
        if self.config['exportSource'] and not config['exportSource']:
            self.source_export_epoch += 1
        if config['fileReviewMinutes']!=self.config['fileReviewMinutes']:
            # Changing a lifetime cannot revive an expired approval.
            self.clear_candidate_scan()
            self.folder_version = secrets.token_hex(8)
        if any(config[key]!=self.config[key] for key in (*COMPARISON_SCOPE,'rights')):
            self.file_reviews.retain_roots({})
        if any(config[key]!=self.config[key] for key in COMPARISON_SCOPE):
            self.folder_runs.clear()
            self.next_index = 0
            self.scan_revoked.set()
            self.embedded_cache.store.retain_roots(config['compareOptions'])
            self.scan_revoked = threading.Event()
            self.clear_candidate_scan()
            self.folder_version = secrets.token_hex(8)
        self.config = config
        if changed:
            self.check_browser()
        self.pacer.set_rate(config['kib'])

    def clear_history(self, period):
        spans = {'hour':3600, 'day':86400, 'all':None}
        if period not in spans:
            raise Problem(f'History range received {str(period)[:30]}. Choose hour, day or all')
        cutoff = self.clock() - spans[period] if spans[period] else -math.inf
        # Retire committed link intents before erasing their history. Otherwise
        # a restart between the history and session writes recreates the save.
        if self.session_path:
            self.retry_history()
            if self.history_error:
                raise Problem('Could not save outstanding history. Check the private folder and retry.')
            self.confirm_publications()
            self.checkpoint(force=True)
            if self.session_error:
                raise Problem('Could not checkpoint the queue before clearing history. Check private/session.json.')
            try:
                sync_directory(self.session_path.parent)
            except OSError:
                raise Problem('Could not sync the queue before clearing history. Check the private folder.') from None
        kept = {}
        details = {}
        for key,times in self.records.items():
            older = [t for t in times if t < cutoff]
            if older:
                kept[key] = older
                if key in self.details:
                    details[key] = [slot for slot,t in zip(self.details[key],times) if t<cutoff]
        try:
            save_history(self.records_path, kept, details)
        except OSError:
            raise Problem('Could not clear history. Check the private folder') from None
        self.records, self.details = kept, details
        self.seen_version = secrets.token_hex(16)
        self.history_error = False
        self.history = deque((j for j in self.history if j['savedAt'] < cutoff), maxlen=100)
        self.prune_publications()

    def prune_publications(self):
        recent = {item['ticket'] for item in self.history}
        for ticket in self.publications.keys()-recent:
            del self.publications[ticket]

    def delete_saved(self, data):
        ticket = data.get('ticket')
        if (set(data)!={'op','ticket','approved'} or data.get('approved') is not True or
                not isinstance(ticket,str) or not re.fullmatch('[a-f0-9]{16}',ticket)):
            raise Problem('Deleting a save requires confirmation and one completed ticket')
        item = next((j for j in self.history if j.get('deleteTicket',j['ticket'])==ticket),None)
        if not item:
            return 'This Completed action is obsolete. Refresh the list. No files changed.',0
        ticket = item['ticket']
        key, stamp = item['id'],item['savedAt']
        if ticket not in self.publications or stamp not in self.records.get(key,[]):
            raise Problem('Cannot identify this save. Check the original download folder.')
        kept = dict(self.records)
        kept[key] = kept[key].copy()
        details = dict(self.details)
        slots = list(details.get(key,()))
        index = next((i for i,slot in enumerate(slots) if slot and slot['occurrence']==item.get('occurrence')),None)
        if index is None or kept[key][index]!=stamp:
            raise Problem('Cannot identify this save. Files kept.')
        slot = slots.pop(index)
        kept[key].pop(index)
        if slots:
            details[key] = slots
        else:
            details.pop(key,None)
        if not kept[key]:
            del kept[key]

        def commit():
            save_history(self.records_path,kept,details)
            self.records, self.details = kept, details
            self.seen_version = secrets.token_hex(16)
            self.history.remove(item)
            del self.publications[ticket]
            self.receipts = deque((r for r in self.receipts if r[1]!=ticket),maxlen=500)
            self.history_error = False
            self.event(item,'Deleted save and removed its history entry')
        publication = self.publications[ticket]
        files = publication[2]
        before = files.copy()
        try:
            remove_publication(publication,commit)
        except OSError:
            raise Problem('Could not delete this save. Check the original files and history folder.') from None
        finally:
            if self.publications.get(ticket) is publication and files!=before:
                # The move can change ctime even if history could not commit.
                # Only use stamps renewed by rollback for unchanged inodes.
                restored = slot.copy()
                name = item['filename']
                if files[name]!=before[name] and tuple(slot.get('savedFileId') or ())==before[name]:
                    restored['savedFileId'] = list(files[name])
                side = Path(name).with_suffix('.json').name
                manual = slot.get('manual') or {}
                expected_side = manual.get('sidecar')
                if (side in files and files[side]!=before[side] and isinstance(expected_side,list)
                        and tuple(expected_side)==before[side]):
                    restored['manual'] = dict(manual,sidecar=list(files[side]))
                if restored!=slot:
                    self.details[key][index] = restored
                    self.history_error = self.records_path is not None
                    self.retry_history()
        return 'Deleted the saved files and forgot this save.',1

    def event(self, job, message):
        if self.config['diagnostics']:
            stamp = datetime.datetime.now().strftime('%H:%M:%S')
            self.events.appendleft(f"{stamp} · #{job['number']} · {message}")

    @staticmethod
    def discard_partial(job):
        directory = job.pop('partial', None)
        job.pop('checkpoints',None)
        job.pop('completeVideo',None)
        job.pop('videoReusePending',None)
        if directory:
            try:
                directory.cleanup()
            except OSError as exc:
                # A partially removed directory is unsafe to resume. Always
                # release the worker slot, even on a disconnected volume.
                job['cleanupError'] = 'Temporary file cleanup failed · '+type(exc).__name__
                with suppress(OSError):
                    print(job['cleanupError'], directory.name, file=sys.stderr)

    def clear_partials(self, data):
        tickets = data.get('tickets')
        if (data.get('approved') is not True or set(data)!={'op','tickets','approved'}
                or not isinstance(tickets,list) or len(tickets)>max(1000,len(self.failed)+len(self.waiting)) or not all(
                    isinstance(t,str) and re.fullmatch('[a-f0-9]{16}',t) for t in tickets)):
            raise Problem('Clearing partial downloads requires confirmation and the displayed tickets')
        selected = set(tickets)
        count = 0
        for job in [*self.waiting,*self.failed.values()]:
            if job['ticket'] not in selected or 'partial' not in job:
                continue
            self.discard_partial(job)
            job.update(received=0,total=None,segmentsDone=0,meter=Meter())
            job.pop('etag',None)
            job.pop('sample',None)
            if job.get('cleanupError'):
                raise Problem(job['cleanupError'])
            self.event(job,'Partial data cleared by user. Start from beginning')
            count += 1
        return f'Cleared partial downloads · {count}. Active downloads and saved files kept.'

    def check_browser(self):
        policy = self.config['closePolicy']
        state = True if policy=='keep' else self.browser()
        # On an unreadable process list hold work until we can identify Firefox again.
        hold = None if state else policy
        if self.browser_hold!=hold:
            self.browser_hold = hold
            self.sync_holds()
            if self.config['diagnostics']:
                why = 'Firefox unavailable' if state is None else 'Firefox closed' if hold else 'Browser hold lifted'
                self.events.appendleft(f'{why} · policy {policy}')

    def poll_browser(self):
        with self.guard:
            if self.config['closePolicy']=='keep' or not (self.active or self.waiting or self.browser_hold):
                return
            self.check_browser()
            self.pump(checked=True)

    def review_list(self):
        return [dict(id=key,height=height) for key,height in self.pending.items()]

    def cancellable_tickets(self):
        # Published upgrades can still be checking originals for removal.
        tickets = [job['ticket'] for job in itertools.chain(self.active.values(),self.waiting,self.failed.values())
                   if not job.get('discard')]
        tickets.extend(record['ticket'] for record in self.cleanup_pending.values() if isinstance(record,dict)
                       and isinstance(record.get('ticket'),str) and not record.get('cancelled') and record['ticket'] not in tickets)
        return tickets

    def pending_revision(self):
        choices = [self.recovery_epoch,list(self.pending_details()),self.recovery_records]
        if self.persistent_stage:
            choices.append(self.persistent_stage[0]['batchId'])
        return hashlib.sha256(json.dumps(choices,sort_keys=True).encode()).hexdigest()

    def cancel_queue_revision(self, pending_revision):
        # Transfer progress must not invalidate the confirmation. A new ticket
        # or an edited saved choice from another panel must invalidate it.
        tickets = self.cancellable_tickets()
        choices = [tickets,pending_revision,
                   self.recovery_stage[0][0] if self.recovery_stage else None]
        return hashlib.sha256(json.dumps(choices,sort_keys=True).encode()).hexdigest()

    def replace_pending(self, items):
        if list(items.items()) != list(self.pending.items()):
            try:
                save_json(self.pending_path,items)
            except OSError:
                self.pending_error = True
                raise Problem('Cannot save the review list. Check the private folder') from None
            self.pending = items
            self.recovery_records = {k:v for k,v in self.recovery_records.items() if k in items}
            self.saved_instructions = {k:v for k,v in self.saved_instructions.items() if k in items}
            self.legacy_resume = self.legacy_resume.intersection(items)
            self.pending_sources = {k:v for k,v in self.pending_sources.items() if k in items}
            self.pending_titles = {k:v for k,v in self.pending_titles.items() if k in items}
            self.pending_tags = {k:v for k,v in self.pending_tags.items() if k in items}
            self.pending_preferences = {k:v for k,v in self.pending_preferences.items() if k in items}
        self.pending_error = False

    def confirm_publications(self):
        # Saving history also commits any older failed writes. Another worker
        # may still be checking its linked file outside the queue lock.
        for key,intent in list(self.publishing.items()):
            if any(slot and slot.get('occurrence')==intent['details']['occurrence']
                   for slot in self.details.get(key,())):
                del self.publishing[key]

    def retry_history(self):
        if self.history_error and self.records_path:
            try:
                save_history(self.records_path, self.records, self.details)
                sync_directory(self.records_path.parent)
                self.confirm_publications()
                self.history_error = False
            except OSError:
                pass

    def running_transfers(self):
        return any(not self.pausable(job) or job['ready'].is_set() for job in self.active.values())

    def finish_stop(self):
        # The durable choices must be in place before workers can discard partial data.
        self.stopping = True
        self.scan_revoked.set()
        for job in [*self.waiting,*self.failed.values()]:
            self.discard_partial(job)
        for job in self.active.values():
            job['discard'] = True
            job['cancel'].set()

    def update_readiness(self):
        # Called under guard for both inspection and final admission. A page
        # review can span several helper calls and several independent tabs.
        if self.session_error or self.history_error or self.pending_error or self.draft_error:
            return 'unsaved', 'Changes not saved. Check private/ and available space, then retry saving'
        if self.cleanup_running or self.admission.locked() or self.requests_in_flight:
            return 'busy', 'Wait for the current submission or request to finish'
        if self.reviewing or self.monotonic() < self.review_until:
            return 'busy', 'Wait for the current review to finish'
        if self.running_transfers():
            return 'busy', 'Wait for active transfers and processing to finish'
        jobs = [*self.active.values(), *self.waiting, *self.failed.values()]
        if not jobs:
            return 'idle', 'Ready to update'
        if not self.paused or any(job.get('run_paused') for job in jobs):
            return 'busy', 'Pause the queue and let transfers settle before updating'
        if not self.session_path:
            return 'unsaved', 'Session not saved. Check private/session.json before updating'
        # Even a held worker with zero measured bytes can have an in-flight
        # read or a partial segment. Only untouched waiting jobs are lossless.
        if self.active or self.failed or any('partial' in job or job.get('retry') or
                job.get('received') or job.get('segmentsDone') for job in self.waiting):
            return 'partials', 'Resume or finish retries first. Manual --discard-partials loses partial data and retry tickets'
        return 'paused', 'Waiting downloads will remain paused'

    def control(self, command, *, local=True):
        with self.guard:
            if command == b'status':
                readiness, message = self.update_readiness()
                return dict(self.badge(), updateReadiness=readiness, updateMessage=message, pending=len(self.pending), completed=len(self.history),
                            onDemand=self.on_demand, policy=self.config['closePolicy'],
                            sessionError=self.session_error or self.pending_error or self.history_error or self.draft_error,
                            version=DISPLAY_VERSION,
                            reviewing=self.reviewing)
            if command not in (b'stop', b'update', b'update-discard') or (not local and command!=b'stop'):
                return dict(error='Unknown engine command')
            if self.reviewing or self.admission.locked() or self.cleanup_running:
                return dict(error='Wait for the current review or submission to finish before stopping',
                            updateReadiness='busy')
            if command != b'stop':
                self.retry_history()
                if self.session_error and self.session_path:
                    self.checkpoint(force=True)
                readiness, message = self.update_readiness()
                if readiness not in ('idle','paused') and not (
                        command==b'update-discard' and readiness=='partials'):
                    return dict(error=message, updateReadiness=readiness)
            if self.active or self.waiting:
                if not local or not self.paused or self.running_transfers():
                    return dict(error='Pause the queue and wait for active work to settle before running stop locally')
                if not self.session_path:
                    return dict(error='Session not saved. Check private/session.json before stopping')
            # Rebuild the full session from held, waiting, failed and saved choices.
            # Never retire a ticket on the strength of a cached write alone.
            if self.active or self.waiting or self.failed or self.session_error:
                self.checkpoint(force=True)
            self.retry_history()
            if self.session_error or self.pending_error or self.history_error:
                return dict(error='Queue or history changes not saved. Check private/ and available space')
            self.finish_stop()
            return dict(note='Stopping')

    def tick(self, now=None):
        now = self.monotonic() if now is None else now
        if now<self.next_poll or self.stopping:
            return
        self.next_poll = now+1
        with self.guard:
            if self.cleanup_replay and not self.cleanup_running and not self.session_error and not self.history_error:
                self.cleanup_running = True
                try:
                    threading.Thread(target=self.resume_cleanups,daemon=False).start()
                except RuntimeError:
                    self.cleanup_running = False
            if self.legacy_resume:
                self.migrate_legacy()
            self.poll_browser()
            if self.config['closePolicy']=='keep':
                self.pump(checked=True)
            if self.session_error and self.session_path:
                self.checkpoint()
            # Paused sockets can close only after saving their review choices. A read,
            # verification, tag operation or publication must finish on its own.
            running = self.running_transfers()
            unfinished = bool(self.active or self.waiting or self.failed)
            # A layout lookup can activate an empty helper. Let it sleep again,
            # but never lose a manual pause before the user submits work.
            keep_session = not self.serial and (not self.on_demand or self.paused)
            self.expire_choices()
            reviewing_copy = any(r.measured and r.expires-self.config['fileReviewMinutes']*60+REVIEW_IDLE_GRACE_SECONDS>now
                                 for r in self.candidate_reviews.values())
            needs_browser = unfinished or keep_session or self.choices or reviewing_copy
            scheduled = (not self.paused and self.config['closePolicy']=='keep' and any(
                'checkAfter' in job or (job.get('site') in self.site_holds and
                                       not self.site_holds[job['site']].manual) for job in self.waiting))
            # Firefox can return without requesting the panel or activating the
            # socket. Keep polling while its return could release an accepted job.
            browser_restart = self.browser_hold and any(
                'frozen' in job and not job.get('manual_hold') and not job['cancel'].is_set() and not job.get('filename')
                and (not self.paused or job.get('run_paused')) and (not self.solo or self.solo==job['ticket'])
                and not (job.get('site') in self.site_holds and self.site_holds[job['site']].manual)
                for job in itertools.chain(self.active.values(),self.waiting))
            if (self.cleanup_running or self.schedule_index(now) or running or scheduled or self.reviewing
                    or browser_restart or needs_browser and self.browser() is not False):
                self.idle_since = None
                return
            if self.idle_since is None:
                self.idle_since = now
            if now-self.idle_since < IDLE_SECONDS or self.session_error:
                return
            self.retry_history()
            if self.history_error:
                return
            jobs = [*self.active.values(), *self.waiting, *self.failed.values()]
            pending = {j['id']:j['height'] for j in jobs if not j.get('discard') and not j.get('userCancelled')
                       and not j.get('filename')}
            try:
                self.checkpoint()
                if self.session_error:
                    return
                frozen = {j['id'] for j in jobs if 'frozen' in j}
                self.replace_pending({**{k:v for k,v in pending.items() if k not in frozen},**self.pending})
            except Problem:
                return  # Keep attempts recoverable if private storage is full.
            self.finish_stop()

    def pause_queue(self, paused, *, force=False):
        if self.paused==paused and not force and not (paused and any(
                job.get('run_paused') for job in itertools.chain(self.active.values(),self.waiting))):
            return
        self.paused = paused
        for job in self.waiting:
            job.pop('run_paused',None)
            job['resumeRevision'] = secrets.token_hex(16)
        for active in self.active.values():
            active['run_paused'] = False
            active['resumeRevision'] = secrets.token_hex(16)
            self.event(active,'Queue paused' if paused else 'Queue resumed')
        self.sync_holds()

    def sync_holds(self):
        for job in self.active.values():
            hold = (self.browser_hold=='pause' or job.get('manual_hold')
                    or (self.paused and not job.get('run_paused'))
                    or (self.solo and job['ticket']!=self.solo))
            ready = job['ready']
            if hold:
                ready.clear()
            else:
                ready.set()

    def badge(self):
        # Count files equally. Waiting sizes are unknown, so a byte total would be misleading.
        active, waiting = len(self.active), len(self.waiting)
        saved = self.batch_saved if active or waiting else 0
        total = saved + active + waiting
        percent = None
        def fraction(job):
            if job.get('hls'):
                return job.get('segmentsDone',0)/job['hls'].segments
            return job['received']/job['total']
        if total and all(j.get('hls') or j['total'] for j in self.active.values()):
            partial = sum(min(1,fraction(j)) for j in self.active.values())
            percent = min(99,math.floor(100*(saved+partial)/total))
        held = sum(self.pausable(j) and not j['ready'].is_set() for j in self.active.values())
        result = dict(active=active-held,waiting=waiting,paused=self.paused or bool(self.browser_hold),
                      saved=saved,percent=percent)
        if self.on_demand:
            result['onDemand'] = True
        if held:
            result['held']=held
        if self.failed:
            result['failed']=len(self.failed)
            cancelled=sum(bool(j.get('userCancelled')) for j in self.failed.values())
            if cancelled:
                result['cancelled']=cancelled
        if self.pending:
            result['pending']=len(self.pending)
        return result

    def enqueue(self, job):
        if not self.active and not self.waiting:
            self.batch_saved = 0
        self.idle_since = None
        if not self.serial and self.history:
            self.serial = max(item['number'] for item in self.history)
        self.serial += 1
        job['number'] = self.serial
        prior = self.failed.pop(job['id'], None)
        if prior:
            self.discard_partial(prior)
        job['site'] = self.download_site(job)
        self.waiting.append(job)
        source=job['info'].get('sourceId')
        if source and not job['info'].get('multiple') and job.get('folderRepeat')!=self.folder_version:
            for (kind,_),run in self.folder_runs.items():
                if kind=='embedded' and not run.task[0].done():
                    run.watching[job['ticket']]=(source,job['location']['path'])
        if job.get('decision'):
            self.event(job,'Reviewed quality upgrade' if job['decision']['mode']=='upgrade' else 'Individual repeat')
        self.event(job, 'Queued with individual height override' if job['override'] else 'Queued')

    def expire_choices(self):
        now = self.clock()
        self.choices = {k:v for k,v in self.choices.items() if v[0]>now}

    def resolve_choice(self, token, video_id):
        if isinstance(token,str) and token in self.choices:
            until, choice = self.choices[token]
            if choice.video_id!=video_id:
                raise Problem('Mismatched choice. Review the selected video again')
            if self.clock()<until:
                return choice
        raise Problem('Missing, mismatched or expired choice. Review HLS again',reason='expired')

    def discover(self,client,page,*,fallback=False):
        if not source_address(page) or not page.startswith('https://'):
            raise Problem('No safe public source page for this video',stage='page')
        read=partial(discovery.read,client)
        try:
            source=read(page)
        except Problem as exc:
            exc.issue.update(sourcePageFailed=True,stage='page')
            raise
        result=(discovery.extract(page,source,read,recovery=True) if getattr(client,'single_lookup',False)
                else discovery.extract(page,source,read))
        # Apply the same metadata safety checks before displaying or routing a public result.
        clean=page_metadata(result)
        for key in ('title','author','uploader','headline','description','duration','published','uploaded','tags','categories'):
            if key in result:
                result[key]=clean.get(key,[] if key in ('tags','categories') else '')
        with self.guard:
            history=self.quality_history()
            previous=self.saved_providers.get(discovery.identity(result['page']))
            if previous and not history[previous]['ambiguous']:
                # Keep the original locator and history key across language/slug aliases.
                result['page']=history[previous]['sourcePage']
        if fallback or getattr(client,'single_lookup',False) or not (result['streams'] or any(
                not f['height'] or f['height']>=self.config['minimum'] for f in result['files'])):
            result['fallback']=True
            result=discovery.fallback(client,page,source,result)
        return result

    def thumbnail(self,data):
        with self.guard:
            epoch=self.permission_epoch
        deadline=self.monotonic()+5
        def check():
            with self.guard:
                if (self.stopping or not self.config['rights'] or not self.config['showThumbnails']
                        or self.permission_epoch!=epoch or data.get('approved') is not True or data.get('version')!=3):
                    raise Problem('Enable video thumbnails and confirm permission first')
            if self.monotonic()>=deadline:
                raise Problem('Thumbnail request timed out')
        check()
        address=data.get('url')
        url=hls.public_url(address)
        if discovery.artwork(address,address)!=address:
            raise Problem('Invalid video artwork')
        if not self.thumbnail_slots.acquire(blocking=False):
            raise Problem('Too many thumbnail requests')
        try:
            conn=DirectConnection(url.hostname,timeout=5)
            try:
                check()
                target=(url.path or '/')+('?'+url.query if url.query else '')
                conn.request('GET',target,headers={'User-Agent':'TubePocket/'+VERSION,
                    'Accept-Encoding':'identity','Accept':'image/jpeg, image/png, image/webp'})
                response=conn.getresponse()
                mime=response.getheader('Content-Type','').partition(';')[0].strip().lower()
                if response.status!=200 or mime not in ('image/jpeg','image/png','image/webp'):
                    raise Problem('Video artwork unavailable')
                raw=bytearray()
                maximum=1024*1024
                while len(raw)<=maximum:
                    check()
                    block=response.read1(min(65536,maximum+1-len(raw)))
                    if not block:
                        break
                    raw.extend(block)
                check()
                if len(raw)>maximum or not (
                        mime=='image/jpeg' and raw.startswith(b'\xff\xd8\xff') or
                        mime=='image/png' and raw.startswith(b'\x89PNG\r\n\x1a\n') or
                        mime=='image/webp' and raw.startswith(b'RIFF') and raw[8:12]==b'WEBP'):
                    raise Problem('Invalid or oversized video artwork')
                return dict(image='data:'+mime+';base64,'+base64.b64encode(raw).decode('ascii'))
            finally:
                conn.close()
        except (OSError,http.client.HTTPException):
            raise Problem('Video artwork unavailable') from None
        finally:
            self.thumbnail_slots.release()

    def server_deadline(self,header,now):
        if not isinstance(header,str) or len(header)>128:
            return now
        value = header.strip()
        try:
            seconds = (int(value) if value.isascii() and value.isdigit() else
                       parsedate_to_datetime(value).timestamp()-self.clock())
            return now+max(0,seconds)
        except (ValueError,TypeError,OverflowError,OSError,AttributeError):
            return now

    def check_server_wait(self,site,status=None,header=None):
        with self.guard:
            now = self.monotonic()
            until,code = self.server_waits.get(site,(now,None))
            if isinstance(header,str) and header.strip():
                end = self.server_deadline(header,now)
                if end>until:
                    until,code = self.server_waits[site] = (end,status)
            if until>now:
                # Never turn a long server delay into an earlier local retry.
                raise Denied(f'HTTP {code} · Site requested a wait before another lookup',
                             status=code,reason='server_wait',retryAfterMs=math.ceil(min(until-now,2**31)*1000))
            self.server_waits.pop(site,None)

    def admit_page(self,host):
        # Called under guard. Waiting in the browser leaves both media slots
        # available and lets Stop cancel the lookup before provider contact.
        site = discovery.provider(host) or host
        self.check_server_wait(site)
        now = self.monotonic()
        interval_ms = self.config['reviewDelayMs']
        previous = self.page_starts.get(site)
        if previous is not None:
            started,fraction = previous
            jitter_ms = min(interval_ms*.1,250)*fraction
            remaining_ms = interval_ms + jitter_ms - (now-started)*1000
            if remaining_ms>0:
                raise Problem('Waiting for the same-site lookup delay',reason='page_delay',
                              retryAfterMs=min(30250,math.ceil(remaining_ms)))
        # Retain starts through the largest possible change of preference.
        if len(self.page_starts)>=512:
            self.page_starts = {key:start for key,start in self.page_starts.items() if now-start[0]<30.25}
        # Sample once when the page slot is claimed. Rejected polls share
        # the admitted lookup's jitter across tabs and provider aliases.
        self.page_starts[site] = (now,self.random_fraction())

    def review_media(self, data):
        video_id = data.get('id')
        budget = data.get('budgetMs',40000)
        if type(budget) is not int or not 1<=budget<=40000:
            raise Problem(f'budgetMs received {str(budget)[:40]}. Use an integer from 1 to 40000')
        direct = data.get('op')=='reviewDirect'
        with self.guard:
            if (self.stopping or not self.config['rights'] or data.get('version')!=3
                    or data.get('approved') is not True):
                raise Problem('Confirm permission before reviewing media')
            if not isinstance(video_id,str) or not re.fullmatch('[a-zA-Z0-9]{1,64}',video_id):
                raise Problem('Missing or invalid video ID')
            if 'masterId' in data and ('choice' in data or not isinstance(data['masterId'],str)
                    or not re.fullmatch('[a-zA-Z0-9]{1,64}',data['masterId'])):
                raise Problem('masterId requires a valid video ID on the initial review')
            if self.reviewing>=2:
                raise Problem('Two media reviews in progress. Try again shortly')
            if data['op']=='reviewPageSlot':
                host = data.get('host')
                if not isinstance(host,str) or (host not in ('localhost','127.0.0.1') and
                        (len(host)>253 or not hls.DOMAIN.fullmatch(host))):
                    raise Problem('Expected a public page host')
                if 'retryAfter' in data:
                    status,header = data.get('status'),data.get('retryAfter')
                    if type(status) is not int or not 300<=status<=599 or not isinstance(header,str) or len(header)>128:
                        raise Problem('Expected an HTTP status and bounded Retry-After value')
                    self.check_server_wait(discovery.provider(host.lower()) or host.lower(),status,header)
                    return dict(ok=True)
                self.admit_page(host.lower())
                return dict(ok=True)
            if data['op'] in ('discover','playlist'):
                page = source_address(data.get('url'))
                if not page or page.scheme!='https':
                    raise Problem('No safe public source page for this video',stage='page')
                self.admit_page(page.hostname)
            choice = None
            if 'choice' in data:
                choice = self.resolve_choice(data['choice'],video_id)
                if not choice.matches(data.get('rendition')):
                    raise Problem('Rendition changed. Review HLS again')
                if direct or choice.segments or 'url' in data:
                    raise Problem('Expected an unchecked HLS variant')
            epoch = self.permission_epoch
            self.reviewing += 1
            self.idle_since = None

        def check():
            with self.guard:
                if self.stopping or self.permission_epoch!=epoch:
                    raise Problem('Media review cancelled',reason='cancelled')

        client = None
        stage='page' if data['op'] in ('discover','playlist') else 'media'
        try:
            seconds=180 if data['op']=='playlist' else budget/1000
            client = hls.Client(partial(ReviewConnection,self),VERSION,gate=check,seconds=seconds,origin=data.get('pageOrigin'),
                                retry_origin=data.get('retryOrigin'),retry410=data.get('retry410',False))
            if data['op']=='discover':
                result=self.discover(client,data.get('url'),fallback=data.get('fallback') is True)
                check()
                return result
            if data['op']=='playlist':
                page=data.get('url')
                read=discovery.playlist_reader(client,page)
                # Later pages share this anonymous session. Wait outside the
                # queue lock and check permission before each new request.
                def next_page(url):
                    while True:
                        client.check()
                        try:
                            with self.guard:
                                self.admit_page(urlsplit(page).hostname)
                            return read(url)
                        except Problem as exc:
                            if exc.issue.get('reason')!='page_delay':
                                raise
                            time.sleep(min(.25,exc.issue['retryAfterMs']/1000))
                result=discovery.playlist(page,read(page),next_page,self.config['maxReview'])
                result['tags']=page_metadata(result).get('tags',[])
                check()
                return result
            if direct:
                result=review_direct(client,data.get('url'))
                if data.get('measure') is True:
                    result['height']=probe_resolution(client,data['url'])
                return result
            options = ([client.confirm(choice)] if choice else
                       client.review(video_id,data.get('url'),data.get('height'),master_id=data.get('masterId')))
            if (data.get('measure') is True and len(options)==1 and options[0].segments
                    and not options[0].variant.height and client.reviewed_tracks):
                track=client.reviewed_tracks[0]
                height=probe_resolution(client,track.init or track.segments[0])
                if height:
                    options=[replace(options[0],variant=replace(options[0].variant,height=height))]
            with self.guard:
                gone = {j['goneMedia'] for j in self.failed.values() if 'goneMedia' in j}
                # A repeated 410 on the first segment also failed anonymously.
                gone.update((j['goneMedia'][0],None) for j in self.failed.values()
                            if j.get('retried410') and 'goneMedia' in j and j['hlsFailure'].get('segment')==1
                            and j['hlsFailure'].get('stage')=='video_segment')
            # Compare full signed addresses outside the queue lock. Only a
            # boolean crosses the bridge, even when a different playlist
            # references exactly the same unavailable segment.
            repeats_gone = client.includes_gone(gone)
            with self.guard:
                check()
                self.expire_choices()
                display = []
                for option in options:
                    if 'budgetMs' in data or (choice and choice.bound):
                        option = replace(option,bound=True)
                    # A long batch of masters must not evict the already confirmed rows.
                    if len(self.choices)>=max(512,4*self.config['maxReview']):
                        pending = next((k for k,(_,v) in self.choices.items() if not v.segments),None)
                        self.choices.pop(pending or next(iter(self.choices)))
                    token = secrets.token_hex(16)
                    self.choices[token] = (self.clock()+hls.REVIEW_SECONDS,option)
                    display.append(option.display(token))
                    if repeats_gone and option.segments:
                        display[-1]['gone'] = True
                return dict(options=display,retries412=client.retries)
        except Problem as exc:
            exc.issue.setdefault('stage',stage)
            if client and client.retries:
                exc.issue.update(retries412=client.retries)
            raise
        except (OSError,http.client.HTTPException,ValueError):
            raise Problem('Media request failed',reason='request_failed',stage=stage,
                          retries412=client.retries if client else 0) from None
        finally:
            with self.guard:
                self.reviewing -= 1

    def remember_mount(self,root,mount,device=None):
        if device is not None and device!=root['dev'] and not registered_nfs(root['path'],mount,self.prefs):
            return
        with self.guard:
            if root not in self.config['compareFolders'] or 'nfs' in root:
                return
            roots = [dict(item,nfs=mount) if item==root else item for item in self.config['compareFolders']]
            updated = dict(self.config,compareFolders=roots)
            if self.prefs:
                save_json(self.prefs,dict(updated,_queueGrants=self.grants))
            # In-flight submissions share these approved entries with their validated settings.
            # Enrich their identity together so a background check cannot revoke an unchanged review.
            for item in self.config['compareFolders']:
                if item==root:
                    item['nfs'] = mount
                    break

    def late_matches(self,run):
        # Follow a ticket into Completed. A late result is advisory and never
        # changes approval, stops a transfer or matches its own output.
        with self.guard:
            if run.is_set() or not run.watching:
                return
            for item in (*self.waiting,*self.active.values(),*self.history):
                if item['ticket'] not in run.watching:
                    continue
                source,folder=run.watching[item['ticket']]
                for quality,hit in run.quality_hits(item['id'],source):
                    if quality<max(item.get('height') or 0,item.get('lateMatch',0)):
                        break
                    if hit.name==item.get('filename') and hit.directory.location()[0]==Path(folder):
                        continue
                    item['lateMatch']=quality
                    break
            run.watching.clear()

    def folder_pass(self,kind,root,flags,bounds,scope,request):
        path = root['path']
        with self.guard:
            key = kind,path
            run = self.folder_runs.get(key)
            if scope.is_set():
                raise Problem('Comparison folders changed. Refresh the check.')
            if run and (request=='reuse' or not run.task[0].done() or
                        (request=='legacy' and not run.reported) or
                        (request=='review' and self.index_fresh(run))):
                return run
            previous=run
            run = FolderPass(scope,self.remember_mount)
            run.previous=previous if kind=='embedded' else None
            if previous:
                previous.previous=None
            checks = self.embedded_checks if kind=='embedded' else self.scan_checks
            probe = partial(scan_names,inspect=self.embedded_cache.inspect) if kind=='embedded' else scan_names
            def scan(deadline):
                result = probe(root,flags,bounds,run,deadline)
                if kind=='embedded' and result[0]=='checked' and not scope.is_set():
                    self.embedded_cache.store.prune(path,run.paths,scope)
                if kind=='embedded':
                    self.late_matches(run)
                return result
            run.task = checks.start(key,scan,scope=scope,seconds=math.inf,share=False)
            if run.task:
                run.task[0].add_done_callback(lambda future: run.finish(self.monotonic(),self.clock()))
                self.folder_runs[key] = run
            return run

    def index_fresh(self,run):
        return run.finished is None or self.monotonic()-run.finished<INDEX_FRESH_SECONDS

    def index_progress(self):
        # Status only reads existing runs. A status poll cannot start work or consume a result.
        progress = []
        for i,root in enumerate(self.config['compareFolders']):
            for kind in ('names','embedded'):
                run = self.folder_runs.get((kind,root['path']))
                if run is None:
                    continue
                future = run.task[0]
                state,limits = 'indexing',[]
                if future.done():
                    run.finish(self.monotonic(),self.clock())
                    try:
                        state,_,limits = future.result()
                    except OSError as exc:
                        state = folder_issue(exc)
                    except Exception:
                        state = 'unavailable'
                record = dict(run.progress(i,state),kind=kind,limits=limits)
                if kind=='embedded' and self.embedded_cache.store.error:
                    record['cacheError'] = True
                progress.append(record)
        return progress

    def schedule_index(self,now):
        # Start missing phases once after startup or a scope change. Subsequent
        # walks are driven by new reviews and explicit refreshes.
        if now>=self.next_index and self.idle_since is None:
            self.next_index = now+COMPARE_SECONDS
            bounds = tuple(self.config[key] for key in SCAN_BOUNDS)
            for root in self.config['compareFolders']:
                flags = self.config['compareOptions'].get(root['path'],{})
                for kind in ('names','embedded') if flags.get('embedded') else ('names',):
                    if (kind,root['path']) not in self.folder_runs:
                        self.folder_pass(kind,root,flags,bounds,self.scan_revoked,'reuse')
        return any(not run.task[0].done() and time.monotonic()-run.activity<IDLE_SECONDS
                   for run in self.folder_runs.values())

    def folder_result(self,kind,run,response_deadline):
        checks = self.embedded_checks if kind=='embedded' else self.scan_checks
        if not run.task:
            return 'indexing',{},[]
        try:
            result = checks.result((run.task[0],response_deadline,run.task[2]))
        except TimeoutError:
            if not run.task[0].done():
                return 'indexing',run.snapshot(),[]
            # Re-read a finished future. It may have completed just after the response time slice.
            try:
                result = run.task[0].result()
            except OSError as exc:
                result = folder_issue(exc),{},[]
        except OSError as exc:
            result = folder_issue(exc),{},[]
        run.finish(self.monotonic(),self.clock())
        run.reported = True
        return result

    def index_quality(self,job):
        info = job.get('info',{})
        ident,source = job.get('id'),info.get('sourceId')
        if info.get('multiple') or not ident or not source:
            return None
        with self.guard:
            scope = self.scan_revoked
            roots = list(self.config['compareFolders'])
            flags = self.config['compareOptions']
            bounds = tuple(self.config[key] for key in SCAN_BOUNDS)
        best = None
        for root in roots:
            options = flags.get(root['path'],{})
            if not options.get('embedded') or scope.is_set():
                continue
            run = self.folder_pass('embedded',root,options,bounds,scope,'reuse')
            if not run.task:
                continue
            hits = run.quality_hits(ident,source)
            if not hits and not run.task[0].done():
                try:
                    run.task[0].result(timeout=INDEX_RESPONSE_SECONDS)
                except (OSError,FutureTimeout):
                    pass
                hits = run.quality_hits(ident,source)
            if run.previous and not run.task[0].done():
                hits.extend(run.previous.quality_hits(ident,source))
                hits.sort(key=lambda pair:pair[0],reverse=True)
            if not hits or hits[0][0]<=(best or 0):
                continue
            # The review limits visible paths. Recovery still verifies all exact candidates
            # in descending quality when a previously listed copy disappears.
            def highest(root,hits,deadline):
                for quality,hit in hits:
                    if scope.is_set() or time.monotonic()>=deadline:
                        break
                    try:
                        verified_candidate_parent(root,hit,deadline,read_media=True)
                    except OSError:
                        continue
                    return quality
            task = self.scan_checks.start(('verify',root['path'],ident,source),highest,root,hits,scope=scope)
            try:
                quality = self.scan_checks.result(task)
            except OSError:
                continue
            if quality and quality>(best or 0):
                best = quality
        return None if scope.is_set() else best

    def checked_review_hits(self,root,run,pairs):
        pairs = frozenset(pairs)
        def verify(deadline):
            verified,failures = {},{}
            for ident,source in pairs:
                for quality,hit in run.quality_hits(ident,source):
                    if run.is_set() or time.monotonic()>=deadline-.05:
                        failures['timeout'] = 1
                        return verified,failures
                    key = ('embedded-exact',ident,source,quality)
                    hits = verified.get(key,[])
                    if len(hits)>CANDIDATES_PER_ROW:
                        continue
                    try:
                        verified_candidate_parent(root,hit,deadline,read_media=True)
                    except OSError as exc:
                        reason = folder_issue(exc)
                        if reason!='missing':
                            failures[reason] = failures.get(reason,0)+1
                        continue
                    verified.setdefault(key,[]).append(hit if len(hits)<CANDIDATES_PER_ROW else None)
            return verified,failures
        task = self.scan_checks.start(('review hits',root['path'],id(run),pairs),verify,scope=run.revoked)
        try:
            return self.scan_checks.result(task)
        except OSError as exc:
            return {},{folder_issue(exc):1}

    def compare_embedded(self,data,names,details):
        candidates = data['embedded']
        if (not isinstance(candidates,list) or len(candidates)!=len(names) or any(
                not isinstance(c,dict) or set(c)-{'sourceId','multiple'}
                or type(c.get('multiple',False)) is not bool or not isinstance(c.get('sourceId',''),str)
                or len(c.get('sourceId',''))>64 for c in candidates)):
            raise Problem('Invalid embedded candidates. Use one source identity and multiple flag per row')
        with self.guard:
            version = self.folder_version
            if version!=data.get('folderVersion'):
                raise Problem('Comparison folders changed. Refresh the check.')
            roots = self.config['compareFolders']
            options = self.config['compareOptions']
            bounds = tuple(self.config[key] for key in SCAN_BOUNDS)
            scope = self.scan_revoked
            scan = None
            if data.get('includeCandidates') is True:
                scan = self.name_cache
                if not scan or data.get('candidateScan')!=scan[3] or self.monotonic()>=scan[0]:
                    raise Problem('Comparison check changed. Refresh the check.')
        tasks = {}
        # Poll a single pass across roots. A fast folder must not start over
        # on each progress request while an NFS walk is still in flight.
        with self.guard:
            pending=any(kind=='embedded' and (not run.reported or not run.task[0].done())
                        for (kind,_),run in self.folder_runs.items())
            mode = data.get('indexMode')
            request = 'reuse' if pending else 'legacy'
            if mode:
                request = 'refresh' if data.get('refresh') else 'reuse' if mode=='poll' else 'review'
            if any(any(row) for row in names) or (mode and (data.get('refresh') or mode=='poll')):
                for i,root in enumerate(roots):
                    flags = options.get(root['path'],{})
                    if flags.get('embedded'):
                        tasks[i] = self.folder_pass('embedded',root,flags,bounds,scope,request)
        matches = [None]*len(names)
        states = []
        limits = []
        lookups = [[] for _ in names] if scan else None
        progress = []
        verify_cached = bool(mode) or pending
        review_pairs = {(info.get('id'),candidate.get('sourceId')) for info,candidate,row in zip(details,candidates,names)
                        if verify_cached and row and not candidate.get('multiple') and info.get('id') and candidate.get('sourceId')}
        response_deadline = time.monotonic()+INDEX_RESPONSE_SECONDS
        for i,run in tasks.items():
            state,keys,reached = self.folder_result('embedded',run,response_deadline)
            coverage = run.progress(i,state)
            if self.embedded_cache.store.error:
                coverage['cacheError'] = True
            progress.append(coverage)
            states.append(state)
            limits.append(reached)
            exact = {}
            exact_evidence = keys
            if verify_cached:
                pairs = {pair for pair in review_pairs if run.has_quality_hits(*pair)}
                exact_evidence,failures = self.checked_review_hits(roots[i],run,pairs) if pairs else ({},{})
                if failures:
                    coverage['verificationFailures'] = failures
                    if state=='checked':
                        states[-1] = coverage['state'] = 'partial-'+next(iter(failures))

            for key in exact_evidence:
                if key[0]=='embedded-exact':
                    pair = key[1:3]
                    exact.setdefault(pair,[]).append(key)
            for hits in exact.values():
                hits.sort(key=lambda key:key[3],reverse=True)
            for j,(info,c) in enumerate(zip(details,candidates)):
                if not names[j]:
                    continue
                pair = (info.get('id'),c.get('sourceId'))
                exact_keys = () if c.get('multiple') else exact.get(pair,())
                quality = exact_keys[0][3] if exact_keys else None
                weak_keys = [('embedded-id',pair[0]),('embedded-source',pair[1])]
                weak_keys.extend(('embedded-title',*k[1:]) for k in detail_keys(info) if k[0]=='title')
                weak = any(key in keys for key in weak_keys)
                if lookups is not None:
                    lookups[j].extend((i,exact_evidence,key[0],key,key[3]) for key in exact_keys)
                    lookups[j].extend((i,keys,key[0],key,None) for key in weak_keys)
                old = matches[j]
                if quality and quality>(old or {}).get('quality',0):
                    matches[j] = dict(root=i,quality=quality)
                elif weak and old is None:
                    matches[j] = dict(root=i)
        rows = [candidate_evidence(row) for row in lookups] if lookups is not None else None
        result = dict(folderVersion=version,embedded=matches,states=states,limits=limits,progress=progress)
        with self.guard:
            if scope.is_set():
                raise Problem('Comparison folders changed. Refresh the check.')
            if rows is not None:
                if self.name_cache is not scan or self.monotonic()>=scan[0]:
                    raise Problem('Comparison check changed. Refresh the check.')
                result.update(self.present_candidates(rows,scan))
        return result

    def compare_names(self, data):
        names = data.get('names')
        mode = data.get('indexMode')
        if 'indexMode' in data and mode not in ('review','poll'):
            raise Problem(f"indexMode received {str(mode)[:60]!r}. Use review or poll")
        # The panel can show an HLS alternative beside the admitted review rows.
        limit = self.config['maxReview']+1
        if (not isinstance(names,list) or len(names)>limit or type(data.get('refresh',False)) is not bool
                or any(not isinstance(row,list) or len(row)>2 or
                       any(not isinstance(s,str) or len(s)>1024 for s in row) for row in names)):
            raise Problem(f'Invalid names. Compare up to {limit} pairs of filename stems at the current limit in {REVIEW_LIMIT_SETTING}.')
        details = data.get('details',[{}]*len(names))
        if (not isinstance(details,list) or len(details)!=len(names) or
                any(not isinstance(row,dict) or any(k not in DETAIL_LIMITS or not isinstance(v,str)
                    or len(v)>DETAIL_LIMITS[k] for k,v in row.items()) for row in details)):
            raise Problem('Invalid details. Use one site, id, title and author object per filename pair')
        if 'embedded' in data:
            return self.compare_embedded(data,names,details)
        # Slow mounts must never hold the queue lock or trigger scans from status polls.
        with self.guard:
            before = self.name_cache
        if not self.scan_guard.acquire(timeout=FOLDER_SECONDS+.5):
            raise Problem('A filename check is still running. Refresh again later')
        try:
            with self.guard:
                roots = self.config['compareFolders']
                options = self.config['compareOptions']
                bounds = tuple(self.config[key] for key in SCAN_BOUNDS)
                scope = self.scan_revoked
                version = self.folder_version
                cached = self.name_cache
                stale = mode=='review' and any(
                    (run:=self.folder_runs.get(('names',root['path']))) is None or not self.index_fresh(run)
                    for root in roots)
            force = data.get('refresh') and cached is before
            again = force or not cached or self.monotonic()>=cached[0] or stale
            if again or any(state=='indexing' for state,_,_ in cached[1]):
                with self.guard:
                    if scope.is_set():
                        raise Problem('Comparison folders changed. Refresh the check.')
                    if again:
                        # Other tabs can roll the filename cache while a user is
                        # reviewing copies. Only an explicit refresh revokes those reviews.
                        self.clear_candidate_scan(keep_reviews=not force)
                request = 'legacy' if again else 'reuse'
                if mode:
                    request = 'refresh' if force else 'reuse' if mode=='poll' else 'review'
                runs = [self.folder_pass('names',root,options.get(root['path'],{}),bounds,scope,request)
                        for root in roots]
                response_deadline = time.monotonic()+MOUNT_RETRY_SECONDS+INDEX_RESPONSE_SECONDS
                scans = [self.folder_result('names',run,response_deadline) for run in runs]
                progress = [run.progress(i,state) for i,(run,(state,_,_)) in enumerate(zip(runs,scans))]
                token = secrets.token_hex(8) if again else cached[3]
                expires = self.monotonic()+COMPARE_SECONDS if again or not mode else cached[0]
                checked = max((p['checkedAt'] for p in progress if p['checkedAt'] is not None), default=self.clock())
                cached = (expires,scans,checked,token,progress)
            _,scans,checked,_,progress = cached
            matches,reasons = [],[]
            rows = [] if data.get('includeCandidates') is True else None
            for row,info in zip(names,details):
                keys = [(key[0],key) for key in detail_keys(info)]
                keys.extend(('name',name_key(stem)) for stem in row)
                keys.extend(('name',key) for key in title_filename_keys(info))
                index,reason = next(((i,reason) for reason,key in keys
                                     for i,(_,files,_) in enumerate(scans) if key in files),(None,None))
                matches.append(index)
                reasons.append(reason)
                if rows is not None:
                    rows.append(candidate_evidence((i,files,reason,key,None) for reason,key in keys
                                                   for i,(_,files,_) in enumerate(scans)))
            result = dict(folderVersion=version,checkedAt=checked,matches=matches,reasons=reasons,
                          states=[state for state,_,_ in scans],limits=[reached for _,_,reached in scans],progress=progress)
            with self.guard:
                if version!=self.folder_version:
                    raise Problem('Comparison folders changed. Refresh the check.')
                self.name_cache = cached
                if rows is not None:
                    result.update(self.present_candidates(rows,cached))
            return result
        finally:
            self.scan_guard.release()

    def edit_waiting_tags(self, data):
        # action holds guard, shared with pump and start_job.
        tickets = data.get('tickets')
        if (not isinstance(tickets,list) or not 1<=len(tickets)<=max(500,len(self.waiting)) or any(
                not isinstance(ticket,str) or not re.fullmatch('[0-9a-f]{16}',ticket) for ticket in tickets)
                or len(set(tickets))!=len(tickets)):
            raise Problem('Select distinct waiting tickets')
        mode,user = tag_edit(data.get('edit'),waiting=True)
        waiting = {job['ticket']:job for job in self.waiting}
        if any(ticket not in waiting for ticket in tickets):
            raise Problem('Selection changed. Select only jobs that are still waiting')

        def apply(job,tags,edited):
            # A missing tag list and an explicit empty replacement differ on recovery.
            info = job['info'].copy()
            if tags is None:
                info.pop('tags',None)
            else:
                info['tags'] = tags
            job['info'] = info
            if edited is None:
                job.pop('editedTags',None)
            else:
                job['editedTags'] = edited

        changes = []
        removed = 0
        for ticket in tickets:
            job = waiting[ticket]
            info = job['info']
            previous = info.get('tags'),job.get('editedTags')
            if mode=='reset':
                if 'waitingTagBase' not in job:
                    continue
                updated = job['waitingTagBase']
            else:
                if mode=='remove':
                    tags,count = remove_tags(info.get('tags',[]),user)
                    if not count:
                        continue
                    removed += count
                else:
                    tags = resolve_tags(info.get('tags',[]),(mode,user))
                    if mode=='merge' and tags==info.get('tags',[]):
                        continue
                if job.get('editedTags')==tags:
                    continue
                updated = tags,tags
            changes.append((job,previous,updated))
        for job,_,updated in changes:
            apply(job,*updated)
        self.checkpoint()
        if self.session_error:
            for job,previous,_ in changes:
                apply(job,*previous)
            raise Problem('Could not save tag edits. Check private/session.json and try again')
        for job,previous,_ in changes:
            # Only the effective edit survives a restart. Reset belongs to this waiting ticket.
            if mode=='reset':
                job.pop('waitingTagBase')
            else:
                job.setdefault('waitingTagBase',previous)
            self.event(job,'Waiting tags updated with '+mode)
        affected = f"{len(changes)} waiting job"+('' if len(changes)==1 else 's')
        if mode=='remove':
            return f"Removed {removed} tag"+('' if removed==1 else 's')+f" from {affected}"
        if mode=='reset':
            return f'Tags reset for {affected}'
        return f'Tags saved for {affected}'

    def recovery_state(self,job):
        if job.get('discard') or job.get('userCancelled') or job.get('filename'):
            return None
        if job.get('retry'):
            return None if job['id'] in self.recovery_records else 'failed'
        if job['state']=='Queued':
            return None if job.get('run_paused') else 'waiting'
        if self.pausable(job) and not job['ready'].is_set():
            return 'paused'

    def recovery_row(self,item,live=False):
        key = item['id']
        if live:
            state = self.recovery_state(item)
            if not state:
                return
            row = session_row(item)
            # Live choices can also be bound to a specific media rendition.
            # Only the verified page aliases may reach navigation controls.
            row.pop('sourcePage',None)
            row.pop('originalPage',None)
            source = job_source(item)
            if pages := navigation_pages(source):
                row.pop('multiple',None)
                row.pop('sourceWithheld',None)
                row.update(pages,sourceId=source['sourceId'])
            row.update(item.get('resumeRecord',{}))
            if item.get('decision'):
                row['mode'] = item['decision']['mode']
            row.update(state=state,ticket=item['ticket'],destination=recovery_destination(item['location']),
                       partialBytes=item['received'] if 'partial' in item else 0)
            if 'upgradeCopies' in item:
                row.update(upgrade=True,copies=recovery_copies(item),remove=item['removeCopies'])
            row['tags'] = item['info'].get('tags',[])
        else:
            row = dict(item,state='saved')
            row.update(self.recovery_records.get(key,{}))
            if row['state'] not in ('saved','approved'):
                row['previousState'],row['state'] = row['state'],'saved'
        # Bind a panel to this incarnation, ticket, effective tags and choice.
        # A previous helper's stale panel cannot resubmit a restored attempt.
        context = [self.recovery_epoch,self.permission_epoch,self.paused,row,self.last_save(key),
                   item.get('resumeRevision') if live else None]
        row['recoveryKey'] = hashlib.sha256(json.dumps(context,sort_keys=True).encode()).hexdigest()
        return row

    def needs_recovery(self,state):
        # Waiting for a free slot in a running queue requires no user action.
        return state is not None and (state!='waiting' or self.paused)

    def attention_items(self):
        # Admitted tickets keep their individual pause and scheduling controls.
        # Only unresolved choices and failed attempts need a card in Videos.
        admitted = set(self.active)
        admitted.update(job['id'] for job in self.waiting)
        for job in reversed(self.failed.values()):
            if job['id'] not in admitted and self.recovery_state(job)=='failed':
                admitted.add(job['id'])
                yield job,True
        for item in self.pending_details():
            if item['id'] not in admitted:
                yield item,False

    def attention_rows(self):
        for item,live in self.attention_items():
            row = self.recovery_row(item,live)
            if live:
                row['failure'] = item['state']
            yield row

    def recovery_rows(self,include_scheduled=False):
        seen = set()
        for job in itertools.chain(self.active.values(),self.waiting,reversed(self.failed.values())):
            row = self.recovery_row(job,True)
            if include_scheduled:
                # Show already admitted work without issuing a capability to
                # start it again. A queue pause can leave selected jobs runnable.
                if not row and (job.get('retry') or job.get('userCancelled') or job.get('discard')):
                    continue
                if not self.needs_recovery(row and row['state']):
                    state = 'scheduled' if job['state']=='Queued' else 'running'
                    row = dict(session_row(job),state=state,ticket=job['ticket'])
                elif row['state']=='failed':
                    row['failure'] = job['state']
            if row and job['id'] not in seen:
                seen.add(job['id'])
                yield row
        for item in self.pending_details():
            if item['id'] not in seen:
                yield self.recovery_row(item)

    def recovery_record(self,item,data):
        # Project only reproducible choices. Resolve transient inspection tokens
        # here, while the exact approved file identities are still available.
        best = item.get('best',{})
        stream = best.get('kind')=='hls'
        live = self.choices.get(best.get('choice')) if stream else None
        hls_choice = live[1] if live and live[1].video_id==item['id'] else None
        # The media address may use the same path as a seemingly public
        # locator. Run the admission privacy check before writing either.
        source = job_source(dict(id=item['id'],info=item,url=best.get('url'),hls=hls_choice))
        choice = session_row(dict(item,info=dict(source,id=item['id'])))
        key = choice['id']
        record = dict(id=key,state='approved',batchId=data['batchId'],
                      destination=recovery_destination(item['destination']),minimum=self.config['minimum'])
        if item.get('fixedAudio') and hls_choice:
            record['audio'] = [hls_choice.variant.audio,hls_choice.variant.language]
        for field in ('mode','override','folderRepeat'):
            if field in item:
                record[field] = item[field]
        if 'upgrade' in item:
            job = dict(id=key,info=choice,height=choice['height'],fixedQuality=choice.get('fixedQuality'),
                       override=record.get('override',False))
            upgrade = dict(item['upgrade'],approved=True,id=key,height=choice['height'],sourceId=choice.get('sourceId'))
            self.approve_upgrade(job,dict(upgrade=upgrade,folderVersion=data.get('folderVersion')))
            record.update(upgrade=True,copies=recovery_copies(job),remove=job['removeCopies'])
        return choice,record

    def checked_ticket(self,data):
        self.check_review_scope(data.get('folderVersion'))
        if not self.session_path or self.session_error or self.solo or self.browser_hold:
            raise Problem('Resolve the storage, browser or priority hold before resuming.')
        job = next((j for j in itertools.chain(self.active.values(),self.waiting,self.failed.values())
                    if j['id']==data.get('id') and j['ticket']==data.get('ticket')),None)
        row = job and self.recovery_row(job,True)
        if not row or row['recoveryKey']!=data.get('recoveryKey'):
            raise Problem('This attempt changed or was already handled. Check Queue again.')
        self.authorized(job)
        if job.get('override') and job['reviewMinimum']!=self.job_setting(job,'minimum'):
            raise Problem('Minimum changed. Review the quality override again.')
        if job.get('decision'):
            self.check_decision(job,job['decision'],job['repeat'])
        return job,row

    def resume_ticket(self,data):
        # Keep the live worker, retry validator and partial file owner. Recheck
        # outside the queue lock, then bind the decision to the very same ticket.
        with self.admission:
            with self.guard:
                job,row = self.checked_ticket(data)
                target = job['location']
                checked = job.copy()
                if row.get('copies') and data['op']=='resumeTicket':
                    self.approve_upgrade(checked,data)
                    if recovery_copies(checked)!=row['copies']:
                        raise Problem('Original copies changed. Review the upgrade again.')
            actual = self.check_destination(Path(target['path']),target['source'],scope=object())
            if recovery_destination(actual)!=row['destination']:
                raise Problem('Download folder changed. Review the destination again.')
            if 'upgradeCopies' in checked:
                self.recheck_upgrade_paths(checked)
            with self.guard:
                job,row = self.checked_ticket(data)
                if data['op']=='checkTicket':
                    return dict(ready=True)
                if data.get('approved') is not True:
                    raise Problem('Confirm the selected queue entries before starting.')
                if row.get('copies'):
                    self.approve_upgrade(checked,data)
                    if recovery_copies(checked)!=row['copies']:
                        raise Problem('Original copies changed. Review the upgrade again.')
                if row['state']=='failed':
                    return self._action(dict(op='retry',id=job['id'],ticket=job['ticket'],version=3),
                                        retry_selection=checked)
                # Commit changes before lifting a hold. In particular a failed
                # Keep must never leave the previous Remove grant running.
                before = job.copy()
                if row.get('copies'):
                    job['removeCopies'] = checked['removeCopies']
                    if 'resumeRecord' in job:
                        job['resumeRecord'] = dict(job['resumeRecord'],remove=job['removeCopies'])
                self.checkpoint(force=True)
                if self.session_error:
                    job.update(before)
                    raise Problem('Could not save this choice. Check private/session.json.')
                job.update(manual_hold=False,run_paused=self.paused,resumeRevision=secrets.token_hex(16))
                self.event(job,'Selected to resume')
                self.sync_holds()
                self.pump()
                self.checkpoint()
                return dict(started=True)

    def recovery_entries(self,data):
        # A large click may exceed the HTTP body limit. Stage only sanitized
        # choices. An incomplete prefix cannot change the saved queue.
        rows = data['rows']
        offset,total = data.get('offset',0),data.get('total',len(rows))
        if (type(offset) is not int or type(total) is not int or offset<0
                or not offset+len(rows)<=total<=self.config['maxReview']):
            raise Problem('Invalid recovery range. Review the entire selection again.')
        entries = [(self.recovery_record(row,data),row.get('recoveryKey')) for row in rows]
        if offset or total>len(rows):
            self.check_review_scope(data.get('folderVersion'))
            scope = (data['batchId'],total,self.folder_version,self.route_version)
            if offset:
                stage = self.recovery_stage
                if not stage or stage[0]!=scope or len(stage[1])!=offset:
                    raise Problem('Batch changed or interrupted. Review the whole selection again.')
                entries = stage[1]+entries
            if len(entries)<total:
                self.recovery_stage = scope,entries
                return
            self.recovery_stage = None
        if data.get('revise') or any(key is not None for _,key in entries):
            pending = {item['id']:self.recovery_row(item) for item in self.pending_details()}
            for (choice,_),key in entries:
                if not key or pending.get(choice['id'],{}).get('recoveryKey')!=key:
                    raise Problem('Queue changed in another tab. Check Videos again.')
        return [entry for entry,_ in entries]

    def recovery_action(self,data):
        with self.admission,self.guard:
            if self.stopping or not self.config['rights'] or not self.session_path or self.session_error:
                raise Problem('Check permission and private/session.json before recovering the queue.')
            if data['op']=='queueRecovery':
                if type(data.get('attentionOnly',False)) is not bool:
                    raise Problem(f"attentionOnly received {str(data['attentionOnly'])[:24]!r}. Use true or false.")
                if data.get('attentionOnly'):
                    return dict(rows=list(self.attention_rows()))
                return dict(rows=list(self.recovery_rows(data.get('includeScheduled') is True)))
            if data['op']=='skipRecovery':
                key = data.get('id')
                current = next((r for r in self.recovery_rows() if r['id']==key),None)
                if not current:
                    return dict(skipped=True)
                if current['state']!='approved' or current['recoveryKey']!=data.get('recoveryKey'):
                    raise Problem('The saved selection changed. Check Queue again.')
                self.replace_pending({k:v for k,v in self.pending.items() if k!=key})
                self.checkpoint()
                if self.session_error:
                    raise Problem('Skip not saved. Check private/session.json before restarting.')
                return dict(skipped=True)
            rows = data.get('rows')
            batch = data.get('batchId')
            if (type(data.get('version')) is not int or data['version']!=1 or data.get('approved') is not True
                    or type(data.get('revise',False)) is not bool or not review_id(batch)
                    or not isinstance(rows,list) or not 1<=len(rows)<=self.config['maxReview']):
                raise Problem('Expected an approved recovery batch within the current review limit.')
            digest = hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
            if batch in self.review_receipts:
                if self.review_receipts[batch]['digest']!=digest:
                    raise Problem('Batch ID already used for a different selection.')
                return dict(rows=[row for row in self.recovery_rows() if row.get('batchId')==batch])
            try:
                entries = self.recovery_entries(data)
                if entries is None:
                    return dict(staged=data.get('offset',0)+len(rows))
                records = restored_recovery(dict(recovery=dict(version=1,rows=[rec for _,rec in entries])))
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                raise Problem('Invalid recovery row. Review the source, selection and destination.') from exc
            if any(job['id'] in records for job in itertools.chain(self.active.values(),self.waiting)):
                raise Problem('Selection already queued. Check Queue again.')
            # Save all choices in one write before the first transfer request.
            # Keep pending.json for legacy choices. It cannot encode approvals.
            previous = (self.pending,self.pending_titles,self.pending_tags,self.pending_sources,
                        self.pending_preferences,self.recovery_records,self.saved_instructions,self.legacy_resume)
            (self.pending,self.pending_titles,self.pending_tags,self.pending_sources,
             self.pending_preferences,self.recovery_records,self.saved_instructions,self.legacy_resume) = (value.copy() for value in previous)
            self.recovery_records.update(records)
            for choice,_ in entries:
                key = choice['id']
                self.saved_instructions.pop(key,None)
                self.legacy_resume.discard(key)
                if not data.get('revise'):
                    self.pending.pop(key,None)
                self.pending[key] = choice['height']
                self.pending_titles[key] = choice['title']
                self.pending_sources[key] = stored_source(choice,key)
                self.pending_preferences[key] = {k:choice[k] for k in ('fixedQuality','playlistMeta') if k in choice}
                self.pending_tags.pop(key,None)
                if 'editedTags' in choice:
                    self.pending_tags[key] = choice['editedTags']
            receipts = self.review_receipts.copy()
            receipts[batch] = dict(digest=digest,accepted=[])
            if len(receipts)>SUBMISSION_LIMIT:
                del receipts[next(iter(receipts))]
            self.checkpoint(receipts=receipts)
            if self.session_error:
                (self.pending,self.pending_titles,self.pending_tags,self.pending_sources,
                 self.pending_preferences,self.recovery_records,self.saved_instructions,self.legacy_resume) = previous
                raise Problem('Could not save the approved batch. Check private/session.json.')
            self.review_receipts = receipts
            return dict(rows=[self.recovery_row(choice) for choice,_ in entries])

    def bind_recovery(self,job,row,current,submission,reviewed_location=None):
        if not submission or not current or current['recoveryKey']!=row.get('recoveryKey') or 'ticket' in current:
            raise Problem('Saved choice changed or already handled. Check Queue again.')
        choice = session_row(job)
        if current.get('sourceId') and choice.get('sourceId')!=current['sourceId']:
            raise Problem('Source identity changed. Review this video again.')
        location = recovery_destination(job['location'])
        copies = recovery_copies(job) if 'upgradeCopies' in job else []
        audio = list(job['fixedAudio']) if job.get('fixedAudio') else None
        if row.get('recoveryChanged') is not True and (
                current['height']!=choice['height'] or
                current.get('destination',location)!=recovery_destination(reviewed_location or location)
                or current.get('copies',[])!=copies or current.get('remove')!=job.get('removeCopies')
                or current.get('fixedQuality',job['fixedQuality'])!=job['fixedQuality']
                or current.get('audio')!=audio
                or current.get('mode')!=job.get('decision',{}).get('mode')
                or current.get('override',job['override'])!=job['override']
                or job['override'] and current.get('minimum',self.config['minimum'])!=self.config['minimum']
                or any(current.get(k)!=choice.get(k) for k in ('editedTags','playlistMeta'))):
            raise Problem('Saved quality, destination or copies changed. Confirm the new selection.')
        record = dict(id=job['id'],batchId=current.get('batchId',submission[0]),destination=location,
                      minimum=self.config['minimum'],override=job['override'],folderRepeat=bool(job.get('folderRepeat')))
        if copies:
            record.update(upgrade=True,copies=copies,remove=job['removeCopies'])
        if 'decision' in job:
            record['mode'] = job['decision']['mode']
        if audio:
            record['audio'] = audio
        job['resumeRecord'] = record

    def review_data(self,data):
        with self.guard:
            if self.stopping or not self.config['rights']:
                raise Problem('Connect and confirm permission to review saved choices.')
            if data['op']=='reviewReceipt':
                ids = data.get('submissionIds')
                if not isinstance(ids,list) or len(ids)>64 or not all(map(review_id,ids)):
                    raise Problem('Use up to 64 valid review submission IDs.')
                if self.session_error:
                    raise Problem('Check private/session.json before reconciling submissions.')
                return dict(receipts={key:dict(accepted=self.review_receipts[key]['accepted'])
                                      for key in ids if key in self.review_receipts})
            if self.draft_error:
                raise Problem('Review draft is unreadable or newer. Keep private/review-draft.json for recovery.')
            if data['op']=='reviewDraft':
                return dict(draft=self.draft,revision=self.draft_revision)
            if set(data)!={'op','revision','draft'} or data['revision']!=self.draft_revision:
                raise Problem('The review changed in another tab. Reopen the current draft.')
            draft = data['draft']
            validate_draft(draft)
            if draft!=self.draft:
                revision = secrets.token_hex(16)
                try:
                    save_json(self.draft_path,dict(version=1,revision=revision,draft=draft))
                except OSError:
                    raise Problem('Cannot save review draft. Check storage in private/.') from None
                self.draft,self.draft_revision = draft,revision
            return dict(revision=self.draft_revision)

    def action(self,data):
        # Cover unkeyed submissions and work done outside the queue lock too.
        # A status read never mutates the transfer queue and must not starve
        # an idle update while a panel is polling.
        if isinstance(data,dict) and data.get('op')=='status':
            return self._dispatch(data)
        with self.guard:
            if self.stopping:
                raise Problem('Helper is stopping. Start it again to continue.')
            self.requests_in_flight += 1
        try:
            return self._dispatch(data)
        finally:
            with self.guard:
                self.requests_in_flight -= 1

    def _dispatch(self,data):
        if isinstance(data,dict):
            if data.get('op')=='updates':
                return update_settings(data)
            if data.get('op') in ('checkTicket','resumeTicket'):
                return self.resume_ticket(data)
            if data.get('op')=='saveRecovery' and data.get('persistent') is True:
                return self.admit_persistent(data)
            if data.get('op') in ('saveRecovery','queueRecovery','skipRecovery'):
                return self.recovery_action(data)
            if data.get('op')=='cancelQueue':
                with self.admission:
                    return self._action(data)
            if data.get('op')=='reviewReceipt':
                # A lost reply can be reconciled while the request is still probing.
                # Wait for admission before reporting that a key was never accepted.
                with self.admission:
                    return self.review_data(data)
            if data.get('op') in ('reviewDraft','saveReviewDraft'):
                return self.review_data(data)
            if data.get('op') in ('submit','upgrade') and 'submissionId' in data:
                key = data['submissionId']
                if not review_id(key) or data.get('version')!=3 or data.get('approved') is not True:
                    raise Problem('Expected an approved v3 request and a 16 to 64 character submissionId.')
                with self.guard:
                    permission = self.permission_epoch
                digest = hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
                # Serialize keyed admission across the destination and file probes.
                # Status, cancellation and revocation still use the regular queue lock.
                with self.admission:
                    with self.guard:
                        if (permission!=self.permission_epoch or not self.config['rights']
                                or self.stopping or self.session_error):
                            raise Problem('Check permission and saved queue before submitting.')
                        receipt = self.review_receipts.get(key)
                    if receipt:
                        if digest!=receipt['digest']:
                            raise Problem('submissionId already used for a different request.')
                        accepted = receipt['accepted']
                        return dict(self._action(dict(op='status')),accepted=accepted,
                                    added=[row['ticket'] for row in accepted],note='Already reviewed')
                    return self._action(data,submission=(key,digest,permission))
        return self._action(data)

    def admit_persistent(self,data):
        rows,batch = data.get('rows'),data.get('batchId')
        with self.admission:
            with self.guard:
                if (not self.session_path or self.session_error or self.stopping or not self.config['rights']
                        or data.get('approved') is not True or type(data.get('version')) is not int
                        or data['version']!=1 or not review_id(batch)
                        or not isinstance(rows,list) or not rows or not all(isinstance(row,dict) for row in rows)):
                    raise Problem('Expected an approved persistent batch and writable private/session.json.')
                total,offset = data.get('total',len(rows)),data.get('offset',0)
                if type(total) is not int or type(offset) is not int or not 0<=offset<offset+len(rows)<=total<=self.config['maxReview']:
                    raise Problem('Invalid persistent batch range. Review the entire selection again.')
                scope = {k:v for k,v in data.items() if k not in ('rows','offset')}
                if offset:
                    stage = self.persistent_stage
                    if not stage or stage[0]!=scope or len(stage[1])<offset:
                        raise Problem('Batch interrupted. Check the receipt or resubmit the whole selection.')
                    prefix = stage[1][:offset]
                    if stage[1][offset:] and stage[1][offset:offset+len(rows)]!=rows:
                        raise Problem('Batch partition changed. Review the entire selection again.')
                    rows = prefix+rows
                if len(rows)<total:
                    self.check_review_scope(data.get('folderVersion'))
                    self.persistent_stage = scope,rows
                    return dict(staged=len(rows))
                self.persistent_stage = None
                digest = hashlib.sha256(json.dumps(dict(scope,rows=rows),sort_keys=True).encode()).hexdigest()
                receipt = self.review_receipts.get(batch)
                if receipt:
                    if receipt['digest']!=digest:
                        raise Problem('Batch ID already used for a different selection.')
                    accepted = receipt['accepted']
                    return dict(self._action(dict(op='status')),accepted=accepted,
                                added=[row['ticket'] for row in accepted],note='Already queued')
                self.check_review_scope(data.get('folderVersion'))
                if 'folderId' not in data or data.get('routeVersion')!=self.route_version:
                    raise Problem('Destination changed. Review the current folders.')
                permission = self.permission_epoch
            # Use the same reviewed submit path, route creation, duplicate checks
            # and atomic receipt write for direct, HLS and per-row upgrades.
            return self._action(dict(data,op='submit',version=3,rows=rows),
                                submission=(batch,digest,permission),persistent=True)

    def _action(self, data, submission=None, retry_selection=None, *, persistent=False):
        if not isinstance(data, dict):
            raise Problem('Expected a command')
        op = data.get('op')
        if op=='previewTags':
            edit = tag_edit(data.get('edit'))
            rows = data.get('tags')
            if not isinstance(rows,list) or not 1<=len(rows)<=max(self.config['maxReview']+1,len(self.waiting)):
                raise Problem('Expected tags within the current review or queue size')
            for tags in rows:
                validate_tags(tags,'Detected tags')
            return dict(tags=[resolve_tags(tags,edit) for tags in rows])
        if op=='compareNames':
            return self.compare_names(data)
        if op=='inspectCandidate':
            return self.inspect_candidate(data)
        upgrade = op=='upgrade'
        if upgrade:
            if (data.get('version')!=3 or not isinstance(data.get('rows'),list) or len(data['rows'])!=1):
                raise Problem('Confirm one upgrade at a time.')
            op = 'submit'
            data = dict(data,op=op)
        elif op=='submit' and 'upgrade' in data:
            raise Problem('Upgrades require separate confirmation.')
        if op=='tagCandidate':
            return self.tag_candidate(data)
        if op=='comparisonFolder':
            if data.get('approved') is not True or not isinstance(data.get('path'),str):
                raise Problem('Confirm the comparison folder change')
            path = data['path']
            expected = data.get('folderVersion',self.folder_version)
            if 'option' in data:
                if data['option'] not in COMPARE_OPTIONS or 'add' in data:
                    raise Problem(f"option received {str(data['option'])[:60]!r}. Use subfolders, metadata or embedded")
                if type(data.get('enabled')) is not bool:
                    raise Problem(f"enabled received {str(data.get('enabled'))[:60]!r}. Use true or false")
            elif type(data.get('add')) is not bool:
                raise Problem('Confirm adding or removing a comparison folder')
            elif data['add']:
                try:
                    root = self.scan_checks.result(self.scan_checks.start(('add',path),comparison_root,path))
                except OSError as exc:
                    raise folder_problem('Comparison folder', exc, 'Settings → Duplicates & upgrades') from None
        if op in ('troubleshoot','clearTroubleshooting'):
            if not self.debug_path or data.get('approved') is not True:
                raise Problem('Troubleshooting requires explicit approval')
            entry = log_entry(data,self.clock(),self.config['maxReview']) if op=='troubleshoot' else None
            with self.log_guard:
                write_report(self.debug_path,entry)
            return dict(ok=True)
        if op=='collectTabs':
            with self.guard:
                if not self.config['rights'] or data.get('approved') is not True or self.stopping:
                    raise Problem('Confirm permission before collecting tabs')
                epoch=self.permission_epoch
            result=firefox_session.collect(Path.home(),session_video)
            with self.guard:
                if epoch!=self.permission_epoch or self.stopping:
                    raise Problem('Tab collection cancelled')
                return result
        if op in ('reviewHls','reviewDirect','discover','playlist','reviewPageSlot'):
            return self.review_media(data)
        if op=='playlistHistory':
            return self.playlist_history(data)
        if op=='expiredReviews':
            with self.guard:
                self.expire_choices()
                tokens = data.get('choices')
                if not isinstance(tokens,list) or len(tokens)>self.config['maxReview'] or any(not isinstance(k,str) for k in tokens):
                    raise Problem(f'Expected choice tokens within the limit in {REVIEW_LIMIT_SETTING}')
                return dict(expired=[key for key in tokens if key not in self.choices])
        if op=='thumbnail':
            return self.thumbnail(data)
        if op == 'localThemes':
            # Keep private artwork out of generated scripts and release archives.
            return dict(themes=themes(ROOT, local=True))
        if op == 'poster':
            return dict(png=artwork(data.get('name')))
        if op == 'openFolder':
            return self.open_download_folder(data)
        if op == 'completedHistory':
            return self.completed_history(data)
        if op in ('reviewUnverified','verifyCompleted','openOriginal','finishUpgrades'):
            return self.manual_action(data)
        if op in ('openCompletedFolder','openCompletedFile'):
            return self.open_completed_folder(data)
        if op == 'openCandidateFolder':
            return self.open_candidate_folder(data)
        # Validate the chosen destination outside the queue lock. If settings change during
        # the probe, the reviewed settings must not overwrite the newer choice.
        prepared = previous = route_locations = None
        if op in ('submit','previewRoutes','previewRouteFolder') or (op=='settings' and ('folder' in data or 'tagRoutes' in data)):
            with self.guard:
                if upgrade:
                    self.check_review_scope(data.get('folderVersion'))
                previous = self.config
                permission = submission[2] if submission else self.permission_epoch
                version = self.route_version
            def check_scope():
                if self.stopping:
                    raise Problem('Helper is stopping. Start it again to continue.')
                if previous!=self.config or version!=self.route_version or permission!=self.permission_epoch:
                    raise Problem('Settings changed in another tab. Review the current selection again.')

            def approve_creation():
                with self.guard:
                    check_scope()

            cfg = previous if op in ('previewRoutes','previewRouteFolder') else updated_settings(previous,data)
            if op=='previewRoutes' and not previous['rights']:
                raise Problem('Confirm permission before reviewing destinations')
            needs_version = (op in ('previewRoutes','previewRouteFolder') or 'tagRoutes' in data or 'routeVersion' in data
                             or (op=='submit' and previous['tagRoutes']))
            if needs_version and data.get('routeVersion')!=version and not (op=='settings' and cfg==previous):
                raise Problem('Tag routes changed. Review the current destinations again.')
            if op=='submit':
                if data.get('approved') is not True:
                    raise Problem('Explicit approval required')
                if data.get('version')==3 and not previous['rights']:
                    raise Problem('Confirm permission before downloading')
                if data.get('version') in (2,3) and cfg!=previous:
                    raise Problem('Settings changed in another tab. Review the current selection again.')
                if cfg['tagRoutes']!=previous['tagRoutes'] or (cfg['tagRoutes'] and data.get('version')!=3):
                    raise Problem('Review tag routes with the updated script before downloading')
                if persistent:
                    # Reject a stale copy before creating routed folders. The
                    # same approval is checked again under the admission lock.
                    for row in data['rows']:
                        if row.get('upgrade') is not None:
                            with self.guard:
                                job = validate(row,cfg,reviewed=True,resolve_choice=self.resolve_choice)
                                self.approve_persistent_upgrade(job,row,data)
                            self.recheck_upgrade_paths(job)
                if upgrade:
                    # Check the full approval before touching any selected path, then
                    # revalidate under the admission lock after filesystem I/O.
                    with self.guard:
                        job = validate(data['rows'][0],cfg,reviewed=True,resolve_choice=self.resolve_choice)
                        self.approve_upgrade(job,data)
                    self.recheck_upgrade_paths(job)
            additions = [rule for rule in cfg['tagRoutes'] if rule not in previous['tagRoutes']]
            if op in ('submit','previewRoutes','previewRouteFolder') or previous['folder']!=cfg['folder'] or additions:
                prepared = self.folder(cfg,refresh=True)
            if op=='previewRouteFolder':
                path = checked_route_path(data.get('folder'),'tagRoutes.folder')
                route = self.route_folder(prepared,path,{})
                with self.guard:
                    check_scope()
                    self.observe_folder(prepared)
                    return dict(route=route.preview())
            if additions:
                checked = {}
                targets = [self.route_folder(prepared,rule['folder'],checked) for rule in additions]
                with self.guard:
                    check_scope()
                    if cfg['folder']==previous['folder']:
                        self.observe_folder(prepared)
                checked = {}
                for target in targets:
                    self.ensure_route(target,approve_creation,previous,checked)
            if op=='previewRoutes' or (op=='submit' and cfg['tagRoutes']):
                rows = data.get('rows')
                limit = cfg['maxReview']+1 if op=='previewRoutes' else cfg['maxReview']
                if not isinstance(rows,list) or not 1<=len(rows)<=limit:
                    raise Problem(f'Expected 1 to {limit} items for destination review')
                reviews,plans = self.route_reviews(rows,cfg,prepared,version)
                if op=='submit':
                    with self.guard:
                        check_scope()
                        if 'folderVersion' in data and data['folderVersion']!=self.folder_version:
                            raise Problem('Comparison settings changed. Review the current selection again.')
                        if (prepared['path']!=data.get('destination')
                                or data.get('folderId',prepared['folderId'])!=prepared['folderId']):
                            raise Problem(f'Download folder changed. Review the new location under {DOWNLOAD_FOLDER_SETTING} before submitting.')
                        self.observe_folder(prepared)
                        routes = self.approved_routes(rows,reviews,plans)
                        if any(current and current.missing for _,current in routes):
                            for row in rows:
                                validate(row,cfg,reviewed=True,resolve_choice=self.resolve_choice)
                    checked = {}
                    route_locations = [
                        (approved.location() if approved else prepared,
                         self.ensure_route(current,approve_creation,previous,checked) if current else prepared)
                        for approved,current in routes]
            if op=='submit' and data.get('version')==2 and not self.library and not cfg['folder']:
                prepared = self.check_destination(LIBRARY,'Previous script')
        with self.guard:
            if upgrade:
                self.check_review_scope(data.get('folderVersion'))
            if self.stopping:
                raise Problem('Helper is stopping. Start it again to continue.')
            if previous is not None and (previous!=self.config or version!=self.route_version
                                         or permission!=self.permission_epoch):
                raise Problem('Settings changed in another tab. Review the current selection again.')
            if op=='previewRoutes':
                self.observe_folder(prepared)
                # Keep only approvals that may need to survive a concurrent
                # mkdir or a later partition of the same confirmed click.
                self.route_previews.update((revision,plan) for revision,plan in plans.items()
                                           if any(route and route.missing for route in plan[1]))
                while len(self.route_previews)>max(512,2*cfg['maxReview']):
                    del self.route_previews[next(iter(self.route_previews))]
                return dict(routes=reviews)
            if op=='submit' and 'folderVersion' in data and data['folderVersion']!=self.folder_version:
                raise Problem('Comparison settings changed. Review the current selection again.')
            for key in ('compareFolders','compareOptions'):
                if key in data:
                    if data[key]!=self.config[key]:
                        raise Problem(f'{key} changed. Edit one folder under Settings → Duplicates & upgrades')
                    data = {k:v for k,v in data.items() if k!=key}
            if op=='status' and 'reviewing' in data:
                self.legacy_panel = data.get('candidateProtocol')!=1
                if data['reviewing'] is True:
                    # Independent tabs renew once per second. An idle tab
                    # cannot cancel another's lease and crashed tabs expire.
                    self.review_until = self.monotonic()+10
            if op=='status' and 'reviewChoices' in data:
                tokens=data['reviewChoices']
                if (not isinstance(tokens,list) or len(tokens)>self.config['maxReview'] or
                        any(not isinstance(k,str) or not re.fullmatch('[a-f0-9]{32}',k) for k in tokens)):
                    raise Problem(f"reviewChoices must contain up to {self.config['maxReview']} review tokens")
                # Keep a live group's exact approvals while the user edits it. Never
                # resurrect expired choices or turn a master into an approved stream.
                if self.config['rights'] and not self.stopping:
                    now=self.clock()
                    for token in tokens:
                        until,choice=self.choices.get(token,(0,None))
                        if choice and until>now and choice.bound and choice.segments:
                            self.choices[token]=(now+hls.REVIEW_SECONDS,choice)
            if op=='settings' or (op=='status' and data.get('reviewing') is True):
                self.idle_since = None
            signals = {}
            added = []
            accepted = []
            note = ''
            if op == 'tabState':
                key, ticket = data.get('id'), data.get('ticket')
                if not isinstance(key,str) or not key:
                    raise Problem('Missing video ID')
                current = self.active.get(key)
                waiting = next((j for j in self.waiting if j['id']==key), None)
                if ticket is None:
                    return dict(saved=key in self.records, minimum=self.config['minimum'],
                                queued=bool(current or waiting))
                identity = (key, ticket, data.get('tab'))
                if identity in self.receipts:
                    return dict(state='saved')
                job = current or waiting
                if job and not job['cancel'].is_set() and identity == (key,job['ticket'],job['tab']):
                    return dict(state='active' if current else 'waiting')
                return dict(state='ended')
            if op == 'badge':
                return self.badge()
            if op == 'layout':
                return dict(dock=self.config['dock'],wide=self.config['wide'])
            if op == 'submit':
                rows = data.get('rows')
                if not isinstance(rows,list) or not rows:
                    raise Problem('Select at least one video')
                if len(rows)>cfg['maxReview']:
                    raise Problem(f"{len(rows)} videos exceed the limit of {cfg['maxReview']}. Change {REVIEW_LIMIT_SETTING}")
                location = prepared
                if data.get('version') == 3 and (location['path'] != data.get('destination')
                        or data.get('folderId',location['folderId'])!=location['folderId']):
                    raise Problem(f'Download folder changed. Review the new location under {DOWNLOAD_FOLDER_SETTING} before submitting.')
                if location['source']!='Previous script':
                    self.observe_folder(location)
                jobs = [dict(validate(row,cfg,reviewed=data.get('version')==3,
                                      resolve_choice=self.resolve_choice),location=location) for row in rows]
                if upgrade:
                    self.approve_upgrade(jobs[0],data)
                if route_locations is not None:
                    for job,(_,actual) in zip(jobs,route_locations):
                        job['location'] = actual
                elif any('route' in row for row in rows):
                    raise Problem('Tag routes changed. Review the current destinations again.')
                seen = set(self.active) | {j['id'] for j in self.waiting}
                self.quality_history()
                provider_keys={provider_key(j['info']) for j in itertools.chain(self.active.values(),self.waiting)}
                recovery = {r['id']:r for r in self.recovery_rows()} if any('recoveryKey' in r for r in rows) else {}
                fresh = []
                for index, (job, row) in enumerate(zip(jobs, rows)):
                    key = job['id']
                    if persistent:
                        if row.get('upgrade') is not None:
                            self.approve_persistent_upgrade(job,row,data)
                        target = route_locations[index][0] if route_locations else location
                        if row.get('id')!=key or row.get('height')!=job['height'] or row.get('destination')!=recovery_destination(target):
                            raise Problem('Source, quality or destination changed. Review this video again.')
                    source = self.pending_sources.get(key,{}).get('sourceId')
                    if (key in self.pending_tags and 'editedTags' not in job and source
                            and source==job['info'].get('sourceId')):
                        raise Problem('Review saved tags on the original page before downloading')
                    prior = self.records.get(key)
                    # A second click from an old tab must not repeat a newer save.
                    repeat = row.get('repeat')
                    if 'decision' in row:
                        if data.get('version')!=3:
                            raise Problem('Quality decisions require a reviewed submission')
                        self.check_decision(job,row['decision'],repeat)
                        job['decision'] = dict(row['decision'])
                        job['repeat'] = repeat
                    if 'recoveryKey' in row and key in seen:
                        raise Problem('Saved choice already queued. Check Queue again.')
                    if key in seen or (prior and (type(repeat) not in (int,float) or repeat != max(prior))):
                        continue
                    identity=provider_key(job['info'])
                    if identity:
                        if identity in provider_keys or self.saved_providers.get(identity,key)!=key:
                            continue
                        provider_keys.add(identity)
                    if prior and 'decision' not in row:
                        job['repeat']=repeat
                    if row.get('folderRepeat') is True and data.get('folderVersion')==self.folder_version:
                        job['folderRepeat']=self.folder_version
                    if 'recoveryKey' in row:
                        if persistent:
                            current = recovery.get(key)
                            if not current or current.get('recoveryKey')!=row['recoveryKey']:
                                raise Problem('Saved choice changed. Review this video again.')
                        else:
                            self.bind_recovery(job,row,recovery.get(key),submission,
                                               route_locations[index][0] if route_locations else None)
                        if data.get('resumeSelected') is True:
                            job['run_paused'] = self.paused
                    if persistent:
                        self.freeze_download(job,submission[0])
                    fresh.append((index,job))
                    seen.add(key)
                if len(self.waiting) + len(fresh) > 2*cfg['maxReview']:
                    raise Problem('Queue full. Wait for existing jobs to finish')
                self.update(cfg)
                accepted_ids = {job['id'] for _,job in fresh}
                pending_snapshot = None
                if accepted_ids.intersection(self.pending):
                    if submission:
                        pending_snapshot = (self.pending,self.pending_titles,self.pending_sources,
                                            self.pending_preferences,self.pending_tags,self.recovery_records,self.saved_instructions,self.legacy_resume)
                        # Cover legacy pending.json rows before retiring them. A crash
                        # before admission must still offer the old choices for review.
                        self.checkpoint()
                        if self.session_error:
                            raise Problem('Could not checkpoint the saved queue. Check private/session.json.')
                    self.replace_pending({k:h for k,h in self.pending.items() if k not in accepted_ids})
                if submission:
                    key,digest,_ = submission
                    receipts = self.review_receipts.copy()
                    receipts[key] = dict(digest=digest,accepted=[dict(index=i,ticket=j['ticket']) for i,j in fresh])
                    if len(receipts)>SUBMISSION_LIMIT:
                        del receipts[next(iter(receipts))]
                    # Save the receipt and recoverable rows together before a worker
                    # can start. Only validated instructions survive the request.
                    self.checkpoint(admitting=[job for _,job in fresh],receipts=receipts)
                    if self.session_error:
                        if pending_snapshot:
                            (self.pending,self.pending_titles,self.pending_sources,
                             self.pending_preferences,self.pending_tags,self.recovery_records,self.saved_instructions,self.legacy_resume) = pending_snapshot
                        raise Problem('Could not checkpoint the submission. Check private/session.json.')
                    self.review_receipts = receipts
                for index,job in fresh:
                    if persistent:
                        self.saved_instructions.pop(job['id'],None)
                        self.legacy_resume.discard(job['id'])
                    if data.get('version')==3:
                        job.update(epoch=self.permission_epoch)
                    if job['hls']:
                        job.update(expires=self.clock()+hls.REVIEW_SECONDS,epoch=self.permission_epoch)
                    self.enqueue(job)
                    added.append(job['ticket'])
                    accepted.append(dict(index=index,ticket=job['ticket']))
                    if job['tab']:
                        signals[job['tab']] = job['ticket']
                note = f'Queued {len(fresh)} · {len(jobs)-len(fresh)} already queued or saved'
            elif op == 'resumeSite':
                site,revision = data.get('site'),data.get('revision')
                hold = self.site_holds.get(site) if isinstance(site,str) else None
                if not hold or not hold.manual or revision!=hold.revision:
                    raise Problem('Site hold changed. Check the current queue before resuming.')
                hold.revision = secrets.token_hex(8)
                hold.manual = False
                hold.attempt = 0
                hold.refused.clear()
                hold.until = hold.server_until
                note = 'Site resumed'
            elif op == 'editWaitingTags':
                note = self.edit_waiting_tags(data)
            elif op == 'comparisonFolder':
                old = self.config['compareFolders']
                options = self.config['compareOptions'].copy()
                if 'option' in data:
                    roots = old
                    key = data['option']
                    changes = options.get(path,{}).copy()
                    if not any(item['path']==path for item in old) or (
                            data.get('folderVersion')!=self.folder_version and changes.get(key,False)!=data['enabled']):
                        raise Problem('Comparison folders changed. Review the folder and try again.')
                    if data['enabled']:
                        changes[key] = True
                    else:
                        changes.pop(key,None)
                    if changes:
                        options[path] = changes
                    else:
                        options.pop(path,None)
                elif data['add']:
                    prior = next((item for item in old if item['path']==root['path']),None)
                    if prior and prior['ino']==root['ino'] and root.get('nfs'):
                        if prior.get('nfs')==root['nfs']:
                            root = prior
                        elif 'nfs' not in prior and prior['dev']==root['dev']:
                            self.remember_mount(prior,root['nfs'])
                            old = self.config['compareFolders']
                    if expected!=self.folder_version and root not in old:
                        raise Problem('Comparison folders changed. Review the folder and try again.')
                    if any(item['path']==root['path'] and item!=root for item in old):
                        raise Problem('Comparison folder changed. Remove the old entry before adding it again.')
                    roots = old if root in old else old+[root]
                else:
                    roots = [item for item in old if item['path']!=path]
                    if expected!=self.folder_version and roots!=old:
                        raise Problem('Comparison folders changed. Review the folder and try again.')
                    options.pop(path,None)
                if roots!=old or options!=self.config['compareOptions']:
                    self.update(settings(dict(self.config,compareFolders=roots,compareOptions=options)))
                note = 'Comparison folders saved'
            elif op == 'settings':
                self.update(updated_settings(self.config,data))
                note = 'Settings saved'
            elif op == 'pause':
                paused = data.get('paused')
                if type(paused) is not bool:
                    raise Problem(f'paused received {str(paused)[:30]}. Use true or false')
                self.pause_queue(paused)
                note = 'Queue paused. Active transfers stop at the next read.' if paused else 'Queue resumed.'
            elif op == 'hold':
                job = self.active.get(data.get('id')) or next((j for j in self.waiting
                    if j['id']==data.get('id') and j.get('manual_hold')),None)
                hold = data.get('paused')
                if type(hold) is not bool:
                    raise Problem(f'paused received {str(hold)[:30]}. Use true or false')
                if not job or job['ticket']!=data.get('ticket') or not (self.pausable(job) or job.get('manual_hold')):
                    note = 'This attempt is no longer transferring'
                elif not hold and (self.browser_hold=='pause' or (self.solo and self.solo!=job['ticket'])):
                    note = 'Still paused by the browser or priority download'
                else:
                    run_paused = self.paused and not hold
                    if bool(job.get('manual_hold'))!=hold or job.get('run_paused',False)!=run_paused:
                        job['manual_hold'] = hold
                        job['resumeRevision'] = secrets.token_hex(16)
                        job['run_paused'] = run_paused
                        self.sync_holds()
                        self.event(job,'Paused by user' if hold else 'Resumed by user')
                    note = 'Pausing at the next read' if hold else (
                        'Only this transfer resumed. Queue stays paused.' if run_paused else 'Transfer resumed')
            elif op in ('next','move','now','solo'):
                # A stale button must never reorder a replacement with the same video ID.
                job = next((j for j in self.waiting if j['id'] == data.get('id')
                            and j['ticket'] == data.get('ticket')), None)
                if not job:
                    note = 'This attempt is no longer waiting'
                elif op=='move':
                    # Positions change while the user drags. Both ends must
                    # still refer to the same waiting attempts under the lock.
                    before = data.get('before','')
                    if before is not None and (not isinstance(before,str) or not re.fullmatch('[a-f0-9]{16}',before)):
                        raise Problem(f'before received {str(before)[:24]!r}. Use a waiting ticket or null for the end')
                    dest = len(self.waiting) if before is None else next(
                        (i for i,j in enumerate(self.waiting) if j['ticket']==before),None)
                    if dest is None:
                        note = 'Target is no longer waiting'
                    else:
                        start = self.waiting.index(job)
                        if start < dest:
                            dest -= 1
                        if start != dest:
                            self.waiting.remove(job)
                            self.waiting.insert(dest,job)
                            self.event(job,f'Moved from waiting position {start+1} to {dest+1}')
                        note = f"#{job['number']} is waiting at position {dest+1}"
                elif op!='next':
                    if self.stopping or self.browser_hold:
                        raise Problem('Firefox must be running and the helper available to start this item')
                    if self.solo:
                        raise Problem('Another priority download is running alone. Resume others first.')
                    if not self.admit_start(job):
                        raise Problem('This download is waiting for site recovery. Check the queue status.')
                    if op=='solo':
                        self.solo = job['ticket']
                    self.start_job(job, immediate=True)
                    note = f"Starting #{job['number']} now" + (' · Other transfers held' if self.solo else '')
                elif job is self.waiting[0]:
                    note = 'Already next'
                else:
                    self.waiting.remove(job)
                    self.waiting.appendleft(job)
                    self.event(job,'Moved to front by user')
                    note = f"#{job['number']} is next"
            elif op == 'resumeOthers':
                if self.solo and self.solo == data.get('ticket'):
                    self.solo = None
                    self.sync_holds()
                    note = 'Temporary hold removed'
            elif op == 'retry':
                if data.get('version') == 3 and not self.config['rights']:
                    raise Problem('Confirm permission before retrying')
                prior = self.failed.get(data.get('id'))
                if prior and prior['id'] in self.recovery_records:
                    raise Problem('A newer selection is waiting. Check Videos before retrying.')
                if not prior or prior['ticket'] != data.get('ticket'):
                    note = 'This attempt was already handled'
                elif self.stopping or len(self.waiting) >= 2*self.config['maxReview']:
                    raise Problem('Queue is unavailable or full')
                else:
                    best = prior
                    if (prior.get('override') or prior.get('hls')) and (
                            data.get('version')!=3 or not self.config['rights']):
                        raise Problem('Confirm permission in the updated script before retrying')
                    refresh=False
                    if prior.get('hls'):
                        if self.permission_epoch!=prior['epoch']:
                            raise Problem('Permission changed. Review HLS on the source page before retrying')
                        if 'partial' not in prior:
                            expired=self.clock()>=prior['expires']
                            complete=prior.get('segmentsDone')==prior['hls'].segments
                            gone=prior.get('hlsFailure',{}).get('status') in (404,410)
                            refresh=(expired or complete or gone) and bool(retry_page(prior))
                            if expired and not refresh:
                                raise Problem('No single public source saved. Review HLS on the original page')
                        best = dict(kind='hls',choice=None,height=prior['height'],ext='mp4',
                                    rendition=prior['hls'].rendition() if prior['hls'].bound else None)
                    if prior['override'] and self.job_setting(prior,'minimum')!=prior['reviewMinimum']:
                        raise Problem('Minimum changed. Review the individual quality override again')
                    request = dict(info=prior['info'],best=best,override=prior['override'])
                    for key in ('editedTags','playlistMeta'):
                        if key in prior:
                            request[key]=prior[key]
                    request['fixedQuality']=prior.get('fixedQuality',False)
                    request['fixedAudio']=prior.get('fixedAudio') is not None
                    refresh_saved = 'frozen' in prior and not prior['url'] and not prior['hls']
                    if refresh_saved:
                        request['fixedAudio'] = False
                    job = validate(request,prior.get('frozen',self.config),reviewed=True,refresh_saved=refresh_saved,
                                   resolve_choice=lambda token,key:prior['hls'])
                    if 'frozen' in prior:
                        if data.get('version')!=3 or prior['grants']['rights']!=self.grants['rights']:
                            raise Problem('Permission changed. Review this video again.')
                        job['refusedUrls'] = prior.get('refusedUrls',RefusedAddresses()).copy()
                        job.update(frozen=prior['frozen'],grants=prior['grants'],resumeRecord=prior['resumeRecord'].copy(),
                                   fixedAudio=prior['fixedAudio'],refreshOnRetry=refresh_saved)
                        if 'originals' in prior:
                            job.update(originals=prior['originals'],upgradeCopies=restored_originals(
                                prior['originals'],job['resumeRecord']),removeCopies=prior['removeCopies'],
                                upgradeSource=prior['upgradeSource'],upgradeHeight=prior['upgradeHeight'],
                                upgradeVersion=prior['upgradeVersion'])
                    if 'epoch' in prior:
                        job.update(epoch=self.permission_epoch)
                    if prior.get('hls'):
                        job.update(expires=prior['expires'],epoch=prior['epoch'],refreshOnRetry=refresh)
                    if prior.get('refusedUrls'):
                        if 'epoch' not in prior or self.permission_epoch!=prior['epoch'] or not retry_page(prior):
                            raise Problem('Review this video on its source page to obtain a fresh media link.')
                        job['refusedUrls'] = prior['refusedUrls'].copy()
                        self.remember_source(job,Problem('Previously refused media',status=403))
                    if 'decision' in prior:
                        self.check_decision(job,prior['decision'],prior['repeat'])
                        job.update(decision=prior['decision'],repeat=prior['repeat'])
                    elif 'repeat' in prior:
                        job['repeat']=prior['repeat']
                    job['exportSource'] = prior.get('exportSource') is True and job['exportSource']
                    if 'folderRepeat' in prior:
                        job['folderRepeat']=prior['folderRepeat']
                    job['location'] = prior['location']
                    job['allowRedirects'] = prior.get('allowRedirects',False) and data.get('version')==3
                    if prior.get('tab') and data.get('closeSaved') is True:
                        job['tab'] = prior['tab']
                        signals[job['tab']] = job['ticket']
                    if retry_selection:
                        job['run_paused'] = self.paused
                        if 'upgradeCopies' in retry_selection:
                            for name in ('upgradeCopies','removeCopies','upgradeVersion','upgradeSource','upgradeHeight'):
                                job[name] = retry_selection[name]
                        if 'resumeRecord' in prior:
                            job['resumeRecord'] = prior['resumeRecord'].copy()
                            if 'removeCopies' in job:
                                job['resumeRecord']['remove'] = job['removeCopies']
                    if retry_selection or 'frozen' in job:
                        # Checkpoint before moving ownership of retry bytes.
                        self.checkpoint(admitting=[job],force=True)
                        if self.session_error:
                            raise Problem('Could not save this retry. Check private/session.json.')
                    if 'partial' in prior:
                        job.update(partial=prior.pop('partial'),received=prior['received'])
                        if prior.get('hls'):
                            job.update(checkpoints=prior.pop('checkpoints'),segmentsDone=prior['segmentsDone'])
                            if prior.get('retried410'):
                                job['retried410'] = True
                            if prior.get('sample'):
                                job['sample'] = prior['sample']
                        else:
                            job.update(total=prior['total'],etag=prior['etag'],resumeUrl=prior.get('resumeUrl',prior['url']))
                            if 'directStamp' in prior:
                                job['directStamp'] = prior['directStamp']
                    self.enqueue(job)
                    added.append(job['ticket'])
                    note = ('Retry queued · checking the source page' if refresh else
                            'Resume queued' if job['received'] else 'Retry queued from the beginning')
            elif op == 'cancel':
                for job in list(self.waiting) + list(self.active.values()):
                    if job['id'] == data.get('id') and data.get('ticket',job['ticket']) == job['ticket']:
                        job['userCancelled'] = True
                        job['cancel'].set()
                        if job.get('occurrence') in self.cleanup_pending:
                            self.cleanup_pending[job['occurrence']]['cancelled'] = True
                        if job in self.waiting:
                            self.waiting.remove(job)
                            self.finish(job, 'Cancelled')
            elif op == 'clearPending':
                if not self.pending:
                    note = 'Saved choices already absent.'
                elif data.get('revision')==self.pending_revision():
                    self.replace_pending({})
                    note = 'Saved review list cleared. Current jobs kept.'
                else:
                    note = 'Saved list changed. Check it again.'
            elif op == 'forgetPending':
                choice = data.get('choice')
                if (data.get('approved') is not True or not isinstance(choice,dict)
                        or set(choice)!={'id','height'} or not isinstance(choice['id'],str)
                        or not re.fullmatch('[a-zA-Z0-9]{1,64}',choice['id'])
                        or (choice['height'] is not None and
                            (type(choice['height']) is not int or not 1<=choice['height']<=8640))):
                    raise Problem('Confirm one saved choice to forget')
                if 'recoveryKey' in data and choice['id'] in self.pending:
                    current = next(item for item in self.pending_details() if item['id']==choice['id'])
                    if self.recovery_row(current)['recoveryKey']!=data['recoveryKey']:
                        raise Problem('The saved choice changed. Check Videos again.')
                elif choice['id'] in self.pending and data.get('revision')!=self.pending_revision():
                    raise Problem('The saved choice changed. Check Videos again.')
                if choice in self.review_list() and data.get('pending')==self.review_list():
                    self.replace_pending({k:h for k,h in self.pending.items() if k!=choice['id']})
                    note = 'Saved choice forgotten. Current jobs and files kept.'
                elif choice['id'] in self.pending:
                    note = 'Saved list changed. Check it again.'
                else:
                    note = 'Saved choice already absent.'
            elif op == 'clearHistory':
                self.clear_history(data.get('period'))
                note = 'History cleared for the selected period. Files kept.'
            elif op == 'deleteSaved':
                note,completed_changed = self.delete_saved(data)
            elif op == 'clearPartials':
                note = self.clear_partials(data)
            elif op in ('clearQueue','clearInactive','clearCompleted','cancelQueue'):
                # A stale panel must not clear a new attempt in another tab.
                if op=='cancelQueue':
                    if data.get('approved') is not True:
                        raise Problem('Confirm cancellation of the entire queue.')
                    tickets = set(self.cancellable_tickets())
                    if tickets or self.pending or self.recovery_stage or self.persistent_stage:
                        if data.get('revision')!=self.cancel_queue_revision(self.pending_revision()):
                            raise Problem('The queue changed. Check the list and confirm cancellation again.')
                        self.replace_pending({})
                        self.recovery_stage = self.persistent_stage = None
                        for record in self.cleanup_pending.values():
                            if isinstance(record,dict) and record.get('ticket') in tickets:
                                record['cancelled'] = True
                else:
                    tickets = set(data.get('tickets',[]))
                if op == 'clearCompleted':
                    before = len(self.history)
                    self.history = deque((j for j in self.history if j['ticket'] not in tickets), maxlen=100)
                    self.prune_publications()
                    completed_changed = before-len(self.history)
                    if not completed_changed:
                        note = 'This Completed list is obsolete. No entries were cleared.'
                    elif completed_changed==1:
                        note = 'Cleared 1 Completed entry. Files kept.'
                    else:
                        note = f'Cleared {completed_changed} Completed entries. Files kept.'
                else:
                    # A waiting attempt can start while the confirmation is open.
                    active = self.active.values() if op in ('clearQueue','cancelQueue') else ()
                    for job in [*self.waiting,*active,*self.failed.values()]:
                        if job['ticket'] not in tickets:
                            continue
                        job['cancel'].set()
                        if job.get('filename'):
                            # Revoke further cleanup but let finish record the published result.
                            continue
                        job['discard'] = True
                        if job in self.waiting:
                            self.waiting.remove(job)
                            hold = self.site_holds.get(job.get('site'))
                            if hold and hold.preferred==job['ticket']:
                                hold.preferred = None
                        self.failed.pop(job['id'],None)
                        if job['id'] not in self.active:
                            self.discard_partial(job)
                        self.event(job,'Cleared')
                    note = ('Queue cancelled. Saved files and the Videos review kept.' if op=='cancelQueue' else
                            'Cleared waiting and failed entries. Active downloads kept.' if op=='clearInactive'
                            else 'Removed the selected queue entries. Saved files kept.')
            elif op != 'status':
                raise Problem('Unknown command')
            if added:
                self.recent = set(added)
            self.pump()
            if op not in ('status','settings','comparisonFolder','editWaitingTags'):
                self.checkpoint()
                if self.session_error and op in ('clearPending','forgetPending','clearCompleted','clearQueue','clearInactive','cancelQueue'):
                    note = 'Session changes not saved. Removed entries may return after a restart.'
                if self.session_error and op in ('deleteSaved','clearHistory'):
                    note += ' The private session file could not be refreshed. Check storage and retry the checkpoint.'
            config = self.config
            failure = self.folder_error
        try:
            storage = temporary_storage(config) if self.library else self.temporary_checks.result(
                self.temporary_checks.start(config['temporaryFolder'],temporary_storage,config))
        except OSError:
            storage = dict(error='Temporary processing folder check timed out. Check Settings → Folders & filenames.')
        if prepared and prepared['source']!='Previous script':
            location = prepared
        elif op=='status' and not data.get('refresh') and failure and self.monotonic()<failure[0]:
            location = failure[1]
        else:
            try:
                location = self.folder(config)
            except Problem as exc:
                location = dict(error=str(exc))
        with self.guard:
            # Build the snapshot after checking the mount, so a delayed reply carries
            # the current queue and never restores another tab's previous destination.
            if config['folder']!=self.config['folder']:
                location = self.observed_folder or dict(error=f'Download folder changed. Check {DOWNLOAD_FOLDER_SETTING}.')
            elif 'error' in location:
                if not failure or location is not failure[1]:
                    self.folder_error = (self.monotonic()+3,location)
            else:
                self.folder_error = None
                try:
                    self.observe_folder(location)
                except Problem as exc:
                    location = dict(error=str(exc))
            pending = list(self.active.values()) + list(self.waiting)
            snapshot_time = self.monotonic()
            bandwidth_bps = self.pacer.limit()
            unchanged = op=='status' and data.get('seenVersion')==self.seen_version
            if config['temporaryFolder']!=self.config['temporaryFolder']:
                storage = dict(error='Temporary processing folder changed. Checking again…')
            attention_count = sum(1 for _ in self.attention_items())
            pending_revision = self.pending_revision()
            return dict(settings=self.config, temporaryStorage=storage, discovery=True, scanBounds=SCAN_BOUNDS, embeddedComparison=True,
                        manualVerification=True,finishUpgrades=True,historyReviewCounts=self.history_review_counts(),
                        queueRecovery=bool(self.session_path),persistentQueue=bool(self.session_path),
                        unifiedRecovery=bool(self.session_path),
                        attentionCount=attention_count,canRecover=bool(attention_count),
                        reviewRecovery=True,reviewDraftRevision=self.draft_revision,reviewDraftAvailable=self.draft is not None or self.draft_error,
                        indexProgress=self.index_progress(),folderVersion=self.folder_version, helperVersion=VERSION, helperBuild=BUILD,
                        destination=location,
                        onDemand=self.on_demand, note=note, events=list(self.events), watch=signals,
                        pending=self.review_list(), pendingRevision=pending_revision, pendingError=self.pending_error,
                        pendingTitles=self.pending_titles, pendingSources=self.pending_sources, pendingTags=self.pending_tags,
                        pendingPreferences=self.pending_preferences,
                        pendingKeys={item['id']:self.recovery_row(item)['recoveryKey'] for item in self.pending_details()},
                        tagEditing=True, waitingTagReset=True, candidateInspection=True, updateUserscript=self.legacy_panel,
                        candidateUpgrade=os.access('/usr/bin/ffmpeg',os.X_OK),
                        candidateTagging=os.access('/usr/bin/ffmpeg',os.X_OK), routeVersion=self.route_version,
                        routeCreation=True, localArtwork=True,
                        canForgetPending=True, canOpenFolder=True, sessionError=self.session_error,
                        sessionRetry=self.session_error and self.session_path is not None,
                        added=added, browserHold=self.browser_hold, solo=self.solo, canStartNow=True,
                        cancelQueueRevision=self.cancel_queue_revision(pending_revision),
                        canClearInactive=True, canClearPartials=True, playbackMaster=True, reviewSeconds=hls.REVIEW_SECONDS, retainGroupReviews=True,
                        hls=os.access('/usr/bin/ffmpeg',os.X_OK), heightOverride=True, hlsOrigin=True,
                        troubleshooting=self.debug_path is not None, hlsRetry=True, hlsRetry410=True,
                        hlsOutcomes=True, tabDiagnostics=True, reviewDiagnostics=True,
                        providerHolds=self.hold_status(snapshot_time),
                        jobs=[dict(self.summary(j,snapshot_time,bandwidth_bps=bandwidth_bps),**self.job_hold(j),
                                   recent=j['ticket'] in self.recent)
                              for j in pending if not j.get('discard')] +
                             [self.summary(j,bandwidth_bps=bandwidth_bps) for j in reversed(self.failed.values())],
                        completed=list(self.history), seenVersion=self.seen_version, seenCount=len(self.records),
                        seen=None if unchanged else {k:max(v) for k,v in self.records.items()},
                        qualityHistory=None if unchanged else self.quality_history(),
                        historyError=self.history_error, paused=self.paused,
                        **({'accepted':accepted} if op=='submit' else {}),
                        **({'completedChanged':completed_changed} if op in ('clearCompleted','deleteSaved') else {}))

    @staticmethod
    def pausable(job):
        return ('ready' in job and not job['cancel'].is_set() and job['state'] in (
            'Checking alternatives','Refreshing expired link','Checking another quality','Checking available qualities','Connecting','Preparing','Downloading','Resuming','Restarting · server sent the full file'))

    @staticmethod
    def summary(job,now=None,*,bandwidth_bps=None):
        data = {k:job[k] for k in ('ticket','number','id','title','height','received','total','state')}
        if job.get('userCancelled'):
            data['userCancelled']=True
        if 'initialHeight' in job:
            data.update(initialHeight=job['initialHeight'],fixedQuality=job['fixedQuality'])
            if job['info'].get('heights'):
                data['listedHeights'] = job['info']['heights']
        if 'stageTimes' in job or 'stage' in job:
            times = data['stageTimes'] = job.get('stageTimes',{}).copy()
            if now is not None and 'stage' in job:
                stage = job['stage']
                ms = max(0,round((now-job['stageStart'])*1000))
                data.update(stage=stage,stageMs=ms)
                times[stage] = times.get(stage,0)+ms
            if 'copyTotal' in job:
                data.update(copyBytes=job['copyBytes'],copyTotal=job['copyTotal'])
        for field in ('transferMs','processingMs','recoveryMs'):
            if field in job:
                data[field] = job[field]
                if now is not None and job.get('phase')==field:
                    data[field] += max(0,round((now-job['phaseStart'])*1000))
        if job.get('unverifiedReason'):
            data['unverifiedReason'] = job['unverifiedReason']
        if job.get('unverifiedPath'):
            data['unverifiedPath'] = job['unverifiedPath']
        if job.get('sourceChecks'):
            data['sourceChecks'] = list(job['sourceChecks'])
        if (job.get('filename') or job.get('unverifiedPath')) and 'measuredWidth' in job:
            data.update(measuredHeight=job['measuredHeight'],measuredWidth=job['measuredWidth'])
        if job.get('info'):
            source=job_source(job)
            pages=navigation_pages(source)
            if pages:
                data.update(pages,sourceId=source['sourceId'])
        if 'location' in job and not job.get('filename'):
            data['destination'] = job['location']['path']
        if job['state']=='Queued':
            data['tags'] = job['info'].get('tags',[])
            data['canResetTags'] = 'waitingTagBase' in job
        if job.get('redirects'):
            data.update(redirects=job['redirects'],redirectHostChanged=job.get('redirectHostChanged',False))
        if job.get('hls'):
            data.update(segments=job['hls'].segments,segmentsDone=job.get('segmentsDone',0))
            if job['state']=='Downloading' and not job.get('retry'):
                for field in ('projectedBytes','projectedVideoBytes'):
                    if job.get(field):
                        data[field] = job[field]
            if job.get('retried410'):
                data['retried410'] = True
            if job.get('timingRetry'):
                data['timingRetry'] = True
            if 'hlsParallel' in job:
                data['hlsParallel'] = job['hlsParallel']
            if 'audioEvidence' in job:
                data['audioEvidence'] = job['audioEvidence']
            if 'hlsFailure' in job:
                data['hlsFailure'] = job['hlsFailure']
            if job.get('filename') and 'hlsCodec' in job:
                data['hlsCodec'] = job['hlsCodec']
            if job.get('sample') and not job.get('filename'):
                data['sample'] = job['sample']
        elif job.get('directFailure'):
            data['directFailure']=job['directFailure']
        elif job.get('retry') and job.get('httpStatus',0)>=300:
            status = job['httpStatus']
            reason = 'denied' if status in (401,403,429) else 'redirect' if status<400 else 'http_error'
            data['directFailure'] = dict(status=status,stage='direct_file',reason=reason)
        if job.get('recovery'):
            data['recovery']=job['recovery']
        if 'cleanup' in job:
            data['cleanup'] = job['cleanup']
        elif 'upgradeCopies' in job:
            data['upgradeCount'] = len(job['upgradeCopies'])
            data['removeCopies'] = job['removeCopies']
        if job.get('lateMatch'):
            data['lateMatch']=job['lateMatch']
        if job.get('spaceError'):
            data['spaceError'] = job['spaceError']
        if stage:=job.get('recoveryStage'):
            data.update(recoveryStage=stage,recoveryStatus=job['recoveryStatus'])
        if stage in ('waiting','checking','retaining'):
            speed, idle, diagnostics = None, None, None
        else:
            limit = None if not stage and job['state']=='Checking alternatives' else bandwidth_bps
            speed, idle, diagnostics = job['meter'].snapshot(data['received'],limit)
        if diagnostics is not None:
            data['transferDiagnostics'] = diagnostics
        if job['state']=='Queued' and job.get('manual_hold'):
            data.update(pausable=True,held=True,state='Paused')
        if Queue.pausable(job):
            data['pausable'] = True
            data['held'] = bool(job.get('manual_hold'))
            if not job['ready'].is_set():
                data['state'] = 'Paused'
                idle, speed = None, None
        if job.get('retry') or job['state']=='Queued':
            data['partialBytes'] = job['received'] if 'partial' in job else 0
        return dict(data, bps=speed, idle=idle, retry=job.get('retry',False),
                    filename=job.get('filename'), resumable=bool(job.get('retry') and 'partial' in job))

    def finish(self, job, state):
        hold = self.site_holds.get(job.get('site'))
        if hold and hold.preferred==job['ticket']:
            hold.preferred = None
        if hold and hold.trial==job['ticket']:
            hold.trial = None
            if job.get('filename') and not hold.manual:
                if self.monotonic()>=hold.server_until:
                    del self.site_holds[job['site']]
                else:
                    hold.attempt = 0
                    hold.refused.clear()
                    hold.until = hold.server_until
                    hold.revision = secrets.token_hex(8)
        if job.get('hls') and not job.get('filename'):
            issue = job.setdefault('hlsFailure',{})
            stage = {'Queued':'queue','Connecting':'recheck','Downloading':'media','Assembling':'assembly',
                     'Verifying':'verification','Saving':'publication'}.get(job['state'],'preparation')
            issue.setdefault('stage',stage)
            issue.setdefault('reason','cancelled' if job['cancel'].is_set() else 'transfer_failed')
        if 'upgradeCopies' in job:
            if 'cleanup' not in job:
                job['cleanup'] = [dict(path=c.path,result='Kept · Upgrade did not complete')
                                  for c in job['upgradeCopies']]
            # A retry creates a new job and never inherits removal authority.
            del job['upgradeCopies']
        job['state'] = state
        # Only the paired queue row needs the destination path.
        summary = 'Unverified copy kept' if job.get('unverifiedPath') else state
        self.event(job, summary + f" · {job['received']} bytes")
        if job.get('discard') or job['cancel'].is_set() or job.get('filename'):
            self.discard_partial(job)
        if job.get('cleanupError'):
            job['state'] += ' · '+job['cleanupError']
        if job.get('discard'):
            return
        if job.get('filename'):
            self.batch_saved += 1
            completed = dict(self.summary(job),savedAt=job['savedAt'])
            if 'occurrence' in job:
                completed['occurrence'] = job['occurrence']
            if 'elapsedMs' in job:
                completed['elapsedMs'] = job['elapsedMs']
                if job.get('resuming'):
                    completed['resumed'] = True
            if completed['height'] is None:
                completed['height'] = job['measuredHeight']
            if 'publication' in job:
                library,folder,files = job['publication']
                completed.update(canOpenFolder=True,hasMetadata=len(files)==2)
                if 'publishedStamp' in job and (not completed['hasMetadata'] or 'sidecarStamp' in job):
                    deletion_stamps = {job['filename']:job['publishedStamp']}
                    if completed['hasMetadata']:
                        deletion_stamps[Path(job['filename']).with_suffix('.json').name] = tuple(job['sidecarStamp'])
                    self.publications[job['ticket']] = library,folder,deletion_stamps
                    completed['canDelete'] = True
                for slot in self.details.get(job['id'],()):
                    if (slot and slot.get('occurrence')==job.get('occurrence') and slot.get('savedFileId')
                            and slot.get('filename')==job['filename']):
                        completed['canOpenFile'] = True
                        if slot.get('manual'):
                            manual_display(completed,slot)
                        break
            self.history.appendleft(completed)
            if 'cleanup' in job:
                self.cleanup_pending.pop(job.get('occurrence'),None)
            self.prune_publications()
            if job.get('tab') and not job.get('unverifiedReason'):
                self.receipts.append((job['id'],job['ticket'],job['tab']))
        else:
            job['retry'] = True
            self.failed[job['id']] = job
            if len(self.failed)>max(500,2*self.config['maxReview']):
                self.discard_partial(self.failed.pop(next(iter(self.failed))))

    def start_job(self, job, immediate=False):
        hold = self.site_holds.get(job.get('site'))
        if hold and job.get('epoch',self.permission_epoch)==self.permission_epoch:
            hold.trial = job['ticket']
            hold.preferred = None
        self.waiting.remove(job)
        job.pop('waitingTagBase',None)
        job.pop('spaceError',None)
        job['state'] = 'Preparing'
        job['immediate'] = immediate
        job['run_paused'] = self.paused and (immediate or bool(job.get('run_paused')))
        job['ready'] = threading.Event()
        self.active[job['id']] = job
        self.sync_holds()
        try:
            threading.Thread(target=self.run,args=(job,),daemon=False).start()
        except RuntimeError:
            self.active.pop(job['id'])
            if hold and hold.trial==job['ticket']:
                hold.trial = None
            if self.solo==job['ticket']:
                self.solo=None
            self.sync_holds()
            self.finish(job,'Could not start transfer worker')
            raise Problem('Could not start a transfer. Retry from Queue.') from None
        self.event(job,'Started alone by user' if self.solo else
                   'Started now by user' if immediate else 'Preparing temporary folder')

    @staticmethod
    def download_site(job):
        page = retry_page(job)
        source = urlsplit(page).hostname if page else None
        provider = discovery.provider(source)
        choice = job.get('hls')
        media = urlsplit(choice.manifests[0][0] if choice else job.get('url')).hostname
        host = provider or (source if 'frozen' in job else None) or discovery.provider(media) or media
        return next((key for key,value in discovery.PROVIDERS.items() if value==host),host)

    def may_start(self,job):
        if 'epoch' in job and job['epoch']!=self.permission_epoch:
            return True  # Let the worker report revocation without contacting the site.
        now = self.monotonic()
        if now<job.get('checkAfter',0):
            return False
        hold = self.site_holds.get(job.get('site'))
        return not hold or (not hold.manual and not hold.trial and now>=hold.until and
                            hold.preferred in (None,job['ticket']))

    def admit_start(self,job):
        if not self.may_start(job):
            return False
        # Claim the shared page slot only for the job we are about to start.
        # A recent tab lookup must not consume a worker or a recovery attempt.
        if job.get('sourceFailure') and job.get('epoch')==self.permission_epoch:
            page = retry_page(job)
            if page:
                try:
                    self.admit_page(urlsplit(page).hostname)
                except Problem as exc:
                    if exc.issue.get('reason') not in ('page_delay','server_wait'):
                        raise
                    until = self.monotonic()+exc.issue['retryAfterMs']/1000
                    hold = self.site_holds.get(job['site'])
                    if hold:
                        hold.until = max(hold.until,until)
                    elif 'checkAfter' in job:
                        job['checkAfter'] = min(job['missingDeadline'],until)
                    return False
        return True

    def job_hold(self,job):
        hold = self.site_holds.get(job.get('site'))
        if hold and (job['state']=='Queued' or hold.trial==job['ticket']):
            return dict(site=job['site'],holdReason=hold.reason)
        if ('checkAfter' in job or (job.get('sourceFailure') and
                                    job['sourceFailure'].issue.get('status') in (404,410))):
            return dict(site=job['site'],holdReason='missing')
        return {}

    def hold_status(self,now):
        counts = {}
        missing = {}
        for job in self.waiting:
            site = job.get('site')
            counts[site] = counts.get(site,0)+1
            if 'checkAfter' in job and site not in self.site_holds:
                missing.setdefault(site,[]).append(job)
        for job in self.active.values():
            site = job.get('site')
            if site not in self.site_holds and self.job_hold(job).get('holdReason')=='missing':
                missing.setdefault(site,[]).append(job)
        rows = [dict(site=site,reason=hold.reason,attempt=hold.attempt,
                     remainingSeconds=math.ceil(max(0,hold.until-now)),waiting=counts.get(site,0),
                     manual=hold.manual,revision=hold.revision)
                for site,hold in self.site_holds.items() if counts.get(site) or hold.manual or hold.trial]
        for site,jobs in missing.items():
            next_job = min(jobs,key=lambda j:j.get('checkAfter',now))
            rows.append(dict(site=site,reason='missing',attempt=next_job['missingAttempt'],
                             remainingSeconds=math.ceil(max(0,next_job.get('checkAfter',now)-now)),
                             waiting=sum(job['state']=='Queued' for job in jobs),
                             manual=False,revision=next_job['ticket']))
        return rows

    @staticmethod
    def remember_source(job,error):
        # Retain the evidence across worker lifetimes without retaining the stack
        # (including the worker's open streams, parser state and temporary paths).
        failure = Problem(str(error),**{k:v for k,v in error.issue.items() if k!='retryAfter'})
        if hasattr(error,'media'):
            failure.media = error.media
        job['sourceFailure'] = failure

    def retry_deadline(self,error,now):
        headers = (error.issue.get('retryAfter'),*getattr(error,'retry_after_headers',()))
        return max(self.server_deadline(value,now) for value in headers)

    def hold_missing(self,job,error,now):
        if (error.issue.get('sourcePageFailed') and error.issue.get('status') in (404,410)
                or 'epoch' not in job or not retry_page(job)):
            return False
        count = job.get('missingAttempt',0)
        deadline = job.setdefault('missingDeadline',now+MISSING_SECONDS)
        if count>=len(MISSING_DELAYS) or now>=deadline:
            return False
        if not isinstance(error,NoReplacement) and error.issue.get('status') in (404,410):
            self.remember_source(job,error)
        delay = MISSING_DELAYS[count]*(1+self.random_fraction())
        server_end = self.retry_deadline(error,now)
        delay = max(delay,server_end-now)
        job.update(missingAttempt=count+1,checkAfter=min(deadline,now+delay))
        self.event(job,f'Media missing · Source check {count+1} of {len(MISSING_DELAYS)} in {delay:.2f}s')
        return True

    def schedule_failure(self,job,error):
        site = job.get('site')
        if (not site or job['cancel'].is_set() or self.stopping or job.get('discard')
                or ('epoch' in job and (job['epoch']!=self.permission_epoch or not self.config['rights']))):
            return False
        now = self.monotonic()
        status = error.issue.get('status')
        original = job.get('sourceFailure')
        if (original and original.issue.get('status') in (404,410) and status not in (401,403,429,503)
                and self.recoverable_transfer(error,status)):
            return self.hold_missing(job,error,now)
        refused_check = (original and original.issue.get('status') in (401,403) and job.get('refusalChecked'))
        if refused_check and status not in (429,503,401,403):
            # Identity, quality or an unavailable page can all leave a refused
            # video without a permitted replacement. Count the video once.
            status = original.issue['status']
        if isinstance(error,NoReplacement) and original and status not in (401,403,412,429,503):
            status = original.issue.get('status')
        if status in (404,410):
            return self.hold_missing(job,error,now)
        if status not in (401,403,429,503):
            return False
        reason = {401:'refused',403:'refused',429:'rateLimited',503:'unavailable'}[status]
        hold = self.site_holds.setdefault(site,SiteHold(reason))
        if 'frozen' in job:
            hold.durable = True
        ticket = job['ticket']
        was_trial = hold.trial==ticket
        page_refused = error.issue.get('status') in (401,403) and error.issue.get('sourcePageFailed')
        lookup = bool('epoch' in job and retry_page(job))
        # Responses already in flight belong to the same recovery wave. Only
        # its one elected trial advances the consecutive-failure counter.
        advance = hold.attempt==0 or was_trial or (
            reason=='refused' and hold.preferred is None and hold.trial is None and now>=hold.until)
        server_end = self.retry_deadline(error,now)
        hold.server_until = max(hold.server_until,server_end)
        hold.until = max(hold.until,hold.server_until)
        if reason=='refused':
            refused = job.setdefault('refusedUrls',set())
            refused.update(getattr(error,'refused_media',()))
            if hasattr(error,'media'):
                refused.add(error.media[0])
            if not job.get('hls') and job.get('url'):
                refused.add(job['url'])
            terminal = page_refused or job.get('refusalChecked') or not lookup
            if not terminal:
                self.remember_source(job,error)
            else:
                identity = provider_key(job['info']) or job['info'].get('sourceId') or job['id']
                hold.refused.add(hashlib.sha256(json.dumps(identity).encode()).hexdigest())
        else:
            # The one approved page recheck may itself return a throttle. Honor
            # its wait before the next ticket without replaying the refused page.
            terminal = bool(refused_check)
            if (lookup and not original and (error.issue.get('stage') in ('page','source_list') or
                                             status==503 and not job.get('received'))):
                self.remember_source(job,error)
        if not hold.manual:
            if page_refused or len(hold.refused)>=3:
                hold.manual = True
                hold.reason = 'pageRefused' if page_refused else 'refused'
                hold.attempt = len(hold.refused)
            elif advance and not (reason=='refused' and job.get('refusalChecked')):
                previous_throttles = hold.attempt if hold.reason in ('rateLimited','unavailable') else 0
                hold.reason = reason
                hold.attempt = (len(hold.refused)+(0 if terminal else 1) if reason=='refused'
                                else previous_throttles+1)
                if hold.attempt>len(SITE_DELAYS):
                    hold.manual = True
                else:
                    delay = SITE_DELAYS[max(0,hold.attempt-1)]*(1+self.random_fraction())
                    hold.until = max(hold.server_until,now+delay)
            if advance or hold.manual:
                hold.revision = secrets.token_hex(8)
        if was_trial:
            hold.trial = None
        if was_trial and terminal and reason=='refused' and not hold.manual:
            # Siblings may have been refused concurrently, before the first
            # video could be counted. Give their next check the new interval.
            pending = next((j for j in self.waiting if j.get('site')==site and
                            j.get('sourceFailure') and j['sourceFailure'].issue.get('status') in (401,403)),None)
            if pending:
                hold.attempt = len(hold.refused)+1
                delay = SITE_DELAYS[hold.attempt-1]*(1+self.random_fraction())
                hold.until = max(hold.server_until,now+delay)
                hold.preferred = pending['ticket']
        if not terminal and not hold.preferred and not hold.trial:
            hold.preferred = ticket
        self.event(job,f'{site} · {hold.reason} · Attempt {hold.attempt} · '+
                   ('Manual review required' if hold.manual else f'Wait {math.ceil(max(0,hold.until-now))}s'))
        return not terminal

    def transfer_space(self):
        # Explicit Now and Solo jobs retain their separate, user-requested lane.
        return self.config['parallel']-sum(not j.get('immediate') and
            j.get('lane','transfer')=='transfer' for j in self.active.values())

    def stage(self,job,name):
        with self.guard:
            now = self.monotonic()
            previous = job.pop('stage',None)
            if previous:
                times = job.setdefault('stageTimes',{})
                times[previous] = times.get(previous,0)+max(0,round((now-job.pop('stageStart'))*1000))
            if name:
                job.update(stage=name,stageStart=now)

    def phase(self,job,phase):
        now = self.monotonic()
        previous = job.get('phase')
        if previous:
            job[previous] += max(0,round((now-job['phaseStart'])*1000))
        job.update(phase=phase,phaseStart=now)

    def processing(self,job):
        if job.get('lane')=='processing':
            return
        job['meter'].end(job['received'])
        with self.capacity:
            job.update(lane='waiting',state='Waiting to process')
            self.clear_recovery_status(job)
            self.phase(job,'processingMs')
            self.stage(job,'waiting')
            self.capacity.notify_all()
            self.pump()
            while sum(j.get('lane')=='processing' for j in self.active.values())>=min(2,self.config['parallel']):
                self.authorized(job)
                self.capacity.wait(.2)
            self.authorized(job)
            job['lane'] = 'processing'

    @staticmethod
    def clear_recovery_status(job):
        job.pop('recoveryStage',None)
        job.pop('recoveryStatus',None)

    def recover_transfer(self,job,reason):
        with self.capacity:
            self.stage(job,None)
            self.phase(job,'recoveryMs')
            job['state'] = 'Checking alternatives'
            if job.get('lane','transfer')=='transfer':
                return
            job['lane'] = 'recovery'
            self.recoveries.append(job)
            self.capacity.notify_all()
            try:
                while True:
                    self.authorized(job)
                    first = next((j for j in self.recoveries if 'ready' not in j or j['ready'].is_set()),None)
                    if job.get('immediate') or (first is job and self.transfer_space()>0):
                        job['lane'] = 'transfer'
                        return
                    job.update(recoveryStage='waiting',recoveryStatus=reason+' · Waiting for a download slot')
                    self.capacity.wait(.2)
            finally:
                self.recoveries.remove(job)
                self.capacity.notify_all()

    def pump(self, checked=False):
        if self.stopping or self.solo or not self.waiting or (self.paused and not any(j.get('run_paused') for j in self.waiting)):
            return
        now = self.monotonic()
        expired = [job for job in self.waiting if job.get('missingDeadline',math.inf)<=now and
                   job.get('sourceFailure') and job['sourceFailure'].issue.get('status') in (404,410)]
        for job in expired:
            self.waiting.remove(job)
            self.finish(job,'Source check deadline expired · '+str(job['sourceFailure']))
        if expired:
            self.checkpoint()
        limit = self.config['parallel']
        reserved = sum(('ready' not in j or j['ready'].is_set()) and not j.get('immediate') for j in self.recoveries)
        regular = sum(not j.get('immediate') for j in self.active.values())
        available = min(self.transfer_space()-reserved,limit+min(2,limit)-regular)
        if available<=0:
            return
        if not checked:
            self.check_browser()
        if self.browser_hold:
            return
        for _ in range(min(available,len(self.waiting))):
            job = next((j for j in self.waiting if not j.get('manual_hold') and (not self.paused or j.get('run_paused'))
                        and self.admit_start(j)),None)
            if job is None:
                break
            self.start_job(job)

    COPY_MARKER = 'user.tubepocket.copy'

    def reclaim_copies(self,directory,library):
        # Only a private receipt for this exact folder and inode can nominate
        # a fallback file. A matching name in the library is never sufficient.
        if not self.records_path:
            return
        for receipt in self.records_path.parent.glob('.tube-copy-*.lock'):
            name = receipt.stem
            if not re.fullmatch(r'[.]tube-copy-[0-9a-f]{32}',name):
                continue
            try:
                flags = os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
                with os.fdopen(os.open(receipt,flags),'r') as handle:
                    lock = os.fstat(handle.fileno())
                    if (lock.st_uid!=os.getuid() or not stat.S_ISREG(lock.st_mode)
                            or lock.st_nlink!=1 or stat.S_IMODE(lock.st_mode)!=0o600):
                        continue
                    fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    key,inode,token = json.loads(handle.read(256))
                    if not re.fullmatch('[0-9a-f]{32}',token) or key!=filesystem(directory,library)[2]:
                        continue
                    try:
                        info = os.stat(name,dir_fd=directory,follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        if (info.st_ino!=inode or info.st_uid!=os.getuid() or not stat.S_ISREG(info.st_mode)
                                or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600):
                            continue
                        # Inodes may be recycled immediately. Keep the marked
                        # inode pinned across the guarded move and removal.
                        with os.fdopen(os.open(name,flags,dir_fd=directory),'rb') as pinned:
                            fd = pinned.fileno()
                            if (mount_number(fd)!=mount_number(directory) or
                                    file_stamp(os.fstat(fd))!=file_stamp(info) or
                                    os.getxattr(fd,self.COPY_MARKER)!=token.encode()):
                                continue
                            folder = file_identity(os.fstat(directory))[:2]
                            remove_publication((library,folder,{name:file_identity(info)}),lambda:None)
                    if os.path.samestat(lock,receipt.lstat()):
                        receipt.unlink()
            except (OSError,Problem,ValueError,TypeError):
                # Includes active copies holding the exclusive receipt lock.
                continue

    @contextmanager
    def delivery_file(self,directory,library):
        # An unnamed inode needs no recovery after a crash. Some network
        # filesystems only support exclusive creation under a random name.
        name = None
        try:
            fd = os.open('.',os.O_RDWR|os.O_TMPFILE,0o600,dir_fd=directory)
        except OSError as exc:
            if exc.errno not in (errno.EOPNOTSUPP,errno.EINVAL,errno.EISDIR,errno.ENOSYS):
                raise
            name = '.tube-copy-'+secrets.token_hex(16)
            fd = os.open(name,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        lock = token = None
        try:
            if name and self.records_path:
                token = secrets.token_hex(16)
                try:
                    os.setxattr(fd,self.COPY_MARKER,token.encode(),flags=os.XATTR_CREATE)
                except OSError:
                    # No durable proof of ownership. Only this live handle
                    # can safely clean the temporary file on such mounts.
                    token = None
            if token:
                receipt = self.records_path.with_name(name+'.lock')
                flags = os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW
                lock = os.fdopen(os.open(receipt,flags,0o600),'w')
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                json.dump([filesystem(directory,library)[2],os.fstat(fd).st_ino,token],lock)
                lock.flush()
                os.fsync(lock.fileno())
            yield fd,name,bool(token)
        finally:
            try:
                if name:
                    with suppress(FileNotFoundError):
                        info = os.stat(name,dir_fd=directory,follow_symlinks=False)
                        if os.path.samestat(info,os.fstat(fd)):
                            os.unlink(name,dir_fd=directory)
                    with suppress(FileNotFoundError):
                        if lock and os.path.samestat(os.fstat(lock.fileno()),receipt.lstat()):
                            receipt.unlink()
            finally:
                os.close(fd)
                if lock:
                    lock.close()

    def delivery_digest(self,job,fd):
        os.lseek(fd,0,os.SEEK_SET)
        digest = hashlib.sha256()
        while chunk:=os.read(fd,1024*1024):
            self.authorized(job)
            digest.update(chunk)
        return digest.digest()

    def copy_media(self,job,source,target,size):
        # Only removal can cost the user an original. Require a byte-for-byte
        # readback for it, including copies awaiting later manual verification.
        digest = hashlib.sha256() if job.get('upgradeCopies') else None
        job.update(copyBytes=0,copyTotal=size)
        self.stage(job,'copy')
        require_space(target,size)
        block = 1024*1024
        while job['copyBytes']<size:
            self.authorized(job)
            chunk = os.read(source,min(block,size-job['copyBytes']))
            if not chunk or os.write(target,chunk)!=len(chunk):
                raise Problem('Incomplete destination copy. Check available space and retry.')
            if digest:
                digest.update(chunk)
            job['copyBytes'] += len(chunk)
        self.authorized(job)
        os.fsync(target)
        stamp = file_stamp(os.fstat(target))
        if stamp[2]!=size:
            raise Problem('Destination size changed. Check available space and retry.')
        proof = digest.digest() if digest else None
        if proof and self.delivery_digest(job,target)!=proof:
            raise Problem('Destination content did not verify. Check storage and retry.')
        return stamp,proof

    @contextmanager
    def delivery(self,job,stage,directory,expected,library):
        source = os.open(stage,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            info = os.fstat(source)
            if not stat.S_ISREG(info.st_mode) or file_stamp(info)!=expected:
                raise Problem('Media changed before publication')
            self.authorized(job)
            self.reclaim_copies(directory,library)
            if mount_number(source)==mount_number(directory):
                if expected!=job.get('syncedStage'):
                    os.fsync(source)
                proof = self.delivery_digest(job,source) if job.get('upgradeCopies') else None
                yield source,expected,None,proof,False
            else:
                with self.delivery_file(directory,library) as (target,name,marked):
                    stamp,proof = self.copy_media(job,source,target,info.st_size)
                    self.stage(job,'publish')
                    if file_stamp(os.fstat(source))!=expected:
                        raise Problem('Media changed during delivery')
                    yield target,stamp,name,proof,marked
        finally:
            os.close(source)

    def publish(self, job, stage, measured):
        library = Path(job['location']['path'])
        if not job['location'].get('folderId'):
            library.mkdir(mode=0o700, exist_ok=True)
        if library.resolve() != library:
            raise Problem('Download folder changed during transfer')
        fd = os.open(library,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if job['location'].get('folderId') and filesystem(fd,library)[2]!=job['location']['folderId']:
                raise Problem('Download folder changed during transfer')
            expected = job.get('verifiedStageStamp') or file_stamp(stage.lstat())
            # Long writes and syncs must leave Queue controls available. All
            # revocable grants are checked under the lock after the last write.
            with self.delivery(job,stage,fd,expected,library) as delivery, self.guard:
                if job.get('exportSource') and job.get('exportEpoch',self.source_export_epoch)!=self.source_export_epoch:
                    raise Problem('Source export changed during delivery. Review and retry.')
                self.check_publication(job,measured)
                return self.publish_files(job,stage,measured,library,fd,file_identity(info)[:2],
                                          completed=True,expected_stamp=expected,delivery=delivery)
        finally:
            os.close(fd)

    def check_publication(self,job,measured):
        if 'epoch' in job:
            self.authorized(job)
            actual=verified_quality(job,measured)
            self.quality_history()
            owner=self.saved_providers.get(provider_key(job['info']))
            if owner is not None and owner!=job['id']:
                raise Problem('Skipped · another address for this video is already saved')
            minimum = self.job_setting(job,'minimum')
            if (not job['override'] or job['reviewMinimum']!=minimum) and (not actual or actual<minimum):
                raise Problem('Skipped · verified quality below current minimum')
            if job.get('fixedQuality') and actual!=job['height']:
                raise Problem('Explicit quality unavailable after verification')
            if job.get('recovery'):
                self.refresh_eligible(job,actual,job['publicationEvidence'])
        if 'decision' in job:
            self.check_decision(job,job['decision'],job['repeat'],actual=verified_quality(job,measured))

    def check_linked_bytes(self,job,directory,pinned,proof):
        # Linking and unlinking change ctime, masking even a same-size edit
        # with restored mtime. Only trust the final stamp after a full match.
        before = job.get('publishedStamp')
        if not before:
            return False
        self.guard.release()
        try:
            return (self.delivery_digest(job,pinned)==proof and file_stamp(os.fstat(pinned))==before and
                    file_stamp(os.stat(job['filename'],dir_fd=directory,follow_symlinks=False))==before)
        except (Problem,OSError):
            return False
        finally:
            self.guard.acquire()

    def publish_files(self,job,stage,measured,library,fd,folder,*,completed,expected_stamp,delivery,live=None):
        pinned,stamp,temporary,proof,marked = delivery
        video = stamp[:4]
        job['publicationFolderId'] = filesystem(fd,library)[2]
        maximum = os.fpathconf(fd,'PC_NAME_MAX')
        extension = max(len(job['ext'])+1, 5 if job['metadata'] else 0)
        for index in range(1, 10001):
            suffix = '' if index == 1 else f' ({index})'
            budget = min(job['nameLimit'] or maximum, maximum-extension-len(suffix))
            stem = stem_for(job, measured, budget) + suffix
            if any((library / f'{stem}.{ext}').exists() for ext in ['json','mp4','webm','m4v']
                   if len(stem.encode())+len(ext)+1 <= maximum):
                continue
            dest = library / f"{stem}.{job['ext']}"
            current = open_directory_chain(library,lambda:None)
            try:
                if (mount_number(current)!=mount_number(fd) or
                        filesystem(current,library)[2]!=job['publicationFolderId']):
                    raise Problem('Download folder changed during delivery')
            finally:
                os.close(current)
            self.authorized(job)
            if file_stamp(stage.lstat())!=expected_stamp or file_stamp(os.fstat(pinned))!=stamp:
                raise Problem('Unverified file changed before publication' if job.get('unverifiedReason')
                              else 'Media changed before publication')
            if marked:
                # Keep recovery possible through sync, readback and collision
                # checks. Removing the private marker changes ctime.
                os.removexattr(pinned,self.COPY_MARKER)
                marked = False
                stamp = file_stamp(os.fstat(pinned))
                if stamp[:4]!=video:
                    raise Problem('Media changed before publication')
            durable = 'frozen' in job
            if durable:
                self.prepare_publication(job,measured,library,dest.name,video,completed)
            try:
                # Pin the exact inode even when a collision requires another try.
                os.link(f'/proc/self/fd/{pinned}',dest.name,dst_dir_fd=fd,follow_symlinks=True)
            except FileExistsError:
                self.publishing.pop(job['id'],None)
                continue
            except OSError:
                self.publishing.pop(job['id'],None)
                raise
            job['filename'] = dest.name
            # Removing a staging link updates ctime. Bind history and cleanup
            # to the final stamp before doing any more work on the sidecar.
            job.pop('publishedStamp',None)
            with suppress(OSError):
                if temporary:
                    if file_identity(os.stat(temporary,dir_fd=fd,follow_symlinks=False))==video:
                        os.unlink(temporary,dir_fd=fd)
                elif stamp==expected_stamp and 'partial' in job and stage.parent==Path(job['partial'].name):
                    if file_identity(stage.lstat())==video:
                        stage.unlink()
                info = os.fstat(pinned)
                if info.st_nlink==1 and file_identity(info)==video:
                    job['publishedStamp'] = file_stamp(info)
            files = {dest.name:video}
            job['publication'] = library,folder,files
            job['measuredHeight'] = measured['height']
            if 'width' in measured:
                job['measuredWidth'] = measured['width']
            if not durable:
                job['savedAt'] = self.clock()
            if 'started' in job:
                job['elapsedMs'] = max(0,round(1000*(self.monotonic()-job['started'])))
            status = 'Saved'
            if completed and proof:
                if live is not None:
                    # A retained copy is now visible. Cancellation can stop
                    # cleanup but cannot discard the record for this save.
                    live['filename'] = dest.name
                if not self.check_linked_bytes(job,fd,pinned,proof):
                    job.pop('publishedStamp',None)
                    job['unverifiedReason'] = 'Destination content could not be verified. Check the saved file.'
                    status = 'Unverified · '+job['unverifiedReason']
                if job.get('exportEpoch')!=self.source_export_epoch:
                    job['exportSource'] = False
            if job['metadata'] and status=='Saved':
                try:
                    export = job.get('exportSource') is True and self.config.get('exportSource') is True
                    content = sidecar(dict(job,exportSource=export), measured)
                    with open(f'{stem}.json','x',encoding='utf8',
                              opener=lambda name,flags:os.open(name,flags,0o600,dir_fd=fd)) as out:
                        out.write(content)
                        out.flush()
                        stamp = file_stamp(os.fstat(out.fileno()))
                    files[f'{stem}.json'] = stamp[:4]
                    job['sidecarStamp'] = list(stamp)
                except OSError:
                    status = 'Saved video · metadata failed'
            if completed:
                self.record_publication(job,measured,library,folder)
            return status
        raise Problem('Too many matching filenames')

    def record_publication(self,job,measured,library,folder):
        times = self.records.setdefault(job['id'], [])
        slots = self.details.setdefault(job['id'],[None]*len(times))
        if job['id'] not in self.publishing:
            job['occurrence'] = secrets.token_hex(8)
        slot = dict(save_details(job,measured),savedFolder=str(library),
                    savedFolderId=f'{folder[0]}:{folder[1]}')
        if job.get('publicationFolderId','').startswith('nfs:'):
            slot['savedMount'] = job['publicationFolderId']
        if slot.get('unverifiedReason'):
            slot['manual'] = dict(version=1,accepted=False,originals=job.get('originalSelections',[]),
                                  sidecar=job.get('sidecarStamp','failed' if job['metadata'] else None))
            if slot['manual']['originals'] and type(job.get('removeCopies')) is bool:
                slot['manual']['remove'] = job['removeCopies']
                if not job['removeCopies']:
                    for original in slot['manual']['originals']:
                        original['result'] = 'Kept · Removal disabled'
        slots.append(slot)
        if stamp:=job.get('publishedStamp'):
            slot['savedFileId'] = list(stamp)
        if 'frozen' in job and 'upgradeCopies' in job:
            self.prepare_cleanup(job,slot)
        times.append(job['savedAt'])
        self.seen_version = secrets.token_hex(16)
        try:
            save_history(self.records_path, self.records, self.details)
            if self.publishing:
                sync_directory(self.records_path.parent)
                self.confirm_publications()
            self.history_error = False
        except OSError:
            self.history_error = True

    def authorized(self,job):
        if 'epoch' in job and (self.permission_epoch!=job['epoch'] or not self.config['rights']):
            raise Problem('Permission changed. Review this video again',reason='cancelled')
        if self.stopping or job['cancel'].is_set():
            raise Problem('Cancelled',reason='cancelled')

    def refresh_eligible(self,job,height,evidence):
        self.authorized(job)
        # A measured original can retain its individual unknown-height approval.
        # Every proposed replacement carries its own confirmed height.
        if not (height and job['height'] is None and self.override_applies(job,None)):
            self.check_replacement_minimum(job,height)
        decision=job.get('decision')
        if decision:
            self.check_decision(job,decision,job['repeat'],actual=height)
            if decision['mode']=='repeat':
                return
        elif self.last_save(job['id']) is not None and self.last_save(job['id'])!=job.get('repeat'):
            raise Problem('Skipped · duplicate history changed')
        version,known=evidence
        if version!=self.folder_version:
            raise Problem('Comparison folders changed. Review again')
        if job.get('folderRepeat')!=self.folder_version and (known or 0)>=height:
            raise EqualCopy('Skipped · equal or better copy in comparison folders')

    def override_applies(self,job,height):
        return job['override'] and job['reviewMinimum']==self.job_setting(job,'minimum') and height==job['height']

    def check_replacement_minimum(self,job,height):
        minimum = self.job_setting(job,'minimum')
        if not height or (height<minimum and not self.override_applies(job,height)):
            raise Problem(f"Skipped · replacement below current minimum of {minimum}p",reason='below_minimum')

    @staticmethod
    def track_identity(choice):
        # Master aliases can describe the same tracks. Renewed track contents or a
        # different approved request policy can make the same playlist URL usable.
        tracks=tuple(ref for ref in choice.manifests if ref[0] in choice.variant.urls)
        return tracks,choice.origin,choice.retry_origin,choice.shared_hosts,choice.segment_origin

    def source_check(self,job,action,height,error=None):
        # Only retain bounded, address-free measurements for this ticket.
        issue = error.issue if error else {}
        parts = [action, f'{height}p' if height else 'Unknown height']
        for key in ('stage','track','reason'):
            value = issue.get(key)
            if isinstance(value,str) and re.fullmatch('[a-z_]{1,40}',value):
                parts.append(value.replace('_',' '))
        for key,fmt in [('segment','segment {}'),('status','HTTP {}'),('deltaMs','{} ms')]:
            if type(issue.get(key)) is int:
                parts.append(fmt.format(issue[key]))
        checks = job.setdefault('sourceChecks',[])
        if len(checks)>=12:
            del checks[1]
        checks.append(' · '.join(parts))

    def replacement(self,job,client,failure,failed_tracks,*,checked=None,rejected=None):
        page=job_source(job).get('sourcePage')
        if not page or not page.startswith('https://') or job['info'].get('multiple'):
            raise Problem('Expired link · no recoverable public source page')
        original=discovery.identity(page)
        if discovery.playlist_alias(urlsplit(page)):
            raise Problem('Playlist entry lacks a verified single-video identity. Review again')
        fallback=checked is not None
        if checked is None:
            checked=set()
        result=self.discover(client,page,fallback=True) if fallback else self.discover(client,page)
        strict = failure and failure.issue.get('status') in (401,403)
        if (result.get('page',page)!=page or result.get('identified') is False
                or (strict and (result.get('page')!=page or result.get('identified') is not True))):
            raise Problem('Source video identity changed',reason='identity')
        job['state']='Checking alternatives'
        language=job['info'].get('language','').lower().split('-')[0]
        options=[]
        reviewed={}
        def fresh(source):
            # The optional parser also returns the built-in candidates.
            nonlocal rejected
            candidate=source['url'],source['height']
            if source['url'] in job.get('refusedUrls',()):
                self.source_check(job,'Previously refused address',source['height'])
                return False
            if ('unavailable',candidate) in failed_tracks:
                self.source_check(job,'Unavailable on earlier check',source['height'])
                return False
            if candidate in checked:
                return False
            checked.add(candidate)
            if discovery.expired(source['url'],self.clock()):
                self.source_check(job,'Expired link',source['height'])
                if not rejected:
                    rejected=Problem('Signed link already expired',reason='expired')
                return False
            return True

        timeline = failure and self.media_failure(failure)
        def add(height,choice=None,file=None):
            if not height or (job['fixedQuality'] and height!=job['height']):
                self.source_check(job,'No confirmed height' if not height else 'Different fixed quality',height)
                return
            variant=choice.variant if choice else None
            if job['fixedAudio'] and (not choice or job['fixedAudio']!=(variant.audio,variant.language)):
                self.source_check(job,'Different audio',height)
                return
            audio=0 if not choice or variant.default else (3 if not variant.automatic else
                1 if language and variant.language.lower().split('-')[0]==language else 2)
            options.append(((-height,bool(choice),audio),choice,file))
        for file in result['files']:
            if not fresh(file):
                continue
            if ('direct',file['url']) in failed_tracks:
                self.source_check(job,'Previously failed file',file['height'])
                continue
            try:
                add(file['height'] or probe_resolution(client,file['url']),file=file)
            except Denied:
                raise
            except Problem as exc:
                if exc.issue.get('reason')=='cancelled' or exc.issue.get('status')==503:
                    raise
                client.check()
                self.source_check(job,'File probe failed',file['height'],exc)
                rejected=exc
        def review_streams(streams):
            nonlocal rejected
            for source in streams:
                client.check()
                if not fresh(source):
                    continue
                try:
                    for choice in client.review(job['id'],source['url'],source['height']):
                        if not choice.variant.height and choice.segments:
                            track=client.reviewed_tracks[0]
                            height=probe_resolution(client,track.init or track.segments[0])
                            choice=replace(choice,variant=replace(choice.variant,height=height))
                        if choice.segments:
                            reviewed[choice]=client.reviewed_tracks
                        add(choice.variant.height,choice=choice)
                except Denied:
                    raise
                except Problem as exc:
                    if exc.issue.get('reason')=='cancelled' or exc.issue.get('status')==503:
                        raise
                    client.check()
                    if exc.issue.get('status') in (404,410,412):
                        failed_tracks.add(('unavailable',(source['url'],source['height'])))
                    self.source_check(job,'Playlist check failed',source['height'],exc)
                    rejected=exc

        def candidates():
            streams = result['streams'] if os.access('/usr/bin/ffmpeg',os.X_OK) else []
            deferred = []
            if job['fixedQuality']:
                # Slow lower renditions can exhaust the discovery budget before
                # the requested one. Keep their masters as a second chance.
                def relevant(source):
                    return source['height'] in (None,job['height'])
                deferred = [source for source in streams if not relevant(source)]
                streams = [source for source in streams if relevant(source)]
            review_streams(streams)
            ranked = discovery.ranked(options)
            if timeline:
                ranked.sort(key=lambda item:-item[0][0]!=job['initialHeight'])
            yield from ranked
            if deferred:
                options.clear()
                review_streams(deferred)
                yield from discovery.ranked(options)

        for key,choice,file in candidates():
            client.check()
            retried=False
            try:
                self.check_replacement_minimum(job,-key[0])
                if choice:
                    if any(discovery.expired(value,self.clock()) for value in choice.variant.urls):
                        raise Problem('Signed link already expired',reason='expired')
                    if not choice.segments:
                        choice=client.confirm(choice)
                        tracks=client.reviewed_tracks
                    else:
                        tracks=reviewed[choice]
                    if ('probe',self.track_identity(choice)) in failed_tracks:
                        self.source_check(job,'Probe already refused',-key[0])
                        continue
                    identities = tuple(map(hls.media_identity,tracks))
                    if any(address in job.get('refusedUrls',()) for track in tracks
                           for address in itertools.chain((track.init,),track.segments)):
                        self.source_check(job,'Previously refused media',-key[0])
                        continue
                    if (self.track_identity(choice) in failed_tracks or ('pair',identities) in failed_tracks
                            or ('video',identities[0]) in failed_tracks or ('audio',identities[-1]) in failed_tracks):
                        self.source_check(job,'Previously failed stream',-key[0])
                        continue
                    if failure and failure.issue.get('status') in (404,410):
                        # A fresh manifest can still point at the missing segment.
                        # Verify the corresponding part returns media before switching.
                        stage=failure.issue.get('stage','')
                        index=int(stage.startswith('audio_'))
                        if stage.endswith(('_segment','_init')) and index<len(tracks):
                            track=tracks[index]
                            part=failure.issue.get('segment',1)-1
                            address=(track.init if stage.endswith('_init') else
                                     track.segments[min(part,len(track.segments)-1)])
                            if address:
                                client.restore(choice)
                                def sample(response,size):
                                    if not response.read(1):
                                        raise Problem('Empty replacement segment',reason='incomplete_segment',stage=stage)
                                def probe():
                                    client.get(address,consume=sample,stage=stage,
                                               parent=choice.variant.urls[index],
                                               segment=part+1 if stage.endswith('_segment') else None)
                                try:
                                    probe()
                                except Problem as exc:
                                    if not client.retry_first_segment(exc,address,choice.segment_origin):
                                        raise
                                    retried=True
                                    probe()
                if file:
                    review_direct(client,file['url'])
            except Denied:
                raise
            except Problem as exc:
                if exc.issue.get('reason')=='cancelled' or exc.issue.get('status')==503:
                    raise
                client.check()
                exc.issue.setdefault('stage','media')
                if choice and exc.issue.get('status') in (404,410,412):
                    failed_tracks.add(('probe',self.track_identity(choice)))
                if file and exc.issue.get('status') in (404,410):
                    failed_tracks.add(('direct',file['url']))
                self.source_check(job,'Alternative rejected',-key[0],exc)
                rejected=exc
                continue
            height=-key[0]
            evidence=self.folder_version,self.index_quality(job)
            with self.guard:
                override=self.override_applies(job,height)
                proposed=dict(job,height=height,override=override)
                if 'decision' in job:
                    proposed['decision']=dict(job['decision'],height=height)
                try:
                    self.refresh_eligible(proposed,height,evidence)
                except EqualCopy as exc:
                    self.source_check(job,'Equal or better copy',height,exc)
                    rejected = exc
                    continue
                update={'decision':proposed['decision']} if 'decision' in proposed else {}
                if retried:
                    update['retried410']=True
                return dict(**update,height=height,url=file['url'] if file else None,hls=choice,
                            ext=file['ext'] if file else 'mp4',minimum=min(height,self.job_setting(job,'minimum')),override=override)
        if (original and result.get('identified') and not fallback and not result.get('fallback')
                and not getattr(client,'single_lookup',False)):
            return self.replacement(job,client,failure,failed_tracks,checked=checked,rejected=rejected)
        if timeline:
            detail = str(rejected) if rejected else ('No other source for explicit quality or audio'
                     if job['fixedQuality'] or job['fixedAudio'] else 'No other usable quality')
            raise NoReplacement(str(failure)+' · '+detail,**failure.issue)
        if job['fixedQuality'] or job['fixedAudio']:
            raise NoReplacement('Explicit quality or audio unavailable. Choose another option on the source page')
        if rejected:
            # Keep the request stage and HTTP status without exposing signed addresses.
            status=rejected.issue.get('status')
            if rejected.issue.get('reason')=='expired':
                raise Problem(str(rejected),reason='expired',status=410)
            detail='HTTP '+str(status) if status and status>=300 else str(rejected)
            raise NoReplacement('No usable replacement · '+detail,**rejected.issue)
        detail='no measurable quality' if result['streams'] or result['files'] else 'no streams listed'
        raise NoReplacement('No usable replacement · '+detail)

    def download(self,job,library,stage,failed_tracks,*,verification=None):
        def gate():
            if job.get('lane')!='processing':
                wait_for_transfer(job)
            self.authorized(job)

        def recovery_started(reused):
            if not job.get('recoveryStage'):
                return
            label = (f"{job['height']}p version" if job['height'] else 'version')
            status = ('Reusing downloaded video · Downloading replacement audio' if reused else
                      'Downloading another '+label)
            job.update(recoveryStage='reuse' if reused else 'downloading',recoveryStatus=status)
            with self.guard:
                self.event(job,status)

        def attempt():
            gate()
            job.pop('httpStatus',None)
            if job.get('phase')=='recoveryMs':
                self.phase(job,'transferMs')
            choice = job.get('hls')
            if choice:
                connect=partial(DirectConnection,context=tls_context())
                client=hls.Client(connect,VERSION,gate=gate,seconds=86400,
                                  origin=job['hls'].origin,retry_origin=job['hls'].retry_origin)
                client.refused_urls = job.get('refusedUrls',set())
                client.expired=lambda url: discovery.expired(url,self.clock())
                try:
                    return hls.transfer(client,job,stage,self.pacer,
                                        reserve=reserve_video if job['preallocate'] else None,
                                        recovery_started=recovery_started)
                except Problem as exc:
                    if self.media_failure(exc) and client.reviewed_tracks:
                        hls.remember_rejected_prefix(job,client.reviewed_tracks,exc)
                        self.exclude_failed_media(exc,client.reviewed_tracks,failed_tracks)
                    failed_tracks.add(self.track_identity(job['hls']))
                    raise
            if job.get('recoveryStage'):
                job['meter'].begin(job['received'])
                recovery_started(False)
            self.fetch(job,stage,self.pacer)
            if complete:=job.get('transferComplete'):
                complete()

        def stale():
            urls=[ref[0] for ref in job['hls'].manifests] if job.get('hls') else [job['url']]
            return any(discovery.expired(value,self.clock()) for value in urls)

        gate()
        scheduled = job.get('sourceFailure')
        failure=verification or scheduled
        # Restart can outlive the reviewed manifest. Discover in the worker,
        # outside the queue lock, before any request for old media.
        refresh=job.pop('refreshOnRetry',False)
        if not failure and not refresh and ('epoch' not in job or not stale()):
            try:
                return stage,attempt()
            except (Denied,ReservationError):
                raise
            except Problem as exc:
                status=exc.issue.get('status',job.get('httpStatus'))
                if status in (404,410,429,503):
                    exc.issue.setdefault('status',status)
                    raise
                if not self.recoverable_transfer(exc,status):
                    raise
                failure=exc
        page=retry_page(job)
        if 'epoch' not in job or not page:
            reason=str(failure) if failure else 'Expired link'
            if failure:
                failure.args=(reason+' · No recoverable public source page',)
                raise failure
            raise Problem(reason+' · No recoverable public source page')
        # Start anonymous even if another stream received headers. Only the
        # conditional retry approved for this exact public site may carry over.
        policy=job['hls'].refresh_policy if job.get('hls') else job.get('refreshPolicy',())
        site,retry410=policy if policy and policy[0]=='https://'+urlsplit(page).netloc else (None,False)
        if 'transferComplete' in job:
            self.recover_transfer(job,self.recovery_reason(failure,refresh))
        if scheduled:
            deadline = (job['missingDeadline'] if scheduled.issue.get('status') in (404,410)
                        else self.monotonic()+DISCOVERY_SECONDS)
        else:
            deadline = job.setdefault('recoveryDeadline',self.monotonic()+DISCOVERY_SECONDS)
        with self.guard:
            self.event(job,'Restart requested · refreshing the source page' if refresh else
                       str(failure) if failure else 'Signed link expired before transfer')
        last_error = None
        attempts = 1 if scheduled else DISCOVERY_ATTEMPTS
        for number in range(0 if scheduled else job.get('discoveryAttempts',0),attempts):
            if not scheduled:
                job['discoveryAttempts'] = number+1
            gate()
            reason = self.recovery_reason(failure,refresh)
            if failure:
                self.source_check(job,reason,job['height'],failure)
                if not job.get('hls'):
                    failed_tracks.add(('direct',job['url']))
            if job.get('lane')=='processing' or job.get('phase')=='transferMs':
                self.recover_transfer(job,reason)
            height = job.get('height')
            sources = (f'Checking other {height}p sources' if height and job['fixedQuality']
                       else 'Checking other sources')
            status = (f'{reason} · {sources}' if scheduled else
                      f'{reason} · {sources} · Attempt {number+1} of {attempts}')
            job.update(state='Checking alternatives',recoveryStage='checking',recoveryStatus=status)
            delay=0 if scheduled else random.uniform(0,.5*2**number)
            with self.guard:
                self.event(job,f'{status} · Retry delay {delay:.2f}s')
            job['cancel'].wait(min(delay,max(0,deadline-self.monotonic())))
            gate()
            if self.monotonic()>=deadline:
                break
            def lookup_gate():
                gate()
                if self.monotonic()>=deadline:
                    raise Problem('Source check deadline expired',reason='request_timeout')
            client=hls.Client(DirectConnection,VERSION,gate=lookup_gate,seconds=min(40,deadline-self.monotonic()),
                              retry_origin=site,retry410=retry410)
            client.refused_urls = job.get('refusedUrls',set())
            client.single_lookup = bool(scheduled)
            if scheduled and scheduled.issue.get('status') in (401,403):
                if job.get('refusalChecked'):
                    raise NoReplacement('Source recheck already attempted after refusal',status=scheduled.issue['status'])
                job['refusalChecked'] = True
                if 'frozen' in job:
                    # Crash ambiguity spends the single permitted page recheck.
                    # Never issue it until that decision is durable.
                    with self.guard:
                        self.checkpoint(force=True)
                        if self.session_error:
                            raise Problem('Could not save the source recheck. Check private/session.json.')
            try:
                replacement=self.replacement(job,client,failure,failed_tracks)
                client.check()
                # A new signed address cannot authenticate an old partial byte range.
                # Keep a checked prefix only on the identical manifest or strong ETag path.
                same=(replacement['hls']==job.get('hls') and replacement['url']==job.get('url'))
                if not same or not (any(job.get('checkpoints',{}).values()) or job.get('etag')):
                    video = job.get('completeVideo')
                    if (video and failure and self.failed_track(failure)=='audio'
                            and video.matches(replacement['hls'])):
                        # The existing assembly and audio belong to the failed
                        # pair. Keep only the task-owned video until rechecked.
                        stage.unlink(missing_ok=True)
                        stage.with_name('track1').unlink(missing_ok=True)
                        job.update(checkpoints={},videoReusePending=True)
                        job['recoveryStatus'] = reason+' · Checking downloaded video'
                    else:
                        self.discard_partial(job)
                        job['partial']=staging_folder(stage.parent.parent)
                        stage=Path(job['partial'].name)/'video'
                    for key in ('etag','resumeUrl','retried410','sample','segmentsDone','hlsFailure','goneMedia',
                                'aacFrames48','segmentFailed','timingRetry','audioEvidence','sourceEndMs'):
                        job.pop(key,None)
                    job.update(received=0,total=None,resuming=False)
                with self.guard:
                    self.authorized(job)
                    job.update(replacement)
                    job.pop('sourceFailure',None)
                    self.source_check(job,'Alternative selected',job['height'])
                    job.pop('httpStatus',None)
                    job.update(hlsParallel=self.job_setting(job,'hlsParallel'),expires=self.clock()+hls.REVIEW_SECONDS)
                    media_recovery = verification and self.media_failure(verification)
                    if media_recovery:
                        job['mediaRecovery'] = True
                    cause=('Alternative source' if media_recovery else
                           'Verification failed' if verification else 'Link refreshed')
                    job['recovery']=f"{cause} · {job['height']}p selected"
                    self.event(job,job['recovery'])
                if stale():
                    # A failed request for the previous stream cannot describe
                    # an expired replacement we never tried to transfer.
                    failure=last_error=None
                    if scheduled:
                        raise Problem('Replacement expired before transfer',status=410)
                    continue
                return stage,attempt()
            except (Denied,ReservationError):
                raise
            except Problem as exc:
                status=exc.issue.get('status')
                if (scheduled or status in (401,403,404,410,429,503)) and (
                        exc.issue.get('sourcePageFailed') or not isinstance(exc,NoReplacement)):
                    if (scheduled and 'sourceFailure' not in job and status not in (401,403,404,410,429,503)
                            and self.recoverable_transfer(exc,status)):
                        return self.download(job,library,stage,failed_tracks,verification=exc)
                    raise
                if scheduled and isinstance(exc,NoReplacement):
                    if (scheduled.issue.get('status')==503 and not stale() and
                            scheduled.issue.get('stage') not in ('page','source_list')):
                        # No fresh representation is available. The cooldown
                        # permits one transfer of the interrupted selection.
                        job.pop('sourceFailure',None)
                        return stage,attempt()
                    if not exc.issue:
                        detail = job.get('lastSourceError') or scheduled
                        exc.args = (str(detail)+' · '+str(exc),)
                        exc.issue.update(detail.issue)
                        if hasattr(detail,'media'):
                            exc.media = detail.media
                    elif exc.issue.get('status') not in (401,403,429,503):
                        previous = Problem(str(exc),**exc.issue)
                        job['lastSourceError'] = previous
                    raise
                if isinstance(exc,NoReplacement):
                    # A fresh page can rotate the available representations. Keep
                    # the original failure for track filtering on the next pass.
                    if not last_error or exc.issue.get('status'):
                        last_error=exc
                    continue
                if getattr(exc,'fragment_source',None):
                    raise  # Offer only the complete source to the flagged-file check.
                if not self.recoverable_transfer(exc,status) and not self.media_failure(exc):
                    raise
                last_error=None
                failure=exc
        if last_error:
            # An unavailable alternative has no request evidence of its own.
            # Keep the failed segment for Diagnostics and Restart decisions.
            if not last_error.issue and failure and job.get('hls') and failure.issue:
                last_error.args=(str(failure)+' · '+str(last_error),)
                last_error.issue.update(failure.issue)
                if hasattr(failure,'media'):
                    last_error.media=failure.media
            raise last_error
        if failure and self.media_failure(failure):
            raise failure
        raise Problem('Link refresh exhausted · '+(str(failure) if failure else 'source still expired'),
                      **(failure.issue if failure else {}))

    @staticmethod
    def media_failure(failure):
        issue = failure.issue
        if issue.get('reason')=='assembly_failed':
            return issue.get('assembly') in ('missing_audio','missing_video','timing','corrupt','codec','format')
        return (issue.get('reason') in ('duration_mismatch','start_mismatch','audio_codec','incomplete_audio',
                                        'packet_timing','invalid_timing','incomplete_timeline')
                or issue.get('reason') in ('missing_audio','verification_failed'))

    @staticmethod
    def failed_track(failure):
        issue = failure.issue
        tracks = {'missing_video':'video','missing_audio':'audio','audio_codec':'audio','incomplete_audio':'audio'}
        stages = {'audio_init':'audio','audio_segment':'audio','video_init':'video','video_segment':'video'}
        return (issue.get('track') or tracks.get(issue.get('assembly'))
                or tracks.get(issue.get('reason')) or stages.get(issue.get('stage')))

    @classmethod
    def recovery_reason(cls,failure,refresh):
        if refresh and not failure:
            return 'Source refresh requested'
        if failure and failure.issue.get('stage') in ('audio_init','audio_segment'):
            return 'Audio download failed'
        if not failure or failure.issue.get('status')==410:
            return 'Signed link expired'
        if failure.issue.get('status')==404:
            return 'Source link unavailable'
        if cls.failed_track(failure)=='audio':
            return 'Audio verification failed'
        if cls.media_failure(failure) or failure.issue.get('stage')=='verification':
            return 'Media verification failed'
        return 'Download interrupted'

    @classmethod
    def exclude_failed_media(cls,failure,tracks,excluded=None):
        track = cls.failed_track(failure)
        identities = tuple(map(hls.media_identity,tracks))
        if excluded is not None:
            excluded.add(('pair',identities))
        if track in ('video','audio'):
            index = 0 if track=='video' else -1
            failure.failed_media = index,identities[index]
            if excluded is not None:
                excluded.add((track,identities[index]))

    @staticmethod
    def recoverable_transfer(failure,status):
        return (status in (404,410,500,502,503,504) or
                failure.issue.get('reason') in ('playlist_changed','request_failed','request_timeout','incomplete_segment'))

    def verify_download(self,job,stage,duration):
        if complete:=job.get('transferComplete'):
            complete()
        job['state'] = 'Verifying'
        self.stage(job,'verify')
        with self.guard:
            self.event(job, 'Verifying file')
        measured = verify(stage, job['minimum'], ext=job['ext'])
        if job['fixedQuality'] and not job['hls'] and measured['height']!=job['height']:
            raise Problem('Explicit quality unavailable after verification',reason='height_mismatch')
        if job.get('hls'):
            # Keep the requested height null for metadata and restart. A
            # remux must preserve even a resolution learned after download.
            expected = job['height'] if job['height'] is not None else measured['height']
            variant = job['hls'].variant
            tail_ms = hls.verify(stage,expected,duration,variant.codec,variant.width,
                                 aac_frames_48=job.get('aacFrames48'),headers=measured.get('_headers'))
            if isinstance(duration,hls.SourceTiming) and duration.timing_note:
                job['timingNote'] = duration.timing_note
            if isinstance(duration,hls.SourceTiming) and duration.metrics:
                job['audioEvidence'] = dict(duration.metrics)
                with self.guard:
                    if (tail_us:=duration.metrics.get('acceptedTailUs')) is not None:
                        self.event(job,f'Accepted {tail_us/1000:.3f} ms audio overhang within one AAC packet')
                    if (drift_us:=duration.metrics.get('acceptedDriftUs')) is not None:
                        self.event(job,f'Accepted {drift_us/1000:+.3f} ms cumulative AAC clock drift within 2 ms')
                video,audio,_ = duration.original
                if video.end-audio.end>.25:
                    job['sourceEndMs'] = round(1000*(video.end-audio.end))
                    with self.guard:
                        self.event(job,f"Verified source audio ended {job['sourceEndMs']} ms earlier")
            if tail_ms:
                with self.guard:
                    self.event(job,f'Accepted {tail_ms} ms quiet AAC tail after continuous video')
            job['measuredWidth'] = measured['width']
            job['hlsCodec'] = measured['codec_name']
        elif job.get('mediaRecovery'):
            hls.verify_direct_audio(stage,job['ext'],lambda:self.authorized(job))
        return measured

    @staticmethod
    def record_failure(job,error):
        if job.get('hls'):
            job['hlsFailure']={k:v for k,v in error.issue.items() if k!='retryAfter'}
            if (hasattr(error,'media') and error.issue.get('status')==410
                    and error.issue.get('stage','').endswith(('_segment','_init'))):
                job['goneMedia']=error.media
            return
        phase={'Verifying':'verification','Saving':'publication','Checking alternatives':'media',
               'Refreshing expired link':'page','Checking another quality':'page'}
        stage=error.issue.get('stage',phase.get(job['state'],'direct_file'))
        status=error.issue.get('status')
        if status is None and stage in ('direct_file','transfer'):
            status=job.get('httpStatus')
        reason=('denied' if isinstance(error,Denied) else 'http_error' if status and status>=300
                else 'verification_failed' if stage=='verification' else 'transfer_failed')
        issue=dict(stage=stage,reason=error.issue.get('reason',reason))
        if status and status>=300:
            issue['status']=status
        job['directFailure']=issue

    def keep_unverified(self,job,library,candidate):
        if complete:=job.get('transferComplete'):
            complete()
        path,stamp,saved,media = candidate
        with self.guard:
            self.authorized(job)
            if self.job_setting(job,'unverifiedMode')=='off':
                return None
            status = 'No usable alternative · Keeping playable copy for review'
            job.update(recoveryStage='retaining',recoveryStatus=status)
            self.event(job,status)
            mode = self.job_setting(job,'embeddingMode')
            export_epoch = self.source_export_epoch
            export = saved['exportSource'] and self.config['exportSource'] and saved['exportEpoch']==export_epoch
            saved['exportSource'] = export
        stage,measured = path,media
        note = ''
        job['state'] = 'Embedding tags'
        self.stage(job,'tags')
        tags = embedding_tags(saved,media,mode,export)
        if tags:
            try:
                if file_stamp(path.lstat())!=stamp:
                    raise Problem('Unverified file changed before embedding')
                tagged,result = embed_tags(path,saved,tags,media,playable_check=lambda:self.authorized(job))
                tagged_stamp = file_stamp(tagged.lstat())
                hls.verify_playable_remux(path,tagged,saved['playableCodecs'],lambda:self.authorized(job))
                stage,measured = tagged,result
                note = ' · tags embedded'
            except (Problem,OSError,subprocess.SubprocessError,ValueError,KeyError):
                note = ' · tag embedding failed, original kept'
        version = self.folder_version
        job['state'] = 'Saving'
        self.stage(job,'publish')
        evidence = version,self.index_quality(saved)
        with self.guard:
            self.authorized(job)
            retention = self.job_setting(job,'unverifiedMode')
            if retention=='off':
                return None
            if file_stamp(path.lstat())!=stamp or (stage!=path and file_stamp(stage.lstat())!=tagged_stamp):
                raise Problem('Unverified file changed before publication')
            if export_epoch!=self.source_export_epoch or not self.config['exportSource']:
                saved['exportSource'] = False
                if export and mode=='detailed' and stage!=path:
                    stage,measured,note = path,media,' · source export revoked, original kept'
        if not saved['location'].get('folderId'):
            library.mkdir(mode=0o700,exist_ok=True)
        fd = open_directory_chain(library,lambda:None)
        try:
            if (saved['location'].get('folderId') and
                    filesystem(fd,library)[2]!=saved['location']['folderId']):
                raise Problem('Download folder changed before retaining unverified media')
            if retention=='separate':
                with suppress(FileExistsError):
                    os.mkdir(UNVERIFIED_FOLDER,0o700,dir_fd=fd)
                directory = os.open(UNVERIFIED_FOLDER,DIRECTORY_FLAGS,dir_fd=fd)
                os.close(fd)
                fd = directory
                library = library/UNVERIFIED_FOLDER
            expected = stamp if stage==path else tagged_stamp
            with self.delivery(job,stage,fd,expected,library) as delivery, self.guard:
                if self.job_setting(job,'unverifiedMode')!=retention or (
                        saved['exportSource'] and export_epoch!=self.source_export_epoch):
                    raise Problem('Retention or export changed during delivery. Review and retry.')
                height = verified_quality(saved,media)
                self.refresh_eligible(saved,height,evidence)
                self.quality_history()
                owner = self.saved_providers.get(provider_key(saved['info']))
                if owner is not None and owner!=saved['id']:
                    raise Problem('Skipped · another address for this video is already saved')
                result = self.publish_files(saved,stage,measured,library,fd,file_identity(os.fstat(fd))[:2],
                                            completed=retention=='completed',expected_stamp=expected,delivery=delivery,
                                            live=job)
                if result=='Saved video · metadata failed':
                    note += ' · metadata failed'
                job['unverifiedReason'] = saved['unverifiedReason']
                if retention=='separate':
                    job.update(measuredWidth=measured['width'],measuredHeight=measured['height'])
                    job['unverifiedPath'] = str(library/saved['filename'])
                    self.publishing.pop(job['id'],None)
                    return 'Unverified · '+saved['unverifiedReason']+note+' · Kept at '+job['unverifiedPath']
                # Use the retained rendition's transfer measurements and publication.
                # The worker still owns its current staging folder and cleanup authority.
                for key in ('height','hls','received','total','ext','segmentsDone','hlsCodec','audioEvidence',
                            'recovery','retried410','timingRetry','filename','publication','savedAt',
                            'publishedStamp','sidecarStamp',
                            'elapsedMs','occurrence','measuredHeight','measuredWidth','resuming'):
                    if key in saved:
                        job[key] = saved[key]
                    else:
                        job.pop(key,None)
                if self.history_error:
                    note += ' · history not saved'
                return 'Unverified · '+saved['unverifiedReason']+note
        finally:
            os.close(fd)

    def checked_download(self,job,library,stage):
        failed = job.setdefault('failedTracks',set())
        failure = candidate = held = None
        try:
            while True:
                duration = None
                try:
                    stage,duration = self.download(job,library,stage,failed,verification=failure)
                    for key in ('hlsFailure','directFailure','httpStatus','goneMedia'):
                        job.pop(key,None)
                    measured = self.verify_download(job,stage,duration)
                    return stage,duration,measured
                except (Denied,ReservationError):
                    raise
                except Problem as exc:
                    self.authorized(job)
                    direct = (not job['hls'] and job['state']=='Verifying' and exc.issue.get('reason') in
                              ('verification_failed','height_mismatch','below_minimum'))
                    timing = job['hls'] and self.media_failure(exc)
                    exhausted = (isinstance(exc,NoReplacement) or
                                 job.get('discoveryAttempts',0)>=DISCOVERY_ATTEMPTS)
                    if direct:
                        exc.issue.setdefault('stage','verification')
                    if timing and not isinstance(exc,NoReplacement):
                        failed.add(self.track_identity(job['hls']))
                        exc.issue.setdefault('stage','verification')
                        if isinstance(duration,hls.SourceTiming):
                            hls.remember_rejected_prefix(job,duration.tracks,exc)
                            self.exclude_failed_media(exc,duration.tracks,failed)
                        fragment = getattr(exc,'fragment_source',None)
                        if (self.job_setting(job,'unverifiedMode')!='off' and candidate is None and 'epoch' in job
                                and (fragment or isinstance(duration,hls.SourceTiming))):
                            # Pin a complete, independently decoded assembly before a
                            # retry replaces the stage or changes the selected rendition.
                            try:
                                proof = (hls.flagged_fragment_copy(*fragment,job) if fragment else duration)
                                media = verify(proof.stage,job['minimum'],ext='mp4')
                                height = verified_quality(job,media)
                                if height and (height==job['height'] or job['height'] is None):
                                    codecs = proof.verify_playable(proof.stage)
                                    if file_stamp(proof.stage.lstat())!=proof.assembled_stamp:
                                        raise Problem('Unverified file changed after decoding')
                                    if held is None:
                                        held = staging_folder(proof.stage.parent.parent)
                                    path = Path(held.name)/'candidate'
                                    proof.stage.rename(path)
                                    stamp = file_stamp(path.lstat())
                                    if stamp[:4]!=proof.assembled_stamp[:4]:
                                        raise Problem('Unverified file changed before retention')
                                    # The verified inode moved to its retention directory.
                                    # Rename updates ctime, so bind the retained headers again.
                                    media['_stamp'] = stamp
                                    reason = metadata_text(str(exc),950) or 'Media verification failed'
                                    if fragment:
                                        reason += ' · Copy may have adjusted timestamps'
                                    saved = dict(job,info=dict(job['info']),partial=held,unverifiedReason=reason,
                                                 exportEpoch=self.source_export_epoch,playableCodecs=codecs)
                                    saved['originalSelections'] = [copy_record(c) for c in saved.pop('upgradeCopies',())]
                                    candidate = path,stamp,saved,media
                            except (Problem,OSError,subprocess.SubprocessError):
                                self.authorized(job)
                    if not exhausted and (direct or timing) and 'epoch' in job and retry_page(job):
                        failure = exc
                        continue
                    if candidate and (timing or direct or isinstance(exc,NoReplacement)
                                      or self.recoverable_transfer(exc,exc.issue.get('status'))):
                        if state:=self.keep_unverified(job,library,candidate):
                            if 'unverifiedPath' in job:
                                self.record_failure(job,exc)
                            return state
                    raise
        finally:
            if held:
                held.cleanup()

    def run(self, job):
        now = self.monotonic()
        waiting_since = job.pop('recoveryWaitStart',None)
        if waiting_since is None:
            job.update(started=now,transferMs=0,processingMs=0,recoveryMs=0)
            job.pop('stageTimes',None)
        else:
            job['recoveryMs'] += max(0,round(1000*(now-waiting_since)))
        job.update(lane='transfer',phase='transferMs',phaseStart=now)
        job['transferComplete'] = lambda:self.processing(job)
        job['checkPermission'] = lambda:self.authorized(job)
        job['reportStage'] = lambda name:self.stage(job,name)
        for key in ('copyBytes','copyTotal','verifiedStageStamp'):
            job.pop(key,None)
        job.pop('checkAfter',None)
        self.clear_recovery_status(job)
        job['resuming'] = bool(job['received'])
        state = 'Transfer failed'
        reservation_failed = False
        failure = None
        try:
            location = job['location']
            library = Path(location['path'])
            current = self.check_destination(library,location['source'])
            if (current['path']!=location['path'] or
                    (location.get('folderId') and current['folderId']!=location['folderId'])):
                raise Problem('Download folder changed before transfer')
            if 'partial' not in job:
                storage = temporary_storage(job.get('frozen',self.config))
                if 'error' in storage:
                    raise Problem(storage['error'])
                root = Path(storage['path'])
                if root not in self.scanned_storage:
                    clean_abandoned(root)
                    self.scanned_storage.add(root)
                job['partial'] = staging_folder(root)
                with self.guard:
                    self.event(job, 'Temporary processing · '+storage['source'])
            stage = Path(job['partial'].name) / 'video'
            if isinstance(job['partial'],ProcessingDirectory) and not os.path.samestat(
                    stage.parent.lstat(),os.fstat(job['partial'].fd)):
                raise Problem('Temporary processing folder changed. Clear partial downloads and retry.')
            if job['cancel'].is_set():
                raise Problem('Cancelled')
            with self.guard:
                job['state'] = 'Connecting'
                job['preallocate'] = self.job_setting(job,'preallocate')
                if job.get('hls'):
                    job['hlsParallel'] = self.job_setting(job,'hlsParallel')
                    self.event(job,f"HLS limit · {job['hlsParallel']} segments at a time")
                self.event(job, 'Connecting')
            checked = self.checked_download(job,library,stage)
            if isinstance(checked,str):
                state = checked
                return
            stage,duration,measured = checked
            tag_note = ''
            with self.guard:
                mode = 'detailed' if 'upgradeCopies' in job else self.job_setting(job,'embeddingMode')
                export = (job.get('exportSource') is True and self.config['exportSource'] and
                          job.get('grants',self.grants)['export']==self.grants['export'])
                if not export:
                    job['exportSource'] = False
                export_epoch = self.source_export_epoch
                self.event(job, f'Embedding mode · {mode}')
            tags = embedding_tags(job,measured,mode,export)
            if 'upgradeCopies' in job:
                with self.guard:
                    self.authorized(job)
                    approved = job['upgradeVersion']==self.folder_version
                if approved:
                    tags = upgrade_tags(job,tags)
            original, original_measured = stage, measured
            exports_url = export and any(k in job_source(job) for k in ('sourcePage','originalPage')) and mode=='detailed'
            if tags and not job['cancel'].is_set():
                job['state'] = 'Embedding tags'
                self.stage(job,'tags')
                try:
                    options = {'timing':duration} if isinstance(duration,hls.SourceTiming) else {}
                    tagged, result = embed_tags(stage, job, tags, measured, **options)
                    if job.get('hls'):
                        if (result['width'],result['height'])!=(measured['width'],measured['height']):
                            raise Problem('Embedding changed video dimensions')
                        hls.verify(tagged,measured['height'],duration,measured['codec_name'],
                                   aac_frames_48=job.get('aacFrames48'),headers=result.get('_headers'))
                    elif job.get('mediaRecovery'):
                        hls.verify_direct_audio(tagged,job['ext'],lambda:self.authorized(job))
                    stage, measured = tagged, result
                    tag_note = ' · tags embedded'
                except ReservationError:
                    raise
                except (Problem, OSError, subprocess.SubprocessError, ValueError, KeyError):
                    # Retain the already verified original if the container cannot be remuxed.
                    tag_note = ' · tag embedding failed, original kept'
            if job.get('recovery'):
                # A network mount may be slow. Keep queue controls available while verifying a hit.
                job['publicationEvidence']=self.folder_version,self.index_quality(job)
            with self.guard:
                if job['cancel'].is_set():
                    raise Problem('Cancelled')
                if exports_url and (not self.config['exportSource']
                        or export_epoch!=self.source_export_epoch):
                    # Revocation invalidates this attempt's export grant even
                    # if a later setting change enables export for new work.
                    job['exportSource'] = False
                    if stage!=original:
                        stage, measured = original, original_measured
                        tag_note = ' · source export revoked, original kept'
                if stage!=original and isinstance(duration,hls.SourceTiming) and duration.metrics:
                    job['audioEvidence'] = dict(duration.metrics)
                job['state'] = 'Saving'
                self.event(job, 'Publishing verified file')
                job['exportEpoch'] = export_epoch
            self.stage(job,'publish')
            job['verifiedStageStamp'] = measured.get('_stamp') or file_stamp(stage.lstat())
            job['taggedUpgrade'] = 'upgradeCopies' in job and stage!=original
            published = self.publish(job, stage, measured)
            with self.guard:
                state = published + tag_note
                if job.get('mediaRecovery'):
                    state += f" · verified alternative source at {job['height']}p"
                elif job.get('recovery'):
                    state += ' · '+job['recovery']
                if job.get('aacFrames48'):
                    state += ' · corrected AAC rate to 48 kHz'
                elif job.get('timingRetry'):
                    state += ' · corrected packet timestamps'
                if job.get('timingNote'):
                    state += ' · '+job['timingNote']
                if 'sourceEndMs' in job:
                    state += f" · verified source audio ended {job['sourceEndMs']} ms earlier"
                if self.history_error:
                    state += ' · history not saved'
            if 'upgradeCopies' in job:
                verified = published=='Saved' and stage!=original and not self.history_error
                with self.cleanup_lock:
                    self.finish_upgrade(job,verified and 'publishedStamp' in job)
        except ReservationError as exc:
            state = str(exc)
            reservation_failed = True
        except Problem as exc:
            state = str(exc)
            self.record_failure(job,exc)
            failure = exc
        except TimeoutError:
            state = 'Network timeout'
        except (OSError, http.client.HTTPException, ValueError) as exc:
            state = f"{job['state']} failed · {type(exc).__name__}"
            if isinstance(exc,OSError) and exc.errno in SPACE_ERRORS:
                # Even creating the staging file can exhaust the last free block.
                state = SPACE_ERRORS[exc.errno]
                if job.get('hls') or not job['received']:
                    reservation_failed = True
                else:
                    with self.guard:
                        self.pause_queue(True,force=True)
            elif isinstance(exc, OSError) and exc.errno:
                state += ' · ' + errno.errorcode.get(exc.errno, str(exc.errno))
        finally:
            with self.guard:
                deferred = failure is not None and self.schedule_failure(job,failure)
                pieces = job.get('checkpoints',{}).values()
                retained = sum(track[-1][0] for track in pieces if track)
                if (retained and (job.get('segmentsDone') or deferred and job['received']==retained)
                        and hls.retain_prefix(job.get('hlsFailure',{}))
                        and not job['cancel'].is_set()
                        and job['epoch']==self.permission_epoch and not job.get('discard')):
                    self.event(job,f"Retained {job['segmentsDone']} complete segments for Resume" if job['segmentsDone']
                               else 'Retained verified initialization for Resume')
                elif not (job.get('etag') and job.get('total') and 0 < job['received'] < job['total']
                          and job.get('epoch',self.permission_epoch)==self.permission_epoch):
                    self.discard_partial(job)
                    if deferred:
                        job.update(received=0,total=None,segmentsDone=0)
                        for key in ('etag','resumeUrl','directStamp'):
                            job.pop(key,None)
                self.stage(job,None)
                job.pop('reportStage',None)
                self.phase(job,None)
                job.pop('transferComplete',None)
                job.pop('checkPermission',None)
                self.clear_recovery_status(job)
                self.active.pop(job['id'])
                self.capacity.notify_all()
                hold = self.site_holds.get(job.get('site'))
                if (deferred or reservation_failed) and hold and hold.trial==job['ticket']:
                    hold.trial = None
                    # A delayed missing-media check is item-specific. Other
                    # waiting work from the site can serve as its next trial.
                    if 'checkAfter' not in job:
                        hold.preferred = job['ticket']
                if deferred:
                    job.update(state='Queued',recoveryWaitStart=self.monotonic())
                    job.setdefault('recovery','Automatic download recovery')
                    job.pop('ready',None)
                    job.pop('run_paused',None)
                    self.waiting.appendleft(job)
                elif reservation_failed and not job['cancel'].is_set() and not job.get('discard'):
                    self.pause_queue(True,force=True)
                    job.pop('sample',None)
                    job.pop('hlsParallel',None)
                    if 'partial' not in job:
                        job.update(received=0,total=None,segmentsDone=0,meter=Meter())
                        for key in ('etag','resumeUrl','verifiedStageStamp','copyBytes','copyTotal'):
                            job.pop(key,None)
                    job.update(state='Queued',spaceError=state)
                    self.waiting.appendleft(job)
                    self.event(job,state+' · Queue paused')
                else:
                    job.pop('failedTracks',None)
                    self.finish(job, state)
                if self.solo==job['ticket']:
                    self.solo=None
                    self.sync_holds()
                self.pump()
                self.checkpoint()

class LocalHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, result):
        raw = json.dumps(result).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        self.connection.settimeout(8)
        credential = self.headers.get('X-Pocket-Key', '')
        if (self.path != '/queue' or self.headers.get('Host') != HOST or
                not secrets.compare_digest(credential.encode(), self.server.key.encode())):
            self.send_json(403, dict(error='Check your private script and helper pairing'))
            return
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0 < size <= MAX_BODY:
                raise Problem('Batch too large. Use a smaller selection')
            data = json.loads(self.rfile.read(size))
            if data == {'op':'stop'}:
                result = self.server.queue.control(b'stop', local=False)
                self.send_json(400 if 'error' in result else 200, result)
                return
            self.send_json(200, self.server.queue.action(data))
        except Problem as exc:
            # Raw upstream headers belong only to in-memory scheduling.
            self.send_json(400,dict(error=str(exc),issue={k:v for k,v in exc.issue.items() if k!='retryAfter'}))
        except (ValueError, TypeError, RecursionError):
            self.send_json(400,dict(error='Invalid request'))


SCRIPT_SLOTS = ('__LOCAL_KEY__','__PROVIDERS__','__PACKED_PANEL__','__ART_THEMES__')
SCRIPT_SLOT = re.compile('|'.join(SCRIPT_SLOTS))


def check_script_slots(body):
    if '__VERSION__' in body or any(body.count(slot)!=1 for slot in SCRIPT_SLOTS):
        raise Problem('Unexpected userscript placeholders')


def script_template(source):
    header, end, body = source.partition('// ==/UserScript==\n')
    if not end or not header.startswith('// ==UserScript==\n') or header.count('__VERSION__')!=1:
        raise Problem('Incomplete userscript header')
    marker = '/*__ART_THEMES__*/{}'
    start, stop = '/*__PANEL__*/`', '`/*__END_PANEL__*/'
    prefix, sep, rest = body.partition(start)
    markup, end, suffix = rest.partition(stop)
    if not sep or not end or body.count(start)!=1 or body.count(stop)!=1 or (
            not markup.startswith('\n<style>') or '${' in markup or markup.count('__VERSION__')!=1):
        raise Problem('Incomplete panel template')
    if body.count(marker)!=1:
        raise Problem('Incomplete artwork placeholder')
    body = (prefix + '__PACKED_PANEL__' + suffix).replace(marker,'__ART_THEMES__')
    check_script_slots(body)
    return header + '// ==/UserScript==\n', body, markup


def render_script(key):
    if not re.fullmatch('[a-f0-9]{64}',key):
        raise Problem('Invalid pairing key')
    try:
        source = (ROOT/'pocket.template.js').read_text(encoding='utf-8')
    except OSError as exc:
        raise Problem('Cannot read pocket.template.js. Extract the full TubePocket folder.') from exc
    except UnicodeError as exc:
        raise Problem('Invalid UTF-8 in pocket.template.js. Extract the full TubePocket folder.') from exc
    return fill_script(*script_template(source),key)


def fill_script(header,body,markup,key):
    markup = markup.replace('__VERSION__',DISPLAY_VERSION)
    panel = BytesIO()
    # GzipFile keeps the gzip OS header stable across supported Python versions.
    with gzip.GzipFile(fileobj=panel,mode='wb',mtime=0) as compressed:
        compressed.write(markup.encode())
    packed = base64.b64encode(panel.getvalue()).decode()
    values = dict(__LOCAL_KEY__=key,__PROVIDERS__=json.dumps(discovery.PROVIDERS),
                  __PACKED_PANEL__=json.dumps(packed),__ART_THEMES__=json.dumps(themes(ROOT)))
    return header.replace('__VERSION__',VERSION) + SCRIPT_SLOT.sub(lambda m:values[m[0]],body)


def pairing_key():
    key = (PRIVATE/'key').read_text()
    if not re.fullmatch('[a-f0-9]{64}',key):
        raise Problem('Invalid private key file')
    return key


def prepare():
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    keypath = PRIVATE/'key'
    if not keypath.exists():
        with keypath.open('x') as f:
            f.write(secrets.token_hex(32))
    key = pairing_key()
    generated = PRIVATE/'TubePocket.user.js'
    rendered = render_script(key)
    if not generated.exists() or generated.read_text(encoding='utf-8') != rendered:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=PRIVATE, delete=False) as f:
            f.write(rendered)
        os.replace(f.name,generated)
    return key


def enable_on_demand():
    if not os.access('/usr/bin/systemctl',os.X_OK):
        raise Problem('No systemd user manager. Use /usr/bin/python3 pocket.py start')
    if not os.access('/usr/bin/ffprobe',os.X_OK):
        raise Problem('Install FFprobe before enabling automatic startup')
    controller = engine.Engine(ROOT, ADDRESS)
    files = controller.files
    units = next(iter(files)).parent
    units.mkdir(mode=0o700,parents=True,exist_ok=True)
    for path,content in files.items():
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.read_text()!=content)):
            raise Problem(f'Conflicting unit {path}. Review and move it aside before enabling TubePocket')
    if not all(path.exists() for path in files):
        # Do not strand a running manual helper behind a new registration.
        engine.port_free(ADDRESS)
    prepare()
    for path,content in files.items():
        if not path.exists():
            with path.open('x') as f:
                f.write(content)
    engine.systemctl('daemon-reload')
    state, _ = controller.inspect()
    controller.restore(engine.Startup(True, True, True, state.running))
    print(f'TubePocket {DISPLAY_VERSION} enabled on demand at {HOST}. Install this file in Tampermonkey.')
    print(str(PRIVATE/'TubePocket.user.js'))


def activated_server():
    # With Accept=no the manager keeps the listener across idle exits.
    for name,expected in [('LISTEN_PID',str(os.getpid())),('LISTEN_FDS','1')]:
        value = os.environ.get(name)
        if value!=expected:
            raise Problem(f'{name} received {value!r}. Expected {expected} from tubepocket.socket')
    try:
        listener = socket.socket(fileno=3)
    except OSError:
        raise Problem(f'Expected a listening TCP socket on {HOST} at descriptor 3') from None
    try:
        listener.set_inheritable(False)
        if (listener.family!=socket.AF_INET or listener.type!=socket.SOCK_STREAM or
                listener.getsockname()!=ADDRESS or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)):
            raise Problem(f'Expected a listening TCP socket on {HOST} at descriptor 3')
        server = ThreadingHTTPServer(ADDRESS,LocalHandler,bind_and_activate=False)
        server.socket.close()
        server.socket = listener
        return server
    except Exception:
        listener.close()
        raise


def client(key, op):
    conn = http.client.HTTPConnection(*ADDRESS, timeout=3)
    try:
        conn.request('POST','/queue',json.dumps(dict(op=op)),{'X-Pocket-Key':key})
        response = conn.getresponse()
        data = json.load(response)
        if response.status != 200:
            raise Problem(data.get('error','Cannot contact paired helper'))
        return data
    finally:
        conn.close()


def engine_status(state, reply):
    print('TubePocket', reply['version'] if reply else DISPLAY_VERSION)
    print('Engine         ', 'Running' if reply else 'Idle' if state.listening else 'Stopped')
    startup = 'Manual'
    if state.managed:
        startup = 'On demand' if state.enabled else 'Suspended'
        if state.enabled != state.listening:
            startup += ' (listening now)' if state.listening else ' (listener inactive)'
    print('Startup        ', startup)
    print('Rollback       ', 'Available' if (ROOT/'.tubepocket'/'original'/'backup.zip').is_file() else 'None')
    print('Userscript     ', PRIVATE/'TubePocket.user.js')
    if reply:
        print('Queue paused' if reply['paused'] else 'Queue',
              f"· {reply['active']} active · {reply.get('held',0)} held · {reply['waiting']} waiting "
              f"· {reply.get('failed',0)} failed · {reply['pending']} awaiting review "
              f"· {reply['completed']} completed")
        if reply.get('updateMessage'):
            print('Update         ', reply['updateMessage'])
        if reply.get('reviewing'):
            print(f"Reviews in progress · {reply['reviewing']} · wait for these before stopping")
        if reply['paused'] and any(reply.get(k) for k in ('held','waiting','failed')):
            print('Stop saves choices for review. Partial transfers and retry tickets will be lost.')
        policy = dict(keep='keep downloading', pause='pause', finish='finish active downloads')
        print('When Firefox closes ·', policy[reply['policy']])
        if reply['sessionError']:
            print(f'Queue or history not saved. Check {PRIVATE} and available space before restarting.')


def main(cmd):
    os.umask(0o077)
    if cmd in ('serve','activated','probe'):
        automatic = cmd == 'activated'
        # Staged releases use their own private queue and control address.
        # Never compete with the paired browser listener during this check.
        address = (ADDRESS[0], 0) if cmd == 'probe' else ADDRESS
        with engine.lifetime(PRIVATE.parent), (
                activated_server() if automatic else ThreadingHTTPServer(address,LocalHandler)) as server:
            server.key = pairing_key()
            server.queue = Queue(prefs=PRIVATE/'limits.json',on_demand=automatic,
                                 debug_path=ROOT/'TubePocket-debug.log')
            engine.serve(server, PRIVATE.parent)
        return
    with engine.lock(ROOT):
        if any((ROOT/'.tubepocket'/name).exists() for name in ('transaction.json','resume.json')):
            raise Problem('Update interrupted. Run python3 update.py recover')
        if cmd == 'save-session':
            return capture_session()
        if cmd == 'enable':
            return enable_on_demand()
        if cmd == 'prepare':
            prepare()
            print(f'TubePocket {DISPLAY_VERSION} paired script ready.')
            print(str(PRIVATE/'TubePocket.user.js'))
            print('Replace the Tampermonkey script and reload open tabs to enable quality checks and upgrades.')
            return
        if cmd not in ('start','stop','restart','status'):
            raise Problem(f'Command {cmd!r} must be start, stop, restart, status, save-session, prepare or enable')
        controller = engine.Engine(ROOT, ADDRESS)
        state, reply = controller.inspect()
        if cmd == 'status':
            return engine_status(state, reply)
        if cmd in ('start', 'restart') and not os.access('/usr/bin/ffprobe', os.X_OK):
            raise Problem('Install FFprobe before starting')
        if cmd in ('stop','restart'):
            with controller.stopped(state):
                if cmd == 'stop':
                    print('Stopped · port released · automatic startup suspended')
                    if reply and any(reply.get(k) for k in ('waiting','active','held','failed')):
                        print('Review saved choices in Queue → Saved queue after starting. Transfers start over.')
                    return
        prepare()
        desired = engine.Startup(state.managed, state.managed, state.managed, True)
        if cmd == 'restart' or state != desired:
            reply = controller.restore(desired)
        engine_status(desired, reply)


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv)>1 else 'start')
    except (Problem, engine.ControlError, OSError, http.client.HTTPException, ValueError) as exc:
        sys.exit(str(exc) if isinstance(exc,(Problem, engine.ControlError)) else 'Check the local port and private folder permissions')


"""Bounded, unencrypted VOD playlists. Never hand a playlist to a media tool."""
from bisect import bisect_right
from contextlib import closing, nullcontext
from dataclasses import dataclass, replace
from itertools import chain, zip_longest
import hashlib
import heapq
import http.client
import json
import math
import os
import random
import re
import socket
import ssl
import stat
import struct
import subprocess
import tempfile
import threading
import time
from urllib.parse import urljoin, urlsplit
import zlib

MAX_PLAYLIST = 2 * 1024 * 1024
MAX_VARIANTS = 64
MAX_SEGMENTS = 10000
MAX_MEDIA = 32 * 1024**3
MAX_SECONDS = 12 * 3600
TS_HZ = 90_000
MAX_PACKET_SECONDS = 0.25
MAX_SOURCE_END_DIFFERENCE = 3.0
MAX_SOURCE_START_DIFFERENCE = 0.1
# MP4 edit lists can round starts to a millisecond.
CLOCK_ROUNDING = 0.0011
AAC_SAMPLES = 1024
MAX_VERIFIED_AAC_DRIFT = 0.002
MAX_AAC_JITTER_MS = 100
MAX_AAC_END_ERROR_MS = 10
MAX_HOSTS = 16
REVIEW_SECONDS = 600
DOMAIN = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}')


# Never echo arbitrary tag names, parameters or resource lines into a report.
REPORT_TAGS = frozenset(('EXT-X-'+name) for name in (
    'ALLOW-CACHE','BITRATE','BYTERANGE','CONTENT-STEERING','CUE-IN','CUE-OUT','DATERANGE',
    'DEFINE','DISCONTINUITY','DISCONTINUITY-SEQUENCE','ENDLIST','GAP','I-FRAME-STREAM-INF',
    'I-FRAMES-ONLY','INDEPENDENT-SEGMENTS','KEY','MAP','MEDIA','MEDIA-SEQUENCE','PART',
    'PART-INF','PLAYLIST-TYPE','PRELOAD-HINT','PROGRAM-DATE-TIME','RENDITION-REPORT',
    'SERVER-CONTROL','SESSION-DATA','SESSION-KEY','SKIP','START','STREAM-INF','TARGETDURATION',
    'VERSION')) | {'EXTINF','EXTM3U','unknown'}


class Problem(Exception):
    def __init__(self, message, **issue):
        super().__init__(message)
        self.issue = issue


class Denied(Problem):
    pass


def http_failure(response, message, **issue):
    """Carry a bounded server hint to the scheduler, never into the message."""
    status = response.status
    if status in (401,403,404,410,429,503):
        header = response.getheader('Retry-After')
        if isinstance(header,str) and 0<len(header)<=128 and header.isascii() and header.isprintable():
            issue['retryAfter'] = header
    error = Denied if status in (401,403,429) else Problem
    return error(message,status=status,**issue)


class ReservationError(Problem):
    """Keep the ticket queued for explicit resume after a storage problem."""


def address(value):
    if (not isinstance(value,str) or not value.isascii() or not value.isprintable()
            or len(value)>8192 or re.search(r'[\s\\#]',value)):
        raise Problem('Invalid media address',reason='invalid_address')
    try:
        return urlsplit(value)
    except ValueError:
        raise Problem('Invalid media address',reason='invalid_address') from None


def public_url(value, *, playlist=False):
    url = address(value)
    if (url.scheme!='https' or len(url.netloc)>253 or not DOMAIN.fullmatch(url.netloc)
            or url.netloc.endswith(('.local','.localhost','.internal','.home.arpa'))
            or url.path.lower().endswith('.mpd') or (not playlist and url.path.lower().endswith('.m3u8'))):
        raise Problem('Expected a public HTTPS video address on the standard port',reason='unsafe_address')
    return url


def resolve(base, value, *, playlist=False):
    part = address(value)
    if not value or '{$' in value or (part.scheme and not part.netloc) or value.startswith('///'):
        raise Problem('Invalid HLS reference',reason='invalid_reference')
    if not part.netloc and part.path and not part.path.startswith('/'):
        # urljoin drops empty path components in relative paths. A CDN may
        # serve /a//b and /a/b differently. The leading dot also keeps a
        # path beginning with // from being interpreted as a new authority.
        directory = urlsplit(base).path.rpartition('/')[0]
        value = '/.'+directory+'/'+value
    url = urljoin(base,value)
    public_url(url,playlist=playlist)
    if url == base:
        raise Problem('Recursive HLS reference',reason='recursive_reference')
    return url


@dataclass(frozen=True)
class Variant:
    height: int | None
    audio: str
    urls: tuple
    codec: str | None = None
    width: int | None = None
    fps: float | None = None
    average: int | None = None
    default: bool = False
    automatic: bool = False
    language: str = ''


@dataclass(frozen=True)
class SegmentURLs:
    # A short relative name can inherit almost 8 KiB from the playlist.
    # Share that prefix without resolving the address again during transfer.
    parts: tuple

    def __len__(self):
        return len(self.parts)

    def __getitem__(self, index):
        if isinstance(index,slice):
            return SegmentURLs(self.parts[index])
        prefix, tail = self.parts[index]
        return prefix+tail


@dataclass(frozen=True)
class Track:
    init: str
    segments: SegmentURLs
    duration: float


VIDEO_CODECS = {'avc1':'h264','avc3':'h264','hvc1':'hevc','hev1':'hevc','av01':'av1','vp09':'vp9','vp9':'vp9'}
CODECS = {'h264':'H.264','hevc':'HEVC','av1':'AV1','vp9':'VP9','aac':'AAC','opus':'Opus',
          'mp3':'MP3','ac3':'AC-3','eac3':'E-AC-3','unknown':'unknown'}

ATTRIBUTES = {
    '#EXT-X-STREAM-INF': {'BANDWIDTH','AVERAGE-BANDWIDTH','RESOLUTION','CODECS','FRAME-RATE',
                          'AUDIO','CLOSED-CAPTIONS','VIDEO-RANGE','HDCP-LEVEL','PROGRAM-ID','NAME'},
    '#EXT-X-I-FRAME-STREAM-INF': {'BANDWIDTH','AVERAGE-BANDWIDTH','RESOLUTION','CODECS','URI',
                                  'VIDEO','VIDEO-RANGE','HDCP-LEVEL','PROGRAM-ID','NAME'},
    '#EXT-X-MEDIA': {'TYPE','GROUP-ID','NAME','LANGUAGE','ASSOC-LANGUAGE','CHARACTERISTICS',
                     'DEFAULT','AUTOSELECT','CHANNELS','URI'},
    '#EXT-X-MAP': {'URI'}
}
# Recognizing a name in a diagnostic never authorizes using its resources.
REPORT_ATTRIBUTES = frozenset().union(*ATTRIBUTES.values(),{
    'BYTERANGE','SUBTITLES','VIDEO','FORCED','INSTREAM-ID','SCORE','PATHWAY-ID',
    'STABLE-VARIANT-ID','STABLE-RENDITION-ID','SUPPLEMENTAL-CODECS','ALLOWED-CPC',
    'REQ-VIDEO-LAYOUT','unknown'})
ATTRIBUTE = re.compile(r' *([A-Z0-9-]+) *= *("[^"]*"|[^",\s]+) *(?:,|$)')
ATTRIBUTE_NAME = re.compile(r' *([A-Z0-9-]+)')


def attributes(tag, value, number):
    def failure(kind, name):
        safe = name if name in REPORT_ATTRIBUTES else 'unknown'
        return Problem(f'{kind} HLS attribute · {safe} in {tag[1:]} on line {number}',
                       reason=kind.lower()+'_attribute',attribute=safe,tag=tag[1:],line=number)

    if not value:
        raise failure('Malformed','unknown')
    result = {}
    pos = 0
    while pos < len(value):
        match = ATTRIBUTE.match(value,pos)
        if not match:
            key = ATTRIBUTE_NAME.match(value,pos)
            raise failure('Malformed',key[1] if key else 'unknown')
        name, raw = match.groups()
        pos = match.end()
        if pos==len(value) and value.endswith(','):
            raise failure('Malformed',name)
        if name in result:
            raise failure('Duplicate',name)
        if name not in ATTRIBUTES[tag]:
            raise failure('Unsupported',name)
        # Legacy program numbers and display labels never identify a rendition.
        if name=='PROGRAM-ID' and not re.fullmatch('[0-9]{1,20}',raw):
            raise failure('Malformed',name)
        result[name] = raw.strip('"')
    return result


def parse(raw, base):
    public_url(base,playlist=True)
    if len(raw)>MAX_PLAYLIST:
        raise Problem('HLS playlist too large',reason='size_limit')
    try:
        lines = raw.decode('utf-8').replace('\r\n','\n').split('\n')
    except UnicodeError:
        raise Problem('Expected a UTF-8 HLS playlist',reason='invalid_utf8') from None
    if lines[0]!='#EXTM3U':
        raise Problem('Expected an HLS playlist',reason='invalid_header')
    streams, audio, segments = [], {}, []
    directory = base.partition('?')[0].rpartition('/')[0]+'/'

    def parts(url):
        return (directory,url[len(directory):]) if url.startswith(directory) else ('',url)

    seek_tracks = 0
    init = ''
    duration = 0
    pending = None
    end = False
    seen = set()
    for number,line in enumerate(lines[1:],2):
        if not line or (line.startswith('#') and not line.startswith('#EXT')):
            continue
        if not line.isprintable() or line.strip()!=line or end:
            raise Problem('Malformed HLS playlist',reason='malformed_playlist',line=number)
        tag, _, value = line.partition(':')
        if tag in ('#EXT-X-KEY','#EXT-X-SESSION-KEY'):
            if line=='#EXT-X-KEY:METHOD=NONE' and pending is None:
                seen.add(tag)
                continue
            raise Problem('Encrypted or keyed HLS is unsupported',reason='encrypted',tag=tag[1:],line=number)
        if not line.startswith('#'):
            if pending is None:
                raise Problem('Unrecognized HLS resource',reason='unexpected_resource',line=number)
            if isinstance(pending,dict):
                streams.append((pending,resolve(base,line,playlist=True)))
                if len(streams)>MAX_VARIANTS:
                    raise Problem('Too many HLS variants',reason='variant_limit',line=number)
            else:
                segments.append(parts(resolve(base,line)))
                duration += pending
                if len(segments)>MAX_SEGMENTS or duration>MAX_SECONDS:
                    raise Problem('HLS track exceeds segment or duration limit',reason='track_limit',line=number)
            pending = None
        elif pending is not None:
            raise Problem('Missing HLS resource',reason='missing_resource',line=number)
        elif tag in ('#EXT-X-STREAM-INF','#EXT-X-I-FRAME-STREAM-INF'):
            attrs = attributes(tag,value,number)
            if (not re.fullmatch('[1-9][0-9]{0,14}',attrs.get('BANDWIDTH','')) or
                    attrs.get('HDCP-LEVEL','NONE')!='NONE' or attrs.get('CLOSED-CAPTIONS','NONE')!='NONE'):
                raise Problem('Unsupported HLS variant',reason='unsupported_variant',tag=tag[1:],line=number)
            if tag=='#EXT-X-STREAM-INF':
                pending = attrs
            else:
                # RFC 8216 §4.3.4.3 carries a standalone seeking track. It
                # neither consumes a following URI nor offers a playable copy.
                seek_tracks += 1
                if seek_tracks>MAX_VARIANTS:
                    raise Problem('Too many HLS seeking tracks',reason='variant_limit',line=number)
                resolve(base,attrs.get('URI',''),playlist=True)
        elif tag=='#EXT-X-MEDIA':
            attrs = attributes(tag,value,number)
            group, name = attrs.get('GROUP-ID'), attrs.get('NAME')
            if (attrs.get('TYPE')!='AUDIO' or not group or not name or len(name)>100 or
                    (group,name) in audio or len(audio)>=MAX_VARIANTS):
                raise Problem('Unsupported or ambiguous HLS rendition',
                              reason='invalid_rendition',tag=tag[1:],line=number)
            src = resolve(base,attrs['URI'],playlist=True) if 'URI' in attrs else None
            audio[group,name] = (src,attrs)
        elif tag=='#EXT-X-MAP':
            if init or segments:
                raise Problem('Changing HLS initialization map',reason='changing_map',tag=tag[1:],line=number)
            init = resolve(base,attributes(tag,value,number).get('URI',''))
        elif tag=='#EXTINF':
            seconds, comma, _ = value.partition(',')
            if not comma or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,12})?',seconds) or float(seconds)<=0:
                raise Problem('Invalid HLS segment duration',reason='invalid_duration',tag=tag[1:],line=number)
            pending = float(seconds)
        elif line=='#EXT-X-ENDLIST':
            end = True
        elif line in ('#EXT-X-INDEPENDENT-SEGMENTS','#EXT-X-PLAYLIST-TYPE:VOD',
                      '#EXT-X-ALLOW-CACHE:YES','#EXT-X-ALLOW-CACHE:NO') or re.fullmatch(
                r'#EXT-X-(?:(?:VERSION|TARGETDURATION):[1-9][0-9]{0,9}|MEDIA-SEQUENCE:[0-9]{1,20})',line):
            if tag in seen:
                raise Problem('Duplicate HLS declaration',reason='duplicate_tag',tag=tag[1:],line=number)
            seen.add(tag)
        else:
            name = tag[1:] if tag[1:] in REPORT_TAGS else 'unknown'
            raise Problem(f'Unsupported HLS playlist feature · {name} on line {number}',
                          reason='unsupported_tag',tag=name,line=number)
    if pending is not None:
        raise Problem('Incomplete HLS playlist',reason='incomplete_playlist')
    if not streams and not audio and not seek_tracks:
        if not end or not segments or '#EXT-X-TARGETDURATION' not in seen:
            raise Problem('Expected a complete on-demand HLS playlist',reason='incomplete_vod')
        if len(set(segments))!=len(segments) or parts(init) in segments:
            raise Problem('Repeated HLS resource',reason='repeated_resource')
        return Track(init,SegmentURLs(tuple(segments)),duration)
    if init or segments or end or seen-{'#EXT-X-INDEPENDENT-SEGMENTS','#EXT-X-VERSION','#EXT-X-ALLOW-CACHE'}:
        raise Problem('Mixed master and media playlists',reason='mixed_playlist')
    variants = []
    for attrs, url in streams:
        size = re.fullmatch(r'([1-9][0-9]{0,4})x([1-9][0-9]{0,3})',attrs.get('RESOLUTION',''))
        if not size or int(size[2])>8640:
            continue
        codec = None
        if 'CODECS' in attrs:
            types = {c.strip().lower().split('.')[0] for c in attrs['CODECS'].split(',')}
            videos = {VIDEO_CODECS.get(c) for c in types-{'mp4a'}}
            if len(videos)!=1 or None in videos:
                continue
            codec = videos.pop()
        group = attrs.get('AUDIO')
        choices = [(name,*pair) for (key,name),pair in audio.items() if key==group] if group else [('Included',None,{})]
        if not choices or (len(choices)>1 and any(src is None for _,src,_ in choices)):
            raise Problem('Missing or ambiguous HLS audio',reason='missing_audio')
        fps = attrs.get('FRAME-RATE','')
        average = attrs.get('AVERAGE-BANDWIDTH','')
        rate = float(fps) if re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,6})?',fps) else None
        bitrate = int(average) if re.fullmatch('[1-9][0-9]{0,14}',average) else None
        # Keep the declared orientation until review can compare the player's label.
        width,height = map(int,size.groups())
        for name, src, meta in choices:
            if src==url or len(variants)>=MAX_VARIANTS:
                raise Problem('Invalid audio or too many HLS choices',reason='invalid_choices')
            lang = meta.get('LANGUAGE','')
            variants.append(Variant(height,name,(url,src) if src else (url,),codec,width,rate or None,bitrate,
                                    meta.get('DEFAULT')=='YES',meta.get('AUTOSELECT')=='YES',
                                    lang if len(lang)<=64 else ''))
    if not variants:
        raise Problem('No supported HLS variant with a declared height',reason='no_variant')
    return sorted(variants,key=lambda item:-min(item.width,item.height))


@dataclass(frozen=True)
class Choice:
    video_id: str
    variant: Variant
    manifests: tuple
    hosts: tuple
    segments: int = 0
    origin: str | None = None
    retry_origin: str | None = None
    shared_hosts: tuple = ()
    segment_origin: str | None = None
    bound: bool = False
    # A conditional grant can be unused during review. Never treat it as a
    # list of hosts already authorized to receive headers on a new stream.
    refresh_policy: tuple = ()

    def rendition(self):
        # Tokens expire and rotate. Bind the approval separately to the actual
        # source, video, audio and sharing policy without exposing signed URLs.
        identity = (self.video_id,self.manifests[0][0],self.variant,self.origin,self.retry_origin,
                    self.shared_hosts,self.segment_origin,self.refresh_policy,
                    tuple(ref for ref in self.manifests if ref[0] in self.variant.urls))
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    def matches(self, rendition):
        return rendition==self.rendition() if self.bound else rendition is None

    def display(self, token):
        targets = set(self.hosts)
        targets.update(self.shared_hosts)
        if self.origin:
            # Include every playlist host that will be contacted again on download.
            targets.update(urlsplit(url).hostname for url,_ in self.manifests)
        return dict(choice=token, height=self.variant.height, audio=self.variant.audio,
                    codec=CODECS.get(self.variant.codec),
                    **(dict(rendition=self.rendition(),fps=self.variant.fps,average=self.variant.average,
                            videoCodec=self.variant.codec,default=self.variant.default,
                            automatic=self.variant.automatic,language=self.variant.language) if self.bound else {}),
                    hosts=sorted(targets), segments=self.segments, sharedHosts=list(self.shared_hosts))


def hosts(urls):
    names = set()
    for url in urls:
        names.add(urlsplit(url).hostname)
        if len(names)>MAX_HOSTS:
            raise Problem('Too many HLS media hosts',reason='host_limit')
    return tuple(sorted(names))


def decode_gzip(raw,*,limit=MAX_PLAYLIST,label='HLS playlist'):
    # Cap output during inflation. A second member or trailing data could
    # otherwise escape both the size check and the reviewed fingerprint.
    decoder = zlib.decompressobj(16+zlib.MAX_WBITS)
    try:
        text = decoder.decompress(raw,limit+1)
    except zlib.error:
        raise Problem(f'Invalid gzip {label}',reason='invalid_gzip') from None
    if len(text)>limit:
        raise Problem(f'{label} too large after decompression',reason='size_limit')
    if not decoder.eof or decoder.unused_data:
        raise Problem(f'Incomplete gzip {label} or extra data',reason='invalid_gzip')
    return text


def retry_pause():
    # One changed request only. Spread simultaneous tab checks over a short interval.
    time.sleep(random.uniform(.05,.25))


REQUEST_STAGES = {
    'master':'Master playlist', 'video_playlist':'Video playlist', 'audio_playlist':'Audio playlist',
    'video_init':'Video initialization', 'audio_init':'Audio initialization',
    'video_segment':'Video segment', 'audio_segment':'Audio segment'
}


class Client:
    """All requests use the same address-pinned TLS connection as direct files."""
    def __init__(self, connection, version, *, gate=lambda:None, seconds=40, origin=None, retry_origin=None,
                 retry410=False):
        if type(retry410) is not bool or (retry410 and not retry_origin):
            raise Problem('retry410 must be false or true with retryOrigin')
        self.retry410 = retry410
        if origin is not None and retry_origin is not None:
            raise Problem('Choose either pageOrigin or retryOrigin')
        for name,site in (('pageOrigin',origin),('retryOrigin',retry_origin)):
            if site is not None and site!='https://'+public_url(site,playlist=True).hostname:
                raise Problem(name+' must be a bare HTTPS origin without a path or query')
        self.origin = origin
        self.retry_origin = retry_origin
        self.shared_hosts = set()
        self.retries = 0
        self.transferring = False
        self.refused_urls = set()
        self.measure = nullcontext
        self.expired = lambda value: False
        self.reviewed_tracks = ()
        self.connection = connection
        self.version = version
        self.gate = gate
        self.deadline = time.monotonic()+seconds

    def check(self):
        self.gate()
        if time.monotonic()>=self.deadline:
            raise Problem('HLS request timed out',reason='request_timeout')

    def timeout(self, limit):
        return min(limit,max(.001,self.deadline-time.monotonic()))

    def site_for(self, host):
        return self.origin or (self.retry_origin if host in self.shared_hosts else None)

    def reviewed_media(self):
        for track in self.reviewed_tracks:
            yield from chain((track.init,) if track.init else (),track.segments)

    def includes_gone(self, gone):
        return bool(gone) and any((url,self.site_for(urlsplit(url).hostname)) in gone
                                  for url in self.reviewed_media())

    def get(self, value, *, playlist=False, consume=None, stage=None, parent=None, segment=None):
        if value in self.refused_urls:
            raise Problem('Previously refused media address')
        url = public_url(value,playlist=playlist)
        site = self.site_for(url.hostname)
        if self.transferring and self.expired(value):
            raise Problem('Signed HLS link expired',reason='expired',status=410,stage=stage)
        try:
            try:
                return self.request(url, value, playlist, consume, site)
            except (ConnectionError, TimeoutError, socket.gaierror, ssl.SSLError, http.client.HTTPException) as exc:
                reason = 'request_timeout' if isinstance(exc,TimeoutError) else 'request_failed'
                raise Problem('HLS connection interrupted',reason=reason) from None
        except Problem as exc:
            if exc.issue.get('stage')=='verification':
                # The request that proves a repeated prefix can finish after
                # the fragment containing the original defect.
                raise
            if exc.issue.get('status') in (401,403,404,410):
                # Never echo a signed URL through issue, events or history.
                exc.media = (value,site)
            if stage:
                # Attach context to this request's exception. A parallel
                # reader can finish first or fail on a different resource.
                source = urlsplit(parent)
                exc.issue.update(stage=stage,sentOrigin=bool(site),otherHost=url.hostname!=source.hostname,
                                 hasQuery=bool(url.query),playlistQuery=bool(source.query))
                if segment is not None:
                    exc.issue['segment'] = segment
                status = exc.issue.get('status')
                if status in (404,410):
                    label = REQUEST_STAGES[stage]+(f' {segment}' if segment is not None else '')
                    detail = 'not found' if status==404 else 'link is gone'
                    exc.args = (f'HTTP {status} · {label} {detail}',)
                    raise
            if (not self.retry_origin or site or not playlist or self.transferring
                    or exc.issue.get('status')!=412):
                raise
        retry_pause()
        self.check()
        self.retries += 1
        self.shared_hosts.add(url.hostname)
        return self.request(url, value, playlist, consume, self.retry_origin)

    def request(self, url, value, playlist, consume, site):
        self.check()
        with self.measure('requestSetupMs'):
            client = self.connection(url.hostname,timeout=self.timeout(10 if playlist else 30))
        try:
            target = (url.path or '/') + ('?'+url.query if url.query else '')
            headers = {'User-Agent':'TubePocket/'+self.version,
                       'Accept-Encoding':'gzip, identity' if playlist else 'identity'}
            if site:
                headers.update(Origin=site,Referer=site+'/')
            with self.measure('requestSetupMs'):
                client.request('GET',target,headers=headers)
                response = client.getresponse()
            status = response.status
            if status in (401,403,429):
                raise http_failure(response,f'HTTP {status}. HLS request denied',reason='denied')
            if status==412:
                raise Problem('HTTP 412 · Precondition failed. The server rejected this stream request. '
                              'Choose another source.',reason='http_error',status=status)
            if status==410:
                raise http_failure(response,'HTTP 410 · Link is gone. Reload the video page for a fresh link.',
                                   reason='http_error')
            if 300<=status<400:
                raise Problem(f'HTTP {status}. HLS redirects are unsupported',reason='redirect',status=status)
            if status==206 or response.getheader('Content-Range') is not None:
                raise Problem(f'HTTP {status}. Expected a complete HLS response',reason='partial',status=status)
            if status!=200:
                raise http_failure(response,f'HTTP {status}. HLS request failed',reason='http_error')
            encoding = response.getheader('Content-Encoding','identity').lower()
            if encoding!='identity' and not (playlist and encoding=='gzip'):
                kind = encoding if encoding in ('br','deflate','zstd','gzip') else 'unknown'
                raise Problem(f'Unsupported HLS compression · {kind}',reason='encoding',encoding=kind,status=status)
            size = response.getheader('Content-Length')
            if size is not None:
                if not re.fullmatch('[0-9]{1,12}',size) or response.getheader('Transfer-Encoding') or int(size)<=0:
                    raise Problem('Invalid HLS response length',reason='invalid_length')
                size = int(size)
            if not playlist:
                if not size:
                    raise Problem('No reliable HLS segment length')
                return consume(response,size)
            if size and size>MAX_PLAYLIST:
                raise Problem('HLS playlist too large',reason='size_limit')
            raw = bytearray()
            while len(raw)<=MAX_PLAYLIST and (not size or len(raw)<size):
                self.check()
                with self.measure('networkReadMs'):
                    block = response.read1(min(65536,MAX_PLAYLIST+1-len(raw)))
                if not block:
                    break
                raw.extend(block)
            self.check()
            if size and len(raw)!=size:
                raise Problem('Incomplete HLS playlist',reason='incomplete_playlist')
            if encoding=='gzip':
                raw = decode_gzip(raw)
            return parse(raw,value), (value,hashlib.sha256(raw).digest())
        finally:
            client.close()

    def sharing(self):
        # A site accepted for one playlist host must not reach other CDNs.
        return dict(origin=self.origin,shared_hosts=tuple(sorted(self.shared_hosts)),
                    retry_origin=self.retry_origin if self.shared_hosts else None)

    def restore(self,choice):
        if choice.origin!=self.origin or (choice.shared_hosts and choice.retry_origin!=self.retry_origin):
            raise Problem('Site sharing changed. Check the stream again')
        self.shared_hosts = set(choice.shared_hosts)

    def review(self, video_id, url, height, *, master_id=None):
        self.shared_hosts.clear()
        self.reviewed_tracks = ()
        if height is not None and (type(height) is not int or not 1<=height<=8640):
            raise Problem('HLS height must be an integer from 1 to 8640 or null',reason='no_height')
        result, ref = self.get(url,playlist=True)
        if isinstance(result,Track):
            # A standalone playlist can omit resolution. Submission then needs
            # the same individual approval as an unlabeled direct file.
            variant = Variant(height,'Included',(url,))
            return [self.confirmed(video_id,variant,(ref,),[result])]
        # A player can label a 500x1080 portrait stream as 1080p. Trust that
        # label only for a single matching resolution, including audio alternatives.
        # Otherwise keep the short edge as quality and the long edge for verification.
        if len({(v.width,v.height) for v in result})!=1 or height!=result[0].height:
            result=[replace(v,height=v.width,width=v.height) if v.width<v.height else v for v in result]
        # Only a declared master can represent the single player's
        # qualities. A standalone playback hint keeps its exact identity.
        return [Choice(master_id or video_id,v,(ref,),hosts(v.urls),**self.sharing()) for v in result]

    def confirm(self, choice):
        self.restore(choice)
        refs = list(choice.manifests)
        tracks = []
        for url in choice.variant.urls:
            track, ref = self.get(url,playlist=True)
            if not isinstance(track,Track):
                raise Problem('Nested HLS masters are unsupported',reason='nested_master')
            refs.append(ref)
            tracks.append(track)
        return self.confirmed(choice.video_id,choice.variant,tuple(refs),tracks)

    def confirmed(self, video_id, variant, refs, tracks):
        if len(tracks)==2 and abs(round(tracks[0].duration-tracks[1].duration,6))>MAX_SOURCE_END_DIFFERENCE:
            raise Problem('HLS audio and video lengths differ',reason='track_mismatch')
        self.reviewed_tracks = tracks
        if {url for url,_ in refs}.intersection(self.reviewed_media()):
            raise Problem('Recursive HLS resource',reason='recursive_reference')
        # Only the video playlist's own host can receive the optional
        # first-segment retry. An initialization file already transfers bytes.
        host = urlsplit(variant.urls[0]).hostname
        eligible = (self.retry410 and not tracks[0].init and not self.site_for(host)
                    and urlsplit(tracks[0].segments[0]).hostname==host)
        return Choice(video_id,variant,refs,hosts(self.reviewed_media()),sum(len(t.segments) for t in tracks),
                      segment_origin=self.retry_origin if eligible else None,
                      refresh_policy=(self.retry_origin,self.retry410) if self.retry_origin else (),
                      **self.sharing())

    def retry_first_segment(self, failure, address, site):
        issue=failure.issue
        if (not site or issue.get('status')!=410 or issue.get('stage')!='video_segment'
                or issue.get('segment')!=1 or issue.get('sentOrigin') or issue.get('otherHost')):
            return False
        retry_pause()
        self.check()
        self.retry_origin=site
        self.shared_hosts.add(urlsplit(address).hostname)
        return True

    def recheck(self, choice):
        self.restore(choice)
        self.transferring = True
        tracks = []
        for expected in choice.manifests:
            stage = ('master' if expected[0] not in choice.variant.urls else
                     'video_playlist' if expected[0]==choice.variant.urls[0] else 'audio_playlist')
            result, ref = self.get(expected[0],playlist=True,stage=stage,parent=choice.manifests[0][0])
            if ref!=expected:
                raise Problem(REQUEST_STAGES[stage]+' changed. Check the stream again',
                              reason='playlist_changed',stage=stage)
            if isinstance(result,Track):
                tracks.append(result)
        self.reviewed_tracks = tracks
        return tracks


def capacity(path, required):
    disk = os.statvfs(path.parent)
    if required>disk.f_bavail*disk.f_frsize:
        raise ReservationError('HLS needs space for the source tracks and assembled MP4')


def track_format(path, track):
    if not track.init:
        return 'mpegts'
    # An EXT-X-MAP can also contain the TS program tables (RFC 8216
    # section 3.2). Check the sync bytes without enabling format guessing.
    with path.open('rb') as src:
        header = src.read(377)
    if header[4:8]!=b'ftyp' and header[::188]==b'\x47'*3:
        return 'mpegts'
    return 'mov'


def sample_segment(path, fmt):
    # A partial probe is a queue hint only. Pipe a bounded prefix so the
    # demuxer cannot open other paths, and let final verification decide.
    try:
        with path.open('rb') as track:
            prefix = track.read(4*1024*1024)
        result = subprocess.check_output([
            '/usr/bin/ffprobe','-v','error','-protocol_whitelist','pipe','-format_whitelist',fmt,
            '-f',fmt,'-max_streams','16','-show_entries','stream=codec_type,height:stream_disposition=attached_pic',
            '-of','json','pipe:0'],input=prefix,timeout=3,stderr=subprocess.DEVNULL)
        streams = json.loads(result)['streams']
        videos = [s for s in streams if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')]
        audio = any(s.get('codec_type')=='audio' for s in streams)
        if not videos and audio:
            return dict(height=None,audio=True)
        if len(videos)==1:
            height = videos[0].get('height')
            if type(height) is int and 1<=height<=8640:
                return dict(height=height,audio=audio)
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError):
        pass
    return None


def check_prefix(client, output, pieces):
    # A same-size edit is enough to corrupt a remux. Verify each complete
    # response, including initialization, before using the downloaded track.
    def changed():
        return Problem('Partial HLS track changed. Restart the download',reason='checkpoint_changed')

    info = os.fstat(output.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=pieces[-1][0]:
        raise changed()
    for end,expected in pieces:
        digest = hashlib.sha256()
        while output.tell()<end:
            client.check()
            data = output.read(min(end-output.tell(),1024*1024))
            if not data:
                raise changed()
            digest.update(data)
        if digest.digest()!=expected:
            raise changed()


def interrupted(issue):
    return (issue.get('reason') in ('request_failed','request_timeout','incomplete_segment','incomplete_playlist')
            or issue.get('status')==408 or 500<=issue.get('status',0)<600)


def retain_prefix(issue):
    # An in-place renewal may still have the identical reviewed manifest.
    return interrupted(issue) or issue.get('status') in (401,403,404,410,429)


def remember_rejected_prefix(job,tracks,error):
    # Signed aliases may change every path. Only a measured defect in the
    # original fragmented MP4 is conclusive from a prefix. Include the next
    # fragment too, since a demuxer can infer durations from the next DTS.
    if not getattr(error,'bad_fragment',False):
        return
    index = len(tracks)-1 if error.issue['track']=='audio' else 0
    count = error.issue['segment']+2
    parts = job.get('checkpoints',{}).get(index,())
    if tracks[index].init and count<=len(parts):
        key = len(tracks),index,count
        job.setdefault('rejectedPrefixes',{}).setdefault(key,{})[tuple(parts[:count])] = str(error),error.issue


def download_track(client, job, stage, pacer, reserve, track, path, track_index):
    # Only allocating a file range needs playlist order. Each worker writes
    # its own range, even when later requests finish first.
    projection = 'projectedBytes' if track_index==len(job['hls'].variant.urls)-1 else 'projectedVideoBytes'
    job.pop('projectedVideoBytes',None)
    changed = threading.Condition()
    meter = job['meter']
    kind = 'audio' if track_index else 'video'
    meter.select_track('main' if len(job['hls'].variant.urls)==1 else kind)
    pieces = job.setdefault('checkpoints',{}).setdefault(track_index,[])
    first = -1 if track.init else 0
    turn = first+len(pieces)
    offset = pieces[-1][0] if pieces else 0
    base = job['received']-offset
    completed = {}
    failure = None
    skip = max(0,turn)
    readers = 1  # Initialization and first-segment probes run alone.
    pending = iter(enumerate(track.segments[skip:],skip))

    def consume(index, response, size):
        nonlocal turn,offset
        with meter.measure('coordinationMs'), changed:
            changed.wait_for(lambda: index==turn or failure is not None)
            if failure is not None:
                return
        client.check()
        start = offset
        end = start+size
        planned = base+end
        if planned>MAX_MEDIA:
            raise Problem('HLS download exceeds the media size limit')
        # Include other workers' unfinished ranges and the assembled copy.
        # Preallocated ranges already reduce free space before reads finish.
        allocated = base+start if reserve else job['received']
        capacity(stage,2*planned-allocated)
        if reserve:
            with meter.measure('diskWriteMs'):
                reserve(output,start,end)
        with changed:
            offset = end
            turn += 1
            # Headers arrive in playlist order here, even with overlapping reads.
            # Include known ranges exactly once. Never extrapolate init data
            # or use video lengths to guess the size of a separate audio track.
            if index>=0:
                init_bytes = pieces[0][0] if track.init else 0
                unseen = len(track.segments)-turn
                job[projection] = planned+round((end-init_bytes)*unseen/turn)
            changed.notify_all()
        digest = hashlib.sha256()
        while size:
            client.check()
            count, delay = pacer.reserve(size,readers)
            with meter.measure('pacingMs'):
                if job['cancel'].wait(delay):
                    raise Problem('Cancelled')
            # Short TLS reads must not charge the unused part of this slice again.
            while count:
                client.check()
                with meter.measure('networkReadMs'):
                    part = response.read1(count)
                if not part or len(part)>count:
                    raise Problem('Incomplete HLS segment',reason='incomplete_segment')
                with meter.measure('diskWriteMs'):
                    if os.pwrite(output.fileno(),part,start)!=len(part):
                        raise Problem('Incomplete HLS segment',reason='incomplete_segment')
                digest.update(part)
                start += len(part)
                count -= len(part)
                size -= len(part)
                with changed:
                    job['received'] += len(part)
                    meter.record(job['received'])
        with changed:
            # A later worker can finish before an earlier response fails.
            # Only the contiguous prefix can be reused on the next attempt.
            completed[index] = (end,digest.digest())
            while first+len(pieces) in completed:
                pieces.append(completed.pop(first+len(pieces)))
                if track.init and job.get('rejectedPrefixes'):
                    key = len(job['hls'].variant.urls),track_index,len(pieces)
                    failures = job['rejectedPrefixes'].get(key)
                    if failures and tuple(pieces) in failures:
                        message,issue = failures[tuple(pieces)]
                        raise Problem('Alternative has the same rejected fragment · '+message,**dict(issue,stage='verification'))
            if index>=0:
                job['segmentsDone'] += 1

    def fetch(index,url):
        with meter.reader():
            client.get(url,consume=lambda response,size:consume(index,response,size),
                       stage=kind+('_init' if index<0 else '_segment'),
                       parent=job['hls'].variant.urls[track_index],segment=index+1 if index>=0 else None)

    # Simultaneous errors consume one attempt. A denial must outrank a
    # sibling's timeout, and every reader's requested wait still applies.
    waits = []
    refused = set()
    def priority(exc):
        status = exc.issue.get('status') if isinstance(exc,Problem) else None
        return {401:3,403:3,429:2,503:1}.get(status,0)

    def stop(exc):
        nonlocal failure
        with changed:
            if isinstance(exc,Problem):
                if header:=exc.issue.get('retryAfter'):
                    waits.append(header)
                if exc.issue.get('status') in (401,403) and hasattr(exc,'media'):
                    refused.add(exc.media[0])
            if failure is None or priority(exc)>priority(failure):
                failure = exc
            # Wake workers waiting for a header or paused by the owner.
            # Do not cancel the ticket. Storage errors must remain retryable.
            job['segmentFailed'] = True
            changed.notify_all()

    def worker():
        try:
            while True:
                with changed:
                    task = next(pending,None) if failure is None else None
                if task is None:
                    return
                fetch(*task)
        except Exception as exc:
            stop(exc)

    mode = 'r+b' if pieces else 'xb'
    with open(path,mode,buffering=0,opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW,0o600)) as output:
        if pieces:
            check_prefix(client,output,pieces)
        if turn<0:
            try:
                fetch(-1,track.init)
            except Problem as exc:
                if retain_prefix(exc.issue):
                    path.unlink()
                    job['received'] = base
                raise
        retry_site = job['hls'].segment_origin if track_index==0 and not job['received'] else None
        sample = job['height'] is None and not job['segmentsDone']
        if retry_site or sample:
            # Resolve the first request before starting parallel readers. A
            # later segment cannot trigger disclosure or race a successful GET.
            task = next(pending)
            try:
                fetch(*task)
            except Problem as exc:
                if job['received'] or not client.retry_first_segment(exc,task[1],retry_site):
                    raise
                job['retried410'] = True
                fetch(*task)
            if sample:
                client.check()
                job['sample'] = sample_segment(path,track_format(path,track))
        # Keep a fixed number of readers, not one queued task per segment.
        readers = min(job['hlsParallel'],len(track.segments)-turn)
        threads = []
        try:
            for _ in range(readers-1):
                thread = threading.Thread(target=worker)
                thread.start()
                threads.append(thread)
            worker()
        except RuntimeError:
            stop(Problem('Could not start HLS reader. Reduce Settings → Queue & speed → Advanced → Stream segments per video'))
        finally:
            for thread in threads:
                thread.join()
            job.pop('segmentFailed',None)
        if isinstance(failure,Problem) and retain_prefix(failure.issue):
            # Release partially written ranges and any preallocated tail
            # only after the last writer has stopped.
            retained = pieces[-1][0] if pieces else 0
            with meter.measure('diskWriteMs'):
                output.truncate(retained)
            if not pieces:
                path.unlink()
            job['received'] = base+retained
            job['segmentsDone'] -= sum(i>=0 for i in completed)
        if failure is not None:
            if isinstance(failure,Problem):
                failure.retry_after_headers = tuple(waits)
                failure.refused_media = refused
            raise failure


ASSEMBLY_ERRORS = {
    'missing_audio':'no audio track found. Choose a stream with audio',
    'missing_video':'no video track found. Choose a video playlist',
    'format':'FFmpeg could not read the downloaded media. Try another stream',
    'timing':'invalid packet timestamps. Try another quality',
    'corrupt':'FFmpeg reported damaged media. Try another stream',
    'codec':'FFmpeg could not copy this codec into MP4. Try another quality',
    'space':'insufficient storage for the MP4. Free space before restarting',
    'access':'FFmpeg could not access the temporary files. Check folder permissions',
    'launch':'could not start FFmpeg. Check /usr/bin/ffmpeg',
    'timeout':'FFmpeg exceeded the 10 minute assembly limit',
    'unknown':'FFmpeg failed. Try another quality or stream',
}


def assembly_error(stderr):
    # FFmpeg diagnostics can contain paths, addresses and embedded metadata.
    # Only report categories from this fixed vocabulary.
    text = (stderr or b'').lower()
    if b'matches no streams' in text:
        if b'0:v' in text:
            return 'missing_video'
        if b'0:a' in text or b'1:a' in text:
            return 'missing_audio'
    for kind,patterns in (
        ('space',(b'no space left',b'disk quota exceeded')),
        ('access',(b'permission denied',b'read-only file system')),
        ('timing',(b'non-monoton',b'non monoton',b'invalid dts',b'invalid pts',b'timestamps are unset')),
        ('corrupt',(b'packet corrupt',b'corrupt input packet',b'corrupt decoded frame')),
        ('codec',(b'codec not currently supported',b'could not find tag for codec',b'malformed aac')),
        ('format',(b'invalid data found',b'moov atom not found',b'could not find codec parameters')),
    ):
        if any(p in text for p in patterns):
            return kind
    return 'unknown'


def run_assembly(args):
    # Drain stderr without accumulating an unbounded error log or putting
    # the raw text on disk. Keep the beginning and the final error.
    with subprocess.Popen(args,stderr=subprocess.PIPE) as proc:
        def expire():
            expired.set()
            proc.kill()
        expired = threading.Event()
        timer = threading.Timer(600,expire)
        try:
            timer.start()
            head = proc.stderr.read(8192)
            tail = b''
            while block := proc.stderr.read(8192):
                tail = (tail+block)[-8192:]
            code = proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
        if expired.is_set():
            raise subprocess.TimeoutExpired(args,600)
        if code:
            raise subprocess.CalledProcessError(code,args,stderr=head+tail)


def aac_rate(args, path):
    try:
        raw = subprocess.check_output([*args,'-select_streams','a','-show_entries',
                                       'stream=codec_name,sample_rate,time_base','-of','json',path],
                                      timeout=10,stderr=subprocess.DEVNULL)
        audio, = json.loads(raw)['streams']
        rate = int(audio['sample_rate'])
        if audio['codec_name']=='aac' and audio['time_base']==f'1/{TS_HZ}' and 8000<=rate<=96000:
            return rate
    except subprocess.TimeoutExpired:
        raise processing_timeout() from None
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        pass
    return None


@dataclass
class AACClock:
    rate: int
    first: int = 0
    count: int = 0
    peak: int = 0
    error: int = 0
    groups: int = 0
    start_shift_ticks: int = 0

    two_frame_start: bool = False
    low: int = 0
    high: int = 0

    def observe(self, dts):
        # A frame can span a fractional number of ticks, so never sum
        # rounded packet durations.
        if not self.count:
            self.first = dts
        self.error = dts-self.first-round(self.count*AAC_SAMPLES*TS_HZ/self.rate)
        if abs(self.error)>abs(self.peak):
            self.peak = self.error
        self.count += 1

    def observe_transport(self, dts, position, segment, prior):
        prior_peak = self.peak
        self.observe(dts)
        if position!=b'N/A':
            self.groups += 1
            # A late first PES shifts every frame in that group. Infer its
            # start only from a backward step at the next PES in segment one.
            if self.groups==2 and segment==0 and dts<=prior[1] and abs(prior_peak)<=1:
                self.start_shift_ticks = self.error
                self.two_frame_start = self.rate==48000 and self.error==-3840
                self.low = self.high = self.error
        if self.two_frame_start:
            self.low=min(self.low,self.error)
            self.high=max(self.high,self.error)
        # Every remaining packet must confirm the shift. Fractional frame
        # lengths can round the inferred start by one transport tick.
        if abs(self.error-self.start_shift_ticks)>1:
            self.start_shift_ticks = 0

    def fits(self, detail):
        if abs(self.peak)<=TS_HZ*MAX_SECONDS:
            detail.update(aacRateHz=self.rate,aacPeakMs=round(self.peak*1000/TS_HZ),
                          aacEndMs=round(self.error*1000/TS_HZ))
        # A lost or extra frame can leave a persistent offset even when
        # the largest individual jump looks harmless.
        return (abs(self.peak)*1000<=MAX_AAC_JITTER_MS*TS_HZ and
                abs(self.error-self.start_shift_ticks)*1000<=MAX_AAC_END_ERROR_MS*TS_HZ)


@dataclass(frozen=True)
class ClockRepair:
    mode: str
    first: int = 0
    frames: int = 0
    start_shift_ticks: int = 0


def clock_repair(lines, ends, detail, check, rate=None):
    # MPEG-TS uses a 90 kHz clock. The first packet of a PES has a
    # position, later audio packets may have none. Track audio jitter
    # separately from clock resets that must occur on BOTH tracks.
    previous = {}
    jumps = {}
    interior = False
    aac = AACClock(rate) if rate else None
    candidate = AACClock(48000) if rate==44100 else None
    video_start = None
    for number,line in enumerate(lines):
        if number%1024==0:
            check()
        if not line.startswith((b'video,',b'audio,')):
            continue
        kind,stream,start,length,position,*_ = line.strip().split(b',')
        dts,span = int(start),int(length)
        if not 0<span<=TS_HZ*MAX_PACKET_SECONDS:
            return None
        prior = previous.get(kind)
        if position==b'N/A':
            if not prior:
                return None
            index = prior[3]
        else:
            offset = int(position)
            if not 0<=offset<ends[-1]:
                return None
            index = bisect_right(ends,offset)
        if kind==b'audio' and aac:
            if abs(span*rate-AAC_SAMPLES*TS_HZ)>rate:
                aac = candidate = None
            else:
                aac.observe_transport(dts,position,index,prior)
                if candidate:
                    candidate.observe(dts)
        if kind==b'video':
            if video_start is None:
                video_start = dts
            elif abs(dts-prior[1]-prior[2])>TS_HZ//100:
                candidate = None
        if prior:
            old_stream,last,duration,part = prior
            if stream!=old_stream or index not in (part,part+1):
                return None
            if dts<=last:
                shift = last+duration-dts
                if not detail:
                    detail.update(track=kind.decode('ascii'),segment=index+1)
                    if shift<=TS_HZ*MAX_SECONDS:
                        detail['deltaMs'] = -round(shift*1000/TS_HZ)
                if shift>TS_HZ*MAX_SECONDS:
                    return None
                interior |= index==part
                jumps.setdefault(index,{})[kind] = (shift,duration)
        elif index:
            return None
        previous[kind] = stream,dts,span,index
    if not jumps or len(previous)!=2 or any(row[3]!=len(ends)-1 for row in previous.values()):
        return None
    if aac and not any(b'video' in pair for pair in jumps.values()):
        if aac.fits(detail):
            return ClockRepair('aac',start_shift_ticks=aac.start_shift_ticks)
        # A two-frame PES start overlap can coexist with sub-frame timestamp
        # rounding. Require sustained evidence and a tight final clock. A whole
        # missing frame or a later reset invalidates this reconstruction.
        if (aac.two_frame_start and aac.groups>=10 and aac.high-aac.low<1920
                and abs(aac.error+3840)<=90 and abs(aac.low+3840)<=90):
            return ClockRepair('aac',start_shift_ticks=-3840)
        # A wrong frequency index causes sustained drift at a fixed slope.
        # Require a full second of disagreement and independently check the
        # alternative against every packet and the video decode timeline.
        if candidate and aac.error<=-TS_HZ:
            _,last,span,_ = previous[b'video']
            length = last+span-video_start
            ticks = candidate.count*AAC_SAMPLES*TS_HZ//candidate.rate
            if abs(candidate.peak)<=TS_HZ*MAX_SECONDS:
                detail['aac48PeakMs'] = round(candidate.peak*1000/TS_HZ)
            if max(abs(candidate.peak),abs(length-ticks))*1000<=MAX_AAC_JITTER_MS*TS_HZ:
                return ClockRepair('rate',candidate.first,candidate.count)
        return None
    if interior:
        return None
    drift = 0
    for index in sorted(jumps):
        pair = jumps[index]
        if len(pair)!=2:
            return None
        video,vspan = pair[b'video']
        audio,aspan = pair[b'audio']
        # Each track can round the cut by one packet. Do not let small
        # offsets accumulate across a long recording.
        drift += video-audio
        if max(abs(video-audio),abs(drift))>min(vspan+aspan,TS_HZ*MAX_PACKET_SECONDS):
            return None
    return ClockRepair('segments')


def processing_timeout():
    return Problem('Local media processing timed out. Check storage and system load before retrying.',
                   reason='processing_timeout',stage='verification')


def packet_timer(proc):
    # EOF after a deadline kill is not evidence of a truncated source.
    expired = threading.Event()
    def expire():
        expired.set()
        proc.kill()
    return threading.Timer(120,expire),expired


def inspect_clocks(path, pieces, detail, check):
    args = ['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist','mpegts',
            '-f','mpegts','-max_streams','16']
    rate = aac_rate(args,path)
    check()
    args.extend(['-show_entries','packet=codec_type,stream_index,dts,duration,pos','-of','csv=p=0',path])
    try:
        with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
            timer,expired = packet_timer(proc)
            try:
                timer.start()
                ends = [end for end,_ in pieces]
                repair = clock_repair(proc.stdout,ends,detail,check,rate)
                if repair and proc.wait(timeout=10)==0:
                    return repair
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
                if expired.is_set():
                    raise processing_timeout()
    except subprocess.TimeoutExpired:
        raise processing_timeout() from None
    except (OSError,ValueError,subprocess.SubprocessError):
        return None


def correct_adts(source, output, frames, check):
    # Only rewrite the four-bit frequency index on complete, consistent
    # AAC-LC frames without CRC or multiple raw blocks. Never edit a track.
    channels = None
    for index in range(frames):
        if index%256==0:
            check()
        header = bytearray(source.read(7))
        # AAC-LC profile 1, frequency index 4 (44.1 kHz) becomes 3 (48 kHz).
        if (len(header)!=7 or header[0]!=255 or header[1] not in (0xf1,0xf9) or
                header[2]>>6!=1 or (header[2]>>2)&15!=4 or header[6]&3):
            return False
        config = ((header[2]&1)<<2)|(header[3]>>6)
        length = (int.from_bytes(header[3:6],'big')>>5)&8191
        if config not in (1,2) or channels not in (None,config) or length<=7:
            return False
        channels = config
        payload = source.read(length-7)
        if len(payload)!=length-7:
            return False
        header[2] = (header[2]&0xc3)|(3<<2)
        output.write(header)
        output.write(payload)
    return frames>0 and not source.read(1)


def copy_rate_corrected_audio(inputs, output, frames, check):
    # Use the demuxer's packet boundaries. Scanning for sync bytes in
    # the transport stream could rewrite ordinary compressed payload.
    args = [*inputs,'-map','0:a:0','-c','copy','-bsf:a',f'setts=ts=N*{AAC_SAMPLES}/48000/TB',
            '-f','data','pipe:1']
    with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        timer,expired = packet_timer(proc)
        try:
            timer.start()
            if not correct_adts(proc.stdout,output,frames,check) or proc.wait(timeout=10):
                raise Problem('Could not verify AAC frame headers. Try another quality',
                              reason='assembly_failed',assembly='timing',stage='assembly',timingMode='rate')
            output.flush()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            if expired.is_set():
                raise processing_timeout()


def assemble(job, stage, inputs, tracks, check, timing):
    # Shift both tracks together. Resetting each input's start would mask
    # a missing lead-in on one track and move the audio out of sync.
    source = ['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror','-n','-copyts',*inputs]
    start = [*source,'-map','0:V','-map',f'{len(tracks)-1}:a','-c','copy']
    end = ['-avoid_negative_ts','make_zero','-map_metadata','-1','-map_chapters','-1','-f','mp4',stage]
    try:
        run_assembly(start+end)
        return
    except subprocess.CalledProcessError as exc:
        if assembly_error(exc.stderr)!='timing' or 'mov' in inputs:
            # A transport-clock correction has no proof for an MP4 fragment's decode clock.
            raise
    check()
    stage.unlink(missing_ok=True)
    repair = None
    if len(tracks)==1 and not tracks[0].init and len(tracks[0].segments)>1:
        repair = inspect_clocks(stage.with_name('track0'),job['checkpoints'][0],timing,check)
    mode = repair.mode if repair else 'packet'
    if timing:
        timing['timingMode'] = mode
    check()
    job['timingRetry'] = True
    if mode=='rate':
        with tempfile.NamedTemporaryFile(dir=stage.parent,prefix='audio-') as audio:
            copy_rate_corrected_audio(source,audio,repair.frames,check)
            capacity(stage,job['received'])
            check()
            # Raw ADTS starts at zero. Restore the first audio DTS relative
            # to the unmodified video, including any intentional lead-in.
            run_assembly([*source,'-itsoffset',f'{repair.first/TS_HZ:.9f}',
                          '-protocol_whitelist','file','-format_whitelist','aac','-f','aac','-i',audio.name,
                          '-map','0:V','-map','1:a:0','-c','copy',*end])
            job['aacFrames48'] = repair.frames
        return repair
    if mode=='aac':
        # Leave video untouched and keep the original audio lead or delay.
        step = f'+N*{AAC_SAMPLES}/SR/TB'
        if repair.start_shift_ticks:
            step += f'{repair.start_shift_ticks:+d}/{TS_HZ}/TB'
        run_assembly(start+['-bsf:a','setts=dts=STARTDTS'+step+':pts=STARTPTS'+step]+end)
        return repair
    if mode=='segments':
        # Carry each confirmed reset forward. Preserve the original spacing
        # and the presentation delay of every packet within each segment.
        delta = (r'if(gt(N\,0)\,PREV_OUTDTS-PREV_INDTS+'
                 r'if(lte(DTS\,PREV_INDTS)\,PREV_INDTS+PREV_INDURATION-DTS\,0)\,0)')
    else:
        # For other inputs advance a duplicate or at most one packet of
        # overlap. Move both timestamps together to preserve frame order.
        delta = (r'if(gt(N\,0)*gt(DURATION\,0)*between(PREV_OUTDTS-DTS\,0\,DURATION)'
                 r'\,PREV_OUTDTS+DURATION-DTS\,0)')
    correction = 'setts=dts=DTS+'+delta+':pts=PTS+'+delta
    run_assembly(start+['-bsf:v',correction,'-bsf:a',correction]+end)
    return repair or ClockRepair('packet')


def track_manifest(choice, index):
    return next((ref for ref in choice.manifests if ref[0]==choice.variant.urls[index]),None)


def video_request_scope(choice, track, client, playlist_site):
    # Only grants affecting the video belong in this key. In particular, a
    # first-segment retry can change the effective media headers after review.
    recipients = hosts(chain((track.init,) if track.init else (),track.segments))
    return playlist_site,choice.segment_origin,tuple((host,client.site_for(host)) for host in recipients)


@dataclass(frozen=True)
class CompleteVideo:
    manifest: tuple
    audio_manifest: tuple
    scope: tuple
    dimensions: tuple
    pieces: tuple

    def matches(self, choice):
        return (choice is not None and len(choice.variant.urls)==2
                and self.manifest==track_manifest(choice,0)
                and self.audio_manifest!=track_manifest(choice,1)
                and self.dimensions==(choice.variant.height,choice.variant.width,choice.variant.codec))

    def revalidate(self, path, client, track, scope):
        if self.scope!=scope or len(self.pieces)!=len(track.segments)+bool(track.init):
            return None
        try:
            stamp = SourceTiming.file_stamp(path)
            with open(path,'rb',buffering=0,opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW|os.O_NONBLOCK)) as video:
                info = os.fstat(video.fileno())
                if stamp[:2]!=(info.st_dev,info.st_ino):
                    return None
                check_prefix(client,video,self.pieces)
            if SourceTiming.file_stamp(path)==stamp:
                return stamp
        except OSError:
            return None
        except Problem as exc:
            if exc.issue.get('reason')!='checkpoint_changed':
                raise
        return None


def transfer(client, job, stage, pacer, *, reserve, recovery_started=None):
    if not job.get('checkpoints'):
        job.update(received=0,segmentsDone=0)
    job.pop('projectedBytes',None)
    job.pop('projectedVideoBytes',None)
    choice = job['hls']
    meter = job['meter']
    meter.begin_attempt('hls')
    client.measure = meter.measure
    tracks = client.recheck(choice)
    video_path = stage.with_name('track0')
    video_site = client.site_for(urlsplit(choice.variant.urls[0]).hostname)
    reused_stamp = None
    if job.get('retried410'):
        # A retained prefix resumes with the same media scope. Playlist
        # rechecks above still use their original headers.
        client.retry_origin = choice.segment_origin
        client.shared_hosts.add(urlsplit(choice.variant.urls[0]).hostname)
    if job.pop('videoReusePending',False):
        retained = job.pop('completeVideo')
        if len(tracks)==2 and retained.matches(choice):
            scope = video_request_scope(choice,tracks[0],client,video_site)
            reused_stamp = retained.revalidate(video_path,client,tracks[0],scope)
        if reused_stamp is None:
            video_path.unlink(missing_ok=True)
            job.pop('checkpoints',None)
        else:
            job.update(checkpoints={0:list(retained.pieces)},received=retained.pieces[-1][0],
                       segmentsDone=len(tracks[0].segments))
    job['state'] = 'Downloading'
    meter.begin(job['received'])
    if recovery_started:
        recovery_started(reused_stamp is not None)

    def check_reused_video():
        if reused_stamp is not None:
            try:
                if SourceTiming.file_stamp(video_path)==reused_stamp:
                    return
            except OSError:
                pass
            raise Problem('Reused video changed during download. Retry from the beginning',
                          reason='checkpoint_changed')

    inputs, formats = [], {}
    for index, track in enumerate(tracks):
        path = stage.with_name('track'+str(index))
        if index or reused_stamp is None:
            download_track(client,job,stage,pacer,reserve,track,path,index)
        if index==0 and len(tracks)==2:
            parts = job['checkpoints'][0]
            if len(parts)==len(track.segments)+bool(track.init):
                job['completeVideo'] = CompleteVideo(
                    track_manifest(choice,0),track_manifest(choice,1),
                    video_request_scope(choice,track,client,video_site),
                    (choice.variant.height,choice.variant.width,choice.variant.codec),tuple(parts))
        if index==len(tracks)-1 and job['segmentsDone']==job['hls'].segments:
            if complete:=job.get('transferComplete'):
                complete()
        fmt = track_format(path,track)
        formats['audioFormat' if index else 'videoFormat'] = fmt
        inputs.extend(['-protocol_whitelist','file','-format_whitelist',fmt,'-f',fmt,'-i',path])
    client.check()
    if not tracks or job['segmentsDone']!=job['hls'].segments:
        raise Problem('Incomplete HLS tracks')
    capacity(stage,job['received'])
    job['state'] = 'Assembling'
    if report:=job.get('reportStage'):
        report('assembly')
    timing = {}
    try:
        check_reused_video()
        repair = assemble(job,stage,inputs,tracks,client.check,timing)
        check_reused_video()
    except (OSError,subprocess.SubprocessError) as exc:
        check_reused_video()
        if isinstance(exc,subprocess.CalledProcessError):
            kind = assembly_error(exc.stderr)
            formats['ffmpegExit'] = exc.returncode
        else:
            kind = 'timeout' if isinstance(exc,subprocess.TimeoutExpired) else 'launch'
        if kind=='timing' and 'mov' in formats.values():
            for selector,idx in (('V:0',0),('a:0',len(tracks)-1)):
                ends = [end for end,_ in job['checkpoints'][idx][int(bool(tracks[idx].init)):]]
                try:
                    packet_timeline(stage.with_name('track'+str(idx)),formats['audioFormat' if idx else 'videoFormat'],
                                    selector,client.check,ends=ends,phase='original')
                except Problem as problem:
                    if (getattr(problem,'backward_dts',False) and len(tracks)==1 and tracks[0].init
                            and formats['videoFormat']=='mov'):
                        problem.fragment_source = stage,tracks[0],client
                    raise
        message = ASSEMBLY_ERRORS[kind]
        if kind=='timing' and timing:
            formats.update(timing)
            message += f" · {timing['track']} segment {timing['segment']}"
        raise Problem('Could not assemble HLS · '+message,
                      reason='assembly_failed',stage='assembly',assembly=kind,**formats) from None
    require_audio_proof = reused_stamp is not None or job.get('mediaRecovery',False)
    return SourceTiming(stage,tracks,formats,job['checkpoints'],client.check,require_audio_proof,repair)


def flagged_fragment_copy(stage,track,client,job):
    # Strict assembly stopped on a backwards decode clock. The muxer may
    # adjust timestamps in this separate copy. Require identical encoded
    # content and never send the copy through the verified-save path.
    source = stage.with_name('track0')
    output = stage.with_name('unverified.mp4')
    codec = job['hls'].variant.codec
    pieces = job['checkpoints'][0]
    if len(pieces)!=len(track.segments)+1:
        raise Problem('Missing fragments in the unverified source')
    with source.open('rb') as original:
        check_prefix(client,original,pieces)
    capacity(stage,pieces[-1][0])
    client.check()
    run_assembly(['/usr/bin/ffmpeg','-nostdin','-v','error','-n','-copyts',
                  '-protocol_whitelist','file','-format_whitelist','mov','-f','mov','-i',source,
                  '-map','0:V:0','-map','0:a:0','-c','copy','-avoid_negative_ts','make_zero',
                  '-map_metadata','-1','-map_chapters','-1','-f','mp4',output])
    client.check()
    audio_codec = playable_codecs(output)['audio']
    if (video_hash(source,'mov',codec)!=video_hash(output,'mov',codec)
            or audio_hash(source,'mov',audio_codec)!=audio_hash(output,'mov',audio_codec)):
        raise Problem('The unverified copy did not preserve all encoded content')
    return SourceTiming(output,[track],{'videoFormat':'mov'},job['checkpoints'],client.check,False)


def media_identity(track):
    # Signed aliases and master playlists can still supply the same failed segments.
    digest = hashlib.sha256()
    for url in chain((track.init,),track.segments):
        path,_,query = url.partition('?')
        # Preserve resource selectors, including encodings served by a shared path.
        volatile = {'sig','signature','token','expires','expiry','exp','expire','validto','policy','key-pair-id'}
        fields = [part for part in query.split('&') if part and part.partition('=')[0].lower() not in volatile]
        digest.update((path+'?'+'&'.join(fields)).encode('ascii')+b'\0')
    return digest.digest()


@dataclass
class PacketTimeline:
    frames: int = 0
    start: float = math.inf
    end: float = -math.inf
    gap: float = 0
    drift: float = 0
    segment: int = 0
    duration_error: float = 0
    last_span: float = 0
    raw_gap: float = 0
    raw_drift: float = 0


def packet_rows(path,fmt,selector,check,*,ends=(),all_segments=False,phase='assembled',
                allow_missing_span=False,ignore_editlist=False):
    """Stream packet measurements. Only source byte offsets can identify an HLS segment."""
    args = ['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist',fmt,
            '-f',fmt,'-select_streams',selector]
    if ignore_editlist:
        args.extend(['-ignore_editlist','1'])
    track = 'video' if selector=='V:0' else 'audio'
    fragment_audio = phase=='original' and fmt=='mov' and track=='audio'
    transport_audio = phase=='original' and fmt=='mpegts' and track=='audio'
    fields = 'packet=pts_time,dts_time,duration_time,pos'
    tick = None
    if fragment_audio:
        # FFprobe 6 can omit the first AAC span and substitute nominal frame
        # lengths for later ones. Compare consecutive DTS in the container clock.
        base = subprocess.check_output([*args,'-show_entries','stream=time_base','-of','csv=p=0',path],
                                       timeout=40,stderr=subprocess.DEVNULL)
        try:
            numerator,denominator = map(int,base.strip().split(b'/'))
            if min(numerator,denominator)<=0:
                raise ValueError
            tick = numerator/denominator
        except (ValueError,OverflowError):
            raise Problem('Invalid audio time base',reason='packet_timing',track=track) from None
    elif transport_audio:
        tick = 1/TS_HZ
    if tick is not None:
        fields = 'packet=pts,dts,duration,pos'
    args.extend(['-show_entries',fields,'-of','csv=p=0',path])
    pending = None
    segment = 0
    packet = 0
    prior = None

    def failed(field,value,rule,*,previous=False):
        index = prior_segment if previous else segment
        number = packet-1 if previous else packet
        where = f' segment {index+1}' if ends else ''
        issue = dict(reason='packet_timing',track=track)
        if ends:
            issue['segment'] = index+1
        error = Problem(f'{track.title()}{where} packet {number} · {field} {rule}',**issue)
        error.bad_fragment = (phase=='original' and fmt=='mov' and bool(ends) and field in ('dts','duration')
                              and value is not None)
        return error

    with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        timer,expired = packet_timer(proc)
        try:
            timer.start()
            for line in proc.stdout:
                if not line.strip():
                    continue
                if packet%1024==0:
                    check()
                packet += 1
                fields = line.strip().split(b',')
                if len(fields)<4:
                    raise failed('fields',None,'missing')
                pts,dts,span,offset = fields[:4]
                if ends and offset!=b'N/A':
                    try:
                        position = int(offset)
                    except ValueError:
                        raise failed('position',None,'unmeasurable') from None
                    current = bisect_right(ends,position)
                    if (not 0<=position<ends[-1] or current not in (segment,segment+1)
                            or (all_segments and packet==1 and current!=0)):
                        raise failed('position',position,'outside contiguous segments')
                    segment = current
                if fmt=='matroska' and selector=='V:0' and dts==b'N/A':
                    dts = pts
                values = []
                for name,raw in (('pts',pts),('dts',dts),('duration',span)):
                    if (allow_missing_span or (fragment_audio and packet==1)) and name=='duration' and raw==b'N/A':
                        values.append(None)
                        continue
                    try:
                        value = int(raw)*tick if tick is not None else float(raw)
                    except (ValueError,OverflowError):
                        raise failed(name,None,'unmeasurable') from None
                    if not math.isfinite(value):
                        raise failed(name,None,'invalid')
                    values.append(value)
                pts,dts,span = values
                if span is not None and not 0<span<=MAX_PACKET_SECONDS:
                    raise failed('duration',span,f'{span:.6f} s outside packet limits')
                if fmt=='mov' and prior is not None and dts<=prior:
                    error = failed('dts',dts,f'nonmonotonic ({dts-prior:+.6f} s)')
                    error.backward_dts = True
                    raise error
                if fragment_audio and prior is not None:
                    step = dts-prior
                    if step>MAX_PACKET_SECONDS:
                        raise failed('duration',step,f'{step:.6f} s outside packet limits',previous=True)
                    if pending is not None:
                        yield pending,prior,step,prior_segment
                        pending = None
                prior,prior_segment = dts,segment
                if fragment_audio and span is None:
                    pending = pts
                else:
                    yield pts,dts,span,segment
            if pending is not None:
                raise failed('duration',None,'unmeasurable')
            if proc.wait(timeout=10) or not packet or (all_segments and segment!=len(ends)-1):
                raise failed('packets',packet,'incomplete')
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            if expired.is_set():
                raise processing_timeout()


def packet_timeline(path,fmt,selector,check,*,ends=(),frame_seconds=None,repair=None,all_segments=False,
                    phase='assembled'):
    timeline = PacketTimeline()
    first = previous_end = raw_first = raw_end = last_raw = last_out = None
    shift = 0
    with closing(packet_rows(path,fmt,selector,check,ends=ends,all_segments=all_segments,
                             phase=phase)) as rows:
        for pts,dts,span,segment in rows:
            if raw_first is None:
                raw_first = dts
            if raw_end is not None and abs(dts-raw_end)>abs(timeline.raw_gap):
                timeline.raw_gap = dts-raw_end
            raw_end = dts+span
            if frame_seconds is not None:
                raw_drift = dts-raw_first-timeline.frames*frame_seconds
                if abs(raw_drift)>abs(timeline.raw_drift):
                    timeline.raw_drift = raw_drift
            # Reapply only the correction that actually assembled these bytes. Each
            # mode retains forward holes unless its independent AAC clock proof passed.
            if repair:
                if repair.mode=='segments' and last_raw is not None and dts<=last_raw:
                    shift = previous_end-dts
                elif repair.mode=='packet':
                    shift = last_out+span-dts if last_out is not None and 0<=last_out-dts<=span else 0
                elif repair.mode in ('aac','rate') and frame_seconds is not None:
                    shift = raw_first+repair.start_shift_ticks/TS_HZ+timeline.frames*frame_seconds-dts
                    if repair.mode=='rate':
                        span = frame_seconds
            last_raw = dts
            dts += shift
            pts += shift
            last_out = dts
            if first is None:
                first = dts
            if previous_end is not None:
                gap = dts-previous_end
                if abs(gap)>abs(timeline.gap):
                    timeline.gap,timeline.segment = gap,segment+1
            if frame_seconds is not None:
                drift = dts-first-timeline.frames*frame_seconds
                if abs(drift)>abs(timeline.drift):
                    timeline.drift = drift
                # A container may trim padding on its final AAC packet.
                if timeline.frames:
                    timeline.duration_error = max(timeline.duration_error,abs(timeline.last_span-frame_seconds))
                timeline.duration_error = max(timeline.duration_error,span-frame_seconds,abs(pts-dts))
            timeline.last_span = span
            previous_end = dts+span
            timeline.frames += 1
            timeline.start = min(timeline.start,pts)
            timeline.end = max(timeline.end,pts+span)
    return timeline


def audio_hash(path,fmt,codec='aac'):
    # Strip TS ADTS headers only for AAC. Other supported MP4 audio codecs
    # already carry their encoded packet payload without those headers.
    filters = 'aac_adtstoasc,setts=ts=N' if codec=='aac' else 'setts=ts=N'
    return subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror',
        '-protocol_whitelist','file','-format_whitelist',fmt,'-f',fmt,'-i',path,
        '-map','0:a:0','-c','copy','-bsf:a',filters,'-f','hash','-hash','sha256','pipe:1'],
        timeout=120,stderr=subprocess.DEVNULL)


def video_hash(path,fmt,codec):
    # MP4 and TS use different H.26x NAL delimiters. Preserve every NAL and
    # canonicalize its delimiter before comparing the encoded payload.
    filters = ['setts=ts=N']
    if codec in ('h264','hevc'):
        types = '0-63' if codec=='hevc' else '0-31'
        filters = [codec+'_mp4toannexb','filter_units=pass_types='+types,*filters]
    return subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror',
        '-protocol_whitelist','file','-format_whitelist',fmt,'-f',fmt,'-i',path,
        '-map','0:V:0','-c','copy','-bsf:v',','.join(filters),'-f','hash','-hash','sha256','pipe:1'],
        timeout=120,stderr=subprocess.DEVNULL)


def decode_streams(path,fmt,selectors,check):
    args = ['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror','-err_detect','explode',
            '-abort_on','empty_output_stream','-threads','2','-protocol_whitelist','file',
            '-format_whitelist',fmt,'-f',fmt,'-i',path]
    for selector in selectors:
        args.extend(['-map','0:'+selector])
    args.extend(['-fps_mode','passthrough','-f','null','-'])
    check()
    with subprocess.Popen(args,stderr=subprocess.DEVNULL) as proc:
        deadline = time.monotonic()+600
        try:
            while proc.poll() is None:
                check()
                if time.monotonic()>=deadline:
                    raise processing_timeout()
                try:
                    proc.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()
        if proc.returncode:
            raise Problem('Media did not decode completely',reason='verification_failed')


def packet_count(path,fmt,selector):
    data = subprocess.check_output(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
            '-format_whitelist',fmt,'-f',fmt,'-select_streams',selector,'-count_packets','-show_entries',
            'stream=nb_read_packets','-of','json',path],timeout=120,stderr=subprocess.DEVNULL)
    stream, = json.loads(data)['streams']
    return int(stream['nb_read_packets'])


def playable_codecs(path):
    output = subprocess.check_output(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
        '-format_whitelist','mov','-f','mov','-show_entries','stream=codec_type,codec_name:stream_disposition=attached_pic',
        '-of','json',path],timeout=40,stderr=subprocess.DEVNULL)
    streams = json.loads(output)['streams']
    if (len(streams)!=2 or {stream['codec_type'] for stream in streams}!={'video','audio'}
            or any(stream['disposition']['attached_pic'] or not stream.get('codec_name') for stream in streams)):
        raise Problem('Playable retention requires one video and one audio track',reason='verification_failed')
    return {stream['codec_type']:stream['codec_name'] for stream in streams}


def last_sample_filter(track,count,span):
    # Preserve presentation order for streams with reordered frames.
    duration = rf'if(eq(N\,{count-1})\,round({span:.9f}/TB)\,DURATION)'
    return ['-bsf:'+track,'setts=pts=PTS:dts=DTS:duration='+duration]


def playable_embedding_filters(path,check):
    # Older MP4 demuxers may subtract a positive edit-list offset from the
    # last sample. Use the retained file's unedited sample only when that
    # offset accounts for the entire difference on the same final packet.
    filters = []
    for selector,track in (('V:0','v'),('a:0','a')):
        with closing(packet_rows(path,'mov',selector,check)) as rows:
            first = next(rows)
            start = first[1]
            if start<=CLOCK_ROUNDING:
                continue
            count,last = 1,first
            for count,last in enumerate(rows,2):
                pass
        with closing(packet_rows(path,'mov',selector,check,ignore_editlist=True)) as rows:
            raw_first = next(rows)
            raw_count,raw_last = 1,raw_first
            for raw_count,raw_last in enumerate(rows,2):
                pass
        if (raw_count==count and abs(raw_first[1])<=CLOCK_ROUNDING
                and abs(last[1]-raw_last[1]-start)<=CLOCK_ROUNDING
                and abs(last[0]-raw_last[0]-start)<=CLOCK_ROUNDING
                and abs(raw_last[2]-last[2]-start)<=CLOCK_ROUNDING):
            filters.extend(last_sample_filter(track,count,raw_last[2]))
    return filters


def verify_playable_remux(original,tagged,codecs,check):
    # Both tracks may move by the same offset. Preserve each packet and the
    # relative audio/video clock of the independently decoded original.
    shift = None
    for selector in ('V:0','a:0'):
        with closing(packet_rows(original,'mov',selector,check)) as before, closing(
                packet_rows(tagged,'mov',selector,check)) as after:
            for left,right in zip_longest(before,after):
                if left is None or right is None:
                    raise Problem('Embedding changed packet counts')
                if shift is None:
                    shift = right[1]-left[1]
                if max(abs(right[0]-left[0]-shift),abs(right[1]-left[1]-shift),
                       abs(right[2]-left[2]))>CLOCK_ROUNDING:
                    raise Problem('Embedding changed media timing')
    if (video_hash(original,'mov',codecs['video'])!=video_hash(tagged,'mov',codecs['video'])
            or audio_hash(original,'mov',codecs['audio'])!=audio_hash(tagged,'mov',codecs['audio'])):
        raise Problem('Embedding changed encoded content')
    decode_streams(tagged,'mov',('V:0','a:0'),check)


class SourceTiming:
    def __init__(self,stage,tracks,formats,checkpoints,check,require_audio_proof,repair=None):
        self.stage = stage
        self.assembled_stamp = self.file_stamp(stage) if stage.is_file() else None
        self.video_digest = None
        self.timing_note = None
        self.fragment_audio_drift = None
        self.repair = repair
        self.require_audio_proof = require_audio_proof
        self.tracks = tracks
        self.sources = [(stage.with_name('track'+str(i)),formats['audioFormat' if i else 'videoFormat'],
                         tuple(end for end,_ in checkpoints[i][int(bool(track.init)):]))
                        for i,track in enumerate(tracks)]
        self.check = check
        self.original = None
        self.metrics = None

    @staticmethod
    def file_stamp(path):
        info = path.stat(follow_symlinks=False)
        return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns

    def check_source_lengths(self):
        for track,(source,_,ends) in zip(self.tracks,self.sources):
            if not ends or len(ends)!=len(track.segments) or ends[-1]!=source.stat().st_size:
                raise Problem('Incomplete original media segments',reason='verification_failed')

    def verify_playable(self,path):
        # This capability belongs only to the complete independently assembled file.
        try:
            if (path!=self.stage or path.is_symlink() or not path.is_file()
                    or self.file_stamp(path)!=self.assembled_stamp or not path.stat().st_size):
                raise ValueError
            codecs = playable_codecs(path)
            self.check_source_lengths()
            for idx,selector in ((0,'V:0'),(-1,'a:0')):
                source,fmt,_ = self.sources[idx]
                self.check()
                expected = packet_count(source,fmt,selector)
                if expected<=0 or packet_count(path,'mov',selector)!=expected:
                    raise ValueError
            decode_streams(path,'mov',('V:0','a:0'),self.check)
            video,vfmt,_ = self.sources[0]
            audio,afmt,_ = self.sources[-1]
            if (video_hash(video,vfmt,codecs['video'])!=video_hash(path,'mov',codecs['video'])
                    or audio_hash(audio,afmt,codecs['audio'])!=audio_hash(path,'mov',codecs['audio'])):
                raise Problem('Assembled content differs from the source',reason='verification_failed')
            return codecs
        except subprocess.TimeoutExpired:
            raise processing_timeout() from None
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            raise Problem('Incomplete assembled media cannot be kept',reason='verification_failed') from None

    def check_fragment_clocks(self,rate):
        if self.fragment_audio_drift is not None:
            return self.fragment_audio_drift
        video,fmt,ends = self.sources[0]
        previous = previous_span = None
        with closing(packet_rows(video,fmt,'V:0',self.check,ends=ends,phase='original',
                                 allow_missing_span=True)) as rows:
            for pts,dts,span,segment in rows:
                if previous is not None:
                    # VP9 in MP4 may omit packet durations. Its consecutive decode timestamps
                    # still expose a reset or a large hole without inventing a duration.
                    step = dts-previous
                    if step>MAX_PACKET_SECONDS or (previous_span is not None and abs(step-previous_span)>.01):
                        raise Problem('Gap or overlap in original video timeline',reason='packet_timing',
                                      track='video',segment=segment+1)
                previous,previous_span = dts,span
        audio,fmt,ends = self.sources[-1]
        result = packet_timeline(audio,fmt,'a:0',self.check,ends=ends,frame_seconds=AAC_SAMPLES/rate,
                                 phase='original')
        if (max(abs(result.gap),result.duration_error)>CLOCK_ROUNDING
                or round(abs(result.drift),9)>MAX_VERIFIED_AAC_DRIFT):
            raise Problem('Gap or overlap in original AAC timeline',reason='packet_timing',track='audio',
                          **({'segment':result.segment} if result.segment else {}))
        self.fragment_audio_drift = result.drift
        return self.fragment_audio_drift

    def raw_video_tail_matches(self,path):
        # FFprobe 6 may subtract a positive MP4 start offset from only the
        # final duration. Confirm the actual sample table independently.
        expected = self.original[0]
        count = 0
        with closing(packet_rows(path,'mov','V:0',self.check,ignore_editlist=True)) as rows:
            for _,_,span,_ in rows:
                count += 1
        return count==expected.frames and abs(span-expected.last_span)<=CLOCK_ROUNDING

    def verify_picture(self,path,codec,exception):
        source,fmt,ends = self.sources[0]
        if self.video_digest is None:
            digest = video_hash(source,fmt,codec)
            if len(self.sources)==1:
                decode_streams(source,fmt,('V:0','a:0'),self.check)
            else:
                decode_streams(source,fmt,('V:0',),self.check)
                audio,afmt,_ = self.sources[-1]
                decode_streams(audio,afmt,('a:0',),self.check)
            self.video_digest = digest
        if self.video_digest!=video_hash(path,'mov',codec):
            raise Problem('Assembled video payload changed',reason='verification_failed',track='video')
        if exception and self.repair:
            raise Problem('Source timing exception requires original continuous tracks',reason='packet_timing')
        cadence = origin = previous_pts = None
        presentation = []
        def next_presentation_time():
            pts,segment = heapq.heappop(presentation)
            if previous_pts is not None and abs(pts-previous_pts-cadence)>CLOCK_ROUNDING:
                raise Problem('Original video presentation has a gap or repeated frame',
                              reason='packet_timing',track='video',segment=segment+1)
            return pts

        original = packet_rows(source,fmt,'V:0',self.check,ends=ends,phase='original')
        assembled = packet_rows(path,'mov','V:0',self.check)
        with closing(original), closing(assembled):
            for number,(before,after) in enumerate(zip_longest(original,assembled),1):
                if before is None or after is None:
                    raise Problem('Assembly changed video frame count',reason='verification_failed',track='video')
                if origin is None:
                    origin = before[1]-after[1]
                    first_dts = after[1]
                    cadence = before[2]
                if exception:
                    # Decode order can differ from presentation order. A bounded window
                    # covers reordered HLS video without retaining the whole recording.
                    heapq.heappush(presentation,(before[0],before[3]))
                    if len(presentation)>128:
                        previous_pts = next_presentation_time()
                span_delta = before[2]-after[2]
                if (not self.repair and number==self.original[0].frames and first_dts>0
                        and span_delta>CLOCK_ROUNDING and abs(span_delta-first_dts)<=CLOCK_ROUNDING
                        and self.raw_video_tail_matches(path)):
                    span_delta = 0
                if (not self.repair and max(abs(before[0]-after[0]-origin),abs(before[1]-after[1]-origin),
                                            abs(span_delta))>CLOCK_ROUNDING):
                    raise Problem(f'Video packet {number} timing changed',reason='packet_timing',track='video',
                                  segment=before[3]+1)
                if (exception and abs(before[2]-cadence)>CLOCK_ROUNDING
                        and (number!=self.original[0].frames or before[2]>cadence)):
                    raise Problem(f'Irregular original video packet {number}',reason='packet_timing',
                                  track='video',segment=before[3]+1)
        while presentation:
            previous_pts = next_presentation_time()
        decode_streams(path,'mov',('V:0','a:0'),self.check)
        return origin

    def embedding_filters(self):
        if not self.metrics:
            return []
        # FFmpeg 6 can subtract the MP4 start offset from the last packet
        # when remuxing. Preserve the verified source durations, including
        # any trimmed AAC padding, without changing timestamps or content.
        filters = []
        for selector,track in zip(('v','a'),self.original[:2]):
            filters.extend(last_sample_filter(selector,track.frames,track.last_span))
        return filters

    def inspect(self,rate):
        video_path,video_fmt,video_ends = self.sources[0]
        audio_path,audio_fmt,audio_ends = self.sources[-1]
        streams = json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
            '-format_whitelist',audio_fmt,'-f',audio_fmt,'-select_streams','a:0',
            '-show_entries','stream=codec_name,sample_rate','-of','json',audio_path],
            timeout=40,stderr=subprocess.DEVNULL))['streams']
        if not streams:
            raise Problem('No original audio track found',reason='missing_audio',track='audio')
        stream, = streams
        source_rate = 44100 if self.repair and self.repair.mode=='rate' else rate
        if stream['codec_name']!='aac' or int(stream['sample_rate'])!=source_rate:
            raise ValueError
        separate = len(self.tracks)==2
        video = packet_timeline(video_path,video_fmt,'V:0',self.check,ends=video_ends,repair=self.repair,all_segments=separate,
                                phase="original")
        audio = packet_timeline(audio_path,audio_fmt,'a:0',self.check,ends=audio_ends,repair=self.repair,
                                all_segments=separate,frame_seconds=AAC_SAMPLES/rate,phase="original")
        return video,audio,audio_hash(audio_path,audio_fmt)

    def verify_audio(self,path,video,audio,delta,short,*,drift_limit=CLOCK_ROUNDING):
        rate = int(audio['sample_rate'])
        if not 8000<=rate<=96000:
            raise ValueError
        if self.original is None:
            self.original = self.inspect(rate)
        source_video,source_audio,digest = self.original
        start = float(audio['start_time'])-float(video['start_time'])
        source_start = source_audio.start-source_video.start
        end = start+float(audio['duration'])-float(video['duration'])
        source_end = round(source_audio.end-source_video.end,6)
        end = round(end,6)
        metrics = dict(deltaMs=round(delta*1000),sourceGapMs=round(source_audio.raw_gap*1000),
                       sourceDriftMs=round(source_audio.raw_drift*1000),audioFrames=source_audio.frames,
                       aacRateHz=rate)
        reason = None
        if (max(abs(source_audio.gap),source_audio.duration_error)>CLOCK_ROUNDING
                or round(abs(source_audio.drift),9)>drift_limit):
            reason = 'original AAC packets have a gap, overlap or clock drift in the source timeline'
            if source_audio.segment:
                metrics['segment'] = source_audio.segment
        elif short and (max(abs(source_end),abs(end))>MAX_SOURCE_END_DIFFERENCE
                        or round(max(abs(start),abs(source_start)),6)>MAX_SOURCE_START_DIFFERENCE):
            raise Problem(f'Track starts or endings exceed the source-difference limits '
                          f'(audio relative to video: start {start*1000:+.0f} ms, end {end*1000:+.0f} ms)',
                          reason='duration_mismatch',deltaMs=round(1000*end))
        elif abs(source_video.gap)>CLOCK_ROUNDING or abs(float(video['duration'])-(source_video.end-source_video.start))>CLOCK_ROUNDING:
            raise Problem('Original and assembled video timeline did not verify',reason='packet_timing',track='video')
        elif max(abs(start-source_start),abs(end-source_end))>CLOCK_ROUNDING:
            raise Problem('Original and assembled relative track timing changed',reason='packet_timing')
        elif (len(self.tracks)==2 and
              abs(source_audio.end-source_audio.start-self.tracks[1].duration)>.25):
            reason = 'audio does not cover its own playlist duration'
        elif int(video['nb_frames'])!=source_video.frames:
            raise Problem('Assembly changed video frame count',reason='verification_failed',track='video')
        elif int(audio['nb_frames'])!=source_audio.frames or audio_hash(path,'mov')!=digest:
            reason = 'assembly changed the delivered frames'
        if reason:
            raise Problem(f'Incomplete audio · {reason} ({metrics["deltaMs"]:+d} ms, '
                          f'{metrics["audioFrames"]} frames, {metrics["sourceGapMs"]:+d} ms packet gap)',
                          reason='incomplete_audio',track='audio',**metrics)
        self.metrics = metrics

    def verify_assembled_audio(self,path,drift,drift_limit,*,origin=None):
        original_audio = self.original[1]
        step = AAC_SAMPLES/self.metrics['aacRateHz']
        if round(abs(drift),9)>drift_limit:
            raise Problem('Incomplete audio · assembled AAC clock drift exceeded the limit',
                          reason='incomplete_audio',track='audio',**self.metrics)
        # The narrow allowances require the original per-packet clock, on
        # the same time origin independently measured from the picture.
        source,fmt,ends = self.sources[-1]
        original = (packet_rows(source,fmt,'a:0',self.check,ends=ends,phase='original')
                    if origin is not None else None)
        assembled = packet_rows(path,'mov','a:0',self.check)
        with closing(assembled), closing(original) if original is not None else nullcontext():
            pairs = zip_longest(assembled,original) if original is not None else ((row,None) for row in assembled)
            previous_end = None
            number = 0
            for number,(after,before) in enumerate(pairs,1):
                if after is None or (origin is not None and before is None) or number>original_audio.frames:
                    raise Problem('Assembly changed audio packet count',reason='verification_failed',track='audio')
                pts,dts,span,_ = after
                expected_span = original_audio.last_span if number==original_audio.frames else step
                error = max(abs(span-expected_span),abs(pts-dts))
                if before is not None:
                    error = max(error,abs(before[0]-pts-origin),abs(before[1]-dts-origin),abs(before[2]-span))
                    if previous_end is not None:
                        error = max(error,abs(dts-previous_end))
                if error>CLOCK_ROUNDING:
                    raise Problem(f'Incomplete audio · assembled AAC packet {number} timing changed',
                                  reason='incomplete_audio',track='audio',**self.metrics)
                previous_end = dts+span
            if number!=original_audio.frames:
                raise Problem('Assembly changed audio packet count',reason='verification_failed',track='audio')
        return pts+span


def verify_direct_audio(path,ext,check):
    # A direct alternative has no HLS playlist. Independently check its delivered
    # audio against its own video, including MP4 packet lengths that can hide gaps.
    fmt = 'matroska' if ext=='webm' else 'mov'
    try:
        video = packet_timeline(path,fmt,'V:0',check)
        stream, = json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file',
            '-format_whitelist',fmt,'-f',fmt,'-select_streams','a:0','-show_entries','stream=codec_name,sample_rate',
            '-of','json',path],timeout=40,stderr=subprocess.DEVNULL))['streams']
        rate = int(stream['sample_rate'])
        if rate<=0:
            raise ValueError
        frame = AAC_SAMPLES/rate if stream['codec_name']=='aac' else None
        audio = packet_timeline(path,fmt,'a:0',check,frame_seconds=frame)
        if (abs(video.start-audio.start)>.25 or abs(video.end-audio.end)>.25 or abs(audio.gap)>.01
                or abs(audio.drift)>.025 or audio.duration_error>.01):
            raise ValueError
    except subprocess.TimeoutExpired:
        raise processing_timeout() from None
    except (ValueError,KeyError,IndexError,TypeError,subprocess.SubprocessError):
        raise Problem('Incomplete audio · alternative file has no verifiable continuous audio track',
                      stage='verification',reason='incomplete_audio',track='audio') from None


def quiet_audio_tail(path, video, audio, duration, *, source_proof=False):
    # Inspect every channel for the full interval after the final picture.
    # A quiet final half second can hide audible material earlier in a long tail.
    try:
        start = float(audio['start_time'])
        end = start+float(audio['duration'])
        picture_end = float(video['start_time'])+float(video['duration'])
        tail = end-picture_end
        channels = audio['channels']
        rate = int(audio.get('sample_rate',48000))
        if (not 1<=channels<=8 or not 8000<=rate<=96000 or audio['codec_name']!='aac'
                or not 0<round(tail,6)<=(MAX_SOURCE_END_DIFFERENCE if source_proof else .5)):
            return False
        if not source_proof and (abs(start-float(video['start_time']))>.025 or abs(end-duration)>.025):
            return False
        # Measure the same two sample boundaries passed to atrim. Rounding
        # the interval length separately can require one sample outside it.
        first = math.floor(picture_end*rate+.5)
        limit = math.floor(end*rate+.5)
        pcm = subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error','-xerror',
            '-protocol_whitelist','file','-format_whitelist','mov','-f','mov','-copyts',
            '-ss',str(max(0,picture_end-1)),'-i',path,'-map','0:a:0',
            '-af',f'atrim=start_pts={first}:end_pts={limit}','-f','s16le','pipe:1'],
            timeout=30,stderr=subprocess.DEVNULL)
        size = (limit-first)*channels*2
        return 0<size<=len(pcm) and all(abs(sample)<=32 for sample, in struct.iter_unpack('<h',pcm))
    except subprocess.TimeoutExpired:
        raise processing_timeout() from None
    except (OSError,subprocess.SubprocessError,ValueError,TypeError,KeyError):
        return False


def verified_packet_drift(path,args,*,frame_seconds=None,audio_tick=None,check_picture=False,check=lambda:None):
    with subprocess.Popen([*args,'-show_entries','packet=stream_index,dts,dts_time,duration_time',
                           '-of','csv=p=0',path],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        last = [None,None]
        cadence = audio_first = None
        audio_count = 0
        peak_drift = 0
        timer,expired = packet_timer(proc)
        timer.start()
        try:
            for number,line in enumerate(proc.stdout):
                if number%1024==0:
                    check()
                if not line.strip():
                    continue
                index,dts_ticks,dts,length,*_ = line.split(b',')
                n,start,span = int(index),float(dts),float(length)
                if (n not in (0,1) or not math.isfinite(start) or not 0<span<=MAX_PACKET_SECONDS or
                        (last[n] is not None and abs(start-last[n])>.01)):
                    issue = dict(reason='packet_timing')
                    if n in (0,1):
                        issue['track'] = ('video','audio')[n]
                    raise Problem('Gap or overlap in HLS timeline',**issue)
                if check_picture and n==0:
                    # Reject a missing interior frame absorbed into an MP4 sample.
                    if cadence is None:
                        cadence = span
                    if abs(span-cadence)>.001:
                        raise Problem('Irregular video timeline before audio tail',reason='packet_timing')
                if frame_seconds is not None and n==1:
                    tick = int(dts_ticks)
                    if audio_first is None:
                        audio_first = tick
                    drift = (tick-audio_first)*audio_tick-audio_count*frame_seconds
                    if abs(drift)>abs(peak_drift):
                        peak_drift = drift
                    audio_count += 1
                last[n] = start+span
            if proc.wait(timeout=10) or None in last:
                raise Problem('Incomplete HLS timeline',reason='incomplete_timeline')
            return peak_drift
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            if expired.is_set():
                raise processing_timeout()


def verify(path, height, duration, expected_codec=None, expected_width=None, *, aac_frames_48=None, headers=None):
    # MP4 sample durations can absorb a missing interior segment. Check every
    # packet as well as both stream timelines, without buffering a packet dump.
    source = duration if isinstance(duration,SourceTiming) else None
    if source:
        duration = source.tracks[0].duration
    args = ['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist','mov','-f','mov']
    try:
        streams = headers
        if streams is None:
            data = subprocess.check_output([*args,'-show_entries','stream=codec_type,codec_name,width,height,duration,start_time,sample_rate,nb_frames,channels,time_base',
                                            '-of','json',path],timeout=40,stderr=subprocess.DEVNULL)
            streams = json.loads(data)['streams']
        if len(streams)==1 and streams[0].get('codec_type')=='video':
            raise Problem('No assembled audio track found',reason='missing_audio',track='audio')
        video, audio = streams
        if aac_frames_48 is not None and (audio.get('sample_rate')!='48000' or
                                         audio.get('nb_frames')!=str(aac_frames_48)):
            raise Problem('Corrected AAC sample rate or frame count did not verify',
                          reason='verification_failed',track='audio',timingMode='rate')
        measured,width = video['height'],video['width']
        if type(width) is not int or not 1<=width<=99999:
            raise Problem('Invalid HLS video width',reason='verification_failed')
        if not all(type(h) is int and 1<=h<=8640 for h in (height,measured)):
            raise Problem('Invalid HLS video height',reason='no_height')
        # Some players label a portrait encode by its short edge. With
        # both dimensions declared, only the exact transpose qualifies.
        portrait = width==height and measured>width and expected_width in (None,measured)
        if measured!=height and not portrait:
            raise Problem(f'Video height mismatch · expected {height}p, measured {measured}p ({width}×{measured})',
                          reason='height_mismatch',measuredHeight=measured,measuredWidth=width)
        tail_ms = None
        if source:
            start_difference = float(audio['start_time'])-float(video['start_time'])
            end_difference = start_difference+float(audio['duration'])-float(video['duration'])
            exception = abs(end_difference)>.25 or abs(float(audio['duration'])-duration)>.25
            fmp4 = any(fmt=='mov' for _,fmt,_ in source.sources)
            if fmp4 and round(abs(start_difference),6)>MAX_SOURCE_START_DIFFERENCE:
                raise Problem('Relative track starts exceed the source-difference limits',
                              reason='start_mismatch',deltaMs=round(start_difference*1000))
            if fmp4 and abs(start_difference)>.025:
                exception = True
            rate = int(audio['sample_rate'])
            numerator,denominator = map(int,audio['time_base'].split('/'))
            if not 8000<=rate<=96000 or min(numerator,denominator)<=0:
                raise ValueError
            frame_seconds = AAC_SAMPLES/rate
            # FFprobe's reported packet and stream times have microsecond precision.
            packet_limit = round(frame_seconds,6)
            reported_tail = round(end_difference,6)
            quiet_tail = reported_tail>0 and quiet_audio_tail(path,video,audio,duration,source_proof=True)
            tail_candidate = not quiet_tail and not source.repair and 0<reported_tail<=packet_limit
            proof_required = exception or source.require_audio_proof or source.original
            original_drift = source.check_fragment_clocks(rate) if fmp4 and not proof_required else 0
            drift_limit = CLOCK_ROUNDING if source.repair else MAX_VERIFIED_AAC_DRIFT
            delta = float(audio['duration'])-duration
            accepted_tail = False
            try:
                if proof_required:
                    source.verify_audio(path,video,audio,delta,exception or fmp4,drift_limit=drift_limit)
                assembled_drift = verified_packet_drift(path,args,frame_seconds=frame_seconds,
                                                        audio_tick=numerator/denominator,check=source.check)
                drift_candidate = round(max(abs(original_drift),abs(assembled_drift)),9)>CLOCK_ROUNDING
                if proof_required or tail_candidate or drift_candidate:
                    if not proof_required:
                        source.verify_audio(path,video,audio,delta,exception or fmp4,drift_limit=drift_limit)
                    source_video,source_audio,_ = source.original
                    drift = max((source_audio.drift,assembled_drift),key=abs)
                    drift_accepted = round(abs(drift),9)>CLOCK_ROUNDING
                    narrow_proof = tail_candidate or drift_accepted
                    if narrow_proof:
                        source.check_source_lengths()
                    origin = source.verify_picture(path,video['codec_name'],exception or narrow_proof)
                    end = source.verify_assembled_audio(path,assembled_drift,drift_limit,
                                                        origin=origin if narrow_proof else None)
                    packet_tail = round(end-(source_video.end-origin),6)
                    if (tail_candidate and 0<packet_tail<=packet_limit
                            and round(source_audio.end-source_video.end,6)<=packet_limit):
                        source.metrics['acceptedTailUs'] = round(1_000_000*packet_tail)
                        accepted_tail = True
                    if drift_accepted:
                        source.metrics['acceptedDriftUs'] = round(1_000_000*drift)
            except subprocess.TimeoutExpired:
                raise processing_timeout() from None
            except (ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as exc:
                raise Problem('Source or assembled packet evidence could not be measured',
                              reason='verification_failed') from exc
            if exception:
                if (len(source.tracks)==1 and min(abs(float(video['duration'])-duration),
                                                  abs(float(audio['duration'])-duration))>.25):
                    raise Problem('Neither track covers the reviewed playlist duration',reason='duration_mismatch')
                tail_ms = round(1000*end_difference) if end_difference>0 and not accepted_tail else None
                source.timing_note = (f'Verified source timing · audio starts {1000*start_difference:+.0f} ms '
                                      f'and ends {1000*end_difference:+.0f} ms relative to video')
            if reported_tail>0 and not accepted_tail and not quiet_tail:
                raise Problem('Audio after the last video frame did not verify as quiet',
                              reason='duration_mismatch',deltaMs=round(1000*end_difference))
        for stream,name,codec in ((video,'Video',expected_codec),(audio,'Audio','aac')):
            allowed = (codec,) if codec else VIDEO_CODECS.values()
            if stream['codec_name'] not in allowed:
                actual = stream['codec_name'] if stream['codec_name'] in CODECS else 'unknown'
                expected = CODECS[codec] if codec else 'H.264, HEVC, AV1 or VP9'
                raise Problem(f'{name} codec mismatch · expected {expected}, found {CODECS[actual]}',
                              reason=name.lower()+'_codec',codec=actual)
            for prop,reference,reason in [('duration',duration,'duration_mismatch'),('start_time',0,'start_mismatch')]:
                delta = float(stream[prop])-reference
                if not math.isfinite(delta) or abs(delta)>MAX_SECONDS:
                    raise Problem(f'Invalid {name.lower()} timeline',reason='invalid_timing')
                if source and prop=='duration':
                    if source.metrics and exception and len(source.tracks)==1:
                        continue
                    if name=='Audio' and len(source.tracks)==2:
                        delta = float(stream[prop])-source.tracks[1].duration
                if abs(delta)>.25:
                    if (not source and name=='Video' and prop=='duration' and -.5<=delta<-.25
                            and quiet_audio_tail(path,video,audio,duration)):
                        tail_ms = round((float(audio['start_time'])+float(audio['duration'])
                                        -float(video['start_time'])-float(video['duration']))*1000)
                        continue
                    ms = round(delta*1000)
                    label = 'duration' if prop=='duration' else 'start'
                    raise Problem(f'{name} timeline · {label} off by {ms:+d} ms',reason=reason,
                                  track=name.lower(),deltaMs=ms)
        if not source:
            verified_packet_drift(path,args,check_picture=tail_ms is not None)
        return tail_ms
    except subprocess.TimeoutExpired:
        raise processing_timeout() from None
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,IndexError,TypeError):
        raise Problem('Could not verify HLS video and audio',reason='verification_failed') from None

"""Anonymous public player discovery. Parse data only, never execute a page's scripts."""
import ast
import html
from html.parser import HTMLParser
import http.client
from http.cookiejar import CookieJar
from urllib.request import Request
import json
import re
import subprocess
import sys
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import hls
from hls import Problem, Denied

MEDIA = re.compile(r'\.(mp4|webm|m4v|m3u8)$',re.I)
SOURCE_LIST_PATH = re.compile(r'/(?:get_media|source-list|sources|mediaDefinitions)(?:\.json)?/?$',re.I)
# Only the four dedicated page parsers participate in provider identity.
HOSTS = dict(ph='pornhub.com', sb='spankbang.com', xh='xhamster.com',
             xv='xvideos.com', rt='redtube.com', sb_cdn='sb-cd.com')
PROVIDERS = {key:HOSTS[key] for key in ('ph','sb','xh','xv')}
MAX_SOURCE_BYTES = 8_000_000
XV_VIDEO = re.compile(r'/video(?:\.([a-z0-9]{1,32})|([0-9]{1,16}))(?:/[\w.+~-]+)?/?',re.I|re.ASCII)
XV_PLAYLIST = re.compile(r'/(playlists?|favorite)/([0-9]{1,16})(?:/([\w.+~-]+))?(?:/([0-9]{1,8}))?/?',re.I|re.ASCII)
PLAYLIST_PATH = re.compile(r'/playlists?/[\w.+~-]+(?:/[\w.+~-]+)?/?',re.I|re.ASCII)
NUMERIC_VIDEO = re.compile(r'/(?:video(?:/|\.)?)?([0-9]{1,16})(?:/[\w.+~-]+)?/?',re.I|re.ASCII)
VIDEO_PATH = re.compile(r'^/(?:watch|videos?|play)(?:/[^/]+|/?$)',re.I)
DESKTOP_AGENT = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
                 'Chrome/131.0.0.0 Safari/537.36')


def provider(host):
    return next((name for name in PROVIDERS.values() if host and (host==name or host.endswith('.'+name))),None)


def identity(value):
    url=hls.public_url(value,playlist=True)
    host=provider(url.hostname)
    if host==HOSTS['ph'] and url.path=='/view_video.php':
        keys=parse_qs(url.query).get('viewkey',[])
        if len(keys)==1 and re.fullmatch('[a-zA-Z0-9]{1,32}',keys[0]):
            return host,keys[0]
    if host==HOSTS['sb']:
        match=(re.match(r'^/([a-z0-9]+)/(?:video|play|embed)(?:/|$)',url.path,re.I)
               or re.match(r'^/[a-z0-9]+-([a-z0-9]+)/playlist/',url.path,re.I))
        if match:
            return host,match[1]
    if host==HOSTS['xh']:
        match=re.fullmatch(r'/videos/(?:[\w.+~-]+-)?(xh[a-zA-Z0-9]{4,16}|[0-9]{4,16})/?',url.path)
        if match:
            return host,match[1]
    if host==HOSTS['xv'] and (match:=XV_VIDEO.fullmatch(url.path)):
        return host,match[1] or match[2]
    return None


def playlist_alias(url):
    return provider(url.hostname)==HOSTS['sb'] and '/playlist/' in url.path.lower()


def playlist_video_identity(url):
    # A list-local alias or a query-qualified page cannot establish a video ID.
    if playlist_alias(url) or (url.query and provider(url.hostname)!=HOSTS['ph']):
        return None
    try:
        return identity(url.geturl())
    except Problem:
        return None


def single(value):
    try:
        url=hls.public_url(value,playlist=True)
        return bool(identity(value) or MEDIA.search(url.path) or (not provider(url.hostname)
                    and (VIDEO_PATH.match(url.path) or NUMERIC_VIDEO.fullmatch(url.path))
                    and not re.search(r'/(?:playlists?|channels?|feed)(?:/|$)',url.path,re.I)))
    except Problem:
        return False


def expired(value,now):
    query=parse_qs(urlsplit(value).query)
    # A timestamp is usable only when unambiguous. Do not infer expiry from HTTP 403.
    values=[v for k in ('expires','expiry','expire','exp','validto') for v in query.get(k,())]
    return len(values)==1 and bool(re.fullmatch('[1-9][0-9]{9}',values[0])) and int(values[0])<=now


def ranked(options):
    """Keep undeclared metrics in their slots, as in the userscript's ranked()."""
    ordered=sorted(options,key=lambda item:(bool(item[1]),item[0][2]))
    for field in ('fps','average'):
        groups={}
        for i,((negative_height,_,_),choice,file) in enumerate(ordered):
            values=vars(choice.variant) if choice else file
            if not values.get('fps'):
                continue
            key=(negative_height,)
            if field=='average':
                if not values.get('average') or not values.get('codec'):
                    continue
                key+=(values['fps'],values['codec'])
            groups.setdefault(key,[]).append((i,values[field]))
        for group in groups.values():
            sorted_items=[ordered[i] for i,_ in sorted(group,key=lambda item:-item[1])]
            for (i,_),item in zip(group,sorted_items):
                ordered[i]=item
    return sorted(ordered,key=lambda item:item[0][0])


def playlist_reader(client,page):
    # Some public chunk tokens are scoped to an anonymous session. Never import
    # Firefox cookies, persist them or send them to another origin.
    jar=CookieJar()
    origin=hls.public_url(page).netloc
    def fetch(value):
        if hls.public_url(value).netloc!=origin:
            raise Problem('Unexpected playlist origin')
        return read(client,value,jar=jar)
    return fetch


def read(client,value,body=None,*,jar=None):
    url=hls.public_url(value,playlist=True)
    client.check()
    conn=client.connection(url.hostname,timeout=client.timeout(15))
    site=provider(url.hostname)
    if site==HOSTS['xv']:
        # XV serves different player and collection markup for desktop clients.
        agent=DESKTOP_AGENT
    elif site==HOSTS['ph'] and (url.path=='/view_video.php' or SOURCE_LIST_PATH.search(url.path)):
        # A version suffix can suppress the player's declared renditions.
        agent='TubePocket'
    else:
        agent='TubePocket/'+client.version
    headers={'User-Agent':agent,'Accept-Encoding':'gzip, identity'}
    if jar is not None:
        request=Request(value)
        jar.add_cookie_header(request)
        if request.has_header('Cookie'):
            headers['Cookie']=request.get_header('Cookie')
    if url.path=='/playlist/viewChunked' or body:
        headers['X-Requested-With']='XMLHttpRequest'
    target=(url.path or '/')+('?'+url.query if url.query else '')
    try:
        if body:
            headers['Content-Type']='application/x-www-form-urlencoded'
            conn.request('POST',target,body=body,headers=headers)
        else:
            conn.request('GET',target,headers=headers)
        response=conn.getresponse()
        if jar is not None:
            jar.extract_cookies(response,request)
        if response.status!=200:
            raise hls.http_failure(response,f'HTTP {response.status} · Public source unavailable')
        encoding=response.getheader('Content-Encoding','identity').strip().lower()
        if encoding not in ('identity','gzip'):
            raise Problem('Unexpected source encoding')
        raw=bytearray()
        while len(raw)<=MAX_SOURCE_BYTES:
            client.check()
            block=response.read1(min(65536,MAX_SOURCE_BYTES+1-len(raw)))
            if not block:
                if encoding=='gzip':
                    raw=hls.decode_gzip(raw,limit=MAX_SOURCE_BYTES,label='Public source')
                return raw.decode('utf8',errors='replace')
            raw.extend(block)
        raise Problem('Oversized page')
    except (OSError,http.client.HTTPException):
        raise Problem('Public source request failed',reason='request_failed') from None
    finally:
        conn.close()


class Player(HTMLParser):
    def __init__(self,*,playlist=False):
        super().__init__()
        self.title=''
        self.canonical=[]
        self.preloads=[]
        self.player_ids={}
        self.videos=[]
        self.posters=[]
        self.page_fields={}
        self.media=None
        self.stream_key=None
        self.scripts=[]
        self.context=[]
        self.tags=[]
        self.language=''
        self.authors=[]
        self.uploaders=[]
        self.playlist_tags=[]
        self.playlist_counts=set()
        self.playlist=playlist
        self.links=[]
        self.linked_data=set()
        self.javascript=set()
        self.link=None

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        label=' '.join(a.get(k) or '' for k in ('id','class','data-testid'))
        words=re.sub(r'(?<=[a-z0-9])(?=[A-Z])',' ',label).replace('_',' ')
        blocked=bool((tag=='script' and a.get('src')) or self.context and self.context[-1][1] or re.search(
            r'\b(?:ads?|advertisements?|previews?|trailers?|recommendations?|recommended|related|teasers?)\b',words,re.I)
            or (not self.playlist and re.search(r'\bthumbnails?\b',words,re.I)))
        scope=self.context[-1][2] if self.context else frozenset()
        classes=set(label.lower().split())
        prop=(a.get('itemprop') or '').lower()
        rel=set((a.get('rel') or '').lower().split())
        if classes & {'playlist-tags','playlisttags','playlist_tags','js-aboutplaylisttabview'}:
            scope=scope|{'playlist'}
        if 'userinfoblock' in classes:
            scope=scope|{'profile'}
        if classes & {'video-uploader','uploader-tag'} or prop=='uploader':
            scope=scope|{'uploader'}
        if prop in ('author','creator') or 'author' in rel:
            scope=scope|{'author'}
        if 'video-detailed-info' in classes:
            scope=scope|{'video'}
        if 'tagsection' in classes or ('video' in scope and 'tagswrapper' in classes):
            scope=scope|{'tags'}
        if self.playlist:
            if tag in ('h1','h2') or 'random-play-btn' in classes:
                scope=scope|{'collection-heading'}
            if 'collection-heading' in scope and 'label' in classes:
                scope=scope|{'collection-count'}
            if classes & {'videoplaylist','playlist-members','playlist-videos','playlist-items'}:
                scope=scope|{'playlist-members'}
            if classes & {'video-card','videocard','video-item','video-list-item','thumb-block','thumbblock','video-thumb'}:
                scope=scope|{'video-card'}
            declared=a.get('data-video-id')
            if declared:
                scope=scope|{'video-card','member-id:'+declared}
            if classes & {'pagination','pager','playlist-pagination'}:
                scope=scope|{'pager'}
        if tag not in ('link','meta','source','input','img','br','hr','track','area','base','col','embed','param','wbr'):
            self.context.append((tag,blocked,scope))
        if re.fullmatch(r'player[0-9]*',a.get('id') or ''):
            name = a['id']
            self.player_ids[name] = not blocked and name not in self.player_ids
        if blocked:
            return
        if self.playlist and tag in ('a','link') and a.get('href'):
            if classes & {'next','next-page','pagination-next','next-page-link'} and 'pager' in scope:
                rel.add('next')
            self.links.append((tag,a['href'],rel,scope))
        if tag=='a':
            target=None
            if 'playlist' in scope and ('tag' in rel or 'istag' in classes or 'tag' in classes):
                target=self.playlist_tags
            elif 'tags' in scope and 'istag' in classes:
                target=self.tags
            elif 'author' in scope:
                target=self.authors
            elif 'uploader' in scope or 'uploader' in rel or ('profile' in scope and 'bolded' in classes):
                target=self.uploaders
            self.link=(target,[]) if target is not None else None
        if prop=='name' and a.get('content'):
            if 'author' in scope:
                self.authors.append(a['content'])
            elif 'uploader' in scope:
                self.uploaders.append(a['content'])
        if tag=='html':
            self.language=a.get('lang') or ''
        if tag=='link' and a.get('rel')=='canonical' and a.get('href'):
            self.canonical.append(a['href'])
        if tag=='meta':
            if a.get('property')=='og:url' and a.get('content'):
                self.canonical.append(a['content'])
            if (a.get('name') or '').lower()=='author' and a.get('content'):
                self.authors.append(a['content'])
            if (a.get('name') or '').lower()=='keywords':
                self.tags.extend((a.get('content') or '').split(','))
            if a.get('property')=='video:tag':
                self.tags.append(a.get('content') or '')
            field=(a.get('property') or a.get('name') or prop).lower()
            if field in ('og:title','og:image','og:image:secure_url','datepublished','uploaddate',
                         'video:release_date','video:upload_date','thumbnailurl') and a.get('content'):
                self.page_fields.setdefault(field,[]).append(a['content'])
        if tag=='time' and prop in ('datepublished','uploaddate') and a.get('datetime'):
            self.page_fields.setdefault(prop,[]).append(a['datetime'])
        if tag=='link' and a.get('rel')=='preload' and '.m3u8' in (a.get('href') or ''):
            self.preloads.append(a['href'])
        if a.get('data-streamkey'):
            self.stream_key=a['data-streamkey']
        if tag=='video':
            self.media=[]
            primary=bool(re.search('main|primary|player',label,re.I))
            self.videos.append((primary,self.media))
            self.posters.append((primary,a.get('poster')))
        if tag in ('source','video') and self.media is not None:
            self.media.append((a.get('src') or a.get('data-src'),a.get('data-quality') or a.get('label') or a.get('height')))
        if tag=='script' and not a.get('src'):
            kind=(a.get('type') or '').split(';')[0].strip().lower()
            if kind in ('','text/javascript','application/javascript','module'):
                self.javascript.add(len(self.scripts))
            if kind=='application/ld+json':
                self.linked_data.add(len(self.scripts))
            self.scripts.append('')

    def handle_endtag(self,tag):
        if tag=='a' and self.link:
            target,parts=self.link
            target.append(' '.join(''.join(parts).split()))
            self.link=None
        if tag=='video':
            self.media=None
        for i in range(len(self.context)-1,-1,-1):
            if self.context[i][0]==tag:
                del self.context[i:]
                break

    def handle_data(self,data):
        if self.context and not self.context[-1][1]:
            if 'collection-count' in self.context[-1][2] and (count:=re.search(r'(?<![\d.,])([0-9]{1,10}) videos?\s*$',data,re.I)):
                self.playlist_counts.add(int(count[1]))
            if self.link and self.context[-1][0]!='script':
                self.link[1].append(data)
            if self.context[-1][0]=='title':
                self.title+=data
            if self.context[-1][0]=='script' and self.scripts:
                self.scripts[-1]+=data


def values(value):
    return value if isinstance(value,list) else [value]


def text_field(value):
    return ' '.join(value.split()) if isinstance(value,str) else ''


def unique_name(value):
    names={text_field(item.get('name') if isinstance(item,dict) else item) for item in values(value)}
    names.discard('')
    return names.pop() if len(names)==1 else ''


def public_reference(base,value):
    if isinstance(value,str) and value:
        try:
            part=hls.address(value)
            if (part.scheme and not part.netloc) or value.startswith('///'):
                return None
            return hls.public_url(urljoin(base,value),playlist=True)
        except (Problem,ValueError):
            pass
    return None


def artwork(page,*candidates):
    for candidate in candidates:
        for value in values(candidate):
            if isinstance(value,dict):
                value=value.get('contentUrl') or value.get('url')
            target=public_reference(page,value)
            if (target and not MEDIA.search(target.path) and not re.search(
                    r'/(?:ads?|previews?|trailers?)(?:/|[_.-])',target.path,re.I)):
                return target.geturl()
    return ''


def page_object(parser,page,kinds):
    """Use one primary object, never nested recommendations or list members."""
    objects=[]
    matches=[]
    expected=identity(page)
    for index,script in enumerate(parser.scripts):
        linked=index in parser.linked_data
        if not linked and ('VideoObject' not in kinds or not script.lstrip().startswith('{')):
            continue
        try:
            data=json.loads(script)
        except (ValueError,RecursionError):
            continue
        # Older players omit the script type on a standalone VideoObject.
        if not linked and (not isinstance(data,dict) or data.get('@type')!='VideoObject'):
            continue
        for block in values(data):
            if not isinstance(block,dict):
                continue
            for node in [block,*values(block.get('@graph'))]:
                if not isinstance(node,dict) or not any(kind in kinds for kind in values(node.get('@type')) if isinstance(kind,str)):
                    continue
                objects.append(node)
                ref=node.get('mainEntityOfPage')
                address=node.get('url') or (ref.get('@id') if isinstance(ref,dict) else ref) or node.get('@id')
                if not address:
                    continue
                if not isinstance(address,str):
                    continue
                try:
                    target=urljoin(page,address).partition('#')[0]
                    if target==page or (expected and identity(target)==expected):
                        matches.append(node)
                except (Problem,ValueError):
                    continue
    if matches:
        return matches[0] if len(matches)==1 else {}
    if len(objects)==1 and not any(objects[0].get(key) for key in ('url','mainEntityOfPage','@id')):
        return objects[0]
    return {}


def keywords(node):
    value=node.get('keywords')
    return value.split(',') if isinstance(value,str) else [t for t in values(value) if isinstance(t,str)]


def labels(items):
    clean=(text_field(t)[:100] for t in items)
    return list(dict.fromkeys(t for t in clean if t))[:100]


def configuration(script):
    for match in re.finditer(r'\b(initials|flashvars(?:_\d+)?|stream_data|playerConfig)\s*=\s*(?=\{)',script):
        raw=script[match.end():]
        try:
            yield json.JSONDecoder().raw_decode(raw)[0]
        except (ValueError,RecursionError):
            if match[1]=='stream_data':
                try:
                    # SB also emits single-quoted object literals.
                    data=ast.literal_eval(raw.split(';',1)[0].strip())
                    if isinstance(data,dict):
                        yield data
                except (SyntaxError,ValueError,RecursionError):
                    pass


XV_SETTING = re.compile(r'''(?:^|[;\n])\s*html5player\.set(VideoTitle|VideoUrlLow|VideoUrlHigh|VideoHLS|ThumbUrl169|ThumbUrl)\s*\(\s*((?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'))\s*\)''')


MP4_PUSH = re.compile(
    r"\s*sources\.push\(\{type:'video/mp4',src:'(https://[^'\\\s]{1,8192})',engine:'html5'\}\);")
PLAYER_BINDING = re.compile(
    r"\s*\$_Player\s*=\s*new VideoPlayer\(\{\s*key:\s*'[^'\\]*',\s*relatedSelector:\s*'[^'\\]*',"
    r"\s*splash:\s*true,\s*sources:\s*sources,\s*timelineUrl:\s*'[^'\\]*',"
    r"\s*playerContainerSelector:\s*'[^'\\]*',\s*playerSelector:\s*'#(player[0-9]*)',")


def typed_player_files(parser):
    # Only adjacent literal pushes consumed by the identified player count.
    # Pages also build ad and preview arrays in the same script.
    groups = []
    for index,script in enumerate(parser.scripts):
        if index not in parser.javascript or 'VideoPlayer' not in script:
            continue
        for start in re.finditer(r'(?m)^[ \t]*var sources\s*=\s*\[\];',script):
            # Decline ambiguous multiline literals and comments in this narrow fallback.
            if re.search(r'/\*|\x60|\\[\r\n]',script[:start.start()]):
                break
            position = start.end()
            files = []
            while len(files)<64 and (item:=MP4_PUSH.match(script,position)):
                files.append(item[1])
                position = item.end()
            binding = PLAYER_BINDING.match(script,position)
            if files and binding and parser.player_ids.get(binding[1]):
                groups.append(files)
    return groups[0] if len(groups)==1 else []


def xv_settings(scripts):
    settings={}
    for script in scripts:
        for match in XV_SETTING.finditer(script):
            key,raw=match.groups()
            try:
                raw=raw.replace(r'\/', '/')
                value=json.loads(raw) if raw.startswith('"') else ast.literal_eval(raw)
                settings.setdefault(key,[]).append(value)
            except (SyntaxError,ValueError,RecursionError):
                continue
    # Conflicting declarations can describe another rendition or player.
    return {key:unique_name(options) for key,options in settings.items()}


def height(label):
    text=str(label or '').lower()
    if text in ('4k','8k'):
        return int(text[0])*540
    match=re.search(r'(?:^|[^0-9])([1-8][0-9]{2,3})p(?:[0-9]{2})?(?![a-z0-9])',text)
    n=int(match[1]) if match else int(text) if re.fullmatch('[0-9]{3,4}',text) else 0
    return n if 0<n<=8640 else None


def player_labels(data, model, expected):
    # Only the main video's tag component owns these labels. Other page data
    # contains ad keywords, uploader profiles and personalized suggestions.
    block=data.get('videoTagsComponent')
    ident=model.get('id')
    if (not isinstance(block,dict) or not isinstance(block.get('tags'),list)
            or not str(ident).isdigit() or str(block.get('videoId'))!=str(ident)
            or expected not in (model.get('idHashSlug'),str(ident))):
        return
    for entry in block['tags'][:200]:
        if isinstance(entry,dict) and isinstance(entry.get('name'),str):
            yield entry,entry['name'].strip()


def extract(page,source,read_page,*,recovery=False):
    url=hls.public_url(page)
    expected=identity(page)
    parser=Player()
    parser.feed(source)
    # SB playlist entry IDs belong to the list. Bind the first review
    # to its canonical single-video page, then refresh only that locator.
    if expected and playlist_alias(url):
        choices={urljoin(page,v) for v in parser.canonical}
        if len(choices)!=1:
            raise Problem('Playlist member has no unique video identity')
        page=choices.pop()
        expected=identity(page)
        if not expected or expected[0]!=HOSTS['sb'] or playlist_alias(urlsplit(page)):
            raise Problem('Playlist member identity changed',reason='identity')
    for canonical in parser.canonical:
        actual=identity(urljoin(page,canonical))
        if (expected and actual!=expected) or (not expected and urljoin(page,canonical)!=page):
            raise Problem('Source video identity changed',reason='identity')
    found={}
    structured=page_object(parser,page,{'VideoObject'})
    author=(unique_name(structured.get('author')) or unique_name(structured.get('creator'))
            or unique_name(parser.authors))
    uploader=unique_name(structured.get('uploader')) or unique_name(parser.uploaders)
    categories=[item for field in ('genre','category') for item in values(structured.get(field))]
    parser.tags.extend(keywords(structured))
    endpoints={}
    def add(value,label=None,kind=None,attrs=None,*,opaque=False):
        if not isinstance(value,str) or not value.startswith(('https://','/','./','../')):
            return False
        media=public_reference(page,value)
        if not media or re.search(r'/(?:ads?|previews?|thumbs?|trailers?)(?:/|[_.-])',media.path,re.I):
            return False
        value=media.geturl()
        match=MEDIA.search(media.path)
        ext=match[1].lower() if match else kind
        if ext not in ('mp4','webm','m4v','m3u8','hls') or len(found)>=128:
            return False
        item=dict(url=value,height=None if opaque else height(label) or (height(media.path) if ',' not in media.path else None),ext='m3u8' if ext=='hls' else ext)
        if attrs:
            for key,field in [('fps','fps'),('frameRate','fps'),('averageBitrate','average')]:
                if type(attrs.get(key)) in (int,float) and 0<attrs[key]<1e10:
                    item[field]=attrs[key]
            if attrs.get('codec') in ('av1','h264','hevc','vp9'):
                item['codec']=attrs['codec']
        if value not in found or not found[value]['height']:
            found[value]=item
        return True

    def definitions(items,remote=False):
        if not isinstance(items,list):
            return False
        usable=False
        for file in items[:64]:
            if not isinstance(file,dict):
                continue
            value=file.get('videoUrl') or file.get('url') or file.get('src')
            if not isinstance(value,str):
                continue
            target=public_reference(page,value)
            if target and SOURCE_LIST_PATH.search(target.path):
                if not remote and target.netloc==url.netloc and len(endpoints)<4:
                    endpoints[target.geturl()]=None
                continue
            label=file.get('quality') or file.get('label') or file.get('height')
            usable=add(value,label,file.get('format'),file) or usable
            usable=add(file.get('fallback'),label,file.get('format'),file) or usable
        return usable

    def sources(node,kind=None,depth=0):
        if depth>6:
            return
        if isinstance(node,list):
            definitions(node)
            for child in node[:64]:
                if isinstance(child,str):
                    add(child,None,kind)
        elif isinstance(node,dict):
            definitions([node])
            for key,value in node.items():
                if not isinstance(key,str):
                    continue
                if re.fullmatch(r'(?:m3u8_)?(?:[0-9]{3,4}p?|[48]k|auto)|m3u8',key,re.I):
                    for part in (value if isinstance(value,list) else [value]):
                        if isinstance(part,dict):
                            definitions([dict(part,quality=key)])
                        else:
                            add(part,key,'hls' if key.startswith('m3u8') else kind)
                elif key in ('standard','download','hls','h264','av1','avc1','mp4','webm','h265'):
                    if isinstance(value,str):
                        add(value,None,key)
                    else:
                        sources(value,key if key in ('hls','mp4','webm') else kind,depth+1)
    main=[items for primary,items in parser.videos if primary and any(v for v,_ in items)]
    # On generic pages, an identified HTML player outranks unrelated metadata
    # and library examples. Site-specific player data can add real renditions.
    verified_uploaders=[]
    for script in parser.scripts if expected or not main else ():
        for data in configuration(script):
            model=data.get('videoModel') or {}
            if isinstance(model,dict):
                if expected and model.get('idHashSlug') and model['idHashSlug']!=expected[1]:
                    raise Problem('Source video identity changed',reason='identity')
                if expected and expected[0]==HOSTS['xh']:
                    for entry,name in player_labels(data,model,expected[1]):
                        if entry.get('isUploader') is True:
                            verified_uploaders.append(name)
                        elif entry.get('isTag') is True or entry.get('isCategory') is True:
                            parser.tags.append(name)
                            if entry.get('isCategory') is True:
                                categories.append(name)
                sources(model.get('sources'))
            player=data.get('xplayerSettings')
            if isinstance(player,dict):
                sources(player.get('sources'))
            definitions(data.get('mediaDefinitions'))
            if not expected and not any(primary for primary,_ in parser.videos):
                sources(data.get('sources'))
            if expected and expected[0]==HOSTS['sb']:
                sources(data)
        for label,value in re.findall(r'''\bstream_url_(\w+)\s*=\s*["']([^"']+)''',script):
            if not expected or expected[0]==HOSTS['sb']:
                add(value.replace(r'\/','/'),label)
    if structured and (expected or not main):
        add(structured.get('contentUrl'),structured.get('height'))
    xv=xv_settings(parser.scripts) if expected and expected[0]==HOSTS['xv'] else {}
    add(xv.get('VideoUrlLow'))
    add(xv.get('VideoUrlHigh'))
    add(xv.get('VideoHLS'),kind='hls')
    errors=[]
    if parser.stream_key and expected and expected[0]==HOSTS['sb'] and not found and not main:
        endpoints[urljoin(page,'/api/videos/stream')]=urlencode(dict(id=parser.stream_key,data=0))
    for endpoint,body in endpoints.items():
        try:
            raw=read_page(endpoint,body) if body else read_page(endpoint)
            data=json.loads(raw)
            if body:
                before=len(found)
                sources(data)
                usable=len(found)>before
            else:
                usable=definitions(data,True)
            if not usable:
                errors.append(Problem('No supported media in the source list',stage='source_list'))
        except Problem as exc:
            exc.issue['stage']='source_list'
            if (isinstance(exc,Denied) or exc.issue.get('reason')=='cancelled'
                    or (recovery and exc.issue.get('status')==503)):
                raise
            errors.append(exc)
        except (ValueError,TypeError,RecursionError):
            errors.append(Problem('Remote source list unavailable',stage='source_list'))
    if expected and expected[0]==HOSTS['xh'] and len(set(parser.preloads))==1:
        add(parser.preloads[0])
    players=main or [items for _,items in parser.videos if any(v for v,_ in items)]
    if not expected and not players and not found:
        for value in typed_player_files(parser):
            add(value,kind='mp4',opaque=True)
    if not found and len(players)>1:
        raise Problem('Multiple players. Open the page to choose a video')
    if len(players)==1 and (main or not found):
        for value,label in players[0]:
            if target:=public_reference(page,value):
                add(target.geturl(),label)
    if errors and not found:
        raise errors[0]
    title=(html.unescape(xv.get('VideoTitle','')) or text_field(structured.get('name'))
           or unique_name(parser.page_fields.get('og:title')) or text_field(parser.title))
    default_posters=[value for primary,value in parser.posters if primary] or [value for _,value in parser.posters]
    fields=parser.page_fields
    result=dict(page=page,identified=bool(parser.canonical),title=title[:500],site=url.hostname,
                language=parser.language[:64],author=author[:500],tags=labels(parser.tags),
                uploader=(unique_name(verified_uploaders) or uploader)[:500],
                published=(text_field(structured.get('datePublished') or structured.get('releaseDate'))
                           or unique_name(fields.get('datepublished')) or unique_name(fields.get('video:release_date')))[:64],
                uploaded=(text_field(structured.get('uploadDate')) or unique_name(fields.get('uploaddate'))
                          or unique_name(fields.get('video:upload_date')))[:64],
                thumbnail=artwork(page,structured.get('thumbnailUrl'),structured.get('thumbnail'),
                                  xv.get('ThumbUrl169'),xv.get('ThumbUrl'),unique_name(default_posters),
                                  fields.get('thumbnailurl'),fields.get('og:image:secure_url'),fields.get('og:image')),
                duration=text_field(structured.get('duration'))[:64],
                headline=text_field(structured.get('name'))[:500],
                description=text_field(structured.get('description'))[:4000],
                categories=labels(categories)[:20],
                files=[f for f in found.values() if f['ext']!='m3u8'],
                streams=[f for f in found.values() if f['ext']=='m3u8'])
    if errors:
        result['sourceListFailed']=True
    return result


VIDEO_ID_FIELDS = {'id','v','video','video_id'}
PAGE_FIELDS = {'page','p','offset','start'}


def numeric_query(value):
    result={}
    if value:
        for pair in value.split('&'):
            key,_,number=pair.partition('=')
            if key in result or not re.fullmatch(r'[0-9]{1,16}',number):
                return None
            result[key]=int(number)
    return result


def playlist_next(parser,current,url,xv):
    original=numeric_query(url.query)
    if original is None:
        return None
    explicit=set()
    numbered={}
    for _,href,rel,scope in parser.links:
        if 'next' not in rel and not (xv and 'pager' in scope):
            continue
        target=public_reference(current,href)
        if not target or target.netloc!=url.netloc:
            continue
        query=numeric_query(target.query)
        if query is None or ({key:value for key,value in query.items() if key not in PAGE_FIELDS}
                             != {key:value for key,value in original.items() if key not in PAGE_FIELDS}):
            continue
        if xv:
            route=XV_PLAYLIST.fullmatch(target.path)
            if not route or route.group(1,2,3)!=xv.group(1,2,3):
                continue
        elif target.path.rstrip('/')!=url.path.rstrip('/'):
            continue
        address=target.geturl()
        if 'next' in rel:
            explicit.add(address)
        elif xv and 'pager' in scope:
            here=XV_PLAYLIST.fullmatch(urlsplit(current).path)
            here_query=numeric_query(urlsplit(current).query) or {}
            start=int(here[4] or here_query.get('page',here_query.get('p',0)))
            number=int(route[4] or query.get('page',query.get('p',0)))
            if number>start:
                numbered.setdefault(number,set()).add(address)
    choices=explicit or (numbered[min(numbered)] if numbered else set())
    return next(iter(choices)) if len(choices)==1 else None


def playlist(page,source,read_page,limit):
    url=hls.public_url(page)
    host=provider(url.hostname)
    ph=re.fullmatch(r'/playlist/([0-9]{1,16})/?',url.path) if host==HOSTS['ph'] else None
    sb=re.fullmatch(r'/([a-z0-9]+)/playlist(?:/[\w.+~-]+)?/?',url.path,re.I|re.ASCII) if host==HOSTS['sb'] else None
    xv=XV_PLAYLIST.fullmatch(url.path) if host==HOSTS['xv'] else None
    generic=not host and PLAYLIST_PATH.fullmatch(url.path)
    if not (ph or sb or xv or generic):
        raise Problem('Unsupported playlist')
    parser=Player(playlist=True)
    parser.feed(source)
    collection=page_object(parser,page,{'ItemList','CollectionPage','Playlist','MusicPlaylist'})
    tags=labels([*keywords(collection),*parser.playlist_tags])
    reported=collection.get('numberOfItems')
    reported=int(str(reported)) if re.fullmatch(r'[0-9]{1,10}',str(reported)) else None
    if xv and reported is None and len(parser.playlist_counts)==1:
        reported=next(iter(parser.playlist_counts))
    lazy=None
    if ph:
        scripts='\n'.join(parser.scripts)
        count=re.search(r'\bitemsCount\s*=\s*([0-9]{1,10})\b',scripts)
        if not count:
            count=re.match(r'\s*var\s+itemsCount\s*=\s*([0-9]{1,10})\b',source)
        if reported is None and count:
            reported=int(count[1])
        load=re.search(r'''\blazyloadUrl\s*=\s*["'](/playlist/viewChunked\?[^"'\s]+)''',scripts)
        if load:
            lazy=public_reference(page,html.unescape(load[1]))
    current=page
    seen={page}
    members={}
    failed=False
    for number in range(1,limit+2):
        before=len(members)
        for tag,href,rel,scope in parser.links:
            if tag!='a' or 'next' in rel or 'pager' in scope or 'playlist' in scope:
                continue
            target=public_reference(current,href)
            if not target or target.netloc!=url.netloc:
                continue
            address=target.geturl()
            key=identity(address)
            if ph:
                # The initial page has recommendations. Subsequent chunks are
                # already tied to this playlist by the declared chunk endpoint.
                if number==1 and 'playlist-members' not in scope:
                    continue
                query=re.fullmatch(r'viewkey=[a-zA-Z0-9]{1,32}(?:&pkey=([0-9]{1,16}))?',target.query)
                if not key or not query or query[1] not in (None,ph[1]):
                    continue
                address=urljoin(page,'/view_video.php?viewkey='+key[1])
            elif sb:
                match=re.match(r'^/([a-z0-9]+)-[a-z0-9]+/playlist/',target.path,re.I)
                if not key or not match or match[1]!=sb[1] or target.query:
                    continue
            else:
                if 'video-card' not in scope and 'playlist-members' not in scope:
                    continue
                if xv:
                    if not key or target.query:
                        continue
                elif generic:
                    query=numeric_query(target.query)
                    if (query is None or set(query)-VIDEO_ID_FIELDS or len(query)>1 or not single(address)
                            or MEDIA.search(target.path) or not re.fullmatch(r'/[a-zA-Z0-9/_~.+-]+',target.path)):
                        continue
                    numeric=NUMERIC_VIDEO.fullmatch(target.path) or re.fullmatch(r'/(?:watch|play|videos?)/([0-9]{1,16})/?',target.path,re.I)
                    declared=next(iter(query.values()),None)
                    if numeric:
                        if declared is not None and declared!=int(numeric[1]):
                            continue
                        declared=int(numeric[1])
                    if not query and re.fullmatch(r'/(?:watch|play|videos?)/?',target.path,re.I):
                        continue
                    if any(field.startswith('member-id:') and not (field[10:].isdigit() and declared is not None
                               and field[10:].lstrip('0')==str(declared).lstrip('0')) for field in scope):
                        continue
                    key=address
            members.setdefault(key,address)
            if len(members)>limit:
                break
        if len(members)>limit or (reported is not None and reported>limit):
            break
        if lazy and len(members)>before:
            query=[pair for pair in lazy.query.split('&') if pair and not pair.startswith('page=')]
            current=lazy._replace(query='&'.join([*query,f'page={number+1}'])).geturl()
        else:
            current=playlist_next(parser,current,url,xv)
        if not current or current in seen or number==limit+1:
            break
        seen.add(current)
        try:
            source=read_page(current)
        except Problem as exc:
            exc.issue['stage']='source_list'
            if isinstance(exc,Denied) or not members or exc.issue.get('reason')=='cancelled':
                raise
            failed=True
            break
        parser=Player(playlist=True)
        parser.feed(source)
    result=dict(reported=reported,urls=list(members.values()),tags=tags)
    if failed:
        result['sourceListFailed']=True
    return result


def fallback(client,page,source,result):
    """Optional distro yt-dlp parser, given only the already fetched HTML."""
    key=identity(page)
    if not key or key[0] not in (HOSTS['ph'],HOSTS['xh'],HOSTS['sb']) or result['page']!=page:
        return result
    client.check()
    try:
        raw=subprocess.run(['/usr/bin/python3','-I','-B','-c',OFFLINE_PARSER],
            input=json.dumps([key[0].split('.')[0],page,source]).encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            timeout=client.timeout(8),check=True,env={'PATH':'/usr/bin:/bin'}).stdout
        files=json.loads(raw)
    except (OSError,subprocess.SubprocessError,ValueError):
        return result
    client.check()
    existing={item['url'] for item in result['files']+result['streams']}
    for value,label in files:
        if value in existing:
            continue
        existing.add(value)
        try:
            parsed=hls.public_url(value,playlist=True)
        except Problem:
            continue
        ext=MEDIA.search(parsed.path)
        if ext:
            fmt=ext[1].lower()
            result['streams' if fmt=='m3u8' else 'files'].append(dict(url=value,height=height(label),ext=fmt))
    return result


# Avoid a second network stack, browser cookies, configuration files and media downloads.
OFFLINE_PARSER="""
import json,sys,types
def guard(event,args):
    if event.startswith(('socket.','subprocess.')) or event=='os.system':
        raise PermissionError
sys.addaudithook(guard)
from yt_dlp import YoutubeDL
from yt_dlp.extractor import gen_extractor_classes
provider,url,body=json.load(sys.stdin)
with YoutubeDL(dict(quiet=True,no_warnings=True,skip_download=True,cachedir=False),auto_init=False) as ydl:
    parser=next(cls for cls in gen_extractor_classes()
                if cls.ie_key().lower()==provider and cls.suitable(url))(ydl)
    parser._download_webpage_handle=lambda *a,**kw:(body,types.SimpleNamespace(url=url))
    parser._download_webpage=lambda *a,**kw:body
    parser._extract_m3u8_formats=lambda address,*a,**kw:[dict(url=address)]
    parser.initialize()
    data=parser._real_extract(url)
    print(json.dumps([(f.get('manifest_url') or f['url'],f.get('height')) for f in data['formats'][:64]
                      if not f.get('has_drm') and f.get('vcodec')!='none' and f.get('acodec')!='none']))
"""

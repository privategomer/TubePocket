"""Real Firefox with a loopback fixture and a test-only GM transport bridge."""
import base64
from email.message import Message
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pocket
from discovery import HOSTS
from test_pocket import clip, pairing_fixture, prepare_cli, row
from test_hls import FakeHTTPS, MASTER, TRACK, Response
from browser_views import start_independent_review

LONG_VIDEO='/videos/a-long-synthetic-title-with-several-words-and-a-video-id-xhA1234'

def fixture(path):
    if path.startswith('/web/provider-'):
        count='<script>var itemsCount=398 || 0;</script>' if path=='/web/provider-playlist' else ''
        return ('<title>Provider</title>'+count+'<script defer src="/paired-setup.js"></script>'
                '<script defer src="/exact-provider.js"></script>')
    if path=='/tagtest/playlist':
        return ('<title>Tag playlist</title><div class="playlist-tags"><a rel="tag">Echoes</a></div>'
                '<div class="playlist-videos">'
                '<a href="/taglist1/video/test">First</a><a href="/taglist2/video/test">Second</a></div>'
                '<script defer src="/bridge.js"></script>')
    if path.startswith(('/tag','/web/tag')) and '/video/' in path:
        ident=path.split('/video/')[0].rsplit('/',1)[1]
        tags='travel, trip=old'
        if ident.startswith('tagstream'):
            return (f'<title>Tag stream</title><meta name="keywords" content="{tags}">'
                    '<video controls src="https://media.example.org/tag-master.m3u8"></video>'
                    '<script defer src="/bridge.js"></script>')
        if ident in ('tag001','taglist2'):
            tags+=', forest'
        return (f'<title>Tag fixture {ident}</title><meta name="keywords" content="{tags}">'
                f'<a download href="https://media.example.org/{ident}-720p.mp4">720p</a>'
                '<script defer src="/bridge.js"></script>')
    if path.startswith('/fallback') and path.endswith('/video/trail'):
        case=path.removeprefix('/fallback').split('/',1)[0]
        author={'present':'Nora','blank':' \t\u0085\u2003',
                'spaced':'Nora\u0085Lane','zero':'Nora'}.get(case)
        metadata={'@type':'VideoObject','interactionStatistic':
                  dict(interactionType='WatchAction',userInteractionCount=0)}
        if case in ('dated','undated'):
            metadata['uploadDate']='2009-11-02'
        if case=='dated':
            metadata['datePublished']='1973-03-01'
        return ('<title>Trail</title>'
                + (f'<meta name="author" content="{author}">' if author is not None else '')
                + ('<meta name="keywords" content="\u0085, \u0085\u0085">' if case=='tags' else '')
                + '<script type="application/ld+json">'+json.dumps(metadata)+'</script>'
                  '<a download href="https://media.example.org/trail-720p.mp4">720p</a>'
                  '<script defer src="/paired-setup.js"></script><script defer src="/exact.js"></script>')
    if path in ('/web/paired-native','/web/paired-selection'):
        return ('<title>Paired userscript</title><video controls></video>'
                '<script defer src="/paired-setup.js"></script>'
                '<script defer src="/exact.js"></script>')
    if path=='/web/discovery':
        return '<title>Discovery</title><video controls></video><script defer src="/bridge.js"></script>'
    if path=='/web/choice':
        return """<title>Detached selection</title>
            <video data-sources='[{"type":"hls","src":"https://media.example.org/first.m3u8"},
            {"type":"hls","src":"https://media.example.org/later.m3u8"}]'></video>"""
    if path=='/web/unloaded':
        return '<title>Playback only</title><video controls></video>'
    if path==LONG_VIDEO:
        return """<title>Declared list</title><video data-media-definitions='[
            {"format":"mp4","remote":true,"videoUrl":"/source-list"}]'></video>"""
    if path=='/videos/second':
        return """<title>Second item</title><video></video>
            <link rel="preload" as="video" href="https://media.example.org/second-720p.mp4">"""
    if path in ('/videos/bulk-one','/videos/bulk-two','/videos/bulk-three','/videos/bulk-four'):
        title = 'Bulk '+path.split('-')[-1]
        return f'<title>{title}</title><a download href="https://media.example.org/{title[-3:]}-1080p.mp4">1080p</a>'
    if path in ('/videos/dc-one','/videos/dc-two','/videos/dc-three'):
        ident = path.rsplit('-',1)[-1]
        title = 'Candidate '+ident
        if ident=='three':
            title+=' walks across the northern mountains, just before the first snowfall'
        heights = (1440,1080) if ident=='one' else (1080,720) if ident=='three' else (720,)
        links = ''.join(f'<a download href="https://media.example.org/{ident}-{height}p.mp4">{height}p</a>'
                        for height in heights)
        return f'<title>{title}</title><meta name="author" content="Fixture Writer">'+links
    if path.startswith('/web/history-address/'):
        return ('<title>Long saved source</title>'
                '<a download href="https://media.example.org/main-1080p.mp4">1080p</a>'
                '<script defer src="/bridge.js"></script>')
    if path in ('/web/history?id=42','/web/history?id=43'):
        return ('<title>Saved source '+path[-2:]+'</title>'
                '<a download href="https://media.example.org/main-1080p.mp4">1080p</a>'
                '<script defer src="/bridge.js"></script>')
    if path=='/web/cards':
        cards=[]
        for i in range(60):
            video=f'<video muted loop preload="none" src="https://cdn.example.org/{i}-240p.mp4"></video>'
            link=f'<a href="/{i}/video/other">'
            cards.append([link+video+'</a>',f'<div class="video-item">{link}Next</a>{video}</div>',
                          f'<div class="thumbnail">{video}</div>'][i%3])
        return ('<title>Featured</title><video controls preload="none" src="https://cdn.example.org/main-360p.mp4"></video>'
                +''.join(cards)+'<script defer src="/bridge.js"></script>')
    if path=='/web/streams':
        return """<title>Alternate sources</title>
        <video></video><a href="https://cdn.example.org/direct-480p.mp4">File</a>
        <script type="application/json">{"mediaDefinitions":[
          {"format":"hls","quality":480,"videoUrl":"https://cdn.example.org/small.m3u8"},
          {"format":"hls","quality":[480,1080],"videoUrl":"https://cdn.example.org/multi.m3u8"},
          {"format":"hls","quality":"1080","videoUrl":"https://cdn.example.org/high.m3u8"},
          {"format":"hls","quality":"720p","videoUrl":"https://cdn.example.org/middle.m3u8"}
        ]}</script><script defer src="/bridge.js"></script>"""
    if path=='/web/mixed':
        return """<title>Field study</title>
        <meta property="og:video" content="https://media.example.org/clip.mp4?private=1">
        <meta property="og:video:height" content="360">
        <video></video><video></video>
        <script type="application/json">{"sources":[
          {"type":"application/x-mpegURL","src":"https://media.example.org/list.m3u8"},
          {"remote":true,"src":"https://media.example.org/files.mp4"}
        ]}</script>
        <script defer src="/bridge.js"></script>"""
    if path=='/web/passive':
        return """<title>Private example</title>
        <video preload="none" data-setup='{"sources":[
          {"type":"application/x-mpegURL","quality":[720,1440,1080,480,360],"src":"https://media.example.org/master.m3u8?private=1"}
        ]}'></video>
        <a href="https://media.example.org/sample-480p.demo.mp4?private=2">Separate file</a>
        <script defer src="/bridge.js"></script>"""
    if path=='/web/qualities':
        return r"""<title>Playback options</title>
        <meta property="og:video" content="https://cdn.example.org/previews/360p.mp4">
        <video src="blob:https://example.org/test"></video>
        <aside><button data-quality="4320">8K</button></aside>
        <button data-quality="240">240p</button>
        <script type="application/json">{"sources":[bad]}</script>
        <script type="application/json">{"mediaDefinitions":[
          {"format":"hls","quality":[720,1080],"videoUrl":"https:\/\/cdn.example.org\/list.m3u8"},
          {"format":"dash","quality":"480","videoUrl":"https://cdn.example.org/list.mpd"},
          {"format":"mp4","quality":"","videoUrl":"https://cdn.example.org/lookup?key=private"}
        ]}</script>
        <script defer src="/bridge.js"></script>"""
    if path=='/web/players':
        return """<title>Two players</title>
        <a href="https://cdn.example.org/first.mp4?token=test">720p</a>
        <video><source label="1080p" src="https://cdn.example.org/high.mp4">
        <source label="720p" src="https://cdn.example.org/first.mp4?token=test"></video>
        <video src="https://media.example.org/second.webm" data-height="720"></video>
        <video src="https://cdn.example.org/manifest.m3u8"></video>
        <video src="http://cdn.example.org/plain.mp4"></video>
        <script defer src="/bridge.js"></script>"""
    if path=='/web/links':
        return """<title>Downloads</title><meta name="author" content="First">
        <a download href="https://cdn.example.org/a.mp4">Part A 720p</a>
        <a download href="https://cdn.example.org/b.mp4">Part B 1080p</a>
        <script defer src="/bridge.js"></script>"""
    if path=='/web/empty':
        return '<title>Empty page</title><script defer src="/bridge.js"></script>'
    if path=='/web/stream':
        return """<title>Stream</title><video src="https://cdn.example.org/stream.mpd"></video>
        <script defer src="/bridge.js"></script>"""
    if path=='/template':
        return '<title>Unpaired</title><script defer src="/template.js"></script>'
    if path == '/p/playlist/review-limit':
        entries=''.join(f'<a href="/fixture{i}/video/example">Video {i}</a>' for i in range(1,381))
        return '<title>Review limit</title><div class="playlist-videos">'+entries+'</div><script defer src="/bridge.js"></script>'
    if path == '/p/playlist/list':
        return """<!doctype html><title>Sample collection</title>
        <style>body{margin:0;width:100vw}header{position:fixed;inset:0 auto auto 0;width:100vw}
        main{width:100vw}</style><header>Sample navigation</header><main>Sample content</main>
        <a href="/p-a/playlist/one">First</a>
        <a href="/p-a/playlist/one">First</a>
        <a href="/p-b/playlist/two">Second</a>
        <a href="/p-c/playlist/three">Third</a>
        <a href="/p-d/playlist/four">Unknown</a>
        <a href="/else/video/foo">Not a member</a>
        <script defer src="/bridge.js"></script>"""
    if path=='/recovered/video/canonical':
        return fixture('/p-c/playlist/three')
    if path=='/missing/video/':
        return fixture('/p-a/playlist/one')
    if path.startswith('/p-a/'):
        return f"""<title>First / title</title>
        <meta name="keywords" content="demo, test">
        <a download href="https://video.{HOSTS['sb_cdn']}/480p.mp4">480p</a>
        <a download href="https://video.{HOSTS['sb_cdn']}/720p.mp4">720p</a>"""
    if path.startswith('/p-b/'):
        return """<title>Second</title><base href="https://files.example.org/dir/">
        <video><source label="480p" src="one.mp4"></video>"""
    if path.startswith('/p-c/'):
        return f"""<title>Third</title>
        <a download href="https://video.{HOSTS['sb_cdn']}/alt.mp4">720p</a>
        <a download href="https://video.{HOSTS['sb_cdn']}/low.mp4">480p</a>
        <script>stream_url_1080p="https://video.{HOSTS['sb_cdn']}/file.mp4"</script>"""
    if path in ('/z/video/unloaded','/z/video/sample+video+title'):
        return f'<title>Unloaded video</title><a download href="https://video.{HOSTS["sb_cdn"]}/1080p.mp4">1080p</a>'
    if path=='/streamonly/video/test':
        return '<video src="https://media.example.org/mid.m3u8"></video><script defer src="/bridge.js"></script>'
    if path=='/multiple/video/test':
        return '<video src="https://media.example.org/a-720p.mp4"></video><video src="https://media.example.org/b-720p.mp4"></video>'
    if path.startswith('/p-g/'):
        return f'<title>Fresh</title><a download href="https://video.{HOSTS["sb_cdn"]}/1080p.mp4">1080p</a>'
    if path.startswith('/p-d/'):
        return f"""<title>Unknown</title><a download href="https://video.{HOSTS['sb_cdn']}/m.mp4">File</a>"""
    if path in ('/low/video/title','/unknown/video/title'):
        quality='480p' if path.startswith('/low/') else 'File'
        return f'''<title>Review example</title>
        <a download href="https://video.{HOSTS["sb_cdn"]}/low.mp4">{quality}</a>
        <script defer src="/bridge.js"></script>'''
    if path in ('/other/video/title','/live/video/title','/leave/video/title','/hold/video/title','/a/video/title','/e/video/title','/f/video/title'):
        return f"""<title>Single title</title>
        <script type="application/ld+json">{{"@type":"VideoObject","height":1080,"contentUrl":"https://video.{HOSTS['sb_cdn']}/new.mp4"}}</script>
        <script defer src="/bridge.js"></script>"""
    return ''

class BrowserHTTPS(FakeHTTPS):
    def __init__(self,files):
        super().__init__(files)
        self.probes=[]
        self.direct={}

    def __call__(self,host,timeout,**kwargs):
        stream=super().__call__(host,timeout,**kwargs)
        fixture=self
        class Connection:
            def request(self,method,target,headers):
                self.direct=method=='HEAD' or 'Range' in headers
                if not self.direct:
                    return stream.request(method,target,headers)
                assert set(headers)<= {'User-Agent','Accept-Encoding','Range'}
                self.url='https://'+host+target
                fixture.probes.append((method,self.url))
            def getresponse(self):
                if not self.direct:
                    return stream.getresponse()
                response=Response(b'x',fixture.direct.get(self.url,200))
                response.headers=Message()
                response.headers['Content-Type']='video/mp4'
                response.headers['Content-Length']='12345'
                return response
            def close(self):
                stream.close()
        return Connection()


class Fixture(pocket.LocalHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path=='/source-list':
            assert not self.headers.get('Cookie') and not self.headers.get('Referer')
            raw=b'[{"format":"mp4","quality":"720","videoUrl":"https://media.example.org/first.mp4"}]'
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        content = fixture(self.path)
        if self.path=='/tag005/video/test' and getattr(self.server,'spaced_tags',False):
            content=content.replace('trip=old','trip = old')
        if getattr(self.server,'fresh_tag_detection',False):
            content = content.replace('travel, trip=old','outdoors, trip=fresh')
        if self.path in ('/template.js','/bridge.js','/paired-setup.js'):
            exact=self.path=='/paired-setup.js'
            script = ((pocket.ROOT/'pocket.template.js').read_text() if self.path=='/template.js'
                      else '' if exact else pocket.render_script(self.server.key))
            # Only the synthetic provider paths simulate the original host.
            script=script.replace('matchesHost(location.hostname,providers.sb)', '''matchesHost(
                location.pathname.startsWith('/web/') || location.pathname.startsWith('/taglist') ||
                location.pathname==='/tagtest/playlist'?location.hostname:providers.sb,providers.sb)''')
            script=script.replace('async function readHtml(response)',
                'window.testHtml=readHtml; window.testMembers=members; async function readHtml(response)')
            # Share the mock userscript storage across two synthetic hostnames.
            script=script.replace('const panelHost=location.hostname',
                "const panelHost=(location.pathname.startsWith('/web/')?'docs.example.org':'example.org')")
            script=script.replace('const pageOrigin=location.origin;', "const pageOrigin='https://watch.example.org';")
            content = """
            window.helperCalls=window.submits=0;window.budgets=[];
            function GM_getValue(k,def){return JSON.parse(localStorage.getItem(k))??def}
            function GM_setValue(k,v){localStorage.setItem(k,JSON.stringify(v))}
            function GM_addValueChangeListener(k,cb){
                window.addEventListener('storage',e=>{
                    if(window.skipWatch && k==='tabSignal' && e.key===k && JSON.parse(e.newValue).action==='watch'){
                        window.missedWatch=true;
                        return;
                    }
                    if(e.key===k) cb(k,JSON.parse(e.oldValue),JSON.parse(e.newValue),true);
                });
            }
            window.closeCalls=0;
            window.receiptChecks=0;
            window.posterCalls=0;
            window.cardsBuilt=0;
            window.divsBuilt=0;
            const makeElement=document.createElement.bind(document);
            document.createElement=function(name,...rest){
              if(name==="article") window.cardsBuilt++;
              if(name==="div") window.divsBuilt++;
              return makeElement(name,...rest);
            };
            const GM_info=location.pathname==='/web/provider-session'?{isIncognito:true,container:{id:'3'}}:
              location.hash==='#container'?{isIncognito:true,container:{id:'4'}}:
              {isIncognito:location.hash==='#private-window'};
            let tabData;
            function GM_saveTab(tab){
                if(document.hidden && tabData?.tubePocket && !tab.tubePocket)
                    localStorage.setItem('hiddenUnregistered','yes');
                tabData=tab;
                sessionStorage.setItem('registered',tab.tubePocket?'video':'empty');
                if(tab.tubePocket) localStorage.setItem('mockTab-'+tab.tubePocket.info.id,JSON.stringify(tab));
            }
            function GM_getTabs(cb){
              if(location.pathname==='/streamonly/video/test') return cb({one:tabData,...window.batchTabs});
              if(location.pathname.startsWith('/web/')) return cb({one:tabData,two:tabData,...window.batchTabs});
              if(window.testTabIds){
                cb(Object.fromEntries(window.testTabIds.map(id=>[id,GM_getValue('mockTab-'+id,{})])));
                return;
              }
              const row=tabData.tubePocket;
              cb({a:{tubePocket:{...row,best:{...row.best,height:480}}},b:tabData,
                  c:{tubePocket:{...row,token:'f'.repeat(32),page:location.origin+'/g/video/title',info:{...row.info,id:'g',title:'Fresh'}}},d:{}});
            }
            function GM_registerMenuCommand(name,fn){
                if(name==='Open TubePocket') window.openPocket=fn;
            }
            if(location.hash==='#idle'){
                window.statusCalls=0;
                window.scans=0;
                window.badgeReplies=0;
                window.badgeTimers=0;
                const schedule=setTimeout;
                window.setTimeout=(fn,ms,...args)=>{
                    if(ms===6000) window.badgeTimers++;
                    return schedule(fn,ms,...args);
                };
                window.setInterval=fn=>{window.pollNow=fn;return 0};
            }
            function GM_xmlhttpRequest(opts) {
                window.helperCalls++;
                if(location.hash==='#offline-panel') return opts.onerror();
                const {op,budgetMs}=JSON.parse(opts.data);
                if(op==='submit') window.submits++;
                if(budgetMs) window.budgets.push(budgetMs);
                if(op==='settings' && window.holdSettings) window.settingsWrites++;
                if(op==='settings' && window.legacyEmbedding) window.legacySettings=JSON.parse(opts.data);
                if(op==='tabState' && JSON.parse(opts.data).ticket){
                    if(++window.receiptChecks<=window.failReads) return opts.onerror();
                }
                if(op==='poster') window.posterCalls++;
                if(location.hash==='#idle' && op==='status') window.statusCalls++;
                if(location.hash==='#idle' && op==='compareNames') window.scans++;
                fetch(location.origin+'/queue',{method:'POST',headers:opts.headers,body:opts.data})
                  .then(async r=>{
                    const reply={status:r.status,responseText:await r.text()};
                    if(window.legacyEmbedding || window.legacyPlaylist){
                        const result=JSON.parse(reply.responseText);
                        if(result.settings){
                            if(window.legacyEmbedding) delete result.settings.embeddingMode;
                            if(window.legacyPlaylist) delete result.settings.skipSavedPlaylistVideos;
                            reply.responseText=JSON.stringify(result);
                        }
                    }
                    if(op==='status' && JSON.parse(reply.responseText).seen===null) window.reusedHistory=true;
                    if(op==='settings' && window.holdSettings && !window.releaseSettings){
                        window.releaseSettings=()=>opts.onload(reply);
                        return;
                    }
                    if(op==='submit' && window.loseReceipt) return opts.onerror();
                    if((op==='submit' || op==='upgrade') && window.deferSubmit){
                        window.finishSubmit=()=>opts.onload(reply);
                        return;
                    }
                    if(op==='reviewDirect' && window.deferDirect){
                        window.deferDirect=false;
                        window.finishDirect=()=>opts.onload(reply);
                        return;
                    }
                    if(op==='reviewHls' && window.deferHls){
                        window.finishReview=()=>opts.onload(reply);
                        return;
                    }
                    if(op==='discover' && window.holdPage===JSON.parse(opts.data).url){
                        window.finishPage=()=>opts.onload(reply);
                        return;
                    }
                    if(op==='tabState' && JSON.parse(opts.data).ticket)
                        window.receiptState=JSON.parse(reply.responseText).state;
                    opts.onload(reply);
                    if(location.hash==='#idle' && op==='badge') window.badgeReplies++;
                  })
                  .catch(opts.onerror);
            }
            """
            if exact:
                content += """
                const attach=Element.prototype.attachShadow;
                Element.prototype.attachShadow=function(options){
                    const root=attach.call(this,options);
                    // The paired script decompresses the panel asynchronously.
                    // Never expose an empty shadow root to a WebDriver readiness poll.
                    if(options.mode==='closed') Object.defineProperty(window,'pairedRoot',{
                        configurable:true,get:()=>root.firstElementChild ? root : null
                    });
                    return root;
                };
                if(location.pathname==='/web/paired-native'){
                    window.playback=[];
                    const player=document.querySelector('video');
                    player.addEventListener('playing',()=>{
                        playback.push(player.muted);
                        player.dataset.hls='https://media.example.org/native.m3u8';
                    });
                    window.blobReady=fetch('/native.webm').then(r=>r.blob()).then(blob=>{
                        player.src=URL.createObjectURL(blob);
                        return true;
                    });
                }
                """
            else:
                content += script.replace('mode:"closed"','mode:"open"').replace('window.close();','window.closeCalls++;')
        if self.path=='/exact-provider.js':
            # Supply the page URL lexically. The paired script and loopback transport are unchanged.
            raw=(b'(function(location){\n'+self.server.exact_script+
                 b'\n})(new URL(decodeURIComponent(window.location.hash.slice(1))));')
        elif self.path=='/exact.js':
            raw=self.server.exact_script
        elif self.path=='/native.webm':
            raw=self.server.native_media
        else:
            raw=content.encode()
        if self.path.startswith(('/recovered/video/','/moved/video/','/away/video/')):
            assert not self.headers.get('Cookie') and not self.headers.get('Referer')
        redirects={'/redirect/video/test':'/never/video/follow',
                   '/recovered/video/':'/recovered/video/canonical','/moved/video/':'/z/video/unloaded'}
        if hasattr(self.server,'other_origin'):
            redirects['/away/video/']=self.server.other_origin+'/away/video/canonical'
        if self.path in redirects:
            self.send_response(302)
            self.send_header('Location',redirects[self.path])
            self.end_headers()
            return
        self.send_response({'/deny/video/test':403,'/limited/video/test':429,'/limited/video/':429}.get(self.path,200))
        kind=('text/javascript; charset=utf-8' if self.path.endswith('.js') else
              'video/webm' if self.path=='/native.webm' else 'text/html; charset=utf-8')
        self.send_header('Content-Type',kind)
        media='blob:' if self.path=='/web/paired-native' else "'none'"
        policy=f"default-src 'self'; img-src 'self' data:; style-src 'unsafe-inline'; media-src {media}"
        if hasattr(self.server,'other_origin'):
            policy+="; connect-src 'self' "+self.server.other_origin
        self.send_header('Content-Security-Policy',policy)
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

def until(fn, seconds=15):
    start=time.monotonic()
    while time.monotonic()-start < seconds:
        if fn():
            return
        time.sleep(.1)
    raise AssertionError('Timed out waiting for browser or queue')

def check_extension_reader(js,request,url,tmp):
    # Page scripts and Firefox content scripts receive different fetch wrappers.
    # Use the generated reader and detector in an isolated extension on loopback.
    script=pocket.render_script('a'*64)
    detector=script[script.index('const providers='):script.index('const box =')]
    detector=detector.replace('const legacyHost =','let legacyHost =')
    reader=script[script.index('async function readHtml('):script.index('function autoReview(')]
    probe="""
    const snapshot={discovery:true};
    (async()=>{
        const url=location.origin+'/z/video/unloaded';
        const row=await readOne({url,id:await pageId(url)},AbortSignal.timeout(10000));
        const long=location.origin+"""+json.dumps(LONG_VIDEO)+""";
        const listed=await readOne({url:long,id:await pageId(long)},AbortSignal.timeout(10000));
        const doc=document.implementation.createHTMLDocument('');
        doc.body.innerHTML='<video data-hls="https://media.example.org/main.m3u8"></video>'+
            '<video data-hls="https://media.example.org/other.m3u8"></video>';
        const evidence=inspectPage(doc,url);
        const groups=[...doc.querySelectorAll('video')].map(video=>
            evidence.byPlayer.get(video).sources.map(source=>new URL(source.url).pathname));
        doc.body.innerHTML='<video></video><meta property="og:video" content="https://media.example.org/other-1080p.mp4">';
        const player=doc.querySelector('video');
        const fallback=inspectPage(doc,url).byPlayer.get(player).videos;
        Object.defineProperty(player,'currentSrc',{value:'https://media.example.org/main-720p.mp4'});
        const direct=inspectPage(doc,url).byPlayer;
        const heights=rows=>rows.map(row=>row.best.height);
        legacyHost=true;
        const recovered=await readOne({url:location.origin+'/recovered/video/',id:'recovered',height:720},
                                      AbortSignal.timeout(10000));
        document.body.dataset.result=JSON.stringify([row.info.title,row.best.height,
            recovered.info.title,recovered.info.id,recovered.quality,listed.best.height,
            listed.info.sourceWithheld,!!listed.info.sourcePage,groups,heights(fallback),
            heights(direct.get(player).videos),heights(direct.get(null).videos)]);
    })().catch(e=>{document.body.dataset.result=JSON.stringify([e.name,e.message])});
    """
    package=tmp/'reader.xpi'
    with zipfile.ZipFile(package,'w') as archive:
        archive.writestr('manifest.json',json.dumps(dict(name='Loopback reader',version='1.0',manifest_version=2,
            content_scripts=[dict(matches=['http://127.0.0.1/reader'],js=['reader.js'])])))
        archive.writestr('reader.js',detector+reader+probe)
    addon=request('/moz/addon/install',dict(path=str(package),temporary=True))
    try:
        request('/url',{'url':url+'/reader'})
        until(lambda:js("return document.body.dataset.result"))
        result=json.loads(js("return document.body.dataset.result"))
        assert result==['Unloaded video',1080,'Third','recovered',720,720,True,False,
                        [['/main.m3u8'],['/other.m3u8']],[1080],[720],[1080]],result
    finally:
        request('/moz/addon/uninstall',dict(id=addon))
    print('PASS · fetched page detection inside a Firefox extension')

def replace_saved_review(js,click):
    click('reviewPending')
    if js("return $('replaceSavedReview') && !$('replaceSavedReview').hidden"):
        click('replaceSavedReview')


def attention_urls(js,click):
    selected=js("return $('reviewFilters').querySelector('button[aria-pressed=true]').id")
    click('filterExceptions')
    copied=[]
    if js("return !$('attentionLinks').hidden"):
        js("""Object.defineProperty(navigator,'clipboard',{configurable:true,
              value:{writeText:async text=>{window.copied=text}}})""")
        click('copyUrls')
        copied=js("return window.copied").splitlines()
    click(selected)
    return copied


def check_saved_redirects(js,click,web,request,url,tmp):
    original=web.queue
    web.queue=q=pocket.Queue(tmp/'redirect-review')
    q.action(dict(op='settings',rights=True))
    q.action(dict(op='pause',paused=True))
    q.replace_pending({'recovered':720,**{'tab'+str(i):720 for i in range(41)}})
    # The fixture's loopback page simulates the short-ID host in Firefox only.
    retained=url+'/tab0/video/title?id=42'
    page_id='src'+hashlib.sha256((retained+'\n').encode()).hexdigest()[:61]
    q.pending_sources['tab0']=dict(sourcePage=retained,sourceId=page_id)
    request('/url',{'url':url+'/a/video/title'})
    js("""document.cookie='example=private;path=/';
        window.testTabIds=Array.from({length:41},(_,i)=>{
          const id='tab'+i;
          GM_setValue('mockTab-'+id,{tubePocket:{page:location.origin+'/'+id+'/video/title',
            token:'a'.repeat(32),info:{id,title:'Open '+i,heights:[1080,720]},
            best:{height:1080,url:'https://cdn.example.org/main.mp4',ext:'mp4'},
            alternates:[{height:720,url:'https://cdn.example.org/alternate.mp4',ext:'mp4'}]}});
          return id;
        })""")
    js("""const tab=GM_getValue('mockTab-tab0');
        const [page,sourceId]="""+json.dumps([retained,page_id])+""";
        tab.tubePocket.page=page;
        Object.assign(tab.tubePocket.info,{sourcePage:page,sourceId});
        GM_setValue('mockTab-tab0',tab);""")
    click('toggle')
    click('work')
    until(lambda:js("return !$('reviewPending').disabled && !$('pendingLine').hidden"))
    start=len(web.requests)
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed ')"))
    summary=js("return $('note').textContent")
    assert '42 of 42' in summary and 'individually' not in summary,summary
    assert web.requests[start:]==['/recovered/video/','/recovered/video/canonical']
    assert js("""return !$('qualityPicker').checked && $('results').querySelectorAll('.quality select').length===42 &&
        $('filterExceptions').textContent==='Needs attention (0)' && $('tabHelp').hidden && $('allLabel').textContent==='Select visible (42)' &&
        [...$('results').children].every(a=>a.querySelector('.quality select').value==='720')""")
    click('settings')
    click('qualityPicker')
    click('videos')
    assert js("""return $('save').disabled && !$('all').disabled && $('attentionLinks').hidden &&
        $('results').children.length===42 && $('results').firstChild.textContent.includes('Third') &&
        $('results').lastChild.textContent.includes('Open 40') && !$('results').querySelector('input:checked') &&
        [...$('results').querySelectorAll('article')].every(a=>a.querySelector('select').value==='720')""")
    click('settings')
    click('qualityPicker')
    click('videos')
    assert js("""return [...$('results').children].every(a=>a.querySelector('.quality select').value==='720') &&
        $('results').lastChild.textContent.includes('alternate.mp4')""")
    assert len(q.pending)==42 and not q.waiting and not q.active
    with pocket.ThreadingHTTPServer(('127.0.0.1',0),Fixture) as other:
        other.requests=[]
        web.other_origin='http://%s:%d'%other.server_address
        threading.Thread(target=other.serve_forever,daemon=True).start()
        try:
            with q.guard:
                q.replace_pending(dict(away=720,moved=720,tab1=720,limited=720,missing=720))
            # Allow both origins in this fixture's CSP. The reader itself must block the second.
            request('/url',{'url':url+'/other/video/title'})
            until(lambda:js("return location.pathname==='/other/video/title' && typeof window.openPocket==='function'"))
            js("window.testTabIds=Array.from({length:41},(_,i)=>'tab'+i)")
            click('toggle')
            # A new panel can appear before its first status reply. Wait for
            # this page and queue before deciding whether to discard a draft.
            until(lambda:js("""return root && $('rights')?.checked && $('work').textContent==='Queue (5)' &&
                $('results').children.length===1 && $('results').textContent.includes('Single title')"""))
            start_independent_review(js,click,until)
            click('work')
            until(lambda:js("""return $('pendingItems').children.length===5 && !$('reviewPending').disabled &&
                $('reviewPending').textContent==='Open saved choices in Videos (5)'"""))
            start=len(web.requests)
            replace_saved_review(js,click)
            until(lambda:js("""return $('note').textContent.includes('Stopped at 4 of 5 (HTTP 429)') &&
                !$('reviewPending').disabled && !root.querySelector('dialog[open]')"""))
            assert web.requests[start:]==['/away/video/','/moved/video/','/z/video/unloaded','/limited/video/']
            assert not other.requests
            click('videos')
            assert js("""return $('results').children.length===1 &&
                $('results').textContent.includes('Single title') && !window.closeCalls""")
            assert not q.waiting and not q.active and len(q.pending)==5
        finally:
            other.shutdown()
            del web.other_origin
    with q.guard:
        q.replace_pending({'moved':720,**{'tab'+str(i):720 for i in range(41)}})
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(42)')"))
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 42 of 42')"))
    assert js("""return !$('all').disabled && !$('all').checked && $('save').disabled &&
        $('allLabel').textContent==='Select visible (41)' && $('filterExceptions').textContent==='Needs attention (1)'""")
    click('filterExceptions')
    assert js("""return $('results').querySelectorAll('article:not([hidden])').length===1 &&
        $('results').querySelector('article:not([hidden])').textContent.includes('Item changed') &&
        $('results').querySelector('article:not([hidden]) input').disabled &&
        $('all').disabled && $('count').textContent==='0 selected'""")
    click('filterAll')
    click('all')
    click('filterExceptions')
    assert js("""return !$('save').disabled && $('results').querySelectorAll('input:checked').length===41 &&
        $('exceptionSummary').textContent.includes('41 selected videos are hidden') &&
        $('all').disabled && $('results').querySelector('article:not([hidden]) .exclusion')""")
    click('showSelected')
    assert js("""return $('filterSelected').getAttribute('aria-pressed')==='true' &&
        $('results').querySelectorAll('article:not([hidden])').length===41 && $('exceptionSummary').hidden""")
    click('all')
    assert js("return $('save').disabled && !$('results').querySelector('input:checked')")
    click('filterAll')
    click('all')
    assert len(q.pending)==42 and not q.waiting and not q.active
    # A different panel admits one saved choice. Preserve this review's other
    # selections and the changed source while retiring only that saved card.
    independent=dict(info=dict(id='tab1',title='Open 1'),best=dict(height=720,ext='mp4',
                     url='https://cdn.example.org/alternate.mp4'))
    q.action(dict(op='submit',version=3,approved=True,destination=str(q.library),rows=[independent]))
    until(lambda:js("return $('results').children.length===41 && $('results').querySelectorAll('input:checked').length===40"))
    assert js("return $('results').textContent.includes('Item changed')")
    click('save')
    until(lambda:len(q.waiting)==41)
    assert q.pending=={'moved':720} and not q.active
    assert all(job['height']==720 and job['url'].endswith('/alternate.mp4') and not job['tab'] for job in q.waiting)
    unknown='web'+'f'*61
    with q.guard:
        q.replace_pending({'moved':720,unknown:1080})
        q.pending_titles['moved']='Known source'
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(2)')"))
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 2 of 2')"))
    assert js("""const cards=$('results').children;
        return cards[0].textContent.includes('Known source') &&
        cards[0].querySelector('a').href===location.origin+'/moved/video/' &&
        cards[1].textContent.includes('Original title and page were not retained') &&
        cards[1].textContent.includes('Saved reference web') && !cards[1].querySelector('a') &&
        [...cards].every(c=>c.textContent.includes('Forget item'))""")
    target=js("return $('results').lastChild.querySelector('.forgetItem')")
    request('/element/'+next(iter(target.values()))+'/click',{})
    request('/alert/dismiss',{})
    assert q.pending=={'moved':720,unknown:1080}
    request('/element/'+next(iter(target.values()))+'/click',{})
    request('/alert/accept',{})
    until(lambda:q.pending=={'moved':720})
    until(lambda:js("return $('results').children.length===1 && $('results').textContent.includes('Known source')"))
    assert len(q.waiting)==41 and not q.active
    # The updated script may still be paired to an earlier 1.1.0 helper.
    action=q.action
    clear_race=True
    def older_action(data):
        nonlocal clear_race
        if data.get('op')=='forgetPending':
            raise pocket.Problem('Unknown command')
        if data.get('op')=='clearPending' and clear_race:
            clear_race=False
            with q.guard:
                q.replace_pending({**q.pending,'moved':720})
        reply=action(data)
        reply.pop('canForgetPending',None)
        return reply
    q.action=older_action
    with q.guard:
        q.replace_pending({'moved':720,unknown:1080})
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(2)')"))
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 2 of 2')"))
    assert js("""return [...$('results').querySelectorAll('.forgetItem')].every(b=>!b.hidden && b.disabled) &&
        $('results').textContent.includes('Restart the updated helper when idle')""")
    with q.guard:
        q.replace_pending({unknown:1080})
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(1)') && $('pendingItems').textContent.includes('1080p')"))
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
    assert js("""const button=$('results').querySelector('.forgetItem');
        return button.textContent==='Forget item' && !button.hidden && !button.disabled""")
    target=js("return $('results').querySelector('.forgetItem')")
    request('/element/'+next(iter(target.values()))+'/click',{})
    request('/alert/accept',{})
    until(lambda:js("return $('note').textContent.includes('Saved list changed')"))
    assert q.pending=={unknown:1080,'moved':720} and len(q.waiting)==41
    assert js("return $('results').querySelector('.forgetItem').disabled")
    with q.guard:
        q.replace_pending({unknown:1080})
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(1)')"))
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
    target=js("return $('results').querySelector('.forgetItem')")
    request('/element/'+next(iter(target.values()))+'/click',{})
    request('/alert/accept',{})
    until(lambda:not q.pending)
    assert len(q.waiting)==41 and not q.active
    q.action=action
    # A source-page-only activation can identify a generic saved reference
    # without requesting media or inventing a URL from the hash.
    known=url+'/web/review-source'
    stream=url+'/streamonly/video/test'
    known_id='web'+hashlib.sha256((known+'\n').encode()).hexdigest()[:61]
    stream_id='web'+hashlib.sha256((stream+'\nhls').encode()).hexdigest()[:61]
    js("""window.testTabIds.push('known-source','stream-source','unverified-source');
        GM_setValue('mockTab-known-source',{tubePocket:{info:{id:KNOWN_ID,title:'Known activated source'},
          page:KNOWN,token:'b'.repeat(32)}});
        GM_setValue('mockTab-stream-source',{streamOnly:true,page:STREAM});
        GM_setValue('mockTab-unverified-source',{tubePocket:{info:{id:UNKNOWN_ID},page:KNOWN}});"""
        .replace('UNKNOWN_ID',json.dumps(unknown)).replace('KNOWN_ID',json.dumps(known_id))
        .replace('KNOWN',json.dumps(known)).replace('STREAM',json.dumps(stream)))
    with q.guard:
        q.replace_pending({known_id:720,stream_id:1080,unknown:1080})
    click('work')
    until(lambda:js("return $('reviewPending').textContent.includes('(3)')"))
    start=len(web.requests)
    replace_saved_review(js,click)
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 3 of 3')"))
    assert js("return [...$('results').querySelectorAll('a')].map(a=>a.href)") == [known,stream]
    assert js("""return $('results').firstChild.textContent.includes('Known activated source') &&
        $('results').lastChild.textContent.includes('Source page unavailable') &&
        [...$('results').querySelectorAll('a')].every(a=>a.target==='_blank' && a.rel.includes('noopener'))""")
    assert web.requests[start:]==[]
    js("""document.cookie='example=;path=/;Max-Age=0';
        for(const id of window.testTabIds) localStorage.removeItem('mockTab-'+id)""")
    web.queue=original
    print('PASS · saved queue canonical pages, activated tabs, changed identity, off-site block and rate limit')

def check_mixed_recovery(js,click,clickNode,web,request,url,tmp,queue_mouse):
    """A refused admission must leave exactly one retryable choice among 66 items."""
    from test_candidate_tagging import page_info
    previous=web.queue
    library=tmp/'mixed-recovery'/'output'
    library.mkdir(parents=True)
    prefs=library.parent/'settings.json'
    queue=pocket.Queue(library,prefs=prefs)
    queue.action(dict(op='settings',rights=True,parallel=2))
    queue.action(dict(op='pause',paused=True))
    pages=[f'https://example.org/watch/mixed{i}' for i in range(66)]
    infos=[dict(page_info(page),title=f'Mixed fixture {i:02d}') for i,page in enumerate(pages)]
    def media(i):
        return dict(height=1080,ext='mp4',url=f'https://cdn.example.org/mixed{i}.mp4')
    destination=queue.action(dict(op='status'))['destination']
    queue.action(dict(op='saveRecovery',version=1,batchId='b'*32,approved=True,
                      folderVersion=queue.folder_version,rows=[
                          dict(info,height=1080,fixedQuality=True,destination=destination) for info in infos[35:]]))
    web.queue=queue=pocket.Queue(library,prefs=prefs,browser=lambda:True)
    queue.action(dict(op='submit',version=3,approved=True,destination=str(library),
                      rows=[dict(info=info,best=media(i)) for i,info in enumerate(infos[:35])]))
    # Occupy both transfer slots without any network access. One job is paused,
    # the other runs and one waiting job has already been scheduled.
    with queue.guard:
        for i in range(2):
            job=queue.waiting.popleft()
            job.update(state='Downloading',ready=threading.Event(),run_paused=i==0)
            queue.active[job['id']]=job
        queue.sync_holds()
        for i in range(7):
            queue.finish(queue.waiting.popleft(),'Network timeout')
        queue.waiting[0]['run_paused']=True
    assert (len(queue.active),len(queue.waiting),len(queue.failed),len(queue.pending))==(2,26,7,31)
    original=queue.action
    refused=infos[45]['id']
    failures=[]
    attempts=[]
    def synthetic(data):
        op=data['op']
        if op=='discover':
            i=pages.index(data['url'])
            return dict(page=pages[i],title=infos[i]['title'],streams=[],files=[media(i)])
        if op=='reviewDirect':
            return dict(available=True)
        if op=='queueRecovery':
            assert data.get('attentionOnly') is True and 'includeScheduled' not in data
            if failures:
                raise pocket.Problem(failures.pop())
        if op=='resumeTicket':
            attempts.append(data['id'])
        if op=='submit':
            key=data['rows'][0]['info']['id']
            attempts.append(key)
            if key==refused and attempts.count(key)==1:
                raise pocket.Problem('Fixture admission refused')
        return original(data)
    queue.action=synthetic
    def review():
        until(lambda:js("return !$('resumeSaved').hidden && !$('resumeSaved').disabled"))
        click('resumeSaved')
        until(lambda:js("return $('startSelected') && !$('startSelected').disabled"),seconds=45)
        return js("""return [...root.querySelectorAll('.resumeChoice input')].map(box=>
            [box.checked,box.disabled,box.closest('fieldset').textContent])""")
    try:
        request('/url',{'url':url+'/a/video/title'})
        click('toggle')
        # The initial media check can replace the provisional card before Queue opens.
        until(lambda:js("return $('work').textContent==='Queue (66)' && $('results').children.length===1 && "
                        "!$('save').disabled"))
        js("window.keptCard=$('results').firstElementChild")
        click('work')
        until(lambda:js("return $('resumeSaved').textContent==='Resolve issues (38)'"))
        assert js("return $('entries').querySelectorAll('.sourceOpen[href]').length===35")
        assert js("return $('pendingItems').querySelectorAll('.sourceOpen[href]').length===31")
        failed=queue.failed[infos[2]['id']]
        selector=f'#entries [data-ticket="{failed["ticket"]}"] .sourceOpen'
        js("window.failedLink=root.querySelector("+json.dumps(selector)+")")
        queue_mouse(selector)
        with queue.guard:
            queue.active[infos[1]['id']]['received']=2*1024*1024
        until(lambda:js("return $('entries').textContent.includes('2.0 MiB') || $('entries').textContent.includes('2 MiB')"))
        assert js("return failedLink.isConnected && $('rowMenu').matches(':popover-open')")
        with patch.dict(failed['info'],sourceWithheld=True):
            until(lambda:js("return !failedLink.isConnected && !$('rowMenu').matches(':popover-open')"))
            assert js("const link=root.querySelector("+json.dumps(selector)+");return link.disabled && $(link.getAttribute('aria-describedby')).textContent==='Source page unavailable'")
        until(lambda:js("return !!root.querySelector("+json.dumps(selector)+").href"))
        rows=review()
        queue_mouse('.resumeDialog .sourceOpen[href]')
        assert js("return root.activeElement===$('rowMenu').firstElementChild")
        js("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('Denied')}}})")
        clickNode('#rowMenu button')
        until(lambda:js("return root.activeElement===$('rowMenu').querySelector('input:read-only')"))
        assert js("return root.activeElement.value===root.querySelector('.resumeDialog .sourceOpen[href]').href")
        assert js("return root.querySelector('.resumeDialog').getAttribute('aria-label')==='Queue items needing attention'")
        assert len(rows)==38 and all(picked and not disabled for picked,disabled,_ in rows),rows
        assert sum('Network timeout' in label for _,_,label in rows)==7
        assert not attempts
        click('startSelected')
        # The fixture counts requests before the helper commits them. A retry
        # button can be visible while later rows are still being admitted.
        until(lambda:js("return root.querySelector('.resumeDialog .dialogFooter').textContent.includes('Started 37 of 38')"),seconds=45)
        assert len(attempts)==38 and set(attempts)=={info['id'] for info in infos[2:9]+infos[35:]}
        assert list(queue.pending)==[refused] and not queue.failed
        assert js("return root.querySelector('.resumeRetry:enabled').closest('fieldset').textContent.includes('Fixture admission refused')")
        assert js("return root.querySelectorAll('.resumeDialog fieldset').length===1")
        until(lambda:js("return $('resumeSaved').textContent==='Resolve issues (1)'"))
        failures.append('Temporary receipt failure')
        clickNode('.resumeDialog .resumeRetry')
        until(lambda:js("return root.querySelector('.resumeDialog').textContent.includes('Temporary receipt failure')"))
        clickNode('.resumeDialog .resumeRetry')
        until(lambda:js("return !$('startSelected').disabled && root.querySelectorAll('.resumeChoice input:enabled:checked').length===1"))
        assert len(attempts)==38 and list(queue.pending)==[refused]
        clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
        rows=review()
        assert len(rows)==1
        assert [picked for picked,_,label in rows if 'Mixed fixture 45' in label]==[True]
        assert len(attempts)==38
        click('startSelected')
        until(lambda:not queue.pending and js("return !root.querySelector('.resumeDialog')"))
        assert attempts[-1]==refused and len(attempts)==39 and attempts.count(refused)==2
        assert queue.paused and len(queue.active)==2 and len(queue.waiting)==64
        assert set(queue.active).union(job['id'] for job in queue.waiting)=={info['id'] for info in infos}
        assert js("return keptCard===$('results').firstElementChild && !$('mergeSavedReview').checkVisibility()")
        until(lambda:js("return $('resumeSaved').hidden && $('pendingLine').hidden"))
        # The same tickets stay scheduled when the global pause is lifted.
        for paused in (False,True,False):
            click('pause')
            until(lambda:js("return $('pause').getAttribute('aria-pressed')") == str(paused).lower())
            assert js("return $('resumeSaved').hidden")
        assert len(attempts)==39 and len(queue.active)==2 and len(queue.waiting)==64
        print('PASS · 66 mixed items, 38 issues, one remaining, no replay or healthy holds')
    finally:
        web.queue=previous


def check_queue_resume(js,click,clickNode,web,request,url,tmp):
    from test_candidate_tagging import page_info
    from browser_views import layout_panel,check_dialog_layout
    previous=web.queue
    library=tmp/'resume-output'
    library.mkdir()
    prefs=tmp/'resume-state'/'limits.json'
    prefs.parent.mkdir()
    queue=pocket.Queue(library,prefs=prefs)
    queue.action(dict(op='settings',rights=True))
    queue.action(dict(op='pause',paused=True))
    pages=[f'https://example.org/watch/queue{i}' for i in range(3)]
    infos=[dict(page_info(page),title=f'Resume fixture {i}') for i,page in enumerate(pages)]
    destination=queue.action(dict(op='status'))['destination']
    approved=[dict(info,height=1080,editedTags=['saved'],fixedQuality=True,destination=destination) for info in infos]
    archive=tmp/'resume-archive'
    archive.mkdir()
    source=archive/(infos[1]['title']+'.mp4')
    source.write_bytes(b'original')
    queue.action(dict(op='comparisonFolder',path=str(archive),approved=True,add=True))
    hit,=queue.action(dict(op='compareNames',names=[[infos[1]['title']]],includeCandidates=True))['candidates'][0]
    measurement=(dict(quality=720,exact=True,blocked=''),[],{})
    with patch.object(pocket,'inspect_media',return_value=measurement):
        queue.action(dict(op='inspectCandidate',version=3,info=infos[1],token=hit['token'],folderVersion=queue.folder_version))
    approved[1]['upgrade']=dict(tokens=[hit['token']],remove=True)
    queue.action(dict(op='saveRecovery',version=1,batchId='f'*32,approved=True,
                      folderVersion=queue.folder_version,rows=approved))
    # A helper restart discards live approvals. The newly detected page stays in Videos.
    web.queue=queue=pocket.Queue(library,prefs=prefs,browser=lambda:True)
    requests=[]
    original=queue.action
    def synthetic(data):
        op=data['op']
        if op=='discover':
            i=pages.index(data['url'])
            return dict(page=pages[i],title=infos[i]['title'],streams=[],files=[
                dict(height=720 if i==2 else 1080,ext='mp4',url=f'https://cdn.example.org/{i}.mp4')])
        if op=='reviewDirect':
            return dict(available=True)
        if op=='inspectCandidate':
            with patch.object(pocket,'inspect_media',return_value=measurement):
                return original(data)
        if op in ('submit','upgrade','resumeTicket'):
            requests.append(data)
        return original(data)
    queue.action=synthetic
    def dialog():
        return js("return root.querySelector('.resumeDialog')?.textContent")
    def ready():
        until(lambda:js("return root.querySelector('.resumeDialog .dialogFooter')?.textContent.includes('permanent removal')"))
        assert js("return !root.querySelector('#startSelected').disabled"),dialog()
    try:
        request('/url',{'url':url+'/a/video/title'})
        # Finish the automatic page check only after the user switches to Queue.
        js("window.deferDirect=true;window.oldAuto=localStorage.getItem('autoHls');GM_setValue('autoHls',true)")
        click('toggle')
        until(lambda:js("return root && $('rights').checked && $('results').children.length===1 && !!window.finishDirect"))
        js("window.originalCard=$('results').firstElementChild;originalCard.querySelector('details.preview').open=true")
        click('work')
        js("window.finishDirect()")
        until(lambda:js("return !$('save').disabled"))
        assert js("return originalCard===$('results').firstElementChild && originalCard.querySelector('details.preview').open")
        assert js("""return $('resumeSaved').textContent==='Resolve issues (3)' &&
            !$('reviewPending').checkVisibility() && !$('resumeSaved').hidden && !$('clearPending').hidden &&
            $('clearPending').textContent.includes('Forget saved choices') && $('cancelQueue').hidden &&
            $('pendingLine').textContent.includes('Unfinished downloads')""")
        js("$('pendingLine').open=false")
        layout_panel(js,431,460)
        click('resumeSaved')
        ready()
        assert '1 download · 1 upgrade' in dialog() and '1080p unavailable' in dialog(),dialog()
        assert '1 permanent removal' in dialog() and js("return root.querySelector('.resumeRemove input').checked")
        assert 'Single title' not in dialog() and not requests and not queue.waiting
        assert js("return [...root.querySelectorAll('.resumeDialog fieldset')].some(f=>f.textContent.includes('1080p unavailable') && f.querySelector('.resumeForget') && f.querySelector('.resumeRetry'))")
        check_dialog_layout(js,'.resumeDialog',431,overflow=True)
        clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
        until(lambda:js("return !$('resumeSaved').disabled"))
        assert not requests and not queue.active
        click('resumeSaved')
        ready()
        clickNode('.resumeChoice input')
        clickNode('.resumeRemove input')
        assert '0 downloads · 1 upgrade' in dialog() and '0 permanent removals' in dialog(),dialog()
        # Refuse the first admission after the revised Keep choice is saved.
        choices=[]
        def refuse_once(data):
            if data['op']=='upgrade':
                choices.append(data['upgrade']['remove'])
                if len(choices)==1:
                    raise pocket.Problem('Retry this upgrade')
            return synthetic(data)
        with patch.object(queue,'action',side_effect=refuse_once),patch.object(queue,'run'):
            click('startSelected')
            until(lambda:'Retry this upgrade' in (dialog() or ''))
            clickNode('.resumeDialog fieldset:has(.resumeRemove) .resumeRetry')
            until(lambda:js("return !$('startSelected').disabled && !!root.querySelector('.resumeRemove input')"))
            assert not js("return root.querySelector('.resumeRemove input').checked")
            click('startSelected')
            until(lambda:'Started 1 of 1' in (dialog() or ''))
            assert js("return root.querySelectorAll('.resumeDialog fieldset').length===2 && !root.querySelector('.resumeRemove')")
            assert choices==[False,False]
        clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
        assert len(requests)==1 and requests[0]['rows'][0]['info']['id']==infos[1]['id']
        assert list(queue.active)==[infos[1]['id']] and queue.active[infos[1]['id']]['ready'].is_set()
        assert list(queue.pending)==[infos[0]['id'],infos[2]['id']]
        assert requests[0]['op']=='upgrade' and requests[0]['upgrade']['tokens']!=[hit['token']]
        assert queue.active[infos[1]['id']]['removeCopies'] is False and source.read_bytes()==b'original'
        restored=pocket.Queue(library,prefs=prefs).action(dict(op='queueRecovery'))['rows']
        assert restored[0]['id']==infos[1]['id'] and restored[0]['remove'] is False
        assert js("return originalCard===$('results').firstElementChild && originalCard.querySelector('details.preview').open")
        print('PASS: folded Queue, independent restart checks, cancellation, quality change, exclusions and Start selected')

        print('PASS: Keep remains in force after upgrade refusal and retry')

        # Two clicks, with the other video's missing quality left unresolved.
        until(lambda:js("return !$('resumeSaved').hidden && !$('resumeSaved').disabled"))
        click('resumeSaved')
        ready()
        assert '1 download · 0 upgrades' in dialog() and '1080p unavailable' in dialog(),dialog()
        assert len(requests)==1 and list(queue.active)==[infos[1]['id']]
        with patch.object(queue,'run'):
            click('startSelected')
            until(lambda:'Started 1 of 1' in (dialog() or ''))
            assert js("return root.querySelectorAll('.resumeDialog fieldset').length===1 && $('startSelected').disabled")
        clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
        assert len(requests)==2 and requests[1]['op']=='submit'
        assert requests[1]['rows'][0]['info']['id']==infos[0]['id']
        assert queue.paused and queue.active[infos[0]['id']]['ready'].is_set()
        assert list(queue.pending)==[infos[2]['id']]
        assert js("return originalCard===$('results').firstElementChild && originalCard.querySelector('details.preview').open")
        print('PASS: unchanged download starts in two clicks while the excluded queue stays paused')

        # Add two waiting rows behind the active pair and one unresolved saved choice.
        original(dict(op='submit',version=3,approved=True,destination=str(library),
            rows=[dict(info=page_info(f'https://example.org/watch/wait{i}'),
                       best=dict(height=1080,ext='mp4',url=f'https://cdn.example.org/wait{i}.mp4')) for i in range(2)]))
        until(lambda:js("return !$('waitingTags').hidden"))
        clickNode('#waitingTags summary')
        until(lambda:js("return $('entries').querySelectorAll('.waitingTagPick').length===2"))
        for width in (332,431,560):
            layout_panel(js,width,620,'left')
            assert js("""return [...$('entries').querySelectorAll('.waitingTagPick')].every(p=>{
                const b=p.getBoundingClientRect(),text=p.nextElementSibling.getBoundingClientRect();
                const tags=p.parentNode.nextElementSibling;
                const row=p.closest('.queueRecord'),stats=row.querySelector('.figures');
                return stats.parentNode===row && stats.offsetWidth>row.clientWidth-30 &&
                  stats.lastElementChild.textContent==='ETA pending' && text.left-b.right>=7 && Math.abs(text.top+10-b.top-b.height/2)<1 &&
                  Math.abs(text.left-tags.getBoundingClientRect().left-parseFloat(getComputedStyle(tags).paddingLeft))<1 &&
                  $('jobs').scrollWidth<=$('jobs').clientWidth+1;
            })"""),width
        click('waitingAll')
        assert js("return $('waitingSelected').textContent==='2 of 2 selected' && $('entries').querySelectorAll('.waitingTagPick:checked').length===2")
        click('waitingNone')
        assert js("return $('waitingSelected').textContent==='0 of 2 selected' && !$('entries').querySelector('.waitingTagPick:checked')")
        click('waitingAll')
        first=queue.waiting[0]
        with patch.object(queue,'run'):
            queue.action(dict(op='now',ticket=first['ticket'],id=first['id']))
        until(lambda:js("return $('waitingSelected').textContent==='0 of 1 selected'"))
        assert js("return !$('entries').querySelector('.waitingTagPick:checked') && $('waitingTagForm').innerText.includes('Selection changed')")
        clickNode('#waitingTags summary')
        assert js("""return !$('queueMaintenance').matches(':popover-open') && $('queueMaintenance').contains($('cancelQueue')) &&
            !$('queueTools').contains($('cancelQueue')) && !$('cancelQueue').checkVisibility()""")
        click('listButton')
        assert js("""return !$('clear').hidden && !$('cancelQueue').hidden &&
            $('clearHelp').textContent.includes('3 active or paused') && $('cancelHelp').textContent.includes('saved')""")
        js("window.confirm=text=>{window.promptText=text;return false}")
        click('cancelQueue')
        assert js("return promptText.includes('3 active or paused') && promptText.includes('1 waiting') && promptText.includes('1 saved for recovery')")
        assert len(queue.waiting)==1 and len(queue.pending)==1 and all(not j['cancel'].is_set() for j in queue.active.values())
        click('clear')
        assert js("return promptText.includes('1 waiting') && promptText.includes('stay in place')")
        assert len(queue.waiting)==1 and len(queue.pending)==1
        js("window.confirm=()=>true")
        click('pendingSummary')
        click('clearPending')
        until(lambda:js("return $('pendingLine').hidden && $('resumeSaved').hidden"))
        assert len(queue.waiting)==1 and not queue.pending and all(not j['cancel'].is_set() for j in queue.active.values())
        assert js("return !$('reviewJobs') || !$('reviewJobs').checkVisibility()")
        assert len(requests)==2
        click('listButton')
        click('cancelQueue')
        click('listButton')
        until(lambda:js("return $('work').textContent==='Queue (0)' && $('cancelQueue').hidden && !$('queueMaintenance').matches(':popover-open')"))
        assert all(j['cancel'].is_set() for j in queue.active.values()) and not queue.waiting and not queue.pending
        assert source.read_bytes()==b'original' and js("return originalCard===$('results').firstElementChild")
        print('PASS: waiting selection, saved choices, distinct maintenance actions and entire queue confirmation')
    finally:
        js("if(window.oldAuto===null) localStorage.removeItem('autoHls');else if(window.oldAuto!=null) localStorage.setItem('autoHls',window.oldAuto)")
        web.queue=previous


def check_saved_review_merge(js,click,clickNode,web,request,url,tmp):
    original=web.queue
    web.queue=queue=pocket.Queue(tmp/'saved-review-merge')
    queue.action(dict(op='settings',rights=True))
    queue.action(dict(op='pause',paused=True))
    tabs={}
    for i in range(104):
        ident='merge'+str(i)
        tabs[ident]=dict(tubePocket=dict(page=url+'/'+ident+'/video/title',token=f'{i+1:032x}',
            info=dict(id=ident,title=f'Merge fixture {i:03d}',heights=[1080,720]),
            best=dict(height=1080,ext='mp4',url=f'https://media.example.org/fixture-{i}-1080p.mp4'),
            alternates=[dict(height=720,ext='mp4',url=f'https://media.example.org/fixture-{i}-720p.mp4')]))
    pending=['merge0','merge42','merge100','merge101','merge102']
    with queue.guard:
        queue.replace_pending(dict.fromkeys(pending,720))
        queue.pending_tags.update({key:[f'Saved {key}'] for key in pending})
    try:
        request('/url',{'url':url+'/a/video/title'})
        js("window.originalReviewPrefs=['qualityPicker','autoHls'].map(key=>[key,localStorage.getItem(key)]);"+
           "window.testTabIds=Object.keys("+json.dumps(tabs)+").slice(0,100);"+
           "for(const [id,tab] of Object.entries("+json.dumps(tabs)+")) GM_setValue('mockTab-'+id,tab);"+
           "GM_setValue('qualityPicker',true);GM_setValue('autoHls',false)")
        click('toggle')
        until(lambda:js("return root && $('rights').checked && !$('collect').disabled"))
        click('collect')
        until(lambda:js("return $('results').children.length===100"))
        js("""window.originalCards=[...$('results').children];
            window.firstCard=originalCards[0];
            firstCard.querySelector('details.preview').open=true""")
        # The three added saved sources are available to recovery after collection.
        js("window.testTabIds.push('merge100','merge101','merge102')")
        click('work')
        click('reviewPending')
        assert js("""return !root.querySelector('dialog[open]') && $('mergeSavedReview').checkVisibility() &&
            $('note').textContent.includes('100 videos') && $('note').textContent.includes('5 items') &&
            $('results').children.length===100""")
        click('cancelSavedReview')
        click('videos')
        assert js("""return originalCards.every((card,i)=>card===$('results').children[i]) &&
            firstCard.querySelector('details.preview').open""")
        click('work')
        js("""const tabs=window.GM_getTabs;
            window.GM_getTabs=cb=>{window.GM_getTabs=tabs;window.finishTabs=()=>tabs(cb)}""")
        click('reviewPending')
        click('mergeSavedReview')
        until(lambda:js("return !!window.finishTabs"))
        assert js("""return $('note').textContent.includes('Preparing 5 saved items') &&
            !$('mergeSavedReview').checkVisibility() && $('cancelSavedReview').checkVisibility() &&
            !root.querySelector('dialog[open]') && $('pendingPage').disabled""")
        click('cancelSavedReview')
        until(lambda:js("return !$('reviewPending').disabled"))
        js("window.finishTabs()")
        assert js("""return originalCards.every((card,i)=>card===$('results').children[i]) &&
            $('results').children.length===100 && !$('cancelSavedReview').checkVisibility() &&
            firstCard.querySelector('details.preview').open""")
        click('reviewPending')
        click('mergeSavedReview')
        until(lambda:js("return !$('reviewPanel').hidden && $('results').children.length===103"))
        assert js("""return originalCards.every((card,i)=>card===$('results').children[i]) &&
            firstCard.querySelector('details.preview').open &&
            $('results').querySelectorAll('.applySavedChoice').length===2 &&
            [...$('results').children].slice(-3).every(card=>card.querySelector('select').value==='720' &&
                !card.querySelector('label.item input').checked)""")
        click('work')
        click('reviewPending')
        click('mergeSavedReview')
        until(lambda:js("return !$('reviewPanel').hidden && !$('reviewPending').disabled"))
        assert js("return $('results').children.length===103 && $('results').querySelectorAll('.applySavedChoice').length===2")
        clickNode('#results article:first-child .applySavedChoice')
        assert js("""const current=[...$('results').children].find(card=>card.textContent.includes('Merge fixture 000'));
            return current.querySelector('select').value==='720' &&
                !current.querySelector('label.item input').checked &&
                [...current.querySelectorAll('.tagText')].some(tag=>tag.textContent==='Saved merge0') &&
                $('results').querySelectorAll('.applySavedChoice').length===1""")
        js("""window.testTabIds.push('merge103');
            window.mergedCards=[...$('results').children]""")
        click('refreshTabs')
        until(lambda:js("return $('results').children.length===104"))
        assert js("""return mergedCards.every((card,i)=>card===$('results').children[i]) &&
            !$('results').lastElementChild.querySelector('label.item input').checked""")
        before=js("return [...$('results').querySelectorAll('label.item > span')].map(node=>node.textContent)")
        with queue.guard:
            queue.replace_pending(dict(limited=720))
        click('work')
        until(lambda:js("return $('reviewPending').textContent.includes('(1)')"))
        click('reviewPending')
        click('mergeSavedReview')
        until(lambda:js("return $('note').textContent.includes('HTTP 429') && !$('reviewPending').disabled"))
        click('videos')
        assert js("return [...$('results').querySelectorAll('label.item > span')].map(node=>node.textContent)")==before
        assert not queue.waiting and not queue.active
    finally:
        js("""for(const id of [...window.testTabIds||[],'merge103']) localStorage.removeItem('mockTab-'+id);
            for(const [key,value] of window.originalReviewPrefs||[]){
                if(value===null) localStorage.removeItem(key);
                else localStorage.setItem(key,value);
            }""")
        web.queue=original
    print('PASS · saved review cancellation, 100 + 5 merge, two saved choices, repeat merge and failed preparation')


def check_group_review(js,click,web,request,url,tmp):
    original=web.queue
    path=tmp/'groups.log'
    web.queue=q=pocket.Queue(tmp/'groups',debug_path=path)
    q.action(dict(op='settings',rights=True))
    js("localStorage.setItem('autoHls','false')")
    request('/url',{'url':url+'/streamonly/video/test#private'})
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected')"))
    js("localStorage.removeItem('autoHls')")
    click('settings')
    click('debug')
    click('videos')
    def paste(paths):
        before=len(web.requests)
        click('pasteGroup')
        request('/alert/text',{'text':'\n'.join(url+p if p.startswith('/') else p for p in paths)})
        request('/alert/accept',{})
        until(lambda:js("return !$('pasteGroup').disabled && !$('note').textContent.startsWith('Reviewing')"))
        return web.requests[before:],js("return $('note').textContent")
    paths=['/streamonly/video/test','/multiple/video/test','/z/video/sample+video+title']
    requests,note=paste(paths)
    assert requests==paths and note.startswith('Reviewed 3 of 3'),(requests,note)
    def manual():
        return attention_urls(js,click)
    assert manual()==[url+p for p in paths[:2]]
    owner=request('/window',method='GET')
    link=js("return [...$('results').querySelectorAll('a.reviewSource')].find(a=>a.href==="+json.dumps(url+paths[1])+")")
    before=js("return $('results').scrollHeight")
    request('/element/'+next(iter(link.values()))+'/click',{})
    until(lambda:len(request('/window/handles',method='GET'))==2)
    child,=set(request('/window/handles',method='GET'))-{owner}
    request('/window',{'handle':child})
    until(lambda:request('/url',method='GET')==url+paths[1])
    assert js("return !window.opener && !document.referrer")
    request('/window',method='DELETE')
    request('/window',{'handle':owner})
    assert js("return $('results').scrollHeight=== "+str(before)+" && !root.querySelector('.viewTabs:not([hidden])')")
    click('filterExceptions')
    js("navigator.clipboard.writeText=async()=>{throw new Error('Unavailable')}")
    click('copyUrls')
    assert js("""return !$('copyFallback').hidden && root.activeElement===$('copyFallback') &&
        $('copyFallback').selectionEnd===$('copyFallback').value.length &&
        $('copyStatus').textContent.includes('Press Ctrl+C')""")
    click('filterAll')
    assert js("""return $('results').textContent.includes('Review HLS') &&
        $('results').textContent.includes('Multiple videos') && $('save').textContent==='Download 1' &&
        $('results').lastChild.textContent.includes('Unloaded video') &&
        [...$('results').children].slice(0,2).every(c=>c.querySelector('input:disabled:not(:checked)') &&
            getComputedStyle(c.querySelector('.exclusion')).color==='rgb(255, 218, 83)')""")
    target=js("window.pastedCheck=$('results').lastChild.querySelector('input');return pastedCheck")
    request('/element/'+next(iter(target.values()))+'/click',{})
    assert js("return $('save').disabled && $('results').lastChild.contains(pastedCheck) && root.activeElement===pastedCheck")
    request('/element/'+next(iter(target.values()))+'/click',{})
    assert js("return $('save').textContent==='Download 1' && $('results').lastChild.contains(pastedCheck) && root.activeElement===pastedCheck")
    click('backToPage')
    assert js("return $('attentionLinks').hidden && !$('attentionEntries').childElementCount")
    start_independent_review(js,click,until)
    click('collect')
    until(lambda:js("return $('note').textContent.includes('1 HLS')"))
    assert manual()==[url+paths[0]]
    assert js("let data; GM_getTabs(t=>data=t.one);return Object.keys(data).sort()")==['page','streamOnly','token']
    js("""
        window.batchTabs={};
        for(let i=0;i<69;i++){
            const id='ready'+i;
            batchTabs[id]={tubePocket:{page:location.origin+'/'+id+'/video/test',info:{id,title:id},best:{
                height:1080,ext:'mp4',url:'https://media.example.org/'+id+'.mp4'}}};
        }
        const originalFetch=window.fetch;
        window.fetch=(url,options)=>String(url).endsWith('/broken/video/test')?
            Promise.reject(new TypeError('private network error')):originalFetch(url,options);
    """)
    ready=[f'/ready{i}/video/test' for i in range(69)]
    other='https://other.invalid/watch?private=1#time'
    requests,note=paste([ready[0],'/broken/video/test',other,'/redirect/video/test',*ready[1:],paths[-1]])
    assert manual()==[url+'/broken/video/test',other,url+'/redirect/video/test'],manual()
    assert note.startswith('Reviewed 72 of 72 group links · 69 reused'),note
    assert '1 ignored (1 different site origin)' in note,note
    assert requests==['/redirect/video/test',paths[-1]],requests
    assert js("""return $('save').textContent==='Download 70' &&
        $('results').textContent.includes('Page request failed') && $('results').textContent.includes('Redirect') &&
        $('results').lastChild.textContent.includes('Unloaded video') &&
        [...$('results').children].slice(1,3).every(c=>c.querySelector('input:disabled:not(:checked)'))""")
    until(lambda:path.read_text().count('"event":"review_group"')==2)
    for key,status in [('deny',403),('limited',429)]:
        before_reports=path.read_text().count('"event":"review_group"')
        first='/'+key+'/video/test'
        requests,note=paste([first,paths[-1]])
        until(lambda:path.read_text().count('"event":"review_group"')>before_reports)
        assert requests==[first] and f'Stopped at 1 of 2 (HTTP {status})' in note,(requests,note)
        assert manual()==[url+first,url+paths[-1]]
    requests,note=paste([other,other,'https://user:pass@other.invalid/login','/unrecognized'])
    assert not requests and manual()==[other,url+'/unrecognized']
    assert '2 different site origin' in note and '1 unrecognized video path' in note and '1 unsupported scheme or embedded credentials' in note,note
    assert js("return $('save').disabled && !$('results').children.length")
    until(lambda:path.exists() and '"status":429' in path.read_text())
    reports=[json.loads(line) for line in path.read_text().splitlines()]
    groups=[r for r in reports if r['event']=='review_group']
    assert [(r['reviewed'],r['total'],r['outcome']) for r in groups]==[
        (3,3,'complete'),(72,72,'complete'),(1,2,'http_error'),(1,2,'http_error')]
    assert groups[1]['missingPages']==2 and groups[1]['reused']==69
    assert groups[0]['multiple']==groups[0]['streamOnly']==1
    assert any(r['event']=='collect_tabs' and r['streamOnly']==1 and r['total']==0 for r in reports)
    assert all(s not in path.read_text() for s in ('example.org','streamonly','/video/','Unloaded video','private network error','other.invalid','private='))
    web.queue=original
    print('PASS · partial group review, HLS tab count, denial stops and private summaries')

def check_review_retention(js,click,clickNode,web,request,url,tmp):
    from urllib.parse import quote

    previous=web.queue
    web.queue=queue=pocket.Queue(tmp/'retained-review')
    queue.action(dict(op='settings',rights=True))
    queue.action(dict(op='pause',paused=True))
    pages=[f'https://{HOSTS["xh"]}/videos/retention-{10000+i}' for i in range(79)]
    titles=[f'Retention {i:02d}' for i in range(len(pages))]
    tabs={}
    for i,page in enumerate(pages):
        ident='web'+hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
        tabs[i]=dict(tubePocket=dict(page=page,info=dict(id=ident,title=titles[i]),
            best=dict(height=1080,ext='mp4',url=f'https://media.example.org/retain-{i}.mp4')))
    session=dict(urls=pages,status='ready',revision='before')
    def cards():
        return js("""return [...$('results').querySelectorAll('article > label.item > span')]
                     .map(name=>name.textContent)""")
    def choose_first(n):
        for i in range(n):
            clickNode(f'#results article:nth-child({i+1}) > label.item > input')
    try:
        with patch.object(pocket.firefox_session,'collect',side_effect=lambda *args:dict(session)):
            home=quote('https://example.org/home',safe='')
            request('/url',{'url':url+'/web/provider-retention#'+home})
            until(lambda:js("return typeof window.openPocket==='function'"))
            auto=js("return GM_getValue('autoHls',null)")
            js("GM_setValue('autoHls',false);window.batchTabs="+json.dumps(tabs))
            js("""const original=window.setTimeout;
                window.setTimeout=(fn,delay,...args)=>{
                    if(delay===8000){window.refreshCollectedTabs=fn;return 0;}
                    return original(fn,delay,...args);
                };
                window.openPocket()""")
            until(lambda:js("return root && $('rights').checked"))
            click('collect')
            until(lambda:cards()==titles)
            click('all')
            choose_first(12)
            js("""window.retainedCard=$('results').children[15];
                retainedCard.querySelector('details.preview').open=true""")
            click('save')
            until(lambda:len(queue.waiting)==12 and js("return $('videos').getAttribute('aria-pressed')==='false'"))
            click('videos')
            assert cards()==titles[12:]
            assert js("return retainedCard.isConnected && retainedCard.querySelector('details.preview').open")
            choose_first(2)
            click('save')
            until(lambda:len(queue.waiting)==14 and js("return $('videos').getAttribute('aria-pressed')==='false'"))
            click('videos')
            assert cards()==titles[14:]

            action=queue.action
            submitted=[]
            def split(data):
                if data.get('op')=='submit':
                    submitted.append([row['info']['title'] for row in data['rows']])
                    if len(submitted)==1:
                        # An independent admission wins one row before the batch.
                        previous={key:value for key,value in data.items() if key!='submissionId'}
                        action(dict(previous,rows=data['rows'][1:2]))
                    else:
                        raise pocket.Problem('Second batch refused')
                return action(data)
            with patch.object(queue,'action',side_effect=split):
                click('all')
                click('save')
                until(lambda:js("return $('note').textContent.includes('Second batch refused')"))
            assert submitted==[titles[14:78],titles[78:]],submitted
            assert sorted(cards())==[titles[15],titles[78]]
            assert [job['title'] for job in queue.waiting].count(titles[15])==1
            assert len(queue.waiting)==78
            session['revision']='after'
            js("window.refreshCollectedTabs()")
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 79 of 79')"))
            assert sorted(cards())==[titles[15],titles[78]]
            js("GM_setValue('autoHls',"+json.dumps(auto)+")")
    finally:
        web.queue=previous
    print('PASS · 79 to 67 to 65 tab review, partial queue receipt, failed second batch and passive refresh')


def check_presentation(js,click,clickNode,web,request,url,tmp):
    original=web.queue
    default=tmp/'presentation'
    custom=tmp/"Custom; $(echo test) 'folder'"
    for path in (default,custom):
        path.mkdir()
    web.queue=q=pocket.Queue(default)
    q.action(dict(op='settings',rights=True,dock='left'))
    q.action(dict(op='pause',paused=True))
    request('/url',{'url':url+'/web/empty#idle'})
    until(lambda:js("return typeof window.openPocket==='function'"))
    js("GM_setValue('panelPixels',{pinned:332,floating:332,height:450})")
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected')"))
    def poster(long=False):
        until(lambda:js("return !$('posterImage').hidden && $('queueArt').contains($('posterImage'))"))
        bounds=js("""const j=$('jobs'),p=$('posterImage'),last=$('entries').lastElementChild;
            j.scrollTop=j.scrollHeight;
            const v=j.getBoundingClientRect(),a=p.getBoundingClientRect(),r=last.getBoundingClientRect();
            return {scroll:j.scrollTop,after:a.top-r.bottom,width:a.width,height:a.height,
              viewportWidth:j.clientWidth,viewportHeight:j.clientHeight,
              left:a.left-v.left,right:v.left+j.clientWidth-a.right,
              top:a.top-v.top,bottom:v.top+j.clientHeight-a.bottom};""")
        assert bounds['scroll']>100 if long else bounds['scroll']<=1,bounds
        assert bounds['after']>=0 and bounds['width']>0 and bounds['height']>0,bounds
        assert abs(bounds['width']/bounds['height']-560/512)<.015,bounds
        assert min(bounds[k] for k in ('left','right','top','bottom'))>=-1,bounds
        if long:
            maximum=min(410,bounds['viewportWidth']-5,(bounds['viewportHeight']-12)*560/512)
            assert abs(bounds['width']-maximum)<2,bounds
    def poll():
        js('window.pollNow()')
    def add_jobs(start,end):
        q.action(dict(op='submit',approved=True,rows=[row('art'+str(i)) for i in range(start,end)]))
    def add_completed(start,end):
        with q.guard:
            for i in range(start,end):
                q.history.append(dict(id='done'+str(i),ticket='done'+str(i),number=i+1,
                    filename='Example '+str(i)+'.mp4',height=720,state='Saved',received=1024))
    for section in ('work','done'):
        click(section)
        poster()
    with patch.object(pocket.subprocess,'Popen') as opener:
        opener.return_value.wait.return_value=0
        assert js("return !$('openFolder').hidden && !$('openFolder').disabled && $('openFolderPath').textContent")==str(default)
        click('openFolder')
        until(lambda:js("return $('note').textContent.includes('Requested opening')"))
        opener.assert_called_once_with(['/usr/bin/xdg-open',str(default)],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        opener.reset_mock()
        q.action(dict(op='settings',folder=str(custom)))
        assert js("return $('openFolderPath').textContent")==str(default)
        click('openFolder')
        until(lambda:js("return $('note').textContent.includes('Refresh Completed') && !$('openFolder').disabled"))
        opener.assert_not_called()
        until(lambda:js("return $('openFolderPath').textContent")==str(custom))
        click('openFolder')
        until(lambda:js("return $('note').textContent.includes('Requested opening')"))
        opener.assert_called_once_with(['/usr/bin/xdg-open',str(custom)],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        opener.reset_mock()
        action=q.action
        def older(data):
            reply=action(data)
            reply.pop('canOpenFolder',None)
            return reply
        with patch.object(q,'action',side_effect=older):
            poll()
            until(lambda:js("return $('openFolder').hidden && $('openFolderPath').hidden"))
            js("$('openFolder').click()")
            opener.assert_not_called()
        poll()
        until(lambda:js("return !$('openFolder').hidden"))
    add_jobs(0,1)
    add_completed(0,1)
    poll()
    until(lambda:js("return $('work').textContent==='Queue (1)' && $('done').textContent==='Completed (1)'"))
    click('work')
    poster()
    click('done')
    poster()
    add_jobs(1,40)
    add_completed(1,40)
    poll()
    until(lambda:js("return $('work').textContent==='Queue (40)' && $('done').textContent==='Completed (40)'"))
    for side in ('left','right','float'):
        clickNode('button[data-dock="'+side+'"]')
        until(lambda:q.config['dock']==side)
        assert js("return root.querySelector('section').offsetWidth===332")
        for section in ('work','done'):
            click(section)
            poster(long=True)
    add_jobs(40,41)
    add_completed(40,41)
    poll()
    until(lambda:js("return $('work').textContent==='Queue (41)' && $('done').textContent==='Completed (41)'"))
    for section in ('done','work'):
        click(section)
        poster(long=True)
    js("localStorage.removeItem('panelPixels')")
    web.queue=original
    print('PASS · live Queue and Completed artwork after long lists, proportional 332px pinned and floating fit, authenticated folder opening and stale capability')

def check_panel_taglines(js,click,clickNode,web,request,url,tmp):
    """Measure the rendered tagline and the commands that otherwise clip it."""
    from browser_views import layout_panel

    original=web.queue
    rect=request('/window/rect',method='GET')
    web.queue=q=pocket.Queue(tmp/'tagline-layout',debug_path=tmp/'tagline-debug.log')
    q.action(dict(op='settings',rights=True,dock='float',wide=False))
    previous={}
    try:
        request('/window/rect',dict(width=1140,height=860))
        request('/url',{'url':url+'/live/video/title'})
        previous=js("""return Object.fromEntries(['panelPixels','artwork','stickyPanel']
            .map(key=>[key,localStorage.getItem(key)]))""")
        until(lambda:js("return typeof window.openPocket==='function'"))
        if js("return !root || !$('toggle').hidden"):
            click('toggle')
        click('settings')
        until(lambda:js("return !$('debug').disabled"))
        click('debug')
        until(lambda:js("return !$('debugActive').hidden && $('debugStatus').textContent.startsWith('Saved locally')"))

        themes={
            'professional':'Video downloads, simplified.',
            'oohlala':'is that a tube in your pocket, or …?',
            'lololol':'I came. I saw. I queued.',
        }
        errors=[]
        margins=[]
        checked=0
        for name,tagline in themes.items():
            click('settings')
            clickNode(f'[data-art="{name}"]')
            nav={}
            default_widths={}
            for wider in (False,True):
                font='DejaVu Sans, sans-serif' if wider else ''
                spacing='.25px' if wider else ''
                js(f"""for(const node of [$('tagline'),$('sizing'),$('expandSettings')]){{
                    node.style.fontFamily={json.dumps(font)};
                    node.style.letterSpacing={json.dumps(spacing)};
                }}""")
                for tab,button,actions in (
                    ('settings','expandSettings',('Expand all settings','Collapse all settings')),
                    ('videos','sizing',('Show details','Hide details')),
                ):
                    click(tab)
                    # Start from collapsed folds without depending on a command label.
                    js("""for(const fold of root.querySelectorAll('details'))
                        if(!fold.closest('[hidden],.reviewFiltered,[data-temporary-fold],dialog,[popover]')) fold.open=false;""")
                    for label in actions:
                        layouts=[(width,620) for width in (332,431,560)]
                        if name=='oohlala':
                            layouts.extend([(419,620),(420,620)])
                        if tab=='settings':
                            layouts.append((332,460))
                        for width,height in layouts:
                            layout_panel(js,width,height)
                            geometry=js("""const panel=root.querySelector('section'), nav=root.querySelector('nav');
                                panel.scrollTop=0;
                                const tagline=$('tagline'), style=getComputedStyle(tagline);
                                const button=$('expandSettings').hidden?$('sizing'):$('expandSettings');
                                const range=document.createRange();
                                range.selectNodeContents(tagline);
                                const lines=[...range.getClientRects()];
                                const area=tagline.getBoundingClientRect(), b=button.getBoundingClientRect(),
                                    text=range.getBoundingClientRect();
                                return {text:tagline.textContent, taglineShown:area.height>0,
                                    textWidth:text.width,
                                    clipping:lines.length!==1 || lines[0].left<area.left-.5 || lines[0].right>area.right+.5,
                                    clearance:b.left-text.right,
                                    buttonClear:area.right<=b.left && b.right<=panel.getBoundingClientRect().right,
                                    width:panel.offsetWidth,height:panel.offsetHeight, logging:!$('debugActive').hidden,
                                    navTop:nav.getBoundingClientRect().top-panel.getBoundingClientRect().top,
                                    caption:button.innerText, title:button.title, control:button.id,
                                    fontSizes:[style.fontSize,getComputedStyle(button).fontSize]};""")
                            control=js(f"return $('{button}')")
                            accessible=request('/element/'+next(iter(control.values()))+'/computedlabel',method='GET')
                            context=(name,wider,tab,label,width,height,geometry,accessible)
                            expected=label.split()[0] if width in (332,419) else label
                            shown=height==620
                            if ((geometry['width'],geometry['height'])!=(width,height) or
                                    geometry['text']!=tagline or geometry['taglineShown']!=shown or
                                    not geometry['logging'] or geometry['control']!=button or
                                    (shown and (geometry['clipping'] or not geometry['buttonClear'])) or
                                    geometry['caption']!=expected or geometry['title']!=label or accessible!=label or
                                    geometry['fontSizes']!=['12px','12px'] or
                                    nav.setdefault((wider,width,height),geometry['navTop'])!=geometry['navTop']):
                                errors.append(context)
                            if shown:
                                if wider:
                                    assert geometry['textWidth']>default_widths[width],context
                                else:
                                    default_widths[width]=geometry['textWidth']
                                if width in (332,420):
                                    margins.append(geometry['clearance'])
                            checked+=1
                        click(button)
        assert not errors,'\n'.join(map(str,errors))
        assert checked==100
        print(f'PASS · {checked} tagline layouts across three themes, two fonts, three widths, the label breakpoint '
              f'and both command states; {min(margins):.1f}px minimum text-to-button clearance at 332px and 420px')
    finally:
        if previous:
            js(f"""for(const [key,value] of Object.entries({json.dumps(previous)})){{
                if(value===null) localStorage.removeItem(key);
                else localStorage.setItem(key,value);
                dispatchEvent(new StorageEvent('storage',{{key,newValue:value}}));
            }}""")
        request('/window/rect',rect)
        web.queue=original


def check_panel_footers(js,click,clickNode,web,request,url,tmp,capture):
    """Check that expanding a footer cannot push its controls or list out of reach."""
    from browser_views import REVIEW_WIDTHS, layout_panel

    original=web.queue
    rect=request('/window/rect',method='GET')
    destination=tmp/'footer-layout'
    destination.mkdir()
    web.queue=q=pocket.Queue(destination)
    q.action(dict(op='settings',rights=True,diagnostics=True,dock='float',wide=False))
    q.action(dict(op='pause',paused=True))
    q.action(dict(op='submit',approved=True,rows=[row(f'footer{i}') for i in range(12)]))
    with q.guard:
        q.events.extend(f'Fixture helper event {i:02d} · Waiting for the queue' for i in range(24))
        q.history.extend(dict(id=f'completed{i}',ticket=f'completed{i}',number=i+1,
            filename=f'Completed fixture {i}.mp4',state='Saved',height=720,received=1024)
            for i in range(12))
    previous={}
    try:
        request('/window/rect',dict(width=1140,height=700))
        request('/url',{'url':url+'/live/video/title'})
        previous=js("""return Object.fromEntries(['panelPixels','artwork','autoHls','stickyPanel']
            .map(key=>[key,localStorage.getItem(key)]))""")
        js("GM_setValue('autoHls',false);GM_setValue('stickyPanel',false)")
        until(lambda:js("return typeof window.openPocket==='function'"))
        if js("return !root || !$('toggle').hidden"):
            click('toggle')
        until(lambda:js("return $('work').textContent==='Queue (12)' && "
                        "$('done').textContent==='Completed (12)' && !$('save').disabled"))
        js("$('videoContent').style.minHeight='620px'")

        click('settings')
        assert js("""return Array.from($('settingsGroups').querySelectorAll('details details'))
            .every(fold=>!fold.open) && $('options').parentElement.id==='filenameSettings'""")
        click('expandSettings')
        assert js("return $('options').open && $('settingsFolders').open")
        click('work')
        assert js("return !$('log').hidden")
        click('statusButton')
        clickNode('#log > summary')
        assert js("return $('resumeSaved').hidden && $('clear').hidden && !$('cancelQueue').hidden")
        click('done')
        clickNode('#historyControls > summary')

        layouts=(
            ('videos','videoList','videoArt','reviewFooter','save'),
            ('work','jobs','queueArt','statusBar','statusButton'),
            ('done','jobs','queueArt','queueFooter','forget'),
            ('settings','preferences','poster','settingsStatus','saved'),
        )
        shared_style=None
        checked=0
        for dock in ('float','right'):
            if dock=='right':
                chrome=js("return outerHeight-innerHeight")
                request('/window/rect',dict(width=1140,height=460+chrome))
                until(lambda:js("return innerHeight===460"))
            clickNode(f'button[data-dock="{dock}"]')
            until(lambda:q.config['dock']==dock)
            for name in ('professional','oohlala','lololol'):
                click('settings')
                clickNode(f'[data-art="{name}"]')
                until(lambda:js(f"return $('posterImage').dataset.name==='{name}' && !$('posterImage').hidden"))
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,460,dock)
                    for tab,list_id,art_id,footer_id,last_control in layouts:
                        click(tab)
                        geometry=js(f"const [tab,listId,artId,footerId,lastId]={json.dumps([tab,list_id,art_id,footer_id,last_control])};"+"""
                            const panel=root.querySelector('section'), list=$(listId), footer=$(footerId), art=$(artId);
                            const poster=$('posterImage'), last=$(lastId), style=getComputedStyle(footer);
                            const p=panel.getBoundingClientRect(), before=footer.getBoundingClientRect();
                            const contained=(inner,outer)=>inner.top>=outer.top-1 && inner.bottom<=outer.bottom+1 &&
                                inner.left>=outer.left-1 && inner.right<=outer.right+1 && inner.width>0 && inner.height>0;
                            list.scrollTop=0;
                            footer.scrollTop=0;
                            const outerScroll=panel.scrollTop;
                            const folderTools=['completedFilter','refreshCompleted','openFolder','reviewUnverified','finishUpgrades'];
                            const tools=tab!=='done' || folderTools.every(id=>{
                                const control=$(id);
                                return $('completedTools').contains(control) && (control.hidden ||
                                  (contained(control.getBoundingClientRect(),p) &&
                                   control.getBoundingClientRect().bottom<=list.getBoundingClientRect().top+1));
                            });
                            const folds=tab==='work'?$('statusDetails').contains($('log')) && $('log').open && !$('listButton').hidden:
                                tab==='done'?footer.contains($('historyControls')) && $('historyControls').open && !$('listButton').hidden:
                                tab==='settings'?footer.contains($('online')) && $('options').open:
                                footer.contains($('count')) && footer.contains($('saveHelp')) && footer.contains($('exceptionSummary'));
                            list.scrollTop=list.scrollHeight;
                            const v=list.getBoundingClientRect(), a=poster.getBoundingClientRect();
                            const relativeLast=last.offsetHeight;
                            last.scrollIntoView({block:'nearest',inline:'nearest'});
                            const after=footer.getBoundingClientRect();
                            const state={panel:[p.width,p.height], list:[list.clientHeight,list.scrollTop,list.scrollWidth-list.clientWidth],
                                footer:[footer.clientHeight,footer.scrollHeight,footer.scrollTop,footer.scrollWidth-footer.clientWidth],
                                style:[style.borderTopWidth,style.borderTopColor,style.paddingTop,style.paddingRight],
                                aligned:Math.abs(v.left-after.left)<=1 && Math.abs(v.right-after.right)<=1,
                                separated:v.bottom<=after.top+1 && contained(after,p) && !footer.contains(list),
                                vertical:[p.top,v.top,v.bottom,after.top,after.bottom,p.bottom],
                                posterLast:list.lastElementChild===art && art.lastElementChild===poster,
                                posterFits:contained(a,v) && Math.abs(a.width/a.height-560/512)<.015,
                                footerStable:before.top===after.top && before.bottom===after.bottom && outerScroll===panel.scrollTop,
                                reachable:relativeLast>0 && contained(last.getBoundingClientRect(),after),
                                tools,folds};
                            footer.scrollTop=0;
                            return state;
                        """)
                        context=(dock,name,width,tab,geometry)
                        assert geometry['panel']==[width,460],context
                        assert geometry['list'][0]>=64 and geometry['list'][1]>0 and geometry['list'][2]<=1,context
                        assert 0<geometry['footer'][0]<=139 and geometry['footer'][3]<=1,context
                        if tab=='work':
                            assert geometry['footer'][0]==35 and geometry['footer'][2]==0,context
                        else:
                            if shared_style is None:
                                shared_style=geometry['style']
                            assert geometry['style']==shared_style and shared_style[0]=='1px',context
                        for check in ('aligned','separated','posterLast','posterFits','footerStable','reachable','tools','folds'):
                            assert geometry[check],(check,context)
                        if width==431:
                            capture(f'footer-{dock}-{name}-{tab}')
                        checked+=1
        assert checked==96
        print(f'PASS · {checked} 460px-high footer layouts across four tabs, three artworks, two panel positions and four widths')
    finally:
        if previous:
            js(f"""for(const [key,value] of Object.entries({json.dumps(previous)})){{
                if(value===null) localStorage.removeItem(key);
                else localStorage.setItem(key,value);
                dispatchEvent(new StorageEvent('storage',{{key,newValue:value}}));
            }}""")
        request('/window/rect',rect)
        web.queue=original


def check_index_progress(js,click,web,request,url,tmp):
    archive=tmp/'Progress fixture'
    archive.mkdir()
    (archive/'Example.mp4').write_bytes(b'fixture')
    original=web.queue
    web.queue=q=pocket.Queue(tmp/'progress-output')
    q.action(dict(op='settings',rights=True))
    folder=dict(op='comparisonFolder',path=str(archive),approved=True)
    q.action(dict(folder,add=True))
    q.action(dict(folder,option='embedded',enabled=True,folderVersion=q.folder_version))
    release=threading.Event()
    def slow(file,check):
        if not release.wait(15):
            raise AssertionError('No progress polls')
        return set()
    try:
        with patch.object(pocket,'probe_embedded',side_effect=slow) as probe:
            request('/url',{'url':url+'/web/links#idle'})
            click('toggle')
            until(lambda:js("return $('compareNote').textContent.includes('Indexing in background')"))
            click('settings')
            begin=js("""$('settingsDuplicates').open=true;window.control=$('comparisonList').querySelector('input');
                control.focus();window.monitor=[];
                new MutationObserver(()=>monitor.push($('compareNote').textContent))
                  .observe($('compareNote'),{childList:true,subtree:true});
                return window.scans""")
            until(lambda:js('return window.scans')>=begin+4)
            assert js("return control.isConnected && root.activeElement===control && !monitor.length")
            release.set()
            until(lambda:js("return $('compareNote').textContent==='Embedded check complete'"))
            assert js("""return control.isConnected && root.activeElement===control &&
                $('comparisonList').textContent.includes('1 inspected') &&
                $('folderState').textContent.startsWith('Last check')""")
            assert probe.call_count==1
            done=js("return window.scans")
            js("window.pollNow()")
            click('videos')
            assert js("return window.scans")==done
            print('PASS · slow index preserves Settings focus and reports steady progress through completion')
    finally:
        release.set()
        web.queue=original
        request('/url',{'url':url+'/finished'})


def check_scan_limits(js,click,web,request,url,tmp):
    archive=tmp/'Scan archive'
    at24=archive.joinpath(*['x']*24)
    at25=at24/'x'
    at25.mkdir(parents=True)
    (at24/'Downloads [720p].mp4').write_bytes(b'fixture')
    (at25/'Downloads [1080p].mp4').write_bytes(b'fixture')
    wide=tmp/'Wide archive'
    wide.mkdir()
    for i in range(28):
        (wide/f'.{i}').touch()
    previous=web.queue
    state=tmp/'scan-state'
    state.mkdir()
    web.queue=q=pocket.Queue(tmp/'scan-output',prefs=state/'settings.json')
    try:
        q.action(dict(op='settings',rights=True,pattern='{title} [{quality}]'))
        q.action(dict(op='pause',paused=True))
        folder=dict(op='comparisonFolder',path=str(archive),approved=True)
        q.action(dict(folder,add=True))
        q.action(dict(folder,option='subfolders',enabled=True,folderVersion=q.folder_version))
        q.action(dict(folder,path=str(wide),add=True))
        request('/url',{'url':url+'/web/links#idle'})
        click('toggle')
        click('settings')
        def matches():
            return js("return [...$('results').querySelectorAll('.match')].map(n=>!n.hidden)")
        def enter_limit(name,value):
            js("$('advancedDuplicates').open=true")
            field=js(f"return $({json.dumps(name)})")
            target='/element/'+next(iter(field.values()))
            request(target+'/clear',{})
            request(target+'/value',{'text':value})
        until(lambda:matches()==[True,False])
        assert js("return !$('scanBounds').hidden && $('scanDepth').value==='24' && $('scanEntries').value==='20000'")
        assert js("return $('comparisonList').textContent.includes('Depth limit reached (24)')")
        js("""const send=window.GM_xmlhttpRequest;
            window.GM_xmlhttpRequest=opts=>{
              const data=JSON.parse(opts.data);
              return data.op==='compareNames' && data.refresh
                ?send({...opts,onload:reply=>{window.oldScan=()=>opts.onload(reply)}}):send(opts);
            };""")
        click('refreshFolders')
        until(lambda:js("return !!window.oldScan"))
        old=q.folder_version
        enter_limit('scanDepth','25')
        until(lambda:js("return $('saved').textContent==='Saved'") and matches()==[True,True])
        assert q.config['scanDepth']==25 and q.folder_version!=old
        js("window.oldScan()")
        assert matches()==[True,True]
        assert js("return !$('comparisonList').textContent.includes('limit reached')")
        enter_limit('scanEntries','27')
        until(lambda:js("return $('comparisonList').lastChild.textContent.includes('Entry limit reached (27)')"))
        assert q.config['scanEntries']==27 and matches()==[True,True]
        current_action=q.action
        def churn_before_submit(data):
            if data.get('op')=='submit':
                current_action(dict(op='settings',scanDepth=26))
                current_action(dict(op='settings',scanDepth=25))
            return current_action(data)
        q.action=churn_before_submit
        click('videos')
        until(lambda:js("return !$('save').disabled || !$('results').querySelector('.folderOverride').disabled"))
        assert js("return $('save').disabled")
        override = js("return $('results').querySelector('.folderOverride')")
        request('/element/'+next(iter(override.values()))+'/click',{})
        until(lambda:js("return !$('save').disabled"))
        click('save')
        until(lambda:js("return $('note').textContent.includes('Comparison settings changed')") or len(q.waiting)>0)
        assert not q.waiting
        # The next fixture opens the same page and needs a fresh document.
        request('/url',{'url':url+'/finished'})
        print('PASS · Settings scan bounds, retained matches, late evidence and stale approval')
    finally:
        web.queue=previous


def check_bulk_upgrades(js,click,clickNode,web,request,url,tmp):
    archive=tmp/'Batch archive'
    archive.mkdir()
    qualities={'Bulk one.mp4':720,'Bulk one (2).mp4':720,'Bulk two.mp4':480,'Bulk three.mp4':1080,'Bulk four.mp4':None}
    for name in qualities:
        (archive/name).write_bytes(b'fixture file')
    q=web.queue=pocket.Queue(tmp/'Batch destination')
    q.action(dict(op='settings',rights=True,pattern='{title} [{quality}]'))
    q.action(dict(op='pause',paused=True))
    q.action(dict(op='comparisonFolder',path=str(archive),approved=True,add=True))
    # Exercise the direct dialog used by helpers without guided review support.
    action=q.action
    def legacy_action(data):
        reply=action(data)
        if 'reviewRecovery' in reply:
            reply['reviewRecovery']=False
        return reply
    q.action=legacy_action

    def open_review():
        request('/url',{'url':url+'/web/empty#idle'})
        until(lambda:js("return typeof window.openPocket==='function'"))
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected')"))
        click('pasteGroup')
        request('/alert/text',{'text':' '.join(url+'/videos/bulk-'+n for n in ('one','two','three','four'))})
        request('/alert/accept',{})
        until(lambda:js("return $('results').querySelectorAll('.candidateEntry').length===5 && !$('checkDuplicates').disabled"))
        click('all')
        assert js("return [...$('results').querySelectorAll('article label.item:first-child input')].every(n=>!n.checked)")
    open_review()
    seen=[]
    release=threading.Event()
    def measure(root,hit,info,cache=None):
        seen.append(hit.name)
        if not release.wait(12):
            raise AssertionError('Timed out waiting for the two quality checks')
        height=qualities[hit.name]
        if not height:
            raise pocket.Problem('Fixture file is unreadable')
        return (dict(quality=height,width=1280,height=height,durationSeconds=1,container='mp4',tracks=[],chapters=0,
                     exact=hit.name!='Bulk one (2).mp4',blocked='',tagIssue=''),[],{})
    def progress():
        return js("return $('bulkProgress').textContent")
    def dialog_text():
        return js("return root.querySelector('.upgradeDialog')?.textContent")
    with patch.object(pocket,'read_copy',side_effect=measure):
        click('checkDuplicates')
        try:
            until(lambda:len(seen)==2)
            click('cancelDuplicateChecks')
        finally:
            release.set()
        until(lambda:'Cancelled' in progress() and js("return $('cancelDuplicateChecks').hidden"))
        assert len(seen)==2 and not q.waiting
        click('checkDuplicates')
        until(lambda:'5 of 5' in progress() and '2 eligible' in progress())
        assert sorted(seen)==sorted(qualities),seen
        assert js("return $('bulkProblems').textContent.includes('Bulk four.mp4') && $('bulkProblems').textContent.includes('unreadable')")
        click('bulkUpgrade')
        assert js("return [...root.querySelectorAll('.bulkVideo input')].map(n=>n.checked)")==[True,True]
        assert all(text in dialog_text() for text in ('720p on disk','480p on disk','Upgrade to 1080p',
                   'Batch destination','Bulk one [1080p].mp4','/videos/bulk-two','2 copies selected for removal','No backup'))
        clickNode('.upgradeDialog .bulkIdentity input')
        assert '3 copies selected for removal' in dialog_text()
        clickNode('.upgradeDialog .bulkRemove input')
        assert '0 copies selected for removal' in dialog_text()
        clickNode('.upgradeDialog .bulkRemove input')
        clickNode('.upgradeDialog fieldset:nth-of-type(2) .bulkVideo input')
        assert '1 video selected' in dialog_text()
        clickNode('.upgradeDialog .actionRow button:first-child')
        assert not q.waiting and len(seen)==5
        assert js("return [...$('results').querySelectorAll('.upgradeCandidate')].filter(n=>!n.disabled).length===3")
        click('bulkUpgrade')
        assert '2 copies selected for removal' in dialog_text()
        clickNode('.upgradeDialog fieldset:nth-of-type(2) .bulkVideo input')
        assert '3 copies selected for removal' in dialog_text()
        click('queueBulkUpgrades')
        until(lambda:js("return !root.querySelector('dialog[open]') && $('note').textContent.includes('Queued 2 of 2')"))
        assert len(seen)==5
        assert {j['title']:{Path(c.path).name for c in j['upgradeCopies']} for j in q.waiting}=={
            'Bulk one':{'Bulk one.mp4','Bulk one (2).mp4'},'Bulk two':{'Bulk two.mp4'}}
        assert all(j['removeCopies'] and j['height']==1080 for j in q.waiting)
        request('/url',{'url':url+'/finished'})
        q.action(dict(op='clearQueue',tickets=[j['ticket'] for j in q.waiting]))
        seen.clear()
        qualities['Bulk one (2).mp4']=1080
        open_review()
        click('checkDuplicates')
        until(lambda:'2 eligible' in progress())
        click('bulkUpgrade')
        clickNode('.upgradeDialog .bulkIdentity input')
        assert 'confirmed copy already meets the target' in dialog_text()
        assert '1 video selected' in dialog_text()
        clickNode('.upgradeDialog .bulkIdentity input')
        assert '2 videos selected' in dialog_text()
        clickNode('.upgradeDialog fieldset:nth-of-type(2) .bulkVideo input')
        clickNode('.upgradeDialog .bulkRemove input')
        click('queueBulkUpgrades')
        until(lambda:js("return !root.querySelector('dialog[open]') && $('note').textContent.includes('Queued 1 of 1 upgrade')"))
        assert [j['title'] for j in q.waiting]==['Bulk one'] and not q.waiting[0]['removeCopies']
        js("""const card=[...$('results').querySelectorAll('article')].find(n=>n.querySelector('label.item').textContent.startsWith('Bulk two'));
              card.id='remainingBulkVideo'; card.querySelector('.folderCandidates').parentElement.open=true""")
        clickNode('#remainingBulkVideo .upgradeCandidate')
        click('queueUpgrade')
        until(lambda:len(q.waiting)==2)
        assert sorted(seen)==sorted(qualities) and all((archive/n).exists() for n in qualities)
    print('PASS · five bulk quality checks, two concurrent, cancelled then resumed, two upgrades from unchecked cards')


def check_duplicate_candidates(js,click,clickNode,web,request,url,tmp):
    previous=web.queue
    archive=tmp/'Candidate archive'
    nested=archive/('<sample> & '+('long-directory-'*12))
    nested.mkdir(parents=True)
    renamed=nested/'Renamed.mp4'
    named=archive/'Candidate one (2).mkv'
    embedded=archive/'Header only.mp4'
    second=archive/'Candidate two.mp4'
    third=archive/'Fixture Writer Candidate three walks across the northern mountains just b.mkv'
    for path in (renamed,named,embedded,second,third):
        path.write_bytes(b'media')
    meta=dict(title='Candidate one',author='Fixture Writer',id='Synthetic')
    renamed.with_suffix('.json').write_text(pocket.sidecar(dict(info=meta,height=720),dict(bytes=5)))
    state=tmp/'candidate-state'
    state.mkdir()
    web.queue=q=pocket.Queue(tmp/'candidate-output',prefs=state/'settings.json')
    first=url+'/videos/dc-one'
    digest=hashlib.sha256((first+'\n').encode()).hexdigest()[:61]
    identity='web'+digest
    q.records[identity]=[1]
    q.details[identity]=[dict(verifiedQuality=720,sourceId='src'+digest)]
    q.action(dict(op='settings',rights=True,dock='right',wide=False,pattern='{title} [{quality}]'))
    q.action(dict(op='pause',paused=True))
    folder=dict(op='comparisonFolder',path=str(archive),approved=True)
    q.action(dict(folder,add=True))
    q.action(dict(folder,option='subfolders',enabled=True,folderVersion=q.folder_version))
    def card(title,body):
        return js("const card=[...$('results').querySelectorAll('article')].find(el=>"
                  "el.querySelector('label.item').textContent.startsWith("+json.dumps(title)+"));"+body)
    def target(title,selector):
        result=card(title,'return card.querySelector('+json.dumps(selector)+')')
        return '/element/'+next(iter(result.values()))
    def press(title,selector):
        focused=card(title,"const n=card.querySelector("+json.dumps(selector)+");"
                     "n.scrollIntoView({block:'nearest'});n.focus();"
                     "return [root.activeElement===n,root.activeElement?.outerHTML.slice(0,200),"
                     "n.closest('[hidden]')?.outerHTML.slice(0,200),n.getBoundingClientRect().toJSON()];")
        assert focused[0], (selector,focused)
        request('/actions',{'actions':[dict(type='key',id='duplicate-review-keys',actions=[
            dict(type='keyDown',value=chr(0xe007)),dict(type='keyUp',value=chr(0xe007))])]})
        request('/actions',method='DELETE')
    def pointer(title,selector):
        request(target(title,selector)+'/click',{})
    def match(title):
        return card(title,"return !card.querySelector('.match').hidden")
    def paths(title):
        return card(title,"return [...(card?.querySelectorAll('.candidatePath')||[])].map(n=>n.textContent)")
    one,two,three='Candidate one','Candidate two','Candidate three'
    opened=[]
    def opener(path):
        opened.append(path)
        return type('Desktop',(),{'wait':lambda self,timeout:0})()
    def probe(fd,check):
        if os.path.samestat(os.fstat(fd),embedded.stat()):
            return {('embedded-title','candidate one','fixture writer')}
        if os.path.samestat(os.fstat(fd),named.stat()):
            return {('embedded-source','src'+digest)}
        return set()
    try:
        with patch.object(q,'start_folder_opener',side_effect=opener), \
             patch.object(pocket,'probe_embedded',side_effect=probe):
            request('/url',{'url':url+'/web/empty#idle'})
            until(lambda:js("return typeof window.openPocket==='function'"))
            js("""GM_setValue('panelPixels',{pinned:332});
                Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.pathCopied=text}}});""")
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            click('settings')
            if not js("return $('qualityPicker').checked"):
                click('qualityPicker')
            click('videos')
            click('pasteGroup')
            request('/alert/text',{'text':' '.join((first,url+'/videos/dc-two',url+'/videos/dc-three'))})
            request('/alert/accept',{})
            until(lambda:paths(three)==[str(third)])
            assert card(three,"return card.querySelector('.match').textContent.includes('Similar filename') && card.querySelector('input').checked")
            for option in ('metadata','embedded'):
                q.action(dict(folder,option=option,enabled=True,folderVersion=q.folder_version))
            click('settings')
            click('refreshFolders')
            click('videos')
            try:
                until(lambda:set(paths(one))=={str(renamed),str(named),str(embedded)} and paths(two)==[str(second)])
            except AssertionError:
                raise AssertionError(js("return [$('note').textContent,$('folderState').textContent,$('results').textContent]")) from None
            assert paths(three)==[str(third)]
            assert card(one,"return card.querySelector('.match').title.split('\\n')")==[str(renamed),str(named),str(embedded)]
            assert card(one,"return card.querySelector('.prior').textContent.includes('previously saved up to 720p')")
            request(target(one,'select option[value="1080"]')+'/click',{})
            until(lambda:card(one,"return card.querySelector('select:enabled')?.value==='1080'") and
                  paths(one)==[str(renamed),str(named),str(embedded)])
            press(one,'.folderCandidates')
            assert card(one,"""return card.querySelector('.folderCandidates').parentElement.open &&
                root.querySelector('section').offsetWidth===332 &&
                [...card.querySelectorAll('.candidatePath')].every(n=>
                  n.clientWidth>0 && n.scrollWidth<=n.clientWidth && n.children.length===0)""")
            assert card(one,"return [...card.querySelectorAll('.candidatePath')].map(n=>n.previousSibling.textContent)") == [
                'Sidecar · same title and author','Similar filename · Embedded source identity','Embedded title and author']
            previous_rect=request('/window/rect',method='GET')
            request('/window/rect',dict(width=1200,height=1150))
            for side in ('float','right'):
                for width in (560,431,332):
                    js(f"""const key='panelPixels',value={{dock:'{side}',pinned:{width},floating:{width},height:950}};
                       GM_setValue(key,value);
                       dispatchEvent(new StorageEvent('storage',{{key,newValue:JSON.stringify(value)}}));""")
                    until(lambda:js(f"return root.querySelector('section').offsetWidth==={width}") and
                          card(one,"return card?.querySelectorAll('button.checkQuality').length===3"))
                    assert card(one,"""return [...card.querySelectorAll('.candidateEntry,.candidatePath,.actionRow')]
                        .every(n=>n.clientWidth>0 && n.scrollWidth<=n.clientWidth+1) &&
                        [...card.querySelectorAll('.candidateEntry')].every(n=>n.querySelector('button').textContent==='Check quality') &&
                        $('videoList').scrollWidth<=$('videoList').clientWidth+1 &&
                        getComputedStyle(root.querySelector('header strong')).fontSize==='16px' &&
                        getComputedStyle($('save')).fontSize==='14px' &&
                        getComputedStyle(card.querySelector('button.checkQuality')).fontSize==='12px'"""),(side,width)
            request('/window/rect',previous_rect)
            press(one,'.candidateActions button:first-child')
            until(lambda:js("return window.pathCopied")==str(renamed))
            js("navigator.clipboard.writeText=async()=>{throw new Error('Unavailable')}")
            press(one,'.candidateActions button:first-child')
            until(lambda:card(one,"return card.textContent.includes('Press Ctrl+C to copy the selected path.')"))
            assert js("return window.getSelection().toString()")==str(renamed)
            pointer(one,'.candidateActions button:nth-child(2)')
            until(lambda:opened==[str(nested)])
            renamed.unlink()
            renamed.write_bytes(b'media')
            pointer(one,'.candidateActions button:nth-child(2)')
            until(lambda:card(one,"return card.textContent.includes('candidate changed or expired')"))
            assert opened==[str(nested)]

            press(one,'.folderOverride')
            assert not match(one) and match(two) and match(three)
            assert paths(two)==[str(second)] and paths(three)==[str(third)]
            assert card(one,"""return card.querySelector('select').value==='1080' &&
                card.querySelector('input').checked &&
                card.querySelector('.prior').textContent.includes('previously saved up to 720p')""")
            press(one,'.folderOverride')
            assert match(one)
            press(one,'.folderOverride')
            press(two,'.folderOverride')
            click('skipMatches')
            assert card(two,"return card.querySelector('input').checked")
            assert not card(three,"return card.querySelector('input').checked")
            click('undoMatches')
            assert card(three,"return card.querySelector('input').checked")
            press(two,'.folderOverride')
            assert match(two) and not match(one)

            click('settings')
            field=js("$('settingsDuplicates').open=$('advancedDuplicates').open=true;return $('scanDepth')")
            field='/element/'+next(iter(field.values()))
            request(field+'/clear',{})
            request(field+'/value',{'text':'0'})
            until(lambda:q.config['scanDepth']==0 and paths(one)==[str(named),str(embedded)])
            click('videos')
            assert not match(one) and match(two)
            assert card(one,"return card.querySelector('select').value==='1080'")
            press(two,'.folderOverride')
            press(three,'.folderOverride')
            until(lambda:js("return $('save').textContent==='Download 2 ready' && !$('requestDownload').hidden"))
            click('requestDownload')
            until(lambda:js("return $('progressAction').textContent==='Review upgrades (1)' && !$('progressAction').disabled"))
            assert not q.waiting
            click('progressAction')
            assert js("return root.querySelector('.bulkDialog').textContent.includes('Upgrade to 1440p')")
            click('queueBulkUpgrades')
            until(lambda:len(q.waiting)==3)
            job=next(job for job in q.waiting if job['id']==identity)
            assert job['url']=='https://media.example.org/one-1440p.mp4' and job['decision']['mode']=='upgrade'
            assert q.quality_history()[identity]['highest']==720
        # Real media and embedded checks, without the candidate probe mock.
        from test_candidate_tagging import sample
        request('/url',{'url':url+'/finished'})
        web.queue=q=pocket.Queue(tmp/'tagged-output')
        q.action(dict(op='settings',rights=True))
        library=tmp/'tagged-library'
        library.mkdir()
        path=library/third.name
        sample(path)
        untouched=path.read_bytes()
        folder=dict(op='comparisonFolder',path=str(library),approved=True)
        q.action(dict(folder,add=True))
        q.action(dict(folder,option='embedded',enabled=True,folderVersion=q.folder_version))
        request('/url',{'url':url+'/web/empty#idle'})
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected')"))
        click('pasteGroup')
        request('/alert/text',{'text':url+'/videos/dc-three'})
        request('/alert/accept',{})
        until(lambda:paths(three)==[str(path)])
        press(three,'.folderCandidates')
        until(lambda:card(three,"return !card.querySelector('.upgradeCandidate').disabled"))
        until(lambda:card(three,"return card.textContent.includes('720p on disk · 1080p available')"))
        assert card(three,"return card.textContent.includes('audio aac') && card.querySelector('input').checked")
        press(three,'.candidateEntry .confirmCopy')
        assert card(three,"return card.textContent.includes('Confirmed for this review')")
        click('settings')
        click('removeOlderCopies')
        until(lambda:not q.config['removeOlderCopies'])
        click('videos')
        press(three,'.upgradeCandidate')
        assert js("return [...root.querySelectorAll('.upgradeDialog input')].map(n=>n.checked)")==[True,False]
        clickNode('.upgradeDialog .actionRow button:first-child')
        click('settings')
        click('removeOlderCopies')
        until(lambda:q.config['removeOlderCopies'])
        click('videos')
        assert not q.waiting and path.read_bytes()==untouched
        js("window.confirm=message=>{window.tagQuestion=message;return false}")
        press(three,'.addSourceTags')
        question=js("return window.tagQuestion")
        assert str(path) in question and url+'/videos/dc-three' in question
        assert path.read_bytes()==untouched and card(three,"return card.querySelector('input').checked")
        js("window.confirm=()=>true")
        press(three,'.addSourceTags')
        until(lambda:card(three,"return card.querySelector('.match').textContent.includes('1080p upgrade available')"))
        assert card(three,"return card.querySelector('input').checked && card.querySelector('.match').textContent.includes('720p')")
        request(target(three,'select option[value="720"]')+'/click',{})
        until(lambda:card(three,"return card.querySelector('select').value==='720' && !card.querySelector('input').checked"))
        assert card(three,"return !card.querySelector('input').checked && card.querySelector('.addSourceTags').disabled")
        assert list(library.iterdir())==[path] and not q.history and not q.waiting
        q.action(dict(op='pause',paused=True))
        other=library/third.with_stem(third.stem+' (2)').name
        sample(other)
        click('settings')
        click('refreshFolders')
        click('videos')
        request(target(three,'select option[value="1080"]')+'/click',{})
        until(lambda:len(paths(three))==2)
        order=paths(three)
        secondary='.candidateEntry:nth-child('+str(order.index(str(other))+1)+') '
        primary='.candidateEntry:nth-child('+str(order.index(str(path))+1)+') '
        press(three,secondary+'.checkQuality')
        until(lambda:card(three,"return card.textContent.includes('Confirm for review')"))
        press(three,secondary+'.confirmCopy')
        press(three,primary+'.upgradeCandidate')
        until(lambda:js("return !!root.querySelector('.upgradeDialog[open]')"))
        assert js("return [...root.querySelectorAll('.upgradeDialog input')].map(n=>n.checked)")==[True,False,True]
        assert js("return root.querySelector('.upgradeDialog').textContent.includes('tagged-output')")
        from browser_views import REVIEW_WIDTHS, check_dialog_layout, layout_panel
        rect=request('/window/rect',method='GET')
        try:
            request('/window/rect',dict(width=1140,height=700))
            for dock in ('float','right'):
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,420,dock)
                    check_dialog_layout(js,'.upgradeDialog[open]',width)
                    assert js("""const footer=root.querySelector('.upgradeDialog .dialogFooter');
                        return footer.innerText.includes('1 of 2') && footer.innerText.includes('Removal is permanent')""")
        finally:
            request('/window/rect',rect)
            layout_panel(js,332,950)
        clickNode('.upgradeDialog .upgradeCopies:nth-of-type(2) input')
        assert js("return [...root.querySelectorAll('.upgradeDialog input')].map(n=>n.checked)")==[True,True,True]
        clickNode('.upgradeDialog .upgradeCopies:nth-of-type(2) input')
        click('queueUpgrade')
        try:
            until(lambda:len(q.waiting)==1)
        except AssertionError:
            raise AssertionError(js("return [$('note').textContent,root.querySelector('.upgradeDialog')?.textContent]"))
        job=q.waiting[0]
        assert job['fixedQuality'] and job['removeCopies'] and job['height']==1080
        assert [copy.path for copy in job['upgradeCopies']]==[str(path)]
        assert path.exists() and other.exists()
        def transfer(job,stage,pacer):
            subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',other,'-vf','scale=1920:1080',
                            '-threads','1','-map_metadata','-1','-c:a','copy','-f','mp4',stage],check=True)
            job['total']=job['received']=stage.stat().st_size
        q.fetch=transfer
        click('work')
        click('pause')
        until(lambda:q.history or q.failed)
        assert q.history and not path.exists() and other.exists(), (q.history,q.failed.keys())
        click('pause')
        until(lambda:js("return $('done').textContent.includes('(1)')"))
        assert js("return !$('jobs').innerText.includes('Upgrade results') && !$('jobs').innerText.includes('Removed after verified upgrade')")
        click('done')
        ticket = json.dumps(job['ticket'])
        card = f'#entries [data-ticket={ticket}]'
        assert js(f"""const card=root.querySelector({json.dumps(card)});
            return card.innerText.includes('1080p') &&
                card.querySelector('.completedUpgradeResults summary').textContent.includes('Removed after verified upgrade')""")
        clickNode(card+' .completedUpgradeResults summary')
        assert js(f"""return root.querySelector({json.dumps(card+' .cleanupResult')}).innerText.endsWith({json.dumps(str(path))})""")
        with patch.object(q,'start_file_opener') as opener:
            opener.return_value.wait.return_value=0
            clickNode(card+' .queueMore summary')
            clickNode(card+' .openCompletedFile')
            until(lambda:js("return $('note').textContent.includes('Requested opening the saved video')"))
            opener.assert_called_once_with(str(tmp/'tagged-output'/q.history[0]['filename']))
        request('/url',{'url':url+'/finished'})
        check_bulk_upgrades(js,click,clickNode,web,request,url,tmp)
        print('PASS · two independent checks, temporary confirmation, upgrade cancellation and selection')
        print('PASS · confirming one local file embeds measured quality and refreshes the duplicate decision')
    finally:
        request('/url',{'url':url+'/finished'})
        web.queue=previous
    print('PASS · exact duplicate candidates, keyboard and clipboard at 332px, mocked folder opening, row override and verified quality')


def check_batch_panel(js,click,clickNode,web,request,url,tmp):
    original=web.queue
    archive=tmp/'Archive'
    archive.mkdir()
    (archive/'Downloads [1080p] (2).mkv').write_bytes(b'sample')
    directory=tmp/'session'
    directory.mkdir()
    prefs=directory/'limits.json'
    web.queue=q=pocket.Queue(directory/'library',prefs=prefs)
    current_action=q.action
    def older_helper(data):
        assert 'embedded' not in data and data.get('option')!='embedded'
        reply=current_action(data)
        for key in ('embeddedComparison','candidates','candidateOverflow','candidateScan','candidateInspection','candidateUpgrade'):
            reply.pop(key,None)
        return reply
    q.action=older_helper
    q.action(dict(op='settings',rights=True,dock='right',pattern='{title} [{quality}]',closePolicy='finish'))
    q.action(dict(op='pause',paused=True))
    request('/url',{'url':url+'/web/links#idle'})
    until(lambda:js("return location.pathname==='/web/links' && typeof window.openPocket==='function'"))
    js("""GM_setValue('panelPixels',{pinned:332});
        document.querySelector('meta[name=author]').content='a'.repeat(501);
        document.querySelector('a').dataset.sizeBytes='1572864';""")
    click('toggle')
    until(lambda:js("return !$('save').disabled"))
    js("""const doc=new DOMParser().parseFromString('<div class="playlist-videos">'+
          '<a href="/a/video/title"></a><a href="/a/video/two"></a><a href="/a/video/title#again"></a></div>','text/html');
        window.members=testMembers(doc,location.origin+'/p/playlist/list')""")
    assert js("return !$('upgradeSupport').hidden && $('removeOlderCopies').disabled && $('upgradeSupport').textContent.includes('Update')")
    assert js("return window.members.map(m=>m.url)")==[url+'/a/video/title',url+'/a/video/two']
    for host,path in [(HOSTS['xh'],'/videos/example-xh99999'),(f'www.{HOSTS["xv"]}','/video.abc123/clip')]:
        origin='https://'+host
        links=js("const [origin,path]="+json.dumps([origin,path])+";"+"""
            const doc=new DOMParser().parseFromString('<div class="playlist-videos">'+
                '<a href="'+path+'">First</a><a href="'+path+'#again">Copy</a>'+
                '<a href="/playlists/other">Other list</a><a href="'+path+'?token=private">Private</a>'+
                '<a href="https://elsewhere.example/videos/unrelated">Remote</a></div>'+
                '<a href="/videos/related">Related</a>','text/html');
            return testMembers(doc,origin+'/playlists/123')?.map(m=>m.url)""")
        assert links==[origin+path],links
    assert js("return $('batchSize').textContent")=='Est. 1.5 MiB + 1 unknown'
    assert js("return root.querySelector('section').offsetWidth===332")
    for font in ('system-ui','DejaVu Sans'):
        layout=js("""const h=root.querySelector('header'),style=document.createElement('style');
            style.textContent='header,header *{font-family:FONT}';
            root.append(style);
            const size=[h,h.querySelector('strong'),$('positionMenu'),$('dismiss')].map(n=>n.getBoundingClientRect());
            style.remove();
            return size""".replace('FONT',font))
        header,brand,position,menu=layout
        assert js("return $('positionMenu').textContent.includes('Pinned right')")
        assert brand['right']<=position['left'] and menu['right']<=header['right']+1 and header['height']<45,(font,layout)
    def one_line(ids):
        assert js("return new Set("+json.dumps(ids)+".map(id=>$(id).offsetTop)).size===1")
    one_line(['videos','work','done','settings'])
    one_line(['pasteGroup','collect','redetect'])
    click('dismiss')
    assert js("return $('panelState').textContent.includes('paused') && $('exitPolicy').textContent.includes('Finish active')")
    click('exitSettings')
    assert js("return !!($('comparisonAdd').compareDocumentPosition($('comparisonList')) & Node.DOCUMENT_POSITION_FOLLOWING)")
    js("$('comparePath').value="+json.dumps(str(archive)))
    click('addFolder')
    until(lambda:js("return !$('skipMatches').disabled"))
    assert js("return root.querySelectorAll('#comparisonList input').length===2 && !root.querySelector('#comparisonList input:checked')")
    assert js("return !$('results').querySelector('.folderCandidates')")
    assert js("return $('results').querySelector('.match:not([hidden])').title")==str(archive)
    info=js("let row; GM_getTabs(t=>row=t.one.directVideos[0].info);return row")
    assert len(info['author'])==501
    child=archive/'Child'
    child.mkdir()
    (child/'Renamed.mp4').write_bytes(b'video')
    (child/'Renamed.json').write_text(pocket.sidecar(dict(info=info,height=720),dict(bytes=5)))
    # An idle on-demand helper can exit while this Settings page is open.
    web.queue=q=pocket.Queue(directory/'library',prefs=prefs)
    q.action(dict(op='pause',paused=True))
    js("window.previousFolder=root.querySelector('#comparisonList input')")
    clickNode('#comparisonList input[aria-label^="Include subfolders"]')
    until(lambda:js("""return !window.previousFolder.isConnected && $('folderState').textContent.startsWith('Last check') &&
        root.querySelector('#comparisonList input:checked')!==null"""))
    assert js("return $('results').firstChild.querySelector('.match').hidden && root.querySelectorAll('#comparisonList input').length===3")
    web.queue=q=pocket.Queue(directory/'library',prefs=prefs)
    # The browser is still open, but no review draft has been written.
    assert q.draft is None and not q.draft_path.exists()
    q.action(dict(op='pause',paused=True))
    clickNode('#comparisonList input[aria-label^="Check metadata"]')
    until(lambda:js("return $('results').firstChild.querySelector('.match').textContent.includes('Same site and video ID')"))
    assert js("return $('save').textContent==='Download 2'")
    # An actual scope change in another tab must be shown before applying the edit.
    q.action(dict(op='comparisonFolder',path=str(archive),approved=True,option='subfolders',
                  enabled=False,folderVersion=q.folder_version))
    clickNode('#comparisonList input[aria-label^="Check metadata"]')
    until(lambda:js("return $('note').textContent.includes('Check the updated settings')"))
    assert q.config['compareOptions']=={str(archive):dict(metadata=True)}
    clickNode('#comparisonList input[aria-label^="Include subfolders"]')
    until(lambda:js("return $('results').firstChild.querySelector('.match').textContent.includes('Same site and video ID')"))
    clickNode('#comparisonList input[aria-label^="Check metadata"]')
    until(lambda:js("return $('results').firstChild.querySelector('.match').hidden && !$('skipMatches').disabled"))
    share=tmp/'Share'
    share.mkdir()
    js("$('comparePath').value="+json.dumps(str(share)))
    click('addFolder')
    until(lambda:js("return $('comparisonList').children.length===2 && $('folderState').textContent.startsWith('Last check')"))
    share.rename(tmp/'Disconnected')
    click('refreshFolders')
    until(lambda:js("return $('comparisonList').lastChild.textContent.includes('Skipped · not found or not mounted')"))
    assert js("""return !$('compareNote').hidden && $('compareNote').textContent.includes('Skipped') &&
        $('save').disabled && !$('skipMatches').disabled"""),js(
            "return [$('compareNote').hidden,$('compareNote').textContent,$('save').disabled,$('save').textContent,$('skipMatches').disabled,$('saveHelp').textContent]")
    clickNode('#comparisonList>div:last-child button')
    until(lambda:js("return $('comparisonList').children.length===1 && $('compareNote').hidden && !$('skipMatches').disabled"))
    (tmp/'Disconnected').rename(share)
    q.action(dict(op='settings',folder=str(share)))
    share.rename(tmp/'Disconnected')
    js("window.pollNow()")
    until(lambda:js("return $('warning').textContent.includes('Download folder not found') && $('save').disabled"))
    (tmp/'Disconnected').rename(share)
    click('checkDestination')
    try:
        until(lambda:js("return $('checkDestination').hidden && !$('save').disabled && $('location').textContent.includes('Share')"))
    except AssertionError:
        raise AssertionError(js("return [$('checkDestination').hidden,$('location').textContent,$('saveHelp').textContent,$('results').innerText,$('compareNote').textContent]")) from None
    q.action(dict(op='settings',folder=''))
    js("window.pollNow()")
    until(lambda:js("return !$('location').textContent.includes('Share') && !$('save').disabled"))
    click('videos')
    assert js("return $('save').textContent==='Download 1 ready' && $('results').lastChild.querySelector('.match').textContent.includes('Archive')")
    clickNode('#results article:first-child input')
    assert js("return $('results').firstChild.querySelector('.match').textContent.includes('Archive') && $('save').textContent==='Download 1'")
    click('settings')
    click('refreshFolders')
    until(lambda:js("return $('folderState').textContent.startsWith('Last check')"))
    click('videos')
    assert js("return $('results').firstChild.querySelector('input').checked && getComputedStyle($('results').firstChild.querySelector('.match')).color==='rgb(255, 229, 168)'")
    clickNode('#results article:last-child input')
    assert js("return $('save').textContent==='Download 1 ready' && $('results').lastChild.querySelector('.match').textContent.includes('Archive')")
    # Needs attention moves actionable cards ahead of the hidden selections.
    js("window.folderMatch=$('results').lastChild")
    click('filterExceptions')
    assert js("""return $('results').querySelectorAll('article:not([hidden])').length===1 &&
        $('results').querySelector('article:not([hidden])')===window.folderMatch""")
    click('skipMatches')
    assert js("return $('save').textContent==='Download 1' && !window.folderMatch.querySelector('input').checked")
    click('undoMatches')
    assert js("return $('save').textContent==='Download 1 ready'")
    clickNode('#results article:not([hidden]) .folderOverride')
    until(lambda:js("return $('save').textContent==='Download 2' && !$('save').disabled"))
    click('save')
    try:
        until(lambda:len(q.waiting)==2)
    except AssertionError:
        raise AssertionError(js("return [$('note').textContent,$('reviewDraftStatus').textContent,$('saveHelp').textContent]")) from None
    click('work')
    until(lambda:js("return !$('jumpRecent').hidden"))
    one_line(['pause','jumpRecent'])
    assert js("return $('queueMaintenance').contains($('clear')) && !$('queueMaintenance').matches(':popover-open')")
    web.queue=pocket.Queue(directory/'library',prefs=prefs)
    assert web.queue.config['compareOptions']=={str(archive):dict(subfolders=True)}
    js("window.pollNow()")
    until(lambda:js("return $('pendingItems').children.length===2"))
    assert js("return $('pendingItems').textContent.includes('Downloads · 720p') && $('queueState').textContent.includes('2 to review')")
    assert not web.queue.waiting and not web.queue.active
    request('/url',{'url':url+'/web/empty#idle'})
    until(lambda:js("return document.title==='Empty page' && typeof window.openPocket==='function'"))
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected')"))
    assert js("""const before=window.statusCalls;
        Object.defineProperty(document,'hidden',{value:true,configurable:true});
        for(let i=0;i<75;i++) window.pollNow();
        delete document.hidden;
        return window.statusCalls===before""")
    # A late scan cannot revive an advisory for a folder the user just removed.
    click('settings')
    assert js("return !window.scans && !$('refreshFolders').disabled")
    web.queue=pocket.Queue(directory/'library',prefs=prefs)
    js("""const send=window.GM_xmlhttpRequest;
        window.GM_xmlhttpRequest=opts=>JSON.parse(opts.data).op==='compareNames'
          ?send({...opts,onload:reply=>{window.delayedScan=()=>opts.onload(reply)}}):send(opts)""")
    click('refreshFolders')
    until(lambda:js("return !!window.delayedScan"))
    assert js("return window.scans===1")
    clickNode('#comparisonList button')
    until(lambda:js("return !$('comparisonList').children.length"))
    js("window.delayedScan()")
    assert js("return !$('comparisonList').children.length && !$('folderState').textContent.includes('Last check')")
    click('videos')
    before=len(web.requests)
    click('pasteGroup')
    request('/alert/text',{'text':' '.join(url+p for p in ('/a/video/title','/a/video/two','/a/video/title#repeat'))})
    request('/alert/accept',{})
    until(lambda:js("return !$('pasteGroup').disabled && $('note').textContent.includes('1 duplicate')"))
    assert web.requests[before:]==['/a/video/title','/a/video/two']
    js("localStorage.removeItem('panelPixels')")
    web.queue=original
    print('PASS · distinct generic links, 332px panel, mixed sizes, optional matches, hidden selections and restart')

def check_quality_history(js,click,clickNode,web,request,url,tmp):
    original=web.queue
    directory=tmp/'quality-history'
    directory.mkdir()
    # The optional comparison reads dimensions from headers without decoding.
    source=directory/'quality.mp4'
    subprocess.run(['/usr/bin/ffmpeg','-nostdin','-v','error','-i',tmp/'test.mp4',
                    '-c:v','libx264','-threads','1','-preset','ultrafast',source],check=True)
    def start():
        queue=pocket.Queue(directory/'library',lambda j,path,rate:shutil.copyfile(source,path),
                           prefs=directory/'settings.json')
        queue.action(dict(op='settings',rights=True))
        queue.action(dict(op='pause',paused=True))
        return queue
    first=url+'/web/history?id=42'
    other=url+'/web/history?id=43'
    web.queue=q=start()
    def open_first():
        request('/url',{'url':first})
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected') && $('results').firstChild?.querySelector('input')"))
        start_independent_review(js,click,until)
    def queued():
        click('save')
        until(lambda:len(q.waiting)==1)
        return q.waiting[0]
    def finish(job):
        q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
        until(lambda:not q.active and not q.waiting)
    open_first()
    job=queued()
    finish(job)
    identity=job['id']
    assert q.details[identity][0]['measuredHeight']==720
    archive=tmp/'tagged'
    archive.mkdir()
    shutil.copyfile(directory/'library'/job['filename'],archive/'Renamed.mp4')
    # An independent helper has no save history. Only the embedded evidence travels.
    web.queue=pocket.Queue(tmp/'tag-review')
    web.queue.action(dict(op='settings',rights=True))
    open_first()
    # Discovery replaces the provisional card. Wait for the reviewed choice before unchecking it.
    until(lambda:js("return !$('save').disabled && $('results').querySelector('input')?.checked"))
    clickNode('#results input')
    click('settings')
    js("$('comparePath').value="+json.dumps(str(archive)))
    click('addFolder')
    until(lambda:js("return !!root.querySelector('#comparisonList input[aria-label^=\"Check embedded\"]')"))
    clickNode('#comparisonList input[aria-label^="Check embedded"]')
    until(lambda:js("return $('results').textContent.includes('1080p upgrade available')"))
    assert js("return $('results').textContent.includes('Matching embedded video and source · 720p') && !$('results').querySelector('input').checked")
    assert js("return $('results').querySelector('.candidatePath').textContent")==str(archive/'Renamed.mp4')
    assert js("return $('results').querySelector('.candidatePath').previousSibling.textContent.includes('Verified embedded video and source')")
    assert not web.queue.records and not web.queue.receipts
    print('PASS · renamed embedded 720p file suggests 1080p with manual exclusion preserved')
    web.queue=q=start()
    open_first()
    until(lambda:js("return $('results').textContent.includes('previously saved up to 720p') && !$('progressAction').hidden"))
    click('collect')
    until(lambda:js("return !$('refreshTabs').hidden && !$('progressAction').disabled && !$('progressAction').hidden"))
    assert js("return $('save').disabled && $('progressAction').textContent==='Review upgrades (1)'")
    click('progressAction')
    click('queueBulkUpgrades')
    until(lambda:len(q.waiting)==1)
    upgraded,=q.waiting
    assert upgraded['decision']['mode']=='upgrade'
    finish(upgraded)
    assert len(q.records[identity])==1 and not upgraded.get('filename') and not q.receipts
    open_first()
    click('pasteGroup')
    before=len(web.requests)
    request('/alert/text',{'text':' '.join((first,other,other+'#again',first+'&token=private'))})
    request('/alert/accept',{})
    until(lambda:js("return $('note').textContent.includes('1 duplicate')"))
    assert web.requests[before:]==['/web/history?id=43']
    assert js("return $('results').children.length===2 && $('save').textContent==='Download 1 ready'")
    assert js("return $('results').textContent.includes('Saved source 42') && $('results').textContent.includes('Saved source 43')")
    # Force a lookup for a saved ID with measured quality while neither tab is available.
    js("window.GM_getTabs=cb=>cb({})")
    click('pasteGroup')
    before=len(web.requests)
    request('/alert/text',{'text':first})
    request('/alert/accept',{})
    until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
    assert web.requests[before:]==['/web/history?id=42']
    assert js("return $('results').querySelector('input').checked")
    clickNode('#results input')
    clickNode('#results input')
    repeated=queued()
    assert repeated['decision']['mode']=='repeat'
    finish(repeated)
    assert len(q.records[identity])==2 and q.details[identity][-1]['sourcePage']==first
    click('done')
    until(lambda:js("return $('reopenSaved').href") == first)
    request('/url',{'url':other})
    click('toggle')
    until(lambda:js("return !$('save').disabled"))
    pending=queued()
    assert pending['id']!=identity and pending['info']['sourcePage']==other
    web.queue=q=start()
    request('/url',{'url':url+'/web/empty#idle'})
    click('toggle')
    click('work')
    until(lambda:js("return !$('resumeSaved').hidden && !$('resumeSaved').disabled"))
    js("window.GM_getTabs=cb=>cb({})")
    before=len(web.requests)
    click('resumeSaved')
    until(lambda:js("return !!root.querySelector('.resumeDialog .resumeRetry')"))
    assert js("return $('startSelected').disabled && !!root.querySelector('.resumeDialog .resumeForget')")
    assert web.requests[before:]==[] and not q.waiting and not q.active and not q.receipts
    assert q.pending_sources[pending['id']]['sourcePage']==other
    clickNode('.resumeDialog .resumeRetry + button')
    assert js("return !root.querySelector('.resumeDialog fieldset')") and list(q.pending)==[pending['id']]
    clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
    until(lambda:js("return !$('resumeSaved').disabled && !root.querySelector('.resumeDialog')"))
    click('resumeSaved')
    until(lambda:js("return !!root.querySelector('.resumeDialog .resumeForget')"))
    js("window.confirm=()=>false")
    clickNode('.resumeDialog .resumeForget')
    assert list(q.pending)==[pending['id']]
    js("window.confirm=()=>true")
    clickNode('.resumeDialog .resumeForget')
    until(lambda:not q.pending)
    if js("return !!root.querySelector('.resumeDialog[open]')"):
        clickNode('.resumeDialog .dialogFooter .actionRow button:first-child')
    web.queue=original
    print('PASS · restarted quality history, exact query paste and tab identities, verified upgrade refusal and individual repeat')

def check_native_linked_close(js,click,web,request,url,tmp):
    original=web.queue
    owner=request('/window',method='GET')
    owner_page=url+'/other/video/title#focused'
    web.queue=q=pocket.Queue(tmp/'native-close',lambda job,path,rate:shutil.copyfile(tmp/'test.mp4',path))
    q.action(dict(op='settings',rights=True))
    q.action(dict(op='pause',paused=True))
    previous=None
    try:
        request('/url',{'url':owner_page})
        until(lambda:js("return typeof window.openPocket==='function'"))
        previous=js("return GM_getValue('closeSaved',false)")
        js('''GM_setValue('closeSaved',true);
            document.body.insertAdjacentHTML('afterbegin',
              '<button id="openLinked">Open linked tab</button><a id="focusedLink" href="/blank">Stay here</a>');
            window.anchorClicks=0;
            document.querySelector('#focusedLink').onclick=()=>window.anchorClicks++;
            document.querySelector('#openLinked').onclick=e=>{
                if(e.isTrusted) window.linkedTab=window.open(window.linkedPage,'_blank');
            };''')
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected')"))
        for vid in ('live','leave'):
            child_page=url+'/'+vid+'/video/title'
            js("window.linkedPage="+json.dumps(child_page))
            button=js("return document.querySelector('#openLinked')")
            request('/element/'+next(iter(button.values()))+'/click',{})
            until(lambda:len(request('/window/handles',method='GET'))==2)
            child,=set(request('/window/handles',method='GET'))-{owner}
            request('/window',{'handle':child})
            until(lambda:js("return location.href === "+json.dumps(child_page)+
                            " && typeof window.openPocket==='function'"))
            click('toggle')
            until(lambda:js("return sessionStorage.getItem('registered')==='video'"))
            js('''let calls=0;
                Object.defineProperty(window,'closeCalls',{get:()=>calls,set:value=>{
                    calls=value;
                    localStorage.setItem('nativeCloseCalls',String(calls));
                    window.close();
                }});''')
            if vid=='leave':
                js('''const send=window.GM_xmlhttpRequest;
                    window.GM_xmlhttpRequest=opts=>send({...opts,onload:reply=>{
                        if(JSON.parse(opts.data).op==='tabState' && JSON.parse(reply.responseText).state==='saved'){
                            history.pushState({},'','/leave/video/title?video=98');
                            window.navigatedOnReceipt=true;
                        }
                        opts.onload(reply);
                    }});''')
            request('/window',{'handle':owner})
            js("window.testTabIds="+json.dumps([vid])+";localStorage.removeItem('nativeCloseCalls')")
            click('videos')
            if js("return !$('backToPage').hidden"):
                click('backToPage')
            start_independent_review(js,click,until)
            click('collect')
            until(lambda:js("return $('note').textContent.startsWith('Found 1 unique video') && !$('save').disabled"))
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert job['id']==vid and job['tab'],(vid,job['id'],bool(job['tab']))
            request('/window',{'handle':child})
            until(lambda:js("return window.receiptState==='waiting'"))
            assert js("return window.closeCalls===0")
            request('/window',{'handle':owner})
            js("document.querySelector('#focusedLink').focus()")
            def owner_state():
                return js('''return [location.href,document.hasFocus(),document.hidden,
                    document.activeElement?.id,window.anchorClicks,window.closeCalls]''')
            # WebDriver can return before the receiving document observes the tab switch.
            until(lambda:js("return window.linkedTab.document.hidden"))
            assert owner_state()==[owner_page,True,False,'focusedLink',0,0]
            q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
            until(lambda:job.get('filename'))
            if vid=='live':
                until(lambda:request('/window/handles',method='GET')==[owner])
                assert js("return window.linkedTab.closed && localStorage.getItem('nativeCloseCalls')==='1'")
                assert owner_state()==[owner_page,True,False,'focusedLink',0,0]
            else:
                request('/window',{'handle':child})
                until(lambda:js("return window.navigatedOnReceipt && window.receiptState==='saved'"))
                assert js("return [location.href,window.closeCalls]")==[child_page+'?video=98',0]
                request('/window',method='DELETE')
                request('/window',{'handle':owner})
                assert js("return localStorage.getItem('nativeCloseCalls')") is None
        print('PASS · native background tab closed once, owner URL and focused link retained, zero link clicks, stale receipt after navigation rejected')
    finally:
        for handle in request('/window/handles',method='GET'):
            if handle!=owner:
                request('/window',{'handle':handle})
                request('/window',method='DELETE')
        request('/window',{'handle':owner})
        if previous is not None:
            js("GM_setValue('closeSaved',"+json.dumps(previous)+");localStorage.removeItem('nativeCloseCalls'); delete window.testTabIds")
        web.queue=original


def check_history_address(js,click,clickNode,web,request,url,tmp,queue_mouse):
    original=web.queue
    owner=request('/window',method='GET')
    prefix='/web/history-address/'
    long=url+prefix+'example/'*75+'x'*(646-len(url+prefix)-75*8)
    short=url+'/web/history?id=43'
    assert len(long)==646
    state=tmp/'history-address-state'
    state.mkdir()
    web.queue=q=pocket.Queue(tmp/'history-address',lambda job,path,rate:shutil.copyfile(tmp/'test.mp4',path),
                             prefs=state/'settings.json')
    q.action(dict(op='settings',rights=True,dock='left'))
    q.action(dict(op='pause',paused=True))
    previous=None
    try:
        for address in (long,short):
            request('/url',{'url':address})
            until(lambda:js("return typeof window.openPocket==='function'"))
            if previous is None:
                previous=js("return GM_getValue('panelPixels',{})")
            js("GM_setValue('panelPixels',{pinned:332})")
            click('toggle')
            until(lambda:js("return !$('save').disabled"))
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
            # The file is published before its history entry is recorded.
            until(lambda:job.get('filename') and q.details.get(job['id']))
            assert q.details[job['id']][-1]['sourcePage']==address
        until(lambda:js("return $('done').textContent==='Completed (2)'"))
        click('done')
        until(lambda:js("return $('sourceList').options.length===2"))
        assert set(map(tuple,js("return [...$('sourceList').options].map(o=>[o.label,o.value])")))=={
            (long,long),(short,short)}
        def select(address):
            clickNode('#sourceList option[value='+json.dumps(address)+']')
            assert js("return [$('sourceList').value,$('reopenSaved').href]")==[address,address]
        def layout():
            sizes=js('''const panel=root.querySelector('section'), queue=$('queue'), list=$('sourceList');
                const p=panel.getBoundingClientRect(), q=queue.getBoundingClientRect(), s=list.getBoundingClientRect();
                return {panel:p.width,left:p.left,right:p.right,vw:innerWidth,top:p.top,bottom:p.bottom,vh:innerHeight,
                    selector:s.width,selectorLeft:s.left,selectorRight:s.right,
                    viewportLeft:q.left,viewportRight:q.left+queue.clientWidth,
                    overflow:[panel,queue].map(n=>n.scrollWidth-n.clientWidth)};''')
            assert sizes['panel']==332 and 0<=sizes['left']<sizes['right']<=sizes['vw'],sizes
            assert 0<=sizes['top']<sizes['bottom']<=sizes['vh'],sizes
            assert sizes['viewportLeft']<=sizes['selectorLeft']<sizes['selectorRight']<=sizes['viewportRight'],sizes
            assert max(sizes['overflow'])<=1,sizes
        layout()
        js("""window.copiedPages=[];
              Object.defineProperty(navigator,'clipboard',{configurable:true,
                value:{writeText:async text=>window.copiedPages.push(text)}})""")
        for address in (short,long):
            select(address)
            queue_mouse('#reopenSaved')
            assert js("return $('rowMenu').textContent")=='Copy URL'
            clickNode('#rowMenu button')
            until(lambda:js("return !$('rowMenu').matches(':popover-open')"))
        assert js("return window.copiedPages")==[short,long]
        assert request('/window/handles',method='GET')==[owner]
        reopen=js("return $('reopenSaved')")
        request('/element/'+next(iter(reopen.values()))+'/value',{'text':'\ue004'})
        assert js("return root.activeElement===$('sourceAddress').querySelector('summary')")
        def key_return():
            request('/actions',{'actions':[{'type':'key','id':'history-keys','actions':[
                {'type':'keyDown','value':'\ue007'},{'type':'keyUp','value':'\ue007'}]}]})
        def revealed(address):
            assert js('''const n=$('fullSourceAddress');
                return [$('sourceAddress').open,n.checkVisibility(),n.textContent]''')==[True,True,address]
            layout()
        assert js("return !$('sourceAddress').open")
        key_return()
        revealed(long)
        key_return()
        assert js("return !$('sourceAddress').open")
        clickNode('#sourceAddress summary')
        revealed(long)
        select(short)
        revealed(short)
        select(long)
        revealed(long)
        click('reopenSaved')
        until(lambda:len(request('/window/handles',method='GET'))==2)
        child,=set(request('/window/handles',method='GET'))-{owner}
        request('/window',{'handle':child})
        until(lambda:request('/url',method='GET')==long)
        print('PASS · 646-character saved URL fits at 332 px, reveals by keyboard and pointer, copies the selected page and reopens exactly')
    finally:
        for handle in request('/window/handles',method='GET'):
            if handle!=owner:
                request('/window',{'handle':handle})
                request('/window',method='DELETE')
        request('/window',{'handle':owner})
        if previous is not None:
            js("GM_setValue('panelPixels',"+json.dumps(previous)+")")
        web.queue=original


def check_video_queue(js,click,clickNode,web,request,url,tmp,capture):
    original=web.queue
    release=threading.Event()
    def direct(job,path,rate):
        job.update(state='Downloading',total=3145728,received=1048576,redirects=2,redirectHostChanged=True)
        if not release.wait(20):
            raise AssertionError('Transfer not released')
        shutil.copyfile(tmp/'test.mp4',path)
    web.queue=q=pocket.Queue(tmp/'video-queue',direct)
    q.action(dict(op='settings',rights=True))
    q.action(dict(op='pause',paused=True))
    def open_page(sig):
        request('/url',{'url':url+'/web/links'})
        js("""const sig="""+json.dumps(sig)+""";
            GM_setValue("qualityPicker",true);
            document.body.innerHTML='<video preload="none">'+
              '<source type="video/mp4" title="720p" data-size-bytes="1572864" src="https://media.example.org/'+sig+'/high.mp4/?key='+sig+'">'+
              '<source type="video/mp4" title="480p" data-file-size="2 MiB" src="https://media.example.org/'+sig+'/low.mp4/?key='+sig+'"></video>'+
              '<script type="application/ld+json">{"@type":"VideoObject","contentUrl":"https://media.example.org/'+sig+'/low.mp4"}</script>'""")
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected') && $('results').children.length"))
    q.action(dict(op='submit',approved=True,rows=[row('prior'+str(i)) for i in range(16)]))
    open_page('one')
    assert js("return $('results').children.length===1"), 'One player split into a second metadata row'
    assert js("return root.querySelector('#results .videoStatus').textContent.includes('1.5 MiB')")
    clickNode('.quality option[value="480"]')
    assert js("return root.querySelector('#results .videoStatus').textContent.includes('2.0 MiB')")
    clickNode('.quality option:first-child')
    click('save')
    until(lambda:len(q.waiting)==17)
    job=q.waiting[-1]
    assert job['url'].endswith('/one/high.mp4/?key=one')
    assert job['id']=='web'+hashlib.sha256((url+'/web/links\n').encode()).hexdigest()[:61]
    q.action(dict(op='submit',approved=True,rows=[row('later')]))
    until(lambda:js("return $('work').textContent==='Queue (18)'"))
    click('videos')
    assert js("""return !$('viewQueued').hidden && $('save').hidden && $('viewQueued').textContent.includes('Queued') &&
        $('viewQueued').textContent.includes('17 of 18') && $('viewQueued').textContent.includes('View in Queue')""")
    capture('queued-video')
    # A new tab has no local submission record. The latest job belongs to someone else.
    open_page('two')
    until(lambda:js("return !$('viewQueued').hidden && $('save').hidden"))
    click('viewQueued')
    assert js("""const match=root.querySelector('#entries [aria-current=true]');
        return !$('queue').hidden && $('jobs').scrollTop>100 && match && !match.classList.contains('recent') &&
          match.getBoundingClientRect().bottom<=$('jobs').getBoundingClientRect().bottom+1 && match.dataset.ticket""")==job['ticket']
    assert len(q.waiting)==18 and q.waiting[-2] is job and not q.active
    capture('queued-match')
    click('videos')
    q.action(dict(op='next',id=job['id'],ticket=job['ticket']))
    until(lambda:js("return $('viewQueued').textContent.includes('1 of 18')"))
    q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
    until(lambda:js("return $('viewQueued').textContent.includes('1.0 MiB / 3.0 MiB')"))
    click('viewQueued')
    assert js("""return $('jobs').scrollTop===0 && !$('entries').textContent.includes('Direct redirects') &&
        $('entries').firstChild.getAttribute('aria-current')==='true'""")
    click('videos')
    release.set()
    until(lambda:js("return $('viewQueued').hidden && root.querySelector('.prior') && $('save').disabled"))
    open_page('three')
    assert js("return $('save').disabled && !!root.querySelector('.saved .prior') && !root.querySelector('#results input').checked")
    assert len(q.records)==1
    # A previous build used a fingerprint of the complete temporary URL.
    # A known exact address still matches. An expired one cannot be guessed.
    q.action(dict(op='clearHistory',period='all'))
    exact=url+'/web/links\nhttps://media.example.org/three/high.mp4/?key=three'
    with q.guard:
        q.records['web'+hashlib.sha256(exact.encode()).hexdigest()[:61]]=[0]
    open_page('three')
    assert js("return !!root.querySelector('.saved .prior') && $('save').disabled")
    start_independent_review(js,click,until)
    click('collect')
    until(lambda:js("return !$('refreshTabs').hidden"))
    assert js("return !!root.querySelector('.saved .prior') && $('save').disabled")
    open_page('three')
    js("""document.querySelector('script[type="application/ld+json"]').remove();
        const high=document.querySelector('source');
        high.setAttribute('src','https://media.example.org/four/replacement.mp4/?key=four');
        high.setAttribute('data-size-bytes','12 Mb')""")
    click('redetect')
    until(lambda:js("return $('results').textContent.includes('replacement.mp4')"))
    assert js("return !$('save').disabled && !root.querySelector('.saved')")
    assert js("return !root.querySelector('#results .videoStatus').textContent.includes('Listed size')")
    open_page('four')
    # The first card can render before the asynchronous history lookup finishes.
    until(lambda:js("return !root.querySelector('.saved') && !$('save').disabled"))
    open_page('three')
    js("""document.querySelector('script[type="application/ld+json"]').textContent=
        '{"@type":"VideoObject","contentUrl":"https://different.example.org/three/low.mp4","contentSize":"3 MiB"}'""")
    click('redetect')
    until(lambda:js("return $('results').children.length===2 && $('results').textContent.includes('3.0 MiB')"))
    js("""document.querySelector('source').setAttribute('data-size-bytes','-5');
        document.querySelector('video').insertAdjacentHTML('afterend','<video preload="none" src="https://different.example.org/other-720p.mp4"></video>');
        document.querySelector('script[type="application/ld+json"]').textContent=
        '{"@type":"VideoObject","contentUrl":"https://media.example.org/three/low.mp4","contentSize":"12 bananas"}'""")
    click('redetect')
    until(lambda:js("""return $('results').children.length===3 &&
        [...root.querySelectorAll('#results .videoStatus')].every(n=>!n.textContent.includes('MiB'))"""))
    js("localStorage.removeItem('qualityPicker')")
    request('/url',{'url':url+'/blank'})
    js("sessionStorage.removeItem('registered')")
    web.queue=original
    print('PASS · queued video, exact ticket, source sizes, active bytes and reopened history across signed file changes')

def check_domain_dismissal(js,click,request,url,first,remote):
    pref=js("return localStorage.stickyPanel")
    assert js("return $('dismissDomain')?.textContent==='Hide on example.org'"),'Missing hostname action'
    js("localStorage.removeItem('hiddenUnregistered');$('dismissDomain').click()")
    assert js("return !!root && !GM_getValue('dismissedHost:example.org',false)")
    click('dismiss')
    click('dismissDomain')
    assert js("return !root && sessionStorage.registered==='empty' && localStorage.stickyPanel")==pref
    # Check the background tab before switching to it can trigger a visibility refresh.
    until(lambda:js("return localStorage.hiddenUnregistered==='yes'"))
    request('/window',{'handle':remote})
    until(lambda:js("return !root && sessionStorage.registered==='empty'"))
    request('/url',{'url':url+'/live/video/title'})
    assert js("return !root && !window.helperCalls && !window.cardsBuilt && !window.divsBuilt && !!window.openPocket")
    request('/refresh',{})
    assert js("return !root && !window.helperCalls && !window.divsBuilt && !!window.openPocket")
    request('/window',{'handle':first})
    request('/url',{'url':url+'/web/players'})
    until(lambda:js("return root && !$('reviewPanel').hidden && $('dismissDomain').textContent==='Hide on docs.example.org'"))
    click('settings')
    request('/window',{'handle':remote})
    assert js("return !root && !window.helperCalls")
    click('toggle')
    until(lambda:js("return root && $('dismissDomain').textContent==='Allow auto-open on example.org'"))
    click('videos')
    assert js("return GM_getValue('dismissedHost:example.org') && localStorage.stickyPanel")==pref
    js("history.pushState(null,'','/other/video/title')")
    until(lambda:js("return !root && sessionStorage.registered==='empty'"))
    request('/window',{'handle':first})
    request('/url',{'url':url+'/other/video/title'})
    assert js("return !root && !window.helperCalls")
    request('/window',{'handle':remote})
    click('toggle')
    until(lambda:js("return root && !$('dismissDomain').hidden"))
    click('settings')
    click('sticky')
    assert js("return !GM_getValue('stickyPanel') && !$('dismissDomain').hidden")
    click('sticky')
    assert js("return GM_getValue('stickyPanel').open && GM_getValue('dismissedHost:example.org')")
    click('dismiss')
    click('dismissDomain')
    until(lambda:js("return $('dismissDomain').textContent==='Hide on example.org'"))
    assert js("return !$('dismissActions').matches(':popover-open')")
    assert js("return GM_getValue('dismissedHost:example.org')===false")
    request('/window',{'handle':first})
    until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
    request('/refresh',{})
    until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
    click('work')
    print('PASS · persistent exact-host dismissal, inactive tabs, menu exception, navigation and restore')

def check_queued_hls(js,click,clickNode,queue,net,request,url,capture):
    original=net.files.copy()
    start=len(net.requests)
    playlist='https://cdn.example.org/high.m3u8'
    part='https://parts.example.org/one.ts?private=1'
    alternate='https://cdn.example.org/middle.m3u8'
    net.files[playlist]=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+part.encode()+b'\n#EXT-X-ENDLIST\n'
    net.files[part]=lambda:Response(b'private',404)
    request('/url',{'url':url+'/web/streams'})
    js("""Object.defineProperty(document.querySelector('video'),'currentSrc',{value:'blob:example'});
        window.timingReads=0;
        performance.getEntriesByType=()=>{
          window.timingReads++;
          return [{name:'https://cdn.example.org/from-player.m3u8?private=1',initiatorType:'fetch',startTime:1}];
        }""")
    click('toggle')
    until(lambda:js("return $('selectHls').checked && !$('save').disabled"))
    assert js("""const list=$('results');
        return list.children.length===2 && list.firstElementChild===$('hls') &&
          [...list.children].every(row=>row.matches('article') && row.querySelector('.item input') &&
            row.querySelector('.preview') && row.querySelector('.metadata')) &&
          list.lastElementChild.textContent.includes('Direct file') &&
          $('count').textContent==='1 selected' && $('pick').hidden &&
          !$('directHeading') && !$('downloadHls') && !$('reviewSelection').hidden""")
    capture('combined')
    clickNode('#results article:last-child .item input')
    assert js("return !$('selectHls').checked && $('save').textContent==='Download 1 direct file'")
    click('selectHls')
    assert js("""return !$('results').lastElementChild.querySelector('.item input').checked &&
        $('count').textContent==='1 selected' && $('results').children.length===2 && $('save').textContent==='Download 1080p HLS'""")
    click('settings')
    click('debug')
    click('videos')
    click('save')
    click('work')
    path=queue.debug_path
    def entries():
        return [json.loads(line) for line in path.read_text().splitlines()]
    def run_waiting():
        until(lambda:len(queue.waiting)==1)
        job,=queue.waiting
        queue.action(dict(op='now',id=job['id'],ticket=job['ticket']))
        until(lambda:job.get('retry'))
        return job
    first=run_waiting()
    until(lambda:js("return !!root.querySelector('#jobs .chooseStream')"))
    until(lambda:len(entries())>=3)
    failure=entries()[2]
    assert failure['event']=='transfer_hls' and failure['stage']=='video_segment'
    assert failure['attempt']==entries()[1]['attempt']==1 and failure['result']=='failed' and failure['status']==404
    assert failure['segment']==1 and failure['segmentsDone']==0 and failure['segments']==1
    assert failure['resumable'] is False
    assert failure['otherHost'] and failure['hasQuery'] and not failure['sentOrigin']
    assert js("""return $('entries').textContent.includes('Video segment 1') && $('note').textContent.includes('404')
        && !$('note').textContent.includes('close this tab') && !window.timingReads""")
    alternatives=[alternate,'https://cdn.example.org/small.m3u8','https://cdn.example.org/multi.m3u8']
    assert net.requests[start:]==[playlist,*alternatives,playlist,part],net.requests[start:]
    capture('missing-segment')
    click('jobAction')
    second=run_waiting()
    until(lambda:len(entries())>=5)
    assert [x['event'] for x in entries()]==['start','submit_hls','transfer_hls','retry_hls','transfer_hls']
    assert [x['attempt'] for x in entries()[1:]]==[1,1,2,2]
    assert first['ticket']!=second['ticket']
    assert all(text not in path.read_text() for text in ('private','example.org',first['ticket'],second['id']))
    clickNode('#jobs .chooseStream')
    until(lambda:js("return $('hlsSource').options.length===5 && $('hlsInfo').textContent.includes('404')"))
    assert js("return !$('originControl').hidden && $('selectHls').disabled && window.timingReads===1")
    assert net.requests[start:]==[playlist,*alternatives,playlist,part,playlist,part]
    clickNode('#hlsSource option[value="1"]')
    until(lambda:js("return $('selectHls').checked && !$('save').disabled && $('save').textContent==='Download 720p HLS'"))
    assert net.requests[start+8:]==[alternate] and not queue.waiting
    click('save')
    until(lambda:entries()[-1]['event']=='submit_hls')
    assert entries()[-1]['attempt']==3
    click('debugActive')
    lines=path.read_bytes()
    net.files[alternate]=lambda:Response(b'private',404)
    third=run_waiting()
    click('work')
    until(lambda:js("return $('entries').textContent.includes('Video playlist not found')"))
    assert path.read_bytes()==lines
    js("window.confirm=()=>false")
    clickNode('#jobs .remove')
    assert third['id'] in queue.failed
    js("window.confirm=()=>true")
    clickNode('#jobs .remove')
    until(lambda:not queue.failed)
    # One complete segment, then a connection failure. Clear only the
    # retained bytes and check that the failed job can still start over.
    net.files[alternate]=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\na.ts\n#EXTINF:1,\nb.ts\n#EXT-X-ENDLIST\n'
    net.files['https://cdn.example.org/a.ts']=b'abc'
    # Use a manual interruption here. HTTP 503 now automatically retries the same ticket.
    net.files['https://cdn.example.org/b.ts']=lambda:Response(b'stop',502)
    parallel=queue.config['hlsParallel']
    queue.action(dict(op='settings',hlsParallel=1))
    until(lambda:js("return $('hlsParallel').value==='1' && !root.querySelector('#entries .queueActions')"))
    click('videos')
    click('reviewHls')
    until(lambda:js("return $('selectHls').checked && !$('save').disabled"))
    click('save')
    click('work')
    failed=run_waiting()
    until(lambda:js("return root.querySelector('#jobs .queueActions button:last-child')?.textContent==='Resume'"))
    assert js("""const bar=root.querySelector('#jobs [role="progressbar"]');
        return bar.getAttribute('aria-valuenow')==='50' && bar.firstChild.style.width==='50%'""")
    click('settings')
    assert js("return $('partialSize').textContent.includes('3 B') && !$('clearPartials').disabled")
    js("window.confirm=()=>false")
    click('clearPartials')
    assert 'partial' in failed
    js("window.confirm=()=>true")
    click('clearPartials')
    until(lambda:js("return $('clearPartials').disabled"))
    assert 'partial' not in failed and failed['id'] in queue.failed
    click('work')
    assert js("return $('entries').textContent.includes('Restart')")
    assert js("return $('clear').textContent==='Clear failed attempts (1)' && !$('clear').hidden && $('cancelQueue').hidden")
    # With a saved choice, clearing an attempt and cancelling the queue have different effects.
    with queue.guard:
        queue.replace_pending({'missing':1080})
    until(lambda:js("return !$('pendingLine').hidden"))
    assert js("""return !$('clear').hidden && !$('cancelQueue').hidden &&
        !$('clearHelp').hidden && $('clearHelp').textContent.includes('saved choices')""")
    click('listButton')
    click('clear')
    until(lambda:not queue.failed)
    assert queue.pending=={'missing':1080}
    until(lambda:js("return $('clear').hidden && $('cancelQueue').hidden && !$('pendingLine').hidden"))
    click('pendingSummary')
    click('clearPending')
    until(lambda:not queue.pending)
    queue.action(dict(op='settings',hlsParallel=parallel))
    until(lambda:js("return $('hlsParallel').value==="+json.dumps(str(parallel))))
    # A new recording may observe an unrelated result in the shared Queue.
    # Only record the ticket that this document submitted while recording.
    net.files[alternate]=TRACK
    click('settings')
    click('debug')
    click('videos')
    click('reviewHls')
    until(lambda:js("return $('selectHls').checked && !$('save').disabled"))
    click('save')
    until(lambda:entries()[-1]['event']=='submit_hls')
    with queue.guard:
        saved=queue.waiting.popleft()
        saved.update(filename='private.mp4',savedAt=1,hlsCodec='hevc',segmentsDone=1)
        queue.finish(saved,'Saved')
        unrelated=dict(queue.history[0],ticket='b'*16,height=480,hlsCodec='vp9')
        queue.history.appendleft(unrelated)
    until(lambda:entries()[-1]['event']=='transfer_hls')
    outcomes=[r for r in entries() if r['event']=='transfer_hls']
    assert len(outcomes)==3 and outcomes[-1]['result']=='saved' and outcomes[-1]['attempt']==1
    assert outcomes[-1]['measuredHeight']==720 and outcomes[-1]['codec']=='hevc'
    assert 'private' not in path.read_text() and 'vp9' not in path.read_text()
    queue.action(dict(op='clearCompleted',tickets=[saved['ticket'],unrelated['ticket']]))
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())
    net.files=original
    del net.requests[start:]
    print('PASS · unified rows, post-queue 404, redacted attempts, explicit alternative and recording stopped')

def check_gone_links(js,click,clickNode,web,net,request,url,tmp):
    original,files,start=web.queue,net.files.copy(),len(net.requests)
    folder=tmp/'gone'
    folder.mkdir()
    web.queue=q=pocket.Queue(folder/'library',debug_path=folder/'report.log')
    q.action(dict(op='settings',rights=True,hlsParallel=1))
    q.action(dict(op='pause',paused=True))
    base='https://cdn.example.org/'
    master=base+'high.m3u8'
    other=base+'middle.m3u8'
    piece=base+'part.ts?private=1'
    track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\npart.ts?private=1\n#EXT-X-ENDLIST\n'
    net.files.update({master:track,other:track,piece:lambda:Response(b'gone',410)})
    net.origin=lambda u:'https://watch.example.org' if u==piece and piece in net.requests[start:] else None
    request('/url',{'url':url+'/web/streams'})
    click('toggle')
    until(lambda:js("return $('selectHls').checked"))
    click('settings')
    assert js("return $('retryHls').checked && $('retryHls').parentElement.textContent.includes('410')")
    click('debug')
    click('videos')
    def fail():
        click('save')
        until(lambda:len(q.waiting)==1)
        job,=q.waiting
        q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
        click('work')
        until(lambda:js("return $('entries').textContent.includes('410')"))
    fail()
    assert js("""return $('entries').textContent.includes('Video segment 1') &&
        $('entries').textContent.includes('Retried with the site name') &&
        root.querySelector('#jobs .chooseStream').textContent==='Recheck in Videos'""")
    clickNode('#jobs .chooseStream')
    until(lambda:js("return $('hlsInfo').textContent.includes('410') && !$('selectHls').disabled"))
    assert js("return $('save').disabled && !$('selectHls').checked")
    clickNode('#hlsSource option[value="1"]')
    until(lambda:js("return $('hlsInfo').textContent.includes('410') && !$('selectHls').disabled"))
    assert js("return $('save').disabled")
    click('selectHls')
    assert js("return !$('save').disabled")
    click('selectHls')
    net.files[other]=track.replace(b'private=1',b'private=2')
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled && !$('hlsInfo').textContent.includes('410')"))
    assert net.requests[start:]==[master,other,base+'small.m3u8',base+'multi.m3u8',master,piece,piece,master,other,other] and not q.waiting
    net.origin=None
    def moved():
        reply=Response(b'',302)
        reply.headers=Message()
        reply.headers['Location']='https://other.example.org/movie.mp4?private=1'
        return reply
    net.files[base+'direct-480p.mp4']=moved
    net.files['https://other.example.org/movie.mp4?private=1']=lambda:Response(b'gone',410)
    clickNode('#results article:not(#hls) input')
    fail()
    until(lambda:js("return $('entries').textContent.includes('Direct file link is gone')"))
    def report():
        return [json.loads(line) for line in q.debug_path.read_text().splitlines()]
    until(lambda:any(x['event']=='transfer_direct' and x.get('status')==410 for x in report()))
    assert any(x.get('gone') for x in report())
    assert any(x.get('retried410') and x.get('sentOrigin') and x['event']=='transfer_hls' for x in report())
    assert any(x.get('redirects')==1 and x.get('redirectHostChanged') and x['event']=='transfer_direct' for x in report())
    assert all(t not in q.debug_path.read_text() for t in ('example.org','private=','part.ts'))
    clickNode('#jobs .chooseStream')
    until(lambda:js("return $('results').textContent.includes('410')"))
    assert js("return !$('reviewPanel').hidden && !root.querySelector('#results article:not(#hls) input').checked")
    clickNode('#results article:not(#hls) input')
    assert js("return !$('save').disabled")
    assert not q.waiting and net.requests.count(piece)==2
    click('settings')
    click('retryHls')
    request('/url',{'url':url+'/web/streams'})
    click('toggle')
    until(lambda:js("return $('selectHls').checked && !$('save').disabled && $('save').textContent==='Download 720p HLS'"))
    clickNode('#hlsSource option[value="0"]')
    until(lambda:js("return !$('selectHls').disabled && $('hlsInfo').textContent.includes('410')"))
    click('selectHls')
    fail()
    until(lambda:net.requests.count(piece)==3 and not q.active and not q.waiting)
    assert not any(job.get('retried410') for job in q.failed.values())
    click('settings')
    click('retryHls')
    web.queue,net.files=original,files
    del net.requests[start:]
    print('PASS · 410 review, repeated segment warning, renewed addresses and direct failure details')

def check_stream_history(js,click,clickNode,web,net,request,url,tmp):
    original,files,start=web.queue,net.files.copy(),len(net.requests)
    directory=tmp/'history-check'
    directory.mkdir()
    def helper():
        def direct(job,path,rate):
            shutil.copyfile(tmp/'test.mp4',path)
        queue=pocket.Queue(directory/'library',direct,prefs=directory/'settings.json',debug_path=directory/'events.log')
        queue.action(dict(op='settings',rights=True))
        queue.action(dict(op='pause',paused=True))
        return queue
    web.queue=queue=helper()
    cdn='https://cdn.example.org/'
    segment=subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
        'color=blue:s=1920x1080:r=12:d=1','-f','lavfi','-i','sine=duration=1,afade=t=out:st=0.75:d=0.1','-c:v','libx264',
        '-threads:v','2','-preset','ultrafast','-bf','0','-c:a','aac','-f','mpegts','-'])
    net.files[cdn+'part.ts']=segment
    track=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\npart.ts\n#EXT-X-ENDLIST\n'
    for sig in ('a','b'):
        net.files[cdn+'high.m3u8?sig='+sig]=track
        net.files[cdn+'list.m3u8?sig='+sig]=(
            b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1920x1080\nhigh.m3u8?sig='+sig.encode()+b'\n')
    def open_page(kind,sig='a',page=None):
        request('/url',{'url':url+'/web/streams'})
        js("""const [kind,sig,page]="""+json.dumps([kind,sig,page or kind])+""";
            history.replaceState(null,'','?video='+(page==='direct'?'42':page));
            const script=document.querySelector('script[type="application/json"]');
            const link=document.querySelector('a');
            if(kind==='list' || kind==='old'){
              link.remove();
              document.head.insertAdjacentHTML('beforeend','<meta property="og:video" content="https://cdn.example.org/file-720p.mp4">');
              document.body.append(document.createElement('video'));
              script.textContent=script.textContent.replace('high.m3u8','high.m3u8?sig='+sig);
            }else{
              script.remove();
              if(kind==='playback'){
                window.resources=[];
                window.timingReads=0;
                performance.getEntriesByType=()=>{window.timingReads++;return window.resources};
                window.play=()=>{
                  window.resources=['list.m3u8?sig='+sig,'high.m3u8?sig='+sig,'extra.m3u8','list.m3u8?sig='+sig]
                    .map(name=>({name:'https://cdn.example.org/'+name,initiatorType:'fetch',startTime:performance.now()}));
                  // Give only the master an explicit media initiator, after the unrelated fetches.
                  window.resources.at(-1).initiatorType='video';
                  Object.defineProperty(document.querySelector('video'),'paused',{value:false});
                  document.querySelector('video').dispatchEvent(new Event('playing'));
                };
                if(sig==='b') window.play();
              }else if(kind==='preload'){
                const hint=document.createElement('link');
                Object.assign(hint,{media:'not all',rel:'preload',as:'fetch',href:'https://cdn.example.org/list.m3u8?sig='+sig});
                document.head.append(hint);
              }else link.href='https://cdn.example.org/file-720p.mp4';
            }
            if(kind!=='direct') Object.defineProperty(document.querySelector('video'),'currentSrc',{value:'blob:example'});
            """)
        click('toggle')
        if kind=='playback' and sig=='a':
            until(lambda:js("return window.timingReads>0"))
            assert js("return $('hls').hidden")
            click('settings')
            click('debug')
            click('videos')
            js('window.play()')
        until(lambda:js("return !$('selectHls').disabled" if kind!='direct' else
                        "return $('online').textContent.startsWith('Connected') && $('results').children.length===1"))
    def submit(approve_upgrade=False):
        if approve_upgrade:
            click('progressAction')
            click('queueBulkUpgrades')
        else:
            click('save')
        until(lambda:len(queue.waiting)==1)
        job,=queue.waiting
        assert job['tab'], 'Single player missing its tab link'
        until(lambda:js("return window.receiptState==='waiting' && $('work').textContent==='Queue (1)'"))
        assert js("return window.closeCalls===0")
        return job
    def finish(job):
        queue.action(dict(op='now',id=job['id'],ticket=job['ticket']))
        until(lambda:job.get('retry') or job.get('filename'))
        assert job.get('filename'),job['state']
        until(lambda:js("return $('work').textContent==='Queue (0)'"))
    def fingerprint(extra='',page=None):
        page=page or js("return location.href")
        return 'web'+hashlib.sha256((page+'\n'+extra).encode()).hexdigest()[:61]
    def saved():
        assert js("""return $('hls').classList.contains('saved') && !$('hlsPrior').hidden &&
            $('hlsPrior').textContent.includes('Downloaded before') &&
            !$('selectHls').checked && $('save').disabled"""), 'Missing stream history or implicit repeat'

    open_page('list')
    click('settings')
    click('closeSaved')
    click('videos')
    first=submit()
    assert first['id']==fingerprint() and first['height']==1080
    click('videos')
    js("""const tag=document.querySelector('script[type="application/json"]');
        tag.textContent=tag.textContent.replace('sig=a','sig=b');document.title='Refreshed'""")
    until(lambda:js("return $('streamName').textContent==='Refreshed'"))
    finish(first)
    until(lambda:js("return window.closeCalls===1"))
    saved()
    assert js("return root.querySelectorAll('#results .saved').length===2 && $('selectHls').disabled")
    assert net.requests[start:]==[cdn+path for path in (
        'high.m3u8?sig=a','middle.m3u8','small.m3u8','multi.m3u8','high.m3u8?sig=a','part.ts')]
    open_page('list','b')
    saved()
    clickNode('#hlsSource option[value="1"]')
    until(lambda:js("return !$('selectHls').disabled && $('hlsInfo').textContent.includes('720p')"))
    saved()
    until(lambda:js("return window.receiptState==='ended'"))
    assert js("return window.closeCalls===0"),'Reload inherited a receipt'
    click('selectHls')
    repeat=submit()
    assert repeat['id']==first['id'] and repeat['tab']!=first['tab'] and repeat['height']==720
    queue.action(dict(op='clearQueue',tickets=[repeat['ticket']]))

    open_page('preload')
    assert js("""let row;GM_getTabs(t=>row=t.one.tubePocket);
        return row && !row.token && !JSON.stringify(row).includes('m3u8')""")
    second=submit()
    assert second['id']==fingerprint('hls'), 'Unrelated file link borrowed the stream history'
    finish(second)
    until(lambda:js("return window.closeCalls===1"))
    # Display rows survive a helper restart without tab or file capabilities.
    web.queue=queue=helper()
    assert set(queue.records)=={first['id'],second['id']} and not queue.receipts
    assert [j['id'] for j in queue.history]==[second['id'],first['id']]
    assert not any(j.get('canDelete') for j in queue.history)
    assert 'sig=' not in queue.records_path.read_text()
    open_page('preload','b')
    saved()
    assert js("return root.querySelectorAll('#results .saved').length===1 && !window.closeCalls")
    click('selectHls')
    third=submit()
    # The DOM can change between an outstanding receipt request and its answer.
    js("""const send=window.GM_xmlhttpRequest;
        window.GM_xmlhttpRequest=opts=>{
          if(JSON.parse(opts.data).op!=='tabState') return send(opts);
          send({...opts,onload:reply=>{
            if(JSON.parse(reply.responseText).state==='saved'){
              document.body.insertAdjacentHTML('beforeend','<video src="https://media.example.org/other.m3u8"></video>');
            }
            opts.onload(reply);
          }});
        }""")
    finish(third)
    until(lambda:js("return $('hlsSource').options.length===2"))
    assert js("return !window.closeCalls && !$('hls').classList.contains('saved')")

    open_page('direct')
    direct=submit()
    assert not direct['hls'] and direct['id']==fingerprint()
    finish(direct)
    until(lambda:js("return window.closeCalls===1"))
    open_page('list','b',page='direct')
    until(lambda:js("return $('selectHls').checked && $('save').disabled && !$('progressAction').hidden"))
    upgrade=submit(approve_upgrade=True)
    assert upgrade['id']==direct['id'] and upgrade['decision']['mode']=='upgrade'
    assert upgrade['height']==1080 and queue.quality_history()[direct['id']]['highest']==720
    queue.action(dict(op='clearQueue',tickets=[upgrade['ticket']]))
    open_page('direct')
    assert js("return !!root.querySelector('#results .saved .prior') && $('save').disabled && !window.closeCalls")
    click('done')
    video=directory/'library'/direct['filename']
    metadata=video.with_suffix('.json')
    assert video.exists() and metadata.exists()
    js("window.confirm=msg=>{window.question=msg;return false}")
    clickNode('#entries .deleteSaved:enabled')
    assert js("return window.question.includes('JSON')") and video.exists() and metadata.exists()
    js("window.confirm=()=>true")
    clickNode('#entries .deleteSaved:enabled')
    until(lambda:direct['id'] not in queue.records)
    assert not video.exists() and not metadata.exists()
    until(lambda:js("return $('done').textContent==='Completed (3)'"))
    clickNode('#entries .remove')
    until(lambda:len(queue.history)==2)
    until(lambda:js("return $('done').textContent==='Completed (2)' && !root.querySelector('.deleteSaved:enabled')"))
    assert js("return $('entries').textContent.includes('Saved in') && $('entries').textContent.includes('previous session')")
    click('listButton')
    click('clear')
    until(lambda:not queue.history)
    assert third['id'] in queue.records and (directory/'library'/third['filename']).exists()
    def entries():
        return [json.loads(line) for line in queue.debug_path.read_text().splitlines()]
    start_play=len(net.requests)
    open_page('playback')
    assert js("return $('selectHls').checked && $('hlsSource').options.length===3")
    assert net.requests[start_play:]==[cdn+'list.m3u8?sig=a',cdn+'high.m3u8?sig=a']
    playing=submit()
    assert playing['id']==fingerprint('hls')
    finish(playing)
    until(lambda:js("return window.closeCalls===1"))
    until(lambda:any(x.get('tabLink')=='stayed_open' for x in entries()))
    events=entries()
    assert [x['trigger'] for x in events if x['event'].startswith('check_')]==['automatic','automatic']
    assert [x['tabLink'] for x in events if x['event']=='tab_close']==['requested','stayed_open']
    assert any(x['event']=='submit_hls' and x['tabLink']=='linked' and x['playbackSources']==3 for x in events)
    assert all(s not in queue.debug_path.read_text() for s in ('example.org','sig=',playing['id'],playing['ticket']))
    open_page('playback','b')
    saved()
    assert js("return !window.closeCalls")
    print('PASS · automatic playback discovery before and after opening, selected master, receipt and closure diagnostics')
    click('settings')
    click('closeSaved')
    # An earlier build stored the full playlist fingerprint. Only an exact match is recoverable.
    legacy=fingerprint('hls\n'+cdn+'high.m3u8?sig=a',url+'/web/streams?video=old')
    with queue.guard:
        queue.records[legacy]=[0]
    open_page('old')
    saved()
    open_page('old','b')
    assert js("return $('selectHls').checked && !$('save').disabled")
    assert not queue.waiting
    queue.debug_path=directory/'direct.log'
    check_file_versions(js,click,clickNode,queue,request,url)
    web.queue,net.files=original,files
    del net.requests[start:]
    print('PASS · verified HLS tab closure, signed links, repeated qualities, restart history, separate players and direct files')

def check_file_versions(js,click,clickNode,queue,request,url):
    request('/url',{'url':url+'/web/streams'})
    js("""document.querySelector('script[type="application/json"]').remove();
        document.querySelector('a').remove();
        for(const version of ['480p','720p-av1','720p']){
          const link=document.createElement('a');
          link.href='https://media.example.org/download/123456-'+version+'.mp4?private=1';
          link.textContent='Download';
          document.body.append(link);
        }
        const data=document.createElement('script');
        data.type='application/ld+json';
        data.textContent=JSON.stringify({'@type':'VideoObject',height:720,contentUrl:'https://cdn.example.org/file.mp4'});
        document.body.append(data)""")
    click('toggle')
    until(lambda:js("return !$('save').disabled"))
    assert js("""const rows=$('results').children, menu=rows[0]?.querySelector('select');
        return rows.length===1 && $('count').textContent==='1 selected' &&
          menu?.options.length===4 && menu.options[1].text.includes('AV1') &&
          menu.options[2].text.includes('JSON-LD') && menu.options[3].text.includes('480p')""")
    click('settings')
    click('debug')
    click('videos')
    clickNode('#results select option:nth-child(2)')
    assert js("return $('results').textContent.includes('720p-av1.mp4')")
    click('settings')
    click('qualityPicker')
    click('videos')
    assert js("return !$('results').querySelector('select') && $('results').textContent.includes('123456-720p.mp4')")
    click('settings')
    click('qualityPicker')
    click('videos')
    assert js("return $('results').textContent.includes('720p-av1.mp4')")
    js("window.av1=document.querySelector('a[href*=av1]');window.av1.remove()")
    click('redetect')
    until(lambda:js("return $('save').disabled && $('results').textContent.includes('unavailable')"))
    js("document.body.append(window.av1)")
    click('redetect')
    until(lambda:js("return !$('save').disabled"))
    click('save')
    until(lambda:len(queue.waiting)==1)
    job,=queue.waiting
    assert job['url'].endswith('720p-av1.mp4?private=1')
    queue.action(dict(op='now',id=job['id'],ticket=job['ticket']))
    def entries():
        return [json.loads(line) for line in queue.debug_path.read_text().splitlines()]
    until(lambda:entries()[-1]['event']=='transfer_direct')
    events=entries()
    first=events[0]
    assert first['directRows']==1 and first['directFiles']==4 and first['players']==1
    assert [(x['row'],x['via'],x['height'],x['codec'],x['selected']) for x in first['directChoices']]==[
        (1,'Link',720,None,True),(1,'Link',720,'av1',False),(1,'JSON-LD',720,None,False),(1,'Link',480,None,False)]
    assert events[1]['event']=='select_direct' and events[1]['directChoices'][1]['selected']
    assert events[-2]['event']=='submit_direct' and events[-2]['tabLink']=='off'
    assert events[-1]['result']=='saved' and events[-1]['attempt']==events[-2]['attempt']
    assert all(s not in queue.debug_path.read_text() for s in ('example.org','123456-','private=',job['ticket']))
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    queue.action(dict(op='clearCompleted',tickets=[job['ticket']]))
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not queue.debug_path.exists())
    click('videos')
    js("""document.querySelector('script[type="application/ld+json"]').remove();
        document.body.insertAdjacentHTML('beforeend','<a href="https://media.example.org/download/234567-720p.mp4">Other</a>')""")
    click('redetect')
    until(lambda:js("return $('results').children.length===2"))
    js("""document.querySelectorAll('a').forEach(a=>a.remove());
        const player=document.querySelector('video');
        player.preload='none';
        player.innerHTML='<source data-src="https://media.example.org/a-720p.mp4"><source data-src="https://media.example.org/a-720p.webm">'""")
    click('redetect')
    until(lambda:js("return $('results').children.length===1 && $('results').querySelector('select')?.options.length===2"))
    clickNode('#results select option:nth-child(2)')
    if not js("return $('results').querySelector('input').checked"):
        clickNode('#results input')
    assert js("return !$('save').disabled && $('results').textContent.includes('a-720p.webm')")
    click('save')
    until(lambda:len(queue.waiting)==1)
    choice,=queue.waiting
    assert choice['url']=='https://media.example.org/a-720p.webm'
    queue.action(dict(op='clearQueue',tickets=[choice['ticket']]))
    print('PASS · grouped file versions, exact codec selection, stale choice, independent clip and direct diagnostics')

def check_best_quality(js,click,clickNode,web,net,request,url,tmp, paired=False):
    old,files,start=web.queue,net.files.copy(),len(net.requests)
    now=[0]
    root=tmp/('best-paired' if paired else 'best')
    root.mkdir()
    web.queue=q=pocket.Queue(root/'library',prefs=root/'settings.json',clock=lambda:now[0])
    q.action(dict(op='settings',rights=True))
    q.action(dict(op='pause',paused=True))
    base='https://media.example.org/'
    first,later,video,audio=[base+name+'.m3u8' for name in ('first','later','video','main')]
    net.files[first]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=1280x720\nfirst-video.m3u8\n'
    net.files[later]=b'''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Other",AUTOSELECT=YES,LANGUAGE="en",URI="other.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Main",DEFAULT=YES,URI="main.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=2,RESOLUTION=1920x1080,AUDIO="a"
video.m3u8
'''
    net.files[video]=net.files[audio]=net.files[base+'other.m3u8']=net.files[base+'first-video.m3u8']=TRACK
    def visit(names,setup='',ready=True):
        request('/url',{'url':url+('/web/paired-selection' if paired else '/web/discovery')})
        js("""document.documentElement.lang="en-US";
           document.querySelector("video").dataset.sources=JSON.stringify("""+json.dumps([
           dict(src=base+n,type='hls' if n.endswith('m3u8') else 'mp4') for n in names])+""");
           """+setup)
        began=time.monotonic()
        click('toggle')
        if ready:
            until(lambda:js("return !$('save').disabled"))
        return time.monotonic()-began
    elapsed=visit(['first.m3u8','later.m3u8'])
    assert js("return $('save').textContent")=='Download 1080p HLS',js("return $('save').textContent")
    assert js("return $('hlsSource').selectedIndex===1 && $('hlsInfo').textContent.includes('Main audio')")
    assert net.requests[start:]==[first,base+'first-video.m3u8',later,video,audio]
    print('Best 1080p and Main ready in',round(elapsed,2),'seconds, 5 requests')
    original=net.files[later]
    now[0]+=601
    net.files[later]=original.replace(b'DEFAULT=YES',b'DEFAULT=NO')
    # A late player update can land between the replacement and the first UI read.
    # Observe its completion through a menu label that changes no source.
    js("""window.reviewNotes=[];
        new MutationObserver(()=>{
            const message=$('note').textContent;
            reviewNotes.push(message);
            if(message.includes('replacement')){
                const label=document.createElement('button');
                label.dataset.quality='1440p';
                document.body.append(label);
            }
        }).observe($('note'),{childList:true})""")
    click('save')
    until(lambda:js("return submits || $('player').textContent.includes('1440p')"))
    assert js("return $('note').textContent.includes('replacement')"),js("return [reviewNotes,submits,$('hlsInfo').textContent]")
    assert js("return !submits && $('hlsInfo').textContent.includes('Other audio')") and not q.waiting
    now[0]+=601
    click('save')
    until(lambda:len(q.waiting)==1)
    job,=q.waiting
    assert job['hls'].variant.urls==(video,base+'other.m3u8') and job['height']==1080
    assert js("return submits===1")
    q.action(dict(op='clearQueue',tickets=[job['ticket']]))
    # Advance the helper clock only after the browser's fresh preflight.
    action=q.action
    for race in ('same','changed','twice'):
        net.files[later]=original
        visit(['later.m3u8'])
        attempts=[]
        def expire(data):
            if data['op']=='submit':
                attempts.append(data['rows'][0]['best']['choice'])
                if len(attempts)==1 or race=='twice':
                    now[0]+=601
                if race=='changed':
                    net.files[later]=original.replace(b'DEFAULT=YES',b'DEFAULT=NO')
            return action(data)
        with patch.object(q,'action',expire):
            click('save')
            until(lambda:q.waiting or js("return /expired|replacement/i.test($('note').textContent)"))
        if race=='changed':
            assert len(attempts)==1 and not q.waiting and js("return $('hlsInfo').textContent.includes('Other audio')")
        else:
            assert len(attempts)==len(set(attempts))==2,(race,attempts)
            if race=='twice':
                assert not q.waiting
            else:
                refreshed,=q.waiting
                assert refreshed['hls'].variant.urls==(video,audio)
                q.action(dict(op='clearQueue',tickets=[refreshed['ticket']]))
    # A lost acknowledgement can follow a successful enqueue. Never replay it.
    visit(['later.m3u8'],'window.loseReceipt=true')
    click('save')
    until(lambda:js("return $('note').textContent.includes('tubepocket.socket')"))
    assert js("return submits===1") and len(q.waiting)==1
    q.action(dict(op='clearQueue',tickets=[q.waiting[0]['ticket']]))
    net.files[video]=lambda:Response(b'',410)
    visit(['first.m3u8','later.m3u8'])
    assert js("return $('save').textContent==='Download 720p HLS' && !$('hlsInfo').textContent.includes('so far')")
    if paired:
        web.queue,net.files=old,files
        del net.requests[start:]
        print('PASS · exact paired selection, expiry, replacement approval, lost receipt and 720p fallback')
        return
    net.files[video]=TRACK
    visit(['later.m3u8','clip-1080p.mp4'])
    assert js("return !$('selectHls').checked && $('save').textContent==='Download 1 direct file'")
    assert net.probes[-1]==('HEAD',base+'clip-1080p.mp4')
    net.direct[base+'clip-1080p.mp4']=404
    visit(['clip-1080p.mp4','clip-720p.mp4'])
    assert js("return $('results').textContent.includes('clip-720p.mp4')")
    net.direct.clear()
    # The second language matches the page. Disable each preference in turn.
    languages=original.replace(b'NAME="Other"',b'NAME="French"').replace(b'LANGUAGE="en"',b'LANGUAGE="fr"')
    languages=languages.replace(b'DEFAULT=YES',b'AUTOSELECT=YES,LANGUAGE="en"')
    net.files[later]=languages
    visit(['later.m3u8'])
    assert net.requests[-1]==audio
    net.files[audio]=lambda:Response(b'',404)
    visit(['later.m3u8'])
    assert net.requests[-4:]==[video,audio,video,base+'other.m3u8']
    net.files[audio]=TRACK
    net.files[later]=languages.replace(b'AUTOSELECT=YES',b'AUTOSELECT=NO',1)
    visit(['later.m3u8'],'document.documentElement.lang="de"')
    assert net.requests[-1]==audio
    net.files[later]=languages.replace(b'AUTOSELECT=YES',b'AUTOSELECT=NO')
    visit(['later.m3u8'])
    assert net.requests[-1]==base+'other.m3u8'
    net.files[later]=original
    # An explicit audio selection survives expiry with a fresh token.
    visit(['later.m3u8'])
    clickNode('#hlsVariant option[value="0"]')
    until(lambda:js("return !$('save').disabled && $('hlsInfo').textContent.includes('Other audio')"))
    now[0]+=601
    click('save')
    until(lambda:q.waiting or js("return $('note').textContent.includes('replacement')"))
    assert len(q.waiting)==1,'Lost explicit audio choice on expiry'
    manual,=q.waiting
    assert manual['hls'].variant.urls==(video,base+'other.m3u8')
    q.action(dict(op='clearQueue',tickets=[manual['ticket']]))
    # The fastest 720p and highest comparable average win, despite lower peak bandwidth.
    net.files[first]=b'''#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=900,RESOLUTION=720x1280,CODECS="avc1",FRAME-RATE=24,AVERAGE-BANDWIDTH=800
slow.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=800,RESOLUTION=1280x720,CODECS="avc1",FRAME-RATE=60,AVERAGE-BANDWIDTH=300
fast.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=600,RESOLUTION=1280x720,CODECS="avc1",FRAME-RATE=60,AVERAGE-BANDWIDTH=500
best.m3u8
'''
    for name in ('slow','fast','best'):
        net.files[base+name+'.m3u8']=TRACK
    visit(['first.m3u8'])
    assert net.requests[-1]==base+'best.m3u8'
    assert js("return $('hlsVariant').selectedIndex===2 && $('save').textContent==='Download 720p HLS'")
    # An unknown frame rate or a different codec must not hide a comparable improvement.
    ranked=net.files[first]
    for middle,low in [(b'CODECS="avc1"',30),(b'CODECS="hvc1",FRAME-RATE=60',60)]:
        net.files[first]=(b'#EXTM3U\n'
            b'#EXT-X-STREAM-INF:BANDWIDTH=900,RESOLUTION=1280x720,CODECS="avc1",FRAME-RATE='+
            str(low).encode()+b',AVERAGE-BANDWIDTH=300\nslow.m3u8\n'
            b'#EXT-X-STREAM-INF:BANDWIDTH=900,RESOLUTION=1280x720,'+middle+b',AVERAGE-BANDWIDTH=800\nfast.m3u8\n'
            b'#EXT-X-STREAM-INF:BANDWIDTH=600,RESOLUTION=1280x720,CODECS="avc1",FRAME-RATE=60,AVERAGE-BANDWIDTH=500\nbest.m3u8\n')
        visit(['first.m3u8'])
        assert net.requests[-1]==base+'best.m3u8',(middle,net.requests[-1])
    # Unknown is not a measured zero. Without a comparable improvement keep manifest order.
    for undeclared in (ranked.replace(b',FRAME-RATE=24',b''),
                       ranked.replace(b'FRAME-RATE=24,AVERAGE-BANDWIDTH=800',b'FRAME-RATE=60')):
        net.files[first]=undeclared
        visit(['first.m3u8'])
        assert net.requests[-1]==base+'slow.m3u8'
    net.files[first]=ranked.replace(b'CODECS="avc1",FRAME-RATE=60,AVERAGE-BANDWIDTH=500',
                                              b'CODECS="hvc1",FRAME-RATE=60,AVERAGE-BANDWIDTH=500')
    visit(['first.m3u8'])
    assert net.requests[-1]==base+'fast.m3u8'
    # Advance the review clock between the first confirmation and the second master.
    before=len(net.requests)
    visit(['first.m3u8','later.m3u8'],"""
        performance.now=()=>budgets.length>=2?40001:budgets.length*1000;
    """)
    assert js("return $('hlsInfo').textContent.includes('Best confirmed so far') && budgets.join()==='40000,39000'")
    assert net.requests[before:]==[first,base+'fast.m3u8']
    for status in (401,403,429):
        before=len(net.requests)
        net.files[first]=lambda:Response(b'',status)
        visit(['first.m3u8','later.m3u8'],ready=False)
        until(lambda:js(f"return !$('save').disabled || $('hlsInfo').textContent.includes('HTTP {status}')"))
        assert net.requests[before:]==[first] and js("return $('save').disabled && !submits")
    net.files[first]=TRACK
    net.direct[base+'clip-1080p.mp4']=429
    before=len(net.requests)
    visit(['clip-1080p.mp4','later.m3u8'],ready=False)
    until(lambda:js("return $('results').textContent.includes('HTTP 429')"))
    assert js("return $('save').disabled") and not net.requests[before:]
    net.direct.clear()
    def paste(paths):
        start_independent_review(js,click,until)
        before=len(web.requests)
        click('pasteGroup')
        request('/alert/text',{'text':'\n'.join(url+p if p.startswith('/') else p for p in paths)})
        request('/alert/accept',{})
        until(lambda:js("return !$('pasteGroup').disabled && $('note').textContent.startsWith('Reviewed')"))
        return web.requests[before:]
    # Pasted media goes straight to the helper. Only an exact player URL lends its label.
    site='https://watch.example.org/'
    active,mp4,webm,master,bare=[site+s for s in ('active.m4v','clip-720p.mp4','clip-1080p.webm','list.m3u8','bare.m3u8')]
    net.files[master]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=3,RESOLUTION=1920x1080\nhigh.m3u8\n'
    net.files[site+'high.m3u8']=net.files[bare]=TRACK
    player=f'document.querySelector("video").dataset.sources=JSON.stringify([{{src:"{active}",height:720,type:"video/mp4"}}]);'
    visit([],player)
    before=len(net.requests)
    probes=len(net.probes)
    began=time.monotonic()
    reads=paste([active,mp4,webm,master,bare,site+'other.m4v',mp4+'?token=private',
                 base+'clip-720p.mp4','https://127.0.0.1/clip-720p.mp4',site+'bad-720p.mpd','/web/unloaded'])
    assert reads==['/web/unloaded'],reads
    # Independent direct and HLS lookups can interleave across both review slots.
    checked=net.probes[probes:]
    assert sorted(checked)==sorted([('HEAD',active),('HEAD',mp4),('HEAD',webm),
        ('GET',site+'start.mp4'),('HEAD',site+'other.m4v'),('GET',site+'other.m4v'),
        ('HEAD',base+'clip-720p.mp4')]),checked
    assert checked.index(('HEAD',site+'other.m4v'))<checked.index(('GET',site+'other.m4v'))
    playlists=net.requests[before:]
    assert sorted(playlists)==sorted([master,site+'high.m3u8',bare]),playlists
    assert playlists.index(master)<playlists.index(site+'high.m3u8')
    assert js("return $('save').textContent==='Download 5' && $('note').textContent.includes('3 ignored')"),js("return $('note').textContent")
    print('Media paste ready in',round(time.monotonic()-began,2),'seconds, 5 HEAD, 2 bounded probes, 3 playlists, 1 HTML')
    click('save')
    until(lambda:len(q.waiting)==5)
    assert [(j['url'],j['height']) for j in q.waiting if not j.get('hls')]==[
        (active,720),(mp4,720),(webm,1080),(base+'clip-720p.mp4',720)]
    assert q.waiting[3]['hls'].variant.urls==(site+'high.m3u8',)
    assert all('sourcePage' not in j['info'] and site not in json.dumps(j['info']) for j in q.waiting)
    assert all(site not in path.read_text() for path in root.rglob('*.json'))
    q.action(dict(op='clearQueue',tickets=[j['ticket'] for j in q.waiting]))
    visit([],player)
    js("""const tabs=GM_getTabs;
        window.GM_getTabs=cb=>tabs(({one})=>{
          const two=structuredClone(one);
          two.tubePocket.best.height=1080;
          cb({one,two});
        })""")
    probes=len(net.probes)
    assert paste([active])==[]
    assert net.probes[probes:]==[('HEAD',active),('GET',active)] and js("return $('save').disabled")
    # Reuse active evidence for the exact page, including a source absent from its HTML.
    visit(['later.m3u8'])
    paths=['/web/discovery','/web/choice','/videos/second','/web/unloaded']
    before=len(net.requests)
    probes=len(net.probes)
    began=time.monotonic()
    reads=paste(paths)
    assert reads==paths[1:],reads
    assert js("""return $('save').textContent==='Download 3' && $('results').children.length===4 &&
        $('results').textContent.split('HLS · Main').length===3 &&
        $('results').textContent.includes('Unavailable without playback')"""),js("return $('results').textContent")
    assert net.requests[before:]==[later,video,audio,first,later,video,audio]
    assert net.probes[probes:]==[('HEAD',base+'second-720p.mp4')]
    print('Batch ready in',round(time.monotonic()-began,2),'seconds, 3 HTML, 7 playlists and one direct probe')
    now[0]+=601
    net.files[later]=original.replace(b'DEFAULT=YES',b'DEFAULT=NO')
    click('save')
    until(lambda:js("return $('note').textContent.includes('replacement')"))
    assert js("return !submits && $('results').textContent.split('HLS · Other').length===3")
    assert not q.waiting
    net.files[later]=original
    js("window.deferHls=true")
    before=len(net.requests)
    click('pasteGroup')
    request('/alert/text',{'text':url+'/web/choice'})
    request('/alert/accept',{})
    until(lambda:js("return !!window.finishReview"))
    click('scan')
    js("window.finishReview()")
    until(lambda:js("return !$('stoppedReview').hidden && !$('resumeReview').disabled"))
    assert js("return $('reviewRemaining').textContent==='0 of 1 reviewed · 1 remaining' && !$('results').children.length")
    assert net.requests[before:]==[first] and not q.waiting
    for section in ('work','done','settings','videos'):
        click(section)
    click('startOver')
    clickNode('.restartReview button:first-child')
    assert js("return !$('stoppedReview').hidden && !$('resumeReview').disabled")
    js("window.deferHls=false")
    click('resumeReview')
    until(lambda:js("return $('stoppedReview').hidden && $('note').textContent.startsWith('Reviewed 1 of 1')"))
    assert js("return $('results').children.length===1")
    # Generate independent tracks and drive a real batch save through the queue.
    for name,content,codec in [('video','color=blue:s=1920x1080:r=12:d=1',
                                 ['-c:v','libx264','-threads:v','2','-preset','ultrafast','-bf','0']),
                               ('main','sine=frequency=523:sample_rate=48000:duration=1,afade=t=out:st=0.75:d=0.1',['-c:a','aac'])]:
        net.files[base+name+'.ts']=subprocess.check_output(['/usr/bin/ffmpeg','-nostdin','-v','error',
            '-f','lavfi','-i',content,*codec,'-f','mpegts','-'],timeout=20)
        net.files[base+name+'.m3u8']=(
            '#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+name+'.ts\n#EXT-X-ENDLIST\n').encode()
    js("window.deferHls=false")
    assert paste(['/web/choice'])==['/web/choice']
    click('save')
    until(lambda:len(q.waiting)==1)
    job,=q.waiting
    assert job['hls'].variant.urls==(video,audio) and job['height']==1080
    q.action(dict(op='now',id=job['id'],ticket=job['ticket']))
    until(lambda:job.get('retry') or job.get('filename'))
    assert job.get('filename'),job['state']
    output=root/'library'/job['filename']
    assert output.suffix=='.mp4' and pocket.verify(output,1080)['height']==1080
    assert [(s['codec_type'],s['codec_name']) for s in pocket.stream_layout(output)]==[('video','h264'),('audio','aac')]
    assert all('m3u8' not in path.read_text() for path in root.rglob('*.json'))
    visit(['later.m3u8'],'window.deferHls=true',False)
    until(lambda:js("return !!window.finishReview"))
    click('settings')
    click('rights')
    until(lambda:not q.config['rights'])
    js("window.finishReview()")
    assert not q.choices and js("return $('save').disabled")
    print('PASS · shared ranking, exact tabs, denial, expiry, permission, budget and replacement approval')
    web.queue,net.files=old,files
    del net.requests[start:]


def check_discovery(js,click,web,net,request,url,tmp):
    original=web.queue
    web.queue=queue=pocket.Queue(tmp/'discovery')
    queue.action(dict(op='settings',rights=True))
    master='https://media.example.org/primary.m3u8'
    child='https://media.example.org/primary-720.m3u8'
    preview='https://media.example.org/other.m3u8'
    preview_child='https://media.example.org/other-1080.m3u8'
    net.files[preview]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200,RESOLUTION=1920x1080\nother-1080.m3u8\n'
    net.files[preview_child]=TRACK
    net.files[master]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1280x720\nprimary-720.m3u8\n'
    net.files[child]=TRACK
    begin=start=len(net.requests)
    def visit(setup):
        request('/url',{'url':url+'/web/discovery'})
        js("""window.player=document.querySelector('video');
            window.attempts=window.stops=0;
            window.entries=[];
            window.manifest={name:'https://media.example.org/primary.m3u8',initiatorType:'fetch',startTime:1};
            performance.getEntriesByType=()=>entries;
            window.PerformanceObserver=class {
              constructor(callback){window.emit=items=>callback({getEntries:()=>items})}
              observe(options){window.observed=options}
              disconnect(){window.emit=null}
            };
            player.currentTime=7;
            player.pause=()=>window.stops++;
            player.play=async()=>{
              window.attempts++;
              window.wasMuted=player.muted;
              player.currentTime=9;
              manifest.startTime=performance.now();
              await window.onAttempt?.();
            };
            """+setup)
        began=time.monotonic()
        click('toggle')
        until(lambda:js("return !!root && $('online').textContent.startsWith('Connected')"))
        return began
    def ready():
        choice=js("return !$('save').disabled && $('save').textContent")
        assert choice!='Download 1080p HLS','Selected the separate preview'
        return choice=='Download 720p HLS'

    began=visit("""document.body.insertAdjacentHTML('beforeend',
        '<aside><video data-hls="https://media.example.org/other.m3u8" data-height="1080"></video></aside>');
        entries.push({...manifest,name:'https://media.example.org/other.m3u8'});
        window.onAttempt=()=>setTimeout(()=>window.emit?.([manifest]),50)""")
    until(ready,6)
    print('Automatic discovery ready in',round(time.monotonic()-began,2),'seconds')
    assert js("""return observed.type==='resource' && observed.buffered && attempts===1 && wasMuted && !player.muted && stops===1 &&
        player.currentTime===7 && $('selectHls').checked && $('hlsSource').options.length===1""")
    assert net.requests[start:]==[master,child] and not queue.waiting

    began=visit("""entries.push({...manifest,name:'https://media.example.org/other.m3u8'});
        window.onAttempt=()=>window.emit([manifest])""")
    until(ready,6)
    assert js("return attempts===1 && stops===1 && $('hlsSource').options.length===2")
    assert net.requests[start:]==[master,child]*2,net.requests[start:]
    print('Discovery with unmarked buffered stream ready in',round(time.monotonic()-began,2),'seconds')
    start=len(net.requests)
    active="""Object.defineProperties(player,{currentSrc:{value:'blob:active'},paused:{value:false}});"""
    visit(active+"""entries.push(manifest,{...manifest,name:'https://media.example.org/other.m3u8'})""")
    until(lambda:js("return $('hlsSource').options.length===2"))
    assert js("return !attempts && !$('reviewHls').disabled && !$('reviewHls').hidden && $('save').disabled")
    assert not net.requests[start:]
    visit(active+"entries.push(manifest)")
    until(ready)
    assert js("return attempts===0") and net.requests[start:]==[master,child]
    visit("window.onAttempt=()=>{throw new DOMException('blocked','NotAllowedError')}")
    until(lambda:js("return $('note').textContent.includes('blocked')"))
    assert js("return attempts===1 && !player.muted && player.currentTime===7")
    visit("""const schedule=window.setTimeout;
        window.setTimeout=(fn,ms,...args)=>{
          if(ms===4000){window.expire=fn;return 0}
          return schedule(fn,ms,...args);
        };
        window.onAttempt=()=>new Promise(()=>{})""")
    until(lambda:js("return attempts===1 && !!window.expire"))
    js("window.expire();document.title='After timeout'")
    until(lambda:js("return $('note').textContent.includes('timed out')"))
    assert js("return stops===1 && !player.muted && player.currentTime===7")
    visit("window.onAttempt=()=>{player.muted=false;player.currentTime=21}")
    until(lambda:js("return $('note').textContent.includes('under your control')"))
    assert js("return !stops && !player.muted && player.currentTime===21")
    visit("document.body.append(document.createElement('video'));entries.push(manifest)")
    until(lambda:js("return $('report').textContent.includes('Player 2')"))
    js("""const control=document.createElement('button');
        control.dataset.quality='720';document.body.append(control)""")
    until(lambda:js("return $('report').textContent.includes('Quality controls')"))
    assert js("return !attempts && $('save').disabled && !$('selectHls').checked")
    visit("")
    until(lambda:js("return attempts===1"))
    js("""const late=window.emit;player.remove();
        history.pushState(null,'','/web/next');late([manifest])""")
    until(lambda:js("return stops===1 && !player.muted"))
    assert js("return $('save').disabled") and net.requests[start:]==[master,child]
    visit("""player.dataset.hls=manifest.name;
        document.head.insertAdjacentHTML('beforeend',
          '<meta property="og:video:secure_url" content="https://media.example.org/other.m3u8">'+
          '<meta property="og:video:height" content="1080">')""")
    until(ready)
    assert js("return !attempts") and net.requests[start:]==[master,child]*2
    visit("""Object.defineProperties(player,{currentSrc:{value:'https://media.example.org/actual'},
            videoHeight:{value:720}});
        player.setAttribute('type','video/mp4');
        entries.push({...manifest,name:'https://media.example.org/other.m3u8'})""")
    until(lambda:js("return $('results').textContent.includes('720p') && !$('save').disabled"))
    assert js("return !attempts && !$('selectHls').checked") and net.requests[start:]==[master,child]*2
    visit("""window.onAttempt=()=>window.emit([{...manifest,name:'https://media.example.org/late-720p.mp4'}])""")
    until(lambda:js("return $('results').textContent.includes('late-720p.mp4') && !$('save').disabled"))
    assert js("return attempts===1 && stops===1 && !player.muted")
    config="""player.dataset.mediaDefinitions=JSON.stringify([
        {remote:true,format:'mp4',videoUrl:'/source-list'},
        {remote:true,format:'mp4',videoUrl:'/other'},
        {remote:true,format:'mp4',videoUrl:'https://elsewhere.example.org/source-list'}]);"""
    before=len(web.requests)
    visit(config)
    until(lambda:js("return !$('save').disabled && $('results').textContent.includes('first.mp4')"))
    assert js("return attempts===0")
    assert web.requests[before:]==['/web/discovery','/bridge.js','/source-list']
    access=os.access
    def without_ffmpeg(path,*args,**kwargs):
        return path!='/usr/bin/ffmpeg' and access(path,*args,**kwargs)
    with patch.object(pocket.os,'access',without_ffmpeg):
        visit("player.dataset.hls=manifest.name")
        until(lambda:js("return $('hlsInfo').textContent.includes('FFmpeg')"))
        assert js("return $('reviewHls').disabled && $('save').disabled")
        visit(config)
        until(lambda:js("return !$('save').disabled && $('results').textContent.includes('first.mp4')"),4)
        assert js("return !attempts")
        visit("""window.onAttempt=()=>window.emit([{...manifest,name:'https://media.example.org/late-720p.mp4'}])""")
        until(lambda:js("return $('results').textContent.includes('late-720p.mp4') && !$('save').disabled"),4)
        assert js("return attempts===1 && stops===1")
        assert net.requests[start:]==[master,child]*2
        for permission in (False,True):
            queue.action(dict(op='settings',rights=permission))
            if permission:
                js("localStorage.setItem('autoHls','false')")
            before=len(web.requests)
            visit(config)
            js("""const control=document.createElement('button');
                control.dataset.quality='480';document.body.append(control)""")
            until(lambda:js("return $('player').textContent.includes('480p')"))
            assert js("return !attempts && $('save').disabled") and '/source-list' not in web.requests[before:]
        js("localStorage.removeItem('autoHls')")
    for status in (403,429,200):
        visit(config+"""
            const get=window.fetch;
            window.reads=[];
            window.fetch=(url,opts)=>{
              if(opts.method==='POST') return get(url,opts);
              reads.push([url,opts.credentials,opts.mode,opts.redirect,opts.referrerPolicy]);
              return Promise.resolve(new Response('{"sources":[{"url":"https://media.example.org/bad.mp4"}]}',
                {status:"""+str(status)+""",headers:{'Content-Type':'application/json'}}));
            }""")
        if status==200:
            until(lambda:js("return $('report').textContent.includes('No supported media in the source list')"))
        else:
            until(lambda:js(f"return $('note').textContent.includes('HTTP {status}')"))
            assert js("return !attempts")
        assert js("return reads")==[[url+'/source-list','omit','same-origin','error','no-referrer']]
        assert js("return $('save').disabled")
    visit("player.hidden=true")
    start_independent_review(js,click,until)
    js("document.cookie='fixture=1; path=/'")
    before=len(web.requests)
    click('pasteGroup')
    paths=[LONG_VIDEO,'/videos/second','/videos/'+'a'*48,LONG_VIDEO+'?token=secret',
           LONG_VIDEO.replace('a-long','token-long')]
    request('/alert/text',{'text':'\n'.join(url+p for p in paths)})
    request('/alert/accept',{})
    until(lambda:js("return !$('pasteGroup').disabled && !$('note').textContent.startsWith('Reviewing')"))
    assert web.requests[before:]==[LONG_VIDEO,'/source-list','/videos/second'],web.requests[before:]
    assert js("return !attempts && !$('save').disabled && $('save').textContent==='Download 2'")
    js("document.cookie='fixture=; Max-Age=0; path=/'")
    web.queue=original
    del net.requests[begin:]
    del net.files[master],net.files[child],net.files[preview],net.files[preview_child]
    print('PASS · unattended playback, buffered and late sources, preview isolation, blocking, navigation and pasted pages')

def check_automatic(js,click,clickNode,queue,net,request,url,capture):
    original=net.files.copy()
    begin=start=len(net.requests)
    master='https://cdn.example.org/high.m3u8'
    high='https://cdn.example.org/hi.m3u8'
    origin='https://watch.example.org'
    path=queue.debug_path
    def records(n):
        until(lambda:path.exists() and len(path.read_text().splitlines())>=n)
        return [json.loads(line) for line in path.read_text().splitlines()]
    def ready(height):
        until(lambda:js("return !$('streamPick').hidden && !$('save').disabled && $('save').textContent")
              =='Download '+str(height)+'p HLS')
        assert js("return $('selectHls').checked && $('reviewHls').hidden && $('checkHls').hidden && !$('downloadHls') && $('hls').parentElement===$('results')")
    def page():
        request('/url',{'url':url+'/web/streams'})
        assert js("return !root && !window.helperCalls")

    # Start on a page with an unlabeled preload and a skipped direct file.
    page()
    js("""document.querySelector('script[type="application/json"]').remove();
        const link=document.createElement('link');
        Object.assign(link,{media:'not all',rel:'preload',as:'fetch',href:'https://cdn.example.org/high.m3u8'});
        document.head.append(link)""")
    heights=[2160,1080,720,480,240,144]
    net.files[master]=b'#EXTM3U\n'+b''.join(
        f'#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=100,RESOLUTION=3840x{h}\n{h}.m3u8\n'.encode()
        for h in reversed(heights))
    top='https://cdn.example.org/2160.m3u8'
    low='https://cdn.example.org/240.m3u8'
    net.files[top]=net.files[low]=TRACK
    click('toggle')
    ready(2160)
    assert js("return $('hlsVariant').options.length===6 && $('originNote').hidden && $('hlsSource').hidden")
    assert not queue.waiting and not path.exists()
    capture('automatic-preload')
    click('redetect')
    click('settings')
    assert js("return $('autoHls').checked && $('retryHls').checked")
    assert js("return !$('hlsParallel').disabled && $('hlsParallel').value==='2'")
    js("""const input=$('hlsParallel');input.value=11;input.dispatchEvent(new Event('input'))""")
    until(lambda:js("return $('saved').textContent==='Unsaved' && $('note').textContent.includes('1 to 10')"))
    assert queue.config['hlsParallel']==2
    js("""const input=$('hlsParallel');input.value=10;input.dispatchEvent(new Event('input'))""")
    until(lambda:queue.config['hlsParallel']==10)
    click('debug')
    current=records(1)[0]
    assert current['result']=='ready' and current['preload'] and current['height']==2160 and not current['shareOrigin']
    click('videos')
    click('save')
    until(lambda:len(queue.waiting)==1)
    job,=queue.waiting
    assert job['height']==2160 and not job['hls'].origin and not job['hls'].retry_origin
    assert records(2)[1]['event']=='submit_hls'
    click('videos')
    assert js("return !$('viewQueued').hidden && $('save').hidden && $('viewQueued').textContent.includes('1 of 1')")
    assert js("return $('queuedSize').hidden")
    with queue.guard:
        job['received']=524288
    until(lambda:js("return !$('queuedSize').hidden && $('queuedSize').textContent==='512.0 KiB received'"))
    clickNode('#results article:not(#hls) input')
    assert js("return $('viewQueued').hidden && !$('save').hidden && !$('save').disabled")
    clickNode('#results article:not(#hls) input')
    click('viewQueued')
    assert js("return root.querySelector('#entries [aria-current=true]').dataset.ticket")==job['ticket']
    assert len(queue.waiting)==1
    assert net.requests[start:]==[master,top]
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    until(lambda:js("return $('viewQueued').hidden"))
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())

    # An explicit low quality is an individual opt-in. Returning to Videos
    # must not reselect the highest option or redo a completed check.
    page()
    start=len(net.requests)
    click('toggle')
    ready(2160)
    assert js("return $('hlsParallel').value==='10'")
    click('settings')
    js("""const input=$('hlsParallel');input.value=2;input.dispatchEvent(new Event('input'))""")
    until(lambda:queue.config['hlsParallel']==2)
    click('debug')
    click('videos')
    clickNode('#hlsVariant option[value="4"]')
    until(lambda:js("return !$('streamPick').hidden && $('hlsInfo').textContent.includes('Below minimum')"))
    assert js("return $('results').lastElementChild===$('hls') && $('count').textContent==='0 selected' && $('results').children.length===2")
    assert js("return !$('selectHls').checked && $('save').disabled")
    click('selectHls')
    ready(240)
    logs=records(4)
    assert logs[1]['event']=='choose_quality' and logs[1]['height']==240 and logs[1]['variant']==5
    assert logs[2]['trigger']=='quality' and logs[3]['override'] and logs[3]['selected']
    alternatives=['https://cdn.example.org/'+path+'.m3u8' for path in ('middle','small','multi')]
    assert net.requests[start:]==[master,top,*alternatives,low] and not queue.waiting
    js("""const node=document.querySelector('script[type="application/json"]');
        const data=JSON.parse(node.textContent);
        data.mediaDefinitions.push({format:'hls',quality:1440,videoUrl:'https://cdn.example.org/other.m3u8'});
        node.textContent=JSON.stringify(data)""")
    until(lambda:js("return $('hlsSource').options.length===5"))
    assert js("return $('hlsSource').selectedIndex===1 && $('selectHls').checked && $('save').textContent.includes('240p')")
    assert net.requests[start:]==[master,top,*alternatives,low]
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())

    # An automatic result for an earlier page cannot trigger its child GET.
    page()
    start=len(net.requests)
    js("window.deferHls=true")
    click('toggle')
    until(lambda:js("return !!window.finishReview"))
    js("""document.querySelector('script[type="application/json"]').remove();
        history.pushState(null,'','/web/later');window.finishReview()""")
    until(lambda:js("return $('hls').hidden"))
    assert net.requests[start:]==[master] and not queue.waiting

    # The next page has four listings. Only the first needs a site name.
    page()
    start=len(net.requests)
    def precondition():
        net.origin=lambda address:origin if address in (master,high) else None
        net.files[master]=b'#EXTM3U\n#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=100,RESOLUTION=1920x1080\nhi.m3u8\n'
        return Response(b'private',412)
    net.files[master]=precondition
    net.files[high]=TRACK
    queue.action(dict(op='settings',rights=False))
    click('toggle')
    until(lambda:js("return !$('rights').disabled && !$('hls').hidden"))
    assert net.requests[start:]==[]
    click('settings')
    click('debug')
    assert records(1)[0]['event']=='start'
    click('rights')
    until(lambda:queue.config['rights'])
    assert net.requests[start:]==[]
    click('videos')
    ready(1080)
    assert net.requests[start:]==[master,master,high,*alternatives] and not queue.waiting
    assert js("""return $('hlsSource').selectedIndex===0 && $('hlsVariants').hidden && !$('originNote').hidden &&
        $('originNote').textContent.includes('watch.example.org') && $('originNote').textContent.includes('cdn.example.org')""")
    capture('automatic-retry')
    click('save')
    until(lambda:len(queue.waiting)==1)
    job,=queue.waiting
    assert job['height']==1080 and job['hls'].shared_hosts==('cdn.example.org',)
    assert not job['hls'].origin and job['hls'].retry_origin==origin
    logs=records(7)
    assert [row['step'] for row in logs]==list(range(1,8)) and len({row['session'] for row in logs})==1
    assert [row['event'] for row in logs]==['start','check_source','check_quality',*['check_source']*3,'submit_hls']
    assert [row['source'] for row in logs[1:]]==[1,1,2,3,4,1]
    assert [row['shareOrigin'] for row in logs[1:]]==[True,True,False,False,False,True]
    assert logs[1]['retries412']==1 and logs[1]['trigger']=='automatic' and logs[2]['retries412']==0
    assert logs[2]['elapsedMs']>=0 and logs[2]['variant']==1 and logs[-1]['added']==1
    assert logs[-1]['variant']==1 and not logs[-1]['override']
    assert 'example.org' not in path.read_text() and 'private' not in path.read_text()
    assert net.requests[start:]==[master,master,high,*alternatives]
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    net.origin=None
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())
    click('retryHls')
    assert js("return GM_getValue('retryHls')===false")
    assert js("$('retryHls').click();return !$('retryHls').checked && GM_getValue('retryHls')===false")

    page()
    start=len(net.requests)
    net.files[master]=lambda:Response(b'private',412)
    click('toggle')
    until(lambda:js("return $('hlsInfo').textContent.includes('412')"))
    click('redetect')
    click('settings')
    click('debug')
    assert records(1)[0]['status']==412
    click('videos')
    assert net.requests[start:]==[master]
    clickNode('#hlsSource option[value="1"]')
    ready(720)
    assert net.requests[start:]==[master,'https://cdn.example.org/middle.m3u8']
    assert records(3)[1]['event']=='choose_source' and records(3)[2]['trigger']=='menu'
    clickNode('#results article:not(#hls) input')
    assert js("return !$('selectHls').checked && $('save').textContent==='Download 1 direct file'")
    click('selectHls')
    assert js("return !root.querySelector('#results article:not(#hls) input').checked && $('save').textContent==='Download 720p HLS'")
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())
    click('autoHls')
    assert js("return GM_getValue('autoHls')===false")
    page()
    click('toggle')
    until(lambda:js("return !$('reviewHls').disabled"))
    assert net.requests[start:]==[master,'https://cdn.example.org/middle.m3u8']
    net.files=original
    del net.requests[begin:]
    print('PASS · automatic preload and listed stream, best quality, scoped 412, logging, opt-out and one download click')

def check_hls(js,click,clickNode,queue,net):
    click('toggle')
    until(lambda:js("return !$('hls').hidden && !$('reviewHls').disabled"))
    assert js("return $('player').hidden && $('save').disabled && $('hlsSource').options.length===1")
    click('redetect')
    assert not net.requests,net.requests
    assert js("return $('hlsSource').textContent.includes('media.example.org')")
    js("window.deferHls=true")
    click('reviewHls')
    until(lambda:js("return !!window.finishReview"))
    js("""const tag=document.querySelector('script[type="application/json"]');
        tag.textContent=tag.textContent.replace('list.m3u8','second.m3u8')""")
    click('redetect')
    until(lambda:js("return !$('reviewHls').disabled"))
    js("window.finishReview();window.deferHls=false")
    assert js("return $('hlsVariants').hidden && $('selectHls').disabled")
    click('reviewHls')
    until(lambda:js("return !$('hlsVariants').hidden"))
    assert net.requests==['https://media.example.org/list.m3u8','https://media.example.org/second.m3u8']
    assert js("return $('hlsVariant').options.length===4 && $('hlsVariant').textContent.includes('360p · Included · below minimum')")
    clickNode('#hlsVariant option[value="3"]')
    click('checkHls')
    until(lambda:js("return !$('selectHls').disabled && $('save').disabled"))
    click('selectHls')
    assert js("return !$('save').disabled && $('selectHls').checked && $('save').textContent.includes('HLS')")
    clickNode('#hlsVariant option[value="1"]')
    assert js("return $('selectHls').disabled && $('hlsInfo').textContent.includes('audio.example.org')")
    click('checkHls')
    until(lambda:js("return !$('selectHls').disabled && !$('save').disabled"))
    assert js("return $('save').textContent.includes('720p') && $('hlsInfo').textContent.includes('English')")
    assert js("return !$('hlsInfo').textContent.includes('Reserves space')")
    assert js("""return $('hls').querySelector('.metadata').textContent.includes('720p')
        && $('results').querySelector('article:not(#hls) .metadata').textContent.includes('360p')
        && !$('hls').querySelector('.metadata').textContent.includes('360p')""")
    js("document.title='Updated title'")
    until(lambda:js("return $('results').textContent.includes('Updated title')"))
    assert js("return $('hls').querySelector('.preview code').textContent.includes('Updated title')")
    assert js("return !$('selectHls').disabled && !$('save').disabled"),'Title change cleared HLS'
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket);return row.playerMax===1080 && !!row.token")
    assert js("let tabs;GM_getTabs(t=>tabs=t);return !JSON.stringify(tabs).includes('m3u8')")
    assert net.requests[2:]==['https://media.example.org/low.m3u8','https://media.example.org/mid.m3u8',
                              'https://audio.example.org/en.m3u8']
    click('save')
    until(lambda:len(queue.waiting)==1)
    job=queue.waiting[0]
    assert job['height']==720 and job['hls'].variant.audio=='English' and not job['url'] and job['title']=='Updated title'
    assert len(net.requests)==5
    js("""document.body.insertAdjacentHTML('beforeend',
      '<video src="https://media.example.org/other.m3u8"></video>')""")
    until(lambda:js("return $('hlsSource').options.length===2"))
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket);return row && !row.token"),'Ambiguous tab still linked'
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    print('PASS · passive HLS discovery, stale reply, below-minimum override, selected variant and audio in paused queue')

def check_streams(js,click,clickNode,queue,net):
    # Make the direct card taller than the list, even with a compact header.
    js("""const meta=document.createElement('meta');
        meta.name='description';
        meta.content='An extended description for checking the end of the metadata list. '.repeat(10);
        document.head.append(meta)""")
    click('toggle')
    until(lambda:js("return !$('reviewHls').disabled && $('hlsSource').options.length===4"))
    labels=js("return Array.from($('hlsSource').options,o=>o.text.split(' · ')[0])")
    assert labels==['1080p','720p','480p','Unknown quality'],labels
    assert js("return getComputedStyle($('hlsSource')).color==='rgb(156, 220, 255)'")
    assert js("return $('reviewHls').textContent==='Check 1080p' && $('save').disabled && $('save').textContent==='Download selected'")
    assert js("return !$('directHeading') && $('results').firstElementChild===$('hls') && $('results').children.length===2 && $('results').textContent.includes('Available resolutions')")
    assert js("return !$('detection').open && !$('options').open && $('player').hidden")
    click('sizing')
    assert js("""return !$('reviewTags').open && !$('options').open && !$('player').hidden &&
        $('attentionLinks').hidden && $('copyFallback').hidden &&
        [...$('reviewPanel').querySelectorAll('details')].every(d=>d.open || d.closest('[hidden],#reviewDefaults'))""")
    assert js("""const list=$('videoList'), files=$('results'), stream=$('hls');
        if(!list || !list.contains(stream) || !list.contains(files)) return false;
        const source=[...files.querySelectorAll('article:not(#hls) .metadata dd')].at(-1);
        source.scrollIntoView({block:'end'});
        const bounds=list.getBoundingClientRect(), bottom=source.getBoundingClientRect();
        const panel=$('reviewPanel').getBoundingClientRect(), bar=$('reviewToolbar').getBoundingClientRect();
        const footer=$('reviewFooter').getBoundingClientRect();
        window.streamLayout=[panel,bar,bounds,footer,bottom,stream.getBoundingClientRect(),list.scrollTop];
        return files.lastChild.textContent.includes('An extended description') &&
          bar.height<=panel.height*.45+1 && bar.bottom<=bounds.top &&
          list.clientHeight>=75 && Math.abs(bounds.bottom-footer.top)<=1 &&
          $('collect').getBoundingClientRect().bottom<=bounds.top && list.scrollTop>0 &&
          stream.getBoundingClientRect().bottom<bounds.top && bottom.top>=bounds.top && bottom.bottom<=bounds.bottom+1 &&
          files.scrollHeight<=files.clientHeight+1 && list.scrollWidth<=list.clientWidth+1"""),js('return window.streamLayout')
    js("$('videoList').scrollTop=0")
    click('sizing')
    assert js("return [...$('reviewPanel').querySelectorAll('details')].every(d=>!d.open) && $('player').hidden")
    start=len(net.requests)
    click('reviewHls')
    until(lambda:js("return $('hlsInfo').textContent.includes('Encrypted')"))
    assert net.requests[start:]==['https://cdn.example.org/high.m3u8']
    assert js("return $('save').disabled && !$('reviewHls').disabled")
    clickNode('#hlsSource option[value="1"]')
    assert js("return !$('hlsInfo').textContent.includes('Encrypted') && $('reviewHls').textContent==='Check 720p'")
    click('settings')
    click('preallocate')
    until(lambda:queue.config['preallocate'])
    click('videos')
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    assert js("return !$('save').disabled && $('hlsSettings').hidden && $('hlsInfo').textContent.includes('segment')")
    assert net.requests[-1]=='https://cdn.example.org/middle.m3u8'
    click('save')
    until(lambda:len(queue.waiting)==1)
    job=queue.waiting[0]
    assert queue.config['preallocate'] and job['height']==720 and job['hls'] and not job['url']
    click('videos')
    until(lambda:js("return !$('hls').hidden && $('dismissQueued').textContent==='Already queued (1)'"))
    click('dismissQueued')
    assert js("return $('hls').hidden && !$('undoDismissal').hidden")
    assert [pending['ticket'] for pending in queue.waiting]==[job['ticket']]
    click('undoDismissal')
    assert js("return !$('hls').hidden && $('hlsInfo').textContent.includes('Already in the queue')")
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    click('settings')
    click('preallocate')
    until(lambda:not queue.config['preallocate'])
    click('videos')
    print('PASS · descending streams, all details, inline errors, disk setting and direct HLS choice')

def check_playback_sources(js,click,clickNode,net):
    start=len(net.requests)
    js("""document.querySelector('script[type="application/json"]').remove();
        const v=document.querySelector('video');
        Object.defineProperties(v,{currentSrc:{value:'blob:https://example.org/private'},videoHeight:{value:480}});
        window.timingReads=0;
        performance.getEntriesByType=kind=>{
          window.timingReads++;
          return ['https://cdn.example.org/from-player.m3u8?private=1','https://cdn.example.org/piece.ts',
            'https://cdn.example.org/middle.m3u8','https://cdn.example.org/middle.m3u8',
            'https://cdn.example.org/previews/list.m3u8','https://127.0.0.1/list.m3u8','http://cdn.example.org/list.m3u8']
            .map(name=>({name,initiatorType:'fetch',startTime:1}));
        }""")
    click('toggle')
    until(lambda:js("return $('report').textContent.includes('480p decoded') && !$('rights').disabled"))
    assert js("return $('hls').hidden && !window.timingReads")
    click('redetect')
    until(lambda:js("return !$('hls').hidden && $('hlsSource').options.length===2"))
    assert js("return $('hlsSource').textContent.startsWith('Unknown quality') && $('hlsInfo').textContent.includes('unconfirmed')")
    assert js("return new Set([...$('hlsSource').options].map(o=>o.text)).size===2 && $('reviewHls').textContent==='Find qualities'")
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket);return row && !row.token && !JSON.stringify(row).includes('m3u8')")
    assert js("return !$('detection').open && !root.textContent.includes('private=1') && window.timingReads===1")
    js("document.querySelector('video').dispatchEvent(new Event('playing'))")
    js("document.title='New title'")
    until(lambda:js("return $('results').textContent.includes('New title')"))
    assert js("return !$('hls').hidden && window.timingReads===1")
    assert len(net.requests)==start
    click('reviewHls')
    until(lambda:js("return !$('hlsVariants').hidden"))
    assert js("return $('checkHls').textContent==='Check 1080p' && $('selectHls').disabled")
    clickNode('#hlsSource option[value="1"]')
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    assert js("""return $('save').disabled && $('hlsVariants').hidden &&
        $('hlsInfo').textContent.includes('Unknown resolution') && $('save').textContent==='Download selected' &&
        !$('hls').textContent.includes('480p') && !$('hls').textContent.includes('nullp')"""),'Inherited the decoded height'
    click('selectHls')
    assert js("return !$('save').disabled && $('selectHls').checked && $('save').textContent.includes('HLS')")
    clickNode('#hlsSource option[value="0"]')
    assert js("return !$('selectHls').checked && $('selectHls').disabled")
    assert net.requests[start:]==['https://cdn.example.org/from-player.m3u8?private=1','https://cdn.example.org/middle.m3u8']
    js("history.pushState(null,'','/web/next')")
    until(lambda:js("return $('hls').hidden"))
    click('redetect')
    until(lambda:js("return window.timingReads===2 && $('note').textContent.includes('No HLS address')"))
    assert js("return $('hls').hidden")
    # With no unrelated direct link the single listing uses the page's history ID.
    js("""document.querySelector('a[href]').remove();
        const node=document.createElement('script');
        node.type='application/json';
        node.textContent='window.player = '+JSON.stringify({video:{sources:{hls:{h264:{
          url:'https://media.example.org/nested.m3u8?private=1',height:1080}}}},
          related:[{hls:'https://cdn.example.org/extra.m3u8'}]})+';';
        document.body.append(node)""")
    until(lambda:js("return !$('hls').hidden && $('hlsSource').textContent.includes('media.example.org')"))
    assert js("return $('hlsSource').options.length===1 && !root.textContent.includes('private=1')")
    click('redetect')
    until(lambda:js("return $('note').textContent.includes('No change')"))
    assert js("return window.timingReads===2")
    assert len(net.requests)==start+2
    listed='https://media.example.org/nested.m3u8?private=1'
    played='https://cdn.example.org/from-player.m3u8?private=1'
    net.files[listed]=lambda:Response(b'private',412)
    js("""const send=window.GM_xmlhttpRequest;
        window.reviewIds=[];
        window.GM_xmlhttpRequest=opts=>{
          const data=JSON.parse(opts.data);
          if(data.op==='reviewHls') window.reviewIds.push(data.id);
          send(opts);
        };
        window.playlists=['https://media.example.org/nested.m3u8?private=1','https://cdn.example.org/from-player.m3u8?private=1'];
        performance.getEntriesByType=()=>{
          window.timingReads++;
          return window.playlists.map(name=>({name,initiatorType:'fetch',startTime:performance.now()}));
        }""")
    click('reviewHls')
    until(lambda:js("return $('hlsInfo').textContent.includes('412')"))
    assert js("return $('hlsInfo').textContent.includes('Redetect') && $('selectHls').disabled && window.timingReads===2")
    click('redetect')
    until(lambda:js("return $('hlsSource').options.length===2"))
    assert js("return $('reviewHls').textContent==='Check 1080p' && !$('hlsInfo').textContent.includes('unconfirmed')")
    assert js("return $('hlsSource').options[1].text.includes('Playback') && !root.textContent.includes('private=1')")
    assert js("return $('note').textContent.includes('Playback')")
    clickNode('#hlsSource option[value="1"]')
    assert js("return $('hlsInfo').textContent.includes('unconfirmed') && $('reviewHls').textContent==='Find qualities'")
    assert net.requests[start+2:]==[listed]
    click('reviewHls')
    until(lambda:js("return !$('hlsVariants').hidden"))
    assert net.requests[start+2:]==[listed,played]
    assert js("return window.timingReads===3 && $('selectHls').disabled")
    js("window.playlists.unshift('https://cdn.example.org/another.m3u8')")
    click('redetect')
    until(lambda:js("return $('hlsSource').options.length===3"))
    assert js("return $('hlsSource').selectedIndex===2 && $('hlsVariants').hidden")
    assert net.requests[start+2:]==[listed,played]
    clickNode('#hlsSource option[value="0"]')
    net.files[listed]=TRACK
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    page=js("return location.href")+'\n'
    def identity(source):
        return 'web'+hashlib.sha256((page+source).encode()).hexdigest()[:61]
    assert js("return window.reviewIds")==[identity(''),identity('hls\n'+played),identity('')]
    js("history.pushState(null,'','/web/another')")
    until(lambda:js("return $('hlsSource').options.length===1 && $('selectHls').disabled"))
    # The fixture exposes only markup. Firefox must not issue a preload request.
    before=net.requests.copy()
    js("""for(const href of ['https://media.example.org/nested.m3u8?private=1',
        'https://cdn.example.org/middle.m3u8','https://cdn.example.org/middle.m3u8#again',
        'https://cdn.example.org/previews/item.m3u8','https://cdn.example.org/test.mp4',
        'http://cdn.example.org/plain.m3u8','https://127.0.0.1/local.m3u8']){
          const link=document.createElement('link');
          Object.assign(link,{media:'not all',rel:'preload',as:'fetch',href});
          document.head.append(link);
        }""")
    until(lambda:js("return $('hlsSource').options.length===2"))
    assert js("return $('reviewHls').textContent==='Check 1080p' && $('results').children.length===1 && $('results').firstElementChild===$('hls')")
    js("""document.querySelector('script[type="application/json"]').remove();
        document.querySelector('link[href*="nested.m3u8"]').remove()""")
    until(lambda:js("return $('hlsSource').options.length===1 && $('hlsInfo').textContent.includes('preload')"))
    assert js("return $('hlsInfo').textContent.includes('unconfirmed') && $('reviewHls').textContent==='Find qualities'")
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket);return !row?.token")
    js("window.playlists=['https://cdn.example.org/middle.m3u8','https://cdn.example.org/from-player.m3u8?private=1']")
    click('redetect')
    until(lambda:js("return $('hlsSource').options.length===2 && $('hlsSource').options[1].text.includes('Playback')"))
    js("""document.querySelector('video').dataset.setup=JSON.stringify({
        sources:{hls:{url:'https://media.example.org/list.m3u8',height:720,
          fallback:'https://fallback.example.org/alt.m3u8?private=1'}},
        fallback:'https://cdn.example.org/unrelated.m3u8'})""")
    until(lambda:js("return $('hlsSource').options.length===4"))
    assert js("""const options=$('hlsSource').options;
        return options[0].text.includes('720p') && options[1].text==='Unknown quality · fallback.example.org'
            && !root.textContent.includes('private=1')""")
    assert net.requests==before
    print('PASS · nested stream settings, preload links, 412, explicit playback lookup, duplicate and stale URL exclusion')

def check_player_lists(js,click,clickNode,net):
    before=net.requests.copy()
    js("""document.querySelector('a').remove();
        const node=document.querySelector('script[type="application/json"]');
        const preview={sources:[{url:'https://other.example.org/item.mp4',height:240},
            {url:'https://other.example.org/item.m3u8',height:240}]};
        node.textContent=JSON.stringify({related:[preview],recommendations:[preview],
          ads:{mediaDefinitions:preview.sources},other:{remote:true,...preview},
          player:{sources:[{url:'https://cdn.example.org/main.mp4',height:720}]}})""")
    click('toggle')
    until(lambda:js("return $('results').textContent.includes('main.mp4') && !$('rights').disabled"))
    assert js("return $('results').children.length===1 && $('hls').hidden && !$('report').textContent.includes('240p')")
    js("""const base=document.createElement('base');
        base.href='https://media.example.org/dir/';
        document.head.append(base);
        document.querySelector('script[type="application/json"]').textContent=JSON.stringify({
          files:{progressive:[{url:'video.mp4',height:720}],hls:{cdns:{
            one:{url:'../list.m3u8'},two:{url:'https://mirror.example.org/alt.m3u8'}}}},
          sources:{standard:{h264:[{url:'main.m3u8',height:1080},{url:'../list.m3u8'},
            {url:'remote.m3u8',remote:true}],av1:[{url:'skip.m3u8'}]}}
        });
        const link=document.createElement('link');
        Object.assign(link,{media:'not all',rel:'preload',as:'fetch',type:'application/vnd.apple.mpegurl',
            href:'https://hint.example.org/playlist'});
        document.head.append(link)""")
    until(lambda:js("return $('results').textContent.includes('video.mp4') && !$('reviewHls').disabled"))
    assert js("""let row;GM_getTabs(t=>row=t.one.tubePocket);
        return row.best.url==='https://media.example.org/dir/video.mp4' && row.info.site===location.hostname""")
    assert js("""const choices=$('hlsSource');
        return choices.options.length===4 && choices.options[0].text.startsWith('1080p') &&
          choices.textContent.includes('mirror.example.org') && choices.textContent.includes('hint.example.org')""")
    clickNode('#hlsSource option[value="3"]')
    assert js("return $('hlsInfo').textContent.includes('unconfirmed')")
    clickNode('#hlsSource option[value="0"]')
    assert before==net.requests
    selected='https://media.example.org/dir/main.m3u8'
    net.files[selected]=TRACK
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    assert net.requests==before+[selected]
    js("""document.querySelector('base').remove();
        document.querySelector('link[rel=preload]').remove();
        document.querySelector('script[type="application/json"]').textContent=
          'const sources = [{"url":"https://cdn.example.org/assigned.mp4","height":720}];'""")
    until(lambda:js("return $('results').textContent.includes('assigned.mp4') && $('hls').hidden"))
    print('PASS · related JSON exclusion, relative media, file lists, codec maps, mirrors and typed preload')

def check_player_formats(js,net):
    before=net.requests.copy()
    cdn='https://cdn.example.org/'
    def show(settings,filename,heights):
        literal=settings if isinstance(settings,str) else json.dumps(settings)
        js("""document.querySelector('script[type="application/json"]').textContent="""+json.dumps(literal))
        until(lambda:js("return $('results').textContent.includes("+json.dumps(filename)+")"))
        row=js("let row;GM_getTabs(t=>row=t.one.tubePocket);return row")
        assert row and row['info']['heights']==heights,row
        assert js("return root.querySelectorAll('#results article:not(#hls)').length===1 && !root.textContent.includes('sig=private')")
        return row
    choices=[dict(filename=cdn+'small.mp4',name='480p'),dict(filename=cdn+'main.mp4?sig=private',quality=1080),
             dict(filename=cdn+'list.m3u8',name='720p'),dict(filename=cdn+'remote.mp4',quality=2160,remote=True)]
    row=show('var Encodings = '+json.dumps(choices)+';\nwindow.executed=true;', 'main.mp4',[1080,480])
    assert row['best']['url']==cdn+'main.mp4?sig=private'
    assert js("return !window.executed && $('hlsSource').options.length===1 && $('hlsSource').options[0].text.startsWith('720p')")
    clip=dict(url=cdn+'unrelated.mp4',height=2160)
    show('window.encodings = '+json.dumps([dict(filename=cdn+'assigned.m4v',name='1080p')])+';',
         'assigned.m4v',[1080])
    show(dict(related=dict(encodings=choices),player=dict(encodings=[dict(url=cdn+'nested.webm',name='720p')])),
         'nested.webm',[720])
    assert js("return $('hls').hidden")
    tracks={'auto':[dict(type='application/x-mpegURL',url=cdn+'manifest?sig=private')],
            '720':[dict(url=cdn+'medium.mp4')],'1080p':[dict(type='video/mp4',url=cdn+'large.mp4')],
            '480':[dict(height=360,url=cdn+'low.mp4')],'ads':[clip],'4320':[None,dict(clip,remote=True)]}
    row=show(dict(qualities=tracks),'large.mp4',[1080,720,360])
    assert row['token'] and js("""return $('hlsSource').options.length===1 &&
        $('hlsSource').options[0].text.startsWith('Unknown quality')""")
    asset=dict(type='hd_mp4_video',status=2,url=cdn+'feature.mp4',height=1080,size=1572864)
    assets=[asset,dict(type='original',url=cdn+'original.m4v',display_name='720p'),
            dict(asset,**clip,status=1),dict(asset,**clip,display_name='Audio'),
            dict(asset,**clip,type='preview_video'),dict(asset,**clip,remote=True),
            dict(clip,type='preview'),dict(clip,type='storyboard'),dict(clip,type='still_image'),
            dict(asset,url=cdn+'ignore.bin',height=4320)]
    row=show(dict(assets=[dict(asset,**clip)],media=dict(assets=assets)),'feature.mp4',[1080,720])
    assert row['best']['sizeBytes']==1572864 and js("return $('results').textContent.includes('Listed size 1.5 MiB') && $('hls').hidden")
    show('const media = '+json.dumps(dict(assets=[dict(asset,url=cdn+'solo.mp4')]))+';', 'solo.mp4',[1080])
    assert net.requests==before
    print('PASS · encoding lists, quality maps and ready video assets, grouping, sizes and manual HLS privacy')

def check_origin(js,click,clickNode,queue,net):
    start=len(net.requests)
    listed='https://cdn.example.org/high.m3u8'
    original=net.files.copy()
    net.files[listed]=lambda:Response(b'private',412)
    js("""const base=document.createElement('base');
        base.href='https://other.example.org/media/';
        document.head.append(base)""")
    click('toggle')
    until(lambda:js("return !$('reviewHls').disabled && !$('originControl').hidden"))
    assert js("$('shareOrigin').click();return !$('shareOrigin').checked")
    click('reviewHls')
    until(lambda:js("return $('hlsInfo').textContent.includes('412')"))
    assert js("return $('hlsInfo').textContent.includes('Share') && $('originControl').textContent.includes('watch.example.org')")
    click('shareOrigin')
    assert net.requests[start:]==[listed] and js("return $('shareOrigin').checked && $('hlsInfo').textContent.includes('cdn.example.org')")
    net.origin='https://watch.example.org'
    net.files[listed]=MASTER
    net.files['https://cdn.example.org/mid.m3u8']=TRACK
    click('reviewHls')
    until(lambda:js("return !$('hlsVariants').hidden"))
    clickNode('#hlsVariant option[value="1"]')
    assert js("return $('hlsInfo').textContent.includes('audio.example.org')")
    click('checkHls')
    until(lambda:js("return !$('selectHls').disabled"))
    assert js("return $('hlsInfo').textContent.includes('cdn.example.org') && $('hlsInfo').textContent.includes('audio.example.org')")
    click('shareOrigin')
    assert js("return $('selectHls').disabled && $('hlsVariants').hidden")
    assert net.requests[start:]==[listed,listed,'https://cdn.example.org/mid.m3u8','https://audio.example.org/en.m3u8']
    click('shareOrigin')
    js("history.pushState(null,'',location.origin+'/web/new?private=1')")
    until(lambda:js("return !$('shareOrigin').checked && !$('reviewHls').disabled"))
    net.origin=None
    net.files=original
    click('reviewHls')
    until(lambda:js("return $('hlsInfo').textContent.includes('Encrypted')"))
    assert net.requests[start+4:]==[listed]
    assert 'watch.example.org' not in json.dumps(queue.config)
    print('PASS · per-page origin opt-in, approved hosts, changed consent and navigation')

def check_preload_log(js,click,queue,net):
    path=queue.debug_path
    def logged(count):
        until(lambda:path.exists() and len(path.read_text().splitlines())==count)
        return json.loads(path.read_text().splitlines()[-1])
    start=len(net.requests)
    preload='https://media.example.org/preloaded.m3u8'
    played='https://cdn.example.org/first.m3u8'
    alternative='https://cdn.example.org/alt.m3u8'
    net.files[preload]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=3,SUBTITLES="private"\nindex.m3u8\n'
    net.files[played]=lambda:Response(b'private',412)
    net.files[alternative]=MASTER.replace(b'BANDWIDTH=',b'PROGRAM-ID=1, NAME="private", BANDWIDTH=')
    js("""document.querySelector('script[type="application/json"]').remove();
        const v=document.querySelector('video');
        Object.defineProperty(v,'currentSrc',{value:'blob:https://example.org/private'});
        const link=document.createElement('link');
        Object.assign(link,{media:'not all',rel:'preload',as:'fetch',href:'https://media.example.org/preloaded.m3u8'});
        document.head.append(link);
        performance.getEntriesByType=()=>['first','alt'].map(file=>({
          name:'https://cdn.example.org/'+file+'.m3u8',initiatorType:'fetch',startTime:1}))""")
    click('toggle')
    until(lambda:js("return !$('reviewHls').disabled && $('hlsInfo').textContent.includes('preload')"))
    click('settings')
    click('debug')
    assert logged(1)['event']=='start'
    click('videos')
    click('reviewHls')
    log=logged(2)
    assert log['reason']=='unsupported_attribute' and log['attribute']=='SUBTITLES',log
    assert log['preload'] and not log['playback'] and log['tag']=='EXT-X-STREAM-INF' and log['line']==2
    assert not log['shareOrigin']
    assert js("return $('hlsInfo').textContent.includes('SUBTITLES') && $('hlsInfo').textContent.includes('line 2')")
    click('redetect')
    assert logged(3)['sources']==3
    until(lambda:js("return !$('pickPlayback').hidden && $('hlsSource').selectedIndex===0"))
    assert js("return $('pickPlayback').textContent.includes('#2')")
    click('pickPlayback')
    assert js("return $('hlsSource').selectedIndex===1 && $('selectHls').disabled && $('hlsInfo').textContent.includes('unconfirmed')")
    assert net.requests[start:]==[preload]
    assert logged(4)['trigger']=='playback'
    click('reviewHls')
    log=logged(5)
    assert log['source']==2 and log['playback'] and not log['preload'] and log['status']==412
    assert js("return !$('hlsInfo').textContent.includes('Redetect') && $('pickPlayback').textContent.includes('#3')")
    click('pickPlayback')
    assert net.requests[start:]==[preload,played]
    assert logged(6)['source']==3
    click('shareOrigin')
    assert logged(7)['event']=='site_sharing'
    net.origin='https://watch.example.org'
    click('reviewHls')
    log=logged(8)
    net.origin=None
    assert log['shareOrigin'] and log['source']==3 and log['result']=='qualities' and log['heights']==[1080,720,360]
    assert js("return $('pickPlayback').hidden && !$('hlsVariants').hidden && $('selectHls').disabled")
    assert net.requests[start:]==[preload,played,alternative]
    assert 'private' not in path.read_text() and 'example.org' not in path.read_text()
    assert js("return !$('hls').textContent.includes('private')")
    click('settings')
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())
    print('PASS · private attribute diagnostics, explicit playback choice and no repeated 412 prompt')

def check_troubleshooting(js,click,clickNode,queue,net):
    path=queue.debug_path
    def entries():
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    def logged(count):
        until(lambda:len(entries())==count)
        return entries()[-1]
    start=len(net.requests)
    high='https://cdn.example.org/high.m3u8'
    second='https://cdn.example.org/middle.m3u8'
    old=net.files.copy()
    net.files[high]=lambda:Response(MASTER,302,Location='https://elsewhere.example.org/private')
    net.files[second]=TRACK.replace(b'#EXTINF',b'#EXT-X-BYTERANGE:50@0\n#EXTINF')
    js("""const v=document.querySelector('video');
        Object.defineProperties(v,{currentSrc:{value:'blob:https://example.org/private'},videoHeight:{value:720}})""")
    click('toggle')
    until(lambda:js("return !$('reviewHls').disabled && $('report').textContent.includes('720p decoded')"))
    assert js("return !$('debug').checked && $('debugActive').hidden")
    assert js("$('debug').click();return $('debugActive').hidden")
    click('reviewHls')
    until(lambda:js("return $('hlsInfo').textContent.includes('302')"))
    assert not path.exists() and net.requests[start:]==[high]
    click('settings')
    click('debug')
    assert logged(1)['event']=='start'
    assert js("return !$('diagnostics').checked && !$('debugActive').hidden")
    click('videos')
    click('redetect')
    log=logged(2)
    assert log['event']=='redetect' and log['decoded']==720 and log['direct']==480 and log['sources']==4
    assert net.requests[start:]==[high]
    click('reviewHls')
    log=logged(3)
    assert log['status']==302 and log['reason']=='redirect' and log['height']==1080
    clickNode('#hlsSource option[value="1"]')
    assert logged(4)['event']=='choose_source'
    click('reviewHls')
    log=logged(5)
    assert log['tag']=='EXT-X-BYTERANGE' and log['line']==4 and log['source']==2
    assert js("return $('selectHls').disabled && $('hlsInfo').textContent.includes('EXT-X-BYTERANGE')")
    assert not any(s in path.read_text() for s in ['https:','example','private','Alternate sources','m3u8','50@0'])
    net.files[high]=lambda:Response(gzip.compress(TRACK,mtime=0),**{'Content-Encoding':'gzip'})
    clickNode('#hlsSource option[value="0"]')
    assert logged(6)['trigger']=='menu'
    click('reviewHls')
    log=logged(7)
    assert log['result']=='ready' and log['heights']==[1080] and log['segments']==1
    click('save')
    log=logged(8)
    assert log['event']=='submit_hls' and log['added']==1 and log['height']==1080
    job,=queue.waiting
    assert job['height']==1080 and job['hls'] and not job['url']
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    assert net.requests[start:]==[high,high,second,high]
    click('debugActive')
    assert js("return !$('debug').checked && $('debugActive').hidden")
    click('videos')
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    assert len(entries())==8
    js("""document.querySelector('script[type="application/json"]').remove();
        performance.getEntriesByType=()=>['high','middle'].map(file=>({
          name:'https://cdn.example.org/'+file+'.m3u8',initiatorType:'fetch',startTime:1}))""")
    until(lambda:js("return $('hls').hidden"))
    click('settings')
    click('debug')
    logged(9)
    click('videos')
    click('redetect')
    assert logged(10)['sources']==2
    clickNode('#hlsSource option[value="1"]')
    assert logged(11)['source']==2
    click('reviewHls')
    log=logged(12)
    assert log['playback'] and log['source']==2 and log['height'] is None and log['decoded']==720
    assert log['direct']==480 and log['tag']=='EXT-X-BYTERANGE' and log['line']==4
    net.files[second]=TRACK.replace(b'#EXTM3U',b'#EXTM3U\n#EXT-X-ALLOW-CACHE:YES')
    click('reviewHls')
    log=logged(13)
    assert log['result']=='ready' and log['height'] is None and log['heights']==[] and log['segments']==1
    assert js("return $('hlsInfo').textContent.includes('Unknown resolution') && !$('selectHls').disabled && $('save').disabled && !$('selectHls').checked")
    click('selectHls')
    assert logged(14)['override']
    click('save')
    log=logged(15)
    assert log['event']=='submit_hls' and log['height'] is None and log['added']==1
    assert log['playback'] and not log['preload']
    job,=queue.waiting
    assert job['hls'] and job['height'] is None and job['override'] and not job['tab']
    click('work')
    until(lambda:js("return $('entries').textContent.includes('Unknown height')"))
    with queue.guard:
        job.update(state='Downloading',segmentsDone=1,sample=dict(height=720,audio=True),hlsParallel=2)
        job['meter'].begin()
        job['meter'].average=1048576
    until(lambda:js("return $('entries').textContent.includes('First segment · 720p with audio')"))
    assert js("return $('entries').textContent.includes('1.0 MiB/s') && $('entries').textContent.includes('Up to 2 at a time')")
    with queue.guard:
        job['sample']=dict(height=None,audio=True)
    until(lambda:js("return $('entries').textContent.includes('First segment · audio detected, no video')"))
    assert js("return !$('entries').textContent.includes('720p')") and len(entries())==15
    queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
    click('settings')
    js("history.pushState(null,'','/web/later')")
    until(lambda:js("return !$('debug').checked && $('debugActive').hidden"))
    js("window.confirm=()=>true")
    click('clearDebug')
    until(lambda:not path.exists())
    path.write_text('other file')
    click('debug')
    until(lambda:js("return !$('debug').checked && $('debugStatus').textContent.includes('Logging stopped')"))
    assert path.read_text()=='other file'
    click('videos')
    js("document.querySelector('video').dataset.hlsUrl='https://cdn.example.org/high.m3u8';document.querySelector('video').dataset.height='1080'")
    until(lambda:js("return !$('hls').hidden && $('reviewHls').textContent==='Check 1080p'"))
    click('reviewHls')
    until(lambda:js("return !$('selectHls').disabled"))
    queue.debug_path=None
    click('settings')
    until(lambda:js("return $('debug').disabled && $('clearDebug').disabled && !$('debugUpgrade').hidden"))
    queue.debug_path=path
    net.files.update(old)
    print('PASS · local opt-in troubleshooting, response details, gzip 1080p, stop, navigation, clear and write failure')

def check_cards(js,click,clickNode,queue):
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected') && $('results').children.length"))
    count=js("return $('count').textContent")
    assert count=='0 selected' and js("return $('results').children.length===1"),count
    assert js("return $('results').textContent.includes('main-360p') && $('save').disabled")
    js("""document.body.insertAdjacentHTML('beforeend',
        '<video muted loop controls preload="none" src="https://cdn.example.org/other.mp4"></video>')""")
    until(lambda:js("return $('results').children.length===2"))
    assert js("return $('all').disabled && $('save').disabled")
    clickNode('#results article input')
    assert js("return $('save').textContent==='Download 1' && !$('save').disabled")
    js("document.querySelector('video').src='https://cdn.example.org/replaced-360p.mp4'")
    until(lambda:js("return $('results').textContent.includes('replaced-360p') && $('save').disabled"))
    clickNode('#results article input')
    clickNode('#results article:last-child input')
    click('save')
    until(lambda:len(queue.waiting)==2)
    assert [job['minimum'] for job in queue.waiting]==[360,1] and queue.config['minimum']==720
    queue.action(dict(op='clearQueue',tickets=[j['ticket'] for j in queue.waiting]))
    print('PASS · preview cards, independent players and individual quality overrides')

def check_mixed_sources(js, click):
    js("""window.heightNow=0;
        const active=document.querySelectorAll('video')[1];
        Object.defineProperties(active,{currentSrc:{value:'blob:https://example.org/private'},
          videoHeight:{get:()=>window.heightNow}})""")
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected') && $('results').children.length===2 && !$('hls').hidden"))
    assert js("return $('player').hidden && $('player').textContent.includes('HLS listed') && !$('player').textContent.includes('decoded')")
    click('sizing')
    assert js("return !$('player').hidden")
    js("window.heightNow=1080")
    click('redetect')
    until(lambda:js("return $('report').textContent.includes('1080p decoded')"))
    summary,report=js("return [$('player').innerText,$('report').textContent]")
    assert js("return $('results').textContent.includes('360p') && $('results').textContent.includes('Below your '+$('minimum').value+'p minimum') && $('save').disabled")
    js("""const tabs=window.GM_getTabs;
        window.GM_getTabs=cb=>tabs(({one})=>cb({
            idle:{tubePocket:{...one.tubePocket,playerMax:0,token:'d'.repeat(32)}},one
        }))""")
    start_independent_review(js,click,until)
    click('collect')
    assert js("return $('cleanup').hidden"),(summary,report,'high playback offered for cleanup')
    assert '1080p decoded' in summary and 'Highest direct file · 360p' in summary,summary
    assert 'Player 1 · no current source' in report and 'Player 2 · blob · 1080p decoded' in report,report
    assert 'HLS' in report and 'Remote list not loaded' in report and 'Open Graph · 360p (label)' in report,report
    assert not any(s in report.lower() for s in ['example','clip','private','field study']),report
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket);return row.info.heights")==[360]
    assert js("return $('save').disabled && !root.querySelector('.quality select')")
    click('backToPage')
    until(lambda:js("return !$('player').hidden && $('results').children.length===2 && !$('hls').hidden"))
    # The same page is eligible for low-quality cleanup only below the minimum.
    for height in (720,480):
        js(f"window.heightNow={height};document.querySelectorAll('video')[1].dispatchEvent(new Event('resize'))")
        until(lambda:js(f"return $('player').textContent.includes('{height}p decoded')"))
        assert js("return $('results').textContent.includes('360p') && $('save').disabled")
        click('collect')
        assert js("return $('cleanup').hidden")==(height==720)
        if height==720:
            click('backToPage')
            until(lambda:js("return $('results').children.length===2 && !$('hls').hidden"))
    # Playback improves after collection. The receiving tab must check again.
    js("""window.confirm=()=>true;
        window.heightNow=1080;
        const send=window.GM_xmlhttpRequest;
        window.GM_xmlhttpRequest=opts=>{
            const done=opts.onload;
            if(JSON.parse(opts.data).op==='tabState'){
                opts.onload=reply=>{done(reply);window.checkedTab=true};
            }
            send(opts);
        }""")
    click('prune')
    until(lambda:js("return window.checkedTab"))
    assert js("return !window.closeCalls")
    click('sizing')
    print('PASS · per-player decoded heights, metadata files and low-quality cleanup')

def check_redetect(js, click, clickNode):
    js("""window.mediaCalls=0;
        for(const name of ['play','load']) HTMLMediaElement.prototype[name]=()=>{window.mediaCalls++};
        const original=window.fetch;
        window.fetch=(url,opts)=>{
          if(url===location.origin+'/queue') return original(url,opts);
          window.mediaCalls++;
          throw Error('Unexpected page lookup');
        }""")
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected') && $('results').children.length===2 && !$('hls').hidden"))
    assert js("return $('player').textContent.includes('1440p, 1080p, 720p, 480p, 360p')"),'deferred player labels'
    assert js("return $('save').disabled && $('results').textContent.includes('480p') && $('results').textContent.includes('Below your '+$('minimum').value+'p minimum')")
    click('redetect')
    until(lambda:js("return $('note').textContent.includes('No change')"))
    assert js("return !$('detection').open")
    clickNode('#detection summary')
    assert js("return $('detection').open")
    report=js("return $('report').textContent")
    assert 'HLS' in report and 'Link' in report and '480p' in report and 'filename' in report,report
    assert not any(s in report.lower() for s in ['private','example','https','sample','demo','?','/']),report
    # A lazy player declares variants without assigning src or playing anything.
    js("""document.querySelector('a').remove();
        const v=document.querySelector('video');
        v.dataset.setup='{}';
        v.setAttribute('data-sources', JSON.stringify([
          {src:'https://media.example.org/high.mp4',height:1080},
          {src:'https://media.example.org/middle.mp4',height:720}
        ]))""")
    until(lambda:js("return !!root.querySelector('.quality select') && !$('save').disabled"))
    clickNode('.quality option[value="720"]')
    clickNode('#results article input')
    js("""const v=document.querySelector('video');
        v.dataset.sources=v.dataset.sources.replace('middle','updated')""")
    until(lambda:js("return $('results').textContent.includes('updated.mp4')"))
    # Browser properties can change without an attribute change or media event.
    js("""const v=document.querySelector('video');
        window.testHeight=1080;
        window.testSrc='blob:https://example.org/private';
        Object.defineProperties(v,{currentSrc:{get:()=>window.testSrc},
          videoHeight:{get:()=>window.testHeight}})""")
    click('redetect')
    until(lambda:js("return $('report').textContent.includes('blob') && $('report').textContent.includes('1080p decoded')"))
    assert js("return !$('report').textContent.includes('example') && !$('report').textContent.includes('HLS')")
    click('redetect')
    until(lambda:js("return $('note').textContent.includes('No change')"))
    assert js("return root.querySelector('.quality select').value==='720' && !root.querySelector('#results input').checked")
    js("window.testHeight=1440;document.querySelector('video').dispatchEvent(new Event('resize'))")
    until(lambda:js("return $('report').textContent.includes('1440p decoded')"))
    js("window.testSrc='https://media.example.org/current.mp4'")
    click('redetect')
    until(lambda:js("return $('note').textContent.includes('Updated sources')"))
    assert js("return root.querySelector('.quality select').value==='720' && !root.querySelector('#results input').checked")
    assert js("return $('save').disabled && !window.mediaCalls && document.querySelector('video').paused")
    start_independent_review(js,click,until)
    click('collect')
    assert js("return $('redetect').hidden && $('detection').hidden && !$('refreshTabs').hidden")
    assert js("return $('results').children.length===1 && $('results').textContent.includes('current.mp4')")
    assert js("return $('results').textContent.includes('1440p')")
    print('PASS · pre-playback discovery, passive redetection, labels and fresh tab data')

def check_player_qualities(js, click, clickNode):
    click('toggle')
    until(lambda:js("return $('online').textContent.startsWith('Connected')"))
    summary=js("return [$('note').textContent,$('results').textContent]")
    assert 'HLS' in summary[1] and 'No direct video' in summary[0],summary
    assert js("return $('results').children.length===1 && $('results').firstElementChild===$('hls')")
    assert js("return $('save').disabled && sessionStorage.registered==='empty'")
    assert js("return $('player').textContent.includes('1080p, 720p, 480p, 240p') && $('player').hidden")
    click('sizing')
    assert js("return !$('player').hidden")
    click('sizing')
    assert js("return $('player').hidden")
    assert js("return !$('player').textContent.includes('4320') && !root.textContent.includes('key=private')")
    click('redetect')
    until(lambda:js("return $('note').textContent.includes('No change')"))
    assert js("return $('report').textContent.includes('Quality controls') && $('save').disabled")
    # A separate genuine small file does not make the whole tab low quality.
    js("""const v=document.querySelector('video');
        v.src='https://cdn.example.org/360p.mp4';
        v.textContent='Fallback 1080p'""")
    until(lambda:js("return $('results').textContent.includes('360p') && $('results').textContent.includes('Below your '+$('minimum').value+'p minimum')"))
    start_independent_review(js,click,until)
    click('collect')
    assert js("return $('results').children.length===1 && $('cleanup').hidden")
    click('backToPage')
    until(lambda:js("return $('player').hidden && $('results').children.length===2 && !$('hls').hidden"))
    # The decoded frame height is stronger evidence than the filename.
    js("""const v=document.querySelector('video');
        Object.defineProperties(v,{videoHeight:{value:720},currentSrc:{value:v.src}});
        v.dispatchEvent(new Event('loadedmetadata'))""")
    until(lambda:js("return $('results').textContent.includes('720p') && !$('save').disabled"))
    js("""const tag=document.createElement('script');
        tag.type='application/json';
        tag.textContent=JSON.stringify({sources:[
          {quality:1080,videoUrl:'https://cdn.example.org/full.mp4?key=private'},
          {label:'360p',file:'https://cdn.example.org/360p.mp4'},
          {height:480,src:'https://cdn.example.org/small.webm'},
          {quality:2160,format:'hls',videoUrl:'https://cdn.example.org/stream.mp4'},
          {quality:1440,remote:true,videoUrl:'https://cdn.example.org/lookup.mp4'},
          {quality:4320,src:'http://cdn.example.org/plain.mp4'}
        ]});
        document.body.append(tag)""")
    until(lambda:js("return $('results').textContent.includes('full.mp4')"))
    assert js("return $('results').children.length===2 && !$('hls').hidden && !$('save').disabled && !root.textContent.includes('key=private')")
    assert js("return $('results').textContent.includes('Player list · ')")
    assert js("let row;GM_getTabs(t=>row=t.one.tubePocket); return row.info.heights")==[1080,720,480]
    assert js("return [...root.querySelector('.quality select').options].map(o=>o.value)")==['','720','480']
    clickNode('.quality option[value="480"]')
    assert js("return $('save').disabled && !root.querySelector('#results article:not(#hls) input').disabled")
    clickNode('.quality option[value="720"]')
    assert js("return $('results').textContent.includes('Player · ') && $('results').textContent.includes('720p')")
    js("document.querySelector('button[data-quality=\"240\"]').dataset.quality='144'")
    until(lambda:js("return $('player').textContent.includes('144p') && !$('player').textContent.includes('240p')"))
    js("""document.body.insertAdjacentHTML('beforeend','<ul class="quality-options"><li>540p</li></ul>')""")
    until(lambda:js("return $('player').textContent.includes('540p')"))
    assert js("return root.querySelector('.quality select').value==='720'")
    click('collect')
    assert js("return $('results').children.length===1 && $('player').hidden && $('cleanup').hidden")
    print('PASS · playback labels, preview exclusion and direct player sources')

def check_tab_refresh(js, click, clickNode):
    js(f"""
      window.testTabIds=['one','two','skip'];
      for (const [key,id] of [['one','a'],['two','b'],['skip','d'],['three','c'],['copy','c']]) {{
        const best={{height:1080,ext:'mp4',url:'https://video.{HOSTS['sb_cdn']}/high.mp4'}};
        const alternates=id==='a'?[{{...best,height:720,url:'https://video.{HOSTS['sb_cdn']}/alt.mp4'}},
            {{...best,height:480,url:'https://video.{HOSTS['sb_cdn']}/low.mp4'}}]:[];
        GM_setValue('mockTab-'+key,{{tubePocket:{{
          token:(key==='copy'?'f':id).repeat(32),page:location.origin+'/'+id+'/video/title',
          info:{{id,title:id}},best,alternates
        }}}});
      }}
    """)
    def cards():
        return js("""return Array.from($('results').children, card=>[
          card.querySelector('label span').firstChild.data,card.querySelector('input').checked,
          card.querySelector('.quality select')?.value || ''
        ])""")
    start_independent_review(js,click,until)
    click('collect')
    clickNode('.quality option[value="720"]')
    clickNode('#results article:last-child input')
    assert cards()==[['a',True,'720'],['b',True,''],['d',False,'']],cards()
    js("window.firstCheck=$('results').firstChild.querySelector('input');window.firstCheck.focus()")
    clickNode('#results article:first-child input')
    assert cards()==[['b',True,''],['a',False,'720'],['d',False,'']],cards()
    assert js("return root.activeElement===window.firstCheck && firstCheck.isConnected")
    clickNode('#results article:nth-child(2) input')
    assert cards()==[['a',True,'720'],['b',True,''],['d',False,'']],cards()
    assert js("return root.activeElement===window.firstCheck && firstCheck.isConnected")
    clickNode('.quality option[value="480"]')
    assert cards()==[['b',True,''],['a',False,'480'],['d',False,'']],cards()
    assert js("return root.activeElement===$('results').children[1].querySelector('.quality select') && getComputedStyle($('results').children[1].querySelector('.exclusion')).color==='rgb(255, 229, 168)'")
    clickNode('#results article:nth-child(2) input')
    assert cards()==[['a',True,'480'],['b',True,''],['d',False,'']],cards()
    clickNode('.quality option[value="720"]')
    assert cards()==[['a',True,'720'],['b',True,''],['d',False,'']],cards()
    js("window.testTabIds=['three','skip','one','copy']")
    expected=[['a',True,'720'],['d',False,''],['c',False,'']]
    for _ in range(2):
        click('refreshTabs')
        assert cards()==expected,cards()
        assert js("return $('save').textContent==='Download 1'")
    js("""
      const tab=GM_getValue('mockTab-one');
      tab.tubePocket.alternates=[];
      GM_setValue('mockTab-one',tab);
    """)
    click('refreshTabs')
    assert js("return $('save').disabled && $('results').textContent.includes('Quality unavailable')")
    clickNode('.quality option[value=""]')
    assert js("return $('save').textContent==='Download 1'")
    js(f"""
      const tab=GM_getValue('mockTab-one');
      Object.assign(tab.tubePocket,{{versions:true,alternates:[{{...tab.tubePocket.best,url:'https://video.{HOSTS['sb_cdn']}/other.mp4'}}]}});
      tab.tubePocket.info.heights=[1080];
      GM_setValue('mockTab-one',tab);
    """)
    click('refreshTabs')
    clickNode('.quality option[value="file-1"]')
    assert cards()[0]==['a',True,'file-1'],cards()
    js("""
      window.testTabIds=Array.from({length:251},(_,i)=>'many'+i);
      for(const id of testTabIds) GM_setValue('mockTab-'+id,{tubePocket:{info:{id}}});
    """)
    before=cards()
    click('refreshTabs')
    assert cards()==before and js("return $('note').textContent.includes('250')")
    js("window.testTabIds=[]")
    click('refreshTabs')
    assert not cards() and js("return $('save').disabled")
    click('backToPage')
    assert js("return $('refreshTabs').hidden")
    js("delete window.testTabIds")

def prepare_paired(web,tmp):
    checkout=tmp/'paired-checkout'
    private=pairing_fixture(checkout,web.key)
    result=prepare_cli(checkout)
    assert result.returncode==0,result.stderr
    script=private/'TubePocket.user.js'
    exact,before=script.read_bytes(),script.stat().st_mtime_ns
    result=prepare_cli(checkout)
    assert result.returncode==0,result.stderr
    web.exact_script=script.read_bytes()
    assert web.exact_script==exact and script.stat().st_mtime_ns==before
    assert (private/'key').read_text()==web.key
    return private


def check_filename_fallback(js,click,clickNode,web,request,url,tmp):
    before=web.queue
    source=tmp/'test.mp4'
    root=tmp/'filename-fallback'
    library=root/'output'
    library.mkdir(parents=True)
    # Queue history and session live beside prefs under fixed filenames.
    web.queue=q=pocket.Queue(library,lambda j,d,p:shutil.copyfile(source,d),
                             prefs=root/'settings.json')
    assert not (q.paused or q.pending or q.history)
    q.action(dict(op='settings',rights=True,dock='right',embeddingMode='off',metadata=False))
    calls=[]
    action=q.action
    def record(data):
        calls.append(data)
        return action(data)
    q.action=record

    def edit(pattern):
        field=js("const n=$('pattern');n.select();return n")
        request('/element/'+next(iter(field.values()))+'/value',{'text':pattern})
        assert js("return $('pattern').value")==pattern

    def preview():
        return js("return root.querySelector('.preview:not([hidden]) summary code')?.textContent")

    example='{author||site} - {title}'
    optional='{title}{? ({date})}'
    try:
        for case,pattern,expected in (
            ('present',example,'Nora - Trail.mp4'),
            ('absent',example,'127.0.0.1 - Trail.mp4'),
            ('blank',example,'127.0.0.1 - Trail.mp4'),
            ('spaced',example,'Nora Lane - Trail.mp4'),
            ('tags','{tags||site} - {title}','127.0.0.1 - Trail.mp4'),
            ('zero','{views||author} - {title}','0 - Trail.mp4'),
            ('unknown','{author||genre} - {title}','Unknown - Trail.mp4'),
            ('legacy','{author} - {title}','Unknown - Trail.mp4'),
            ('dated',optional,'Trail (1973-03-01).mp4'),
            ('undated',optional,'Trail.mp4'),
        ):
            output=library/case
            output.mkdir()
            action(dict(op='settings',folder=str(output)))
            started=len(calls)
            request('/url',{'url':url+'/fallback'+case+'/video/trail'})
            until(lambda:js("return typeof window.openPocket==='function'"))
            click('toggle')
            until(lambda:js("return !$('save').disabled && !!root.querySelector('.preview code')"))
            if case=='present':
                from browser_views import layout_panel
                for width in (332,431,560):
                    layout_panel(js,width,620)
                    spacing=js("""const summary=root.querySelector('.preview:not([hidden]) summary'),
                        range=document.createRange();
                        range.selectNodeContents(summary.firstChild);
                        const label=range.getBoundingClientRect(),file=summary.querySelector('code').getBoundingClientRect();
                        return [file.left-label.right,file.top-label.bottom,summary.scrollWidth-summary.clientWidth]""")
                    horizontal,vertical,overflow=spacing
                    assert (horizontal>=6 or vertical>=3) and overflow<=1,(width,spacing)
                click('settings')
                assert js("return !$('folder').hidden && $('folder').value")==str(output)
                click('videos')
            if not js("return $('options').open"):
                click('editFilename')
            if case=='dated':
                edit('{title} ({date})')
                js("const input=$('pattern');input.setSelectionRange(7,input.value.length,'backward');")
                click('makeOptional')
                assert js("""return [$('pattern').value,$('pattern').selectionStart,
                    $('pattern').selectionEnd,$('pattern').selectionDirection,
                    root.activeElement===$('pattern')]""")==[optional,9,18,'backward',True]
                assert js("return $('patternPreview').querySelector('code').textContent")==expected
                until(lambda:q.config['pattern']==optional and js("return $('saved').textContent==='Saved'"))
                clickNode('#options summary')
                click('editFilename')
                assert js("return $('pattern').value")==optional
            elif case=='undated':
                assert js("return $('pattern').value")==optional
                assert js("return root.querySelector('.preview small').textContent")=='Optional fields omitted · {date}'
            else:
                edit(pattern)
            assert preview()==expected,(case,preview(),expected)
            until(lambda:q.config['pattern']==pattern and js("return $('saved').textContent==='Saved'"))
            if case in ('unknown','legacy'):
                unavailable='{author}, {genre}' if case=='unknown' else '{author}'
                assert js("return root.querySelector('.preview small').textContent")=='Unavailable · '+unavailable
            if case=='present':
                for bad in ('{title} {author|site}', '{title} {author||}', '{title} {author||site||}',
                            '{title} {author||path}', '{title} {path||site}', '{title}{? {?{date}}}'):
                    edit(bad)
                    assert preview()=='Check the filename pattern',(bad,preview())
                    until(lambda:js("return $('saved').textContent==='Unsaved' && "
                                    "!$('patternError').hidden && $('pattern').getAttribute('aria-invalid')==='true' && "
                                    "$('save').disabled"))
                    assert q.config['pattern']==example
                assert not any(data.get('pattern')==bad for data in calls[started:])
                js("$('nameLimit').value='64';$('nameLimit').dispatchEvent(new Event('input'));")
                until(lambda:q.config['nameLimit']==64)
                assert q.config['pattern']==example
                assert js("return $('pattern').value")==bad
                edit(pattern)
                until(lambda:js("return $('saved').textContent==='Saved'"))
                assert preview()==expected
            assert not any('info' in data or 'rows' in data for data in calls[started:])
            count=len(q.history)
            click('save')
            try:
                until(lambda:len(q.history)>count or bool(q.failed))
            except AssertionError as exc:
                raise AssertionError((case,js("return $('note').textContent"),
                                      [data['op'] for data in calls[started:]],q.paused,q.browser_hold)) from exc
            saved=q.history[0]
            assert saved['filename']==expected,(case,saved)
            assert (output/expected).read_bytes()==source.read_bytes()
            submitted,=[data for data in calls[started:] if data['op']=='submit']
            item,=submitted['rows']
            if case in ('absent','blank'):
                assert item['info'].get('author','')==('\u0085' if case=='blank' else '')
            if case=='tags':
                assert item['info']['tags']==['\u0085','\u0085\u0085']
        assert len(q.history)==10
        print('PASS · Firefox pattern actions and validation, local previews and ten verified helper filenames')
    finally:
        web.queue=before


def check_unified(js,click,clickNode,web,net,request,url,tmp,capture,queue_mouse):
    from urllib.parse import quote
    prior=web.queue
    before=len(net.requests),len(net.probes),len(net.sent)
    web.queue=q=pocket.Queue(tmp/'unified')
    q.action(dict(op='settings',rights=True))
    page=f'https://{HOSTS["xh"]}/videos/fixture-xhA1234'
    digest=hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
    # Earlier stream-only tabs used a separate HLS identity for the same page.
    ident='web'+hashlib.sha256((page+'\nhls').encode()).hexdigest()[:61]
    base='https://media.example.org/unified-'
    master=base+'master.m3u8'
    net.files[master]=b'''#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1920x1080
unified-high.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=50,RESOLUTION=1280x720
unified-mid.m3u8
'''
    net.files[base+'high.m3u8']=net.files[base+'mid.m3u8']=TRACK
    album=dict(title='Album',tags=['Music'])
    q.restore_session(dict(version=1,paused=True,completed=[],choices=[
        dict(id=ident,sourcePage=page,sourceId='src'+digest,height=720,title='Old name',
             fixedQuality=True,playlistMeta=album,editedTags=['Edited'])]))
    info={'@type':'VideoObject','url':page,'author':'Artist','uploader':'Channel',
          'datePublished':'1973-03-01','uploadDate':'2020-01-05','keywords':['Song'],
          'thumbnailUrl':base+'cover.jpg'}
    html=(f'<link rel="canonical" href="{page}"><title>Time</title><script type="application/ld+json">'+
          json.dumps(info)+'</script><script>window.initials='+json.dumps(dict(
          videoModel=dict(idHashSlug='xhA1234',sources={'1080p':base+'1080.mp4','hls':master})))+'</script>')
    def visit(href,players=False):
        expected='/web/provider-unified'+('single' if href==page else 'home')
        request('/url',{'url':url+expected+'#'+quote(href,safe='')})
        until(lambda:js("return location.pathname==='"+expected+"' && typeof window.openPocket==='function'"))
        if players:
            js("""document.head.insertAdjacentHTML('beforeend',
                '<meta property="og:video" content="https://media.example.org/clip-360p.mp4">');
                document.body.insertAdjacentHTML('beforeend',
                '<video data-src="https://media.example.org/unified-master.m3u8"></video>'+
                '<video data-src="blob:preview"></video>')""")
        js("return window.openPocket()")
        until(lambda:js("return root && $('rights').checked"))
    try:
        started,release=threading.Event(),threading.Event()
        def delayed_page(*args,**kwargs):
            started.set()
            assert release.wait(12)
            return html
        with patch.object(pocket.discovery,'read',side_effect=delayed_page) as read:
            visit('https://example.org/home')
            capture('empty-review')
            assert js("""return $('editReviewTags').disabled && !$('editReviewTagsHelp').hidden &&
                !$('options').checkVisibility() && $('reviewFilterButton').disabled &&
                !$('reviewDefaults').offsetHeight""")
            click('editFilename')
            assert js("return $('options').open && root.activeElement===$('pattern')")
            clickNode('#options summary')
            click('work')
            try:
                click('reviewPending')
                assert started.wait(5)
                assert js("""const note=$('savedReviewMessage'),cancel=$('cancelSavedReview');
                    return !root.querySelector('dialog[open]') && !document.querySelector(':modal') &&
                      note.checkVisibility() && note.textContent.includes('0/1 reviewed') &&
                      note.getBoundingClientRect().bottom<=$('queue').getBoundingClientRect().top &&
                      root.querySelector('section').contains(cancel) && cancel.checkVisibility() &&
                      $('reviewPending').disabled && !$('pause').disabled""")
                assert js("return !$('results').children.length && !window.submits")
                capture('saved-review-progress')
            finally:
                release.set()
            until(lambda:js("return !$('pasteGroup').disabled && $('note').textContent.startsWith('Reviewed')"))
            assert read.call_count==1,js("return $('results').textContent")
            click('editReviewTags')
            js("$('reviewTagForm').querySelector('textarea').value='draft'")
            click('editFilename')
            assert js("return !$('reviewTags').open && $('options').open")
            click('editReviewTags')
            assert js("""return $('reviewTags').open && !$('options').open &&
                $('reviewTagForm').querySelector('textarea').value==='draft' &&
                $('reviewDefaults').scrollWidth<=$('reviewDefaults').clientWidth""")
            clickNode('#reviewTags summary')
            assert js("""const card=$('results').querySelector('article');
                const select=card.querySelector('.quality select');
                return [select.value,[...select.options].map(o=>o.value),card.querySelector('.item input').checked,
                   [...card.querySelectorAll('.tagText')].map(t=>t.textContent),submits]""")==[
                   '720',['','1080','720'],False,['Edited'],0]
            clickNode('#results .item input')
            assert js("return $('save').textContent")== 'Download 720p'
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert job['id']==ident and job['height']==720 and job['fixedQuality'] and job['fixedAudio'] is None
            assert job['hls'].variant.urls==(base+'mid.m3u8',)
            assert job['info']['tags']==['Edited'] and job['info']['playlist']=='Album'
            assert job['info']['published']=='1973-03-01' and job['info']['uploaded']=='2020-01-05'
            with q.guard:
                q.waiting.remove(job)
                job.update(expires=q.clock(),segmentsDone=job['hls'].segments)
                q.finish(job,'Explicit quality or audio unavailable')
            visit('https://example.org/home')
            click('work')
            # Waiting and active tickets now have the same source control.
            until(lambda:js("return $('entries').querySelector('.queueActions button:last-child')?.textContent==='Restart'"))
            assert js("""const link=$('entries').querySelector('a.viewVideo');
                return [link.href,link.target,link.rel,!!$('entries').querySelector('.meter'),
                    $('entries').querySelector('.queueActions button:last-child').textContent]""")==[
                        page,'_blank','noopener noreferrer',False,'Restart']
            js("""window.copiedPages=[];
                  Object.defineProperty(navigator,'clipboard',{configurable:true,
                    value:{writeText:async text=>window.copiedPages.push(text)}})""")
            queue_mouse('#entries a.viewVideo')
            assert js("return [...$('rowMenu').children].map(n=>n.textContent)")==[
                'Copy URL','Restart','Remove from queue']
            assert js("return window.copiedPages")==[]
            capture('copy-source-menu','#rowMenu')
            clickNode('#rowMenu button:first-child')
            until(lambda:js("return !$('rowMenu').matches(':popover-open')"))
            assert js("return window.copiedPages")==[page]
            assert len(q.failed)==1 and not q.waiting
            js("navigator.clipboard.writeText=async()=>{throw new Error('Unavailable')}")
            queue_mouse('#entries a.viewVideo')
            clickNode('#rowMenu button:first-child')
            until(lambda:js("return !!$('rowMenu').querySelector('input:read-only')"))
            assert js("""const field=$('rowMenu').querySelector('input');
                return [root.activeElement===field,field.value.slice(field.selectionStart,field.selectionEnd),
                        $('rowMenu').textContent.includes('Ctrl+C')]""")==[True,page,True]
            js("navigator.clipboard.writeText=()=>new Promise((resolve,reject)=>{window.denyCopy=reject})")
            queue_mouse('#entries a.viewVideo')
            clickNode('#rowMenu button:first-child')
            queue_mouse('#entries .queueTitle')
            js("window.denyCopy(new Error('Late denial'))")
            assert js("return [...$('rowMenu').children].map(n=>n.textContent)")==['Restart','Remove from queue']
            clickNode('#entries .queueActions button:last-child')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert not q.failed and job['refreshOnRetry'] and job['height']==720 and job['fixedQuality']
            assert job['info']['tags']==['Edited'] and job['info']['playlist']=='Album'
            print('PASS · inline saved review, failed link copy and fallback, closed source tab and one-click HLS restart after review expiry')
            q.action(dict(op='clearQueue',tickets=[job['ticket']]))
            visit(page)
            until(lambda:js("return !$('save').disabled && !!$('results').querySelector('.quality select')"))
            assert js("return $('results').querySelectorAll('article:not([hidden])').length")==1
            assert js("return $('save').textContent")=='Download 1080p'
            net.direct[base+'1080.mp4']=410
            clickNode('#results .quality option[value="1080"]')
            until(lambda:js("return !$('save').disabled && $('results').querySelector('.quality select').value==='1080'"))
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert job['hls'].variant.urls==(base+'high.m3u8',) and job['fixedQuality'] and not job['fixedAudio']
            q.action(dict(op='clearQueue',tickets=[job['ticket']]))
            visit('https://example.org/home')
            visit(page)
            until(lambda:js("return !$('save').disabled && !!$('results').querySelector('.quality select')"))
            clickNode('#results .quality option[value="1080"]')
            until(lambda:js("return !$('save').disabled && $('results').querySelector('.quality select').value==='1080'"))
            assert q.choices and js("return $('results').querySelector('.mediaSource').textContent.includes('HLS')")
            with q.guard:
                q.choices.clear()
            net.direct.pop(base+'1080.mp4')
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert job['url']==base+'1080.mp4' and job['fixedQuality'] and not job.get('hls')
            assert js("return submits")==1
            print('PASS · closed-tab saved selection, independent dates, playlist edits and one-click same-quality fallback both ways')
        # A refreshed URL can win without being in the original source menu.
        # Enabling logging after that check replays its result in the start event.
        q.debug_path=tmp/'fallback.log'
        visit('https://example.org/home')
        page=page.replace('xhA1234','xhB1234')
        def player(name):
            model=dict(idHashSlug='xhB1234',sources={'hls':base+name+'.m3u8'})
            return '<script>window.initials='+json.dumps(dict(videoModel=model))+'</script>'
        net.files[base+'low.m3u8']=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=854x480\nunified-mid.m3u8\n'
        with patch.object(pocket.discovery,'read',side_effect=[player('low'),player('master'),player('master')]), patch.object(
                pocket.discovery,'fallback',side_effect=lambda client,page,source,result:result):
            visit(page)
            until(lambda:js("return !$('save').disabled && $('save').textContent.includes('1080p')"))
            click('settings')
            click('debug')
            until(lambda:js("return $('debugStatus').textContent.length>0"))
            assert js("return $('debug').checked"),js("return $('debugStatus').textContent")
            record=json.loads(q.debug_path.read_text().splitlines()[0])
            assert record['event']=='start' and record['height']==1080 and record['result']=='ready'
            assert 'source' not in record and 'example.org' not in q.debug_path.read_text()
            click('videos')
            click('redetect')
            def confirmed():
                return [entry for line in q.debug_path.read_text().splitlines()
                        if (entry:=json.loads(line))['event']=='check_quality' and entry['result']=='ready']
            until(confirmed)
            assert confirmed()[-1]['source']==1 and js("return $('debug').checked")
            click('debugActive')
            print('PASS · page logging after checking a refreshed source outside the original menu')
        from test_candidate_tagging import sample
        archive=tmp/'stream-archive'
        archive.mkdir()
        local=archive/'Night train through the mountains.mkv'
        sample(local)
        second=tmp/'second-archive'/local.name
        second.parent.mkdir()
        shutil.copyfile(local,second)
        output=tmp/'stream-output'
        (output/'Trips').mkdir(parents=True)
        now=[0]
        web.queue=q=pocket.Queue(output,on_demand=True,monotonic=lambda:time.monotonic()+now[0])
        q.action(dict(op='settings',rights=True,routeVersion=q.route_version,
                      tagRoutes=[dict(tag='travel',folder='Trips')]))
        q.action(dict(op='pause',paused=True))
        folder=dict(op='comparisonFolder',approved=True,path=str(archive))
        q.action(dict(folder,add=True))
        q.action(dict(folder,add=True,path=str(second.parent)))
        q.action(dict(folder,option='embedded',enabled=True,folderVersion=q.folder_version))
        visit('https://example.org/home')
        page=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=abc123&pkey=123'
        data={'@type':'VideoObject','keywords':['travel']}
        html=('<title>Night train through the mountains</title><script type="application/ld+json">'+
              json.dumps(data)+'</script><script>var flashvars_1='+json.dumps(dict(
              mediaDefinitions=[dict(format='hls',videoUrl=master)]))+'</script>')
        started_last=threading.Event()
        release_last=threading.Event()
        def slow_last(client,url,**kwargs):
            if url.endswith('last123'):
                started_last.set()
                assert release_last.wait(12)
                return html.replace('Night train through the mountains','Last stop')
            return html
        with patch.object(pocket.discovery,'read',side_effect=slow_last):
            first=page.replace('abc123','first123')
            last=page.replace('abc123','last123')
            js('window.prompt=()=>'+json.dumps(first+' '+last))
            click('pasteGroup')
            try:
                assert started_last.wait(5)
                until(lambda:js("return $('results').querySelectorAll('article').length===1"),5)
                until(lambda:js("return $('results').querySelectorAll('.checkQuality').length===2"),4)
                assert js("return $('save').disabled && $('pasteGroup').disabled")
                clickNode('#results .folderCandidates')
            finally:
                release_last.set()
            until(lambda:js("""return !$('pasteGroup').disabled && $('results').querySelectorAll('article').length===2
                && !!$('results').querySelector('article:first-of-type details[open] .checkQuality')"""))
            print('PASS · first folder match visible and retained while a later video is still being reviewed')
        # Deleting a previous download outside TubePocket leaves the 1080p history intact.
        digest=hashlib.sha256((page.split('&')[0]+'\n').encode()).hexdigest()[:61]
        ident='web'+digest
        q.records[ident]=[1]
        q.details[ident]=[dict(verifiedQuality=1080,sourceId='src'+digest)]
        q.seen_version='prior-save'
        occupied={'discover','reviewHls'}
        review=q.review_media
        def competing_review(data):
            if data['op'] in occupied:
                occupied.remove(data['op'])
                with q.guard:
                    q.reviewing+=2
                    try:
                        return review(data)
                    finally:
                        q.reviewing-=2
            return review(data)
        with patch.object(pocket.discovery,'read',return_value=html) as read, patch.object(
                q,'review_media',side_effect=competing_review) as calls:
            visit(page,players=True)
            try:
                until(lambda:js("""return $('results').querySelectorAll('.checkQuality').length===2 &&
                    $('results').querySelector('.prior')?.textContent.includes('Downloaded before') &&
                    $('results').querySelector('.quality select')?.selectedOptions[0].textContent.includes('1080p')"""),5)
                assert read.call_count==1 and not occupied
                assert all(call.args[0]['op']!='reviewDirect' for call in calls.call_args_list)
                clickNode('#results .folderCandidates')
                until(lambda:js("return $('results').querySelectorAll('.upgradeCandidate:enabled').length===2"))
                assert js("""return [...$('results').querySelectorAll('.measurement')].map(n=>n.textContent)""")==[
                    '720p on disk · 1080p available']*2
                print('PASS · automatic 1080p and two upgrade choices despite multiple players and busy review slots')
                clickNode('#results .prior button')
                assert js("""return !$('results').querySelector('.prior') && $('save').disabled &&
                    $('results').querySelectorAll('details[open] .upgradeCandidate:enabled').length===2 &&
                    !$('results').querySelector('article .item input').checked""")
                assert q.records[ident]==[1]
                clickNode('#results .folderCandidates')
                click('redetect')
                until(lambda:read.call_count==2,3)
                assert js("return !$('results').querySelector('.prior')")
                clickNode('#results article .item input')
                until(lambda:js("""return $('save').disabled && !$('requestDownload').hidden &&
                    $('progressAction').textContent==='Confirm matches (2)'"""))
                clickNode('#results article .item input')
                assert js("return $('save').disabled && $('count').textContent.startsWith('0 selected')")
                clickNode('#results .folderCandidates')
                # The stream choice and folder scan may age out while completed
                # file checks remain valid. Reopening an upgrade reuses them.
                assert q.config['fileReviewMinutes']*60>pocket.hls.REVIEW_SECONDS
                now[0]+=pocket.hls.REVIEW_SECONDS
                assert js("return $('results').querySelectorAll('.upgradeCandidate:enabled').length===2")
                assert js("return !$('results').querySelector('.candidateEntry [role=status] button')")
                clickNode('#results .upgradeCandidate')
                assert js("return [...root.querySelectorAll('.upgradeCopies input')].map(n=>n.checked)")==[True,False]
                assert js("return root.querySelector('.upgradeScope').textContent.includes('1 of 2')")
                clickNode('.upgradeDialog .upgradeCopies:nth-of-type(2) input')
                assert js("return root.querySelector('.upgradeScope').textContent.includes('2 of 2')")
                now[0]+=pocket.COMPARE_SECONDS+1
                def rejected(reason):
                    click('queueUpgrade')
                    until(lambda:js("return root.querySelector('.upgradeDialog[open] [role=alert]')?.textContent.includes("
                                    +json.dumps(reason)+")"),5)
                    assert not q.waiting
                    assert js("""return !$('queueUpgrade').disabled && $('results').querySelector('.measurement')
                        .textContent.includes('720p on disk · 1080p available')""")
                with patch.object(q,'approve_upgrade',side_effect=pocket.Problem('Queue full')):
                    rejected('Queue full')
                with patch.dict(q.saved_providers,{pocket.discovery.identity(page):'olderId'}):
                    rejected('No upgrade added')
                js('window.deferSubmit=true')
                click('queueUpgrade')
                until(lambda:len(q.waiting)==1,5)
                until(lambda:js("return !!window.finishSubmit"))
                assert js("return !!root.querySelector('.upgradeDialog[open]') && $('queueUpgrade').disabled")
                js('window.finishSubmit()')
                until(lambda:js("return !root.querySelector('.upgradeDialog[open]')"))
                click('work')
                until(lambda:js("return $('entries').innerText.includes('Night train')"))
            except AssertionError:
                raise AssertionError(js("return [$('note').textContent,root.querySelector('.upgradeDialog')?.textContent,$('results').textContent.slice(-1400)]"))
            job,=q.waiting
            assert job['height']==1080 and job['hls'] and job['removeCopies']
            assert job['decision']['mode']=='repeat' and job['repeat']==1 and q.records[ident]==[1]
            assert [copy.path for copy in job['upgradeCopies']]==[str(local),str(second)]
            assert job['location']['path']==str(output/'Trips')
            print('PASS · rejected and skipped upgrades preserve measurements, routed HLS queues once after scan expiry')
    finally:
        net.direct.pop(base+'1080.mp4',None)
        del net.requests[before[0]:]
        del net.probes[before[1]:]
        del net.sent[before[2]:]
        for key in list(net.files):
            if key.startswith(base):
                del net.files[key]
        web.queue=prior


def check_providers(js,click,clickNode,web,net,request,url,tmp,capture):
    from urllib.parse import quote
    old=web.queue
    before=len(net.requests),len(net.probes)
    files=net.files.copy()
    # The overlap barrier depends on the first member entering before the
    # second. Exercise jitter independently with the virtual clock.
    web.queue=q=pocket.Queue(tmp/'provider-output',random_fraction=lambda:0)
    q.action(dict(op='settings',rights=True))
    q.action(dict(op='pause',paused=True))
    ph=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=abc123'
    sb=f'https://{HOSTS["sb"]}/abc/video/example'
    xh=f'https://{HOSTS["xh"]}/videos/fixture-xhA1234'
    playlist=f'https://www.{HOSTS["ph"]}/playlist/123'
    gone=f'https://{HOSTS["xh"]}/videos/'+'a-long-synthetic-title-'*7+'with-a-legacy-id-12345678'
    slow=f'https://{HOSTS["xh"]}/videos/timeout-fixture-xhB5678'
    limited=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=limited1'
    held=f'https://{HOSTS["ph"]}/view_video.php?viewkey=held1'
    retry_page=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=retry1'
    other_page='https://other.example.org/watch/123'
    direct='https://media.example.org/'
    master=direct+'r'*120+'-retry-master.m3u8?signature=hidden'
    child=direct+'retry-best.m3u8'
    reads=[]
    session=dict(urls=[sb,playlist],status='ready',revision='1')
    aged=[ph.replace('abc123',f'aged{i:03}') for i in range(62)]
    album=[ph.replace('abc123',suffix) for suffix in ('time123','money123')]
    # Keep the first page open until Firefox starts the second lookup.
    # A serial implementation hits the guard timeout and fails the overlap check.
    allow_list=threading.Event()
    allow_members=threading.Event()
    second_started=threading.Event()
    overlap=[]
    def fetch(client,page,**kwargs):
        reads.append(page)
        if page==playlist:
            assert allow_list.wait(12)
            return ('var itemsCount=398;<div id="js-aboutPlaylistTabView"><div id="tagSection">'
                    '<a class="isTag">Pink Floyd</a><a class="isTag">1973</a></div></div>'
                    f'<ul id="videoPlaylist"><li><a href="{album[0]}">Time</a></li>'
                    f'<li><a href="{album[1]}">Money</a></li></ul>')
        if page in album:
            if page==album[0] and not overlap:
                overlap.append(second_started.wait(8))
                assert allow_members.wait(12)
            if page==album[1]:
                second_started.set()
            title=('Time','Money')[album.index(page)]
            entry=(dict(format='hls',quality='1080',videoUrl=direct+'portrait.m3u8') if page==album[1] else
                   dict(quality='720',videoUrl=direct+'time.mp4'))
            data={'@type':'VideoObject','author':{'name':'Pink Floyd'},'keywords':[title,'1973'],
                  'datePublished':'2020-01-05','duration':'PT5M'}
            return (f'<title>{title}</title><script type="application/ld+json">'+json.dumps(data)+
                    '</script><script>var flashvars_1='+json.dumps(dict(mediaDefinitions=[entry]))+'</script>')
        if page==gone:
            raise pocket.Problem('Gone',status=410)
        if page==slow:
            raise pocket.Problem('Deadline reached',reason='request_timeout')
        if page==limited:
            raise pocket.Denied('Rate limited',status=429)
        if page in aged:
            entry=(dict(format='hls',videoUrl=direct+'provider.m3u8') if page==aged[-1] else
                   dict(quality='720',videoUrl=direct+page[-7:]+'.mp4'))
            return '<script>var flashvars_1='+json.dumps(dict(mediaDefinitions=[entry]))+'</script>'
        if page==other_page:
            return f'<title>Other page</title><meta name="author" content="Nick Mason"><video src="{master}"></video>'
        if page==retry_page:
            return ('<title>Night train through the mountains</title><script>var flashvars_2='+
                    json.dumps(dict(mediaDefinitions=[dict(format='hls',videoUrl=master)]))+'</script>')
        assert page in (ph,sb,xh),page
        data=('var stream_data={"720p":["'+direct+'sb.mp4"]};' if page==sb else
              'var flashvars_1={"mediaDefinitions":[{"quality":"720","videoUrl":"'+direct+'ph.mp4"}]};')
        header=f'<link rel="canonical" href="{page}">'
        if page==xh:
            model=dict(videoModel=dict(id=51,idHashSlug='xhA1234'),videoTagsComponent=dict(
                videoId=51,tags=[dict(isTag=True,name='Lake'),dict(isCategory=True,name='Travel')]))
            return header+f'<link rel="preload" href="{direct}provider.m3u8"><script>window.initials={json.dumps(model)}</script>'
        return header+'<script>'+data+'</script>'
    net.files[direct+'provider.m3u8']=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1920x1080\nprovider-best.m3u8\n'
    net.files[direct+'portrait.m3u8']=net.files[direct+'provider.m3u8'].replace(b'1920x1080',b'500x1080')
    net.files[direct+'provider-best.m3u8']=TRACK
    def visit(name,href):
        request('/url',{'url':url+'/web/provider-'+name+'#'+quote(href,safe='')})
        until(lambda:js("return location.pathname==='/web/provider-"+name+"' && typeof window.openPocket==='function'"))
        if name=='aged':
            js("""const schedule=window.setInterval;
                window.setInterval=(fn,ms,...args)=>{
                    if(ms===1000 && !window.tickPanel){window.tickPanel=fn;return 0}
                    return schedule(fn,ms,...args)
                };
                window.testAge=0;
                const now=performance.now.bind(performance);
                performance.now=()=>now()+testAge""")
        js("return window.openPocket()")
        until(lambda:js("return root && $('rights').checked"))
        start_independent_review(js,click,until)
    try:
        with patch.object(pocket.discovery,'read',side_effect=fetch), patch.object(
                pocket.firefox_session,'collect',side_effect=lambda *a:dict(session)):
            visit('single',xh)
            until(lambda:js("return !$('save').disabled && $('save').textContent.includes('1080p')"))
            js("$('reviewTags').open=true;$('reviewTagForm').querySelector('textarea').value='new'")
            clickNode('#reviewTagForm button')
            until(lambda:js("""return [...$('results').querySelectorAll('.effectiveTags .tagText')]
                .map(tag=>tag.textContent)""")==['Lake','Travel','new'])
            assert js("""const box=$('results').querySelector('details.effectiveTags');
                return !box.open && box.querySelector('summary').textContent==='Tags & metadata · 3'""")
            clickNode('#results .effectiveTags summary')
            assert js("return $('results').querySelector('.effectiveTags').open")
            js("""root.querySelector('section').style.width='332px';
                $('results').querySelector('.effectiveTags').scrollIntoView({block:'center'})""")
            capture('hls-tags')
            clickNode('#results .effectiveTags button[aria-label="Remove Travel from this video"]')
            assert js("""const tags=$('results').querySelector('.effectiveTags');
                return tags.open && tags.scrollWidth<=tags.clientWidth+1 &&
                    tags.querySelector('summary').textContent==='Tags & metadata · 2'""")
            click('sizing')
            assert js("return $('results').querySelector('.effectiveTags').open")
            click('sizing')
            assert js("return !$('results').querySelector('.effectiveTags').open")
            click('sizing')
            assert js("return $('results').querySelector('.effectiveTags').open")
            click('sizing')
            click('save')
            until(lambda:len(q.waiting)==1)
            assert q.waiting[0]['info']['sourcePage']==xh and not q.waiting[0]['fixedQuality']
            assert q.waiting[0]['info']['tags']==['Lake','new']
            visit('paste','https://example.org/home')
            js('window.prompt=()=>'+json.dumps(' '.join([ph+'&pkey=123',sb,playlist,ph+'&pkey=bad'])))
            click('pasteGroup')
            until(lambda:js("return $('count').textContent.includes('2 selected')"))
            # Independent providers can reach the helper in either order.
            # Each URL must be read once and cards must follow the pasted order.
            assert reads[:1]==[xh] and sorted(reads[1:])==sorted([ph,sb]),reads
            assert js("return [...$('results').querySelectorAll('article a.sourceOpen')].map(a=>a.href)")==[ph,sb]
            collected=len(reads)
            visit('session','https://example.org/tabs')
            assert js("return !$('collect').hidden && !$('collect').disabled && $('collectHelp').hidden")
            click('collect')
            until(lambda:js("return $('count').textContent.includes('1 selected')"))
            session.update(urls=[sb,ph,playlist],revision='2')
            until(lambda:js("return $('results').querySelectorAll('article:not([hidden])').length===2"))
            assert reads[collected:]==[sb,ph],reads
            click('backToPage')
            start_independent_review(js,click,until)
            until(lambda:js("return !$('collect').hidden && !$('collect').disabled"))
            visit('playlist',playlist)
            until(lambda:js("return $('note').textContent.startsWith('0/398 reviewed · Reading playlist pages')"))
            until(lambda:reads[-1]==playlist)
            allow_list.set()
            until(lambda:js("return $('note').textContent.includes('398 videos exceed the limit of 250')"))
            assert reads[-1]==playlist and reads.count(ph)==2
            click('settings')
            js("$('maxReview').value='398'; $('maxReview').dispatchEvent(new Event('input'))")
            until(lambda:js("return $('note').textContent.startsWith('0/2 reviewed · Reading page')"))
            until(lambda:js("return $('note').textContent.startsWith('1/2 reviewed')"))
            until(lambda:js("""const cards=$('results').querySelectorAll('article');
                return cards.length===1 && cards[0].textContent.includes('Money') &&
                    !$('save').disabled && $('save').textContent==='Download 1 ready'"""))
            assert overlap==[True],overlap
            allow_members.set()
            until(lambda:js("return $('note').textContent.includes('2 retrieved · 398 reported')"))
            assert reads[-3:]==[playlist,*album] and q.config['maxReview']==398
            def metadata():
                return js("""return [...root.querySelectorAll('#results article .metadata,#hlsDetails .metadata')]
                  .map(box=>Object.fromEntries([...box.querySelectorAll('dt button')].map(button=>
                  [button.textContent,button.parentElement.nextElementSibling.textContent])))
                  .map(m=>[m['{author}'],m['{quality}'],m['{date}']])""")
            expected=[['Pink Floyd',quality,'2020-01-05'] for quality in ('720p','1080p')]
            assert metadata()==expected,metadata()
            chips=js("""return [...$('results').querySelectorAll('article')].map(card=>
                [...card.querySelectorAll('.tagText')].map(el=>el.textContent))""")
            assert chips==[['Time','1973','Pink Floyd'],['Money','1973','Pink Floyd']],chips
            clickNode('#results article:last-child .itemTagEditor summary')
            clickNode('#results article:last-child button[aria-label="Remove 1973 from this video"]')
            click('save')
            until(lambda:len(q.waiting)==3)
            members=list(q.waiting)[1:]
            assert [bool(j['hls']) for j in members]==[False,True]
            assert [j['info']['tags'] for j in members]==[chips[0],['Money','Pink Floyd']]
            assert all(j['info']['author']=='Pink Floyd' and j['info']['duration']=='PT5M' and
                       j['info']['published']=='2020-01-05' for j in members)
            # Use a clean queue so an already queued item does not suppress automatic checks.
            web.queue=pocket.Queue(tmp/'author-comparison')
            web.queue.action(dict(op='settings',rights=True))
            web.queue.action(dict(op='pause',paused=True))
            visit('author',album[1]+'&pkey=123')
            until(lambda:metadata()==expected[1:])
            session.update(urls=[album[1]+'&pkey=123'],revision='author')
            visit('compare','https://example.org/home')
            click('collect')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            assert metadata()==expected[1:],metadata()
            click('backToPage')
            start_independent_review(js,click,until)
            js('window.prompt=()=>'+json.dumps(album[1]+'&pkey=123'))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            assert metadata()==expected[1:],metadata()
            assert 'Pink Floyd' not in js("return [...$('results').querySelectorAll('.tagText')].map(t=>t.textContent)")
            print('PASS · overlapping playlist lookups and matching metadata across four entry points')
            # Respect a refusal even with a second review slot available.
            click('backToPage')
            start_independent_review(js,click,until)
            start=len(reads)
            js('window.prompt=()=>'+json.dumps(' '.join([limited,held,ph])))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.includes('Stopped at 1 of 3 (HTTP 429)')"))
            assert reads[start:]==[limited]
            visit('gone','https://example.org/home')
            js('window.prompt=()=>'+json.dumps(' '.join([playlist,gone,gone,sb])))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 2 of 2')"))
            assert sorted(reads[-2:])==sorted([gone,sb]),reads
            assert js(f"""return $('results').textContent.includes('Link 2 · {HOSTS['xh']} · 12345678') &&
                $('results').textContent.includes('Public page gone · HTTP 410') &&
                !$('collect').hidden && !$('collect').disabled && !$('backToPage').hidden""")
            def sources():
                return js("""return [...$('results').querySelectorAll('a.reviewSource')].map(a=>
                    [a.href,a.target,a.rel,a.textContent.includes(a.href),a.textContent==='Open source'])""")
            assert sources()==[[gone,'_blank','noopener noreferrer',False,True]],sources()
            # Reproduce a stall at the first provider change with 90 loaded tabs
            # and four unloaded pages. No fixture needs a real external request.
            loaded=[f'https://{HOSTS["xh"]}/videos/fixture-{10000+i}' for i in range(90)]
            tabs={}
            for i,page in enumerate(loaded):
                ident='web'+hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
                tabs[i]=dict(tubePocket=dict(page=page,info=dict(id=ident,title=f'Loaded {i:02d}'),
                    best=dict(height=720,ext='mp4',url=direct+'ph.mp4')))
            js("window.batchTabs="+json.dumps(tabs))
            session.update(urls=[*loaded[:20],slow,limited,held,sb,*loaded[20:]],revision='3')
            start=len(reads)
            click('collect')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 94 of 94')"),45)
            requested=reads[start:]
            assert sorted(requested)==sorted([slow,slow,limited,sb]),requested
            assert requested.index(sb)<len(requested)-1-requested[::-1].index(slow),requested
            order=js("""return [...$('results').querySelectorAll('article')].map(card=>
                card.querySelector('.item > span')?.textContent)""")
            titles=[f'Loaded {i:02d}' for i in range(90)]
            assert order[:20]==titles[:20] and order[24:]==titles[20:],order
            assert [s[0] for s in sources()]==[slow,limited,held],sources()
            assert js("""return $('results').textContent.includes('Public page timed out') &&
                $('results').textContent.includes('HTTP 429') && $('results').textContent.includes('Skipped') &&
                $('count').textContent.includes('91 selected') && $('note').textContent.includes('1 skipped') &&
                $('results').querySelectorAll('.retrySource').length===1""")
            assert {s[0] for s in sources()}=={slow,limited,held}
            assert set(attention_urls(js,click))=={slow,limited,held}

            # The collecting tab is on another site. Never disclose its origin.
            visit('mixed',f'https://{HOSTS["xh"]}/')
            start=len(net.sent)
            origin=f'https://www.{HOSTS["ph"]}'
            net.files[master]=lambda:Response(b'',412) if not net.sent[-1][1] else Response(
                b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1920x1080\nretry-best.m3u8\n')
            net.files[child]=TRACK
            net.origin=lambda address:origin if address in (master,child) and len(net.sent)>start else None
            session.update(urls=[retry_page,sb,gone],revision='4')
            click('collect')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 3 of 3')"))
            assert net.sent[start:]==[(master,None),(master,origin),(child,origin)],net.sent[start:]
            capture('mixed-review')
            js("root.querySelector('section').style.width='332px'")
            def check_width():
                sizes=js("""return [root.querySelector('section'),$('reviewToolbar'),$('videoList'),...$('results').children]
                    .filter(node=>node.scrollWidth>node.clientWidth+1)
                    .map(node=>[node.id||node.tagName,node.clientWidth,node.scrollWidth])""")
                assert not sizes,sizes
            check_width()
            def key(code):
                request('/actions',{'actions':[dict(type='key',id='toolbar-keys',actions=[
                    dict(type='keyDown',value=chr(code)),dict(type='keyUp',value=chr(code))])]})
            js("$('reviewFilterButton').focus()")
            key(0xe015)  # Arrow down
            assert js("""return $('reviewFilters').matches(':popover-open') &&
                !$('reviewActions').matches(':popover-open') && root.activeElement===$('filterAll')""")
            key(0xe010)  # End
            key(0xe013)  # Arrow up to Needs attention
            key(0xe007)  # Enter
            assert js("""return $('reviewFilterButton').textContent.startsWith('Needs attention (') &&
                root.activeElement===$('reviewFilterButton') && $('count').textContent.includes('2 selected') &&
                !$('reviewFilters').matches(':popover-open') && !root.querySelector('dialog[open]')""")
            click('filterAll')
            click('reviewActionButton')
            assert js("""return $('reviewActions').matches(':popover-open') && !$('reviewFilters').matches(':popover-open') &&
                $('editReviewTags').checkVisibility() && $('editFilename').checkVisibility()""")
            key(0xe00c)  # Escape
            until(lambda:js("return !$('reviewActions').matches(':popover-open')"))
            layout=js("""const [a,b]=$('results').querySelectorAll('article');
                const info=$('results').querySelector('.metadata .mediaSource');
                return {selected:$('count').textContent.includes('2 selected'),
                    source:info.textContent.endsWith('retry-master.m3u8'),compact:!info.closest('details').open,
                labelled:[a,b].every(card=>card.querySelector('input[type=checkbox]').labels[0].innerText.trim()),
                hidden:!$('results').innerText.includes('retry-master.m3u8'),
                    gap:a.getBoundingClientRect().bottom+5<=b.getBoundingClientRect().top,
                    border:getComputedStyle(a).borderTopWidth!=='0px',
                    compactToolbar:$('reviewToolbar').offsetHeight<=$('reviewMenus').offsetHeight+16,
                    aligned:$('reviewFilterButton').offsetTop===$('reviewActionButton').offsetTop,
                    fits:$('videoList').scrollWidth<=$('videoList').clientWidth+1}""")
            assert all(layout.values()),layout
            js("$('results').scrollIntoView({block:'start'})")
            capture('mixed-narrow')
            until(lambda:js("return $('videoArt').contains($('posterImage')) && !$('posterImage').hidden"))
            assert js("""const bar=$('reviewToolbar'), before=bar.getBoundingClientRect().top;
                $('videoList').scrollTop=$('videoList').scrollHeight;
                return $('videoList').scrollTop>0 && bar.getBoundingClientRect().top===before""")
            assert js("""const p=$('posterImage').getBoundingClientRect(), v=$('videoList').getBoundingClientRect();
                return p.top>=$('results').getBoundingClientRect().bottom && p.top>=v.top-1 &&
                    p.bottom<=v.bottom+1 && p.bottom<=$('save').getBoundingClientRect().top &&
                    p.width>=Math.min(150,(v.height-14)*560/512) && Math.abs(p.width/p.height-560/512)<.015""")
            capture('video-art')
            click('sizing')
            assert js("return $('results').querySelector('.mediaSource').closest('details').open")
            check_width()
            click('sizing')
            assert js("return !$('results').querySelector('.mediaSource').closest('details').open")
            # The playlist host can itself be the collecting tab. The provider still owns the video.
            visit('media-host',direct)
            start=len(net.sent)
            js('window.prompt=()=>'+json.dumps(retry_page))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            assert net.sent[start:]==[(master,None),(master,origin),(child,origin)],net.sent[start:]
            # A third-party page referencing the collecting host cannot opt it in to a retry.
            click('backToPage')
            start_independent_review(js,click,until)
            net.origin=lambda address:direct.rstrip('/') if len(net.sent)>start else None
            start=len(net.sent)
            js('window.prompt=()=>'+json.dumps(other_page))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            assert net.sent[start:]==[(master,None)],net.sent[start:]
            assert js("return $('results').textContent.includes('HTTP 412')")
            assert metadata()==[['Nick Mason',None,None]],metadata()
            # A standalone playlist on this same host still qualifies.
            click('backToPage')
            start_independent_review(js,click,until)
            standalone=direct+'standalone.m3u8'
            net.files[standalone]=net.files[master]
            start=len(net.sent)
            js('window.prompt=()=>'+json.dumps(standalone))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            site=direct.rstrip('/')
            assert net.sent[start:]==[(standalone,None),(standalone,site),(child,site)],net.sent[start:]
            click('settings')
            click('retryHls')
            click('videos')
            net.origin=None
            start=len(net.sent)
            click('backToPage')
            start_independent_review(js,click,until)
            js('window.prompt=()=>'+json.dumps(retry_page))
            click('pasteGroup')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 1 of 1')"))
            assert net.sent[start:]==[(master,None)] and js("return $('results').textContent.includes('HTTP 412')")

            # Age both clocks while the panel stays open. Any second source lookup would time out.
            now=[1700000000]
            web.queue=group=pocket.Queue(tmp/'aged-group',clock=lambda:now[0])
            group.action(dict(op='settings',rights=True,reviewDelayMs=250))
            group.action(dict(op='pause',paused=True))
            session.update(urls=aged,revision='5')
            visit('aged','https://example.org/tabs')
            click('collect')
            until(lambda:js("return !$('save').disabled && $('save').textContent==='Download 62'"),75)
            assert len([choice for _,choice in group.choices.values() if choice.segments])==1
            click('editReviewTags')
            js("$('reviewTagForm').querySelector('textarea').value='beta'")
            clickNode('#reviewTagForm button')
            until(lambda:js("return $('reviewTagForm').textContent.includes('Review tags applied')"))
            calls=[]
            action=group.action
            def record(data):
                if data['op'] in ('reviewDirect','reviewHls','discover'):
                    calls.append(data['op'])
                    raise pocket.Problem('Timed out. Try again.',reason='request_timeout')
                reply=action(data)
                calls.append(data['op'])
                return reply
            group.action=record
            now[0]+=301
            js("testAge+=301000; tickPanel()")
            until(lambda:'status' in calls)
            now[0]+=301
            js('testAge+=301000')
            click('save')
            until(lambda:len(group.waiting)==62 or js("return $('note').textContent.includes('Timed out')"))
            assert len(group.waiting)==62,(len(group.waiting),calls)
            assert calls.count('submit')==1 and not {'reviewDirect','reviewHls','discover'}.intersection(calls)
            assert len({job['id'] for job in group.waiting})==62
            assert all(job['info']['tags']==['beta'] for job in group.waiting)
            assert sum(bool(job['hls']) for job in group.waiting)==1
            print('PASS · one click queues 62 aged selections without repeating provider requests')
    except Exception:
        print('Provider fixture',reads,js("return root && [$('count').textContent,$('note').textContent,$('save').textContent]"))
        raise
    finally:
        net.origin=None
        web.queue=old
        request('/url',{'url':url+'/empty'})
        js('localStorage.clear()')
        del net.requests[before[0]:]
        del net.probes[before[1]:]
        net.files=files
    print('PASS · paired providers, expandable tags, source links, delayed session, limits and mixed 94-tab review')


def check_paired(js,click,web,net,request,url,tmp):
    folder=tmp/'paired-library'
    folder.mkdir()
    private=prepare_paired(web,tmp)
    paired=web.exact_script
    video=tmp/'native.webm'
    subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=s=160x90:r=15',
                    '-t','2','-an','-c:v','libvpx','-threads','1',str(video)],check=True)
    web.native_media=video.read_bytes()
    before=len(net.requests)
    master,child=('https://media.example.org/native'+suffix+'.m3u8' for suffix in ('','-720'))
    net.files[master]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=1280x720\nnative-720.m3u8\n'
    net.files[child]=TRACK
    original=web.queue
    web.queue=q=pocket.Queue(tmp/'unused')
    q.action(dict(op='settings',rights=True,folder=str(folder)))
    q.action(dict(op='pause',paused=True))
    try:
        request('/url',{'url':url+'/web/paired-native'})
        assert js("return window.blobReady")
        fetched=js("""return fetch('/exact.js').then(r=>r.arrayBuffer())
            .then(b=>crypto.subtle.digest('SHA-256',b))
            .then(b=>Array.from(new Uint8Array(b),n=>n.toString(16).padStart(2,'0')).join(''))""")
        assert fetched==hashlib.sha256(web.exact_script).hexdigest()
        began=time.monotonic()
        click('toggle')
        until(lambda:js("return !$('save').disabled && $('save').textContent==='Download 720p HLS'"))
        elapsed=time.monotonic()-began
        assert js("""const p=document.querySelector('video');
            return [playback,p.paused,p.muted,p.currentTime,p.videoWidth,submits,$('version').textContent]
            """)==[[True],True,False,0,160,0,'v'+pocket.VERSION]
        assert net.requests[before:]==[master,child] and not q.waiting
        click('save')
        until(lambda:len(q.waiting)==1)
        job,=q.waiting
        assert job['height']==720 and job['hls'].variant.urls==(child,)
        assert job['location']['path']==str(folder) and js("return submits===1")
        print(f'PASS · exact {len(web.exact_script):,} bytes, native playback restored, 720p ready in '
              f'{elapsed:.2f} seconds after two playlist reads, one explicit Download to configured folder')
        checkout=private.parent
        art=checkout/'art'
        previous_artwork=js("return localStorage.getItem('artwork')")
        click('artShortcut')
        # Mount once, then add a private folder without rebuilding the script.
        with patch.object(pocket,'ROOT',checkout):
            local=private/'themes'/'example'
            shutil.copytree(art/'lololol',local)
            click('videos')
            click('artShortcut')
            until(lambda:js("return !!root.querySelector('[data-art=example]')"))
            def select_theme(name):
                select=js(f"return root.querySelector('[data-art={name}]')")
                request('/element/'+next(iter(select.values()))+'/click',{})
            select_theme('example')
            until(lambda:js("return $('posterImage').dataset.name==='example' && !$('posterImage').hidden"))
            assert js("return $('tagline').textContent==='I came. I saw. I queued.'")
            assert web.exact_script==paired
            # Delay a different poster while the cached local file changes in place.
            js("""window.firstPoster=$('posterImage').toDataURL();
                const send=window.GM_xmlhttpRequest;
                window.pendingPosters=[];
                window.releasePosters=()=>{window.GM_xmlhttpRequest=send;for(const resume of pendingPosters) resume()};
                window.GM_xmlhttpRequest=opts=>{
                    const msg=JSON.parse(opts.data);
                    if(msg.op==='poster' && msg.name==='professional')
                        return pendingPosters.push(()=>send(opts));
                    return send(opts);
                };""")
            select_theme('professional')
            until(lambda:js("return pendingPosters.length>0"))
            shutil.copyfile(art/'oohlala'/'poster-560.png',local/'poster-560.png')
            ini=local/'theme.ini'
            ini.write_text(ini.read_text().replace('name = lololol','name = Refreshed'))
            click('videos')
            click('artShortcut')
            until(lambda:js("return root.querySelector('[data-art=example]')?.textContent==='Refreshed'"))
            select_theme('example')
            until(lambda:js("""return !$('posterImage').hidden && $('posterImage').dataset.name==='example' &&
                $('posterImage').toDataURL()!==firstPoster"""))
            js("releasePosters()")
            assert js("""return !root.host.style.getPropertyValue('--accent') &&
                !root.host.style.getPropertyValue('--download-accent') &&
                getComputedStyle($('tagline')).color==='rgb(255, 229, 154)'""")
            local.rename(checkout/'disabled-example')
            click('videos')
            click('artShortcut')
            until(lambda:js("return !$('posterImage').hidden && $('posterImage').dataset.name==='professional'"))
            assert js("return !root.querySelector('[data-art=example]') && GM_getValue('artwork')==='example'")
        (art/'professional').rename(checkout/'disabled-professional')
        result=prepare_cli(checkout)
        assert result.returncode==0,result.stderr
        web.exact_script=(private/'TubePocket.user.js').read_bytes()
        request('/refresh',{})
        until(lambda:js("return typeof window.openPocket==='function'"))
        if js("return !root || root.querySelector('section').hidden"):
            click('toggle')
        click('artShortcut')
        until(lambda:js("return $('online').textContent.startsWith('Connected')"))
        assert js("return GM_getValue('artwork')==='example' && $('tagline').textContent==='Video downloads, simplified.'")
        assert js("""return $('artChoices').querySelectorAll('button').length===2 &&
            !$('artChoices').querySelector('[aria-pressed=true]') &&
            $('viewPoster').hidden && $('brandIcon').hidden && $('posterImage').hidden &&
            $('artShortcut').checkVisibility() && root.activeElement===$('artTitle')""")
        assert q.waiting[0] is job and q.paused
        js(f"""const previous={json.dumps(previous_artwork)};
            if(previous===null) localStorage.removeItem('artwork');
            else localStorage.setItem('artwork',previous);""")
        print('PASS · Live private artwork discovery, selection, removal and fallback without rebuilding the paired script')
    finally:
        web.exact_script=paired
        web.queue=original
        del net.files[master],net.files[child]
        del net.requests[before:]


def check_tag_editing(js,click,clickNode,web,net,request,url,tmp):
    original=web.queue

    def new_queue(name):
        state=tmp/name
        library=state/'output'
        library.mkdir(parents=True)
        queue=pocket.Queue(library,lambda j,d,p:shutil.copyfile(tmp/'test.mp4',d),
                           prefs=state/'settings.json')
        assert not (queue.paused or queue.pending or queue.history)
        queue.action(dict(op='settings',rights=True,metadata=True,pattern='{tags||title}',embeddingMode='off'))
        queue.action(dict(op='pause',paused=True))
        web.queue=queue
        return queue

    def visit(path):
        request('/url',{'url':url+path})
        click('toggle')
        until(lambda:js("return $('online').textContent.startsWith('Connected')"))

    def paste(paths, seconds=15):
        started=len(web.requests)
        click('pasteGroup')
        request('/alert/text',{'text':'\n'.join(url+path for path in paths)})
        request('/alert/accept',{})
        until(lambda:js(f"return $('note').textContent.startsWith('Reviewed {len(paths)} of {len(paths)} group')"),
              seconds=seconds)
        assert sorted(web.requests[started:])==sorted(paths),web.requests[started:]

    def edit(form, mode, tags):
        # Apply is a real trusted click. Set text directly to exercise multiline
        # input without WebDriver interpreting newline as a form submission.
        selector=json.dumps(form)
        until(lambda:js(f"return !!root.querySelector({selector}).querySelector('textarea')"))
        js(f"const form=root.querySelector({selector});"
           f"form.querySelector('select').value={json.dumps(mode)};"
           f"form.querySelector('textarea').value={json.dumps(tags)}")
        clickNode(f'{form} .tagActions button:first-of-type')
        until(lambda:js(f"return !!root.querySelector({selector}).querySelector('[role=status]').textContent"))

    def effective():
        return js("""return [...$('results').querySelectorAll('details.effectiveTags:not([hidden]) fieldset')]
            .map(el=>'Effective tags · '+([...el.querySelectorAll('.tagText')].map(t=>t.textContent).join(', ')||'none'))""")

    def queue_tags(q):
        return {job['id']:job['info'].get('tags',[]) for job in q.waiting}

    visit_path='/streamonly/video/test'
    def page_id(path):
        return 'web'+hashlib.sha256((url+path+'\n').encode()).hexdigest()[:61]

    try:
        q=new_queue('tag-large-batch')
        q.action(dict(op='settings',reviewDelayMs=250))
        visit(visit_path)
        paths=[f'/tag{i:03}/video/test' for i in range(100)]
        paste(paths,seconds=145)
        assert js("return $('save').textContent")== 'Download 100'
        clickNode('#results article:last-child label.item input')
        assert js("return $('save').textContent")=='Download 99'
        click('editReviewTags')
        edit('#reviewTagForm','merge','city\ntrip=first\ntrip=new')
        merged='Effective tags · travel, city, trip=new'
        assert effective()==[merged,'Effective tags · travel, forest, city, trip=new']+[merged]*98
        clickNode('#results article:last-child label.item input')
        first_form='#results article:first-child .itemTagEditor'
        second_form='#results article:nth-child(2) .itemTagEditor'
        clickNode(first_form+' summary')
        edit(first_form,'replace','solo\ntrip=row')
        assert effective()[:2]==['Effective tags · solo, trip=row','Effective tags · travel, forest, city, trip=new']
        assert js("return $('results').querySelector('.preview code').textContent")=='solo, trip=row.mp4'
        clickNode(second_form+' summary')
        edit(second_form,'replace','bad=')
        assert js(f"return root.querySelector('{second_form} [role=status]').textContent")=='Tag 1 needs both a key and a value'
        assert effective()[1]=='Effective tags · travel, forest, city, trip=new'
        edit(second_form,'merge','local\ntrip=item')
        assert effective()[1]=='Effective tags · travel, forest, city, local, trip=item'
        edit('#reviewTagForm','replace','new\ntrip=batch')
        assert effective()[:3]==['Effective tags · solo, trip=row',
                                 'Effective tags · new, local, trip=item',
                                 'Effective tags · new, trip=batch']
        previous=effective()
        edit('#reviewTagForm','replace','\n'.join(f'tag{index}' for index in range(100)))
        assert 'Effective tags must be a list of up to 100' in js(
            "return $('reviewTagForm').querySelector('[role=status]').textContent")
        assert effective()==previous
        click('resetTags')
        until(lambda:effective()==['Effective tags · solo, trip=row','Effective tags · travel, forest, local, trip=item']+
              ['Effective tags · travel, trip=old']*98)
        edit('#reviewTagForm','merge','city\ntrip=new')
        assert effective()[1]=='Effective tags · travel, forest, city, local, trip=item'
        click('save')
        until(lambda:len(q.waiting)==100)
        expected={f'tag{i:03}':['travel','city','trip=new'] for i in range(100)}
        expected['tag000']=['solo','trip=row']
        expected['tag001']=['travel','forest','city','local','trip=item']
        assert queue_tags(q)==expected
        assert [job['id'] for job in q.waiting]==list(expected)
        click('videos')
        paste(['/tag000/video/test','/tagother/video/test'])
        current=effective()
        assert current and set(current)=={'Effective tags · travel, trip=old'},current
        click('save')
        until(lambda:len(q.waiting)==101)
        assert queue_tags(q)==dict(expected,tagother=['travel','trip=old'])

        q=new_queue('tag-recovery')
        visit('/tagtest/playlist')
        until(lambda:js("return $('note').textContent.startsWith('Reviewed 2 of 2 loaded links')"))
        click('editReviewTags')
        assert effective()==['Effective tags · travel, trip=old, Echoes','Effective tags · travel, trip=old, forest, Echoes']
        edit('#reviewTagForm','replace','playlist\ntrip=first\ntrip=list')
        assert effective()==['Effective tags · playlist, trip=list']*2
        click('save')
        until(lambda:len(q.waiting)==2)

        first='/taglist1/video/test'
        second='/taglist2/video/test'
        single='/web/tagsingle/video/test'
        a,b,c=map(page_id,(first,second,single))
        visit(single)
        until(lambda:js("return !$('save').disabled"))
        detected='#results article .itemTagEditor'
        clickNode(detected+' summary')
        clickNode(detected+' button[aria-label="Remove travel from this video"]')
        until(lambda:effective()==['Effective tags · trip=old'])
        clickNode(detected+' .tagActions button:last-child')
        until(lambda:effective()==['Effective tags · travel, trip=old'])
        click('editReviewTags')
        edit('#reviewTagForm','merge','single')
        assert effective()==['Effective tags · travel, single, trip=old']
        click('save')
        until(lambda:len(q.waiting)==3)
        assert queue_tags(q)=={a:['playlist','trip=list'],b:['playlist','trip=list'],
                               c:['travel','single','trip=old']}
        click('work')
        clickNode('#waitingTags summary')
        until(lambda:js("return $('entries').querySelectorAll('.waitingTagPick').length===3"))
        for i in (1,3):
            clickNode(f'#entries .item:nth-child({i}) .waitingTagPick')
        assert js("""const modes=id=>[...$(id).querySelector('select').options].map(o=>o.text);
            return [modes('reviewTagForm'),modes('waitingTagForm')]""")==[['Merge','Replace','Remove']]*2
        clickNode('#waitingTagForm option[value="remove"]')
        assert 'selected' in js("return $('waitingTags').innerText")
        edit('#waitingTagForm','remove','travel\ntrip=list')
        assert queue_tags(q)=={a:['playlist'],b:['playlist','trip=list'],c:['single','trip=old']}
        assert js("return $('waitingTagForm').querySelector('[role=status]').textContent")=='Removed 2 tags from 2 waiting jobs'
        clickNode('#waitingTagForm .tagActions button:last-child')
        until(lambda:queue_tags(q)=={a:['playlist','trip=list'],b:['playlist','trip=list'],
                                     c:['travel','single','trip=old']})
        until(lambda:js("return $('waitingTagForm').querySelector('textarea').value===''"))
        for count in (2,0):
            edit('#waitingTagForm','merge','ready\ntrip=first\ntrip=queue')
            assert js("return $('waitingTagForm').querySelector('[role=status]').textContent")==f'Tags saved for {count} waiting jobs'
        expected={a:['playlist','ready','trip=queue'],b:['playlist','trip=list'],
                  c:['travel','single','ready','trip=queue']}
        assert queue_tags(q)==expected
        assert js("return $('entries').querySelectorAll('.waitingTagPick:checked').length")==2
        edit('#waitingTagForm','remove','ready\ntrip=other')
        expected[a]=['playlist','trip=queue']
        expected[c]=['travel','single','trip=queue']
        assert queue_tags(q)==expected

        def restart(queue):
            request('/url',{'url':url+'/finished'})
            web.queue=pocket.Queue(queue.library,lambda j,d,p:shutil.copyfile(tmp/'test.mp4',d),prefs=queue.prefs)
            assert web.queue.paused and not web.queue.waiting
            return web.queue

        q=restart(q)
        library=q.library
        assert q.pending_tags==expected
        web.fresh_tag_detection=True
        visit('/web/tagforeign/video/test')
        until(lambda:js("return !$('save').disabled"))
        assert effective()==['Effective tags · outdoors, trip=fresh'],effective()
        visit(single)
        until(lambda:js("return !$('save').disabled && !!root.querySelector('.effectiveTags:not([hidden])')"))
        assert effective()==['Effective tags · '+', '.join(expected[c])]
        single_form='#results article .itemTagEditor'
        clickNode(single_form+' summary')
        edit(single_form,'replace','road trip, west\ntrip=summer')
        tags=single_form
        assert js(f"""return [...root.querySelectorAll('{tags} .tagText')].map(el=>el.textContent)""")==[
            'road trip, west','trip=summer']
        clickNode(tags+' button[aria-label="Remove road trip, west from this video"]')
        assert effective()==['Effective tags · trip=summer']
        assert js(f"return root.querySelector('{single_form} textarea').value")==''
        clickNode(tags+' fieldset button')
        assert effective()==['Effective tags · none']
        assert js(f"return root.activeElement===root.querySelector('{tags} textarea')")
        edit(single_form,'replace','')
        assert effective()==['Effective tags · none']
        edit(single_form,'merge','new')
        edit(single_form,'merge','trip=override')
        assert effective()==['Effective tags · new, trip=override']
        clickNode(single_form+' .tagActions button:last-child')
        until(lambda:effective()==['Effective tags · '+', '.join(expected[c])])
        edit(single_form,'merge','trip=override')
        assert effective()==['Effective tags · travel, single, trip=override']
        clickNode(tags+' button[aria-label="Remove trip=override from this video"]')
        edit(single_form,'merge','extra')
        assert effective()==['Effective tags · travel, single, extra']
        clickNode(single_form+' .tagActions button:last-child')
        until(lambda:effective()==['Effective tags · '+', '.join(expected[c])])
        click('save')
        until(lambda:len(q.waiting)==1)
        assert queue_tags(q)=={c:expected[c]} and c not in q.pending_tags

        # Activate the two source pages so the saved-list review can use their
        # verified tab identities and fresh source details.
        for path,key in ((first,a),(second,b)):
            visit(path)
            until(lambda:js(f"return !!GM_getValue('mockTab-{key}',null)"))
        visit(visit_path)
        js(f"window.batchTabs={{a:GM_getValue('mockTab-{a}'),b:GM_getValue('mockTab-{b}')}}")
        click('work')
        until(lambda:js("return !$('resumeSaved').hidden && !$('resumeSaved').disabled"))
        click('resumeSaved')
        until(lambda:js("return $('startSelected') && !$('startSelected').disabled"))
        dialog=js("return root.querySelector('.resumeDialog').textContent")
        assert all('Edited tags · '+', '.join(expected[key]) in dialog for key in (a,b)),dialog
        assert js("return root.querySelectorAll('.resumeChoice input:checked').length===2")
        click('startSelected')
        until(lambda:len(q.history)==2 and js("return !root.querySelector('.resumeDialog')"))
        assert q.paused and len(q.waiting)==1 and q.waiting[0]['id']==c
        click('pause')
        until(lambda:len(q.history)==3)
        assert not q.pending_tags and not q.paused
        for job in q.history:
            tags=expected[job['id']]
            assert job['filename']==', '.join(tags)+'.mp4'
            sidecar=(library/job['filename']).with_suffix('.json')
            assert json.loads(sidecar.read_text())['tags']==tags
        web.fresh_tag_detection=False
        q=new_queue('tag-hls-recovery')
        master='https://media.example.org/tag-master.m3u8'
        child='https://media.example.org/tag-track.m3u8'
        net.files[master]=b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=1280x720\ntag-track.m3u8\n'
        net.files[child]=TRACK
        try:
            stream='/web/tagstream/video/test'
            def ready_stream():
                until(lambda:js("return !$('hls').hidden && (!$('save').disabled || !$('reviewHls').hidden)"))
                if js("return $('save').disabled && !$('reviewHls').disabled"):
                    click('reviewHls')
                until(lambda:js("return !$('save').disabled && $('selectHls').checked"))
            visit(stream)
            ready_stream()
            click('editReviewTags')
            edit('#reviewTagForm','replace','stream\ntrip=old')
            click('save')
            until(lambda:len(q.waiting)==1)
            job,=q.waiting
            assert job['hls'] and job['info']['tags']==['stream','trip=old']
            key=job['id']
            q.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode='replace',tags=['stream','trip=kept'])))
            q=restart(q)
            assert q.pending_tags=={key:['stream','trip=kept']}
            assert b'tag-master.m3u8' not in q.session_path.read_bytes()

            web.fresh_tag_detection=True
            visit('/web/tagstreamother/video/test')
            ready_stream()
            assert effective()==['Effective tags · outdoors, trip=fresh'],effective()
            visit(stream)
            ready_stream()
            assert effective()==['Effective tags · stream, trip=kept'],effective()
            assert js("return $('hlsDetails').querySelector('.preview code').textContent")=='stream, trip=kept.mp4'
            click('save')
            until(lambda:len(q.waiting)==1)
            assert q.waiting[0]['id']==key and q.waiting[0]['hls']
            assert queue_tags(q)=={key:['stream','trip=kept']} and not q.pending_tags
        finally:
            del net.files[master],net.files[child]
        print('PASS · 100 pasted tag edits, item and batch isolation, playlist, single and HLS review, '
              'waiting selection, original-page and saved-list recovery, and three metadata saves')
    finally:
        web.fresh_tag_detection=False
        web.queue=original


def check_tag_routing(js,click,clickNode,web,request,url,tmp):
    original=web.queue
    state=tmp/'tag-routing'
    library=state/'library'
    trips=library/'Trips'
    cities=state/'Cities'
    trips.mkdir(parents=True)
    cities.mkdir()
    stages={}
    def fetch(job,path,rate):
        stages[job['id']]=path.parent.parent
        shutil.copyfile(tmp/'test.mp4',path)
    queue=pocket.Queue(library,fetch,prefs=state/'settings.json')
    assert not (queue.paused or queue.pending or queue.history)
    batches=[]
    action=queue.action
    def record(data):
        if data['op']=='previewRoutes':
            batches.append([row['info']['id'] for row in data['rows']])
        return action(data)
    queue.action=record
    queue.action(dict(op='settings',rights=True,metadata=True,embeddingMode='off'))
    queue.action(dict(op='pause',paused=True))

    def edit(form,tags,mode="replace"):
        selector=json.dumps(form)
        until(lambda:js(f"return !!root.querySelector({selector}).querySelector('textarea')"))
        js(f"const form=root.querySelector({selector});"
           f"form.querySelector('select').value='{mode}';"
           f"form.querySelector('textarea').value={json.dumps(tags)}")
        clickNode(f'{form} .tagActions button:first-of-type')
        until(lambda:js(f"return !!root.querySelector({selector}).querySelector('[role=status]').textContent"))

    def paths(container):
        return js(f"return [...$('{container}').querySelectorAll('small.routePath')].map(n=>n.textContent)")

    # Simulate a tighter filename limit on just one filesystem, through
    # both the path preview and the descriptor used to publish the files.
    pathconf,fpathconf=os.pathconf,os.fpathconf
    def limit(path,key):
        return 21 if path==trips and key=='PC_NAME_MAX' else pathconf(path,key)
    def fd_limit(fd,key):
        return 21 if os.path.samestat(os.fstat(fd),trips.stat()) and key=='PC_NAME_MAX' else fpathconf(fd,key)

    web.queue=queue
    try:
        with patch.object(os,'pathconf',limit),patch.object(os,'fpathconf',fd_limit):
            request('/url',{'url':url+'/streamonly/video/test'})
            click('toggle')
            until(lambda:js("return !$('tagRoutes').hidden"))
            click('settings')
            clickNode('#tagRoutes summary')
            for count,(tag,folder) in enumerate([('travel','Trips'),('city',str(cities)),('forest',str(trips)),
                                                 ('beta','Trips'),('censor',str(cities))],1):
                js(f"$('routeTag').value='{tag}';$('routeFolder').value={json.dumps(folder)}")
                click('addRoute')
                until(lambda:js("return $('routeList').childElementCount")==count)
            assert not batches,batches
            assert js("""const tag=$('routeTag').getBoundingClientRect(),folder=$('routeFolder').getBoundingClientRect();
                const add=$('addRoute').getBoundingClientRect();
                return tag.x===folder.x && tag.width===folder.width && tag.bottom<folder.top && add.width<tag.width;""")
            assert js(r"""const {color,backgroundColor}=getComputedStyle($('routeTag'));
                const channels=value=>value.match(/\d+/g).slice(0,3).map(Number);
                return channels(color).every(n=>n>200) && channels(backgroundColor).every(n=>n<70);""")
            click('videos')
            until(lambda:js("return !!$('hlsDetails').querySelector('.preview:not([hidden]) code')"))
            click('editReviewTags')
            edit('#reviewTagForm','travel\ncity')
            until(lambda:js("return $('hlsDetails').querySelectorAll('.routeChoice').length===2"))
            def pattern(value):
                return js(f"""const input=$('pattern');
                    input.value={json.dumps(value)};input.dispatchEvent(new Event('input'));
                    const box=$('hlsDetails').querySelector('.preview');
                    return [box.hidden,box.querySelector('code')?.textContent,$('save').disabled]""")
            assert pattern('Echoes - {tags}')==[False,'Echoes - travel, city.mp4',True]
            clickNode('#hlsDetails .routeChoice')
            until(lambda:js("return $('hlsDetails').querySelector('.preview summary code')?.textContent.includes('…')"))
            pattern('{title}')
            click('resetTags')
            until(lambda:js("return !$('hlsDetails').querySelector('.routeChoice')"))
            click('editReviewTags')
            click('pasteGroup')
            web.spaced_tags=True
            request('/alert/text',{'text':'\n'.join(url+f'/tag00{i}/video/test' for i in range(6))})
            request('/alert/accept',{})
            until(lambda:js("return $('note').textContent.startsWith('Reviewed 6 of 6 group')"))
            until(lambda:paths('results')==['Save to '+str(trips)]*6)
            # Ready cards get a destination without waiting for the rest.
            # Request grouping can vary, but each card needs exactly one check.
            pasted=[key for ids in batches for key in ids if key.startswith('tag00')]
            assert sorted(pasted)==[f'tag00{i}' for i in range(6)],batches
            assert js("return !$('save').disabled && !root.querySelector('.routeChoice')")
            last='#results article:last-child .itemTagEditor'
            clickNode(last+' summary')
            clickNode(last+' button[aria-label="Remove trip = old from this video"]')
            until(lambda:js(f"return root.querySelector('{last} [role=status]').textContent")!='')
            assert js(f"return [...root.querySelectorAll('{last} .tagText')].map(t=>t.textContent)")==['travel']
            clickNode(last+' .tagActions button:last-child')
            clickNode(last+' summary')
            click('editReviewTags')
            edit('#reviewTagForm','beta')
            third='#results article:nth-child(3)'
            form=third+' .itemTagEditor'
            clickNode(form+' summary')
            edit(form,'censor','merge')
            until(lambda:js("return root.querySelectorAll('.routeChoice').length===2 && $('save').textContent==='Download 5 ready'"))
            assert js(f"""const editor=root.querySelector('{form}');
                return editor.open && editor.matches('.effectiveTags') &&
                    editor.querySelectorAll(':scope > summary').length===1 &&
                    editor.querySelector('.tagInput textarea').value==='' &&
                    editor.querySelectorAll('.tagInput .tagText').length===2"""),'expected one item tag field'
            remove=third+' .effectiveTags button[aria-label="Remove beta from this video"]'
            assert js(f"return !!root.querySelector('{remove}')"),'missing per-video remove button'
            edit(form,'local','merge')
            assert js(f"return [...root.querySelectorAll('{form} .tagText')].map(t=>t.textContent)")==[
                'beta','censor','local']
            clickNode(form+' button[aria-label="Remove local from this video"]')
            js(f"root.querySelector('{form} textarea').value='draft tag'")
            clickNode(remove)
            assert js(f"return root.querySelector('{form} textarea').value")=='draft tag'
            js(f"root.querySelector('{form} textarea').value=''")
            routed=['Save to '+str(folder) for folder in [trips,trips,cities,trips,trips,trips]]
            until(lambda:paths('results')==routed and js("return !$('save').disabled"))
            clickNode(third+' .effectiveTags button[aria-label="Remove censor from this video"]')
            until(lambda:paths('results')[2]=='Save to '+str(library))
            assert js(f"return root.querySelector('{form} textarea').value")==''
            edit(form,'censor','merge')
            until(lambda:paths('results')==routed)
            clickNode(form+' .tagActions button:last-child')
            until(lambda:paths('results')==['Save to '+str(trips)]*6)
            edit(form,'censor','merge')
            until(lambda:js("return root.querySelectorAll('.routeChoice').length===2 && $('save').textContent==='Download 5 ready'"))
            clickNode(remove)
            until(lambda:paths('results')==routed)
            assert js("""return [...root.querySelectorAll('.tagEditor label')].every(label=>
                label.textContent.includes('one per line') && label.textContent.includes('commas'))""")
            edit('#reviewTagForm','beta\nshared')
            until(lambda:js(f"""return [...root.querySelectorAll('{third} .effectiveTags .tagText')]
                .map(el=>el.textContent)""")==['shared','censor'])
            edit('#reviewTagForm','beta')
            until(lambda:paths('results')==routed)
            for index,tags in enumerate(['travel\ncity','travel\ncity','other'],4):
                form=f'#results article:nth-child({index}) .itemTagEditor'
                clickNode(form+' summary')
                edit(form,tags)
            until(lambda:js("return root.querySelectorAll('.routeChoice').length===4 && $('save').textContent==='Download 4 ready'"))
            clickNode('#results article:nth-child(4) .routeChoice')
            assert js("return $('save').textContent==='Download 5 ready' && !$('save').disabled")
            assert js("""const row=$('results').querySelector('article:nth-child(5)');
                return row.querySelector('.preview:not([hidden]) summary code')?.textContent""")=='Tag fixture tag004.mp4'
            clickNode('#results article:nth-child(5) .routeChoice:last-child')
            expected=[trips,trips,cities,trips,cities,library]
            destinations=['Save to '+str(folder) for folder in expected]
            until(lambda:paths('results')==destinations and js("return !$('save').disabled"))
            names=['Tag fixtu…g000','Tag fixtu…g001','Tag fixture tag002',
                   'Tag fixtu…g003','Tag fixture tag004','Tag fixture tag005']
            previews=js("return [...$('results').querySelectorAll('.preview summary code')].map(n=>n.textContent)")
            assert previews==[name+'.mp4' for name in names],previews
            click('save')
            until(lambda:len(queue.waiting)==6)
            assert [job['info']['tags'] for job in queue.waiting][:3]==[['beta'],['beta'],['censor']]
            click('work')
            clickNode('#waitingTags summary')
            until(lambda:js("return $('entries').querySelectorAll('.waitingTagPick').length===6"))
            clickNode('#entries .item:first-child .waitingTagPick')
            edit('#waitingTagForm','city')
            assert queue.waiting[0]['info']['tags']==['city']
            assert paths('entries')==destinations
            click('settings')
            js("$('routeList').querySelector('button').scrollIntoView({block:'center'})")
            clickNode('#routeList button')
            try:
                until(lambda:len(queue.config['tagRoutes'])==4)
            except AssertionError:
                raise AssertionError((queue.config['tagRoutes'],js("return [$('saved').textContent,$('note').textContent,$('routeList').innerText]"))) from None
            click('work')
            assert paths('entries')==destinations
            click('pause')
            try:
                until(lambda:len(queue.history)==6 or queue.failed)
                assert not queue.failed
            except AssertionError:
                with queue.guard:
                    raise AssertionError(dict(paused=queue.paused, saved=len(queue.history),
                        waiting=[job['id'] for job in queue.waiting],
                        active={key:job['state'] for key,job in queue.active.items()},
                        failed={key:job['state'] for key,job in queue.failed.items()})) from None
            for i,(folder,name) in enumerate(zip(expected,names)):
                assert stages[f'tag00{i}']==Path(os.environ.get('TMPDIR') or '/var/tmp').resolve()
                assert (folder/(name+'.mp4')).read_bytes()==(tmp/'test.mp4').read_bytes()
                metadata=json.loads((folder/(name+'.json')).read_text())
                assert metadata['id']==f'tag00{i}'
                if i==0:
                    assert metadata['tags']==['city']
                if i==2:
                    assert metadata['tags']==['censor']
            print('PASS · tag route settings, per-item review, waiting edits, staging, six media and sidecar pairs')
    finally:
        web.spaced_tags=False
        web.queue=original


def check_panel_persistence(js,click,clickNode,drag,frame,web,request,url,restart,case):
    video=url+'/live/video/title'
    playlist=url+'/p/playlist/list'
    web.queue.action(dict(op='settings',rights=True,dock='float'))
    request('/url',{'url':video+{'private':'#private-window','container':'#container'}.get(case,'')})
    click('toggle')
    until(lambda:js("return root && !$('save').disabled"))
    if case=='container':
        assert js("return sessionStorage.registered==='video' && !$('collect').hidden && !$('collect').disabled")
        click('collect')
        until(lambda:js("return !$('refreshTabs').hidden && !$('backToPage').hidden"))
        click('backToPage')
        start_independent_review(js,click,until)
        until(lambda:js("return !$('collect').hidden && !$('collect').disabled && !$('save').disabled"))
        print('PASS · ordinary Firefox containers keep Collect tabs through a return to the page')
        return
    if case=='private':
        assert js("return !sessionStorage.getItem('registered')"), 'Private evidence was registered'
        assert js("""return !$('collect').hidden && $('collect').disabled &&
            !$('collectHelp').hidden && $('collectHelp').textContent.includes('normal Firefox window')""")
        print('PASS · private windows explain collection and omit Tampermonkey tab evidence')
        return

    click('settings')
    click('sticky')
    if case=='playlist':
        counts=web.requests.count('/p-a/playlist/one')
        js("""document.querySelector('script[type="application/ld+json"]').remove();
            history.pushState(null,'','/p/playlist/list');
            document.body.innerHTML='<a href=/p-a/playlist/one>Entry</a>';""")
        until(lambda:js("return !$('scan').hidden && !$('reviewPanel').hidden"))
        assert web.requests.count('/p-a/playlist/one')==counts
        click('videos')
        until(lambda:web.requests.count('/p-a/playlist/one')>counts)
        print('PASS · Videos explicitly starts review on a sticky playlist')
        return

    first=request('/window',method='GET')
    second=request('/window/new',{'type':'window'})['handle']
    request('/window',{'handle':second})
    request('/url',{'url':video})
    until(lambda:js("return root && !$('rights').disabled"))
    if case=='placement':
        drag('resizeY',100)
        before=frame()[:4]
        assert js("return !!$('movePanel')"), 'Missing floating drag handle'
        drag('movePanel',(-110,-70))
        floating=frame()[:4]
        assert floating[:2]==[before[0]-110,before[1]-70], (before,floating)
        assert before[2:]==floating[2:]
        request('/window',{'handle':first})
        until(lambda:frame()[:4]==floating)
        clickNode('button[data-dock="left"]')
        drag('resizeX',80)
        pinned=frame()[:4]
        request('/window',{'handle':second})
        until(lambda:frame()[:4]==pinned)
        clickNode('button[data-dock="float"]')
        assert frame()[:4]==floating
        rect=request('/window/rect',method='GET')
        request('/window/rect',{'width':580,'height':420})
        # WebDriver can return before Firefox dispatches the window resize event.
        def fits_small_window():
            x,y,w,h,*_,vw,vh=frame()
            return vw<=580 and vh<=420 and 0<=x and 0<=y and x+w<=vw and y+h<=vh
        until(fits_small_window)
        assert frame()[2:4]!=floating[2:4],frame()
        request('/window/rect',rect)
        until(lambda:frame()[:4]==floating)
        clickNode('button[data-dock="left"]')
        restart()
        request('/url',{'url':video+'#offline-panel'})
        until(lambda:js("return root && $('toggle').hidden"))
        assert js("return $('rights').disabled")
        click('settings')
        until(lambda:js("return $('online').textContent==='Offline' && !$('warning').hidden && $('connection').open"))
        assert frame()[:4]==pinned
        clickNode('button[data-dock="float"]')
        assert frame()[:4]==floating
        print('PASS · placement across windows, viewport sizes and Firefox restart with helper offline')
        return

    js("window.savedSticky=localStorage.stickyPanel")
    click('dismiss')
    assert js("return !!$('dismissEverywhere')"), 'Missing Close everywhere control'
    click('dismissEverywhere')
    assert js("return !root && sessionStorage.registered==='empty' && localStorage.stickyPanel===savedSticky")
    request('/window',{'handle':first})
    until(lambda:js("return !root"))
    js("GM_setValue('stickyPanel',{...GM_getValue('stickyPanel'),change:!GM_getValue('stickyPanel').change})")
    request('/window',{'handle':second})
    assert js("return !root")
    request('/url',{'url':playlist})
    assert js("return !root && !window.helperCalls")
    third=request('/window/new',{'type':'tab'})['handle']
    request('/window',{'handle':third})
    request('/url',{'url':video})
    assert js("return !root && !window.helperCalls")
    restart()
    request('/url',{'url':video})
    assert js("return !root && !window.helperCalls")
    click('toggle')
    until(lambda:js("return root && $('sticky').checked && $('toggle').hidden"))
    count=web.requests.count('/p-a/playlist/one')
    request('/url',{'url':playlist})
    until(lambda:js("return root && $('sticky').checked && !$('scan').hidden"))
    assert web.requests.count('/p-a/playlist/one')==count
    click('settings')
    js("window.openPocket()")
    until(lambda:web.requests.count('/p-a/playlist/one')>count)
    print('PASS · Close everywhere survives broadcasts, navigation and Firefox restart')


def run(tmp,paired_only=False,duplicate_candidates_only=False,filename_fallback_only=False,
        tag_editing_only=False,tag_routing_only=False,panel_case=None,core_only=False,fresh_only=False):
    source=tmp/'test.mp4'
    clip(source)
    release=threading.Event()
    calls=[]
    def local(job,path,rate):
        calls.append(job['id'])
        if job['id']=='e' and calls.count('e')==1:
            raise pocket.Problem('Network timeout')
        if job['id']=='f':
            if job['cancel'].wait(10):
                raise pocket.Problem('Cancelled')
        job['state']='Downloading'
        job['meter'].begin()
        job['total']=104857600
        job['received']=52428800
        job['meter'].record(job['received'])
        release.wait(40)
        job['received']=job['total']
        shutil.copyfile(source,path)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    driver=subprocess.Popen(['geckodriver','--port',str(port),'--profile-root',str(tmp)],
                            stdout=subprocess.DEVNULL)
    session=''
    def request(path,params=None,method='POST'):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=50)
        try:
            conn.request(method,session+path,json.dumps(params) if params is not None else None,
                         {'Content-Type':'application/json'})
            r=conn.getresponse()
            value=json.load(r)['value']
            if r.status>=400:
                raise RuntimeError(str(value)[:480])
            return value
        finally:
            conn.close()
    def end_session():
        # Restart tests leave other windows active. Let visibilitychange and
        # pagehide finish in each one before Marionette tears down its scripts.
        try:
            for handle in request('/window/handles',method='GET'):
                request('/window',{'handle':handle})
                request('/url',{'url':url+'/finished'})
        finally:
            request('',method='DELETE')
    def ready():
        try:
            return request('/status',method='GET')['ready']
        except ConnectionRefusedError:
            return False
    def js(body):
        panel="const root=window.pairedRoot??document.documentElement?.lastElementChild?.shadowRoot;"
        return request('/execute/sync',dict(script=panel+"const $=id=>root.getElementById(id);"+body,args=[]))
    def press(target):
        # Existing action checks also exercise controls inside the new Settings,
        # maintenance and history folds. Do not open the summary under test.
        request('/execute/sync',dict(script="""
          const target=arguments[0];
          for(let parent=target.parentElement;parent;parent=parent.parentElement){
            if(parent.tagName==='DETAILS' && target!==parent.firstElementChild &&
               !parent.firstElementChild?.contains(target) &&
               (parent.closest('#preferences,#settingsStatus,#queue'))) parent.open=true;
          }
        """,args=[target]))
        request('/element/'+next(iter(target.values()))+'/click',{})
    def click(key):
        if key=='close':
            click('dismiss')
        if key in ('filterAll','filterExceptions','filterUpgrades','filterCurrent','filterSelected'):
            click('reviewFilterButton')
        if key in ('checkDuplicates','bulkUpgrade','reviewMatches','skipMatches','dismissCurrent',
                   'resolveConflicts','editReviewTags','editFilename','dismissLow','dismissQueued'):
            click('reviewActionButton')
        if key=='toggle' and js("return !root"):
            js("return window.openPocket()")
            return
        target=js("return $('jobs').querySelector('.queueActions button:last-child')" if key=='jobAction' else "return $('"+key+"');")
        press(target)
    def clickNode(selector):
        if selector.startswith('button[data-dock'):
            click('positionMenu')
        target=js("return root.querySelector("+json.dumps(selector)+")")
        press(target)
    def frame():
        return js("""const p=root.querySelector('section').getBoundingClientRect();
          const n=root.querySelector('nav').getBoundingClientRect();
          return [p.x,p.y,p.width,p.height,n.x,n.y,n.width,n.height,innerWidth,innerHeight]""")
    def stable():
        request('/execute/async',dict(script="const finish=arguments[0]; requestAnimationFrame(()=>requestAnimationFrame(()=>finish(true)));",args=[]))
        before=frame()
        for name in ('work','done','settings','videos'):
            click(name)
            assert frame()==before, (name,before,frame())
            click('positionMenu')
            assert js('''return [...root.querySelectorAll('button[data-dock]')].every(btn=>{
                const b=btn.getBoundingClientRect();
                return b.width>0 && b.height>0 && b.x>=0 && b.y>=0 && b.right<=innerWidth && b.bottom<=innerHeight;
            })''')
            click('positionMenu')
    def dock(side):
        clickNode('button[data-dock="'+side+'"]')
        assert js("return root.querySelector('[data-dock][aria-pressed=true]').dataset.dock")==side
        assert js("return $('positionMenu').textContent")==('Floating' if side=='float' else 'Pinned '+side)+' ▾'
        until(lambda:web.queue.config['dock']==side)
        x,y,w,h,*_,vw,vh=frame()
        if side=='float':
            assert x>0 and y>0 and h<vh
        else:
            assert y==0 and h==vh
            assert x==(0 if side=='left' else vw-w)
        verifySpace(side)
    def verifySpace(side):
        x,y,w,h,*_,vw,vh=frame()
        edges=js("""return ['body','main','header'].map(s=>{
            const r=document.querySelector(s).getBoundingClientRect();
            return [r.left,r.right];
        })""")
        for left,right in edges:
            if side=='left':
                assert abs(left-w)<1 and abs(right-vw)<1,(edges,frame())
            elif side=='right':
                assert abs(left)<1 and abs(right-x)<1,(edges,frame())
            else:
                assert abs(left)<1 and abs(right-vw)<1,(edges,frame())
    def drag(element,delta):
        x,y=js("const r=$('"+element+"').getBoundingClientRect(); return [Math.round(r.x+r.width/2), Math.round(r.y+r.height/2)]")
        if element=='movePanel':
            dx,dy=delta
        else:
            dx,dy=(delta,0) if element=='resizeX' else (0,delta)
        request('/actions',{'actions':[{'type':'pointer','id':'mouse','parameters':{'pointerType':'mouse'},'actions':[
            {'type':'pointerMove','x':x,'y':y,'duration':0},
            {'type':'pointerDown','button':0},
            {'type':'pointerMove','x':x+dx,'y':y+dy,'duration':130},
            {'type':'pointerUp','button':0}]}]})
        request('/actions',method='DELETE')
    def queue_mouse(selector,edge=None):
        x,y=js("const n=root.querySelector("+json.dumps(selector)+");n.scrollIntoView({block:'nearest'});"
               "const r=n.getBoundingClientRect();return [Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)]")
        button=2 if edge is None else 0
        actions=[dict(type='pointerMove',x=x,y=y,duration=0),dict(type='pointerDown',button=button)]
        def pointer(steps):
            request('/actions',{'actions':[dict(type='pointer',id='mouse',parameters=dict(pointerType='mouse'),actions=steps)]})
        try:
            if edge is not None:
                row_edge=("$('entries').lastChild.getBoundingClientRect().bottom-10" if edge=='end'
                          else "$('entries').firstChild.getBoundingClientRect().top+10")
                def geometry():
                    return js("const view=$('jobs').getBoundingClientRect();"
                              f"return [Math.round({row_edge}),Math.ceil(Math.max(0,view.top))+2,"
                              "Math.floor(Math.min(innerHeight,view.bottom))-2]")
                end,top,bottom=geometry()
                if not top<=end<=bottom:
                    # Scrolling the handle into view can clip the drop target. Keep the
                    # pointer down at the scroll edge until the queue reveals that row.
                    hover=top if edge=='start' else bottom
                    pointer(actions+[dict(type='pointerMove',x=x,y=hover,duration=160)])
                    actions=[]
                    def visible():
                        target,low,high=geometry()
                        return low<=target<=high
                    until(visible)
                    end,_,_=geometry()
                actions.append(dict(type='pointerMove',x=x,y=end,duration=160))
            pointer(actions+[dict(type='pointerUp',button=button)])
        finally:
            request('/actions',method='DELETE')
        if edge is None:
            until(lambda:js("return $('rowMenu').matches(':popover-open')"))
            assert js("const r=$('rowMenu').getBoundingClientRect();return r.x>=0 && r.y>=0 && r.right<=innerWidth && r.bottom<=innerHeight")
    def capture(name,selector="section"):
        if not os.getenv('POCKET_PREVIEW'):
            return
        target=js("return root.querySelector("+json.dumps(selector)+")")
        encoded=request('/element/'+next(iter(target.values()))+'/screenshot',method='GET')
        Path(os.environ['POCKET_PREVIEW'],name+'.png').write_bytes(base64.b64decode(encoded))
    with pocket.ThreadingHTTPServer(('127.0.0.1',0),Fixture) as web:
        net=BrowserHTTPS({'https://media.example.org/list.m3u8':MASTER,'https://media.example.org/second.m3u8':MASTER,
                       'https://cdn.example.org/from-player.m3u8?private=1':MASTER,
                       'https://cdn.example.org/high.m3u8':TRACK.replace(b'#EXTINF',b'#EXT-X-KEY:METHOD=AES-128,URI="key"\n#EXTINF'),
                       'https://cdn.example.org/middle.m3u8':TRACK,
                       'https://cdn.example.org/multi.m3u8':lambda:Response(b'',404),
                       'https://cdn.example.org/small.m3u8':lambda:Response(b'',410),
                       'https://media.example.org/mid.m3u8':TRACK,'https://media.example.org/low.m3u8':TRACK,
                       'https://audio.example.org/en.m3u8':TRACK})
        pocket.DirectConnection=net
        pocket.hls.retry_pause=lambda:None
        web.requests=[]
        web.key='a'*64
        web.queue=pocket.Queue(tmp/'library',local,debug_path=tmp/'TubePocket-debug.log')
        pocket.HOST='%s:%d'%web.server_address
        url='http://'+pocket.HOST
        threading.Thread(target=web.serve_forever,daemon=True).start()
        try:
            until(ready)
            prefs={'browser.shell.checkDefaultBrowser':False,'dom.max_script_run_time':10,'network.proxy.type':1,
                   'network.proxy.http':'127.0.0.1','network.proxy.http_port':1,
                   'network.proxy.ssl':'127.0.0.1','network.proxy.ssl_port':1,
                   'network.proxy.no_proxies_on':'127.0.0.1','network.prefetch-next':False}
            caps={'browserName':'firefox','moz:firefoxOptions':{'args':['-headless'],'prefs':prefs}}
            resp=request('/session',{'capabilities':{'alwaysMatch':caps}})
            session='/session/'+resp['sessionId']
            print('Firefox',resp['capabilities']['browserVersion'])
            firefox_process=Path('/proc')/str(resp['capabilities']['moz:processID'])
            class OnlyFixtureProcess:
                def iterdir(self):
                    return iter([firefox_process])
            assert pocket.firefox_running(OnlyFixtureProcess())
            first=request('/window',method='GET')
            def restart_session(capabilities):
                nonlocal session
                if session:
                    end_session()
                    session=''
                response=request('/session',{'capabilities':{'alwaysMatch':capabilities}})
                session='/session/'+response['sessionId']

            def panel_case_run(case):
                profile=tmp/('panel-profile-'+case)
                profile.mkdir()
                panel_caps={'browserName':'firefox','moz:firefoxOptions':{
                    'args':['-headless','-profile',str(profile)],'prefs':prefs}}
                def restart():
                    restart_session(panel_caps)
                restart()
                original=web.queue
                try:
                    web.queue=pocket.Queue(tmp/('panel-library-'+case))
                    check_panel_persistence(js,click,clickNode,drag,frame,web,request,url,restart,case)
                finally:
                    web.queue=original
            panel_cases=('private','container','playlist','closure','placement')

            def run_fresh_cases():
                # These cases each start with fresh Firefox storage.
                restart_session(caps)
                check_filename_fallback(js,click,clickNode,web,request,url,tmp)
                restart_session(caps)
                check_tag_editing(js,click,clickNode,web,net,request,url,tmp)
                restart_session(caps)
                check_tag_routing(js,click,clickNode,web,request,url,tmp)
                restart_session(caps)
                from browser_bulk import check_bulk_review
                check_bulk_review(js,click,clickNode,web,request,url,tmp,until)
                from browser_progressive import check_progressive
                restart_session(caps)
                check_progressive(js,click,clickNode,web,request,url,tmp,until)
                from browser_views import check_draft_restart, check_views
                restart_session(caps)
                check_draft_restart(js,click,clickNode,web,request,url,tmp,until,lambda:restart_session(caps))
                restart_session(caps)
                check_views(js,click,clickNode,web,net,request,url,tmp,capture,until)
                from browser_completed import check_completed_restart
                restart_session(caps)
                check_completed_restart(js,click,clickNode,web,request,url,tmp,until)
                for case in panel_cases:
                    panel_case_run(case)

            if fresh_only:
                prepare_paired(web,tmp)
                return run_fresh_cases()
            if panel_case:
                for case in panel_cases if panel_case=='all' else (panel_case,):
                    panel_case_run(case)
                return
            if sys.argv[1:]==['--index-only']:
                check_index_progress(js,click,web,request,url,tmp)
                check_scan_limits(js,click,web,request,url,tmp)
                check_duplicate_candidates(js,click,clickNode,web,request,url,tmp)
                return check_batch_panel(js,click,clickNode,web,request,url,tmp)
            if duplicate_candidates_only:
                return check_duplicate_candidates(js,click,clickNode,web,request,url,tmp)
            if tag_editing_only:
                return check_tag_editing(js,click,clickNode,web,net,request,url,tmp)
            if tag_routing_only:
                return check_tag_routing(js,click,clickNode,web,request,url,tmp)
            if filename_fallback_only:
                prepare_paired(web,tmp)
                return check_filename_fallback(js,click,clickNode,web,request,url,tmp)
            if sys.argv[1:]==['--streams-only']:
                prepare_paired(web,tmp)
                web.queue.action(dict(op='settings',rights=True))
                web.queue.action(dict(op='pause',paused=True))
                request('/url',{'url':url+'/web/empty#idle'})
                js("GM_setValue('autoHls',false);GM_setValue('qualityPicker',true)")
                request('/url',{'url':url+'/web/streams'})
                return check_streams(js,click,clickNode,web.queue,net)
            if sys.argv[1:]==['--bulk-only']:
                from browser_bulk import check_bulk_review
                prepare_paired(web,tmp)
                return check_bulk_review(js,click,clickNode,web,request,url,tmp,until)
            if sys.argv[1:]==['--progressive-only']:
                from browser_progressive import check_progressive
                prepare_paired(web,tmp)
                return check_progressive(js,click,clickNode,web,request,url,tmp,until)
            if sys.argv[1:]==['--draft-only']:
                from browser_views import check_draft_restart
                prepare_paired(web,tmp)
                return check_draft_restart(js,click,clickNode,web,request,url,tmp,until,lambda:restart_session(caps))
            if sys.argv[1:]==['--views-only']:
                from browser_views import check_views
                prepare_paired(web,tmp)
                return check_views(js,click,clickNode,web,net,request,url,tmp,capture,until)
            if sys.argv[1:]==['--completed-restart-only']:
                from browser_completed import check_completed_restart
                prepare_paired(web,tmp)
                return check_completed_restart(js,click,clickNode,web,request,url,tmp,until)
            from browser_cards import check_review_cards
            if sys.argv[1:]==['--cards-only']:
                prepare_paired(web,tmp)
                return check_review_cards(js,click,clickNode,web,net,request,url,tmp,capture,until)
            if sys.argv[1:]==['--settings-only']:
                from browser_settings import check_review_limit, check_settings
                request('/url',{'url':url+'/web/discovery'})
                click('toggle')
                until(lambda:js("return root && !$('rights').disabled"))
                check_settings(js,click,clickNode,request,web.queue,until,capture,preview=True)
                return check_review_limit(js,click,clickNode,request,url,web.queue,until)
            if sys.argv[1:]==['--status-only']:
                from browser_status import check_panel_status
                prepare_paired(web,tmp)
                return check_panel_status(js,click,clickNode,web,request,url,tmp,until,row)
            if sys.argv[1:]==['--footers-only']:
                prepare_paired(web,tmp)
                check_panel_footers(js,click,clickNode,web,request,url,tmp,capture)
                return check_presentation(js,click,clickNode,web,request,url,tmp)
            if sys.argv[1:]==['--taglines-only']:
                return check_panel_taglines(js,click,clickNode,web,request,url,tmp)
            if sys.argv[1:]==['--unified-only']:
                prepare_paired(web,tmp)
                return check_unified(js,click,clickNode,web,net,request,url,tmp,capture,queue_mouse)
            if sys.argv[1:]==['--resume-only']:
                prepare_paired(web,tmp)
                check_queue_resume(js,click,clickNode,web,request,url,tmp)
                return check_mixed_recovery(js,click,clickNode,web,request,url,tmp,queue_mouse)
            if sys.argv[1:]==['--review-only']:
                prepare_paired(web,tmp)
                check_saved_review_merge(js,click,clickNode,web,request,url,tmp)
                check_saved_redirects(js,click,web,request,url,tmp)
                check_review_retention(js,click,clickNode,web,request,url,tmp)
                check_providers(js,click,clickNode,web,net,request,url,tmp,capture)
                check_group_review(js,click,web,request,url,tmp)
                return check_tag_editing(js,click,clickNode,web,net,request,url,tmp)
            if sys.argv[1:]==['--provider-only']:
                prepare_paired(web,tmp)
                return check_providers(js,click,clickNode,web,net,request,url,tmp,capture)
            check_paired(js,click,web,net,request,url,tmp)
            check_review_cards(js,click,clickNode,web,net,request,url,tmp,capture,until)
            check_unified(js,click,clickNode,web,net,request,url,tmp,capture,queue_mouse)
            from browser_settings import check_review_limit, check_settings
            request('/url',{'url':url+'/web/discovery'})
            click('toggle')
            until(lambda:js("return root && !$('rights').disabled"))
            check_settings(js,click,clickNode,request,web.queue,until,capture)
            check_review_limit(js,click,clickNode,request,url,web.queue,until)
            check_providers(js,click,clickNode,web,net,request,url,tmp,capture)
            check_best_quality(js,click,clickNode,web,net,request,url,tmp,paired=True)
            if paired_only:
                return
            check_native_linked_close(js,click,web,request,url,tmp)
            check_history_address(js,click,clickNode,web,request,url,tmp,queue_mouse)
            check_best_quality(js,click,clickNode,web,net,request,url,tmp)
            check_discovery(js,click,web,net,request,url,tmp)
            check_extension_reader(js,request,url,tmp)
            request('/url',{'url':url+'/template'})
            js("window.openPocket()")
            assert js("return window.helperCalls") == 0
            assert js("return document.body.textContent.includes('private/TubePocket.user.js')")
            check_presentation(js,click,clickNode,web,request,url,tmp)
            check_panel_taglines(js,click,clickNode,web,request,url,tmp)
            check_panel_footers(js,click,clickNode,web,request,url,tmp,capture)
            from browser_status import check_panel_status
            check_panel_status(js,click,clickNode,web,request,url,tmp,until,row)
            check_group_review(js,click,web,request,url,tmp)
            check_review_retention(js,click,clickNode,web,request,url,tmp)
            check_saved_redirects(js,click,web,request,url,tmp)
            check_saved_review_merge(js,click,clickNode,web,request,url,tmp)
            check_queue_resume(js,click,clickNode,web,request,url,tmp)
            check_mixed_recovery(js,click,clickNode,web,request,url,tmp,queue_mouse)
            check_index_progress(js,click,web,request,url,tmp)
            check_scan_limits(js,click,web,request,url,tmp)
            check_duplicate_candidates(js,click,clickNode,web,request,url,tmp)
            check_batch_panel(js,click,clickNode,web,request,url,tmp)
            check_quality_history(js,click,clickNode,web,request,url,tmp)
            check_video_queue(js,click,clickNode,web,request,url,tmp,capture)
            # Two pending saves must not both write after the first reply.
            request('/url',{'url':url+'/other/video/title'})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            click('settings')
            js("window.holdSettings=true;window.settingsWrites=0")
            click('metadata')
            until(lambda:js("return !!window.releaseSettings"))
            click('preallocate')
            js("$('embeddingMode').value='keywords';$('embeddingMode').dispatchEvent(new Event('input'))")
            js("window.releaseSettings()")
            until(lambda:js("return $('saved').textContent==='Saved'"))
            assert js("return window.settingsWrites===2")
            assert web.queue.config['preallocate'] and web.queue.config['embeddingMode']=='keywords' and not web.queue.config['metadata']
            # A new script paired temporarily with an older helper exposes
            # only its supported choices and sends the legacy boolean.
            js("window.holdSettings=false;window.legacyEmbedding=true")
            until(lambda:js("return $('embeddingMode').options[0].disabled"))
            js("$('embeddingMode').value='off';$('embeddingMode').dispatchEvent(new Event('input'))")
            until(lambda:web.queue.config['embeddingMode']=='off')
            assert js("return window.legacySettings.embedTags===false && !('embeddingMode' in window.legacySettings)")
            js("window.legacyEmbedding=false")
            until(lambda:js("return !$('embeddingMode').options[0].disabled"))
            web.queue.action(dict(op='settings',preallocate=False,embedTags=False,metadata=True))
            request('/url',{'url':url+'/blank'})
            js("sessionStorage.removeItem('registered')")
            # Idle polling must not reactivate the helper. Another tab changing
            # the queue must still wake an open panel without a polling timer.
            web.queue.on_demand=True
            request('/url',{'url':url+'/other/video/title#idle'})
            assert js("return !root && !window.helperCalls && !sessionStorage.getItem('registered')")
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert js("window.pollNow(); return window.statusCalls===1")
            js("""(async()=>{
                const valid=new ReadableStream({start(c){
                    c.enqueue(new Uint8Array([195]));c.enqueue(new Uint8Array([169]));c.close();
                }});
                window.decoded=await testHtml(new Response(valid));
                window.truncated=await testHtml(new Response(new Uint8Array([65,195])));
                const oversized=new ReadableStream({
                    pull(c){c.enqueue(new Uint8Array(1000000))},
                    cancel(){window.cancelledPage=true}
                });
                try{await testHtml(new Response(oversized))}
                catch(e){window.pageError=e.message}
            })()""")
            until(lambda:js("return window.cancelledPage && window.pageError==='Oversized page'"))
            assert js("return window.decoded==='é' && window.truncated==='A�'")
            remote=request('/window/new',{'type':'tab'})['handle']
            request('/window',{'handle':remote})
            request('/url',{'url':url+'/other/video/title#idle'})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            click('work')
            click('pause')
            until(lambda:web.queue.paused)
            request('/window',{'handle':first})
            until(lambda:js("return $('helperState').textContent.includes('Queue paused')"))
            assert js("return window.statusCalls===2 && window.reusedHistory")
            click('close')
            until(lambda:js("return window.badgeReplies>0"))
            assert js("return window.badgeTimers===0")
            click('toggle')
            until(lambda:js("return $('helperState').textContent.includes('Queue paused')"))
            click('work')
            click('pause')
            until(lambda:not web.queue.paused)
            request('/window',{'handle':remote})
            until(lambda:js("return $('pause').textContent==='Pause queue'"))
            # Sticky mode spans already activated tabs, new pages and minimization.
            click('settings')
            assert js("return !$('sticky').checked && !$('dismiss').hidden && !$('dismissHere').hidden && $('dismissDomain').hidden")
            click('sticky')
            assert js("return !$('dismissHere').hidden && $('close').title==='Minimize across windows'")
            assert js("return !$('dismiss').hidden && !$('dismissHere').getClientRects().length && !$('dismissDomain').getClientRects().length")
            before=frame()
            click('dismiss')
            assert js("return $('dismissActions').matches(':popover-open') && $('dismissHere').offsetWidth && $('dismissDomain').offsetWidth")
            assert frame()==before
            click('dismiss')
            click('work')
            assert js("return !$('dismissActions').matches(':popover-open')")
            drag('resizeX',45)
            width=js("return root.querySelector('section').offsetWidth")
            request('/window',{'handle':first})
            until(lambda:js("return $('sticky').checked && !$('queue').hidden && root.querySelector('section').offsetWidth")==width)
            # Dismiss the current document only, even when both tabs share a URL.
            pref=js("return localStorage.stickyPanel")
            clickNode('button[data-dock="left"]')
            until(lambda:web.queue.config['dock']=='left')
            assert js("return document.documentElement.getBoundingClientRect().x>0")
            until(lambda:js("return sessionStorage.registered==='video'"))
            click('dismiss')
            click('dismissHere')
            assert js("return !root && sessionStorage.registered==='empty' && localStorage.stickyPanel")==pref
            assert js("return document.documentElement.getBoundingClientRect().x===0")
            calls_before=js("return window.helperCalls")
            rect=request('/window/rect',method='GET')
            request('/window/minimize',{})
            request('/window/rect',rect)
            js("""window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
                window.dispatchEvent(new PopStateEvent('popstate'))""")
            assert js("return !root && sessionStorage.registered==='empty' && window.helperCalls")==calls_before
            # Players can record a position on visibility changes without navigating.
            js("""document.addEventListener('visibilitychange',()=>{
                if(document.hidden) history.replaceState(null,'','?position=12#idle');
            },{once:true})""")
            request('/window',{'handle':remote})
            assert js("return !$('queue').hidden && $('toggle').hidden")
            click('settings')
            request('/window',{'handle':first})
            assert js("return location.search==='?position=12'")
            assert js("return !root && sessionStorage.registered==='empty' && window.helperCalls")==calls_before
            click('toggle')
            until(lambda:js("return root && !$('queue').hidden && sessionStorage.registered==='video'"))
            request('/window',{'handle':remote})
            assert js("return !$('preferences').hidden")
            request('/window',{'handle':first})
            assert js("return $('dismissHere').textContent")=='Close on this page'
            clickNode('button[data-dock="float"]')
            until(lambda:web.queue.config['dock']=='float')
            assert js("return root.querySelector('section').offsetWidth")==width
            click('dismiss')
            click('dismissHere')
            js("history.pushState(null,'','?position=24#idle')")
            until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
            click('dismiss')
            click('dismissHere')
            js("history.replaceState(null,'','/live/video/title#idle')")
            until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
            click('dismiss')
            click('dismissHere')
            js("location.hash='another-page'")
            until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
            click('dismiss')
            click('dismissHere')
            request('/refresh',{})
            until(lambda:js("return root && !$('reviewPanel').hidden && sessionStorage.registered==='video'"))
            click('work')
            print('PASS · sticky dismissal, window restore, tab switch, player position, menu, navigation and reload')
            check_domain_dismissal(js,click,request,url,first,remote)
            click('close')
            request('/window',{'handle':remote})
            until(lambda:js("return !$('toggle').hidden"))
            pref=js("return localStorage.stickyPanel")
            fresh=request('/window/new',{'type':'tab'})['handle']
            request('/window',{'handle':fresh})
            request('/url',{'url':url+'/live/video/title'})
            until(lambda:js("return root && $('toggle').hidden && !$('reviewPanel').hidden"))
            click('settings')
            js("history.replaceState(null,'','?position=12')")
            request('/window',{'handle':first})
            assert js("return !$('toggle').hidden && localStorage.stickyPanel")==pref
            request('/window',{'handle':fresh})
            assert js("return $('toggle').hidden && !$('preferences').hidden")
            click('close')
            js("history.pushState(null,'','/other/video/title')")
            until(lambda:js("return $('toggle').hidden && !$('reviewPanel').hidden"))
            assert js("return !GM_getValue('stickyPanel').open && localStorage.stickyPanel!=="+json.dumps(pref))
            pref=js("return localStorage.stickyPanel")
            click('settings')
            request('/refresh',{})
            until(lambda:js("return root && $('toggle').hidden && !$('reviewPanel').hidden"))
            assert js("return localStorage.stickyPanel")==pref
            request('/url',{'url':url+'/finished'})
            request('/window',method='DELETE')
            request('/window',{'handle':remote})
            assert js("return !$('toggle').hidden")
            click('toggle')
            assert js("return !$('preferences').hidden")
            request('/window',{'handle':first})
            until(lambda:js("return $('toggle').hidden && !$('queue').hidden"))
            print('PASS · independent sections, new tab and fresh navigation while other sticky tabs stay minimized')
            click('videos')
            web.queue.action(dict(op='settings',rights=True))
            request('/window',{'handle':remote})
            before=len(web.requests)
            request('/url',{'url':url+'/p/playlist/list'})
            until(lambda:js("return root && $('sticky').checked && $('toggle').hidden && !$('scan').hidden"))
            assert js("return $('scan').textContent==='Review playlist' && root.querySelector('section').offsetWidth")==width
            assert js("return $('redetect').hidden && $('detection').hidden")
            assert not any(p.startswith('/p-') for p in web.requests[before:])
            request('/window',{'handle':first})
            click('settings')
            click('sticky')
            request('/window',{'handle':remote})
            until(lambda:js("return !root"))
            web.queue.action(dict(op='settings',rights=False))
            js("localStorage.removeItem('panelPixels')")
            request('/url',{'url':url+'/blank'})
            request('/window',method='DELETE')
            request('/window',{'handle':first})
            web.queue.on_demand=False
            js("GM_setValue('autoHls',false);GM_setValue('retryHls',false)")
            request('/url',{'url':url+'/web/players'})
            assert js("return !root && !window.helperCalls && !window.cardsBuilt")
            click('toggle')
            until(lambda:js("return $('results').children.length===3 && !$('hls').hidden && !$('rights').disabled"))
            assert js("return root.querySelectorAll('#results article:not(#hls)').length===2")
            assert js("window.openPocket();return document.documentElement.lastChild.shadowRoot===root")
            assert js("return $('save').disabled && !$('rights').checked")
            assert js("return !$('results').textContent.includes('token=test')")
            click('rights')
            until(lambda:js("return $('save').textContent==='Download 2 direct files' && !$('save').disabled"))
            start_independent_review(js,click,until)
            click('collect')
            assert js("return $('results').children.length===2")
            click('settings')
            click('qualityPicker')
            click('videos')
            clickNode('.quality option[value="720"]')
            clickNode('#results article:last-child input')
            assert js("return $('save').textContent==='Download 1' && $('results').textContent.includes('first.mp4')")
            assert js("return !$('results').textContent.includes('token=test')")
            click('work')
            click('pause')
            until(lambda:web.queue.paused)
            click('videos')
            assert not calls and not web.queue.waiting
            js("window.uncheckedCard=$('results').lastElementChild;window.deferSubmit=true")
            click('save')
            until(lambda:len(web.queue.waiting)==1)
            until(lambda:js("return !!window.finishSubmit"))
            click('settings')
            # Force a queue poll to see the accepted video before its receipt arrives.
            until(lambda:js("return $('results').textContent.includes('Already queued')"))
            assert js("return $('results').children.length===2 && window.uncheckedCard.isConnected")
            js("window.finishSubmit()")
            until(lambda:js("return $('results').children.length===1"))
            assert js("""return $('results').firstElementChild===window.uncheckedCard &&
                         !window.uncheckedCard.querySelector('label.item input').checked &&
                         !$('preferences').hidden""")
            click('work')
            job=web.queue.waiting[0]
            identity=url+'/web/players\nhttps://cdn.example.org/high.mp4'
            assert job['id']=='web'+hashlib.sha256(identity.encode()).hexdigest()[:61]
            assert job['url']=='https://cdn.example.org/first.mp4?token=test' and job['height']==720
            assert not job['tab'] and not calls
            web.queue.action(dict(op='clearQueue',tickets=[job['ticket']]))
            with web.queue.guard:
                web.queue.replace_pending({job['id']:720,'missing':1080})
            before=len(web.requests)
            until(lambda:js("return !$('pendingLine').hidden"))
            replace_saved_review(js,click)
            until(lambda:js("return $('results').children.length===2 && $('save').disabled && !$('all').disabled"))
            clickNode('#results article input')
            assert js("return $('results').textContent.includes('first.mp4') && $('save').textContent==='Download 1'")
            assert js("return !$('results').textContent.includes('token=test')")
            assert not web.requests[before:] and not calls
            # Reviewing the choices leaves them saved. Keep later Queue cases independent.
            with web.queue.guard:
                assert web.queue.pending=={job['id']:720,'missing':1080}
                web.queue.replace_pending({})
            request('/url',{'url':url+'/web/cards'})
            check_cards(js,click,clickNode,web.queue)
            js("localStorage.removeItem('autoHls');localStorage.removeItem('retryHls')")
            check_queued_hls(js,click,clickNode,web.queue,net,request,url,capture)
            check_gone_links(js,click,clickNode,web,net,request,url,tmp)
            check_stream_history(js,click,clickNode,web,net,request,url,tmp)
            check_automatic(js,click,clickNode,web.queue,net,request,url,capture)
            request('/url',{'url':url+'/web/mixed'})
            check_hls(js,click,clickNode,web.queue,net)
            request('/url',{'url':url+'/web/streams'})
            check_streams(js,click,clickNode,web.queue,net)
            request('/url',{'url':url+'/web/streams'})
            check_playback_sources(js,click,clickNode,net)
            request('/url',{'url':url+'/web/streams'})
            check_player_lists(js,click,clickNode,net)
            check_player_formats(js,net)
            request('/url',{'url':url+'/web/streams'})
            js("history.replaceState(null,'','/web/streams?private=1#fragment')")
            check_origin(js,click,clickNode,web.queue,net)
            request('/url',{'url':url+'/web/streams'})
            check_preload_log(js,click,web.queue,net)
            request('/url',{'url':url+'/web/streams'})
            check_troubleshooting(js,click,clickNode,web.queue,net)
            request('/url',{'url':url+'/web/mixed'})
            check_mixed_sources(js,click)
            assert not calls and not web.queue.waiting
            request('/url',{'url':url+'/web/passive'})
            check_redetect(js,click,clickNode)
            assert not calls and not web.queue.waiting
            request('/url',{'url':url+'/web/qualities'})
            check_player_qualities(js,click,clickNode)
            assert not calls and not web.queue.waiting
            click('settings')
            click('qualityPicker')
            request('/url',{'url':url+'/web/links'})
            click('toggle')
            until(lambda:js("return $('results').children.length===2 && !$('save').disabled"))
            def link_info():
                return js("let rows; window.GM_getTabs(t=>rows=t.one.directVideos.map(v=>v.info));return rows")
            ids=[item['id'] for item in link_info()]
            assert len(set(ids))==2
            clickNode('#results article:first-child input')
            js("""document.querySelector('meta[name=author]').content='Second'""")
            until(lambda:all(item['author']=='Second' for item in link_info()))
            assert [item['id'] for item in link_info()]==ids
            assert js("return $('save').textContent==='Download 1' && $('results').firstChild.querySelector('input').checked && !$('results').lastChild.querySelector('input').checked")
            request('/url',{'url':url+'/web/stream'})
            click('toggle')
            until(lambda:js("return $('note').textContent.includes('No direct video')"))
            assert js("return $('save').disabled && $('report').textContent.includes('DASH')")
            js("""const v=document.querySelector('video');
                v.dataset.src='https://media.example.org/deferred.mp4';
                v.dataset.resolution='720p'""")
            until(lambda:js("return $('results').textContent.includes('720p') && !$('save').disabled"))
            assert js("return $('report').textContent.includes('720p (label)')")
            request('/url',{'url':url+'/blank'})
            web.queue=pocket.Queue(tmp/'library',local)
            request('/url',{'url':url+'/p/playlist/list'})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert js("return $('scan').hidden && !$('rights').checked && $('preferences').hidden")
            assert not any(p.startswith('/p-') for p in web.requests)
            click('pasteGroup')
            assert js("return $('note').textContent.includes('confirm permission')")
            assert js("return Array.from(root.querySelectorAll('button[data-dock]'), b=>b.textContent)")==['Pin left','Float','Pin right']
            version=(pocket.ROOT/'VERSION').read_text().strip()
            assert js("return $('version').textContent")=='v'+version
            until(lambda:js("return $('brandIcon').getContext('2d').getImageData(24,24,1,1).data[3]>0"))
            capture('header','header')
            click('settings')
            assert js("return !$('closeSaved').checked")
            until(lambda:js("return $('poster').contains($('posterImage')) && !$('posterImage').hidden"))
            assert js("return root.querySelector('[data-art][aria-pressed=true]').dataset.art")== 'professional'
            capture('artwork','#preferences')
            assert js("return window.posterCalls===1")
            click('artShortcut')
            until(lambda:js("return $('posterImage').dataset.name==='professional' && !$('posterImage').hidden"))
            for name in ('professional','oohlala','lololol'):
                clickNode('[data-art="'+name+'"]')
                until(lambda:js("return $('posterImage').dataset.name===GM_getValue('artwork') && !$('posterImage').hidden"))
                assert js("return $('posterImage').dataset.name")==name
                assert js("return $('posterImage').getContext('2d').getImageData(50,50,1,1).data[3]")>0
                capture(name,'#poster')
            assert js('return window.posterCalls===3')
            click('viewPoster')
            assert js("""const p=$('posterImage').getBoundingClientRect(), s=$('preferences').getBoundingClientRect();
                return $('poster')===$('preferences').lastElementChild && p.bottom<=s.bottom+1 &&
                    p.top>=s.top-1 && p.width>200 && Math.abs(p.width/p.height-560/512)<.015""")
            click('work')
            until(lambda:js("return !$('posterImage').hidden && $('queueArt').contains($('posterImage'))"))
            assert js('return window.posterCalls===3')
            capture('queue-art')
            js("return $('entries').style.minHeight='1000px'")
            until(lambda:js("return !$('posterImage').hidden && $('queueArt').clientHeight>0"))
            js("return $('entries').style.minHeight=''")
            click('done')
            until(lambda:js("return !$('posterImage').hidden && !$('historyControls').hidden"))
            capture('completed-art')
            click('videos')
            stable()
            initial=request('/window/rect',method='GET')
            request('/window/rect',{'width':860,'height':max(500,initial['height']-frame()[-1]+505)})
            stable()
            dock('left')
            stable()
            dock('right')
            stable()
            dock('float')
            request('/window/rect',{'width':initial['width'],'height':initial['height']})
            dock('left')
            start=frame()[2]
            drag('resizeX',74)
            assert frame()[2]==start+74,frame()
            for expand in (True,False):
                click('sizing')
                until(lambda:web.queue.config['wide']==expand)
                assert frame()[2]==start+74,('manual width lost',start+74,frame()[2])
                verifySpace('left')
            verifySpace('left')
            stable()
            capture('pinned')
            click('close')
            assert js("return document.querySelector('main').getBoundingClientRect().width===innerWidth")
            click('toggle')
            until(lambda:js("return !$('rights').disabled"))
            assert frame()[2]==start+74
            verifySpace('left')
            js("document.body.style.height='4000px'; window.scrollTo(0,600)")
            assert frame()[:2]==[0,0]
            dock('right')
            drag('resizeX',108)
            assert frame()[2]==start-34,frame()
            verifySpace('right')
            stable()
            request('/refresh',{})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert frame()[2]==start-34,frame()
            verifySpace('right')
            dock('float')
            w,h=frame()[2:4]
            drag('resizeX',50)
            drag('resizeY',60)
            assert frame()[2:4]==[w-50,h-60],frame()
            stable()
            verifySpace('float')
            for expanded in (True,False,True):
                click('sizing')
                until(lambda:web.queue.config['wide']==expanded)
                assert frame()[2:4]==[w-50,h-60],frame()
            before=js("return window.cardsBuilt")
            click('rights')
            until(lambda:js("return $('note').textContent.startsWith('Reviewed')"))
            assert js("return window.cardsBuilt")==before+4
            assert js("return $('permission').hidden")
            assert js("return root.querySelector('.preview').open && root.querySelector('.metadata').open")
            stable()
            capture('videos')
            click('sizing')
            until(lambda:not web.queue.config['wide'])
            assert frame()[2:4]==[w-50,h-60]
            assert js("return !root.querySelector('.preview').open && !root.querySelector('.metadata').open")
            click('sizing')
            until(lambda:web.queue.config['wide'])
            assert frame()[2:4]==[w-50,h-60]
            dock('left')
            stable()
            assert js("return $('count').textContent==='2 selected' && $('results').children.length===4")
            assert web.requests.count('/p-a/playlist/one')==1 and not calls
            assert js("return $('save').textContent")=='Download 2'
            assert js("return $('results').textContent.includes('1080p')")
            assert js("return $('results').querySelector('.preview code').textContent")=='First _ title.mp4'
            assert js("return [...$('results').querySelector('.metadata').querySelectorAll('.tagText')].map(t=>t.textContent).join(', ')==='demo, test'")
            assert not js(f"return $('results').textContent.includes('https://video.{HOSTS['sb_cdn']}')")
            assert js("return !$('results').lastChild.querySelector('.preview code') && !!$('results').lastChild.querySelector('.preview .routePath')")
            assert js("return $('reviewPanel').hidden===false && $('queue').hidden")
            click('editFilename')
            assert js("return $('options').open")
            js("const n=$('pattern'); n.value='{id} {quality}'; n.dispatchEvent(new Event('input'));")
            assert js("return $('results').querySelector('code').textContent")=='a 720p.mp4'
            assert js("return !root.querySelector('.quality') && $('results').textContent.includes('c 1080p.mp4')")
            click('settings')
            click('qualityPicker')
            click('videos')
            js("$('options').open=false")
            def choose720():
                assert js("return [...root.querySelectorAll('.quality select')].map(s=>[...s.options].map(o=>o.value))")==[['','480'],['','720','480']]
                js("const n=root.querySelectorAll('.quality select')[1];n.value='720';n.dispatchEvent(new Event('change'))")
                assert js("return $('results').textContent.includes('c 720p.mp4')")
            choose720()
            js("root.querySelector('.quality').scrollIntoView({block:'center'})")
            capture('quality')
            js("const n=$('minimum');n.value='800';n.dispatchEvent(new Event('input'))")
            assert js("return $('results').textContent.includes('720p') && $('results').textContent.includes('Below your '+$('minimum').value+'p minimum') && $('save').disabled")
            js("const n=$('minimum');n.value='720';n.dispatchEvent(new Event('input'))")
            click('settings')
            click('qualityPicker')
            click('videos')
            assert js("return !root.querySelector('.quality') && $('results').textContent.includes('c 1080p.mp4')")
            click('settings')
            click('qualityPicker')
            click('videos')
            choose720()
            js("const n=$('pattern'); n.value='{title}'; n.dispatchEvent(new Event('input'));")
            web.queue.on_demand=True
            click('work')
            click('pause')
            until(lambda:web.queue.paused)
            click('videos')
            click('save')
            until(lambda:len(web.queue.waiting)==2)
            assert [(j['id'],j['height']) for j in web.queue.waiting]==[('a',720),('c',720)]
            assert web.queue.waiting[-1]['url'].endswith('/alt.mp4')
            assert 'alternates' not in web.queue.waiting[-1]['info']
            until(lambda:js("return root.querySelectorAll('.queuePick').length===2"))
            assert js("return root.querySelector('.nextUp').textContent.includes('Next up')")
            assert js("return root.querySelector('.queuePick').options[1].disabled && !root.querySelector('.queuePick').options[2].disabled")
            queue_mouse('#entries .handle','end')
            until(lambda:web.queue.waiting[0]['id']=='c')
            until(lambda:js("return $('entries').firstChild.dataset.ticket")==web.queue.waiting[0]['ticket'])
            queue_mouse('#entries .item:last-child .queueTitle')
            assert js("return [...$('rowMenu').children].map(n=>n.textContent)")==['Move to top','Move to bottom','Remove from queue']
            clickNode('#rowMenu button:first-child')
            until(lambda:web.queue.waiting[0]['id']=='a')
            until(lambda:js("return $('entries').firstChild.dataset.ticket")==web.queue.waiting[0]['ticket'])
            queue_mouse('#entries .item:first-child .handle')
            clickNode('#rowMenu button:nth-child(2)')
            until(lambda:web.queue.waiting[0]['id']=='c')
            until(lambda:js("return $('entries').firstChild.dataset.ticket")==web.queue.waiting[0]['ticket'])
            queue_mouse('#entries .item:last-child .handle','start')
            until(lambda:web.queue.waiting[0]['id']=='a')
            until(lambda:js("return $('entries').firstChild.dataset.ticket")==web.queue.waiting[0]['ticket'])
            clickNode('#entries .item:last-child option[value=next]')
            until(lambda:web.queue.waiting[0]['id']=='c')
            assert web.queue.paused and not calls
            click('close')
            until(lambda:js("return !$('badge').hidden && $('badge').textContent.includes('2 waiting')"))
            assert js("return $('badge').textContent.includes('Paused') && $('badge').textContent.includes('0%')")
            assert not calls
            request('/url',{'url':url+'/blank'})
            end_session()
            session=''
            assert web.queue.paused and len(web.queue.waiting)==2 and not calls
            until(lambda:not pocket.firefox_running(OnlyFixtureProcess()))
            web.queue.on_demand=False
            resp=request('/session',{'capabilities':{'alwaysMatch':caps}})
            session='/session/'+resp['sessionId']
            first=request('/window',method='GET')
            request('/url',{'url':url+'/p/playlist/list'})
            click('toggle')
            until(lambda:js("return $('helperState').textContent.includes('Queue paused')"))
            assert frame()[:2]==[0,0] and js("return $('dock').value==='left'")
            dock('float')
            click('work')
            assert js("return $('pause').textContent==='Resume queue' && $('work').textContent==='Queue (2)'")
            click('pause')
            until(lambda:len(calls)==2)
            until(lambda:js("return $('jobs').textContent.includes('50.0%') && $('jobs').textContent.includes('/s')"))
            meter=js('''
              const bar=$("jobs").querySelector('[role=progressbar]'), fill=bar.firstChild;
              return [getComputedStyle(bar).backgroundColor,getComputedStyle(fill).backgroundColor,
                bar.offsetHeight,fill.offsetWidth/bar.clientWidth,bar.getAttribute('aria-valuenow')];
            ''')
            print('Meter',meter)
            assert meter[0:2]==['rgb(36, 50, 71)','rgb(255, 218, 83)']
            assert meter[2]>=16 and abs(meter[3]-0.5)<0.02 and meter[4]=='50'
            until(lambda:js("return $('jobs').textContent.includes('ETA ')"))
            capture('queue')
            click('close')
            until(lambda:js("return !$('badge').hidden && $('badge').textContent.includes('2 active')"))
            assert js("return $('badge').textContent.endsWith('50%')")
            capture('badge','#toggle')
            click('toggle')
            until(lambda:js("return $('badge').hidden && $('online').textContent.startsWith('Connected')"))
            with web.queue.guard:
                for active in web.queue.active.values():
                    active['meter'].last -= 6
            until(lambda:js("return $('jobs').textContent.includes('ETA unavailable')"))
            assert js("return $('jobs').textContent.includes('No new data')")
            second=request('/window/new',{'type':'tab'})['handle']
            request('/window',{'handle':second})
            request('/url',{'url':url+'/a/video/title'})
            click('toggle')
            until(lambda:js("return $('work').textContent==='Queue (2)'"))
            click('work')
            assert js('''return [...$('jobs').querySelectorAll('.figures > span:first-child')].some(m=>
                m.textContent==='50.0 / 100.0 MiB' && m.title==='50.0 MiB received of 100.0 MiB')''')
            click('videos')
            assert js("return $('rights').checked && $('permission').hidden && $('wide').checked")
            assert js("return $('scan').hidden && $('results').textContent.includes('1080p')")
            assert js("return !$('apply') && $('save').disabled")
            js("const n=$('kib'); n.value=1234; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['kib']==1234)
            request('/window',{'handle':first})
            until(lambda:js("return $('kib').value==='1234'"))
            js("const n=$('pattern'); n.value='{id} {quality}'; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['pattern']=='{id} {quality}')
            request('/url',{'url':url+'/blank'})
            request('/window',{'handle':second})
            until(lambda:js("return $('pattern').value==='{id} {quality}'"))
            assert js("return $('results').querySelector('code').textContent")=='a 1080p.mp4'
            release.set()
            until(lambda:len(web.queue.history)==2)
            assert sorted(calls)==['a','c']
            assert js("return window.closeCalls")==0
            assert [x['state'] for x in web.queue.history]==['Saved · tags embedded','Saved · tags embedded']
            for entry in web.queue.history:
                tags=pocket.container_tags(tmp/'library'/entry['filename'],[pocket.STRUCTURED_TAG])
                assert json.loads(tags[pocket.STRUCTURED_TAG])['id']==entry['id']
            assert json.loads((tmp/'library'/'First _ title.json').read_text())['tags']==['demo','test']
            until(lambda:js("return $('done').textContent==='Completed (2)'"))
            click('done')
            assert js("return $('jobs').textContent.includes('avg')")
            click('listButton')
            click('clear')
            until(lambda:js("return $('done').textContent==='Completed (0)'"))
            assert len(list((tmp/'library').glob('*.mp4')))==2
            request('/refresh',{})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert js("return $('kib').value==='1234' && $('pattern').value==='{id} {quality}'")
            assert js("return !$('qualityPicker').checked")
            click('settings')
            click('qualityPicker')
            request('/refresh',{})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert js("return $('qualityPicker').checked")
            assert js("return $('rights').checked && $('save').disabled")
            assert js("return $('results').querySelector('label').textContent")=='Single title'
            assert js("return $('results').querySelector('.saved') && !$('results').querySelector('input').checked")
            start_independent_review(js,click,until)
            click('collect')
            assert js("return $('results').children.length===2 && $('save').textContent==='Download 1'")
            assert js("return $('results').firstChild.textContent.includes('1080p')")
            assert js("return $('prune').textContent")== 'Close ineligible (1)'
            js("window.confirm=()=>false")
            click('prune')
            until(lambda:js("return $('prune').disabled===false"))
            assert js("return window.closeCalls")==0
            clickNode('.saved input')
            assert js("return $('cleanup').hidden")
            clickNode('.saved input')
            clickNode('.prior button')
            click('refreshTabs')
            assert js("return $('results').children.length===2 && !$('results').querySelector('.prior')")
            clickNode('.removeFromReview')
            click('refreshTabs')
            assert js("return $('results').children.length===1 && $('results').textContent.includes('Fresh')")
            click('backToPage')
            assert js("return $('results').children.length===1 && $('save').disabled")
            assert js("return $('results').querySelector('code').textContent")=='a 1080p.mp4'
            start_independent_review(js,click,until)
            before=len(web.requests)
            copied=[url+'/a/video/title',url+'/z/video/unloaded#section',url+'/z/play/alias',url+'/z/video/unloaded?secret=1',
                    'https://unrelated.invalid/o/video/ignore',url+'/unrelated']
            click('pasteGroup')
            assert 'Firefox' in request('/alert/text',method='GET')
            request('/alert/text',{'text':'\n'.join(copied)})
            request('/alert/accept',{})
            until(lambda:js("return $('note').textContent.startsWith('Reviewed')"))
            summary=js("return $('note').textContent")
            assert summary=='Reviewed 2 of 2 group links · 1 reused · 1 duplicate · 3 ignored (1 address excluded by privacy checks, 1 different site origin, 1 unrecognized video path)',summary
            assert js("return $('refreshTabs').hidden && $('redetect').hidden && $('detection').hidden")
            assert js("return $('results').children.length===2 && $('save').textContent==='Download 1'")
            assert js("return $('results').textContent.includes('Unloaded video') && !$('results').textContent.includes('Fresh')")
            assert js("return !$('results').querySelector('.saved input').checked")
            assert js("return $('prune').textContent")== 'Close ineligible (1)'
            js("window.confirm=()=>true")
            click('prune')
            until(lambda:js("return window.closeCalls===1"))
            assert web.requests[before:]==['/z/video/unloaded'],web.requests[before:]
            assert len(calls)==2
            click('backToPage')
            js("root.querySelector('.metadata').open=true; $('pattern').select();")
            token=js("return root.querySelector('.metadata dt button')")
            request('/element/'+next(iter(token.values()))+'/click',{})
            assert js("return $('pattern').value")=='{title}'
            assert js("return root.querySelector('.preview code').textContent")=='Single title.mp4'
            js("const n=$('pattern'); n.value='{author} - {title} [{quality}]'; n.dispatchEvent(new Event('input'));")
            assert js("return root.querySelector('.preview code').textContent")=='Unknown - Single title [1080p].mp4'
            assert js("return root.querySelector('.preview').textContent.includes('Unavailable · {author}')")
            js("document.title='🌱'.repeat(90);")
            until(lambda:js("return root.querySelector('.preview').textContent.includes('before shortening')"))
            assert js("return root.querySelector('.preview').open")
            clickNode('.preview summary')
            assert js("return !root.querySelector('.preview').open")
            clickNode('.preview summary')
            assert js("return root.querySelector('.preview').open")
            names=js("return Array.from(root.querySelectorAll('.preview code'), n=>n.textContent)")
            full='Unknown - '+'🌱'*90+' [1080p]'
            assert names==[pocket.safe_title(full,os.pathconf(tmp,'PC_NAME_MAX')-5)+'.mp4',full+'.mp4'],names
            js("const n=$('pattern'); n.value='{title} - {id}'; n.dispatchEvent(new Event('input'));")
            assert js("return root.querySelector('.preview code').textContent.endsWith(' - a.mp4')")
            assert js("return root.querySelector('.preview').open")
            js("const n=$('nameLimit'); n.value='64'; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['nameLimit']==64)
            assert len(js("return root.querySelector('.preview code').textContent").encode())<=68
            js("$('options').open=false; $('videoList').scrollTop=0;")
            capture('metadata')
            js("const n=$('pattern'); n.value='{id} {quality}'; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['pattern']=='{id} {quality}')
            assert js("return $('save').disabled")
            assert len(calls)==2
            assert js("return root.querySelector('.prior').textContent.includes('Check to download again')")
            clickNode('.saved input')
            click('save')
            until(lambda:len(web.queue.records['a'])==2)
            assert calls.count('a')==2
            assert (tmp/'library'/'a 720p.mp4').is_file()
            def review_aliases(legacy):
                request('/url',{'url':url+'/p/playlist/list'})
                start=len(web.requests)
                js(f"window.legacyPlaylist={json.dumps(legacy)}")
                js("document.body.insertAdjacentHTML('afterbegin','<a href=/p-g/playlist/five>Fresh</a>')")
                click('toggle')
                until(lambda:js("return $('online').textContent.startsWith('Connected')"))
                start_independent_review(js,click,until)
                until(lambda:js("return $('note').textContent.startsWith('Reviewed 5')"))
                return start

            # List-local aliases alone cannot establish a verified history match.
            before=review_aliases(False)
            requests=[p for p in web.requests[before:] if p.startswith('/p-')]
            assert requests==['/p-g/playlist/five','/p-a/playlist/one','/p-b/playlist/two',
                              '/p-c/playlist/three','/p-d/playlist/four'],requests
            assert not js("return !!root.querySelector('.saved .loadDetails')")
            # A 1.9 helper still defers saved rows until the user asks for details.
            before=review_aliases(True)
            assert js("return Array.from($('results').children, n=>n.classList.contains('saved'))") == [False,True,False,True,False]
            assert js("return Array.from($('results').querySelectorAll('input'), n=>n.checked)") == [True,False,False,False,False]
            click('all')
            assert js("return $('save').disabled")
            click('all')
            assert js("return $('save').textContent==='Download 1'")
            capture('duplicates')
            assert [p for p in web.requests[before:] if p.startswith('/p-')]==['/p-g/playlist/five','/p-b/playlist/two','/p-d/playlist/four'],web.requests[before:]
            assert js("return $('results').textContent.includes('files.example.org') && $('results').textContent.includes('one.mp4')")
            assert js("return root.querySelectorAll('.saved .loadDetails').length===2")
            for left in (1,0):
                clickNode('.saved .loadDetails')
                until(lambda:js("return root.querySelectorAll('.saved .loadDetails').length")==left)
                assert js("return $('save').textContent==='Download 1' && !root.querySelector('.saved input').checked")
            assert web.requests[before:].count('/p-a/playlist/one')==1 and web.requests[before:].count('/p-c/playlist/three')==1
            clickNode('.saved input')
            assert js("return $('save').textContent==='Download 2'")
            clickNode('.saved input')
            click('done')
            assert js("return $('historyCount').textContent.startsWith('2 unique')")
            js("window.confirm=()=>true; $('period').value='all'")
            click('forget')
            until(lambda:not web.queue.records)
            click('videos')
            assert js("return $('save').textContent==='Download 3'")
            click('settings')
            assert js("return $('location').textContent.includes('library')")
            js("const n=$('folder'); n.value="+json.dumps(str(tmp))+"; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['folder']==str(tmp))
            assert js("return $('location').textContent.includes('Custom folder')")
            js("const n=$('folder'); n.value=''; n.dispatchEvent(new Event('input'));")
            until(lambda:web.queue.config['folder']=='')
            click('rights')
            until(lambda:not web.queue.config['rights'])
            before=len(web.requests)
            request('/refresh',{})
            click('toggle')
            until(lambda:js("return $('online').textContent.startsWith('Connected')"))
            assert not any(p.startswith('/p-') for p in web.requests[before:])
            assert js("return !$('rights').checked && !$('permission').hidden")
            for vid in ('e','f'):
                request('/url',{'url':url+'/'+vid+'/video/title'})
                click('toggle')
                until(lambda:js("return $('online').textContent.startsWith('Connected')"))
                if vid=='e':
                    click('rights')
                    click('settings')
                    click('closeSaved')
                    click('videos')
                until(lambda:js("return !$('save').disabled"))
                click('save')
                if vid=='e':
                    until(lambda:js("return $('jobs').textContent.includes('Retry')"))
                    assert js("return window.closeCalls===0")
                    click('jobAction')
                    until(lambda:js("return $('done').textContent==='Completed (1)'"))
                    until(lambda:js("return window.closeCalls===1"))
                    assert calls.count('e')==2
                    assert (tmp/'library'/'e 720p.mp4').exists()
                else:
                    until(lambda:js("return $('jobs').textContent.includes('Cancel')"))
                    click('jobAction')
                    until(lambda:js("return $('jobs').textContent.includes('Retry')"))
                    assert js("return $('queueState').textContent.includes('1 cancelled') && !$('queueState').textContent.includes('failed')")
                    assert js("return $('clear').textContent==='Clear cancelled attempts (1)' && !root.querySelector('#clearActions')")
                    js("window.confirm=message=>{window.clearText=message;return true}")
                    click('listButton')
                    click('clear')
                    assert js("return clearText.includes('1 cancelled') && !clearText.includes('Cancel active')")
                    until(lambda:js("return $('work').textContent==='Queue (0)'"))
                    assert calls.count('f')==1
                    assert js("return window.closeCalls===0")
            # Turning off auto-close cancels the existing association, even if re-enabled.
            release.clear()
            request('/url',{'url':url+'/hold/video/title'})
            click('toggle')
            until(lambda:js("return !$('save').disabled && $('closeSaved').checked"))
            click('save')
            until(lambda:'hold' in calls and js("return $('jobs').textContent.includes('Cancel')"))
            click('settings')
            click('closeSaved')
            click('closeSaved')
            click('videos')
            active=web.queue.active['hold']['ticket']
            prior=web.queue.serial
            check_tab_refresh(js,click,clickNode)
            assert web.queue.serial==prior and web.queue.active['hold']['ticket']==active
            release.set()
            until(lambda:'hold' in web.queue.records)
            # Test the message route between actual Firefox tabs. The final close call is a spy.
            owner=second
            handles={}
            for vid in ('low','unknown','live','leave'):
                handles[vid]=request('/window/new',{'type':'tab'})['handle']
                request('/window',{'handle':handles[vid]})
                request('/url',{'url':url+'/'+vid+'/video/title'})
                click('toggle')
                until(lambda:js("return sessionStorage.getItem('registered')==='video'"))
                if vid=='live':
                    js("window.skipWatch=true;window.failReads=1;Math.random=()=>0.1")
            request('/window',{'handle':owner})
            js("window.testTabIds=['low','unknown','live','leave'];window.confirm=()=>true")
            click('videos')
            start_independent_review(js,click,until)
            click('collect')
            until(lambda:js("return $('results').children.length===4"))
            assert js("return $('prune').textContent==='Close ineligible (1)' && $('save').textContent==='Download 2'")
            click('prune')
            until(lambda:js("return $('note').textContent.includes('Requested closure')"))
            request('/window',{'handle':handles['low']})
            until(lambda:js("return window.closeCalls===1"))
            request('/window',{'handle':handles['unknown']})
            assert js("return window.closeCalls===0")
            request('/window',{'handle':owner})
            js("window.testTabIds=['unknown','live','leave']")
            click('refreshTabs')
            assert js("return $('results').children.length===3 && $('cleanup').hidden")
            release.clear()
            click('save')
            until(lambda:'live' in calls and 'leave' in calls)
            request('/window',{'handle':handles['leave']})
            assert js("return window.closeCalls===0")
            js("history.pushState({},'', '/other/video/title')")
            request('/window',{'handle':handles['live']})
            assert js("return window.closeCalls===0")
            release.set()
            until(lambda:js("return window.closeCalls===1"))
            assert js("return window.missedWatch && window.receiptChecks>=2")
            until(lambda:js("return $('note').textContent.includes('Tab stayed open')"))
            assert js("return window.closeCalls===1")
            until(lambda:'leave' in web.queue.records)
            request('/window',{'handle':handles['leave']})
            assert js("return window.closeCalls===0")
            request('/window',{'handle':owner})
            assert js("return window.closeCalls===0")
            request('/url',{'url':url+'/blank'})
            assert request('/execute/sync',dict(script="return sessionStorage.getItem('registered')",args=[]))=='empty'
            # Check a long queue in a fresh tab, with fake transfers and process state.
            web.queue.browser=lambda:True
            web.queue.action(dict(op='pause',paused=True))
            web.queue.action(dict(op='settings',rights=True))
            web.queue.action(dict(op='submit',approved=True,rows=[row('q'+str(n)) for n in range(74)]))
            release.clear()
            request('/url',{'url':url+'/other/video/title'})
            click('toggle')
            until(lambda:js("return !$('save').disabled"))
            click('settings')
            assert js("return $('closePolicy').value==='keep'")
            for choice in ('finish','pause','keep'):
                clickNode('#closePolicy option[value='+choice+']')
                until(lambda:web.queue.config['closePolicy']==choice)
            click('videos')
            click('save')
            until(lambda:js("return $('recentText').textContent.includes('75 of 75')"))
            assert js("return $('jobs').scrollTop>100 && root.querySelector('#entries .item:last-child.recent')!==null")
            capture('last-added')
            js("$('jobs').scrollTop=0")
            queue_mouse('#entries .item:first-child .queueTitle')
            click('work')
            assert js("return !$('rowMenu').matches(':popover-open')")
            queue_mouse('#entries .item:first-child .queueTitle')
            js("window.confirm=()=>false")
            clickNode('#rowMenu button:last-child')
            assert len(web.queue.waiting)==75
            queue_mouse('#entries .item:first-child .queueTitle')
            js("window.confirm=()=>true")
            clickNode('#rowMenu button:last-child')
            until(lambda:len(web.queue.waiting)==74)
            assert web.queue.waiting[0]['id']=='q1' and not web.queue.failed
            queue_mouse('#entries .item:first-child .queueTitle')
            clickNode('#rowMenu button:nth-child(2)')
            until(lambda:web.queue.waiting[-1]['id']=='q1')
            until(lambda:js("return $('jobs').scrollTop>100"))
            click('jumpRecent')
            assert js("return $('jobs').scrollTop>100")
            clickNode('#entries .item.recent option[value=now]')
            until(lambda:'other' in web.queue.active)
            assert web.queue.paused and len(web.queue.waiting)==73
            until(lambda:js("return !!root.querySelector('.hold')"))
            queue_mouse('#entries .hold')
            assert js("return $('rowMenu').firstChild.textContent==='Pause'")
            clickNode('#rowMenu button:first-child')
            until(lambda:js("return root.querySelector('.hold').textContent==='Resume'"))
            assert not web.queue.active['other']['ready'].is_set()
            queue_mouse('#entries .hold')
            assert js("return $('rowMenu').firstChild.textContent==='Resume'")
            clickNode('#rowMenu button:first-child')
            until(lambda:web.queue.active['other']['ready'].is_set())
            clickNode('#entries .item:nth-child(2) option[value=solo]')
            until(lambda:js("return !$('resumeOthers').hidden"))
            assert not web.queue.active['other']['ready'].is_set()
            capture('priority')
            click('resumeOthers')
            until(lambda:web.queue.active['other']['ready'].is_set())
            release.set()
            until(lambda:not web.queue.active)
            request('/url',{'url':url+'/blank'})
            with web.queue.guard:
                web.queue.replace_pending({'recovered':720,'missing':1080})
            request('/url',{'url':url+'/a/video/title'})
            click('toggle')
            start_independent_review(js,click,until)
            click('work')
            until(lambda:js("return !$('pendingLine').hidden && !$('reviewPending').disabled"))
            prior=len(calls)
            lookups=web.requests.count('/recovered/video/')
            replace_saved_review(js,click)
            until(lambda:js("return $('results').children.length===2 && $('save').disabled && !$('all').disabled"))
            assert web.requests.count('/recovered/video/')==lookups+1
            click('all')
            assert js("""return $('qualityPicker').checked && $('results').textContent.includes('Quality unavailable') &&
                $('save').textContent==='Download 1' && !$('results').lastChild.querySelector('input').checked""")
            assert js("return $('refreshTabs').hidden")
            assert len(calls)==prior
            click('save')
            until(lambda:'recovered' not in web.queue.pending)
            assert web.queue.pending=={'missing':1080}
            assert web.queue.waiting[-1]['height']==720 and web.queue.waiting[-1]['url'].endswith('/alt.mp4')
            assert len(calls)==prior
            request('/url',{'url':url+'/blank'})
            web.queue=pocket.Queue(tmp/'library',local)
            release.clear()
            web.queue.action(dict(op='submit',approved=True,rows=[row('onlyA'),row('onlyB'),row('later')]))
            until(lambda:'onlyB' in calls and 'onlyA' in calls)
            web.queue.action(dict(op='pause',paused=True))
            request('/url',{'url':url+'/live/video/title'})
            click('toggle')
            click('work')
            until(lambda:js("return root.querySelectorAll('.hold').length===2"))
            assert js("return [...root.querySelectorAll('.hold')].every(b=>b.textContent==='Resume')")
            clickNode('#entries .hold')
            until(lambda:web.queue.active['onlyA']['ready'].is_set())
            assert web.queue.paused and not web.queue.active['onlyB']['ready'].is_set() and 'later' not in calls
            until(lambda:js("return root.querySelector('.hold').textContent==='Pause'"))
            clickNode('#entries .hold')
            until(lambda:not web.queue.active['onlyA']['ready'].is_set())
            web.queue.action(dict(op='clearQueue',tickets=[j['ticket'] for j in web.queue.action(dict(op='status'))['jobs']]))
            release.set()
            until(lambda:not web.queue.active)
            assert sorted(calls[prior:])==['onlyA','onlyB']
            request('/url',{'url':url+'/blank'})
            def disk_limit(job,path,rate):
                if job['preallocate']:
                    raise pocket.ReservationError('Not enough disk space')
                local(job,path,rate)
            web.queue=pocket.Queue(tmp/'library',disk_limit)
            web.queue.action(dict(op='settings',rights=True))
            request('/url',{'url':url+'/other/video/title'})
            click('toggle')
            until(lambda:js("return !$('save').disabled"))
            click('settings')
            assert js("return !$('preallocate').checked")
            click('preallocate')
            until(lambda:web.queue.config['preallocate'])
            click('videos')
            click('save')
            until(lambda:js("return !$('spaceError').hidden && $('pause').textContent==='Resume queue'"))
            assert js("return $('spaceError').textContent.includes('Not enough disk space')")
            assert web.queue.paused and len(web.queue.waiting)==1 and not web.queue.records
            click('settings')
            click('preallocate')
            until(lambda:not web.queue.config['preallocate'])
            click('work')
            click('pause')
            until(lambda:'other' in web.queue.records)
            until(lambda:js("return $('spaceError').hidden && $('done').textContent==='Completed (1)'"))
            print('PASS · saved queue recovery, long queue jump, hold, solo, now, browser policy, fixed detail modes, pinned presets, picker and submitted URL, incremental cards, saved lookup on demand, badge, priority, poster fit, cross-tab success and navigation, low/unknown quality, artwork choices, close after save, ineligible cleanup, group links, unloaded tabs, page reflow, real pointer drags, restored width, version badge, visible pin buttons, steady frame at two viewport sizes, left and right dock, Firefox restart, explicit repeat, auto-review, saved permission, tabs, long names, history, pause, ETA, panels, retry, cancel, clear, permission gate, dedup, 720p floor, highest, unknown, batch, navigation, JSON, single, replay, two tabs, progress, auto-save, completed, clear')
            if not core_only:
                run_fresh_cases()
        finally:
            release.set()
            if session:
                end_session()
            driver.terminate()
            driver.wait(timeout=8)
            web.shutdown()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as root:
        run(Path(root),paired_only=sys.argv[1:] in (['--paired-only'],['--packaged-only']),
            duplicate_candidates_only=sys.argv[1:]==['--duplicate-candidates-only'],
            filename_fallback_only=sys.argv[1:]==['--filename-fallback-only'],
            tag_editing_only=sys.argv[1:]==['--tag-editing-only'],
            tag_routing_only=sys.argv[1:]==['--tag-routing-only'],
            panel_case=sys.argv[2] if len(sys.argv)==3 and sys.argv[1]=='--panel-case' else None,
            core_only=sys.argv[1:]==['--core-only'],fresh_only=sys.argv[1:]==['--fresh-only'])


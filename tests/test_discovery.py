import gzip
import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urljoin, urlsplit
import discovery
from discovery import HOSTS
from hls import Denied, Problem
from test_reliability import PAGE, NEW

XH=f'https://{HOSTS["xh"]}/videos/a-long-word-separated-title-with-a-slug-xh12345'
SB=f'https://{HOSTS["sb"]}/123/video/test'
XV=f'https://www.{HOSTS["xv"]}/video.abc123/fixture'


class Discovery(unittest.TestCase):
    def test_extensionless_mp4_belongs_to_declared_player(self):
        page = 'https://example.org/watch/demo'
        url = 'https://cdn.example.org/720p/opaque.480'
        script = """<div id="player6"></div><script>
            var sources = [];
            sources.push({type:'video/mp4',src:'MEDIA',engine:'html5'});
            $_Player = new VideoPlayer({key:'fixture',relatedSelector:'#related',
                splash:true,sources: sources,timelineUrl:'poster.jpg',
                playerContainerSelector:'.embed',playerSelector:'#player6',autoplay:false});
            </script>""".replace('MEDIA',url)
        def files(markup):
            return discovery.extract(page,markup,self.fail)['files']
        self.assertEqual(files(script),[dict(url=url,ext='mp4',height=None)])
        for invalid in (script.replace('video/mp4','image/jpeg'),script.replace('sources: sources','sources: ad'),
                        script.replace('player6','ad',1),script.replace('https:','http:'),
                        script.replace('opaque.480','preview.mp4'),script.replace('720p','ads'),
                        script.replace('$_Player','sources.length=0; $_Player'),
                        script.replace('var sources','// var sources'),'<aside class="related">'+script+'</aside>',
                        script.replace('<script>','<script type="text/plain">'),
                        script.replace('<script>','<script>/*').replace('</script>','*/</script>'),
                        script.replace('<script>','<script>const raw=\x60').replace('</script>','\x60</script>'),
                        script+script,script.replace('src:',"src:prefix+")):
            with self.subTest(invalid=invalid):
                self.assertFalse(files(invalid))

    def test_provider_boundaries_and_optional_parser_scope(self):
        for key,page in [('ph',PAGE),('xh',XH),('sb',SB),('xv',XV)]:
            domain=HOSTS[key]
            self.assertEqual(discovery.provider('www.'+domain),domain)
            for lookalike in ('other'+domain,domain+'.example.org'):
                self.assertIsNone(discovery.provider(lookalike))
            with patch.object(discovery.subprocess,'run') as parse:
                parse.return_value.stdout=b'[]'
                discovery.fallback(Mock(),page,'fixture',dict(page=page,files=[],streams=[]))
                if key=='xv':
                    parse.assert_not_called()
                else:
                    self.assertEqual(json.loads(parse.call_args.kwargs['input']),[domain.split('.')[0],page,'fixture'])
        for key in ('rt','sb_cdn'):
            self.assertIsNone(discovery.provider(HOSTS[key]))

    def test_anonymous_page_accepts_only_bounded_complete_gzip(self):
        client=Mock(version='test')
        conn=client.connection.return_value
        response=conn.getresponse.return_value
        response.status=200
        response.getheader.return_value='gzip'
        def read(raw):
            response.read1.side_effect=[raw[:12],raw[12:],b'']
            return discovery.read(client,PAGE)
        page=gzip.compress(b'<html>Page</html>')
        self.assertEqual(read(page),'<html>Page</html>')
        self.assertIn('gzip',conn.request.call_args.kwargs['headers']['Accept-Encoding'])
        for bad in [page[:-1],page+page,gzip.compress(b'a'*8_000_001)]:
            with self.assertRaises(Problem):
                read(bad)
        response.getheader.return_value='identity'
        self.assertEqual(read(b'<html>Plain content</html>'),'<html>Plain content</html>')
        response.getheader.return_value='br'
        with self.assertRaises(Problem):
            read(page)

    def test_primary(self):
        player='''<video class="ad" src="/ad-2160p.mp4"></video><script>
        window.initials={"videoModel":{"idHashSlug":"xh12345"},
          "related":{"url":"/other-2160p.mp4"},
          "xplayerSettings":{"sources":{"standard":{"h264":[{"quality":"720p","url":"/film.mp4"}]},
          "hls":{"h264":{"url":"/high.m3u8"}}}}};</script>'''
        result=discovery.extract(XH,player,Mock())
        self.assertEqual([f['height'] for f in result['files']],[720])
        self.assertEqual(result['streams'][0]['url'],f'https://{HOSTS["xh"]}/high.m3u8')
        with self.assertRaisesRegex(Problem,'identity'):
            discovery.extract(XH,player.replace('xh12345','xh23456'),Mock())

    def test_video_tags_belong_to_current_player(self):
        data=dict(videoModel=dict(id=42,idHashSlug='xh12345'),
                  videoTagsComponent=dict(videoId=42,tags=[
                      dict(name='Travel',isCategory=True),dict(name='Lake',isTag=True),
                      dict(name='Lake',isTag=True),dict(name='Uploader',isUploader=True),
                      dict(name='Other',isUser=True),dict(name=7,isTag=True)]),
                  bannerBottom=dict(keywords='ad'),related=dict(tags=['unrelated']))
        def read():
            return discovery.extract(XH,'<script>window.initials='+json.dumps(data)+'</script>',Mock())
        video=read()
        self.assertEqual(video['tags'],['Travel','Lake'])
        self.assertEqual(video['categories'],['Travel'])
        self.assertEqual((video['author'],video['uploader']),('','Uploader'))
        data['videoTagsComponent']['videoId']=97
        self.assertEqual(read()['tags'],[])
        self.assertFalse(read().get('uploader'))

    def test_video_keyword_fields(self):
        source=('<meta name="keywords" content="Lake, Park"><meta property="video:tag" content="Trip">'
                '<script type="application/ld+json">{"@type":"VideoObject","keywords":["Park","North"]}</script>'
                '<div class="related"><meta property="video:tag" content="Ignore"></div>')
        self.assertEqual(discovery.extract(XH,source,Mock())['tags'],['Lake','Park','Trip','North'])

    def test_untyped_primary_video_object(self):
        markup='<script>{"@type":"VideoObject","contentUrl":"/song.mp4","name":"Echoes","author":"Pink Floyd"}</script>'
        result=discovery.extract(XH,markup,Mock())
        self.assertEqual(result['files'][0]['url'],f'https://{HOSTS["xh"]}/song.mp4')
        self.assertEqual((result['title'],result['author']),('Echoes','Pink Floyd'))

    def test_shared_primary_metadata(self):
        for page in (PAGE,XH,SB,XV):
            with self.subTest(page=page):
                other=dict(url='https://example.org/videos/unrelated',author=dict(name='Wrong'),
                           keywords=['Misleading'],**{'@type':'VideoObject'})
                current=dict(url=page,author=[dict(name='Artist')],creator='Backup',
                             uploader={'name':'Channel'},publisher={'name':'Website'},
                             keywords=['Day trip'],duration='PT2M',datePublished='2024-04-30',
                             uploadDate='2024-05-01',thumbnailUrl=['/covers/art.webp'],
                             **{'@type':['VideoObject']})
                source='<video class="primary" src="/film-720p.mp4"></video>'
                source+='<script type="application/ld+json">'+json.dumps({'@graph':[other,current]})+'</script>'
                result=discovery.extract(page,source,Mock())
                self.assertEqual((result['author'],result['uploader']),('Artist','Channel'))
                self.assertEqual(result['tags'],['Day trip'])
                self.assertEqual((result['duration'],result['published'],result['uploaded']),
                                 ('PT2M','2024-04-30','2024-05-01'))
                self.assertEqual(result['thumbnail'],urljoin(page,'/covers/art.webp'))
                self.assertEqual(len(result['files']),1)

    def test_byline_markup_without_structured_scripts(self):
        for page in (XH,SB,PAGE,XV):
            html=('<div class="related"><a rel="author">Wrong</a></div>'
                  '<span itemprop="author"><a href="/profile/a"><span>Byline</span></a></span>')
            self.assertEqual(discovery.extract(page,html,Mock())['author'],'Byline')
        html='<div class="video-detailed-info"><div class="tagsWrapper"><a class="isTag">Echoes</a></div></div>'
        self.assertEqual(discovery.extract(PAGE,html,Mock())['tags'],['Echoes'])

    def test_creator_and_uploader_scope(self):
        def read(data,body='',field='author'):
            source='<script type="application/ld+json">'+json.dumps(data)+'</script>'+body
            return discovery.extract(PAGE,source,Mock())[field]
        video={'@type':'VideoObject','creator':{'name':'Owner'},'publisher':{'name':'Site'}}
        self.assertEqual(read(video),'Owner')
        self.assertFalse(read(dict(video,url=PAGE.replace('abc123','def456'))))
        self.assertFalse(read([video,dict(video,creator='Other')]))
        profile='<div class="userInfoBlock"><span class="usernameBadgesWrapper"><a class="bolded" href="/model/u">Owner</a></span></div>'
        self.assertFalse(read({},profile))
        self.assertEqual(read({},'<div class="related">'+profile.replace('Owner','Other')+'</div>'+profile,
                              field='uploader'),'Owner')
        self.assertFalse(read({},'<a href="/model/other">Related</a>'))
        self.assertEqual(read({},'<meta name="author" content="Author">'),'Author')
        self.assertFalse(read({'@type':'VideoObject','publisher':{'name':'Site'}}))
        self.assertFalse(read({'@type':'VideoObject','publisher':{'name':'Site'}},field='uploader'))

    def test_scoped_dates_and_artwork_fall_back_independently(self):
        markup=('''<head><meta property="og:image" content="https://cdn.example.org/wide.webp">
            <meta property="video:release_date" content="2024-02-10"></head>
            <div class="recommended-videos"><video class="player" poster="/wrong.webp"></video>
            <meta itemprop="datePublished" content="2025-01-01"></div>
            <script type="application/ld+json">{"@type":"VideoObject","uploadDate":"2024-02-11",
             "thumbnailUrl":["http://cdn.example.org/insecure.jpg","https://127.0.0.1/private.jpg",
             "https://cdn.example.org/film.mp4","/ads/banner.jpg"]}</script>
            <video class="player" poster="/verified.webp" src="/main.mp4"></video>''')
        result=discovery.extract(XV,markup,Mock())
        self.assertEqual((result['published'],result['uploaded']),('2024-02-10','2024-02-11'))
        self.assertEqual(result['thumbnail'],urljoin(XV,'/verified.webp'))
        for field,markup in (('published','<meta itemprop="uploadDate" content="2024-03-01">'),
                             ('uploaded','<meta itemprop="datePublished" content="2024-05-01">'),
                             ('thumbnail','<div class="related"><video poster="/wrong.webp"></video></div>')):
            self.assertEqual(discovery.extract(XV,markup,Mock())[field],'')

    def test_xv_anonymous_desktop_and_player_data(self):
        client=Mock(version='test')
        conn=client.connection.return_value
        response=conn.getresponse.return_value
        response.status=200
        response.getheader.return_value='identity'
        for page,agent in ((XV,discovery.DESKTOP_AGENT),(PAGE,'TubePocket'),(urljoin(PAGE,'/sources'),'TubePocket'),
                           (SB,'TubePocket/test'),
                           (XH,'TubePocket/test'),(f'https://{HOSTS["ph"]}.example.org/sources','TubePocket/test')):
            response.read1.side_effect=[b'Page',b'']
            self.assertEqual(discovery.read(client,page),'Page')
            method,target=conn.request.call_args.args
            headers=conn.request.call_args.kwargs['headers']
            self.assertEqual((method,target),('GET',urlsplit(page).path+('?' + urlsplit(page).query if page==PAGE else '')))
            self.assertEqual(headers['User-Agent'],agent)
            self.assertTrue({'Cookie','Referer','Origin','Authorization'}.isdisjoint(headers))
        self.assertEqual(discovery.identity(XV),(HOSTS['xv'],'abc123'))
        self.assertEqual(discovery.identity(f'https://fr.{HOSTS["xv"]}/video123456/numeric'),(HOSTS['xv'],'123456'))
        self.assertIsNone(discovery.identity(f'https://www.{HOSTS["xv"]}.evil.example/video.abc123/fixture'))
        self.assertTrue(discovery.single(XV))
        source=f'''<link rel="canonical" href="https://fr.{HOSTS["xv"]}/video.abc123/different-slug">
        <script>html5player.setVideoTitle("Example &amp; sample");
        html5player.setVideoUrlLow('/film-low.mp4');
        html5player.setVideoUrlHigh("https:\\/\\/cdn.example.org\\/film-1080p.mp4");
        html5player.setVideoHLS("/master.m3u8");
        html5player.setThumbUrl("/covers/art.jpg");
        unrelated.setVideoUrlHigh("/other.mp4");</script>
        <aside class="related"><script>html5player.setVideoUrlHigh("/wrong.mp4");</script></aside>'''
        result=discovery.extract(XV,source,Mock())
        self.assertEqual(result['title'],'Example & sample')
        self.assertEqual([(m['url'],m['height']) for m in result['files']],
                         [(urljoin(XV,'/film-low.mp4'),None),('https://cdn.example.org/film-1080p.mp4',1080)])
        self.assertEqual(result['streams'][0]['url'],urljoin(XV,'/master.m3u8'))
        self.assertEqual(result['thumbnail'],urljoin(XV,'/covers/art.jpg'))
        with self.assertRaisesRegex(Problem,'identity'):
            discovery.extract(XV,source.replace(f'{HOSTS["xv"]}/video.abc123',f'{HOSTS["xv"]}/video.other9'),Mock())

    def test_playlist_tags_are_not_member_or_sidebar_keywords(self):
        header=('<meta name="keywords" content="Generic"><div id="js-aboutPlaylistTabView">'
                '<div id="tagSection"><a class="item isTag">Travel</a><a class="isTag">Lake</a>'
                '<a class="isTag">Travel</a></div></div>')
        cards='<ul id="videoPlaylist"><a href="/view_video.php?viewkey=abc123">One</a><a class="isTag">Wrong</a></ul>'
        result=discovery.playlist(f'https://www.{HOSTS["ph"]}/playlist/123',header+cards,Mock(),250)
        self.assertEqual(result['tags'],['Travel','Lake'])
        structured='<script type="application/ld+json">{"@type":"ItemList","keywords":"Trip, Lake"}</script>'
        extra='<div class="playlist-tags"><a rel="tag">Lake</a><a rel="tag">Hike</a></div>'
        pages=Mock(return_value='<a href="/abc-b/playlist/next"></a>'+extra.replace('Hike','Wrong'))
        sb=discovery.playlist(f'https://{HOSTS["sb"]}/abc/playlist/test',
            structured+extra+'<a href="/abc-a/playlist/test"></a><link rel="next" href="?page=2">',pages,250)
        self.assertEqual(sb['tags'],['Trip','Lake','Hike'])
        self.assertEqual(len(sb['urls']),2)

    def test_remote(self):
        read=Mock(return_value='[{"videoUrl":"'+NEW+'","quality":"1080","format":"mp4"}]')
        result=discovery.extract(PAGE,'''<script>var flashvars_1={"mediaDefinitions":[
          {"remote":true,"format":"mp4","videoUrl":"/video/get_media?id=1"}]};</script>''',read)
        self.assertEqual(result['files'][0]['height'],1080)
        read.assert_called_once_with(f'https://www.{HOSTS["ph"]}/video/get_media?id=1')
        result=discovery.extract(SB,'<script>var stream_data={"720p":["/best.mp4"]}</script>',read)
        self.assertEqual(result['files'][0]['height'],720)

    def test_ph_playlist_members_discover_hd_before_media_availability_is_known(self):
        from email.message import Message
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import pocket
        from test_hls import Response, TRACK

        playlist = urljoin(PAGE,'/playlist/123')
        pages = [PAGE.replace('abc123',f'fixture{i}') for i in range(4)]
        heights = [240,480,720,1080]
        media_status = [200,200,404,403]
        routes = {}
        versioned = 'TubePocket/'+pocket.VERSION
        links = ''.join(f'<a href="{page}&amp;pkey=123"></a>' for page in pages)
        routes[playlist] = {versioned:(200,'<ul id="videoPlaylist">'+links+'</ul>')}
        for index,page in enumerate(pages):
            definitions = []
            for height in heights:
                media = f'https://cdn.example.org/member{index}/{height}.m3u8'
                definitions.append(dict(format='hls',quality=height,videoUrl=media))
                routes[media] = {versioned:(media_status[index],TRACK if media_status[index]==200 else b'')}
            if index % 2:
                endpoint = urljoin(page,f'/video/get_media?id={index}')
                routes[endpoint] = {'TubePocket':(200,json.dumps(definitions)),versioned:(200,'[]')}
                definitions = [dict(videoUrl=endpoint,remote=True)]
            else:
                # An empty supplementary list must preserve the inline HD renditions.
                endpoint = urljoin(page,f'/video/sources.json?id={index}')
                routes[endpoint] = {'TubePocket':(200,'[]')}
                definitions.append(dict(videoUrl=endpoint,remote=True))
            canonical = f'<link rel="canonical" href="{page}">'
            player = '<script>var flashvars_1='+json.dumps(dict(mediaDefinitions=definitions))+'</script>'
            routes[page] = {'TubePocket':(200,canonical+player),versioned:(200,canonical)}

        requests = []
        def connection(host,**kwargs):
            conn = Mock()
            def response():
                method,target = conn.request.call_args.args
                headers = conn.request.call_args.kwargs['headers']
                address = 'https://'+host+target
                self.assertEqual(method,'GET')
                self.assertEqual(set(headers),{'User-Agent','Accept-Encoding'})
                requests.append(address)
                self.assertIn(headers['User-Agent'],routes[address])
                status,body = routes[address][headers['User-Agent']]
                reply = Response(body.encode() if isinstance(body,str) else body,status)
                reply.info = Message  # CookieJar reads the collection response headers.
                return reply
            conn.getresponse.side_effect = response
            return conn

        approved = dict(version=3,approved=True,id='fixture')
        with TemporaryDirectory() as tmp, patch.object(pocket,'DirectConnection',connection), patch.object(
                discovery.subprocess,'run',return_value=Mock(stdout=b'[]')):
            queue = pocket.Queue(Path(tmp),monotonic=iter(range(0,1000,2)).__next__)
            queue.action(dict(op='settings',rights=True))
            members = queue.action(dict(op='playlist',url=playlist,**approved))['urls']
            self.assertEqual(members,pages)
            self.assertEqual(queue.action(dict(op='playlistHistory',pages=members,**approved)),
                             dict(previouslyDownloaded=[]))
            for index,page in enumerate(members):
                with self.subTest(member=index):
                    result = queue.action(dict(op='discover',url=page,**approved))
                    self.assertEqual([source['height'] for source in result['streams']],heights)
                    self.assertEqual([source['url'] for source in result['streams']],
                                     [f'https://cdn.example.org/member{index}/{h}.m3u8' for h in heights])
                    self.assertEqual(result['page'],page)
                    self.assertEqual(result.get('sourceListFailed',False),index % 2 == 0)
                    for source in reversed(result['streams'][-2:]):
                        before = len(requests)
                        review = dict(op='reviewHls',url=source['url'],height=source['height'],**approved)
                        if media_status[index]==200:
                            choice, = queue.action(review)['options']
                            self.assertEqual(choice['height'],source['height'])
                        else:
                            error = Denied if media_status[index]==403 else Problem
                            with self.assertRaises(error) as failed:
                                queue.action(review)
                            self.assertEqual(failed.exception.issue['stage'],'media')
                            self.assertEqual(failed.exception.issue['status'],media_status[index])
                        self.assertEqual(requests[before:],[source['url']])
                        if media_status[index]==403:
                            break

    def test_ph_empty_or_refused_source_list_remains_a_source_list_failure(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_hls import Response
        player = b'<script>var flashvars_1={"mediaDefinitions":[{"videoUrl":"/sources"}]}</script>'
        with TemporaryDirectory() as tmp, patch.object(pocket,'DirectConnection') as connect:
            queue = pocket.Queue(Path(tmp),monotonic=iter(range(0,1000,2)).__next__)
            queue.action(dict(op='settings',rights=True))
            conn = connect.return_value
            for status in (200,404,403):
                with self.subTest(status=status):
                    conn.reset_mock()
                    conn.getresponse.side_effect = [Response(player),Response(b'[]',status)]
                    with self.assertRaises(Denied if status==403 else Problem) as failed:
                        queue.action(dict(op='discover',version=3,approved=True,id='fixture',url=PAGE))
                    self.assertEqual(failed.exception.issue.get('status'),None if status==200 else status)
                    self.assertEqual(failed.exception.issue['stage'],'source_list')
                    self.assertEqual([call.kwargs['headers']['User-Agent'] for call in conn.request.call_args_list],
                                     ['TubePocket','TubePocket'])

    def test_remote_source_failures_keep_stage_and_local_sources(self):
        source='''<script>var flashvars_1={"mediaDefinitions":[
          {"videoUrl":"/video/get_media?id=1"}]};</script>'''
        for page,markup in ((PAGE,source),(SB,'<div id="video-player" data-streamkey="123"></div>')):
            denied=Mock(side_effect=Denied('Denied',status=429))
            with self.assertRaises(Denied) as caught:
                discovery.extract(page,markup,denied)
            self.assertEqual(caught.exception.issue,{'status':429,'stage':'source_list'})
            denied.assert_called_once()
            failed=Mock(side_effect=Problem('Gone',status=410,reason='request_failed'))
            with self.assertRaises(Problem) as caught:
                discovery.extract(page,markup,failed)
            self.assertEqual(caught.exception.issue,{'status':410,'reason':'request_failed','stage':'source_list'})
            for response in ('!malformed','{"unexpected":"object"}','[]'):
                with self.subTest(page=page,response=response),self.assertRaises(Problem) as caught:
                    discovery.extract(page,markup,Mock(return_value=response))
                self.assertEqual(caught.exception.issue['stage'],'source_list')
        local=source+'<video class="primary" src="/local-720p.mp4"></video>'
        result=discovery.extract(PAGE,local,Mock(return_value='broken'))
        self.assertEqual([f['height'] for f in result['files']],[720])
        self.assertTrue(result['sourceListFailed'])
        with self.assertRaises(Denied):
            discovery.extract(PAGE,local,Mock(side_effect=Denied('Denied',status=429)))
        for response in ('[{"videoUrl":"/best-1080p.mp4"}]','[{"videoUrl":"/only.m3u8"}]'):
            result=discovery.extract(PAGE,local,Mock(return_value=response))
            self.assertFalse(result.get('sourceListFailed'))

    def test_playlist(self):
        sb=f'https://{HOSTS["sb"]}/abc/playlist/a'
        ph=f'https://www.{HOSTS["ph"]}/playlist/123'
        for url in (sb,ph):
            self.assertFalse(discovery.single(url))
        self.assertTrue(all(map(discovery.single,[SB,PAGE,XH,NEW])))
        links=''.join(f'<a href="/abc-{i}/playlist/test"></a>' for i in range(40))
        self.assertEqual(len(discovery.playlist(sb,links,Mock(),250)['urls']),40)
        initial='<script>var itemsCount = 398 || 0; var lazyloadUrl = "/playlist/viewChunked?id=123&token=x";</script>'
        read=Mock(side_effect=[''.join(f'<a href="/view_video.php?viewkey=ph{i}&amp;pkey=123"></a>'
                                       for i in range(start,start+40)) for start in range(0,360,40)]+[''])
        initial+='<ul id="videoPlaylist">'+''.join(f'<a href="/view_video.php?viewkey=a{i}"></a>' for i in range(36))+'</ul>'
        limited=discovery.playlist(ph,initial,read,250)
        self.assertEqual(limited['reported'],398)
        self.assertEqual(len(limited['urls']),36)
        read.assert_not_called()
        page=discovery.playlist(ph,initial,read,398)
        self.assertEqual(len(page['urls']),396)
        self.assertEqual(page['reported'],398)

    def test_xv_numbered_playlist_ignores_reported_count_and_other_videos(self):
        page=f'https://www.{HOSTS["xv"]}/playlists/42/example'
        one='<div class="thumb-block"><a href="/video.abc123/clip">One</a></div>'
        two='<div class="thumb-block"><a href="/video987654/clip">Two</a></div>'
        noise=('''<aside id="related-videos"><div class="thumb-block">
                    <a href="/video.wrong42/other">Recommendation</a></div></aside>
                  <a href="/video.ignored1/elsewhere">Navigation</a>
                  <div class="thumb-block"><a href="https://example.org/video.abc123/other">Offsite</a></div>''')
        pagination=('''<nav class="pagination"><a href="/playlists/42/example/2">Last</a>
                       <a href="/playlists/43/other/1">Other list</a>
                       <a href="/playlists/42/example/1">Next</a></nav>''')
        initial=('<script type="application/ld+json">{"@type":"ItemList","numberOfItems":1,'
                 '"keywords":"Echoes"}</script>')+noise+one+pagination
        following='<link rel="next" href="/playlists/42/example/2">'+one
        read=Mock(side_effect=[following,two+'<a rel="next" href="/playlists/42/example/1">Loop</a>'])
        result=discovery.playlist(page,initial,read,10)
        self.assertEqual(result['reported'],1)
        self.assertEqual(result['tags'],['Echoes'])
        self.assertEqual(result['urls'],[urljoin(page,'/video.abc123/clip'),urljoin(page,'/video987654/clip')])
        self.assertEqual([c.args[0] for c in read.call_args_list],[page+'/1',page+'/2'])

    def test_generic_playlists_scope_numeric_routes_and_explicit_pagination(self):
        for host in ('videos.example.org',f'www.{HOSTS["rt"]}'):
            with self.subTest(host=host):
                page=f'https://{host}/playlist/collection'
                initial='''<div class="video-card" data-video-id="12345"><a href="/12345">A</a></div>
                <div class="video-card" data-video-id="77"><a href="/watch?id=88">Conflicting ID</a></div>
                <div class="video-card"><a href="/watch?id=55&amp;token=secret">Private query</a></div>
                <a href="/56789">Outside a card</a><div class="recommendations"><div class="video-card">
                <a href="/67890">Wrong card</a></div></div>
                <link href="?page=2" rel="next prefetch">'''
                following='''<article class="video-item"><a href="/watch?id=42">B</a></article>
                    <article class="video-item"><a href="/video54321/example">C</a></article>
                    <a rel="next" href="/playlist/other?page=3">Other playlist</a>'''
                read=Mock(return_value=following)
                result=discovery.playlist(page,initial,read,10)
                self.assertEqual(result['urls'],[urljoin(page,p) for p in ['/12345','/watch?id=42','/video54321/example']])
                self.assertIsNone(result['reported'])
                read.assert_called_once_with(page+'?page=2')
                self.assertTrue(all(map(discovery.single,result['urls'])))

    def test_playlist_next_with_opaque_query_or_different_origin_stays_unread(self):
        page='https://videos.example.org/playlist/collection'
        for href in ('?page=2&amp;token=secret','https://other.example.org/playlist/collection?page=2'):
            with self.subTest(href=href):
                read=Mock()
                initial='<article class="video-item"><a href="/12345">A</a></article>'
                result=discovery.playlist(page,initial+f'<a rel="next" href="{href}">Next</a>',read,10)
                self.assertEqual(result['urls'],[urljoin(page,'/12345')])
                read.assert_not_called()

    def test_provider_retry_after_precedes_page_and_media_admission(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_hls import Response
        with TemporaryDirectory() as tmp, patch.object(pocket,'DirectConnection') as connect:
            now = 0
            q = pocket.Queue(Path(tmp),monotonic=lambda:now,clock=lambda:0)
            q.action(dict(op='settings',rights=True,reviewDelayMs=250))
            request = dict(op='discover',version=3,id='one',approved=True,url=SB)
            conn = connect.return_value
            conn.getresponse.return_value = Response(b'',502,**{'Retry-After':'60'})
            with self.assertRaises(Problem) as first:
                q.action(request)
            self.assertEqual(first.exception.issue.get('retryAfterMs'),60000)
            self.assertEqual(first.exception.issue['status'],502)
            now = 30
            for op,ext in [('discover',''),('reviewDirect','.mp4'),('reviewHls','.m3u8')]:
                with self.assertRaises(Problem) as held:
                    q.action(dict(request,op=op,url=SB.replace('://','://www.')+ext))
                self.assertEqual(held.exception.issue['retryAfterMs'],30000)
            self.assertEqual(conn.request.call_count,1)
            now = 60
            conn.getresponse.return_value = Response(b'',502)
            with self.assertRaises(Problem) as ordinary:
                q.action(request)
            self.assertNotIn('retryAfterMs',ordinary.exception.issue)
            self.assertEqual(conn.request.call_count,2)
            with self.assertRaises(Problem) as browser:
                q.action(dict(request,op='reviewPageSlot',host=HOSTS['xh'],status=503,
                              retryAfter='Thu, 01 Jan 1970 00:01:00 GMT'))
            self.assertEqual(browser.exception.issue['retryAfterMs'],60000)
            with self.assertRaises(Problem):
                q.action(dict(request,url=XH))
            self.assertEqual(conn.request.call_count,2)

    def test_page_admission_across_tabs_and_aliases(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            now = 0
            prefs = Path(tmp)/'settings.json'
            def helper():
                return pocket.Queue(Path(tmp)/'out',prefs=prefs,monotonic=lambda:now,random_fraction=lambda:0)
            q = helper()
            self.assertEqual(q.config['reviewDelayMs'],1000)
            for invalid in (249,30001,0,True,'1000',250.5,None):
                with self.assertRaisesRegex(Problem,'reviewDelayMs'):
                    q.action(dict(op='settings',reviewDelayMs=invalid))
            request = dict(op='discover',version=3,id='one',approved=True,url=SB)
            alias = dict(request,id='two',url=SB.replace('://','://www.'))
            with self.assertRaisesRegex(Problem,'permission'):
                q.action(request)
            for delay in [250,1000,30000]:
                q.action(dict(op='settings',rights=True,reviewDelayMs=delay))
                q = helper()
                self.assertEqual(q.action(dict(op='status'))['settings']['reviewDelayMs'],delay)
                with patch.object(q,'discover',return_value={}) as read:
                    q.action(request)
                    now += (delay-1)/1000
                    with self.assertRaises(Problem) as wait:
                        q.action(dict(alias,fallback=True))
                    self.assertEqual(wait.exception.issue['reason'],'page_delay')
                    self.assertIn(wait.exception.issue['retryAfterMs'],[1,2])
                    self.assertEqual(q.reviewing,0)
                    self.assertEqual(read.call_count,1)
                    q.action(dict(request,url=XV))
                    with patch.object(pocket,'review_direct',return_value={}):
                        q.action(dict(request,op='reviewDirect',url=SB+'.mp4'))
                    now += .00101
                    q.action(alias)
                    self.assertEqual(read.call_count,3)
                    with self.assertRaises(Problem):
                        q.action(dict(request,op='reviewPageSlot',host=HOSTS['sb']))
                    q.reviewing=2
                    with self.assertRaisesRegex(Problem,'Two media reviews'):
                        q.action(dict(request,url=XH))
                    q.reviewing=0
                    q.action(dict(request,url=XH))

    def test_page_jitter_samples_once_across_tabs_and_caps_at_250_ms(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            now = 0
            fraction = Mock(side_effect=[0,1,.5,1,0])
            q = pocket.Queue(Path(tmp),monotonic=lambda:now,random_fraction=fraction)
            q.action(dict(op='settings',rights=True))
            request = dict(op='discover',version=3,id='first',approved=True,url=SB)
            alias = dict(request,op='reviewPageSlot',id='other',host='www.'+HOSTS['sb'])
            with patch.object(q,'discover',return_value={}) as read:
                q.action(request)
                for now in (.5,.999):
                    with self.assertRaises(Problem) as pending:
                        q.action(alias)
                    self.assertEqual(pending.exception.issue['reason'],'page_delay')
                    fraction.assert_called_once_with()
                now = 1
                q.action(alias)
                now = 2.099
                with self.assertRaises(Problem):
                    q.action(request)
                self.assertEqual(fraction.call_count,2)
                now = 2.1
                q.action(request)
                self.assertEqual(read.call_count,2)
                q.action(dict(op='settings',reviewDelayMs=30000))
                now = 32.224
                with self.assertRaises(Problem):
                    q.action(alias)
                now = 32.2251
                q.action(alias)
                with self.assertRaises(Problem) as capped:
                    q.action(alias)
                self.assertEqual(capped.exception.issue['retryAfterMs'],30250)
                with patch.object(pocket,'review_direct',return_value={}):
                    q.action(dict(request,op='reviewDirect',url=SB+'.mp4'))
                self.assertEqual(fraction.call_count,4)
                q.action(dict(request,url=XV))
                self.assertEqual(fraction.call_count,5)

    def test_playlist_pages_share_video_pacing_and_recheck_permission(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            now = 0
            page = 'https://videos.example.org/playlist/collection'
            first = '<div class="video-card"><a href="/12345">A</a></div><link href="?page=2" rel="next">'
            second = '<div class="video-card"><a href="/56789">B</a></div>'
            request = dict(op='playlist',url=page,id='playlist',version=3,approved=True)
            fraction = Mock(return_value=1)
            q = pocket.Queue(Path(tmp),monotonic=lambda:now,random_fraction=fraction)
            q.action(dict(op='settings',rights=True,reviewDelayMs=250))
            def advance(seconds):
                nonlocal now
                now += seconds
            with patch.object(discovery,'read',side_effect=[first,second]) as read, patch.object(
                    pocket.time,'sleep',side_effect=advance):
                self.assertEqual(len(q.action(request)['urls']),2)
                self.assertGreaterEqual(now,.275)
                self.assertLessEqual(now,.276)
                self.assertEqual(fraction.call_count,2)
                for op in ('playlist','discover'):
                    with self.assertRaises(Problem) as wait:
                        q.action(dict(request,op=op))
                    self.assertEqual(wait.exception.issue['reason'],'page_delay')
                self.assertEqual(read.call_count,2)
            now += .2751
            with patch.object(discovery,'read',return_value=first) as read, patch.object(
                    pocket.time,'sleep',side_effect=lambda seconds:q.action(dict(op='settings',rights=False))):
                with self.assertRaisesRegex(Problem,'cancelled'):
                    q.action(request)
                self.assertEqual(read.call_count,1)
                self.assertEqual(fraction.call_count,3)

    def test_page_jitter_one_second_intervals_have_the_expected_range_and_mean(self):
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            now_ms = 0
            samples = [index/100 for index in range(101)]
            fraction = Mock(side_effect=[*samples,0])
            q = pocket.Queue(Path(tmp),monotonic=lambda:now_ms/1000,random_fraction=fraction)
            q.action(dict(op='settings',rights=True))
            request = dict(op='reviewPageSlot',version=3,id='fixture',approved=True,host=HOSTS['sb'])
            q.action(request)
            intervals = []
            for index in range(len(samples)):
                before = now_ms
                now_ms += 999+index
                with self.assertRaises(Problem) as held:
                    q.action(request)
                self.assertEqual(held.exception.issue['reason'],'page_delay')
                self.assertEqual(fraction.call_count,index+1)
                now_ms = before+1000+index
                # Work just inside the allowed boundary, avoiding float roundoff.
                now_ms += 0.00001
                q.action(request)
                intervals.append(round(now_ms-before))
            self.assertEqual(intervals,list(range(1000,1101)))
            self.assertEqual(sum(intervals)/len(intervals),1050)
            self.assertEqual(fraction.call_count,len(samples)+1)

    def test_playlist_uses_legacy_completed_history_without_opening_saved_files(self):
        import hashlib
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefs = root/'settings.json'
            history = root/'history.json'
            page = 'https://videos.example.org/playlist/demo'
            paths = [f'/watch/{i}' for i in range(250)]
            pages = [urljoin(page,path) for path in paths]
            markup = ''.join(f'<div class="video-card"><a href="{path}">Demo</a></div>' for path in paths)
            records = {'web'+hashlib.sha256((url+'\n').encode()).hexdigest()[:61]:[0] for url in pages[:238]}
            pocket.save_history(history,records)
            original = history.read_bytes()
            queue = pocket.Queue(root/'missing-downloads',prefs=prefs)
            self.assertTrue(queue.config['skipSavedPlaylistVideos'])
            queue.action(dict(op='settings',rights=True))
            approval = dict(version=3,approved=True)
            with patch.object(discovery,'read',return_value=markup) as read:
                playlist = queue.action(dict(op='playlist',url=page,id='playlist',**approval))
                request = dict(op='playlistHistory',pages=playlist['urls'],**approval)
                self.assertEqual(playlist['urls'],pages)
                self.assertEqual(queue.action(request),dict(previouslyDownloaded=list(range(238))))
                read.assert_called_once()
            self.assertEqual(history.read_bytes(),original)
            self.assertFalse((root/'missing-downloads').exists())
            queue.action(dict(op='settings',skipSavedPlaylistVideos=False))
            reloaded = pocket.Queue(root/'missing-downloads',prefs=prefs)
            self.assertIs(reloaded.config['skipSavedPlaylistVideos'],False)
            self.assertEqual(reloaded.action(request),dict(previouslyDownloaded=[]))
            with self.assertRaisesRegex(Problem,'skipSavedPlaylistVideos received 1'):
                queue.action(dict(op='settings',skipSavedPlaylistVideos=1))
            with self.assertRaisesRegex(Problem,'permission'):
                reloaded.action(dict(request,approved=False))
            with self.assertRaises(Problem):
                reloaded.action(dict(request,pages=pages+[page]))

    def test_playlist_history_keeps_conflicting_qualified_and_unverified_members_eligible(self):
        import hashlib
        import pocket
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefs = root/'settings.json'
            sb_alias = f'https://{HOSTS["sb"]}/demo-123/playlist/test'
            sb_legacy_only = f'https://{HOSTS["sb"]}/demo-456/playlist/other'
            xv_other = XV.replace('/fixture','/second-fixture')
            xh_other = XH.replace('long-word','short-reel')
            unverified = 'https://videos.example.org/watch/7'
            good = 'https://videos.example.org/watch/8'
            accepted = 'https://videos.example.org/watch/9'
            records,details = {'456':[1]},{}
            records['web'+hashlib.sha256((sb_alias+'\n').encode()).hexdigest()[:61]] = [1]
            def save(page,*,key=None,warning=False,manual=False):
                digest = hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
                key = key or 'web'+digest
                records[key] = [1]
                slot = dict(id=key,sourceId='src'+digest,sourcePage=page,
                            savedAt=1,occurrence='a'*16,measuredHeight=720,verifiedQuality=720)
                if warning:
                    slot['unverifiedReason'] = 'Incomplete fixture'
                if manual:
                    slot.update(measuredWidth=1280,manual=dict(version=1,accepted=True,originals=[]))
                details[key] = [slot]
            save(SB,key='123')
            save(XV)
            save(xv_other)
            save(XH)
            save(unverified,warning=True)
            save(good)
            save(accepted,warning=True,manual=True)
            pocket.save_history(root/'history.json',records,details)
            queue = pocket.Queue(root/'missing-downloads',prefs=prefs)
            queue.action(dict(op='settings',rights=True))
            pages = [sb_alias,sb_legacy_only,SB,XV,xv_other,xh_other,xh_other+'?part=2',unverified,good,accepted]
            request = dict(op='playlistHistory',version=3,approved=True,pages=pages)
            self.assertEqual(queue.action(request),dict(previouslyDownloaded=[2,5,8,9]))

    def test_local_parser_only_after_builtin_exhaustion(self):
        import pocket
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            q=pocket.Queue(Path(tmp),monotonic=iter(range(10000)).__next__)
            q.action(dict(op='settings',rights=True))
            media='<video class="main" src="/video-1080p.mp4"></video>'
            with patch.object(discovery,'read',return_value=media) as read,patch.object(
                    discovery,'fallback',side_effect=lambda client,page,source,data:data) as parse:
                query=dict(op='discover',id='test',approved=True,version=3,url=PAGE)
                self.assertEqual(q.action(query)['files'][0]['height'],1080)
                parse.assert_not_called()
                read.return_value=media.replace('1080p','480p')
                self.assertTrue(q.action(query)['fallback'])
                parse.assert_called_once()
                read.return_value='<link rel="canonical" href="/view_video.php?viewkey=wrong">'
                with self.assertRaisesRegex(Problem,'identity'):
                    q.action(query)
                parse.assert_called_once()

    def test_player_libraries_and_related_structured_data_are_not_primary(self):
        html='''<script>var unrelated=true</script>
        <script src="/player.js">var playerConfig={"mediaDefinitions":[
          {"quality":"2160","videoUrl":"/demo.mp4"}]};</script>
        <script type="application/ld+json">{"@type":"VideoObject","contentUrl":"/related.mp4"}</script>
        <video id="primary"><source src="film-1080p.mp4"></video>'''
        data=discovery.extract('https://example.org/watch/clip',html,Mock())
        self.assertEqual([f['url'] for f in data['files']],['https://example.org/watch/film-1080p.mp4'])

    def test_expiry_must_be_unambiguous(self):
        for field in ('validto','expires','expiry','expire','exp'):
            address=NEW+'?'+field+'=1700000000'
            self.assertTrue(discovery.expired(address,1700000000))
            self.assertFalse(discovery.expired(address,1699999999))
            self.assertFalse(discovery.expired(address+'&exp=1700000001',1700000000))
        self.assertFalse(discovery.expired(NEW+'?token=1700000000',1700000000))

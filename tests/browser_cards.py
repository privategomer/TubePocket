"""Offline Firefox checks for the unified video card."""
import json
from urllib.parse import quote
from unittest.mock import patch

import pocket
from browser_views import start_independent_review


COVER = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAAD0lEQVR4nGNwWLCgYMICAAo3AyHoL7wOAAAAAElFTkSuQmCC'


def check_review_cards(js,click,click_node,web,net,request,url,tmp,capture,until):
    previous=web.queue
    before=len(net.requests),len(net.probes),len(net.sent)
    web.queue=queue=pocket.Queue(tmp/'review-cards')
    queue.action(dict(op='settings',rights=True,dock='float'))
    page='https://example.org/watch/trail'
    direct='https://cdn.example.org/card-720p.mp4'
    image='https://cdn.example.org/card.png'
    markup=(f'<link rel="canonical" href="{page}">'
            f'<video class="primary" src="{direct}"></video>'
            '<script type="application/ld+json">'+json.dumps({
                '@type':'VideoObject','url':page,'name':'A trail through the mountains',
                'author':'Artist','uploader':'Channel','datePublished':'2024-04-01',
                'uploadDate':'2024-04-02','keywords':['Walk'],'thumbnailUrl':image})+'</script>')
    action=queue.action
    artwork=[]
    images={image}
    fail_artwork=False

    def record(data):
        if data['op']=='thumbnail':
            assert data['url'] in images and data==dict(op='thumbnail',version=3,approved=True,url=data['url'])
            artwork.append(data)
            if fail_artwork:
                raise pocket.Problem('Image unavailable')
            return dict(image=COVER)
        return action(data)

    def visit(target,case,card=True):
        fixture=url+'/web/provider-card-'+case+'#'+quote(target,safe='')
        request('/url',{'url':fixture})
        until(lambda:js("return location.pathname==='/web/provider-card-"+case+"' && typeof window.openPocket==='function'"))
        js('return window.openPocket()')
        until(lambda:js("return root && $('rights').checked"))
        # Each fixture page starts a separate review. Discard any checkpoint
        # left by trusted edits to cards on the previous page.
        start_independent_review(js,click,until)
        if card:
            until(lambda:js("return !!root.querySelector('#results .videoCard .item input')"))

    def checked():
        return js("return root.querySelector('#results .videoCard .item input').checked")

    def layout(side,width):
        js(f"""const key='panelPixels',value={{dock:'{side}',pinned:{width},floating:{width},height:940,x:20,y:20}};
            GM_setValue(key,value);
            dispatchEvent(new StorageEvent('storage',{{key,newValue:JSON.stringify(value)}}));""")
        until(lambda:js(f"""const r=root.querySelector('section').getBoundingClientRect();
            return r.width==={width} && r.left>=0 && r.right<=innerWidth;"""))
        assert js("return $('videoList').scrollWidth<=$('videoList').clientWidth+1")
    queue.action=record
    rect=request('/window/rect',method='GET')
    request('/window/rect',dict(width=1200,height=1150))
    prior=None
    try:
        with patch.object(pocket.discovery,'read',return_value=markup):
            visit(page,'ready')
            prior=js("return GM_getValue('panelPixels',null)")
            until(lambda:js("return !$('save').disabled"))
            assert checked()
            assert js("""const card=root.querySelector('#results .videoCard');
                return [card.querySelector('.viewVideo').textContent,
                    card.querySelector('.itemTagEditor summary').textContent,card.querySelector('.preview summary').firstChild.data,
                    card.innerText.includes('https://'),!!card.querySelector('.videoThumbnail img')];""")==[
                    'View video','Tags & metadata · 1','Filename & destination',False,False]
            assert not artwork
            click_node('#results .videoCard .itemTagEditor summary')
            assert js("""const card=root.querySelector('#results .videoCard');
                return ['Artist','Channel','2024-04-01','2024-04-02'].every(value=>card.innerText.includes(value));""")
            assert js("""const tokens=[...$('patternFields').options].slice(1);
                const buttons=[...root.querySelectorAll('#results .metadata dt button')];
                return tokens.length===20 && tokens.every(option=>option.textContent==='{'+option.value+'}' && option.title) &&
                    buttons.every(button=>tokens.some(option=>option.textContent===button.textContent && option.title===button.title)) &&
                    ['author','uploader','published','date','uploaddate','tags'].every(key=>buttons.some(button=>button.textContent==='{'+key+'}'));""")
            for key,value in [('author','Artist'),('uploader','Channel'),('date','2024-04-01'),
                              ('published','2024-04-01'),('uploaddate','2024-04-02'),('title','A trail through the mountains')]:
                token='{'+key+'}'
                button=js(f"""$('pattern').select();return [...root.querySelectorAll('#results .metadata dt button')]
                    .find(button=>button.textContent==='{token}')""")
                request('/element/'+next(iter(button.values()))+'/click',{})
                until(lambda:queue.config['pattern']==token and js("return $('saved').textContent==='Saved'"))
                assert js("return $('patternPreview').querySelector('code').textContent")==value+'.mp4'
            js("$('options').open=false")
            click_node('#results .videoCard .itemTagEditor summary')
            for width in (332,431,560):
                layout('float',width)
                capture(f'video-card-off-{width}')
            click('settings')
            js("$('showThumbnails').closest('details').open=true")
            click('showThumbnails')
            until(lambda:queue.config['showThumbnails'])
            click('videos')
            until(lambda:js("return !!root.querySelector('.videoThumbnail:not([hidden]) img')?.naturalWidth"))
            assert len(artwork)==1
            for side in ('float','right'):
                click_node('button[data-dock="'+side+'"]')
                for width in (332,431,560):
                    layout(side,width)
                    dimensions=js("""
                        const card=root.querySelector('#results .videoCard'), thumb=card.querySelector('.videoThumbnail img');
                        const bounds=thumb.getBoundingClientRect();
                        return [Math.round(bounds.width),card.scrollWidth<=card.clientWidth && Math.abs(bounds.width-2*bounds.height)<1];""")
                    assert abs(dimensions[0]-min(120,max(64,round(width*.25-20))))<=4,dimensions
                    assert dimensions[1]
                    capture(f'video-card-{side}-{width}')
            assert js("return root.querySelector('.videoThumbnail img').currentSrc.startsWith('data:image/png;base64,')")
            js("""window.revealed=0;
                const player=document.createElement('video');
                player.scrollIntoView=()=>window.revealed++;
                document.body.prepend(player);""")
            click_node('.videoThumbnail')
            until(lambda:js('return window.revealed===1'))
            assert checked() and len(artwork)==1
            click('settings')
            js("$('showThumbnails').closest('details').open=true")
            click('showThumbnails')
            until(lambda:not queue.config['showThumbnails'])
            click('videos')
            until(lambda:js("return !root.querySelector('.videoThumbnail img')"))
            assert len(artwork)==1

            queue.action(dict(op='settings',showThumbnails=True,minimum=1080))
            fail_artwork=True
            visit(page,'below')
            until(lambda:len(artwork)==2)
            assert not checked()
            assert js("""const card=root.querySelector('#results .videoCard');
                return card.querySelector('.videoStatus').textContent.includes('Below your 1080p minimum') &&
                    card.querySelector('.videoStatus').textContent.includes('Select this video to override');""")
            capture('video-card-below-minimum')
            click_node('#results .videoCard .item input')
            assert checked() and js("return !$('save').disabled && !root.querySelector('.videoThumbnail img')")
            assert queue.config['minimum']==1080
            assert js("return $('results').querySelector('.videoStatus').textContent.includes('Minimum overridden')")
            capture('video-card-override')
            assert js("return $('dismissLow').disabled && $('dismissLow').textContent.endsWith('(0)')")

            # An incomplete list still has a best confirmed height. Only this review loses the card.
            queue.action(dict(op='settings',showThumbnails=False))
            visit('https://example.org/home','incomplete',card=False)
            incomplete=pocket.discovery.extract(page,markup,lambda _:None)
            with patch.object(queue,'discover',return_value=dict(incomplete,sourceListFailed=True)):
                js(f"window.prompt=()=>{json.dumps(page)};")
                click('pasteGroup')
                until(lambda:js("return !$('pasteGroup').disabled && $('results').textContent.includes('Source list incomplete')"))
            click('filterExceptions')
            assert js("return $('dismissLow').textContent==='Below configured minimum (1)'")
            for attempt in range(2):
                click('reviewActionButton')
                click_node('#dismissLow')
                assert js("""return !$('results').querySelector('.videoCard') && $('dismissLow').disabled &&
                    !$('undoDismissal').hidden && $('filterAll').textContent==='All (0)'""")
                if attempt==0:
                    click('undoDismissal')
                    assert not checked() and js("return !!$('results').querySelector('.recheckQuality')")
            assert queue.config['minimum']==1080 and not queue.waiting

            queue.action(dict(op='settings',showThumbnails=False,minimum=720))
            visit('https://example.org/home','tabs',card=False)
            js(f"window.prompt=()=>{json.dumps(page)};")
            click('pasteGroup')
            until(lambda:js("return !!root.querySelector('#results .viewVideo') && !$('pasteGroup').disabled"))
            js(f"""const page={json.dumps(page)};
                window.batchTabs={{direct:{{tubePocket:{{token:'a'.repeat(32),page}}}},
                    stream:{{streamOnly:true,token:'b'.repeat(32),page}}}};
                window.savedSignals=[];window.opened=[];
                const write=GM_setValue;
                window.GM_setValue=(key,value)=>{{
                    write(key,value);
                    if(key==='tabSignal' && value.action==='view'){{
                        const [token,request]=Object.entries(value.targets)[0];
                        window.savedSignals.push(token);
                        if(!window.discarded) window.dispatchEvent(new StorageEvent('storage',{{key:'tabViewResult',
                            newValue:JSON.stringify({{token,request}})}}));
                    }}
                }};
                const anchorClick=HTMLAnchorElement.prototype.click;
                HTMLAnchorElement.prototype.click=function(){{
                    if(this.href===page) window.opened.push([this.href,this.target,this.rel]);
                    else anchorClick.call(this);
                }};""")
            click_node('#results .viewVideo')
            until(lambda:js("return root.querySelector('#results .viewTabs:not([hidden])')?.querySelectorAll('button').length===2"))
            assert js("return root.querySelector('#results .viewTabs a').rel")=='noopener noreferrer'
            click_node('#results .viewTabs button:nth-child(2)')
            until(lambda:js("return root.querySelector('#results .viewTabs').hidden"))
            assert js('return [window.savedSignals,window.opened]')==[['b'*32],[]]
            assert checked()
            js("""delete window.batchTabs.direct;window.discarded=true;
                Object.defineProperty(navigator,'userActivation',{configurable:true,value:{isActive:false}})""")
            click_node('#results .viewVideo')
            until(lambda:js("return !!root.querySelector('#results .viewTabs:not([hidden]) a')"))
            assert js('return window.savedSignals')==['b'*32,'b'*32]
            assert js("""const link=root.querySelector('#results .viewTabs a');
                return [link.href,link.target,link.rel,link.textContent];""")==[
                page,'_blank','noopener noreferrer','Open in new tab']
            assert checked()
            js("window.batchTabs={};delete navigator.userActivation")
            click_node('#results .viewVideo')
            until(lambda:js("return window.opened.length===1"))
            assert js("return window.opened[0]")==[page,'_blank','noopener noreferrer']
            assert js("return root.querySelector('#results .viewTabs').hidden")

        # A distant card must not request its image until we approach it.
        pages=[page+str(i) for i in range(6)]
        covers=[image.replace('.png',f'{i}.png') for i in range(6)]
        images.update(covers)
        def gallery(client,target,*args,**kwargs):
            index=pages.index(target)
            title=('Long title with missing metadata ' + 'mountains'*25) if index==0 else f'Trail {index}'
            if index==1:
                raise pocket.Problem('Public page unavailable')
            return (f'<title>{title}</title><link rel="canonical" href="{target}">'
                    f'<video class="primary" src="{direct}" poster="{covers[index]}"></video>'
                    f'<meta property="og:image" content="{covers[index]}">')
        fail_artwork=False
        queue.action(dict(op='settings',showThumbnails=True))
        with patch.object(pocket.discovery,'read',side_effect=gallery):
            visit('https://example.org/gallery','gallery',card=False)
            layout('float',332)
            js(f"window.prompt=()=>{json.dumps(chr(10).join(pages))}")
            click('pasteGroup')
            until(lambda:js("return !$('pasteGroup').disabled && $('results').children.length===6"))
            requested=lambda:[data['url'] for data in artwork]
            until(lambda:covers[0] in requested())
            assert covers[-1] not in requested()
            for width in (332,431,560):
                layout('float',width)
                assert js("""const card=$('results').querySelector('article'),box=card.getBoundingClientRect();
                    return ['.itemTagEditor','.preview'].every(sel=>{
                      const r=card.querySelector(sel).getBoundingClientRect();
                      return Math.abs((r.left-box.left)-(box.right-r.right))<=1;
                    }) && $('reviewToolbar').scrollWidth<=$('reviewToolbar').clientWidth+1""")
                capture(f'video-card-long-{width}')
            js("$('results').lastChild.scrollIntoView({block:'end'})")
            until(lambda:covers[-1] in requested())
            assert requested().count(covers[-1])==1
            js("$('results').querySelector('.exclusion').scrollIntoView({block:'center'})")
            capture('video-card-failure')
        queue.action(dict(op='settings',showThumbnails=False))
        request('/url',{'url':url+'/a/video/title'})
        until(lambda:js("return typeof window.openPocket==='function'"))
        js('return window.openPocket()')
        until(lambda:js("let token;GM_getTabs(t=>token=t.b?.tubePocket?.token);return token"))
        js("""window.focusCalls=0;window.focus=()=>window.focusCalls++;
            let token;GM_getTabs(t=>token=t.b.tubePocket.token);
            window.viewSignal=()=>dispatchEvent(new StorageEvent('storage',{key:'tabSignal',newValue:JSON.stringify({
                action:'view',time:Date.now(),targets:{[token]:'c'.repeat(32)}})}));
            window.viewSignal();""")
        until(lambda:js('return window.focusCalls===1'))
        assert js("""history.replaceState(null,'','/a/video/title?video=2');window.viewSignal();
                       return window.focusCalls""")==1
        print('PASS · Firefox review cards, thumbnail privacy and sizing, tab choice and stale focus rejection')
    finally:
        web.queue=previous
        del net.requests[before[0]:]
        del net.probes[before[1]:]
        del net.sent[before[2]:]
        js("localStorage.removeItem('panelPixels')" if prior is None else f"GM_setValue('panelPixels',{json.dumps(prior)})")
        request('/window/rect',rect)

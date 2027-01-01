"""Offline Firefox checks for the unified video card."""
import json
from urllib.parse import quote
from unittest.mock import patch

import pocket
from browser_views import layout_panel, start_independent_review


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
        check_manual_verification(js,click,click_node,request,queue,visit,layout,capture,until)
    finally:
        web.queue=previous
        del net.requests[before[0]:]
        del net.probes[before[1]:]
        del net.sent[before[2]:]
        js("localStorage.removeItem('panelPixels')" if prior is None else f"GM_setValue('panelPixels',{json.dumps(prior)})")
        request('/url',{'url':url+'/finished'})
        request('/window/rect',rect)


def check_manual_verification(js,click,click_node,request,queue,visit,layout,capture,until):
    # Only synthetic inspection replies and opening requests cross this boundary.
    warning = 'Audio ended early'
    differences = ['Duration differs by more than 250 ms','File or track metadata differs',
                   'Tracks, flags or chapters differ']
    tracks = ['video h264','audio aac']
    replacement = dict(width=1920,height=1080,quality=1080,durationSeconds=67,tracks=tracks)
    old = dict(width=1280,height=720,quality=720,durationSeconds=63,tracks=tracks)
    copies = [dict(old,index=2,path='/Archive/Original.mp4',differences=differences,confirmIdentity=True),
              dict(old,index=4,path='/Archive/Excluded.mp4',differences=[],confirmIdentity=False),
              dict(index=5,path='/Archive/Protected.mp4',blocked='Original changed since selection')]
    cards = [dict(id=f'manual{i}',ticket=f'{i:016x}',number=i,filename=f'Clip {i}.mp4',
                  height=1080,measuredWidth=1920,measuredHeight=1080,received=1024,
                  state='Unverified',unverifiedReason=warning,canOpenFile=True)
             for i in range(1,5)]
    originals = {1:copies,3:[dict(copies[1],index=7,path='/Archive/Retained.mp4')]}
    for saved in cards:
        saved['cleanup'] = [dict(path=copy['path'],result='Kept · Upgrade did not complete')
                           for copy in originals.get(saved['number'],[])]
    opened,accepted,reviews = [],[],{}
    batches,cleared = [],[]
    modern = False
    action = queue.action

    def manual(data):
        op = data['op']
        if op=='clearCompleted':
            cleared.append(data['tickets'])
            cards[:] = [item for item in cards if item['ticket'] not in data['tickets']]
        if op=='reviewUnverified':
            assert set(data)=={'op','ticket'}
            item = next(card for card in cards if card['ticket']==data['ticket'])
            token = f'{len(reviews)+1:032x}'
            reviews[token] = item
            saved_path = '/Archive/Retained.mp4' if item is cards[3] else '/Saved/'+item['filename']
            return dict(token=token,replacement=replacement,replacementPath=saved_path,copies=originals.get(item['number'],[]))
        if op in ('openOriginal','openCompletedFile'):
            opened.append(data)
            return dict(note='Opening requested')
        if op=='finishUpgrades':
            batches.append(data)
            results = []
            for entry in data['entries']:
                item = reviews[entry['token']]
                selected = entry['automatic']+entry['remove']
                for copy in item['cleanup']:
                    if any(c['index'] in selected and c['path']==copy['path'] for c in originals[item['number']]):
                        copy['result'] = 'Removed after verified upgrade'
                item.update(manualVerified=True,state='Verified by you')
                results.append(dict(accepted=True,cleanup=item['cleanup']))
            return dict(results=results,removed=sum(len(e['automatic'])+len(e['remove']) for e in data['entries']))
        if op=='verifyCompleted':
            item = reviews[data['token']]
            accepted.append(data)
            removed = {choice['index'] for choice in data['remove']}
            cleanup = [dict(path=copy['path'],result='Removed after verified upgrade'
                            if copy['index'] in removed else 'Kept · Not selected')
                       for copy in originals.get(item['number'],[])]
            item.update(state='Verified by you',manualVerified=True,cleanup=cleanup)
            return dict(accepted=True,cleanup=cleanup)
        reply = action(data)
        if 'completed' in reply:
            reply.update(manualVerification=True,finishUpgrades=modern,completed=cards,seenCount=4)
        return reply

    def press(element):
        assert element and not element.get('error'),element
        request('/element/'+next(iter(element.values()))+'/click',{})

    def button(label):
        return js(f"""return [...root.querySelectorAll('.manualDialog button')].find(
            button=>button.textContent.startsWith({json.dumps(label)}));""")

    def removal(count):
        old_copies = 'older copy' if count==1 else 'older copies'
        expected = json.dumps(f'{count} {old_copies}')
        until(lambda:js(f"""const prompt=root.querySelector('.manualRemovalConfirmation[open]');
            return !!prompt && prompt.innerText.includes({expected}) &&
                prompt.getAttribute('aria-label')==='Confirm permanent removal' &&
                root.activeElement===prompt.querySelector('button');"""))

    def approve_removal():
        click_node('.manualRemovalConfirmation[open] .permanent')

    def toggle(selector,index=0):
        press(js(f"return root.querySelectorAll('.manualDialog .{selector} input')[{index}]"))

    def pending(count):
        until(lambda:js(f"return $('reviewUnverified').textContent.includes('({count})') && !$('reviewUnverified').disabled"))

    def card(index):
        return f'.completedRecord[data-ticket="{cards[index]["ticket"]}"]'

    with patch.object(queue,'action',manual):
        visit('https://example.org/manual','manual',card=False)
        layout('float',431)
        click('done')
        pending(4)
        js("""window.prompts=[];window.confirm=message=>{window.prompts.push(message);return false;}""")
        click_node(card(0)+' .queueMore summary')
        click_node(card(0)+' .completeUpgrade')
        until(lambda:js("return !!root.querySelector('.manualDialog .manualIdentity')"))
        assert js("""return root.querySelector('.manualVideo input').checked &&
            !root.querySelector('.manualCopy input').checked""")
        press(button('Cancel'))
        until(lambda:js("return !root.querySelector('.manualDialog')"))
        assert not accepted

        click('reviewUnverified')
        until(lambda:js("return root.querySelectorAll('.manualVideo input').length===4"))
        body = js("return root.querySelector('.manualDialog').innerText")
        assert all(value in body for value in (*differences,warning,'1920×1080','1280×720','67.000 s',
            '63.000 s','video h264','Clip 1.mp4','Original.mp4','Protected · Original changed since selection')),body
        assert js("""return root.querySelectorAll('.manualCopy input').length===3 &&
            !root.querySelector('.manualDialog input:checked')""")
        press(button('Open file'))
        until(lambda:len(opened)==1)
        press(button('Open original'))
        until(lambda:len(opened)==2)
        token = next(key for key in reversed(reviews) if reviews[key] is cards[0])
        assert opened==[dict(op='openCompletedFile',ticket=cards[0]['ticket']),
                        dict(op='openOriginal',token=token,index=2)]
        press(button('Select all'))
        assert js("return root.querySelectorAll('.manualVideo input:checked').length===4")
        toggle('manualCopy',2)
        assert js("""return root.querySelector('.manualDialog footer button:last-child').disabled &&
            root.querySelector('.manualDialog footer').textContent.includes('also a selected replacement')""")
        toggle('manualVideo',3)
        assert js("return !root.querySelector('.manualDialog footer button:last-child').disabled")
        toggle('manualVideo',2)
        assert js("return root.querySelectorAll('.manualCopy input')[2].disabled")
        toggle('manualCopy')
        assert js("return root.querySelector('.manualDialog footer button:last-child').disabled")
        toggle('manualIdentity')
        assert js("return root.querySelector('.manualDialog footer button:last-child').disabled")
        toggle('manualOverride')
        toggle('manualIdentity')
        assert js("return root.querySelector('.manualDialog footer button:last-child').disabled")
        toggle('manualIdentity')
        toggle('manualCopy',1)
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('2 permanent removals')")
        toggle('manualCopy',1)
        capture('manual-review','.manualDialog')
        press(button('Complete selected upgrades'))
        removal(1)
        assert not accepted
        click_node('.manualRemovalConfirmation[open] button:first-child')
        until(lambda:js("return !root.querySelector('.manualRemovalConfirmation[open]')"))
        assert not accepted
        press(button('Complete selected upgrades'))
        removal(1)
        approve_removal()
        pending(2)
        assert len(accepted)==2 and [reviews[data['token']] for data in accepted]==cards[:2]
        assert accepted[0]==dict(op='verifyCompleted',approved=True,token=token,remove=[
            dict(index=2,identity=True,confirmed=True,differences=differences)])
        assert accepted[1]['remove']==[]
        assert js("""const row=root.querySelector('.completedRecord');
            return row.innerText.includes('Verified by you') && !row.querySelector('.markVerified') &&
                row.querySelector('.queueTechnical').textContent.includes('Original warning · Audio ended early') &&
                row.querySelector('.completedUpgradeResults').innerText.includes('1 removed · 2 kept');""")

        click('reviewUnverified')
        until(lambda:js("return root.querySelectorAll('.manualVideo input').length===2"))
        toggle('manualVideo')
        toggle('manualCopy')
        assert js("return root.querySelector('.manualCopy input').checked")
        press(button('Verify selected'))
        pending(1)
        click_node(card(3)+' .queueMore summary')
        click_node(card(3)+' .markVerified')
        until(lambda:js("return $('reviewUnverified').hidden && $('unverifiedNotice').hidden"))
        assert [reviews[data['token']] for data in accepted]==cards
        assert all(data['approved'] is True and data['remove']==[] for data in accepted[1:])
        assert js("return !prompts.length && !root.querySelector('.unverifiedWarning')")
        modern = True
        for item in cards:
            item.pop('manualVerified')
            n = item['number']
            originals[n] = [dict(copies[0],automatic=True,path=f'/Archive/Old{n}.mp4')]
            item['cleanup'] = [dict(path=originals[n][0]['path'],result='Kept · Awaiting manual review')]
        pending(4)
        until(lambda:js("return !$('finishUpgrades').hidden"))
        for width in (431,332,560):
            layout_panel(js,width,460)
            geometry = js("""const panel=root.querySelector('section'),queue=$('queue'),jobs=$('jobs');
                $('historyControls').open=$('queueMaintenance').open=true;
                const buttons=[$('reviewUnverified'),$('finishUpgrades'),$('openFolder')];
                const before=buttons.map(b=>b.getBoundingClientRect().top);
                for(const node of [jobs,queue,panel]) node.scrollTop=node.scrollHeight;
                const frame=panel.getBoundingClientRect();
                return {height:frame.height,scroll:jobs.scrollTop,top:queue.scrollTop,outer:panel.scrollTop,
                    overflow:jobs.scrollWidth-jobs.clientWidth,visible:buttons.every((button,i)=>{
                        const rect=button.getBoundingClientRect();
                        return rect.width>0 && rect.top===before[i] && rect.top>=frame.top &&
                            rect.bottom<=frame.bottom && root.elementFromPoint(rect.x+6,rect.y+6)===button;
                    })}""")
            assert geometry['height']==460 and geometry['scroll']>0 and geometry['visible'] and \
                geometry['overflow']<=1 and not geometry['top'] and not geometry['outer'],(width,geometry)
            js("$('jobs').scrollTop=0")
        js("$('historyControls').open=$('queueMaintenance').open=false")
        layout('float',431)
        click('reviewUnverified')
        until(lambda:js("return root.querySelectorAll('.manualVideo input').length===4"))
        press(button('Select all'))
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('4 permanent removals')")
        press(button('Verify selected'))
        until(lambda:len(batches)==1 and js("return $('finishUpgrades').hidden && $('reviewUnverified').hidden"))
        assert [e['automatic'] for e in batches[0]['entries']]==[[2]]*4
        assert js("return !prompts.length && !root.querySelector('.manualRemovalConfirmation')")
        for item in cards:
            originals[item['number']][0]['automatic'] = False
            item['cleanup'][0]['result'] = 'Kept · Awaiting manual review'
        until(lambda:js("return !$('finishUpgrades').hidden"))
        click('finishUpgrades')
        until(lambda:js("return root.querySelectorAll('.manualCopy input:checked').length===4"))
        assert all(d in js("return root.querySelector('.manualDialog').innerText") for d in differences)
        toggle('manualCopy',1)
        press(button('Finish upgrades'))
        removal(3)
        assert len(batches)==1
        approve_removal()
        until(lambda:len(batches)==2)
        assert [e['remove'] for e in batches[1]['entries']]==[[2],[],[2],[2]]
        assert js("return !prompts.length")
        print('PASS · Firefox automatic cleanup and single approval with excluded legacy copy')

        # Two unfinished upgrades, a warning without an upgrade and an explicit keep.
        for i in (0,2):
            cards[i].pop('manualVerified')
            cards[i]['state']='Unverified'
        cards[0]['cleanup'][0]['result']='Kept · Awaiting manual review'
        originals[2][0]['automatic']=True
        cards[2]['cleanup']=[]
        originals[3]=[]
        cards[3].update(upgradePending=False)
        cards[3]['cleanup'][0]['result']='Kept · Removal disabled'

        def counts():
            return js("return [...$('completedFilter').options].map(o=>o.textContent)")

        def show(value,numbers):
            js(f"""$('completedFilter').value={json.dumps(value)};
                $('completedFilter').dispatchEvent(new Event('change'))""")
            assert js("return [...root.querySelectorAll('.completedRecord')].map(r=>r.dataset.ticket)")==[
                f'{number:016x}' for number in numbers]

        until(lambda:counts()==['All (4)','Unverified (2)','Unfinished upgrades (2)',
                               'Upgrade results (3)','Needs attention (3)'])
        show('attention',[1,2,3])
        show('results',[1,2,4])
        assert js("return $('reviewUnverified').innerText==='Review unverified (1)'")
        click('reviewUnverified')
        until(lambda:js("return !root.querySelector('.manualDialog button').disabled"))
        assert js("return root.querySelectorAll('.manualVideo').length===1")
        press(button('Cancel'))
        show('unverified',[1,3])
        assert js("return $('finishUpgrades').innerText==='Finish upgrades (1)'")
        click('finishUpgrades')
        until(lambda:js("return !!root.querySelector('.manualCopy')"))
        assert js("""return root.querySelectorAll('.manualVideo').length===1 &&
            !root.querySelector('.manualVideo input').checked && root.querySelector('.manualCopy input').disabled &&
            root.querySelector('.manualDialog footer button:last-child').disabled""")
        press(button('Cancel'))
        click_node(card(0)+' .queueMore summary')
        click_node(card(0)+' .completeUpgrade')
        until(lambda:js("return !!root.querySelector('.manualVideo')"))
        assert js("return !root.querySelector('.manualVideo input').checked")
        press(button('Cancel'))

        show('unfinished',[1,2])
        click('finishUpgrades')
        until(lambda:js("return root.querySelectorAll('.manualVideo').length===2"))
        assert js("""return [...root.querySelectorAll('.manualVideo input')].map(input=>input.checked)""")==[False,True]
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('0 to verify · 1 permanent removal')")
        toggle('manualVideo')
        press(button('Open file'))
        until(lambda:len(opened)==3)
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('1 to verify · 2 permanent removals')")
        toggle('manualCopy',1)
        press(button('Finish upgrades'))
        removal(1)
        assert len(batches)==2
        click_node('.manualRemovalConfirmation[open] button:first-child')
        until(lambda:js("return !root.querySelector('.manualRemovalConfirmation[open]')"))
        press(button('Finish upgrades'))
        removal(1)
        approve_removal()
        until(lambda:len(batches)==3 and counts()[2]=='Unfinished upgrades (1)')
        assert [(reviews[e['token']]['number'],e['automatic'],e['remove']) for e in batches[2]['entries']]==[
            (1,[],[2]),(2,[],[])]
        assert counts()==['All (4)','Unverified (1)','Unfinished upgrades (1)',
                          'Upgrade results (3)','Needs attention (2)']
        # The final race must require a new decision, not automatic cleanup.
        originals[2][0]['automatic']=False
        show('unfinished',[2])
        click('finishUpgrades')
        until(lambda:js("return !!root.querySelector('.manualVideo input:checked')"))
        press(button('Finish upgrades'))
        removal(1)
        cards[1]['upgradePending']=False
        until(lambda:counts()[2]=='Unfinished upgrades (0)')
        approve_removal()
        until(lambda:js("return root.querySelector('.manualDialog footer').innerText.includes('Completed changed')"))
        assert len(batches)==3 and js("return root.querySelector('.manualDialog footer').innerText.includes('Completed changed')")
        press(button('Cancel'))
        cards[1]['upgradePending']=True
        until(lambda:counts()[2]=='Unfinished upgrades (1)')
        assert js("""$('queueMaintenance').open=true;
            return $('forget').disabled && !$('historyScope').hidden && $('clear').textContent==='Clear visible (1)'""")
        click('clear')
        until(lambda:counts()[2]=='Unfinished upgrades (0)')
        assert cleared==[[f'{2:016x}']]
        assert js("return $('clear').disabled && $('entries').innerText.includes('No matching')")
        show('all',[1,3,4])
        assert js("return !$('forget').disabled && $('historyScope').hidden && $('clear').textContent==='Clear completed'")
        print('PASS · Fixed Completed tools, mixed upgrades, live filters, scoped review and clearing')
        print('PASS · Firefox manual verification, protected and excluded copies, explicit overrides and permanent count')

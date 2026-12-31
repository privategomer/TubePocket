"""Capture the primary panels using an isolated, synthetic library."""
import hashlib
import json
from urllib.parse import quote
from unittest.mock import patch

import pocket


ARTIST = 'Pink Floyd'
ALBUM = 'The Dark Side of the Moon'
FOLDER = '/Downloads/Pink Floyd'
MIB = 1024 * 1024
REVIEW_WIDTHS = (332,431,560,740)


def start_independent_review(js,click,until):
    def can_discard():
        return js("return !$('savedReviewDraft').hidden && !$('discardReviewDraft').hidden && !$('discardReviewDraft').disabled")
    until(lambda:js("return !$('pasteGroup').disabled") or can_discard())
    if can_discard():
        js("const confirm=window.confirm;window.confirm=()=>{window.confirm=confirm;return true}")
        click('discardReviewDraft')
        until(lambda:js("return $('savedReviewDraft').hidden && !$('pasteGroup').disabled"))


def layout_panel(js,width,height,dock='float'):
    js(f"""const key='panelPixels',value={{dock:{json.dumps(dock)},floating:{width},pinned:{width},
            height:{height},x:20,y:20}};
        GM_setValue(key,value);
        dispatchEvent(new StorageEvent('storage',{{key,newValue:JSON.stringify(value)}}));""")
    assert js("""const panel=root.querySelector('section');
        return [Math.round(panel.getBoundingClientRect().width),panel.classList.contains('pinned')]""")==[
            width,dock!='float']


def check_dialog_layout(js,selector,expected_width,overflow=False):
    sizes=js(f"""const dialog=root.querySelector({json.dumps(selector)}),body=dialog.querySelector('.dialogBody'),
        footer=dialog.querySelector('.dialogFooter'),header=dialog.querySelector('.dialogHeader');
        body.scrollTop=0;
        const before=footer.getBoundingClientRect();
        body.scrollTop=body.scrollHeight;
        const after=footer.getBoundingClientRect(),bounds=dialog.getBoundingClientRect();
        return {{scroll:body.scrollTop,overflow:body.scrollWidth-body.clientWidth,
          width:Math.round(bounds.width),bodyHeight:body.clientHeight,headerTop:header.getBoundingClientRect().top,
          footerTop:after.top,footerBottom:after.bottom,unchanged:before.top===after.top,
          viewport:innerHeight,controls:[...footer.querySelectorAll('button:not([hidden])')].every(button=>{{
            const rect=button.getBoundingClientRect();
            return rect.top>=after.top && rect.bottom<=after.bottom && rect.width>0;
          }})}}""")
    assert sizes['overflow']<=1 and sizes['width']==min(expected_width-24,460),sizes
    assert sizes['bodyHeight']>0 and sizes['controls'] and sizes['unchanged'],sizes
    assert 0<=sizes['headerTop']<sizes['footerTop']<sizes['footerBottom']<=sizes['viewport'],sizes
    if overflow:
        assert sizes['scroll']>0,sizes


# Full deuteranopia matrix for linear sRGB (Machado et al.).
DEUTERANOPIA = ((.367322, .860646, -.227968),
                (.280085, .672501, .047413),
                (-.011820, .042940, .968881))
LUMINANCE = (.2126, .7152, .0722)


def contrast(rgb_a, rgb_b, simulation):
    def luminance(rgb):
        encoded = [value / 255 for value in rgb]
        linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
                  for value in encoded]
        if simulation == 'deuteranopia':
            linear = [min(1, max(0, sum(a * b for a, b in zip(row, linear)))) for row in DEUTERANOPIA]
        # A luminance-preserving grayscale transform retains this same value.
        return sum(a * b for a, b in zip(LUMINANCE, linear))
    low, high = sorted(luminance(rgb) for rgb in (rgb_a, rgb_b))
    return (high + .05) / (low + .05)


def check_action_accessibility(js, click, click_node, layout, request):
    results = []
    artwork = ('professional', 'oohlala', 'lololol')
    previous = js("return root.querySelector('[data-art][aria-pressed=true]').dataset.art")
    try:
        for theme in artwork:
            click('settings')
            click_node(f'[data-art="{theme}"]')
            for width in (332, 431, 560):
                layout(width, 460)
                click('videos')
                trigger=js("const button=$('reviewActionButton');button.focus();return button")
                request('/element/'+next(iter(trigger.values()))+'/value',dict(text='\ue007'))
                request('/actions',dict(actions=[dict(type='key',id='review-keyboard',actions=[
                    dict(type='keyDown',value='\ue004'),dict(type='keyUp',value='\ue004')])]))
                review = js("""const menu=$('reviewActions'),bounds=menu.getBoundingClientRect();
                    const disabled=$('skipMatches'),available=$('dismissQueued');
                    const keyboardVisible=root.activeElement?.matches(':focus-visible') &&
                        menu.contains(root.activeElement);
                    available.focus({focusVisible:true});
                    return {keyboardVisible, entries:[disabled,available].map(button=>[
                        getComputedStyle(button).color, getComputedStyle(button).backgroundColor,
                        getComputedStyle(button).borderColor, getComputedStyle(button.parentElement.closest('[popover]')).backgroundColor,
                        getComputedStyle(button).outlineColor]),
                        help:getComputedStyle($('skipMatchesHelp').querySelector('strong')).color,
                        visible:bounds.width>0 && bounds.left>=0 && bounds.right<=innerWidth &&
                            bounds.top>=0 && bounds.bottom<=innerHeight,
                        available:!available.disabled, unavailable:disabled.disabled &&
                            $('skipMatchesHelp').innerText.startsWith('Unavailable'),
                        outline:parseFloat(getComputedStyle(available).outlineWidth)>0 &&
                            getComputedStyle(available).outlineStyle!=='none'};
                """)
                assert all(review[key] for key in ('visible','unavailable','available','outline','keyboardVisible')),(theme,width,review)
                click('done')
                click_node('#entries .queueMore > summary')
                completed = js("""const row=$('entries').firstElementChild;
                    const erase=row.querySelector('.deleteSaved'),feedback=erase.nextElementSibling;
                    const card=getComputedStyle(row).backgroundColor;
                    return {entries:[[getComputedStyle(erase).color,getComputedStyle(erase).backgroundColor,
                        getComputedStyle(erase).borderColor,card,getComputedStyle(erase).outlineColor]],
                        help:getComputedStyle(feedback.querySelector('strong')).color,
                        warning:feedback.innerText.includes('⚠ Permanent deletion'),
                        visible:erase.getBoundingClientRect().width>0 && row.scrollWidth<=row.clientWidth+1};
                """)
                assert completed['warning'] and completed['visible'],(theme,width,completed)
                click_node('#entries .queueMore > summary')
                for simulation in ('standard', 'grayscale', 'deuteranopia'):
                    values = []
                    for state in (review, completed):
                        for colors in state['entries']:
                            foreground, background, edge, surface, focus = [
                                tuple(map(int, value.strip('rgb()').split(','))) for value in colors]
                            help_color = tuple(map(int, state['help'].strip('rgb()').split(',')))
                            text = min(contrast(foreground,background,simulation),contrast(help_color,surface,simulation))
                            boundary = min(contrast(edge,surface,simulation),contrast(focus,surface,simulation))
                            assert text>=4.5 and boundary>=3,(theme,width,simulation,text,boundary)
                            values.append((text,boundary))
                    results.append((min(t for t,_ in values),min(b for _,b in values)))
    finally:
        click('settings')
        click_node(f'[data-art="{previous}"]')
        click('videos')
    print(f'PASS · Actions at 3 themes × 3 widths × 3 vision modes, minimum '
          f'{min(t for t,_ in results):.2f}:1 text and {min(b for _,b in results):.2f}:1 boundaries and focus')


def check_views(js,click,clickNode,web,net,request,url,tmp,capture,until):
    previous=web.queue
    area=tmp/'demo-views'
    library=area/'Downloads'
    (library/ARTIST).mkdir(parents=True)
    queue=pocket.Queue(library)
    status=queue.action(dict(op='settings',rights=True,dock='float',minimum=720,
                             pattern='{author||site} - {title} [{quality}]'))
    queue.action(dict(op='settings',routeVersion=status['routeVersion'],
                      tagRoutes=[dict(tag=ARTIST,folder=ARTIST)]))
    action=queue.action
    pages={f'https://example.org/watch/{title.lower()}':(title,qualities)
           for title,qualities in (('Time',(1080,720)),('Money',(720,)))}
    titles=[('Time',1080,120,72,7),('Money',720,80,32,5)]
    jobs=[]
    completed=[]
    for number,(title,height,total,received,speed) in enumerate(titles,1):
        common=dict(id=f'demo{title}',number=number,title=title,height=height,destination=FOLDER,idle=0)
        jobs.append(dict(common,ticket=f'{number:016x}',state='Downloading',total=total*MIB,
                         received=received*MIB,bps=speed*MIB,pausable=True))
        completed.append(dict(common,ticket=f'{number+10:016x}',state='Saved · tags embedded',
                              filename=f'{ARTIST} - {title} [{height}p].mp4',
                              received=total*MIB,bps=speed*MIB,elapsedMs=total*1000//speed,
                              hasMetadata=True))

    jobs[0].update(initialHeight=1080,listedHeights=[720,1080],fixedQuality=False,
                   recovery='Link refreshed · 1080p selected',sourceChecks=['Previous link expired · HTTP 410'],
                   destination='/Downloads/'+'collection-'*15+'last')
    completed[0].update(canOpenFolder=True,canOpenFile=True,canDelete=True,cleanup=[
        dict(path='/Downloads/Archive/Original copy A [720p].mp4',result='Removed after verified upgrade'),
        dict(path='/Downloads/Archive/Original copy B [480p].mp4',result='Kept · Audio track metadata differs')])
    completed[1].update(state='Unverified',unverifiedReason='Audio ended early',
                        measuredWidth=1280,measuredHeight=720)
    opened=[]
    recovered=[]

    def public_page(client,page,*args,**kwargs):
        title,qualities=pages[page]
        metadata={'@type':'VideoObject','url':page,'name':title,'author':ARTIST,
                  'uploader':'Music archive','keywords':[ARTIST,ALBUM,'Progressive rock']}
        files=[dict(videoUrl=f'https://media.example.org/{title.lower()}-{quality}p.mp4',quality=quality)
               for quality in qualities]
        return (f'<link rel="canonical" href="{page}">'
                '<script type="application/ld+json">'+json.dumps(metadata)+'</script>'
                '<script>var playerConfig='+json.dumps(dict(mediaDefinitions=files))+'</script>')

    def public_paths(value):
        if isinstance(value,str):
            return value.replace(str(library),'/Downloads')
        if isinstance(value,list):
            return [public_paths(item) for item in value]
        if isinstance(value,dict):
            return {key:public_paths(item) for key,item in value.items()}
        return value

    def demo_action(data):
        if data['op'] in ('openCompletedFile','openCompletedFolder'):
            opened.append(data)
            target='file' if data['op']=='openCompletedFile' else 'folder'
            return dict(note=f'Requested opening the saved {target}.')
        reply=public_paths(action(data))
        if data['op']=='discover':
            size=120*MIB if reply['title']=='Time' else 80*MIB
            for file in reply['files']:
                file['sizeBytes']=size
        if 'destination' in reply and 'settings' in reply:
            reply.update(jobs=jobs,completed=completed,events=[])
            reply['destination']['source']='Downloads'
            reply.update(pending=recovered,pendingTitles={item['id']:f"Fixture {item['id']}" for item in recovered})
            reply['settings']['maxReview']=5
        return reply

    def animation_frames():
        request('/execute/async',dict(script='const done=arguments[0];'
                'requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)));',args=[]))

    def layout(width,height):
        layout_panel(js,width,height)
        animation_frames()

    web.queue=queue
    queue.action=demo_action
    rect=request('/window/rect',method='GET')
    prior_layout=None
    try:
        request('/window/rect',dict(width=1140,height=1350))
        with patch.object(pocket.discovery,'read',side_effect=public_page):
            landing=quote('https://example.org/showcase',safe='')
            request('/url',{'url':url+'/web/provider-demo-views#'+landing})
            until(lambda:js("return typeof window.openPocket==='function'"))
            prior_layout=js("return GM_getValue('panelPixels',null)")
            js('window.openPocket()')
            until(lambda:js("return root && $('rights').checked && !$('pasteGroup').disabled"))
            js(f'window.prompt=()=>{json.dumps(chr(10).join(pages))};')
            js(f'window.holdPage={json.dumps(list(pages)[1])}')
            click('pasteGroup')
            until(lambda:js("return !!window.finishPage && $('results').querySelectorAll('article').length===1"))
            click('scan')
            until(lambda:js("return !$('stoppedReview').hidden && !$('save').disabled"))
            js("""window.holdPage=null;window.finishPage();
                window.keptCard=$('results').querySelector('article');keptCard.querySelector('.preview').open=true""")
            for width in (332,431,560):
                layout(width,850)
                assert js("""const box=$('stoppedReview');
                    return box.scrollWidth<=box.clientWidth+1 && $('reviewRemaining').innerText.includes('1 of 2 reviewed') &&
                      $('reviewFilterButton').innerText.includes('All (1)') && !$('resumeReview').disabled""")
                capture(f'demo-stopped-{width}')
            click('startOver')
            for dock in ('float','right'):
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,460,dock)
                    check_dialog_layout(js,'.restartReview[open]',width)
            assert js("return root.activeElement===root.querySelector('.restartReview .dialogFooter button:first-child')")
            clickNode('.restartReview button:first-child')
            click('resumeReview')
            until(lambda:js("return !$('save').disabled && $('save').textContent.includes('2') && "
                            "$('results').querySelectorAll('article:not([hidden])').length===2"))
            assert js("return keptCard.isConnected && keptCard.querySelector('.preview').open && $('stoppedReview').hidden")
            request('/window/rect',dict(width=1140,height=570))
            click('filterCurrent')
            for dock in ('float','right'):
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,460,dock)
                    controls=js("""const panel=root.querySelector('section'), frame=panel.getBoundingClientRect();
                        return {selected:$('count').textContent,warning:$('exceptionSummary').textContent,
                            bulkDisabled:$('all').disabled,
                            bounds:[$('count'),$('exceptionSummary'),$('showSelected'),$('save')].map(node=>{
                                const r=node.getBoundingClientRect();
                                return [r.width,r.top-frame.top,frame.bottom-r.bottom];
                            })}""")
                    assert controls['selected']=='2 selected' and '2 selected videos are hidden' in controls['warning'] and \
                        controls['bulkDisabled'] and all(w>0 and top>=0 and bottom>=0 for w,top,bottom in controls['bounds']), \
                        (width,dock,controls)
                    click('showSelected')
                    assert js("""const box=$('videoList').getBoundingClientRect();
                        const cards=[...$('results').querySelectorAll('article:not([hidden])')];
                        return cards.length===2 && cards[0].getBoundingClientRect().top<box.bottom &&
                            $('exceptionSummary').hidden"""),(width,dock)
                    click('filterCurrent')
            click('filterAll')
            click('settings')
            click('expandSettings')
            for dock in ('float','right'):
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,460,dock)
                    geometry=js("""const list=$('preferences'), fixed=$('settingsStatus');
                        const top=fixed.getBoundingClientRect().top;
                        list.scrollTop=list.scrollHeight;
                        const folds=[...$('settingsGroups').children];
                        return {open:$('connection').open && folds.every(fold=>fold.hidden || fold.open),height:list.clientHeight,
                            scroll:list.scrollTop,overflow:list.scrollWidth-list.clientWidth,
                            pinned:top===fixed.getBoundingClientRect().top}""")
                    assert geometry['open'] and geometry['height']>0 and geometry['scroll']>0 and \
                        geometry['overflow']<=1 and geometry['pinned'],(width,dock,geometry)
            click('expandSettings')
            click('videos')
            request('/window/rect',dict(width=1140,height=1350))
            js("$('version').style.visibility='hidden';for(const box of $('results').querySelectorAll('.preview')) box.open=true")
            for view,nav,height,expected in (
                ('review','videos',1125,('Time','Money','Download')),
                ('progress','work',560,('Time','Money','60.0%','40.0%')),
                ('saved','done',565,('Time [1080p].mp4','Money [720p].mp4','Open download folder')),
                ('settings','settings',786,('Video quality & review','Tabs & appearance','Privacy & diagnostics')),
            ):
                if view!='review':
                    click(nav)
                for width in (332,431,560):
                    layout(width,height)
                    text=js("return root.querySelector('section').innerText")
                    assert all(value in text for value in expected),(view,width,text)
                    assert str(tmp) not in text and '/home/' not in text,(view,width,text)
                    capture(f'demo-{view}-{width}')
                    if view in ('progress','saved') and width==431:
                        capture(f'demo-{view}-entries','#entries')
                    if view=='progress':
                        assert js("""const row=$('entries').firstElementChild;
                            return !row.querySelector('.transferDetails').open &&
                              row.innerText.includes('#1 · 1080p · Downloading') &&
                              !row.innerText.includes('Save to') && !row.innerText.includes('Link refreshed') &&
                              ['Pause','Cancel','ETA','MiB/s'].every(s=>row.innerText.includes(s)) &&
                              !$('entries').lastElementChild.querySelector('.queueTechnical')""")
                        clickNode('#entries .transferDetails > summary')
                        assert js("""const row=$('entries').firstElementChild;
                            return row.innerText.includes('Link refreshed') && row.innerText.includes('last') &&
                              row.innerText.includes('Diagnostics') && !row.innerText.includes('HTTP 410') &&
                              $('jobs').scrollWidth <= $('jobs').clientWidth+1""")
                        clickNode('#entries .queueTechnical > summary')
                        js("""window.focusedQueueButton=$('entries').firstElementChild.querySelector('.hold');
                            focusedQueueButton.focus()""")
                        jobs[0]['received']=73*MIB
                        until(lambda:js("return $('entries').firstElementChild.innerText.includes('60.8%')"))
                        focus=js("""const row=$('entries').firstElementChild,active=root.activeElement;
                            return {same:active===focusedQueueButton,
                              action:active?.dataset.queueFocus,ticket:active?.closest('[data-ticket]')?.dataset.ticket,
                              open:!!row.querySelector('.transferDetails[open] .queueTechnical[open]'),
                              technical:row.innerText.includes('HTTP 410') && row.innerText.includes('Listed qualities'),
                              overflow:row.scrollWidth-row.clientWidth}""")
                        assert focus==dict(same=True,action='hold',ticket=jobs[0]['ticket'],open=True,technical=True,overflow=0),(width,focus)
                        capture(f'demo-diagnostics-{width}')
                        clickNode('#entries .transferDetails > summary')
                        jobs[0]['received']=72*MIB
                        until(lambda:js("return $('entries').firstElementChild.innerText.includes('60.0%')"))
                        assert js("""return !!$('entries').querySelector('.transferDetails:not([open]) .queueTechnical[open]')""")
                        # Restore both initial states before the next width.
                        clickNode('#entries .transferDetails > summary')
                        clickNode('#entries .queueTechnical > summary')
                        clickNode('#entries .transferDetails > summary')
                    if view=='saved':
                        assert js("""const {firstElementChild: first,lastElementChild: last}=$('entries');
                            return first.querySelector('.completedUpgradeResults summary').textContent.includes('1 removed · 1 kept') &&
                                !last.querySelector('.completedUpgradeResults') &&
                                last.querySelector('.openCompletedFile').disabled && last.querySelector('.openCompletedFolder').disabled &&
                                last.querySelector('.unverifiedWarning').textContent.includes('Audio ended early') &&
                                !last.querySelector('.queueTechnical').textContent.includes('Verified file')""")
                        def header_geometry():
                            return js("""const row=$('entries').firstElementChild;
                                return ['.queueTitle','.queueMore > summary'].map(selector=>{
                                    const box=row.querySelector(selector).getBoundingClientRect();
                                    return [box.left,box.width];
                                })""")
                        before=header_geometry()
                        clickNode('#entries .queueMore > summary')
                        assert header_geometry()==before,(width,before,header_geometry())
                        assert js("""const row=$('entries').firstElementChild, actions=row.querySelector('.queueActions');
                            const header=row.querySelector('.queueTitle');
                            return actions.getBoundingClientRect().width===header.getBoundingClientRect().width &&
                                actions.getBoundingClientRect().top>=header.getBoundingClientRect().bottom""")
                        assert js("""return [...$('entries').firstElementChild.querySelectorAll('button')].map(b=>b.textContent)""")==[
                            'Open file','Open folder','Remove from list','Delete from disk…']
                        js("""const list=$('jobs'),row=$('entries').firstElementChild;
                            row.querySelector('.openCompletedFile').focus({preventScroll:true});
                            list.scrollTop=25;
                            window.savedScroll=list.scrollTop""")
                        completed[0]['state']='Saved · fixture updated'
                        until(lambda:js("return $('entries').firstElementChild.innerText.includes('fixture updated')"))
                        assert js("""const row=$('entries').firstElementChild;
                            return row.querySelector('.queueMore').open &&
                                root.activeElement===row.querySelector('.openCompletedFile') &&
                                $('jobs').scrollTop===window.savedScroll""")
                        completed[0]['state']='Saved · tags embedded'
                        clickNode('#entries .openCompletedFile')
                        until(lambda:bool(opened))
                        assert opened.pop()==dict(op='openCompletedFile',ticket=completed[0]['ticket'])
                        clickNode('#entries .openCompletedFolder')
                        until(lambda:bool(opened))
                        assert opened.pop()==dict(op='openCompletedFolder',ticket=completed[0]['ticket'])
                        clickNode('#entries .queueMore > summary')
            click('work')
            assert js("return !$('jobs').querySelector('.completedUpgradeResults,.cleanupResult')")
            flagged='/Downloads/TubePocket Unverified/'+'collection-'*16+'flagged.mp4'
            jobs.append(dict(id='flagged',ticket='000000000000001a',number=3,title='Unverified fixture',
                state=f'Unverified · Audio ended early · Kept at {flagged}',height=720,unverifiedPath=flagged,retry=True))
            until(lambda:js("return $('unverifiedSummary').textContent==='2 unverified files kept'"))
            click('unverifiedSummary')
            clickNode('#unverifiedTickets details:last-child > summary')
            assert js("return $('unverifiedDetails').open && $('unverifiedTickets').innerText.includes('Audio ended early')")
            click('dismissUnverified')
            assert js("return $('unverifiedNotice').hidden && $('entries').lastElementChild.querySelector('.unverifiedWarning')")
            recovered.extend(dict(id=f'saved-{index}',height=720) for index in range(12))
            until(lambda:js("return $('pendingSummary').textContent==='Saved queue (12)'"))
            clickNode('#pendingPage option[value="5"]')
            for dock in ('float','right'):
                for width in REVIEW_WIDTHS:
                    layout_panel(js,width,560,dock)
                    target=js("const summary=$('pendingSummary');summary.focus();return summary")
                    request('/element/'+next(iter(target.values()))+'/value',dict(text='\ue00d'))
                    count=len(recovered)+1
                    recovered.append(dict(id=f'saved-{count}',height=1080))
                    until(lambda:js(f"return $('pendingSummary').textContent==='Saved queue ({count})'"))
                    folded=js("""const fold=$('pendingLine'), summary=$('pendingSummary');
                        return {open:fold.open,focused:root.activeElement?.id,
                            overflow:fold.scrollWidth-fold.clientWidth,visible:fold.innerText.includes('Forget list')}""")
                    assert folded==dict(open=False,focused='pendingSummary',overflow=0,visible=False),folded
                    assert js(f'''const record=$('entries').querySelector('[data-ticket="000000000000001a"]');
                        return !record.innerText.includes({json.dumps(flagged)}) &&
                            record.querySelector('.unverifiedWarning').textContent.includes({json.dumps(flagged)}) &&
                            $('unverifiedNotice').hidden &&
                            record.scrollWidth<=record.clientWidth+1 && $('jobs').scrollWidth<=$('jobs').clientWidth+1;''')
                    click('pendingSummary')
                    assert js("""return $('pendingLine').open && $('pendingPage').value==='5' &&
                        $('pendingItems').firstElementChild.textContent.startsWith('6. ') &&
                        $('pendingItems').scrollWidth<=$('pendingItems').clientWidth+1""")
            recovered.clear()
            second=jobs[1]
            js("""$('entries').children[1].querySelector('.hold').focus()""")
            jobs.remove(second)
            until(lambda:js(f"return !$('entries').querySelector('[data-ticket=\"{second['ticket']}\"]')"))
            assert js("return root.activeElement===$('work')")
            jobs.insert(1,second)
            click('videos')
            layout(431,1125)
            for job,address,state in zip(jobs,pages,('Queued','Paused')):
                suffix=hashlib.sha256((address+'\n').encode()).hexdigest()[:61]
                job.update(id='web'+suffix,state=state)
            click('filterCurrent')
            until(lambda:js("return $('dismissQueued').textContent==='Already queued (2)'"))
            click('reviewActionButton')
            actions=js("""return [...$('reviewActions').children].map(group=>group.firstElementChild.textContent)""")
            assert actions==['Quality & duplicates','Selection','Dismiss','Editing'],actions
            assert js("""return $('skipMatches').disabled && $('skipMatchesHelp').checkVisibility() &&
                $('dismissQueued').checkVisibility() && !$('dismissQueued').disabled &&
                $('results').querySelectorAll('article:not([hidden])').length===0""")
            click('reviewActionButton')
            check_action_accessibility(js,click,clickNode,layout,request)
            click('reviewActionButton')
            clickNode('#dismissQueued')
            assert js("""return !$('results').children.length && $('dismissalStatus').textContent==='Dismissed 2 videos.' &&
                root.activeElement===$('undoDismissal') && $('work').textContent.includes('(3)')""")
            click('undoDismissal')
            click('filterAll')
            assert js("""return $('results').children.length===2 && $('undoDismissal').hidden &&
                $('results').querySelectorAll('.exclusion').length===2""")
            assert [job['state'] for job in jobs[:2]]==['Queued','Paused'] and not queue.waiting
            click('editReviewTags')
            clickNode('#reviewTagForm option[value="remove"]')
            js("$('reviewTagForm').querySelector('textarea').value='Progressive rock'")
            animation_frames()
            assert 'Remove exact' in js("return $('reviewTags').innerText")
            capture('demo-review-tags','#reviewTags')
            click('dismissQueued')
            assert js("return !$('results').children.length")
            click('pasteGroup')
            until(lambda:js("return $('results').children.length===2 && !$('pasteGroup').disabled"))
            assert js("return $('undoDismissal').hidden && $('dismissQueued').textContent==='Already queued (2)'")
    finally:
        web.queue=previous
        try:
            if prior_layout is not None:
                js(f"GM_setValue('panelPixels',{json.dumps(prior_layout)})")
            else:
                js("localStorage.removeItem('panelPixels')")
        finally:
            request('/window/rect',rect)
    print('PASS · hidden selections, fixed Download controls and Settings folds including Connection & permissions across four widths in floating and pinned short panels')
    print('PASS · queue focus across polls, dismiss and Undo across filters, and persistent unverified warnings')
    print('PASS · four synthetic panel views, completed upgrades, saved queue folding and restart dialog across four widths')


def check_draft_restart(js,click,click_node,web,request,url,tmp,until,restart):
    previous=web.queue
    area=tmp/'draft-restart'
    library=area/'library'
    library.mkdir(parents=True)
    prefs=area/'settings.json'
    pages={f'https://example.org/watch/fixture-{name}':f'Fixture {name}' for name in ('first','second')}
    landing=url+'/web/provider-draft-restart#'+quote('https://example.org/draft',safe='')
    reads=[]

    def page(client,address,*args,**kwargs):
        reads.append(address)
        metadata={'@type':'VideoObject','url':address,'name':pages[address],'keywords':['fixture']}
        media=dict(mediaDefinitions=[dict(videoUrl='https://media.example.org/'+address.rsplit('/',1)[1]+'.mp4',quality=720)])
        return (f'<link rel="canonical" href="{address}">'
                '<script type="application/ld+json">'+json.dumps(metadata)+'</script>'
                '<script>var playerConfig='+json.dumps(media)+'</script>')

    def open_draft_page():
        request('/url',{'url':landing})
        until(lambda:js("return typeof window.openPocket==='function'"))
        js('window.openPocket()')
        until(lambda:js("return root && $('rights')?.checked"))

    queue=web.queue=pocket.Queue(library,prefs=prefs)
    queue.action(dict(op='settings',rights=True,dock='float'))
    queue.action(dict(op='pause',paused=True))
    try:
        with patch.object(pocket.discovery,'read',side_effect=page):
            open_draft_page()
            until(lambda:js("return !$('pasteGroup').disabled"))
            js(f'window.prompt=()=>{json.dumps(chr(10).join(pages))};')
            click('pasteGroup')
            until(lambda:js("return $('results').children.length===2 && !$('save').disabled"))
            click_node('#results article:nth-child(2) .item input')
            click('editReviewTags')
            js("$('reviewTagForm').querySelector('textarea').value='saved edit'")
            click_node('#reviewTagForm .tagActions button:first-of-type')
            until(lambda:queue.draft and queue.draft['batchTags'] and
                [row['checked'] for row in queue.draft['rows']]==[True,False])
            assert (area/'review-draft.json').exists()
            assert reads==list(pages),reads

            restart()
            queue=web.queue=pocket.Queue(library,prefs=prefs)
            queue.action(dict(op='pause',paused=True))
            assert queue.draft and [row['checked'] for row in queue.draft['rows']]==[True,False]
            # The draft and saved queue overlap. Resuming must recover the
            # review without queuing anything or losing the other saved choice.
            saved_ids=[row['info']['id'] for row in queue.draft['rows']]
            queue.replace_pending(dict.fromkeys(saved_ids,720))
            open_draft_page()
            until(lambda:js("return !$('savedReviewDraft').hidden && !$('resumeReviewDraft').disabled"))
            click('work')
            until(lambda:js("return !$('pendingLine').hidden && $('pendingSummary').textContent.includes('(2)')"))
            assert js("return !$('reviewPending').disabled && $('reviewPending').textContent==='Resume review'")
            assert js("return $('pendingHelp').textContent.includes('already queued')")
            click('reviewPending')
            until(lambda:js("return $('results').children.length===2 && !$('save').disabled"))
            assert not queue.waiting and list(queue.pending)==saved_ids
            assert js("return !$('reviewPanel').hidden && $('refreshDraftSources').hidden")
            assert reads==[*pages,next(iter(pages))],reads
            click('save')
            until(lambda:len(queue.waiting)==1)
            assert list(queue.pending)==saved_ids[1:]
            assert queue.waiting[0]['title']=='Fixture first'
            assert 'saved edit' in queue.waiting[0]['info']['tags']
            until(lambda:queue.draft and [row['info']['title'] for row in queue.draft['rows']]==['Fixture second'])
            assert reads==[*pages,next(iter(pages))],reads

            # Queue the remaining source independently. Dismissing it from the
            # resumed draft must leave both queue entries and saved choices alone.
            click('videos')
            source=queue.draft['rows'][0]['info']
            row=dict(info=source,best=dict(height=720,ext='mp4',url='https://media.example.org/fixture-second.mp4'))
            queue.action(dict(op='submit',version=3,approved=True,destination=str(library),rows=[row]))
            until(lambda:js("return $('dismissQueued').textContent==='Already queued (1)'"))
            queued=[job['ticket'] for job in queue.waiting]
            saved=dict(queue.pending)
            click('dismissQueued')
            until(lambda:queue.draft and len(queue.draft['dismissed'])==1)
            assert js("return !$('results').children.length && !$('undoDismissal').hidden")
            assert [job['ticket'] for job in queue.waiting]==queued and queue.pending==saved

            restart()
            queue=web.queue=pocket.Queue(library,prefs=prefs)
            queue.action(dict(op='pause',paused=True))
            saved=dict(queue.pending)
            open_draft_page()
            until(lambda:js("return !$('savedReviewDraft').hidden && !$('resumeReviewDraft').disabled"))
            click('resumeReviewDraft')
            until(lambda:js("return !$('undoDismissal').hidden && !$('results').children.length"))
            click('undoDismissal')
            until(lambda:queue.draft and not queue.draft['dismissed'])
            assert js("return $('results').children.length===1 && $('results').textContent.includes('Fixture second')")
            assert not queue.waiting and queue.pending==saved and reads==[*pages,next(iter(pages))]
    finally:
        web.queue=previous
    print('PASS · durable queued dismissal and Undo through Firefox and helper restart')
    print('PASS · private review draft across Firefox and helper restart, selective recheck, edited tags and ordinary submission')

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
    artwork = {
        'professional': ('Video downloads, simplified.', (160,243,219)),
        'oohlala': ('is that a tube in your pocket, or …?', (255,208,213)),
        'lololol': ('I came. I saw. I queued.', (255,229,154)),
    }
    previous = js("return root.querySelector('[data-art][aria-pressed=true]').dataset.art")

    def key(value):
        request('/actions',dict(actions=[dict(type='key',id='review-keyboard',actions=[
            dict(type='keyDown',value=value),dict(type='keyUp',value=value)])]))

    def rgb(color):
        return tuple(map(int,color.removeprefix('rgb(').removesuffix(')').split(',')))

    try:
        for theme,(tagline,accent) in artwork.items():
            click('artShortcut')
            click_node(f'[data-art="{theme}"]')
            for width in (332,431,560):
                layout(width,460 if width==431 else 330)
                click('artShortcut')
                assert js(f"""const group=$('artChoices'), choices=[...group.querySelectorAll('button')];
                    return choices.length==={len(artwork)} && group.scrollWidth<=group.clientWidth &&
                        choices.every(button=>button.clientWidth>=24 && button.clientHeight>=24 &&
                            button.scrollWidth<=button.clientWidth);"""),(theme,width)
                # At short heights the tagline is intentionally collapsed with the header.
                text,fg,bg=js("""const label=$('tagline');
                    return [label.textContent,getComputedStyle(label).color,
                        getComputedStyle(label.closest('section')).backgroundColor]""")
                assert text==tagline and rgb(fg)==accent and contrast(rgb(fg),rgb(bg),'standard')>=4.5,(theme,width,text,fg,bg)
                click('videos')
                click('reviewActionButton')
                pointer=js("""const trigger=$('reviewActionButton'), popup=$('reviewActions');
                    const style=getComputedStyle(trigger);
                    return [root.activeElement===trigger,popup.matches(':popover-open'),
                        trigger.getAttribute('aria-expanded'),style.outlineStyle,parseFloat(style.outlineWidth),
                        style.color,style.backgroundColor,style.outlineColor,
                        getComputedStyle($('reviewMenus').closest('#reviewToolbar')).backgroundColor];""")
                assert pointer[:4]==[True,True,'true','solid'] and pointer[4]>=2,(theme,width,pointer)
                click('reviewActionButton')
                assert js("return $('reviewActionButton').getAttribute('aria-expanded')==='false'")
                trigger=js("const button=$('reviewActionButton');button.focus();return button")
                request('/element/'+next(iter(trigger.values()))+'/value',dict(text='\ue007'))
                key('\ue004')  # Tab
                if js("return root.activeElement===$('reviewActions')"):
                    key('\ue004')  # Firefox can focus the scrollable popover first.
                review=js("""const menu=$('reviewActions'), bounds=menu.getBoundingClientRect();
                    const disabled=$('skipMatches'), available=$('dismissQueued'), help=$('skipMatchesHelp');
                    const marker=help.querySelector('.actionUnavailable'), markerStyle=getComputedStyle(marker);
                    const bg=element=>getComputedStyle(element).backgroundColor;
                    const surface=element=>bg(element.closest('.actionGroup'));
                    const headings=[...menu.querySelectorAll('h2')];
                    return {headings:headings.map(heading=>{const style=getComputedStyle(heading);
                              return [heading.textContent,style.fontSize,style.fontWeight]}),
                        groups:[...menu.children].every(group=>group.getAttribute('role')==='group' &&
                            group.getAttribute('aria-labelledby')===group.firstElementChild.id &&
                            getComputedStyle(group).borderTopStyle==='solid' &&
                            getComputedStyle(group).paddingTop==='10px'),
                        compact:available.getBoundingClientRect().width<available.parentNode.clientWidth-20 &&
                            !!available.querySelector('.actionCount'),
                        expanded:$('reviewActionButton').getAttribute('aria-expanded')==='true',
                        targets:[...menu.querySelectorAll('button')].every(button=>{
                            const rect=button.getBoundingClientRect(); return rect.width>=24 && rect.height>=24;
                        }),
                        text:[...[disabled,available,available.querySelector('.actionCount')].map(control=>
                            [getComputedStyle(control).color,bg(control)]),
                            ...[marker,help,...headings].map(element=>[getComputedStyle(element).color,surface(element)])],
                        edges:[disabled,available,root.activeElement].map(button=>[button===root.activeElement?
                            getComputedStyle(button).outlineColor:getComputedStyle(button).borderColor,surface(button)]),
                        sizes:[disabled,available].map(button=>getComputedStyle(button).fontSize),
                        solid:[disabled,available].every(button=>getComputedStyle(button).borderStyle==='solid'),
                        focus:{id:root.activeElement?.id, keyboard:root.activeElement?.matches(':focus-visible'),
                            enabled:root.activeElement?.matches('button:enabled'), inside:menu.contains(root.activeElement),
                            outline:getComputedStyle(root.activeElement).outlineStyle,
                            outlineWidth:parseFloat(getComputedStyle(root.activeElement).outlineWidth)},
                        visible:bounds.width>0 && bounds.left>=0 && bounds.right<=innerWidth &&
                            bounds.top>=0 && bounds.bottom<=innerHeight && menu.scrollWidth<=menu.clientWidth+1,
                        available:!available.disabled,
                        unavailable:disabled.disabled && marker.textContent==='(Unavailable)' &&
                            markerStyle.fontSize==='12px' && markerStyle.fontWeight==='400' &&
                            getComputedStyle(disabled).backgroundColor!==getComputedStyle(available).backgroundColor,
                        description:disabled.getAttribute('aria-describedby')===help.id &&
                            help.previousElementSibling===disabled && help.checkVisibility() &&
                            help.innerText.includes('comparison-folder match'),
                        accent:getComputedStyle(headings[0]).color};
                """)
                assert all(review[key] for key in ('visible','unavailable','available','solid','description',
                                                   'groups','compact','expanded','targets')),(theme,width,review)
                focus=review['focus']
                assert all(focus[key] for key in ('keyboard','enabled','inside','outlineWidth')) and focus['outline']!='none',(
                    theme,width,focus)
                assert review['sizes']==['13px']*2,(theme,width,review)
                assert review['headings']==[[name,'16px','700'] for name in (
                    'Quality & duplicates','Selection','Dismiss','Editing')],(theme,width,review)
                assert rgb(review['accent'])==accent,(theme,width,review)
                key('\ue010')  # End
                assert js("""return root.activeElement===[...$('reviewActions').querySelectorAll('button:enabled')].at(-1)""")
                key('\ue011')  # Home
                assert js("""return root.activeElement===$('reviewActions').querySelector('button:enabled')""")
                key('\ue015')  # ArrowDown
                assert js("""return root.activeElement===[...$('reviewActions').querySelectorAll('button:enabled')][1]""")
                key('\ue00c')  # Escape
                assert js("""return !$('reviewActions').matches(':popover-open') &&
                    root.activeElement===$('reviewActionButton') &&
                    $('reviewActionButton').getAttribute('aria-expanded')==='false'""")
                click('reviewActionButton')
                click_node('#reviewToolbar')
                assert js("return !$('reviewActions').matches(':popover-open')")
                click('done')
                click_node('#entries .queueMore > summary')
                completed=js("""const row=$('entries').firstElementChild;
                    const erase=row.querySelector('.deleteSaved'),feedback=erase.nextElementSibling;
                    const card=getComputedStyle(row).backgroundColor;
                    const action=getComputedStyle(erase), warning=feedback.querySelector('.actionStatus');
                    return {text:[[action.color,action.backgroundColor],[getComputedStyle(warning).color,card],
                        [getComputedStyle(feedback).color,card]],
                        edges:[[action.borderColor,card]],
                        warning:feedback.dataset.actionState==='destructive' && warning.textContent==='⚠ Permanent deletion',
                        visible:erase.getBoundingClientRect().width>0 && row.scrollWidth<=row.clientWidth+1};
                """)
                assert completed['warning'] and completed['visible'],(theme,width,completed)
                click_node('#entries .queueMore > summary')
                for simulation in ('standard','grayscale','deuteranopia'):
                    text=min(contrast(rgb(fg),rgb(bg),simulation)
                             for fg,bg in review['text']+completed['text']+[pointer[5:7],[fg,bg]])
                    edge=min(contrast(rgb(fg),rgb(bg),simulation)
                             for fg,bg in review['edges']+completed['edges']+[pointer[7:9]])
                    assert text>=4.5 and edge>=3,(theme,width,simulation,text,edge)
                    results.append((text,edge))
    finally:
        click('artShortcut')
        click_node(f'[data-art="{previous}"]')
        click('videos')
    print(f'PASS · Actions heading hierarchy, descriptions and keyboard focus at {len(artwork)} themes × 3 widths × 3 vision modes, '
          f'minimum {min(t for t,_ in results):.2f}:1 text and {min(b for _,b in results):.2f}:1 boundaries and focus')


def check_download_recovery(js, layout, until, job):
    original=job.copy()
    stages=[
        ('waiting','Audio verification failed · Waiting for a download slot'),
        ('checking','Audio verification failed · Checking other 1080p sources · Attempt 1 of 2'),
        ('reuse','Reusing downloaded video · Downloading replacement audio'),
        ('downloading','Downloading another 1080p version'),
        ('retaining','No usable alternative · Keeping playable copy for review'),
    ]
    record="const row=$('entries').firstElementChild;"
    try:
        for width in (332,431,560):
            layout(width,560)
            for stage,label in stages:
                transfer=stage in ('reuse','downloading')
                state='Downloading' if transfer else 'Embedding tags' if stage=='retaining' else 'Checking alternatives'
                job.update(recoveryStage=stage,recoveryStatus=label,state=state,
                           received=10*MIB,total=20*MIB,bps=2*MIB)
                if stage=='reuse':
                    job.update(segments=12,segmentsDone=4,total=None,projectedBytes=30*MIB)
                else:
                    job.pop('projectedBytes',None)
                    job.pop('segments',None)
                    job.pop('segmentsDone',None)
                until(lambda:js(record+f"return row.querySelector('.transferDetails > summary').innerText.includes({json.dumps(label)})"))
                metrics=js(record+"""return {bar:row.querySelector('.percent')?.innerText ?? null,
                    figures:[...row.querySelectorAll('.figures span')].map(span=>span.innerText),
                    columns:[...row.querySelectorAll('.figures span')].map(span=>{
                        const r=span.getBoundingClientRect();
                        return [r.top-row.querySelector('.figures').getBoundingClientRect().top,span.scrollWidth<=span.clientWidth];
                    }),
                    barLabel:row.querySelector('.meter')?.getAttribute('aria-valuetext'),
                    description:row.querySelector('.figures')?.getAttribute('aria-label'),
                    folded:!row.querySelector('.transferDetails').open, fits:row.scrollWidth<=row.clientWidth+1};""")
                assert metrics['folded'] and metrics['fits'],(stage,width,metrics)
                if stage=='reuse':
                    assert metrics['bar']=='33.3%' and metrics['figures']==[
                        '10.0 / ~30.0 MiB','2.0 MiB/s','ETA 10s'],(stage,width,metrics)
                    assert metrics['columns']==[[0,True]]*3 and metrics['barLabel']=='33.3% of segments',metrics
                    assert '10.0 MiB received of approximately 30.0 MiB' in metrics['description'],metrics
                    assert js(record+"""const fold=row.querySelector('.transferDetails');
                        return fold.textContent.includes('HLS segments · 4 of 12') &&
                            !row.innerText.includes('HLS segments');"""),metrics
                elif transfer:
                    assert metrics['columns']==[[0,True]]*3,(width,metrics)
                    assert metrics['bar']=='50.0%' and {'2.0 MiB/s','ETA 5s'}<=set(metrics['figures']),(stage,width,metrics)
                else:
                    assert metrics['bar'] is None and not metrics['figures'],(stage,width,metrics)
        job.pop('recoveryStage')
        job.pop('recoveryStatus')
        job.update(state='Saving',received=20*MIB,total=20*MIB,bps=None,stageMs=7100)
        labels={'waiting':'Waiting to process','assembly':'Assembly','verify':'Media verification',
                'tags':'Writing tags','tagged':'Tagged-file verification','copy':'Copying to destination',
                'cleanup':'Upgrade cleanup'}
        times={}
        for i,(stage,label) in enumerate(labels.items()):
            layout((332,431,560)[i%3],560)
            job.update(stage=stage,stageTimes={**times,stage:7100})
            if stage=='copy':
                job.update(copyBytes=5*MIB,copyTotal=20*MIB)
            else:
                job.pop('copyBytes',None)
                job.pop('copyTotal',None)
            until(lambda:js(record+f"return row.innerText.includes({json.dumps(label)}) && row.innerText.includes('7s')"))
            assert js(record+"return row.scrollWidth<=row.clientWidth+1"),(stage,js(record+"return row.innerText"))
            if stage=='copy':
                assert js(record+"return row.innerText.includes('25%') || row.innerText.includes('25.0%')"),js(record+"return row.innerText")
                job['copyBytes']=10*MIB
                until(lambda:js(record+"return row.innerText.includes('50%') || row.innerText.includes('50.0%')"))
            times[stage]=1000*(i+1)
        breakdown=js(record+"return row.querySelector('.queueTechnical').textContent")
        assert all(label in breakdown for label in labels.values()),breakdown
        assert all(f'{seconds}s' in breakdown for seconds in range(1,8)),breakdown
        print('PASS · Queue processing stages, elapsed time, detailed timings and live destination copy progress')
    finally:
        job.clear()
        job.update(original)
    until(lambda:js(record+"return row.querySelector('.transferDetails > summary').innerText==='#1 · 1080p · Downloading'"))
    print('PASS · Five recovery stages at 332, 431 and 560 px with stale progress hidden and live progress restored')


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
        common=dict(id=f'demo{title}',number=number,title=title,height=height,destination=FOLDER,
                    sourcePage=f'https://example.org/watch/{title.lower()}',idle=0)
        jobs.append(dict(common,ticket=f'{number:016x}',state='Downloading',total=total*MIB,
                         received=received*MIB,bps=speed*MIB,pausable=True))
        completed.append(dict(common,ticket=f'{number+10:016x}',state='Saved · tags embedded',
                              filename=f'{ARTIST} - {title} [{height}p].mp4',
                              received=total*MIB,bps=speed*MIB,elapsedMs=total*1000//speed,
                              hasMetadata=True))

    jobs[1].update(segments=20,segmentsDone=8,projectedBytes=jobs[1].pop('total'))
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
            reply['temporaryStorage']=dict(path='/var/tmp',source='Linux default',availableBytes=64*1024*MIB)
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
                ('progress','work',820,('Time','Money','60.0%','40.0%')),
                ('saved','done',820,('Time [1080p].mp4','Money [720p].mp4','Open download folder')),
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
                        colors=js("""const row=$('entries').firstElementChild;
                            const style=selector=>getComputedStyle(row.querySelector(selector));
                            const pct=style('.percent'),meter=style('.meter');
                            return {meter:[meter.backgroundColor,style('.meter i').backgroundColor,meter.height,
                                pct.color,pct.fontSize,pct.fontWeight,pct.fontVariantNumeric],
                                title:style('.queueTitle').color,
                                quality:style('.transferDetails summary span').color,
                                stats:[...row.querySelectorAll('.figures span')].map(n=>getComputedStyle(n).color),
                                active:style('.transferDetails summary span:last-child').color,
                                accent:style('.hold').color};""")
                        assert colors['meter']==['rgb(36, 50, 71)','rgb(255, 218, 83)','16px',
                            'rgb(255, 218, 83)','16px','750','tabular-nums'],(width,colors)
                        assert colors['title']=='rgb(255, 255, 255)' and colors['active']==colors['accent'],(width,colors)
                        assert colors['quality']=='rgb(156, 220, 255)' and set(colors['stats'])=={colors['quality']},(width,colors)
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
                        assert js("""return [...$('entries').querySelectorAll('.figures')].every(figures=>
                            [...figures.children].every(child=>child.scrollWidth<=child.clientWidth &&
                                Math.abs(child.getBoundingClientRect().top-figures.getBoundingClientRect().top)<1));"""),width
                        colors=js("""const {firstElementChild:first,lastElementChild:last}=$('entries');
                            const [resolution,saved]=first.querySelector('small').children;
                            const unverified=last.querySelector('small').lastElementChild;
                            const [removed,kept]=first.querySelectorAll('.cleanupResult');
                            const title=first.querySelector('.queueTitle'),erase=first.querySelector('.deleteSaved');
                            return [title,resolution,saved,unverified,removed,kept,erase].map(node=>getComputedStyle(node).color)
                                .concat(getComputedStyle(erase).borderTopColor,getComputedStyle(kept,'::before').color);""")
                        assert colors==['rgb(255, 255, 255)','rgb(156, 220, 255)','rgb(161, 241, 210)',
                                        'rgb(255, 229, 168)','rgb(161, 241, 210)','rgb(255, 218, 83)',
                                        'rgb(255, 218, 83)','rgb(255, 149, 157)','rgb(255, 149, 157)'],colors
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
                        completed[0]['state']='Saved video · metadata failed'
                        until(lambda:js("""const row=$('entries').firstElementChild;
                            return row.innerText.includes('metadata failed') &&
                                getComputedStyle(row.querySelector('small').lastElementChild).color==='rgb(255, 218, 83)'"""))
                        completed[0]['state']='Saved · tags embedded'
                        until(lambda:js("""return getComputedStyle($('entries').firstElementChild
                            .querySelector('small').lastElementChild).color==='rgb(161, 241, 210)'"""))
                        clickNode('#entries .openCompletedFile')
                        until(lambda:bool(opened))
                        assert opened.pop()==dict(op='openCompletedFile',ticket=completed[0]['ticket'])
                        clickNode('#entries .openCompletedFolder')
                        until(lambda:bool(opened))
                        assert opened.pop()==dict(op='openCompletedFolder',ticket=completed[0]['ticket'])
                        clickNode('#entries .queueMore > summary')
            click('work')
            check_download_recovery(js,layout,until,jobs[0])
            assert js("return !$('jobs').querySelector('.completedUpgradeResults,.cleanupResult')")
            flagged='/Downloads/TubePocket Unverified/'+'collection-'*16+'flagged.mp4'
            jobs.append(dict(id='flagged',ticket='000000000000001a',number=3,title='Unverified fixture',
                state=f'Unverified · Audio ended early · Kept at {flagged}',height=720,unverifiedPath=flagged,retry=True))
            until(lambda:js("return $('unverifiedSummary').textContent==='2 unverified files kept'"))
            click('statusButton')
            click('unverifiedSummary')
            clickNode('#unverifiedTickets details:last-child > summary')
            assert js("return $('unverifiedDetails').open && $('unverifiedTickets').innerText.includes('Audio ended early')")
            click('dismissUnverified')
            click('statusButton')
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
                            overflow:fold.scrollWidth-fold.clientWidth,visible:fold.innerText.includes('Forget saved choices')}""")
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
            assert js("return !$('reviewPending').checkVisibility() && !$('resumeSaved').disabled && !$('resumeSaved').hidden")
            # A saved Videos draft belongs to Videos, even when its items are also pending.
            click('videos')
            click('resumeReviewDraft')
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

            # An older saved-choice draft must not recreate an admitted card.
            restart()
            queue=web.queue=pocket.Queue(library,prefs=prefs)
            queue.action(dict(op='pause',paused=True))
            queue.action(dict(op='saveReviewDraft',revision=queue.draft_revision,
                              draft=dict(queue.draft,mode='saved',merged=False)))
            queue.action(dict(op='submit',version=3,approved=True,destination=str(library),rows=[row]))
            open_draft_page()
            until(lambda:js("return !$('savedReviewDraft').hidden && !$('resumeReviewDraft').disabled"))
            click('resumeReviewDraft')
            until(lambda:queue.draft is None)
            assert js("return !$('results').children.length") and len(queue.waiting)==1
    finally:
        web.queue=previous
    print('PASS · durable queued dismissal and Undo through Firefox and helper restart')
    print('PASS · private review draft across Firefox and helper restart, selective recheck, edited tags and ordinary submission')
    check_unavailable_dismissal(js,click,click_node,web,request,url,tmp,until,restart)


def check_unavailable_dismissal(js,click,click_node,web,request,url,tmp,until,restart):
    area=tmp/'unavailable-dismissal'
    library=area/'library'
    library.mkdir(parents=True)
    prefs=area/'settings.json'
    missing='https://example.org/watch/fixture-missing'
    empty='https://example.org/watch/fixture-empty'
    playable='https://example.org/watch/fixture-playable'
    unrelated='https://other.example.org/playlists/fixture'
    pages=[missing,empty,playable,unrelated]
    landing=url+'/web/provider-draft-restart#'+quote('https://example.org/unavailable',safe='')

    def page(_client,address,*_args,**_kwargs):
        if address==missing:
            raise pocket.Problem('HTTP 404',reason='http_error',status=404)
        title='No media fixture' if address==empty else 'Playable fixture'
        metadata={'@type':'VideoObject','url':address,'name':title}
        media=[] if address==empty else [
            dict(videoUrl='https://media.example.org/fixture-playable.mp4',quality=720),
            dict(videoUrl='https://media.example.org/fixture-playable-lower.mp4',quality=480)]
        assert address in (empty,playable),address
        return (f'<link rel="canonical" href="{address}">'
                '<script type="application/ld+json">'+json.dumps(metadata)+'</script>'
                '<script>var playerConfig='+json.dumps(dict(mediaDefinitions=media))+'</script>')

    def open_videos():
        request('/url',{'url':landing})
        until(lambda:js("return typeof window.openPocket==='function'"))
        js('window.openPocket()')
        until(lambda:js("return root && $('rights')?.checked"))

    def paste():
        until(lambda:js("return !$('pasteGroup').disabled"))
        js(f'window.prompt=()=>{json.dumps(chr(10).join(pages))};')
        click('pasteGroup')
        until(lambda:js("return !$('pasteGroup').disabled && $('results').children.length===3"))

    def pending_urls(count):
        return js(f"return !$('attentionLinks').hidden && $('copyUrls').textContent==='Copy URLs ({count})'")

    def copied_urls():
        js("Object.defineProperty(navigator,'clipboard',{configurable:true,get(){throw new Error('Fallback fixture')}})")
        click('copyUrls')
        until(lambda:js("return !$('copyFallback').hidden"))
        return js("return $('copyFallback').value.split('\\n')")

    previous=web.queue
    restart()
    queue=web.queue=pocket.Queue(library,prefs=prefs)
    queue.action(dict(op='settings',rights=True,dock='float'))
    queue.action(dict(op='pause',paused=True))
    try:
        with patch.object(pocket.discovery,'read',side_effect=page):
            open_videos()
            paste()
            click('filterExceptions')
            until(lambda:pending_urls(3))
            assert set(copied_urls())=={missing,empty,unrelated}
            assert js("return root.querySelectorAll('.videoCard .dismissUnavailable:not([hidden])').length===2")
            click_node(f'#results article:has(.reviewSource[href="{missing}"]) .dismissUnavailable')
            assert js("return root.activeElement===$('undoDismissal')")
            until(lambda:pending_urls(2))
            assert set(copied_urls())=={empty,unrelated}
            click('undoDismissal')
            until(lambda:pending_urls(3))
            assert set(copied_urls())=={missing,empty,unrelated}

            click('filterSelected')
            assert js("return [...$('results').children].filter(card=>!card.hidden).length===1")
            click('reviewActionButton')
            assert js("return !$('dismissUnavailable').disabled && $('dismissUnavailable').textContent.includes('2')")
            click('dismissUnavailable')
            until(lambda:queue.draft and len(queue.draft['dismissed'])==2)
            assert js("return $('results').children.length===1 && $('results').textContent.includes('Playable fixture')")
            assert queue.draft['attentionPages']==[unrelated]
            assert not queue.waiting and not queue.pending and not queue.history
            click('filterExceptions')
            until(lambda:pending_urls(1))
            assert copied_urls()==[unrelated]

            restart()
            queue=web.queue=pocket.Queue(library,prefs=prefs)
            open_videos()
            until(lambda:js("return !$('resumeReviewDraft').disabled && !$('savedReviewDraft').hidden"))
            click('resumeReviewDraft')
            until(lambda:js("return !$('undoDismissal').hidden && $('results').children.length===1"))
            click('filterExceptions')
            until(lambda:pending_urls(1))
            assert copied_urls()==[unrelated]
            click('undoDismissal')
            until(lambda:pending_urls(3))
            assert set(copied_urls())=={missing,empty,unrelated}
            until(lambda:queue.draft and not queue.draft['dismissed'])

            # Start from the same three links with a second saved dismissal.
            click('reviewActionButton')
            click('dismissUnavailable')
            until(lambda:queue.draft and len(queue.draft['dismissed'])==2)
            paste()
            click('filterExceptions')
            until(lambda:pending_urls(3))
            assert set(copied_urls())=={missing,empty,unrelated}
            assert not queue.waiting and not queue.pending and not queue.history
    finally:
        web.queue=previous
    print('PASS · individual and bulk unavailable dismissal, copy URLs, Undo, helper restart and fresh review')

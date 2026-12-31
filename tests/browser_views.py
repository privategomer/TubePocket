"""Capture the primary panels using an isolated, synthetic library."""
import json
from urllib.parse import quote
from unittest.mock import patch

import pocket


ARTIST = 'Pink Floyd'
ALBUM = 'The Dark Side of the Moon'
FOLDER = '/Downloads/Pink Floyd'
MIB = 1024 * 1024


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
    completed[0].update(canOpenFolder=True,canDelete=True)
    opened=[]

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
        if data['op']=='openCompletedFolder':
            opened.append(data)
            return dict(note='Requested opening the saved folder.')
        reply=public_paths(action(data))
        if data['op']=='discover':
            size=120*MIB if reply['title']=='Time' else 80*MIB
            for file in reply['files']:
                file['sizeBytes']=size
        if 'destination' in reply and 'settings' in reply:
            reply.update(jobs=jobs,completed=completed,events=[])
            reply['destination']['source']='Downloads'
        return reply

    def animation_frames():
        request('/execute/async',dict(script='const done=arguments[0];'
                'requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)));',args=[]))

    def layout(width,height):
        js(f'''const key='panelPixels',value={{dock:'float',floating:{width},height:{height},x:20,y:20}};
            GM_setValue(key,value);
            dispatchEvent(new StorageEvent('storage',{{key,newValue:JSON.stringify(value)}}));''')
        animation_frames()
        assert js('return Math.round(root.querySelector("section").getBoundingClientRect().width)')==width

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
            clickNode('.restartReview button:first-child')
            click('resumeReview')
            until(lambda:js("return !$('save').disabled && $('save').textContent.includes('2') && "
                            "$('results').querySelectorAll('article:not([hidden])').length===2"))
            assert js("return keptCard.isConnected && keptCard.querySelector('.preview').open && $('stoppedReview').hidden")
            js("$('version').style.visibility='hidden';for(const box of $('results').querySelectorAll('.preview')) box.open=true")
            for view,nav,height,expected in (
                ('review','videos',1125,('Time','Money','Download')),
                ('progress','work',560,('Time','Money','60.0%','40.0%')),
                ('saved','done',565,('Time [1080p].mp4','Money [720p].mp4','Open download folder')),
                ('settings','settings',786,('Downloads','Browser & appearance','Privacy & troubleshooting')),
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
                        jobs[0]['received']=73*MIB
                        until(lambda:js("return $('entries').firstElementChild.innerText.includes('60.8%')"))
                        assert js("""const row=$('entries').firstElementChild;
                            return row.querySelector('.transferDetails[open] .queueTechnical[open]')!==null &&
                              row.innerText.includes('HTTP 410') && row.innerText.includes('Listed qualities') &&
                              row.scrollWidth<=row.clientWidth+1""")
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
                        assert js("""return !$('entries').lastElementChild.querySelector('.openCompletedFolder')""")
                        clickNode('#entries .queueMore > summary')
                        assert js("""return [...$('entries').firstElementChild.querySelectorAll('button')].map(b=>b.textContent)""")==[
                            'Open folder','Remove','Delete…']
                        clickNode('#entries .openCompletedFolder')
                        until(lambda:bool(opened))
                        assert opened.pop()==dict(op='openCompletedFolder',ticket=completed[0]['ticket'])
                        clickNode('#entries .queueMore > summary')
            click('videos')
            layout(431,1125)
            click('editReviewTags')
            clickNode('#reviewTagForm option[value="remove"]')
            js("$('reviewTagForm').querySelector('textarea').value='Progressive rock'")
            animation_frames()
            assert 'Remove exact' in js("return $('reviewTags').innerText")
            capture('demo-review-tags','#reviewTags')
    finally:
        web.queue=previous
        try:
            if prior_layout is not None:
                js(f"GM_setValue('panelPixels',{json.dumps(prior_layout)})")
            else:
                js("localStorage.removeItem('panelPixels')")
        finally:
            request('/window/rect',rect)
    print('PASS · four synthetic panel views at 332, 431 and 560 pixels')

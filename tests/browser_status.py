"""Exercise the global status row with synthetic helper snapshots."""
import json
from unittest.mock import patch

import pocket

from browser_views import contrast, layout_panel


def check_panel_status(js, click, click_node, web, request, url, tmp, until, row):
    previous, window = web.queue, request('/window/rect', method='GET')
    queue = web.queue = pocket.Queue(tmp/'status-layout')
    queue.action(dict(op='settings', rights=True, diagnostics=False))
    queue.action(dict(op='pause', paused=True))
    queue.action(dict(op='submit', approved=True, rows=[row(f'status{i}') for i in range(72)]))
    with queue.guard:
        queue.history.extend(dict(id=f'completed{i}', ticket=f'completed{i}', number=i+1,
                                  filename=f'Completed fixture {i}.mp4', state='Saved', height=720, received=1024)
                             for i in range(30))
    fixture = dict(warning='', hold=None, expected='current', offline=False, confirmation='', attention=0, active=False)
    resumes = []
    original = queue.action

    def action(data):
        op = data['op']
        if op == 'resumeSite':
            resumes.append(data)
            if data['revision'] != fixture['expected']:
                raise pocket.Problem('Site hold changed. Check Status before resuming.')
            fixture['hold'].update(manual=False,attempt=0,revision='resumed')
            reply = original(dict(op='status'))
        elif op == 'status' and fixture['offline']:
            raise pocket.Problem('Fixture helper disconnected')
        elif op == 'pause' and fixture['confirmation']:
            reply = dict(original(dict(op='status')), note=fixture['confirmation'])
        else:
            reply = original(data)
        if 'jobs' not in reply:
            return reply
        if fixture['active']:
            reply['jobs'][0]['state'] = 'Downloading'
        if fixture['attention']:
            reply.update(queueRecovery=True, attentionCount=fixture['attention'])
        if fixture['warning']:
            reply['temporaryStorage'] = dict(error=fixture['warning'])
        if fixture['hold']:
            hold = fixture['hold']
            reply['providerHolds'] = [dict(hold)]
            reply['jobs'][0].update(site=hold['site'], holdReason=hold['reason'])
        return reply

    def refresh():
        js("dispatchEvent(new StorageEvent('storage',{key:'queueChanged',newValue:'1'}))")

    def key(value):
        request('/actions', dict(actions=[dict(type='key', id='status-keyboard', actions=[
            dict(type='keyDown', value=value), dict(type='keyUp', value=value)])]))

    def visible(id):
        return js(f"return $('{id}').checkVisibility()")

    def activate(id):
        js(f"$('{id}').focus({{preventScroll:true}})")
        key('\ue007')

    def geometry(tab, list_id):
        return js("const [tab,listId]=" + json.dumps([tab, list_id]) + """;
            const panel=root.querySelector('section'), list=$(listId), row=$('statusBar');
            const controls={
                videos:['reviewToolbar','reviewFooter','save'],
                work:['queueTools','pause','queueSummary','pendingLine'],
                done:['completedTools','completedFilter','queueFooter','historyControls'],
                settings:['settingsStatus','online']
            };
            const nodes=[panel, row, $('statusButton'), list, ...controls[tab].map($)];
            return {rects:nodes.map(node=>node.getBoundingClientRect().toJSON()),
                scroll:[panel.scrollTop,list.scrollTop], viewport:list.clientHeight,
                overflow:[panel,list,row].map(node=>node.scrollWidth-node.clientWidth),
                visibleList:list.getBoundingClientRect().bottom<=(
                    tab==='videos'?$('reviewFooter'):tab==='done'?$('queueFooter'):
                    tab==='settings'?$('settingsStatus'):row).getBoundingClientRect().top+1,
                commands:$('sizing').hidden?$('expandSettings').textContent:$('sizing').textContent};
        """)

    old_settings = {}
    try:
        with patch.object(queue, 'action', side_effect=action):
            request('/window/rect', dict(width=1140, height=740))
            request('/url', {'url': url+'/live/video/title'})
            old_settings = js("""return Object.fromEntries(['panelPixels','artwork','autoHls','stickyPanel']
                .map(key=>[key,localStorage.getItem(key)]))""")
            js("GM_setValue('autoHls',false);GM_setValue('stickyPanel',false)")
            until(lambda:js("return typeof window.openPocket==='function'"))
            if js("return !root || !$('toggle').hidden"):
                click('toggle')
            until(lambda:js("return $('work').textContent==='Queue (72)' && !$('save').disabled"))
            assert js("return $('log').hidden && !$('events').textContent")
            js("$('videoContent').style.minHeight='680px'")

            tabs = [('videos','videoList'), ('work','jobs'), ('done','jobs'), ('settings','preferences')]
            themes = ('professional','oohlala','lololol')
            cases = 0
            for dock in ('float','right'):
                for height in (380,500,620):
                    chrome=js("return outerHeight-innerHeight")
                    request('/window/rect', dict(width=1140, height=height+chrome+(60 if dock=='float' else 0)))
                    if dock=='right':
                        inner,outer=js("return [innerHeight,outerHeight]")
                        if inner!=height:
                            request('/window/rect', dict(width=1140, height=outer+height-inner))
                        until(lambda:js("return innerHeight")==height)
                    for i,width in enumerate((332,419,420,431,560,740)):
                        layout_panel(js,width,height,dock)
                        theme = themes[i%len(themes)]
                        if js("return root.querySelector('[data-art][aria-pressed=true]').dataset.art") != theme:
                            click('artShortcut')
                            click_node(f'[data-art="{theme}"]')
                        for tab,list_id in tabs:
                            click(tab)
                            if tab=='settings':
                                js(f"$('settingsDownloads').open={str(i%2==0).lower()}")
                            elif tab=='done':
                                js(f"$('historyControls').open={str(i%2==0).lower()}")
                            elif tab=='videos':
                                js(f"$('detection').open={str(i%2==0).lower()}")
                            js(f"$('{list_id}').scrollTop=27")
                            before=geometry(tab,list_id)
                            context=(dock,height,width,theme,tab)
                            assert before['rects'][0]['height']==height, (context,before)
                            assert before['rects'][1]['height']==36, (context,before)
                            assert min(before['viewport'],64)==64 and max(before['overflow'])<=1, (context,before)
                            assert before['scroll'][0]==0 and before['visibleList'], (context,before)
                            assert (not ' ' in before['commands']) == (width<420), (context,before)
                            for message in (f'Short warning {cases}',f'Full warning {cases} '+('long details '*100)):
                                fixture['warning']=message
                                refresh()
                                try:
                                    until(lambda:js("return $('statusMessage').textContent").startswith(message))
                                except AssertionError:
                                    raise AssertionError((context, message[:80], js("""return [
                                        $('statusMessage').textContent.slice(0,160), $('warning').textContent.slice(0,160),
                                        $('online').textContent]"""))) from None
                                assert geometry(tab,list_id)==before, (context,geometry(tab,list_id),before)
                            cases+=1
                    print(f'PASS · Status row at {height}px {dock}')
            assert cases==144

            fixture['warning']=''
            layout_panel(js,332,620,'float')
            click('work')
            refresh()
            until(lambda:js("return $('warning').textContent===''"))
            fixture['active']=True
            refresh()
            until(lambda:js("return $('statusBar').dataset.statusTone==='active'"))
            assert js("return $('statusMessage').textContent.includes('1 active')")
            fixture['attention']=1
            refresh()
            until(lambda:js("return $('statusMessage').textContent==='1 download needs review · See Queue'"))
            click('done')
            assert js("return $('statusMessage').textContent==='1 download needs review · See Queue'")
            click('work')
            fixture['active']=False
            fixture['attention']=0
            fixture['hold']=dict(site='ph',reason='rateLimited',attempt=2,remainingSeconds=102,
                                 waiting=72,manual=False,revision='old')
            refresh()
            until(lambda:js("return $('statusMessage').textContent==='ph · Rate limited · 1m 42s'"))
            assert js("""return $('queueState').textContent.includes('72 waiting') &&
                $('entries').firstElementChild.textContent.includes('Waiting · Site cooldown') &&
                $('resumeSaved').hidden && !$('cancelQueue').checkVisibility()""")
            announce=js("return $('statusAnnounce').textContent")
            activate('statusButton')
            assert js("""return $('statusDetails').matches(':popover-open') &&
                $('providerHolds').textContent.includes('Retry 2 of 4 in 1m 42s')""")
            fixture['hold']['remainingSeconds']=101
            refresh()
            until(lambda:js("return $('statusMessage').textContent.endsWith('1m 41s')"))
            assert js("return $('statusAnnounce').textContent")==announce
            key('\ue00c')
            assert js("""return root.activeElement===$('statusButton') &&
                $('statusButton').getAttribute('aria-expanded')==='false'""")

            fixture['hold'].update(reason='refused',attempt=3,manual=True,remainingSeconds=45)
            refresh()
            until(lambda:js("return $('statusMessage').textContent==='ph · Three downloads refused'"))
            activate('statusButton')
            assert js("""return $('providerHolds').textContent.includes('Server wait · 45s') &&
                $('providerHolds').textContent.includes('Manual review required')""")
            for _ in range(2):
                click_node('#providerHolds button')
                until(lambda:js("return $('statusMessage').textContent.startsWith('Site hold changed')"))
            assert resumes==[dict(op='resumeSite',site='ph',revision='old')]*2
            until(lambda:js("return $('statusErrors').textContent.includes('2 occurrences')"))
            fixture['confirmation']='Routine confirmation from fixture'
            click('pause')
            until(lambda:js("return $('note').textContent")==fixture['confirmation'])
            assert js("return $('statusMessage').textContent.startsWith('Site hold changed')")
            click('settings')
            assert js("return $('statusMessage').textContent.startsWith('Site hold changed')")
            click('work')
            activate('statusButton')
            click_node('#statusErrors button')
            assert js("return $('statusMessage').textContent==='ph · Three downloads refused'")
            fixture['hold']['revision']='current'
            refresh()
            until(lambda:js("return $('providerHolds').firstElementChild.revision==='current'"))
            key('\ue004')  # Tab from the scrollable status area to the Resume site action.
            assert js("return root.activeElement===$('providerHolds').querySelector('button')")
            key('\ue007')
            until(lambda:js("return $('providerHolds').textContent.includes('Automatic recovery in 45s')"))
            assert resumes[-1]==dict(op='resumeSite',site='ph',revision='current')
            assert js("return !$('providerHolds').querySelector('button').checkVisibility()")
            fixture['hold']=None
            refresh()
            until(lambda:js("return $('providerHolds').hidden"))
            key('\ue00c')
            activate('listButton')
            assert visible('cancelQueue')
            key('\ue00c')
            assert js("return root.activeElement===$('listButton') && !$('cancelQueue').checkVisibility()")

            queue.action(dict(op='settings',diagnostics=True))
            with queue.guard:
                queue.events.extend('Private fixture event '+str(i) for i in range(30))
            refresh()
            until(lambda:js("return !$('log').hidden && $('events').textContent.includes('Private fixture event')"))
            activate('statusButton')
            click_node('#log > summary')
            bounds=js("""const pop=$('statusDetails'), row=$('statusBar');
                pop.scrollTop=pop.scrollHeight;
                const a=pop.getBoundingClientRect(), b=row.getBoundingClientRect();
                return {scroll:pop.scrollTop,overflow:pop.scrollWidth-pop.clientWidth,
                    above:a.bottom<=b.top, contained:a.left>=0 && a.right<=innerWidth && a.top>=0};""")
            assert bounds['scroll']>0 and bounds['overflow']<=1 and bounds['above'] and bounds['contained'],bounds
            key('\ue00c')
            queue.action(dict(op='settings',diagnostics=False))
            refresh()
            until(lambda:js("return $('log').hidden && !$('events').textContent && !$('log').open"))

            fixture['warning']='Critical fixture error'
            for theme in themes:
                if js("return root.querySelector('[data-art][aria-pressed=true]').dataset.art") != theme:
                    click('artShortcut')
                    click_node(f'[data-art="{theme}"]')
                refresh()
                until(lambda:js("return $('statusBar').dataset.statusTone==='error'"))
                js("$('statusButton').focus({preventScroll:true})")
                colors=js("""const trigger=getComputedStyle($('statusButton')),
                    icon=getComputedStyle($('statusIcon')), label=getComputedStyle($('statusMessage'));
                    return [icon.color,label.color,trigger.backgroundColor,trigger.outlineColor,
                        getComputedStyle($('statusBar').closest('section')).backgroundColor];""")
                rgb=lambda color:tuple(map(int,color.removeprefix('rgb(').removesuffix(')').split(',')))
                icon,label,background,outline,panel=map(rgb,colors)
                for simulation in ('standard','deuteranopia'):
                    assert contrast(icon,background,simulation)>=4.5, (theme,colors)
                    assert contrast(label,background,simulation)>=4.5, (theme,colors)
                    assert contrast(outline,panel,simulation)>=3, (theme,colors)

            fixture['offline']=True
            refresh()
            until(lambda:js("return $('online').textContent==='Offline' && $('warning').textContent.includes('Fixture helper disconnected')"))
            assert js("return $('statusBar').dataset.statusTone==='error' && $('log').hidden")
            fixture['offline']=False
            fixture['warning']=''
            click('work')
            refresh()
            until(lambda:js("return $('online').textContent==='Connected' && $('warning').hidden"))
            print(f'PASS · {cases} stable status layouts and 288 message changes, provider responses, privacy, keyboard and contrast')
    finally:
        if old_settings:
            js(f"""for(const [key,value] of Object.entries({json.dumps(old_settings)})){{
                if(value===null) localStorage.removeItem(key);
                else localStorage.setItem(key,value);
                dispatchEvent(new StorageEvent('storage',{{key,newValue:value}}));
            }}""")
        request('/window/rect',window)
        web.queue=previous

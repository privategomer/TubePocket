"""Settings accessibility and draft persistence checks for the Firefox suite."""
import json
import os
import tempfile
from pathlib import Path


REVIEW_LIMIT_PATH = "Settings → Video quality & review → Advanced → Maximum videos per review"


SECTIONS = ('connection', 'settingsDownloads', 'settingsFolders', 'settingsDuplicates', 'settingsTags',
            'settingsAppearance', 'settingsPerformance', 'settingsUpdates', 'historyControls', 'settingsPrivacy')


def check_settings(js, click, click_node, request, queue, until, capture, *, preview=False):
    """Run on an open, connected panel backed by a disposable queue."""
    original = {key: queue.config[key] for key in ('minimum', 'temporaryFolder', 'showThumbnails', 'wide', 'removeOlderCopies', 'fileReviewMinutes', 'unverifiedMode', 'reviewDelayMs', 'rights', 'dock', 'diagnostics')}

    def type_value(name, value):
        js(f"""const field=$('{name}');field.focus();field.value={json.dumps(value)};
            field.dispatchEvent(new Event('input',{{bubbles:true}}));""")

    def active(name):
        return js(f"return root.activeElement===$('{name}')")

    def check_control_group():
        geometry=js("""
            const fixed=$('statusBar'), list=$('preferences'), connection=$('connection');
            const bar=fixed.getBoundingClientRect(), pane=list.getBoundingClientRect();
            const style=getComputedStyle(fixed);
            return {paneBottom:pane.bottom, barTop:bar.top, leftDelta:bar.left-pane.left,
                divider:style.borderTopWidth==='1px',
                separate:!fixed.contains(list) && list.contains(connection) &&
                    fixed.contains($('statusMessage')) && list.contains($('historyControls'))};
        """)
        assert geometry['paneBottom']<=geometry['barTop']+1 and abs(geometry['leftDelta'])<1,geometry
        assert geometry['divider'] and geometry['separate'],geometry

    # This viewport gives the default 472px floating and 332px pinned widths.
    rect=request('/window/rect',method='GET')
    request('/window/rect',dict(width=790,height=700))
    # WebDriver can return before Firefox delivers resize to a previously wider panel.
    until(lambda:js("""const r=$('settings').getBoundingClientRect();
        return r.width>0 && r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;"""))
    click('settings')
    try:
        assert set(SECTIONS)<=set(js("return [...$('settingsGroups').children].map(group=>group.id)"))
        assert js("return !$('statusBar').hidden && !$('permission').hidden")
        assert js("return !$('settingsPerformance').open && !$('settingsAppearance').open")
        assert js("return $('connection').open") is not original['rights']
        assert js("return $('connection').contains($('rights')) && $('connection').contains($('location'))")
        click_node('button[data-dock="float"]')
        until(lambda:queue.config['dock']=='float')
        if preview:
            assert js("return root.querySelector('section').getBoundingClientRect().width")==472
        check_control_group()
        click_node('button[data-dock="right"]')
        until(lambda:queue.config['dock']=='right')
        if preview:
            assert js("return root.querySelector('section.pinned').getBoundingClientRect().width")==332
        check_control_group()
        if not original['rights']:
            click('rights')
            until(lambda:queue.config['rights'] and js("return $('saved').textContent==='Saved'"))
        if js("return $('connection').open"):
            click_node('#connection > summary')
        check_control_group()
        click_node('button[data-dock="float"]')
        until(lambda:queue.config['dock']=='float')
        check_control_group()
        if preview:
            request('/window/rect',dict(width=790,height=960))
            until(lambda:js("return innerHeight>=810"))
            from browser_views import layout_panel
            preview_layout=js("return GM_getValue('panelPixels',null)")
            layout_panel(js,472,786)
            until(lambda:js("""const r=root.querySelector('section').getBoundingClientRect();
                return r.height===786 && r.top>=0 && r.bottom<innerHeight"""))
        js("$('version').style.visibility='hidden'")
        try:
            capture('settings')
        finally:
            js("$('version').style.removeProperty('visibility')")
            if preview:
                js(f"""const key='panelPixels',value={json.dumps(preview_layout)};
                    GM_setValue(key,value);
                    dispatchEvent(new StorageEvent('storage',{{key,newValue:JSON.stringify(value)}}));""")
                request('/window/rect',dict(width=790,height=700))
        click_node('#settingsDuplicates > summary')
        click('removeOlderCopies')
        until(lambda:queue.config['removeOlderCopies']!=original['removeOlderCopies'])
        assert js("return !$('advancedDuplicates').open && !$('fileReviewMinutes').checkVisibility()")
        click_node('#advancedDuplicates > summary')
        assert js("return !$('fileReviewMinutes').disabled && Number($('fileReviewMinutes').value)")==original['fileReviewMinutes']
        minutes=60 if original['fileReviewMinutes']==45 else 45
        type_value('fileReviewMinutes',str(minutes))
        until(lambda:queue.config['fileReviewMinutes']==minutes)
        click_node('#settingsDuplicates > summary')
        assert js("return !$('connection').open && $('online').textContent==='Connected'")
        click_node('#settingsDownloads > summary')
        assert js("return !$('unverifiedMode').disabled && !$('reviewDelayMs').disabled")
        assert js("return $('unverifiedMode').value")==original['unverifiedMode']
        for mode in ('separate', 'completed', 'off'):
            click_node(f'#unverifiedMode option[value="{mode}"]')
            until(lambda:queue.config['unverifiedMode']==mode)
        assert js("return !$('advancedQuality').open && !$('reviewDelayMs').checkVisibility()")
        click_node('#advancedQuality > summary')
        for seconds,milliseconds in [('0.25',250),('30',30000),('1',1000)]:
            type_value('reviewDelayMs',seconds)
            until(lambda:queue.config['reviewDelayMs']==milliseconds)
        type_value('reviewDelayMs','0.249')
        until(lambda:js("return $('reviewDelayMs').getAttribute('aria-invalid')==='true'"))
        assert queue.config['reviewDelayMs']==1000
        click_node('#advancedQuality > summary')
        click_node('#settingsDownloads > summary')
        click('fixSetting')
        assert js("return $('settingsDownloads').open && $('advancedQuality').open") and active('reviewDelayMs')
        type_value('reviewDelayMs','1')
        until(lambda:js("return $('reviewDelayMsError').hidden && $('saved').textContent==='Saved'"))
        click_node('#settingsFolders > summary')
        automatic=os.environ.get('TMPDIR') or '/var/tmp'
        def temporary_status():
            return js("return $('temporaryStatus').innerText")
        assert js("return $('temporaryFolder').value==='' && $('temporaryFolder').labels[0].textContent.includes('Temporary processing folder')")
        assert js("""const download=$('folder'),temporary=$('temporaryFolder');
            const style=n=>getComputedStyle(n);
            return ['backgroundColor','borderRadius','borderTopWidth','paddingInlineStart'].every(
                key=>style(download)[key]===style(temporary)[key]) && temporary.placeholder==='Use helper default'""")
        assert automatic in temporary_status() and any(word in temporary_status().lower() for word in ('available','free')),temporary_status()
        type_value('temporaryFolder','relative/path')
        until(lambda:js("""return $('temporaryFolder').getAttribute('aria-invalid')==='true' &&
            $('temporaryFolder').getAttribute('aria-describedby').includes('temporaryFolderError') &&
            $('temporaryFolderError').textContent.includes('absolute path')"""))
        assert queue.config['temporaryFolder']==''
        with tempfile.TemporaryDirectory(prefix='processing space ') as override:
            type_value('temporaryFolder',override)
            until(lambda:queue.config['temporaryFolder']==override and override in temporary_status() and
                  js("return $('temporaryFolderError').hidden && $('temporaryFolder').getAttribute('aria-invalid')==='false'"))
            type_value('temporaryFolder','')
            until(lambda:queue.config['temporaryFolder']=='' and override not in temporary_status() and automatic in temporary_status())
        print('PASS · Temporary processing location, free space, override and automatic selection')
        assert js("""const label=$('metadata').labels[0], help=$('metadataHelp');
            return label.textContent.includes('Save metadata in a separate JSON file') &&
                $('metadata').getAttribute('aria-describedby')===help.id &&
                ['Example.mp4','Example.json','independently of embedded metadata'].every(text=>help.textContent.includes(text))""")
        assert js("return !$('options').open")
        click_node('#options > summary')
        field=js("return $('pattern')")
        click('videos')
        click('editFilename')
        assert js("return $('options').parentNode.id==='reviewDefaults' && $('options').open")
        assert js("return $('pattern')")==field
        click('settings')
        assert js("return $('options').parentNode.id==='filenameSettings' && $('settingsFolders').open && $('options').open")
        assert js("return $('pattern')")==field
        original_pattern=js("return $('pattern').value")
        type_value('pattern','{fixturefield}')
        until(lambda:js("return !$('patternError').hidden && $('statusDetails').contains($('note')) && "
                        "$('note').textContent.includes('fixturefield')"))
        click_node('#options > summary')
        click_node('#settingsFolders > summary')
        click('fixSetting')
        assert js("return $('settingsFolders').open && $('options').open") and active('pattern')
        type_value('pattern',original_pattern)
        until(lambda:js("return $('patternError').hidden && $('saved').textContent==='Saved'"))
        type_value('minimum', '8641')
        until(lambda:js("return $('minimum').getAttribute('aria-invalid')==='true' && "
                        "$('minimumError').textContent.includes('1 to 8640')"))
        assert queue.config['minimum']==original['minimum']
        assert js("return $('minimumError').textContent.startsWith('Settings → Video quality & review → Minimum video quality (p)')")
        assert active('minimum')
        # The preferences list can move without shifting the fixed controls.
        assert js("""
            const fixed=$('statusBar'), list=$('preferences');
            const top=fixed.getBoundingClientRect().top;
            list.scrollTop=list.scrollHeight;
            return list.scrollTop>0 && fixed.getBoundingClientRect().top===top && fixed.scrollTop===0;
        """)
        paused=queue.paused
        try:
            queue.action(dict(op='pause',paused=not paused))
            assert active('minimum') and js("return $('minimum').value==='8641' && !$('statusMessage').textContent.includes('Queue paused')")
        finally:
            queue.action(dict(op='pause',paused=paused))
        click_node('#settingsAppearance > summary')
        click('showThumbnails')
        until(lambda:queue.config['showThumbnails']!=original['showThumbnails'])
        assert js("return $('saved').textContent==='Unsaved' && $('minimum').value==='8641'")
        click('videos')
        click('sizing')
        until(lambda:queue.config['wide']!=original['wide'])
        click('settings')
        assert js("return !$('connection').open && $('settingsDownloads').open && $('settingsAppearance').open && "
                  "!$('settingsPerformance').open && $('minimum').value==='8641'")
        assert js("return $('settingsAppearanceSummary').textContent.includes('Thumbnails "+
                  ('off' if original['showThumbnails'] else 'on')+"')")
        click_node('#settingsDownloads > summary')
        click('fixSetting')
        assert active('minimum')
        type_value('minimum', str(original['minimum']))
        until(lambda:js("return $('saved').textContent==='Saved' && $('minimumError').hidden"))

        # Exercise the actual popover shortcut with the keyboard after closing its fold.
        click_node('#settingsDownloads > summary')
        click('dismiss')
        button = js("const shortcut=$('exitSettings');shortcut.focus();return shortcut")
        request('/element/'+next(iter(button.values()))+'/value', {'text':'\ue007'})
        until(lambda:active('closePolicy'))
        assert js("return !$('settingsDownloads').open && $('settingsPerformance').open")
        unreadable=js(r"""
            function luminance(rgb){
                const [r,g,b]=rgb.match(/\d+/g).map(v=>v/255)
                    .map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
                return .2126*r+.7152*g+.0722*b;
            }
            return [...root.querySelectorAll('select,select option')].filter(field=>{
                const style=getComputedStyle(field);
                const bg=luminance(style.backgroundColor),fg=luminance(style.color);
                return style.backgroundColor.startsWith('rgba') || (fg+.05)/(bg+.05)<4.5;
            }).map(field=>field.closest('select').id);
        """)
        assert not unreadable,set(unreadable)
        print('PASS · dark dropdowns and options with readable text on a light host page')
        js("""const group=$('settingsGroups');
            group.insertAdjacentHTML('beforeend','<details id="dynamicFold"><summary>Temporary fixture</summary>' +
                '<details id="nestedFold"><summary>Nested fixture</summary><button>Fixture button</button></details>' +
                '<div hidden><details id="hiddenFold" open><summary>Hidden fixture</summary></details></div></details>')""")
        click('expandSettings')
        assert js("""return $('expandSettings').textContent==='Collapse all settings' &&
            [...$('settingsGroups').children].every(fold=>fold.open) && $('nestedFold').open &&
            getComputedStyle($('nestedFold').firstElementChild,'::before').borderTopWidth==='2px'""")
        sticky=js("""const list=$('preferences'), group=$('settingsDownloads'), next=$('settingsFolders');
            const title=group.firstElementChild, nextTitle=next.firstElementChild, minimum=$('minimum');
            list.scrollTop=0;
            const top=list.getBoundingClientRect().top;
            list.scrollTop=minimum.getBoundingClientRect().top-top+3;
            const pinPosition=title.getBoundingClientRect().top-top;
            const covered=minimum.getBoundingClientRect().top<title.getBoundingClientRect().bottom;
            minimum.focus();
            const clearance=minimum.getBoundingClientRect().top-title.getBoundingClientRect().bottom;
            list.scrollTop+=next.getBoundingClientRect().top-top+9;
            const nextPosition=nextTitle.getBoundingClientRect().top-top;
            const previousBottom=title.getBoundingClientRect().bottom-top;
            list.scrollTop=0;
            return {pinPosition,covered,clearance,nextPosition,previousBottom};
        """)
        assert abs(sticky['pinPosition'])<1 and sticky['covered'] and sticky['clearance']>=0,sticky
        assert abs(sticky['nextPosition'])<1 and sticky['previousBottom']<=0,sticky
        click_node('#dynamicFold > summary')
        until(lambda:js("return $('expandSettings').textContent==='Expand all settings'"))
        click('expandSettings')
        click('expandSettings')
        assert js("""return $('expandSettings').textContent==='Expand all settings' &&
            [...$('settingsGroups').children].every(fold=>!fold.open) && !$('nestedFold').open && $('hiddenFold').open""")
        js("$('dynamicFold').remove()")
        old=js("const v=$('version'), orig=v.textContent; v.textContent='v0.0.1'; return orig")
        click_node('#settingsUpdates > summary')
        until(lambda:js("return !$('browserUpdate').hidden && $('warning').textContent.includes('Browser update required')"))
        assert js("return $('browserUpdate').textContent.includes('Tampermonkey') && $('updateVersions').textContent.includes('Installed')")
        js("$('version').textContent="+json.dumps(old))
        click_node('#settingsUpdates > summary')
        click_node('#settingsUpdates > summary')
        until(lambda:js("return $('browserUpdate').hidden && !$('warning').textContent.includes('Browser update required')"))
        click_node('#settingsUpdates > summary')
        print('PASS · mismatched browser script prompts replacement and matching script clears it')
        click_node('#settingsPrivacy > summary')
        for field,on,off in [('diagnostics','Private events on','Private events off'),
                             ('retryHls','Site-name retry on','Site-name retry off')]:
            was=js(f"return $('{field}').checked")
            click(field)
            until(lambda:js("return $('settingsPrivacySummary').textContent.includes("+json.dumps(off if was else on)+")"))
            click(field)
            until(lambda:js("return $('settingsPrivacySummary').textContent.includes("+json.dumps(on if was else off)+")"))
        click_node('#settingsTags > summary')
        js("$('embeddingMode').scrollIntoView({block:'center'})")
        capture('dropdown-embeddingMode','#embeddingMode')
        for tab in ('done','work','videos'):
            click(tab)
            if tab=='work':
                # Private diagnostics and the List menu are excluded from Show details.
                queue.action(dict(op='settings',diagnostics=False))
                until(lambda:js("return !$('listButton').hidden && $('log').hidden && $('sizing').disabled"))
                queue.action(dict(op='settings',diagnostics=True))
                until(lambda:js("return !$('log').hidden && $('sizing').disabled"))
                click('statusButton')
                click_node('#log > summary')
                assert js("return $('log').open && $('sizing').disabled")
                click('statusButton')
                continue
            if tab=='done' and js("return $('sizing').disabled"):
                assert js("return !$('historyControls').checkVisibility() && $('preferences').contains($('historyControls'))")
                continue
            if tab=='videos' and js("return $('options').open"):
                click_node('#options > summary')
            if js("return $('sizing').textContent==='Hide details'"):
                click('sizing')
            for expanded in (True,False):
                click('sizing')
                until(lambda:queue.config['wide']==expanded)
                states=js("""return [...root.querySelectorAll('details:not([name="reviewEditor"])')]
                    .filter(d=>!d.closest('[hidden],.reviewFiltered,[data-temporary-fold],dialog,[popover]'))
                    .map(d=>[d.id||d.className,d.open])""")
                assert (tab=='done' or states) and all(value==expanded for _,value in states),(tab,states)
                if tab=='done':
                    assert 'historyControls' not in dict(states) and 'queueMaintenance' not in dict(states)
                if tab=='videos':
                    assert 'detection' in dict(states),states
                    # Show details leaves the editors closed. Hide details preserves the one opened via Actions.
                    if expanded:
                        assert js("return !$('options').open && !$('reviewTags').open")
                        click('editFilename')
                    assert js("return $('options').open && $('patternFields').checkVisibility()")
                    if not expanded:
                        click_node('#options > summary')
                if expanded and tab=='videos':
                    capture('dropdown-patternFields','#patternFields')
        print('PASS · Settings expand and collapse, shared filename editor, mode and delay autosave, and effective privacy summary')
        print('PASS · Firefox Settings fixed controls, independent scroll, background status, keyboard and autosave')
    finally:
        click_node(f'button[data-dock="{original["dock"]}"]')
        queue.action(dict(op='settings', **original))
        request('/window/rect',rect)


def check_review_limit(js, click, click_node, request, url, queue, until):
    """The complete 380/250 warning wraps at the narrowest pinned width."""
    rect=request('/window/rect',method='GET')
    original={key:queue.config[key] for key in ('rights','dock','maxReview')}
    layout=js("return localStorage.getItem('panelPixels')")
    queue.action(dict(op='settings',maxReview=250))
    request('/window/rect',dict(width=790,height=700))
    try:
        js("localStorage.removeItem('panelPixels')")
        request('/url',{'url':url+'/p/playlist/review-limit'})
        click('toggle')
        until(lambda:js("return !$('rights').disabled"))
        click('settings')
        if not js("return $('rights').checked"):
            click('rights')
            until(lambda:js("return $('online').textContent==='Connected'"))
        click_node('button[data-dock="right"]')
        click('videos')
        expected=f'380 videos exceed the limit of 250. Change {REVIEW_LIMIT_PATH}.'
        until(lambda:js("return $('note').textContent.includes('380 videos')"))
        assert js("return $('note').textContent")==expected,js("return $('note').textContent")
        click('statusButton')
        assert js("""
            const note=$('note'), panel=root.querySelector('section.pinned');
            const words=document.createRange();
            words.selectNodeContents(note);
            const rects=[...words.getClientRects()];
            const bounds=note.getBoundingClientRect();
            return rects.length>1 && panel.getBoundingClientRect().width===332 &&
                rects.every(r=>r.left>=bounds.left && r.right<=bounds.right &&
                    r.top>=bounds.top && r.bottom<=bounds.bottom);
        """)
        click('settings')
        assert js("""
            const field=$('maxReview'), group=$('settingsDownloads');
            return [ $('settings').textContent, group.firstElementChild.firstChild.textContent,
                field.closest('details').firstElementChild.textContent, field.labels[0].textContent.trim() ].join(' → ');
        """)==REVIEW_LIMIT_PATH
        print('PASS · 380/250 playlist warning wraps with its complete Settings path in a 332px pinned panel')
    finally:
        queue.action(dict(op='settings',**original))
        if layout is None:
            js("localStorage.removeItem('panelPixels')")
        else:
            js("localStorage.setItem('panelPixels',"+json.dumps(layout)+")")
        request('/window/rect',rect)


if __name__ == '__main__':
    # A lightweight preflight for the native disclosures without starting Firefox.
    source = (Path(__file__).resolve().parents[1]/'pocket.template.js').read_text()
    for name in SECTIONS:
        assert f'<details id="{name}"' in source, name
        if name != 'connection':
            assert f'id="{name}Summary"' in source, name

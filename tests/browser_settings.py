"""Settings accessibility and draft persistence checks for the Firefox suite."""
import json
from pathlib import Path


REVIEW_LIMIT_PATH = "Settings → Performance → Advanced review and transfer limits → Maximum videos per review"


SECTIONS = ('settingsDownloads', 'settingsFolders', 'settingsDuplicates', 'settingsTags',
            'settingsAppearance', 'settingsPerformance', 'settingsPrivacy')


def check_settings(js, click, click_node, request, queue, until, capture, *, preview=False):
    """Run on an open, connected panel backed by a disposable queue."""
    original = {key: queue.config[key] for key in ('minimum', 'showThumbnails', 'wide', 'removeOlderCopies', 'fileReviewMinutes', 'keepUnverified', 'rights', 'dock')}

    def type_value(name, value):
        field = js(f"return $('{name}');")
        element = '/element/'+next(iter(field.values()))
        request(element+'/clear', {})
        request(element+'/value', {'text': value})

    def active(name):
        return js(f"return root.activeElement===$('{name}')")

    def check_control_group():
        geometry=js("""
            const fixed=$('settingsStatus'), list=$('preferences'), connection=$('connection');
            const style=getComputedStyle(connection), tokens=getComputedStyle(root.host);
            const sample=document.createElement('span');
            sample.style.backgroundColor='var(--card)';
            fixed.append(sample);
            const card=getComputedStyle(sample).backgroundColor;
            sample.remove();
            return {background:style.backgroundColor, card,
                listBackground:getComputedStyle($('settingsDownloads')).backgroundColor,
                border:style.borderColor, listBorder:getComputedStyle($('settingsDownloads')).borderColor,
                gap:list.getBoundingClientRect().top-fixed.getBoundingClientRect().bottom,
                gapToken:parseFloat(tokens.getPropertyValue('--gap')),
                separate:!fixed.contains(list)};
        """)
        assert geometry['background']==geometry['card']!=geometry['listBackground'],geometry
        assert geometry['border']==geometry['listBorder'] and abs(geometry['gap']-geometry['gapToken'])<0.1,geometry
        assert geometry['separate'],geometry

    # This viewport gives the default 472px floating and 332px pinned widths.
    rect=request('/window/rect',method='GET')
    request('/window/rect',dict(width=790,height=700))
    # WebDriver can return before Firefox delivers resize to a previously wider panel.
    until(lambda:js("""const r=$('settings').getBoundingClientRect();
        return r.width>0 && r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight;"""))
    click('settings')
    try:
        assert js("return $('settingsGroups').children.length")==len(SECTIONS)
        assert js("return !$('settingsStatus').hidden && !$('permission').hidden")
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
            # Resize only the preview and keep its full frame inside the viewport.
            js("""root.querySelector('section').style.height='786px';
                   root.host.style.setProperty('top','10px','important')""")
            until(lambda:js("""const r=root.querySelector('section').getBoundingClientRect();
                return r.height===786 && r.top===10 && r.bottom<innerHeight"""))
        js("$('version').style.visibility='hidden'")
        try:
            capture('settings')
        finally:
            js("$('version').style.removeProperty('visibility')")
            if preview:
                request('/window/rect',dict(width=790,height=700))
        click_node('#settingsDuplicates > summary')
        click('removeOlderCopies')
        until(lambda:queue.config['removeOlderCopies']!=original['removeOlderCopies'])
        assert js("return !$('fileReviewMinutes').disabled && Number($('fileReviewMinutes').value)")==original['fileReviewMinutes']
        minutes=60 if original['fileReviewMinutes']==45 else 45
        type_value('fileReviewMinutes',str(minutes))
        until(lambda:queue.config['fileReviewMinutes']==minutes)
        click_node('#settingsDuplicates > summary')
        assert js("return !$('connection').open && $('online').textContent==='Connected'")
        click_node('#settingsDownloads > summary')
        assert js("return !$('keepUnverified').disabled")
        assert js("return $('keepUnverified').checked")==original['keepUnverified']
        click('keepUnverified')
        until(lambda:queue.config['keepUnverified']!=original['keepUnverified'])
        type_value('minimum', '8641')
        until(lambda:js("return $('minimum').getAttribute('aria-invalid')==='true' && "
                        "$('minimumError').textContent.includes('1 to 8640')"))
        assert queue.config['minimum']==original['minimum']
        assert js("return $('minimumError').textContent.startsWith('Settings → Downloads → Minimum video quality (p)')")
        assert active('minimum')
        # The preferences list can move without shifting the fixed controls.
        assert js("""
            const fixed=$('settingsStatus'), list=$('preferences');
            const top=fixed.getBoundingClientRect().top;
            list.scrollTop=list.scrollHeight;
            return list.scrollTop>0 && fixed.getBoundingClientRect().top===top && fixed.scrollTop===0;
        """)
        paused=queue.paused
        try:
            queue.action(dict(op='pause',paused=not paused))
            until(lambda:js("return $('helperState').textContent.includes('Queue paused')")!=paused)
            assert active('minimum') and js("return $('minimum').value==='8641'")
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
        assert js("return $('settingsDownloads').open && !$('settingsPerformance').open")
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
        for tab in ('done','work','settings','videos'):
            click(tab)
            if js("return $('wide').checked"):
                click('sizing')
            for expanded in (True,False):
                click('sizing')
                until(lambda:queue.config['wide']==expanded)
                states=js("""return [...root.querySelectorAll('details:not([name="reviewEditor"])')]
                    .filter(d=>!d.closest('[hidden]'))
                    .map(d=>[d.id||d.className,d.open])""")
                assert states and all(value==expanded for _,value in states),(tab,states)
                if tab=='done':
                    assert {'historyControls','queueMaintenance'}<=dict(states).keys()
                if tab=='videos':
                    assert 'detection' in dict(states),states
                    # Show details leaves the editors closed. Hide details preserves the one opened via Actions.
                    if expanded:
                        assert js("return !$('options').open && !$('reviewTags').open")
                        click('editFilename')
                    assert js("return $('options').open && $('patternFields').checkVisibility()")
                    if not expanded:
                        click_node('#options > summary')
                if expanded and tab in ('settings','videos'):
                    field='embeddingMode' if tab=='settings' else 'patternFields'
                    js(f"$('{field}').scrollIntoView({{block:'center'}})")
                    capture('dropdown-'+field,'#'+field)
        print('PASS · Show and Hide details cover all four tabs and leave review editors unchanged')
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
            const field=$('maxReview'), group=$('settingsPerformance');
            return [ $('settings').textContent, group.firstElementChild.firstChild.textContent,
                field.closest('details').firstElementChild.textContent,
                field.labels[0].textContent.trim() ].join(' → ');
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
        assert f'id="{name}Summary"' in source, name

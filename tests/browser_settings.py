"""Settings accessibility and draft persistence checks for the Firefox suite."""
from pathlib import Path


SECTIONS = ('settingsDownloads', 'settingsFolders', 'settingsDuplicates', 'settingsTags',
            'settingsAppearance', 'settingsPerformance', 'settingsPrivacy')


def check_settings(js, click, click_node, request, queue, until, capture):
    """Run on an open, connected panel backed by a disposable queue."""
    original = {key: queue.config[key] for key in ('minimum', 'showThumbnails', 'wide', 'removeOlderCopies', 'rights')}

    def type_value(name, value):
        field = js(f"return $('{name}');")
        element = '/element/'+next(iter(field.values()))
        request(element+'/clear', {})
        request(element+'/value', {'text': value})

    def active(name):
        return js(f"return root.activeElement===$('{name}')")

    click('settings')
    try:
        assert js("return $('settingsGroups').children.length")==len(SECTIONS)
        assert js("return !$('settingsStatus').hidden && !$('permission').hidden")
        assert js("return !$('settingsPerformance').open && !$('settingsAppearance').open")
        assert js("return $('connection').open") is not original['rights']
        assert js("return $('connection').contains($('rights')) && $('connection').contains($('location'))")
        if not original['rights']:
            click('rights')
            until(lambda:queue.config['rights'] and js("return $('saved').textContent==='Saved'"))
        if js("return $('connection').open"):
            click_node('#connection > summary')
        click_node('#settingsDuplicates > summary')
        click('removeOlderCopies')
        until(lambda:queue.config['removeOlderCopies']!=original['removeOlderCopies'])
        click_node('#settingsDuplicates > summary')
        assert js("return !$('connection').open && $('online').textContent==='Connected'")
        click_node('#settingsDownloads > summary')
        type_value('minimum', '8641')
        until(lambda:js("return $('minimum').getAttribute('aria-invalid')==='true' && "
                        "$('minimumError').textContent.includes('1 to 8640')"))
        assert queue.config['minimum']==original['minimum']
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
                states=js("""return [...root.querySelectorAll('details')].filter(d=>!d.closest('[hidden]'))
                    .map(d=>[d.id||d.className,d.open])""")
                assert states and all(value==expanded for _,value in states),(tab,states)
                if tab=='done':
                    assert {'historyControls','queueMaintenance'}<=dict(states).keys()
                if expanded and tab in ('settings','videos'):
                    field='embeddingMode' if tab=='settings' else 'patternFields'
                    js(f"$('{field}').scrollIntoView({{block:'center'}})")
                    capture('dropdown-'+field,'#'+field)
        print('PASS · Show and Hide details cover visible and nested sections on all four tabs')
        print('PASS · Firefox settings folds, shortcut keyboard focus and isolated autosave')
    finally:
        queue.action(dict(op='settings', **original))


if __name__ == '__main__':
    # A lightweight preflight for the native disclosures without starting Firefox.
    source = (Path(__file__).resolve().parents[1]/'pocket.template.js').read_text()
    for name in SECTIONS:
        assert f'<details id="{name}"' in source, name
        assert f'id="{name}Summary"' in source, name

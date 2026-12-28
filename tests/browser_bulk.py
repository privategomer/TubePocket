"""Exercise independent review selections through Firefox and real queue admission."""
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

import pocket


def check_bulk_review(js, click, click_node, web, request, url, tmp, until):
    previous = web.queue
    archive = tmp/'Measured'
    output = tmp/'Upgrade destinations'
    archive.mkdir()
    for folder in ('Concerts', 'Solo'):
        (output/folder).mkdir(parents=True)
    pages = {f'https://example.org/watch/performance-{i}': f'Performance {chr(65+i)}' for i in range(21)}
    titles = list(pages.values())
    for title in titles[:20]:
        (archive/(title+'.mp4')).write_bytes(b'original')
    queue = pocket.Queue(output)
    # The last video has no disk match. The first has conflicting history.
    for i, height in [(0, 1080), (20, 720)]:
        digest = hashlib.sha256((list(pages)[i]+'\n').encode()).hexdigest()[:61]
        queue.records['web'+digest] = [1]
        queue.details['web'+digest] = [dict(verifiedQuality=height, sourceId='src'+digest)]
    state = queue.action(dict(op='settings', rights=True, pattern='{title} [{quality}]'))
    queue.action(dict(op='settings', routeVersion=state['routeVersion'], tagRoutes=[
        dict(tag='music', folder='Concerts'), dict(tag='solo', folder='Solo')]))
    queue.action(dict(op='pause', paused=True))
    queue.action(dict(op='comparisonFolder', path=str(archive), approved=True, add=True))

    def page(client, address, *args, **kwargs):
        title = pages[address]
        tags = ['music', 'Solo', 'type=solo']
        if title in titles[:12]:
            tags.append('solo')
        meta = {'@type':'VideoObject', 'url':address, 'name':title, 'keywords':tags}
        files = [dict(videoUrl=f'https://media.example.org/performance-{title[-1]}-{h}p.mp4', quality=h)
                 for h in (1080,720)]
        return (f'<link rel="canonical" href="{address}">'
                '<script type="application/ld+json">'+json.dumps(meta)+'</script>'
                '<script>var playerConfig='+json.dumps(dict(mediaDefinitions=files))+'</script>')

    def measure(root, hit, info):
        assert Path(hit.name).stem in titles[:20]
        return dict(quality=720, width=1280, height=720, durationSeconds=1, container='mp4',
                    tracks=[], chapters=0, exact=False, blocked='', tagIssue=''), [], {}

    def edit(form, mode, tags):
        selector = json.dumps(form)
        until(lambda:js(f"return !!root.querySelector({selector}+' textarea')"))
        js(f"""const form=root.querySelector({selector});
            form.querySelector('select').value='{mode}';
            form.querySelector('textarea').value={json.dumps(tags)}""")
        click_node(form+' .tagActions button:first-of-type')
        until(lambda:js(f"return !!root.querySelector({selector}+' [role=status]').textContent"))

    def conflicts():
        return js("return $('resolveConflicts').hidden ? '' : $('resolveConflicts').textContent")

    web.queue = queue
    try:
        with patch.object(pocket.discovery, 'read', side_effect=page), patch.object(pocket, 'read_copy', side_effect=measure):
            request('/url', {'url':url+'/web/provider-bulk#'+quote('https://example.org/home',safe='')})
            until(lambda:js("return typeof window.openPocket==='function'"))
            js("window.openPocket()")
            until(lambda:js("return root && $('rights').checked && !$('pasteGroup').disabled"))
            js(f'window.prompt=()=>{json.dumps(chr(10).join(pages))}')
            click('pasteGroup')
            until(lambda:js("return $('results').children.length===21 && !$('pasteGroup').disabled"), 50)
            until(lambda:'(12)' in conflicts())
            # A lower picker choice must not lower the target or its filename.
            quality = '.quality select[aria-label="Download quality for Performance A"]'
            click_node(quality+' option[value="720"]')
            until(lambda:js(f"""const q=root.querySelector('{quality}');return !q.disabled && q.value==='720'"""))
            click('all')
            if js("return $('all').checked"):
                click('all')
            item = f'#results article:has({quality}) .itemTagEditor'
            click_node(item+' summary')
            edit(item, 'replace', 'music\nsolo\nSolo\ntype=solo\nindividual')
            click_node('#reviewTags summary')
            edit('#reviewTagForm', 'remove', 'solo\ntype=other')
            until(lambda:not conflicts())
            assert js("return $('reviewTagForm').querySelector('[role=status]').textContent.includes('12 videos')")
            assert js(f"return [...root.querySelectorAll({json.dumps(item+' .tagText')})].map(t=>t.textContent)")==[
                'music','Solo','individual','type=solo']
            assert js("return [...$('results').querySelectorAll('small.routePath')].every(n=>n.textContent.endsWith('/Concerts'))")
            click('resetTags')
            until(lambda:'(12)' in conflicts())
            assert js(f"return [...root.querySelectorAll({json.dumps(item+' .tagText')})].some(t=>t.textContent==='solo')")
            click('resolveConflicts')
            assert js("return root.querySelectorAll('.routeMember input:checked').length===12")
            click_node('.routeMember:last-child input')
            click_node('.routeGroup option[value="0"]')
            click('applyDestinations')
            until(lambda:'(1)' in conflicts())
            click_node('#results article:has([aria-label="Download quality for Performance L"]) .routeChoice:last-child')
            until(lambda:not conflicts())
            until(lambda:js("return $('results').querySelectorAll('.candidateEntry').length===20"))
            click('checkDuplicates')
            until(lambda:js("return $('bulkProgress').textContent.includes('20 of 20') && $('cancelDuplicateChecks').hidden"))
            click('reviewMatches')
            assert js("return root.querySelectorAll('.matchPick input:checked').length===20")
            click_node('.matchPick:nth-last-child(1) input')
            click_node('.matchPick:nth-last-child(2) input')
            click('confirmMatches')
            click('filterUpgrades')
            assert js("return $('save').textContent")=='Review upgrades (19)'
            click('save')
            assert js("return root.querySelectorAll('.bulkVideo input:checked').length===19")
            assert js("return root.querySelector('.bulkDialog').textContent.includes('Performance A [1080p].mp4')")
            click_node('.bulkDialog fieldset:nth-of-type(19) .bulkVideo input')
            assert js("return root.querySelector('.bulkDialog').textContent.includes('18 copies selected for removal')")
            click('queueBulkUpgrades')
            until(lambda:js("return root.querySelector('.bulkDialog').textContent.includes('Queued 18 of 18')"), 40)
            assert [job['title'] for job in queue.waiting]==titles[:18]
            for i, job in enumerate(queue.waiting):
                assert job['height']==1080 and job['removeCopies']
                assert [Path(c.path).stem for c in job['upgradeCopies']]==[titles[i]]
                assert job['location']['path']==str(output/('Solo' if i==11 else 'Concerts'))
            click_node('.bulkDialog .actionRow button:first-child')
            assert js("return $('results').children.length") == 3
            click('save')
            assert js("return root.querySelector('.bulkDialog').textContent.includes('0 copies selected for removal')")
            click('queueBulkUpgrades')
            until(lambda:len(queue.waiting)==19)
            last = queue.waiting[-1]
            assert last['title']==titles[-1] and last['decision']['mode']=='upgrade'
            assert 'upgradeCopies' not in last and not last.get('removeCopies')
            assert all((archive/(title+'.mp4')).read_bytes()==b'original' for title in titles[:20])
    finally:
        web.queue = previous
    print('PASS · 11 grouped routes and one individual, exact tag removal and reset, 18 of 20 upgrades and history only')

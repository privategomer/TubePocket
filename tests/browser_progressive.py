"""Exercise the paired script and real admission while another page is pending."""
import json
from urllib.parse import quote
from unittest.mock import patch

import pocket


def check_progressive(js, click, click_node, web, request, url, tmp, until):
    previous = web.queue
    library = tmp/'Progressive'
    (library/'Music').mkdir(parents=True)
    archive = tmp/'Empty archive'
    archive.mkdir()
    queue = pocket.Queue(library)
    status = queue.action(dict(op='settings',rights=True,reviewDelayMs=250))
    queue.action(dict(op='settings',routeVersion=status['routeVersion'],
                      tagRoutes=[dict(tag='music',folder='Music')]))
    queue.action(dict(op='comparisonFolder',approved=True,path=str(archive),add=True))
    queue.action(dict(op='pause',paused=True))
    pages = [f'https://example.org/watch/fixture-{i}' for i in range(3)]
    calls = []
    tags = ['music']

    def lookup(client, address, *args, **kwargs):
        index = pages.index(address)
        calls.append(index)
        if index==2 and calls.count(index)<=2:
            raise pocket.Problem('Fixture timeout',reason='request_timeout')
        info = {'@type':'VideoObject','url':address,'name':f'Fixture {index}','keywords':tags}
        files = [dict(videoUrl=f'https://media.example.org/demo-{index}-{height}p.mp4',quality=height)
                 for height in (1080,720)]
        return (f'<link rel="canonical" href="{address}">'
                '<script type="application/ld+json">'+json.dumps(info)+'</script>'
                '<script>var playerConfig='+json.dumps(dict(mediaDefinitions=files))+'</script>')

    web.queue = queue
    try:
        with patch.object(pocket.discovery,'read',side_effect=lookup):
            request('/url',{'url':url+'/web/provider-progressive#'+quote('https://example.org/home',safe='')})
            until(lambda:js("return typeof window.openPocket==='function'"))
            js("window.openPocket()")
            until(lambda:js("return root && $('rights').checked && !$('pasteGroup').disabled"))
            js(f'window.prompt=()=>{json.dumps(chr(10).join(pages))};window.holdPage={json.dumps(pages[0])}')
            click('pasteGroup')
            until(lambda:js("return !!window.finishPage && !$('save').disabled && $('save').textContent==='Download 1 ready'"))
            assert js("return $('results').querySelector('article').textContent.includes('Fixture 1')")
            click_node('#results .quality option[value="720"]')
            until(lambda:js("""const pick=$('results').querySelector('.quality select');
                return pick?.value==='720' && !pick.disabled && !$('save').disabled"""))
            js("window.deferSubmit=true")
            click('save')
            until(lambda:js("return !!window.finishSubmit"))
            assert len(queue.waiting)==1 and queue.waiting[0]['info']['title']=='Fixture 1'
            assert queue.waiting[0]['location']['path']==str(library/'Music')
            assert queue.waiting[0]['height']==720 and queue.waiting[0]['fixedQuality']
            until(lambda:calls.count(2)==2)
            js("window.finishPage()")
            until(lambda:js("return $('results').querySelectorAll('article').length===3"))
            assert js("return $('save').disabled && $('results').querySelector('article').textContent.includes('Fixture 0')")
            js("window.finishSubmit()")
            until(lambda:js("return !$('pasteGroup').disabled && $('results').querySelectorAll('article').length===2"))
            assert js("return !$('videoList').hidden && !!$('results').querySelector('.retrySource')")
            assert calls.count(2)==2
            click_node('.retrySource')
            until(lambda:js("return !$('results').querySelector('.retrySource') && $('results').textContent.includes('Fixture 2')"))
            assert calls.count(2)==3 and len(queue.waiting)==1
            assert js("return [...$('results').querySelectorAll('article .item input')].map(n=>n.checked)")==[True,False]
            print('PASS · early routed admission, one retry, late source order and receipt, explicit card retry')
            # A delayed source joins the review, but cannot join an existing request.
            tags.append('other')
            (library/'Other').mkdir()
            for cancel in (True, False):
                request('/url',{'url':url+'/blank'})
                web.queue = queue = pocket.Queue(library)
                status = queue.action(dict(op='settings',rights=True,reviewDelayMs=250))
                queue.action(dict(op='settings',routeVersion=status['routeVersion'],
                    tagRoutes=[dict(tag='music',folder='Music'),dict(tag='other',folder='Other')]))
                queue.action(dict(op='pause',paused=True))
                request('/url',{'url':url+'/web/provider-progressive#'+quote('https://example.org/home',safe='')})
                until(lambda:js("return typeof window.openPocket==='function'"))
                js("window.openPocket()")
                until(lambda:js("return root && $('rights').checked && !$('pasteGroup').disabled"))
                js(f'window.prompt=()=>{json.dumps(chr(10).join(pages[:2]))};window.holdPage={json.dumps(pages[0])}')
                click('pasteGroup')
                until(lambda:js("""return !!window.finishPage && !$('save').disabled &&
                    $('count').textContent.includes('1 selected')"""))
                click('save')
                until(lambda:js("return $('progressText').textContent.includes('Download requested')"))
                if cancel:
                    click('cancelRequest')
                    until(lambda:js("return $('cancelRequest').hidden"))
                js("window.finishPage()")
                until(lambda:js("""return !$('pasteGroup').disabled && !$('progressAction').disabled &&
                    $('results').querySelectorAll('article').length===2"""))
                count = 2 if cancel else 1
                assert js("return $('progressAction').textContent")==f'Resolve destinations ({count})'
                click('progressAction')
                click_node('.routeGroup option[value="0"]')
                click('applyDestinations')
                if cancel:
                    until(lambda:js("return !$('save').disabled && $('progressNotice').hidden"))
                    assert not queue.waiting
                else:
                    until(lambda:len(queue.waiting)==1)
                    click('work')
                    until(lambda:js("return $('entries').checkVisibility() && $('entries').textContent.includes('Fixture 1')"))
                    click('videos')
                    until(lambda:js("return $('cancelRequest').hidden && $('results').querySelectorAll('article').length===1"))
                    assert js("return $('results').textContent.includes('Fixture 0')")
                    assert queue.waiting[0]['info']['title']=='Fixture 1'
                    assert js("return submits")==1
            print('PASS · cancelling pending downloads, scoped destination conflicts and exactly one frozen submission')
    finally:
        request('/url',{'url':url+'/blank'})
        web.queue = previous

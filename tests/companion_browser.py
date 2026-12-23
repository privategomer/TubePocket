"""Exercise the packaged add-on and paired Paste links review in disposable Firefox."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import time

from browser_check import Fixture, pocket
from companion.build import package

HOST = 'companion.example.org'
SITE = 'https://' + HOST
FIRST = SITE + '/web/history?id=42'
SECOND = SITE + '/web/history?id=43'


def wait(probe):
    end = time.monotonic() + 12
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(.05)
    raise AssertionError(f'Browser condition timed out at line {probe.__code__.co_firstlineno}')


@contextmanager
def site(tmp):
    # Serve a single synthetic default-port HTTPS origin without external DNS or sockets.
    cert, key = tmp / 'public.pem', tmp / 'private.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=' + HOST, '-addext', 'subjectAltName=DNS:' + HOST, '-out', cert,
                    '-keyout', key], check=True, stderr=subprocess.DEVNULL)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            if self.path != HOST + ':443':
                self.send_error(403)
                return
            self.send_response_only(200)
            self.end_headers()
            with tls.wrap_socket(self.connection, server_side=True) as stream:
                Fixture(stream, self.client_address, self.server)

    with ThreadingHTTPServer(('127.0.0.1', 0), Proxy) as web:
        web.requests = []
        web.key = 'a' * 64
        pocket.HOST = HOST
        web.queue = pocket.Queue(tmp/'library', prefs=tmp/'settings.json')
        web.queue.action(dict(op='settings', rights=True))
        web.queue.action(dict(op='pause', paused=True))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        try:
            yield web
        finally:
            web.shutdown()


@contextmanager
def firefox(tmp, proxy_port):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(['geckodriver', '--port', str(port), '--profile-root', str(tmp),
                                '--allow-system-access'], stdout=subprocess.DEVNULL)
    session = ''

    def request(path, data=None, method=None):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=20)
        try:
            connection.request(method or ('GET' if data is None else 'POST'), session + path,
                               json.dumps(data) if data is not None else None, {'Content-Type': 'application/json'})
            response = connection.getresponse()
            result = json.load(response)['value']
            if response.status >= 400:
                raise RuntimeError(str(result)[:500])
            return result
        finally:
            connection.close()

    def ready():
        try:
            return request('/status')['ready']
        except ConnectionRefusedError:
            return False

    try:
        wait(ready)
        prefs = {'network.proxy.type': 1, 'network.proxy.no_proxies_on': '', 'network.prefetch-next': False}
        for scheme in ('http', 'ssl'):
            prefs['network.proxy.' + scheme] = '127.0.0.1'
            prefs['network.proxy.' + scheme + '_port'] = proxy_port
        caps = {'browserName': 'firefox', 'acceptInsecureCerts': True,
                'moz:firefoxOptions': {'args': ['-headless'], 'prefs': prefs}}
        result = request('/session', {'capabilities': {'alwaysMatch': caps}})
        session = '/session/' + result['sessionId']
        print('Firefox', result['capabilities']['browserVersion'], flush=True)
        yield request
    finally:
        try:
            if session:
                request('', method='DELETE')
        finally:
            process.terminate()
            process.wait(timeout=10)


def exercise(request, web, tmp):
    submissions = []
    dispatch = web.queue.action

    def observe(message):
        if message.get('op') == 'submit':
            submissions.append(message)
        return dispatch(message)

    web.queue.action = observe

    def js(script, *args):
        return request('/execute/sync', {'script': script, 'args': args})

    def async_js(expression, *args):
        return request('/execute/async', {'script': 'const done=arguments[arguments.length-1];'
            '(async()=>{' + expression + '})().then(done,e=>done({error:String(e)}))', 'args': args})

    @contextmanager
    def chrome():
        request('/moz/context', {'context': 'chrome'})
        try:
            yield
        finally:
            request('/moz/context', {'context': 'content'})

    def click(node):
        request('/element/' + next(iter(node.values())) + '/click', {})

    def query(selector):
        return js('return document.querySelector(arguments[0])', selector)

    def status():
        return js("return document.querySelector('#status').textContent")

    def consent(allow):
        click(query('#grant'))
        with chrome():
            control = wait(lambda: js("""const p=window.PopupNotifications.panel, n=p.firstElementChild;
                if(p.state==='open' && n?.getAttribute('popupid')==='addon-webext-permissions'){
                  const b=arguments[0]?n.button:n.secondaryButton;return !b.disabled && b}""", allow))
            js('arguments[0].click()', control)

    archive = tmp / 'tabs.zip'
    archive.write_bytes(package())
    addon = request('/moz/addon/install', {'path': str(archive), 'temporary': True})
    with chrome():
        panel = js("return WebExtensionPolicy.getByID(arguments[0]).getURL('/panel.html')", addon)
        js("""const id=arguments[0].toLowerCase().replace(/[^a-z0-9_-]/g,'_')+'-browser-action';
            CustomizableUI.addWidgetToArea(id,CustomizableUI.AREA_NAVBAR)""", addon)
        wait(lambda: js("""const widget=document.getElementById(arguments[0].toLowerCase()
            .replace(/[^a-z0-9_-]/g,'_')+'-browser-action');
            const button=widget?.querySelector('.unified-extensions-item-action-button') || widget;
            if(button){button.click();return true}""", addon))
    def find_panel():
        for candidate in request('/window/handles'):
            request('/window', {'handle': candidate})
            if js('return location.href') == panel:
                return candidate
    handle = wait(find_panel)
    wait(lambda: 'Allow tab access' in status())
    consent(False)
    wait(lambda: 'denied' in status())
    assert not query('article') and js("return document.getElementById('copy').disabled")
    consent(True)
    wait(lambda: 'eligible tabs' in status())
    print('PASS · packaged manifest and native denial and grant', flush=True)

    def extension(body, *args):
        result = async_js('const api=window.browser;' + body, *args)
        assert not isinstance(result, dict) or 'error' not in result, result
        return result

    data = extension("""
        const own=(await api.tabs.getCurrent()).windowId;
        const other=(await api.windows.create({url:'about:blank',focused:false})).id;
        const cold=(windowId,url)=>api.tabs.create({windowId,url,active:false,discarded:true,title:'Sample page'});
        const a=await cold(own,arguments[0]), b=await cold(own,arguments[1]);
        const group=await api.tabs.group({tabIds:[a.id,b.id]});
        const duplicate=await cold(own,a.url);
        await cold(own,arguments[2]+'/other-page');
        await cold(own,a.url+'&signature=123');
        const loaded=await api.tabs.create({windowId:other,url:arguments[2]+'/web/empty',active:true});
        return {a:a.id,b:b.id,own,other,duplicate:duplicate.id,loaded:loaded.id,group};
    """, FIRST, SECOND, SITE)
    def back():
        request('/window', {'handle': handle})

    def refresh(count):
        click(query('#refresh'))
        wait(lambda: status().startswith(str(count) + ' eligible tabs'))

    def row(url, selector):
        return js("""const row=[...document.querySelectorAll('article')].find(n=>
            n.querySelector('small').textContent.endsWith(' · '+arguments[0]));
            return row?.querySelector(arguments[1])""", url, selector)

    def clipboard():
        click(query('#copy'))
        wait(lambda: status().startswith('Copied.'))
        js("document.querySelector('#reader')?.remove(); const n=document.createElement('textarea');"
           "n.id='reader';document.body.append(n);n.focus()")
        request('/actions', {'actions': [{'type': 'key', 'id': 'keys', 'actions': [
            {'type': 'keyDown', 'value': '\ue009'}, {'type': 'keyDown', 'value': 'v'},
            {'type': 'keyUp', 'value': 'v'}, {'type': 'keyUp', 'value': '\ue009'}]}]})
        return js("return document.querySelector('#reader').value")

    with chrome():
        js("window.gBrowser.tabGroups[0].collapsed=true")
        assert js("return window.gBrowser.tabGroups[0].collapsed")
        js("window.OpenBrowserWindow({private:true})")
        private_window = """[...Services.wm.getEnumerator('navigator:browser')].find(w=>
            w.gBrowserInit?.delayedStartupFinished && w.PrivateBrowsingUtils.isWindowPrivate(w))"""
        wait(lambda: js("return !!" + private_window))
        js("const w=" + private_window + ";w.gBrowser.addTab(arguments[0],{triggeringPrincipal:"
           "Services.scriptSecurityManager.getSystemPrincipal()})", SITE + '/private')
        private = wait(lambda: js("const w=" + private_window + """;const tab=w.gBrowser.tabs.find(
            t=>t.linkedBrowser.currentURI.spec===arguments[0]);if(!tab)return null;
            const api=ChromeUtils.importESModule('resource://gre/modules/ExtensionParent.sys.mjs')
              .ExtensionParent.apiManager.global;
            return {id:api.tabTracker.getId(tab),windowId:api.windowTracker.getId(w),url:arguments[0]}""",
            SITE + '/private'))
    back()
    refresh(5)
    assert js("return document.querySelectorAll('section').length===2 && "
              "[...document.querySelectorAll('small')].filter(n=>n.textContent.startsWith('Discarded')).length===4")
    assert not row(private['url'], 'button')
    unsafe = [FIRST+'#part', FIRST+'&id=1', FIRST+'&token=hidden', SITE+'/file.mp4', SITE+'/signed/key',
              'https://user@companion.example.org/page', 'https://office.local./', 'https://a_b.example.org/']
    assert all(pocket.source_address(url) is None for url in unsafe)
    assert js("""return arguments[0].every(url=>!window.eligible({incognito:false,url}))""",
              unsafe + ['http://127.0.0.1/page'])
    ordered = FIRST+'&lang=en&page=2'
    assert pocket.source_address(ordered) and js('return window.pageAddress(arguments[0])', ordered)
    js("window.run(t=>window.focusRow(arguments[0],t))", private)
    wait(lambda: 'moved' in status())
    click(row(FIRST, 'input'))
    assert clipboard() == FIRST, 'individual selection'
    group = js("return [...document.querySelectorAll('h3')].find(n=>n.textContent.startsWith('Group')).querySelector('input')")
    click(group)
    assert clipboard() == FIRST + '\n' + SECOND, 'group selection'
    click(query('h2 input'))
    assert clipboard() == FIRST + '\n' + SECOND + '\n' + SITE + '/other-page', 'window selection'
    click(row(SITE + '/other-page', 'input'))
    pasted = clipboard()
    assert pasted == FIRST + '\n' + SECOND, 'window selection and duplicate order'
    assert not any(path.startswith('/web/history') for path in web.requests), 'inventory loaded a page'
    click(row(FIRST, 'button:last-child'))
    wait(lambda: 'already open' in status())
    # Exercise both privacy checks even when Firefox itself hides private tabs.
    assert js("""return !window.eligible({incognito:true,url:arguments[0]})""", FIRST), 'private tab guard'
    assert async_js("""const original=browser.windows.getAll;
        browser.windows.getAll=async()=>[{incognito:true,tabs:[{incognito:false,url:arguments[0]}]}];
        try{return (await window.normalTabs()).length===0}finally{browser.windows.getAll=original}""", FIRST), 'private window guard'
    print('PASS · private exclusion, collapsed group, overlapping selection and exact clipboard', flush=True)

    review_handle = request('/window/new', {'type': 'tab'})['handle']
    request('/window', {'handle': review_handle})
    request('/url', {'url': SITE + '/web/empty'})
    wait(lambda: js('return !!window.openPocket'))
    js('window.openPocket()')
    root = "document.documentElement.lastElementChild.shadowRoot"
    def review(selector):
        return js('return '+root+'.querySelector(arguments[0])', selector)
    wait(lambda: js('return '+root+"?.getElementById('online')?.textContent.startsWith('Connected')"))
    click(review('#pasteGroup'))
    request('/alert/text', {'text': pasted})
    request('/alert/accept', {})
    wait(lambda: js('return '+root+".getElementById('save').textContent==='Download 2'"))
    assert js('return '+root+".getElementById('results').textContent.includes('Saved source 42') && "
              +root+".getElementById('results').textContent.includes('Saved source 43')")
    assert not submissions and not web.queue.waiting
    click(review('#results input'))
    click(review('#save'))
    wait(lambda: len(web.queue.waiting) == 1)
    assert len(submissions) == 1 and submissions[0]['approved'] is True
    assert [item['info']['sourcePage'] for item in submissions[0]['rows']] == [SECOND]
    assert web.queue.waiting[0]['info']['sourcePage'] == SECOND
    request('/window', method='DELETE')
    back()
    print('PASS · copied query variants in Paste links and one chosen paired submission', flush=True)

    extension('await api.tabs.move(arguments[0],{windowId:arguments[1],index:-1})', data['a'], data['other'])
    js("document.querySelector('#status').textContent=''")
    click(row(FIRST, 'button'))
    wait(lambda: 'moved' in status())
    assert extension("const tab=await api.tabs.get(arguments[0]);return tab.discarded && !tab.active", data['a'])
    js("document.querySelector('#status').textContent=''")
    click(query('#copy'))
    wait(lambda: 'moved' in status())
    extension('await api.tabs.update(arguments[0],{url:arguments[1]})', data['b'], SITE+'/replaced')
    wait(lambda: '/replaced' in web.requests)
    js("document.querySelector('#status').textContent=''")
    click(row(SECOND, 'button'))
    wait(lambda: 'moved' in status())
    refresh(5)
    expected_window = js("return Number(arguments[0].closest('section').querySelector('h2').textContent.split(' ')[1])",
                         row(FIRST, 'button'))
    expected_tab = data['duplicate'] if expected_window == data['own'] else data['a']
    click(row(FIRST, 'button'))
    wait(lambda: '/web/history?id=42' in web.requests[web.requests.index('/replaced')+1:])
    wait(lambda: extension("return (await api.tabs.get(arguments[0])).active && "
                           "(await api.windows.get(arguments[1])).focused", expected_tab, expected_window))
    back()
    extension('await api.tabs.remove([arguments[0],arguments[1]])', data['a'], data['duplicate'])
    click(row(FIRST, 'button'))
    wait(lambda: 'moved' in status())
    before = web.requests.count('/web/history?id=42')
    click(row(FIRST, 'button:last-child'))
    wait(lambda: web.requests.count('/web/history?id=42') == before+1)
    back()
    print('PASS · stale move, navigation, closure, exact focus and explicit reopen', flush=True)

    refresh(4)
    click(row(FIRST, 'input'))
    js("Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>Promise.reject(Error())}})")
    click(query('#copy'))
    wait(lambda: 'Ctrl+C' in status())
    assert js("return document.getElementById('output').value") == FIRST
    fallback_handle = request('/window/new', {'type': 'tab'})['handle']
    request('/window', {'handle': fallback_handle})
    request('/url', {'url': panel})
    wait(lambda: row(FIRST, 'input'))
    js("Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>Promise.reject(Error())}})")
    click(row(FIRST, 'input'))
    click(query('#copy'))
    wait(lambda: 'Ctrl+C' in status())
    assert js("return document.getElementById('output').value") == FIRST
    back()
    # Suspend a completed inventory read until Firefox has delivered the removal event.
    js("""const read=window.normalTabs;window.normalTabs=async()=>{
        const snapshot=await read();await new Promise(resolve=>window.releaseRead=resolve);return snapshot}""")
    js("window.pendingRefresh=document.querySelector('#refresh').onclick()")
    wait(lambda: js('return !!window.releaseRead'))
    with chrome():
        js("window.BrowserAddonUI.openAddonsMgr('addons://detail/'+encodeURIComponent(arguments[0]))", addon)
    def manager():
        for candidate in request('/window/handles'):
            request('/window', {'handle': candidate})
            if js('return location.href') == 'about:addons':
                return True
    wait(manager)
    click(wait(lambda: query('button[name=permissions]')))
    click(wait(lambda: query('moz-toggle[permission-key=tabs]')))
    request('/window', {'handle': fallback_handle})
    wait(lambda: 'revoked' in status())
    assert js("return document.querySelector('#manual').hidden && document.querySelector('#output').value===''"), 'revoked copy'
    back()
    wait(lambda: 'revoked' in status())
    assert js("window.syncControls();return !document.querySelector('article') && document.querySelector('#copy').disabled && "
              "document.querySelector('#output').value===''"), 'revoke cleared rows and selection'
    # Regrant before the old read finishes. Its result must still belong to the old grant.
    js("window.normalTabs=async()=>[]")
    consent(True)
    wait(lambda: status().startswith('0 eligible'))
    js('window.releaseRead()')
    assert async_js("await window.pendingRefresh;return !document.querySelector('article') "
                    "&& document.querySelector('#copy').disabled && !document.querySelector('#output').value")
    print('PASS · manual clipboard and external revoke during inventory', flush=True)

    # Restore a native window snapshot into a new disposable window with fresh live IDs.
    restored = SITE + '/restored?id='
    target = extension("""const win=await api.windows.create({url:'about:blank',focused:false});
        const ids=[];for(const n of [1,2]) ids.push((await api.tabs.create({windowId:win.id,active:false,
          discarded:true,url:arguments[0]+n,title:'Restore sample'})).id);
        await api.tabs.group({tabIds:ids});return win.id""", restored)
    with chrome():
        snapshot = js("""const w=[...Services.wm.getEnumerator('navigator:browser')].find(w=>
            w.gBrowser?.tabGroups?.length && w.gBrowser.tabs.some(t=>t.label==='Restore sample'));
            w.gBrowser.tabGroups[0].collapsed=true;return SessionStore.getWindowState(w)""")
    extension("await api.windows.remove(arguments[0])", target)
    replacement = extension("return (await api.windows.create({url:'about:blank',focused:false})).id")
    with chrome():
        js("""const tracker=ChromeUtils.importESModule('resource://gre/modules/ExtensionParent.sys.mjs')
            .ExtensionParent.apiManager.global.windowTracker;
            const w=[...Services.wm.getEnumerator('navigator:browser')].find(w=>tracker.getId(w)===arguments[0]);
            SessionStore.setWindowState(w,arguments[1],true)""", replacement, snapshot)
        wait(lambda: js("""return [...Services.wm.getEnumerator('navigator:browser')].some(w=>
            w.gBrowser?.tabGroups?.[0]?.collapsed && w.gBrowser.tabs.some(t=>t.label==='Restore sample'))"""))
    back()
    request('/url', {'url': panel})
    wait(lambda: row(restored+'2', 'input'))
    restored_rows = js("""const win=[...document.querySelectorAll('section')].find(s=>
        s.querySelector('h2').textContent==='Window '+arguments[0]);
        return [...win.querySelectorAll('small')].map(n=>n.textContent).filter(text=>
            text.includes(arguments[1]))""", replacement, restored)
    assert sorted(restored_rows) == ['Discarded · '+restored+str(i) for i in (1,2)], restored_rows
    assert not any(path.startswith('/restored') for path in web.requests)
    print('PASS · restored discarded pages inventoried without page loads', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=pocket.ROOT) as directory:
        tmp = Path(directory)
        with site(tmp) as web, firefox(tmp, web.server_port) as request:
            exercise(request, web, tmp)

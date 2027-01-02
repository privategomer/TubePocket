"""Exercise transport failures at the boundary used by automatic recovery."""
import http.client
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import discovery
import hls
import pocket
from test_hls import FakeHTTPS, Response
from test_pocket import batch, row


MEDIA = 'https://media.example.org/name.mp4?token=synthetic'
PAGE = 'https://example.org/video/125'
WAIT = 'Thu, 01 Jan 2032 12:00:00 GMT'


def response(status, body=b'', **headers):
    reply = Response(body, status, **{'Content-Type':'video/mp4', **headers})
    fields = http.client.HTTPMessage()
    for field, value in reply.headers.items():
        fields[field] = value
    reply.headers = fields
    return reply


class RecoveryTransport(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name)/'stage'
        self.job = pocket.validate(row(), pocket.settings(batch()))
        self.job['url'] = MEDIA
        self.connect = Mock()
        self.http = self.connect.return_value
        self.client = hls.Client(self.connect, 'test')

    def transfer(self):
        with patch.object(pocket, 'DirectConnection', self.connect):
            pocket.transfer(self.job, self.path, pocket.Pacer())

    def test_media_and_page_failures_preserve_wait_and_private_address_scope(self):
        calls = {
            'transfer': self.transfer,
            'direct': lambda: pocket.review_direct(self.client, MEDIA),
            'probe': lambda: pocket.probe_resolution(self.client, MEDIA),
            'segment': lambda: self.client.get(MEDIA, stage='video_segment', parent=PAGE, segment=4),
            'page': lambda: pocket.Queue(self.path.parent).discover(self.client, PAGE),
        }
        for name, request in calls.items():
            for code in (401, 403, 429, 503):
                with self.subTest(name=name, code=code):
                    self.http.getresponse.return_value = response(code, **{'Retry-After':WAIT})
                    with self.assertRaises(hls.Problem) as caught:
                        request()
                    error = caught.exception
                    self.assertEqual(error.issue['status'], code)
                    self.assertEqual(error.issue['retryAfter'], WAIT)
                    self.assertEqual(bool(error.issue.get('sourcePageFailed')), name=='page')
                    self.assertNotIn('synthetic', str(error.issue))
                    self.assertNotIn(WAIT, str(error))
                    if name=='segment' and code in (401, 403):
                        self.assertEqual(error.media, (MEDIA, None))
                    if name=='segment':
                        self.assertTrue(hls.retain_prefix(error.issue))

    def test_ignore_oversized_or_multiline_wait_header(self):
        for header in ('1'*129, '60\r\nX-Padding: yes'):
            self.http.getresponse.return_value = Response(b'', 429, **{'Retry-After':header})
            with self.assertRaises(hls.Denied) as caught:
                discovery.read(self.client, PAGE)
            self.assertNotIn('retryAfter', caught.exception.issue)

    def interrupt(self):
        reply = response(200, b'abcdefgh', ETag='"same"')
        reply.read = Mock(side_effect=[b'abc', TimeoutError()])
        self.http.getresponse.return_value = reply
        with self.assertRaisesRegex(hls.Problem, 'interrupted'):
            self.transfer()
        self.assertEqual(self.path.read_bytes(), b'abc')
        self.http.getresponse.return_value = response(206, b'defgh', ETag='"same"',
                                                      **{'Content-Range':'bytes 3-7/8'})

    def test_resuming_after_cooldown_requires_the_original_validator(self):
        self.interrupt()
        self.http.getresponse.side_effect = [
            response(503), response(206,b'defgh',ETag='"changed"',**{'Content-Range':'bytes 3-7/8'})]
        with self.assertRaisesRegex(hls.Problem,'503'):
            self.transfer()
        with self.assertRaisesRegex(hls.Problem,'Range mismatch'):
            self.transfer()
        self.assertEqual(self.path.read_bytes(),b'abc')

    def test_throttle_does_not_consume_range_or_truncate_progress(self):
        self.interrupt()
        final = self.http.getresponse.return_value
        self.http.getresponse.side_effect = [response(429, **{'Retry-After':'70'}), final]
        with self.assertRaises(hls.Denied) as caught:
            self.transfer()
        self.assertEqual(caught.exception.issue.get('retryAfter'), '70')
        self.assertEqual(self.path.read_bytes(), b'abc')
        self.transfer()
        self.assertEqual(self.path.read_bytes(), b'abcdefgh')
        for call in self.http.request.call_args_list[1:]:
            self.assertEqual(call.kwargs['headers']['If-Range'], '"same"')
            self.assertEqual(call.kwargs['headers']['Range'], 'bytes=3-')

    def test_same_length_substitution_before_or_during_resume_rejects_bytes(self):
        for during in (False, True):
            with self.subTest(during=during):
                self.interrupt()
                replacement = self.path.with_suffix('.changed')
                replacement.write_bytes(b'xyz')
                if during:
                    def swap(*args, **kwargs):
                        replacement.replace(self.path)
                    self.http.request.side_effect = swap
                else:
                    replacement.replace(self.path)
                with self.assertRaisesRegex(hls.Problem, 'Partial file changed'):
                    self.transfer()
                self.assertEqual(self.path.read_bytes(), b'xyz')
                self.assertNotIn('etag', self.job)
                self.path.unlink()
                self.job['received'] = 0

    def test_no_replay_through_changed_redirect_or_playlist(self):
        alias = 'https://example.org/alias.mp4'
        self.job.update(url=alias, allowRedirects=True, refusedUrls={MEDIA})
        self.client.refused_urls = {MEDIA}
        self.http.getresponse.return_value = response(302, Location=MEDIA)
        for request, expected in [(self.transfer, 1),
                                  (lambda: pocket.review_direct(self.client, alias), 1),
                                  (lambda: pocket.probe_resolution(self.client, MEDIA), 0),
                                  (lambda: self.client.get(MEDIA, playlist=True), 0)]:
            self.http.reset_mock()
            with self.assertRaisesRegex(hls.Problem, 'Previously refused'):
                request()
            self.assertEqual(self.http.request.call_count, expected)

    def test_parallel_denials_share_one_failure_and_keep_all_waits(self):
        manifest = 'https://example.org/index.m3u8'
        body = (b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\na.ts\n'
                b'#EXTINF:1,\nb.ts\n#EXTINF:1,\nc.ts\n#EXT-X-ENDLIST\n')
        net = FakeHTTPS({manifest:body})
        client = hls.Client(net, 'test')
        choice, = client.review('test', manifest, 720)
        track, = client.reviewed_tracks
        barrier = threading.Barrier(3, timeout=5)
        def deny(status, wait):
            barrier.wait()
            return response(status, **{'Retry-After':wait})
        for url, code, wait in zip(track.segments, (401, 403, 503), ('10', '20', WAIT)):
            net.files[url] = lambda code=code, wait=wait: deny(code, wait)
        self.job.update(hls=choice, hlsParallel=3, segmentsDone=0)
        with self.assertRaises(hls.Denied) as caught:
            hls.download_track(client, self.job, self.path, pocket.Pacer(), None, track, self.path, 0)
        self.assertCountEqual(caught.exception.retry_after_headers, ['10', '20', WAIT])
        self.assertEqual(caught.exception.refused_media, set(track.segments[:2]))
        self.assertEqual(self.job['received'], 0)
        self.assertFalse(self.path.exists())

    def test_recovery_stops_on_source_list_503_even_with_a_local_fallback(self):
        page = 'https://www.'+discovery.HOSTS['ph']+'/view_video.php?viewkey=abc123'
        html = ('<script>var flashvars_1={"mediaDefinitions":[{"videoUrl":"/sources"}]}</script>'
                '<video class="primary" src="/local-720p.mp4"></video>')
        read = Mock(side_effect=hls.Problem('Unavailable', status=503, retryAfter='77'))
        self.assertTrue(discovery.extract(page, html, read)['sourceListFailed'])
        with self.assertRaises(hls.Problem) as caught:
            discovery.extract(page, html, read, recovery=True)
        self.assertEqual(caught.exception.issue, dict(stage='source_list', status=503, retryAfter='77'))


class RecoveryRequests(unittest.TestCase):
    """Exercise the approved page, parser, direct probe and actual download together."""
    def setUp(self):
        import test_reliability as fixture
        case = fixture.Reliability()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.q = case.q
        self.now = 100
        self.q.monotonic = lambda:self.now
        self.q.random_fraction = lambda:0
        self.q.browser = lambda:True
        self.page = fixture.PAGE
        self.http = Mock()
        self.enterContext(patch.object(pocket,'DirectConnection',return_value=self.http))
        self.enterContext(patch.object(discovery,'fallback',side_effect=lambda client,page,body,result:result))
        self.enterContext(patch.object(pocket,'verify',return_value=dict(width=1920,height=1080,codec_name='h264')))
        case.submit(fixture.row(url=MEDIA,fixed=True))
        self.job, = self.q.waiting
        self.enterContext(patch.object(threading.Thread,'start'))
        self.q.action(dict(op='pause',paused=False))

    def player(self, *, identity=True, height=1080):
        canonical = f'<link rel="canonical" href="{self.page}">' if identity else ''
        video = f'<video class="primary" src="https://cdn.example.org/new-{height}p.mp4"></video>'
        return Response((canonical+video).encode())

    def run_after(self, seconds):
        self.now += seconds
        self.q.tick(self.now)
        self.assertIs(self.q.active.get(self.job['id']),self.job)
        self.q.run(self.job)

    def test_changed_link_after_401_uses_anonymous_approved_page_once(self):
        self.http.getresponse.side_effect = [response(401), self.player(), response(200,b'data'), response(200,b'data')]
        self.run_after(0)
        self.assertEqual(self.http.request.call_count,1)
        self.run_after(30)
        self.assertEqual([c.args for c in self.http.request.call_args_list],[
            ('GET','/name.mp4?token=synthetic'), ('GET','/view_video.php?viewkey=abc123'),
            ('HEAD','/new-1080p.mp4'), ('GET','/new-1080p.mp4')])
        for call in self.http.request.call_args_list:
            self.assertFalse({'Cookie','Origin','Referer','Authorization'} & call.kwargs['headers'].keys())
        self.assertEqual([item['ticket'] for item in self.q.history],[self.job['ticket']])
        self.assertFalse(self.q.site_holds or self.q.waiting or self.q.failed)

    def test_403_without_identity_never_contacts_advertised_media(self):
        self.http.getresponse.side_effect = [response(403), self.player(identity=False)]
        self.run_after(0)
        self.run_after(30)
        self.assertEqual(self.http.request.call_count,2)
        self.assertIn('identity',self.job['state'])
        self.assertFalse(self.q.waiting or self.q.history)

    def test_403_fixed_height_cannot_switch_to_lower_quality(self):
        self.http.getresponse.side_effect = [response(403), self.player(height=720), response(400)]
        self.run_after(0)
        self.run_after(30)
        self.assertEqual(self.http.request.call_count,2)
        self.assertIn(self.job['id'],self.q.failed)
        self.assertFalse(self.q.waiting or self.q.history)

    def test_410_without_corroborated_identity_stops_early(self):
        self.http.getresponse.side_effect = [response(410), self.player(identity=False),
                                             response(200,b'data'), response(200,b'data')]
        self.run_after(0)
        self.run_after(5)
        self.assertEqual(self.http.request.call_count,2)
        self.assertIn('identity',self.job['state'])
        self.assertFalse(self.q.waiting or self.q.history)

    def test_missing_media_honors_item_wait_and_shared_page_pacing(self):
        self.http.getresponse.side_effect = [response(404, **{'Retry-After':'75'}),self.player(),
                                             response(200,b'data'),response(200,b'data')]
        self.run_after(0)
        hold, = self.q.action(dict(op='status'))['providerHolds']
        self.assertEqual((hold['reason'],hold['remainingSeconds']),('missing',75))
        self.assertFalse(self.q.site_holds)
        self.now += 74
        self.q.tick(self.now)
        self.assertFalse(self.q.active)
        self.q.action(dict(op='settings',reviewDelayMs=3000))
        host = pocket.urlsplit(self.page).hostname
        with self.q.guard:
            self.q.admit_page(host)
        self.now += 1
        self.q.tick(self.now)
        self.assertFalse(self.q.active)
        self.assertEqual(self.http.request.call_count,1)
        self.run_after(2)
        self.assertEqual(len(self.q.history),1)
        with self.q.guard, self.assertRaisesRegex(hls.Problem,'same-site lookup delay'):
            self.q.admit_page(host)

    def test_410_can_succeed_on_fourth_lookup(self):
        self.http.getresponse.side_effect = [response(410), *(self.player(height=720) for _ in range(3)),
                                             self.player(), response(200,b'data'), response(200,b'data')]
        for wait in (0,5,10,20,40):
            self.run_after(wait)
        self.assertEqual(self.http.request.call_count,7)
        self.assertEqual([item['ticket'] for item in self.q.history],[self.job['ticket']])

    def test_503_uses_one_approved_check_per_cooldown_and_stops_after_five(self):
        replies = [response(503)]
        for _ in range(4):
            replies.extend((self.player(height=720), response(503)))
        self.http.getresponse.side_effect = replies
        for index, wait in enumerate((0,30,60,120,240),1):
            self.run_after(wait)
            hold, = self.q.action(dict(op='status'))['providerHolds']
            self.assertEqual((hold['attempt'],hold['manual'],hold['reason']),(index,index==5,'unavailable'))
            self.assertEqual(self.http.request.call_count,2*index-1)
        self.assertFalse(self.q.active or self.q.failed)
        self.assertEqual(list(self.q.waiting),[self.job])

    def test_permission_revoked_on_first_chunk_stops_trial_before_next_read(self):
        reply = response(200,b'12',ETag='"fixed"')
        def revoke(size):
            self.q.action(dict(op='settings',rights=False))
            return b'1'
        reply.read = Mock(side_effect=revoke)
        self.http.getresponse.side_effect = [response(429),reply]
        self.run_after(0)
        self.run_after(30)
        reply.read.assert_called_once()
        self.assertIn('Permission changed',self.job['state'])
        self.assertNotIn('partial',self.job)
        self.assertFalse(self.q.history or self.q.waiting)

    def test_permission_revoked_at_redirect_prevents_next_request(self):
        def redirect():
            self.q.action(dict(op='settings',rights=False))
            return response(302,Location='https://other.example.org/redirect.mp4')
        self.http.getresponse.side_effect = redirect
        self.run_after(0)
        self.http.request.assert_called_once()
        self.assertIn('Permission changed',self.job['state'])
        self.assertFalse(self.q.history or self.q.waiting)

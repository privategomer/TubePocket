"""Synthetic queue entries, local media fixtures and a manually advanced scheduler clock."""
from email.utils import formatdate
from unittest import TestCase
from unittest.mock import Mock, patch

import hls
import pocket
from test_hls import FakeHTTPS, Response
import test_reliability as fixture


class SiteRecovery(TestCase):
    def setUp(self):
        self.fixture = fixture.Reliability()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.q = self.fixture.q
        self.now = 1000
        self.q.monotonic = lambda:self.now
        self.q.random_fraction = Mock(return_value=0)
        self.q.action(dict(op='settings',closePolicy='keep',hlsParallel=1))
        self.started = []
        start = self.q.start_job
        def dispatch(job,immediate=False):
            # Claim slots through the real scheduler. Each test controls when
            # the worker receives its response without racing a wall clock.
            with patch.object(pocket.threading.Thread,'start'):
                start(job,immediate)
            self.started.append(job)
        self.q.start_job = dispatch
        for target,value in [('review_direct',None),('verify',dict(width=1920,height=1080,codec_name='h264'))]:
            self.enterContext(patch.object(pocket,target,return_value=value))
        self.q.fetch = lambda job,path,pacer:path.write_bytes(b'complete')

    @staticmethod
    def item(number):
        return fixture.row(fixture.PAGE+str(number),fixture.NEW+'?id='+str(number),fixed=True)

    def resume(self):
        self.q.action(dict(op='pause',paused=False))

    def hold(self):
        holds = self.q.action(dict(op='status'))['providerHolds']
        self.assertEqual(len(holds),1,holds)
        return holds[0]

    def advance(self,seconds):
        self.now += seconds
        self.q.tick(self.now)

    def test_316_hls_refusal_preserves_queue_and_runs_another_provider(self):
        self.q.action(dict(op='settings',maxReview=400))
        base = 'https://cdn.example.org/'
        stream = base+'first.m3u8'
        manifest = b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfirst.ts\n#EXT-X-ENDLIST\n'
        net = FakeHTTPS({stream:manifest,base+'first.ts':lambda:Response(b'',403)})
        self.enterContext(patch.object(pocket,'DirectConnection',net))
        first = self.fixture.queue_stream(stream,fixed=True)
        tickets = self.fixture.submit(*(self.item(i) for i in range(315)))['added']
        originals = [(j['ticket'],j['location'].copy(),list(j['editedTags']),j['height']) for j in self.q.waiting]
        self.resume()
        job, = self.started
        self.q.run(job)
        self.assertEqual(self.q.badge()['waiting'],316)
        self.assertFalse(self.q.failed or self.q.active)
        self.assertEqual(originals,[(j['ticket'],j['location'],j['editedTags'],j['height']) for j in self.q.waiting])
        hold = self.hold()
        self.assertEqual((hold['site'],hold['reason'],hold['attempt'],hold['waiting'],hold['remainingSeconds']),
                         ('ph','refused',1,316,30))
        for op in ('now','solo'):
            with self.assertRaisesRegex(pocket.Problem,'waiting for site'):
                self.q.action(dict(op=op,id=self.q.waiting[1]['id'],ticket=tickets[0]))
        self.q.action(dict(op='next',ticket=tickets[0],id=self.q.waiting[1]['id']))
        extra, = self.fixture.submit(fixture.row('https://other.example.org/video/123',
                                                  'https://media.example.org/extra.mp4'))['added']
        self.assertEqual(self.started[-1]['ticket'],extra)
        self.q.run(self.started[-1])
        self.assertEqual([j['ticket'] for j in self.q.history],[extra])
        self.advance(29)
        self.assertEqual(len(self.started),2)
        self.advance(1)
        self.assertEqual(self.started[-1]['ticket'],first)
        net.files[stream] = manifest.replace(b'first.ts',b'fresh.ts')
        net.files[base+'fresh.ts'] = b'new video'
        replacement = dict(page=fixture.PAGE,identified=True,files=[],streams=[dict(url=stream,height=1080)])
        with patch.object(self.q,'discover',return_value=replacement) as discover, \
             patch.object(hls,'verify'),patch.object(hls,'assemble',side_effect=lambda j,p,*args:p.write_bytes(b'ok')):
            self.q.run(job)
        discover.assert_called_once()
        self.assertEqual(net.requests.count(base+'first.ts'),1)
        self.assertFalse(self.q.site_holds or self.q.failed)
        self.assertEqual([j['ticket'] for j in self.q.history],[first,extra])
        self.assertEqual(self.started[-1]['ticket'],tickets[0])

    def test_refused_unchanged_address_and_three_distinct_videos(self):
        self.fixture.submit(*(self.item(i) for i in range(4)))
        original = list(self.q.waiting)
        self.q.fetch = Mock(side_effect=hls.Denied('Unauthorized',status=401))
        self.resume()
        for index in range(3):
            job = self.started[-1]
            self.assertIs(job,original[index])
            self.q.run(job)
            self.assertEqual(self.hold()['remainingSeconds'],30*2**index)
            self.advance(30*2**index)
            page = job['info']['sourcePage']
            # An identity mismatch on the second video is also an unrecovered refusal.
            result = dict(page=page,identified=index!=1,files=[dict(url=job['url'],height=1080,ext='mp4')],streams=[])
            with patch.object(self.q,'discover',return_value=result) as discover, \
                 patch.object(pocket,'review_direct',side_effect=AssertionError('Refused URL replayed')):
                self.q.run(job)
            discover.assert_called_once()
        self.assertEqual(self.q.fetch.call_count,3)
        self.assertEqual(set(self.q.failed),{job['id'] for job in original[:3]})
        self.assertEqual(list(self.q.waiting),original[3:])
        hold = self.hold()
        self.assertEqual((hold['reason'],hold['manual'],hold['attempt']),('refused',True,3))
        self.assertFalse(self.q.active)

    def test_page_refusal_stops_immediately_and_retains_server_wait(self):
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Media refused',status=403))
        self.q.run(job)
        self.advance(30)
        error = hls.Denied('Public page refused',status=401,retryAfter=formatdate(self.q.clock()+600,usegmt=True))
        with patch.object(pocket.discovery,'read',side_effect=error) as read:
            self.q.run(job)
        read.assert_called_once()
        hold = self.hold()
        self.assertEqual((hold['manual'],hold['reason'],hold['remainingSeconds']),(True,'pageRefused',600))
        with self.assertRaisesRegex(pocket.Problem,'hold changed'):
            self.q.action(dict(op='resumeSite',site='ph',revision='old'))
        self.q.action(dict(op='resumeSite',site='ph',revision=hold['revision']))
        self.assertFalse(self.q.active)
        self.advance(599)
        self.assertFalse(self.q.active)
        self.advance(1)
        self.assertEqual(len(self.q.active),1)

    def test_all_server_cooldowns_fifth_failure_and_reset(self):
        self.q.random_fraction.return_value=1
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429))
        for index,seconds in enumerate((60,120,240,480),1):
            self.q.run(job)
            self.assertFalse(self.q.active)
            hold = self.hold()
            self.assertEqual((hold['attempt'],hold['remainingSeconds'],hold['manual']),(index,seconds,False))
            self.assertEqual(self.hold(),hold)
            self.assertEqual(self.q.random_fraction.call_count,index)
            self.advance(seconds-1)
            self.assertFalse(self.q.active)
            self.advance(1)
            self.assertEqual(list(self.q.active.values()),[job])
        self.q.run(job)
        hold = self.hold()
        self.assertEqual((hold['attempt'],hold['manual'],hold['waiting']),(5,True,2))
        self.assertEqual(self.q.random_fraction.call_count,4)
        self.advance(10000)
        self.assertFalse(self.q.active or self.q.failed)
        self.q.action(dict(op='resumeSite',site='ph',revision=hold['revision']))
        self.q.fetch = lambda job,path,pacer:path.write_bytes(b'complete')
        self.q.run(job)
        self.assertFalse(self.q.site_holds)
        self.assertEqual(len(self.q.history),1)
        self.assertEqual(len(self.q.records[job['id']]),1)

    def test_all_missing_delays_final_success_and_same_site_progress(self):
        self.q.random_fraction.return_value=.5
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Problem('Missing',status=404))
        self.q.run(job)
        other = self.started[-1]
        self.assertIsNot(other,job)
        self.q.fetch = lambda item,path,pacer:path.write_bytes(b'complete')
        self.q.run(other)
        lookups = []
        def discover(client,page):
            lookups.append(page)
            files = [dict(url=fixture.NEW,height=1080,ext='mp4')] if len(lookups)==4 else []
            return dict(page=page,identified=True,files=files,streams=[])
        with patch.object(self.q,'discover',side_effect=discover):
            for index,wait in enumerate((7.5,15,30,60),1):
                hold = self.hold()
                self.assertEqual((hold['reason'],hold['attempt'],hold['remainingSeconds']),
                                 ('missing',index,pocket.math.ceil(wait)))
                self.advance(wait)
                self.assertIs(self.started[-1],job)
                self.q.run(job)
        self.assertEqual(lookups,[job['info']['sourcePage']]*4)
        self.assertFalse(self.q.site_holds or self.q.waiting or self.q.failed)
        self.assertEqual([j['ticket'] for j in self.q.history],[job['ticket'],other['ticket']])

    def test_missing_deadline_includes_expensive_source_check(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Problem('Gone',status=410))
        self.q.run(job)
        self.advance(5)
        def slow_lookup(client,page):
            self.now += 296
            return dict(files=[dict(url=fixture.NEW,height=1080,ext='mp4')],streams=[])
        with patch.object(self.q,'discover',side_effect=slow_lookup) as discover:
            self.q.run(job)
        discover.assert_called_once()
        self.q.fetch.assert_called_once()
        self.assertIn('deadline',job['state'])
        self.assertFalse(self.q.waiting or self.q.active or self.q.history)

    def test_simultaneous_failures_share_one_cooldown_and_one_trial(self):
        self.q.action(dict(op='settings',parallel=2))
        self.fixture.submit(self.item(1),self.item(2),self.item(3))
        self.resume()
        first,second = self.started
        self.q.fetch = Mock(side_effect=[hls.Denied('Rate limited',status=429),
                                        hls.Denied('Rate limited',status=429,retryAfter='95')])
        self.q.run(first)
        self.assertFalse(second['cancel'].is_set())
        self.q.run(second)
        hold = self.hold()
        self.assertEqual((hold['attempt'],hold['remainingSeconds'],hold['waiting']),(1,95,3))
        self.assertEqual(self.q.random_fraction.call_count,1)
        self.advance(95)
        self.assertEqual(list(self.q.active.values()),[first])
        self.q.fetch = Mock(side_effect=hls.Problem('Gone',status=410))
        self.q.run(first)
        self.assertEqual(list(self.q.active.values()),[second])
        self.assertFalse(self.q.may_start(first))

    def test_reservation_retry_releases_site_trial(self):
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=[hls.Denied('Rate limited',status=429),hls.ReservationError('Full')])
        self.q.run(job)
        self.advance(30)
        self.q.run(job)
        self.assertTrue(self.q.paused)
        self.assertFalse(self.q.site_holds['ph'].trial)
        self.assertEqual(self.q.site_holds['ph'].preferred,job['ticket'])
        self.resume()
        self.assertEqual(list(self.q.active.values()),[job])

    def test_transient_missing_source_lookup_continues_with_original_limit(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Problem('Gone',status=410))
        self.q.run(job)
        self.advance(5)
        timeout = hls.Problem('Source lookup timed out',reason='request_timeout',sourcePageFailed=True)
        replacement = dict(files=[dict(url=fixture.NEW,height=1080,ext='mp4')],streams=[])
        with patch.object(self.q,'discover',side_effect=[timeout,replacement]) as lookup:
            self.q.run(job)
            hold = self.hold()
            self.assertEqual((hold['attempt'],hold['remainingSeconds']),(2,10))
            self.q.fetch = lambda item,path,pacer:path.write_bytes(b'complete')
            self.advance(10)
            self.q.run(job)
        self.assertEqual(lookup.call_count,2)
        self.assertEqual(len(self.q.history),1)

    def test_gone_page_after_refused_media_is_one_refused_video(self):
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Refused',status=403))
        self.q.run(job)
        self.advance(30)
        with patch.object(pocket.discovery,'read',side_effect=hls.Problem('Gone',status=404)):
            self.q.run(job)
        hold = self.hold()
        self.assertEqual((hold['manual'],hold['reason'],hold['attempt']),(False,'refused',1))
        self.assertEqual(len(self.q.failed),1)
        self.assertIsNot(self.started[-1],job)

    def test_permission_changes_keep_server_wait_and_revoke_prior_probe(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429,retryAfter='3600'))
        self.q.run(job)
        self.q.action(dict(op='settings',rights=False))
        self.assertIsNone(self.q.site_holds['ph'].trial)
        self.q.action(dict(op='settings',rights=True))
        self.fixture.submit(self.item(2))
        self.q.run(job)
        self.assertIn('Permission changed',job['state'])
        self.assertEqual(self.hold()['remainingSeconds'],3600)
        self.advance(3599)
        self.assertFalse(self.q.active)
        self.advance(1)
        self.assertEqual(len(self.q.active),1)
        self.assertNotIn(job['id'],self.q.active)
        self.q.fetch.assert_called_once()

    def test_manual_retry_must_recheck_refused_address(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Refused',status=401))
        self.q.run(job)
        self.advance(30)
        page=job['info']['sourcePage']
        result=dict(page=page,identified=True,files=[dict(url=job['url'],height=1080,ext='mp4')],streams=[])
        with patch.object(self.q,'discover',return_value=result) as lookup:
            self.q.run(job)
            self.q.action(dict(op='retry',version=3,id=job['id'],ticket=job['ticket']))
            self.assertFalse(self.q.active)
            self.advance(1)  # Manual retries share the existing page lookup delay.
            retry = self.started[-1]
            self.assertNotEqual(job['ticket'],retry['ticket'])
            self.q.run(retry)
        self.assertEqual(lookup.call_count,2)
        self.q.fetch.assert_called_once()
        self.assertEqual(len(self.q.site_holds['ph'].refused),1)

    def test_cancel_preferred_ticket_leaves_single_trial_for_next_job(self):
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429))
        self.q.run(job)
        self.q.action(dict(op='clearQueue',tickets=[job['ticket']]))
        self.assertFalse(self.q.site_holds['ph'].preferred)
        self.advance(30)
        self.assertEqual(len(self.q.active),1)
        self.assertIsNot(self.started[-1],job)

    def test_original_address_retry_rechecks_new_equal_copy_before_publication(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429))
        self.q.run(job)
        self.advance(30)
        self.q.fetch = lambda item,path,pacer:path.write_bytes(b'verified')
        with patch.object(self.q,'index_quality',return_value=1080) as index:
            self.q.run(job)
        index.assert_called_once_with(job)
        self.assertIn('equal or better',job['state'])
        self.assertFalse(self.q.history or self.q.records or list(self.fixture.root.glob('*.mp4')))

    def test_success_resets_streak_while_concurrent_server_wait_remains(self):
        self.q.action(dict(op='settings',parallel=2))
        self.fixture.submit(self.item(1),self.item(2),self.item(3))
        self.resume()
        first,sibling = self.started
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429))
        for delay in (30,60,120,240):
            self.q.run(first)
            self.advance(delay)
        self.q.fetch.side_effect = hls.Denied('Rate limited',status=429,retryAfter='3600')
        self.q.run(sibling)
        self.q.fetch = lambda item,path,pacer:path.write_bytes(b'complete')
        self.q.run(first)
        hold = self.hold()
        self.assertEqual((hold['attempt'],hold['remainingSeconds'],hold['manual']),(0,3600,False))
        self.advance(3600)
        self.q.fetch = Mock(side_effect=hls.Denied('Rate limited',status=429))
        self.q.run(self.started[-1])
        hold = self.hold()
        self.assertEqual((hold['attempt'],hold['remainingSeconds'],hold['manual']),(1,30,False))

    def test_concurrent_refusals_increase_wait_after_distinct_video_is_counted(self):
        self.q.action(dict(op='settings',parallel=2))
        self.fixture.submit(self.item(1),self.item(2))
        self.resume()
        first,second = self.started
        self.q.fetch = Mock(side_effect=hls.Denied('Refused',status=403))
        self.q.run(first)
        self.q.run(second)
        self.advance(30)
        self.assertEqual(list(self.q.active.values()),[first])
        result = dict(page=first['info']['sourcePage'],identified=True,files=[],streams=[])
        with patch.object(self.q,'discover',return_value=result):
            self.q.run(first)
        self.assertFalse(self.q.active)
        self.assertEqual(self.hold()['remainingSeconds'],60)
        self.advance(60)
        self.assertEqual(list(self.q.active.values()),[second])

    def test_long_server_wait_exhausts_missing_ticket_only(self):
        self.fixture.submit(self.item(1))
        self.resume()
        job = self.started[0]
        self.q.fetch = Mock(side_effect=hls.Problem('Missing',status=404))
        self.q.run(job)
        self.advance(5)
        error = hls.Denied('Site wait',status=429,retryAfter='3600')
        with patch.object(pocket.discovery,'read',side_effect=error):
            self.q.run(job)
        self.fixture.submit(self.item(2))
        self.advance(295)
        self.assertIn('deadline expired',job['state'])
        self.assertEqual((len(self.q.failed),len(self.q.waiting)),(1,1))
        self.assertEqual(self.hold()['remainingSeconds'],3305)
        self.q.fetch.assert_called_once()

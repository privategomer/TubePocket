"""Offline regressions across the paired API, FFprobe, publication and restart."""
import hashlib
import http.client
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket
from test_hls import FakeHTTPS
from test_pocket import clip


class HistoryQualityTests(unittest.TestCase):
    source = 'https://pages.example.org/watch?id=42'
    video_id = 'web' + hashlib.sha256((source + '\n').encode()).hexdigest()[:61]
    source_id = 'src' + video_id[3:]

    @classmethod
    def setUpClass(cls):
        media = tempfile.TemporaryDirectory()
        cls.addClassCleanup(media.cleanup)
        cls.media = Path(media.name)
        for height in (720, 1080):
            clip(cls.media / f'{height}.mp4', height)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root / 'downloads'
        self.library.mkdir()
        self.now = 100_000
        self.actual = 720
        self.server = pocket.ThreadingHTTPServer(('127.0.0.1', 0), pocket.LocalHandler)
        self.addCleanup(self.server.server_close)
        self.server.key = 'test-pair'
        self.restart()
        host = patch.object(pocket, 'HOST', '%s:%d' % self.server.server_address)
        host.start()
        self.addCleanup(host.stop)
        worker = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.post(dict(op='settings', rights=True, minimum=720, metadata=True))

    def restart(self):
        def fetch(job, stage, pacer):
            shutil.copyfile(self.media / f'{self.actual}.mp4', stage)
            job['received'] = job['total'] = stage.stat().st_size

        self.queue = pocket.Queue(self.library, fetch, self.root / 'settings.json', clock=lambda: self.now)
        self.server.queue = self.queue
        # Advance accepted jobs synchronously so changes between submit and publish are deterministic.
        pump = patch.object(self.queue, 'pump')
        pump.start()
        self.addCleanup(pump.stop)

    def request(self, data, key='test-pair'):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        try:
            connection.request('POST', '/queue', json.dumps(data), {'X-Pocket-Key': key})
            response = connection.getresponse()
            return response.status, json.load(response)
        finally:
            connection.close()

    def post(self, data):
        status, result = self.request(data)
        self.assertEqual(status, 200, result)
        return result

    def command(self, height=720, mode=None):
        info = dict(id=self.video_id, title='Example', site='pages.example.org',
                    sourceId=self.source_id, sourcePage=self.source)
        row = dict(info=info, best=dict(height=height, ext='mp4', url='https://media.example.org/file.mp4'),
                   tab='a' * 32)
        state = self.post(dict(op='status'))
        if mode is not None:
            row.update(repeat=state['seen'][self.video_id],
                       decision=dict(mode=mode, height=height, minimum=state['settings']['minimum'],
                                     revision=state['qualityHistory'][self.video_id]['revision']))
        return dict(op='submit', version=3, approved=True, destination=str(self.library), rows=[row])

    def submit(self, command):
        state = self.post(command)
        self.assertEqual(len(state['added']), 1, state['note'])
        return state['added'][0]

    def run_next(self):
        job = self.queue.waiting.popleft()
        self.queue.active[job['id']] = job
        self.queue.run(job)
        return job

    def save(self, height=720, mode=None):
        ticket = self.submit(self.command(height, mode))
        self.run_next()
        self.assertEqual(self.queue.history[0]['ticket'], ticket)
        return self.queue.history[0]

    def disk(self):
        return json.loads((self.root / 'history.json').read_text())

    def tab_state(self, ticket):
        return self.post(dict(op='tabState', id=self.video_id, ticket=ticket, tab='a' * 32))['state']

    def assert_refused(self, command):
        status, response = self.request(command)
        self.assertTrue(status == 400 or (status == 200 and response['added'] == []), response)
        self.assertFalse(self.queue.waiting)

    def test_verified_upgrade_and_individual_repeat(self):
        self.assertEqual(self.request(self.command(), key='wrong')[0], 403)
        self.assertFalse(self.queue.waiting)
        self.save()
        self.restart()
        baseline = self.post(dict(op='status'))['qualityHistory'][self.video_id]
        self.assertEqual(baseline['highest'], 720)
        self.assertFalse(baseline['unknown'])
        prior = self.disk()
        files = sorted(self.library.iterdir())

        # The offered quality passes submit. The actual synthetic file verifies at 720p.
        ticket = self.submit(self.command(1080, 'upgrade'))
        self.run_next()
        self.assertEqual(self.tab_state(ticket), 'ended')
        self.assertEqual(self.disk(), prior)
        self.assertEqual(sorted(self.library.iterdir()), files)
        self.assertIn(self.video_id, self.queue.failed)

        self.restart()
        self.actual = 1080
        upgraded = self.save(1080, 'upgrade')
        self.assertEqual(self.tab_state(upgraded['ticket']), 'saved')
        self.actual = 720
        self.save(720, 'repeat')
        self.restart()
        state = self.post(dict(op='status'))
        self.assertEqual(state['qualityHistory'][self.video_id]['highest'], 1080)
        for offered in (720, 1080):
            self.assert_refused(self.command(offered, 'upgrade'))
        self.assertEqual([entry['measuredHeight'] for entry in self.disk()[self.video_id]['details']],
                         [720, 1080, 720])

    def test_stale_review_same_timestamp_and_changed_choice(self):
        self.save()
        stale = self.command(1080, 'upgrade')
        # A repeat at exactly the same timestamp and quality still changes the evidence.
        self.save(720, 'repeat')
        self.assert_refused(stale)
        changed_height = self.command(1080, 'upgrade')
        changed_height['rows'][0]['best']['height'] = 1440
        self.assert_refused(changed_height)
        changed_minimum = self.command(1080, 'upgrade')
        self.post(dict(op='settings', minimum=800))
        self.assert_refused(changed_minimum)

    def test_history_changed_after_submit_blocks_publication(self):
        self.save()
        ticket = self.submit(self.command(1080, 'upgrade'))
        self.post(dict(op='clearHistory', period='all'))
        self.actual = 1080
        files = sorted(self.library.iterdir())
        self.run_next()
        self.assertEqual(sorted(self.library.iterdir()), files)
        self.assertEqual(self.disk(), {})
        self.assertEqual(self.tab_state(ticket), 'ended')

    def test_minimum_changed_after_submit_blocks_publication(self):
        self.save()
        ticket = self.submit(self.command(1080, 'upgrade'))
        self.post(dict(op='settings', minimum=1440))
        self.actual = 1080
        files = sorted(self.library.iterdir())
        self.run_next()
        self.assertEqual(sorted(self.library.iterdir()), files)
        self.assertEqual(self.disk()[self.video_id]['saved'], [100_000])
        self.assertEqual(self.tab_state(ticket), 'ended')

    def test_same_timestamp_delete_exact_occurrence_and_restart(self):
        first = self.save()
        self.actual = 1080
        second = self.save(1080, 'upgrade')
        delete = dict(op='deleteSaved', approved=True, ticket=second['ticket'])
        before = self.disk()
        stale_session = (self.root / 'session.json').read_bytes()
        files = sorted(self.library.iterdir())
        with patch.object(pocket, 'save_history', side_effect=OSError):
            self.assertEqual(self.request(delete)[0], 400)
        self.assertEqual(sorted(self.library.iterdir()), files)
        self.assertEqual(self.disk(), before)
        self.post(delete)
        self.post(delete)
        record = self.disk()[self.video_id]
        self.assertEqual(record['saved'], [100_000])
        self.assertEqual([d['filename'] for d in record['details']], [first['filename']])
        self.assertEqual(record['details'][0]['measuredHeight'], 720)
        self.assertFalse((self.library / second['filename']).exists())
        (self.root / 'session.json').write_bytes(stale_session)
        self.restart()
        completed = self.post(dict(op='status'))['completed']
        self.assertEqual([item['filename'] for item in completed], [first['filename']])

    def test_timestamp_only_retention_old_reader_and_range_clear(self):
        (self.root / 'history.json').write_text(json.dumps({self.video_id: {'saved': list(range(101))}}))
        self.restart()
        state = self.post(dict(op='status'))['qualityHistory'][self.video_id]
        self.assertTrue(state['unknown'])
        self.assertIsNone(state['highest'])
        self.assert_refused(self.command(1080, 'upgrade'))

        # 1.1.0 sends just the latest timestamp when the user selects a saved item.
        old = self.command(1080)
        old['rows'][0]['repeat'] = 100
        self.submit(old)
        self.run_next()
        self.assertEqual(self.disk()[self.video_id]['details'][-1]['measuredHeight'], 720)
        self.assertEqual(self.disk()[self.video_id]['details'][-1]['selectedHeight'], 1080)
        stale_session = (self.root / 'session.json').read_bytes()
        self.restart()
        evidence = self.post(dict(op='status'))['qualityHistory'][self.video_id]
        self.assertTrue(evidence['unknown'])
        self.assertEqual(evidence['highest'], 720)
        self.assert_refused(self.command(1080, 'upgrade'))
        self.assertEqual({key: record['saved'] for key, record in self.disk().items()},
                         {self.video_id: [*range(101), 100_000]})
        self.post(dict(op='clearHistory', period='hour'))
        self.assertEqual(self.disk()[self.video_id]['saved'], list(range(101)))
        (self.root / 'session.json').write_bytes(stale_session)
        self.restart()
        self.assertFalse(self.post(dict(op='status'))['completed'])
        self.assertIsNone(self.post(dict(op='status'))['qualityHistory'][self.video_id]['highest'])
        self.post(dict(op='clearHistory', period='all'))
        self.restart()
        self.assertFalse(self.disk())

    def test_detailed_history_outlives_completed_window(self):
        self.save()
        # Seed a full window of real-schema occurrences, including a nonlatest high quality.
        entry = self.disk()[self.video_id]
        sample = entry['details'][0]
        entry['saved'] = list(range(101))
        entry['details'] = [
            dict(sample, savedAt=n, occurrence=f'{n:016x}', filename=f'Example {n}.mp4',
                 measuredHeight=1080 if n == 0 else 720, verifiedQuality=1080 if n == 0 else 720)
            for n in entry['saved']
        ]
        (self.root / 'history.json').write_text(json.dumps({self.video_id: entry}))
        self.restart()
        self.save(720, 'repeat')
        self.restart()
        stored = self.disk()[self.video_id]
        self.assertEqual(stored['saved'], [*range(101), 100_000])
        self.assertEqual(len(stored['details']), 102)
        self.assertEqual(stored['details'][0]['filename'], 'Example 0.mp4')
        self.assertEqual(self.post(dict(op='status'))['qualityHistory'][self.video_id]['highest'], 1080)
        self.assert_refused(self.command(1080, 'upgrade'))

    def test_choice_restart_preserves_locator_and_pending_precedence(self):
        ticket = self.submit(self.command(1080))
        self.restart()
        state = self.post(dict(op='status'))
        self.assertEqual(state['pending'], [dict(id=self.video_id, height=1080)])
        source = state['pendingSources'][self.video_id]
        self.assertEqual((source['sourcePage'], source['sourceId']), (self.source, self.source_id))
        self.assertEqual(state['jobs'], [])
        self.assertEqual(self.tab_state(ticket), 'ended')
        self.assertFalse(self.disk())
        (self.root / 'pending.json').write_text(json.dumps({self.video_id: 720}))
        self.restart()
        self.assertEqual(self.post(dict(op='status'))['pending'], [dict(id=self.video_id, height=720)])

    def test_multiple_video_source_requires_individual_repeat(self):
        command = self.command()
        command['rows'][0]['info']['multiple'] = True
        self.submit(command)
        self.run_next()
        self.restart()
        self.assertTrue(self.post(dict(op='status'))['qualityHistory'][self.video_id]['ambiguous'])
        self.assert_refused(self.command(1080, 'upgrade'))
        self.save(720, 'repeat')

    def test_deleted_save_cannot_rebind_to_same_time_legacy_occurrence(self):
        (self.root / 'history.json').write_text(json.dumps({self.video_id: {'saved': [self.now]}}))
        self.restart()
        saved = self.save(720, 'repeat')
        stale = (self.root / 'session.json').read_bytes()
        self.post(dict(op='deleteSaved', approved=True, ticket=saved['ticket']))
        self.assertEqual(self.disk()[self.video_id]['saved'], [self.now])
        (self.root / 'session.json').write_bytes(stale)
        self.restart()
        self.assertEqual(self.post(dict(op='status'))['completed'], [])

    def test_range_clear_commits_metadata_and_timestamps_together(self):
        oldest = self.save()
        self.now += 3_600
        self.save(720, 'repeat')
        self.now += 3_600
        self.actual = 1080
        self.save(1080, 'upgrade')
        clear = dict(op='clearHistory', period='hour')
        before = self.disk()
        with patch.object(pocket, 'save_history', side_effect=OSError):
            self.assertEqual(self.request(clear)[0], 400)
        self.assertEqual(self.disk(), before)
        self.assertEqual(self.post(dict(op='status'))['qualityHistory'][self.video_id]['highest'], 1080)
        self.post(clear)
        self.restart()
        record = self.disk()[self.video_id]
        self.assertEqual(record['saved'], [100_000])
        self.assertIn('details', record)
        self.assertEqual([d['filename'] for d in record['details']], [oldest['filename']])
        self.assertEqual(self.post(dict(op='status'))['qualityHistory'][self.video_id]['highest'], 720)

    def test_hls_upgrade_requires_current_choice_and_verified_receipt(self):
        self.save()
        self.restart()
        playlist = 'https://media.example.org/review.m3u8'
        segment = 'https://media.example.org/part.ts'
        fixture = FakeHTTPS({
            playlist: b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\npart.ts\n#EXT-X-ENDLIST\n',
            segment: subprocess.check_output([
                '/usr/bin/ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                'color=blue:s=1080x1920:r=25:d=1', '-f', 'lavfi', '-i', 'sine=duration=1:sample_rate=48000,afade=t=out:st=0.75:d=0.1',
                '-c:v', 'libx264', '-threads:v', '2', '-preset', 'ultrafast', '-bf', '0',
                '-c:a', 'aac', '-output_ts_offset', '1', '-f', 'mpegts', '-'], timeout=40)
        })
        review = dict(op='reviewHls', id=self.video_id, version=3, approved=True, url=playlist, height=1080)
        with patch.object(pocket, 'DirectConnection', fixture):
            choice, = self.post(review)['options']
            command = self.command(1080, 'upgrade')
            best = command['rows'][0]['best'] = dict(kind='hls', ext='mp4', choice=choice['choice'], height=1080)
            self.post(dict(op='settings', rights=False))
            self.assert_refused(command)
            self.post(dict(op='settings', rights=True))
            self.assert_refused(command)
            self.assertNotIn(segment, fixture.requests)
            fresh, = self.post(review)['options']
            best['choice'] = fresh['choice']
            ticket = self.submit(command)
            self.assertEqual(self.tab_state(ticket), 'waiting')
            job = self.run_next()
            self.assertEqual(self.tab_state(ticket), 'saved', job['state'])
        self.assertEqual(fixture.requests.count(segment), 1)
        occurrence = self.disk()[self.video_id]['details'][-1]
        self.assertEqual((occurrence['measuredWidth'], occurrence['measuredHeight']), (1080, 1920))
        self.assertEqual(occurrence['verifiedQuality'], 1080)
        self.restart()
        self.assertEqual(self.post(dict(op='status'))['qualityHistory'][self.video_id]['highest'], 1080)

    def test_unclassified_actual_quality_cannot_publish_upgrade(self):
        self.save()
        ticket = self.submit(self.command(1080, 'upgrade'))
        self.actual = 1080
        before = sorted(self.library.iterdir())
        # A readable direct file can exceed the supported range even when its advertised height is valid.
        verify = pocket.verify
        def out_of_range(path, minimum, **kwargs):
            return dict(verify(path, minimum, **kwargs), height=9000)
        with patch.object(pocket, 'verify', side_effect=out_of_range):
            self.run_next()
        self.assertEqual(sorted(self.library.iterdir()), before)
        self.assertEqual(self.disk()[self.video_id]['saved'], [100_000])
        self.assertEqual(self.tab_state(ticket), 'ended')

    def test_source_export_requires_current_and_submitted_permission(self):
        def exported(completed):
            path = (self.library / completed['filename']).with_suffix('.json')
            raw = path.read_text()
            self.assertNotIn(completed['ticket'], raw)
            self.assertNotIn(completed['occurrence'], raw)
            result = json.loads(raw)
            self.assertNotIn('ticket', result)
            self.assertNotIn('occurrence', result)
            self.assertEqual(result['sourceId'], self.source_id)
            return result

        private = self.save()
        self.assertNotIn('sourcePage', exported(private))
        self.assertIn(self.source, (self.root / 'history.json').read_text())
        self.post(dict(op='settings', exportSource=True))
        allowed = self.save(720, 'repeat')
        self.assertEqual(exported(allowed)['sourcePage'], self.source)

        self.submit(self.command(720, 'repeat'))
        self.post(dict(op='settings', exportSource=False))
        self.run_next()
        self.assertNotIn('sourcePage', exported(self.queue.history[0]))

        self.submit(self.command(720, 'repeat'))
        self.post(dict(op='settings', exportSource=True))
        self.run_next()
        self.assertNotIn('sourcePage', exported(self.queue.history[0]))

    def embedded(self):
        path = self.library / self.queue.history[0]['filename']
        result = json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error',
                            '-show_entries','format_tags','-of','json',path]))
        tags = {key.lower():value for key,value in result['format'].get('tags',{}).items()}
        return path, tags, json.loads(tags.get(pocket.STRUCTURED_TAG,'{}'))

    def test_embedding_mode_waiting_paused_and_recovered(self):
        self.post(dict(op='settings',embeddingMode='off',metadata=False))
        self.post(dict(op='pause',paused=True))
        command = self.command()
        command['rows'][0]['info']['tags'] = ['sample']
        self.submit(command)
        # A persisted choice is recovered by review, then submitted again.
        self.restart()
        self.assertTrue(self.queue.review_list())
        self.submit(command)
        self.post(dict(op='settings',embeddingMode='detailed'))
        self.post(dict(op='pause',paused=False))
        self.run_next()
        _, tags, doc = self.embedded()
        self.assertEqual(tags['title'],'Example')
        self.assertEqual(doc['verifiedQuality'],720)
        self.assertEqual(doc['sourceId'],self.source_id)
        self.assertNotIn('sourcePage',doc)
        self.assertFalse(list(self.library.glob('*.json')))
        command = self.command(720,'repeat')
        command['rows'][0]['info']['tags'] = ['sample']
        self.submit(command)
        fetch = self.queue.fetch
        def late_change(*args):
            fetch(*args)
            self.post(dict(op='settings',embeddingMode='keywords'))
        self.queue.fetch = late_change
        self.run_next()
        _, tags, doc = self.embedded()
        self.assertEqual(tags['keywords'],'sample')
        self.assertFalse(doc)
        self.queue.fetch = fetch
        self.submit(self.command(720,'repeat'))
        self.post(dict(op='settings',embeddingMode='off'))
        self.run_next()
        path, tags, doc = self.embedded()
        self.assertEqual(path.read_bytes(),(self.media/'720.mp4').read_bytes())
        self.assertFalse(doc)

    def test_embedding_retry_uses_stage_mode_and_original_export_permission(self):
        self.post(dict(op='settings',embeddingMode='off'))
        ticket = self.submit(self.command())
        fetch = self.queue.fetch
        self.queue.fetch = lambda *args: (_ for _ in ()).throw(pocket.Problem('Synthetic failure'))
        self.run_next()
        self.queue.fetch = fetch
        self.post(dict(op='settings',embeddingMode='keywords',exportSource=True))
        self.post(dict(op='retry',id=self.video_id,ticket=ticket,version=3))
        self.post(dict(op='settings',embeddingMode='detailed'))
        self.run_next()
        _, tags, doc = self.embedded()
        self.assertEqual(tags['title'],'Example')
        self.assertEqual(doc['id'],self.video_id)
        self.assertNotIn('sourcePage',doc)

    def test_embedding_source_permission_and_revocation_during_remux(self):
        self.post(dict(op='settings',metadata=False))
        self.submit(self.command())
        self.post(dict(op='settings',exportSource=True))
        self.run_next()
        _, tags, doc = self.embedded()
        self.assertEqual(doc['id'],self.video_id)
        self.assertNotIn('sourcePage',doc)
        self.assertNotIn(self.source,json.dumps(tags))
        self.assertNotIn('https://media.example.org/file.mp4',json.dumps(tags))
        self.save(720,'repeat')
        _, tags, doc = self.embedded()
        self.assertEqual(doc['sourcePage'],self.source)
        self.submit(self.command(720,'repeat'))
        self.post(dict(op='settings',exportSource=False))
        self.run_next()
        _, tags, doc=self.embedded()
        self.assertEqual(doc['id'],self.video_id)
        self.assertNotIn('sourcePage',doc)
        self.assertNotIn(self.source,json.dumps(tags))
        self.post(dict(op='settings',exportSource=True))
        self.submit(self.command(720,'repeat'))
        embed = pocket.embed_tags
        def revoke(*args):
            result = embed(*args)
            self.post(dict(op='settings',exportSource=False))
            return result
        with patch.object(pocket,'embed_tags',side_effect=revoke):
            self.run_next()
        path, tags, doc = self.embedded()
        self.assertFalse(doc)
        self.assertEqual(path.read_bytes(),(self.media/'720.mp4').read_bytes())
        self.assertIn('original kept',self.queue.history[0]['state'])
        self.post(dict(op='settings',exportSource=True,metadata=True))
        self.submit(self.command(720,'repeat'))
        def revoke_and_restore(*args):
            result = revoke(*args)
            self.post(dict(op='settings',exportSource=True))
            return result
        with patch.object(pocket,'embed_tags',side_effect=revoke_and_restore):
            self.run_next()
        path=self.embedded()[0]
        self.assertEqual(path.read_bytes(),(self.media/'720.mp4').read_bytes())
        self.assertNotIn('sourcePage',json.loads(path.with_suffix('.json').read_text()))

    def test_legacy_embedding_precedence_through_api(self):
        self.assertEqual(self.queue.config['embeddingMode'],'detailed')
        command = dict(self.command(),embedTags=True)
        self.submit(command)
        self.run_next()
        self.assertTrue(self.embedded()[2])
        self.post(dict(op='settings',embedTags=False))
        self.assertEqual(self.queue.config['embeddingMode'],'off')
        self.post(dict(op='settings',embedTags=True))
        self.assertEqual(self.queue.config['embeddingMode'],'keywords')
        self.post(dict(op='settings',embedTags=False,embeddingMode='detailed'))
        self.assertTrue(self.queue.config['embedTags'])
        for bad in (None,True,'full',[],3):
            status, response = self.request(dict(op='settings',embeddingMode=bad))
            self.assertEqual(status,400,response)
            self.assertIn('embeddingMode',str(response))
        self.restart()
        self.assertEqual(self.queue.config['embeddingMode'],'detailed')

    def test_cross_video_source_match_requires_individual_choice(self):
        def source_member(name, height, page=None):
            page = page or self.source
            command = self.command(height)
            item = command['rows'][0]
            address = f'https://media.example.org/{name}.mp4'
            video_id = 'web' + hashlib.sha256((page + '\n' + address).encode()).hexdigest()[:61]
            item['info'].update(id=video_id, sourcePage=page,
                                sourceId='src' + hashlib.sha256((page + '\n').encode()).hexdigest()[:61])
            item['best']['url'] = address
            return video_id, command

        prior_id, prior = source_member('first', 720)
        self.submit(prior)
        self.run_next()
        self.restart()
        state = self.post(dict(op='status'))
        evidence = state['qualityHistory'][prior_id]
        self.assertEqual(evidence['sourceId'], self.source_id)
        other_id, other = source_member('second', 1080)
        item = other['rows'][0]
        item.update(repeat=state['seen'][prior_id],
                    decision=dict(mode='upgrade', matchedId=prior_id, revision=evidence['revision'],
                                  minimum=720, height=1080))
        self.assertNotIn(other_id, state['seen'])
        self.assert_refused(other)
        item['decision']['mode'] = 'repeat'
        _, unrelated = source_member('second', 1080, 'https://pages.example.org/watch?id=43')
        unrelated['rows'][0].update(repeat=item['repeat'], decision=item['decision'].copy())
        self.assert_refused(unrelated)
        self.actual = 1080
        self.submit(other)
        self.run_next()
        self.restart()
        quality = self.post(dict(op='status'))['qualityHistory']
        self.assertTrue(quality[prior_id]['ambiguous'] and quality[other_id]['ambiguous'])
        self.assertEqual((quality[prior_id]['highest'], quality[other_id]['highest']), (720, 1080))
        third_id, third = source_member('third', 1080)
        self.submit(third)
        self.run_next()
        unrelated_id, unrelated = source_member('unrelated', 1080, 'https://pages.example.org/watch?id=43')
        self.submit(unrelated)
        self.run_next()
        before = self.post(dict(op='status'))['qualityHistory']
        def repeat_member(name, key):
            _, command = source_member(name, 1080)
            command['rows'][0].update(repeat=self.now, decision=dict(mode='repeat',
                revision=before[key]['revision'], minimum=720, height=1080))
            return command
        stale_first = repeat_member('first', prior_id)
        stale_third = repeat_member('third', third_id)
        self.submit(repeat_member('second', other_id))
        self.run_next()
        after = self.post(dict(op='status'))['qualityHistory']
        self.assertEqual(after[unrelated_id], before[unrelated_id])
        for key in (prior_id, other_id, third_id):
            self.assertNotEqual(after[key]['revision'], before[key]['revision'])
            self.assertTrue(after[key]['ambiguous'])
        self.assert_refused(stale_first)
        self.assert_refused(stale_third)

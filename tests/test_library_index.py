import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket

SOURCE = 'src' + 'b' * 61
KEY = ('embedded-exact', 'Clip', SOURCE, 1080)


class LibraryIndex(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.folder = self.base / 'Archive'
        self.folder.mkdir()
        self.prefs = self.base / 'limits.json'
        self.q = pocket.Queue(self.base / 'Output', prefs=self.prefs)
        self.q.action(dict(op='comparisonFolder', approved=True, add=True, path=str(self.folder)))
        self.q.action(dict(op='comparisonFolder', approved=True, option='embedded', enabled=True,
                           folderVersion=self.q.folder_version, path=str(self.folder)))

    def review(self, **extra):
        query = dict(op='compareNames', names=[['clip']], details=[dict(id='Clip')],
                     embedded=[dict(sourceId=SOURCE)], folderVersion=self.q.folder_version)
        return self.q.action(dict(query, **extra))

    def completed(self, **extra):
        report = self.review(**extra)
        for _ in range(500):
            if report['progress'][0]['complete']:
                return report
            threading.Event().wait(.01)
            report = self.review()
        self.fail('Index did not finish')

    def test_every_boundary_and_restart_cache(self):
        previous = 0
        def inspect(fd, check):
            return {KEY} if os.read(fd, 10) == b'1624' else set()
        with patch.object(pocket, 'probe_embedded', side_effect=inspect) as probe:
            for count in (127, 128, 129, 1024, 1025, 1625):
                with self.subTest(count=count):
                    for i in range(previous, count):
                        (self.folder / f'{i}.mp4').write_text(str(i))
                    report = self.completed(refresh=True)
                    progress = report['progress'][0]
                    self.assertEqual((progress['eligible'], progress['inspected'], progress['cached'],
                                      progress['failed']), (count, count, previous, 0))
                    self.assertEqual(report['embedded'], [dict(root=0, quality=1080) if count == 1625 else None])
                    self.assertEqual(probe.call_count, count)
                    previous = count
            self.q = pocket.Queue(self.base / 'Output', prefs=self.prefs)
            report = self.completed()
            self.assertEqual(report['progress'][0]['cached'], 1625)
            self.assertEqual(report['embedded'], [dict(root=0, quality=1080)])
            self.assertEqual(probe.call_count, 1625)
            cache = self.base / 'comparison-index.sqlite3'
            self.assertEqual(cache.stat().st_mode & 0o777, 0o600)

    def test_late_match_and_current_quality(self):
        (self.folder / 'file.mp4').write_bytes(b'x')
        started = threading.Event()
        release = threading.Event()
        def held(file, check):
            started.set()
            if not release.wait(4):
                self.fail('An index blocked the review')
            return {KEY}
        job = dict(id='Clip', info=dict(sourceId=SOURCE))
        with patch.object(pocket, 'probe_embedded', side_effect=held):
            try:
                report = self.review()
                self.assertTrue(started.wait(1))
                self.assertEqual(report['states'], ['indexing'])
                self.assertFalse(report['progress'][0]['complete'])
                self.assertIsNone(self.q.index_quality(job))
            finally:
                release.set()
            self.assertEqual(self.completed()['embedded'], [dict(root=0, quality=1080)])
            self.assertEqual(self.q.index_quality(job), 1080)
            self.assertIsNone(self.q.index_quality(dict(job, info=dict(sourceId=SOURCE, multiple=True))))
            (self.folder / 'file.mp4').unlink()
            self.assertIsNone(self.q.index_quality(job))
            self.assertEqual(self.completed(refresh=True)['embedded'], [None])

    def test_inflight_rescan_retains_only_still_valid_hits(self):
        file=self.folder/'old.mp4'
        file.write_bytes(b'x')
        job=dict(id='Clip',info=dict(sourceId=SOURCE))
        with patch.object(pocket,'probe_embedded',return_value={KEY}):
            self.completed()
        release=threading.Event()
        original=pocket.scan_names
        def blocked(*args,**kwargs):
            if 'inspect' in kwargs:
                release.wait(4)
            return original(*args,**kwargs)
        with patch.object(pocket,'scan_names',side_effect=blocked):
            try:
                self.assertFalse(self.review(refresh=True)['progress'][0]['complete'])
                self.assertEqual(self.q.index_quality(job),1080)
                file.unlink()
                self.assertIsNone(self.q.index_quality(job))
            finally:
                release.set()
            self.assertEqual(self.completed()['embedded'],[None])

    def test_late_warning_follows_ticket_after_completion(self):
        from test_reliability import row
        item=row()
        info=item['info']
        (self.folder/'old.mp4').write_bytes(b'x')
        release=threading.Event()
        def inspect(*args):
            release.wait(5)
            return {('embedded-exact',info['id'],info['sourceId'],1080)}
        with patch.object(pocket,'probe_embedded',side_effect=inspect):
            self.q.action(dict(op='settings',rights=True))
            self.q.paused=True
            self.review()
            try:
                self.q.action(dict(op='submit',version=3,approved=True,rows=[item],destination=str(self.base/'Output')))
                job=self.q.waiting.popleft()
                job.update(filename='new.mp4',savedAt=123)
                self.q.finish(job,'Saved')
                self.assertNotIn('lateMatch',self.q.history[0])
            finally:
                release.set()
            self.completed()
            self.assertEqual(self.q.history[0]['state'],'Saved')
            self.assertEqual(self.q.history[0]['lateMatch'],1080)

    def test_permission_and_failed_probes_have_separate_counts(self):
        for i in range(3):
            (self.folder / f'{i}.mp4').write_bytes(bytes([i]))
        original = os.open
        def allowed(name, *args, **kwargs):
            if name == '0.mp4':
                raise PermissionError()
            return original(name, *args, **kwargs)
        def inspect(fd, check):
            if os.read(fd, 1) == b'\x01':
                raise TimeoutError()
            return {KEY}
        with patch.object(os, 'open', side_effect=allowed), patch.object(pocket, 'probe_embedded', side_effect=inspect):
            report = self.completed()
        progress = report['progress'][0]
        self.assertEqual((progress['eligible'], progress['inspected'], progress['failed']), (3, 1, 2))
        self.assertEqual(progress['failures'], {'permission': 1, 'timeout': 1})

    def test_nfs_approval_and_legacy_migration(self):
        from library_index import approved_device
        live = self.folder.stat()
        identity = dict(source='host:/archive', root='/films')
        old = dict(path=str(self.folder), dev=live.st_dev+1, ino=live.st_ino)
        self.assertFalse(approved_device(old, live, identity))
        old['nfs'] = identity
        self.assertTrue(approved_device(old, live, identity))
        self.assertFalse(approved_device(old, live, dict(identity, source='other:/archive')))
        self.assertFalse(approved_device(dict(old, dev=live.st_dev), live, None))
        self.assertFalse(approved_device(dict(old, ino=live.st_ino+1), live, identity))
        with patch.object(pocket, 'nfs_mount', return_value=identity):
            self.completed()
        self.assertEqual(json.loads(self.prefs.read_text())['compareFolders'][0]['nfs'], identity)
        with patch.object(pocket, 'nfs_mount', return_value=dict(identity, source='unrelated:/share')):
            self.assertEqual(self.completed(refresh=True)['states'], ['changed'])

    def test_preexisting_system_export_recovers_legacy_approval(self):
        from library_index import configured_export
        root=self.q.config['compareFolders'][0]
        identity=dict(source='host:/archive',root='/Archive')
        entry=f"host:/archive {self.base} nfs defaults 0 0"
        self.assertTrue(configured_export(root['path'],identity,[entry]))
        for table in ([entry.replace('host:', 'other:')],[entry,entry],
                      [entry,f"other:/wrong {self.folder} nfs defaults 0 0"]):
            self.assertFalse(configured_export(root['path'],identity,table))
        self.assertFalse(configured_export(root['path'],dict(identity,root='/other'),[entry]))
        root['dev']+=1
        with patch.object(pocket,'nfs_mount',return_value=identity),patch.object(
                pocket,'registered_nfs',return_value=False) as registry:
            self.assertEqual(self.completed()['states'],['changed'])
            registry.return_value=True
            self.assertEqual(self.completed(refresh=True)['states'],['checked'])
            self.assertEqual(json.loads(self.prefs.read_text())['compareFolders'][0]['nfs'],identity)
            root['ino']+=1
            self.assertEqual(self.completed(refresh=True)['states'],['changed'])

    def test_mountinfo_uses_open_mount_and_mount_relative_path(self):
        from library_index import nfs_mount
        mounts = '1 8 0:1 / / rw - ext4 /dev/sda rw\n2 1 0:4 /sub /Media\\040Library rw - nfs4 host:/export rw\n'
        def contents(path, **kwargs):
            return io.StringIO('mnt_id:\t2\n' if 'fdinfo' in path else mounts)
        with patch('builtins.open', side_effect=contents):
            self.assertEqual(nfs_mount(6, '/Media Library/films'), dict(source='host:/export',root='/sub/films'))

    def test_tick_indexes_without_an_open_review(self):
        file = self.folder / 'file.mp4'
        file.write_bytes(b'fixture')
        seen = threading.Event()
        def inspect(fd, check):
            seen.set()
            return {KEY}
        with patch.object(pocket, 'probe_embedded', side_effect=inspect):
            self.q.tick(now=10)
            self.assertTrue(seen.wait(1))
            self.q.folder_runs['embedded', str(self.folder)].task[0].result(timeout=2)
            self.assertEqual(self.q.index_quality(dict(id='Clip', info=dict(sourceId=SOURCE))), 1080)

    def test_unreadable_cache_falls_back_to_current_file(self):
        (self.base / 'comparison-index.sqlite3').write_text('damaged')
        (self.folder / 'file.mp4').write_bytes(b'fixture')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}):
            report = self.completed()
        self.assertTrue(report['progress'][0]['cacheError'])
        self.assertEqual(report['embedded'], [dict(root=0, quality=1080)])

    def test_remounted_existing_approval_and_unavailable_folder(self):
        file = self.folder / 'file.mp4'
        file.write_bytes(b'x')
        identity = dict(source='host:/archive', root='/films')
        with patch.object(pocket, 'nfs_mount', return_value=identity), patch.object(pocket, 'probe_embedded', return_value={KEY}) as probe:
            self.completed()
            settings = json.loads(self.prefs.read_text())
            settings['compareFolders'][0]['dev'] += 1
            self.prefs.write_text(json.dumps(settings))
            self.q = pocket.Queue(self.base / 'Output', prefs=self.prefs)
            self.q.action(dict(op='comparisonFolder',path=str(self.folder),approved=True,add=True))
            self.assertEqual(self.completed()['progress'][0]['cached'], 1)
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(self.q.index_quality(dict(id='Clip', info=dict(sourceId=SOURCE))), 1080)
        self.folder.rename(self.base / 'away')
        with patch.object(pocket, 'MOUNT_RETRY_SECONDS', 0):
            progress = self.completed(refresh=True)['progress'][0]
        self.assertEqual((progress['state'], progress['failures']), ('missing', {'missing': 1}))

    def test_quality_verifies_beyond_visible_candidate_limit(self):
        for i in range(12):
            (self.folder / f'{i}.mp4').write_bytes(str(i).encode())
        inspected = []
        def inspect(fd, check):
            inspected.append(os.read(fd, 10).decode())
            return {KEY}
        with patch.object(pocket, 'probe_embedded', side_effect=inspect):
            self.completed()
        for name in inspected[:-1]:
            (self.folder / f'{name}.mp4').unlink()
        self.assertEqual(self.q.index_quality(dict(id='Clip', info=dict(sourceId=SOURCE))), 1080)

    def test_legacy_enrichment_during_submission_preserves_approval(self):
        self.q.action(dict(op='settings',rights=True))
        self.q.action(dict(op='pause',paused=True))
        review = dict(op='submit',approved=True,version=3,destination=str(self.base/'Output'),
                      folderVersion=self.q.folder_version,rows=[dict(info=dict(id='Clip',title='Clip'),
                      best=dict(height=720,ext='mp4',url='https://media.example.org/clip.mp4'))])
        folder = self.q.folder
        def lookup(*args, **kwargs):
            with patch.object(pocket, 'nfs_mount', return_value=dict(source='host:/archive', root='/films')):
                self.completed()
            return folder(*args, **kwargs)
        with patch.object(self.q, 'folder', side_effect=lookup):
            response = self.q.action(review)
        self.assertEqual(len(response['added']), 1)
        self.assertEqual(self.q.config['compareFolders'][0]['nfs']['source'], 'host:/archive')

    def test_review_freshness_poll_and_candidate_expiration(self):
        now = [0]
        self.q.monotonic = lambda: now[0]
        self.q.clock = lambda: now[0] + 10000
        (self.folder / 'clip.mp4').write_bytes(b'file')
        names = dict(op='compareNames', names=[['clip']], includeCandidates=True)
        with patch.object(pocket, 'scan_names', wraps=pocket.scan_names) as walk, \
             patch.object(pocket, 'probe_embedded', return_value={KEY}):
            first = self.q.action(dict(names, indexMode='review'))
            self.review(indexMode='review')
            for second, mode in [(120, 'review'), (299, 'review'), (300, 'poll')]:
                now[0] = second
                reply = self.q.action(dict(names, indexMode=mode))
                self.assertNotEqual(reply['candidateScan'], first['candidateScan'])
                self.assertEqual(self.review(indexMode=mode)['embedded'], [dict(root=0, quality=1080)])
                self.q.schedule_index(second)
                self.assertEqual(walk.call_count, 2)
            self.q.action(dict(names, indexMode='review'))
            self.review(indexMode='review')
            self.assertEqual(walk.call_count, 4)
            for record in self.q.action(dict(op='status'))['indexProgress']:
                self.assertEqual((record['root'], record['checkedAt'], record['limits']), (0, 10300, []))
            self.q.action(dict(names, names=[], indexMode='poll', refresh=True))
            self.review(names=[], details=[], embedded=[], indexMode='poll', refresh=True)
            self.assertEqual(walk.call_count, 6)

    def test_status_observes_unreported_background_runs(self):
        self.assertEqual(self.q.action(dict(op='status'))['indexProgress'], [])
        self.q.schedule_index(10)
        for run in self.q.folder_runs.values():
            run.task[0].result(timeout=2)
        with patch.object(pocket, 'scan_names', side_effect=AssertionError):
            progress = self.q.action(dict(op='status'))['indexProgress']
            self.assertEqual({record['kind'] for record in progress}, {'names', 'embedded'})
            self.assertTrue(all(record['complete'] and record['checkedAt'] for record in progress))
            self.assertFalse(any(run.reported for run in self.q.folder_runs.values()))

    def test_cached_confirmed_match_rechecks_file_and_export(self):
        file = self.folder/'clip.mp4'
        file.write_bytes(b'x')
        export = dict(source='host:/archive', root='/films')
        with patch.object(pocket, 'nfs_mount', return_value=export) as mount, \
             patch.object(pocket, 'probe_embedded', return_value={KEY}), \
             patch.object(pocket, 'scan_names', wraps=pocket.scan_names) as walk:
            self.assertEqual(self.review(indexMode='review')['embedded'], [dict(root=0, quality=1080)])
            mount.return_value = dict(export, source='host:/other')
            self.assertEqual(self.review(indexMode='poll')['embedded'], [None])
            mount.return_value = export
            self.assertEqual(self.review(indexMode='poll')['embedded'], [dict(root=0, quality=1080)])
            file.write_bytes(b'replacement')
            self.assertEqual(self.review(indexMode='review')['embedded'], [None])
            self.assertEqual(walk.call_count, 1)

    def test_removed_disabled_and_partial_scope_cache_cleanup(self):
        for name in ('one.mp4','two.mp4'):
            (self.folder/name).write_bytes(b'x')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}) as probe:
            self.completed()
            db = self.q.embedded_cache.store.db
            def paths():
                return {row[0] for row in db.execute('SELECT path FROM inspections_v1')}
            self.q.action(dict(op='settings',scanEntries=1))
            (self.folder/'one.mp4').unlink()
            (self.folder/'unrelated').touch()
            self.assertEqual(self.completed(refresh=True)['states'], ['incomplete'])
            self.assertEqual(paths(), {b'one.mp4', b'two.mp4'})
            self.q.action(dict(op='settings',scanEntries=3))
            self.completed(refresh=True)
            self.assertEqual(paths(), {b'two.mp4'})
            edit = dict(op='comparisonFolder',path=str(self.folder),approved=True)
            self.q.action(dict(edit,option='embedded',enabled=False,folderVersion=self.q.folder_version))
            self.assertEqual(paths(), set())
            self.q.action(dict(edit,option='embedded',enabled=True,folderVersion=self.q.folder_version))
            self.completed()
            self.assertEqual(probe.call_count, 3)
            self.q.action(dict(edit,add=False,folderVersion=self.q.folder_version))
            self.assertEqual(paths(), set())

    def test_revoked_worker_cannot_repopulate_inspections(self):
        (self.folder/'old.mp4').write_bytes(b'old')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}):
            self.completed()
        (self.folder/'new.mp4').write_bytes(b'new')
        store = self.q.embedded_cache.store
        write = store.write
        ready, release = threading.Event(), threading.Event()
        def delayed(*args):
            ready.set()
            if not release.wait(3):
                self.fail('The caller blocked on an inspection worker')
            return write(*args)
        with patch.object(store, 'write', side_effect=delayed), patch.object(pocket, 'probe_embedded', return_value={KEY}):
            try:
                self.review(refresh=True, indexMode='review')
                self.assertTrue(ready.wait(1))
                future = self.q.folder_runs['embedded',str(self.folder)].task[0]
                self.q.action(dict(op='comparisonFolder', path=str(self.folder), approved=True, add=False))
            finally:
                release.set()
            try:
                future.result(timeout=2)
            except TimeoutError:
                pass
            self.assertTrue(future.done())
        self.assertEqual(store.db.execute('SELECT count(*) FROM inspections_v1').fetchone(), (0,))

    def test_restart_removes_unapproved_and_keeps_approved_cache(self):
        (self.folder/'file.mp4').write_bytes(b'x')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}):
            self.completed()
        db = self.q.embedded_cache.store.db
        db.execute('INSERT INTO inspections_v1 VALUES (?,?,?,?)',(b'/removed', b'file.mp4', 'old', '[]'))
        self.q = pocket.Queue(self.base/'Output', prefs=self.prefs)
        self.assertEqual(db.execute('SELECT root FROM inspections_v1').fetchall(), [(os.fsencode(self.folder),)])
        for value in (None, True, 'refresh', []):
            with self.subTest(value=value), self.assertRaisesRegex(pocket.Problem,'indexMode.*review or poll'):
                self.review(indexMode=value)

    def test_cached_match_requires_present_read_access(self):
        (self.folder/'clip.mp4').write_bytes(b'x')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}):
            self.assertEqual(self.review(indexMode='review')['embedded'], [dict(root=0,quality=1080)])
        original = os.open
        def deny_file(name, *args, **kwargs):
            if name == 'clip.mp4':
                raise PermissionError()
            return original(name, *args, **kwargs)
        with patch.object(os, 'open', side_effect=deny_file), patch.object(pocket,'scan_names',side_effect=AssertionError):
            reply = self.review(indexMode='poll')
            self.assertEqual(reply['embedded'], [None])
            self.assertEqual(reply['states'], ['partial-permission'])
            self.assertEqual(reply['progress'][0]['verificationFailures'], {'permission': 1})

    def test_legacy_request_rechecks_completed_background_evidence(self):
        file = self.folder/'clip.mp4'
        file.write_bytes(b'original')
        with patch.object(pocket, 'probe_embedded', return_value={KEY}):
            self.q.schedule_index(10)
            for run in self.q.folder_runs.values():
                run.task[0].result(timeout=2)
        file.write_bytes(b'new contents')
        with patch.object(pocket, 'scan_names', side_effect=AssertionError):
            self.assertEqual(self.review()['embedded'], [None])

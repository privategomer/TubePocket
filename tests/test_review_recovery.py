"""Synthetic restarts and admission through the paired helper API."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pocket
from test_candidate_tagging import page_info, sample
from test_reliability import row, NEW


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.prefs = self.base/'limits.json'
        self.now = 100
        self.restart()
        self.queue.action(dict(op='settings',rights=True))

    def restart(self):
        self.queue = pocket.Queue(self.base/'out',prefs=self.prefs,clock=lambda:self.now,
                                  monotonic=lambda:self.now,browser=lambda:False)
        self.queue.paused = True

    def test_setting_bounds_and_restart(self):
        q = self.queue
        self.assertEqual(q.config['fileReviewMinutes'],120)
        self.assertFalse(q.config['keepUnverified'])
        for key,values in [('fileReviewMinutes',[9,1441,True,10.5,'120',None]),('keepUnverified',[1,None,'true'])]:
            for value in values:
                with self.assertRaisesRegex(pocket.Problem,key):
                    q.action(dict(op='settings',**{key:value}))
        for minutes in [10,1440]:
            self.queue.action(dict(op='settings',fileReviewMinutes=minutes,keepUnverified=True))
            self.restart()
            self.assertEqual(self.queue.config['fileReviewMinutes'],minutes)
            self.assertTrue(self.queue.config['keepUnverified'])

    def test_expiry_restart_identity_and_stamp(self):
        root = self.base/'archive'
        root.mkdir()
        path = root/'Example.mkv'
        sample(path)
        self.queue.action(dict(op='comparisonFolder',approved=True,path=str(root),add=True))
        def compare():
            hit, = self.queue.action(dict(op='compareNames',names=[['Example']],includeCandidates=True))['candidates'][0]
            return hit
        def inspect(hit,info=None):
            result = self.queue.action(dict(op='inspectCandidate',token=hit['token'],version=3,
                folderVersion=self.queue.folder_version,info=info or page_info()))
            self.assertEqual(result['fileStamp'],hit['fileStamp'])
            return result
        first = compare()
        read = pocket.inspect_media
        def slow(*args):
            self.now += 5
            return read(*args)
        with patch.object(pocket,'inspect_media',side_effect=slow):
            self.assertEqual(inspect(first)['expiresAt'],7305000)
        self.now += pocket.hls.REVIEW_SECONDS
        self.queue.inspection_target(dict(token=first['token'],folderVersion=self.queue.folder_version))
        self.restart()
        hit = compare()
        with patch.object(pocket,'inspect_media',side_effect=AssertionError('unchanged file was probed')):
            self.assertTrue(inspect(hit)['reused'])
        self.assertFalse(inspect(hit,page_info('https://example.org/other'))['reused'])
        self.now += 7200
        with self.assertRaises(pocket.Problem):
            self.queue.inspection_target(dict(token=hit['token'],folderVersion=self.queue.folder_version))
        self.assertFalse(inspect(hit)['reused'])
        path.write_bytes(b'changed')
        with self.assertRaises(pocket.Problem):
            inspect(hit)

    def test_unavailable_review_metadata_round_trips_without_authority(self):
        draft = dict(version=1,id='u'*32,mode='group',items=[],
                     rows=[dict(info=page_info(),checked=False,error=True,sourceUnavailable=True)],
                     attentionPages=['https://example.org/watch/unrelated'])
        revision = self.queue.action(dict(op='reviewDraft'))['revision']

        def save(value):
            return self.queue.action(dict(op='saveReviewDraft',revision=revision,draft=value))

        bad_rows = [dict(draft['rows'][0],sourceUnavailable="true"),
                    dict(draft['rows'][0],checked=True),dict(draft['rows'][0],error=False)]
        for row in bad_rows:
            with self.assertRaises(pocket.Problem):
                save(dict(draft,rows=[row]))
        with self.assertRaises(pocket.Problem):
            save(dict(draft,attentionPages=['https://example.org/watch/unrelated?token=secret']))
        new = save(draft)['revision']
        self.restart()
        self.assertEqual(self.queue.action(dict(op='reviewDraft')),dict(draft=draft,revision=new))
        self.assertFalse(self.queue.waiting)
        self.assertEqual(self.queue.pending,{})

    def test_draft_revision_privacy_and_unknown_version(self):
        get = dict(op='reviewDraft')
        rev = self.queue.action(get)['revision']
        self.restart()
        self.assertEqual(self.queue.action(get)['revision'],rev)
        draft = dict(version=1,id='d'*32,mode='group',items=[],rows=[dict(info=page_info(),checked=True)],
                     refused=[['ph',429]])
        save = dict(op='saveReviewDraft',revision=rev,draft=draft)
        for bad in [dict(choice='signed'),dict(approved=True),dict(info=dict(page_info(),title=dict(approved=True))),
                    dict(info=dict(page_info(),heights=[dict(choice='signed')])),dict(info=dict(sourcePage=NEW+'?token=a'))]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(save,draft=dict(draft,rows=[bad])))
        for refused in [[['other',429]],[['ph',200]],[['ph',403],['ph',429]]]:
            with self.assertRaises(pocket.Problem):
                self.queue.action(dict(save,draft=dict(draft,refused=refused)))
        new = self.queue.action(save)['revision']
        self.restart()
        self.assertEqual(self.queue.action(get),dict(draft=draft,revision=new))
        with self.assertRaises(pocket.Problem):
            self.queue.action(dict(save,draft=None))
        self.queue.action(dict(save,draft=None,revision=new))
        self.restart()
        self.assertIsNone(self.queue.action(get)['draft'])
        with self.assertRaises(pocket.Problem):
            self.queue.action(save)
        path = self.base/'review-draft.json'
        path.write_text('{"version":999}')
        self.restart()
        with self.assertRaises(pocket.Problem):
            self.queue.action(save)
        self.assertEqual(path.read_text(),'{"version":999}')

    def test_playlist_draft_round_trip_validates_skips_and_full_recheck(self):
        draft = dict(version=1,id='p'*32,mode='page',inProgress=True,rows=[],
                     items=[dict(sourcePage=f'https://example.org/watch/{i}',done=i<239) for i in range(250)])
        get = dict(op='reviewDraft')
        revision = self.queue.action(get)['revision']
        for change in (dict(previouslyDownloaded=-1),dict(previouslyDownloaded=240),
                       dict(previouslyDownloaded=True),dict(previouslyDownloaded=238.0),
                       dict(previouslyDownloaded='238'),dict(reviewAll='true'),
                       dict(previouslyDownloaded=238,reviewAll=True),
                       dict(mode='group',previouslyDownloaded=238),dict(mode='tabs',reviewAll=True)):
            with self.subTest(change=change),self.assertRaisesRegex(pocket.Problem,'Invalid or newer review draft'):
                self.queue.action(dict(op='saveReviewDraft',revision=revision,draft=dict(draft,**change)))

        for value in (dict(draft,previouslyDownloaded=238),dict(draft,reviewAll=True)):
            revision = self.queue.action(dict(op='saveReviewDraft',revision=revision,draft=value))['revision']
            self.restart()
            self.assertEqual(self.queue.action(get),dict(draft=value,revision=revision))
            self.assertEqual(self.queue.pending,{})

    def test_receipt_keeps_partial_indexes_and_prevents_replay_after_restart(self):
        key = 'x'*32
        item = row(url=NEW)
        req = dict(op='submit',version=3,approved=True,submissionId=key,
                   destination=str(self.queue.library),rows=[item,item])
        reply = self.queue.action(req)
        self.assertEqual([a['index'] for a in reply['accepted']],[0])
        self.restart()
        lookup = self.queue.action(dict(op='reviewReceipt',submissionIds=[key,'y'*32]))
        self.assertEqual(lookup['receipts'],{key:dict(accepted=reply['accepted'])})
        self.assertEqual(self.queue.action(req)['accepted'],reply['accepted'])
        self.assertFalse(self.queue.waiting)
        self.assertEqual(len(self.queue.pending),1)
        with self.assertRaises(pocket.Problem):
            self.queue.action(dict(req,rows=[item]))

    def test_failed_checkpoint_does_not_start_job(self):
        with patch.object(pocket,'save_json',side_effect=OSError()),self.assertRaises(pocket.Problem):
            self.queue.action(dict(op='submit',version=3,approved=True,submissionId='a'*32,
                                   destination=str(self.queue.library),rows=[row(url=NEW)]))
        self.assertFalse(self.queue.waiting or self.queue.active)

    def test_regrant_during_destination_check_cannot_authorize_old_click(self):
        q = self.queue
        original = q.folder
        def regrant(*args,**kwargs):
            q.update(dict(q.config,rights=False))
            q.update(dict(q.config,rights=True))
            return original(*args,**kwargs)
        with patch.object(q,'folder',side_effect=regrant),self.assertRaises(pocket.Problem):
            q.action(dict(op='submit',approved=True,version=3,rows=[row(url=NEW)],submissionId='a'*32,
                          destination=str(q.library)))
        self.assertFalse(q.waiting or q.review_receipts)

    def test_shared_path_keeps_each_source_measurement_and_its_own_expiry(self):
        q = self.queue
        folder = self.base/'compare'
        folder.mkdir()
        sample(folder/'Example.mkv')
        q.action(dict(op='comparisonFolder',approved=True,path=str(folder),add=True))
        hit, = q.action(dict(op='compareNames',names=[['Example']],includeCandidates=True))['candidates'][0]
        info = page_info()
        other = page_info('https://example.org/other')
        for video in [info,other]:
            q.action(dict(op='inspectCandidate',token=hit['token'],version=3,folderVersion=q.folder_version,
                          info=video))
            self.now += 3
        def approve(video):
            job = dict(id=video['id'],info=video,override=False,fixedQuality=True,height=1080)
            q.approve_upgrade(job,dict(folderVersion=q.folder_version,upgrade=dict(approved=True,id=video['id'],
                sourceId=video['sourceId'],height=1080,remove=False,tokens=[hit['token']])))
        approve(info)
        self.now = 7300
        with self.assertRaises(pocket.Problem):
            approve(info)
        approve(other)
        self.now = 200
        self.restart()
        q = self.queue
        hit, = q.action(dict(op='compareNames',names=[['Example']],includeCandidates=True))['candidates'][0]
        for video in [info,other]:
            result = q.action(dict(op='inspectCandidate',token=hit['token'],version=3,
                                   folderVersion=q.folder_version,info=video))
            self.assertTrue(result['reused'])

    def test_completed_open_file_only_uses_verified_occurrence_after_restart(self):
        q = self.queue
        q.action(dict(op='settings',embeddingMode='off',metadata=True))
        q.fetch = lambda job,path,pacer: sample(path.with_suffix('.mp4')) or path.with_suffix('.mp4').rename(path)
        q.action(dict(op='submit',approved=True,version=3,destination=str(q.library),
                      rows=[row(url=NEW,height=720)]))
        job = q.waiting.popleft()
        q.active[job['id']] = job
        q.run(job)
        video = q.library/job['filename']
        self.assertNotIn('savedFileId',video.with_suffix('.json').read_text())
        with patch.object(pocket.Queue,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            for restart in (False,True):
                if restart:
                    self.restart()
                    q = self.queue
                    with self.assertRaises(pocket.Problem):
                        q.action(request)
                self.assertTrue(q.history[0]['canOpenFile'])
                request = dict(op='openCompletedFile',ticket=q.history[0]['ticket'])
                q.action(request)
                opener.assert_called_once_with(str(video))
                opener.reset_mock()
                with self.assertRaises(pocket.Problem):
                    q.action(dict(request,path=str(video)))
            stamp = video.stat()
            with video.open('r+b') as stream:
                stream.write(b'changed')
            os.utime(video,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            with self.assertRaises(pocket.Problem):
                q.action(request)
            moved = video.with_suffix('.old')
            video.rename(moved)
            with self.assertRaises(pocket.Problem):
                q.action(request)
            video.symlink_to(moved)
            with self.assertRaises(pocket.Problem):
                q.action(request)
            video.unlink()
            video.write_bytes(moved.read_bytes())
            with self.assertRaises(pocket.Problem):
                q.action(request)
            opener.assert_not_called()


    def test_receipt_lookup_shares_admission_boundary(self):
        q = self.queue
        original = q.review_data
        def check(data):
            self.assertTrue(q.admission.locked())
            return original(data)
        with patch.object(q,'review_data',side_effect=check):
            self.assertEqual(q.action(dict(op='reviewReceipt',submissionIds=['x'*32])),dict(receipts={}))

    def test_saved_queue_write_failure_cannot_create_phantom_receipt(self):
        q = self.queue
        item = row(url=NEW)
        key = item['info']['id']
        q.replace_pending({key:720})
        req = dict(op='submit',version=3,approved=True,submissionId='x'*32,
                   destination=str(q.library),rows=[item])
        save = pocket.save_json
        for path in (q.pending_path,q.session_path):
            def fail(target,payload):
                if target==path and (target==q.pending_path or 'reviewReceipts' in payload):
                    raise OSError
                save(target,payload)
            with patch.object(pocket,'save_json',side_effect=fail),self.assertRaises(pocket.Problem):
                q.action(req)
            self.assertFalse(q.waiting or q.review_receipts)
            self.assertEqual(q.pending,{key:720})
            self.restart()
            q = self.queue
            self.assertFalse(q.review_receipts)
            self.assertEqual(q.pending,{key:720})
        self.assertEqual(len(q.action(req)['accepted']),1)
        self.assertFalse(q.pending)

    def test_review_diagnostics_allow_bounded_phase_durations(self):
        event = dict(event='review_files',total=292,reviewed=292,reused=291,probed=1,
                     readMs=0,paceMs=1,networkMs=2,submissionMs=3,renderMs=4)
        pocket.log_entry(event,100)
        with self.assertRaises(pocket.Problem):
            pocket.log_entry(dict(event,networkMs=-1),100)

    def test_revocation_during_probe_cannot_repopulate_measurements(self):
        q = self.queue
        root = self.base/'compare'
        root.mkdir()
        sample(root/'Example.mkv')
        q.action(dict(op='comparisonFolder',approved=True,path=str(root),add=True))
        def inspect():
            hit, = q.action(dict(op='compareNames',names=[['Example']],includeCandidates=True))['candidates'][0]
            return q.action(dict(op='inspectCandidate',token=hit['token'],version=3,
                                  folderVersion=q.folder_version,info=page_info()))
        original = pocket.inspect_media
        def revoke(*args):
            result = original(*args)
            q.action(dict(op='settings',rights=False))
            q.action(dict(op='settings',rights=True))
            return result
        with patch.object(pocket,'inspect_media',side_effect=revoke),self.assertRaises(pocket.Problem):
            inspect()
        self.assertFalse(inspect()['reused'])

    def test_regrant_while_waiting_for_another_admission_invalidates_request(self):
        q = self.queue
        @contextmanager
        def wait_for_prior_submission():
            q.update(dict(q.config,rights=False))
            q.update(dict(q.config,rights=True))
            yield
        q.admission = wait_for_prior_submission()
        with self.assertRaises(pocket.Problem):
            q.action(dict(op='submit',approved=True,version=3,rows=[row(url=NEW)],submissionId='a'*32,
                          destination=str(q.library)))
        self.assertFalse(q.waiting or q.review_receipts)

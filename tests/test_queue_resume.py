"""Queue recovery through the helper API with disposable local files."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import Mock, patch

from discovery import HOSTS
import pocket
from test_candidate_tagging import page_info


SIGNED_MEDIA = 'https://cdn.example.org/fixture.mp4?signature=synthetic-transfer-credential'


class QueueResume(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.library = self.base/'Downloads'
        self.library.mkdir()
        self.archive = self.base/'Archive'
        self.archive.mkdir()
        self.prefs = self.base/'limits.json'
        self.fetch = Mock(side_effect=AssertionError('Transfer attempted'))
        self.restart()
        self.q.action(dict(op='settings',rights=True,metadata=False))
        self.q.action(dict(op='pause',paused=True))

    def restart(self):
        self.q = pocket.Queue(self.library,fetch=self.fetch,prefs=self.prefs,
                              clock=lambda:100,monotonic=lambda:100,browser=lambda:False)

    @staticmethod
    def info(index):
        page = f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=recovery{index:04d}'
        return dict(page_info(page),title=f'Fixture {index:03d}')

    def destination(self):
        place = self.q.action(dict(op='status'))['destination']
        return dict(path=place['path'],folderId=place['folderId'])

    def approved_row(self, info, destination, **extra):
        return dict(id=info['id'],sourceId=info['sourceId'],sourcePage=info['sourcePage'],
                    title=info['title'],height=1080,fixedQuality=True,
                    editedTags=['reviewed'],destination=destination,**extra)

    def approval(self, rows, batch='1'*32):
        return dict(op='saveRecovery',version=1,approved=True,batchId=batch,
                    folderVersion=self.q.folder_version,rows=rows)

    def recover(self):
        return self.q.action(dict(op='queueRecovery'))['rows']

    def submission(self, info, saved, index, *, upgrade=None, changed=False):
        row = dict(info=info,best=dict(url=SIGNED_MEDIA,height=saved['height'],ext='mp4'),
                   fixedQuality=saved['fixedQuality'],tab='c'*32)
        for field in ('editedTags','playlistMeta','recoveryKey'):
            if field in saved:
                row[field] = saved[field]
        if changed:
            row['recoveryChanged'] = True
        destination = saved['destination']
        request = dict(op='submit',version=3,approved=True,submissionId=f'{index:032x}',
                       rows=[row],destination=destination['path'],folderId=destination['folderId'])
        if upgrade:
            request.update(op='upgrade',folderVersion=self.q.folder_version,
                           upgrade=dict(approved=True,id=info['id'],sourceId=info['sourceId'],
                                        height=saved['height'],**upgrade))
        return request

    def candidate_hits(self, infos):
        return self.q.action(dict(op='compareNames',refresh=True,includeCandidates=True,
                                  names=[[info['title']] for info in infos]))['candidates']

    def inspected_copies(self, infos):
        # Only media decoding is stubbed. Each real file is opened and its stamp rechecked.
        with patch.object(pocket,'inspect_media',side_effect=lambda *args: (
                dict(quality=720,exact=False,blocked=''),[],{})):
            result = []
            for info,hits in zip(infos,self.candidate_hits(infos)):
                hit, = hits
                checked = self.q.action(dict(op='inspectCandidate',version=3,info=info,
                                             token=hit['token'],folderVersion=self.q.folder_version))
                self.assertEqual(checked['quality'],720)
                self.assertEqual(checked['fileStamp'],hit['fileStamp'])
                result.append(hit)
            return result

    def upgrade_rows(self, infos):
        for info in infos:
            (self.archive/f"{info['title']}.mp4").write_bytes(b'synthetic original')
        self.q.action(dict(op='comparisonFolder',path=str(self.archive),approved=True,add=True))
        destination = self.destination()
        hits = self.inspected_copies(infos)
        rows = [self.approved_row(info,destination,playlistMeta=dict(title='Fixture playlist',tags=['group']),
                                  upgrade=dict(tokens=[hit['token']],remove=bool(index%2)))
                for index,(info,hit) in enumerate(zip(infos,hits))]
        return rows,hits

    def persistent_request(self,rows,batch='7'*32):
        target = self.destination()
        for row in rows:
            row.setdefault('info',dict(self.info(int(row['title'].split()[-1]))))
            row.setdefault('best',dict(url=SIGNED_MEDIA,height=row['height'],ext='mp4'))
        return dict(self.approval(rows,batch),persistent=True,routeVersion=self.q.route_version,
                    folderId=target['folderId'],destination=target['path'],**self.q.config)

    def test_338_accepted_at_final_partition_and_drained_without_a_panel(self):
        self.q.action(dict(op='settings',maxReview=400,pattern='original-{title}',embeddingMode='off'))
        target = self.destination()
        items = [dict(self.approved_row(self.info(i),target),height=720) for i in range(338)]
        request = self.persistent_request(items)
        for offset in range(0,338,64):
            part = dict(request,rows=items[offset:offset+64],total=338,offset=offset)
            reply = self.q.action(part)
            if offset+64<338:
                self.assertEqual(reply,dict(staged=offset+64))
                self.assertFalse(self.q.waiting)
        self.assertEqual(len(reply['added']),338)
        tickets = list(reply['added'])
        self.assertEqual(reply['accepted'],[dict(index=i,ticket=t) for i,t in enumerate(tickets)])
        self.assertNotIn(SIGNED_MEDIA,self.q.session_path.read_text())
        self.q.action(dict(op='settings',minimum=1080,pattern='changed-{title}',nameLimit=64,metadata=True))
        self.restart()
        self.q.tick(100)
        self.assertEqual([j['ticket'] for j in self.q.waiting],tickets)
        self.assertEqual(list(self.q.attention_items()),[])
        self.fetch.assert_not_called()
        order = []
        def download(job,stage,pacer):
            self.assertEqual(job['url'],'https://cdn.example.org/fresh.mp4')
            self.assertEqual(job['reviewMinimum'],720)
            stage.write_bytes(job['id'].encode())
            job['received'] = stage.stat().st_size
            order.append(job['id'])

        def discovery(client,page,**kw):
            return dict(identified=True,page=page,files=[dict(url='https://cdn.example.org/fresh.mp4',
                         ext='mp4',height=720)],streams=[],fallback=True)

        # Decode and HTTP boundaries use fixtures. The real scheduler, refresh,
        # publication, history and session writes run for all 338 tickets.
        self.q.pause_queue(False)
        for end in (169,338):
            self.q.fetch = download
            self.q.browser = lambda:True
            threads = []
            def capture(thread):
                threads.append(thread)
            with patch.object(pocket.threading.Thread,'start',capture),patch.object(self.q,'discover',discovery), \
                    patch.object(pocket,'review_direct'),patch.object(pocket,'verify',return_value=dict(height=720,width=1280)), \
                    patch.object(pocket.random,'uniform',return_value=0),patch.object(self.q,'check_destination',
                        return_value=dict(target,source='Test folder')):
                self.q.tick(101)
                while threads and len(order)<end:
                    threads.pop(0).run()
            self.assertEqual(len(self.q.records),end)
            if end==169:
                # Crash with work already claimed by workers. The next helper
                # starts its tick with no panel, click or explicit resume call.
                self.restart()
                self.assertFalse(self.q.paused)
                self.assertEqual([job['ticket'] for job in self.q.waiting],tickets[end:])
        self.assertEqual(order,[row['id'] for row in items])
        self.assertEqual([len(self.q.records[key]) for key in order],[1]*338)
        self.assertEqual({f.name for f in self.library.iterdir()},{'original-'+r['title']+'.mp4' for r in items})
        self.restart()
        self.assertFalse(self.q.waiting or self.q.pending)
        self.assertEqual(sum(map(len,self.q.records.values())),338)

    def test_malformed_instruction_isolated_and_private_selection_stays_unresolved(self):
        target = self.destination()
        rows = [self.approved_row(self.info(i),target) for i in range(4)]
        self.q.action(self.persistent_request(rows[:3]))
        self.q.action(self.submission(self.info(3),rows[3],9))
        data = json.loads(self.q.session_path.read_text())
        data['instructions'][rows[0]['id']]['settings']['metadata'] = 'bad'
        data['recovery']['rows'][1]['destination']['folderId'] = 'bad'
        self.q.session_path.write_text(json.dumps(data))
        self.restart()
        self.assertFalse(self.q.session_error)
        self.assertEqual([j['id'] for j in self.q.waiting],[rows[2]['id']])
        self.assertEqual([r['id'] for r in self.q.attention_rows()],[rows[i]['id'] for i in (0,1,3)])
        self.q.tick(100)
        self.assertEqual([j['id'] for j in self.q.waiting],[rows[2]['id']])

    def test_upgrade_restarts_with_frozen_copy_and_current_revocation(self):
        rows,_ = self.upgrade_rows([self.info(1)])
        rows[0]['upgrade']['remove'] = True
        self.q.action(self.persistent_request(rows))
        before = self.q.waiting[0]
        self.restart()
        after, = self.q.waiting
        self.assertEqual(pocket.recovery_copies(before),pocket.recovery_copies(after))
        self.assertTrue(after['removeCopies'])
        self.q.check_upgrade(after)
        self.q.recheck_upgrade_paths(after)
        copy, = after['upgradeCopies']
        Path(copy.path).write_bytes(b'changed')
        with self.assertRaises(pocket.Problem):
            self.q.recheck_upgrade_paths(after)
        with patch.object(self.q,'published_media',return_value={}):
            self.q.finish_upgrade(after,True)
        self.assertTrue(after['cleanup'][0]['result'].startswith('Kept'))
        self.assertEqual(Path(copy.path).read_bytes(),b'changed')
        self.q.action(dict(op='settings',rights=False))
        self.restart()
        self.q.action(dict(op='settings',rights=True))
        self.restart()
        self.q.tick(100)
        self.assertFalse(self.q.waiting)
        self.assertEqual([r['id'] for r in self.q.attention_rows()],[rows[0]['id']])

    def test_legacy_approval_requires_live_matching_destination_and_safe_source(self):
        target = self.destination()
        rows = [self.approved_row(self.info(i),target) for i in range(3)]
        rows[1]['destination'] = dict(target,folderId='1:1')
        rows[2]['sourceWithheld'] = True
        self.q.action(self.approval(rows))
        self.restart()
        self.q.tick(100)
        self.assertEqual([j['id'] for j in self.q.waiting],[rows[0]['id']])
        self.assertEqual([r['id'] for r in self.q.attention_rows()],[rows[1]['id'],rows[2]['id']])

    def test_restored_site_wait_keeps_server_deadline_and_refused_addresses_private(self):
        target = self.destination()
        rows = [self.approved_row(self.info(i),target) for i in range(2)]
        self.q.action(self.persistent_request(rows))
        first = self.q.waiting[0]
        self.q.random_fraction = lambda:0
        error = pocket.Denied('Media refused',status=403,retryAfter='120')
        self.assertTrue(self.q.schedule_failure(first,error))
        self.q.checkpoint()
        self.restart()
        first,second = self.q.waiting
        hold = self.q.site_holds['ph']
        self.assertFalse(self.q.may_start(first))
        self.assertFalse(self.q.may_start(second))
        self.assertEqual(hold.until,220)
        self.assertEqual(hold.preferred,first['ticket'])
        self.assertIn(SIGNED_MEDIA,first['refusedUrls'])
        self.assertNotIn(SIGNED_MEDIA,self.q.session_path.read_text())
        hold.manual = True
        self.q.checkpoint()
        self.restart()
        self.assertTrue(self.q.site_holds['ph'].manual)

    def test_individual_pause_survives_restart_without_holding_other_tickets(self):
        target = self.destination()
        rows = [self.approved_row(self.info(i),target) for i in range(2)]
        self.q.action(self.persistent_request(rows))
        held = self.q.waiting.popleft()
        held.update(state='Downloading',ready=Event(),manual_hold=True)
        self.q.active[held['id']] = held
        self.q.checkpoint()
        self.restart()
        with patch.object(pocket.threading.Thread,'start'):
            self.q.action(dict(op='pause',paused=False))
            self.assertEqual(list(self.q.active),[rows[1]['id']])
            held, = self.q.waiting
            self.assertTrue(self.q.summary(held)['held'])
            self.q.action(dict(op='hold',id=held['id'],ticket=held['ticket'],paused=False))
            self.assertIn(held['id'],self.q.active)

    def test_persistent_admission_rejects_wrong_route_and_changed_copy_as_one_batch(self):
        rows,_ = self.upgrade_rows([self.info(1)])
        other = self.approved_row(self.info(0),self.destination())
        request = self.persistent_request([other,*rows])
        original = self.archive/(rows[0]['title']+'.mp4')
        original.write_bytes(b'changed')
        with self.assertRaises(pocket.Problem):
            self.q.action(request)
        self.assertFalse(self.q.waiting or self.q.review_receipts)
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(request,rows=[dict(other,destination=dict(path='/wrong',folderId='2:2'))]))
        self.assertFalse(self.q.waiting or self.q.review_receipts)
        self.assertEqual(original.read_bytes(),b'changed')

    def test_saved_hls_audio_and_page_header_policy_survive_without_signed_manifest(self):
        info = self.info(1)
        origin = 'https://'+pocket.urlsplit(info['sourcePage']).netloc
        variant = pocket.hls.Variant(1080,'Original soundtrack',(SIGNED_MEDIA,),language='es')
        choice = pocket.hls.Choice(info['id'],variant,((SIGNED_MEDIA,'digest'),),(),segments=1,
                                   refresh_policy=(origin,True))
        self.q.choices['temporary-choice'] = (200,choice)
        row = self.approved_row(info,self.destination(),fixedAudio=True,
            best=dict(kind='hls',choice='temporary-choice',height=1080,ext='mp4'))
        self.q.action(self.persistent_request([row]))
        raw = self.q.session_path.read_text()
        self.assertNotIn(SIGNED_MEDIA,raw)
        self.assertNotIn('temporary-choice',raw)
        self.restart()
        job, = self.q.waiting
        self.assertEqual(job['refreshPolicy'],(origin,True))
        self.assertEqual(job['fixedAudio'],('Original soundtrack','es'))
        self.assertTrue(job['refreshOnRetry'])

    def test_forged_saved_file_stamp_leaves_single_selection_unresolved(self):
        rows,_ = self.upgrade_rows([self.info(1)])
        rows[0]['upgrade']['remove'] = True
        self.q.action(self.persistent_request(rows))
        doc = json.loads(self.q.session_path.read_text())
        doc['instructions'][rows[0]['id']]['originals'][0]['stamp'][2] += 1
        self.q.session_path.write_text(json.dumps(doc))
        self.restart()
        self.assertFalse(self.q.waiting)
        row, = self.q.attention_rows()
        self.assertEqual(row['id'],rows[0]['id'])
        self.assertEqual((self.archive/(rows[0]['title']+'.mp4')).read_bytes(),b'synthetic original')

    def test_copy_permission_revoked_then_reenabled_stays_revoked_on_restart(self):
        rows,_ = self.upgrade_rows([self.info(1)])
        rows[0]['upgrade']['remove'] = True
        self.q.action(self.persistent_request(rows))
        for add in (False,True):
            self.q.action(dict(op='comparisonFolder',path=str(self.archive),approved=True,add=add,
                               folderVersion=self.q.folder_version))
        self.restart()
        job, = self.q.waiting
        with self.assertRaises(pocket.Problem):
            self.q.check_upgrade(job)

    def test_crash_during_single_refusal_recheck_does_not_issue_a_second_request(self):
        row = self.approved_row(self.info(1),self.destination())
        self.q.action(self.persistent_request([row]))
        job, = self.q.waiting
        self.assertTrue(self.q.schedule_failure(job,pocket.Denied('Media refused',status=403)))
        snapshots = []
        def interrupted(*args,**kwargs):
            snapshots.append(self.q.session_path.read_bytes())
            raise pocket.NoReplacement('Unavailable')
        def run_trial():
            job = self.q.waiting.popleft()
            job['ready'] = Event()
            job['ready'].set()
            self.q.active[job['id']] = job
            self.q.run(job)
        with patch.object(self.q,'discover',side_effect=interrupted):
            run_trial()
        self.assertEqual(len(snapshots),1)
        self.q.session_path.write_bytes(snapshots[0])
        self.restart()
        with patch.object(self.q,'discover',side_effect=AssertionError('Repeated refused request')) as discover:
            run_trial()
        discover.assert_not_called()
        self.assertIn(row['id'],self.q.failed)
        self.fetch.assert_not_called()

    def test_manual_site_hold_survives_restart_with_only_a_failed_job(self):
        target = self.destination()
        row = self.approved_row(self.info(1),target)
        self.q.action(self.persistent_request([row]))
        job = self.q.waiting.popleft()
        error = pocket.Denied('Source refused',sourcePageFailed=True,status=403)
        self.assertFalse(self.q.schedule_failure(job,error))
        self.q.finish(job,'Site refused the source page')
        self.q.checkpoint()
        self.restart()
        self.assertFalse(self.q.waiting)
        self.assertIn('ph',self.q.site_holds)
        self.assertTrue(self.q.site_holds['ph'].manual)
        later = self.approved_row(self.info(2),target)
        self.q.action(self.persistent_request([later],batch='8'*32))
        self.assertFalse(self.q.may_start(self.q.waiting[0]))
        self.q.action(dict(op='resumeSite',site='ph',revision=self.q.site_holds['ph'].revision))
        self.assertTrue(self.q.may_start(self.q.waiting[0]))

    def test_firefox_return_releases_accepted_download_without_panel_after_idle_timeout(self):
        for i,policy in enumerate(('pause','finish')):
            with self.subTest(policy=policy):
                self.q.action(dict(op='settings',closePolicy=policy))
                row = self.approved_row(self.info(i),self.destination())
                self.q.action(self.persistent_request([row],batch=str(i+5)*32))
                self.q.action(dict(op='pause',paused=False))
                self.restart()
                with patch.object(pocket.threading.Thread,'start'):
                    deadline = 100+pocket.IDLE_SECONDS+1
                    self.q.tick(100)
                    self.q.tick(deadline)
                    self.assertFalse(self.q.stopping)
                    self.assertFalse(self.q.active)
                    self.q.browser = lambda:True
                    self.q.tick(deadline+1)
                self.assertIn(row['id'],self.q.active)
                self.q.active.clear()
                self.q.checkpoint()
                self.restart()
                self.q.action(dict(op='pause',paused=True))

    def test_globally_paused_persistent_work_can_still_sleep(self):
        self.q.action(dict(op='settings',closePolicy='pause'))
        row = self.approved_row(self.info(1),self.destination())
        self.q.action(self.persistent_request([row]))
        self.restart()
        self.q.tick(100)
        self.q.tick(100+pocket.IDLE_SECONDS+1)
        self.assertTrue(self.q.stopping)
        self.restart()
        self.assertTrue(self.q.paused)
        self.assertEqual([job['id'] for job in self.q.waiting],[row['id']])

    def test_waiting_tag_edits_survive_restart_through_supported_queue_action(self):
        row = self.approved_row(self.info(1),self.destination())
        ticket, = self.q.action(self.persistent_request([row]))['added']
        self.q.action(dict(op='editWaitingTags',tickets=[ticket],edit=dict(mode='replace',tags=['effective'])))
        self.restart()
        job, = self.q.waiting
        self.assertEqual(job['ticket'],ticket)
        self.assertEqual(job['info']['tags'],['effective'])
        self.assertEqual(job['editedTags'],['effective'])
        self.assertFalse(self.q.pending)

    def test_one_hundred_upgrades_survive_interruption_after_thirty_seven_admissions(self):
        infos = [self.info(index) for index in range(100)]
        rows,hits = self.upgrade_rows(infos)
        unrelated = self.info(100)
        draft = dict(version=1,id='d'*32,mode='group',items=[],
                     rows=[dict(info=unrelated,checked=True)])
        revision = self.q.action(dict(op='reviewDraft'))['revision']
        self.q.action(dict(op='saveReviewDraft',revision=revision,draft=draft))
        draft_bytes = self.q.draft_path.read_bytes()

        approval = self.approval(rows)
        initial = self.q.action(approval)['rows']
        self.assertEqual(self.q.action(approval)['rows'],initial)
        self.assertEqual([row['id'] for row in initial],[info['id'] for info in infos])
        self.assertFalse(self.q.waiting or self.q.active)
        self.assertEqual({row['state'] for row in self.recover()},{'approved'})
        self.fetch.assert_not_called()

        for index,(info,approved,row) in enumerate(zip(infos,initial,rows)):
            if index == 37:
                break
            request = self.submission(info,approved,index+1,upgrade=row['upgrade'])
            reply = self.q.action(request)
            self.assertEqual(len(reply['accepted']),1)
        waiting = list(self.q.waiting)
        self.assertEqual([job['id'] for job in waiting],[info['id'] for info in infos[:37]])
        self.assertEqual([row['state'] for row in self.recover()],['waiting']*37+['approved']*63)

        # Publish the first verified result, then simulate a crash before the session checkpoint.
        saved = waiting[0]
        saved['partial'] = pocket.staging_folder(self.base)
        self.addCleanup(saved['partial'].cleanup)
        stage = Path(saved['partial'].name)/'video'
        stage.write_bytes(b'already verified')
        self.assertEqual(self.q.publish(saved,stage,dict(height=1080,width=1920)),'Saved')
        before = self.q.session_path.read_bytes()
        self.assertEqual(json.loads(before)['choices'][0]['id'],saved['id'])
        self.restart()
        self.assertNotIn(saved['id'],[row['id'] for row in self.recover()])

        # Both a never-admitted skip and a cancellation of a live attempt stay excluded.
        skipped, = [row for row in self.recover() if row['id']==infos[38]['id']]
        self.q.action(dict(op='skipRecovery',id=skipped['id'],recoveryKey=skipped['recoveryKey']))
        cancelled, = [row for row in self.recover() if row['id']==infos[1]['id']]
        cancel_request = self.submission(infos[1],cancelled,201,upgrade=dict(
            tokens=[self.inspected_copies([infos[1]])[0]['token']],remove=True))
        accepted, = self.q.action(cancel_request)['accepted']
        self.q.action(dict(op='cancel',id=cancelled['id'],ticket=accepted['ticket']))
        status = self.q.action(dict(op='status'))
        self.assertTrue(next(j for j in status['jobs'] if j['ticket']==accepted['ticket'])['userCancelled'])
        self.assertEqual(self.q.action(dict(op='badge'))['cancelled'],1)
        self.restart()

        restored = self.recover()
        indices = [i for i in range(100) if i not in (0,1,38)]
        self.assertEqual([row['id'] for row in restored],[infos[i]['id'] for i in indices])
        self.assertEqual([row['state'] for row in restored],['saved']*35+['approved']*62)
        for row,index in zip(restored,indices):
            with self.subTest(index=index):
                expected = rows[index]
                for field in ('sourceId','sourcePage','fixedQuality','height','editedTags',
                              'playlistMeta','destination'):
                    self.assertEqual(row[field],expected[field])
                self.assertIs(row['upgrade'],True)
                self.assertIs(row['remove'],bool(index%2))
                hit = hits[index]
                self.assertEqual(row['copies'],[dict(path=hit['path'],stamp=hit['fileStamp'],quality=720)])
        self.assertEqual(self.q.action(approval)['rows'],restored)
        self.assertEqual(self.q.draft_path.read_bytes(),draft_bytes)
        self.assertEqual(self.q.action(dict(op='reviewDraft'))['draft'],draft)
        self.assertEqual(len(list(self.archive.glob('*.mp4'))),100)
        self.assertFalse(self.q.waiting or self.q.active)
        self.fetch.assert_not_called()

    def ticket_request(self, op, row):
        return dict(op=op,id=row['id'],ticket=row['ticket'],recoveryKey=row['recoveryKey'],
                    folderVersion=self.q.folder_version)

    def occupy_transfer_slot(self):
        self.q.browser = lambda:True
        self.q.action(dict(op='settings',parallel=1))
        info = self.info(900)
        self.q.action(self.submission(info,self.approved_row(info,self.destination()),901))
        blocker = self.q.waiting.popleft()
        blocker.update(state='Downloading',ready=Event(),run_paused=True)
        blocker['ready'].set()
        self.q.active[blocker['id']] = blocker
        return blocker

    def test_selected_live_tickets_resume_without_starting_excluded_waiting_jobs(self):
        self.q.browser = lambda:True
        self.q.action(dict(op='settings',parallel=3))
        infos = [self.info(index) for index in range(4)]
        destination = self.destination()
        approved = self.q.action(self.approval([self.approved_row(info,destination) for info in infos]))['rows']
        for index,(info,row) in enumerate(zip(infos,approved)):
            self.q.action(self.submission(info,row,index+1))

        held = self.q.waiting.popleft()
        held.update(state='Downloading',ready=Event(),run_paused=False)
        held['ready'].set()
        self.q.active[held['id']] = held
        self.q.action(dict(op='hold',id=held['id'],ticket=held['ticket'],paused=True))
        self.assertTrue(held['manual_hold'])
        self.assertFalse(held['ready'].is_set())

        failed = self.q.waiting.popleft()
        partial = TemporaryDirectory(dir=self.base)
        self.addCleanup(partial.cleanup)
        staged = Path(partial.name)/'video'
        staged.write_bytes(b'part')
        failed.update(partial=partial,received=4,total=8,etag='"fixture"')
        self.q.finish(failed,'Network timeout')
        excluded, waiting = self.q.waiting
        rows = {row['id']:row for row in self.recover()}
        self.assertEqual({key:row['state'] for key,row in rows.items()},
                         {held['id']:'paused',failed['id']:'failed',
                          excluded['id']:'waiting',waiting['id']:'waiting'})
        self.assertEqual(rows[held['id']]['ticket'],held['ticket'])
        self.assertEqual(rows[failed['id']]['ticket'],failed['ticket'])
        self.assertEqual(rows[failed['id']]['partialBytes'],4)

        with patch.object(pocket.threading.Thread,'start') as worker:
            for job in (held,failed,waiting):
                self.assertEqual(self.q.action(self.ticket_request('checkTicket',rows[job['id']])),dict(ready=True))
            with self.assertRaises(pocket.Problem):
                self.q.action(self.ticket_request('resumeTicket',rows[held['id']]))
            worker.assert_not_called()
            self.assertFalse(held['ready'].is_set())
            self.assertEqual(list(self.q.waiting),[excluded,waiting])

            self.q.action(dict(op='editWaitingTags',tickets=[waiting['ticket']],
                               edit=dict(mode='replace',tags=['changed in another tab'])))
            with self.assertRaises(pocket.Problem):
                self.q.action(dict(self.ticket_request('resumeTicket',rows[waiting['id']]),approved=True))
            worker.assert_not_called()
            rows = {row['id']:row for row in self.recover()}
            for job in (held,failed,waiting):
                self.q.action(dict(self.ticket_request('resumeTicket',rows[job['id']]),approved=True))
            self.assertEqual(worker.call_count,2)

        self.assertTrue(self.q.paused)
        self.assertTrue(held['ready'].is_set())
        self.assertEqual(list(self.q.waiting),[excluded])
        self.assertEqual(set(self.q.active),{held['id'],failed['id'],waiting['id']})
        retried = self.q.active[failed['id']]
        self.assertIsNot(retried,failed)
        self.assertIs(retried['partial'],partial)
        self.assertEqual((retried['received'],retried['etag']), (4,'"fixture"'))
        self.assertEqual(staged.read_bytes(),b'part')
        self.fetch.assert_not_called()

    def test_lost_acceptance_reply_reuses_receipt_across_restarts(self):
        info = self.info(1)
        saved, = self.q.action(self.approval([self.approved_row(info,self.destination())]))['rows']
        request = self.submission(info,saved,1)
        accepted = self.q.action(request)['accepted']
        self.assertEqual(len(accepted),1)
        self.restart()

        receipt = self.q.action(dict(op='reviewReceipt',submissionIds=[request['submissionId']]))
        self.assertEqual(receipt['receipts'],{request['submissionId']:dict(accepted=accepted)})
        for _ in range(2):
            self.assertEqual(self.q.action(request)['accepted'],accepted)
        recovered, = self.recover()
        self.assertEqual((recovered['id'],recovered['state']),(info['id'],'saved'))
        self.assertNotEqual(recovered['recoveryKey'],saved['recoveryKey'])
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(request,submissionId='b'*32))
        self.assertFalse(self.q.waiting or self.q.active)
        self.fetch.assert_not_called()

    def test_concurrent_tabs_admit_one_attempt_per_row(self):
        for separate_receipts in (False,True):
            with self.subTest(separate_receipts=separate_receipts):
                info = self.info(1+separate_receipts)
                saved, = self.q.action(self.approval([self.approved_row(info,self.destination())],
                                                     batch=str(1+separate_receipts)*32))['rows']
                barrier = Barrier(2)
                def submit(index):
                    barrier.wait(timeout=5)
                    try:
                        return self.q.action(self.submission(info,saved,1 if not separate_receipts else index+2))
                    except pocket.Problem as exc:
                        return exc
                with ThreadPoolExecutor(max_workers=2) as tabs:
                    replies = list(tabs.map(submit,(0,1)))
                admitted, = [job for job in self.q.waiting if job['id']==info['id']]
                expected = [dict(index=0,ticket=admitted['ticket'])]
                successes = [reply['accepted'] for reply in replies if isinstance(reply,dict)]
                self.assertEqual(successes,[expected] if separate_receipts else [expected,expected])
        self.fetch.assert_not_called()

    def test_existing_session_choice_is_recoverable_without_removal_authority(self):
        info = self.info(1)
        path = self.q.session_path
        path.write_text(json.dumps(dict(version=1,paused=True,completed=[],choices=[
            dict(id=info['id'],title=info['title'],height=1080,sourcePage=info['sourcePage'],
                 sourceId=info['sourceId'],fixedQuality=True,editedTags=['legacy'],lastSave=None)])))
        self.restart()

        restored, = self.recover()
        self.assertEqual((restored['id'],restored['state'],restored['editedTags']),
                         (info['id'],'saved',['legacy']))
        self.assertFalse(restored.get('remove'))
        self.assertFalse(restored.get('copies'))
        self.assertFalse(self.q.waiting or self.q.active)
        approved_destination = dict(restored,destination=self.destination())
        reply = self.q.action(self.submission(info,approved_destination,1))
        self.assertEqual(len(reply['accepted']),1)
        self.fetch.assert_not_called()

    def test_unknown_recovery_version_survives_an_older_helper_write(self):
        path = self.q.session_path
        data = json.loads(path.read_bytes())
        unknown = dict(version=900,rows=[dict(future=dict(videos=['different schema']))])
        path.write_text(json.dumps(dict(data,recovery=unknown)))
        self.restart()
        with self.assertRaisesRegex(pocket.Problem,'private/session'):
            self.recover()
        self.assertTrue(self.q.action(dict(op='pause',paused=False))['sessionError'])
        with self.assertRaises(pocket.Problem):
            info = self.info(1)
            self.q.action(self.approval([self.approved_row(info,self.destination())]))
        self.assertEqual(json.loads(path.read_bytes())['recovery'],unknown)
        self.assertFalse(self.q.waiting or self.q.active)

    def test_checkpoint_failure_cannot_approve_or_admit_a_phantom_job(self):
        info = self.info(1)
        destination = self.destination()
        approval = self.approval([self.approved_row(info,destination)])
        path = self.q.session_path
        originally = path.read_bytes()
        save = pocket.save_json
        def fail(target,payload):
            if target==path:
                raise OSError('synthetic full filesystem')
            return save(target,payload)
        with patch.object(pocket,'save_json',side_effect=fail),self.assertRaises(pocket.Problem):
            self.q.action(approval)
        self.assertEqual(path.read_bytes(),originally)
        self.assertFalse(self.q.waiting or self.q.active)
        self.restart()
        self.assertFalse(self.recover())
        self.q.action(dict(op='pause',paused=True))

        saved, = self.q.action(approval)['rows']
        durable = path.read_bytes()
        request = self.submission(info,saved,1)
        def fail_admission(target,payload):
            if target==path and request['submissionId'] in payload.get('reviewReceipts',{}):
                raise OSError('synthetic full filesystem')
            return save(target,payload)
        with patch.object(pocket,'save_json',side_effect=fail_admission),self.assertRaises(pocket.Problem):
            self.q.action(request)
        self.assertFalse(self.q.waiting or self.q.active)
        self.assertEqual(path.read_bytes(),durable)

        self.restart()
        restored, = self.recover()
        self.assertEqual((restored['state'],restored['id']),('approved',info['id']))
        self.assertEqual(self.q.action(dict(op='reviewReceipt',submissionIds=[request['submissionId']])),
                         dict(receipts={}))
        self.q.action(dict(op='pause',paused=True))
        restored, = self.recover()
        self.assertEqual(len(self.q.action(self.submission(info,restored,2))['accepted']),1)
        self.fetch.assert_not_called()

    def test_recovery_checkpoint_excludes_media_credentials_and_live_copy_tokens(self):
        info = self.info(1)
        rows,hits = self.upgrade_rows([info])
        rows[0]['upgrade']['remove'] = True
        saved, = self.q.action(self.approval(rows))['rows']
        request = self.submission(info,saved,1,upgrade=rows[0]['upgrade'])
        with self.assertRaises(pocket.Problem):
            self.q.action(self.submission(info,saved,2,upgrade=dict(rows[0]['upgrade'],remove=False)))
        self.assertFalse(self.q.waiting or self.q.active)
        self.q.action(request)
        raw = self.q.session_path.read_text()
        for secret in (SIGNED_MEDIA,'synthetic-transfer-credential',hits[0]['token'],request['rows'][0]['tab']):
            self.assertNotIn(secret,raw)
        document = json.loads(raw)['recovery']
        self.assertEqual(document['version'],1)
        self.assertTrue(document['rows'][0]['remove'])
        self.assertNotIn('approved',document['rows'][0])
        self.assertNotIn('tokens',document['rows'][0])

        self.restart()
        restored, = self.recover()
        unapproved = self.submission(info,restored,3,upgrade=rows[0]['upgrade'])
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(unapproved,approved=False))
        with self.assertRaises(pocket.Problem):
            self.q.action(unapproved)
        self.assertFalse(self.q.waiting or self.q.active)
        self.assertEqual(Path(hits[0]['path']).read_bytes(),b'synthetic original')
        self.fetch.assert_not_called()

    def test_replacement_copy_requires_a_renewed_decision(self):
        info = self.info(1)
        rows,hits = self.upgrade_rows([info])
        rows[0]['upgrade']['remove'] = True
        self.q.action(self.approval(rows))
        self.restart()
        path = Path(hits[0]['path'])
        path.rename(path.with_name('Moved.mp4'))
        path.write_bytes(b'different file')
        hit, = self.inspected_copies([info])
        self.assertNotEqual(hit['fileStamp'],hits[0]['fileStamp'])
        current, = self.recover()
        self.assertEqual(current['copies'][0]['stamp'],hits[0]['fileStamp'])
        upgrade = dict(tokens=[hit['token']],remove=True)
        with self.assertRaises(pocket.Problem):
            self.q.action(self.submission(info,current,1,upgrade=upgrade))
        self.assertFalse(self.q.waiting or self.q.active)
        renewed = self.submission(info,current,2,upgrade=dict(upgrade,remove=False),changed=True)
        self.assertEqual(len(self.q.action(renewed)['accepted']),1)
        self.assertIs(self.q.waiting[0]['removeCopies'],False)
        self.assertEqual(path.read_bytes(),b'different file')
        self.assertEqual(path.with_name('Moved.mp4').read_bytes(),b'synthetic original')
        self.fetch.assert_not_called()

    def test_destination_replacement_at_same_path_requires_a_renewed_decision(self):
        info = self.info(1)
        destination = self.destination()
        approved = self.approval([self.approved_row(info,destination)])
        self.q.action(approved)

        self.library.rename(self.base/'Renamed downloads')
        self.library.mkdir()
        self.restart()
        fresh_destination = self.destination()
        self.assertNotEqual(fresh_destination['folderId'],destination['folderId'])
        self.assertEqual(fresh_destination['path'],destination['path'])
        restored, = self.recover()
        self.assertEqual(restored['destination'],destination)
        with self.assertRaises(pocket.Problem):
            self.q.action(self.submission(info,restored,1))

        updated = dict(restored,destination=fresh_destination)
        with self.assertRaises(pocket.Problem):
            self.q.action(self.submission(info,updated,2))
        self.assertFalse(self.q.waiting or self.q.active)
        self.assertEqual(len(self.q.action(self.submission(info,updated,3,changed=True))['accepted']),1)
        self.assertEqual(self.q.waiting[0]['location']['folderId'],fresh_destination['folderId'])
        self.fetch.assert_not_called()

    def test_second_panel_cannot_overwrite_approved_keep_while_waiting_for_capacity(self):
        blocker = self.occupy_transfer_slot()
        info = self.info(1)
        rows,hits = self.upgrade_rows([info])
        saved, = self.q.action(self.approval(rows))['rows']
        self.q.action(self.submission(info,saved,1,upgrade=rows[0]['upgrade']))
        job, = self.q.waiting
        current, = self.recover()
        self.assertEqual(current['ticket'],job['ticket'])
        self.assertEqual(current['state'],'waiting')

        check = self.ticket_request('checkTicket',current)
        with patch.object(self.q,'start_job') as worker:
            self.assertEqual(self.q.action(check),dict(ready=True))
            self.assertEqual(self.q.action(check),dict(ready=True))
            resume = self.ticket_request('resumeTicket',current)
            upgrade = dict(approved=True,id=info['id'],sourceId=info['sourceId'],
                           height=1080,tokens=[hits[0]['token']],remove=False)
            self.q.action(dict(resume,approved=True,upgrade=upgrade))
            checkpoint = self.q.session_path.read_bytes()
            with self.assertRaises(pocket.Problem):
                self.q.action(dict(resume,approved=True,upgrade=dict(upgrade,remove=True)))
            worker.assert_not_called()

        self.assertEqual(self.q.session_path.read_bytes(),checkpoint)
        self.assertEqual(self.q.active,{blocker['id']:blocker})
        self.assertEqual(list(self.q.waiting),[job])
        self.assertIs(job['removeCopies'],False)
        self.assertEqual(Path(hits[0]['path']).read_bytes(),b'synthetic original')
        self.fetch.assert_not_called()

    def test_repausing_at_capacity_does_not_enable_an_old_waiting_confirmation(self):
        blocker = self.occupy_transfer_slot()
        info = self.info(1)
        saved, = self.q.action(self.approval([self.approved_row(info,self.destination())]))['rows']
        self.q.action(self.submission(info,saved,1))
        job, = self.q.waiting
        current, = self.recover()
        old = dict(self.ticket_request('resumeTicket',current),approved=True)
        with patch.object(self.q,'start_job') as worker:
            self.q.action(old)
            self.q.action(dict(op='pause',paused=False))
            self.q.action(dict(op='pause',paused=True))
            with self.assertRaises(pocket.Problem):
                self.q.action(old)
            recent = next(row for row in self.recover() if row['id']==job['id'])
            self.assertEqual(recent['ticket'],job['ticket'])
            self.assertNotEqual(recent['recoveryKey'],current['recoveryKey'])
            self.assertEqual(self.q.action(self.ticket_request('checkTicket',recent)),dict(ready=True))
            self.q.action(dict(self.ticket_request('resumeTicket',recent),approved=True))
            worker.assert_not_called()
        self.assertEqual(self.q.active,{blocker['id']:blocker})
        self.assertEqual(list(self.q.waiting),[job])
        self.assertTrue(self.q.paused)
        self.fetch.assert_not_called()

    def test_new_approved_batch_replaces_failed_attempt_in_both_restart_paths(self):
        info = self.info(1)
        initial = self.approved_row(info,self.destination())
        first, = self.q.action(self.approval([initial]))['rows']
        self.q.action(self.submission(info,first,1))
        failed = self.q.waiting.popleft()
        self.q.finish(failed,'Network timeout')
        prior, = self.recover()
        self.assertEqual((prior['ticket'],prior['state']),(failed['ticket'],'failed'))

        amended = dict(initial,height=1440,editedTags=['new review'])
        self.q.action(self.approval([amended],batch='2'*32))
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(op='retry',version=3,id=failed['id'],ticket=failed['ticket']))
        for restart in (False,True):
            with self.subTest(helper_restart=restart):
                if restart:
                    self.restart()
                self.assertFalse(self.q.action(dict(op='status'))['sessionError'])
                latest, = self.recover()
                self.assertEqual((latest['id'],latest['state'],latest['height'],latest['editedTags']),
                                 (info['id'],'approved',1440,['new review']))
                self.assertNotIn('ticket',latest)
                self.assertFalse(self.q.waiting or self.q.active)
        self.fetch.assert_not_called()

    def publish_active_upgrade(self,remove):
        info = self.info(1)
        rows,hits = self.upgrade_rows([info])
        rows[0]['upgrade']['remove'] = remove
        approved, = self.q.action(self.approval(rows))['rows']
        self.q.action(self.submission(info,approved,1,upgrade=rows[0]['upgrade']))
        job = self.q.waiting.popleft()
        job.update(state='Saving',ready=Event(),run_paused=False)
        self.q.active[job['id']] = job
        job['partial'] = pocket.staging_folder(self.base)
        self.addCleanup(job['partial'].cleanup)
        stage = Path(job['partial'].name)/'video'
        stage.write_bytes(b'already verified')
        self.assertEqual(self.q.publish(job,stage,dict(height=1080,width=1920)),'Saved')
        self.assertEqual(self.q.records[job['id']],[job['savedAt']])
        self.assertIs(self.q.active[job['id']],job)
        return job,hits

    def test_cancel_during_upgrade_cleanup_preserves_original_and_completed_result(self):
        stale = self.q.action(dict(op='status'))['cancelQueueRevision']
        job,hits = self.publish_active_upgrade(remove=True)
        with self.assertRaisesRegex(pocket.Problem,'queue changed'):
            self.q.action(dict(op='cancelQueue',approved=True,revision=stale))
        self.assertFalse(job['cancel'].is_set())
        revision = self.q.action(dict(op='status'))['cancelQueueRevision']
        self.q.action(dict(op='cancelQueue',approved=True,revision=revision))
        with patch.object(self.q,'published_media',return_value=None):
            self.q.finish_upgrade(job,True)
        self.assertEqual(job['cleanup'][0]['result'],'Kept · Cancelled')
        self.q.active.pop(job['id'])
        self.q.finish(job,'Saved')
        completed, = self.q.action(dict(op='status'))['completed']
        self.assertEqual(completed['ticket'],job['ticket'])
        self.restart()
        self.assertEqual(self.q.records[job['id']],[job['savedAt']])
        self.assertEqual(self.recover(),[])
        self.assertEqual((self.library/job['filename']).read_bytes(),b'already verified')
        self.assertEqual(Path(hits[0]['path']).read_bytes(),b'synthetic original')

    def test_remove_one_during_cleanup_keeps_published_history(self):
        job,_ = self.publish_active_upgrade(remove=True)
        self.q.action(dict(op='clearQueue',tickets=[job['ticket']]))
        self.assertTrue(job['cancel'].is_set())
        self.q.active.pop(job['id'])
        self.q.finish(job,'Saved')
        self.assertEqual(self.q.history[0]['ticket'],job['ticket'])

    def test_checkpoint_during_post_publication_cleanup_excludes_the_saved_result(self):
        job,hits = self.publish_active_upgrade(remove=False)
        # A queued operation can checkpoint the helper while its worker is cleaning up.
        self.assertFalse(self.q.action(dict(op='pause',paused=True))['sessionError'])
        self.restart()
        self.assertEqual(self.recover(),[])
        self.assertEqual(self.q.action(dict(op='status'))['pending'],[])
        self.assertEqual((self.library/job['filename']).read_bytes(),b'already verified')
        self.assertEqual(Path(hits[0]['path']).read_bytes(),b'synthetic original')
        self.fetch.assert_not_called()

    def test_extensionless_signed_media_is_never_persisted_as_a_page_locator(self):
        page = 'https://media.example/serve'
        info = page_info(page)
        old_url = page+'?signature=synthetic-original-credential'
        new_url = page+'?signature=synthetic-fresh-credential'
        candidate = self.approved_row(info,self.destination(),
                                      best=dict(url=old_url,height=1080,ext='mp4'))
        saved, = self.q.action(self.approval([candidate]))['rows']
        self.assertNotIn('sourcePage',saved)
        self.assertNotIn('best',saved)
        self.assertNotIn(page,self.q.session_path.read_text())

        self.restart()
        restored, = self.recover()
        self.assertEqual(restored['id'],info['id'])
        self.assertNotIn('sourcePage',restored)
        request = self.submission(info,restored,1)
        request['rows'][0]['best']['url'] = new_url
        self.assertEqual(len(self.q.action(request)['accepted']),1)
        admitted, = self.q.waiting
        self.assertEqual(admitted['url'],new_url)
        raw = self.q.session_path.read_text()
        for secret in (page,'synthetic-original-credential','synthetic-fresh-credential',
                       request['rows'][0]['tab']):
            self.assertNotIn(secret,raw)
        self.fetch.assert_not_called()

    def test_hls_upgrade_without_a_language_label_keeps_the_track_after_restart(self):
        info = self.info(1)
        choice = pocket.hls.Choice(info['id'],pocket.hls.Variant(1080,'',()),(),())
        self.q.choices['temporary-choice'] = (200,choice)
        row = self.approved_row(info,self.destination(),fixedAudio=True,
                                best=dict(kind='hls',choice='temporary-choice',height=1080,ext='mp4'))
        self.q.action(self.approval([row]))
        self.restart()
        saved, = self.recover()
        self.assertEqual(saved['audio'],['',''])
        self.assertNotIn('temporary-choice',self.q.session_path.read_text())
        self.fetch.assert_not_called()

    def test_approved_revision_wins_over_older_pending_height(self):
        info = self.info(1)
        self.q.replace_pending({info['id']:1080})
        revised = dict(self.approved_row(info,self.destination()),height=1440,editedTags=['new review'])
        self.q.action(self.approval([revised]))
        self.restart()
        saved, = self.recover()
        self.assertEqual((saved['height'],saved['state'],saved['editedTags']),(1440,'approved',['new review']))
        self.assertEqual(saved['destination'],revised['destination'])

    def test_batch_parts_never_publish_a_prefix_or_displace_a_later_confirmation(self):
        destination = self.destination()
        rows = [self.approved_row(self.info(i),destination) for i in range(100)]
        first = dict(self.approval(rows[:64]),offset=0,total=100)
        last = dict(self.approval(rows[64:]),offset=64,total=100)
        self.assertEqual(self.q.action(first),dict(staged=64))
        self.assertFalse(self.recover())
        self.restart()
        with self.assertRaises(pocket.Problem):
            self.q.action(last)
        self.assertFalse(self.recover())
        for request in (first,last):
            request['folderVersion'] = self.q.folder_version
            reply = self.q.action(request)
        self.assertEqual([r['id'] for r in reply['rows']],[r['id'] for r in rows])
        changed = dict(rows[2],recoveryKey=reply['rows'][2]['recoveryKey'],editedTags=['revised'])
        self.q.action(dict(self.approval([changed],batch='3'*32),revise=True))
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(self.approval([changed],batch='4'*32),revise=True))
        self.restart()
        self.assertEqual([r['id'] for r in self.recover()],[r['id'] for r in rows])
        self.assertEqual(self.recover()[2]['editedTags'],['revised'])
        self.fetch.assert_not_called()

    def test_live_keep_requires_durable_write_before_waking_or_retrying(self):
        info = self.info(1)
        rows,hits = self.upgrade_rows([info])
        rows[0]['upgrade']['remove'] = True
        saved, = self.q.action(self.approval(rows))['rows']
        self.q.action(self.submission(info,saved,1,upgrade=rows[0]['upgrade']))
        job, = self.q.waiting
        self.q.browser = lambda:True
        for failed in (False,True):
            if failed:
                self.q.finish(self.q.waiting.popleft(),'Network timeout')
                self.q.checkpoint()
            current, = self.recover()
            request = dict(self.ticket_request('resumeTicket',current),approved=True,upgrade=dict(
                approved=True,id=info['id'],sourceId=info['sourceId'],height=1080,
                tokens=[hits[0]['token']],remove=False))
            before = self.q.session_path.read_bytes()
            with patch.object(pocket,'save_json',side_effect=OSError),patch.object(self.q,'start_job') as start:
                with self.assertRaises(pocket.Problem):
                    self.q.action(request)
                start.assert_not_called()
            self.assertEqual(self.q.session_path.read_bytes(),before)
            self.assertTrue(job['resumeRecord']['remove'])
            self.assertFalse(job.get('run_paused'))
            self.assertIs(job,self.q.failed[job['id']] if failed else self.q.waiting[0])
            self.q.checkpoint()
        self.fetch.assert_not_called()

    def test_cancel_entire_queue_preserves_saved_files_and_draft_across_restart(self):
        destination = self.destination()
        completed,active,failed,waiting,approved,legacy = [self.info(i) for i in range(6)]
        for index,info in enumerate((completed,active,failed,waiting),1):
            self.q.action(self.submission(info,self.approved_row(info,destination),index))
        published,transfer,retry = [self.q.waiting.popleft() for _ in range(3)]
        published['partial'] = pocket.staging_folder(self.base)
        self.addCleanup(published['partial'].cleanup)
        stage = Path(published['partial'].name)/'video'
        stage.write_bytes(b'published fixture')
        self.assertEqual(self.q.publish(published,stage,dict(height=1080,width=1920)),'Saved')
        self.q.finish(published,'Saved')
        checkpoint = pocket.session_row(self.q.history[0],completed=True)
        self.assertEqual(checkpoint['sourcePage'],completed['sourcePage'])
        saved_file = self.library/published['filename']

        for job in (transfer,retry):
            partial = TemporaryDirectory(dir=self.base)
            self.addCleanup(partial.cleanup)
            job['partial'] = partial
            (Path(partial.name)/'video').write_bytes(b'partial')
        active_partial = Path(transfer['partial'].name)
        failed_partial = Path(retry['partial'].name)
        transfer.update(state='Downloading',ready=Event(),manual_hold=True,run_paused=False)
        self.q.active[transfer['id']] = transfer
        self.q.finish(retry,'Network timeout')
        self.q.replace_pending({legacy['id']:720})
        self.q.action(self.approval([self.approved_row(approved,destination)]))
        first,last = [self.approval([self.approved_row(self.info(i),destination)],batch='2'*32)
                      for i in (7,8)]
        self.assertEqual(self.q.action(dict(first,offset=0,total=2)),dict(staged=1))

        get_draft = dict(op='reviewDraft')
        draft = dict(version=1,id='d'*32,mode='group',items=[],
                     rows=[dict(info=self.info(9),checked=True)])
        self.q.action(dict(op='saveReviewDraft',revision=self.q.action(get_draft)['revision'],draft=draft))
        status = self.q.action(dict(op='status'))
        cancel = dict(op='cancelQueue',approved=True,revision=status['cancelQueueRevision'])
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(cancel,approved=False))
        self.assertEqual({row['id'] for row in self.recover()},
                         {info['id'] for info in (active,failed,waiting,approved,legacy)})

        self.q.action(cancel)
        running = self.q
        self.assertTrue(transfer['cancel'].is_set())
        self.assertFalse(running.waiting or running.failed or running.pending)
        self.assertFalse(failed_partial.exists())
        with self.assertRaises(pocket.Problem):
            running.action(dict(last,offset=1,total=2))

        self.restart()
        self.assertEqual(self.recover(),[])
        self.assertEqual(self.q.action(get_draft)['draft'],draft)
        restored = self.q.action(dict(op='status'))
        self.assertFalse(restored['sessionError'])
        self.assertEqual([row['id'] for row in restored['completed']],[completed['id']])
        self.assertEqual(restored['completed'][0]['sourcePage'],completed['sourcePage'])
        self.assertEqual(saved_file.read_bytes(),b'published fixture')
        if running.active.pop(transfer['id'],None):
            running.finish(transfer,'Cancelled')
        self.assertFalse(active_partial.exists())
        empty = dict(op='cancelQueue',approved=True,revision=restored['cancelQueueRevision'])
        self.q.action(empty)
        self.q.action(empty)
        self.assertEqual(self.recover(),[])
        self.fetch.assert_not_called()

    def test_cancel_entire_queue_rejects_changed_tickets_and_pending_choices(self):
        destination = self.destination()
        one,two,three = [self.info(i) for i in range(3)]
        first = self.approved_row(one,destination)
        initial, = self.q.action(self.approval([first]))['rows']
        self.q.action(self.submission(two,self.approved_row(two,destination),2))
        stale = dict(op='cancelQueue',approved=True,
                     revision=self.q.action(dict(op='status'))['cancelQueueRevision'])
        self.q.action(self.submission(three,self.approved_row(three,destination),3))
        with self.assertRaises(pocket.Problem):
            self.q.action(stale)
        tickets = [job['ticket'] for job in self.q.waiting]
        self.assertEqual(len(tickets),2)

        stale['revision'] = self.q.action(dict(op='status'))['cancelQueueRevision']
        amended = dict(first,editedTags=['updated elsewhere'],recoveryKey=initial['recoveryKey'])
        self.q.action(dict(self.approval([amended],batch='2'*32),revise=True))
        with self.assertRaises(pocket.Problem):
            self.q.action(stale)
        self.assertEqual([job['ticket'] for job in self.q.waiting],tickets)
        pending, = [row for row in self.recover() if row['id']==one['id']]
        self.assertEqual(pending['editedTags'],['updated elsewhere'])

        # A legacy choice changes the saved list without changing batch IDs.
        legacy = self.info(4)['id']
        self.q.replace_pending({**self.q.pending,legacy:720})
        stale['revision'] = self.q.action(dict(op='status'))['cancelQueueRevision']
        self.q.replace_pending({**self.q.pending,legacy:1080})
        with self.assertRaises(pocket.Problem):
            self.q.action(stale)
        self.assertEqual(self.q.pending[legacy],1080)
        self.assertEqual([job['ticket'] for job in self.q.waiting],tickets)
        self.fetch.assert_not_called()

    def test_forget_rejects_revised_tags_with_unchanged_height(self):
        info = self.info(1)
        row = self.approved_row(info,self.destination())
        saved, = self.q.action(self.approval([row]))['rows']
        pending = self.q.review_list()
        change = dict(row,editedTags=['new'],recoveryKey=saved['recoveryKey'])
        self.q.action(dict(self.approval([change],batch='2'*32),revise=True))
        forget = dict(op='forgetPending',pending=pending,choice=pending[0],approved=True,
                      recoveryKey=saved['recoveryKey'])
        with self.assertRaises(pocket.Problem):
            self.q.action(forget)
        updated, = self.recover()
        self.assertEqual(updated['editedTags'],['new'])
        for _ in range(2):
            self.assertFalse(self.q.action(dict(forget,recoveryKey=updated['recoveryKey']))['pending'])

    def test_bulk_forget_requires_the_current_complete_saved_choice_revision(self):
        one, two, queued = [self.info(i) for i in range(3)]
        destination = self.destination()
        first, second, waiting = [self.approved_row(info,destination) for info in (one,two,queued)]
        self.q.action(self.approval([first,second]))
        self.q.action(self.submission(queued,waiting,3))
        status = self.q.action(dict(op='status'))
        displayed = status['pending']
        unchanged_ticket, = [job['ticket'] for job in self.q.waiting]

        legacy = self.q.action(dict(op='clearPending',pending=displayed))
        self.assertEqual(legacy['pending'],displayed)
        self.assertIn('changed',legacy['note'])
        for index, edits in enumerate((dict(editedTags=['revised']),dict(fixedQuality=False)),2):
            stale = dict(op='clearPending',pending=displayed,revision=status['pendingRevision'])
            before = next(item for item in self.recover() if item['id']==one['id'])
            first = dict(first,**edits,recoveryKey=before['recoveryKey'])
            self.q.action(dict(self.approval([first],batch=str(index)*32),revise=True))
            status = self.q.action(stale)
            self.assertEqual(status['pending'],displayed)
            self.assertNotEqual(status['pendingRevision'],stale['revision'])
            self.assertIn('changed',status['note'])
            updated = next(item for item in self.recover() if item['id']==one['id'])
            for key,value in edits.items():
                self.assertEqual(updated[key],value)

        latest = dict(op='clearPending',pending=displayed,revision=status['pendingRevision'])
        self.assertEqual(self.q.action(latest)['pending'],[])
        self.assertIn('already absent',self.q.action(latest)['note'])
        self.assertEqual([job['ticket'] for job in self.q.waiting],[unchanged_ticket])
        self.restart()
        self.assertEqual(set(self.q.pending),{queued['id']})
        self.fetch.assert_not_called()

    def test_bulk_forget_revision_covers_legacy_tags_and_preferences_without_a_batch(self):
        self.q.replace_pending({'legacy':720})
        self.q.pending_tags['legacy'] = ['original']
        self.q.pending_preferences['legacy'] = dict(fixedQuality=True)
        self.q.checkpoint()
        self.restart()
        self.assertEqual(self.q.recovery_records,{})
        for attribute,field,value in (('pending_tags','pendingTags',['revised']),
                                      ('pending_preferences','pendingPreferences',dict(fixedQuality=False))):
            before = self.q.action(dict(op='status'))
            # Change only the saved field, without also introducing a recovery batch ID.
            with self.q.guard:
                getattr(self.q,attribute)['legacy'] = value
                self.q.checkpoint()
            after = self.q.action(dict(op='clearPending',pending=before['pending'],revision=before['pendingRevision']))
            self.assertEqual(after['pending'],before['pending'])
            self.assertNotEqual(after['pendingRevision'],before['pendingRevision'])
            self.assertEqual(after[field]['legacy'],value)

    def test_attention_ignores_healthy_holds_and_includes_saved_and_interrupted_once(self):
        active = self.occupy_transfer_slot()
        info, choice = self.info(11), self.info(12)
        destination = self.destination()
        self.q.action(self.submission(info,self.approved_row(info,destination),11))
        self.q.action(self.approval([self.approved_row(choice,destination)]))
        def check(expected):
            status = self.q.action(dict(op='status'))
            rows = self.q.action(dict(op='queueRecovery',attentionOnly=True))['rows']
            self.assertEqual(status['attentionCount'],len(expected))
            self.assertEqual(status['canRecover'],bool(expected))
            self.assertEqual([row['id'] for row in rows],expected)
            return rows
        for paused in (False,True):
            self.q.action(dict(op='pause',paused=paused))
            check([choice['id']])
        self.q.action(dict(op='hold',paused=True,id=active['id'],ticket=active['ticket']))
        check([choice['id']])
        self.q.finish(self.q.waiting.popleft(),'Network timeout')
        failed,_ = check([info['id'],choice['id']])
        self.assertEqual(failed['failure'],'Network timeout')
        self.q.failed[info['id']]['userCancelled'] = True
        check([choice['id']])
        self.q.checkpoint()
        self.restart()
        # Once restarted, even a previously held transfer needs confirmation.
        check([active['id'],choice['id']])
        self.fetch.assert_not_called()

    def test_source_navigation_uses_verified_pages_throughout_transfer(self):
        job = self.occupy_transfer_slot()
        page = self.info(900)['sourcePage']
        for state in ('Queued','Downloading','Verifying','Saving'):
            job['state'] = state
            summary, = self.q.action(dict(op='status'))['jobs']
            self.assertEqual(summary['sourcePage'],page)
            self.assertNotIn(SIGNED_MEDIA,json.dumps(summary))
        for invalid in (dict(multiple=True),dict(sourceWithheld=True),dict(sourceId='wrong')):
            with patch.dict(job['info'],invalid):
                self.assertNotIn('sourcePage',self.q.summary(job))
        with patch.dict(job,url=page+'?signature=private'):
            self.assertNotIn('sourcePage',self.q.summary(job))

    def test_rendition_bound_page_can_open_only_while_verifiable(self):
        page = 'https://example.org/watch/item'
        key = 'web'+hashlib.sha256((page+'\n'+SIGNED_MEDIA).encode()).hexdigest()[:61]
        info = dict(page_info(page),id=key)
        self.q.action(self.submission(info,self.approved_row(info,self.destination()),1))
        job = self.q.waiting.popleft()
        self.q.finish(job,'Network timeout')
        row, = self.q.action(dict(op='queueRecovery',attentionOnly=True))['rows']
        self.assertEqual(row['sourcePage'],page)
        self.assertEqual(row['sourceId'],info['sourceId'])
        self.assertFalse(row.get('multiple') or row.get('sourceWithheld'))
        self.assertNotIn(SIGNED_MEDIA,json.dumps(row))
        stored = pocket.session_row(job)
        self.assertTrue(stored['sourceWithheld'])
        self.assertNotIn('sourcePage',stored)
        with patch.dict(job['info'],multiple=True):
            self.assertNotIn('sourcePage',self.q.recovery_row(job,True))

    def test_failed_redirect_has_the_same_public_aliases_in_status_and_attention(self):
        original = f'https://{HOSTS["sb"]}/a/video/'
        page = original+'example'
        info = dict(page_info(page),id='a',originalPage=original)
        self.q.action(self.submission(info,self.approved_row(info,self.destination()),1))
        self.q.finish(self.q.waiting.popleft(),'Network timeout')
        for op,field in (('status','jobs'),('queueRecovery','rows')):
            row, = self.q.action(dict(op=op,attentionOnly=True))[field]
            self.assertEqual((row['sourcePage'],row['originalPage']),(page,original))

    def test_review_visibility_follows_actionable_rows(self):
        self.occupy_transfer_slot()
        info = self.info(1)
        self.q.action(self.submission(info,self.approved_row(info,self.destination()),1))

        def check(expected):
            status = self.q.action(dict(op='status'))
            rows = self.q.action(dict(op='queueRecovery',includeScheduled=True))['rows']
            self.assertEqual([r['state'] for r in rows],expected)
            self.assertEqual(status['canRecover'],'failed' in expected)

        check(['running','waiting'])
        for _ in range(2):
            self.q.action(dict(op='pause',paused=False))
            check(['running','scheduled'])
            self.q.action(dict(op='pause',paused=True))
            check(['paused','waiting'])
        self.q.action(dict(op='pause',paused=False))
        self.q.finish(self.q.waiting.popleft(),'Network timeout')
        check(['running','failed'])
        self.fetch.assert_not_called()

    def test_running_and_scheduled_rows_never_issue_another_start_key(self):
        active = self.occupy_transfer_slot()
        info = self.info(1)
        self.q.action(self.submission(info,self.approved_row(info,self.destination()),1))
        current, = self.recover()
        self.q.action(dict(self.ticket_request('resumeTicket',current),approved=True))
        for _ in range(2):
            rows = self.q.action(dict(op='queueRecovery',includeScheduled=True))['rows']
            self.assertEqual([(r['id'],r['state']) for r in rows],
                             [(active['id'],'running'),(info['id'],'scheduled')])
            self.assertTrue(all('recoveryKey' not in r for r in rows))
            self.assertEqual(self.recover(),[])
            self.assertFalse(self.q.action(dict(op='status'))['canRecover'])
            with self.assertRaises(pocket.Problem):
                self.q.action(dict(self.ticket_request('resumeTicket',current),approved=True))
            self.assertEqual(len(self.q.waiting),1)

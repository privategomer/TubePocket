"""Only disposable, locally generated files may be removed in these tests."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket
from test_candidate_tagging import page_info, sample


class VerifiedUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.low = Path(temp.name)/'low.mkv'
        cls.high = Path(temp.name)/'high.mp4'
        sample(cls.low)
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',cls.low,'-vf','scale=1920:1080',
                        '-threads','1','-map_metadata','-1','-c:a','copy',cls.high],check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.output = self.base/'Downloads'
        self.archive = self.base/'Archive'
        self.archive.mkdir()
        self.path = self.archive/'Example.mkv'
        shutil.copyfile(self.low,self.path)
        self.q = q = pocket.Queue(self.output,prefs=self.base/'limits.json',fetch=self.fetch)
        q.paused = True
        q.action(dict(op='settings',rights=True,pattern='{title} [{quality}]'))
        q.action(dict(op='comparisonFolder',path=str(self.archive),approved=True,add=True))
        self.info = page_info()
        self.row = dict(info=self.info,best=dict(height=1080,ext='mp4',url='https://media.example.org/file.mp4'),
                        fixedQuality=True,editedTags=['Reviewed'])

    def fetch(self,job,path,pacer):
        shutil.copyfile(self.high,path)
        job['total'] = job['received'] = path.stat().st_size

    def request(self,remove=True):
        q = self.q
        hits = q.action(dict(op='compareNames',names=[['Example']],refresh=True,includeCandidates=True))['candidates'][0]
        tokens = []
        for hit in sorted(hits,key=lambda h:len(h['path'])):
            tokens.append(hit['token'])
            result = q.action(dict(op='inspectCandidate',info=self.info,version=3,token=hit['token'],
                                   folderVersion=q.folder_version))
            self.assertEqual(result['quality'],720)
            self.assertEqual(result['container'],'mp4' if self.path.suffix=='.mp4' else 'matroska')
            self.assertIn('audio aac',result['tracks'])
            self.assertAlmostEqual(result['durationSeconds'],4.25 if self.path.suffix=='.mp4' else 1,delta=.1)
        self.assertTrue(tokens)
        return dict(op='upgrade',version=3,rows=[self.row],folderVersion=q.folder_version,approved=True,
                    destination=str(self.output),upgrade=dict(id=self.info['id'],sourceId=self.info['sourceId'],
                    height=1080,tokens=tokens,remove=remove,approved=True))

    def execute(self):
        job = self.q.waiting.popleft()
        job['ready'] = threading.Event()
        job['ready'].set()
        self.q.active[job['id']] = job
        self.q.run(job)
        return job

    def test_approved_route_collision_selection_tags_and_export(self):
        routed = self.output/'Music'
        routed.mkdir(parents=True)
        existing = routed/'Example [1080p].mp4'
        existing.write_bytes(b'existing')
        other = self.archive/'Example (2).mkv'
        shutil.copyfile(self.low,other)
        q = self.q
        q.action(dict(op='settings',routeVersion=q.route_version,tagRoutes=[dict(tag='Reviewed',folder='Music')],embeddingMode='off'))
        req = self.request()
        self.assertEqual(len(req['upgrade']['tokens']),2)
        req['upgrade']['tokens'].pop()
        req['routeVersion'] = q.route_version
        self.row['route'] = q.action(dict(op='previewRoutes',rows=req['rows'],
                                    routeVersion=q.route_version))['routes'][0]['options'][0]['choice']
        reply = q.action(req)
        self.assertEqual(reply['jobs'][0]['upgradeCount'],1)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.assertFalse(q.records)
        job = self.execute()
        self.assertIn('filename',job,job['state'])
        self.assertEqual(job['filename'],'Example [1080p] (2).mp4')
        self.assertEqual(existing.read_bytes(),b'existing')
        self.assertFalse(self.path.exists(),job['cleanup'])
        self.assertEqual(list(self.archive.iterdir()),[other])
        self.assertIn('Removed',q.history[0]['cleanup'][0]['result'])
        tags = pocket.container_tags(routed/job['filename'],['title','album','keywords',pocket.STRUCTURED_TAG])
        self.assertEqual((tags['title'],tags['album'],tags['keywords']),('Original','Preserved','Reviewed'))
        data = json.loads(tags[pocket.STRUCTURED_TAG])
        self.assertEqual((data['sourceId'],data['verifiedQuality']),(self.info['sourceId'],1080))
        self.assertNotIn('sourcePage',data)

    def persistent_upgrade(self):
        self.output.mkdir()
        approval = self.request()
        target = self.q.action(dict(op='status'))['destination']
        row = dict(self.row,id=self.info['id'],height=1080,
                   destination=pocket.recovery_destination(target),
                   upgrade=dict(tokens=approval['upgrade']['tokens'],remove=True))
        request = dict(op='saveRecovery',persistent=True,approved=True,batchId='p'*32,
                       version=1,rows=[row],routeVersion=self.q.route_version,folderVersion=self.q.folder_version,
                       destination=target['path'],folderId=target['folderId'])
        ticket, = self.q.action(request)['added']
        return request,ticket

    def test_persistent_upgrade_rechecks_restored_copy_and_removes_once(self):
        request,ticket = self.persistent_upgrade()
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json',fetch=self.fetch)
        source = dict(files=[self.row['best']],streams=[],page=self.info['sourcePage'],identified=True)
        with patch.object(self.q,'discover',return_value=source),patch.object(pocket,'review_direct'), \
                patch.object(self.q,'remove_older',wraps=self.q.remove_older) as remove:
            job = self.execute()
        self.assertEqual(job['ticket'],ticket)
        self.assertEqual(job['filename'],'Example [1080p].mp4')
        self.assertEqual(job['cleanup'],[dict(path=str(self.path),result='Removed after verified upgrade')])
        remove.assert_called_once()
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b'unrelated new file after successful removal')
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json',fetch=self.fetch)
        self.assertEqual(self.q.action(request)['added'],[ticket])
        self.assertFalse(self.q.waiting or self.q.pending)
        self.assertEqual(len(self.q.records[job['id']]),1)
        self.assertEqual(self.path.read_bytes(),b'unrelated new file after successful removal')

    def interrupted_upgrade(self,during=False):
        self.persistent_upgrade()
        path = self.q.session_path
        saved = []
        def crash(*args,**kwargs):
            saved.append(path.read_bytes())
        def remove(*args,**kwargs):
            crash()
            return original(*args,**kwargs)
        original = self.q.remove_older
        hook = patch.object(self.q,'remove_older',remove) if during else patch.object(self.q,'finish_upgrade',crash)
        with hook:
            job = self.execute()
        self.assertEqual(len(self.q.records[job['id']]),1)
        self.assertEqual(len(saved),1)
        path.write_bytes(saved[0])
        return job

    def replay_interrupted_upgrade(self):
        q = self.q = pocket.Queue(self.output,prefs=self.base/'limits.json',fetch=self.fetch)
        threads = []
        with patch.object(threading.Thread,'start',lambda thread:threads.append(thread)):
            q.tick()
        self.assertEqual(len(threads),1)
        threads[0].run()
        self.assertFalse(q.cleanup_pending or q.cleanup_replay)
        self.assertFalse(q.waiting or q.active)
        self.assertEqual(len(q.history),1)
        self.assertEqual(len(q.records[self.info['id']]),1)
        return q.history[0]['cleanup'][0]['result']

    def test_verified_history_replays_unfinished_upgrade_cleanup(self):
        self.interrupted_upgrade()
        self.assertTrue(self.path.exists())
        self.assertEqual(self.replay_interrupted_upgrade(),'Removed after verified upgrade')
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b'replacement')
        q = pocket.Queue(self.output,prefs=self.base/'limits.json',fetch=self.fetch)
        self.assertFalse(q.cleanup_pending or q.waiting)
        self.assertEqual(self.path.read_bytes(),b'replacement')

    def test_changed_original_survives_interrupted_verified_cleanup(self):
        self.interrupted_upgrade()
        self.path.write_bytes(b'replacement')
        self.assertTrue(self.replay_interrupted_upgrade().startswith('Kept'))
        self.assertEqual(self.path.read_bytes(),b'replacement')

    def test_revoked_permission_survives_interrupted_verified_cleanup(self):
        self.interrupted_upgrade()
        self.q.action(dict(op='settings',rights=False))
        self.q.action(dict(op='settings',rights=True))
        self.assertTrue(self.replay_interrupted_upgrade().startswith('Kept'))
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())

    def test_interrupted_removal_never_deletes_a_replacement(self):
        self.interrupted_upgrade(during=True)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b'new unrelated file')
        with patch.object(pocket.Queue,'remove_older',side_effect=AssertionError('Second removal')):
            self.assertIn('Interrupted removal',self.replay_interrupted_upgrade())
        self.assertEqual(self.path.read_bytes(),b'new unrelated file')

    def test_throttled_upgrade_survives_lost_reply_with_one_publish_and_removal(self):
        q = self.q
        request = dict(self.request(),submissionId='u'*32)
        ticket, = q.action(request)['added']
        now = q.monotonic()
        q.monotonic = lambda:now
        q.random_fraction = lambda:0
        q.browser = lambda:True
        calls = []
        def download(job,path,pacer):
            calls.append(job['ticket'])
            if len(calls)==1:
                raise pocket.Denied('Slow down',status=429)
            self.fetch(job,path,pacer)

        with patch.object(q,'fetch',download), patch.object(q,'publish',wraps=q.publish) as publish, \
             patch.object(q,'remove_older',wraps=q.remove_older) as remove:
            job = self.execute()
            self.assertEqual(q.action(request)['added'],[ticket])
            self.assertEqual(list(q.waiting),[job])
            self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
            self.assertFalse(q.history or q.failed or q.records)
            self.assertEqual(len(job['upgradeCopies']),1)
            self.assertTrue(job['removeCopies'])
            self.assertEqual(job['editedTags'],['Reviewed'])
            with patch.object(threading.Thread,'start'):
                q.action(dict(op='pause',paused=False))
                now += 29
                q.tick(now)
                self.assertFalse(q.active)
                now += 1
                q.tick(now)
                self.assertIs(q.active[job['id']],job)
            q.run(job)
            self.assertEqual(q.action(request)['added'],[ticket])
            self.assertEqual(calls,[ticket,ticket])
            self.assertEqual([entry['ticket'] for entry in q.history],[ticket])
            self.assertEqual(len(q.records[job['id']]),1)
            self.assertEqual(len(list(self.output.glob('*.mp4'))),1)
            self.assertFalse(self.path.exists())
            self.assertFalse(q.waiting or q.failed or q.active)
            publish.assert_called_once()
            remove.assert_called_once()

    def test_completed_result_stays_with_its_save_after_restart(self):
        self.q.action(self.request(remove=False))
        job = self.execute()
        self.assertIn('filename',job)
        self.row['repeat'] = self.q.last_save(self.info['id'])
        self.q.action(self.request(remove=True))
        latest = self.execute()
        self.assertNotEqual(latest['cleanup'],job['cleanup'])
        restarted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        new,completed = restarted.action(dict(op='status'))['completed']
        self.assertEqual(new['cleanup'],latest['cleanup'])
        self.assertEqual(new['occurrence'],latest['occurrence'])
        with patch.object(restarted,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            for entry,save in ((new,latest),(completed,job)):
                restarted.action(dict(op='openCompletedFile',ticket=entry['ticket']))
                opener.assert_called_once_with(str(self.output/save['filename']))
                opener.reset_mock()
        self.assertEqual(completed['cleanup'],job['cleanup'])
        self.assertEqual(completed['occurrence'],job['occurrence'])
        self.assertNotIn('removeCopies',completed)
        self.assertNotIn('upgradeCopies',completed)
        self.assertNotIn('cleanup',json.loads((self.output/job['filename']).with_suffix('.json').read_text()))

    def test_playable_but_unverified_upgrade_never_removes_approved_copy(self):
        from test_source_audio import SourceAudio
        source = SourceAudio()
        source.setUp()
        self.addCleanup(source.doCleanups)
        url = source.stream('short',height=1080,audio_seconds=1)
        q = self.q
        q.action(dict(op='settings',keepUnverified=True))
        data = dict(op='reviewHls',version=3,approved=True,id=self.info['id'],url=url,height=1080)
        option, = q.action(data)['options']
        if not option['segments']:
            option, = q.action(dict(data,choice=option['choice']))['options']
        self.row['best'] = dict(kind='hls',ext='mp4',height=1080,choice=option['choice'])
        q.action(self.request(remove=True))
        with patch.object(q,'discover',return_value=dict(files=[],streams=source.streams)):
            job = self.execute()
        self.assertIn('unverifiedPath',job,job['state'])
        self.assertTrue(Path(job['unverifiedPath']).is_file())
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.assertIn('Kept',job['cleanup'][0]['result'])
        self.assertFalse(q.records or q.history or q.batch_saved)
        self.assertNotIn('upgradeCopies',job)

    def test_unverified_completed_occurrence_preserves_verified_720p_and_originals(self):
        from test_source_audio import SourceAudio
        source = SourceAudio()
        source.setUp()
        self.addCleanup(source.doCleanups)
        q = self.q
        q.action(dict(op='settings',unverifiedMode='completed',exportSource=False))
        previous = self.base/'previous.mp4'
        sample(previous)
        first = dict(self.row,best=dict(self.row['best'],height=720))
        submit = dict(op='submit',version=3,approved=True,destination=str(self.output))
        q.action(dict(submit,rows=[first]))
        with patch.object(q,'fetch',side_effect=lambda job,path,pacer:shutil.copyfile(previous,path)):
            original = self.execute()
        self.assertEqual(original['filename'],'Example [720p].mp4')
        verified_file = self.output/original['filename']
        verified_bytes = verified_file.read_bytes()
        collision = self.output/'Example [1080p].mp4'
        collision.write_bytes(b'existing')
        url = source.stream('short',height=1080,audio_seconds=1)
        data = dict(op='reviewHls',version=3,approved=True,id=self.info['id'],url=url,height=1080)
        option, = q.action(data)['options']
        if not option['segments']:
            option, = q.action(dict(data,choice=option['choice']))['options']
        self.row.update(best=dict(kind='hls',ext='mp4',height=1080,choice=option['choice']),
                        repeat=q.last_save(self.info['id']),tab='a'*32)
        q.action(self.request(remove=True))
        with patch.object(q,'discover',return_value=dict(files=[],streams=source.streams)):
            job = self.execute()
        self.assertEqual(job.get('filename'),'Example [1080p] (2).mp4',job['state'])
        self.assertIn('tags embedded',job['state'])
        self.assertEqual(collision.read_bytes(),b'existing')
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.assertEqual(verified_file.read_bytes(),verified_bytes)
        path = self.output/job['filename']
        exported = json.loads(path.with_suffix('.json').read_text())
        tags = pocket.container_tags(path,[pocket.STRUCTURED_TAG,'keywords'])
        self.assertEqual(tags['keywords'],'Reviewed')
        for record in (exported,json.loads(tags[pocket.STRUCTURED_TAG])):
            self.assertEqual(record['unverifiedReason'],job['unverifiedReason'])
            self.assertEqual(record['measuredHeight'],1080)
            self.assertNotIn('verifiedQuality',record)
            self.assertNotIn('sourcePage',record)
        self.assertEqual(q.action(dict(op='tabState',id=job['id'],tab=job['tab'],ticket=job['ticket'])),
                         dict(state='ended'))
        self.assertTrue(q.history[0]['canDelete'])
        stamps = q.publications[job['ticket']][2]
        for published in (path, path.with_suffix('.json')):
            self.assertEqual(stamps[published.name], pocket.file_stamp(published.stat()))
        for instance in (q,pocket.Queue(self.output,prefs=self.base/'limits.json')):
            status = instance.action(dict(op='status'))
            saved,lower = status['completed']
            self.assertEqual(saved['occurrence'],job['occurrence'])
            self.assertEqual(saved.get('unverifiedReason'),job['unverifiedReason'])
            self.assertTrue(saved['state'].startswith('Unverified'))
            self.assertNotIn('unverifiedReason',lower)
            self.assertEqual(status['qualityHistory'][job['id']]['highest'],720)
            self.assertIn(job['id'],status['seen'])
            self.assertFalse(instance.action(dict(submit,rows=[first]))['added'])
            with patch.object(instance,'start_file_opener') as opener:
                opener.return_value.wait.return_value = 0
                instance.action(dict(op='openCompletedFile',ticket=saved['ticket']))
                opener.assert_called_once_with(str(path))
        # Losing the private file locator removes file actions only.
        history = json.loads(q.records_path.read_text())
        history[job['id']]['details'][-1].pop('savedFolderId')
        q.records_path.write_text(json.dumps(history))
        moved = pocket.Queue(self.output,prefs=self.base/'limits.json').history[0]
        self.assertEqual(moved.get('unverifiedReason'),job['unverifiedReason'])
        self.assertNotIn('canOpenFile',moved)
        q.action(dict(op='deleteSaved',ticket=job['ticket'],approved=True))
        self.assertFalse(path.exists() or path.with_suffix('.json').exists())
        self.assertEqual(verified_file.read_bytes(),verified_bytes)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.assertEqual(q.quality_history()[job['id']]['highest'],720)

    def manual_fixture(self,*,legacy=False,remove=True):
        from test_source_audio import SourceAudio
        source = SourceAudio()
        source.setUp()
        self.addCleanup(source.doCleanups)
        q = self.q
        q.action(dict(op='settings',unverifiedMode='completed'))
        url = source.stream('short',height=1080,audio_seconds=1,width=1920)
        request = dict(op='reviewHls',version=3,approved=True,id=self.info['id'],url=url,height=1080)
        option, = q.action(request)['options']
        if not option['segments']:
            option, = q.action(dict(request,choice=option['choice']))['options']
        self.row['best'] = dict(kind='hls',ext='mp4',height=1080,choice=option['choice'])
        q.action(self.request(remove))
        with patch.object(q,'discover',return_value=dict(files=[],streams=source.streams)):
            job = self.execute()
        self.assertIn('unverifiedReason',job,job['state'])
        if legacy:
            history = json.loads(q.records_path.read_text())
            del history[job['id']]['details'][-1]['manual']
            q.records_path.write_text(json.dumps(history))
        q = self.q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        return self.output/job['filename'],self.manual_review()

    def test_nfs_remount_after_selection_and_before_cleanup(self):
        export = dict(source='host:/archive',root='/films')
        with patch.object(pocket,'nfs_mount',return_value=export) as mount:
            path,_ = self.manual_fixture()
            root = self.q.config['compareFolders'][0]
            root['dev'] += 1
            slot = self.q.details[self.info['id']][-1]
            copy, = slot['manual']['originals']
            for stamp in (copy['stamp'],slot['savedFileId'],slot['manual']['sidecar']):
                stamp[0] += 1
            copy['folders'][0] = f"{root['dev']}:{root['ino']}"
            slot['savedFolderId'] = f"{slot['savedFileId'][0]}:{path.parent.stat().st_ino}"
            review = self.manual_review()
            self.assertFalse(review['copies'][0].get('blocked'),review)
            mount.return_value = dict(export,source='other:/archive')
            with self.assertRaises(pocket.Problem):
                self.accept(review,True)
            self.assertTrue(self.path.exists())
            mount.return_value = export
            self.accept(self.manual_review(),True)
            self.assertFalse(self.path.exists())
            self.assertTrue(path.exists())

    def test_legacy_download_folder_requires_matching_export_mapping(self):
        folder = self.archive
        info = folder.stat()
        export = dict(source='host:/export',root='/archive')
        slot = dict(savedFolder=str(folder),savedFolderId=f'{info.st_dev+1}:{info.st_ino}')
        root = dict(path=str(folder),dev=info.st_dev+1,ino=info.st_ino,nfs=export)
        with patch.object(pocket,'nfs_mount',return_value=export) as mount:
            pocket.restore_mount(slot,[dict(root,dev=info.st_dev+2)])
            with self.assertRaisesRegex(pocket.Problem,'older save'):
                pocket.saved_parent(slot)
            pocket.restore_mount(slot,[root])
            os.close(pocket.saved_parent(slot))
            mount.return_value = dict(export,root='/other')
            with self.assertRaisesRegex(pocket.Problem,'export'):
                pocket.saved_parent(slot)

    def test_reject_nested_mount_even_on_same_device(self):
        subfolder = self.archive/'sub'
        subfolder.mkdir()
        file = subfolder/self.path.name
        shutil.copyfile(self.path,file)
        cfg = self.q.config
        cfg['compareOptions'][str(self.archive)] = dict(subfolders=True)
        with patch.object(pocket,'mount_number',side_effect=['1','1','2']):
            with self.assertRaisesRegex(pocket.Problem,'nested mount'):
                pocket.reviewed_original(str(file),cfg)

    def test_nfs_approval_rechecks_export_after_scan(self):
        with patch.object(pocket,'nfs_mount',return_value=dict(source='host:/a',root='/')) as mount:
            request = self.request()
            root = self.q.config['compareFolders'][0]
            root['dev'] += 1
            self.q.action(request)
            job = self.q.waiting[0]
            original, = job['upgradeCopies']
            hit = original.hit
            folder = pocket.replace(hit.directory,identity=f"{root['dev']}:{root['ino']}")
            rotated = pocket.replace(hit,directory=folder,stamp=(root['dev'],*hit.stamp[1:]))
            job['upgradeCopies'] = [pocket.replace(original,hit=rotated)]
            self.q.recheck_upgrade_paths(job)
            mount.return_value = dict(source='host:/b',root='/')
            with self.assertRaises(pocket.Problem):
                self.q.recheck_upgrade_paths(job)
            self.assertTrue(self.path.exists())

    def test_remove_and_keep_permissions_survive_restart_in_private_history_only(self):
        path,review = self.manual_fixture(remove=False)
        q = self.q
        slot = q.details[self.info['id']][-1]
        self.assertIs(slot['manual']['remove'],False)
        self.assertNotIn('originals',path.with_suffix('.json').read_text())
        self.assertNotIn('originals',q.session_path.read_text())
        self.assertFalse(review['copies'])
        self.assertTrue(self.path.exists())

    def test_verification_cannot_count_media_exceptions_as_approved(self):
        path,review = self.manual_fixture()
        item, = review['copies']
        self.assertIn('Duration differs by more than 250 ms',item['differences'])
        self.assertFalse(item['automatic'])
        entry = dict(token=review['token'],automatic=[0],remove=[])
        with self.assertRaises(pocket.Problem):
            self.q.action(dict(op='finishUpgrades',approved=True,entries=[entry]))
        result = self.q.action(dict(op='finishUpgrades',approved=True,entries=[dict(entry,automatic=[])]))
        self.assertEqual(result['removed'],0)
        self.assertTrue(result['results'][0]['accepted'])
        self.assertTrue(self.q.history[0]['upgradePending'])
        self.assertTrue(path.exists() and self.path.exists())

    def test_four_retained_upgrades_then_four_legacy_approvals(self):
        from copy import deepcopy
        self.q.action(dict(op='settings',metadata=False))
        self.path.unlink()
        self.path = self.archive/'Example.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=s=1280x720:r=4:d=4.125',
                        '-f','lavfi','-i','anullsrc=r=48000:cl=stereo:d=4.125','-threads','1',
                        '-c:v','libx264','-c:a','aac',self.path],check=True)
        path,review = self.manual_fixture()
        q = self.q
        key = self.info['id']
        slot = q.details[key][-1]
        self.assertIs(slot['manual']['remove'],True)
        self.assertTrue(review['copies'][0]['automatic'],review)
        # Distinct saved occurrences, each with its own real files and stamps.
        paths = [self.path]
        for n in range(1,8):
            old = self.archive/f'Example ({n}).mp4'
            new = self.output/f'Replacement {n}.mp4'
            shutil.copyfile(self.path,old)
            shutil.copyfile(path,new)
            paths.append(old)
            detail = deepcopy(slot)
            detail.update(occurrence=f'{n:016x}',filename=new.name,savedFileId=list(pocket.file_stamp(new.stat())))
            original, = detail['manual']['originals']
            original.update(path=str(old),stamp=list(pocket.file_stamp(old.stat())))
            if n>=4:
                del detail['manual']['remove']
                del original['root']
                detail['manual']['accepted'] = True
            q.records[key].append(slot['savedAt'])
            q.details[key].append(detail)
            q.history.append(dict(q.history[0],ticket=f'{n:016x}',occurrence=detail['occurrence'],filename=new.name))
        pocket.save_history(q.records_path,q.records,q.details)
        q.checkpoint()
        q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        def review_all():
            return [q.action(dict(op='reviewUnverified',ticket=row['ticket'])) for row in q.history]
        reviews = review_all()
        self.assertEqual([r['copies'][0]['automatic'] for r in reviews],[True]*4+[False]*4)
        def finish(selected):
            return q.action(dict(op='finishUpgrades',approved=True,entries=selected))
        entries = [dict(token=r['token'],automatic=[0],remove=[]) for r in reviews[:4]]
        with self.assertRaises(pocket.Problem):
            finish(entries+[entries[0]])
        with self.assertRaises(pocket.Problem):
            finish([dict(entries[0],token=reviews[4]['token'])])
        # A second approved path can refer to the same object on a bind mount.
        other = q.manual_reviews[entries[1]['token']]['slot']
        pinned = other['savedFileId']
        other['savedFileId'] = list(pocket.file_stamp(self.path.stat()))
        with self.assertRaisesRegex(pocket.Problem,'also a selected replacement'):
            finish(entries)
        other['savedFileId'] = pinned
        self.assertTrue(all(p.exists() for p in paths))
        result = finish(entries)
        self.assertEqual(result['removed'],4,result)
        self.assertEqual([p.exists() for p in paths],[False]*4+[True]*4)
        q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertTrue(all(row.get('manualVerified') for row in q.history))
        reviews = review_all()
        self.assertTrue(all(not r['copies'] for r in reviews[:4]))
        result = finish([dict(token=r['token'],automatic=[],remove=[0]) for r in reviews[4:]])
        self.assertEqual(result['removed'],4)
        self.assertFalse(any(p.exists() for p in paths))
        self.assertTrue(path.exists())
        self.assertEqual(len(list(self.output.glob('*.mp4'))),8)

    def manual_review(self):
        return self.q.action(dict(op='reviewUnverified',ticket=self.q.history[0]['ticket']))

    def accept(self,review,remove=False):
        selections = [dict(index=c['index'],identity=True,confirmed=True,differences=c['differences'])
                      for c in review['copies'] if remove and not c.get('blocked')]
        return self.q.action(dict(op='verifyCompleted',token=review['token'],approved=True,remove=selections))

    def test_manual_acceptance_survives_clear_and_restart_without_rewriting_metadata(self):
        path,review = self.manual_fixture(legacy=True)
        q = self.q
        before = path.read_bytes(),path.with_suffix('.json').read_bytes()
        row = q.history[0]
        self.assertIsNone(q.quality_history()[row['id']]['highest'])
        self.assertEqual(review['replacement']['quality'],1080)
        self.assertTrue(review['copies'][0]['confirmIdentity'],review)
        self.accept(review)
        self.assertTrue(row['manualVerified'])
        self.assertNotIn('stamp',q.details[row['id']][-1]['manual']['originals'][0])
        self.assertTrue(self.path.exists())
        self.assertEqual(before,(path.read_bytes(),path.with_suffix('.json').read_bytes()))
        restarted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertTrue(restarted.history[0]['manualVerified'])
        self.assertEqual(restarted.history[0]['unverifiedReason'],row['unverifiedReason'])
        restarted.action(dict(op='clearCompleted',tickets=[restarted.history[0]['ticket']]))
        restarted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertFalse(restarted.history)
        self.assertEqual(restarted.quality_history()[row['id']]['highest'],1080)

    def test_manual_duplicate_uses_exact_saved_file_only(self):
        path,review = self.manual_fixture()
        self.accept(review)
        other = self.output/'Example (5).mp4'
        shutil.copyfile(path,other)
        q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        q.action(dict(op='comparisonFolder',path=str(self.output),approved=True,add=True))
        hits = q.action(dict(op='compareNames',names=[[path.stem,other.stem]],refresh=True,
                             includeCandidates=True))['candidates'][0]
        self.assertIn(str(path),[hit['path'] for hit in hits])
        results = {hit['path']:q.action(dict(op='inspectCandidate',info=self.info,version=3,
                   token=hit['token'],folderVersion=q.folder_version)) for hit in hits}
        self.assertEqual(results[str(path)]['quality'],1080)
        self.assertTrue(results[str(path)]['exact'])
        self.assertFalse(results[str(path)]['blocked'])
        self.assertFalse(results[str(other)]['exact'])

    def test_legacy_requires_fresh_identity_and_difference_approval(self):
        path,review = self.manual_fixture(legacy=True)
        copy, = review['copies']
        self.assertTrue(copy['differences'],review)
        for missing in ('identity','differences','confirmed'):
            review = self.manual_review()
            choice = dict(index=0,identity=True,differences=copy['differences'],confirmed=True)
            del choice[missing]
            with self.assertRaises(pocket.Problem):
                self.q.action(dict(op='verifyCompleted',token=review['token'],approved=True,remove=[choice]))
            self.assertTrue(self.path.exists())
        self.accept(self.manual_review(),True)
        self.assertFalse(self.path.exists(),self.q.history[0])
        self.assertTrue(path.exists())

    def test_manual_partial_cleanup_keeps_changed_original_and_never_reuses_path(self):
        other = self.archive/'Example (2).mkv'
        shutil.copyfile(self.low,other)
        path,review = self.manual_fixture()
        self.assertEqual(len(review['copies']),2)
        other.unlink()
        shutil.copyfile(self.low,other)
        self.accept(review,True)
        self.assertFalse(self.path.exists(),self.q.history[0])
        self.assertEqual(other.read_bytes(),self.low.read_bytes())
        shutil.copyfile(self.low,self.path)
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertIn('Removed',self.q.history[0]['cleanup'][0]['result'])
        remaining, = self.manual_review()['copies']
        self.assertIn('changed',remaining['blocked'])
        self.assertEqual(remaining['path'],str(other))
        self.assertTrue(path.exists() and self.path.exists())

    def test_manual_protects_replaced_video_and_expired_scope(self):
        path,review = self.manual_fixture()
        self.q.action(dict(op='settings',rights=False))
        self.q.action(dict(op='settings',rights=True))
        with self.assertRaises(pocket.Problem):
            self.accept(review,True)
        review = self.manual_review()
        with patch.object(self.q,'monotonic',return_value=self.q.monotonic()+86401):
            with self.assertRaises(pocket.Problem):
                self.accept(review,True)
        review = self.manual_review()
        path.write_bytes(b'other')
        with self.assertRaises(pocket.Problem):
            self.accept(review,True)
        self.assertTrue(self.path.exists())
        self.assertIsNone(self.q.quality_history()[self.info['id']]['highest'])

    def test_manual_sidecars_stay_protected_before_and_during_confirmation(self):
        path,review = self.manual_fixture()
        self.assertIn('index',review['copies'][0])
        side = path.with_suffix('.json')
        side.write_bytes(side.read_bytes())
        result = self.accept(review,True)
        self.assertIn('Kept',result['cleanup'][0]['result'])
        self.assertTrue(self.path.exists())
        side.unlink()
        self.assertIn('sidecar',self.manual_review()['copies'][0]['blocked'])

    def check_manual_sync_failure(self,history):
        path,review = self.manual_fixture()
        directory = self.q.records_path.parent if history else path.parent
        sync = os.fsync
        def fail_directory(fd):
            if os.path.samestat(os.fstat(fd),directory.stat()):
                raise OSError('Directory sync failed')
            sync(fd)
        with patch.object(os,'fsync',side_effect=fail_directory):
            result = self.accept(review,True)
        self.assertTrue(self.path.exists())
        self.assertIn('Kept',result['cleanup'][0]['result'])
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())

    def test_manual_sync_replacement_before_removing_original(self):
        self.check_manual_sync_failure(False)

    def test_manual_sync_replacement_without_sidecar(self):
        self.q.action(dict(op='settings',metadata=False))
        self.check_manual_sync_failure(False)

    def test_manual_sync_history_before_removing_original(self):
        self.check_manual_sync_failure(True)

    def test_manual_never_removes_when_history_cannot_commit(self):
        _,review = self.manual_fixture()
        with patch.object(pocket,'save_history',side_effect=OSError):
            with self.assertRaises(pocket.Problem):
                self.accept(review,True)
        self.assertTrue(self.path.exists())
        self.assertNotIn('manualVerified',self.q.history[0])
        self.assertIsNone(self.q.quality_history()[self.info['id']]['highest'])

    def test_manual_expiry_after_unlink_does_not_erase_outcome(self):
        _,review = self.manual_fixture()
        remove = pocket.remove_publication

        def expire(*args,**kwargs):
            remove(*args,**kwargs)
            self.q.monotonic = lambda:float('inf')

        with patch.object(pocket,'remove_publication',side_effect=expire):
            self.accept(review,True)
        self.assertFalse(self.path.exists())
        restarted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertIn('Removed',restarted.history[0]['cleanup'][0]['result'])

    def test_manual_removal_survives_staging_directory_error(self):
        _,review = self.manual_fixture()
        rmdir = os.rmdir
        def fail_temp(name,*args,**kwargs):
            if str(name).startswith('.tube-delete-'):
                raise PermissionError('fixture')
            return rmdir(name,*args,**kwargs)
        with patch.object(os,'rmdir',side_effect=fail_temp):
            with self.assertRaisesRegex(pocket.Problem,'cleanup incomplete'):
                self.accept(review,True)
        self.assertFalse(self.path.exists())
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertEqual(self.q.history[0]['cleanup'][0]['result'],'Removed after verified upgrade')
        self.assertFalse(self.manual_review()['copies'])

    def test_manual_failed_unlink_restores_and_can_retry(self):
        _,review = self.manual_fixture()
        unlink = os.unlink
        failed = False
        def fail_once(name,*args,**kwargs):
            nonlocal failed
            if name==self.path.name and not failed:
                failed = True
                raise PermissionError('fixture')
            return unlink(name,*args,**kwargs)
        with patch.object(os,'unlink',side_effect=fail_once):
            self.accept(review,True)
        self.assertTrue(failed)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        retry = self.manual_review()
        self.assertFalse(retry['copies'][0]['blocked'])
        self.accept(retry,True)
        self.assertFalse(self.path.exists())

    def test_manual_history_interrupted_after_unlink_never_reauthorizes_path(self):
        _,review = self.manual_fixture()
        save = pocket.save_history
        def fail_after_unlink(*args):
            if not self.path.exists():
                raise OSError('fixture')
            save(*args)
        with patch.object(pocket,'save_history',side_effect=fail_after_unlink):
            with self.assertRaisesRegex(pocket.Problem,'Cleanup changed'):
                self.accept(review,True)
        self.assertFalse(self.path.exists())
        self.assertTrue(self.q.history_error)
        self.assertEqual(self.q.history[0]['cleanup'][0]['result'],'Removed after verified upgrade')
        interrupted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        pending = interrupted.history[0]['cleanup'][0]['result']
        self.assertIn('Outcome uncertain',pending)
        self.assertIn('.tube-delete-',pending)
        shutil.copyfile(self.low,self.path)
        result = interrupted.action(dict(op='reviewUnverified',ticket=interrupted.history[0]['ticket']))
        self.assertIn('changed',result['copies'][0]['blocked'])
        self.q.retry_history()
        restarted = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertEqual(restarted.history[0]['cleanup'][0]['result'],'Removed after verified upgrade')
        self.assertTrue(self.path.exists())

    def test_batch_interruption_keeps_first_outcome_and_retries_only_untouched_copy(self):
        other = self.archive/'Example (2).mkv'
        shutil.copyfile(self.low,other)
        path,review = self.manual_fixture()
        q = self.q
        remove = q.remove_older
        def interrupt(job,copy,published):
            if copy.path==str(other):
                raise KeyboardInterrupt
            remove(job,copy,published)
        entries = [dict(token=review['token'],automatic=[],remove=[0,1])]
        with patch.object(q,'remove_older',side_effect=interrupt),self.assertRaises(KeyboardInterrupt):
            q.action(dict(op='finishUpgrades',approved=True,entries=entries))
        self.q = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertFalse(self.path.exists())
        self.assertTrue(other.exists())
        retry = self.manual_review()
        self.assertEqual([c['path'] for c in retry['copies']],[str(other)])
        self.assertFalse(retry['copies'][0]['blocked'])
        self.accept(retry,True)
        self.assertFalse(other.exists())
        self.assertTrue(path.exists())

    def test_batch_reports_verified_and_removed_despite_late_directory_error(self):
        _,review = self.manual_fixture()
        rmdir = os.rmdir
        def fail_temp(name,*args,**kwargs):
            if str(name).startswith('.tube-delete-'):
                raise PermissionError
            rmdir(name,*args,**kwargs)
        with patch.object(os,'rmdir',side_effect=fail_temp):
            result = self.q.action(dict(op='finishUpgrades',approved=True,
                entries=[dict(token=review['token'],automatic=[],remove=[0])]))
        self.assertEqual(result['removed'],1)
        row, = result['results']
        self.assertTrue(row['accepted'])
        self.assertIn('cleanup incomplete',row['error'])
        self.assertIn('Removed',row['cleanup'][0]['result'])

    def test_manual_retries_failed_removal_with_new_review(self):
        path,review = self.manual_fixture()
        with patch.object(pocket,'remove_publication',side_effect=PermissionError):
            self.accept(review,True)
        self.assertTrue(self.path.exists())
        with self.assertRaises(pocket.Problem):
            self.accept(review,True)
        self.accept(self.manual_review(),True)
        self.assertFalse(self.path.exists())
        self.assertTrue(path.exists())

    def test_earlier_removal_preserves_another_videos_approval(self):
        q = self.q
        other = self.archive/'Other.mkv'
        shutil.copyfile(self.low,other)
        first = self.request()
        second_info = dict(page_info('https://example.org/other'),title='Other')
        hit, = q.action(dict(op='compareNames',names=[['Other']],includeCandidates=True))['candidates'][0]
        token = hit['token']
        q.action(dict(op='inspectCandidate',version=3,token=token,info=second_info,folderVersion=q.folder_version))
        second = dict(first,rows=[dict(self.row,info=second_info)],
                      upgrade=dict(first['upgrade'],tokens=[token],id=second_info['id'],sourceId=second_info['sourceId']))
        self.assertEqual(len(q.action(first)['added']),1)
        job = self.execute()
        self.assertEqual(job['cleanup'],[dict(path=str(self.path),result='Removed after verified upgrade')])
        self.assertNotIn(first['upgrade']['tokens'][0],q.candidate_reviews)
        self.assertEqual(len(q.action(second)['added']),1)
        self.assertTrue(other.exists())

    def test_recheck_requires_measurement_approval_and_an_unchanged_path(self):
        q = self.q
        request = self.request()
        token, = request['upgrade']['tokens']
        review = q.candidate_reviews[token]
        measured = review.measured
        with patch.object(q,'recheck_upgrade_paths') as probe:
            for change in (dict(approved=False),dict(upgrade=dict(request['upgrade'],approved=False)),
                           dict(rows=[dict(self.row,info=page_info('https://example.org/other'))])):
                with self.subTest(change=change),self.assertRaises(pocket.Problem):
                    q.action(dict(request,**change))
            review.measured = None
            with self.assertRaises(pocket.Problem):
                q.action(request)
            probe.assert_not_called()
        review.measured = measured
        self.path.write_bytes(b'changed')
        with self.assertRaisesRegex(pocket.Problem,'changed or is unavailable'):
            q.action(request)
        self.assertFalse(q.waiting)
        self.assertEqual(self.path.read_bytes(),b'changed')

    def test_two_concurrent_file_inspections_across_clients(self):
        q = self.q
        token = self.request()['upgrade']['tokens'][0]
        inspect = dict(op='inspectCandidate',version=3,token=token,info=self.info,folderVersion=q.folder_version)
        both = threading.Barrier(3,timeout=5)
        release = threading.Event()
        errors = []
        def blocked_read(*args):
            both.wait()
            release.wait(5)
            raise pocket.Problem('fixture finished')
        def inspect_file():
            try:
                q.action(inspect)
            except pocket.Problem as exc:
                errors.append(str(exc))
        with patch.object(pocket,'read_copy',side_effect=blocked_read) as read:
            workers = [threading.Thread(target=inspect_file) for _ in range(2)]
            for worker in workers:
                worker.start()
            try:
                both.wait()
                with self.assertRaisesRegex(pocket.Problem,'Two duplicate quality checks'):
                    q.action(inspect)
            finally:
                release.set()
                for worker in workers:
                    worker.join(5)
            self.assertEqual(read.call_count,2)
        self.assertEqual(errors,['fixture finished']*2)
        self.assertEqual(q.action(inspect)['quality'],720)

    def test_scope_and_restart(self):
        req = self.request()
        q = self.q
        for changes in [dict(id='Other'),dict(height=720),dict(approved=False),dict(remove=1),
                        dict(sourceId='wrong'),dict(path=str(self.path)),dict(tokens=[str(self.path)]),
                        dict(tokens=req['upgrade']['tokens']*2)]:
            with self.subTest(changes=changes),self.assertRaises(pocket.Problem):
                q.action(dict(req,upgrade=dict(req['upgrade'],**changes)))
        for changes in [dict(op='submit'),dict(rows=[dict(self.row,fixedQuality=False)]),
                        dict(folderVersion='old'),dict(version=2)]:
            with self.assertRaises(pocket.Problem):
                q.action(dict(req,**changes))
        q.action(req)
        raw = (self.base/'session.json').read_text()
        self.assertNotIn(str(self.path),raw)
        self.assertNotIn(req['upgrade']['tokens'][0],raw)
        restored = pocket.Queue(self.output,prefs=self.base/'limits.json')
        self.assertTrue(restored.pending)
        self.assertFalse(restored.waiting)
        with self.assertRaises(pocket.Problem):
            restored.action(req)
        job = q.waiting[0]
        q.action(dict(op='cancel',id=job['id'],ticket=job['ticket']))
        self.assertNotIn('upgradeCopies',job)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())

    def test_disabled_and_ordinary(self):
        self.assertTrue(self.q.config['removeOlderCopies'])
        with self.assertRaisesRegex(pocket.Problem,'removeOlderCopies received 1'):
            self.q.action(dict(op='settings',removeOlderCopies=1))
        self.q.action(dict(op='settings',removeOlderCopies=False,exportSource=True))
        self.assertFalse(pocket.Queue(self.output,prefs=self.base/'limits.json').config['removeOlderCopies'])
        self.q.action(self.request(False))
        job = self.execute()
        self.assertIn('disabled',job['cleanup'][0]['result'])
        self.assertTrue(self.path.exists())
        data = pocket.container_tags(self.output/job['filename'],[pocket.STRUCTURED_TAG])
        self.assertEqual(json.loads(data[pocket.STRUCTURED_TAG])['sourcePage'],self.info['sourcePage'])
        req = self.request()
        del req['upgrade']
        self.row['repeat'] = self.q.last_save(self.info['id'])
        self.q.action(dict(req,op='submit'))
        self.assertNotIn('cleanup',self.execute())
        self.assertTrue(self.path.exists())

    def test_hls_zero_bitrate_placeholder_on_both_tracks(self):
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-y','-i',self.low,'-map','0','-c','copy',
                        '-metadata:s:v','VARIANT_BITRATE=0','-metadata:s:a','VARIANT_BITRATE=0',self.path],check=True)
        with self.path.open('rb') as source:
            tracks=pocket.inspect_media(source.fileno(),'mkv',self.info)[1]
        self.assertEqual([pocket.media_tags(s['tags'])['variant_bitrate'] for s in tracks],['0','0'])
        self.q.action(self.request())
        job=self.execute()
        self.assertIn('filename',job,job['state'])
        self.assertEqual(job['cleanup'],[dict(path=str(self.path),result='Removed after verified upgrade')])
        self.assertFalse(self.path.exists())
        self.assertTrue((self.output/job['filename']).is_file())

    def test_generated_statistics_and_creation_date(self):
        created='2020-01-05T14:33:55.000000Z'
        fields=['BPS=8048','NUMBER_OF_FRAMES=4','NUMBER_OF_BYTES=1006',
                '_STATISTICS_TAGS=BPS DURATION NUMBER_OF_FRAMES NUMBER_OF_BYTES',
                '_STATISTICS_WRITING_APP=mkvmerge v97.0 64-bit',
                '_STATISTICS_WRITING_DATE_UTC=2020-01-05 14:33:55']
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-y','-i',self.low,'-map','0','-c','copy',
                        '-metadata','creation_time='+created,'-metadata:s:a','VARIANT_BITRATE=123456',
                        *(arg for field in fields for arg in ('-metadata:s:v',field)),self.path],check=True)
        with self.path.open('rb') as source:
            _,tracks,tags=pocket.inspect_media(source.fileno(),'mkv',self.info)
        self.assertEqual(tags['creation_time'],created)
        self.assertIn('_statistics_tags',pocket.media_tags(tracks[0]['tags']))
        for key,value in [('BPS','unknown'),('_STATISTICS_TAGS','BPS TITLE'),('CUSTOM','private'),
                          ('_STATISTICS_WRITING_APP','custom'),('_STATISTICS_WRITING_DATE_UTC','unknown')]:
            with self.subTest(key=key):
                edited=dict(tracks[0],tags=dict(tracks[0]['tags'],**{key:value}))
                self.assertEqual(pocket.upgrade_track_tags(edited).get(key.lower()),value)
        self.q.action(self.request())
        job=self.execute()
        self.assertFalse(self.path.exists(),job['cleanup'])
        self.assertEqual(pocket.container_tags(self.output/job['filename'],['creation_time'])['creation_time'],created)

    def test_additional_audio(self):
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-y','-i',self.low,'-map','0','-map','0:a',
                        '-c','copy',self.path],check=True)
        self.q.action(self.request())
        job = self.execute()
        self.assertIn('Additional audio',job['cleanup'][0]['result'])
        self.assertTrue(self.path.exists())

    def test_change_and_revocation_at_cleanup(self):
        other = self.archive/'Example (2).mkv'
        shutil.copyfile(self.low,other)
        self.q.action(self.request())
        original = self.q.remove_older
        def race(job,copy,published):
            if copy.path==str(self.path):
                self.path.write_bytes(b'changed')
            else:
                self.q.action(dict(op='settings',rights=False))
                self.q.action(dict(op='settings',rights=True))
            original(job,copy,published)
        with patch.object(self.q,'remove_older',side_effect=race):
            job = self.execute()
        self.assertIn('filename',job)
        self.assertEqual(self.path.read_bytes(),b'changed')
        self.assertTrue(other.exists())
        self.assertIn('Permission changed',job['cleanup'][1]['result'])

    def test_lost_folder_approval(self):
        self.q.action(self.request())
        self.q.action(dict(op='comparisonFolder',path=str(self.archive),approved=True,add=False))
        job = self.execute()
        self.assertIn('folders',job['cleanup'][0]['result'])
        self.assertTrue(self.path.exists())

    def test_unverified_metadata(self):
        self.q.action(self.request())
        with patch.object(pocket,'embed_tags',side_effect=pocket.Problem('bad metadata')), \
             patch.object(self.q,'published_media',wraps=self.q.published_media) as published:
            job = self.execute()
        published.assert_not_called()
        self.assertIn('filename',job)
        self.assertTrue(self.path.exists())
        self.assertIn('Kept',job['cleanup'][0]['result'])

    def test_failed_height_verification(self):
        self.q.action(self.request())
        with patch.object(self.q,'replacement',side_effect=pocket.Problem('unavailable')), \
             patch.object(pocket,'verify',return_value=dict(height=720)):
            job = self.execute()
        self.assertNotIn('filename',job)
        self.assertTrue(self.path.exists())
        self.assertNotIn('upgradeCopies',job)

    def test_read_only_gate_and_exact_identity(self):
        q = self.q
        old = pocket.file_stamp(self.path.stat())
        req = self.request()
        token = req['upgrade']['tokens'][0]
        inspection = dict(op='inspectCandidate',version=3,token=token,info=self.info,folderVersion=q.folder_version)
        self.assertFalse(q.action(inspection)['exact'])
        self.assertEqual(pocket.file_stamp(self.path.stat()),old)
        self.assertFalse(q.history or q.records)
        for changes in [dict(version=1),dict(token='unknown'),dict(path=str(self.path))]:
            with self.assertRaises(pocket.Problem):
                q.action(dict(inspection,**changes))
        with self.assertRaises(pocket.Problem):
            q.action(dict(req,rows=[dict(self.row,best=dict(self.row['best'],height=720))],
                          upgrade=dict(req['upgrade'],height=720)))
        with patch.object(q,'monotonic',return_value=q.candidate_reviews[token].expires),self.assertRaisesRegex(
                pocket.Problem,'File review expired'):
            q.action(req)
        q.action(dict(op='settings',rights=False))
        with self.assertRaises(pocket.Problem):
            q.action(inspection)
        q.action(dict(op='settings',rights=True))
        with self.assertRaises(pocket.Problem):
            q.action(req)
        self.assertEqual(pocket.file_stamp(self.path.stat()),old)

    def test_passive_scan_rollover_keeps_review_but_not_folder_access(self):
        q = self.q
        req = self.request()
        token, = req['upgrade']['tokens']
        with patch.object(q,'monotonic',return_value=q.name_cache[0]+1):
            hit, = q.action(dict(op='compareNames',names=[['Example']],indexMode='poll',
                                 includeCandidates=True))['candidates'][0]
            self.assertNotEqual(hit['token'],token)
            self.assertEqual(hit['reviewToken'],token)
            with self.assertRaises(pocket.Problem):
                q.action(dict(op='openCandidateFolder',token=token))
            q.action(dict(op='inspectCandidate',version=3,token=hit['token'],info=self.info,
                          folderVersion=q.folder_version))
            with self.assertRaisesRegex(pocket.Problem,'only once'):
                q.action(dict(req,upgrade=dict(req['upgrade'],tokens=[token,hit['token']])))
            self.assertEqual(len(q.action(req)['added']),1)
            self.assertEqual(q.action(req)['added'],[])
            job, = q.waiting
            self.assertEqual(job['upgradeCopies'][0].hit.stamp,pocket.file_stamp(self.path.stat()))

    def test_review_does_not_follow_replacement_or_hold_helper_forever(self):
        q = self.q
        q.on_demand = True
        q.paused = False
        q.browser = lambda:True
        q.monotonic = lambda:0
        self.request()
        self.path.write_bytes(b'changed')
        with patch.object(q,'schedule_index',return_value=False):
            q.tick(pocket.COMPARE_SECONDS+1)
            self.assertIsNone(q.idle_since)
            q.monotonic = lambda:pocket.INDEX_FRESH_SECONDS+1
            hit, = q.action(dict(op='compareNames',names=[['Example']],indexMode='review',
                                 includeCandidates=True))['candidates'][0]
            self.assertNotIn('reviewToken',hit)
            q.tick(pocket.hls.REVIEW_SECONDS)
            self.assertIsNotNone(q.idle_since)

    def test_user_refresh_revokes_review(self):
        q = self.q
        req = self.request()
        q.action(dict(op='compareNames',names=[['Example']],refresh=True,includeCandidates=True))
        with self.assertRaisesRegex(pocket.Problem,'File review expired'):
            q.action(req)
        self.assertFalse(q.waiting)

    def test_conflicting_embedded_identity(self):
        q = self.q
        req = self.request()
        other = page_info('https://example.org/another')
        q.action(dict(op='tagCandidate',info=other,token=req['upgrade']['tokens'][0],version=3,
                      folderVersion=q.folder_version,approved=True,exportSource=False))
        req = self.request()
        with self.assertRaises(pocket.Problem):
            q.action(req)
        self.assertTrue(self.path.exists())

    def test_tagged_source_and_keywords(self):
        q = self.q
        req = self.request()
        q.action(dict(op='tagCandidate',info=self.info,token=req['upgrade']['tokens'][0],version=3,
                      folderVersion=q.folder_version,approved=True,exportSource=False))
        q.action(self.request())
        job = self.execute()
        tags = pocket.container_tags(self.output/job['filename'],['keywords',pocket.QUICKTIME_KEYWORDS])
        self.assertEqual(tags,{'keywords':'One, Two, Reviewed',pocket.QUICKTIME_KEYWORDS:'One, Two, Reviewed'})
        self.assertFalse(self.path.exists(),job['cleanup'])

    def test_publication_replaced(self):
        self.q.action(self.request())
        remove = self.q.remove_older
        def replace(job,original,published):
            path = self.output/job['filename']
            path.unlink()
            path.write_bytes(b'replacement')
            remove(job,original,published)
        with patch.object(self.q,'remove_older',side_effect=replace), \
             patch.object(os,'rename',wraps=os.rename) as move:
            job = self.execute()
        # Even a rolled-back move can disrupt a player or an active index.
        move.assert_not_called()
        self.assertIn('Published file changed',job['cleanup'][0]['result'])
        self.assertTrue(self.path.exists())

    def test_duration_and_metadata_retention(self):
        self.q.action(self.request(False))
        job = self.execute()
        with self.path.open('rb') as original,(self.output/job['filename']).open('rb') as saved:
            old = pocket.inspect_media(original.fileno(),'mkv',self.info)
            new = pocket.inspect_media(saved.fileno(),'mp4',self.info)
        self.assertFalse(pocket.retention_reason(old,new))
        for index,stream in enumerate(old[1]):
            for key,value in [('title','Commentary'),('language','eng'),('x-custom','0'),
                              ('handler_name','Director commentary'),('vendor_id','custom'),('BPS','1'),
                              ('_STATISTICS_TAGS','TITLE'),('VARIANT_BITRATE','unknown')]:
                with self.subTest(stream=stream['codec_type'],key=key,value=value):
                    tracks=old[1].copy()
                    tags=dict(stream.get('tags',{}),VARIANT_BITRATE='0')
                    tags[key]=value
                    tracks[index]=dict(stream,tags=tags)
                    reason=pocket.retention_reason((old[0],tracks,old[2]),new)
                    self.assertIn(stream['codec_type'].capitalize()+' track metadata differs',reason)
                    if key=='language':
                        self.assertIn('language',reason)
            default='VideoHandler' if stream['codec_type']=='video' else 'SoundHandler'
            tracks=old[1].copy()
            tracks[index]=dict(stream,tags=dict(handler_name=default))
            target=[dict(s,tags={}) for s in new[1]]
            self.assertFalse(pocket.retention_reason((old[0],tracks,old[2]),(new[0],target,new[2])))
        self.assertTrue(pocket.retention_reason((*old[:2],dict(old[2],variant_bitrate='0')),new))
        for seconds in (-.251,.251):
            changed = dict(old[0],durationSeconds=new[0]['durationSeconds']+seconds)
            self.assertIn('Duration',pocket.retention_reason((changed,*old[1:]),new))
        self.assertIn('metadata',pocket.retention_reason((*old[:2],dict(old[2],album='Different')),new))
        self.assertIn('Chapters',pocket.retention_reason((dict(old[0],chapters=1),*old[1:]),new))
        for kind in ('attachment','subtitle','data'):
            self.assertTrue(pocket.retention_reason((old[0],old[1]+[dict(codec_type=kind)],old[2]),new))
        self.assertTrue(pocket.retention_reason(old,(dict(new[0],exact=False),*new[1:])))
        self.assertTrue(pocket.retention_reason(old,(dict(new[0],quality=720),*new[1:])))

    def test_final_stamp_after_inspection(self):
        self.q.action(self.request())
        remove = pocket.remove_publication
        def change(*args,**kwargs):
            self.path.chmod(0o400)
            return remove(*args,**kwargs)
        with patch.object(pocket,'remove_publication',side_effect=change):
            job = self.execute()
        self.assertIn('Kept',job['cleanup'][0]['result'])
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())

    def test_cancellation_during_transfer(self):
        self.q.action(self.request())
        def stop(job,path,pacer):
            self.fetch(job,path,pacer)
            job['cancel'].set()
        self.q.fetch = stop
        with patch.object(self.q,'publish',wraps=self.q.publish) as publish:
            job = self.execute()
        publish.assert_not_called()
        self.assertNotIn('filename',job)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())
        self.assertIn('Kept',job['cleanup'][0]['result'])

    def test_old_client_notice(self):
        self.assertTrue(self.q.action(dict(op='status',reviewing=False))['updateUserscript'])
        self.assertFalse(self.q.action(dict(op='status',reviewing=False,candidateProtocol=1))['updateUserscript'])

    def test_cancellation_during_transfer_verification(self):
        self.q.action(self.request())
        embed = pocket.embed_tags
        def stop(stage,job,tags,measured):
            tagged = embed(stage,job,tags,measured)
            job['cancel'].set()
            return tagged
        with patch.object(pocket,'embed_tags',side_effect=stop), \
             patch.object(self.q,'publish',wraps=self.q.publish) as publish:
            job = self.execute()
        publish.assert_not_called()
        self.assertNotIn('filename',job)
        self.assertEqual(self.path.read_bytes(),self.low.read_bytes())

    def inject_late_sync_error(self,operation):
        unlink,sync = os.unlink,os.fsync
        removed = injected = False
        def observe(name,*args,**kwargs):
            nonlocal removed
            unlink(name,*args,**kwargs)
            if name==self.path.name:
                removed = True
        def fail(fd):
            nonlocal injected
            if removed and not injected:
                injected = True
                raise OSError('Sync after unlink failed')
            sync(fd)
        with patch.object(os,'unlink',side_effect=observe),patch.object(os,'fsync',side_effect=fail):
            result = operation()
        self.assertTrue(injected)
        self.assertFalse(self.path.exists())
        return result

    def test_automatic_sync_after_unlink_never_reports_kept(self):
        self.q.action(self.request())
        job = self.inject_late_sync_error(self.execute)
        self.assertEqual(job['cleanup'][0]['result'],'Removed after verified upgrade')

    def test_manual_sync_after_unlink_reports_committed_count(self):
        _,review = self.manual_fixture()
        entries = [dict(token=review['token'],automatic=[],remove=[0])]
        result = self.inject_late_sync_error(lambda:self.q.action(dict(op='finishUpgrades',approved=True,entries=entries)))
        self.assertEqual(result['removed'],1)
        self.assertIn('error',result['results'][0])
        self.assertEqual(result['results'][0]['cleanup'][0]['result'],'Removed after verified upgrade')

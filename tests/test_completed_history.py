"""Restart and expiry coverage using synthetic 1.9-format private save records."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pocket
from test_candidate_tagging import page_info, sample


def historical_saves(base, count=9, *, originals=False):
    library,archive = base/'Saved',base/'Archive'
    library.mkdir(parents=True)
    archive.mkdir()
    fixture = base/'fixture.mp4'
    sample(fixture)
    if originals:
        lower = base/'lower.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',fixture,'-vf','scale=854:480',
                        '-threads','1','-c:a','copy',lower],check=True)
    folder = library.stat()
    records,rows = {},[]
    for i in range(count):
        source = page_info().get('sourcePage')+str(i)
        info = page_info(source)
        filename = f'Synthetic save {i+1}.mp4'
        saved = library/filename
        shutil.copyfile(fixture,saved)
        stat = saved.stat()
        saved_at = float(100+i)
        occurrence = f'{i+100:016x}'
        warning = 'Synthetic timing warning'
        manual = dict(version=1,accepted=False,originals=[],sidecar=None)
        if originals:
            original = archive/f'Original {i+1}.mp4'
            shutil.copyfile(lower,original)
            manual['originals'].append(dict(path=str(original),result='Kept · Awaiting manual review'))
        # Match the published 1.9 history format without using today's writer.
        slot = dict(id=info['id'],sourceId=info['sourceId'],sourcePage=source,title=filename,
                    savedFolder=str(library),savedFolderId=f'{folder.st_dev}:{folder.st_ino}',
                    savedFileId=[stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns],
                    savedAt=saved_at,filename=filename,occurrence=occurrence,selectedHeight=720,
                    measuredWidth=1280,measuredHeight=720,unverifiedReason=warning,manual=manual)
        records[info['id']] = dict(saved=[saved_at],details=[slot])
        rows.append(dict(id=info['id'],filename=filename,title=filename,occurrence=occurrence,
                         height=720,savedAt=saved_at,number=i+1,state='Unverified · Saved'))
    (base/'history.json').write_text(json.dumps(records))
    queue = pocket.Queue(library,prefs=base/'settings.json')
    queue.action(dict(op='settings',rights=True))
    if originals:
        queue.action(dict(op='comparisonFolder',path=str(archive),approved=True,add=True))
    queue.session_path.write_text(json.dumps(pocket.session_data([],[],list(reversed(rows)),False,queue.last_save)))
    return library,archive


def additional_results(queue,library,count=105):
    source = sorted(library.glob('Synthetic save *.mp4'))[0].read_bytes()
    folder = library.stat()
    for i in range(count):
        filename = f'Later save {i+1}.mp4'
        path = library/filename
        path.write_bytes(source)
        ident = f'later{i+1}'
        job = dict(id=ident,info=dict(id=ident,title=filename),filename=filename,
                   savedAt=float(1000+i),publishedStamp=pocket.file_stamp(path.stat()),height=720)
        queue.record_publication(job,dict(height=720,width=1280,bytes=len(source)),library,(folder.st_dev,folder.st_ino))
        queue.history.appendleft(dict(id=ident,ticket=f'{1000+i:016x}',number=1000+i,
                                      filename=filename,height=720,occurrence=job['occurrence'],
                                      savedAt=job['savedAt'],state='Saved'))
    queue.checkpoint(force=True)


def saved_action(op,item,**fields):
    return dict(op=op,id=item['id'],occurrence=item['occurrence'],**fields)


class CompletedHistory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def queue(self,library,**kwargs):
        return pocket.Queue(library,prefs=self.base/'settings.json',**kwargs)

    def test_nine_1_9_saves_survive_idle_restart_clear_and_later_results(self):
        library,_ = historical_saves(self.base)
        clock = [1000.]
        previous = self.queue(library,on_demand=True,browser=lambda:False,monotonic=lambda:clock[0])
        original = previous.action(dict(op='status'))['completed']
        self.assertEqual(len(original),9)
        previous.tick(clock[0])
        clock[0] += pocket.IDLE_SECONDS
        previous.tick(clock[0])
        self.assertTrue(previous.stopping)
        restarted = self.queue(library)
        fresh = restarted.action(dict(op='status'))['completed']
        self.assertNotEqual(fresh[0]['ticket'],original[0]['ticket'])
        with patch.object(restarted,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            restarted.action(saved_action('openCompletedFile',original[0]))
            opener.assert_called_once_with(str(library/original[0]['filename']))
        cleared = restarted.action(dict(op='clearCompleted',tickets=[item['ticket'] for item in fresh]))
        self.assertFalse(cleared['completed'])
        self.assertEqual(cleared['historyReviewCounts']['unverified'],9)
        additional_results(restarted,library)
        restarted = self.queue(library)
        status = restarted.action(dict(op='status'))
        self.assertEqual(len(status['completed']),100)
        self.assertTrue(all(item['id'].startswith('later') for item in status['completed']))
        review = restarted.action(dict(op='completedHistory',kind='unverified',offset=0))
        self.assertEqual(review['total'],9)
        self.assertEqual([item['occurrence'] for item in original],[item['occurrence'] for item in review['items']])
        with patch.object(restarted,'start_file_opener') as opener, patch.object(restarted,'discover') as discovery:
            opener.return_value.wait.return_value = 0
            for item in review['items']:
                path = library/item['filename']
                before = path.stat(),path.read_bytes()
                restarted.action(saved_action('openCompletedFile',item))
                opener.assert_called_with(str(path))
                inspected = restarted.action(saved_action('reviewUnverified',item))
                result = restarted.action(dict(op='verifyCompleted',token=inspected['token'],approved=True,remove=[]))
                self.assertTrue(result['accepted'])
                self.assertEqual((path.stat().st_mtime_ns,path.stat().st_ctime_ns,path.read_bytes()),
                                 (before[0].st_mtime_ns,before[0].st_ctime_ns,before[1]))
            self.assertEqual(opener.call_count,9)
            discovery.assert_not_called()
        restarted = self.queue(library)
        self.assertEqual(restarted.action(dict(op='status'))['historyReviewCounts']['unverified'],0)
        for item in original:
            self.assertEqual(restarted.quality_history()[item['id']]['highest'],720)

    def test_expired_approval_cannot_mutate_and_renewal_binds_exact_evidence(self):
        library,archive = historical_saves(self.base,1,originals=True)
        clock = [2000.]
        queue = self.queue(library,monotonic=lambda:clock[0])
        item, = queue.history
        first = queue.action(saved_action('reviewUnverified',item))
        original, = archive.iterdir()
        self.assertFalse(first['copies'][0].get('blocked'),first)
        clock[0] += pocket.MANUAL_REVIEW_SECONDS
        entry = dict(token=first['token'],automatic=[],remove=[0])
        request = dict(op='finishUpgrades',approved=True,entries=[entry])
        with self.assertRaises(pocket.Problem) as stale:
            queue.action(request)
        self.assertEqual(stale.exception.issue['reason'],'removal_approval_expired')
        self.assertTrue(original.exists())
        second = queue.action(saved_action('reviewUnverified',item,reviewToken=first['token']))
        self.assertNotEqual(second['token'],first['token'])
        self.assertEqual(second['evidence'],first['evidence'])
        restarted = self.queue(library,monotonic=lambda:clock[0])
        third = restarted.action(saved_action('reviewUnverified',item,reviewToken=second['token']))
        self.assertEqual(third['evidence'],second['evidence'])
        self.assertEqual(restarted.action(saved_action('reviewUnverified',item,reviewToken=third['token'])),
                         {key:third[key] for key in ('token','evidence')})
        replacement = archive/'temporary.mp4'
        shutil.copyfile(original,replacement)
        replacement.replace(original)
        renewed = restarted.action(saved_action('reviewUnverified',item,reviewToken=third['token']))
        self.assertNotEqual(renewed['evidence'],third['evidence'])
        self.assertTrue(original.exists())
        self.assertEqual(restarted.action(dict(op='status'))['historyReviewCounts']['upgrades'],1)
        removal = dict(request,entries=[dict(entry,token=renewed['token'])])
        self.assertEqual(restarted.action(removal)['removed'],1)
        self.assertFalse(original.exists())
        with self.assertRaises(pocket.Problem):
            restarted.action(removal)
        self.assertTrue((library/item['filename']).is_file())

    def test_repeated_actions_and_cross_tab_forget_do_not_claim_success(self):
        library,_ = historical_saves(self.base,2)
        queue = self.queue(library)
        first,other = queue.history
        with self.assertRaises(pocket.Problem) as wrong_source:
            queue.action(dict(saved_action('openCompletedFile',first),id=other['id']))
        self.assertEqual(wrong_source.exception.issue['reason'],'completed_stale')
        opened = queue.action(saved_action('reviewUnverified',first))
        request = dict(op='verifyCompleted',token=opened['token'],approved=True,remove=[])
        rev = queue.seen_version
        self.assertTrue(queue.action(request)['accepted'])
        self.assertNotEqual(queue.seen_version,rev)
        rev = queue.seen_version
        with self.assertRaises(pocket.Problem):
            queue.action(request)
        self.assertEqual(queue.seen_version,rev)
        renewed = queue.action(saved_action('reviewUnverified',first))
        self.assertTrue(queue.action(dict(request,token=renewed['token']))['alreadyAccepted'])
        self.assertEqual(queue.seen_version,rev)
        other_review = queue.action(saved_action('reviewUnverified',other))
        queue.action(dict(op='clearHistory',period='all'))
        self.assertFalse(queue.action(dict(op='completedHistory',kind='unverified',offset=0))['items'])
        with self.assertRaises(pocket.Problem) as forgotten:
            queue.action(dict(request,token=other_review['token']))
        self.assertEqual(forgotten.exception.issue['reason'],'completed_stale')
        stale_clear = queue.action(dict(op='clearCompleted',tickets=[other['ticket']]))
        self.assertEqual(stale_clear['completedChanged'],0)
        stale_delete = queue.action(dict(op='deleteSaved',ticket=other['ticket'],approved=True))
        self.assertEqual(stale_delete['completedChanged'],0)
        self.assertTrue((library/other['filename']).exists())

    def test_open_distinguishes_missing_changed_and_inaccessible_saved_items(self):
        library,_ = historical_saves(self.base,1)
        queue = self.queue(library)
        item, = queue.history
        open_file = saved_action('openCompletedFile',item)
        path = library/item['filename']
        with patch.object(queue,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            path.rename(library/'moved.mp4')
            with self.assertRaises(pocket.Problem) as missing:
                queue.action(open_file)
            self.assertEqual(missing.exception.issue['reason'],'saved_file_missing')
            shutil.copyfile(library/'moved.mp4',path)
            with self.assertRaises(pocket.Problem) as changed:
                queue.action(open_file)
            self.assertEqual(changed.exception.issue['reason'],'saved_file_changed')
            with patch.object(os,'access',return_value=False),self.assertRaises(pocket.Problem) as inaccessible:
                queue.action(open_file)
            self.assertEqual(inaccessible.exception.issue['reason'],'saved_folder_inaccessible')
            opener.assert_not_called()

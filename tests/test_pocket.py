import http.client
import hashlib
import base64
import errno
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import DEFAULT, patch, Mock
import pocket as app
from discovery import HOSTS

def pairing_fixture(root,key):
    root.mkdir()
    for name in ('pocket.py','engine.py','hls.py','discovery.py','firefox_session.py','library_index.py','pocket.template.js','VERSION'):
        shutil.copyfile(app.ROOT/name,root/name)
    shutil.copytree(app.ROOT/'art',root/'art')
    private=root/'private'
    private.mkdir(mode=0o700)
    (private/'key').write_text(key)
    return private


def prepare_cli(root):
    return subprocess.run(['/usr/bin/python3','-B','pocket.py','prepare'],cwd=root,
                          env=dict(os.environ,PATH=str(root/'empty-bin')),capture_output=True,text=True)


def row(key='a',height=720):
    return dict(info=dict(title='Same: title',id=key,views=0,secret='private'),
                best=dict(height=height,ext='mp4',url=f'https://media.{HOSTS["sb_cdn"]}/v.mp4?secret=abc'))


def batch(*keys, **overrides):
    return dict(dict(op='submit',approved=True,rows=[row(k) for k in keys],minimum=720,
                     parallel=2,metadata=True,kib=0),**overrides)


def clip(path, height=720):
    subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i',
                    f'color=blue:s=1280x{height}:r=4','-t','1','-c:v','mpeg4',path],check=True)


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.lib = self.base/'library'

    def test_tag_routing_settings_and_containment(self):
        self.lib.mkdir()
        outside=self.base/'library-other'
        outside.mkdir()
        (self.lib/'escape').symlink_to(outside)
        (self.lib/'file').write_text('test')
        queue=app.Queue(self.lib)
        status=queue.action(dict(op='status'))
        self.assertEqual(status['settings']['tagRoutes'],[])
        save=dict(op='settings',routeVersion=status['routeVersion'])
        for rules in (None,{},[None],[{'tag':'x'}],[dict(tag='bad=',folder=str(outside))],
                      [dict(tag='',folder='Trips')],[dict(tag='x',folder=10)],
                      [dict(tag='x',folder='../library-other')]):
            with self.subTest(rules=rules),self.assertRaisesRegex(app.Problem,'tagRoutes'):
                queue.action(dict(save,tagRoutes=rules))
        for folder,reason in [('escape','subfolder'),('file','file or symbolic link')]:
            with self.subTest(folder=folder),self.assertRaisesRegex(app.Problem,reason):
                queue.action(dict(save,tagRoutes=[dict(tag='x',folder=folder)]))
        self.assertEqual(queue.config['tagRoutes'],[])
        trips=self.lib/'Trips'
        trips.mkdir()
        rule=dict(tag='trip = new',folder='Trips')
        reply=queue.action(dict(save,tagRoutes=[rule,rule],rights=True))
        self.assertEqual(queue.config['tagRoutes'],[dict(tag='trip=new',folder='Trips')])
        with self.assertRaisesRegex(app.Problem,'routes changed'):
            queue.action(dict(save,tagRoutes=[]))
        trips.rename(self.lib/'moved')
        trips.symlink_to(outside)
        rows=[dict(info=dict(id='a',tags=['trip=new'])),dict(info=dict(id='b',tags=['Trip=new']))]
        reviews=queue.action(dict(op='previewRoutes',rows=rows,routeVersion=reply['routeVersion']))['routes']
        self.assertIn('subfolder',reviews[0]['error'])
        self.assertEqual(reviews[1]['options'][0]['path'],str(self.lib))
        queue.action(dict(op='settings',tagRoutes=[],routeVersion=reply['routeVersion']))

    def test_missing_route_previews_are_read_only_and_explicit_settings_create_both_paths(self):
        self.lib.mkdir()
        queue=app.Queue(self.lib)
        relative=self.lib/'Journeys'/'Episodes'
        absolute=self.base/'Other'/'Set'/'Episodes'
        rules=[dict(tag='travel',folder='Journeys/Episodes'),dict(tag='episode',folder=str(absolute))]
        for rule,target,missing in zip(rules,(relative,absolute),(2,3)):
            preview=queue.action(dict(op='previewRouteFolder',folder=rule['folder'],routeVersion=queue.route_version))
            self.assertEqual(preview['route']['path'],str(target))
            self.assertEqual(preview['route']['missing'],missing)
            self.assertIsNone(preview['route']['folderId'])
            self.assertFalse(target.exists())
        self.assertFalse(relative.parent.exists())
        self.assertFalse(absolute.parents[1].exists())
        original=queue.route_version
        for _ in range(2):
            queue.action(dict(op='settings',tagRoutes=rules,routeVersion=original))
            for rule,target in zip(rules,(relative,absolute)):
                preview=queue.action(dict(op='previewRouteFolder',folder=rule['folder'],routeVersion=queue.route_version))
                self.assertEqual(preview['route']['missing'],0)
                self.assertEqual(preview['route']['folderId'],app.folder_identity(target.stat()))

    def test_approved_missing_route_handles_concurrent_mkdir_and_rejects_replacement_link(self):
        album=self.lib/'Album'
        track=album/'Track'
        track.mkdir(parents=True)
        queue=app.Queue(self.lib)
        state=queue.action(dict(op='settings',rights=True,
                                tagRoutes=[dict(tag='track',folder='Album/Track')],routeVersion=queue.route_version))
        queue.action(dict(op='pause',paused=True))
        track.rmdir()
        first=dict(row('first'),editedTags=['track'])
        second=dict(row('second'),editedTags=['track'])
        preview=dict(op='previewRoutes',rows=[first,second],routeVersion=queue.route_version)
        for item,review in zip((first,second),queue.action(preview)['routes']):
            option=review['options'][0]
            self.assertEqual(option['missing'],1)
            item['route']=option['choice']
        self.assertFalse(track.exists())

        def submit(item):
            return queue.action(dict(preview,op='submit',rows=[item],approved=True,version=3,
                                     destination=str(self.lib),folderId=state['destination']['folderId']))

        mkdir=os.mkdir
        def contender(path,mode=0o777,*,dir_fd=None):
            if path=='Track' and dir_fd is not None:
                mkdir(path,mode,dir_fd=dir_fd)
            mkdir(path,mode,dir_fd=dir_fd)
        with patch.object(app.os,'mkdir',side_effect=contender):
            self.assertEqual(len(submit(first)['added']),1)
        self.assertEqual(len(submit(second)['added']),1)
        self.assertFalse(submit(first)['added'])
        self.assertEqual([job['location']['folderId'] for job in queue.waiting],[app.folder_identity(track.stat())]*2)

        outside=self.base/'Outside'
        outside.mkdir()
        track.rmdir()
        third=dict(row('third'),editedTags=['track'])
        third['route']=queue.action(dict(preview,rows=[third]))['routes'][0]['options'][0]['choice']
        track.symlink_to(outside)
        with self.assertRaisesRegex(app.Problem,'subfolder'):
            submit(third)
        self.assertFalse(list(outside.iterdir()))
        self.assertEqual([job['id'] for job in queue.waiting],['first','second'])

    def test_route_creation_permission_failure_preserves_queue_and_can_resume(self):
        self.lib.mkdir()
        target=self.lib/'Collection'/'Episodes'
        queue=app.Queue(self.lib,fetch=Mock(side_effect=AssertionError('Unexpected transfer')))
        state=queue.action(dict(op='settings',rights=True))
        queue.action(dict(op='pause',paused=True))
        queue.action(dict(op='submit',version=3,approved=True,rows=[row('existing')],destination=str(self.lib)))
        settings=dict(op='settings',routeVersion=state['routeVersion'],
                      tagRoutes=[dict(tag='collection',folder='Collection/Episodes')])
        mkdir=os.mkdir
        def deny_child(path,mode=0o777,*,dir_fd=None):
            if path=='Episodes' and dir_fd is not None:
                raise PermissionError(errno.EACCES,'fixture denial')
            mkdir(path,mode,dir_fd=dir_fd)
        with patch.object(app.os,'mkdir',side_effect=deny_child),self.assertRaises(app.Problem) as denied:
            queue.action(settings)
        for fragment in (str(target),'access denied',app.TAG_ROUTE_SETTING):
            self.assertIn(fragment,str(denied.exception))
        self.assertTrue(target.parent.is_dir())
        self.assertFalse(target.exists())
        self.assertEqual(queue.config['tagRoutes'],[])
        self.assertEqual(queue.route_version,state['routeVersion'])
        queue.action(settings)
        self.assertTrue(target.is_dir())
        self.assertEqual([job['id'] for job in queue.waiting],['existing'])

    def test_route_creation_checks_parent_after_approval_and_guards_mount_identity(self):
        parent=self.lib/'Parent'
        parent.mkdir(parents=True)
        target=parent/'Child'
        outside=self.base/'Outside'
        outside.mkdir()
        moved=self.lib/'Moved'
        queue=app.Queue(self.lib)
        deadline=app.time.monotonic()+10
        expected=app.inspect_route(target,deadline)
        def substitute():
            parent.rename(moved)
            parent.symlink_to(outside)
        with self.assertRaises((OSError,app.Problem)):
            app.create_route(expected,substitute,deadline)
        self.assertFalse((outside/'Child').exists())
        self.assertFalse((moved/'Child').exists())
        parent.unlink()
        moved.rename(parent)
        settings=dict(op='settings',routeVersion=queue.route_version,tagRoutes=[dict(tag='child',folder='Parent/Child')])
        with patch.object(app,'missing_route_mount',return_value=target),self.assertRaisesRegex(app.Problem,'not mounted'):
            queue.action(settings)
        self.assertFalse(target.exists())
        target.mkdir()
        inode=target.stat().st_ino
        mount_number=app.mount_number
        with patch.object(app,'mount_number',side_effect=lambda fd: (
                'fixture-mount' if os.fstat(fd).st_ino==inode else mount_number(fd))):
            with self.assertRaisesRegex(app.Problem,'crosses a mount'):
                queue.action(settings)
            settings['tagRoutes'][0]['folder']=str(target)
            queue.action(settings)

    def test_route_creation_rechecks_approval_after_blocking_parent_lookup(self):
        parent=self.lib/'Parent'
        parent.mkdir(parents=True)
        queue=app.Queue(self.lib)
        settings=dict(op='settings',routeVersion=queue.route_version,rights=True,
                      tagRoutes=[dict(tag='child',folder='Parent/Child')])
        open_chain=app.open_directory_chain
        def revised_scope(path,*args):
            fd=open_chain(path,*args)
            if path==parent:
                queue.action(dict(op='settings',metadata=False))
            return fd
        with patch.object(app,'open_directory_chain',side_effect=revised_scope):
            with self.assertRaisesRegex(app.Problem,'Settings changed in another tab'):
                queue.action(settings)
        self.assertFalse((parent/'Child').exists())
        self.assertFalse(queue.config['metadata'])
        self.assertEqual(queue.config['tagRoutes'],[])

    def test_tag_routing_shared_folder_batch(self):
        trips=self.lib/'Trips'
        trips.mkdir(parents=True)
        queue=app.Queue(self.lib)
        rules=[dict(tag='travel',folder='Trips'),dict(tag='alias',folder=str(trips))]
        status=queue.action(dict(op='settings',tagRoutes=rules,routeVersion=queue.route_version))
        rows=[dict(row(str(i)),editedTags=['travel']) for i in range(100)]
        rows[-1]['editedTags']=['travel','alias']
        preview=dict(op='previewRoutes',routeVersion=status['routeVersion'],rows=rows)
        with self.assertRaisesRegex(app.Problem,'permission'):
            queue.action(preview)
        queue.action(dict(op='settings',rights=True))
        queue.action(dict(op='pause',paused=True))
        with patch.object(app,'inspect_route',wraps=app.inspect_route) as probe:
            def route_probes():
                return [call.args[0] for call in probe.call_args_list]
            reviews=queue.action(preview)['routes']
            self.assertEqual(route_probes(),[trips])
            for item,review in zip(rows,reviews):
                item['route']=review['options'][0]['choice']
            reply=queue.action(dict(preview,op='submit',version=3,approved=True,
                                    destination=str(self.lib),folderId=status['destination']['folderId']))
            self.assertEqual(route_probes(),[trips,trips])
        self.assertEqual([job['destination'] for job in reply['jobs']],[str(trips)]*100)

    def test_tag_routing_choices_and_stale_approval(self):
        trips=self.lib/'Trips'
        cities=self.base/'Cities'
        trips.mkdir(parents=True)
        cities.mkdir()
        (self.lib/'alias').symlink_to(trips)
        queue=app.Queue(self.base/'other-default')
        rules=[dict(tag='travel',folder='Trips'),dict(tag='city',folder=str(cities)),
               dict(tag='alias',folder='alias')]
        status=queue.action(dict(op='settings',rights=True,folder=str(self.lib),
                                 tagRoutes=rules,routeVersion=queue.route_version))
        queue.action(dict(op='pause',paused=True))
        rows=[row(key) for key in ('a','b','c','d')]
        rows[0]['info']['tags']=['travel','alias']
        rows[1]['editedTags']=['travel','city']
        rows[2]['editedTags']=['travel','city']
        rows[3]['info']['tags']=['other']
        version=status['routeVersion']
        reviews=queue.action(dict(op='previewRoutes',routeVersion=version,rows=rows))['routes']
        self.assertEqual([[option['path'] for option in review['options']] for review in reviews],
                         [[str(trips)],[str(trips),str(cities)],[str(trips),str(cities)],[str(self.lib)]])
        submit=dict(op='submit',version=3,approved=True,rows=rows,routeVersion=version,
                    destination=str(self.lib),folderId=status['destination']['folderId'])
        for item,review,index in zip(rows,reviews,[0,1,0,0]):
            item['route']=review['options'][index]['choice']
        for index,change in [(1,dict(route=None)),(2,dict(route=rows[1]['route'])),
                             (1,dict(route=str(cities))),(2,dict(editedTags=['travel','city','new'])),
                             (0,dict(info=dict(rows[0]['info'],tags=['travel'])))]:
            changed=rows.copy()
            changed[index]=dict(rows[index],**change)
            with self.subTest(index=index,change=change),self.assertRaisesRegex(app.Problem,'destination'):
                queue.action(dict(submit,rows=changed))
            self.assertFalse(queue.waiting)
        queue.action(dict(op='settings',tagRoutes=rules[:-1],routeVersion=version))
        queue.action(dict(op='settings',tagRoutes=rules,routeVersion=queue.route_version))
        with self.assertRaisesRegex(app.Problem,'routes changed'):
            queue.action(submit)
        self.assertFalse(queue.waiting)
        submit['routeVersion']=queue.route_version
        with self.assertRaisesRegex(app.Problem,'destination'):
            queue.action(submit)
        reviews=queue.action(dict(op='previewRoutes',routeVersion=queue.route_version,rows=rows))['routes']
        for item,review,index in zip(rows,reviews,[0,1,0,0]):
            item['route']=review['options'][index]['choice']
        reply=queue.action(submit)
        self.assertEqual([job['destination'] for job in reply['jobs']],list(map(str,[trips,cities,trips,self.lib])))
        self.assertFalse(queue.action(submit)['added'])

    def test_tag_routing_identity_waiting_and_restart(self):
        trips=self.lib/'Trips'
        trips.mkdir(parents=True)
        cities=self.base/'Cities'
        cities.mkdir()
        prefs=self.base/'settings.json'
        prefs.write_text(json.dumps(dict(minimum=720,parallel=2,kib=0,metadata=True)))
        queue=app.Queue(self.lib,prefs=prefs)
        rules=[dict(tag='travel',folder='Trips'),dict(tag='city',folder=str(cities))]
        status=queue.action(dict(op='settings',rights=True,tagRoutes=rules,routeVersion=queue.route_version))
        queue.action(dict(op='pause',paused=True))
        item=dict(row(),editedTags=['travel'])
        submit=dict(op='submit',approved=True,version=3,rows=[item],destination=str(self.lib),
                    folderId=status['destination']['folderId'],routeVersion=status['routeVersion'])
        preview=dict(op='previewRoutes',rows=[item],routeVersion=status['routeVersion'])
        item['route']=queue.action(preview)['routes'][0]['options'][0]['choice']
        trips.rename(self.lib/'original')
        trips.mkdir()
        with self.assertRaisesRegex(app.Problem,'destination'):
            queue.action(submit)
        self.assertFalse(queue.waiting)
        item['route']=queue.action(preview)['routes'][0]['options'][0]['choice']
        queue.action(submit)
        job=queue.waiting[0]
        queue.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode='replace',tags=['city'])))
        self.assertEqual(job['info']['tags'],['city'])
        queue.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode='remove',tags=['city'])))
        self.assertEqual(job['info']['tags'],[])
        self.assertEqual(job['location']['path'],str(trips))
        self.assertEqual(app.Queue(self.lib,prefs=prefs).pending_tags,{'a':[]})
        queue.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode='reset',tags=[])))
        self.assertEqual(job['info']['tags'],['travel'])
        self.assertEqual(job['location']['path'],str(trips))
        # Keep the original restart case with a tag pointing at a different folder.
        queue.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode='replace',tags=['city'])))
        trips.rename(self.lib/'approved')
        trips.mkdir()
        stage=self.base/'video'
        stage.write_bytes(b'fixture')
        with self.assertRaisesRegex(app.Problem,'folder changed'):
            queue.publish(job,stage,dict(height=720))
        self.assertFalse(list(trips.iterdir()))
        self.assertNotIn(str(trips),queue.session_path.read_text())
        restored=app.Queue(self.lib,prefs=prefs)
        self.assertFalse(restored.waiting)
        self.assertEqual(restored.pending_tags,{'a':['city']})
        with self.assertRaisesRegex(app.Problem,'routes changed'):
            restored.action(submit)
        item['editedTags']=restored.pending_tags['a']
        preview['routeVersion']=submit['routeVersion']=restored.route_version
        with self.assertRaisesRegex(app.Problem,'destination'):
            restored.action(submit)
        item['route']=restored.action(preview)['routes'][0]['options'][0]['choice']
        self.assertEqual(restored.action(submit)['jobs'][0]['destination'],str(cities))

    def test_tag_editing_policy_and_validation(self):
        q=app.Queue(self.lib)
        def preview(detected, mode, user):
            return q.action(dict(op='previewTags',tags=[detected],edit=dict(mode=mode,tags=user)))['tags'][0]

        detected=['travel','trip=old','Travel','Travel','Trip=Old']
        user=['  city  ','travel','trip = first','trip = new=more','City','']
        merged=['travel','Travel','city','City','trip=new=more','Trip=Old']
        self.assertEqual(preview(detected,'merge',user),merged)
        self.assertEqual(preview(merged,'merge',user),merged)
        self.assertEqual(preview(detected,'merge',[]),['travel','Travel','trip=old','Trip=Old'])
        self.assertEqual(preview(detected,'replace',user),['city','travel','City','trip=new=more'])
        self.assertEqual(preview(detected,'replace',[]),[])
        self.assertEqual(preview(['mood=warm','mood=cool'],'merge',[]),['mood=cool'])
        self.assertEqual(preview(['https://example.org/media?token=secret','travel'],'merge',[]),['travel'])
        for bad in (None,'tag',[None],['x']*101,['x'*101],['x\0y'],['key='],['=value'],
                    ['https://example.org/media?token=secret'],['token=secret']):
            with self.subTest(bad=bad):
                with self.assertRaises(app.Problem):
                    preview(detected,'merge',bad)
        with self.assertRaisesRegex(app.Problem,'Effective tags'):
            preview([str(i) for i in range(100)],'merge',['extra'])
        with self.assertRaisesRegex(app.Problem,'mode of merge or replace'):
            preview(detected,'append',[])
        with self.assertRaisesRegex(app.Problem,'Detected tags'):
            preview([{}],'merge',[])
        # Legacy submission keeps its existing order and duplicates.
        legacy=row()
        legacy['info']['tags']=detected
        self.assertEqual(app.validate(legacy,q.config)['info']['tags'],detected)
        for bad in (None,'travel',['trip=old','trip=new'],['https://example.org/media']):
            with self.subTest(effective=bad),self.assertRaises(app.Problem):
                app.validate(dict(legacy,editedTags=bad),q.config,reviewed=True)

    def test_waiting_tag_remove_and_reset_keep_each_tickets_original_tags(self):
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,prefs=prefs)
        q.action(dict(op='settings',rights=True))
        status=q.action(dict(op='pause',paused=True))
        first,second,other=map(row,('one','two','other'))
        first['info']['tags']=['travel','Travel','trip=older','trip=new']
        second['editedTags']=['travel','trip=old']
        other['info']['tags']=['travel']
        q.action(dict(op='submit',approved=True,version=3,rows=[first,second,other],
                      destination=status['destination']['path']))
        one,two,untouched=q.waiting
        before=q.session_path.read_bytes()
        def edit(mode,tags,tickets=None):
            return q.action(dict(op='editWaitingTags',tickets=tickets or [one['ticket'],two['ticket']],
                                 edit=dict(mode=mode,tags=tags)))
        remove=['travel','trip=old']
        self.assertEqual(edit('remove',remove)['note'],'Removed 3 tags from 2 waiting jobs')
        self.assertEqual(one['info']['tags'],['Travel','trip=new'])
        self.assertEqual(two['editedTags'],[])
        self.assertEqual(untouched['info']['tags'],['travel'])
        self.assertNotIn('editedTags',untouched)
        removed=q.session_path.read_bytes()
        self.assertEqual(edit('remove',remove)['note'],'Removed 0 tags from 0 waiting jobs')
        self.assertEqual(q.session_path.read_bytes(),removed)
        self.assertEqual(app.Queue(self.lib,prefs=prefs).pending_tags,{'one':['Travel','trip=new'],'two':[]})
        with self.assertRaisesRegex(app.Problem,'still waiting'):
            edit('remove',['Travel'],[one['ticket'],'f'*16])
        with self.assertRaisesRegex(app.Problem,'reset'):
            edit('reset',['unexpected'])
        with patch.object(app,'save_json',side_effect=OSError):
            with self.assertRaisesRegex(app.Problem,'Could not save'):
                edit('reset',[])
        self.assertEqual(q.session_path.read_bytes(),removed)
        self.assertEqual(one['info']['tags'],['Travel','trip=new'])
        edit('merge',['new tag'])
        edit('reset',[])
        self.assertEqual(one['info']['tags'],first['info']['tags'])
        self.assertNotIn('editedTags',one)
        self.assertEqual(two['editedTags'],second['editedTags'])
        self.assertEqual(q.session_path.read_bytes(),before)
        edit('reset',[])
        self.assertEqual(q.session_path.read_bytes(),before)
        edit('remove',['absent'],[untouched['ticket']])
        self.assertNotIn('editedTags',untouched)

    def test_waiting_tag_absent_and_explicit_empty(self):
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,prefs=prefs)
        q.action(dict(op='settings',rights=True))
        status=q.action(dict(op='pause',paused=True))
        q.action(dict(op='submit',approved=True,version=3,rows=[row()],destination=status['destination']['path']))
        job,=q.waiting
        def edit(mode,tags):
            return q.action(dict(op='editWaitingTags',tickets=[job['ticket']],edit=dict(mode=mode,tags=tags)))
        self.assertNotIn('tags',job['info'])
        for mode in ('remove','merge','reset'):
            self.assertFalse(edit(mode,[])['jobs'][0]['canResetTags'])
        self.assertTrue(edit('replace',[])['jobs'][0]['canResetTags'])
        self.assertEqual(app.Queue(self.lib,prefs=prefs).pending_tags,{'a':[]})
        self.assertEqual(edit('replace',[])['note'],'Tags saved for 0 waiting jobs')
        edit('merge',['one'])
        job['info']['title']='Updated'
        with patch.object(app,'save_json',side_effect=OSError):
            with self.assertRaisesRegex(app.Problem,'Could not save'):
                edit('remove',['one'])
        self.assertEqual(job['editedTags'],['one'])
        self.assertFalse(edit('reset',[])['jobs'][0]['canResetTags'])
        self.assertEqual(job['info']['title'],'Updated')
        self.assertNotIn('tags',job['info'])
        self.assertNotIn('editedTags',job)
        self.assertEqual(app.Queue(self.lib,prefs=prefs).pending_tags,{})

    def test_tag_editing_waiting_lock_checkpoint_and_recovery(self):
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,prefs=prefs)
        q.action(dict(op='settings',rights=True))
        q.action(dict(op='pause',paused=True))
        loc=q.action(dict(op='status'))['destination']
        items=[]
        for key in ('one','two','three'):
            item=row(key)
            item['info']['tags']=['travel','trip=old']
            items.append(item)
        items[1]['editedTags']=[]
        q.action(dict(op='submit',approved=True,version=3,rows=items,destination=loc['path']))
        one,two,three=q.waiting
        edit=dict(op='editWaitingTags',tickets=[one['ticket']],edit=dict(mode='merge',tags=['city','trip=new']))
        q.action(edit)
        checkpoint=q.session_path.read_bytes()
        q.action(edit)
        self.assertEqual(q.session_path.read_bytes(),checkpoint)
        self.assertEqual(one['info']['tags'],['travel','city','trip=new'])
        self.assertEqual(two['info']['tags'],[])
        self.assertEqual(three['info']['tags'],['travel','trip=old'])
        self.assertNotIn(b'secret=abc',checkpoint)
        self.assertEqual(set(json.loads(checkpoint)['choices'][0]),{'id','height','title','lastSave','editedTags','fixedQuality'})
        with patch.object(app,'save_json',side_effect=OSError):
            with self.assertRaisesRegex(app.Problem,'Could not save tag edits'):
                q.action(dict(edit,edit=dict(mode='replace',tags=['changed'])))
        self.assertEqual(one['info']['tags'],['travel','city','trip=new'])
        self.assertEqual(q.session_path.read_bytes(),checkpoint)

        # Hold the lock until a worker attempting the edit reaches it, then move
        # one selected attempt into active before the edit can inspect the queue.
        entering=threading.Event()
        errors=[]
        guard=q.guard
        class ObservedGuard:
            def __enter__(self):
                entering.set()
                guard.acquire()
            def __exit__(self,*args):
                guard.release()
        def apply_edit():
            try:
                q.action(dict(edit,tickets=[one['ticket'],three['ticket']],
                              edit=dict(mode='replace',tags=['wrong'])))
            except app.Problem as exc:
                errors.append(str(exc))

        with patch.object(q,'guard',ObservedGuard()),guard:
            worker=threading.Thread(target=apply_edit)
            worker.start()
            self.assertTrue(entering.wait(5))
            with patch.object(threading.Thread,'start'):
                q.start_job(three)
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors,['Selection changed. Select only jobs that are still waiting'])
        self.assertEqual(one['info']['tags'],['travel','city','trip=new'])
        self.assertEqual(three['info']['tags'],['travel','trip=old'])

        recovered=app.Queue(self.lib,prefs=prefs)
        self.assertTrue(recovered.paused)
        reply=recovered.action(dict(op='status'))
        self.assertEqual(reply['pending'],[dict(id=k,height=720) for k in ('one','two','three')])
        self.assertEqual(reply['pendingTags'],{'one':['travel','city','trip=new'],'two':[]})
        recovered.checkpoint()
        again=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(again.pending_tags,reply['pendingTags'])
        data=json.loads(q.session_path.read_bytes())
        data['choices'][0]['editedTags']=['token=secret']
        app.save_json(q.session_path,data)
        rejected=app.Queue(self.lib,prefs=prefs)
        self.assertFalse(rejected.session_error)
        self.assertEqual(set(rejected.pending),{'one','two','three'})
        self.assertEqual(rejected.pending_tags,{'two':[]})
        rows=list(rejected.attention_rows())
        self.assertEqual([r['id'] for r in rows],['one','two','three'])
        self.assertNotIn('token=secret',json.dumps(rows))
        rejected.checkpoint()
        self.assertNotIn('token=secret',q.session_path.read_text())

    def test_tag_editing_original_page_requires_reviewed_tags(self):
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,prefs=prefs)
        q.action(dict(op='settings',rights=True))
        q.action(dict(op='pause',paused=True))
        page='https://clips.example.org/review'
        digest=hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
        item=row('web'+digest)
        item['info'].update(sourceId='src'+digest,sourcePage=page,tags=['detected'])
        loc=q.action(dict(op='status'))['destination']
        submit=dict(op='submit',version=3,approved=True,destination=loc['path'])
        q.action(dict(submit,rows=[dict(item,editedTags=['saved'])]))
        recovered=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(recovered.pending_sources[item['info']['id']]['sourcePage'],page)
        with self.assertRaisesRegex(app.Problem,'Review saved tags on the original page'):
            recovered.action(dict(submit,rows=[item]))
        self.assertFalse(recovered.waiting)
        self.assertEqual(recovered.pending_tags,{item['info']['id']:['saved']})
        recovered.action(dict(submit,rows=[dict(item,editedTags=[])]))
        self.assertEqual(recovered.waiting[0]['info']['tags'],[])
        self.assertEqual(recovered.pending_tags,{})

    def test_troubleshooting_is_separate_and_bounded(self):
        path=self.base/'TubePocket-debug.log'
        q=app.Queue(self.lib,clock=lambda:100,debug_path=path)
        self.assertTrue(q.action(dict(op='status'))['troubleshooting'])
        q.action(dict(op='settings',diagnostics=True))
        q.action(dict(op='pause',paused=True))
        q.action(batch('a',diagnostics=True))
        self.assertTrue(q.events)
        self.assertFalse(path.exists())
        event=dict(op='troubleshoot',approved=True,event='check_source',result='failed',
                   sources=2,source=2,decoded=720,direct=480,height=None,playback=True,
                   reason='unsupported_tag',tag='EXT-X-BYTERANGE',line=4)
        for change in [dict(approved=1),dict(approved=False),dict(tag='EXT-X-PERSONAL'),
                       dict(stage='private'),dict(segment=0),dict(segment=10001),dict(segmentsDone=-1),
                       dict(sentOrigin='private'),dict(playlistQuery=1),dict(otherHost='private'),
                       dict(retried410=1),dict(redirects=4),dict(redirectHostChanged='private'),
                       dict(measuredWidth=0),dict(timingRetry='private'),
                       dict(hasQuery=1),dict(ticket='private'),dict(measuredHeight=-1),dict(codec='private'),
                       dict(deltaMs=1.5),dict(hlsParallel=11),dict(attempt=0),
                       dict(attribute='X-PERSONAL'),dict(preload=1),dict(shareOrigin='https://example.org'),
                       dict(session='private'),dict(step=0),dict(variant=65),dict(retries412=4),
                       dict(elapsedMs=-1),dict(trigger='private'),dict(autoHls=1),dict(retryHls='true'),
                       dict(selected=0),dict(override='private'),dict(retryOrigin='https://example.org'),
                       dict(url='secret'),dict(reason='secret'),dict(encoding='secret'),
                       dict(event=[]),dict(decoded=True),dict(height=0),dict(line=-1),
                       dict(outcome='secret'),dict(reviewed=251),dict(total=-1),dict(streamOnly=True),
                       dict(multiple=-1),dict(noFile=251),dict(reused=251),dict(skipped=-1),dict(missingPages=251),
                       dict(heights=[720,'secret']),dict(playback=1),dict(result='secret')]:
            with self.assertRaises(app.Problem):
                q.action(dict(event,**change))
        self.assertFalse(path.exists())
        q.action(event)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        record=json.loads(path.read_text())
        self.assertEqual(record,dict(log='TubePocket',version=app.VERSION,timeUTC='1970-01-01T00:01:40+00:00',
                                    **{k:v for k,v in event.items() if k not in ('op','approved')}))
        with patch.object(app,'MAX_LOG_BYTES',len(path.read_bytes())*2):
            q.action(dict(event,source=1))
        self.assertEqual([json.loads(line)['source'] for line in path.read_text().splitlines()],[2,1])
        saved=path.read_bytes()
        with patch.object(app,'MAX_LOG_BYTES',len(saved)):
            with self.assertRaisesRegex(app.Problem,'full'):
                q.action(event)
        self.assertEqual(path.read_bytes(),saved)
        with self.assertRaises(app.Problem):
            q.action(dict(op='clearTroubleshooting'))
        self.assertEqual(path.read_bytes(),saved)
        for _ in range(2):
            q.action(dict(op='clearTroubleshooting',approved=True))
            self.assertFalse(path.exists())
        self.assertFalse(app.Queue(self.lib).action(dict(op='status'))['troubleshooting'])

    def test_troubleshooting_only_allows_bounded_source_and_tab_decisions(self):
        choice=dict(row=1,via='Link',height=720,codec='av1',selected=True)
        data=dict(event='submit_direct',directChoices=[choice],directRows=1,directFiles=3,
                  activePlayers=1,players=3,playbackSources=0,tabLink='linked')
        self.assertEqual(json.loads(app.log_entry(data,0))['directChoices'],[choice])
        for change in (dict(via='example.org'),dict(codec='video.mp4'),dict(url='example.org'),
                       dict(height=True),dict(row=0),dict(selected=1)):
            with self.assertRaises(app.Problem):
                app.log_entry(dict(data,directChoices=[dict(choice,**change)]),0)
        for change in (dict(tabLink='private'),dict(directChoices=[choice]*17),
                       dict(directRows=251),dict(activePlayers=True),dict(playbackSources=17)):
            with self.assertRaises(app.Problem):
                app.log_entry(dict(data,**change),0)

    def test_troubleshooting_preserves_other_files(self):
        target=self.base/'keep'
        original='{"log":"TubePocket","other":true}\n'
        target.write_text(original)
        target.chmod(0o600)
        path=self.base/'TubePocket-debug.log'
        q=app.Queue(self.lib,debug_path=path)
        for kind in ('symlink','hardlink','unrelated','empty','readable'):
            if kind=='symlink':
                path.symlink_to(target)
            elif kind=='hardlink':
                path.hardlink_to(target)
            elif kind in ('unrelated','empty'):
                path.write_text('another application' if kind=='unrelated' else '')
                path.chmod(0o600)
            else:
                q.action(dict(op='troubleshoot',event='start',approved=True))
                path.chmod(0o644)
            saved=path.read_bytes()
            for op in ('troubleshoot','clearTroubleshooting'):
                with self.assertRaises(app.Problem):
                    q.action(dict(op=op,event='start',approved=True))
                self.assertEqual(path.read_bytes(),saved)
                self.assertEqual(target.read_text(),original)
            path.unlink()

    def test_limits(self):
        for field,value in [('minimum',0),('parallel',7),('kib',-1),('kib',None),('kib',True)]:
            with self.assertRaisesRegex(app.Problem,field):
                app.settings(batch(**{field:value}))
        self.assertEqual(app.settings(batch())['kib'],0)

    def test_approval(self):
        q=app.Queue(self.lib,Mock())
        with self.assertRaises(app.Problem):
            q.action(batch('x',approved=False))
        with self.assertRaises(app.Problem):
            q.action(batch(rows=[row(),row('x',480)]))
        q.fetch.assert_not_called()

    def test_individual_override(self):
        q=app.Queue(self.lib,Mock(),prefs=self.base/'settings.json')
        q.action(dict(op='settings',rights=True))
        q.action(dict(op='pause',paused=True))
        item=row('low',360)
        submit=dict(op='submit',version=3,approved=True,rows=[item],destination=str(self.lib))
        for value in [None,1,'true',False]:
            with self.assertRaises(app.Problem):
                q.action(dict(submit,rows=[dict(item,override=value)]))
        item['override']=True
        with self.assertRaises(app.Problem):
            q.action(dict(submit,version=2))
        for bad in [0,False,8641,-1]:
            with self.assertRaises(app.Problem):
                q.action(dict(submit,rows=[dict(row('bad',bad),override=True)]))
        q.action(dict(submit,rows=[item,dict(row('unknown',None),override=True),row('normal')]))
        self.assertEqual([j['minimum'] for j in q.waiting],[360,1,720])
        self.assertEqual(q.config['minimum'],720)
        q.replace_pending({j['id']:j['height'] for j in q.waiting})
        self.assertEqual(app.Queue(self.lib,prefs=q.prefs).pending,{'low':360,'unknown':None,'normal':720})
        q.fetch.assert_not_called()

    def test_host_scope(self):
        for host in ['localhost',f'{HOSTS["sb"]}.other',f'{HOSTS["sb_cdn"]}@127.0.0.1',f'evil-{HOSTS["sb_cdn"]}',f'{HOSTS["sb_cdn"]}:90']:
            with self.assertRaises(app.Problem):
                app.media_url('https://'+host+'/video.mp4')
        self.assertEqual(app.media_url(row()['best']['url']).hostname,f'media.{HOSTS["sb_cdn"]}')

    def test_reviewed_public_files(self):
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        url='https://cdn.example.org/video.mp4?token=synthetic'
        item=row('web'+'a'*61)
        item['best']['url']=url
        submit=dict(op='submit',version=3,approved=True,rows=[item],destination=str(self.lib))
        with self.assertRaisesRegex(app.Problem,'permission'):
            q.action(submit)
        q.action(dict(op='settings',rights=True))
        for value in ['http://cdn.example.org/x.mp4','https://localhost/x','https://127.0.0.1/x',
                      'https://user@cdn.example.org/x','https://cdn.example.org:444/x','https://[::1]/x',
                      'https://media.local/x','https://cdn.example.org/a.m3u8?x','https://cdn.example.org/a.MPD']:
            item['best']['url']=value
            with self.subTest(value=value),self.assertRaises(app.Problem):
                q.action(submit)
        item['best']['url']=url
        with self.assertRaisesRegex(app.Problem,'approval'):
            q.action(dict(submit,approved=False))
        for _ in range(2):
            q.action(submit)
        self.assertEqual([j['url'] for j in q.waiting],[url])
        q.fetch.assert_not_called()

    def test_direct_connection_rejects_nonpublic_answers(self):
        client=app.DirectConnection('cdn.example.org',timeout=30)
        public=(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443))
        for address in ['0.0.0.0','127.0.0.1','169.254.169.254','192.168.1.2','10.0.0.2',
                        '172.16.0.1','100.64.0.1','224.0.0.1','::1','::ffff:127.0.0.1',
                        'fd00::123','fe80::1','2002:7f00:1::','ff02::1']:
            bad=(socket.AF_INET6 if ':' in address else socket.AF_INET,socket.SOCK_STREAM,6,'',(address,443))
            with self.subTest(address=address),patch.object(socket,'getaddrinfo',return_value=[public,bad]), \
                 patch.object(socket,'socket') as connect,patch.object(client.tls,'wrap_socket'):
                with self.assertRaisesRegex(app.Problem,'public addresses'):
                    client.connect()
                connect.assert_not_called()

    def test_direct_connection_pins_address_and_tls_name(self):
        addr=('8.8.8.8',443)
        answers=[(socket.AF_INET,socket.SOCK_STREAM,6,'',addr)]
        with patch.object(socket,'getaddrinfo',return_value=answers) as resolve, \
             patch.object(socket,'socket') as raw,patch.object(app.ssl,'create_default_context') as tls:
            tls.return_value.minimum_version=app.ssl.TLSVersion.MINIMUM_SUPPORTED
            client=app.DirectConnection('cdn.example.org',timeout=30)
            client.connect()
            resolve.assert_called_once_with('cdn.example.org',443,type=socket.SOCK_STREAM)
            raw.return_value.connect.assert_called_once_with(addr)
            self.assertEqual(tls.return_value.minimum_version,app.ssl.TLSVersion.TLSv1_2)
            tls.return_value.wrap_socket.assert_called_once_with(raw.return_value,server_hostname='cdn.example.org')
            self.assertIs(client.sock,tls.return_value.wrap_socket.return_value)

    def test_direct_connection_retains_tls_verification(self):
        addr=(socket.AF_INET,socket.SOCK_STREAM,6,'',('8.8.8.8',443))
        with patch.object(socket,'getaddrinfo',return_value=[addr]),patch.object(socket,'socket'), \
             patch.object(app.ssl.SSLContext,'wrap_socket',autospec=True) as wrap:
            app.DirectConnection('cdn.example.org',timeout=30).connect()
            context=wrap.call_args.args[0]
            self.assertGreaterEqual(context.minimum_version,app.ssl.TLSVersion.TLSv1_2)
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode,app.ssl.CERT_REQUIRED)

    def test_direct_connection_keeps_stricter_tls_policy(self):
        with patch.object(app.ssl,'create_default_context') as tls:
            tls.return_value.minimum_version=app.ssl.TLSVersion.TLSv1_3
            client=app.DirectConnection('cdn.example.org',timeout=30)
            self.assertEqual(client.tls.minimum_version,app.ssl.TLSVersion.TLSv1_3)

    def test_direct_410_reports_stage_without_request_details(self):
        q=app.Queue(self.lib)
        q.action(dict(op='pause',paused=True))
        q.action(batch('a'))
        job=q.waiting.popleft()
        q.active['a']=job
        with patch.object(app,'DirectConnection') as ctor:
            client=ctor.return_value
            client.getresponse.return_value.status=410
            q.run(job)
            self.assertEqual(client.request.call_count,1)
            self.assertEqual(set(client.request.call_args.kwargs['headers']),{'User-Agent','Accept-Encoding'})
        row,=q.action(dict(op='status'))['jobs']
        self.assertIn('HTTP 410',row['state'])
        self.assertIn('gone',row['state'])
        self.assertEqual(row['directFailure'],dict(status=410,stage='direct_file',reason='http_error'))
        log=app.log_entry(dict(event='transfer_direct',result='failed',**row['directFailure']),0)
        self.assertNotIn('secret',log.decode()+json.dumps(row))
        self.assertFalse(q.receipts or q.records or self.lib.exists())

    def test_direct_transfer_and_history(self):
        identity='web'+'b'*61
        item=row(identity)
        item['info']['site']='page.example.org'
        item['best']['url']='https://cdn.example.org/movie.mp4?token=synthetic'
        job=app.validate(item,app.settings(batch()),reviewed=True)
        with patch.object(app,'DirectConnection') as connection:
            response=connection.return_value.getresponse.return_value
            response.status=302
            response.headers.get_all.return_value=[]
            with self.assertRaisesRegex(app.Problem,'302.*redirect'):
                app.transfer(job,self.base/'out',app.Pacer())
            connection.assert_called_once_with('cdn.example.org',timeout=30)
            request=connection.return_value.request
            self.assertEqual(request.call_count,1)
            self.assertEqual(request.call_args.args,('GET','/movie.mp4?token=synthetic'))
            self.assertEqual(set(request.call_args.kwargs['headers']),{'User-Agent','Accept-Encoding'})
        path=self.base/'history.json'
        app.save_history(path,{identity:[123.],'old':[124.]})
        self.assertEqual(json.loads(path.read_text())[identity],{'saved':[123.]})
        q=app.Queue(self.lib,Mock(),self.base/'limits.json')
        self.assertEqual(q.records,{identity:[123.],'old':[124.]})

    @staticmethod
    def direct_response(status,locations=(),data=b'',**headers):
        reply=Mock(status=status)
        reply.headers.get_all.return_value=list(locations)
        reply.headers.get_content_type.return_value='video/mp4'
        reply.getheader.side_effect={'Content-Length':str(len(data)),**headers}.get
        reply.read.side_effect=[data]
        return reply

    def test_direct_redirect_chain(self):
        clip(self.base/'sample.mp4')
        payload=(self.base/'sample.mp4').read_bytes()
        q=app.Queue(self.lib)
        q.action(dict(op='settings',rights=True,embeddingMode='off'))
        q.action(dict(op='pause',paused=True))
        q.action(batch('a',version=3,destination=str(self.lib),rights=True))
        job=q.waiting.popleft()
        q.active[job['id']]=job
        replies=[self.direct_response(302,['https://files.example.org/one//a?private=1&name=A B%20C+D']),
                 self.direct_response(307,['b?new=2']),self.direct_response(303,['/file.mp4']),
                 self.direct_response(200,data=payload)]
        with patch.object(app,'DirectConnection') as connect:
            client=connect.return_value
            client.getresponse.side_effect=replies
            q.run(job)
            self.assertIn('filename',job,job['state'])
            self.assertEqual([c.args[0] for c in connect.call_args_list],
                             [f'media.{HOSTS["sb_cdn"]}']+['files.example.org']*3)
            self.assertEqual(client.close.call_count,4)
            self.assertEqual([c.args[1] for c in client.request.call_args_list],
                             ['/v.mp4?secret=abc','/one//a?private=1&name=A%20B%20C+D','/one//b?new=2','/file.mp4'])
            for call in client.request.call_args_list:
                self.assertEqual(set(call.kwargs['headers']),{'User-Agent','Accept-Encoding'})
            for r in replies[:-1]:
                r.read.assert_not_called()
                r.close.assert_called_once()
        self.assertEqual((self.lib/job['filename']).read_bytes(),payload)
        saved,=q.history
        self.assertEqual(saved['redirects'],3)
        self.assertTrue(saved['redirectHostChanged'])
        self.assertNotIn('private=1',json.dumps(saved))
        self.assertNotIn('files.example.org',json.dumps(saved))

    def test_blocked_redirects_never_contact_target(self):
        path=self.base/'stage'
        for targets in ([],['/first','/second'],[''],['http://public.example.org/'],
                        ['//127.0.0.1/video'],['https://user@host.example.org/'],['//host.local/a'],
                        ['https://host.example.org:444/video'],['/list.m3u8'],['/live.mpd'],
                        ['///host.example.org/'],['/v.mp4?secret=abc'],['/test\r\nCookie: private'],
                        ['https://bad host.example.org/a'],['/tab\tname.mp4']):
            with self.subTest(targets=targets),patch.object(app,'DirectConnection') as connect:
                job=app.validate(row(),app.settings(batch()),reviewed=True)
                connect.return_value.getresponse.return_value=self.direct_response(302,targets)
                with self.assertRaisesRegex(app.Problem,'302.*redirect') as caught:
                    app.transfer(job,path,app.Pacer())
                self.assertNotIn('secret',str(caught.exception))
                self.assertEqual(connect.call_count,1)
                connect.return_value.close.assert_called_once()
        for reviewed,status,count in [(True,301,4),(True,308,4),(True,304,1),(False,302,1)]:
            with self.subTest(status=status),patch.object(app,'DirectConnection') as connect:
                job=app.validate(row(),app.settings(batch()),reviewed=reviewed)
                connect.return_value.getresponse.side_effect=[self.direct_response(status,['/'+str(i)]) for i in range(5)]
                with self.assertRaises(app.Problem):
                    app.transfer(job,path,app.Pacer())
                self.assertEqual(connect.call_count,count)
        self.assertFalse(path.exists())

    def test_redirect_preserves_connection_and_denial_checks(self):
        source=Mock()
        source.getresponse.return_value=self.direct_response(302,['//second.example.net/video'])
        path=self.base/'stage'
        addresses=[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in ('8.8.8.8','127.0.0.1')]
        second=app.DirectConnection('second.example.net',timeout=30)
        with patch.object(app,'DirectConnection',side_effect=[source,second]), \
             patch.object(socket,'getaddrinfo',return_value=addresses),patch.object(socket,'socket') as raw:
            with self.assertRaisesRegex(app.Problem,'public addresses'):
                app.transfer(app.validate(row(),app.settings(batch()),reviewed=True),path,app.Pacer())
            raw.assert_not_called()
        for status in (401,403,429):
            with self.subTest(status=status),patch.object(app,'DirectConnection') as connect:
                client=connect.return_value
                client.getresponse.side_effect=[source.getresponse.return_value,self.direct_response(status,['/again'])]
                with self.assertRaises(app.Denied):
                    app.transfer(app.validate(row(),app.settings(batch()),reviewed=True),path,app.Pacer())
                self.assertEqual(client.request.call_count,2)
        job=app.validate(row(),app.settings(batch()),reviewed=True)
        def cancel():
            job['cancel'].set()
            return source.getresponse.return_value
        with patch.object(app,'DirectConnection') as connect:
            connect.return_value.getresponse.side_effect=cancel
            with self.assertRaisesRegex(app.Problem,'Cancelled'):
                app.transfer(job,path,app.Pacer())
            self.assertEqual(connect.call_count,1)
        self.assertFalse(path.exists())

    def test_redirect_range_requires_exact_resource(self):
        first='https://cdn.example.org/file.mp4?sig=old'
        for same in (True,False):
            q=app.Queue(self.lib)
            q.action(dict(op='settings',rights=True))
            q.action(dict(op='pause',paused=True))
            q.action(batch('a',version=3,destination=str(self.lib),rights=True))
            with self.subTest(same=same),patch.object(app,'DirectConnection') as connect:
                client=connect.return_value
                partial=self.direct_response(200,data=b'abcdefgh',ETag='"private"')
                partial.read.side_effect=[b'abc',TimeoutError()]
                target=first if same else first.replace('old','new')
                final=(self.direct_response(206,data=b'defgh',ETag='"private"',**{'Content-Range':'bytes 3-7/8'})
                       if same else self.direct_response(200,data=b'ABCDEFGH',ETag='"private"'))
                client.getresponse.side_effect=[self.direct_response(302,[first]),partial,
                                                self.direct_response(302,[target]),final]
                job=q.waiting.popleft()
                q.active['a']=job
                q.run(job)
                self.assertIn('partial',job)
                q.action(dict(op='retry',version=3,id='a',ticket=job['ticket']))
                retry=q.waiting.popleft()
                path=Path(retry['partial'].name)/'video'
                app.transfer(retry,path,app.Pacer())
                self.assertEqual(path.read_bytes(),b'abcdefgh' if same else b'ABCDEFGH')
                self.assertEqual([c.kwargs['headers'].get('If-Range') for c in client.request.call_args_list],
                                 [None,None,None,'"private"' if same else None])
                self.assertEqual(['Range' in c.kwargs['headers'] for c in client.request.call_args_list],
                                 [False,False,False,same])
                q.discard_partial(retry)

    def test_reviewed_video_verified_and_saved_once(self):
        clip(self.base/'fixture.mp4')
        data=(self.base/'fixture.mp4').read_bytes()
        finished=threading.Event()
        q=app.Queue(self.lib,prefs=self.base/'limits.json')
        finish=q.finish
        def signal(job,state):
            finish(job,state)
            finished.set()
        q.finish=signal
        q.action(dict(op='settings',rights=True,embeddingMode='off'))
        item=row('web'+'d'*61)
        item['info'].update(site='page.example.org',author='Test author')
        item['best']['url']='https://media.example.net/720.mp4?token=synthetic'
        submit=dict(op='submit',version=3,approved=True,destination=str(self.lib),rows=[item])
        with patch.object(app,'DirectConnection') as connection:
            response=connection.return_value.getresponse.return_value
            response.status=200
            response.headers.get_content_type.return_value='video/mp4'
            response.getheader.side_effect={'Content-Length':str(len(data))}.get
            response.read.side_effect=[data]
            q.action(submit)
            self.assertTrue(finished.wait(8))
            self.assertEqual(q.action(submit)['added'],[])
            self.assertEqual(connection.call_count,1)
        self.assertEqual(next(self.lib.glob('*.mp4')).read_bytes(),data)
        self.assertEqual(json.loads(next(self.lib.glob('*.json')).read_text())['measured']['height'],720)
        self.assertNotIn('synthetic',(self.base/'history.json').read_text())

    def test_titles(self):
        self.assertEqual(app.safe_title(' ../Same: title? '),'_Same_ title_')
        self.assertEqual(app.safe_title('a'*80+' [1080p]'),'a'*80+' [1080p]')
        long_name = app.safe_title('🌱'*80+' [720p]',220)
        self.assertLessEqual(len(long_name.encode()),220)
        self.assertTrue(long_name.endswith(' [720p]'))
        self.assertIn('…',long_name)
        self.assertEqual(app.safe_title('CON'),'_CON')

    def test_shared_bandwidth_per_video(self):
        for kib in (1,2048):
            for readers in (1,2,10):
                limiter=app.Pacer(lambda:0.)
                limiter.set_rate(kib)
                direct,_=limiter.reserve(65536)
                slices=[limiter.reserve(65536,readers) for _ in range(readers)]
                media=sum(n for n,_ in slices)
                self.assertLess(abs(direct-media),readers)
                self.assertAlmostEqual(slices[-1][1],(direct+media)/(1024*kib))
                limiter.set_rate(0)
                self.assertEqual(limiter.reserve(65536,readers),(65536,0))

    def test_pacing(self):
        fake = [0.]
        limiter = app.Pacer(lambda:fake[0])
        limiter.set_rate(100)
        total = 0
        for i in range(20):
            chunk, delay = limiter.reserve(65536)
            total+=chunk
        self.assertEqual(total,102400)
        self.assertAlmostEqual(delay,1.)
        limiter.set_rate(0)
        self.assertEqual(limiter.reserve(50000),(50000,0))

    def test_response(self):
        job=app.validate(row(),app.settings(batch()))
        with patch.object(app,'DirectConnection') as ctor:
            client=ctor.return_value
            r=client.getresponse.return_value
            r.status=200
            r.headers.get_content_type.return_value='video/mp4'
            r.getheader.side_effect={'Content-Length':'8'}.get
            r.read.side_effect=[b'1234',b'']
            with self.assertRaisesRegex(app.Problem,'ended early'):
                app.transfer(job,self.base/'partial',app.Pacer())
            self.assertEqual(job['received'],4)
            self.assertEqual(client.request.call_args.args[1],'/v.mp4?secret=abc')
            job=app.validate(row(),app.settings(batch()))
            r.status=403
            with self.assertRaisesRegex(app.Problem,'403'):
                app.transfer(job,self.base/'no',app.Pacer())
            self.assertFalse((self.base/'no').exists())

    def test_concurrent_replay(self):
        path=self.base/'source.mp4'
        clip(path)
        start=threading.Barrier(3,timeout=8)
        release=threading.Event()
        calls=[]
        def local(job,dest,pacer):
            calls.append(job['id'])
            start.wait()
            release.wait(8)
            shutil.copyfile(path,dest)
        q=app.Queue(self.lib,local)
        q.action(batch('a','b','c','a',embeddingMode='off'))
        start.wait()
        self.assertEqual(len(q.active),2)
        self.assertEqual(len(q.waiting),1)
        self.assertFalse(self.lib.exists())
        self.assertIn('Queued 0',q.action(batch('a'))['note'])
        q.action(dict(op='cancel',id='c'))
        done=threading.Event()
        finish=q.finish
        def complete(job,state):
            finish(job,state)
            if len(q.history)==2 and len(q.failed)==1:
                done.set()
        q.finish=complete
        release.set()
        self.assertTrue(done.wait(10))
        self.assertIn('Queued 0',q.action(batch('a','b'))['note'])
        self.assertCountEqual(calls,['a','b'])
        self.assertCountEqual([j['state'] for j in q.history],['Saved','Saved'])
        self.assertEqual(q.failed['c']['state'],'Cancelled')
        for name in ('Same_ title','Same_ title (2)'):
            self.assertEqual((self.lib/(name+'.mp4')).read_bytes(),path.read_bytes())
            side=(self.lib/(name+'.json')).read_text()
            self.assertNotIn('secret',side)
            self.assertEqual(json.loads(side)['views'],0)
            self.assertEqual(json.loads(side)['measured']['height'],720)

    def test_actual_resolution(self):
        path=self.base/'source.mp4'
        clip(path,480)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(path,d))
        finished=threading.Event()
        finish=q.finish
        def done(job,state):
            finish(job,state)
            finished.set()
        q.finish=done
        q.action(batch('a',temporaryFolder=str(self.base)))
        self.assertTrue(finished.wait(8))
        self.assertIn('480p',q.failed['a']['state'])
        self.assertFalse(self.lib.exists())
        self.assertFalse(list(self.base.glob(app.STAGE_PREFIX+'*')))

    def test_bad_media(self):
        path=self.base/'bad.mp4'
        path.write_bytes(b'not a video')
        with self.assertRaises(app.Problem):
            app.verify(path,720)

    def test_creates_private_pairing_key(self):
        with patch.object(app,'PRIVATE', self.base/'private'),patch.object(app.secrets,'token_hex',return_value='a'*64):
            self.assertEqual(app.prepare(),'a'*64)
            self.assertEqual((app.PRIVATE/'key').read_text(),'a'*64)
            self.assertEqual(app.PRIVATE.stat().st_mode & 0o077,0)

    def test_pairing(self):
        key='a'*64
        root=self.base/'checkout'
        private=pairing_fixture(root,key)
        source=root/'pocket.template.js'
        comment='// Synthetic marker for direct pairing'
        template=source.read_text(encoding='utf-8')+'\n'+comment+'\n'
        source.write_text(template,encoding='utf-8')
        state={'key':key.encode(),'limits.json':b'{"minimum":720}\n','history.json':b'{"sample":[10]}\n'}
        for name in ('limits.json','history.json'):
            (private/name).write_bytes(state[name])
        state_mtimes={name:(private/name).stat().st_mtime_ns for name in state}
        result=prepare_cli(root)
        self.assertEqual(result.returncode,0,result.stderr)
        output=private/'TubePocket.user.js'
        self.assertIn(str(output.resolve()), result.stdout.splitlines())
        exact=output.read_bytes()
        os.utime(output,(1,1))
        before=output.stat().st_mtime_ns
        result=prepare_cli(root)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(exact,output.read_bytes())
        self.assertEqual(before,output.stat().st_mtime_ns)
        for name,content in state.items():
            self.assertEqual((private/name).read_bytes(),content)
            self.assertEqual((private/name).stat().st_mtime_ns,state_mtimes[name])

        version=(root/'VERSION').read_text().strip()
        script=exact.decode('utf-8')
        end='// ==/UserScript==\n'
        header,separator,body=script.partition(end)
        self.assertEqual(header+separator,template.partition(end)[0].replace('__VERSION__',version)+end)
        self.assertEqual(re.findall(r'^// @grant\s+(\S+)$',header,re.M),[
            'GM_xmlhttpRequest','GM_registerMenuCommand','GM_info','GM_saveTab','GM_getTabs','GM_getValue',
            'GM_setValue','GM_addValueChangeListener','window.close','window.focus'])
        self.assertEqual(re.findall(r'^// @match\s+(\S+)$',header,re.M),['https://*/*'])
        self.assertIn(f'const key = "{key}";',body)
        self.assertIn(comment,body.splitlines())
        packed=re.search(r'^const packed="([^"]+)";$',body,re.M)
        self.assertIsNotNone(packed)
        panel=gzip.decompress(base64.b64decode(packed[1])).decode()
        self.assertIn(f'>v{version}</small>',panel)
        providers=re.search(r'^const providers=(\{.*\});$',body,re.M)
        self.assertIsNotNone(providers)
        self.assertEqual(json.loads(providers[1]),{k:HOSTS[k] for k in ('ph','sb','xh','xv')})
        for slot in ('__VERSION__','__LOCAL_KEY__','__PROVIDERS__','__PACKED_PANEL__','__ART_THEMES__','__PANEL__','__END_PANEL__'):
            self.assertNotIn(slot,script)
            self.assertNotIn(slot,panel)
        themes=re.search(r'^const themes=(\{.*\});$',body,re.M)
        self.assertIsNotNone(themes)
        themes=json.loads(themes[1])
        self.assertEqual({name:base64.b64decode(theme['icon']) for name,theme in themes.items()},
                         {name:(root/'art'/name/'icons/icon-48.png').read_bytes() for name in
                          ('professional','oohlala','lololol')})
        self.assertEqual([(key,theme['name'],theme['tagline']) for key,theme in themes.items()],[
            ('professional','Professional','Video downloads, simplified.'),
            ('lololol','lololol','I came. I saw. I queued.'),
            ('oohlala','Ooh la la','is that a tube in your pocket, or …?')])
        if node := shutil.which('node'):
            subprocess.run([node,'--check',output],check=True)

    def test_pairing_skips_missing_and_malformed_themes(self):
        root=self.base/'checkout'
        private=pairing_fixture(root,'a'*64)
        art=root/'art'
        theme=art/'extra'
        shutil.copytree(art/'professional',theme)
        poster=theme/'poster-560.png'
        initial=poster.read_bytes()
        with patch.object(app,'ROOT',root):
            queue=app.Queue(root/'downloads')
            self.assertEqual(base64.b64decode(queue.action(dict(op='poster',name='extra'))['png']),initial)
            for name in ('../extra', [], 'absent'):
                with self.assertRaisesRegex(app.Problem,'available theme'):
                    queue.action(dict(op='poster',name=name))
            poster.write_bytes(initial[:-12])
            with self.assertRaisesRegex(app.Problem,'available theme'):
                queue.action(dict(op='poster',name='extra'))
        config=art/'oohlala'/'theme.ini'
        config.write_text(config.read_text().replace('#ffd0d5','url(invalid)'))
        (art/'lololol'/'icons'/'icon-48.png').unlink()
        result=prepare_cli(root)
        self.assertEqual(result.returncode,0,result.stderr)
        script=private/'TubePocket.user.js'
        self.assertEqual(list(json.loads(re.search(r'^const themes=(\{.*\});$',script.read_text(),re.M)[1])),
                         ['professional'])
        (art/'professional').rename(root/'retained-professional')
        result=prepare_cli(root)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('const themes={};',script.read_text())
        self.assertEqual((private/'key').read_text(),'a'*64)
        extra=art/'extra-theme'
        (root/'retained-professional').rename(extra)
        (extra/'theme.ini').write_text('[theme]\nname = Example\ntagline = 100% video\n'
                                       'accent = #ffffff\ndownloadAccent = #eeeeee\n'
                                       'decorativeText = Local artwork\n')
        result=prepare_cli(root)
        self.assertEqual(result.returncode,0,result.stderr)
        available=json.loads(re.search(r'^const themes=(\{.*\});$',script.read_text(),re.M)[1])
        self.assertEqual(list(available),['extra-theme'])
        self.assertEqual(available['extra-theme']['tagline'],'100% video')
        self.assertEqual(available['extra-theme']['decorativeText'],'Local artwork')

    def test_local_artwork_discovery_is_private_and_live(self):
        root=self.base/'checkout'
        private=pairing_fixture(root,'a'*64)
        folder=private/'themes'/'example'
        with patch.object(app,'ROOT',root):
            q=app.Queue(root/'download')
            def catalog():
                return q.action(dict(op='localThemes'))['themes']
            self.assertFalse(catalog())
            shutil.copytree(root/'art'/'professional',folder)
            config=folder/'theme.ini'
            config.write_text(config.read_text().replace('Professional','Private example'))
            self.assertEqual(catalog()['example']['name'],'Private example')
            self.assertNotIn('Private example',app.render_script('a'*64))
            def poster():
                return base64.b64decode(q.action(dict(op='poster',name='example'))['png'])
            self.assertEqual(poster(),(folder/'poster-560.png').read_bytes())
            before=catalog()['example']['posterRevision']
            shutil.copyfile(root/'art/lololol/poster-560.png',folder/'poster-560.png')
            self.assertNotEqual(catalog()['example']['posterRevision'],before)
            shutil.copytree(folder,folder.parent/'professional')
            self.assertNotIn('professional',catalog())
            (folder.parent/'linked').symlink_to(folder)
            self.assertNotIn('linked',catalog())
            for path in (folder/'icons',folder/'icons/icon-48.png',config,folder/'poster-560.png'):
                outside=path.rename(root/path.name)
                path.symlink_to(outside)
                self.assertNotIn('example',catalog())
                with self.assertRaises(app.Problem):
                    poster()
                path.unlink()
                outside.rename(path)
            self.assertIn('example',catalog())
            config.write_text('[theme]\nname = Incomplete\n')
            self.assertFalse(catalog())
            with self.assertRaises(app.Problem):
                poster()
            shutil.copyfile(root/'art/professional/theme.ini',config)
            for path in (folder.parent,private):
                self.assertIn('example',catalog())
                outside=path.rename(root/'outside')
                path.symlink_to(outside)
                self.assertFalse(catalog())
                with self.assertRaises(app.Problem):
                    poster()
                path.unlink()
                outside.rename(path)

    def test_script_template_guards(self):
        root=self.base/'checkout'
        private=pairing_fixture(root,'a'*64)
        source=root/'pocket.template.js'
        template=source.read_bytes()
        old=private/'TubePocket.user.js'
        old.write_bytes(b'previously paired bytes')
        before=old.stat().st_mtime_ns
        for invalid, message in [
            (template.replace(b'/*__END_PANEL__*/',b''),'Incomplete panel'),
            (template.replace(b'// ==/UserScript==',b''),'Incomplete userscript header'),
            (template.replace(b'/*__ART_THEMES__*/',b''),'Incomplete artwork placeholder'),
            (template.replace(b'__PROVIDERS__',b'{}'),'Unexpected userscript placeholders'),
            (template + b'\nconst extra = "__LOCAL_KEY__";','Unexpected userscript placeholders'),
            (template+b'\xff','Invalid UTF-8 in pocket.template.js'),
            (None,'Cannot read pocket.template.js'),
        ]:
            with self.subTest(message=message):
                if invalid is None:
                    source.unlink()
                else:
                    source.write_bytes(invalid)
                result=prepare_cli(root)
                self.assertNotEqual(result.returncode,0)
                self.assertIn(message,result.stderr)
                self.assertEqual(old.read_bytes(),b'previously paired bytes')
                self.assertEqual(old.stat().st_mtime_ns,before)
                self.assertEqual((private/'key').read_text(),'a'*64)

    def test_pairing_rejects_invalid_key(self):
        root=self.base/'checkout'
        private=pairing_fixture(root,'A'*64)
        result=prepare_cli(root)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Invalid private key file',result.stderr)
        self.assertEqual((private/'key').read_text(),'A'*64)
        self.assertFalse((private/'TubePocket.user.js').exists())

    def test_enable_on_demand(self):
        units=self.base/'systemd'/'user'
        private=self.base/'private'
        with patch.dict(os.environ,XDG_CONFIG_HOME=str(self.base)),patch.object(app,'PRIVATE',private), \
             patch.object(app.engine,'systemctl') as run,patch.object(app.engine,'port_free'),patch('builtins.print'), \
             patch.object(app.engine.Engine,'inspect',return_value=(app.engine.Startup(True),None)), \
             patch.object(app.engine.Engine,'restore') as restore:
            app.enable_on_demand()
            files={p:p.read_bytes() for p in [*units.iterdir(),*private.iterdir()]}
            app.enable_on_demand()
            self.assertEqual(files,{p:p.read_bytes() for p in [*units.iterdir(),*private.iterdir()]})
            self.assertEqual(run.call_count,2)
            restore.assert_called_with(app.engine.Startup(True,True,True,False))
            run.side_effect=app.engine.ControlError('systemd user session')
            with self.assertRaisesRegex(app.engine.ControlError,'systemd user session'):
                app.enable_on_demand()
            service=units/'tubepocket.service'
            listener=units/'tubepocket.socket'
            self.assertIn('ListenStream='+app.HOST,listener.read_text().splitlines())
            self.assertIn(f'ExecStart=:/usr/bin/python3 "{app.ROOT}/pocket.py" activated',service.read_text().splitlines())
            for path in (service,listener):
                path.write_text("owner unit")
                with self.assertRaisesRegex(app.Problem,'Conflicting unit'):
                    app.enable_on_demand()
                self.assertEqual(path.read_text(),"owner unit")
                path.write_bytes(files[path])
            self.assertEqual(run.call_count,3)
        if shutil.which('systemd-analyze'):
            subprocess.run(['systemd-analyze','verify','--man=no',service,listener],check=True)

    def test_activation_metadata(self):
        for pid,count,field in [('0','1','LISTEN_PID'),(str(os.getpid()),'2','LISTEN_FDS')]:
            with patch.dict(os.environ,LISTEN_PID=pid,LISTEN_FDS=count),self.assertRaisesRegex(app.Problem,field):
                app.activated_server()

    def test_activation_requires_listener(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            with patch.dict(os.environ,LISTEN_PID=str(os.getpid()),LISTEN_FDS='1'), \
                 patch.object(app,'ADDRESS',sock.getsockname()),patch.object(socket,'socket',return_value=sock), \
                 self.assertRaisesRegex(app.Problem,'listening TCP socket'):
                app.activated_server()

    def test_activated_helper(self):
        # Model systemd keeping one listening socket open while workers exit.
        # Queue the HTTP request before each worker exists.
        code = """
import os,sys,pocket
os.dup2(int(sys.argv[1]),3)
os.environ.update(LISTEN_PID=str(os.getpid()),LISTEN_FDS='1')
pocket.ADDRESS=('127.0.0.1',int(sys.argv[2]))
pocket.HOST='%s:%d'%pocket.ADDRESS
pocket.PRIVATE=pocket.Path.home()/'private'
pocket.IDLE_SECONDS=1
pocket.main('activated')
"""
        private=self.base/'private'
        private.mkdir()
        key='a'*64
        (private/'key').write_text(key)
        (private/'pending.json').write_text('{"x":720,"y":1080}')
        with socket.create_server(('127.0.0.1',0)) as listener:
            addr=listener.getsockname()
            fd=listener.fileno()
            def worker(port):
                return subprocess.run(['/usr/bin/python3','-B','-c',code,str(fd),str(port)],
                    cwd=app.ROOT,pass_fds=(fd,),timeout=8,env={'HOME':str(self.base)},capture_output=True)
            other=worker(0)
            self.assertNotEqual(other.returncode,0)
            self.assertIn(b'Expected a listening TCP socket',other.stderr)
            for supplied in (key,'incorrect',key):
                conn=http.client.HTTPConnection(*addr,timeout=5)
                self.addCleanup(conn.close)
                conn.request('POST','/queue','{"op":"status"}',{'X-Pocket-Key':supplied})
                result=worker(addr[1])
                self.assertEqual(result.returncode,0,result.stderr)
                response=conn.getresponse()
                data=json.load(response)
                if supplied==key:
                    self.assertEqual(response.status,200)
                    self.assertTrue(data['onDemand'])
                    self.assertEqual(data['pending'],[dict(id='x',height=720),dict(id='y',height=1080)])
                    self.assertEqual(data['jobs'],[])
                else:
                    self.assertEqual(response.status,403)
                    self.assertNotIn('pending',data)

    def test_on_demand_idle(self):
        q=app.Queue(self.lib,Mock(),browser=lambda:True,on_demand=True)
        q.tick(0)
        self.assertTrue(q.action(dict(op='badge'))['onDemand'])
        q.action(dict(op='status'))
        q.tick(59)
        self.assertFalse(q.stopping)
        q.tick(60)
        self.assertTrue(q.stopping)
        q=app.Queue(self.lib,Mock(),browser=lambda:True,on_demand=True)
        q.action(dict(op='pause',paused=True))
        q.tick(0)
        q.tick(60)
        self.assertFalse(q.stopping)
        q.action(batch('a'))
        q.fetch.assert_not_called()
        self.assertEqual(len(q.waiting),1)
        q.action(dict(op='clearQueue',tickets=[q.waiting[0]['ticket']]))
        q.tick(61)
        q.tick(121)
        self.assertTrue(q.stopping)

    def test_server(self):
        with app.ThreadingHTTPServer(('127.0.0.1',0),app.LocalHandler) as srv:
            srv.key='dummy'
            srv.queue=app.Queue(self.lib,prefs=self.base/'limits.json')
            with patch.object(app,'ADDRESS',srv.server_address),patch.object(app,'HOST','%s:%d'%srv.server_address):
                thread=threading.Thread(target=srv.serve_forever,daemon=True)
                thread.start()
                try:
                    with self.assertRaisesRegex(app.Problem,'pairing'):
                        app.client('different','status')
                    self.assertEqual(app.client('dummy','status')['jobs'],[])
                    srv.queue.action(dict(op='pause',paused=True))
                    srv.queue.action(batch('waiting'))
                    with self.assertRaises(app.Problem):
                        app.client('dummy','stop')
                    self.assertFalse(srv.queue.stopping)
                finally:
                    srv.shutdown()
                    thread.join()


    def test_drain_exit(self):
        q=app.Queue(self.lib,Mock(),self.base/'limits.json',browser=lambda:True)
        q.action(dict(op='pause',paused=True))
        a=q.action(batch('a'))['jobs'][0]
        q.action(dict(op='clearQueue',tickets=[a['ticket']]))
        q.tick(0)
        q.action(dict(op='status'))
        q.tick(59)
        self.assertFalse(q.stopping)
        b=q.action(batch('b'))['jobs'][0]
        q.tick(60)
        self.assertFalse(q.stopping)
        q.action(dict(op='clearQueue',tickets=[b['ticket']]))
        q.tick(61)
        q.action(dict(op='badge'))
        q.tick(121)
        self.assertTrue(q.stopping)
        with self.assertRaises(app.Problem):
            q.action(batch('c'))
        self.assertFalse((self.base/'pending.json').exists())
        q.fetch.assert_not_called()

    def test_paused_exit_and_review(self):
        prefs=self.base/'limits.json'
        detect=Mock(return_value=True)
        q=app.Queue(self.lib,Mock(),prefs,browser=detect)
        q.action(dict(op='pause',paused=True))
        q.action(batch('a','b'))
        q.tick(0)
        q.tick(100)
        self.assertFalse(q.stopping)
        detect.return_value=False
        q.tick(101)
        with patch.object(app,'save_json',side_effect=OSError):
            q.tick(161)
        self.assertFalse(q.stopping)
        self.assertTrue(q.action(dict(op='status'))['pendingError'])
        q.tick(162)
        self.assertTrue(q.stopping)
        path=self.base/'pending.json'
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(json.loads(path.read_text()),{'a':720,'b':720})
        again=app.Queue(self.lib,Mock(),prefs,browser=lambda:True)
        status=again.action(dict(op='status'))
        self.assertFalse(status['jobs'])
        self.assertEqual(status['pending'],[dict(id='a',height=720),dict(id='b',height=720)])
        again.action(dict(op='pause',paused=True))
        reply=again.action(batch('a'))
        self.assertEqual(reply['pending'],[dict(id='b',height=720)])
        self.assertEqual(json.loads(path.read_text()),{'b':720})
        clear=dict(op='clearPending',pending=status['pending'],revision=status['pendingRevision'])
        self.assertEqual(again.action(clear)['pending'],reply['pending'])
        again.action(dict(clear,pending=reply['pending'],revision=reply['pendingRevision']))
        self.assertEqual(json.loads(path.read_text()),{})
        self.assertEqual([j['id'] for j in again.waiting],['a'])
        again.fetch.assert_not_called()
        q.fetch.assert_not_called()

    def test_stop_paused_queue_restores_choices_and_draft(self):
        from test_candidate_tagging import page_info
        prefs=self.base/'limits.json'
        fetch=Mock()
        q=app.Queue(self.lib,fetch,prefs,browser=lambda:True)
        q.action(dict(op='settings',rights=True))
        q.action(dict(op='pause',paused=True))
        pending={f'saved{i}':1080 for i in range(31)}
        q.replace_pending(pending)
        draft=dict(version=1,id='d'*32,mode='saved',items=[],rows=[dict(info=page_info(),checked=True)])
        rev=q.action(dict(op='reviewDraft'))['revision']
        q.action(dict(op='saveReviewDraft',revision=rev,draft=draft))
        failed=[f'failed{i}' for i in range(7)]
        waiting=[f'waiting{i}' for i in range(26)]
        def submit(keys):
            q.action(dict(op='submit',version=3,approved=True,destination=str(self.lib),
                          rows=[dict(row(key),editedTags=['edited']) for key in keys]))
        submit(failed)
        while q.waiting:
            q.finish(q.waiting.popleft(),'Network timeout')
        submit(waiting)
        status=q.control(b'status')
        self.assertEqual([status[k] for k in ('active','waiting','failed','pending')],[0,26,7,31])
        self.assertIn('error',q.control(b'update'))
        self.assertFalse(q.stopping)
        self.assertEqual(q.control(b'stop'),dict(note='Stopping'))
        again=app.Queue(self.lib,fetch,prefs)
        self.assertEqual(again.pending,{**dict.fromkeys(waiting+failed,720),**pending})
        self.assertEqual(list(again.pending)[:26],waiting)
        self.assertTrue(again.paused)
        self.assertEqual(again.pending_tags,{k:['edited'] for k in waiting+failed})
        self.assertEqual(again.action(dict(op='reviewDraft'))['draft'],draft)
        self.assertFalse(again.active or again.waiting or again.failed or again.choices)
        self.assertNotIn('secret',again.session_path.read_text())
        fetch.assert_not_called()

    def test_stop_held_only_cli(self):
        q=app.Queue(self.lib,Mock(),self.base/'limits.json',browser=lambda:True)
        with patch.object(threading.Thread,'start'):
            q.action(batch('held'))
        q.action(dict(op='pause',paused=True))
        from contextlib import contextmanager
        @contextmanager
        def stopped(state):
            self.assertEqual(q.control(b'stop'),dict(note='Stopping'))
            yield
        with patch.object(app,'ROOT',self.base), patch.object(app.engine,'Engine') as engine, patch('builtins.print') as output:
            engine.return_value.inspect.return_value=(app.engine.Startup(running=True),q.control(b'status'))
            engine.return_value.stopped=stopped
            app.main('status')
            self.assertIn('0 active · 1 held · 0 waiting',str(output.call_args_list))
            self.assertIn('retry tickets',str(output.call_args_list))
            output.reset_mock()
            app.main('stop')
            self.assertIn('Saved queue',str(output.call_args_list))
        self.assertTrue(q.active['held']['cancel'].is_set())

    def test_stop_held_requires_safe_state_and_durable_checkpoint(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs,browser=lambda:True)
        with patch.object(threading.Thread,'start'):
            q.action(batch('held','waiting',parallel=1))
        held=q.active['held']
        partial=q.waiting[0]['partial']=Mock()
        self.assertIn('error',q.control(b'stop'))
        q.action(dict(op='pause',paused=True))
        with patch.object(q,'reviewing',1):
            self.assertIn('error',q.control(b'stop'))
        with q.admission:
            self.assertIn('error',q.control(b'stop'))
        with patch.dict(held,state='Saving'):
            self.assertIn('error',q.control(b'stop'))
        held['ready'].set()
        self.assertIn('error',q.control(b'stop'))
        held['ready'].clear()
        with patch.object(q,'session_path',None):
            self.assertIn('not saved',q.control(b'stop').get('error',''))
        with patch.object(app,'save_json',side_effect=OSError('full')):
            self.assertIn('not saved',q.control(b'stop').get('error',''))
        self.assertFalse(q.stopping or held['cancel'].is_set() or q.scan_revoked.is_set())
        partial.cleanup.assert_not_called()
        self.assertEqual(q.control(b'stop'),dict(note='Stopping'))
        self.assertTrue(q.stopping and held['cancel'].is_set() and q.scan_revoked.is_set())
        partial.cleanup.assert_called_once()
        again=app.Queue(self.lib,Mock(),prefs)
        self.assertEqual(again.pending,dict(held=720,waiting=720))
        self.assertTrue(again.paused)
        q.fetch.assert_not_called()

    def test_held_exit(self):
        for policy in ('keep','pause','finish'):
            with self.subTest(policy=policy),patch.object(threading.Thread,'start'):
                prefs=self.base/(policy+'.json')
                detect=Mock(return_value=True)
                q=app.Queue(self.lib,Mock(),prefs,browser=detect)
                q.action(batch('a','b',parallel=1,closePolicy=policy))
                job=q.active['a']
                detect.return_value=False
                q.tick(0)
                q.tick(61)
                if policy=='keep':
                    self.assertFalse(q.stopping)
                    q.action(dict(op='hold',id='a',ticket=job['ticket'],paused=True))
                elif policy=='finish':
                    self.assertFalse(q.stopping)
                    q.active.pop('a')
                    q.finish(job,'Network timeout')
                q.tick(62)
                q.tick(122)
                self.assertTrue(q.stopping)
                self.assertEqual(json.loads((self.base/'pending.json').read_text()),{'a':720,'b':720})
                if policy!='finish':
                    self.assertTrue(job['cancel'].is_set())
                q.fetch.assert_not_called()

    def test_pending_validation(self):
        path=self.base/'pending.json'
        path.write_text('[]')
        with self.assertRaisesRegex(app.Problem,'pending'):
            app.Queue(self.lib,prefs=self.base/'limits.json')
        for value in (True,0,9000,'720'):
            path.write_text(json.dumps({'../bad':720,'a':value,'b':1080}))
            q=app.Queue(self.lib,prefs=self.base/'limits.json')
            self.assertEqual(q.pending,{'a':None,'b':1080})
            self.assertFalse(q.waiting)

    def test_forget_pending_choice(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs)
        q.action(dict(op='pause',paused=True))
        q.action(batch('waiting'))
        choices={f'choice{i}':720 for i in range(42)}
        q.replace_pending(choices.copy())
        q.pending_titles={'choice26':'Known title'}
        q.checkpoint()
        pending=q.action(dict(op='status'))['pending']
        choice=pending[26]
        request=dict(op='forgetPending',approved=True,pending=pending,choice=choice)
        with self.assertRaisesRegex(app.Problem,'saved choice changed'):
            q.action(request)
        self.assertEqual(q.review_list(),pending)
        request['revision']=q.pending_revision()
        q.pending_tags['choice26']=['edited']
        with self.assertRaisesRegex(app.Problem,'saved choice changed'):
            q.action(request)
        self.assertEqual(q.review_list(),pending)
        q.pending_preferences['choice26']=dict(fixedQuality=True)
        request['revision']=q.pending_revision()
        q.pending_preferences['choice26']['fixedQuality']=False
        with self.assertRaisesRegex(app.Problem,'saved choice changed'):
            q.action(request)
        self.assertEqual(q.review_list(),pending)
        request['revision']=q.pending_revision()
        with self.assertRaisesRegex(app.Problem,'Confirm one'):
            q.action(dict(request,approved=False))
        self.assertEqual(q.action(dict(request,pending=pending[:-1]))['pending'],pending)
        self.assertEqual(q.pending,choices)
        with self.assertRaisesRegex(app.Problem,'Confirm one'):
            q.action(dict(request,choice=dict(choice,height=True)))
        reply=q.action(request)
        del choices['choice26']
        self.assertEqual(q.pending,choices)
        self.assertEqual(len(reply['pending']),41)
        self.assertTrue(reply['canForgetPending'])
        self.assertEqual([j['id'] for j in q.waiting],['waiting'])
        q.fetch.assert_not_called()
        again=app.Queue(self.lib,Mock(),prefs)
        self.assertEqual(again.pending,dict(waiting=720,**choices))
        self.assertNotIn('choice26',again.pending_titles)
        self.assertEqual(q.action(request)['pending'],reply['pending'])

    def test_unclassified_denial_fails_only_its_ticket(self):
        done=threading.Event()
        def deny(job, path, pacer):
            raise app.Denied('HTTP 403')
        q=app.Queue(self.lib,deny)
        finish=q.finish
        def completed(job,state):
            finish(job,state)
            if len(q.failed)==2:
                done.set()
        q.finish=completed
        q.action(batch('a','b',parallel=1))
        self.assertTrue(done.wait(8))
        self.assertEqual([q.failed[x]['state'] for x in 'ab'],['HTTP 403','HTTP 403'])

    def test_saved_limits(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,prefs=prefs)
        q.action(batch(op='settings',kib=1000,parallel=1,metadata=False))
        again=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(again.pacer.rate,1024000)
        self.assertEqual(again.config['parallel'],1)
        self.assertFalse(again.config['metadata'])

    def test_filename_advice(self):
        prefs=self.base/'limits.json'
        folder=self.base/'Archive'
        folder.mkdir()
        for name in ['Café (2).mp4','Part 2.WebM','.hidden.mp4','a.part.mp4','text.txt','Same.mkv']:
            (folder/name).write_bytes(b'synthetic')
        (folder/'empty.mp4').touch()
        (folder/'link.mp4').symlink_to(folder/'Same.mkv')
        (folder/'nested').mkdir()
        (folder/'nested'/'inside.mp4').write_bytes(b'test')
        q=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(q.action(dict(op='status'))['settings']['compareFolders'],[])
        add=dict(op='comparisonFolder',path=str(folder),add=True,approved=True)
        with self.assertRaises(app.Problem):
            q.action(dict(add,approved=False))
        with self.assertRaisesRegex(app.Problem,'compareFolders'):
            q.action(dict(add,path='relative'))
        for _ in range(2):
            reply=q.action(add)
            self.assertEqual(len(reply['settings']['compareFolders']),1)
        q.action(dict(op='settings',kib=7))
        q=app.Queue(self.lib,prefs=prefs)
        names=[['CAFE\u0301'],['Part 2'],['Part'],['empty'],['link'],['inside'],['a.part'],['text'],['.hidden'],['Other','Same']]
        def check(**extra):
            return q.action(dict(op='compareNames',names=names,**extra))
        report=check()
        self.assertEqual(report['matches'],[0,0,None,None,None,None,None,None,None,0])
        self.assertEqual(report['states'],['checked'])
        self.assertNotIn('Café',json.dumps(report,ensure_ascii=False))
        with patch.object(app.os,'scandir',side_effect=AssertionError):
            q.action(dict(op='status'))
            self.assertEqual(check(),report)
        q.action(dict(op='settings',scanEntries=1))
        self.assertEqual(check()['limits'],[['scanEntries']])
        folder.rename(self.base/'old')
        self.assertEqual(check(refresh=True)['states'],['missing'])
        folder.mkdir()
        (folder/'Part 2.webm').write_bytes(b'new')
        self.assertEqual(check(refresh=True)['states'],['changed'])
        self.assertFalse(any(v is not None for v in check()['matches']))
        for _ in range(2):
            q.action(dict(add,add=False))
        self.assertFalse(check()['states'])
        self.assertEqual((self.base/'old'/'Café (2).mp4').read_bytes(),b'synthetic')
        self.assertFalse(q.records or q.waiting or q.active)
        self.assertEqual(q.config['kib'],7)

    def test_scan_depth_settings_cache_and_approval(self):
        prefs=self.base/'limits.json'
        prefs.write_text(json.dumps(dict(minimum=720,parallel=2,kib=0,metadata=True,rights=True)))
        q=app.Queue(self.lib,Mock(),prefs=prefs,monotonic=lambda:0)
        status=q.action(dict(op='status'))
        self.assertEqual((status['settings']['scanDepth'],status['settings']['scanEntries']),(24,20000))
        self.assertNotIn('scanDepth',json.loads(prefs.read_text()))
        root=self.base/'archive'
        at24=root.joinpath(*['x']*24)
        at25=at24/'x'
        at25.mkdir(parents=True)
        (at24/'Baseline.mp4').write_bytes(b'x')
        (at25/'Deep.mp4').write_bytes(b'x')
        folder=dict(op='comparisonFolder',approved=True,path=str(root))
        q.action(dict(folder,add=True))
        q.action(dict(folder,option='subfolders',enabled=True,folderVersion=q.folder_version))
        scan=dict(op='compareNames',names=[['Baseline'],['Deep']])
        before=q.action(scan)
        self.assertEqual((before['matches'],before['states'],before['limits']),
                         ([0,None],['incomplete'],[['scanDepth']]))
        old=before['folderVersion']
        scope=q.scan_revoked
        higher=q.action(dict(op='settings',scanDepth=25))
        self.assertTrue(scope.is_set())
        self.assertNotEqual(higher['folderVersion'],old)
        self.assertEqual(higher['settings']['scanDepth'],25)
        self.assertEqual(q.action(scan)['matches'],[0,0])
        self.assertEqual(q.action(scan)['states'],['checked'])
        self.assertEqual(app.Queue(self.lib,prefs=prefs).action(scan)['matches'],[0,0])
        with self.assertRaisesRegex(app.Problem,'changed'):
            q.action(dict(folder,option='subfolders',enabled=False,folderVersion=old))
        q.action(dict(op='settings',scanDepth=24))
        self.assertEqual(q.action(scan)['matches'],[0,None])
        q.action(dict(op='pause',paused=True))
        approval=batch('scan',version=3,destination=str(self.lib),scanDepth=24,folderVersion=old)
        with self.assertRaisesRegex(app.Problem,'Comparison settings changed'):
            q.action(approval)
        self.assertFalse(q.waiting)
        self.assertEqual(len(q.action(dict(approval,folderVersion=q.folder_version))['added']),1)

    def test_scan_entries_per_root_and_both_limits(self):
        q=app.Queue(self.lib,monotonic=lambda:0)
        root=self.base/'wide'
        healthy=self.base/'healthy'
        both=self.base/'nested'
        for path in (root,healthy,both):
            path.mkdir()
            q.action(dict(op='comparisonFolder',approved=True,path=str(path),add=True))
        (healthy/'Healthy.mp4').write_bytes(b'x')
        for i in range(20000):
            (root/f'.{i}').touch()
        scan=dict(op='compareNames',names=[['Healthy']])
        self.assertEqual(q.action(scan)['states'],['checked']*3)
        (root/'.extra').touch()
        result=q.action(dict(scan,refresh=True))
        self.assertEqual(result['states'],['incomplete','checked','checked'])
        self.assertEqual(result['matches'],[1])
        self.assertEqual(result['limits'],[['scanEntries'],[],[]])
        q.action(dict(op='settings',scanEntries=20001))
        self.assertEqual(q.action(scan)['states'],['checked']*3)
        path=str(both)
        q.action(dict(op='comparisonFolder',approved=True,path=path,option='subfolders',
                      enabled=True,folderVersion=q.folder_version))
        for i in range(4):
            (both/str(i)).mkdir()
        q.action(dict(op='settings',scanDepth=0,scanEntries=3))
        result=q.action(scan)
        self.assertEqual(result['limits'],[['scanEntries'],[],['scanDepth','scanEntries']])
        self.assertEqual(result['matches'],[1])
        opened=os.open
        def deny_child(name,*args,**kwargs):
            if name=='blocked' and 'dir_fd' in kwargs:
                raise PermissionError(errno.EACCES,'Fixture denial')
            return opened(name,*args,**kwargs)
        shallow=self.base/'partial'
        (shallow/'blocked').mkdir(parents=True)
        (shallow/'reachable').mkdir()
        (shallow/'Retained.mp4').write_bytes(b'x')
        q.action(dict(op='comparisonFolder',approved=True,path=str(shallow),add=True))
        q.action(dict(op='comparisonFolder',approved=True,path=str(shallow),option='subfolders',
                      enabled=True,folderVersion=q.folder_version))
        with patch.object(app.os,'open',side_effect=deny_child):
            result=q.action(dict(scan,names=[['Retained']]))
        self.assertEqual((result['states'][3],result['limits'][3],result['matches']),
                         ('partial-permission',['scanDepth'],[3]))

    def test_scan_settings_integer_ranges(self):
        q=app.Queue(self.lib,prefs=self.base/'limits.json')
        for key,low,high in [('scanDepth',0,128),('scanEntries',1,100000)]:
            for value in (low-1,high+1,True,False,None,1.5,'25'):
                with self.subTest(key=key,value=value):
                    before=q.action(dict(op='status'))
                    with self.assertRaisesRegex(app.Problem,
                            f'{key} received {value}. Use an integer from {low} to {high}'):
                        q.action(dict(op='settings',**{key:value}))
                    after=q.action(dict(op='status'))
                    self.assertEqual((after['settings'],after['folderVersion']),
                                     (before['settings'],before['folderVersion']))
            for value in (low,high):
                status=q.action(dict(op='settings',**{key:value}))
                self.assertEqual(status['settings'][key],value)
                self.assertEqual(status['folderVersion'],q.action(dict(op='settings',**{key:value}))['folderVersion'])

    def test_scan_cannot_publish_old_scope_after_settings_save(self):
        root=self.base/'archive'
        root.mkdir()
        (root/'Clip.mp4').write_bytes(b'x')
        q=app.Queue(self.lib,monotonic=lambda:0)
        q.action(dict(op='comparisonFolder',path=str(root),approved=True,add=True))
        compare=dict(op='compareNames',names=[['Clip']])
        pending=threading.Event()
        release=threading.Event()
        results=[]
        original=q.scan_checks.result
        def delay_result(task):
            report=original(task)
            pending.set()
            if not release.wait(3):
                raise AssertionError('Fixture did not release the old result')
            return report
        def scan():
            try:
                results.append(q.action(compare))
            except app.Problem as exc:
                results.append(str(exc))
        with patch.object(q.scan_checks,'result',side_effect=delay_result):
            worker=threading.Thread(target=scan)
            worker.start()
            try:
                self.assertTrue(pending.wait(3))
                q.action(dict(op='settings',scanEntries=1))
            finally:
                release.set()
                worker.join(3)
        self.assertEqual(results,['Comparison folders changed. Refresh the check.'])
        self.assertIsNone(q.name_cache)
        self.assertEqual(q.action(compare)['matches'],[0])

    def test_comparison_scope_and_metadata(self):
        prefs=self.base/'limits.json'
        root=self.base/'archive'
        child=root/'one'/'two'
        child.mkdir(parents=True)
        outside=self.base/'outside'
        outside.mkdir()
        (outside/'Outside.mp4').write_bytes(b'clip')
        (root/'link').symlink_to(outside)
        (child/'Renamed.mp4').write_bytes(b'clip')
        info=dict(site='example.org',id='item',title='Field Notes',author='A Writer')
        doc=app.sidecar(dict(info=info,height=720),dict(bytes=4))
        (child/'Renamed.json').write_text(doc)
        (child/'Orphan.json').write_text(doc)
        (root/'bad.mp4').write_bytes(b'clip')
        (root/'bad.json').write_text('{')
        (root/'changed.mp4').write_bytes(b'bigger')
        (root/'changed.json').write_text(doc)
        (root/'alias.mp4').write_bytes(b'clip')
        (root/'alias.json').symlink_to(child/'Renamed.json')
        (root/'other.mp4').write_bytes(b'clip')
        (root/'other.json').write_text(json.dumps(dict(info,selectedHeight=720,measured=dict(bytes=4))))
        for ext in ('mp4','mkv'):
            (root/('Ambiguous.'+ext)).write_bytes(b'clip')
        (root/'Ambiguous.json').write_text(doc)
        q=app.Queue(self.lib,prefs=prefs)
        base=dict(op='comparisonFolder',path=str(root),approved=True)
        q.action(dict(base,add=True))
        request=dict(op='compareNames',names=[['Renamed'],['Outside'],['New'],['Different'],['Unknown']],
                     details=[{}, {},dict(site='EXAMPLE.org',id='item'),dict(title='field notes',author='a writer'),
                              dict(site='other.org',id='item',title='Field Notes')])
        def option(key,value):
            return dict(base,option=key,enabled=value,folderVersion=q.folder_version)
        self.assertEqual(q.action(request)['matches'],[None]*5)
        with self.assertRaisesRegex(app.Problem,'enabled'):
            q.action(option('metadata',1))
        with self.assertRaisesRegex(app.Problem,'compareOptions'):
            q.action(dict(op='settings',compareOptions={str(root):dict(metadata=True)}))
        with self.assertRaisesRegex(app.Problem,'compareOptions'):
            app.settings(dict(q.config,compareOptions={str(root):dict(subfolders='yes')}))
        with self.assertRaisesRegex(app.Problem,'details'):
            q.action(dict(request,details=[dict(title=1)]*5))
        action=option('metadata',True)
        q.action(action)
        q.action(action)
        self.assertEqual(q.action(request)['matches'],[None]*5)
        q.action(option('subfolders',True))
        q=app.Queue(self.lib,prefs=prefs)
        reply=q.action(request)
        self.assertEqual(reply['matches'],[0,None,0,0,None])
        self.assertEqual(reply['reasons'],['name',None,'source','title',None])
        self.assertNotIn('Field Notes',json.dumps(reply))
        self.assertNotIn('A Writer',json.dumps(reply))
        (child/'Renamed.json').unlink()
        self.assertEqual(q.action(dict(request,refresh=True))['matches'],[0,None,None,None,None])
        (child/'Renamed.json').write_text(doc)
        q.action(option('metadata',False))
        self.assertEqual(q.action(request)['matches'],[0,None,None,None,None])
        with self.assertRaisesRegex(app.Problem,'changed'):
            q.action(action)
        q.action(option('subfolders',False))
        self.assertEqual(q.action(request)['matches'],[None]*5)
        q.action(option('subfolders',True))
        remove=dict(base,add=False,folderVersion=q.folder_version)
        add=dict(base,add=True,folderVersion=q.folder_version)
        q.action(dict(base,add=False))
        self.assertFalse(q.config['compareOptions'])
        with self.assertRaisesRegex(app.Problem,'changed'):
            q.action(add)
        q.action(dict(base,add=True))
        with self.assertRaisesRegex(app.Problem,'changed'):
            q.action(remove)
        self.assertEqual(q.action(request)['matches'],[None]*5)

    def test_comparison_mounts(self):
        q=app.Queue(self.lib)
        for name in ['cold','denied','down','slow','ok']:
            path=self.base/name
            path.mkdir()
            (path/(name+'.mp4')).write_bytes(b'x')
            q.action(dict(op='comparisonFolder',path=str(path),approved=True,add=True))
        request=dict(op='compareNames',names=[['cold'],['denied'],['down'],['slow'],['ok']],refresh=True)
        scan=app.scan_names
        calls=[]
        def simulate(root,*args):
            name=Path(root['path']).name
            calls.append(name)
            if name=='cold' and calls.count('cold')==1:
                raise FileNotFoundError(errno.ENOENT,'Mount starting')
            if name=='denied':
                raise PermissionError(errno.EACCES,'No access')
            if name=='down':
                raise OSError(errno.ENETUNREACH,'No route')
            if name=='slow':
                raise TimeoutError()
            return scan(root,*args)
        with patch.object(app,'scan_names',side_effect=simulate),patch.object(app,'MOUNT_RETRY_SECONDS',0):
            report=q.action(request)
        self.assertEqual(report['states'],['checked','permission','network','timeout','checked'])
        self.assertEqual(report['matches'],[0,None,None,None,4])
        self.assertEqual(calls.count('cold'),2)
        self.assertEqual(calls.count('denied'),1)
        self.assertEqual(q.action(request)['states'],['checked']*5)

    def test_folder_deadline(self):
        checks=app.FolderChecks()
        release=threading.Event()
        started=threading.Event()
        def slow(deadline):
            started.set()
            release.wait(5)
            return 'late'
        clock=Mock()
        clock.monotonic.return_value=0
        with patch.object(app,'time',clock):
            try:
                task=checks.start('slow',slow)
                self.assertTrue(started.wait(2))
                fast=checks.start('fast',lambda deadline:'checked')
                self.assertEqual(checks.result(fast),'checked')
                clock.monotonic.return_value=app.FOLDER_SECONDS+1
                self.assertIs(checks.start('slow',slow),task)
                self.assertIsNone(checks.start('slow',slow,scope=threading.Event()))
                self.assertEqual(checks.result(checks.start('healthy',lambda deadline:'ok')),'ok')
                with self.assertRaises(TimeoutError):
                    checks.result(task)
            finally:
                release.set()
            with self.assertRaises(TimeoutError):
                task[0].result(timeout=2)
            self.assertTrue(task[0].done())

    def test_submission_limit_points_to_the_settings_field(self):
        queue=app.Queue(self.lib)
        data=batch(*(f'fixture{i}' for i in range(380)))
        with self.assertRaises(app.Problem) as rejected:
            queue.action(data)
        self.assertEqual(str(rejected.exception),
                         '380 videos exceed the limit of 250. Change Settings → Video quality & review → '
                         'Advanced → Maximum videos per review')
        self.assertFalse(queue.waiting)

    def test_download_folder_unavailable(self):
        folder=self.base/'mount'
        folder.mkdir()
        q=app.Queue(self.lib,monotonic=Mock(return_value=0))
        q.action(dict(op='settings',folder=str(folder)))
        folder.rename(self.base/'offline')
        with patch.object(app,'MOUNT_RETRY_SECONDS',0):
            reply=q.action(dict(op='status'))
            self.assertIn('not found',reply['destination']['error'])
            with self.assertRaisesRegex(app.Problem,'not found'):
                q.action(batch('a'))
        self.assertFalse(q.waiting or q.active or self.lib.exists())
        (self.base/'offline').rename(folder)
        with patch.object(q,'check_destination',side_effect=AssertionError):
            self.assertIn('not found',q.action(dict(op='status'))['destination']['error'])
        q.monotonic.return_value=4
        self.assertEqual(q.action(dict(op='status'))['destination']['path'],str(folder))

    def test_download_folder_replaced(self):
        folder=self.base/'mount'
        folder.mkdir()
        q=app.Queue(self.lib,Mock())
        place=q.action(dict(op='settings',rights=True,folder=str(folder)))['destination']
        q.action(dict(op='pause',paused=True))
        submit=batch('a',version=3,destination=str(folder),folderId=place['folderId'])
        with self.assertRaisesRegex(app.Problem,'folder changed'):
            q.action(dict(submit,folderId='0:0'))
        q.action(submit)
        job=q.waiting.popleft()
        q.active['a']=job
        folder.rename(self.base/'share')
        folder.mkdir()
        self.assertIn('folder changed',q.action(dict(op='status'))['destination']['error'])
        with self.assertRaisesRegex(app.Problem,'folder changed'):
            q.action(submit)
        with self.assertRaisesRegex(app.Problem,'folder changed'):
            q.publish(job,self.base/'test.mp4',{})
        q.run(job)
        q.fetch.assert_not_called()
        self.assertIn('folder changed',q.failed['a']['state'])
        self.assertFalse(list(folder.iterdir()))

    def test_open_download_folder_authenticated(self):
        first=self.base/"A; $(echo example) 'quoted'"
        second=self.base/'B'
        first.mkdir()
        second.mkdir()
        with app.ThreadingHTTPServer(('127.0.0.1',0),app.LocalHandler) as srv:
            srv.key='dummy'
            srv.queue=q=app.Queue()
            host='%s:%d'%srv.server_address
            def send(data,key='dummy'):
                conn=http.client.HTTPConnection(*srv.server_address,timeout=5)
                try:
                    conn.request('POST','/queue',json.dumps(data),{'X-Pocket-Key':key})
                    response=conn.getresponse()
                    return response.status,json.load(response)
                finally:
                    conn.close()
            def displayed(reply):
                self.assertTrue(reply['canOpenFolder'])
                place=reply['destination']
                return dict(op='openFolder',folder=reply['settings']['folder'],
                            destination=place['path'],folderId=place['folderId'])
            with patch.object(app,'HOST',host),patch.object(app,'firefox_folder',return_value=(first,'Firefox custom folder')), \
                    patch.object(app.subprocess,'Popen') as opener,patch.object(app,'MOUNT_RETRY_SECONDS',0):
                opener.return_value.wait.return_value=0
                worker=threading.Thread(target=srv.serve_forever,daemon=True)
                worker.start()
                try:
                    default=displayed(send(dict(op='status'))[1])
                    self.assertEqual(default['folder'],'')
                    self.assertEqual(send(default,'wrong')[0],403)
                    opener.assert_not_called()
                    self.assertEqual(send(default)[0],200)
                    opener.assert_called_once_with(['/usr/bin/xdg-open',str(first)],stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                    opener.reset_mock()
                    custom=displayed(send(dict(op='settings',folder=str(first)))[1])
                    self.assertEqual(send(custom)[0],200)
                    opener.assert_called_once_with(['/usr/bin/xdg-open',str(first)],stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                    opener.reset_mock()
                    for invalid in (dict(custom,destination=str(second)),dict(custom,path=str(second)),dict(custom,folderId=None),
                                    dict(custom,folderId='0:0'),dict(custom,folder=str(second)),dict(op='openFolder')):
                        self.assertEqual(send(invalid)[0],400,invalid)
                    self.assertEqual(send(dict(op='settings',folder=str(second)))[0],200)
                    self.assertEqual(send(custom)[0],400)
                    opener.assert_not_called()
                    custom=displayed(send(dict(op='settings',folder=str(first)))[1])
                    first.rename(self.base/'offline')
                    self.assertEqual(send(custom)[0],400)
                    first.mkdir()
                    self.assertEqual(send(custom)[0],400)
                    # Even an updated page-supplied identity cannot approve a replacement.
                    replaced=dict(custom,folderId=app.folder_identity(first.stat()))
                    self.assertEqual(send(replaced)[0],400)
                    opener.assert_not_called()
                    self.assertEqual(q.config['folder'],str(first))
                finally:
                    srv.shutdown()
                    worker.join()

    def test_open_download_folder_rechecks_default_and_config_changes(self):
        first=self.base/'A'
        second=self.base/'B'
        first.mkdir()
        second.mkdir()
        q=app.Queue()
        with patch.object(app,'firefox_folder',return_value=(first,'Firefox custom folder')) as default, \
                patch.object(app.subprocess,'Popen') as opener:
            place=q.action(dict(op='status'))['destination']
            command=dict(op='openFolder',folder='',destination=place['path'],folderId=place['folderId'])
            default.return_value=(second,'Firefox custom folder')
            with self.assertRaisesRegex(app.Problem,'Refresh Completed'):
                q.action(command)
            default.return_value=(self.base/'absent','Linux Downloads fallback')
            with self.assertRaisesRegex(app.Problem,'Refresh Completed'):
                q.action(command)
            with self.assertRaisesRegex(app.Problem,'Refresh Completed'):
                q.action(dict(command,destination=str(self.base/'absent'),folderId=None))
            default.return_value=(first,'Firefox custom folder')
            original=q.folder
            def changed(cfg,refresh=False,scope=None):
                result=original(cfg,refresh,scope)
                with q.guard:
                    q.update(app.settings(dict(q.config,folder=str(second))))
                    q.update(app.settings(dict(q.config,folder='')))
                return result
            with patch.object(q,'folder',side_effect=changed):
                with self.assertRaisesRegex(app.Problem,'Refresh Completed'):
                    q.action(command)
            opener.assert_not_called()
            opener.side_effect=FileNotFoundError()
            with self.assertRaisesRegex(app.Problem,'desktop folder opener'):
                q.action(command)
            opener.assert_called_once()
            opener.reset_mock(side_effect=True)
            opener.return_value.wait.return_value=1
            with self.assertRaisesRegex(app.Problem,'desktop file manager'):
                q.action(command)
            opener.assert_called_once()

    def test_open_download_folder_does_not_reuse_old_probe(self):
        first=self.base/'A'
        first.mkdir()
        q=app.Queue()
        place=q.action(dict(op='settings',folder=str(first)))['destination']
        command=dict(op='openFolder',folder=str(first),destination=place['path'],folderId=place['folderId'])
        started=threading.Event()
        release=threading.Event()
        destination=app.destination
        start=q.delivery_checks.start
        def delayed(path,source,deadline=None):
            result=destination(path,source,deadline)
            if not started.is_set():
                started.set()
                release.wait(5)
            return result
        def release_old(*args,**kwargs):
            running=started.is_set()
            task=start(*args,**kwargs)
            if running:
                release.set()
            return task
        with patch.object(app,'destination',side_effect=delayed), \
                patch.object(q.delivery_checks,'start',side_effect=release_old), \
                patch.object(app.subprocess,'Popen') as opener:
            worker=threading.Thread(target=lambda:q.action(dict(op='status')))
            worker.start()
            try:
                self.assertTrue(started.wait(1))
                first.rename(self.base/'offline')
                first.mkdir()
                with self.assertRaisesRegex(app.Problem,'Refresh Completed'):
                    q.action(command)
                opener.assert_not_called()
            finally:
                release.set()
                worker.join(3)

    def test_delayed_destination_snapshot(self):
        slow=self.base/'slow'
        fast=self.base/'fast'
        for path in (slow,fast):
            path.mkdir()
        q=app.Queue(self.lib)
        q.action(dict(op='settings',folder=str(slow)))
        started=threading.Event()
        release=threading.Event()
        original=q.check_destination
        def delayed(path,source,scope=None):
            if path==slow:
                started.set()
                release.wait(5)
            return original(path,source,scope)
        results=[]
        with patch.object(q,'check_destination',side_effect=delayed):
            worker=threading.Thread(target=lambda:results.append(q.action(dict(op='status'))))
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(q.guard.acquire(blocking=False))
                q.guard.release()
                q.action(dict(op='settings',folder=str(fast)))
            finally:
                release.set()
                worker.join(3)
        self.assertEqual(results[0]['destination']['path'],str(fast))
        self.assertEqual(results[0]['settings']['folder'],str(fast))

    def test_concurrent_comparison_refresh(self):
        folder=self.base/'archive'
        folder.mkdir()
        q=app.Queue(self.lib,monotonic=lambda:0)
        q.action(dict(op='comparisonFolder',path=str(folder),add=True,approved=True))
        data=dict(op='compareNames',names=[['Clip']],refresh=True)
        self.assertEqual(q.action(data)['matches'],[None])
        (folder/'Clip.mp4').write_bytes(b'video')
        lock=q.scan_guard
        def overlapping_refresh(**kwargs):
            with patch.object(q,'scan_guard',lock):
                self.assertEqual(q.action(data)['matches'],[0])
            return True
        with patch.object(q,'scan_guard') as guard,patch.object(app,'scan_names',wraps=app.scan_names) as scan:
            guard.acquire.side_effect=overlapping_refresh
            self.assertEqual(q.action(data)['matches'],[0])
            scan.assert_called_once()
            guard.acquire.side_effect=None
            guard.acquire.return_value=False
            with self.assertRaisesRegex(app.Problem,'still running'):
                q.action(data)
            self.assertFalse(q.action(dict(op='status'))['jobs'])

    def test_session_upgrade(self):
        prefs=self.base/'limits.json'
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,p,r:shutil.copyfile(source,p),prefs)
        done=self.complete(q,batch('done'))
        q.action(dict(op='pause',paused=True))
        q.action(batch('two','one'))
        path=self.base/'session.json'
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        for text in ('secret','https:',done['ticket'],'canDelete'):
            self.assertNotIn(text,path.read_text())
        again=app.Queue(self.lib,Mock(),prefs)
        restored=again.action(dict(op='status'))
        self.assertEqual([j['id'] for j in restored['pending']],['two','one'])
        self.assertEqual(restored['pendingTitles']['two'],'Same: title')
        self.assertTrue(restored['paused'])
        self.assertEqual(again.action(dict(op='badge'))['pending'],2)
        self.assertFalse(restored['jobs'] or again.receipts or again.publications)
        again.fetch.assert_not_called()
        saved,=restored['completed']
        for key in ('elapsedMs','savedAt','filename','height','id','number'):
            self.assertEqual(saved[key],done[key])
        self.assertNotEqual(saved['ticket'],done['ticket'])
        self.assertFalse(saved.get('canDelete'))
        again.action(dict(op='clearPending',pending=restored['pending'],revision=restored['pendingRevision']))
        again.action(dict(op='clearCompleted',tickets=[saved['ticket']]))
        final=app.Queue(self.lib,Mock(),prefs)
        self.assertFalse(final.history or final.pending)
        self.assertTrue((self.lib/done['filename']).exists())

    def test_pending_page_survives_restart_and_respects_authoritative_height(self):
        page = 'https://clips.example.org/watch?lang=en&id=42'
        digest = hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
        key = 'web'+digest
        item = row(key)
        item['info'].update(sourceId='src'+digest,sourcePage=page,site='clips.example.org')
        prefs = self.base/'limits.json'
        fetch = Mock()
        q = app.Queue(self.lib,fetch,prefs)
        q.action(dict(op='settings',rights=True))
        q.action(dict(op='pause',paused=True))
        q.action(dict(op='submit',version=3,approved=True,destination=str(self.lib),rows=[item]))
        session = json.loads(q.session_path.read_text())
        self.assertEqual(session['version'],1)
        self.assertEqual(session['choices'][0]['lastSave'],None)
        self.assertEqual(session['choices'][0]['sourcePage'],page)
        self.assertNotIn('secret',q.session_path.read_text())
        restored = app.Queue(self.lib,fetch,prefs)
        snapshot = restored.action(dict(op='status'))
        self.assertEqual(snapshot['pendingSources'][key]['sourcePage'],page)
        self.assertEqual(snapshot['pending'],[dict(id=key,height=720)])
        self.assertFalse(snapshot['jobs'] or restored.receipts)
        # A different authoritative legacy pending choice takes precedence over session metadata.
        app.save_json(q.pending_path,{key:480})
        restored = app.Queue(self.lib,fetch,prefs)
        self.assertEqual(restored.pending,{key:480})
        self.assertNotIn(key,restored.pending_sources)
        fetch.assert_not_called()

    def test_capture_older_helper(self):
        self.addCleanup(os.umask,os.umask(0o077))
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        status=q.action(batch('a','b','c'))
        status.pop('helperVersion')
        status['completed']=[dict(id='done',height=1080,savedAt=10,number=4,filename='Trail.mp4',
                                  received=1200,bps=40,state='Saved · tags embedded',ticket='old',canDelete=True)]
        app.save_history(self.base/'history.json',{'done':[10]})
        status['jobs'][-1].update(retry=True,title='Clip https://hidden.test/?token=secret')
        status['pending']=[dict(id='d',height=None)]
        with patch.object(app,'PRIVATE',self.base),patch.object(app,'pairing_key',return_value='test'), \
                patch.object(app,'client',return_value=status) as request,patch.object(app,'prepare') as prepare:
            for _ in range(2):
                app.main('save-session')
            request.assert_called_with('test','status')
            prepare.assert_not_called()
            status['jobs'].clear()
            with self.assertRaisesRegex(app.Problem,'different'):
                app.main('save-session')
        self.assertNotIn('secret',(self.base/'session.json').read_text())
        again=app.Queue(self.lib,Mock(),self.base/'limits.json')
        self.assertEqual(list(again.pending),['a','b','c','d'])
        self.assertEqual(again.history[0]['filename'],'Trail.mp4')
        self.assertEqual(again.history[0]['bps'],40)
        self.assertEqual(again.history[0]['state'],'Saved · tags embedded · previous session')
        self.assertNotIn('elapsedMs',again.history[0])
        self.assertNotIn('canDelete',again.history[0])
        again.fetch.assert_not_called()
        # A file saved after the capture should not be offered again.
        app.save_history(self.base/'history.json',{'a':[11],'done':[10]})
        final=app.Queue(self.lib,Mock(),self.base/'limits.json')
        self.assertEqual(list(final.pending),['b','c','d'])

    def test_session_errors(self):
        path=self.base/'session.json'
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs)
        with patch.object(app,'save_json',side_effect=OSError):
            self.assertTrue(q.action(dict(op='pause',paused=True))['sessionError'])
        self.assertFalse(q.action(batch('x'))['sessionError'])
        path.write_text('{"version":2}')
        again=app.Queue(self.lib,Mock(),prefs)
        self.assertTrue(again.action(dict(op='pause',paused=True))['sessionError'])
        self.assertEqual(path.read_text(),'{"version":2}')

    def test_checkpoint_retries_before_idle_exit(self):
        prefs=self.base/'limits.json'
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,p,r:shutil.copyfile(source,p),prefs,browser=lambda:False)
        write=app.save_json
        def fail_session(path,data):
            if path==q.session_path:
                raise OSError('full')
            write(path,data)
        with patch.object(app,'save_json',side_effect=fail_session):
            saved=self.complete(q,batch('new'))
            self.assertTrue(q.session_error)
            q.tick(0)
            q.tick(61)
            self.assertFalse(q.stopping)
        q.tick(62)
        self.assertTrue(q.stopping)
        self.assertEqual(app.Queue(self.lib,prefs=prefs).history[0]['filename'],saved['filename'])

    def test_checkpoint_forget_and_idempotence(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs,browser=lambda:False)
        q.replace_pending({'old':720})
        with patch.object(app,'save_json',wraps=app.save_json) as write:
            for _ in range(3):
                q.action(dict(op='pause',paused=True))
                q.action(dict(op='status'))
            self.assertEqual(write.call_count,1)
        write=app.save_json
        def fail_session(path,data):
            if path==q.session_path:
                raise OSError('full')
            write(path,data)
        revision=q.action(dict(op='status'))['pendingRevision']
        with patch.object(app,'save_json',side_effect=fail_session):
            state=q.action(dict(op='clearPending',revision=revision))
            self.assertTrue(state['sessionError'])
            self.assertIn('not saved',state['note'])
        q.tick(0)
        q.tick(61)
        self.assertTrue(q.stopping)
        self.assertFalse(app.Queue(self.lib,prefs=prefs).pending)

    def test_session_status(self):
        self.addCleanup(os.umask,os.umask(0o077))
        (self.base/'key').write_text('a'*64)
        status=dict(jobs=[dict(state=state,retry=state=='Failed') for state in
                          ('Paused','Queued','Downloading','Failed')],paused=True,
                    pending=[{}],completed=[{},{}],settings=dict(closePolicy='finish'))
        snapshot=dict(active=1,held=1,waiting=1,failed=1,paused=True,pending=1,completed=2,
                      version=app.VERSION,policy='finish',sessionError=False)
        with patch.object(app.engine.Engine,'inspect',return_value=(app.engine.Startup(running=True),snapshot)), \
                patch('builtins.print') as output:
            app.main('status')
        self.assertIn('1 active · 1 held · 1 waiting · 1 failed',str(output.call_args_list))
        self.assertIn('1 awaiting review · 2 completed',str(output.call_args_list))
        self.assertIn('finish active downloads',str(output.call_args_list))
        with patch.object(app,'PRIVATE',self.base),patch.object(app,'client',return_value=dict(status,helperVersion=app.VERSION)), \
                patch('builtins.print') as message:
            app.main('save-session')
        self.assertIn('No older session captured',str(message.call_args_list))
        self.assertIn('1 awaiting review · 2 completed',str(message.call_args_list))
        self.assertFalse((self.base/'session.json').exists())

    def test_elapsed_save(self):
        source=self.base/'sample.mp4'
        clip(source)
        now=[600.]
        def transfer(job,path,rate):
            now[0]+=252
            shutil.copyfile(source,path)
        q=app.Queue(self.lib,transfer,clock=lambda:10,monotonic=lambda:now[0])
        self.assertEqual(self.complete(q,batch('time'))['elapsedMs'],252000)
        now[0]+=600
        q.fetch=lambda j,p,r:shutil.copyfile(source,p)
        item=self.complete(q,batch('zero'))
        self.assertEqual(item['elapsedMs'],0)
        exported = json.loads((self.lib/item['filename']).with_suffix('.json').read_text())
        self.assertEqual(exported['elapsedMs'],0)
        self.assertEqual(q.details['time'][0]['elapsedMs'],252000)
        self.assertEqual(q.details['zero'][0]['elapsedMs'],0)

    def test_shared_preferences(self):
        prefs=self.base/'limits.json'
        prefs.write_text(json.dumps(dict(kib=1727,parallel=2,minimum=720,metadata=True)))
        q=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(q.config['pattern'],'{title}')
        self.assertEqual(q.config['hlsParallel'],2)
        for invalid in (0,11,-1,True,None,1.5,'2'):
            with self.assertRaisesRegex(app.Problem,'hlsParallel received .*1 to 10'):
                q.action(dict(op='settings',hlsParallel=invalid))
        self.assertEqual(q.action(dict(op='settings',hlsParallel=1))['settings']['hlsParallel'],1)
        q.action(dict(op='settings',hlsParallel=10))
        old=q.config.copy()
        q.action(dict(op='settings',pattern='{author} - {title}',metadata=False))
        q.action(dict(op='settings',parallel=3))
        with self.assertRaisesRegex(app.Problem,'changed'):
            q.action(batch('x',version=2,**old))
        again=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(again.config,q.config)
        self.assertEqual(again.config['pattern'],'{author} - {title}')
        self.assertEqual(again.config['parallel'],3)
        self.assertEqual(again.config['kib'],1727)
        self.assertEqual(again.config['hlsParallel'],10)
        self.assertFalse(again.config['metadata'])

    def test_names(self):
        j=row()
        j['info'].update(author='A/B',published='2020-03-03T12:00Z')
        cfg=app.settings(batch(pattern='{author} {quality} {date} {views} {genre}'))
        self.assertEqual(app.stem_for(app.validate(j,cfg),dict(height=1080)),
                         'A_B 1080p 2020-03-03 0 Unknown')
        for bad in ['{path}', '{title} {oops}', '{title', '', '{id.__class__}']:
            with self.assertRaises(app.Problem):
                app.settings(batch(pattern=bad))

    def test_filename_fallback_publication(self):
        source=self.base/'clip.mp4'
        clip(source)
        pattern='{author||site} - {title}'
        for ident,author,expression,name in (
            ('present','Nora',pattern,'Nora - Trail.mp4'),
            ('absent',None,pattern,'clips.example.org - Trail.mp4'),
            ('blank',' \t\u0085\u2003',pattern,'clips.example.org - Trail.mp4'),
            ('spaced','Nora\u0085Lane',pattern,'Nora Lane - Trail.mp4'),
            ('zero','Nora','{views||author} - {title}','0 - Trail.mp4'),
            ('unknown',None,'{author||genre} - {title}','Unknown - Trail.mp4'),
            ('legacy','Nora','{author} - {title}','Nora - Trail.mp4'),
        ):
            with self.subTest(ident=ident):
                library=self.base/ident
                q=app.Queue(library,lambda j,d,p:shutil.copyfile(source,d))
                q.action(dict(op='settings',pattern=expression,embeddingMode='off'))
                item=row(ident)
                item['info'].update(title='Trail',site='clips.example.org')
                if author is not None:
                    item['info']['author']=author
                saved=self.complete(q,dict(op='submit',approved=True,rows=[item]))
                self.assertEqual(saved['filename'],name)
                self.assertEqual((library/name).read_bytes(),source.read_bytes())

    def test_filename_fallback_validation(self):
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,prefs=prefs)
        pattern='{author||site} - {title}'
        q.action(dict(op='settings',pattern=pattern))
        for bad in ('{author|site}', '{author|||site}', '{author||site||title||}', '{author||}',
                    '{||site}', '{author || site}', '{{author||site}}', '{author||site',
                    '{author||path}', '{path||site}', '{title} {author||site||path}'):
            with self.subTest(pattern=bad), self.assertRaisesRegex(app.Problem,'Filename pattern received'):
                q.action(dict(op='settings',pattern=bad))
        self.assertEqual(app.Queue(self.lib,prefs=prefs).config['pattern'],pattern)

    def test_meter(self):
        now=[0]
        m=app.Meter(lambda:now[0])
        self.assertEqual(m.read(0),(None,None))
        m.begin()
        now[0]=5
        self.assertEqual(m.read(0),(0,5))
        m=app.Meter(lambda:now[0])
        now[0]=0
        m.begin()
        now[0]=1
        m.record(4096)
        self.assertEqual(m.read(4096),(4096,0))
        now[0]=6
        self.assertEqual(m.read(4096),(0,5))
        now[0]=8
        m.record(8192)
        m.end(8192)
        self.assertEqual(m.read(8192),(1024,None))

    def test_manual_retry_clear_and_privacy(self):
        attempts=[]
        source=self.base/'source.mp4'
        clip(source)
        def fetch(job,dest,pacer):
            attempts.append(job['id'])
            if len(attempts)==1:
                raise app.Problem('Transfer ended early')
            shutil.copyfile(source,dest)
        q=app.Queue(self.lib,fetch)
        done=threading.Event()
        finish=q.finish
        def signal(j,s):
            finish(j,s)
            done.set()
        q.finish=signal
        q.action(batch('a',diagnostics=True,pattern='{id} {quality}'))
        self.assertTrue(done.wait(5))
        first=q.action(dict(op='status'))
        self.assertEqual(first['completed'],[])
        self.assertTrue(first['jobs'][0]['retry'])
        self.assertNotIn('secret',json.dumps(first))
        self.assertNotIn('Same',str(first['events']))
        self.assertTrue(first['events'])
        old=first['jobs'][0]['ticket']
        done.clear()
        for _ in range(2):
            q.action(dict(op='retry',id='a',ticket=old))
        q.action(dict(op='clearQueue',tickets=[old]))
        self.assertTrue(done.wait(5))
        self.assertEqual(attempts,['a','a'])
        status=q.action(dict(op='status'))
        self.assertEqual(status['jobs'],[])
        self.assertEqual(len(status['completed']),1)
        self.assertEqual(status['completed'][0]['filename'],'a 720p.mp4')
        ticket=status['completed'][0]['ticket']
        q.action(dict(op='clearCompleted',tickets=[ticket]))
        self.assertFalse(q.history)
        self.assertTrue((self.lib/'a 720p.mp4').is_file())
        self.assertIn('Queued 0',q.action(batch('a'))['note'])
        self.assertFalse(q.action(dict(op='settings',diagnostics=False))['events'])

    def test_clear_only_displayed(self):
        done=threading.Event()
        def blocked(job,dest,pacer):
            if job['cancel'].wait(5):
                raise app.Problem('Cancelled')
        q=app.Queue(self.lib,blocked)
        finish=q.finish
        def signal(j,s):
            finish(j,s)
            done.set()
        q.finish=signal
        state=q.action(batch('a','b',parallel=1))
        self.assertEqual([j['state'] for j in state['jobs']],['Preparing','Queued'])
        untouched=q.action(dict(op='clearQueue',tickets=['expired']))
        self.assertEqual([j['id'] for j in untouched['jobs']],['a','b'])
        cleared=q.action(dict(op='clearQueue',tickets=[j['ticket'] for j in state['jobs']]))
        self.assertEqual(cleared['jobs'],[])
        self.assertTrue(done.wait(7))
        self.assertFalse(q.action(dict(op='status'))['jobs'])
        self.assertFalse(self.lib.exists())

    def test_clear_inactive_rechecks_membership_under_the_queue_lock(self):
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        shown=q.action(batch('a','b','c'))
        request=dict(op='clearInactive',tickets=[j['ticket'] for j in shown['jobs']])
        q.action(batch('new'))
        active=q.active['a']=q.waiting.popleft()
        active.update(state='Downloading',ready=threading.Event(),manual_hold=True)
        failed=q.waiting.popleft()
        q.finish(failed,'Interrupted')
        for _ in range(2):
            reply=q.action(request)
            self.assertEqual([(j['id'],j['state']) for j in reply['jobs']],[('a','Paused'),('new','Queued')])
        self.assertFalse(active['cancel'].is_set() or q.failed)
        q.action(dict(request,op='clearQueue'))
        self.assertTrue(active['cancel'].is_set())
        self.assertEqual([j['id'] for j in q.waiting],['new'])

    def test_preallocate_setting(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs)
        self.assertFalse(q.config['preallocate'])
        with self.assertRaisesRegex(app.Problem,'preallocate received 1. Use true or false'):
            q.action(dict(op='settings',preallocate=1))
        q.action(dict(op='settings',preallocate=True))
        self.assertTrue(app.Queue(self.lib,Mock(),prefs).config['preallocate'])

    def test_space_rechecked_even_when_read_straddles_threshold(self):
        path=self.base/'stage'
        job=app.validate(row(),app.settings(batch()))
        threshold=16*1024*1024
        total=threshold*2
        pacer=Mock()
        pacer.reserve.return_value=(1024*1024+6000,0)
        with patch.object(app,'DirectConnection') as ctor,patch.object(app,'free_bytes',side_effect=[total,0]) as free:
            response=ctor.return_value.getresponse.return_value
            response.headers.get_content_type.return_value='video/mp4'
            response.getheader.side_effect={'Content-Length':str(total),'ETag':'"v1"'}.get
            response.status=200
            response.read.side_effect=lambda size:bytes(min(size,total-job['received']))
            with self.assertRaises(app.ReservationError):
                app.transfer(job,path,pacer)
            self.assertEqual(free.call_count,2)
            self.assertEqual(job['received'],threshold+16*6000)
            self.assertEqual(path.stat().st_size,job['received'])

    def test_preallocate_before_read_and_resume(self):
        path=self.base/'stage'
        job=app.validate(row(),app.settings(batch()))
        job['preallocate']=True
        headers={'Content-Length':'8','ETag':'"v1"'}
        calls=[]
        def reserve(fd,start,length):
            calls.append((start,length))
            os.ftruncate(fd,start+length)
        def read(size):
            self.assertEqual(path.stat().st_size,8)
            if job['received']==0:
                return b'abc'
            if r.status==200:
                raise TimeoutError
            return b'defgh'
        with patch.object(app,'DirectConnection') as ctor,patch.object(os,'posix_fallocate',reserve):
            r=ctor.return_value.getresponse.return_value
            r.headers.get_content_type.return_value='video/mp4'
            r.getheader.side_effect=headers.get
            r.status=200
            r.read.side_effect=read
            with self.assertRaises(app.Problem) as interrupted:
                app.transfer(job,path,app.Pacer())
            self.assertEqual(interrupted.exception.issue,dict(reason='request_timeout',stage='transfer'))
            self.assertEqual(path.read_bytes(),b'abc')
            self.assertEqual(job['received'],3)
            r.status=206
            headers.update({'Content-Range':'bytes 3-7/8','Content-Length':'5'})
            app.transfer(job,path,app.Pacer())
            self.assertEqual(path.read_bytes(),b'abcdefgh')
            self.assertEqual(calls,[(0,8),(3,5)])

    def test_preallocate_pauses_without_losing_ticket(self):
        for error,message in [(errno.ENOSPC,'space'),(errno.EDQUOT,'quota'),(errno.EOPNOTSUPP,'support')]:
            with self.subTest(error=error),patch.object(threading.Thread,'start'), \
                 patch.object(app,'DirectConnection') as ctor, \
                 patch.object(os,'posix_fallocate',side_effect=OSError(error,'simulated')) as reserve:
                q=app.Queue(self.lib)
                r=ctor.return_value.getresponse.return_value
                r.headers.get_content_type.return_value='video/mp4'
                r.getheader.side_effect={'Content-Length':'8'}.get
                r.status=200
                a,b,c=q.action(batch('a','b','c',preallocate=True))['jobs']
                q.run(q.active['a'])
                state=q.action(dict(op='status'))
                self.assertTrue(state['paused'])
                self.assertFalse(q.active['b']['ready'].is_set())
                self.assertEqual([j['ticket'] for j in q.waiting],[a['ticket'],c['ticket']])
                self.assertIn(message,state['jobs'][1]['spaceError'])
                self.assertNotIn('partial',q.waiting[0])
                r.read.assert_not_called()
                self.assertFalse(q.records or q.failed or q.receipts)
                q.action(dict(op='settings',preallocate=False))
                q.action(dict(op='pause',paused=False))
                self.assertEqual(q.active['a']['ticket'],a['ticket'])
                self.assertNotIn('spaceError',q.active['a'])
                r.read.side_effect=[b'abcdefgh']
                with patch.object(app,'verify',return_value={'height':720}):
                    q.run(q.active['a'])
                self.assertIn('a',q.records)
                reserve.assert_called_once()

    def test_preallocate_full_before_staging(self):
        q=app.Queue(self.lib,Mock())
        with patch.object(threading.Thread,'start'), \
             patch.object(app,'staging_folder',side_effect=OSError(errno.ENOSPC,'full')):
            q.action(batch('a','b',parallel=1,preallocate=True))
            q.run(q.active['a'])
            self.assertTrue(q.paused)
            self.assertEqual([j['id'] for j in q.waiting],['a','b'])
            self.assertIn('space',q.waiting[0]['spaceError'])
            q.fetch.assert_not_called()

    def test_preallocate_refused_range_preserves_file(self):
        path=self.base/'stage'
        path.write_bytes(b'abc')
        job=app.validate(row(),app.settings(batch()))
        job.update(received=3,total=8,etag='"v1"',preallocate=True)
        with patch.object(app,'DirectConnection') as ctor,patch.object(os,'posix_fallocate') as reserve:
            r=ctor.return_value.getresponse.return_value
            r.headers.get_content_type.return_value='video/mp4'
            r.status=206
            headers={'Content-Length':'5','ETag':'"v1"','Content-Range':'bytes 4-7/8'}
            r.getheader.side_effect=headers.get
            with self.assertRaisesRegex(app.Problem,'Range mismatch'):
                app.transfer(job,path,app.Pacer())
            reserve.assert_not_called()
            job['etag']='"v1"'
            headers['Content-Range']='bytes 3-7/8'
            reserve.side_effect=OSError(errno.ENOSPC,'simulated')
            with self.assertRaisesRegex(app.ReservationError,'space'):
                app.transfer(job,path,app.Pacer())
            r.read.assert_not_called()
            self.assertEqual(job['received'],3)
            self.assertEqual(path.read_bytes(),b'abc')

    def test_interrupted_file_resume(self):
        path=self.base/'source.mp4'
        clip(path)
        data=path.read_bytes()
        split=len(data)//2
        done=threading.Event()
        # Status snapshots also read the clock. Advance only at I/O boundaries.
        clock=Mock(return_value=0)
        q=app.Queue(self.lib,monotonic=clock)
        publish=q.publish
        def timed_publish(*args):
            clock.return_value=852
            result=publish(*args)
            clock.return_value=853
            return result
        q.publish=timed_publish
        finish=q.finish
        def signal(j,state):
            finish(j,state)
            done.set()
        q.finish=signal
        with patch.object(app,'DirectConnection') as ctor:
            client=ctor.return_value
            r=client.getresponse.return_value
            r.status=200
            r.headers.get_content_type.return_value='video/mp4'
            headers={'Content-Length':str(len(data)), 'ETag':'"v1"'}
            r.getheader.side_effect=headers.get
            def read(size):
                if r.status==206:
                    clock.return_value=850
                    return data[split:]
                if clock.return_value==0:
                    clock.return_value=5
                    return data[:split]
                raise TimeoutError()
            r.read.side_effect=read
            q.action(batch('a',temporaryFolder=str(self.base),embeddingMode='off'))
            self.assertTrue(done.wait(8))
            first=q.action(dict(op='status'))['jobs'][0]
            self.assertTrue(first['resumable'])
            self.assertNotIn('etag',first)
            self.assertEqual(first['received'],split)
            self.assertFalse(self.lib.exists())
            done.clear()
            r.status=206
            headers.update({'Content-Length':str(len(data)-split),
                            'Content-Range':f'bytes {split}-{len(data)-1}/{len(data)}'})
            clock.return_value=600
            q.action(dict(op='retry',id='a',ticket=first['ticket']))
            self.assertTrue(done.wait(8))
            sent=client.request.call_args.kwargs['headers']
            self.assertEqual(sent['Range'],f'bytes={split}-')
            self.assertEqual(sent['If-Range'],'"v1"')
            self.assertEqual(client.request.call_count,2)
            self.assertEqual((self.lib/'Same_ title.mp4').read_bytes(),data)
            self.assertEqual(q.history[0]['received'],len(data))
            self.assertTrue(q.history[0]['resumed'])
            self.assertEqual(q.history[0]['elapsedMs'],252000)
            self.assertEqual(q.history[0]['transferMs'],250000)
            self.assertEqual(q.history[0]['processingMs'],3000)
            self.assertFalse(list(self.base.glob(app.STAGE_PREFIX+'*')))

    def test_resume_validation(self):
        with patch.object(app,'DirectConnection') as ctor:
            r=ctor.return_value.getresponse.return_value
            r.headers.get_content_type.return_value='video/mp4'
            for tag,span,length in [('"new"','bytes 4-7/8','4'),('"old"','bytes 3-6/8','4'),
                                   ('"old"','bytes 4-7/9','4'),('"old"','bytes 4-7/8','3'),
                                   (None,'bytes 4-7/8','4')]:
                with self.subTest(tag=tag,span=span,length=length):
                    job=app.validate(row(),app.settings(batch()))
                    job.update(received=4,total=8,etag='"old"')
                    part=self.base/'stage'
                    part.write_bytes(b'abcd')
                    r.status=206
                    r.getheader.side_effect={'Content-Length':length,'ETag':tag,'Content-Range':span}.get
                    r.read.side_effect=[b'1234']
                    with self.assertRaisesRegex(app.Problem,'Range mismatch'):
                        app.transfer(job,part,app.Pacer())
                    self.assertNotIn('etag',job)
                    self.assertEqual(part.read_bytes(),b'abcd')
            job.update(received=4,total=8,etag='"old"')
            r.status=200
            r.getheader.side_effect={'Content-Length':'8','ETag':'"new"'}.get
            r.read.side_effect=[b'ABCDEFGH']
            app.transfer(job,part,app.Pacer())
            self.assertEqual(part.read_bytes(),b'ABCDEFGH')
            self.assertEqual(job['received'],8)
            self.assertIn('Restarting',job['state'])

    def test_weak_tag_and_clear(self):
        with patch.object(app,'DirectConnection') as ctor:
            r=ctor.return_value.getresponse.return_value
            r.status=200
            r.headers.get_content_type.return_value='video/mp4'
            for tag,expected in [(None,False),('W/"x"',False),('"x"',True)]:
                with self.subTest(tag=tag):
                    r.getheader.side_effect={'Content-Length':'8','ETag':tag}.get
                    r.read.side_effect=[b'1234',b'']
                    q=app.Queue(self.lib)
                    with patch.object(q,'pump'):
                        q.action(batch('a',temporaryFolder=str(self.base)))
                        j=q.waiting.popleft()
                        q.active['a']=j
                        q.run(j)
                        self.assertEqual(q.summary(j)['resumable'],expected)
                        self.assertEqual(bool(list(self.base.glob(app.STAGE_PREFIX+'*'))),expected)
                        q.action(dict(op='clearQueue',tickets=[j['ticket']]))
                        self.assertFalse(list(self.base.glob(app.STAGE_PREFIX+'*')))

    def test_clear_direct_partial_keeps_retry_but_drops_range(self):
        q=app.Queue(self.lib)
        with patch.object(q,'pump'),patch.object(app,'DirectConnection') as ctor:
            r=ctor.return_value.getresponse.return_value
            r.status=200
            r.headers.get_content_type.return_value='video/mp4'
            r.getheader.side_effect={'Content-Length':'8','ETag':'"v1"'}.get
            r.read.side_effect=[b'1234',b'',b'']
            q.action(batch('a',temporaryFolder=str(self.base)))
            j=q.waiting.popleft()
            q.active['a']=j
            q.run(j)
            self.assertEqual(q.summary(j)['partialBytes'],4)
            reply=q.action(dict(op='clearPartials',approved=True,tickets=[j['ticket']]))
            row,=reply['jobs']
            self.assertTrue(row['retry'] and reply['canClearPartials'])
            self.assertFalse(row['resumable'] or row['partialBytes'] or row['received'])
            self.assertNotIn('etag',j)
            self.assertFalse(list(self.base.glob(app.STAGE_PREFIX+'*')))
            q.action(dict(op='retry',id='a',ticket=j['ticket']))
            j=q.waiting.popleft()
            q.active['a']=j
            q.run(j)
            self.assertNotIn('Range',ctor.return_value.request.call_args.kwargs['headers'])

    def test_resume_meter(self):
        now=[0]
        meter=app.Meter(lambda:now[0])
        meter.begin(4096)
        now[0]=1
        meter.record(5120)
        self.assertEqual(meter.read(5120),(1024,0))
        meter.end(5120)
        self.assertEqual(meter.read(5120),(1024,None))

    def complete(self, queue, command):
        with patch.object(queue, 'pump'):
            state = queue.action(command)
            self.assertIn('Queued 1',state['note'])
            j=queue.waiting.popleft()
            queue.active[j['id']]=j
            queue.run(j)
        self.assertNotIn(j['id'],queue.failed)
        return queue.history[0]

    def test_completed_folders_follow_private_save_occurrences(self):
        source=self.base/'sample.mp4'
        clip(source)
        prefs=self.base/'settings.json'
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d),prefs,clock=lambda:100.)
        folders=[self.lib/'One',self.lib/'Two']
        for folder in folders:
            folder.mkdir(parents=True)
        rules=[dict(tag=f.name,folder=f.name) for f in folders]
        state=q.action(dict(op='settings',rights=True,routeVersion=q.route_version,tagRoutes=rules))
        for index,folder in enumerate(folders):
            item=dict(row('same'),editedTags=[folder.name])
            if index:
                item['repeat']=100.
            preview=dict(op='previewRoutes',rows=[item],routeVersion=q.route_version)
            item['route']=q.action(preview)['routes'][0]['options'][0]['choice']
            saved=self.complete(q,dict(preview,op='submit',approved=True,version=3,
                destination=str(self.lib),folderId=state['destination']['folderId'],metadata=True))
            self.assertTrue(saved['canOpenFolder'])
            self.assertNotIn(str(folder),(folder/saved['filename']).with_suffix('.json').read_text())
            self.assertNotIn(str(folder),json.dumps(saved))
            self.assertNotIn(str(folder),q.session_path.read_text())
        def request(item):
            return dict(op='openCompletedFolder',ticket=item['ticket'])
        stale=request(saved)
        with patch.object(app.Queue,'start_folder_opener') as opener, patch.object(app,'MOUNT_RETRY_SECONDS',0):
            opener.return_value.wait.return_value=0
            for restart in (False,True):
                if restart:
                    q=app.Queue(self.lib,prefs=prefs)
                    self.assertFalse(any(item.get('canDelete') for item in q.history))
                    with self.assertRaises(app.Problem):
                        q.action(stale)
                self.assertEqual(len(q.history),2)
                for item,folder in zip(reversed(q.history),folders):
                    q.action(request(item))
                    opener.assert_called_once_with(str(folder))
                    opener.reset_mock()
            action=request(q.history[0])
            for invalid in (dict(action,path=str(self.lib)),dict(action,ticket='bad')):
                with self.assertRaises(app.Problem):
                    q.action(invalid)
            with patch.object(os,'access',return_value=False),self.assertRaises(app.Problem):
                q.action(action)
            moved=self.lib/'moved'
            folder.rename(moved)
            with self.assertRaises(app.Problem):
                q.action(action)
            folder.symlink_to(moved)
            with self.assertRaises(app.Problem):
                q.action(action)
            folder.unlink()
            folder.mkdir()
            with self.assertRaises(app.Problem):
                q.action(action)
            folder.rmdir()
            moved.rename(folder)
            checked=q.scan_checks.result
            def remove_after_check(task):
                result=checked(task)
                q.action(dict(op='clearCompleted',tickets=[action['ticket']]))
                return result
            with patch.object(q.scan_checks,'result',side_effect=remove_after_check),self.assertRaises(app.Problem):
                q.action(action)
            with self.assertRaises(app.Problem):
                q.action(action)
            raw=json.loads(q.records_path.read_text())
            del raw['same']['details'][0]['savedFolderId']
            app.save_json(q.records_path,raw)
            q=app.Queue(self.lib,prefs=prefs)
            self.assertFalse(q.history[0].get('canOpenFolder'))
            with self.assertRaises(app.Problem):
                q.action(request(q.history[0]))
            opener.assert_not_called()

    def test_delete_one_completion_preserves_other_saves_and_forgets_only_its_stamp(self):
        source=self.base/'sample.mp4'
        clip(source)
        now=[100.]
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d),self.base/'settings.json',clock=lambda:now[0])
        one=self.complete(q,batch('a'))
        now[0]=200.
        two=self.complete(q,batch(rows=[dict(row('a'),repeat=100.)]))
        first=self.lib/one['filename']
        second=self.lib/two['filename']
        self.assertTrue(one['canDelete'] and one['hasMetadata'])
        request=dict(op='deleteSaved',ticket=one['ticket'],approved=True)
        for extra in [dict(approved=1),dict(path=str(second)),dict(ticket=None)]:
            with self.assertRaises(app.Problem):
                q.action(dict(request,**extra))
        sidecar=first.with_suffix('.json')
        slot=q.details['a'][0]
        slot.update(unverifiedReason='Synthetic warning',manual=dict(version=1,accepted=False,originals=[],
                    sidecar=list(app.file_stamp(sidecar.stat()))))
        app.save_history(q.records_path,q.records,q.details)
        with patch.object(app,'save_history',wraps=app.save_history,side_effect=[OSError,DEFAULT]) as save:
            with self.assertRaises(app.Problem):
                q.action(request)
        self.assertEqual(save.call_count,2)
        self.assertFalse(q.history_error)
        self.assertTrue(first.is_file() and first.with_suffix('.json').is_file())
        self.assertEqual(q.records['a'],[100.,200.])
        resumed=app.Queue(self.lib,prefs=q.prefs)
        for helper in (q,resumed):
            saved=helper.details['a'][0]
            self.assertEqual(saved['savedFileId'],list(app.file_stamp(first.stat())))
            self.assertEqual(saved['manual']['sidecar'],list(app.file_stamp(sidecar.stat())))
            helper.check_saved_stamp(saved,dict(side=saved['manual']['sidecar']))
            with patch.object(helper,'start_file_opener') as opener:
                opener.return_value.wait.return_value=0
                helper.action(dict(op='openCompletedFile',id=one['id'],occurrence=one['occurrence']))
                opener.assert_called_once_with(str(first))
        for _ in range(2):
            reply=q.action(request)
            self.assertEqual([x['ticket'] for x in reply['completed']],[two['ticket']])
        self.assertFalse(first.exists() or first.with_suffix('.json').exists())
        self.assertTrue(second.is_file() and second.with_suffix('.json').is_file())
        self.assertEqual(json.loads(q.records_path.read_text())['a']['saved'],[200.])
        q.action(dict(op='clearCompleted',tickets=[two['ticket']]))
        q.action(dict(request,ticket=two['ticket']))
        self.assertTrue(second.is_file())
        self.assertEqual(q.records['a'],[200.])

    def test_delete_saved_refuses_changed_targets_and_ignores_unowned_metadata(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        def delete(item):
            return q.action(dict(op='deleteSaved',ticket=item['ticket'],approved=True))
        single=self.complete(q,batch('a',metadata=False))
        video=self.lib/single['filename']
        video.with_suffix('.json').write_text('unrelated')
        self.assertFalse(single['hasMetadata'])
        delete(single)
        self.assertFalse(video.exists() or q.records)
        self.assertEqual(video.with_suffix('.json').read_text(),'unrelated')
        for key in ('edited','replaced','missing','linked','folder'):
            with self.subTest(key=key):
                item=self.complete(q,batch(key))
                video=self.lib/item['filename']
                sidecar=video.with_suffix('.json')
                if key=='edited':
                    sidecar.write_text('user edits')
                elif key=='replaced':
                    video.rename(self.base/'original.mp4')
                    shutil.copyfile(source,video)
                elif key=='missing':
                    sidecar.rename(self.base/'moved.json')
                elif key=='linked':
                    video.rename(self.base/'moved.mp4')
                    video.symlink_to(source)
                else:
                    self.lib.rename(self.base/'old-library')
                    self.lib.mkdir()
                    video.write_text('replacement')
                with self.assertRaises(app.Problem):
                    delete(item)
                self.assertTrue(video.exists() and source.is_file())
                self.assertIn(key,q.records)
                self.assertEqual(q.history[0]['ticket'],item['ticket'])

    def test_delete_saved_refuses_same_size_edits_with_preserved_mtime(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d),self.base/'settings.json')
        for key,suffix in (('video','.mp4'),('sidecar','.json'),('staging','.mp4')):
            with self.subTest(key=key):
                item=self.complete(q,batch(key))
                video=self.lib/item['filename']
                sidecar=video.with_suffix('.json')
                target=video.with_suffix(suffix)
                before=target.stat()
                old=target.read_bytes()
                changed=bytes([old[0]^1])+old[1:]

                def edit():
                    target.write_bytes(changed)
                    os.utime(target,ns=(before.st_atime_ns,before.st_mtime_ns))
                    self.assertEqual(app.file_identity(target.stat()),app.file_identity(before))
                    self.assertNotEqual(target.stat().st_ctime_ns,before.st_ctime_ns)

                mkdir=os.mkdir
                def edit_after_initial_check(name,*args,**kwargs):
                    mkdir(name,*args,**kwargs)
                    if key=='staging' and str(name).startswith('.tube-delete-'):
                        edit()

                if key!='staging':
                    edit()
                with patch.object(os,'mkdir',side_effect=edit_after_initial_check):
                    with self.assertRaisesRegex(app.Problem,'A saved file changed'):
                        q.action(dict(op='deleteSaved',ticket=item['ticket'],approved=True))
                self.assertEqual(target.read_bytes(),changed)
                self.assertTrue(video.is_file() and sidecar.is_file())
                self.assertIn(key,q.records)

    def test_delete_saved_keeps_approval_stale_when_a_staged_file_changes(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d),self.base/'settings.json')
        item=self.complete(q,batch('a'))
        path=self.lib/item['filename']
        old=path.read_bytes()
        changed=bytes([old[0]^1])+old[1:]
        request=dict(op='deleteSaved',ticket=item['ticket'],approved=True)
        save_history=app.save_history
        failed=False

        def fail_after_edit(*args):
            nonlocal failed
            if failed:
                return save_history(*args)
            failed=True
            stage,=self.lib.glob('.tube-delete-*')
            target=stage/path.name
            before=target.stat()
            target.write_bytes(changed)
            os.utime(target,ns=(before.st_atime_ns,before.st_mtime_ns))
            self.assertEqual(app.file_identity(target.stat()),app.file_identity(before))
            self.assertNotEqual(target.stat().st_ctime_ns,before.st_ctime_ns)
            raise OSError('History write failed')

        with patch.object(app,'save_history',side_effect=fail_after_edit):
            with self.assertRaisesRegex(app.Problem,'Could not delete this save'):
                q.action(request)
        self.assertTrue(path.with_suffix('.json').is_file())
        self.assertEqual(path.read_bytes(),changed)
        with self.assertRaisesRegex(app.Problem,'A saved file changed'):
            q.action(request)
        self.assertEqual(path.read_bytes(),changed)
        self.assertIn('a',q.records)
        resumed=app.Queue(self.lib,prefs=q.prefs)
        with patch.object(resumed,'start_file_opener') as opener:
            opener.return_value.wait.return_value=0
            with self.assertRaises(app.Problem) as stale:
                resumed.action(dict(op='openCompletedFile',id=item['id'],occurrence=item['occurrence']))
            self.assertEqual(stale.exception.issue['reason'],'saved_file_changed')
            opener.assert_not_called()

    def test_delete_saved_requires_fresh_confirmation_after_upgrading(self):
        from test_candidate_tagging import page_info, sample

        source=self.base/'sample.mp4'
        sample(source)
        archive=self.base/'Archive'
        archive.mkdir()
        original=archive/'Original.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-i',source,'-vf','scale=854:480',
                        '-threads','1','-c:a','copy',original],check=True)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d),self.base/'settings.json')
        q.action(dict(op='settings',rights=True,embeddingMode='off'))
        q.action(dict(op='comparisonFolder',path=str(archive),approved=True,add=True))
        item=self.complete(q,batch('a',metadata=False))
        path=self.lib/item['filename']
        warning='Synthetic verification warning'
        item['unverifiedReason']=warning
        slot=q.details['a'][0]
        slot.update(unverifiedReason=warning,sourceId=page_info()['sourceId'],manual=dict(
            version=1,accepted=False,sidecar=None,
            originals=[dict(path=str(original),result='Kept · Awaiting manual review')]))
        held=dict(op='deleteSaved',ticket=item['ticket'],approved=True)
        review=q.action(dict(op='reviewUnverified',id=item['id'],occurrence=item['occurrence']))
        copy,=review['copies']
        self.assertFalse(copy.get('blocked'),copy)
        result=q.action(dict(op='finishUpgrades',approved=True,
                             entries=[dict(token=review['token'],automatic=[],remove=[copy['index']])]))
        self.assertEqual(result['removed'],1)
        self.assertFalse(original.exists())
        self.assertTrue(result['results'][0]['accepted'])
        self.assertEqual(q.action(held)['completedChanged'],0)
        self.assertTrue(path.is_file())
        current,=q.action(dict(op='status'))['completed']
        self.assertEqual(current['ticket'],held['ticket'])
        self.assertNotEqual(current['deleteTicket'],held['ticket'])
        self.assertEqual(q.action(dict(held,ticket=current['deleteTicket']))['completedChanged'],1)
        self.assertFalse(path.exists())

    def test_cleanup_failure_releases_worker(self):
        q=app.Queue(self.lib,Mock(side_effect=app.Problem('Interrupted')))
        with patch.object(q,'pump') as pump:
            q.action(batch('a','b'))
            job=q.waiting.popleft()
            q.active['a']=job
            directory=Mock()
            directory.name=str(self.base)
            directory.cleanup.side_effect=PermissionError
            job['partial']=directory
            pump.reset_mock()
            with patch('sys.stderr') as errors:
                q.run(job)
            errors.write.assert_any_call(directory.name)
            self.assertFalse(q.active)
            self.assertIn('cleanup failed',q.failed['a']['state'])
            self.assertNotIn('partial',job)
            pump.assert_called_once_with()
            self.assertEqual(q.waiting[0]['id'],'b')

    def test_clear_failed_cleanup_never_resumes_damaged_data(self):
        q=app.Queue(self.lib)
        q.action(dict(op='pause',paused=True))
        q.action(batch('a'))
        job=q.waiting[0]
        directory=Mock()
        directory.cleanup.side_effect=OSError
        job.update(partial=directory,received=4,total=8,etag='v1')
        request=dict(op='clearPartials',tickets=[job['ticket']],approved=True)
        with patch('sys.stderr'),self.assertRaisesRegex(app.Problem,'cleanup failed'):
            q.action(request)
        self.assertNotIn('partial',job)
        self.assertNotIn('etag',job)
        self.assertEqual(q.action(request)['jobs'][0]['received'],0)

    def test_container_matches_reviewed_extension(self):
        for ext,codec,wrong in [('mp4','mpeg4','webm'),('webm','libvpx','mp4')]:
            path=self.base/('sample.'+ext)
            subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i',
                            'color=blue:s=128x72:r=1','-t','1','-c:v',codec,path],check=True)
            self.assertIn(ext,app.verify(path,0,ext=ext)['container'])
            with self.assertRaisesRegex(app.Problem,'container'):
                app.verify(path,0,ext=wrong)
            if ext=='mp4':
                app.verify(path,0,ext='m4v')
                q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(path,d))
                item=row()
                item['best'].update(ext='webm',url=f'https://media.{HOSTS["sb_cdn"]}/video.webm')
                with patch.object(q,'pump'):
                    q.action(batch(rows=[item]))
                    job=q.waiting.popleft()
                    q.active['a']=job
                    q.run(job)
                self.assertIn('container',q.failed['a']['state'])
                self.assertFalse(q.records)
                self.assertFalse(list(self.lib.glob('*.webm')))

    def test_status_reuses_only_current_history(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        def poll(previous=None):
            return q.action(dict(op='status',seenVersion=previous))
        empty=poll()['seenVersion']
        self.assertIsNone(poll(empty)['seen'])
        self.assertEqual(app.Queue(self.lib).action(dict(op='status',seenVersion=empty))['seen'],{})
        item=self.complete(q,batch('a'))
        full=poll(empty)
        self.assertEqual(full['seen'],{'a':item['savedAt']})
        self.assertIsNone(poll(full['seenVersion'])['seen'])
        self.assertEqual(q.action(dict(op='status'))['seen'],full['seen'])
        q.action(dict(op='deleteSaved',ticket=item['ticket'],approved=True))
        self.assertEqual(poll(full['seenVersion'])['seen'],{})
        self.complete(q,batch('b'))
        before=poll()['seenVersion']
        q.action(dict(op='clearHistory',period='all'))
        self.assertEqual(poll(before)['seen'],{})

    def test_history(self):
        source=self.base/'sample.mp4'
        clip(source)
        now=[100000.]
        fetch=Mock(side_effect=lambda j,d,p:shutil.copyfile(source,d))
        def start():
            return app.Queue(self.lib,fetch,self.base/'limits.json',clock=lambda:now[0])
        q=start()
        self.complete(q,batch('a',metadata=False))
        q=start()
        self.assertIn('Queued 0',q.action(batch('a'))['note'])
        self.assertEqual(fetch.call_count,1)
        now[0]+=86401
        self.complete(q,batch('b'))
        now[0]+=3601
        repeat=dict(row('a'),repeat=100000.)
        self.complete(q,batch(rows=[repeat,repeat]))
        self.assertIn('Queued 0',q.action(batch(rows=[repeat]))['note'])
        self.assertEqual(fetch.call_count,3)
        now[0]+=10
        self.complete(q,batch('c'))
        self.assertEqual(len(list(self.lib.glob('*.mp4'))),4)
        path=self.base/'history.json'
        self.assertEqual(path.stat().st_mode & 0o077,0)
        stored=json.loads(path.read_text())
        self.assertEqual(stored['a']['url'],f'https://{HOSTS["sb"]}/a/video/')
        self.assertEqual([slot['savedAt'] for slot in stored['a']['details']],[100000.,190002.])
        self.assertNotIn('secret',path.read_text())
        self.assertEqual(stored['a']['details'][0]['title'],row('a')['info']['title'])
        self.assertEqual({k:v['saved'] for k,v in stored.items()},{'a':[100000.,190002.], 'b':[186401.], 'c':[190012.]})
        with self.assertRaisesRegex(app.Problem,'range'):
            q.action(dict(op='clearHistory',period='everything'))
        q.action(dict(op='clearHistory',period='hour'))
        self.assertEqual([j['id'] for j in q.history],['b','a'])
        self.assertEqual([j['id'] for j in start().history],['b','a'])
        self.assertEqual(start().records,{'a':[100000.],'b':[186401.]})
        q.action(dict(op='clearHistory',period='day'))
        self.assertEqual(start().records,{'a':[100000.]})
        q.action(dict(op='clearHistory',period='all'))
        self.assertFalse(start().records)
        self.assertEqual(len(list(self.lib.glob('*.mp4'))),4)
        self.assertEqual(len(list(self.lib.glob('*.json'))),3)

    def test_seed_once_and_boundaries(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        self.complete(q,batch('a'))
        (self.lib/'missing.json').write_text((self.lib/'Same_ title.json').read_text())
        (self.lib/'unrelated.json').write_text('[]')
        def start():
            return app.Queue(self.lib,prefs=self.base/'limits.json',clock=lambda:90000.)
        q=start()
        self.assertEqual(list(q.records),['a'])
        self.assertEqual(len(q.records['a']),1)
        q.records={'a':[0,3600,86400]}
        q.clear_history('hour')
        self.assertEqual(start().records,{'a':[0,3600]})
        q.clear_history('day')
        self.assertEqual(start().records,{'a':[0]})
        q.clear_history('all')
        self.assertEqual(start().records,{})

    def test_acknowledgement(self):
        path=self.base/'limits.json'
        q=app.Queue(self.lib,Mock(),prefs=path)
        self.assertEqual(q.config['embeddingMode'],'detailed')
        self.assertTrue(q.config['embedTags'])
        for field in ['rights','wide','embedTags']:
            if field!='embedTags':
                self.assertFalse(q.config[field])
            with self.assertRaisesRegex(app.Problem,field):
                q.action({'op':'settings',field:1})
        with self.assertRaisesRegex(app.Problem,'permission'):
            q.action(batch('a',version=3,rights=True))
        q.action(dict(op='settings',rights=True,wide=True,embedTags=True))
        again=app.Queue(self.lib,prefs=path)
        self.assertTrue(all(again.config[k] for k in ['rights','wide','embedTags']))
        q.action(dict(op='settings',rights=False))
        with self.assertRaisesRegex(app.Problem,'permission'):
            q.action(batch('a',version=3,rights=True))
        q.fetch.assert_not_called()

    def test_user_edits_are_authoritative_in_both_mp4_keyword_fields(self):
        source=self.base/'tagged-input.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=s=1280x720:r=4',
                        '-t','1','-c:v','mpeg4','-movflags','use_metadata_tags',
                        '-metadata','keywords=stale','-metadata',app.QUICKTIME_KEYWORDS+'=old',source],check=True)
        for index,tags in enumerate((['Lake','Travel','new'],[])):
            q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
            q.action(dict(op='settings',rights=True,metadata=False))
            item=dict(row('check'+str(index)),editedTags=tags)
            done=self.complete(q,batch(version=3,destination=str(self.lib),rows=[item],metadata=False))
            self.assertIn('tags embedded',done['state'])
            fields=['keywords',app.QUICKTIME_KEYWORDS,app.STRUCTURED_TAG]
            saved=app.container_tags(self.lib/done['filename'],fields)
            self.assertEqual(json.loads(saved[app.STRUCTURED_TAG]).get('tags',[]),tags)
            for field in fields[:2]:
                self.assertEqual(saved.get(field,''),', '.join(tags))

    def test_embed_keywords_preserves_streams(self):
        for ext in ('mp4','m4v','webm'):
            with self.subTest(ext=ext):
                source=self.base/('sample.'+ext)
                video,audio,fmt=('libvpx-vp9','libvorbis','webm') if ext=='webm' else ('mpeg4','aac','mp4')
                subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=1280x720:r=4',
                                '-f','lavfi','-i','sine=frequency=400','-t','1','-threads','1',
                                '-c:v',video,'-c:a',audio,'-f',fmt,source],check=True)
                def packets(path):
                    raw=subprocess.check_output(['/usr/bin/ffprobe','-v','error','-show_packets',
                        '-show_data_hash','sha256','-show_entries','packet=stream_index,data_hash',
                        '-of','json',path])
                    packets=json.loads(raw)['packets']
                    return [[p['data_hash'] for p in packets if p['stream_index']==i] for i in (0,1)]
                q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
                item=row()
                item['best']['ext']=ext
                item['info']['tags']=['test','café','A & B']
                done=self.complete(q,batch(rows=[item],embedTags=True,metadata=False))
                self.assertIn('tags embedded',done['state'])
                saved=self.lib/done['filename']
                app.verify(saved,720,'test, café, A & B')
                tags=json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error','-show_entries',
                    'format_tags','-of','json',saved]))['format']['tags']
                keywords={k.lower():v for k,v in tags.items() if 'keywords' in k.lower()}
                expected={'keywords':'test, café, A & B'}
                if ext!='webm':
                    expected['com.apple.quicktime.keywords']=expected['keywords']
                self.assertEqual(keywords,expected)
                with self.assertRaisesRegex(app.Problem,'keywords'):
                    app.verify(saved,720,'other')
                original=packets(source)
                self.assertTrue(all(original))
                self.assertEqual(packets(saved),original)
                self.assertFalse(list(self.lib.glob('*.json')))

    def test_detailed_embedding_preserves_media_and_metadata(self):
        for ext in ('mp4','m4v','webm'):
            with self.subTest(ext=ext):
                source=self.base/('rich.'+ext)
                video,audio,fmt=('libvpx-vp9','libvorbis','webm') if ext=='webm' else ('mpeg4','aac','mp4')
                subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=1280x720:r=4',
                                '-f','lavfi','-i','sine=frequency=400','-t','1','-threads','1',
                                '-metadata','title=Original title','-metadata','album=Existing album',
                                '-c:v',video,'-c:a',audio,'-f',fmt,source],check=True)
                def probe(path):
                    return json.loads(subprocess.check_output(['/usr/bin/ffprobe','-v','error',
                        '-show_packets','-show_data_hash','sha256','-show_streams','-show_format',
                        '-of','json',path]))
                q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
                item=row()
                item['best']['ext']=ext
                item['info'].update(author='Example artist',description='Example description',
                                    published='2024-02-29',genre='Dance',language='en',
                                    categories=['Category'],tags=['example'],playlist='Collection')
                done=self.complete(q,batch(rows=[item],embeddingMode='detailed',metadata=False))
                self.assertIn('tags embedded',done['state'])
                saved=self.lib/done['filename']
                before, after=probe(source),probe(saved)
                tags={k.lower():v for k,v in after['format']['tags'].items()}
                for key,value in dict(title='Original title',artist='Example artist',
                        comment='Example description',date='2024-02-29',genre='Dance',language='en',
                        album='Existing album',keywords='example').items():
                    self.assertEqual(tags[key],value,key)
                if ext!='webm':
                    for field,alias in (('artist','artist'),('description','description'),
                                        ('date','creationdate'),('genre','genre')):
                        self.assertEqual(tags['com.apple.quicktime.'+alias],tags[field])
                doc=json.loads(tags[app.STRUCTURED_TAG])
                self.assertEqual(doc['version'],1)
                self.assertEqual(doc['title'],'Same: title')
                self.assertEqual(doc['categories'],['Category'])
                self.assertEqual(doc['playlist'],'Collection')
                self.assertEqual((doc['selectedHeight'],doc['measuredHeight'],doc['verifiedQuality']),(720,720,720))
                self.assertNotIn('secret',str(doc))
                self.assertNotIn('occurrence',doc)
                self.assertNotIn('ticket',doc)
                self.assertNotIn('sourcePage',doc)
                for index in (0,1):
                    def packets(data):
                        return [p['data_hash'] for p in data['packets'] if p['stream_index']==index]
                    self.assertTrue(packets(before))
                    self.assertEqual(packets(before),packets(after))
                    for key in ('codec_name','codec_type','width','height'):
                        self.assertEqual(before['streams'][index].get(key),after['streams'][index].get(key))
                self.assertAlmostEqual(float(before['format']['duration']),float(after['format']['duration']),places=1)
                self.assertFalse(list(self.lib.glob('*.json')))

    def test_embedding_verification_failures_keep_original(self):
        source=self.base/'sample.mp4'
        clip(source)
        original=source.read_bytes()
        for index, failure in enumerate(('layout','verify','ffmpeg','duration','dimensions','codec')):
            q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
            verify=app.verify
            def verify_remux(path,*args,**kwargs):
                result=verify(path,*args,**kwargs)
                if path.name=='tagged':
                    if failure=='verify':
                        raise app.Problem('Synthetic verification mismatch')
                    result.update({'duration':dict(durationSeconds=2),
                                   'dimensions':dict(width=640),
                                   'codec':dict(codec_name='other')}[failure])
                return result
            run=subprocess.run
            def fail_remux(*args,**kwargs):
                if args[0][0]=='/usr/bin/ffmpeg':
                    raise FileNotFoundError('FFmpeg unavailable')
                return run(*args,**kwargs)
            context={'layout':patch.object(app,'stream_layout',side_effect=[[{'codec_name':'aac'}],[]]),
                     'verify':patch.object(app,'verify',side_effect=verify_remux),
                     'ffmpeg':patch.object(subprocess,'run',side_effect=fail_remux)}.get(
                        failure,patch.object(app,'verify',side_effect=verify_remux))
            with self.subTest(failure=failure),context:
                done=self.complete(q,batch(str(index),embeddingMode='detailed'))
                self.assertIn('original kept',done['state'])
                self.assertEqual((self.lib/done['filename']).read_bytes(),original)
                self.assertIn(str(index),q.records)

    def test_legacy_embedding_preference_files(self):
        for legacy,expected in (({},'detailed'),({'embedTags':True},'keywords'),({'embedTags':False},'off'),
                                ({'embedTags':False,'embeddingMode':'detailed'},'detailed')):
            prefs=self.base/'limits.json'
            prefs.write_text(json.dumps(dict(minimum=720,parallel=1,kib=0,metadata=True,**legacy)))
            q=app.Queue(self.lib,prefs=prefs)
            self.assertEqual(q.config['embeddingMode'],expected)
            self.assertEqual(q.config['embedTags'],expected!='off')

    def test_verify_requires_both_mp4_keywords(self):
        source=self.base/'sample.mp4'
        source.write_bytes(b'sample')
        correct={'keywords':'A, B','com.apple.quicktime.keywords':'A, B'}
        for key in correct:
            for value in (None,'other'):
                tags=correct.copy()
                if value is None:
                    del tags[key]
                else:
                    tags[key]=value
                probe=dict(format=dict(format_name='mov,mp4,m4a,3gp,3g2,mj2',duration='1',tags=tags),
                           streams=[dict(width=1280,height=720)])
                with self.subTest(key=key,value=value), patch.object(subprocess,'check_output',return_value=json.dumps(probe)):
                    with self.assertRaisesRegex(app.Problem,'keywords'):
                        app.verify(source,720,'A, B')

    def test_verify_requires_structured_metadata(self):
        path=self.base/'synthetic.mp4'
        path.write_bytes(b'fixture')
        expected={app.STRUCTURED_TAG:'{"version":1,"id":"a"}','title':'Example'}
        for key in expected:
            for replacement in (None,'wrong'):
                tags=expected.copy()
                if replacement is None:
                    del tags[key]
                else:
                    tags[key]=replacement
                probe=dict(format=dict(format_name='mov,mp4',duration='1',tags=tags),
                           streams=[dict(width=1280,height=720)])
                with self.subTest(key=key,replacement=replacement),patch.object(
                        subprocess,'check_output',return_value=json.dumps(probe)):
                    with self.assertRaisesRegex(app.Problem,'metadata'):
                        app.verify(path,720,expected_tags=expected)

    def test_embed_fallback(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        item=row()
        item['info']['tags']=['test']
        with patch.object(app,'embed_tags',side_effect=OSError) as embed:
            self.complete(q,batch(rows=[item],embedTags=False))
            self.complete(q,batch('b',embedTags=True))
            embed.assert_not_called()
            item['info']['id']='c'
            done=self.complete(q,batch(rows=[item],embedTags=True))
            embed.assert_called_once()
            self.assertIn('original kept',done['state'])
            self.assertEqual((self.lib/done['filename']).read_bytes(),source.read_bytes())
            self.assertEqual(len(q.records),3)
        item['info']['tags']=['bad\x00tag']
        with self.assertRaisesRegex(app.Problem,'tags'):
            q.action(batch(rows=[item]))

    def test_priority_and_badge(self):
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        state=q.action(batch('a','b','c',parallel=1,diagnostics=True))
        first=q.waiting.popleft()
        q.active['a']=first
        badge=dict(op='badge')
        self.assertEqual(q.action(badge),dict(active=1,waiting=2,paused=True,saved=0,percent=None))
        first.update(received=50,total=100)
        self.assertEqual(q.action(badge)['percent'],16)
        promote=dict(op='next',id='c',ticket=state['jobs'][2]['ticket'])
        for key in ('id','ticket'):
            stale=q.action(dict(promote,**{key:'wrong'}))
            self.assertEqual([j['id'] for j in stale['jobs']],list('abc'))
        for _ in range(2):
            moved=q.action(promote)
            self.assertEqual([j['id'] for j in moved['jobs']],list('acb'))
        self.assertEqual(sum('Moved to front' in e for e in moved['events']),1)
        self.assertEqual(q.active,{'a':first})
        q.fetch.assert_not_called()
        self.assertTrue(q.paused)
        first.update(filename='sample.mp4',savedAt=1)
        q.finish(q.active.pop('a'),'Saved')
        self.assertEqual(q.action(badge),dict(active=0,waiting=2,paused=True,saved=1,percent=33))
        q.action(dict(op='clearQueue',tickets=[j['ticket'] for j in q.waiting]))
        q.action(batch('b','c'))
        self.assertEqual(q.action(badge)['saved'],0)
        q.action(promote)
        self.assertEqual([j['id'] for j in q.waiting],['b','c'])
        self.assertEqual(q.action(badge)['percent'],0)

    def test_move_waiting_by_attempt(self):
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        state=q.action(batch('a','b','c','d',diagnostics=True))
        a,b,c,d=[j['ticket'] for j in state['jobs']]
        first=q.active['a']=q.waiting.popleft()
        def order():
            return ''.join(job['id'] for job in q.waiting)
        move=dict(op='move',id='d',ticket=d,before=c)
        for _ in range(2):
            reply=q.action(move)
            self.assertEqual(order(),'bdc')
        self.assertEqual(sum('Moved' in line for line in reply['events']),1)
        for changes in [dict(ticket=b),dict(id='a',ticket=a),dict(before=a),
                        dict(before=d),dict(before='0'*16)]:
            q.action(dict(move,**changes))
            self.assertEqual(order(),'bdc')
        with self.assertRaisesRegex(app.Problem,'before'):
            q.action(dict(op='move',id='b',ticket=b))
        q.action(dict(op='next',id='d',ticket=d))
        self.assertEqual(order(),'dbc')
        q.action(dict(move,before=None))
        self.assertEqual(order(),'bcd')
        q.action(dict(op='move',id='b',ticket=b,before=d))
        self.assertEqual(order(),'cbd')
        self.assertIs(q.active.pop('a'),first)
        self.assertTrue(q.paused)
        q.fetch.assert_not_called()
        q.browser=lambda:False
        q.tick(100)
        q.tick(100+app.IDLE_SECONDS)
        self.assertEqual(list(q.pending),list('cbd'))

    def test_move_rejects_replaced_ticket_and_anchor(self):
        q=app.Queue(self.lib,Mock())
        q.action(dict(op='pause',paused=True))
        a,b,c=[j['ticket'] for j in q.action(batch('a','b','c'))['jobs']]
        q.action(dict(op='clearQueue',tickets=[a]))
        q.action(batch('a'))
        for request in [dict(id='a',ticket=a,before=b),dict(id='b',ticket=b,before=a)]:
            q.action(dict(op='move',**request))
            self.assertEqual([j['id'] for j in q.waiting],list('bca'))

    def test_now_bypasses_slots_once(self):
        q=app.Queue(self.lib,Mock())
        with patch.object(threading.Thread,'start') as starts:
            reply=q.action(batch('a','b','c','d'))
            tickets=[j['ticket'] for j in reply['jobs']]
            self.assertEqual(reply['added'],tickets)
            self.assertEqual(list(q.active),['a','b'])
            self.assertEqual(len(q.waiting),2)
            request=dict(op='now',id='d',ticket=tickets[-1])
            q.action(dict(request,ticket=tickets[1]))
            self.assertEqual(starts.call_count,2)
            for _ in range(2):
                q.action(request)
            self.assertEqual(list(q.active),['a','b','d'])
            self.assertEqual(q.waiting[0]['id'],'c')
            self.assertEqual(starts.call_count,3)
            self.assertEqual(q.config['parallel'],2)
            skipped=q.action(batch('b','c'))
            self.assertEqual(skipped['added'],[])
            self.assertTrue(all(j['recent'] for j in skipped['jobs']))
            fresh=q.action(batch('b','e'))
            self.assertEqual([j['id'] for j in fresh['jobs'] if j['recent']],['e'])
            self.assertEqual(fresh['added'],[q.waiting[-1]['ticket']])
            q.active.pop('a')
            q.pump()
            self.assertEqual(list(q.active),['b','d','c'])
            self.assertEqual(starts.call_count,4)

    def test_pause_with_browser(self):
        prefs=self.base/'limits.json'
        detect=Mock(return_value=True)
        q=app.Queue(self.lib,Mock(),prefs,browser=detect)
        self.assertEqual(q.config['closePolicy'],'keep')
        for invalid in ('stop',False,None):
            with self.assertRaisesRegex(app.Problem,'closePolicy'):
                q.action(dict(op='settings',closePolicy=invalid))
        with patch.object(threading.Thread,'start') as starts:
            q.action(batch('a','b','c',parallel=1))
            q.poll_browser()
            detect.assert_not_called()
            q.action(dict(op='settings',closePolicy='pause'))
            self.assertEqual(app.Queue(self.lib,prefs=prefs).config['closePolicy'],'pause')
            detect.return_value=False
            q.poll_browser()
            self.assertFalse(q.active['a']['ready'].is_set())
            self.assertEqual(q.action(dict(op='status'))['browserHold'],'pause')
            q.action(dict(op='pause',paused=True))
            detect.return_value=None
            q.poll_browser()
            self.assertFalse(q.active['a']['ready'].is_set())
            detect.return_value=True
            q.poll_browser()
            self.assertIsNone(q.browser_hold)
            self.assertFalse(q.active['a']['ready'].is_set())
            q.active.pop('a')
            q.poll_browser()
            self.assertTrue(q.paused)
            self.assertEqual(starts.call_count,1)
            q.action(dict(op='pause',paused=False))
            self.assertEqual(starts.call_count,2)
            q.action(dict(op='settings',closePolicy='finish'))
            detect.return_value=False
            q.poll_browser()
            self.assertTrue(q.active['b']['ready'].is_set())
            q.active.pop('b')
            q.pump()
            self.assertEqual(starts.call_count,2)
            detect.return_value=True
            q.poll_browser()
            self.assertEqual(list(q.active),['c'])
            self.assertEqual(starts.call_count,3)

    def test_firefox_process_names(self):
        proc=self.base/'proc'
        proc.mkdir()
        for name,want in [('other',False),('firefox',True),('firefox-bin',True),('firefox-esr',True)]:
            entry=proc/'35'
            entry.mkdir(exist_ok=True)
            (entry/'comm').write_text(name+'\n')
            (entry/'stat').write_text('35 ('+name+') Z')
            self.assertFalse(app.firefox_running(proc))
            (entry/'stat').write_text('35 ('+name+') S')
            self.assertIs(app.firefox_running(proc),want)
        self.assertIsNone(app.firefox_running(self.base/'missing'))

    def test_pause_and_resume(self):
        one, release, two = threading.Event(), threading.Event(), threading.Event()
        started=threading.Event()
        blocked=threading.Event()
        source=self.base/'sample.mp4'
        clip(source)
        calls=[]
        def local(job,d,p):
            calls.append(job['id'])
            started.set()
            release.wait(8)
            if not job['ready'].is_set():
                blocked.set()
            app.wait_for_transfer(job)
            shutil.copyfile(source,d)
        q=app.Queue(self.lib,local)
        finish=q.finish
        def signal(job,state):
            finish(job,state)
            (one if job['id']=='a' else two).set()
        q.finish=signal
        with self.assertRaisesRegex(app.Problem,'paused'):
            q.action(dict(op='pause',paused=1))
        submitted=q.action(batch('a','b',parallel=1))
        hold=dict(op='hold',id='a',ticket=submitted['jobs'][0]['ticket'],paused=True)
        try:
            self.assertTrue(started.wait(8))
            for _ in range(2):
                self.assertTrue(q.action(dict(op='pause',paused=True))['paused'])
            release.set()
            self.assertTrue(blocked.wait(5))
            self.assertFalse(one.is_set())
            state=q.action(dict(op='status'))
            self.assertEqual([j['state'] for j in state['jobs']],['Paused','Queued'])
            self.assertEqual(calls,['a'])
            q.action(dict(op='settings',embeddingMode='off'))
            q.action(hold)
            self.assertFalse(q.action(dict(op='pause',paused=False))['paused'])
            q.action(dict(hold,paused=False,ticket='stale'))
            self.assertFalse(q.active['a']['ready'].is_set())
        finally:
            release.set()
            q.action(dict(op='pause',paused=False))
            q.action(dict(hold,paused=False))
        self.assertTrue(one.wait(8))
        self.assertTrue(two.wait(8))
        self.assertEqual(calls,['a','b'])
        self.assertEqual([j['state'] for j in q.history],['Saved','Saved'])

    def test_resume_one_during_queue_pause(self):
        q=app.Queue(self.lib,Mock())
        with patch.object(threading.Thread,'start'):
            a,b,c=q.action(batch('a','b','c'))['jobs']
            pause=dict(op='pause',paused=True)
            q.action(pause)
            resume=dict(op='hold',id='a',ticket=a['ticket'],paused=False)
            q.action(dict(resume,ticket=b['ticket']))
            self.assertFalse(q.active['a']['ready'].is_set())
            for _ in range(2):
                result=q.action(resume)
                self.assertTrue(result['paused'])
                self.assertEqual([j['state'] for j in result['jobs']],['Preparing','Paused','Queued'])
                self.assertEqual([j['ticket'] for j in q.waiting],[c['ticket']])
            q.action(dict(resume,paused=True))
            self.assertFalse(q.active['a']['ready'].is_set())
            q.action(resume)
            q.action(dict(pause,paused=False))
            q.action(pause)
            self.assertFalse(q.active['a']['ready'].is_set())
            for attr,value in [('solo',b['ticket']),('browser_hold','pause')]:
                setattr(q,attr,value)
                q.action(resume)
                setattr(q,attr,None)
                q.sync_holds()
                self.assertFalse(q.active['a']['ready'].is_set())
            q.action(dict(pause,paused=False))
            self.assertTrue(all(job['ready'].is_set() for job in q.active.values()))

    def test_hold_before_read(self):
        for cancel in (True,False):
            job=app.validate(row(),app.settings(batch()))
            ready=job['ready']=threading.Event()
            ready.set()
            path=self.base/str(cancel)
            with patch.object(app,'DirectConnection') as ctor:
                reply=ctor.return_value.getresponse.return_value
                reply.status=200
                reply.headers.get_content_type.return_value='video/mp4'
                reply.getheader.side_effect={'Content-Length':'8'}.get
                def read(size):
                    self.assertTrue(ready.is_set())
                    if not job['received']:
                        ready.clear()
                        return b'1234'
                    return b'5678'
                def wake(_):
                    self.assertEqual(job['received'],4)
                    if cancel:
                        job['cancel'].set()
                    else:
                        ready.set()
                reply.read.side_effect=read
                with patch.object(ready,'wait',side_effect=wake) as waiting:
                    if cancel:
                        with self.assertRaisesRegex(app.Problem,'Cancelled'):
                            app.transfer(job,path,app.Pacer())
                    else:
                        app.transfer(job,path,app.Pacer())
                    waiting.assert_called_once()
                self.assertEqual(path.read_bytes(),b'1234' if cancel else b'12345678')

    def test_solo_preserves_independent_holds(self):
        q=app.Queue(self.lib,Mock(side_effect=app.Problem('fixture timeout')))
        with patch.object(threading.Thread,'start'):
            a,b,c,d=q.action(batch('a','b','c','d'))['jobs']
            q.action(dict(op='hold',id='a',ticket=a['ticket'],paused=True))
            request=dict(op='solo',id='d',ticket=d['ticket'])
            q.action(request)
            q.action(request)
            self.assertEqual(list(q.active),['a','b','d'])
            self.assertEqual([j['ready'].is_set() for j in q.active.values()],[False,False,True])
            q.action(dict(op='resumeOthers',ticket='wrong'))
            self.assertEqual(q.solo,d['ticket'])
            q.run(q.active['d'])
            self.assertIsNone(q.solo)
            self.assertFalse(q.active['a']['ready'].is_set())
            self.assertTrue(q.active['b']['ready'].is_set())
            self.assertEqual(q.waiting[0]['id'],'c')

    def test_folder_choices(self):
        profile=self.base/'.mozilla/firefox/personal'
        profile.mkdir(parents=True)
        (profile.parent/'profiles.ini').write_text('[Profile0]\nPath=personal\nDefault=1\n')
        config=self.base/'.config'
        config.mkdir()
        (config/'user-dirs.dirs').write_text('XDG_DOWNLOAD_DIR="$HOME/Local Files"\n')
        prefs=profile/'prefs.js'
        prefs.write_text('user_pref("browser.download.folderList", 1);')
        self.assertEqual(app.firefox_folder(self.base)[0],self.base/'Local Files')
        prefs.write_text('user_pref("browser.download.folderList", 0);')
        self.assertEqual(app.firefox_folder(self.base)[0],self.base/'Desktop')
        prefs.write_text('user_pref("browser.download.folderList", 2);\n'
                         'user_pref("browser.download.dir", '+json.dumps(str(self.lib))+');')
        self.assertEqual(app.firefox_folder(self.base)[0],self.lib)
        with patch.object(app,'firefox_folder',return_value=(self.lib,'Firefox custom folder')):
            q=app.Queue(monotonic=Mock(return_value=0))
            with patch.object(app,'MOUNT_RETRY_SECONDS',0):
                self.assertIn('not found',q.action(dict(op='status'))['destination']['error'])
            self.lib.mkdir()
            q.monotonic.return_value=4
            self.assertEqual(q.action(dict(op='status'))['destination']['path'],str(self.lib))
        other=profile.parent/'other'
        other.mkdir()
        (other/'prefs.js').write_text('')
        (profile.parent/'profiles.ini').write_text('[Profile0]\nPath=personal\n[Profile1]\nPath=other\n')
        self.assertIn('fallback',app.firefox_folder(self.base)[1])
        (profile/'lock').symlink_to('local')
        self.assertEqual(app.firefox_folder(self.base)[0],self.lib)

    def test_directory_and_move(self):
        source=self.base/'sample.mp4'
        clip(source)
        custom=self.base/'Other folder'
        custom.mkdir()
        calls=Mock(side_effect=lambda j,d,p:shutil.copyfile(source,d))
        def start():
            return app.Queue(self.lib,calls,self.base/'limits.json')
        q=start()
        for invalid in (None,'../test','missing',str(custom/'missing')):
            with self.assertRaisesRegex(app.Problem,'folder'):
                q.action(dict(op='settings',folder=invalid))
        q.action(dict(op='settings',folder=str(custom),nameLimit=128,rights=True))
        self.assertEqual(start().config,q.config)
        with self.assertRaisesRegex(app.Problem,'folder changed'):
            q.action(batch('a',version=3,destination=str(self.lib)))
        q.action(dict(op='pause',paused=True))
        q.action(batch('a',version=3,destination=str(custom)))
        q.action(dict(op='settings',folder=''))
        job=q.waiting.popleft()
        q.active['a']=job
        q.run(job)
        filename=custom/q.history[0]['filename']
        self.assertTrue(filename.is_file())
        filename.rename(self.base/'moved and renamed.mp4')
        again=start()
        self.assertEqual(again.action(dict(op='status'))['destination']['path'],str(self.lib))
        self.assertIn('Queued 0',again.action(batch('a'))['note'])
        self.assertEqual(calls.call_count,1)
        self.assertFalse(self.lib.exists())

    def test_max_name_on_disk(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        maximum=app.os.pathconf(self.base,'PC_NAME_MAX')
        self.assertEqual(q.action(dict(op='status'))['destination']['maxBytes'],maximum)
        for key,metadata,limit in [('a',False,0),('b',False,0),('c',True,0),('d',True,64)]:
            item=row(key)
            item['info']['title']='Long '+'a'*maximum+' [720p]'
            result=self.complete(q,batch(rows=[item],metadata=metadata,nameLimit=limit))
            name=result['filename']
            path=self.lib/name
            self.assertTrue(path.is_file())
            if limit:
                self.assertEqual(len(path.stem.encode()),limit)
            elif metadata:
                self.assertEqual(len(path.with_suffix('.json').name.encode()),maximum)
                self.assertTrue(path.with_suffix('.json').exists())
            else:
                self.assertEqual(len(name.encode()),maximum)
            if key=='b':
                self.assertTrue(name.endswith('[720p] (2).mp4'))
            else:
                self.assertTrue(name.endswith('[720p].mp4'))
        for limit in (-1,1,True,'64'):
            with self.assertRaisesRegex(app.Problem,'nameLimit'):
                q.action(dict(op='settings',nameLimit=limit))

    def test_staging_never_uses_destination_as_an_implicit_fallback(self):
        source = self.base/'source.mp4'
        clip(source)
        self.lib.mkdir()
        root = self.base/'processing'
        root.mkdir()
        paths = []
        def local(job,path,pace):
            paths.append(path)
            shutil.copyfile(source,path)
        q = app.Queue(self.lib,local)
        with patch.dict(os.environ,TMPDIR=str(root)):
            result = self.complete(q,batch('a',diagnostics=True,embeddingMode='off'))
        self.assertEqual(paths[0].parent.parent,root)
        self.assertFalse(paths[0].parent.exists())
        self.assertEqual((self.lib/result['filename']).read_bytes(),source.read_bytes())
        self.assertTrue(any('Temporary processing · TMPDIR' in e for e in q.events))

    def test_staging_denied_before_connecting(self):
        self.lib.mkdir()
        q=app.Queue(self.lib,Mock())
        with patch.object(threading,'Thread'),patch.object(tempfile,'mkdtemp',side_effect=PermissionError('private path')) as make:
            q.action(batch('a',diagnostics=True,temporaryFolder=str(self.base)))
            q.run(q.active['a'])
        make.assert_called_once_with(prefix=app.STAGE_PREFIX,dir=self.base)
        q.fetch.assert_not_called()
        self.assertIn('temporary processing folder',q.failed['a']['state'])
        self.assertNotIn('private path',str(q.events))
        self.assertFalse(any('Connecting' in e for e in q.events))
        self.assertEqual(q.failed['a']['received'],0)
        self.assertNotIn('a',q.records)

    def test_panel_position(self):
        prefs=self.base/'limits.json'
        q=app.Queue(self.lib,prefs=prefs)
        self.assertEqual(q.config['dock'],'float')
        for position in ('left','right','float'):
            q.action(dict(op='settings',dock=position,wide=True))
            again=app.Queue(self.lib,prefs=prefs)
            self.assertEqual(again.action(dict(op='layout')),dict(dock=position,wide=True))
        for bad in ('bottom',True,None):
            with self.assertRaisesRegex(app.Problem,'dock'):
                q.action(dict(op='settings',dock=bad))

    def test_art_resources(self):
        rendered=app.render_script('a'*64)
        available=app.themes(app.ROOT)
        self.assertEqual(set(available),{'professional','oohlala','lololol'})
        for name in available:
            folder=app.ROOT/'art'/name
            icon=base64.b64encode((folder/'icons/icon-48.png').read_bytes()).decode()
            self.assertIn(icon,rendered)
            poster=app.Queue(self.lib).action(dict(op='poster',name=name))
            self.assertEqual(base64.b64decode(poster['png']), (folder/'poster-560.png').read_bytes())
            self.assertNotIn(poster['png'],rendered)
        for name in ('../private/key',None,'unknown'):
            with self.assertRaisesRegex(app.Problem,'Artwork'):
                app.Queue(self.lib).action(dict(op='poster',name=name))

    def test_tab_success_receipt(self):
        source=self.base/'sample.mp4'
        clip(source)
        q=app.Queue(self.lib,lambda j,d,p:shutil.copyfile(source,d))
        token='a'*32
        item=dict(row(),tab=token)
        with patch.object(q,'pump'):
            state=q.action(batch(rows=[item]))
            ticket=state['watch'][token]
            request=dict(op='tabState',ticket=ticket,tab=token,id='a')
            self.assertEqual(q.action(request),dict(state='waiting'))
            self.assertEqual(q.action(dict(op='tabState',id='a')),dict(saved=False,minimum=720,queued=True))
            self.assertFalse(q.action(batch(rows=[item]))['watch'])
            job=q.waiting.popleft()
            q.active['a']=job
            self.assertEqual(q.action(request),dict(state='active'))
            q.run(job)
        self.assertEqual(q.action(request),dict(state='saved'))
        self.assertEqual(q.action(dict(op='tabState',id='a')),dict(saved=True,minimum=720,queued=False))
        self.assertFalse(q.action(batch(rows=[item]))['watch'])
        for changes in [dict(tab='b'*32),dict(id='b'),dict(ticket='wrong')]:
            self.assertEqual(q.action(dict(request,**changes)),dict(state='ended'))
        self.assertNotIn(token,json.dumps(q.action(dict(op='status'))))
        with self.assertRaisesRegex(app.Problem,'tab reference'):
            q.action(batch(rows=[dict(row('b'),tab='bogus')]))

    def test_tab_no_watch_without_opt_in(self):
        with patch.object(app.Queue,'pump'):
            q=app.Queue(self.lib)
            first=q.action(batch('a'))
            self.assertFalse(first['watch'])
            self.assertIsNone(q.waiting[0]['tab'])
            linked=q.action(batch(rows=[dict(row('b'),tab='a'*32)]))
            ticket=linked['watch']['a'*32]
            q.action(dict(op='cancel',id='b',ticket=ticket))
            retry=q.action(dict(op='retry',id='b',ticket=ticket,closeSaved=False))
            self.assertFalse(retry['watch'])
            self.assertIsNone(q.waiting[-1]['tab'])
            self.assertEqual(q.action(dict(op='tabState',id='b',tab='a'*32,ticket=ticket)),dict(state='ended'))

    def test_tab_failure_and_retry(self):
        token='a'*32
        q=app.Queue(self.lib,Mock(side_effect=app.Problem('Network timeout')))
        with patch.object(q,'pump'):
            state=q.action(batch(rows=[dict(row(),tab=token)]))
            ticket=state['watch'][token]
            job=q.waiting.popleft()
            q.active['a']=job
            q.run(job)
            request=dict(op='tabState',id='a',ticket=ticket,tab=token)
            self.assertEqual(q.action(request),dict(state='ended'))
            source=self.base/'sample.mp4'
            clip(source)
            q.fetch=lambda j,d,p:shutil.copyfile(source,d)
            retried=q.action(dict(op='retry',id='a',ticket=ticket,closeSaved=True))
            retry_ticket=retried['watch'][token]
            self.assertNotEqual(retry_ticket,ticket)
            job=q.waiting.popleft()
            q.active['a']=job
            q.run(job)
        self.assertEqual(q.action(request),dict(state='ended'))
        self.assertEqual(q.action(dict(request,ticket=retry_ticket)),dict(state='saved'))
        self.assertEqual(len(q.receipts),1)

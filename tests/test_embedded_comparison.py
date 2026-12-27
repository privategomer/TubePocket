import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import pocket


SOURCE = 'src'+'a'*61
ROW = dict(id='Example',title='Sample',author='Writer')
TAG = dict(version=1,id='Example',sourceId=SOURCE,measuredWidth=1280,measuredHeight=720,
           selectedHeight=1080,verifiedQuality=720)


def document(data=TAG,width=1280,height=720):
    return dict(streams=[dict(width=width,height=height)],format=dict(tags={
        pocket.STRUCTURED_TAG.upper():json.dumps(data),'TITLE':'sample','Artist':'Writer'}))


class EmbeddedComparison(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base/'Archive'
        self.root.mkdir()
        self.q = pocket.Queue(self.base/'Output')
        self.edit(add=True)
        self.file = self.root/'Renamed.mp4'
        self.file.write_bytes(b'fixture')

    def edit(self,**changes):
        return self.q.action(dict(op='comparisonFolder',path=str(self.root),approved=True,
                                  folderVersion=self.q.folder_version,**changes))

    def compare(self,**changes):
        query = dict(op='compareNames',names=[['Sample']],details=[ROW],embedded=[dict(sourceId=SOURCE)],
                     folderVersion=self.q.folder_version)
        return self.q.action(dict(query,**changes))

    def test_evidence(self):
        def keys(**changes):
            return pocket.embedded_keys(document(dict(TAG,**changes)))
        exact = ('embedded-exact','Example',SOURCE,720)
        self.assertIn(exact,keys(selectedHeight=None))
        self.assertIn(exact,pocket.embedded_keys(document(dict(TAG,measuredWidth=720,measuredHeight=1280,
                                                    selectedHeight=720),720,1280)))
        for change in [dict(version=True),dict(version=2),dict(multiple=True),dict(multiple=0),
                       dict(measuredWidth=1279),dict(measuredHeight=480),dict(verifiedQuality=1080),
                       dict(sourceId='foreign'),dict(sourcePage='https://example.org/page'),
                       dict(originalPage=None),dict(id=[]),dict(selectedHeight='720'),dict(selectedHeight=True)]:
            with self.subTest(change=change):
                self.assertFalse(any(k[0]=='embedded-exact' for k in keys(**change)))
                self.assertIn(('embedded-title','sample','writer'),keys(**change))

    def test_malformed(self):
        for raw in ['{','{"version":1,"version":2}', json.dumps(dict(TAG,extra=float('nan'))),
                    json.dumps(dict(TAG,padding='x'*128*1024))]:
            doc = document()
            doc['format']['tags'][pocket.STRUCTURED_TAG.upper()] = raw
            with self.assertRaises(ValueError):
                pocket.embedded_keys(doc)
        doc = document()
        doc['format']['tags'][pocket.STRUCTURED_TAG] = json.dumps(TAG)
        with self.assertRaises(ValueError):
            pocket.embedded_keys(doc)

    def test_settings_and_no_candidates(self):
        self.assertTrue(self.q.action(dict(op='status'))['embeddedComparison'])
        with patch.object(pocket,'probe_embedded',side_effect=AssertionError):
            self.assertEqual(self.compare()['states'],[])
            self.edit(option='embedded',enabled=True)
            version = self.q.folder_version
            self.edit(option='embedded',enabled=True)
            self.assertEqual(self.q.folder_version,version)
            self.assertEqual(self.compare(names=[],details=[],embedded=[],refresh=True)['states'],[])
            self.assertEqual(self.q.action(dict(op='compareNames',names=[],refresh=True))['states'],['checked'])
            self.edit(option='embedded',enabled=False)
            self.assertFalse(self.q.config['compareOptions'])

    def test_cache_and_decisions(self):
        self.edit(option='embedded',enabled=True)
        with patch.object(pocket,'probe_embedded',return_value=pocket.embedded_keys(document())) as probe:
            for _ in range(2):
                self.assertEqual(self.compare()['embedded'],[dict(root=0,quality=720)])
            for changes in [dict(embedded=[dict(sourceId=SOURCE,multiple=True)]),
                            dict(embedded=[dict(sourceId='src'+'b'*61)]),
                            dict(details=[dict(id='Other')]),dict(details=[dict(title='SAMPLE',author='WRITER')],embedded=[{}])]:
                self.assertEqual(self.compare(**changes)['embedded'],[dict(root=0)])
            self.assertEqual(probe.call_count,1)
            self.file.write_bytes(b'changed')
            self.compare()
            replacement=self.base/'replacement'
            replacement.write_bytes(self.file.read_bytes())
            os.utime(replacement,ns=(0,self.file.stat().st_mtime_ns))
            replacement.replace(self.file)
            self.compare()
            self.assertEqual(probe.call_count,3)
            self.edit(option='embedded',enabled=False)
            self.edit(option='embedded',enabled=True)
            self.compare()
            self.assertEqual(probe.call_count,4)
            self.file.unlink()
            replacement.write_bytes(b'outside')
            self.file.symlink_to(replacement)
            self.assertEqual(self.compare()['embedded'],[None])
            self.assertEqual(probe.call_count,4)
            self.root.rename(self.base/'Old')
            self.root.mkdir()
            self.assertEqual(self.compare()['states'],['changed'])

    def test_cache_hit_reopens_and_rechecks(self):
        self.edit(option='embedded',enabled=True)
        with patch.object(pocket,'probe_embedded',return_value=pocket.embedded_keys(document())) as probe:
            self.compare()
            original=os.open
            def denied(name,*args,**kwargs):
                if name==self.file.name:
                    raise PermissionError
                return original(name,*args,**kwargs)
            with patch.object(os,'open',side_effect=denied):
                report=self.compare()
                self.assertEqual(report['embedded'],[None])
                self.assertEqual(report['states'],['partial-permission'])
            self.assertEqual(probe.call_count,1)

    def test_scan_bounds_apply_to_embedded_pass(self):
        self.edit(option='embedded',enabled=True)
        self.edit(option='subfolders',enabled=True)
        child=self.root/'Child'
        child.mkdir()
        self.file.rename(child/self.file.name)
        self.q.action(dict(op='settings',scanDepth=0,scanEntries=1))
        with patch.object(pocket,'probe_embedded',return_value=pocket.embedded_keys(document())) as probe:
            before=self.compare()
            self.assertEqual((before['embedded'],before['limits']),([None],[['scanDepth']]))
            self.q.action(dict(op='settings',scanDepth=1))
            report=self.compare()
            self.assertEqual((report['embedded'],report['limits']),([None],[['scanEntries']]))
            with self.assertRaisesRegex(pocket.Problem,'changed'):
                self.compare(folderVersion=before['folderVersion'])
            self.q.action(dict(op='settings',scanEntries=2))
            for _ in range(2):
                self.assertEqual(self.compare()['embedded'],[dict(root=0,quality=720)])
            self.assertEqual(probe.call_count,1)
            self.q.action(dict(op='settings',scanEntries=3))
            self.assertEqual(self.compare()['embedded'],[dict(root=0,quality=720)])
            self.assertEqual(probe.call_count,1)

    def test_live_probe_owns_slot(self):
        self.edit(option='embedded',enabled=True)
        held=[]
        def probe(fd,check):
            try:
                for _ in range(2):
                    held.append(pocket.EMBEDDED_PROBES.acquire(blocking=False))
                self.assertEqual(held,[True,False])
                return set()
            finally:
                for acquired in held:
                    if acquired:
                        pocket.EMBEDDED_PROBES.release()
        with patch.object(pocket,'probe_embedded',side_effect=probe):
            self.assertEqual(self.compare()['states'],['checked'])
        self.assertEqual(len(held),2)

    def test_failed_probe_expires(self):
        self.edit(option='embedded',enabled=True)
        with patch.object(pocket.time,'monotonic',return_value=100) as clock, \
             patch.object(pocket,'probe_embedded',side_effect=[ValueError(),pocket.embedded_keys(document())]) as probe:
            self.assertEqual(self.compare()['states'],['incomplete'])
            clock.return_value=101
            self.assertEqual(self.compare()['states'],['incomplete'])
            clock.return_value=103
            self.assertEqual(self.compare()['embedded'],[dict(root=0,quality=720)])
            self.assertEqual(probe.call_count,2)

    def test_full_pass_opens_every_eligible_file_safely(self):
        self.edit(option='embedded',enabled=True)
        for i in range(128):
            (self.root/f'{i}.mp4').write_bytes(b'x')
        with patch.object(pocket,'probe_embedded',return_value=set()) as probe, \
             patch.object(pocket.os,'open',wraps=os.open) as opened:
            report = self.compare()
            while not report['progress'][0]['complete']:
                report = self.compare()
            self.assertEqual(report['states'],['checked'])
            self.assertEqual(probe.call_count,129)
            media_opens = [call for call in opened.call_args_list if not call.args[1] & os.O_DIRECTORY]
            self.assertEqual(len(media_opens),129)
            self.assertTrue(all(call.kwargs.get('dir_fd') is not None and call.args[1] & os.O_NOFOLLOW
                                for call in media_opens))
            self.assertEqual(self.compare()['states'],['checked'])
            self.assertEqual(probe.call_count,129)

    def test_late_file_and_scope(self):
        self.edit(option='embedded',enabled=True)
        def change(fd,check):
            self.file.rename(self.base/'old')
            self.file.write_bytes(b'replacement')
            return pocket.embedded_keys(document())
        with patch.object(pocket,'probe_embedded',side_effect=change):
            self.assertEqual(self.compare()['embedded'],[None])
        def revoke(fd,check):
            self.edit(add=False)
            return pocket.embedded_keys(document())
        with patch.object(pocket,'probe_embedded',side_effect=revoke),self.assertRaisesRegex(pocket.Problem,'changed'):
            self.compare()

    def test_stalled_root_preserves_healthy_result(self):
        self.edit(option='embedded',enabled=True)
        other=self.base/'Healthy'
        other.mkdir()
        (other/'Other.mp4').write_bytes(b'healthy')
        base=dict(op='comparisonFolder',path=str(other),approved=True)
        self.q.action(dict(base,add=True))
        self.q.action(dict(base,option='embedded',enabled=True,folderVersion=self.q.folder_version))
        release=threading.Event()
        finished=threading.Event()
        def stall(fd,check):
            if os.read(fd,7)==b'fixture':
                try:
                    release.wait(5)
                    check()
                finally:
                    finished.set()
            return pocket.embedded_keys(document())
        with patch.object(pocket,'probe_embedded',side_effect=stall),patch.object(pocket,'INDEX_RESPONSE_SECONDS',.12):
            try:
                report=self.compare()
                self.assertEqual(report['states'],['indexing','checked'])
                self.assertEqual(report['embedded'],[dict(root=1,quality=720)])
                healthy=self.q.folder_runs['embedded',str(other)]
                self.assertEqual(self.compare()['states'],['indexing','checked'])
                self.assertIs(self.q.folder_runs['embedded',str(other)],healthy)
            finally:
                release.set()
                self.assertTrue(finished.wait(2))

    def test_process_bounds(self):
        start = subprocess.Popen
        for program,failure in [
                ("import sys,time; sys.stdout.buffer.write(b'x'*300000); sys.stdout.flush(); time.sleep(20)",ValueError),
                ("import time; time.sleep(20)",TimeoutError)]:
            children = []
            def synthetic(argv,**options):
                self.assertEqual(argv[0],'/usr/bin/ffprobe')
                self.assertEqual(argv[argv.index('-protocol_whitelist')+1],'fd')
                self.assertIn('-nofind_stream_info',argv)
                self.assertEqual(argv[-1],'fd:')
                self.assertEqual(options['stdin'],file.fileno())
                child = start([sys.executable,'-c',program],**options)
                children.append(child)
                return child
            with self.file.open('rb') as file, patch.object(subprocess,'Popen',side_effect=synthetic):
                with self.assertRaises(failure):
                    pocket.probe_embedded(file.fileno(),lambda:None)
            self.assertLess(children[0].returncode,0)

    def test_global_probe_slots(self):
        acquired = []
        try:
            for _ in range(3):
                acquired.append(pocket.EMBEDDED_PROBES.acquire(blocking=False))
            self.assertEqual(acquired,[True,True,False])
        finally:
            for slot in acquired:
                if slot:
                    pocket.EMBEDDED_PROBES.release()

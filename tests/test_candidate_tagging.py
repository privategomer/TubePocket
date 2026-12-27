"""Existing-file writes use disposable, synthetic media only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pocket
from discovery import HOSTS


def page_info(page=f'https://www.{HOSTS["ph"]}/view_video.php?viewkey=fixture123'):
    digest=hashlib.sha256((page+'\n').encode()).hexdigest()[:61]
    return dict(title='Example',author='Fixture Writer',tags=['One','Two'],heights=[1080],
                id='web'+digest,sourceId='src'+digest,sourcePage=page)


def sample(path):
    codec,audio=('libvpx-vp9','libopus') if path.suffix=='.webm' else ('libx264','aac')
    subprocess.run(['/usr/bin/ffmpeg','-v','error','-f','lavfi','-i','color=s=1280x720:r=4',
                    '-f','lavfi','-i','sine=frequency=440','-t','1','-threads','1','-c:v',codec,
                    '-c:a',audio,'-metadata','title=Original','-metadata','album=Preserved',path],check=True)


class CandidateTagging(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.folder=self.root/'Archive'
        self.folder.mkdir()
        self.q=self.queue()
        self.q.action(dict(op='settings',rights=True))
        folder=dict(op='comparisonFolder',path=str(self.folder),approved=True)
        self.q.action(dict(folder,add=True))
        self.q.action(dict(folder,option='embedded',enabled=True,folderVersion=self.q.folder_version))
        self.info=page_info()
        self.query=dict(op='compareNames',names=[['Example']],details=[dict(id=self.info['id'],title='Example')],
                        includeCandidates=True,refresh=True)

    def queue(self):
        return pocket.Queue(self.root/'Downloads',prefs=self.root/'prefs.json')

    def request(self,path):
        candidates=self.q.action(self.query)['candidates'][0]
        token=next(c['token'] for c in candidates if c['path']==str(path))
        return dict(op='tagCandidate',token=token,info=self.info,folderVersion=self.q.folder_version,
                    exportSource=self.q.config['exportSource'],approved=True,version=3)

    def test_verified_media_survives_rename_and_restart(self):
        for ext in ('mkv','mp4','m4v','webm'):
            with self.subTest(ext=ext):
                self.q.action(dict(op='settings',exportSource=ext=='webm'))
                path=self.folder/('Example.'+ext)
                sample(path)
                path.chmod(0o640)
                original=pocket.stream_layout(path)
                request=self.request(path)
                self.assertEqual(self.q.action(request),dict(quality=720,changed=True))
                self.assertEqual(list(self.folder.iterdir()),[path])
                self.assertEqual(path.stat().st_mode & 0o777,0o640)
                self.assertEqual(original,pocket.stream_layout(path))
                tags=pocket.container_tags(path,['title','album','keywords',pocket.STRUCTURED_TAG])
                self.assertEqual((tags['title'],tags['album'],tags['keywords']),('Original','Preserved','One, Two'))
                data=json.loads(tags[pocket.STRUCTURED_TAG])
                self.assertEqual(data['verifiedQuality'],720)
                self.assertEqual(data['author'],'Fixture Writer')
                self.assertEqual(data.get('sourcePage'),self.info['sourcePage'] if ext=='webm' else None)
                stamp=path.stat().st_mtime_ns
                self.assertFalse(self.q.action(self.request(path))['changed'])
                self.assertEqual(path.stat().st_mtime_ns,stamp)
                with self.assertRaises(pocket.Problem):
                    self.q.action(dict(self.request(path),info=page_info('https://example.org/different')))
                renamed=path.rename(path.with_stem('Renamed'))
                q=self.queue()
                result=q.action(dict(self.query,folderVersion=q.folder_version,includeCandidates=False,
                                     embedded=[dict(sourceId=self.info['sourceId'])]))
                self.assertEqual(result['embedded'],[dict(root=0,quality=720)])
                self.assertFalse(q.history or q.records)
                renamed.unlink()

    def test_refusals_and_failure_cleanup(self):
        path=self.folder/'Example.mkv'
        sample(path)
        before=path.read_bytes()
        request=self.request(path)
        for changes in [dict(approved=False),dict(version=2),dict(exportSource=True),dict(path=str(path)),
                        dict(folderVersion='stale'),dict(token='invalid'),dict(info=dict(self.info,multiple=True)),
                        dict(info=dict(self.info,sourcePage='https://example.org/private?token=secret'))]:
            with self.subTest(change=changes), self.assertRaises(pocket.Problem):
                self.q.action(dict(request,**changes))
        with patch.object(pocket,'probe_embedded',return_value=set()), self.assertRaises(pocket.Problem):
            self.q.action(request)
        real=pocket.candidate_streams
        def changed_media(fd,*args):
            return real(fd,*args) if args else b'different encoded audio'
        with patch.object(pocket,'candidate_streams',side_effect=changed_media), self.assertRaises(pocket.Problem):
            self.q.action(request)
        with patch.object(os,'replace',side_effect=PermissionError), self.assertRaises(pocket.Problem):
            self.q.action(request)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(list(self.folder.iterdir()),[path])
        other=self.folder/'Other.mkv'
        os.link(path,other)
        with self.assertRaises(pocket.Problem):
            self.q.action(self.request(path))
        other.unlink()
        path.with_suffix('.json').write_text('{}')
        with self.assertRaises(pocket.Problem):
            self.q.action(self.request(path))
        self.assertEqual(path.read_bytes(),before)

    def test_expiry_and_revoked_export(self):
        path=self.folder/'Example.mkv'
        path.write_bytes(b'preserved')
        self.q.action(dict(op='settings',exportSource=True))
        request=self.request(path)
        with patch.object(self.q,'monotonic',return_value=self.q.name_cache[0]), self.assertRaises(pocket.Problem):
            self.q.action(request)
        def revoke(*args):
            self.q.action(dict(op='settings',exportSource=False))
            self.q.action(dict(op='settings',exportSource=True))
            return 720,True
        with patch.object(pocket,'tag_copy',side_effect=revoke),self.assertRaises(pocket.Problem):
            self.q.action(request)
        self.assertEqual(path.read_bytes(),b'preserved')
        self.assertEqual(list(self.folder.iterdir()),[path])

    def test_changed_while_tagging(self):
        path=self.folder/'Example.mkv'
        sample(path)
        request=self.request(path)
        def changed(*args):
            path.write_bytes(b'replacement')
            return 720,True
        with patch.object(pocket,'tag_copy',side_effect=changed),self.assertRaises(pocket.Problem):
            self.q.action(request)
        self.assertEqual(path.read_bytes(),b'replacement')
        self.assertEqual(list(self.folder.iterdir()),[path])
        def revoke(*args):
            self.q.action(dict(op='settings',rights=False))
            return 720,True
        with patch.object(pocket,'tag_copy',side_effect=revoke),self.assertRaises(pocket.Problem):
            self.q.action(self.request(path))
        self.assertEqual(path.read_bytes(),b'replacement')
        self.assertEqual(list(self.folder.iterdir()),[path])

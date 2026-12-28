import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import pocket
from test_candidate_tagging import page_info


class DuplicateCandidates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/'Archive'
        self.parent = self.root/'Nested'
        self.parent.mkdir(parents=True)
        self.other = self.base/'Other'
        self.other.mkdir()
        self.now = 0
        self.queue = pocket.Queue(self.base/'Output',monotonic=lambda:self.now)
        self.edit(add=True)
        self.edit(option='subfolders',enabled=True)
        self.edit(option='metadata',enabled=True)
        self.edit(path=str(self.other),add=True)
        self.info = dict(site='example.org',id='Clip',title='Clip',author='Writer')
        self.renamed = self.parent/'Renamed.mp4'
        self.renamed.write_bytes(b'media')
        self.sidecar = self.renamed.with_suffix('.json')
        self.sidecar.write_text(pocket.sidecar(dict(info=self.info,height=720),dict(bytes=5)))
        self.named = self.root/'Clip.mp4'
        self.named.write_bytes(b'media')
        self.numbered = self.other/'Clip (2).mkv'
        self.numbered.write_bytes(b'media')
        self.query = dict(op='compareNames',names=[['Clip']],details=[self.info])
        self.opener = Mock()
        self.opener.return_value.wait.return_value = 0
        mock = patch.object(self.queue,'start_folder_opener',self.opener)
        mock.start()
        self.addCleanup(mock.stop)

    def edit(self,**changes):
        args = dict(op='comparisonFolder',path=str(self.root),approved=True,
                    folderVersion=self.queue.folder_version)
        return self.queue.action(dict(args,**changes))

    def report(self,**changes):
        return self.queue.action(dict(self.query,includeCandidates=True,**changes))

    def command(self,report,path=None):
        path = self.renamed if path is None else path
        hit = next(hit for hit in report['candidates'][0] if hit['path']==str(path))
        return dict(op='openCandidateFolder',token=hit['token'])

    def assert_stale(self,data):
        with self.assertRaisesRegex(pocket.Problem,'changed or expired'):
            self.queue.action(data)

    def test_upgrade_scope_revoked_while_checking_paths(self):
        q = self.queue
        for revoke in [dict(rights=False),dict(scanDepth=q.config['scanDepth']+1)]:
            q.action(dict(op='settings',rights=True))
            info = page_info()
            token = self.command(self.report(refresh=True))['token']
            with patch.object(pocket,'read_copy',return_value=({'quality':720,'blocked':''},[],{})):
                q.action(dict(op='inspectCandidate',info=info,version=3,folderVersion=q.folder_version,token=token))
            row = dict(info=info,fixedQuality=True,best=dict(height=1080,ext='mp4',url='https://example.org/fixture.mp4'))
            data = dict(op='upgrade',approved=True,version=3,folderVersion=q.folder_version,rows=[row],
                        destination=str(q.library),upgrade=dict(id=info['id'],sourceId=info['sourceId'],
                        approved=True,height=1080,remove=True,tokens=[token]))
            with self.subTest(revoke=revoke),patch.object(q,'recheck_upgrade_paths',
                    side_effect=lambda job:q.action(dict(op='settings',**revoke))),self.assertRaises(pocket.Problem) as err:
                q.action(data)
            self.assertEqual(err.exception.issue.get('reason'),'review_scope_changed')
            self.assertFalse(q.waiting)

    def test_older_filename_with_author_and_truncated_title_is_only_a_hint(self):
        self.edit(option='metadata',enabled=False)
        author='Fixture Writer'
        title='A long walk through the northern mountains, just before the first snowfall'
        short='A long walk through the northern mountains just bef'
        path=self.parent/(author+' '+short+'.mkv')
        path.write_bytes(b'media')
        query=dict(names=[[author+'-'+title+' 2024-03-02 [1080p]',title]],
                   details=[dict(title=title,author=author)])
        report=self.report(**query)
        self.assertEqual((report['matches'],report['reasons']),([0],['name']))
        candidate,=report['candidates'][0]
        self.assertEqual((candidate['path'],candidate['evidence']),(str(path),['name']))
        self.assertNotIn('quality',candidate)
        self.assertFalse(self.queue.records)
        self.queue.action(self.command(report,path))
        self.opener.assert_called_once_with(str(self.parent))
        with patch.object(pocket.os,'scandir',side_effect=AssertionError):
            self.assertEqual(self.report(**query)['candidates'],report['candidates'])
            for change in [dict(author='Another Writer'),dict(title=title.replace('northern','southern')),
                           dict(title=title.replace('before','beside')),dict(title=title+' and many more adventures')]:
                other=dict(query['details'][0],**change)
                self.assertEqual(self.report(names=[[other['title']]],details=[other])['matches'],[None])

    def test_filename_hints_preserve_words_numbers_and_exact_match_priority(self):
        prefix='A long walk through the northern mountains in winter'
        title=prefix+' part 12'
        for stem in [prefix+' part 1',prefix+' part 2','A long walk','A walk long through the northern mountains',
                     'A long walk through the northern mountain trail']:
            (self.root/(stem+'.mkv')).write_bytes(b'media')
        similar=self.root/(prefix.replace(' ','_')+'-part.12.mkv')
        exact=self.other/(title+'.mp4')
        for path in [similar,exact]:
            path.write_bytes(b'media')
        result=self.report(names=[[title]],details=[dict(title=title)])
        self.assertEqual(result['matches'],[1])
        self.assertEqual([hit['path'] for hit in result['candidates'][0]],[str(exact),str(similar)])

    def test_actual_paths_evidence_and_open_preexisting_hard_link(self):
        os.link(self.renamed,self.base/'Additional directory entry.mp4')
        prior = self.queue.action(self.query)
        self.assertEqual((prior['matches'],prior['reasons']),([0],['source']))
        self.assertNotIn('candidates',prior)
        report = self.report()
        self.assertEqual((report['matches'],report['reasons']),([0],['source']))
        self.assertEqual({hit['path']:hit['evidence'] for hit in report['candidates'][0]},
                         {str(self.renamed):['source','title'],str(self.named):['name'],
                          str(self.numbered):['name']})
        self.assertEqual(report['candidateOverflow'],[False])
        self.queue.action(self.command(report))
        self.opener.assert_called_once_with(str(self.parent))

    def test_file_sidecar_and_parent_changes_never_open(self):
        command = self.command(self.report())
        original = self.renamed.rename(self.base/'Original.mp4')
        self.assert_stale(command)
        self.renamed.write_bytes(original.read_bytes())
        os.utime(self.renamed,ns=(0,original.stat().st_mtime_ns))
        self.assert_stale(command)
        command = self.command(self.report(refresh=True))
        sidecar = self.sidecar.read_text()
        self.sidecar.unlink()
        self.assert_stale(command)
        self.sidecar.write_text(sidecar)
        command = self.command(self.report(refresh=True))
        self.renamed.unlink()
        self.renamed.symlink_to(original)
        self.assert_stale(command)
        self.renamed.unlink()
        self.renamed.write_bytes(b'media')
        command = self.command(self.report(refresh=True))
        away = self.parent.rename(self.base/'Away')
        self.parent.symlink_to(away,target_is_directory=True)
        self.assert_stale(command)
        self.parent.unlink()
        self.parent.mkdir()
        self.renamed.write_bytes(b'media')
        self.sidecar.write_text(sidecar)
        self.assert_stale(command)
        self.opener.assert_not_called()

    def test_replaced_parent_with_same_media_is_rejected(self):
        replacement = self.base/'Replacement'
        replacement.mkdir()
        os.link(self.renamed,replacement/self.renamed.name)
        os.link(self.sidecar,replacement/self.sidecar.name)
        command = self.command(self.report())
        files = (self.renamed,self.sidecar)
        before = [pocket.file_stamp(path.stat()) for path in files]
        original = pocket.folder_identity(self.parent.stat())
        self.parent.rename(self.base/'Away')
        replacement.rename(self.parent)
        self.assertEqual([pocket.file_stamp(path.stat()) for path in files],before)
        self.assertNotEqual(pocket.folder_identity(self.parent.stat()),original)
        self.assert_stale(command)
        self.opener.assert_not_called()

    def test_scope_and_unknown_or_expired_tokens_never_open(self):
        report = self.report()
        command = self.command(report)
        self.assert_stale(dict(command,path=str(self.parent)))
        self.assert_stale(dict(command,token='0'*32))
        refresh = self.report(refresh=True)
        self.assertNotEqual(report['candidateScan'],refresh['candidateScan'])
        self.assert_stale(command)
        command = self.command(refresh)
        self.edit(option='metadata',enabled=False)
        self.edit(option='metadata',enabled=True)
        self.assert_stale(command)
        command = self.command(self.report())
        self.now = pocket.COMPARE_SECONDS
        self.assert_stale(command)
        self.opener.assert_not_called()
        # Recheck the scan after filesystem validation, before the desktop call.
        command = self.command(self.report())
        verify = pocket.verified_candidate_parent
        def revoke(*args):
            path = verify(*args)
            self.edit(add=False)
            return path
        with patch.object(pocket,'verified_candidate_parent',side_effect=revoke):
            self.assert_stale(command)
        self.opener.assert_not_called()

    def test_embedded_paths_keep_individual_evidence_and_quality(self):
        self.edit(option='embedded',enabled=True)
        source = 'src'+'a'*61
        exact = {('embedded-id','Clip'),('embedded-source',source),('embedded-exact','Clip',source,720)}
        title = {('embedded-title','clip','writer')}
        basic = self.report()
        scan = basic['candidateScan']
        def probe(fd,check):
            return exact if os.path.samestat(os.fstat(fd),self.renamed.stat()) else title
        query = dict(self.query,embedded=[dict(sourceId=source)],folderVersion=self.queue.folder_version)
        with patch.object(pocket,'probe_embedded',side_effect=probe):
            prior = self.queue.action(query)
            self.assertEqual(prior['embedded'],[dict(root=0,quality=720)])
            self.assertNotIn('candidates',prior)
            report = self.queue.action(dict(query,includeCandidates=True,candidateScan=scan))
            evidence = {hit['path']:(set(hit['evidence']),hit.get('quality')) for hit in report['candidates'][0]}
            self.assertEqual(evidence,{str(self.renamed):({'embedded-id','embedded-source','embedded-exact'},720),
                                      str(self.named):({'embedded-title'},None)})
            self.assertEqual(self.command(report),self.command(basic))
            self.queue.action(self.command(report))
            self.opener.assert_called_once_with(str(self.parent))
            replacement = self.base/'New media'
            replacement.write_bytes(b'media')
            replacement.replace(self.renamed)
            latest = self.queue.action(dict(query,includeCandidates=True,candidateScan=scan))
            self.assertNotEqual(self.command(latest),self.command(basic))
            self.assert_stale(self.command(basic))
            self.report(refresh=True)
            with self.assertRaisesRegex(pocket.Problem,'Comparison check changed'):
                self.queue.action(dict(query,includeCandidates=True,candidateScan=scan))
            self.assert_stale(self.command(report))
            self.opener.assert_called_once()

    def test_candidate_bounds_preserve_basic_decision(self):
        for i in range(12):
            (self.root/f'Clip ({i}).mp4').write_bytes(b'media')
        report = self.report()
        self.assertEqual((report['matches'],report['reasons']),([0],['source']))
        self.assertEqual(len(report['candidates'][0]),8)
        self.assertEqual(report['candidateOverflow'],[True])
        with patch.object(pocket,'CANDIDATE_RESPONSE_BYTES',1):
            report = self.report()
        self.assertEqual((report['matches'],report['candidates'],report['candidateOverflow']),([0],[[]],[True]))

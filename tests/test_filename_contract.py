import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pocket
from test_pocket import row


FIXTURES = json.loads(Path(__file__).with_name('filename_contract.txt').read_text())


class FilenameContract(unittest.TestCase):
    def test_shared_patterns(self):
        for case in FIXTURES['valid']:
            with self.subTest(name=case['name']):
                pattern = pocket.validate_pattern(case['pattern'])
                job = dict(pattern=pattern, info=pocket.page_metadata(case['info']))
                self.assertEqual(pocket.stem_for(job, dict(height=1080), case.get('limit')),
                                 case['stem'])

    def test_invalid_edit_keeps_saved_pattern(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefs = root/'settings.json'
            queue = pocket.Queue(root/'Output', prefs=prefs)
            saved = '{title}{? ({date})}'
            queue.action(dict(op='settings', pattern=saved))
            for bad in [*FIXTURES['invalid'], '{title}'+'あ'*174]:
                with self.subTest(pattern=bad), self.assertRaisesRegex(pocket.Problem, 'Filename pattern received'):
                    queue.action(dict(op='settings', pattern=bad, nameLimit=64))
            self.assertEqual(queue.config['nameLimit'], 0)
            self.assertEqual(pocket.Queue(root/'Output', prefs=prefs).config['pattern'], saved)

    def test_publish_and_compare_expanded_name_with_collision(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = root/'Output'
            queue = pocket.Queue(library, prefs=root/'settings.json')
            queue.action(dict(op='settings', pattern='{title}{? ({date})}',
                              nameLimit=64, metadata=True))
            item = row()
            item['info']['title'] = '波'*25
            job = pocket.validate(item, queue.config)
            job['location'] = dict(path=str(library))
            stage = root/'stage'
            stage.write_bytes(b'first')
            measured = dict(height=720, bytes=5)
            first = '波'*15+'…'+'波'*5
            numbered = '波'*14+'…'+'波'*5+' (2)'
            with patch.object(pocket.os, 'fpathconf', return_value=69):
                self.assertEqual(queue.publish(job, stage, measured), 'Saved')
                self.assertEqual(job['filename'], first+'.mp4')
                stage.unlink()
                stage.write_bytes(b'second')
                self.assertEqual(queue.publish(job, stage, measured), 'Saved')
                self.assertEqual(job['filename'], numbered+'.mp4')
            self.assertEqual((library/(first+'.mp4')).read_bytes(), b'first')
            self.assertEqual((library/(numbered+'.mp4')).read_bytes(), b'second')
            self.assertTrue((library/(numbered+'.json')).is_file())
            queue.action(dict(op='comparisonFolder', path=str(library), approved=True,
                              folderVersion=queue.folder_version, add=True))
            report = queue.action(dict(op='compareNames', names=[[first]], includeCandidates=True))
            self.assertEqual((report['matches'], report['reasons']), ([0], ['name']))
            self.assertIn(str(library/(first+'.mp4')), [item['path'] for item in report['candidates'][0]])

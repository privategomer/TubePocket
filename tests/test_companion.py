import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class CompanionBuild(unittest.TestCase):
    def test_checkout_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'companion', root / 'companion', ignore=shutil.ignore_patterns('*.zip', '__pycache__'))
            shutil.copy(ROOT / 'pocket.template.js', root)
            shutil.copy(ROOT / 'VERSION', root)
            for version in ((ROOT / 'VERSION').read_text().strip(), '3.14.15'):
                (root / 'VERSION').write_text(version)
                def build():
                    result = subprocess.check_output([sys.executable, root / 'companion/build.py'], text=True)
                    return Path(result.strip())

                archive = build()
                first = archive.read_bytes()
                self.assertEqual(build().read_bytes(), first)
                with zipfile.ZipFile(archive) as files:
                    self.assertCountEqual(files.namelist(), ['manifest.json', 'toolbar.js', 'panel.html',
                                                            'panel.css', 'panel.js', 'locator.js'])
                    manifest = json.loads(files.read('manifest.json'))
                    self.assertEqual(manifest['version'], version)
                    self.assertEqual(manifest['optional_permissions'], ['tabs'])
                    self.assertEqual(manifest['incognito'], 'not_allowed')
                    self.assertEqual(set(manifest), {'name', 'description', 'version', 'manifest_version',
                                                     'optional_permissions', 'incognito', 'browser_action', 'background'})

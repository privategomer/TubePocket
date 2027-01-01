from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

import check_docs
import checks


class Selection(unittest.TestCase):
    def test_categories_and_their_union(self):
        docs = ['README.md', 'SECURITY.md', 'docs/guide.md', 'docs/screens/playlist.png']
        cases = [
            (docs, {'docs'}),
            ([*docs, 'hls.py'], {'docs', 'app', 'installer'}),
            (['tests/test_hls.py'], {'app'}),
            ([*docs, 'packaging/build.py'], {'docs', 'installer'}),
            (['pocket.template.js'], {'app', 'state', 'installer'}),
            (['tests/test_update.py'], {'installer', 'state'}),
            (['tests/state_contract.cjs'], {'app', 'state'}),
            (['engine.py', 'art/one/theme.ini'], {'app', 'state', 'installer'}),
            (['art/one/theme.ini'], {'app', 'installer'}),
            (['VERSION'], checks.ALL),
            (['new-launcher'], checks.ALL),
            (['.github/workflows/offline.yml'], checks.ALL),
            (['tests/checks.py'], checks.ALL),
            (['tests/check_docs.py'], checks.ALL),
            ([], set()),
        ]
        for paths, expected in cases:
            with self.subTest(paths=paths):
                self.assertEqual(checks.categories(paths), expected)

    def test_pr_merge_base_and_complete_push_history_include_rename_source(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            environment = {
                **os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                'GIT_AUTHOR_NAME': 'CI fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
                'GIT_COMMITTER_NAME': 'CI fixture', 'GIT_COMMITTER_EMAIL': 'fixture@example.invalid',
                'GIT_AUTHOR_DATE': '2026-01-01T00:00:00Z', 'GIT_COMMITTER_DATE': '2026-01-01T00:00:00Z',
            }

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, env=environment).decode().strip()

            def commit(message):
                git('add', '--all')
                git('commit', '-qm', message)
                return git('rev-parse', 'HEAD')

            git('init', '-qb', 'base')
            (root/'stable.py').write_text('synthetic file\n')
            common = commit('Common ancestor')
            git('checkout', '-qb', 'topic')
            (root/'docs').mkdir()
            (root/'stable.py').rename(root/'docs/a\nb.md')
            commit('Move updater into documentation')
            (root/'docs/last.md').write_text('# Last commit\n')
            head = commit('Add documentation')
            git('checkout', '-q', 'base')
            (root/'VERSION').write_text('1.10.0\n')
            base = commit('Base-only version change')
            payload = {'pull_request': {'base': {'sha': base}, 'head': {'sha': head}}}
            expected = {'docs', 'installer', 'state'}
            with redirect_stderr(io.StringIO()):
                self.assertEqual(checks.event_categories('pull_request', payload, root=root), expected)
                push = {'ref': 'refs/heads/feature/mixed', 'before': common, 'after': head}
                self.assertEqual(checks.event_categories('push', push, root=root), expected)
            self.assertEqual(set(checks.changed(common, head, root=root)),
                             {'stable.py', 'docs/a\nb.md', 'docs/last.md'})

    def test_release_explicit_new_branch_and_unavailable_diff_select_everything(self):
        with redirect_stderr(io.StringIO()):
            for event, payload in (
                ('workflow_dispatch', {}),
                ('release', {}),
                ('push', {'ref': 'refs/tags/1.10.0'}),
                ('push', {'ref': 'refs/heads/feature/new', 'before': '0' * 40, 'after': 'b' * 40}),
            ):
                with self.subTest(event=event, payload=payload):
                    self.assertEqual(checks.event_categories(event, payload), checks.ALL)
            push = {'ref': 'refs/heads/feature/rewritten', 'before': 'a' * 40, 'after': 'b' * 40}
            with patch.object(checks, 'changed', side_effect=subprocess.CalledProcessError(1, 'git diff')):
                self.assertEqual(checks.event_categories('push', push), checks.ALL)

    def test_docs_run_does_not_touch_media_or_application_commands(self):
        with patch.object(checks, 'run') as command:
            checks.run_selected({'docs'})
        self.assertEqual([call.args[-1] for call in command.call_args_list], ['test_checks.py', 'tests/check_docs.py'])

    def test_state_runs_the_required_js_contract_even_when_removed(self):
        with patch.object(checks, 'run') as command:
            checks.run_selected({'state'})
        self.assertIn(('node', str(checks.ROOT/'tests/state_contract.cjs')),
                      [call.args for call in command.call_args_list])

    def test_full_run_uses_default_smoke_and_pinned_firefox(self):
        archives = Path('fixture-archives')
        with patch.object(checks, 'run') as command, \
             patch.object(checks, 'run_app_browser') as full_browser, \
             patch.object(checks, 'run_pinned_firefox') as pinned:
            checks.run_selected({'app', 'platform'}, firefox_archives=archives)
        full_browser.assert_not_called()
        pinned.assert_called_once_with(archives)
        self.assertTrue(any(call.args[-2:] == ('tests/browser_check.py', '--paired-only')
                            for call in command.call_args_list))

    def test_parallel_versions_only_for_full_coverage(self):
        self.assertEqual(checks.check_matrix(checks.ALL), ['primary', '161.0.1', '162.0.2'])
        for selected in ({'docs'}, {'app', 'state', 'installer'}, {'platform'}, set()):
            self.assertEqual(checks.check_matrix(selected), ['primary'])

    def test_each_browser_runner_verifies_only_its_own_archive(self):
        for version in checks.FIREFOX_RELEASES:
            with self.subTest(version=version), tempfile.TemporaryDirectory() as folder, \
                 patch.object(checks.shutil, 'which', return_value='/fixture/geckodriver'), \
                 patch.object(checks, 'run') as command:
                archive = Path(folder)/f'firefox-{version}.tar.xz'
                archive.write_bytes(b'Incorrect Firefox archive')
                args = ['checks.py', '--pinned-firefox', version, '--firefox-archives', folder]
                with patch.object(checks.sys, 'argv', args), \
                     self.assertRaisesRegex(SystemExit, f'Firefox {version} SHA-512 mismatch'):
                    checks.main()
                command.assert_not_called()

    def test_bad_firefox_archive_stops_before_extraction(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(checks.shutil, 'which', return_value='/fixture/geckodriver'), \
             patch.object(checks, 'run') as command:
            directory = Path(folder)
            version = next(iter(checks.FIREFOX_RELEASES))
            (directory/f'firefox-{version}.tar.xz').write_bytes(b'Incorrect Firefox archive')
            with self.assertRaisesRegex(SystemExit, f'Firefox {version} SHA-512 mismatch'):
                checks.run_pinned_firefox(directory)
        command.assert_not_called()


class Documentation(unittest.TestCase):
    def test_missing_link_anchor_alt_and_damaged_image(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            root = Path(folder).resolve()
            (root/'SECURITY.md').write_text('# Reporting issues\n')
            (root/'screen.png').write_bytes(b'incomplete')
            readme = root/'README.md'
            readme.write_text('[Report](SECURITY.md#reporting-issues)\n')
            self.assertEqual(check_docs.check(root), [])
            readme.write_text('[x](missing.md) [y](SECURITY.md#invalid) ![](screen.png) ![Panel](screen.png)')
            self.assertEqual(len(check_docs.check(root)), 4)

    def test_png_rejects_valid_checksums_over_invalid_pixel_data(self):
        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

        header = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        end = chunk(b'IEND', b'')
        self.assertTrue(check_docs.valid_png(header + chunk(b'IDAT', zlib.compress(b'\x00\x01\x02\x03')) + end))
        self.assertFalse(check_docs.valid_png(header + chunk(b'IDAT', b'broken') + end))
        self.assertFalse(check_docs.valid_png(header + chunk(b'IDAT', zlib.compress(b'\x00\x01')) + end))

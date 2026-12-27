import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock

import firefox_session


BASE_URL = 'https://public.example/video/'
MAGIC = b'mozLz40\0'


def url(name):
    return BASE_URL + name


def tab(name, **attributes):
    return dict(entries=[dict(url=url(name))], index=1, **attributes)


def literal_snapshot(state):
    raw = json.dumps(state).encode()
    token = min(len(raw), 15) << 4
    extra = b''
    if len(raw) >= 15:
        full_bytes, remainder = divmod(len(raw) - 15, 255)
        extra = b'\xff' * full_bytes + bytes([remainder])
    return MAGIC + struct.pack('<I', len(raw)) + bytes([token]) + extra + raw


class FirefoxSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.proc = self.home/'proc'
        self.proc.mkdir()
        self.firefox_root = self.home/'.mozilla/firefox'
        self.profile = self.firefox_root/'open'
        self.profile.mkdir(parents=True)
        (self.firefox_root/'profiles.ini').write_text(
            '[Profile0]\nName=Offline default\nIsRelative=1\nPath=offline\nDefault=1\n'
            '[Profile1]\nName=Open\nIsRelative=1\nPath=open\n',
            encoding='utf-8',
        )
        self.locks = self.proc/'locks'
        self.locks.touch()
        self.eligible = Mock(side_effect=lambda value: value.startswith(BASE_URL))
        self.set_pid(42, self.profile)

    def set_pid(self, pid, profile, *, args=(), executable='firefox', state='S'):
        process = self.proc/str(pid)
        process.mkdir(exist_ok=True)
        (process/'comm').write_text(executable + '\n')
        (process/'stat').write_text(f'{pid} ({executable}) {state} 1 2 3')
        (process/'cmdline').write_bytes(os.fsencode('\0'.join([executable, *args]) + '\0'))
        lock = profile/'.parentlock'
        lock.touch()
        os.utime(lock, ns=(1_000_000_000, 1_000_000_000))
        info = lock.stat()
        with self.locks.open('a') as stream:
            address = f'{os.major(info.st_dev):x}:{os.minor(info.st_dev):x}:{info.st_ino}'
            stream.write(f'1: POSIX ADVISORY WRITE {pid} {address} 0 EOF\n')

    def write(self, value, *, profile=None, name='sessionstore-backups/recovery.jsonlz4', seconds=2):
        path = (profile or self.profile)/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else literal_snapshot(value))
        os.utime(path, ns=(seconds * 1_000_000_000,) * 2)
        return path

    def collect(self):
        return firefox_session.collect(self.home, self.eligible, proc=self.proc)

    def test_collects_only_current_eligible_entries_from_normal_open_tabs(self):
        current = dict(
            index=2, pinned=True, pending=True,
            entries=[
                dict(url=url('back')),
                dict(url=url('current') + '#private-fragment', children=[dict(url=url('child'))]),
                dict(url=url('forward')),
            ],
            userTypedValue=url('typed-address'),
        )
        self.write(dict(
            windows=[
                dict(tabs=[
                    current,
                    tab('discarded', discarded=True, userContextId=3, groupId='active-group'),
                    tab('private-tab', isPrivate=True, userContextId=3, groupId='active-group'),
                    dict(entries=[dict(url=url('no-index'))]),
                    dict(index=1, entries=[dict(url='https://public.example/playlist/excluded')]),
                    dict(index=1, entries=[dict(url='https://elsewhere.example/private')]),
                ], _closedTabs=[dict(state=tab('closed-tab'))]),
                dict(tabs=[tab('background', hidden=True), tab('discarded')]),
                dict(isPrivate=True, tabs=[tab('private-window')]),
                dict(closedAt=123, tabs=[tab('closed-restorable-window')]),
                dict(closedId=5, tabs=[tab('closed-window-id')]),
            ],
            _closedWindows=[dict(tabs=[tab('closed-window')])],
            savedGroups=[dict(tabs=[tab('saved-tab-group')])],
            lastSessionState=dict(windows=[dict(tabs=[tab('previous-session')])]),
            cookies=[dict(host='public.example', value='secret')],
        ))
        got = self.collect()
        self.assertEqual(got['status'], 'ready')
        self.assertEqual(got['urls'], [url(name) for name in ('current', 'discarded', 'no-index', 'background')])
        observed = {call.args[0] for call in self.eligible.call_args_list}
        self.assertEqual(observed, set(got['urls']) | {
            'https://public.example/playlist/excluded', 'https://elsewhere.example/private',
        })
        self.assertEqual(set(got), {'status', 'urls', 'revision'})

    def test_declines_malformed_current_index_and_non_public_url_forms(self):
        invalid = [
            None, True, False, 0, -1, 2, 1.0, '1',
        ]
        tabs = [dict(index=index, entries=[dict(url=url('wrong-index'))]) for index in invalid]
        malformed = [
            None, [], {}, 'http://public.example/video/plain',
            'file:///private', 'https://user:password@public.example/video/auth',
            'https://public.example/video/space here', 'https://public.example/video/line\nfeed',
            'https://public.example/video/back\\slash', 'https://[bad/video/malformed',
            'https://public.example:bad/video/port',
        ]
        tabs.extend(dict(index=1, entries=[dict(url=value)]) for value in malformed)
        tabs.extend([None, [], dict(index=1, entries={'url': url('not-a-list')})])
        tabs.extend([dict(index=1, entries=[None, dict(url=url('not-current'))]), tab('eligible')])
        self.write(dict(windows=[None, [], dict(tabs={}), dict(tabs=tabs)]))
        self.assertEqual(self.collect()['urls'], [url('eligible')])
        self.eligible.assert_called_once_with(url('eligible'))

    def test_prefers_verified_active_profile_over_inactive_default(self):
        inactive = self.firefox_root/'offline'
        self.write(dict(windows=[dict(tabs=[tab('inactive')])]), profile=inactive, seconds=5)
        (inactive/'lock').symlink_to('127.0.0.1:+42')
        (inactive/'.parentlock').touch()
        self.write(dict(windows=[dict(tabs=[tab('active')])]))
        self.assertEqual(self.collect()['urls'], [url('active')])
        self.eligible.assert_called_once_with(url('active'))

    def test_accepts_explicit_unregistered_profile_only_with_its_live_lock(self):
        explicit = self.home/'disposable profile'
        explicit.mkdir()
        self.write(dict(windows=[dict(tabs=[tab('explicit')])]), profile=explicit)
        self.locks.write_text('')
        self.set_pid(50, explicit, args=('-profile', str(explicit)))
        self.assertEqual(self.collect()['urls'], [url('explicit')])
        self.locks.write_text('')
        self.assertEqual(self.collect()['status'], 'no-active-profile')

    def test_rejects_unrelated_process_and_zombie_lock_owners(self):
        self.locks.write_text('')
        self.set_pid(40, self.profile, executable='other')
        self.set_pid(41, self.profile, state='Z')
        self.write(dict(windows=[dict(tabs=[tab('stale')])]))
        self.assertEqual(self.collect(), dict(status='no-active-profile', urls=[], revision=None))
        self.eligible.assert_not_called()

    def test_declines_to_read_when_two_distinct_profiles_are_active(self):
        other = self.firefox_root/'offline'
        other.mkdir()
        self.set_pid(43, other)
        for profile in (other, self.profile):
            self.write(dict(windows=[dict(tabs=[tab(profile.name)])]), profile=profile)
        self.assertEqual(self.collect(), dict(status='ambiguous-profile', urls=[], revision=None))
        self.eligible.assert_not_called()

    def test_identifies_group_profile_from_held_inode_without_profile_registration(self):
        profile = self.firefox_root/'selectable-profile'
        profile.mkdir()
        self.locks.write_text('')
        self.set_pid(43, profile)
        fds = self.proc/'43/fd'
        fds.mkdir()
        (fds/'7').symlink_to(profile/'.parentlock')
        (fds/'8').symlink_to(self.profile/'.parentlock')
        self.write(dict(windows=[dict(tabs=[tab('selected-group-member')])]), profile=profile)
        self.write(dict(windows=[dict(tabs=[tab('unlocked-member')])]))
        self.assertEqual(self.collect()['urls'], [url('selected-group-member')])

    def test_withholds_other_profile_when_a_second_firefox_lock_owner_is_unresolved(self):
        other = self.firefox_root/'unregistered'
        other.mkdir()
        self.set_pid(43, other)
        self.write(dict(windows=[dict(tabs=[tab('first-profile-only')])]))
        self.assertEqual(self.collect(), dict(status='ambiguous-profile', urls=[], revision=None))
        self.eligible.assert_not_called()

    def test_inaccessible_or_previous_checkpoint_never_falls_back_to_restore_files(self):
        state = dict(windows=[dict(tabs=[tab('old')])])
        for name in ('sessionstore.jsonlz4', 'sessionstore-backups/previous.jsonlz4',
                     'sessionstore-backups/recovery.baklz4'):
            self.write(state, name=name, seconds=10)
        unavailable = dict(status='unavailable', urls=[], revision=None)
        self.assertEqual(self.collect(), unavailable)
        self.write(state, seconds=0)
        self.assertEqual(self.collect(), unavailable)
        self.write(b'incomplete')
        self.assertEqual(self.collect(), unavailable)
        self.eligible.assert_not_called()

    def test_does_not_follow_symlink_checkpoint_file_or_directory(self):
        unrelated = self.write(dict(windows=[dict(tabs=[tab('elsewhere')])]),
                               profile=self.home/'elsewhere')
        directory = self.profile/'sessionstore-backups'
        directory.mkdir()
        checkpoint = directory/'recovery.jsonlz4'
        checkpoint.symlink_to(unrelated)
        self.assertEqual(self.collect()['status'], 'unavailable')
        checkpoint.unlink()
        directory.rmdir()
        directory.symlink_to(unrelated.parent)
        self.assertEqual(self.collect()['status'], 'unavailable')
        self.eligible.assert_not_called()

    def test_later_atomic_checkpoint_replaces_stale_addresses_and_revision(self):
        checkpoint = self.write(dict(windows=[dict(tabs=[tab('first'), tab('closed')])]))
        before = self.collect()
        self.assertEqual(before['urls'], [url('first'), url('closed')])
        self.assertEqual(self.collect(), before)
        unrelated_change = dict(windows=[dict(tabs=[
            tab('first'), tab('closed'),
            dict(index=1, entries=[dict(url='https://elsewhere.example/unrelated')]),
        ])])
        self.write(unrelated_change, seconds=3)
        self.assertEqual(self.collect(), before)
        new = self.write(dict(windows=[dict(tabs=[tab('first'), tab('new')])]),
                         name='sessionstore-backups/write.tmp', seconds=4)
        new.replace(checkpoint)
        after = self.collect()
        self.assertEqual(after['urls'], [url('first'), url('new')])
        self.assertNotEqual(after['revision'], before['revision'])
        self.write(dict(windows=[]), seconds=5)
        self.assertEqual(self.collect()['urls'], [])
        self.assertEqual(self.collect()['status'], 'ready')

    def test_reads_lz4_overlapping_extended_match_and_rejects_corrupt_blocks(self):
        prefix = b'{"windows":[],"ignored":"a'
        suffix = b'"}     '
        length = len(prefix) + 22 + len(suffix)
        body = bytes([0xff, len(prefix) - 15]) + prefix + b'\x01\0\x03\x70' + suffix
        self.write(MAGIC + struct.pack('<I', length) + body)
        self.assertEqual(self.collect()['status'], 'ready')
        for malformed in (
            MAGIC + struct.pack('<I', length) + body[:-1],
            MAGIC + struct.pack('<I', length - 1) + body,
            MAGIC + struct.pack('<I', length + 1) + body,
            MAGIC + struct.pack('<I', length) + bytes([0xff, len(prefix) - 15]) + prefix + b'\0\0\x03\x70' + suffix,
            MAGIC + struct.pack('<I', 0xffffffff) + body,
            literal_snapshot(dict(windows={})),
        ):
            with self.subTest(malformed=malformed):
                self.write(malformed)
                self.assertEqual(self.collect()['status'], 'unavailable')


if __name__ == '__main__':
    unittest.main()

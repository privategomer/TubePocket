"""Select and run offline suites using the full Git diff."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ALL = {'docs', 'app', 'state', 'installer', 'platform'}
PLATFORM_IMAGES = ('docker.io/library/ubuntu:26.04', 'docker.io/library/ubuntu:26.10',
                   'registry.fedoraproject.org/fedora:44', 'registry.fedoraproject.org/fedora:45')
FIREFOX_RELEASES = {
    '161.0.1': ('9ef6ccc1b0e4376980ab88a49408924e75d3cafca248becfb8893424c6f025a58d'
                '715bf05f1f5397a4a997059de4c054a3e6490a140bdf4dc8795ec78b26e02a'),
    '162.0.2': ('838bb64bf6d99e525fcff914ee0cbfe3a27c2644299eb1af717a50a6653301abf3f9'
                '2d65c7ec8ef74b9c54c32cb9d01bfdb7eac14c02bc56a6804c6ac79b39aa'),
}
INSTALLER_TESTS = {'test_native', 'test_update', 'test_update_readiness', 'test_stable', 'test_deploy', 'test_engine'}
STATE_TESTS = {
    'test_completed_history', 'test_download_recovery', 'test_engine', 'test_history_quality',
    'test_pocket', 'test_queue_resume', 'test_reliability', 'test_review_contract', 'test_review_recovery',
    'test_stable', 'test_transfer_capacity', 'test_update', 'test_update_readiness', 'test_deploy',
}
STATE_JS = {'review_contract.cjs', 'scheduler_contract.cjs', 'state_contract.cjs', 'tab_contract.cjs'}
POLICY_FILES = {'VERSION', 'tests/checks.py', 'tests/test_checks.py',
                'tests/check_docs.py', 'tests/platform_check.py', 'tests/platform_check.sh'}


def categories(paths):
    selected = set()
    for path in paths:
        stem = Path(path).stem
        if path in POLICY_FILES or path.startswith('.github/'):
            return ALL.copy()
        if path.endswith('.md') or path.startswith('docs/'):
            selected.add('docs')
        elif path in {'LICENSE', 'NOTICE'}:
            selected.update({'installer', 'docs'})
        elif path in {'engine.py', 'pocket.py'}:
            # The helper owns pairing, saved state, activation and atomic queue shutdown.
            selected.update({'installer', 'app', 'state'})
        elif path.startswith('art/'):
            selected.update({'installer', 'app'})
        elif path in {'update.py', 'stable.py', 'deploy.py', 'packaging/launcher.py', 'packaging/assistant.py'}:
            selected.update({'installer', 'state'})
        elif path.startswith('packaging/'):
            selected.add('installer')
        elif path == 'pocket.template.js':
            selected.update({'app', 'state', 'installer'})
        elif path.startswith('tests/') and stem in INSTALLER_TESTS:
            selected.add('installer')
            if stem in STATE_TESTS:
                selected.add('state')
        elif path in {'hls.py', 'discovery.py', 'library_index.py', 'firefox_session.py'}:
            # These modules are also part of the packaged runtime.
            selected.update({'app', 'installer'})
        elif path.startswith('tests/') and (
            Path(path).name.startswith(('test_', 'browser_'))
            or stem.endswith('_contract')
        ):
            selected.add('app')
            if stem in STATE_TESTS or Path(path).name in STATE_JS or path == 'tests/browser_completed.py':
                selected.add('state')
        else:
            # New entry points and policy files require coverage until classified.
            return ALL.copy()
    return selected


def changed(base, head, merge_base=False, *, root=ROOT):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root)

    base = git('rev-parse', '--verify', '--end-of-options', f'{base}^{{commit}}').decode().strip()
    head = git('rev-parse', '--verify', '--end-of-options', f'{head}^{{commit}}').decode().strip()
    if merge_base:
        base = git('merge-base', base, head).decode().strip()
    # A rename must include both sides, including code moved under docs/.
    result = git('diff', '--name-only', '-z', '--no-renames', '--no-ext-diff', base, head, '--')
    return [os.fsdecode(name) for name in result.split(b'\0') if name]


def event_categories(event, payload, *, root=ROOT):
    if event == 'pull_request':
        pull = payload['pull_request']
        base, head = pull['base']['sha'], pull['head']['sha']
    elif event == 'push' and payload['ref'].startswith('refs/heads/'):
        base, head = payload['before'], payload['after']
        if base == '0' * 40:
            print('New branch without a previous revision. Running all checks.', file=sys.stderr)
            return ALL.copy()
    else:
        print('Release or explicit full run. Running all checks.', file=sys.stderr)
        return ALL.copy()
    try:
        paths = changed(base, head, merge_base=event == 'pull_request', root=root)
    except subprocess.CalledProcessError:
        print('Could not read the complete diff. Running all checks.', file=sys.stderr)
        return ALL.copy()
    selected = categories(paths)
    print(f'Selected {", ".join(sorted(selected)) or "no suites"} across {len(paths)} changed paths.',
          file=sys.stderr)
    return selected


def python_modules(suites):
    for path in sorted((ROOT/'tests').glob('test_*.py')):
        name = path.stem
        if name == 'test_checks':
            continue
        normal_suite = 'installer' if name in INSTALLER_TESTS else 'app'
        if normal_suite in suites or ('state' in suites and name in STATE_TESTS):
            yield name


def run_python(suites):
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT/'tests'))
    names = list(python_modules(suites))
    if not names:
        raise SystemExit('No matching Python tests')
    tests = unittest.defaultTestLoader.loadTestsFromNames(names)
    if not unittest.TextTestRunner(verbosity=1).run(tests).wasSuccessful():
        raise SystemExit(1)


def run(*command):
    subprocess.run(command, cwd=ROOT, check=True)


def check_matrix(selected):
    # Keep ordinary runs on one runner. Full runs isolate each browser version.
    return ['primary', *FIREFOX_RELEASES] if {'app', 'platform'} <= selected else ['primary']


def run_pinned_firefox(archives=None, release='all'):
    driver = shutil.which('geckodriver')
    if driver is None:
        raise SystemExit('Install geckodriver before running the pinned Firefox checks.')
    versions = FIREFOX_RELEASES if release == 'all' else [release]
    for version in versions:
        expected = FIREFOX_RELEASES[version]
        filename = f'firefox-{version}.tar.xz'
        with tempfile.TemporaryDirectory(prefix='tube-ci-firefox-') as directory:
            scratch = Path(directory)
            archive = archives/filename if archives else scratch/filename
            if archives is None:
                url = f'https://archive.mozilla.org/pub/firefox/releases/{version}/linux-x86_64/en-US/{filename}'
                run('curl', '--fail', '--silent', '--show-error', '--location', '--retry', '2',
                    '--max-time', '180', '--proto', '=https', '--proto-redir', '=https',
                    '--output', str(archive), url)
            with archive.open('rb') as file:
                actual = hashlib.file_digest(file, 'sha512').hexdigest()
            if actual != expected:
                raise SystemExit(f'Firefox {version} SHA-512 mismatch: received {actual}, expected {expected}.')
            run('tar', '-xJf', str(archive), '-C', str(scratch))
            # Set the binary for every WebDriver session, including restarted profiles.
            binary = scratch/'firefox/firefox'
            wrapper = scratch/'geckodriver'
            wrapper.write_text(f'#!/bin/sh\nexec {shlex.join((driver, "--binary", str(binary)))} "$@"\n')
            wrapper.chmod(0o700)
            environment = {**os.environ, 'PATH': f'{scratch}{os.pathsep}{os.environ["PATH"]}'}
            print(f'Running the Firefox {version} browser suite', flush=True)
            subprocess.run([sys.executable, '-B', '-u', 'tests/browser_check.py'],
                           cwd=ROOT, check=True, env=environment)


def run_selected(selected, browser_smoke=False, firefox_archives=None):
    if 'docs' in selected:
        run(sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_checks.py')
        run(sys.executable, '-B', 'tests/check_docs.py')
    if selected & {'app', 'state'}:
        run('node', '--check', 'pocket.template.js')
        contracts = {path.name for path in (ROOT/'tests').glob('*_contract.cjs')} if 'app' in selected else set()
        if 'state' in selected:
            contracts.update(STATE_JS)
        for contract in sorted(contracts):
            run('node', str(ROOT/'tests'/contract))
    python = [sys.executable, '-B', 'tests/checks.py', '--python']
    python.extend(sorted(selected & {'app', 'state', 'installer'}))
    if 'app' in selected:
        # Keep the shared Firefox sequence intact and overlap it with Python.
        browser = [sys.executable, '-B', '-u', 'tests/browser_check.py']
        if browser_smoke or 'platform' in selected:
            run(*python)
            run(*browser, '--paired-only')
        else:
            run_app_browser(browser, python)
    elif selected & {'state', 'installer'}:
        run(*python)
    if 'installer' in selected:
        run(sys.executable, '-I', '-B', 'tests/platform_check.py', 'build-only')
    if 'platform' in selected:
        if 'app' in selected:
            run_pinned_firefox(firefox_archives)
        for image in PLATFORM_IMAGES:
            run('bash', 'tests/platform_check.sh', image)


def run_app_browser(browser, python):
    with subprocess.Popen([*browser, '--core-only'], cwd=ROOT) as core:
        result = subprocess.run(python, cwd=ROOT).returncode
        fresh = subprocess.run([*browser, '--fresh-only'], cwd=ROOT).returncode
        if result or fresh or core.wait():
            raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--release', action='store_true', help='Select every suite')
    mode.add_argument('--diff', nargs=2, metavar=('BASE', 'HEAD'), help='Select using both revisions')
    mode.add_argument('--event', nargs=2, metavar=('EVENT_NAME', 'EVENT_JSON'), help='Select for a GitHub event')
    mode.add_argument('--suite', nargs='+', choices=sorted(ALL), help='Explicitly select suites')
    mode.add_argument('--python', nargs='+', choices=['app', 'state', 'installer'], help='Run selected Python suites')
    mode.add_argument('--pinned-firefox', nargs='?', const='all', choices=['all', *FIREFOX_RELEASES],
                      help='Run one pinned Firefox version or all pinned versions by default')
    parser.add_argument('--merge-base', action='store_true', help='Compare the merge base to HEAD with --diff')
    parser.add_argument('--run', action='store_true', help='Run the selected checks locally')
    parser.add_argument('--browser-smoke', action='store_true', help='Run only the paired-browser smoke test on default Firefox')
    parser.add_argument('--firefox-archives', type=Path, help='Use previously downloaded Firefox archives')
    args = parser.parse_args()
    if args.merge_base and not args.diff:
        parser.error('--merge-base requires --diff BASE HEAD')
    if args.python:
        return run_python(set(args.python))
    if args.pinned_firefox:
        return run_pinned_firefox(args.firefox_archives, args.pinned_firefox)
    if args.event:
        selected = event_categories(args.event[0], json.loads(Path(args.event[1]).read_text()))
    elif args.diff:
        selected = categories(changed(*args.diff, merge_base=args.merge_base))
    else:
        selected = ALL if args.release else set(args.suite)
    for name in sorted(ALL):
        print(f'{name}={str(name in selected).lower()}', flush=True)
    print(f'check_matrix={json.dumps(check_matrix(selected), separators=(",", ":"))}', flush=True)
    print(f'platform_matrix={json.dumps(PLATFORM_IMAGES, separators=(",", ":"))}', flush=True)
    if args.run:
        run_selected(selected, args.browser_smoke, args.firefox_archives)


if __name__ == '__main__':
    main()

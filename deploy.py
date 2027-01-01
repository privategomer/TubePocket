#!/usr/bin/python3
"""Replace the existing paired TubePocket installation in the current folder."""
import argparse
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import zipfile


def verify(directory):
    # Validate the complete trusted kit before importing either deployment tool.
    # Never take filenames or command arguments from the checksum file.
    archive = 'TubePocket-dev.tar.gz'
    hashes = {}
    for name in (archive, 'engine.py', 'update.py', 'deploy.py', 'SHA256SUMS'):
        path = directory/name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32 * 1024 * 1024:
            raise SystemExit('Unexpected deployment kit file')
        if name != 'SHA256SUMS':
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = ''.join(f'{value}  {name}\n' for name, value in hashes.items())
    if (directory/'SHA256SUMS').read_bytes() != expected.encode():
        raise SystemExit('Deployment kit checksum mismatch. No changes made.')
    return hashes[archive]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--check', action='store_true', help='Check the kit and target without installing')
    options.add_argument('--recover', action='store_true', help='Recover an interrupted replacement')
    parser.add_argument('--discard-partials', action='store_true',
                        help='Allow loss of partial downloads and retry tickets in a deliberately paused queue')
    args = parser.parse_args()
    if args.recover and args.discard_partials:
        parser.error('--discard-partials cannot be used for recovery')
    os.umask(0o077)
    directory = Path(__file__).resolve().parent
    try:
        expected = verify(directory)
    except OSError:
        raise SystemExit('Cannot read the complete deployment kit. No changes made.') from None
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(directory))
    import engine
    import update
    root = Path.cwd()
    try:
        update.deploy(root, directory, expected, check=args.check, recover=args.recover,
                      discard_partials=args.discard_partials)
    except (engine.ControlError, update.UpdateError, OSError, EOFError, ValueError, SyntaxError,
            tarfile.TarError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        if isinstance(exc, (engine.ControlError, update.UpdateError)):
            print(exc, file=sys.stderr)
        else:
            print('Check the paired installation, kit, free space and permissions.', file=sys.stderr)
        if any((root/'.tubepocket'/name).exists() for name in ('transaction.json', 'resume.json')):
            print('Keep', root/'.tubepocket', 'intact. Repeat the deployment command with --recover.', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()

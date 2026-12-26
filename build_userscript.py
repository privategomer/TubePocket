"""Generate the key-free userscript body with the locked build tool."""
import argparse
import os
import subprocess
import tempfile

import pocket


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='rebuild and check the committed bytes')
    args = parser.parse_args()
    root = pocket.ROOT
    target = root / pocket.PACKED_SCRIPT
    terser = root / 'node_modules' / 'terser' / 'bin' / 'terser'
    if not terser.is_file():
        parser.exit(1, 'Install build dependencies with npm ci --ignore-scripts first.\n')
    try:
        source = (root / 'pocket.template.js').read_bytes()
        _, body, _ = pocket.script_template(source.decode('utf-8'))
        packed = subprocess.run(['node', str(terser), '--compress', '--mangle', '--comments', 'false'],
                                input=body.encode(), stdout=subprocess.PIPE, check=True).stdout
        pocket.check_script_slots(packed.decode('utf-8'))
        artifact = pocket.packed_script_stamp(source, packed).encode() + b'\n' + packed
        if target.is_file() and target.read_bytes() == artifact:
            print(f'{target.name} is current ({len(artifact):,} bytes)')
            return
        if args.check:
            parser.exit(1, f'{target.name} differs from a fresh build. Run build_userscript.py.\n')
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as output:
            pending = root / output.name
            try:
                output.write(artifact)
                output.close()
                pending.chmod(0o644)
                os.replace(pending,target)
            finally:
                pending.unlink(missing_ok=True)
        print(f'Wrote {target.name} ({len(artifact):,} bytes)')
    except (OSError, pocket.Problem, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'Userscript build failed: {exc}\n')


if __name__ == '__main__':
    main()

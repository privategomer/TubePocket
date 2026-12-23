"""Build the unsigned Firefox companion from this checkout."""
import io
import json
from pathlib import Path
import re
import zipfile

HERE = Path(__file__).resolve().parent


def package():
    version = (HERE.parent / 'VERSION').read_text().strip()
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version) or any(
            int(part) > 65535 for part in version.split('.')):
        raise ValueError(f'VERSION {version!r} must contain three dot-separated integers from 0 to 65535')
    manifest = json.loads((HERE / 'manifest.template').read_text())
    manifest['version'] = version
    template = (HERE.parent / 'pocket.template.js').read_text()
    locator = re.search(r'^function safeRecoveryPage\(value\)\{.*?^\}$', template, re.M | re.S)
    if not locator:
        raise ValueError('Cannot find safeRecoveryPage in pocket.template.js')
    files = {'manifest.json': json.dumps(manifest).encode(), 'locator.js': locator[0].encode()}
    for name in ('toolbar.js', 'panel.html', 'panel.js', 'panel.css'):
        files[name] = (HERE / name).read_bytes()
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, content in files.items():
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, content)
    return output.getvalue()


if __name__ == '__main__':
    path = HERE / 'TubePocket-companion.zip'
    content = package()
    if not path.exists() or path.read_bytes() != content:
        path.write_bytes(content)
    print(path)

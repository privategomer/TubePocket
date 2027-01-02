"""Check local Markdown links, heading targets and screenshot files offline."""
from pathlib import Path
import re
import struct
import sys
from urllib.parse import unquote, urlsplit
import zlib


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'(!?)\[([^\]\n]*)\]\(([^)\n]*)\)')


def headings(text):
    result = set()
    for label in re.findall(r'^#{1,6} +(.+)$', text, re.M):
        base = re.sub(r'[^\w -]', '', label.strip().lower()).replace(' ', '-')
        anchor = base
        count = 0
        while anchor in result:
            count += 1
            anchor = f'{base}-{count}'
        result.add(anchor)
    return result


def valid_png(data):
    if not data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR') or len(data) < 33:
        return False
    width, height, depth, color, compression, filters, interlace = struct.unpack('>IIBBBBB', data[16:29])
    colors = {0: (1, (1, 2, 4, 8, 16)), 2: (3, (8, 16)), 3: (1, (1, 2, 4, 8)),
              4: (2, (8, 16)), 6: (4, (8, 16))}
    samples, depths = colors.get(color, (0, ()))
    if not width or not height or depth not in depths or compression or filters or interlace not in (0, 1):
        return False
    passes = ((0, 0, 1, 1),) if interlace == 0 else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8),
        (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
    )
    rows = []
    for x, y, step_x, step_y in passes:
        if width > x and height > y:
            columns = (width - x + step_x - 1) // step_x
            count = (height - y + step_y - 1) // step_y
            rows.append((1 + (columns * samples * depth + 7) // 8, count))
    expected = sum(stride * count for stride, count in rows)
    if expected > 64 * 1024 * 1024:
        return False
    offset = 8
    pixels = bytearray()
    palette = False
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset+4], 'big')
        end = offset + 12 + size
        if end > len(data) or zlib.crc32(data[offset+4:end-4]) != int.from_bytes(data[end-4:end], 'big'):
            return False
        kind = data[offset+4:offset+8]
        if kind == b'PLTE':
            palette = 0 < size <= 768 and size % 3 == 0
        if kind == b'IEND':
            if size or end != len(data) or (color == 3 and not palette):
                return False
            decoder = zlib.decompressobj()
            try:
                decoded = decoder.decompress(pixels, expected + 1)
            except zlib.error:
                return False
            if not decoder.eof or decoder.unused_data or len(decoded) != expected:
                return False
            start = 0
            for stride, count in rows:
                stop = start + stride * count
                if any(filter_type > 4 for filter_type in decoded[start:stop:stride]):
                    return False
                start = stop
            return True
        if kind == b'IDAT':
            pixels.extend(data[offset+8:end-4])
        offset = end
    return False


def check(root):
    required = {root/'README.md', root/'SECURITY.md'}
    docs = sorted(required | {path for path in root.glob('*.md') if not path.is_symlink()} | set((root/'docs').rglob('*.md')))
    issues = []
    references = 0
    images = set()
    for doc in docs:
        if not doc.is_file() or not doc.resolve().is_relative_to(root):
            issues.append(f'Expected a local document at {doc}')
            continue
        text = re.sub(r'^```.*?^```', '', doc.read_text(), flags=re.M | re.S)
        for image, label, ref in LINK.findall(text):
            references += 1
            parts = urlsplit(ref)
            if parts.scheme=='https' and parts.netloc and not image:
                continue
            path = (doc.parent/unquote(parts.path)).resolve() if parts.path else doc.resolve()
            error = None
            if not ref or parts.scheme or parts.netloc or not path.is_relative_to(root) or not path.is_file():
                error = 'Missing or nonlocal target'
            elif parts.fragment and (path.suffix!='.md' or unquote(parts.fragment) not in headings(path.read_text())):
                error = 'Missing heading'
            elif image and not label.strip():
                error = 'Missing alternative text'
            elif image or path.suffix=='.png':
                images.add(path)
                if not valid_png(path.read_bytes()):
                    error = 'Invalid local PNG'
            if error:
                issues.append(f'{doc.relative_to(root)} · {error} · {ref}')
    for screenshot in sorted((root/'docs').rglob('*.png')):
        path = screenshot.resolve()
        if path in images:
            continue
        images.add(path)
        if not path.is_relative_to(root) or not path.is_file() or not valid_png(path.read_bytes()):
            issues.append(f'{screenshot.relative_to(root)} · Invalid local PNG')
    print(f'Checked {len(docs)} documents, {references} references and {len(images)} images')
    return issues


if __name__=='__main__':
    problems = check(ROOT)
    if problems:
        sys.exit('\n'.join(problems))

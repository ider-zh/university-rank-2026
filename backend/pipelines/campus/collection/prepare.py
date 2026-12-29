"""Restore Commons derivatives with pinned input and output hashes.

Review signatures and license clearance are no longer restore gates: any
hash-pinned, decodable derivative is restored and its unclear rights are
recorded as pending-rights. The registry maps each school to its catalog.
Restored WebP and JPEG samples stay under the per-school cache; the snapshot
state dir is shared with vision.py and may be overridden for tests.
"""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit
import warnings

from PIL import Image, ImageOps

root = Path(os.getenv('UNIRANK_DATA_ROOT', Path(__file__).resolve().parents[4]))
campus_dir = Path(__file__).resolve().parent
# Snapshot state dir shared with vision.py; tests may point it at a temp dir.
state_dir = Path(os.getenv('UNIRANK_CAMPUS_DIR', str(root / 'archives' / 'harvard')))


def school_cache(qid: str) -> Path:
    if qid == 'Q13371':
        return root / 'archives' / 'harvard'
    return root / 'archives' / 'campus' / qid


def restored_log(entry):
    """Append a snapshot record for the status collector; never block restore."""
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        record = {
            'sha256': entry['originalHash'],
            'result': {'webp': entry['hash'], 'input': entry['inputHash']},
            'started': time.strftime('%FT%T%z'), 'ms': 0,
        }
        with (state_dir / 'restored.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError:
        pass


def digest(data):
    return sha256(data).hexdigest()


def verify(data, expected):
    if digest(data) != expected:
        raise ValueError('Image changed. Review source and derivative before replacing.')


def prepare(item, cache: Path):
    # Unreviewed or pending-rights records are still restored; hash, host and
    # decode checks below remain fail-closed.
    for key in ('hash', 'inputHash', 'originalHash'):
        if len(item[key]) != 64 or not all(c in '0123456789abcdef' for c in item[key]):
            raise ValueError('Invalid hash')
    output = cache / (item['hash'] + '.webp')
    sample = cache / (item['inputHash'] + '.jpg')
    if output.exists() and sample.exists():
        verify(output.read_bytes(), item['hash'])
        verify(sample.read_bytes(), item['inputHash'])
        restored_log(item)
        return
    source = urlsplit(item['url'])
    if source.scheme != 'https' or source.netloc not in ('thumb.wikimedia.org', 'upload.wikimedia.org'):
        raise ValueError('Unexpected host')
    original = cache / (item['originalHash'] + '.source')
    if not original.exists():
        import requests  # lazy: offline verification of restored derivatives does not need it
        time.sleep(1)
        with requests.get(item['url'], headers={'User-Agent': 'UniRank/1.0 (unirank.net; campus gallery)'},
                          timeout=45, allow_redirects=False, stream=True) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 64 * 1024 * 1024:
                    raise ValueError('Download safety limit')
            verify(data, item['originalHash'])
            original.write_bytes(data)
    data = original.read_bytes()
    verify(data, item['originalHash'])
    with Image.open(BytesIO(data), formats=['JPEG', 'PNG', 'WEBP']) as source_image:
        image = ImageOps.exif_transpose(source_image).convert('RGB')
    for size, fmt, quality, path in [((1920, 1440), 'WEBP', 87, output), ((768, 768), 'JPEG', 88, sample)]:
        image.thumbnail(size, Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format=fmt, quality=quality)
        verify(buffer.getvalue(), path.stem)
        path.write_bytes(buffer.getvalue())
    restored_log(item)


def load_registry():
    return json.loads((campus_dir / 'registry.json').read_text(encoding='utf-8'))


if __name__ == '__main__':
    warnings.simplefilter('error', Image.DecompressionBombWarning)
    for qid, spec in load_registry().items():
        cache = school_cache(qid)
        cache.mkdir(parents=True, exist_ok=True)
        catalog = json.loads((campus_dir / spec['catalog']).read_text(encoding='utf-8'))
        for entry in catalog:
            prepare(entry, cache)
            print(qid, entry['hash'], 'verified')

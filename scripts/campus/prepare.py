"""Restore only the reviewed Commons derivatives, with pinned input and output hashes."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
import warnings

from PIL import Image, ImageOps
import requests

root = Path(__file__).resolve().parents[2]
cache = root / 'archives/harvard'


def digest(data):
    return sha256(data).hexdigest()


def verify(data, expected):
    if digest(data) != expected:
        raise ValueError('Image changed. Review source and derivative before replacing.')


def prepare(item):
    if item.get('reviewed') is not True:
        return
    for key in ('hash', 'inputHash', 'originalHash'):
        if len(item[key]) != 64 or not all(c in '0123456789abcdef' for c in item[key]):
            raise ValueError('Invalid hash')
    output = cache / (item['hash'] + '.webp')
    sample = cache / (item['inputHash'] + '.jpg')
    if output.exists() and sample.exists():
        verify(output.read_bytes(), item['hash'])
        verify(sample.read_bytes(), item['inputHash'])
        return
    source = urlsplit(item['url'])
    if source.scheme != 'https' or source.netloc not in ('thumb.wikimedia.org', 'upload.wikimedia.org'):
        raise ValueError('Unexpected host')
    original = cache / (item['originalHash'] + '.source')
    if not original.exists():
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
    with Image.open(BytesIO(data), formats=['JPEG','PNG','WEBP']) as source_image:
        image = ImageOps.exif_transpose(source_image).convert('RGB')
    for size, fmt, quality, path in [((1920,1440),'WEBP',87,output), ((768,768),'JPEG',88,sample)]:
        image.thumbnail(size, Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format=fmt, quality=quality)
        verify(buffer.getvalue(), path.stem)
        path.write_bytes(buffer.getvalue())


if __name__ == '__main__':
    warnings.simplefilter('error', Image.DecompressionBombWarning)
    cache.mkdir(exist_ok=True, parents=True)
    for entry in json.loads(Path(__file__).with_name('harvard.json').read_text(encoding='utf8')):
        prepare(entry)
        print(entry['hash'], 'verified')

"""Fetch one versioned Wikimedia file. Resume only validated, same-version chunks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def fetch(url: str, directory: Path, sha256: str, size: int, *, chunk=8 << 20) -> Path:
    source = urlsplit(url)
    name = source.path.rsplit("/", 1)[-1]
    if (source.scheme != "https" or not source.hostname or source.username or source.password
            or source.fragment or source.query or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)
            or not re.fullmatch("[a-f0-9]{64}", sha256) or size < 1 or chunk < 1):
        raise ValueError("Invalid source identity")
    root = directory / sha256
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = root / name
    if target.exists():
        with target.open("rb") as stream:
            if target.stat().st_size == size and hashlib.file_digest(stream, "sha256").hexdigest() == sha256:
                return target
        raise ValueError("Published file changed")
    partial = target.with_suffix(target.suffix + ".part")
    checkpoint = partial.with_suffix(".progress")
    plan = dict(url=url, size=size, chunk=chunk)
    hashes = []
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_bytes())
        if plan != saved["plan"]:
            raise ValueError("Different source or chunk size")
        hashes = saved["hashes"]
    digest = hashlib.sha256()
    with partial.open("r+b" if partial.exists() else "w+b") as stream:
        for index, expected in enumerate(hashes):
            offset = stream.tell()
            data = stream.read(min(chunk, size - offset))
            if not data or hashlib.sha256(data).hexdigest() != expected:
                stream.seek(offset)
                hashes = hashes[:index]
                break
            digest.update(data)
        stream.truncate()
        while stream.tell() < size:
            start = stream.tell()
            end = min(size, start + chunk) - 1
            request = Request(url, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
            with urlopen(request, timeout=90) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                    raise ValueError("Unexpected download range")
                data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise ValueError("Incomplete download range")
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            digest.update(data)
            hashes.append(hashlib.sha256(data).hexdigest())
            pending = checkpoint.with_suffix(".tmp")
            pending.write_text(json.dumps(dict(plan=plan, hashes=hashes)))
            pending.replace(checkpoint)
    if digest.hexdigest() != sha256:
        checkpoint.replace(checkpoint.with_suffix(".rejected"))
        raise ValueError("Download checksum mismatch")
    partial.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("directory", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("size", type=int)
    print(fetch(**vars(parser.parse_args())))

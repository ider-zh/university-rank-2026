"""Stream the staged asset tree into reproducible gzip/ustar and verify its inventory."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tarfile
from tempfile import NamedTemporaryFile


class Content:
    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.source.read(size)
        self.digest.update(data)
        return data


def archive(root, folders, inventory):
    base = root / "public"
    count = 0
    digest = hashlib.sha256()
    if base.is_symlink() or not base.is_dir():
        raise ValueError("Invalid public root")

    def add(tar, name):
        nonlocal count
        path = base / name
        if path.is_symlink() or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", path.name):
            raise ValueError("Invalid asset path")
        entry = tarfile.TarInfo("public/" + name)
        if path.is_dir():
            entry.type = tarfile.DIRTYPE
            entry.mode = 0o755
            tar.addfile(entry)
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                add(tar, name + "/" + child.name)
            return
        if not path.is_file() or path.suffix not in (".json", ".webp", ".png"):
            raise ValueError("Unexpected file")
        with path.open("rb") as stream:
            entry.size = os.fstat(stream.fileno()).st_size
            content = Content(stream)
            tar.addfile(entry, content)
        digest.update((name + "\0" + content.digest.hexdigest() + "\n").encode())
        count += 1

    tmp = NamedTemporaryFile(dir=root, delete=False)
    try:
        with tmp, gzip.GzipFile(filename="", mode="wb", fileobj=tmp, mtime=0, compresslevel=6) as gz:
            with tarfile.open(fileobj=gz, mode="w|", format=tarfile.USTAR_FORMAT) as tar:
                for folder in folders:
                    if not re.fullmatch("[a-z-]+", folder) or not (base / folder).is_dir():
                        raise ValueError("Invalid asset folder")
                    add(tar, folder)
        if inventory != {"files": count, "sha256": digest.hexdigest()}:
            raise ValueError("Staged inventory changed during packaging")
        with open(tmp.name, "rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        os.link(tmp.name, root / "assets.tar.gz")
        return {"sha256": sha, "bytes": os.stat(tmp.name).st_size}
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    config = json.load(sys.stdin)
    print(json.dumps(archive(Path(sys.argv[1]), config["folders"], config["inventory"])))

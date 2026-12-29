"""Build LF-only, allowlisted release tar files from reviewed Git commits. No network."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile


def git(*args):
    return subprocess.check_output(["git",*args])


def files():
    return ["backend/api/news/server.mjs", "backend/api/news/store.mjs",
            "backend/api/news/compose.yaml", "backend/api/news/compose.tunnel.yaml",
            "backend/pipelines/news/discovery/catalog.mjs"]


def put(archive, path, raw):
    entry = tarfile.TarInfo(path)
    entry.mode = 0o600
    entry.size = len(raw)
    archive.addfile(entry,io.BytesIO(raw))


def bundle(base, revision, target):
    base, revision = [git("rev-parse","--verify",ref+"^{commit}").decode().strip() for ref in (base,revision)]
    target.mkdir(mode=0o700,exist_ok=False)
    def blobs(ref, paths):
        raw = git("archive","--format=tar",ref,"--",*paths)
        with tarfile.open(fileobj=io.BytesIO(raw)) as src:
            return {p:src.extractfile(p).read().replace(b"\r\n",b"\n") for p in paths}
    before = {path:hashlib.sha256(raw).hexdigest() for path,raw in blobs(base,files()).items()}
    paths = files() + ["infra/news/preflight.py", "infra/news/snapshot.py",
                              "backend/package.json", "backend/package-lock.json"]
    with tarfile.open(target/"news.tar", "w") as archive:
        for path, raw in blobs(revision, paths).items():
            put(archive, path, raw)
        put(archive, "infra/news/baseline.json", json.dumps(before).encode())
    print("baseline",base,"candidate",revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base",help="previously deployed commit")
    parser.add_argument("revision",help="reviewed candidate commit")
    parser.add_argument("target",type=Path,help="new private output directory")
    args = parser.parse_args()
    bundle(args.base,args.revision,args.target)

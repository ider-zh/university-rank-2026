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


def files(ref):
    paths = git("ls-tree","-r","--name-only",ref,"backend/news","scripts/news").decode().splitlines()
    return [p for p in paths if (p.endswith(".mjs") and not p.endswith(".test.mjs"))
            or p in ("backend/news/compose.yaml","scripts/news/publish_roster.py")]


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
    before = {path:hashlib.sha256(raw).hexdigest() for path,raw in blobs(base,files(base)).items()}
    watcher = ["scripts/"+n for n in ("infobox_normalize.py","institution_eligibility.py","remote_catalog.py",
        "news/publish_roster.py","news/sync_live.py")]
    watcher += ["deploy/news/unirank-news-roster."+suffix for suffix in ("service","timer")]
    for host, paths in [("220",watcher),("227",files(revision)+["deploy/news/preflight.py","deploy/news/snapshot.py"])]:
        with tarfile.open(target/(host+".tar"),"w") as archive:
            for path, raw in blobs(revision, paths).items():
                put(archive,path,raw)
            if host == "227":
                put(archive,"deploy/news/baseline.json",json.dumps(before).encode())
    print("baseline",base,"candidate",revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base",help="previously deployed commit")
    parser.add_argument("revision",help="reviewed candidate commit")
    parser.add_argument("target",type=Path,help="new private output directory")
    args = parser.parse_args()
    bundle(args.base,args.revision,args.target)

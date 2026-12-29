"""Export catalog into staging, validate, then switch the local immutable-release pointer."""
import io
import json
import re
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import zipfile
import os
import sys
from backend.pipelines.news.discovery.publish_roster import build, publish

ROOT = Path(os.environ["UNIRANK_DATA_ROOT"])


def main():
    pointer_path = ROOT / "src/data/catalog.json"
    previous = json.loads(pointer_path.read_text())["release"] if pointer_path.exists() else None
    if previous and not re.fullmatch(r"catalog-\d{8}T\d{6}Z", previous):
        raise ValueError("Invalid previous catalog release")
    result = subprocess.run([sys.executable, "-m", "backend.ranking.catalog", "--with-news"],
                            stdout=subprocess.PIPE, check=True, timeout=600)
    with tempfile.TemporaryDirectory(prefix=".export-staging-",dir=ROOT) as tmp:
        staging = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(result.stdout)) as archive:
            for name in archive.namelist():
                if name == "private/news.json":
                    continue
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or path.parts[0] not in {"public","reports","src"}:
                    raise ValueError("Unexpected archive path")
            archive.extractall(staging)
        subprocess.run(["node",str(Path(__file__).with_name("simplify-zh.mjs")),str(staging)],check=True)
        subprocess.run(["node",str(Path(__file__).with_name("validate-catalog.mjs")),str(staging)],check=True)
        release = json.loads((staging / "src/data/catalog.json").read_text())["release"]
        roster = build(staging, json.loads((staging / "private/news.json").read_bytes()))
        for name in [f"public/data/{release}",f"reports/{release}"]:
            if (ROOT/name).exists():
                raise FileExistsError(name)
        if previous and previous != release:
            for kind in ["data", "media", "content", "overviews", "us-data"]:
                if (ROOT / "public" / kind / previous).exists() and (ROOT / "archives" / previous / kind).exists():
                    raise FileExistsError(ROOT / "archives" / previous / kind)
        for name in [f"public/data/{release}",f"reports/{release}"]:
            (ROOT/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.move(str(staging/name),ROOT/name)
        pointer_path.parent.mkdir(parents=True, exist_ok=True)
        (staging / "src/data/catalog.json").replace(ROOT / "src/data/catalog.json")
        # Superseded catalogs must not continue exposing rejected institutions via
        # public URLs. Keep a recoverable offline archive; never delete source data.
        if previous and previous != release:
            for kind in ["data", "media", "content", "overviews", "us-data"]:
                old = ROOT / "public" / kind / previous
                destination = ROOT / "archives" / previous / kind
                if old.exists():
                    if destination.exists():
                        raise FileExistsError(destination)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(old), destination)
        print(f"Published local catalog {release}")
        # This command also runs in local staging and preview builds.
        publish(roster, ROOT / "private/news")


if __name__ == "__main__":
    main()

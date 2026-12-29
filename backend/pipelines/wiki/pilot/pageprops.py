"""229 only. Cross-check page IDs using verified Wikipedia SQL dumps."""
import gzip
import hashlib
import json
from pathlib import Path
import os
import re

EXPECTED = {"en": "50aff30b6275299e96f0f04d9b97ec9ac36cd281",
            "zh": "cb015471f8e5511e6fa31834829c0f8f7542f3b2"}


def lookup(lang, ids):
    root = Path(os.environ["UNIRANK_WIKIPEDIA_ROOT"]) / lang / "20261201"
    f = root / f"{lang}wiki-20261201-page_props.sql.gz"
    job = json.loads((root / "dumpstatus.json").read_text())["jobs"]["pagepropstable"]
    spec = job["files"][f.name]
    digest = hashlib.sha1()
    with f.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    if (job["status"] != "done" or f.stat().st_size != spec["size"]
            or spec["sha1"] != EXPECTED[lang] or digest.hexdigest() != spec["sha1"]):
        raise ValueError("dump incomplete or changed")
    pattern = re.compile(rb"\((\d+),'wikibase_item','(Q[1-9][0-9]*)',NULL\)")
    pages = {}
    with gzip.open(f) as stream:
        for line in stream:
            if b"wikibase_item" in line:
                for page_id, qid in pattern.findall(line):
                    if qid in ids:
                        pages.setdefault(qid.decode(), []).append(int(page_id))
    return dict(file=f.name, sha1=digest.hexdigest(), size=spec["size"], pages=pages)


if __name__ == "__main__":
    ids = {s.encode() for s in json.loads(Path("parts.json").read_text())}
    print(json.dumps({lang: lookup(lang, ids) for lang in EXPECTED}, indent=2, sort_keys=True))

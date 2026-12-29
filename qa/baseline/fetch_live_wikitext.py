#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only SSH GET of the 20 verified live wikitext files from 227.

Does NOT modify anything on 227, does NOT re-fetch Wikipedia, does NOT call a
model. It only reads cache/wikipedia/<lang>/<hash>.json under the 227 live
directory and writes a local JSONL copy for reproducible offline baseline
building.

Usage (from worktree root):
    python -B -X utf8 qa/baseline/fetch_live_wikitext.py

Output: qa/baseline/inputs/live_wikitext.jsonl (one record per file).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "inputs", "live_wikitext.jsonl")

QIDS = ["Q13371", "Q49088", "Q34433", "Q16952", "Q16955", "Q11942",
        "Q738236", "Q336264", "Q15570", "Q221653", "Q152838", "Q632558"]


def main() -> int:
    host = os.environ["UNIRANK_QA_SSH_HOST"]
    cache = os.environ["UNIRANK_QA_LIVE_CACHE"]
    if not host or host.startswith("-") or not cache.startswith("/"):
        raise ValueError("Expected a QA host and an absolute remote cache directory")
    remote = """import json,glob,hashlib,os
qids=set(%r)
os.chdir(%r)
rows=[]
for f in sorted(glob.glob('cache/wikipedia/*/*.json')):
    x=json.load(open(f,encoding='utf-8'))
    if x.get('qid') not in qids:
        continue
    wt=x.get('wikitext','')
    rows.append({
        'qid':x['qid'],'language':x['language'],'title':x.get('title'),
        'revision_id':x['revision_id'],'body_sha256':x.get('body_sha256'),
        'sha_ok':hashlib.sha256(wt.encode('utf-8')).hexdigest()==x.get('body_sha256'),
        'page_id':x.get('page_id'),'redirected_from':x.get('redirected_from'),
        'retrieved_at':x.get('retrieved_at'),
        'revision_timestamp':x.get('revision_timestamp'),
        'source':x.get('source'),'cache_path':f,'wikitext':wt,
    })
for r in rows:
    print(json.dumps(r,ensure_ascii=False))
""" % (QIDS, cache)

    raw = subprocess.check_output(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host,
         "python3 -B -"],
        input=remote.encode("utf-8"),
    )
    lines = [ln for ln in raw.decode("utf-8").splitlines() if ln.strip()]
    rows = [json.loads(ln) for ln in lines]

    assert len(rows) == 20, f"expected 20 live files, got {len(rows)}"
    assert all(r["sha_ok"] for r in rows), "some live wikitext failed sha256 verification"
    assert {r["qid"] for r in rows} == set(QIDS), "live files do not cover all 12 QIDs"
    assert all(any(r["qid"] == q and r["language"] == "en" for r in rows) for q in QIDS), \
        "each QID must have an English live file"

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"fetched {len(rows)} verified live wikitext records -> {OUT}")
    for r in rows:
        print(f"  {r['qid']} {r['language']} rev={r['revision_id']} sha_ok={r['sha_ok']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

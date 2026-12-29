#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only SSH GET of the 20 school-profile state wikitext files from 227.

These are the revisions actually used by backend generation (事项 147).  The
older live cache in live_wikitext.jsonl is retained for provenance; the state
cache is authoritative for current-revision field evidence.  No network re-fetch,
no model calls, no writes on 227.

Usage: python -B -X utf8 qa/baseline/fetch_state_wikitext.py
Output: qa/baseline/inputs/state_wikitext.jsonl
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "inputs", "state_wikitext.jsonl")
QIDS = ["Q13371", "Q49088", "Q34433", "Q16952", "Q16955", "Q11942",
        "Q738236", "Q336264", "Q15570", "Q221653", "Q152838", "Q632558"]


def main() -> int:
    host = os.environ["UNIRANK_QA_SSH_HOST"]
    cache = os.environ["UNIRANK_QA_STATE_CACHE"]
    if not host or host.startswith("-") or not cache.startswith("/"):
        raise ValueError("Expected a QA host and an absolute remote cache directory")
    remote = """import json,glob,hashlib,os
qids=set(%r)
root=%r
for f in sorted(glob.glob(root+'/*/*.json')):
    x=json.load(open(f,encoding='utf-8'))
    if x.get('qid') not in qids:
        continue
    wt=x.get('wikitext','')
    print(json.dumps({
        'qid':x['qid'],'language':x['language'],'title':x.get('title'),
        'revision_id':x['revision_id'],'body_sha256':x.get('body_sha256'),
        'sha_ok':hashlib.sha256(wt.encode('utf-8')).hexdigest()==x.get('body_sha256'),
        'page_id':x.get('page_id'),'retrieved_at':x.get('retrieved_at'),
        'revision_timestamp':x.get('revision_timestamp'),
        'source':x.get('source'),'cache_path':os.path.relpath(f,root),'wikitext':wt,
    },ensure_ascii=False))
""" % (QIDS, cache)
    raw = subprocess.check_output(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host,
         "python3 -B -"],
        input=remote.encode("utf-8"),
    )
    rows = [json.loads(ln) for ln in raw.decode("utf-8").splitlines() if ln.strip()]
    assert len(rows) == 20, f"expected 20 state files, got {len(rows)}"
    assert all(r["sha_ok"] for r in rows), "sha verification failed"
    assert {r["qid"] for r in rows} == set(QIDS)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"fetched {len(rows)} verified state wikitext records -> {OUT}")
    for r in rows:
        if r["qid"] in ("Q49088", "Q16952", "Q16955"):
            print(f"  {r['qid']} {r['language']} rev={r['revision_id']} sha_ok={r['sha_ok']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

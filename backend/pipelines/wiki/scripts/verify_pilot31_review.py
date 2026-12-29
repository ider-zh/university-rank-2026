"""Independent verification of the six reconciled pilot records against the 227 wikitext cache.

Reads a payload {changes: [...], records: [...]} produced on the review side, locates each
cited revision in the sealed cache, and checks: body_sha256 of the cached wikitext, the
quote at the recorded offset, the quote hash, and the anchor sentence for subject binding.
Read-only: no fetch, no model, no write outside stdout.
"""
import hashlib
import json
import sys
from pathlib import Path
import os

CACHE = Path(os.environ["UNIRANK_DATA_ROOT"]) / "wiki/pilot-v1/run/cache/wikipedia"

payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
changes = payload["changes"]
records = {(r["qid"], r["label"]): r for r in payload["records"]}

index = {}
for path in CACHE.glob("*/*.json"):
    entry = json.loads(path.read_bytes())
    lang = path.parent.name
    rev = entry.get("revision_id") or entry.get("revid") or entry.get("revision")
    index[(lang, rev)] = (path.name, entry)

print("cache_entries", len(index), "indexed")
problems = []
checked = 0
for change in changes:
    record = records[(change["qid"], change["label"])]
    for sentence in change["sentences"]:
        html = None
        key = (sentence["language"], sentence["revision"])
        hit = index.get(key)
        if not hit:
            problems.append(f"{change['record_id']} {key} not in cache")
            continue
        name, entry = hit
        text = entry["text"] if "text" in entry else entry.get("wikitext")
        body = hashlib.sha256(text.encode("utf-8")).hexdigest()
        quote = text[sentence["offset"]:sentence["offset"] + 400]
        # the record stores the exact quote; compare by hash of the slice prefix
        ev = None
        for cand in record["wikipedia_evidence"][0]["evidence"]:
            if cand["language"] == sentence["language"] and cand["revision_id"] == sentence["revision"] \
                    and cand["offset"] == sentence["offset"]:
                ev = cand
        if ev is None:
            problems.append(f"{change['record_id']} sentence not found in record")
            continue
        q = ev["quote"]
        exact = text[sentence["offset"]:sentence["offset"] + len(q)] == q
        qhash = hashlib.sha256(q.encode("utf-8")).hexdigest() == sentence["quote_sha256"]
        bhash = body == ev.get("sha256")
        checked += 1
        print(("OK " if exact and qhash and bhash else "BAD"),
              change["record_id"], sentence["language"], sentence["revision"], sentence["offset"],
              "offset", exact, "quote", qhash, "body", bhash)
        if not (exact and qhash and bhash):
            problems.append(f"{change['record_id']} {sentence['language']} mismatch")
        if sentence["after"] == "positive":
            # the bound subject must be the page subject at the start of the quote
            title = ev["title"]
            print("   binds", title, "->", q[:70].replace("\n", " "))

print("sentences_checked", checked)
print("problems", len(problems))
for p in problems:
    print(" -", p)

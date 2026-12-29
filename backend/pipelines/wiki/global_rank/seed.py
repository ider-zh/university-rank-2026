"""One immutable seed plus a separate mutable SQLite queue. Never edit old evidence."""

import collections
import csv
import gzip
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path


def batch_root():
    return Path(os.environ["UNIRANK_GLOBAL_WIKI_ROOT"]).absolute()


from ..adapters import cache_key
from ..production import fingerprint
from ..validate import read_jsonl

VERSION = {
    "extraction": "profile-v1",
    "facts": "opencode-local-v2",
    "production": "production-227-v1",
    "profile": "opencode-profile-v1",
}
EXT = dict(VERSION, queue="global-20261207-r1-v1", model="newapi/qwen4-35b-a3b")


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(s):
    return hashlib.sha256(s).hexdigest()


def load(p):
    return json.loads(p.read_bytes())


def enc(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def epoch(t):
    return int(datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp())


def meaningful(v):
    if isinstance(v, dict) and "amount" in v:
        v = v["amount"]
    return v not in (None, [], {}) and (not isinstance(v, str) or bool(v.strip()))


def redirect(body):
    return (
        re.match(r"^\s*(?:<!--.*?-->\s*)*#\s*[^\s\[\]]+\s*:?\s*\[\[", body.lstrip("\ufeff"), re.S)
        is not None
    )


def historical(home):
    old = collections.defaultdict(list)
    for name in (
        "global-20261207-r1/trial",
        "global-20261207-r1/pilot",
        "rank133-e1397-v1/inference",
        "thousand-a0e30d/live",
    ):
        root = home / name
        for path in sorted((root / "schools").glob("**/run-meta.json")):
            meta = load(path)
            cache = root.parent / "cache" if name.endswith("inference") else root / "cache"
            old[meta["qid"]].append((path.parent, meta, cache))
        if name.endswith("live"):
            with sqlite3.connect((root / "state/queue/queue.db").as_uri() + "?mode=ro", uri=True) as c:
                current = {
                    q: (s, json.loads(r), int(t))
                    for q, s, r, t in c.execute("select qid,status,revisions,updated_at from messages")
                }
    return old, current


def verify(q, out, m, cache):
    v = m["versions"]
    check(v in [VERSION, {"stage": "e1397-page-v1"}, EXT] and m["qid"] == q, "version")
    check(m["fingerprint"] == fingerprint(q, m["revisions"], m["primary_language"], v), "fingerprint")
    check(
        m["status"] == "complete" and m["validation"]["ok"] and m["resolved"] and m["tags"] == 3,
        "contract",
    )
    check(
        sha((out / "records.jsonl").read_bytes()) == load(out / "manifest.json")["records_sha256"],
        "manifest",
    )
    records = read_jsonl(out / "records.jsonl")
    pages = {}
    for a in records:
        if a["kind"] != "Evidence" or a["origin"] != "wiki":
            continue
        l = a["language"]
        rev = a["revision_id"]
        title = a["locator"].removeprefix("wikipedia/" + l + "/").removesuffix("/oldid/" + str(rev))
        if l not in pages:
            body = load(cache / "wikipedia" / l / (cache_key(l, title, rev) + ".json"))
            check(
                body["source"] == "http-220-content-v2"
                and body["qid"] == q
                and body["language"] == l
                and body["revision_id"] == rev
                and body["title"] == title
                and not body.get("redirected_from")
                and not redirect(body["wikitext"])
                and sha(body["wikitext"].encode()) == body["body_sha256"],
                "body",
            )
            pages[l] = body
        body = pages[l]
        check(
            body["page_id"] == a["page_id"]
            and a["sha256"] == body["body_sha256"]
            and a["excerpt"] in body["wikitext"]
            and body["revision_id"] == rev,
            "evidence",
        )
    check({l: a["revision_id"] for l, a in pages.items()} == m["revisions"] and pages, "revision")
    prof = read_jsonl(out / "candidates/profile-candidates.jsonl")
    check(
        load(out / "candidates" / (q + ".json"))["candidate_count"] == len(prof)
        and all(a["qid"] == q and a["revision_id"] == m["revisions"].get(a["language"]) for a in prof),
        "profile",
    )
    tags = read_jsonl(out / "tag-records.jsonl")
    check(len(tags) == 3 and all(t["qid"] == q for t in tags), "tags")
    n = sum(meaningful(a["value"]) for a in prof) + sum(
        a["kind"] == "Observation" and meaningful(a["value"]) for a in records
    )
    return n


def create_schema(c):
    c.executescript("""
    CREATE TABLE jobs(qid TEXT PRIMARY KEY,seq INTEGER UNIQUE,pool TEXT NOT NULL,site INTEGER NOT NULL,
      state TEXT NOT NULL,reason TEXT,origin TEXT,at INTEGER,next INTEGER DEFAULT 0,attempts INTEGER DEFAULT 0,
      fp TEXT,artifact TEXT,fields INTEGER DEFAULT 0,name TEXT,review INTEGER DEFAULT 1);
    CREATE INDEX ready ON jobs(state,next,seq);
    CREATE INDEX recent ON jobs(at DESC);
    CREATE TABLE inputs(qid TEXT PRIMARY KEY,body TEXT NOT NULL);
    CREATE TABLE history(qid TEXT,fp TEXT,path TEXT UNIQUE,status TEXT,meta_sha TEXT,ended INTEGER);
    CREATE TABLE calls(key TEXT PRIMARY KEY,qid TEXT,fp TEXT,kind TEXT,started INTEGER,ended INTEGER,status TEXT,
      input INTEGER,output INTEGER,request_id TEXT,call_id TEXT UNIQUE,answer TEXT, UNIQUE(qid,fp,kind));
    CREATE TABLE control(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE events(qid TEXT,at INTEGER,state TEXT,reason TEXT);
    """)


def seed():
    import fcntl

    ROOT = batch_root()
    home = Path(os.environ["UNIRANK_WIKI_HISTORY_ROOT"])
    os.umask(0o077)
    lock = (ROOT / "worker.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    final = ROOT / "queue.db"
    check(not final.exists(), "existing queue")
    digest = sha((ROOT / "input.jsonl.gz").read_bytes())
    spec = load(ROOT / "source.json")
    check(
        digest == spec["input"] == "eaf268ca01235c7d566e60ce98aa422c69a5896588dfdf362bfef5212329a728",
        "source",
    )
    old, current = historical(home)
    pilot = home / "pilot-v1"
    pilot30 = {r["qid"] for r in csv.DictReader((pilot / "result/schools.csv").read_text().splitlines())}
    check(len(pilot30) == 31 and load(pilot / "result/proof.json")["validated"]["ok"], "pilot")
    tmp = ROOT / ("seed-" + str(os.getpid()) + ".db")
    c = sqlite3.connect(tmp)
    create_schema(c)
    seq = 0
    unseen = []
    seen = set()
    counts = collections.Counter()
    with gzip.open(ROOT / "input.jsonl.gz", "rt", encoding="utf8") as stream:
        for line in stream:
            a = json.loads(line)
            q = a["qid"]
            h = a["history"] or {}
            check(q not in seen and a["claims"] and a["eligibility"] == "unchanged", "input")
            seen.add(q)
            c.execute("insert into inputs values(?,?)", (q, line))
            origin = "snapshot"
            reason = ""
            state = "queued"
            n = 0
            fp = out = None
            at = None
            versions = old.get(q, [])
            for path, m, cache in versions:
                c.execute(
                    "insert into history values(?,?,?,?,?,?)",
                    (
                        q,
                        m["fingerprint"],
                        str(path),
                        m["status"],
                        sha((path / "run-meta.json").read_bytes()),
                        epoch(m.get("ended_at") or m["started_at"]),
                    ),
                )
            if versions or q in current or q in pilot30 or h.get("failed") == "1" or h.get("redirects"):
                origin = "prior"
                state = "held"
                reason = "unverified_prior"
                if q in current:
                    st, revs, at = current[q]
                    versions = [v for v in versions if v[1]["revisions"] == revs]
                    if st != "done":
                        state = "failed" if st == "dead" else "held"
                        reason = "historical_" + st
                        versions = []
                if h.get("failed") == "1":
                    state = "failed"
                    reason = "historical_failure"
                    versions = []
                if h.get("redirects"):
                    reason = "redirect"
                    versions = []
                if q in pilot30 and not versions:
                    reason = "historical_facts_tags_only"
                    out = pilot / "result"
                if versions:
                    out, m, cache = max(versions, key=lambda v: v[1].get("ended_at", ""))
                    at = epoch(m.get("ended_at") or m["started_at"])
                    fp = m["fingerprint"]
                    try:
                        n = verify(q, out, m, cache)
                        check(
                            not h or h["contract"] == "1" and h["evidence_consistent"] == "1",
                            "frozen_review",
                        )
                        state = "value" if n else "empty"
                        origin = "reuse"
                        reason = "verified_prior"
                    except Exception as exc:
                        reason = (
                            str(exc)
                            if type(exc) == ValueError and str(exc).isidentifier()
                            else type(exc).__name__
                        )
            elif not a["links"]:
                state = "structure"
                reason = "snapshot_no_site"
            else:
                unseen.append(q)
            counts[(origin, state, reason)] += 1
            name = a["links"].get("en") or next(iter(a["links"].values()), None)
            c.execute(
                "insert into jobs(qid,seq,pool,site,state,reason,origin,at,fp,artifact,fields,name) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    q,
                    seq + 1,
                    a["pool"],
                    int(bool(a["links"])),
                    state,
                    reason,
                    origin,
                    at,
                    fp,
                    str(out) if out else None,
                    n,
                    name,
                ),
            )
            seq += 1
    check(seq == 41486 and sha("\n".join(sorted(seen)).encode()) == spec["identifier_sha"], "scope")
    check(set(spec["external"]).isdisjoint(seen), "external")
    c.execute("insert into control values('input',?)", (digest,))
    c.commit()
    from .lifecycle import install_new

    install_new(c, ROOT / "life133")
    check(c.execute("pragma integrity_check").fetchone() == ("ok",), "database")
    c.close()
    os.link(tmp, final)
    tmp.unlink()
    print(counts, unseen[:5])


if __name__ == "__main__":
    seed()

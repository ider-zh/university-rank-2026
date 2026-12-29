"""Replay frozen school evidence and reserve one selection for each field group."""

import hashlib
import json
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

from .. import model, profile_model
from .. import production as prod
from ..adapters import (
    AdapterError,
    CachedWikipediaAdapter,
    Http220Adapter,
    ModelExtractionAdapter,
    RateLimiter,
    Replay220Adapter,
)
from ..fields import assemble_candidates
from ..importer import country_language
from ..pipeline import write_json
from ..profile_store import ProfileStore
from ..sitelinks import wikipedia_sitelinks
from .seed import (
    EXT,
    check,
    enc,
    fingerprint,
    load,
    meaningful,
    redirect,
    verify,
)


class Hold(Exception):
    pass


class Cool(Exception):
    pass


class Paid(Exception):
    pass


def now():
    return int(time.time())


def load_ok():
    mem = int(re.search(r"MemAvailable:\s*(\d+)", openmem()).group(1)) // 1024
    pressure = float((Path("/proc/pressure/memory").read_text().split()[1]).split("=")[1])
    return mem >= 6656 and pressure < 0.5 and os.getloadavg()[0] < 7.5


def openmem():
    return Path("/proc/meminfo").read_text()


def ensure_capacity():
    if not load_ok():
        raise Cool(60)


def freeze(a, root):
    q = a["qid"]
    cache = root / "cache"
    f = root / "binding.json"
    if f.exists():
        doc = load(f)
        check(doc["qid"] == q and doc["versions"] == EXT, "version_mismatch")
        return doc
    client = Http220Adapter(timeout=45, limiter=RateLimiter(min_interval=2, max_retries=0))
    mapper = cache / "wikidata" / (q + ".json")
    if not mapper.exists():
        write_json(mapper, client.get_wikidata(q))
    links = wikipedia_sitelinks(client.bind(q, load(mapper)))
    if not links:
        raise Hold("no_current_site")
    primary, reason, review = country_language(a["country"])
    if primary not in links:
        primary = "en" if "en" in links else sorted(links)[0]
        reason = "available_edition"
        review = True
    langs = list(dict.fromkeys((["en"] if "en" in links else []) + [primary]))
    if any(a["links"].get(l) != links[l] for l in langs):
        raise Hold("changed_title")
    adapter = CachedWikipediaAdapter(client, cache)
    pages = []
    for l in langs:
        title = links[l]
        index = cache / "wikipedia/_index.json"
        source = (
            Replay220Adapter(cache) if index.exists() and l + "\0" + title in load(index) else adapter
        )
        b = source.get_wikipedia(l, title)
        if (
            b.qid != q
            or b.language != l
            or b.title != title
            or not b.body.strip()
            or b.redirected_from
            or redirect(b.body)
        ):
            raise Hold("page_or_redirect")
        pages.append(
            dict(lang=l, title=title, revision=b.revision_id, pageid=b.page_id, sha=b.body_sha256)
        )
    rev = {b["lang"]: b["revision"] for b in pages}
    doc = dict(
        qid=q,
        revisions=rev,
        pages=pages,
        versions=EXT,
        primary_language=primary,
        language_review_required=review or "en" not in links,
        reason=reason,
        fingerprint=fingerprint(q, rev, primary, EXT),
        started_at=prod.now_iso(),
        requests=client.requests,
    )
    write_json(f, doc)
    return doc


def set_pause(c, seconds):
    with c:
        c.execute(
            "insert into control values('pause',?) on conflict(key) do update set value=max(cast(value as integer),cast(excluded.value as integer))",
            (now() + seconds,),
        )


class GlobalDispatch:
    domain = "wiki-global"

    def __init__(self, db, doc):
        self.db = db
        self.doc = doc
        self.failed = None

    def __call__(self, selection):
        try:
            return self.invoke(selection)
        except Exception as exc:
            self.failed = exc
            raise

    def invoke(self, selection):
        from backend.harness.jobs import Task, block_legacy, lookup

        c = self.db
        q = self.doc["qid"]
        fp = self.doc["fingerprint"]
        expected = [[p["lang"], p["title"], p["revision"], p["sha"]] for p in self.doc["pages"]]
        check(selection.qid == q and selection.pages == expected, "binding")
        domain = self.domain
        task = selection.task(domain)
        key = Task.model_validate(task).key
        ledger = model.ledger(domain)
        row = c.execute(
            "select key,status,answer,call_id,request_id from calls where qid=? and fp=? and kind=?",
            (q, fp, selection.kind),
        ).fetchone()
        if row:
            old, status, raw, call_id, request_id = row
            check(old == selection.key, "call drift")
            if status == "verified" and raw and call_id and request_id:
                entry = json.loads(raw)
                if "meta" in entry:
                    meta = entry["meta"]
                    check(
                        meta["call_id"] == key == call_id and meta["request_id"] == request_id,
                        "receipt drift",
                    )
                    check(
                        meta["answer_sha256"]
                        == hashlib.sha256(
                            json.dumps(entry["answer"], sort_keys=True).encode()
                        ).hexdigest(),
                        "answer drift",
                    )
                    return model.checked_answer(meta, key, domain), dict(meta, settled=True)
                # A verified old answer remains an old answer. No synthetic transcript.
                return json.loads(entry["text"]), dict(
                    retrieval="verified_history", call_id=call_id, request_id=request_id, historical=True
                )
            prior = lookup(ledger, key)
            if status != "harness_reserved" or call_id != key or not prior:
                if not prior:
                    block_legacy(ledger, task, old)
                raise Paid("outcome_unknown")
        else:
            if len(selection.prompt.encode()) > 26624:
                raise Hold("oversize")
            ensure_capacity()
            with c:
                c.execute(
                    "insert into calls(key,qid,fp,kind,started,status,call_id) values(?,?,?,?,?,'harness_reserved',?)",
                    (selection.key, q, fp, selection.kind, now(), key),
                )
        try:
            answer, meta = model.local_call(selection, domain)
        except model.SettlementPending:
            raise
        except AdapterError as exc:
            raise Paid(str(exc)) from None
        check(meta["call_id"] == key and meta["tokens"]["output"] <= 2048, "receipt")
        with c:
            c.execute(
                "update calls set status='verified',request_id=?,input=?,output=?,ended=?,answer=? where key=?",
                (
                    meta["request_id"],
                    meta["tokens"]["input"],
                    meta["tokens"]["output"],
                    now(),
                    enc(dict(answer=answer, meta=meta)),
                    selection.key,
                ),
            )
        return answer, meta


def extract(c, a, ROOT):
    q = a["qid"]
    root = ROOT / "work" / q
    root.mkdir(parents=True, exist_ok=True)
    doc = freeze(a, root)
    fp = doc["fingerprint"]
    cache = root / "cache"
    dest = root / fp
    dest.mkdir(exist_ok=True)
    if (dest / "run-meta.json").exists():
        for status, key, raw in c.execute(
            "select status,call_id,answer from calls where qid=? and fp=?", (q, fp)
        ):
            check(status == "verified" and raw, "unverified global call")
            entry = json.loads(raw)
            if "meta" in entry:
                model.checked_answer(entry["meta"], key, GlobalDispatch.domain)
        return verify(q, dest, load(dest / "run-meta.json"), cache)
    with c:
        c.execute("update jobs set fp=?,artifact=? where qid=?", (fp, str(dest), q))
    adapter = Replay220Adapter(cache)
    for p in doc["pages"]:
        b = adapter.get_wikipedia(p["lang"], p["title"])
        check(
            b.qid == q
            and b.page_id == p["pageid"]
            and b.body_sha256 == p["sha"]
            and b.revision_id == p["revision"],
            "drift",
        )
    item = dict(
        qid=q,
        revisions=doc["revisions"],
        expected_name=doc["pages"][0]["title"],
        forced_primary_language=doc["primary_language"],
        reason=doc["reason"],
    )
    run = prod.build_input("run-" + q + "-" + fp, [item], doc["started_at"])
    rejected = []
    dispatch = GlobalDispatch(c, doc)
    facts = ModelExtractionAdapter(cache, dispatch=dispatch)
    result = prod.run_pipeline(run, adapter, facts, dest, replay=False, resume=False)
    if dispatch.failed:
        raise dispatch.failed
    valid = prod.validate_output(dest, cache_dir=cache)
    check(valid["ok"] and result["resolved"] == 1 and not result["errors"], "base")
    ctx = SimpleNamespace(
        cache=cache,
        facts=facts,
        dictionary=Path(prod.__file__).parent / "fixtures/tags/label-dictionary.json",
        projection=None,
    )
    blocks = prod._blocks(ctx, dest, q)
    profile = profile_model.extract_profile_fields(
        q, blocks, cache, False, dispatch=dispatch, rejected=rejected
    )
    kept = []
    for row in profile["candidates"]:
        if meaningful(row["value"]):
            kept.append(row)
        else:
            rejected.append(dict(field=row["field"], reason="empty"))
    gap = [
        g
        for g in assemble_candidates(q, blocks, [])["gaps"]
        if g["field"] not in {v["field"] for v in kept}
    ]
    ProfileStore(dest).merge(q, kept, gap)
    check(prod.validate_profiles(dest)["ok"], "profile")
    prod._run_tags(ctx, dest, q, prod._pages(ctx, dest, q))
    check(len(prod.tag_query(dest, qid=q)) == 3, "tags")
    meta = dict(
        doc,
        input=item,
        status="complete",
        resolved=True,
        validation=valid,
        ended_at=prod.now_iso(),
        tags=3,
        rejected=rejected,
        eligibility="unchanged",
        review=True,
    )
    n = verify(q, dest, meta, cache)
    write_json(dest / "run-meta.json", meta)
    return n

"""Production 227 driver: real roster -> 220 discovery -> per-school runs -> merge/seal.

This is the entry point the operator runs on 227. It is deliberately separate
from the fixture CLI (:mod:`src.cli`) which stays byte-compatible.

Design guarantees
-----------------
* **Roster import only from the field contract** (:mod:`src.importer`). No
  title, revision or primary language is prefilled by hand.
* **Discovery is autonomous**: the 220 gate resolves ``qid -> sitelinks`` and
  the latest revision is probed (a page fetch without a pinned oldid). Country
  language hints come from ``countryCode``; multi-lingual countries carry an
  explicit review reason instead of a silent guess.
* **Independent, stable run directory per QID + revision fingerprint**
  ``<batch>/schools/<qid>/<fingerprint>/``. A newer revision lands in a new
  directory; the old one is never overwritten. Nothing is acked until the
  school's own records, profile and tags pass contract validation, so one
  school's ``MissingPage`` cannot release or fail another school's work.
* **Shared cache and one global limiter across schools**; a 429 opens a queue
  throttle that defers every school by ``Retry-After``.
* **Usage** counts only the model call ids newly produced by ``src.model.select``
  during this school's run (never the whole cache); **output** counts only
  changes accepted against the baseline at merge time.
* **A version upgrade under the same revisions and primary language only
  backfills**: the historical validated candidates are re-verified against this
  run's evidence and retained, the model is asked for the missing field names
  alone (never called when nothing is missing), and out-of-scope selections are
  dropped. A revision or primary-language change is a normal full extraction.

No credential, token, environment value or raw roster payload is ever logged.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .atomicio import fsync_directory
from .adapters import (
    AdapterError,
    CachedWikipediaAdapter,
    Fixture220Adapter,
    FixtureExtractionAdapter,
    Http220Adapter,
    MissingPage,
    OpenCodeExtractionAdapter,
    RateLimited,
    RateLimiter,
    Replay220Adapter,
)
from .batch import validate_profiles
from .consumer import DEFAULT_POLICY, build_input
from .fields import EXTRACTION_VERSION, FIELD_BY_KEY, FIELD_KEYS
from .importer import import_ranking, resolve_ranking_path
from .locks import BatchLock, CacheContention, LockError
from .pipeline import VERSION, canonical_bytes, now_iso, run_pipeline, sha256_bytes, write_json
from .profile_model import FixtureProfileExtractor, OpenCodeProfileExtractor
from .profile_store import ProfileStore
from .queue import DEAD, DONE, LEASED, PENDING, STATUSES, DurableQueue, digest_item
from .sitelinks import wikipedia_sitelinks
from .status_events import DRAIN_SECONDS, HEARTBEAT_SECONDS, Emitter, OutboxDrain
from .tags import load_dictionary, save_report, query as tag_query
from .validate import build_report, read_jsonl, validate_output

PRODUCTION_VERSION = "production-227-v1"
MERGE_VERSION = "production-merge-v1"
MODEL = "newapi/qwen4-35b-a3b"

# Cross-process locks, all owned by an open file descriptor (see locks.py):
#   consumer.lock — the resident consumer, held for its whole lifetime; it is
#                   the "one consumer per batch" mutex, nothing else takes it.
#   scan.lock     — one scan at a time; scan and consume no longer share a lock.
#   cache.lock    — one-off local cache seeding only. Normal discovery uses
#                   per-key locks inside CachedWikipediaAdapter and never holds
#                   a batch-global lock across network/model work.
CONSUMER_LOCK = "consumer.lock"
SCAN_LOCK = "scan.lock"
CACHE_LOCK = "cache.lock"
CACHE_LOCK_WAIT = 300.0
CACHE_LOCK_POLL = 0.2
CACHE_DEFER_BASE = 5.0
CACHE_DEFER_CAP = 300.0
PROMOTION_GRACE_SECONDS = 30.0


class LeaseFenced(RuntimeError):
    """A stale lease generation attempted a terminal commit or promotion."""


def _utc_ts(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@dataclass
class Context:
    batch: Path
    adapter: CachedWikipediaAdapter
    inner: Any
    facts: Any
    profile: Any
    queue: DurableQueue
    emitter: Emitter
    owner: str
    lease_seconds: float
    dictionary: Path
    projection: Path | None
    baseline: Path | None
    input_epoch: int | None = None
    cache_lock_wait: float = CACHE_LOCK_WAIT
    run_id: str = ""

    @property
    def cache(self) -> Path:
        return self.batch / "cache"

    @property
    def state(self) -> Path:
        return self.batch / "state"

    @property
    def schools(self) -> Path:
        return self.batch / "schools"

    def close(self) -> None:
        try:
            self.queue.close()
        finally:
            self.emitter.close()


def cache_lock(ctx: Context) -> BatchLock:
    """The shared-cache mutex for one short critical section."""
    return BatchLock(ctx.state / CACHE_LOCK, ctx.owner)


def acquire_with_wait(lock: BatchLock, wait: float,
                      *, poll: float = CACHE_LOCK_POLL) -> BatchLock:
    """Acquire ``lock``, retrying until ``wait`` seconds have elapsed."""
    deadline = time.monotonic() + max(0.0, float(wait))
    while True:
        try:
            return lock.acquire()
        except LockError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(min(poll, max(0.0, deadline - time.monotonic())))


def build_limiter(adapter_name: str) -> RateLimiter:
    if adapter_name == "fixture":
        return RateLimiter(0.0)
    interval = max(0.25, float(os.environ.get("UNIRANK_220_MIN_INTERVAL", "1.0")))
    retry = 1 if os.environ.get("UNIRANK_220_ALLOW_ONE_RETRY") == "1" else 0
    return RateLimiter(interval, retry)


def build_adapter(adapter_name: str, fixture: str | None, limiter: RateLimiter,
                  batch: Path, base_url: str | None = None) -> tuple[CachedWikipediaAdapter, Any]:
    if adapter_name == "fixture":
        if not fixture:
            raise SystemExit("--fixture is required with --adapter fixture")
        inner = Fixture220Adapter(fixture)
    else:
        inner = Http220Adapter(base_url=base_url, limiter=limiter)
    batch.mkdir(parents=True, exist_ok=True)
    return CachedWikipediaAdapter(inner, batch / "cache", limiter), inner


def build_context(args) -> Context:
    batch = Path(args.batch)
    for sub in ("state", "schools", "cache", "status"):
        (batch / sub).mkdir(parents=True, exist_ok=True)
    # The production status transport may only run in the real mode: HTTP gate
    # plus both pinned OpenCode extractors. No fixture/local status publishing.
    if getattr(args, "status", False):
        if not (args.adapter == "http" and args.facts_extractor == "opencode"
                and args.profile_extractor == "opencode"):
            raise SystemExit("--status requires --adapter http and both opencode extractors")
    limiter = build_limiter(args.adapter)
    adapter, inner = build_adapter(args.adapter, args.fixture, limiter, batch, getattr(args, "base_url", None))
    if args.facts_extractor == "fixture":
        facts = FixtureExtractionAdapter()
    else:
        facts = OpenCodeExtractionAdapter(cache=batch / "cache", replay=False)
    if args.profile_extractor == "fixture":
        profile = FixtureProfileExtractor()
    else:
        profile = OpenCodeProfileExtractor(cache=batch / "cache", replay=False)
    queue = DurableQueue(batch / "state" / "queue", max_attempts=args.max_attempts,
                         lease_seconds=args.lease_seconds)
    transport = "localprod" if getattr(args, "status", False) else "disabled"
    emitter = Emitter(transport, db_path=batch / "status" / "events.db",
                      event_log_path=batch / "status-events.jsonl",
                      outbox_path=batch / "status-outbox.local.jsonl")
    projection = Path(args.projection) if getattr(args, "projection", None) else None
    baseline = Path(args.baseline) if getattr(args, "baseline", None) else None
    run_id = f"{args.owner}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    ctx = Context(batch=batch, adapter=adapter, inner=inner, facts=facts, profile=profile,
                  queue=queue, emitter=emitter, owner=args.owner, lease_seconds=args.lease_seconds,
                  dictionary=Path(args.dictionary), projection=projection, baseline=baseline,
                  run_id=run_id)
    scan_path = batch / "scan.json"
    if scan_path.is_file():
        try:
            ctx.input_epoch = json.loads(scan_path.read_text(encoding="utf-8")).get("input_epoch")
        except (OSError, ValueError):
            pass
    return ctx


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def fingerprint(qid: str, revisions: dict[str, int], primary: str | None,
                extraction_versions: dict[str, str]) -> str:
    payload = {
        "qid": qid,
        "revisions": {k: int(v) for k, v in sorted(revisions.items())},
        "primary_language": primary,
        "versions": dict(sorted(extraction_versions.items())),
    }
    return sha256_bytes(canonical_bytes(payload))[:16]


def _versions(ctx: Context) -> dict[str, str]:
    return {
        "facts": getattr(ctx.facts, "version", "unknown"),
        "profile": getattr(ctx.profile, "version", "unknown"),
        "extraction": EXTRACTION_VERSION,
        "production": PRODUCTION_VERSION,
    }


def discover(ctx: Context, item: dict[str, Any]) -> dict[str, Any]:
    """Resolve sitelinks and probe the latest revision for one school.

    Discovery performs network I/O and must not hold a batch-global cache
    lock. The adapter takes short per-entity/per-title locks only around
    same-key single-flight fetch and index commit; different schools proceed
    concurrently. A timeout raises :class:`CacheContention` for the queue
    layer to defer without consuming a business attempt.
    """
    return _discover_locked(ctx, item)


def _discover_locked(ctx: Context, item: dict[str, Any]) -> dict[str, Any]:
    qid = item["qid"]
    entity = ctx.adapter.get_wikidata(qid)
    links = wikipedia_sitelinks(entity)
    if not links.get("en"):
        raise MissingPage(f"{qid} has no English sitelink")
    notes: list[str] = []
    review_required = bool(item.get("language_review_required"))
    if item.get("language_review_required"):
        notes.append(item.get("language_reason") or "country language needs review")
    roster_name = item.get("expected_name")
    # Bind the gateway-resolved English title as the expected name. A roster
    # display name may legitimately differ (parentheses, "University of X");
    # record the mismatch for review, never reject the subject over it.
    expected_name = links["en"]
    if roster_name and roster_name != expected_name:
        notes.append(f"en_sitelink_title_differs_from_roster: roster={roster_name!r} "
                     f"en={expected_name!r}")
        review_required = True
    primary = item.get("forced_primary_language") or item.get("language_hint")
    if primary and primary != "en" and primary not in links:
        notes.append(f"primary language {primary!r} has no sitelink; English only until reviewed")
        review_required = True
        primary = None
    if not primary:
        review_required = True
        notes.append("no primary-language edition assumed; English only")

    languages = ["en"] + ([primary] if primary and primary != "en" else [])
    # De-duplicate languages (English may also be the forced primary).
    languages = list(dict.fromkeys(languages))
    titles = {lang: links[lang] for lang in languages}
    revisions: dict[str, int] = {}
    pages: dict[str, Any] = {}
    for lang in languages:
        page = ctx.adapter.get_wikipedia(lang, titles[lang])
        if page.qid and page.qid != qid:
            raise AdapterError(f"{lang} page declares {page.qid}")
        revisions[lang] = int(page.revision_id)
        pages[lang] = page

    # Pin the probed revisions so the pipeline and the shared cache agree and a
    # revision change between discovery and fetch is refused.
    if isinstance(ctx.inner, Http220Adapter):
        ctx.inner.pins[qid] = dict(revisions)
        ctx.inner.bind(qid, entity)

    return {
        "qid": qid,
        "entity": entity,
        "links": links,
        "languages": languages,
        "primary": primary,
        "titles": titles,
        "revisions": revisions,
        "pages": pages,
        "notes": notes,
        "expected_name": expected_name,
        "language_review_required": review_required,
    }


# ---------------------------------------------------------------------------
# Per-school processing
# ---------------------------------------------------------------------------


def _blocks(ctx: Context, school: Path, qid: str) -> list[dict[str, Any]]:
    selection = json.loads((school / "selection" / f"{qid}.json").read_text(encoding="utf-8"))
    entity = json.loads((school / "cache" / "wikidata" / f"{qid}.json").read_text(encoding="utf-8"))
    links = wikipedia_sitelinks(entity)
    langs = ["en"] + ([selection["primary_language"]]
                      if selection.get("primary_language") and selection["primary_language"] != "en" else [])
    records = read_jsonl(school / "records.jsonl")
    evidence = {r["language"]: r["id"] for r in records
                if r["kind"] == "Evidence" and r.get("origin") == "wiki"}
    replay = Replay220Adapter(ctx.cache)
    blocks = []
    for lang in langs:
        title = links.get(lang)
        if not title:
            continue
        page = replay.get_wikipedia(lang, title)
        blocks.append({"language": page.language, "title": page.title, "body": page.body,
                       "body_format": page.body_format, "evidence_id": evidence.get(lang),
                       "revision_id": page.revision_id})
    return blocks


def _pages(ctx: Context, school: Path, qid: str) -> list[dict[str, Any]]:
    selection = json.loads((school / "selection" / f"{qid}.json").read_text(encoding="utf-8"))
    entity = json.loads((school / "cache" / "wikidata" / f"{qid}.json").read_text(encoding="utf-8"))
    links = wikipedia_sitelinks(entity)
    langs = ["en"] + ([selection["primary_language"]]
                      if selection.get("primary_language") and selection["primary_language"] != "en" else [])
    replay = Replay220Adapter(ctx.cache)
    return [vars(replay.get_wikipedia(lang, links[lang])) for lang in langs if links.get(lang)]


def _new_cache_files(ctx: Context, before: set[Path]) -> list[dict[str, Any]]:
    after = set()
    for kind in ("facts", "tags", "profile"):
        folder = ctx.cache / kind
        if folder.is_dir():
            after.update(folder.glob("*.json"))
    calls = []
    for path in sorted(after - before):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            meta = data.get("provenance") or {}
            tokens = meta.get("tokens") or {}
            call_id = meta.get("call_id")
            if call_id and all(isinstance(tokens.get(k), int) for k in ("input", "output")):
                calls.append({"call_id": call_id, "tokens": tokens["input"] + tokens["output"]})
        except (OSError, ValueError):
            continue
    return calls


def _snapshot_cache(ctx: Context) -> set[Path]:
    files: set[Path] = set()
    for kind in ("facts", "tags", "profile"):
        folder = ctx.cache / kind
        if folder.is_dir():
            files.update(folder.glob("*.json"))
    return files


def _projection_state(ctx: Context) -> tuple[Any, set[str]]:
    if not ctx.projection or not ctx.projection.is_file():
        return None, set()
    from .live_tags import load_snapshot

    snapshot = load_snapshot(ctx.projection)
    return snapshot, set(snapshot.get("entities", {}))


def _run_tags(ctx: Context, school: Path, qid: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    from .live_tags import structured, summarize, wikipedia
    from .tags import decide

    dictionary = load_dictionary(ctx.dictionary)
    labels = dictionary["labels"]
    snapshot, projected = _projection_state(ctx)
    found = wikipedia(qid, pages, labels, ctx.cache, False)
    results = []
    for spec in labels:
        rows = found.get(spec["id"], [])
        if snapshot is not None and qid in projected:
            evidence = structured(snapshot, qid, spec)
        else:
            evidence = {"asserted": False, "claims": [], "snapshot_verified": False,
                        "snapshot_version": None, "property": spec["wikidata"]["property"],
                        "object": spec["wikidata"]["object"], "lastrevid": None,
                        "checked_statements": None, "target_lastrevid": None}
        case = {"qid": qid, "label": spec["id"], "case_id": f"prod-{qid}-{spec['id']}",
                "expected": "unscored", "scenario": "production", "fixture": False,
                "evidence_origin": "wikipedia_run"}
        wiki = {"status": summarize(rows, qid, spec["id"]), "evidence": rows,
                "checked_revisions": {p["language"]: p["revision_id"] for p in pages}}
        results.append(decide(case, spec, evidence, wiki))
    report = save_report(dictionary, results, school, snapshot)
    write_json(school / "tag-projection.json", {
        "qid": qid,
        "projection_pending": not (snapshot is not None and qid in projected),
        "reason": ("structural projection present" if snapshot is not None and qid in projected
                   else "no audited structural projection for this subject; dual-source pending supplement"),
    })
    return report


def _persisted_calls(ctx: Context, before: set[Path]) -> list[dict[str, Any]]:
    """New model-call cache files produced this attempt (counted even on failure)."""
    return _new_cache_files(ctx, before)


class LiveHeartbeat:
    """Independent heartbeat for the resident consumer.

    Runs on its own daemon thread and reads the live queue through its own
    **read-only** sqlite connection, so a model call that blocks the consumer
    for minutes can never delay a beat, and no sqlite connection is ever shared
    across threads. It beats immediately on start and then every ``interval``
    seconds (30s by default). One id per 30s bucket: a second beat inside the
    same bucket is byte identical and deduped by the receiver, never a resend
    with a different ``at`` (which is what makes ``--verify`` fail).
    """

    def __init__(self, db_path: str | Path, emit: Callable[[int, int], Any],
                 interval: float = HEARTBEAT_SECONDS):
        self.db_path = Path(db_path)
        self.interval = max(0.01, float(interval))
        self._emit = emit
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last = {status: 0 for status in STATUSES}

    def counts(self) -> dict[str, int] | None:
        try:
            uri = self.db_path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            try:
                rows = conn.execute(
                    "SELECT status, COUNT(*) FROM messages GROUP BY status").fetchall()
            finally:
                conn.close()
        except (sqlite3.Error, OSError, ValueError):
            return None
        counts = {status: 0 for status in STATUSES}
        for status, total in rows:
            if status in counts:
                counts[status] = int(total)
        return counts

    def beat(self) -> Any:
        counts = self.counts()
        if counts is None:
            counts = dict(self._last)  # keep beating; never publish a fake zero backlog
        else:
            self._last = dict(counts)
        return self._emit(counts.get(LEASED, 0), counts.get(PENDING, 0) + counts.get(LEASED, 0))

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.beat()
            except Exception:  # monitoring must never kill the beat
                pass

    def start(self) -> "LiveHeartbeat":
        if self._thread is not None:
            return self
        try:
            self.beat()
        except Exception:
            pass
        self._thread = threading.Thread(target=self._loop, name="unirank-heartbeat", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5.0)


def task_event_id(msg) -> str:
    """Stable task identity for one *real* attempt: qid + claim stamp + attempt no.

    A queue retry is a new claim and therefore a new event; a duplicate send
    from the same attempt is the same id. Discovery failures are part of the
    attempt, so they carry the same identity as any other failure.
    """
    return f"task:{msg.qid}:{float(msg.updated_at):.3f}:{int(msg.attempts)}"


# Volatile fields never take part in a content comparison: they change on every
# run and would otherwise turn every row into a permanent "updated".
_VOLATILE = ("recorded_at", "captured_at", "retrieved_at", "decided_at", "observed_at")


def _content(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in _VOLATILE}


def _business_delta(base: list[dict[str, Any]], current: list[dict[str, Any]],
                    key: Callable[[dict[str, Any]], str]) -> tuple[int, int]:
    """(added, updated) by stable business key and real content difference."""
    prior = {key(row): _content(row) for row in base}
    added = updated = 0
    for row in current:
        identity = key(row)
        if identity not in prior:
            added += 1
        elif prior[identity] != _content(row):
            updated += 1
    return added, updated


def _prior_school_dir(ctx: Context, qid: str, current: Path) -> Path | None:
    """Newest *other* complete run of the same school in this batch, if any."""
    best: tuple[str, Path] | None = None
    for meta_path in (ctx.schools / qid).glob("*/run-meta.json"):
        run_dir = meta_path.parent
        if run_dir == current:
            continue
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("status") != "complete" or not data.get("validation", {}).get("ok"):
            continue
        stamp = data.get("ended_at") or data.get("started_at") or ""
        if best is None or stamp > best[0]:
            best = (stamp, run_dir)
    return best[1] if best else None


def _prior_meta(prior: Path) -> dict[str, Any]:
    try:
        return json.loads((prior / "run-meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _has_value(value: Any) -> bool:
    return value not in (None, "", [], {})


def _rebind_prior_candidates(qid: str, candidates: list[dict[str, Any]],
                             blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Verify a validated prior run's candidates against this run's evidence.

    A prior candidate is kept only when it still has a value, its excerpt is
    verbatim in the same-language page of this run, and its evidence resolves
    in this run; evidence ids are rebound to this run (they are stable per
    qid+language, so a same-revision upgrade stays byte-identical). Anything
    that cannot be re-verified is dropped and its field becomes missing.
    """
    by_language = {block.get("language"): block for block in blocks}
    current_evidence = {lang: block.get("evidence_id") for lang, block in by_language.items()}
    resolvable = {eid for eid in current_evidence.values() if eid}
    kept: list[dict[str, Any]] = []
    covered: list[str] = []
    for row in candidates:
        field = row.get("field")
        if row.get("qid") != qid or field not in FIELD_BY_KEY or not _has_value(row.get("value")):
            continue
        block = by_language.get(row.get("language"))
        excerpt = row.get("excerpt") or ""
        if block is None or not excerpt or excerpt not in (block.get("body") or ""):
            continue
        evidence_ids = [eid for eid in row.get("evidence_ids") or [] if eid in resolvable]
        if not evidence_ids:
            evidence_ids = [current_evidence[lang]
                            for lang in sorted(row.get("source_languages") or [])
                            if current_evidence.get(lang)]
        if not evidence_ids:
            continue
        bound = dict(row)
        bound["evidence_ids"] = evidence_ids
        bound["revision_id"] = block.get("revision_id")
        kept.append(bound)
        covered.append(field)
    return kept, covered


def _profile_supplement(prior: Path | None, disc: dict[str, Any],
                        blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]] | None:
    """Plan a same-revision, same-primary-language version upgrade.

    Returns ``(kept_candidates, missing_fields)`` when a historically validated
    run covers exactly the same qid, languages/revisions and primary language;
    ``None`` means "extract normally" (first run, revision or primary-language
    change, or nothing verifiable to keep).
    """
    if prior is None:
        return None
    meta = _prior_meta(prior)
    if meta.get("revisions") != disc["revisions"]:
        return None
    if meta.get("primary_language") != disc["primary"]:
        return None
    kept, covered = _rebind_prior_candidates(
        meta.get("qid") or "", ProfileStore(prior).load_candidates(), blocks)
    if not covered:
        return None
    seen = set(covered)
    return kept, [key for key in FIELD_KEYS if key not in seen]


def _report_output(ctx: Context, qid: str, school: Path, fp: str) -> None:
    """Report real added/updated items for this school against what is already known.

    The reference is the sealed baseline plus this batch's previous run of the
    same school (a revision bump compares against the older revision). Identity
    is the business key (record id, ``qid|field``, ``tag record_id``) and only a
    genuine content difference counts as ``updated``; unchanged rows are silent.
    """
    base_facts = [r for r in _baseline_rows(ctx, "records.jsonl")
                  if r["kind"] == "Observation"
                  and r.get("entity_id", "").removeprefix("uni.") == qid]
    base_candidates = [r for r in _baseline_rows(ctx, "candidates/profile-candidates.jsonl")
                       if r.get("qid") == qid]
    base_tags = [r for r in _baseline_rows(ctx, "tag-records.jsonl") if r.get("qid") == qid]

    prior = _prior_school_dir(ctx, qid, school)
    if prior is not None:
        base_facts += [r for r in read_jsonl(prior / "records.jsonl") if r["kind"] == "Observation"]
        base_candidates += ProfileStore(prior).load_candidates()
        base_tags += read_jsonl(prior / "tag-records.jsonl")

    current_facts = [r for r in read_jsonl(school / "records.jsonl") if r["kind"] == "Observation"]
    partitions = (
        ("facts", base_facts, current_facts, lambda r: r["id"]),
        ("candidates", base_candidates, ProfileStore(school).load_candidates(),
         lambda r: f"{r['qid']}|{r['field']}"),
        ("tags", base_tags, read_jsonl(school / "tag-records.jsonl"), lambda r: r["record_id"]),
    )
    for partition, base, current, key in partitions:
        added, updated = _business_delta(base, current, key)
        if added:
            ctx.emitter.output("added", added, f"{partition}:{qid}:added:{fp}")
        if updated:
            ctx.emitter.output("updated", updated, f"{partition}:{qid}:updated:{fp}")


def _attempt_directory(ctx: Context, qid: str, fingerprint: str, msg) -> Path:
    generation = int(getattr(msg, "lease_generation", 0) or 0)
    token = getattr(msg, "lease_token", None) or uuid.uuid4().hex
    safe_token = "".join(ch for ch in str(token)[:12] if ch.isalnum()) or "notoken"
    return ctx.schools / qid / ".attempts" / f"{fingerprint}.g{generation}.{safe_token}"


def _promote_attempt_directory(ctx: Context, src: Path, dst: Path, *,
                               qid: str, fingerprint: str,
                               generation: int) -> None:
    """Atomically promote one fenced attempt directory to the stable run dir.

    The caller must already have extended/validated the queue lease.  A
    cross-process promotion lock plus the persisted generation prevents an old
    attempt from replacing a newer promoted result.  The previous stable tree is
    renamed aside rather than deleted, giving a local rollback path.
    """
    lock_name = hashlib.sha256(f"{qid}\0{fingerprint}".encode()).hexdigest()[:24]
    lock = BatchLock(ctx.state / "locks" / f"promote-{lock_name}.lock", ctx.owner)
    acquire_with_wait(lock, wait=10.0, poll=0.05)
    backup: Path | None = None
    try:
        dst_meta = dst / "run-meta.json"
        if dst_meta.is_file():
            try:
                current = json.loads(dst_meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                current = {}
            current_generation = int(current.get("lease_generation") or 0)
            if current_generation > generation:
                raise LeaseFenced(
                    f"refusing generation {generation} over {current_generation}"
                )

        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            retired_root = dst.parent / ".retired"
            retired_root.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = retired_root / f"{fingerprint}.{stamp}.g{generation}"
            shutil.move(str(dst), str(backup))
        try:
            shutil.move(str(src), str(dst))
        except BaseException:
            if backup is not None and backup.exists() and not dst.exists():
                shutil.move(str(backup), str(dst))
            raise
        fsync_directory(dst.parent)
    finally:
        lock.release()


def run_school(ctx: Context, msg) -> dict[str, Any]:
    qid = msg.qid
    item = msg.as_input()
    task_id = task_event_id(msg)
    lease_token = getattr(msg, "lease_token", None)
    lease_generation = int(getattr(msg, "lease_generation", 0) or 0)
    lease_owner = getattr(msg, "lease_owner", None) or ctx.owner
    before = _snapshot_cache(ctx)

    disc: dict[str, Any] | None = None
    fp: str | None = None
    school: Path | None = None
    meta_path: Path | None = None
    meta: dict[str, Any] = {}
    validation: dict[str, Any] = {"ok": False, "issues": ["not run"], "records": 0, "errors": 0}
    checkpoint: dict[str, Any] = {"done": {}, "failed": {}}
    resolved = False
    profile_counts = {"kept": 0, "added": 0, "replaced": 0}
    profile_ok = False
    profile_mode = "none"
    tag_count = 0
    candidate_count = 0
    observation_count = 0
    result: dict[str, Any] = {}
    ok = False
    phase = "discover"

    def persist_phase(next_phase: str) -> None:
        nonlocal phase
        phase = next_phase
        if meta_path is not None and meta:
            meta.update(phase=phase, phase_at=now_iso())
            write_json(meta_path, meta)

    try:
        # Discovery belongs to the attempt: a MissingPage/AdapterError here is a
        # failed attempt and must not produce a second task event downstream.
        disc = discover(ctx, item)
        fp = fingerprint(qid, disc["revisions"], disc["primary"], _versions(ctx))
        stable_school = ctx.schools / qid / fp
        stable_meta_path = stable_school / "run-meta.json"

        existing: dict[str, Any] = {}
        if stable_meta_path.is_file():
            try:
                existing = json.loads(stable_meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing = {}

        if existing.get("status") == "complete" and existing.get("validation", {}).get("ok"):
            # Stable run dir already validated for this fingerprint: no re-run,
            # and therefore no task event — a reuse is not an attempt.
            if not ctx.queue.ack(
                qid, EXTRACTION_VERSION, disc["revisions"], owner=lease_owner,
                lease_token=lease_token,
                digest=digest_item(dict(item, revisions=disc["revisions"]),
                                   EXTRACTION_VERSION),
            ):
                raise LeaseFenced(f"stale lease cannot reuse completed run for {qid}")
            return {"qid": qid, "ok": True, "reused": True, "fingerprint": fp}

        # Discovery may have taken long enough for the lease to expire. Do not
        # create an attempt tree unless this generation is still active.
        if not ctx.queue.lease_active(qid, owner=lease_owner, lease_token=lease_token):
            raise LeaseFenced(f"lease lost before attempt artifacts for {qid}")

        school = _attempt_directory(ctx, qid, fp, msg)
        school.mkdir(parents=True, exist_ok=True)
        meta_path = school / "run-meta.json"

        # Persist the first-run input snapshot and start time so a retry keeps the
        # same input hash (the pipeline refuses a changed live input) and the same
        # run identity. Recover the first started_at from the last promoted meta.
        run_item = dict(item)
        run_item["revisions"] = dict(disc["revisions"])
        if disc["primary"]:
            run_item["forced_primary_language"] = disc["primary"]
        run_item["expected_name"] = disc["expected_name"]
        persisted_input = existing.get("input") or run_item
        started_at = existing.get("started_at") or now_iso()

        phase = "pipeline"
        meta = {
            "contract_version": VERSION, "production_version": PRODUCTION_VERSION,
            "qid": qid, "fingerprint": fp, "status": "running",
            "run_id": ctx.run_id, "attempts": getattr(msg, "attempts", None),
            "attempt_id": school.name, "lease_generation": lease_generation,
            "attempt_dir": str(school.relative_to(ctx.batch)),
            "phase": phase, "phase_at": now_iso(),
            "started_at": started_at, "input": persisted_input,
            "input_epoch": ctx.input_epoch, "revisions": disc["revisions"],
            "languages": disc["languages"], "primary_language": disc["primary"],
            "language_review_required": disc["language_review_required"], "notes": disc["notes"],
            "versions": _versions(ctx),
        }
        write_json(meta_path, meta)

        run_obj = build_input(f"run-{qid}-{fp}", [persisted_input], started_at)

        result = run_pipeline(run_obj, ctx.adapter, ctx.facts, school, replay=False, resume=True)
        validation = validate_output(school, cache_dir=ctx.cache)
        checkpoint = json.loads((school / "checkpoint.json").read_text(encoding="utf-8"))
        resolved = qid in checkpoint.get("done", {}) and qid not in checkpoint.get("failed", {})

        if resolved:
            persist_phase("profile")
            blocks = _blocks(ctx, school, qid)
            supplement = _profile_supplement(_prior_school_dir(ctx, qid, school), disc, blocks)
            if supplement is None:
                # First run, or a revision/primary-language change: full extract.
                profile = ctx.profile.extract_profile(qid, blocks)
                profile_counts = ProfileStore(school).merge(qid, profile["candidates"],
                                                            profile["gaps"])
                profile_mode = "full"
            else:
                # Same revisions and primary language, only the versions moved:
                # keep the verified old candidates and ask the model for the
                # missing field names alone. No missing field means no call.
                kept, missing = supplement
                store = ProfileStore(school)
                if kept:
                    store.merge(qid, kept, [])
                profile_counts = {"kept": len(kept), "added": 0, "replaced": 0}
                profile_mode = "reuse" if not missing else "supplement"
                if missing:
                    wanted = set(missing)
                    profile = ctx.profile.extract_profile(qid, blocks, fields=list(missing))
                    fresh = [row for row in profile.get("candidates", [])
                             if row.get("field") in wanted]
                    gaps = [row for row in profile.get("gaps", [])
                            if row.get("field") in wanted]
                    merged = store.merge(qid, fresh, gaps)
                    profile_counts = {"kept": len(kept), "added": merged["added"],
                                      "replaced": merged["replaced"]}
            profile_ok = validate_profiles(school)["ok"]
            candidate_count = len(ProfileStore(school).load_candidates())
            persist_phase("tags")
            try:
                _run_tags(ctx, school, qid, _pages(ctx, school, qid))
                tag_count = len(tag_query(school, qid=qid))
            except AdapterError as exc:
                profile_ok = False
                (school / "errors.jsonl").open("a", encoding="utf-8").write(
                    json.dumps({"code": "TAG_ERROR", "qid": qid, "detail": str(exc),
                                "contract_version": VERSION,
                                "scope": "tags", "action": "isolate", "occurred_at": now_iso()}) + "\n")

        records = read_jsonl(school / "records.jsonl")
        observation_count = sum(1 for r in records if r["kind"] == "Observation")
        ok = bool(validation["ok"] and profile_ok and resolved)
    except CacheContention as exc:
        # A bounded same-key cache wait is not a failed extraction attempt.
        # Persist the phase for sampling but do not emit a terminal task event;
        # _process_pass asks the queue to delay this QID without nack attempts.
        if school is not None and meta_path is not None and meta:
            meta.update(status="deferred_cache", deferred_at=now_iso(),
                        phase=phase, defer_scope=exc.scope,
                        error=f"{type(exc).__name__}: {exc}", validation=validation,
                        profile=profile_counts, profile_mode=profile_mode,
                        tags=tag_count, resolved=resolved, pipeline=result)
            write_json(meta_path, meta)
        for call in _persisted_calls(ctx, before):
            ctx.emitter.usage(call["tokens"], call["call_id"])
        raise
    except Exception as exc:
        if school is not None and meta_path is not None and meta:
            meta.update(status="failed", ended_at=now_iso(), phase=phase,
                        error=f"{type(exc).__name__}: {exc}", validation=validation,
                        profile=profile_counts, profile_mode=profile_mode,
                        tags=tag_count, resolved=resolved, pipeline=result)
            write_json(meta_path, meta)
        # Actual new calls are still counted even when the school failed midway.
        for call in _persisted_calls(ctx, before):
            ctx.emitter.usage(call["tokens"], call["call_id"])
        # Exactly one task event for this real attempt (pipeline, discovery or
        # any other failure). The caller must never emit a second one.
        ctx.emitter.task(False, task_id)
        raise

    meta.update(status="complete" if ok else "failed", ended_at=now_iso(),
                phase="complete" if ok else phase,
                validation=validation, profile=profile_counts, profile_mode=profile_mode,
                tags=tag_count, resolved=resolved, pipeline=result)

    write_json(meta_path, meta)

    promotion_generation: int | None = None
    if ok:
        # Fence the local promotion window before moving any attempt artifact
        # into the stable fingerprint directory.
        promotion_generation = ctx.queue.protect_artifact_promotion(
            qid, owner=lease_owner, lease_token=lease_token,
            grace_seconds=PROMOTION_GRACE_SECONDS,
        )
        if promotion_generation is None:
            meta.update(promotion_state="rejected_lease", lease_fenced_at=now_iso())
            write_json(meta_path, meta)
            raise LeaseFenced(f"lease lost before promotion for {qid}")
        meta["promotion_state"] = "ready"
        meta["promotion_generation"] = promotion_generation
        write_json(meta_path, meta)

    calls = _persisted_calls(ctx, before)
    for call in calls:
        ctx.emitter.usage(call["tokens"], call["call_id"])

    if ok:
        # Only real deltas, keyed by business identity and compared content-wise
        # against the baseline/previous run: a revision bump is "updated", not
        # "everything added again".
        _report_output(ctx, qid, school, fp)
        _promote_attempt_directory(
            ctx, school, stable_school, qid=qid, fingerprint=fp,
            generation=lease_generation,
        )
        if not ctx.queue.ack(
            qid, EXTRACTION_VERSION, disc["revisions"], owner=lease_owner,
            lease_token=lease_token,
            digest=digest_item(persisted_input, EXTRACTION_VERSION),
        ):
            raise LeaseFenced(f"terminal ack rejected after promotion for {qid}")
        # One success event only after artifacts are promoted and the queue ack
        # is fenced to this lease generation.
        ctx.emitter.task(True, task_id)
    else:
        detail = "validation failed"
        if not resolved:
            detail = "pipeline isolated the school (see errors.jsonl)"
        elif not profile_ok:
            detail = "profile validation failed"
        queue_status = ctx.queue.nack(
            qid, detail, owner=lease_owner, lease_token=lease_token
        )
        ctx.emitter.task(False, task_id)
        if queue_status == LEASED:
            raise LeaseFenced(f"terminal nack rejected for {qid}")
    return {"qid": qid, "ok": ok, "fingerprint": fp, "reused": False,
            "records": validation.get("records", 0), "candidates": profile_counts,
            "profile_mode": profile_mode,
            "tags": tag_count, "observations": observation_count,
            "candidate_rows": candidate_count, "calls": len(calls),
            "errors": validation.get("errors", 0)}


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _skip_pilot_qids(ctx: Context) -> set[str]:
    if not ctx.baseline:
        return set()
    path = ctx.baseline / "tag-records.jsonl"
    if not path.is_file():
        return set()
    return {r["qid"] for r in read_jsonl(path)}


def _seed_cache(ctx: Context, source: str | Path) -> int:
    """Copy an existing pilot run's 220 cache into this batch (never overwrite).

    ``<pilot-run>/cache/{wikipedia,wikidata}`` is reused file-by-file; an
    existing newer revision in the destination always wins.
    """
    src = Path(source) / "cache"
    copied = 0
    for kind in ("wikipedia", "wikidata"):
        origin = src / kind
        if not origin.is_dir():
            continue
        for path in origin.rglob("*.json"):
            target = ctx.cache / kind / path.relative_to(origin)
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied += 1
    return copied


def cmd_scan(args) -> int:
    ranking = Path(args.ranking) if args.ranking else resolve_ranking_path(args.catalog)
    duplicate_qids: list[str] = []
    items = import_ranking(ranking, duplicates=duplicate_qids)
    if args.limit:
        items = items[: args.limit]
    # One row per QID: a duplicated roster entry must never become two attempts.
    unique, seen = [], set()
    for item in items:
        if item.qid in seen:
            continue
        seen.add(item.qid)
        unique.append(item)
    duplicates = len(duplicate_qids) + (len(items) - len(unique))
    items = unique

    # Scans are serialised by their own lock, never by the consumer's: a
    # resident consumer holds ``consumer.lock`` for its whole lifetime, and an
    # incremental scan must still be able to run beside it. Shared-cache
    # safety comes from the short ``cache.lock`` taken per school in
    # ``discover`` (and around a cache seed); a ``--defer-discovery`` scan that
    # only inserts new schools touches no cache and therefore needs no more.
    lock = BatchLock(Path(args.batch) / "state" / SCAN_LOCK, args.owner)
    try:
        lock.acquire()
    except LockError as exc:
        print(json.dumps({"error": "locked", "detail": str(exc), "lock": "scan"},
                         ensure_ascii=False))
        return 2
    ctx = None
    try:
        ctx = build_context(args)
        ctx.input_epoch = int(ranking.stat().st_mtime) if ranking.is_file() else None
        seeded = 0
        if args.seed_cache:
            # Seeding writes the shared cache: same short process lock, never
            # held past the copy itself.
            guard = cache_lock(ctx)
            acquire_with_wait(guard, ctx.cache_lock_wait)
            try:
                seeded = _seed_cache(ctx, args.seed_cache)
            finally:
                guard.release()
        reused = set() if args.include_pilot else _skip_pilot_qids(ctx)
        # Drop pins/pages from the previous discovery round before probing.
        if isinstance(ctx.inner, Http220Adapter):
            ctx.inner.reset_round()
        # Deferred rosters carry no revisions: insert new QIDs only and leave
        # every existing row's status alone, so a rescan never re-queues a
        # school that already finished.
        insert_only = bool(args.defer_discovery)
        counts: dict[str, int] = {}
        scanned, deferred, blocked, cache_busy = [], [], [], []

        def _enqueue(entry: dict[str, Any]) -> None:
            # Each school is queued as soon as it is known: a scan interrupted
            # halfway keeps everything it already discovered, and the resident
            # consumer can start on those schools while the scan continues.
            for key, value in ctx.queue.enqueue([entry], EXTRACTION_VERSION,
                                                insert_only=insert_only).items():
                counts[key] = counts.get(key, 0) + int(value)

        for item in items:
            if item.qid in reused:
                continue
            roster_item = item.as_item()
            if args.defer_discovery:
                # Enqueue straight from the roster; discovery runs at consume
                # time. Revisions are probed then, not probed for the whole
                # thousand-school roster up front.
                deferred.append(roster_item)
                _enqueue(roster_item)
                continue
            try:
                disc = discover(ctx, roster_item)
            except CacheContention as exc:
                # A same-key cache wait is not a bad school and must not be
                # dead-lettered by a scan. Keep the already durable queue state
                # and report it separately for a later scan/consumer pass.
                cache_busy.append({"qid": item.qid, "scope": exc.scope,
                                   "detail": str(exc)[:200]})
                continue
            except (MissingPage, AdapterError, RateLimited) as exc:
                blocked.append({"qid": item.qid, "error": type(exc).__name__, "detail": str(exc)[:200]})
                continue
            entry = dict(roster_item, expected_name=disc["expected_name"],
                         revisions=disc["revisions"],
                         **({"forced_primary_language": disc["primary"]}
                            if disc["primary"] else {}))
            scanned.append(entry)
            _enqueue(entry)
        write_json(ctx.batch / "scan.json", {
            "ranking": str(ranking.name), "input_epoch": ctx.input_epoch,
            "imported": len(items), "duplicate_qids": duplicates,
            "reused_pilot": len(reused & {i.qid for i in items}),
            "defer_discovery": bool(args.defer_discovery),
            "discovered": len(scanned), "deferred": len(deferred),
            "blocked": blocked, "cache_busy": cache_busy, "enqueue": counts,
            "run_id": ctx.run_id,
            "seeded_cache_files": seeded, "checked_at": now_iso(),
        })
        print(json.dumps({"imported": len(items), "discovered": len(scanned),
                          "deferred": len(deferred), "blocked": len(blocked),
                          "cache_busy": len(cache_busy),
                          "enqueue": counts}, ensure_ascii=False, indent=2))
        return 0 if not blocked else 1
    finally:
        if ctx is not None:
            ctx.close()
        lock.release()


def _process_pass(ctx: Context, limit: int) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    claimed = []
    while len(claimed) < limit:
        msg = ctx.queue.claim(ctx.owner, ctx.lease_seconds)
        if msg is None:
            break
        claimed.append(msg)
    for msg in claimed:
        started = time.monotonic()
        lease_owner = getattr(msg, "lease_owner", None) or ctx.owner
        # run_school emits exactly one task event per real business attempt,
        # including discovery failure. Cache contention is not a business
        # attempt and is deferred before the generic failure path.
        try:
            result = run_school(ctx, msg)
            result["duration_ms"] = round((time.monotonic() - started) * 1000)
            results.append(result)
        except LeaseFenced as exc:
            row = ctx.queue.get(msg.qid)
            results.append({
                "qid": msg.qid,
                "ok": False,
                "deferred": "lease_fenced",
                "queue_status": row.status if row else "unknown",
                "phase": "lease_fence",
                "run_id": ctx.run_id,
                "attempts": msg.attempts,
                "lease_generation": getattr(msg, "lease_generation", 0),
                "error": str(exc),
                "duration_ms": round((time.monotonic() - started) * 1000),
            })
        except CacheContention as exc:
            status = ctx.queue.defer_cache_contention(
                msg.qid,
                f"{exc.scope}: {exc}",
                retry_after=exc.retry_after,
                owner=lease_owner,
                lease_token=msg.lease_token,
                category=exc.scope,
            )
            row = ctx.queue.get(msg.qid)
            results.append({
                "qid": msg.qid,
                "ok": False,
                "deferred": "cache_contention",
                "queue_status": status,
                "phase": exc.scope,
                "run_id": ctx.run_id,
                "attempts": msg.attempts,
                "defer_count": row.defer_count if row else None,
                "retry_after": (row.lease_expires_at - time.time()) if row and row.lease_expires_at else None,
                "duration_ms": round((time.monotonic() - started) * 1000),
            })
        except RateLimited as exc:
            ctx.queue.set_throttle(exc.retry_after)
            ctx.queue.nack(msg.qid, "429", backoff=exc.retry_after,
                           owner=lease_owner, lease_token=msg.lease_token)
            results.append({"qid": msg.qid, "ok": False, "rate_limited": True,
                            "retry_after": exc.retry_after,
                            "duration_ms": round((time.monotonic() - started) * 1000)})
        except (MissingPage, AdapterError) as exc:
            ctx.queue.nack(msg.qid, f"{type(exc).__name__}: {exc}",
                           owner=lease_owner, lease_token=msg.lease_token)
            results.append({"qid": msg.qid, "ok": False, "error": type(exc).__name__,
                            "duration_ms": round((time.monotonic() - started) * 1000)})
        except Exception as exc:  # per-school isolation
            ctx.queue.nack(msg.qid, f"{type(exc).__name__}: {exc}",
                           owner=lease_owner, lease_token=msg.lease_token)
            results.append({"qid": msg.qid, "ok": False, "error": type(exc).__name__,
                            "duration_ms": round((time.monotonic() - started) * 1000)})
    counts = ctx.queue.counts()
    summary = {"processed": len(claimed), "results": results, "counts": counts,
               "run_id": ctx.run_id,
               "throttle_until": ctx.queue.throttle_until(), "checked_at": now_iso()}
    write_json(ctx.batch / "last-pass.json", summary)
    return summary


def cmd_consume(args) -> int:
    batch = Path(args.batch)
    lock = BatchLock(batch / "state" / "consumer.lock", args.owner)
    try:
        lock.acquire()
    except LockError as exc:
        print(json.dumps({"error": "locked", "detail": str(exc)}, ensure_ascii=False))
        return 2
    ctx = None
    heartbeat: LiveHeartbeat | None = None
    drain: OutboxDrain | None = None
    try:
        ctx = build_context(args)
        # Immediate beat, then one every 30s on its own thread with its own
        # read-only connection: a several-minute model call cannot starve it.
        heartbeat = LiveHeartbeat(
            ctx.queue.db_path,
            lambda active, backlog: ctx.emitter.heartbeat(active, backlog),
            interval=getattr(args, "heartbeat_seconds", HEARTBEAT_SECONDS) or HEARTBEAT_SECONDS,
        )
        heartbeat.start()
        # Independent outbox drain. One success produces a burst of usage/task/
        # output events and only the first one can be written at emit time, so
        # without this thread the queue would never empty. It shares the
        # sender's write lock and per-second budget, needs the same ``--verify``
        # and resumes whatever the previous process left in the outbox; expired
        # heartbeats are dropped instead of sent.
        sender = getattr(ctx.emitter, "_sender", None)
        if (getattr(args, "status", False) and sender is not None
                and hasattr(sender, "drain_once")):
            drain = OutboxDrain(
                sender,
                interval=getattr(args, "drain_seconds", DRAIN_SECONDS) or DRAIN_SECONDS,
            )
            drain.start()
        passes = 0
        summary: dict[str, Any] = {"counts": ctx.queue.counts(), "results": []}
        while True:
            summary = _process_pass(ctx, args.limit)
            passes += 1
            counts = summary["counts"]
            backlog = counts[PENDING] + counts[LEASED]
            if args.once:
                break
            if args.max_passes and passes >= args.max_passes:
                break
            if not backlog:
                # Resident, but nothing to do: the heartbeat thread keeps
                # reporting live counts read from the queue itself.
                if args.max_idle_passes and passes >= args.max_idle_passes:
                    break
            if summary["throttle_until"] > time.time():
                time.sleep(min(args.idle_seconds, max(0.1, summary["throttle_until"] - time.time())))
            else:
                time.sleep(max(0.0, args.idle_seconds))
        health = _health(ctx)
        print(json.dumps({"summary": summary, "health": health}, ensure_ascii=False,
                         indent=2, default=str))
        return 0 if all(r.get("ok") or r.get("reused") for r in summary["results"]) else 1
    finally:
        # Bounded shutdown: the drain is signalled first (it never holds the
        # write lock between attempts and a write already in flight is allowed
        # to finish), then the heartbeat, then the queue/emitter.
        if drain is not None:
            drain.stop()
        if heartbeat is not None:
            heartbeat.stop()
        lock.release()
        if ctx is not None:
            ctx.close()


def _school_meta_paths(ctx: Context):
    """Promoted run metas plus isolated, not-yet-promoted attempt metas."""
    yield from ctx.schools.glob("*/*/run-meta.json")
    yield from ctx.schools.glob("*/.attempts/*/run-meta.json")


def _school_status(ctx: Context) -> Counter:
    statuses: Counter = Counter()
    for meta in _school_meta_paths(ctx):
        try:
            statuses[json.loads(meta.read_text(encoding="utf-8")).get("status", "unknown")] += 1
        except (OSError, ValueError):
            statuses["corrupt"] += 1
    return statuses


def _health(ctx: Context) -> dict[str, Any]:
    queue = ctx.queue.health()          # live counts, not a cached health.json
    return {
        "production_version": PRODUCTION_VERSION,
        "model": MODEL,
        "cloud_fallback": False,
        "queue": queue,
        "backlog": queue["backlog"],
        "throttle_until": ctx.queue.throttle_until(),
        "next_due": ctx.queue.next_due(),
        "schools": dict(_school_status(ctx)),
        "outbox_pending": ctx.emitter._sender.pending()
        if getattr(ctx.emitter, "_sender", None) is not None
        and hasattr(ctx.emitter._sender, "pending") else None,
        "outbox_due": ctx.emitter._sender.due()
        if getattr(ctx.emitter, "_sender", None) is not None
        and hasattr(ctx.emitter._sender, "due") else None,
        "checked_at": now_iso(),
    }


def cmd_health(args) -> int:
    ctx = build_context(args)
    try:
        print(json.dumps(_health(ctx), ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        ctx.close()


def cmd_progress(args) -> int:
    ctx = build_context(args)
    try:
        counts = ctx.queue.counts()
        total = sum(counts.values())
        report = {"total": total, "counts": counts, "done_ratio": (counts[DONE] / total) if total else 0.0,
                  "schools": dict(_school_status(ctx)),
                  "scan": json.loads((ctx.batch / "scan.json").read_text(encoding="utf-8"))
                  if (ctx.batch / "scan.json").is_file() else None,
                  "last_pass": json.loads((ctx.batch / "last-pass.json").read_text(encoding="utf-8"))
                  if (ctx.batch / "last-pass.json").is_file() else None,
                  "checked_at": now_iso()}
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        ctx.close()


def _latest_school_dirs(ctx: Context) -> list[Path]:
    latest: dict[str, tuple[float, Path]] = {}
    for meta_path in ctx.schools.glob("*/*/run-meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("status") != "complete" or not meta.get("validation", {}).get("ok"):
            continue
        stamp = _utc_ts(meta.get("ended_at") or meta.get("started_at") or "1970-01-01T00:00:00Z")
        qid = meta["qid"]
        if qid not in latest or stamp > latest[qid][0]:
            latest[qid] = (stamp, meta_path.parent)
    return [path for _, path in sorted(latest.values(), key=lambda item: item[1].name)]


def _drop_orphan_observations(records: dict[str, dict[str, Any]]) -> None:
    """Remove Observations with no resolving Evidence in this batch (in place)."""
    evidence_ids = {r["id"] for r in records.values() if r["kind"] == "Evidence"}
    orphans = [rid for rid, row in records.items()
               if row["kind"] == "Observation"
               and not any(e in evidence_ids for e in row.get("evidence_ids", []))]
    for rid in orphans:
        del records[rid]


def _baseline_rows(ctx: Context, filename: str) -> list[dict[str, Any]]:
    if not ctx.baseline:
        return []
    path = ctx.baseline / filename
    return read_jsonl(path) if path.is_file() else []


def cmd_merge(args) -> int:
    ctx = build_context(args)
    try:
        merged = ctx.batch / "merged"
        merged.mkdir(parents=True, exist_ok=True)
        reused = set() if args.include_pilot else _skip_pilot_qids(ctx)
        school_dirs = [d for d in _latest_school_dirs(ctx) if d.parent.name not in reused]

        records: dict[str, dict] = {}
        errors: list[dict] = []
        candidates: dict[tuple[str, str], dict] = {}
        tags: dict[str, dict] = {}
        isolated = 0

        # Baseline pilot schools are referenced only, not carried into the new
        # sealed output: old data must not enter new artifacts.
        pilot_refs: dict[str, Any] = {"qids": sorted(reused), "records": 0, "tags": 0,
                                      "candidates": 0}
        if reused:
            pilot_refs["records"] = sum(
                1 for r in _baseline_rows(ctx, "records.jsonl")
                if r.get("entity_id", "").removeprefix("uni.") in reused)
            pilot_refs["tags"] = sum(
                1 for r in _baseline_rows(ctx, "tag-records.jsonl") if r.get("qid") in reused)
            pilot_refs["candidates"] = sum(
                1 for r in _baseline_rows(ctx, "candidates/profile-candidates.jsonl")
                if r.get("qid") in reused)

        current_qids = {d.parent.name for d in school_dirs}
        for school in school_dirs:
            qid = school.parent.name
            for row in read_jsonl(school / "records.jsonl"):
                records[row["id"]] = row
            errors.extend(read_jsonl(school / "errors.jsonl"))
            for row in ProfileStore(school).load_candidates():
                candidates[(row["qid"], row["field"])] = row
            for row in read_jsonl(school / "tag-records.jsonl"):
                tags[row["record_id"]] = row

        # Drop orphan Observations whose evidence does not resolve in this
        # batch; a dangling observation must never be sealed as a fact.
        _drop_orphan_observations(records)

        latest_state: dict[str, tuple[str, str]] = {}
        for meta in ctx.schools.glob("*/*/run-meta.json"):
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                latest_state[meta.parent.parent.name] = ("corrupt", "")
                continue
            stamp = data.get("ended_at") or data.get("started_at") or ""
            qid = data.get("qid") or meta.parent.parent.name
            if qid not in latest_state or stamp >= latest_state[qid][1]:
                latest_state[qid] = (data.get("status", "unknown"), stamp)
        isolated = sum(1 for status, _ in latest_state.values() if status != "complete")

        record_rows = sorted(records.values(), key=lambda r: r["id"])
        (merged / "records.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    for r in record_rows), encoding="utf-8")
        (merged / "errors.jsonl").write_text(
            "".join(json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    for e in sorted(errors, key=lambda e: (e.get("qid", ""), e.get("code", "")))),
            encoding="utf-8")
        store = ProfileStore(merged)
        store._persist(sorted(candidates.values(), key=lambda r: r["id"]))  # noqa: SLF001
        (merged / "tag-records.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
                    for r in sorted(tags.values(), key=lambda r: r["record_id"])), encoding="utf-8")

        manifest = {
            "contract_version": VERSION, "run_id": f"merged-{ctx.batch.name}",
            "adapter_versions": {"extraction": MERGE_VERSION, "wikidata_mapping": "production-merge",
                                 "wikipedia": "production-merge", "validation": "jsonschema-draft2020-12-v1"},
            "model": MODEL, "cloud_fallback": False, "wikipedia_body_binding": "revision_bound",
            "input_sha256": sha256_bytes(canonical_bytes({"batch": ctx.batch.name,
                                                          "schools": [d.parent.name for d in school_dirs]})),
            "records_sha256": sha256_bytes((merged / "records.jsonl").read_bytes()),
            "rows": len(record_rows), "counts_by_kind": dict(Counter(r["kind"] for r in record_rows)),
            "cache_hits": 0, "cache_misses": 0, "rate_limit_events": 0,
            "replay_consistent": None, "started_at": now_iso(), "ended_at": now_iso(),
            "checkpoint_state": "complete",
        }
        write_json(merged / "manifest.json", manifest)
        report = build_report(merged, input_count=len(school_dirs) + len(reused),
                              resolved=len(school_dirs), isolated=isolated,
                              run_id=manifest["run_id"])
        write_json(merged / "validation-report.json", report)

        diff = _diff(ctx, record_rows, list(candidates.values()), list(tags.values()))
        base_validation = validate_output(merged, cache_dir=ctx.cache)
        profile_report = validate_profiles(merged)
        # Tag records belong to current-batch schools only; no pilot/foreign tags.
        tag_ok = all(row.get("qid") in current_qids for row in tags.values())
        merged_ok = bool(base_validation["ok"] and profile_report["ok"] and tag_ok)
        # Merge is aggregation, not new work: it never emits output events.
        # Real added/updated items are reported once, per school, by run_school.
        proof = {"production_version": PRODUCTION_VERSION, "merge_version": MERGE_VERSION,
                 "batch": ctx.batch.name, "school_dirs": len(school_dirs),
                 "baseline": ctx.baseline.name if ctx.baseline else None,
                 "reused_pilot": pilot_refs,
                 "counts": {"records": len(record_rows), "candidates": len(candidates),
                            "tags": len(tags), "schools_forgiven_baseline": len(reused),
                            "isolated": isolated},
                 "validation": {
                     "ok": merged_ok,
                     "base": base_validation,
                     "profile": profile_report,
                     "tags": {"ok": tag_ok, "records": len(tags)},
                 },
                 "diff": diff, "merged_validation": merged_ok,
                 "sealed_at": now_iso()}
        write_json(merged / "proof.json", proof)
        print(json.dumps(proof, ensure_ascii=False, indent=2, default=str))
        return 0 if proof["merged_validation"] and isolated == 0 else 1
    finally:
        ctx.close()


def _index(rows: list[dict], key: str) -> dict[str, dict]:
    out = {}
    for row in rows:
        out[row[key]] = {k: v for k, v in row.items() if k not in ("recorded_at", "captured_at")}
    return out


def _diff(ctx: Context, records: list[dict], candidates: list[dict], tags: list[dict]) -> dict[str, dict]:
    base_records = _baseline_rows(ctx, "records.jsonl")
    base_candidates = _baseline_rows(ctx, "candidates/profile-candidates.jsonl")
    base_tags = _baseline_rows(ctx, "tag-records.jsonl")
    pairs = {
        "facts": (_index([r for r in base_records if r["kind"] == "Observation"], "id"),
                  _index([r for r in records if r["kind"] == "Observation"], "id")),
        "candidates": (_index([{**r, "id": f"{r['qid']}|{r['field']}"} for r in base_candidates], "id"),
                       _index([{**r, "id": f"{r['qid']}|{r['field']}"} for r in candidates], "id")),
        "tags": (_index(base_tags, "record_id"), _index(tags, "record_id")),
    }
    out: dict[str, dict] = {}
    for partition, (base, current) in pairs.items():
        added = [k for k in current if k not in base]
        updated = [k for k in current if k in base and base[k] != current[k]]
        out[partition] = {"added": len(added), "updated": len(updated),
                          "unchanged": len(current) - len(added) - len(updated)}
    return out


def cmd_seal(args) -> int:
    ctx = build_context(args)
    try:
        merged = ctx.batch / "merged"
        if not (merged / "proof.json").is_file():
            raise SystemExit("merge the batch before sealing")
        proof = json.loads((merged / "proof.json").read_text(encoding="utf-8"))
        proof["sealed_at"] = now_iso()
        base_validation = validate_output(merged, cache_dir=ctx.cache)
        profile_report = validate_profiles(merged)
        tag_records = read_jsonl(merged / "tag-records.jsonl")
        expected_tags = proof.get("counts", {}).get("tags", 0)
        tag_ok = len(tag_records) == expected_tags
        proof["validation"] = {
            "ok": bool(base_validation["ok"] and profile_report["ok"] and tag_ok),
            "base": base_validation,
            "profile": profile_report,
            "tags": {"ok": tag_ok, "records": len(tag_records)},
        }
        proof["sealed_ok"] = proof["validation"]["ok"]
        write_json(merged / "sealed.json", proof)
        print(json.dumps(proof, ensure_ascii=False, indent=2, default=str))
        return 0 if proof["sealed_ok"] else 1
    finally:
        ctx.close()


def cmd_rollback(args) -> int:
    ctx = build_context(args)
    out: dict[str, Any] = {}
    try:
        if args.scope in ("queue", "all"):
            out["queue"] = ctx.queue.rollback(args.extraction_version)
        if args.scope in ("schools", "all"):
            removed = 0
            for qid_dir in sorted(ctx.schools.glob("*")):
                for run_dir in qid_dir.glob("*"):
                    meta = run_dir / "run-meta.json"
                    if not meta.is_file():
                        continue
                    if args.qid and qid_dir.name != args.qid:
                        continue
                    if args.dry_run:
                        removed += 1
                    else:
                        shutil.rmtree(run_dir)
                        removed += 1
            out["schools"] = {"removed": removed, "dry_run": bool(args.dry_run)}
        if args.scope in ("candidates", "seal", "all"):
            merged = ctx.batch / "merged"
            if merged.is_dir():
                if args.dry_run:
                    out["merged"] = {"would_remove": True}
                else:
                    shutil.rmtree(merged)
                    out["merged"] = {"removed": True}
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _common(parser: argparse.ArgumentParser, *, with_adapter: bool = True) -> None:
    parser.add_argument("--batch", required=True)
    parser.add_argument("--owner", default="production-227")
    parser.add_argument("--lease-seconds", type=float, default=600.0)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--dictionary", default="fixtures/tags/label-dictionary.json")
    parser.add_argument("--baseline", help="prior sealed batch (pilot-31-review) for diffs/reuse")
    parser.add_argument("--projection", help="audited structural projection snapshot")
    if with_adapter:
        parser.add_argument("--adapter", choices=["fixture", "http"], default="fixture")
        parser.add_argument("--fixture")
        parser.add_argument("--base-url")
        parser.add_argument("--facts-extractor", choices=["fixture", "opencode"], default="fixture")
        parser.add_argument("--profile-extractor", choices=["fixture", "opencode"], default="fixture")
        parser.add_argument("--status", action="store_true", help="enable local production status transport")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="UniRank 227 production driver")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="import ranking.json, discover revisions, enqueue")
    _common(scan)
    scan.add_argument("--ranking", help="path to public/data/<release>/ranking.json")
    scan.add_argument("--catalog", default="src/data/catalog.json",
                      help="catalog.json used only to resolve the release pointer")
    scan.add_argument("--limit", type=int, help="optional small sample")
    scan.add_argument("--include-pilot", action="store_true", help="do not reuse the pilot baseline")
    scan.add_argument("--seed-cache", help="copy an existing pilot run's cache (never overwrite)")
    scan.add_argument("--defer-discovery", action="store_true",
                       help="enqueue from the roster without probing revisions; discover at consume")
    scan.set_defaults(func=cmd_scan)

    consume = sub.add_parser("consume", help="process one or more passes (resident unless --once)")
    _common(consume)
    consume.add_argument("--limit", type=int, default=4)
    consume.add_argument("--once", action="store_true")
    consume.add_argument("--max-passes", type=int)
    consume.add_argument("--max-idle-passes", type=int, default=None,
                         help="stop after N consecutive idle passes (default: stay resident)")
    consume.add_argument("--idle-seconds", type=float, default=10.0)
    consume.add_argument("--heartbeat-seconds", type=float, default=HEARTBEAT_SECONDS,
                         help="independent heartbeat interval (default 30s)")
    consume.add_argument("--drain-seconds", type=float, default=DRAIN_SECONDS,
                         help="outbox drain interval, one delivery attempt each (default 1s)")
    consume.set_defaults(func=cmd_consume)

    health = sub.add_parser("health", help="live queue + school health")
    _common(health)
    health.set_defaults(func=cmd_health)

    progress = sub.add_parser("progress", help="progress data for the batch")
    _common(progress)
    progress.set_defaults(func=cmd_progress)

    merge = sub.add_parser("merge", help="merge per-school runs by id and diff the baseline")
    _common(merge)
    merge.add_argument("--include-pilot", action="store_true")
    merge.set_defaults(func=cmd_merge)

    seal = sub.add_parser("seal", help="validate and seal the merged batch")
    _common(seal)
    seal.set_defaults(func=cmd_seal)

    rollback = sub.add_parser("rollback", help="roll back queue, per-school runs or the merge")
    _common(rollback)
    rollback.add_argument("--scope", choices=["queue", "schools", "candidates", "seal", "all"], default="queue")
    rollback.add_argument("--extraction-version")
    rollback.add_argument("--qid")
    rollback.add_argument("--dry-run", action="store_true")
    rollback.set_defaults(func=cmd_rollback)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()

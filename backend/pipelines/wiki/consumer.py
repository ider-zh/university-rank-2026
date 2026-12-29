"""Resumable 227 consumer: incremental scan, durable processing, health and rollback.

The consumer does not schedule itself. Orca automation invokes the CLI (scan /
consume / health / rollback); the idle gap between passes is a caller-supplied
parameter. Processing is serial per worker with a conservative rate limiter,
leases survive crashes, and per-school failures are isolated without stopping
the batch.

Runtime model: only the pinned 227 local OpenCode model ``newapi/qwen4-35b-a3b``;
``cloud_fallback`` stays false. Fixture/replay paths never touch the network.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from .adapters import (
    CachedWikipediaAdapter,
    Fixture220Adapter,
    FixtureExtractionAdapter,
    Http220Adapter,
    ModelExtractionAdapter,
    RateLimiter,
    Replay220Adapter,
)
from .fields import EXTRACTION_VERSION
from .pipeline import VERSION, now_iso, run_pipeline, write_json
from .profile_store import ProfileStore
from .profile_model import FixtureProfileExtractor, ModelProfileExtractor
from .durable_queue import DurableQueue
from .sitelinks import wikipedia_sitelinks
from .status_events import Emitter
from .validate import read_jsonl

DEFAULT_POLICY = {
    "version": "consumer-v1",
    "evidence_priority": ["official_language_claim", "operator_override", "zh_sitelink", "fixed_priority"],
    "fixed_priority": ["zh", "de", "fr", "ja", "es", "ru", "ko"],
}


def build_input(run_id: str, items: list[dict[str, Any]], created_at: str) -> dict[str, Any]:
    return {
        "contract_version": VERSION,
        "run_id": run_id,
        "created_at": created_at,
        "primary_language_policy": dict(DEFAULT_POLICY),
        "items": items,
    }


def reconstruct_blocks(batch_dir: Path, qid: str) -> list[dict[str, Any]]:
    """Rebuild cached body blocks for a processed school (replay-only read)."""
    replay = Replay220Adapter(batch_dir / "cache")
    selection = json.loads((batch_dir / "selection" / f"{qid}.json").read_text(encoding="utf-8"))
    entity = replay.get_wikidata(qid)
    links = wikipedia_sitelinks(entity)
    langs = ["en"]
    primary = selection.get("primary_language")
    if primary and primary != "en":
        langs.append(primary)

    records = read_jsonl(batch_dir / "records.jsonl")
    ev_by_lang = {r["language"]: r["id"] for r in records
                  if r["kind"] == "Evidence" and r.get("origin") == "wiki"}

    blocks: list[dict[str, Any]] = []
    for lang in langs:
        title = links.get(lang)
        if not title:
            continue
        page = replay.get_wikipedia(lang, title)
        blocks.append({
            "language": page.language, "title": page.title, "body": page.body,
            "body_format": page.body_format, "evidence_id": ev_by_lang.get(page.language),
            "revision_id": page.revision_id,
        })
    return blocks


def _usage_tokens(cache_dir: Path) -> int:
    """Sum local model provenance tokens; fixture calls report zero."""
    total = 0
    if not cache_dir.is_dir():
        return 0
    for kind in ("facts", "tags", "profile"):
        folder = cache_dir / kind
        if not folder.is_dir():
            continue
        for path in folder.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                meta = data.get("provenance") or {}
                if meta.get("retrieval") == "harness" or meta.get("historical"):
                    continue
                tokens = meta.get("tokens") or {}
                if all(isinstance(tokens.get(k), int) for k in ("input", "output")):
                    total += tokens["input"] + tokens["output"]
            except (OSError, ValueError, AttributeError):
                continue
    return total


class Consumer:
    def __init__(
        self,
        batch_dir: str | Path,
        *,
        queue: DurableQueue,
        emitter: Emitter,
        adapter_name: str = "fixture",
        fixture_path: str | Path | None = None,
        facts_extractor: str = "fixture",
        profile_extractor: str = "fixture",
        limiter: RateLimiter | None = None,
        owner: str = "consumer-227",
        lease_seconds: float = 300.0,
        batch_size: int = 8,
        max_inflight: int = 1,
        run_id: str | None = None,
        now: Callable[[], float] = time.time,
    ):
        self.batch_dir = Path(batch_dir)
        self.batch_dir.mkdir(parents=True, exist_ok=True)
        self.queue = queue
        self.emitter = emitter
        self.adapter_name = adapter_name
        self.fixture_path = fixture_path
        self.facts_extractor_name = facts_extractor
        self.profile_extractor_name = profile_extractor
        self.limiter = limiter or RateLimiter(0.0 if adapter_name == "fixture" else 1.0)
        self.owner = owner
        self.lease_seconds = lease_seconds
        self.batch_size = batch_size
        self.max_inflight = max(1, max_inflight)
        self._now = now
        self.run_id = run_id or f"run-{self.batch_dir.name}"
        self.created_at = now_iso()
        self.store = ProfileStore(self.batch_dir)
        self._adapter = self._make_adapter()
        self._facts = self._make_facts_extractor()
        self._profile = self._make_profile_extractor()

    # -- factories ---------------------------------------------------------

    def _make_adapter(self) -> CachedWikipediaAdapter:
        if self.adapter_name == "fixture":
            if not self.fixture_path:
                raise ValueError("fixture adapter requires --fixture")
            inner = Fixture220Adapter(self.fixture_path)
        else:
            inner = Http220Adapter(limiter=self.limiter)
        return CachedWikipediaAdapter(inner, self.batch_dir / "cache", self.limiter)

    def _make_facts_extractor(self):
        if self.facts_extractor_name == "fixture":
            return FixtureExtractionAdapter()
        return ModelExtractionAdapter(cache=self.batch_dir / "cache", replay=False)

    def _make_profile_extractor(self):
        if self.profile_extractor_name == "fixture":
            return FixtureProfileExtractor()
        return ModelProfileExtractor(cache=self.batch_dir / "cache", replay=False)

    # -- per-done-school profile backfill ---------------------------------

    def _process_done(self, msg) -> dict[str, Any]:
        blocks = reconstruct_blocks(self.batch_dir, msg.qid)
        profile = self._profile.extract_profile(msg.qid, blocks)
        merged = self.store.merge(msg.qid, profile["candidates"], profile["gaps"])
        self.queue.ack(msg.qid, EXTRACTION_VERSION, msg.revisions)
        self.emitter.task(True, f"{self.run_id}:facts:{msg.qid}")
        tokens = _usage_tokens(self.batch_dir / "cache")
        if tokens:
            self.emitter.usage(tokens, f"{self.run_id}:usage:{msg.qid}")
        if profile["candidates"]:
            self.emitter.output("added", len(profile["candidates"]),
                                f"{self.batch_dir.name}:candidates:{msg.qid}")
        return {"qid": msg.qid, "ok": True, "candidates": len(profile["candidates"]),
                "gaps": len(profile["gaps"]), "kept": merged["kept"],
                "added": merged["added"], "replaced": merged["replaced"]}

    # -- pass -------------------------------------------------------------

    def _claim_batch(self, limit: int) -> list:
        claimed = []
        while len(claimed) < limit:
            msg = self.queue.claim(self.owner, self.lease_seconds)
            if msg is None:
                break
            claimed.append(msg)
        return claimed

    def run_pass(self, limit: int | None = None) -> dict[str, Any]:
        limit = limit or self.batch_size
        claimed = self._claim_batch(limit)
        results: list[dict[str, Any]] = []

        if claimed:
            input_obj = build_input(self.run_id, [m.as_input() for m in claimed], self.created_at)
            try:
                pipeline_result = run_pipeline(
                    input_obj, self._adapter, self._facts, self.batch_dir,
                    replay=False, resume=True,
                )
                checkpoint = self._load_checkpoint()
                errors = read_jsonl(self.batch_dir / "errors.jsonl")
                for msg in claimed:
                    if msg.qid in checkpoint.get("done", {}):
                        results.append(self._process_done(msg))
                    else:
                        err = next((e for e in errors if e["qid"] == msg.qid), None)
                        detail = err["detail"] if err else "isolated"
                        status = self.queue.nack(msg.qid, detail)
                        self.emitter.task(False, f"{self.run_id}:facts:{msg.qid}")
                        results.append({"qid": msg.qid, "ok": False, "error": detail, "dead": status == "dead"})
                if not pipeline_result["validation_ok"]:
                    results.append({"warning": "pipeline validation failed",
                                    "issues": pipeline_result["validation"]["issues"]})
            except Exception as exc:  # pass-level isolation: release claims for retry
                detail = f"{type(exc).__name__}: {exc}"
                for msg in claimed:
                    status = self.queue.nack(msg.qid, detail)
                    self.emitter.task(False, f"{self.run_id}:facts:{msg.qid}")
                    results.append({"qid": msg.qid, "ok": False, "error": detail, "dead": status == "dead"})

        summary = {
            "processed": len(claimed),
            "results": results,
            "counts": self.queue.counts(),
            "emitter": self.emitter.flush(),
            "checked_at": now_iso(),
        }
        self._write_health(summary)
        self.emitter.heartbeat(summary["counts"]["leased"], summary["counts"]["pending"])
        return summary

    def _load_checkpoint(self) -> dict[str, Any]:
        path = self.batch_dir / "checkpoint.json"
        if not path.is_file():
            return {"done": {}, "failed": {}}
        return json.loads(path.read_text(encoding="utf-8"))

    def serve(self, *, idle_seconds: float = 10.0, max_passes: int | None = None,
              stop: Callable[[], bool] | None = None) -> dict[str, Any]:
        passes = 0
        last: dict[str, Any] = {}
        while True:
            last = self.run_pass()
            passes += 1
            backlog = last["counts"]["pending"] + last["counts"]["leased"]
            if backlog == 0 or (max_passes and passes >= max_passes) or (stop and stop()):
                break
            time.sleep(max(0.0, idle_seconds))  # caller-controlled idle; Orca drives cadence
        return {"passes": passes, "last": last}

    # -- health -----------------------------------------------------------

    def _write_health(self, summary: dict[str, Any]) -> None:
        health = {
            "contract_version": VERSION,
            "extraction_version": EXTRACTION_VERSION,
            "model": "newapi/qwen4-35b-a3b",
            "cloud_fallback": False,
            "queue": self.queue.health(),
            "emitter": dict(self.emitter.counts),
            "last_pass": {k: v for k, v in summary.items() if k != "results"},
            "checked_at": now_iso(),
        }
        write_json(self.batch_dir / "health.json", health)

    def health(self) -> dict[str, Any]:
        if not (self.batch_dir / "health.json").is_file():
            self._write_health({"counts": self.queue.counts(), "emitter": {}})
        return json.loads((self.batch_dir / "health.json").read_text(encoding="utf-8"))


def scan_queue(queue: DurableQueue, items: list[dict[str, Any]],
               extraction_version: str = EXTRACTION_VERSION) -> dict[str, int]:
    """Idempotent incremental scan: add new schools, requeue changed ones."""
    return queue.enqueue(items, extraction_version)


def rollback_queue(queue: DurableQueue, extraction_version: str | None = None) -> dict[str, int]:
    return queue.rollback(extraction_version)

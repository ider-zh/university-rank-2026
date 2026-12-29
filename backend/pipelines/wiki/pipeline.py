"""Task scheduling, evidence binding, validation and checkpoint/replay pipeline."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .adapters import AdapterError, MissingPage, Page, RateLimited, SettlementPending
from .sitelinks import choose_primary, wikipedia_sitelinks

VERSION = "1.0.0-draft.4-item101"
BASE_VERSION = "1.0.0-draft.1"
ALLOWED_METRICS = {"students.headcount", "faculty.headcount", "staff.headcount"}
UNKNOWN_PERIOD = {"precision": "unknown", "reason": "统计年份未在来源中明确给出"}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Fixed per run so identical inputs produce identical error records (replay/idempotency).
_ERROR_TIME: str | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, obj) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def rid(prefix: str, *parts: str) -> str:
    digest = sha256_bytes("|".join(parts).encode("utf-8"))[:24]
    return f"{prefix}.{digest}"


def strip_html(text: str, limit: int = 240) -> str:
    cleaned = re.sub(r"<[^>]*>", " ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


def make_error(code: str, qid: str, scope: str, detail: str, action: str = "isolate", **extra) -> dict:
    error = {
        "contract_version": VERSION,
        "code": code,
        "qid": qid,
        "scope": scope,
        "detail": detail,
        "action": action,
        "occurred_at": _ERROR_TIME or now_iso(),
    }
    error.update(extra)
    return error


def run_pipeline(
    input_obj: dict,
    adapter220,
    extractor,
    out_dir: str | Path,
    *,
    replay: bool = False,
    resume: bool = True,
) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache_dir = out / "cache"
    selection_dir = out / "selection"
    selection_dir.mkdir(parents=True, exist_ok=True)

    global _ERROR_TIME
    created_at = input_obj["created_at"]
    _ERROR_TIME = created_at
    run_id = input_obj["run_id"]
    policy = input_obj["primary_language_policy"]
    version = input_obj["contract_version"]
    if version not in (VERSION, "1.0.0-draft.3-item101"):
        raise ValueError(f"unsupported input contract_version {version!r}")

    records_path = out / "records.jsonl"
    errors_path = out / "errors.jsonl"
    checkpoint_path = out / "checkpoint.json"

    records: list[dict] = []
    errors: list[dict] = []
    if resume and checkpoint_path.exists() and json.loads(checkpoint_path.read_text())["run_id"] != run_id:
        raise ValueError("choose a separate output for each run")
    manifest_path = out / "manifest.json"
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text())
        if (previous["adapter_versions"]["extraction"] != extractor.version
                or (extractor.version.startswith("opencode") and previous["input_sha256"] != sha256_bytes(canonical_bytes(input_obj)))):
            raise ValueError("separate outputs required for different sources or live inputs")
    if resume and records_path.exists() and not checkpoint_path.exists():
        raise ValueError("missing checkpoint, use --no-resume to rebuild")
    if resume and records_path.exists():
        records = [json.loads(line) for line in records_path.read_text(encoding="utf-8").splitlines() if line]
    if resume and errors_path.exists():
        errors = [json.loads(line) for line in errors_path.read_text(encoding="utf-8").splitlines() if line]
    checkpoint: dict = {"contract_version": VERSION, "run_id": run_id, "done": {}, "failed": {}}
    if resume and checkpoint_path.exists():
        loaded = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if loaded.get("run_id") == run_id:
            checkpoint = loaded

    for item in input_obj["items"]:
        qid = item["qid"]
        if qid in checkpoint["done"]:
            continue
        previous = checkpoint["failed"].get(qid)
        if previous:
            errors = [e for e in errors if e["qid"] != qid]
            if isinstance(previous, dict):
                records = [r for r in records if r["id"] not in previous["ids"]]
        task_id = rid("task", run_id, qid)
        snapshot_id = rid("snap", run_id)
        entity_id = "uni." + qid
        item_errors: list[dict] = []
        item_records: list[dict] = []

        try:
            entity = adapter220.get_wikidata(qid)
            if entity.get("source") and wikipedia_sitelinks(entity).get("en", wikipedia_sitelinks(entity).get(item.get("forced_primary_language"))) != item.get("expected_name"):
                raise AdapterError("Selected sitelink does not match expected school")
        except Exception as exc:
            code = "RATE_LIMITED" if isinstance(exc, RateLimited) else "ADAPTER_ERROR"
            errors.append(make_error(code, qid, "fetch", f"Wikidata fetch failed: {exc}"))
            checkpoint.setdefault("failed", {})[qid] = "wikidata_adapter_error"
            continue
        write_json(cache_dir / "wikidata" / f"{qid}.json", entity)

        selection, selection_errors = choose_primary(
            qid, entity, policy,
            forced_language=item.get("forced_primary_language"),
            forced_reason=item.get("reason"),
        )
        for error in selection_errors:
            error.update({"contract_version": VERSION, "occurred_at": created_at})
        item_errors.extend(selection_errors)
        links = wikipedia_sitelinks(entity)
        if not selection.en_sitelink and not selection.primary_language:
            errors.extend(item_errors)
            write_json(selection_dir / f"{qid}.json", selection.to_json(VERSION))
            checkpoint.setdefault("failed", {})[qid] = "missing_en_sitelink"
            continue

        # Wikidata is mapping-only: no Evidence record and no body text is created here.
        languages = ["en"] if selection.en_sitelink else []
        if selection.primary_language and selection.primary_language != "en":
            languages.append(selection.primary_language)
        pages: list[Page] = []
        evidence_ids: dict[str, str] = {}
        seen_page_ids: dict[int, str] = {}

        for lang in languages:
            title = links.get(lang)
            if not title:
                continue
            try:
                page = adapter220.get_wikipedia(lang, title)
                if page.revision_id != item.get("revisions", {}).get(lang, page.revision_id):
                    raise AdapterError("requested revision mismatch")
            except MissingPage as exc:
                item_errors.append(make_error("MISSING_PAGE", qid, "fetch", str(exc), language=lang, title=title))
                continue
            except Exception as exc:
                code = "RATE_LIMITED" if isinstance(exc, RateLimited) else "ADAPTER_ERROR"
                item_errors.append(make_error(code, qid, "fetch", f"{lang} fetch failed: {exc}", language=lang))
                continue
            # The 227 request-layer cache is written by CachedWikipediaAdapter,
            # keyed by (language, title, oldid). Replay reads that cache only.
            if page.qid and page.qid != qid:
                item_errors.append(
                    make_error("QID_MISMATCH", qid, "fetch",
                               f"{lang} page declares {page.qid}", language=lang, title=title)
                )
                continue
            if page.page_id in seen_page_ids:
                item_errors.append(
                    make_error("DUPLICATE_SITELINK", qid, "sitelink",
                               f"{lang} resolves to the same page as {seen_page_ids[page.page_id]}",
                               action="dedupe", language=lang, title=title)
                )
                continue
            seen_page_ids[page.page_id] = lang
            if page.redirected_from:
                selection.redirects.append(f"{lang}:{page.redirected_from}->{page.title}")
            pages.append(page)
            ev_id = rid("evi", qid, "wiki", lang)
            evidence_ids[lang] = ev_id
            item_records.append({
                "kind": "Evidence",
                "schema_version": BASE_VERSION,
                "id": ev_id,
                "task_id": task_id,
                "source_id": rid("src", "wikipedia"),
                "captured_at": page.retrieved_at,
                "sha256": page.body_sha256,
                "locator": f"wikipedia/{lang}/{page.title}/oldid/{page.revision_id}",
                "origin": "wiki",
                "uri": page.source_url,
                "snapshot_id": snapshot_id,
                "language": lang,
                "page_id": page.page_id,
                "revision_id": page.revision_id,
                "excerpt": page.body.strip()[:240],
            })

        if evidence_ids:
            item_records.append({
                "kind": "Identity",
                "schema_version": BASE_VERSION,
                "id": rid("idn", qid),
                "entity_id": entity_id,
                "namespace": "wikidata",
                "external_id": qid,
                "valid_from": UNKNOWN_PERIOD,
                "evidence_ids": [next(iter(evidence_ids.values()))],
            })

        for lang, title in links.items():
            if lang not in languages or lang not in evidence_ids:
                continue
            item_records.append({
                "kind": "Name",
                "schema_version": BASE_VERSION,
                "id": rid("nam", qid, lang),
                "entity_id": entity_id,
                "name": title,
                "language": lang,
                "usage": "translated",
                "valid_from": UNKNOWN_PERIOD,
                "evidence_ids": [evidence_ids[lang]],
            })

        blocks = [
            {
                "language": page.language,
                "title": page.title,
                "body": page.body,
                "body_format": page.body_format,
                "evidence_id": evidence_ids.get(page.language),
                "revision_id": page.revision_id,
            }
            for page in pages
        ]
        extracted = {"facts": []}
        if blocks:
            try:
                extracted = extractor.extract(qid, blocks) or {"facts": []}
            except SettlementPending:
                raise
            except Exception as exc:
                item_errors.append(make_error("ADAPTER_ERROR", qid, "extraction", f"extractor failed: {exc}"))
        if extracted.get("untrusted_instructions_ignored"):
            item_errors.append(
                make_error("UNTRUSTED_CONTENT_IGNORED", qid, "extraction",
                           "instruction-like text in web content was treated as data and ignored",
                           action="warn")
            )

        grouped: dict[tuple, list[dict]] = defaultdict(list)
        for fact in extracted.get("facts", []):
            metric = fact.get("metric")
            if metric not in ALLOWED_METRICS:
                item_errors.append(
                    make_error("ADAPTER_ERROR", qid, "extraction", f"unsupported metric {metric!r}", action="skip")
                )
                continue
            year = fact.get("year")
            if not isinstance(year, int):
                item_errors.append(
                    make_error("MISSING_PERIOD", qid, "extraction",
                               f"no explicit year for {metric}", action="hold")
                )
            excerpt = fact.get("excerpt")
            if not isinstance(excerpt, str) or not excerpt.strip():
                item_errors.append(
                    make_error("MISSING_EXCERPT", qid, "extraction",
                               f"no verbatim excerpt for {metric}", action="hold")
                )
            grouped[(metric, year if isinstance(year, int) else None)].append(fact)

        for (metric, year), group in grouped.items():
            values = {f.get("value") for f in group}
            if len(values) > 1:
                item_errors.append(
                    make_error("CONFLICTING_VALUES", qid, "extraction",
                               f"{metric} has conflicting candidates {sorted(v for v in values if v is not None)}",
                               action="hold")
                )
            for index, fact in enumerate(group):
                evidence_ids_for_fact = [fact.get("evidence_id")] if fact.get("evidence_id") else []
                if not evidence_ids_for_fact:
                    body_evidence = next(
                        (record["id"] for record in item_records if record["kind"] == "Evidence"), None
                    )
                    if not body_evidence:
                        continue
                    evidence_ids_for_fact = [body_evidence]
                if entity.get("source"):
                    source = next((r for r in item_records if r["id"] == fact.get("evidence_id")), None)
                    page = next((p for p in pages if p.language == fact.get("language")), None)
                    if not source or not page or source["language"] != page.language or not fact.get("excerpt") or fact["excerpt"] not in page.body:
                        item_errors.append(make_error("MISSING_EXCERPT", qid, "extraction", "unbound fact"))
                        continue
                    exact = dict(source, id=rid("evi", source["id"], str(page.revision_id), fact["excerpt"]),
                                 excerpt=fact["excerpt"])
                    item_records.append(exact)
                    evidence_ids_for_fact = [exact["id"]]
                period = {"precision": "year", "year": year} if isinstance(year, int) else dict(UNKNOWN_PERIOD)
                observation = {
                    "kind": "Observation",
                    "schema_version": BASE_VERSION,
                    "id": rid("obs", qid, metric, str(year), str(index)),
                    "entity_id": entity_id,
                    "period": period,
                    "evidence_ids": list(dict.fromkeys(evidence_ids_for_fact)),
                    "metric": metric,
                    "definition_version": "v1",
                    "scope": "institution",
                    "unit": "person",
                    "dimensions": {},
                    "method": "reported",
                    "value": fact.get("value"),
                    "recorded_at": created_at,
                }
                if observation["value"] is None:
                    observation["missing_reason"] = "unknown"
                item_records.append(observation)
                item_records.append({
                    "kind": "Review",
                    "schema_version": BASE_VERSION,
                    "id": rid("rev", observation["id"]),
                    "candidate_id": observation["id"],
                    "verdict": "hold",
                    "reason": "Wikipedia-derived candidate; extractor may not approve its own high-risk change",
                    "reviewer": rid("policy", "item101"),
                    "policy_version": VERSION,
                    "decided_at": created_at,
                })

        write_json(selection_dir / f"{qid}.json", selection.to_json(VERSION))
        records.extend(item_records)
        errors.extend(item_errors)
        checkpoint.setdefault("done", {})[qid] = {
            "ids": [record["id"] for record in item_records],
            "status": "isolated" if selection.status == "isolated" else "resolved",
        }
        checkpoint["failed"].pop(qid, None)
        if any(e["code"] in ("RATE_LIMITED", "ADAPTER_ERROR") for e in item_errors):
            checkpoint["failed"][qid] = checkpoint["done"].pop(qid)
        atomic_write_text(
            records_path,
            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    for r in sorted(records, key=lambda r: r["id"])),
        )
        atomic_write_text(
            errors_path,
            "".join(json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    for e in errors),
        )

        write_json(checkpoint_path, checkpoint)

    # Final deterministic write of all artifacts.
    atomic_write_text(
        records_path,
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                for r in sorted(records, key=lambda r: r["id"])),
    )
    atomic_write_text(
        errors_path,
        "".join(json.dumps(e, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                for e in errors),
    )
    write_json(checkpoint_path, checkpoint)

    from .validate import build_report, validate_output

    stats = {
        "cache_hits": getattr(adapter220, "cache_hits", 0),
        "cache_misses": getattr(adapter220, "cache_misses", 0),
        "rate_limit_events": getattr(adapter220, "rate_limit_events", 0),
    }
    if hasattr(getattr(adapter220, "inner", None), "requests"):
        if adapter220.inner.requests or not (out / "gateway.json").exists():
            write_json(out / "gateway.json", adapter220.inner.requests)

    wiki_evidences = [r for r in records if r["kind"] == "Evidence" and r.get("origin") == "wiki"]
    binding = "revision_bound" if wiki_evidences and all(
        r.get("language") and r.get("page_id") and r.get("revision_id") for r in wiki_evidences
    ) else "unbound"
    manifest = {
        "contract_version": VERSION,
        "run_id": run_id,
        "adapter_versions": {
            "wikidata_mapping": getattr(adapter220, "version", "unknown"),
            "wikipedia": getattr(adapter220, "version", "unknown"),
            "extraction": getattr(extractor, "version", "unknown"),
            "validation": "jsonschema-draft2020-12-v1",
        },
        "model": "newapi/qwen4-35b-a3b",
        "cloud_fallback": False,
        "wikipedia_body_binding": binding,
        "input_sha256": sha256_bytes(canonical_bytes(input_obj)),
        "records_sha256": sha256_bytes(records_path.read_bytes()),
        "rows": len(records),
        "counts_by_kind": dict(Counter(r["kind"] for r in records)),
        "cache_hits": stats["cache_hits"],
        "cache_misses": stats["cache_misses"],
        "rate_limit_events": stats["rate_limit_events"],
        "replay_consistent": None,
        "started_at": created_at,
        "ended_at": now_iso(),
        "checkpoint_state": "complete" if not checkpoint["failed"] else "partial",
    }
    if replay:
        manifest["checkpoint_state"] = "replayed"
    write_json(out / "manifest.json", manifest)

    resolved = sum(c["status"] == "resolved" for c in checkpoint["done"].values())
    isolated = len(input_obj["items"]) - resolved
    report = build_report(out, input_count=len(input_obj["items"]), resolved=resolved,
                          isolated=isolated, run_id=run_id, stats=stats)
    write_json(out / "validation-report.json", report)
    validation = validate_output(out)
    return {
        "out": str(out),
        "rows": len(records),
        "errors": len(errors),
        "resolved": resolved,
        "isolated": isolated,
        "validation_ok": validation["ok"],
        "validation": validation,
    }

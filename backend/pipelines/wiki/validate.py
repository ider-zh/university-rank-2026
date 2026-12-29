"""Contract validation and report building for an extraction run."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .pipeline import VERSION, BASE_VERSION

ROOT = Path(__file__).resolve().parent
REPORTS = Path(os.getenv("UNIRANK_DATA_ROOT", ROOT)) / "reports"
BASE_SCHEMA = json.loads((ROOT / "contract-v1-draft1" / "university.schema.json").read_text(encoding="utf-8"))
OUTPUT_SCHEMA = json.loads((ROOT / "schemas" / "output.schema.json").read_text(encoding="utf-8"))
ERROR_SCHEMA = json.loads((ROOT / "schemas" / "error.schema.json").read_text(encoding="utf-8"))
INPUT_SCHEMA = json.loads((ROOT / "schemas" / "input.schema.json").read_text(encoding="utf-8"))

CHECKER = FormatChecker()


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def validate_input(obj: dict) -> list[str]:
    validator = Draft202012Validator(INPUT_SCHEMA, format_checker=CHECKER)
    return [f"input: {error.message}" for error in validator.iter_errors(obj)]


def build_report(
    out: Path,
    input_count: int,
    resolved: int,
    isolated: int,
    run_id: str = "unknown",
    stats: dict | None = None,
) -> dict:
    stats = stats or {}
    records = read_jsonl(Path(out) / "records.jsonl")
    errors = read_jsonl(Path(out) / "errors.jsonl")
    evidence = {r["id"]: r for r in records if r["kind"] == "Evidence"}
    observations = [r for r in records if r["kind"] == "Observation"]
    with_year = sum(1 for o in observations if o.get("period", {}).get("precision") == "year")
    with_excerpt = sum(
        1 for o in observations
        if any(evidence.get(eid, {}).get("excerpt") for eid in o.get("evidence_ids", []))
    )
    manifest_path = Path(out) / "manifest.json"
    hash_checks = "pass"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        actual = hashlib.sha256((Path(out) / "records.jsonl").read_bytes()).hexdigest()
        if manifest.get("records_sha256") != actual:
            hash_checks = "fail"
    return {
        "contract_version": VERSION,
        "run_id": run_id,
        "input_count": input_count,
        "resolved_count": resolved,
        "isolated_count": isolated,
        "errors_by_code": dict(Counter(e["code"] for e in errors)),
        "record_rows": len(records),
        "fact_count": len(observations),
        "facts_with_year": with_year,
        "facts_with_excerpt": with_excerpt,
        "conflicts_isolated": sum(1 for e in errors if e["code"] == "CONFLICTING_VALUES"),
        "hash_checks": hash_checks,
        "cache_hits": int(stats.get("cache_hits", 0)),
        "cache_misses": int(stats.get("cache_misses", 0)),
        "rate_limit_events": int(stats.get("rate_limit_events", 0)),
        "replay_consistent": None,
        "idempotent": None,
    }


def validate_output(out: str | Path, *, cache_dir: str | Path | None = None) -> dict:
    out = Path(out)
    cache_dir = Path(cache_dir) if cache_dir is not None else out / "cache"
    issues: list[str] = []
    records = read_jsonl(out / "records.jsonl")
    errors = read_jsonl(out / "errors.jsonl")
    base_validator = Draft202012Validator(BASE_SCHEMA, format_checker=CHECKER)
    error_validator = Draft202012Validator(ERROR_SCHEMA, format_checker=CHECKER)
    output_validator = Draft202012Validator(OUTPUT_SCHEMA, format_checker=CHECKER)

    manifest = {}
    for index, record in enumerate(records, 1):
        for error in base_validator.iter_errors(record):
            issues.append(f"records.jsonl line {index}: {error.message}")
    for index, error in enumerate(errors, 1):
        for problem in error_validator.iter_errors(error):
            issues.append(f"errors.jsonl line {index}: {problem.message}")

    for name in ("manifest.json", "validation-report.json"):
        path = out / name
        if not path.is_file():
            issues.append(f"missing {name}")
            continue
        obj = json.loads(path.read_text(encoding="utf-8"))
        if name == "manifest.json":
            manifest = obj
            record_path = out / "records.jsonl"
            if (not record_path.is_file() or hashlib.sha256(record_path.read_bytes()).hexdigest() != obj.get("records_sha256")
                    or obj.get("rows") != len(records)):
                issues.append("records hash or row count mismatch")
        for problem in output_validator.iter_errors(obj):
            issues.append(f"{name}: {problem.message}")

    selection_dir = out / "selection"
    if selection_dir.is_dir():
        for path in sorted(selection_dir.glob("*.json")):
            obj = json.loads(path.read_text(encoding="utf-8"))
            selection_schema = {"$ref": "#/$defs/Selection", "$defs": OUTPUT_SCHEMA["$defs"]}
            validator = Draft202012Validator(selection_schema, format_checker=CHECKER)
            for problem in validator.iter_errors(obj):
                issues.append(f"{path.name}: {problem.message}")

    evidence = {r["id"]: r for r in records if r["kind"] == "Evidence"}
    for record in records:
        if record["kind"] != "Observation":
            continue
        for eid in record.get("evidence_ids", []):
            if eid not in evidence:
                issues.append(f"{record['id']}: dangling evidence id {eid}")

    live = manifest.get("adapter_versions", {}).get("extraction", "").startswith("opencode-local")
    if len({r["id"] for r in records}) != len(records):
        issues.append("duplicate record ids")
    if live:
        from .model import COUNT, YEAR
        for obs in (r for r in records if r["kind"] == "Observation"):
            for eid in obs["evidence_ids"]:
                quote = evidence.get(eid, {}).get("excerpt", "")
                match = COUNT.match(quote)
                if (not match or int(match.group(2).replace(",", "")) != obs["value"]
                        or YEAR.findall(quote[match.end():]) != [str(obs["period"].get("year"))]):
                    issues.append(f"{eid}: count or period is not bound to excerpt")
    body_cache = cache_dir / "wikipedia"
    if live and not body_cache.is_dir():
        issues.append("live run requires cached Wikipedia bodies")
    for ev in evidence.values():
        if ev.get("origin") != "wiki":
            continue
        language = ev.get("language")
        revision = str(ev.get("revision_id"))
        if not language or not ev.get("page_id") or not ev.get("revision_id"):
            issues.append(f"{ev['id']}: wiki evidence lacks language/page/revision")
            continue
        if ev.get("uri") != f"https://{language}.wikipedia.org/w/index.php?oldid={revision}":
            issues.append(f"{ev['id']}: uri is not bound to the cited revision")
        if body_cache.is_dir():
            title = ev.get("locator", "").removeprefix(f"wikipedia/{language}/").removesuffix(f"/oldid/{revision}")
            found = False
            for path in body_cache.glob(f"{language}/*.json"):
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload.get("title") == title and str(payload.get("revision_id")) == revision:
                    body = payload.get("wikitext") or payload.get("html") or ""
                    actual = hashlib.sha256(body.encode("utf-8")).hexdigest()
                    if actual != ev["sha256"]:
                        issues.append(f"{ev['id']}: body hash mismatch against cached wikitext")
                    if live and (payload.get("page_id") != ev["page_id"] or payload.get("language") != language
                                 or not ev.get("excerpt") or ev["excerpt"] not in body
                                 or payload.get("body_sha256") != actual):
                        issues.append(f"{ev['id']}: cached page or excerpt mismatch")
                    found = True
                    break
            if not found:
                issues.append(f"{ev['id']}: no matching cached revision body for replay")

    return {"ok": not issues, "issues": issues, "records": len(records), "errors": len(errors)}


def finalize_idempotency(out: str | Path, value: bool) -> None:
    path = Path(out) / "validation-report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["idempotent"] = bool(value)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def finalize_replay_consistency(out: str | Path, value: bool) -> None:
    root = Path(out)
    for name in ("manifest.json", "validation-report.json"):
        path = root / name
        if not path.is_file():
            continue
        obj = json.loads(path.read_text(encoding="utf-8"))
        obj["replay_consistent"] = bool(value)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

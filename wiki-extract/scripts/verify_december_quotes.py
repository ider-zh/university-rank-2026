#!/usr/bin/env python3
"""Verify every quote in a pilot-31 December JSONL against a sealed Wikipedia cache.

Read-only and offline: it indexes cached ``*/*.json`` entries, checks the cached
wikitext SHA-256 and exact quote slice at each recorded character offset. It never
fetches pages, calls a model, or mutates the input records/cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def index_cache(cache: Path) -> tuple[dict[tuple[str, int], dict[str, Any]], list[str]]:
    index: dict[tuple[str, int], dict[str, Any]] = {}
    problems: list[str] = []
    for path in sorted(cache.glob("*/*.json")):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - report and continue audit
            problems.append(f"unreadable cache file {path}: {exc}")
            continue
        lang = entry.get("language") or path.parent.name
        rev = entry.get("revision_id") or entry.get("revid") or entry.get("revision")
        text = entry.get("wikitext", entry.get("text"))
        if rev is None or not isinstance(text, str):
            problems.append(f"cache entry missing revision/text: {path}")
            continue
        key = (str(lang), int(rev))
        if key in index:
            problems.append(f"duplicate cache key {key}: {path} and {index[key]['path']}")
        index[key] = {
            "path": str(path),
            "text": text,
            "body_sha256": entry.get("body_sha256"),
            "page_id": entry.get("page_id") or entry.get("pageid"),
            "title": entry.get("title"),
        }
    return index, problems


def verify(records_path: Path, cache: Path) -> dict[str, Any]:
    records = load_jsonl(records_path)
    index, cache_problems = index_cache(cache)
    results: list[dict[str, Any]] = []
    problems = list(cache_problems)
    unique_revisions: set[tuple[str, int]] = set()
    status_counts: Counter[str] = Counter()
    language_counts: Counter[str] = Counter()

    for row in records:
        qid = row.get("qid")
        label = row.get("label")
        for group in row.get("wikipedia_evidence", []):
            for ev in group.get("evidence", []):
                lang = ev.get("language")
                rev = ev.get("revision_id")
                offset = ev.get("offset")
                quote = ev.get("quote")
                status = ev.get("status")
                status_counts[str(status)] += 1
                language_counts[str(lang)] += 1
                if lang is not None and rev is not None:
                    unique_revisions.add((str(lang), int(rev)))

                item: dict[str, Any] = {
                    "qid": qid,
                    "label": label,
                    "status": status,
                    "language": lang,
                    "revision_id": rev,
                    "offset": offset,
                    "record_body_sha256": ev.get("sha256"),
                }

                required_ok = all([
                    isinstance(lang, str), isinstance(rev, int), isinstance(offset, int),
                    isinstance(quote, str), bool(quote), bool(ev.get("sha256")),
                ])
                if not required_ok:
                    item.update(ok=False, problem="missing required quote/revision/offset/hash field")
                    problems.append(f"{qid}/{label}: required field missing")
                    results.append(item)
                    continue

                cached = index.get((lang, rev))
                if cached is None:
                    item.update(ok=False, problem="revision not in sealed cache")
                    problems.append(f"{qid}/{label} {lang}/{rev}: cache miss")
                    results.append(item)
                    continue

                text = cached["text"]
                actual_body_sha = sha256_text(text)
                body_ok = actual_body_sha == ev["sha256"]
                cache_self_hash_ok = (
                    cached["body_sha256"] is None or cached["body_sha256"] == actual_body_sha
                )
                offset_in_range = 0 <= offset <= len(text)
                exact_quote_ok = False
                quote_hash_ok = None
                if offset_in_range:
                    exact_quote_ok = text[offset:offset + len(quote)] == quote
                if ev.get("quote_sha256"):
                    quote_hash_ok = sha256_text(quote) == ev["quote_sha256"]

                uri = ev.get("uri") or ""
                uri_revision_ok = f"oldid={rev}" in uri
                page_ok = cached["page_id"] in (None, ev.get("page_id"))
                title_ok = cached["title"] in (None, ev.get("title"))
                ok = all([
                    body_ok, cache_self_hash_ok, offset_in_range, exact_quote_ok,
                    quote_hash_ok is not False, uri_revision_ok, page_ok, title_ok,
                ])
                item.update({
                    "ok": ok,
                    "exact_quote_at_offset": exact_quote_ok,
                    "body_sha256_match": body_ok,
                    "cache_self_hash_match": cache_self_hash_ok,
                    "quote_sha256_match": quote_hash_ok,
                    "uri_revision_match": uri_revision_ok,
                    "page_id_match": page_ok,
                    "title_match": title_ok,
                    "cached_body_sha256": actual_body_sha,
                    "cached_page_id": cached["page_id"],
                    "cached_title": cached["title"],
                    "cache_path": cached["path"],
                })
                if not ok:
                    reasons = [
                        name for name, value in [
                            ("body", body_ok), ("cache_self_hash", cache_self_hash_ok),
                            ("offset_range", offset_in_range), ("quote_slice", exact_quote_ok),
                            ("quote_hash", quote_hash_ok is not False), ("uri", uri_revision_ok),
                            ("page_id", page_ok), ("title", title_ok),
                        ] if not value
                    ]
                    problem = f"{qid}/{label} {lang}/{rev}@{offset}: " + ",".join(reasons)
                    item["problem"] = problem
                    problems.append(problem)
                results.append(item)

    summary = {
        "records": len(records),
        "cache_entries": len(index),
        "unique_cited_revisions": len(unique_revisions),
        "quote_evidence": len(results),
        "by_status": dict(sorted(status_counts.items())),
        "by_language": dict(sorted(language_counts.items())),
        "ok": sum(1 for x in results if x.get("ok") is True),
        "failed": sum(1 for x in results if x.get("ok") is not True),
        "body_hash_matches": sum(1 for x in results if x.get("body_sha256_match") is True),
        "exact_quote_matches": sum(1 for x in results if x.get("exact_quote_at_offset") is True),
        "problems": len(problems),
    }
    return {"summary": summary, "problems": problems, "results": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = verify(args.records, args.cache)
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(encoded, encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2, sort_keys=True))
    if report["problems"]:
        print("\n".join(report["problems"][:50]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Candidate profile persistence, idempotent merge and baseline diff.

Candidates live in an isolated ``candidates/`` partition. Nothing here writes a
release record, a ranking pointer or a published label. The store is
idempotent: re-running the same batch produces byte-stable records, and a
version upgrade only backfills missing fields while retaining previously
confirmed candidates.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .pipeline import atomic_write_text, canonical_bytes, write_json
from .validate import read_jsonl

CANDIDATE_FILE = "profile-candidates.jsonl"
INDEX_FILE = "profile-index.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ProfileStore:
    def __init__(self, out_dir: str | Path):
        self.out = Path(out_dir)
        self.candidates_dir = self.out / "candidates"
        self.candidates_dir.mkdir(parents=True, exist_ok=True)
        self.candidates_path = self.candidates_dir / CANDIDATE_FILE
        self.index_path = self.candidates_dir / INDEX_FILE

    # -- loading ----------------------------------------------------------

    def load_candidates(self) -> list[dict[str, Any]]:
        return read_jsonl(self.candidates_path)

    def load_index(self) -> dict[str, dict[str, Any]]:
        if self.index_path.is_file():
            return json.loads(self.index_path.read_text(encoding="utf-8"))
        return {r["id"]: r for r in self.load_candidates()}

    # -- merge ------------------------------------------------------------

    def merge(self, qid: str, candidates: list[dict[str, Any]], gaps: list[dict[str, Any]]) -> dict[str, int]:
        """Merge one school's freshly extracted candidates into the store.

        The unit of identity is ``(qid, field)`` — never the record ``id`` (a
        new excerpt yields a new id for the same field). Existing fields are
        retained unless the fresh run covers that exact field, so a version
        upgrade only backfills missing fields and never grows duplicate rows.
        """
        prior_by_field: dict[tuple[str, str], dict[str, Any]] = {}
        for record in self.load_candidates():
            prior_by_field[(record["qid"], record["field"])] = record

        fresh_by_field: dict[tuple[str, str], dict[str, Any]] = {}
        for record in candidates:
            fresh_by_field[(record["qid"], record["field"])] = record

        merged: dict[tuple[str, str], dict[str, Any]] = dict(prior_by_field)
        merged.update(fresh_by_field)

        rows = sorted(merged.values(), key=lambda r: r["id"])
        # Hard guarantee: one row per (qid, field), one row per id.
        if len({r["id"] for r in rows}) != len(rows):
            raise ValueError("duplicate candidate id after merge")
        self._persist(rows)
        self._write_summary(qid, candidates, gaps)
        return {
            "kept": sum(1 for key in prior_by_field if key not in fresh_by_field),
            "added": sum(1 for key in fresh_by_field if key not in prior_by_field),
            "replaced": sum(1 for key in fresh_by_field if key in prior_by_field),
        }

    def _persist(self, rows: list[dict[str, Any]]) -> None:
        atomic_write_text(
            self.candidates_path,
            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                    for r in rows),
        )
        write_json(self.index_path, {r["id"]: r for r in rows})

    def _write_summary(self, qid: str, candidates: list[dict[str, Any]], gaps: list[dict[str, Any]]) -> None:
        summary = {
            "qid": qid,
            "candidate_count": len(candidates),
            "gap_count": len(gaps),
            "fields": {
                c["field"]: {"value": c.get("value"), "evidence_state": c.get("evidence_state"),
                             "review_state": c.get("review_state"), "year": c.get("year"),
                             "scope": c.get("scope"), "currency": c.get("currency"),
                             "revision_id": c.get("revision_id"), "excerpt": c.get("excerpt")}
                for c in candidates
            },
            "gaps": {g["field"]: g for g in gaps},
        }
        write_json(self.candidates_dir / f"{qid}.json", summary)

    # -- baseline diff (do not recompute sealed pilot batches) -------------

    def diff_baseline(self, baseline: "ProfileStore | None") -> dict[str, list[str]]:
        current = {r["id"]: r for r in self.load_candidates()}
        if baseline is None:
            return {"added": sorted(current), "updated": [], "unchanged": []}
        prior = {r["id"]: r for r in baseline.load_candidates()}
        added, updated, unchanged = [], [], []
        for rid, record in current.items():
            if rid not in prior:
                added.append(rid)
            elif canonical_bytes(record) != canonical_bytes(prior[rid]):
                updated.append(rid)
            else:
                unchanged.append(rid)
        return {"added": sorted(added), "updated": sorted(updated), "unchanged": sorted(unchanged)}

    # -- reporting ---------------------------------------------------------

    def summary_counts(self) -> dict[str, Any]:
        rows = self.load_candidates()
        return {
            "candidate_rows": len(rows),
            "by_field": dict(Counter(r["field"] for r in rows)),
            "by_evidence_state": dict(Counter(r["evidence_state"] for r in rows)),
            "by_review_state": dict(Counter(r["review_state"] for r in rows)),
        }

    def candidates_sha256(self) -> str:
        return sha256_bytes(self.candidates_path.read_bytes()) if self.candidates_path.is_file() else sha256_bytes(b"")

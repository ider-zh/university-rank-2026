#!/usr/bin/env python3
"""Offline status reconciliation for a finished gaokao.cn full batch.

Read-only for manifest, summary, partitions and aggregate JSONL. The only
writes are append-only status v1 events under <root>/reports/status-events.jsonl:
missing final output events and, when needed, one target heartbeat. No network
requests are made.

Usage:
  python backend/pipelines/admissions/gaokao_cn_reconcile_status.py \
    --reconcile-status --root <ROOT> --batch <BATCH>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

DATASETS = ("province", "special")
HEARTBEAT_KEYS = {"v", "module", "id", "at", "kind", "active", "backlog"}
TASK_KEYS = {"v", "module", "id", "at", "kind", "ok"}
OUTPUT_KEYS = {"v", "module", "id", "at", "kind", "action", "count"}


class ReconcileError(Exception):
    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details or {}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReconcileError(f"cannot read {path}: {exc}") from exc


def scan_status(path: Path):
    """Stream status events and validate schema. Keeps only hashes/metadata."""
    out = {
        "present": path.exists(), "events": 0, "ids": set(), "outputs": {},
        "output_errors": [], "last_heartbeat": None, "task_complete": False,
        "bad": None,
    }
    if not path.exists():
        return out
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ReconcileError(f"status line {lineno}: {exc}") from exc
                if not isinstance(ev, dict):
                    raise ReconcileError(f"status line {lineno}: not an object")
                kind = ev.get("kind")
                allowed = {"heartbeat": HEARTBEAT_KEYS,
                           "task": TASK_KEYS, "output": OUTPUT_KEYS}.get(kind)
                if allowed is None or set(ev) != allowed:
                    raise ReconcileError(f"status line {lineno}: schema/kind")
                eid = ev.get("id")
                if ev.get("v") != 1 or ev.get("module") != "gaokao" \
                        or not isinstance(eid, str) or len(eid) != 64 \
                        or as_int(ev.get("at")) is None:
                    raise ReconcileError(f"status line {lineno}: v1 fields")
                if eid in out["ids"]:
                    raise ReconcileError(f"status line {lineno}: duplicate id")
                out["ids"].add(eid)
                out["events"] += 1
                if kind == "heartbeat":
                    if as_int(ev.get("active")) not in (0, 1) \
                            or as_int(ev.get("backlog")) is None:
                        raise ReconcileError(f"status line {lineno}: heartbeat")
                    out["last_heartbeat"] = ev
                elif kind == "task":
                    if not isinstance(ev.get("ok"), bool):
                        raise ReconcileError(f"status line {lineno}: task ok")
                    if ev["ok"] is True:
                        out["task_complete"] = True
                else:
                    if ev.get("action") != "added" \
                            or as_int(ev.get("count")) is None:
                        raise ReconcileError(f"status line {lineno}: output")
                    # The stable id is opaque; matching happens after the
                    # expected partition outputs are known.
                    out["outputs"][eid] = ev
    except (OSError, UnicodeError) as exc:
        raise ReconcileError(f"cannot read {path}: {exc}") from exc
    return out


def count_rows(path: Path) -> int:
    """Stream a JSONL row file, requiring newline-terminated records."""
    if not path.is_file():
        raise ReconcileError(f"rows file missing: {path}")
    n = 0
    last = b""
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            n += chunk.count(b"\n")
            last = chunk[-1:]
    if last and last != b"\n":
        raise ReconcileError(f"rows file not newline-terminated: {path}")
    return n


def compare_rows(agg_fh, rows_path: Path) -> int:
    """Compare aggregate bytes to one rows file without loading either whole."""
    n = 0
    last = b""
    with open(rows_path, "rb") as src:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            if agg_fh.read(len(chunk)) != chunk:
                raise ReconcileError(f"aggregate mismatch at {rows_path}")
            n += chunk.count(b"\n")
            last = chunk[-1:]
    if last and last != b"\n":
        raise ReconcileError(f"rows file not newline-terminated: {rows_path}")
    return n


def event_payload(kind: str, stable_id: str, at: int, **kw) -> dict:
    ev = {"v": 1, "module": "gaokao", "id": sha(stable_id),
          "at": int(at), "kind": kind}
    ev.update(kw)
    return ev


def append_events(path: Path, events: list[dict]) -> None:
    if not events:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        for ev in events:
            line = json.dumps(ev, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":"))
            if len(line.encode("utf-8")) > 1024:
                raise ReconcileError("status event exceeds 1024 bytes")
            fh.write(line + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def validate_and_plan(root: Path, batch: str, strict_batch: bool = False):
    batch_dir = root / "batches" / batch
    manifest_path = batch_dir / "manifest.json"
    summary_path = batch_dir / "summary.json"
    status_path = root / "reports" / "status-events.jsonl"

    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict) or manifest.get("kind") != "gaokao-cn-full":
        raise ReconcileError("manifest missing/not gaokao-cn-full")
    school_count = as_int(manifest.get("school_count"))
    years = [as_int(x) for x in (manifest.get("years") or [])]
    datasets = list(manifest.get("datasets") or [])
    if not school_count or school_count <= 0 or not years \
            or any(y is None for y in years) or len(set(years)) != len(years) \
            or not datasets or any(d not in DATASETS for d in datasets) \
            or len(set(datasets)) != len(datasets):
        raise ReconcileError("manifest selection invalid")

    summary = read_json(summary_path)
    if not isinstance(summary, dict) or summary.get("status") != "complete":
        raise ReconcileError("summary is not complete")
    if summary.get("batch") != batch:
        raise ReconcileError("summary batch mismatch")
    parts_total = school_count * len(years) * len(datasets)
    if as_int(summary.get("parts_total")) != parts_total \
            or as_int(summary.get("parts_done")) != parts_total:
        raise ReconcileError("summary parts_total/parts_done mismatch")
    if as_int(summary.get("failures") or 0) != 0:
        raise ReconcileError("summary reports failures")

    expected_pairs = {(d, y) for d in datasets for y in years}
    parts_root = batch_dir / "parts"
    found_datasets = {p.name for p in parts_root.iterdir() if p.is_dir()} \
        if parts_root.is_dir() else set()
    if found_datasets != set(datasets):
        raise ReconcileError("partition dataset directories do not match manifest")
    partitions = {}
    for dataset in datasets:
        for ppath in sorted((batch_dir / "parts" / dataset).glob(
                "school-*/year-*/partition.json")):
            pdir = ppath.parent
            try:
                sid = int(pdir.parent.name.replace("school-", ""))
                year = int(pdir.name.replace("year-", ""))
            except ValueError as exc:
                raise ReconcileError(f"bad partition path: {pdir}") from exc
            key = (dataset, sid, year)
            if key in partitions:
                raise ReconcileError(f"duplicate partition: {key}")
            psum = read_json(ppath)
            if not isinstance(psum, dict):
                raise ReconcileError(f"partition missing: {ppath}")
            if psum.get("dataset") != dataset or as_int(psum.get("school_id")) != sid \
                    or as_int(psum.get("year")) != year:
                raise ReconcileError(f"partition identity mismatch: {ppath}")
            status = psum.get("status")
            if status == "partial":
                raise ReconcileError(f"partial partition: {ppath}")
            if status == "empty":
                rows_path = None
                count = 0
                rp = pdir / "rows.jsonl"
                if rp.exists() and rp.stat().st_size:
                    raise ReconcileError(f"empty partition has rows: {pdir}")
            elif status == "complete":
                rows_path = pdir / "rows.jsonl"
                count = count_rows(rows_path)
                if count <= 0:
                    raise ReconcileError(f"complete partition is empty: {pdir}")
                if as_int(psum.get("items")) != count \
                        or as_int(psum.get("unique")) != count \
                        or as_int(psum.get("num_found")) != count:
                    raise ReconcileError(f"partition count mismatch: {pdir}")
            elif status == "unstable":
                rmeta = read_json(pdir / "repair" / "repair.json")
                if not isinstance(rmeta, dict) or rmeta.get("status") != "complete":
                    raise ReconcileError(f"unrepaired unstable: {pdir}")
                if as_int(rmeta.get("original_num_found")) != as_int(psum.get("num_found")):
                    raise ReconcileError(f"repair numFound mismatch: {pdir}")
                rows_path = pdir / "repair" / "rows.jsonl"
                count = count_rows(rows_path)
                if count <= 0 or as_int(rmeta.get("items")) != count \
                        or as_int(rmeta.get("unique")) != count:
                    raise ReconcileError(f"repair count mismatch: {pdir}")
            else:
                raise ReconcileError(f"non-final partition {status}: {pdir}")
            partitions[key] = {"pdir": pdir, "status": status,
                               "rows_path": rows_path, "count": count}

    if len(partitions) != parts_total:
        raise ReconcileError(
            f"partition matrix {len(partitions)} != expected {parts_total}")
    schools = {sid for _d, sid, _y in partitions}
    if len(schools) != school_count:
        raise ReconcileError("distinct school count mismatch")
    for sid in schools:
        got = {(d, y) for (d, s, y) in partitions if s == sid}
        if got != expected_pairs:
            raise ReconcileError(f"incomplete year/dataset matrix: {sid}")

    # Validate and compare each aggregate in the same order used by run_full.
    total_rows = 0
    counts = {}
    for dataset in datasets:
        out = batch_dir / f"{dataset}.jsonl"
        if not out.is_file():
            raise ReconcileError(f"aggregate missing: {out}")
        n = 0
        with open(out, "rb") as agg:
            ordered = sorted((k for k in partitions if k[0] == dataset),
                             key=lambda k: partitions[k]["pdir"])
            for key in ordered:
                item = partitions[key]
                if item["rows_path"] is None:
                    continue
                n += compare_rows(agg, item["rows_path"])
            if agg.read(1):
                raise ReconcileError(f"aggregate has extra rows: {out}")
        counts[dataset] = n
        total_rows += n
    if summary.get("counts") != counts or as_int(summary.get("rows")) != total_rows:
        raise ReconcileError("summary counts/rows mismatch")

    status = scan_status(status_path)
    task_id = sha(f"{batch}:task:complete")
    if not status["task_complete"] or task_id not in status["ids"]:
        raise ReconcileError("successful complete task event missing")

    expected_outputs = {}
    for (dataset, sid, year), item in partitions.items():
        if item["count"] <= 0:
            continue
        stable = f"{batch}:{dataset}:{sid}:{year}:complete:{item['count']}"
        eid = sha(stable)
        expected_outputs[eid] = {
            "dataset": dataset, "school_id": sid, "year": year,
            "count": item["count"], "id": eid,
        }
    missing = []
    for eid, want in expected_outputs.items():
        if eid in status["ids"] and eid not in status["outputs"]:
            raise ReconcileError(f"output id collides with another event: {want}")
        ev = status["outputs"].get(eid)
        if ev is None:
            missing.append(want)
        else:
            if as_int(ev.get("count")) != want["count"]:
                raise ReconcileError(f"output count mismatch: {want}")
    expected_ids = set(expected_outputs)
    unexpected_ids = set(status["outputs"]) - expected_ids
    if strict_batch and unexpected_ids:
        raise ReconcileError(
            "unexpected output events in strict batch root",
            {"unexpected_outputs": len(unexpected_ids),
             "missing_outputs": len(missing),
             "expected_outputs": len(expected_outputs)})
    missing.sort(key=lambda x: (x["dataset"], x["school_id"], x["year"]))
    return {
        "batch_dir": batch_dir, "status_path": status_path, "status": status,
        "missing": missing, "expected_outputs": len(expected_outputs),
        "expected_output_ids": expected_ids,
        "unexpected_outputs": len(unexpected_ids),
        "counts": counts, "total_rows": total_rows,
    }


def run(args) -> int:
    root = Path(args.root).resolve()
    result = validate_and_plan(root, args.batch, args.strict_batch)
    status = result["status"]
    now = int(time.time())
    events = []
    for item in result["missing"]:
        events.append(event_payload(
            "output",
            f"{args.batch}:{item['dataset']}:{item['school_id']}:"
            f"{item['year']}:complete:{item['count']}",
            now, action="added", count=item["count"]))

    last_hb = status["last_heartbeat"]
    target_id = sha(f"{args.batch}:heartbeat:active0:backlog0")
    heartbeat_added = False
    if not (last_hb and as_int(last_hb.get("active")) == 0
            and as_int(last_hb.get("backlog")) == 0):
        if target_id not in status["ids"]:
            events.append(event_payload(
                "heartbeat", f"{args.batch}:heartbeat:active0:backlog0",
                now, active=0, backlog=0))
            heartbeat_added = True
            last_hb = events[-1]

    append_events(result["status_path"], events)
    status_after = scan_status(result["status_path"])
    missing_after = sum(1 for eid in result["expected_output_ids"]
                        if eid not in status_after["outputs"])
    out = {
        "mode": "reconcile-status", "batch": args.batch, "root": str(root),
        "status": "ok", "missing_outputs_before": len(result["missing"]),
        "outputs_added": len(result["missing"]),
        "missing_outputs_after": missing_after,
        "expected_outputs": result["expected_outputs"],
        "unexpected_outputs": result["unexpected_outputs"],
        "strict_batch": bool(args.strict_batch),
        "total_rows": result["total_rows"], "counts": result["counts"],
        "events_before": status["events"],
        "events_added": len(events),
        "events_after": status_after["events"],
        "heartbeat_added": heartbeat_added,
        "last_heartbeat": status_after["last_heartbeat"],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline reconcile finished gaokao.cn status output events")
    parser.add_argument("--reconcile-status", action="store_true", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--strict-batch", action="store_true",
                        help="refuse output ids outside this batch's expected set")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except ReconcileError as exc:
        payload = {"mode": "reconcile-status", "batch": args.batch,
                   "status": "refused", "error": str(exc)}
        payload.update(exc.details)
        print(json.dumps(payload, ensure_ascii=False, indent=2,
                         sort_keys=True))
        return 2


if __name__ == "__main__":
    sys.exit(main())

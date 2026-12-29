#!/usr/bin/env python3
"""Synthetic offline tests for gaokao_cn_reconcile_status.py."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/pipelines/admissions'))

import gaokao_cn_reconcile_status as rec  # noqa: E402


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def write_lines(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False,
                                sort_keys=True, separators=(",", ":")) + "\n")


def event(stable, kind, at=100, **kw):
    out = {"v": 1, "module": "gaokao", "id": rec.sha(stable),
           "at": at, "kind": kind}
    out.update(kw)
    return out


def write_events(path, events):
    write_lines(path, events)


class Fixture:
    def __init__(self, td, repaired_province=False):
        self.root = Path(td)
        self.batch = "b1"
        self.bdir = self.root / "batches" / self.batch
        self.status = self.root / "reports" / "status-events.jsonl"
        write_json(self.bdir / "manifest.json", {
            "kind": "gaokao-cn-full", "school_count": 1,
            "years": [2026], "datasets": ["province", "special"],
        })
        self._partition("province", 2, repaired=repaired_province)
        self._partition("special", 1)
        write_json(self.bdir / "summary.json", {
            "batch": self.batch, "status": "complete",
            "parts_total": 2, "parts_done": 2, "failures": 0,
            "counts": {"province": 2, "special": 1}, "rows": 3,
        })
        evs = [event(f"{self.batch}:heartbeat:active1", "heartbeat",
                     active=1, backlog=2),
               event(f"{self.batch}:task:complete", "task", ok=True),
               event(f"{self.batch}:heartbeat:active0", "heartbeat",
                     active=0, backlog=3)]
        write_events(self.status, evs)

    def _partition(self, dataset, n, repaired=False):
        pdir = (self.bdir / "parts" / dataset / "school-1" / "year-2026")
        pdir.mkdir(parents=True, exist_ok=True)
        rows = [{"dataset": dataset, "i": i} for i in range(n)]
        row_path = pdir / "rows.jsonl"
        write_lines(row_path, rows)
        if repaired:
            write_json(pdir / "partition.json", {
                "dataset": dataset, "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": n, "items": n,
                "unique": n,
            })
            write_json(pdir / "repair" / "repair.json", {
                "dataset": dataset, "school_id": 1, "year": 2026,
                "status": "complete", "original_num_found": n,
                "items": n, "unique": n,
            })
            row_path = pdir / "repair" / "rows.jsonl"
            write_lines(row_path, rows)
        else:
            write_json(pdir / "partition.json", {
                "dataset": dataset, "school_id": 1, "year": 2026,
                "status": "complete", "num_found": n, "items": n,
                "unique": n,
            })
        aggregate = self.bdir / f"{dataset}.jsonl"
        with open(aggregate, "a", encoding="utf-8", newline="\n") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")) + "\n")

    def run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rec.main(["--reconcile-status", "--root", str(self.root),
                             "--batch", self.batch])
        return code, json.loads(out.getvalue())

    def events(self):
        return [json.loads(x) for x in
                self.status.read_text(encoding="utf-8").splitlines() if x]


class ReconcileStatusTest(unittest.TestCase):
    def test_missing_outputs_filled_and_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td)
            summary_before = (f.bdir / "summary.json").read_bytes()
            prov_before = (f.bdir / "province.jsonl").read_bytes()
            spec_before = (f.bdir / "special.jsonl").read_bytes()
            code, out = f.run()
            self.assertEqual(code, 0, out)
            self.assertEqual(out["missing_outputs_before"], 2)
            self.assertEqual(out["outputs_added"], 2)
            self.assertEqual(out["missing_outputs_after"], 0)
            self.assertTrue(out["heartbeat_added"])
            self.assertEqual(out["last_heartbeat"]["backlog"], 0)
            evs = f.events()
            outputs = [e for e in evs if e["kind"] == "output"]
            self.assertEqual(len(outputs), 2)
            self.assertTrue(all(e["action"] == "added" for e in outputs))
            self.assertEqual(summary_before, (f.bdir / "summary.json").read_bytes())
            self.assertEqual(prov_before, (f.bdir / "province.jsonl").read_bytes())
            self.assertEqual(spec_before, (f.bdir / "special.jsonl").read_bytes())

            status_after = f.status.read_bytes()
            code2, out2 = f.run()
            self.assertEqual(code2, 0, out2)
            self.assertEqual(out2["outputs_added"], 0)
            self.assertFalse(out2["heartbeat_added"])
            self.assertEqual(status_after, f.status.read_bytes())

    def test_repaired_unstable_partition_gets_output(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td, repaired_province=True)
            code, out = f.run()
            self.assertEqual(code, 0, out)
            self.assertEqual(out["outputs_added"], 2)
            ids = {e["id"] for e in f.events() if e["kind"] == "output"}
            self.assertIn(rec.sha(f"{f.batch}:province:1:2026:complete:2"), ids)

    def test_partial_partition_refused_without_writes(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td)
            pdir = f.bdir / "parts" / "special" / "school-1" / "year-2026"
            p = pdir / "partition.json"
            data = json.loads(p.read_text(encoding="utf-8"))
            data["status"] = "partial"
            write_json(p, data)
            before = f.status.read_bytes()
            code, out = f.run()
            self.assertEqual(code, 2)
            self.assertIn("partial", out["error"])
            self.assertEqual(before, f.status.read_bytes())

    def test_wrong_existing_output_count_refused(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td)
            evs = f.events()
            good = event(f"{f.batch}:province:1:2026:complete:2", "output",
                         action="added", count=3)
            evs.append(good)
            write_events(f.status, evs)
            before = f.status.read_bytes()
            code, out = f.run()
            self.assertEqual(code, 2)
            self.assertIn("output count mismatch", out["error"])
            self.assertEqual(before, f.status.read_bytes())

    def test_aggregate_extra_row_refused(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td)
            with open(f.bdir / "province.jsonl", "a", encoding="utf-8") as fh:
                fh.write('{"dataset":"province","i":99}\n')
            before = f.status.read_bytes()
            code, out = f.run()
            self.assertEqual(code, 2)
            self.assertIn("aggregate", out["error"])
            self.assertEqual(before, f.status.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows Path ordering regression")
    def test_aggregate_uses_windows_path_prefix_order_10_100_1000_101(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bdir = root / "batches" / "b1"
            sids = (100, 1000, 101, 10)
            write_json(bdir / "manifest.json", {
                "kind": "gaokao-cn-full", "school_count": len(sids),
                "years": [2026], "datasets": ["province"],
            })
            out = bdir / "province.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            paths = {}
            for sid in sids:
                pdir = bdir / "parts" / "province" / f"school-{sid}" / "year-2026"
                paths[sid] = pdir
                row = {"school_id": sid, "i": sid}
                write_lines(pdir / "rows.jsonl", [row])
                write_json(pdir / "partition.json", {
                    "dataset": "province", "school_id": sid, "year": 2026,
                    "status": "complete", "num_found": 1, "items": 1,
                    "unique": 1,
                })
            # sorted(Path) component order: school-10 < school-100
            # < school-1000 < school-101. String order on Windows puts the
            # backslash after school-100 before the digit in school-1000.
            ordered = sorted(paths.values())
            self.assertEqual([p.parent.name for p in ordered],
                             ["school-10", "school-100", "school-1000",
                              "school-101"])
            write_lines(out, [{"school_id": int(p.parent.name.split("-")[1]),
                               "i": int(p.parent.name.split("-")[1])}
                              for p in ordered])
            write_json(bdir / "summary.json", {
                "batch": "b1", "status": "complete", "parts_total": len(sids),
                "parts_done": len(sids), "failures": 0,
                "counts": {"province": len(sids)}, "rows": len(sids),
            })
            write_events(root / "reports" / "status-events.jsonl", [
                event("b1:task:complete", "task", ok=True),
                event("b1:heartbeat:active0", "heartbeat", active=0, backlog=4),
            ])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = rec.main(["--reconcile-status", "--root", str(root),
                                 "--batch", "b1"])
            data = json.loads(buf.getvalue())
            self.assertEqual(code, 0, data)
            self.assertEqual(data["outputs_added"], len(sids))

    def test_strict_batch_refuses_unexpected_output_and_reports_counts(self):
        with tempfile.TemporaryDirectory() as td:
            f = Fixture(td)
            evs = f.events()
            evs.append(event("other-batch:province:9:2026:complete:1",
                             "output", action="added", count=1))
            write_events(f.status, evs)
            before = f.status.read_bytes()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = rec.main(["--reconcile-status", "--strict-batch",
                                 "--root", str(f.root), "--batch", f.batch])
            data = json.loads(out.getvalue())
            self.assertEqual(code, 2, data)
            self.assertIn("unexpected output", data["error"])
            self.assertEqual(data["unexpected_outputs"], 1)
            self.assertEqual(data["missing_outputs"], 2)
            self.assertEqual(data["expected_outputs"], 2)
            self.assertEqual(before, f.status.read_bytes())


if __name__ == "__main__":
    unittest.main()

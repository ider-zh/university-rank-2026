#!/usr/bin/env python3
"""Offline regression tests for the gaokao.cn full collector and verifier.

No network, no external root, no private data. Run:
  python tests/gaokao_cn_offline_test.py -v
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/pipelines/admissions'))

import gaokao_cn_full as full  # noqa: E402
import gaokao_cn_verify as verify  # noqa: E402


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def write_page_files(pdir, page, rows, dataset, sid, year, num_found, size=20):
    keys = [r.get("dedup_key") or r.get("source_record_id") or full.row_key(dataset, r) for r in rows]
    meta = full.write_page(pdir, page, rows, num_found, keys, dataset, sid, year,
                           False, size, [])
    return meta


def make_row(dataset, sid=1, year=2026, prov=33, special_id="s1", name="计算机"):
    raw = {"min": 600, "min_section": 1000, "local_batch_name": "本科批",
           "local_province_name": "浙江", "year": year,
           **({"spname": name, "id": special_id} if dataset == "special" else {})}
    rid = "id:" + special_id if dataset == "special" else "row:" + sha(canon(raw))
    row = {
        "dataset": dataset,
        "record_type": "institution_province" if dataset == "province" else "major_special",
        "source": "gaokao.cn",
        "collection_batch": "test",
        "school_id": sid, "school_title": "测试大学",
        "province_id": 11 if dataset == "province" else None,
        "school_province": "北京" if dataset == "province" else None,
        "admission_province_id": prov, "admission_province": "浙江",
        "province_source": "name",
        "campus": None, "campus_text": None, "year": year,
        "batch_id": "1", "batch_name": "本科批",
        "subject_category": "综合", "admission_type": "普通类",
        "special_group": None, "group_status": "absent", "group_name": None,
        "group_subject": None, "group_subject_codes": None,
        "group_first_subject_code": None,
        "major_code": "0809" if dataset == "special" else None,
        "major_name": name if dataset == "special" else None,
        "major_spe_id": "sp1" if dataset == "special" else None,
        "major_special_id": special_id if dataset == "special" else None,
        "major_subject": None, "major_subject_codes": None,
        "major_first_subject_code": None,
        "line_type": "院校录取线" if dataset == "province" else "专业录取线",
        "source_record_id": rid,
        "raw": raw,
        "score_min": 600, "score_min_status": "numeric", "score_min_display": "600",
        "score_max": 610, "score_max_status": "numeric", "score_max_display": "610",
        "score_average": 605, "score_average_status": "numeric", "score_average_display": "605",
        "score_filing": None, "score_filing_status": "blank", "score_filing_display": "",
        "score_proscore": None, "score_proscore_status": "blank", "score_proscore_display": "",
        "rank_min": 1000, "rank_min_status": "numeric", "rank_min_display": "1000",
        "plan_count": 2, "plan_count_status": "numeric", "plan_count_display": "2",
        "admissions_display": None,
        "diff": None, "diff_status": "blank", "diff_display": "",
        "dedup_key": rid,
        "business_key": f"{dataset}|{sid}|{year}|{prov}",
    }
    return row


class CollectorOfflineTest(unittest.TestCase):
    def test_pages_contiguous_and_duplicate(self):
        pages = {
            1: {"num_found": 4, "items": 2, "unique": 2, "keys": ["a", "b"]},
            2: {"num_found": 4, "items": 2, "unique": 2, "keys": ["c", "d"]},
        }
        self.assertTrue(full.pages_consistent(pages))
        self.assertFalse(full.pages_consistent({1: pages[1], 3: pages[2]}))
        dup = {1: {"num_found": 2, "items": 2, "unique": 1, "keys": ["a", "a"]}}
        self.assertFalse(full.pages_consistent(dup))

    def test_partition_summary_rejects_missing_page(self):
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            r1 = make_row("province", prov=33)
            r2 = make_row("province", prov=44)
            write_page_files(pdir, 1, [r1], "province", 1, 2026, 2)
            write_page_files(pdir, 3, [r2], "province", 1, 2026, 2)
            pages = full.load_pages(pdir)
            self.assertFalse(full.pages_consistent(pages))
            psum = full.write_partition_summary(pdir, "province", 1, 2026, pages, "complete")
            self.assertEqual(psum["status"], "unstable")

    def test_1090_fallback_and_resume(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake = FakeClient()
            page = full.fetch_page(fake, root, "special", 34, 2026, 1, False)
            self.assertEqual(page["page_size"], 10)
            self.assertEqual(page["items"], 10)
            self.assertEqual(page["num_found"], 10)
            self.assertEqual(len(page["source_urls"]), 2)
            self.assertTrue((root / "cache/special/school-34/year-2026/page-0001.fallback-size10.json").exists())
            self.assertTrue((root / "cache/special/school-34/year-2026/page-0001.size10.json").exists())
            # Resume must use the completed fallback without touching the network.
            page2 = full.fetch_page(fake, root, "special", 34, 2026, 1, True)
            self.assertTrue(page2.get("from_cache"))
            self.assertEqual(page2["items"], 10)

    def test_1090_logical_pages_are_20_rows_without_empty_tail(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            page = full.fetch_page(Fallback132Fake(), root, "special", 34, 2026, 7, False)
            self.assertEqual(page["logical_page_size"], 20)
            self.assertEqual(page["page_size"], 10)
            self.assertEqual(page["items"], 12)
            self.assertEqual(page["num_found"], 132)
            self.assertTrue((root / "cache/special/school-34/year-2026/page-0007.fallback-size10.json").exists())
            # The old code advanced by the fallback size (10), fetching page 8
            # and writing an empty logical page. Logical pages must stop at 7.
            self.assertFalse((root / "cache/special/school-34/year-2026/page-0008.fallback-size10.json").exists())

    def test_school_location_hk_macau_only_by_name(self):
        row = make_row("province", sid=1220, prov=46)
        row["province_id"] = 81
        row["school_province"] = "香港"
        self.assertEqual([], verify.check_row_fields(row, "province", 1220, 2026))
        row["province_id"] = 82
        row["school_province"] = "澳门"
        self.assertEqual([], verify.check_row_fields(row, "province", 1220, 2026))
        # 81/82 are school locations, never admission provinces.
        row["province_id"] = 81
        row["school_province"] = "北京"
        self.assertIn("province_id", verify.check_row_fields(row, "province", 1220, 2026))
        row["province_id"] = 11
        row["school_province"] = "北京"
        row["admission_province_id"] = 81
        self.assertIn("admission_province_id",
                      verify.check_row_fields(row, "province", 1220, 2026))
        # Special rows still require an empty school-location province_id.
        special = make_row("special", sid=1220, prov=46)
        self.assertEqual([], verify.check_row_fields(special, "special", 1220, 2026))
        special["province_id"] = 81
        self.assertIn("special_has_province_id",
                      verify.check_row_fields(special, "special", 1220, 2026))

    def test_status_contract_and_dedup(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "status-events.jsonl"
            w = full.StatusWriter(p)
            self.assertTrue(w.emit("task", "batch:task:partial", 1, ok=False, dataset="x"))
            self.assertFalse(w.emit("task", "batch:task:partial", 2, ok=False))
            self.assertTrue(w.emit("output", "batch:output:1", 3, action="added", count=2,
                                   dataset="province"))
            lines = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(set(lines[0]), {"v", "module", "id", "at", "kind", "ok"})
            self.assertFalse(lines[0]["ok"])
            self.assertEqual(set(lines[1]), {"v", "module", "id", "at", "kind", "action", "count"})

    def test_old_manifest_resume_without_selection_hash(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = root / "batches" / "b-old"
            csvp = Path(td) / "schools.csv"
            csvp.write_text("school_id,title\n1,测试大学\n", encoding="utf-8-sig")
            for dataset in ("province", "special"):
                pdir = batch / "parts" / dataset / "school-1" / "year-2026"
                pdir.mkdir(parents=True)
                row = make_row(dataset, special_id="x1")
                write_page_files(pdir, 1, [row], dataset, 1, 2026, 1)
                full.build_rows_file(pdir, full.load_pages(pdir))
                full.write_partition_summary(pdir, dataset, 1, 2026,
                                            full.load_pages(pdir), "complete")
            write_json(batch / "manifest.json", {
                "api": {"sort_mode": "none"},
                "school_csv_sha256": hashlib.sha256(csvp.read_bytes()).hexdigest(),
                "school_count": 1, "years": [2026], "datasets": ["province", "special"],
                "started_at_utc": "old-start",
            })
            args = type("Args", (), {
                "root": str(root), "school_csv": str(csvp), "batch": "b-old",
                "years": "2026", "datasets": "both", "schools": None, "limit": 0,
                "resume": True, "delay": 0, "jitter": 0, "timeout": 1, "retry": 0,
                "max_pages": 10,
            })()
            self.assertEqual(full.run_full(args), 0)
            summary = json.loads((batch / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "complete")
            manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["started_at_utc"], "old-start")
            self.assertIn("resumed_at_utc", manifest)


class FakeClient:
    """Deterministic, offline stand-in for Client.get."""
    def __init__(self):
        self.requests = 0

    def get(self, url):
        self.requests += 1
        if "size=20" in url:
            raise full.ApiCodeError("1090", "page too large")
        page = int(url.split("page=")[1].split("&")[0])
        items = [
            {"id": f"p{page}-{i}", "spname": "计算机", "local_batch_name": "本科批",
             "local_province_name": "浙江", "year": 2026, "min": 600, "min_section": 1000}
            for i in range(5)
        ]
        return {"code": "0000", "data": {"numFound": 10, "item": items}}


class Fallback132Fake:
    """size=20 rejected; 10-row pages, last logical page has 12 rows."""
    def __init__(self):
        self.requests = 0

    def get(self, url):
        self.requests += 1
        if "size=20" in url:
            raise full.ApiCodeError("1090", "page too large")
        page = int(url.split("page=")[1].split("&")[0])
        start = (page - 1) * 10
        count = max(0, min(10, 132 - start))
        items = [
            {"id": f"p{page}-{i}", "spname": "计算机", "local_batch_name": "本科批",
             "local_province_name": "浙江", "year": 2026, "min": 600, "min_section": 1000}
            for i in range(count)
        ]
        return {"code": "0000", "data": {"numFound": 132, "item": items}}


class ProvinceRepairFake:
    """31-province fake: 北京 2 rows, 浙江 1 row, all others empty."""
    def __init__(self):
        self.requests = 0

    def get(self, url):
        self.requests += 1
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        total = {11: 2, 33: 1}.get(pid, 0)
        names = {11: "北京", 33: "浙江"}
        items = [] if page > 1 else [
            {"school_id": 1, "year": 2026, "province_id": 11,
             "local_province_name": names[pid], "min": 600 + i, "min_section": 1000 + i,
             "local_batch_name": "本科批", "spname": f"专业-{pid}-{i}"}
            for i in range(total)
        ]
        return {"code": "0000", "data": {"numFound": total, "item": items}}


class TenPageRepairFake:
    """One province has numFound=132 returned 10 rows per page (14 pages)."""
    def __init__(self):
        self.requests = 0

    def get(self, url):
        self.requests += 1
        if "size=20" in url:
            raise full.ApiCodeError("1090", "page too large")
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        total = 132 if pid == 11 else 0
        if page <= 13:
            count = 10
        elif page == 14:
            count = 2
        else:
            count = 0
        items = [] if pid != 11 else [
            {"school_id": 34, "year": 2026, "province_id": 11,
             "local_province_name": "北京", "min": 600 + (page - 1) * 10 + i,
             "min_section": 1000 + (page - 1) * 10 + i,
             "local_batch_name": "本科批", "spname": f"专业-{page}-{i}"}
            for i in range(count)
        ]
        return {"code": "0000", "data": {"numFound": total, "item": items}}


class MultiProvinceRepairFake:
    """Four non-empty provinces with different numFound; all others empty."""
    COUNTS = {11: 5, 33: 3, 44: 2, 51: 4}

    def __init__(self):
        self.requests = 0

    def get(self, url):
        self.requests += 1
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        total = self.COUNTS.get(pid, 0)
        names = {11: "北京", 33: "浙江", 44: "广东", 51: "四川"}
        items = [] if page > 1 else [
            {"school_id": 1, "year": 2026, "province_id": 11,
             "local_province_name": names[pid], "min": 600 + i,
             "min_section": 1000 + i, "local_batch_name": "本科批",
             "spname": f"专业-{pid}-{i}"}
            for i in range(total)
        ]
        return {"code": "0000", "data": {"numFound": total, "item": items}}


class SecondaryRepairFake:
    """Province 11 has 87 rows / 86 unique; national has the other duplicate.

    Province: ids 1..85 plus id 87 twice => 87 items, unique 86.
    National: ids 1..86 plus id 1 twice => 87 items, unique 86.
    Their union has exactly 87 unique ids.
    """
    def __init__(self):
        self.requests = 0

    @staticmethod
    def item(i):
        return {
            "school_id": 1, "year": 2026, "province_id": 11,
            "local_province_name": "北京", "min": 600 + i,
            "min_section": 1000 + i, "local_batch_name": "本科批",
            "name": "测试大学",
        }

    def get(self, url):
        self.requests += 1
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        if pid != 11:
            return {"code": "0000", "data": {"numFound": 0, "item": []}}
        if page <= 4:
            ids = list(range((page - 1) * 20 + 1, page * 20 + 1))
        elif page == 5:
            ids = [81, 82, 83, 84, 85, 87, 87]
        else:
            ids = []
        return {"code": "0000", "data": {"numFound": 87,
                                          "item": [self.item(i) for i in ids]}}


class Extra206RepairFake:
    """Province 11: size20 union 205/206; extra size10 returns 206 unique.

    The existing province pages contain 206 rows but one duplicate, so the
    ordinary and secondary paths cannot reach numFound=206. The bounded third
    layer re-fetches the same province at size=10 from page 1.
    """
    def __init__(self, drop_extra_page=False, force_1090=False):
        self.requests = 0
        self.drop_extra_page = drop_extra_page
        self.force_1090 = force_1090

    @staticmethod
    def item(i):
        return {
            "school_id": 1, "year": 2026, "province_id": 11,
            "local_province_name": "北京", "min": 600 + i,
            "min_section": 1000 + i, "local_batch_name": "本科批",
            "name": "测试大学",
        }

    def get(self, url):
        self.requests += 1
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        size = int(url.split("size=")[1].split("&")[0])
        if pid != 11:
            return {"code": "0000", "data": {"numFound": 0, "item": []}}
        if size == 20:
            if page <= 10:
                ids = list(range((page - 1) * 20 + 1, page * 20 + 1))
            elif page == 11:
                ids = [201, 202, 203, 204, 205, 1]  # 206 items, 205 unique
            else:
                ids = []
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in ids]}}
        if size == 10:
            if self.force_1090:
                raise full.ApiCodeError("1090", "page too large")
            if self.drop_extra_page and page == 21:
                return {"code": "0000", "data": {"numFound": 206, "item": []}}
            start = (page - 1) * 10
            count = max(0, min(10, 206 - start))
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in range(start + 1, start + count + 1)]}}
        if size == 5:
            start = (page - 1) * 5
            count = max(0, min(5, 206 - start))
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in range(start + 1, start + count + 1)]}}
        raise AssertionError(f"unexpected size {size}")


class ExtraBoundaryFake:
    """size10 returns 206 items/200 unique; size19/17 can close the gap."""

    def __init__(self, size19="full", size17="full", drop19=False, conflict=False):
        self.requests = 0
        self.urls = []
        self.size19 = size19
        self.size17 = size17
        self.drop19 = drop19
        self.conflict = conflict

    @staticmethod
    def item(i, val=None):
        return {
            "school_id": 1, "year": 2026, "province_id": 11,
            "local_province_name": "北京", "min": (600 + i) if val is None else val,
            "min_section": 1000 + i, "local_batch_name": "本科批",
            "name": "测试大学",
        }

    def get(self, url):
        self.requests += 1
        pid = int(url.split("local_province_id=")[1].split("&")[0])
        page = int(url.split("page=")[1].split("&")[0])
        size = int(url.split("size=")[1].split("&")[0])
        if pid != 11:
            return {"code": "0000", "data": {"numFound": 0, "item": []}}
        if size == 20:
            if page <= 10:
                ids = list(range((page - 1) * 20 + 1, page * 20 + 1))
            elif page == 11:
                ids = [201, 202, 203, 204, 205, 1]
            else:
                ids = []
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in ids]}}
        if size == 10:
            if page <= 20:
                ids = list(range((page - 1) * 10 + 1, page * 10 + 1))
            elif page == 21:
                ids = [201, 202, 203, 204, 205, 1]
            else:
                ids = []
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in ids]}}
        if size == 19:
            if self.drop19 and page == 5:
                return {"code": "0000", "data": {"numFound": 206, "item": []}}
            if self.size19 == "short":
                ids = (list(range((page - 1) * 19 + 1, page * 19 + 1))
                       if page <= 10 else [201, 202, 203, 204, 205] + [1] * 11)
            else:
                ids = list(range((page - 1) * 19 + 1, min(page * 19, 206) + 1))
            val = 999 if self.conflict else None
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i, val if i == 100 else None)
                                                       for i in ids]}}
        if size == 17:
            if self.size17 == "short":
                ids = (list(range((page - 1) * 17 + 1, page * 17 + 1))
                       if page <= 12 else [205, 1])
            else:
                ids = list(range((page - 1) * 17 + 1, min(page * 17, 206) + 1))
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in ids]}}
        if size == 5:
            ids = list(range((page - 1) * 5 + 1, min(page * 5, 206) + 1))
            return {"code": "0000", "data": {"numFound": 206,
                                              "item": [self.item(i) for i in ids]}}
        raise AssertionError(f"unexpected size {size}")


class RepairTest(unittest.TestCase):
    def test_secondary_merge_national_and_province_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            # National original pages: 1..86 plus duplicate 1, 87 items,
            # 86 unique. This is deliberately left unstable.
            for page in range(1, 6):
                if page <= 4:
                    ids = list(range((page - 1) * 20 + 1, page * 20 + 1))
                else:
                    ids = [81, 82, 83, 84, 85, 86, 1]
                rows = [full.normalize("province", SecondaryRepairFake.item(i),
                                       "b1", "测试大学") for i in ids]
                write_page_files(pdir, page, rows, "province", 1, 2026, 87)
            full.write_partition_summary(
                pdir, "province", 1, 2026, full.load_pages(pdir), "complete")
            self.assertEqual(json.loads((pdir / "partition.json").read_text(
                encoding="utf-8"))["status"], "unstable")
            args = type("Args", (), {"batch": "b1", "resume": True, "max_pages": 10})()
            fake = SecondaryRepairFake()
            ok, meta, err = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 87, args)
            self.assertTrue(ok, err)
            self.assertEqual(meta["unique"], 87)
            self.assertEqual(meta["secondary_provinces"], [11])
            sdir = pdir / "repair" / "province-11" / "secondary"
            self.assertTrue((sdir / "rows.jsonl").exists())
            self.assertTrue((sdir / "evidence.jsonl").exists())
            self.assertEqual(len(list((sdir / "evidence.jsonl").read_text(
                encoding="utf-8").splitlines())), 87)
            # Original province page and national shard remain untouched.
            self.assertTrue((pdir / "repair" / "province-11" / "page-0005.jsonl").exists())
            self.assertTrue((pdir / "page-0005.jsonl").exists())
            # A completed repair is a no-network no-op.
            before = fake.requests
            ok2, _meta2, err2 = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 87, args)
            self.assertTrue(ok2, err2)
            self.assertEqual(fake.requests, before)
            write_json(batch / "manifest.json", {
                "school_count": 1, "years": [2026], "datasets": ["province"]})
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 1)
            self.assertTrue(report["ok"], report["partition_issues"])
            self.assertEqual(report["idempotence"]["byte_equal"], 1)
            # Evidence is not optional: a missing per-row source must fail.
            ev = sdir / "evidence.jsonl"
            lines = ev.read_text(encoding="utf-8").splitlines()
            broken = json.loads(lines[0])
            broken["sources"] = []
            lines[0] = json.dumps(broken, ensure_ascii=False)
            ev.write_text("\n".join(lines) + "\n", encoding="utf-8")
            report2, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report2["partitions"]["repaired"], 0)
            self.assertGreaterEqual(report2["partitions"]["hard_error"], 1)

    def test_repair_one_writes_no_summary_or_original_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 3, "items": 4, "unique": 3,
            })
            fake = ProvinceRepairFake()
            args = type("Args", (), {
                "root": str(root), "batch": "b1", "school_id": 1,
                "repair_year": 2026, "one_dataset": "province",
                "delay": 0, "jitter": 0, "timeout": 1, "retry": 0,
                "resume": False, "max_pages": 10,
            })()
            old_client = full.Client
            full.Client = lambda *_a, **_k: fake
            try:
                rc = full.run_repair_one(args)
            finally:
                full.Client = old_client
            self.assertEqual(rc, 0)
            self.assertFalse((root / "batches" / "b1" / "summary.json").exists())
            self.assertEqual(json.loads((pdir / "partition.json").read_text(
                encoding="utf-8"))["status"], "unstable")
            self.assertEqual(json.loads((pdir / "repair" / "repair.json").read_text(
                encoding="utf-8"))["status"], "complete")

    def test_31_province_repair_and_strict_total(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 3, "items": 4, "unique": 3,
            })
            args = type("Args", (), {
                "batch": "b-repair", "resume": True, "max_pages": 10,
            })()
            ok, meta, err = full.repair_partition(
                ProvinceRepairFake(), root, pdir, "province", 1, 2026, 3, args)
            self.assertTrue(ok, err)
            self.assertEqual(meta["unique"], 3)
            self.assertTrue((pdir / "repair" / "rows.jsonl").exists())
            self.assertEqual(len(list((pdir / "repair").glob("province-*"))), 31)
            # original partition must remain untouched/unstable
            self.assertEqual(json.loads((pdir / "partition.json").read_text(encoding="utf-8"))["status"],
                             "unstable")
            ok, _, err = full.validate_repair_set(pdir, "province", 1, 2026, 3)
            self.assertTrue(ok, err)

    def test_repair_total_mismatch_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            args = type("Args", (), {
                "batch": "b-repair-bad", "resume": True, "max_pages": 10,
            })()
            # fake has 3; claim national 4 => must fail and write repair.json unstable
            ok, meta, err = full.repair_partition(
                ProvinceRepairFake(), root, pdir, "province", 1, 2026, 4, args)
            self.assertFalse(ok)
            self.assertIn("repair", (err or "").lower())
            rmeta = json.loads((pdir / "repair" / "repair.json").read_text(encoding="utf-8"))
            self.assertEqual(rmeta["status"], "unstable")

    def test_1090_repair_cache_has_province_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "parts" / "special" / "school-34" / "year-2026"
            pdir.mkdir(parents=True)
            fake = FakeClient()
            page = full.fetch_page(fake, root, "special", 34, 2026, 1, False,
                                   local_province_id=11)
            self.assertEqual(page["page_size"], 10)
            self.assertTrue((root / "cache/special/school-34/year-2026/page-0001.prov11.fallback-size10.json").exists())
            self.assertTrue((root / "cache/special/school-34/year-2026/page-0001.prov11.size10.json").exists())

    def test_repair_1090_pages_do_not_stop_at_page_size(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "parts" / "province" / "school-34" / "year-2026"
            pdir.mkdir(parents=True)
            args = type("Args", (), {
                "batch": "b-1090-repair", "resume": True, "max_pages": 100,
            })()
            ok, meta, err = full.repair_partition(
                TenPageRepairFake(), root, pdir, "province", 34, 2026, 132, args)
            self.assertTrue(ok, err)
            self.assertEqual(meta["unique"], 132)
            pp = pdir / "repair" / "province-11"
            # 132 rows at server size=10 become 7 logical fallback pages;
            # the raw page-0014 cache proves the server 10-row paging was read.
            self.assertTrue((pp / "page-0007.jsonl").exists())
            self.assertTrue((root / "cache/province/school-34/year-2026/page-0014.prov11.size10.json").exists())

    def test_run_full_uses_repair_in_final_aggregate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            csv = root / "schools.csv"
            csv.write_text("\ufeffschool_id,title\n1,测试大学\n", encoding="utf-8")
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 3, "items": 4, "unique": 3,
            })
            repair_args = type("Args", (), {"batch": "b1", "resume": True, "max_pages": 10})()
            ok, _meta, err = full.repair_partition(
                ProvinceRepairFake(), root, pdir, "province", 1, 2026, 3, repair_args)
            self.assertTrue(ok, err)
            args = type("Args", (), {
                "root": str(root), "school_csv": str(csv), "batch": "b1",
                "schools": None, "limit": 0, "years": "2026",
                "datasets": "province", "resume": True,
                "delay": 0.0, "jitter": 0.0, "timeout": 5, "retry": 0,
                "max_pages": 10, "repair_unstable": True,
            })()
            rc = full.run_full(args)
            self.assertEqual(rc, 0)
            summary = json.loads((batch / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "complete")
            self.assertEqual(summary["counts"]["province"], 3)
            self.assertEqual(len((batch / "province.jsonl").read_text(encoding="utf-8").splitlines()), 3)

    def test_run_full_repairs_new_unstable_in_same_run(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            csv = root / "schools.csv"
            csv.write_text("\ufeffschool_id,title\n1,测试大学\n", encoding="utf-8")
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            # Four source rows but only three unique keys: this is exactly the
            # first-run unstable condition, with no pre-existing partition.json.
            rows = [
                {"dataset": "province", "school_id": 1, "year": 2026,
                 "dedup_key": f"k{i % 3}", "score_min": 600, "score_min_status": "numeric",
                 "admission_province_id": 11, "admission_province": "北京",
                 "major_name": None}
                for i in range(4)
            ]
            full.write_page(pdir, 1, rows, 3, [r["dedup_key"] for r in rows],
                            "province", 1, 2026, False, 20, [])
            args = type("Args", (), {
                "root": str(root), "school_csv": str(csv), "batch": "b1",
                "schools": None, "limit": 0, "years": "2026",
                "datasets": "province", "resume": False,
                "delay": 0.0, "jitter": 0.0, "timeout": 5, "retry": 0,
                "max_pages": 10, "repair_unstable": True,
            })()
            old_client = full.Client
            full.Client = lambda *a, **k: ProvinceRepairFake()
            try:
                rc = full.run_full(args)
            finally:
                full.Client = old_client
            self.assertEqual(rc, 0)
            summary = json.loads((root / "batches/b1/summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "complete")
            self.assertEqual(summary["counts"]["province"], 3)
            self.assertTrue((pdir / "repair" / "repair.json").exists())

    def test_verifier_accepts_real_repair_shards(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 3, "items": 4, "unique": 3,
            })
            write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                                  "datasets": ["province"]})
            args = type("Args", (), {"batch": "b1", "resume": True, "max_pages": 10})()
            ok, _meta, err = full.repair_partition(
                ProvinceRepairFake(), root, pdir, "province", 1, 2026, 3, args)
            self.assertTrue(ok, err)
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 1)
            self.assertEqual(report["partitions"]["complete"], 0)
            self.assertTrue(report["ok"], report["partition_issues"])

    def test_verifier_repair_allows_different_province_num_found(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 14, "items": 20, "unique": 14,
            })
            write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                                  "datasets": ["province"]})
            args = type("Args", (), {"batch": "b1", "resume": True, "max_pages": 10})()
            ok, _meta, err = full.repair_partition(
                MultiProvinceRepairFake(), root, pdir, "province", 1, 2026, 14, args)
            self.assertTrue(ok, err)
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 1)
            self.assertEqual(report["pages"]["num_found_changed"], 0)
            self.assertTrue(report["ok"], report["partition_issues"])

    def test_extra_206_repair_and_verify(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206, "items": 206,
                "unique": 205, "dupes": 1,
            })
            write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                                  "datasets": ["province"]})
            args = type("Args", (), {"batch": "b1", "resume": True,
                                     "repair_one": True, "max_pages": 100})()
            fake = Extra206RepairFake()
            ok, meta, err = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 206, args)
            self.assertTrue(ok, err)
            self.assertEqual(meta["extra_provinces"], [11])
            ep = pdir / "repair" / "province-11" / "extra" / "partition.json"
            extra = json.loads(ep.read_text(encoding="utf-8"))
            self.assertEqual(extra["source"], "province-extra-size10")
            self.assertEqual(extra["unique"], 206)
            rows = list((pdir / "repair" / "province-11" / "extra" / "rows.jsonl")
                        .read_text(encoding="utf-8").splitlines())
            self.assertEqual(len(rows), 206)
            ok2, _psum, err2 = full._repair_province_ok(
                pdir / "repair" / "province-11", "province", 1, 2026, 11)
            self.assertTrue(ok2, err2)
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 1)
            out0 = Path(str(root) + "-report0.json")
            rc0 = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out0),
                               "--years", "2026", "--no-cache-check"])
            report0 = json.loads(out0.read_text(encoding="utf-8"))
            self.assertEqual(rc0, 0, json.dumps(report0, ensure_ascii=False))
            self.assertTrue(report0["ok"], json.dumps(report0, ensure_ascii=False))
            out0.unlink()

            # A missing extra raw/page must make the verifier reject the
            # derived repair, even though rows/evidence themselves still parse.
            (pdir / "repair" / "province-11" / "extra" / "size10" / "raw"
             / "page-0021.json").unlink()
            ok3, _ep3, err3 = full._extra_province_ok(
                pdir / "repair" / "province-11", "province", 1, 2026, 11)
            self.assertFalse(ok3, err3)
            out = Path(str(root) + "-report2.json")
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report2 = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(report2["ok"])
            out.unlink()

    def test_extra_206_rejects_short_page(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206,
                "items": 206, "unique": 205, "dupes": 1,
            })
            args = type("Args", (), {"repair_one": True, "resume": True,
                                     "batch": "b1", "max_pages": 100})()
            fake = Extra206RepairFake(drop_extra_page=True)
            ok, meta, err = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 206, args)
            self.assertFalse(ok)
            self.assertIn("length", err or "")
            self.assertFalse((pdir / "repair" / "province-11" / "extra"
                              / "partition.json").exists())

    def test_extra_boundary_206_fills_with_size19_and_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206, "items": 206,
                "unique": 205, "dupes": 1,
            })
            write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                                  "datasets": ["province"]})
            args = type("Args", (), {"batch": "b1", "resume": True,
                                     "repair_one": True, "max_pages": 100})()
            fake = ExtraBoundaryFake()
            ok, meta, err = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 206, args)
            self.assertTrue(ok, err)
            ep = pdir / "repair" / "province-11" / "extra" / "partition.json"
            extra = json.loads(ep.read_text(encoding="utf-8"))
            self.assertEqual(extra["source"], "province-extra-size10+size19")
            self.assertEqual(extra["sizes"], [10, 19])
            self.assertEqual(extra["unique"], 206)
            pp = pdir / "repair" / "province-11"
            self.assertTrue(full._extra_union_ok(pp, "province", 1, 2026, 11)[0])
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 1)
            self.assertTrue(report["ok"], report["partition_issues"])
            paths = [ep, pp / "extra" / "rows.jsonl", pp / "extra" / "evidence.jsonl"]
            hashes = [p.read_bytes() for p in paths]
            requests = fake.requests
            ok2, _meta2, err2 = full.repair_partition(
                fake, root, pdir, "province", 1, 2026, 206, args)
            self.assertTrue(ok2, err2)
            self.assertEqual(fake.requests, requests)
            for p, data in zip(paths, hashes):
                self.assertEqual(p.read_bytes(), data)

    def test_extra_boundary_real_layout_keeps_national_province_and_190_cache(self):
        """National pages live under year-YYYY; all evidence paths must be
        relative to that root. size10 has 190 cached rows; only its last two
        pages plus the size19 boundary may be requested."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pp = pdir / "repair" / "province-11"
            pdir.mkdir(parents=True)
            pp.mkdir(parents=True)
            fake = ExtraBoundaryFake()

            def page_ids(page, size=20):
                if page <= 10:
                    return list(range((page - 1) * size + 1, page * size + 1))
                return [201, 202, 203, 204, 205, 1]

            for page in range(1, 12):
                rows = [full.normalize("province", fake.item(i), "b1", "测试大学")
                        for i in page_ids(page)]
                write_page_files(pdir, page, rows, "province", 1, 2026, 206)
                keys = [r["dedup_key"] for r in rows]
                full.write_page(pp, page, rows, 206, keys, "province", 1, 2026,
                                False, 20, [], repair_province_id=11)
            full.write_partition_summary(pdir, "province", 1, 2026,
                                         full.load_pages(pdir), "complete")

            # Prime 19 complete size10 pages (190 rows), then stop as if the
            # previous attempt hit its page budget. No final extra result exists.
            ok, _bundle, _err, _is1090 = full._try_extra_size(
                fake, pp, "province", 1, 2026, 11, 10, 19)
            self.assertFalse(ok)
            self.assertEqual(fake.requests, 19)
            fake.requests = 0

            ok, meta, err = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100, "b1")
            self.assertTrue(ok, err)
            self.assertEqual(meta["source"], "province-extra-size10+size19")
            self.assertEqual(meta["sizes"], [10, 19])
            # size10 pages 20-21 plus all 11 size19 pages; the 190 cached
            # pages are not requested again.
            self.assertEqual(fake.requests, 13)

            ok, _psum, err = full._extra_union_ok(pp, "province", 1, 2026, 11)
            self.assertTrue(ok, err)
            ok, reason, _rows = verify.extra_union_layout(
                pp, "province", 1, 2026, 11, meta)
            self.assertTrue(ok, reason)

            ev = [json.loads(line) for line in
                  (pp / "extra" / "evidence.jsonl").read_text(encoding="utf-8")
                  .splitlines() if line]
            paths = {src["path"] for item in ev for src in item["sources"]}
            self.assertTrue(any(p.startswith("page-") for p in paths))
            self.assertTrue(any(p.startswith("repair/province-11/page-")
                                for p in paths))
            self.assertTrue(any("repair/province-11/extra/size10/" in p
                                for p in paths))
            self.assertTrue(any("repair/province-11/extra/size19/" in p
                                for p in paths))

            bytes_before = [(pp / "extra" / "partition.json").read_bytes(),
                            (pp / "extra" / "rows.jsonl").read_bytes(),
                            (pp / "extra" / "evidence.jsonl").read_bytes()]
            fake.requests = 0
            ok, _meta2, err2 = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100, "b1")
            self.assertTrue(ok, err2)
            self.assertEqual(fake.requests, 0)
            self.assertEqual(bytes_before,
                             [(pp / "extra" / "partition.json").read_bytes(),
                              (pp / "extra" / "rows.jsonl").read_bytes(),
                              (pp / "extra" / "evidence.jsonl").read_bytes()])

    def test_extra_union_national_290_province_206_mixed_page_tamper(self):
        """National evidence has its own numFound, and national pages may mix
        other admission provinces; only target-province rows are evidence."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pp = pdir / "repair" / "province-11"
            pdir.mkdir(parents=True)
            pp.mkdir(parents=True)
            fake = ExtraBoundaryFake()

            def target_item(i, val=None):
                return fake.item(i, val)

            def other_item(i):
                item = fake.item(i)
                item.update({"province_id": 12, "local_province_name": "天津",
                             "school_id": 1, "year": 2026})
                return item

            # National total 290: 206 target-province rows (one duplicate) plus
            # 84 rows from another admission province. The last two pages mix
            # provinces, which is legal for national evidence.
            national_ids = []
            for page in range(1, 16):
                if page <= 10:
                    items = [target_item(i) for i in
                             range((page - 1) * 20 + 1, page * 20 + 1)]
                elif page == 11:
                    items = [target_item(i) for i in [201, 202, 203, 204, 205, 1]]
                    items += [other_item(1000 + i) for i in range(14)]
                elif page <= 14:
                    start = 1000 + 14 + (page - 12) * 20
                    items = [other_item(i) for i in range(start, start + 20)]
                else:
                    start = 1000 + 14 + 3 * 20
                    items = [other_item(i) for i in range(start, start + 10)]
                rows = [full.normalize("province", x, "b1", "测试大学")
                        for x in items]
                write_page_files(pdir, page, rows, "province", 1, 2026, 290)
                national_ids.extend(ids for ids in [len(rows)])
            self.assertEqual(sum(national_ids), 290)
            full.write_partition_summary(pdir, "province", 1, 2026,
                                         full.load_pages(pdir), "complete")
            self.assertEqual(json.loads((pdir / "partition.json").read_text(
                encoding="utf-8"))["num_found"], 290)

            for page in range(1, 12):
                ids = ([201, 202, 203, 204, 205, 1] if page == 11 else
                       list(range((page - 1) * 20 + 1, page * 20 + 1)))
                rows = [full.normalize("province", target_item(i), "b1", "测试大学")
                        for i in ids]
                keys = [r["dedup_key"] for r in rows]
                full.write_page(pp, page, rows, 206, keys, "province", 1, 2026,
                                False, 20, [], repair_province_id=11)

            ok, meta, err = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100, "b1")
            self.assertTrue(ok, err)
            self.assertEqual(meta["num_found"], 206)
            self.assertEqual(meta["unique"], 206)
            ok, _psum, err = full._extra_union_ok(pp, "province", 1, 2026, 11)
            self.assertTrue(ok, err)
            ok, reason, _rows = verify.extra_union_layout(
                pp, "province", 1, 2026, 11, meta)
            self.assertTrue(ok, reason)

            fake.requests = 0
            ok, _meta2, err2 = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100, "b1")
            self.assertTrue(ok, err2)
            self.assertEqual(fake.requests, 0)

            ev = [json.loads(line) for line in
                  (pp / "extra" / "evidence.jsonl").read_text(encoding="utf-8")
                  .splitlines() if line]
            national_refs = [src for item in ev for src in item["sources"]
                             if src["which"] == "national"]
            self.assertTrue(national_refs)
            self.assertTrue(all(src["num_found"] == 290 for src in national_refs))

            npart = pdir / "partition.json"
            nbytes = npart.read_bytes()
            tampered = json.loads(nbytes.decode("utf-8"))
            tampered["num_found"] = 291
            npart.write_text(json.dumps(tampered, ensure_ascii=False),
                             encoding="utf-8")
            self.assertFalse(full._extra_union_ok(
                pp, "province", 1, 2026, 11)[0])
            self.assertFalse(verify.extra_union_layout(
                pp, "province", 1, 2026, 11, meta)[0])
            npart.write_bytes(nbytes)

            meta_path = pdir / "page-0011.meta.json"
            mbytes = meta_path.read_bytes()
            m = json.loads(mbytes.decode("utf-8"))
            m["num_found"] = 289
            meta_path.write_text(json.dumps(m, ensure_ascii=False),
                                 encoding="utf-8")
            self.assertFalse(full._extra_union_ok(
                pp, "province", 1, 2026, 11)[0])
            self.assertFalse(verify.extra_union_layout(
                pp, "province", 1, 2026, 11, meta)[0])
            meta_path.write_bytes(mbytes)

    def test_extra_boundary_falls_to_size17_when_size19_short(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pp = pdir / "repair" / "province-11"
            pp.mkdir(parents=True)
            rows = [full.normalize("province", Extra206RepairFake.item(i), None, None)
                    for i in list(range(1, 206)) + [1]]
            full.write_page(pp, 1, rows, 206, [r["dedup_key"] for r in rows],
                            "province", 1, 2026, False, 20,
                            repair_province_id=11)
            full.write_partition_summary(pp, "province", 1, 2026,
                                         full.load_pages(pp), "complete")
            full.build_rows_file(pp, full.load_pages(pp))
            fake = ExtraBoundaryFake(size19="short", size17="full")
            ok, meta, err = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100)
            self.assertTrue(ok, err)
            self.assertEqual(meta["source"], "province-extra-size10+size17+size19")
            self.assertEqual(meta["sizes"], [10, 17, 19])
            self.assertEqual(meta["unique"], 206)
            self.assertTrue(full._extra_union_ok(pp, "province", 1, 2026, 11)[0])

    def test_extra_boundary_still_missing_does_not_write_success(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206, "items": 206,
                "unique": 205, "dupes": 1,
            })
            args = type("Args", (), {"batch": "b1", "resume": True,
                                     "repair_one": True, "max_pages": 100})()
            ok, _meta, _err = full.repair_partition(
                ExtraBoundaryFake(size19="short", size17="short"),
                root, pdir, "province", 1, 2026, 206, args)
            self.assertFalse(ok)
            self.assertFalse((pdir / "repair" / "province-11" / "extra"
                              / "partition.json").exists())

    def test_extra_boundary_conflict_and_missing_page_rejected(self):
        for kwargs in ({"conflict": True}, {"drop19": True}):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
                pdir.mkdir(parents=True)
                write_json(pdir / "partition.json", {
                    "dataset": "province", "school_id": 1, "year": 2026,
                    "status": "unstable", "num_found": 206, "items": 206,
                    "unique": 205, "dupes": 1,
                })
                args = type("Args", (), {"batch": "b1", "resume": True,
                                         "repair_one": True, "max_pages": 100})()
                ok, _meta, _err = full.repair_partition(
                    ExtraBoundaryFake(**kwargs), root, pdir, "province", 1, 2026, 206, args)
                self.assertFalse(ok)
                self.assertFalse((pdir / "repair" / "province-11" / "extra"
                                  / "partition.json").exists())

    def test_extra_boundary_evidence_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206, "items": 206,
                "unique": 205, "dupes": 1,
            })
            args = type("Args", (), {"batch": "b1", "resume": True,
                                     "repair_one": True, "max_pages": 100})()
            ok, _meta, err = full.repair_partition(
                ExtraBoundaryFake(), root, pdir, "province", 1, 2026, 206, args)
            self.assertTrue(ok, err)
            pp = pdir / "repair" / "province-11"
            (pp / "extra" / "size19" / "page-0005.jsonl").write_text("{}\n",
                                                                     encoding="utf-8")
            self.assertFalse(full._extra_union_ok(pp, "province", 1, 2026, 11)[0])
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertGreater(report["partitions"]["hard_error"], 0)

    def test_extra_206_falls_back_to_size5_on_1090(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 206, "items": 206,
                "unique": 205, "dupes": 1,
            })
            args = type("Args", (), {"repair_one": True, "batch": "b1",
                                     "max_pages": 100})()
            # Build the two immutable source page sets directly; the extra
            # builder is what must choose size=5 after a simulated 1090.
            pp = pdir / "repair" / "province-11"
            pp.mkdir(parents=True)
            rows = [full.normalize("province", Extra206RepairFake.item(i), None, None)
                    for i in list(range(1, 206)) + [1]]
            full.write_page(pp, 1, rows, 206, [r["dedup_key"] for r in rows],
                            "province", 1, 2026, False, 20,
                            repair_province_id=11)
            full.write_partition_summary(pp, "province", 1, 2026,
                                         full.load_pages(pp), "complete")
            full.build_rows_file(pp, full.load_pages(pp))
            fake = Extra206RepairFake(force_1090=True)
            ok, meta, err = full.build_extra_repair(
                fake, pp, "province", 1, 2026, 11, 100)
            self.assertTrue(ok, err)
            self.assertEqual(meta["source"], "province-extra-size5")
            self.assertEqual(meta["unique"], 206)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            batch = root / "batches" / "b1"
            pdir = batch / "parts" / "province" / "school-1" / "year-2026"
            pdir.mkdir(parents=True)
            write_json(pdir / "partition.json", {
                "dataset": "province", "school_id": 1, "year": 2026,
                "status": "unstable", "num_found": 3, "items": 4, "unique": 3,
            })
            write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                                  "datasets": ["province"]})
            args = type("Args", (), {"batch": "b1", "resume": True, "max_pages": 10})()
            ok, _meta, err = full.repair_partition(
                ProvinceRepairFake(), root, pdir, "province", 1, 2026, 3, args)
            self.assertTrue(ok, err)
            # Corrupt one province shard: it must no longer be accepted as complete.
            write_json(pdir / "repair" / "province-11" / "partition.json",
                       {"status": "unstable", "dataset": "province",
                        "school_id": 1, "year": 2026, "num_found": 2})
            report, *_ = verify.verify(root, "b1", [2026], 20, 0, False)
            self.assertEqual(report["partitions"]["repaired"], 0)
            self.assertGreaterEqual(report["gaps"]["incomplete_partitions"], 1)
            self.assertGreaterEqual(report["partitions"]["hard_error"], 1)


class VerifierOfflineTest(unittest.TestCase):
    def make_batch(self, root: Path, incomplete=False):
        batch = root / "batches" / "b1"
        pdir = batch / "parts" / "province" / "school-1" / "year-2026"
        sdir = batch / "parts" / "special" / "school-1" / "year-2026"
        pdir.mkdir(parents=True)
        sdir.mkdir(parents=True)
        p1 = make_row("province", prov=33)
        s1 = make_row("special", prov=33, special_id="x1", name="计算机")
        write_page_files(pdir, 1, [p1], "province", 1, 2026, 1)
        write_page_files(sdir, 1, [s1], "special", 1, 2026, 1)
        full.build_rows_file(pdir, full.load_pages(pdir))
        full.build_rows_file(sdir, full.load_pages(sdir))
        full.write_partition_summary(pdir, "province", 1, 2026, full.load_pages(pdir), "complete")
        full.write_partition_summary(sdir, "special", 1, 2026, full.load_pages(sdir), "complete")
        # raw cache for spot check
        for dataset, row, pdir2 in (("province", p1, pdir), ("special", s1, sdir)):
            cp = root / "cache" / dataset / "school-1" / "year-2026" / "page-0001.json"
            write_json(cp, {"code": "0000", "body": {"data": {"numFound": 1, "item": [row["raw"]]}}})
        if incomplete:
            idir = batch / "parts" / "province" / "school-2" / "year-2026"
            idir.mkdir(parents=True)
            write_json(idir / "partition.json", {"status": "running", "items": 0})
        write_json(batch / "manifest.json", {"school_count": 1, "years": [2026],
                                            "datasets": ["province", "special"]})
        return batch

    def test_complete_batch_and_sources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            out = Path(td) / "report.json"
            baseline = Path(td) / "baseline.jsonl"
            baseline.write_text(json.dumps({
                "school_id": 1, "title": "测试大学",
                "school_province_score": [{"year": 2026, "local_province_name": "浙江", "min": 600}],
                "school_special_score": [{"year": 2026, "local_province_name": "浙江", "spname": "计算机"}],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            legacy = Path(td) / "legacy.jsonl"
            legacy.write_text(json.dumps({
                "id": 1, "name": "测试大学", "data_version": "v",
                "data_schoolprovincescore": {"浙江": {"2026": {"本科批": {"min": 600}}}},
                "data_schoolspecialscore": {"浙江": {"2026": {"本科批": {"计算机": {"min": 600}}}}},
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--baseline-jsonl", str(baseline),
                              "--legacy-jsonl", str(legacy)])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(report["ok"])
            self.assertEqual(report["status"], "complete")
            self.assertEqual(report["rows"]["total"], 2)
            self.assertEqual(report["cache_spot_check"]["matched"], 2)
            self.assertTrue((Path(td) / "report.entities.jsonl").exists())
            self.assertEqual(report["baseline"]["common_keys"], 2)
            self.assertEqual(report["legacy"]["common_keys"], 2)

    def test_running_summary_forces_in_progress_even_when_plan_landed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "summary.json", {
                "status": "running", "parts_done": 2, "parts_total": 2})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "in_progress")
            self.assertTrue(report["ok"])
            self.assertTrue(report["all_plan_landed"])
            self.assertEqual(report["pending"]["missing_total"], 0)

    def test_running_summary_reports_pending_plan_schools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "manifest.json", {
                "school_count": 2, "years": [2026], "datasets": ["province", "special"]})
            write_json(batch / "summary.json", {
                "status": "running", "parts_done": 2, "parts_total": 4})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "in_progress")
            self.assertTrue(report["ok"])
            self.assertFalse(report["all_plan_landed"])
            self.assertEqual(report["pending"]["missing_total"], 2)
            self.assertEqual(report["pending"]["by_year_dataset"],
                             {"province:2026": 1, "special:2026": 1})

    def test_complete_summary_requires_full_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "manifest.json", {
                "school_count": 2, "years": [2026], "datasets": ["province", "special"]})
            write_json(batch / "summary.json", {
                "status": "complete", "parts_done": 2, "parts_total": 4})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "failed")
            self.assertFalse(report["ok"])
            self.assertFalse(report["all_plan_landed"])
            self.assertEqual(report["pending"]["missing_total"], 2)

    def test_complete_summary_with_full_plan_is_complete(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "summary.json", {
                "status": "complete", "parts_done": 2, "parts_total": 2})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "complete")
            self.assertTrue(report["ok"])
            self.assertTrue(report["all_plan_landed"])
            self.assertEqual(report["pending"]["missing_total"], 0)

    def test_blocked_summary_is_failed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "summary.json", {
                "status": "blocked", "parts_done": 2, "parts_total": 2})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "failed")
            self.assertFalse(report["ok"])

    def test_hard_partition_error_is_not_ok(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            bad = batch / "parts" / "province" / "school-2" / "year-2026"
            bad.mkdir(parents=True)
            write_json(bad / "partition.json", {
                "dataset": "province", "school_id": 2, "year": 2026,
                "status": "partial", "items": 0, "unique": 0, "num_found": 0})
            write_json(batch / "summary.json", {
                "status": "running", "parts_done": 2, "parts_total": 2})
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "in_progress")
            self.assertFalse(report["ok"])
            self.assertGreater(report["partitions"]["hard_error"], 0)

    def test_in_progress_is_not_complete_or_failed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            self.make_batch(root, incomplete=True)
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "in_progress")
            self.assertEqual(report["partitions"]["skipped_in_progress"], 1)

    def test_missing_page_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            self.make_batch(root)
            pdir = root / "batches" / "b1" / "parts" / "province" / "school-1" / "year-2026"
            (pdir / "page-0001.jsonl").unlink()
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(report["ok"])
            self.assertGreater(report["pages"]["shard_missing"], 0)

    def test_empty_partition_is_not_a_gap(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = root / "batches" / "b-empty"
            pdir = batch / "parts" / "province" / "school-3" / "year-2026"
            pdir.mkdir(parents=True)
            write_page_files(pdir, 1, [], "province", 3, 2026, 0)
            full.build_rows_file(pdir, full.load_pages(pdir))
            full.write_partition_summary(pdir, "province", 3, 2026,
                                        full.load_pages(pdir), "complete")
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b-empty", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["partitions"]["empty"], 1)
            self.assertEqual(report["status"], "complete")

    def test_failed_task_event_cannot_be_complete(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            batch = self.make_batch(root)
            write_json(batch / "summary.json", {"status": "complete"})
            events = root / "reports" / "status-events.jsonl"
            events.parent.mkdir(parents=True)
            events.write_text(json.dumps({
                "v": 1, "module": "gaokao", "id": "bad-task", "at": 1,
                "kind": "task", "ok": False,
            }) + "\n", encoding="utf-8")
            out = Path(td) / "report.json"
            rc = verify.main(["--root", str(root), "--batch", "b1", "--out", str(out),
                              "--years", "2026", "--no-cache-check"])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status_events"]["failed_tasks"], 1)
            self.assertFalse(report["ok"])


class LegacyParserTest(unittest.TestCase):
    def test_legacy_nested_and_missing_year(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "legacy.jsonl"
            p.write_text(json.dumps({
                "id": 7, "name": "七校",
                "data_schoolprovincescore": {"浙江": {"2025": {"本科批": {"min": 600}}}},
                "data_schoolspecialscore": {"浙江": {"2025": {"计算机": {"min": 610}}}},
            }, ensure_ascii=False) + "\n" + json.dumps({
                "id": 8, "name": "八校",
                "data_schoolprovincescore": [{"min": 590}],
            }, ensure_ascii=False) + "\n" + json.dumps({"id": 9, "name": "无结构"}, ensure_ascii=False) + "\n",
                encoding="utf-8-sig")
            stats, counts, schools = verify.load_legacy(p, None, 10)
            self.assertEqual(stats["schools"], 2)
            self.assertEqual(stats["invalid_structures"], 1)
            self.assertEqual(stats["year_missing"]["province"], 1)
            self.assertIn(7, schools["province"][2025])
            self.assertEqual(counts[("province", 7, 2025, 33)], 1)

    def test_legacy_numeric_province_codes_are_admission_only(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "legacy.jsonl"
            p.write_text(json.dumps({
                "id": 7, "name": "七校",
                "data_schoolprovincescore": [
                    {"year": 2025, "province_id": "33", "min": 600},
                ],
                "data_schoolspecialscore": [
                    {"year": 2025, "province": 33, "spname": "计算机", "min": 610},
                    {"province": "33", "spname": "无年份专业", "min": 620},
                ],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            stats, counts, schools = verify.load_legacy(p, None, 10)
            self.assertEqual(counts[("province", 7, 2025, 33)], 1)
            self.assertEqual(counts[("special", 7, 2025, 33)], 1)
            self.assertEqual(counts[("special", 7, None, 33)], 1)
            self.assertEqual(stats["year_missing"]["special"], 1)
            self.assertNotIn(None, schools["special"])

            b = Path(td) / "baseline.jsonl"
            b.write_text(json.dumps({
                "school_id": 7, "title": "七校",
                "school_province_score": [
                    {"year": 2025, "province_id": 33, "min": 600},
                ],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            bstats, bcounts, _ = verify.load_baseline(b, None, 10)
            # The live baseline is the old flat entities table: its school
            # province_id is the admission province, even without local name.
            self.assertEqual(bcounts[("province", 7, 2025, 33)], 1)
            self.assertEqual(bstats["province_unknown"], 0)

    def test_baseline_old_flat_missing_year_keeps_known_province(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "baseline.jsonl"
            p.write_text(json.dumps({
                "school_id": 8, "title": "八校",
                "school_special_score": [
                    {"province": "11", "spname": "无年份专业", "min": 620},
                ],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            stats, counts, schools = verify.load_baseline(p, None, 10)
            self.assertEqual(stats["year_missing"]["special"], 1)
            self.assertEqual(stats["province_unknown"], 0)
            self.assertEqual(counts[("special", 8, None, 11)], 1)
            self.assertNotIn(None, schools["special"])

    def test_baseline_local_name_wins_over_school_province_id(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "baseline.jsonl"
            p.write_text(json.dumps({
                "school_id": 9, "title": "九校",
                "school_province_score": [
                    {"year": 2025, "province_id": 11,
                     "local_province_name": "浙江", "min": 600},
                ],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            stats, counts, _ = verify.load_baseline(p, None, 10)
            self.assertEqual(counts[("province", 9, 2025, 33)], 1)
            self.assertNotIn(("province", 9, 2025, 11), counts)
            self.assertEqual(stats["province_unknown"], 0)

    def test_baseline_missing_special_year_not_inferred(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "baseline.jsonl"
            p.write_text(json.dumps({
                "school_id": 1, "title": "测试",
                "school_special_score": [{"local_province_name": "浙江", "spname": "计算机"}],
            }, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            stats, counts, _ = verify.load_baseline(p, None, 10)
            self.assertEqual(stats["year_missing"]["special"], 1)
            self.assertEqual(stats["records"], 1)
            self.assertEqual(len(counts), 1)


if __name__ == "__main__":
    unittest.main()

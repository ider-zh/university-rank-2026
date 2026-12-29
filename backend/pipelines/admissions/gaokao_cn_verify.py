#!/usr/bin/env python3
"""Offline acceptance verifier for a gaokao.cn full batch.

Read-only against <root>/batches/<batch>; writes only --out. It can run while
the collector is still writing: only partitions with a complete/empty
partition.json and an existing rows.jsonl are inspected, and *.tmp files are
never opened. Standard library only.

Typical:
  python backend/pipelines/admissions/gaokao_cn_verify.py ^
    --root G:\\gaokao-cn-data\\full ^
    --batch full-2026-2020-v1 ^
    --out G:\\gaokao-cn-data\\verify-full.json ^
    --baseline-jsonl G:\\gaokao-cn-data\\entities-3056.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

STATUSES = {"numeric", "zero", "suppressed", "blank", "not-applicable", "text", "range"}
PROVINCES = {
    11: "北京", 12: "天津", 13: "河北", 14: "山西", 15: "内蒙古",
    21: "辽宁", 22: "吉林", 23: "黑龙江", 31: "上海", 32: "江苏",
    33: "浙江", 34: "安徽", 35: "福建", 36: "江西", 37: "山东",
    41: "河南", 42: "湖北", 43: "湖南", 44: "广东", 45: "广西",
    46: "海南", 50: "重庆", 51: "四川", 52: "贵州", 53: "云南",
    54: "西藏", 61: "陕西", 62: "甘肃", 63: "青海", 64: "宁夏", 65: "新疆",
}
PROVINCE_BY_NAME = {v: k for k, v in PROVINCES.items()}
SCHOOL_LOCATION_NAMES = {
    81: {"香港", "香港特别行政区"},
    82: {"澳门", "澳门特别行政区"},
}


def school_location_ok(province_id, school_province):
    """School location is source metadata, not an admission province.

    Hong Kong (81) and Macao (82) are accepted only when the recorded school
    province name matches the code. They must never enter PROVINCES, the
    admission-province checks, or the 31-province repair path.
    """
    pid = as_int(province_id)
    if pid in PROVINCES:
        return True
    name = str(school_province).strip() if school_province is not None else ""
    return pid in SCHOOL_LOCATION_NAMES and name in SCHOOL_LOCATION_NAMES[pid]

PROVINCE_ALIASES = {
    "北京市": "北京", "天津市": "天津", "上海市": "上海", "重庆市": "重庆",
    "内蒙古自治区": "内蒙古", "广西壮族自治区": "广西", "西藏自治区": "西藏",
    "宁夏回族自治区": "宁夏", "新疆维吾尔自治区": "新疆",
}
YEARS_DEFAULT = "2026,2025,2024,2023,2022,2021,2020"
SCORE_FIELDS = {
    "min", "max", "average", "filing", "proscore", "min_section", "num",
    "spname", "sp_name", "local_batch_name", "special_group", "sg_name",
}
SCORE_KEYS = SCORE_FIELDS | {"score", "major_name", "zhuanye", "sp_scode"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def cell(obj):
    if obj is None:
        return None
    return str(obj).strip()


def as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def province_id_from_name(name):
    if not name:
        return None
    s = str(name).strip()
    if s in PROVINCE_BY_NAME:
        return PROVINCE_BY_NAME[s]
    if s in PROVINCE_ALIASES:
        return PROVINCE_BY_NAME.get(PROVINCE_ALIASES[s])
    if s.endswith("省"):
        return PROVINCE_BY_NAME.get(s[:-1])
    return None


def read_json_retry(path, retries=5, delay=0.15):
    """Windows can briefly raise WinError 5 during atomic replace."""
    last = None
    for i in range(retries + 1):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f), None
        except FileNotFoundError:
            return None, "missing"
        except PermissionError as e:
            last = f"PermissionError: {e}"
            time.sleep(delay * (i + 1))
        except (OSError, json.JSONDecodeError) as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(delay * (i + 1))
    return None, last


def iter_jsonl(path):
    """Decode one line at a time; ignore a half-written last line."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except (OSError, PermissionError):
        return


def is_temp(path):
    n = path.name.lower()
    return n.endswith(".tmp") or ".tmp." in n or n.startswith("~$")


def page_files(pdir):
    metas = sorted(p for p in pdir.glob("page-*.meta.json") if not is_temp(p))
    shards = sorted(p for p in pdir.glob("page-*.jsonl") if not is_temp(p))
    return metas, shards


def row_dedup(row):
    return row.get("dedup_key") or row.get("source_record_id") or "row:" + sha256(canon(row))


def page_num(path):
    m = re.search(r"page-(\d+)", path.name)
    return int(m.group(1)) if m else None


def partition_ids(pdir):
    m = re.search(r"school-(\d+)", pdir.parent.name)
    y = re.search(r"year-(\d+)", pdir.name)
    return (int(m.group(1)) if m else None, int(y.group(1)) if y else None)


def _source_value(row):
    raw = row.get("raw")
    if isinstance(raw, dict):
        return canon(raw)
    return canon({k: v for k, v in row.items() if k != "school_title"})


def source_pages_complete(base):
    metas, shards = page_files(base)
    if not metas or len(metas) != len(shards):
        return False
    pnos = sorted(page_num(mp) for mp in metas)
    if any(p is None for p in pnos) or pnos != list(range(1, max(pnos) + 1)):
        return False
    nf = None
    total = 0
    for mp in metas:
        m, merr = read_json_retry(mp)
        pno = page_num(mp)
        if merr or not isinstance(m, dict) or pno is None:
            return False
        if nf is None:
            nf = as_int(m.get("num_found"))
        elif as_int(m.get("num_found")) != nf:
            return False
        shard = base / f"page-{pno:04d}.jsonl"
        if not shard.exists() or is_temp(shard):
            return False
        raw = shard.read_bytes()
        lines = [json.loads(x) for x in raw.decode("utf-8").splitlines() if x.strip()]
        keys = [row_dedup(x) for x in lines]
        if int(m.get("items", -1)) != len(lines) \
                or int(m.get("unique", -1)) != len(set(keys)) \
                or (m.get("sha256") and m["sha256"] != sha256_bytes(raw)) \
                or (m.get("keys") and set(m["keys"]) != set(keys)):
            return False
        if not lines:
            return False
        total += len(lines)
    return nf is not None and nf > 0 and total == nf


def secondary_province_layout(pdir, pp, dataset, sid, year, pid):
    sdir = pp / "secondary"
    sp, serr = read_json_retry(sdir / "partition.json")
    if serr or not isinstance(sp, dict):
        return False, f"partition {serr or 'invalid'}", None
    if sp.get("source") != "national+province-pages" or sp.get("status") != "complete":
        return False, "source/status", None
    if (sp.get("dataset") != dataset or as_int(sp.get("school_id")) != sid
            or as_int(sp.get("year")) != year or as_int(sp.get("province_id")) != pid):
        return False, "identity", None
    rows_path = sdir / "rows.jsonl"
    ev_path = sdir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, "rows/evidence missing", None
    if (sp.get("rows_sha256") != sha256_bytes(rows_path.read_bytes())
            or sp.get("evidence_sha256") != sha256_bytes(ev_path.read_bytes())):
        return False, "rows/evidence hash", None
    rows = list(iter_jsonl(rows_path))
    evidence = list(iter_jsonl(ev_path))
    if len(rows) != int(sp.get("items") or 0) or len(evidence) != len(rows):
        return False, "rows/evidence length", None
    if int(sp.get("unique") or 0) != len(rows) \
            or int(sp.get("province_num_found") or 0) != len(rows) \
            or int(sp.get("num_found") or 0) != len(rows):
        return False, "unique/count", None
    if not source_pages_complete(pdir) or not source_pages_complete(pp):
        return False, "source pages incomplete", None
    ev_by_key = {}
    for item in evidence:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, "evidence key", None
        ev_by_key[key] = item
    seen = set()
    for row in rows:
        key = row_dedup(row)
        if key in seen or key not in ev_by_key:
            return False, "row/evidence key", None
        seen.add(key)
        if as_int(row.get("school_id")) != sid or as_int(row.get("year")) != year \
                or as_int(row.get("admission_province_id")) != pid \
                or row.get("province_source") != "name" \
                or (dataset == "special" and row.get("province_id") is not None):
            return False, "row identity", None
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, "row hash", None
        sources = item.get("sources") or []
        if not sources:
            return False, "no source", None
        for src in sources:
            which = src.get("which")
            pno = as_int(src.get("page"))
            idx = as_int(src.get("row_index"))
            if which not in ("national", "province") or pno is None or idx is None:
                return False, "source malformed", None
            base = pdir if which == "national" else pp
            shard = base / f"page-{pno:04d}.jsonl"
            if not shard.exists() or is_temp(shard):
                return False, "source page missing", None
            if src.get("file_sha256") != sha256_bytes(shard.read_bytes()):
                return False, "source page hash", None
            m, merr = read_json_retry(base / f"page-{pno:04d}.meta.json")
            expected_nf = int(sp.get("national_num_found") or 0) if which == "national" \
                else int(sp.get("province_num_found") or 0)
            if merr or not isinstance(m, dict) or as_int(m.get("num_found")) != expected_nf \
                    or int(src.get("num_found") or -1) != expected_nf:
                return False, "source numFound", None
            page_rows = [json.loads(x) for x in shard.read_text(
                encoding="utf-8").splitlines() if x.strip()]
            if idx < 0 or idx >= len(page_rows):
                return False, "source row range", None
            source_row = page_rows[idx]
            if row_dedup(source_row) != src.get("row_key"):
                return False, "source row key", None
            if _source_value(source_row) != _source_value(row):
                return False, "source row value", None
            if src.get("raw_sha256") and src["raw_sha256"] != sha256(_source_value(source_row)):
                return False, "source raw hash", None
    if len(seen) != len(rows):
        return False, "row keys not unique", None
    return True, "", rows_path


def extra_union_layout(pp, dataset, sid, year, pid, ep):
    """Validate the multi-size union layout while keeping old single-size
    evidence readable. Every row carries explicit page/row/hash evidence."""
    edir = pp / "extra"
    year_root = pp.parent.parent
    sizes = ep.get("sizes") or []
    if ep.get("status") != "complete" or not isinstance(sizes, list) or not sizes \
            or any(as_int(s) not in (5, 10, 17, 19) for s in sizes) \
            or ep.get("dataset") != dataset or as_int(ep.get("school_id")) != sid \
            or as_int(ep.get("year")) != year or as_int(ep.get("province_id")) != pid:
        return False, "union identity/sizes", None
    nf = as_int(ep.get("num_found"))
    if nf is None or nf <= 0:
        return False, "union numFound", None
    rows_path = edir / "rows.jsonl"
    ev_path = edir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, "union rows/evidence missing", None
    if ep.get("rows_sha256") != sha256_bytes(rows_path.read_bytes()) \
            or ep.get("evidence_sha256") != sha256_bytes(ev_path.read_bytes()):
        return False, "union rows/evidence hash", None
    rows = list(iter_jsonl(rows_path))
    evidence = list(iter_jsonl(ev_path))
    if len(rows) != nf or len(evidence) != nf \
            or int(ep.get("items") or 0) != nf or int(ep.get("unique") or 0) != nf:
        return False, "union count/unique", None
    ev_by_key = {}
    for item in evidence:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, "union evidence key", None
        ev_by_key[key] = item
    seen = set()
    final_values = {}
    used_pages = {}
    national_nf = None
    for row in rows:
        key = row_dedup(row)
        if key in seen or key not in ev_by_key:
            return False, "union row/evidence key", None
        seen.add(key)
        final_values[key] = _source_value(row)
        if as_int(row.get("school_id")) != sid or as_int(row.get("year")) != year \
                or as_int(row.get("admission_province_id")) != pid \
                or row.get("province_source") != "name" \
                or (dataset == "special" and row.get("province_id") is not None):
            return False, "union row identity", None
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, "union row hash", None
        sources = item.get("sources") or []
        if not sources:
            return False, "union source missing", None
        for src in sources:
            which = src.get("which")
            path = str(src.get("path") or "")
            if which not in ("national", "province", "extra") or not path:
                return False, "union source path", None
            target = (year_root / path).resolve()
            if not target.is_relative_to(year_root.resolve()) \
                    or not target.exists() or is_temp(target):
                return False, "union source missing", None
            page_rows = list(iter_jsonl(target))
            pg = as_int(src.get("page"))
            idx = as_int(src.get("row_index"))
            if pg is None or idx is None or idx < 0 or idx >= len(page_rows):
                return False, "union source page/index", None
            if src.get("file_sha256") != sha256_bytes(target.read_bytes()):
                return False, "union source page hash", None
            expected_nf = nf
            if which == "national":
                if national_nf is None:
                    nps, nperr = read_json_retry(year_root / "partition.json")
                    national_nf = as_int((nps or {}).get("num_found"))
                    if nperr or national_nf is None or national_nf <= 0:
                        return False, "union national numFound", None
                expected_nf = national_nf
            mpath = target.parent / f"page-{pg:04d}.meta.json"
            m, merr = read_json_retry(mpath)
            if merr or not isinstance(m, dict) \
                    or as_int(m.get("num_found")) != expected_nf:
                return False, "union source page meta numFound", None
            source_row = page_rows[idx]
            if row_dedup(source_row) != src.get("row_key"):
                return False, "union source row key", None
            if _source_value(source_row) != _source_value(row):
                return False, "union source row value", None
            if src.get("raw_sha256") != sha256(_source_value(source_row)):
                return False, "union source raw value", None
            if which == "extra":
                if as_int(src.get("size")) not in sizes:
                    return False, "union source size", None
                raw_path = str(src.get("raw_path") or "")
                if not raw_path:
                    return False, "union raw path", None
                raw_target = (year_root / raw_path).resolve()
                if not raw_target.is_relative_to(year_root.resolve()) \
                        or not raw_target.exists() or is_temp(raw_target):
                    return False, "union raw missing", None
                if src.get("raw_file_sha256") != sha256_bytes(raw_target.read_bytes()):
                    return False, "union raw hash", None
                rp, rerr = read_json_retry(raw_target)
                raw_data = ((rp or {}).get("body") or {}).get("data") or {}
                raw_items = raw_data.get("item") or []
                if rerr or as_int(raw_data.get("numFound")) != expected_nf:
                    return False, "union raw numFound", None
                if idx >= len(raw_items) \
                        or src.get("raw_sha256") != sha256(canon(raw_items[idx])):
                    return False, "union raw item", None
            if as_int(src.get("num_found")) != expected_nf:
                return False, "union source numFound", None
            used_pages[(which, target, pg)] = which
    for which, target, _pg in used_pages:
        for source_row in iter_jsonl(target):
            aid = as_int(source_row.get("admission_province_id"))
            if aid != pid:
                continue
            if row_dedup(source_row) not in seen:
                return False, "union omission", None
            if final_values.get(row_dedup(source_row)) != _source_value(source_row):
                return False, "union omission value", None
    return True, "", rows_path


def extra_province_layout(pp, dataset, sid, year, pid, ep=None):
    """Validate an independent size=10/5 province re-fetch.

    Extra evidence lives only under repair/province-<pid>/extra/. It never
    reads or rewrites the unstable national/province pages. Every source page,
    meta and raw response must still be present and hash-consistent.
    """
    edir = pp / "extra"
    if ep is None:
        ep, eerr = read_json_retry(edir / "partition.json")
        if eerr or not isinstance(ep, dict):
            return False, f"partition {eerr or 'invalid'}", None
    if "+" in str(ep.get("source") or ""):
        return extra_union_layout(pp, dataset, sid, year, pid, ep)
    if ep.get("status") != "complete" \
            or not str(ep.get("source") or "").startswith("province-extra-size"):
        return False, "source/status", None
    if (ep.get("dataset") != dataset or as_int(ep.get("school_id")) != sid
            or as_int(ep.get("year")) != year or as_int(ep.get("province_id")) != pid):
        return False, "identity", None
    size = as_int(ep.get("size"))
    if size not in (10, 5):
        return False, "size", None
    nf = as_int(ep.get("num_found"))
    if nf is None or nf <= 0:
        return False, "numFound", None
    rows_path = edir / "rows.jsonl"
    ev_path = edir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, "rows/evidence missing", None
    if (ep.get("rows_sha256") != sha256_bytes(rows_path.read_bytes())
            or ep.get("evidence_sha256") != sha256_bytes(ev_path.read_bytes())):
        return False, "rows/evidence hash", None
    rows = list(iter_jsonl(rows_path))
    evidence = list(iter_jsonl(ev_path))
    if len(rows) != int(ep.get("items") or 0) or len(rows) != nf \
            or len(evidence) != len(rows) or int(ep.get("unique") or 0) != len(rows):
        return False, "count/unique", None
    sdir = edir / f"size{size}"
    pages = (nf + size - 1) // size
    if int(ep.get("pages") or 0) != pages:
        return False, "page count", None
    raw_items_by_page = {}
    for pno in range(1, pages + 1):
        shard = sdir / f"page-{pno:04d}.jsonl"
        mp = sdir / f"page-{pno:04d}.meta.json"
        raw_path = sdir / "raw" / f"page-{pno:04d}.json"
        m, merr = read_json_retry(mp)
        if not shard.exists() or is_temp(shard) or merr or not isinstance(m, dict):
            return False, f"page {pno} missing", None
        raw = shard.read_bytes()
        page_rows = [json.loads(x) for x in raw.decode("utf-8").splitlines() if x.strip()]
        expected_len = min(size, nf - (pno - 1) * size)
        if len(page_rows) != expected_len:
            return False, f"page {pno} length", None
        if as_int(m.get("page")) != pno \
                or as_int(m.get("page_size")) != size or as_int(m.get("num_found")) != nf \
                or int(m.get("items", -1)) != len(page_rows) \
                or int(m.get("unique", -1)) != len({row_dedup(r) for r in page_rows}) \
                or as_int(m.get("repair_province_id")) != pid \
                or (m.get("sha256") and m["sha256"] != sha256_bytes(raw)):
            return False, f"page {pno} meta", None
        rp, rerr = read_json_retry(raw_path)
        if rerr or not isinstance(rp, dict) \
                or rp.get("code") != "0000" \
                or as_int(rp.get("page_size")) != size \
                or as_int(rp.get("local_province_id")) != pid \
                or f"page={pno}&" not in str(rp.get("url") or "") \
                or (rp.get("body") or {}).get("data", {}).get("numFound") != nf:
            return False, f"raw page {pno}", None
        raw_items = ((rp.get("body") or {}).get("data") or {}).get("item") or []
        if len(raw_items) != len(page_rows):
            return False, f"raw page {pno} item count", None
        raw_items_by_page[pno] = raw_items
    ev_by_key = {}
    for item in evidence:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, "evidence key", None
        ev_by_key[key] = item
    seen = set()
    for row in rows:
        key = row_dedup(row)
        if key in seen or key not in ev_by_key:
            return False, "row/evidence key", None
        seen.add(key)
        if as_int(row.get("school_id")) != sid or as_int(row.get("year")) != year \
                or as_int(row.get("admission_province_id")) != pid \
                or row.get("province_source") != "name" \
                or (dataset == "special" and row.get("province_id") is not None):
            return False, "row identity", None
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, "row hash", None
        sources = item.get("sources") or []
        if not sources:
            return False, "no source", None
        for src in sources:
            if src.get("which") != "extra" or as_int(src.get("size")) != size:
                return False, "source malformed", None
            pno = as_int(src.get("page"))
            idx = as_int(src.get("row_index"))
            if pno is None or idx is None or pno < 1 or pno > pages:
                return False, "source page", None
            shard = sdir / f"page-{pno:04d}.jsonl"
            if not shard.exists() or is_temp(shard):
                return False, "source page missing", None
            if src.get("file_sha256") != sha256_bytes(shard.read_bytes()):
                return False, "source page hash", None
            raw_path = sdir / "raw" / f"page-{pno:04d}.json"
            if not raw_path.exists() or is_temp(raw_path):
                return False, "source raw missing", None
            if src.get("raw_file_sha256") != sha256_bytes(raw_path.read_bytes()):
                return False, "source raw hash", None
            page_rows = [json.loads(x) for x in shard.read_text(
                encoding="utf-8").splitlines() if x.strip()]
            if idx < 0 or idx >= len(page_rows):
                return False, "source row range", None
            source_row = page_rows[idx]
            if row_dedup(source_row) != src.get("row_key"):
                return False, "source row key", None
            if _source_value(source_row) != _source_value(row):
                return False, "source row value", None
            raw_item = raw_items_by_page.get(pno) or []
            if idx >= len(raw_item) or sha256(canon(raw_item[idx])) != src.get("raw_sha256"):
                return False, "source raw item", None
            if as_int(src.get("num_found")) != nf:
                return False, "source numFound", None
    if len(seen) != len(rows):
        return False, "row keys not unique", None
    return True, "", rows_path


def repair_layout(pdir, dataset, sid, year, psum):
    """Read-only validation of a repaired national-unstable partition.

    Returns (ok, reason, rows_path, entries, secondary). A secondary repair is
    accepted only when its per-row evidence resolves to immutable national or
    province pages and every source row is value-identical. Normal province
    shards keep the original strict checks. No guessing or partial province set
    is allowed.
    """
    rdir = pdir / "repair"
    rmeta, err = read_json_retry(rdir / "repair.json")
    if err or not isinstance(rmeta, dict):
        return False, f"repair.json {err or 'invalid'}", None, [], False
    if rmeta.get("status") != "complete":
        return False, f"repair status {rmeta.get('status')}", None, [], False
    if (rmeta.get("dataset") != dataset or as_int(rmeta.get("school_id")) != sid
            or as_int(rmeta.get("year")) != year):
        return False, "repair identity mismatch", None, [], False
    national_nf = int(psum.get("num_found") or 0)
    if int(rmeta.get("original_num_found") or -1) != national_nf:
        return False, "repair original_num_found mismatch", None, [], False

    entries = []
    unique_sum = 0
    items_sum = 0
    all_keys = set()
    any_secondary = False
    for pid in PROVINCES:
        pp = rdir / f"province-{pid}"
        rows_path = None
        ps, perr = read_json_retry(pp / "partition.json")
        if perr or not isinstance(ps, dict):
            return False, f"repair province {pid} partition {perr or 'invalid'}", None, [], False
        sps, _sperr = read_json_retry(pp / "secondary" / "partition.json")
        eps, _eperr = read_json_retry(pp / "extra" / "partition.json")
        secondary_ok = isinstance(sps, dict) and sps.get("source") == "national+province-pages"
        extra_ok = isinstance(eps, dict) and str(
            eps.get("source") or "").startswith("province-extra-size")
        if ps.get("status") in ("complete", "empty"):
            pass
        elif secondary_ok:
            any_secondary = True
            ok, reason, sub_rows = secondary_province_layout(
                pdir, pp, dataset, sid, year, pid)
            if ok:
                rows_path = sub_rows
                ps = sps
            elif extra_ok:
                ok, reason, sub_rows = extra_province_layout(
                    pp, dataset, sid, year, pid, eps)
                if not ok:
                    return False, f"repair province {pid} extra: {reason}", None, [], False
                rows_path = sub_rows
                ps = eps
            else:
                return False, f"repair province {pid} secondary: {reason}", None, [], False
        elif extra_ok:
            any_secondary = True
            ok, reason, sub_rows = extra_province_layout(
                pp, dataset, sid, year, pid, eps)
            if not ok:
                return False, f"repair province {pid} extra: {reason}", None, [], False
            rows_path = sub_rows
            ps = eps
        else:
            return False, f"repair province {pid} {ps.get('status')}", None, [], False
        if ps.get("status") not in ("complete", "empty"):
            return False, f"repair province {pid} derived status", None, [], False
        if rows_path is None:
            if (ps.get("dataset") != dataset or as_int(ps.get("school_id")) != sid
                    or as_int(ps.get("year")) != year):
                return False, f"repair province {pid} identity", None, [], False
            rp = pp / "rows.jsonl"
            if not rp.exists() or is_temp(rp):
                return False, f"repair province {pid} rows missing", None, [], False
            metas, _shards = page_files(pp)
            if not metas:
                return False, f"repair province {pid} no pages", None, [], False
            pnos = [page_num(mp) for mp in metas]
            if any(p is None for p in pnos) or sorted(pnos) != list(range(1, max(pnos) + 1)):
                return False, f"repair province {pid} page gap", None, [], False
            for mp in metas:
                m, merr = read_json_retry(mp)
                if merr or not isinstance(m, dict):
                    return False, f"repair province {pid} meta {merr or 'invalid'}", None, [], False
                if (as_int(m.get("repair_province_id")) != pid
                        or m.get("dataset") != dataset
                        or as_int(m.get("school_id")) != sid
                        or as_int(m.get("year")) != year
                        or as_int(m.get("num_found")) != as_int(ps.get("num_found"))):
                    return False, f"repair province {pid} page identity", None, [], False
                shard = pp / f"page-{page_num(mp):04d}.jsonl" if page_num(mp) is not None else None
                if shard is None or not shard.exists() or is_temp(shard):
                    return False, f"repair province {pid} shard missing", None, [], False
                raw = shard.read_bytes()
                lines = [json.loads(x) for x in raw.decode("utf-8").splitlines() if x.strip()]
                keys = [row_dedup(x) for x in lines]
                if int(m.get("items", -1)) != len(lines) \
                        or int(m.get("unique", -1)) != len(set(keys)) \
                        or (m.get("sha256") and m["sha256"] != sha256_bytes(raw)) \
                        or (m.get("keys") and set(m["keys"]) != set(keys)):
                    return False, f"repair province {pid} shard/meta mismatch", None, [], False
                entries.append((pid, mp, shard))
            rows_path = rp
        prov_seen = set()
        prov_count = 0
        for row in iter_jsonl(rows_path):
            prov_count += 1
            if as_int(row.get("school_id")) != sid or as_int(row.get("year")) != year:
                return False, f"repair province {pid} row identity", None, [], False
            if as_int(row.get("admission_province_id")) != pid:
                return False, f"repair province {pid} admission province", None, [], False
            key = row_dedup(row)
            prov_seen.add(key)
            all_keys.add(key)
        if prov_count != int(ps.get("items") or 0) or len(prov_seen) != int(ps.get("unique") or 0):
            return False, f"repair province {pid} rows count", None, [], False
        unique_sum += int(ps.get("unique") or 0)
        items_sum += int(ps.get("items") or 0)
    if int(rmeta.get("province_count") or -1) != len(PROVINCES):
        return False, "repair province_count mismatch", None, [], False
    if len(all_keys) != national_nf:
        return False, f"repair union unique {len(all_keys)} != national {national_nf}", None, [], False
    if unique_sum != national_nf:
        return False, f"repair unique sum {unique_sum} != national {national_nf}", None, [], False
    if int(rmeta.get("unique") or -1) != national_nf:
        return False, "repair.json unique mismatch", None, [], False
    if int(rmeta.get("items") or -1) != items_sum:
        return False, "repair.json items mismatch", None, [], False
    return True, "", rdir / "rows.jsonl", ([] if any_secondary else entries), any_secondary


def add_issue(bucket, item, limit):
    if len(bucket) < limit:
        bucket.append(item)


def cache_items(root, dataset, school_id, year):
    """Index raw cache items by special id and full-row hash. Never opens *.tmp."""
    d = root / "cache" / dataset / f"school-{school_id}" / f"year-{year}"
    by_id, by_row, files, bad = {}, {}, 0, 0
    if not d.exists():
        return by_id, by_row, 0, 0
    for p in sorted(d.glob("page-*.json")):
        if is_temp(p):
            continue
        obj, err = read_json_retry(p, retries=2, delay=0.05)
        if err or not isinstance(obj, dict):
            bad += 1
            continue
        body = obj.get("body") or {}
        data = body.get("data") or {}
        items = data.get("item") or []
        if not isinstance(items, list):
            bad += 1
            continue
        files += 1
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("id") not in (None, ""):
                by_id[str(item["id"])] = item
            by_row[sha256(canon(item))] = item
    return by_id, by_row, files, bad


def cache_lookup(row, by_id, by_row):
    dataset = row.get("dataset")
    rid = str(row.get("source_record_id") or "")
    if dataset == "special" and rid.startswith("id:"):
        return by_id.get(rid[3:])
    if rid.startswith("row:"):
        return by_row.get(rid[4:])
    raw = row.get("raw")
    if isinstance(raw, dict):
        if raw.get("id") not in (None, ""):
            return by_id.get(str(raw["id"]))
        return by_row.get(sha256(canon(raw)))
    return None


def check_row_fields(row, dataset, sid, year):
    errors = []
    if as_int(row.get("school_id")) != sid:
        errors.append("school_id")
    if as_int(row.get("year")) != year:
        errors.append("year")
    if row.get("dataset") != dataset:
        errors.append("dataset")
    expected_type = "institution_province" if dataset == "province" else "major_special"
    if row.get("record_type") != expected_type:
        errors.append("record_type")
    pid = row.get("province_id")
    aid = row.get("admission_province_id")
    if dataset == "province":
        if not school_location_ok(pid, row.get("school_province")):
            errors.append("province_id")
        if row.get("major_name") not in (None, ""):
            errors.append("province_has_major")
        if row.get("major_spe_id") not in (None, ""):
            errors.append("province_has_spe_id")
        if row.get("major_special_id") not in (None, ""):
            errors.append("province_has_special_id")
    else:
        if pid is not None:
            errors.append("special_has_province_id")
        if not row.get("major_name"):
            errors.append("special_missing_major_name")
        if row.get("major_spe_id") in (None, ""):
            errors.append("special_missing_spe_id")
        if row.get("major_special_id") in (None, ""):
            errors.append("special_missing_special_id")
    if aid not in PROVINCES and row.get("province_source") != "missing":
        errors.append("admission_province_id")
    if row.get("province_source") not in ("name", "missing"):
        errors.append("province_source")
    if row.get("line_type") not in ("院校录取线", "专业录取线"):
        errors.append("line_type")
    if row.get("group_status") not in ("present", "absent"):
        errors.append("group_status")
    if row.get("special_group") and row.get("special_group") == row.get("major_name"):
        errors.append("group_as_major")
    for field in ("score_min", "rank_min", "plan_count", "diff"):
        if row.get(field + "_status") not in STATUSES:
            errors.append(field + "_status")
    if not row.get("dedup_key"):
        errors.append("dedup_key")
    if not row.get("business_key"):
        errors.append("business_key")
    return errors


def read_status_events(path):
    """Read-only status v1 validation; tolerate atomic replace races."""
    out = {"path": str(path), "present": False, "events": 0,
           "unique_ids": 0, "duplicates": 0, "bad_lines": 0,
           "schema_errors": 0, "failed_tasks": 0, "ok_tasks": 0,
           "last_task_ok": None, "samples": []}
    if not path.exists():
        return out
    lines = None
    last = None
    for _ in range(5):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            break
        except PermissionError as e:
            last = str(e)
            time.sleep(0.15)
        except OSError as e:
            last = str(e)
            time.sleep(0.15)
    if lines is None:
        out["error"] = last
        return out
    out["present"] = True
    seen = set()
    allowed = {
        "heartbeat": {"v", "module", "id", "at", "kind", "active", "backlog"},
        "task": {"v", "module", "id", "at", "kind", "ok"},
        "output": {"v", "module", "id", "at", "kind", "action", "count"},
    }
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            out["bad_lines"] += 1
            continue
        out["events"] += 1
        kind = e.get("kind") if isinstance(e, dict) else None
        ok = True
        if not isinstance(e, dict) or e.get("v") != 1 or e.get("module") != "gaokao":
            ok = False
        if kind not in allowed:
            ok = False
        elif set(e) != allowed[kind]:
            ok = False
        if not isinstance(e.get("at"), int) or not isinstance(e.get("id"), str) or not e.get("id"):
            ok = False
        if kind == "heartbeat" and (not isinstance(e.get("active"), int)
                                    or not isinstance(e.get("backlog"), int)):
            ok = False
        if kind == "output" and (not isinstance(e.get("action"), str)
                                 or not isinstance(e.get("count"), int)):
            ok = False
        if kind == "task":
            if not isinstance(e.get("ok"), bool):
                ok = False
            elif e["ok"]:
                out["ok_tasks"] += 1
            else:
                out["failed_tasks"] += 1
            out["last_task_ok"] = bool(e.get("ok"))
        if e.get("id") in seen:
            out["duplicates"] += 1
        else:
            seen.add(e.get("id"))
        if not ok:
            out["schema_errors"] += 1
            if len(out["samples"]) < 10:
                out["samples"].append(e)
    out["unique_ids"] = len(seen)
    return out


def manifest_plan(manifest, fallback_years, fallback_datasets):
    """Return the manifest's planned school/year/dataset combination count.

    Only an explicit positive school_count plus years/datasets can define a
    full-batch plan. A synthetic fixture without manifest has no plan and is
    handled by the legacy observed-partition rule.
    """
    if not isinstance(manifest, dict):
        return None
    count = as_int(manifest.get("school_count"))
    if count is None or count <= 0:
        return None
    raw_years = manifest.get("years")
    if isinstance(raw_years, str):
        raw_years = raw_years.split(",")
    if isinstance(raw_years, (list, tuple)):
        years = sorted({int(y) for y in (as_int(x) for x in raw_years) if y is not None})
    else:
        years = sorted(set(fallback_years or []))
    raw_datasets = manifest.get("datasets")
    if isinstance(raw_datasets, str):
        datasets = ["province", "special"] if raw_datasets == "both" else [raw_datasets]
    elif isinstance(raw_datasets, (list, tuple)):
        datasets = [str(x) for x in raw_datasets]
    else:
        datasets = list(fallback_datasets or [])
    datasets = [x for x in datasets if x in ("province", "special")]
    if not years or not datasets:
        return None
    return {"source": "manifest", "school_count": count, "years": years,
            "datasets": datasets, "total": count * len(years) * len(datasets)}


def verify(root, batch, years, max_issues, max_cache_samples, do_cache):
    batch_dir = root / "batches" / batch
    report = {
        "version": 1,
        "generated_at_utc": utc_now(),
        "root": str(root),
        "batch": batch,
        "batch_present": batch_dir.is_dir(),
        "mode": "read-only",
        "years": years,
        "partitions": {"seen": 0, "complete": 0, "empty": 0, "repaired": 0,
                       "skipped_in_progress": 0, "unreadable": 0,
                       "incomplete_on_disk": 0, "hard_error": 0},
        "plan": {"source": None, "school_count": None, "years": [],
                 "datasets": [], "total": None},
        "pending": {"planned_total": None, "accepted_total": 0,
                    "missing_total": None, "extra_total": 0,
                    "by_year_dataset": {},
                    "incomplete_partitions": 0, "skipped_in_progress": 0},
        "pages": {"checked": 0, "meta_missing": 0, "shard_missing": 0,
                  "gap_pages": 0, "num_found_changed": 0,
                  "length_mismatch": 0, "unique_mismatch": 0,
                  "sha_mismatch": 0, "bad": []},
        "rows": {"total": 0, "by_dataset": {}, "duplicate_keys": 0,
                 "field_errors": 0, "field_error_samples": [],
                 "special_year_missing": 0, "province_unknown": 0},
        "partition_issues": [],
        "idempotence": {"partitions_checked": 0, "byte_equal": 0,
                        "mismatches": []},
        "cache_spot_check": {"enabled": bool(do_cache), "samples": 0,
                             "matched": 0, "missing": 0, "mismatches": [],
                             "cache_files": 0, "cache_bad": 0},
        "coverage": {"by_year_dataset": {}, "observed_schools": {},
                     "observed_provinces": {}},
        "gaps": {"incomplete_partitions": 0, "missing_pages": 0,
                 "missing_schools_by_year_dataset": {},
                 "planned_missing_schools_by_year_dataset": {},
                 "missing_partitions": []},
        "baseline": None,
        "legacy": None,
        "entities_sidecar": None,
        "warnings": [],
        "ok": True,
    }
    issues = report["partition_issues"]
    page_bad = report["pages"]["bad"]
    row_bad = report["rows"]["field_error_samples"]
    idem_bad = report["idempotence"]["mismatches"]
    cache_bad = report["cache_spot_check"]["mismatches"]

    manifest, manifest_err = read_json_retry(batch_dir / "manifest.json")
    if manifest_err:
        report["warnings"].append(f"manifest unreadable: {manifest_err}")
        manifest = {}
    summary, summary_err = read_json_retry(batch_dir / "summary.json")
    if summary_err:
        report["warnings"].append(f"summary unreadable: {summary_err}")
        summary = {}
    report["manifest"] = {
        "school_count": manifest.get("school_count"),
        "years": manifest.get("years"),
        "datasets": manifest.get("datasets"),
        "started_at_utc": manifest.get("started_at_utc"),
        "school_csv_sha256": manifest.get("school_csv_sha256"),
    }
    report["summary"] = {"present": bool(summary),
                         "error": bool(summary_err and summary_err != "missing"),
                         "status": summary.get("status"),
                         "parts_done": summary.get("parts_done"),
                         "parts_total": summary.get("parts_total"),
                         "counts": summary.get("counts")}
    report["status_events"] = read_status_events(root / "reports" / "status-events.jsonl")

    datasets = ["province", "special"]
    full_counts = {}
    full_schools = {}
    full_provinces = {}
    full_rows = {}
    observed_partitions = {}
    # reservoir samples for raw-cache reconciliation
    rng = random.Random(20261218)
    samples = {"province": [], "special": []}

    for dataset in datasets:
        for year in years:
            cov = report["coverage"]["by_year_dataset"].setdefault(
                f"{dataset}:{year}", {"rows": 0, "schools": 0, "provinces": 0,
                                      "complete": 0, "empty": 0, "repaired": 0})
            full_schools[(dataset, year)] = set()
            full_provinces[(dataset, year)] = set()
            full_rows[(dataset, year)] = 0
            for pdir in sorted((batch_dir / "parts" / dataset).glob("school-*/year-*")):
                sid, pyear = partition_ids(pdir)
                if sid is None or pyear != year:
                    continue
                report["partitions"]["seen"] += 1
                psum, perr = read_json_retry(pdir / "partition.json")
                if perr or not isinstance(psum, dict):
                    report["partitions"]["skipped_in_progress"] += 1
                    if perr and perr != "missing":
                        report["partitions"]["unreadable"] += 1
                        add_issue(issues, {"partition": str(pdir), "error": perr}, max_issues)
                    continue
                status = psum.get("status")
                repair_entries = None
                secondary = False
                rmeta = None
                if status == "unstable":
                    ok, reason, rows_path, repair_entries, secondary = repair_layout(
                        pdir, dataset, sid, year, psum)
                    if not ok:
                        report["partitions"]["skipped_in_progress"] += 1
                        report["partitions"]["hard_error"] += 1
                        report["gaps"]["incomplete_partitions"] += 1
                        add_issue(issues, {"partition": str(pdir), "status": status,
                                           "repair": reason}, max_issues)
                        continue
                    rmeta, rerr = read_json_retry(pdir / "repair" / "repair.json")
                    if rerr or not isinstance(rmeta, dict):
                        report["partitions"]["skipped_in_progress"] += 1
                        report["partitions"]["hard_error"] += 1
                        report["gaps"]["incomplete_partitions"] += 1
                        add_issue(issues, {"partition": str(pdir), "repair": rerr}, max_issues)
                        continue
                    status = "repaired"
                elif status not in ("complete", "empty"):
                    report["partitions"]["skipped_in_progress"] += 1
                    if status in ("blocked", "failed", "error", "partial"):
                        report["partitions"]["hard_error"] += 1
                    report["gaps"]["incomplete_partitions"] += 1
                    add_issue(issues, {"partition": str(pdir), "status": status}, max_issues)
                    continue
                else:
                    rows_path = pdir / "rows.jsonl"
                if is_temp(rows_path) or not rows_path.exists():
                    report["partitions"]["incomplete_on_disk"] += 1
                    report["gaps"]["incomplete_partitions"] += 1
                    add_issue(issues, {"partition": str(pdir), "error": "rows.jsonl missing"}, max_issues)
                    continue

                report["partitions"][status] += 1
                cov[status] = cov.get(status, 0) + 1
                observed_partitions[(dataset, sid, year)] = status
                full_schools[(dataset, year)].add(sid)

                effective = rmeta if status == "repaired" else psum
                repair_groups = {}
                if status == "repaired" and not secondary:
                    for pid in PROVINCES:
                        ps, pserr = read_json_retry(
                            pdir / "repair" / f"province-{pid}" / "partition.json")
                        if pserr or not isinstance(ps, dict):
                            add_issue(issues, {"partition": str(pdir),
                                               "repair_province": pid,
                                               "error": pserr or "bad partition"}, max_issues)
                            continue
                        repair_groups[pid] = {"ps": ps, "items": 0,
                                              "keys": set(), "nums": set()}
                if secondary:
                    secondary_rows = list(iter_jsonl(rows_path))
                    page_entries = []
                    page_rows_total = len(secondary_rows)
                    page_keys = {row_dedup(r) for r in secondary_rows}
                elif repair_entries is None:
                    metas, _shards = page_files(pdir)
                    page_entries = []
                    for mp in metas:
                        pno = page_num(mp)
                        if pno is not None:
                            page_entries.append((pno, mp, pdir / f"page-{pno:04d}.jsonl"))
                else:
                    page_entries = repair_entries
                meta_nums = []
                if not secondary:
                    page_rows_total = 0
                    page_keys = set()
                page_meta_by_num = {}
                for pkey, mp, shard in page_entries:
                    m, merr = read_json_retry(mp)
                    if merr or not isinstance(m, dict):
                        report["pages"]["meta_missing"] += 1
                        add_issue(issues, {"page": str(mp), "error": merr or "bad meta"}, max_issues)
                        continue
                    page_meta_by_num[pkey] = m
                    if m.get("dataset") != dataset or as_int(m.get("school_id")) != sid or as_int(m.get("year")) != year:
                        add_issue(page_bad, {"page": str(mp), "error": "partition identity"}, max_issues)
                        continue
                    if not shard.exists() or is_temp(shard):
                        report["pages"]["shard_missing"] += 1
                        add_issue(issues, {"page": str(mp), "error": "shard missing"}, max_issues)
                        continue
                    raw = shard.read_bytes()
                    actual_sha = sha256_bytes(raw)
                    lines = [json.loads(x) for x in raw.decode("utf-8").splitlines() if x.strip()]
                    keys = [row_dedup(x) for x in lines]
                    actual_unique = len(set(keys))
                    report["pages"]["checked"] += 1
                    page_rows_total += len(lines)
                    page_keys.update(keys)
                    nf = m.get("num_found")
                    if nf is not None:
                        meta_nums.append(int(nf))
                    if status == "repaired":
                        pid = as_int(m.get("repair_province_id"))
                        g = repair_groups.get(pid)
                        if g is not None:
                            g["items"] += len(lines)
                            g["keys"].update(keys)
                            g["nums"].add(int(nf) if nf is not None else -1)
                    if int(m.get("items", -1)) != len(lines):
                        report["pages"]["length_mismatch"] += 1
                        add_issue(page_bad, {"page": str(mp), "meta": m.get("items"), "actual": len(lines)}, max_issues)
                    if int(m.get("unique", -1)) != actual_unique:
                        report["pages"]["unique_mismatch"] += 1
                        add_issue(page_bad, {"page": str(mp), "meta": m.get("unique"), "actual": actual_unique}, max_issues)
                    if m.get("sha256") and m["sha256"] != actual_sha:
                        report["pages"]["sha_mismatch"] += 1
                        add_issue(page_bad, {"page": str(mp), "error": "sha256"}, max_issues)
                    if m.get("keys") and set(m["keys"]) != set(keys):
                        report["pages"]["unique_mismatch"] += 1
                        add_issue(page_bad, {"page": str(mp), "error": "meta keys differ"}, max_issues)

                if status != "repaired":
                    nums = sorted(page_meta_by_num)
                    if nums:
                        expected = list(range(1, max(nums) + 1))
                        if nums != expected:
                            missing = [x for x in expected if x not in page_meta_by_num]
                            report["pages"]["gap_pages"] += len(missing)
                            report["gaps"]["missing_pages"] += len(missing)
                            add_issue(issues, {"partition": str(pdir), "missing_pages": missing[:20]}, max_issues)
                    if meta_nums and len(set(meta_nums)) != 1:
                        report["pages"]["num_found_changed"] += 1
                        add_issue(issues, {"partition": str(pdir), "num_found": sorted(set(meta_nums))}, max_issues)
                    nf = meta_nums[0] if meta_nums else int(effective.get("num_found") or 0)
                else:
                    # Each province has its own numFound. Never compare page
                    # numFound across provinces; compare only the national
                    # original total after all province shards are summed.
                    for pid, g in repair_groups.items():
                        ps = g["ps"]
                        if (g["items"] != int(ps.get("items") or 0)
                                or len(g["keys"]) != int(ps.get("unique") or 0)
                                or g["nums"] != {int(ps.get("num_found") or 0)}):
                            report["pages"]["num_found_changed"] += 1
                            add_issue(issues, {
                                "partition": str(pdir),
                                "repair_province": pid,
                                "expected": {"items": ps.get("items"),
                                             "unique": ps.get("unique"),
                                             "num_found": ps.get("num_found")},
                                "actual": {"items": g["items"],
                                           "unique": len(g["keys"]),
                                           "num_found": sorted(g["nums"])},
                            }, max_issues)
                    nf = int(psum.get("num_found") or 0)
                if len(page_keys) != nf:
                    report["pages"]["unique_mismatch"] += 1
                    add_issue(issues, {"partition": str(pdir), "num_found": nf,
                                       "unique": len(page_keys)}, max_issues)
                if page_rows_total != nf:
                    report["pages"]["length_mismatch"] += 1
                    add_issue(issues, {"partition": str(pdir), "num_found": nf,
                                       "items": page_rows_total}, max_issues)

                # rows.jsonl: duplicate keys and field/classification checks
                seen = set()
                row_count = 0
                for row in iter_jsonl(rows_path):
                    row_count += 1
                    report["rows"]["total"] += 1
                    report["rows"]["by_dataset"][dataset] = report["rows"]["by_dataset"].get(dataset, 0) + 1
                    full_rows[(dataset, year)] += 1
                    k = row_dedup(row)
                    if k in seen:
                        report["rows"]["duplicate_keys"] += 1
                    seen.add(k)
                    errs = check_row_fields(row, dataset, sid, year)
                    if errs:
                        report["rows"]["field_errors"] += 1
                        add_issue(row_bad, {"row": k, "errors": errs}, max_issues)
                    if dataset == "special" and row.get("year") is None:
                        report["rows"]["special_year_missing"] += 1
                    aid = row.get("admission_province_id")
                    if aid not in PROVINCES:
                        report["rows"]["province_unknown"] += 1
                        pid = None
                    else:
                        pid = int(aid)
                        full_provinces[(dataset, year)].add(pid)
                    key = (dataset, sid, year, pid)
                    full_counts[key] = full_counts.get(key, 0) + 1
                    cov["rows"] += 1
                    # reservoir sample for cache reconciliation
                    selected = samples[dataset]
                    if len(selected) < max_cache_samples:
                        selected.append(row)
                    else:
                        j = rng.randint(0, report["rows"]["total"] - 1)
                        if j < max_cache_samples:
                            selected[j] = row

                # idempotence: rows.jsonl must be the exact canonical
                # concatenation. Secondary repairs are merged rows, not page
                # concatenation; their evidence is checked above.
                if secondary:
                    parts = []
                    for pid in PROVINCES:
                        pp = pdir / "repair" / f"province-{pid}"
                        ps, _perr = read_json_retry(pp / "partition.json")
                        sps, _sperr = read_json_retry(pp / "secondary" / "partition.json")
                        eps, _eperr = read_json_retry(pp / "extra" / "partition.json")
                        if isinstance(sps, dict) and sps.get("source") == "national+province-pages":
                            rp = pp / "secondary" / "rows.jsonl"
                        elif isinstance(eps, dict) and str(
                                eps.get("source") or "").startswith("province-extra-size"):
                            rp = pp / "extra" / "rows.jsonl"
                        else:
                            rp = pp / "rows.jsonl"
                        if rp.exists():
                            parts.append(rp.read_bytes())
                    page_concat = b"".join(parts)
                else:
                    page_concat = b"".join(
                        shard.read_bytes()
                        for _pkey, _mp, shard in page_entries
                        if shard.exists() and not is_temp(shard)
                    )
                rows_bytes = rows_path.read_bytes()
                report["idempotence"]["partitions_checked"] += 1
                if page_concat == rows_bytes:
                    report["idempotence"]["byte_equal"] += 1
                else:
                    add_issue(idem_bad, {"partition": str(pdir), "error": "rows.jsonl != canonical concat"}, max_issues)

                if row_count != int(effective.get("items", -1)):
                    add_issue(issues, {"partition": str(pdir), "rows": row_count,
                                       "partition_items": effective.get("items")}, max_issues)
                if len(seen) != int(effective.get("unique", -1)):
                    add_issue(issues, {"partition": str(pdir), "unique": len(seen),
                                       "partition_unique": effective.get("unique")}, max_issues)
                if len(seen) != nf:
                    add_issue(issues, {"partition": str(pdir), "unique": len(seen),
                                       "num_found": nf}, max_issues)

            cov["schools"] = len(full_schools[(dataset, year)])
            cov["provinces"] = len(full_provinces[(dataset, year)])
            report["coverage"]["observed_schools"][f"{dataset}:{year}"] = cov["schools"]
            report["coverage"]["observed_provinces"][f"{dataset}:{year}"] = cov["provinces"]

    # cache raw-value spot checks (only completed partitions, only cached pages)
    if do_cache:
        per_dataset = max(1, max_cache_samples // len(datasets))
        cache_index = {}
        for dataset in datasets:
            for row in samples[dataset][:per_dataset]:
                sid, year = as_int(row.get("school_id")), as_int(row.get("year"))
                if sid is None or year is None:
                    report["cache_spot_check"]["missing"] += 1
                    continue
                ck = (dataset, sid, year)
                if ck not in cache_index:
                    by_id, by_row, files, bad = cache_items(root, dataset, sid, year)
                    cache_index[ck] = (by_id, by_row)
                    report["cache_spot_check"]["cache_files"] += files
                    report["cache_spot_check"]["cache_bad"] += bad
                by_id, by_row = cache_index[ck]
                raw = cache_lookup(row, by_id, by_row)
                report["cache_spot_check"]["samples"] += 1
                if not raw:
                    report["cache_spot_check"]["missing"] += 1
                    add_issue(cache_bad, {"row": row_dedup(row), "error": "raw cache missing"}, max_issues)
                    continue
                checks = {
                    "score_min": (row.get("score_min"), norm_num(raw.get("min"))[0]),
                    "rank_min": (row.get("rank_min"), norm_num(raw.get("min_section"))[0]),
                    "batch_name": (row.get("batch_name"), raw.get("local_batch_name")),
                    "major_name": (row.get("major_name"), raw.get("spname") or raw.get("sp_name")),
                    "year": (row.get("year"), raw.get("year")),
                    "admission_province_id": (row.get("admission_province_id"),
                                              province_id_from_name(raw.get("local_province_name"))),
                }
                if dataset == "special":
                    rg = raw.get("special_group")
                    checks["special_group"] = (
                        row.get("special_group"),
                        str(rg) if rg not in (None, "", 0, "0") else None,
                    )
                bad_fields = [k for k, (a, b) in checks.items() if str(a) != str(b)]
                if bad_fields:
                    add_issue(cache_bad, {"row": row_dedup(row), "fields": bad_fields,
                                          "normalized": {k: checks[k][0] for k in bad_fields},
                                          "raw": {k: checks[k][1] for k in bad_fields}}, max_issues)
                else:
                    report["cache_spot_check"]["matched"] += 1

    plan = manifest_plan(manifest, years, datasets)
    accepted_total = sum(int(report["partitions"].get(k, 0))
                         for k in ("complete", "empty", "repaired"))
    missing_by = {}
    extra_total = 0
    if plan:
        planned_seen = 0
        for dataset in plan["datasets"]:
            for year in plan["years"]:
                observed = len(full_schools.get((dataset, year), set()))
                planned_seen += observed
                missing = max(0, plan["school_count"] - observed)
                extra = max(0, observed - plan["school_count"])
                if missing:
                    missing_by[f"{dataset}:{year}"] = missing
                    report["gaps"]["planned_missing_schools_by_year_dataset"][
                        f"{dataset}:{year}"] = missing
                extra_total += extra
        extra_total += max(0, accepted_total - planned_seen)
        missing_total = sum(missing_by.values())
        all_plan_landed = (missing_total == 0 and extra_total == 0
                           and accepted_total == plan["total"]
                           and not report["partitions"]["skipped_in_progress"]
                           and not report["gaps"]["incomplete_partitions"])
    else:
        # Synthetic fixtures may have no manifest. A summary parts_total is a
        # weaker fallback but still prevents a small sample from looking full.
        stotal = as_int(summary.get("parts_total")) if isinstance(summary, dict) else None
        if stotal is not None and stotal > 0:
            plan = {"source": "summary", "school_count": None, "years": [],
                    "datasets": [], "total": stotal}
            missing_total = max(0, stotal - accepted_total)
            all_plan_landed = (missing_total == 0 and accepted_total == stotal
                               and not report["partitions"]["skipped_in_progress"]
                               and not report["gaps"]["incomplete_partitions"])
        else:
            missing_total = None
            all_plan_landed = None
    report["plan"] = plan or {"source": None, "school_count": None, "years": [],
                              "datasets": [], "total": None}
    report["pending"] = {
        "planned_total": plan["total"] if plan else None,
        "accepted_total": accepted_total,
        "missing_total": missing_total,
        "extra_total": extra_total,
        "by_year_dataset": missing_by,
        "incomplete_partitions": report["gaps"]["incomplete_partitions"],
        "skipped_in_progress": report["partitions"]["skipped_in_progress"],
    }
    report["all_plan_landed"] = all_plan_landed

    return report, full_counts, full_schools, full_provinces, observed_partitions, manifest


def norm_num(v):
    if v is None:
        return None, "blank"
    if isinstance(v, bool):
        return None, "text"
    if isinstance(v, (int, float)):
        return int(v) if float(v).is_integer() else v, "zero" if v == 0 else "numeric"
    s = str(v).strip()
    if s == "":
        return None, "blank"
    if s in {"-", "--", "—", "/", "N/A", "暂无", "null"}:
        return None, "not-applicable"
    if "及以上" in s or s.endswith("以上"):
        return None, "suppressed"
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        n = float(s)
        return int(n) if n.is_integer() else n, "zero" if n == 0 else "numeric"
    if re.match(r"^\d+(?:\.\d+)?\s*[-~至]\s*\d+(?:\.\d+)?$", s):
        return None, "range"
    return None, "text"


def admission_province(item):
    if not isinstance(item, dict):
        return None
    direct = as_int(item.get("admission_province_id"))
    if direct in PROVINCES:
        return direct
    return province_id_from_name(item.get("local_province_name") or item.get("admission_province"))


def emit_entity(f, entity_id, sid, title, source, data_version, pcount, scount):
    f.write(json.dumps({
        "entity_id": entity_id, "school_id": sid, "title": title,
        "source": source, "data_version": data_version,
        "school_province_score_count": pcount,
        "school_special_score_count": scount,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")


def load_baseline(path, entity_file, max_issues):
    stats = {"source": "baseline", "records": 0, "schools": 0,
             "invalid_lines": 0, "invalid_arrays": 0,
             "year_missing": {"province": 0, "special": 0},
             "province_unknown": 0, "by_year": {}}
    counts = {}
    schools = {"province": {}, "special": {}}
    if not path:
        return stats, counts, schools
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                stats["invalid_lines"] += 1
                continue
            if not isinstance(obj, dict):
                stats["invalid_lines"] += 1
                continue
            sid = as_int(obj.get("school_id") or obj.get("id"))
            if sid is None:
                stats["invalid_lines"] += 1
                continue
            title = obj.get("title") or obj.get("name")
            stats["schools"] += 1
            pcount = scount = 0
            for dataset, key in (("province", "school_province_score"),
                                 ("special", "school_special_score")):
                arr = obj.get(key)
                if arr is None:
                    continue
                if isinstance(arr, dict):
                    arr = list(arr.values())
                if not isinstance(arr, list):
                    stats["invalid_arrays"] += 1
                    continue
                for item in arr:
                    if not isinstance(item, dict):
                        stats["invalid_arrays"] += 1
                        continue
                    if dataset == "province":
                        pcount += 1
                    else:
                        scount += 1
                    stats["records"] += 1
                    year = as_int(item.get("year"))
                    if year is None:
                        stats["year_missing"][dataset] += 1
                    prov = admission_province(item)
                    if prov is None:
                        # The live --baseline-jsonl is the old flat
                        # ranking_dev_v1.gaokao_cn_entities table, not the
                        # current API shape. Old school rows carry admission
                        # province in province_id; old special rows carry it
                        # in province. Only numeric province codes are
                        # accepted, and missing year is still never inferred.
                        fallback_key = "province_id" if dataset == "province" else "province"
                        old_code = as_int(item.get(fallback_key))
                        if old_code in PROVINCES:
                            prov = old_code
                    if prov is None:
                        stats["province_unknown"] += 1
                    key4 = (dataset, sid, year, prov)
                    counts[key4] = counts.get(key4, 0) + 1
                    if year is not None:
                        schools[dataset].setdefault(year, set()).add(sid)
                        stats["by_year"][f"{dataset}:{year}"] = stats["by_year"].get(f"{dataset}:{year}", 0) + 1
            if entity_file:
                emit_entity(entity_file, obj.get("entity_id") or sid, sid, title,
                            "baseline", None, pcount, scount)
    return stats, counts, schools


def legacy_leaves(node, ctx, depth=0, max_depth=10):
    if depth > max_depth:
        return
    if isinstance(node, dict):
        if node and (set(node) & SCORE_KEYS) and (
                "min" in node or "spname" in node or "local_batch_name" in node or "special_group" in node):
            yield node, ctx
            return
        for k, v in node.items():
            yield from legacy_leaves(v, ctx + [str(k)], depth + 1)
    elif isinstance(node, list):
        for v in node:
            yield from legacy_leaves(v, ctx, depth + 1)


def context_year(ctx, item):
    y = as_int(item.get("year"))
    if y is not None:
        return y
    for token in reversed(ctx):
        m = re.fullmatch(r"(\d{4})", str(token))
        if m and 2000 <= int(m.group(1)) <= 2100:
            return int(m.group(1))
    return None


def context_province(ctx, item):
    p = admission_province(item)
    if p:
        return p
    for token in reversed(ctx):
        token = str(token)
        if token.isdigit():
            v = int(token)
            if v in PROVINCES:
                return v
        v = province_id_from_name(token)
        if v:
            return v
    return None


def legacy_province(item, ctx):
    """Resolve admission province only for legacy entity JSONL.

    Old school rows use province_id and old special rows use province as the
    admission province code. Those numeric strings must not be confused with
    the current API's school province_id. Missing year is still never inferred.
    """
    if isinstance(item, dict):
        for key in ("province_id", "province"):
            v = item.get(key)
            if isinstance(v, bool):
                continue
            n = as_int(v)
            if n in PROVINCES:
                return n
            mapped = province_id_from_name(v)
            if mapped:
                return mapped
        direct = admission_province(item)
        if direct:
            return direct
    for token in reversed(ctx):
        token = str(token)
        if token.isdigit():
            v = int(token)
            if v in PROVINCES:
                return v
        v = province_id_from_name(token)
        if v:
            return v
    return None


def load_legacy(path, entity_file, max_issues):
    stats = {"source": "legacy", "records": 0, "schools": 0,
             "invalid_lines": 0, "invalid_structures": 0,
             "year_missing": {"province": 0, "special": 0},
             "province_unknown": 0, "by_year": {}}
    counts = {}
    schools = {"province": {}, "special": {}}
    if not path:
        return stats, counts, schools
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                stats["invalid_lines"] += 1
                continue
            if not isinstance(obj, dict):
                stats["invalid_lines"] += 1
                continue
            sid = as_int(obj.get("id") or obj.get("school_id"))
            if sid is None:
                stats["invalid_lines"] += 1
                continue
            has_any = False
            pcount = scount = 0
            for dataset, key in (("province", "data_schoolprovincescore"),
                                 ("special", "data_schoolspecialscore")):
                node = obj.get(key)
                if node is None:
                    continue
                if not isinstance(node, (dict, list)):
                    stats["invalid_structures"] += 1
                    continue
                has_any = True
                for item, ctx in legacy_leaves(node, []):
                    stats["records"] += 1
                    if dataset == "province":
                        pcount += 1
                    else:
                        scount += 1
                    year = context_year(ctx, item)
                    prov = legacy_province(item, ctx)
                    if year is None:
                        stats["year_missing"][dataset] += 1
                    if prov is None:
                        stats["province_unknown"] += 1
                    key4 = (dataset, sid, year, prov)
                    counts[key4] = counts.get(key4, 0) + 1
                    if year is not None:
                        schools[dataset].setdefault(year, set()).add(sid)
                        stats["by_year"][f"{dataset}:{year}"] = stats["by_year"].get(f"{dataset}:{year}", 0) + 1
            if not has_any:
                stats["invalid_structures"] += 1
                continue
            stats["schools"] += 1
            if entity_file:
                emit_entity(entity_file, obj.get("id") or sid, sid, obj.get("name"),
                            "legacy", obj.get("data_version"), pcount, scount)
    return stats, counts, schools


def compare_source(report, label, stats, counts, schools, full_counts, full_schools):
    # A school-year-province join requires all three dimensions. Rows with
    # missing year/province stay in the source stats but are never guessed.
    fk = {k for k in full_counts if k[2] is not None and k[3] is not None}
    sk = {k for k in counts if k[2] is not None and k[3] is not None}
    common = fk & sk
    only_full = fk - sk
    only_src = sk - fk
    mismatch = [(k, full_counts[k], counts[k]) for k in common if full_counts[k] != counts[k]]
    result = {
        "stats": stats,
        "common_keys": len(common),
        "common_rows_full": sum(full_counts[k] for k in common),
        "common_rows_source": sum(counts[k] for k in common),
        "only_full_keys": len(only_full),
        "only_source_keys": len(only_src),
        "mismatch_keys": len(mismatch),
        "mismatch_samples": mismatch[:20],
        "missing_schools_by_year_dataset": {},
        "source_only_samples": sorted(only_src)[:20],
    }
    for dataset in ("province", "special"):
        for year, src_schools in schools[dataset].items():
            observed = full_schools.get((dataset, year), set())
            missing = sorted(src_schools - observed)
            if missing:
                result["missing_schools_by_year_dataset"][f"{dataset}:{year}"] = len(missing)
                report["gaps"]["missing_schools_by_year_dataset"][f"{label}:{dataset}:{year}"] = len(missing)
                for sid in missing[:10]:
                    add_issue(report["gaps"]["missing_partitions"],
                              {"source": label, "dataset": dataset, "school_id": sid,
                               "year": year, "error": "school partition missing/incomplete"},
                              50)
    report[label] = result


def parse_years(s):
    out = []
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part and part.replace("-", "").isdigit():
            a, b = part.split("-", 1)
            step = 1 if int(a) <= int(b) else -1
            out.extend(range(int(a), int(b) + step, step))
        else:
            out.append(int(part))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True)
    ap.add_argument("--batch", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--years", default=YEARS_DEFAULT)
    ap.add_argument("--baseline-jsonl")
    ap.add_argument("--legacy-jsonl")
    ap.add_argument("--entities-out", help="sidecar JSONL; default <out>.entities.jsonl")
    ap.add_argument("--max-issues", type=int, default=200)
    ap.add_argument("--max-cache-samples", type=int, default=20)
    ap.add_argument("--no-cache-check", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    out = Path(args.out).resolve()
    try:
        if os.path.commonpath([str(root), str(out)]) == str(root):
            raise SystemExit("--out must be outside --root to keep the batch read-only")
    except ValueError:
        pass

    report, full_counts, full_schools, full_provinces, observed, manifest = verify(
        root, args.batch, parse_years(args.years), args.max_issues,
        args.max_cache_samples, not args.no_cache_check)

    entities_path = Path(args.entities_out).resolve() if args.entities_out else out.with_suffix(".entities.jsonl")
    need_entities = bool(args.baseline_jsonl or args.legacy_jsonl)
    if need_entities:
        try:
            if os.path.commonpath([str(root), str(entities_path)]) == str(root):
                raise SystemExit("--entities-out must be outside --root to keep the batch read-only")
        except ValueError:
            pass
    ef = None
    if need_entities:
        entities_path.parent.mkdir(parents=True, exist_ok=True)
        ef = open(entities_path, "w", encoding="utf-8", newline="\n")
    try:
        if args.baseline_jsonl:
            stats, counts, schools = load_baseline(Path(args.baseline_jsonl), ef, args.max_issues)
            compare_source(report, "baseline", stats, counts, schools, full_counts, full_schools)
        if args.legacy_jsonl:
            stats, counts, schools = load_legacy(Path(args.legacy_jsonl), ef, args.max_issues)
            compare_source(report, "legacy", stats, counts, schools, full_counts, full_schools)
    finally:
        if ef:
            ef.close()

    if need_entities:
        report["entities_sidecar"] = {
            "path": str(entities_path),
            "columns": ["entity_id", "school_id", "title", "source", "data_version",
                        "school_province_score_count", "school_special_score_count"],
            "note": "preserves gaokao_cn_entities key fields entity_id/school_id/title; counts are source array sizes",
        }
    else:
        report["entities_sidecar"] = {
            "path": None,
            "columns": ["entity_id", "school_id", "title"],
            "note": "pass --baseline-jsonl or --legacy-jsonl to emit the sidecar",
        }

    # Verdict: a healthy in-progress batch is not a failure. A full-batch
    # "complete" is allowed only when the manifest's entire
    # school_count * years * datasets set is on disk AND the collector summary
    # is finally complete. A running summary is always in_progress, even if
    # every partition observed so far passes.
    se = report["status_events"]
    status_broken = bool(se["duplicates"] or se["schema_errors"])
    summary_status = report["summary"].get("status")
    summary_present = bool(report["summary"].get("present"))
    summary_hard = summary_status in ("blocked", "failed", "error", "partial")
    if report["summary"].get("error"):
        status_broken = True
        report["warnings"].append("summary unreadable; cannot claim final completion")
    if summary_status == "complete":
        if se["last_task_ok"] is False:
            status_broken = True
        elif se["last_task_ok"] is None:
            report["warnings"].append("summary complete but no task event was found")
        planned_total = (report.get("plan") or {}).get("total")
        if planned_total:
            for field in ("parts_total", "parts_done"):
                got = as_int(report["summary"].get(field))
                if got is not None and got != planned_total:
                    status_broken = True
                    report["warnings"].append(
                        f"summary {field} {got} != planned {planned_total}")
        if report["all_plan_landed"] is False:
            status_broken = True
            report["warnings"].append("summary complete but planned school/year/dataset "
                                      "combinations are not all on disk")
    elif summary_status not in (None, "running"):
        status_broken = True
        report["warnings"].append(f"summary status {summary_status!r} is not complete")
    if summary_hard:
        status_broken = True
    hard_scope = (
        report["pages"]["shard_missing"] or report["pages"]["meta_missing"]
        or report["pages"]["gap_pages"] or report["pages"]["num_found_changed"]
        or report["pages"]["length_mismatch"] or report["pages"]["unique_mismatch"]
        or report["pages"]["sha_mismatch"]
        or report["rows"]["duplicate_keys"] or report["rows"]["field_errors"]
        or report["idempotence"]["mismatches"]
        or report["cache_spot_check"]["mismatches"]
        or report["partitions"]["unreadable"]
        or report["partitions"]["incomplete_on_disk"]
        or report["partitions"]["hard_error"]
    )
    fatal = (not report["batch_present"] or status_broken or summary_hard)
    broken = bool(fatal or hard_scope)
    report["ok"] = not broken
    plan_complete = (report["all_plan_landed"] is True
                     and not report["partitions"]["skipped_in_progress"]
                     and not report["gaps"]["incomplete_partitions"])
    if fatal or (hard_scope and summary_status != "running"):
        report["status"] = "failed"
    elif summary_status == "running":
        # A running collector is never complete; ok still reports only the
        # accepted scope, with hard_scope making ok=false and pending explicit.
        report["status"] = "in_progress"
    elif summary_status == "complete":
        report["status"] = "complete" if plan_complete else "failed"
    elif not summary_present:
        # Backward-compatible synthetic fixtures have no summary. They can be
        # complete only when their observed set is fully accepted. A synthetic
        # fixture with a manifest plan still has to satisfy that plan.
        report["status"] = ("complete" if plan_complete or (
            report["plan"].get("source") is None and report["partitions"]["seen"] > 0
            and not report["partitions"]["skipped_in_progress"]
            and not report["gaps"]["incomplete_partitions"]) else "in_progress")
    else:
        report["status"] = "in_progress"
    if report["rows"]["special_year_missing"]:
        report["warnings"].append("special rows with missing year were counted, never inferred")
    if report["rows"]["province_unknown"]:
        report["warnings"].append("rows with unmapped admission province were excluded from province joins")
    if report["baseline"] and report["baseline"]["stats"]["year_missing"]["special"]:
        report["warnings"].append("baseline flat special rows missing year: not joined/guessed")
    if report["legacy"] and report["legacy"]["stats"]["year_missing"]["special"]:
        report["warnings"].append("legacy flat special rows missing year: not joined/guessed")

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, out)
    print(json.dumps({
        "out": str(out), "batch": args.batch, "status": report["status"],
        "ok": report["ok"], "partitions": report["partitions"],
        "pending": report["pending"],
        "pages_checked": report["pages"]["checked"], "rows": report["rows"]["total"],
        "cache": report["cache_spot_check"], "entities": report["entities_sidecar"]["path"],
    }, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())

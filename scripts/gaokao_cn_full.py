#!/usr/bin/env python3
"""gaokao.cn 全量院校/专业分数线：分页流式、断点续跑、原子分片。

只使用公开 GET，不登录、不签名、不绕过限制。
请求形态：两类接口均省略 e_sort（no_sort），但不把“无排序”当作绝对稳定；
逐页 numFound/items/unique/keys 必须一致。2026 院校 50/51/53/54/55/58 实测
跨页重复，unstable 分区不得进入最终聚合；可选 --repair-unstable 按 31 个
local_province_id 严格重取，总唯一数不等于原全国 numFound 则标缺。

布局（--root 外部独立目录）：
  cache/<dataset>/school-<id>/year-<year>/page-0001.json
  batches/<batch>/parts/<dataset>/school-<id>/year-<year>/
      page-0001.jsonl / page-0001.meta.json
      rows.jsonl / partition.json
      repair/province-<pid>/...  # 仅 --repair-unstable 成功后使用
  batches/<batch>/state/pages.jsonl
  batches/<batch>/province.jsonl / special.jsonl / manifest.json / summary.json
  reports/status-events.jsonl / failures.jsonl
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.zjzw.cn/web/api/"
URIS = {
    "province": "apidata/api/gk/score/province",
    "special": "apidata/api/gk/score/special",
}
PAGE_SIZE = 20
UA = "UniRank-gaokao-full/1.0 (public; cached; rate-limited)"
HEADERS = {
    "User-Agent": UA,
    "Referer": "https://www.gaokao.cn/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Accept-Encoding": "identity",
}
PROVINCES = {
    11: "北京", 12: "天津", 13: "河北", 14: "山西", 15: "内蒙古",
    21: "辽宁", 22: "吉林", 23: "黑龙江",
    31: "上海", 32: "江苏", 33: "浙江", 34: "安徽", 35: "福建",
    36: "江西", 37: "山东",
    41: "河南", 42: "湖北", 43: "湖南", 44: "广东", 45: "广西",
    46: "海南",
    50: "重庆", 51: "四川", 52: "贵州", 53: "云南", 54: "西藏",
    61: "陕西", 62: "甘肃", 63: "青海", 64: "宁夏", 65: "新疆",
}
PROVINCE_BY_NAME = {v: k for k, v in PROVINCES.items()}
PROVINCE_ALIASES = {
    "北京市": "北京", "天津市": "天津", "上海市": "上海", "重庆市": "重庆",
    "内蒙古自治区": "内蒙古", "广西壮族自治区": "广西", "西藏自治区": "西藏",
    "宁夏回族自治区": "宁夏", "新疆维吾尔自治区": "新疆",
}


def province_id_from_name(name) -> int | None:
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

YEARS_DEFAULT = "2026,2025,2024,2023,2022,2021,2020"
STATUSES = {"numeric", "zero", "suppressed", "blank", "not-applicable", "text", "range"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(p: Path, default=None):
    """Read JSON with bounded retries for Windows replace/read races."""
    if not p.exists():
        return default
    last = None
    for attempt in range(6):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except PermissionError as e:
            last = e
            time.sleep(0.08 * (attempt + 1))
        except (OSError, json.JSONDecodeError):
            return default
    return default


def atomic_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    last = None
    for attempt in range(6):
        try:
            os.replace(tmp, p)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.08 * (attempt + 1))
    raise last


def atomic_jsonl(p: Path, rows) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def append_jsonl(p: Path, row) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_jsonl(p: Path):
    if not p.exists():
        return
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


class AccessDenied(RuntimeError):
    pass


class ApiError(RuntimeError):
    pass


class ApiCodeError(ApiError):
    """Non-success API code that may be recoverable by a smaller page size."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"API code={code} {message}".strip())
        self.code = str(code)


class Client:
    def __init__(self, delay: float, jitter: float, timeout: int, retries: int):
        self.delay = max(0.0, delay)
        self.jitter = max(0.0, jitter)
        self.timeout = timeout
        self.retries = retries
        self._last = 0.0
        self.requests = 0

    def _wait(self):
        target = self._last + self.delay + random.uniform(0, self.jitter)
        now = time.monotonic()
        if now < target:
            time.sleep(target - now)
        self._last = time.monotonic()

    def get(self, url: str) -> dict:
        last = None
        for attempt in range(self.retries + 1):
            self._wait()
            self.requests += 1
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    raw = r.read()
                    body = json.loads(raw.decode("utf-8"))
                code = body.get("code")
                if code != "0000":
                    if str(code) in {"1064", "1070"}:
                        raise AccessDenied(f"API refused signature/params code={code}")
                    if str(code) == "1090":
                        raise ApiCodeError("1090", str(body.get("message") or "page too large"))
                    raise ApiError(f"API code={code} {body.get('message')}")
                return body
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 404, 451):
                    raise AccessDenied(f"HTTP {e.code} {url}") from e
                last = f"HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep((2 ** attempt) + random.uniform(0, 0.4))
                    continue
                raise ApiError(f"HTTP {e.code} {url}") from e
            except AccessDenied:
                raise
            except ApiError:
                raise
            except Exception as e:  # network/timeout/json
                last = f"{type(e).__name__}: {e}"
                if attempt < self.retries:
                    time.sleep((2 ** attempt) + random.uniform(0, 0.4))
                    continue
                raise ApiError(last) from e
        raise ApiError(last or "unknown")


def api_url(dataset: str, school_id: int, year: int, page: int,
            size: int = PAGE_SIZE, local_province_id: int | None = None) -> str:
    params = [
        ("page", str(page)),
        ("school_id", str(school_id)),
        ("size", str(size)),
        ("uri", URIS[dataset]),
        ("year", str(year)),
    ]
    if local_province_id is not None:
        params.append(("local_province_id", str(local_province_id)))
    # Deliberately no e_sort/e_sorttype: no_sort is the stable order.
    return API + "?" + urllib.parse.urlencode(params)


def cache_path(root: Path, dataset: str, school_id: int, year: int, page: int,
               size: int = PAGE_SIZE, local_province_id: int | None = None) -> Path:
    suffix = ""
    if local_province_id is not None:
        suffix += f".prov{local_province_id}"
    if size != PAGE_SIZE:
        suffix += f".size{size}"
    return root / "cache" / dataset / f"school-{school_id}" / f"year-{year}" / f"page-{page:04d}{suffix}.json"


def _raw_page(client: Client, root: Path, dataset: str, school_id: int,
              year: int, page: int, size: int,
              local_province_id: int | None = None) -> dict:
    cp = cache_path(root, dataset, school_id, year, page, size, local_province_id)
    cached = read_json(cp)
    if cached and cached.get("code") == "0000" and isinstance(cached.get("body"), dict):
        cached["from_cache"] = True
        return cached
    url = api_url(dataset, school_id, year, page, size, local_province_id)
    body = client.get(url)
    data = body.get("data") or {}
    items = data.get("item") or []
    record = {
        "url": url,
        "code": body.get("code"),
        "num_found": data.get("numFound"),
        "body": body,
        "items": len(items),
        "page_size": size,
        "local_province_id": local_province_id,
        "fetched_at_utc": utc_now(),
        "from_cache": False,
    }
    atomic_json(cp, record)
    return record


def _fallback_smaller(client: Client, root: Path, dataset: str, school_id: int,
                      year: int, page: int, local_province_id: int | None = None) -> dict:
    """API 1090 means the page body is too long. Rebuild the same 20-row
    logical page from smaller server pages, never mixing the oversized cache."""
    for size in (10, 5):
        chunks = PAGE_SIZE // size
        start = (page - 1) * chunks + 1
        items, urls, num_found = [], [], None
        try:
            for i in range(chunks):
                rec = _raw_page(client, root, dataset, school_id, year, start + i, size,
                                local_province_id)
                data = (rec.get("body") or {}).get("data") or {}
                nf = data.get("numFound")
                if nf is not None:
                    if num_found is not None and int(nf) != num_found:
                        raise ApiError(f"numFound changed inside size={size} fallback")
                    num_found = int(nf)
                chunk = data.get("item") or []
                items.extend(chunk)
                urls.append(rec.get("url"))
                # Do not fetch an empty trailing subpage after the logical
                # page already covers numFound. The logical page is always 20
                # rows even when the server is queried in 10/5-row chunks.
                # Stop only once this chunk has supplied the remaining rows
                # of the logical 20-row page. This keeps a short but complete
                # final chunk from triggering an empty trailing request; a
                # short API chunk with rows still due is fetched further.
                if num_found is not None:
                    remaining = num_found - (start + i - 1) * size
                    if remaining <= 0 or len(chunk) >= remaining:
                        break
        except ApiCodeError as e:
            if e.code == "1090":
                continue
            raise
        body = {"code": "0000", "data": {"numFound": num_found if num_found is not None else 0,
                                          "item": items}}
        base = cache_path(root, dataset, school_id, year, page, PAGE_SIZE, local_province_id)
        fallback_name = base.name.replace(".json", f".fallback-size{size}.json")
        out = {
            "url": urls[0] if urls else api_url(dataset, school_id, year, page, size, local_province_id),
            "source_urls": urls,
            "code": "0000",
            "num_found": num_found,
            "body": body,
            "items": len(items),
            "page_size": size,
            "logical_page_size": PAGE_SIZE,
            "local_province_id": local_province_id,
            "fallback_from": 1090,
            "fetched_at_utc": utc_now(),
            "from_cache": False,
        }
        atomic_json(base.with_name(fallback_name), out)
        return out
    raise ApiError("API 1090 persists at size=5; partition left partial")


def fetch_page(client: Client, root: Path, dataset: str, school_id: int,
               year: int, page: int, resume: bool,
               local_province_id: int | None = None) -> dict:
    cp = cache_path(root, dataset, school_id, year, page, PAGE_SIZE, local_province_id)
    if resume:
        cached = read_json(cp)
        if cached and cached.get("code") == "0000" and isinstance(cached.get("body"), dict):
            cached["from_cache"] = True
            return cached
        # A prior 1090 fallback is already a complete logical page. Never mix it
        # with a national repair request or another province code.
        suffix = f".prov{local_province_id}" if local_province_id is not None else ""
        for fb in sorted(cp.parent.glob(f"page-{page:04d}{suffix}.fallback-size*.json")):
            cached = read_json(fb)
            if cached and cached.get("code") == "0000":
                cached["from_cache"] = True
                return cached
    try:
        return _raw_page(client, root, dataset, school_id, year, page, PAGE_SIZE,
                         local_province_id)
    except ApiCodeError as e:
        if e.code != "1090":
            raise
        return _fallback_smaller(client, root, dataset, school_id, year, page,
                                 local_province_id)


def norm_num(v):
    if v is None:
        return None, "blank", ""
    if isinstance(v, bool):
        return None, "text", str(v)
    if isinstance(v, (int, float)):
        n = int(v) if float(v).is_integer() else float(v)
        return n, ("zero" if n == 0 else "numeric"), str(v)
    s = str(v).strip()
    if s == "":
        return None, "blank", ""
    if s in {"-", "--", "—", "/", "N/A", "暂无", "null"}:
        return None, "not-applicable", s
    if "及以上" in s or s.endswith("以上"):
        return None, "suppressed", s
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        n = float(s)
        n = int(n) if n.is_integer() else n
        return n, ("zero" if n == 0 else "numeric"), s
    if re.match(r"^\d+(?:\.\d+)?\s*[-~至]\s*\d+(?:\.\d+)?$", s):
        return None, "range", s
    return None, "text", s


def iid(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


def row_key(dataset: str, item: dict) -> str:
    if dataset == "special" and item.get("id"):
        return "id:" + str(item["id"])
    return "row:" + sha256(canon(item))


def normalize(dataset: str, raw: dict, batch: str, school_title: str | None) -> dict:
    school_id = iid(raw.get("school_id"))
    year = iid(raw.get("year"))
    local_name = raw.get("local_province_name")
    admission_province_id = province_id_from_name(local_name)
    province_source = "name" if admission_province_id else "missing"

    # 院校省：院校接口的 province_id；专业接口没有省码，保持 null。
    school_province_id = iid(raw.get("province_id")) if dataset == "province" else None
    school_province = raw.get("province_name") if dataset == "province" else None

    batch_name = raw.get("local_batch_name")
    batch_id = str(raw.get("local_batch_id")) if raw.get("local_batch_id") not in (None, "") else None

    raw_group = raw.get("special_group")
    group_name = raw.get("sg_name")
    if raw_group in (None, "", 0, "0") and not group_name:
        special_group, group_status = None, "absent"
    else:
        special_group = str(raw_group) if raw_group not in (None, "") else None
        group_status = "present" if special_group else "absent"

    rec = {
        "dataset": dataset,
        "record_type": "institution_province" if dataset == "province" else "major_special",
        "source": "gaokao.cn",
        "source_uri": URIS[dataset],
        "collection_batch": batch,
        "school_id": school_id,
        "school_title": school_title or raw.get("name"),
        "province_id": school_province_id,          # 院校省，不是招生省
        "school_province": school_province,
        "admission_province_id": admission_province_id,  # local_province_name 映射
        "admission_province": local_name,
        "province_source": province_source,
        "campus": raw.get("campus") or None,
        "campus_text": raw.get("info") or raw.get("remark") or None,
        "year": year,
        "batch_id": batch_id,
        "batch_name": batch_name,
        "subject_category": raw.get("local_type_name"),
        "admission_type": raw.get("zslx_name"),
        "special_group": special_group,
        "group_status": group_status,
        "group_name": group_name,
        "group_subject": raw.get("sg_info"),
        "group_subject_codes": raw.get("sg_sxk"),
        "group_first_subject_code": raw.get("sg_fxk"),
        "major_code": None,
        "major_name": None,
        "major_spe_id": None,
        "major_special_id": None,
        "major_subject": None,
        "major_subject_codes": None,
        "major_first_subject_code": None,
        "line_type": "院校录取线" if dataset == "province" else "专业录取线",
        "source_record_id": row_key(dataset, raw),
        "raw": raw,
    }
    if dataset == "special":
        rec["major_code"] = raw.get("sp_scode") or None
        rec["major_name"] = raw.get("spname") or raw.get("sp_name")
        rec["major_spe_id"] = raw.get("spe_id")
        rec["major_special_id"] = raw.get("special_id")
        rec["major_subject"] = raw.get("sp_info")
        rec["major_subject_codes"] = raw.get("sp_sxk")
        rec["major_first_subject_code"] = raw.get("sp_fxk")
    for field, source in [
        ("score_min", "min"), ("score_max", "max"), ("score_average", "average"),
        ("score_filing", "filing"), ("score_proscore", "proscore"),
        ("rank_min", "min_section"), ("plan_count", "num"),
    ]:
        n, st, disp = norm_num(raw.get(source))
        rec[field] = n
        rec[field + "_status"] = st
        rec[field + "_display"] = disp
    diff, st, disp = norm_num(raw.get("diff"))
    rec["diff"] = diff
    rec["diff_status"] = st
    rec["diff_display"] = disp
    rec["admissions_display"] = raw.get("admissions")
    rec["answerurl"] = raw.get("answerurl")
    # Business key excludes collection_batch and source_record_id.
    key_fields = [
        "dataset", "school_id", "province_id", "admission_province_id", "year",
        "batch_id", "batch_name", "subject_category", "admission_type",
        "special_group", "group_name", "major_code", "major_name",
        "major_spe_id", "major_special_id", "campus", "campus_text", "line_type",
    ]
    rec["business_key"] = "|".join("" if rec.get(k) is None else str(rec.get(k))
                                   for k in key_fields)
    rec["dedup_key"] = rec["source_record_id"]
    return rec


def load_schools(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"school csv missing: {path}")
    rows, seen = [], set()
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "school_id" not in reader.fieldnames:
            raise SystemExit("school csv must have school_id,title")
        for row in reader:
            token = (row.get("school_id") or "").strip()
            if not token.isdigit():
                continue
            sid = int(token)
            if sid in seen:
                continue
            seen.add(sid)
            rows.append({"school_id": sid, "title": (row.get("title") or "").strip()})
    return rows


def parse_years(s: str) -> list[int]:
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


def partition_dir(batch_dir: Path, dataset: str, school_id: int, year: int) -> Path:
    return batch_dir / "parts" / dataset / f"school-{school_id}" / f"year-{year}"


def page_shard(pdir: Path, page: int) -> Path:
    return pdir / f"page-{page:04d}.jsonl"


def page_meta(pdir: Path, page: int) -> Path:
    return pdir / f"page-{page:04d}.meta.json"


def load_pages(pdir: Path) -> dict[int, dict]:
    """Load committed pages; rebuild metadata for an orphan shard after a crash."""
    pages = {}
    if not pdir.exists():
        return pages
    for shard in sorted(pdir.glob("page-*.jsonl")):
        try:
            page = int(shard.name[len("page-"):-len(".jsonl")])
        except ValueError:
            continue
        meta_path = page_meta(pdir, page)
        meta = read_json(meta_path)
        shard_sha = hashlib.sha256(shard.read_bytes()).hexdigest()
        if meta and meta.get("sha256") == shard_sha:
            pages[page] = meta
            continue
        rows = read_partition_page_rows(pdir, page)
        keys = [r.get("dedup_key") or r.get("source_record_id") or sha256(canon(r)) for r in rows]
        sid, pyear = (int(pdir.parent.name.replace("school-", "")) if pdir.parent.name.startswith("school-") else None,
                      int(pdir.name.replace("year-", "")) if pdir.name.startswith("year-") else None)
        rebuilt = {
            "page": page,
            "dataset": (meta or {}).get("dataset") or pdir.parent.parent.name,
            "school_id": (meta or {}).get("school_id") or sid,
            "year": (meta or {}).get("year") or pyear,
            "num_found": (meta or {}).get("num_found"),
            "items": len(rows),
            "unique": len(set(keys)),
            "keys": keys,
            "sha256": shard_sha,
            "from_cache": (meta or {}).get("from_cache", False),
            "written_at_utc": (meta or {}).get("written_at_utc") or utc_now(),
            "rebuilt": True,
        }
        atomic_json(meta_path, rebuilt)
        pages[page] = rebuilt
    return pages


def write_page(pdir: Path, page: int, rows: list[dict], num_found: int,
               keys: list[str], dataset: str, school_id: int, year: int,
               from_cache: bool, page_size: int = PAGE_SIZE,
               source_urls: list[str] | None = None,
               repair_province_id: int | None = None) -> dict:
    pdir.mkdir(parents=True, exist_ok=True)
    atomic_jsonl(page_shard(pdir, page), rows)
    meta = {
        "page": page,
        "dataset": dataset,
        "school_id": school_id,
        "year": year,
        "num_found": num_found,
        "items": len(rows),
        "unique": len(set(keys)),
        "keys": keys,
        "sha256": hashlib.sha256(page_shard(pdir, page).read_bytes()).hexdigest(),
        "from_cache": from_cache,
        "page_size": page_size,
        "source_urls": source_urls or [],
        "written_at_utc": utc_now(),
    }
    if repair_province_id is not None:
        meta["repair_province_id"] = repair_province_id
    atomic_json(page_meta(pdir, page), meta)
    return meta


def read_partition_page_rows(pdir: Path, page: int) -> list[dict]:
    p = page_shard(pdir, page)
    if not p.exists():
        return []
    out = []
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def build_rows_file(pdir: Path, pages: dict[int, dict]) -> tuple[Path, int]:
    out = pdir / "rows.jsonl"
    tmp = out.with_suffix(".jsonl.tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for pg in sorted(pages):
            for row in read_partition_page_rows(pdir, pg):
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")) + "\n")
                n += 1
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, out)
    return out, n


def pages_consistent(pages: dict[int, dict]) -> bool:
    if not pages:
        return False
    nums = sorted(pages)
    if nums != list(range(1, max(nums) + 1)):
        return False
    nf = None
    items = 0
    seen = set()
    dupes = 0
    for pg in nums:
        m = pages[pg]
        if nf is None and m.get("num_found") is not None:
            nf = int(m["num_found"])
        elif m.get("num_found") is not None and int(m["num_found"]) != nf:
            return False
        if int(m.get("items") or 0) != len(m.get("keys") or []):
            return False
        if int(m.get("unique") or 0) != len(set(m.get("keys") or [])):
            return False
        items += int(m.get("items") or 0)
        for k in m.get("keys") or []:
            if k in seen:
                dupes += 1
            else:
                seen.add(k)
    return nf is not None and items == nf and len(seen) == nf and dupes == 0


def pages_layout_complete(pages: dict[int, dict]) -> bool:
    """A source can be complete even when it has duplicate rows.

    This is intentionally weaker than pages_consistent: it checks contiguous
    pages, stable numFound, page lengths/keys, no empty interior page, and that
    the total item count equals numFound. Duplicate row keys are allowed only
    for secondary repair, where they are merged with another immutable source.
    """
    if not pages:
        return False
    nums = sorted(pages)
    if nums != list(range(1, max(nums) + 1)):
        return False
    nf = None
    items = 0
    for pg in nums:
        m = pages[pg]
        if nf is None and m.get("num_found") is not None:
            nf = int(m["num_found"])
        elif m.get("num_found") is not None and int(m["num_found"]) != nf:
            return False
        if int(m.get("items") or 0) != len(m.get("keys") or []):
            return False
        if int(m.get("unique") or 0) != len(set(m.get("keys") or [])):
            return False
        if int(m.get("items") or 0) == 0:
            return False
        items += int(m.get("items") or 0)
    return nf is not None and nf > 0 and items == nf


def write_partition_summary(pdir: Path, dataset: str, school_id: int, year: int,
                            pages: dict[int, dict], status: str, error: str | None = None) -> dict:
    num_found = None
    seen = set()
    items = 0
    dupes = 0
    for pg in sorted(pages):
        m = pages[pg]
        if num_found is None and m.get("num_found") is not None:
            num_found = int(m["num_found"])
        items += int(m.get("items") or 0)
        for k in m.get("keys") or []:
            if k in seen:
                dupes += 1
            else:
                seen.add(k)
    unique = len(seen)
    nf = int(num_found or 0)
    if status == "complete":
        if not pages:
            status = "unstable"
        elif not pages_consistent(pages):
            status = "unstable"
        elif items == 0 and nf == 0:
            status = "empty"
        elif items != nf or unique != nf or dupes:
            status = "unstable"
    summary = {
        "dataset": dataset,
        "school_id": school_id,
        "year": year,
        "status": status,
        "num_found": nf,
        "pages": len(pages),
        "items": items,
        "unique": unique,
        "dupes": dupes,
        "missing": max(0, nf - unique),
        "error": error,
        "updated_at_utc": utc_now(),
    }
    atomic_json(pdir / "partition.json", summary)
    return summary


def repair_dir(pdir: Path) -> Path:
    return pdir / "repair"


def repair_province_dir(pdir: Path, province_id: int) -> Path:
    return repair_dir(pdir) / f"province-{province_id}"


def _repair_clear_province(ppdir: Path) -> None:
    """Only remove this repair attempt's files; never touch national pages."""
    if not ppdir.exists():
        return
    for pattern in ("page-*.jsonl", "page-*.meta.json", "rows.jsonl", "partition.json"):
        for p in ppdir.glob(pattern):
            try:
                p.unlink()
            except OSError:
                pass


def secondary_repair_dir(ppdir: Path) -> Path:
    return ppdir / "secondary"


def _source_value(row: dict) -> str:
    raw = row.get("raw")
    if isinstance(raw, dict):
        return canon(raw)
    # Normalization without a school title must not turn the same API row into
    # a conflict. Only raw source values matter for duplicate equality.
    return canon({k: v for k, v in row.items() if k != "school_title"})


def _page_file_sha(shard: Path) -> str:
    return hashlib.sha256(shard.read_bytes()).hexdigest()


def _page_rows_for_repair(base: Path, dataset: str, school_id: int, year: int,
                          province_id: int, which: str,
                          filter_province: bool) -> tuple[list[tuple[dict, dict]] | None,
                                                         int, int, str | None]:
    """Read one immutable page set without changing any shard.

    National pages are filtered to rows whose complete school/year/admission
    province key matches; province pages must contain only that province.
    Duplicate keys are allowed here and checked by the merge step.
    """
    pages = load_pages(base)
    if not pages_layout_complete(pages):
        return None, 0, 0, f"{which} pages are not complete"
    nf = None
    out = []
    for pg in sorted(pages):
        meta = pages[pg]
        if nf is None:
            nf = int(meta.get("num_found") or 0)
        if int(meta.get("num_found") or 0) != nf:
            return None, 0, 0, f"{which} numFound changed at page {pg}"
        shard = page_shard(base, pg)
        if not shard.exists():
            return None, 0, 0, f"{which} page {pg} missing"
        fsha = _page_file_sha(shard)
        for idx, row in enumerate(read_partition_page_rows(base, pg)):
            if row.get("dataset") != dataset or iid(row.get("school_id")) != school_id \
                    or iid(row.get("year")) != year:
                return None, 0, 0, f"{which} page {pg} identity mismatch"
            aid = iid(row.get("admission_province_id"))
            if filter_province:
                if aid != province_id:
                    return None, 0, 0, f"{which} page {pg} admission province mismatch"
            elif aid != province_id:
                continue
            if row.get("province_source") != "name":
                return None, 0, 0, f"{which} page {pg} province_source is not name"
            if dataset == "special" and row.get("province_id") is not None:
                return None, 0, 0, f"{which} page {pg} special has province_id"
            key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
            ref = {
                "which": which, "page": pg, "row_index": idx,
                "file_sha256": fsha, "row_key": key,
                "raw_sha256": sha256(_source_value(row)),
                "num_found": nf,
            }
            out.append((row, ref))
    return out, int(nf or 0), len(pages), None


def pdir_for_secondary(sdir: Path) -> Path:
    # sdir = pdir/repair/province-<pid>/secondary
    return sdir.parent.parent.parent


def is_temp_path(path: Path) -> bool:
    return path.name.endswith(".tmp") or ".tmp." in path.name


def _secondary_province_ok(sdir: Path, dataset: str, school_id: int,
                           year: int, province_id: int) -> tuple[bool, dict | None, str | None]:
    ps = read_json(sdir / "partition.json")
    if not ps or ps.get("status") != "complete":
        return False, ps, "secondary partition not complete"
    if ps.get("source") != "national+province-pages" \
            or ps.get("dataset") != dataset or iid(ps.get("school_id")) != school_id \
            or iid(ps.get("year")) != year or iid(ps.get("province_id")) != province_id:
        return False, ps, "secondary identity/source mismatch"
    rows_path = sdir / "rows.jsonl"
    ev_path = sdir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, ps, "secondary rows/evidence missing"
    if ps.get("rows_sha256") != _page_file_sha(rows_path) \
            or ps.get("evidence_sha256") != _page_file_sha(ev_path):
        return False, ps, "secondary rows/evidence hash mismatch"
    pdir = pdir_for_secondary(sdir)
    if not pages_layout_complete(load_pages(pdir)) \
            or not pages_layout_complete(load_pages(sdir.parent)):
        return False, ps, "secondary source pages incomplete"
    rows = list(read_jsonl(rows_path))
    ev = list(read_jsonl(ev_path))
    if len(rows) != int(ps.get("items") or 0) or len(ev) != len(rows):
        return False, ps, "secondary rows/evidence length mismatch"
    if int(ps.get("unique") or 0) != len(rows) \
            or int(ps.get("province_num_found") or 0) != len(rows) \
            or int(ps.get("num_found") or 0) != len(rows):
        return False, ps, "secondary unique/count mismatch"
    ev_by_key = {}
    for item in ev:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, ps, "secondary evidence duplicate/missing key"
        ev_by_key[key] = item
    seen = set()
    for row in rows:
        key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
        if key in seen or key not in ev_by_key:
            return False, ps, "secondary row/evidence key mismatch"
        seen.add(key)
        if iid(row.get("school_id")) != school_id or iid(row.get("year")) != year \
                or iid(row.get("admission_province_id")) != province_id \
                or row.get("province_source") != "name" \
                or (dataset == "special" and row.get("province_id") is not None):
            return False, ps, "secondary row identity/province mismatch"
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, ps, "secondary evidence row hash mismatch"
        sources = item.get("sources") or []
        if not sources:
            return False, ps, "secondary evidence has no source"
        for src in sources:
            which = src.get("which")
            pg = iid(src.get("page"))
            idx = iid(src.get("row_index"))
            if which not in ("national", "province") or pg is None or idx is None:
                return False, ps, "secondary evidence source malformed"
            base = pdir_for_secondary(sdir) if which == "national" else sdir.parent
            shard = page_shard(base, pg)
            if not shard.exists() or is_temp_path(shard):
                return False, ps, f"secondary source page {which}:{pg} missing"
            if src.get("file_sha256") != _page_file_sha(shard):
                return False, ps, f"secondary source page {which}:{pg} sha mismatch"
            page_rows = read_partition_page_rows(base, pg)
            if idx < 0 or idx >= len(page_rows):
                return False, ps, f"secondary source row {which}:{pg}:{idx} out of range"
            source_row = page_rows[idx]
            if (source_row.get("dedup_key") or source_row.get("source_record_id")
                    or sha256(canon(source_row))) != src.get("row_key"):
                return False, ps, f"secondary source row {which}:{pg}:{idx} key mismatch"
            if _source_value(source_row) != _source_value(row):
                return False, ps, "secondary same key has different values"
            if src.get("raw_sha256") and src["raw_sha256"] != sha256(_source_value(source_row)):
                return False, ps, "secondary source raw hash mismatch"
            meta = read_json(page_meta(base, pg))
            if not meta or int(meta.get("num_found") or -1) != int(src.get("num_found") or -1):
                return False, ps, f"secondary source page {which}:{pg} numFound mismatch"
    if len(seen) != len(rows):
        return False, ps, "secondary row keys not unique"
    return True, ps, None


def build_secondary_repair(ppdir: Path, dataset: str, school_id: int,
                           year: int, province_id: int) -> tuple[bool, dict | None, str | None]:
    """Merge one unstable province's pages with matching national pages.

    This never writes a fake API page. Derivation is stored separately in
    repair/province-<pid>/secondary/ with one evidence record per merged row,
    pointing back to the exact immutable source page, row index and file hash.
    It succeeds only when both sources have complete page layouts, duplicate
    keys are value-identical, and merged unique count equals province numFound.
    """
    pdir = ppdir.parent.parent
    p_records, p_nf, p_pages, perr = _page_rows_for_repair(
        ppdir, dataset, school_id, year, province_id, "province", True)
    if perr:
        return False, None, perr
    n_records, n_nf, n_pages, nerr = _page_rows_for_repair(
        pdir, dataset, school_id, year, province_id, "national", False)
    if nerr:
        return False, None, nerr
    if p_nf <= 0 or n_nf <= 0:
        return False, None, "secondary repair requires positive numFound"
    merged: OrderedDict[str, dict] = OrderedDict()
    evidence: OrderedDict[str, dict] = OrderedDict()
    for row, ref in p_records + n_records:
        key = ref["row_key"]
        if key in merged:
            if _source_value(merged[key]) != _source_value(row):
                return False, None, f"same key {key} has different values"
            sources = evidence[key]["sources"]
            marker = (ref["which"], ref["page"], ref["row_index"])
            if marker not in {(s["which"], s["page"], s["row_index"]) for s in sources}:
                sources.append(ref)
        else:
            merged[key] = row
            evidence[key] = {
                "dedup_key": key,
                "row_sha256": sha256(canon(row)),
                "sources": [ref],
            }
    if len(merged) != p_nf:
        return False, None, f"secondary unique {len(merged)} != province numFound {p_nf}"
    rows = list(merged.values())
    evidence_rows = list(evidence.values())
    sdir = secondary_repair_dir(ppdir)
    sdir.mkdir(parents=True, exist_ok=True)
    atomic_jsonl(sdir / "rows.jsonl", rows)
    atomic_jsonl(sdir / "evidence.jsonl", evidence_rows)
    meta = {
        "dataset": dataset, "school_id": school_id, "year": year,
        "province_id": province_id,
        "status": "complete",
        "source": "national+province-pages",
        "num_found": p_nf,
        "province_num_found": p_nf,
        "national_num_found": n_nf,
        "items": len(rows), "unique": len(rows),
        "pages": p_pages + n_pages,
        "province_pages": p_pages, "national_pages": n_pages,
        "rows_sha256": _page_file_sha(sdir / "rows.jsonl"),
        "evidence_sha256": _page_file_sha(sdir / "evidence.jsonl"),
        "updated_at_utc": utc_now(),
    }
    atomic_json(sdir / "partition.json", meta)
    ok, meta2, err = _secondary_province_ok(sdir, dataset, school_id, year, province_id)
    if not ok:
        return False, meta2, err
    return True, meta2, None


def extra_repair_dir(ppdir: Path) -> Path:
    return ppdir / "extra"


def _extra_size_dir(ppdir: Path, size: int) -> Path:
    return extra_repair_dir(ppdir) / f"size{size}"


def _extra_raw_path(size_dir: Path, page: int) -> Path:
    return size_dir / "raw" / f"page-{page:04d}.json"


def _extra_page_path(size_dir: Path, page: int) -> Path:
    return size_dir / f"page-{page:04d}.jsonl"


def extra_repair_eligible(ppdir: Path, dataset: str, school_id: int,
                          year: int, province_id: int) -> bool:
    """Only a province page set with duplicates AND a unique shortfall is
    eligible for the bounded extra re-fetch."""
    records, nf, _pages, err = _page_rows_for_repair(
        ppdir, dataset, school_id, year, province_id, "province", True)
    if err or not records:
        return False
    keys = {r.get("dedup_key") or r.get("source_record_id") or sha256(canon(r))
            for r, _ref in records}
    return len(keys) < nf and len(records) > len(keys)


def _write_extra_raw(size_dir: Path, page: int, rec: dict) -> tuple[bool, str | None]:
    path = _extra_raw_path(size_dir, page)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = read_json(path)
        if not old or sha256(canon(old.get("body"))) != sha256(canon(rec.get("body"))):
            return False, f"extra raw page {page} already exists with different body"
        return True, None
    atomic_json(path, rec)
    return True, None


def _write_extra_page(size_dir: Path, page: int, rows: list[dict], nf: int,
                      keys: list[str], dataset: str, school_id: int,
                      year: int, size: int, province_id: int) -> tuple[bool, str | None]:
    path = _extra_page_path(size_dir, page)
    if path.exists():
        meta = read_json(page_meta(size_dir, page))
        if not meta or int(meta.get("page", -1)) != page \
                or int(meta.get("items", -1)) != len(rows) \
                or int(meta.get("unique", -1)) != len(set(keys)) \
                or int(meta.get("num_found", -1)) != nf \
                or meta.get("repair_province_id") != province_id \
                or int(meta.get("page_size", -1)) != size \
                or meta.get("sha256") != _page_file_sha(path):
            return False, f"extra page {page} already exists but is invalid"
        return True, None
    write_page(size_dir, page, rows, nf, keys, dataset, school_id, year,
               False, size, [], repair_province_id=province_id)
    return True, None


def _extra_pages_rows(ppdir: Path, size_dir: Path, dataset: str, school_id: int,
                      year: int, province_id: int, size: int
                      ) -> tuple[list[dict] | None, list[dict] | None, int, int, str | None]:
    """Read a complete sizeN page set without requiring it to be unique.

    A single page sequence may contain duplicate keys; duplicates are merged
    across the national, province and every extra size later. This function
    only proves that every immutable raw/page/meta is present and consistent.
    """
    metas = [p for p in size_dir.glob("page-*.meta.json")
             if not is_temp_path(p)] if size_dir.exists() else []
    if not metas:
        return None, None, 0, 0, "extra pages missing"
    pnos = []
    for mp in metas:
        try:
            pno = iid(mp.name.split("-")[1].split(".")[0])
        except (IndexError, AttributeError):
            pno = None
        if pno is None:
            return None, None, 0, 0, "extra page number invalid"
        pnos.append(pno)
    if sorted(pnos) != list(range(1, max(pnos) + 1)):
        return None, None, 0, 0, "extra page gap"
    nf = None
    rows_all = []
    refs = []
    for pg in range(1, max(pnos) + 1):
        page_rows = read_partition_page_rows(size_dir, pg)
        meta = read_json(page_meta(size_dir, pg))
        if not meta:
            return None, None, 0, 0, f"extra page {pg} meta missing"
        this_nf = iid(meta.get("num_found"))
        if this_nf is None or this_nf <= 0:
            return None, None, 0, 0, f"extra page {pg} numFound invalid"
        if nf is None:
            nf = this_nf
        elif this_nf != nf:
            return None, None, 0, 0, f"extra numFound changed at page {pg}"
        expected_len = min(size, nf - (pg - 1) * size)
        if expected_len <= 0 or len(page_rows) != expected_len:
            return None, None, 0, 0, f"extra page {pg} length mismatch"
        keys = [r.get("dedup_key") or r.get("source_record_id") or sha256(canon(r))
                for r in page_rows]
        if iid(meta.get("page")) != pg or iid(meta.get("page_size")) != size \
                or iid(meta.get("items")) != len(page_rows) \
                or iid(meta.get("unique")) != len(set(keys)) \
                or meta.get("sha256") != _page_file_sha(_extra_page_path(size_dir, pg)) \
                or iid(meta.get("repair_province_id")) != province_id:
            return None, None, 0, 0, f"extra page {pg} meta mismatch"
        raw = read_json(_extra_raw_path(size_dir, pg))
        if not raw or raw.get("code") != "0000" \
                or iid(raw.get("page_size")) != size \
                or iid(raw.get("local_province_id")) != province_id \
                or f"page={pg}&" not in str(raw.get("url") or "") \
                or (raw.get("body") or {}).get("data", {}).get("numFound") != nf:
            return None, None, 0, 0, f"extra raw page {pg} missing/mismatched"
        raw_items = ((raw.get("body") or {}).get("data") or {}).get("item") or []
        if len(raw_items) != len(page_rows):
            return None, None, 0, 0, f"extra raw page {pg} item count mismatch"
        file_sha = _page_file_sha(_extra_page_path(size_dir, pg))
        raw_file_sha = _page_file_sha(_extra_raw_path(size_dir, pg))
        for idx, row in enumerate(page_rows):
            if iid(row.get("school_id")) != school_id or iid(row.get("year")) != year \
                    or iid(row.get("admission_province_id")) != province_id \
                    or row.get("province_source") != "name" \
                    or (dataset == "special" and row.get("province_id") is not None):
                return None, None, 0, 0, f"extra page {pg} row identity/province"
            key = keys[idx]
            if key != (row.get("dedup_key") or row.get("source_record_id")
                       or sha256(canon(row))):
                return None, None, 0, 0, f"extra page {pg} row key"
            raw_sha = sha256(_source_value(row))
            if sha256(canon(raw_items[idx])) != raw_sha:
                return None, None, 0, 0, f"extra page {pg} raw item hash"
            refs.append({
                "which": "extra", "size": size,
                "path": _extra_page_path(size_dir, pg).relative_to(
                    ppdir.parent.parent).as_posix(),
                "raw_path": _extra_raw_path(size_dir, pg).relative_to(
                    ppdir.parent.parent).as_posix(),
                "page": pg, "row_index": idx, "file_sha256": file_sha,
                "raw_file_sha256": raw_file_sha, "row_key": key,
                "raw_sha256": raw_sha, "num_found": nf,
            })
            rows_all.append(row)
    if len(rows_all) != nf:
        return None, None, 0, 0, f"extra items {len(rows_all)} != numFound {nf}"
    return rows_all, refs, nf, max(pnos), None



def _try_extra_size(client: Client, ppdir: Path, dataset: str, school_id: int,
                    year: int, province_id: int, size: int,
                    max_pages: int,
                    collection_batch: str | None = None) -> tuple[bool, dict | None, str | None, bool]:
    """Read or fetch one complete province at an explicit server page size.

    A page sequence may contain duplicate keys; it is returned as evidence even
    when its own unique count is below numFound. Completeness is decided later
    by the national/province/sizeN union. Existing raw pages are read directly
    and are never re-requested or overwritten.
    """
    edir = extra_repair_dir(ppdir)
    sdir = _extra_size_dir(ppdir, size)
    sdir.mkdir(parents=True, exist_ok=True)
    rows, refs, nf, pages, err = _extra_pages_rows(
        ppdir, sdir, dataset, school_id, year, province_id, size)
    if rows is not None:
        return True, {"rows": rows, "refs": refs, "nf": nf,
                      "pages": pages, "size": size}, None, False
    marker = sdir / "1090.json"
    if marker.exists():
        return False, None, "API 1090 at extra size", True
    page = 1
    total_items = 0
    nf = None
    raw_cache_root = edir / "cache"
    while True:
        if page > max_pages:
            return False, None, "extra page limit reached", False
        raw_path = _extra_raw_path(sdir, page)
        rec = read_json(raw_path) if raw_path.exists() else None
        if rec is None:
            try:
                rec = _raw_page(client, raw_cache_root, dataset, school_id, year,
                                page, size, province_id)
            except ApiCodeError as e:
                if e.code == "1090":
                    atomic_json(marker, {"code": "1090", "size": size,
                                          "page": page,
                                          "written_at_utc": utc_now()})
                    return False, None, "API 1090 at extra size", True
                raise
        if rec.get("code") != "0000" or not isinstance(rec.get("body"), dict):
            return False, None, f"extra page {page} business code {rec.get('code')}", False
        data = (rec.get("body") or {}).get("data") or {}
        this_nf = data.get("numFound")
        if this_nf is None:
            return False, None, f"extra page {page} missing numFound", False
        if nf is None:
            nf = int(this_nf)
        elif int(this_nf) != nf:
            return False, None, f"extra numFound changed at page {page}", False
        items = data.get("item") or []
        expected_pages = (nf + size - 1) // size
        if page > expected_pages:
            return False, None, f"extra page {page} beyond expected {expected_pages}", False
        expected_len = min(size, nf - (page - 1) * size)
        if len(items) != expected_len:
            return False, None, f"extra page {page} length {len(items)} != {expected_len}", False
        ok, err = _write_extra_raw(sdir, page, rec)
        if not ok:
            return False, None, err, False
        page_rows = []
        page_keys = []
        for item in items:
            if province_id_from_name(item.get("local_province_name")) != province_id:
                return False, None, f"extra page {page} admission province mismatch", False
            if iid(item.get("school_id")) != school_id or iid(item.get("year")) != year:
                return False, None, f"extra page {page} school/year mismatch", False
            row = normalize(dataset, item, collection_batch, None)
            if row.get("province_source") != "name":
                return False, None, f"extra page {page} province_source is not name", False
            if dataset == "special" and row.get("province_id") is not None:
                return False, None, f"extra page {page} special has province_id", False
            key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
            page_rows.append(row)
            page_keys.append(key)
        ok, err = _write_extra_page(sdir, page, page_rows, nf, page_keys,
                                    dataset, school_id, year, size, province_id)
        if not ok:
            return False, None, err, False
        total_items += len(page_rows)
        if total_items > nf:
            return False, None, "extra items exceed numFound", False
        if total_items == nf:
            break
        page += 1
    rows, refs, nf2, pages, err = _extra_pages_rows(
        ppdir, sdir, dataset, school_id, year, province_id, size)
    if rows is None:
        return False, None, err or "extra pages incomplete", False
    return True, {"rows": rows, "refs": refs, "nf": nf2,
                  "pages": pages, "size": size}, None, False

def _extra_single_ok(ppdir: Path, dataset: str, school_id: int,
                     year: int, province_id: int) -> tuple[bool, dict | None, str | None]:
    edir = extra_repair_dir(ppdir)
    ps = read_json(edir / "partition.json")
    if not ps or ps.get("status") != "complete":
        return False, ps, "extra partition not complete"
    if not str(ps.get("source") or "").startswith("province-extra-size") \
            or ps.get("dataset") != dataset or iid(ps.get("school_id")) != school_id \
            or iid(ps.get("year")) != year or iid(ps.get("province_id")) != province_id:
        return False, ps, "extra identity/source mismatch"
    size = iid(ps.get("size"))
    if size not in (10, 5):
        return False, ps, "extra size invalid"
    nf = iid(ps.get("num_found"))
    if nf is None or nf <= 0:
        return False, ps, "extra numFound invalid"
    rows_path = edir / "rows.jsonl"
    ev_path = edir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, ps, "extra rows/evidence missing"
    if ps.get("rows_sha256") != _page_file_sha(rows_path) \
            or ps.get("evidence_sha256") != _page_file_sha(ev_path):
        return False, ps, "extra rows/evidence hash mismatch"
    rows = list(read_jsonl(rows_path))
    ev = list(read_jsonl(ev_path))
    if len(rows) != int(ps.get("items") or 0) or len(rows) != nf \
            or len(ev) != len(rows) or int(ps.get("unique") or 0) != len(rows):
        return False, ps, "extra count/unique mismatch"
    size_dir = _extra_size_dir(ppdir, size)
    pages = (nf + size - 1) // size
    if int(ps.get("pages") or 0) != pages:
        return False, ps, "extra page count mismatch"
    raw_items_by_page = {}
    for pg in range(1, pages + 1):
        page_rows = read_partition_page_rows(size_dir, pg)
        meta = read_json(page_meta(size_dir, pg))
        expected_len = min(size, nf - (pg - 1) * size)
        if len(page_rows) != expected_len:
            return False, ps, f"extra page {pg} length mismatch"
        if not meta or int(meta.get("page", -1)) != pg \
                or int(meta.get("page_size", -1)) != size \
                or int(meta.get("num_found", -1)) != nf \
                or int(meta.get("items", -1)) != len(page_rows) \
                or int(meta.get("unique", -1)) != len({r.get("dedup_key") or r.get("source_record_id")
                                                         or sha256(canon(r)) for r in page_rows}) \
                or meta.get("repair_province_id") != province_id:
            return False, ps, f"extra page {pg} meta mismatch"
        raw = read_json(_extra_raw_path(size_dir, pg))
        if not raw or raw.get("code") != "0000" \
                or iid(raw.get("page_size")) != size \
                or iid(raw.get("local_province_id")) != province_id \
                or f"page={pg}&" not in str(raw.get("url") or "") \
                or (raw.get("body") or {}).get("data", {}).get("numFound") != nf:
            return False, ps, f"extra raw page {pg} missing/mismatched"
        raw_items = ((raw.get("body") or {}).get("data") or {}).get("item") or []
        if len(raw_items) != len(page_rows):
            return False, ps, f"extra raw page {pg} item count mismatch"
        raw_items_by_page[pg] = raw_items
    ev_by_key = {}
    for item in ev:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, ps, "extra evidence duplicate/missing key"
        ev_by_key[key] = item
    seen = set()
    for row in rows:
        key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
        if key in seen or key not in ev_by_key:
            return False, ps, "extra row/evidence key mismatch"
        seen.add(key)
        if iid(row.get("school_id")) != school_id or iid(row.get("year")) != year \
                or iid(row.get("admission_province_id")) != province_id \
                or row.get("province_source") != "name" \
                or (dataset == "special" and row.get("province_id") is not None):
            return False, ps, "extra row identity/province mismatch"
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, ps, "extra evidence row hash mismatch"
        sources = item.get("sources") or []
        if not sources:
            return False, ps, "extra evidence has no source"
        for src in sources:
            if src.get("which") != "extra" or iid(src.get("size")) != size:
                return False, ps, "extra evidence source malformed"
            pg = iid(src.get("page"))
            idx = iid(src.get("row_index"))
            if pg is None or idx is None:
                return False, ps, "extra evidence source malformed"
            page_rows = read_partition_page_rows(size_dir, pg)
            if idx < 0 or idx >= len(page_rows):
                return False, ps, "extra source row range"
            source_row = page_rows[idx]
            if (source_row.get("dedup_key") or source_row.get("source_record_id")
                    or sha256(canon(source_row))) != src.get("row_key"):
                return False, ps, "extra source row key"
            if _source_value(source_row) != _source_value(row):
                return False, ps, "extra source row value"
            if src.get("file_sha256") != _page_file_sha(_extra_page_path(size_dir, pg)):
                return False, ps, "extra source page hash"
            if src.get("raw_file_sha256") != _page_file_sha(_extra_raw_path(size_dir, pg)):
                return False, ps, "extra source raw hash"
            if src.get("raw_sha256") != sha256(_source_value(source_row)):
                return False, ps, "extra source raw value hash"
            raw_items = raw_items_by_page.get(pg) or []
            if idx >= len(raw_items) \
                    or src.get("raw_sha256") != sha256(canon(raw_items[idx])):
                return False, ps, "extra source raw item hash"
            if int(src.get("num_found") or -1) != nf:
                return False, ps, "extra source numFound"
    return True, ps, None


def _source_ref_with_path(root: Path, base: Path, ref: dict) -> dict:
    out = dict(ref)
    shard = page_shard(base, int(ref["page"]))
    out["path"] = shard.relative_to(root).as_posix()
    return out


def _extra_source_groups(ppdir: Path, dataset: str, school_id: int, year: int,
                         province_id: int, bundles: dict[int, dict]
                         ) -> tuple[list[tuple[dict, dict]] | None, str | None]:
    groups = []
    year_root = ppdir.parent.parent
    nat, _nnf, _npages, nerr = _page_rows_for_repair(
        year_root, dataset, school_id, year, province_id, "national", False)
    if nerr and any(year_root.glob("page-*.jsonl")):
        return None, f"national evidence: {nerr}"
    if not nerr:
        groups.extend((r, _source_ref_with_path(year_root, year_root, ref))
                      for r, ref in nat)
    prov, _pnf, _ppages, perr = _page_rows_for_repair(
        ppdir, dataset, school_id, year, province_id, "province", True)
    if perr:
        if any(ppdir.glob("page-*.jsonl")):
            return None, f"province evidence: {perr}"
    else:
        groups.extend((r, _source_ref_with_path(year_root, ppdir, ref))
                      for r, ref in prov)
    for size in sorted(bundles):
        b = bundles[size]
        groups.extend(zip(b["rows"], b["refs"]))
    return groups, None


def _merge_extra_sources(ppdir: Path, dataset: str, school_id: int, year: int,
                         province_id: int, bundles: dict[int, dict]
                         ) -> tuple[list[dict] | None, list[dict] | None, str | None]:
    groups, err = _extra_source_groups(ppdir, dataset, school_id, year,
                                       province_id, bundles)
    if err:
        return None, None, err
    by_key = {}
    for row, ref in groups:
        key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
        if not key:
            return None, None, "source row has no key"
        if key in by_key:
            if _source_value(by_key[key]["row"]) != _source_value(row):
                return None, None, f"source key {key} has different values"
            by_key[key]["refs"].append(ref)
        else:
            by_key[key] = {"row": row, "refs": [ref]}
    rows = [by_key[k]["row"] for k in sorted(by_key)]
    refs = [by_key[k]["refs"] for k in sorted(by_key)]
    evidence = []
    for row, sources in zip(rows, refs):
        evidence.append({"dedup_key": row.get("dedup_key") or row.get("source_record_id")
                         or sha256(canon(row)),
                         "row_sha256": sha256(canon(row)), "sources": sources})
    return rows, evidence, None


def _finalize_extra_union(ppdir: Path, dataset: str, school_id: int, year: int,
                          province_id: int, rows: list[dict], evidence: list[dict],
                          nf: int, sizes: list[int], old: dict | None = None) -> dict:
    edir = extra_repair_dir(ppdir)
    atomic_jsonl(edir / "rows.jsonl", rows)
    atomic_jsonl(edir / "evidence.jsonl", evidence)
    if old is not None:
        source = f"province-extra-size{old['size']}"
        meta = {
            "dataset": dataset, "school_id": school_id, "year": year,
            "province_id": province_id, "status": "complete", "source": source,
            "size": old["size"], "sizes": [old["size"]],
            "num_found": nf, "items": len(rows), "unique": len(rows),
            "pages": old["pages"],
            "rows_sha256": _page_file_sha(edir / "rows.jsonl"),
            "evidence_sha256": _page_file_sha(edir / "evidence.jsonl"),
            "updated_at_utc": utc_now(),
        }
    else:
        source = "province-extra-" + "+".join(f"size{s}" for s in sizes)
        if len(sizes) == 1:
            source += "+union"
        meta = {
            "dataset": dataset, "school_id": school_id, "year": year,
            "province_id": province_id, "status": "complete", "source": source,
            "sizes": sizes, "num_found": nf, "items": len(rows), "unique": len(rows),
            "rows_sha256": _page_file_sha(edir / "rows.jsonl"),
            "evidence_sha256": _page_file_sha(edir / "evidence.jsonl"),
            "updated_at_utc": utc_now(),
        }
    atomic_json(edir / "partition.json", meta)
    return meta


def _extra_union_ok(ppdir: Path, dataset: str, school_id: int, year: int,
                    province_id: int) -> tuple[bool, dict | None, str | None]:
    edir = extra_repair_dir(ppdir)
    ps = read_json(edir / "partition.json")
    if not ps or ps.get("status") != "complete":
        return False, ps, "extra union not complete"
    sizes = ps.get("sizes") or []
    if not isinstance(sizes, list) or not sizes             or any(iid(s) not in (5, 10, 17, 19) for s in sizes)             or ps.get("dataset") != dataset or iid(ps.get("school_id")) != school_id             or iid(ps.get("year")) != year or iid(ps.get("province_id")) != province_id:
        return False, ps, "extra union identity/sizes"
    nf = iid(ps.get("num_found"))
    if nf is None or nf <= 0:
        return False, ps, "extra union numFound"
    rows_path = edir / "rows.jsonl"
    ev_path = edir / "evidence.jsonl"
    if not rows_path.exists() or not ev_path.exists():
        return False, ps, "extra union rows/evidence missing"
    if ps.get("rows_sha256") != _page_file_sha(rows_path)             or ps.get("evidence_sha256") != _page_file_sha(ev_path):
        return False, ps, "extra union rows/evidence hash"
    rows = list(read_jsonl(rows_path))
    evidence = list(read_jsonl(ev_path))
    if len(rows) != nf or len(evidence) != nf             or int(ps.get("items") or 0) != nf or int(ps.get("unique") or 0) != nf:
        return False, ps, "extra union count/unique"
    ev_by_key = {}
    for item in evidence:
        key = item.get("dedup_key")
        if not key or key in ev_by_key:
            return False, ps, "extra union evidence key"
        ev_by_key[key] = item
    seen = set()
    final_values = {}
    used_pages = {}
    year_root = ppdir.parent.parent
    national_nf = None
    for row in rows:
        key = row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row))
        if key in seen or key not in ev_by_key:
            return False, ps, "extra union row/evidence key"
        seen.add(key)
        final_values[key] = _source_value(row)
        if iid(row.get("school_id")) != school_id or iid(row.get("year")) != year                 or iid(row.get("admission_province_id")) != province_id                 or row.get("province_source") != "name"                 or (dataset == "special" and row.get("province_id") is not None):
            return False, ps, "extra union row identity"
        item = ev_by_key[key]
        if item.get("row_sha256") != sha256(canon(row)):
            return False, ps, "extra union row hash"
        sources = item.get("sources") or []
        if not sources:
            return False, ps, "extra union source missing"
        for src in sources:
            which = src.get("which")
            path = str(src.get("path") or "")
            if which not in ("national", "province", "extra") or not path:
                return False, ps, "extra union source path"
            target = (year_root / path).resolve()
            if not target.is_relative_to(year_root.resolve()) \
                    or not target.exists() or is_temp_path(target):
                return False, ps, "extra union source missing"
            page_rows = list(read_jsonl(target))
            pg = iid(src.get("page"))
            idx = iid(src.get("row_index"))
            if pg is None or idx is None or idx < 0 or idx >= len(page_rows):
                return False, ps, "extra union source page/index"
            if src.get("file_sha256") != _page_file_sha(target):
                return False, ps, "extra union source page hash"
            expected_nf = nf
            if which == "national":
                if national_nf is None:
                    national_ps = read_json(year_root / "partition.json")
                    national_nf = iid((national_ps or {}).get("num_found"))
                    if national_nf is None or national_nf <= 0:
                        return False, ps, "extra union national numFound"
                expected_nf = national_nf
            meta = read_json(target.parent / f"page-{pg:04d}.meta.json")
            if not meta or iid(meta.get("num_found")) != expected_nf:
                return False, ps, "extra union source page meta numFound"
            source_row = page_rows[idx]
            if (source_row.get("dedup_key") or source_row.get("source_record_id")
                    or sha256(canon(source_row))) != src.get("row_key"):
                return False, ps, "extra union source row key"
            if _source_value(source_row) != _source_value(row):
                return False, ps, "extra union source row value"
            if src.get("raw_sha256") != sha256(_source_value(source_row)):
                return False, ps, "extra union source raw value"
            if which == "extra":
                if iid(src.get("size")) not in sizes:
                    return False, ps, "extra union size"
                raw_path = str(src.get("raw_path") or "")
                if not raw_path:
                    return False, ps, "extra union raw path"
                raw_target = (year_root / raw_path).resolve()
                if not raw_target.is_relative_to(year_root.resolve()) \
                        or not raw_target.exists() or is_temp_path(raw_target):
                    return False, ps, "extra union raw missing"
                if src.get("raw_file_sha256") != _page_file_sha(raw_target):
                    return False, ps, "extra union raw hash"
                raw = read_json(raw_target)
                raw_items = ((raw or {}).get("body") or {}).get("data", {}).get("item") or []
                raw_data = ((raw or {}).get("body") or {}).get("data") or {}
                if iid(raw_data.get("numFound")) != expected_nf:
                    return False, ps, "extra union raw numFound"
                if idx >= len(raw_items)                         or src.get("raw_sha256") != sha256(canon(raw_items[idx])):
                    return False, ps, "extra union raw item"
            if int(src.get("num_found") or -1) != expected_nf:
                return False, ps, "extra union source numFound"
            used_pages[(which, target, pg)] = which
    # Every row in each evidence page that belongs to this province must be
    # represented; this detects omissions even when the count happens to fit.
    for which, target, _pg in used_pages:
        for source_row in read_jsonl(target):
            aid = iid(source_row.get("admission_province_id"))
            if aid != province_id:
                continue
            key = source_row.get("dedup_key") or source_row.get("source_record_id")                 or sha256(canon(source_row))
            if key not in seen:
                return False, ps, "extra union omission"
            if final_values.get(key) != _source_value(source_row):
                return False, ps, "extra union omission value"
    return True, ps, None


def _extra_province_ok(ppdir: Path, dataset: str, school_id: int,
                       year: int, province_id: int) -> tuple[bool, dict | None, str | None]:
    ps = read_json(extra_repair_dir(ppdir) / "partition.json")
    if isinstance(ps, dict) and "+" in str(ps.get("source") or ""):
        return _extra_union_ok(ppdir, dataset, school_id, year, province_id)
    return _extra_single_ok(ppdir, dataset, school_id, year, province_id)


def build_extra_repair(client: Client, ppdir: Path, dataset: str, school_id: int,
                       year: int, province_id: int,
                       max_pages: int,
                       collection_batch: str | None = None) -> tuple[bool, dict | None, str | None]:
    """Bounded extra evidence: size10, then size19, then size17 if needed.

    Each page sequence is kept even when it contains duplicates. A final union
    of national + province + all sizeN evidence is accepted only when every
    shared key has one value and the union is exactly numFound. Existing raw
    pages are reused, never re-requested; 1090 falls back to the original size5.
    """
    ok, meta, err = _extra_province_ok(ppdir, dataset, school_id, year, province_id)
    if ok:
        return True, meta, None
    nf = None
    bundles: dict[int, dict] = {}
    last_err = None
    for size in (10, 19, 17):
        ok, bundle, err, is_1090 = _try_extra_size(
            client, ppdir, dataset, school_id, year, province_id, size,
            max_pages, collection_batch)
        if is_1090:
            last_err = err
            if 5 not in bundles:
                ok5, b5, e5, is5 = _try_extra_size(
                    client, ppdir, dataset, school_id, year, province_id, 5,
                    max_pages, collection_batch)
                if not ok5:
                    return False, b5, e5 or "API 1090 persists at size=5"
                bundles[5] = b5
        elif not ok:
            return False, bundle, err
        else:
            bundles[size] = bundle
            nf = int(bundle.get("nf") or nf or 0)
        if not bundles:
            return False, None, last_err or "extra evidence unavailable"
        rows, evidence, merr = _merge_extra_sources(
            ppdir, dataset, school_id, year, province_id, bundles)
        if merr:
            return False, None, merr
        nf = int(nf or (bundles[sorted(bundles)[0]].get("nf") or 0))
        if len(rows) > nf:
            return False, None, f"extra union has {len(rows)} keys > numFound {nf}"
        if len(rows) == nf:
            # Preserve the old single-size layout/evidence exactly when one
            # page sequence is independently complete and consistent.
            if len(bundles) == 1:
                only_size = next(iter(bundles))
                only = bundles[only_size]
                if len({(r.get("dedup_key") or r.get("source_record_id")
                         or sha256(canon(r))) for r in only["rows"]}) == nf:
                    only_ev = []
                    for row, sources in zip(only["rows"], only["refs"]):
                        only_ev.append({
                            "dedup_key": row.get("dedup_key") or row.get("source_record_id")
                            or sha256(canon(row)),
                            "row_sha256": sha256(canon(row)), "sources": [sources],
                        })
                    old = {"size": only_size, "pages": only["pages"]}
                    return True, _finalize_extra_union(
                        ppdir, dataset, school_id, year, province_id,
                        only["rows"], only_ev, nf, [only_size], old), None
            return True, _finalize_extra_union(
                ppdir, dataset, school_id, year, province_id, rows, evidence, nf,
                sorted(bundles)), None
        # Still missing: try the next boundary only when the current page set
        # was complete (1090 is handled by size5 above).
    return False, None, last_err or (
        f"extra union unique {len(rows) if 'rows' in locals() else 0} < numFound {nf or 0}")


def repair_province_rows_path(pdir: Path, province_id: int, psum: dict | None) -> Path:
    ppdir = repair_province_dir(pdir, province_id)
    if psum and psum.get("source") == "national+province-pages":
        return secondary_repair_dir(ppdir) / "rows.jsonl"
    if psum and str(psum.get("source") or "").startswith("province-extra-size"):
        return extra_repair_dir(ppdir) / "rows.jsonl"
    return ppdir / "rows.jsonl"


def _normal_repair_province_ok(ppdir: Path, dataset: str, school_id: int, year: int,
                               province_id: int) -> tuple[bool, dict | None, str | None]:
    psum = read_json(ppdir / "partition.json")
    if not psum or psum.get("status") not in ("complete", "empty"):
        return False, psum, "province partition not complete/empty"
    pages = load_pages(ppdir)
    if not pages_consistent(pages):
        return False, psum, "province pages inconsistent"
    # load_pages may rebuild a meta after a crash; a valid repair must have
    # explicit page metas carrying the target province.
    for pg, meta in pages.items():
        if meta.get("repair_province_id") != province_id:
            return False, psum, f"page {pg} province mismatch"
        if iid(meta.get("num_found")) != iid(psum.get("num_found")):
            return False, psum, f"page {pg} numFound mismatch"
    rows_path = ppdir / "rows.jsonl"
    if not rows_path.exists():
        return False, psum, "rows.jsonl missing"
    rows = list(read_jsonl(rows_path))
    if len(rows) != int(psum.get("items") or 0):
        return False, psum, "rows.jsonl length mismatch"
    keys = set()
    for row in rows:
        if row.get("dataset") != dataset or iid(row.get("school_id")) != school_id \
                or iid(row.get("year")) != year:
            return False, psum, "school/year/dataset mismatch"
        if iid(row.get("admission_province_id")) != province_id:
            return False, psum, "province name/name mapping mismatch"
        if row.get("province_source") != "name":
            return False, psum, "province_source is not name"
        if dataset == "special" and row.get("province_id") is not None:
            return False, psum, "special has province_id"
        keys.add(row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row)))
    if len(keys) != int(psum.get("unique") or 0):
        return False, psum, "province unique mismatch"
    return True, psum, None


def _repair_province_ok(ppdir: Path, dataset: str, school_id: int, year: int,
                        province_id: int) -> tuple[bool, dict | None, str | None]:
    ok, psum, err = _normal_repair_province_ok(ppdir, dataset, school_id, year, province_id)
    if ok:
        return True, psum, None
    sdir = secondary_repair_dir(ppdir)
    if sdir.exists():
        ok2, ssum, serr = _secondary_province_ok(sdir, dataset, school_id, year, province_id)
        if ok2:
            return True, ssum, None
        if extra_repair_dir(ppdir).exists():
            return _extra_province_ok(ppdir, dataset, school_id, year, province_id)
        return False, ssum, serr
    if extra_repair_dir(ppdir).exists():
        return _extra_province_ok(ppdir, dataset, school_id, year, province_id)
    return False, psum, err


def _fetch_repair_province(client: Client, root: Path, pdir: Path, dataset: str,
                           school_id: int, year: int, province_id: int,
                           args) -> tuple[bool, dict | None, str | None]:
    ppdir = repair_province_dir(pdir, province_id)
    ok, psum, _ = _repair_province_ok(ppdir, dataset, school_id, year, province_id)
    if ok:
        return True, psum, None
    _repair_clear_province(ppdir)
    ppdir.mkdir(parents=True, exist_ok=True)
    page = 1
    last_num = None
    try:
        while page <= args.max_pages:
            rec = fetch_page(client, root, dataset, school_id, year, page,
                             args.resume, local_province_id=province_id)
            data = (rec.get("body") or {}).get("data") or {}
            items = data.get("item") or []
            nf = data.get("numFound")
            if nf is not None:
                if last_num is not None and int(nf) != last_num:
                    raise ApiError(f"province {province_id} numFound changed "
                                   f"{last_num}->{nf} page {page}")
                last_num = int(nf)
            # Validate enough before writing; a wrong province must not be
            # silently accepted as a repaired row.
            for item in items:
                got = province_id_from_name(item.get("local_province_name"))
                if got != province_id:
                    raise ApiError(f"province {province_id} response contains "
                                   f"local_province_name={item.get('local_province_name')!r}")
                if iid(item.get("school_id")) != school_id or iid(item.get("year")) != year:
                    raise ApiError(f"province {province_id} school/year mismatch")
            keys = [row_key(dataset, item) for item in items]
            rows = [normalize(dataset, item, args.batch, None) for item in items]
            write_page(ppdir, page, rows, int(nf or last_num or 0), keys, dataset,
                       school_id, year, rec.get("from_cache", False),
                       int(rec.get("page_size") or PAGE_SIZE),
                       rec.get("source_urls") or [], repair_province_id=province_id)
            if not items:
                break
            size_used = int(rec.get("logical_page_size") or PAGE_SIZE)
            if last_num and page * size_used >= last_num:
                break
            page += 1
        psum = write_partition_summary(ppdir, dataset, school_id, year,
                                        load_pages(ppdir), "complete")
        if psum["status"] not in ("complete", "empty"):
            ok2, ssum, serr = build_secondary_repair(
                ppdir, dataset, school_id, year, province_id)
            if ok2:
                return True, ssum, None
            if getattr(args, "repair_one", False) and extra_repair_eligible(
                    ppdir, dataset, school_id, year, province_id):
                ok3, esum, eerr = build_extra_repair(
                    client, ppdir, dataset, school_id, year, province_id,
                    args.max_pages, getattr(args, "batch", None))
                if ok3:
                    return True, esum, None
                return False, psum, f"province partition {psum['status']}: {serr or ''}; extra: {eerr or ''}".strip()
            return False, psum, f"province partition {psum['status']}: {serr or ''}".strip()
        build_rows_file(ppdir, load_pages(ppdir))
        ok, psum, err = _repair_province_ok(ppdir, dataset, school_id, year, province_id)
        if not ok:
            ok2, ssum, serr = build_secondary_repair(
                ppdir, dataset, school_id, year, province_id)
            if ok2:
                return True, ssum, None
            if getattr(args, "repair_one", False) and extra_repair_eligible(
                    ppdir, dataset, school_id, year, province_id):
                ok3, esum, eerr = build_extra_repair(
                    client, ppdir, dataset, school_id, year, province_id,
                    args.max_pages, getattr(args, "batch", None))
                if ok3:
                    return True, esum, None
                return False, psum, f"{err}; secondary: {serr or 'not built'}; extra: {eerr or ''}"
            return False, psum, f"{err}; secondary: {serr or 'not built'}"
        return ok, psum, err
    except AccessDenied:
        raise
    except Exception as e:  # noqa: BLE001
        write_partition_summary(ppdir, dataset, school_id, year,
                                load_pages(ppdir), "partial", str(e))
        return False, None, str(e)


def validate_repair_set(pdir: Path, dataset: str, school_id: int, year: int,
                        national_num_found: int) -> tuple[bool, dict | None, str | None]:
    """Strictly validate all 31 province-filtered partitions and the union."""
    rdir = repair_dir(pdir)
    rmeta = read_json(rdir / "repair.json")
    if not rmeta or rmeta.get("status") != "complete":
        return False, rmeta, "repair.json not complete"
    if rmeta.get("dataset") != dataset or iid(rmeta.get("school_id")) != school_id \
            or iid(rmeta.get("year")) != year:
        return False, rmeta, "repair identity mismatch"
    if iid(rmeta.get("original_num_found")) != national_num_found:
        return False, rmeta, "repair original numFound mismatch"
    all_keys = set()
    sum_unique = 0
    total_items = 0
    pids = sorted(PROVINCES)
    for pid in pids:
        ppdir = repair_province_dir(pdir, pid)
        ok, psum, err = _repair_province_ok(ppdir, dataset, school_id, year, pid)
        if not ok:
            return False, rmeta, f"province {pid}: {err}"
        rows = list(read_jsonl(repair_province_rows_path(pdir, pid, psum)))
        for row in rows:
            all_keys.add(row.get("dedup_key") or row.get("source_record_id") or sha256(canon(row)))
        sum_unique += int(psum.get("unique") or 0)
        total_items += int(psum.get("items") or 0)
    if rmeta.get("province_count") != len(pids):
        return False, rmeta, "repair province_count mismatch"
    if len(all_keys) != national_num_found:
        return False, rmeta, f"repair union unique {len(all_keys)} != {national_num_found}"
    if sum_unique != national_num_found:
        return False, rmeta, f"repair sum unique {sum_unique} != {national_num_found}"
    if total_items != national_num_found:
        return False, rmeta, f"repair items {total_items} != {national_num_found}"
    if int(rmeta.get("unique") or -1) != national_num_found:
        return False, rmeta, "repair.json unique mismatch"
    # The combined rows must be exactly the province rows in code order.
    expected = bytearray()
    for pid in pids:
        ppdir = repair_province_dir(pdir, pid)
        _ok, psum, _err = _repair_province_ok(ppdir, dataset, school_id, year, pid)
        rp = repair_province_rows_path(pdir, pid, psum)
        if not rp.exists():
            return False, rmeta, f"province {pid} rows missing"
        expected.extend(rp.read_bytes())
    rows_path = rdir / "rows.jsonl"
    if not rows_path.exists() or rows_path.read_bytes() != bytes(expected):
        return False, rmeta, "repair/rows.jsonl is not the province concatenation"
    return True, rmeta, None


def repair_partition(client: Client, root: Path, pdir: Path, dataset: str,
                     school_id: int, year: int, national_num_found: int,
                     args) -> tuple[bool, dict | None, str | None]:
    """Re-fetch a national unstable partition through 31 province filters.

    Original national pages/cache are never overwritten. A successful repair
    writes repair/province-<code>/ shards and repair/rows.jsonl; the original
    partition.json remains unstable as evidence.
    """
    if national_num_found <= 0:
        return False, None, "national numFound is zero/unknown"
    rdir = repair_dir(pdir)
    rdir.mkdir(parents=True, exist_ok=True)
    # A completed repair is immutable: resume must not rewrite it or hit the
    # network again.
    ok0, rmeta0, _err0 = validate_repair_set(
        pdir, dataset, school_id, year, national_num_found)
    if ok0:
        return True, rmeta0, None
    province_ps = {}
    for pid in sorted(PROVINCES):
        ok, psum, err = _fetch_repair_province(client, root, pdir, dataset,
                                               school_id, year, pid, args)
        if not ok:
            meta = {
                "dataset": dataset, "school_id": school_id, "year": year,
                "status": "unstable", "source": "local_province_id",
                "original_num_found": national_num_found,
                "failed_province_id": pid, "error": err,
                "secondary_provinces": sorted(
                    p for p, s in province_ps.items()
                    if (s or {}).get("source") == "national+province-pages"),
                "extra_provinces": sorted(
                    p for p, s in province_ps.items()
                    if str((s or {}).get("source") or "").startswith("province-extra-size")),
                "updated_at_utc": utc_now(),
            }
            atomic_json(rdir / "repair.json", meta)
            return False, meta, err
        province_ps[pid] = psum
    # concatenate only after all 31 province partitions are stable
    tmp = rdir / "rows.jsonl.tmp"
    n = 0
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for pid in sorted(PROVINCES):
            rp = repair_province_rows_path(pdir, pid, province_ps.get(pid))
            with open(rp, "r", encoding="utf-8") as src:
                for line in src:
                    f.write(line)
                    n += 1
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, rdir / "rows.jsonl")
    secondary = sorted(p for p, s in province_ps.items()
                       if (s or {}).get("source") == "national+province-pages")
    extra = sorted(p for p, s in province_ps.items()
                   if str((s or {}).get("source") or "").startswith("province-extra-size"))
    meta = {
        "dataset": dataset, "school_id": school_id, "year": year,
        "status": "complete", "source": "local_province_id",
        "original_num_found": national_num_found,
        "province_count": len(PROVINCES),
        "secondary_provinces": secondary,
        "extra_provinces": extra,
        "unique": n, "items": n,
        "updated_at_utc": utc_now(),
    }
    atomic_json(rdir / "repair.json", meta)
    ok, meta, err = validate_repair_set(pdir, dataset, school_id, year, national_num_found)
    if not ok:
        meta = dict(meta or {})
        meta.update({"status": "unstable", "error": err,
                     "original_num_found": national_num_found,
                     "updated_at_utc": utc_now()})
        atomic_json(rdir / "repair.json", meta)
        return False, meta, err
    return True, meta, None


def rows_to_csv(path: Path, rows_path: Path) -> int:
    cols = [
        "dataset", "record_type", "collection_batch", "school_id", "school_title",
        "province_id", "school_province", "admission_province_id", "admission_province",
        "province_source", "campus", "campus_text", "year", "batch_id", "batch_name",
        "subject_category", "admission_type", "special_group", "group_status",
        "group_name", "group_subject", "major_code", "major_name", "major_spe_id",
        "major_special_id", "line_type", "score_min", "score_min_status",
        "score_min_display", "rank_min", "rank_min_status", "rank_min_display",
        "score_average", "score_average_status", "score_average_display",
        "score_max", "score_max_status", "score_max_display",
        "score_filing", "score_filing_status", "score_filing_display",
        "score_proscore", "score_proscore_status", "score_proscore_display",
        "plan_count", "plan_count_status", "plan_count_display",
        "admissions_display", "diff", "diff_status", "diff_display",
        "source_record_id", "business_key",
    ]
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for row in read_jsonl(rows_path):
            w.writerow(row)
            n += 1
    os.replace(tmp, path)
    return n


class StatusWriter:
    """Local-only gaokao v1 events. No dataset/province extras. No sending."""

    def __init__(self, path: Path):
        self.path = path
        self.seen = set()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            for e in read_jsonl(self.path):
                if e.get("id"):
                    self.seen.add(e["id"])

    def emit(self, kind: str, stable_id: str, at: int, **kw) -> bool:
        payload = {"v": 1, "module": "gaokao", "id": sha256(stable_id),
                   "at": int(at), "kind": kind}
        payload.update(kw)
        if kind == "heartbeat":
            payload = {k: payload[k] for k in ("v", "module", "id", "at", "kind", "active", "backlog")}
        elif kind == "task":
            payload = {k: payload[k] for k in ("v", "module", "id", "at", "kind", "ok")}
        elif kind == "output":
            payload = {k: payload[k] for k in ("v", "module", "id", "at", "kind", "action", "count")}
        if payload["id"] in self.seen:
            return False
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(line.encode("utf-8")) > 1024:
            return False
        append_jsonl(self.path, payload)
        self.seen.add(payload["id"])
        return True


def update_summary(summary_path: Path, patch: dict) -> None:
    cur = read_json(summary_path, {}) or {}
    cur.update(patch)
    cur["updated_at_utc"] = utc_now()
    atomic_json(summary_path, cur)


def run_full(args) -> int:
    root = Path(args.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    batch_dir = root / "batches" / args.batch
    batch_dir.mkdir(parents=True, exist_ok=True)
    state_dir = batch_dir / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)

    schools = load_schools(Path(args.school_csv))
    if args.schools:
        want = {int(x) for x in args.schools.split(",") if x.strip().isdigit()}
        schools = [s for s in schools if s["school_id"] in want]
    if args.limit:
        schools = schools[:args.limit]
    if not schools:
        raise SystemExit("no schools selected")

    selected_ids = [s["school_id"] for s in schools]
    selected_ids_sha = sha256(",".join(str(x) for x in selected_ids))

    years = parse_years(args.years)
    datasets = ["province", "special"] if args.datasets == "both" else [args.datasets]

    manifest_path = batch_dir / "manifest.json"
    old = read_json(manifest_path)
    if old and not args.resume:
        raise SystemExit(f"batch exists: {batch_dir}; use --resume or a new --batch")
    if old and args.resume:
        if (old.get("api") or {}).get("sort_mode") != "none" or old.get("school_csv_sha256") != hashlib.sha256(Path(args.school_csv).read_bytes()).hexdigest():
            raise SystemExit("resume mismatch: sort mode or school csv changed")
        if old.get("years") != years or old.get("datasets") != datasets:
            raise SystemExit("resume mismatch: years/datasets changed")
        if old.get("school_count") != len(schools):
            raise SystemExit("resume mismatch: selected school count changed")
        if old.get("selected_school_ids_sha256") and old["selected_school_ids_sha256"] != selected_ids_sha:
            raise SystemExit("resume mismatch: selected school ids changed")

    manifest = {
        "version": args.batch,
        "kind": "gaokao-cn-full",
        "source": "gaokao.cn (中国教育在线 / 掌上高考)",
        "source_note": "第三方聚合；不是省级考试院官方投档线，不与官方批次混同",
        "api": {"base": API, "uris": URIS, "page_size": PAGE_SIZE,
                "sort_mode": "none", "province_filter": None},
        "school_csv": str(Path(args.school_csv).resolve()),
        "school_csv_sha256": hashlib.sha256(Path(args.school_csv).read_bytes()).hexdigest(),
        "selected_school_ids_sha256": selected_ids_sha,
        "school_count": len(schools),
        "years": years,
        "datasets": datasets,
        "layout": "parts/<dataset>/school-<id>/year-<year>/page-*.jsonl; unstable repair in repair/province-<pid>/",
        "policy": "public GET only; cached; rate-limited; resume per page; no login; no bypass",
        "started_at_utc": (old.get("started_at_utc") if old else None) or utc_now(),
    }
    if old:
        manifest["resumed_at_utc"] = utc_now()
        # Old manifests did not have selection hash; keep them resumable.
        if old.get("selected_school_ids_sha256"):
            manifest["selected_school_ids_sha256"] = old["selected_school_ids_sha256"]
    atomic_json(manifest_path, manifest)

    status = StatusWriter(reports / "status-events.jsonl")
    now = int(time.time())
    status.emit("heartbeat", f"{args.batch}:heartbeat:active1", now,
                active=1, backlog=len(schools) * len(years) * len(datasets))

    client = Client(args.delay, args.jitter, args.timeout, args.retry)
    summary_path = batch_dir / "summary.json"
    total_parts = len(schools) * len(years) * len(datasets)
    done_parts = 0
    update_summary(summary_path, {
        "batch": args.batch, "status": "running", "schools": len(schools),
        "years": years, "datasets": datasets, "pages": 0, "parts_done": 0,
        "parts_total": total_parts, "rows": 0,
    })

    failures = 0
    blocked = False

    def repair_now(psum: dict, pdir: Path, dataset: str, sid: int, year: int) -> bool:
        """Repair a just-discovered national unstable partition immediately.

        This is the same path as the next --resume would take; it is not gated
        on the partition having existed at process start. Returns True only
        when a complete, strictly validated repair is on disk.
        """
        nonlocal failures, done_parts, blocked
        national_nf = int(psum.get("num_found") or 0)
        ok, rmeta, rerr = validate_repair_set(pdir, dataset, sid, year, national_nf)
        if ok:
            done_parts += 1
            return True
        if not getattr(args, "repair_unstable", False):
            failures += 1
            append_jsonl(reports / "failures.jsonl", {
                "dataset": dataset, "school_id": sid, "year": year,
                "status": "unstable", "error": rerr or "national unstable",
                "repair": False, "at": utc_now()})
            return False
        try:
            ok, rmeta, rerr = repair_partition(
                client, root, pdir, dataset, sid, year, national_nf, args)
        except AccessDenied as e:
            blocked = True
            append_jsonl(reports / "failures.jsonl", {
                "dataset": dataset, "school_id": sid, "year": year,
                "status": "blocked", "error": str(e), "at": utc_now()})
            update_summary(summary_path, {"status": "blocked", "last_error": str(e)})
            return False
        except Exception as e:  # noqa: BLE001
            ok, rmeta, rerr = False, None, str(e)
        if ok:
            done_parts += 1
            if int(rmeta.get("unique") or 0) > 0:
                now = int(time.time())
                status.emit("output",
                            f"{args.batch}:{dataset}:{sid}:{year}:complete:{rmeta['unique']}",
                            now, action="added", count=rmeta["unique"])
            update_summary(summary_path, {"parts_done": done_parts,
                                          "parts_total": total_parts})
            return True
        failures += 1
        append_jsonl(reports / "failures.jsonl", {
            "dataset": dataset, "school_id": sid, "year": year,
            "status": "unstable", "error": rerr or "repair failed",
            "repair": True, "at": utc_now()})
        return False

    for year in years:
        for school in schools:
            for dataset in datasets:
                sid = school["school_id"]
                pdir = partition_dir(batch_dir, dataset, sid, year)
                psum_path = pdir / "partition.json"
                psum = read_json(psum_path)
                pages = load_pages(pdir)
                if psum and psum.get("status") in ("complete", "empty") and pages_consistent(pages):
                    if not (pdir / "rows.jsonl").exists():
                        build_rows_file(pdir, pages)
                    done_parts += 1
                    continue

                # A national unstable partition is never silently re-fetched as
                # if it were complete. It can only be repaired through the 31
                # province-filtered shards, and only with --repair-unstable.
                if psum and psum.get("status") == "unstable":
                    repair_now(psum, pdir, dataset, sid, year)
                    if blocked:
                        break
                    continue

                if not pages and pdir.exists():
                    # remove only our own stale temp files
                    for tmp in pdir.glob("*.tmp"):
                        try:
                            tmp.unlink()
                        except OSError:
                            pass
                page = 1
                while page in pages:
                    page += 1
                num_found = None
                for pg in sorted(pages):
                    nf = pages[pg].get("num_found")
                    if nf is not None:
                        num_found = int(nf)
                        break
                last_num = num_found
                # If every page is already on disk and the count is satisfied,
                # do not fetch an extra empty page; finalize from the original pages.
                existing_items = sum(int(pages[p].get("items") or 0) for p in pages)
                if pages and last_num and existing_items >= last_num:
                    psum = write_partition_summary(pdir, dataset, sid, year, pages, "complete")
                    if psum["status"] == "unstable":
                        repair_now(psum, pdir, dataset, sid, year)
                        if blocked:
                            break
                        update_summary(summary_path, {"parts_done": done_parts,
                                                      "parts_total": total_parts})
                        continue
                    if psum["status"] == "partial":
                        failures += 1
                        append_jsonl(reports / "failures.jsonl", psum)
                    build_rows_file(pdir, pages)
                    if psum["status"] in ("complete", "empty"):
                        done_parts += 1
                    if psum["status"] == "complete" and psum["unique"] > 0:
                        now = int(time.time())
                        status.emit("output",
                                    f"{args.batch}:{dataset}:{sid}:{year}:complete:{psum['unique']}",
                                    now, action="added", count=psum["unique"])
                    update_summary(summary_path, {"parts_done": done_parts,
                                                  "parts_total": total_parts})
                    continue
                try:
                    while page <= args.max_pages:
                        rec = fetch_page(client, root, dataset, sid, year, page, args.resume)
                        data = (rec.get("body") or {}).get("data") or {}
                        items = data.get("item") or []
                        nf = data.get("numFound")
                        if nf is not None:
                            if last_num is not None and int(nf) != last_num:
                                raise ApiError(f"numFound changed {last_num}->{nf} page {page}")
                            last_num = int(nf)
                        keys = [row_key(dataset, item) for item in items]
                        rows = [normalize(dataset, item, args.batch, school.get("title")) for item in items]
                        meta = write_page(pdir, page, rows, int(nf or last_num or 0),
                                          keys, dataset, sid, year, rec.get("from_cache", False),
                                          int(rec.get("page_size") or PAGE_SIZE),
                                          rec.get("source_urls") or [])
                        pages[page] = meta
                        append_jsonl(state_dir / "pages.jsonl", {
                            "dataset": dataset, "school_id": sid, "year": year,
                            "page": page, "num_found": meta["num_found"],
                            "items": meta["items"], "unique": meta["unique"],
                            "at": utc_now(),
                        })
                        update_summary(summary_path, {
                            "pages": int((read_json(summary_path, {}) or {}).get("pages", 0)) + 1,
                            "rows": int((read_json(summary_path, {}) or {}).get("rows", 0)) + len(rows),
                            "last": {"dataset": dataset, "school_id": sid, "year": year, "page": page},
                        })
                        if not items:
                            break
                        size_used = int(rec.get("logical_page_size") or PAGE_SIZE)
                        if last_num and page * size_used >= last_num:
                            break
                        page += 1
                    # end pages
                    psum = write_partition_summary(pdir, dataset, sid, year, pages, "complete")
                    if psum["status"] == "unstable":
                        repair_now(psum, pdir, dataset, sid, year)
                        if blocked:
                            break
                        update_summary(summary_path, {"parts_done": done_parts,
                                                      "parts_total": total_parts})
                        continue
                    if psum["status"] == "partial":
                        failures += 1
                        append_jsonl(reports / "failures.jsonl", psum)
                    build_rows_file(pdir, pages)
                    if psum["status"] in ("complete", "empty"):
                        done_parts += 1
                    if psum["status"] == "complete" and psum["unique"] > 0:
                        now = int(time.time())
                        status.emit("output",
                                    f"{args.batch}:{dataset}:{sid}:{year}:complete:{psum['unique']}",
                                    now, action="added", count=psum["unique"])
                    update_summary(summary_path, {"parts_done": done_parts,
                                                  "parts_total": total_parts})
                except AccessDenied as e:
                    blocked = True
                    append_jsonl(reports / "failures.jsonl", {
                        "dataset": dataset, "school_id": sid, "year": year,
                        "status": "blocked", "error": str(e), "at": utc_now()})
                    update_summary(summary_path, {"status": "blocked", "last_error": str(e)})
                    break
                except Exception as e:  # noqa: BLE001
                    failures += 1
                    append_jsonl(reports / "failures.jsonl", {
                        "dataset": dataset, "school_id": sid, "year": year,
                        "status": "error", "error": str(e), "at": utc_now()})
                    write_partition_summary(pdir, dataset, sid, year, pages, "partial", str(e))
                    update_summary(summary_path, {"last_error": str(e)})
                    continue
            if blocked:
                break
        if blocked:
            break

    # combine only verified completed/empty partitions; unstable and partial
    # partitions are never promoted into the final aggregate.
    counts = {}
    for dataset in datasets:
        out = batch_dir / f"{dataset}.jsonl"
        tmp = out.with_suffix(".jsonl.tmp")
        n = 0
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            for ppath in sorted((batch_dir / "parts" / dataset).glob("school-*/year-*/partition.json")):
                psum = read_json(ppath)
                if not psum:
                    continue
                pdir = ppath.parent
                if psum.get("status") in ("complete", "empty"):
                    pages = load_pages(pdir)
                    if not pages_consistent(pages):
                        continue
                    rows_path = pdir / "rows.jsonl"
                elif psum.get("status") == "unstable":
                    national_nf = int(psum.get("num_found") or 0)
                    ok, _rmeta, _rerr = validate_repair_set(
                        pdir, dataset,
                        int(pdir.parent.name.replace("school-", "")),
                        int(pdir.name.replace("year-", "")), national_nf)
                    if not ok:
                        continue
                    rows_path = repair_dir(pdir) / "rows.jsonl"
                else:
                    continue
                if not rows_path.exists() or rows_path.stat().st_size == 0:
                    if psum.get("status") == "empty":
                        continue
                    continue
                with open(rows_path, "r", encoding="utf-8") as src:
                    for line in src:
                        f.write(line)
                        n += 1
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
        rows_to_csv(batch_dir / f"{dataset}.csv", out)
        counts[dataset] = n

    final_status = "blocked" if blocked else (
        "partial" if failures or done_parts != total_parts else "complete")
    update_summary(summary_path, {
        "status": final_status, "rows": sum(counts.values()),
        "counts": counts, "failures": failures,
        "parts_total": total_parts, "parts_done": done_parts,
        "requests": client.requests,
    })
    now = int(time.time())
    status.emit("task", f"{args.batch}:task:{final_status}", now,
                ok=(final_status == "complete"))
    status.emit("heartbeat", f"{args.batch}:heartbeat:active0", now, active=0,
                backlog=max(0, total_parts - done_parts))
    print(json.dumps({"batch": args.batch, "root": str(root), "counts": counts,
                      "status": final_status, "failures": failures,
                      "requests": client.requests}, ensure_ascii=False, indent=2))
    return 0 if final_status == "complete" else 2


def run_repair_one(args) -> int:
    """Repair one already-persisted unstable partition, without summary writes.

    The caller must ensure the long-running full process will not touch this
    partition. Only repair evidence/cache is written; the original partition
    shards and the batch summary are left untouched.
    """
    if args.school_id is None or args.repair_year is None or not args.one_dataset:
        print("repair-one requires --school-id, --year and --dataset")
        return 2
    root = Path(args.root).resolve()
    batch_dir = root / "batches" / args.batch
    pdir = partition_dir(batch_dir, args.one_dataset, int(args.school_id),
                         int(args.repair_year))
    psum = read_json(pdir / "partition.json")
    if not psum or psum.get("status") != "unstable":
        print(json.dumps({"status": "not_unstable", "partition": str(pdir)},
                         ensure_ascii=False))
        return 2
    national_nf = int(psum.get("num_found") or 0)
    ok, rmeta, err = validate_repair_set(
        pdir, args.one_dataset, int(args.school_id), int(args.repair_year), national_nf)
    if ok:
        print(json.dumps({"status": "already_complete", "partition": str(pdir),
                          "repair": rmeta}, ensure_ascii=False))
        return 0
    args.resume = True
    client = Client(args.delay, args.jitter, args.timeout, args.retry)
    try:
        ok, rmeta, err = repair_partition(
            client, root, pdir, args.one_dataset, int(args.school_id),
            int(args.repair_year), national_nf, args)
    except AccessDenied as e:
        print(json.dumps({"status": "blocked", "error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps({"status": "complete" if ok else "unstable",
                      "partition": str(pdir), "requests": client.requests,
                      "repair": rmeta, "error": err}, ensure_ascii=False, indent=2))
    return 0 if ok else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, help="external independent data/cache/report root")
    ap.add_argument("--school-csv", help="UTF-8 BOM CSV: school_id,title")
    ap.add_argument("--batch", required=True)
    ap.add_argument("--years", default=YEARS_DEFAULT)
    ap.add_argument("--datasets", choices=["province", "special", "both"], default="both")
    ap.add_argument("--schools", help="comma ids subset for verification")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--repair-unstable", action="store_true",
                    help="repair a national unstable partition via 31 local_province_id shards")
    ap.add_argument("--repair-one", action="store_true",
                    help="repair one persisted unstable partition; no summary writes")
    ap.add_argument("--school-id", type=int)
    ap.add_argument("--year", dest="repair_year", type=int)
    ap.add_argument("--dataset", dest="one_dataset", choices=["province", "special"])
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--jitter", type=float, default=0.3)
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--retry", type=int, default=4)
    ap.add_argument("--max-pages", type=int, default=2000)
    args = ap.parse_args()
    if args.repair_one:
        return run_repair_one(args)
    if not args.school_csv:
        raise SystemExit("--school-csv is required for full collection")
    return run_full(args)


if __name__ == "__main__":
    sys.exit(main())

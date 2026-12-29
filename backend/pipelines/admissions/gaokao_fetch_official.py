"""Fetch officially published admission-score documents with provenance evidence.

Read-only, low-volume GET against public provincial exam-authority pages.
Refuses to download when robots.txt disallows the path or when the response is
not 200. Never logs in, never bypasses access control, never modifies sources.
"""
import hashlib
import json
import sys
import time
import urllib.robotparser
from datetime import datetime, timezone
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
UA = "UniRank-gaokao-research/1.0 (public official data; no automated bulk crawl)"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def robots_decision(session, url):
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(root + "/robots.txt")
    try:
        r = session.get(root + "/robots.txt", timeout=15)
        status = r.status_code
        if status == 200:
            rp.parse(r.text.splitlines())
            allowed = rp.can_fetch(UA, url)
        else:
            allowed = None  # no robots.txt => default allow, but record status
    except Exception as exc:
        status, allowed = "ERR:" + type(exc).__name__, None
    return {"robots_url": root + "/robots.txt", "robots_status": status,
            "robots_can_fetch": allowed}


def fetch_one(session, src, raw_dir):
    rec = {"source_id": src["source_id"], "url": src["url"],
           "province": src["province"], "publisher": src["publisher"],
           "document": src.get("document"), "statistics_year": src.get("statistics_year"),
           "release_year": src.get("release_year"), "page_url": src.get("page_url"),
           "page_date": src.get("page_date"), "license_note": src.get("license_note")}
    rec.update(robots_decision(session, src["url"]))
    if rec["robots_can_fetch"] is False:
        rec["status"] = "blocked-by-robots"
        return rec
    try:
        req_headers = src.get("headers") or {}
        r = session.get(src["url"], timeout=60, stream=True, headers=req_headers)
        rec["http_status"] = r.status_code
        rec["content_type"] = r.headers.get("Content-Type")
        rec["content_length_header"] = r.headers.get("Content-Length")
        rec["final_url"] = r.url
        rec["response_date_header"] = r.headers.get("Date")
        if r.status_code != 200:
            rec["status"] = f"http-{r.status_code}"
            rec["snippet"] = r.text[:300] if "text" in (r.headers.get("Content-Type") or "") else ""
            return rec
        ext = src.get("expected_ext") or Path(urlsplit(src["url"]).path).suffix or ".bin"
        out = raw_dir / f"{src['source_id']}{ext}"
        h = hashlib.sha256()
        with open(out, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                h.update(chunk)
        rec["local_path"] = str(out.relative_to(ROOT)).replace("\\", "/")
        rec["bytes"] = out.stat().st_size
        rec["sha256"] = h.hexdigest()
        magic = {"pdf": b"%PDF", "xlsx": b"PK"}.get(ext.lstrip(".").lower())
        with open(out, "rb") as f:
            head = f.read(8)
        if magic and not head.startswith(magic):
            rec["status"] = "bad-content-magic"
            rec["head_hex"] = head.hex()
        else:
            rec["status"] = "ok"
    except Exception as exc:
        rec["status"] = "error:" + type(exc).__name__
        rec["error"] = str(exc)[:300]
    return rec


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: gaokao_fetch_official.py <sources.json>")
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    version = spec["version"]
    raw_dir = ROOT / "data/gaokao-cn/raw" / version
    raw_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    evidence = {"version": version,
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                "policy": "public official documents only; robots respected; GET only; no login; no bypass; low volume",
                "sources": []}
    for src in spec["sources"]:
        rec = fetch_one(session, src, raw_dir)
        evidence["sources"].append(rec)
        print(f"[{rec['status']}] {src['source_id']} {src['province']} {src.get('statistics_year')}", flush=True)
        time.sleep(0.5)
    out = raw_dir / "fetch_evidence.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("evidence ->", out.relative_to(ROOT))


if __name__ == "__main__":
    main()

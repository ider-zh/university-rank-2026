"""Download official IPEDS per-table data files for item 105.

Source: NCES IPEDS "complete data files" area.  The base URL pattern
(https://nces.ed.gov/ipeds/complete-data-files/<TABLE>.zip) is taken from the
official Data Center "Complete Data Files" page
(https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx); the table names below
(F2324_F1A/F2/F3 = Finance GASB/FASB/for-profit, SFA2324 = Student Financial
Aid) come from the official IPEDS tables dictionary (IPEDS202425Tablesdoc.xlsx,
already imported by item 98).  Each download records URL, HTTP status, byte
size, content-type, last-modified, and SHA-256 into an evidence JSON, so the
per-school values below are traceable to the exact official file.

Run: py -3 backend/pipelines/education/us_edu_ipeds_download.py
Writes ONLY under data/updates/us-edu-item105-ipeds/raw/.
"""

import datetime
import hashlib
import json
import sys
import urllib.request
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-item105-ipeds"
RAW = BASE / "raw"

BASE_URL = "https://nces.ed.gov/ipeds/complete-data-files/"
FILES = {
    # Finance, GASB institutions.
    "F2324_F1A": "Finance GASB (F1A), fiscal year ending 2024",
    # Finance, FASB institutions.
    "F2324_F2": "Finance FASB (F2), fiscal year ending 2024",
    # Finance, for-profit institutions.
    "F2324_F3": "Finance for-profit (F3), fiscal year ending 2024",
    # Student financial aid, academic year 2023-24.
    "SFA2324": "Student Financial Aid, academic year 2023-24",
    # Variable dictionaries (for field calibre verification).
    "F2324_F1A_Dict": "Dictionary for F2324_F1A",
    "F2324_F2_Dict": "Dictionary for F2324_F2",
    "F2324_F3_Dict": "Dictionary for F2324_F3",
    "SFA2324_Dict": "Dictionary for SFA2324",
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    evidence = {"baseUrl": BASE_URL, "downloadedUtc": None, "files": []}
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    evidence["downloadedUtc"] = now

    for table, desc in FILES.items():
        url = BASE_URL + table + ".zip"
        dest = RAW / f"{table}.zip"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = resp.read()
            dest.write_bytes(data)
            entry = {
                "table": table,
                "description": desc,
                "url": url,
                "httpStatus": resp.status,
                "bytes": len(data),
                "contentType": resp.headers.get("Content-Type"),
                "lastModified": resp.headers.get("Last-Modified"),
                "sha256": sha256_file(dest),
                "file": str(dest.relative_to(ROOT)),
            }
            evidence["files"].append(entry)
            print(f"{table}: {resp.status} {len(data)} bytes {entry['sha256'][:16]}...")

    out = BASE / "reports" / "ipeds_download_evidence.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

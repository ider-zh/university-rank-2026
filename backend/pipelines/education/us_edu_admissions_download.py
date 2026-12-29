"""Download official IPEDS per-table data files for item 118 (admissions batch).

Source: NCES IPEDS "complete data files" area.  The base URL pattern
(https://nces.ed.gov/ipeds/complete-data-files/<TABLE>.zip) is taken from the
official Data Center "Complete Data Files" page
(https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx); the table names below
(ADM2024 = Admissions and Test Scores, GR2024 = Graduation Rates 150%,
EF2024D = Fall Enrollment part D) come from the official IPEDS tables
dictionary (IPEDS202425Tablesdoc.xlsx, already imported by item 98) — the
2024-25 provisional release, matching the SFA2324 / F2324 tables item 105 used.

Each download records URL, HTTP status, byte size, content-type, last-modified,
and SHA-256 into an evidence JSON, so the per-school values below are traceable
to the exact official file.

Run: py -3 backend/pipelines/education/us_edu_admissions_download.py
Writes ONLY under data/updates/us-edu-admissions-20261102/raw/.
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
BASE = ROOT / "data/updates/us-edu-admissions-20261102"
RAW = BASE / "raw"

BASE_URL = "https://nces.ed.gov/ipeds/complete-data-files/"
FILES = {
    # Admissions and test scores, Fall 2024 (2024-25 provisional).
    "ADM2024": "Admissions and Test Scores, Fall 2024 (applicants, admissions, SAT/ACT, submission rates)",
    # Graduation Rates 150%, cohort as of August 31 2024.
    "GR2024": "Graduation Rates 150% of normal time, cohort as of August 31 2024",
    # Fall Enrollment part D: entering class, retention rates, cohort.
    "EF2024D": "Fall Enrollment D, Fall 2024 (entering class, retention rates, graduation cohort)",
    # Variable dictionaries (for field calibre verification).
    "ADM2024_Dict": "Dictionary for ADM2024",
    "GR2024_Dict": "Dictionary for GR2024",
    "EF2024D_Dict": "Dictionary for EF2024D",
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

"""One-time low-volume, UA-tagged, robots-respecting retry for blocked provinces.

Never logs in, never bypasses access control, never retries a failed host more
than once in a run. Evidence only; if the page is reachable but the official
document cannot be verified, the province stays in the gap table.
"""
import json
import urllib.robotparser
from datetime import datetime, timezone
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
UA = "UniRank-gaokao-research/1.0 (single polite retry; public official data)"

TARGETS = [
    {"province": "河南", "publisher": "河南省教育考试院", "homepage": "https://www.haeea.cn/",
     "prior_block": "HTTP 412 on homepage"},
    {"province": "湖南", "publisher": "湖南省教育考试院",
     "homepage": "https://jyt.hunan.gov.cn/sjyt/hnsjyksy/", "prior_block": "connection timeout"},
    {"province": "重庆", "publisher": "重庆市教育考试院", "homepage": "https://www.cqksy.cn/",
     "prior_block": "robots.txt HTTP 403"},
]


def retry(session, t):
    rec = {"province": t["province"], "publisher": t["publisher"], "homepage": t["homepage"],
           "prior_block": t["prior_block"], "checked_at_utc": datetime.now(timezone.utc).isoformat()}
    parts = urlsplit(t["homepage"])
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    rec["robots_url"] = robots_url
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(robots_url)
    try:
        rr = session.get(robots_url, timeout=15)
        rec["robots_status"] = rr.status_code
        if rr.status_code == 200:
            rp.parse(rr.text.splitlines())
            rec["robots_can_fetch"] = bool(rp.can_fetch(UA, t["homepage"]))
        else:
            rec["robots_can_fetch"] = None  # cannot read rules => do not assume allow
    except Exception as exc:
        rec["robots_status"] = "ERR:" + type(exc).__name__
        rec["robots_can_fetch"] = None

    if rec["robots_can_fetch"] is False:
        rec["outcome"] = "blocked-by-robots"
        return rec
    if rec["robots_can_fetch"] is None:
        rec["outcome"] = "robots-rules-unavailable-no-fetch"
        return rec
    try:
        r = session.get(t["homepage"], timeout=20)
        rec["http_status"] = r.status_code
        rec["content_type"] = r.headers.get("Content-Type")
        rec["response_date_header"] = r.headers.get("Date")
        rec["final_url"] = r.url
        rec["snippet"] = r.text[:200] if "text" in (r.headers.get("Content-Type") or "") else ""
        rec["outcome"] = "ok-homepage" if r.status_code == 200 else f"http-{r.status_code}"
    except Exception as exc:
        rec["http_status"] = "ERR:" + type(exc).__name__
        rec["error"] = str(exc)[:200]
        rec["outcome"] = "still-unreachable"
    return rec


def main():
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    report = {"checked_at_utc": datetime.now(timezone.utc).isoformat(),
              "policy": "one polite GET per host, explicit UA, robots respected, no login, no bypass, no retry loop",
              "results": []}
    for t in TARGETS:
        rec = retry(session, t)
        report["results"].append(rec)
        print(rec["province"], rec["outcome"], rec.get("robots_status"), rec.get("http_status"), flush=True)
    out = ROOT / "reports/gaokao-cn/evidence/retry_blocked_provinces.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("evidence ->", out.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    main()

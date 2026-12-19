"""Sample records, re-fetch the official source, and verify values against it."""
import importlib.util
import io
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/gaokao-cn"
UA = "UniRank-gaokao-research/1.0 (sample reconciliation; public official data)"


def load_importer():
    spec = importlib.util.spec_from_file_location("gaokao_import", ROOT / "scripts/gaokao_import.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fresh_bytes(src, session):
    headers = src.get("headers") or {}
    r = session.get(src["url"], timeout=60, headers=headers)
    r.raise_for_status()
    return r.content


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else "v1-2026-batch1"
    gi = load_importer()
    vdir = DATA / "versions" / version
    records = [json.loads(x) for x in (vdir / "admission_lines.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    manifest = json.loads((vdir / "manifest.json").read_text(encoding="utf-8"))
    spec = json.loads((DATA / "sources" / f"{version}.json").read_text(encoding="utf-8"))
    srcs = {s["source_id"]: s for s in spec["sources"]}
    by_source = defaultdict(list)
    for r in records:
        by_source[r["source_id"]].append(r)
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    checks = []
    for sid, recs in sorted(by_source.items()):
        src = srcs[sid]
        # deterministic sample: two records well apart in the source
        if len(recs) == 1:
            sample = recs
        else:
            sample = [recs[0], recs[len(recs) // 2], recs[-1]]
        blob = fresh_bytes(src, session)
        tmp = DATA / "raw" / version / ("_reconcile_" + sid + Path(src["url"]).suffix)
        if tmp.suffix not in {".pdf", ".xlsx", ".xls", ".html"}:
            if sid.startswith("zj-"):
                tmp = tmp.with_suffix(".xls")
            else:
                tmp = tmp.with_suffix(".pdf" if sid.startswith(("bj-", "sh-", "js-", "gd-")) else ".xlsx")
        tmp.write_bytes(blob)
        try:
            for rec in sample:
                hit, detail = False, None
                if sid in gi.PDF_LAYOUT:
                    bounds, ht, cre = gi.PDF_LAYOUT[sid]
                    rows = gi.pdf_rows(tmp, bounds, ht, cre, only_page=rec["source_page"])
                    cand = [r for r in rows if r["row"] == rec["source_row"]]
                    if cand:
                        detail = cand[0]["cells"]
                        hit = (detail == rec["raw_row"])
                elif sid.startswith(("he-", "ln-")):
                    import openpyxl
                    wb = openpyxl.load_workbook(tmp, read_only=True, data_only=True)
                    ws = wb[wb.sheetnames[0]]
                    n = 13 if sid.startswith("he-") else 12
                    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                        if i == rec["source_row"]:
                            detail = [str(x) if x is not None else "" for x in row[:n]]
                            hit = detail == rec["raw_row"]
                            break
                    wb.close()
                elif sid.startswith("hi-"):
                    import xlrd
                    book = xlrd.open_workbook(tmp)
                    sh = book.sheet_by_index(0)
                    detail = [str(sh.cell_value(rec["source_row"] - 1, c)) for c in range(4)]
                    hit = detail == rec["raw_row"]
                    book.release_resources()
                elif sid.startswith("sd-") and sid.endswith("-xls"):
                    import xlrd
                    book = xlrd.open_workbook(tmp)
                    sh = book.sheet_by_index(0)
                    detail = [str(sh.cell_value(rec["source_row"] - 1, c)) for c in range(4)]
                    hit = detail == rec["raw_row"]
                    book.release_resources()
                elif sid.startswith("zj-"):
                    import xlrd
                    book = xlrd.open_workbook(tmp)
                    sh = book.sheet_by_index(0)
                    detail = [str(sh.cell_value(rec["source_row"] - 1, c)) for c in range(7)]
                    hit = detail == rec["raw_row"]
                    book.release_resources()
                elif sid.startswith("hlj-"):
                    import openpyxl
                    wb = openpyxl.load_workbook(tmp, read_only=True, data_only=True)
                    ws = wb[wb.sheetnames[0]]
                    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                        if i == rec["source_row"]:
                            detail = [str(x) if x is not None else "" for x in row[:12]]
                            hit = detail == rec["raw_row"]
                            break
                    wb.close()
                elif sid == "gd-2026-province-control-line":
                    text = tmp.read_text(encoding="utf-8")
                    hit = rec["raw_row"][0] in text
                    detail = rec["raw_row"][0]
                checks.append({
                    "source_id": sid, "qid": rec["qid"], "school_name_raw": rec["school_name_raw"],
                    "score_min": rec["score_min"], "score_display": rec["score_display"],
                    "rank_min": rec["rank_min"], "source_page": rec["source_page"],
                    "source_row": rec["source_row"], "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
                    "http_status": 200, "hit": hit,
                    "fresh_value": detail if not hit else None,
                })
        finally:
            tmp.unlink(missing_ok=True)
        print(sid, "sample", len(sample), "hits", sum(1 for c in checks if c["source_id"] == sid and c["hit"]), flush=True)
    hits = sum(1 for c in checks if c["hit"])
    report = {
        "version": version, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "re-GET official URL (no login, no bypass), re-parse the exact page/row, compare raw cells",
        "sampled": len(checks), "hits": hits, "hit_rate": round(hits / len(checks), 4) if checks else None,
        "mismatches": [c for c in checks if not c["hit"]], "checks": checks,
    }
    out = ROOT / "reports/gaokao-cn" / f"reconciliation_{version}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("hit rate:", report["hit_rate"], "report:", out.relative_to(ROOT).as_posix())
    sys.exit(0 if hits == len(checks) else 2)


if __name__ == "__main__":
    main()

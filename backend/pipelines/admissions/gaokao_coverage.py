"""Build per-province coverage and gap tables for a versioned dataset."""
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
DATA = ROOT / "data/gaokao-cn"
REPORTS = ROOT / "reports/gaokao-cn"

PROVINCES = ["北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "上海", "江苏",
             "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东", "广西",
             "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆"]

# Evidence gathered during this task: official 2026 publication confirmed for
# imported provinces and for Zhejiang/Shandong (searched, not yet imported).
OFFICIAL_2026 = {
    "北京": "https://www.bjeea.cn/uploads/soft/260720/2026年北京市高招本科普通批录取投档线.pdf",
    "上海": "https://cdn.shmeea.edu.cn/resource/upload/www/20260706/53767.pdf",
    "江苏": "https://www.jseea.cn/webfile/upload/2026/07-18/08-56-020181325224619.pdf",
    "广东": "https://eea.gd.gov.cn/attachment/0/620/620025/4926622.pdf",
    "黑龙江": "https://www.hljea.org.cn/info/1018/13739.htm",
    "浙江": "https://www.zjzs.net/art/2026/7/21/art_155_12551.html",
    "山东": "https://sd.cri.cn/20260720/3d55bde0-e6db-7fea-6bed-2198eac39c9a.html",
}
PROBE = json.loads((REPORTS / "evidence/official_sites_probes.json").read_text(encoding="utf-8"))["sites"]
PROBE_BY_PROVINCE = {
    "北京": "北京教育考试院", "上海": "上海市教育考试院", "广东": "广东省教育考试院",
    "浙江": "浙江省教育考试院", "江苏": "江苏省教育考试院", "山东": "山东省教育招生考试院",
    "河南": "河南省教育考试院", "四川": "四川省教育考试院", "河北": "河北省教育考试院",
    "安徽": "安徽省教育招生考试院", "福建": "福建省教育考试院", "重庆": "重庆市教育考试院",
    "陕西": "陕西省教育考试院", "湖北": "湖北省教育考试院", "湖南": "湖南省教育考试院",
    "江西": "江西省教育考试院",
}
BLOCKED = {
    "河南": "官网首页返回 HTTP 412（WAF/访问限制），本批未取得官方数据；未绕过、未登录。",
    "重庆": "robots.txt 返回 HTTP 403，访问受限；本批未抓取。",
    "湖南": "官网首页连接超时（curl 000），本批未取得。",
}


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else "v1-2026-batch1"
    vdir = DATA / "versions" / version
    records = [json.loads(x) for x in (vdir / "admission_lines.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    manifest = json.loads((vdir / "manifest.json").read_text(encoding="utf-8"))
    ranking = json.loads((ROOT / "public/data/catalog-20260913T072051Z/ranking.json").read_text(encoding="utf-8"))
    cn = {u["id"]: u["names"].get("zh") for u in ranking["universities"] if u.get("countryCode") == "CN"}
    by_prov = defaultdict(list)
    for r in records:
        by_prov[r["province"]].append(r)
    src_by_prov = defaultdict(set)
    for s in manifest["sources"]:
        src_by_prov[s["province"]].add(s["source_id"])

    rows = []
    for p in PROVINCES:
        recs = by_prov.get(p, [])
        qids = {r["qid"] for r in recs if r["qid"]}
        catalog_qids = qids & set(cn)
        probe_name = PROBE_BY_PROVINCE.get(p)
        probe = PROBE.get(probe_name) if probe_name else None
        homepage = probe["homepage_probe"].split("|")[0] if probe else "not-probed"
        official = OFFICIAL_2026.get(p)
        if recs:
            status = "已导入2026"
            gap = "" if len(catalog_qids) == len(cn) else "本批官方文件未覆盖全部25所目录内地高校（多为该校当年无投档/无公布组）"
        elif official:
            status = "2026已核验未导入"
            gap = "官方2026文档已确认存在，但按省分批尚未解析导入（下一批）"
        elif p in BLOCKED:
            status = "获取受阻"
            gap = BLOCKED[p]
        else:
            status = "本批未导入"
            gap = "官网可达但未在本批核验到具体2026投档文档，待逐省解析；未取得不等于未发布"
        rows.append({
            "province": p, "status": status,
            "official_2026_url": official or "",
            "official_2026_verified": "yes" if official else "no",
            "site_probe_http": homepage,
            "imported_year": 2026 if recs else "",
            "record_count": len(recs),
            "line_types": "|".join(sorted(Counter(r["line_type"] for r in recs))),
            "sources": "|".join(sorted(src_by_prov.get(p, []))),
            "catalog_qid_coverage": f"{len(catalog_qids)}/{len(cn)}",
            "gap_reason": gap,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        })

    csv_path = REPORTS / f"coverage_{version}.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # gap matrix: 31 provinces x 25 catalog universities
    matrix = []
    for p in PROVINCES:
        have = {r["qid"] for r in by_prov.get(p, []) if r["qid"]}
        for qid, name in cn.items():
            matrix.append({"province": p, "qid": qid, "school": name,
                           "present": "yes" if qid in have else "no",
                           "line_types": "|".join(sorted({r["line_type"] for r in by_prov.get(p, []) if r["qid"] == qid}))})
    mtx_path = REPORTS / f"gap_schools_{version}.csv"
    with open(mtx_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(matrix[0]))
        w.writeheader()
        w.writerows(matrix)

    report = {
        "version": version, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "before": {"official_admission_line_records": 0,
                   "note": "仓库无录取分数线数据集；229 高考网库 school_province_score 678,577 行为第三方 2020-2025 数据，未导出、非官方，未导入"},
        "after": {"official_admission_line_records": len(records),
                  "provinces": len([r for r in rows if r["record_count"] > 0])},
        "per_province": rows,
        "catalog_school_gap_cells": sum(1 for m in matrix if m["present"] == "no"),
        "catalog_school_total_cells": len(matrix),
        "notes": [
            "『未导入』表示本批未取得官方数据，不代表该省未发布 2026 分数线。",
            "河南 412、重庆 robots 403、湖南连接超时均保留证据，未绕过访问控制。",
            "位次缺失省份：北京/上海/江苏/黑龙江官方文件未公布最低位次，rank_status=blank。",
        ],
    }
    out = REPORTS / f"coverage_{version}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("coverage rows:", len(rows), "imported provinces:", report["after"]["provinces"])
    print("reports:", out.relative_to(ROOT).as_posix(), csv_path.relative_to(ROOT).as_posix(),
          mtx_path.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    main()

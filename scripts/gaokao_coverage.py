"""Build per-province coverage and gap tables for versioned gaokao-cn datasets.

Usage:
  python scripts/gaokao_coverage.py <version>   # one version shard (as in batch1)
  python scripts/gaokao_coverage.py --all       # aggregate all local versions (final table)
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/gaokao-cn"
REPORTS = ROOT / "reports/gaokao-cn"

PROVINCES = ["北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "上海", "江苏",
             "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东", "广西",
             "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆"]

# Official 2026 投档/录取线 documents verified during batch 1 + 2 + 3 and the
# 21-province publication-year audit.
OFFICIAL_2026_LINE = {
    "北京": "https://www.bjeea.cn/uploads/soft/260720/2026年北京市高招本科普通批录取投档线.pdf",
    "上海": "https://cdn.shmeea.edu.cn/resource/upload/www/20260706/53767.pdf",
    "江苏": "https://www.jseea.cn/webfile/upload/2026/07-18/08-56-020181325224619.pdf",
    "广东": "https://eea.gd.gov.cn/attachment/0/620/620025/4926622.pdf",
    "黑龙江": "https://www.hljea.org.cn/info/1018/13739.htm",
    "浙江": "https://www.zjzs.net/art/2026/7/21/art_155_12551.html",
    "山东": "https://www.sdzk.cn/NewsInfo.aspx?NewsID=7312&BCID=1149&CID=1120",
    "河北": "https://file.hebeea.edu.cn/upload/resources/file/2026/07/22/27220.xlsx",
    "山西": "http://www.sxkszx.cn/files/content2026/2026年普通高考院校专业组投档最低分_普通本科批_物理类.pdf",
    "内蒙古": "https://www.nm.zsks.cn/26gktdlq/zdxtdzgdf_bkp_1/data/td.json",
    "辽宁": "https://www.lnzsks.com/lnzkbfiles/2026/2026gklubkfsz0721l.xlsx",
    "安徽": "https://www.ahzsks.cn//ggl/9112.htm",
    "江西": "http://www.jxeea.cn/jxsjyksy/gsgg91/2079987024445218816/v2nYNnic.xls",
    "湖北": "https://jyt.hubei.gov.cn/bmdt/ztzl/gxzs/zszy/zsfw/202607/P020260727344124945247.pdf",
    "广西": "https://www.gxeea.cn/view/content_624_33107.htm",
    "海南": "https://ea.hainan.gov.cn/ywdt/ptgkyjszsb/202607/P020260723552145578469.xls",
    "贵州": "https://zsksy.guizhou.gov.cn/ygpt/tdqk/202607/P020260722030944182850.pdf",
    "新疆": "https://www.xjzk.gov.cn/upload/resources/file/2026/07/24/30281.pdf",
}
# Official 2026 省控线 verified, but no public 投档/录取线 document located.
OFFICIAL_2026_CONTROL = {
    "吉林": "https://www.jleea.edu.cn/site1/xiangqingye/202729",
    "福建": "https://www.eeafj.cn/",
    "四川": "https://www.sceea.cn/",
    "云南": "https://www.ynzs.cn/html/content/8991.html",
    "西藏": "https://www.xizang.gov.cn/xwzx_406/bmkx/202606/t20260626_547152.html",
    "陕西": "https://www.sneea.cn/info/1027/17649.htm",
    "甘肃": "https://www.ganseea.cn/shouyegonggao/1904.html",
    "青海": "https://www.qhjyks.com/ztzl/ptgkz/5885.htm",
    "宁夏": "https://www.nxjyks.cn/",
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
# One polite retry on 2026-12-19 (evidence/retry_blocked_provinces.json).
BLOCKED = {
    "河南": "2026-12-19 礼貌重试仍 HTTP 412（WAF/访问限制）；留证未绕过、未登录，进缺口表。",
    "湖南": "2026-12-19 礼貌重试 robots.txt 返回 SSL 错误、规则不可读，保守起见未抓取首页；留证进缺口表。",
}
CHONGQING_NOTE = ("2026-12-19 礼貌重试 robots.txt=200 且首页 HTTP 200（此前 403 未复现）；"
                  "未定位到可合法取得的 2026 投档线官方文件，进缺口表，未反复重试。")


def load_all():
    records, by_version = [], {}
    for vdir in sorted((DATA / "versions").glob("v1-2026-batch*")):
        recs = [json.loads(x) for x in (vdir / "admission_lines.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        by_version[vdir.name] = recs
        records += recs
    seen, unique, duplicates = set(), [], 0
    for r in records:
        if r["dedup_key"] in seen:
            duplicates += 1
            continue
        seen.add(r["dedup_key"])
        unique.append(r)
    return unique, by_version, duplicates


def build_rows(records, by_version):
    ranking = json.loads((ROOT / "public/data/catalog-20260913T072051Z/ranking.json").read_text(encoding="utf-8"))
    cn = {u["id"]: u["names"].get("zh") for u in ranking["universities"] if u.get("countryCode") == "CN"}
    by_prov = defaultdict(list)
    for r in records:
        by_prov[r["province"]].append(r)
    src_by_prov = defaultdict(set)
    for recs in by_version.values():
        for r in recs:
            src_by_prov[r["province"]].add(r["source_id"])

    rows = []
    for p in PROVINCES:
        recs = by_prov.get(p, [])
        qids = {r["qid"] for r in recs if r["qid"]}
        catalog_qids = qids & set(cn)
        probe_name = PROBE_BY_PROVINCE.get(p)
        probe = PROBE.get(probe_name) if probe_name else None
        homepage = probe["homepage_probe"].split("|")[0] if probe else "not-probed"
        official = OFFICIAL_2026_LINE.get(p) or OFFICIAL_2026_CONTROL.get(p) or ""
        if recs:
            status = "已导入2026"
            latest = 2026
            gap = "" if len(catalog_qids) == len(cn) else "官方文件未覆盖全部25所目录内地高校（该校当年无该批次投档或未公布组）"
            if p == "江西":
                gap = (gap + "；" if gap else "") + "官方公开可得的投档表为本科缺额院校首次投档（batch=本科缺额批（首次投档），609条历史/物理），非全量普通本科批；未检索到全量普通本科批公开投档表"
            if p == "内蒙古":
                gap = (gap + "；" if gap else "") + "仅导入官方本科批第一次投档td.json（5233条），未合并第二次投档" if gap else "仅导入官方本科批第一次投档td.json（5233条），未合并第二次投档"
        elif p == "天津":
            status = "官方不公开投档线表（仅登录系统查询）"
            latest = 2026
            official = "https://jy.tj.gov.cn/SY3372/zmljl/index_19943.html?id=4745225"
            gap = "原记录的030009976.shtml仅为录取结果可查新闻稿无附件；天津市教委2026-08-04公开答复明确各批次院校最低分在需登录的天津市新高考志愿辅助系统内公布、官网不公开发布；未登录抓取，未用第三方转载冒充官方"
        elif p == "安徽" and p in OFFICIAL_2026_LINE:
            status = "2026投档线官方仅图片发布未OCR导入"
            latest = 2026
            gap = "安徽普通本科批投档最低分官方在正文发布17张JPG图片（9112.htm物理，9111.htm历史），无PDF/XLS结构化文件；未将未经人工逐张核验的OCR数值入库"
        elif p in OFFICIAL_2026_LINE:
            status = "2026投档线已核验未导入"
            latest = 2026
            gap = "官方2026投档/录取线文件已确认存在，按省分批尚未解析导入"
        elif p in OFFICIAL_2026_CONTROL:
            status = "2026省控线已核验/投档线未定位"
            latest = 2026
            gap = "官方2026省控线已确认；未定位到可合法取得的公开投档/录取线文件，未声称未发布"
        elif p == "重庆":
            status = "重试可达但未取得文件"
            latest = "未核验"
            gap = CHONGQING_NOTE
        elif p in BLOCKED:
            status = "获取受阻"
            latest = "未核验"
            gap = BLOCKED[p]
        else:
            status = "未核验"
            latest = "未核验"
            gap = "未取得该省官方可核验文件；未取得不等于未发布"
        rows.append({
            "province": p, "status": status, "latest_official_admission_year": latest,
            "official_2026_url": official,
            "official_2026_line_verified": "yes" if p in OFFICIAL_2026_LINE else "no",
            "official_2026_control_verified": "yes" if p in OFFICIAL_2026_CONTROL else "no",
            "site_probe_http": homepage,
            "imported_year": 2026 if recs else "",
            "record_count": len(recs),
            "line_types": "|".join(sorted(Counter(r["line_type"] for r in recs))),
            "sources": "|".join(sorted(src_by_prov.get(p, []))),
            "catalog_qid_coverage": f"{len(catalog_qids)}/{len(cn)}",
            "gap_reason": gap,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        })
    return rows


def write_tables(label, records, by_version, duplicates):
    rows = build_rows(records, by_version)
    csv_path = REPORTS / f"coverage_{label}.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    ranking = json.loads((ROOT / "public/data/catalog-20260913T072051Z/ranking.json").read_text(encoding="utf-8"))
    cn = {u["id"]: u["names"].get("zh") for u in ranking["universities"] if u.get("countryCode") == "CN"}
    by_prov = defaultdict(list)
    for r in records:
        by_prov[r["province"]].append(r)
    matrix = []
    for p in PROVINCES:
        have = {r["qid"] for r in by_prov.get(p, []) if r["qid"]}
        for qid, name in cn.items():
            matrix.append({"province": p, "qid": qid, "school": name,
                           "present": "yes" if qid in have else "no",
                           "line_types": "|".join(sorted({r["line_type"] for r in by_prov.get(p, []) if r["qid"] == qid}))})
    mtx_path = REPORTS / f"gap_schools_{label}.csv"
    with open(mtx_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(matrix[0]))
        w.writeheader()
        w.writerows(matrix)

    report = {
        "label": label, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "versions": {k: len(v) for k, v in sorted(by_version.items())},
        "cross_version_duplicate_keys": duplicates,
        "before": {"official_admission_line_records": 0,
                   "note": "仓库无官方录取分数线数据集；229 高考网库 school_province_score 为第三方 2020-2025 数据，未导出、非官方，未导入"},
        "after": {"official_admission_line_records": len(records),
                  "provinces": len([r for r in rows if r["record_count"] > 0])},
        "per_province": rows,
        "catalog_school_gap_cells": sum(1 for m in matrix if m["present"] == "no"),
        "catalog_school_total_cells": len(matrix),
        "notes": [
            "『未导入』表示本批未取得官方数据，不代表该省未发布 2026 分数线。",
            "河南仍 HTTP 412、湖南 robots 规则不可读，2026-12-19 各做一次礼貌重试后留证进缺口表；未绕过访问控制。",
            "重庆 403 未复现、首页可达，但未定位可合法取得的官方投档线文件，进缺口表。",
            "位次缺失：多省官方表格未公布最低位次，rank_status=blank（不是 0）。",
            "山东官方表只公布最低位次、不公布分数，score_status=blank；未据新闻报道推算分数。",
            "口径：记录统称『官方分数线记录』，其中高校实际录取线仍为 0 条，不得与投档线混用。",
        ],
    }
    out = REPORTS / f"coverage_{label}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("coverage rows:", len(rows), "imported provinces:", report["after"]["provinces"],
          "records:", len(records), "cross-version duplicates:", duplicates)
    print("reports:", out.relative_to(ROOT).as_posix(), csv_path.relative_to(ROOT).as_posix(),
          mtx_path.relative_to(ROOT).as_posix())


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "v1-2026-batch1"
    if arg == "--all":
        records, by_version, duplicates = load_all()
        write_tables("all-v1-2026", records, by_version, duplicates)
    else:
        vdir = DATA / "versions" / arg
        records = [json.loads(x) for x in (vdir / "admission_lines.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        write_tables(arg, records, {arg: records}, 0)


if __name__ == "__main__":
    main()

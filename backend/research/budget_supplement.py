"""Offline supplement for frozen school-year exports. Only uses the standard library."""

import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

METRIC = "school-department-budget"
FIELDS = "本年收入合计 使用非财政拨款结余 上年结转 收入总计 本年支出合计 结转下年 支出总计".split()
TOTAL = "汇总表预算总收入（亿元）"
CURRENT = "本年度收入（亿元）"
CARRY = "上年度结转结余（亿元）"
OTHER = "CNUR年度预算经费（亿元）"
HERE = Path(__file__).resolve()
PORTABLE = HERE.with_name("sources.json").exists()
ROOT = HERE.parent if PORTABLE else HERE.parents[2] / "reports/research-227-20261226/budget50-review"
BASE = ROOT / "initial.csv" if PORTABLE else ROOT.parent / "budget50/schools.csv"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(s):
    require(isinstance(s, str) and re.fullmatch(r"\d{1,12}(?:\.\d{1,6})?", s), "amount")
    return Decimal(s)


def evidence_key(s):
    parts = [s[k] for k in ("task", "qid", "year", "metric", "url", "sha256", "version")]
    require(all(parts) and re.fullmatch("[0-9a-f]{64}", s["sha256"]), "identity")
    u = urlsplit(s["url"])
    require(u.scheme == "https" and u.hostname and not (u.username or u.query or u.fragment), "public URL")
    return sha256(json.dumps(parts).encode()).hexdigest()


def check_copy(r, s):
    """Check the printed year column and the complete versioned row before comparing amounts."""
    cells = s["cells"]
    header = ["".join(c.split()) for c in s["header"]]
    require(s["unit"] == "亿元" and len(cells) == 5, "copy unit/width")
    if header == ["高校名称", "2026预算总收入", "本年度收入", "上年度结转结余", "2025预算总收入"]:
        prefix = "直通车"
        require(
            cells[0] == s["name"] and cells[header.index(str(s["year"]) + "预算总收入")] == r[TOTAL],
            "copy year",
        )
        if s["year"] == 2026:
            require(cells[2:4] == [r[CURRENT], r[CARRY]], "copy parts")
    else:
        prefix = "CNUR"
        require(
            header == ["序号", "学校名称", "省份", "办学层次", "预算/亿元"]
            and s["year"] == 2026
            and cells[1] == s["name"]
            and cells[-1] == r[OTHER],
            "copy scope",
        )
    require(
        r[prefix + "链接"] == s["url"]
        and r[prefix + "原行"].split(" | ") == cells
        and r[prefix + "表头"].split(" | ") == s["header"],
        "copy source",
    )


def yi(v):
    return (v / 10000).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def compare(r, s):
    """Test both sides and the proposed grouping. No assertion about the publisher's formula."""
    require(
        s["unit"] == "万元"
        and s["title"] in {f"{s['name']}{s['year']}{year}部门预算" for year in ("年度", "年")}
        and s["table"].endswith("收支预算总表"),
        "cover/unit/table",
    )
    require(set(s["rows"]) == set(FIELDS), "incomplete table")
    current, reserve, carry, total, outgoing, next_year, expense = map(number, [s["rows"][k] for k in FIELDS])
    require(current + reserve + carry == total == outgoing + next_year == expense, "unbalanced")
    expected = [yi(total)]
    actual = [number(r[TOTAL])]
    if r[CURRENT] or r[CARRY] or int(r["财政年度"]) == 2026:
        actual.extend([number(r[CURRENT]), number(r[CARRY])])
        expected.extend([yi(current), yi(reserve + carry)])
    if r["官方PDF"]:
        require(
            s["url"] == r["官方PDF"] and all(s["rows"][k] == r[k + "（万元）"] for k in FIELDS),
            "historical original",
        )
    alt = r[OTHER]
    return {
        **{"增量" + k + "（万元）": s["rows"][k] for k in FIELDS},
        "两项合计（万元）": str(reserve + carry),
        "折亿复算（总/本年/两项合计）": " / ".join(map(str, expected)),
        "复算差（亿元）": str(expected[1] + expected[2] - expected[0]) if len(expected) == 3 else "",
        "总额及可比列吻合": "是" if expected == actual else "否",
        "另表数值差异": "是" if alt and number(alt) != expected[0] else ("否" if alt else ""),
    }


def overlay(initial, sources):
    index = {r["任务摘要"]: r for r in initial}
    require(len(index) == len(initial) == len({(r["QID"], r["财政年度"]) for r in initial}), "duplicate task")
    groups = {}
    for s in sources:
        r = index[s["task"]]
        require(
            (s["qid"], s["name"], str(s["year"]), s["metric"])
            == (r["QID"], r["学校"], r["财政年度"], METRIC),
            "task mismatch",
        )
        group = groups.setdefault(s["task"], {})
        key = evidence_key(s)
        require(group.setdefault(key, s) == s, "version collision")
    for r in initial:
        docs = groups.get(r["任务摘要"], {})
        patch = {"增量样本": "未抽取", "增量建议": "沿用初版"}
        if docs:
            originals = []
            for s in docs.values():
                if s["type"] == "copy":
                    check_copy(r, s)
                else:
                    require(s["type"] == "original", "source type")
                    originals.append(compare(r, s))
            patch.update(
                {
                    "增量样本": "留审复查" if r["复核状态"] == "review" else "候选对照",
                    "增量建议": "复本提取一致，校方口径未判",
                    "指标": METRIC,
                    "补证键": " | ".join(docs),
                    **{
                        label: " | ".join(s[field] for s in docs.values())
                        for label, field in [
                            ("补证链接", "url"),
                            ("补证定位", "locator"),
                            ("补证时间UTC", "at"),
                            ("补证SHA256", "sha256"),
                            ("证据版本", "version"),
                            ("原单位", "unit"),
                        ]
                    },
                }
            )
            if originals:
                orig = next(s for s in docs.values() if s["type"] == "original")
                if (
                    any(v != originals[0] for v in originals)
                    or len({s["scope"] for s in docs.values() if s["type"] == "original"}) > 1
                ):
                    patch["增量建议"] = "多份原件不一致，留审"
                else:
                    patch.update(originals[0], 原件口径=orig["scope"], 原表=orig["table"])
                    if patch["总额及可比列吻合"] != "是":
                        patch["增量建议"] = "原件与汇总列不符，留审"
                    elif patch["另表数值差异"] == "是":
                        patch["增量建议"] = "采用校方收支总预算作独立候选，另表口径留审"
                    elif r["复核状态"] == "review":
                        patch["增量建议"] = "建议单列原件候选，保留初版分项与执行状态"
                    else:
                        patch["增量建议"] = "原件与输出一致"
        yield {**r, **patch}


def render(initial, sources, proof):
    original = initial.read_text(encoding="utf-8-sig")
    require(sha256(original.encode()).hexdigest() == proof["csv_lf_sha256"], "baseline changed")
    before = proof["before"]
    require(before == proof["after"] and before["pending"] == "execution_unknown", "ledger drift")
    identities = {tuple(s[k] for k in ("name", "year", "type", "url", "sha256", "at")) for s in sources}
    require(identities == set(map(tuple, proof["bindings"])), "unbound source")
    reads = {(r["school"], r["sha256"], r["at"]) for r in proof["reads"] if r["status"] == "ok"}
    rows = list(csv.DictReader(io.StringIO(original)))
    cached = {r["任务摘要"] for r in rows if r["官方PDF"]}
    for s in sources:
        if s["type"] == "original" and s["task"] not in cached:
            require((s["name"], s["sha256"], s["at"]) in reads, "missing web receipt")
    require(
        len(rows) == before["jobs"] and sum(int(r["模型请求"]) for r in rows) == before["gateway_calls"],
        "baseline count",
    )
    records = list(overlay(rows, sources))
    fields = list(dict.fromkeys(k for r in records for k in r))
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="rebuild only the supplementary CSV")
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    sources, proof = [json.loads((ROOT / name).read_bytes()) for name in ("sources.json", "proof.json")]
    result = render(BASE, sources, proof)
    target = ROOT / "review.csv"
    if args.write:
        with target.open("w", encoding="utf-8-sig", newline="") as f:
            f.write(result)
    require(result == target.read_text(encoding="utf-8-sig"), "review drift")
    tables = ROOT / "tables" if PORTABLE else HERE.parents[2] / ".cache/recheck8/tables"
    if PORTABLE or args.package:
        for name, checksum in proof["tables"].items():
            require(
                re.fullmatch(r"Q\d+-\d{4}\.(txt|png)", name)
                and sha256((tables / name).read_bytes()).hexdigest() == checksum,
                "page drift",
            )
    if args.package:
        with ZipFile(args.package, "x", ZIP_DEFLATED) as archive:
            archive.write(HERE, HERE.name)
            archive.write(BASE, "initial.csv")
            for name in proof["tables"]:
                archive.write(tables / name, "tables/" + name)
            for item in ("README.md", "sources.json", "proof.json", "review.csv"):
                archive.write(ROOT / item, item)
    print("OK", proof["before"]["jobs"], "tasks,", len({evidence_key(s) for s in sources}), "links")


if __name__ == "__main__":
    main()

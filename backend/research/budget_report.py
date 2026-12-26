"""Offline, school-year CSV and evidence bundle; no model or gateway access."""

import csv
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

from .budget_batch import plan
from .budget_control import CACHE, check
from .budget_review import TOTAL, CURRENT, CARRY, OTHER, audit
from .budget_sources import PUBLIC
from .store import digest
from .tools import Fault

BJT = timezone(timedelta(hours=8))
DIRECTORY = Path("reports/research-227-20261226/budget50")
BACKUP = Path(".cache/scu-coord-public/raw")
TEXTS = (
    "b9a609c74904146c6dc7f1b93876b1c3e0f97b36e9ecec2af4b2e50b96c109e4",
    "0b6c6dc7b6fa649d2ef91c7337dcbcf9bf0e59d835641a86c00d06823e67053d",
)
ISSUES = {
    "rounding-possible": "分项差异在公布精度内，保留原数",
    "outside-rounding": "分项差异超出公布精度",
    "scope-difference": "年度经费与预算总收入口径待核",
    "model-difference": "模型提取与原表有差异",
    "execution-error": "技能加载传输失败",
    "missing-table": "缺表",
}
BATCHES = (6, 8, 16, 24, 32, 40, 50)


def batch(position):
    return next(i for i, n in enumerate(BATCHES) if position <= n)


def cross_read(s):
    """Compare the separately captured text by exact name, without fixed five-cell strides."""
    i = PUBLIC.index(s["url"])
    raw = (BACKUP / TEXTS[i]).read_bytes()
    if digest(raw) != TEXTS[i]:
        raise Fault("independent-hash")
    lines = raw.decode().splitlines()
    loc = s["locator"]
    cells = loc["cells"]
    at = lines.index(cells[i]) - i
    heading = "".join("".join(x.split()) for x in [loc["title"], *loc["header"]])
    if lines[at : at + 5] != cells or heading not in "".join("".join(lines[:at]).split()):
        raise Fault("independent-disagreement")
    return dict(text_sha256=TEXTS[i], start_line=at + 1)


def metrics(row):
    e = row["execution"]
    trace = e.get("trace") or dict(loaded_before_read=e["skill"], errors=int(not e["skill"]), attempts=1)
    gateway = [q["gateway"] for q in e["requests"]]
    return dict(
        sessions=1,
        requests=len(gateway),
        tools=len(e["tools"]),
        elapsed_s=e["elapsed_s"],
        skill_attempts=trace["attempts"],
        skill_errors=trace["errors"],
        loaded=int(trace["loaded_before_read"]),
        fetch_reused=sum(x["reused"] is True for x in e["calls"]),
        reads_new=sum(x["reused"] is False for x in e["calls"]),
        tokens=sum(q["tokens"]["total"] for q in e["requests"]),
        **{k: sum(g[k] for g in gateway) for k in ("prompt", "completion", "seconds", "quota")},
    )


def summarize(rows):
    total = Counter()
    for row in rows:
        total.update(metrics(row))
    total["elapsed_s"] = round(total["elapsed_s"], 3)
    return dict(
        totals=total,
        states=Counter(row["independent"]["state"] for row in rows),
        issues=Counter(x for row in rows for x in row["independent"]["issues"]),
        cost=None,
    )


def csv_row(i, row):
    m = metrics(row)
    run = row["execution"]
    review = row["independent"]
    values = review["checked"]
    sources = row["review"]["sources"]
    tables = [s for s in sources if s["grade"] == "secondary"]
    official = next((s for s in sources if s["grade"] == "official-visual-review"), {})
    original = official.get("rows", {})
    record = {
        "序号": i,
        "批次": batch(i),
        "QID": row["qid"],
        "学校": row["name"],
        "财政年度": row["year"],
        "任务摘要": row["key"],
        "会话": "首批已执行" if i <= 6 else "续批新会话",
        "原执行状态": run["state"],
        "读取前已加载技能": m["loaded"],
        "技能尝试": m["skill_attempts"],
        "技能错误": m["skill_errors"],
        "复核状态": review["state"],
        "复核结论": "；".join(ISSUES[k] for k in review["issues"]) or "表头、行及金额一致",
        "技能结果": "同会话恢复"
        if m["loaded"] and m["skill_errors"]
        else "已加载"
        if m["loaded"]
        else "失败",
        "核验等级": "原件人工核页与汇总表" if official else "公开汇总表",
        "网关匹配": m["requests"],
        "汇总表预算总收入（亿元）": values.get(TOTAL),
        "本年度收入（亿元）": values.get(CURRENT),
        "上年度结转结余（亿元）": values.get(CARRY),
        "CNUR年度预算经费（亿元）": values.get(OTHER),
        "分项和减总收入（亿元）": (review["arithmetic"] or {}).get("delta"),
        "模型提取（亿元）": json.dumps(run["proposed"], ensure_ascii=False) if "proposed" in run else "",
        "附院范围": official.get("scope"),
        "官方PDF": official.get("url"),
        "物理页": "、".join(map(str, official.get("pages", []))),
    }
    for k in (
        "收入总计",
        "支出总计",
        "本年收入合计",
        "使用非财政拨款结余",
        "上年结转",
        "本年支出合计",
        "结转下年",
        "财政拨款收入",
        "一般公共预算拨款收入",
        "政府性基金预算拨款收入",
    ):
        record[k + "（万元）"] = original.get(k)
    for name, url in zip(("直通车", "CNUR"), PUBLIC):
        src = next((s for s in tables if s["url"] == url), {})
        loc = src.get("locator", {})
        record.update(
            {
                name + "链接": src.get("url"),
                name + "抓取时间UTC": src.get("at"),
                name + "正文起始行": loc.get("line"),
                name + "表头": " | ".join(loc.get("header", [])),
                name + "原行": " | ".join(loc.get("cells", [])),
                name + "正文SHA256": src.get("text_sha256"),
            }
        )
    record.update(
        {
            "模型请求": m["requests"],
            "工具次数": m["tools"],
            "复用读取": m["fetch_reused"],
            "新网页读取": m["reads_new"],
            "开始时间（北京时间）": datetime.fromtimestamp(run["start"], BJT).isoformat(),
            "会话秒": m["elapsed_s"],
            "网关秒": m["seconds"],
            "提示tokens": m["prompt"],
            "生成tokens": m["completion"],
            "总tokens": m["tokens"],
            "quota": m["quota"],
            "实际货币费用": None,
        }
    )
    return record


def build(rows, records, out):
    for row in rows:
        for request in row["execution"]["requests"]:
            request.pop("gateway", None)
    check(rows, records)
    for row in rows:
        result = audit(row)
        result["state"] = "review" if result["issues"] else "candidate"
        result["parallel_capture"] = [
            cross_read(s) for s in row["review"]["sources"] if s["grade"] == "secondary"
        ]
        row["independent"] = result
    out.mkdir(parents=True, exist_ok=True)
    with (out / "schools.csv").open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=list(csv_row(1, rows[0])))
        writer.writeheader()
        writer.writerows(csv_row(i, row) for i, row in enumerate(rows, 1))
    summary = dict(
        overall=summarize(rows),
        original=summarize(rows[:6]),
        extension=summarize(rows[6:]),
        not_started=plan()[len(rows) :],
        batches=[summarize(rows[a:b]) for a, b in zip((0, *BATCHES), BATCHES) if a < len(rows)],
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    (out / "evidence.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf8"
    )
    return summary


def verify(directory):
    """Check the portable copy without private files, SSH, or a model."""
    rows = [json.loads(s) for s in (directory / "evidence.jsonl").read_bytes().splitlines()]
    summary = json.loads((directory / "summary.json").read_bytes())
    replay = json.loads((directory / "replay.json").read_bytes())
    with (directory / "schools.csv").open(encoding="utf-8-sig", newline="") as stream:
        lines = list(csv.DictReader(stream))
    if len(rows) != len(plan()) or len(lines) != len(rows) or summary["overall"] != summarize(rows):
        raise Fault("report-count")
    records = []
    for i, (item, line) in enumerate(zip(rows, lines), 1):
        expected = csv_row(i, item)
        if line != {k: "" if v is None else str(v) for k, v in expected.items()}:
            raise Fault("csv-mismatch")
        assessment = item.pop("independent")
        review = audit(item)
        if any(review[k] != assessment[k] for k in review) or assessment["state"] != (
            "review" if review["issues"] else "candidate"
        ):
            raise Fault("audit-mismatch")
        for req in item["execution"]["requests"]:
            g = req.pop("gateway")
            records.append(
                "|".join(
                    map(
                        str,
                        [
                            req["id_sha256"],
                            2,
                            g["prompt"],
                            g["completion"],
                            g["quota"],
                            g["seconds"],
                            g["status"],
                        ],
                    )
                )
            )
    if replay["before"] != replay["after"] or replay["before"]["all_export"] != digest(rows):
        raise Fault("receipt-drift")
    if [r["key"] for r in replay["replay"] if r["reused"]] != [r["key"] for r in rows]:
        raise Fault("replay-mismatch")
    return check(rows, records)["totals"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    if parser.parse_args().verify:
        print(verify(DIRECTORY))
    else:
        data = json.loads((CACHE / "verified.json").read_bytes())
        print(build(data, (CACHE / "gateway.txt").read_text().splitlines(), DIRECTORY)["overall"])

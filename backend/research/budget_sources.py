"""Approved evidence paths. HTML projections are read from the prior SCU receipts."""

import json
from pathlib import Path
import re
import sqlite3
import subprocess

from .store import digest
from .tools import Fault

PUBLIC = ("https://app.gaokaozhitongche.com/news/h/xO3EVbZ2", "https://www.cnur.com/detail/4350.html")
INDEX = "https://xxgk.pku.edu.cn/gksx/cwzcsf/cwys/index.htm"
PDF = {
    2025: "https://xxgk.pku.edu.cn/docs/2026-06/d26e126751e14387b337d3e06164e302.pdf",
    2026: "https://xxgk.pku.edu.cn/docs/2026-06/80404337f1944c3196e27e54dcf78d65.pdf",
}
HEAD = ["高校名称", "2026 预算总收入", "本年度 收入", "上年度 结转结余", "2025 预算总收入"]
CNUR = ["序号", "学校名称", "省份", "办学层次", "预算/亿元"]
SCHOOLS = json.loads(Path(__file__).with_name("pilot25.json").read_bytes())
PILOT = ("Q16952", "Q1153539", "Q197543")


def inputs(qid, year):
    if qid not in SCHOOLS or qid == "Q263932" or type(year) is not int or year not in (2025, 2026):
        raise Fault("school-year-denied")
    name = SCHOOLS[qid]
    if name in ("浙江中医药大学", "四川大学"):
        raise Fault("school-denied")
    return name, f"{name} {year}年 经费预算 亿元", PUBLIC[: 1 if year == 2025 else 2]


def archived(root, url, name):
    db = sqlite3.connect((root / "research.db").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        (row,) = db.execute(
            "SELECT result FROM tasks WHERE json_extract(result,'$.evidence.requested')=?", (url,)
        ).fetchall()
        source = json.loads(row[0])
    finally:
        db.close()
    ev = source["evidence"]
    sha = ev["text_sha256"]
    if ev["url"] != url or source["state"] != "ok" or not re.fullmatch("[a-f0-9]{64}", sha):
        raise Fault("archive-source")
    raw = (root / "raw" / sha).read_bytes()
    if digest(raw) != sha:
        raise Fault("archive-hash")
    lines = raw.decode().splitlines()
    match = source["table_matches"][0]
    header = HEAD if url == PUBLIC[0] else CNUR
    if header not in match["first"]:
        raise Fault("archive-header")
    if header == HEAD:
        title = "教育部直属高校2026年经费预算（单位：亿元）"
        if lines[4:12] != [
            title,
            "高校名称",
            "2026",
            "预算总收入",
            "本年度",
            "收入",
            "上年度",
            "结转结余",
        ] or lines[12:14] != ["2025", "预算总收入"]:
            raise Fault("archive-layout")
        start, offset = 14, 0
    else:
        title = "2026年中国大学年度预算经费统计"
        start, offset = lines.index("预算/亿元") + 1, 1
        if lines[start - 6 : start] != [title, *CNUR]:
            raise Fault("archive-layout")
    hits = []
    for i in range(start, len(lines) - 4, 5):
        cells = lines[i : i + 5]
        if cells[offset] == name:
            hits.append(dict(cells=cells, line=i + 1, header=header, title=title, table=match["table"]))
    if len(hits) > 1:
        raise Fault("ambiguous-school")
    return dict(
        task=source["task"],
        reused=True,
        state="ok" if hits else "no-results",
        evidence=ev,
        table_matches=hits,
    )


def pages(root, ev):
    path = root / "raw" / ev["object"]
    if digest(path.read_bytes()) != ev["sha256"]:
        raise Fault("archive-hash")
    raw = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=15, check=True
    ).stdout.decode()
    return raw.removesuffix("\f").split("\f")

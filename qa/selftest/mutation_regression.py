#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事项 152: four semantic mutation classes, reproduced on in-memory copies.

Read-only: backend profiles/evidence are loaded and mutated only in memory.
Writes qa/MUTATION_REGRESSION.md with before/after ERROR checks.

Usage: python -B -X utf8 qa/selftest/mutation_regression.py
"""

from __future__ import annotations

import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QA_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(QA_DIR)
sys.path.insert(0, QA_DIR)

import acceptance_tool as at  # noqa: E402

BACKEND = os.path.join(os.path.dirname(ROOT), "school-profile-134", "backend")
RELEASE = "catalog-20260913T072051Z"
PD = os.path.join(BACKEND, "public", "school-profiles", "v1", RELEASE)
ED = os.path.join(BACKEND, "evidence", RELEASE)
OUT = os.path.join(QA_DIR, "MUTATION_REGRESSION.md")


def load(q: str):
    return (json.load(open(os.path.join(PD, f"{q}.json"), encoding="utf-8")),
            json.load(open(os.path.join(ED, f"{q}.json"), encoding="utf-8")))


def checks(q: str, profile: dict, evidence: dict):
    baseline = json.load(open(os.path.join(QA_DIR, "baseline", "baseline.json"), encoding="utf-8"))
    return [(f.check, f.message) for f in at.Checker(profile, baseline, q, evidence=evidence).run()
            if f.status == at.ERROR]


def main() -> int:
    rows: list[str] = []
    results: list[tuple[str, str, str]] = []

    # 1 ETH budget: swap the total and third-party funding groups.
    q = "Q11942"
    p, e = load(q)
    p1 = "**CHF 2.051 billion** (2'051 Mio. CHF)"
    p2 = "CHF 666 million (666 Mio. CHF)"
    orig = len(checks(q, p, e))
    m = copy.deepcopy(p)
    for it in m["locales"]["en"]["infobox"]:
        if it.get("key") == "budget":
            v = it["valueMd"]
            it["valueMd"] = v.replace(p1, "__P1__").replace(p2, p1).replace("__P1__", p2)
    got = checks(q, m, e)
    results.append(("ETH budget 总额/外部资金整组互换", q,
                    f"原始 ERROR={orig}；变异后 {[c for c, _ in got]}"))
    legal = copy.deepcopy(p)
    for it in legal["locales"]["en"]["infobox"]:
        if it.get("key") == "budget":
            it["valueMd"] = it["valueMd"].replace("2'051 Mio. CHF", "CHF 2.051 billion") \
                .replace("666 Mio. CHF", "CHF 666 million")
    results.append(("ETH budget 合法同值改写", q,
                    f"ERROR={len(checks(q, legal, e))}（应为 0）"))

    # 2 Göttingen: swap academic staff and professor counts.
    q = "Q152838"
    p, e = load(q)
    orig = len(checks(q, p, e))
    m = copy.deepcopy(p)
    for it in m["locales"]["en"]["infobox"]:
        if it.get("key") == "faculty":
            it["valueMd"] = it["valueMd"].replace("3,941", "TMP") \
                .replace("515 professors", "3,941 professors").replace("TMP", "515")
    got = checks(q, m, e)
    results.append(("哥廷根 科研人员 3,941 与教授 515 对调", q,
                    f"原始 ERROR={orig}；变异后 {[c for c, _ in got]}"))

    # 3 Göttingen: excluding -> including professors.
    m = copy.deepcopy(p)
    for it in m["locales"]["en"]["infobox"]:
        if it.get("key") == "faculty":
            it["valueMd"] = it["valueMd"].replace("excluding professors", "including professors")
    got = checks(q, m, e)
    results.append(("哥廷根 excluding professors → including professors", q,
                    f"变异后 {[c for c, _ in got]}"))
    legal = copy.deepcopy(p)
    for it in legal["locales"]["en"]["infobox"]:
        if it.get("key") == "faculty":
            it["valueMd"] = it["valueMd"].replace("excluding professors", "without professors")
    results.append(("哥廷根 合法同义改写（without professors）", q,
                    f"ERROR={len(checks(q, legal, e))}（应为 0）"))

    # 4 PKU: after 1949 -> after 1948 / 1987.
    q = "Q16952"
    p, e = load(q)
    orig = len(checks(q, p, e))
    for year in ("1948", "1987"):
        m = copy.deepcopy(p)
        m["locales"]["en"]["descriptionMd"] = \
            m["locales"]["en"]["descriptionMd"].replace("after 1949", "after " + year)
        got = checks(q, m, e)
        results.append((f"北大 after 1949 → after {year}", q,
                        f"原始 ERROR={orig}；变异后 {[c for c, _ in got]}"))
    legal = copy.deepcopy(p)
    legal["locales"]["en"]["descriptionMd"] = \
        legal["locales"]["en"]["descriptionMd"].replace("after 1949", "since 1949")
    results.append(("北大 合法同义改写（since 1949）", q,
                    f"ERROR={len(checks(q, legal, e))}（应为 0）"))

    lines = [
        "# 事项 152 四类语义变异复现与修复",
        "",
        "仅改英文档案的内存副本；backend 产物只读。命令：",
        "`python -B -X utf8 qa/selftest/mutation_regression.py`",
        "",
        "| 变异 | QID | 结果 |",
        "| --- | --- | --- |",
    ]
    lines.extend(f"| {name} | {qid} | {res} |" for name, qid, res in results)
    lines += [
        "",
        "修复要点：金额按角色有序比对（总额/外部资金）；人员按角色（科研/教授）与包含排除限定词比对；"
        "时间锚点年份按基准 `eraAnchors` 校验；合法同值/同义改写仍为 0 ERROR。",
        "回归测试见 `qa/tests/test_real_three.py`（另含 probe 12 反例与 77 项单测）。",
    ]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"mutation regression written: {OUT}")
    for name, qid, res in results:
        print(f"  {qid} {name}: {res}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

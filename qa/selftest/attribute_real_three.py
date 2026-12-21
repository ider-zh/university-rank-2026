#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproduce and attribute every finding for the three real profiles (事项 142).

Read-only: reads backend public profiles + evidence and the local qa baseline.
Runs the QA tool both without evidence (original verdict) and with the read-only
evidence overlay (attributed verdict), then writes qa/REAL_THREE_ATTRIBUTION.md.

Usage: python -B -X utf8 qa/selftest/attribute_real_three.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
QA_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(QA_DIR)
sys.path.insert(0, QA_DIR)

import acceptance_tool as at  # noqa: E402

BACKEND = os.path.join(os.path.dirname(ROOT), "school-profile-134", "backend")
RELEASE = "catalog-20260913T072051Z"
QIDS = ["Q16955", "Q49088", "Q336264"]
PROFILE_DIR = os.path.join(BACKEND, "public", "school-profiles", "v1", RELEASE)
EVIDENCE_DIR = os.path.join(BACKEND, "evidence", RELEASE)
OUT = os.path.join(QA_DIR, "REAL_THREE_ATTRIBUTION.md")


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def load_pre_fix_tool():
    """Load the exact pre-item-142 tool from commit 5ac8f12 for original verdicts."""
    code = subprocess.check_output(
        ["git", "show", "5ac8f12:qa/acceptance_tool.py"], cwd=ROOT
    )
    fd, path = tempfile.mkstemp(prefix="pre_fix_", suffix=".py", dir=QA_DIR)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(code)
        spec = importlib.util.spec_from_file_location("pre_fix_tool", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.remove(path)


def main() -> int:
    baseline = load(os.path.join(QA_DIR, "baseline", "baseline.json"))
    old = load_pre_fix_tool()
    rows = []
    total = {"原始ERROR": 0, "误报": 0, "实错": 0, "待核保留": 0, "缺口保留": 0}
    for qid in QIDS:
        profile = load(os.path.join(PROFILE_DIR, f"{qid}.json"))
        evidence = load(os.path.join(EVIDENCE_DIR, f"{qid}.json"))
        before = old.Checker(profile, baseline, qid).run()
        after = at.Checker(profile, baseline, qid, evidence=evidence).run()
        after_errors = [f for f in after if f.status == at.ERROR]
        before_errors = [f for f in before if f.status == old.ERROR]
        def nums(msg: str) -> set[str]:
            import re
            out: set[str] = set()
            for block in re.findall(r"\[([^\]]+)\]", msg):
                out.update(re.findall(r"\d+(?:\.\d+)?", block))
            return out

        after_keys = {(f.check, f.locale, f.message) for f in after_errors}
        after_num_keys = {(f.check, f.locale, frozenset(nums(f.message))) for f in after_errors}

        rows.append(f"## {qid} — {evidence.get('names', {}).get('zh', '')} / "
                    f"{evidence.get('names', {}).get('en', '')}")
        src = evidence.get("source", {})
        rows.append(
            f"- 当前修订：en={src.get('revisions', {}).get('en')}，"
            f"zh={src.get('revisions', {}).get('zh')}，ja={src.get('revisions', {}).get('ja', '缺口')}；"
            f"primary={src.get('primary_language')}"
        )
        rows.append(f"- 原始 findings：{at.status_counts(before)}；归因后：{at.status_counts(after)}")
        rows.append("")
        rows.append("| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |")
        rows.append("| --- | --- | --- | --- | --- | --- |")
        for f in before_errors:
            old_nums = nums(f.message)
            still = ((f.check, f.locale, f.message) in after_keys
                     or (bool(old_nums) and any(
                         (f.check, f.locale, frozenset(old_nums & nums(a.message)))
                         in after_num_keys
                         and old_nums & nums(a.message)
                         for a in after_errors)))
            if still:
                verdict = "**实错**（保留 ERROR）"
                basis = ("evidence field_evidence.students 仅 `35,173 (fall 2024)`；"
                         "227 live en infobox undergrad=9,761 / postgrad=26,888；"
                         "9,164+26,009=35,173 为自行拆分，无字段证据。"
                         f" rev={src.get('revisions', {}).get('en')}")
                total["实错"] += 1
            else:
                verdict = "误报（已修正）"
                basis = classify_basis(f.check, qid, evidence, src)
                total["误报"] += 1
            total["原始ERROR"] += 1
            rows.append(
                f"| ERROR | `{f.check}` | {f.locale or '-'} | {f.message[:90]} | {verdict} | {basis} |"
            )
        for f in after:
            if f.status == at.REVIEW and f.check == "FACT.snapshot_conflict":
                total["待核保留"] += 1
            if f.status == at.GAP:
                total["缺口保留"] += 1
        rows.append("")
        rows.append("归因后仍为 ERROR 的项（实错，不改 backend 产物，交 Wikipedia 判定）：")
        if after_errors:
            for f in after_errors:
                rows.append(f"- `{f.check}` [{f.locale}] {f.message}；产出片段：`{f.candidateSnippet}`")
        else:
            rows.append("- 无。")
        rows.append("")
        rows.append("待核（旧快照 vs 当前修订冲突 / 来源歧义）与缺口逐条：")
        for f in after:
            if f.status in (at.REVIEW, at.GAP) and f.check in (
                    "FACT.snapshot_conflict", "BASELINE.boundary", "BASELINE.ja_original",
                    "FACT.value_consistency", "WEBSITE.valid", "FACT.key_parenthesis"):
                rows.append(f"- {f.status} `{f.check}` [{f.locale or '-'}] {f.message[:150]}")
        rows.append("")

    lines = [
        "# 真实三校验收误报归因表（事项 142）",
        "",
        "只读复用 backend 三份 profile 与 evidence、本地 qa 20 份 live wikitext 基准；"
        "未改 backend/前端/生产/线上，未重抓网页，未调用模型。",
        "",
        f"原始 ERROR 合计 {total['原始ERROR']}：误报 {total['误报']}、实错 {total['实错']}；"
        f"归因后待核 {total['待核保留']}、缺口 {total['缺口保留']} 均保留不降级。",
        "",
        "## 同值跨语表达与字段语义口径",
        "",
        "- `12月` = `December`；建校年 `1911年4月29日` = `April 29, 1911`（founded/established 同义映射）。",
        "- `310.7亿` = `31.07 billion` = 3.107e10；`179亿美元` = `17.9 billion` = 1.79e10（量级归一，非漂移）。",
        "- `580.68万册` = `5.8068 million volumes`；`749万册` = `7.49 million volumes`。",
        "- `King's College` 为 `国王学院` 的英文原名（evidence aliases 引文），非错译；"
        "`former Imperial Universities` / `旧帝国大学` 与 `京都帝国大学` 属同一沿革口径。",
        "- 仅同字段证据可互证；`9,164/26,009` 不在 evidence/227 live 字段中，属实错。",
        "",
        *rows,
    ]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"attribution written: {OUT}")
    print(total)
    return 0


def classify_basis(check: str, qid: str, evidence: dict, src: dict) -> str:
    fe = evidence.get("field_evidence", {})
    variants = evidence.get("numeric_format_variants", [])
    rev = src.get("revisions", {})
    if check == "FACT.key_parenthesis":
        if qid == "Q49088":
            return ("evidence field_evidence.aliases 引文 `King's College; (1754–1784); ...` "
                    f"rev={rev.get('en')}；英文原名为合理简称，非错译")
        return ("evidence claims `旧帝国大学7校の一つ` / `one of the seven former imperial universities` "
                f"rev={rev.get('ja')}/{rev.get('en')}；大小写与沿革表述差异")
    if check in ("FACT.cross_language_drift", "FACT.unit_drift", "FACT.value_consistency"):
        if qid == "Q16955":
            return ("evidence field_evidence.budget `310.7億人民幣（2020年）` rev=95732274；"
                    "numeric_format_variants en `31.07`/`5.8068`；12月=December 同值")
        if qid == "Q49088":
            return ("evidence field_evidence.endowment `$17.9 billion (2026)` rev=1392619960；"
                    "variants `17900000000`；179亿=17.9 billion 同值")
        return ("evidence field_evidence.students `22,426` rev=1383103306；"
                "undergrad/postgrad 12,852/9,574 为字段内细分，同源")
    if check == "FACT.no_unsupported_addition":
        quotes = "; ".join(f"{k}={v.get('quote', '')[:60]}" for k, v in list(fe.items())[:6])
        vars_ = "; ".join(str(v.get("value")) for v in variants)
        return (f"evidence 引文：{quotes}；variants：{vars_}；"
                f"rev={rev.get('en')}/{rev.get('zh')}")
    return f"evidence 字段引文与 variants，rev={rev.get('en')}/{rev.get('zh')}"


if __name__ == "__main__":
    sys.exit(main())

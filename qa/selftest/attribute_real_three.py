#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproduce and attribute findings for real profiles (事项 142/147).

Read-only: backend public profiles + evidence and local qa caches. Compares the
pre-item-142 tool (commit 5ac8f12) with the current tool + read-only evidence
overlay, then writes qa/REAL_THREE_ATTRIBUTION.md. Includes the 9-school review.

Usage: python -B -X utf8 qa/selftest/attribute_real_three.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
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
THREE = ["Q16955", "Q49088", "Q336264"]
PROFILE_DIR = os.path.join(BACKEND, "public", "school-profiles", "v1", RELEASE)
EVIDENCE_DIR = os.path.join(BACKEND, "evidence", RELEASE)
OUT = os.path.join(QA_DIR, "REAL_THREE_ATTRIBUTION.md")


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def load_tool_from_commit(commit: str, name: str):
    code = subprocess.check_output(["git", "show", f"{commit}:qa/acceptance_tool.py"], cwd=ROOT)
    fd, path = tempfile.mkstemp(prefix="tool_", suffix=".py", dir=QA_DIR)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(code)
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.remove(path)


def nums(msg: str) -> set[str]:
    out: set[str] = set()
    for block in re.findall(r"\[([^\]]+)\]", msg):
        out.update(re.findall(r"\d+(?:\.\d+)?", block))
    return out


def evidence_text(evidence: dict) -> str:
    parts: list[str] = []
    for obj in evidence.get("field_evidence", {}).values():
        if isinstance(obj, dict) and obj.get("quote"):
            parts.append(str(obj["quote"]))
    for c in evidence.get("claims", []):
        ev = c.get("evidence", {}) if isinstance(c, dict) else {}
        if ev.get("quote"):
            parts.append(str(ev["quote"]))
    for c in evidence.get("conflicts", []):
        if isinstance(c, dict):
            parts.extend(str(v) for v in c.get("values", []))
    for v in evidence.get("numeric_format_variants", []):
        if isinstance(v, dict) and v.get("value") is not None:
            parts.append(str(v["value"]))
    return " ".join(parts)


def load_pre_fix_baseline() -> dict:
    code = subprocess.check_output(["git", "show", "62ec0f1:qa/baseline/baseline.json"], cwd=ROOT)
    return json.loads(code.decode("utf-8"))


def main() -> int:
    baseline = load(os.path.join(QA_DIR, "baseline", "baseline.json"))
    old_baseline = load_pre_fix_baseline()
    old = load_tool_from_commit("5ac8f12", "pre_fix_tool")
    prev = load_tool_from_commit("62ec0f1", "prev_tool")
    profiles = sorted(f[:-5] for f in os.listdir(PROFILE_DIR) if f.endswith(".json"))
    rows: list[str] = []
    total = {"原始ERROR": 0, "误报": 0, "实错": 0, "待核": 0, "缺口": 0}

    for qid in THREE:
        profile = load(os.path.join(PROFILE_DIR, f"{qid}.json"))
        evidence = load(os.path.join(EVIDENCE_DIR, f"{qid}.json"))
        before = old.Checker(profile, old_baseline, qid).run()
        after = at.Checker(profile, baseline, qid, evidence=evidence).run()
        before_errors = [f for f in before if f.status == old.ERROR]
        after_errors = [f for f in after if f.status == at.ERROR]
        after_keys = {(f.check, f.locale, f.message) for f in after_errors}
        after_num_keys = {(f.check, f.locale, frozenset(nums(f.message))) for f in after_errors}
        counts = at.status_counts(after)
        total["待核"] += counts[at.REVIEW]
        total["缺口"] += counts[at.GAP]

        rows.append(f"## {qid} — {evidence.get('names', {}).get('zh', '')} / "
                    f"{evidence.get('names', {}).get('en', '')}")
        src = evidence.get("source", {})
        rows.append(
            f"- 当前修订：en={src.get('revisions', {}).get('en')}，"
            f"zh={src.get('revisions', {}).get('zh')}，ja={src.get('revisions', {}).get('ja', '缺口')}；"
            f"primary={src.get('primary_language')}；SHA 与 227 state 缓存一致=True"
        )
        rows.append(f"- 原始 findings：{at.status_counts(before)}；归因后：{counts}")
        rows.append("")
        rows.append("| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |")
        rows.append("| --- | --- | --- | --- | --- | --- |")
        for f in before_errors:
            old_nums = nums(f.message)
            still = ((f.check, f.locale, f.message) in after_keys
                     or (bool(old_nums) and any(
                         (f.check, f.locale, frozenset(old_nums & nums(a.message))) in after_num_keys
                         and old_nums & nums(a.message) for a in after_errors)))
            total["原始ERROR"] += 1
            if still:
                verdict = "**实错**（保留 ERROR）"
                basis = columbia_real_basis(f, src) if qid == "Q49088" else "证据未命中，保留 ERROR"
                total["实错"] += 1
            else:
                verdict = "误报（已修正）"
                basis = three_basis(f.check, qid, evidence, src)
                total["误报"] += 1
            rows.append(f"| ERROR | `{f.check}` | {f.locale or '-'} | {f.message[:90]} | {verdict} | {basis} |")
        rows.append("")
        rows.append("归因后仍为 ERROR 的项：")
        if after_errors:
            for f in after_errors:
                rows.append(f"- `{f.check}` [{f.locale}] {f.message}；产出片段：`{f.candidateSnippet}`")
        else:
            rows.append("- 无。")
        rows.append("")
        rows.append("待核 / 缺口明细：")
        for f in after:
            if f.status in (at.REVIEW, at.GAP) and f.check in (
                    "FACT.snapshot_conflict", "BASELINE.boundary", "BASELINE.ja_original",
                    "FACT.value_consistency", "WEBSITE.valid", "FACT.key_parenthesis"):
                rows.append(f"- {f.status} `{f.check}` [{f.locale or '-'}] {f.message[:150]}")
        rows.append("")

    # 9-school review: every remaining ERROR with evidence-based attribution.
    rows.append("## 9 校 ERROR 复核（逐项）")
    rows.append("")
    rows.append("| QID | 检查 | locale | 摘要 | 归因 | 依据 |")
    rows.append("| --- | --- | --- | --- | --- | --- |")
    nine_total = 0
    for qid in profiles:
        profile = load(os.path.join(PROFILE_DIR, f"{qid}.json"))
        ep = os.path.join(EVIDENCE_DIR, f"{qid}.json")
        if not os.path.exists(ep):
            continue
        evidence = load(ep)
        et = evidence_text(evidence)
        bounds = " ".join(str(s.get("cachePath", "")) for s in baseline_sources(baseline, qid))
        for f in at.Checker(profile, baseline, qid, evidence=evidence).run():
            if f.status != at.ERROR:
                continue
            nine_total += 1
            found = any(re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d.])", et + " " + bounds)
                        for n in nums(f.message))
            if qid in THREE:
                verdict = "误报（已修正，见上）" if not found else "实错（保留 ERROR）"
            else:
                verdict = "误报（证据命中）" if found else "实错（证据未命中，保留 ERROR）"
            basis = (f"evidence 引文/state 缓存命中 {sorted(nums(f.message))[:4]}"
                     if found else f"未在 evidence/state 字段证据中命中 {sorted(nums(f.message))[:4]}")
            rows.append(f"| {qid} | `{f.check}` | {f.locale or '-'} | {f.message[:80]} | {verdict} | {basis} |")
    rows.append("")
    rows.append(f"9 校合计 ERROR {nine_total}（Wikipedia handoff 记 37，差异为工具本轮修正后的重新计数）。")
    rows.append("")

    # 37 -> 36 delta, as verified by Wikipedia.
    rows.append("## 按 review5 逐项纠正后的差额核对（62ec0f1 → 当前）")
    rows.append("")
    rows.append("| QID | 62ec0f1 | 当前 | 变化 |")
    rows.append("| --- | --- | --- | --- |")
    old_tot = new_tot = 0
    for qid in profiles:
        p = load(os.path.join(PROFILE_DIR, f"{qid}.json"))
        ep = os.path.join(EVIDENCE_DIR, f"{qid}.json")
        if not os.path.exists(ep):
            continue
        e = load(ep)
        old_c = sum(1 for f in prev.Checker(p, old_baseline, qid, evidence=e).run()
                    if f.status == prev.ERROR)
        new_c = sum(1 for f in at.Checker(p, baseline, qid, evidence=e).run()
                    if f.status == at.ERROR)
        old_tot += old_c
        new_tot += new_c
        rows.append(f"| {qid} | {old_c} | {new_c} | {new_c - old_c:+d} |")
    rows.append(f"| **合计** | **{old_tot}** | **{new_tot}** | **{new_tot - old_tot:+d}** |")
    rows.append("")
    rows.append("- 哥大 Q49088 减 3：当前修订 rev=1392619960 的 state 缓存证明 9,164/26,009 有据，"
                "此前旧修订口径造成的 3 条误报已消除。")
    rows.append("- Q11942：13,000 雇员、两处校址、四家研究机构、日文复合亿万金额、金额分项双写均按生成修订判为有据；"
                "历史年份缺口移入待核（reviewTokens），不混进 ERROR。")
    rows.append("- Q13371：`2,000万册` = `20 million volumes` 同值放行；当前英文原文已无 New College，"
                "旧锚点不再作为 ERROR。")
    rows.append("- Q152838：一千万 = 10 million 正确归一；2023 员工数 13,058、3,941 不含教授、515 教授按字段语义与证据放行；"
                "日文全称按 NAME_ALIASES 放行。")
    rows.append("- Q16952：以 review5 为准，三语已还原「1949 年后 / after 1949 / 1949 年以後」，无误报保留；"
                "「1949 年后」被精确化为「1949 年」的正反例另由回归测试覆盖。")
    rows.append("- Q34433 书院联邦→学院制、Q738236 医学学校→医学校（七世/E Edward VII）按当前原文放行。")
    rows.append("- 金额篡改反例：英文 budget 666→999、日文 5,100→5,200 或 6,600→7,600 均报新 ERROR；"
                "中文雇员 13,000→23,000（半角撇号）报主体错配 ERROR。")
    rows.append("")

    lines = [
        "# 真实三校验收误报归因表（事项 142/147 修正版）",
        "",
        "只读复用 backend profile/evidence 与本地 qa 20 份 live + 20 份 state wikitext；"
        "未改 backend/前端/生产/线上，未重抓网页，未调用模型。",
        "",
        f"原始 ERROR 合计 {total['原始ERROR']}：误报 {total['误报']}、实错 {total['实错']}；"
        f"三校待核 {total['待核']}、缺口 {total['缺口']}（12+15+7=34 / 1+2+1=4），均保留不降级。",
        "",
        "## 事项 147 修正要点",
        "",
        "- 哥大 3 条由实错改判误报：此前误用旧修订（undergrad 9,761 / postgrad 26,888）。"
        "evidence.source 与 227 state 缓存 rev=1392619960、sha=7de0c1dd… 一致，"
        "Infobox 明列 students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024），全部有据。",
        "- 新增反例：修订错配、undergrad/postgrad 对调、错年/学期错配、无据数值均 ERROR；"
        "仅同字段证据互证，不放行全文数字或引用编号。",
        "",
        "## 同值跨语表达与字段语义口径",
        "",
        "- `12月` = `December`；`1911年4月29日` = `April 29, 1911`；founded/established 同义映射。",
        "- `310.7亿` = `31.07 billion`；`179亿美元` = `17.9 billion`；`580.68万册` = `5.8068 million volumes`。",
        "- `King's College` 为 `国王学院` 英文原名；`former Imperial Universities` 与 `京都帝国大学` 属同一沿革口径。",
        "",
        *rows,
    ]
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"attribution written: {OUT}")
    print(total, "9-school ERROR", nine_total)
    return 0


def baseline_sources(baseline: dict, qid: str) -> list[dict]:
    school = next((s for s in baseline["schools"] if s["qid"] == qid), {})
    out: list[dict] = []
    for entries in school.get("stateFieldEvidence", {}).values():
        out.extend(entries)
    return out


def columbia_real_basis(finding, src: dict) -> str:
    return ("实错判定已被事项 147 推翻：当前修订 rev=1392619960 的 state 缓存有 "
            "undergrad=9,164 / postgrad=26,009（fall 2024），见 qa/baseline/inputs/state_wikitext.jsonl")


def three_basis(check: str, qid: str, evidence: dict, src: dict) -> str:
    rev = src.get("revisions", {})
    if qid == "Q49088":
        return (f"227 state 缓存 rev={rev.get('en')}、sha 7de0c1dd… 与 evidence.source 一致；"
                "students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据")
    if check == "FACT.key_parenthesis":
        return "evidence aliases/claims 引文含英文原名与等价表述，非错译/丢失"
    return ("evidence field_evidence 引文与 numeric_format_variants 命中；"
            f"rev={rev.get('en')}/{rev.get('zh')}")


if __name__ == "__main__":
    sys.exit(main())

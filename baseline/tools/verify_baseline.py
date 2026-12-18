#!/usr/bin/env python3
"""UniRank 阶段 0 离线基线校验器。

完全离线：仅使用 Python 标准库读取本地冻结的 JSON 快照，不发起任何网络请求。
输入为「现有稳定版千校榜」冻结副本（ranking / manifest / quality / release pointer）。
输出为结构化差异清单（JSON / CSV / Markdown）。

用法见 baseline/README.md。作为模块导入时调用 run_checks() 即可，便于夹具驱动测试。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

METRICS = ("reputation", "academic", "financial", "faculty", "alumnus")
# 与 src/lib/ranking.mjs 的 DEFAULT_WEIGHTS 一致（百分比 25/50/10/5/10）。
DEFAULT_WEIGHTS = {
    "reputation": 0.25,
    "academic": 0.50,
    "financial": 0.10,
    "faculty": 0.05,
    "alumnus": 0.10,
}
TIE_SCALE = 10 ** 12
SCORE_TOL = 1e-9

SEV_ERROR = "error"
SEV_WARN = "warning"
SEV_INFO = "info"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def line_count(path):
    with open(path, "rb") as fh:
        data = fh.read()
    if not data:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def is_finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def tie_key(score):
    """与 src/lib/ranking.mjs 的 Math.round(score * 1e12) 对齐。"""
    return int(math.floor(score * TIE_SCALE + 0.5))


class Results:
    """收集所有校验发现、冻结元数据与评分依赖关系。"""

    def __init__(self, labels):
        self.labels = labels  # logical name -> evidence file label
        self.findings = []
        self.meta = {}
        self.dependencies = {}
        self.gaps = []

    def add(self, check, code, severity, message, **evidence):
        ev = dict(evidence)
        ev.setdefault("file", self.labels.get("ranking", "ranking.json"))
        ev.setdefault("pointer", "")
        self.findings.append(
            {
                "check": check,
                "code": code,
                "severity": severity,
                "message": message,
                "evidence": ev,
            }
        )

    def summary(self):
        c = Counter(f["severity"] for f in self.findings)
        return {
            "total": len(self.findings),
            "errors": c[SEV_ERROR],
            "warnings": c[SEV_WARN],
            "infos": c[SEV_INFO],
            "passed_checks": sum(
                1
                for f in self.findings
                if f["code"] in PASS_CODES
            ),
        }


# 表示「校验通过」的 code（用于报告中的通过项计数）。
PASS_CODES = {
    "FREEZE_OK",
    "ID_UNIQUE_OK",
    "RECORDS_OK",
    "SITE_RANK_OK",
    "SOURCE_RANK_OK",
    "SOURCE_SCORE_OK",
    "SCORING_DEP_OK",
}


# --------------------------------------------------------------------------- #
# 各项检查
# --------------------------------------------------------------------------- #
def check_freeze(results, paths, ranking, manifest, quality):
    """记录版本标识、文件哈希、行数、列名与字段口径。"""
    meta = {
        "release": ranking.get("release"),
        "schemaVersion": ranking.get("schemaVersion"),
        "sourceSnapshot": manifest.get("sourceSnapshot"),
        "status": manifest.get("status"),
        "universityCount": manifest.get("universityCount"),
        "selection": manifest.get("selection", {}),
        "actualUniversityCount": len(ranking.get("universities", [])),
        "files": {},
        "columns": {
            "ranking.top": list(ranking.keys()),
            "ranking.university": sorted(
                {k for u in ranking.get("universities", []) for k in u}
            ),
            "metrics": list(METRICS),
            "quality.top": list(quality.keys()),
        },
    }
    for name, path in paths.items():
        p = Path(path)
        meta["files"][name] = {
            "path": str(p),
            "bytes": p.stat().st_size,
            "sha256": sha256_of(p),
            "lines": line_count(p),
        }
    release_pointer = paths.get("release_pointer")
    if release_pointer:
        meta["releasePointer"] = load_json(release_pointer)
    results.meta = meta
    results.add(
        "freeze",
        "FREEZE_OK",
        SEV_INFO,
        "冻结版本已记录（release={}, 学校数={}, 文件数={}）".format(
            meta["release"], meta["actualUniversityCount"], len(paths)
        ),
        file="frozen/ranking.json",
        pointer="release",
        release=meta["release"],
        sourceSnapshot=meta["sourceSnapshot"],
    )


def check_ids(results, universities):
    """学校唯一标识（QID）唯一性与缺失。"""
    missing = []
    dups = []
    bad_format = []
    by_id = defaultdict(list)
    for i, u in enumerate(universities):
        qid = u.get("id")
        if not qid or not isinstance(qid, str) or not qid.strip():
            missing.append(i)
            continue
        by_id[qid].append(i)
        if not (qid.startswith("Q") and qid[1:].isdigit()):
            bad_format.append((qid, i))
    for qid, indices in by_id.items():
        if len(indices) > 1:
            dups.append((qid, indices))

    if missing:
        results.add(
            "ids", "ID_MISSING", SEV_ERROR,
            "存在缺失/空 id 的记录（{} 条）".format(len(missing)),
            indices=missing[:20],
        )
    for qid, indices in dups:
        results.add(
            "ids", "ID_DUPLICATE", SEV_ERROR,
            "重复 QID：{}（出现 {} 次）".format(qid, len(indices)),
            qid=qid, indices=indices,
        )
    if bad_format:
        results.add(
            "ids", "ID_FORMAT", SEV_WARN,
            "QID 格式异常（预期 Q+数字）：{} 条".format(len(bad_format)),
            samples=[{"qid": q, "index": i} for q, i in bad_format[:20]],
        )
    if not missing and not dups:
        results.add(
            "ids", "ID_UNIQUE_OK", SEV_INFO,
            "QID 唯一性校验通过：{} 条记录均有唯一非空 QID".format(len(universities)),
        )
    return by_id


def check_duplicates_and_missing(results, universities, manifest, quality, by_id):
    """重复记录、缺失记录、被排除记录泄漏、数量一致性。"""
    ranking_file = results.labels.get("ranking", "ranking.json")
    quality_file = results.labels.get("quality", "quality.json")
    manifest_file = results.labels.get("manifest", "manifest.json")
    ids = set(by_id)

    # 完全同签名（同指标+同分数，不同 id）的记录
    sig = defaultdict(list)
    for u in universities:
        key = (
            tuple(round(u["metrics"][m], 12) for m in METRICS)
            if all(m in u.get("metrics", {}) for m in METRICS) else None,
            round(u.get("sourceScore", float("nan")), 12),
        )
        sig[key].append(u.get("id"))
    signature_groups = [v for v in sig.values() if len(v) > 1]
    if signature_groups:
        results.add(
            "records", "RECORD_SIGNATURE_DUP", SEV_INFO,
            "检测到完全相同的指标与总分签名（不同 QID），共 {} 组；属于来源同分现象，须核对是否重复机构".format(
                len(signature_groups)
            ),
            file=ranking_file,
            samples=[g[:6] for g in signature_groups[:10]],
        )

    # selectedIds 与榜单集合的一致性
    selected = set(quality.get("selectedIds", []))
    missing_selected = selected - ids
    extra_in_ranking = ids - selected
    if missing_selected:
        results.add(
            "records", "RECORD_MISSING", SEV_ERROR,
            "质量报告 selectedIds 中存在、但榜单缺失的记录：{} 条".format(len(missing_selected)),
            file=quality_file,
            samples=sorted(missing_selected)[:20],
        )
    if extra_in_ranking:
        results.add(
            "records", "RECORD_EXTRA", SEV_ERROR,
            "榜单中存在、但不在 selectedIds 的记录：{} 条".format(len(extra_in_ranking)),
            file=ranking_file,
            samples=sorted(extra_in_ranking)[:20],
        )

    # 被排除（分数冲突）记录不得进入榜单
    excluded = {e.get("id") for e in quality.get("excluded", [])}
    leaking = excluded & ids
    if leaking:
        results.add(
            "records", "RECORD_EXCLUDED_LEAK", SEV_ERROR,
            "被排除的冲突记录仍出现在榜单：{}".format(sorted(leaking)),
            file=ranking_file,
            qids=sorted(leaking),
        )

    # 数量上限
    limit = manifest.get("selection", {}).get("limit")
    if limit is not None and len(universities) > limit:
        results.add(
            "records", "RECORD_OVER_LIMIT", SEV_ERROR,
            "榜单记录数 {} 超过上限 {}".format(len(universities), limit),
            file=manifest_file,
            pointer="selection.limit",
            count=len(universities), limit=limit,
        )

    if not missing_selected and not extra_in_ranking and not leaking:
        results.add(
            "records", "RECORDS_OK", SEV_INFO,
            "记录集合校验通过：榜单 {} 条与 selectedIds {} 条完全一致，无被排除记录泄漏".format(
                len(universities), len(selected)
            ),
        )


def check_ranks(results, universities, manifest, quality):
    """名次检查：连续性、重复名次合理性、与分数排序一致性、Top 1000 截断。"""
    ranking_file = results.labels.get("ranking", "ranking.json")
    quality_file = results.labels.get("quality", "quality.json")

    site_bad = []
    site_by_rank = defaultdict(list)
    for i, u in enumerate(universities):
        sr = u.get("siteRank")
        if not isinstance(sr, int) or isinstance(sr, bool) or sr < 1:
            site_bad.append((u.get("id"), i, sr))
        else:
            site_by_rank[sr].append(u)
    if site_bad:
        results.add(
            "ranks", "SITE_RANK_INVALID", SEV_ERROR,
            "siteRank 缺失或非正整数：{} 条".format(len(site_bad)),
            file=ranking_file,
            samples=[{"qid": q, "index": i, "value": v} for q, i, v in site_bad[:20]],
        )

    # 重复（并列）名次是否合理：同一 siteRank 的分数必须一致
    tied_unreasonable = []
    tied_reasonable = []
    for rank, group in site_by_rank.items():
        if len(group) > 1:
            scores = {round(g.get("sourceScore", float("nan")), 12) for g in group}
            (tied_reasonable if len(scores) == 1 else tied_unreasonable).append(
                {"rank": rank, "qids": [g.get("id") for g in group], "scores": sorted(scores)}
            )
    if tied_unreasonable:
        results.add(
            "ranks", "SITE_RANK_TIE_UNREASONABLE", SEV_ERROR,
            "并列名次但分数不同：{} 组".format(len(tied_unreasonable)),
            file=ranking_file, samples=tied_unreasonable[:10],
        )
    if tied_reasonable:
        results.add(
            "ranks", "SITE_RANK_TIE_OK", SEV_INFO,
            "并列名次均由相同分数构成：{} 组（竞争名次规则允许）".format(len(tied_reasonable)),
            file=ranking_file, samples=tied_reasonable[:10],
        )

    # 名次与分数排序一致性（siteRank 升序 => sourceScore 非增）
    ordered = sorted(
        (u for u in universities if isinstance(u.get("siteRank"), int)),
        key=lambda u: u["siteRank"],
    )
    inv = []
    for a, b in zip(ordered, ordered[1:]):
        if b.get("sourceScore", 0) > a.get("sourceScore", 0) + SCORE_TOL:
            inv.append(
                {"better_rank": a["siteRank"], "worse_rank": b["siteRank"],
                 "score_a": a.get("sourceScore"), "score_b": b.get("sourceScore")}
            )
    if inv:
        results.add(
            "ranks", "SITE_RANK_SCORE_INVERSION", SEV_ERROR,
            "siteRank 排序与 sourceScore 不一致（名次靠后但分数更高）：{} 处".format(len(inv)),
            file=ranking_file, samples=inv[:10],
        )

    # 复算 siteRank：按 round(sourceScore*1e12) 降序、id 升序，竞争名次
    recomputed = {}
    scored = sorted(
        universities,
        key=lambda u: (-tie_key(u.get("sourceScore", 0)), str(u.get("id", ""))),
    )
    prev_tk = None
    rank = 0
    for idx, u in enumerate(scored):
        tk = tie_key(u.get("sourceScore", 0))
        if tk != prev_tk:
            rank = idx + 1
            prev_tk = tk
        recomputed[u.get("id")] = rank
    mism = [
        {"qid": u.get("id"), "declared": u.get("siteRank"), "recomputed": recomputed.get(u.get("id"))}
        for u in universities
        if recomputed.get(u.get("id")) != u.get("siteRank")
    ]
    if mism:
        results.add(
            "ranks", "SITE_RANK_RECOMPUTE_MISMATCH", SEV_ERROR,
            "siteRank 与按 sourceScore（12 位小数）+QID 稳定排序复算结果不一致：{} 条".format(len(mism)),
            file=ranking_file, samples=mism[:10],
        )

    # 名次连续性 + Top 1000 截断
    ranks = sorted(r for _, r in [(u.get("id"), u.get("siteRank")) for u in universities] if isinstance(r, int))
    limit = manifest.get("selection", {}).get("limit")
    if ranks:
        expected = set(range(1, max(ranks) + 1))
        gaps = sorted(expected - set(ranks))
        if gaps:
            results.add(
                "ranks", "SITE_RANK_GAP", SEV_WARN,
                "siteRank 存在空缺名次：{}（并列竞争名次可产生空缺，需核对是否由并列造成）".format(gaps[:20]),
                file=ranking_file, gaps=gaps[:20], total=len(gaps),
            )
    if limit is not None and len(universities) != limit:
        results.add(
            "ranks", "TOP_N_CUTOFF", SEV_ERROR,
            "Top {} 截断不符：实际 {} 条".format(limit, len(universities)),
            file=ranking_file, actual=len(universities), limit=limit,
        )

    # sourceRank 存在性与与分数的关系
    src_bad = [u.get("id") for u in universities
               if not isinstance(u.get("sourceRank"), int) or isinstance(u.get("sourceRank"), bool) or u["sourceRank"] < 1]
    if src_bad:
        results.add(
            "ranks", "SOURCE_RANK_INVALID", SEV_ERROR,
            "sourceRank 缺失或非正整数：{} 条".format(len(src_bad)),
            file=ranking_file, qids=src_bad[:20],
        )
    by_sr = sorted(
        (u for u in universities if isinstance(u.get("sourceRank"), int)),
        key=lambda u: u["sourceRank"],
    )
    src_inv = [
        {"rank_a": a["sourceRank"], "rank_b": b["sourceRank"],
         "score_a": a.get("sourceScore"), "score_b": b.get("sourceScore")}
        for a, b in zip(by_sr, by_sr[1:])
        if b.get("sourceScore", 0) > a.get("sourceScore", 0) + SCORE_TOL
    ]
    if src_inv:
        results.add(
            "ranks", "SOURCE_RANK_SCORE_INVERSION", SEV_ERROR,
            "sourceRank 与 sourceScore 方向冲突（名次靠后但分数更高）：{} 处".format(len(src_inv)),
            file=ranking_file, samples=src_inv[:10],
        )

    # sourceRank 空缺解释：折叠重复 + 排除 + 准入/质量过滤
    present = {u["sourceRank"] for u in universities if isinstance(u.get("sourceRank"), int)}
    if present:
        max_rank = max(present)
        removed = set()
        for g in quality.get("collapsedDuplicates", []):
            retained = g.get("retainedSourceRank")
            for r in g.get("sourceRanks", []):
                if r != retained:
                    removed.add(r)
        for e in quality.get("excluded", []):
            for row in e.get("rows", []):
                if isinstance(row.get("rank"), int):
                    removed.add(row["rank"])
        gaps = set(range(1, max_rank + 1)) - removed - present
        filter_ranks = set()
        for rec in quality.get("admissionDecisions", []):
            if rec.get("sourceRank") in gaps:
                filter_ranks.add(rec["sourceRank"])
        for rec in quality.get("qualityFailures", []):
            if rec.get("sourceRank") in gaps:
                filter_ranks.add(rec["sourceRank"])
        unexplained = sorted(gaps - filter_ranks)
        if unexplained:
            results.add(
                "ranks", "SOURCE_RANK_GAP_UNEXPLAINED", SEV_ERROR,
                "sourceRank 空缺无法由折叠重复/排除/准入质量过滤解释：{} 个".format(len(unexplained)),
                file=quality_file, gaps=unexplained[:20], total=len(unexplained),
            )
        else:
            results.add(
                "ranks", "SOURCE_RANK_OK", SEV_INFO,
                "sourceRank 空缺已全部解释：折叠重复 {} 组、排除 {} 条、准入/质量过滤 {} 条；最大 sourceRank={}".format(
                    len(quality.get("collapsedDuplicates", [])),
                    len(quality.get("excluded", [])),
                    len(filter_ranks), max_rank,
                ),
                file=quality_file,
            )

    if not site_bad and not tied_unreasonable and not inv and not mism and not src_inv:
        results.add(
            "ranks", "SITE_RANK_OK", SEV_INFO,
            "名次校验通过：siteRank 复算一致、与分数排序一致、Top {} 截断正确".format(limit),
            file=ranking_file,
        )


def check_scores(results, universities):
    """来源分数存在性、范围、与名次关系，以及按权重复算。"""
    ranking_file = results.labels.get("ranking", "ranking.json")
    missing = []
    out_of_range = []
    recompute_mismatch = []
    metric_bad = []
    for i, u in enumerate(universities):
        qid = u.get("id")
        s = u.get("sourceScore")
        if not is_finite_number(s):
            missing.append((qid, i))
        elif not (0.0 <= s <= 1.0):
            out_of_range.append((qid, i, s))
        metrics = u.get("metrics", {})
        for m in METRICS:
            v = metrics.get(m)
            if not is_finite_number(v) or not (0.0 <= v <= 1.0):
                metric_bad.append((qid, m, v))
        if is_finite_number(s) and all(is_finite_number(metrics.get(m)) for m in METRICS):
            expected = sum(metrics[m] * DEFAULT_WEIGHTS[m] for m in METRICS)
            if abs(expected - s) > SCORE_TOL:
                recompute_mismatch.append(
                    {"qid": qid, "declared": s, "recomputed": expected, "diff": expected - s}
                )

    if missing:
        results.add(
            "scores", "SCORE_MISSING", SEV_ERROR,
            "sourceScore 缺失或非数值：{} 条".format(len(missing)),
            file=ranking_file,
            samples=[{"qid": q, "index": i} for q, i in missing[:20]],
        )
    if out_of_range:
        results.add(
            "scores", "SCORE_RANGE", SEV_ERROR,
            "sourceScore 超出 [0,1]：{} 条".format(len(out_of_range)),
            file=ranking_file,
            samples=[{"qid": q, "index": i, "value": v} for q, i, v in out_of_range[:20]],
        )
    if metric_bad:
        results.add(
            "scores", "METRIC_RANGE", SEV_ERROR,
            "维度指标缺失或超出 [0,1]：{} 处".format(len(metric_bad)),
            file=ranking_file,
            samples=[{"qid": q, "metric": m, "value": v} for q, m, v in metric_bad[:20]],
        )
    if recompute_mismatch:
        results.add(
            "scores", "SCORE_RECOMPUTE_MISMATCH", SEV_ERROR,
            "sourceScore 不等于默认权重加权和（25/50/10/5/10）：{} 条".format(len(recompute_mismatch)),
            file=ranking_file, samples=recompute_mismatch[:10],
        )
    if not missing and not out_of_range and not metric_bad and not recompute_mismatch:
        results.add(
            "scores", "SOURCE_SCORE_OK", SEV_INFO,
            "来源分数校验通过：全部 {} 条 sourceScore ∈ [0,1]，且等于五维指标按默认权重 0.25/0.50/0.10/0.05/0.10 的加权和（容差 1e-9）".format(
                len(universities)
            ),
            file=ranking_file,
        )


def check_scoring_dependencies(results, universities, manifest, quality):
    """记录可复算列的口径与依赖字段，并列出无法离线复算的缺口。"""
    deps = {
        "sourceScore": {
            "reproducible": True,
            "formula": "sourceScore = reputation*0.25 + academic*0.50 + financial*0.10 + faculty*0.05 + alumnus*0.10",
            "dependsOn": ["metrics.reputation", "metrics.academic", "metrics.financial",
                          "metrics.faculty", "metrics.alumnus", "DEFAULT_WEIGHTS"],
            "methodVersion": "默认权重 25/50/10/5/10（src/lib/ranking.mjs: DEFAULT_WEIGHTS；docs/data-contract.md）",
            "tolerance": SCORE_TOL,
        },
        "siteRank": {
            "reproducible": True,
            "formula": "按 tie_key=round(sourceScore*1e12) 降序、id 升序排序后取竞争名次；实现见 src/lib/ranking.mjs rankUniversities",
            "dependsOn": ["sourceScore", "id"],
            "methodVersion": quality.get("siteRankPolicy"),
        },
        "sourceRank": {
            "reproducible": False,
            "formula": "源快照 20251201 名次，原样保留；相同指标重复组合并后取最小来源名次",
            "dependsOn": ["上游评分库 total_score / rank（不在本仓库）"],
            "methodVersion": quality.get("sourceRankPolicy"),
        },
        "customRank（用户调权）": {
            "reproducible": True,
            "formula": "score = Σ metrics[k]*normalizedWeight[k]；tie_key=round(score*1e12)，竞争名次",
            "dependsOn": ["metrics.*", "用户权重"],
            "methodVersion": quality.get("customRankPolicy"),
        },
        "subject 旧学科榜分数/名次": {
            "reproducible": False,
            "formula": "旧版 2025 来源分数（0–100）与名次（1–2000），仅映射当前收录学校",
            "dependsOn": ["subjects/subject-*.json rows（legacy-2025）"],
            "methodVersion": "legacy-2025；scope=mapped-universities-top-2000",
        },
    }
    results.dependencies = deps

    gaps = [
        {
            "column": "metrics.*（五维原始分数）",
            "gap": "由上游 UniDataPipeline 从 20251201 快照归一化生成（含旧数据 log1p 映射）；本仓库仅含结果值，缺少原始来源分数与归一化分母，无法离线重算。",
            "evidence": "scripts/remote_catalog.py: METRICS/score[m+'_score']；docs/data-contract.md「旧数据的 log1p 映射尚未定稿」",
        },
        {
            "column": "sourceRank（源名次）",
            "gap": "源快照名次原样保留，未在收录集内重排；缺少上游完整排名表，无法离线复算 1..N 的原始名次。",
            "evidence": "quality.json sourceRankPolicy；docs/admission.md「来源名次不改写」",
        },
        {
            "column": "subject 学科榜分数/名次",
            "gap": "20 个学科文件标注 source=legacy-2025，属于旧版 2025 来源，不是新综合榜重算结果；缺少 2025 原始学科评分明细与版本说明，无法离线复算。",
            "evidence": "manifest.subjects；public/data/.../subjects/subject-1.json 的 source 字段",
        },
        {
            "column": "faculty（师资指标）/ 师生人数",
            "gap": "原始快照缺教师数 82 所、学生数 14 所；50 所有 THE 估算，6 所为历史院校。师资分值过低涉及归一化范围、异常分母、院校系统混用和既有口径错误，需独立修复与排名回归；估算不写入 faculty_count，前端仍用原始快照。",
            "evidence": "docs/population-backfill.md；reports/.../population-backfill/summary.json",
        },
    ]
    results.gaps = gaps

    ok = all(
        is_finite_number(u.get("sourceScore")) and all(m in u.get("metrics", {}) for m in METRICS)
        for u in universities
    )
    if ok:
        results.add(
            "scoring", "SCORING_DEP_OK", SEV_INFO,
            "评分依赖已记录：sourceScore/siteRank/自定义调权可离线复算；sourceRank、旧学科、师资原始口径为缺口",
            file=results.labels.get("manifest", "manifest.json"),
            pointer="selection + quality policies",
            reproducible=["sourceScore", "siteRank", "customRank"],
            gaps=[g["column"] for g in gaps],
        )


def check_explained_differences(results, manifest, quality, population_summary=None, population_unresolved=None):
    """逐项列出「已知但被解释」的差异，带证据位置，供差异清单完整呈现。"""
    quality_file = results.labels.get("quality", "quality.json")
    manifest_file = results.labels.get("manifest", "manifest.json")

    sel = quality.get("selection", {})
    results.add(
        "differences", "DIFF_SELECTION_FUNNEL", SEV_INFO,
        "选择漏斗：源行 {} → 源实体 {} → 身份通过 {} → 资料质量通过 {} → 最终收录 {}；"
        "未收录不代表不合格（可能缺资料、范围待确认或低于截取线）".format(
            quality.get("sourceRows"), quality.get("sourceUniversities"),
            sel.get("eligibleCount"), sel.get("qualityPassedCount"),
            len(quality.get("selectedIds", []))),
        file=quality_file, pointer="selection",
        sourceRows=quality.get("sourceRows"), sourceUniversities=quality.get("sourceUniversities"),
        selected=len(quality.get("selectedIds", [])),
    )

    collapsed = quality.get("collapsedDuplicates", [])
    results.add(
        "differences", "DIFF_COLLAPSED_DUPLICATES", SEV_INFO,
        "折叠重复：{} 组指标与总分完全一致的重复记录只展示一次，保留最小来源名次；"
        "来源名次因此出现间隔，未伪装为正式重发名次".format(len(collapsed)),
        file=quality_file, pointer="collapsedDuplicates[0..{}]".format(max(0, len(collapsed) - 1)),
        groups=[{"id": g.get("id"), "sourceRanks": g.get("sourceRanks"),
                 "retained": g.get("retainedSourceRank")} for g in collapsed],
    )

    excluded = quality.get("excluded", [])
    results.add(
        "differences", "DIFF_EXCLUDED_CONFLICT", SEV_INFO,
        "分数冲突隔离：{} 条（Sciences Po Q859363 的 academic_score / total_score 在不同行不一致）；"
        "完整原始行保留于质量报告，不选取冲突分数、源数据只读".format(len(excluded)),
        file=quality_file, pointer="excluded[0].rows",
        excluded=[{"id": e.get("id"), "reason": e.get("reason"),
                   "ranks": sorted({r.get("rank") for r in e.get("rows", [])})}
                  for e in excluded],
    )

    subjects = manifest.get("subjects", [])
    results.add(
        "differences", "DIFF_LEGACY_SUBJECTS", SEV_INFO,
        "旧学科版本：{} 个学科榜均为 source=legacy-2025、scope=mapped-universities-top-2000，"
        "保留旧版分数(0–100)与名次(1–2000)，不是新综合榜重算结果".format(len(subjects)),
        file=manifest_file, pointer="subjects[0..{}]".format(max(0, len(subjects) - 1)),
        sources=sorted({s.get("source") for s in subjects}),
        subjects=[{"id": s.get("id"), "name": s.get("name"), "count": s.get("count")} for s in subjects],
    )

    if population_summary is not None:
        ps = population_summary
        results.add(
            "differences", "DIFF_POPULATION_ESTIMATES", SEV_INFO,
            "师资/学生人数缺口：原始评分输入缺学生数 {}、缺教师数 {}；直接补学生 {}、教师 {}；"
            "{} 所有独立 THE 估算、{} 所为历史院校；仍缺学生 {}、教师 {}；rankingChanged={}。估算不写入 faculty_count，前端仍用原始快照".format(
                ps.get("initialMissing", {}).get("students"), ps.get("initialMissing", {}).get("faculty"),
                ps.get("directFilled", {}).get("students"), ps.get("directFilled", {}).get("faculty"),
                ps.get("facultyMissingWithTHEEstimate"), ps.get("historicalInstitutionsAmongMissing"),
                ps.get("remainingDirectMissing", {}).get("students"), ps.get("remainingDirectMissing", {}).get("faculty"),
                ps.get("rankingChanged")),
            file=results.labels.get("population", "population-summary.json"),
            pointer="summary.json",
            summary=ps,
        )
    if population_unresolved is not None:
        results.add(
            "differences", "DIFF_POPULATION_UNRESOLVED", SEV_INFO,
            "师资异常待核：{} 条记录仍缺明确直接人数，原因含无唯一直接来源但存在同源 THE 估算；"
            "需合并/停办身份审核，不自动重算排名".format(len(population_unresolved)),
            file=results.labels.get("population", "population-summary.json"),
            pointer="unresolved.json",
            samples=population_unresolved[:5], total=len(population_unresolved),
        )


def run_checks(ranking, manifest, quality, labels=None, paths=None,
               population_summary=None, population_unresolved=None):
    """运行全部检查，返回 Results。paths 仅用于 freeze 文件元数据。"""
    labels = labels or {}
    defaults = {
        "ranking": "ranking.json",
        "manifest": "manifest.json",
        "quality": "quality.json",
        "release_pointer": "release-pointer.json",
        "population": "population-summary.json",
    }
    merged = {**defaults, **labels}
    results = Results(merged)
    universities = ranking.get("universities", [])
    if paths:
        check_freeze(results, paths, ranking, manifest, quality)
    by_id = check_ids(results, universities)
    check_duplicates_and_missing(results, universities, manifest, quality, by_id)
    check_ranks(results, universities, manifest, quality)
    check_scores(results, universities)
    check_scoring_dependencies(results, universities, manifest, quality)
    check_explained_differences(results, manifest, quality, population_summary, population_unresolved)
    return results


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #
def write_outputs(results, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "version": "1.0",
        "release": results.meta.get("release"),
        "freeze": results.meta,
        "summary": results.summary(),
        "findings": results.findings,
        "scoringDependencies": results.dependencies,
        "gaps": results.gaps,
    }
    with open(out_dir / "baseline_diff.json", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    with open(out_dir / "baseline_diff.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check", "code", "severity", "message", "file", "pointer", "evidence_json"])
        for f in results.findings:
            ev = f["evidence"]
            writer.writerow([
                f["check"], f["code"], f["severity"], f["message"],
                ev.get("file", ""), ev.get("pointer", ""),
                json.dumps(ev, ensure_ascii=False),
            ])

    lines = [
        "# 千校基线校验差异清单", "",
        "本清单由 `baseline/tools/verify_baseline.py` 离线生成，输入为 `baseline/frozen/` 冻结快照。", "",
        "## 摘要", "",
        "- release: `{}`".format(results.meta.get("release")),
        "- 冻结文件数: {}".format(len(results.meta.get("files", {}))),
        "- 发现总数: {}（错误 {} / 警告 {} / 信息 {}；通过项 {}）".format(
            results.summary()["total"], results.summary()["errors"],
            results.summary()["warnings"], results.summary()["infos"],
            results.summary()["passed_checks"]),
        "", "## 逐项发现", "",
    ]
    for f in results.findings:
        ev = f["evidence"]
        loc = "{} {}".format(ev.get("file", ""), ev.get("pointer", "")).strip()
        lines.append("- **[{}] {} `{}`**：{}".format(
            f["severity"].upper(), f["check"], f["code"], f["message"]))
        if loc:
            lines.append("  - 证据位置：{}".format(loc))
        detail = {k: v for k, v in ev.items() if k not in ("file", "pointer")}
        if detail:
            lines.append("  - 证据：{}".format(json.dumps(detail, ensure_ascii=False)[:600]))
        lines.append("")
    lines += ["## 评分依赖与缺口", "",
              "详见 `baseline/docs/scoring_dependencies.md` 与 `baseline/README.md`。", ""]
    with open(out_dir / "baseline_diff.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return doc


# --------------------------------------------------------------------------- #
# 机构映射导出
# --------------------------------------------------------------------------- #
def write_mapping_outputs(ranking, quality, population_unresolved, out_dir):
    """导出机器可读的机构映射台账（阶段 0 交付之一）。

    单一 CSV 含四类记录，便于按 record_type 过滤：
      selected  : 收录千校 QID ↔ 来源名次 ↔ 本站名次 ↔ 来源分数
      collapsed : 12 组折叠重复中被合并掉的来源名次（指向保留名次）
      excluded  : 分数冲突隔离记录（Q859363）
      gap       : 师生缺口 79 条
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    collapsed = quality.get("collapsedDuplicates", [])
    excluded = quality.get("excluded", [])
    unresolved = population_unresolved or []

    path = out_dir / "institution_mapping.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "record_type", "qid", "source_rank", "site_rank", "source_score",
            "fields", "reason", "the_estimate", "retained_rank", "note",
        ])
        for u in sorted(ranking.get("universities", []),
                        key=lambda r: r.get("sourceRank", 0)):
            writer.writerow([
                "selected", u.get("id"), u.get("sourceRank"), u.get("siteRank"),
                u.get("sourceScore"), "", "", "", "",
                "eligible-quality-passed-top-1000",
            ])
        for g in collapsed:
            retained = g.get("retainedSourceRank")
            for rank in sorted(g.get("sourceRanks", [])):
                if rank != retained:
                    writer.writerow([
                        "collapsed", g.get("id"), rank, "", "", "", "",
                        "", retained, "identical-metrics-collapsed",
                    ])
                else:
                    writer.writerow([
                        "collapsed", g.get("id"), rank, "", "", "", "",
                        "", retained, "retained-minimum-source-rank",
                    ])
        for e in excluded:
            ranks = sorted({row.get("rank") for row in e.get("rows", [])
                            if isinstance(row.get("rank"), int)})
            writer.writerow([
                "excluded", e.get("id"), ";".join(str(r) for r in ranks), "", "",
                "", e.get("reason"), "", "", "conflicting-or-invalid-scores",
            ])
        for rec in unresolved:
            writer.writerow([
                "gap", rec.get("id"), "", "", "",
                ";".join(rec.get("fields", [])), rec.get("reason"),
                rec.get("hasSameSourceTHEEstimate"), "", rec.get("name", ""),
            ])
    return path


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    here = Path(__file__).resolve().parent.parent
    default_frozen = here / "frozen"
    parser = argparse.ArgumentParser(description="UniRank 阶段 0 离线基线校验器")
    parser.add_argument("--ranking", default=str(default_frozen / "ranking.json"))
    parser.add_argument("--manifest", default=str(default_frozen / "manifest.json"))
    parser.add_argument("--quality", default=str(default_frozen / "quality.json"))
    parser.add_argument("--release-pointer", default=str(default_frozen / "release-pointer.json"))
    parser.add_argument("--population-summary", default=str(default_frozen / "population-summary.json"))
    parser.add_argument("--population-unresolved", default=str(default_frozen / "population-unresolved.json"))
    parser.add_argument("--out-dir", default=str(here / "reports"))
    args = parser.parse_args(argv)

    paths = {
        "ranking": args.ranking,
        "manifest": args.manifest,
        "quality": args.quality,
        "release_pointer": args.release_pointer,
    }
    ranking = load_json(args.ranking)
    manifest = load_json(args.manifest)
    quality = load_json(args.quality)
    labels = {
        "ranking": Path(args.ranking).name,
        "manifest": Path(args.manifest).name,
        "quality": Path(args.quality).name,
        "population": Path(args.population_summary).name,
    }
    population_summary = None
    population_unresolved = None
    if Path(args.population_summary).is_file():
        population_summary = load_json(args.population_summary)
        paths["population_summary"] = args.population_summary
    if Path(args.population_unresolved).is_file():
        population_unresolved = load_json(args.population_unresolved)
        paths["population_unresolved"] = args.population_unresolved
    results = run_checks(
        ranking, manifest, quality, labels=labels, paths=paths,
        population_summary=population_summary,
        population_unresolved=population_unresolved,
    )
    doc = write_outputs(results, args.out_dir)
    mapping_path = write_mapping_outputs(
        ranking, quality, population_unresolved, args.out_dir
    )

    s = results.summary()
    print("release={} 学校数={}".format(results.meta.get("release"), results.meta.get("actualUniversityCount")))
    print("发现 {} 项：错误 {} / 警告 {} / 信息 {}；通过项 {}".format(
        s["total"], s["errors"], s["warnings"], s["infos"], s["passed_checks"]))
    for f in results.findings:
        if f["severity"] == SEV_ERROR:
            print("  ERROR {}: {}".format(f["code"], f["message"]))
    print("输出目录:", args.out_dir)
    print("机构映射台账:", mapping_path)
    return 1 if s["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

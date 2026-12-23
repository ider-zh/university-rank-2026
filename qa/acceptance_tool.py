#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline acceptance tool for school-profile-v1 trilingual outputs.

Compares one QID's zh/en/ja output (descriptionMd + infobox) against the
12-school original-text baseline in qa/baseline/baseline.json and reports
PASS / ERROR / 待核 / 缺口 findings with locatable snippets.

Hard boundaries: reads local files only. No network, no model, no writes to
production. Findings are internal diagnostics, never web-published copy.

Usage (from worktree root):
    python qa/acceptance_tool.py --profile <path.json> [--qid Q13371] [--json] [--out report.txt]
    python qa/acceptance_tool.py --profiles-dir <dir> [--json] [--out report.txt]
    python qa/acceptance_tool.py --self-test

Exit codes: 0 = no ERROR, 1 = at least one ERROR, 2 = usage/IO error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, asdict, field
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BASELINE = os.path.join(HERE, "baseline", "baseline.json")
LOCALES = ("zh", "en", "ja")
SCHEMA_VERSION = "school-profile-v1"

PASS = "PASS"
ERROR = "ERROR"
REVIEW = "待核"
GAP = "缺口"

NUMERIC_KEYS = {
    "students", "undergraduates", "postgraduates", "doctoral", "faculty",
    "staff", "endowment", "budget", "campusSize",
}
YEARS_KEYS = {"established", "founded"}
COUNT_KEYS = {"students", "undergraduates", "postgraduates", "doctoral", "faculty", "staff"}

CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}

ALLOWED_ROOT = {"schemaVersion", "release", "qid", "locales"}
ALLOWED_LOCALE = {"descriptionMd", "infobox"}
# Contract root fields only; anything else is an internal/evidence leak.
INTERNAL_FIELD_HINTS = {
    "evidence", "evidence_ids", "evidenceIds", "usage", "model",
    "promptVersion", "generationProfileHash", "sourceHash", "source_hash",
    "review", "audit", "provenance", "internal", "checkpoint", "sha256",
    "captured_at", "uri", "excerpt", "sourceSnapshot", "sourceUrls",
}

CURRENCY_PATTERNS = [
    (r"US\$", "USD"), (r"S\$", "SGD"), (r"\bUSD\b", "USD"), (r"\bJPY\b", "JPY"),
    (r"\bEUR\b", "EUR"), (r"\bGBP\b", "GBP"), (r"\bCNY\b", "CNY"),
    (r"\bRMB\b", "CNY"), (r"\bCHF\b", "CHF"), (r"\bSGD\b", "SGD"),
    (r"\bHKD\b", "HKD"), (r"\bAUD\b", "AUD"),
    (r"美元", "USD"), (r"日元", "JPY"), (r"英镑", "GBP"), (r"欧元", "EUR"),
    (r"人民币", "CNY"), (r"瑞士法郎", "CHF"), (r"新元", "SGD"), (r"港元", "HKD"),
    (r"£", "GBP"), (r"€", "EUR"), (r"\$", "USD"), (r"¥", "¥"),
]

UNIT_PATTERNS = [
    (r"十亿", "SCALE_B"), (r"hectares?", "AREA_HA"), (r"\bha\b", "AREA_HA"),
    (r"公顷", "AREA_HA"), (r"acres?", "AREA_ACRE"), (r"英亩", "AREA_ACRE"),
    (r"billion", "SCALE_B"), (r"million", "SCALE_M"), (r"百万", "SCALE_M"),
    (r"亿", "SCALE_100M"), (r"万", "SCALE_10K"),
]


def currency_tokens(s: str) -> set[str]:
    out: set[str] = set()
    for pat, canon in CURRENCY_PATTERNS:
        if re.search(pat, s or "", re.I):
            out.add(canon)
    return out


def unit_tokens(s: str) -> set[str]:
    out: set[str] = set()
    for pat, canon in UNIT_PATTERNS:
        if re.search(pat, s or "", re.I):
            out.add(canon)
    return out


MONTHS = {
    "january": "1", "february": "2", "march": "3", "april": "4", "may": "5",
    "june": "6", "july": "7", "august": "8", "september": "9", "october": "10",
    "november": "11", "december": "12", "jan": "1", "feb": "2", "mar": "3",
    "apr": "4", "jun": "6", "jul": "7", "aug": "8", "sep": "9", "sept": "9",
    "oct": "10", "nov": "11", "dec": "12",
}
MONETARY_KEYS = {"budget", "endowment"}
SCALE_MULT = {
    "billion": 1e9, "million": 1e6, "mio": 1e6, "mio.": 1e6, "mia": 1e9,
    "億": 1e8, "亿": 1e8, "万": 1e4, "萬": 1e4, "十亿": 1e9,
}
# Canonical field names so founded/established and aliases/formerNames align.
FIELD_ALIASES = {
    "established": "established", "founded": "established", "founded_year": "established",
    "formerNames": "formerNames", "aliases": "formerNames", "former_names": "formerNames",
    "campus": "campus", "campusSize": "campus", "campus_size": "campus",
    "affiliations": "affiliations", "affiliation": "affiliations",
    "alliance": "affiliations", "alliances": "affiliations",
    "students": "students", "undergrad": "undergraduates", "undergraduates": "undergraduates",
    "postgrad": "postgraduates", "postgraduates": "postgraduates", "doctoral": "doctoral",
    "faculty": "faculty", "staff": "faculty", "academic_staff": "faculty",
    "budget": "budget", "endowment": "endowment", "type": "type",
    "name": "name", "native_name": "name", "leader": "leader", "president": "leader",
    "motto": "motto", "location": "location", "website": "website",
}
RELATED_KEYS = {
    "students": ["undergraduates", "undergrad", "postgraduates", "postgrad", "doctoral"],
    "faculty": ["staff", "academic_staff"],
    "established": [],
}
# Equivalent forms for a few baseline anchor tokens; all matches are case-insensitive.
NAME_ALIASES = {
    "ETH Zurich": ["ETH Zurich", "ETH Zürich", "Eidgenössische Technische Hochschule"],
    "University of Göttingen": ["University of Göttingen", "Göttingen",
                                "ゲッティンゲン大学", "哥廷根大学"],
}

TOKEN_ALIASES = {
    "国王学院": ["国王学院", "英王学院", "國王學院", "king's college", "king’s college"],
    "京都帝国大学": ["京都帝国大学", "京都帝國大學", "kyoto imperial university",
                  "旧帝国大学", "舊帝國大學", "former imperial universities"],
    "Imperial Universities": ["imperial universities", "旧帝国大学", "舊帝國大學",
                              "former imperial universities"],
}


# Labels that bind a number to a specific student-count field in prose.
SUBJECT_FIELD_LABELS = {
    "undergraduates": ["本科生", "本科", "学部生", "undergraduate", "undergrad"],
    "postgraduates": ["研究生", "大学院生", "postgraduate", "postgrad", "graduate student"],
}

WORD_NUMBERS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "twenty": "20", "hundred": "100",
    "eins": "1", "zwei": "2", "drei": "3", "vier": "4", "fünf": "5",
    "sechs": "6", "sieben": "7", "acht": "8", "neun": "9", "zehn": "10",
}


def canon_key(key: str) -> str:
    return FIELD_ALIASES.get(key, key)


def month_normalized(s: str) -> str:
    """Normalize month names and English number words to digits for comparison."""
    out = s or ""
    for name, num in {**MONTHS, **WORD_NUMBERS}.items():
        out = re.sub(r"\b" + re.escape(name) + r"\b", num, out, flags=re.I)
    return out


def scale_pairs(text: str) -> dict[str, str]:
    """Map a raw number to its scale-normalized value when followed by 万/亿/million/billion."""
    pairs: dict[str, str] = {}
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(十亿|billion|million|mio\.?|mia|億|亿|万|萬)",
                         _norm_sep(text), re.I):
        raw = m.group(1).replace(",", "")
        pairs[raw] = f"{float(raw) * SCALE_MULT[m.group(2).lower()]:.8g}"
    return pairs


def qualified_years(text: str) -> set[str]:
    """Years used as era anchors (1949年后 / after 1949) are not precise facts."""
    out: set[str] = set()
    t = _norm_sep(text)
    for m in re.finditer(r"(?<!\d)((?:1[0-9]{3}|20[0-9]{2}))(?:年后|年後|年以后|年以後|年以降)", t):
        out.add(m.group(1))
    for m in re.finditer(r"\b(?:after|since)\s+((?:1[0-9]{3}|20[0-9]{2}))\b", t, re.I):
        out.add(m.group(1))
    for m in re.finditer(r"(?<!\d)((?:1[0-9]{3}|20[0-9]{2}))年代", t):
        out.add(m.group(1))
    for m in re.finditer(r"(?<!\d)((?:1[0-9]{3}|20[0-9]{2}))s\b", t, re.I):
        out.add(m.group(1))
    regnal = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
              "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}
    for m in re.finditer(r"([一二三四五六七八九十]+)世", t):
        if m.group(1) in regnal:
            out.add(regnal[m.group(1)])
    return out


def unsupported_numbers(text: str, allowed: set[str]) -> list[str]:
    """A raw number is supported if it or its scale-normalized form is in allowed."""
    pairs = scale_pairs(text)
    era = qualified_years(text)
    extras = []
    for n in extract_numbers(month_normalized(text)):
        if n in era or n in allowed or pairs.get(n) in allowed:
            continue
        if re.fullmatch(r"\d{5,}", n) and f"{float(n):.8g}" in allowed:
            continue
        extras.append(n)
    return extras


def _norm_sep(text: str) -> str:
    return re.sub(r"(?<=\d)'(?=\d)", ",", text or "")


def canonical_money(value: str) -> tuple[str, ...]:
    """Scale-normalized monetary values: 179亿 == 17.9 billion == 1.79e10."""
    out: set[str] = set()
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(十亿|billion|million|mio\.?|mia|億|亿|万|萬)",
                         _norm_sep(value), re.I):
        num = float(m.group(1).replace(",", ""))
        unit = m.group(2).lower()
        out.add(f"{num * SCALE_MULT[unit]:.8g}")
    return tuple(sorted(out))


def canonical_number_values(text: str) -> set[str]:
    """Raw numbers plus scale-normalized values (749万 == 7.49 million == 7.49e6)."""
    out: set[str] = set(extract_numbers(_norm_sep(text)))
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(十亿|billion|million|mio\.?|mia|億|亿|万|萬)",
                         _norm_sep(text), re.I):
        num = float(m.group(1).replace(",", ""))
        out.add(f"{num * SCALE_MULT[m.group(2).lower()]:.8g}")
    for n in list(out):
        if re.fullmatch(r"\d{5,}", n):
            out.add(f"{float(n):.8g}")
    return out


def money_amounts(value: str) -> tuple[str, ...]:
    """Amounts by monetary role. Adjacent compound units (20億5,100万) merge
    only when touching; separate restatements (2.051 billion (2'051 Mio. CHF))
    stay as separate representations and must agree."""
    out: set[str] = set()
    matches = list(re.finditer(
        r"(\d[\d,]*(?:\.\d+)?)\s*(十亿|billion|million|mio\.?|mia|億|亿|万|萬)",
        _norm_sep(value), re.I))
    i = 0
    while i < len(matches):
        total = float(matches[i].group(1).replace(",", "")) * SCALE_MULT[matches[i].group(2).lower()]
        j = i + 1
        while j < len(matches) and matches[j].start() == matches[j - 1].end():
            total += float(matches[j].group(1).replace(",", "")) * SCALE_MULT[matches[j].group(2).lower()]
            j += 1
        out.add(f"{total:.8g}")
        i = j
    return tuple(sorted(out))


ROLE_LABELS = {
    "academic": ["academic staff", "wissensch", "教学科研", "研究職員", "学术"],
    "professor": ["professors", "professor", "教授", "Professoren", "Professuren"],
    "employee": ["employees", "Mitarbeiter", "员工", "雇员"],
}
INCLUDE_WORDS = r"(?:including|mit|含む|含有|包括)"
EXCLUDE_WORDS = r"(?:excluding|ohne|不含|含まない|除外)"


def role_numbers(value: str) -> dict[str, set[str]]:
    """Numbers bound to a personnel role (academic vs professor vs employee)."""
    out: dict[str, set[str]] = {}
    for role, labels in ROLE_LABELS.items():
        nums: set[str] = set()
        for label in labels:
            for m in re.finditer(re.escape(label), value or "", re.I):
                window = value[max(0, m.start() - 35):m.end() + 25]
                best = None
                for nm in re.finditer(r"[\d][\d,']*", window):
                    n = nm.group(0).replace(",", "").replace("'", "")
                    if len(n) < 3:
                        continue
                    pos = max(0, m.start() - 35) + nm.start()
                    dist = pos if pos < m.start() else pos - m.end()
                    if best is None or dist < best[0]:
                        best = (dist, n)
                if best:
                    nums.add(best[1])
        out[role] = nums
    return out


def money_roles(value: str) -> list[tuple[str, str]]:
    """Ordered (amount, role) pairs: total first, then sub-amounts after
    'of which / davon / 其中 / うち'. Order matters; a set comparison would
    wrongly accept swapping the total with the third-party funding."""
    text = _norm_sep(value)
    parts = re.split(r"(?:of which|davon|其中|うち|うち|with)", text, flags=re.I)
    roles: list[tuple[str, str]] = []
    for idx, part in enumerate(parts):
        amounts = [a for a in money_amounts(part) if a]
        for a in amounts:
            pair = (a, "total" if idx == 0 else "sub")
            if pair not in roles:
                roles.append(pair)
    return roles


def money_equivalent(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """Two monetary signatures agree only if their amount sets match."""
    return set(a) == set(b)


def load_evidence(path: str) -> dict | None:
    if not path or not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


@dataclass
class Finding:
    check: str
    status: str
    locale: str | None = None
    message: str = ""
    candidateSnippet: str | None = None
    baselineSnippet: str | None = None
    sourceRef: dict | None = None

    def line(self) -> str:
        loc = f"[{self.locale}] " if self.locale else ""
        base = f"{self.status:4s} | {self.check} | {loc}{self.message}"
        if self.candidateSnippet:
            base += f"\n         产出片段: {self.candidateSnippet!r}"
        if self.baselineSnippet:
            base += f"\n         原文片段: {self.baselineSnippet!r}"
        if self.sourceRef:
            ref = self.sourceRef
            base += f"\n         回查: {ref.get('sourcePath')}"
            if ref.get("sourceField"):
                base += f" :: {ref['sourceField']}"
            if ref.get("sourceSnapshot"):
                base += f" @ {ref['sourceSnapshot']}"
        return base


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------

def cn_to_int(text: str) -> int | None:
    """Convert simple Chinese numerals (up to 万) to int, or None."""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total, section, number = 0, 0, 0
    for ch in text:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
        elif ch == "十":
            section += (number or 1) * 10
            number = 0
        elif ch == "百":
            section += (number or 1) * 100
            number = 0
        elif ch == "千":
            section += (number or 1) * 1000
            number = 0
        elif ch == "万":
            section += number
            total += (section or 1) * 10000
            section, number = 0, 0
        else:
            return None
    return total + section + number if (total + section + number) > 0 else None


def strip_md(s: str) -> str:
    return re.sub(r"\*\*|(?<!\*)\*(?!\*)", "", s or "")


def extract_numbers(s: str) -> list[str]:
    """Normalized numeric tokens (Arabic + simple Chinese numerals)."""
    text = re.sub(r"(?<=\d)'(?=\d)", ",", s or "")  # Swiss/German 23'000 separators
    out: list[str] = []
    for tok in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        norm = tok.replace(",", "").strip(".")
        if norm and norm not in out:
            out.append(norm)
    for m in re.finditer(r"[零一二三四五六七八九十百千万]{1,6}", text):
        tok = m.group(0)
        # 万/亿 immediately after digits are scale suffixes, not standalone numerals
        prev = s[m.start() - 1] if m.start() > 0 else ""
        if tok in ("万", "萬", "亿", "億") and prev.isdigit():
            continue
        val = cn_to_int(tok)
        if val is not None and str(val) not in out:
            out.append(str(val))
    return sorted(out, key=lambda x: (len(x), x))


def extract_years(s: str) -> list[str]:
    return sorted({y for y in re.findall(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)", s or "")})


def extract_big_numbers(s: str) -> list[str]:
    # 3+ digits only: month/day values such as 12 must not appear as count drift.
    return sorted({n.replace(",", "") for n in re.findall(r"\d{1,3}(?:,\d{3})+|\d{3,}", s or "")})


def signature(key: str, value: str) -> tuple[str, ...]:
    key = canon_key(key)
    if key == "established":
        return tuple(extract_years(value))
    if key in MONETARY_KEYS:
        return money_amounts(value)
    normalized = month_normalized(value)
    if key in NUMERIC_KEYS:
        return tuple(extract_big_numbers(normalized))
    return tuple(extract_numbers(normalized))


def norm_text(s: str) -> str:
    return re.sub(r"\s+", "", strip_md(s or "")).casefold()


# ---------------------------------------------------------------------------
# structural / markdown checks
# ---------------------------------------------------------------------------

def markdown_violations(s: str) -> list[str]:
    v: list[str] = []
    if re.search(r"<[A-Za-z/!][^>]*>", s):
        v.append("HTML 标签")
    if re.search(r"!\[[^\]]*\]\([^)]*\)", s):
        v.append("图片嵌入")
    if re.search(r"\[[^\]]*\]\([^)]*\)", s):
        v.append("外链")
    if re.search(r"javascript\s*:", s, re.I):
        v.append("javascript: 脚本")
    if re.search(r"^\s*#{1,6}\s", s, re.M):
        v.append("标题语法")
    if re.search(r"^\s*[-+]\s", s, re.M):
        v.append("列表语法")
    if re.search(r"^\s*>\s", s, re.M):
        v.append("引用语法")
    if "`" in s:
        v.append("代码语法")
    if "|" in s and re.search(r"\|[\s:|-]+\|", s):
        v.append("表格语法")
    if s.count("**") % 2:
        v.append("粗体标记不成对（残缺 Markdown）")
    if s.replace("**", "").count("*") % 2:
        v.append("斜体标记不成对（残缺 Markdown）")
    if s.count("[") != s.count("]"):
        v.append("方括号不成对（残缺 Markdown）")
    if s.count("(") != s.count(")"):
        v.append("圆括号不成对（残缺 Markdown）")
    return v


def website_violations(s: str) -> list[str]:
    s = (s or "").strip()
    if not re.fullmatch(r"https?://[^\s<>()\[\]{}]+", s):
        return ["website 必须是纯 HTTP(S) 地址，不得含空白、括注、Markdown 或 HTML"]
    return []


# ---------------------------------------------------------------------------
# main checker
# ---------------------------------------------------------------------------

class Checker:
    def __init__(self, profile: dict, baseline: dict, expected_qid: str | None = None,
                 target_release: str | None = None, evidence: dict | None = None):
        self.profile = profile if isinstance(profile, dict) else {}
        self.baseline = baseline
        self.expected_qid = expected_qid
        self.target_release = target_release or baseline.get("release")
        self.evidence = evidence if isinstance(evidence, dict) else None
        self.findings: list[Finding] = []
        self.school: dict | None = None
        self.allowed_numbers: set[str] = set()
        self.evidence_by_key: dict[str, set[str]] = {}
        self.evidence_raw_by_key: dict[str, list[str]] = {}
        self.state_evidence_by_key: dict[str, set[str]] = {}
        self.evidence_variants: set[str] = set()

    def add(self, check: str, status: str, message: str, *, locale: str | None = None,
            cand: str | None = None, base: str | None = None, ref: dict | None = None) -> None:
        self.findings.append(Finding(check, status, locale, message, cand, base, ref))

    def run(self) -> list[Finding]:
        self.findings = []
        self._structure()
        qid = self._resolve_qid()
        if qid is None:
            return self.findings
        self.school = next((s for s in self.baseline.get("schools", []) if s["qid"] == qid), None)
        if self.school is None:
            self.add("STRUCT.qid_in_baseline", ERROR,
                     f"QID {qid} 不在 12 校基准内，无法逐项对照")
            return self.findings
        self._evidence_setup()
        self._content()
        return self.findings

    def _evidence_setup(self) -> None:
        """Merge read-only backend evidence as localized, citable current-revision evidence.

        Only claim/field quotes, numeric format variants and documented conflicts
        are admitted; arbitrary full-text numbers are not whitelisted.
        """
        assert self.school is not None
        self.allowed_numbers = set(self.school.get("allowedNumbers", [])) | set(
            self.school.get("currentRevisionFieldNumbers", [])
        ) | set(self.school.get("stateLeadNumbers", []))
        # Generation-time lead sentences carry subject/qualifier-bound figures
        # (e.g. ETH "two campuses", "four research institutes").
        for src in self.school.get("stateSources", []):
            lead = src.get("leadExcerpt", "")
            if lead:
                self.allowed_numbers.update(canonical_number_values(month_normalized(lead)))
        self.evidence_by_key = {
            canon_key(k): set(v) for k, v in self.school.get("numberEvidenceByKey", {}).items()
        }
        # Generation-time state-cache field evidence, scoped to exact field keys.
        self.state_evidence_by_key = {}
        for key, entries in self.school.get("stateFieldEvidence", {}).items():
            for e in entries:
                vals = canonical_number_values(month_normalized(" ".join(str(n) for n in e.get("numbers", []))))
                self.state_evidence_by_key.setdefault(canon_key(key), set()).update(vals)
                # localized infobox field evidence (not arbitrary full text)
                self.allowed_numbers.update(vals)
        if not self.evidence:
            return
        self._check_evidence_binding()
        quotes: list[str] = []
        for obj in self.evidence.get("field_evidence", {}).values():
            if isinstance(obj, dict) and obj.get("quote"):
                quotes.append(str(obj["quote"]))
        for claim in self.evidence.get("claims", []):
            ev = claim.get("evidence", {}) if isinstance(claim, dict) else {}
            if ev.get("quote"):
                quotes.append(str(ev["quote"]))
        for c in self.evidence.get("conflicts", []):
            if isinstance(c, dict):
                quotes.extend(str(v) for v in c.get("values", []))
        for variant in self.evidence.get("numeric_format_variants", []):
            if isinstance(variant, dict) and variant.get("value") is not None:
                value = str(variant["value"])
                quotes.append(value)
                self.evidence_variants.update(canonical_number_values(value))
        for q in quotes:
            self.allowed_numbers.update(canonical_number_values(month_normalized(q)))
        for field, obj in self.evidence.get("field_evidence", {}).items():
            if not isinstance(obj, dict) or not obj.get("quote"):
                continue
            key = canon_key(field)
            quote = str(obj["quote"])
            self.evidence_by_key.setdefault(key, set()).update(
                canonical_number_values(month_normalized(quote))
            )
            self.evidence_raw_by_key.setdefault(key, []).append(quote)
        # claims/variants feed description-level allowance only; field evidence
        # stays scoped to its own field to avoid cross-semantic corroboration.

    def _check_evidence_binding(self) -> None:
        """evidence.source must bind to the same QID/revision/sha as the cached wikitext."""
        src = self.evidence.get("source", {})
        if not isinstance(src, dict):
            self.add("STRUCT.evidence_binding", ERROR, "evidence.source 缺失或非法")
            return
        qid = self.profile.get("qid")
        if not src.get("qid"):
            self.add("STRUCT.evidence_binding", ERROR,
                     "evidence.source.qid 缺失：来源溯源 QID 是绑定证据的关键字段")
        elif src["qid"] != qid:
            self.add("STRUCT.evidence_binding", ERROR,
                     f"evidence.source.qid={src['qid']} 与产出 qid={qid} 不一致")
        revisions = src.get("revisions")
        if not isinstance(revisions, dict) or not revisions:
            self.add("STRUCT.evidence_binding", ERROR,
                     "evidence.source.revisions 缺失或为空：无法绑定正文修订")
            revisions = {}
        shas = src.get("sha256")
        if not isinstance(shas, dict) or not shas:
            self.add("STRUCT.evidence_binding", ERROR,
                     "evidence.source.sha256 缺失或为空：无法校验正文 SHA")
            shas = {}
        for lang in revisions:
            if lang not in shas:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence.source.sha256 缺少 {lang} 语种（与 revisions 不配套）")
        for lang in shas:
            if lang not in revisions:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence.source.revisions 缺少 {lang} 语种（与 sha256 不配套）")
        binding = self.school.get("stateRevisionBinding", {}) if self.school else {}
        # Independent expected source set: a language with a revision/SHA in the
        # baseline must not be dropped wholesale from the evidence source.
        for lang in binding:
            if lang not in revisions:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence.source.revisions 整语种缺失 {lang}（基准预期来源集合含该语种修订）")
            if lang not in shas:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence.source.sha256 整语种缺失 {lang}（基准预期来源集合含该语种 SHA）")
        for lang, rev in revisions.items():
            b = binding.get(lang)
            if not b:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence 修订 {lang}={rev} 在基准 state 缓存中无对应绑定")
                continue
            if b["revisionId"] != rev:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence 修订错配：{lang}={rev}，基准 state 缓存={b['revisionId']}；"
                         f"不得用旧修订字段（如 9,761/26,888）否定当前修订（9,164/26,009）",
                         base=f"cachePath={b['cachePath']}")
            sha = shas.get(lang)
            if sha and sha != b["bodySha256"]:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"evidence 正文 SHA 错配：{lang}={sha}，缓存={b['bodySha256']}")
        for field, obj in (self.evidence.get("field_evidence") or {}).items():
            if not isinstance(obj, dict):
                continue
            fq = obj.get("revision_id")
            lang = obj.get("lang")
            expected = (src.get("revisions") or {}).get(lang)
            if fq and expected and fq != expected:
                self.add("STRUCT.evidence_binding", ERROR,
                         f"field_evidence[{field}] revision_id={fq} 与 source.revisions[{lang}]={expected} 不一致")

    def _resolve_qid(self) -> str | None:
        qid = self.profile.get("qid")
        if not isinstance(qid, str) or not re.fullmatch(r"Q[1-9][0-9]*", qid):
            self.add("STRUCT.qid_format", ERROR, f"缺少合法 qid（实际 {qid!r}）")
            return None
        if self.expected_qid and qid != self.expected_qid:
            self.add("STRUCT.qid_match", ERROR,
                     f"qid 与请求/文件名不一致：产出 {qid}，期望 {self.expected_qid}")
        return qid

    def _structure(self) -> None:
        p = self.profile
        sv = p.get("schemaVersion")
        if sv != SCHEMA_VERSION:
            self.add("STRUCT.schemaVersion", ERROR,
                     f"schemaVersion 必须为 {SCHEMA_VERSION}（实际 {sv!r}）")
        else:
            self.add("STRUCT.schemaVersion", PASS, f"schemaVersion={SCHEMA_VERSION}")

        release = p.get("release")
        if not isinstance(release, str) or not re.match(r"^[A-Za-z0-9._-]+$", release or ""):
            self.add("STRUCT.release", ERROR, f"release 缺失或非法（实际 {release!r}）")
        elif release != self.target_release:
            self.add("STRUCT.release", ERROR,
                     f"release 版本错配：产出 {release}，目标/基准 {self.target_release}；阻断切换正式输出")
        else:
            self.add("STRUCT.release", PASS, f"release={release}")

        # Internal / evidence fields must not leak into the published shape.
        leaked_root = [k for k in p if k not in ALLOWED_ROOT and not str(k).startswith("_")]
        if leaked_root:
            self.add("STRUCT.internal_field_leak", ERROR,
                     f"产出含内部/非契约字段：{leaked_root}（证据与内部字段不得进入发布物）",
                     cand=str(leaked_root))
        else:
            self.add("STRUCT.internal_field_leak", PASS, "根字段仅限 schemaVersion/release/qid/locales")

        locales = p.get("locales")
        if not isinstance(locales, dict):
            self.add("STRUCT.locales_shape", ERROR, "locales 必须是对象")
            return
        missing = [l for l in LOCALES if l not in locales]
        if missing:
            self.add("STRUCT.locales_complete", ERROR, f"缺少语种：{missing}（三语完整为阻塞项）")
        else:
            self.add("STRUCT.locales_complete", PASS, "zh/en/ja 三语齐全")

        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict):
                self.add("STRUCT.locale_shape", ERROR, f"{loc} 不是对象（缺失或空行）", locale=loc)
                continue
            leaked_locale = [k for k in obj if k not in ALLOWED_LOCALE and not str(k).startswith("_")]
            if leaked_locale:
                self.add("STRUCT.internal_field_leak", ERROR,
                         f"{loc} 含内部/非契约字段：{leaked_locale}", locale=loc)
            desc = obj.get("descriptionMd")
            if not isinstance(desc, str) or not desc.strip():
                self.add("STRUCT.descriptionMd_nonempty", ERROR,
                         "descriptionMd 缺失或为空字符串", locale=loc)
            ib = obj.get("infobox")
            if not isinstance(ib, list) or len(ib) == 0:
                self.add("STRUCT.infobox_present", ERROR,
                         "infobox 缺失或为空数组（基准该校准有原始字段）", locale=loc)
                continue

            keys: list[str] = []
            for i, item in enumerate(ib):
                if not isinstance(item, dict):
                    self.add("STRUCT.infobox_item", ERROR,
                             f"infobox[{i}] 为空行/None 等非对象项，已跳过", locale=loc)
                    continue
                key = item.get("key")
                if not isinstance(key, str) or not key:
                    self.add("STRUCT.infobox_item", ERROR,
                             f"infobox[{i}] 缺少合法 key", locale=loc)
                    continue
                keys.append(key)
                if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
                    self.add("STRUCT.key_snake_case", ERROR,
                             f"infobox[{i}] key `{key}` 不是稳定 snake_case", locale=loc)
                label = item.get("label")
                if not isinstance(label, str) or not label.strip():
                    self.add("STRUCT.label_nonempty", ERROR,
                             f"infobox[{i}]（{key}）label 为空", locale=loc)
                else:
                    lv = markdown_violations(label)
                    if lv:
                        self.add("MARKDOWN.infobox_label", ERROR,
                                 f"infobox[{i}]（{key}）label 含 HTML/链接等违规内容：{'、'.join(lv)}",
                                 locale=loc, cand=label)
                val = item.get("valueMd")
                if not isinstance(val, str) or not val.strip():
                    self.add("STRUCT.valueMd_nonempty", ERROR,
                             f"infobox[{i}]（{key}）valueMd 缺失或为空", locale=loc)
                else:
                    vv = markdown_violations(val)
                    if vv:
                        self.add("MARKDOWN.infobox_value", ERROR,
                                 f"infobox[{i}]（{key}）valueMd 违规：{'、'.join(vv)}；仅允许段落/换行/粗体/斜体",
                                 locale=loc, cand=val[:160])

            dup = sorted({k for k in keys if keys.count(k) > 1})
            if dup:
                self.add("STRUCT.duplicate_key", ERROR,
                         f"同一语种 infobox 出现重复 key：{dup}", locale=loc, cand=str(keys))

        # key order across locales (guarded against missing locales)
        seqs: dict[str, list[str]] = {}
        for loc in LOCALES:
            obj = locales.get(loc)
            if isinstance(obj, dict) and isinstance(obj.get("infobox"), list):
                seqs[loc] = [
                    i.get("key") for i in obj["infobox"]
                    if isinstance(i, dict) and isinstance(i.get("key"), str)
                ]
        if seqs:
            first = next(iter(seqs.values()))
            if len(seqs) >= 2 and any(s != first for s in seqs.values()):
                detail = "; ".join(f"{k}={v}" for k, v in seqs.items())
                self.add("STRUCT.key_order", ERROR, f"三语 infobox key 顺序不一致：{detail}")
            elif len(seqs) == 3:
                self.add("STRUCT.key_order", PASS, f"三语 key 顺序一致（{len(first)} 项）")

    def _content(self) -> None:
        assert self.school is not None
        locales = self.profile.get("locales", {})
        s = self.school

        # baseline ja original gap (not a candidate error)
        if s["lead"]["ja"]["status"] != "ok" or s["infobox"]["ja"]["status"] != "ok":
            self.add("BASELINE.ja_original", GAP,
                     "本地缓存无 ja 导语/Infobox 原文，ja 仅做结构与跨语一致性检查；原文对照待补证据",
                     locale="ja", ref={"sourcePath": "qa/baseline/BASELINE_NOTES.md"})

        # curated boundary / old-version reminders
        for b in s.get("boundaries", []):
            self.add("BASELINE.boundary", REVIEW,
                     f"[{b['type']}/{b['key']}] {b['detail']}",
                     cand=None, base=str(b.get("snippets", "")),
                     ref={"sourcePath": s["qid"] + " 基准", "sourceField": b.get("source")})

        # 旧快照与当前修订字段冲突：留待核，既不直接判错也不自动放行
        for c in s.get("snapshotCurrentConflicts", []):
            self.add("FACT.snapshot_conflict", REVIEW,
                     f"{c['key']}[{c['language']}] 旧快照 {c['oldNumbers']} 与当前修订字段 "
                     f"{c['liveNumbers']} 冲突，留待核（不阻断、不自动放行）",
                     locale=c["language"], cand=c["liveValue"][:120], base=c["oldValue"][:120],
                     ref={"sourcePath": c["cachePath"], "sourceField": f"live field {c['key']}",
                          "sourceSnapshot": f"rev {c['revisionId']}"})

        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict):
                continue
            desc = obj.get("descriptionMd") if isinstance(obj.get("descriptionMd"), str) else ""
            self._markdown(loc, desc)
            self._subject(loc, desc, s)
            self._numbers(loc, desc, s)
            self._required_tokens(loc, desc, s)

        self._subject_number_collision(locales)
        self._description_field_semantics(locales)
        self._ja_not_copied(locales)
        self._infobox_numbers(s, locales)
        self._website()
        self._value_consistency(s, locales)
        self._cross_language(s, locales)
        self._currency_unit_drift(locales)

    def _subject_number_collision(self, locales: dict) -> None:
        """The same headcount must not be bound to both students and employees."""
        groups = {
            "students": ["学生", "在校生", "在籍者", "students", "Studierende"],
            "staff": ["雇员", "员工", "职工", "雇有", "雇用", "employees", "Personen", "beschäftigt"],
        }
        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict) or not isinstance(obj.get("descriptionMd"), str):
                continue
            text = obj["descriptionMd"]
            # Direct subject-bound patterns (qualifier 「约/以上」 preserved).
            direct = {
                "students": [r"(?:学生|在籍).{0,24}?([\d][\d,']*)\s*人",
                             r"([\d][\d,']*)\s*students?\b"],
                "staff": [r"([\d][\d,']*)\s*人以上?\s*(?:を|の)?\s*雇用",
                          r"雇(?:有|用).{0,12}?([\d][\d,']*)",
                          r"([\d][\d,']*)\s*employees?\b"],
            }
            found: dict[str, set[str]] = {}
            for group, patterns in direct.items():
                for pat in patterns:
                    for m in re.finditer(pat, text, re.I):
                        n = m.group(1).replace(",", "").replace("'", "")
                        if len(n) >= 3:
                            found.setdefault(group, set()).add(n)
            for group, labels in groups.items():
                nums: set[str] = set()
                for label in labels:
                    cjk = any("\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff"
                              for ch in label)
                    for m in re.finditer(re.escape(label), text, re.I):
                        window = text[max(0, m.start() - 35):m.end() + 45]
                        best = None
                        for nm in re.finditer(r"[\d][\d,']*", window):
                            n = nm.group(0).replace(",", "").replace("'", "")
                            if len(n) < 3:
                                continue
                            pos = max(0, m.start() - 35) + nm.start()
                            dist = pos if pos < m.start() else pos - m.end()
                            if best is None or dist < best[0]:
                                best = (dist, n)
                        if best:
                            nums.add(best[1])
                found.setdefault(group, set()).update(nums)
            collide = found.get("students", set()) & found.get("staff", set())
            if collide:
                self.add("FACT.subject_number_collision", ERROR,
                         f"主体错配：{loc} 正文把同一数值 {sorted(collide)} 同时用于学生与雇员",
                         locale=loc, cand=text[:180])

    def _description_field_semantics(self, locales: dict) -> None:
        """A number bound to undergrad/postgrad in prose must match that field.

        Swapping 9,164 and 26,009 keeps the number set valid but assigns them to
        the wrong field; that is a field-semantic error, not a clean PASS.
        """
        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict) or not isinstance(obj.get("descriptionMd"), str):
                continue
            text = obj["descriptionMd"]
            for field, labels in SUBJECT_FIELD_LABELS.items():
                expected = set(self.state_evidence_by_key.get(field, set()))
                if not expected:
                    continue
                other = "postgraduates" if field == "undergraduates" else "undergraduates"
                other_nums = set(self.state_evidence_by_key.get(other, set()))
                for label in labels:
                    label_cjk = any("\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff"
                                    for ch in label)
                    pattern = re.escape(label) if label_cjk else re.escape(label) + r"\b"
                    for m in re.finditer(pattern, text, re.I):
                        found: list[str] = []
                        is_cjk = any("\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff"
                                     for ch in label)
                        if is_cjk:
                            # CJK: 「本科生9,164人」— number follows the label
                            after = text[m.end():m.end() + 14]
                            ma = re.match(r"[^0-9]{0,6}([\d][\d,]*)", after)
                            if ma:
                                found.append(ma.group(1).replace(",", ""))
                        else:
                            # English: 「9,164 undergraduate」— number precedes the label
                            # Skip "undergraduate faculties/programs" (not a headcount).
                            tail = text[m.end():m.end() + 24]
                            if re.match(r"\s+(?:faculties|faculty|schools?|colleges?|programs?|"
                                        r"courses?|degrees?|education|admission)", tail, re.I):
                                continue
                            before = text[max(0, m.start() - 16):m.start()]
                            mb = re.search(r"([\d][\d,]*)\s*$", before)
                            if mb:
                                found.append(mb.group(1).replace(",", ""))
                        for num in found:
                            if len(num) < 3:  # 2-digit fragments are not headcounts
                                continue
                            if num in expected:
                                continue
                            if num in other_nums or num in self.allowed_numbers:
                                self.add("FACT.field_semantics", ERROR,
                                         f"字段语义错配：{loc} 正文把 {num} 归于 {field}（标签 {label}），"
                                         f"但当前修订字段证据为 {sorted(expected)[:5]}；人数互换/主体错配不放行",
                                         locale=loc, cand=text[max(0, m.start() - 30):m.end() + 30])

    def _ja_not_copied(self, locales: dict) -> None:
        obj_ja = locales.get("ja")
        obj_en = locales.get("en")
        if not isinstance(obj_ja, dict) or not isinstance(obj_en, dict):
            return
        ja = obj_ja.get("descriptionMd")
        en = obj_en.get("descriptionMd")
        if not isinstance(ja, str) or not isinstance(en, str) or not ja.strip() or not en.strip():
            return
        if norm_text(ja) == norm_text(en):
            self.add("FACT.ja_not_copied", ERROR,
                     "ja 正文与 en 完全相同（疑似复制），ja 必须为真实日文",
                     locale="ja", cand=ja[:160], base=en[:160])
        else:
            self.add("FACT.ja_not_copied", PASS, "ja 正文与 en 不同", locale="ja")

    def _currency_unit_drift(self, locales: dict) -> None:
        """同一字段在不同语言的币种/单位不一致 → ERROR（含新增字段）。"""
        keys: set[str] = set()
        vals: dict[str, dict[str, str]] = {}
        for loc in LOCALES:
            obj = locales.get(loc)
            vals[loc] = {}
            if not isinstance(obj, dict) or not isinstance(obj.get("infobox"), list):
                continue
            for item in obj["infobox"]:
                if not isinstance(item, dict):
                    continue
                key = item.get("key")
                val = item.get("valueMd")
                if isinstance(key, str) and isinstance(val, str):
                    keys.add(key)
                    vals[loc][key] = val
        for key in sorted(keys):
            cur = {loc: currency_tokens(vals[loc][key]) for loc in LOCALES
                   if key in vals[loc] and currency_tokens(vals[loc][key])}
            if len(cur) >= 2 and len({frozenset(v) for v in cur.values()}) > 1:
                detail = "; ".join(f"{k}={sorted(v)}" for k, v in cur.items())
                self.add("FACT.currency_drift", ERROR,
                         f"跨语币种不一致（{key}）：{detail}", cand=detail)
            unit = {loc: unit_tokens(vals[loc][key]) for loc in LOCALES
                    if key in vals[loc] and unit_tokens(vals[loc][key])}
            ckey = canon_key(key)
            if ckey in MONETARY_KEYS:
                money = {loc: money_amounts(vals[loc][key]) for loc in unit}
                values = [v for v in money.values() if v]
                if len(values) >= 2 and all(money_equivalent(values[0], v) for v in values[1:]):
                    continue  # 179亿/17.9 billion/20億5,100万：单位不同但量级同一，非漂移
            if len(unit) >= 2 and len({frozenset(v) for v in unit.values()}) > 1:
                detail = "; ".join(f"{k}={sorted(v)}" for k, v in unit.items())
                self.add("FACT.unit_drift", ERROR,
                         f"跨语单位/量级不一致（{key}）：{detail}", cand=detail)

    def _markdown(self, loc: str, desc: str) -> None:
        v = markdown_violations(desc)
        if v:
            self.add("MARKDOWN.allowed_only", ERROR,
                     f"Markdown 违规：{'、'.join(v)}；仅允许段落/换行/粗体/斜体",
                     locale=loc, cand=desc[:160])
        else:
            self.add("MARKDOWN.allowed_only", PASS, "Markdown 仅段落/换行/粗体/斜体，无 HTML/外链/脚本", locale=loc)

    def _subject(self, loc: str, desc: str, s: dict) -> None:
        expected = [n for vals in s["expectedNames"].values() for n in vals if n]
        forbidden = [n for n in s.get("forbiddenNames", []) if n]
        has_expected = any(
            any(f.casefold() in desc.casefold() for f in NAME_ALIASES.get(n, [n]))
            for n in expected
        )
        has_forbidden = any(n in desc for n in forbidden)
        if not expected:
            self.add("FACT.subject", GAP, "基准无该语种可核实校名，主体检查待补证据", locale=loc)
            return
        if not has_expected and has_forbidden:
            self.add("FACT.subject", ERROR,
                     f"错误主体：未出现本校名，却出现禁用的他校/关联机构名 {[n for n in forbidden if n in desc]}",
                     locale=loc, cand=desc[:160])
        elif not has_expected:
            self.add("FACT.subject", ERROR, "错误主体/身份缺失：产出未出现基准可核实的本校名",
                     locale=loc, cand=desc[:160], base=str(s["names"]))
        elif has_forbidden:
            self.add("FACT.subject", REVIEW,
                     f"出现本校名，但同时出现他校/关联机构名 {[n for n in forbidden if n in desc]}，需人工确认非主体混淆",
                     locale=loc, cand=desc[:160])
        else:
            self.add("FACT.subject", PASS, "主体与基准校名一致", locale=loc)

    def _numbers(self, loc: str, desc: str, s: dict) -> None:
        # 当前修订字段证据（live infobox 字段）与旧快照分开：字段中已存在的数值视为有据；
        # 旧快照与当前冲突的另报 FACT.snapshot_conflict 待核，不在此判错或放行全文数字。
        allowed = self.allowed_numbers
        extra = unsupported_numbers(desc, allowed)
        if extra:
            self.add("FACT.no_unsupported_addition", ERROR,
                     f"无据新增：产出含原文基准与当前修订字段证据均未出现的数值 {extra}",
                     locale=loc, cand=desc[:160],
                     base="字段证据见 baseline.json allowedNumbers + currentRevisionFieldNumbers")
        else:
            self.add("FACT.no_unsupported_addition", PASS,
                     "产出数值均可在原文基准或当前修订字段证据中回查", locale=loc)
        anchors = s.get("eraAnchors", {})
        if anchors.get("years"):
            bad = sorted(qualified_years(desc) - set(anchors["years"]))
            if bad:
                self.add("FACT.era_anchor_mismatch", ERROR,
                         f"时间锚点错配：{loc} 正文用 after/年后 锚点 {bad}，"
                         f"基准锚点为 {anchors['years']}（{anchors.get('detail', '')}）",
                         locale=loc, cand=desc[:160],
                         base=str(anchors.get("source", "")))

    def _personnel_roles(self, key: str, val: str, loc: str) -> None:
        """Academic staff / professors / employees are distinct roles with
        distinct counts; swapping them or flipping including/excluding is ERROR."""
        expected = self.school.get("fieldRoleEvidence", {}).get(key, {}) if self.school else {}
        cand = role_numbers(val)
        for role, nums in expected.items():
            if not nums or not cand.get(role):
                continue
            if not cand[role] & set(nums):
                self.add("FACT.role_number_mismatch", ERROR,
                         f"人员角色错配：{key}[{loc}] 的 {role} 人数 {sorted(cand[role])} "
                         f"与当前修订字段证据 {sorted(set(nums))[:6]} 不符（不得对调科研人员与教授）",
                         locale=loc, cand=val[:140],
                         base=f"state field evidence {role}={sorted(set(nums))[:6]}")
        # including/excluding professors must match the evidence qualifier
        raw_values = []
        for entry in self.school.get("stateFieldEvidence", {}).get(key, []) if self.school else []:
            raw_values.append(str(entry.get("rawValue", "")))
        for q in raw_values:
            ev_exclude = bool(re.search(EXCLUDE_WORDS + r"[^.;]{0,30}(?:Prof|教授)", q, re.I))
            ev_include = bool(re.search(INCLUDE_WORDS + r"[^.;]{0,30}(?:Prof|教授)", q, re.I))
            if not (ev_exclude or ev_include):
                continue
            cand_exclude = bool(re.search(EXCLUDE_WORDS + r"\s*(?:professors?|教授|Prof)", val, re.I))
            cand_include = bool(re.search(INCLUDE_WORDS + r"\s*(?:professors?|教授|Prof)", val, re.I))
            if cand_include and not cand_exclude and ev_exclude and not ev_include:
                self.add("FACT.inclusion_mismatch", ERROR,
                         f"包含/排除错配：{key}[{loc}] 产出 including professors，"
                         "当前修订字段证据为 excluding professors（不含教授）",
                         locale=loc, cand=val[:140], base=q[:140])
            break

    def _infobox_numbers(self, s: dict, locales: dict) -> None:
        """Infobox numbers must match evidence for the SAME field semantics.

        A founding year cannot justify a student count; a statistical year
        cannot justify a founding year; an arbitrary new number is unsupported.
        """
        evidence = self.evidence_by_key
        founding = set(s.get("foundingYears", []))
        statistical = set(s.get("statisticalYears", []))
        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict) or not isinstance(obj.get("infobox"), list):
                continue
            for item in obj["infobox"]:
                if not isinstance(item, dict):
                    continue
                key = item.get("key")
                val = item.get("valueMd")
                if not isinstance(key, str) or not isinstance(val, str):
                    continue
                ckey = canon_key(key)
                nums = canonical_number_values(month_normalized(val))
                if not nums:
                    continue
                if ckey in COUNT_KEYS and nums and all(n in founding for n in nums):
                    self.add("FACT.field_semantics", ERROR,
                             f"字段语义错误：{key} 用建校年 {nums} 当人数证据",
                             locale=loc, cand=val[:120])
                    continue
                if ckey == "established" and nums and all(n in statistical for n in nums):
                    self.add("FACT.field_semantics", ERROR,
                             f"字段语义错误：{key} 用统计年 {nums} 当建校年",
                             locale=loc, cand=val[:120])
                    continue
                allowed = (set(evidence.get(ckey, []))
                           | set(self.state_evidence_by_key.get(ckey, set()))
                           | set(self.school.get("stateLeadNumbers", []))
                           | self.evidence_variants)
                # A breakdown may add numbers only from a related field's evidence.
                related = set(self.state_evidence_by_key.get(key, set()))
                for rk in RELATED_KEYS.get(key, RELATED_KEYS.get(ckey, [])):
                    related.update(self.state_evidence_by_key.get(rk, set()))
                    related.update(evidence.get(rk, set()))
                # Year/semester must match the generation-time field evidence.
                state_years = {y for y in self.state_evidence_by_key.get(ckey, set())
                               if re.fullmatch(r"\d{4}", y) and 1900 <= int(y) <= 2100}
                for q in self.evidence_raw_by_key.get(ckey, []):
                    state_years.update(extract_years(q))
                cand_years = {y for y in extract_years(val) if 1900 <= int(y) <= 2100}
                if state_years and cand_years and not (cand_years & state_years):
                    self.add("FACT.year_mismatch", ERROR,
                             f"错年/学期错配：{key} 产出年份 {sorted(cand_years)}，"
                             f"当前修订字段证据 {sorted(state_years)}",
                             locale=loc, cand=val[:120])
                    continue
                if ckey == "faculty":
                    self._personnel_roles(key, val, loc)
                if ckey in MONETARY_KEYS:
                    # Roles are ordered: total vs third-party funding must stay
                    # in the evidence order; a set comparison would hide a swap.
                    cand_roles = money_roles(val)
                    for q in self.evidence_raw_by_key.get(ckey, []):
                        ref_roles = money_roles(q)
                        if len(ref_roles) >= 2 and len(cand_roles) >= 2 and cand_roles != ref_roles:
                            self.add("FACT.money_role_mismatch", ERROR,
                                     f"金额角色错配：{key} 产出 {cand_roles}，证据 {ref_roles}；"
                                     "预算总额与外部资金不得互换",
                                     locale=loc, cand=val[:140], base=q[:140])
                            break
                    # Role-based: each amount representation must itself be
                    # evidenced. No arbitrary subset-sum equivalence.
                    allowed_amounts: set[str] = set()
                    for a in allowed:
                        allowed_amounts.update(money_amounts(a))
                    for q in self.evidence_raw_by_key.get(ckey, []):
                        allowed_amounts.update(money_amounts(q))
                    cand_money = money_amounts(val)
                    extra = [n for n in cand_money if n not in allowed_amounts]
                    if extra:
                        self.add("FACT.no_unsupported_addition", ERROR,
                                 f"无据新增：{key} 含同字段证据未出现的金额量级 {extra}",
                                 locale=loc, cand=val[:120],
                                 base=f"字段证据见 baseline.json numberEvidenceByKey[{ckey}]")
                    continue
                extra = unsupported_numbers(val, allowed)
                if extra and all(n in related for n in extra):
                    extra = []
                if extra:
                    self.add("FACT.no_unsupported_addition", ERROR,
                             f"无据新增：{key} 含同字段证据未出现的数值 {extra}",
                             locale=loc, cand=val[:120],
                             base=f"字段证据见 baseline.json numberEvidenceByKey[{ckey}]")

    def _required_tokens(self, loc: str, desc: str, s: dict) -> None:
        review = s.get("reviewTokens", {})
        review_missing = [t for t in review.get(loc, [])
                          if t.casefold() not in desc.casefold()]
        if review_missing:
            self.add("FACT.review_token", REVIEW,
                     f"{review.get('detail', '历史口径/旧称缺口')}：{loc} 缺 {review_missing}",
                     locale=loc, cand=desc[:120])
        tokens = s.get("requiredTokens", {}).get(loc, [])
        if not tokens:
            self.add("FACT.key_parenthesis", GAP, "该语种无可核实锚点词（ja 原文缺口），关键括注检查待补证据", locale=loc)
            return
        low = desc.casefold()
        missing = []
        for t in tokens:
            forms = TOKEN_ALIASES.get(t, [t])
            if not any(f.casefold() in low for f in forms):
                missing.append(t)
        if missing:
            self.add("FACT.key_parenthesis", ERROR,
                     f"关键括号/括注信息丢失：缺少锚点内容 {missing}",
                     locale=loc, cand=desc[:160], base=str(tokens))
        else:
            self.add("FACT.key_parenthesis", PASS, "关键括注锚点内容齐全", locale=loc)

    def _website(self) -> None:
        locales = self.profile.get("locales", {})
        for loc in LOCALES:
            obj = locales.get(loc)
            if not isinstance(obj, dict):
                continue
            found = False
            for item in obj.get("infobox", []) if isinstance(obj.get("infobox"), list) else []:
                if isinstance(item, dict) and item.get("key") == "website":
                    found = True
                    val = item.get("valueMd", "")
                    v = website_violations(val)
                    if v:
                        self.add("WEBSITE.valid", ERROR, f"{'；'.join(v)}", locale=loc, cand=str(val))
                    else:
                        self.add("WEBSITE.valid", PASS, f"website={val.strip()}", locale=loc)
            if not found:
                base = next((f for f in self.school.get("keyFacts", []) if f["key"] == "website"), None)
                base_val = base["values"].get(loc, {}).get("value") if base else None
                self.add("WEBSITE.valid", REVIEW,
                         "infobox 未提供 website 键（基准在 profile 层有官网地址）",
                         locale=loc, base=str(base_val))

    def _value_consistency(self, s: dict, locales: dict) -> None:
        flagged = {(o["locale"], o["key"]) for o in s.get("oldVersionLost", [])}
        conflicted = {canon_key(c["key"]) for c in s.get("snapshotCurrentConflicts", [])}
        evidence_fields = self.evidence.get("field_evidence", {}) if self.evidence else {}
        for kf in s.get("keyFacts", []):
            key = kf["key"]
            ckey = canon_key(key)
            ev_obj = (evidence_fields.get(key) if isinstance(evidence_fields.get(key), dict)
                      and evidence_fields.get(key, {}).get("quote") else None)
            if ev_obj is None:
                ev_obj = next(
                    (v for k, v in evidence_fields.items()
                     if isinstance(v, dict) and canon_key(k) == ckey and v.get("quote")),
                    None,
                )
            for loc in LOCALES:
                base_entry = kf["values"].get(loc)
                if not base_entry:
                    continue
                cand_val = None
                obj = locales.get(loc)
                if isinstance(obj, dict):
                    for item in obj.get("infobox", []) if isinstance(obj.get("infobox"), list) else []:
                        if isinstance(item, dict) and canon_key(item.get("key", "")) == ckey:
                            cand_val = item.get("valueMd")
                            break
                if cand_val is None:
                    continue
                ref = {
                    "sourcePath": base_entry.get("sourcePath"),
                    "sourceField": base_entry.get("sourceField"),
                    "sourceSnapshot": base_entry.get("sourceSnapshot"),
                }
                if (loc, key) in flagged:
                    self.add("FACT.value_consistency", REVIEW,
                             f"{key} 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留",
                             locale=loc, cand=str(cand_val)[:120], base=str(base_entry.get("value"))[:120], ref=ref)
                    continue
                if ckey in conflicted:
                    # 旧快照与当前修订冲突：统一有据新值标待核，不判错也不自动放行
                    self.add("FACT.value_consistency", REVIEW,
                             f"{key} 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核",
                             locale=loc, cand=str(cand_val)[:120], base=str(base_entry.get("value"))[:120], ref=ref)
                    continue
                base_value = str(ev_obj["quote"]) if ev_obj else str(base_entry.get("value", ""))
                if ev_obj:
                    ref = dict(ref, sourcePath="backend evidence field_evidence",
                               sourceField=f"{ckey} quote", sourceSnapshot=f"rev {ev_obj.get('revision_id')}")
                csig = signature(ckey, str(cand_val))
                bsig = signature(ckey, base_value)
                consistent = csig == bsig
                if not consistent and csig and bsig and set(bsig).issubset(set(csig)):
                    # A breakdown may add sub-counts only if each extra number is
                    # backed by a related field's evidence (never arbitrary text).
                    related = set(self.evidence_by_key.get(ckey, set()))
                    for rk in RELATED_KEYS.get(key, RELATED_KEYS.get(ckey, [])):
                        related.update(self.evidence_by_key.get(rk, set()))
                    consistent = all(n in related or n in self.allowed_numbers for n in set(csig) - set(bsig))
                if csig and bsig and not consistent:
                    self.add("FACT.value_consistency", ERROR,
                             f"{key} 与原文基准数值/单位/年份不一致：产出 {csig}，原文 {bsig}",
                             locale=loc, cand=str(cand_val)[:120], base=str(base_entry.get("value"))[:120], ref=ref)
                else:
                    self.add("FACT.value_consistency", PASS, f"{key} 与原文基准一致", locale=loc)

    def _cross_language(self, s: dict, locales: dict) -> None:
        # 冲突只影响「与哪份快照对齐」的判定，不免除三语一致性：同字段跨语数值不同一律 ERROR。
        for kf in s.get("keyFacts", []):
            key = kf["key"]
            ckey = canon_key(key)
            if ckey not in NUMERIC_KEYS and ckey != "established":
                continue  # 文本字段（类型/所在地/校训/联盟）按语言自然不同，不参与数值漂移判定
            vals: dict[str, str] = {}
            for loc in LOCALES:
                obj = locales.get(loc)
                if not isinstance(obj, dict):
                    continue
                for item in obj.get("infobox", []) if isinstance(obj.get("infobox"), list) else []:
                    if (isinstance(item, dict) and canon_key(item.get("key", "")) == ckey
                            and isinstance(item.get("valueMd"), str)):
                        vals[loc] = item["valueMd"]
                        break
            if len(vals) < 2:
                continue
            sigs = {loc: signature(ckey, val) for loc, val in vals.items()}
            if any(not sig for sig in sigs.values()):
                continue
            if ckey in MONETARY_KEYS:
                values = list(sigs.values())
                if all(money_equivalent(values[0], v) for v in values[1:]):
                    self.add("FACT.cross_language_drift", PASS,
                             f"{key} 跨语金额量级一致（含复合写法）", cand=str(values[0]))
                    continue
            if len(set(sigs.values())) > 1:
                detail = "; ".join(f"{k}={v}" for k, v in sigs.items())
                self.add("FACT.cross_language_drift", ERROR,
                         f"跨语事实漂移（{key}）：{detail}",
                         cand=detail)
            else:
                self.add("FACT.cross_language_drift", PASS,
                         f"{key} 跨语数值一致", cand=str(next(iter(sigs.values()))))


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def status_counts(findings: list[Finding]) -> dict[str, int]:
    counts = {PASS: 0, ERROR: 0, REVIEW: 0, GAP: 0}
    for f in findings:
        counts[f.status] = counts.get(f.status, 0) + 1
    return counts


def render(findings: list[Finding], title: str) -> str:
    c = status_counts(findings)
    lines = [
        "=" * 78,
        title,
        "=" * 78,
        f"汇总：通过 {c[PASS]} / 错误 {c[ERROR]} / 待核 {c[REVIEW]} / 缺口 {c[GAP]}",
        "",
    ]
    for f in findings:
        lines.append(f.line())
    lines += ["", "=" * 78, ""]
    return "\n".join(lines)


def load_baseline(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def check_one(profile_path: str, baseline: dict, expected_qid: str | None,
              target_release: str | None = None,
              evidence_dir: str | None = None) -> tuple[str, list[Finding]]:
    with open(profile_path, "r", encoding="utf-8-sig") as fh:
        profile = json.load(fh)
    qid = profile.get("qid") if isinstance(profile, dict) else None
    evidence = load_evidence(os.path.join(evidence_dir, f"{qid}.json")) if evidence_dir and qid else None
    checker = Checker(profile, baseline, expected_qid or qid, target_release, evidence)
    findings = checker.run()
    title = f"验收结果：{os.path.basename(profile_path)}  QID={qid}"
    return render(findings, title), findings


# ---------------------------------------------------------------------------
# self-test (synthetic, explicitly NOT real school facts)
# ---------------------------------------------------------------------------

def synthetic_baseline() -> dict:
    return {
        "release": "synthetic-test-release",
        "schools": [{
            "qid": "Q9999999",
            "names": {"zh": "示例大学", "en": "Example University"},
            "expectedNames": {"zh": ["示例大学"], "en": ["Example University"], "ja": ["例大学"]},
            "forbiddenNames": ["其他大学"],
            "sitelinks": {"jawiki": {"status": "待核/缺口"}},
            "lead": {"ja": {"status": "待核/缺口"}},
            "infobox": {"ja": {"status": "待核/缺口"}},
            "keyFacts": [
                {"key": "established", "values": {
                    "en": {"value": "1900", "sourcePath": "synthetic", "sourceField": "synthetic.en.established"},
                    "zh": {"value": "1900年", "sourcePath": "synthetic", "sourceField": "synthetic.zh.established"},
                }},
                {"key": "students", "values": {
                    "en": {"value": "10,000", "sourcePath": "synthetic", "sourceField": "synthetic.en.students"},
                    "zh": {"value": "10000人", "sourcePath": "synthetic", "sourceField": "synthetic.zh.students"},
                }},
                {"key": "website", "values": {
                    "en": {"value": "https://example.edu", "sourcePath": "synthetic"},
                    "zh": {"value": "https://example.edu", "sourcePath": "synthetic"},
                }},
            ],
            "allowedNumbers": ["1900", "10000", "100"],
            "numberEvidenceByKey": {"established": ["1900"], "students": ["10000"],
                                    "website": [], "budget": ["10000"]},
            "foundingYears": ["1900"],
            "statisticalYears": [],
            "requiredTokens": {"zh": ["1900", "示例大学"], "en": ["1900", "Example"], "ja": ["1900", "例大学"]},
            "boundaries": [],
            "oldVersionLost": [],
        }],
    }


def synthetic_profile(good: bool) -> dict:
    base_item = lambda key, val: {"key": key, "label": key, "valueMd": val}
    if good:
        return {
            "schemaVersion": SCHEMA_VERSION, "release": "synthetic-test-release", "qid": "Q9999999",
            "locales": {
                loc: {
                    "descriptionMd": {
                        "zh": "示例大学 Example University 创建于1900年，现有10000名学生。",
                        "en": "Example University 示例大学 was founded in 1900 with 10,000 students.",
                        "ja": "例大学 Example University は1900年に創立され、学生数は10,000人です。",
                    }[loc],
                    "infobox": [
                        base_item("established", "1900" if loc != "zh" else "1900年"),
                        base_item("students", "10,000" if loc != "zh" else "10000人"),
                        base_item("website", "https://example.edu"),
                    ],
                }
                for loc in LOCALES
            },
        }
    return {
        "schemaVersion": "wrong-version", "release": "different-release", "qid": "Q9999999",
        "locales": {
            "zh": {
                "descriptionMd": "其他大学创建于9999年，详见 <script>x</script> [链接](http://x) **未闭合",
                "infobox": [
                    base_item("students", "11111"),
                    base_item("established", "1900年"),
                    {"key": "website", "label": "官网", "valueMd": "javascript:alert(1)"},
                    {"key": "motto", "label": "校训", "valueMd": "   "},
                ],
            },
            "en": {
                "descriptionMd": "Other University was founded in 8888 with <b>bold</b> and [link](http://x).",
                "infobox": [
                    base_item("students", "22222"),
                    base_item("established", "1900"),
                    base_item("website", "not a url"),
                ],
            },
        },
    }


def self_test() -> int:
    print("=" * 78)
    print("自测（合成夹具，仅用于验证检查逻辑，非真实校情）")
    print("=" * 78)
    baseline = synthetic_baseline()

    required = [
        "STRUCT.schemaVersion", "STRUCT.locales_complete", "STRUCT.key_order",
        "STRUCT.valueMd_nonempty", "MARKDOWN.allowed_only", "FACT.subject",
        "FACT.no_unsupported_addition", "FACT.key_parenthesis", "WEBSITE.valid",
        "FACT.value_consistency", "FACT.cross_language_drift",
    ]
    bad = Checker(synthetic_profile(False), baseline, "Q9999999").run()
    bad_names = {f.check for f in bad}
    print("\n[1] 错误夹具（应报 ERROR）")
    print(render(bad, "合成错误夹具"))
    missing = [name for name in required if name not in bad_names]
    if missing:
        print(f"自测失败：未触发检查 {missing}")
        return 1
    if not any(f.status == ERROR for f in bad):
        print("自测失败：错误夹具未产生 ERROR")
        return 1

    mismatch = Checker(synthetic_profile(True), baseline, "Q1111111").run()
    if not any(f.check == "STRUCT.qid_match" and f.status == ERROR for f in mismatch):
        print("自测失败：QID 不匹配未被拦截")
        return 1

    # 回归反例：每项都必须稳定报 ERROR，且不得抛异常
    def mutated(name: str, fn):
        p = synthetic_profile(True)
        fn(p)
        try:
            fs = Checker(p, baseline, "Q9999999").run()
        except Exception as exc:  # noqa: BLE001
            print(f"自测失败：{name} 崩溃 {exc!r}")
            return None
        return [f.check for f in fs if f.status == ERROR]

    def bad_markup(p):
        p["locales"]["en"]["infobox"][1]["valueMd"] = "<b>10,000</b>"

    def empty_label(p):
        p["locales"]["en"]["infobox"][0]["label"] = ""

    def duplicate_key(p):
        for v in p["locales"].values():
            v["infobox"].append(v["infobox"][0].copy())

    def evidence_leak(p):
        p["evidence"] = {"internal": "test"}

    def currency(p):
        for k, v in p["locales"].items():
            v["infobox"].append({"key": "budget", "label": "Budget",
                                  "valueMd": ("JPY" if k == "ja" else "USD") + " 10000"})

    def missing_zh(p):
        del p["locales"]["zh"]

    def null_row(p):
        p["locales"]["en"]["infobox"].append(None)

    def version(p):
        p["release"] = "stale"

    def ja_copy(p):
        p["locales"]["ja"]["descriptionMd"] = p["locales"]["en"]["descriptionMd"]

    regressions = [
        ("bad_markup", bad_markup, "MARKDOWN.infobox_value"),
        ("empty_label", empty_label, "STRUCT.label_nonempty"),
        ("duplicate_key", duplicate_key, "STRUCT.duplicate_key"),
        ("evidence_leak", evidence_leak, "STRUCT.internal_field_leak"),
        ("currency", currency, "FACT.currency_drift"),
        ("missing_zh", missing_zh, "STRUCT.locales_complete"),
        ("null_row", null_row, "STRUCT.infobox_item"),
        ("version", version, "STRUCT.release"),
        ("ja_copy", ja_copy, "FACT.ja_not_copied"),
    ]
    print("\n[2] 回归反例（每项应报 ERROR 且不崩溃）")
    for name, fn, expected in regressions:
        errs = mutated(name, fn)
        if errs is None:
            return 1
        status = "OK" if expected in errs else "FAIL"
        print(f"  {status:4s} {name}: {errs}")
        if status == "FAIL":
            return 1

    print("\n[3] 合规夹具（应无 ERROR，ja 为真实日文且不等于 en）")
    good = Checker(synthetic_profile(True), baseline, "Q9999999").run()
    print(render(good, "合成合规夹具"))
    good_errors = [f for f in good if f.status == ERROR]
    if good_errors:
        print(f"自测失败：合规夹具误报 {[f.check for f in good_errors]}")
        return 1
    if not any(f.check == "FACT.ja_not_copied" and f.status == PASS for f in good):
        print("自测失败：合规夹具未通过 ja≠en 检查")
        return 1
    print("自测通过：错误夹具与 9 项回归反例按预期报错，合规夹具无 ERROR 且 ja≠en。")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="school-profile-v1 三语独立验收工具（离线）")
    ap.add_argument("--profile", help="单个 school-profile-v1 JSON 产出")
    ap.add_argument("--profiles-dir", help="目录：逐一验收其中 <QID>.json")
    ap.add_argument("--baseline", default=DEFAULT_BASELINE, help=f"基准 JSON（默认 {DEFAULT_BASELINE}）")
    ap.add_argument("--qid", help="强制期望 QID（与产出 qid/文件名核对）")
    ap.add_argument("--target-release", help="显式目标 release（默认取基准 release）；错配判 ERROR 阻断")
    ap.add_argument("--evidence-dir", help="只读 evidence 目录，按 <QID>.json 合并可定位字段证据")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出 findings")
    ap.add_argument("--out", help="将报告写入文件")
    ap.add_argument("--self-test", action="store_true", help="运行合成夹具自测")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.profile and not args.profiles_dir:
        ap.error("需提供 --profile 或 --profiles-dir（或 --self-test）")

    try:
        baseline = load_baseline(args.baseline)
    except Exception as exc:
        print(f"无法读取基准：{exc}", file=sys.stderr)
        return 2

    reports: list[str] = []
    all_findings: list[Finding] = []

    def run_one(path: str, qid: str | None, label: str) -> None:
        # 单校异常必须被隔离：记录 ERROR 后继续处理其余学校，最后统一非零退出
        try:
            text, findings = check_one(path, baseline, qid, args.target_release, args.evidence_dir)
            reports.append(text)
            all_findings.extend(findings)
        except Exception as exc:  # noqa: BLE001 - batch isolation is intentional
            msg = f"单校验收异常（{label}）：{type(exc).__name__}: {exc}"
            f = Finding("BATCH.isolated_error", ERROR, None, msg, cand=label)
            all_findings.append(f)
            reports.append(render([f], f"验收结果：{label}（已隔离，继续批量）"))

    if args.profile:
        m = re.search(r"Q[1-9][0-9]*", os.path.basename(args.profile))
        run_one(args.profile, args.qid or (m.group(0) if m else None), os.path.basename(args.profile))
    if args.profiles_dir:
        for name in sorted(os.listdir(args.profiles_dir)):
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(args.profiles_dir, name)
            if args.qid:
                qid = args.qid
            else:
                m = re.search(r"Q[1-9][0-9]*", name)
                qid = m.group(0) if m else None
            run_one(path, qid, name)

    output = ""
    if args.json:
        output = json.dumps([asdict(f) for f in all_findings], ensure_ascii=False, indent=2) + "\n"
    else:
        output = "\n".join(reports)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(output)
        print(f"报告已写入 {args.out}")
    else:
        print(output)
    return 1 if any(f.status == ERROR for f in all_findings) else 0


if __name__ == "__main__":
    sys.exit(main())

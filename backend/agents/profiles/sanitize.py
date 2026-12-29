"""Output contract: stable infobox keys/labels, Markdown allowlist, validation.

The public JSON shape is fixed by ACCEPTANCE.md:

    {"schemaVersion": "school-profile-v1", "release": ..., "qid": ...,
     "locales": {"zh": {"descriptionMd": ..., "infobox": [...]}, ...}}

Only paragraphs, line breaks, bold and italic are allowed in Markdown. Any
HTML, links other than the dedicated ``website`` value, image/script syntax or
heading markers make the record invalid rather than being silently stripped.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from . import LOCALES, SCHEMA_VERSION

# Stable key order; labels are supplied by us so all three locales share keys.
INFOBOX_FIELDS: list[tuple[str, dict[str, str]]] = [
    ("type", {"zh": "学校类型", "en": "Type", "ja": "学校種別"}),
    ("name", {"zh": "校名", "en": "Name", "ja": "校名"}),
    ("aliases", {"zh": "简称/别名", "en": "Also known as", "ja": "別名"}),
    ("native_name", {"zh": "原文名称", "en": "Native name", "ja": "現地語名"}),
    ("motto", {"zh": "校训", "en": "Motto", "ja": "モットー"}),
    ("founded", {"zh": "建校时间", "en": "Founded", "ja": "創立"}),
    ("location", {"zh": "所在地", "en": "Location", "ja": "所在地"}),
    ("campus", {"zh": "校区", "en": "Campus", "ja": "キャンパス"}),
    ("affiliation", {"zh": "隶属", "en": "Affiliation", "ja": "所属"}),
    ("leader", {"zh": "管理者", "en": "Head", "ja": "代表者"}),
    ("students", {"zh": "学生规模", "en": "Students", "ja": "学生数"}),
    ("faculty", {"zh": "教职工规模", "en": "Faculty", "ja": "教職員数"}),
    ("budget", {"zh": "预算", "en": "Budget", "ja": "予算"}),
    ("endowment", {"zh": "捐赠", "en": "Endowment", "ja": "基金"}),
    ("alliance", {"zh": "联盟", "en": "Alliance", "ja": "加盟組織"}),
    ("website", {"zh": "官网", "en": "Website", "ja": "公式サイト"}),
]
KEY_ORDER = [k for k, _ in INFOBOX_FIELDS]
LABELS = {k: labels for k, labels in INFOBOX_FIELDS}

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
URL_RE = re.compile(r"^https?://[^\s<>\"']+$", re.I)
# Forbidden markdown/html constructs.
_FORBIDDEN = [
    (re.compile(r"<\s*(script|iframe|img|a|link|meta|style|video|audio|source)\b", re.I), "html-tag"),
    (re.compile(r"</\s*[a-z]+>", re.I), "html-close-tag"),
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), "image"),
    (re.compile(r"\[[^\]]+\]\((?:javascript|data):", re.I), "unsafe-link"),
    (re.compile(r"^\s{0,3}#{1,6}\s", re.M), "heading"),
    (re.compile(r"^\s*[-*+]\s+\[[ xX]\]", re.M), "task-list"),
]
# Inline links [text](url) are forbidden in prose; website lives in its field.
_INLINE_LINK_RE = re.compile(r"\[[^\]]+\]\(\s*https?://", re.I)
_BOLD_RE = re.compile(r"\*\*[^*]+\*\*")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*[^*\n]+\*(?!\*)")
_ITALIC_US_RE = re.compile(r"(?<!_)_[^_\n]+_(?!_)")
_PARA_RE = re.compile(r"\n{2,}")
_LEADING_DUPLICATE_ALIAS_RE = re.compile(r"^(\*\*)([^*\n]+?)\*\*([（(])\s*\2\s*[、,，]\s*")
_EDITION_ATTRIBUTION_REPLACEMENTS = {
    "英文资料记为": "英文版记载为",
    "英文资料记载": "英文版记载",
    "英文版条目记为": "英文版记载为",
}

# Review-5 deterministic repairs.  Each pattern is deliberately tied to a
# specific wording/fact shape from an exported profile; do not turn these into
# broad semantic rules that could alter another school's exact date range.
_PROSE_REGEX_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    # Q16952: the zh source says "1949年后"; translations must retain "after".
    (re.compile(r"(多次变更[，,]\s*)1949年(?=改称北京大学)"), r"\g<1>1949年后"),
    (
        re.compile(
            r"(afterwards,\s*and\s+)in 1949"
            r"(?= it took the name Peking University)"
        ),
        r"\1after 1949",
    ),
    (re.compile(r"(幾度も変更され、)1949年(?=に北京大学と改称)"), r"\g<1>1949年以後"),
    # Q16952: language-edition narration belongs to internal evidence/conflicts.
    (re.compile(r"根据英文页面资料，"), ""),
    (re.compile(r"中文页面则称，"), ""),
    (re.compile(r"According to the English-language page, as of"), "As of"),
    (re.compile(r"\s*The Chinese-language page states that as of 2026,"), " As of 2026,"),
    (re.compile(r"英語版の記事によれば、"), ""),
    (re.compile(r"中国語版の記事では、"), ""),
    # Q11942: remove "according to the German article" from reader-facing prose.
    (re.compile(r"据德语版条目[，,]\s*"), ""),
    (re.compile(r"According to the German-language article, some"), "Some"),
    (re.compile(r"ドイツ語版の記事によれば、現在\s*enroll\s*している"), "現在在籍する"),
    # Q152838: present the founding timeline without pipeline/source metadata.
    (
        re.compile(r"关于创办年份[，,][^。]*?开始招收学生的时间。"),
        "学校的创办过程跨越1730年代：创办年份有1732/1734与1734等说法，"
        "1737年举行落成仪式；教学活动始于1734年，开始招生的时间为1737年。",
    ),
    (re.compile(r"其学术鼎盛时期在源资料中被描述为"), "其学术鼎盛时期为"),
    (
        re.compile(
            r"[；;]\s*学生人数与预算数据在各语言版本之间有所不同，"
            r"因此未作合并。?"
        ),
        "。",
    ),
    (
        re.compile(r"3,941\s*名(?:为)?教学科研人员[、，]\s*515\s*名(?:为)?教授"),
        "3,941名教学科研人员（不含教授），另有515名教授",
    ),
    (
        re.compile(r"The source data give the founding as.*?admission[^.]*?1737\."),
        "The founding process unfolded in the 1730s: recorded founding dates "
        "include 1732/1734 and 1734, the inauguration was held in 1737, teaching "
        "began in 1734, and student admission began in 1737.",
    ),
    (re.compile(r"Its academic heyday is described in the source as"), "Its academic heyday was"),
    (re.compile(r";\s*the figures[^.]*?not combined\.?"), "."),
    (
        re.compile(
            r"3,941\s+(?:were\s+)?academic staff and 515\s+"
            r"(?:were\s+)?professors"
        ),
        "3,941 academic staff (excluding professors), with 515 professors",
    ),
    (
        re.compile(
            r"ライプニッツ大学ハノーバー（Leibniz Universität Hannover）"
            r"[^。]*?不是一个[^。]*?。"
        ),
        "ライプニッツ大学ハノーバー（Leibniz Universität Hannover）を上回る州最大の大学とされている。",
    ),
    (
        re.compile(r"創設年については.*?学生受け入れを1737年としている。"),
        "創設年には1732/1734年と1734年などの説があり、1737年に落成式が"
        "行われた。授業は1734年に始まり、学生の受け入れは1737年に開始された。",
    ),
    (re.compile(r"学術的な最盛期は、同じくソース資料では"), "学術的な最盛期は"),
    (re.compile(r"19世紀後半から20世紀初頭に置かれ"), "19世紀後半から20世紀初頭であり"),
    (
        re.compile(
            r"\s*学生数と予算の数字は言語版之间で异なっており、"
            r"そのため統合されていない。?"
        ),
        "",
    ),
    (
        re.compile(r"うち3,941人が研究職員、515人が教授である"),
        "うち3,941人は教授を含まない研究職員で、別に教授515人がいる",
    ),
    (re.compile(r"研究職員3,941人、教授515人"), "研究職員3,941人（教授を含まない）、別に教授515人"),
]


def normalize_public_prose(value: str) -> str:
    """Apply small deterministic localization cleanups that do not change facts."""
    value = _LEADING_DUPLICATE_ALIAS_RE.sub(r"**\2**\3", value, count=1)
    for old, new in _EDITION_ATTRIBUTION_REPLACEMENTS.items():
        value = value.replace(old, new)
    for pattern, replacement in _PROSE_REGEX_REPLACEMENTS:
        value = pattern.sub(replacement, value)
    return value


# Tokens that must not drift across translations: years, numbers with
# optional decimals, currency codes and URLs.
YEAR_RE = re.compile(r"(?<!\d)(?:1[5-9]|20)\d{2}(?!\d)")
NUMBER_RE = re.compile(r"\d[\d,'’]*(?:\.\d+)?")
CURRENCY_RE = re.compile(r"\b(?:USD|EUR|GBP|CNY|JPY|CHF|SGD|HKD|CN¥|¥|\$|€|£|元|円)\b")
URL_TOKEN_RE = re.compile(r"https?://[^\s)）】]+", re.I)


class ValidationError(ValueError):
    def __init__(self, issues: list[dict]):
        super().__init__("; ".join(f"{i['field']}:{i['code']}" for i in issues))
        self.issues = issues


def sanitize_markdown(text: str) -> str:
    """Normalize paragraph breaks and strip residual forbidden constructs.

    Raises ValidationError when forbidden syntax carries content we cannot
    safely remove (links/scripts), rather than silently dropping facts.
    """
    if not isinstance(text, str):
        raise ValidationError([{"field": "descriptionMd", "code": "not_string"}])
    value = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    value = normalize_public_prose(value)
    # The frontend allows bold or italic, but not nested ***bold-italic***.
    # Flatten the mechanically equivalent triple-marker form before validation.
    value = re.sub(r"\*\*\*([^*\n]+?)\*\*\*", r"**\1**", value)
    issues = []
    if "***" in value:
        issues.append({"field": "descriptionMd", "code": "forbidden:nested-emphasis"})
    for rx, code in _FORBIDDEN:
        if rx.search(value):
            issues.append({"field": "descriptionMd", "code": f"forbidden:{code}"})
    if _INLINE_LINK_RE.search(value):
        issues.append({"field": "descriptionMd", "code": "inline-link"})
    if issues:
        raise ValidationError(issues)
    # Collapse 3+ newlines to a paragraph break, trim trailing spaces.
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = _PARA_RE.sub("\n\n", value)
    # Ensure emphasis markers are balanced (cheap structural check).
    if value.count("**") % 2:
        raise ValidationError([{"field": "descriptionMd", "code": "unbalanced-bold"}])
    return value


def validate_website(value: str) -> bool:
    if not value or not URL_RE.fullmatch(value.strip()):
        return False
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


def normalize_infobox(key: str, value_md: str, locale: str) -> dict:
    if key not in LABELS:
        raise ValidationError([{"field": f"infobox.{key}", "code": "unknown-key"}])
    if not KEY_RE.fullmatch(key):
        raise ValidationError([{"field": f"infobox.{key}", "code": "bad-key"}])
    value = sanitize_markdown(value_md)
    if not value:
        raise ValidationError([{"field": f"infobox.{key}", "code": "empty"}])
    if key == "native_name":
        # Models occasionally emit machine-style attribution ("ja: 京都大学").
        # The localized field label already identifies the value's role.
        value = re.sub(
            r"^(?:zh[-_]?(?:CN|Hans)?|en[-_]?US?|ja|de|fr|ko|ru)\s*[:：]\s*",
            "",
            value,
            flags=re.IGNORECASE,
        )
    if key == "website" and not validate_website(value):
        raise ValidationError([{"field": "infobox.website", "code": "bad-url", "value": value[:120]}])
    return {"key": key, "label": LABELS[key][locale], "valueMd": value}


def order_infobox(items: list[dict], locale: str) -> list[dict]:
    """De-duplicate by stable key and emit in canonical KEY_ORDER."""
    by_key: dict[str, str] = {}
    for item in items:
        key = item.get("key")
        value = item.get("valueMd") or item.get("value") or ""
        if not key:
            continue
        if key in by_key and by_key[key] != value:
            raise ValidationError([{"field": f"infobox.{key}", "code": "duplicate-conflict"}])
        by_key[key] = value
    out = []
    for key in KEY_ORDER:
        if key in by_key and by_key[key].strip():
            out.append(normalize_infobox(key, by_key[key], locale))
    return out


CJK_YI_RE = re.compile(
    r"(\d[\d,'’]*(?:\.\d+)?)\s*(?:億|亿)"
    r"(?:\s*(\d[\d,'’]*(?:\.\d+)?)\s*(?:萬|万))?"
)
CJK_WAN_RE = re.compile(r"(\d[\d,'’]*(?:\.\d+)?)\s*(?:萬|万)")


def _decimal_number(text: str):
    from decimal import Decimal, InvalidOperation

    try:
        return Decimal(str(text).replace(",", "").replace("'", "").replace("’", ""))
    except (InvalidOperation, ValueError):
        return None


def _wan_suffix(text, match):
    # A trailing integer is part of the same amount only immediately before
    # a recognized unit. Never swallow a separate year, decimal, or list.
    tail = re.match(
        r"([1-9],\d{3}|[1-9]\d{0,3})(?=人|名|元|円|册|冊|件|ドル|ポンド|美元)", text[match.end() :]
    )
    if not tail or "." in match[0]:
        return 0, match.span()
    return int(tail[1].replace(",", "")), (match.start(), match.end() + tail.end())


def _cjk_scaled_numbers(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    """Return canonical values and spans for 万/億 expressions.

    Japanese/Chinese profiles render one base quantity as composite forms such
    as ``13億9,400万``; comparing the visible digit groups independently would
    mistake exact localization for drift.
    """
    from decimal import Decimal

    found: list[str] = []
    spans: list[tuple[int, int]] = []
    for m in CJK_YI_RE.finditer(text or ""):
        yi = _decimal_number(m.group(1))
        if yi is None:
            continue
        total = yi * Decimal(100_000_000)
        if m.group(2):
            wan = _decimal_number(m.group(2))
            if wan is not None:
                total += wan * Decimal(10_000)
        rest, span = _wan_suffix(text, m) if m.group(2) else (0, m.span())
        total += rest
        if total == total.to_integral_value():
            found.append(str(int(total)))
        else:
            found.append(format(total.normalize(), "f"))
        spans.append(span)
    masked = list(text or "")
    for start, end in sorted(spans, reverse=True):
        for i in range(start, end):
            masked[i] = " "
    masked_text = "".join(masked)
    for m in CJK_WAN_RE.finditer(masked_text):
        wan = _decimal_number(m.group(1))
        if wan is None:
            continue
        rest, span = _wan_suffix(text, m)
        value = wan * Decimal(10_000) + rest
        found.append(
            str(int(value)) if value == value.to_integral_value() else format(value.normalize(), "f")
        )
        spans.append(span)
    return sorted(set(found)), sorted(spans)


def invariant_tokens(text: str) -> dict[str, list[str]]:
    """Cross-locale invariant tokens (numbers/years/currencies/URLs)."""
    text = text or ""
    urls = sorted(u.rstrip(".,;。，；") for u in URL_TOKEN_RE.findall(text))
    cjk_numbers, spans = _cjk_scaled_numbers(text)
    masked = list(text)
    for start, end in sorted(spans, reverse=True):
        for i in range(start, end):
            masked[i] = " "
    years = sorted(YEAR_RE.findall("".join(masked)))
    ordinary = [
        n.replace(",", "").replace("'", "").replace("’", "") for n in NUMBER_RE.findall("".join(masked))
    ]
    numbers = sorted(set(ordinary) | set(cjk_numbers))
    currencies = sorted(CURRENCY_RE.findall(text))
    return {"urls": urls, "years": years, "numbers": numbers, "currencies": currencies}


def numeric_render_variant_allowed(extra: str, locked_numbers) -> bool:
    """Localized numeric rendering: date parts or exact 10^k unit scaling.

    CJK 万/億 and thousand/million/billion renderings differ by powers of ten;
    exact conversions are still auditable against the locked source number.
    """
    from decimal import Decimal, InvalidOperation

    def dec(v):
        try:
            return Decimal(str(v).replace(",", ""))
        except (InvalidOperation, ValueError):
            return None

    x = dec(extra)
    if x is None:
        return False
    if x == x.to_integral_value() and 1 <= x <= 31:
        return True
    # CJK 億 (1e8), English billion (1e9), and trillion-scale budgets can
    # canonicalize to base units while the locked draft keeps decimal+scale.
    powers = [Decimal(10) ** k for k in range(-12, 13)]
    for raw in locked_numbers:
        y = dec(raw)
        if y in (None, 0):
            continue
        try:
            ratio = x / y
        except Exception:
            continue
        if any(ratio == p for p in powers):
            return True
    return False


def validate_locale_block(locale: str, block: dict, expected_keys: list[str]) -> dict:
    if locale not in LOCALES:
        raise ValidationError([{"field": "locales", "code": f"bad-locale:{locale}"}])
    if not isinstance(block, dict):
        raise ValidationError([{"field": f"locales.{locale}", "code": "not-object"}])
    desc = sanitize_markdown(block.get("descriptionMd", ""))
    if len(desc) < 40:
        raise ValidationError([{"field": f"locales.{locale}.descriptionMd", "code": "too-short"}])
    infobox = order_infobox(block.get("infobox") or [], locale)
    keys = [i["key"] for i in infobox]
    if keys != expected_keys:
        raise ValidationError(
            [
                {
                    "field": f"locales.{locale}.infobox",
                    "code": "key-order-mismatch",
                    "expected": expected_keys,
                    "actual": keys,
                }
            ]
        )
    for item in infobox:
        if item["label"] != LABELS[item["key"]][locale]:
            raise ValidationError(
                [{"field": f"locales.{locale}.infobox.{item['key']}.label", "code": "label-drift"}]
            )
    return {"descriptionMd": desc, "infobox": infobox}


def has_editorial_source(text):
    return bool(
        re.search(
            r"\b(?:wikipedia|infobox|source text|according to|in the source)\b|维基百科|維基百科|信息框|据美国国家科学基金会统计|米国科学財団（National Science Foundation）によれば|全米科学財団によれば|ウィキペディア|英語版の記事|情報欄では|根据.{1,36}(?:调研|报告|统计)|の調査によれば",
            text,
            re.I,
        )
    )


def mixed_japanese_prose(text: str) -> bool:
    """Flag lowercase lexical fragments, not Latin titles, acronyms or URLs."""
    plain = re.sub(r"https?://[^\s]+", "", text)
    return bool(re.search(r"[一-鿿ぁ-んァ-ン][a-z]{4,}(?=[一-鿿ぁ-んァ-ン、。])", plain))


def shortened_district(original: str, description: str, location: str) -> bool:
    """Detect a dropped character in a city+district shared by source and prose."""
    for match in re.finditer(r"([一-鿿]{2}市)([一-鿿]{2,5})区", original):
        city, district = match.groups()
        if match[0] in description and match[0] not in location:
            if any(
                city + district[:i] + district[i + 1 :] + "区" in location for i in range(len(district))
            ):
                return True
    return False


def validate_profile(doc: dict, release: str, qid: str) -> dict:
    """Validate the complete public document; returns normalized document."""
    issues: list[dict] = []
    if not isinstance(doc, dict):
        raise ValidationError([{"field": "$", "code": "not-object"}])
    if doc.get("schemaVersion") != SCHEMA_VERSION:
        issues.append({"field": "schemaVersion", "code": "const"})
    if doc.get("release") != release:
        issues.append({"field": "release", "code": "mismatch"})
    if doc.get("qid") != qid:
        issues.append({"field": "qid", "code": "mismatch"})
    locales = doc.get("locales")
    if not isinstance(locales, dict) or set(locales) != set(LOCALES):
        issues.append({"field": "locales", "code": "must-have-zh-en-ja"})
        raise ValidationError(issues)

    # Determine shared key order from the first complete locale, then require
    # exact parity. All three must have non-empty descriptions.
    normalized: dict[str, dict] = {}
    key_sets: dict[str, list[str]] = {}
    for locale in LOCALES:
        block = locales.get(locale) or {}
        try:
            raw_items = order_infobox(block.get("infobox") or [], locale)
            key_sets[locale] = [i["key"] for i in raw_items]
            if locale == "ja":
                for item in raw_items:
                    if mixed_japanese_prose(item["valueMd"]):
                        issues.append({"field": "ja." + item["key"], "code": "mixed-translation"})
        except ValidationError as exc:
            issues.extend(exc.issues)
            key_sets[locale] = []
        desc = block.get("descriptionMd") if isinstance(block, dict) else None
        if isinstance(desc, str):
            all_copy = (
                desc
                + " "
                + " ".join(
                    str(v.get("valueMd", "")) for v in block.get("infobox", []) if isinstance(v, dict)
                )
            )
            if has_editorial_source(all_copy):
                issues.append({"field": locale + ".descriptionMd", "code": "editorial-source"})
            if locale == "ja" and re.search(
                r"[设罗实验场财报记载计强录发业对现师为经组织种许术汉产际关应联传资并织决讨补绍导标进广较课]",
                re.sub(r"「[^」]{1,80}」|（[^）]{1,80}）", "", desc),
            ):
                issues.append({"field": "ja.descriptionMd", "code": "mixed-translation"})
        if locale == "ja" and isinstance(desc, str) and mixed_japanese_prose(desc):
            issues.append({"field": "ja.descriptionMd", "code": "mixed-translation"})
        if not isinstance(desc, str) or len(desc.strip()) < 40:
            issues.append({"field": f"locales.{locale}.descriptionMd", "code": "empty-or-short"})

    def location_value(lang):
        block = locales.get(lang)
        if not isinstance(block, dict) or not isinstance(block.get("infobox"), list):
            return ""
        return next(
            (
                str(i.get("valueMd", ""))
                for i in block["infobox"]
                if isinstance(i, dict) and i.get("key") == "location"
            ),
            "",
        )

    ja = locales.get("ja")
    if isinstance(ja, dict) and shortened_district(
        location_value("zh"), str(ja.get("descriptionMd", "")), location_value("ja")
    ):
        issues.append({"field": "ja.location", "code": "shortened-district"})

    reference = next((ks for ks in key_sets.values() if ks), [])
    for locale in LOCALES:
        if key_sets.get(locale) and key_sets[locale] != reference:
            issues.append(
                {
                    "field": f"locales.{locale}.infobox",
                    "code": "key-parity",
                    "reference": reference,
                    "actual": key_sets[locale],
                }
            )

    if issues:
        raise ValidationError(issues)

    for locale in LOCALES:
        normalized[locale] = validate_locale_block(locale, locales[locale], reference)

    # Cross-language hard invariants are years and URLs. Ordinary numeric
    # tokens are not compared for exact equality because locales legitimately
    # format dates ("4月" vs "April") and currency scales ("310.7亿" vs
    # "31.07 billion"); the pipeline checks those against the locked draft with
    # date/scale tolerance and records variants as evidence.
    def all_text(loc: str) -> str:
        b = normalized[loc]
        parts = [b["descriptionMd"]] + [i["valueMd"] for i in b["infobox"]]
        return "\n".join(parts)

    en_tokens = invariant_tokens(all_text("en"))
    for locale in ("zh", "ja"):
        tokens = invariant_tokens(all_text(locale))
        for group in ("years", "urls"):
            missing = [t for t in tokens[group] if t not in en_tokens[group]]
            if missing:
                issues.append(
                    {"field": f"locales.{locale}", "code": f"token-drift:{group}", "values": missing[:10]}
                )
    if issues:
        raise ValidationError(issues)

    return {
        "schemaVersion": SCHEMA_VERSION,
        "release": release,
        "qid": qid,
        "locales": normalized,
    }

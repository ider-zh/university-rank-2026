"""Typed, evidence-bound observations. An observation is never a ranking approval."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from ..store import digest
from .evidence import DEFS, DONT, RULES, TARGET, clean_text

SCHEMA = "research.observation/2.0.0"
DRAFT = "1.0.0-draft.1"
OUTCOMES = ("pending", "running", "retry", "blocked", "execution_unknown", "failed", "submitted", "no_data")
ABSENCE = ("school_not_found", "metric_not_found", "period_not_found", "scope_not_found")
MISSING = ("unknown", "not_applicable", "suppressed")
QUALITIES = ("exact", "approximate", "lower_bound", *MISSING)
FIELDS = {"metric", "block", "quote", "raw", "period", "scale", "currency", "quality"}
NUMERIC = re.compile(
    r"(?:0|[1-9]\d{0,15}|[1-9]\d{0,2}(?:,\d{3}){1,5}|[1-9]\d{0,2}(?: \d{3}){1,5})(?:\.\d{1,6})?", re.ASCII
)
MONEY_UNITS = {
    "USD": r"\bUSD\b|US\$|美元|U\.S\. dollars",
    "HKD": r"\bHKD\b|HK\$|Hong Kong dollars|港[幣币元]",
    "CNY": r"\b(?:CNY|RMB)\b|人民币|人民幣",
    "TWD": r"\bTWD\b|NT\$|新臺幣|新台幣",
    "EUR": r"\bEUR\b|euros?\b|€",
    "GBP": r"\bGBP\b|pounds sterling|£",
    "JPY": r"\bJPY\b|日本円",
    "KRW": r"\bKRW\b|원\b",
    "JOD": r"\bJOD\b|Jordanian dinars|دينار أردني",
    "IDR": r"\bIDR\b|Rupiah|\bRp\b",
    "DZD": r"\bDZD\b|dinars algériens",
    "XAF": r"\bXAF\b",
    "LRD": r"\bLRD\b|Liberian dollars",
    "CAD": r"\bCAD\b|Canadian dollars",
    "AUD": r"\bAUD\b|Australian dollars",
}
SCALES = {
    1: None,
    1000: r"thousands?|千|mille",
    10000: r"万|萬",
    1000000: r"millions?|百[萬万]",
    100000000: r"亿|億",
    1000000000: r"billions?|milliards?",
}
BASIS = {"budget": "budget", "flow": "reported_actual", "stock": "end_of_period"}
DISCLOSURE = {
    "suppressed": r"privacy|suppressed|confidential|隐私|保密|保密性|不予公开",
    "not_applicable": r"not applicable|不适用|不適用|sans objet",
    "unknown": r"not (?:reported|disclosed|available)|未披露|未公布|未公开|未提供|未公佈|non disponible",
}
PERIOD_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)(?:\s*[-/–]\s*(\d{4}|\d{2})(?!\d))?")
LEARNER = r"students?|enrol|在读|在讀|在校|学生|學生|本[科專]|学士|學士|硕士|碩士|博士|留学|外籍生|境外生|[eé]tudiants?|apprenants?|mahasiswa|طالب|الطلبة|학생"
TEACHER = r"faculty|academic staff|teaching staff|professor|teachers?|教研人员|教師|教师|enseignant|dosen|التدريسية|교원"
PATTERNS = {
    "students.headcount": LEARNER,
    "students.undergraduate": r"undergrad|bachelor|本科|學士|学士|licence|sarjana|학부",
    "students.masters": r"\bmaster|硕士|碩士|magister|석사",
    "students.doctoral": r"doctor|ph\.?d|박사|博士|doktor",
    "students.postgraduate": r"post.?grad|(?<!under)graduate student|研究生|大學院|대학원|pascasarjana",
    "students.international": r"international student|foreign student|留学生|留學生|國際生|国际生|外籍生|境外生|étudiants? étrangers|mahasiswa asing|유학생",
    "students.fte": r"\bFTEs?\b|full.?time equivalent|全时当量|全時當量",
    "faculty.headcount": TEACHER,
    "faculty.full_time": r"full.?time|專任|专任|全职|全職|dosen tetap",
    "faculty.fte": r"\bFTEs?\b|full.?time equivalent|全时当量|全時當量",
    "staff.headcount": r"faculty members (?:&|and) administrators|staff|employees?|personnel|教[職职](?:員|员)?工|職員工|职员总",
    "finance.endowment_balance": r"endowment|捐赠基金|捐贈基金",
    "finance.budget_total": r"budget|预算|預算|anggaran|الميزانية",
    "finance.budget_income": r"budget|预算|預算|anggaran|الميزانية",
    "finance.budget_expenditure": r"budget|预算|預算|anggaran|الميزانية",
    "finance.revenue": r"\bincome\b|revenue|收入|revenu",
    "finance.public_grant": r"政府|财政拨款|財政撥款|government (?:subventions?|grant|appropriation)|public grant",
    "finance.donation_income": r"donation|benefaction|gifts?|contributions?|捐[赠贈]|捐款",
    "finance.expenditure": r"expenditure|expenses|支出|开支|開支|dépenses",
    "finance.research_expenditure": r"research|科研|研究支出|recherche",
}
assert set(PATTERNS) == set(DEFS)


class Invalid(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def expect(ok, code):
    if not ok:
        raise Invalid(code)


SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["zero", "ten", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
EN_NUMBER_WORDS = sorted(set(SMALL + TENS + ["and", "hundred", "thousand"]), key=len, reverse=True)
EN_GROUP = r"(?:" + "|".join(EN_NUMBER_WORDS) + r")"
WORD_RAW = re.compile(
    r"\b(" + EN_GROUP + r"(?:(?:,?\s+|-)" + EN_GROUP + r"){0,15})\s+students?\b", re.IGNORECASE
)


def written_count(raw):
    """Unambiguous English headcounts below one million. Reject noncanonical word order."""

    def two(n):
        if n < 20:
            return [SMALL[n]]
        return [TENS[n // 10]] + ([SMALL[n % 10]] if n % 10 else [])

    def three(n):
        if n < 100:
            return two(n)
        return [SMALL[n // 100], "hundred"] + (two(n % 100) if n % 100 else [])

    words = raw.lower().replace(",", " ").replace("-", " ").split()
    if words == ["zero"]:
        return 0
    expect(1 <= len(words) <= 16 and "zero" not in words, "number-words")
    for i, w in enumerate(words):
        if w == "and":
            expect(
                0 < i < len(words) - 1
                and words[i - 1] in ("hundred", "thousand")
                and words[i + 1] not in ("hundred", "thousand", "and"),
                "number-words",
            )
    tokens = [x for x in words if x != "and"]
    n = part = 0
    for word in tokens:
        if word == "thousand":
            n = part * 1000
            part = 0
        elif word == "hundred":
            part *= 100
        elif word in SMALL:
            part += SMALL.index(word)
        elif word in TENS:
            part += TENS.index(word) * 10
        else:
            raise Invalid("number-words")
    n += part
    expect(0 < n < 1_000_000, "number-words")
    canonical = (three(n // 1000) + ["thousand"] if n >= 1000 else []) + (three(n % 1000) if n % 1000 else [])
    expect(tokens == canonical, "number-words")
    return n


def number(raw, scale, unit):
    expect(type(scale) is int and scale in SCALES, "scale")
    expect(type(raw) is str and 0 < len(raw) <= 160, "number-format")
    if unit == "person" and scale == 1 and type(raw) is str and re.fullmatch(r"[a-zA-Z, -]+", raw):
        return written_count(raw)
    expect(type(raw) is str and NUMERIC.fullmatch(raw), "number-format")
    try:
        normalized = Decimal(raw.replace(",", "").replace(" ", "")) * scale
    except InvalidOperation:
        raise Invalid("invalid-numeric") from None
    expect(normalized.is_finite() and 0 <= normalized <= 9_007_199_254_740_991, "number-range")
    if unit == "person":
        expect(normalized == normalized.to_integral_value(), "fractional-person")
    if normalized == normalized.to_integral_value():
        return int(normalized)
    expect(Decimal(str(float(normalized))) == normalized, "numeric-precision")
    return float(normalized)


def resolve_period(text, context, basis=None, *, source_url="", cover=None):
    if text == "":
        return None
    expect(len(text) <= 64 and clean_text(text) in context, "period-not-in-source")
    value = clean_text(text)
    years = (
        list(PERIOD_RE.finditer(value))
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", value)
        else list(PERIOD_RE.finditer(value[:4]))
    )
    if not years:
        roc = re.fullmatch(r"(1[01]\d)(?:年度?|年([1-9]|1[012])月)?", value)
        domain = urlsplit(source_url).hostname or ""
        if roc and domain.endswith(".edu.tw"):
            year = 1911 + int(roc[1])
            if cover is not None and str(year) not in cover:
                return None
            return {
                "precision": "roc_month" if roc[2] else "roc_year",
                "endYear": year,
                "source": text,
                "month": int(roc[2]) if roc[2] else None,
            }
        return None
    expect(len(years) == 1, "ambiguous-period")
    year = int(years[0][1])
    tail = years[0][2]
    if tail:
        last = int(tail) if len(tail) == 4 else year // 100 * 100 + int(tail)
        expect(last == year + 1, "invalid-year-span")
        return {"precision": "year_span", "startYear": year, "endYear": last, "source": text}
    relative = re.fullmatch(r"(\d{1,2}) ([A-Za-z]+) (\d{4})", value)
    if relative:
        names = [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ]
        expect(relative[2].lower() in names, "bad-month")
        try:
            exact = date(int(relative[3]), names.index(relative[2].lower()) + 1, int(relative[1])).isoformat()
        except ValueError as exc:
            raise Invalid("bad-day") from exc
        return {
            "precision": "fiscal_end" if basis == "reported_actual" else "day",
            "date": exact,
            "endYear": year,
            "source": text,
        }
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise Invalid("bad-day") from exc
        return {"precision": "day", "date": parsed.isoformat(), "endYear": year, "source": text}
    return {"precision": "year", "year": year, "endYear": year, "source": text}


def observation(item, document, packet):
    expect(type(item) is dict and set(item) == FIELDS, "shape")
    expect(all(type(item[k]) is str for k in FIELDS - {"raw", "scale"}), "types")
    m = item["metric"]
    expect(m in DEFS, "metric")
    spec = DEFS[m]
    quote = clean_text(item["quote"])
    expect(1 <= len(quote) <= 220 and not DONT.search(quote), "quote")
    block = next((b for b in packet["blocks"] if b["id"] == item["block"]), None)
    expect(block and block["kind"] == "body" and block["document"] == document["id"], "block")
    norm = clean_text(block["text"])
    expect(quote in norm, "unanchored-quote")
    expect(item["quality"] in QUALITIES, "quality")
    expect(type(item["scale"]) is int and item["scale"] in SCALES, "scale")
    cover = " ".join(
        clean_text(b["text"])
        for b in packet["blocks"]
        if b["kind"] == "cover" and b["document"] == block["document"]
    )
    context = cover + " " + norm
    unit = spec["unit"]
    metric_context = quote if re.search(PATTERNS[m], quote, re.IGNORECASE) else norm
    expect(re.search(PATTERNS[m], metric_context, re.IGNORECASE), "meaning")
    raw = item["raw"]
    flags = []
    if raw is None:
        expect(
            item["quality"] in MISSING and re.search(DISCLOSURE[item["quality"]], quote, re.IGNORECASE),
            "undocumented-null",
        )
        expect(item["scale"] == 1, "missing-with-scale")
        value = None
    else:
        expect(item["quality"] not in MISSING, "value-and-missing")
        value = number(raw, item["scale"], unit)
        if re.search(r"[A-Za-z]", raw):
            expect(
                m == "students.headcount" and raw in [t[1] for t in WORD_RAW.finditer(quote)],
                "word-reference",
            )
        literal = r"(?<![\d.,+-])" + re.escape(raw) + r"(?!\d|[.,]\d)"
        hits = list(re.finditer(literal, quote))
        if not hits and re.fullmatch(r"[0-9]{4,10}", raw):
            # A model may remove thousands separators. Never accept a changed digit.
            for grouping in (",", " "):
                src = format(int(raw), ",").replace(",", grouping)
                hits = list(re.finditer(r"(?<![\d.,+-])" + re.escape(src) + r"(?!\d|[.,]\d)", quote))
                if hits:
                    raw = src
                    break
        expect(hits, "unanchored-number")
        expect(
            any(not re.match(r"\s*(?:%|‰|年|年度|\/\d{2,})", quote[h.end() :]) for h in hits), "ratio-or-year"
        )
        if item["scale"] != 1:
            expect(re.search(SCALES[item["scale"]], norm, re.IGNORECASE), "unanchored-scale")
        if item["quality"] != "exact":
            flags.append("not-exact")
        if re.search(
            r"approximately|nearly|minimum of|at least|about\s+\d|around \d|close to|more than|over\s+\d|plus de |[约約近逾超]\s*\d|\d[+,余]|近\d",
            quote[max(0, hits[0].start() - 16) : hits[0].end() + 3].replace(",", ""),
            re.IGNORECASE,
        ):
            flags.append("approximation")
        if (
            re.search(
                r"计划|計劃|预计|到20\d\d年|至20\d\d年|目标|目標|projected|planned|expected to|aims to",
                quote,
                re.IGNORECASE,
            )
            and spec["kind"] != "budget"
        ):
            flags.append("projection")
        if unit == "fte" and not re.search(TEACHER if m == "faculty.fte" else LEARNER, quote, re.IGNORECASE):
            flags.append("wrong-population")
        if m == "faculty.full_time" and not re.search(TEACHER, quote, re.IGNORECASE):
            flags.append("faculty-subset")
        if unit == "person" and re.search(
            r"\bfte\b|full.?time equivalent|全时当量|全時當量", quote, re.IGNORECASE
        ):
            flags.append("fte-headcount")
        if m == "students.headcount" and re.search(
            r"enrolment target|recruits|student places|seats|admitted|entrants|首届招生|招生计划|招收|入学新生|累计",
            quote,
            re.IGNORECASE,
        ):
            flags.append("wrong-population")
        if m.startswith("students.") and re.search(
            r"degrees? (?:conferred|awarded)|applicants?|招生名额|规划规模|办学规模|毕业生|毕业人数|degrees? granted|graduates of|pedagogical seats",
            quote,
            re.IGNORECASE,
        ):
            flags.append("wrong-population")
        if (
            m == "students.headcount"
            and re.search(
                r"international students?|undergraduates?|postgraduates?|国际学生|留学生|本科在校生",
                quote,
                re.IGNORECASE,
            )
            and not re.search(
                r"all students|student population|学生总人数|全校学生|Number of students Total",
                quote,
                re.IGNORECASE,
            )
        ):
            flags.append("wrong-population")
        if m in {"students.masters", "students.doctoral", "students.undergraduate"} and re.search(
            r"教師|教师|faculty|staff qualifications|学位占比", quote, re.IGNORECASE
        ):
            flags.append("wrong-population")
        if m in {"students.masters", "students.doctoral"} and re.search(
            r"combined master|硕博连读", quote[max(0, hits[0].start() - 38) : hits[0].start()], re.IGNORECASE
        ):
            flags.append("wrong-population")
        if m == "faculty.headcount" and re.search(
            r"首批配备|首批配備|initial allocation", quote, re.IGNORECASE
        ):
            flags.append("initial-allocation")
        if m == "faculty.headcount" and re.search(
            r"full.?time|专任|專任|administrative staff|administrators|administratifs|international faculty|外籍教师|外籍教師|外籍專任",
            quote,
            re.IGNORECASE,
        ):
            flags.append("faculty-subset")
        if m == "staff.headcount" and re.search(
            r"faculty members (?:&|and) administrators|academic and administrative staff",
            quote,
            re.IGNORECASE,
        ):
            flags.append("combined-workforce-scope")
        if m == "faculty.headcount" and re.search(r"\bacademic staff\b", quote, re.IGNORECASE):
            flags.append("academic-staff-definition")
        if m == "faculty.headcount" and re.search(
            r"faculty members (?:&|and) administrators|academic and administrative staff",
            quote,
            re.IGNORECASE,
        ):
            flags.append("wrong-population")
        if (
            m == "staff.headcount"
            and re.search(
                r"administrative (?:staff|employees)|academic staff|academic personnel|行政職員|行政人员|编制数|personnels administratifs",
                quote,
                re.IGNORECASE,
            )
            and not re.search(
                r"academic and administrative|total staff|employees in total|教职工总数|教職員工總數",
                quote,
                re.IGNORECASE,
            )
        ):
            flags.append("wrong-population")
        if m == "finance.public_grant" and re.search(
            r"专项|專項|生均|per (?:pupil|student)|student aid|scholarships?|research-only|项目补助",
            quote,
            re.IGNORECASE,
        ):
            flags.append("wrong-population")
        if m == "finance.budget_income" and not re.search(
            r"income|revenue|收入|recettes|pendapatan", quote, re.IGNORECASE
        ):
            flags.append("budget-mix")
        if m == "finance.budget_expenditure" and not re.search(
            r"expenditure|expenses?|支出|開支|dépenses|belanja", quote, re.IGNORECASE
        ):
            flags.append("budget-mix")
        if m == "finance.research_expenditure" and not re.search(
            r"cost|expenditure|expenses|支出|开支|開支|dépenses", quote, re.IGNORECASE
        ):
            flags.append("wrong-population")
        if m == "finance.research_expenditure" and re.search(
            r"instruction and research|教学及研究|教學及研究", quote, re.IGNORECASE
        ):
            flags.append("instruction-included")
        if spec["kind"] in {"flow", "stock"} and re.search(
            PATTERNS["finance.budget_total"], quote, re.IGNORECASE
        ):
            flags.append("budget-mix")
        if m == "finance.endowment_balance" and re.search(
            r"return on|earnings|interest income|distribution from|收益|捐赠收入|捐款收入|捐贈收入|利息",
            quote,
            re.IGNORECASE,
        ):
            flags.append("stock-not-shown")
        if m == "finance.endowment_balance" and not re.search(
            r"as at|as of|ending|fair value|market value|balance|余额|期末|市值|結餘", norm, re.IGNORECASE
        ):
            flags.append("stock-not-shown")
    if not re.search(PATTERNS[m], quote, re.IGNORECASE):
        flags.append("label-outside-quote")
    currency = item["currency"]
    if unit == "money":
        expect(currency == "" or currency in MONEY_UNITS, "currency")
        if not currency or not re.search(MONEY_UNITS[currency], context, re.IGNORECASE):
            flags.append("currency-unverified")
        if item["scale"] == 1 and re.search(
            r"expressed in thousands|以港幣千元列示|单位[：: ]+万元", norm, re.IGNORECASE
        ):
            flags.append("scale-uncertain")
    else:
        expect(not currency, "unexpected-currency")
    if m == "faculty.full_time" and "專任教師(含教官)總數" in quote:
        flags.append("military-instructors-included")
    if m == "faculty.full_time" and re.search(r"不含教.{0,40}官", norm):
        flags.append("military-instructors-excluded")
    period = resolve_period(
        item["period"], context, BASIS.get(spec["kind"]), source_url=document["url"], cover=cover
    )
    if not period:
        flags.append("period-missing")
    elif (
        not TARGET["start"] <= period["endYear"] <= TARGET["end"] or period.get("date", "") > TARGET["cutoff"]
    ):
        flags.append("outside-period")
    if packet["scope"] == "unit":
        flags.append("unit-scope")
    if document["origin"] == "repository":
        flags.append("deposited-report")
    loc = {
        "sha256": document["sha256"],
        "textSha256": document["textRef"],
        "url": document["url"],
        "origin": document["origin"],
        "page": block["page"],
        "block": block["id"],
        "offset": block["offset"],
        "quote": quote,
        "step": document["step"],
        "captured": document["captured"],
    }
    obs = {
        "schema": SCHEMA,
        "qid": packet["qid"],
        "metric": m,
        "definition": spec["version"],
        "scope": packet["scope"],
        "period": period,
        "periodRaw": item["period"],
        "value": value,
        "raw": raw,
        "unit": unit,
        "scale": item["scale"],
        "currency": currency or None,
        "accountingBasis": BASIS.get(spec["kind"]),
        "evidence": loc,
        "quality": item["quality"],
        "review": "hold",
        "flags": sorted(set(flags)),
    }
    if value is None:
        obs["missing_reason"] = item["quality"]
    obs["id"] = "ob." + digest(obs)
    return obs


def validate_observation(obj):
    """Strict import path, including null vs real zero and basis/currency separation."""
    expect(isinstance(obj, dict) and obj.get("schema") == SCHEMA, "observation-schema")
    required = {
        "id",
        "schema",
        "qid",
        "metric",
        "definition",
        "scope",
        "period",
        "periodRaw",
        "value",
        "raw",
        "unit",
        "scale",
        "currency",
        "accountingBasis",
        "evidence",
        "quality",
        "review",
        "flags",
    }
    missing = obj.get("value") is None
    expect(set(obj) == (required | ({"missing_reason"} if missing else set())), "observation-fields")
    expect(
        all(type(obj[k]) is str for k in ("id", "qid", "metric", "scope", "quality", "periodRaw"))
        and type(obj["evidence"]) is dict
        and type(obj["scale"]) is int
        and obj["scale"] in SCALES
        and (obj["currency"] is None or type(obj["currency"]) is str)
        and (obj["period"] is None or type(obj["period"]) is dict),
        "types",
    )
    expect(obj["metric"] in DEFS, "metric")
    spec = DEFS[obj["metric"]]
    expect(obj["definition"] == spec["version"] and obj["unit"] == spec["unit"], "unit-definition")
    expect(re.fullmatch("Q[1-9][0-9]*", obj["qid"]) and obj["scope"] in {"institution", "unit"}, "subject")
    expect(obj["review"] == "hold" and obj["quality"] in QUALITIES, "review")
    expect(
        type(obj["flags"]) is list
        and all(type(s) is str and re.fullmatch(r"[a-z0-9-]{1,70}", s) for s in obj["flags"])
        and obj["flags"] == sorted(set(obj["flags"])),
        "flags",
    )
    expect(obj["accountingBasis"] == BASIS.get(spec["kind"]), "accounting-basis")
    if spec["unit"] == "money":
        expect(
            obj["currency"] in MONEY_UNITS
            or ("currency-unverified" in obj["flags"] and obj["currency"] is None),
            "currency",
        )
    else:
        expect(obj["currency"] is None, "person-money")
    ev = obj["evidence"]
    expect(
        all(
            type(ev.get(k)) is str
            for k in ("sha256", "textSha256", "url", "origin", "block", "quote", "step", "captured")
        )
        and re.fullmatch(r"s[1-9][0-9]*", ev["block"])
        and ev["captured"].endswith("Z"),
        "evidence-types",
    )
    try:
        datetime.fromisoformat(ev["captured"].replace("Z", "+00:00"))
        link = urlsplit(ev["url"])
        expect(
            link.hostname
            and link.port in {None, 443}
            and not link.username
            and not link.password
            and not re.search(r"[\s#?@\\]", ev["url"]),
            "evidence-link",
        )
    except (ValueError, UnicodeError):
        raise Invalid("evidence-format") from None
    if missing:
        expect(
            obj["raw"] is None
            and obj["quality"] == obj["missing_reason"]
            and obj["missing_reason"] in MISSING
            and obj["scale"] == 1
            and re.search(DISCLOSURE[obj["missing_reason"]], obj["evidence"]["quote"], re.IGNORECASE),
            "missing-reason",
        )
    else:
        expect(
            type(obj["value"]) in (int, float)
            and (spec["unit"] != "person" or type(obj["value"]) is int)
            and obj["quality"] not in MISSING
            and number(obj["raw"], obj["scale"], obj["unit"]) == obj["value"],
            "observation-value",
        )
    ev = obj["evidence"]
    if "support" in ev:
        a = ev["support"]
        expect(
            isinstance(a, dict)
            and set(a) == {"block", "role", "sha256", "page", "offset", "quote"}
            and a["block"] == ev["block"]
            and a["sha256"] == ev["sha256"]
            and type(a["page"]) is int
            and type(ev["page"]) is int
            and 1 <= a["page"] < ev["page"]
            and type(a["offset"]) is int
            and a["offset"] >= 0
            and type(a["quote"]) is str
            and 0 < len(a["quote"]) <= 90
            and not DONT.search(a["quote"]),
            "support-locator",
        )
        expect(
            (
                a["role"] == "academic_year"
                and "report-period-context" in obj["flags"]
                and "本学年" in ev["quote"]
                and obj["periodRaw"]
                and a["quote"] == obj["periodRaw"] + " 学年"
            )
            or (
                a["role"] == "preceding_subject"
                and a["page"] + 1 == ev["page"]
                and obj["metric"] == "students.headcount"
                and "cross-page-label" in obj["flags"]
                and a["quote"].startswith("在校生从 ")
                and ev["quote"].startswith("扩大到近 ")
            ),
            "support-role",
        )
    else:
        expect(
            not set(obj["flags"]).intersection({"report-period-context", "cross-page-label"}),
            "support-missing",
        )
    if "scan" in ev:
        from .scan import verify_pointer

        verify_pointer(obj)
    else:
        expect("scanned-table" not in obj["flags"], "no-scan-pointer")
    expect(
        set(ev) - {"support", "scan"}
        == {"sha256", "textSha256", "url", "origin", "page", "block", "offset", "quote", "step", "captured"}
        and all(re.fullmatch("[a-f0-9]{64}", ev[k]) for k in ("sha256", "textSha256", "step"))
        and ev["origin"] in {"institution", "authority", "repository"}
        and ev["url"].startswith("https://")
        and "?" not in ev["url"]
        and type(ev["page"]) is int
        and ev["page"] > 0
        and type(ev["offset"]) is int
        and ev["offset"] >= 0
        and 0 < len(ev["quote"]) <= 220
        and not DONT.search(ev["quote"]),
        "evidence",
    )
    if not obj["period"]:
        expect("period-missing" in obj["flags"], "period-flag")
    elif (
        not TARGET["start"] <= obj["period"].get("endYear", 0) <= TARGET["end"]
        or obj["period"].get("date", "") > TARGET["cutoff"]
    ):
        expect("outside-period" in obj["flags"], "period-flag")
    if obj["scope"] == "unit":
        expect("unit-scope" in obj["flags"], "unit-scope")
    if obj["quality"] in {"lower_bound", "approximate"}:
        expect("not-exact" in obj["flags"], "precision-flag")
    expect(
        obj["period"]
        == resolve_period(
            obj["periodRaw"], clean_text(obj["periodRaw"]), obj["accountingBasis"], source_url=ev["url"]
        )
        or (obj["period"] is None and "period-missing" in obj["flags"]),
        "period",
    )
    expect(obj["id"] == "ob." + digest({k: v for k, v in obj.items() if k != "id"}), "observation-digest")
    return obj


def draft(item, task_id, at):
    """Return linked legacy records only where both schemas express the same facts."""
    validate_observation(item)
    m = item["metric"]
    p = item["period"]
    if (
        not DEFS[m]["legacy"]
        or item["scope"] != "institution"
        or not p
        or p["precision"] not in {"day", "year"}
        or item["flags"]
        or item["quality"] in {"lower_bound", "approximate"}
    ):
        return []
    ev = item["evidence"]
    period = (
        {"precision": "year", "year": p["year"]}
        if p["precision"] == "year"
        else {"precision": "day", "date": p["date"]}
    )
    evidence = {
        "kind": "Evidence",
        "schema_version": DRAFT,
        "id": "ev." + digest([item["id"], task_id]),
        "task_id": task_id,
        "source_id": "web." + ev["step"],
        "captured_at": ev["captured"],
        "sha256": ev["sha256"],
        "locator": f"page {ev['page']} block {ev['block']} offset {ev['offset']}",
        "origin": "web",
        "uri": ev["url"],
        "snapshot_id": "raw." + ev["textSha256"],
        "excerpt": ev["quote"],
    }
    dimensions = (
        {"currency": item["currency"], "accounting_basis": item["accountingBasis"]}
        if item["unit"] == "money"
        else {}
    )
    obs = {
        "kind": "Observation",
        "schema_version": DRAFT,
        "id": item["id"],
        "entity_id": "uni." + item["qid"],
        "period": period,
        "evidence_ids": [evidence["id"]],
        "metric": m,
        "definition_version": item["definition"],
        "scope": item["scope"],
        "unit": item["unit"],
        "dimensions": dimensions,
        "method": "reported",
        "value": item["value"],
        "recorded_at": at,
    }
    if item["value"] is None:
        obs["missing_reason"] = item["missing_reason"]
    review = {
        "kind": "Review",
        "schema_version": DRAFT,
        "id": "rv." + digest(obs),
        "candidate_id": obs["id"],
        "verdict": "hold",
        "reason": "Independent verification required before scoring",
        "reviewer": "policy.research-v2",
        "policy_version": "research-v2",
        "decided_at": at,
    }
    return [evidence, obs, review]


def policy_key(selection, subject, metric, scope, revision):
    spec = DEFS[metric]
    return "task." + digest([selection, subject, metric, spec["version"], scope, TARGET, revision, RULES])


def run_record(task, metric_result):
    outcome = metric_result["state"]
    if outcome not in {"submitted", "no_data", "retry", "blocked", "failed"}:
        return None
    ids = metric_result["observations"]
    expect((outcome == "submitted") == bool(ids), "outcome-results")
    if outcome == "no_data":
        expect(metric_result["reason"] in ABSENCE and metric_result["coverage"]["complete"], "empty-proof")
    session = metric_result["session"]
    return {
        "kind": "Run",
        "schema_version": DRAFT,
        "id": "run." + digest([task["id"], session, metric_result["attempt"]]),
        "task_id": task["id"],
        "attempt": metric_result["attempt"],
        "session_id": session,
        "runtime": metric_result["runtime"],
        "model": metric_result["model"],
        "skill_version": "ranking.2",
        "started_at": task["created_at"],
        "ended_at": metric_result["ended"],
        "outcome": outcome,
        "result_ids": ids,
        "detail": metric_result["reason"],
    }


def task_record(task_id, qid, metric, revision, receipts, created):
    return {
        "kind": "TaskSpec",
        "schema_version": DRAFT,
        "id": task_id,
        "operation": "extract",
        "role": "research.ranking",
        "source_ids": ["web." + r["stepId"] for r in receipts],
        "target_ref": "uni." + qid + "/" + metric,
        "input_revision": revision,
        "output_kind": "Observation",
        "allowed_tools": ["search", "fetch", "download", "read_packet"],
        "timeout_seconds": 1800,
        "max_steps": 24,
        "dedupe_key": task_id,
        "created_at": created,
    }

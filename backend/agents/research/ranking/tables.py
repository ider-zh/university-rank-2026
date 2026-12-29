"""Deterministic readers for tables already captured by this workflow.

These readers do not manufacture a period or a fact. A missing label, incomplete
table or mismatched column is not a zero. A failed inference stays in the ledger.
"""

import re

from ..store import digest
from .contract import observation, validate_observation
from .evidence import clean_text

INTEGER = r"(?:[1-9]\d{0,2}(?:,\d{3})+|0|[1-9]\d{0,7})"
STUDENT_TABLE = re.compile(
    r"Number of (?P<subject>international students|students) Total (?P<total>NUM) "
    r"Doctorate (?P<doctoral>NUM) Master['’]s (?P<masters>NUM) "
    r"Combined Master['’]s and Doctorate (?P<joint>NUM) Bachelor['’]s (?P<bachelors>NUM) "
    r"Etc\. (?P<other>NUM)(?![\d,])".replace("NUM", INTEGER)
)
STAFF_TABLE = re.compile(
    r"Number of professors Total (?P<total>NUM) Professor/ Associate professor (?P<a>NUM) "
    r"Assistant professor/ Full-time lecturer (?P<b>NUM) Adjunct professor/ Visiting professor (?P<c>NUM) "
    r"Part-time lecturer (?P<d>NUM) Etc\. (?P<other>NUM)(?![\d,])".replace("NUM", INTEGER)
)
VOCATIONAL = re.compile(
    r"落实政策表 序号 指标 单位 (?P<year>20[0-9]{2}) 年 备注 .{1,130}?"
    r"教职员工额定编制数 人 \d+ 引用 \d+ 教职工总数 人 (?P<workers>\d+) 引用 "
    r"其中:专任教师总数 人 (?P<faculty>\d+) 引用"
)


def tagged(obj, *flags):
    new = dict(obj, flags=sorted(set(obj["flags"]).union(flags)))
    new["id"] = "ob." + digest({k: v for k, v in new.items() if k != "id"})
    return validate_observation(new)


def unbalanced(match):
    numbers = {k: int(v.replace(",", "")) for k, v in match.groupdict().items() if k != "subject"}
    return numbers.pop("total") != sum(numbers.values())


def education_statistics(block):
    """Recognise the government portal's labeled columns. Joint enrolment is its own category."""
    text = clean_text(block["text"])
    for mt in STUDENT_TABLE.finditer(text):
        flags = ["table-sum-conflict"] if unbalanced(mt) else []
        if mt["subject"] == "international students":
            yield "students.international", mt["total"], "", mt[0], flags
            continue
        for subkey, m in (
            ("total", "headcount"),
            ("doctoral", "doctoral"),
            ("masters", "masters"),
            ("bachelors", "undergraduate"),
        ):
            yield "students." + m, mt[subkey], "", mt[0], flags
    for mt in STAFF_TABLE.finditer(text):
        flags = ["includes-visiting-part-time"]
        if unbalanced(mt):
            flags.append("table-sum-conflict")
        yield "faculty.headcount", mt["total"], "", mt[0].split(" Professor/")[0], flags


def workforce_statistics(block):
    """Use the statistics year of the policy table, not the report publication year."""
    for mt in VOCATIONAL.finditer(clean_text(block["text"])):
        extra = ["table-sum-conflict"] if int(mt["faculty"]) > int(mt["workers"]) else []
        for key, metric in (("workers", "staff.headcount"), ("faculty", "faculty.full_time")):
            yield metric, mt[key], mt["year"], mt[0].split(" 引用 3 ")[-1], extra


def unit_statistics(block):
    """A faculty's own bilingual figures. Administrative staff do not represent all employees."""
    hit = re.search(
        r"(\d[\d ]*) [EÉ]tudiants (\d[\d ]*) Enseignants & enseignants-chercheurs "
        r"\d[\d ]* personnels administratifs et techniques\b",
        clean_text(block["text"]),
    )
    if not hit:
        return
    yield "students.headcount", hit[1], "", hit[0][: hit.start(2) - hit.start() - 1], []
    yield "faculty.headcount", hit[2], "", hit[2] + " Enseignants & enseignants-chercheurs", []


# A narrative can give two inconsistent totals for the same year. Parse only
# labeled figures, always keep the full evidence pointer, and never add groups.
CAMPUS_TOTAL = re.compile(
    r"The university is home to (?:a total of )?(?P<total>NUM) "
    r"(?:regular students and online students|students), (?P<work>NUM) "
    r"(?P<role>Academic (?:and Administrative )?Staff),? including "
    r"(?P<subset>NUM) international Faculty Members, (?:and (?P<admins>NUM) administrators, )?"
    r"totali?ng (?P<people>NUM) individuals\b".replace("NUM", INTEGER),
    re.IGNORECASE,
)


def people_statement(block, packet):
    """Recognise an institution summary when the same report has an unambiguous year span."""
    covers = [
        b["text"] for b in packet["blocks"] if b["document"] == block["document"] and b["kind"] == "cover"
    ]
    years = set(re.findall(r"\b20\d\d[-–/]20\d\d\b", " ".join(covers)))
    if len(years) != 1:
        return
    year = years.pop()
    for match in CAMPUS_TOTAL.finditer(clean_text(block["text"])):
        if len(match[0]) > 220:
            continue

        def num(k, row=match):
            return int(row[k].replace(",", "")) if row[k] else 0

        flags = []
        if num("people") < max(num("total"), num("work")) or num("subset") > num("work"):
            flags.append("table-sum-conflict")
        yield "students.headcount", match["total"], year, match[0].split(", ")[0], flags
        combined = "administrative" in match["role"].lower()
        metric = "staff.headcount" if combined else "faculty.headcount"
        context = match[0][match.start("work") - match.start() : match.end("role") - match.start()]
        yield metric, match["work"], year, context, flags


def read_tables(record):
    packet = record["evidence"]["packet"]
    docs = {d["id"]: d for d in record["evidence"]["documents"]}
    out = {}
    for block in packet["blocks"]:
        doc = docs[block["document"]]
        if doc["id"] not in record["identified"] or block["kind"] != "body":
            continue
        if packet["scope"] == "unit":
            if doc["origin"] != "institution":
                continue
            reader = unit_statistics
        else:
            reader = education_statistics if doc["origin"] == "authority" else workforce_statistics
        entries = list(reader(block))
        if packet["scope"] == "institution" and doc["origin"] == "institution":
            entries.extend(people_statement(block, packet))
        for m, raw, period, excerpt, flags in entries:
            item = {
                "metric": m,
                "block": block["id"],
                "quote": excerpt,
                "raw": raw,
                "period": period,
                "scale": 1,
                "currency": "",
                "quality": "exact",
            }
            obj = tagged(observation(item, doc, packet), *flags)
            out[obj["id"]] = obj
    return list(out.values())

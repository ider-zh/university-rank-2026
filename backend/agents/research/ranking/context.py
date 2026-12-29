"""Short, verifiable pointers into already archived pages outside the model window."""

import re

from ..store import digest
from .contract import TARGET, clean_text, expect, resolve_period, validate_observation
from .evidence import DONT

REPORT = re.compile(r"教育质量年度报告\((20\d\d) 年度\)")
YEAR = re.compile(r"(?<!\d)(20\d\d)[-–](20\d\d) 学年")
PRIOR = re.compile(r"在校生从 [0-9.]+ [千百万人 ]{1,6}(?:左右|以上)?$")


def anchors(doc, pages, blocks):
    """Never send more pages to a model. Pin a year or a label split at the page boundary."""
    if len(pages) < 2:
        return []
    candidates = [
        b
        for b in blocks
        if b["document"] == doc["id"]
        and b["kind"] == "body"
        and 0 < b["page"] <= len(pages)
        and REPORT.match(clean_text(pages[b["page"] - 1]))
    ]
    if not candidates:
        return []
    contents = [clean_text(p) for p in pages]
    years = [(i, m) for i, s in enumerate(contents, 1) for m in YEAR.finditer(s)]
    result = []

    def mark(b, role, page, m):
        result.append(
            {
                "block": b["id"],
                "role": role,
                "sha256": doc["sha256"],
                "page": page,
                "offset": m.start(),
                "quote": m[0],
            }
        )

    for b in candidates:
        text = b["text"]
        h = REPORT.match(contents[b["page"] - 1])
        if "本学年" in text and len(years) == 1:
            n, y = years[0]
            if (
                y[2] == h[1]
                and int(y[1]) + 1 == int(y[2])
                and n < b["page"]
                and "本年度质量报告" in contents[n - 1]
            ):
                mark(b, "academic_year", n, y)
        if b["page"] < 2 or b["offset"] != 0 or not re.match(r" 扩大到近 \d+ 万人,", text[h.end() :]):
            continue
        prev = b["page"] - 1
        prefix = contents[prev - 1].removesuffix(" " + str(prev))
        m = PRIOR.search(prefix)
        if m and prefix.startswith(h[0]):
            mark(b, "preceding_subject", prev, m)
    return result


def attach(record, obs):
    """Retain the quote as written. These contexts always force review."""
    s = obs["evidence"]
    match = [k for k in record.get("context", []) if k["block"] == s["block"]]
    if not match:
        return obs
    flags = set(obs["flags"])
    for a in match:
        expect(
            a["sha256"] == s["sha256"]
            and a["page"] < s["page"]
            and a["offset"] >= 0
            and not DONT.search(a["quote"]),
            "foreign-context",
        )
        if a["role"] == "academic_year" and "本学年" in s["quote"] and not obs["periodRaw"]:
            expect(YEAR.fullmatch(a["quote"]), "context-year")
            label = a["quote"].split()[0]
            period = resolve_period(label, a["quote"])
            expect(TARGET["start"] <= period["endYear"] <= TARGET["end"], "context-range")
            obs = dict(obs, period=period, periodRaw=label)
            flags.discard("period-missing")
            flags.add("report-period-context")
            if obs["metric"] == "faculty.headcount":
                flags.add("faculty-scope-unconfirmed")
        elif (
            a["role"] == "preceding_subject"
            and obs["metric"] == "students.headcount"
            and s["quote"].startswith("扩大到近 ")
            and obs["quality"] == "approximate"
        ):
            expect(
                PRIOR.fullmatch(a["quote"]) and s["page"] == a["page"] + 1 and s["offset"] == 0,
                "context-label",
            )
            flags.difference_update({"label-outside-quote", "wrong-population"})
            flags.add("cross-page-label")
        else:
            continue
        revised = dict(obs, evidence=dict(s, support=a), flags=sorted(flags))
        revised["id"] = "ob." + digest({k: v for k, v in revised.items() if k != "id"})
        return validate_observation(revised)
    return obs

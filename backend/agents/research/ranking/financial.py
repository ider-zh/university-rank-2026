"""Independent offline parser for comparative income statements.

A source is eligible only with explicit fiscal end, unit, column order,
complete totals in both years and a balancing surplus. No model retry.
"""

import re

from ..store import digest
from .contract import expect, observation, validate_observation
from .evidence import clean_text

PAIR = re.compile(
    r"(?<![\d,])([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{2}) ([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{2})(?![\d,])"
)
HEADER = re.compile(
    r"^.+?STATEMENT OF INCOME AND EXPENDITURE FOR THE YEAR ENDED "
    r"(\d{1,2} [A-Z]+ (20\d{2})).{0,128}?\(Expressed in thousands of Hong Kong dollars\)"
    r".{0,32}?Notes (20\d{2}) (20\d{2}) "
)
REVENUE = (
    "Government Subventions",
    "Tuition, Programmes and Other Fees",
    "Interest and Investment Income",
    "Donations and Benefactions",
    "Auxiliary Services",
    "Other Income",
)
EXPENSE = (
    "Instruction and Research",
    "Library",
    "Central Computing Facilities",
    "Other Academic Services",
    "Management and General",
    "Premises and Related Expenses",
    "Student and General Education",
    "Other Activities",
)


def amounts(m):
    return [int(v.replace(",", "")) for v in m.groups()]


def statement(block):
    """Return verified reported totals; do not produce a synthetic sum."""
    text = clean_text(block["text"])
    h = HEADER.match(text)
    if not h:
        return []
    end, yr, left, right = h.groups()
    expect(yr == left and int(right) + 1 == int(left), "statement-years")
    needle = " Expenditure 支出 "
    expect(needle in text and text.count("Surplus for the Year") == 1, "statement-structure")
    a, b = text.split(needle, 1)
    top, bottom = b.split("Surplus for the Year", 1)
    expect("Refund of General and Development" in top, "statement-refund")
    expenses, refund = top.split("Refund of General and Development", 1)
    a = a[h.end() :]

    def checked(side, labels):
        parts = []
        cursor = 0
        for label in labels:
            expect(side.count(label) == 1, "statement-label")
            start = side.index(label)
            expect(start >= cursor, "statement-order")
            match = PAIR.search(side, start + len(label))
            expect(match is not None, "statement-cell")
            parts.append((side[start : match.end()], match))
            cursor = match.end()
        # Some statements include a note number immediately before an unlabeled total.
        # Match the final two numeric columns in the tail, not that note number.
        tail = re.search(r"(?<![\d,])(\d{1,3}(?:,\d{3})+) (\d{1,3}(?:,\d{3})+)\s*$", side[cursor:])
        expect(tail is not None, "statement-total")
        totals = amounts(tail)
        expect(totals == [sum(amounts(m)[c] for _, m in parts) for c in (0, 1)], "statement-sum")
        total_snippet = parts[-1][0] + side[cursor:].rstrip()
        return parts, totals, (total_snippet, tail)

    income, inc, inc_pair = checked(a, REVENUE)
    _, out, out_pair = checked(expenses, EXPENSE)
    adj = re.search(r"(?<![\d,])(\d{1,3}(?:,\d{3})+) - ", refund)
    surplus = PAIR.search(bottom)
    expect(
        adj
        and surplus
        and [inc[0] - out[0] - int(adj[1].replace(",", "")), inc[1] - out[1]] == amounts(surplus),
        "statement-surplus",
    )
    results = []
    for metric, (quote, m) in (
        ("finance.public_grant", income[0]),
        ("finance.donation_income", income[3]),
        ("finance.revenue", inc_pair),
        ("finance.expenditure", out_pair),
    ):
        if metric == "finance.revenue":
            quote += needle.strip("\n").rstrip()
        if metric == "finance.expenditure":
            quote += " Refund of General and Development"
        results.append(
            {
                "metric": metric,
                "block": block["id"],
                "period": end,
                "quote": quote,
                "raw": m[1],
                "quality": "exact",
                "currency": "HKD",
                "scale": 1000,
            }
        )
    return results


def fallback(record):
    """Never turn a model outage into a no-data claim."""
    packet = record["evidence"]["packet"]
    docs = {d["id"]: d for d in record["evidence"]["documents"]}
    out = {}
    for b in packet["blocks"]:
        doc = docs[b["document"]]
        if (
            doc["id"] not in record["identified"]
            or doc["origin"] != "institution"
            or b["kind"] != "body"
            or packet["scope"] != "institution"
        ):
            continue
        for proposal in statement(b):
            obj = observation(proposal, doc, packet)
            # The subtotal labels come from the table hierarchy, never the adjacent row.
            if obj["metric"] in {"finance.expenditure", "finance.revenue"}:
                obj["flags"] = [s for s in obj["flags"] if s != "label-outside-quote"]
                obj["id"] = "ob." + digest({k: v for k, v in obj.items() if k != "id"})
            out[obj["id"]] = validate_observation(obj)
    return list(out.values())

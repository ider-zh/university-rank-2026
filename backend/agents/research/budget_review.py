"""Audit the source columns independently of model and candidate generation."""

from decimal import Decimal
import json
import re

from .tools import Fault

TOTAL = "预算总收入"
CURRENT = "本年度收入"
CARRY = "上年度结转结余"
OTHER = "年度预算经费"
LABELS = (TOTAL, CURRENT, CARRY, OTHER)


def skill_trace(tools):
    attempts = errors = 0
    loaded = False
    started = False
    for item in tools:
        if item["tool"] != "skill":
            started = True
            continue
        attempts += 1
        state = item["state"]
        if state["status"] != "completed":
            errors += 1
        elif (
            not started
            and state["input"].get("name") == "unirank-research"
            and '<skill_content name="unirank-research">' in state["output"]
            and "# UniRank Research" in state["output"]
        ):
            loaded = True
    return dict(attempts=attempts, errors=errors, loaded_before_read=loaded)


def interval(value):
    """Closed conservative envelope at the last published decimal place."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,10}(?:\.\d{1,6})?", value):
        raise Fault("precision")
    number = Decimal(value)
    half = Decimal(5).scaleb(number.as_tuple().exponent - 1)
    return number - half, number + half


def balance(total, current, carry):
    t, a, b = map(interval, (total, current, carry))
    delta = Decimal(current) + Decimal(carry) - Decimal(total)
    compatible = max(a[0] + b[0], t[0]) <= min(a[1] + b[1], t[1])
    return dict(
        delta=str(delta),
        bounds=[list(map(str, x)) for x in (t, a, b)],
        judgment="equal" if not delta else "rounding-possible" if compatible else "outside-rounding",
    )


def extract_answer(text):
    """Retain only constrained numeric proposals. Raw model text stays on the execution host."""
    result = {}
    for fragment in re.findall(r"\{[^{}]{1,512}\}", text):
        try:
            obj = json.loads(fragment, parse_float=str, parse_int=str)
        except ValueError:
            continue
        for key in LABELS:
            value = obj.get(key)
            if value is not None and re.fullmatch(r"\d{1,10}(?:\.\d{1,6})?", str(value)):
                if key in result and result[key] != value:
                    return {}
                result[key] = value
    return result


def audit(detail):
    name, year = detail["name"], detail["year"]
    checked = {}
    for source in detail["review"]["sources"]:
        if source["grade"] != "secondary":
            continue
        loc = source["locator"]
        cells = loc["cells"]
        if source["unit"] != "亿元" or len(cells) != 5:
            raise Fault("audit-unit")
        header = ["".join(cell.split()) for cell in loc["header"]]
        if header[0] == "高校名称":
            if cells[0] != name or header[1:] != [
                "2026预算总收入",
                "本年度收入",
                "上年度结转结余",
                "2025预算总收入",
            ]:
                raise Fault("audit-table")
            row = {TOTAL: cells[header.index(str(year) + TOTAL)]}
            if year == 2026:
                row.update({key: cells[header.index(key)] for key in (CURRENT, CARRY)})
        else:
            if (
                year != 2026
                or cells[1] != name
                or header[-1] != "预算/亿元"
                or not loc["title"].startswith("2026年")
            ):
                raise Fault("audit-period")
            row = {OTHER: cells[-1]}
        if row != source["rows"] or checked.keys() & row.keys():
            raise Fault("audit-extraction")
        checked.update(row)
    for value in checked.values():
        interval(value)
    issues = []
    if TOTAL not in checked or year == 2026 and OTHER not in checked:
        issues.append("missing-table")
    arithmetic = None
    if CURRENT in checked:
        arithmetic = balance(checked[TOTAL], checked[CURRENT], checked[CARRY])
        if arithmetic["judgment"] != "equal":
            issues.append(arithmetic["judgment"])
    if OTHER in checked and TOTAL in checked and Decimal(checked[OTHER]) != Decimal(checked[TOTAL]):
        issues.append("scope-difference")
    run = detail["execution"]
    proposed = run.get("proposed")
    if proposed is not None:
        if {k: Decimal(v) for k, v in proposed.items()} != {k: Decimal(v) for k, v in checked.items()}:
            issues.append("model-difference")
    if run["state"] != "completed" and not run.get("trace", {}).get("loaded_before_read"):
        issues.append("execution-error")
    return dict(checked=checked, arithmetic=arithmetic, issues=issues)


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()] if path.exists() else []

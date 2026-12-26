"""Replay private receipts as year-specific candidates. Never use generated prose as evidence."""

from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

from .budget_sources import archived, CNUR, HEAD, PDF, inputs
from .reconciliation import outcome
from .budget_review import skill_trace
from .store import atomic, digest
from .tools import Fault
from .workflow import snippet_candidates

UNITS = {"元": 1, "万元": 10000, "亿": 10**8, "亿元": 10**8}
FIELDS = (
    "预算总收入",
    "收入总计",
    "支出总计",
    "收支总预算",
    "本年收入合计",
    "本年度收入",
    "上年结转",
    "上年度结转结余",
    "本年支出合计",
    "财政拨款收入",
    "一般公共预算拨款收入",
    "政府性基金预算拨款收入",
    "使用非财政拨款结余",
    "结转下年",
    "年度预算经费",
    "预算",
    "经费预算",
    "预算经费",
    "单年度预算",
)


def table(match, name, year):
    cells = match["cells"]
    if len(cells) != 5 or year not in (2025, 2026):
        raise Fault("table-shape")
    if (
        match["header"] == HEAD
        and cells[0] == name
        and match["title"] == "教育部直属高校2026年经费预算（单位：亿元）"
    ):
        if year == 2025:
            return {"预算总收入": cells[4]}
        return {"预算总收入": cells[1], "本年度收入": cells[2], "上年度结转结余": cells[3]}
    if (
        match["header"] == CNUR
        and cells[1] == name
        and year == 2026
        and match["title"] == "2026年中国大学年度预算经费统计"
    ):
        return {"年度预算经费": cells[4]}
    raise Fault("table-binding")


def verified(task, ev, review):
    qid, year = task["qid"], task["year"]
    name = inputs(qid, year)[0]
    if (
        qid != "Q16952"
        or ev["url"] != PDF[year]
        or review["sha256"] != ev["sha256"]
        or review["qid"] != qid
        or review["name"] != name
        or review["year"] != year
        or review["unit"] != "万元"
        or review["cover"] != f"{name}{year}年度部门预算"
        or review["pages"] != [1, 6, 7, 8]
    ):
        raise Fault("pdf-binding")
    amounts = {k: Decimal(v) for k, v in review["rows"].items()}
    if not (
        amounts["收入总计"]
        == amounts["支出总计"]
        == amounts["本年收入合计"] + amounts["上年结转"] + amounts["使用非财政拨款结余"]
        == amounts["本年支出合计"] + amounts["结转下年"]
    ):
        raise Fault("pdf-totals")
    return dict(grade="official-visual-review", **review)


def classify(sources, failures):
    amounts = {k: {} for k in FIELDS}
    for source in sources:
        for key, value in source["rows"].items():
            if value in ("", "-", "—"):
                continue
            if not re.fullmatch(r"\d+(?:\.\d+)?", value) or source["unit"] not in UNITS:
                raise Fault("amount")
            unit = source["unit"]
            amounts[key].setdefault(Decimal(value) * UNITS[unit], dict(value=value, unit=unit))
    conflicts = [k for k, v in amounts.items() if len(v) > 1]
    fields = {k: next(iter(v.values())) if len(v) == 1 else None for k, v in amounts.items()}
    if (
        amounts["年度预算经费"]
        and amounts["预算总收入"]
        and set(amounts["年度预算经费"]) != set(amounts["预算总收入"])
    ):
        conflicts.append("年度预算经费与预算总收入口径待核")
    for source in sources:
        rows = source["rows"]
        if (
            source.get("grade") == "secondary"
            and all(
                rows.get(k) not in (None, "", "-", "—")
                for k in ("本年度收入", "上年度结转结余", "预算总收入")
            )
            and Decimal(rows["预算总收入"]) != Decimal(rows["本年度收入"]) + Decimal(rows["上年度结转结余"])
        ):
            conflicts.append("汇总表分项之和与预算总收入有差异")
    if conflicts:
        state = "review"
    elif any(fields.values()):
        state = "candidate"
    elif failures:
        state = "error"
    else:
        state = "no-results"
    return dict(
        state=state,
        fields=fields,
        conflicts=conflicts,
        issues=failures,
        transport_error=any(
            re.search("timeout|network|unreachable|ssh-error|connect", f or "") for f in failures
        ),
    )


def excerpts(page, name, year):
    """Only publish the matched, bounded phrase. Do not export arbitrary snippet text."""
    for hit in snippet_candidates(page, name, year):
        text = re.sub(r"\s+", "", hit["snippet"])
        phrase = re.search(
            rf"(?:{re.escape(name)}{year}年度?|{year}年度?{re.escape(name)})的?"
            rf"{hit['scope']}(?:为|达|是|[:：])?{re.escape(hit['value'])}{hit['unit']}",
            text,
        )
        if phrase:
            yield hit, phrase[0]
    # Match a single dated ranking clause without using the query to supply evidence.
    for hit in page.get("results", []):
        snippet = hit["snippet"]
        match = re.search(
            rf"当 {year}年 [\u4e00-\u9fff]{{2,9}}高校 经费预算 数据揭晓，[^\d。]{{0,32}}： "
            rf"{re.escape(name)} 以(\d+(?:\.\d+)?) (亿元) 的天量预算",
            snippet,
        )
        if match:
            yield (
                dict(
                    grade="search-unverified",
                    scope="经费预算",
                    unit=match[2],
                    value=match[1],
                    source_url=hit["url"],
                    snippet=snippet,
                ),
                match[0],
            )


def public_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.netloc != parts.hostname:
        raise Fault("public-url")
    clean = parts._replace(query="", fragment="").geturl()
    article = parse_qs(parts.query).get("id", [""])[0]
    if clean == "https://baijiahao.baidu.com/s" and re.fullmatch(r"\d{10,24}", article):
        return clean + "?id=" + article
    return clean


def evidence(root, task, calls):
    name, query, urls = inputs(task["qid"], task["year"])
    year = task["year"]
    sources, failures, seen = [], [], set()
    db = sqlite3.connect((root / "evidence/research.db").as_uri() + "?mode=ro", uri=True)
    try:
        archive = [archived(root.parent / "scu-public-20261226/evidence", url, name) for url in urls]
        # Also check tables omitted by a model. Keep this separate from MCP counts.
        audit = [
            dict(tool="fetch", task=p["task"], state=p["state"], audit=True)
            for p in archive
            if not any(c["task"] == p["task"] for c in calls)
        ]
        for call in calls + audit:
            key = call["task"]
            if call["state"] == "error":
                failures.append(call["reason"])
                continue
            if key in seen:
                continue
            seen.add(key)
            if call["tool"] == "fetch":
                (page,) = [p for p in archive if p["task"] == key]
                ev = page["evidence"]
                for match in page["table_matches"]:
                    sources.append(
                        dict(
                            grade="secondary",
                            access="audit-only" if call.get("audit") else "cached-tool",
                            task=key,
                            at=ev["at"],
                            url=ev["url"],
                            sha256=ev["sha256"],
                            text_sha256=ev["text_sha256"],
                            locator=match,
                            unit="亿元",
                            rows=table(match, name, year),
                        )
                    )
                continue
            row = db.execute("SELECT result FROM tasks WHERE id=?", (key,)).fetchone()
            page = json.loads(row[0])
            ev = page["evidence"]
            if page["action"] != call["tool"] or page["task"] != key:
                raise Fault("receipt-binding")
            call.update(at=ev["at"], attempts=ev["attempts"], sha256=ev.get("sha256"))
            if call["tool"] == "download":
                if ev["object"] != ev["sha256"] or not re.fullmatch("[a-f0-9]{64}", ev["object"]):
                    raise Fault("pdf-object")
                if digest((root / "evidence/raw" / ev["object"]).read_bytes()) != ev["sha256"]:
                    raise Fault("pdf-hash")
                reviews = json.loads(Path(__file__).with_name("budget_review.json").read_bytes())
                (review,) = [r for r in reviews if r["sha256"] == ev["sha256"]]
                sources.append(dict(verified(task, ev, review), task=key, at=ev["at"], url=ev["url"]))
            elif call["tool"] == "search":
                if ev["query"] != query or ev["engine"] != "baidu":
                    raise Fault("query-binding")
                call.update(
                    query=query,
                    engine=ev["engine"],
                    text_sha256=ev.get("text_sha256"),
                    hits=len(page.get("results", [])),
                )
                for hit, excerpt in excerpts(page, name, year):
                    scope = hit["scope"]
                    # Raw snippets and tracking links stay in the private ledger.
                    sources.append(
                        dict(
                            grade=hit["grade"],
                            original_checked=False,
                            task=key,
                            at=ev["at"],
                            snippet_sha256=digest(hit["snippet"].encode()),
                            url=public_url(hit["source_url"]),
                            scope=hit["scope"],
                            excerpt=excerpt,
                            unit=hit["unit"],
                            rows={scope: hit["value"]},
                        )
                    )
    finally:
        db.close()
    return dict(
        classify(sources, failures),
        sources=sources,
        independence="unknown",
        includes_six_hospitals=next(
            (s["includes_six_hospitals"] for s in sources if s["grade"] == "official-visual-review"), None
        ),
    )


def export(store, tasks):
    for task in tasks:
        key = digest(task)
        row = store.db.execute("SELECT result FROM tasks WHERE id=?", (key,)).fetchone()
        if not row or not row[0]:
            continue
        result = outcome(key, json.loads(row[0]))
        if result.get("requests"):
            review = evidence(store.root, task, result["calls"])
        else:
            review = dict(state=result["state"], fields=None, sources=[])
        if "proposed" in result:
            path = store.root / "jobs" / f"{task['qid']}-{task['year']}" / "audit/events.jsonl"
            events = [json.loads(line) for line in path.read_bytes().splitlines()]
            result["trace"] = skill_trace([e["part"] for e in events if e["type"] == "tool_use"])
        if result.get("skill") is False and not result.get("trace", {}).get("loaded_before_read"):
            review["issues"].append("skill-not-loaded")
            review["state"] = "review"
            path = store.root / "jobs" / f"{task['qid']}-{task['year']}" / "audit/events.jsonl"
            for line in path.read_bytes().splitlines():
                event = json.loads(line)
                part = event.get("part", {})
                if part.get("tool") == "skill" and "Transport error" in part["state"].get("error", ""):
                    review["transport_error"] = True
                    review["issues"].append("skill-transport")
        detail = dict(
            task,
            name=inputs(task["qid"], task["year"])[0],
            key=key,
            cost=None,
            execution=result,
            review=review,
        )
        target = store.root / "exports" / task["qid"] / f"{task['year']}.json"
        atomic(target, (json.dumps(detail, ensure_ascii=False, indent=2) + "\n").encode())
        if review["state"] in ("candidate", "review"):
            with store.write():
                store.event("output", key, action="added")
        yield detail

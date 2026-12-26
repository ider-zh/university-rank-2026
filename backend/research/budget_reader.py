"""Bounded stdio MCP reader for a single approved budget task on 227."""

import json
import os
from pathlib import Path
import re
import sys
import time

BASE = Path(__file__).resolve().parents[3]
if __name__ == "__main__":
    os.umask(0o077)
    os.environ["HOME"] = str(BASE.parents[3])
    sys.path[:0] = [str(BASE / "workspace"), str(BASE / "venv")]

from backend.research import remote_web
from backend.research.budget_sources import INDEX, PDF, PILOT, archived, inputs, pages
from backend.research.store import Store
from backend.research.web import read_task


def schema(name, description, **choices):
    props = {k: dict(type="string", enum=list(v)) for k, v in choices.items()}
    return dict(
        name=name,
        description=description,
        inputSchema=dict(type="object", properties=props, required=list(props), additionalProperties=False),
    )


def execute(tool, args):
    if tool == "fetch" and args.get("url") in urls:
        return archived(BASE.parent / "scu-public-20261226/evidence", args["url"], name)
    if tool == "download" and qid == "Q16952" and args == {"url": PDF[year]}:
        value, opts = PDF[year], dict(referrer=INDEX, language="zh-CN")
    elif tool == "search" and qid != "Q16952" and args == {"query": query, "site": "baidu"}:
        value, opts = query, dict(site="baidu", language="zh-CN")
        if (BASE / "baidu-stop").exists():
            return dict(state="error", reason="prior-restriction")
    else:
        raise ValueError()
    result = read_task(
        db, "227", tool, value, opts, "pilot25", transport=lambda _, spec: remote_web.execute(spec)
    )
    if tool == "search":
        if result["state"] == "error":
            (BASE / "baidu-stop").touch()
        result.pop("text", None)
    elif result["state"] == "ok":
        parts = pages(db.root, result["evidence"])
        result["pages"] = len(parts)
        result["image_or_blank_pages"] = [i for i, text in enumerate(parts, 1) if not text.strip()]
        result["physical_pages"] = {
            i: "\n".join(
                " ".join(line.split())
                for line in text.splitlines()
                if i == 1
                or re.search(
                    "预算总|收支预算|财政拨款收入|本年收入|本年支出|医院|上年结|收入总计|支出总计|单位：万元",
                    line.replace(" ", ""),
                )
            )[:1200]
            for i, text in enumerate(parts, 1)
        }
    return result


def dispatch(method, params):
    if method == "initialize":
        return dict(
            protocolVersion=params["protocolVersion"],
            capabilities={"tools": {}},
            serverInfo={"name": "research", "version": "1"},
        )
    if method == "tools/list":
        return dict(tools=tools)
    if method != "tools/call":
        return {}
    tool = params["name"]
    start = time.time()
    try:
        result = execute(tool, params.get("arguments", {}))
    except Exception as exc:
        result = dict(state="error", reason=type(exc).__name__)
    with (audit / "calls.jsonl").open("a") as log:
        log.write(
            json.dumps(
                dict(
                    tool=tool,
                    start=start,
                    end=time.time(),
                    state=result["state"],
                    reason=result.get("reason"),
                    task=result.get("task"),
                    reused=result.get("reused"),
                )
            )
            + "\n"
        )
    return dict(content=[dict(type="text", text=json.dumps(result, ensure_ascii=False)[:11000])])


if __name__ == "__main__":
    qid, fy = sys.argv[1].split("-")
    year = int(fy)
    if qid not in PILOT:
        raise ValueError()
    name, query, urls = inputs(qid, year)
    audit = BASE / "jobs" / sys.argv[1] / "audit"
    db = Store(BASE / "evidence", {})
    tools = [schema("fetch", f"读取已有汇总表的{name}行和列头，使用对应年份", url=urls)]
    if qid == "Q16952":
        tools.append(schema("download", "读取学校年度部门预算PDF及物理页码", url=[PDF[year]]))
    else:
        tools.append(schema("search", "保留原始搜索摘要", query=[query], site=["baidu"]))
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" in msg:
            value = dispatch(msg["method"], msg.get("params", {}))
            print(json.dumps(dict(jsonrpc="2.0", id=msg["id"], result=value)), flush=True)

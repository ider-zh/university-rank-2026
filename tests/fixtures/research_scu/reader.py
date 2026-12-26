"""Restricted stdio adapter for OpenCode, isolated 227 trial only."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
os.umask(0o077)
os.environ["HOME"] = str(ROOT.parents[3])
sys.path[:0] = [str(ROOT / "workspace"), str(ROOT / "venv")]
from backend.research import remote_web
from backend.research.store import Store
from backend.research.web import read_task

DB = Store(ROOT / "evidence", {})
PAGES = {
    "https://app.gaokaozhitongche.com/news/h/xO3EVbZ2": "browser",
    "https://www.cnur.com/detail/4350.html": "http",
}
SITES = ["baidu", "bing", "360", "duckduckgo-html"]


def schema(name, description, properties, required):
    return dict(name=name, description=description, inputSchema=dict(
        type="object", properties=properties, required=required, additionalProperties=False))


TOOLS = [
    schema("search", "查询包含四川大学，保留摘要及来源。每次一个引擎。",
           dict(query=dict(type="string"), site=dict(type="string", enum=SITES)), ["query", "site"]),
    schema("fetch", "读取已授权的高校预算公开汇总页及四川大学表格行。",
           dict(url=dict(type="string", enum=list(PAGES))), ["url"]),
]


def execute(name, args):
    if name == "search":
        value = args["query"]
        if "四川大学" not in value or args["site"] not in SITES:
            raise ValueError()
        options = dict(site=args["site"], language="zh-CN")
    elif name == "fetch":
        value = args["url"]
        options = dict(language="zh-CN", mode=PAGES[value], row="四川大学")
    else:
        raise ValueError()
    result = read_task(DB, "227", name, value, options, "scu-public-20261226",
                       transport=lambda _, spec: remote_web.execute(spec))
    if name == "search":
        result.pop("text", None)
        result["results"] = result.get("results", [])[:8]
    else:
        result.pop("links", None)
    return result


def dispatch(method, params):
    if method == "initialize":
        return dict(protocolVersion=params["protocolVersion"], capabilities={"tools": {}},
                    serverInfo={"name": "research", "version": "1"})
    if method == "tools/list":
        return dict(tools=TOOLS)
    if method != "tools/call":
        return {}
    name = params["name"]
    start = time.time()
    try:
        result = execute(name, params.get("arguments", {}))
    except Exception as exc:
        result = dict(state="reader-error", reason=type(exc).__name__)
    with (ROOT / "audit" / "calls.jsonl").open("a") as log:
        log.write(json.dumps(dict(tool=name, start=start, end=time.time(), state=result["state"],
                                  task=result.get("task"), reused=result.get("reused"))) + "\n")
    return dict(content=[dict(type="text", text=json.dumps(result, ensure_ascii=False)[:11000])])


if __name__ == "__main__":
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" in msg:
            result = dispatch(msg["method"], msg.get("params", {}))
            print(json.dumps(dict(jsonrpc="2.0", id=msg["id"], result=result)), flush=True)

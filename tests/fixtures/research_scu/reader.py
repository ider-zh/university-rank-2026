"""Restricted stdio adapter for OpenCode, isolated 227 trial only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
os.umask(0o077)
os.environ["HOME"] = str(ROOT.parents[3])
sys.path[:0] = [str(ROOT / "workspace"), str(ROOT / "venv")]
from backend.research import remote_web
from backend.research.store import Store, digest
from backend.research.web import read_task, clean, safe

DB = Store(ROOT / "evidence", {})
URL = {"type": "string", "description": "https://... on scu.edu.cn or subdomain"}
SITES = ["baidu", "bing", "360", "sogou", "duckduckgo-html"]
DOMAINS = ["scu.edu.cn", "xxgk.scu.edu.cn"]


def schema(name, description, properties, required):
    return dict(name=name, description=description, inputSchema=dict(
        type="object", properties=properties, required=required, additionalProperties=False))


TOOLS = [
    schema("search", "搜索四川大学中文资料，每次一个引擎。query 要包含四川大学。",
           dict(query=dict(type="string"), site=dict(type="string", enum=SITES),
                domain=dict(type="string", enum=DOMAINS)), ["query", "site"]),
    schema("fetch", "读取四川大学官网并列出相关链接。信息公开门户 https://xxgk.scu.edu.cn/ 可逐级追踪财务预算。",
           dict(url=URL), ["url"]),
    schema("download", "下载四川大学PDF并自动登记证据，返回文件摘要、物理页码和预算表关键行。可选 page 查看单页，复用原件。",
           dict(url=URL, referrer=URL, page=dict(type="integer", minimum=1)), ["url"]),
]


def official(url):
    host = urlsplit(safe(url)).hostname
    if host != "scu.edu.cn" and not host.endswith(".scu.edu.cn"):
        raise ValueError()
    return url


def pdf_pages(result, page):
    ev = result["evidence"]
    path = ROOT / "evidence" / "raw" / ev["object"]
    if digest(path.read_bytes()) != ev["sha256"]:
        raise ValueError()
    text = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                          capture_output=True, timeout=15, check=True).stdout.decode()
    pages = text.rstrip("\f").split("\f")
    if not text.strip():
        return dict(state="ocr-required")
    result["pages"] = len(pages)
    result["extractor"] = "pdftotext -layout"
    excerpts = {}
    for no, content in enumerate(pages, 1):
        if page and page != no:
            continue
        lines = [" ".join(x.split()) for x in content.splitlines() if x.strip()]
        if not page:
            keep = "四川大学|单位[:：]|2026|附属|医院|预算范围|编制范围|口径|收入合计|支出合计|总计|合计|总预算|财政拨款|结转|结余|万元|收入预算|支出预算|预算表"
            lines = [x for x in lines if re.search(keep, x.replace(" ", ""))]
        if lines:
            excerpts[str(no)] = clean("\n".join(lines))[:4500 if page else 1400]
    result["physical_pages"] = excerpts
    return result


def execute(name, args):
    if name == "search":
        value = args["query"]
        if "四川大学" not in value or args["site"] not in SITES:
            return {"state": "only-sichuan-university"}
        options = dict(site=args["site"], language="zh-CN", domain=args.get("domain"))
        if options["domain"] and options["domain"] not in DOMAINS:
            raise ValueError()
    elif name in ("fetch", "download"):
        value = official(args["url"])
        options = dict(language="zh-CN")
        if name == "download" and args.get("referrer"):
            options["referrer"] = official(args["referrer"])
    else:
        raise ValueError()
    result = read_task(DB, "227", name, value, options, "scu-20261226",
                       transport=lambda _, spec: remote_web.execute(spec))
    if name == "download" and result["state"] == "ok":
        result = pdf_pages(result, args.get("page"))
    elif name == "search":
        result.pop("text", None)
        result["results"] = [{"title": hit["title"], "url": hit["url"][:400]}
                             for hit in result.get("results", [])[:8]]
    elif name == "fetch":
        result["links"] = [link for link in result.get("links", []) if
                           re.search("预算|财务|资产|公开目录|信息公开|pdf|下载|附件", " ".join(link), re.I)]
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

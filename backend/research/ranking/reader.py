"""The ranking MCP tool can only read a single sealed packet, with no network."""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

BASE=Path(__file__).resolve().parents[4]


def dispatch(job,method,params):
    if method=="initialize":
        return dict(protocolVersion=params["protocolVersion"],capabilities={"tools":{}},
                    serverInfo={"name":"research","version":"2.0.0"})
    if method=="tools/list":
        return dict(tools=[dict(name="fetch",description="读取本校已缓存、限定范围的原文摘录。无联网。仅能读一次。",
              inputSchema=dict(type="object",properties={"qid":{"type":"string","enum":[job.name]}},
                               required=["qid"],additionalProperties=False))])
    if method!="tools/call":
        return {}
    audit=job/"audit"
    started=time.time()
    state="error"
    reason="wrong-tool-or-arguments"
    key=None
    packet=""
    if params.get("name")=="fetch" and params.get("arguments")=={"qid":job.name}:
        try:
            data=(job/"packet.json").read_bytes()
            key=hashlib.sha256(data).hexdigest()
            if (len(data)>90000 or key!=(job/"packet.sha256").read_text().strip() or
                    json.loads(data)["qid"]!=job.name):
                reason="packet-mismatch"
            else:
                (audit/"fetched").touch(exist_ok=False)
                state="ok"
                reason=None
                packet=data.decode("utf8")
        except FileExistsError:
            reason="already-read"
        except Exception as exc:
            reason=type(exc).__name__
    with (audit/"calls.jsonl").open("a") as f:
        f.write(json.dumps(dict(tool="fetch",start=started,end=time.time(),state=state,
                                reason=reason,task=key,reused=True))+"\n")
    return dict(isError=state!="ok",content=[dict(type="text",text=packet or reason)])


if __name__=="__main__":
    if not re.fullmatch(r"Q[1-9]\d{0,11}",sys.argv[1]):
        raise SystemExit("invalid entity")
    job=BASE/"jobs"/sys.argv[1]
    if job.resolve()!=job:
        raise SystemExit("invalid job path")
    for line in sys.stdin:
        req=json.loads(line)
        if "id" in req:
            result=dispatch(job,req["method"],req.get("params",{}))
            print(json.dumps(dict(jsonrpc="2.0",id=req["id"],result=result)),flush=True)

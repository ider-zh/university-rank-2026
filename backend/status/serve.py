"""Static read-only gateway with a strict public projection."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time
import hashlib

ALLOWED = {
    "news":"start last total added updated", "photos":"start last total added updated",
    "translation":"last total today backlog", "slots":"active",
    "discovery":"tasks backlog ok anomalies heartbeat last",
    "catalog":"schools facts last",
    "model":"start last tasks ok total d0 "+" ".join(f"h{i}" for i in range(24)),
    **{k:"running" for k in ["collector","translator","api"]},
}
AGENTS = {k for k,v in json.loads(Path(__file__).with_name("modules.json").read_bytes()).items()
          if v["mode"]=="events"}
ALLOWED.update({k:"start last tasks ok tokens added updated heartbeat active backlog" for k in AGENTS})
DAILY = {"news","photos","translation","model"} | AGENTS


def valid(x):
    return type(x) is int and 0<=x<2**53


def project(key, item, now):
    if not isinstance(item,dict):
        return {"state":"missing"}
    if item.get("state")=="pending":
        return {"state":"pending"}
    at = item.get("at")
    if not valid(at) or at > now+5:
        return {"state":"missing"}
    if now-at > (720 if key=="catalog" else 120) or (
            key in DAILY and (at+28800)//86400 != (now+28800)//86400):
        return {"state":"stale","at":at}
    row = {k:item[k] for k in ALLOWED[key].split() if valid(item.get(k))}
    if not row:
        return {"state":"missing"}
    state = "ok"
    if key in AGENTS or key=="discovery":
        if "heartbeat" not in row or now-row["heartbeat"]>120:
            state = "stale" if "heartbeat" in row else "partial"
            row.pop("active",None)
            row.pop("backlog",None)
    if row.get("running")==0:
        state="down"
    return dict(state=state,at=at,**row)


WORKFLOWS = ("ranking","profile","website","translation","discovery","campus")
LABEL_HASH = "bafb1721fefa9d35ffa739a9ad79d80f41d8aff52d917136203da02898ad8e93"


def schools(path):
    try:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() == LABEL_HASH:
            return json.loads(raw)
    except OSError:
        pass
    return {}


def public_task(item, labels):
    result = {k:item[k] for k in ("at","photos","seq","retries","retryAt") if valid(item.get(k))}
    for k, options in {"result":("done","failed","blocked","running","queued"),
                       "kind":("title","summary"),"target":("zh","en","ja")}.items():
        if item.get(k) in options:
            result[k] = item[k]
    key = item.get("school")
    if isinstance(key,str) and key in labels:
        zh,en = labels[key]
        result["school"] = dict(zh=zh or en,en=en)
    return result


def workflow(item, now, labels):
    if not isinstance(item,dict) or not valid(item.get("at")):
        return {"state":"missing"}
    if not -5 <= now-item["at"] <= 120 or item["at"]//3600 != now//3600:
        return {"state":"stale"}
    if item.get("state") not in ("running","queued","idle","backoff","attention","complete","stopped","unconnected"):
        return {"state":"missing"}
    out = {"state":item["state"],"at":item["at"],"tokens":None}
    if item["state"]=="unconnected":
        return out
    for k in ("active","total","completed","failed","backlog","enqueued","sources","photos","progressAt","dailyFailed","calls","retries"):
        if valid(item.get(k)):
            out[k]=item[k]
    for k in ("hours","tokenHours"):
        bins=item.get(k)
        if isinstance(bins,list) and len(bins)==24 and all(map(valid,bins)):
            out[k]=bins
    if "tokenHours" in out:
        out["tokens"]=sum(out["tokenHours"])
    for k in ("recent","current","queued"):
        rows=item.get(k,[])
        if isinstance(rows,list):
            out[k]=[public_task(x,labels) for x in rows[:3] if isinstance(x,dict)]
    return out


def response(path,now):
    try:
        raw=json.loads(path.read_bytes())
        if not isinstance(raw,dict):
            raise ValueError()
    except Exception:
        raw={}
    labels = schools(path.with_name("workflow-labels.json"))
    flows = raw.get("workflows")
    if not isinstance(flows,dict):
        flows={}
    return {"v":1,"time":now,"workflowVersion":1,
            "window":{"start":now//3600*3600-23*3600,"secondsPerBin":3600,
                      "order":"oldest_first","lastBin":"partial","timestamps":"unix_seconds",
                      "hours":"finished_jobs","tokens":"recorded_input_plus_output_in_window",
                      "missingUsage":None,"modelHours":"h0_current_h1_previous"},
            "scope":{"ranking":"global_trial_pilot","profile":"fixed12","website":"not_connected",
                     "translation":"titles_and_summaries_queue_titles_only",
                     "discovery":"ranked_catalog_queue_due_now",
                     "campus":"fill10_candidates_current_inferred_from_batch"},
            "workflows":{k:workflow(flows.get(k),now,labels) for k in WORKFLOWS},
            "data":{k:project(k,raw.get(k),now) for k in ALLOWED}}


class ReadOnly(BaseHTTPRequestHandler):
    server_version="UniRank"
    sys_version=""
    snapshot=Path("/snapshot/snapshot.json")

    def log_message(self,*args):
        pass

    def send_error(self,code,*args):
        self.reply(405 if code==501 else code,{})

    def reply(self,code,obj):
        body=json.dumps(obj,separators=(",",":")).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("X-Robots-Tag","noindex, nofollow")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","private, no-store")
        self.send_header("Access-Control-Allow-Origin","https://www.unirank.net")
        self.send_header("Allow","GET, HEAD")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if self.path != "/api/v1/operations":
            return self.reply(404,{})
        self.reply(200,response(self.snapshot,int(time.time())))

    do_HEAD=do_GET


if __name__=="__main__":
    ThreadingHTTPServer(("",8080),ReadOnly).serve_forever()

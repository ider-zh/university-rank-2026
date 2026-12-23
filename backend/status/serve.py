"""Static read-only gateway with a strict public projection."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time
import hashlib
import re
import unicodedata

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


def news_schools(path, expected):
    if not isinstance(expected,str) or not re.fullmatch("[0-9a-f]{64}",expected):
        return {}
    try:
        raw = path.read_bytes()
        if len(raw)>65536 or hashlib.sha256(raw).hexdigest()!=expected:
            return {}
        names = json.loads(raw)
        if isinstance(names,dict) and len(names)<=32:
            return {q:v for q,v in names.items() if re.fullmatch(r"Q[1-9][0-9]*",q)}
    except (OSError,ValueError):
        pass
    return {}


def school_name(text):
    if not isinstance(text,str) or not 1<=len(text)<=240:
        return None
    normalized = unicodedata.normalize("NFKC",text)
    if (any(unicodedata.category(c).startswith("C") for c in normalized)
            or re.search(r"Q[0-9]+|[<>@{}\\]|://|www\.|\b(?:token|secret|password|bearer|api_key)\b",normalized,re.I)
            or not any(c.isalpha() for c in normalized)):
        return None
    return text.strip()


def public_task(item, labels):
    result = {k:item[k] for k in ("at","photos","seq","retries","retryAt") if valid(item.get(k))}
    for k, options in {"result":("done","failed","blocked","running","queued","quarantined","deferred","interrupted"),
                       "kind":("title","summary"),"target":("zh","en","ja")}.items():
        if item.get(k) in options:
            result[k] = item[k]
    key = item.get("school")
    names = labels.get(key) if isinstance(key,str) else None
    if isinstance(names,list) and len(names)==2:
        zh,en = map(school_name,names)
        if en or zh:
            result["school"] = dict(zh=zh or en,en=en or zh)
    return result


def workflow(item, now, labels):
    if not isinstance(item,dict) or not valid(item.get("at")):
        return {"state":"missing"}
    if not -5 <= now-item["at"] <= 120 or item["at"]//3600 != now//3600:
        return {"state":"stale"}
    if "coverageAt" in item and (not valid(item["coverageAt"]) or not -5<=now-item["coverageAt"]<=120):
        return {"state":"stopped" if item.get("state")=="stopped" else "stale"}
    if item.get("state") not in ("running","queued","idle","backoff","attention","complete","stopped","unconnected"):
        return {"state":"missing"}
    out = {"state":item["state"],"at":item["at"],"tokens":None}
    if item["state"]=="unconnected":
        return out
    for k in ("active","total","completed","failed","backlog","enqueued","sources","photos","withPhotos","published","publishedSchools","publishPending","publishAt","publishErrors","reviewTotal","dailySelected","dailyPartial","progressAt","dailyFailed","calls","meteredCalls","coverageAt","retries"):
        if valid(item.get(k)):
            out[k]=item[k]
    for k in ("hours","tokenHours"):
        bins=item.get(k)
        if isinstance(bins,list) and len(bins)==24 and all(valid(v) or (k=="tokenHours" and v is None) for v in bins):
            out[k]=bins
    if "tokenHours" in out:
        known = [n for n in out["tokenHours"] if n is not None]
        if known and valid(sum(known)):
            out["tokens"] = sum(known)
    for k in ("recent","current","queued"):
        rows=item.get(k,[])
        if isinstance(rows,list):
            if k=="current" and "coverageAt" in out and any(isinstance(x,dict) and "until" in x for x in rows):
                # The snapshot can outlive a lease. Never expose its private deadline.
                rows = [x for x in rows if isinstance(x,dict) and valid(x.get("until")) and x["until"]>now*1000]
                out["active"] = len(rows)
                if not rows and out["state"]=="running":
                    out["state"] = "queued" if out.get("backlog") else "backoff" if out.get("retries") else "idle"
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
    local = news_schools(path.with_name("news-labels.json"),raw.get("newsLabelsHash"))
    news_labels = labels | local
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
            "workflows":{k:workflow(flows.get(k),now,news_labels if k in ("discovery","translation") else labels)
                         for k in WORKFLOWS},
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

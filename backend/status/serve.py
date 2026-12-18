"""Static read-only gateway with a strict public projection."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time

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


def response(path,now):
    try:
        raw=json.loads(path.read_bytes())
        if not isinstance(raw,dict):
            raise ValueError()
    except Exception:
        raw={}
    return {"v":1,"time":now,"data":{k:project(k,raw.get(k),now) for k in ALLOWED}}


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

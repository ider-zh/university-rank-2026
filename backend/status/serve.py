"""Static read-only gateway with a strict public projection."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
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
    if key == "alumni-storage" and state == "ok" and not row.get("active"):
        state = "down"
    return dict(state=state,at=at,**row)


WORKFLOWS = ("ranking","research","refresh","profile","website","translation","discovery","campus")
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


def collection_label_file(path, expected):
    if not isinstance(expected,str) or not re.fullmatch("[0-9a-f]{64}",expected):
        return {}
    try:
        raw = path.read_bytes()
        if len(raw)>262144 or hashlib.sha256(raw).hexdigest()!=expected:
            return {}
        names = json.loads(raw)
        if not isinstance(names,dict) or len(names)>500:
            return {}
        result = {}
        for qid, values in names.items():
            if not re.fullmatch(r"Q[1-9][0-9]*",qid) or not isinstance(values,list):
                continue
            clean = [school_name(v) if isinstance(v,str) else None for v in values[:3]]
            while len(clean) < 3:
                clean.append(None)
            if any(clean):
                result[qid] = clean
        return result
    except (OSError,ValueError):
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


COLLECTION_STATES = {"missing","stale","running","waiting","backoff","budget","stopped","idle"}
COLLECTION_REASONS = {"ok","empty","rate-limit","denied","network","invalid","unresolved","metadata","other"}
COLLECTION_SCALARS = (
    "lastAt","nextAt","backoffUntil","lastHttp","nextRunAt","totalSchools",
    "cycleCovered","cycleRemaining","cycle",
    "dailyLimit","httpUsed","httpLimit",
    "gapSeconds","queue","pendingTotal",
)
COLLECTION_METRICS = (
    "requests","covered","withResults","success","failed","raw","parsed","matched",
    "pending","published","duplicates","quarantine",
)
COLLECTION_COMPARE = (
    "runs","failed","entries","eligible","shared","onlyPython","onlyNode",
    "opaque","schoolLinks","sharedPending",
)


def metric_or_none(value):
    return value is None or valid(value)


def collection_name(qid, labels):
    names = labels.get(qid) if isinstance(qid, str) else None
    if not isinstance(names, list):
        return None
    result = []
    for value in names[:3]:
        clean = school_name(value)
        result.append(clean)
    while len(result) < 3:
        result.append(None)
    fallback = result[1] or result[0] or result[2]
    return [name or fallback for name in result] if fallback else None


def collection_metrics(row):
    if not isinstance(row, dict):
        return None
    out = {}
    for key in COLLECTION_METRICS:
        value = row.get(key)
        out[key] = value if valid(value) else None
    return out if out else None


def collection_schools(rows, labels):
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows[:200]:
        if not isinstance(row, dict):
            continue
        item = {"name": collection_name(row.get("qid"), labels)}
        for key in ("requests","parsed","pending","duplicates","quarantine","lastAt","http"):
            value = row.get(key)
            item[key] = value if valid(value) else None
        reason = row.get("reason")
        item["reason"] = reason if isinstance(reason,str) and reason in COLLECTION_REASONS else "other"
        out.append(item)
    return out


def collection_anomalies(rows, labels):
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        item = {"name": collection_name(row.get("qid"), labels)}
        for key in ("at","http"):
            item[key] = row[key] if valid(row.get(key)) else None
        reason = row.get("reason")
        item["reason"] = reason if isinstance(reason,str) and reason in COLLECTION_REASONS else "other"
        out.append(item)
    return out


def collection_history(rows):
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows[-90:]:
        if not isinstance(row, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("day"))):
            continue
        metrics = collection_metrics(row)
        if metrics:
            out.append({"day": row["day"], **metrics})
    return out


def public_collection(item, now, labels):
    if not isinstance(item, dict) or not valid(item.get("at")) or item["at"] > now + 5:
        return {"state": "missing"}
    day = item.get("day")
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return {"state": "missing"}
    if (now - item["at"] > 120 or (item["at"] + 28800) // 86400 != (now + 28800) // 86400
            or day != time.strftime("%Y-%m-%d",time.gmtime(now+28800))):
        return {"state": "stale"}
    state = item.get("state")
    if not isinstance(state,str) or state not in COLLECTION_STATES or state in ("missing", "stale"):
        return {"state": "missing"}
    out = {"state": state, "at": item["at"], "day": day}
    for key in COLLECTION_SCALARS:
        value = item.get(key)
        if metric_or_none(value):
            out[key] = value
    today = collection_metrics(item.get("today"))
    if today:
        out["today"] = {"day":day,**today}
    out["schools"] = collection_schools(item.get("schools"), labels)
    out["anomalies"] = collection_anomalies(item.get("anomalies"), labels)
    history = collection_history(item.get("history"))
    # Older snapshots may have restored unverified publication counts from cache.
    version = item.get("publicationVersion")
    if type(version) is not int or version != 1:
        for row in history:
            row["published"] = None
        if today:
            out["today"]["published"] = None
    out["history"] = history
    compare = item.get("compare")
    if isinstance(compare, dict):
        projected = {}
        for key in COLLECTION_COMPARE:
            if valid(compare.get(key)):
                projected[key] = compare[key]
        if projected:
            out["compare"] = projected
    return out


def public_collections(raw, now, labels):
    if not isinstance(raw, dict):
        raw = {}
    return {
        key: public_collection(raw.get(key), now, labels)
        for key in ("googleNews", "gdelt")
    }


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


def ranked(item,now,labels):
    if not isinstance(item,dict):
        return {"state":"missing"}
    # Keep the prior snapshot readable during a bounded switch or rollback.
    if item.get("cohort") == "university_seeds":
        sizes = tuple(item.get(k) for k in ("total","mainPool","medicalPool"))
        fields = [item.get(k) for k in ("completed","active","backlog","structured","withValues","empty","held","noPage","failed")]
        if (not all(valid(v) for v in sizes+tuple(fields)) or sizes not in ((39117, 37509, 1608), (39118, 37510, 1608))
            or sum(fields[:3]) != sizes[0] or sum(fields[3:]) != fields[0]):
            return {"state":"missing"}
    elif item.get("total")!=41486:
        return {"state":"missing"}
    names=item.get("rankingNames",{})
    if not isinstance(names,dict) or len(names)>9:names={}
    out=workflow(item,now,names | labels)
    if out.get("total")==item["total"]:
        for k in "mainPool medicalPool medicalCompleted noSite structured withValues empty held noPage reused newOutputs allCalls allMeteredCalls allTokens".split():
            if valid(item.get(k)):out[k]=item[k]
    return out


def cohort_response(item, now):
    if not isinstance(item, dict) or item.get("state") != "complete":
        return {"state": "missing"}
    keys = ("at","universe","seeds","excluded","held","withSite","published","refresh")
    if not all(type(item.get(k)) is int and 0 <= item[k] < 2**53 for k in keys):
        return {"state": "missing"}
    if not -5 <= now - item["at"] <= 120:
        return {"state": "stale"}
    if (item["universe"] != item["seeds"] + item["excluded"] + item["held"]
            or not 0 < item["seeds"] or not 0 < item["published"]
            or item["withSite"] > item["seeds"] or item["refresh"] > min(item["seeds"], item["published"])):
        return {"state": "missing"}
    return dict(state="ok", **{k:item[k] for k in keys})


RANKING_FIELD_KEYS = frozenset("""schools metrics total completed submitted noData failed waiting blocked pending active unresolved completeSchools partialSchools unresolvedSchools pendingSchools schoolNotFound metricNotFound periodNotFound scopeNotFound candidates held leads approved revoked inReview events recovered searchIssues readIssues parseIssues runtimeIssues gatewayIssues requests verified tokens modelSchools directInputs webSteps progressAt baselineRetained baselineMissing scoreRows scoreChanges rankChanges""".split())


def ranking_response(item, now):
    """Exclude arbitrary ledger data, including names, IDs, URLs and exception strings."""
    invalid={"state":"missing"}
    if not isinstance(item,dict) or set(item)!=RANKING_FIELD_KEYS|{"hours","requestHours","tokenHours"}:
        return invalid
    def natural(n):
        return type(n) is int and 0<=n<2**53
    if not all(natural(item[k]) for k in RANKING_FIELD_KEYS):
        return invalid
    r={k:item[k] for k in sorted(RANKING_FIELD_KEYS)}
    def total(*keys):
        return sum(r[key] for key in keys)
    if (r["schools"]!=20 or r["active"] or r["pending"] or r["unresolved"] or r["metrics"]!=20 or r["total"]!=400 or
        r["completed"]!=total("submitted","noData") or r["progressAt"]>now+5 or not r["progressAt"] or
        r["total"]!=total("completed","failed","waiting","blocked","pending","active","unresolved") or
        r["schools"]!=total("completeSchools","partialSchools","pendingSchools","unresolvedSchools") or
        r["noData"]!=total("schoolNotFound","metricNotFound","periodNotFound","scopeNotFound") or
        r["submitted"]!=total("candidates","inReview") or r["held"]<r["submitted"] or
        r["approved"]+r["revoked"]>r["held"] or r["directInputs"]>r["submitted"] or
        r["events"]!=total("recovered","searchIssues","readIssues","parseIssues","runtimeIssues","gatewayIssues") or
        (not r["modelSchools"] and (r["requests"] or r["tokens"])) or r["verified"]!=r["requests"] or r["requests"]>5*r["modelSchools"] or
        not r["modelSchools"]<=min(r["schools"],r["requests"]) or
        not r["completeSchools"]*20+r["partialSchools"]<=r["completed"]<=r["completeSchools"]*20+r["partialSchools"]*19 or
        total("baselineRetained","baselineMissing")!=r["schools"]*3 or
        max(r["scoreChanges"],r["rankChanges"])>r["scoreRows"] or r["scoreRows"]>r["schools"]):
        return invalid
    for name,cap in (("hours","completed"),("requestHours","requests"),("tokenHours","tokens")):
        seq=item.get(name)
        if type(seq) is not list or len(seq)!=24 or not all(natural(x) for x in seq) or sum(seq)>item[cap]:
            return invalid
        r[name]=list(seq)
    if any(v and not n for v,n in zip(r["tokenHours"],r["requestHours"])):
        return invalid
    return dict(r,state="attention" if total("waiting","blocked","failed","unresolved") else "idle")


def ledger_response(key, item, now, labels, project_flow):
    if not isinstance(item, dict) or key not in ("research","refresh"):
        return {"state":"missing"}
    if item.get("state") == "missing":
        # A failed budget archive read must not hide a verified supplement.
        if (key=="research" and type(item.get("at")) is int and -5 <= now-item["at"] <= 120
                and now//3600 == item["at"]//3600 and "rankingResearch" in item):
            rank=ranking_response(item["rankingResearch"],now)
            if rank["state"]!="missing":
                return dict(state="missing",at=item["at"],rankingResearch=rank)
        return {"state":"missing"}
    valid = lambda n: type(n) is int and 0 <= n < 2**53
    common = ("at","active","backlog","completed","total","failed","succeeded","unstarted")
    if key == "research":
        extra = ("schools","firstYear","lastYear","candidates","review","unresolved","unreviewed","eligibility")
    else:
        extra = ("approved","reused","dead","lastScanAt")
    if not all(valid(item.get(k)) for k in common + extra):
        return {"state":"missing"}
    if not -5 <= now-item["at"] <= 120 or now//3600 != item["at"]//3600:
        return {"state":"stale"}
    if item["total"] < 1:
        return {"state":"missing"}
    if key == "research":
        if (not 0 < item["schools"] <= item["total"] or
                not 1900 <= item["firstYear"] <= item["lastYear"] <= 2100 or
                item["completed"] != item["succeeded"] + item["failed"] or
                item["completed"] != item["candidates"] + item["review"] + item["unreviewed"]):
            return {"state":"missing"}
    elif (item["completed"] != item["succeeded"] + item["failed"] + item["reused"]
          or item["total"] > item["approved"] or item["dead"] > item["failed"]
          or item["lastScanAt"] > now+5):
        return {"state":"missing"}
    if item["total"] != (item["completed"] + item["active"] + item["backlog"] +
                          item["unstarted"] + (item["unresolved"] if key=="research" else 0)):
        return {"state":"missing"}
    for group in ("recent", "current", "queued"):
        rows = item.get(group, [])
        if not isinstance(rows,list) or len(rows)>3 or not all(isinstance(r,dict) for r in rows):
            return {"state":"missing"}
    # Do not show a lease as running after the sampler's observation expires.
    if item["active"] and (not valid(item.get("activeUntil")) or item["activeUntil"]<=now):
        return {"state":"stale"}
    allowed = set(common + extra) | {"state","hours","tokenHours","recent","current","queued",
                                   "calls","meteredCalls","progressAt"}
    if key == "research":
        names = item.get("researchNames")
        if isinstance(names, dict) and len(names)<=9:
            labels = names | labels
    public = project_flow({k:item[k] for k in allowed if k in item},now,labels)
    if public.get("state") in ("stale","missing","unconnected") or "total" not in public:
        return {"state": "stale" if public.get("state")=="stale" else "missing"}
    public.update({k:item[k] for k in extra + ("succeeded","unstarted")})
    if key == "research":
        for group in ("recent","current","queued"):
            for src, dst in zip(item.get(group, []), public.get(group, [])):
                year = src.get("year")
                if valid(year) and item["firstYear"] <= year <= item["lastYear"]:
                    dst["year"] = year
        total, known = item.get("allCalls"), item.get("allMeteredCalls")
        if valid(total) and valid(known) and known <= total:
            public.update(allCalls=total,allMeteredCalls=known)
            if known == total and valid(item.get("allTokens")):
                public["allTokens"] = item["allTokens"]
        if "rankingResearch" in item:
            public["rankingResearch"] = ranking_response(item["rankingResearch"],now)
    return public


def details_response(key, item, now, labels, project_flow):
    public = project_flow(item, now, labels)
    if not isinstance(item, dict) or "total" not in public:
        return public
    extra = {"profile":("exported","blocked","executionFailed"),
             "campus":("noCandidate","succeeded","confirmedOffset","activeBatchPending")}
    keys = extra.get(key, ())
    if not keys or not all(type(item.get(k)) is int and 0<=item[k]<=public["total"] for k in keys):
        return public
    if key=="profile" and (item["blocked"]+item["executionFailed"] != public.get("failed")
                            or sum(item[k] for k in keys)!=public.get("completed")):
        return public
    if key=="campus" and (item["noCandidate"]+item["succeeded"]+public.get("failed",0)
                           != public.get("completed")):
        return public
    public.update({k:item[k] for k in keys})
    return public


def alumni_response(item, now, *, offline=False):
    if not isinstance(item, dict) or item.get("state") == "unconnected":
        return {"state":"unconnected"}
    scan = item.get("stage") in ("scan","match","rank")
    required = ("start", "at", "heartbeat", "total")
    if not scan:
        required += ("completed", "published", "empty", "deferred", "failed", "full", "partial", "people")
    if (item.get("state") not in ("running", "waiting", "done", "failed")
            or item.get("stage") not in ("scan","match","rank","review","vision","translate",
                                         "fetch","compose","upload","publish","withdraw")
            or not all(valid(item.get(k)) for k in required)
            or not 0 < item["start"] <= item["heartbeat"] <= item["at"] <= now+5
            or not item["total"] or offline and not scan):
        return {"state":"missing"}
    if scan:
        if any(not valid(item.get(k,0)) or item.get(k,0)>item["total"] for k in ("official","pools")):
            return {"state":"missing"}
    elif (item["completed"] > item["total"]
            or item["completed"] != sum(item[k] for k in ("published","empty","deferred","failed"))
            or item["published"] != item["full"] + item["partial"]
            or not item["partial"] <= item["people"]-16*item["full"] <= 15*item["partial"]):
        return {"state":"missing"}
    keys = ("official shards shardsTotal relations matched single bilingual unranked pools candidates unique"
            if scan else "lastDone lastPublish claimed checked reused pending retry personPassed personPending "
            "photoPassed photoPending textPassed textPending requests receipts tokens costMicros budgetMicros "
            "tokens24h quota24h backoff sprites verified withdrawn rebuild")
    public = {k:item[k] for k in (*required, "active", "backlog", *keys.split()) if valid(item.get(k))}
    if scan and "pools" in public:
        public["completed"] = public["pools"]
    if not scan and "offline" in item:
        public["offline"] = alumni_response(item["offline"], now, offline=True)
    public.update(state=item["state"], stage=item["stage"])
    if item.get("reason") in ("budget","receipt","input","rate","network","review","storage","validation"):
        public["reason"] = item["reason"]
    if isinstance(item.get("version"), str) and re.fullmatch("[a-f0-9]{8}", item["version"]):
        public["version"] = item["version"]
    if public["state"] == "running" and now-public["heartbeat"] > 120:
        public["state"] = "interrupted"
        public.pop("active", None)
        public.pop("backlog", None)
    return public


def response(path,now):
    try:
        raw=json.loads(path.read_bytes())
        if not isinstance(raw,dict):
            raise ValueError()
    except Exception:
        raw={}
    labels = schools(path.with_name("workflow-labels.json"))
    local = news_schools(path.with_name("news-labels.json"),raw.get("newsLabelsHash"))
    collection_labels = collection_label_file(
        path.with_name("collection-labels.json"),raw.get("collectionLabelsHash"))
    news_labels = labels | local
    flows = raw.get("workflows")
    if not isinstance(flows,dict):
        flows={}
    alumni = alumni_response(flows.get("alumni"), now)
    data = {k:project(k,raw.get(k),now) for k in ALLOWED}
    if "alumni" in data and "heartbeat" in alumni:
        daily = data["alumni"]
        daily.pop("active", None)
        daily.pop("backlog", None)
        daily.update({k:alumni[k] for k in ("active","backlog","heartbeat") if k in alumni})
        daily["state"] = {"interrupted":"stale","failed":"down"}.get(alumni["state"], "ok")
    return {"v":1,"time":now,"workflowVersion":1,
            "window":{"start":now//3600*3600-23*3600,"secondsPerBin":3600,
                      "order":"oldest_first","lastBin":"partial","timestamps":"unix_seconds",
                      "hours":"finished_jobs","tokens":"recorded_input_plus_output_in_window",
                      "missingUsage":None,"modelHours":"h0_current_h1_previous"},
            "scope":{"alumni":"frozen_school_roster",
                     "ranking":"university_seeds" if isinstance(flows.get("ranking"),dict) and flows["ranking"].get("cohort")=="university_seeds" else "global_20261207_r1_main_and_medical","research":"university_seeds","refresh":"approved_seed_intersection","profile":"ranked_university_union","website":"not_connected",
                     "translation":"ranked_university_union",
                     "discovery":"ranked_university_union",
                     "campus":"ranked_university_union" if isinstance(flows.get("campus"),dict) and flows["campus"].get("cohort")=="ranked_university_union" else "fill10_candidates_current_inferred_from_batch"},
            "cohorts":cohort_response(flows.get("cohorts"),now),
            "workflows":{k:ranked(flows.get(k),now,labels) if k=="ranking" else
                         ledger_response(k,flows.get(k),now,labels,workflow) if k in ("research","refresh") else
                         details_response(k,flows.get(k),now,news_labels if k in ("discovery","translation") else labels,workflow)
                         for k in WORKFLOWS} | {"alumni":alumni},
            "collections":public_collections(raw.get("collections"),now,news_labels | collection_labels),
            "data":data}


class ReadOnly(BaseHTTPRequestHandler):
    server_version="UniRank"
    sys_version=""
    snapshot=Path(os.environ.get("STATUS_SNAPSHOT", "/snapshot/snapshot.json"))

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
        try:
            data = response(self.snapshot, int(time.time()))
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return self.reply(503, {})
        self.reply(200, data)

    do_HEAD=do_GET


if __name__=="__main__":
    address = os.environ.get("STATUS_HOST", "127.0.0.1"), int(os.environ.get("STATUS_PORT", "8080"))
    ThreadingHTTPServer(address, ReadOnly).serve_forever()

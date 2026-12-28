"""Bounded public source discovery. Each request has a durable receipt, including misses."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import traceback
from urllib.parse import urlsplit, urlunsplit

from .. import remote_web
from ..web import read_task, safe
from ..store import Store, atomic, encode, digest
from ..roster_client import decode, require
from ..tools import Fault
from .selection import pin

SEARCH = {
    "zh": ("在校生 本科生 硕士研究生 留学生 专任教师 学校简介", "预算 收入 捐赠基金 财务报告"),
    "fr": ("effectifs étudiants enseignants chiffres clés", "budget ressources rapport financier"),
    "id": ("jumlah mahasiswa dosen profil", "anggaran laporan keuangan"),
    "ko": ("학생 수 학부 대학원 교원 현황", "대학 예산 결산 재정"),
    "ar": ("إحصائيات عدد الطلبة وأعضاء هيئة التدريس", "الميزانية التقرير المالي"),
    "ro": ("număr studenți profesori", "buget raport financiar"),
    "en": ("enrolment students undergraduates faculty facts figures", "annual financial report endowment revenue"),
}
RELEVANCE = re.compile(
    r"fact.?sheet|quick.?facts|at.a.glance|key.?figures|enrol[lm]|statistics|institutional.research|"
    r"annual.report|budget|[Ff]inancial.(statement|report)|numbers|student.population|record.book|"
    r"chiffres|statistiqu|effectifs|rapport.annuel|profil|jumlah|学校概况|學校概況|校情|数据|數據|"
    r"预决算|預算|决算|财务|財務|學校簡介|学校简介|現況|统计|統計|公示|재정|현황|إحصائيات",re.I)
ABOUT = re.compile(r"\babout\b|overview|profile|discover|introduction|présentation|l'université|关于|關於|简介|簡介|概况|대학소개|نبذة",re.I)
EXCLUDE = re.compile(r"alumn|alumun|校友|خريج|동문|anciens.élèves|donate|/login|sign.?in|/contact|facebook|/privacy|jobs|apply.now",re.I)
HARD = {"challenge","captcha","consent","rate-limit","auth-required","forbidden","proxy-auth","restricted","prior-restriction",
        "private-denied","url-denied","http-401","http-403","http-407","http-429","http-451"}
TEMP = {"timeout","connect-timeout","network-unreachable","connect-failed","proxy-unreachable",
        "process-timeout","transfer-timeout","readiness-timeout","proxy-unavailable","dns-error","http-500","http-502","http-503","http-504","transport-timeout"}
GROUPS = ("people","finance")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")


def cause(exc):
    # Keep exception types, code locations and line numbers, never the exception message.
    return dict(error=type(exc).__name__,frames=[dict(file=Path(t.filename).name,line=t.lineno,fn=t.name)
            for t in traceback.extract_tb(exc.__traceback__)[-6:]])


def scrub_url(url):
    v=urlsplit(url)
    return urlunsplit((v.scheme,v.hostname or "",v.path,"",""))


def restrict(state):
    return state in HARD or bool(re.search(r"(?:^|[-_])(401|403|407|429|451)$",state))


def error_stage(action,reason):
    if reason in {"empty","unparsed","pdf-parse","ocr-required","invalid-response","not-pdf"}:
        return "parse"
    if reason in {"dependency-unavailable","invalid-mode","invalid-wait","invalid-language","unknown-engine"}:
        return "harness"
    return action if action in {"search","download"} else "fetch"


def classify(reason):
    if restrict(reason):
        return "blocked"
    if reason in TEMP or re.search(r"(?:^|[-_])5\d\d$",reason):
        return "retry"
    return "failed"


@contextmanager
def exclusive(root):
    import fcntl
    with (root/"stage.lock").open("a") as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def save_json(file, doc):
    file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    atomic(file,(encode(doc)+"\n").encode("utf-8"))


def host(url):
    h=urlsplit(url).hostname or ""
    return h[4:] if h.startswith("www.") else h


def official(row,url):
    domain=host(url)
    return any(domain==host(v) or domain.endswith("."+host(v)) for v in row["websites"])


def query(row,group):
    lang=row["language"]
    name=row["title"]
    if lang=="zh":
        name=next((n for n in row["aliases"] if re.search(r"[\u4e00-\u9fff]",n)),name)
    if lang in ("ko","ar","fr","id","ro"):
        name=next((n for n in row["aliases"] if re.search({"ko":r"[가-힣]","ar":r"[\u0600-\u06ff]",
             "fr":r"Universit|Faculté","id":r"Universitas|Sekolah","ro":r"Școala"}[lang],n)),name)
    return (name+" "+SEARCH.get(lang,SEARCH["en"])[GROUPS.index(group)])[:255]


def website_plan(row):
    for url in row["websites"][:1]:
        yield "home","both","fetch",url,dict(language=row["language"], mode="http")
    engine="baidu" if row["language"]=="zh" else "bing"
    for group in GROUPS:
        yield "search-"+group,group,"search",query(row,group),dict(language=row["language"],site=engine)


def link_plan(row,receipts,limit=4):
    chosen={}
    seen={a for a in row["websites"]}
    for p in receipts:
        data=p.get("record",{})
        if data.get("state")!="ok":
            continue
        seen.add(data.get("url"))
        for label,url in (data.get("links",[])+[[x["title"],x["url"]] for x in data.get("results",[])]):
            if url in seen or not official(row,url) or EXCLUDE.search(label+" "+url):
                continue
            try:
                safe(url)
            except Fault:
                continue
            if any(v in url for v in ("?","@","#")) or len(url)>300:
                continue
            score=4 if RELEVANCE.search(label+" "+url) else 2 if ABOUT.search(label+" "+url) else 0
            if p["action"]=="search":score+=1
            if score:
                chosen[url]=max(score,chosen.get(url,0))
    for ix,url in enumerate(sorted((v for v in chosen if v not in seen),key=lambda v:(-chosen[v],len(v),v))[:limit]):
        tool="download" if url.lower().endswith(".pdf") else "fetch"
        options={"language":row["language"]}
        if tool=="fetch":options["mode"]="http"
        yield f"detail-{ix+1}","both",tool,url,options


def pdf_text(root,db,result):
    ev=result["evidence"]
    result["url"]=safe(ev["url"])
    require(re.fullmatch("[0-9a-f]{64}",ev["object"]),"document key")
    obj=db.root/"raw"/ev["object"]
    require(digest(obj.read_bytes())==ev["sha256"],"different document")
    try:
        res=subprocess.run(["pdftotext","-layout","-f","1","-l","60",str(obj),"-"],
                           capture_output=True,timeout=32,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"})
    except (OSError,subprocess.TimeoutExpired):
        res=None
    if res is None or res.returncode or len(res.stdout)>4_000_000:
        return dict(result,state="error",reason="pdf-parse")
    if not res.stdout.strip():
        return dict(result,state="error",reason="ocr-required")
    ev["text_sha256"]=db.raw(res.stdout)
    ev["pageLimit"]=60
    return result


def acquire(root, plan, db, row, route, transport=remote_web.execute):
    label,group,action,value,opts=route
    key=digest([plan["selectionSha256"],row["qid"],label,group,action,value,opts])
    path=root/"web"/row["qid"]/(label+".json")
    if path.exists():
        prev=decode(path.read_bytes())
        require(prev["stepId"]==key,"immutable route changed")
        return prev
    engine=opts.get("site")
    origin=engine or host(value)
    stop=root/"restrictions"/(digest(origin)+".json")
    report=dict(stepId=key,selectionSha256=plan["selectionSha256"],qid=row["qid"],group=group,label=label,
                action=action,source=origin,reference=value if engine else scrub_url(value),
                started=now(),inputDigest=digest([value,opts]),attempt=1)
    start=time.monotonic()
    def read(_,spec):
        res=transport(spec)
        report["attempts"]=res.get("attempts",[])
        if "data" in res:
            import base64
            raw=base64.b64decode(res["data"],validate=True)
            report["responseDigest"]=hashlib.sha256(raw).hexdigest()
        return res
    try:
        if stop.exists():
            rec={"state":"error","reason":"prior-restriction"}
            report["attempt"]=0
        else:
            rec=read_task(db,"227",action,value,opts,plan["selectionSha256"],transport=read)
            if action=="download" and rec["state"]=="ok":
                rec=pdf_text(root,db,rec)
            if rec["state"]=="ok" and action!="search":
                if not official(row,rec["url"]) and host(rec["url"])!=host(value):
                    rec=dict(rec,state="error",reason="identity-redirect")
                elif not rec["evidence"].get("text_sha256"):
                    rec=dict(rec,state="error",reason="empty")
            if restrict(rec.get("reason","")):
                save_json(stop,dict(stepId=key,state=rec["reason"]))
    except Exception as exc:
        report.update(cause(exc))
        reason=str(exc) if isinstance(exc,Fault) and re.fullmatch(r"[a-z0-9-]{1,48}",str(exc)) else "exception"
        rec={"state":"error","reason":reason}
    if rec["state"]=="error":
        stage="harness" if report.get("error") else error_stage(action,rec["reason"])
        report.update(stage=stage,code=stage+"."+rec["reason"],resolution=classify(rec["reason"]))
    else:
        report.update(stage=action,resolution=rec["state"])
    report.update(record=rec,ended=now(),elapsedMs=int((time.monotonic()-start)*1000))
    save_json(path,report)
    return report


def fetch_all(root, *, phases=("initial","follow"), progress=None):
    with exclusive(root):
        cohort=pin(root,verify=True)
        db=Store(root/"web-ledger",{})
        try:
            for row in cohort["schools"]:
                base=list(website_plan(row))
                receipts=[]
                for route in base:
                    p=root/"web"/row["qid"]/(route[0]+".json")
                    if "initial" in phases:
                        receipts.append(acquire(root,cohort,db,row,route))
                    elif p.exists():
                        receipts.append(decode(p.read_bytes()))
                if "follow" in phases:
                    require(len(receipts)==len(base),"incomplete discovery")
                    for route in list(link_plan(row,receipts)):
                        receipts.append(acquire(root,cohort,db,row,route))
                if progress:
                    progress(row,receipts)
        finally:
            db.db.close()

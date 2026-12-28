"""Make a private deterministic settlement input without cookies, credentials, raw pages or model reasoning."""
from collections import Counter
import re
from urllib.parse import urlsplit
from .evidence import plans,DEFS,METRICS,clean_text,RULES,TARGET
from .selection import pin
from .sources import LOOKUPS,validate_sources
from .acquire import scrub_url
from .inference import stored,settlement,selected
from ..store import digest
from ..roster_client import decode,require

# Extra spellings refer only to the entity or department of that QID.
MARKERS={
 "Q7313291":["Renmin Business School","RMBS","School of Business, Renmin University of China","中国人民大学商学院"],
 "Q3064322":["Faculté des Sciences","Aix-Marseille Université","Faculté des sciences"],
 "Q30294244":["University of Mascara","Mascara-Algeria"],
 "Q109912391":["STEI Hamfara"],
 "Q1869074":["LSBF"],
 "Q1541161":["嶺南大學","岭南大学"],
 "Q3551737":["USTM"],
 "Q12523446":["UNRIKA"],
 "Q139255162":["Școala de Ofițeri de Cavalerie"],
}


def compact(s):
    return re.sub(r"[\W_]+","",clean_text(s).casefold())


def mentions(row,text):
    body=compact(text)
    return any(len(a)>=3 and a in body for a in
               map(compact,[*row["aliases"],*MARKERS.get(row["qid"],[])]))


def project_step(row,p):
    rec=p["record"]
    ev=rec.get("evidence",{})
    search=p["action"]=="search"
    results=rec.get("results",[])
    matches=sum(mentions(row,v["title"]+" "+v.get("snippet","")) for v in results)
    step={k:p.get(k) for k in ("stepId","group","label","action","source","inputDigest","attempt",
          "stage","code","resolution","recovery","recoveredAt","started","ended","elapsedMs",
          "responseDigest","error","frames")}
    if step["code"]=="harness.harness-exception":step["code"]="harness.exception"
    step.update(recordId=rec.get("task"),status=ev.get("status"),bytes=ev.get("bytes"),
               resultCount=len(results) if search else None,matched=matches if search else None,
               engine=ev.get("engine"),language=ev.get("language"),textDigest=ev.get("text_sha256"),
               reference=p["inputDigest"] if search else scrub_url(p["reference"]),
               attempts=[{k:t.get(k) for k in ("route","ms","state","status")} for t in p.get("attempts",[])])
    if search and p["resolution"]=="ok":
        require(len(results)>0,"unproved search success")
    return step


def bound(root,row,doc,steps):
    identities=[]
    for d in doc["documents"]:
        ref=d["textRef"]
        require(re.fullmatch("[0-9a-f]{64}",ref),"bad text pointer")
        data=(root/"web-ledger"/"raw"/ref).read_bytes()
        require(digest(data)==ref,"object changed")
        raw=data.decode("utf8")
        # A controlled input website, or an independent authority mentioning the same entity.
        p=next(x for x in steps if x["stepId"]==d["step"])
        require(d["sha256"]==p["responseDigest"] and p["resolution"]=="ok","source digest")
        title_match=mentions(row,raw)
        if title_match:
            identities.append(d["id"])
        for clip in doc["packet"]["blocks"]:
            if clip["document"]!=d["id"]:continue
            body=clean_text(raw.split("\f")[clip["page"]-1])
            off=clip["offset"]
            s=body[off:off+len(clip["text"])]
            require(len(s)==len(clip["text"]) and all(a==b or b==" " for a,b in zip(s,clip["text"])),
                    "packet differs from source")
    return sorted(identities)


def freeze(root,*,partial=False):
    batch=pin(root)
    source=validate_sources(batch,LOOKUPS)
    require(source==decode((root/"source-plan.json").read_bytes()),"lookup snapshot changed")
    records=[]
    seen=set()
    for row,link in zip(batch["schools"],source["entities"]):
        qid=row["qid"]
        sealed,_,spec=selected(root,qid)
        receipts=plans(root,batch,row,link)
        steps=[project_step(row,p) for p in receipts]
        identities=bound(root,row,sealed,steps)
        rec=stored(root,qid)
        proof=None
        if rec:
            require(rec["key"]==digest(spec) and rec["spec"]==spec,"session binding")
            ex=rec["execution"]
            if ex.get("requests"):
                proof=settlement(root,qid,rec)
                if proof:
                    require(not seen.intersection(proof),"duplicate charge")
                    seen.update(proof)
            if ex["state"]=="completed":
                require(ex["skill"] and ex["trace"]["loaded_before_read"] and
                       ex["calls"][0]["task"]==digest(sealed["packet"]),"incomplete trace")
        elif not partial:require(False,"unexecuted school")
        records.append(dict(row=row,identified=identities,evidence=sealed,steps=steps,
                            session=rec,meter=proof))
    return dict(version="research.ranking.receipts/2",rules=RULES,selection=batch,source=digest(source),
                dictionary=digest(METRICS),records=records)

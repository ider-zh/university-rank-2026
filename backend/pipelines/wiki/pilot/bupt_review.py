"""Internal evidence supplement. Read a sealed page on stdin, never mutate the pilot."""
import hashlib
import json
import sys
from pathlib import Path
from backend.pipelines.wiki.pilot.audit import require
from backend.pipelines.wiki.live_tags import load_snapshot, structured, summarize
from backend.pipelines.wiki.tags import decide, load_dictionary, aggregate

Q = "Q4881210"
L = "project_211"
QUOTE = "1998年，北京邮电大学成为全国首批重点建设的61所“[[211工程]]”院校之一。"
SHA = "71f79e84ac7186fb8eba11c2f8163b09afb6681ee7fdc31399a5f34acfa824e5"


def verify(page):
    text = page["wikitext"]
    require((page["qid"], page["page_id"], page["language"], page["title"], page["revision_id"])
            == (Q, 67514, "zh", "北京邮电大学", 94519939), "wrong revision")
    require(hashlib.sha256(text.encode()).hexdigest() == page["body_sha256"] == SHA, "hash")
    require(text[4932:].splitlines()[0] == "* " + QUOTE, "wrong statement")
    return dict(subject=Q, language="zh", page_id=67514, revision_id=94519939,
                title=page["title"], offset=4934, quote=QUOTE, sha256=SHA,
                uri="https://zh.wikipedia.org/w/index.php?oldid=94519939", status="positive")


def audit(page):
    evidence = verify(page)
    root = Path("reports/pilot-31-december")
    cases = json.loads((root/"tag-report.json").read_bytes())["cases"]
    before = aggregate(cases)
    require(before == [json.loads(x) for x in (root/"tag-records.jsonl").read_bytes().splitlines()], "input drift")
    snapshot = load_snapshot("pilot/snapshot-20261207.json")
    spec = next(x for x in load_dictionary("fixtures/tags/label-dictionary.json")["labels"] if x["id"] == L)
    for i, c in enumerate(cases):
        if (c["qid"], c["label"]) != (Q, L):
            continue
        wd = structured(snapshot, Q, spec)
        require(wd == c["wikidata"] and wd["asserted"] and wd["snapshot_verified"], "claim")
        wiki = dict(c["wikipedia"])
        require(wiki["checked_revisions"]["zh"] == evidence["revision_id"], "revision")
        wiki["evidence"] = wiki["evidence"] + [evidence]
        wiki["status"] = summarize(wiki["evidence"], Q, L)
        cases[i] = decide(c, spec, wd, wiki)
    after = aggregate(cases)
    changed = [(a,b) for a,b in zip(before,after) if a != b]
    require(len(before) == len(after) == 93 and len(changed) == 1, "scope")
    a,b = changed[0]
    require(a["evidence_state"] == "single_source" and b["evidence_state"] == "dual_source"
            and a["decision"] == b["decision"] == "supported" and b["label"] == L and b["qid"] == Q, "drift")
    require(all(not x["period_verified"] for x in cases), "unverified dates")
    return dict(publication_allowed=False, origin="manual_sealed_revision_review",
                original=a["evidence_state"], unchanged=92, candidate=b)


if __name__ == "__main__":
    print(json.dumps(audit(json.load(sys.stdin.buffer)), ensure_ascii=False, indent=2))

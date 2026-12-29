"""Offline December projection replay. Run from the wiki package with python -B -m backend.pipelines.wiki.pilot.december."""
from collections import Counter
import json
from backend.pipelines.wiki.validate import REPORTS, ROOT
from pathlib import Path
from backend.pipelines.wiki.pilot.audit import read, require, text_receipt
from backend.pipelines.wiki.live_tags import classify, load_snapshot, structured, summarize
from backend.pipelines.wiki.tags import decide, load_dictionary, save_report


def replay(out):
    snapshot = load_snapshot(ROOT / "pilot/snapshot-20261207.json")
    old = json.loads(read(REPORTS/"pilot-31-review/tag-report.json"))
    dictionary = load_dictionary(ROOT / "fixtures/tags/label-dictionary.json")
    labels = {s["id"]: s for s in dictionary["labels"]}
    cases = []
    for case in old["cases"]:
        q, label = case["qid"], case["label"]
        wd = structured(snapshot, q, labels[label])
        before = case["wikidata"]
        require(wd["snapshot_verified"] and wd["claims"] == before["claims"]
                and wd["asserted"] == before["asserted"], "claim drift: " + q)
        wiki = case["wikipedia"]
        for ev in wiki["evidence"]:
            require(ev["subject"] == q and snapshot["entities"][q]["sitelinks"].get(
                ev["language"]+"wiki") == ev["title"], "wrong subject: " + q)
            if ev["status"] == "positive" and ev["language"] == "zh":
                require(classify(dict(text=ev["quote"], language="zh", subject=ev["title"],
                                      label=label), "positive") == "positive", "subject drift: " + q)
        require(summarize(wiki["evidence"], q, label) == wiki["status"], "wiki drift")
        result = decide(case, labels[label], wd, wiki)
        require(result == dict(case, wikidata=wd) and not result["period_verified"], "decision drift")
        cases.append(result)
    require(len(cases) == len({(c["qid"], c["label"]) for c in cases}) == 93, "scope")
    calls = {}
    for call in json.loads(read(REPORTS/"pilot-31/bindings.json"))["calls"]:
        require(call["qid"] in snapshot["entities"], "out of scope call")
        receipt = {k: call[k] for k in ("call_id", "kind", "qid", "answer_sha256", "retrieval")}
        receipt.update(text_receipt(call))
        require(calls.setdefault(call["call_id"], receipt) == receipt, "call drift")
    require(len(calls) == 42, "call count")
    report = save_report(dictionary, cases, out, snapshot)
    receipts = list(calls.values())
    counts = {kind: dict(Counter(r["retrieval"] for r in receipts if r["kind"] == kind))
              for kind in ("facts", "tags")}
    (out/"text-receipts.json").write_text(json.dumps(dict(counts=counts, calls=receipts),
        indent=2, sort_keys=True)+"\n", encoding="utf8")
    print(report["real"], counts)


if __name__ == "__main__":
    replay((REPORTS/"pilot-31-december"))

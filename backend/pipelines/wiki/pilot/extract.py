"""Serial per-school extraction into the private, revision-bound cache."""
import hashlib
import json
from pathlib import Path
import time

from backend.pipelines.wiki.adapters import Replay220Adapter
from backend.pipelines.wiki.live_tags import wikipedia, load_snapshot
from backend.pipelines.wiki.model import extract_facts
from backend.pipelines.wiki.pipeline import now_iso, write_json
from backend.pipelines.wiki.tags import load_dictionary

CACHE = Path("run/cache")
PROPS = "32fdbeb18ce045667d36f6f8924111cc06419d4f165ffc5992c2a1d661882fc4"


def pages_for(item, cache=CACHE):
    qid = item["qid"]
    props = json.loads(Path("pilot/pageprops.json").read_text())
    if hashlib.sha256(json.dumps(props, sort_keys=True).encode()).hexdigest() != PROPS:
        raise ValueError("unverified page_props")
    replay = Replay220Adapter(cache)
    wd = replay.get_wikidata(qid)
    links = load_snapshot("pilot/snapshot.json")["entities"][qid]["sitelinks"]
    pages = []
    for lang in sorted(item["revisions"]):
        title = wd["sitelinks"][lang+"wiki"]["title"]
        page = replay.get_wikipedia(lang, title)
        if (page.qid != qid or wd["id"] != qid or title != links[lang+"wiki"]
                or page.revision_id != item["revisions"][lang]
                or props[lang]["pages"].get(qid) != [page.page_id]):
            raise ValueError("page subject not verified")
        pages.append(dict(vars(page), evidence_id="cache-only"))
    return pages


def extract():
    labels = load_dictionary("fixtures/tags/label-dictionary.json")["labels"]
    for school in json.loads(Path("pilot/roster.json").read_text(encoding="utf-8")):
        qid = school["qid"]
        items = json.loads(Path("input.json").read_text())["items"]
        item = next((i for i in items if i["qid"] == qid), None)
        if not item:
            continue
        try:
            pages = pages_for(item)
        except (ValueError, KeyError, OSError) as exc:
            write_json(Path("isolated") / (qid+".json"), {"qid": qid, "error": type(exc).__name__})
            continue
        for kind in ("facts", "tags"):
            path = Path("tasks") / (qid+"-"+kind+".json")
            if path.exists() and json.loads(path.read_text())["status"] == "completed":
                continue
            event = dict(qid=qid, kind=kind, started=now_iso(), status="running", error=None)
            write_json(path, event)
            start = time.monotonic()
            try:
                if kind == "facts":
                    result = extract_facts(qid, pages, CACHE, False)["facts"]
                    count = len(result)
                else:
                    results = wikipedia(qid, pages, labels, CACHE, False)
                    count = sum(len(r) for r in results.values())
                event.update(status="completed", count=count)
            except Exception as exc:
                event.update(status="failed", error=type(exc).__name__)
            event.update(ended=now_iso(), duration_ms=round(1000*(time.monotonic()-start)))
            with Path("attempts.jsonl").open("a") as f:
                print(json.dumps(event), file=f)
            write_json(path, event)
            print(qid, kind, event["status"], event["error"], flush=True)


if __name__ == "__main__":
    extract()

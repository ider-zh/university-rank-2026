"""Serial 227 discovery and revision pinning. Reuse complete pages from previous runs."""
import json
import os
from pathlib import Path
from backend.pipelines.wiki.adapters import CachedWikipediaAdapter, Http220Adapter, RateLimiter, Replay220Adapter, RateLimited
from backend.pipelines.wiki.live_tags import load_snapshot
from backend.pipelines.wiki.pipeline import write_json, now_iso, VERSION

CACHE = Path("run/cache")


def fetch():
    snapshot = load_snapshot("pilot/snapshot.json")
    roster = json.loads(Path("pilot/roster.json").read_text(encoding="utf-8"))
    gate = Http220Adapter(limiter=RateLimiter(1.25, 1))
    adapter = CachedWikipediaAdapter(gate, CACHE)
    replay = Replay220Adapter(CACHE)
    dest = Path("input.json")
    batch = dict(contract_version=VERSION, run_id=os.getenv("WIKI_BATCH_ID", "run-227-item95-20261218"), created_at=now_iso(),
                 primary_language_policy=dict(version="pilot-v1", evidence_priority=["operator_override"]), items=[])
    if dest.exists():
        prior = json.loads(dest.read_text())
        if prior["run_id"] != batch["run_id"]:
            raise ValueError("use a fresh private directory per batch")
        batch["created_at"] = prior["created_at"]
    report = Path("fetch.jsonl")
    for school in roster:
        qid = school["qid"]
        lang = "zh" if school["country"] == "CN" else "en"
        start = now_iso()
        offset = len(gate.requests)
        error = None
        try:
            mapping = CACHE / "wikidata" / (qid + ".json")
            wd = (gate.bind(qid, replay.get_wikidata(qid)) if mapping.exists() else adapter.get_wikidata(qid))
            code = snapshot["entities"][qid]["sitelinks"]
            if code["enwiki"] != school["title"]:
                raise ValueError("item 95 mismatch")
            write_json(mapping, wd)
            revisions = {}
            for language in dict.fromkeys(["en", lang]):
                title = wd["sitelinks"][language+"wiki"]["title"]
                if code[language+"wiki"] != title:
                    raise ValueError("snapshot / current sitelink mismatch")
                index = CACHE / "wikipedia/_index.json"
                revision = json.loads(index.read_text()).get(language+"\0"+title) if index.exists() else None
                gate.pages[language, title] = (qid, revision)
                page = adapter.get_wikipedia(language, title)
                if page.qid != qid or page.body.lstrip().lower().startswith(("#redirect", "#重定向", "#重新導向")):
                    raise ValueError("subject mismatch or redirect")
                revisions[language] = page.revision_id
            batch["items"].append(dict(qid=qid, expected_name=school["title"], forced_primary_language=lang,
                                       reason="Item 95 / control language by country, verified sitelinks",
                                       revisions=revisions))
            print(qid, revisions, flush=True)
        except RateLimited:
            error = "rate_limited"
            raise
        except Exception as exc:
            error = type(exc).__name__
            print(qid, error, str(exc)[:120], flush=True)
        finally:
            write_json(dest, batch)
            with report.open("a") as f:
                print(json.dumps(dict(qid=qid, started=start, ended=now_iso(), error=error,
                                      requests=gate.requests[offset:])), file=f)
    if len(batch["items"]) != len(roster):
        raise SystemExit("incomplete batch")


if __name__ == "__main__":
    fetch()

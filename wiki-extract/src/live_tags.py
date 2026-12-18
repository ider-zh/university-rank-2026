"""Two-channel acceptance, isolated from the supplied example evidence."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from .adapters import AdapterError, Http220Adapter, Replay220Adapter, INJECTION_RE
from .model import select
from .tags import BRANCH_RE, COMPARISON_RE, NEG_RE, decide, load_dictionary, load_examples, save_report
from .validate import read_jsonl, validate_output

PILOT_PROJECTION = "7ced853f7cfd347563734f12cf857c614a7720deaf1fa412d7814fa46b956266"
PROJECTION = "e559a5f322bb6f85c6f34b458ec159b31ac6f0420cc17d1957ac230cc2749261"


def load_snapshot(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    digest = hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()
    if not obj.get("scan_complete") or obj.get("publication_allowed") is not False or digest not in {PROJECTION, PILOT_PROJECTION}:
        raise AdapterError("unverified or incomplete Wikidata projection")
    return obj


def structured(snapshot, qid, spec):
    entity = snapshot["entities"].get(qid, {})
    prop, target = spec["wikidata"]["property"], spec["wikidata"]["object"]
    claims = [c for c in entity.get("claims", []) if c["property"] == prop and c["object"] == target
              and c["claim_id"].startswith(qid + "$") and c["rank"] in ("normal", "preferred")
              and c["qualifiers"] == {}]
    return dict(asserted=bool(claims), claims=claims, lastrevid=entity.get("lastrevid"),
                checked_statements=entity.get("checked_statements"), snapshot_verified=bool(entity),
                snapshot_version=snapshot["snapshot_id"], property=prop, object=target,
                target_lastrevid=snapshot["entities"].get(target, {}).get("lastrevid"))


def pages_for(root, qid):
    cache = Replay220Adapter(root / "cache")
    entity = cache.get_wikidata(qid)
    if entity.get("source") != Http220Adapter.version or entity["id"] != qid:
        raise AdapterError("not a live sitelink mapping")
    selection = json.loads((root / "selection" / (qid + ".json")).read_text(encoding="utf-8"))
    records = read_jsonl(root / "records.jsonl")
    evidence = {r["id"]: r for r in records if r["kind"] == "Evidence"}
    titles = {r["language"]: evidence[r["evidence_ids"][0]] for r in records
              if r["kind"] == "Name" and r["entity_id"] == "uni." + qid}
    result = []
    for lang in dict.fromkeys(["en", selection["primary_language"]]):
        title = entity["sitelinks"][lang + "wiki"]["title"]
        page = cache.get_wikipedia(lang, title)
        if (page.qid, page.language, page.title) != (qid, lang, title):
            raise AdapterError("cache subject mismatch")
        ref = titles[lang]
        if (ref["revision_id"], ref["page_id"], ref["sha256"]) != (page.revision_id, page.page_id, page.body_sha256):
            raise AdapterError("tag source differs from validated evidence")
        result.append(vars(page))
    return result


def candidates(pages, labels):
    rows = []
    for page in pages:
        for line in page["body"].splitlines():
            if line.startswith(("|", "*", "{{", "[[Category:", "<", "==")):
                continue
            for sentence in re.split(r"(?<=[。！？])|(?<=\.)\s+", line):
                text = sentence.split("<ref")[0].strip()
                if not 20 <= len(text) <= 600 or INJECTION_RE.search(text):
                    continue
                for spec in labels:
                    aliases = spec["aliases"].get(page["language"], [])
                    if any(alias.lower() in text.lower() for alias in aliases):
                        rows.append(dict(row=len(rows), label=spec["id"], language=page["language"],
                                         subject=page["title"], text=text))
    return rows[:32]


def classify(row, verdict):
    text = row["text"]
    if COMPARISON_RE.search(text) or BRANCH_RE.search(text):
        return "mention"
    if NEG_RE.search(text) or re.search(r"\b(?:not|never|no longer)\b|未获|未獲", text, re.I):
        return "negative" if verdict == "negative" else "mention"
    if verdict == "negative":
        return "mention"  # no explicit denial in the source
    if verdict != "positive":
        return verdict
    if row["label"] == "ivy_league":
        direct = re.search(r"\bis (?:an? )?.{0,42}Ivy League.{0,36}university|member of the .{0,8}Ivy League", text, re.I)
        subject = row["subject"] in text[:100]
    else:
        direct = re.search(r"\b(?:is|was) (?:a )?part of|入选|入選|重[点點]建[设設]大[学學]", text, re.I)
        subject = (row["subject"].translate(str.maketrans("华学", "華學")) in text[:100] or row["subject"] in text[:100] or text.startswith("The university ")
                   or (text.startswith("與") and "並稱" in text))
    if not direct:
        return "mention"
    return "positive" if subject else "ambiguous"


def wikipedia(qid, pages, labels, cache, offline):
    rows = candidates(pages, labels)
    found = defaultdict(list)
    if rows:
        choices = select("tags",
                         'Return {"tags":[{"row":0,"verdict":"positive"}]}. For each row classify only '
                         'its specified label for the article subject. positive = explicit Ivy membership '
                         'or Project 985 / Project 211 participation, including past participation. '
                         'The university refers to the article subject. Use negative for explicit denial, '
                         'mention for comparison, other school, campus, or incidental mention, ambiguous '
                         'for uncertain subject. Include each row once.',
                         qid, pages, rows, cache, offline)
        verdicts = {c["row"]: c.get("verdict") for c in choices}
        for row in rows:
            page = next(p for p in pages if p["language"] == row["language"])
            verdict = verdicts.get(row["row"], "unknown")
            if verdict not in {"positive", "negative", "mention", "ambiguous", "unknown"}:
                raise AdapterError("invalid label decision")
            quote = row["text"]
            offset = page["body"].index(quote)
            status = classify(row, verdict)
            if status == "positive" and (quote.startswith("與") or quote.startswith("The university ")):
                paragraph = page["body"][:offset].rsplit("\n\n", 1)[-1]
                if page["title"] not in paragraph and page["title"] not in page["body"][max(0, offset-1500):offset]:
                    status = "ambiguous"
            found[row["label"]].append(dict(subject=qid, title=page["title"], language=page["language"],
                                            page_id=page["page_id"], revision_id=page["revision_id"],
                                            sha256=page["body_sha256"], uri=page["source_url"],
                                            quote=quote, offset=offset, status=status))
    return found


def summarize(rows):
    states = {r["status"] for r in rows}
    if "ambiguous" in states or {"positive", "negative"} <= states:
        return "conflict"
    return next((s for s in ("positive", "negative") if s in states), "unknown")


def evaluate_live(args):
    snapshot = load_snapshot(args.snapshot)
    root = Path(args.live_run)
    if not validate_output(root)["ok"]:
        raise AdapterError("invalid Wikipedia source run")
    dictionary = load_dictionary(args.dictionary)
    # Use case identifiers and test expectations only. No imported assertions.
    examples = {(e["qid"], e["label"]): e for e in load_examples(args.examples) if not e["fixture"]}
    results = []
    for path in sorted((root / "selection").glob("*.json")):
        qid = path.stem
        pages = pages_for(root, qid)
        entity = snapshot["entities"].get(qid)
        if entity and entity["sitelinks"]["enwiki"] != pages[0]["title"]:
            raise AdapterError("snapshot subject mismatch")
        found = wikipedia(qid, pages, dictionary["labels"], root / "cache", args.offline)
        for spec in dictionary["labels"]:
            label = spec["id"]
            sample = examples.get((qid, label), {})
            case = dict(qid=qid, label=label, case_id=sample.get("case_id", f"extra-{qid}-{label}"),
                        expected=sample.get("expected", "unscored"), scenario=sample.get("scenario", "additional"),
                        fixture=False, evidence_origin="snapshot_and_wikipedia_run")
            rows = found[label]
            wiki = dict(status=summarize(rows), evidence=rows,
                        checked_revisions={p["language"]: p["revision_id"] for p in pages})
            results.append(decide(case, spec, structured(snapshot, qid, spec), wiki))
    return save_report(dictionary, results, Path(args.out), snapshot)

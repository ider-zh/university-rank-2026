"""Produce small, shareable roster projections. Do not include page text or API payloads."""
import csv
import gzip
import io
import re
from collections import Counter

from .build import pack
from .roster_client import decode, digest, membership, require, verified

REASONS = {
    "published":"综合榜在列，符合采集初筛",
    "published-not-in-seeds":"综合榜在列，增量仅留历史",
    "additional-candidate":"仅学科入选，通过两项检查",
    "outside-universe":"仅学科入选，本轮全集未召回",
    "lifecycle-block":"仅学科入选，生命周期排除或暂缓",
    "not-in-quality-catalog":"仅学科入选，不在旧质量目录",
}


def clean(value):
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()
    if text.startswith(("=", "-", "@", "+", "＝", "－", "＠", "＋")):
        return "'" + text
    return text


def csv_bytes(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(fields)
    for row in rows:
        require(len(row) == len(fields), "CSV column count")
        writer.writerow([clean(v) for v in row])
    return stream.getvalue().encode("utf-8-sig")


def projections(bundle, as_of, comparison, names):
    """The first three files are operative. Never merge an offline preview into them."""
    _, doc, period = bundle
    stamps = [s for s in doc["university_seeds"] if s <= as_of]
    require(stamps and doc["university_seeds"][max(stamps)] == period, "wrong effective date")
    labels = decode(verified(bundle, "labels.json"))
    plan = decode(verified(bundle, "lifecycle.json"))
    active = [decode(s) for s in gzip.decompress(verified(bundle, period["file"])).splitlines()]
    allowed = {x["qid"] for x in active}
    require(len(allowed) == len(active) == period["count"] and
            membership(allowed) == period["qidDigest"], "seed projection")
    rules, upcoming = {}, {}
    for q, stamp, state, reason in sorted(plan["rows"]):
        if stamp <= as_of:
            rules[q] = (state, reason)
        else:
            upcoming.setdefault(q, (stamp, state))
    universe, states = [], Counter()
    for line in gzip.decompress(verified(bundle, "university_universe.jsonl.gz")).splitlines():
        row = decode(line)
        q = row["qid"]
        state, reason = rules.get(q, ("allow",""))
        nxt = upcoming.get(q, ("",""))
        require((state not in ("exclude","review")) == (q in allowed), "dated rule mismatch")
        states[state] += 1
        universe.append([q, labels[q], row["country"], row["pool"], int(bool(row["links"])), state, reason, *nxt])
    require(len(universe) == len(labels) == doc["university_universe"]["count"] and
            membership(x[0] for x in universe) == doc["university_universe"]["qidDigest"], "universe projection")
    require(states["exclude"] == period["excluded"] and states["review"] == period["held"], "blocked breakdown")
    pubs = decode(verified(bundle,"ranked_university_union.json"))
    boards = {x["id"]:x["title"] for x in pubs["subjects"]}
    published = [v["qid"] for v in pubs["universities"]]
    require(membership(published) == doc["ranked_university_union"]["qidDigest"],"publication digest")
    refresh = decode(verified(bundle,period["refreshFile"]))
    require(refresh == [q for q in published if q in allowed], "legacy selection")
    meta = comparison["audit"]
    require(meta["mode"] == "offline-only" and meta["publishedDigest"] == membership(published) and
            meta["seedDigest"] == membership(allowed) and meta["subjects"] == {v:k for k,v in boards.items()},
            "preview version mismatch")
    combined = comparison["rows"]
    stats = meta["cutoffs"]["2000"]
    ids = {r["qid"] for r in combined}
    require(ids <= set(names) and len(ids) == len(combined) == stats["completeUnion"] and
            membership(ids) == stats["qidDigest"], "preview membership")
    header = ["qid","name_en","name_zh","in_university_seeds","overall_rank",*boards.values()]
    def board_row(row):
        q = row["qid"]
        positions = {b["board"]:b["rank"] for b in row["boards"]}
        require(len(positions)==len(row["boards"]) and set(positions)<=(set(boards)|{"overall"}), "board keys")
        return [q,*names[q],int(q in allowed),positions.get("overall"),*[positions.get(k) for k in boards]]
    def outcome(row):
        q = row["qid"]
        state, reason = rules.get(q,("allow","") if q in labels else ("not_in_universe",""))
        require(row["inSeeds"] == (q in allowed), "inconsistent subject membership")
        return [*board_row(row),int(row["inQuality"]),state,reason,row["reason"],REASONS[row["reason"]]]
    base_columns = ["qid","title","country","pool","has_wikipedia"]
    results = {
        "active/university_universe.csv": csv_bytes(base_columns+["action","reason","next_date","next_action"],universe),
        "active/university_seeds.csv": csv_bytes(base_columns,(
            [r["qid"],r["title"],r["country"],r["pool"],int(r["hasWikipedia"])] for r in active)),
        "active/ranked_university_union.csv": csv_bytes(header,map(board_row,pubs["universities"])),
        "active/ranked_university_union.json": verified(bundle,"ranked_university_union.json"),
        "active/wiki_refresh.csv": csv_bytes(["qid"],([q] for q in refresh)),
        "audit/independent_subjects.csv": csv_bytes(
            header+["in_quality_catalog","action","lifecycle_reason","decision","说明"], map(outcome,combined)),
        "audit/scenarios.json": pack(meta)+b"\n",
    }
    candidate_ids = [r["qid"] for r in combined if r["reason"] == "additional-candidate"]
    require(membership(candidate_ids)==stats["additionalDigest"], "subject-only selection")
    results["audit/additional_candidates.csv"] = csv_bytes(
        header, (board_row(r) for r in combined if r["reason"] == "additional-candidate"))
    results["audit/refresh_exceptions.csv"] = csv_bytes(
        ["qid","name_en","name_zh","overall_rank","action","reason"],
        ([r["qid"],*names[r["qid"]],r["boards"][0]["rank"],
          *rules.get(r["qid"], ("not_in_universe",""))] for r in pubs["universities"]
         if r["qid"] not in allowed))
    return results


def index_files(files):
    return {key: {"sha256": digest(val), "bytes": len(val)} for key, val in sorted(files.items())}

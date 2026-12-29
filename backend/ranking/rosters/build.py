"""Build an immutable release from the pinned inputs, without starting any agent."""
import argparse
import csv
import io
import gzip
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path

from .roster_client import QID, decode, digest, membership, require

SNAPSHOT = "global-20261207-r1"
CATALOG = "catalog-20260913T072051Z"
PINS = {
    "source": "eb2f6f3d5ccf9cecd9782e7bb43ee560ad0675db3ebae9c93673e6a19bf84a1d",
    "input": "eaf268ca01235c7d566e60ce98aa422c69a5896588dfdf362bfef5212329a728",
    "plan": "72fb48037ad1a2bb30614ad9c16b74f77533f54eb04a0ec2a5d7b7574c8471c4",
    "labels": "35dc4f30c4265725b5377e9a9b9185989943c0d8a6c3c8b55a9ed1305e357fa4",
    "aliases": "b536137daa6b756a856586a6eafb9721cd54f0e0a8cd9e601d718b81e0f41bc2",
    "catalog": "99b5223e5400981258505afd985a5f5e0e7dc2a741b23e4e1615ac951326f145",
    "approved": "237125ea0ef61e369e474e32d58ab4edbb59c454f0898a9c6a46c14374f579b5",
    "news": "b055be972781ce13ba0e686569b28ea515577861e160add1a850eaee6ce7cb98",
}


def pack(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def read_pin(path, key):
    raw = path.read_bytes()
    require(digest(raw) == PINS[key], "changed " + key)
    return raw


def schedule(plan, ids):
    """Evaluate the existing effective-dated plan, not a second closure heuristic."""
    groups = {}
    for qid, stamp, action, reason in plan["rows"]:
        require(date.fromisoformat(stamp).isoformat() == stamp and stamp >= plan["base"], "bad effective day")
        require(qid in ids and action in ("future", "allow", "exclude", "review"), "foreign rule")
        records = groups.setdefault(stamp, {})
        require(qid not in records, "duplicate rule")
        records[qid] = action
    states = {}
    for stamp in sorted(set(groups) | {plan["base"]}):
        states.update(groups.get(stamp, {}))
        blocked = {q for q, s in states.items() if s in ("exclude", "review")}
        yield stamp, ids - blocked, Counter(states[q] for q in blocked)


def ranked_union(overall, subjects):
    """Each board has already been cut independently by its producer.

    In particular, never intersect a subject board with the overall board.
    Source ranks need not be dense. Equal ranks are legitimate.
    """
    indexes, boards = {}, set()
    for key, board in [("overall", overall), *subjects]:
        require(key not in boards, "duplicate board")
        boards.add(key)
        seen = set()
        for row in board:
            q, rank = row["id"], row["siteRank" if key == "overall" else "rank"]
            require(QID.fullmatch(q) and q not in seen, "duplicate or malformed board entry")
            require(type(rank) is int and rank > 0, "invalid rank")
            seen.add(q)
            indexes.setdefault(q, []).append({"board": key, "rank": rank})
    return [{"qid": q, "boards": positions} for q, positions in indexes.items()]


def board_inputs(directory, put, *, capture=None):
    manifest = decode(read_pin(directory / "manifest.json", "catalog"))
    require(manifest["release"] == CATALOG and len(manifest["subjects"]) == 20, "catalog version")
    hashes = {x["path"]: x["sha256"] for x in manifest["files"]}

    def board(name):
        raw = (directory / name).read_bytes()
        require(digest(raw) == hashes[f"/data/{CATALOG}/{name}"], "changed board")
        data = decode(raw)
        require(data["release"] == CATALOG, "mixed releases")
        return raw, data

    raw, ranking = board("ranking.json")
    overall = ranking["universities"]
    require(len(overall) == manifest["selection"]["limit"] == 1000, "bad overall count")
    subjects, scope = [], []
    for desc in manifest["subjects"]:
        key = desc["id"]
        require(key.startswith("subject-") and key[8:].isdigit(), "invalid board id")
        _, data = board("subjects/" + key + ".json")
        rows = data["rows"]
        require(desc["name"] == data["name"] and desc["count"] == len(rows), "subject count")
        require(all(row["rank"] <= 2000 and math.isfinite(row["score"]) for row in rows), "subject range")
        if capture is not None:
            capture[key] = data
        subjects.append((key, rows))
        scope.append({"id": key, "title": desc["name"], "scope": data["scope"], "rows": len(rows)})
    union = ranked_union(overall, subjects)
    ids = {row["qid"] for row in union}
    subset = {row["id"] for _, rows in subjects for row in rows}
    put("ranked_university_union.json", pack({"release": CATALOG, "subjects": scope, "universities": union}))
    summary = dict(release=CATALOG, count=len(ids), overall=len(overall), subjects=len(subjects),
                   subjectRows=sum(len(rows) for _, rows in subjects), onAnySubject=len(subset),
                   onlySubject=len(ids) - len(overall), qidDigest=membership(ids),
                   scope="published-boards")
    return summary, ids, raw


def build(inputs: Path, target: Path):
    labels_path = inputs / "labels.json"
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    files = {}

    def put(name, data):
        path = target / name
        require(name not in files and path.resolve().is_relative_to(target.resolve()), "duplicate or foreign file")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        path.chmod(0o600)
        files[name] = digest(data)

    source = decode(read_pin(inputs / "source.json", "source"))
    raw_labels = read_pin(labels_path, "labels")
    labels = decode(raw_labels)
    raw = read_pin(inputs / "input.jsonl.gz", "input")
    rules = read_pin(inputs / "plan.json", "plan")
    plan = decode(rules)
    require(source["input"] == plan["input"] == digest(raw), "invalid lineage")
    put("university_universe.jsonl.gz", raw)
    put("lifecycle.json", rules)
    put("labels.json", raw_labels)

    aliases = {}
    lookup = inputs / "aliases.csv"
    for item in csv.DictReader(io.StringIO(read_pin(lookup, "aliases").decode("utf-8-sig"))):
        qid, name = item["qid"], item["title"].strip()
        if QID.fullmatch(qid) and name:
            aliases.setdefault(qid, set()).add(name)

    rows, pools = {}, Counter()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        for line in stream:
            item = json.loads(line)
            q, links = item["qid"], item["links"]
            require(QID.fullmatch(q) and q not in rows and item["claims"], "invalid universe")
            title = labels[q].strip() or q
            trusted = {title} | aliases.get(q, set())
            # Titles are lookup aliases only, never evidence for a new fact.
            for lang in ("en", "zh", "ja"):
                value = links.get(lang)
                if isinstance(value, str) and value.strip():
                    trusted.add(value.strip())
            rows[q] = dict(qid=q, title=title, pool=item["pool"], country=item["country"],
                           hasWikipedia=bool(links), aliases=sorted(trusted))
            pools[item["pool"]] += 1
    require(pools == {"main": source["main"], "medical": source["medical"]}, "pool mismatch")
    require(len(rows) == 41486 and set(rows) == set(labels), "incomplete labels")
    universe = dict(version=SNAPSHOT, count=len(rows), pools=dict(pools), qidDigest=membership(rows))
    board, board_ids, original = board_inputs(inputs / CATALOG, put)
    approved = read_pin(inputs / "approved.json", "approved")
    require(decode(approved) == decode(original), "unapproved change to refresh input")
    news = read_pin(inputs / "published.json", "news")
    roster = decode(news)
    ordered = [s["id"] for s in decode(approved)["universities"]]
    require(set(ordered) == board_ids, "subject-only rows require expanded profile and campus contracts")
    require(roster["qidDigest"] == board["qidDigest"] and roster["release"] == CATALOG and
            [r["id"] for r in roster["universities"]] == ordered, "news roster mismatch")
    discovery = decode((inputs / "roster.json").read_bytes())
    require(discovery["release"] == CATALOG and discovery["universities"][:len(ordered)] == roster["universities"],
            "unverified news identity")
    # Keep exact source bytes for consumers whose existing receipts cover the input digest.
    put("inputs/approved.json", approved)
    put("inputs/ranking.json", original)
    put("inputs/published.json", news)
    periods = {}
    prepared = {q: pack(rec) + b"\n" for q, rec in rows.items()}
    for stamp, ids, blocked in schedule(plan, set(rows)):
        file = "university_seeds/" + stamp + ".jsonl.gz"
        refresh_file = "wiki-refresh/" + stamp + ".json"
        active = [q for q in ordered if q in ids]
        put(file, gzip.compress(b"".join(b for q, b in prepared.items() if q in ids), mtime=0))
        put(refresh_file, pack(active))
        groups = Counter(rows[q]["pool"] for q in ids)
        periods[stamp] = dict(count=len(ids), qidDigest=membership(ids), file=file,
            excluded=blocked["exclude"], held=blocked["review"], pools=dict(groups),
            site=sum(rows[q]["hasWikipedia"] for q in ids),
            refreshCount=len(active), refreshDigest=membership(active), refreshFile=refresh_file,
            legacyAliasesRetained=len(ids & set(aliases)), legacyAliasesTotal=len(aliases))
    doc = dict(schema="unirank-rosters-v1", pins=PINS, files=files,
               approvedDigest=membership(ordered), university_universe=universe,
               university_seeds=periods, ranked_university_union=board)
    body = pack(doc) + b"\n"
    (target / "manifest.json").write_bytes(body)
    return digest(body), doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    print(build(args.inputs, args.target)[0])

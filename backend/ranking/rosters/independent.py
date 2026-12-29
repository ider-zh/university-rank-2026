"""Compare complete legacy subject rankings with a published, restricted edition.

This is an offline diagnostic. No changes to the active roster or public scores.
The source is a read-only export of dev.university_statistics_and_scores.
Each tuple in values is (subject, rank, QID, score), before filtering by the
overall list. Preserve supplied ranks, ties and every reason for inclusion.
"""
import csv
import gzip
import math
from collections import Counter
from pathlib import Path

from .build import CATALOG, board_inputs, ranked_union
from .roster_client import QID, decode, digest, membership, require, seed_catalog, verified

# Pin the additional evidence as well as the public boards already pinned
# by board_inputs. Compare the decompressed JSON to ignore gzip metadata.
QUALITY_FILE = "7669b31cef6a5430437817ee6aaac1514625cecc7117769473bfcbcf0aedbf63"
SUBJECT_ROWS = "7e6a828939b3e1243033e897b7756f0f191d77ff71bcfb0b0b6808375c31c9ae"


def select_rows(rows, ordered):
    """Project an existing offline module by QID, never by row number."""
    by_qid = {}
    for row in rows:
        q = row["qid"]
        require(QID.fullmatch(q) and q not in by_qid, "duplicate or invalid module QID")
        by_qid[q] = row
    require(set(ordered) <= by_qid.keys() and len(ordered) == len(set(ordered)), "missing module QID")
    return [by_qid[q] for q in ordered]


def offline_social(path, published):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        chosen = select_rows(csv.DictReader(stream), published)
    data = []
    for row in chosen:
        item = {"qid": row["qid"]}
        for field in ("page_ok", "corroborated", "preview", "public"):
            require(row[field].isascii() and row[field].isdigit(), "invalid social counts")
            item[field] = int(row[field])
        require(item["page_ok"] in (0, 1), "invalid website availability")
        data.append(item)
    return data


def independent(overall, boards, values, thresholds, published):
    """Validate every published row against its independent source, then cut.

    published maps (subject name, QID) to (rank, score). Verify the intersection
    exactly before any narrower sensitivity run. Never infer a rank from order.
    """
    require(set(boards) == set(thresholds) and len(set(boards.values())) == len(boards),
            "subject configuration mismatch")
    require(all(type(n) is int and 0 < n <= 2000 for n in thresholds.values()), "subject cutoff")
    school_ids = {x["id"] for x in overall}
    found, seen, groups = {}, set(), {name: [] for name in boards}
    for name, rank, q, score in values:
        key = (name, q)
        require(name in boards and key not in seen and QID.fullmatch(q), "unknown or duplicate subject row")
        require(type(rank) is int and 0 < rank <= 2000, "invalid subject rank")
        require(type(score) in (float, int) and math.isfinite(score) and 0 <= score <= 100, "invalid score")
        seen.add(key)
        if q in school_ids:
            found[key] = (rank, score)
        if rank <= thresholds[name]:
            groups[name].append({"id": q, "rank": rank})
    require(found == published, "source mismatch with restricted subject release")
    require({name for name, _ in seen} == set(boards), "missing subject source")
    for group in groups.values():
        group.sort(key=lambda t: (t["rank"], t["id"]))
    return ranked_union(overall, [(key, groups[name]) for name, key in boards.items()])


def classify(rows, current, seeds, quality, universe):
    """Summarize independently ranked candidates without treating missing as zero."""
    report, ids, extra, approved, subjects = [], set(), set(), set(), set()
    breakdown = Counter()
    for item in rows:
        q, boards = item["qid"], item["boards"]
        require(q not in ids, "duplicate union QID")
        ids.add(q)
        by_board = {r["board"]: r["rank"] for r in boards}
        require(("overall" in by_board) == (q in current), "wrong overall attribution")
        if any(b != "overall" for b in by_board):
            subjects.add(q)
        if q in current:
            reason = "published" if q in seeds else "published-not-in-seeds"
        else:
            extra.add(q)
            if q not in universe:
                reason = "outside-universe"
            elif q not in seeds:
                reason = "lifecycle-block"
            elif q not in quality:
                reason = "not-in-quality-catalog"
            else:
                reason = "additional-candidate"
                approved.add(q)
        breakdown[reason] += 1
        report.append(dict(qid=q, boards=boards, inSeeds=q in seeds, inQuality=q in quality, reason=reason))
    require(current <= ids and seeds <= universe and current <= quality, "inconsistent cohort")
    counts = dict(completeUnion=len(ids), subjectSchools=len(subjects), subjectOnly=len(extra),
                  subjectOnlyInBoth=len(approved), activeCombined=len((current & seeds) | approved),
                  byReason=dict(breakdown), qidDigest=membership(ids),
                  additionalDigest=membership(approved))
    return report, counts


def compare(bundle, directory, news_roster, source_bytes, cutoffs=(100, 500, 1000, 2000)):
    """Replay the 2025 subject source, explicitly separated from any live edition."""
    recovered = {}
    board, current, raw = board_inputs(directory, recovered.__setitem__)
    require(board == bundle[1]["ranked_university_union"] and
            recovered["ranked_university_union.json"] == verified(bundle, "ranked_university_union.json"),
            "unexpected published board")
    release = decode(recovered["ranked_university_union.json"])
    overall = decode(raw)["universities"]
    directory_bytes = Path(news_roster).read_bytes()
    require(digest(directory_bytes) == QUALITY_FILE, "quality catalog changed")
    directory_rows = decode(directory_bytes)
    require(directory_rows["release"] == CATALOG, "quality catalog version mismatch")
    institutions = directory_rows["universities"]
    quality = {i["id"] for i in institutions}
    require(len(quality) == len(institutions) == 9696 and all(QID.fullmatch(q) for q in quality),
            "quality catalog membership")
    ordered = [i["id"] for i in overall]
    require([i["id"] for i in institutions[:len(ordered)]] == ordered, "wrong overall edition")
    seeds, universe = set(seed_catalog(bundle)), set(decode(verified(bundle, "labels.json")))
    raw_source = gzip.decompress(source_bytes)
    require(digest(raw_source) == SUBJECT_ROWS, "unexpected independent source")
    source = decode(raw_source)
    require(source["versions"] == {"v20250601": 11557} and not source["flags"], "subject version or parse errors")
    require(len(source["values"]) == 39370, "truncated subject export")
    boards, published = {}, {}
    for subject in release["subjects"]:
        name, key = subject["title"], subject["id"]
        require(name not in boards and subject["scope"] == "mapped-universities-top-2000",
                "unexpected published subject")
        boards[name] = key
        path = directory / ("subjects/" + key + ".json")
        for row in decode(path.read_bytes())["rows"]:
            published[(name, row["id"])] = (row["rank"], row["score"])
    require(len(published) == board["subjectRows"], "published row mismatch")
    metadata = dict(mode="offline-only", version=source["versions"], sourceHash=digest(source_bytes),
                    sourceRows=len(source["values"]), matchedRows=len(published), rowDigest=SUBJECT_ROWS,
                    qualityDigest=membership(quality), seedDigest=membership(seeds), publishedDigest=membership(current),
                    subjects=boards, cutoffs={})
    candidates = None
    for limit in cutoffs:
        combined = independent(overall, boards, source["values"], dict.fromkeys(boards, limit), published)
        rows, summary = classify(combined, current, seeds, quality, universe)
        metadata["cutoffs"][str(limit)] = summary
        if limit == 2000:
            candidates = rows
    require(candidates is not None, "missing reference scenario")
    return {"audit": metadata, "rows": candidates}

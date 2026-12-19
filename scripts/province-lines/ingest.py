"""Build the normalised province-line index from an accepted gaokao.cn batch.

Read-only over the batch directory. Only the files listed in `accepted-2026.paths`
are consumed, and each file's SHA-256 is verified against `accepted-2026.sha256`
while it is read. Partitions whose `partition.json` is not `complete`/`empty`
are read from `repair/rows.jsonl` only when `repair/repair.json` says complete
and its unique count equals the original `num_found`; otherwise the partition is
skipped and reported, never guessed.

Output: one SQLite database plus a JSON report. No value is filled in: a missing
score stays NULL and keeps its `*_status` from the source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = OFF;

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE partition (
    dataset      TEXT NOT NULL,
    school_id    INTEGER NOT NULL,
    year         INTEGER NOT NULL,
    status       TEXT NOT NULL,
    source_file  TEXT NOT NULL,
    rows         INTEGER NOT NULL,
    unique_rows  INTEGER NOT NULL,
    sha256       TEXT,
    verified     INTEGER NOT NULL,
    PRIMARY KEY (dataset, school_id, year)
);

CREATE TABLE line (
    id                    INTEGER PRIMARY KEY,
    kind                  TEXT NOT NULL,          -- school | group | major
    major_form            TEXT,                   -- single | category | experimental | null
    dataset               TEXT NOT NULL,
    school_id             INTEGER NOT NULL,
    qid                   TEXT,
    school_title          TEXT,
    school_province       TEXT,
    campus                TEXT,
    campus_text           TEXT,
    admission_province_id INTEGER,
    admission_province    TEXT,
    year                  INTEGER NOT NULL,
    batch_id              TEXT,
    batch_name            TEXT,
    subject_category      TEXT,
    admission_type        TEXT,
    special_group         TEXT,
    group_name            TEXT,
    group_subject         TEXT,
    group_subject_codes   TEXT,
    group_first_subject_code TEXT,
    major_code            TEXT,
    major_name            TEXT,
    major_spe_id          TEXT,
    major_special_id      TEXT,
    major_subject         TEXT,
    major_subject_codes   TEXT,
    major_first_subject_code TEXT,
    level2_name           TEXT,
    level3_name           TEXT,
    line_type             TEXT,
    score_min             REAL,  score_min_status      TEXT, score_min_display      TEXT,
    rank_min              REAL,  rank_min_status       TEXT, rank_min_display       TEXT,
    plan_count            REAL,  plan_count_status     TEXT,
    score_max             REAL,  score_max_status      TEXT,
    score_average         REAL,  score_average_status  TEXT,
    score_proscore        REAL,  score_proscore_status TEXT,
    diff                  REAL,  diff_status           TEXT,
    source_record_id      TEXT,
    dedup_key             TEXT,
    match_key             TEXT,
    compare_key           TEXT,
    source_line           INTEGER
);

CREATE INDEX idx_line_scope   ON line (admission_province_id, year, kind);
CREATE INDEX idx_line_school  ON line (school_id, admission_province_id, year);
CREATE INDEX idx_line_qid     ON line (qid, admission_province_id, year);
CREATE INDEX idx_line_compare ON line (compare_key);
CREATE INDEX idx_line_major   ON line (major_name);
"""

NUMERIC_FIELDS = (
    ("score_min", "score_min_status", "score_min_display"),
    ("rank_min", "rank_min_status", "rank_min_display"),
    ("plan_count", "plan_count_status", None),
    ("score_max", "score_max_status", None),
    ("score_average", "score_average_status", None),
    ("score_proscore", "score_proscore_status", None),
    ("diff", "diff_status", None),
)

COMMON_COLUMNS = [
    "kind", "major_form", "dataset", "school_id", "qid", "school_title",
    "school_province", "campus", "campus_text", "admission_province_id",
    "admission_province", "year", "batch_id", "batch_name", "subject_category",
    "admission_type", "special_group", "group_name", "group_subject",
    "group_subject_codes", "group_first_subject_code",
    "major_code", "major_name", "major_spe_id", "major_special_id",
    "major_subject", "major_subject_codes", "major_first_subject_code",
    "level2_name", "level3_name", "line_type",
]
NUM_COLUMNS = [c for c, _, _ in NUMERIC_FIELDS]
NUM_STATUS_COLUMNS = [s for _, s, _ in NUMERIC_FIELDS if s]
TAIL_COLUMNS = ["source_record_id", "dedup_key", "match_key", "compare_key", "source_line"]
ALL_COLUMNS = COMMON_COLUMNS + [c for f in NUMERIC_FIELDS for c in f if c] + TAIL_COLUMNS

INSERT_SQL = f"INSERT INTO line ({','.join(ALL_COLUMNS)}) VALUES ({','.join('?' * len(ALL_COLUMNS))})"
DEDUP_IDX = ALL_COLUMNS.index("dedup_key")


def major_form(name: str | None) -> str | None:
    """Presentation-only grouping; the source name is kept untouched."""
    if not name:
        return None
    if "试验班" in name or "实验班" in name:
        return "experimental"
    if name.endswith("类") or "（类）" in name or "(类)" in name:
        return "category"
    return "single"


def kind_of(row: dict) -> str:
    if row.get("dataset") == "special":
        return "major"
    group = row.get("special_group")
    if group and str(group).strip() and str(row.get("group_status") or "") != "absent":
        return "group"
    return "school"


def match_key(row: dict) -> str:
    kind = kind_of(row)
    parts = [
        kind,
        str(row.get("school_id")),
        row.get("campus") or "",
        str(row.get("admission_province_id") or ""),
        str(row.get("year") or ""),
        row.get("batch_name") or "",
        row.get("subject_category") or "",
        row.get("admission_type") or "",
        str(row.get("special_group") or ""),
    ]
    if kind == "major":
        parts += [
            row.get("major_code") or "",
            str(row.get("major_spe_id") or ""),
            str(row.get("major_special_id") or ""),
            row.get("major_name") or "",
        ]
    return "|".join(parts)


def compare_key(row: dict) -> str:
    """Identity that survives a year change, so trends compare like with like."""
    kind = kind_of(row)
    parts = [
        kind,
        str(row.get("school_id")),
        row.get("campus") or "",
        str(row.get("admission_province_id") or ""),
        row.get("batch_name") or "",
        row.get("subject_category") or "",
        row.get("admission_type") or "",
        str(row.get("special_group") or ""),
    ]
    if kind == "major":
        # Code and name together: a renamed or re-coded major must not be joined silently.
        parts += [row.get("major_code") or "", row.get("major_name") or ""]
    return "|".join(parts)


def read_manifest(root: str) -> tuple[list[str], dict[str, str]]:
    paths_file = os.path.join(root, "accepted-2026.paths")
    sha_file = os.path.join(root, "accepted-2026.sha256")
    with open(paths_file, encoding="utf-8") as fh:
        paths = [p.strip() for p in fh if p.strip()]
    hashes: dict[str, str] = {}
    with open(sha_file, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            digest, _, path = raw.partition(" ")
            hashes[path.lstrip("*").strip()] = digest
    return paths, hashes


def load_qid_map(path: str | None) -> dict[int, str]:
    if not path:
        return {}
    out: dict[int, str] = {}
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith("{"):
                d = json.loads(line)
                sid, qid = d.get("school_id"), d.get("qid") or d.get("QID")
            elif "," in line:
                sid, qid = line.split(",", 1)
                if sid.strip().lower() in ("school_id", "id"):
                    continue
            else:
                continue
            try:
                out[int(str(sid).strip())] = str(qid).strip().strip('"')
            except (TypeError, ValueError):
                continue
    return out


def partition_status(pdir: str) -> dict:
    p = os.path.join(pdir, "partition.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def repair_ok(pdir: str, part: dict) -> tuple[bool, dict, int]:
    rp = os.path.join(pdir, "repair", "repair.json")
    rj = os.path.join(pdir, "repair", "rows.jsonl")
    if not (os.path.exists(rp) and os.path.exists(rj)):
        return False, {}, 0
    with open(rp, encoding="utf-8") as fh:
        rep = json.load(fh)
    ok = rep.get("status") == "complete"
    original = rep.get("original_num_found", part.get("num_found"))
    uniq = rep.get("unique")
    if ok and isinstance(original, int) and isinstance(uniq, int) and uniq != original:
        ok = False
    rows = 0
    with open(rj, "rb") as fh:
        for line in fh:
            if line.strip():
                rows += 1
    if ok and rows < (uniq or 0):
        ok = False
    return ok, rep, rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="run root holding accepted-2026.*")
    ap.add_argument("--batch", default="gaokao-cn-20261219")
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--db", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--qid-map", default=None)
    ap.add_argument("--limit", type=int, default=0, help="debug: only N partitions")
    args = ap.parse_args()

    batch_dir = os.path.join(args.root, "full", "batches", args.batch)
    paths, hashes = read_manifest(args.root)
    qid_map = load_qid_map(args.qid_map)
    os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)
    if os.path.exists(args.db):
        os.remove(args.db)
    for suffix in ("-wal", "-shm"):
        p = args.db + suffix
        if os.path.exists(p):
            os.remove(p)

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    started = time.time()

    stats = {
        "partitions": 0, "read": 0, "skipped": 0, "skipped_detail": [],
        "lines": 0, "school": 0, "group": 0, "major": 0,
        "major_form": {}, "hash_ok": 0, "hash_mismatch": 0,
        "repair_used": 0, "empty": 0, "invalid": 0, "invalid_detail": [],
        "schools": set(), "schools_no_qid": set(),
        "by_province": {}, "batch_names": {}, "subject_categories": {},
        "score_status": {}, "rank_status": {},
    }

    for rel in paths[: args.limit or None]:
        seg = rel.split("/")
        dataset = seg[1]
        is_repair = len(seg) >= 5 and seg[-2] == "repair"
        if is_repair:
            # The accepted list points at repair/rows.jsonl for unstable partitions;
            # the partition directory is the one holding partition.json.
            pdir = os.path.join(batch_dir, *seg[:4])
        else:
            pdir = os.path.dirname(os.path.join(batch_dir, rel))
        part = partition_status(pdir)
        stats["partitions"] += 1
        if not part:
            stats["skipped"] += 1
            stats["skipped_detail"].append({"path": rel, "reason": "no partition.json"})
            continue
        if part.get("year") != args.year or part.get("dataset") != dataset:
            stats["skipped"] += 1
            stats["skipped_detail"].append({"path": rel, "reason": "year/dataset mismatch"})
            continue
        sid = int(part.get("school_id"))
        status = part.get("status")
        if status == "empty":
            stats["empty"] += 1
            con.execute(
                "INSERT OR REPLACE INTO partition VALUES (?,?,?,?,?,?,?,?,?)",
                (dataset, sid, args.year, "empty", rel, 0, 0, hashes.get(rel), 1),
            )
            continue
        if status == "complete":
            source_file = os.path.join(batch_dir, rel)
            raw = open(source_file, "rb").read()
            digest = hashlib.sha256(raw).hexdigest()
            if hashes.get(rel) and digest != hashes[rel]:
                stats["hash_mismatch"] += 1
                stats["invalid"] += 1
                stats["invalid_detail"].append({"path": rel, "reason": "sha256 mismatch"})
                continue
            stats["hash_ok"] += 1
            lines = [ln for ln in raw.splitlines() if ln.strip()]
        elif status in ("unstable", "partial") or is_repair:
            ok, rep, nrows = repair_ok(pdir, part)
            if not ok:
                stats["skipped"] += 1
                stats["skipped_detail"].append({"path": rel, "reason": f"{status} without valid repair"})
                continue
            source_file = os.path.join(pdir, "repair", "rows.jsonl")
            raw = open(source_file, "rb").read()
            digest = hashlib.sha256(raw).hexdigest()
            expected = hashes.get(rel) or hashes.get(os.path.relpath(source_file, batch_dir))
            if expected and digest != expected:
                stats["hash_mismatch"] += 1
                stats["invalid"] += 1
                stats["invalid_detail"].append({"path": rel, "reason": "sha256 mismatch (repair)"})
                continue
            stats["hash_ok"] += 1
            lines = [ln for ln in raw.splitlines() if ln.strip()]
            stats["repair_used"] += 1
            status = "repaired"
            nrows = len(lines)
        else:
            stats["skipped"] += 1
            stats["skipped_detail"].append({"path": rel, "reason": f"status {status}"})
            continue

        inserted = 0
        batch_rows = []
        for lineno, line in enumerate(lines, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                stats["invalid"] += 1
                stats["invalid_detail"].append({"path": rel, "line": lineno, "reason": "bad json"})
                continue
            if row.get("source") != "gaokao.cn" or row.get("dataset") != dataset \
                    or int(row.get("school_id") or -1) != sid or row.get("year") != args.year:
                stats["invalid"] += 1
                stats["invalid_detail"].append({"path": rel, "line": lineno, "reason": "field mismatch"})
                continue
            kind = kind_of(row)
            row["_kind"] = kind
            raw = row.get("raw") or {}
            batch_rows.append((
                kind,
                major_form(row.get("major_name")) if kind == "major" else None,
                dataset,
                sid,
                qid_map.get(sid),
                row.get("school_title"),
                row.get("school_province"),
                row.get("campus"),
                row.get("campus_text"),
                row.get("admission_province_id"),
                row.get("admission_province"),
                row.get("year"),
                row.get("batch_id"),
                row.get("batch_name"),
                row.get("subject_category"),
                row.get("admission_type"),
                row.get("special_group"),
                row.get("group_name"),
                row.get("group_subject"),
                row.get("group_subject_codes"),
                row.get("group_first_subject_code"),
                row.get("major_code"),
                row.get("major_name"),
                row.get("major_spe_id"),
                row.get("major_special_id"),
                row.get("major_subject"),
                row.get("major_subject_codes"),
                row.get("major_first_subject_code"),
                raw.get("level2_name"),
                raw.get("level3_name"),
                row.get("line_type"),
                *[row.get(c) for f in NUMERIC_FIELDS for c in f if c],
                row.get("source_record_id"),
                row.get("dedup_key"),
                match_key(row),
                compare_key(row),
                lineno,
            ))
            stats[kind] = stats.get(kind, 0) + 1
            stats["lines"] += 1
            stats["schools"].add(sid)
            if sid not in qid_map:
                stats["schools_no_qid"].add(sid)
            prov = row.get("admission_province_id")
            slot = stats["by_province"].setdefault(str(prov), {"school": 0, "group": 0, "major": 0})
            slot[kind] += 1
            if kind == "major":
                mf = row.get("major_name") and major_form(row.get("major_name")) or "unknown"
                stats["major_form"][mf] = stats["major_form"].get(mf, 0) + 1
            bn = row.get("batch_name")
            if bn:
                stats["batch_names"][bn] = stats["batch_names"].get(bn, 0) + 1
            sc = row.get("subject_category")
            if sc:
                stats["subject_categories"][sc] = stats["subject_categories"].get(sc, 0) + 1
            for stem in ("score_min", "rank_min"):
                st = row.get(f"{stem}_status") or "unknown"
                stats["score_status" if stem == "score_min" else "rank_status"][st] = \
                    stats["score_status" if stem == "score_min" else "rank_status"].get(st, 0) + 1
            inserted += 1

        con.executemany(INSERT_SQL, batch_rows)
        uniq = len({r[DEDUP_IDX] for r in batch_rows}) if batch_rows else 0
        con.execute(
            "INSERT OR REPLACE INTO partition VALUES (?,?,?,?,?,?,?,?,?)",
            (dataset, sid, args.year, status, os.path.relpath(source_file, batch_dir), inserted, uniq, digest, 1),
        )
        stats["read"] += 1
        if stats["read"] % 400 == 0:
            con.commit()
            print(f"  {stats['read']} partitions, {stats['lines']} lines, {time.time()-started:.0f}s", flush=True)

    con.commit()

    # ---- reconciliation in SQL, independent of the ingest counters ----
    cur = con.execute
    recon = {
        "lines_total": cur("SELECT count(*) FROM line").fetchone()[0],
        "by_kind": dict(cur("SELECT kind, count(*) FROM line GROUP BY kind").fetchall()),
        "by_province": {
            str(p): dict(zip(("school", "group", "major"), vals))
            for p, *vals in cur(
                "SELECT admission_province_id, "
                "sum(kind='school'), sum(kind='group'), sum(kind='major') "
                "FROM line GROUP BY admission_province_id ORDER BY admission_province_id"
            ).fetchall()
            for vals in [tuple(v or 0 for v in vals)]
        },
        "schools_with_school_line": cur("SELECT count(DISTINCT school_id) FROM line WHERE kind IN ('school','group')").fetchone()[0],
        "schools_with_major_line": cur("SELECT count(DISTINCT school_id) FROM line WHERE kind='major'").fetchone()[0],
        "qid_mapped_schools": cur("SELECT count(DISTINCT school_id) FROM line WHERE qid IS NOT NULL").fetchone()[0],
        "partitions": dict(cur("SELECT status, count(*) FROM partition GROUP BY status").fetchall()),
        "duplicate_dedup_keys": cur(
            "SELECT count(*) FROM (SELECT dedup_key FROM line GROUP BY dedup_key HAVING count(*)>1)"
        ).fetchone()[0],
        "score_min_missing": cur("SELECT count(*) FROM line WHERE score_min IS NULL").fetchone()[0],
    }
    if "None" in recon["by_province"]:
        del recon["by_province"]["None"]

    stats["schools"] = len(stats["schools"])
    stats["schools_no_qid"] = len(stats["schools_no_qid"])
    stats["elapsed_s"] = round(time.time() - started, 1)
    stats["batch_dir"] = batch_dir
    stats["qid_map"] = args.qid_map
    stats["reconciliation"] = recon
    con.execute("INSERT OR REPLACE INTO meta VALUES ('report', ?)", (json.dumps(stats, ensure_ascii=False),))
    con.commit()
    con.close()

    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in stats.items() if k not in ("by_province", "skipped_detail", "invalid_detail")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Load one built gaokao annual dataset into 229 PostgreSQL (dedicated unirank_gaokao DB).

Once-per-year semantics enforced by gaokao.annual_run (PK year + fingerprint check).
All writes for a year run in ONE psql transaction with ON_ERROR_STOP=1 and COPY FROM STDIN.
Join with current website data is materialised via gaokao.school (school_id -> qid / site_qid)
and gaokao.site_university (current online 1,000-school catalog from ranking.json).
"""
import csv, io, json, os, subprocess, sys

BASE = os.environ.get("GAOKAO_BASE", "/data/unirank/state/gaokao-cn")
APP = BASE + "/app"
PROCESSED = BASE + "/processed"
REF = BASE + "/reference/site-e10cee0a"
PSQL_BASE = ["docker", "exec", "-i", "postgres-gpc-db-1", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-q"]
LITERAL = {"school_id", "score_min", "rank_min", "plan_count", "major_spe_id", "major_special_id", "source_line", "group_line"}

def run_sql(sql, database="postgres", timeout=120):
    p = subprocess.run(PSQL_BASE + ["-d", database, "-c", sql], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"psql failed: {p.stderr[-1000:]}")
    return p.stdout

def ensure_db_and_static():
    out = subprocess.run(["docker", "exec", "postgres-gpc-db-1", "psql", "-U", "postgres", "-tAc",
                          "SELECT 1 FROM pg_database WHERE datname='unirank_gaokao'"], capture_output=True, text=True, timeout=30)
    if out.stdout.strip() != "1":
        subprocess.run(["docker", "exec", "postgres-gpc-db-1", "createdb", "-U", "postgres", "unirank_gaokao"], check=True, timeout=60)

    cols = json.loads(subprocess.run(["node", "--input-type=module", "-e",
        f"import {{ columns }} from 'file://{APP}/contracts/gaokao.mjs'; console.log(JSON.stringify(columns));"],
        cwd=APP, capture_output=True, text=True, check=True).stdout)

    ddl = """
    CREATE SCHEMA IF NOT EXISTS gaokao;
    CREATE TABLE IF NOT EXISTS gaokao.site_university (
        qid text PRIMARY KEY, zh_name text, en_name text, country_code text, rank integer, score double precision
    );
    CREATE TABLE IF NOT EXISTS gaokao.school (
        school_id integer PRIMARY KEY, title text NOT NULL, qid text, site_qid text
    );
    CREATE TABLE IF NOT EXISTS gaokao.annual_run (
        year integer PRIMARY KEY, fingerprint text NOT NULL,
        institutions bigint NOT NULL, majors bigint NOT NULL,
        partitions jsonb, loaded_at timestamptz NOT NULL DEFAULT now()
    );
    TRUNCATE gaokao.site_university;
    """
    common = cols["institutions"]
    major = cols["majors"]
    col_defs_common = []
    for c in common:
        if c in ("school_id", "source_line"):
            col_defs_common.append(f"{c} integer")
        elif c in ("score_min", "rank_min", "plan_count"):
            col_defs_common.append(f"{c} double precision")
        else:
            col_defs_common.append(f"{c} text")
    col_defs_major = list(col_defs_common)
    for c in major[len(common):]:
        if c in ("major_spe_id", "major_special_id", "group_line"):
            # group_line in contract is literal (numeric source_line or null) -> keep numeric or text? store integer for group_line
            col_defs_major.append(f"{c} integer" if c == "group_line" else f"{c} text")
        else:
            col_defs_major.append(f"{c} text")

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    ranking = json.load(open(REF + "/public/data/catalog-20260913T072051Z/ranking.json", encoding="utf-8"))
    for u in ranking["universities"]:
        w.writerow([u["id"], (u.get("names") or {}).get("zh", ""), (u.get("names") or {}).get("en", ""),
                    u.get("countryCode", ""), u.get("rank", u.get("siteRank")), u.get("sourceScore")])
    site_buf = buf.getvalue()

    # school map: 3,056 roster + CSV2450 qid + verified gaokao-links.json site_qid
    qmap = {}
    with open(BASE + "/official/data/data/gaokao-cn/inventory-229/gaokao_links_refactored_2025.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sid, qid = (row.get("school_id") or "").strip(), (row.get("qid") or "").strip()
            if sid.isdigit() and qid:
                qmap[int(sid)] = qid
    links = json.load(open(REF + "/src/data/gaokao-links.json", encoding="utf-8"))
    site_q = {int(l["school_id"]): l["qid"] for l in links}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    with open(BASE + "/raw/run-20261219/schools.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sid = int(row["school_id"])
            w.writerow([sid, row["title"], qmap.get(sid, ""), site_q.get(sid, "")])
    school_buf = buf.getvalue()

    script = ["BEGIN;"]
    script.append(ddl)
    script.append("COPY gaokao.site_university (qid, zh_name, en_name, country_code, rank, score) FROM STDIN WITH (FORMAT csv);\n" + site_buf + "\\.\n")
    script.append("TRUNCATE gaokao.school;\nCOPY gaokao.school (school_id, title, qid, site_qid) FROM STDIN WITH (FORMAT csv);\n" + school_buf + "\\.\n")
    script.append("COMMIT;\n")
    p = subprocess.run(PSQL_BASE + ["-d", "unirank_gaokao"], input="".join(script), capture_output=True, text=True, timeout=180)
    if p.returncode != 0:
        raise RuntimeError("static load failed: " + p.stderr[-1500:])
    return cols, col_defs_common, col_defs_major

def decode_row(vals, fields, strings):
    out = []
    for i, key in enumerate(fields):
        v = vals[i]
        out.append(v if key in LITERAL else strings[v])
    return out

def load_year(year, cols, col_defs_common, col_defs_major):
    ledger = json.load(open(PROCESSED + "/annual-ledger.json", encoding="utf-8"))
    entry = ledger["years"][str(year)]
    assert entry["status"] == "complete", f"year {year} not complete"
    fp = entry["fingerprint"]
    chk = subprocess.run(["docker", "exec", "postgres-gpc-db-1", "psql", "-U", "postgres", "-d", "unirank_gaokao", "-tAc",
                          f"SELECT fingerprint FROM gaokao.annual_run WHERE year={year}"], capture_output=True, text=True, timeout=30)
    if chk.returncode == 0 and chk.stdout.strip() == fp:
        return {"year": year, "skipped": True, "fingerprint": fp}

    common = cols["institutions"]
    major = cols["majors"]
    c_names = ["admission_province_id"] + common
    m_names = ["admission_province_id"] + major
    c_types = ["integer"] + [s.split(" ", 1)[1] for s in col_defs_common]
    m_types = ["integer"] + [s.split(" ", 1)[1] for s in col_defs_major]

    parts = entry["files"]
    shard_files = [f for f in parts if f not in ("index.json", "school-provinces.json")]
    ydir = os.path.join(PROCESSED, entry["dir"])

    def format_csv_row(dec, is_major):
        # CSV escape via csv.writer
        s = io.StringIO()
        w = csv.writer(s, lineterminator="\n")
        w.writerow(["" if v is None else v for v in dec])
        return s.getvalue()

    # Build and stream in one psql transaction
    proc = subprocess.Popen(PSQL_BASE + ["-d", "unirank_gaokao"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1024*1024)
    def send(s):
        proc.stdin.write(s)
    try:
        send("BEGIN;\n")
        for kind, fname, names, types in [("institutions", f"gaokao.institution_{year}", c_names, c_types), ("majors", f"gaokao.major_{year}", m_names, m_types)]:
            send(f"DROP TABLE IF EXISTS {fname};\nCREATE TABLE {fname} ({', '.join(f'{n} {t}' for n,t in zip(names, types))});\n")
            send(f"COPY {fname} ({', '.join(names)}) FROM STDIN WITH (FORMAT csv);\n")
            for sf in sorted(shard_files, key=lambda s: s.split(".")[0]):
                # Only include shards belonging to kind? All shards contain both institutions and majors arrays.
                shard = json.load(open(os.path.join(ydir, sf), encoding="utf-8"))
                strings = shard["strings"]
                pid = shard["id"]
                for r in shard[kind]:
                    dec = [pid] + decode_row(r, cols[kind], strings)
                    send(format_csv_row(dec, kind == "majors"))
            send("\\.\n")
            send(f"CREATE INDEX ON {fname} (school_id);\nCREATE INDEX ON {fname} (admission_province_id);\n")
        send(f"INSERT INTO gaokao.annual_run (year, fingerprint, institutions, majors, partitions) VALUES ({year}, '{fp}', {entry['counts']['institutions']}, {entry['counts']['majors']}, '{json.dumps(entry['partitions']).replace(chr(39), chr(39)*2)}'::jsonb) ON CONFLICT (year) DO UPDATE SET fingerprint=EXCLUDED.fingerprint, institutions=EXCLUDED.institutions, majors=EXCLUDED.majors, partitions=EXCLUDED.partitions, loaded_at=now();\n")
        send("COMMIT;\n")
        proc.stdin.close()
        err = proc.stderr.read()
        out = proc.stdout.read()
        rc = proc.wait(timeout=120)
        if rc != 0:
            raise RuntimeError(f"psql load year {year} failed rc={rc}: {err[-2000:]}")
        return {"year": year, "skipped": False, "institutions": entry["counts"]["institutions"], "majors": entry["counts"]["majors"], "fingerprint": fp}
    except Exception:
        try: proc.kill()
        except Exception: pass
        raise

if __name__ == "__main__":
    cols, cc, mc = ensure_db_and_static()
    res = [load_year(int(y), cols, cc, mc) for y in sys.argv[1:]]
    print(json.dumps(res, ensure_ascii=False))


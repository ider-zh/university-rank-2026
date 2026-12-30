"""Bind either a full lifecycle release or an independent Wikipedia seed pool."""
from contextlib import contextmanager

from .roster_client import decode, effective_period, membership, require, seed_records, verified


LEGACY_DDL = {
    "university_universe": """CREATE VIEW university_universe AS
      SELECT qid, pool, site, seq FROM jobs""",
    "university_seeds": """CREATE VIEW university_seeds AS
      SELECT u.qid, u.pool, u.site, u.seq FROM university_universe u
      WHERE NOT EXISTS (SELECT 1 FROM life133_block b WHERE b.qid=u.qid)""",
    "roster_permit_claim": """CREATE TRIGGER roster_permit_claim
      BEFORE UPDATE OF state,qid ON jobs
      WHEN new.state='running' AND (old.state<>'running' OR new.qid<>old.qid)
        AND NOT EXISTS(SELECT 1 FROM university_seeds WHERE qid=new.qid AND site=1)
      BEGIN SELECT RAISE(ABORT,'not an active Wikipedia seed'); END""",
}
DDL = {
    "unirank_seed_pool": """CREATE TABLE unirank_seed_pool(
      qid TEXT PRIMARY KEY NOT NULL, pool TEXT NOT NULL, seq INTEGER NOT NULL)""",
    **LEGACY_DDL,
    "university_seeds": """CREATE VIEW university_seeds AS
      SELECT p.qid, p.pool, j.site, p.seq FROM unirank_seed_pool p
      JOIN jobs j ON j.qid=p.qid WHERE j.site=1""",
}


def _schema(c):
    objects = c.execute("""SELECT name,sql FROM sqlite_master WHERE lower(name) IN (?,?,?,?)
                           UNION ALL SELECT name,NULL FROM sqlite_temp_master
                           WHERE lower(name) IN (?,?,?,?)""", tuple(DDL) * 2).fetchall()
    schema = dict(objects)
    require(len(schema) == len(objects), "ambiguous pool schema")
    return schema


def _pool_bundle(bundle, day):
    base, doc, period = bundle
    require(doc.get("scope") == "university_seeds", "seed-only release required")
    if day is not None:
        period = effective_period(doc, day)
    return base, doc, period


@contextmanager
def _savepoint(c):
    c.execute("SAVEPOINT seed_pool")
    try:
        yield
    except BaseException:
        c.execute("ROLLBACK TO seed_pool")
        raise
    finally:
        c.execute("RELEASE seed_pool")


def check_pool_views(c, bundle, day=None):
    _, doc, period = _pool_bundle(bundle, day)
    require(_schema(c) == DDL, "unexpected pool schema")
    universe = doc["university_universe"]
    ids = [q for q, in c.execute("SELECT qid FROM jobs")]
    require(len(ids) == universe["count"] and membership(ids) == universe["qidDigest"],
            "universe membership")
    require(period["site"] == period["count"], "seed site mismatch")
    for table in ("unirank_seed_pool", "university_seeds"):
        ids = [q for q, in c.execute("SELECT qid FROM " + table)]
        require(len(ids) == period["count"] and membership(ids) == period["qidDigest"],
                table + " membership")
    return len(ids)


def sync_pool(c, bundle, day=None):
    require(c.in_transaction, "write transaction required")
    bundle = _pool_bundle(bundle, day)
    require(_schema(c) == DDL, "unexpected pool schema")
    records = seed_records(bundle)
    require(all(r["hasWikipedia"] is True for r in records.values()), "missing Wikipedia site")
    with _savepoint(c):
        c.execute("DELETE FROM unirank_seed_pool")
        c.executemany("INSERT INTO unirank_seed_pool VALUES(?,?,?)",
                      ((q, row["pool"], i) for i, (q, row) in enumerate(records.items(), 1)))
        return check_pool_views(c, bundle)


def install_pool_schema(c, bundle, day=None):
    require(c.in_transaction, "write transaction required")
    schema = _schema(c)
    require(schema in ({}, LEGACY_DDL, DDL), "unexpected pool schema")
    with _savepoint(c):
        if schema == LEGACY_DDL:
            c.execute("DROP VIEW university_seeds")
            del schema["university_seeds"]
        for name, sql in DDL.items():
            if name not in schema:
                c.execute(sql)
        return sync_pool(c, bundle, day)


def pool_progress(c, bundle, day=None):
    with _savepoint(c):
        count = check_pool_views(c, bundle, day)
        counts = {(s, r): n for s, r, n in c.execute("""
            SELECT state,reason,count(*) FROM jobs JOIN university_seeds USING(qid)
            GROUP BY state,reason""")}
        outside, = c.execute("""SELECT count(*) FROM jobs WHERE state='queued'
                                AND qid NOT IN (SELECT qid FROM university_seeds)""").fetchone()
    return dict(count=count, by_state_reason=counts, outside_queued=outside,
                completed=sum(n for (s, _), n in counts.items() if s in ("value", "empty")),
                queued=sum(n for (s, _), n in counts.items() if s == "queued"))


def requeue_pool(c, *, include_failed=False, retryable_reasons=()):
    if not include_failed or not retryable_reasons:
        return 0
    require(c.in_transaction, "write transaction required")
    require(_schema(c) == DDL, "unexpected pool schema")
    require(include_failed is True and isinstance(retryable_reasons, (list, tuple, set, frozenset))
            and all(isinstance(r, str) and r for r in retryable_reasons), "retry reasons")
    return c.executemany("""UPDATE jobs SET state='queued',reason='retry',next=0
                            WHERE state='failed' AND reason=?
                            AND qid IN (SELECT qid FROM university_seeds)
                            AND qid NOT IN (SELECT qid FROM life133_block)""",
                         ((reason,) for reason in retryable_reasons)).rowcount


def validate_plan(c, bundle):
    original = bundle[1]["university_universe"]
    plan = decode(verified(bundle, "lifecycle.json"))
    require(c.execute("select value from control where key='input'").fetchone() ==
            (bundle[1]["pins"]["input"],), "rank input drift")
    require(c.execute("select hash from life133_meta").fetchall() ==
            [(bundle[1]["pins"]["plan"],)], "lifecycle metadata drift")
    require(c.execute("select * from life133_plan order by qid,day").fetchall() ==
            sorted(map(tuple, plan["rows"])), "lifecycle rules changed")
    require(membership(q for q, in c.execute("select qid from jobs")) ==
            original["qidDigest"] == plan["ids"], "universe membership")


def check_views(c, bundle, check_all=True):
    if bundle[1].get("scope") == "university_seeds":
        return check_pool_views(c, bundle)
    require(_schema(c) == LEGACY_DDL, "unexpected database object")
    if check_all:
        validate_plan(c, bundle)
    period = bundle[2]
    ids = [q for q, in c.execute("select qid from university_seeds")]
    require(len(ids) == period["count"] and membership(ids) == period["qidDigest"], "rank and Research differ")
    require(c.execute("select sum(site) from university_seeds").fetchone() == (period["site"],), "site mismatch")
    require(not c.execute("""select 1 from jobs j
             where j.state in ('queued','running') and not exists
             (select 1 from university_seeds s where s.qid=j.qid and s.site=1) limit 1""").fetchone(),
            "active outside eligible sites")
    return len(ids)


def bind(c, bundle):
    require(c.in_transaction, "write transaction required")
    present = _schema(c)
    if bundle[1].get("scope") == "university_seeds":
        install_pool_schema(c, bundle)
        return present != DDL
    validate_plan(c, bundle)
    if not present:
        for statement in LEGACY_DDL.values():
            c.execute(statement)
    require(not present or present == LEGACY_DDL, "partial schema")
    check_views(c, bundle, check_all=False)
    return not present


def unbind(c):
    require(c.in_transaction, "write transaction required")
    schema = _schema(c)
    require(schema in (LEGACY_DDL, DDL), "schema changed before rollback")
    for name, sql in reversed((DDL if schema == DDL else LEGACY_DDL).items()):
        c.execute(f"DROP {sql.split()[1]} {name}")

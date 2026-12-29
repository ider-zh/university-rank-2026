"""SQLite projections of the very same lifecycle ledger used by live dispatch.

Install inside a short transaction. No writes to jobs, calls, events, control,
or any previous lifecycle/claim rule. A running school is allowed to finish.
"""
from .roster_client import decode, membership, require, verified, QID


DDL = {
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
TODAY = "date('now','+8 hours')"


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
    for obj, sql in DDL.items():
        require(c.execute("SELECT sql FROM sqlite_master WHERE name=?", (obj,)).fetchone() == (sql,),
                "unexpected database object " + obj)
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
    validate_plan(c, bundle)
    present = [k for k in DDL if c.execute("select 1 from sqlite_master where name=?", (k,)).fetchone()]
    if not present:
        for statement in DDL.values():
            c.execute(statement)
    require(not present or len(present) == len(DDL), "partial schema")
    check_views(c, bundle, check_all=False)
    return not present


def unbind(c):
    require(c.in_transaction, "write transaction required")
    for name, sql in reversed(DDL.items()):
        require(c.execute("select sql from sqlite_master where name=?", (name,)).fetchone() == (sql,),
                "schema changed before rollback")
        c.execute(("DROP TRIGGER " if sql.startswith("CREATE TRIGGER ") else "DROP VIEW ") + name)

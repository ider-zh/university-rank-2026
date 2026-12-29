"""SQLite gate for the frozen ranking worker. No application functions in triggers."""

import hashlib
import json

INPUT = "eaf268ca01235c7d566e60ce98aa422c69a5896588dfdf362bfef5212329a728"
IDS = "712ff924e1a0d6862088cf5a07989213c75a30a1c83abc442678e865e16507bb"
VERSION = "life133v1"
TODAY = "date('now','+8 hours')"
TRIGGERS = ["insert", "queue", "claim", "run", "heartbeat", "reserve"]
MARK = "('life133_exclude','life133_review')"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def readplan(path):
    data = json.loads(path.read_bytes())
    check((data["input"], data["ids"], data["version"]) == (INPUT, IDS, VERSION), "plan binding")
    check(
        len(data["rows"]) >= 2287
        and all(
            day >= data["base"] and kind in ("allow", "future", "review", "exclude")
            for q, day, kind, why in data["rows"]
        ),
        "schedule",
    )
    return data


def scope(c):
    check(c.execute("select value from control where key='input'").fetchone() == (INPUT,), "input")
    ids = [q for (q,) in c.execute("select qid from jobs order by qid")]
    check(len(ids) == 41486 and hashlib.sha256("\n".join(ids).encode()).hexdigest() == IDS, "QIDs")
    check(
        c.execute("select pool,count(*) from jobs group by pool order by pool").fetchall()
        == [("main", 39790), ("medical", 1696)],
        "pool",
    )


def make_schema(c):
    c.execute("create table life133_meta(hash text primary key, last_day text not null)")
    c.execute("""create table life133_plan(qid text, day text, action text not null, detail text not null,
              primary key(qid,day)) without rowid""")
    c.execute("""create table life133_saved(qid text primary key, reason text, seq integer, due integer,
              attempts integer, origin text, stamp integer, changed integer)""")
    c.execute(f"""create view life133_block as select qid,action,detail from life133_plan p
           where p.day=(select max(day) from life133_plan x where x.qid=p.qid and x.day<={TODAY})
           and action in ('exclude','review')""")
    c.execute("""create view life133_ready as select j.qid,j.seq,j.next,j.pool from jobs j
           where j.state='queued' and not exists(select 1 from life133_block b where b.qid=j.qid)""")

    # State and reason are the only changes to jobs. Do not touch timestamps,
    # attempts, event counters, priority, artifacts or the paid-call ledger.
    def hold(selector):
        return f"""
          insert into life133_saved
            select qid,reason,seq,next,attempts,origin,at,cast(strftime('%s','now') as integer)
              from jobs where state='queued' and {selector}
                 and not exists(select 1 from life133_saved s where s.qid=jobs.qid);
          update jobs set state='held',reason='life133_'||(select action from life133_block where qid=jobs.qid)
              where (state='queued' or (state='held' and reason in {MARK})) and {selector};
        """

    blocked = "exists(select 1 from life133_block where qid=new.qid)"
    for suffix, event in [("insert", "insert"), ("queue", "update of state,qid")]:
        c.execute(f"""create trigger life133_{suffix} after {event} on jobs
          when new.state='queued' and {blocked} begin {hold("qid=new.qid")} end""")
    for suffix, event in [("claim", "update of state,qid"), ("run", "insert")]:
        c.execute(f"""create trigger life133_{suffix} before {event} on jobs
          when new.state='running' and {blocked}
          begin select raise(abort,'life133: blocked before dispatch'); end""")
    # Extra safety for stale dispatches. Already running subjects can finish normally.
    c.execute(f"""create trigger life133_reserve before insert on calls when {blocked}
          and not exists(select 1 from jobs where qid=new.qid and state='running')
          begin select raise(abort,'life133: blocked reservation'); end""")
    c.execute(f"""create trigger life133_heartbeat after insert on control
          when new.key='heartbeat' and (select last_day from life133_meta)<>{TODAY}
          begin {hold("qid in (select qid from life133_block)")}
          update life133_meta set last_day={TODAY}; end""")


def audit(c, sha):
    check(c.execute("select hash from life133_meta").fetchall() == [(sha,)], "version")
    names = {
        x[0]
        for x in c.execute(
            "select name from sqlite_master where type='trigger' and name like 'life133_%'"
        )
    }
    check(names == {"life133_" + s for s in TRIGGERS}, "trigger drift")
    check(
        c.execute("""select count(*) from jobs join life133_block using(qid)
                       where state='queued'""").fetchone()
        == (0,),
        "intersection",
    )
    check(
        c.execute("select count(*) from life133_ready").fetchone()
        == c.execute("select count(*) from jobs where state='queued'").fetchone(),
        "ready drift",
    )


def install(c, path, sha):
    check(c.in_transaction, "writer transaction required")
    check(digest(path) == sha, "plan hash")
    plan = readplan(path)
    scope(c)
    day = c.execute("select " + TODAY).fetchone()[0]
    check(day >= plan["base"], "future plan")
    if c.execute("select 1 from sqlite_master where name='life133_meta'").fetchone():
        audit(c, sha)
        check(
            c.execute("select * from life133_plan order by qid,day").fetchall()
            == list(map(tuple, plan["rows"])),
            "plan drift",
        )
        return
    make_schema(c)
    c.executemany("insert into life133_plan values(?,?,?,?)", plan["rows"])
    check(
        not c.execute("select qid from life133_plan except select qid from jobs").fetchone(),
        "foreign qid",
    )
    c.execute("insert into life133_meta values(?,?)", (sha, day))
    check(
        not c.execute("""select j.qid from jobs j join life133_block b using(qid)
            where j.state='queued' and exists(select 1 from calls k where k.qid=j.qid and
            k.status in ('reserved','uncertain','execution_unknown')) limit 1""").fetchone(),
        "uncertain job",
    )
    # Exactly the same path as an insertion, recovery or requeue.
    c.execute(
        "update jobs set state='queued' where state='queued' and qid in (select qid from life133_block)"
    )
    audit(c, sha)


def install_new(c, plan_root):
    """Called from seed.py while the seeded DB is private, before publication."""
    with c:
        c.execute("begin immediate")
        install(c, plan_root / "plan.json", (plan_root / "accepted.sha256").read_text().strip())


def rollback(c, sha):
    check(c.in_transaction, "writer transaction required")
    scope(c)
    audit(c, sha)
    check(
        not c.execute(f"""select j.qid from life133_saved s join jobs j using(qid)
        where j.state!='held' or j.reason not in {MARK} or j.attempts is not s.attempts
           or j.at is not s.stamp or j.origin is not s.origin or j.next is not s.due
           or exists(select 1 from calls k where k.qid=j.qid and k.status in
             ('reserved','uncertain','execution_unknown')) limit 1""").fetchone(),
        "changed or uncertain hold",
    )
    for suffix in TRIGGERS:
        c.execute("drop trigger life133_" + suffix)
    c.execute("""update jobs set state='queued',reason=(select reason from life133_saved where qid=jobs.qid)
                 where qid in (select qid from life133_saved)""")
    for view in ["ready", "block"]:
        c.execute("drop view life133_" + view)
    for table in ["plan", "saved", "meta"]:
        c.execute("drop table life133_" + table)

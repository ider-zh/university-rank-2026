import json
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from backend.pipelines.outbox import enqueue
from backend.status.metrics import event
from . import bilibili, ownership, youtube
from .articles import Article, Selection
from .quota import Deferred, Grant, Ledger, fingerprint, utc
from .youtube import iso, RECOMMENDED_LIMIT


def emit(kind, key, **values):
    enqueue(event("video", kind, key, **values))


@contextmanager
def exclusive(root):
    # Independent lock file so an attempt is durable before any network I/O.
    with closing(sqlite3.connect(root / "lock.sqlite", timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        yield


@contextmanager
def heartbeat(pending):
    stop = threading.Event()

    def beat():
        while True:
            emit("heartbeat", int(time.time()), backlog=len(pending), active=int(bool(pending)))
            if stop.wait(30):
                return

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        emit("heartbeat", int(time.time()), backlog=len(pending), active=0)


def rows(path):
    with path.open(encoding="utf-8-sig") as src:
        for line in src:
            if line.strip():
                yield json.loads(line)


def roster(path):
    accounts, schools, primaries = {}, defaultdict(set), defaultdict(set)
    for item in rows(path):
        if item["platform"] not in ("youtube", "bilibili"):
            continue
        account = ownership.normalize(item)
        key = account.key
        if key in accounts and accounts[key] != account:
            account = account.model_copy(update={"status": "conflict"})
        accounts[key] = account
        if account.status not in ("inactive", "rejected"):
            schools[key[1:]].add(account.qid)
        if account.approved:
            primaries[key[:2]].add(key)
    frozen = {k[:2] for k, a in accounts.items() if a.status == "conflict"}
    for key, account in accounts.items():
        if (account.status not in ("inactive", "rejected")
                and ((account.approved and key[:2] in frozen) or len(primaries[key[:2]]) > 1
                     or len(schools[key[1:]]) > 1)):
            accounts[key] = account.model_copy(update={"status": "conflict"})
    return accounts


def atomic(path, content):
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content, encoding="utf8", newline="\n")
    temp.replace(path)


def jsonlines(items):
    return "".join(json.dumps(o, ensure_ascii=False, sort_keys=True) + "\n" for o in items)


def identity(item):
    return item["platform"], item["id"], item.get("cid", "")


def project(singles, groups, cutoff, revoked):
    def valid(item):
        return (item["id"] not in revoked and item["expires_at"] > cutoff
                and item["public"] and item["authorized"])

    cards, series, seen = [], [], set()
    singles = list(singles)
    for group in groups:
        episodes = []
        for episode in group["episodes"]:
            key = identity(episode)
            if valid(episode) and key not in seen:
                episodes.append(episode)
                seen.add(key)
        if len(episodes) < 2:
            singles.extend(episodes)
            seen.difference_update(map(identity, episodes))
            continue
        expires = min(i["expires_at"] for i in episodes)
        series.append(dict(group, episodes=episodes, public=True, authorized=True, expires_at=expires))
        newest = max(episodes, key=lambda item: item["published_at"])
        cards.append(dict(newest, id=group["id"], kind="series", title=group["title"],
                          episode_count=len(episodes), expires_at=expires))
    for item in singles:
        if valid(item) and identity(item) not in seen:
            cards.append(item)
            seen.add(identity(item))
    return cards, series


def write_snapshot(output, current, stamp, limit=RECOMMENDED_LIMIT):
    videos, series, records = [], [], {}
    articles = selections = 0
    for qid, (cards, groups) in sorted(current.items()):
        items = sorted(cards, key=lambda i: (i["published_at"] or i["published_date"],
                                             i["platform"], i["id"]), reverse=True)[:limit]
        if not items:
            continue
        videos.append(dict(qid=qid, updated_at=stamp, items=items))
        ids = {(i["platform"], i["id"]) for i in items if i["kind"] == "series"}
        for item in items:
            if item.get("source_kind") == "university_article":
                articles += 1
                selections += item["kind"] == "series"
                continue
            if item["kind"] == "single":
                records[fingerprint([qid, identity(item)])] = fingerprint(item)
        for group in groups:
            if (group["platform"], group["id"]) in ids:
                series.append(dict(group, qid=qid))
                if group.get("source_kind") == "university_article":
                    continue
                for item in group["episodes"]:
                    records[fingerprint([qid, identity(item)])] = fingerprint(item)
    for name, data in (("videos", videos), ("series", series)):
        atomic(output / (name + ".jsonl"), jsonlines(data))
    return records, len(series) - selections, articles, selections


def update(db, ledger, ready, archives, stamp, now, pending):
    current = defaultdict(lambda: ([], []))
    states, withheld = {}, []
    for key, raw in db.execute("SELECT key,data FROM snapshots").fetchall():
        subject = tuple(json.loads(key))
        if subject in ready and subject[1] == "youtube":
            states[subject] = json.loads(raw)
        else:
            db.execute("DELETE FROM snapshots WHERE key=?", (key,))
    db.commit()
    fetched = {}
    ids = [a.account_id for a in ready.values() if a.platform == "youtube" and (ledger.valid() or ledger.pilot)]
    for chunk in youtube.batches(ids):
        try:
            data = youtube.channels(ledger, chunk)
            fetched.update({key: data.get(key) for key in chunk})
        except (Deferred, KeyError, TypeError, ValueError):
            break
    for key, account in ready.items():
        revoked = set()
        failure = None
        try:
            if account.platform == "bilibili":
                data = bilibili.collect(account, archives, now)
                if not any(data):
                    raise Deferred("account_only")
            elif account.account_id not in fetched:
                raise Deferred("channel_unavailable")
            elif channel := fetched[account.account_id]:
                data = youtube.collect(ledger, channel, now, revoked)
            else:
                data = ([], [])
            pending.discard(key)
        except (Deferred, KeyError, ValueError, TypeError) as exc:
            failure = str(exc) if isinstance(exc, Deferred) else "schema"
            data = states.get(key, ([], []))
            withheld.append(dict(qid=account.qid, platform=account.platform, reason=failure))
        cards, series = project(*data, stamp, revoked)
        if account.platform == "youtube":
            clean = ([i for i in cards if i["kind"] == "single"], series)
            with db:
                db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?)", (json.dumps(key), json.dumps(clean)))
        current[account.qid][0].extend(cards)
        current[account.qid][1].extend(series)
        emit("task", fingerprint([ledger.day, key, failure]), ok=failure is None)
    return current, withheld


def review(root, accounts, names, ledger, enabled, agent_limit, live):
    changes, calls, errors = [], 0, []
    agents = root / "ownership"
    present = {a.qid for a in accounts.values() if a.platform == "youtube"}
    resolved = {}
    if enabled:
        targets = [a.account_id for a in accounts.values() if a.platform == "youtube"
                   and a.status == "candidate" and youtube.CHANNEL.fullmatch(a.account_id)]
        for chunk in youtube.batches(targets):
            try:
                matches = youtube.channels(ledger, chunk)
                resolved.update({i: [i] if i in matches else [] for i in chunk})
            except Deferred as exc:
                errors.append(str(exc))
                break
    for account in accounts.values():
        alias = account.platform == "youtube" and not youtube.CHANNEL.fullmatch(account.account_id)
        if account.status not in ("candidate", "conflict") and not (account.approved and alias):
            continue
        result = dict(qid=account.qid, platform=account.platform, account_id=account.account_id,
                      status=account.status, decision="pending")
        if enabled and account.platform == "youtube" and account.status != "conflict":
            try:
                if alias:
                    result["resolved"] = youtube.discover(ledger, [], account.account_id)
                    result["status"] = "candidate"
                elif account.account_id in resolved:
                    result["resolved"] = resolved[account.account_id]
                else:
                    result["reason"] = "deferred"
            except Deferred as exc:
                result["reason"] = str(exc)
                errors.append(str(exc))
        if agent_limit and account.evidence_refs and not alias:
            advice = ownership.assess(agents, account, live=live and calls < agent_limit)
            calls += advice["calls"]
            result["decision"] = advice["decision"]
            if "receipt" in advice:
                emit("usage", advice["receipt"], tokens=advice["tokens"],
                     at=int(datetime.fromisoformat(advice["finished"]).timestamp()))
            if advice["decision"] in ("unsettled", "failed"):
                errors.append("agent")
                live = False
        changes.append(result)
    if enabled and not errors:
        for qid in sorted(names.keys() - present):
            try:
                ids = youtube.discover(ledger, names[qid])
            except Deferred as exc:
                errors.append(str(exc))
                break
            for channel in ids:
                changes.append(dict(qid=qid, platform="youtube", account_id=channel, status="candidate",
                                    decision="pending", reason="search"))
    return changes, calls, errors


def run(root, source, *, schools=None, grant=None, archives=None, articles=None, selection=None,
        discover=False, pilot=False,
        agent_limit=0, live=False, clock=utc, transport=None, total=None):
    root = Path(root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = root / "video"
    with exclusive(root), closing(sqlite3.connect(root / "ledger.sqlite")) as db:
        now = clock()
        stamp = iso(now)
        accounts = roster(source)
        names = defaultdict(list)
        if schools:
            for item in rows(schools):
                school = ownership.School.model_validate(item)
                if school.platform == "youtube":
                    names[school.qid].extend(school.names or [school.name])
        represented = len(set(names) | {a.qid for a in accounts.values()})
        if total is not None and (type(total) is not int or total < represented):
            raise ValueError("school count")
        ready = {k: a for k, a in accounts.items() if a.current(now) and
                 (a.platform == "bilibili" or youtube.CHANNEL.fullmatch(a.account_id))}
        pending = set(ready)
        budget = Grant.model_validate_json(grant.read_bytes()) if grant else None
        ledger = Ledger(db, budget, clock=clock, transport=transport, pilot=pilot)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots(key TEXT PRIMARY KEY,data TEXT);
            CREATE TABLE IF NOT EXISTS report(id INTEGER PRIMARY KEY, day TEXT, records TEXT, status TEXT,
                                               batch TEXT, deadline TEXT);
        """)
        last = db.execute("SELECT day,records,status,batch,deadline FROM report WHERE id=1").fetchone()
        prior = json.loads(last[1]) if last else {}
        previous = json.loads(last[2]) if last else {}
        feed = []
        if archives and archives.exists():
            with archives.open(encoding="utf-8-sig") as src:
                feed = [bilibili.Archive.model_validate_json(line) for line in src if line.strip()]
        references = []
        if articles:
            with articles.open(encoding="utf-8-sig") as src:
                references = [Article.model_validate_json(line) for line in src if line.strip()]
        picks = Selection.model_validate_json(selection.read_bytes()) if selection else None
        batch = fingerprint([[a.model_dump() for a in accounts.values()], names, total, discover, agent_limit, live,
                             picks.model_dump(mode="json") if picks else None,
                             [r.model_dump(mode="json") for r in references],
                             [r.model_dump(mode="json") for r in feed], pilot,
                             budget.model_dump(mode="json") if budget else None])
        files = (output / "videos.jsonl", output / "series.jsonl", output / "status.json",
                 root / "changes.jsonl", root / "withheld.jsonl", root / "sources.json")
        offline = not any((budget, pilot, agent_limit, discover))
        if (last and last[0] == ledger.day and last[3] == batch and (not last[4] or stamp < last[4])
                and (previous["state"] == "ok" or offline) and all(path.is_file() for path in files)):
            return previous
        with heartbeat(pending):
            current, withheld = update(db, ledger, ready, feed, stamp, now, pending)
            for ref in references:
                account = ready.get((ref.qid, ref.platform, ref.account_id))
                if account and (card := ref.card(account, now)):
                    cards, groups = current[ref.qid]
                    existing = {identity(i) for i in cards}
                    existing.update(identity(i) for group in groups for i in group["episodes"])
                    if identity(card) not in existing:
                        cards.append(card)
            if picks:
                account = ready.get((picks.qid, picks.platform, picks.account_id))
                if account and (projected := picks.project(account, now)):
                    cards, groups = current[picks.qid]
                    card, detail = projected
                    existing = {identity(i) for i in cards}
                    existing.update(identity(i) for group in groups for i in group["episodes"])
                    if not any(identity(i) in existing for i in [card, *detail["episodes"]]):
                        cards.append(card)
                        groups.append(detail)
            records, count, article_count, selections = write_snapshot(output, current, stamp)
            changes, calls, errors = review(root, accounts, names, ledger, discover, agent_limit, live)
            atomic(root / "changes.jsonl", jsonlines(changes))
            atomic(root / "withheld.jsonl", jsonlines(withheld))
            added, removed = len(records.keys() - prior.keys()), len(prior.keys() - records.keys())
            updated = sum(prior[k] != records[k] for k in records.keys() & prior.keys())
            for action, n in (("added", added), ("updated", updated)):
                if n:
                    emit("output", fingerprint([ledger.day, records, action]), action=action, count=n)
            same_day = last and last[0] == ledger.day
            failed = errors or pending
            status = dict(updated_at=stamp, state="degraded" if failed else "ok",
                          schools_total=represented if total is None else total,
                          schools_verified=len({a.qid for a in accounts.values() if a.current(now)}),
                          accounts_pending=sum(a.status in ("candidate", "conflict") for a in accounts.values()),
                          conflicts=sum(a.status == "conflict" for a in accounts.values()),
                          channels_due=len(ready), channels_synced=len(ready) - len(pending),
                          videos_new=added + (previous["videos_new"] if same_day else 0),
                          videos_removed=removed + (previous["videos_removed"] if same_day else 0),
                          series_count=count, agent_calls=calls + (previous["agent_calls"] if same_day else 0),
                          last_success_at=previous.get("last_success_at") if failed else stamp, **ledger.metrics())
            atomic(output / "status.json", json.dumps(status) + "\n")
            atomic(root / "sources.json", json.dumps(dict(university_articles=article_count,
                   university_selections=selections, platform_videos=len(records), unavailable=len(withheld))) + "\n")
            deadlines = [iso(datetime.fromisoformat(a.expires_at)) for a in ready.values()]
            deadlines.extend(card["expires_at"] for cards, _ in current.values() for card in cards)
            deadline = min(deadlines, default=None)
            with db:
                db.execute("INSERT OR REPLACE INTO report VALUES(1,?,?,?,?,?)",
                           (ledger.day, json.dumps(records), json.dumps(status), batch, deadline))
            emit("task", fingerprint([ledger.day, "daily", status["state"]]), ok=not failed)
            return status

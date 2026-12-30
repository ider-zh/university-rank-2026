"""Build an incremental social-media packet or atomically switch its read-only API projection."""
import argparse
import json
import os
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path

from backend.pipelines import outbox
from backend.ranking.rosters.build import pack
from backend.status.metrics import event
from infra.exchange.bundle import (Batch, Peer, digest, directory, encode, freeze, path,
                                   publish, regular, require, sha, sync, transfer)
from infra.exchange.receiver import Receiver, Review, Stream, acknowledge

from .project import PICKS, SELECTION, SNU, owner, project, public_identity, unpack, utc, validate


def stream():
    partition = "isolated" if os.getenv("UNIRANK_ISOLATED_TEST") == "1" else "public"
    return Stream("social-media", partition, "social-media", "social-v1")


def rows(raw):
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def checked(file, expected):
    raw = regular(file).read_bytes()
    require(digest(raw) == sha(expected), "changed social snapshot")
    value = json.loads(raw)
    require(encode(value) == raw, "noncanonical snapshot")
    return value


def inventory(source):
    root = path(source, "accounts")
    values = json.loads(regular(path(root, "summary.json")).read_bytes())

    def load(name):
        raw = regular(path(root, name)).read_bytes()
        require(digest(raw) == sha(values["files"][name]), "account summary mismatch")
        return rows(raw)

    accounts, public = load("accounts.jsonl"), load("public.jsonl")
    for row in accounts:
        if row["status"] == "verified" and row.get("verification_method") == "agent":
            key = row["qid"], row["platform"], row["url"]
            require(digest(pack([values["batch"], key, row["name"], row["evidence_refs"], row["reasons"]]))
                    == row["review_digest"], "stale account decision")
    require(values["accounts"] == len(accounts) and values["public"] == len(public), "incorrect inventory size")
    permitted = {encode(row) for row in public}
    require(len(permitted) == len(public) and permitted <= {encode(public_identity(r)) for r in accounts},
            "unknown or duplicate public account")
    return values, accounts, permitted


def compare(source):
    require(stream().partition == "isolated", "isolated comparison only")
    values, accounts, permitted = inventory(source)
    raw = regular(path(source, "accounts/corroborated.jsonl")).read_bytes()
    require(digest(raw) == sha(values["files"]["corroborated.jsonl"]), "unmatched comparison input")
    candidates = [r for r in accounts if r["status"] == "candidate" and not r["is_primary"]
                  and r["required_reviews"] == 1 and not r["reasons"]
                  and {"official", "wikidata"} <= set(r["sources"])]
    require(sorted(map(encode, candidates)) == sorted(map(encode, rows(raw))), "comparison mismatch")
    return dict(verification_source=["official", "wikidata"], policy_version="corroboration-v1",
                schools=len({r["qid"] for r in candidates}), candidates=len(candidates),
                platforms=Counter(r["platform"] for r in candidates), public_inventory=len(permitted))


def check_articles(files, accounts, feeds, created):
    now = utc(created)
    reviews = {owner(a): a for a in accounts if a["status"] == "verified" and a["is_primary"]}
    articles = rows(files.get("article-evidence.jsonl", b""))
    for feed in feeds:
        for card in feed["items"]:
            if card.get("source_kind") != "university_article":
                continue
            key = feed["qid"], card["platform"], card["account_id"]
            account = reviews.get(key)
            if not account:
                card["public"] = False
                continue
            if card["kind"] == "series":
                proof = json.loads(files["mapping.json"])
                require(card["id"] == SELECTION and proof["original_url"] == "https://people.snu.ac.kr/69/10"
                        and proof["links"] == ["https://youtu.be/" + v for v, _ in PICKS]
                        and sha(proof["original_sha256"]), "invalid selection evidence")
            else:
                matches = [a for a in articles if owner(a) == key and a["id"] == card["id"]]
                require(len(matches) == 1, "missing or conflicting article evidence")
                proof = matches[0]
                require(proof["title"] == card["title"] and proof["hostname"] == "www.snu.ac.kr"
                        and proof["channel_directory"] == "https://www.snu.ac.kr/snunow/snu_media/social_media"
                        and proof["linked_url"] == "https://youtu.be/" + card["id"]
                        and proof["source_kind"] == "university_article" and sha(proof["directory_digest"]),
                        "invalid article evidence")
            start, end = utc(proof["observed_at"]), utc(proof["expires_at"])
            require(owner(proof) == key == SNU and sha(proof["review_digest"]) == account["review_digest"]
                    and all(proof[k] == card[k] for k in ("id", "url", "published_date"))
                    and sha(proof["sha256"]) and start <= now and start < end <= start + timedelta(days=7)
                    and utc(card["expires_at"]) <= min(end, utc(account["expires_at"])), "unbound article")


def media_inventory(source, approval, accounts, created):
    root = path(source, "video")
    summary = json.loads(regular(path(root, "summary.json")).read_bytes())
    names = {"videos.jsonl", "series.jsonl", "status.json", "sources.json"}
    require(summary["accounts_sha256"] == approval
            and names <= summary["files"].keys() <= names | {"mapping.json", "article-evidence.jsonl"},
            "mixed account and video releases")
    files = {}
    for name, expected in summary["files"].items():
        raw = regular(path(root, name)).read_bytes()
        require(digest(raw) == sha(expected), "video summary mismatch")
        files[name] = raw
    report, metrics = json.loads(files["sources.json"]), json.loads(files["status.json"])
    feeds = rows(files["videos.jsonl"])
    require(report["accounts_sha256"] == approval and summary["updated_at"] == metrics["updated_at"]
            and utc(metrics["updated_at"]) <= utc(created), "mixed video snapshots")
    if report.get("youtube_data_api") == "API_KEY_INVALID":
        metrics["youtube_api_state"] = "restricted"
    check_articles(files, accounts, feeds, created)
    return *unpack(feeds, rows(files["series.jsonl"]), created), metrics


def prepare(data, source, created, commit, previous=None):
    values, accounts, permitted = inventory(source)
    approval = values["files"]["accounts.jsonl"]
    if stream().partition == "public":
        require(approval == sha(os.getenv("UNIRANK_SOCIAL_APPROVAL")), "unapproved account inventory")
    videos, series, metrics = media_inventory(source, approval, accounts, created)
    metrics["schools_total"] = values["schools_total"]
    schools, summary = project(accounts, videos, series, metrics, created, permitted=permitted)
    old, sequence = {}, 1
    if previous:
        packet = path(data, "exchange/outgoing/" + sha(previous))
        prior = Batch.read(packet, previous)
        require(all(getattr(prior, k) == v for k, v in asdict(stream()).items())
                and utc(created) > utc(prior.created), "invalid base")
        old = checked(path(packet, "payload/index.json"), prior.version)["schools"]
        sequence = prior.last + 1
    hashes = {qid: digest(encode(s)) for qid, s in schools.items()}
    index = encode(dict(schema=stream().contract, scope=stream().partition, base=previous, schools=hashes, status=summary))
    delta = {qid: schools[qid] for qid in hashes if hashes[qid] != old.get(qid)}
    with tempfile.TemporaryDirectory(dir=directory(data)) as tmp:
        stage = Path(tmp)
        publish(stage / "index.json", index)
        publish(stage / "delta.json", encode(delta))
        return freeze(data, stage, ["index.json", "delta.json"], **asdict(stream()), version=digest(index),
                      commit=commit, upstream=approval, created=created, first=sequence, last=sequence,
                      rows=len(delta), withdrawal=0)


def seal(data, transport, batch_id):
    source = path(transport, "exchange/incoming/" + sha(batch_id))
    batch = Batch.read(source, batch_id)
    require(all(getattr(batch, k) == v for k, v in asdict(stream()).items()), "wrong stream")
    require([f.name for f in batch.files] == ["delta.json", "index.json"], "unexpected inventory")
    batch.check(source / "payload")
    target = path(data, "exchange/incoming/" + batch_id)
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=directory(target.parent)) as tmp:
            stage = Path(tmp) / "packet"
            batch.copy(source / "payload", stage / "payload")
            publish(stage / "batch.json", batch.raw)
            stage.rename(target)
            sync(target.parent)
    Batch.read(target, batch_id).check(target / "payload")


def permissions(schools):
    for qid, school in schools.items():
        for kind in ("accounts", "series", "videos"):
            for item in school[kind]:
                key = (qid, kind, item["platform"], item["account_id"], item.get("id"), item.get("part"),
                       item.get("cid"), item.get("embeddable"), item.get("thumbnail_url"), item.get("source_kind"))
                yield key, utc(item["expires_at"]).timestamp()


class SocialReceiver(Receiver):
    def __init__(self, data, root):
        super().__init__(data, root, stream(), self.verify)
        self.public = directory(path(root, "public"))

    @property
    def pointer(self):
        return self.public / "current.json"

    def _read_pointer(self):
        if not os.path.lexists(self.pointer):
            return None
        raw = regular(self.pointer).read_bytes()
        current = sha(json.loads(raw)["batch"])
        require(raw == self.pointer_data(current), "wrong active version")
        return current

    def pointer_data(self, current):
        index = regular(path(self.releases, sha(current) + "/index.json")).read_bytes()
        return encode(dict(batch=current, version=digest(index)))

    def _write_pointer(self, current):
        publish(self.pointer, self.pointer_data(current))

    def index(self, batch):
        return checked(path(self.releases, batch.id + "/index.json"), batch.version)

    def objects(self, index):
        return {qid: checked(path(self.public, "objects/" + sha(h)), h) for qid, h in index["schools"].items()}

    def verify(self, folder, batch):
        require([f.name for f in batch.files] == ["delta.json", "index.json"]
                and batch.first == batch.last and batch.withdrawal == 0
                and utc(batch.created).timestamp() <= time.time(), "invalid social batch")
        index = checked(folder / "index.json", batch.version)
        require(set(index) == {"schema", "scope", "base", "schools", "status"} and index["scope"] == self.stream.partition
                and index["schema"] == self.stream.contract, "invalid index")
        delta = checked(folder / "delta.json", batch.files[0].sha256)
        prior = {}
        if index["base"]:
            previous = path(self.releases, sha(index["base"]) + "/index.json")
            prior = json.loads(regular(previous).read_bytes())["schools"]
        require(set(delta) == {qid for qid, h in index["schools"].items() if prior.get(qid) != h},
                "wrong change set")
        schools = {}
        for qid, h in index["schools"].items():
            target = path(self.public, "objects/" + sha(h))
            if qid in delta:
                require(digest(encode(delta[qid])) == h, "invalid object")
                schools[qid] = delta[qid]
            else:
                schools[qid] = checked(target, h)
        validate(schools, index["status"], batch.created)
        for qid, item in delta.items():
            publish(path(self.public, "objects/" + index["schools"][qid]), encode(item))
        publish(path(self.public, "indexes/" + batch.version), encode(index))
        return Review(len(delta))

    def _install(self, db, packet, batch, name):
        if self.stream.partition == "public":
            require(batch.upstream == sha(os.getenv("UNIRANK_SOCIAL_APPROVAL")), "unapproved account inventory")
        base = checked(path(packet, "payload/index.json"), batch.version)["base"]
        previous = db.execute("SELECT name FROM inbox WHERE seq=?", (batch.first - 1,)).fetchone()
        require(base == (previous[0] if previous else None), "unrelated change set")
        if previous:
            old = self._stored(db, base)
            self.index(old)
            require(utc(batch.created) > utc(old.created), "old change set")
        super()._install(db, packet, batch, name)

    def switch(self, batch_id, expected, epoch, *, rollback=False):
        state = self.state()
        require(state.epoch == epoch and state.current in (expected, batch_id), "unexpected current release")
        if not rollback:
            self.receive(batch_id, epoch)
        with self.transaction() as (db, ready):
            require(ready == state or (ready.epoch == epoch and ready.revision == state.revision
                    and ready.sequence == state.sequence + 1), "concurrent activation")
            batch = self._stored(db, batch_id)
            if not rollback and self.stream.partition == "public":
                require(batch.upstream == sha(os.getenv("UNIRANK_SOCIAL_APPROVAL")), "approval changed")
            if rollback:
                latest = db.execute("SELECT name FROM inbox WHERE seq=?", (ready.sequence,)).fetchone()[0]
                allowed = dict(permissions(self.objects(self.index(self._stored(db, latest)))))
                target = permissions(self.objects(self.index(batch)))
                require(all(expiry <= allowed.get(key, 0) for key, expiry in target), "rollback revives withdrawn data")
            self.verify(path(self.releases, batch_id), batch)
            before = self.index(self._stored(db, state.current))["schools"] if state.current else {}
            after = self.index(batch)["schools"]
        applied = self.activate(batch_id, ready, rollback=rollback)
        changes = Counter("updated" if qid in before else "added" for qid in after if before.get(qid) != after[qid])
        return applied, changes


def emit(kind, key, **fields):
    if outbox.enabled():
        outbox.enqueue(event("social-media", kind, key, **fields))


@contextmanager
def monitor(key):
    stop = threading.Event()

    def heartbeat():
        while True:
            now = int(time.time())
            emit("heartbeat", now, at=now, active=1, backlog=0)
            if stop.wait(30):
                return

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    ok = False
    try:
        yield
        ok = True
    finally:
        stop.set()
        thread.join()
        emit("task", f"{key}:{ok}", ok=ok)
        now = int(time.time())
        emit("heartbeat", now, at=now, active=0, backlog=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exchange", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("compare").add_argument("source", type=Path)
    build = commands.add_parser("prepare")
    build.add_argument("source", type=Path)
    build.add_argument("created")
    build.add_argument("commit")
    build.add_argument("--previous")
    for action in ("transfer", "seal", "send-ack", "confirm"):
        send = commands.add_parser(action)
        send.add_argument("transport", type=Path)
        send.add_argument("batch")
    for action in ("init", "install", "rollback"):
        sub = commands.add_parser(action)
        sub.add_argument("root", type=Path)
        if action != "init":
            sub.add_argument("batch")
            sub.add_argument("expected")
            sub.add_argument("--epoch", type=int, default=1)
    args = parser.parse_args()
    if args.action == "compare":
        print(json.dumps(compare(args.source)))
        return
    if args.action == "init":
        SocialReceiver(args.exchange, args.root).initialize("social-media")
        return
    key = args.action + ":" + (args.created if args.action == "prepare" else sha(args.batch))
    with monitor(key):
        if args.action == "prepare":
            batch = prepare(args.exchange, args.source, args.created, args.commit, args.previous)
            print(json.dumps(dict(batch=batch.id, changed=batch.rows, sequence=batch.last)))
        elif args.action == "transfer":
            transfer(args.exchange, Peer(args.transport / "ssh_config"), args.batch)
        elif args.action == "seal":
            seal(args.exchange, args.transport, args.batch)
        elif args.action == "send-ack":
            Peer(args.transport / "ssh_config").send_ack(args.exchange, args.batch)
        elif args.action == "confirm":
            file = path(args.transport, "exchange/incoming/" + args.batch + ".json")
            acknowledge(args.exchange, args.batch, regular(file).read_bytes())
        else:
            receiver = SocialReceiver(args.exchange, args.root)
            expected = None if args.expected == "empty" else sha(args.expected)
            state, changes = receiver.switch(args.batch, expected, args.epoch, rollback=args.action == "rollback")
            if args.action == "install":
                for action, count in changes.items():
                    emit("output", f"{key}:{action}", action=action, count=count)
            print(json.dumps(dict(batch=state.current, sequence=state.sequence, revision=state.revision)))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Social media release rejected") from None

"""Publish a reviewed site snapshot through the existing content-addressed exchange."""
import argparse
import json
import os
import re
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path

from backend.pipelines.publication import alumni
from infra.exchange.bundle import (File, digest, directory, encode, freeze, path, publish,
                                   regular, require, sha)
from infra.exchange.receiver import Receiver, Review, Stream

STREAM = Stream("site", "snapshot", "publication", "unirank-site-v1")
ROOT = Path(__file__).resolve().parents[3]


def isolated():
    test = os.getenv("UNIRANK_ISOLATED_TEST") == "1"
    require(not os.getenv("CF_PAGES"), "use a separate publication host")
    return test


def restricted(media):
    """Derive the internal deny list from the reviewed edition before selecting any subset."""
    require(media.is_dir() and media.absolute() == media.resolve(), "invalid media directory")
    blocked = set()
    albums = path(media, "campus")
    require(albums.is_dir(), "missing campus records")
    for file in sorted(albums.glob("*.json")):
        album = json.loads(regular(file).read_bytes())
        require(album["release"] == media.name and album["id"] == file.stem, "wrong album")
        for item in album["photos"]:
            if item.get("rightsStatus") != "licensed" or not item.get("credits"):
                blocked.add(sha(item["hash"]))
    images = json.loads(regular(path(media, "manifest.json")).read_bytes())
    require(images["release"] == media.name, "wrong media manifest")
    for entry in images["universities"].values():
        for key in ("hero", "logo"):
            asset = entry.get(key)
            if asset and asset.get("license") == "All rights reserved":
                blocked.add(sha(asset["sha256"]))
    return sorted(blocked)


def decision(file, *, inspect=False):
    raw = regular(file).read_bytes()
    if not isolated():
        require(digest(raw) == sha(os.getenv("UNIRANK_SITE_APPROVAL")), "untrusted publication decision")
    data = json.loads(raw)
    require(data["version"] == 1 and data["scope"] == ("isolated" if isolated() else "public"),
            "incorrect site scope")
    if not isolated():
        require(data["review"] == data["rights"] == "approved", "missing authorization")
        if not inspect:
            sha(data["siteVersion"])
    for key in ("catalog", "sample"):
        require(re.fullmatch(key + r"-[0-9]{8}T[0-9]{6}Z", data[key]), "invalid edition")
    floor = data["withdrawalWatermark"]
    require(type(floor) is int and 0 <= floor < 2**53, "invalid withdrawal watermark")
    if "frozen" in data:
        require(isinstance(data["frozen"], dict) and "catalog" in data["frozen"], "missing frozen catalog")
    if isolated():
        data.setdefault("restricted", [])
    for key in ("withdrawn", "restricted"):
        denied = data[key]
        require(isinstance(denied, list) and len({sha(item) for item in denied}) == len(denied),
                "invalid denial list")
    return data, digest(raw)


def manifest(data, files, *, inspect=False):
    denied = set(data["withdrawn"]) | set(data["restricted"])
    require(files and all(0 < f.size <= 64 * 1024**2 and f.sha256 not in denied for f in files),
            "withdrawn or oversized member")
    keys = ["scope", "catalog", "sample", "withdrawalWatermark", "withdrawn"]
    if not isolated() or data["restricted"]:
        keys.append("restricted")
    if not isolated():
        keys.extend(["rights", "review"])
    raw = encode(dict(schema=1, files=[asdict(item) for item in files], **{k: data[k] for k in keys}))
    if not inspect and (not isolated() or "siteVersion" in data):
        require(digest(raw) == sha(data["siteVersion"]), "unapproved snapshot")
    return raw


def prepare(source, data_root, approval, sequence=None, commit=None, created=None):
    inspect = sequence is None
    data, upstream = decision(approval, inspect=inspect)
    require(source.is_dir() and source.absolute() == source.resolve(), "invalid source")
    source = source.resolve()
    with tempfile.TemporaryDirectory(dir=directory(data_root)) as tmp:
        stage = Path(tmp)
        if "alumni" in data:
            require("frozen" not in data, "ambiguous site source")
            alumni.stage_snapshot(source, stage, approval, data)
        else:
            if "frozen" not in data:
                subprocess.run(["node", ROOT / "validate-publication.mjs", source], cwd=ROOT, check=True)
            subprocess.run(["node", Path(__file__).with_name("site-project.mjs"), stage.resolve()], cwd=source,
                           input=encode(data), check=True)
        names = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
        files = [File.inspect(stage, name) for name in names]
        raw = manifest(data, files, inspect=inspect)
        if inspect:
            return digest(raw)
        publish(stage / "manifest.json", raw)
        return freeze(data_root, stage, ["manifest.json", *names], **asdict(STREAM), version=digest(raw),
                      commit=commit, upstream=upstream, created=created, first=sequence, last=sequence,
                      rows=len(names), withdrawal=data["withdrawalWatermark"])


class SiteReceiver(Receiver):
    def __init__(self, data, root, approval=None):
        self.approval = approval
        super().__init__(data, root, STREAM, self.verify)

    @property
    def pointer(self):
        return self.root / "current.json"

    def _read_pointer(self):
        if not os.path.lexists(self.pointer):
            return None
        raw = regular(self.pointer).read_bytes()
        version = sha(json.loads(raw)["version"])
        require(raw == encode(dict(version=version)), "invalid site pointer")
        return version

    def _write_pointer(self, current):
        publish(self.pointer, encode(dict(version=current)))

    def verify(self, folder, batch):
        data, upstream = decision(self.approval)
        require(batch.upstream == upstream and batch.withdrawal == data["withdrawalWatermark"]
                and batch.first == batch.last, "wrong publication decision")
        items = [f for f in batch.files if f.name != "manifest.json"]
        raw = manifest(data, items)
        require(regular(path(folder, "manifest.json")).read_bytes() == raw and digest(raw) == batch.version,
                "manifest mismatch")
        for key, name in (("catalog", "catalog"), ("sample", "release")):
            pointer = regular(path(folder, f"src/data/{name}.json"))
            require(json.loads(pointer.read_bytes()) == {"release": data[key]}, "wrong release pointer")
        require(("alumni" in data) == any(item.name == alumni.INDEX for item in items),
                "unexpected alumni partition")
        if "alumni" in data:
            require(regular(path(folder, alumni.INDEX)).read_bytes() == alumni.project(folder, data),
                    "wrong alumni projection")
        return Review(len(items))

    def _install(self, db, packet, batch, name):
        after, _ = decision(self.approval)
        if "alumni" in after:
            current = self._read_pointer()
            require(current and current == after["alumni"]["baseVersion"], "stale alumni base")
            active = self._stored(db, current)
            alumni.check_base(path(self.releases, current), self.approval, after,
                              [item for item in batch.files if item.name != "manifest.json"],
                              upstream=active.upstream)
        previous = db.execute("SELECT name FROM inbox WHERE seq<? ORDER BY seq DESC LIMIT 1",
                              (batch.last,)).fetchone()
        if previous:
            old = self._stored(db, previous[0])
            raw = regular(path(self.releases, old.version + "/manifest.json")).read_bytes()
            require(digest(raw) == old.version, "damaged withdrawal history")
            before = json.loads(raw)
            old_set, new_set = set(before["withdrawn"]), set(after["withdrawn"])
            changed = old_set != new_set or set(before.get("restricted", [])) != set(after["restricted"])
            require(before["scope"] == after["scope"] and old_set <= new_set and
                    (not changed or old.withdrawal < batch.withdrawal), "withdrawal regression")
        super()._install(db, packet, batch, name)

    def switch(self, batch_id, epoch, expected, *, rollback=False):
        state = self.state()
        require(state.epoch == epoch and state.current == expected, "unexpected active snapshot")
        data, _ = decision(self.approval)
        if not rollback:
            self.receive(batch_id, epoch, reconcile=self.verify)
        with self.transaction() as (db, ready):
            row = db.execute("SELECT name FROM inbox WHERE id=?", (sha(batch_id),)).fetchone()
            require(row and ready.epoch == epoch and ready.current ==
                    (None if ready.withdrawal > state.withdrawal else expected), "concurrent activation")
            batch = self._stored(db, row[0])
            require(batch.id == batch_id and batch.withdrawal == data["withdrawalWatermark"],
                    "wrong snapshot")
            self.verify(path(self.releases, batch.version), batch)
        return self.activate(batch.version, ready, rollback=rollback)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="exchange root")
    cmd = parser.add_subparsers(dest="action", required=True)
    inspect = cmd.add_parser("inspect")
    inspect.add_argument("source", type=Path)
    inspect.add_argument("approval", type=Path)
    build = cmd.add_parser("prepare")
    build.add_argument("source", type=Path, help="publication root or frozen public directory")
    build.add_argument("approval", type=Path)
    build.add_argument("sequence", type=int)
    build.add_argument("commit")
    build.add_argument("created", help="immutable ISO timestamp with timezone")
    for action in ("init", "install", "rollback"):
        sub = cmd.add_parser(action)
        sub.add_argument("site", type=Path)
        if action == "init":
            sub.add_argument("floor", type=int)
        else:
            sub.add_argument("approval", type=Path)
            sub.add_argument("batch")
            sub.add_argument("epoch", type=int)
            sub.add_argument("expected", help="active version or empty")
    args = parser.parse_args()
    if args.action == "inspect":
        print(prepare(args.source, args.data, args.approval))
    elif args.action == "prepare":
        batch = prepare(args.source, args.data, args.approval, args.sequence, args.commit, args.created)
        print(json.dumps(dict(batch=batch.id, version=batch.version, files=batch.rows)))
    elif args.action == "init":
        SiteReceiver(args.data, args.site).initialize("site", withdrawal=args.floor)
    else:
        receiver = SiteReceiver(args.data, args.site, args.approval)
        state = receiver.switch(args.batch, args.epoch, None if args.expected == "empty" else sha(args.expected),
                                rollback=args.action == "rollback")
        print(json.dumps(dict(version=state.current, sequence=state.sequence, revision=state.revision)))


if __name__ == "__main__":
    main()

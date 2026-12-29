"""Install only a separately approved roster manifest, preserving all original bytes."""

from pathlib import Path
from types import SimpleNamespace

from backend.ranking.rosters import roster_client as rc

from .bundle import Batch, freeze, path, regular, require, sha
from .receiver import Receiver, Review, Stream


ROSTERS = Stream("rosters", "all", "ranking", "unirank-rosters-v1")


def freeze_rosters(data: Path, source: Path, approved: str, **metadata):
    raw = regular(path(source, "manifest.json")).read_bytes()
    require(rc.digest(raw) == sha(approved), "unexpected roster manifest")
    doc = rc.decode(raw)
    require(doc["schema"] == ROSTERS.contract, "unknown roster format")
    return freeze(data, source, ["manifest.json", *doc["files"]], domain=ROSTERS.domain,
                  partition=ROSTERS.partition, producer=ROSTERS.producer, contract=ROSTERS.contract,
                  version=approved, **metadata)


def roster_receiver(data: Path, root: Path, approved: str):
    def review(stage: Path, batch: Batch):
        require(batch.version == sha(approved), "unapproved roster")
        sandbox = stage.parent.parent
        (sandbox / "current").symlink_to(stage.resolve(), target_is_directory=True)
        bundle = rc.read_bundle(sandbox)
        manifest = bundle[1]
        checksums = {f.name: f.sha256 for f in batch.files}
        require(checksums == {**manifest["files"], "manifest.json": approved}, "roster file mismatch")
        seeds = rc.seed_catalog(bundle)
        ranking = rc.decode(rc.verified(bundle, "inputs/approved.json"))
        items = [SimpleNamespace(qid=row["id"]) for row in ranking["universities"]]
        refresh = rc.eligible_refresh(items, stage / "inputs/approved.json", sandbox)
        require(all(item.qid in seeds for item in refresh), "unknown refresh target")
        return Review(len(seeds))

    return Receiver(data, root, ROSTERS, review)

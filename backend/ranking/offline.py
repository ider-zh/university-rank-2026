"""Private, immutable outputs shared by the pool builder and catalog replay."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.pipelines.graph.seed_pipeline_common import file_sha
from .rosters.build import pack
from .rosters.roster_client import QID, decode, digest, membership, require


@contextmanager
def stage(output: Path):
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / "result"
        folder.mkdir(mode=0o700)
        yield folder
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        folder.rename(output)


def write_rows(path, rows):
    with path.open("wb") as stream:
        for row in rows:
            stream.write(pack(row) + b"\n")


def finish(folder, inputs, ids, counts):
    files = {p.relative_to(folder).as_posix(): file_sha(p) for p in sorted(folder.rglob("*"))
             if p.is_file() and (p.parent == folder or p.suffix in (".parquet", ".csv", ".json"))}
    manifest = dict(inputs=inputs, version=digest(pack(inputs)), counts=counts,
                    qidDigest=membership(ids), files=files, publication_allowed=False)
    (folder / "manifest.json").write_bytes(pack(manifest))


def load_pool(folder):
    raw = (folder / "manifest.json").read_bytes()
    manifest = decode(raw)
    version = manifest["version"]
    require(version == digest(pack(manifest["inputs"])) and manifest["publication_allowed"] is False,
            "changed pool manifest")
    rows = {}
    for name, expected in manifest["files"].items():
        path = (folder / name).resolve(strict=True)
        require(path.is_relative_to(folder.resolve()) and file_sha(path) == expected, "changed pool file")
    require({"candidates.jsonl", "send.json", "lifecycle.jsonl"} <= manifest["files"].keys(), "incomplete files")
    with (folder / "candidates.jsonl").open("rb") as stream:
        for line in stream:
            row = decode(line)
            q = row["qid"]
            require(QID.fullmatch(q) and q not in rows and row["version"] == version, "duplicate or mixed candidate")
            if row["status"] == "send":
                require(row["schedule"][0][1] in ("allow", "future") and row["identity"]["status"] == "eligible",
                        "invalid nomination")
            rows[q] = row
    require(membership(rows) == manifest["qidDigest"] and len(rows) == manifest["counts"]["total"],
            "incomplete pool")
    send = decode((folder / "send.json").read_bytes())
    require(send == sorted(q for q, r in rows.items() if r["status"] == "send")
            and len(send) == manifest["counts"]["send"], "changed send list")
    return digest(raw), rows

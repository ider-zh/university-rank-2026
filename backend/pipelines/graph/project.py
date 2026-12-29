"""Audit one committed Wikidata shard and project local graph evidence."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import duckdb
from .seed_pipeline_common import bind_source, literal, settings, sql


def candidates(output):
    template = Path(__file__).with_name("candidates.sql").read_text()
    return template.replace("'{output}/", literal(output.resolve())[:-1] + "/")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(batch: Path, manifest_sha256: str) -> dict[str, Path]:
    manifest = batch / "manifest.json"
    if checksum(manifest) != manifest_sha256:
        raise ValueError("Changed batch manifest")
    info = json.loads(manifest.read_bytes())
    if not (info["raw_byte_audit_passed"] and info["projection_counts_audit_passed"]):
        raise ValueError("Unaudited shard")
    shard, = info["shards"]
    tables = {}
    for name in ("entities", "statements", "terms", "sitelinks"):
        entry = shard["files"][name]
        path = (batch / entry["file"]).resolve(strict=True)
        if (path.parent != batch.resolve() / name or not re.fullmatch(r"part-[0-9]+\.parquet", path.name)
                or path.stat().st_size != entry["bytes"] or checksum(path) != entry["sha256"]):
            raise ValueError(f"Invalid {name} shard")
        tables[name] = path
    return tables


def project(batch: Path, manifest_sha256: str, classes: Path, output: Path):
    tables = verify(batch, manifest_sha256)
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    with duckdb.connect(config={"threads": 2, "memory_limit": "1GB"}) as db:
        db.execute("set enable_progress_bar=false")
        db.read_json(str(classes.resolve())).create_view("accepted_classes")
        for name, path in tables.items():
            db.read_parquet(str(path)).create_view(name)
        taxonomy = Path(__file__).with_name("taxonomy.sql").read_text()
        db.execute(taxonomy.replace("wd.statements", "statements"))
        db.execute("COPY subclass_edges TO ? (FORMAT PARQUET)", [str(output / "subclass_edges.parquet")])
        db.execute("COPY instance_type_counts TO ? (FORMAT PARQUET)", [str(output / "instance_type_counts.parquet")])
        db.execute(candidates(output))
    report = {"manifest": manifest_sha256, "classes": checksum(classes),
              "files": {p.name: checksum(p) for p in sorted(output.iterdir())}}
    (output / "shard.json").write_text(json.dumps(report, sort_keys=True))


def project_complete(batch, manifest_sha256, classes, output, cli):
    """Use one audited query space for global membership, including cross-shard joins."""
    source = bind_source(batch)
    if source["root_manifest_sha256"] != manifest_sha256:
        raise ValueError("Changed query space")
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    script = settings(output, threads=4, memory="8GB")
    script += f"ATTACH {literal(batch.resolve() / 'query.duckdb')} AS wd (READ_ONLY);\n"
    for table in ("statements", "sitelinks", "terms"):
        script += f"CREATE TEMP VIEW {table} AS SELECT * FROM wd.{table};\n"
    script += f"CREATE TEMP TABLE accepted_classes AS FROM read_json_auto({literal(classes.resolve())});\n"
    sql(cli, output / "candidates.duckdb", script + candidates(output), output / "execution")
    report = {"manifest": manifest_sha256, "classes": checksum(classes), "cli": checksum(cli),
              "files": {p.name: checksum(p) for p in sorted(output.glob("*.parquet"))}}
    (output / "candidates.json").write_text(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("manifest_sha256")
    parser.add_argument("classes", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--complete-with", type=Path, help="DuckDB CLI for a complete audited query space")
    args = vars(parser.parse_args())
    cli = args.pop("complete_with")
    if cli:
        project_complete(**args, cli=cli)
    else:
        project(**args)

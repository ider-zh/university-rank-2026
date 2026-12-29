"""Run read-only on 229. Emit a narrowly scoped structured projection to stdout."""
import hashlib
import json
from pathlib import Path
import os

ROOT = Path(os.environ["UNIRANK_WIKIDATA_ROOT"]) / ("full-20261026")
MANIFEST = "fbc82b886a32c567af2f2d8b87a17fbd45055d7dc13568110ebd1a3e39da33e9"
AUDIT = "1c72499d820416c8821e5d9f915b25f9fa1949c4ce358d57143c7e1efca61a2b"
# Entity locations in this audited snapshot only, never inferred from numeric QID.
PARTS = {"Q13371": 1718, "Q16952": 2148, "Q49108": 1718, "Q16955": 430, "Q7842": 2577,
         "Q49113": 0, "Q2502602": 441, "Q1970502": 1298}
TARGETS = {"Q49113", "Q2502602", "Q1970502"}


def checked(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("unrecognized snapshot metadata")
    return json.loads(raw)


DECEMBER = Path(os.environ["UNIRANK_WIKIDATA_ROOT"]) / ("full-20261207")
DEC_MANIFEST = "3931926d7c6d5a6dd863c6dd8bd7a83b111ca065986b1485c79a3cc7ebae6af1"
DEC_AUDIT = "dcae8e0a4288b3eb36cf2b8fcdc0d548e28fef8044ebf71e5c8f4bdb94622747"


def export(parts=PARTS, *, december=False):
    import duckdb
    root, version, mh, ah, stamp = (
        (DECEMBER, "20261207", DEC_MANIFEST, DEC_AUDIT, "20261219T005623.186544224Z")
        if december else (ROOT, "20261026", MANIFEST, AUDIT, "20261104T121815.477679738Z"))
    manifest = checked(root / "manifest.json", mh)
    audit = checked(root / f"completion-audit-{stamp}/report.json", ah)
    status = json.loads((root / "status.json").read_text())
    if december and (not TARGETS <= parts.keys() or manifest["publication_allowed"] is not False
                     or status["publication_allowed"] is not False):
        raise ValueError("unexpected projection scope")
    if not (manifest["snapshot_id"] == version and manifest["scan_complete"]
            and manifest["projection_counts_audit_passed"] and manifest["raw_byte_audit_passed"]
            and manifest["source_verification"]["source"]["checksum_verified"]
            and status["scan_complete"] and status["status"] == "complete"
            and audit["scan_complete"] and audit["status"] == "passed"
            and audit["batch_count"] == manifest["batch_count"] == status["completed_batches"]):
        raise ValueError("incomplete snapshot")
    db = duckdb.connect(":memory:", config={"threads": 2, "memory_limit": "2GB"})
    entities = {}
    for qid, part in parts.items():
        base = root / f"batches/part-{part:06d}"
        def query(table, fields, extra=""):
            return db.execute(f"SELECT {fields} FROM read_parquet(?) WHERE entity_id=? {extra}",
                              [str(base / table / "*.parquet"), qid]).fetchall()
        [(revision, digest)] = query("entities", "lastrevid,entity_sha256")
        links = dict(query("sitelinks", "site_key,title", "AND site_key IN ('enwiki','zhwiki','jawiki')"))
        entity = dict(lastrevid=int(revision), entity_sha256=digest, sitelinks=links, part=part)
        entities[qid] = entity
        if qid in TARGETS:
            continue
        statements = query("statements", "property_id,target_entity_id,statement_id,rank,snaktype,"
                           "qualifier_property_count", "AND property_id IN ('P463','P1416') ORDER BY statement_id")
        entity["checked_statements"] = len(statements)
        entity["claims"] = []
        for prop, obj, sid, rank, snaktype, count in statements:
            if obj not in TARGETS or snaktype != "value":
                continue
            qualifiers = {}
            if december:
                [(raw,)] = query("entities", "raw_json")
                doc = json.loads(raw)
                [claim] = [c for c in doc["claims"][prop] if c["id"] == sid]
                qualifiers = claim.get("qualifiers", {})
                if (doc["id"] != qid or claim["rank"] != rank or len(qualifiers) != count
                        or claim["mainsnak"]["datavalue"]["value"]["id"] != obj):
                    raise ValueError("raw statement mismatch")
                entity.setdefault("references", {})[sid] = claim.get("references", [])
            elif count:
                raise ValueError("qualified claim needs individual review")
            entity["claims"].append({"property": prop, "object": obj, "claim_id": sid,
                                     "rank": rank, "qualifiers": qualifiers})
    return dict(snapshot_id=manifest["snapshot_id"], scan_complete=True, publication_allowed=False,
                manifest_sha256=mh, audit_sha256=ah, entities=entities)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--december"]:
        parts = json.loads(Path("pilot/parts-20261207.json").read_text())
        print(json.dumps(export(parts, december=True), sort_keys=True, indent=2))
        sys.exit()
    parts = PARTS if len(sys.argv) == 1 else {**{t: PARTS[t] for t in TARGETS}, **json.loads(Path(sys.argv[1]).read_text())}
    print(json.dumps(export(parts), sort_keys=True, indent=2, ensure_ascii=True))

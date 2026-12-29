"""Verify displayed Chinese text against the externally approved source projection."""
import json
from pathlib import Path
import sys

from content_generate import ROOT, digest
from overview_polish import check_approval
from publication_projection import approved, catalog, require


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT
    release = json.loads((root / "src/data/catalog.json").read_bytes())["release"]
    records = None
    count = 0
    for file in (root / "public/overviews" / release).glob("Q*.json"):
        value = json.loads(file.read_bytes())
        polish = value.get("polish")
        if not polish:
            continue
        if records is None:
            records = approved(ROOT, catalog(ROOT)[0], "polish")
        record = records[file.stem]
        audit = json.loads((root / "reports" / release / "overview-polish" / file.name).read_bytes())
        sources = audit.pop("sources")
        require(audit == record and record["id"] == value["id"], "unconfirmed overview")
        candidate = check_approval(record, sources)
        require(polish["sourceHash"] == digest(sources)
                and polish["status"] == "model-reviewed-not-human-verified"
                and polish["model"] == record["model"] and polish["version"] == record["version"]
                and polish["summary"] == candidate["summary"]["text"]
                and value["paragraphs"]["zh"] == [p["text"] for p in candidate["paragraphs"]],
                "overview differs from approved projection")
        count += 1
    print(f"Verified {count} polished introductions")


if __name__ == "__main__":
    main()

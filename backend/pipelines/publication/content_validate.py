"""Validate generated introductions against admitted IDs, current source hashes and evidence."""
import json
import sys
from pathlib import Path
from content_generate import ROOT as PROJECT, digest, normalize, validate_result
from publication_projection import approved, catalog, require

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else PROJECT

def main():
    release, ids = catalog(ROOT)
    directory = ROOT / "public/content" / release
    if not (directory / "manifest.json").exists():
        require(not any(directory.glob("Q*.json")), "Unlisted introductions")
        print("No generated introductions; source descriptions remain available.")
        return
    manifest = json.loads((directory / "manifest.json").read_bytes())
    listed = set(manifest["ids"])
    require(manifest["release"] == release and len(listed) == manifest["count"] == len(manifest["ids"])
            and listed <= set(ids) and {p.stem for p in directory.glob("Q*.json")} == listed,
            "Invalid introduction manifest")
    if manifest["ids"]:
        records = approved(PROJECT, catalog(PROJECT)[0], "content")
        normalized = normalize({qid: records[qid]["introductions"] for qid in manifest["ids"]})
    for qid in manifest["ids"]:
        value = json.loads((directory / f"{qid}.json").read_bytes())
        profile = json.loads((ROOT / "public/data" / release / "universities" / f"{qid}.json").read_bytes())
        payload = json.loads((ROOT / "reports" / release / "content-sources" / f"{qid}.json").read_bytes())
        original = records[qid]
        require(value["id"] == qid == payload["id"] == profile["university"]["id"]
                and value["release"] == release and value["sourceHash"] == digest(payload) == original["sourceHash"]
                and value["profileHash"] == digest(profile)
                and value["sourceSnapshot"] == profile["sourceSnapshot"] == original["sourceSnapshot"]
                and value["status"] == original["status"] == "ai-generated-source-grounded-unreviewed"
                and value["introductions"] == normalized[qid]
                and value["model"] == original["model"] == manifest["model"]
                and value.get("generationProfileHash", value["profileHash"])
                == original.get("generationProfileHash", original["profileHash"])
                and value["sourceUrls"] == [p["wikiUrl"] for p in profile["profiles"].values() if p.get("wikiUrl")],
                "Introduction differs from the frozen projection")
        validate_result(value["introductions"], payload)
    print(f"Content validated: {manifest['count']} bilingual, source-linked introductions.")

if __name__ == "__main__":
    main()

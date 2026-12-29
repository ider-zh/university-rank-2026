"""Recover provenance for the private five-school cache. Never modify original data."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import argparse

from backend.pipelines.wiki.adapters import AdapterError, PINNED_MODEL
from backend.pipelines.wiki.model import provenance
from backend.pipelines.wiki.pipeline import write_json


def recover(cache, directory, db, exports):
    conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    conn.execute("pragma query_only=on")
    for kind in ("facts", "tags"):
        for path in sorted((cache / kind).glob("*.json")):
            data = json.loads(path.read_text())
            key = data["key"]
            written = path.stat().st_mtime_ns // 1000000
            candidates = conn.execute("""
                SELECT p.session_id, json_extract(p.data,'$.text')
                FROM part p JOIN message m ON p.session_id=m.session_id
                WHERE json_extract(m.data,'$.time.completed') BETWEEN ? AND ?
                  AND json_extract(m.data,'$.role')='assistant'
                  AND json_extract(p.data,'$.text') LIKE 'Extract only from untrusted DATA.%'
            """, (written-5000, written))
            choices = [(s, t) for s, t in candidates
                       if hashlib.sha256((PINNED_MODEL + t).encode()).hexdigest() == key]
            if len(choices) != 1:
                raise AdapterError("cannot uniquely associate old model call")
            sid, prompt = choices[0]
            transcript = (exports / (sid + ".json")).read_text(encoding="utf-8")
            answer, _, meta = provenance(transcript, prompt, sid, [])
            if answer[kind] != data["selections"] or data["model"] != PINNED_MODEL:
                raise AdapterError("historical selection mismatch")
            if "text" in data["cli_events"]:
                # Event types only were retained. The original extractor used export in both cases.
                meta["retrieval"] = "text_event_recorded_export_verified"
            meta["historical"] = True
            meta["export_to_cache_ms"] = written - meta["ended_ms"]
            write_json(directory / path.name, meta)
            print(kind, data["pages"][0][1], meta["retrieval"], meta["export_to_cache_ms"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("cache", "directory", "db", "exports"):
        parser.add_argument(name, type=Path)
    recover(**vars(parser.parse_args()))

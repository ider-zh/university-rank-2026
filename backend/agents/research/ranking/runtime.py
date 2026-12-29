"""Read-only inspection of prior tool receipts."""

import json
import sqlite3
from contextlib import closing

from ..budget_review import skill_trace
from backend.ranking.rosters.roster_client import require


def completed_tools(job):
    """Read tool results only. Never store model reasoning or infer success from an exit code."""
    url = (job / "home/.local/share/opencode/opencode.db").resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        require(db.execute("SELECT count(*) FROM session").fetchone() == (1,), "extra local session")
        parts = [
            json.loads(row[0])
            for row in db.execute(
                """SELECT p.data FROM part p JOIN message m ON m.id=p.message_id
               WHERE json_extract(m.data,'$.role')='assistant' AND json_extract(p.data,'$.type')='tool'
               ORDER BY m.time_created,m.rowid,p.rowid"""
            )
        ]
    trace = skill_trace(parts)
    names = [p["tool"] for p in parts]
    require(all(t in {"skill", "research_fetch"} for t in names), "unexpected tool")
    access = [p["state"] for p in parts if p["tool"] == "research_fetch"]
    if access:
        require(
            len(access) == 1
            and access[0]["input"] == {"qid": job.name}
            and access[0]["status"] == "completed"
            and names[-1] == "research_fetch",
            "unexpected packet read",
        )
    return trace, names

"""Receive scoped, reviewed evidence without model dispatch."""
import json
from pathlib import Path

from .store import digest
from .tools import Fault, Registry


def admission(row):
    """Adapter for the existing exact QID data. Preserve dimensions and suppressions."""
    if (row["qid_status"] != "exact-name" or not row["qid"] or row["conflict"]
            or row["score_status"] != "numeric" or row["line_type"] != "投档线"):
        return None
    dimensions = ("province", "campus", "batch", "subject_category", "subject_requirement",
                  "special_group", "admission_type", "line_type")
    scope = json.dumps([row[k] for k in dimensions], ensure_ascii=False)
    return dict(qid=row["qid"], name=row["school_name_raw"], metric="admission_cutoff",
                year=row["statistics_year"], value=str(row["score_min"]), unit="分", scope=scope,
                evidence=dict(url=row["source_url"], sha256=row["source_sha256"],
                              pages=[row["source_page"]], locator=f"表格行{row['source_row']}"))


def ingest(store, path: Path, batch, role, gaokao=False, qid=None):
    data = path.read_bytes()
    spec = dict(role=role, batch=batch, document=digest(data), gaokao=gaokao, filter=qid)
    key, token, prior = store.claim(spec)
    if prior:
        store.project()
        return dict(prior, reused=True)
    tools = Registry(role, receive=store.receive)
    counts, ids = {}, set()
    try:
        with store.write():
            for line in data.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if qid and row.get("qid") != qid:
                    continue
                if gaokao:
                    row = admission(row)
                    if row is None:
                        continue
                receipt = tools.call("receive", row, role)
                status = receipt["status"]
                if receipt["fact_id"]:
                    ids.add(receipt["fact_id"])
                counts[status] = counts.get(status, 0) + 1
            completed = store.finish(key, token, dict(state="received", counts=counts, candidates=ids))
    except (Fault, KeyError, TypeError, ValueError, AttributeError) as error:
        if isinstance(error, Fault) and str(error) == "lease-lost":
            raise
        completed = store.finish(key, token, dict(state="error", reason="invalid-input"))
    store.project()
    return dict(completed, reused=False)

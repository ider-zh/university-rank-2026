"""Project only the approved school identifiers and names from item 95."""
import csv
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import unquote

def roster(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != "3616b8c8ee478f9f32175b83b280d8abe48e171b3fc67a0e5118536fcc9dc8fd":
        raise ValueError("item 95 CSV differs from reviewed input")
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [dict(qid=r["现有 ID"], name=r["校名（中）"], school=r["校名（英）"], country=r["国家"],
                     title=unquote(r["百科链接"].split("/wiki/")[1]).replace("_", " "), cohort="item95")
                for r in csv.DictReader(f)]
    if len({r["qid"] for r in rows}) != 30:
        raise ValueError("expected 30 distinct schools")
    school = "Beijing University of Posts and Telecommunications"
    return rows + [dict(qid="Q4881210", name="北京邮电大学", school=school,
                        country="CN", title=school, cohort="control")]


if __name__ == "__main__":
    Path("pilot/roster.json").write_text(json.dumps(roster(Path(sys.argv[1])), indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8")

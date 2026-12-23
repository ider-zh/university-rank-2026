"""Read-only query layer over the province-line index.

Every value that the source did not publish stays `None` and keeps its status
string; nothing is coerced to zero, and no school line is ever substituted for a
missing major line.
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Any, Iterable

ROW_COLUMNS = (
    "kind", "major_form", "school_id", "qid", "school_title", "school_province",
    "campus", "campus_text", "admission_province_id", "admission_province", "year",
    "batch_id", "batch_name", "subject_category", "admission_type",
    "special_group", "group_name", "group_subject",
    "group_subject_codes", "group_first_subject_code",
    "major_code", "major_name", "major_spe_id", "major_special_id",
    "major_subject", "major_subject_codes", "major_first_subject_code",
    "level2_name", "level3_name", "line_type",
    "score_min", "score_min_status", "score_min_display",
    "rank_min", "rank_min_status", "rank_min_display",
    "plan_count", "plan_count_status",
    "score_max", "score_max_status", "score_average", "score_average_status",
    "score_proscore", "score_proscore_status", "diff", "diff_status",
    "source_record_id", "dedup_key", "match_key", "compare_key",
)

PROVINCES = {
    11: "北京", 12: "天津", 13: "河北", 14: "山西", 15: "内蒙古",
    21: "辽宁", 22: "吉林", 23: "黑龙江", 31: "上海", 32: "江苏",
    33: "浙江", 34: "安徽", 35: "福建", 36: "江西", 37: "山东",
    41: "河南", 42: "湖北", 43: "湖南", 44: "广东", 45: "广西",
    46: "海南", 50: "重庆", 51: "四川", 52: "贵州", 53: "云南",
    54: "西藏", 61: "陕西", 62: "甘肃", 63: "青海", 64: "宁夏", 65: "新疆",
}


def _num(v):
    """Keep the source value; only strip a redundant .0 from integral floats."""
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _shape(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    return {
        "kind": d["kind"],
        "major_form": d["major_form"],
        "school": {
            "id": d["school_id"],
            "qid": d["qid"],
            "title": d["school_title"],
            "province": d["school_province"],
            "campus": d["campus"],
            "campus_text": d["campus_text"],
        },
        "admission": {
            "province_id": d["admission_province_id"],
            "province": d["admission_province"],
            "year": d["year"],
            "batch_id": d["batch_id"],
            "batch_name": d["batch_name"],
            "subject_category": d["subject_category"],
            "admission_type": d["admission_type"],
            "group": d["special_group"],
            "group_name": d["group_name"],
            "group_subject": d["group_subject"],
            "group_subject_codes": d["group_subject_codes"],
            "group_first_subject_code": d["group_first_subject_code"],
        },
        "major": {
            "code": d["major_code"],
            "name": d["major_name"],
            "spe_id": d["major_spe_id"],
            "special_id": d["major_special_id"],
            "subject": d["major_subject"],
            "subject_codes": d["major_subject_codes"],
            "first_subject_code": d["major_first_subject_code"],
            "level2_name": d["level2_name"],
            "level3_name": d["level3_name"],
        } if d["kind"] == "major" else None,
        "line_type": d["line_type"],
        "score_min": {"value": _num(d["score_min"]), "status": d["score_min_status"], "display": d["score_min_display"]},
        "rank_min": {"value": _num(d["rank_min"]), "status": d["rank_min_status"], "display": d["rank_min_display"]},
        "plan_count": {"value": _num(d["plan_count"]), "status": d["plan_count_status"]},
        "score_max": {"value": _num(d["score_max"]), "status": d["score_max_status"]},
        "score_average": {"value": _num(d["score_average"]), "status": d["score_average_status"]},
        "score_proscore": {"value": _num(d["score_proscore"]), "status": d["score_proscore_status"]},
        "diff": {"value": _num(d["diff"]), "status": d["diff_status"]},
        "source_record_id": d["source_record_id"],
        "match_key": d["match_key"],
        "compare_key": d["compare_key"],
    }


class Store:
    def __init__(self, db_path: str):
        if not os.path.exists(db_path):
            raise FileNotFoundError(db_path)
        self.path = db_path
        self.con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        self.con.row_factory = sqlite3.Row

    # ---------- scope helpers ----------
    def _where(self, filters: dict[str, Any], allowed: Iterable[str]) -> tuple[str, list[Any]]:
        clauses, params = [], []
        for key in allowed:
            val = filters.get(key)
            if val is None or val == "":
                continue
            col = {"qid": "qid", "school_id": "school_id", "province": "admission_province_id",
                   "year": "year", "batch": "batch_name", "subject": "subject_category",
                   "admission_type": "admission_type", "group": "special_group",
                   "major_code": "major_code", "major_name": "major_name",
                   "kind": "kind", "major_form": "major_form"}[key]
            if key == "major_name":
                clauses.append(f"{col} = ?")
            elif key == "year":
                clauses.append(f"{col} = ?")
            else:
                clauses.append(f"{col} = ?")
            params.append(val)
        return (" AND ".join(clauses) if clauses else "1=1"), params

    def meta(self) -> dict:
        row = self.con.execute("SELECT value FROM meta WHERE key='report'").fetchone()
        report = json.loads(row[0]) if row else {}
        return {
            "batch": os.path.basename(report.get("batch_dir") or ""),
            "year": 2026,
            "lines": self.con.execute("SELECT count(*) FROM line").fetchone()[0],
            "partitions": self.con.execute("SELECT count(*) FROM partition").fetchone()[0],
            "qid_mapped_schools": self.con.execute(
                "SELECT count(DISTINCT school_id) FROM line WHERE qid IS NOT NULL").fetchone()[0],
            "source": "gaokao.cn (第三方聚合录取线，非省级考试院投档线)",
        }

    def provinces(self) -> list[dict]:
        rows = self.con.execute(
            "SELECT admission_province_id AS id, admission_province AS name, "
            "sum(kind='school') AS school, sum(kind='group') AS grp, sum(kind='major') AS major, "
            "count(DISTINCT school_id) AS schools "
            "FROM line GROUP BY admission_province_id ORDER BY admission_province_id"
        ).fetchall()
        return [dict(r) for r in rows]

    def schools(self, province: int | None, q: str | None, limit: int = 50) -> list[dict]:
        sql = ("SELECT school_id AS id, max(school_title) AS title, "
               "sum(kind IN ('school','group')) AS school_lines, sum(kind='major') AS major_lines, "
               "count(DISTINCT year) AS years, max(qid) AS qid "
               "FROM line WHERE 1=1")
        params: list[Any] = []
        if province:
            sql += " AND admission_province_id = ?"
            params.append(province)
        if q:
            sql += " AND school_title LIKE ?"
            params.append(f"%{q}%")
        sql += " GROUP BY school_id ORDER BY major_lines DESC, school_id LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self.con.execute(sql, params).fetchall()]

    def lines(self, filters: dict, kind: str | None, limit: int, offset: int,
              kinds: tuple[str, ...] | None = None) -> dict:
        allowed = ("qid", "school_id", "province", "year", "batch", "subject",
                   "admission_type", "group", "major_code", "major_name", "major_form")
        where, params = self._where(filters, allowed)
        if kind:
            where += " AND kind = ?"
            params.append(kind)
        elif kinds:
            where += f" AND kind IN ({','.join('?' * len(kinds))})"
            params.extend(kinds)
        total = self.con.execute(f"SELECT count(*) FROM line WHERE {where}", params).fetchone()[0]
        sql = (f"SELECT {','.join(ROW_COLUMNS)} FROM line WHERE {where} "
               "ORDER BY admission_province_id, school_id, kind, "
               "coalesce(special_group,''), coalesce(major_code,''), id LIMIT ? OFFSET ?")
        rows = [ _shape(r) for r in self.con.execute(sql, params + [limit, offset]).fetchall() ]
        return {"rows": rows, "count": len(rows), "total": total,
                "truncated": offset + len(rows) < total}

    def school_lines(self, filters: dict, limit: int = 200, offset: int = 0) -> dict:
        # School page never returns major rows: a missing major line must not look
        # like a school line.
        return self.lines(filters, None, limit, offset, kinds=("school", "group"))

    def major_lines(self, filters: dict, limit: int = 200, offset: int = 0) -> dict:
        return self.lines(filters, "major", limit, offset)

    def coverage(self, school_id: int | None, qid: str | None) -> dict:
        where, params = ("school_id = ?", [school_id]) if school_id else ("qid = ?", [qid])
        rows = self.con.execute(
            f"SELECT admission_province_id AS province_id, max(admission_province) AS province, "
            f"sum(kind IN ('school','group')) AS school_lines, sum(kind='major') AS major_lines, "
            f"min(year) AS first_year, max(year) AS last_year "
            f"FROM line WHERE {where} GROUP BY admission_province_id ORDER BY admission_province_id",
            params).fetchall()
        return {"school_id": school_id, "qid": qid, "provinces": [dict(r) for r in rows]}

    def trend(self, filters: dict, series_by: str = "compare_key") -> dict:
        """Return only years that actually exist; gaps are reported, never interpolated."""
        allowed = ("qid", "school_id", "province", "batch", "subject", "admission_type",
                   "group", "major_code", "major_name", "kind", "major_form")
        where, params = self._where(filters, allowed)
        col = "compare_key" if series_by == "compare_key" else "match_key"
        rows = self.con.execute(
            f"SELECT {col} AS series_key, year, score_min, score_min_status, rank_min, "
            f"rank_min_status, batch_name, subject_category, admission_type, special_group, "
            f"major_code, major_name, kind FROM line WHERE {where} ORDER BY series_key, year",
            params).fetchall()
        series: dict[str, dict] = {}
        for r in rows:
            key = r["series_key"]
            s = series.setdefault(key, {"series_key": key, "kind": r["kind"], "points": {},
                                        "batch_name": r["batch_name"],
                                        "subject_category": r["subject_category"],
                                        "admission_type": r["admission_type"],
                                        "special_group": r["special_group"],
                                        "major_code": r["major_code"],
                                        "major_name": r["major_name"]})
            s["points"][str(r["year"])] = {
                "score_min": r["score_min"], "score_min_status": r["score_min_status"],
                "rank_min": r["rank_min"], "rank_min_status": r["rank_min_status"],
            }
        out = []
        for s in series.values():
            years = sorted(int(y) for y in s["points"])
            gaps = [y for y in range(years[0], years[-1] + 1) if str(y) not in s["points"]]
            s["years"] = years
            s["gaps"] = gaps
            s["interpolated"] = False
            s["comparable"] = len(years) >= 2
            out.append(s)
        out.sort(key=lambda s: (-len(s["years"]), s["series_key"]))
        return {"series": out, "count": len(out)}

    def unmapped(self, limit: int = 500) -> dict:
        rows = self.con.execute(
            "SELECT school_id AS id, max(school_title) AS title, max(school_province) AS province, "
            "count(*) AS lines FROM line WHERE qid IS NULL GROUP BY school_id "
            "ORDER BY lines DESC, school_id LIMIT ?", (limit,)).fetchall()
        total = self.con.execute("SELECT count(DISTINCT school_id) FROM line WHERE qid IS NULL").fetchone()[0]
        return {"total": total, "returned": len(rows), "schools": [dict(r) for r in rows]}

    def reconcile(self) -> dict:
        row = self.con.execute("SELECT value FROM meta WHERE key='report'").fetchone()
        report = json.loads(row[0]) if row else {}
        con = self.con
        return {
            "expected": {"school_rows": 159818, "major_rows": 406027},
            "actual": {
                "school_rows": con.execute("SELECT count(*) FROM line WHERE kind IN ('school','group')").fetchone()[0],
                "major_rows": con.execute("SELECT count(*) FROM line WHERE kind='major'").fetchone()[0],
                "kinds": dict(con.execute("SELECT kind, count(*) FROM line GROUP BY kind").fetchall()),
            },
            "partitions": dict(con.execute("SELECT status, count(*) FROM partition GROUP BY status").fetchall()),
            "repair_used": report.get("repair_used"),
            "skipped": report.get("skipped"),
            "duplicate_dedup_keys": con.execute(
                "SELECT count(*) FROM (SELECT dedup_key FROM line GROUP BY dedup_key HAVING count(*)>1)").fetchone()[0],
            "missing_score_min": con.execute("SELECT count(*) FROM line WHERE score_min IS NULL").fetchone()[0],
            "per_province": [dict(r) for r in con.execute(
                "SELECT admission_province_id AS province_id, admission_province AS province, "
                "sum(kind IN ('school','group')) AS school_rows, sum(kind='major') AS major_rows "
                "FROM line GROUP BY admission_province_id ORDER BY admission_province_id").fetchall()],
        }

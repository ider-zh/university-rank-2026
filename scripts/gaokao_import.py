"""Import officially published 2026 admission-score documents into a versioned dataset.

Reads only locally cached official files under data/gaokao-cn/raw/<version>/ and
writes a NEW version directory under data/gaokao-cn/versions/<version>/.
Never overwrites an existing version: if the directory exists with identical
bytes it is a no-op; if it differs it fails. Re-running is idempotent.
"""
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl
import pdfplumber
import xlrd
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/gaokao-cn"
SCHEMA_VERSION = "1.0"

# Watermarked PDFs use large grey glyphs; real table text is 8-11pt black.
PDF_LAYOUT = {
    "bj-2026-undergrad-batch": ([0, 50, 80, 200, 222, 335, 368, 400, 432, 465, 520, 999], 54, r"\d{3,4}"),
    "sh-2026-undergrad-batch": ([0, 80, 160, 215, 265, 310, 358, 405, 453, 500, 999], 100, r"\d{5}"),
    "js-2026-undergrad-physics": ([0, 45, 340, 380, 412, 443, 475, 507, 540, 999], 120, r"\d{4}"),
    "gd-2026-undergrad-physics": ([0, 85, 290, 340, 385, 430, 480, 999], 70, r"\d{5}"),
    "gd-2026-undergrad-history": ([0, 85, 290, 340, 385, 430, 480, 999], 70, r"\d{5}"),
}

CAMPUS_SUFFIX = {
    "威海校区": "威海校区", "深圳校区": "深圳校区", "深圳": "深圳校区",
    "珠海校区": "珠海校区", "上海路校区": "上海路校区", "无锡校区": "无锡校区",
}
ADMISSION_SUFFIX = {
    "高校专项计划": "高校专项计划", "国家专项计划": "国家专项计划",
    "地方专项计划": "地方专项计划", "中外合作办学": "中外合作办学",
    "少数民族班": "少数民族班", "预科班": "预科班", "定向": "定向",
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def load_qid_map():
    """QID <- official full Chinese name, plus an explicit conservative alias set."""
    qmap = {}
    link = DATA / "inventory-229/gaokao_links_refactored_2025.csv"
    with open(link, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            qid, title = (row.get("qid") or "").strip(), (row.get("title") or "").strip()
            if qid and title:
                qmap.setdefault(title, qid)
    ranking = json.loads((ROOT / "public/data/catalog-20260913T072051Z/ranking.json").read_text(encoding="utf-8"))
    for u in ranking["universities"]:
        if u.get("countryCode") == "CN":
            zh = (u.get("names") or {}).get("zh")
            if zh:
                qmap[zh] = u["id"]
    aliases = {
        "北京大学": "Q16952", "清华": "Q16955", "清华大学": "Q16955",
        "中国人民大学": "Q1074117", "中国人大": "Q1074117",
        "北京师范大学": "Q1604022", "北师大": "Q1604022",
        "复旦大学": "Q495015", "复旦": "Q495015",
        "上海交通大学": "Q525169", "上海交大": "Q525169",
        "同济大学": "Q16947", "同济": "Q16947",
        "华东师范大学": "Q2034790", "华东师大": "Q2034790",
        "南京大学": "Q683580", "浙江大学": "Q197543", "浙大": "Q197543",
        "中国科学技术大学": "Q1074103", "中科大": "Q1074103",
        "武汉大学": "Q1108197", "华中科技大学": "Q1711196", "华科": "Q1711196",
        "中山大学": "Q178972", "南开大学": "Q254204", "天津大学": "Q2031560",
        "山东大学": "Q604470", "吉林大学": "Q1432030", "四川大学": "Q2281517",
        "中国科学院大学": "Q6544465", "国科大": "Q6544465",
        "哈尔滨工业大学": "Q632558", "哈工大": "Q632558",
        "东南大学": "Q3551770", "厦门大学": "Q1153539", "厦门": "Q1153539",
        "汕头大学": "Q835075", "浙江工业大学": "Q986087",
    }
    for name, qid in aliases.items():
        qmap.setdefault(name, qid)
    return qmap


def split_name_suffix(name):
    """Return (base_name, campus, admission_type, admission_type)."""
    remaining = (name or "").strip()
    campus, admission = None, None
    while True:
        m = re.search(r"[（(]([^（）()]{1,16})[）)]\s*$", remaining)
        if not m:
            break
        token = m.group(1)
        if token in CAMPUS_SUFFIX:
            campus = CAMPUS_SUFFIX[token]
        elif token in ADMISSION_SUFFIX:
            admission = ADMISSION_SUFFIX[token]
        elif token in {"不限", "化学", "物理", "历史", "生物", "政治", "地理", "物理+化学", "物理＋化学"}:
            pass
        else:
            break
        remaining = remaining[:m.start()].strip()
    for token in ("威海校区", "深圳校区", "珠海校区", "无锡校区"):
        if remaining.endswith(token):
            campus = CAMPUS_SUFFIX.get(token, token)
            remaining = remaining[:-len(token)].strip()
            break
    return remaining, campus, admission, admission


def resolve_qid(name, qmap):
    base, _, _, _ = split_name_suffix(name)
    if not base:
        return None, "unresolved"
    if base in qmap:
        return qmap[base], "exact-name"
    # conservative alias: only if the alias map has a unique obvious short form
    short = re.sub(r"大学$", "", base)
    if len(short) >= 2 and short in qmap:
        return qmap[short], "alias"
    return None, "unresolved"


def pdf_rows(path, bounds, header_top, code_re, only_page=None):
    """Extract data rows from a watermarked official PDF using word geometry."""
    out = []
    with pdfplumber.open(path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            if only_page is not None and page_no != only_page:
                continue
            words = [w for w in page.extract_words(extra_attrs=["size", "non_stroking_color"])
                     if w["size"] < 20 and str(w.get("non_stroking_color")) in {"(0.0, 0.0, 0.0)", "(0.0,)", "None"}]
            # Cluster words into rows within a small vertical tolerance; strict
            # rounding split Shanghai rows where code/name baselines differ.
            ordered = sorted(words, key=lambda w: w["top"])
            lines = []
            for w in ordered:
                if lines and abs(w["top"] - lines[-1][0]) <= 5:
                    lines[-1][1].append(w)
                else:
                    lines.append([w["top"], [w]])
            n = 0
            for _, ws in lines:
                ws = sorted(ws, key=lambda w: w["x0"])
                cells = [""] * (len(bounds) - 1)
                for w in ws:
                    for i in range(len(bounds) - 1):
                        if bounds[i] <= w["x0"] < bounds[i + 1]:
                            cells[i] = (cells[i] + " " + w["text"]).strip()
                            break
                if not re.fullmatch(code_re, cells[0]):
                    continue
                if any(x in "".join(cells) for x in ["第", "页", "共", "注："]):
                    continue
                n += 1
                out.append({"page": page_no, "row": n, "cells": cells})
    return out


def num(value):
    v = (value or "").strip()
    if re.fullmatch(r"\d+", v):
        return int(v), "numeric"
    if not v:
        return None, "blank"
    if v in {"-", "—", "－", "--"}:
        return None, "not-applicable"
    if re.fullmatch(r"0+", v):
        return 0, "zero"
    return None, "suppressed"


def base_record(src, province, line_type, batch, subject_category, **kw):
    rec = {
        "qid": None, "qid_status": "not-applicable", "qid_method": None,
        "campus": None, "school_name_raw": None, "school_code_raw": None,
        "province": province, "year": src["statistics_year"], "batch": batch,
        "subject_category": subject_category, "subject_requirement": None,
        "special_group": None, "admission_type": "普通类", "line_type": line_type,
        "score_min": None, "score_display": None, "score_status": "blank",
        "rank_min": None, "rank_status": "blank",
        "plan_count": None, "filed_count": None,
        "source_id": src["source_id"], "source_url": src["url"],
        "source_publisher": src["publisher"], "source_document": src.get("document"),
        "statistics_year": src["statistics_year"], "release_year": src["release_year"],
        "source_page_date": src.get("page_date"), "source_sha256": src["_sha256"],
        "source_page": None, "source_row": None, "raw_row": None,
    }
    rec.update(kw)
    return rec


def parse_bj(src, rows, qmap):
    out = []
    for r in rows:
        c = r["cells"]
        name = c[2]
        base, campus, admission, _ = split_name_suffix(name)
        qid, qstatus = resolve_qid(name, qmap)
        score, status = num(c[5])
        display = None if status == "numeric" else (c[5] or None)
        out.append(base_record(src, "北京", "投档线", "本科批", "综合",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base, school_code_raw=c[1],
            subject_requirement=c[4] or None, special_group=c[3] or None,
            admission_type=admission or "普通类", score_min=score,
            score_display=display, score_status=status,
            source_page=r["page"], source_row=r["row"], raw_row=c))
    return out


def parse_sh(src, rows, qmap):
    out = []
    for r in rows:
        c = r["cells"]
        name = c[1]
        m = re.search(r"[（(](\d{2})[）)]\s*$", name)
        group = m.group(1) if m else (c[0][-2:] if len(c[0]) >= 2 else None)
        base = re.sub(r"[（(]\d{2}[）)]\s*$", "", name).strip()
        qid, qstatus = resolve_qid(base, qmap)
        score, status = num(c[2])
        display = None if status == "numeric" else (c[2] or None)
        out.append(base_record(src, "上海", "投档线", "本科批", "综合",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            school_name_raw=base, school_code_raw=c[0][:3],
            subject_requirement=None, special_group=group,
            score_min=score, score_display=display, score_status=status,
            source_page=r["page"], source_row=r["row"], raw_row=c))
    return out


def parse_js(src, rows, qmap):
    out = []
    for r in rows:
        c = r["cells"]
        raw = c[1]
        m = re.match(r"^(.*?)(\d{2})专业组[（(]([^）)]*)[）)]\s*$", raw)
        if m:
            base, group, req = m.group(1).strip(), m.group(2), m.group(3)
        else:
            base, group, req = raw, None, None
        b2, campus, admission, _ = split_name_suffix(base)
        qid, qstatus = resolve_qid(base, qmap)
        score, status = num(c[2])
        out.append(base_record(src, "江苏", "投档线", "本科批", "物理",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=b2 or base, school_code_raw=c[0],
            subject_requirement=req or None, special_group=group,
            admission_type=admission or "普通类", score_min=score,
            score_display=None if status == "numeric" else (c[2] or None), score_status=status,
            source_page=r["page"], source_row=r["row"], raw_row=c))
    return out


def parse_gd(src, rows, qmap, subject):
    out = []
    for r in rows:
        c = r["cells"]
        name = c[1]
        base, campus, admission, _ = split_name_suffix(name)
        qid, qstatus = resolve_qid(name, qmap)
        score, status = num(c[5])
        rank, rstatus = num(c[6])
        out.append(base_record(src, "广东", "投档线", "本科批", subject,
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base, school_code_raw=c[0],
            special_group=c[2] or None, admission_type=admission or "普通类",
            score_min=score, score_display=None if status == "numeric" else (c[5] or None),
            score_status=status, rank_min=rank if rstatus == "numeric" else None,
            rank_status=rstatus, plan_count=num(c[3])[0], filed_count=num(c[4])[0],
            source_page=r["page"], source_row=r["row"], raw_row=c))
    return out


def parse_hlj(src, path, qmap, subject):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    out = []
    row_no = 0
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i <= 2 or not row or row[0] not in {"物理类", "历史类"}:
            continue
        if row[0] != subject + "类":
            continue
        row_no += 1
        name = str(row[2] or "")
        group_name = str(row[4] or "")
        m = re.search(r"[（(]([^）)]*)[）)]\s*$", group_name)
        req = m.group(1) if m else None
        base, campus, admission, _ = split_name_suffix(name)
        qid, qstatus = resolve_qid(name, qmap)
        score, status = num(str(row[5] or ""))
        out.append(base_record(src, "黑龙江", "投档线", "本科批", subject,
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base, school_code_raw=str(row[1] or ""),
            subject_requirement=req, special_group=str(row[3] or ""),
            admission_type=admission or "普通类", score_min=score,
            score_display=None if status == "numeric" else str(row[5] or ""), score_status=status,
            source_page=1, source_row=i, raw_row=[str(x) if x is not None else "" for x in row[:12]]))
    wb.close()
    return out


def parse_gd_control(src, path):
    text = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser").get_text("\n", strip=True)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    out = []
    batch, line_type, admission = None, None, None
    for line in lines:
        if line.startswith("（一）本科各科类"):
            batch, line_type, admission = "本科批", "省控线", "普通类"
        elif line.startswith("（二）特殊类型招生录取控制线"):
            batch, line_type, admission = "本科批", "特殊招生", "特殊类型招生"
        elif line.startswith("（三）重点高校招收农村和脱贫地区学生"):
            batch, line_type, admission = "本科批", "省控线", "地方专项计划"
        elif line.startswith("二、专科院校"):
            batch, line_type, admission = "专科批", "省控线", "普通类"
        elif line.startswith(("三、", "四、", "五、", "六、", "七、")):
            batch = line_type = admission = None
        m = re.fullmatch(r"普通类[（(](历史|物理)[）)][：:]总分(\d+)分。", line)
        if m and batch:
            out.append(base_record(src, "广东", line_type, batch, m.group(1),
                admission_type=admission, score_min=int(m.group(2)),
                score_status="numeric", score_display=None,
                source_page=None, source_row=None, raw_row=[line]))
    return out


ZJ_ADMISSION_TOKENS = (
    "高校专项计划", "国家专项计划", "地方专项计划", "中外合作办学",
    "少数民族班", "预科班", "定向",
)


def zj_split_school(name):
    """Strip trailing campus parentheses for Zhejiang school names.

    Kept separate from batch1's split_name_suffix so re-importing batch1 stays
    byte-identical; only explicit 校区/分校 parentheses are stripped.
    """
    remaining = (name or "").strip()
    campus = None
    while True:
        m = re.search(r"[（(]([^（）()]{1,20})[）)]\s*$", remaining)
        if not m:
            break
        token = m.group(1).strip()
        if not (token.endswith("校区") or token.endswith("分校")):
            break
        campus = token
        remaining = remaining[:m.start()].strip()
    return remaining, campus


def zj_admission(major_name):
    for token in ZJ_ADMISSION_TOKENS:
        if token in (major_name or ""):
            return token
    return "普通类"


def parse_zj(src, path, qmap):
    """Parse the Zhejiang official xls: one row per (school, major)投档线."""
    book = xlrd.open_workbook(path)
    sh = book.sheet_by_index(0)
    out = []
    for i in range(1, sh.nrows):
        row = [sh.cell_value(i, c) for c in range(sh.ncols)]
        if len(row) < 7 or not isinstance(row[5], (int, float)):
            continue  # header and the footnote row
        school_code = str(row[0]).strip()
        school_name = str(row[1]).strip()
        major_code = str(row[2]).strip()
        major_name = str(row[3]).strip()
        plan = int(row[4]) if isinstance(row[4], (int, float)) else None
        score = int(row[5])
        rank_cell = row[6]
        if isinstance(rank_cell, (int, float)):
            rank, rank_status = int(rank_cell), "numeric"
        else:
            rank, rank_status = num(str(rank_cell))
        base, campus = zj_split_school(school_name)
        qid, qstatus = resolve_qid(base, qmap)
        out.append(base_record(src, "浙江", "投档线", "普通类第一段", "综合",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base or school_name, school_code_raw=school_code,
            major_code=major_code, major_name=major_name,
            subject_requirement=None, special_group=None,
            admission_type=zj_admission(major_name),
            score_min=score, score_display=None, score_status="numeric",
            rank_min=rank, rank_status=rank_status, plan_count=plan,
            source_page=1, source_row=i + 1,
            raw_row=[str(x) if x is not None else "" for x in row[:7]]))
    book.release_resources()
    return out


SD_ADMISSION_TOKENS = ZJ_ADMISSION_TOKENS


def sd_split_school(name):
    """Return (base, campus) for Shandong '院校代号及名称' values."""
    remaining = (name or "").strip()
    campus = None
    while True:
        m = re.search(r"[（(]([^（）()]{1,20})[）)]\s*$", remaining)
        if not m:
            break
        token = m.group(1).strip()
        if token.endswith("校区") or token.endswith("分校"):
            campus = token
        elif token in {"威海", "深圳", "珠海"}:
            campus = token + "校区"
        else:
            break
        remaining = remaining[:m.start()].strip()
    for token in ("威海分校", "克拉玛依校区", "秦皇岛分校", "荣昌校区", "宣城校区",
                  "盘锦校区", "沙河校区", "珠海校区", "深圳校区", "威海校区"):
        if remaining.endswith(token):
            campus = campus or token
            remaining = remaining[:-len(token)].strip()
            break
    return remaining, campus


def parse_sd(src, path, qmap):
    """Parse Shandong official xls: rank + subject requirement, no score column."""
    book = xlrd.open_workbook(path)
    sh = book.sheet_by_index(0)
    out = []
    for i in range(2, sh.nrows):
        row = [sh.cell_value(i, c) for c in range(sh.ncols)]
        major_cell = str(row[0]).strip()
        school_cell = str(row[1]).strip()
        if not major_cell or not school_cell:
            continue
        sm = re.match(r"^([0-9A-Z]{1,3})\s+(.*)$", major_cell)
        major_code, major_name = (sm.group(1), sm.group(2)) if sm else ("", major_cell)
        cm = re.match(r"^([A-Z]\d{3})(.*)$", school_cell)
        school_code, school_name = (cm.group(1), cm.group(2)) if cm else ("", school_cell)
        rank_cell = row[3]
        if isinstance(rank_cell, (int, float)):
            rank, rank_status = int(rank_cell), "numeric"
        else:
            rank, rank_status = num(str(rank_cell))  # 前50名 -> suppressed, literal kept in raw_row
        subject_req = str(row[2]).strip() or None
        base, campus = sd_split_school(school_name)
        qid, qstatus = resolve_qid(base, qmap)
        out.append(base_record(src, "山东", "投档线", "普通类常规批第1次志愿", "综合",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base or school_name, school_code_raw=school_code,
            major_code=major_code, major_name=major_name,
            subject_requirement=subject_req, special_group=None,
            admission_type=zj_admission(major_name),
            score_min=None, score_display=None, score_status="blank",
            rank_min=rank, rank_status=rank_status,
            source_page=1, source_row=i + 1,
            raw_row=[str(x) if x is not None else "" for x in row[:4]]))
    book.release_resources()
    return out


HE_CAMPUS_TOKENS = {"北京", "武汉", "华东", "保定", "深圳", "威海", "燕郊", "成都"}


def he_split_school(name):
    """河北 names look like '河北大学(保定市)(地方专项计划)[公办]'.

    Drop city and ownership qualifiers for QID resolution, but KEEP campus and
    admission-type qualifiers so distinct official rows do not collapse.
    Returns (base, campus, admission_type).
    """
    remaining = (name or "").strip()
    remaining = re.sub(r"\[[^\]]{1,16}\]\s*$", "", remaining).strip()
    campus = None
    admission = None
    while True:
        m = re.search(r"[（(]([^（）()]{1,24})[）)]\s*$", remaining)
        if not m:
            break
        token = m.group(1).strip()
        if token.endswith(("市", "县")):
            pass  # location qualifier only
        elif token.endswith(("校区", "分校")):
            campus = campus or token
        elif token in HE_CAMPUS_TOKENS:
            campus = campus or ({"威海": "威海校区", "深圳": "深圳校区"}.get(token, token))
        elif any(k in token for k in ("专项", "预科", "合作", "项目", "计划", "培养", "艺术类")):
            admission = admission or token
        else:
            break
        remaining = remaining[:m.start()].strip()
    return remaining, campus, admission


def _cell_score(value):
    if isinstance(value, (int, float)):
        return int(value), "numeric"
    return num(str(value))


def parse_he(src, path, qmap):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    out = []
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i <= 5 or not row or not re.fullmatch(r"\d{4}", str(row[0] or "").strip()):
            continue
        code = str(row[0]).strip()
        name = str(row[1] or "").strip()
        major_code = str(row[2] or "").strip()
        major_name = str(row[3] or "").strip()
        score, status = _cell_score(row[4])
        base, campus, school_admission = he_split_school(name)
        qid, qstatus = resolve_qid(base, qmap)
        out.append(base_record(src, "河北", "投档线", "本科批", "物理",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base or name, school_code_raw=code,
            major_code=major_code, major_name=major_name, subject_requirement=None,
            admission_type=school_admission or zj_admission(major_name),
            score_min=score, score_display=None if status == "numeric" else (str(row[4] or "") or None),
            score_status=status, rank_min=None, rank_status="blank",
            source_page=1, source_row=i, raw_row=[str(x) if x is not None else "" for x in row[:13]]))
    wb.close()
    return out


def parse_ln(src, path, qmap, subject):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    out = []
    for i, row in enumerate(ws.iter_rows(values_only=True), 1):
        if i <= 5 or not row or not re.fullmatch(r"\d{4}", str(row[0] or "").strip()):
            continue
        code = str(row[0]).strip()
        name = str(row[1] or "").strip()
        major_code = str(row[2] or "").strip()
        major_name = str(row[3] or "").strip()
        score, status = _cell_score(row[4])
        base, campus = sd_split_school(name)
        qid, qstatus = resolve_qid(base, qmap)
        out.append(base_record(src, "辽宁", "投档线", "本科批", subject,
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            campus=campus, school_name_raw=base or name, school_code_raw=code,
            major_code=major_code, major_name=major_name, subject_requirement=None,
            admission_type=zj_admission(major_name),
            score_min=score, score_display=None if status == "numeric" else (str(row[4] or "") or None),
            score_status=status, rank_min=None, rank_status="blank",
            source_page=1, source_row=i, raw_row=[str(x) if x is not None else "" for x in row[:12]]))
    wb.close()
    return out


def parse_hi(src, path, qmap):
    book = xlrd.open_workbook(path)
    sh = book.sheet_by_index(0)
    out = []
    for i in range(2, sh.nrows):
        row = [sh.cell_value(i, c) for c in range(sh.ncols)]
        group_cell = str(row[0] or "").strip()
        name = str(row[1] or "").strip()
        if not re.fullmatch(r"\d{6}", group_cell) or not name:
            continue  # header and the subject-code legend footnote
        m = re.search(r"[（(](\d{2,3})[）)]\s*$", name)
        group = m.group(1) if m else None
        base = name[:m.start()].strip() if m else name
        score, status = _cell_score(row[2])
        qid, qstatus = resolve_qid(base, qmap)
        out.append(base_record(src, "海南", "投档线", "本科批", "综合",
            qid=qid, qid_status=qstatus, qid_method="catalog+historical-link",
            school_name_raw=base, school_code_raw=group_cell,
            major_code=group_cell,  # 院校专业组代码 is the record identity in 海南
            subject_requirement=str(row[3] or "").strip() or None, special_group=group,
            admission_type="普通类", score_min=score, score_display=None if status == "numeric" else (str(row[2] or "") or None),
            score_status=status, rank_min=None, rank_status="blank",
            source_page=1, source_row=i + 1, raw_row=[str(x) if x is not None else "" for x in row[:4]]))
    book.release_resources()
    return out


def dedup(records):
    groups = defaultdict(list)
    for rec in records:
        sk = rec["subject_category"] + "|" + (rec["subject_requirement"] or "")
        identity = rec["school_name_raw"] or rec["school_code_raw"] or rec["source_id"]
        key = (rec["qid"] or "raw:" + identity,
               rec["campus"] or "", rec["province"], rec["year"], rec["batch"],
               sk, rec["special_group"] or "", rec["admission_type"], rec["line_type"])
        # Major-level sources add the major code without altering batch1 keys.
        if rec.get("major_code"):
            key = key + (rec["major_code"],)
        rec["dedup_key"] = "|".join(str(x) for x in key)
        groups[key].append(rec)
    result, conflicts = [], []
    for key, items in groups.items():
        values = {(i["score_min"], i["score_display"], i["score_status"], i["rank_min"]) for i in items}
        keep = dict(items[0])
        keep["duplicate_count"] = len(items)
        if len(values) > 1:
            keep["conflict"] = True
            keep["conflicting_values"] = [
                {"source_id": i["source_id"], "page": i["source_page"], "row": i["source_row"],
                 "score_min": i["score_min"], "score_display": i["score_display"],
                 "rank_min": i["rank_min"]} for i in items]
            conflicts.append(keep)
        else:
            keep["conflict"] = False
            keep["conflicting_values"] = []
        result.append(keep)
    result.sort(key=lambda r: (r["province"], r["year"], r["batch"], r["subject_category"],
                               r["school_code_raw"] or "", r["special_group"] or "",
                               r["admission_type"], r["line_type"], r["source_id"], r["source_row"] or 0))
    return result, conflicts


FIELDS = [
    "qid", "qid_status", "qid_method", "campus", "school_name_raw", "school_code_raw",
    "province", "year", "batch", "subject_category", "subject_requirement", "special_group",
    "admission_type", "line_type", "score_min", "score_display", "score_status",
    "rank_min", "rank_status", "plan_count", "filed_count", "source_id", "source_url",
    "source_publisher", "source_document", "statistics_year", "release_year",
    "source_page_date", "source_sha256", "source_page", "source_row", "raw_row",
    "dedup_key", "duplicate_count", "conflict", "conflicting_values",
]


def write_version(version, records, conflicts, sources, fetch_evidence, qmap):
    dest = DATA / "versions" / version
    dest.mkdir(parents=True, exist_ok=True)
    jsonl = dest / "admission_lines.jsonl"
    csv_path = dest / "admission_lines.csv"
    manifest = dest / "manifest.json"
    quality = dest / "quality.json"
    generated = {
        "jsonl": "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records),
        "csv": None, "manifest": None, "quality": None,
    }
    import io
    fields = list(FIELDS)
    if any(r.get("major_code") for r in records):
        pos = fields.index("special_group") + 1
        fields[pos:pos] = ["major_code", "major_name"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in records:
        row = dict(r)
        for k in ("raw_row", "conflicting_values"):
            row[k] = json.dumps(row[k], ensure_ascii=False) if row[k] else ""
        w.writerow(row)
    generated["csv"] = buf.getvalue()

    src_summaries = []
    for s in sources:
        ev = next((e for e in fetch_evidence["sources"] if e["source_id"] == s["source_id"]), {})
        src_summaries.append({
            "source_id": s["source_id"], "province": s["province"], "publisher": s["publisher"],
            "document": s.get("document"), "url": s["url"], "page_url": s.get("page_url"),
            "page_date": s.get("page_date"), "statistics_year": s.get("statistics_year"),
            "release_year": s.get("release_year"), "license_note": s.get("license_note"),
            "local_path": ev.get("local_path"), "sha256": ev.get("sha256"),
            "http_status": ev.get("http_status"), "content_type": ev.get("content_type"),
            "robots_status": ev.get("robots_status"), "robots_can_fetch": ev.get("robots_can_fetch"),
            "record_count": sum(1 for r in records if r["source_id"] == s["source_id"]),
        })
    resolved = sum(1 for r in records if r["qid"])
    if version == "v1-2026-batch1":
        limitations = [
            "本批仅含北京、上海、江苏(物理等科目类)、广东、黑龙江 2026 官方公开投档线；其余省份尚未导入",
            "北京/上海/江苏/黑龙江官方文件未公布最低位次，rank_status=blank（不是 0）",
            "上海部分专业组官方仅公布『580分及以上』，按抑制值存储，不推断具体分数",
            "历史等科目类（江苏）与艺术体育类未纳入本批",
            "高考网 229 数据库中的 school_province_score 为第三方来源且年份止于 2025，未作为官方数据导入",
        ]
    elif version == "v1-2026-batch2":
        limitations = [
            "本导入器按版本券逐批导入官方公开文件；未导入省份不代表未发布，见 coverage 表",
            "位次为空的官方记录按 rank_status=blank 存储（如浙江注明『投档人数未满』），不改写为 0",
            "浙江为院校+专业投档模式，每条记录对应一个专业；选科要求未在官方表格单列，subject_requirement 为空",
            "山东官方投档情况表只公布最低位次、不公布投档最低分：score_status=blank，未据新闻报道推算分数",
            "山东『前50名』按 rank_status=suppressed 存储，原文字留在 raw_row，不折算为 50",
            "高考网 229 数据库分省分数（第三方、止于 2025）与高绩捐赠收入均未作为官方数据导入",
        ]
    elif version == "v1-2026-batch4":
        limitations = [
            "本批补齐山西、内蒙古(本科批第一次投档)、湖北、广西、贵州(专业级投档)、新疆(本科一批/二批)、江西(本科缺额院校首次投档)7省2026官方投档线",
            "天津官方未在公开网页发布投档线文件（市教委答复指引在登录式志愿辅助系统内查询），未导入；安徽普通本科批投档最低分官方仅以JPG图片发布，未OCR入库；江西仅公开本科缺额首次投档表，batch已如实标注本科缺额批（首次投档）而非全量普通本科批",
            "山西官方最低分为总分加同分排序小项（如590.225113117），score_min取整数总分，完整小数原文保留在raw_row",
            "内蒙古仅导入本科批第一次投档官方JSON（未合并第二次投档）；物理类/历史类（专项类）以subject_requirement=专项类与普通类区分",
            "湖北PDF含非黑色印章水印字符，解析时仅保留黑色字符提取表格；广西官方空白投档分按score_status=blank保留",
            "所有记录line_type均为投档线；贵州为院校+专业级投档记录（含major_code/major_name），位次未公布省份rank_status=blank",
            "新疆同一高校有普通与特殊计划等不同院校代号行，special_group记录其官方4位院校代号以区分；0投档人数且无最低分行按score_status=blank存储（49条）",
        ]
    else:
        limitations = [
            "本导入器按版本逐批导入官方公开文件；未导入省份不代表未发布，见 coverage 表",
            "河北本批官方文件仅物理科目组合；辽宁按历史/物理分表；海南按院校专业组且选科要求为官方代码",
            "河北/辽宁/海南官方表格未公布最低位次，rank_status=blank（不是 0）",
            "河北部分中外合作办学专业组官方未公布投档分，按 score_status=blank 存储，不推断分数",
            "高考网 229 数据库分省分数（第三方、止于 2025）与高绩捐赠收入均未作为官方数据导入",
        ]
    m = {
        "dataset": "gaokao-cn-admission-lines", "version": version,
        "schema_version": SCHEMA_VERSION, "generated_by": "scripts/gaokao_import.py",
        "record_count": len(records), "duplicate_groups": sum(1 for r in records if r["duplicate_count"] > 1),
        "conflict_groups": len(conflicts),
        "dedup_key_fields": ["qid-or-raw-name", "campus", "province", "year", "batch",
                             "subject_category+subject_requirement", "special_group",
                             "admission_type", "line_type"],
        "sources": src_summaries,
        "qid_mapping": {"source": "gaokao_links_refactored_2025.csv + catalog ranking.json (25 CN QIDs)",
                        "method": "exact full name; conservative unique aliases only; unresolved kept as raw name",
                        "resolved_records": resolved, "unresolved_or_na": len(records) - resolved},
        "field_dictionary": {
            "qid": "Wikidata QID; null when unresolved or not school-specific (省控线)",
            "qid_status": "not-applicable|exact-name|alias|unresolved",
            "campus": "校区；空字符串表示官方文档未标校区，而非无校区",
            "province": "招生省份（官方发布省份）", "year": "统计年份",
            "batch": "招生批次", "subject_category": "科类（物理/历史/综合）",
            "subject_requirement": "选科要求（再选科目/选考科目）",
            "special_group": "专业组代码", "admission_type": "招生类型（普通类/专项/中外合作等）",
            "line_type": "投档线|录取线|省控线|特殊招生",
            "score_min": "最低分数值；仅 score_status=numeric 时有值",
            "score_display": "官方抑制展示的原文本（如 580分及以上），不与数值分混同",
            "score_status": "numeric|suppressed|blank|zero|not-applicable|conflict",
            "rank_min": "最低位次；仅 rank_status=numeric 时有值",
            "rank_status": "numeric|blank|zero|not-applicable|conflict",
            "statistics_year": "数据统计年份", "release_year": "来源发布年份",
            "source_page_date": "官方页面标注日期", "source_sha256": "原始官方文件哈希",
        },
        "invariants": [
            "空白(blank)、抑制(suppressed)、无投档(not-applicable)、0(zero)、冲突(conflict)分别存储，绝不互相转换",
            "投档线与省控线、特殊招生线分表区分（line_type 字段）",
            "同一 QID 的不同校区、专业组、招生类型、科类不合并",
        ],
        "limitations": limitations,
        "files": [],
    }
    if any(r.get("major_code") for r in records):
        m["field_dictionary"]["major_code"] = "专业代号（浙江/山东院校+专业投档省份；与学校共同定位记录）"
        m["field_dictionary"]["major_name"] = "专业名称原文（含招生类型括注，如中外合作办学）"
        m["field_dictionary"]["rank_status"] = "numeric|suppressed|blank|zero|not-applicable|conflict"
        m["dedup_key_fields"].append("major_code")
    generated["manifest"] = json.dumps(m, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    q = {
        "record_count": len(records),
        "by_province": dict(Counter(r["province"] for r in records)),
        "by_source": dict(Counter(r["source_id"] for r in records)),
        "by_line_type": dict(Counter(r["line_type"] for r in records)),
        "by_score_status": dict(Counter(r["score_status"] for r in records)),
        "by_rank_status": dict(Counter(r["rank_status"] for r in records)),
        "by_qid_status": dict(Counter(r["qid_status"] for r in records)),
        "conflict_count": len(conflicts),
        "reconciliation_sample": [
            {"source_id": r["source_id"], "page": r["source_page"], "row": r["source_row"],
             "school_name_raw": r["school_name_raw"], "score_min": r["score_min"],
             "score_display": r["score_display"], "rank_min": r["rank_min"]}
            for r in records[:: max(1, len(records) // 12)][:12]
        ],
    }
    generated["quality"] = json.dumps(q, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

    written = {}
    for name, content in [("admission_lines.jsonl", generated["jsonl"]),
                          ("admission_lines.csv", generated["csv"]),
                          ("quality.json", generated["quality"])]:
        path = dest / name
        if path.exists():
            if path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"Refusing to overwrite changed file: {path}")
            written[path] = "identical"
        else:
            path.write_text(content, encoding="utf-8")
            written[path] = "created"
    files = [dest / n for n in ("admission_lines.jsonl", "admission_lines.csv", "quality.json")]
    m["files"] = [{"path": f.name, "bytes": f.stat().st_size,
                   "sha256": sha256_file(f)} for f in files]
    mf = dest / "manifest.json"
    final_manifest = json.dumps(m, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if mf.exists():
        if mf.read_text(encoding="utf-8") != final_manifest:
            raise SystemExit(f"Refusing to overwrite changed file: {mf}")
        written[mf] = "identical"
    else:
        mf.write_text(final_manifest, encoding="utf-8")
        written[mf] = "created"
    return dest, written, conflicts, q


def main():
    spec_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA / "sources/v1-2026-batch1.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    version = spec["version"]
    raw = DATA / "raw" / version
    fetch_evidence = json.loads((raw / "fetch_evidence.json").read_text(encoding="utf-8"))
    ok = {e["source_id"]: e for e in fetch_evidence["sources"] if e["status"] == "ok"}
    sources = [s for s in spec["sources"] if s["source_id"] in ok]
    for s in sources:
        s["_sha256"] = ok[s["source_id"]]["sha256"]
    qmap = load_qid_map()
    records = []
    by_id = {s["source_id"]: s for s in sources}
    for sid, (bounds, header_top, code_re) in PDF_LAYOUT.items():
        if sid not in by_id:
            continue
        src = by_id[sid]
        path = raw / (sid + ".pdf")
        rows = pdf_rows(path, bounds, header_top, code_re)
        if sid.startswith("bj-"):
            records += parse_bj(src, rows, qmap)
        elif sid.startswith("sh-"):
            records += parse_sh(src, rows, qmap)
        elif sid.startswith("js-"):
            records += parse_js(src, rows, qmap)
        elif sid.startswith("gd-2026-undergrad-physics"):
            records += parse_gd(src, rows, qmap, "物理")
        elif sid.startswith("gd-2026-undergrad-history"):
            records += parse_gd(src, rows, qmap, "历史")
    for sid, subject in [("hlj-2026-undergrad-physics", "物理"), ("hlj-2026-undergrad-history", "历史")]:
        if sid in by_id:
            records += parse_hlj(by_id[sid], raw / (sid + ".xlsx"), qmap, subject)
    if "zj-2026-undergrad-seg1-xls" in by_id:
        records += parse_zj(by_id["zj-2026-undergrad-seg1-xls"],
                            raw / "zj-2026-undergrad-seg1-xls.xls", qmap)
    if "sd-2026-undergrad-regular-xls" in by_id:
        records += parse_sd(by_id["sd-2026-undergrad-regular-xls"],
                            raw / "sd-2026-undergrad-regular-xls.xls", qmap)
    if "he-2026-undergrad-batch" in by_id:
        records += parse_he(by_id["he-2026-undergrad-batch"],
                            raw / "he-2026-undergrad-batch.xlsx", qmap)
    if "ln-2026-undergrad-history" in by_id:
        records += parse_ln(by_id["ln-2026-undergrad-history"],
                            raw / "ln-2026-undergrad-history.xlsx", qmap, "历史")
    if "ln-2026-undergrad-physics" in by_id:
        records += parse_ln(by_id["ln-2026-undergrad-physics"],
                            raw / "ln-2026-undergrad-physics.xlsx", qmap, "物理")
    if "hi-2026-undergrad-batch" in by_id:
        records += parse_hi(by_id["hi-2026-undergrad-batch"],
                            raw / "hi-2026-undergrad-batch.xls", qmap)
    if "gd-2026-province-control-line" in by_id:
        records += parse_gd_control(by_id["gd-2026-province-control-line"],
                                    raw / "gd-2026-province-control-line.html")
    b4_prefixes = ("sx4-", "hb4-", "gz4-", "gx4-", "xj4-", "nm4-", "jx4-")
    b4_sources = [s for s in sources if s["source_id"].startswith(b4_prefixes)]
    if b4_sources:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import gaokao_batch4_parsers as b4
        helpers = {"num": num, "base_record": base_record,
                   "split_name_suffix": split_name_suffix, "resolve_qid": resolve_qid}
        for s in b4_sources:
            records += b4.parse_batch4_source(helpers, s, raw, qmap)
    records, conflicts = dedup(records)
    dest, written, conflicts, q = write_version(version, records, conflicts, sources, fetch_evidence, qmap)
    print("version:", dest.relative_to(ROOT).as_posix())
    print("records:", len(records), "conflicts:", len(conflicts))
    for p, state in written.items():
        print(" ", state, p.relative_to(ROOT).as_posix())
    print("by province:", json.dumps(q["by_province"], ensure_ascii=False))


if __name__ == "__main__":
    main()

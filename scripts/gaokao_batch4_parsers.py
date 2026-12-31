"""Parsers for v1-2026-batch4 official provincial tou-dang lines (2026).

Only official 投档线 records (line_type='投档线'); never third-party admission lines.
Helpers (num, base_record, split_name_suffix, resolve_qid) are passed in from
gaokao_import so both entry points share identical record construction.
"""
import json
import re

from bs4 import BeautifulSoup
import pdfplumber
import xlrd


def _clean(value):
    return (value or "").replace("\n", "").replace("\u3000", " ").strip()


def _clean_tight(value):
    return re.sub(r"\s+", "", _clean(value))


def _score(H, value):
    v, st = H["num"](_clean(value))
    disp = _clean(value) if st in {"suppressed", "not-applicable"} else None
    return v, disp, st


def _rank(value):
    v, st = _num_simple(value)
    return v, st


def _num_simple(value):
    s = _clean(value)
    if re.fullmatch(r"\d+", s):
        return int(s), "numeric"
    if not s:
        return None, "blank"
    if s in {"-", "—", "－", "--"}:
        return None, "not-applicable"
    if re.fullmatch(r"0+", s):
        return 0, "zero"
    return None, "suppressed"


def _school_fields(H, name, qmap):
    name = _clean(name)
    base, campus, _adm1, _adm2 = H["split_name_suffix"](name)
    qid, qst = H["resolve_qid"](name, qmap)
    return base or name, campus, qid, qst


def _hb_black_only(obj):
    if obj.get("object_type") != "char":
        return True
    col = tuple(obj.get("non_stroking_color") or (0.0,))
    # Keep black text only; removes the red/brown diagonal seal watermark chars.
    return col in {(0.0,), (0.0, 0.0, 0.0)}


def parse_sx(H, src, path, qmap):
    subject = src["subject_category"]
    out = []
    pat = re.compile(r"^(\d{4})\s+(.+?)\s+(物理类|历史类)\s+(第\d+组(?:[（(][^)）]+[)）])?)(?:\s+(\d+(?:\.\d+)?))?$")
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            for lno, line in enumerate((page.extract_text() or "").splitlines(), 1):
                m = pat.match(line.strip())
                if not m:
                    continue
                code, name, kl, grp_raw, dec_score = m.groups()
                gm = re.match(r"^第(\d+)组(?:[（(](.+)[)）])?$", grp_raw)
                grp = gm.group(1) if gm else grp_raw
                tag = (gm.group(2) or "") if gm else ""
                adm = tag[:-1] if tag.endswith("组") else (tag or "普通类")
                if not adm:
                    adm = "普通类"
                if dec_score:
                    score_min, sst, sdisp = int(dec_score.split(".")[0]), "numeric", None
                else:
                    score_min, sst, sdisp = None, "blank", None
                base_name, campus, qid, qst = _school_fields(H, name, qmap)
                out.append(H["base_record"](
                    src, src["province"], "投档线", "本科批", subject,
                    qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
                    campus=campus, school_name_raw=base_name, school_code_raw=code,
                    special_group=grp, admission_type=adm,
                    score_min=score_min, score_display=sdisp, score_status=sst,
                    rank_status="blank", source_page=pno, source_row=lno,
                    raw_row=[code, name, kl, grp_raw, dec_score or ""],
                ))
    return out


def parse_hb(H, src, path, qmap):
    req_map = {"不限": "不限", "化": "化学", "生": "生物", "政": "政治", "地": "地理", "史": "历史", "物": "物理"}
    out = []
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            table = page.filter(_hb_black_only).extract_table() or []
            for ridx, row in enumerate(table, 1):
                if not row:
                    continue
                code = _clean(row[0]) if row[0] else ""
                if not re.fullmatch(r"[A-Z]\d{5}", code):
                    continue
                cells = [_clean(x) for x in row]
                gname = cells[1]
                gm = re.search(r"第([0-9A-Za-z]+)组", gname)
                grp = gm.group(1) if gm else code[-2:]
                sname = re.sub(r"\s*第[0-9A-Za-z]+组.*$", "", gname).strip()
                base_name, campus, qid, qst = _school_fields(H, sname, qmap)
                smin, sdisp, sst = _score(H, cells[3])
                note = cells[11] if len(cells) > 11 else ""
                adm = note if note else "普通类"
                req_raw = cells[2]
                out.append(H["base_record"](
                    src, src["province"], "投档线", "本科普通批", src["subject_category"],
                    qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
                    campus=campus, school_name_raw=base_name, school_code_raw=code,
                    special_group=grp, subject_requirement=req_map.get(req_raw, req_raw or None),
                    admission_type=adm, score_min=smin, score_display=sdisp, score_status=sst,
                    rank_status="blank", source_page=pno, source_row=ridx,
                    raw_row=cells,
                ))
    return out


def parse_gz(H, src, path, qmap):
    out = []
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            table = page.extract_table() or []
            for ridx, row in enumerate(table, 1):
                if not row or len(row) < 9:
                    continue
                seq, code = _clean(row[0]), _clean(row[1])
                if not (re.fullmatch(r"\d+", seq) and re.fullmatch(r"\d{4}", code)):
                    continue
                cells = [_clean(x) for x in row[:9]]
                _, _, name, mcode, mname, zklx, plan, sc, rk = cells
                sname, campus, qid, qst = _school_fields(H, name, qmap)
                smin, sdisp, sst = _score(H, sc)
                rmin, rst = _rank(rk)
                adm = "普通类" if zklx in {"一般统考生", "普通类", ""} else zklx
                out.append(H["base_record"](
                    src, src["province"], "投档线", "本科批", src["subject_category"],
                    qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
                    campus=campus, school_name_raw=sname, school_code_raw=code,
                    major_code=mcode, major_name=mname,
                    special_group=None, admission_type=adm,
                    plan_count=_num_simple(plan)[0], filed_count=None,
                    score_min=smin, score_display=sdisp, score_status=sst,
                    rank_min=rmin, rank_status=rst, source_page=pno, source_row=ridx,
                    raw_row=cells,
                ))
    return out


def parse_gx(H, src, path, qmap):
    body = path.read_bytes().decode("gb18030", "replace")
    soup = BeautifulSoup(body, "html.parser")
    tables = soup.find_all("table")
    if not tables:
        raise RuntimeError(f"no table in {path}")
    trs = tables[0].find_all("tr")
    out = []
    for tidx, tr in enumerate(trs, 1):
        tds = tr.find_all("td")
        if len(tds) != 5:
            continue
        cells = [_clean(td.get_text()) for td in tds]
        code, name, grp, sc, note = cells
        if not re.fullmatch(r"\d{5}", code):
            continue
        sname, campus, qid, qst = _school_fields(H, name, qmap)
        smin, sdisp, sst = _score(H, sc)
        out.append(H["base_record"](
            src, src["province"], "投档线", "本科普通批", src["subject_category"],
            qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
            campus=campus, school_name_raw=sname, school_code_raw=code,
            special_group=grp, admission_type=note or "普通类",
            score_min=smin, score_display=sdisp, score_status=sst,
            rank_status="blank", source_page=1, source_row=tidx,
            raw_row=cells,
        ))
    return out


def parse_xj(H, src, path, qmap):
    out = []
    pat = re.compile(r"^(\d{4})\s+(.+?)\s+((?:\d+|-|\s)+)$")
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            for lno, line in enumerate((page.extract_text() or "").splitlines(), 1):
                m = pat.match(line.strip())
                if not m:
                    continue
                code, name_part, num_part = m.groups()
                nums = num_part.split()
                if not (2 <= len(nums) <= 7) or not all(re.fullmatch(r"\d+|-", t) for t in nums):
                    continue
                name = "".join(name_part.split())
                plan, filed = nums[0], nums[1]
                low = nums[3] if len(nums) >= 4 else ""
                sname, campus, qid, qst = _school_fields(H, name, qmap)
                smin, sdisp, sst = _score(H, low)
                out.append(H["base_record"](
                    src, src["province"], "投档线", src["batch_label"], src["subject_category"],
                    qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
                    campus=campus, school_name_raw=sname, school_code_raw=code,
                    # 新疆同一高校可有多个招生代号行（普通及特殊计划代号），用代号作组标识防跨计划合并
                    special_group=code, admission_type="普通类",
                    plan_count=_num_simple(plan)[0], filed_count=_num_simple(filed)[0],
                    score_min=smin, score_display=sdisp, score_status=sst,
                    rank_status="blank", source_page=pno, source_row=lno,
                    raw_row=[line.strip()],
                ))
    return out


def parse_nm(H, src, path, qmap):
    items = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for idx, item in enumerate(items, 1):
        kl = _clean(item.get("KLMC"))
        subj = "物理" if "物理" in kl else ("历史" if "历史" in kl else kl)
        req = "专项类" if "专项类" in kl else None
        name = _clean(item.get("YXMC"))
        code = _clean(item.get("YXDH"))
        grp = _clean(str(item.get("ZYZDH") or ""))
        adm = _clean(item.get("JHLBMC")) or "普通类"
        batch = _clean(item.get("PCMC")) or "本科批"
        sname, campus, qid, qst = _school_fields(H, name, qmap)
        smin, sdisp, sst = _score(H, item.get("ZDF"))
        raw = {k: item.get(k) for k in ("PCMC", "KLMC", "YXDH", "YXMC", "JHLBMC", "JHXZMC", "ZYZDH", "ZDF", "TDRS")}
        out.append(H["base_record"](
            src, src["province"], "投档线", batch, subj,
            qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
            campus=campus, school_name_raw=sname, school_code_raw=code,
            special_group=grp, subject_requirement=req, admission_type=adm,
            plan_count=None, filed_count=_num_simple(item.get("TDRS"))[0],
            score_min=smin, score_display=sdisp, score_status=sst,
            rank_status="blank", source_page=None, source_row=idx,
            raw_row=raw,
        ))
    return out


def _xl_cell(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return _clean(str(v))


def parse_jx(H, src, path, qmap):
    wb = xlrd.open_workbook(str(path))
    sh = wb.sheet_by_index(0)
    out = []
    for r in range(2, sh.nrows):
        vals = [_xl_cell(sh.cell_value(r, c)) for c in range(sh.ncols)]
        seq, kl = vals[0], vals[1]
        if kl not in ("历史类", "物理类") or not re.fullmatch(r"\d+", seq):
            continue
        subj = "历史" if kl == "历史类" else "物理"
        grp = vals[4]
        _, campus, qid, qst = _school_fields(H, vals[3], qmap)
        # 院校名称保持官方原名（含校区括注时由 split_name_suffix 拆 campus）
        sname = _clean(vals[3])
        bname, _camp, _q, _qs = _school_fields(H, sname, qmap)
        smin, sdisp, sst = _score(H, vals[6])
        rmin, rst = _rank(vals[7])
        note = vals[8] if len(vals) > 8 else ""
        out.append(H["base_record"](
            src, src["province"], "投档线", "本科缺额批（首次投档）", subj,
            qid=qid, qid_status=qst, qid_method="catalog+historical-link" if qid else None,
            campus=campus, school_name_raw=bname, school_code_raw=vals[2],
            special_group=grp, admission_type=note or "普通类",
            score_min=smin, score_display=sdisp, score_status=sst,
            rank_min=rmin, rank_status=rst, source_page=1, source_row=r + 1,
            raw_row=vals,
        ))
    return out


PARSER_MAP = {
    "sx4-": parse_sx,
    "hb4-": parse_hb,
    "gz4-": parse_gz,
    "gx4-": parse_gx,
    "xj4-": parse_xj,
    "nm4-": parse_nm,
    "jx4-": parse_jx,
}


def parse_batch4_source(H, src, raw_dir, qmap):
    fn = next(f for prefix, f in PARSER_MAP.items() if src["source_id"].startswith(prefix))
    recs = fn(H, src, raw_dir / src["filename"], qmap)
    return recs

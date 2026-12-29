"""Pinned item 119 evidence. Derive periods and code lists from the two official workbooks."""
import csv
import hashlib
import io
import json
import re
import os
from pathlib import Path
from zipfile import ZipFile

import openpyxl

ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", Path(__file__).resolve().parents[5]))
BASE = ROOT / "data/updates/us-edu-programs-20261219"
FOS = "Most-Recent-Cohorts-Field-of-Study.csv"
ALL = "College_Scorecard_Raw_Data_11022026.zip"
IP = "C2025_A.zip"
MAP = "baseline_mapping.json"
VERSION = "baseline-20251201"
EARNINGS = ("EARN_MDN_1YR", "EARN_MDN_HI_1YR", "EARN_MDN_HI_2YR",
            "EARN_NE_MDN_3YR", "EARN_MDN_4YR", "EARN_MDN_5YR", "EARN_MDN_7YR")
DEBT = ("DEBT_ALL_STGP_ANY_MDN", "DEBT_ALL_STGP_EVAL_MDN")
FIELDS = EARNINGS + DEBT


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def evidence(base):
    meta = json.loads((base / "sources.json").read_bytes())
    paths = {}
    for filename, entry in meta.items():
        if entry.get("cache") == "verification-only":
            continue
        path = ROOT / entry["cache"] if "cache" in entry else base / "raw" / filename
        if filename == MAP:
            digest = hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()
            expected = entry["sha256LF"]
        else:
            digest, expected = sha(path), entry["sha256"]
        if digest != expected:
            raise ValueError(f"Unpinned input: {filename}")
        paths[filename] = path
    with ZipFile(paths[ALL]) as archive, archive.open(FOS) as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != meta[ALL]["memberSha256"]:
            raise ValueError("Scorecard member mismatch")
    return paths


def selected(path, member, fields):
    """Logical CSV row numbers, 1-based with header. Keep leading zeroes and raw cells."""
    with ZipFile(path) as archive, archive.open(member) as data:
        reader = csv.reader(io.TextIOWrapper(data, encoding="utf-8-sig", newline=""))
        header = next(reader)
        indexes = [header.index(k) for k in fields]
        for number, cells in enumerate(reader, 2):
            if len(cells) != len(header):
                raise ValueError((member, number))
            yield number, {k: cells[i] for k, i in zip(fields, indexes)}


def period(field, text):
    years = re.findall(r"AY(\d{4})-(\d{2,4})", text)
    if len(years) != 2 or any((int(a) + 1) % 100 != int(b) % 100 for a, b in years):
        raise ValueError(text)
    cohort = "+".join(f"{a}-{b[-2:]}" for a, b in years)
    if field in DEBT:
        return dict(cohort=cohort, observation="completion", unit="USD")
    cy = re.findall(r"CY(\d{4})", text)
    if len(cy) != 2:
        raise ValueError(text)
    return dict(cohort=cohort, observation="+".join(cy), unit="USD",
                dollarYear=int(re.search(r"(\d{4}) dollars", text)[1]),
                yearsAfter=int(re.search(r"(\d+)YR$", field)[1]))


def dictionary(paths):
    score = openpyxl.load_workbook(paths["CollegeScorecardDataDictionary.xlsx"],
                                   read_only=True, data_only=True)
    desc = list(score["FieldOfStudy_Data_Dictionary"].values)
    cohorts = list(score["FieldOfStudy_Cohort_Map"].values)
    if cohorts[0][10] != "FieldOfStudyMostRecent datafile":
        raise ValueError("Unexpected cohort column")
    levels = {str(r[5]): r[6] for r in desc[12:20]}
    metrics = {}
    for field in FIELDS:
        di = next(i for i, r in enumerate(desc) if r[4] == field)
        ci = next(i for i, r in enumerate(cohorts) if r[0] == field)
        text = cohorts[ci][10]
        metrics[field] = dict(source=ALL, member=FOS, definition=desc[di][0],
                              dictionaryRow=di+1, cohortCell=f"K{ci+1}", originalPeriod=text,
                              scope="OPEID6", **period(field, text))
    score.close()
    with ZipFile(paths["C2025_A_Dict.zip"]) as arc:
        ip = openpyxl.load_workbook(io.BytesIO(arc.read("c2025_a.xlsx")), read_only=True)
    codes = list(ip["Frequencies"].values)
    ip_levels = {r[3]: r[4].strip() for r in codes if r[0] == "AWLEVEL"}
    majors = {r[3]: r[4] for r in codes if r[0] == "MAJORNUM"}
    flags = {r[0]: r[1] for r in list(ip["Imputation values"].values)[1:] if r[0]}
    definition = next(r[2] for r in ip["Description"].values if r[1] == "CTOTALT")
    ip.close()
    for major, label in majors.items():
        metrics[f"CTOTALT_{major}"] = dict(
            source=IP, member="c2025_a.csv", definition=definition, major=label,
            scope="UNITID", unit="awards", cohort="2024-25", observation="2024-07-01/2025-06-30")
    return dict(scorecardDictionary="2026-10-15", ipedsDictionary="C2025_A provisional",
                CREDLEV=levels, AWLEVEL=ip_levels, MAJORNUM=majors, XCTOTALT=flags,
                metrics=metrics, status=dict(value="observed", zero="explicit numeric zero",
                                            suppressed="PS/PrivacySuppressed/suppressed",
                                            missing="blank/NULL/NA/N/A"))


def catalog(paths):
    with paths["CIPCode2020.csv"].open(encoding="cp1252", newline="") as f:
        return {r["CIPCode"].strip('="').replace(".", ""): r["CIPTitle"]
                for r in csv.DictReader(f)}

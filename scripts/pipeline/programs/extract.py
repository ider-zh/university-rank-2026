"""These are two separate populations. Never join on a CIP prefix or distribute OPE aggregates."""
import json
import re
from collections import Counter, defaultdict

from .sources import ALL, FIELDS, FOS, IP, MAP, VERSION, selected

FOS_COLS = ("UNITID", "OPEID6", "CIPCODE", "CIPDESC", "CREDLEV", "CREDDESC") + FIELDS
IP_COLS = ("UNITID", "CIPCODE", "AWLEVEL", "MAJORNUM", "CTOTALT", "XCTOTALT")


def normalize(raw):
    cell = raw.strip().upper()
    if cell in ("", "NULL", "NA", "N/A"):
        return None, "missing"
    if cell in ("PS", "PRIVACYSUPPRESSED", "SUPPRESSED"):
        return None, "suppressed"
    if not re.fullmatch("[0-9]+", cell):
        raise ValueError(f"Unrecognized numeric cell {raw!r}")
    n = int(cell)
    return n, "value" if n else "zero"


def check_cip(code, titles, digits, title=None):
    if not re.fullmatch("[0-9]{4}" if digits == 4 else r"[0-9]{2}\.[0-9]{4}", code):
        return False
    normalized = code.replace(".", "")
    return normalized in titles and (title is None or titles[normalized] == title)


def eligible(unit, ope, members, directory):
    """Require affirmative one-to-one evidence from both complete files."""
    return (members[ope] == {unit} and directory.get(unit) == (ope, "1", "1")
            and re.fullmatch("[0-9]{6}", ope) is not None)


def lookup(paths):
    mapping = json.loads(paths[MAP].read_bytes())
    units = {u: q for q, us in mapping["mapping"].items() for u in us}
    if len(mapping["mapping"]) != 350 or len(units) != sum(map(len, mapping["mapping"].values())):
        raise ValueError("Unexpected baseline cardinality or duplicate UNITID")
    return mapping, units


def collect(paths, codes, titles, units):
    members = defaultdict(set)
    directory = {}
    for _, row in selected(paths[ALL], "Most-Recent-Cohorts-Institution.csv",
                           ("UNITID", "OPEID6", "NUMBRANCH", "MAIN")):
        u, o = row["UNITID"], row["OPEID6"]
        members[o].add(u)
        directory[u] = (o, row["NUMBRANCH"], row["MAIN"])

    groups, joins, skipped, rejected = {}, {}, Counter(), []
    seen_fos, seen_ip = set(), set()
    for line, r in selected(paths[ALL], FOS, FOS_COLS):
        u, o = r["UNITID"], r["OPEID6"]
        members[o].add(u)
        if u not in units:
            continue
        seen_fos.add(u)
        if joins.setdefault(u, o) != o:
            raise ValueError("Multiple reporting ids for UNITID")
        c, d = r["CIPCODE"], r["CREDLEV"]
        if not check_cip(c, titles, 4, r["CIPDESC"]):
            rejected.append([FOS, line, u, c, "unmapped_cip"])
            continue
        if not re.fullmatch("[0-9]{6}", o):
            rejected.append([FOS, line, u, o, "missing_opeid6"])
            continue
        if codes["CREDLEV"].get(d) != r["CREDDESC"]:
            raise ValueError((line, d, r["CREDDESC"]))
        key = o, c, d
        if key in groups:
            prior = groups[key][0]
            if any(prior[f] != r[f] for f in FIELDS):
                raise ValueError(f"Conflicting OPEID6 copies: {key}")
            skipped["duplicate_ope_copies"] += 1
        else:
            groups[key] = (r, [])
        groups[key][1].append((u, line))

    schools = {}
    for u in sorted(units):
        o = joins.get(u)
        if not o:
            reason = "no_fos"
        elif eligible(u, o, members, directory):
            reason = "one_to_one"
        elif len(members[o]) > 1:
            reason = "shared_opeid6"
        else:
            reason = "unconfirmed_opeid6"
        schools[u] = dict(unitid=u,
                          mappingVersion=VERSION, opeid6=o, match=reason,
                          directory=directory.get(u), memberUnitids=sorted(members[o]) if o else [],
                          ranges={}, valid={})
    programs = []
    for (o, c, d), (r, refs) in groups.items():
        u = r["UNITID"] if schools[r["UNITID"]]["match"] == "one_to_one" else None
        programs.append((u, o, c, d, r, refs))

    ip_keys = set()
    for line, r in selected(paths[IP], "c2025_a.csv", IP_COLS):
        u, c, d, major = (r[k] for k in IP_COLS[:4])
        if u not in units:
            continue
        seen_ip.add(u)
        if c == "99":
            skipped["grand_total"] += 1
            continue
        if not check_cip(c, titles, 6):
            rejected.append(["c2025_a.csv", line, u, c, "unmapped_cip"])
            continue
        if (d not in codes["AWLEVEL"] or major not in codes["MAJORNUM"]
                or r["XCTOTALT"] not in codes["XCTOTALT"]):
            raise ValueError((line, r))
        key = u, c, d, major
        if key in ip_keys:
            raise ValueError(f"Duplicate IPEDS award key {key}")
        ip_keys.add(key)
        programs.append((u, None, c, d, r, [(u, line)]))
    for u, school in schools.items():
        school["ipeds"] = "present" if u in seen_ip else "no_completions_file_row"
    programs.sort(key=lambda x: (x[0] is None, x[0] or "", x[1] or "", x[2], x[3]))
    audit = dict(excluded=dict(skipped), rejected=rejected, fosUnits=len(seen_fos),
                 ipedsUnits=len(seen_ip), fosUniquePrograms=len(groups),
                 ipedsProgramsByMajor=len(ip_keys))
    return programs, schools, audit


def records(program, units, metrics):
    u, o, code, degree, row, refs = program
    # The 2020 display vocabulary was checked exactly. FOS does not state the
    # vintage of each historical NSLDS submission. Preserve its own namespace.
    version = "FOS20261015" if o else "2020"
    cip = code.replace(".", "")
    for field in FIELDS if o else ("CTOTALT",):
        metric = field if o else f"CTOTALT_{row['MAJORNUM']}"
        spec = metrics[metric]
        raw = row[field]
        value, status = normalize(raw)
        key = "|".join([spec["scope"], o or u, version, cip, degree, metric,
                        spec["cohort"], spec["observation"], str(spec.get("dollarYear", ""))])
        item = dict(key=key, qid=units.get(u), unitid=u, opeid6=o, scope=spec["scope"],
                    mappingVersion=VERSION, cip=cip, cipRaw=code, cipVersion=version,
                    cipDigits=len(cip), degree=degree, metric=metric, field=field,
                    raw=raw, value=value, status=status, sourceRows=refs)
        for k in ("cohort", "observation", "unit", "dollarYear", "yearsAfter"):
            if k in spec:
                item[k] = spec[k]
        if not o:
            item.update(major=row["MAJORNUM"], imputation=row["XCTOTALT"])
        yield item

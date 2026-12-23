"""Write one seekable JSONL stream per field, then validate before atomic publication."""
import csv
import io
import json
from collections import Counter, defaultdict
from contextlib import ExitStack
from zipfile import ZipFile

from .extract import collect, lookup, records
from .sources import ALL, FOS, IP, catalog, dictionary, evidence, sha


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                    encoding="utf8", newline="\n")


def hashes(folder):
    return {p.relative_to(folder).as_posix(): sha(p) for p in sorted(folder.rglob("*"))
            if p.is_file()}


def publish(stage, destination):
    """Every release is append-only. Never update a past batch, even on a failed validation."""
    if destination.exists():
        if hashes(stage) != hashes(destination):
            raise ValueError("Immutable release differs. Pin a new batch before changing outputs.")
        return False
    stage.rename(destination)
    return True


def write_batch(base, stage):
    paths = evidence(base)
    mapping, units = lookup(paths)
    titles = catalog(paths)
    codes = dictionary(paths)
    metrics = codes["metrics"]
    programs, schools, audit = collect(paths, codes, titles, units)
    codes["CIP2020"] = {p[2].replace(".", ""): titles[p[2].replace(".", "")] for p in programs}
    codes["sourcesSha256"] = sha(base / "sources.json")
    dump(stage / "dictionary.json", codes)
    streams = stage / "records"
    streams.mkdir()
    by_ope = defaultdict(lambda: {"ranges": {}, "valid": {}})
    stats = {k: {"linked": Counter(), "unallocated": Counter()} for k in metrics}
    samples, totals = {}, Counter()
    with ExitStack() as files:
        writers = {k: files.enter_context((streams / (k + ".jsonl")).open("wb"))
                   for k in metrics}
        for program in programs:
            for item in records(program, units, metrics):
                u, k, status = item["unitid"], item["metric"], item["status"]
                owner = schools[u] if u else by_ope[item["opeid6"]]
                out = writers[k]
                stats[k]["linked" if u else "unallocated"][status] += 1
                totals[k] += 1
                if item["value"] is not None:
                    owner["valid"][k] = owner["valid"].get(k, 0) + 1
                span = owner["ranges"].setdefault(k, [out.tell(), 0])
                span[1] += 1
                if u and (u in {"110635", "166683", "243744"} or status != "value"):
                    samples.setdefault((k, status, u if status == "value" else ""), item)
                if not u:
                    samples.setdefault((k, "system", ""), item)
                out.write((json.dumps(item, separators=(",", ":")) + "\n").encode())

    summary = {}
    for k, st in stats.items():
        valid = sum(k in s["valid"] for s in schools.values())
        n = st["linked"]["value"] + st["linked"]["zero"]
        summary[k] = dict(**st, rows=totals[k], linkedValid=n, validSchools=valid,
                          schoolCoverage=round(valid / len(mapping["mapping"]), 6),
                          linkedValidFraction=round(n / sum(st["linked"].values()), 6)
                          if st["linked"] else None,
                          unallocatedValid=st["unallocated"]["value"] + st["unallocated"]["zero"])
    release = base.name
    (stage / "schools").mkdir()
    by_qid, gaps = {}, []
    for q, us in sorted(mapping["mapping"].items()):
        name = mapping["names"].get(q)
        by_qid[q] = us
        if not us:
            gaps.append(dict(qid=q, name=name, reason="no_unitid"))
        for u in us:
            school = schools[u]
            school["name"] = name
            absent = [k for k in metrics if k not in school["valid"]]
            if absent:
                gaps.append(dict(qid=q, name=name, unitid=u, opeid6=school["opeid6"],
                                 reason=school["match"], ipeds=school["ipeds"], noValid=absent))
        dump(stage / "schools" / f"{q}.json", dict(
            id=q, name=name, release=release, item="119", sourceRelease="FOS20261015 / C2025_A",
            institutions=[schools[u] for u in us], sources="../dictionary.json",
            status="mapped" if us else "no_unitid",
            displayRules="UNITID awards and one-to-one OPEID6 only. Never assign system values."))
    dump(stage / "index.json", dict(qid=by_qid, unitid=units, unallocatedOpeid6=by_ope))
    dump(stage / "gaps.json", gaps)
    report = dict(audit, release=release, generatedBJT="2026-12-19", denominator=len(by_qid),
                  mapped=len(units), noUnitid=[q for q, us in by_qid.items() if not us],
                  scopeCounts=Counter(s["match"] for s in schools.values()),
                  systemGroups=len(by_ope), metrics=summary, total=sum(totals.values()))
    dump(stage / "coverage.json", report)
    return paths, list(samples.values()), report


def reconcile(paths, samples):
    """Re-read sampled cells via an independent DictReader, including raw missing codes."""
    for filename, member in ((ALL, FOS), (IP, "c2025_a.csv")):
        wanted = defaultdict(list)
        for item in samples:
            if bool(item["opeid6"]) == (filename == ALL):
                for unit, row in item["sourceRows"]:
                    wanted[row].append((unit, item))
        with ZipFile(paths[filename]) as z, z.open(member) as stream:
            reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""))
            for number, row in enumerate(reader, 2):
                for u, i in wanted.pop(number, ()):
                    expected = dict(UNITID=u, CIPCODE=i["cipRaw"], **{i["field"]: i["raw"]})
                    if filename == ALL:
                        expected.update(OPEID6=i["opeid6"], CREDLEV=i["degree"])
                    else:
                        expected.update(AWLEVEL=i["degree"], MAJORNUM=i["major"],
                                        XCTOTALT=i["imputation"])
                    if any(row[k] != v for k, v in expected.items()):
                        raise ValueError(f"Sample mismatch at {member}:{number}")
                if not wanted:
                    break
        if wanted:
            raise ValueError(f"Truncated file {member}")


def validate(stage, paths, samples, report):
    reconcile(paths, samples)
    dump(stage / "reconciliation.json", samples)
    idx = json.loads((stage / "index.json").read_bytes())
    owners = [(u, s) for q in idx["qid"]
              for s in json.loads((stage / "schools" / f"{q}.json").read_bytes())["institutions"]
              for u in [s["unitid"]]]
    owners.extend((o, s) for o, s in idx["unallocatedOpeid6"].items())
    wanted = {i["key"]: i for i in json.loads((stage / "reconciliation.json").read_bytes())}
    for metric, counts in report["metrics"].items():
        spans = sorted((*s["ranges"][metric], owner) for owner, s in owners if metric in s["ranges"])
        keys = set()
        with (stage / "records" / (metric + ".jsonl")).open("rb") as f:
            for offset, count, owner in spans:
                if f.tell() != offset:
                    raise ValueError("Non-contiguous index")
                for _ in range(count):
                    r = json.loads(f.readline())
                    if (r["unitid"] or r["opeid6"]) != owner or r["metric"] != metric:
                        raise ValueError("Index mismatch")
                    if r["qid"] != idx["unitid"].get(r["unitid"]) or r["key"] in keys:
                        raise ValueError("Bad QID or duplicate key")
                    keys.add(r["key"])
                    if r["key"] in wanted and wanted.pop(r["key"]) != r:
                        raise ValueError("Sample serialization mismatch")
            if f.read(1) or len(keys) != counts["rows"]:
                raise ValueError("Unexpected record count")
    if wanted:
        raise ValueError("Sample missing from output")
    dump(stage / "manifest.json", hashes(stage))

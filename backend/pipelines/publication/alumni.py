"""Project a reviewed alumni decision onto an immutable site snapshot."""
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

from infra.exchange.bundle import File, digest, encode, path, publish, regular, require, sha

INDEX = "src/data/alumni.json"
LANGUAGES = {"zh", "en", "ja"}


def qid(value):
    require(isinstance(value, str) and re.fullmatch(r"Q[1-9][0-9]{0,14}", value), "invalid QID")
    return value


def text(value):
    require(isinstance(value, str) and value.strip() == value and 0 < len(value) <= 1024
            and value.isprintable() and "<" not in value and ">" not in value, "invalid alumni text")
    return value


def person_key(person, school=None):
    return digest(encode(["alumni", qid(person), qid(school) if school is not None else None]))


def references(schools):
    """The private approval retains the cell fingerprints across installations."""
    refs = defaultdict(set)
    for row in schools:
        school = qid(row["agent"]["schoolQid"])
        for item in row["agent"]["people"]:
            sprite = sha(row["media"]["sprite"]["sha256"])
            person = item["id"]
            for key in (person_key(person), person_key(person, school), sha(item["originalSha256"]),
                        sha(item["cropSha256"]), sha(item["creditId"]), sprite):
                refs[key].add((school, sprite))
    return refs


def affected(schools, denied):
    refs = references(schools)
    return {school: sprite for key in denied for school, sprite in refs.get(sha(key), ())}


def withdrawal(prior, keys):
    """Return only the proposed changes for review, never an approval."""
    rows = prior["alumni"]["schools"]
    denied = set(prior["withdrawn"]).union(sha(key) for key in keys)
    hit = affected(rows, denied)
    require(hit, "no active alumni match")
    denied.update(hit.values())
    removed = affected(rows, denied)
    retained = [row for row in rows if row["agent"]["schoolQid"] not in removed]
    return dict(withdrawn=sorted(denied), withdrawalWatermark=prior["withdrawalWatermark"] + 1,
                alumni=dict(baseVersion=sha(prior["siteVersion"]), schools=retained))


def progress(data, current, *, run, start, at, target, removed=(), first=1):
    """Private status JSONL after checking the installed version and receipt."""
    require(sha(data["siteVersion"]) == current, "inactive alumni version")
    rows = {row["agent"]["schoolQid"]: len(row["agent"]["people"]) for row in data["alumni"]["schools"]}
    removed = {qid(school) for school in removed}
    require(not rows.keys() & removed and len(rows) + len(removed) <= target, "invalid status schools")
    base = dict(live=data["scope"] == "public", run=run, start=start, at=at, source="publish",
                version=current, stage="withdraw" if removed else "publish", target=target,
                counts=dict(withdrawn=len(removed)))
    events = [dict(school=school, result="withdrawn") for school in sorted(removed)]
    events.extend(dict(school=school, result="published", people=n) if n else dict(school=school, result="empty")
                  for school, n in rows.items())
    return b"".join(encode(dict(base, seq=first+i, state="done" if i == len(events)-1 else "running",
                                **event)) + b"\n" for i, event in enumerate(events))


def credit(value, expected):
    require(value["creditId"] == expected and set(value) == {
        "creditId", "title", "sourceUrl", "author", "license", "licenseUrl", "modifications"
    }, "wrong alumni credit")
    for field in value.values():
        text(field)
    require(re.fullmatch(r"https://commons\.wikimedia\.org/wiki/File:[^\s?#\\]+", value["sourceUrl"]),
            "invalid alumni source")
    cc = "https://creativecommons.org/"
    licenses = {"CC0": [cc + "publicdomain/zero/1.0/"],
                "Public domain": [cc + "publicdomain/mark/1.0/", value["sourceUrl"] + "#Licensing"]}
    match = re.fullmatch(r"CC (BY(?:-SA)?) ([1-4]\.0|2\.5)", value["license"])
    if match:
        licenses[value["license"]] = [f"{cc}licenses/{match[1].lower()}/{match[2]}/"]
    require(value["licenseUrl"] in licenses.get(value["license"], ())
            and value["modifications"] == "Cropped, resized and combined into a WebP image.",
            "invalid alumni license")
    return value


def school_record(row):
    agent = row["agent"]
    school = qid(agent["schoolQid"])
    people = agent["people"]
    require(isinstance(people, list) and len(people) <= 16, "invalid alumni count")
    if not people:
        require(set(row) == {"agent"}, "unexpected empty school media")
        return None
    media = row["media"]
    sprite = media["sprite"]
    checksum = sha(sprite["sha256"])
    size = sprite["bytes"]
    require(type(size) is int and 0 < size <= 2**21 and media["universityId"] == school,
            "invalid alumni sprite")
    expected = dict(key=f"alumni/v1/{school}/{checksum}.webp", sha256=checksum, bytes=size,
                    width=480, height=150 * ((len(people) + 3) // 4))
    require(encode(row["readback"]) == encode(sprite) == encode(expected), "invalid sprite readback")
    ordered, credits = [], []
    ids, seen = set(), set()
    last = 0
    for i, (item, cell, source) in enumerate(zip(people, media["people"], media["credits"], strict=True)):
        person = qid(item["id"])
        key = sha(item["creditId"])
        rank = item["rank"]
        require(type(rank) is int and last < rank <= 100 and item["relationshipVerified"] is True
                and person not in ids and key not in seen, "invalid alumni selection")
        last = rank
        ids.add(person)
        seen.add(key)
        names, descriptions = item["names"], item["descriptions"]
        require(isinstance(names, dict) and names and names.keys() <= LANGUAGES
                and isinstance(descriptions, dict) and descriptions.keys() == LANGUAGES, "missing language")
        for value in (*names.values(), *descriptions.values()):
            text(value)
        rect = dict(x=i % 4 * 120, y=i // 4 * 150, width=120, height=150)
        require(encode(cell) == encode(dict(id=person, rank=rank, creditId=key, rect=rect,
                                           originalSha256=sha(item["originalSha256"]),
                                           cropSha256=sha(item["cropSha256"]))), "wrong alumni cell")
        ordered.append(dict(id=person, names=names, descriptions=descriptions, rect=rect,
                            relationshipVerified=True, creditId=key))
        credits.append(credit(source, key))
    return dict(universityId=school, sprite=sprite, people=ordered, credits=credits)


def project(root: Path, data):
    ranking = regular(path(root, f"public/data/{data['catalog']}/ranking.json"))
    ranked = {row["id"] for row in json.loads(ranking.read_bytes())["universities"]}
    rows = data["alumni"]["schools"]
    require(isinstance(rows, list), "invalid alumni input")
    seen, schools = set(), {}
    for row in rows:
        school = qid(row["agent"]["schoolQid"])
        require(school in ranked and school not in seen, "unknown or duplicate school")
        seen.add(school)
        record = school_record(row)
        if record:
            schools[school] = record
    require(not affected(rows, data["withdrawn"] + data["restricted"]), "denied alumni")
    return encode(dict(schema=1, release=data["catalog"], schools=schools))


def unchanged(files, sample):
    result = []
    for item in files:
        if item.name == INDEX:
            continue
        require("alumni" not in item.name.split("/") and not item.name.endswith("/alumni.json")
                and not item.name.startswith(f"public/media/{sample}/")
                and (not item.name.startswith(f"public/data/{sample}/")
                     or item.name == f"public/data/{sample}/ranking/core.json"), "legacy alumni sample")
        result.append(item)
    return result


def check_base(source, approval, data, files, *, upstream=None):
    base = sha(data["alumni"]["baseVersion"])
    raw = regular(path(source, "manifest.json")).read_bytes()
    require(digest(raw) == base, "wrong alumni base")
    before = json.loads(raw)
    previous = [File(**item) for item in before["files"]]
    require(all(before[key] == data[key] for key in ("scope", "sample", "catalog"))
            and unchanged(previous, data["sample"]) == unchanged(files, data["sample"]),
            "changed non-alumni members")
    withdrawn, restricted = set(data["withdrawn"]), set(data["restricted"])
    changed = withdrawn != set(before["withdrawn"]) or restricted != set(before.get("restricted", []))
    require(set(before["withdrawn"]) <= withdrawn and set(before.get("restricted", [])) <= restricted
            and data["withdrawalWatermark"] >= before["withdrawalWatermark"] + int(changed),
            "alumni withdrawal regression")
    if any(item.name == INDEX for item in previous):
        raw = regular(path(approval.parent, base + ".json")).read_bytes()
        require(upstream is None or digest(raw) == upstream, "wrong prior approval")
        prior = json.loads(raw)
        require(prior["siteVersion"] == base and project(source, prior) == regular(path(source, INDEX)).read_bytes(),
                "wrong prior alumni")
        schools = prior["alumni"]["schools"]
        for denied in (withdrawn, restricted):
            require(set(affected(schools, denied).values()) <= denied, "unblocked alumni sprite")
        covered = {row["agent"]["schoolQid"] for row in data["alumni"]["schools"]}
        require(all(not row["agent"]["people"] or row["agent"]["schoolQid"] in covered
                    or row["media"]["sprite"]["sha256"] in withdrawn | restricted for row in schools),
                "unexplained alumni removal")


def stage_snapshot(source, stage, approval, data):
    raw = regular(path(source, "manifest.json")).read_bytes()
    require(digest(raw) == sha(data["alumni"]["baseVersion"]), "wrong alumni base")
    members = [File(**item) for item in json.loads(raw)["files"]]
    files = unchanged(members, data["sample"])
    check_base(source, approval, data, files)
    for item in files:
        target = path(stage, item.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(regular(path(source, item.name)), target)
        require(File.inspect(stage, item.name) == item, "damaged base member")
    publish(path(stage, INDEX), project(stage, data))

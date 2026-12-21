"""Prioritize representative scenes from bounded metadata, before JPEG requests."""

import re
from collections import Counter

from . import discover
from .fetch import save
from .fingerprints import source_id
from .sources import landmark_anchors

BUILDING = re.compile(
    r"\b(?:hall|buildings?|library|auditorium|laboratory|tower|museum|facult\w+|"
    r"institute|bibliothek|bibliotek\w*|hauptgebäude|gebäude|department|school|centre|center|"
    r"entrance|gate|stadium|gymnasium|dormitory|fountain|chapel|observatory|universitetshuset)\b|"
    r"图书馆|圖書館|大楼|大樓|教学楼|教學樓|礼堂|禮堂|校门|校門|体育馆|实验楼|学院|学部|研究所|钟楼|大门|博物馆"
)
SCENE = re.compile(
    r"\b(?:panorama\w*|quadrangle|courtyard|campus|gardens?|aerial|grounds|park|lawn|lake|"
    r"hauptcampus|außenansicht|exterior|universitätsplatz)\b|校园|校園|校区|校區|广场|全景|鸟瞰|草坪|湖"
)
DETAIL = re.compile(
    r"\b(?:signs?|signage|plaques?|statues?|sculptures?|bust|memorial|detail\w*|lamps?|lights?|"
    r"chandelier|ornament\w*|relief|close.up|construction|renovation|fence|scaffolding|"
    r"skyline|cityscape|graffiti|stolperstein\w*|schild|baustelle|denkmal|portrait|"
    r"conference|festival|ceremony|equipment|painting|poster|students?|group|team|event)\b|"
    r"雕塑|塑像|雕像|铭牌|标牌|标志|局部|细节|施工|围挡|合影|讲座|活动|纪念碑|路牌"
)


def score(c, names, plan):
    title = source_id(c.title).rsplit(".", 1)[0]
    subject = (title + " " + c.description[:220]).casefold()
    score = 2 if c.width >= c.height else 0
    if any(n and n.casefold() in subject for n in names.values() if isinstance(n, str)):
        score += 3
    if any(len(n) >= 6 and n.casefold() in subject for n in plan.get("landmarks", [])):
        score += 4
    if BUILDING.search(subject):
        score += 6
    if SCENE.search(subject):
        score += 4
    if DETAIL.search(subject) or re.search(
        r"\b(?:stamp|garage|parking|car park|construction sites?)\b",
        subject + " " + c.categories.casefold(),
    ):
        score -= 15
    if re.search(r"\b(interior|inside|innenansicht|interiör)\b|室内|内部", subject):
        score -= 4
    # Keep only one view per title series in the first pass.
    group = re.sub(
        r"\b(?:\d+|[a-z]|p\d+|img\d+|dsc\w*\d+|copy|view|front|rear|east|west|north|south)\b", " ", title
    )
    group = re.sub(r"[\W_]+", " ", group).strip()
    return score, group or title


def ranked(batches, capture, index, qid, names, plan, anchors, limit, run_id):
    pool = []
    seen = set()
    for batch in batches:
        for entry in batch:
            p, key, label = entry
            c = discover._page_to_candidate(qid, p)
            if not c:
                continue
            action, _ = discover.decide(c, anchors + list(landmark_anchors(plan, names, c.categories)))
            eligible = (
                action == "selected"
                and c.mime == "image/jpeg"
                and c.metadata["thumb"]
                and not index.known(c)
            )
            if eligible:
                seen.add(c.source_url)
            points, group = score(c, names, plan)
            pool.append(
                (
                    entry,
                    {
                        "title": c.title,
                        "source": c.source_url,
                        "method": label,
                        "metadata": key,
                        "eligible": bool(eligible),
                        "score": points,
                        "group": group,
                        "position": len(pool) + 1,
                    },
                )
            )
        if len(seen) >= min(40, 2 * limit):
            break
    counts = Counter()
    for _, row in sorted(pool, key=lambda pair: -pair[1]["score"]):
        row["priority"] = row["score"]
        if row["eligible"]:
            row["priority"] -= 12 * counts[row["group"]]
            counts[row["group"]] += 1
    pool.sort(key=lambda pair: -pair[1]["priority"])
    save(capture.root / "runs" / run_id / (qid + "-order.json"), [row for _, row in pool])
    yield [entry for entry, _ in pool]

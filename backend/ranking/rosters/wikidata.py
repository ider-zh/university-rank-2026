"""Build a seed-only release from an audited Wikidata query space."""
import argparse
import gzip
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from backend.pipelines.graph import pool
from backend.pipelines.graph.seed_pipeline_common import file_sha, literal, settings, sql
from backend.ranking import offline
from . import roster_client as client
from .build import pack, schedule
from .roster_client import decode, digest, membership, require

# Wikipedia database prefixes reviewed against the 20261207 site_key inventory.
WIKIPEDIA = frozenset(lang + "wiki" for lang in """
aa ab ace ady af ak als alt am ami an ang ann anp ar arc ary arz as ast atj av avk awa ay az azb
ba ban bar bat_smg bbc bcl bdr be be_x_old bew bg bh bi bjn blk bm bn bo bol bpy br bs btm bug bxr
ca cbk_zam cdo ce ceb ch cho chr chy ckb co cr crh cs csb cu cv cy da dag de dga din diq dsb dtp dty dv dz
ee el eml en eo es et eu ext fa fat ff fi fiu_vro fj fo fon fr frp frr fur fy
ga gag gan gcr gd gl glk gn gom gor got gpe gu guc gur guw gv ha hak haw he hi hif ho hr hsb ht hu hy hyw hz
ia iba id ie ig igl ii ik ilo inh io is isv it iu ja jam jbo jv
ka kaa kab kai kaj kbd kbp kcg kg kge ki kj kk kl km kn knc ko koi kr krc ks ksh ku kus kv kw ky
la lad lb lbe lez lfn lg li lij lld lmo ln lo lrc lt ltg lv mad mag mai map_bms mdf mg mh mhr mi min mk ml
mn mni mnw mos mr mrj ms mt mus mwl my myv mzn na nah nap nds nds_nl ne new ng nia nl nn no nov nqo nr nrm nso nup nv ny
oc olo om or os pa pag pam pap pcd pcm pdc pfl pi pih pl pms pnb pnt ppl ps pt pwn qu
rki rm rmy rn ro roa_rup roa_tara rsk ru rue rw sa sah sat sc scn sco sd se sg sh shi shn si simple sk skr sl sm smn sn so sq sr srn ss st stq su sv sw syl szl szy
ta tay tcy tdd te tet tg th ti tig tk tl tly tn to tok tpi tr trv ts tt tum tw ty tyv
udm ug uk ur uz ve vec vep vi vls vo wa war wo wuu xal xh xmf yi yo za zea zgh zh zh_classical zh_min_nan zh_yue zu
""".split())


def seed_rows(space, cli, work, schools):
    projection = work / "pool/projection"
    links = work / "links.parquet"
    countries = work / "countries.parquet"
    script = settings(work, threads=4, memory="8GB") + f"""
    ATTACH {literal(space / 'query.duckdb')} AS wd (READ_ONLY);
    CREATE TEMP TABLE ids AS SELECT qid FROM {literal(projection / 'hits.parquet')}
        UNION SELECT qid FROM {literal(projection / 'medical.parquet')};
    COPY (SELECT entity_id, site_key, title FROM wd.sitelinks SEMI JOIN ids ON entity_id=qid
          WHERE site_key IN ({','.join(map(literal, sorted(WIKIPEDIA)))})) TO {literal(links)};
    CREATE TEMP TABLE locations AS
        SELECT qid, target_entity_id FROM {literal(projection / 'facts.parquet')} WHERE property_id='P17'
        UNION SELECT qid, target_entity_id FROM {literal(projection / 'medical.parquet')} WHERE property_id='P17';
    COPY (WITH codes AS (
        SELECT entity_id, json_extract_string(datavalue_json,'$.value') AS iso FROM wd.statements
        WHERE property_id='P297' AND rank IN ('normal','preferred') AND snaktype='value'
        QUALIFY rank='preferred' OR NOT bool_or(rank='preferred') OVER (PARTITION BY entity_id)
    ) SELECT qid, min(iso) FROM locations LEFT JOIN codes ON target_entity_id=entity_id
      GROUP BY qid HAVING count(DISTINCT target_entity_id)=1 AND count(DISTINCT iso)=1
        AND regexp_full_match(min(iso),'[A-Z]{{2}}')) TO {literal(countries)};
    """
    sql(cli, work / "sites.duckdb", script, work / "execution")
    titles = defaultdict(dict)
    with duckdb.connect() as db:
        codes = dict(db.read_parquet(str(countries)).fetchall())
        for q, site, title in db.read_parquet(str(links)).fetchall():
            require(q in schools and site not in titles[q], "foreign or duplicate sitelink")
            titles[q][site] = (title or "").strip()
    rows = {}
    for q, pages in titles.items():
        preferred = [pages[k] for k in ("enwiki", "zhwiki", "jawiki") if pages.get(k)]
        title = preferred[0] if preferred else next((pages[k] for k in sorted(pages) if pages[k]), q)
        rows[q] = dict(qid=q, title=title, aliases=sorted({title, *preferred}), country=codes.get(q, "ZZ"),
                       pool=schools[q]["pool"], hasWikipedia=True)
    return rows


def write_release(root, schools, rows, pins):
    folder = root / "pending"
    seeds = folder / "university_seeds"
    seeds.mkdir(parents=True)
    ids = set(schools)
    plan = dict(base=pins["day"], ids=membership(ids),
                rows=[[q, *step] for q in sorted(ids) for step in schools[q]["schedule"]
                      if step[0] != pins["day"] or step[1] != "allow"])
    rules = pack(plan)
    (folder / "lifecycle.json").write_bytes(rules)
    files = {"lifecycle.json": digest(rules)}
    periods = {}
    prepared = {q: pack(rows[q]) + b"\n" for q in sorted(rows)}
    for stamp, eligible, blocked in schedule(plan, ids):
        selected = eligible & rows.keys()
        name = f"university_seeds/{stamp}.jsonl.gz"
        raw = gzip.compress(b"".join(prepared[q] for q in sorted(selected)), mtime=0)
        (folder / name).write_bytes(raw)
        files[name] = digest(raw)
        periods[stamp] = dict(file=name, count=len(selected), site=len(selected), qidDigest=membership(selected),
                              pools=Counter(rows[q]["pool"] for q in selected), excluded=blocked["exclude"],
                              held=blocked["review"], withoutWikipedia=len(eligible - selected))
    universe = dict(count=len(ids), qidDigest=plan["ids"], pools=Counter(s["pool"] for s in schools.values()))
    manifest = dict(schema="unirank-rosters-v1", scope="university_seeds", publication_allowed=False,
                    pins=pins, university_universe=universe, university_seeds=periods, files=files)
    body = pack(manifest) + b"\n"
    version = digest(body)
    (folder / "manifest.json").write_bytes(body)
    (root / "releases").mkdir()
    folder.rename(root / "releases" / version)
    return version


@contextmanager
def linked_root(release: Path):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "releases").symlink_to(release.parent.resolve(), target_is_directory=True)
        (root / "current").symlink_to(release.resolve(), target_is_directory=True)
        yield root


def retain_names(release: Path, day: date, rows, pins):
    with linked_root(release) as root:
        bundle = client.read_bundle(root, day.isoformat())
        names = client.seed_catalog(bundle)
        file = bundle[2]["file"]
        raw = client.verified(bundle, file)
        pins["names"] = dict(release=bundle[0].name, file=file, sha256=digest(raw))
        for line in gzip.decompress(raw).splitlines():
            item = decode(line)
            q = item["qid"]
            if q in rows:
                title = item["title"].strip()
                require(title and title in names[q], "invalid prior title")
                rows[q].update(title=title, aliases=sorted(names[q].union(rows[q]["aliases"])))


def verify(release: Path):
    with linked_root(release) as root:
        doc = decode((release / "manifest.json").read_bytes())
        initial = client.read_bundle(root, doc["pins"]["day"])
        client.verified(initial, "lifecycle.json")
        for stamp in doc["university_seeds"]:
            bundle = client.read_bundle(root, stamp)
            period = bundle[2]
            raw = client.verified(bundle, period["file"])
            catalog = client.seed_catalog(bundle)
            require(len(catalog) == period["site"] and all(decode(line)["hasWikipedia"] is True
                    for line in gzip.decompress(raw).splitlines()), "invalid Wikipedia seeds")
            require(sum(period[k] for k in ("count", "excluded", "held", "withoutWikipedia"))
                    == doc["university_universe"]["count"], "seed count mismatch")


def build(space: Path, manifest_sha256: str, classes: Path, output: Path, cli: Path, day: date, taxonomy: Path,
          names_from: Path | None = None):
    with offline.stage(output) as root:
        work = root.parent
        source = work / "pool"
        pool.build(space, manifest_sha256, classes, source, cli, day, taxonomy)
        _, schools = offline.load_pool(source)
        pins = decode((source / "manifest.json").read_bytes())["inputs"]
        pins["rules"]["wikidata.py"] = file_sha(__file__)
        pins["wikipediaSites"] = digest(pack(sorted(WIKIPEDIA)))
        rows = seed_rows(space.resolve(), cli.resolve(), work, schools)
        if names_from:
            retain_names(names_from, day, rows, pins)
        require(file_sha(space / "manifest.json") == manifest_sha256
                and file_sha(space / "query.duckdb") == pins["database"], "changed source")
        version = write_release(root, schools, rows, pins)
        verify(root / "releases" / version)
    return version


def beijing_day(value):
    day = date.fromisoformat(value)
    require(day.isoformat() == value, "expected YYYY-MM-DD")
    return day


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("space", type=Path)
    parser.add_argument("manifest_sha256")
    parser.add_argument("classes", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--taxonomy", type=Path, required=True)
    parser.add_argument("--names-from", type=Path, help="Verified roster release for title and alias retention")
    parser.add_argument("--as-of", dest="day", type=beijing_day, required=True)
    print(build(**vars(parser.parse_args())))

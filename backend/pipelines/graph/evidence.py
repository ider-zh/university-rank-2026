"""Project lifecycle claims and inspect raw entities only for qualified statements."""
import json
from collections import defaultdict
from pathlib import Path

import duckdb

from backend.ranking.lifecycle import ACTIVE, DEFUNCT
from backend.ranking.rosters.roster_client import digest, require
from .seed_pipeline_common import literal, settings, sql


def project_evidence(space, projection, classes, output, cli):
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    path = lambda name: literal(output / name)
    source = literal(space / 'batches/part-*/statements/*.parquet')
    script = settings(output, threads=4, memory="8GB") + f"""
    ATTACH {literal(space / 'query.duckdb')} AS wd (READ_ONLY);
    CREATE TEMP TABLE accepted AS SELECT qid FROM read_json_auto({literal(classes)});
    CREATE TEMP TABLE med AS FROM {literal(projection / 'medical.parquet')};
    CREATE TEMP TABLE ids AS SELECT qid FROM {literal(projection / 'hits.parquet')}
        UNION SELECT qid FROM med;
    CREATE TEMP VIEW idx AS SELECT * FROM read_parquet({source}, filename=true);
    CREATE TEMP TABLE claims AS
        SELECT entity_id AS q, statement_id AS sid, property_id AS prop, rank, snaktype AS snak,
               datavalue_json, target_entity_id, qualifier_property_count AS n, filename
        FROM idx SEMI JOIN ids ON entity_id=qid
        WHERE property_id IN ('P576','P1366','P7888','P582')
           OR (property_id='P31' AND target_entity_id IN ({','.join(map(literal, sorted(DEFUNCT)))}));
    CREATE TEMP TABLE targets AS SELECT DISTINCT target_entity_id AS qid FROM claims
        WHERE prop IN ('P1366','P7888') AND target_entity_id IS NOT NULL;
    INSERT INTO claims SELECT entity_id,statement_id,property_id,rank,snaktype,
        datavalue_json,target_entity_id,qualifier_property_count,filename
        FROM idx SEMI JOIN targets ON entity_id=qid WHERE property_id='P571';
    COPY (SELECT * FROM claims ORDER BY q,prop,sid) TO {path('claims.parquet')};
    COPY (SELECT s.statement_id, s.rank FROM wd.statements s SEMI JOIN med m
        ON s.statement_id=m.statement_id AND s.entity_id=m.qid AND s.property_id=m.property_id
           AND s.datavalue_json=m.datavalue_json
        WHERE s.property_id IN ('P31','P17','P749','P361','P1366','P576','P7888','P582','P571','P856')
          AND s.rank IN ('normal','preferred') AND s.snaktype='value' ORDER BY s.statement_id)
        TO {path('medical-ranks.parquet')};
    COPY (SELECT entity_id AS qid, language, text FROM wd.terms SEMI JOIN ids ON entity_id=qid
        WHERE kind='description' AND language IN ('zh','en') ORDER BY qid,language)
        TO {path('descriptions.parquet')};
    CREATE TEMP TABLE edges AS SELECT entity_id AS child, target_entity_id AS parent, statement_id, rank
        FROM wd.statements WHERE property_id='P279' AND rank IN ('normal','preferred')
        AND snaktype='value' AND target_entity_id IS NOT NULL;
    COPY (WITH RECURSIVE reachable(qid) AS (
        SELECT qid FROM accepted UNION SELECT child FROM edges JOIN reachable ON parent=qid
    ) SELECT DISTINCT child, parent, statement_id, rank FROM edges JOIN reachable ON parent=qid
      WHERE child NOT IN (SELECT qid FROM accepted) ORDER BY child,parent,statement_id)
        TO {path('class-proposals.csv')} (HEADER);
    """
    sql(cli, output / "work.duckdb", script, output / "execution")


def lifecycle_claims(db: duckdb.DuckDBPyConnection, evidence: Path):
    by_id = {}
    pending = defaultdict(list)
    for q, sid, prop, rank, snak, value, _, n, filename in db.read_parquet(
            str(evidence / "claims.parquet")).fetchall():
        require(sid.upper().startswith(q + '$') and sid not in by_id, "invalid statement identity")
        row = dict(q=q, sid=sid, prop=prop, rank=rank, snak=snak,
                   data=json.loads(value) if value else None, qualifiers={})
        by_id[sid] = row
        if n and rank in ACTIVE and snak == 'value':
            shard = Path(filename).parent.parent
            pending[shard, q].append((row, n))
    for (shard, q), items in sorted(pending.items()):
        (raw, sha), = db.execute("SELECT raw_json,entity_sha256 FROM read_parquet(?) WHERE entity_id=?",
                                 [str(shard / 'entities/*.parquet'), q]).fetchall()
        require(digest(raw.encode()) == sha, "corrupt raw entity")
        entity = json.loads(raw)
        require(entity['id'] == q, "wrong raw entity")
        for row, n in items:
            claim, = (c for c in entity['claims'][row['prop']] if c['id'] == row['sid'])
            require(claim['rank'] == row['rank'] and claim['mainsnak']['datavalue'] == row['data']
                    and len(claim['qualifiers']) == n, "qualifier index mismatch")
            row.update(qualifiers=claim['qualifiers'], entity_sha=sha)
    return by_id

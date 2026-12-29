"""Build a complete local P279 graph and P31 counts for agent-led seed discovery."""
import argparse
import subprocess
from pathlib import Path

from .seed_pipeline_common import bind_source, file_sha, literal, read, save, settings, sql


def prepare(args):
    root = Path(args.output).resolve(); root.mkdir(parents=True, exist_ok=False)
    source = bind_source(args.space); save(root / 'source-binding.json', source)
    version = subprocess.check_output([args.duckdb, '--version'], text=True).strip()
    if not version.startswith('v2.0.0 '): raise ValueError('Pinned DuckDB 2.0.0 required')
    config = {'stage': 'complete_local_class_graph', 'duckdb_version': version,
        'duckdb_sha256': file_sha(args.duckdb), 'code_sha256': file_sha(__file__),
        'source_manifest_sha256': source['root_manifest_sha256'], 'threads': args.threads,
        'memory_limit': args.memory, 'status': 'running', 'publication_allowed': False}
    save(root / 'graph-status.json', config)
    script = settings(root, threads=args.threads, memory=args.memory)
    script += f"ATTACH {literal(Path(args.space).resolve()/'query.duckdb')} AS wd (READ_ONLY);\n"
    script += Path(__file__).with_name("taxonomy.sql").read_text()
    script += f"COPY (SELECT * FROM subclass_edges ORDER BY child_qid,parent_qid) TO {literal(root/'subclass_edges.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD);\n"
    script += f"COPY (SELECT * FROM instance_type_counts ORDER BY class_qid) TO {literal(root/'instance_type_counts.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD);\n"
    # Supply ancestors and sibling roots as proposals. The Agent decides whether
    # broader higher-education roots fit; Q3918 is not the permanent whitelist.
    script += """
CREATE TABLE root_neighborhood AS WITH RECURSIVE parents(qid,depth,path) AS (
 SELECT 'Q3918',0,['Q3918']
 UNION ALL SELECT e.parent_qid,p.depth+1,list_append(p.path,e.parent_qid)
 FROM parents p JOIN subclass_edges e ON p.qid=e.child_qid
 WHERE p.depth<2 AND e.rank IN ('normal','preferred') AND e.snaktype='value'
 AND e.parent_qid IS NOT NULL AND NOT list_contains(p.path,e.parent_qid)
) SELECT qid,min(depth) AS depth FROM parents GROUP BY qid;
CREATE TABLE root_context AS SELECT e.entity_id,e.raw_json,e.entity_sha256
FROM wd.entities e JOIN root_neighborhood n ON e.entity_id=n.qid;
"""
    script += f"COPY (SELECT * FROM root_context) TO {literal(root/'root_context.jsonl')} (FORMAT JSON);\n"
    script += f"COPY (SELECT e.child_qid,e.parent_qid,e.statement_id,c.active_instances FROM subclass_edges e LEFT JOIN instance_type_counts c ON e.child_qid=c.class_qid WHERE e.parent_qid IN(SELECT qid FROM root_neighborhood WHERE depth<=1) AND e.rank IN('normal','preferred')) TO {literal(root/'root_neighbor_edges.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD);\n"
    script += f"COPY (SELECT (SELECT count(*) FROM subclass_edges) AS subclass_statements,(SELECT count(*) FROM instance_type_counts) AS instance_classes,(SELECT count(*) FROM root_context) AS root_context_entities) TO {literal(root/'graph-counts.json')} (FORMAT JSON,ARRAY true);\n"
    sql(args.duckdb, root / 'seed-work.duckdb', script, root / 'graph-build')
    config.update(status='complete', counts=read(root / 'graph-counts.json')[0],
        files={p.name: file_sha(p) for p in root.glob('*.parquet')})
    save(root / 'graph-status.json', config)
    print(config['counts'], flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--space', required=True); p.add_argument('--output', required=True)
    p.add_argument('--duckdb', required=True); p.add_argument('--threads', type=int, default=44)
    p.add_argument('--memory', default='256GB'); prepare(p.parse_args())

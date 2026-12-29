"""Full local label-only recall channel; never automatic semantic acceptance."""
import argparse
from pathlib import Path
from .seed_pipeline_common import bind_source, file_sha, literal, read, save, settings, sql

# Retrieval terms, not an accepted ontology or entity classification rule.
PATTERN = r'(?i)(universit|college|collegium|polytech|hochschul|conservato|acad[eé]m|akad[eé]m|大学|大學|高等|学院|學院|专科|專科|университет|колледж|جامع[ةه]|대학교|มหาวิทยาลัย|đại học|विश्वविद्यालय|বিশ্ববিদ্যালয়)'


def run(args):
    root = Path(args.root).resolve(); source = read(root / 'source-binding.json')
    bound = bind_source(source['query_space'])
    if bound['root_manifest_sha256'] != source['root_manifest_sha256']: raise ValueError('Source manifest changed')
    save(root / 'name-recall-status.json', {'status': 'running', 'retrieval_only': True, 'pattern': PATTERN,
        'runner_sha256': file_sha(__file__), 'publication_allowed': False})
    script = settings(root)
    script += f"ATTACH {literal(Path(source['query_space'])/'query.duckdb')} AS wd (READ_ONLY);\n"
    script += f"""CREATE TABLE name_candidates AS SELECT entity_id,
        list(DISTINCT language ORDER BY language) AS match_languages
        FROM wd.terms WHERE kind='label' AND regexp_matches(text,{literal(PATTERN)})
        GROUP BY entity_id;
    CREATE TABLE name_candidate_types AS SELECT DISTINCT s.target_entity_id AS qid
        FROM wd.statements s JOIN name_candidates n ON s.entity_id=n.entity_id
        WHERE s.property_id='P31' AND s.snaktype='value' AND s.target_entity_id IS NOT NULL;
    COPY (SELECT count(*) AS label_candidates FROM name_candidates) TO {literal(root/'name-recall-counts.json')} (FORMAT JSON,ARRAY true);
    COPY (SELECT * FROM name_candidate_types ORDER BY qid) TO {literal(root/'name_candidate_types.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD);
    """
    sql(args.duckdb, root / 'seed-work.duckdb', script, root / 'name-recall-build')
    save(root / 'name-recall-status.json', {'status': 'complete', 'retrieval_only': True,
        'counts': read(root / 'name-recall-counts.json')[0], 'pattern': PATTERN, 'publication_allowed': False})


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--root', required=True)
    p.add_argument('--duckdb', required=True); run(p.parse_args())

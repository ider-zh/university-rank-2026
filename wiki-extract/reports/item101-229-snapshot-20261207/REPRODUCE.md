# 229 完整快照对齐复现说明

时间：2026-12-21。仅通过 SSH 在 229 上执行只读 `SELECT`，未修改快照、数据库或 Orca 数据，未调用模型，未发起 live Wikipedia/Wikidata 请求。

## 快照

- 根目录：`/mnt/nvme1/wikidata-research/full-20261207`
- `status.json`：`scan_complete=true`、`status=complete`、`publication_allowed=false`
- 完成审计：`completion-audit-20261219T005623.186544224Z/report.json`，`status=passed`
- 源 dump：`wikidata-20261207-all.json.bz2`
- source sha256：`3b7e02fd4160e06d3246330c836f3d6c3a7d8b89933a792c1af8c88f4e836ab7`
- 兼容 DuckDB：`/home/ider/wikidata-research/data/tools/duckdb-2.0.0/duckdb`（系统 DuckDB 1.4 无法读取 v2 query.duckdb；本查询直接读 Parquet）
- 远端会话需提高文件句柄：`ulimit -n 1048576`

## 查询 1：目标标签 statements

```sql
SET threads=4;
SET enable_progress_bar=false;
SELECT entity_id AS qid,
       property_id AS property,
       statement_id,
       rank,
       target_entity_id AS target,
       qualifier_property_count AS qualifier_count
FROM read_parquet('/mnt/nvme1/wikidata-research/full-20261207/batches/part-*/statements/*.parquet')
WHERE property_id IN ('P463','P1416')
  AND target_entity_id IN ('Q49113','Q2502602','Q1970502')
  AND entity_id IN (
    'Q1061104','Q1074103','Q13371','Q1432030','Q15142','Q160302','Q161562',
    'Q168756','Q16952','Q16955','Q170027','Q174570','Q174710','Q178972',
    'Q189022','Q190080','Q193196','Q193727','Q34433','Q35794','Q41506',
    'Q457281','Q4881210','Q49108','Q49213','Q495015','Q604470','Q622664',
    'Q739627','Q864855','Q955764'
  )
ORDER BY qid, property, target, statement_id;
```

结果保存为 `claims-20261207.json`。

## 查询 2：实体与目标实体 revision

```sql
SET threads=4;
SET enable_progress_bar=false;
SELECT entity_id AS qid, lastrevid, modified
FROM read_parquet('/mnt/nvme1/wikidata-research/full-20261207/batches/part-*/entities/*.parquet')
WHERE entity_id IN (
  -- 同上 31 个 QID，以及 Q49113、Q2502602、Q1970502
)
ORDER BY qid;
```

结果保存为 `revisions-20261207.json`。

## 本地对账

```powershell
python -B scripts/align_item101_snapshot.py `
  --old-records '<wiki-gate-integration>/wiki-extract/reports/pilot-31-review/tag-records.jsonl' `
  --claims 'reports/item101-229-snapshot-20261207/claims-20261207.json' `
  --revisions 'reports/item101-229-snapshot-20261207/revisions-20261207.json' `
  --metadata 'reports/item101-229-snapshot-20261207/snapshot-metadata.json' `
  --out-json 'reports/item101-229-snapshot-20261207/claim-alignment.json' `
  --out-md 'reports/item101-229-snapshot-20261207/claim-alignment.md'
```

## 解释边界

- 16 条旧 `asserted=true` 记录的 `statement_id`、rank 与零 qualifier 属性计数均稳定；77 条旧无目标 claim 记录在新投影中仍无目标 claim。
- 源实体和 985 目标实体的 `lastrevid` 已随快照日期推进；claim ID 稳定不等于实体内容未变，仍需保留 revision/time 边界。
- statements 表只暴露 `qualifier_property_count`。本次命中均为 0，等价于旧契约要求的空 qualifier map；若未来出现非零计数，应解析 `entities.raw_json` 中的完整 qualifiers/references。
- `publication_allowed=false` 未改变；该结果只能作为内部复核与联调对齐证据，不能作为公开发布授权。
- 不改变 `decision`、`evidence_state`、Wikipedia quote/offset/sha256、period 判定；`period_verified` 仍为 false。

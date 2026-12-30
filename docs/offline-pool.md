# 离线高校候选与排名复算

单独构建 Wikipedia 采集名单见[从 Wikidata 生成 university_seeds](wikidata-seeds.md)。

使用仓库的 Python 管道环境和可读取快照的 DuckDB CLI。在私有目录设置 `SPACE`（完整审计库）、`REVIEW`（同版类别审核目录）、`CLI`、`SHA`（已核准的 manifest.json SHA-256）、`DAY`（北京时间 YYYY-MM-DD）、`RUN`（本次批次号）、`OUT`（新目录的绝对路径）与 `UNIRANK_DIST`（冻结评分目录）。隔离验证设 `STATUS_ENABLED=0`。

```sh
python -m backend.pipelines.batch pool "$RUN" "$SPACE" "$SHA" \
  "$REVIEW/accepted_institution_classes.json" "$OUT/pool" \
  --taxonomy "$REVIEW/taxonomy_decisions.json" --cli "$CLI" --as-of "$DAY"
python -m backend.pipelines.batch rerank "$RUN" "$OUT/pool" "$OUT/rank" --snapshot 20251201
```

- 两步各自写新目录，成功后改名，拒绝覆盖。核对各自的 `manifest.json`、版本、文件摘要与分阶段计数。批处理沿用 graph 和 ranking 两个模块。
- `pool/candidates.jsonl` 每个 QID 一条。直接类型命中、三榜 ID 和医学补充用于召回。P279 仅生成 `new-classes.json` 与边证据。原始投影、声明等级、后继成立日期、限定词及判定时间表分别保存在 projection、evidence、lifecycle.jsonl 和候选记录内。
- `extract.json` 按原主体生命周期筛选。`send.json` 另核高教身份和范围。院系、校区或池内隶属线索待核。复核文件通过 `--scope` 传入，格式为 `{"input":"首次无复核运行的版本摘要","reviews":{"Q1":{"finding":"independent","reference":"证据索引","periodVerified":true,"nonOverlapping":true}}}`。独立办学须有同期、同指标、产出不重叠的核验记录。已证实校内单位或重叠时用 `internal-unit` 或 `overlapping-output` 并附证据索引。
- `rank/decisions.jsonl` 保留每校评分覆盖、旧身份判断和质量缺项。`legacy.json` 与 `ranking.json` 使用同批既有分数重排，`changes.json` 给出进出和名次变化。缺分、评分冲突及旧身份反证单列。输出只供离线比对，不写发布目录、名册或指针。

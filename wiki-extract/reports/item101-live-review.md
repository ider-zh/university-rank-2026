# item 101 · 227 联调首轮复核与记录/接口兼容补齐报告

分支 `jack/unirank-wiki-extract`（当前提交 `afd83f7`）。上游材料只读取自联调分支本地提交
`018269352cbc9ce4c0ff6521094d061fcc4ef8cd` 的 `wiki-extract/reports/live-227/`（`git show`，未改联调分支）。

数据来源为其 227 联调提交；`20261026` 快照 `publication_allowed=false`，仅供内部核验，不进入发布。

## 0 声明

- 未 push；未改 `jack/wiki-gate-integration` 分支；未改榜单与 ranking / manifest / release 指针。
- 未在本机发起 live 实跑（网关源 IP 白名单仅 192.168.1.227，本机访问会 403；首轮 live 由联调分支负责）。
- 未改判定语义：哈佛 ivy 与北大 985/211 仍 `supported` + `dual_source`，MIT 与清华仍 `unknown`，冲突仍 `review`，985/211 独立判定。
- 缺口如实记录，未标通过。

## 1 五例逐例核对表

判定轴使用本分支规范词表：`decision`（结论轴）/ `evidence_state`（证据轴）。
Wikipedia 侧字段来自 `proof.json` 的 `item103`（原句/偏移/uri/状态）与 `pages`（pageid/revid/revision_timestamp/retrieved_at/body_sha256）。
Wikidata 侧字段来自 `item103.wikidata`。

| 案例 | Wikipedia 侧 | Wikidata 侧（20261026） | 判定 | 离线已核 | 无法离线核 |
| --- | --- | --- | --- | --- | --- |
| 哈佛 ivy（Q13371） | en 1389574589，pageid 18426501，rev 时间 2026-12-04T14:28:35Z，抓取 2026-12-18T11:38:54Z，sha 078f59ce…；原句「'''Harvard University''' is a [[…]] [[Ivy League]] [[research university]]…」偏移 9435，状态 positive | P463→Q49113，claim Q13371$047fc530-4dbd-d6c7-effe-ce3abaf2b8b8，rank normal，qualifiers {}，lastrevid 2560802993，target_lastrevid 2549827129，checked 21 | supported / dual_source | 原句、语言、偏移、uri、pageid、revid、revision_timestamp、retrieved_at、body_sha256；claim/property/object/qualifiers/rank/lastrevid/target_lastrevid；判定口径 | 原句与完整正文逐字对应（正文与模型缓存留 227 临时目录未入库）；模型判断原文 |
| 北大 985（Q16952） | en 1388081922（pageid 72296，sha c3c4adf1…）原句「The university is part of [[Project 211]], [[Project 985]]…」偏移 3719，positive；zh 95732263（pageid 4423，sha c8c9f810…）原句「…原“[[985工程]]”、原“[[211工程]]”重点建设大学」偏移 4292，positive | P1416→Q2502602，claim Q16952$074b3965-40c2-ebb3-6a00-13729549b662，rank normal，qualifiers {}，lastrevid 2547941186，target_lastrevid 2559207921，checked 12 | supported / dual_source | 同上 | 同上（zh/en 两条原句各自与各自语言正文的逐字对应） |
| 北大 211（Q16952） | 与 985 同一对页（en 1388081922 + zh 95732263），原句同句、同偏移 | P1416→Q1970502，claim Q16952$E47A301E-1496-4E84-A453-11D77F2EC11B，rank normal，qualifiers {}，lastrevid 2547941186，target_lastrevid 2560412837，checked 12 | supported / dual_source | 985/211 独立判定；同一 en 原句同时含 Project 211 与 Project 985，211 单独核对 | 同上 |
| MIT ivy（Q49108） | en 1391714896（pageid 18879，sha 8544101b…），两条 mention：偏移 21918「Unlike the [[Ivy League]] universities…」（比较句）、偏移 44970「…sued MIT and the eight [[Ivy League]] universities…」（并列提及） | P463→Q49113，asserted=false，claims []，lastrevid 2559648461，target_lastrevid 2549827129，checked 18 | unknown / unknown | 原句为比较句/提及，非成员也非否定；asserted=false（未命中 P463→Q49113）；判定 unknown | 同上；「非 Ivy」是常识但需正文原句支撑，不得读作反例 |
| 清华 ivy（Q16955） | en 1391918420（pageid 72595，sha 28de0e48…）与 zh 95732274（pageid 1311，sha 20959939…）取页成功，无合格原句 | P463→Q49113，asserted=false，claims []，lastrevid 2553609295，target_lastrevid 2549827129，checked 14 | unknown / unknown | 取页成功但无证据；asserted=false；判定 unknown | 同上 |

结论注记（已写入 `out/tags/live-cases.jsonl` 的 `conclusion_note`）：
`dual_source` 只表示关系吻合，**不证明同一日期状态**（20261026 快照与 Wikipedia 修订时间不同）；
MIT 与清华是 `unknown`（结论未成立 / 无证据），**不得读作反例**。`period_verified=false`（无 P580/P582）。

## 2 兼容缺口清单（两分支逐项差异）

| 维度 | 本分支（`jack/unirank-wiki-extract`，afd83f7） | 联调分支（`jack/wiki-gate-integration`，0182693） | 建议 |
| --- | --- | --- | --- |
| 结论轴字段 | `decision` | `outcome` | 联调分支吸收本分支改名 `outcome→decision`，或镜像改名 |
| 证据轴字段 | `evidence_state` | `evidence_status` | 同上，`evidence_status→evidence_state` |
| 统计键 | `decisions` / `evidence_states` | `outcomes` / `statuses` | 同上，改名后统计键同步 |
| period 形态（记录级） | `period` 对象 `{start,end,verified}`（`aggregate()`） | `period` 对象 `{start,end,verified}`（live `tag-records.jsonl`） | 一致；正规化器展开为扁平字段 |
| period 形态（案例级） | `period_from`/`period_to`/`period_verified`（`judge()`） | `period_from`/`period_to`/`period_verified`（`decide()`） | 一致 |
| 快照版本字段 | 历史规则集 `snapshot_version=20261207-incomplete`、`snapshot_verified=false` | live 记录 `snapshot_version=20261026`、`snapshot_verified=true` | 统一命名并标注来源；20261207 当时 `scan_complete=false` 未读批次 |
| Wikidata 证据形状 | `wikidata` 扁平（`asserted`/`claim_id`/`source`） | `wikidata_evidence[]` 富结构（`asserted`/`checked_statements`/`claims[]`/`lastrevid`/`target_lastrevid`/`snapshot_*`） | 统一为富结构（本分支 live-cases 已采用富字段） |
| Wikipedia 证据形状 | `wikipedia` 扁平（`quote`/`subject`/`revision_id`） | `wikipedia_evidence[]`（`checked_revisions`/`evidence[]` 带 offset/uri/sha256/status） | 统一为富结构（本分支 live-cases 已采用富字段） |
| 快照发布口径 | 无（历史规则集） | `publication_allowed=false`（内部核验） | 保留该标注，不进入发布 |
| 契约版本 | `1.0.0-draft.3-item101` | `1.0.0-draft.4-item101` | 升级前先对齐字段名，隔离迁移 |

正规化器 `src/tag_normalize.py` 已落地：读取外部记录时同时接受两套词表与两种 period 形态，统一输出到本分支规范轴
（`decision`/`evidence_state` + `period_from`/`period_to`/`period_verified`）；联调词表已写入 `src/tags.py` 的 `VOCABULARY`
（`period_forms` 与 `integration_vocabulary` 段），并镜像于 `schemas/tag-output.schema.json` 与 `CONTRACT.md` 6.3/6.4。

**无损与冲突语义**（按收敛口径补充）：
- `normalize_record` 逐字段无损：保留全部输入字段（`outcome`/`evidence_status`/`period` 对象原样保留），
  仅**新增**规范字段 `decision`/`evidence_state`/`period_from`/`period_to`/`period_verified`，不丢弃任何原始证据字段
  （quote、字符偏移、uri、claim_id、lastrevid、target_lastrevid、snapshot_version、正文哈希等均逐一保持）。
- 同一条记录出现两套字段且取值冲突时，`normalize_conflicts` **显式报冲突**（返回字段级冲突清单，含 canonical 与 legacy 双方取值），
  不静默以一侧覆盖另一侧，不改任何判定结论；冲突应进 review 或输出冲突清单。
- `period` 缺失或全空时输出 `period_from=null`/`period_to=null`/`period_verified=false`，**不臆造时期**。
- `to_legacy` 提供反向视图，`roundtrip_equivalent` 验证「旧→新→旧」往返等价。

### 2.1 规范化比对命令（可复跑）

```sh
cd wiki-extract
# 本分支五例 live 记录 vs 联调分支 live tag-records（规范化后逐条比对）
python -m src.cli normalize-compare --a out/tags/live-cases.jsonl --b fixtures/live-227/tag-records.jsonl
# 本分支历史规则集（15 例） vs 联调 live（15 例）
python -m src.cli normalize-compare --a out/tags/tag-records.jsonl --b fixtures/live-227/tag-records.jsonl
```

输出 `matched`（按 qid+label 匹配数）、`differences`（差异行，含字段与两侧取值）、`conflicts`（冲突行）、
`only_in_a`/`only_in_b`（单侧独有）。实测（live-cases vs 联调）：

```json
{
  "a_count": 5, "b_count": 15, "matched": 5,
  "differences": [], "conflicts": [],
  "only_in_b": ["Q13371 project_211", "Q13371 project_985", "Q16952 ivy_league",
                "Q16955 project_211", "Q16955 project_985", "Q49108 project_211",
                "Q49108 project_985", "Q7842 ivy_league", "Q7842 project_211", "Q7842 project_985"]
}
```

即：五例 live 记录与联调记录规范化后**逐条一致**（0 差异、0 冲突），联调多出的 10 条为额外学校×标签
（哈佛 985/211、北大 ivy、清华 985/211、MIT 985/211、东大 3 条），不属五例范围。

历史规则集 vs 联调 live 的比对则出现**预期差异**（历史夹具 Wikipedia 原句尚未回填，判为 `single_source`；
联调 live 有原句，判为 `dual_source`），仅证据轴 3 行不同，结论轴不变：

```json
{"matched": 5,
 "differences": [
   {"qid": "Q13371", "label": "ivy_league", "field": "evidence_state", "a": "single_source", "b": "dual_source"},
   {"qid": "Q16952", "label": "project_211", "field": "evidence_state", "a": "single_source", "b": "dual_source"},
   {"qid": "Q16952", "label": "project_985", "field": "evidence_state", "a": "single_source", "b": "dual_source"}],
 "conflicts": [],
 "only_in_a": 10, "only_in_b": 10}
```

**冲突检测实测**（同记录两套词表取值不同）：

```json
[
  {"field": "decision", "canonical": "supported", "legacy": "unknown"},
  {"field": "evidence_state", "canonical": "dual_source", "legacy": "unknown"}
]
```

**往返等价实测**（旧→新→旧）：联调 15 条 legacy 记录 `roundtrip_equivalent` 全部为 `true`，
`json.dumps(to_legacy(normalize_record(r)), sort_keys=True) == json.dumps(r, sort_keys=True)` 逐字节一致，
原句（quote）与全部证据字段逐一保持。

## 3 开放缺口

1. **原句来源路径差异**：`proof.opencode_events` 显示部分模型调用只有 `step_start`/`reasoning`、无 `text` 事件
   （README 说明 CLI 会漏掉 `text` 事件，原句改由本地 export 路径取得）。本报告按标签调用逐例标注
   `quote_source_path`：哈佛/PKU/MIT 为 `cli_text_event`，清华为 `local_export_path`；事实调用漏报见下。
2. **`publication_allowed=false`**：20261026 快照仅供内部核验，live-cases 已附该标注，不得进入发布。
3. **`period_verified=false`**：无 P580/P582 限定符，有效期未核实；`dual_source` 不证明同一日期状态。
4. **模型判断可能波动**：README 载 MIT 并列提及曾被判负，规则要求明确否定词，否则只记提及；缺失与歧义分别入 unknown/review。
5. **完整正文与模型缓存未入库**：留在 227 临时工作目录，本机无法对原句与完整正文做逐字对应核验（第 1 节已列）。
6. **事实调用 text 事件漏报**：`opencode_events.facts` 中 Harvard 与 Peking 无 `text`（5 次事实调用漏 2 次），
   影响师生数事实抽取的原文取证路径，属同一 CLI 缺陷，需在 227 侧补齐 export 路径；本任务只复核标签五例，不含数字事实验收。

## 4 测试与产物

- 测试：`python -m unittest discover -s tests -p 'test_*.py'` 共 **49 项全部通过**（原 24 + 新增 25 项）：
  - 五例预期与正规化器基础 15 项；
  - 收敛口径新增 10 项：字段冲突 4 项（两套词表取值不同必须显式报冲突、不静默覆盖）、
    时期未知 2 项（period 缺失/全空 → `period_verified=false` 且不臆造时期）、
    无损往返 2 项（旧→新→旧 逐字段/逐字节等价、quote 与证据字段逐一保持）、
    规范化比对 2 项（live-cases 与联调 5 条一致、差异行检测）。
- 新增产物 `out/tags/live-cases.jsonl`（5 例，与 15 例样例 `tag-records.jsonl` 分开），sha256
  `707624052b567d065cbd64c1245e9d47dd3977614e96c6cd9c67dbb7a256e75d`。
- 重生成产物：`out/tags/tag-report.json` sha256 `d43843ed6de52a92b6621c4e684e17f1645055dd6383b2daf0b4ceab33956285`
  （含联调词表段）；`out/tags/tag-records.jsonl` 与 `out/tags/tag-query.json` 逐字节不变。
- `reports/artifacts.sha256` 已同步更新；上游夹具 `fixtures/live-227/` 逐字节核对通过
  （`tag-records.jsonl` 的 sha256 与 `proof.json.tag_records_sha256` 一致）。

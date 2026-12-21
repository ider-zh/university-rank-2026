# Item101 `e8c8ec9` 北邮补证与内部结项口径

日期：2026-12-21  
复核对象：`wiki-gate-integration` 提交 `e8c8ec9540152d8a3688e947a5237aa9ad0b7a95`  
基线：`40048ef`

## 1. 本轮复核结论

`e8c8ec9` 新增的是**人工定位、隔离运行**的北邮 211 候选审计，不修改 `reports/pilot-31-december` 正式产物：

- 源页：Q4881210 / zh / 北京邮电大学 / `page_id=67514` / `revision_id=94519939`。
- 目标句偏移 `4934` 精确命中；该位置前两字符为 Markdown 列表前缀 `* `，整行与提交中的 quote 一致。
- wikitext SHA-256 为 `71f79e84ac7186fb8eba11c2f8163b09afb6681ee7fdc31399a5f34acfa824e5`，与缓存、`bupt-211-review.json` 一致。
- 用原缓存通过 `python -B -m pilot.bupt_review` 重放，输出与 `reports/bupt-211-review.json` 完全一致。
- 隔离审计只改变 Q4881210/project_211 这一候选的证据状态：`single_source -> dual_source`；decision 仍为 `supported`；其余 92 条不变。
- 正式 December JSONL 未被写入该候选：Q4881210/project_211 仍为 `supported/single_source`，只有原有 2 条证据，不含 offset 4934。
- 北邮 985“优势学科创新平台”表述未被推成 project_985 成员证据。

机器结果见 `verification.json`，复核脚本为 `scripts/verify_bupt_e8c8ec9.py`。

## 2. 自动候选为什么漏掉校史句

漏召回不是模型在候选句上误判，而是自动候选链在三处都未覆盖该历史 bullet；`e8c8ec9` 明确标注 `origin=manual_sealed_revision_review`，没有声称自动召回已修复。

1. **列表行被候选过滤器整体跳过。** `src/live_tags.py:candidates()` 对以 `*` 开头的行直接 `continue`；目标句是 `* 1998年，北京邮电大学……`，因此不会进入候选行，也不会进入后续模型/规则判定。
2. **日期前缀后的全名主语不被绑定。** `chinese_subject()` 只接受校名位于句首并直接接谓语；本句以 `1998年，` 开头，当前返回 false。
3. **枚举型入选谓词未覆盖。** `chinese_membership()` 覆盖“211工程重点大学”“入选211工程”等形式，但不匹配“成为全国首批重点建设的61所‘211工程’院校之一”。

因此，即使仅移除 bullet 过滤，当前规则对该句仍会得到 `subject=false`、`membership=false`，在给定人工 positive verdict 时分类为 `mention`。要自动化此类校史句，需要同时修列表/章节召回、时间状语前缀主语绑定和枚举型谓词，并补回归测试。

## 3. 已验证的安全反例

使用 `e8c8ec9` 当前分类器离线探测：

| 反例 | 当前状态 | 结论 |
|---|---:|---|
| `北京邮电大学是原“985工程”“优势学科创新平台”高校。` | `mention` | 平台项目不推定 985 入选，符合预期 |
| `北京邮电大学未入选211工程。` | `negative` | 明确否定不推为成员，符合预期 |
| `北京邮电大学与北京大学均入选211工程。` | `ambiguous` | 他校/并列主体未误判为北邮 positive，符合安全方向；未来可细化为第二主体边界 |

这些是 tom 侧只读探针，不等同于已合入 Wikipedia 分支的产品单测。`e8c8ec9` 本身只新增隔离审计脚本和报告，**尚未新增通用校史召回回归或上述反例测试**。因 Wikipedia 明确要求“不修改我的分支”，tom 未直接改 `jack/wiki-gate-integration`；建议由该分支 owner 把下列用例落入 `tests/`：

- bullet + 日期前缀 + “首批 N 所 211 院校之一”的通用历史句应被召回并正确绑定本页主体；
- 985 优势学科创新平台不得等同 985；
- 明确否定不得 positive；
- “A 与 B 均……”及逗号第二主体不得把 B 的关系误记到 A；
- 人工补证记录必须保留 `manual_sealed_revision_review`，在 promoted 前不得改写自动批次计数。

## 4. 原验收项与证据边界

### 已完成并复核

- 31 校 pilot31 共 93 条标签记录齐全；本轮 December 投影为 `20261207`，`scan_complete=true`、`publication_allowed=false`。
- 93 条中 supported 16、unknown 77；dual_source 15、single_source 1、unknown 77。唯一 single_source 是正式产物中的北邮 211；`e8c8ec9` 的 dual_source 仅是隔离候选。
- 59 条已入库 Wikipedia 引文在 227 封存缓存中 offset 精确、body SHA-256 全部匹配。
- 16 条 Wikidata claim 的 ID/rank/空限定符稳定；Q178972 保留 1 条非空 reference。
- normalize-compare 对 5 条 live 样例 matched=5、differences=0、conflicts=0；`only_in_b=88` 为 pilot31 覆盖差。
- Wikipedia 工作树此前 `python -B -m unittest discover -s tests` 为 49 passed、10 skipped；tom 分支复核脚本/报告提交时另跑 tom 测试。
- 历史调用凭证：42 个唯一 call（facts 31、tags 11）；其中 14 个无原生 CLI text chunk，仅由已验证 session export 恢复，未伪造成 CLI 事件。

### 真实数据与夹具

- `reports/pilot-31-december/tag-records.jsonl` 的 93 条均为 `fixture=false`、`evidence_origins=["snapshot_and_wikipedia_run"]`，对应真实 QID、封存 Wikipedia 修订和 20261207 结构化投影。
- 早期 15 条标签验收集与 pilot31 分开：其中 5 条真实样例、10 条合成夹具；F1、text provenance 等单元测试使用合成输入，不计作真实院校覆盖。
- 北邮 `e8c8ec9` 是真实封存修订上的**人工定位补证**，不是合成夹具，也不是自动召回结果。

### 时期与发布缺口

- 93 条 `period.verified` 均为 false；无 P580/P582 等合格时期限定符。
- 北邮句中的 1998 是叙述性入选时间，只作引文证据；`1995/2016` 字典区间仍未通过结构化时期限定符核验。
- `publication_allowed=false` 不变；所有产物仅用于内部审计。
- 负责人已选择“保持本地不推送”；tom 未 push、未开 PR、未扩量、未发布。

## 5. 内部结项建议

可将**当前 bounded pilot31 + 人工北邮补证审计阶段**作为内部复核结项/归档：数据契约、双源判定、引文哈希、快照对齐、历史凭证来源和失败缺口均有可复跑证据，且未知/时期未核实/禁止发布状态没有被掩盖。

但不建议把 `e8c8ec9` 表述为“自动召回已修复”或“北邮正式批次已升 dual_source”。若要进入下一阶段，仍需独立授权并完成：

1. 通用 bullet/校史分句、日期前缀主语和枚举谓词修复及产品回归；
2. 决定是否把北邮人工候选 promote 到正式 December/pilot 产物，并保留 manual provenance；
3. 时期限定符或可靠年份证据专项；
4. 推送/PR、扩大语料或 1000 校生成的明确授权。

在负责人新授权或 Wikipedia 新提交前，tom 侧保持本地归档和 Waiting。

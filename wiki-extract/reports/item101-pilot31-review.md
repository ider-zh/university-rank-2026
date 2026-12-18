# 复核报告：pilot-31 标签结果与六项主体歧义（item 101，只读）

- 复核对象：`jack/wiki-gate-integration` 本地提交 `9c748a8306bec1bfe31696ce920898b8603c1ad3` 的 `wiki-extract/reports/pilot-31/`（只读导出到仓库外临时目录）。
- 本分支：`jack/unirank-wiki-extract`，HEAD `f74df60`（其前 `afd83f7` 完成 decision/evidence_state 词表与字段集合迁移）。
- 复核方式：只读。未 checkout 联调分支、未修改联调分支、未重跑 live、未 push、未改榜单/发布指针。

---

## 0. 结论摘要

1. **五例比对**：本分支 `out/tags/live-cases.jsonl` 与 pilot-31 中同五条 `(qid,label)` 记录，经本分支正规化器（`normalize-compare`）比对 **matched=5、differences=0、conflicts=0、only_in_a=0、only_in_b=0**。五校在 decision / evidence_state / period 三组规范轴上完全一致。
2. **schema 校验**：pilot 的 `tag-report.json` 已按 `afd83f7` 的 `decision`/`evidence_state` 词表与字段集合产出（字段名与取值集合正确），但**未包含 `f74df60` 在 vocabulary 段新增的两个机器可读子段**——`vocabulary.period_forms` 与 `vocabulary.integration_vocabulary` 缺失，jsonschema 校验报 2 处错误（且仅这 2 处）。即：对 `afd83f7` 原版 schema 合规，对当前 HEAD 的 `tag-output.schema.json` 不完全合规。
3. **六项主体歧义**：Wikidata 侧六项均为 `P1416` 直接结构声明（asserted=true，rank=normal，qualifiers 空，快照 20261026）；Wikipedia 侧歧义**全部来自主体绑定（身份/文本解析）而非成员判定规则**。按「主体绑定能否由既有身份/变体规则确认」分两栏：**可确定 4 项**（Q1432030、Q178972 各 985/211，zh 正句主体已精确命中页面标题）、**须继续待审 2 项**（Q1074103 各 985/211，en 代词「It」+ zh 繁体校名均未过既有主体规则）。
4. **解除路径（不放宽规则）**：缺失的是三类身份/文本解析能力中的两类——(a) en 代词主语「It」在正文/信息框内的消解；(b) zh 简体↔繁体/异体校名完整变体对应（现仅映射 华/学 两字）。不含「页面 subject 与条目 subject 一致性」问题（该一致性已在 audit 中按 `subject==qid` 校验通过）。补齐后六项均可由 ambiguous 转 positive、进而双源采信，**无一项仅到提及级、无需改判为 unknown**；但补齐前维持原判。
5. **交叉核对**：93 条标签记录与 README 计数自洽（30 校 90 项 + 北邮 3 项；supported 10 = dual_source 9 + single_source 1，conflict 6，unknown 77）。状态接入（status-summary.json 与 receipts.json）与 README 声明一致（99 条 verified = 98 accepted + 1 duplicate，另 5 条心跳过期跳过；usage 34 条 / 82,684 tokens；max_bytes 155；候选事实 24、候选标签 81）。未见不一致项。
6. **结论分类**：可确定 4 项建议在补齐 en 代词消解后按 supported/dual_source 采信；须继续待审 2 项保持 conflict/review，写明待补依据（en 代词消解 + zh 繁体校名变体映射）。

---

## 1. 五例比对（normalize-compare）

本分支五例 live 记录来自 `out/tags/live-cases.jsonl`（由 `fixtures/live-227/proof.json` + `fixtures/live-227/tag-records.jsonl` 构建，`data_source` 指向 five-v1 验收提交 `018269352cbc9ce4c0ff6521094d061fcc4ef8cd`）。pilot-31 的五例记录从 `tag-records.jsonl` 中按 `(qid,label)` 抽取（Q13371/ivy、Q16952/985、Q16952/211、Q49108/ivy、Q16955/ivy）。

命令（在 `wiki-extract/` 下执行）：

```sh
python -X utf8 -m src.cli normalize-compare \
  --a out/tags/live-cases.jsonl \
  --b /path/to/pilot31-review-tmp/pilot-five.jsonl
```

结果：

```json
{
  "a": "out/tags/live-cases.jsonl",
  "b": "…/pilot-five.jsonl",
  "a_count": 5,
  "b_count": 5,
  "matched": 5,
  "differences": [],
  "conflicts": [],
  "only_in_a": [],
  "only_in_b": []
}
```

| case_id | qid | label | decision | evidence_state | period (a 扁平 / b 对象归一后) |
|---|---|---|---|---|---|
| POS-IVY-HARVARD-01 | Q13371 | ivy_league | supported | dual_source | 1954–null |
| POS-985-PKU-01 | Q16952 | project_985 | supported | dual_source | 1998–2016 |
| POS-211-PKU-02 | Q16952 | project_211 | supported | dual_source | 1995–2016 |
| NEG-IVY-MIT-01 | Q49108 | ivy_league | unknown | unknown | 1954–null |
| UNK-IVY-TSINGHUA-01 | Q16955 | ivy_league | unknown | unknown | 1954–null |

说明（比对范围与局限，如实记录）：
- `compare_records` 按 `(qid,label)` 匹配，**只比较规范轴**：`decision`、`evidence_state`、`period_from`、`period_to`、`period_verified`；pilot 侧 `period` 对象由正规化器无损展开为扁平字段后再比。
- 正规化器接受两套词表：pilot 记录实际使用 `decision`/`evidence_state`（已迁移后词表）与 `period` 对象（旧形态），因此 `conflicts` 为空——不存在「两套词表同现且不一致」的情形。
- 该命令**不比对证据载荷**（wikidata_evidence / wikipedia_evidence / 引文原文 / 修订号）。证据级一致性由 pilot 侧 `proof.json`（`tag_files_identical=3`、`queries_checked=127`、`calls_verified=42`）与 `bindings.json`/`five-bindings.json` 的逐字节绑定保证，属 pilot 自身验收范围，本复核未重跑 live。
- 五例比对只证明「five-v1 验收（018269352）与 pilot-31 复跑（9c748a8）在五个真实样例的规范轴上结论一致」，未对 MIT/清华 unknown 做任何常识性改判。

---

## 2. schema 校验（tag-output.schema.json）

用本分支 `schemas/tag-output.schema.json`（draft 2020-12）对 pilot `tag-report.json` 做 jsonschema 校验（UTF-8 模式）：

```sh
python -X utf8 -c "import json,jsonschema; \
  s=json.load(open('wiki-extract/schemas/tag-output.schema.json',encoding='utf-8')); \
  d=json.load(open('…/pilot-31/tag-report.json',encoding='utf-8')); \
  jsonschema.validate(d,s)"
```

结果：**INVALID，共 2 处错误，均在 `vocabulary` 段**：

| # | 路径 | 错误 |
|---|---|---|
| 1 | `vocabulary` | `'period_forms' is a required property`（缺失） |
| 2 | `vocabulary` | `'integration_vocabulary' is a required property`（缺失） |

逐条核对：

- **已按 afd83f7 词表与字段集合产出（正确）**：`tag-report.json` 顶层字段含 `contract_version / dictionary_schema / snapshot_version / snapshot_gap / total / real / fixture / cases / vocabulary / coverage_gaps`，`additionalProperties:false` 下无多余键；`real.decisions={conflict:6,supported:10,unknown:77}`、`real.evidence_states={dual_source:9,review:6,single_source:1,unknown:77}`；case 内 `decision` 取值 ∈ {supported,unknown,conflict}、`evidence_state` 取值 ∈ {single_source,dual_source,review,unknown}；period 用扁平 `period_from/period_to/period_verified`。均符合 schema 的 `Case`/`Stats` 定义。
- **不一致（2 处，均因 f74df60 增量）**：pilot 的 `vocabulary` 段只含 `axes / cross_combinations / expected_mapping / field_rename / not_produced` 五键，缺 `period_forms` 与 `integration_vocabulary`。这两键是 `f74df60`（interface normalizer + lossless conflict-aware mapping）在 schema `Vocabulary.required` 中新增的机器可读段，pilot-31 按 `afd83f7` 原版 schema 产出、未含此增量。
- 结论：**pilot `tag-report.json` 对 `afd83f7` 的 decision/evidence_state 词表与字段集合合规；对当前 HEAD schema 因缺两个 vocabulary 子段而不完全合规**。这与 README「标签报告按 tom `afd83f7` 原版 Schema 校验」的声明一致——并非 pilot 写错，而是本分支 schema 在 afd83f7 之后又向前演进了两键。

---

## 3. 六项主体歧义逐案复核

共同前提（六项一致）：

- Wikidata 侧：`property=P1416`（affiliation），`rank=normal`，`qualifiers={}`（无 P580/P582），`snapshot_version=20261026`，`snapshot_verified=true`，`asserted=true`。211 的目标实体 `target_lastrevid=2560412837`（Q1970502），985 的目标实体 `target_lastrevid=2559207921`（Q2502602）。这说明 **Wikidata 通道本身是直接结构成员声明**，六项均非「仅提及」。
- Wikipedia 侧：`subject` 字段均为页面 QID（页面级主体），页面级主体↔QID 一致性已由 audit 的 `subject==qid` 校验通过；歧义全部发生在**句内主体**（代词 / 异体校名）与页面标题的绑定上。

以下每案：Wikidata 侧 + Wikipedia 侧逐句，再分「能确定 / 须继续待审」两栏。**985 与 211 各自独立判定、互不推导**（每案两条记录，Wikidata claim 与 Wikipedia 行均按 label 独立，仅共享同一条 en 引文文本，但判定与结论不互相推导）。

### 3.1 Q1074103 中国科学技术大学 — project_211

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q1970502（211） |
| claim_id | `Q1074103$DE79605C-C52E-4406-8AF3-B0C621826AF7` |
| lastrevid | 2517149966 |
| target_lastrevid | 2560412837 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧（en rev 1390181934, page 919458；zh rev 95795559, page 8025）**

| 语言 | offset | 原句要点 | status | sha256（前 16 位） |
|---|---|---|---|---|
| en | 2763 | It is part of [[Project 211]], [[Project 985]], and the [[Double First-Class Construction]]. | ambiguous（代词 It） | df45cb6ac44d1d60… |
| zh | 1054 | 中國科學技術大學是…双一流A类…原[[985工程]]、原[[211工程]]重点建设大学… | ambiguous（繁体校名未过精确匹配） | 1ef3c8cdb5bbe940… |
| zh | 10659 | 1993年…开始实施[[211工程]]…[[985工程]]…（国家政策沿革） | mention | 1ef3c8cdb5bbe940… |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| Wikidata P1416→Q1970502 asserted=true：直接结构成员声明，主体为 Q1074103（claim 主体），无需文本解析。 | en 句「It is part of Project 211…」内容为直接成员陈述，但主语为代词 **It**，未过既有主体规则（页面标题不在句首 100 字内，非 "The university …" 开头）→ 句内主体无法绑定到页面 subject。 |
| —（Wikipedia 侧目前无 subject-bound 正句，故本栏仅 Wikidata） | zh 句「中國科學技術大學是…原211工程重点建设大学」内容为直接成员陈述、主语为显式校名，但为**繁体**（國/術/學），既有变体映射只覆盖 华/学 两字，无法与简体页面标题「中国科学技术大学」绑定 → ambiguous。 |
| 时期：211 为历史项目（1995–2016），「原211工程」与历史项目语义一致，无时期矛盾。 | zh 句「1993年…211工程…」为一般提及（国家政策沿革），不构成成员陈述，维持 mention。 |

**结论**：保持 **conflict / review**。主体绑定在现有证据下无法确认（en 代词 + zh 繁体均未过既有主体规则），证据内容本身已是直接成员陈述，缺的是身份解析能力而非成员规则。

### 3.2 Q1074103 中国科学技术大学 — project_985

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q2502602（985） |
| claim_id | `Q1074103$6DDDE02F-058C-4345-B632-25CD6EE410DE` |
| lastrevid | 2517149966 |
| target_lastrevid | 2559207921 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧**：与 3.1 同页同修订，en 句同引文（一句同时含 211 与 985，但按 label 独立成行）；zh 两句同源。

| 语言 | offset | 原句要点 | status |
|---|---|---|---|
| en | 2763 | It is part of [[Project 211]], [[Project 985]], and the [[Double First-Class Construction]]. | ambiguous（代词 It） |
| zh | 1054 | 中國科學技術大學是…原[[985工程]]、原[[211工程]]重点建设大学… | ambiguous（繁体校名） |
| zh | 10659 | 1993年…[[211工程]]…[[985工程]]… | mention |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| Wikidata P1416→Q2502602 asserted=true：直接结构成员声明。 | en 代词 It 未消解（同 3.1）；zh 繁体「中國科學技術大學…原985工程」未过变体映射。 |
| 985 独立判定：本案的 P1416→Q2502602、en/zh 中「Project 985 / 985工程」成分与 3.1 的 211 证据独立，不互相推导。 | 时期 1998–2016 与「原985工程」一致，无时期矛盾，唯一缺口仍是句内主体绑定。 |

**结论**：保持 **conflict / review**（理由同 3.1）。

### 3.3 Q1432030 吉林大学 — project_211

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q1970502（211） |
| claim_id | `Q1432030$26DA49BA-1AA9-403A-9BC2-1F31AFB5ED84` |
| lastrevid | 2560380695 |
| target_lastrevid | 2560412837 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧（en rev 1391213422, page 919179；zh rev 94519984, page 35411）**

| 语言 | offset | 原句要点 | status |
|---|---|---|---|
| en | 2401 | `| affiliations = …[[Project 985]]<br/>[[Project 211]]`（信息框列表） | mention |
| en | 2916 | It is affiliated with … and is part of [[Project 211]], [[Project 985]], and the [[Double First-Class Construction]]. | ambiguous（代词 It） |
| zh | 1528 | 吉林大学是…原[[985工程]]、原[[211工程]]重点建设大学，同时也是… | **positive**（主语=页面标题精确命中） |
| zh | 7733 | 1995年9月…吉林大学申请进入"211工程"的部门预审… | mention |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| zh 句「吉林大学是…原211工程…重点建设大学」：直接成员陈述，句首主语「吉林大学」与简体页面标题**精确命中**，既有主体规则已判 positive（subject 绑定已确认，非放宽成员规则）。 | en 句「It … is part of Project 211…」：内容为直接成员陈述，但主语 It 未消解 → 维持 ambiguous。 |
| Wikidata P1416→Q1970502 asserted=true：两通道（Wikidata 结构声明 + zh 正句）在成员关系上一致。 | en 信息框 affiliations 列表、zh 1995 预审句均为 mention/一般提及，不构成独立正证据（也无需采信）。 |
| 211 独立判定：P1416→Q1970502 与 zh 正句中的「原211工程」为 211 专属证据，不依赖 985。 | 时期 1995–2016 与「原211工程」一致；缺口仅为 en 句代词，不影响 zh 正句的 subject 绑定。 |

**结论**：记录被 `summarize` 的「任一句 ambiguous 即 conflict」规则保守降级；zh 正句本身已主体绑定、构成直接证据。**建议在补齐 en 代词消解后按 supported/dual_source 采信**（见 §5/§6）。

### 3.4 Q1432030 吉林大学 — project_985

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q2502602（985） |
| claim_id | `Q1432030$ABF01AFF-29ED-4FA9-990D-BFA13854E2FA` |
| lastrevid | 2560380695 |
| target_lastrevid | 2559207921 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧**：同 3.3 页同修订。

| 语言 | offset | 原句要点 | status |
|---|---|---|---|
| en | 2401 | 信息框 affiliations（Project 985 / 211） | mention |
| en | 2916 | It … is part of [[Project 211]], [[Project 985]], and … | ambiguous（代词 It） |
| zh | 1528 | 吉林大学是…原[[985工程]]、原[[211工程]]重点建设大学… | **positive** |
| zh | 7733 | 1995年9月…申请进入"211工程"部门预审… | mention |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| zh 句「吉林大学是…原985工程…重点建设大学」：直接成员陈述，主语「吉林大学」精确命中 → positive。 | en 句 It 代词未消解 → ambiguous。 |
| Wikidata P1416→Q2502602 asserted=true。 | 985 独立判定：P1416→Q2502602 与 zh「原985工程」为 985 专属证据，不依赖 211（zh 预审句只涉 211，不计入 985）。 |

**结论**：同 3.3，**建议在补齐 en 代词消解后按 supported/dual_source 采信**。

### 3.5 Q178972 中山大学 — project_211

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q1970502（211） |
| claim_id | `Q178972$931B5759-1659-44B6-BA03-1A674637969F` |
| lastrevid | 2542476400 |
| target_lastrevid | 2560412837 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧（en rev 1390941595, page 545871；zh rev 95989777, page 17466）**

| 语言 | offset | 原句要点 | status |
|---|---|---|---|
| en | 2657 | It is directly administered by … and is part of the [[Double First-Class Construction]], having previously been included in [[Project 211]] and [[Project 985]]. | ambiguous（代词 It） |
| zh | 3982 | 中山大学是…双一流A类…原[[985工程]]、原[[211工程]]重点建设大学… | **positive** |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| zh 句「中山大学是…原211工程…重点建设大学」：直接成员陈述，主语「中山大学」精确命中 → positive。 | en 句 It 代词未消解 → ambiguous（且 "is part of" 子串语义上指双一流，211/985 在 "having previously been included in" 短语中，精确化需扩展直接模式，详见 §4 说明）。 |
| Wikidata P1416→Q1970502 asserted=true。 | 211 独立判定：P1416→Q1970502 与 zh「原211工程」为 211 专属证据。 |

**结论**：同 3.3，**建议在补齐 en 代词消解后按 supported/dual_source 采信**。

### 3.6 Q178972 中山大学 — project_985

**Wikidata 侧**

| 字段 | 值 |
|---|---|
| property / object | P1416 / Q2502602（985） |
| claim_id | `Q178972$8D6BA646-E762-4E19-9D00-C307FFDEC591` |
| lastrevid | 2542476400 |
| target_lastrevid | 2559207921 |
| snapshot_version / verified | 20261026 / true |
| qualifiers / rank | {} / normal |
| asserted | true |

**Wikipedia 侧**：同 3.5 页同修订。

| 语言 | offset | 原句要点 | status |
|---|---|---|---|
| en | 2657 | It … having previously been included in [[Project 211]] and [[Project 985]]. | ambiguous（代词 It） |
| zh | 3982 | 中山大学是…原[[985工程]]、原[[211工程]]重点建设大学… | **positive** |

**两栏判定**

| 能确定 | 须继续待审 |
|---|---|
| zh 句「中山大学是…原985工程…重点建设大学」：直接成员陈述，主语精确命中 → positive。 | en 句 It 代词未消解 → ambiguous。 |
| Wikidata P1416→Q2502602 asserted=true。 | 985 独立判定：P1416→Q2502602 与 zh「原985工程」为 985 专属证据，不依赖 211。 |

**结论**：同 3.3，**建议在补齐 en 代词消解后按 supported/dual_source 采信**。

---

## 4. 解除路径（不放宽成员判定规则）

六项歧义**全部为身份/文本解析缺口**，不涉及成员判定规则（「直接成员陈述 + 主体绑定」的正句判定本身未被动摇；需补齐的是「主体绑定」这一前置身份解析）。逐案列明缺失能力：

| 案 | 缺失的身份/文本解析能力 | 是否成员规则本身 |
|---|---|---|
| Q1074103 × 985/211 | ① en 代词主语「It」在同一句/信息框内消解到页面 subject（页面 subject=Q1074103，已由 audit 校验）；② zh 简体↔繁体/异体校名完整变体对应（中國科學技術大學 ↔ 中国科学技术大学；现 `maketrans("华学","華學")` 只覆盖 华/学，缺 国/术/点/设 等） | 否 |
| Q1432030 × 985/211 | ① en 代词主语「It」消解（zh 正句已主体绑定，en 仅需消除 ambiguous 旗标形成双路 corroboration） | 否 |
| Q178972 × 985/211 | ① en 代词主语「It」消解；另注意 en 直接短语精确化（"having previously been included in Project 211/985" 是过去成员陈述，现有 `is/was part of` 正则未覆盖该短语，靠句内 "is part of …Double First-Class" 子串命中 direct） | 否（属文本解析/直接短语覆盖，非放宽） |

「页面 subject 与条目 subject 的一致性检查」这一能力**六项均不缺失**：pilot 的 `audit.py` 已对每条引文校验 `ev["subject"] == qid` 且 title/page_id/revision_id/sha256 与页面逐字节绑定（`bindings.json` 59 条标签引文），页面级主体无歧义。

**逐案是否仅到提及级**：否。六项的 en/zh 直陈述（"is part of / 重点建设大学 / having previously been included in"）均为直接成员陈述，补齐上述身份解析后即可转 positive；无一项「补齐后仍只到提及级、须保持 unknown」的情形。

**不放宽规则的具体边界**：
- 不改 `classify` 的「direct + subject → positive」判定；只把「subject」的判定从「页面标题前 100 字精确/华学映射」扩展为「代词消解 + 完整简繁变体」，即补身份解析。
- 不改 `decide`/`summarize` 的成员结论轴；六项在补齐前的 conflict/review 原判保持有效，补齐后由 ambiguous→positive 自然落入 supported/dual_source，属既有规则路径。
- MIT/清华等 unknown 一律不改判；「unknown = 未成立」而非「已证实不成立」。

---

## 5. 交叉核对（计数与状态接入）

### 5.1 93 条标签记录 vs README 计数

| 项 | README 声明 | 实测 | 一致 |
|---|---|---|---|
| 标签记录总数 | 30 校 90 + 北邮 3 = 93 | tag-records 93 行 | ✓ |
| 唯一 QID | 31 校 | 31 个 QID | ✓ |
| decision | 9 dual + 1 single + 6 review + 77 unknown | supported 10（dual 9+single 1）/ conflict 6 / unknown 77 | ✓ |
| evidence_state | 同上 | dual_source 9 / single_source 1 / review 6 / unknown 77 | ✓ |
| 六项歧义 | 中科大/吉林/中山 × 985/211 | conflict/review 恰为 Q1074103、Q1432030、Q178972 × {985,211} | ✓ |
| README 分表 | 常春藤 1/0/0/29；985 4/0/3/23；211 4/0/3/23；北邮 0/1/0/2 | 分表求和 = 9/1/6/77 | ✓ |
| 契约记录 | 193 = Identity 31 + Name 39 + Evidence 67 + Observation 28 + Review 28 | records.jsonl 193，各类计数一致 | ✓ |
| 抓取 | 60 请求 200，59 MISS 1 HIT | fetch.jsonl 60 请求、全 200、59 MISS 1 HIT | ✓ |
| proof 计数 | 42 调用 / 127 查询 / 33 文件 / 3 标签文件一致 | proof.json calls_verified=42, queries_checked=127, files_compared=33, tag_files_identical=3 | ✓ |

### 5.2 状态接入（status-summary.json vs receipts.json vs README）

| 项 | README 声明 | status-summary | receipts | 一致 |
|---|---|---|---|---|
| 逻辑任务 | 62 项全部成功 | events.task=62, attempts=62 | task.succeeded=62 | ✓ |
| usage 计量 | 34 条新增调用，输入 81,684 + 输出 1,000 = 82,684 | events.usage=34, tokens=82684 | usage.accepted_verified=34, tokens=82684 | ✓ |
| 候选 | 事实 24、标签 81 | changes.candidate-facts=24, candidate-tags=81 | — | ✓ |
| 心跳 | 共 6 条，1 条核验通过 + 5 条过期跳过 | events.heartbeat=6 | heartbeat.accepted_verified=1, expired=5 | ✓ |
| 真实事件 | 99 条全部 verified = 98 accepted + 1 duplicate | — | 1(心跳)+2(output)+61(task accepted)+34(usage)=98 accepted；task duplicate=1 | ✓ |
| 最大字节 | 155 | max_bytes=155 | — | ✓ |

口径说明（唯一需要澄清处，非不一致）：README「99 条真实事件」为**扣除 5 条过期心跳后的 verified 数**（98 accepted + 1 duplicate）；raw 事件总数为 104（= 6 心跳 + 2 output + 62 task + 34 usage），其中 5 条心跳过期未发送，与「1 条仍有效并核验通过、5 条已过期跳过」吻合。receipts.output 的 `added=105` 为输出行增量，README 未单独表述，属内部细节，无矛盾。

**交叉核对结论**：计数与状态接入全部自洽，未发现不一致项。

---

## 6. 结论分类（处置建议）

| 案 | 处置 | 依据 |
|---|---|---|
| Q1432030 / project_985 | **可确定** → 补齐 en 代词消解后按 supported/dual_source 采信 | zh「吉林大学是…原985工程…重点建设大学」主语精确命中=positive；Wikidata P1416→Q2502602 asserted。仅 en "It" ambiguous 触发保守降级。 |
| Q1432030 / project_211 | **可确定** → 同上 | zh「吉林大学是…原211工程…重点建设大学」positive；Wikidata P1416→Q1970502 asserted。 |
| Q178972 / project_985 | **可确定** → 同上 | zh「中山大学是…原985工程…重点建设大学」positive；Wikidata P1416→Q2502602 asserted。 |
| Q178972 / project_211 | **可确定** → 同上 | zh「中山大学是…原211工程…重点建设大学」positive；Wikidata P1416→Q1970502 asserted。 |
| Q1074103 / project_985 | **须继续待审** → 保持 conflict/review | 无 subject-bound 正句：en "It" 代词未消解、zh「中國科學技術大學」繁体未过变体映射。待补：en 代词消解 + 完整简繁变体映射（中國科學技術大學↔中国科学技术大学）。补齐后 zh 正句转 positive，可再按 supported/dual_source 采信。 |
| Q1074103 / project_211 | **须继续待审** → 保持 conflict/review | 同上；Wikidata P1416→Q1970502 asserted 已就绪，缺的是 zh/en 句内主体绑定。 |

**985 与 211 独立判定声明**：以上每案的两条记录按各自 Wikidata claim（不同 claim_id、不同 object Q2502602/Q1970502）与各自 Wikipedia 成分独立判定；en 句虽同引文同时提及 211/985，但不作为互推依据，985 结论不由 211 推导，反之亦然。

---

## 7. 明确声明

- 全程只读：未 checkout 联调分支、未改联调分支、未改 pilot 产物、未重跑 live、未 push、未改榜单/发布指针/manifest。
- 未放宽成员判定规则：六项歧义的解除路径全部落在身份/文本解析（代词消解、简繁变体映射、直接短语覆盖），未改「direct + subject → positive」成员判定与结论轴。
- 未把 unsupported/未成立读作已证实不成立：MIT/清华等 unknown 维持 unknown，未因常识改判。
- 缺口如实记录：schema 校验的 2 处不一致（`vocabulary.period_forms`/`integration_vocabulary` 缺失）为 f74df60 增量所致，非 pilot 错误；normalize-compare 不比对证据载荷这一局限已在上文明示。

---

## 8. 复现步骤

```sh
# 1) 只读导出 pilot-31 到仓库外（不 checkout）
git -C . archive 9c748a8306bec1bfe31696ce920898b8603c1ad3 \
  wiki-extract/reports/pilot-31 | tar -x -C /path/to/tmp

# 2) 抽取五例 pilot 记录（(qid,label) 过滤）
python -X utf8 - <<'PY'
import json
path='/path/to/tmp/wiki-extract/reports/pilot-31/tag-records.jsonl'
tgt={('Q13371','ivy_league'),('Q16952','project_985'),('Q16952','project_211'),
     ('Q49108','ivy_league'),('Q16955','ivy_league')}
rows=[json.loads(l) for l in open(path,encoding='utf-8') if l.strip()]
sel=[r for r in rows if (r['qid'],r['label']) in tgt]
open('/path/to/tmp/pilot-five.jsonl','w',encoding='utf-8').write(
    ''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in sel))
PY

# 3) 五例比对（在 wiki-extract/ 下）
cd wiki-extract
python -X utf8 -m src.cli normalize-compare \
  --a out/tags/live-cases.jsonl --b /path/to/tmp/pilot-five.jsonl

# 4) schema 校验（本分支 schemas/tag-output.schema.json 校验 pilot tag-report.json）
python -X utf8 - <<'PY'
import json, jsonschema
s=json.load(open('wiki-extract/schemas/tag-output.schema.json',encoding='utf-8'))
d=json.load(open('/path/to/tmp/wiki-extract/reports/pilot-31/tag-report.json',encoding='utf-8'))
errs=list(jsonschema.Draft202012Validator(s).iter_errors(d))
for e in errs:
    print('/'.join(map(str,e.path)), e.message)
PY
```

本地提交（不 push）与提交号见交付说明。

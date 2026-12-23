# 事项 101 · 联调分支 286a8f2 六项主体歧义重评的独立复核

2026-12-19 · 只读 · 未改 `jack/wiki-gate-integration`、未发 live 请求、未调模型、未改榜单、未 push

复核对象：`jack/wiki-gate-integration` 提交 `286a8f2`（Reconcile unresolved It with bound Chinese project claims and replay 93 labels offline）。此为对我方 `01f725a` 复核意见的回应。

## 一、结论

**接受这次收敛，六项从 conflict/review 变为 supported/dual_source 属证据驱动，不是规则放松。**

三条依据同时成立：① 主体绑定来自中文正文原句的**全名句首匹配**（不是代词推断）；② 成员谓词是"原'985工程'、原'211工程'重点建设大学"这类直接表述；③ 结构侧是同 QID 的 P1416 声明。

英文那六处 `It` **仍记为 ambiguous**，既不参与佐证也不构成否决。这与 `01f725a` 的建议方向一致：先按全名绑定与繁简归一解决机械歧义，代词指代本身不推断。

## 二、独立复现的差异（不依赖对方 `compare()`）

用我方 `scripts/diff_pilot31_records.py` 逐字段比对 `reports/pilot-31`（原批）与 `reports/pilot-31-review`（重评）：

| 指标 | 原批 | 重评 |
|---|---:|---:|
| 记录数 | 93 | 93 |
| supported | 10（9 双源 + 1 单源） | 16（15 双源 + 1 单源） |
| conflict/review | 6 | 0 |
| unknown | 77 | 77 |
| fixture 记录 | 0 | 0 |
| period_verified=true | 0 | 0 |

- 变化记录 **6 条**，全部是 中国科学技术大学 Q1074103、吉林大学 Q1432030、中山大学 Q178972 各 985 与 211 两项。
- 6 条的顶层变化字段只有 `decision`、`evidence_state`、`wikipedia_evidence`（后者仅汇总状态）。
- 句级变化仅 2 处：中科大两条的 zh 句 `ambiguous → positive`；其余四条的句子状态一字未动。
- **全 93 条记录中，除 `status` 外的证据字段漂移 0 处**：引文、offset、revision、pgid、sha256、uri、subject 均逐字节相同。判定变化没有连带改证据。

## 三、原句与正文的独立核验（在 227 上做，非对方报告转述）

我方 `scripts/verify_pilot31_review.py` 在 227 读取封存缓存 `~/.local/share/unirank/wiki-extract/pilot-v1/run/cache/wikipedia`，对六条记录引用的 17 处句子逐句校验三件事：

- 引文在 `text[offset:offset+len]` 处**逐字命中**：17/17；
- 引文 sha256 与记录 `quote_sha256` 一致：17/17；
- 缓存 wikitext 的 sha256 与记录 `sha256` 一致：17/17。

三句中文件（均为该页导语，句首即全名，均含"原'985工程'、原'211工程'重点建设大学"）：

- 中科大 `95795559`@1054：`中國科學技術大學是…是"双一流A类"和原"985工程"、原"211工程"重点建设大学…`（繁体主体 + 简体项目名，属同一修订原文）
- 吉林大学 `94519984`@1528：`吉林大学是"双一流A类"和原"985工程"、原"211工程"重点建设大学…`
- 中山大学 `95989777`@3982：`中山大学是…和原"985工程"、原"211工程"重点建设大学…`

## 四、规则层面的核对

- 中文主体：`chinese_subject` 要求句首**全名**（或经 ICU 往返的繁简别名）紧跟 `是|为|為|現|现|曾|于|於|入选|入選|，`；`中国科学技术大学附属中学…` 之类后缀体不通过。
- 中文谓词：按标签固定项目号，`985工程…重点建设大学` 与 `211工程…重点建设大学` 各自匹配；**985 与 211 独立判定**，实测"只给 211 的句子问 985"返回 mention，"985工程优势学科创新平台"不算入选。
- 英文侧：`unresolved_it` 仅接纳 `^It (is|was) ` 且不含 `that|university|college|institute`、不含 `;`/`:`、不含否定、且确有成员谓词的句子；`It is said that Other College…`、`Other College near…`、`It was never…` 均不进该模式。
- 汇总：只要存在非 unresolved_it 的歧义句、或出现 negative、或同语句主体/标题不一致，仍返回 conflict。

别名表 `schemas/zh-title-aliases.json` 33 对，实测：无自映射、无重复值、**无任何别名等于另一条目的标题**（不存在跨主体遮蔽）。

## 五、词表与接口比对（我方 `normalize-compare`）

`python -B -m src.cli normalize-compare --a out/tags/live-cases.jsonl --b <重评 tag-records.jsonl>`：`matched 5`、`differences 0`、`conflicts 0`、`only_in_a 0`、`only_in_b 88`（31 校其余记录，属覆盖差异）。两套词表在收敛后仍可直接机器比对。

对方测试：在本机 `git archive 286a8f2` 的临时副本上 `python -B -m unittest discover -s tests` → **45 项通过，10 项跳过（Windows 环境限定），0 失败**。

## 六、发现（1 项，未影响本次任何记录）

**F1 潜在越界：中文主体判定里的逗号分支 + 谓词全句搜索。**

`chinese_subject` 允许全名后紧跟 `，`；而 `chinese_membership` 在整段引文内搜索谓词。于是

```
中国科学技术大学，北京大学是原211工程重点建设大学。
```

被判为 `positive`（实测复现，见 `scripts/probe_pilot31_rules.py` 中 `comma then other school` 一项；该脚本 11 项中 10 项符合预期，此为其一失败项）。

影响评估：**当前 93 条不受影响**。21 处 positive 句子全部以"全名+是/现/屬於"或"與…並稱"起句，**无一条走逗号分支**。因此把前瞻集从 `是|为|為|現|现|曾|于|於|入选|入選|[，,]` 收窄为去掉 `[，,]`，在本语料上改动 0 条记录。

建议（属联调侧分支，我方不改）：删除逗号分支，或要求谓词命中位置与主体之间不再出现第二个"全名+系动词"，并补一条反例测试。若要保留逗号分支以覆盖"X大学，简称…，是原211工程…"这类写法，则必须加同句约束。

## 七、仍未标通过（与之前一致，未被本次收敛消除）

1. `period_verified` 全部 false；年份来自字典注记而非 P580/P582 限定符，六项即便 supported 也只证明**关系成立**，不证明**同一时点状态**；"原/曾经"只说明历史入选。
2. 快照 `20261026` 的 `publication_allowed=false`，仅供内部核验。
3. 事实调用 text 事件漏报（Harvard 与 Peking 5 次漏 2 次）仍在联调侧。
4. 别名表只覆盖两个已审计投影的 33 对；未覆盖的繁体写法仍回落到 ambiguous（保守，不误判）。

## 八、复现

```sh
# 1) 差异（本分支，只读对方报告产物）
python -B scripts/diff_pilot31_records.py \
  <integration>/wiki-extract/reports/pilot-31/tag-records.jsonl \
  <integration>/wiki-extract/reports/pilot-31-review/tag-records.jsonl

# 2) 规则探针（只读导入对方谓词）
python -B scripts/probe_pilot31_rules.py <integration>/wiki-extract

# 3) 原句与正文核验（在 227，读封存缓存；需先把 changes 与六条记录打成 payload）
scp scripts/verify_pilot31_review.py ider@192.168.1.227:/tmp/
ssh ider@192.168.1.227 "cd /tmp && python3 verify_pilot31_review.py pilot31-payload.json"
```

# 事项 95 的 30 校实跑与 1 校独立对照

2026-12-18 在 227 执行。查 [逐校三标签 CSV](schools.csv)、[三标签原始证据 JSONL](tag-records.jsonl)、[契约报告](tag-report.json)、[事实候选](records.jsonl) 和 [验收结果](proof.json)。数据仅供内部复核，不写榜单。本文路径相对于 wiki-extract/。

## 结论

| 范围 | 双源支持 | 单源支持 | 主体歧义待复核 | 未知 |
|---|---:|---:|---:|---:|
| 事项 95 常春藤 | 1 | 0 | 0 | 29 |
| 事项 95 985 | 4 | 0 | 3 | 23 |
| 事项 95 211 | 4 | 0 | 3 | 23 |
| 北邮独立对照三项 | 0 | 1 | 0 | 2 |

- 事项 95 原表 SHA-256 为 `3616b8c8ee478f9f32175b83b280d8abe48e171b3fc67a0e5118536fcc9dc8fd`。以 `pilot/roster.py` 的校验值为准。按原表顺序保留 30 个不同 QID，用百科链接标准化英文标题，不凭中文简称选校。UCSF 采用原表 Q1061104 的大学主体，未扩展至下属医学院。
- 30 校共 90 项，9 项 supported/dual_source、6 项 conflict/review、75 项 unknown/unknown。哈佛常春藤及北大、清华、复旦、山东大学各自的两个历史项目双源通过。中科大、吉林大学、中山大学每校两项进入复核。英文 It 指代未通过主体规则，中科大繁体校名也未通过精确匹配。虽然名单和结构声明均命中，仍保留全部冲突证据，未把歧义解释为明确否定。
- 独立对照为北京邮电大学 Q4881210。[教育部 211 名单](https://www.moe.gov.cn/srcsite/A22/s7065/200512/t20051223_82762.html) 收录该校，[中原工学院公开的 39 校名单](https://jdxy.zut.edu.cn/info/1152/2099.htm) 未收录该校。[北邮章程](https://xwb.bupt.edu.cn/info/1069/2714.htm) 区分 1998 年 211 建设和 2011 年的 985 优势学科创新平台。故作为仅 211 对照。结构声明 P1416 → Q1970502，lastrevid 2516738141。英文 oldid 1391061522 直接叙述了入选，中文 94519939 同时提及平台；现有判定器把两句归为 mention，保留原判 211 单源支持。985 和常春藤都为 unknown。没有把平台认作 985 工程成员。
- [常春藤联盟的 8 校介绍](https://ivyleague.com/sports/2017/8/13/HISTORY_0813173057.aspx) 用于人工交叉核查。名单比对只列命中，不作为第三路输入。16 个名单命中项中 10 项规则支持、6 项待复核。名单外没有支持项。参考表见 [references.json](../../pilot/references.json)，两张项目表以脚本校验，联盟与学校章程人工核对。教育部 985 名单直取返回 403，完整名单采用高校公开表。
- 31 校 39 页，19 校有符合条件的数字。193 条契约记录包含 Identity 31、Name 39、Evidence 67、Observation 28、Review 28。全部 Observation 处于 hold，0 条业务错误。标签无直接证据时不合成引文，实际存在的比较或提及保留原句。字典时期无已验证时间限定符，报告 period_verified=false，JSONL 的 period 为 start / end / verified。标签报告按 tom `afd83f7` 原版 Schema 校验，业务判断字段为 decision 和 evidence_state；未改写历史文件。

## 证据和边界

- 227 私有根目录 `~/.local/share/unirank/wiki-extract/` 下的 `five-v1/` 保存五校原始验收，`pilot-v1/` 保存扩展批次。两目录均 0700。五校缓存由临时目录复制，原版离线验收与迁移后 proof 文件逐字节一致。四校六页复用，另 27 校从 220 串行取 27 份映射、33 份正文。60 次请求 200，59 MISS、1 HIT，间隔 1.25 秒，实跑无 429。首次获取后锁定 [输入修订号](../../pilot/input.json)，见 [逐校抓取记录](fetch.jsonl)。只保留私有正文缓存，仓库仅存摘录。
- [229 结构化投影](../../pilot/snapshot.json) 只用 20261026 完整审计快照，publication_allowed=false。未读未完成的 20261207。标题经过项目 CSV、结构化快照和 220 实时或已有映射比对。另从 229 的 20261201 英中 Wikipedia SQL dump 读取 page_props.wikibase_item。两份 dump 校验作业状态、字节数及清单 SHA-1，再比对 [pageid → QID](../../pilot/pageprops.json)，39/39 一致。它独立于请求时的 sitelink，但不同于对应 oldid 时刻的实时页面属性快照。旧五校中的东京大学未纳入此次独立 page_props 检查，仍以英日映射和修订绑定为限。
- [扩展批次绑定](bindings.json) 有 28 条数字引文、59 条标签引文。主体、语言、pageid、oldid、完整正文与引文 UTF-8 SHA-256、原文字符偏移（从 0 起）、长度及调用摘要可交叉核对。每条都从同一修订的 wikitext 逐字验证。另见 [五校历史绑定](five-bindings.json)。旧批次 9 次调用由提示摘要、缓存落盘前 5 秒内唯一完成会话、父消息、模型、导出结果与选择完全相同共同验证。旧 CLI 只留事件类型，有 text 事件的 6 次依赖导出复核，3 次从无 text 的会话恢复，没有声称取回历史 CLI 字节。
- 31 校涉及 42 次独立调用，其中复用 8 次。34 次新增调用有 23 次 CLI text 与 export 逐字相符，11 次仅通过相同会话 export 恢复。只使用固定本地模型。缓存或会话校验失败会中止验收，不进入状态产出队列。规则只抽取信息框明确年份的师生总数，以及含别名的候选句；未覆盖整页所有指标。
- 禁用联网、启动进程后重算，记录、错误、31 份选择、三份标签文件一致。又在独立目录带原 input.json、缓存及已核历史调用重跑，记录、标签和绑定逐字节一致，42 次缓存命中未发 usage。若重建 input.json，created_at 会改变记录和复核时间。查询检查共 127 次（93 组校与标签、31 次按校、3 次按标签）。[34 项测试](tests.log) 均通过。

## 状态接入

[脱敏计量](status-summary.json) 和 [实际核验回执汇总](receipts.json) 分开保存。注册与收据先核对 cf0efab，再对齐 Jack `3402663`。仅用已有受信 SSH 别名和严格主机验证，真实业务 JSON 单条通过标准输入发送，相同字节再提交 --verify，必须收到 verified。隔离 HOME 实测 scripts/wiki 写入 accepted、wiki-extract 同 ID duplicate，并分别只读确认。测试或历史资料未发生产。

- 62 个逻辑任务为每校事实与标签各一项，全部成功。34 个 usage 只计新增调用，输入 81,684、输出 1,000，合计 82,684，不计推理字段。缺计量时省略。新增候选事实 24 条、候选标签 81 条，排除五校旧库中已存在的记录键；按北京时间日、不可变批次、互斥分区和 action 上报两个 count。这里计的是内部候选记录，包含未知状态，发布量未上报。
- 心跳采集从适配器就绪后开始，每 30 秒采样，共 6 条。接入生产时 1 条仍有效并核验通过，5 条已过期跳过，早期未采集的时段没有回填。99 条真实事件全部 verified，其中 98 accepted、1 duplicate。单条最大 155 字节。凭本地回执重跑发送器，不产生二次写入。未修改状态服务或注册表。
- 采集侧用独立进程记录心跳，按批次封存 outbox；客户端独立运行 `python -X utf8 -m pilot.report <授权批次目录名>`。只有显式 STATUS_ENABLED=1 且 STATUS_SSH 配置为已有受信别名才发送。优先心跳，串行每秒至多一次写入，失败退避，保留同一事件和时间。接收端故障不阻塞业务。禁止对复现实验启用生产发送器。此次授权为验收批次，未安装常驻服务。

## 复现

在 227 私有目录只读回放和查询。以下命令不会上报事件。

```sh
cd ~/.local/share/unirank/wiki-extract/pilot-v1
export PYTHONPATH=status_contract
python3 -B -m unittest discover -s tests -v
python3 -B -m pilot.recheck
python3 -B -m src.cli tag-query --out result --qid Q4881210 --label project_211
python3 -B -m src.cli tag-query --out result --label ivy_league
(cd ../five-v1 && python3 -B -m live.verify > check.json && cmp persistent.json check.json)
```

在工作站从 `wiki-extract/` 核对名单与测试。Windows Python 使用 UTF-8 模式读取 Jack 的中文注册表。Python 需 jsonschema，名单核对另需 requests 和 beautifulsoup4。用 Git 导出只读版本，不切换分支。

```sh
python -X utf8 -m pilot.roster /path/to/unirank-phase2-pilot-30.csv
python -X utf8 -m pilot.lists
contract=$(mktemp -d)
git -C .. archive 3402663 backend/status/metrics.py backend/status/modules.json schemas/status-v1.json | tar -x -C "$contract"
PYTHONPATH="$contract" python -X utf8 -B -m unittest discover -s tests -v
```

在 229 独立临时目录放置 `live/export_snapshot.py`、`pilot/parts.json` 和 `pilot/pageprops.py`，执行 `~/wikidata-research/.venv-benchmark/bin/python export_snapshot.py parts.json > snapshot.json` 和 `python3 pageprops.py > pageprops.json`。按 JSON 内容核对仓库版本。229 只读数据源。

若需独立验收批次，在 227 新建私有同级目录，复制 src、schemas、fixtures、contract-v1-draft1、pilot、live、status_contract。复现实验从原目录额外复制 input.json、run/cache 和 verified-history，禁用上报，执行 `python3 -B -m pilot.batch`。真实新批次使用新 WIKI_BATCH_ID（run- 前缀），不复制历史输入或模型缓存。将 WIKI_PREVIOUS_BATCH 设为上次已验收目录名（本次为 pilot-v1），按上述约定另行启用采集与发送器。新批次对照前批哈希校验后的候选，排除 recorded_at 的变化，分别统计新增和更新。缺少基线或校验失败时暂停封存，业务结果仍保留。独立标签开关仍为 `python3 -m src.cli tags --enabled --live-run run --snapshot pilot/snapshot.json --offline --out result`。仅验收批次脚本显式开启，正常事实 CLI 不自动生成标签。

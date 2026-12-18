# 227 经 220 的 Wikipedia 联调验收

2026-12-18 在 227 的独立临时目录运行，基线 `1ab5fd964f8fe13d356daf821c331a50be1c7fe9`。无推送、发布、排名修改或服务改配。验收仅覆盖以下小样，所有事实留待复核。

## 结果

- [proof.json](proof.json) 包含 13 次 HTTP 状态和 X-Cache、8 页的 pageid / revid / timestamp / fetched_at / UTF-8 SHA-256、原句及各路校验结果。该轮 227 缓存为空，220 已预热，5 次 sitelinks 和 8 次指定 revision 的正文请求均返回 200 HIT。227 暖缓存复跑命中 8 页，0 次网关请求。实跑无 429，退避以单测覆盖。
- [records.jsonl](records.jsonl) 的 39 行均通过事项 79 封闭 Schema。14 条 Evidence 包括 8 条页面和 6 条事实原句，另有 Identity 5、Name 8、Observation 6、Review 6。六条候选均有年份、逐字原句及 hold。0 条错误。两次独立实跑及禁止联网、禁止启动进程的回放，records、errors 及 5 份 selection 逐字节相同。
- 哈佛英文 2024 学生 21,189。北大中文 2025 学生 50,481、2021 教师 12,683。MIT 英文 2025 学生 11,816。东京大学英文 2022 学生 28,133、教师 6,311。东京大学 Q7842 经英文 1390908446、日文 112148702 验证，日文未提取到符合本次规则的带年份总数。清华无合格数字，未补零。旧夹具 Q172713 的真实英文 sitelink 为 Týr，不能用于大学验收。
- [tag-records.jsonl](tag-records.jsonl) 为 5 校 × 3 标签。5 条 dual_source，10 条 unknown。两次独立抽取后按原句规则判定的 JSONL 相同，离线重算 records / report / query 逐字节一致。与之分开，历史规则集有 5 个预填真实案例及 10 个合成夹具，合成结果为 3 双源、6 未知、1 复核。[26 项测试](tests.log) 全通过。

## 事项 102 和 103 的五条真实案例

| 案例 | 229 的 20261026 lastrevid 与声明 | Wikipedia oldid 与判据 | 结果 |
|---|---|---|---|
| 哈佛常春藤 | Q13371 · 2560802993 · P463→Q49113 | en 1389574589，导语直接描述该校为 Ivy League 研究型大学 | dual_source |
| 北大 985 | Q16952 · 2547941186 · P1416→Q2502602 | zh 95732263、en 1388081922，明确历史项目建设高校 | dual_source |
| 北大 211 | Q16952 · 2547941186 · P1416→Q1970502 | zh 95732263、en 1388081922，单独核对 211 | dual_source |
| MIT 常春藤 | Q49108 · 2559648461 · 未命中 P463→Q49113 | en 1391714896，比较和并列提及，均无直接成员或否定陈述 | unknown |
| 清华常春藤 | Q16955 · 2553609295 · 未命中 P463→Q49113 | zh 95732274、en 1391918420，此轮取页成功，无直接证据 | unknown |

逐条原句、字符偏移、声明 ID、rank 和限定符见 proof.json 的 item103。另有清华 985、211 两条双源，不计入这五例。历史项目关系不代表现行身份。所有命中声明的限定符均为空，字典时期 verified=false。20261026 和 Wikipedia 的修订时间不同，双源表示关系吻合，不能证明同一日期的状态。未发现真实“仅 211”样例。未覆盖事项 95 全部 30 校。

## 复现

在本仓库的 `wiki-extract/` 下用 POSIX shell 操作。先在 229 只读重建投影并比对（仓库已附投影，可离线核查）。脚本锁定根 manifest 和完成审计报告 SHA-256，核对 scan_complete、完整批次数、原始字节及投影审计、源校验。只读指定实体的版本、sitelinks、P463 和 P1416 结构字段，按目标和限定符筛选。20261026 已完成 3438 批，publication_allowed=false，仅供内部核验。20261207 检查时 scan_complete=false，未读取其批次。投影只支持本次学校和目标，更新版本或增加带限定符的声明需重新审计。

```sh
ssh 192.168.1.229 '~/wikidata-research/.venv-benchmark/bin/python -' < live/export_snapshot.py > /tmp/uni-snapshot-227.json
python3 -c 'import json; assert json.load(open("live/snapshot.json")) == json.load(open("/tmp/uni-snapshot-227.json"))'
work=$(ssh 192.168.1.227 'mktemp -d /tmp/wiki-gate-XXXXXXXX')
scp -qr src schemas tests live fixtures contract-v1-draft1 "192.168.1.227:$work/"
echo "$work"
```

在 227 进入上面输出的**新目录**，使用现有 Python 3.14、jsonschema 及本地已配置的 OpenCode 1.14.50。每次冷跑使用新目录，保留首次 gateway.json。重用目录时缓存和断点会影响统计。

```sh
python3 -B -m unittest discover -s tests -v
export UNIRANK_220_MIN_INTERVAL=2 UNIRANK_220_ALLOW_ONE_RETRY=1
python3 -m src.cli run --adapter http --extractor opencode --input live/input.json --out accept --no-resume
python3 -m src.cli validate --out accept
python3 -m src.cli tags --enabled --live-run accept --out labels
python3 -m src.cli tag-query --out labels --qid Q16952 --label project_985
python3 -m live.verify > proof.json
python3 -m src.cli tags --enabled --out examples
```

`live.verify` 内部禁止 socket 连接和启动外部进程，分别在新目录复跑暖缓存、离线 replay、idempotency、标签 --offline，检查原句、主体、修订、哈希和五例预期。需单独复核第二次冷跑时执行以下命令。若网关重新抓取，fetched_at 可能变化，此时需按修订和正文哈希区分采集时间差异。

```sh
python3 -m src.cli run --adapter http --extractor opencode --input live/input.json --out second
python3 -m src.cli tags --enabled --live-run second --out second-labels
python3 -m src.cli idempotency --a accept --b second
cmp labels/tag-records.jsonl second-labels/tag-records.jsonl
```

## 诊断与边界

- 事项 100 的 220 网关仅接受 227，正文走 `/wiki/<lang>/title/<title>?revision=<revid>`，映射走 `/wikidata/sitelinks?qid=...`。不使用 CONNECT、系统代理或直连。227 串行发起，默认间隔 1 秒，最短 0.25 秒。429 仅可选重试一次，Retry-After 超过 30 秒则暂停队列，等待指示时间后去掉 --no-resume 续跑。网关没有独立 pageprops QID 字段，主体绑定依赖映射、预期英文名和返回标题，重定向不匹配即隔离。
- 实测 run --format json 退出 0 时会漏掉 text 事件。该轮 5 次事实调用有 2 次、4 次标签调用有 1 次漏报。相同会话的本地 export 存在完整回答。程序校验会话、父消息、原始提示、provider、模型、完成状态，仅读最终答案。禁止工具执行和云端回退，未记录会话标识、配置、密钥或推理文本。CLI 侧只能核实本地 New API 路由，未审计服务内部转发。
- 候选收窄至前 200 行信息框的明确师生总数和含标签别名的最多 32 个短句。模型选行，程序校验原文，保留未经归一化的引文。无别名候选时不调用标签模型。模型原始判断可能波动，例如 MIT 并列提及曾被判负，规则要求明确否定词，否则只记提及。缺失与歧义分别进入 unknown 和 review。完整正文与模型缓存留在 227 的临时工作目录，不提交仓库。

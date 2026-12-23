# 事项 101 · 六项主体歧义离线复核

依据 tom `01f725a` 的复核意见，在 227 独立目录读取原批次缓存，重评 [9c748a8 原始记录](../pilot-31/tag-records.jsonl)。原始五校、31 校报告、正文缓存和模型选择全部保留。此次未抓取页面、调用模型、发送状态事件或写榜。仍只供内部审查，快照 20261026 的 publication_allowed=false。

[重评 93 条](tag-records.jsonl) · [新版报告](tag-report.json) · [逐句差异](changes.json) · [回放校验](review.json) · [tom 正规化比对](normalized.json) · [227 测试日志](tests.log)

| 真实记录 | 双源支持 | 单源支持 | 冲突复核 | 未知 |
|---|---:|---:|---:|---:|
| 原批次 | 9 | 1 | 6 | 77 |
| 本次 | 15 | 1 | 0 | 77 |

共 31 校 × 3，夹具 0。87 条记录完全相同。六项均从 conflict/review 变为 supported/dual_source，依据是同一学校、同一项目的中文直接正句和独立 P1416 结构声明。六处英文 It 仍为 ambiguous，未作指代推断。北邮 211 仍为单源，985 和常春藤仍未知。时期沿用字典，均为 verified=false。

## 六项差异

表中正文位置为 oldid 和从 0 起算的字符偏移。各行结构声明为对应主体的 P1416，rank=normal、qualifiers 为空。完整声明 ID、句子摘要、原判和重评状态见 [changes.json](changes.json)，原句、标题、页面和修订绑定见 [原始证据](../pilot-31/tag-report.json) 及 [绑定文件](../pilot-31/bindings.json)。

| 主体 | 项目 | 结构对象及声明 ID 前段 | 中文修订 / 偏移 | 中文主体与项目证据 | 英文未决修订 / 偏移 |
|---|---|---|---|---|---|
| 中国科学技术大学 Q1074103 | 211 | Q1970502 · DE79605C | 95795559 / 1054 | 中國科學技術大學，原 211 工程重点建设大学，繁体全名核验后 ambiguous → positive | 1390181934 / 2763 |
| 中国科学技术大学 Q1074103 | 985 | Q2502602 · 6DDDE02F | 95795559 / 1054 | 中國科學技術大學，原 985 工程重点建设大学，繁体全名核验后 ambiguous → positive | 1390181934 / 2763 |
| 吉林大学 Q1432030 | 211 | Q1970502 · 26DA49BA | 94519984 / 1528 | 标题精确匹配，原 211 工程重点建设大学，positive 不变 | 1391213422 / 2916 |
| 吉林大学 Q1432030 | 985 | Q2502602 · ABF01AFF | 94519984 / 1528 | 标题精确匹配，原 985 工程重点建设大学，positive 不变 | 1391213422 / 2916 |
| 中山大学 Q178972 | 211 | Q1970502 · 931B5759 | 95989777 / 3982 | 标题精确匹配，原 211 工程重点建设大学，positive 不变 | 1390941595 / 2657 |
| 中山大学 Q178972 | 985 | Q2502602 · 8D6BA646 | 95989777 / 3982 | 标题精确匹配，原 985 工程重点建设大学，positive 不变 | 1390941595 / 2657 |

- [聚合规则](../../src/live_tags.py) 仅在中文全名已绑定、该项目直接成员谓词成立、同主体且其余歧义均为符合限定模式的英文 It 时允许正句成立。It 单独出现仍待审。明确反证、其他主体歧义、QID 冲突或同语标题不一致仍复核。路径级快照与页面标题错配直接停止。中科大政策段、吉林大学信息框和预审句均保留为 mention。
- [标题别名生成器](../../pilot/title_aliases.py) 从两个已审计投影的 zhwiki 标题出发，使用 ICU 78.3 的 Hans-Hant 和 Hant-Hans 做全文往返。只接纳能还原且在投影内无跨主体碰撞的完整别名，生成 [33 对标题](../../schemas/zh-title-aliases.json)。判定时核对句首全名及后续边界，不使用简称、学校特判或全文模糊替换。此表覆盖范围限于已验证投影，未覆盖的写法仍需核对。
- [回放程序](../../pilot/review.py) 禁止网络和子进程，以 --offline 两次读取相同模型选择。三份标签文件逐字节一致，93 组查询通过。重新核对 42 个历史调用及 87 条原句的绑定，绑定文件与原批次逐字节一致。逐项恢复判定字段后，六条记录的证据及其他字段与原始记录相等。tom `f74df60` 的 compare_records 匹配 93 键，只有 decision、evidence_state 各六处变化，时期差异、词表冲突及单侧缺项均为 0，原五个基准样例全匹配。
- 联调 schema 与 tom `f74df60` 原件一致，报告通过两者校验，词表与 tom 的报告一致。period_forms 定义对象和扁平表示，integration_vocabulary 描述历史接口。旧 `afd83f7` 禁止新增字段，直接校验新报告会失败，仅在内存移除这两个词表段后通过。反向用新版校验原报告恰有两项缺失。测试覆盖删字段、错类型、附加键、混用判定轴、篡改偏移、明确否定、异主体、跨项目误推及简称误配。
- Windows 45 项通过。227 通过 44 项，跳过 1 项仅授权客户端持有的历史状态回执测试。隔离测试只使用临时 HOME 和模拟传输。

## 复现

在仓库根目录准备只读参考文件。把 refs 及 wiki-extract 下的 src、schemas、tests、pilot、live、fixtures、contract-v1-draft1、reports 放到 227 新建的私有工作目录，保留目录层级。原验收目录无需更改。

```sh
mkdir refs
git show afd83f7:wiki-extract/schemas/tag-output.schema.json > refs/afd83f7.json
git show f74df60:wiki-extract/schemas/tag-output.schema.json > refs/f74df60.json
git show f74df60:wiki-extract/out/tags/tag-report.json > refs/tom-report.json
```

以下命令在 227 私有工作目录执行，需 Python 3.10+、jsonschema 和原批次缓存。仅重建别名时需要 ICU。为防覆盖，回放输出目录必须尚不存在。

```sh
umask 077
unset STATUS_SSH
export STATUS_ENABLED=0
base="$HOME/.local/share/unirank/wiki-extract/pilot-v1"
ln -s "$base/run" run
ln -s "$base/result" baseline
ln -s "$base/verified-history" verified-history
export PYTHONPATH="$base/status_contract"
python3 -B -m pilot.title_aliases | cmp schemas/zh-title-aliases.json -
python3 -B -m pilot.review checked
cmp checked/tag-records.jsonl reports/pilot-31-review/tag-records.jsonl
cmp checked/tag-report.json reports/pilot-31-review/tag-report.json
python3 -B -m unittest discover -s tests -v
```

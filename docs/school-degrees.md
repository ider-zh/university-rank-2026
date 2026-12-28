# 学位授权与重点学科 · 公开投影 v1

D01 采用独立同源目录 `/data/school-degrees/v1/`。本版统计中国大陆高校按学科层次或专业学位类别取得的授权及国家重点学科，按当前千校目录的 `countryCode = CN` 和学校 QID 匹配。中英日、静态校页与查询校页共用，独立于招生省、高考映射和美国统计。正式默认仅一份空 `index.json`，内容为 `{"schema_version":1,"by_qid":{}}`。

## 发布字段

- 索引 by_qid 的键是学校 QID，值是学校文件原始字节的 SHA-256，64 位小写十六进制。文件命名为 `QID-摘要.json`，禁止改写换行。每份 JSON 不超过 128 KiB，UTF-8，响应类型 application/json。不允许多余字段或重复键（含转义同名）。
- 学校文件恰有 `schema_version: 1`、`qid`、`publication: "approved"`、`school_verified: true` 和 `groups` 数组，数组长度 1–3。每组恰有 `kind`、`school_qid`（等于 qid）、`reviewed: true`、`year`（整数，1900 至当前年）和 `counts` 对象。同校每个 kind 仅一组，前台总按下表顺序。
- counts 至少有下表允许的一项。只收 JSON 非负安全整数，单位为个。真实 0 保留。缺项省略键，不填 null、空串、占位数或估计值。缺整组省略组，全部缺失省略文件及索引键。结构错误或冲突时整校扩展隐藏。使用另一年数据时替换整组，不拼接跨年数据。

| kind | 统计对象和年度 | counts 可用字段 |
|---|---|---|
| doctoral | 截至该年，博士学位授权 | first_level 一级学科授权点，professional_categories 专业学位类别授权点 |
| masters | 截至该年，硕士学位授权 | first_level 一级学科授权点，professional_categories 专业学位类别授权点 |
| national_key | 该年评选的国家重点学科 | first_level 一级学科，second_level 二级学科 |

三组各自核对学校、授权层级或认定批次、统计年度、计数、零值和发布许可。一个层次不得从另一层次推算，不合计跨层级计数。不混入二级授权点、博士后流动站、重点培育学科、省级重点或其他建设计划。审签标志由受控发布者填写，摘要保护文件一致性。证据、人员、授权记录及候选留在站外审核系统。仅结构合规不能替代人工核验。

## 校验、更新与撤回

结构见 `schemas/school-degrees-v1.schema.json`。另须在工作树根目录运行校验器核对目录成员、学校、年份、去重、摘要和完整投放树。单校检查只返回文件名和摘要，完整树校验需在独立暂存目录放好已审核学校文件与索引。命令只读。

```powershell
node scripts/validate-school-degrees.mjs --entry G:/reviewed/school.json
node scripts/validate-school-degrees.mjs G:/reviewed/v1
node scripts/validate-school-degrees.mjs
node --test tests/school-degrees.test.mjs
```

最后一条使用隔离样例，禁止把测试样例发布到站点。默认公开树校验纳入 npm run data:validate。首版前端需随站部署一次，之后可按独立前缀原子切换校验通过的快照，或先放新文件最后更新索引，无需重建。整体托管则随站重建、校验和部署。不得用旧版空索引覆盖独立挂载。使用 HTTPS 或 localhost/127.0.0.1，索引及 JSON 请求 no-store，不接受重定向，超时 8 秒。每份符合条件的文档读一次索引，命中才追加对应学校文件，不轮询。撤回时移除索引项、旧文件及代理缓存。完整刷新读取最新结果，已打开页面与往返缓存可能仍保留原快照。

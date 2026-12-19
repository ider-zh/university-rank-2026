# 2026 年高考录取线开发与验收

分支 `jack/gaokao-lines` 从 `main` 的 `1ee3d45` 创建。仅本地构建，未部署。三语入口分别为 `/zh/gaokao/`、`/en/gaokao/`、`/ja/gaokao/`。院校名、科类、批次、专业等来源字段保留中文，界面控件与提示按语言切换。站点其他页面暂无日语版，日语入口的站点导航指向中文版。

## 范围与访问

- 来源为掌上高考 gaokao.cn 提供的录取线，与省考试院投档线口径不同。仅使用 `gaokao-cn-20261219` 的 2026 年验收清单，6,112 个分区全部逐文件核验 SHA-256，含 90 个修复分区。普通分区只接受 complete / empty，修复分区必须有原始 unstable 记录、修复 complete 和一致的唯一行数。
- 招生省来自 `admission_province_id`，院校按 `schools.csv` 中的 `school_id` 标识。3,056 个名册校码中，2,809 个有院校或专业组线，2,721 个有专业线。全国按校码去重。单省院校数只统计有院校或专业组线的校码。
- 在 `/zh/gaokao/?province=22` 查吉林。院校示例为 `/zh/gaokao/school/?province=22&school=140&subject=物理类&batch=本科批&q=计算机类`。两张表独立搜索、分页，默认最低分降序。专业可按专业名称、专业类和门类检索。筛选、翻页和展开专业均写入查询参数。2026 是唯一可选年份。
- 25 个站内中国高校 QID 是核验候选。截至本次交付，独立核验映射尚未提供，已确认互链 0 个。静态与动态院校详情页及反向入口仅读取 [核验名单](../src/data/gaokao-links.json) 中的 `qid / school_id / title`，不按名称、数字或所在地推断。名单有记录时先按校码选招生省。
- 历年趋势仅显示“历史年份待验收”，不绘制单年或未验收年份。后续需逐年核对统计口径，断年不得插值。

## 分片与覆盖

[索引](../public/data/gaokao-2026/index.json) 记录版本、生成时间、两份清单摘要、列顺序及省级统计。每省一个 JSON，按列顺序存储行数组，重复文本通过省内 strings 字典引用。按站点已有简体转换处理展示文本。压缩前上限 8,000,000 字节，最大为河北 6,644,795 字节。超过上限时按校码 SHA-256 前缀递归拆分，院校视图只取该校所在分片。gzip 采用 Node 默认压缩参数，仅作体积估算，统计不含索引和仓内审计文件。

| 招生省及文件 | 院校数 | 院校及组线 | 专业行数 | 原始字节 | gzip 字节 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [11 北京](../public/data/gaokao-2026/11.json) | 746 | 2,005 | 3,040 | 697,747 | 124,515 |
| [12 天津](../public/data/gaokao-2026/12.json) | 1,111 | 3,509 | 4,073 | 1,006,784 | 182,477 |
| [13 河北](../public/data/gaokao-2026/13.json) | 2,264 | 5,772 | 50,371 | 6,644,795 | 1,200,755 |
| [14 山西](../public/data/gaokao-2026/14.json) | 1,944 | 8,971 | 9,747 | 2,447,631 | 432,822 |
| [15 内蒙古](../public/data/gaokao-2026/15.json) | 1,562 | 7,429 | 21,600 | 4,419,768 | 805,989 |
| [21 辽宁](../public/data/gaokao-2026/21.json) | 1,512 | 3,523 | 21,420 | 3,003,476 | 563,764 |
| [22 吉林](../public/data/gaokao-2026/22.json) | 1,382 | 5,314 | 17,897 | 3,329,436 | 620,492 |
| [23 黑龙江](../public/data/gaokao-2026/23.json) | 1,549 | 6,582 | 7,437 | 1,638,202 | 310,962 |
| [31 上海](../public/data/gaokao-2026/31.json) | 718 | 1,952 | 2,098 | 464,177 | 92,623 |
| [32 江苏](../public/data/gaokao-2026/32.json) | 1,557 | 7,062 | 7,749 | 1,867,661 | 323,390 |
| [33 浙江](../public/data/gaokao-2026/33.json) | 1,681 | 2,583 | 25,743 | 3,424,535 | 668,860 |
| [34 安徽](../public/data/gaokao-2026/34.json) | 2,277 | 9,439 | 10,311 | 2,284,935 | 440,598 |
| [35 福建](../public/data/gaokao-2026/35.json) | 1,603 | 5,745 | 12,335 | 2,166,061 | 387,147 |
| [36 江西](../public/data/gaokao-2026/36.json) | 531 | 2,610 | 9,843 | 1,713,194 | 305,811 |
| [37 山东](../public/data/gaokao-2026/37.json) | 2,174 | 3,459 | 38,812 | 5,386,029 | 1,078,396 |
| [41 河南](../public/data/gaokao-2026/41.json) | 1,413 | 8,695 | 15,277 | 3,106,735 | 535,998 |
| [42 湖北](../public/data/gaokao-2026/42.json) | 1,846 | 7,877 | 7,365 | 1,869,858 | 344,226 |
| [43 湖南](../public/data/gaokao-2026/43.json) | 1,827 | 8,716 | 9,916 | 2,192,172 | 410,791 |
| [44 广东](../public/data/gaokao-2026/44.json) | 1,804 | 9,353 | 9,000 | 2,598,187 | 454,070 |
| [45 广西](../public/data/gaokao-2026/45.json) | 1,938 | 8,216 | 9,966 | 2,310,289 | 426,869 |
| [46 海南](../public/data/gaokao-2026/46.json) | 1,448 | 4,024 | 4,197 | 980,030 | 180,766 |
| [50 重庆](../public/data/gaokao-2026/50.json) | 1,728 | 4,313 | 26,387 | 4,166,056 | 732,782 |
| [51 四川](../public/data/gaokao-2026/51.json) | 521 | 3,375 | 11,418 | 2,566,167 | 391,289 |
| [52 贵州](../public/data/gaokao-2026/52.json) | 2,098 | 5,183 | 36,273 | 5,659,072 | 1,051,344 |
| [53 云南](../public/data/gaokao-2026/53.json) | 1,075 | 4,890 | 8,313 | 1,794,976 | 322,941 |
| [54 西藏](../public/data/gaokao-2026/54.json) | 25 | 51 | 206 | 32,150 | 7,527 |
| [61 陕西](../public/data/gaokao-2026/61.json) | 433 | 1,947 | 6,752 | 1,241,115 | 228,323 |
| [62 甘肃](../public/data/gaokao-2026/62.json) | 1,899 | 8,290 | 7,358 | 1,784,427 | 340,399 |
| [63 青海](../public/data/gaokao-2026/63.json) | 297 | 573 | 2,647 | 448,845 | 88,678 |
| [64 宁夏](../public/data/gaokao-2026/64.json) | 314 | 1,292 | 3,560 | 626,587 | 125,005 |
| [65 新疆](../public/data/gaokao-2026/65.json) | 1,667 | 7,068 | 4,916 | 1,066,948 | 188,758 |
| 全国 | 2,809 | 159,818 | 406,027 | 72,938,045 | 13,368,367 |

## 空项及专业组证据

| 核验项 | 院校及组线 | 专业线 |
| --- | ---: | ---: |
| 有专业组 | 125,606 | 191,437 |
| 无专业组 | 34,212 | 214,590 |
| 有组键但缺组名 | 0 | 0 |
| 最低位次缺失 | 7,044 | 2,083 |
| 招生类型缺失 | 0 | 364,561 |
| 原字段 num 有值 | 42,651 | 0 |
| 专业代码缺失 | 不适用 | 2,787 |
| 专业类缺失 | 不适用 | 4,598 |

- 最低分均为正数，最低位次无 0。数值和状态分别保存，空项显示“—”并提示“无记录”。仅 zero 状态显示 0。缺记录不推断招生情况。院校侧批次 ID 全有，专业侧全部缺失，用来源批次名筛选。专业门类与专业类各有 401,429 行可用，分别取 raw.level2_name 和 raw.level3_name。
- raw.num 的官方计划数口径尚未核实，因此保留 plan_count 及状态，不展示计划数列，也不拿 admissions 替代。专业侧 plan_count 全为 blank。无独立校区字段，不从专业名推断。
- 以校码、招生省、年、批次名、科类、非空 special_group 限定候选，再核对组名、组要求和招生类型。首选科目代码在 12,296 条候选中分别为 0 和空串，比较时统一这两种无代码标记，原值仍分别保留。严格同类型且唯一 12,777 条，类型缺失且组唯一 170,625 条仅挂组线，不补类型。类型缺失多候选 745 条、类型不符 6,672 条、无候选 618 条及无组 214,590 条均不挂组线。
- [分省关联审计](gaokao-groups/) 独立存放数组，每条依次为校码、专业源行号、关联状态、院校线候选源行号。源行号从 1 起，院校线文件按白名单区分原分区与修复分区。专业主表仅记录唯一挂接的 group_line。按白名单相对路径加行号构建关联前与分片回读后的多重集，406,027 个键逐个相等且各出现一次。
- 清华 140 吉林物理本科批 624274（008）组线 696 / 53，026 计算机类 707 / 12。河南 1047 组 755569（102）候选为护理类 486 和普通类 488，04 生物技术 493 仅一行，展开提示“未关联专业组线”。回归测试另验证等量丢一重一、候选展开导致行数膨胀两种情况均被拒绝。

## 截图与交互实测

Chromium 实测页面宽度分别为 390、768、1440 像素，与视口宽度相同。表格右边界分别为 370、728、1340 像素。窄屏把科类、批次、招生类型、组别与要求排到第二行，主列保留院校或专业、最低分、最低位次。

| 视口 | 省份入口 | 省表 | 院校 | 专业与历史待验收 | 英文 | 日文 |
| --- | --- | --- | --- | --- | --- | --- |
| 390 × 844 | [入口](screenshots/gaokao-lines/390-directory.png) | [省表](screenshots/gaokao-lines/390-province.png) | [院校](screenshots/gaokao-lines/390-school.png) | [专业](screenshots/gaokao-lines/390-major.png) | [EN](screenshots/gaokao-lines/390-en.png) | [JA](screenshots/gaokao-lines/390-ja.png) |
| 768 × 1024 | [入口](screenshots/gaokao-lines/768-directory.png) | [省表](screenshots/gaokao-lines/768-province.png) | [院校](screenshots/gaokao-lines/768-school.png) | [专业](screenshots/gaokao-lines/768-major.png) | [EN](screenshots/gaokao-lines/768-en.png) | [JA](screenshots/gaokao-lines/768-ja.png) |
| 1440 × 900 | [入口](screenshots/gaokao-lines/1440-directory.png) | [省表](screenshots/gaokao-lines/1440-province.png) | [院校](screenshots/gaokao-lines/1440-school.png) | [专业](screenshots/gaokao-lines/1440-major.png) | [EN](screenshots/gaokao-lines/1440-en.png) | [JA](screenshots/gaokao-lines/1440-ja.png) |

[空省模拟](screenshots/gaokao-lines/no-province.png) · [四川农业大学在北京无专业线](screenshots/gaokao-lines/no-majors.png) · [检索空态](screenshots/gaokao-lines/no-results.png) · [缺位次](screenshots/gaokao-lines/missing-rank.png) · [候选歧义](screenshots/gaokao-lines/ambiguous.png) · [503 与重试](screenshots/gaokao-lines/retry.png)。空省与 503 由测试拦截请求模拟，撤销拦截后重试成功，未修改产物。

## 复验

```sh
node scripts/gaokao/build-lines.mjs --verify-hash
node scripts/gaokao/verify-lines.mjs
node --test tests/gaokao.test.mjs
npm run check
npm run build
python tests/gaokao-browser.py --dist dist --screenshots reports/screenshots/gaokao-lines
```

构建默认读取本机 LOCALAPPDATA 下的 gaokao-cn-run-641aeae75357，也可用 GAOKAO_ROOT 指向该目录。省略 --verify-hash 时跳过逐文件摘要，清单与校名册摘要仍校验。CI 或发布前须运行带参数的构建。浏览器测试复用本机 Python Playwright 和 Chromium，站点未增加依赖。

Windows 默认检出 CRLF 使原有排名样本字节校验失败。本次在独立 LF 副本中完成全站数据校验和静态构建，未改工作区排名或相册。Node 测试 44 项通过（含 8 项新测试），Windows 下关闭 Sharp 缓存避免已有媒体测试临时文件被锁。另用 Python 独立运行 42 项测试通过。分片回读测试逐项断言上表缺失分布、专业源标识唯一、关联类型数量及挂接的原行字段。

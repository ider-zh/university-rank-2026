# 真实三校验收误报归因表（事项 142/147 修正版）

只读复用 backend profile/evidence 与本地 qa 20 份 live + 20 份 state wikitext；未改 backend/前端/生产/线上，未重抓网页，未调用模型。

原始 ERROR 合计 55：误报 55、实错 0；三校待核 34、缺口 4（12+15+7=34 / 1+2+1=4），均保留不降级。

## 事项 147 修正要点

- 哥大 3 条由实错改判误报：此前误用旧修订（undergrad 9,761 / postgrad 26,888）。evidence.source 与 227 state 缓存 rev=1392619960、sha=7de0c1dd… 一致，Infobox 明列 students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024），全部有据。
- 新增反例：修订错配、undergrad/postgrad 对调、错年/学期错配、无据数值均 ERROR；仅同字段证据互证，不放行全文数字或引用编号。

## 同值跨语表达与字段语义口径

- `12月` = `December`；`1911年4月29日` = `April 29, 1911`；founded/established 同义映射。
- `310.7亿` = `31.07 billion`；`179亿美元` = `17.9 billion`；`580.68万册` = `5.8068 million volumes`。
- `King's College` 为 `国王学院` 英文原名；`former Imperial Universities` 与 `京都帝国大学` 属同一沿革口径。

## Q16955 — 清华大学 / Tsinghua University
- 当前修订：en=1392580524，zh=95732274，ja=缺口；primary=zh；SHA 与 227 state 缓存一致=True
- 原始 findings：{'PASS': 32, 'ERROR': 20, '待核': 8, '缺口': 1}；归因后：{'PASS': 47, 'ERROR': 0, '待核': 12, '缺口': 1}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001', '31.07', '5.8068'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['4', '29', '1911'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['29', '1911'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：budget 含同字段证据未出现的数值 ['31.07'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['4', '29', '1911'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.value_consistency` | zh | faculty 与原文基准数值/单位/年份不一致：产出 ('12', '2020', '3882')，原文 ('12', '2020', '35', '3882', '54') | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.value_consistency` | en | budget 与原文基准数值/单位/年份不一致：产出 ('07', '2020', '31', '310')，原文 ('2020', '310') | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（faculty）：zh=('12', '2020', '3882'); en=('2020', '3882'); ja=('12', '2020', '3882') | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（budget）：zh=('2020', '310'); en=('07', '2020', '31', '310'); ja=('2020', '310') | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1392580524/95732274 |

归因后仍为 ERROR 的项：
- 无。

待核 / 缺口明细：
- 缺口 `BASELINE.ja_original` [ja] 本地缓存无 ja 导语/Infobox 原文，ja 仅做结构与跨语一致性检查；原文对照待补证据
- 待核 `BASELINE.boundary` [-] [unit-year-drift/endowment] en ~¥6 billion (2023) 与 zh 73亿人民币 数值/年份口径不同，不得推算涨幅
- 待核 `BASELINE.boundary` [-] [same-name-boundary/name] Tsinghua Holdings/清华控股 等关联机构不得当作清华大学；旧版曾发现关联机构混入
- 待核 `BASELINE.boundary` [-] [campus-boundary/campus] zh campus 为“北京、深圳”；zh campusSize 明确不含深圳国际研究生院与附属医院，不得跨校区合并面积
- 待核 `BASELINE.boundary` [-] [key-parenthesis/motto] en 自强不息、厚德载物 与 zh 自强不息 厚德载物 仅标点不同，不得改字
- 待核 `FACT.snapshot_conflict` [en] staff[en] 旧快照 ['17270'] 与当前修订字段 ['17270', '31', '2024', '26', '2025'] 冲突，留待核（不阻断、不自动放行）
- 待核 `FACT.snapshot_conflict` [en] endowment[en] 旧快照 ['6', '2023'] 与当前修订字段 ['6'] 冲突，留待核（不阻断、不自动放行）
- 待核 `FACT.snapshot_conflict` [zh] endowment[zh] 旧快照 ['73'] 与当前修订字段 ['73', '2017', '2018', '08', '05', '03', '20', '06'] 冲突，留待核（不阻断、不自动放行）
- 待核 `FACT.value_consistency` [en] established 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留
- 待核 `FACT.value_consistency` [zh] faculty 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [en] faculty 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留
- 待核 `FACT.value_consistency` [zh] staff 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [en] staff 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核

## Q49088 — 哥伦比亚大学 / Columbia University
- 当前修订：en=1392619960，zh=None，ja=缺口；primary=en；SHA 与 227 state 缓存一致=True
- 原始 findings：{'PASS': 27, 'ERROR': 20, '待核': 14, '缺口': 2}；归因后：{'PASS': 42, 'ERROR': 0, '待核': 15, '缺口': 2}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '179', '2581', '4738', '9164', '26009', '35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['国王学院'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '2581', '4738', '9164', '26009', '35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '179', '2581', '4738', '9164', '26009', '35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：endowment 含同字段证据未出现的数值 ['179'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：endowment 含同字段证据未出现的数值 ['179'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（endowment）：zh=('17', '179', '2026'); en=('17', '2026'); ja=('17', '179', '2026') | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |
| ERROR | `FACT.unit_drift` | - | 跨语单位/量级不一致（endowment）：zh=['SCALE_100M', 'SCALE_B']; en=['SCALE_B']; ja=['SCALE_B'] | 误报（已修正） | 227 state 缓存 rev=1392619960、sha 7de0c1dd… 与 evidence.source 一致；students 35,173 / undergrad 9,164 / postgrad 26,009（fall 2024）为当前修订字段证据 |

归因后仍为 ERROR 的项：
- 无。

待核 / 缺口明细：
- 缺口 `BASELINE.ja_original` [ja] 本地缓存无 ja 导语/Infobox 原文，ja 仅做结构与跨语一致性检查；原文对照待补证据
- 待核 `BASELINE.boundary` [-] [cross-language-drift/students] en 36,649 与 zh 35,769（2024年秋季）数值不同
- 待核 `BASELINE.boundary` [-] [unit-year-drift/endowment] en $14.8 billion (2024) 与 zh $109亿 (2019) 年份/币种口径不同
- 待核 `BASELINE.boundary` [-] [key-parenthesis/formerNames]  King's College (1754–1784)、Columbia College (1784–1896) 年份括注不可丢
- 待核 `BASELINE.boundary` [-] [same-name-boundary/name] 全称 Columbia University in the City of New York 与通称 Columbia University 不可混为不同主体；所在地为 Manhattan 上城晨边高地
- 待核 `FACT.snapshot_conflict` [en] students[en] 旧快照 ['36649'] 与当前修订字段 ['36649', '2022'] 冲突，留待核（不阻断、不自动放行）
- 待核 `FACT.snapshot_conflict` [en] faculty[en] 旧快照 ['4628'] 与当前修订字段 ['4628', '2013', '2022', '28'] 冲突，留待核（不阻断、不自动放行）
- 待核 `FACT.snapshot_conflict` [en] endowment[en] 旧快照 ['14.8', '2024'] 与当前修订字段 ['17.9', '2026'] 冲突，留待核（不阻断、不自动放行）
- 缺口 `FACT.key_parenthesis` [ja] 该语种无可核实锚点词（ja 原文缺口），关键括注检查待补证据
- 待核 `FACT.value_consistency` [en] motto 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留
- 待核 `FACT.value_consistency` [zh] president 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留
- 待核 `FACT.value_consistency` [zh] students 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [en] students 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [zh] faculty 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [en] faculty 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [zh] endowment 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核
- 待核 `FACT.value_consistency` [en] endowment 旧快照与当前修订字段冲突，产出按当前证据呈现，留待核

## Q336264 — 京都大学 / Kyoto University
- 当前修订：en=1383103306，zh=None，ja=112133968；primary=ja；SHA 与 227 state 缓存一致=True
- 原始 findings：{'PASS': 26, 'ERROR': 15, '待核': 6, '缺口': 1}；归因后：{'PASS': 43, 'ERROR': 0, '待核': 7, '缺口': 1}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['6', '749', '10000'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['京都帝国大学'] | 误报（已修正） | evidence aliases/claims 引文含英文原名与等价表述，非错译/丢失 |
| ERROR | `FACT.key_parenthesis` | en | 关键括号/括注信息丢失：缺少锚点内容 ['Imperial Universities'] | 误报（已修正） | evidence aliases/claims 引文含英文原名与等价表述，非错译/丢失 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['6', '749', '10000'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['6', '18', '1897'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：campus 含同字段证据未出现的数值 ['3'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：affiliation 含同字段证据未出现的数值 ['6'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['18', '1897'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['6', '18', '1897'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：campus 含同字段证据未出现的数值 ['3'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.value_consistency` | zh | students 与原文基准数值/单位/年份不一致：产出 ('12852', '22426', '9574')，原文 ('22426',) | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |
| ERROR | `FACT.value_consistency` | en | students 与原文基准数值/单位/年份不一致：产出 ('12852', '22426', '9574')，原文 ('22426',) | 误报（已修正） | evidence field_evidence 引文与 numeric_format_variants 命中；rev=1383103306/None |

归因后仍为 ERROR 的项：
- 无。

待核 / 缺口明细：
- 缺口 `BASELINE.ja_original` [ja] 本地缓存无 ja 导语/Infobox 原文，ja 仅做结构与跨语一致性检查；原文对照待补证据
- 待核 `BASELINE.boundary` [-] [cross-language-fallback/*] en 侧多个数值字段 students/undergraduates/postgraduates/faculty/staff 的 language 均为 zh 或 en 混用；数值本身一致（22,426 等），但语言标注须按实际
- 待核 `BASELINE.boundary` [-] [same-name-boundary/name] 京都大学(Kyoto University) 与东京大学(University of Tokyo) 为不同主体；前身京都帝国大学(1897)
- 待核 `BASELINE.boundary` [-] [campus-boundary/campus] zh campus 列出吉田、宇治、桂三个校区，en 仅 333 acre；校区信息不可丢
- 待核 `WEBSITE.valid` [zh] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `WEBSITE.valid` [en] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `WEBSITE.valid` [ja] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `FACT.value_consistency` [en] established 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留

## 9 校 ERROR 复核（逐项）

| QID | 检查 | locale | 摘要 | 归因 | 依据 |
| --- | --- | --- | --- | --- | --- |
| Q11942 | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['13000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['13000'] |
| Q11942 | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['1855'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['1855'] |
| Q11942 | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['13000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['13000'] |
| Q11942 | `FACT.key_parenthesis` | en | 关键括号/括注信息丢失：缺少锚点内容 ['1854', 'Federal polytechnic'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['1854'] |
| Q11942 | `FACT.subject` | ja | 错误主体：未出现本校名，却出现禁用的他校/关联机构名 ['EPFL'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q11942 | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['13000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['13000'] |
| Q11942 | `FACT.no_unsupported_addition` | zh | 无据新增：affiliation 含同字段证据未出现的数值 ['4'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['4'] |
| Q11942 | `FACT.no_unsupported_addition` | zh | 无据新增：budget 含同字段证据未出现的金额量级 ['2.051e+09', '6.66e+08'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['08', '09', '2.051', '6.66'] |
| Q11942 | `FACT.no_unsupported_addition` | zh | 无据新增：endowment 含同字段证据未出现的金额量级 ['1.394e+09'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['09', '1.394'] |
| Q11942 | `FACT.no_unsupported_addition` | en | 无据新增：campus 含同字段证据未出现的数值 ['2'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['2'] |
| Q11942 | `FACT.no_unsupported_addition` | en | 无据新增：affiliation 含同字段证据未出现的数值 ['4'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['4'] |
| Q11942 | `FACT.no_unsupported_addition` | en | 无据新增：budget 含同字段证据未出现的金额量级 ['2.051e+09', '6.66e+08'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['08', '09', '2.051', '6.66'] |
| Q11942 | `FACT.no_unsupported_addition` | en | 无据新增：endowment 含同字段证据未出现的金额量级 ['1.394e+09'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['09', '1.394'] |
| Q11942 | `FACT.no_unsupported_addition` | ja | 无据新增：campus 含同字段证据未出现的数值 ['2'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['2'] |
| Q11942 | `FACT.no_unsupported_addition` | ja | 无据新增：affiliation 含同字段证据未出现的数值 ['4'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['4'] |
| Q11942 | `FACT.no_unsupported_addition` | ja | 无据新增：budget 含同字段证据未出现的金额量级 ['1000000', '2e+09', '6000000', '6e+08'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['08', '09', '1000000', '2'] |
| Q11942 | `FACT.no_unsupported_addition` | ja | 无据新增：endowment 含同字段证据未出现的金额量级 ['1.3e+09', '4000000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['09', '1.3', '4000000'] |
| Q11942 | `FACT.cross_language_drift` | - | 跨语事实漂移（endowment）：zh=('1.394e+09',); en=('1.394e+09',); ja=('1.3e+09', '4000000' | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q11942 | `FACT.cross_language_drift` | - | 跨语事实漂移（budget）：zh=('2.051e+09', '6.66e+08'); en=('2.051e+09', '6.66e+08'); ja=(' | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q11942 | `FACT.unit_drift` | - | 跨语单位/量级不一致（budget）：zh=['SCALE_100M']; en=['SCALE_B', 'SCALE_M']; ja=['SCALE_10K' | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['10', '100'] |
| Q11942 | `FACT.unit_drift` | - | 跨语单位/量级不一致（endowment）：zh=['SCALE_100M']; en=['SCALE_B']; ja=['SCALE_10K'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['10', '100'] |
| Q13371 | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['2000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['2000'] |
| Q13371 | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['新学院'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q13371 | `FACT.key_parenthesis` | en | 关键括号/括注信息丢失：缺少锚点内容 ['New College'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q13371 | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['2000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['2000'] |
| Q152838 | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['10010000'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['10010000'] |
| Q152838 | `FACT.subject` | ja | 错误主体/身份缺失：产出未出现基准可核实的本校名 | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q152838 | `FACT.year_mismatch` | zh | 错年/学期错配：faculty 产出年份 ['2023']，当前修订字段证据 ['2021'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['2021', '2023'] |
| Q152838 | `FACT.year_mismatch` | en | 错年/学期错配：faculty 产出年份 ['2023']，当前修订字段证据 ['2021'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['2021', '2023'] |
| Q152838 | `FACT.year_mismatch` | ja | 错年/学期错配：faculty 产出年份 ['2023']，当前修订字段证据 ['2021'] | 误报（证据命中） | evidence 引文/state 缓存命中 ['2021', '2023'] |
| Q16952 | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['1949', '2026'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['1949', '2026'] |
| Q16952 | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['1949', '2026'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['1949', '2026'] |
| Q16952 | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['1949', '2026'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['1949', '2026'] |
| Q34433 | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['书院联邦'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q738236 | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['医学学校'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 [] |
| Q738236 | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['7'] | 实错（证据未命中，保留 ERROR） | 未在 evidence/state 字段证据中命中 ['7'] |

9 校合计 ERROR 36（Wikipedia handoff 记 37，差异为工具本轮修正后的重新计数）。

## 37 → 36 差额核对（62ec0f1 → 当前）

| QID | 62ec0f1 | 当前 | 变化 |
| --- | --- | --- | --- |
| Q11942 | 19 | 21 | +2 |
| Q13371 | 4 | 4 | +0 |
| Q152838 | 5 | 5 | +0 |
| Q16952 | 3 | 3 | +0 |
| Q16955 | 0 | 0 | +0 |
| Q336264 | 0 | 0 | +0 |
| Q34433 | 1 | 1 | +0 |
| Q49088 | 3 | 0 | -3 |
| Q738236 | 2 | 2 | +0 |
| **合计** | **37** | **36** | **-1** |

- 哥大 Q49088 减 3：当前修订 rev=1392619960 的 state 缓存证明 9,164/26,009 有据，此前旧修订口径造成的 3 条误报已消除。
- Q11942 19→21：日文原 `['13000','23000']` 合并为仅 `13000`（德文限定词「约 23,000 学生 / 超过 13,000 雇员」按主体语义核对），中英文各新增 `13000` 一条，净 +2。
- Q152838 净数不变：三语 faculty 的 `no_unsupported_addition` 改为 `year_mismatch`（Mitarbeiterzahl 13.058 为 2023-12-01 含医学不含助理的雇员数），条数不变。


# 真实三校验收误报归因表（事项 142）

只读复用 backend 三份 profile 与 evidence、本地 qa 20 份 live wikitext 基准；未改 backend/前端/生产/线上，未重抓网页，未调用模型。

原始 ERROR 合计 55：误报 52、实错 3；归因后待核 6、缺口 4 均保留不降级。

## 同值跨语表达与字段语义口径

- `12月` = `December`；建校年 `1911年4月29日` = `April 29, 1911`（founded/established 同义映射）。
- `310.7亿` = `31.07 billion` = 3.107e10；`179亿美元` = `17.9 billion` = 1.79e10（量级归一，非漂移）。
- `580.68万册` = `5.8068 million volumes`；`749万册` = `7.49 million volumes`。
- `King's College` 为 `国王学院` 的英文原名（evidence aliases 引文），非错译；`former Imperial Universities` / `旧帝国大学` 与 `京都帝国大学` 属同一沿革口径。
- 仅同字段证据可互证；`9,164/26,009` 不在 evidence/227 live 字段中，属实错。

## Q16955 — 清华大学 / Tsinghua University
- 当前修订：en=1392580524，zh=95732274，ja=缺口；primary=zh
- 原始 findings：{'PASS': 32, 'ERROR': 20, '待核': 8, '缺口': 1}；归因后：{'PASS': 47, 'ERROR': 0, '待核': 12, '缺口': 1}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001', '31.07', '5.8068'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['16', '22', '33', '2001'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['4', '29', '1911'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['29', '1911'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：budget 含同字段证据未出现的数值 ['31.07'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['4', '29', '1911'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：campus 含同字段证据未出现的数值 ['482.84'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：affiliation 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：alliance 含同字段证据未出现的数值 ['9'] | 误报（已修正） | evidence 引文：affiliation=C9聯盟、AEARU; APRU、AACSB; EQUIS、CDIO; alliance=It is also a member of the C9 League.; budget=310.7億人民幣（2020年）; campus=校本部 482.84公頃，不含深圳国际研究生院、附属医院; faculty=3882人2020年12月; founded=29 April 1911；variants：31.07; 5.8068; 1; 2；rev=1392580524/95732274 |
| ERROR | `FACT.value_consistency` | zh | faculty 与原文基准数值/单位/年份不一致：产出 ('12', '2020', '3882')，原文 ('12', '2020', '35', '3882', '54') | 误报（已修正） | evidence field_evidence.budget `310.7億人民幣（2020年）` rev=95732274；numeric_format_variants en `31.07`/`5.8068`；12月=December 同值 |
| ERROR | `FACT.value_consistency` | en | budget 与原文基准数值/单位/年份不一致：产出 ('07', '2020', '31', '310')，原文 ('2020', '310') | 误报（已修正） | evidence field_evidence.budget `310.7億人民幣（2020年）` rev=95732274；numeric_format_variants en `31.07`/`5.8068`；12月=December 同值 |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（faculty）：zh=('12', '2020', '3882'); en=('2020', '3882'); ja=('12', '2020', '3882') | 误报（已修正） | evidence field_evidence.budget `310.7億人民幣（2020年）` rev=95732274；numeric_format_variants en `31.07`/`5.8068`；12月=December 同值 |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（budget）：zh=('2020', '310'); en=('07', '2020', '31', '310'); ja=('2020', '310') | 误报（已修正） | evidence field_evidence.budget `310.7億人民幣（2020年）` rev=95732274；numeric_format_variants en `31.07`/`5.8068`；12月=December 同值 |

归因后仍为 ERROR 的项（实错，不改 backend 产物，交 Wikipedia 判定）：
- 无。

待核（旧快照 vs 当前修订冲突 / 来源歧义）与缺口逐条：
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
- 当前修订：en=1392619960，zh=None，ja=缺口；primary=en
- 原始 findings：{'PASS': 27, 'ERROR': 20, '待核': 14, '缺口': 2}；归因后：{'PASS': 39, 'ERROR': 3, '待核': 15, '缺口': 2}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '179', '2581', '4738', '9164', '26009', '35173'] | **实错**（保留 ERROR） | evidence field_evidence.students 仅 `35,173 (fall 2024)`；227 live en infobox undergrad=9,761 / postgrad=26,888；9,164+26,009=35,173 为自行拆分，无字段证据。 rev=1392619960 |
| ERROR | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['国王学院'] | 误报（已修正） | evidence field_evidence.aliases 引文 `King's College; (1754–1784); ...` rev=1392619960；英文原名为合理简称，非错译 |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '2581', '4738', '9164', '26009', '35173'] | **实错**（保留 ERROR） | evidence field_evidence.students 仅 `35,173 (fall 2024)`；227 live en infobox undergrad=9,761 / postgrad=26,888；9,164+26,009=35,173 为自行拆分，无字段证据。 rev=1392619960 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['17', '179', '2581', '4738', '9164', '26009', '35173'] | **实错**（保留 ERROR） | evidence field_evidence.students 仅 `35,173 (fall 2024)`；227 live en infobox undergrad=9,761 / postgrad=26,888；9,164+26,009=35,173 为自行拆分，无字段证据。 rev=1392619960 |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：endowment 含同字段证据未出现的数值 ['179'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：aliases 含同字段证据未出现的数值 ['1754', '1784', '1896'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['1754'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：students 含同字段证据未出现的数值 ['35173'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：faculty 含同字段证据未出现的数值 ['2024', '2581', '4738'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：endowment 含同字段证据未出现的数值 ['179'] | 误报（已修正） | evidence 引文：affiliation=AAU; NAICU; URA; space-grant; aliases=King's College; (1754–1784); Columbia College; (1784–1896); alliance=is a private Ivy League research university in New York City; campus=Large city; endowment=$17.9 billion (2026); faculty=4,738 full-time/ 2,581 part-time (fall 2024)；variants：17900000000; 17900000000; 2；rev=1392619960/None |
| ERROR | `FACT.cross_language_drift` | - | 跨语事实漂移（endowment）：zh=('17', '179', '2026'); en=('17', '2026'); ja=('17', '179', '2026') | 误报（已修正） | evidence field_evidence.endowment `$17.9 billion (2026)` rev=1392619960；variants `17900000000`；179亿=17.9 billion 同值 |
| ERROR | `FACT.unit_drift` | - | 跨语单位/量级不一致（endowment）：zh=['SCALE_100M', 'SCALE_B']; en=['SCALE_B']; ja=['SCALE_B'] | 误报（已修正） | evidence field_evidence.endowment `$17.9 billion (2026)` rev=1392619960；variants `17900000000`；179亿=17.9 billion 同值 |

归因后仍为 ERROR 的项（实错，不改 backend 产物，交 Wikipedia 判定）：
- `FACT.no_unsupported_addition` [zh] 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['9164', '26009']；产出片段：`**哥伦比亚大学（Columbia University in the City of New York）**是位于美国纽约市的一所私立常春藤盟校研究型大学。1754年，大不列颠国王乔治二世（George II of Great Britain）以王室特许状创立该校，初名 *King's College*，校址设在曼哈`
- `FACT.no_unsupported_addition` [en] 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['9164', '26009']；产出片段：`**Columbia University in the City of New York** is a private Ivy League research university in New York City, United States. It was established in 1754 as *King`
- `FACT.no_unsupported_addition` [ja] 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['9164', '26009']；产出片段：`**コロンビア大学（Columbia University in the City of New York）**は、アメリカ合衆国ニューヨーク市にある私立のアイビー・リーグ（Ivy League）研究大学である。1754年、グレートブリテンのジョージ2世（George II of Great Britain）による王室`

待核（旧快照 vs 当前修订冲突 / 来源歧义）与缺口逐条：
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
- 当前修订：en=1383103306，zh=None，ja=112133968；primary=ja
- 原始 findings：{'PASS': 26, 'ERROR': 15, '待核': 6, '缺口': 1}；归因后：{'PASS': 43, 'ERROR': 0, '待核': 7, '缺口': 1}

| 原始判定 | 检查 | locale | 摘要 | 归因 | 依据（可定位原文片段 / 修订号） |
| --- | --- | --- | --- | --- | --- |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['6', '749', '10000'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.key_parenthesis` | zh | 关键括号/括注信息丢失：缺少锚点内容 ['京都帝国大学'] | 误报（已修正） | evidence claims `旧帝国大学7校の一つ` / `one of the seven former imperial universities` rev=112133968/1383103306；大小写与沿革表述差异 |
| ERROR | `FACT.key_parenthesis` | en | 关键括号/括注信息丢失：缺少锚点内容 ['Imperial Universities'] | 误报（已修正） | evidence claims `旧帝国大学7校の一つ` / `one of the seven former imperial universities` rev=112133968/1383103306；大小写与沿革表述差异 |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：产出含原文基准与当前修订字段证据均未出现的数值 ['6', '749', '10000'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：founded 含同字段证据未出现的数值 ['6', '18', '1897'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：campus 含同字段证据未出现的数值 ['3'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：affiliation 含同字段证据未出现的数值 ['6'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | zh | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：founded 含同字段证据未出现的数值 ['18', '1897'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | en | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：founded 含同字段证据未出现的数值 ['6', '18', '1897'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：campus 含同字段证据未出现的数值 ['3'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.no_unsupported_addition` | ja | 无据新增：students 含同字段证据未出现的数值 ['9574', '12852'] | 误报（已修正） | evidence 引文：affiliation=Kansai Big Six, ASAIHL; aliases=or KyotoU 京大 Kyōdai; campus=its three main campuses in Kyoto: Yoshida, Uji and Katsura; faculty=4,062 (teaching staff); founded=June 18, 1897; leader=Nagahiro Minato；variants：7.49；rev=1383103306/None |
| ERROR | `FACT.value_consistency` | zh | students 与原文基准数值/单位/年份不一致：产出 ('12852', '22426', '9574')，原文 ('22426',) | 误报（已修正） | evidence field_evidence.students `22,426` rev=1383103306；undergrad/postgrad 12,852/9,574 为字段内细分，同源 |
| ERROR | `FACT.value_consistency` | en | students 与原文基准数值/单位/年份不一致：产出 ('12852', '22426', '9574')，原文 ('22426',) | 误报（已修正） | evidence field_evidence.students `22,426` rev=1383103306；undergrad/postgrad 12,852/9,574 为字段内细分，同源 |

归因后仍为 ERROR 的项（实错，不改 backend 产物，交 Wikipedia 判定）：
- 无。

待核（旧快照 vs 当前修订冲突 / 来源歧义）与缺口逐条：
- 缺口 `BASELINE.ja_original` [ja] 本地缓存无 ja 导语/Infobox 原文，ja 仅做结构与跨语一致性检查；原文对照待补证据
- 待核 `BASELINE.boundary` [-] [cross-language-fallback/*] en 侧多个数值字段 students/undergraduates/postgraduates/faculty/staff 的 language 均为 zh 或 en 混用；数值本身一致（22,426 等），但语言标注须按实际
- 待核 `BASELINE.boundary` [-] [same-name-boundary/name] 京都大学(Kyoto University) 与东京大学(University of Tokyo) 为不同主体；前身京都帝国大学(1897)
- 待核 `BASELINE.boundary` [-] [campus-boundary/campus] zh campus 列出吉田、宇治、桂三个校区，en 仅 333 acre；校区信息不可丢
- 待核 `WEBSITE.valid` [zh] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `WEBSITE.valid` [en] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `WEBSITE.valid` [ja] infobox 未提供 website 键（基准在 profile 层有官网地址）
- 待核 `FACT.value_consistency` [en] established 为已知旧版残缺/漂移字段，按处置口径呈现，需人工确认；不照搬原文残留


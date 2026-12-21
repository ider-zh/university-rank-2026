# 12 校原文对照基准（人可读说明）

- 基准版本：`school-profile-qa-baseline-v1`；发布版本：`catalog-20260913T072051Z`；来源快照：`20251201`
- 机器可读：`baseline.json`（完整）/ `baseline.jsonl`（每校一行）
- 生成：从本工作树已缓存文件离线生成，`python qa/baseline/build_baseline.py` 可复跑；不联网、不调用模型。
- 说明：边界与旧版丢失项均为本地缓存字段间已存在的差异，不是对真实校情的断言；ja/其他主语言原文以 227 live 已验证 wikitext 为准，旧快照 sitelink 修订号（9/36）与新 live 分列；本地缓存无对应语种原文的实例仍标待核/缺口，不抓取、不调用模型。

## 来源与回查

- `overviews`：`public/overviews/catalog-20260913T072051Z/<QID>.json` — 中英百科导语/正文段落（原文片段）
- `content`：`public/content/catalog-20260913T072051Z/<QID>.json` — 旧版中文/英文简介与来源字段键（6 校有，6 校缺口）
- `catalogProfile`：`public/data/catalog-20260913T072051Z/universities/<QID>.json` — Infobox 原始字段（en/zh，含 language 回退标记）与官网地址
- `wikipediaSnapshot`：`qa/baseline/inputs/wikipedia-snapshot-20261026.json` — Wikidata sitelink 映射与修订号（内部证据，不发布）（sha256=14dea42676fefc7147c8f8f6b8e84c09f0f577969114165d21fcf231aa8814ea，snapshot=20261026）
- `infoboxDoc`：`docs/rankings-and-infobox.md` — 清华 29→1911 等旧版修复记录
- `liveWikitext`：`qa/baseline/inputs/live_wikitext.jsonl` — 227 live 已验证 wikitext 20 份（只读 SSH GET，逐份 sha256 校验与修订号）（sha256=ad2265454d46cbe5268ae70f39855eaf8dc3fabfc4f69358c197bd6e5f6a93b4，snapshot=None）
- `stateWikitext`：`qa/baseline/inputs/state_wikitext.jsonl` — 227 school-profile state 已验证 wikitext 20 份（生成所用修订，权威当前字段证据）（sha256=14e1070ffb4767d98f266041f9b581a782b15b2eebff9185e0bd014bc6ad477d，snapshot=None）

## 逐校基准

### Q13371 — 哈佛大学 / Harvard University

- 状态：`ok-with-gaps`；注：首批三校之一。en 建校字段与 endowment 年份为已知旧版残缺/漂移点。
- sitelink：en=`Harvard University`，zh=`哈佛大学`，ja=`ハーバード大学`（`ok`）；Wikidata 修订号=2560802993（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1389574589(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1389574589
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q13371.json`
- Infobox 原始字段：zh 19 项 / en 19 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q13371.json`
- 锚点词（跨语须保留）：zh=['1636', '哈佛', '剑桥', '新学院']；en=['1636', 'Harvard', 'Cambridge', 'New College']；ja=缺口
- 官网：en=https://harvard.edu, zh=https://harvard.edu

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | October 28, 1636 An appropriation of £400 toward a "school o | 1636年 |
  | `type` | Private research university | 私立、研究型 |
  | `motto` | Veritas (Latin) | Veritas |
  | `formerNames` | New College Harvard College | New College Harvard College |
  | `founder` | Massachusetts General Court | Massachusetts General Court |
  | `president` | Alan Garber | 艾伦·加伯 |
  | `provost` | John F. Manning | John F. Manning |
  | `students` | 21,189 (fall 2024) | 25,266人 |
  | `undergraduates` | 7,038 (fall 2024) | 7,181人 |
  | `postgraduates` | 14,151 (fall 2024) | 14,044人 |
  | `faculty` | ~2,400 faculty members (and >10,400 academic appointments in | 2,100 |
  | `staff` | 11,000（医学） / 2,500（其他） | 11,000（医学） / 2,500（其他） |
  | `location` | Cambridge, Massachusetts | 🇺🇸麻萨诸塞州剑桥市 |
  | `campus` | Midsize city | 市区 / 本部210 acre / 医学区22 acre / 奥尔斯顿359 acre 其它资产4485 acre |
  | `campusSize` | 209 acre | 209 acre |
  | `endowment` | $53.2 billion (2024) | 532亿美元（2021年6月31日） |
  | `affiliations` | AAU · COFHE · NAICU · UArctic · URA · Space-grant | 美国大学协会 / 新英格兰学校联会 |
  | `accreditation` | NECHE | NECHE |
  | `mascot` | John Harvard | John Harvard |
  | `website` | https://harvard.edu | https://harvard.edu |

  旧版丢失 / 残缺实例：

  - [en.established] 源模板把大段引文、来源与日期争论写进建校字段，属残缺/不可发布字段；观察值：`October 28, 1636 An appropriation of £400 ... Tercentary opening of Quincy's sea`；处置：按结构化成立年份 1636 呈现，不搬运模板引文；来源：profiles.en.infobox[established].value
  - [en.staff] 英文字段内混入中文值（语言回退未标注）；观察值：`11,000（医学）
2,500（其他）`；处置：按实际语言标注或回退，不伪装为英文原文；来源：profiles.en.infobox[staff]

  易错边界：

  - [cross-language-drift/students/blocking] en 21,189 (fall 2024) 与 zh 25,266人 数值不同；新三语必须自行统一，不得合并猜测 来源：profiles.*.infobox[students].value
  - [unit-year-drift/endowment/blocking] en $53.2 billion (2024) 与 zh 532亿美元（2021年6月31日）年份/币种口径不同；zh 原文日期“6月31日”本身有误，不据此推算 来源：profiles.*.infobox[endowment].value
  - [key-parenthesis/formerNames/blocking] 导语含 Founded in 1636 as New College 与 John Harvard 命名由来，括注信息不可丢 来源：overviews.paragraphs.en[0]
  - [campus-boundary/campus/review] 主校区 Cambridge/Harvard Yard、Longwood Medical Area(Boston)、Allston 三地，不得写成单一校区 来源：overviews.paragraphs.en[2]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Harvard University`，revision=1389574589，sha256=078f59cee01b792bc16e3193c26972a2600083b2b4f94f3d4731a3cb6fa18c93（已校验=True），路径 `cache/wikipedia/en/48625b429b45e102c62910d84d9cd557d31a25516a5789833b7aa4e0168a2f22.json`
    导语片段：Harvard University is a private Ivy League research university in Cambridge, Massachusetts, United States.
    括注检查：通过
    Infobox 原始字段：33 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|1636|10|28|p=yes}}<ref>An app`；旧缓存 en=`October 28, 1636 An appropriation of £40` / zh=`1636年`
    - type[en] live `type=[[Private university|Private]] [[research universi`；旧缓存 en=`Private research university` / zh=`私立、研究型`
    - motto[en] live `motto={{lang|la|[[Veritas#Mottos|Veritas]]}} ([[Latin]])`；旧缓存 en=`Veritas (Latin)` / zh=`Veritas`
    - founder[en] live `founders=[[Massachusetts General Court]]`；旧缓存 en=`Massachusetts General Court` / zh=`Massachusetts General Court`
    - president[en] live `president=[[Alan Garber]]`；旧缓存 en=`Alan Garber` / zh=`艾伦·加伯`
    - provost[en] live `provost=[[John F. Manning]]<ref>{{Cite web |last1=Haidar |`；旧缓存 en=`John F. Manning` / zh=`John F. Manning`
    - students[en] live `students=21,189 (fall 2024)<ref name=CDS-B>{{cite web |titl`；旧缓存 en=`21,189 (fall 2024)` / zh=`25,266人`
    - undergraduates[en] live `undergrad=7,038 (fall 2024)<ref name=CDS-B/>`；旧缓存 en=`7,038 (fall 2024)` / zh=`7,181人`
    - postgraduates[en] live `postgrad=14,151 (fall 2024)<ref name=CDS-B/>`；旧缓存 en=`14,151 (fall 2024)` / zh=`14,044人`
    - staff[en] live `academic_staff=~2,400 faculty members (and >10,400 academic appoi`；旧缓存 en=`11,000（医学）
2,500（其他）` / zh=`11,000（医学）
2,500（其他）`
    - location[en] live `campus=Midsize city<ref>{{cite web|url=https://nces.ed.go`；旧缓存 en=`Cambridge, Massachusetts` / zh=`🇺🇸麻萨诸塞州剑桥市`
    - campus[en] live `campus=Midsize city<ref>{{cite web|url=https://nces.ed.go`；旧缓存 en=`Midsize city` / zh=`市区
本部210 acre
医学区22 acre
奥尔斯顿359 acre 其它`
    当前修订字段证据数值：['0', '1', '6', '7', '8', '9', '18', '24', '28', '30', '0.7', '200', '400', '405', '586', '6.7', '978', '1100', '1300', '1636', '1637', '1821', '1836', '1860', '1936', '2015', '2024', '2025', '2026', '2400', '7038', '10016', '10400', '14151', '21189']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - established[en] 旧 `October 28, 1636 An appropriation of £400 toward a` / live `{{start date and age|1636|10|28|p=yes}}<ref>An app` @ rev 1389574589
    - students[en] 旧 `21,189 (fall 2024)` / live `21,189 (fall 2024)<ref name=CDS-B>{{cite web |titl` @ rev 1389574589
    - staff[en] 旧 `11,000（医学）
2,500（其他）` / live `~2,400 faculty members (and >10,400 academic appoi` @ rev 1389574589
    - campusSize[en] 旧 `209 acre` / live `Midsize city<ref>{{cite web|url=https://nces.ed.go` @ rev 1389574589
    - endowment[en] 旧 `$53.2 billion (2024)` / live `[[Harvard University endowment|$68.0 billion]] (20` @ rev 1389574589

### Q49088 — 哥伦比亚大学 / Columbia University

- 状态：`ok-with-gaps`；注：首批三校之一。旧版 zh president 仅剩“（临时）”，为必标缺口。
- sitelink：en=`Columbia_University`，zh=`哥伦比亚大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1392194294(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1392619960
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q49088.json`
- Infobox 原始字段：zh 19 项 / en 19 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q49088.json`
- 锚点词（跨语须保留）：zh=['1754', '哥伦比亚', '国王学院', '晨边高地']；en=['1754', 'Columbia', "King's College", 'Morningside Heights']；ja=缺口
- 官网：en=https://columbia.edu, zh=https://columbia.edu

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | May 25, 1754 | May 25, 1754 |
  | `type` | Private research university | 皇家学院 (1754–1776) / 私立大学 (1776年-至今) |
  | `motto` | In lumine Tuo videbimus lumen | In lumine Tuo videbimus lumen |
  | `formerNames` | King's College / (1754–1784) / Columbia College / (1784–1896 | 国王学院(1754–1784) / 哥伦比亚学院(1784–1896) |
  | `founder` | George II of Great Britain | George II of Great Britain |
  | `president` | Claire Shipman (acting) | （临时） |
  | `provost` | Angela Olinto | Angela Olinto |
  | `students` | 36,649 | 35,769（2024年秋季） |
  | `undergraduates` | 9,761 | 9,751 |
  | `postgraduates` | 26,888 | 25,967 |
  | `faculty` | 4,628 | 4,787 |
  | `location` | New York City | 纽约曼哈顿 |
  | `campus` | Large city | 城区 |
  | `campusSize` | 299 acre | 299 acre |
  | `endowment` | $14.8 billion (2024) | $109亿 (2019) |
  | `budget` | $6.6 billion (2024) | $6.6 billion (2024) |
  | `affiliations` | AAU · NAICU · URA · Space-grant | AAU · NAICU · URA · Space-grant |
  | `accreditation` | MSCHE | MSCHE |
  | `mascot` | Roar-ee the Lion | 咆哮的狮子 （Roaree the Lion） |
  | `website` | https://columbia.edu | https://columbia.edu |

  旧版丢失 / 残缺实例：

  - [zh.president] 字段只剩括注，主体姓名缺失，属残缺字段；观察值：`（临时）`；处置：缺值标待核/缺口，不补零、不猜测；来源：profiles.zh.infobox[president].value
  - [en.motto] 英文字段 language 标为 zh（语言回退未标注）；观察值：`In lumine Tuo videbimus lumen`；处置：按实际语言标注或回退；来源：profiles.en.infobox[motto]

  易错边界：

  - [cross-language-drift/students/blocking] en 36,649 与 zh 35,769（2024年秋季）数值不同 来源：profiles.*.infobox[students].value
  - [unit-year-drift/endowment/blocking] en $14.8 billion (2024) 与 zh $109亿 (2019) 年份/币种口径不同 来源：profiles.*.infobox[endowment].value
  - [key-parenthesis/formerNames/blocking]  King's College (1754–1784)、Columbia College (1784–1896) 年份括注不可丢 来源：profiles.en.infobox[formerNames].value
  - [same-name-boundary/name/review] 全称 Columbia University in the City of New York 与通称 Columbia University 不可混为不同主体；所在地为 Manhattan 上城晨边高地 来源：overviews.paragraphs.en[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Columbia University`，revision=1392194294，sha256=01230956ba5cb7bffa014032f1a449fbc0fd28e9d9ea1f0bdd0bd57fa83f02f5（已校验=True），路径 `cache/wikipedia/en/7a8d9b3a91a1f28fb5ea5f64f37868c98b273502ab4467ea271c5369519ddf7d.json`
    导语片段：Columbia University in the City of New York, commonly referred to as Columbia University, is a private Ivy League research university in New York City, United States.
    关键括注：['(JTS)', '(UTS)']
    括注检查：通过
    Infobox 原始字段：34 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{Start date and age|1754|5|25|br=y}}`；旧缓存 en=`May 25, 1754` / zh=`May 25, 1754`
    - type[en] live `type=[[Private university|Private]] [[research universi`；旧缓存 en=`Private research university` / zh=`皇家学院 (1754–1776)
私立大学 (1776年-至今)`
    - motto[en] live `motto={{native name|la|In lumine Tuo videbimus lumen}}`；旧缓存 en=`In lumine Tuo videbimus lumen` / zh=`In lumine Tuo videbimus lumen`
    - founder[en] live `founders=[[George II of Great Britain]]`；旧缓存 en=`George II of Great Britain` / zh=`George II of Great Britain`
    - president[en] live `president=[[Jennifer Mnookin]]`；旧缓存 en=`Claire Shipman (acting)` / zh=`（临时）`
    - provost[en] live `provost=[[Angela Olinto]]`；旧缓存 en=`Angela Olinto` / zh=`Angela Olinto`
    - students[en] live `students=36,649<ref name="columbia1">{{cite web |title=Enro`；旧缓存 en=`36,649` / zh=`35,769（2024年秋季）`
    - undergraduates[en] live `undergrad=9,761<ref name="columbia1"/>`；旧缓存 en=`9,761` / zh=`9,751`
    - postgraduates[en] live `postgrad=26,888<ref name="columbia1"/>`；旧缓存 en=`26,888` / zh=`25,967`
    - faculty[en] live `faculty=4,628<ref>{{cite web |title=Full-time Faculty Dist`；旧缓存 en=`4,628` / zh=`4,787`
    - location[en] live `campus=[[urban area|Large city]]`；旧缓存 en=`New York City` / zh=`纽约曼哈顿`
    - campus[en] live `campus=[[urban area|Large city]]`；旧缓存 en=`Large city` / zh=`城区`
    当前修订字段证据数值：['7', '250', '17.9', '1754', '1784', '1896', '2026', '4628', '9761', '26888', '36649']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - students[en] 旧 `36,649` / live `36,649<ref name="columbia1">{{cite web |title=Enro` @ rev 1392194294
    - faculty[en] 旧 `4,628` / live `4,628<ref>{{cite web |title=Full-time Faculty Dist` @ rev 1392194294
    - endowment[en] 旧 `$14.8 billion (2024)` / live `$17.9 billion (2026)<ref>{{cite web |url=https://w` @ rev 1392194294

### Q34433 — 牛津大学 / University of Oxford

- 状态：`ok-with-gaps`；注：en students 旧值为单位缩写 FTE；zh 导语首括号残缺。
- sitelink：en=`University_of_Oxford`，zh=`牛津大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1389898892(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1389898892
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q34433.json`
- Infobox 原始字段：zh 12 项 / en 12 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q34433.json`
- 锚点词（跨语须保留）：zh=['1096', '牛津', '书院联邦']；en=['1096', 'Oxford', 'collegiate']；ja=缺口
- 官网：en=https://ox.ac.uk/, zh=https://ox.ac.uk/

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | c. 1096 | 1096 |
  | `type` | Collegiate research university / Ancient university | 公立（大学中央）、书院联邦制 |
  | `motto` | Dominus illuminatio mea (Latin) | Dominus Illuminatio Mea |
  | `president` | The Lord Hague of Richmond | 威廉·海格 |
  | `students` | FTE | 21,535 |
  | `undergraduates` | 11,723 | 11,723 |
  | `postgraduates` | 9,327 | 9,327 |
  | `location` | Oxford | 牛津市 |
  | `campus` | University town | University town |
  | `endowment` | £8.708 billion (2024; including colleges) | 87.08亿英镑（包括各成员书院） |
  | `budget` | £3.055 billion (2023/24) | £3.055 billion (2023/24) |
  | `affiliations` | ACU · EUA · Europaeum · IARU · LERU · Russell Group · SES ·  | 国际研究型大学联盟 / 罗素大学集团 / 欧洲大学联盟 / 欧洲大学协会 / G5超级精英大学 /  / 欧洲研究型大学 |
  | `website` | https://ox.ac.uk/ | https://ox.ac.uk/ |

  旧版丢失 / 残缺实例：

  - [en.students] 字段只剩单位缩写，无人数，属残缺字段；观察值：`FTE`；处置：缺值标待核/缺口，不用 zh 21,535 反向填数；来源：profiles.en.infobox[students].value
  - [zh.name] 导语首个括号第一项为空（残缺括号），照搬会产生“（；…）”；观察值：`牛津大学（；非正式：Oxford University，或：Oxford；勋衔简称：Oxon）`；处置：保留有内容的别名括注，清除空括号与残缺项；来源：overviews.paragraphs.zh[0]

  易错边界：

  - [approx-year/established/review] en c. 1096 与 zh 1096；c. 表示约数，不得改写成确数 1096 建校 来源：profiles.*.infobox[established].value
  - [unit-year-drift/endowment/blocking] en £8.708 billion (2024; including colleges) 与 zh 87.08亿英镑（包括各成员书院）；including colleges 为关键括注，币种/统计口径须一致 来源：profiles.*.infobox[endowment].value
  - [key-parenthesis/motto/blocking] en 校训含 (Latin) 括注，zh 无；须按语言保留语种标注 来源：profiles.*.infobox[motto].value
  - [same-name-boundary/location/review] University of Oxford 与牛津市、Oxford Brookes 须区分；所在地 Oxford, England 来源：overviews.paragraphs.en[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`University of Oxford`，revision=1389898892，sha256=a947ad4afc0e6543b7d645100147aff0bc3151c1ac706c91b47ce5135daaf4d7（已校验=True），路径 `cache/wikipedia/en/17fcf821034641cbc1a2c47d930bc3d8bd6af1de291206498c24c7018870918c.json`
    导语片段：The University of Oxford is a collegiate research university in Oxford, England.
    关键括注：['(independent bodies)', '(owned by religious organisations)', '(controlled by the university)']
    括注检查：通过
    Infobox 原始字段：32 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{circa|{{start date and age|df=yes|1096}}}}<ref n`；旧缓存 en=`c. 1096` / zh=`1096`
    - type[en] live `type={{ubl|[[Collegiate university|Collegiate]] [[resea`；旧缓存 en=`Collegiate research university
Ancient u` / zh=`公立（大学中央）、书院联邦制`
    - motto[en] live `motto={{lang|la|[[Dominus illuminatio mea]]}} ([[Latin l`；旧缓存 en=`Dominus illuminatio mea (Latin)` / zh=`Dominus Illuminatio Mea`
    - students[en] live `students=26,800 (2025)<ref name="Oxford student numbers">{{`；旧缓存 en=`FTE` / zh=`21,535`
    - undergraduates[en] live `undergrad=12,460 (2025)<ref name="Oxford student numbers"/>`；旧缓存 en=`11,723` / zh=`11,723`
    - postgraduates[en] live `postgrad=13,755 (2025)<ref name="Oxford student numbers"/>`；旧缓存 en=`9,327` / zh=`9,327`
    - location[en] live `campus_type=[[University town]]`；旧缓存 en=`Oxford` / zh=`牛津市`
    - campus[en] live `campus_type=[[University town]]`；旧缓存 en=`University town` / zh=`University town`
    - endowment[en] live `endowment=£9.278 billion (2025; including colleges){{refn|Co`；旧缓存 en=`£8.708 billion (2024; including colleges` / zh=`87.08亿英镑（包括各成员书院）`
    - budget[en] live `budget=£3.021&nbsp;billion (2024/25)<ref name=OxUni2025/>`；旧缓存 en=`£3.055 billion (2023/24)` / zh=`£3.055 billion (2023/24)`
    - affiliations[en] live `academic_affiliations={{hlist|[[Association of Commonwealth Universities`；旧缓存 en=`ACU · EUA · Europaeum · IARU · LERU · Ru` / zh=`国际研究型大学联盟
罗素大学集团
欧洲大学联盟
欧洲大学协会
G5超级精英大学
`
    - website[en] live `website=University of Oxford`；旧缓存 en=`https://ox.ac.uk/` / zh=`https://ox.ac.uk/`
    当前修订字段证据数值：['6', '17', '25', '585', '2024', '2025', '2026', '12460', '13755', '26800', '3.021', '9.278']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - established[en] 旧 `c. 1096` / live `{{circa|{{start date and age|df=yes|1096}}}}<ref n` @ rev 1389898892
    - undergraduates[en] 旧 `11,723` / live `12,460 (2025)<ref name="Oxford student numbers"/>` @ rev 1389898892
    - postgraduates[en] 旧 `9,327` / live `13,755 (2025)<ref name="Oxford student numbers"/>` @ rev 1389898892
    - endowment[en] 旧 `£8.708 billion (2024; including colleges)` / live `£9.278 billion (2025; including colleges){{refn|Co` @ rev 1389898892
    - budget[en] 旧 `£3.055 billion (2023/24)` / live `£3.021&nbsp;billion (2024/25)<ref name=OxUni2025/>` @ rev 1389898892

### Q16952 — 北京大学 / Peking University

- 状态：`ok-with-gaps`；注：首批三校之一。中英 faculty 漂移、zh 坐标方向错误、历法括注为关键点。
- sitelink：en=`Peking University`，zh=`北京大学`，ja=`北京大学`（`ok`）；Wikidata 修订号=2547941186（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1388081922(sha_ok=True), zh=rev95732263(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1388081922, zh=rev96154123
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q16952.json`
- Infobox 原始字段：zh 12 项 / en 12 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q16952.json`
- 锚点词（跨语须保留）：zh=['1898', '北京大学', '京师大学堂', '海淀']；en=['1898', 'Peking University', 'Haidian', 'Beijing']；ja=['1898', '北京大学']
- 官网：en=https://pku.edu.cn, zh=https://pku.edu.cn

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | 1898 | July 3, 1898 / （光绪二十四年五月十五日） |
  | `type` | Public | 中央部属高校、研究型大学 |
  | `formerNames` | Imperial University of Peking | Imperial University of Peking |
  | `president` | Gong Qihuang | 龚旗煌 |
  | `students` | 49,821 | 49,821 |
  | `undergraduates` | 16,746 | 16,746 |
  | `postgraduates` | 17,120 | 17,120 |
  | `doctoral` | 15,955 | 15,955 |
  | `faculty` | 13,061 | 12,683（2021年） |
  | `location` | Haidian, Beijing | 中国北京市海淀区颐和园路5号 / 39.98972°N, 116.30528°W |
  | `campus` | 274 ha | 市区 |
  | `affiliations` | C9, IARU, AALAU, AEARU, APRU, BESETOHA, BHUA | 中华人民共和国教育部 |
  | `website` | https://pku.edu.cn | https://pku.edu.cn |

  旧版丢失 / 残缺实例：

  - [zh.location] 坐标方向文本把北京写成 W（西经），与事实方向不符；观察值：`中国北京市海淀区颐和园路5号
39.98972°N, 116.30528°W`；处置：不把方向错误的原始坐标混入 infobox，标待核；来源：profiles.zh.infobox[location].value
  - [en.established] 英文只给年份，中文含 July 3, 1898（光绪二十四年五月十五日）历法括注；观察值：`1898`；处置：关键括注按语言保留，不强行统一为单一格式；来源：profiles.*.infobox[established].value

  易错边界：

  - [cross-language-drift/faculty/blocking] en 13,061 与 zh 12,683（2021年）数值与统计年份均不同 来源：profiles.*.infobox[faculty].value
  - [key-parenthesis/established/blocking] zh 含“（光绪二十四年五月十五日）”历法括注；导语含“初名京师大学堂” 来源：profiles.zh.infobox[established].value + overviews.paragraphs.zh[0]
  - [campus-boundary/campus/review] 主校区在海淀区燕园街道；1937 年曾与清华、南开迁昆明组西南联大，属历史事件非现校区 来源：overviews.paragraphs.zh[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Peking University`，revision=1388081922，sha256=c3c4adf194f86d474a9295a9647b9fb0fbfe278db20363fd4a80690f5631ce22（已校验=True），路径 `cache/wikipedia/en/286d3583f48cb1f80d5cd023350b128fc277e248b27142182c7ad34d20c07a53.json`
    导语片段：Peking University (PKU) is a public university in Haidian, Beijing, China.
    关键括注：['(PKU)', '(established in 1895)']
    括注检查：通过
    Infobox 原始字段：40 项（全文见 baseline.json liveSources）
  - [zh] title=`北京大学`，revision=95732263，sha256=c8c9f810d7f7ca891cde022e37cba7ab8189c4fdcaef1cb7a78351c83b2b8223（已校验=True），路径 `cache/wikipedia/zh/8f96a5ea2207d19e1561253149fd1e76a76f86bb232a9fda441d1a713824ab3b.json`
    导语片段：北京大学，简称北大，是位于中华人民共和国北京市海淀区燕园街道的公立大学。
    关键括注：['（燕园）']
    括注检查：通过
    Infobox 原始字段：25 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|11 June 1898}}`；旧缓存 en=`1898` / zh=`July 3, 1898
（光绪二十四年五月十五日）`
    - established[zh] live `Established={{Start date and age|1898|7|3}}<br />（[[光绪]]二十四年五月`；旧缓存 en=`1898` / zh=`July 3, 1898
（光绪二十四年五月十五日）`
    - type[en] live `type=[[Public university|Public]]`；旧缓存 en=`Public` / zh=`中央部属高校、研究型大学`
    - type[zh] live `Type=[[中央部属高校]]、[[研究型大學]]`；旧缓存 en=`Public` / zh=`中央部属高校、研究型大学`
    - formerNames[en] live `s=北京大学`；旧缓存 en=`Imperial University of Peking` / zh=`Imperial University of Peking`
    - president[en] live `president=[[Gong Qihuang]]`；旧缓存 en=`Gong Qihuang` / zh=`龚旗煌`
    - president[zh] live `president=[[高松 (无机化学家)|高松]]`；旧缓存 en=`Gong Qihuang` / zh=`龚旗煌`
    - students[en] live `students=49,821<ref name=pdf/>`；旧缓存 en=`49,821` / zh=`49,821`
    - students[zh] live `Student=50481（2025年）<ref name="data" />`；旧缓存 en=`49,821` / zh=`49,821`
    - undergraduates[en] live `undergrad=16,746<ref name=pdf/>`；旧缓存 en=`16,746` / zh=`16,746`
    - undergraduates[zh] live `Undergraduate=16921（2025年）<ref name="data" />`；旧缓存 en=`16,746` / zh=`16,746`
    - postgraduates[en] live `postgrad=17,120<ref name=pdf/>`；旧缓存 en=`17,120` / zh=`17,120`
    当前修订字段证据数值：['1', '5', '6', '15', '24', '2021', '2025', '2199', '12683', '13061', '15955', '16592', '16746', '16921', '16968', '17120', '49821', '50481']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - established[zh] 旧 `July 3, 1898
（光绪二十四年五月十五日）` / live `{{Start date and age|1898|7|3}}<br />（[[光绪]]二十四年五月` @ rev 95732263
    - students[zh] 旧 `49,821` / live `50481（2025年）<ref name="data" />` @ rev 95732263
    - undergraduates[zh] 旧 `16,746` / live `16921（2025年）<ref name="data" />` @ rev 95732263
    - postgraduates[zh] 旧 `17,120` / live `16968（2025年）<ref name="data" />` @ rev 95732263
    - doctoral[zh] 旧 `15,955` / live `16592（2025年）<ref name="data"/>` @ rev 95732263
    - location[zh] 旧 `中国北京市海淀区颐和园路5号
39.98972°N, 116.30528°W` / live `中国[[北京市]][[海淀区]][[燕园街道]]颐和园路5号<br />{{coord|39|59|` @ rev 95732263
    - campus[en] 旧 `274 ha` / live `{{convert|274|ha|abbr=on}}<ref>{{cite web |url = h` @ rev 1388081922

### Q16955 — 清华大学 / Tsinghua University

- 状态：`ok-with-gaps`；注：首批三校之一。en established 旧值 29→1911 为明示修复记录，必须保留在基准。
- sitelink：en=`Tsinghua University`，zh=`清华大学`，ja=`清華大学`（`ok`）；Wikidata 修订号=2553609295（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1391918420(sha_ok=True), zh=rev95732274(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1392580524, zh=rev95732274
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q16955.json`
- Infobox 原始字段：zh 19 项 / en 19 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q16955.json`
- 锚点词（跨语须保留）：zh=['1911', '清华', '自强不息', '海淀']；en=['1911', 'Tsinghua', 'Haidian', 'Beijing']；ja=['1911', '清華大学']
- 官网：en=https://www.tsinghua.edu.cn, zh=https://www.tsinghua.edu.cn

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | 1911 | 清宣统三年三月初一 / March 30, 1911 |
  | `type` | Public | 大学 |
  | `motto` | 自强不息、厚德载物 | 自强不息 厚德载物 |
  | `formerNames` | 清华学堂、清华学校、国立清华大学 | 清华学堂、清华学校、国立清华大学 |
  | `president` | Li Luming | 李路明 |
  | `provost` | 彭刚 | 彭刚 |
  | `students` | 62,496 | 62496人 |
  | `undergraduates` | 16,272 | 16272人 |
  | `postgraduates` | 22,605 | 22605人 |
  | `doctoral` | 23,619 | 23619人 |
  | `faculty` | 3882人 2020年12月 / 诺贝尔奖得主1名 / 图灵奖得主1名 / 菲尔兹奖得主2名  / 中科院院士54名 / | 3882人 2020年12月 / 诺贝尔奖得主1名 / 图灵奖得主1名 / 菲尔兹奖得主2名  / 中科院院士54名 / |
  | `staff` | 17,270 | 10021人 （2024年底） |
  | `location` | Haidian, Beijing | 中国北京市海淀区清华园 |
  | `campus` | Urban | 北京、深圳 |
  | `campusSize` | 482.84 hectare | 482.84公顷 （校本部 482.84公顷，不含深圳国际研究生院、附属医院） |
  | `endowment` | ~¥6 billion (2023) | 73亿人民币 |
  | `budget` | 310.7亿人民币 （2020年） | 310.7亿人民币 （2020年） |
  | `affiliations` | C9, AUA, AEARU, APRU, BHUA, CDIO | C9联盟、AEARU / APRU、AACSB / EQUIS、 |
  | `mascot` | 小老虎“清小华” | 小老虎“清小华” |
  | `website` | https://www.tsinghua.edu.cn | https://www.tsinghua.edu.cn |

  旧版丢失 / 残缺实例：

  - [en.established] 清华英文建校字段的源模板错误值 29（旧版已发现）；观察值：`29`；处置：回退到结构化成立年份 1911，不写 29、不猜测；来源：docs/rankings-and-infobox.md（数据处理段）
  - [en.faculty] 教职工字段混入获奖人数列表，语言与口径混杂；观察值：`3882人 2020年12月
诺贝尔奖得主1名
图灵奖得主1名
菲尔兹奖得主2名 
中科院院士54名 ...`；处置：只保留可按统计口径呈现的规模，获奖人数不并入人数；来源：profiles.en.infobox[faculty].value

  易错边界：

  - [unit-year-drift/endowment/blocking] en ~¥6 billion (2023) 与 zh 73亿人民币 数值/年份口径不同，不得推算涨幅 来源：profiles.*.infobox[endowment].value
  - [same-name-boundary/name/blocking] Tsinghua Holdings/清华控股 等关联机构不得当作清华大学；旧版曾发现关联机构混入 来源：docs/rankings-and-infobox.md（数据处理段）
  - [campus-boundary/campus/review] zh campus 为“北京、深圳”；zh campusSize 明确不含深圳国际研究生院与附属医院，不得跨校区合并面积 来源：profiles.zh.infobox[campus/campusSize].value
  - [key-parenthesis/motto/review] en 自强不息、厚德载物 与 zh 自强不息 厚德载物 仅标点不同，不得改字 来源：profiles.*.infobox[motto].value

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Tsinghua University`，revision=1391918420，sha256=28de0e48cf805500293dad518c99db85fcc37c8adcbf85d24b47561f0210f4dc（已校验=True），路径 `cache/wikipedia/en/20ed31580dbead8f787397152477b74ae6fe15f9f97f3020c63bcd4588b397e6.json`
    导语片段：Tsinghua University (清华大学; THU) is a public research university in Haidian, Beijing, China.
    关键括注：['(清华大学; THU)']
    括注检查：通过
    Infobox 原始字段：40 项（全文见 baseline.json liveSources）
  - [zh] title=`清华大学`，revision=95732274，sha256=20959939a7f1829b3d15a5ba5b4634317acc5d151813bf9e1fb4db2b77f025d1（已校验=True），路径 `cache/wikipedia/zh/798f3a15564bfeb121387ac9a6ba6186a4781ff8973897dafc65bda168966b16.json`
    导语片段：清华大学，简称清华，是一所位于北京市海淀区的公立綜合研究型大學。
    括注检查：通过
    Infobox 原始字段：37 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|df=y|29 April 1911}}`；旧缓存 en=`1911` / zh=`清宣统三年三月初一
March 30, 1911`
    - type[en] live `type=[[Public university|Public]]`；旧缓存 en=`Public` / zh=`大学`
    - motto[en] live `motto={{lang|zh-hans|自强不息、厚德载物}}<ref>{{Cite web|url=http`；旧缓存 en=`自强不息、厚德载物` / zh=`自强不息 厚德载物`
    - formerNames[en] live `s=清华大学`；旧缓存 en=`清华学堂、清华学校、国立清华大学` / zh=`清华学堂、清华学校、国立清华大学`
    - president[en] live `president=Li Luming`；旧缓存 en=`Li Luming` / zh=`李路明`
    - provost[en] live `t=清華大學`；旧缓存 en=`彭刚` / zh=`彭刚`
    - students[en] live `students=62,496<ref name="tsinghua.edu.cn"/>`；旧缓存 en=`62,496` / zh=`62496人`
    - students[zh] live `学生=62496人<ref name="統計資料">{{#invoke:Cite|web|url=http`；旧缓存 en=`62,496` / zh=`62496人`
    - undergraduates[en] live `undergrad=16,272<ref name="tsinghua.edu.cn"/>`；旧缓存 en=`16,272` / zh=`16272人`
    - postgraduates[en] live `postgrad=22,605<ref name="tsinghua.edu.cn"/>`；旧缓存 en=`22,605` / zh=`22605人`
    - doctoral[en] live `doctoral=23,619<ref name="tsinghua.edu.cn"/>`；旧缓存 en=`23,619` / zh=`23619人`
    - faculty[en] live `t=清華大學`；旧缓存 en=`3882人 2020年12月
诺贝尔奖得主1名
图灵奖得主1名
菲尔兹奖得主2名` / zh=`3882人 2020年12月
诺贝尔奖得主1名
图灵奖得主1名
菲尔兹奖得主2名`
    当前修订字段证据数值：['1', '2', '3', '4', '5', '6', '7', '11', '12', '35', '54', '73', '200', '1911', '1914', '1937', '1947', '1953', '2002', '2020', '2025', '3882', '16272', '16526', '17270', '17382', '21752', '22605', '23619', '24854', '310.7', '62496', '100084', '482.84', '580.68']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - staff[en] 旧 `17,270` / live `17,270<ref name="tsinghua.edu.cn">{{Cite web|url=h` @ rev 1391918420
    - endowment[en] 旧 `~¥6 billion (2023)` / live `~¥6 billion {{small|(2023)}}` @ rev 1391918420
    - endowment[zh] 旧 `73亿人民币` / live `73億人民幣<ref>{{#invoke:Cite|web |language = zh-cn |u` @ rev 95732274

### Q11942 — 苏黎世联邦理工学院 / ETH Zurich

- 状态：`ok-with-gaps`；注：非英语主语言补测样本；1854/1855 年份冲突是显式待核点。
- sitelink：en=`ETH_Zurich`，zh=`苏黎世联邦理工学院`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1392201159(sha_ok=True), de=rev272252891(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1392201159, de=rev272252891
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q11942.json`
- Infobox 原始字段：zh 16 项 / en 16 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q11942.json`
- 锚点词（跨语须保留）：zh=['1855', '苏黎世', '联邦理工']；en=['1854', 'Zurich', 'Federal polytechnic']；ja=缺口
- 官网：en=https://www.ethz.ch/, zh=https://www.ethz.ch/

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | February 7, 1854 | 1855年 |
  | `type` | Public | 公立 |
  | `formerNames` | Federal polytechnic school (Eidgenössische polytechnische Sc | Federal polytechnic school (Eidgenössische polytechnische Sc |
  | `president` | Joël Mesot | Joël Mesot |
  | `provost` | Sarah Springman | Sarah Springman |
  | `students` | 24,534 (headcount 2021) | 24,534 (headcount 2021) |
  | `undergraduates` | 10,642 | 10,642 |
  | `postgraduates` | 8,299 | 8,299 |
  | `doctoral` | 4,460 | 4,460 |
  | `faculty` | 6,612 (including doctoral students, excluding 527 professors | 531 |
  | `staff` | 3,106 (full-time equivalents 2021) | 3,106 (full-time equivalents 2021) |
  | `location` | Zurich, Switzerland | 🇨🇭苏黎世 |
  | `campus` | Urban | 市区 |
  | `endowment` | 15亿瑞士法郎 | 15亿瑞士法郎 |
  | `budget` | CHF 1.896 billion (2021) | CHF 1.896 billion (2021) |
  | `affiliations` | CESAER, ENHANCE Alliance, EUA, IARU, IDEA League, LERU | CESAER, ENHANCE Alliance, EUA, IARU, IDEA League, LERU |
  | `website` | https://www.ethz.ch/ | https://www.ethz.ch/ |

  旧版丢失 / 残缺实例：

  - [zh.established] 与 en 1854/February 7, 1854 年份冲突；观察值：`1855年`；处置：冲突年份各自保留并标待核，不合并为单一确数；来源：profiles.*.infobox[established].value + overviews.paragraphs.*[0]
  - [en.endowment] 英文 infobox 的 endowment 字段语言为 zh（回退未标注）；观察值：`15亿瑞士法郎`；处置：按实际语言标注或回退；来源：profiles.en.infobox[endowment]

  易错边界：

  - [year-drift/established/blocking] 导语 zh 创立于1855年 vs en Founded in 1854；infobox en February 7, 1854 vs zh 1855年。跨语年份漂移，必须标待核 来源：overviews.paragraphs.*[0] + profiles.*.infobox[established].value
  - [cross-language-drift/faculty/blocking] en 6,612 (including doctoral students, excluding 527 professors...) 与 zh 531 口径完全不同，不得互推 来源：profiles.*.infobox[faculty].value
  - [same-name-boundary/name/review] ETH Zürich 与洛桑联邦理工学院(EPFL)同属瑞士两所联邦理工，不得混为主体 来源：overviews.paragraphs.zh[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`ETH Zurich`，revision=1392201159，sha256=3aacfb5e63644689820d507019a91ec6eda4a24b764c0b8d570ae5f96e28d90a（已校验=True），路径 `cache/wikipedia/en/5cf2152c53a6d48391d19d3f69b3f88f714cbd4ca989301251a31e519a736ce1.json`
    导语片段：ETH Zurich (Eidgenössische Technische Hochschule Zürich; Swiss Federal Institute of Technology Zurich) is a public university in Zurich, Switzerland.
    关键括注：['(Eidgenössische Technische Hochschule Zürich; Swiss Federal Institute of Technology Zurich)', '(STEM)', '(EPFL)', '(IARU)', '(LERU)']
    括注检查：通过
    Infobox 原始字段：40 项（全文见 baseline.json liveSources）
  - [de] title=`ETH Zürich`，revision=272252891，sha256=0b372f30eb1d30150200d2cb1632548698b82f370cd6dc5026d95d08d044ce20（已校验=True），路径 `cache/wikipedia/de/7872d477f7ec543e1ca9ec6050a79ca9e016af7ef48b51a1a03cb1be3ffab810.json`
    导语片段：Die Eidgenössische Technische Hochschule Zürich, kurz ETH Zürich (École polytechnique fédérale de Zurich, EPFZ, Politecnico federale di Zurigo, PF di Zurigo, , SPFT), ist eine Hochschule mit technisch-naturwissenschaftlichem Fokus in Zürich.
    关键括注：['(École polytechnique fédérale de Zurich, EPFZ, Politecnico federale di Zurigo, PF di Zurigo, , SPFT)', '(EPFL)']
    括注检查：通过
    Infobox 原始字段：14 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{Start date and age|1854|2|7}}`；旧缓存 en=`February 7, 1854` / zh=`1855年`
    - established[de] live `Gründungsdatum=1855`；旧缓存 en=`February 7, 1854` / zh=`1855年`
    - type[en] live `type=[[Public university|Public]]`；旧缓存 en=`Public` / zh=`公立`
    - president[en] live `president=[[Joël Mesot]]`；旧缓存 en=`Joël Mesot` / zh=`Joël Mesot`
    - students[en] live `students=26,942 (headcount 2025)<ref name="GB25 Stud">[http`；旧缓存 en=`24,534 (headcount 2021)` / zh=`24,534 (headcount 2021)`
    - students[de] live `Studentenzahl=26'942<ref name="Studierende">{{Internetquelle |ur`；旧缓存 en=`24,534 (headcount 2021)` / zh=`24,534 (headcount 2021)`
    - undergraduates[en] live `undergrad=11,520`；旧缓存 en=`10,642` / zh=`10,642`
    - postgraduates[en] live `postgrad=10,144`；旧缓存 en=`8,299` / zh=`8,299`
    - doctoral[en] live `doctoral=4,266`；旧缓存 en=`4,460` / zh=`4,460`
    - staff[en] live `academic_staff=6,634 (including doctoral students, excluding 516 `；旧缓存 en=`3,106 (full-time equivalents 2021)` / zh=`3,106 (full-time equivalents 2021)`
    - location[en] live `campus=Urban`；旧缓存 en=`Zurich, Switzerland` / zh=`🇨🇭苏黎世`
    - location[de] live `Ort=[[Zürich]]`；旧缓存 en=`Zurich, Switzerland` / zh=`🇨🇭苏黎世`
    当前修订字段证据数值：['1', '2', '8', '03', '07', '10', '12', '13', '22', '26', '30', '32', '44', '47', '57', '90', '051', '101', '250', '260', '394', '516', '557', '600', '618', '666', '942', '1012', '1855', '1911', '2012', '2025', '3431', '4266', '6634', '10144', '11520', '2.051', '26942']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - students[en] 旧 `24,534 (headcount 2021)` / live `26,942 (headcount 2025)<ref name="GB25 Stud">[http` @ rev 1392201159
    - undergraduates[en] 旧 `10,642` / live `11,520` @ rev 1392201159
    - postgraduates[en] 旧 `8,299` / live `10,144` @ rev 1392201159
    - doctoral[en] 旧 `4,460` / live `4,266` @ rev 1392201159
    - staff[en] 旧 `3,106 (full-time equivalents 2021)` / live `6,634 (including doctoral students, excluding 516 ` @ rev 1392201159
    - budget[en] 旧 `CHF 1.896 billion (2021)` / live `[[Swiss franc|CHF]] 2.051 billion (2025)` @ rev 1392201159

### Q738236 — 新加坡国立大学 / National University of Singapore

- 状态：`ok-with-gaps`；注：1905 前身与 1980 合并须分述；en established 字段被截断。
- sitelink：en=`National_University_of_Singapore`，zh=`新加坡国立大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1388888868(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1388888868
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q738236.json`
- Infobox 原始字段：zh 14 项 / en 14 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q738236.json`
- 锚点词（跨语须保留）：zh=['1905', '新加坡国立大学', '医学学校']；en=['1905', 'Singapore', 'King Edward VII College of Medicine']；ja=缺口
- 官网：en=https://nus.edu.sg, zh=https://nus.edu.sg

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | July 3, 1905 (as King Edward VII College of Medicine) / Augu | 1905年 |
  | `type` | Public research university | 国立大学 |
  | `formerNames` | Straits Settlements and Federated Malay States Government Me | Straits Settlements and Federated Malay States Government Me |
  | `president` | Tan Eng Chye | 陈永财 |
  | `provost` | Aaron Thean | Aaron Thean |
  | `students` | 35,908 (2018) | 35,908 (2018) |
  | `undergraduates` | 27,604 | 27,975 |
  | `postgraduates` | 8,304 | 9,997 |
  | `faculty` | 2,555 (2018) | 5,550 |
  | `staff` | 2,668 | 2,668 |
  | `location` | Queenstown, Singapore | Queenstown, Singapore |
  | `campus` | Urban, 150 ha | 郊区 |
  | `endowment` | S$6.33 billion (2024)  / (US$4.9 billion) | S$31.20亿 |
  | `affiliations` | ACU, IARU, APRU, Universitas 21, GEM4, AUN, ASAIHL, APSIA, U | 国际研究型大学联盟 环太平洋大学联盟 Universitas 21 全球产学未来人才培养策略联盟 GEM4 AUN AS |
  | `website` | https://nus.edu.sg | https://nus.edu.sg |

  旧版丢失 / 残缺实例：

  - [en.established] 多段沿革写进单一字段且被截断，属残缺字段；观察值：`July 3, 1905 (as King Edward VII College of Medicine)
A...`；处置：保留 1905 前身与关键括注，截断残段标缺口；来源：profiles.en.infobox[established].value
  - [en.lead] 英文导语写 1980 正式成立，与中文 1905 前身、infobox 1905 口径不同；观察值：`officially established in 1980 through the government-directed merger`；处置：按各自口径呈现（前身 1905 / 1980 合并），不得合并为单一年份；来源：overviews.paragraphs.en[0]

  易错边界：

  - [year-drift/established/blocking] zh 前身成立于1905年 vs en officially established in 1980；概念不同，跨语漂移 来源：overviews.paragraphs.*[0]
  - [cross-language-drift/postgraduates/blocking] en 8,304 与 zh 9,997 数值不同；undergraduates en 27,604 与 zh 27,975 也不同 来源：profiles.*.infobox[postgraduates/undergraduates].value
  - [unit-year-drift/endowment/blocking] en S$6.33 billion (2024) (US$4.9 billion) 与 zh S$31.20亿；含双币种括注，不得只取其一或推算 来源：profiles.*.infobox[endowment].value

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`National University of Singapore`，revision=1388888868，sha256=d1b17689662631ffdc9a5f233cb2a31dd05db5881966117c7011e930da7eb110（已校验=True），路径 `cache/wikipedia/en/3e654c7322774d53533f39424b1db1aa5a5ed9a67520fccb713ca1f480379756.json`
    导语片段：The National University of Singapore (NUS) is a national public research university in Singapore.
    关键括注：['(NUS)']
    括注检查：通过
    Infobox 原始字段：24 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|df=y|1905|7|3}} (as King Edwa`；旧缓存 en=`July 3, 1905 (as King Edward VII College` / zh=`1905年`
    - type[en] live `type=[[Public university|Public]] [[research university`；旧缓存 en=`Public research university` / zh=`国立大学`
    - president[en] live `president=[[Tan Eng Chye]]`；旧缓存 en=`Tan Eng Chye` / zh=`陈永财`
    - provost[en] live `provost=[[Aaron Thean]]`；旧缓存 en=`Aaron Thean` / zh=`Aaron Thean`
    - students[en] live `students=35,908 (2018)<ref name="nus2018"/>`；旧缓存 en=`35,908 (2018)` / zh=`35,908 (2018)`
    - undergraduates[en] live `undergrad=27,604`；旧缓存 en=`27,604` / zh=`27,975`
    - postgraduates[en] live `postgrad=8,304`；旧缓存 en=`8,304` / zh=`9,997`
    - staff[en] live `academic_staff=2,555 (2018)<ref name="nus2018">{{cite web |title=`；旧缓存 en=`2,668` / zh=`2,668`
    - location[en] live `campus=Urban, {{convert|150|ha|abbr=on}}`；旧缓存 en=`Queenstown, Singapore` / zh=`Queenstown, Singapore`
    - campus[en] live `campus=Urban, {{convert|150|ha|abbr=on}}`；旧缓存 en=`Urban, 150 ha` / zh=`郊区`
    - endowment[en] live `endowment=[[SGD|S$]]6.33 billion (2024)<ref>{{cite web |url=`；旧缓存 en=`S$6.33 billion (2024) 
(US$4.9 billion)` / zh=`S$31.20亿`
    - affiliations[en] live `academic_affiliations=[[Association of Commonwealth Universities|ACU]], `；旧缓存 en=`ACU, IARU, APRU, Universitas 21, GEM4, A` / zh=`国际研究型大学联盟 环太平洋大学联盟 Universitas 21 全球产学未来`
    当前修订字段证据数值：['4', '5', '7', '4.9', '1905', '1921', '1949', '1956', '1962', '1980', '2018', '2024', '2555', '6.33', '8304', '27604', '35908']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - staff[en] 旧 `2,668` / live `2,555 (2018)<ref name="nus2018">{{cite web |title=` @ rev 1388888868
    - affiliations[en] 旧 `ACU, IARU, APRU, Universitas 21, GEM4, AUN, ASAIHL` / live `[[Association of Commonwealth Universities|ACU]], ` @ rev 1388888868

### Q336264 — 京都大学 / Kyoto University

- 状态：`ok-with-gaps`；注：日文校名在 zh/en 导语中均出现；ja 原文缓存缺失，标待核/缺口。
- sitelink：en=`Kyoto_University`，zh=`京都大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1383103306(sha_ok=True), ja=rev112133968(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1383103306, ja=rev112133968
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q336264.json`
- Infobox 原始字段：zh 13 项 / en 13 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q336264.json`
- 锚点词（跨语须保留）：zh=['1897', '京都大学', '京都帝国大学']；en=['1897', 'Kyoto', 'Imperial Universities']；ja=['1897', '京都大学']
- 官网：en=https://www.kyoto-u.ac.jp/ja, zh=https://www.kyoto-u.ac.jp/ja

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | 1897年 | 1897年 |
  | `type` | Public (national) | 国立大学法人、综合大学、研究型大学 |
  | `motto` | 自由の学风 | 自由の学风 |
  | `formerNames` | 京都帝国大学 | 京都帝国大学 |
  | `president` | Nagahiro Minato | 凑长博 |
  | `students` | 22,426 | 22,426 |
  | `undergraduates` | 12,852 | 12,852 |
  | `postgraduates` | 9,574 | 9,574 |
  | `faculty` | 4,062 (teaching staff) | 4,062 (teaching staff) |
  | `staff` | 3,658 (total staff) | 3,658 (total staff) |
  | `location` | Kyoto | Kyoto |
  | `campus` | Urban, / 333 acre | 吉田（京都府京都市左京区） 宇治（京都府宇治市） 桂（京都府京都市西京区） |
  | `affiliations` | Kansai Big Six, ASAIHL | Kansai Big Six, ASAIHL |
  | `website` | https://www.kyoto-u.ac.jp/ja | https://www.kyoto-u.ac.jp/ja |

  旧版丢失 / 残缺实例：

  - [en.established] 英文 infobox 的 established 字段语言为 zh（回退未标注）；观察值：`1897年`；处置：按实际语言标注或回退为 1897；来源：profiles.en.infobox[established]

  易错边界：

  - [cross-language-fallback/*/review] en 侧多个数值字段 students/undergraduates/postgraduates/faculty/staff 的 language 均为 zh 或 en 混用；数值本身一致（22,426 等），但语言标注须按实际 来源：profiles.en.infobox[*]
  - [same-name-boundary/name/blocking] 京都大学(Kyoto University) 与东京大学(University of Tokyo) 为不同主体；前身京都帝国大学(1897) 来源：overviews.paragraphs.zh[0]
  - [campus-boundary/campus/review] zh campus 列出吉田、宇治、桂三个校区，en 仅 333 acre；校区信息不可丢 来源：profiles.zh.infobox[campus].value

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Kyoto University`，revision=1383103306，sha256=c67f70fc5d0f35d644653cd55e95f90ab0f5a2920eabd87a5416bfd4f6966c47（已校验=True），路径 `cache/wikipedia/en/ba30908300da3247679ddd5bc1a6e2bb84218bc435c9084e1ed1d2391f4225ed.json`
    导语片段：Kyoto University, or KyotoU, is a national research university in Kyoto, Japan.
    括注检查：通过
    Infobox 原始字段：25 项（全文见 baseline.json liveSources）
  - [ja] title=`京都大学`，revision=112133968，sha256=f4415c786891ac231feb3988adefe7b272c58b19d20bfce3ddced9e047dbf71c（已校验=True），路径 `cache/wikipedia/ja/6a650971d9493106df3053cc595f82333987ab51dc7a381a1cfe03122ca00fd7.json`
    导语片段：京都大学（きょうとだいがく、Kyoto University）は、京都府京都市左京区吉田本町に本部を置く日本の国立大学。
    关键括注：['（きょうとだいがく、Kyoto University）', '（きょうだい）']
    括注检查：通过
    Infobox 原始字段：18 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|June 18, 1897|df=y}}`；旧缓存 en=`1897年` / zh=`1897年`
    - established[ja] live `大学設置年=[[1897年]]`；旧缓存 en=`1897年` / zh=`1897年`
    - type[en] live `type=[[National university|Public (national)]]`；旧缓存 en=`Public (national)` / zh=`国立大学法人、综合大学、研究型大学`
    - type[ja] live `学校種別=国立`；旧缓存 en=`Public (national)` / zh=`国立大学法人、综合大学、研究型大学`
    - motto[en] live `motto={{lang|ja|自由の学風}}`；旧缓存 en=`自由の学风` / zh=`自由の学风`
    - president[en] live `president=[[Nagahiro Minato]]<ref>{{cite web |url=https://ww`；旧缓存 en=`Nagahiro Minato` / zh=`凑长博`
    - students[en] live `students=22,426<ref name="Facts"/>`；旧缓存 en=`22,426` / zh=`22,426`
    - undergraduates[en] live `undergrad=12,852<ref name="Facts"/>`；旧缓存 en=`12,852` / zh=`12,852`
    - postgraduates[en] live `postgrad=9,574<ref name="Facts"/>`；旧缓存 en=`9,574` / zh=`9,574`
    - faculty[en] live `faculty=4,062 (teaching staff)<ref name="Facts">{{cite web`；旧缓存 en=`4,062 (teaching staff)` / zh=`4,062 (teaching staff)`
    - staff[en] live `administrative_staff=3,658 (total staff)<ref name="Facts"/>`；旧缓存 en=`3,658 (total staff)` / zh=`3,658 (total staff)`
    - location[en] live `campus=[[Urban area|Urban]],<br />{{convert|333|acre|ha|a`；旧缓存 en=`Kyoto` / zh=`Kyoto`
    当前修订字段证据数值：['1', '5', '7', '34', '35', '36', '46', '48', '51', '135', '270', '3658', '4062', '9574', '12852', '22426']

### Q15570 — 香港中文大学 / The Chinese University of Hong Kong

- 状态：`ok-with-gaps`；注：英文导语明显短于中文，属于原文缺口，须标缺口而非编造。
- sitelink：en=`Chinese_University_of_Hong_Kong`，zh=`香港中文大學`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1388255066(sha_ok=True), zh=rev95866038(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1388255066, zh=rev95866038
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q15570.json`
- Infobox 原始字段：zh 14 项 / en 14 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q15570.json`
- 锚点词（跨语须保留）：zh=['1963', '香港中文大学', '书院制']；en=['1963', 'Chinese University of Hong Kong', 'Sha Tin']；ja=缺口
- 官网：en=https://cuhk.edu.hk, zh=https://cuhk.edu.hk

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | October 17, 1963 | October 17, 1963 英属香港 |
  | `type` | Public | 大学 |
  | `motto` | 博文约礼 | 博文约礼 |
  | `president` | 卢煜明教授 | 卢煜明教授 |
  | `provost` | Poon Wai-yin, Isabella | Poon Wai-yin, Isabella |
  | `students` | 21,110 (2023) | 21,110 (2023) |
  | `undergraduates` | 17,780 (2023) | 17,780 (2023) |
  | `postgraduates` | 4,241 (2023) | 4,241 (2023) |
  | `faculty` | 1,729 (2023) | 1,729 (2023) |
  | `location` | Shatin, New Territories, Hong Kong | Shatin, New Territories, Hong Kong |
  | `campus` | Rural / 137.3 ha | Rural / 137.3 ha |
  | `campusSize` | 138 ha | 138 ha |
  | `affiliations` | ACU · ACUCA · ASAIHL · BHUA · GHMUA · Heads of Universities  | ACU · ACUCA · ASAIHL · BHUA · GHMUA · Heads of Universities  |
  | `mascot` | Chinese phoenix | 凤凰 |
  | `website` | https://cuhk.edu.hk | https://cuhk.edu.hk |

  旧版丢失 / 残缺实例：

  - [en.lead] 英文导语仅 105 字符，中文导语 211 字符；英文缺 1963 设立与书院制等关键事实；观察值：`The Chinese University of Hong Kong (CUHK) is a public university in Sha Tin, Ne`；处置：以可核实字段补齐，不从记忆补写；缺口明确记录；来源：overviews.paragraphs.en[0]
  - [zh.established] 历史政体括注“英属香港”须作为必要历史背景保留，不可删改；观察值：`October 17, 1963 英属香港`；处置：按发生年份与必要历史背景呈现；来源：profiles.zh.infobox[established].value

  易错边界：

  - [key-parenthesis/established/blocking] zh 建校字段含历史括注“英属香港”；导语含《香港中文大学条例》（第1109章）与三所书院合并 来源：profiles.zh.infobox[established].value + overviews.paragraphs.zh[0]
  - [same-name-boundary/name/blocking] 香港中文大学(CUHK) 与香港大学(HKU) 为不同主体 来源：overviews.paragraphs.zh[0]
  - [unit-drift/campusSize/review] en campus 含 137.3 ha、campusSize 138 ha，两个近似面积并存，须按字段口径呈现 来源：profiles.en.infobox[campus/campusSize].value

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Chinese University of Hong Kong`，revision=1388255066，sha256=4f20fce81e6af0bed2c7bc4fb483ede019062a8ac4e568207fb3bc67796962a1（已校验=True），路径 `cache/wikipedia/en/2aafca37893a91682cec4cef5b6896af127bf3c08c060a9c5e79cbab76ad6b5d.json`
    导语片段：The Chinese University of Hong Kong (CUHK) is a public research university in Sha Tin, New Territories, Hong Kong.
    关键括注：['(CUHK)', '(HKU)', '(HKUST)']
    括注检查：通过
    Infobox 原始字段：40 项（全文见 baseline.json liveSources）
  - [zh] title=`香港中文大學`，revision=95866038，sha256=f93ae85823fc4fe87030c032f4b6b0450ca633d34bfffe0a6d41486721d44210（已校验=True），路径 `cache/wikipedia/zh/242f4cf20c8c8629e344547dd0caef42a837a1d07c96664dbee9b2f1f428ef20.json`
    导语片段：香港中文大學（The Chinese University of Hong Kong，縮寫：CUHK），簡稱「中文大學」、「中大」、「CU」，是一所香港採用書院制的公立研究型綜合大學。
    关键括注：['（The Chinese University of Hong Kong，縮寫：CUHK）', '（第1109章）', '（1949年）', '（1951年）', '（1956年）', '（深圳）', '（High Potential Individual, HPI）', '（據稱在亞洲僅次於日本東京大學與京都大學）', '（前1%）', '（包括夏季奧林匹克運動會）', '（中大）']
    括注检查：通过
    Infobox 原始字段：36 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{Start date and age|df=yes|1963|10|17}}`；旧缓存 en=`October 17, 1963` / zh=`October 17, 1963 英属香港`
    - established[zh] live `t=香港中文大學`；旧缓存 en=`October 17, 1963` / zh=`October 17, 1963 英属香港`
    - type[en] live `type=[[Public university|Public]] [[research university`；旧缓存 en=`Public` / zh=`大学`
    - type[zh] live `t=香港中文大學`；旧缓存 en=`Public` / zh=`大学`
    - motto[en] live `motto=博文約禮`；旧缓存 en=`博文约礼` / zh=`博文约礼`
    - motto[zh] live `校訓=博文約禮<ref name=mission>{{cite web |title=About CUHK`；旧缓存 en=`博文约礼` / zh=`博文约礼`
    - president[en] live `t=香港中文大學`；旧缓存 en=`卢煜明教授` / zh=`卢煜明教授`
    - president[zh] live `t=香港中文大學`；旧缓存 en=`卢煜明教授` / zh=`卢煜明教授`
    - provost[en] live `provost=Poon Wai-yin, Isabella<ref>{{cite web |title=Gover`；旧缓存 en=`Poon Wai-yin, Isabella` / zh=`Poon Wai-yin, Isabella`
    - provost[zh] live `t=香港中文大學`；旧缓存 en=`Poon Wai-yin, Isabella` / zh=`Poon Wai-yin, Isabella`
    - students[en] live `students=21,110 (2023)<ref name=FactsAndFigures>{{cite web|`；旧缓存 en=`21,110 (2023)` / zh=`21,110 (2023)`
    - students[zh] live `生=21,323（2023－2024年度）<ref name=profile/>`；旧缓存 en=`21,110 (2023)` / zh=`21,110 (2023)`
    当前修订字段证据数值：['1', '2', '4', '6', '7', '180', '250', '300', '304', '364', '367', '642', '1677', '1729', '1967', '2023', '2024', '4004', '4241', '17319', '17780', '21110', '21323']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - students[zh] 旧 `21,110 (2023)` / live `21,323（2023－2024年度）<ref name=profile/>` @ rev 95866038

### Q221653 — 乌得勒支大学 / Utrecht University

- 状态：`ok-with-gaps`；注：staff 跨语漂移；president 语言回退未标注。
- sitelink：en=`Utrecht_University`，zh=`乌特勒支大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1391972671(sha_ok=True), nl=rev72062415(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1391972671, nl=rev72062415
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q221653.json`
- Infobox 原始字段：zh 12 项 / en 12 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q221653.json`
- 锚点词（跨语须保留）：zh=['1636', '乌特勒支', '荷兰']；en=['1636', 'Utrecht', 'Netherlands']；ja=缺口
- 官网：en=https://uu.nl, zh=https://uu.nl

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | March 26, 1636 | 1636 |
  | `type` | Public, research | 公立大学 |
  | `motto` | Sol Iustitiae Illustra Nos (Latin) | Sol Iustitiae Illustra Nos （正义之阳，光照我心） |
  | `president` | Hans Stoof | Hans Stoof |
  | `students` | 39,008 | 39,008 |
  | `faculty` | 4,499 | 4,499 |
  | `staff` | 8,929 | 8,614 |
  | `location` | Utrecht, Utrecht Province | 乌特勒支 |
  | `campus` | Urban | Urban |
  | `endowment` | € 714 million (2024) | € 714 million (2024) |
  | `budget` | € 2.9 billion (2024) / * University: € 1.258 billion (2024)  | € 2.9 billion (2024) / * University: € 1.258 billion (2024)  |
  | `affiliations` | 欧洲研究型大学联盟 世界大学联盟 科英布拉集团 欧洲大学协会 国际大学协会 乌德勒支网络 | 欧洲研究型大学联盟 世界大学联盟 科英布拉集团 欧洲大学协会 国际大学协会 乌德勒支网络 |
  | `website` | https://uu.nl | https://uu.nl |

  旧版丢失 / 残缺实例：

  - [en.president] 英文字段 language 标为 zh（回退未标注）；观察值：`Hans Stoof`；处置：按实际语言标注或回退；来源：profiles.en.infobox[president]

  易错边界：

  - [approx-year/established/review] en March 26, 1636 与 zh 1636；完整日期含月日括注信息，年份一致 来源：profiles.*.infobox[established].value
  - [cross-language-drift/staff/blocking] en 8,929 与 zh 8,614 数值不同；导语 en 亦写 8,929 faculty members and staff 来源：profiles.*.infobox[staff].value + overviews.paragraphs.en[0]
  - [same-name-boundary/name/review] Utrecht University 与 Utrecht University of Applied Sciences 不同；旧称 Rijksuniversiteit Utrecht 来源：overviews.paragraphs.en[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Utrecht University`，revision=1391972671，sha256=f43aea050d059536fef4ea0d7a745d4d1d5ffe54a123d4073f8440ea53424e0e（已校验=True），路径 `cache/wikipedia/en/6b5b0eea3ba7da85660ba9c588676e9c305c9fa0736a2b6f91f297757b6a8d22.json`
    导语片段：Utrecht University (UU; Universiteit Utrecht, formerly Rijksuniversiteit Utrecht) is a public research university in Utrecht, Netherlands.
    关键括注：['(UU; Universiteit Utrecht, formerly Rijksuniversiteit Utrecht)', '(income from work commissioned by third parties is 368 million euros)', '(Rector Magnificus)', '(President)', '(interim Vice President)', '(Student Assessor)', '(CG)', '(LERU)', '(EUA)']
    括注检查：通过
    Infobox 原始字段：24 项（全文见 baseline.json liveSources）
  - [nl] title=`Universiteit Utrecht`，revision=72062415，sha256=ab6deac2666a1f35723eb5d93f74fac159e62793a9c5f7d149d26b53c04ba53d（已校验=True），路径 `cache/wikipedia/nl/4e1f38d625fd19f138883be3d529a9d835691d5e7305744b055a90b5b35c1406.json`
    导语片段：De Universiteit Utrecht (UU) is een Nederlandse universiteit in de stad Utrecht (tot 20 oktober 1992 bekend als de Rijksuniversiteit te Utrecht (RUU)).
    关键括注：['(UU)', '(RUU)', '(en een jaarlijkse instroom van 7.000 nieuwe studenten)']
    括注检查：通过
    Infobox 原始字段：15 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|1636|03|26|df=yes|p=yes}}`；旧缓存 en=`March 26, 1636` / zh=`1636`
    - type[en] live `type=[[Public university|Public]], [[research universit`；旧缓存 en=`Public, research` / zh=`公立大学`
    - type[nl] live `type=Vrij onderwijs`；旧缓存 en=`Public, research` / zh=`公立大学`
    - motto[en] live `motto=''Sol Iustitiae Illustra Nos'' ([[Latin]])`；旧缓存 en=`Sol Iustitiae Illustra Nos (Latin)` / zh=`Sol Iustitiae Illustra Nos （正义之阳，光照我心）`
    - motto[nl] live `motto=''Sol Iustitiae Illustra Nos'' (Zonne der gerechti`；旧缓存 en=`Sol Iustitiae Illustra Nos (Latin)` / zh=`Sol Iustitiae Illustra Nos （正义之阳，光照我心）`
    - president[en] live `president=Hans Brug<ref>{{cite web |last=Spit |first=Eline |`；旧缓存 en=`Hans Stoof` / zh=`Hans Stoof`
    - students[en] live `students=38,493`；旧缓存 en=`39,008` / zh=`39,008`
    - students[nl] live `studenten=39.000+ (2023)<ref name="Cijfers en feiten">{{Cite`；旧缓存 en=`39,008` / zh=`39,008`
    - staff[en] live `academic_staff=4,474`；旧缓存 en=`8,929` / zh=`8,614`
    - staff[nl] live `staf=8.500+ (excl. Geneeskunde) (2021)<ref name="Cijfer`；旧缓存 en=`8,929` / zh=`8,614`
    - location[en] live `campus=Urban`；旧缓存 en=`Utrecht, Utrecht Province` / zh=`乌特勒支`
    - campus[en] live `campus=Urban`；旧缓存 en=`Urban` / zh=`Urban`
    当前修订字段证据数值：['3', '170', '731', '1634', '1636', '2021', '2023', '2025', '4372', '4474', '8846', '38493', '8.500', '39.000']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - students[en] 旧 `39,008` / live `38,493` @ rev 1391972671
    - staff[en] 旧 `8,929` / live `4,474` @ rev 1391972671
    - endowment[en] 旧 `€ 714 million (2024)` / live `€ 731 million (2025)<ref name=":1" />` @ rev 1391972671
    - budget[en] 旧 `€ 2.9 billion (2024)
* University: € 1.258 billion` / live `€ 3 billion (2025)` @ rev 1391972671

### Q152838 — 哥廷根大学 / University of Göttingen

- 状态：`ok-with-gaps`；注：students/faculty 双漂移、president 主体冲突，均为待核。
- sitelink：en=`University_of_Göttingen`，zh=`哥廷根大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1387765306(sha_ok=True), de=rev272801992(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1387765306, de=rev272801992
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q152838.json`
- Infobox 原始字段：zh 12 项 / en 12 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q152838.json`
- 锚点词（跨语须保留）：zh=['1734', '哥廷根', '下萨克森']；en=['1734', 'Göttingen', 'Lower Saxony']；ja=缺口
- 官网：en=https://www.uni-goettingen.de/en/1.html, zh=https://www.uni-goettingen.de/en/1.html

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | 1734 | 1734 |
  | `type` | Public | Stiftung öffentlichen Rechts |
  | `motto` | In publica commoda (Latin) | 拉丁语：In publica commoda |
  | `president` | Axel Schölmerich | Metin Tolan |
  | `students` | 30,200 (2020–2021) | 30,820（2019-20） |
  | `doctoral` | 713 (2021) | 713 (2021) |
  | `faculty` | 4,551 (2021) | 523（2019） |
  | `staff` | 8,825 (2021) | 13,062（2019） |
  | `location` | Göttingen, Lower Saxony | 哥廷根 |
  | `campus` | University town | University town |
  | `budget` | €1.438 billion | €12.9亿（2018） |
  | `affiliations` | German Excellence Universities, U15, EUA, U4 Network, Guild  | 德国精英大学计划 / 科英布拉集团 / EUA / U4 Network |
  | `website` | https://www.uni-goettingen.de/en/1.html | https://www.uni-goettingen.de/en/1.html |

  旧版丢失 / 残缺实例：

  - [zh.president] 与 en Axel Schölmerich 不一致，为不同时点/来源主体，不得合并；观察值：`Metin Tolan`；处置：冲突各自保留并标待核；来源：profiles.*.infobox[president].value

  易错边界：

  - [cross-language-drift/students/blocking] en 30,200 (2020–2021) 与 zh 30,820（2019-20）数值与统计年份均不同 来源：profiles.*.infobox[students].value
  - [cross-language-drift/faculty/blocking] en 4,551 (2021) 与 zh 523（2019）数值差距极大且年份不同，不得互推 来源：profiles.*.infobox[faculty].value
  - [key-parenthesis/motto/blocking] en In publica commoda (Latin) 与 zh 拉丁语：In publica commoda，语种标注不可丢 来源：profiles.*.infobox[motto].value
  - [same-name-boundary/name/review] 全称 Georg August University of Göttingen / 格奥尔格·奥古斯特·哥廷根大学，与海德堡、佛莱堡、图宾根为不同大学城大学 来源：overviews.paragraphs.en[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`University of Göttingen`，revision=1387765306，sha256=bc3112b7bfca4ba3e1a0608b685335b95edcb6192c8f75df000fc454e7dad919（已校验=True），路径 `cache/wikipedia/en/dcfe66d88203c4d06afd4f681e06adf7ea4c8ccb883ff5e1bc44cbda046dc1d6.json`
    导语片段：The University of Göttingen, officially the Georg August University of Göttingen (Georg-August-Universität Göttingen, commonly referred to as Georgia Augusta), is a public research university in the German city of Göttingen, Lower Saxony.
    关键括注：['(Georg-August-Universität Göttingen, commonly referred to as Georgia Augusta)']
    括注检查：通过
    Infobox 原始字段：28 项（全文见 baseline.json liveSources）
  - [de] title=`Georg-August-Universität Göttingen`，revision=272801992，sha256=2c0f82b7d5058df5d8d1c3a31c5760851c6b979adaad842a332a4754a9d26396（已校验=True），路径 `cache/wikipedia/de/2cc2c58b468b8feec38ea9468c62481dae37f6318eb023151d26f3bf468b33f7.json`
    导语片段：Die Georg-August-Universität (Georgia Augusta) in Göttingen wurde 1732/1734 vom britischen König und hannoverschen Kurfürsten Georg II.
    关键括注：['(Georgia Augusta)', '(Stand 2024)']
    括注检查：通过
    Infobox 原始字段：16 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|7 December 1737}}`；旧缓存 en=`1734` / zh=`1734`
    - established[de] live `Gründungsdatum=1734 <small>(Lehrbetrieb)</small><br />1737 <small`；旧缓存 en=`1734` / zh=`1734`
    - type[en] live `type=[[Public university|Public]]`；旧缓存 en=`Public` / zh=`Stiftung öffentlichen Rechts`
    - motto[en] live `motto={{lang|la|In publica commoda}} ([[Latin]])<ref>{{c`；旧缓存 en=`In publica commoda (Latin)` / zh=`拉丁语：In publica commoda`
    - motto[de] live `Motto=In publica commoda<br /><small>''(Zum Wohle aller)`；旧缓存 en=`In publica commoda (Latin)` / zh=`拉丁语：In publica commoda`
    - president[en] live `president=Axel Schölmerich`；旧缓存 en=`Axel Schölmerich` / zh=`Metin Tolan`
    - students[en] live `students=30,200 (2020–2021)<ref name="uni-goettingen.de">{{`；旧缓存 en=`30,200 (2020–2021)` / zh=`30,820（2019-20）`
    - students[de] live `Studentenzahl=27.958 <small>(WS 2024/25)</small><ref name="Studi`；旧缓存 en=`30,200 (2020–2021)` / zh=`30,820（2019-20）`
    - doctoral[en] live `doctoral=713 (2021)`；旧缓存 en=`713 (2021)` / zh=`713 (2021)`
    - staff[en] live `academic_staff=4,551 (2021)<ref name=staff>{{cite web |url=https:`；旧缓存 en=`8,825 (2021)` / zh=`13,062（2019）`
    - location[en] live `campus=[[University town]]`；旧缓存 en=`Göttingen, Lower Saxony` / zh=`哥廷根`
    - location[de] live `Ort=[[Göttingen]]`；旧缓存 en=`Göttingen, Lower Saxony` / zh=`哥廷根`
    当前修订字段证据数值：['1', '4', '7', '11', '25', '515', '713', '1734', '1737', '2020', '2021', '2022', '2023', '2024', '4551', '8825', '1.438', '1.470', '3.941', '30200', '13.058', '27.958']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - staff[en] 旧 `8,825 (2021)` / live `4,551 (2021)<ref name=staff>{{cite web |url=https:` @ rev 1387765306
    - budget[en] 旧 `€1.438 billion` / live `€1.438 billion<ref>{{cite web |url=https://www.uni` @ rev 1387765306
    - affiliations[en] 旧 `German Excellence Universities, U15, EUA, U4 Netwo` / live `[[German Excellence Universities]], [[U15 (German ` @ rev 1387765306

### Q632558 — 哈尔滨工业大学 / Harbin Institute of Technology

- 状态：`ok-with-gaps`；注：zh 建校残段与坐标方向错误为明示缺口；三校区边界不可丢。
- sitelink：en=`Harbin_Institute_of_Technology`，zh=`哈尔滨工业大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口（旧快照，与下方 live 分列）
- live 已验证 wikitext：en=rev1391459772(sha_ok=True), zh=rev94538241(sha_ok=True)
- state 缓存（生成所用修订）：en=rev1391459772, zh=rev94538241
- 导语原文：zh 5 段 / en 5 段 / ja `待核/缺口`；来源 `public/overviews/catalog-20260913T072051Z/Q632558.json`
- Infobox 原始字段：zh 10 项 / en 10 项 / ja `待核/缺口`；来源 `public/data/catalog-20260913T072051Z/universities/Q632558.json`
- 锚点词（跨语须保留）：zh=['1920', '哈尔滨工业大学', '规格严格']；en=['1920', 'Harbin', 'Heilongjiang']；ja=缺口
- 官网：en=http://www.hit.edu.cn/, zh=http://www.hit.edu.cn/

  可核实关键字段（值直接取自缓存原文）：

  | key | en | zh |
  | --- | --- | --- |
  | `established` | 1920 | 9年10月17日 （1920年10月17日） |
  | `type` | Public | 中央部属高校 综合性大学 研究型大学 |
  | `motto` | 规格严格，功夫到家 | 规格严格，功夫到家 |
  | `president` | Han Jiecai | 韩杰才 |
  | `undergraduates` | 25,002 | 25,002 |
  | `postgraduates` | 12,710 | 12,710 |
  | `faculty` | 2,957 | 2,957 |
  | `location` | Harbin, Heilongjiang /  / Weihai, Shandong /  / Shenzhen, Gu | 本部：黑龙江省哈尔滨市南岗区西大直街92号 45.74574°N, 126.62654°W 威海校区：山东省威海市环翠区 |
  | `campus` | 1060.823 acres | 1060.823 acres |
  | `affiliations` | C9 League Excellence League APRU Sino-Spanish University All | 中华人民共和国工业和信息化部 |
  | `website` | http://www.hit.edu.cn/ | http://www.hit.edu.cn/ |

  旧版丢失 / 残缺实例：

  - [zh.established] zh 建校值前段“9年10月17日”疑为民国纪年被截断，括注内 1920年10月17日 才是可核实年份；观察值：`9年10月17日 （1920年10月17日）`；处置：保留括注内 1920 年，截断残段标缺口，不补零；来源：profiles.zh.infobox[established].value
  - [zh.location] 坐标方向写成 W（西经），与哈尔滨实际方向不符；观察值：`45.74574°N, 126.62654°W`；处置：不把方向错误的原始坐标混入 infobox，标待核；来源：profiles.zh.infobox[location].value

  易错边界：

  - [key-parenthesis/established/blocking] zh 建校含（1920年10月17日）括注；en 仅 1920。括注内年份为准，残段不可照搬 来源：profiles.*.infobox[established].value
  - [campus-boundary/location/blocking] 哈尔滨、威海、深圳三校区“一校三城区”，不得写成单校区；隶属工信部 来源：overviews.paragraphs.zh[0] + profiles.en.infobox[location].value
  - [same-name-boundary/name/review] 哈尔滨工业大学(HIT) 与哈尔滨工程大学(HEU) 为不同主体 来源：overviews.paragraphs.zh[0]

  live 原文片段与字段对照（227 live，sha256 已校验）：

  - [en] title=`Harbin Institute of Technology`，revision=1391459772，sha256=ea47d1957c883a7e302018e865f255d35589d7acbe1369ca2c13bae1324816ad（已校验=True），路径 `cache/wikipedia/en/302220dceea4db2596f60a747d39fd6f1ac04de86c9d9a94cb7a0d3725f472eb.json`
    导语片段：The Harbin Institute of Technology (HIT) is a public science and engineering university in Nan'gang, Harbin, Heilongjiang, China.
    关键括注：['(HIT)', '(as Harbin Institute of Technology, Shenzhen)', '(as Harbin Institute of Technology, Weihai)']
    括注检查：通过
    Infobox 原始字段：24 项（全文见 baseline.json liveSources）
  - [zh] title=`哈尔滨工业大学`，revision=94538241，sha256=5558a06afcfeb9e790c3740efc695b44eae40e62fc87e7c4630ee529019582f3（已校验=True），路径 `cache/wikipedia/zh/3037eb28758299986a05b00da4218f5de3aaa2c4a89719942e3b872c92c73614.json`
    导语片段：哈尔滨工业大学，简称哈工大，创建于1920年，隶属中华人民共和国工业和信息化部。
    括注检查：通过
    Infobox 原始字段：17 项（全文见 baseline.json liveSources）
    字段对照（live vs 旧缓存）：
    - established[en] live `established={{start date and age|df=y|7 June 1920}}`；旧缓存 en=`1920` / zh=`9年10月17日 （1920年10月17日）`
    - established[zh] live `Established={{ROC-1912}}9年10月17日<br>（1920年10月17日）`；旧缓存 en=`1920` / zh=`9年10月17日 （1920年10月17日）`
    - type[en] live `type=[[Public university|Public]]`；旧缓存 en=`Public` / zh=`中央部属高校 综合性大学 研究型大学`
    - type[zh] live `Type=[[中央部属高校]]<br>[[综合性大学]]<br>[[研究型大学]]`；旧缓存 en=`Public` / zh=`中央部属高校 综合性大学 研究型大学`
    - motto[en] live `motto=规格严格，功夫到家`；旧缓存 en=`规格严格，功夫到家` / zh=`规格严格，功夫到家`
    - motto[zh] live `Motto=规格严格，功夫到家`；旧缓存 en=`规格严格，功夫到家` / zh=`规格严格，功夫到家`
    - president[en] live `president=Han Jiecai`；旧缓存 en=`Han Jiecai` / zh=`韩杰才`
    - president[zh] live `President=[[韩杰才]]`；旧缓存 en=`Han Jiecai` / zh=`韩杰才`
    - undergraduates[en] live `undergrad=25,002`；旧缓存 en=`25,002` / zh=`25,002`
    - undergraduates[zh] live `Undergraduate=25002`；旧缓存 en=`25,002` / zh=`25,002`
    - postgraduates[en] live `postgrad=12,710`；旧缓存 en=`12,710` / zh=`12,710`
    - postgraduates[zh] live `Postgraduate=12710`；旧缓存 en=`12,710` / zh=`12,710`
    当前修订字段证据数值：['2', '7', '9', '10', '17', '92', '1920', '2957', '12710', '25002', '4.375']
    旧快照 vs 当前修订冲突（待核，不自动放行）：
    - location[zh] 旧 `本部：黑龙江省哈尔滨市南岗区西大直街92号 45.74574°N, 126.62654°W 威海校区` / live `{{PRC}}<br>'''本部：'''[[黑龙江省]][[哈尔滨市]][[南岗区]]西大直街92号` @ rev 94538241


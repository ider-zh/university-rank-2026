# 12 校原文对照基准（人可读说明）

- 基准版本：`school-profile-qa-baseline-v1`；发布版本：`catalog-20260913T072051Z`；来源快照：`20251201`
- 机器可读：`baseline.json`（完整）/ `baseline.jsonl`（每校一行）
- 生成：从本工作树已缓存文件离线生成，`python qa/baseline/build_baseline.py` 可复跑；不联网、不调用模型。
- 说明：边界与旧版丢失项均为本地缓存字段间已存在的差异，不是对真实校情的断言；ja 导语与 Infobox 原文本地缓存缺失，按硬边界标待核/缺口，不抓取、不调用模型。

## 来源与回查

- `overviews`：`public/overviews/catalog-20260913T072051Z/<QID>.json` — 中英百科导语/正文段落（原文片段）
- `content`：`public/content/catalog-20260913T072051Z/<QID>.json` — 旧版中文/英文简介与来源字段键（6 校有，6 校缺口）
- `catalogProfile`：`public/data/catalog-20260913T072051Z/universities/<QID>.json` — Infobox 原始字段（en/zh，含 language 回退标记）与官网地址
- `wikipediaSnapshot`：`qa/baseline/inputs/wikipedia-snapshot-20261026.json` — Wikidata sitelink 映射与修订号（内部证据，不发布）（sha256=14dea42676fefc7147c8f8f6b8e84c09f0f577969114165d21fcf231aa8814ea，snapshot=20261026）
- `infoboxDoc`：`docs/rankings-and-infobox.md` — 清华 29→1911 等旧版修复记录

## 逐校基准

### Q13371 — 哈佛大学 / Harvard University

- 状态：`ok-with-gaps`；注：首批三校之一。en 建校字段与 endowment 年份为已知旧版残缺/漂移点。
- sitelink：en=`Harvard University`，zh=`哈佛大学`，ja=`ハーバード大学`（`ok`）；Wikidata 修订号=2560802993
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

### Q49088 — 哥伦比亚大学 / Columbia University

- 状态：`ok-with-gaps`；注：首批三校之一。旧版 zh president 仅剩“（临时）”，为必标缺口。
- sitelink：en=`Columbia_University`，zh=`哥伦比亚大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q34433 — 牛津大学 / University of Oxford

- 状态：`ok-with-gaps`；注：en students 旧值为单位缩写 FTE；zh 导语首括号残缺。
- sitelink：en=`University_of_Oxford`，zh=`牛津大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q16952 — 北京大学 / Peking University

- 状态：`ok-with-gaps`；注：首批三校之一。中英 faculty 漂移、zh 坐标方向错误、历法括注为关键点。
- sitelink：en=`Peking University`，zh=`北京大学`，ja=`北京大学`（`ok`）；Wikidata 修订号=2547941186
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

### Q16955 — 清华大学 / Tsinghua University

- 状态：`ok-with-gaps`；注：首批三校之一。en established 旧值 29→1911 为明示修复记录，必须保留在基准。
- sitelink：en=`Tsinghua University`，zh=`清华大学`，ja=`清華大学`（`ok`）；Wikidata 修订号=2553609295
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

### Q11942 — 苏黎世联邦理工学院 / ETH Zurich

- 状态：`ok-with-gaps`；注：非英语主语言补测样本；1854/1855 年份冲突是显式待核点。
- sitelink：en=`ETH_Zurich`，zh=`苏黎世联邦理工学院`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q738236 — 新加坡国立大学 / National University of Singapore

- 状态：`ok-with-gaps`；注：1905 前身与 1980 合并须分述；en established 字段被截断。
- sitelink：en=`National_University_of_Singapore`，zh=`新加坡国立大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q336264 — 京都大学 / Kyoto University

- 状态：`ok-with-gaps`；注：日文校名在 zh/en 导语中均出现；ja 原文缓存缺失，标待核/缺口。
- sitelink：en=`Kyoto_University`，zh=`京都大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q15570 — 香港中文大学 / The Chinese University of Hong Kong

- 状态：`ok-with-gaps`；注：英文导语明显短于中文，属于原文缺口，须标缺口而非编造。
- sitelink：en=`Chinese_University_of_Hong_Kong`，zh=`香港中文大學`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q221653 — 乌得勒支大学 / Utrecht University

- 状态：`ok-with-gaps`；注：staff 跨语漂移；president 语言回退未标注。
- sitelink：en=`Utrecht_University`，zh=`乌特勒支大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q152838 — 哥廷根大学 / University of Göttingen

- 状态：`ok-with-gaps`；注：students/faculty 双漂移、president 主体冲突，均为待核。
- sitelink：en=`University_of_Göttingen`，zh=`哥廷根大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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

### Q632558 — 哈尔滨工业大学 / Harbin Institute of Technology

- 状态：`ok-with-gaps`；注：zh 建校残段与坐标方向错误为明示缺口；三校区边界不可丢。
- sitelink：en=`Harbin_Institute_of_Technology`，zh=`哈尔滨工业大学`，ja=`None`（`待核/缺口`）；Wikidata 修订号=缺口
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


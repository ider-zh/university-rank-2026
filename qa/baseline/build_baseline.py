#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the 12-school original-text comparison baseline from local cached files only.

Hard boundaries: no network, no model calls, no re-fetching Wikipedia. Every value
written into the baseline is read from a committed cache file in this worktree
(or from the copied internal snapshot under qa/baseline/inputs/). Curated fields
(boundaries / oldVersionLost / requiredTokens) describe discrepancies that are
already present in those cached fields; they are NOT claims about reality.

Usage (from the worktree root):
    python qa/baseline/build_baseline.py
This regenerates baseline.json, baseline.jsonl and BASELINE_NOTES.md in place.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from urllib.parse import unquote

RELEASE = "catalog-20260913T072051Z"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
QIDS = [
    "Q13371", "Q49088", "Q34433", "Q16952", "Q16955", "Q11942",
    "Q738236", "Q336264", "Q15570", "Q221653", "Q152838", "Q632558",
]
SNAPSHOT_REL = "qa/baseline/inputs/wikipedia-snapshot-20261026.json"
LIVE_REL = "qa/baseline/inputs/live_wikitext.jsonl"
STATE_REL = "qa/baseline/inputs/state_wikitext.jsonl"

# Curated annotations. Each entry is derived from the cached fields of that QID.
# "source" values point to the exact cache field that carries the snippet.
CURATED = {
    "Q13371": {
        "requiredTokens": {
            "zh": ["1636", "哈佛", "剑桥"],
            "en": ["1636", "Harvard", "Cambridge"],
            "ja": [],
        },
        "forbiddenNames": ["Tsinghua Holdings", "清华大学", "Tsinghua University"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "established",
                "observed": "October 28, 1636 An appropriation of £400 ... Tercentary opening of Quincy's sealed package ...",
                "issue": "源模板把大段引文、来源与日期争论写进建校字段，属残缺/不可发布字段",
                "resolution": "按结构化成立年份 1636 呈现，不搬运模板引文",
                "source": "profiles.en.infobox[established].value",
            },
            {
                "locale": "en", "key": "staff",
                "observed": "11,000（医学）\n2,500（其他）",
                "issue": "英文字段内混入中文值（语言回退未标注）",
                "resolution": "按实际语言标注或回退，不伪装为英文原文",
                "source": "profiles.en.infobox[staff]",
            },
        ],
        "boundaries": [
            {
                "type": "cross-language-drift", "key": "students", "severity": "blocking",
                "detail": "en 21,189 (fall 2024) 与 zh 25,266人 数值不同；新三语必须自行统一，不得合并猜测",
                "snippets": {"en": "21,189 (fall 2024)", "zh": "25,266人"},
                "source": "profiles.*.infobox[students].value",
            },
            {
                "type": "unit-year-drift", "key": "endowment", "severity": "blocking",
                "detail": "en $53.2 billion (2024) 与 zh 532亿美元（2021年6月31日）年份/币种口径不同；zh 原文日期“6月31日”本身有误，不据此推算",
                "snippets": {"en": "$53.2 billion (2024)", "zh": "532亿美元（2021年6月31日）"},
                "source": "profiles.*.infobox[endowment].value",
            },
            {
                "type": "key-parenthesis", "key": "formerNames", "severity": "blocking",
                "detail": "导语含 Founded in 1636 as New College 与 John Harvard 命名由来，括注信息不可丢",
                "snippets": {"en": "Founded in 1636 as New College, and later named for ... John Harvard"},
                "source": "overviews.paragraphs.en[0]",
            },
            {
                "type": "campus-boundary", "key": "campus", "severity": "review",
                "detail": "主校区 Cambridge/Harvard Yard、Longwood Medical Area(Boston)、Allston 三地，不得写成单一校区",
                "snippets": {"en": "three campuses: the main campus ... Cambridge ... Allston ... Longwood Medical Area"},
                "source": "overviews.paragraphs.en[2]",
            },
        ],
        "note": "首批三校之一。en 建校字段与 endowment 年份为已知旧版残缺/漂移点。",
    },
    "Q49088": {
        "requiredTokens": {
            "zh": ["1754", "哥伦比亚", "国王学院", "晨边高地"],
            "en": ["1754", "Columbia", "King's College", "Morningside Heights"],
            "ja": [],
        },
        "forbiddenNames": ["New York University", "纽约大学", "Tsinghua Holdings"],
        "oldVersionLost": [
            {
                "locale": "zh", "key": "president",
                "observed": "（临时）",
                "issue": "字段只剩括注，主体姓名缺失，属残缺字段",
                "resolution": "缺值标待核/缺口，不补零、不猜测",
                "source": "profiles.zh.infobox[president].value",
            },
            {
                "locale": "en", "key": "motto",
                "observed": "In lumine Tuo videbimus lumen",
                "issue": "英文字段 language 标为 zh（语言回退未标注）",
                "resolution": "按实际语言标注或回退",
                "source": "profiles.en.infobox[motto]",
            },
        ],
        "boundaries": [
            {
                "type": "cross-language-drift", "key": "students", "severity": "blocking",
                "detail": "en 36,649 与 zh 35,769（2024年秋季）数值不同",
                "snippets": {"en": "36,649", "zh": "35,769（2024年秋季）"},
                "source": "profiles.*.infobox[students].value",
            },
            {
                "type": "unit-year-drift", "key": "endowment", "severity": "blocking",
                "detail": "en $14.8 billion (2024) 与 zh $109亿 (2019) 年份/币种口径不同",
                "snippets": {"en": "$14.8 billion (2024)", "zh": "$109亿 (2019)"},
                "source": "profiles.*.infobox[endowment].value",
            },
            {
                "type": "key-parenthesis", "key": "formerNames", "severity": "blocking",
                "detail": " King's College (1754–1784)、Columbia College (1784–1896) 年份括注不可丢",
                "snippets": {"en": "King's College\n(1754–1784)\nColumbia College\n(1784–1896)"},
                "source": "profiles.en.infobox[formerNames].value",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "review",
                "detail": "全称 Columbia University in the City of New York 与通称 Columbia University 不可混为不同主体；所在地为 Manhattan 上城晨边高地",
                "snippets": {"en": "Columbia University in the City of New York, commonly referred to as Columbia University"},
                "source": "overviews.paragraphs.en[0]",
            },
        ],
        "note": "首批三校之一。旧版 zh president 仅剩“（临时）”，为必标缺口。",
    },
    "Q34433": {
        "requiredTokens": {
            "zh": ["1096", "牛津", "学院制"],
            "en": ["1096", "Oxford", "collegiate"],
            "ja": [],
        },
        "forbiddenNames": ["Oxford Brookes University", "牛津布鲁克斯大学"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "students",
                "observed": "FTE",
                "issue": "字段只剩单位缩写，无人数，属残缺字段",
                "resolution": "缺值标待核/缺口，不用 zh 21,535 反向填数",
                "source": "profiles.en.infobox[students].value",
            },
            {
                "locale": "zh", "key": "name",
                "observed": "牛津大学（；非正式：Oxford University，或：Oxford；勋衔简称：Oxon）",
                "issue": "导语首个括号第一项为空（残缺括号），照搬会产生“（；…）”",
                "resolution": "保留有内容的别名括注，清除空括号与残缺项",
                "source": "overviews.paragraphs.zh[0]",
            },
        ],
        "boundaries": [
            {
                "type": "approx-year", "key": "established", "severity": "review",
                "detail": "en c. 1096 与 zh 1096；c. 表示约数，不得改写成确数 1096 建校",
                "snippets": {"en": "c. 1096", "zh": "1096"},
                "source": "profiles.*.infobox[established].value",
            },
            {
                "type": "unit-year-drift", "key": "endowment", "severity": "blocking",
                "detail": "en £8.708 billion (2024; including colleges) 与 zh 87.08亿英镑（包括各成员书院）；including colleges 为关键括注，币种/统计口径须一致",
                "snippets": {"en": "£8.708 billion (2024; including colleges)", "zh": "87.08亿英镑（包括各成员书院）"},
                "source": "profiles.*.infobox[endowment].value",
            },
            {
                "type": "key-parenthesis", "key": "motto", "severity": "blocking",
                "detail": "en 校训含 (Latin) 括注，zh 无；须按语言保留语种标注",
                "snippets": {"en": "Dominus illuminatio mea (Latin)", "zh": "Dominus Illuminatio Mea"},
                "source": "profiles.*.infobox[motto].value",
            },
            {
                "type": "same-name-boundary", "key": "location", "severity": "review",
                "detail": "University of Oxford 与牛津市、Oxford Brookes 须区分；所在地 Oxford, England",
                "snippets": {"en": "The University of Oxford is a collegiate research university in Oxford, England"},
                "source": "overviews.paragraphs.en[0]",
            },
        ],
        "note": "en students 旧值为单位缩写 FTE；zh 导语首括号残缺。",
    },
    "Q16952": {
        "requiredTokens": {
            "zh": ["1898", "北京大学", "京师大学堂", "海淀"],
            "en": ["1898", "Peking University", "Haidian", "Beijing"],
            "ja": ["1898", "北京大学"],
        },
        "eraAnchors": {
            "years": ["1949"],
            "detail": "review5 三语均为「1949 年后 / after 1949 / 1949 年以後」；锚点年份不得随意改写",
            "source": "review5-prose-repair.json / public/school-profiles/v1/catalog-20260913T072051Z/Q16952.json",
        },
        "forbiddenNames": ["Tsinghua University", "清华大学", "Tsinghua Holdings"],
        "oldVersionLost": [
            {
                "locale": "zh", "key": "location",
                "observed": "中国北京市海淀区颐和园路5号\n39.98972°N, 116.30528°W",
                "issue": "坐标方向文本把北京写成 W（西经），与事实方向不符",
                "resolution": "不把方向错误的原始坐标混入 infobox，标待核",
                "source": "profiles.zh.infobox[location].value",
            },
            {
                "locale": "en", "key": "established",
                "observed": "1898",
                "issue": "英文只给年份，中文含 July 3, 1898（光绪二十四年五月十五日）历法括注",
                "resolution": "关键括注按语言保留，不强行统一为单一格式",
                "source": "profiles.*.infobox[established].value",
            },
        ],
        "boundaries": [
            {
                "type": "cross-language-drift", "key": "faculty", "severity": "blocking",
                "detail": "en 13,061 与 zh 12,683（2021年）数值与统计年份均不同",
                "snippets": {"en": "13,061", "zh": "12,683（2021年）"},
                "source": "profiles.*.infobox[faculty].value",
            },
            {
                "type": "key-parenthesis", "key": "established", "severity": "blocking",
                "detail": "zh 含“（光绪二十四年五月十五日）”历法括注；导语含“初名京师大学堂”",
                "snippets": {"zh": "July 3, 1898\n（光绪二十四年五月十五日）", "lead_zh": "初名京师大学堂"},
                "source": "profiles.zh.infobox[established].value + overviews.paragraphs.zh[0]",
            },
            {
                "type": "campus-boundary", "key": "campus", "severity": "review",
                "detail": "主校区在海淀区燕园街道；1937 年曾与清华、南开迁昆明组西南联大，属历史事件非现校区",
                "snippets": {"zh": "北大与清华、南开迁昆明组建新的国立西南联合大学"},
                "source": "overviews.paragraphs.zh[0]",
            },
        ],
        "note": "首批三校之一。中英 faculty 漂移、zh 坐标方向错误、历法括注为关键点。",
    },
    "Q16955": {
        "requiredTokens": {
            "zh": ["1911", "清华", "自强不息", "海淀"],
            "en": ["1911", "Tsinghua", "Haidian", "Beijing"],
            "ja": ["1911", "清華大学"],
        },
        "forbiddenNames": ["Tsinghua Holdings", "清华控股", "Peking University", "北京大学"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "established",
                "observed": "29",
                "issue": "清华英文建校字段的源模板错误值 29（旧版已发现）",
                "resolution": "回退到结构化成立年份 1911，不写 29、不猜测",
                "source": "docs/rankings-and-infobox.md（数据处理段）",
            },
            {
                "locale": "en", "key": "faculty",
                "observed": "3882人 2020年12月\n诺贝尔奖得主1名\n图灵奖得主1名\n菲尔兹奖得主2名 \n中科院院士54名 ...",
                "issue": "教职工字段混入获奖人数列表，语言与口径混杂",
                "resolution": "只保留可按统计口径呈现的规模，获奖人数不并入人数",
                "source": "profiles.en.infobox[faculty].value",
            },
        ],
        "boundaries": [
            {
                "type": "unit-year-drift", "key": "endowment", "severity": "blocking",
                "detail": "en ~¥6 billion (2023) 与 zh 73亿人民币 数值/年份口径不同，不得推算涨幅",
                "snippets": {"en": "~¥6 billion (2023)", "zh": "73亿人民币"},
                "source": "profiles.*.infobox[endowment].value",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "blocking",
                "detail": "Tsinghua Holdings/清华控股 等关联机构不得当作清华大学；旧版曾发现关联机构混入",
                "snippets": {"en": "Tsinghua Holdings"},
                "source": "docs/rankings-and-infobox.md（数据处理段）",
            },
            {
                "type": "campus-boundary", "key": "campus", "severity": "review",
                "detail": "zh campus 为“北京、深圳”；zh campusSize 明确不含深圳国际研究生院与附属医院，不得跨校区合并面积",
                "snippets": {"zh": "北京、深圳", "zh_size": "482.84公顷 （校本部 482.84公顷，不含深圳国际研究生院、附属医院）"},
                "source": "profiles.zh.infobox[campus/campusSize].value",
            },
            {
                "type": "key-parenthesis", "key": "motto", "severity": "review",
                "detail": "en 自强不息、厚德载物 与 zh 自强不息 厚德载物 仅标点不同，不得改字",
                "snippets": {"en": "自强不息、厚德载物", "zh": "自强不息 厚德载物"},
                "source": "profiles.*.infobox[motto].value",
            },
        ],
        "note": "首批三校之一。en established 旧值 29→1911 为明示修复记录，必须保留在基准。",
    },
    "Q11942": {
        "requiredTokens": {
            "zh": ["苏黎世", "联邦理工"],
            "en": ["Zurich", "ETH"],
            "ja": [],
        },
        "reviewTokens": {
            "zh": ["1855"], "en": ["1854", "Federal polytechnic"], "ja": [],
            "detail": "ETH 历史年份/旧称缺口，按生成修订单列待核，不混进 ERROR",
        },
        "forbiddenNames": ["EPFL", "洛桑联邦理工学院"],
        "oldVersionLost": [
            {
                "locale": "zh", "key": "established",
                "observed": "1855年",
                "issue": "与 en 1854/February 7, 1854 年份冲突",
                "resolution": "冲突年份各自保留并标待核，不合并为单一确数",
                "source": "profiles.*.infobox[established].value + overviews.paragraphs.*[0]",
            },
            {
                "locale": "en", "key": "endowment",
                "observed": "15亿瑞士法郎",
                "issue": "英文 infobox 的 endowment 字段语言为 zh（回退未标注）",
                "resolution": "按实际语言标注或回退",
                "source": "profiles.en.infobox[endowment]",
            },
        ],
        "boundaries": [
            {
                "type": "year-drift", "key": "established", "severity": "blocking",
                "detail": "导语 zh 创立于1855年 vs en Founded in 1854；infobox en February 7, 1854 vs zh 1855年。跨语年份漂移，必须标待核",
                "snippets": {"zh": "创立于1855年", "en": "Founded in 1854"},
                "source": "overviews.paragraphs.*[0] + profiles.*.infobox[established].value",
            },
            {
                "type": "cross-language-drift", "key": "faculty", "severity": "blocking",
                "detail": "en 6,612 (including doctoral students, excluding 527 professors...) 与 zh 531 口径完全不同，不得互推",
                "snippets": {"en": "6,612 (including doctoral students, excluding 527 profe...", "zh": "531"},
                "source": "profiles.*.infobox[faculty].value",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "review",
                "detail": "ETH Zürich 与洛桑联邦理工学院(EPFL)同属瑞士两所联邦理工，不得混为主体",
                "snippets": {"zh": "是瑞士的两所联邦理工学院之一，另一所是位于法语区的洛桑联邦理工学院"},
                "source": "overviews.paragraphs.zh[0]",
            },
        ],
        "note": "非英语主语言补测样本；1854/1855 年份冲突是显式待核点。",
    },
    "Q738236": {
        "requiredTokens": {
            "zh": ["1905", "新加坡国立大学", "医学校"],
            "en": ["1905", "Singapore", "King Edward VII College of Medicine"],
            "ja": [],
        },
        "forbiddenNames": ["Nanyang Technological University", "南洋理工大学"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "established",
                "observed": "July 3, 1905 (as King Edward VII College of Medicine)\nA...",
                "issue": "多段沿革写进单一字段且被截断，属残缺字段",
                "resolution": "保留 1905 前身与关键括注，截断残段标缺口",
                "source": "profiles.en.infobox[established].value",
            },
            {
                "locale": "en", "key": "lead",
                "observed": "officially established in 1980 through the government-directed merger",
                "issue": "英文导语写 1980 正式成立，与中文 1905 前身、infobox 1905 口径不同",
                "resolution": "按各自口径呈现（前身 1905 / 1980 合并），不得合并为单一年份",
                "source": "overviews.paragraphs.en[0]",
            },
        ],
        "boundaries": [
            {
                "type": "year-drift", "key": "established", "severity": "blocking",
                "detail": "zh 前身成立于1905年 vs en officially established in 1980；概念不同，跨语漂移",
                "snippets": {"zh": "其前身是一所成立于1905年的海峡殖民地医学学校", "en": "officially established in 1980"},
                "source": "overviews.paragraphs.*[0]",
            },
            {
                "type": "cross-language-drift", "key": "postgraduates", "severity": "blocking",
                "detail": "en 8,304 与 zh 9,997 数值不同；undergraduates en 27,604 与 zh 27,975 也不同",
                "snippets": {"en": "8,304 / 27,604", "zh": "9,997 / 27,975"},
                "source": "profiles.*.infobox[postgraduates/undergraduates].value",
            },
            {
                "type": "unit-year-drift", "key": "endowment", "severity": "blocking",
                "detail": "en S$6.33 billion (2024) (US$4.9 billion) 与 zh S$31.20亿；含双币种括注，不得只取其一或推算",
                "snippets": {"en": "S$6.33 billion (2024) \n(US$4.9 billion)", "zh": "S$31.20亿"},
                "source": "profiles.*.infobox[endowment].value",
            },
        ],
        "note": "1905 前身与 1980 合并须分述；en established 字段被截断。",
    },
    "Q336264": {
        "requiredTokens": {
            "zh": ["1897", "京都大学", "京都帝国大学"],
            "en": ["1897", "Kyoto", "Imperial Universities"],
            "ja": ["1897", "京都大学"],
        },
        "forbiddenNames": ["Tokyo University", "东京大学", "University of Tokyo"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "established",
                "observed": "1897年",
                "issue": "英文 infobox 的 established 字段语言为 zh（回退未标注）",
                "resolution": "按实际语言标注或回退为 1897",
                "source": "profiles.en.infobox[established]",
            },
        ],
        "boundaries": [
            {
                "type": "cross-language-fallback", "key": "*", "severity": "review",
                "detail": "en 侧多个数值字段 students/undergraduates/postgraduates/faculty/staff 的 language 均为 zh 或 en 混用；数值本身一致（22,426 等），但语言标注须按实际",
                "snippets": {"en_values": "22,426 / 12,852 / 9,574 / 4,062 / 3,658"},
                "source": "profiles.en.infobox[*]",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "blocking",
                "detail": "京都大学(Kyoto University) 与东京大学(University of Tokyo) 为不同主体；前身京都帝国大学(1897)",
                "snippets": {"zh": "京大前身是日本第二所旧制帝国大学—京都帝国大学（1897年）"},
                "source": "overviews.paragraphs.zh[0]",
            },
            {
                "type": "campus-boundary", "key": "campus", "severity": "review",
                "detail": "zh campus 列出吉田、宇治、桂三个校区，en 仅 333 acre；校区信息不可丢",
                "snippets": {"zh": "吉田（京都府京都市左京区） 宇治（京都府宇治市） 桂（京都府京都市西京区）"},
                "source": "profiles.zh.infobox[campus].value",
            },
        ],
        "note": "日文校名在 zh/en 导语中均出现；ja 原文缓存缺失，标待核/缺口。",
    },
    "Q15570": {
        "requiredTokens": {
            "zh": ["1963", "香港中文大学", "书院制"],
            "en": ["1963", "Chinese University of Hong Kong", "Sha Tin"],
            "ja": [],
        },
        "forbiddenNames": ["University of Hong Kong", "香港大学"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "lead",
                "observed": "The Chinese University of Hong Kong (CUHK) is a public university in Sha Tin, New Territories, Hong Kong.",
                "issue": "英文导语仅 105 字符，中文导语 211 字符；英文缺 1963 设立与书院制等关键事实",
                "resolution": "以可核实字段补齐，不从记忆补写；缺口明确记录",
                "source": "overviews.paragraphs.en[0]",
            },
            {
                "locale": "zh", "key": "established",
                "observed": "October 17, 1963 英属香港",
                "issue": "历史政体括注“英属香港”须作为必要历史背景保留，不可删改",
                "resolution": "按发生年份与必要历史背景呈现",
                "source": "profiles.zh.infobox[established].value",
            },
        ],
        "boundaries": [
            {
                "type": "key-parenthesis", "key": "established", "severity": "blocking",
                "detail": "zh 建校字段含历史括注“英属香港”；导语含《香港中文大学条例》（第1109章）与三所书院合并",
                "snippets": {"zh": "October 17, 1963 英属香港", "lead_zh": "由崇基学院、新亚书院及联合书院合并而成"},
                "source": "profiles.zh.infobox[established].value + overviews.paragraphs.zh[0]",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "blocking",
                "detail": "香港中文大学(CUHK) 与香港大学(HKU) 为不同主体",
                "snippets": {"zh": "香港中文大学（The Chinese University of Hong Kong，缩写：CUHK）"},
                "source": "overviews.paragraphs.zh[0]",
            },
            {
                "type": "unit-drift", "key": "campusSize", "severity": "review",
                "detail": "en campus 含 137.3 ha、campusSize 138 ha，两个近似面积并存，须按字段口径呈现",
                "snippets": {"en": "Rural\n137.3 ha / 138 ha"},
                "source": "profiles.en.infobox[campus/campusSize].value",
            },
        ],
        "note": "英文导语明显短于中文，属于原文缺口，须标缺口而非编造。",
    },
    "Q221653": {
        "requiredTokens": {
            "zh": ["1636", "乌特勒支", "荷兰"],
            "en": ["1636", "Utrecht", "Netherlands"],
            "ja": [],
        },
        "forbiddenNames": ["Utrecht University of Applied Sciences", "乌特勒支应用科学大学"],
        "oldVersionLost": [
            {
                "locale": "en", "key": "president",
                "observed": "Hans Stoof",
                "issue": "英文字段 language 标为 zh（回退未标注）",
                "resolution": "按实际语言标注或回退",
                "source": "profiles.en.infobox[president]",
            },
        ],
        "boundaries": [
            {
                "type": "approx-year", "key": "established", "severity": "review",
                "detail": "en March 26, 1636 与 zh 1636；完整日期含月日括注信息，年份一致",
                "snippets": {"en": "March 26, 1636", "zh": "1636"},
                "source": "profiles.*.infobox[established].value",
            },
            {
                "type": "cross-language-drift", "key": "staff", "severity": "blocking",
                "detail": "en 8,929 与 zh 8,614 数值不同；导语 en 亦写 8,929 faculty members and staff",
                "snippets": {"en": "8,929", "zh": "8,614"},
                "source": "profiles.*.infobox[staff].value + overviews.paragraphs.en[0]",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "review",
                "detail": "Utrecht University 与 Utrecht University of Applied Sciences 不同；旧称 Rijksuniversiteit Utrecht",
                "snippets": {"en": "formerly Rijksuniversiteit Utrecht"},
                "source": "overviews.paragraphs.en[0]",
            },
        ],
        "note": "staff 跨语漂移；president 语言回退未标注。",
    },
    "Q152838": {
        "requiredTokens": {
            "zh": ["1734", "哥廷根", "下萨克森"],
            "en": ["1734", "Göttingen", "Lower Saxony"],
            "ja": [],
        },
        "forbiddenNames": ["University of Heidelberg", "海德堡大学"],
        "oldVersionLost": [
            {
                "locale": "zh", "key": "president",
                "observed": "Metin Tolan",
                "issue": "与 en Axel Schölmerich 不一致，为不同时点/来源主体，不得合并",
                "resolution": "冲突各自保留并标待核",
                "source": "profiles.*.infobox[president].value",
            },
        ],
        "boundaries": [
            {
                "type": "cross-language-drift", "key": "students", "severity": "blocking",
                "detail": "en 30,200 (2020–2021) 与 zh 30,820（2019-20）数值与统计年份均不同",
                "snippets": {"en": "30,200 (2020–2021)", "zh": "30,820（2019-20）"},
                "source": "profiles.*.infobox[students].value",
            },
            {
                "type": "cross-language-drift", "key": "faculty", "severity": "blocking",
                "detail": "en 4,551 (2021) 与 zh 523（2019）数值差距极大且年份不同，不得互推",
                "snippets": {"en": "4,551 (2021)", "zh": "523（2019）"},
                "source": "profiles.*.infobox[faculty].value",
            },
            {
                "type": "key-parenthesis", "key": "motto", "severity": "blocking",
                "detail": "en In publica commoda (Latin) 与 zh 拉丁语：In publica commoda，语种标注不可丢",
                "snippets": {"en": "In publica commoda (Latin)", "zh": "拉丁语：In publica commoda"},
                "source": "profiles.*.infobox[motto].value",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "review",
                "detail": "全称 Georg August University of Göttingen / 格奥尔格·奥古斯特·哥廷根大学，与海德堡、佛莱堡、图宾根为不同大学城大学",
                "snippets": {"en": "officially the Georg August University of Göttingen"},
                "source": "overviews.paragraphs.en[0]",
            },
        ],
        "note": "students/faculty 双漂移、president 主体冲突，均为待核。",
    },
    "Q632558": {
        "requiredTokens": {
            "zh": ["1920", "哈尔滨工业大学", "规格严格"],
            "en": ["1920", "Harbin", "Heilongjiang"],
            "ja": [],
        },
        "forbiddenNames": ["Harbin Engineering University", "哈尔滨工程大学"],
        "oldVersionLost": [
            {
                "locale": "zh", "key": "established",
                "observed": "9年10月17日 （1920年10月17日）",
                "issue": "zh 建校值前段“9年10月17日”疑为民国纪年被截断，括注内 1920年10月17日 才是可核实年份",
                "resolution": "保留括注内 1920 年，截断残段标缺口，不补零",
                "source": "profiles.zh.infobox[established].value",
            },
            {
                "locale": "zh", "key": "location",
                "observed": "45.74574°N, 126.62654°W",
                "issue": "坐标方向写成 W（西经），与哈尔滨实际方向不符",
                "resolution": "不把方向错误的原始坐标混入 infobox，标待核",
                "source": "profiles.zh.infobox[location].value",
            },
        ],
        "boundaries": [
            {
                "type": "key-parenthesis", "key": "established", "severity": "blocking",
                "detail": "zh 建校含（1920年10月17日）括注；en 仅 1920。括注内年份为准，残段不可照搬",
                "snippets": {"zh": "9年10月17日 （1920年10月17日）", "en": "1920"},
                "source": "profiles.*.infobox[established].value",
            },
            {
                "type": "campus-boundary", "key": "location", "severity": "blocking",
                "detail": "哈尔滨、威海、深圳三校区“一校三城区”，不得写成单校区；隶属工信部",
                "snippets": {"zh": "拥有哈尔滨、威海和深圳三大校区，已建成一校三城区的「大哈工大」格局", "en": "Harbin, Heilongjiang\n\nWeihai, Shandong\n\nShenzhen, Guangdong"},
                "source": "overviews.paragraphs.zh[0] + profiles.en.infobox[location].value",
            },
            {
                "type": "same-name-boundary", "key": "name", "severity": "review",
                "detail": "哈尔滨工业大学(HIT) 与哈尔滨工程大学(HEU) 为不同主体",
                "snippets": {"zh": "哈尔滨工业大学（，缩写：HIT），简称哈工大"},
                "source": "overviews.paragraphs.zh[0]",
            },
        ],
        "note": "zh 建校残段与坐标方向错误为明示缺口；三校区边界不可丢。",
    },
}

COUNT_KEYS = {"students", "undergraduates", "postgraduates", "doctoral", "faculty", "staff"}
FOUNDING_KEYS = {"established", "founded"}

# Wikitext infobox field names -> canonical baseline key names.
STATE_KEY_ALIAS = {
    "undergrad": "undergraduates", "undergraduates": "undergraduates",
    "postgrad": "postgraduates", "postgraduates": "postgraduates",
    "doctoral": "doctoral", "academic_staff": "faculty", "faculty": "faculty",
    "davon wissensch.": "faculty", "davon Professoren": "faculty",
    "Mitarbeiterzahl": "staff", " Studentenzahl": "students",
    "administrative_staff": "staff", "staff": "staff", "students": "students",
    "established": "established", "founded": "established",
    "endowment": "endowment", "budget": "budget", "campus": "campus",
    "campusSize": "campus", "campus_size": "campus",
    "affiliations": "affiliations", "academic_affiliations": "affiliations",
    "name": "name", "native_name": "name", "motto": "motto",
    "location": "location", "website": "website",
}

# Raw infobox field ->人员角色 (academic vs professor vs employee).
STATE_ROLE_ALIAS = {
    "davon wissensch.": "academic", "academic_staff": "academic", "faculty": "academic",
    "davon Professoren": "professor", "professors": "professor", "Professuren": "professor",
    "Mitarbeiterzahl": "employee", "staff": "employee", "administrative_staff": "employee",
}

KEY_ORDER = [
    "established", "type", "motto", "formerNames", "founder", "president", "provost",
    "students", "undergraduates", "postgraduates", "doctoral", "faculty", "staff",
    "location", "campus", "campusSize", "endowment", "budget", "affiliations",
    "accreditation", "mascot", "website",
]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# live wikitext (read-only SSH GET from 227, stored in inputs/live_wikitext.jsonl)
# ---------------------------------------------------------------------------

LIVE_ALIASES = {
    "name": ["name", "大学名", "正式名称", "nom", "naam"],
    "established": ["established", "founded", "大学設置年", "創立年", "設立年", "gründung", "stichting", "創立"],
    "type": ["type", "学校種別", "学校类别", "institution type", "typ", "institutionstype"],
    "students": ["students", "学生数", "学生", "enrollment", "étudiants", "studenten"],
    "location": ["location", "本部所在地", "所在地", "standort", "locatie", "campus"],
    "motto": ["motto", "校訓", "モットー", "devise", "leus"],
    "endowment": ["endowment", "寄贈", "stiftungsvermögen", " endowment"],
    "affiliations": ["affiliations", "所属联盟", "加盟", "affiliation"],
}


def load_live() -> list[dict]:
    path = os.path.join(ROOT, LIVE_REL)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]
    assert all(r.get("sha_ok") for r in rows), "live wikitext sha256 verification failed"
    return rows


def load_state() -> list[dict]:
    path = os.path.join(ROOT, STATE_REL)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]
    assert all(r.get("sha_ok") for r in rows), "state wikitext sha256 verification failed"
    return rows


NS_PREFIXES = {"category", "file", "image", "datei", "fichier", "immagine",
               "archivo", "bestand", "fil"}

# Templates whose first meaningful parameter is the display text.
DISPLAY_TEMPLATES = {
    "nihongo", "nowrap", "small", "start date and age", "start date",
    "convert", "sortname", "frs", "its", "las", "des", "ens", "zhs", "jas",
    "kos", "ess", "rus", "nds", "sco",
}
# Templates of the form {{lang|code|text}}: the display text is the 2nd parameter.
LANG_CODE_TEMPLATES = {"lang", "langx", "lang-fallback", "native name", "native_name"}


def _template_end(s: str, start: int) -> int:
    """Brace-balanced end index (exclusive) of the {{...}} starting at start."""
    if not s.startswith("{{", start):
        return -1
    depth = 0
    i = start
    n = len(s)
    while i < n:
        if s.startswith("<!--", i):
            j = s.find("-->", i + 4)
            i = n if j < 0 else j + 3
            continue
        if s.startswith("{{", i):
            depth += 1
            i += 2
            continue
        if s.startswith("}}", i):
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        i += 1
    return -1


def _template_display(s: str, start: int, end: int) -> str:
    """Keep the display name of name/language templates; drop other templates."""
    body = s[start + 2:end - 2]
    params: list[str] = []
    depth = 0
    cur = ""
    i = 0
    while i < len(body):
        if body.startswith("{{", i):
            depth += 1
            cur += body[i:i + 2]
            i += 2
            continue
        if body.startswith("}}", i):
            depth -= 1
            cur += body[i:i + 2]
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            params.append(cur)
            cur = ""
            i += 1
            continue
        cur += body[i]
        i += 1
    params.append(cur)
    name = params[0].strip().casefold()
    # Script-conversion templates only add a display form of the title; they are
    # not part of the lead sentence and must not inject a simplified name.
    if name in {"chinese", "zh", "zh-hant", "zh-hans", "cn", "tw", "hk"}:
        return ""
    if name in LANG_CODE_TEMPLATES and len(params) > 2:
        return params[2].strip()
    langish = name.startswith("lang") or name == "nihongo"
    if langish:
        for p in params[1:]:
            m = re.match(r"^\s*(?:s|text|display)\s*=\s*(.*)$", p, re.I)
            if m and m.group(1).strip():
                return m.group(1).strip()
        if len(params) > 1:
            return params[1].strip()
    if name in DISPLAY_TEMPLATES and len(params) > 1:
        return params[1].strip()
    return ""


def _strip_refs(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s or "", flags=re.S)
    # Self-closing refs FIRST: otherwise <ref name="x"/> pairs with a later
    # </ref> and swallows balanced {{...}} braces, corrupting template scanning.
    s = re.sub(r"<ref[^>]*?\s*/>", "", s, flags=re.I)
    s = re.sub(r"<ref[^>]*?>.*?</ref>", "", s, flags=re.S | re.I)
    s = re.sub(r"<ref[^>]*?/>", "", s, flags=re.I)
    return s


def _strip_namespace_links(s: str) -> str:
    """Drop File/Datei/Category links, including nested captions, with balanced brackets."""
    out: list[str] = []
    i = 0
    while i < len(s):
        if s.startswith("[[", i):
            depth = 0
            j = i
            while j < len(s):
                if s.startswith("[[", j):
                    depth += 1
                    j += 2
                    continue
                if s.startswith("]]", j):
                    depth -= 1
                    j += 2
                    if depth == 0:
                        break
                    continue
                j += 1
            end = min(j, len(s))
            inner = s[i + 2:max(i + 2, end - 2)]
            prefix = inner.split("|", 1)[0].strip().casefold().split(":", 1)[0]
            if prefix in NS_PREFIXES:
                i = end
                continue
            out.append(s[i:end])
            i = end
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def clean_wikitext(text: str) -> str:
    """Clean prose with brace-balanced template removal (no cross-swallowing)."""
    s = _strip_namespace_links(_strip_refs(text or ""))
    out: list[str] = []
    i = 0
    while i < len(s):
        if s.startswith("{{", i):
            end = _template_end(s, i)
            if end < 0:
                out.append(s[i])
                i += 1
                continue
            out.append(_template_display(s, i, end))
            i = end
            continue
        out.append(s[i])
        i += 1
    s = "".join(out).replace("{", "").replace("}", "")
    s = re.sub(r"\[\[\s*(?:Category|File|Image|Datei|Fichier|Immagine|Archivo|Bestand|Fil):[^\]]*\]\]", "", s, flags=re.I)
    s = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", s)
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", s)
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _split_sentences(text: str) -> list[str]:
    # CJK full stops do not require whitespace; Latin full stops do.
    parts = re.split(r"(?<=[。！？])\s*|(?<=[.!?])\s+(?=[^\s])", text or "")
    return [p.strip() for p in parts if p.strip()]


def _title_tokens(title: str | None) -> list[str]:
    if not title:
        return []
    tokens = [t for t in re.split(r"[\s\-–—(),]+", title) if len(t) >= 3]
    if re.search(r"[\u4e00-\u9fffぁ-んァ-ヶ]", title):
        tokens.append(title)
        if len(title) >= 2:
            tokens.append(title[:2])
    return tokens


def _valid_lead_sentence(sent: str) -> bool:
    if not sent:
        return False
    if sent[0] in ",，;；(（。、:：.!?…" or sent[0].isdigit():
        return False
    if re.match(r"^(or|and|is|was|are|were|also|which|who|that)\b", sent.casefold()):
        return False
    return True


def lead_raw_section(wikitext: str) -> str:
    """Lead section before the first heading, with leading templates stripped."""
    s = _strip_refs(wikitext or "").lstrip()
    # Strip leading templates one by one with balanced braces, including Infobox.
    while s.startswith("{{"):
        end = _template_end(s, 0)
        if end < 0:
            break
        # A leading name/language template (e.g. {{nihongo|'''Kyoto University'''|…}})
        # belongs to the lead sentence and carries the subject: keep it as prose.
        if _template_display(s, 0, end):
            break
        s = s[end:].lstrip()
    m = re.search(r"^==[^=]", s, flags=re.M)
    if m:
        s = s[:m.start()]
    return s


def lead_full_text(wikitext: str, title: str | None = None) -> str:
    """Cleaned lead section (before first heading), templates/refs stripped."""
    return clean_wikitext(lead_raw_section(wikitext))


def _lang_template_displays(s: str) -> list[str]:
    """Display names carried by lang/nihongo templates in the raw lead."""
    out: list[str] = []
    i = 0
    raw = s or ""
    while i < len(raw):
        if raw.startswith("{{", i):
            end = _template_end(raw, i)
            if end < 0:
                break
            name = raw[i + 2:end - 2].split("|", 1)[0].strip().casefold()
            disp = _template_display(raw, i, end)
            if disp and (name.startswith("lang") or name == "nihongo"):
                out.append(disp.replace("'''", "").replace("''", "").strip())
            i = end
            continue
        i += 1
    return out


def parenthetical_issues(raw_lead: str, cleaned_lead: str) -> list[str]:
    """Detect broken parentheticals: empty, separator-only, lost language tag/name."""
    issues: list[str] = []
    for p in re.findall(r"（[^（）]*）|\([^()]*\)", cleaned_lead):
        inner = p[1:-1].strip()
        if not inner:
            issues.append("空括号")
        elif re.fullmatch(r"[\s、,，;；:：|/]+", inner):
            issues.append("仅剩分隔符")
    for disp in _lang_template_displays(raw_lead):
        if disp not in cleaned_lead:
            issues.append("丢语言标签括注:" + disp[:40])
    return issues[:10]


def lead_excerpt(wikitext: str, title: str | None = None) -> str:
    """First complete lead sentence (with subject) from the article's lead section."""
    cleaned = lead_full_text(wikitext, title)
    sentences = _split_sentences(cleaned)
    tokens = [t.casefold() for t in _title_tokens(title)]
    for sent in sentences:
        low = sent.casefold()
        if _valid_lead_sentence(sent) and any(t in low for t in tokens):
            return sent[:1400]
    for sent in sentences:
        if _valid_lead_sentence(sent):
            return sent[:1400]
    return cleaned[:1400]


def infobox_fields(wikitext: str) -> list[dict]:
    """Extract raw `| key = value` lines from the top of the article."""
    head = (wikitext or "")[:9000]
    fields = []
    for line in head.splitlines():
        m = re.match(r"^\s*\|\s*([^|=]{1,60}?)\s*=\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1).strip(), m.group(2).strip()
        if not key or not val:
            continue
        fields.append({"key": key, "rawValue": val[:300],
                       "fieldNumbers": numbers(clean_field_value(val))})
        if len(fields) >= 40:
            break
    return fields


def clean_field_value(value: str) -> str:
    """Strip refs/templates/URLs/HTML from a raw infobox value before number extraction."""
    s = _strip_refs(value or "")
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[[^\]]+\]\]", "", s)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip()


def key_parentheticals(text: str) -> list[str]:
    found = []
    for m in re.findall(r"（[^（）]{2,200}）|\([^()]{2,200}\)", text or ""):
        if m not in found:
            found.append(m)
    return found[:12]


def parse_live_record(r: dict) -> dict:
    wt = r.get("wikitext", "")
    lead = lead_excerpt(wt, r.get("title"))
    lead_raw = lead_raw_section(wt)
    lead_full = clean_wikitext(lead_raw)
    fields = infobox_fields(wt)
    return {
        "qid": r["qid"],
        "language": r["language"],
        "title": r.get("title"),
        "revisionId": r["revision_id"],
        "bodySha256": r.get("body_sha256"),
        "shaVerified": r.get("sha_ok") is True,
        "pageId": r.get("page_id"),
        "redirectedFrom": r.get("redirected_from"),
        "retrievedAt": r.get("retrieved_at"),
        "revisionTimestamp": r.get("revision_timestamp"),
        "cachePath": r.get("cache_path"),
        "source": r.get("source"),
        "leadExcerpt": lead,
        "leadNumbers": numbers(lead_full),
        "keyParentheticals": key_parentheticals(lead_full),
        "parentheticalIssues": parenthetical_issues(lead_raw, lead_full),
        "infoboxFields": fields,
    }


def live_field_comparison(live_sources: list[dict], key_facts: list[dict]) -> list[dict]:
    out = []
    for kf in key_facts:
        key = kf["key"]
        aliases = LIVE_ALIASES.get(key, [key])
        for src in live_sources:
            matched = None
            for f in src["infoboxFields"]:
                fk = f["key"].strip().casefold()
                if any(a in fk or fk in a for a in aliases):
                    matched = f
                    break
            if matched:
                out.append({
                    "key": key,
                    "language": src["language"],
                    "revisionId": src["revisionId"],
                    "liveKey": matched["key"],
                    "liveValue": matched["rawValue"],
                    "cachedEn": (kf["values"].get("en") or {}).get("value"),
                    "cachedZh": (kf["values"].get("zh") or {}).get("value"),
                    "cachePath": src["cachePath"],
                })
    return out


def source_ref(path: str, extra: dict | None = None) -> dict:
    ref = {
        "sourcePath": path,
        "sourceHash": sha256_file(os.path.join(ROOT, path)),
        "sourceSnapshot": "20251201",
    }
    if extra:
        ref.update(extra)
    return ref


def wiki_title_from_url(url: str) -> str | None:
    if not url:
        return None
    m = re.search(r"/wiki/([^?#]+)", url)
    return unquote(m.group(1)) if m else None


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_int(text: str) -> int | None:
    total = section = number = 0
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch == "十":
            section += (number or 1) * 10
            number = 0
        elif ch == "百":
            section += (number or 1) * 100
            number = 0
        elif ch == "千":
            section += (number or 1) * 1000
            number = 0
        elif ch == "万":
            section += number
            total += (section or 1) * 10000
            section = number = 0
        else:
            return None
    return total + section + number if (total + section + number) > 0 else None


def numbers(text: str) -> list[str]:
    """Normalized numeric tokens (Arabic + simple Chinese numerals), aligned with the tool."""
    out: list[str] = []
    text = re.sub(r"(?<=\d)'(?=\d)", ",", text or "")  # 13'000 separators
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", ",", text)  # 3.941 German separator
    for tok in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        norm = tok.replace(",", "").strip(".")
        if norm and norm not in out:
            out.append(norm)
    for tok in re.findall(r"[零一二三四五六七八九十百千万]{1,6}", text or ""):
        val = _cn_to_int(tok)
        if val is not None and str(val) not in out:
            out.append(str(val))
    word_nums = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
                 "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
                 "eins": "1", "zwei": "2", "drei": "3", "vier": "4", "fünf": "5",
                 "sechs": "6", "sieben": "7", "acht": "8", "neun": "9", "zehn": "10"}
    for tok in re.findall(r"[A-Za-z]+", text or ""):
        val = word_nums.get(tok.lower())
        if val and val not in out:
            out.append(val)
    return out


def build_school(qid: str, snapshot: dict, live_by_qid: dict | None = None,
                 state_by_qid: dict | None = None) -> dict:
    ov_path = f"public/overviews/{RELEASE}/{qid}.json"
    ct_path = f"public/content/{RELEASE}/{qid}.json"
    cat_path = f"public/data/{RELEASE}/universities/{qid}.json"

    ov = read_json(os.path.join(ROOT, ov_path))
    cat = read_json(os.path.join(ROOT, cat_path))
    ct = read_json(os.path.join(ROOT, ct_path)) if os.path.exists(os.path.join(ROOT, ct_path)) else None

    names = dict(cat["university"].get("names", {}))
    ent = snapshot.get("entities", {}).get(qid, {})
    sitelinks_snap = ent.get("sitelinks", {})
    for code, wiki in (("ja", "jawiki"), ("en", "enwiki"), ("zh", "zhwiki")):
        if code not in names and wiki in sitelinks_snap:
            names[code] = sitelinks_snap[wiki]
    revision = ent.get("lastrevid")

    lead = {}
    for loc in ("zh", "en"):
        paras = ov.get("paragraphs", {}).get(loc, [])
        lead[loc] = {
            "status": "ok" if paras else "待核/缺口",
            "paragraphs": paras,
            "paragraphCount": len(paras),
            **source_ref(ov_path, {"sourceField": f"paragraphs.{loc}"}),
        }
    lead["ja"] = {
        "status": "待核/缺口",
        "paragraphs": [],
        "paragraphCount": 0,
        "reason": "本地缓存（overviews/content/catalog）无 ja 导语原文；按硬边界不抓取、不调用模型，标缺口",
    }

    infobox = {}
    for loc in ("en", "zh"):
        raw = cat.get("profiles", {}).get(loc, {}).get("infobox", [])
        fields = []
        for item in raw:
            fields.append({
                "key": item.get("key"),
                "label": item.get("label"),
                "value": item.get("value"),
                "language": item.get("language"),
                **source_ref(cat_path, {"sourceField": f"profiles.{loc}.infobox[{item.get('key')}]"}),
            })
        infobox[loc] = {
            "status": "ok" if fields else "待核/缺口",
            "fieldCount": len(fields),
            "fields": fields,
        }
    infobox["ja"] = {
        "status": "待核/缺口",
        "fieldCount": 0,
        "fields": [],
        "reason": "本地缓存无 ja Infobox 原始字段；按硬边界不抓取、不调用模型，标缺口",
    }

    # Sitelinks: use snapshot titles where present, otherwise the wikiUrl from the cache.
    links = {}
    en_url = cat.get("profiles", {}).get("en", {}).get("wikiUrl", "")
    zh_url = cat.get("profiles", {}).get("zh", {}).get("wikiUrl", "")
    links["enwiki"] = {
        "title": sitelinks_snap.get("enwiki") or wiki_title_from_url(en_url),
        "revision": revision,
        "source": "qa/baseline/inputs/wikipedia-snapshot-20261026.json" if sitelinks_snap.get("enwiki") else en_url,
    }
    links["zhwiki"] = {
        "title": sitelinks_snap.get("zhwiki") or wiki_title_from_url(zh_url),
        "revision": revision,
        "source": "qa/baseline/inputs/wikipedia-snapshot-20261026.json" if sitelinks_snap.get("zhwiki") else zh_url,
    }
    links["jawiki"] = {
        "title": sitelinks_snap.get("jawiki"),
        "revision": revision if sitelinks_snap.get("jawiki") else None,
        "source": "qa/baseline/inputs/wikipedia-snapshot-20261026.json" if sitelinks_snap.get("jawiki") else None,
        "status": "ok" if sitelinks_snap.get("jawiki") else "待核/缺口",
    }

    # Key facts derived directly from cached infobox values, with per-value traceability.
    by_loc = {
        loc: {f["key"]: f for f in cat.get("profiles", {}).get(loc, {}).get("infobox", [])}
        for loc in ("en", "zh")
    }
    key_facts = []
    for key in KEY_ORDER:
        vals = {}
        for loc in ("en", "zh"):
            f = by_loc[loc].get(key)
            if f:
                vals[loc] = {
                    "value": f.get("value"),
                    "language": f.get("language"),
                    "sourcePath": cat_path,
                    "sourceField": f"profiles.{loc}.infobox[{key}]",
                    "sourceSnapshot": "20251201",
                }
            elif key == "website":
                url = cat.get("profiles", {}).get(loc, {}).get("website")
                if url:
                    vals[loc] = {
                        "value": url,
                        "language": loc,
                        "sourcePath": cat_path,
                        "sourceField": f"profiles.{loc}.website",
                        "sourceSnapshot": "20251201",
                    }
        if vals:
            key_facts.append({
                "key": key,
                "values": vals,
                "status": "ok" if len(vals) == 2 else "待核/缺口",
            })

    # Allowed numbers: every number appearing in the cached originals of this school.
    numset = set()
    for loc in ("zh", "en"):
        for p in ov.get("paragraphs", {}).get(loc, []):
            numset.update(numbers(p))
        for f in cat.get("profiles", {}).get(loc, {}).get("infobox", []):
            numset.update(numbers(f.get("value", "")))
    if ct:
        for loc, obj in ct.get("introductions", {}).items():
            numset.update(numbers(obj.get("text", "")))

    c = CURATED.get(qid, {})

    # state-cache wikitext: the revisions actually used for generation (authoritative)
    state_sources = [parse_live_record(r) for r in (state_by_qid or {}).get(qid, [])]
    state_sources.sort(key=lambda x: (x["language"] != "en", x["language"]))
    revision_binding = {
        src["language"]: {
            "revisionId": src["revisionId"], "bodySha256": src["bodySha256"],
            "shaVerified": src["shaVerified"], "cachePath": src["cachePath"],
        }
        for src in state_sources
    }
    state_field_evidence: dict[str, list[dict]] = {}
    for src in state_sources:
        for f in src["infoboxFields"]:
            key = STATE_KEY_ALIAS.get(f["key"], f["key"])
            if f.get("fieldNumbers"):
                state_field_evidence.setdefault(key, []).append({
                    "language": src["language"], "revisionId": src["revisionId"],
                    "cachePath": src["cachePath"], "rawKey": f["key"],
                    "rawValue": f["rawValue"], "numbers": f["fieldNumbers"],
                })
    field_role_evidence: dict[str, dict[str, list[str]]] = {}
    for key, entries in state_field_evidence.items():
        for e in entries:
            role = STATE_ROLE_ALIAS.get(e["rawKey"])
            if role:
                field_role_evidence.setdefault(key, {}).setdefault(role, []).extend(e["numbers"])
    state_lead_numbers: set[str] = set()
    for src in state_sources:
        state_lead_numbers.update(src.get("leadNumbers", []))

    # live wikitext sources (new 227 live cache), kept separate from the old snapshot
    live_sources = [parse_live_record(r) for r in (live_by_qid or {}).get(qid, [])]
    live_sources.sort(key=lambda x: (x["language"] != "en", x["language"]))
    live_sitelinks = {
        src["language"]: {
            "title": src["title"],
            "revisionId": src["revisionId"],
            "bodySha256": src["bodySha256"],
            "shaVerified": src["shaVerified"],
            "cachePath": src["cachePath"],
        }
        for src in live_sources
    }

    # Current-revision field evidence: numbers from live infobox fields (NOT all prose).
    current_field_numbers: set[str] = set()
    for src in live_sources:
        for f in src["infoboxFields"]:
            current_field_numbers.update(f.get("fieldNumbers", []))

    # Per-key number evidence: a number may only corroborate the SAME field's
    # semantics. 1636 (founding year) must not justify a student count, and a
    # statistical year such as 2023 must not justify a founding year.
    number_evidence: dict[str, list[str]] = {}
    founding_years: set[str] = set()
    statistical_years: set[str] = set()
    for kf in key_facts:
        key = kf["key"]
        ev: set[str] = set()
        for loc in ("en", "zh"):
            v = kf["values"].get(loc)
            if v:
                ev.update(numbers(str(v.get("value", ""))))
        if key in FOUNDING_KEYS:
            founding_years.update(y for y in ev if re.fullmatch(r"\d{4}", y) and 1500 <= int(y) <= 2100)
        if key in COUNT_KEYS:
            statistical_years.update(y for y in ev if re.fullmatch(r"\d{4}", y) and 1900 <= int(y) <= 2100)
        number_evidence.setdefault(key, set()).update(ev)

    # Old snapshot vs current revision conflicts: keep both, mark 待核, never auto-fill.
    comparisons = live_field_comparison(live_sources, key_facts)
    for cmp in comparisons:
        key = cmp["key"]
        live_nums = numbers(clean_field_value(cmp["liveValue"]))
        number_evidence.setdefault(key, set()).update(live_nums)
        if key in FOUNDING_KEYS:
            founding_years.update(y for y in live_nums if re.fullmatch(r"\d{4}", y) and 1500 <= int(y) <= 2100)
        if key in COUNT_KEYS:
            statistical_years.update(y for y in live_nums if re.fullmatch(r"\d{4}", y) and 1900 <= int(y) <= 2100)
    # State-cache (generation-time) field evidence is authoritative for current values.
    for key, entries in state_field_evidence.items():
        for e in entries:
            number_evidence.setdefault(key, set()).update(e["numbers"])
            if key in COUNT_KEYS:
                statistical_years.update(y for y in e["numbers"]
                                         if re.fullmatch(r"\d{4}", y) and 1900 <= int(y) <= 2100)
    snapshot_conflicts = []
    for cmp in comparisons:
        for loc in ("en", "zh"):
            if cmp["language"] != loc:
                continue
            old = cmp.get("cachedEn" if loc == "en" else "cachedZh")
            if not old:
                continue
            old_nums = numbers(str(old))
            live_nums = numbers(clean_field_value(cmp["liveValue"]))
            if old_nums and live_nums and old_nums != live_nums:
                snapshot_conflicts.append({
                    "key": cmp["key"], "language": loc,
                    "oldValue": str(old), "liveValue": cmp["liveValue"],
                    "oldNumbers": old_nums, "liveNumbers": live_nums,
                    "revisionId": cmp["revisionId"], "cachePath": cmp["cachePath"],
                })

    return {
        "qid": qid,
        "baselineStatus": "ok-with-gaps" if c.get("boundaries") or c.get("oldVersionLost") else "ok",
        "names": names,
        "sitelinks": links,
        "liveSitelinks": live_sitelinks,
        "stateRevisionBinding": revision_binding,
        "stateSources": state_sources,
        "stateFieldEvidence": state_field_evidence,
        "fieldRoleEvidence": field_role_evidence,
        "stateLeadNumbers": sorted(state_lead_numbers, key=lambda x: (len(x), x)),
        "liveSources": live_sources,
        "liveFieldComparison": comparisons,
        "currentRevisionFieldNumbers": sorted(current_field_numbers, key=lambda x: (len(x), x)),
        "numberEvidenceByKey": {k: sorted(v, key=lambda x: (len(x), x))
                                for k, v in sorted(number_evidence.items())},
        "foundingYears": sorted(founding_years),
        "statisticalYears": sorted(statistical_years),
        "snapshotCurrentConflicts": snapshot_conflicts,
        "expectedNames": {
            "zh": [v for k, v in names.items() if k == "zh" and v],
            "en": [v for k, v in names.items() if k == "en" and v],
            "ja": [v for k, v in names.items() if k == "ja" and v],
        },
        "forbiddenNames": c.get("forbiddenNames", []),
        "lead": lead,
        "contentIntro": (
            {"status": "ok", "source": ct_path, "sourceHash": sha256_file(os.path.join(ROOT, ct_path)),
             "locales": list(ct.get("introductions", {}).keys()),
             "sourceKeys": ct.get("introductions", {}).get("zh", {}).get("sources", [])}
            if ct else
            {"status": "待核/缺口", "reason": "public/content 无该 QID 条目；仅有 overviews 导语"}
        ),
        "infobox": infobox,
        "keyFacts": key_facts,
        "oldVersionLost": c.get("oldVersionLost", []),
        "boundaries": c.get("boundaries", []),
        "requiredTokens": c.get("requiredTokens", {"zh": [], "en": [], "ja": []}),
        "reviewTokens": c.get("reviewTokens", {}),
        "eraAnchors": c.get("eraAnchors", {}),
        "allowedNumbers": sorted(numset, key=lambda x: (len(x), x)),
        "note": c.get("note", ""),
    }


def main() -> int:
    snap = read_json(os.path.join(ROOT, SNAPSHOT_REL))
    live_rows = load_live()
    live_by_qid: dict[str, list[dict]] = {}
    for r in live_rows:
        live_by_qid.setdefault(r["qid"], []).append(r)
    state_rows = load_state()
    state_by_qid: dict[str, list[dict]] = {}
    for r in state_rows:
        state_by_qid.setdefault(r["qid"], []).append(r)
    schools = [build_school(q, snap, live_by_qid, state_by_qid) for q in QIDS]
    state_index = [
        {
            "qid": r["qid"], "language": r["language"], "revisionId": r["revision_id"],
            "bodySha256": r.get("body_sha256"), "shaVerified": r.get("sha_ok") is True,
            "cachePath": r.get("cache_path"),
        }
        for r in state_rows
    ]
    live_index = [
        {
            "qid": r["qid"], "language": r["language"], "title": r.get("title"),
            "revisionId": r["revision_id"], "bodySha256": r.get("body_sha256"),
            "shaVerified": r.get("sha_ok") is True, "cachePath": r.get("cache_path"),
        }
        for r in live_rows
    ]
    baseline = {
        "baselineVersion": "school-profile-qa-baseline-v1",
        "release": RELEASE,
        "sourceSnapshot": "20251201",
        "builtAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "builtBy": "qa/baseline/build_baseline.py",
        "curationNote": (
            "边界与旧版丢失项均为本地缓存字段间已存在的差异，不是对真实校情的断言；"
            "ja/其他主语言原文以 227 live 已验证 wikitext 为准，旧快照 sitelink 修订号（9/36）与新 live 分列；"
            "本地缓存无对应语种原文的实例仍标待核/缺口，不抓取、不调用模型。"
        ),
        "liveWikitextIndex": live_index,
        "stateWikitextIndex": state_index,
        "sources": [
            {"id": "overviews", "path": f"public/overviews/{RELEASE}/<QID>.json", "kind": "中英百科导语/正文段落（原文片段）"},
            {"id": "content", "path": f"public/content/{RELEASE}/<QID>.json", "kind": "旧版中文/英文简介与来源字段键（6 校有，6 校缺口）"},
            {"id": "catalogProfile", "path": f"public/data/{RELEASE}/universities/<QID>.json", "kind": "Infobox 原始字段（en/zh，含 language 回退标记）与官网地址"},
            {
                "id": "wikipediaSnapshot", "path": SNAPSHOT_REL,
                "sha256": sha256_file(os.path.join(ROOT, SNAPSHOT_REL)),
                "snapshotId": snap.get("snapshot_id"),
                "publicationAllowed": snap.get("publication_allowed"),
                "kind": "Wikidata sitelink 映射与修订号（内部证据，不发布）",
            },
            {"id": "infoboxDoc", "path": "docs/rankings-and-infobox.md", "kind": "清华 29→1911 等旧版修复记录"},
            {
                "id": "liveWikitext", "path": LIVE_REL,
                "sha256": sha256_file(os.path.join(ROOT, LIVE_REL)) if live_rows else None,
                "kind": "227 live 已验证 wikitext 20 份（只读 SSH GET，逐份 sha256 校验与修订号）",
            },
            {
                "id": "stateWikitext", "path": STATE_REL,
                "sha256": sha256_file(os.path.join(ROOT, STATE_REL)) if state_rows else None,
                "kind": "227 school-profile state 已验证 wikitext 20 份（生成所用修订，权威当前字段证据）",
            },
        ],
        "qids": QIDS,
        "schools": schools,
    }

    out_dir = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(out_dir, "baseline.json"), "w", encoding="utf-8") as fh:
        json.dump(baseline, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    with open(os.path.join(out_dir, "baseline.jsonl"), "w", encoding="utf-8") as fh:
        for s in schools:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")
    write_notes(os.path.join(out_dir, "BASELINE_NOTES.md"), baseline)
    write_lead_table(os.path.join(out_dir, "LEAD_EXCERPT_TABLE.md"), baseline)
    print(f"baseline built: {len(schools)} schools -> baseline.json / baseline.jsonl / BASELINE_NOTES.md / LEAD_EXCERPT_TABLE.md")
    print(f"live wikitext: {len(live_index)} files, "
          f"{sum(1 for s in schools if s['liveSources'])} schools covered")
    print(f"ja gaps: {sum(1 for s in schools if s['lead']['ja']['status'] != 'ok')} leads, "
          f"{sum(1 for s in schools if s['infobox']['ja']['status'] != 'ok')} infoboxes")
    return 0


def write_notes(path: str, baseline: dict) -> None:
    lines = [
        "# 12 校原文对照基准（人可读说明）",
        "",
        f"- 基准版本：`{baseline['baselineVersion']}`；发布版本：`{baseline['release']}`；来源快照：`{baseline['sourceSnapshot']}`",
        f"- 机器可读：`baseline.json`（完整）/ `baseline.jsonl`（每校一行）",
        f"- 生成：从本工作树已缓存文件离线生成，`python qa/baseline/build_baseline.py` 可复跑；不联网、不调用模型。",
        f"- 说明：{baseline['curationNote']}",
        "",
        "## 来源与回查",
        "",
    ]
    for s in baseline["sources"]:
        lines.append(f"- `{s['id']}`：`{s['path']}` — {s['kind']}" +
                     (f"（sha256={s['sha256']}，snapshot={s.get('snapshotId')}）" if s.get("sha256") else ""))
    lines += ["", "## 逐校基准", ""]
    for s in baseline["schools"]:
        web_fact = next((f for f in s["keyFacts"] if f["key"] == "website"), None)
        web_text = ", ".join(
            f"{k}={v.get('value')}" for k, v in (web_fact["values"].items() if web_fact else [])
        ) or "缺口"
        live_text = ", ".join(
            f"{k}=rev{v['revisionId']}(sha_ok={v['shaVerified']})"
            for k, v in s.get("liveSitelinks", {}).items()
        ) or "缺口"
        state_text = ", ".join(
            f"{k}=rev{v['revisionId']}" for k, v in s.get("stateRevisionBinding", {}).items()
        ) or "缺口"
        lines += [
            f"### {s['qid']} — {s['names'].get('zh', '?')} / {s['names'].get('en', '?')}",
            "",
            f"- 状态：`{s['baselineStatus']}`；注：{s['note'] or '—'}",
            f"- sitelink：en=`{s['sitelinks']['enwiki']['title']}`，zh=`{s['sitelinks']['zhwiki']['title']}`，"
            f"ja=`{s['sitelinks']['jawiki']['title']}`（`{s['sitelinks']['jawiki']['status']}`）；"
            f"Wikidata 修订号={s['sitelinks']['enwiki']['revision'] or '缺口'}（旧快照，与下方 live 分列）",
            f"- live 已验证 wikitext：{live_text}",
            f"- state 缓存（生成所用修订）：{state_text}",
            f"- 导语原文：zh {s['lead']['zh']['paragraphCount']} 段 / en {s['lead']['en']['paragraphCount']} 段 / "
            f"ja `{s['lead']['ja']['status']}`；来源 `public/overviews/{RELEASE}/{s['qid']}.json`",
            f"- Infobox 原始字段：zh {s['infobox']['zh']['fieldCount']} 项 / en {s['infobox']['en']['fieldCount']} 项 / "
            f"ja `{s['infobox']['ja']['status']}`；来源 `public/data/{RELEASE}/universities/{s['qid']}.json`",
            f"- 锚点词（跨语须保留）：zh={s['requiredTokens']['zh']}；en={s['requiredTokens']['en']}；ja={s['requiredTokens']['ja'] or '缺口'}",
            f"- 官网：{web_text}",
            "",
            "  可核实关键字段（值直接取自缓存原文）：",
            "",
            "  | key | en | zh |",
            "  | --- | --- | --- |",
        ]
        for f in s["keyFacts"]:
            ev = f["values"].get("en", {}).get("value", "—")
            zv = f["values"].get("zh", {}).get("value", "—")
            ev = str(ev).replace("\n", " / ")[:60]
            zv = str(zv).replace("\n", " / ")[:60]
            lines.append(f"  | `{f['key']}` | {ev} | {zv} |")
        lines += ["", "  旧版丢失 / 残缺实例：", ""]
        if s["oldVersionLost"]:
            for o in s["oldVersionLost"]:
                lines.append(f"  - [{o['locale']}.{o['key']}] {o['issue']}；观察值：`{o['observed'][:80]}`；处置：{o['resolution']}；来源：{o['source']}")
        else:
            lines.append("  - 本轮缓存未标注。")
        lines += ["", "  易错边界：", ""]
        for b in s["boundaries"]:
            lines.append(f"  - [{b['type']}/{b['key']}/{b['severity']}] {b['detail']} 来源：{b['source']}")
        lines += ["", "  live 原文片段与字段对照（227 live，sha256 已校验）：", ""]
        if s.get("liveSources"):
            for src in s["liveSources"]:
                lines.append(
                    f"  - [{src['language']}] title=`{src['title']}`，revision={src['revisionId']}，"
                    f"sha256={src['bodySha256']}（已校验={src['shaVerified']}），路径 `{src['cachePath']}`"
                )
                lines.append(f"    导语片段：{src['leadExcerpt'][:320]}")
                if src["keyParentheticals"]:
                    lines.append(f"    关键括注：{src['keyParentheticals']}")
                lines.append(f"    括注检查：{src.get('parentheticalIssues') or '通过'}")
                lines.append(f"    Infobox 原始字段：{len(src['infoboxFields'])} 项（全文见 baseline.json liveSources）")
        else:
            lines.append("  - 该缓存无 live wikitext。")
        if s.get("liveFieldComparison"):
            lines.append("    字段对照（live vs 旧缓存）：")
            for c in s["liveFieldComparison"][:12]:
                lines.append(
                    f"    - {c['key']}[{c['language']}] live `{c['liveKey']}={c['liveValue'][:50]}`；"
                    f"旧缓存 en=`{str(c['cachedEn'])[:40]}` / zh=`{str(c['cachedZh'])[:40]}`"
                )
        if s.get("currentRevisionFieldNumbers"):
            lines.append(f"    当前修订字段证据数值：{s['currentRevisionFieldNumbers'][:40]}")
        if s.get("snapshotCurrentConflicts"):
            lines.append("    旧快照 vs 当前修订冲突（待核，不自动放行）：")
            for c in s["snapshotCurrentConflicts"][:10]:
                lines.append(
                    f"    - {c['key']}[{c['language']}] 旧 `{c['oldValue'][:50]}` / "
                    f"live `{c['liveValue'][:50]}` @ rev {c['revisionId']}"
                )
        lines += [""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def write_lead_table(path: str, baseline: dict) -> None:
    """Human-readable 20-row leadExcerpt table with original sentences and parentheticals."""
    def esc(text: str) -> str:
        return str(text or "").replace("|", "\\|").replace("\n", " ")

    lines = [
        "# 20 份 live wikitext 导语对照表（事项 138）",
        "",
        "逐条来自 227 live 已验证 wikitext（sha256 校验 True），离线解析正文引导段后的完整首句（含主语），",
        "关键括注取自同一引导段。原文全文见 `inputs/live_wikitext.jsonl`；机器可读字段见 `baseline.json` 的 `liveSources`。",
        "",
        "| QID | 语言 | revision | body_sha256 | 导语原句（含主语） | 关键括注 | 括注检查 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in baseline["schools"]:
        for src in s["liveSources"]:
            parens = "；".join(src.get("keyParentheticals", [])) or "—"
            issues = "；".join(src.get("parentheticalIssues", [])) or "通过"
            lines.append(
                f"| {s['qid']} | {src['language']} | {src['revisionId']} | "
                f"`{src['bodySha256'][:16]}…` | {esc(src['leadExcerpt'])} | {esc(parens)} | {esc(issues)} |"
            )
    lines += [
        "",
        "## 数值证据口径（事项 138）",
        "",
        "- `allowedNumbers`：旧快照（overviews/content/catalog profile）数值。",
        "- `currentRevisionFieldNumbers`：当前修订 live infobox 字段数值（逐字段去引用/模板/URL 后提取）。",
        "- `numberEvidenceByKey`：按字段语义隔离的数值证据；`foundingYears` 为建校年，`statisticalYears` 为统计年份，不得互证。",
        "- descriptionMd 用旧快照+当前字段并集判定；infobox valueMd 只用同字段证据，跨语义数字（如 1636 当人数、2023 当建校年）判错。",
        "- 旧快照与当前修订数值冲突写入 `snapshotCurrentConflicts`，Checker 报 `FACT.snapshot_conflict` 待核，不判错也不自动放行。",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())

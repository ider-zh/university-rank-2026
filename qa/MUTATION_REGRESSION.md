# 事项 152 四类语义变异复现与修复

仅改英文档案的内存副本；backend 产物只读。命令：
`python -B -X utf8 qa/selftest/mutation_regression.py`

| 变异 | QID | 结果 |
| --- | --- | --- |
| ETH budget 总额/外部资金整组互换 | Q11942 | 原始 ERROR=0；变异后 ['FACT.money_role_mismatch'] |
| ETH budget 合法同值改写 | Q11942 | ERROR=0（应为 0） |
| 哥廷根 科研人员 3,941 与教授 515 对调 | Q152838 | 原始 ERROR=0；变异后 ['FACT.role_number_mismatch', 'FACT.role_number_mismatch'] |
| 哥廷根 excluding professors → including professors | Q152838 | 变异后 ['FACT.inclusion_mismatch'] |
| 哥廷根 合法同义改写（without professors） | Q152838 | ERROR=0（应为 0） |
| 北大 after 1949 → after 1948 | Q16952 | 原始 ERROR=0；变异后 ['FACT.era_anchor_mismatch'] |
| 北大 after 1949 → after 1987 | Q16952 | 原始 ERROR=0；变异后 ['FACT.era_anchor_mismatch'] |
| 北大 合法同义改写（since 1949） | Q16952 | ERROR=0（应为 0） |

修复要点：金额按角色有序比对（总额/外部资金）；人员按角色（科研/教授）与包含排除限定词比对；时间锚点年份按基准 `eraAnchors` 校验；合法同值/同义改写仍为 0 ERROR。
回归测试见 `qa/tests/test_real_three.py`（另含 probe 12 反例与 77 项单测）。

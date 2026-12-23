# 事项 101 北邮 211 独立补证

基线 40048ef，31 校 93 条。此次只检查原批次已绑定的修订，单独输出候选，不替换原始 Agent 结果，不写入生产。

原来命中的两句为 mention。中文校史另有一条直接以全名为主语的入选句，字符偏移 4934，见 [中文修订 94519939](https://zh.wikipedia.org/w/index.php?oldid=94519939)。用既有快照和 decide 判定后，北邮 211 的 supported 不变，证据从 single_source 变为 dual_source。985 优势学科创新平台不据此推定 985 入选。92 条未变。1998 只作叙述证据，不填写结构化起止时期。

在 227 已封存 pilot-v1/run/cache/wikipedia/zh 缓存中，选择 Q4881210、revision_id 94519939 的单份 JSON，经标准输入按 UTF-8 传入以下命令。工作目录为 wiki-extract，比较解析后的输出与 reports/bupt-211-review.json。

    python -B -m pilot.bupt_review

脚本对照原文摘要、页面、修订、位置和整句，校验 93 条基线，复用原判定器。该补证是人工定位的特定修订复核，不代表自动召回已修复。后续应在原语料内测试通用校史分句召回与否定、他校、平台反例。

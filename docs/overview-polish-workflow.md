# 全量中文简介检查与润色

中文详述根据冻结的中文和英文百科资料生成。原始来源与每轮候选分开。编辑核对人名、括号、数字、年份和重复内容，程序校验结构、引用、标点及简体规范。独立审校逐段对照原文，明确退回才可修订，最多四对编辑与审校。每轮保留对应的来源、提示、候选和前一轮键。未结算时停止，按原键恢复。

按[内容处理](content-processing.md)准备索引、冻结资料和分区审批。227 在获准后使用 `npm run data:polish -- --prepare --limit 5`，查看 `reports/<release>/overview-polish/model-progress.json`。禁发并撤下回环设置后，使用相同参数追加 `--freeze <metadata.json>`，导出已核账的候选。

229 仅消费独立签核的 `polish` 批次。运行 `npm run data:polish -- --limit 5`，查看 `reports/<release>/overview-polish/progress.json`。核准材料写入 `archives/overview-polish/<release>/overview-polish-v1/confirmed/`。仅经另行授权、全部学校核验通过且目录版本未变时才可使用 `--publish`。部分样本仅供验收。

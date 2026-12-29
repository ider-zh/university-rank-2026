# 首屏简介与中文规范

学校首屏将校园图作为装饰背景，与校名、Logo、简介、官网链接合并。深色渐变遮罩保证文字可读，无图或加载失败时保留深绿色背景，图片署名和授权仍可访问。静态样例与通用详情页共用 `SchoolHeader`。

## 冻结输入与候选

双语首屏和[中文详述](overview-polish-workflow.md)分别使用 `content`、`polish` 分区。设置绝对路径 `UNIRANK_DATA_ROOT`，预置同版目录指针、名单、学校详情、百科摘录和原始来源审计。首屏取已有百科快照及信息框，核对学校、数字、引用字段、语言和格式。浏览器仅读取 `public/content/<release>/<QID>.json`。证据原文、用量和审核记录留在内部。

227 先按[共用索引说明](../README.md#227-共用模型索引)固定身份并封存旧键。只有获准的主机可显式设置 `UNIRANK_PUBLICATION_LIVE=1`，通过共用执行器运行 `npm run data:content -- --prepare --ids Q13371`。每轮核账后才可继续。遇到未决项，查看 `reports/<release>/content-jobs.json`，按原键核实结算并恢复，禁止另建键重派。旧缓存和旧审批记录只能阻止重复派发。回环模拟使用独立临时索引。

关闭派发并撤下正式和回环开关后，沿用相同参数加 `--freeze <metadata.json>`，元数据包含 `commit`、`created`、`upstream`、`version`、`first`、`last`、`withdrawal`。仅核账完成的非模拟记录进入 `exchange/outgoing/<batch>`。传输、独立签核和启用各自执行。

## 只读签核与消费

229 使用已初始化的接收分区和 `exchange/incoming/<batch>`，不设置模型、回环、网关和账本配置。独立审批方核验批摘要、来源、实际核账与撤回水位后，将 `private/publication/approvals/{content,polish}.json` 的原字节 SHA-256 分别固定为 `UNIRANK_PUBLICATION_CONTENT_APPROVAL` 与 `UNIRANK_PUBLICATION_POLISH_APPROVAL`。决策含 `batch`、`release`、`epoch`、`withdrawal`、`model`、`partition`、`review: approved`、`origin`。已核账投影用 `settled`，仅独立冻结的旧发布材料可用 `archive`。收件回执不能替代签核。

运行 `npm run data:content -- --ids Q13371`。核准批次还须覆盖同版已存在的首屏条目。缺签核、来源不匹配或水位不符时停止。完整离线校验使用 `npm run data:validate -- <隔离数据目录>`。

## 简体中文

使用 OpenCC `t → cn` 在预处理时规范展示文本，不在浏览器加载字典。学校名、简介、信息卡、校友姓名与图片展示署名统一简体；URL、资源路径、标识符、分数和原始审计资料不改写。英文内容不做翻译。

```sh
# 现有数据转换：复制到暂存版本，转换、刷新哈希、校验后切换指针
npm run data:simplify
```

学校 / 样例导出、媒体采集和模型输出均已接入同一转换器。`data:validate` 检查展示 JSON 不再含可转换的繁体文本。2026-09-13 首次转换修改 731 份 JSON，发布 `catalog-20260913T021738Z` 和 `sample-20260913T021738Z`；此前数据保存在 `archives/`，可以恢复。

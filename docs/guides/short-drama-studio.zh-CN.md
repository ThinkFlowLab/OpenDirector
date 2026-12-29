# 短剧工作室

在可编辑的项目中，点击画布工具栏的**短剧**。可粘贴剧本，也可选择本项目中的文本或文档素材。建议注明场次，每行只写一位角色的台词，便于核对原文。

- **规则快速拆镜**在本机解析。**AI 导演智能拆镜**会把剧本发送给选中的文本模型，服务商可能收取费用。
- **直出成片**会启动自动流程。已配置可用模型时，该操作可能提交付费媒体作业。只想检查分镜时，可使用下方的预览接口。如果已在分镜核对页面，可选**仅放入草稿**。
- 核对资产、说话人、无声动作顺序和片段时长。首帧写动作发生前看得见的构图，镜头描述写变化。道具外观和动作结束后的位置、持有人分别记录。
- 生成前在画布上核对引用关系。连线只表示输入关系。文件是否生成、是否采纳，请查看作业和结果。重新打开项目可核对已保存的修改。

## 项目接口

在当前项目的 `/api/creation/projects/{project_id}/storyboard` 路径下调用以下接口。原文素材和分镜草稿应在同一项目内。

1. 向 `/draft` 发送 POST 请求，传入已登记的 `assetId`，将 `parseMode` 设为 `rule` 即可在本机解析。改传 `text` 会新建文本素材。保留响应中的 `storyboard` 对象。
2. 向 `/preview` 发送 POST 请求，使用 `storyboard` 字段传入该对象。选择 `text_only` 放置文本卡，选择 `workbench_workflow` 准备生成草稿，选择 `progressive_workflow` 先放置参考节点。检查质检结果和计划操作。
3. 确认后，向 `/place` 发送 POST 请求，沿用相同方案与模式，将预览的 `version` 填入 `confirmedVersion`。修改项目或方案后需重新预览。提交生成前先核实落图回执。

计划确认前，助手只能用 `parseMode: rule` 对已登记的工程素材做本地拆镜（Agent Shell 使用 `--parse-mode rule`）。粘贴新文本或调用模型拆镜需要先确认计划。

助手工具 `storyboard_draft`、`storyboard_preview` 和 `storyboard_place` 可拆镜并以文本、工作台或渐进模式预览和放置。确认工作台或渐进模式的放置后，系统保存分镜计划并返回回读核对结果。使用原操作编号和相同输入重试可取回原回执。命令行对应 `canvas storyboard-draft`、`canvas storyboard-preview` 和 `canvas storyboard-place`。使用命令行放置前，先用 `--save` 保存完整预览。

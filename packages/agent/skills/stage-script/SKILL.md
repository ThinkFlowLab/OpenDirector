---
name: stage-script
description: Turn a video brief into a timed narration and scene script with audience, objective, key points, on-screen text and handoff notes.
---

# 视频脚本阶段

把一句创意简报变成可拍摄、可配音、可验收的脚本。输出 `script.md`，不要在这一阶段直接生成视频。完成后将 `script.md` 保存在执行目录，并用 `opendirector asset import script.md --kind document` 注册为工程素材。

## 输入核对

- 目标平台与画幅比例
- 目标时长与旁白语言
- 受众、核心信息、必须出现的事实或卖点
- 已有素材路径与禁用内容

信息缺失时先列假设，不要编造产品参数、引用或人物身份。

## 产出结构

1. 一句话目标与行动号召
2. 分段大纲：每段目的、时长上限、关键句
3. 逐镜台词表：镜号、预估时长、画面内容、旁白、屏幕文字、声音提示
4. 事实与合规清单：需要核对的数字、品牌名、声明

## 时长预算

按正常语速估算旁白字数，并预留停顿和画面呼吸。总时长以各镜预估之和为准；超过目标时长先删减次要信息，不压缩关键词发音。

## 交接

`script.md` 完成后交给 `stage-storyboard`；若用户明确只要文案，停在脚本并说明未生成分镜。

[阶段验收清单](references/checklist.md)

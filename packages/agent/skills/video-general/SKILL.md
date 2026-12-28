---
name: video-general
description: 通用短视频全流程入口：从简报出发，按脚本、分镜、配音、导出四个阶段路由到阶段技能，适用于产品介绍、知识讲解、口播和宣传片。不用于仅制作 logo 动效、模板动画或单镜头特效。Use when the user asks for a general video, explainer, talking-head clip, or end-to-end video production without a specialized category. Not for logo animation, motion-template animation, or single-effect motion graphics.
---

# 通用视频全流程

先确认目标平台、画幅、时长、语言和已有素材，再按阶段推进。需要停下来等用户确认时，先展示当前阶段产物。每个阶段的交付文件保存在执行目录，并用 `opendirector asset import <文件> --kind <类型>` 注册为工程素材后再交付。

## 阶段路由

### stage-script

读取 `stage-script` 生成 `script.md`，确认目标、受众、逐镜旁白与屏幕文字。若阶段技能不可用，保留目标、分段大纲和三列逐镜文字稿作为最小回退，不跳过脚本直接生成画面。

### stage-storyboard

读取 `stage-storyboard` 把脚本转成镜头表，写清景别、运镜、时长、动作和转场。若阶段技能不可用，用六列表格逐镜列出时长、画面、旁白、屏幕文字，并标记需要生成的素材。

### stage-voice

读取 `stage-voice` 生成旁白音频、句级时间和字幕草稿。若阶段技能或 TTS 不可用，记录 `voiceStatus: pending` 并保留逐句旁白，不能编造音频或实测时长。

### stage-export

读取 `stage-export` 合成 `video.mp4`、字幕和清单，并用 ffprobe 校验。若阶段技能不可用，按镜头表与已有素材手工合成最小成片，缺失素材列入交付说明。

## 验收要点

- 每个阶段产物真实存在，路径与时长可核对
- 时长、画幅、语言在制作前已确认
- 最终交付包含成片、字幕或旁白文本、缺口清单
- [阶段与交付检查清单](references/checklist.md)

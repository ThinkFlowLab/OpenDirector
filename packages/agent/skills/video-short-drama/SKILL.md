---
name: video-short-drama
description: 竖屏短剧全流程入口：以强钩子、人物连续性和集尾悬念组织脚本、分镜、配音与导出，适用于 60-180 秒单集短剧或连续剧情片段。Use when the user wants a vertical short drama, episodic story clip, or hook-driven narrative video.
---

# 竖屏短剧全流程

默认 9:16 竖屏，先确认单集时长、人物表、场景和已有角色图。开场三秒内给出冲突或悬念，结尾保留追更钩子。每个阶段的交付文件保存在执行目录，并用 `opendirector asset import <文件> --kind <类型>` 注册为工程素材后再交付。

## 阶段路由

### stage-script

读取 `stage-script` 编写单集脚本，首镜必须出现人物冲突或反转钩子，并维护人物名、关系与目标一致。若阶段技能不可用，至少写清钩子三拍、人物关系、场景目标和集尾悬念，不把长旁白堆到开场。

### stage-storyboard

读取 `stage-storyboard` 拆分镜，重点检查人物服装、轴线、视线方向和道具连续性。若阶段技能不可用，逐镜记录主体、景别、动作与台词，并把无法确认的角色图路径标成 `asset-pending`。

### stage-voice

读取 `stage-voice` 生成单轨旁白与台词音频，记录句级时间码。该阶段只提供通用配音，多角色独立配音需用户另行提供音色；若阶段技能不可用，保留角色台词表并标注未生成音频，不伪造角色声线或实测时长。

### stage-export

读取 `stage-export` 合成竖屏成片并烧录或外挂字幕，检查人物对白与画面是否同步。若阶段技能不可用，用已确认素材合成竖屏最小成片，字幕与缺失镜头在清单中逐项列出。

## 验收要点

- 开场钩子、人物连续性和集尾悬念均已落地
- 竖屏安全区未遮挡人物面部与字幕
- 多角色配音缺口如实标记，未用伪造音频冒充
- [阶段与交付检查清单](references/checklist.md)

---
name: stage-storyboard
description: Convert a script into a shot-by-shot storyboard with framing, camera motion, action beats, timing, on-screen text and asset handoff.
---

# 视频分镜阶段

把 `script.md` 转成可执行的镜头表 `storyboard.md`。只做分镜规划，不虚构已经生成的图片或视频文件。完成后将 `storyboard.md` 保存在执行目录，并用 `opendirector asset import storyboard.md --kind document` 注册为工程素材。

## 镜头表

每镜至少包含：镜号、时长、景别、机位与运镜、主体动作、画面文字、声音与转场。

## 连续性

- 人物外观、服装和道具保持一致
- 相邻镜头景别与机位有变化，避免连续同构图
- 屏幕文字留出安全边距，不遮挡主体
- 每镜动作控制在两个节拍内，并标注起止时间

## 素材映射

为每镜标明已有素材路径、需要生成的素材或纯文字占位；缺少图片时继续输出文字分镜，并明确标记 `asset-pending`。

## 交接

分镜通过验收后交给 `stage-voice` 与 `stage-export`；若配音时长变化，回写对应镜头的实际时长。

[阶段验收清单](references/checklist.md)

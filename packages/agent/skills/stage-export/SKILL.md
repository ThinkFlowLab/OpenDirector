---
name: stage-export
description: Assemble script, storyboard, voice and available media into a playable video with subtitles, export manifest and ffprobe verification.
---

# 视频导出阶段

把脚本、分镜、配音和可用素材合成为可播放成片，并输出 `video.mp4`、`subtitles.srt` 与 `export-manifest.json`。完成后将成片、字幕与清单保存在执行目录，并用 `opendirector asset import <文件> --kind <类型>` 注册为工程素材。

## 合成顺序

1. 核对镜头表、旁白音频和素材路径，缺失项先列出
2. 按分镜时长排列画面，保持画幅与帧率一致
3. 叠加字幕与屏幕文字，检查安全边距
4. 输出 H.264/AAC MP4；需要无声版本时另存
5. 用 ffprobe 核对时长、分辨率、帧率与音轨

## 验收与降级

打开成片抽查开头、中间和结尾；若缺少视频素材，只交付带占位画面的合成草案并记录缺口，不宣称完成最终成片。所有交付文件必须真实存在且可解析。

## 交接

交付成片、字幕和清单；清单记录输入来源、命令版本和未解决项。

[阶段验收清单](references/checklist.md)

---
name: stage-voice
description: Generate narration audio or an honest pending voice plan from the script, with per-line timing, subtitle cues and measured durations.
---

# 视频配音阶段

依据 `script.md` 的旁白生成配音文件或可执行旁白清单，输出 `voice/` 与 `voice-manifest.json`。完成后将音频与清单保存在执行目录，并用 `opendirector asset import <音频文件> --kind audio` 注册为工程素材。

## 流程

1. 逐句整理旁白，去掉括号提示，保留品牌名与数字读法
2. 按语言和角色选择可用 TTS 音色；用户指定音色时优先遵守
3. 每句输出独立音频，或输出单轨并记录句级时间码
4. 测量真实时长，写入 `voice-manifest.json`
5. 为导出阶段提供字幕文案与起止时间

## 诚实降级

没有可用 TTS 或用户未选择音色时，不伪造音频文件或时长；输出旁白文本、句序和 `voiceStatus: pending`，并在交付说明中列出缺口。

## 交接

交付音频文件、逐句时长和字幕草稿给 `stage-export`。

[阶段验收清单](references/checklist.md)

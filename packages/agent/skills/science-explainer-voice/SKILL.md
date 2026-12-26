---
name: science-explainer-voice
description: Create the character reference image first, then choose a matching voice, optimize pauses, generate per-line narration, and write measured durations back into the storyboard.
---

# 科普短片 · 阶段 1–2 定妆图与人物配音

## 阶段 1 · 定妆图（1 张，验收后才许批量）

- Seedream，`size: 2K`、`outputFormat: png`，**16:9 写进 prompt 正文**
- 提示词五要素：画风 + 角色逐件描述（含配饰固定位置）+ 站位（全身入镜占高 85%）+ 表情姿态 + 负向清单（无文字/无道具/无第二人物/不要纯白底/不要竖图）
- 验收：打开原图看，留白区够叠图表、全身没被裁
- **此图同时是配音选音色的依据**（阶段 2 第 1 步）

## 阶段 2 · 人物配音（四步，顺序不可调换；先配音，后拍视频）

1. **识形象**：读定妆图，提取人物特征（性别气质、年龄感、体型、Q 版/写实、角色身份如「鲸鱼女仆」），写成一句音色需求，如「年轻女性、温柔亲切、偏活泼的科普讲解声」
2. **选音色**：按形象需求选配音引擎与音色——
   - 首选 OpenDirector 内置 `seed-tts-2.0`：在画布建 kind=audio 的 generation 节点提交；要贴合角色可先用 `/api/voices` 上传与形象匹配的音色样本做克隆
   - 或用 edge-tts：按形象挑音色（如年轻活泼女声 zh-CN-XiaoxiaoNeural），语速参数写进分镜表
   - 选定后**先试一句试听**，形象与声音匹配才继续
3. **优断句**：把分镜表旁白文案按口播习惯重写停顿与断句——长句拆短、句间加气口、关键词前微停顿；**每句标注预计时长**
4. **生成**：按优化后的台词逐句生成，一句一文件（`seg-01.mp3…`）；**每句实测时长回写分镜表**，并派生镜长：

   **镜长 = 该镜配音实测时长 + 约 0.9 秒**（呼吸余量）；镜长须落在 9–13 秒区间，超出就调文案或拆镜，不许硬塞。例：语音 8.16s → 成片 9.0s；语音 12.05s → 成片 12.5s（八分作实测公式）。

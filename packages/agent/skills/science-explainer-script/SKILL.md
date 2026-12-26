---
name: science-explainer-script
description: Iterate a science explainer argument into a final story and coordinate-level storyboard with fixed columns, framing, action beats, and sound cues.
---

# 科普短片 · 阶段 0 文档定稿

## 阶段 0 · 文档迭代到定稿

产出两个文件，多版本迭代（八分作：剧本 4 版、分镜表 5 版）：

1. `story.md` 故事定稿：一句话论点 + 段落结构
2. `storyboard-v4.md` 分镜表终稿，表头固定：

   `| 镜号 | 成片时间 | 生成时长 | 景别/机位/运镜 | 画框与眼线 | 角色动作（最多 2 拍） | 后期动画 | 声音 |`

   - 画框与眼线精确到百分比：「下沿到膝；眼线 42%；人物中心横向 68%；手部锚点 x58% y55%」
   - 角色动作最多 2 拍，每拍给起止秒；动作是给视频模型的硬约束
   - 声音列写明该镜旁白文案、音效与转场（硬切/淡出）
   - 旁白文案即台词初稿；镜长在阶段 2 配音实测后回写（见下）
   - 执行锚点：景别阶梯（相邻镜不同档）、全片至多一次俯角、配饰连续性规则

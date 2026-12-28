---
name: video-ecommerce
description: 电商短视频全流程入口：基于真实商品卖点组织脚本、分镜、口播与导出，覆盖痛点、证据、优惠和行动号召，适用于商品展示、种草和投放素材。Use when the user asks for a product ad, ecommerce promo, shopping short video, or conversion-oriented product clip.
---

# 电商短视频全流程

先收集商品名称、真实参数、价格与优惠、目标人群、使用场景和合规限制。文案只使用用户提供或可核验的卖点，不虚构销量、功效或认证。每个阶段的交付文件保存在执行目录，并用 `opendirector asset import <文件> --kind <类型>` 注册为工程素材后再交付。

## 阶段路由

### stage-script

读取 `stage-script` 编写转化脚本，按痛点、商品卖点、使用证明、优惠和行动号召组织旁白与屏幕文字。若阶段技能不可用，保留商品事实表、五段式大纲和逐镜文案，缺少的价格或证明不自行补造。

### stage-storyboard

读取 `stage-storyboard` 输出镜头表，安排商品全景、细节特写、使用过程和结尾行动号召画面。通用阶段不掌握商品包装与规格图层，特写、包装露出和参数角标需要用户素材；若无阶段技能或素材缺失，用文字分镜记录待补镜头并标记 `asset-pending`。

### stage-voice

读取 `stage-voice` 生成口播音频与句级字幕，控制语速并给价格、优惠和行动号召留出重读时间。若阶段技能不可用，保留口播稿与屏幕文字，记录 `voiceStatus: pending`，不虚构试听结果或时长。

### stage-export

读取 `stage-export` 合成商品视频，核对画幅、字幕安全区、价格显示与音轨。若阶段技能不可用，用已有商品图和口播稿合成最小版本，缺少的素材和声明列入交付清单。

## 验收要点

- 商品事实、价格、优惠与行动号召与用户输入一致
- 无虚构功效、销量、认证或绝对化承诺
- 商品特写缺口与素材来源已标注
- [阶段与交付检查清单](references/checklist.md)

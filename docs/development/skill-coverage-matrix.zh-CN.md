# 技能覆盖矩阵

[English](skill-coverage-matrix.md)

本矩阵记录首批品类入口（`video-general`、`video-short-drama`、`video-ecommerce`）与共享阶段技能（`stage-script`、`stage-storyboard`、`stage-voice`、`stage-export`）的覆盖关系。状态取值为 `完整`、`降级`（可执行但有明确回退）、`未覆盖`、`不适用`。

动作技能与既有专用拆分入口（`screenplay`、`h3-*`、`seedance-*`、`happywan-edit`、`character-replacement*`、`science-explainer*`）不在本 3 × 4 矩阵内，另行跟踪。

| 品类入口 | 阶段 | 状态 | 评测用例证据 | Playbook 锚点 |
| --- | --- | --- | --- | --- |
| `video-general` | `stage-script` | 完整 | [`general-script-outline`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-script` |
| `video-general` | `stage-storyboard` | 完整 | [`general-storyboard-plan`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-storyboard` |
| `video-general` | `stage-voice` | 完整 | [`general-voice-narration`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-voice` |
| `video-general` | `stage-export` | 完整 | [`general-export-delivery`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-export` |
| `video-short-drama` | `stage-script` | 完整 | [`short-drama-script-hook`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-script` |
| `video-short-drama` | `stage-storyboard` | 完整 | [`short-drama-storyboard-continuity`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-storyboard` |
| `video-short-drama` | `stage-voice` | 降级 | [`short-drama-voice-narration`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-voice` |
| `video-short-drama` | `stage-export` | 完整 | [`short-drama-export-subtitles`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-export` |
| `video-ecommerce` | `stage-script` | 完整 | [`ecommerce-script-product`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-script` |
| `video-ecommerce` | `stage-storyboard` | 降级 | [`ecommerce-storyboard-shots`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-storyboard` |
| `video-ecommerce` | `stage-voice` | 完整 | [`ecommerce-voice-cta`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-voice` |
| `video-ecommerce` | `stage-export` | 完整 | [`ecommerce-export-delivery`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-export` |

## 降级说明

- `video-short-drama` + `stage-voice`：`stage-voice` 只生成单轨旁白、实测时间码和字幕草稿；多角色独立配音需要用户提供音色样本，playbook 保留角色台词表并标注缺失角色音频，不伪造配音。
- `video-ecommerce` + `stage-storyboard`：`stage-storyboard` 生成镜头表与通用商品全景、特写、使用和行动号召镜头；商品包装、定妆图和规格角标需要用户素材，playbook 对缺失镜头标记 `asset-pending`。

## 校验

`tests/python/assets/test_builtin_playbooks.py` 同时校验中英文版本：矩阵每格状态合法、12 个入口与阶段组合齐全，且每个 `完整` 或 `降级` 单元格引用的评测用例存在于对应入口的 `evals/evals.json`，引用的锚点标题存在于对应 `SKILL.md`。

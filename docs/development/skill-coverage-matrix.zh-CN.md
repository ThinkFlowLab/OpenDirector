# 技能覆盖矩阵

[English](skill-coverage-matrix.md)

本矩阵记录首批品类入口（`video-general`、`video-short-drama`、`video-ecommerce`）与共享阶段技能（`stage-script`、`stage-storyboard`、`stage-voice`、`stage-export`）的覆盖关系。状态取值为 `完整`（有通过的评测证据）、`降级`（可执行且有明确回退，并有通过的评测证据）、`未覆盖（待评测）`（入口内容与评测用例已定义、尚未验证评测结果）、`未覆盖`、`不适用`。只有对应格子的配对评测报告通过后，状态才从 `未覆盖（待评测）` 更新为 `完整` 或 `降级`。

动作技能与既有专用拆分入口（`screenplay`、`h3-*`、`seedance-*`、`happywan-edit`、`character-replacement*`、`science-explainer*`）不在本 3 × 4 矩阵内，另行跟踪。

| 品类入口 | 阶段 | 状态 | 评测用例证据 | Playbook 锚点 |
| --- | --- | --- | --- | --- |
| `video-general` | `stage-script` | 未覆盖（待评测） | [`general-script-outline`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-script` |
| `video-general` | `stage-storyboard` | 未覆盖（待评测） | [`general-storyboard-plan`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-storyboard` |
| `video-general` | `stage-voice` | 未覆盖（待评测） | [`general-voice-narration`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-voice` |
| `video-general` | `stage-export` | 未覆盖（待评测） | [`general-export-delivery`](../../packages/agent/skills/video-general/evals/evals.json) | `### stage-export` |
| `video-short-drama` | `stage-script` | 未覆盖（待评测） | [`short-drama-script-hook`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-script` |
| `video-short-drama` | `stage-storyboard` | 未覆盖（待评测） | [`short-drama-storyboard-continuity`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-storyboard` |
| `video-short-drama` | `stage-voice` | 未覆盖（待评测） | [`short-drama-voice-narration`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-voice` |
| `video-short-drama` | `stage-export` | 未覆盖（待评测） | [`short-drama-export-subtitles`](../../packages/agent/skills/video-short-drama/evals/evals.json) | `### stage-export` |
| `video-ecommerce` | `stage-script` | 未覆盖（待评测） | [`ecommerce-script-product`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-script` |
| `video-ecommerce` | `stage-storyboard` | 未覆盖（待评测） | [`ecommerce-storyboard-shots`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-storyboard` |
| `video-ecommerce` | `stage-voice` | 未覆盖（待评测） | [`ecommerce-voice-cta`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-voice` |
| `video-ecommerce` | `stage-export` | 未覆盖（待评测） | [`ecommerce-export-delivery`](../../packages/agent/skills/video-ecommerce/evals/evals.json) | `### stage-export` |

## 计划降级说明

- `video-short-drama` + `stage-voice`：计划中的降级行为是只生成单轨旁白、实测时间码和字幕草稿；多角色独立配音需要用户提供音色样本，playbook 保留角色台词表并标注缺失角色音频，不伪造配音。在评测通过前该格保持 `未覆盖（待评测）`。
- `video-ecommerce` + `stage-storyboard`：计划中的降级行为是生成镜头表与通用商品全景、特写、使用和行动号召镜头；商品包装、定妆图和规格角标需要用户素材，playbook 对缺失镜头标记 `asset-pending`。在评测通过前该格保持 `未覆盖（待评测）`。

## 校验

`tests/python/assets/test_builtin_playbooks.py` 同时校验中英文版本：矩阵每格状态合法、12 个入口与阶段组合齐全，且每个 `完整`、`降级` 或 `未覆盖（待评测）` 单元格引用的评测用例存在于对应入口的 `evals/evals.json`，引用的锚点标题存在于对应 `SKILL.md`。当前证据覆盖 playbook 内容、打包、选择器流程，以及一次 mock 模型 OpenCode 阶段加载和手动 Pi 读取；12 个格子的结果与降级行为尚未经过真实配对报告验证。

# Skill coverage matrix

[简体中文](skill-coverage-matrix.zh-CN.md)

This matrix tracks the first batch of category playbooks (`video-general`, `video-short-drama`, `video-ecommerce`) against the shared stage skills (`stage-script`, `stage-storyboard`, `stage-voice`, `stage-export`). Status values are `完整` (complete), `降级` (degraded but usable with explicit fallback), `未覆盖` (not covered), and `不适用` (not applicable).

Motion skills and existing specialized split playbooks (`screenplay`, `h3-*`, `seedance-*`, `happywan-edit`, `character-replacement*`, `science-explainer*`) are outside this 3 × 4 matrix and are tracked separately.

| Playbook | Stage | Status | Evidence eval case | Playbook anchor |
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

## Degraded cells

- `video-short-drama` + `stage-voice`: `stage-voice` produces single-track narration with measured timing and subtitle cues. Independent multi-character dubbing requires user-supplied voice samples; the playbook keeps the role dialogue table and marks missing character audio instead of fabricating it.
- `video-ecommerce` + `stage-storyboard`: `stage-storyboard` produces the shot table and generic product wide/detail/usage/CTA shots. Product packaging, packshots, and specification overlays require user-provided assets; the playbook records `asset-pending` for missing shots.

## Validation

`tests/python/assets/test_builtin_playbooks.py` validates both language versions: every cell in this matrix has a valid status, all 12 playbook/stage pairs are present, and each `完整` or `降级` cell points to an existing eval case in that playbook's `evals/evals.json` and an existing heading anchor in its `SKILL.md`.

# Skill coverage matrix

[简体中文](skill-coverage-matrix.zh-CN.md)

This matrix tracks the first batch of category playbooks (`video-general`, `video-short-drama`, `video-ecommerce`) against the shared stage skills (`stage-script`, `stage-storyboard`, `stage-voice`, `stage-export`). Status values are `完整` (complete and backed by passing evaluation evidence), `降级` (degraded but usable with explicit fallback and backed by passing evaluation evidence), `未覆盖（待评测）` (playbook content and eval case defined, evaluation not yet verified), `未覆盖` (not covered), and `不适用` (not applicable). A cell moves from `未覆盖（待评测）` to `完整` or `降级` only after its paired evaluation report passes.

Motion skills and existing specialized split playbooks (`screenplay`, `h3-*`, `seedance-*`, `happywan-edit`, `character-replacement*`, `science-explainer*`) are outside this 3 × 4 matrix and are tracked separately.

| Playbook | Stage | Status | Evidence eval case | Playbook anchor |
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

## Planned fallback cells

- `video-short-drama` + `stage-voice`: intended degraded behavior is single-track narration with measured timing and subtitle cues. Independent multi-character dubbing requires user-supplied voice samples; the playbook keeps the role dialogue table and marks missing character audio instead of fabricating it. This cell remains `未覆盖（待评测）` until its evaluation passes.
- `video-ecommerce` + `stage-storyboard`: intended degraded behavior is the shot table and generic product wide/detail/usage/CTA shots. Product packaging, packshots, and specification overlays require user-provided assets; the playbook records `asset-pending` for missing shots. This cell remains `未覆盖（待评测）` until its evaluation passes.

## Validation

`tests/python/assets/test_builtin_playbooks.py` validates both language versions: every cell in this matrix has a valid status, all 12 playbook/stage pairs are present, and each `完整`, `降级`, or `未覆盖（待评测）` cell points to an existing eval case in that playbook's `evals/evals.json` and an existing heading anchor in its `SKILL.md`. Current evidence covers playbook content, packaging, picker flow, and a mock-model OpenCode stage load plus manual Pi read; outcomes and fallback behavior across the 12 cells are not yet verified by real paired reports.

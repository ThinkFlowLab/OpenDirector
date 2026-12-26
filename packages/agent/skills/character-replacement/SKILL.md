---
name: character-replacement
description: Plan MiniMax-H3 character replacement, write per-segment Ref2VA prompts and build editable OpenDirector Pipeline groups or configure reusable H3-04 ComfyUI workflows for generation and review.
---

# Character Replacement

Make character replacement easy to use: the user supplies source media and a replacement request; the agent derives the segment plan, prompts and workflow parameters. Keep the input boundary as original images, source video and explicit prompts. Work only on the requested deliverable; planning or prompt edits do not start generation, restart services or introduce preprocessing.

Stage skills (dependency packages; load the ones needed for the requested scope):

- `character-replacement-segment`: 24-FPS inspection, source shots and people timelines, segment plan, frame coverage.
- `character-replacement-prompt`: source-person-to-picture mapping and per-segment Ref2VA prompts.
- `character-replacement-workflow`: new OpenDirector Pipeline groups and ComfyUI workflow configuration, execution and review.
- `character-replacement-resume`: resume or edit an existing published OpenDirector group in place.
- `character-replacement-delivery`: verify a Pipeline delivery after assembly.

For an existing OpenDirector group, use `character-replacement-resume` before any setup. 已有 OpenDirector 分组先按 `character-replacement-resume` 恢复或原地修改，跳过首次建图。

For new OpenDirector projects use `character-replacement-workflow` after steps 1 and 2. Only use the ComfyUI route for standalone work or an explicit ComfyUI request.

The workflow templates are on-demand resources; do not expect them as files in the skill directory. For a simple one-person edit without segmented continuation, load the H3-04 Character Replacement template with `opendirector skill read character-replacement assets/character-replacement.json`, confirm the returned digest matches the declared resource in `skill.json`, and save a task-local copy. For planned multi-segment work, load the Agentic Continuation template with `opendirector skill read character-replacement assets/character-replacement-continuation.json`; its example-specific settings must be recalculated for new footage.

1. Create a 24-FPS constant-frame-rate working copy of the source video before visual inspection, segmentation and frame-index calculations, unless the user explicitly requests another FPS. Preserve the original file and playback timing. Follow `character-replacement-segment` first. Use a vision-capable model to inspect the source video, establish shot boundaries and track when each selected person appears, interacts, becomes occluded and leaves. Produce the segment plan before writing new segment prompts.
2. Follow `character-replacement-prompt`, then write each segment's prompt from its inspected action and explicit source-person-to-picture mappings.
3. ComfyUI only. For a single-person, single-segment edit, configure the loaded simple workflow. For segmented or multi-person work, configure a task-specific copy of the loaded H3-04 Agentic Continuation workflow, reusing Global Control, existing nodes and one shared segment-subgraph definition. Follow `character-replacement-workflow` for configuration, execution and review.
4. ComfyUI only. When generation is requested, submit the executable graph through ComfyUI, monitor results, inspect segment previews and deliver the assembled video with remaining quality defects. Verify assembled OpenDirector deliveries with `character-replacement-delivery`.

Prompt-format dependency: read the official [MiniMax H3 prompt-writing skill](https://github.com/MiniMax-AI/MiniMax-H3/tree/main/skills/h3-prompt-writing). It can be read directly from the repository; local installation is optional. Before ComfyUI execution, establish the ComfyUI URL, installed node availability, effective Omni deployment settings and task output directory as described in `character-replacement-workflow`.

Resolve repository-relative references from this skill directory after resolving any global skill symlink, not from the agent's current working directory.

ComfyUI execution boundary: agent → ComfyUI execution API → existing vLLM-Omni nodes → vLLM-Omni video API. The nodes own model requests; the agent does not bypass ComfyUI with a separate generation client.

For a prompt-only correction to an existing segment, inspect its relevant footage and existing plan; revise the plan only if the observed defect exposes an incorrect boundary or mapping. Do not invent a new segmentation for every wording edit.

Preserve the user's model, resolution, FPS and fixed seed unless asked to change them. Report written plans and prompts separately from generation and visual acceptance. Keep Markdown paragraphs on single source lines and usage notes brief.

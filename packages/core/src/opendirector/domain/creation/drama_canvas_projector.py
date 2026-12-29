"""Stage 4b · Canonical Canvas Projection & Diff.

Projects Stage 1..4 domain objects (`Storyboard` -> `ClipPlan[]` -> 3-Part Prompts)
onto OpenDirector Canvas batch operations with:
- Direct target `aspectRatio` inheritance on ALL character/scene/prop anchors
  (eliminating `16:9` character turnaround vs `9:16` video mismatch)
- Capability-driven Multi-Shot Clip packing in `progressive_workflow` (with automatic
  1-shot degradation on short-clip models and per-shot honoring of `unpacked_shot_keys`)
- Reference edges wired strictly ONLY to entities participating in each clip
"""
from __future__ import annotations

from collections.abc import Set as AbstractSet
import math
import re
from typing import Literal
from uuid import UUID, uuid5

from ..input_rules import input_rules
from .base import Point, digest
from .canvas import (
    AudioCanvasItem,
    EditorBinding,
    EditorRef,
    GenerationBinding,
    GenerationSpecRef,
    GroupCanvasItem,
    ImageCanvasItem,
    MaterialBinding,
    SubjectCanvasItem,
    TextCanvasItem,
    VideoCanvasItem,
)
from .commands import MAX_BATCH_OPERATIONS, BatchPayload
from .drama_continuity import prop_continuity
from .drama_clip_planner import (
    ClipPlan,
    extract_video_capability_profile,
    is_direct_reference_video_rules,
    plan_capability_clips,
)
from .drama_diagnostics import run_l5_gate_checklist
from .drama_prompt_compiler import compile_clip_prompts, compile_shot_prompts
from .drama_registry import (
    DRAMA_CREATION_COPY,
    DramaAssetSpec,
    DramaStyleSpec,
    StoryboardMode,
    compute_compile_clip_duration_ms,
    compute_storyboard_blast_radius,
    format_mm_ss,
    infer_drama_locale,
    reconcile_clip_anchors,
    resolve_anchor_aspect_ratio,
    resolve_live_l2_revisions,
    sanitize_clean_room_prompt,
    select_core_canvas_anchor_keys,
)
from .drama_script import (
    Citation,
    Shot,
    ShotChange,
    Storyboard,
    StoryboardRevision,
    check_storyboard_dialogue_timing,
    effective_shot_key,
    extract_shot_dialogue,
    storyboard_clip_bounds_ms,
    storyboard_error,
    timed,
)
from .editors import SubjectData, SubjectDocument, SubjectSpeechVoice
from .generation import (
    AudioGenerationSpec,
    AudioParameters,
    FollowingReference,
    FollowingSource,
    ImageGenerationSpec,
    ImageParameters,
    PinnedReference,
    VideoGenerationSpec,
    VideoParameters,
    VoiceSelection,
)
from .project import ProjectSnapshot
from .run_layout import _footprint, _positioned, _visible_children, layout_storyboard, storyboard_parts
from .validation import BatchPreview, ContractError

STORYBOARD_CLUSTER_HORIZONTAL_GAP = 1200.0

_DIALOGUE_TAG_RE = re.compile(r'^(?:对白|台词|旁白|独白|Dialogue|Line|Speech)\s*[:：]\s*(.+)$', re.IGNORECASE)
_META_PREFIX_RE = re.compile(
    r'^(?:镜号|景别|机位|运镜|画面|动作|环境|场景|道具|音效|声音|配乐|音乐|备注|时长|出处|'
    r'大特写|特写|近景|中近景|中景|中远景|全景|远景|大远景|空镜|主观镜头|主观视角|俯拍|仰拍|平视|推镜|拉镜|摇镜|移镜|跟拍|'
    r'Shot|Camera|Visual|Picture|Action|Scene|Location|Prop|Props|Sound|SFX|BGM|Audio|Note|Duration|Source|'
    r'Close-up|Close up|Extreme close-up|Medium shot|Wide shot|Establishing shot|CU|ECU|MCU|MS|MLS|WS|EWS|POV)\s*[:：]',
    re.IGNORECASE,
)
_SPEAKER_LINE_RE = re.compile(r'^([^:：（()）【\[<>#*\x60]{1,32}?)(?:\s*[（(][^()（）]{1,40}[）)])?\s*[:：]\s*(.+)$')


def _compose_prompt(*parts: str | None, locale: str) -> str:
    separator = '; ' if locale == 'en-US' else '；'
    text = separator.join(part.strip() for part in parts if part and part.strip())
    return re.sub(r'(?<=[。！？.!?；;])\s*[；;]\s*', ' ' if locale == 'en-US' else '', text)


def _adapt_image_aspect_ratio(target_ratio: str, image_rules: dict | None) -> str | None:
    return resolve_anchor_aspect_ratio(target_ratio, image_rules)


def _max_image_references(image_rules: dict | None) -> int | None:
    if image_rules is None:
        return None
    allowed = image_rules.get('allowedKinds') or ()
    if 'image' not in allowed:
        return 0
    return max(0, int(image_rules.get('maxImages', 0)))


def is_direct_reference_video_model(
    video_rules: dict | None,
    video_model_config: dict | None = None,
) -> bool:
    _ = video_model_config
    return is_direct_reference_video_rules(video_rules)


def resolve_video_shot_frame_binding(
    video_rules: dict | None,
) -> tuple[Literal['first_frame', 'reference'], Literal['first_frame', 'reference']]:
    if is_direct_reference_video_rules(video_rules):
        return 'reference', 'reference'
    return 'first_frame', 'first_frame'


def resolve_default_video_resolution(
    video_rules: dict | None,
    *,
    video_mode: str = 'first_frame',
    has_image_refs: bool = True,
) -> str:
    """Resolve `videoCapabilities.defaultResolution` generically when explicitly permitted by `outputResolutions` / `referenceImageResolutions`."""
    if not video_rules:
        return 'auto'
    allowed = (
        video_rules.get('referenceImageResolutions')
        if (video_mode == 'reference' and has_image_refs and video_rules.get('referenceImageResolutions') is not None)
        else video_rules.get('outputResolutions')
    ) or ()
    if not allowed:
        return 'auto'
    vcaps = video_rules.get('videoCapabilities')
    candidates = (
        vcaps.get('defaultResolution') if isinstance(vcaps, dict) else None,
        video_rules.get('defaultResolution'),
    )
    for cand in candidates:
        if isinstance(cand, str):
            cleaned = cand.strip()
            if cleaned in allowed and re.fullmatch(r'(?:auto|[A-Z0-9][A-Z0-9_.-]{0,23})', cleaned):
                return cleaned
    return 'auto'


def _adapt_video_parameters(
    target_ratio: str,
    requested_duration_s: float,
    video_rules: dict | None,
) -> tuple[str | None, float, bool, str]:
    eff_ratio: str | None = target_ratio
    eff_dur = requested_duration_s
    gen_audio = True
    duration_mode = 'per_shot_ceil_seconds'
    if not video_rules:
        return eff_ratio, eff_dur, gen_audio, duration_mode

    allowed_ratios = video_rules.get('aspectRatios') or ()
    if allowed_ratios and target_ratio not in allowed_ratios:
        numeric = [r for r in allowed_ratios if isinstance(r, str) and ':' in r]
        if numeric:
            tw, th = map(int, target_ratio.split(':'))
            target = tw / th
            eff_ratio = min(
                numeric,
                key=lambda r: abs(math.log((int(r.split(':')[0]) / int(r.split(':')[1])) / target)),
            )
        elif 'auto' in allowed_ratios:
            eff_ratio = None

    audio_opts = video_rules.get('generateAudioOptions')
    if isinstance(audio_opts, (list, tuple)) and audio_opts and True not in audio_opts:
        gen_audio = bool(audio_opts[0])

    vcaps = video_rules.get('videoCapabilities')
    if isinstance(vcaps, dict) and vcaps.get('outputs'):
        all_durs = sorted(
            {
                float(d)
                for out in vcaps['outputs']
                for d in (out.get('durations') or ())
                if isinstance(d, (int, float)) and d >= 1
            }
        )
        if all_durs:
            ge_durs = [d for d in all_durs if d >= requested_duration_s]
            eff_dur = ge_durs[0] if ge_durs else all_durs[-1]
            duration_mode = 'model_capability_aligned'

    return eff_ratio, eff_dur, gen_audio, duration_mode


def _canvas_right_edge(project: ProjectSnapshot) -> float:
    existing = _visible_children(
        item.model_dump(mode='json', include={'id', 'visible', 'parentId', 'position', 'width', 'height'})
        for item in project.canvasItems
    )
    edges = (_positioned(root, _footprint(root, existing)).right for root in existing[None])
    rightmost = max(edges, default=None)
    return 0.0 if rightmost is None else max(0.0, rightmost + STORYBOARD_CLUSTER_HORIZONTAL_GAP)


def _validate_workbench_batch(batch: BatchPreview) -> None:
    allowed = {'editor.create', 'canvas.show', 'canvas.createGeneration'}
    operations = batch.payload.operations
    if not operations or any(op.type not in allowed for op in operations):
        raise storyboard_error('storyboard_draft')
    has_group = False
    has_shot_node = False
    for op in operations:
        if op.type == 'editor.create':
            doc = op.payload.document
            if doc.projectId != batch.projectId or doc.kind != 'subject':
                raise storyboard_error('storyboard_draft')
        elif op.type == 'canvas.show':
            item = op.payload.item
            if item.projectId != batch.projectId or item.locked or not item.visible:
                raise storyboard_error('storyboard_draft')
            if isinstance(item, GroupCanvasItem):
                has_group = True
            elif isinstance(item, TextCanvasItem) and item.parentId is not None:
                has_shot_node = True
        elif op.type == 'canvas.createGeneration':
            spec = op.payload.spec
            item = op.payload.item
            if (
                spec.projectId != batch.projectId
                or item.projectId != batch.projectId
                or spec.currentResultId is not None
                or item.locked
                or not item.visible
            ):
                raise storyboard_error('storyboard_draft')
            if item.parentId is not None:
                has_shot_node = True
    if not has_group or not has_shot_node:
        raise storyboard_error('storyboard_draft')


def confirmed_storyboard(raw: str, version: UUID):
    batch = BatchPreview.model_validate_json(raw)
    fingerprint = digest(batch)
    if uuid5(batch.projectId, fingerprint) != version:
        raise storyboard_error('storyboard_draft')
    operations = batch.payload.operations
    if all(op.type == 'canvas.show' for op in operations):
        items = [op.payload.item for op in operations]
        storyboard_parts(items)
        for item in items:
            if item.projectId != batch.projectId or isinstance(item, TextCanvasItem) and (
                item.binding.role != 'empty' or not item.binding.manualText or item.binding.draftSpec
            ):
                raise storyboard_error('storyboard_draft')
    else:
        _validate_workbench_batch(batch)
    return batch.payload, fingerprint


def _compare_shot(original: TextCanvasItem, change: ShotChange, items, read_text):
    proposed = change.text
    row = dict(
        itemId=str(original.id),
        title=original.title,
        base=original.binding.manualText,
        proposed=proposed,
        status='unavailable',
    )
    item = items.get(original.id)
    if not isinstance(item, TextCanvasItem):
        return row
    chain = [item]
    while chain[-1].parentId:
        chain.append(items[chain[-1].parentId])
    if not all(node.visible for node in chain):
        return row
    binding = item.binding
    if binding.role == 'empty' and not binding.draftSpec:
        current = binding.manualText or ''
    elif binding.role == 'material' and binding.objectRef.kind == 'text':
        current = read_text(binding.objectRef.assetId)
        if current is None:
            return row
    else:
        return row
    if current == proposed:
        return None
    row.update(
        current=current,
        position=item.position.model_dump(),
        parentId=str(item.parentId) if item.parentId else None,
    )
    if any(node.locked for node in chain):
        row['status'] = 'locked'
    elif item.title != original.title or item.parentId != original.parentId:
        row['status'] = 'conflict'
    elif (binding != original.binding or change.resolvedRevision is not None) and (
        change.resolvedRevision != item.revision
    ):
        row.update(status='conflict', currentRevision=item.revision)
    else:
        row.update(status='review', expectedVersion=f'canvas_item:{item.id}:{item.revision}')
    return row


def storyboard_diff(project: ProjectSnapshot, payload: BatchPayload, revision: StoryboardRevision, read_text):
    shots = {
        op.payload.item.id: op.payload.item
        for op in payload.operations
        if op.type == 'canvas.show'
        and isinstance(op.payload.item, TextCanvasItem)
        and op.payload.item.parentId
    }
    if not shots or any(item.projectId != project.project.id for item in shots.values()):
        raise storyboard_error('storyboard_draft')
    proposals = {change.itemId: change for change in revision.changes}
    if len(proposals) != len(revision.changes) or not proposals.keys() <= shots.keys():
        raise storyboard_error('storyboard_revision')
    items = {item.id: item for item in project.canvasItems}
    changes = []
    for key, original in shots.items():
        if key not in proposals or proposals[key].text == original.binding.manualText:
            continue
        row = _compare_shot(original, proposals[key], items, read_text)
        if row is not None:
            changes.append(row)
    return dict(projectId=str(project.project.id), eventCursor=project.eventCursor, changes=changes)


def _format_placed_shot_text(
    row: Shot,
    manifest_by_key: dict[str, DramaAssetSpec],
    copy: dict[str, str],
) -> str:
    if row.dialogue is None:
        return row.text.strip()
    non_dialogue_lines: list[str] = []
    for raw in row.text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _DIALOGUE_TAG_RE.match(line):
            continue
        if not _META_PREFIX_RE.match(line) and not line.startswith(('△', '▲', '【', '[')):
            if _SPEAKER_LINE_RE.match(line):
                continue
        non_dialogue_lines.append(line)

    if not non_dialogue_lines:
        vis = (row.visualPrompt or '').strip()
        if vis:
            non_dialogue_lines.append(copy['visual_prefix'].format(value=vis))
        if row.soundCue and row.soundCue.strip():
            non_dialogue_lines.append(copy['sound_prefix'].format(value=row.soundCue.strip()))

    spoken = row.dialogue.strip()
    if spoken:
        if '\n' in spoken and any(_SPEAKER_LINE_RE.match(ln.strip()) for ln in spoken.splitlines() if ln.strip()):
            non_dialogue_lines.extend(ln.strip() for ln in spoken.splitlines() if ln.strip())
        else:
            sp_name = manifest_by_key[row.speakerKey].name if (row.speakerKey and row.speakerKey in manifest_by_key) else ''
            if sp_name:
                non_dialogue_lines.append(f"{sp_name}{copy['speaker_sep']}{spoken}")
            else:
                non_dialogue_lines.append(copy['dialogue_prefix'].format(value=spoken))

    return '\n'.join(non_dialogue_lines).strip() or (row.visualPrompt or row.number)


def extract_placement_metadata(payload: BatchPayload) -> dict:
    """Deterministically reconstruct mode, workflowId, assetPlacements, and shotPlacements from a committed BatchPayload."""
    ops = payload.operations
    if all(op.type == 'canvas.show' for op in ops):
        return {'mode': 'text_only'}

    workflow_id: str | None = None
    items_by_id: dict[UUID, object] = {}
    specs_by_id: dict[UUID, object] = {}

    for op in ops:
        if op.type == 'canvas.show':
            items_by_id[op.payload.item.id] = op.payload.item
        elif op.type == 'canvas.createGeneration':
            items_by_id[op.payload.item.id] = op.payload.item
            specs_by_id[op.payload.spec.id] = op.payload.spec

    def _tag_map(tags: tuple[str, ...]) -> dict[str, str]:
        out: dict[str, str] = {}
        for t in tags:
            if ':' in t:
                k, _, v = t.partition(':')
                out[k] = v
        return out

    assets_by_key: dict[str, dict] = {}
    shots_by_order: dict[int, dict] = {}
    group_index_by_id: dict[UUID, int] = {}
    detected_mode = 'workbench_workflow'

    for item in items_by_id.values():
        tmap = _tag_map(getattr(item, 'tags', ()))
        if not workflow_id and tmap.get('drama'):
            workflow_id = tmap['drama']
        if tmap.get('drama-mode') in {'workbench_workflow', 'progressive_workflow'}:
            detected_mode = tmap['drama-mode']
        role = tmap.get('drama-role')
        if role == 'scene-group':
            sc_raw = tmap.get('drama-scene', '01')
            group_index_by_id[item.id] = int(sc_raw) if sc_raw.isdigit() else len(group_index_by_id) + 1
        elif role in {'subject', 'character-anchor', 'scene', 'prop'}:
            akey = tmap.get('drama-asset')
            if not akey:
                continue
            rec = assets_by_key.setdefault(
                akey,
                {
                    'key': akey,
                    'kind': 'character' if role in {'subject', 'character-anchor'} else role,
                    'name': item.title.split(' · ')[0].strip(),
                    'subjectItemId': None,
                    'referenceItemId': None,
                    'anchorImageItemId': None,
                    'preset': 'none',
                },
            )
            if role == 'subject':
                rec['name'] = item.title
                rec['subjectItemId'] = str(item.id)
                if rec['referenceItemId'] is None:
                    rec['referenceItemId'] = str(item.id)
            else:
                if role != 'character-anchor':
                    rec['name'] = item.title
                rec['referenceItemId'] = str(item.id)
                rec['anchorImageItemId'] = str(item.id)
                if getattr(item.binding, 'role', None) == 'generation':
                    sp = specs_by_id.get(item.binding.objectRef.id)
                    if sp is not None and hasattr(sp.parameters, 'preset'):
                        rec['preset'] = sp.parameters.preset
        elif role in {'shot-text', 'shot-image', 'shot-video', 'shot-audio'}:
            ord_raw = tmap.get('drama-order', '0')
            idx = int(ord_raw) if ord_raw.isdigit() else len(shots_by_order) + 1
            skey = tmap.get('drama-shot', f'shot_{idx:03d}')
            dur_raw = tmap.get('drama-duration-ms', '4000')
            dur_ms = int(dur_raw) if dur_raw.isdigit() else 4000
            sub_keys = [s for s in tmap.get('drama-subshots', '').split(',') if s] or [skey]
            sub_nums = [s for s in tmap.get('drama-subshot-nums', '').split(',') if s]
            srec = shots_by_order.setdefault(
                idx,
                {
                    'shotIndex': idx,
                    'sceneIndex': group_index_by_id.get(item.parentId, 1),
                    'sceneGroupId': str(item.parentId) if item.parentId else None,
                    'shotNumber': item.title.split(' · ')[0].strip(),
                    'shotKey': skey,
                    'subShotKeys': sub_keys,
                    'subShotNumbers': sub_nums,
                    'isPackedMultiShot': len(sub_keys) > 1,
                    'durationMs': dur_ms,
                    'dialogue': None,
                    'textItemId': None,
                    'imageItemId': None,
                    'videoItemId': None,
                    'audioItemId': None,
                    'position': item.position.model_dump(),
                },
            )
            if role == 'shot-text':
                srec['shotNumber'] = item.title.split(' · ')[0].strip()
                srec['textItemId'] = str(item.id)
                srec['position'] = item.position.model_dump()
                if tmap.get('drama-dialogue') != 'empty' and getattr(item.binding, 'manualText', None):
                    raw_lines = [
                        ln for ln in item.binding.manualText.splitlines() if not re.match(r'^\[\d+\]\s+\S+', ln.strip())
                    ]
                    if raw_lines:
                        synth = Shot(
                            number='01',
                            durationMs=1000,
                            text='\n'.join(raw_lines),
                            sources=(Citation(assetId=UUID(int=1), locator='L1'),),
                        )
                        srec['dialogue'] = extract_shot_dialogue(synth) or None
            elif role == 'shot-image':
                srec['imageItemId'] = str(item.id)
                if srec['textItemId'] is None:
                    srec['position'] = item.position.model_dump()
            elif role == 'shot-video':
                srec['videoItemId'] = str(item.id)
            elif role == 'shot-audio':
                srec['audioItemId'] = str(item.id)
                if getattr(item.binding, 'role', None) == 'generation':
                    sp = specs_by_id.get(item.binding.objectRef.id)
                    if sp is not None and sp.prompt:
                        srec['dialogue'] = sp.prompt

    return {
        'mode': detected_mode,
        'workflowId': workflow_id,
        'assetPlacements': list(assets_by_key.values()),
        'shotPlacements': [shots_by_order[k] for k in sorted(shots_by_order)],
    }


def _build_pinned_rev_tags(pinned_map: dict[str, int]) -> list[str]:
    if not pinned_map:
        return []
    prefix = 'drama-pinned-rev:'
    pinned_tags: list[str] = []
    cur_pairs: list[str] = []
    cur_len = len(prefix)
    for k, v in sorted(pinned_map.items()):
        entry = f'{str(k)[:48]}@{v}'
        sep_len = 1 if cur_pairs else 0
        if cur_pairs and cur_len + sep_len + len(entry) > 96:
            pinned_tags.append(prefix + ','.join(cur_pairs))
            cur_pairs = [entry]
            cur_len = len(prefix) + len(entry)
        else:
            cur_pairs.append(entry)
            cur_len += sep_len + len(entry)
    if cur_pairs:
        pinned_tags.append(prefix + ','.join(cur_pairs))
    return pinned_tags


def _prepare_workbench_storyboard(
    project: ProjectSnapshot,
    plan: Storyboard,
    shot: int | None = None,
    *,
    mode: Literal['workbench_workflow', 'progressive_workflow'] = 'workbench_workflow',
    image_model_config: dict | None = None,
    video_model_config: dict | None = None,
    speech_model_config: dict | None = None,
    unpacked_shot_keys: AbstractSet[str] = frozenset(),
    locale: str | None = None,
):
    image_rules = (
        input_rules(image_model_config)
        if image_model_config is not None and image_model_config.get('kind') == 'image'
        else None
    )
    video_rules = (
        input_rules(video_model_config)
        if video_model_config is not None and video_model_config.get('kind') == 'video'
        else None
    )
    speech_rules = (
        input_rules(speech_model_config)
        if speech_model_config is not None and speech_model_config.get('kind') == 'audio'
        else None
    )
    max_img_refs = _max_image_references(image_rules)
    content_locale = infer_drama_locale(
        plan.title,
        plan.overview,
        *(sc.title for sc in plan.scenes[:3]),
        *(sh.text for sc in plan.scenes[:2] for sh in sc.shots[:3]),
        fallback=locale,
    )
    copy = DRAMA_CREATION_COPY[content_locale]
    shots = [row for scene in plan.scenes for row in scene.shots]
    if shot is not None and not 1 <= shot <= len(shots):
        raise storyboard_error('storyboard_range')

    doc_assets = {a.id: a for a in project.assets if a.kind in ('file', 'text')}
    all_assets = {a.id: a for a in project.assets}
    canvas_items = {item.id: item for item in project.canvasItems}
    editor_docs = {doc.id: doc for doc in project.editorDocuments}

    ids = dict.fromkeys(ref.assetId for row in shots for ref in row.sources)
    if not ids.keys() <= doc_assets.keys():
        raise storyboard_error('storyboard_source')
    labels = {key: index for index, key in enumerate(ids, 1)}
    sources = [
        dict(
            assetId=str(key),
            name=doc_assets[key].name,
            revision=doc_assets[key].revision,
            fingerprint=doc_assets[key].fingerprint,
        )
        for key in ids
    ]

    manifest_by_key = {a.key: a for a in plan.assets}
    referenced_keys: set[str] = set()
    for row in shots:
        referenced_keys.update(row.characterKeys)
        if row.sceneKey is not None:
            referenced_keys.add(row.sceneKey)
        referenced_keys.update(row.propKeys)
        if row.speakerKey is not None:
            referenced_keys.add(row.speakerKey)
    if not referenced_keys <= manifest_by_key.keys():
        raise storyboard_error('storyboard_asset_reference')
    for row in shots:
        for ck in row.characterKeys:
            if manifest_by_key[ck].kind != 'character':
                raise storyboard_error('storyboard_asset_reference')
        if row.sceneKey is not None and manifest_by_key[row.sceneKey].kind != 'scene':
            raise storyboard_error('storyboard_asset_reference')
        for pk in row.propKeys:
            if manifest_by_key[pk].kind != 'prop':
                raise storyboard_error('storyboard_asset_reference')
        if row.speakerKey is not None and manifest_by_key[row.speakerKey].kind != 'character':
            raise storyboard_error('storyboard_asset_reference')

    style = plan.style or DramaStyleSpec(stylePreset='none')
    eff_image_model_id: UUID | None = None
    if image_model_config is not None and image_model_config.get('id'):
        try:
            eff_image_model_id = UUID(str(image_model_config['id']))
        except ValueError:
            eff_image_model_id = None
    if eff_image_model_id is None:
        eff_image_model_id = style.imageModelConfigId

    eff_video_model_id: UUID | None = None
    if video_model_config is not None and video_model_config.get('id'):
        try:
            eff_video_model_id = UUID(str(video_model_config['id']))
        except ValueError:
            eff_video_model_id = None
    if eff_video_model_id is None:
        eff_video_model_id = style.videoModelConfigId

    pid = project.project.id
    blast_radius = compute_storyboard_blast_radius(plan, snapshot=project)
    live_revs = resolve_live_l2_revisions(plan, project)

    is_progressive = mode == 'progressive_workflow' or bool(style.progressivePlacement)
    l1_min_ms, l1_max_ms = storyboard_clip_bounds_ms(plan)
    vid_caps = extract_video_capability_profile(
        video_rules,
        image_rules,
        style_min_ms=l1_min_ms if plan.l1Constitution or 'minClipDurationMs' in style.model_fields_set else None,
        style_max_ms=l1_max_ms if plan.l1Constitution or 'maxClipDurationMs' in style.model_fields_set else None,
        style_max_refs=style.maxReferenceImages if style.maxReferenceImages is not None else getattr(plan.l1Constitution, 'maxReferenceImages', None),
    )
    if not plan.l1Constitution:
        effective_style = style.model_copy(update={
            'minClipDurationMs': vid_caps.minDurationMs,
            'maxClipDurationMs': vid_caps.maxDurationMs,
            'maxReferenceImages': vid_caps.maxReferenceImages,
        })
        plan = plan.model_copy(update={'l1Constitution': build_default_l1(plan, effective_style, content_locale)})
    prop_locks, _ = prop_continuity(plan, locale=content_locale)
    direct_video_progressive = bool(is_progressive and vid_caps.directReferenceVideo)

    seed = uuid5(
        pid,
        f'storyboard-workbench:{mode}:{project.eventCursor}:{digest(plan)}:{sorted(unpacked_shot_keys)}',
    )
    workflow_id = seed.hex[:12]
    workflow_tag = f'drama:{workflow_id}'
    aspect_tag = f'drama-aspect:{style.aspectRatio}'

    seq = 0

    def next_id(label: str) -> UUID:
        nonlocal seq
        seq += 1
        return uuid5(seed, f'{seq}:{label}')

    left_x = _canvas_right_edge(project)
    card_w = 180.0 if is_progressive else 300.0
    card_h = 124.0 if is_progressive else 220.0
    gap = 12.0 if is_progressive else 28.0
    row_gap = 16.0 if is_progressive else 32.0
    header_h = 34.0 if is_progressive else 72.0
    padding = 16.0 if is_progressive else 32.0
    swimlane_gap = 20.0 if is_progressive else 60.0

    operations: list[dict] = []
    total_ms = sum(row.durationMs for row in shots)
    warnings = check_storyboard_dialogue_timing(plan)

    palette_y = 0.0
    if not is_progressive:
        source_card = TextCanvasItem(
            id=next_id('source-card'),
            projectId=pid,
            kind='text',
            title=sources[0]['name'],
            position=Point(x=left_x, y=palette_y),
            width=card_w,
            height=card_h,
            tags=(workflow_tag, aspect_tag, f'drama-locale:{content_locale}', f'drama-mode:{mode}', 'drama-role:source'),
            binding=dict(
                role='empty',
                manualText='\n\n'.join(f"{i}. {s['name']} · {s['assetId']}" for i, s in enumerate(sources, 1)),
            ),
        )
        palette_y += card_h + row_gap
        overview_body = '\n\n'.join(
            part
            for part in (
                plan.overview,
                copy['style_summary'].format(ratio=style.aspectRatio, preset=style.stylePreset),
                style.stylePrompt.strip() or None,
            )
            if part
        )
        overview_card = TextCanvasItem(
            id=next_id('overview-card'),
            projectId=pid,
            kind='text',
            title=timed(plan.title, total_ms),
            position=Point(x=left_x, y=palette_y),
            width=card_w,
            height=card_h,
            tags=(workflow_tag, aspect_tag, f'drama-locale:{content_locale}', f'drama-mode:{mode}', 'drama-role:overview'),
            binding=dict(role='empty', manualText=overview_body),
        )
        palette_y += card_h + row_gap
        operations.append(dict(type='canvas.show', payload=dict(item=source_card, positionSpace='canvas')))
        operations.append(dict(type='canvas.show', payload=dict(item=overview_card, positionSpace='canvas')))

    ref_item_by_key: dict[str, UUID] = {}
    pinned_ref_asset_by_key: dict[str, object] = {}
    subject_item_by_key: dict[str, UUID] = {}
    per_char_voice_override: dict[str, tuple[str | None, VoiceSelection | None]] = {}
    asset_placements: list[dict] = []
    subject_count = 0
    image_draft_count = 0
    video_draft_count = 0
    audio_draft_count = 0

    def _is_locked_with_ancestors(target) -> bool:
        cur = target
        seen_ids: set[UUID] = set()
        while cur is not None and cur.id not in seen_ids:
            seen_ids.add(cur.id)
            if getattr(cur, 'locked', False):
                return True
            cur = canvas_items.get(cur.parentId) if cur.parentId else None
        return False

    core_anchor_keys = (
        select_core_canvas_anchor_keys(plan)
        if is_progressive and not direct_video_progressive
        else set(manifest_by_key)
    )
    force_single_shot_keys: set[str] = set(unpacked_shot_keys)
    if not is_progressive or shot is not None:
        force_single_shot_keys.update(effective_shot_key(s, idx) for idx, s in enumerate(shots, 1))
        force_single_shot_keys.update(s.number for s in shots)

    all_clip_plans = plan_capability_clips(
        plan,
        vid_caps,
        available_anchor_keys=core_anchor_keys,
        unpacked_shot_keys=force_single_shot_keys,
    )
    if direct_video_progressive:
        core_anchor_keys = {key for clip in all_clip_plans for key in clip.attachedReferenceKeys}
    asset_col_width = (card_w * 2 + gap) if (is_progressive and len(core_anchor_keys) > 2) else card_w
    prog_palette_idx = 0

    def next_palette_point() -> Point:
        nonlocal palette_y, prog_palette_idx
        if is_progressive:
            cols = 2 if len(core_anchor_keys) > 2 else 1
            col_i = prog_palette_idx % cols
            row_i = prog_palette_idx // cols
            prog_palette_idx += 1
            return Point(x=left_x + col_i * (card_w + gap), y=row_i * (card_h + row_gap))
        pt = Point(x=left_x, y=palette_y)
        palette_y += card_h + row_gap
        return pt

    anchor_ratio = resolve_anchor_aspect_ratio(style.aspectRatio, image_rules)

    for entry in plan.assets:
        asset_tag = f'drama-asset:{entry.key}'
        if entry.existingAsset is not None:
            existing_media = all_assets.get(entry.existingAsset.assetId)
            if (
                existing_media is None
                or existing_media.fingerprint != entry.existingAsset.fingerprint
                or existing_media.kind not in {'image', 'video'}
            ):
                raise storyboard_error('storyboard_asset_reference')

        if is_progressive and entry.key not in core_anchor_keys:
            continue

        if entry.kind == 'character':
            look = entry.description or entry.anchor or ''
            outfit = entry.baseOutfit
            character_prompt = sanitize_clean_room_prompt(_compose_prompt(
                style.stylePrompt, copy['char_anchor_prompt'].format(name=entry.name),
                look, outfit if outfit and outfit not in look else None, locale=content_locale,
            ))
            anchor_item_id: UUID | None = None
            voice_policy = 'none'
            subj_locked = False
            if entry.existingSubjectItemId is not None:
                existing_item = canvas_items.get(entry.existingSubjectItemId)
                if existing_item is None or existing_item.kind != 'subject':
                    raise storyboard_error('storyboard_asset_reference')
                subj_item_id = existing_item.id
                subj_locked = _is_locked_with_ancestors(existing_item)
                subj_doc = editor_docs.get(existing_item.binding.objectRef.id)
                has_main = bool(subj_doc and subj_doc.data.main is not None)
                subject_item_by_key[entry.key] = subj_item_id
                existing_voice = subj_doc.data.defaultSpeechVoice if subj_doc else None
                requested_vname = (
                    entry.defaultVoiceSelection.voiceId if entry.defaultVoiceSelection else entry.defaultVoiceName
                )
                if requested_vname:
                    same_as_subject = (
                        existing_voice is not None
                        and existing_voice.voiceName == requested_vname
                        and (
                            entry.defaultVoiceSelection is None
                            or existing_voice.voiceSelection == entry.defaultVoiceSelection
                        )
                    )
                    if same_as_subject:
                        voice_policy = 'inherited_subject'
                    else:
                        per_char_voice_override[entry.key] = (requested_vname, entry.defaultVoiceSelection)
                        voice_policy = 'per_shot_override'
                elif existing_voice is not None:
                    voice_policy = 'inherited_subject'

                if has_main:
                    ref_item_by_key[entry.key] = subj_item_id
                    if subj_locked and subj_doc is not None and subj_doc.data.main is not None:
                        pinned_ref_asset_by_key[entry.key] = subj_doc.data.main
                else:
                    anchor_spec_id = next_id(f'char-anchor-spec:{entry.key}')
                    anchor_item_id = next_id(f'char-anchor-item:{entry.key}')
                    preset_val = entry.preset if entry.preset in {'three-view', 'four-view'} else 'none'
                    anchor_spec = ImageGenerationSpec(
                        id=anchor_spec_id,
                        projectId=pid,
                        kind='image',
                        purpose='generation',
                        modelConfigId=eff_image_model_id,
                        prompt=character_prompt,
                        parameters=ImageParameters(aspectRatio=anchor_ratio, preset=preset_val),
                    )
                    anchor_item = ImageCanvasItem(
                        id=anchor_item_id,
                        projectId=pid,
                        kind='image',
                        title=copy['char_anchor_title'].format(name=entry.name),
                        position=next_palette_point(),
                        width=card_w,
                        height=card_h,
                        tags=(workflow_tag, aspect_tag, asset_tag, 'drama-role:character-anchor'),
                        binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=anchor_spec_id)),
                    )
                    operations.append(
                        dict(
                            type='canvas.createGeneration',
                            payload=dict(spec=anchor_spec, item=anchor_item, references=(), positionSpace='canvas'),
                        )
                    )
                    image_draft_count += 1
                    ref_item_by_key[entry.key] = anchor_item_id
            else:
                subj_doc_id = next_id(f'subject-doc:{entry.key}')
                effective_vname = (
                    entry.defaultVoiceSelection.voiceId if entry.defaultVoiceSelection else entry.defaultVoiceName
                )
                valid_vsel = entry.defaultVoiceSelection
                if valid_vsel is not None and effective_vname and valid_vsel.voiceId != effective_vname:
                    effective_vname = valid_vsel.voiceId
                default_voice = (
                    SubjectSpeechVoice(
                        modelConfigId=str(style.speechModelConfigId),
                        voiceName=effective_vname,
                        voiceSelection=valid_vsel,
                    )
                    if effective_vname and style.speechModelConfigId is not None
                    else None
                )
                if default_voice is not None:
                    voice_policy = 'subject_default'
                subj_doc = SubjectDocument(
                    id=subj_doc_id,
                    projectId=pid,
                    kind='subject',
                    data=SubjectData(
                        description=entry.description,
                        category='character',
                        main=entry.existingAsset,
                        defaultSpeechVoice=default_voice,
                    ),
                )
                operations.append(dict(type='editor.create', payload=dict(document=subj_doc)))

                if is_progressive and entry.existingAsset is None:
                    anchor_spec_id = next_id(f'char-anchor-spec:{entry.key}')
                    anchor_item_id = next_id(f'char-anchor-item:{entry.key}')
                    preset_val = entry.preset if entry.preset in {'three-view', 'four-view'} else 'none'
                    anchor_spec = ImageGenerationSpec(
                        id=anchor_spec_id,
                        projectId=pid,
                        kind='image',
                        purpose='generation',
                        modelConfigId=eff_image_model_id,
                        prompt=character_prompt,
                        parameters=ImageParameters(aspectRatio=anchor_ratio, preset=preset_val),
                    )
                    anchor_item = ImageCanvasItem(
                        id=anchor_item_id,
                        projectId=pid,
                        kind='image',
                        title=copy['char_anchor_title'].format(name=entry.name),
                        position=next_palette_point(),
                        width=card_w,
                        height=card_h,
                        tags=(
                            workflow_tag,
                            aspect_tag,
                            asset_tag,
                            f'drama-subject-doc:{subj_doc_id}',
                            'drama-role:character-anchor',
                        ),
                        binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=anchor_spec_id)),
                    )
                    operations.append(
                        dict(
                            type='canvas.createGeneration',
                            payload=dict(spec=anchor_spec, item=anchor_item, references=(), positionSpace='canvas'),
                        )
                    )
                    image_draft_count += 1
                    ref_item_by_key[entry.key] = anchor_item_id
                else:
                    subj_item_id = next_id(f'subject-item:{entry.key}')
                    subj_pos = next_palette_point()
                    subj_item = SubjectCanvasItem(
                        id=subj_item_id,
                        projectId=pid,
                        kind='subject',
                        title=entry.name,
                        position=subj_pos,
                        width=card_w,
                        height=card_h,
                        tags=(workflow_tag, aspect_tag, asset_tag, 'drama-role:subject'),
                        binding=EditorBinding(role='editor', objectRef=EditorRef(id=subj_doc_id, kind='subject')),
                    )
                    operations.append(dict(type='canvas.show', payload=dict(item=subj_item, positionSpace='canvas')))
                    subject_count += 1
                    subject_item_by_key[entry.key] = subj_item_id

                    if entry.existingAsset is not None:
                        ref_item_by_key[entry.key] = subj_item_id
                    else:
                        anchor_spec_id = next_id(f'char-anchor-spec:{entry.key}')
                        anchor_item_id = next_id(f'char-anchor-item:{entry.key}')
                        preset_val = entry.preset if entry.preset in {'three-view', 'four-view'} else 'none'
                        anchor_spec = ImageGenerationSpec(
                            id=anchor_spec_id,
                            projectId=pid,
                            kind='image',
                            purpose='generation',
                            modelConfigId=eff_image_model_id,
                            prompt=character_prompt,
                            parameters=ImageParameters(aspectRatio=anchor_ratio, preset=preset_val),
                        )
                        anchor_item = ImageCanvasItem(
                            id=anchor_item_id,
                            projectId=pid,
                            kind='image',
                            title=copy['char_anchor_title'].format(name=entry.name),
                            position=Point(x=left_x + card_w + gap, y=subj_pos.y),
                            width=card_w,
                            height=card_h,
                            tags=(workflow_tag, aspect_tag, asset_tag, 'drama-role:character-anchor'),
                            binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=anchor_spec_id)),
                        )
                        operations.append(
                            dict(
                                type='canvas.createGeneration',
                                payload=dict(spec=anchor_spec, item=anchor_item, references=(), positionSpace='canvas'),
                            )
                        )
                        image_draft_count += 1
                        asset_col_width = max(asset_col_width, card_w * 2 + gap)
                        ref_item_by_key[entry.key] = anchor_item_id

            asset_placements.append(
                dict(
                    key=entry.key,
                    kind=entry.kind,
                    name=entry.name,
                    subjectItemId=str(subject_item_by_key[entry.key]) if entry.key in subject_item_by_key else None,
                    referenceItemId=str(ref_item_by_key[entry.key]),
                    anchorImageItemId=str(anchor_item_id) if anchor_item_id else None,
                    preset=entry.preset,
                    voicePolicy=voice_policy,
                    subjectLocked=subj_locked,
                )
            )
        else:
            if entry.existingAsset is not None:
                if entry.existingAsset.kind != 'image':
                    raise storyboard_error('storyboard_asset_reference')
                mat_item_id = next_id(f'asset-mat:{entry.key}')
                mat_item = ImageCanvasItem(
                    id=mat_item_id,
                    projectId=pid,
                    kind='image',
                    title=entry.name,
                    position=next_palette_point(),
                    width=card_w,
                    height=card_h,
                    tags=(workflow_tag, aspect_tag, asset_tag, f'drama-role:{entry.kind}'),
                    binding=MaterialBinding(role='material', objectRef=entry.existingAsset),
                )
                operations.append(dict(type='canvas.show', payload=dict(item=mat_item, positionSpace='canvas')))
                ref_item_by_key[entry.key] = mat_item_id
            else:
                asset_spec_id = next_id(f'asset-spec:{entry.key}')
                asset_item_id = next_id(f'asset-item:{entry.key}')
                preset_val = (
                    'none'
                    if entry.kind == 'scene'
                    else (entry.preset if entry.preset in {'three-view', 'four-view'} else 'none')
                )
                role_heading = (
                    copy['scene_anchor_prefix'].format(name=entry.name)
                    if entry.kind == 'scene'
                    else copy['prop_anchor_prefix'].format(name=entry.name)
                )
                asset_spec = ImageGenerationSpec(
                    id=asset_spec_id,
                    projectId=pid,
                    kind='image',
                    purpose='generation',
                    modelConfigId=eff_image_model_id,
                    prompt=sanitize_clean_room_prompt(
                        _compose_prompt(style.stylePrompt, role_heading, entry.description or entry.anchor, locale=content_locale)
                    ),
                    parameters=ImageParameters(
                        aspectRatio=anchor_ratio,
                        preset=preset_val,
                    ),
                )
                asset_item = ImageCanvasItem(
                    id=asset_item_id,
                    projectId=pid,
                    kind='image',
                    title=entry.name,
                    position=next_palette_point(),
                    width=card_w,
                    height=card_h,
                    tags=(workflow_tag, aspect_tag, asset_tag, f'drama-role:{entry.kind}'),
                    binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=asset_spec_id)),
                )
                operations.append(
                    dict(
                        type='canvas.createGeneration',
                        payload=dict(spec=asset_spec, item=asset_item, references=(), positionSpace='canvas'),
                    )
                )
                image_draft_count += 1
                ref_item_by_key[entry.key] = asset_item_id

            asset_placements.append(
                dict(
                    key=entry.key,
                    kind=entry.kind,
                    name=entry.name,
                    subjectItemId=None,
                    referenceItemId=str(ref_item_by_key[entry.key]),
                    anchorImageItemId=str(ref_item_by_key[entry.key]),
                    preset=entry.preset,
                )
            )

    l5_gate = run_l5_gate_checklist(
        plan, snapshot=project, locale=content_locale, capabilities=vid_caps, planned_clips=all_clip_plans,
    )
    clips_by_scene_idx: dict[int, list[ClipPlan]] = {}
    for cp in all_clip_plans:
        clips_by_scene_idx.setdefault(cp.sceneIndex, []).append(cp)

    scenes_x = left_x + asset_col_width + (32.0 if is_progressive else 80.0)
    scenes_y = 0.0
    audio_h = 112.0

    scenes_summary: list[dict] = []
    shot_placements: list[dict] = []
    has_l1_l5_structure = bool(
        plan.l1Constitution is not None
        or plan.l3Segments
        or any(
            sh.firstFrame is not None or sh.actionAndLanding is not None or sh.shotSizeAndAngle is not None
            for sc in plan.scenes
            for sh in sc.shots
        )
    )

    for scene_idx, scene in enumerate(plan.scenes, 1):
        scene_duration_ms = sum(row.durationMs for row in scene.shots)
        scene_clips = clips_by_scene_idx.get(scene_idx, [])
        num_cols = max(1, len(scene_clips))
        group_id = next_id(f'scene-group:{scene_idx}')
        has_any_audio = any(
            bool(extract_shot_dialogue(s)) and style.speechModelConfigId is not None
            for s in scene.shots
        )
        if is_progressive:
            cols_per_row = min(5, num_cols)
            num_grid_rows = math.ceil(num_cols / cols_per_row)
            group_w = max(240.0, padding * 2 + cols_per_row * card_w + max(0, cols_per_row - 1) * gap)
            col_rows_h = num_grid_rows * card_h + max(0, num_grid_rows - 1) * row_gap
        else:
            cols_per_row = num_cols
            group_w = max(1600.0, padding * 2 + num_cols * card_w + max(0, num_cols - 1) * gap)
            col_rows_h = card_h * 3 + row_gap * 2 + (row_gap + audio_h if has_any_audio else 0.0)
        group_h = header_h + col_rows_h + padding

        clean_wf_title = re.sub(r'[\r\n:]+', ' ', plan.title or '').strip()[:60]
        prog_wf_tags = (
            (
                f'drama-locale:{content_locale}',
                f'drama-mode:{mode}',
                'drama-progressive:1',
                *((f'drama-title:{clean_wf_title}',) if clean_wf_title else ()),
            )
            if (is_progressive and scene_idx == 1)
            else ()
        )
        extra_sc_tags = (f'drama-scene-id:{scene.sceneId}',) if scene.sceneId else ()
        group_item = GroupCanvasItem(
            id=group_id,
            projectId=pid,
            kind='group',
            title=timed(scene.title, scene_duration_ms),
            position=Point(x=scenes_x, y=scenes_y),
            width=group_w,
            height=group_h,
            tags=(
                workflow_tag,
                aspect_tag,
                f'drama-scene:{scene_idx:02d}',
                *extra_sc_tags,
                *prog_wf_tags,
                'drama-role:scene-group',
            ),
        )
        operations.append(dict(type='canvas.show', payload=dict(item=group_item, positionSpace='canvas')))

        scenes_summary.append(
            dict(
                id=str(group_id),
                sceneId=scene.sceneId or f'{plan.episodeId}-{scene_idx}',
                title=scene.title,
                shotCount=len(scene.shots),
                clipCount=len(scene_clips),
                durationMs=scene_duration_ms,
                position=group_item.position.model_dump(),
                firstShot=scene.shots[0].model_dump(mode='json'),
            )
        )

        for col_idx, clip in enumerate(scene_clips):
            row = clip.shots[0]
            global_clip_idx = clip.clipIndex
            s_key = clip.clipKey
            if is_progressive:
                grid_col = col_idx % cols_per_row
                grid_row = col_idx // cols_per_row
                col_x = padding + grid_col * (card_w + gap)
                img_y = header_h + grid_row * (card_h + row_gap)
            else:
                col_x = padding + col_idx * (card_w + gap)
                img_y = header_h + card_h + row_gap

            compiled_prompts = (
                compile_clip_prompts(
                    plan,
                    clip,
                    locale=content_locale,
                    prop_locks=prop_locks,
                )
                if (has_l1_l5_structure or is_progressive)
                else compile_shot_prompts(
                    plan,
                    row,
                    attached_reference_keys=set(clip.attachedReferenceKeys),
                    scene_id=clip.sceneId,
                    scene_title=scene.title,
                    locale=content_locale,
                )
            )
            clip_dur_ms = (
                compiled_prompts.compileClipDurationMs
                if compiled_prompts is not None
                else compute_compile_clip_duration_ms(
                    clip.durationMs,
                    min_clip_ms=l1_min_ms,
                    max_clip_ms=l1_max_ms,
                )
            )
            pinned_map: dict[str, int] = {}
            for sub_sh in clip.shots:
                for pk, pv in (sub_sh.pinnedAssetRevisions or {}).items():
                    pinned_map[pk] = pv
            if not pinned_map and compiled_prompts is not None:
                pinned_map = dict(compiled_prompts.referencedAssetRevisions)
            if not pinned_map:
                pinned_map = {k: live_revs.get(k, 1) for k in clip.participatingEntityKeys if k in manifest_by_key}

            pinned_tags = _build_pinned_rev_tags(pinned_map)
            seg_tag = f'drama-segment:{str(row.segmentId)[:76]}' if row.segmentId else None
            clip_dur_tag = f'drama-clip-duration-ms:{clip_dur_ms}'
            order_tag = f'drama-order:{global_clip_idx:04d}'
            shot_tag = f'drama-shot:{str(s_key)[:80]}'
            dur_tag = f'drama-duration-ms:{clip.durationMs}'
            multi_tags = (
                (
                    'drama-packed:1',
                    f"drama-subshots:{','.join(clip.subShotKeys)[:220]}",
                    f"drama-subshot-nums:{','.join(clip.subShotNumbers)[:220]}",
                    f"drama-subshot-durs:{','.join(str(s.durationMs) for s in clip.shots)[:180]}",
                )
                if clip.isPackedMultiShot
                else ()
            )
            common_extra_tags = tuple(
                t for t in (clip_dur_tag, seg_tag, *multi_tags, *pinned_tags) if t is not None
            )

            notes = [f'[{labels[ref.assetId]}] {ref.locator}' for sub_s in clip.shots for ref in sub_s.sources]
            clip_dialogues = [d for sub_s in clip.shots if (d := extract_shot_dialogue(sub_s))]
            dialogue_text = ' / '.join(clip_dialogues).strip()
            placed_text_body = _format_placed_shot_text(row, manifest_by_key, copy)
            extra_text_tags = ('drama-dialogue:empty',) if (row.dialogue is not None and not dialogue_text) else ()
            text_item_id: UUID | None = None
            text_pos_dump: dict | None = None
            if not is_progressive:
                text_item_id = next_id(f'shot-text:{global_clip_idx}')
                text_item = TextCanvasItem(
                    id=text_item_id,
                    projectId=pid,
                    kind='text',
                    title=timed(row.number, clip.durationMs),
                    parentId=group_id,
                    position=Point(x=col_x, y=header_h),
                    width=card_w,
                    height=card_h,
                    tags=(
                        workflow_tag,
                        aspect_tag,
                        order_tag,
                        shot_tag,
                        dur_tag,
                        *common_extra_tags,
                        *extra_text_tags,
                        'drama-role:shot-text',
                    ),
                    binding=dict(role='empty', manualText='\n\n'.join([placed_text_body, *notes])),
                )
                text_pos_dump = text_item.position.model_dump()
                operations.append(dict(type='canvas.show', payload=dict(item=text_item, positionSpace='parent')))

            retained_pairs = [(rk, ref_item_by_key[rk]) for rk in clip.attachedReferenceKeys]
            retained_ref_keys = [pair[0] for pair in retained_pairs]
            dropped_ref_keys = list(clip.droppedReferenceKeys)

            primary_speaker = next((sub_s.speakerKey for sub_s in clip.shots if sub_s.speakerKey), None)
            prog_shot_tags = (
                (
                    'drama-progressive:1',
                    *(('drama-has-dialogue:1',) if dialogue_text else ()),
                    *((f'drama-speaker:{primary_speaker}',) if primary_speaker else ()),
                )
                if is_progressive
                else ()
            )

            raw_vid_dur_s = float(max(1, min(60, math.ceil(clip_dur_ms / 1000.0))))
            vid_eff_ratio, vid_duration_s, vid_gen_audio, _ = _adapt_video_parameters(
                style.aspectRatio,
                raw_vid_dur_s,
                video_rules,
            )
            vid_default_res = resolve_default_video_resolution(
                video_rules,
                video_mode='reference' if direct_video_progressive else resolve_video_shot_frame_binding(video_rules)[0],
                has_image_refs=bool(retained_pairs) or not direct_video_progressive,
            )
            img_item_id: UUID | None = None
            vid_item_id: UUID | None = None
            audio_item_id: UUID | None = None
            primary_shot_pos_dump: dict

            vid_prompt = sanitize_clean_room_prompt(
                f'{style.stylePrompt.strip()}\n{compiled_prompts.videoPrompt}'
                if style.stylePrompt.strip() and style.stylePrompt.strip() not in compiled_prompts.videoPrompt
                else compiled_prompts.videoPrompt
            )
            img_prompt = sanitize_clean_room_prompt(
                f'{style.stylePrompt.strip()}\n{compiled_prompts.imagePrompt}'
                if style.stylePrompt.strip() and style.stylePrompt.strip() not in compiled_prompts.imagePrompt
                else compiled_prompts.imagePrompt
            )

            if direct_video_progressive:
                vid_spec_id = next_id(f'shot-vid-spec:{global_clip_idx}')
                vid_item_id = next_id(f'shot-vid-item:{global_clip_idx}')
                vid_references = tuple(
                    PinnedReference(
                        id=next_id(f'shot-vid-ref:{global_clip_idx}:{ref_order}'),
                        projectId=pid,
                        targetSpecId=vid_spec_id,
                        binding='pinned',
                        role='reference',
                        order=ref_order,
                        source=pinned_ref_asset_by_key[ref_key],
                    )
                    if ref_key in pinned_ref_asset_by_key
                    else FollowingReference(
                        id=next_id(f'shot-vid-ref:{global_clip_idx}:{ref_order}'),
                        projectId=pid,
                        targetSpecId=vid_spec_id,
                        binding='follow_current',
                        role='reference',
                        order=ref_order,
                        source=FollowingSource(id=src_id),
                    )
                    for ref_order, (ref_key, src_id) in enumerate(retained_pairs)
                )
                vid_spec = VideoGenerationSpec(
                    id=vid_spec_id,
                    projectId=pid,
                    kind='video',
                    purpose='generation',
                    modelConfigId=eff_video_model_id,
                    prompt=vid_prompt[:20000],
                    parameters=VideoParameters(
                        videoMode='reference',
                        aspectRatio=vid_eff_ratio,
                        resolution=vid_default_res,
                        durationSeconds=vid_duration_s,
                        generateAudio=vid_gen_audio,
                    ),
                )
                v_title_base = (
                    copy['video_packed_title'].format(number=clip.clipLabel, count=len(clip.shots))
                    if clip.isPackedMultiShot
                    else copy['video_title'].format(number=clip.clipLabel)
                )
                vid_item = VideoCanvasItem(
                    id=vid_item_id,
                    projectId=pid,
                    kind='video',
                    title=timed(v_title_base, clip.durationMs),
                    parentId=group_id,
                    position=Point(x=col_x, y=img_y),
                    width=card_w,
                    height=card_h,
                    tags=(
                        workflow_tag,
                        aspect_tag,
                        order_tag,
                        shot_tag,
                        dur_tag,
                        *common_extra_tags,
                        *prog_shot_tags,
                        'drama-direct-video:1',
                        'drama-role:shot-video',
                    ),
                    binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=vid_spec_id)),
                )
                operations.append(
                    dict(
                        type='canvas.createGeneration',
                        payload=dict(spec=vid_spec, item=vid_item, references=vid_references, positionSpace='parent'),
                    )
                )
                video_draft_count += 1
                primary_shot_pos_dump = vid_item.position.model_dump()
            else:
                img_spec_id = next_id(f'shot-img-spec:{global_clip_idx}')
                img_item_id = next_id(f'shot-img-item:{global_clip_idx}')
                img_references = tuple(
                    PinnedReference(
                        id=next_id(f'shot-img-ref:{global_clip_idx}:{ref_order}'),
                        projectId=pid,
                        targetSpecId=img_spec_id,
                        binding='pinned',
                        role='reference',
                        order=ref_order,
                        source=pinned_ref_asset_by_key[ref_key],
                    )
                    if ref_key in pinned_ref_asset_by_key
                    else FollowingReference(
                        id=next_id(f'shot-img-ref:{global_clip_idx}:{ref_order}'),
                        projectId=pid,
                        targetSpecId=img_spec_id,
                        binding='follow_current',
                        role='reference',
                        order=ref_order,
                        source=FollowingSource(id=src_id),
                    )
                    for ref_order, (ref_key, src_id) in enumerate(retained_pairs)
                )
                img_spec = ImageGenerationSpec(
                    id=img_spec_id,
                    projectId=pid,
                    kind='image',
                    purpose='generation',
                    modelConfigId=eff_image_model_id,
                    prompt=img_prompt[:20000],
                    parameters=ImageParameters(aspectRatio=anchor_ratio),
                )
                ff_title_base = (
                    copy['first_frame_packed_title'].format(number=clip.clipLabel, count=len(clip.shots))
                    if clip.isPackedMultiShot
                    else copy['first_frame_title'].format(number=clip.clipLabel)
                )
                img_title = timed(ff_title_base, clip.durationMs) if is_progressive else ff_title_base
                img_item = ImageCanvasItem(
                    id=img_item_id,
                    projectId=pid,
                    kind='image',
                    title=img_title,
                    parentId=group_id,
                    position=Point(x=col_x, y=img_y),
                    width=card_w,
                    height=card_h,
                    tags=(
                        workflow_tag,
                        aspect_tag,
                        order_tag,
                        shot_tag,
                        dur_tag,
                        *common_extra_tags,
                        *prog_shot_tags,
                        'drama-role:shot-image',
                    ),
                    binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=img_spec_id)),
                )
                operations.append(
                    dict(
                        type='canvas.createGeneration',
                        payload=dict(spec=img_spec, item=img_item, references=img_references, positionSpace='parent'),
                    )
                )
                image_draft_count += 1
                primary_shot_pos_dump = img_item.position.model_dump()

            if not is_progressive:
                assert img_item_id is not None
                vid_spec_id = next_id(f'shot-vid-spec:{global_clip_idx}')
                vid_item_id = next_id(f'shot-vid-item:{global_clip_idx}')
                vid_mode, vid_ref_role = resolve_video_shot_frame_binding(video_rules)
                vid_ref = FollowingReference(
                    id=next_id(f'shot-vid-ref:{global_clip_idx}'),
                    projectId=pid,
                    targetSpecId=vid_spec_id,
                    binding='follow_current',
                    role=vid_ref_role,
                    order=0,
                    source=FollowingSource(id=img_item_id),
                )
                vid_spec = VideoGenerationSpec(
                    id=vid_spec_id,
                    projectId=pid,
                    kind='video',
                    purpose='generation',
                    modelConfigId=eff_video_model_id,
                    prompt=vid_prompt[:20000],
                    parameters=VideoParameters(
                        videoMode=vid_mode,
                        aspectRatio=vid_eff_ratio,
                        resolution=vid_default_res,
                        durationSeconds=vid_duration_s,
                        generateAudio=vid_gen_audio,
                    ),
                )
                vid_item = VideoCanvasItem(
                    id=vid_item_id,
                    projectId=pid,
                    kind='video',
                    title=timed(copy['video_title'].format(number=clip.clipLabel), clip.durationMs),
                    parentId=group_id,
                    position=Point(x=col_x, y=header_h + (card_h + row_gap) * 2),
                    width=card_w,
                    height=card_h,
                    tags=(
                        workflow_tag,
                        aspect_tag,
                        order_tag,
                        shot_tag,
                        dur_tag,
                        *common_extra_tags,
                        'drama-role:shot-video',
                    ),
                    binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=vid_spec_id)),
                )
                operations.append(
                    dict(
                        type='canvas.createGeneration',
                        payload=dict(spec=vid_spec, item=vid_item, references=(vid_ref,), positionSpace='parent'),
                    )
                )
                video_draft_count += 1

                if dialogue_text and style.speechModelConfigId is not None:
                    aud_spec_id = next_id(f'shot-aud-spec:{global_clip_idx}')
                    audio_item_id = next_id(f'shot-aud-item:{global_clip_idx}')
                    active_char_key = row.speakerKey or (row.characterKeys[0] if len(row.characterKeys) == 1 else None)
                    speaker_subj_id = subject_item_by_key.get(active_char_key) if active_char_key else None
                    override_vname, override_vsel = per_char_voice_override.get(active_char_key or '', (None, None))
                    if not override_vname and speech_rules and speech_rules.get('voiceRequired') and speaker_subj_id is None:
                        override_vname = speech_rules.get('defaultVoice')
                    aud_mode: Literal['tts', 'unified'] = (
                        'unified' if (speech_rules and speech_rules.get('profile') == 'seed-audio') else 'tts'
                    )
                    aud_spec = AudioGenerationSpec(
                        id=aud_spec_id,
                        projectId=pid,
                        kind='audio',
                        purpose='generation',
                        modelConfigId=style.speechModelConfigId,
                        prompt=dialogue_text,
                        parameters=AudioParameters(
                            creationType='audio',
                            mode=aud_mode,
                            speechSubjectId=speaker_subj_id,
                            voice=override_vname,
                            voiceSelection=override_vsel,
                        ),
                    )
                    aud_item = AudioCanvasItem(
                        id=audio_item_id,
                        projectId=pid,
                        kind='audio',
                        title=copy['audio_title'].format(number=clip.clipLabel),
                        parentId=group_id,
                        position=Point(x=col_x, y=header_h + (card_h + row_gap) * 3),
                        width=card_w,
                        height=audio_h,
                        tags=(
                            workflow_tag,
                            aspect_tag,
                            order_tag,
                            shot_tag,
                            dur_tag,
                            *common_extra_tags,
                            'drama-role:shot-audio',
                        ),
                        binding=GenerationBinding(role='generation', objectRef=GenerationSpecRef(id=aud_spec_id)),
                    )
                    operations.append(
                        dict(
                            type='canvas.createGeneration',
                            payload=dict(spec=aud_spec, item=aud_item, references=(), positionSpace='parent'),
                        )
                    )
                    audio_draft_count += 1

            shot_placements.append(
                dict(
                    shotIndex=global_clip_idx,
                    sceneIndex=scene_idx,
                    sceneGroupId=str(group_id),
                    shotNumber=clip.clipLabel,
                    shotKey=s_key,
                    subShotKeys=list(clip.subShotKeys),
                    subShotNumbers=list(clip.subShotNumbers),
                    isPackedMultiShot=clip.isPackedMultiShot,
                    segmentId=row.segmentId,
                    durationMs=clip.durationMs,
                    compileClipDurationMs=clip_dur_ms,
                    effectiveVideoDurationSeconds=vid_duration_s,
                    dialogue=dialogue_text or None,
                    overlayText=row.overlayText,
                    overlayContinueFromPrev=row.overlayContinueFromPrev,
                    pinnedAssetRevisions=pinned_map,
                    textItemId=str(text_item_id) if text_item_id else None,
                    imageItemId=str(img_item_id) if img_item_id else None,
                    videoItemId=str(vid_item_id) if vid_item_id else None,
                    audioItemId=str(audio_item_id) if audio_item_id else None,
                    retainedReferenceKeys=retained_ref_keys,
                    droppedReferenceKeys=dropped_ref_keys,
                    position=text_pos_dump if text_pos_dump is not None else primary_shot_pos_dump,
                )
            )

        scenes_y += group_h + swimlane_gap

    if len(operations) > MAX_BATCH_OPERATIONS:
        raise storyboard_error('storyboard_limit')

    batch = BatchPreview(
        projectId=pid,
        eventCursor=project.eventCursor,
        payload=dict(operations=operations),
    )
    base_result = dict(
        version=str(uuid5(pid, digest(batch))),
        projectId=str(pid),
        eventCursor=project.eventCursor,
        mode=mode,
        progressivePlacement=is_progressive,
        workflowId=workflow_id,
    )
    if shot is not None:
        selected_placement = shot_placements[shot - 1]
        return batch, dict(
            base_result,
            index=shot,
            shot=shots[shot - 1].model_dump(mode='json'),
            id=selected_placement['textItemId'] or selected_placement['imageItemId'] or selected_placement['videoItemId'],
            parentId=selected_placement['sceneGroupId'],
            position=selected_placement['position'],
            placement=selected_placement,
        )

    vid_eff_ratio_preview, _, _, vid_dur_mode_preview = _adapt_video_parameters(style.aspectRatio, 4.0, video_rules)
    resolved_capabilities = dict(
        contentLocale=content_locale,
        imageModel=dict(
            status=(
                'configured'
                if image_model_config is not None
                else ('missing' if eff_image_model_id is not None else 'unconfigured')
            ),
            modelConfigId=str(eff_image_model_id) if eff_image_model_id else None,
            modelId=image_model_config.get('modelId') if image_model_config else None,
            requestedAspectRatio=style.aspectRatio,
            effectiveAspectRatio=anchor_ratio or 'auto',
            effectiveTurnaroundAspectRatio=anchor_ratio or 'auto',
            maxReferenceImages=max_img_refs,
        ),
        videoModel=dict(
            status=(
                'configured'
                if video_model_config is not None
                else ('missing' if eff_video_model_id is not None else 'unconfigured')
            ),
            modelConfigId=str(eff_video_model_id) if eff_video_model_id else None,
            modelId=video_model_config.get('modelId') if video_model_config else None,
            requestedAspectRatio=style.aspectRatio,
            effectiveAspectRatio=vid_eff_ratio_preview or 'auto',
            durationMode=vid_dur_mode_preview,
            minClipDurationMs=vid_caps.minDurationMs,
            maxClipDurationMs=vid_caps.maxDurationMs,
            maxReferenceImages=vid_caps.maxReferenceImages,
            directReferenceVideo=vid_caps.directReferenceVideo,
        ),
        speechModel=dict(
            status=(
                'configured'
                if speech_model_config is not None
                else ('missing' if style.speechModelConfigId is not None else 'disabled')
            ),
            modelConfigId=str(style.speechModelConfigId) if style.speechModelConfigId else None,
            modelId=speech_model_config.get('modelId') if speech_model_config else None,
        ),
        truncatedShotCount=sum(1 for sp in shot_placements if sp.get('droppedReferenceKeys')),
    )

    anchor_reconciliation = reconcile_clip_anchors(
        plan,
        all_clip_plans,
        snapshot=project,
        placed_anchor_item_by_key=ref_item_by_key,
    )

    return batch, dict(
        base_result,
        title=plan.title,
        overview=plan.overview,
        sources=sources,
        shotCount=len(shots),
        subShotCount=len(shots),
        packedClipCount=len(all_clip_plans),
        durationMs=total_ms,
        formattedDuration=format_mm_ss(total_ms),
        scenes=scenes_summary,
        style=style.model_dump(mode='json'),
        assets=asset_placements,
        shots=shot_placements,
        clipPlans=[cp.model_dump(mode='json') for cp in all_clip_plans],
        anchorReconciliation=anchor_reconciliation.model_dump(mode='json'),
        timingWarnings=warnings,
        l5Checklist=l5_gate.model_dump(mode='json'),
        blastRadius=blast_radius.model_dump(mode='json'),
        resolvedCapabilities=resolved_capabilities,
        plannedNodes=dict(
            totalOperations=len(operations),
            subjectCount=subject_count,
            imageDraftCount=image_draft_count,
            videoDraftCount=video_draft_count,
            audioDraftCount=audio_draft_count,
            mediaJobsSubmitted=0,
        ),
    )


def build_default_l1(plan: Storyboard, style: DramaStyleSpec, locale: str):
    from .drama_registry import build_l1_constitution

    return build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        target_episode_duration_sec=style.targetEpisodeDurationSec if style.targetEpisodeDurationSec is not None else 90,
        min_clip_sec=min(style.minClipDurationMs, style.maxClipDurationMs) // 1000,
        max_clip_sec=style.maxClipDurationMs // 1000,
        max_reference_images=style.maxReferenceImages,
        locale=locale,
    )


def prepare_storyboard(
    project: ProjectSnapshot,
    plan: Storyboard,
    shot: int | None = None,
    *,
    mode: StoryboardMode = 'text_only',
    image_model_config: dict | None = None,
    video_model_config: dict | None = None,
    speech_model_config: dict | None = None,
    unpacked_shot_keys: AbstractSet[str] = frozenset(),
    locale: str | None = None,
):
    if mode in {'workbench_workflow', 'progressive_workflow'}:
        return _prepare_workbench_storyboard(
            project,
            plan,
            shot,
            mode=mode,  # type: ignore[arg-type]
            image_model_config=image_model_config,
            video_model_config=video_model_config,
            speech_model_config=speech_model_config,
            unpacked_shot_keys=unpacked_shot_keys,
            locale=locale,
        )

    shots = [row for scene in plan.scenes for row in scene.shots]
    if len(shots) + len(plan.scenes) + 2 > MAX_BATCH_OPERATIONS:
        raise storyboard_error('storyboard_limit')
    if shot is not None and not 1 <= shot <= len(shots):
        raise storyboard_error('storyboard_range')
    assets = {a.id: a for a in project.assets if a.kind in ('file', 'text')}
    ids = dict.fromkeys(ref.assetId for row in shots for ref in row.sources)
    if not ids.keys() <= assets.keys():
        raise storyboard_error('storyboard_source')
    labels = {key: index for index, key in enumerate(ids, 1)}
    sources = [
        dict(
            assetId=str(key),
            name=assets[key].name,
            revision=assets[key].revision,
            fingerprint=assets[key].fingerprint,
        )
        for key in ids
    ]
    pid = project.project.id
    seed = uuid5(pid, f'storyboard:{project.eventCursor}:{digest(plan)}')
    draft = []

    def node():
        return dict(projectId=pid, id=uuid5(seed, str(len(draft))))

    def card(title, text, parent=None):
        draft.append(
            TextCanvasItem(
                **node(),
                kind='text',
                title=title,
                parentId=parent,
                binding=dict(role='empty', manualText=text),
            )
        )

    total = sum(row.durationMs for row in shots)
    card(sources[0]['name'], '\n\n'.join(f"{i}. {s['name']} · {s['assetId']}" for i, s in enumerate(sources, 1)))
    card(timed(plan.title, total), plan.overview)
    scenes = []
    for scene in plan.scenes:
        duration = sum(row.durationMs for row in scene.shots)
        group = GroupCanvasItem(**node(), kind='group', width=1600, title=timed(scene.title, duration))
        draft.append(group)
        scenes.append(
            dict(
                id=str(group.id),
                title=scene.title,
                shotCount=len(scene.shots),
                durationMs=duration,
                firstShot=scene.shots[0].model_dump(mode='json'),
            )
        )
        for row in scene.shots:
            notes = [f'[{labels[ref.assetId]}] {ref.locator}' for ref in row.sources]
            card(timed(row.number, row.durationMs), '\n\n'.join([row.text, *notes]), group.id)

    try:
        placed = layout_storyboard(project, tuple(draft))
    except ContractError as error:
        raise storyboard_error(error.issue.code) from error
    batch = BatchPreview(
        projectId=pid,
        eventCursor=project.eventCursor,
        payload=dict(
            operations=[
                dict(type='canvas.show', payload=dict(item=item, positionSpace='parent' if item.parentId else 'canvas'))
                for item in placed
            ]
        ),
    )
    result = dict(version=str(uuid5(pid, digest(batch))), projectId=str(pid), eventCursor=project.eventCursor)
    if shot is not None:
        item = [item for item in placed if item.parentId][shot - 1]
        return batch, dict(
            result,
            index=shot,
            shot=shots[shot - 1].model_dump(mode='json'),
            **item.model_dump(mode='json', include={'id', 'parentId', 'position'}),
        )
    for summary, item in zip(scenes, (item for item in placed if item.kind == 'group'), strict=True):
        summary['position'] = item.position.model_dump()
    return batch, dict(
        result,
        title=plan.title,
        overview=plan.overview,
        sources=sources,
        shotCount=len(shots),
        durationMs=total,
        scenes=scenes,
        timingWarnings=check_storyboard_dialogue_timing(plan),
    )

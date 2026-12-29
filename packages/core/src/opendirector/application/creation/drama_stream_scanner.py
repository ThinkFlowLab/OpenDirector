"""Incremental streaming JSON scanner for live Stage 1 & Stage 2 storyboard breakdown telemetry."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Callable, Iterable, Literal

_OPEN_FENCE_PREFIX_RE = re.compile(r'^\s*```(?:json)?\s*', re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)
_SEG_TOKEN_RE = re.compile(r'"(seg_\d{3,5})"')


def parse_stream_duration_ms(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw) or raw <= 0:
            return None
        ms = round(float(raw) * 1000) if float(raw) <= 60 else round(float(raw))
        return max(1000, min(600_000, ms))
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        m_ms = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:ms|毫秒)', s, re.IGNORECASE)
        if m_ms:
            return max(1000, min(600_000, round(float(m_ms.group(1)))))
        m_sec = re.search(r'(\d+(?:\.\d+)?)\s*(?:s|sec|seconds?|秒)?', s, re.IGNORECASE)
        if m_sec:
            val = float(m_sec.group(1))
            ms = round(val * 1000) if val <= 120 else round(val)
            return max(1000, min(600_000, ms))
    return None


def _skip_ws(buf: str, idx: int) -> int:
    n = len(buf)
    while idx < n and buf[idx] in ' \t\r\n':
        idx += 1
    return idx


def _extract_array_objects(buf: str, array_body_start: int) -> tuple[list[dict[str, Any]], bool]:
    """Extract every closed `{...}` JSON object inside a JSON array body starting right after `[`."""
    objs: list[dict[str, Any]] = []
    in_str = False
    esc = False
    brace_depth = 0
    bracket_depth = 0
    obj_start = -1

    for i in range(array_body_start, len(buf)):
        ch = buf[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue

        if ch == '"':
            in_str = True
        elif ch == '{':
            if brace_depth == 0 and bracket_depth == 0:
                obj_start = i
            brace_depth += 1
        elif ch == '}':
            if brace_depth > 0:
                brace_depth -= 1
                if brace_depth == 0 and bracket_depth == 0 and obj_start >= 0:
                    raw_obj = buf[obj_start : i + 1]
                    obj_start = -1
                    try:
                        parsed = json.loads(raw_obj)
                        if isinstance(parsed, dict):
                            objs.append(parsed)
                    except json.JSONDecodeError:
                        pass
        elif ch == '[':
            if brace_depth > 0:
                bracket_depth += 1
        elif ch == ']':
            if brace_depth == 0 and bracket_depth == 0:
                return objs, True
            if bracket_depth > 0:
                bracket_depth -= 1

    return objs, False


def _find_unclosed_array_object_tail(buf: str, array_body_start: int) -> str | None:
    """Return the raw unclosed `{...` tail inside an array starting right after `[`, or `None` if no object is open."""
    in_str = False
    esc = False
    brace_depth = 0
    bracket_depth = 0
    obj_start = -1

    for i in range(array_body_start, len(buf)):
        ch = buf[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue

        if ch == '"':
            in_str = True
        elif ch == '{':
            if brace_depth == 0 and bracket_depth == 0:
                obj_start = i
            brace_depth += 1
        elif ch == '}':
            if brace_depth > 0:
                brace_depth -= 1
                if brace_depth == 0 and bracket_depth == 0:
                    obj_start = -1
        elif ch == '[':
            if brace_depth > 0:
                bracket_depth += 1
        elif ch == ']':
            if brace_depth == 0 and bracket_depth == 0:
                return None
            if bracket_depth > 0:
                bracket_depth -= 1

    if obj_start >= 0 and brace_depth > 0:
        return buf[obj_start:]
    return None


def _read_possibly_open_json_string(buf: str, quote_idx: int) -> str:
    """Read a JSON string starting at `quote_idx` (`"`), even if the closing quote has not streamed yet."""
    if quote_idx < 0 or quote_idx >= len(buf) or buf[quote_idx] != '"':
        return ''
    chars: list[str] = []
    i = quote_idx + 1
    n = len(buf)
    while i < n:
        ch = buf[i]
        if ch == '"':
            break
        if ch == '\\':
            if i + 1 >= n:
                break
            nxt = buf[i + 1]
            if nxt in {'"', '\\', '/'}:
                chars.append(nxt)
                i += 2
            elif nxt in {'n', 't'}:
                chars.append(' ')
                i += 2
            elif nxt == 'r':
                i += 2
            elif nxt == 'u' and i + 6 <= n:
                hex_part = buf[i + 2 : i + 6]
                if re.fullmatch(r'[0-9a-fA-F]{4}', hex_part):
                    chars.append(chr(int(hex_part, 16)))
                    i += 6
                else:
                    i += 2
            else:
                chars.append(nxt)
                i += 2
            continue
        chars.append(ch)
        i += 1
    return ''.join(chars).strip()


def _extract_partial_string_field(tail: str, field_names: tuple[str, ...]) -> str | None:
    """Extract the latest string value (complete or mid-typing) for any key in `field_names` inside `tail`."""
    for fname in field_names:
        m = re.search(rf'"{re.escape(fname)}"\s*:\s*"', tail)
        if m:
            quote_pos = m.end() - 1
            val = _read_possibly_open_json_string(tail, quote_pos)
            if val and val.lower() not in {'null', 'none', '无'}:
                return val[:140]
    return None


def _extract_live_streaming_preview(
    unclosed_tail: str | None,
    *,
    kind: Literal['shot', 'asset', 'l3'],
    fallback_number: str | None = None,
) -> dict[str, Any] | None:
    """Build a real-time `streamingPreview` snapshot from the currently-open JSON object tail."""
    if not unclosed_tail:
        return None
    if kind == 'shot':
        num = _extract_partial_string_field(unclosed_tail, ('number',)) or fallback_number
        framing = _extract_partial_string_field(unclosed_tail, ('shotSizeAndAngle',))
        vis = _extract_partial_string_field(unclosed_tail, ('firstFrame', 'visualPrompt'))
        act = _extract_partial_string_field(unclosed_tail, ('actionAndLanding', 'motionPrompt'))
        dlg = _extract_partial_string_field(unclosed_tail, ('line', 'dialogue'))
        if not any((vis, act, dlg, framing)):
            return {'kind': 'shot', 'number': num} if num else None
        return {
            'kind': 'shot',
            'number': num,
            'shotSizeAndAngle': framing,
            'visualText': vis,
            'actionText': act,
            'dialogueText': dlg,
        }
    if kind == 'asset':
        name = _extract_partial_string_field(unclosed_tail, ('name',))
        anchor = _extract_partial_string_field(unclosed_tail, ('anchor', 'description', 'baseOutfit'))
        if not name and not anchor:
            return None
        return {'kind': 'asset', 'label': name, 'visualText': anchor}
    ev = _extract_partial_string_field(unclosed_tail, ('event',))
    fn = _extract_partial_string_field(unclosed_tail, ('function', 'id'))
    if not ev and not fn:
        return None
    return {'kind': 'l3', 'label': fn, 'visualText': ev}


def _scan_object_fields(buf: str, obj_open_brace_idx: int) -> dict[str, tuple[str, int]]:
    """Scan top-level keys of a JSON object starting at `{`, returning `key -> (value_kind, value_start_idx)`."""
    found: dict[str, tuple[str, int]] = {}
    n = len(buf)
    if obj_open_brace_idx < 0 or obj_open_brace_idx >= n or buf[obj_open_brace_idx] != '{':
        return found

    in_str = False
    esc = False
    brace_depth = 0
    bracket_depth = 0
    str_start = -1

    i = obj_open_brace_idx
    while i < n:
        ch = buf[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
                if brace_depth == 1 and bracket_depth == 0 and str_start >= 0:
                    raw_str = buf[str_start : i + 1]
                    after_key = _skip_ws(buf, i + 1)
                    if after_key < n and buf[after_key] == ':':
                        val_idx = _skip_ws(buf, after_key + 1)
                        if val_idx < n:
                            try:
                                key_name = json.loads(raw_str)
                            except json.JSONDecodeError:
                                key_name = ''
                            if isinstance(key_name, str) and key_name:
                                vch = buf[val_idx]
                                kind = (
                                    'array'
                                    if vch == '['
                                    else 'object'
                                    if vch == '{'
                                    else 'string'
                                    if vch == '"'
                                    else 'scalar'
                                )
                                found[key_name] = (kind, val_idx)
                str_start = -1
            i += 1
            continue

        if ch == '"':
            in_str = True
            if brace_depth == 1 and bracket_depth == 0:
                str_start = i
        elif ch == '{':
            brace_depth += 1
        elif ch == '}':
            brace_depth -= 1
            if brace_depth <= 0:
                break
        elif ch == '[':
            bracket_depth += 1
        elif ch == ']':
            if bracket_depth > 0:
                bracket_depth -= 1
        i += 1

    return found


def _extract_scene_slices(buf: str, scenes_body_start: int) -> list[str]:
    """Return raw JSON substrings for every closed AND currently-open scene object inside `"scenes": [`."""
    slices: list[str] = []
    in_str = False
    esc = False
    brace_depth = 0
    bracket_depth = 0
    scene_start = -1

    for i in range(scenes_body_start, len(buf)):
        ch = buf[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue

        if ch == '"':
            in_str = True
        elif ch == '{':
            if brace_depth == 0 and bracket_depth == 0:
                scene_start = i
            brace_depth += 1
        elif ch == '}':
            if brace_depth > 0:
                brace_depth -= 1
                if brace_depth == 0 and bracket_depth == 0 and scene_start >= 0:
                    slices.append(buf[scene_start : i + 1])
                    scene_start = -1
        elif ch == '[':
            if brace_depth > 0:
                bracket_depth += 1
        elif ch == ']':
            if brace_depth == 0 and bracket_depth == 0:
                break
            if bracket_depth > 0:
                bracket_depth -= 1

    if scene_start >= 0:
        slices.append(buf[scene_start:])
    return slices


def _read_partial_json_string(buf: str, quote_idx: int) -> str | None:
    """Read a complete `"..."` string starting at `quote_idx`, or `None` if not closed yet."""
    if quote_idx < 0 or quote_idx >= len(buf) or buf[quote_idx] != '"':
        return None
    in_esc = False
    for i in range(quote_idx + 1, len(buf)):
        ch = buf[i]
        if in_esc:
            in_esc = False
        elif ch == '\\':
            in_esc = True
        elif ch == '"':
            try:
                val = json.loads(buf[quote_idx : i + 1])
                return val if isinstance(val, str) else None
            except json.JSONDecodeError:
                return None
    return None


def _shot_dict_to_preview(
    sh: dict[str, Any],
    *,
    fallback_index: int,
    scene_title: str,
    seg_index_by_id: dict[str, int],
) -> tuple[dict[str, Any], list[str]]:
    num = str(sh.get('number') or f'{fallback_index:02d}').strip()[:24]
    dur_ms = parse_stream_duration_ms(sh.get('durationMs')) or 3500
    framing = str(sh.get('shotSizeAndAngle') or '').strip()[:48] or None
    vis = str(
        sh.get('firstFrame')
        or sh.get('visualPrompt')
        or sh.get('actionAndLanding')
        or sh.get('motionPrompt')
        or ''
    ).strip()
    dspec_raw = sh.get('dialogueSpec')
    dlg_raw = dspec_raw.get('line') if isinstance(dspec_raw, dict) else sh.get('dialogue')
    dlg = str(dlg_raw).strip() if isinstance(dlg_raw, str) and dlg_raw.strip() else None
    l3_ref = str(sh.get('segmentId') or '').strip()
    raw_segs = sh.get('segmentIds')
    valid_segs: list[str] = []
    if isinstance(raw_segs, list):
        for sid in raw_segs:
            s_str = str(sid or '').strip()
            if s_str in seg_index_by_id and s_str not in valid_segs:
                valid_segs.append(s_str)
    return (
        {
            'number': num,
            'sceneTitle': scene_title[:60],
            'segmentId': l3_ref or None,
            'shotSizeAndAngle': framing,
            'durationMs': dur_ms,
            'visualSnippet': vis[:120],
            'dialogueSnippet': dlg[:84] if dlg else None,
            'segmentIds': valid_segs,
        },
        valid_segs,
    )


class IncrementalStoryboardStreamScanner:
    """Incrementally extracts completed `assets[]`, `shots[]`, live `streamingPreview`, and covered `seg_id`s."""

    def __init__(
        self,
        plan: Any,
        *,
        expand_raw_assets: Callable[[Iterable[Any]], list[dict[str, Any]]] | None = None,
    ):
        self.plan = plan
        self.total_segments = len(plan.segments)
        self.seg_index_by_id: dict[str, int] = {
            seg.segment_id: idx for idx, seg in enumerate(plan.segments, 1)
        }
        self._expand_raw_assets = expand_raw_assets or (lambda items: [x for x in items if isinstance(x, dict)])

    def scan(self, raw_text: str) -> dict[str, Any]:
        lower = raw_text.lower()
        open_thinks = lower.count('<think>')
        close_thinks = lower.count('</think>')
        cleaned = _THINK_BLOCK_RE.sub('', raw_text)
        if open_thinks > close_thinks:
            unclosed_pos = cleaned.lower().rfind('<think>')
            if unclosed_pos >= 0:
                cleaned = cleaned[:unclosed_pos]
            if not cleaned.strip():
                return {
                    'currentPhase': 'thinking',
                    'l2Closed': False,
                    'l3Closed': False,
                    'latestAssets': [],
                    'latestL3Segments': [],
                    'completedL3Count': 0,
                    'latestShots': [],
                    'coveredSegmentIndex': 0,
                    'activeSegmentId': None,
                    'streamingPreview': None,
                }

        cleaned = _OPEN_FENCE_PREFIX_RE.sub('', cleaned)
        root_brace = cleaned.find('{')
        if root_brace == -1:
            return {
                'currentPhase': 'initializing',
                'l2Closed': False,
                'l3Closed': False,
                'latestAssets': [],
                'latestL3Segments': [],
                'completedL3Count': 0,
                'latestShots': [],
                'coveredSegmentIndex': 0,
                'activeSegmentId': None,
                'streamingPreview': None,
            }

        top_fields = _scan_object_fields(cleaned, root_brace)
        latest_assets: list[dict[str, str]] = []
        assets_array_closed = False
        unclosed_asset_tail: str | None = None
        if 'assets' in top_fields and top_fields['assets'][0] == 'array':
            assets_open = top_fields['assets'][1]
            parsed_assets, assets_array_closed = _extract_array_objects(cleaned, assets_open + 1)
            if not assets_array_closed:
                unclosed_asset_tail = _find_unclosed_array_object_tail(cleaned, assets_open + 1)
            for idx, item in enumerate(self._expand_raw_assets(parsed_assets), 1):
                if not isinstance(item, dict):
                    continue
                name = str(item.get('name') or '').strip()
                raw_kind = str(item.get('kind') or 'character').strip().lower()
                if raw_kind == 'location':
                    raw_kind = 'scene'
                kind = raw_kind if raw_kind in {'character', 'scene', 'prop'} else 'character'
                key = str(item.get('key') or f'{kind}_{idx:02d}').strip()
                if name:
                    latest_assets.append({'key': key, 'kind': kind, 'name': name[:60]})

        latest_l3_segments: list[dict[str, Any]] = []
        l3_array_closed = False
        unclosed_l3_tail: str | None = None
        if 'l3Segments' in top_fields and top_fields['l3Segments'][0] == 'array':
            l3_open = top_fields['l3Segments'][1]
            parsed_l3, l3_array_closed = _extract_array_objects(cleaned, l3_open + 1)
            if not l3_array_closed:
                unclosed_l3_tail = _find_unclosed_array_object_tail(cleaned, l3_open + 1)
            for idx, seg_item in enumerate(parsed_l3, 1):
                sid = str(seg_item.get('id') or f'1-1-seg{idx}').strip()
                ev = str(seg_item.get('event') or '').strip()
                fn = str(seg_item.get('function') or '冲突').strip()
                if ev:
                    latest_l3_segments.append(
                        {
                            'id': sid,
                            'sceneId': str(seg_item.get('sceneId') or '1-1').strip(),
                            'function': fn[:20],
                            'event': ev[:100],
                            'budgetSec': float(seg_item.get('budgetSec') or 12.0),
                        }
                    )

        latest_shots: list[dict[str, Any]] = []
        covered_seg_ids: list[str] = []
        completed_l3_ids: list[str] = []
        last_seen_seg_id: str | None = None
        streaming_preview: dict[str, Any] | None = None

        if 'scenes' in top_fields and top_fields['scenes'][0] == 'array':
            current_phase = 'staging_shots'
            scenes_open = top_fields['scenes'][1]
            scene_slices = _extract_scene_slices(cleaned, scenes_open + 1)
            for sc_idx, scene_slice in enumerate(scene_slices, 1):
                sc_fields = _scan_object_fields(scene_slice, 0)
                sc_title = ''
                if 'title' in sc_fields and sc_fields['title'][0] == 'string':
                    sc_title = (_read_partial_json_string(scene_slice, sc_fields['title'][1]) or '').strip()
                if not sc_title:
                    sc_title = f'Scene {sc_idx}'
                if 'shots' in sc_fields and sc_fields['shots'][0] == 'array':
                    shots_open = sc_fields['shots'][1]
                    parsed_shots, shots_closed = _extract_array_objects(scene_slice, shots_open + 1)
                    for sh in parsed_shots:
                        preview_obj, valid_segs = _shot_dict_to_preview(
                            sh,
                            fallback_index=len(latest_shots) + 1,
                            scene_title=sc_title,
                            seg_index_by_id=self.seg_index_by_id,
                        )
                        l3_ref = preview_obj.get('segmentId')
                        if l3_ref and l3_ref not in completed_l3_ids:
                            completed_l3_ids.append(l3_ref)
                        for s_str in valid_segs:
                            if s_str not in covered_seg_ids:
                                covered_seg_ids.append(s_str)
                            last_seen_seg_id = s_str
                        latest_shots.append(preview_obj)
                    if not shots_closed and sc_idx == len(scene_slices):
                        unclosed_sh = _find_unclosed_array_object_tail(scene_slice, shots_open + 1)
                        streaming_preview = _extract_live_streaming_preview(
                            unclosed_sh,
                            kind='shot',
                            fallback_number=f'{len(latest_shots) + 1:02d}',
                        )

            for m_seg in _SEG_TOKEN_RE.finditer(cleaned[scenes_open:]):
                sid = m_seg.group(1)
                if sid in self.seg_index_by_id:
                    if sid not in covered_seg_ids:
                        covered_seg_ids.append(sid)
                    last_seen_seg_id = sid
        elif 'l3Segments' in top_fields:
            current_phase = 'planning_l3' if assets_array_closed else 'extracting_assets'
            streaming_preview = _extract_live_streaming_preview(unclosed_l3_tail, kind='l3')
        elif 'assets' in top_fields:
            current_phase = 'extracting_assets'
            streaming_preview = _extract_live_streaming_preview(unclosed_asset_tail, kind='asset')
        else:
            current_phase = 'initializing'

        max_seg_pos = max((self.seg_index_by_id[sid] for sid in covered_seg_ids), default=0)
        covered_index = min(self.total_segments, max(len(covered_seg_ids), max_seg_pos))
        if current_phase == 'staging_shots' and last_seen_seg_id is None and self.plan.segments:
            active_seg_id: str | None = self.plan.segments[0].segment_id
        else:
            active_seg_id = last_seen_seg_id

        return {
            'currentPhase': current_phase,
            'l2Closed': (assets_array_closed or 'l3Segments' in top_fields or 'scenes' in top_fields)
            and len(latest_assets) > 0,
            'l3Closed': (l3_array_closed or 'scenes' in top_fields) and len(latest_l3_segments) > 0,
            'latestAssets': latest_assets,
            'latestL3Segments': latest_l3_segments,
            'completedL3Count': len(completed_l3_ids),
            'latestShots': latest_shots,
            'coveredSegmentIndex': covered_index,
            'activeSegmentId': active_seg_id,
            'streamingPreview': streaming_preview,
        }


def _flatten_clip_objects_to_shots(
    clip_objs: list[dict[str, Any]],
    *,
    scene_id: str,
    next_shot_index: int,
) -> list[dict[str, Any]]:
    """Flatten Skill-First `clips[]` items into flat shot dicts carrying `beatGroupId`, `clipSceneBlocking`, and `clipAudioDirection`."""
    flattened: list[dict[str, Any]] = []
    running_idx = next_shot_index
    for c_idx, clip_obj in enumerate(clip_objs, 1):
        if not isinstance(clip_obj, dict):
            continue
        clip_id = str(clip_obj.get('clipId') or clip_obj.get('beatGroupId') or f'{scene_id}-clip{c_idx}').strip()
        scene_blocking = str(clip_obj.get('sceneBlocking') or clip_obj.get('clipSceneBlocking') or '').strip() or None
        audio_dir = str(clip_obj.get('audioDirection') or clip_obj.get('clipAudioDirection') or '').strip() or None
        sub_shots = clip_obj.get('shots')
        if not isinstance(sub_shots, list):
            continue
        for s_pos, raw_sh in enumerate(sub_shots):
            if not isinstance(raw_sh, dict):
                continue
            sh_copy = dict(raw_sh)
            if not sh_copy.get('number'):
                sh_copy['number'] = f'{scene_id}-{running_idx:02d}'
            if not sh_copy.get('beatGroupId'):
                sh_copy['beatGroupId'] = clip_id
            if s_pos == 0:
                if scene_blocking and not sh_copy.get('clipSceneBlocking'):
                    sh_copy['clipSceneBlocking'] = scene_blocking
                if audio_dir and not sh_copy.get('clipAudioDirection'):
                    sh_copy['clipAudioDirection'] = audio_dir
            flattened.append(sh_copy)
            running_idx += 1
    return flattened


def _scan_batch_shots_stream(
    raw_batch_text: str,
    *,
    scene_title: str,
    next_shot_index: int,
    scene_id: str,
    seg_index_by_id: dict[str, int],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], dict[str, Any] | None]:
    """Incrementally scan a Whole-Scene Skill JSON stream (supports both Skill-First `clips[]` and flat `shots[]`)."""
    cleaned = _OPEN_FENCE_PREFIX_RE.sub('', _THINK_BLOCK_RE.sub('', raw_batch_text or ''))
    root_brace = cleaned.find('{')
    if root_brace == -1:
        return [], [], [], None

    top_fields = _scan_object_fields(cleaned, root_brace)
    raw_shots: list[dict[str, Any]] = []
    previews: list[dict[str, Any]] = []
    covered_segs: list[str] = []
    live_preview: dict[str, Any] | None = None

    if 'clips' in top_fields and top_fields['clips'][0] == 'array':
        clips_open = top_fields['clips'][1]
        parsed_clips, is_closed = _extract_array_objects(cleaned, clips_open + 1)
        flat_shots = _flatten_clip_objects_to_shots(
            parsed_clips,
            scene_id=scene_id,
            next_shot_index=next_shot_index,
        )
        for offset, sh in enumerate(flat_shots):
            raw_shots.append(sh)
            prev_obj, valid_sids = _shot_dict_to_preview(
                sh,
                fallback_index=next_shot_index + offset,
                scene_title=scene_title,
                seg_index_by_id=seg_index_by_id,
            )
            previews.append(prev_obj)
            for sid in valid_sids:
                if sid not in covered_segs:
                    covered_segs.append(sid)
        if not is_closed:
            unclosed_clip = _find_unclosed_array_object_tail(cleaned, clips_open + 1)
            c_fields = _scan_object_fields(unclosed_clip, 0) if (unclosed_clip and unclosed_clip.startswith('{')) else {}
            if 'shots' in c_fields and c_fields['shots'][0] == 'array':
                in_prog_shots, in_prog_closed = _extract_array_objects(unclosed_clip, c_fields['shots'][1] + 1)
                for offset_i, sh in enumerate(in_prog_shots):
                    sh_live = dict(sh)
                    if not sh_live.get('number'):
                        sh_live['number'] = f'{scene_id}-{next_shot_index + len(raw_shots) + offset_i:02d}'
                    prev_obj, valid_sids = _shot_dict_to_preview(
                        sh_live,
                        fallback_index=next_shot_index + len(raw_shots) + offset_i,
                        scene_title=scene_title,
                        seg_index_by_id=seg_index_by_id,
                    )
                    previews.append(prev_obj)
                    for sid in valid_sids:
                        if sid not in covered_segs:
                            covered_segs.append(sid)
                if not in_prog_closed:
                    unclosed_sh = _find_unclosed_array_object_tail(unclosed_clip, c_fields['shots'][1] + 1)
                    live_preview = _extract_live_streaming_preview(
                        unclosed_sh,
                        kind='shot',
                        fallback_number=f'{scene_id}-{next_shot_index + len(previews):02d}',
                    )
        for m_seg in _SEG_TOKEN_RE.finditer(cleaned[clips_open:]):
            sid = m_seg.group(1)
            if sid in seg_index_by_id and sid not in covered_segs:
                covered_segs.append(sid)
        return raw_shots, previews, covered_segs, live_preview

    if 'shots' in top_fields and top_fields['shots'][0] == 'array':
        shots_open = top_fields['shots'][1]
        parsed_shots, is_closed = _extract_array_objects(cleaned, shots_open + 1)
        for offset, sh in enumerate(parsed_shots):
            if not sh.get('number'):
                sh = dict(sh, number=f'{scene_id}-{next_shot_index + offset:02d}')
            raw_shots.append(sh)
            prev_obj, valid_sids = _shot_dict_to_preview(
                sh,
                fallback_index=next_shot_index + offset,
                scene_title=scene_title,
                seg_index_by_id=seg_index_by_id,
            )
            previews.append(prev_obj)
            for sid in valid_sids:
                if sid not in covered_segs:
                    covered_segs.append(sid)
        if not is_closed:
            unclosed_tail = _find_unclosed_array_object_tail(cleaned, shots_open + 1)
            live_preview = _extract_live_streaming_preview(
                unclosed_tail,
                kind='shot',
                fallback_number=f'{scene_id}-{next_shot_index + len(raw_shots):02d}',
            )
        for m_seg in _SEG_TOKEN_RE.finditer(cleaned[shots_open:]):
            sid = m_seg.group(1)
            if sid in seg_index_by_id and sid not in covered_segs:
                covered_segs.append(sid)

    return raw_shots, previews, covered_segs, live_preview

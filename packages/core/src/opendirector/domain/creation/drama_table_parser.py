"""Stage 2c · Lossless 10-Column Director Storyboard Table Importer.

Maps TSV, CSV, or Markdown 10-column commercial director tables into canonical
Stage 1 (`DramaAssetSpec`) and Stage 2 (`L3Segment` + `Shot`) records purely from
table structure, header columns, and graph co-occurrence — with ZERO hardcoded
prop, garment, occupation, or screenplay noun lists.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
import csv
from io import StringIO
import math
import re
from typing import Any
from uuid import UUID

from .drama_registry import (
    DRAMA_CREATION_COPY,
    ShotAssetStateRef,
    infer_drama_locale,
    compute_compile_clip_duration_ms,
    format_mm_ss,
    is_collective_ensemble_label,
    resolve_state_for_shot,
    strip_at_prefix,
)
from .drama_script import (
    L3_FORBIDDEN_CAMERA_TERMS,
    L3Segment,
    parse_structured_dialogue_cell,
    sanitize_shot_key,
    storyboard_error,
)

_SHOT_ID_PARTS_RE = re.compile(
    r'^(?:(?P<ep>\d+)-)?(?P<sc>\d+)-(?P<num>\d+)(?P<patch>[a-zA-Z][a-zA-Z0-9]*)?$'
)
_SCENE_ID_PREFIX_RE = re.compile(r'^(?P<sid>\d+-\d+)\s+(?P<rest>.+)$')
_CHAR_INTRO_OVERLAY_RE = re.compile(
    r'^(?P<full>[A-Za-z\u4e00-\u9fff·・\s]{2,24}?)[，,]\s*(?P<role>.{3,48})$'
)

_TEN_COL_HEADER_MAP: dict[str, tuple[str, ...]] = {
    'shot': ('镜号', '镜头号', 'shot', 'shot id', 'shot no'),
    'start': ('起始时码', '时码', 'start timecode', 'timecode', 'start'),
    'duration': ('镜长（秒）', '镜长(秒)', '镜长', '时长（秒）', '时长(秒)', '时长', 'duration', 'duration (s)', 'sec'),
    'framing': ('景别与机位', '景别机位', '景别/机位', 'framing & angle', 'shot size & angle', 'framing'),
    'cameraMove': ('运镜', '镜头运动', 'camera move', 'camera movement', 'movement'),
    'firstFrame': ('起始画面', '首帧画面', '首帧', 'first frame', 'start frame'),
    'actionAndLanding': ('动作与落点', '动作落点', '动作', 'action & landing', 'action'),
    'dialogue': ('台词', '对白', 'dialogue', 'line', 'speech'),
    'soundAndEdit': ('声音与剪辑', '声音剪辑', '音效与剪辑', 'sound & edit', 'audio & edit', 'sfx'),
    'overlayText': ('画面文字', '花字', '屏幕文字', '字幕文字', 'on-screen text', 'overlay text', 'super'),
    'props': ('道具', '关键道具', '物件', 'prop', 'props'),
}


def parse_delimited_table_with_locators(raw_text: str) -> list[tuple[str, list[str]]]:
    """Parse TSV, CSV, or Markdown pipe table text (preserving multiline RFC-4180 quoted cells)."""
    cleaned = (raw_text or '').lstrip('\ufeff')
    if not cleaned.strip():
        return []

    non_empty_lines = [(i, ln) for i, ln in enumerate(cleaned.splitlines(), 1) if ln.strip()]
    if len(non_empty_lines) >= 3 and sum(
        1 for _, ln in non_empty_lines[:5] if ln.strip().startswith('|') and ln.count('|') >= 6
    ) >= 2:
        md_rows = []
        for line_num, ln in non_empty_lines:
            s = ln.strip()
            if not s.startswith('|'):
                if line_num != non_empty_lines[0][0] or not s.startswith('#'):
                    md_rows.append((f'L{line_num}', [s]))
                continue
            fields = next(csv.reader([s.removeprefix('|').removesuffix('|')], delimiter='|',
                                     escapechar='\\', quoting=csv.QUOTE_NONE))
            cells = [c.strip().replace('<br>', '\n') for c in fields]
            if all(not c or set(c) <= {'-', ':', ' '} for c in cells):
                continue
            md_rows.append((f'L{line_num}', cells))
        return md_rows

    delimiter = '\t' if cleaned.count('\t') >= 8 else ','
    reader = csv.reader(StringIO(cleaned, newline=''), delimiter=delimiter, quotechar='"')
    rows = []
    start = 1
    for row in reader:
        end = reader.line_num
        if any(cell.strip() for cell in row):
            locator = f'L{start}' if start == end else f'L{start}-L{end}'
            rows.append((locator, [cell.strip() for cell in row]))
        start = end + 1
    return rows


def match_ten_column_headers(cells: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for col_idx, raw in enumerate(cells):
        norm = re.sub(r'\s+', ' ', raw.strip().lower())
        if not norm:
            continue
        for field_key, aliases in _TEN_COL_HEADER_MAP.items():
            if field_key in mapping:
                continue
            if any(norm == a or norm.startswith(a) for a in aliases):
                mapping[field_key] = col_idx
                break
    return mapping


def detect_ten_column_table_in_rows(rows: list[list[str]]) -> tuple[int | None, dict[str, int]]:
    for r_idx, row in enumerate(rows[:12]):
        mapping = match_ten_column_headers(row)
        if 'shot' in mapping and 'firstFrame' in mapping and 'actionAndLanding' in mapping and len(mapping) >= 6:
            return r_idx, mapping
    return None, {}


def _collect_structural_table_props(
    raw_shot_records: list[dict[str, Any]],
    existing_assets: tuple[Any, ...],
) -> OrderedDict[str, dict[str, Any]]:
    """Build prop cards strictly from `existing_assets` and explicit `props` table cells (zero noun blacklists/whitelists)."""
    prop_candidates: OrderedDict[str, dict[str, Any]] = OrderedDict()

    for ex in existing_assets:
        if getattr(ex, 'kind', None) == 'prop':
            pname = str(getattr(ex, 'name', '') or '').strip()
            if pname:
                prop_candidates[pname] = {
                    'key': ex.key,
                    'name': pname,
                    'aliases': (pname,),
                    'anchor': getattr(ex, 'anchor', '') or getattr(ex, 'description', '') or pname,
                    'stateVariants': dict(getattr(ex, 'stateVariants', {}) or {}),
                }

    explicit_mentions: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for rec in raw_shot_records:
        raw_p = rec.get('propsRaw') or ''
        if not raw_p:
            continue
        for token in re.split(r'[,，、;；/|]+', raw_p):
            pname = token.strip()
            if pname and len(pname) <= 32:
                explicit_mentions.setdefault(pname, []).append(rec)

    for pname, recs in explicit_mentions.items():
        if pname in prop_candidates:
            continue
        distinct_shots = {r['shotKey'] for r in recs}
        has_closeup = any('特写' in r['framing'] or 'close' in r['framing'].lower() for r in recs)
        if len(distinct_shots) >= 2 or has_closeup:
            prop_candidates[pname] = {
                'key': f'prop_{len(prop_candidates) + 1:02d}',
                'name': pname,
                'aliases': (pname,),
                'anchor': pname,
                'stateVariants': {},
            }

    out: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for pname, pinfo in prop_candidates.items():
        matched_scenes = tuple(
            dict.fromkeys(
                r['sceneId']
                for r in raw_shot_records
                if pname in r['firstFrame'] or pname in r['actionAndLanding'] or pname in (r.get('propsRaw') or '')
            )
        )
        out[pname] = {**pinfo, 'appearingScenes': matched_scenes}
    return out


def parse_ten_column_director_table(
    rows: list[list[str]],
    *,
    source_asset_id: UUID,
    locator_prefix: str = 'R',
    row_locators: list[str] | None = None,
    locale: str | None = None,
    explicit_title: str | None = None,
    existing_assets: tuple[Any, ...] = (),
) -> dict[str, Any] | None:
    """Losslessly parse a 10-column commercial director storyboard table into Stage 1 & Stage 2 structures."""
    hdr_idx, col_map = detect_ten_column_table_in_rows(rows)
    if hdr_idx is None:
        return None

    scene_title_by_id: OrderedDict[str, str] = OrderedDict()
    episode_id = '1'
    for meta_row in rows[:hdr_idx]:
        if len(meta_row) == 1 and not _SCENE_ID_PREFIX_RE.match(meta_row[0]) and meta_row[0] != explicit_title:
            raise storyboard_error('storyboard_table_mixed_sources', locale)
        for cell in meta_row:
            c = cell.strip()
            m_sc = _SCENE_ID_PREFIX_RE.match(c)
            if m_sc:
                sid = m_sc.group('sid').strip()
                stitle = re.sub(r'\s+', ' ', c).strip()
                scene_title_by_id[sid] = stitle
                episode_id = sid.split('-', 1)[0]

    def _cell(row: list[str], field: str) -> str:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return ''
        return row[idx].strip()

    shot_col_idx = col_map['shot']
    raw_shot_records: list[dict[str, Any]] = []
    current_scene_id: str | None = next(iter(scene_title_by_id), None)

    for offset, row in enumerate(rows[hdr_idx + 1 :], start=hdr_idx + 2):
        shot_num = _cell(row, 'shot')
        if not any(row):
            continue
        if not shot_num or detect_ten_column_table_in_rows([row])[0] is not None:
            raise storyboard_error('storyboard_table_mixed_sources', locale)
        m_banner = _SCENE_ID_PREFIX_RE.match(shot_num)
        if m_banner and not _SHOT_ID_PARTS_RE.match(shot_num):
            sid = m_banner.group('sid')
            scene_title_by_id.setdefault(sid, re.sub(r'\s+', ' ', shot_num))
            current_scene_id = sid
            continue

        if len(row) == 1:
            raise storyboard_error('storyboard_table_mixed_sources', locale)
        marker_x = shot_col_idx > 0 and row[0].strip().lower() == 'x'
        m_parts = _SHOT_ID_PARTS_RE.match(shot_num)
        if m_parts:
            ep_part = m_parts.group('ep') or episode_id
            episode_id = ep_part
            current_scene_id = f"{ep_part}-{m_parts.group('sc')}"
        elif marker_x or current_scene_id is None:
            next_sc_no = len(scene_title_by_id) + 1
            current_scene_id = f'{episode_id}-{next_sc_no}'

        assert current_scene_id is not None
        scene_title_by_id.setdefault(current_scene_id, current_scene_id)

        dur_raw = _cell(row, 'duration')
        dur_num_m = re.search(r'(\d+(?:\.\d+)?)', dur_raw)
        dur_ms = max(500, int(round(float(dur_num_m.group(1)) * 1000))) if dur_num_m else 3000

        raw_shot_records.append(
            {
                'locator': row_locators[offset - 1] if row_locators is not None else f'{locator_prefix}{offset}',
                'sceneId': current_scene_id,
                'number': shot_num,
                'shotKey': re.sub(r'[^A-Za-z0-9_\-]+', '_', shot_num),
                'durationMs': dur_ms,
                'framing': _cell(row, 'framing'),
                'cameraMove': _cell(row, 'cameraMove'),
                'firstFrame': _cell(row, 'firstFrame'),
                'actionAndLanding': _cell(row, 'actionAndLanding'),
                'dialogueRaw': _cell(row, 'dialogue'),
                'soundAndEdit': _cell(row, 'soundAndEdit'),
                'overlayRaw': _cell(row, 'overlayText'),
                'propsRaw': _cell(row, 'props'),
            }
        )

    if not raw_shot_records:
        return None

    content_locale = infer_drama_locale(
        *(rec[key] for rec in raw_shot_records for key in ('firstFrame', 'actionAndLanding', 'dialogueRaw')),
        fallback=infer_drama_locale(explicit_title, *rows[hdr_idx], fallback=locale),
    )
    copy = DRAMA_CREATION_COPY[content_locale]
    key_counts = Counter(sanitize_shot_key(rec['shotKey'], '') for rec in raw_shot_records)
    for index, rec in enumerate(raw_shot_records, 1):
        key = sanitize_shot_key(rec['shotKey'], '')
        if key and key_counts[key] == 1:
            continue
        key = sanitize_shot_key(f"row_{rec['locator']}", f'row_{index}')
        suffix = 0
        while key in key_counts:
            suffix += 1
            key = f'row_{index}_{suffix}'
        rec['shotKey'] = key
        key_counts[key] = 1

    char_specs_by_short: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for ex in existing_assets:
        if getattr(ex, 'kind', None) == 'character':
            sname = ex.name.split('·')[0].strip()
            char_specs_by_short[sname] = {
                'key': ex.key,
                'name': sname,
                'fullName': ex.name,
                'roleDesc': getattr(ex, 'anchor', '') or getattr(ex, 'description', ''),
                'baseOutfit': getattr(ex, 'baseOutfit', '') or '',
                'stateOutfits': dict(getattr(ex, 'stateOutfits', {}) or {}),
                'existing': ex,
            }

    overlay_intros: list[tuple[str, str, str, str]] = []
    for rec in raw_shot_records:
        ov = rec['overlayRaw']
        if (
            not ov
            or ov in {'延续上镜字幕', '延续上镜', '同上'}
            or ov.startswith('图上·')
            or re.search(r'\d+月\d+日|\d{1,2}:\d{2}', ov)
        ):
            continue
        m_intro = _CHAR_INTRO_OVERLAY_RE.match(ov)
        if m_intro:
            full_n = m_intro.group('full').strip()
            role_d = m_intro.group('role').strip().rstrip('。.')
            short_n = full_n.split('·')[0].split('・')[0].strip()
            if short_n and not is_collective_ensemble_label(short_n):
                overlay_intros.append((short_n, full_n, role_d, rec['number']))

    if overlay_intros:
        for short_n, full_n, role_d, _ in overlay_intros:
            if short_n not in char_specs_by_short:
                ckey = f'char_{len(char_specs_by_short) + 1:02d}'
                char_specs_by_short[short_n] = {
                    'key': ckey,
                    'name': short_n,
                    'fullName': full_n,
                    'roleDesc': role_d,
                    'baseOutfit': '',
                    'stateOutfits': {},
                    'existing': None,
                }
    else:
        for rec in raw_shot_records:
            d_tmp = parse_structured_dialogue_cell(rec['dialogueRaw'])
            if d_tmp and d_tmp.speakerLabel and not is_collective_ensemble_label(d_tmp.speakerLabel):
                sn = d_tmp.speakerLabel
                if sn not in char_specs_by_short:
                    ckey = f'char_{len(char_specs_by_short) + 1:02d}'
                    char_specs_by_short[sn] = {
                        'key': ckey,
                        'name': sn,
                        'fullName': sn,
                        'roleDesc': '',
                        'baseOutfit': '',
                        'stateOutfits': {},
                        'existing': None,
                    }

    known_char_key_by_norm = {sn.lower(): info['key'] for sn, info in char_specs_by_short.items()}
    for sn, info in list(char_specs_by_short.items()):
        known_char_key_by_norm[info['fullName'].lower()] = info['key']

    scene_specs_by_id: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for idx_sc, (sid, stitle) in enumerate(scene_title_by_id.items(), 1):
        skey = f'scene_{idx_sc:02d}'
        sc_shots = [r for r in raw_shot_records if r['sceneId'] == sid]
        clean_loc_name = _SCENE_ID_PREFIX_RE.sub(r'\g<rest>', stitle).strip() or stitle
        establishing = next(
            (r['firstFrame'] for r in sc_shots if ('全景' in r['framing'] or 'wide' in r['framing'].lower()) and r['firstFrame']),
            sc_shots[0]['firstFrame'] if sc_shots else clean_loc_name,
        )
        scene_specs_by_id[sid] = {
            'key': skey,
            'sceneId': sid,
            'name': clean_loc_name,
            'anchor': copy['scene_consistency_suffix'].format(name=clean_loc_name),
            'spatialTopology': establishing,
            'timeStates': {'default': establishing or clean_loc_name},
        }

    prop_specs = _collect_structural_table_props(raw_shot_records, existing_assets)

    unregistered_candidate_names: set[str] = set()
    for rec in raw_shot_records:
        dtmp = parse_structured_dialogue_cell(rec['dialogueRaw'], known_char_key_by_name=known_char_key_by_norm)
        if dtmp and dtmp.speakerRef and dtmp.speakerRef.startswith('@unregistered:'):
            unregistered_candidate_names.add(dtmp.speakerRef.partition(':')[2])

    l3_segments: list[L3Segment] = []
    for sid, stitle in scene_title_by_id.items():
        sc_recs = [r for r in raw_shot_records if r['sceneId'] == sid]
        if not sc_recs:
            continue
        chunk_size = max(4, math.ceil(len(sc_recs) / max(1, round(len(sc_recs) / 6))))
        chunks = [sc_recs[i : i + chunk_size] for i in range(0, len(sc_recs), chunk_size)]
        for seg_idx, chunk in enumerate(chunks, 1):
            seg_id = f'{sid}-seg{seg_idx}'
            dur_sec = sum(r['durationMs'] for r in chunk) / 1000.0
            first_act = chunk[0]['actionAndLanding']
            last_act = chunk[-1]['actionAndLanding']
            raw_ev = ' → '.join(dict.fromkeys(filter(None, (first_act, last_act))))
            for cam_w in L3_FORBIDDEN_CAMERA_TERMS:
                raw_ev = raw_ev.replace(cam_w, '')
            raw_ev = (
                raw_ev.replace('镜头', '面前')
                .replace('画框', '室内')
                .replace('画左', '左侧')
                .replace('画右', '右侧')
                .strip(' ；;，,。.')
                or stitle
            )
            for rec in chunk:
                rec['segmentId'] = seg_id
            l3_segments.append(
                L3Segment(
                    id=seg_id,
                    sceneId=sid,
                    sceneTitle=stitle,
                    function='setup' if content_locale == 'en-US' else '铺垫',
                    event=raw_ev[:240],
                    emotionCurve='',
                    budgetSec=round(dur_sec, 1),
                    sourceLocators=tuple(r['locator'] for r in chunk),
                    shotIds=tuple(r['number'] for r in chunk),
                )
            )

    compiled_scenes_shots: OrderedDict[str, list[dict[str, Any]]] = OrderedDict(
        (sid, []) for sid in scene_title_by_id
    )
    active_overlay_text: str | None = None
    running_ms = 0

    for rec in raw_shot_records:
        sid = rec['sceneId']
        s_num = rec['number']
        start_tc = format_mm_ss(running_ms)
        running_ms += rec['durationMs']

        sc_spec = scene_specs_by_id[sid]
        haystack = f"{rec['firstFrame']} {rec['actionAndLanding']} {rec['dialogueRaw']} {rec.get('propsRaw') or ''}"
        dspec = parse_structured_dialogue_cell(rec['dialogueRaw'], known_char_key_by_name=known_char_key_by_norm)

        subj_refs: list[ShotAssetStateRef] = []
        counter_refs: list[str] = []
        char_keys: list[str] = []
        pinned_revs: dict[str, int] = {sc_spec['key']: 1}

        for sn, cinfo in char_specs_by_short.items():
            if sn in haystack or cinfo['fullName'] in haystack:
                ck = cinfo['key']
                st_key, _ = resolve_state_for_shot(cinfo['stateOutfits'], shot_id=s_num, scene_id=sid)
                if not subj_refs:
                    subj_refs.append(ShotAssetStateRef(assetKey=f'@{ck}', stateKey=st_key))
                else:
                    counter_refs.append(f'@{ck}')
                if ck not in char_keys:
                    char_keys.append(ck)
                pinned_revs[ck] = 1

        for uname in sorted(unregistered_candidate_names):
            if uname in haystack:
                utok = f'@unregistered:{uname}'
                if not any(sr.assetKey == utok for sr in subj_refs) and utok not in counter_refs:
                    counter_refs.append(utok)

        prop_refs: list[ShotAssetStateRef] = []
        prop_keys: list[str] = []
        for _, pinfo in prop_specs.items():
            if any(al in haystack for al in pinfo['aliases']):
                pk = pinfo['key']
                pst_key, _ = resolve_state_for_shot(pinfo['stateVariants'], shot_id=s_num, scene_id=sid)
                prop_refs.append(ShotAssetStateRef(assetKey=f'@{pk}', stateKey=pst_key))
                prop_keys.append(pk)
                pinned_revs[pk] = 1

        framing_str = rec['framing']
        if '·' in framing_str:
            sz_part, _, ang_part = framing_str.partition('·')
        elif '・' in framing_str:
            sz_part, _, ang_part = framing_str.partition('・')
        else:
            sz_part, ang_part = framing_str, ''

        ov_raw = rec['overlayRaw']
        ov_continue = ov_raw in {'延续上镜字幕', '延续上镜', '同上', 'Continue previous subtitle'}
        if ov_continue:
            resolved_ov = active_overlay_text
        elif ov_raw:
            resolved_ov = ov_raw
            active_overlay_text = ov_raw
        else:
            resolved_ov = None
            active_overlay_text = None

        speaker_key: str | None = None
        if dspec and dspec.speakerRef and not dspec.speakerRef.startswith('@unregistered:'):
            speaker_key = strip_at_prefix(dspec.speakerRef)
            if speaker_key not in char_keys:
                char_keys.append(speaker_key)
                pinned_revs[speaker_key] = 1

        compiled_scenes_shots[sid].append(
            {
                'number': s_num,
                'shotKey': rec['shotKey'],
                'sceneId': sid,
                'segmentId': rec['segmentId'],
                'startTimecode': start_tc,
                'durationMs': rec['durationMs'],
                'compileClipDurationMs': compute_compile_clip_duration_ms(rec['durationMs']),
                'shotSizeAndAngle': framing_str or None,
                'shotSize': sz_part.strip() or None,
                'cameraAngle': ang_part.strip() or None,
                'cameraMove': rec['cameraMove'] or copy['static_camera'],
                'subjectRefs': tuple(subj_refs),
                'counterpartRefs': tuple(counter_refs),
                'environmentRef': ShotAssetStateRef(assetKey=f"@{sc_spec['key']}", stateKey='default'),
                'propStateRefs': tuple(prop_refs),
                'firstFrame': rec['firstFrame'],
                'actionAndLanding': rec['actionAndLanding'],
                'dialogueSpec': dspec,
                'dialogue': dspec.line if (dspec and dspec.line) else None,
                'speakerKey': speaker_key,
                'soundAndEdit': rec['soundAndEdit'] or None,
                'soundCue': rec['soundAndEdit'] or None,
                'overlayText': resolved_ov,
                'overlayContinueFromPrev': ov_continue,
                'characterKeys': tuple(char_keys),
                'sceneKey': sc_spec['key'],
                'propKeys': tuple(prop_keys),
                'pinnedAssetRevisions': pinned_revs,
                'locator': rec['locator'],
                'sourceAssetId': source_asset_id,
            }
        )

    inferred_ep_title = (
        (explicit_title or '').strip()
        or ' / '.join(_SCENE_ID_PREFIX_RE.sub(r'\g<rest>', t).strip() for t in list(scene_title_by_id.values())[:2])
        or copy['default_drama_title']
    )
    return {
        'episodeId': episode_id,
        'contentLocale': content_locale,
        'title': inferred_ep_title[:100],
        'totalDurationMs': running_ms,
        'formattedTotalDuration': format_mm_ss(running_ms),
        'characters': list(char_specs_by_short.values()),
        'scenesMeta': list(scene_specs_by_id.values()),
        'props': list(prop_specs.values()),
        'l3Segments': l3_segments,
        'shotsByScene': compiled_scenes_shots,
        'sceneTitles': scene_title_by_id,
    }

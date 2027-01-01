"""Deterministic 10-column director table builder and rule-based screenplay draft parser."""
from __future__ import annotations

from collections import OrderedDict
import json
import math
from pathlib import Path
import re
from uuid import UUID

from opendirector.domain.creation.drama_registry import (
    DRAMA_CREATION_COPY,
    DramaAssetSpec,
    DramaStyleSpec,
    ShotAssetStateRef,
    build_l1_constitution,
    infer_drama_locale,
)
from opendirector.domain.creation.drama_script import (
    static_opening_frame,
    Citation,
    L3Segment,
    Scene,
    Shot,
    ShotDialogueSpec,
    Storyboard,
    auto_optimize_storyboard_timing,
    estimate_dialogue_duration_ms,
    storyboard_error,
    with_derived_timecodes,
)
from opendirector.domain.creation.drama_table_parser import (
    parse_delimited_table_with_locators,
    parse_ten_column_director_table,
)

_SCENE_HEADING_RE = re.compile(
    r'^(?:#{1,3}\s*)?(?:(?:第\s*[0-9一二三四五六七八九十百]+\s*场|场\s*[0-9一二三四五六七八九十百]+|场次\s*[0-9一二三四五六七八九十百]+|'
    r'Scene\s+\d+|(?:INT|EXT|INT\./EXT)\.\s+))(.*)$',
    re.IGNORECASE,
)
_CAST_LINE_RE = re.compile(r'^(?:出场|人物|角色|出场人物|演员|Cast|Characters)\s*[:：]\s*(.+)$', re.IGNORECASE)
_PROP_LINE_RE = re.compile(r'^(?:道具|关键道具|物件|Props?)\s*[:：]\s*(.+)$', re.IGNORECASE)
_SHOT_HEADER_RE = re.compile(
    r'^(?:#{2,4}\s*)?(?:镜头|镜号|镜|第\s*([0-9]+)\s*镜|Shot|SHOT)\s*([0-9A-Za-z_-]+)?(?:\s*[·\-—:：|(（]\s*(.*))?$'
)
_DURATION_TOKEN_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(?:秒|s|sec|seconds?)\b', re.IGNORECASE)
_SOUND_SOURCE_RE = re.compile(
    r'^(?:音效|声音|环境音|配乐|背景音|音乐|广播|系统提示|旁白字幕|画外字幕|字幕|花字|屏幕文字|特效字幕|'
    r'出场人物|出场|人物|角色|演员|人物小传|角色设定|内景|外景|时间|地点|'
    r'画面|景别|动作|机位|运镜|备注|场次|场景|道具|关键道具|时长|'
    r'大特写|特写|近景|中近景|中景|中远景|全景|远景|大远景|空镜|主观镜头|主观视角|俯拍|仰拍|平视|推镜|拉镜|摇镜|移镜|跟拍|'
    r'SFX|Sound|Audio|BGM|Music|Caption|Subtitle|Subtitles|Super|Cast|Characters|Time|Location|Props?|Note|Action|Camera|Shot|Visual|Duration|'
    r'Close-up|Close up|Extreme close-up|Medium shot|Wide shot|Establishing shot|CU|ECU|MCU|MS|MLS|WS|EWS|POV)$',
    re.IGNORECASE,
)
_DIALOGUE_LINE_RE = re.compile(
    r'^([^:：（()）【\[<>#*\x60]{1,24}?)(\s*[（(][^()（）]{1,40}[）)])?\s*[:：]\s*(.+)$'
)
_COL_RE = re.compile(r'^([A-Z]{1,3})([1-9][0-9]*)$')

_TABLE_HEADER_SYNONYMS: dict[str, tuple[str, ...]] = {
    'scene': ('场次', '场号', '场景标题', '分场', 'scene'),
    'shot': ('镜号', '镜头号', '镜头编号', '序号', '编号', 'shot', 'shot no', 'shot#', 'no', 'no.'),
    'camera': ('景别', '机位', '运镜', '镜头景别', '景别/运镜', '景别/机位/运镜', 'shot size', 'camera', 'framing'),
    'duration': ('时长', '镜长', '秒数', '秒', '预计时长', '生成时长', 'duration', 'seconds', 'sec', 'time', '时长(秒)', '时长（秒）'),
    'visual': ('画面', '画面描述', '画面内容', '动作', '视觉', '内容描述', '内容', '分镜描述', 'visual', 'picture', 'action', 'description'),
    'characters': ('角色', '人物', '出场', '出场人物', '演员', 'character', 'characters', 'cast'),
    'speaker': ('说话人', '对白角色', '配音角色', 'speaker'),
    'dialogue': ('台词', '对白', '旁白', '独白', '解说', '台词/对白', 'dialogue', 'lines', 'line', 'speech', 'voiceover'),
    'sound': ('音效', '声音', '配乐', '音乐', '环境音', '声音/音效', 'sound', 'sfx', 'bgm', 'audio'),
    'location': ('场景', '地点', '环境', '拍摄场景', 'location', 'setting'),
    'props': ('道具', '物件', '关键道具', 'prop', 'props'),
}


def _col_index(col: str) -> int:
    value = 0
    for ch in col:
        value = value * 26 + (ord(ch) - ord('A') + 1)
    return value - 1


def _cell_str(raw) -> str:
    if isinstance(raw, dict) and 'cached' in raw:
        raw = raw['cached']
    if raw is None or isinstance(raw, bool):
        return '' if raw is None else ('TRUE' if raw else 'FALSE')
    return str(raw).strip()


def _slug_key(prefix: str, index: int, name: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_\u4e00-\u9fff]+', '_', name.strip()).strip('_')
    suffix = cleaned[:24] if cleaned else f'{index:02d}'
    return f'{prefix}_{index:02d}_{suffix}'


def parse_duration_ms(raw: str | None) -> int | None:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:ms|毫秒)', text, re.IGNORECASE)
    if match:
        ms = round(float(match.group(1)))
        return ms if ms > 0 else None
    match = re.search(r'(\d+(?:\.\d+)?)\s*(?:s|sec|seconds?|秒)?', text, re.IGNORECASE)
    if match:
        val = float(match.group(1))
        if 0 < val <= 600:
            return max(500, round(val * 1000))
    return None


def _strip_parenthetical_annotations(raw: str) -> str:
    cur = raw or ''
    prev = None
    while cur != prev:
        prev = cur
        cur = re.sub(r'[（(【\[][^()（）【\[\]】]*[）)】\]]', '', cur)
    cur = re.sub(r'[（(【\[][^()（）【\[\]】]*$', '', cur)
    cur = re.sub(r'^[^()（）【\[\]】]*[）)】\]]', '', cur)
    return cur.strip()


def split_entity_names(raw: str) -> list[str]:
    stripped = _strip_parenthetical_annotations(raw)
    parts = re.split(r'[,，、;；/|]+', stripped)
    result: list[str] = []
    for part in parts:
        cleaned = _strip_parenthetical_annotations(part).strip(" '\"\t:：")
        if cleaned and len(cleaned) <= 32 and not _SOUND_SOURCE_RE.match(cleaned) and cleaned not in result:
            result.append(cleaned)
    return result


def _header_keyword_score(norm: str, kw: str) -> int:
    trimmed = norm.rstrip('.:：#')
    kw_clean = kw.rstrip('.:：#')
    if norm == kw or trimmed == kw_clean:
        return 3
    if kw.isascii():
        if len(kw_clean) >= 2 and re.search(rf'(?<![A-Za-z0-9]){re.escape(kw_clean)}(?![A-Za-z0-9])', norm):
            return 2
        return 0
    if len(kw) >= 2 and kw in norm:
        return 2
    return 0


def _match_table_headers(cells: list[str]) -> dict[str, int]:
    candidates: list[tuple[int, int, int, str, int]] = []
    role_order = list(_TABLE_HEADER_SYNONYMS.keys())
    for col_idx, raw in enumerate(cells):
        norm = re.sub(r'\s+', ' ', raw.strip().lower())
        if not norm:
            continue
        for r_pos, (role, keywords) in enumerate(_TABLE_HEADER_SYNONYMS.items()):
            best_score = 0
            best_len = 0
            for kw in keywords:
                sc = _header_keyword_score(norm, kw)
                if sc > best_score or (sc == best_score and sc > 0 and len(kw) > best_len):
                    best_score = sc
                    best_len = len(kw)
            if best_score > 0:
                candidates.append((-best_score, -best_len, col_idx, role, r_pos))
    candidates.sort(key=lambda item: (item[0], item[1], item[4], item[2]))
    mapping: dict[str, int] = {}
    used_cols: set[int] = set()
    for _, _, col_idx, role, _ in candidates:
        if role in mapping or col_idx in used_cols:
            continue
        mapping[role] = col_idx
        used_cols.add(col_idx)
    _ = role_order
    return mapping


def is_total_row(cells: list[str]) -> bool:
    joined = ' '.join(c.strip().lower() for c in cells if c.strip())
    if not joined:
        return True
    first_nonempty = next((c.strip().lower() for c in cells if c.strip()), '')
    return first_nonempty in {'合计', '总计', '小计', '汇总', 'total', 'totals', 'sum', 'subtotal'}


def extract_table_rows(content: object) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    tables_out: list[tuple[str, list[tuple[str, list[str]]]]] = []
    if isinstance(content, dict) and 'sheets' in content:
        for sheet in content['sheets']:
            if sheet.get('hidden') or not sheet.get('cells'):
                continue
            sheet_name = sheet['name']
            by_row: dict[int, dict[int, str]] = {}
            max_col = 0
            for addr, val in sheet['cells'].items():
                m = _COL_RE.match(addr)
                if not m:
                    continue
                c_idx = _col_index(m.group(1))
                r_num = int(m.group(2))
                text_val = _cell_str(val)
                if text_val:
                    by_row.setdefault(r_num, {})[c_idx] = text_val
                    max_col = max(max_col, c_idx)
            rows_list: list[tuple[str, list[str]]] = []
            for r_num in sorted(by_row):
                row_cells = [by_row[r_num].get(i, '') for i in range(max_col + 1)]
                rows_list.append((f'{sheet_name}!R{r_num}', row_cells))
            if rows_list:
                tables_out.append((sheet_name, rows_list))
    elif isinstance(content, dict) and 'records' in content:
        rows_list = []
        for rec in content['records']:
            start_l, end_l = rec['startLine'], rec['endLine']
            loc = f'L{start_l}' if start_l == end_l else f'L{start_l}-L{end_l}'
            rows_list.append((loc, [str(f).strip() for f in rec['fields']]))
        if rows_list:
            tables_out.append(('', rows_list))
    elif isinstance(content, dict) and 'tables' in content:
        for t_idx, tbl in enumerate(content.get('tables') or (), 1):
            if not tbl.get('rows'):
                continue
            rows_list = [
                (f'T{t_idx}R{r_idx}', [str(cell).strip() for cell in row])
                for r_idx, row in enumerate(tbl['rows'], 1)
            ]
            if rows_list:
                tables_out.append(('', rows_list))
    return tables_out


def find_shot_table_header(rows: list[tuple[str, list[str]]]) -> tuple[int | None, dict[str, int]]:
    for idx, (_, cells) in enumerate(rows[:10]):
        nonempty = [c for c in cells if c.strip()]
        if len(nonempty) < 2:
            continue
        mapping = _match_table_headers(cells)
        if ('shot' in mapping and len(mapping) >= 2) or (
            len(mapping.keys() & {'visual', 'dialogue', 'duration', 'camera', 'sound'}) >= 2
        ):
            return idx, mapping
    return None, {}


def try_build_ten_column_storyboard(
    documents: list[tuple[UUID, str, object]],
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    locale: str | None,
) -> Storyboard | None:
    """Losslessly map a 10-column commercial director storyboard table without destructive LLM re-cutting."""
    for aid, _, content in documents:
        candidate_tables = (
            [parse_delimited_table_with_locators(content)] if isinstance(content, str)
            else [rows for _, rows in extract_table_rows(content)]
        )
        for rows in candidate_tables:
            parsed = parse_ten_column_director_table(
                [cells for _, cells in rows],
                source_asset_id=aid,
                row_locators=[locator for locator, _ in rows],
                locale=locale,
                explicit_title=explicit_title,
            )
            if parsed is None:
                continue
            extra_content = isinstance(content, dict) and (
                content.get('skippedTables') or str(content.get('text') or '').strip()
            )
            if len(documents) != 1 or len(candidate_tables) != 1 or extra_content:
                raise storyboard_error('storyboard_table_mixed_sources', locale)

            content_loc = parsed['contentLocale']
            copy = DRAMA_CREATION_COPY[content_loc]
            l1 = build_l1_constitution(
                aspect_ratio=style.aspectRatio,
                style_preset=style.stylePreset,
                style_prompt=style.stylePrompt,
                min_clip_sec=min(style.minClipDurationMs, style.maxClipDurationMs) // 1000,
                max_clip_sec=style.maxClipDurationMs // 1000,
                max_reference_images=style.maxReferenceImages,
                target_episode_duration_sec=(
                    style.targetEpisodeDurationSec
                    if style.targetEpisodeDurationSec is not None
                    else max(15, int(round(parsed['totalDurationMs'] / 1000.0)))
                ),
                locale=content_loc,
            )
            assets_built: list[DramaAssetSpec] = []
            for cinfo in parsed['characters']:
                desc = cinfo['roleDesc'] or copy['char_consistency_suffix'].format(name=cinfo['name'])
                assets_built.append(
                    DramaAssetSpec(
                        key=cinfo['key'],
                        kind='character',
                        name=cinfo['name'],
                        description=desc,
                        anchor=desc,
                        baseOutfit=cinfo['baseOutfit'],
                        stateOutfits=cinfo['stateOutfits'],
                        preset='three-view',
                    )
                )
            for sinfo in parsed['scenesMeta']:
                assets_built.append(
                    DramaAssetSpec(
                        key=sinfo['key'],
                        kind='scene',
                        name=sinfo['name'],
                        description=f"{sinfo['anchor']} {sinfo['spatialTopology']}".strip(),
                        anchor=sinfo['anchor'],
                        spatialTopology=sinfo['spatialTopology'],
                        timeStates=sinfo['timeStates'],
                        preset='none',
                    )
                )
            for pinfo in parsed['props']:
                assets_built.append(
                    DramaAssetSpec(
                        key=pinfo['key'],
                        kind='prop',
                        name=pinfo['name'],
                        description=pinfo['anchor'],
                        anchor=pinfo['anchor'],
                        appearingScenes=pinfo['appearingScenes'],
                        stateVariants=pinfo['stateVariants'],
                        preset='none',
                    )
                )

            scenes_built: list[Scene] = []
            for sid, sh_dicts in parsed['shotsByScene'].items():
                if not sh_dicts:
                    continue
                sc_title = parsed['sceneTitles'].get(sid, sid)
                shots_built: list[Shot] = []
                for sh_d in sh_dicts:
                    vis_summary = sh_d['firstFrame'] or sh_d['actionAndLanding'] or sc_title
                    txt_lines = [copy['visual_prefix'].format(value=vis_summary)]
                    if sh_d['dialogue']:
                        sp_lbl = sh_d['dialogueSpec'].speakerLabel if sh_d['dialogueSpec'] else ''
                        txt_lines.append(
                            f"{sp_lbl}{copy['speaker_sep']}{sh_d['dialogue']}"
                            if sp_lbl
                            else copy['dialogue_prefix'].format(value=sh_d['dialogue'])
                        )
                    if sh_d['soundAndEdit']:
                        txt_lines.append(copy['sound_prefix'].format(value=sh_d['soundAndEdit']))

                    shots_built.append(
                        Shot(
                            number=sh_d['number'],
                            shotKey=sh_d['shotKey'],
                            durationMs=sh_d['durationMs'],
                            text='\n'.join(txt_lines),
                            sources=(Citation(assetId=sh_d['sourceAssetId'], locator=sh_d['locator']),),
                            characterKeys=sh_d['characterKeys'],
                            sceneKey=sh_d['sceneKey'],
                            propKeys=sh_d['propKeys'],
                            visualPrompt=sh_d['firstFrame'] or vis_summary,
                            motionPrompt=sh_d['actionAndLanding'] or vis_summary,
                            speakerKey=sh_d['speakerKey'],
                            dialogue=sh_d['dialogue'],
                            soundCue=sh_d['soundCue'],
                            sceneId=sh_d['sceneId'],
                            segmentId=sh_d['segmentId'],
                            startTimecode=sh_d['startTimecode'],
                            compileClipDurationMs=sh_d['compileClipDurationMs'],
                            shotSizeAndAngle=sh_d['shotSizeAndAngle'],
                            shotSize=sh_d['shotSize'],
                            cameraAngle=sh_d['cameraAngle'],
                            cameraMove=sh_d['cameraMove'],
                            subjectRefs=sh_d['subjectRefs'],
                            counterpartRefs=sh_d['counterpartRefs'],
                            environmentRef=sh_d['environmentRef'],
                            propStateRefs=sh_d['propStateRefs'],
                            firstFrame=sh_d['firstFrame'] or vis_summary,
                            actionAndLanding=sh_d['actionAndLanding'] or vis_summary,
                            dialogueSpec=sh_d['dialogueSpec'],
                            soundAndEdit=sh_d['soundAndEdit'],
                            overlayText=sh_d['overlayText'],
                            overlayContinueFromPrev=sh_d['overlayContinueFromPrev'],
                            pinnedAssetRevisions=sh_d['pinnedAssetRevisions'],
                        )
                    )
                scenes_built.append(Scene(sceneId=sid, title=sc_title, shots=tuple(shots_built)))

            total_shots = sum(len(sc.shots) for sc in scenes_built)
            total_sec = round(parsed['totalDurationMs'] / 1000.0, 1)
            overview_txt = copy['overview_with_props'].format(
                scenes=len(scenes_built),
                shots=total_shots,
                seconds=total_sec,
                chars=len(parsed['characters']),
                scene_assets=len(parsed['scenesMeta']),
                props=len(parsed['props']),
            )
            return with_derived_timecodes(
                Storyboard(
                    episodeId=parsed['episodeId'],
                    idsFrozen=True,
                    title=parsed['title'],
                    overview=overview_txt,
                    scenes=tuple(scenes_built),
                    style=style,
                    assets=tuple(assets_built),
                    l1Constitution=l1,
                    l3Segments=tuple(parsed['l3Segments']),
                )
            )
    return None


def script_header(line: str, explicit_title: str | None) -> str | None:
    """Classify title metadata before speaker parsing, preserving scene and shot headings."""
    if _SCENE_HEADING_RE.match(line) or _SHOT_HEADER_RE.match(line):
        return None
    text = line.lstrip('#').strip()
    title = re.fullmatch(r'(?:Title|剧名|标题|片名)\s*[:：]\s*(.+)', text, re.I)
    if title:
        return title[1].strip()
    if re.fullmatch(r'(?:(?:Episode|Act|Chapter|Part)\s*\d+|第\s*[0-9一二三四五六七八九十百]+\s*[集幕回章])(?:\s*[:：\-—].*)?', text, re.I):
        return text
    if line.startswith('# ') or (text.startswith('《') and text.endswith('》')) or text == (explicit_title or '').strip():
        return text.strip('《》').strip()
    return None


def extract_narrative_lines(
    aid: UUID,
    content: object,
    char_keys: OrderedDict[str, DramaAssetSpec],
    prop_keys: OrderedDict[str, DramaAssetSpec],
    *,
    copy: dict[str, str] | None = None,
    explicit_title: str | None = None,
) -> tuple[str | None, list[tuple[UUID, str, str]]]:
    effective_copy = copy or DRAMA_CREATION_COPY['zh-CN']
    title_found: str | None = None
    lines_out: list[tuple[UUID, str, str]] = []

    if isinstance(content, str):
        for l_num, raw in enumerate(content.replace('\r\n', '\n').replace('\r', '\n').split('\n'), 1):
            stripped = raw.strip()
            if not stripped:
                continue
            if header := script_header(stripped, explicit_title):
                title_found = title_found or header
                continue
            lines_out.append((aid, f'L{l_num}', stripped))
        return title_found, lines_out

    if isinstance(content, dict) and 'text' in content:
        for tbl in content.get('tables') or ():
            t_rows = tbl.get('rows') or []
            if len(t_rows) >= 2:
                hdr = [str(c).strip().lower() for c in t_rows[0]]
                joined_hdr = ''.join(hdr)
                if any(k in joined_hdr for k in ('角色', '人物', 'character', 'cast')) and not any(
                    k in joined_hdr for k in ('镜号', '镜头', 'shot')
                ):
                    for row in t_rows[1:]:
                        cells = [str(c).strip() for c in row if str(c).strip()]
                        if cells:
                            cname = cells[0]
                            cdesc = '；'.join(cells[1:])
                            if cname not in char_keys and len(cname) <= 24 and not _SOUND_SOURCE_RE.match(cname):
                                key = _slug_key('char', len(char_keys) + 1, cname)
                                char_keys[cname] = DramaAssetSpec(
                                    key=key,
                                    kind='character',
                                    name=cname,
                                    description=cdesc or effective_copy['char_consistency_suffix'].format(name=cname),
                                    preset='three-view',
                                )
                elif any(k in joined_hdr for k in ('道具', '物件', 'prop')) and not any(
                    k in joined_hdr for k in ('镜号', '镜头', 'shot')
                ):
                    for row in t_rows[1:]:
                        cells = [str(c).strip() for c in row if str(c).strip()]
                        if cells:
                            pname = cells[0]
                            pdesc = '；'.join(cells[1:])
                            if pname not in prop_keys and len(pname) <= 32:
                                key = _slug_key('prop', len(prop_keys) + 1, pname)
                                prop_keys[pname] = DramaAssetSpec(
                                    key=key,
                                    kind='prop',
                                    name=pname,
                                    description=pdesc or effective_copy['prop_consistency_suffix'].format(name=pname),
                                    preset='none',
                                )

        heading_levels = {
            h['textLine']: (h['level'], h['paragraph'])
            for h in content.get('headings') or ()
        }
        raw_lines = (content.get('text') or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
        for l_num, raw in enumerate(raw_lines, 1):
            stripped = raw.strip()
            if not stripped:
                continue
            h_info = heading_levels.get(l_num)
            loc = f'P{h_info[1]}' if h_info else f'L{l_num}'
            if h_info and h_info[0] == 1 and not _SCENE_HEADING_RE.match(stripped) and not title_found:
                title_found = script_header(stripped, explicit_title) or stripped.lstrip('#').strip()
                continue
            if header := script_header(stripped, explicit_title):
                title_found = title_found or header
                continue
            if h_info and h_info[0] >= 2 and not stripped.startswith('#'):
                stripped = f'## {stripped}'
            lines_out.append((aid, loc, stripped))
        return title_found, lines_out

    if isinstance(content, dict) and 'sheets' in content:
        for sheet in content['sheets']:
            if sheet.get('hidden') or not sheet.get('cells'):
                continue
            sheet_name = sheet['name']
            by_row: dict[int, list[tuple[int, str, str]]] = {}
            for addr, val in sheet['cells'].items():
                m = _COL_RE.match(addr)
                if not m:
                    continue
                text_val = _cell_str(val)
                if text_val:
                    by_row.setdefault(int(m.group(2)), []).append((_col_index(m.group(1)), addr, text_val))
            for r_num in sorted(by_row):
                ordered_cells = sorted(by_row[r_num], key=lambda x: x[0])
                first_addr = ordered_cells[0][1]
                joined = ' '.join(item[2] for item in ordered_cells)
                lines_out.append((aid, f'{sheet_name}!{first_addr}', joined))
        return title_found, lines_out

    if isinstance(content, dict) and 'records' in content:
        for rec in content['records']:
            joined = ' '.join(str(f).strip() for f in rec['fields'] if str(f).strip())
            if joined:
                lines_out.append((aid, f"L{rec['startLine']}", joined))
    return title_found, lines_out


def split_narrative_into_scenes(
    lines: list[tuple[UUID, str, str]],
    *,
    ensure_character,
    ensure_scene_asset,
    ensure_prop,
    prop_keys: OrderedDict[str, DramaAssetSpec] | None = None,
    sound_cues_by_shot: dict[str, list[tuple[str, Citation]]],
    start_scene_index: int = 1,
    start_shot_index: int = 0,
    copy: dict[str, str] | None = None,
) -> list[Scene]:
    effective_copy = copy or DRAMA_CREATION_COPY['zh-CN']
    known_props = prop_keys if prop_keys is not None else OrderedDict()
    raw_scenes: list[dict] = []

    def current_scene() -> dict:
        if not raw_scenes:
            raw_scenes.append({'title': effective_copy['default_scene_title'], 'cast': [], 'props': [], 'lines': []})
        return raw_scenes[-1]

    for aid, loc, line in lines:
        if script_header(line, None):
            continue
        if _SCENE_HEADING_RE.match(line) or (line.startswith('## ') and len(line) <= 80):
            heading = line.lstrip('#').strip()
            raw_scenes.append({'title': heading[:100], 'cast': [], 'props': [], 'lines': []})
            continue
        cast_match = _CAST_LINE_RE.match(line)
        if cast_match:
            sc = current_scene()
            for cname in split_entity_names(cast_match.group(1)):
                if not _SOUND_SOURCE_RE.match(cname):
                    ensure_character(cname)
                    if cname not in sc['cast']:
                        sc['cast'].append(cname)
            continue
        prop_match = _PROP_LINE_RE.match(line)
        if prop_match:
            sc = current_scene()
            for pname in split_entity_names(prop_match.group(1)):
                ensure_prop(pname)
                if pname not in sc['props']:
                    sc['props'].append(pname)
            continue
        current_scene()['lines'].append((aid, loc, line))

    scenes_out: list[Scene] = []
    global_shot_counter = start_shot_index

    for local_sc_idx, sc in enumerate(raw_scenes):
        if not sc['lines']:
            continue
        sc_idx = start_scene_index + local_sc_idx
        sc_title = sc['title']
        sc_asset_key = ensure_scene_asset(sc_title)
        scene_cast = list(sc['cast'])

        has_explicit_shots = any(_SHOT_HEADER_RE.match(line) for _, _, line in sc['lines'])
        beats: list[dict] = []

        if has_explicit_shots:
            for aid, loc, line in sc['lines']:
                m_sh = _SHOT_HEADER_RE.match(line)
                if m_sh:
                    num_label = (m_sh.group(1) or m_sh.group(2) or f'{len(beats) + 1:02d}').strip()
                    rest = (m_sh.group(3) or '').strip()
                    dur_match = _DURATION_TOKEN_RE.search(line)
                    explicit_ms = round(float(dur_match.group(1)) * 1000) if dur_match else None
                    rest_clean = _DURATION_TOKEN_RE.sub('', rest).strip(' ·-—:：|()（）')
                    beats.append(
                        {
                            'number': num_label,
                            'explicit_ms': explicit_ms,
                            'entries': [(aid, loc, rest_clean)] if rest_clean else [],
                            'citations': [Citation(assetId=aid, locator=loc)],
                        }
                    )
                else:
                    if not beats:
                        beats.append({'number': '01', 'explicit_ms': None, 'entries': [], 'citations': []})
                    beats[-1]['entries'].append((aid, loc, line))
                    cit = Citation(assetId=aid, locator=loc)
                    if cit not in beats[-1]['citations']:
                        beats[-1]['citations'].append(cit)
        else:
            pending_actions: list[tuple[UUID, str, str]] = []
            pending_sounds: list[tuple[UUID, str, str]] = []

            def flush_beat(dialogue_entry: tuple[UUID, str, str, str] | None = None):
                if not pending_actions and not pending_sounds and dialogue_entry is None:
                    return
                entries: list[tuple[UUID, str, str]] = [*pending_actions, *pending_sounds]
                cits: list[Citation] = []
                for a_id, l_loc, _ in entries:
                    c = Citation(assetId=a_id, locator=l_loc)
                    if c not in cits:
                        cits.append(c)
                if dialogue_entry is not None:
                    d_aid, d_loc, speaker, spoken = dialogue_entry
                    entries.append((d_aid, d_loc, f"{speaker}{effective_copy['speaker_sep']}{spoken}"))
                    c = Citation(assetId=d_aid, locator=d_loc)
                    if c not in cits:
                        cits.append(c)
                beats.append(
                    {
                        'number': f'{len(beats) + 1:02d}',
                        'explicit_ms': None,
                        'entries': entries,
                        'citations': cits,
                    }
                )
                pending_actions.clear()
                pending_sounds.clear()

            for aid, loc, line in sc['lines']:
                if line.startswith(('【', '[')) and line.endswith(('】', ']')):
                    pending_sounds.append((aid, loc, line))
                    continue
                m_dlg = _DIALOGUE_LINE_RE.match(line)
                if m_dlg and not line.startswith(('△', '▲')) and not _SOUND_SOURCE_RE.match(m_dlg.group(1).strip()):
                    speaker = m_dlg.group(1).strip()
                    delivery = (m_dlg.group(2) or '').strip()
                    spoken = m_dlg.group(3).strip().strip('“”"\'')
                    if delivery:
                        pending_actions.append((aid, loc, f'△ {speaker}{delivery}'))
                    flush_beat((aid, loc, speaker, spoken))
                    continue
                if len(pending_actions) >= 1:
                    flush_beat()
                pending_actions.append((aid, loc, line))
            flush_beat()

        scene_shots: list[Shot] = []
        for beat in beats:
            global_shot_counter += 1
            num_str = str(beat['number'])[:100]
            action_parts: list[str] = []
            sound_parts: list[str] = []
            speaker_dialogue_pairs: list[tuple[str, str]] = []
            appearing_chars: list[str] = []
            inline_prop_keys: list[str] = []

            for _, _, entry_line in beat['entries']:
                if not entry_line:
                    continue
                if entry_line.startswith(('【', '[')) and entry_line.endswith(('】', ']')):
                    sound_parts.append(entry_line.strip('【】[]').strip())
                    continue
                in_prop = _PROP_LINE_RE.match(entry_line)
                if in_prop:
                    for pname in split_entity_names(in_prop.group(1)):
                        pk = ensure_prop(pname)
                        if pk not in inline_prop_keys:
                            inline_prop_keys.append(pk)
                    continue
                m_dlg = _DIALOGUE_LINE_RE.match(entry_line)
                if m_dlg and not entry_line.startswith(('△', '▲')) and not _SOUND_SOURCE_RE.match(m_dlg.group(1).strip()):
                    sp = m_dlg.group(1).strip()
                    body = m_dlg.group(3).strip().strip('“”"\'')
                    ensure_character(sp)
                    if sp not in appearing_chars:
                        appearing_chars.append(sp)
                    if body:
                        speaker_dialogue_pairs.append((sp, body))
                    continue
                clean_act = entry_line.lstrip('△▲ ').strip()
                if clean_act:
                    action_parts.append(clean_act)

            join_sep = '，' if effective_copy['speaker_sep'] == '：' else ', '
            full_action_text = join_sep.join(action_parts)
            for known_c in scene_cast:
                if known_c in full_action_text and known_c not in appearing_chars:
                    appearing_chars.append(known_c)

            distinct_speakers = list(dict.fromkeys(sp for sp, _ in speaker_dialogue_pairs if sp))
            speaker_name: str | None = distinct_speakers[0] if len(distinct_speakers) == 1 else None
            sp_key = ensure_character(speaker_name) if speaker_name else None

            shot_char_keys = [ensure_character(c) for c in appearing_chars]
            if sp_key and sp_key not in shot_char_keys:
                shot_char_keys.append(sp_key)

            if len(distinct_speakers) > 1:
                sep = effective_copy['speaker_sep']
                dialogue_joined = '\n'.join(f'{sp}{sep}{body}' for sp, body in speaker_dialogue_pairs if body).strip()
            else:
                dialogue_joined = ' '.join(body for _, body in speaker_dialogue_pairs if body).strip()

            shot_prop_keys = list(inline_prop_keys)
            search_haystack = f'{full_action_text} {dialogue_joined}'
            for kp_name, kp_spec in known_props.items():
                if kp_name and kp_name in search_haystack and kp_spec.key not in shot_prop_keys:
                    shot_prop_keys.append(kp_spec.key)

            extra_cues = [*sound_cues_by_shot.get(num_str, []), *sound_cues_by_shot.get('*', [])]
            cits = list(beat['citations'])
            for cue_txt, cit in extra_cues:
                sound_parts.append(cue_txt)
                if cit not in cits:
                    cits.append(cit)
            sound_joined = '；'.join(s for s in sound_parts if s).strip()

            if beat['explicit_ms'] is not None and beat['explicit_ms'] > 0:
                dur_ms = beat['explicit_ms']
            elif dialogue_joined:
                est_ms = estimate_dialogue_duration_ms(dialogue_joined)
                dur_ms = max(2500, int(math.ceil((est_ms + 600) / 500.0) * 500))
            else:
                dur_ms = 3000

            visual_desc = full_action_text or effective_copy['fallback_visual'].format(
                actor=speaker_name or (distinct_speakers[0] if distinct_speakers else effective_copy['default_performer']),
                scene=sc_title,
            )
            card_lines: list[str] = [effective_copy['visual_prefix'].format(value=visual_desc)]
            if dialogue_joined:
                if len(distinct_speakers) > 1:
                    card_lines.append(dialogue_joined)
                elif speaker_name:
                    card_lines.append(f"{speaker_name}{effective_copy['speaker_sep']}{dialogue_joined}")
                else:
                    card_lines.append(effective_copy['dialogue_prefix'].format(value=dialogue_joined))
            if sound_joined:
                card_lines.append(effective_copy['sound_prefix'].format(value=sound_joined))

            scene_shots.append(
                Shot(
                    number=num_str,
                    durationMs=dur_ms,
                    text='\n'.join(card_lines),
                    sources=tuple(cits),
                    shotKey=f's{sc_idx:02d}_sh{global_shot_counter:03d}',
                    characterKeys=tuple(shot_char_keys),
                    sceneKey=sc_asset_key,
                    propKeys=tuple(shot_prop_keys),
                    visualPrompt=static_opening_frame(visual_desc),
                    motionPrompt=visual_desc,
                    speakerKey=sp_key,
                    dialogue=dialogue_joined or None,
                    soundCue=sound_joined or None,
                )
            )

        if scene_shots:
            scenes_out.append(Scene(title=sc_title, shots=tuple(scene_shots)))

    return scenes_out


def build_rule_draft_storyboard(
    documents: list[tuple[UUID, str, object]],
    *,
    explicit_title: str | None,
    style: DramaStyleSpec,
    locale: str | None = None,
) -> Storyboard:
    primary_id, primary_name, _ = documents[0]
    sample_texts: list[str] = [explicit_title or '', Path(primary_name).stem]
    for _, _, doc_body in documents[:3]:
        if isinstance(doc_body, str):
            sample_texts.append(doc_body[:1200])
        elif isinstance(doc_body, dict):
            sample_texts.append(json.dumps(doc_body, ensure_ascii=False)[:1200])
    content_locale = infer_drama_locale(*sample_texts, fallback=locale)
    copy = DRAMA_CREATION_COPY[content_locale]
    stem_title = Path(primary_name).stem.strip() or copy['default_drama_title']

    char_keys: OrderedDict[str, DramaAssetSpec] = OrderedDict()
    scene_keys: OrderedDict[str, DramaAssetSpec] = OrderedDict()
    prop_keys: OrderedDict[str, DramaAssetSpec] = OrderedDict()
    default_char_suffix_end = copy['char_consistency_suffix'].format(name='')

    def ensure_character(name: str, desc: str = '') -> str:
        norm = _strip_parenthetical_annotations(name).strip() or name.strip()
        if norm not in char_keys:
            if '·' not in norm and '・' not in norm and len(norm) >= 2:
                dot_matches = [
                    existing for existing in char_keys
                    if re.split(r'[·・]', existing, maxsplit=1)[0].strip() == norm
                ]
                if len(dot_matches) == 1:
                    norm = dot_matches[0]
        if norm not in char_keys:
            key = _slug_key('char', len(char_keys) + 1, norm)
            char_keys[norm] = DramaAssetSpec(
                key=key,
                kind='character',
                name=norm,
                description=desc.strip() or copy['char_consistency_suffix'].format(name=norm),
                preset='three-view',
            )
        elif desc.strip() and default_char_suffix_end and char_keys[norm].description.endswith(default_char_suffix_end):
            char_keys[norm] = char_keys[norm].model_copy(update={'description': desc.strip()})
        return char_keys[norm].key

    def ensure_scene_asset(name: str, desc: str = '') -> str:
        norm = name.strip()
        if norm not in scene_keys:
            key = _slug_key('scene', len(scene_keys) + 1, norm)
            scene_keys[norm] = DramaAssetSpec(
                key=key,
                kind='scene',
                name=norm,
                description=desc.strip() or copy['scene_consistency_suffix'].format(name=norm),
                preset='none',
            )
        return scene_keys[norm].key

    def ensure_prop(name: str, desc: str = '') -> str:
        norm = name.strip()
        if norm not in prop_keys:
            key = _slug_key('prop', len(prop_keys) + 1, norm)
            prop_keys[norm] = DramaAssetSpec(
                key=key,
                kind='prop',
                name=norm,
                description=desc.strip() or copy['prop_consistency_suffix'].format(name=norm),
                preset='none',
            )
        return prop_keys[norm].key

    raw_scene_segments: list[tuple[str, list[Shot] | list[tuple[UUID, str, str]], str]] = []
    sound_cues_by_shot: dict[str, list[tuple[str, Citation]]] = {}
    pending_sound_cues: list[tuple[str, str, str, str, Citation]] = []
    inferred_title: str | None = None

    for aid, _, content in documents:
        rows_with_locators = extract_table_rows(content)
        parsed_shot_table = False
        parsed_sound_table = False
        doc_contiguous_tables: list[tuple[str, list[Shot]]] = []

        for table_label, rows in rows_with_locators:
            header_idx, col_map = find_shot_table_header(rows)
            if header_idx is None:
                continue
            if 'sound' in col_map and 'visual' not in col_map and 'dialogue' not in col_map:
                parsed_sound_table = True
                shot_col_idx = col_map.get('shot')
                scene_col_idx = col_map.get('scene')
                current_sound_scene = ''
                for locator, cells in rows[header_idx + 1:]:
                    if is_total_row(cells):
                        continue
                    if scene_col_idx is not None and scene_col_idx < len(cells) and cells[scene_col_idx].strip():
                        current_sound_scene = cells[scene_col_idx].strip()
                    cue_text = ' · '.join(
                        c.strip()
                        for idx, c in enumerate(cells)
                        if idx not in {shot_col_idx, scene_col_idx} and c.strip()
                    )
                    shot_ref = cells[shot_col_idx].strip() if shot_col_idx is not None and shot_col_idx < len(cells) else ''
                    if cue_text:
                        pending_sound_cues.append(
                            (
                                current_sound_scene if scene_col_idx is not None else '',
                                table_label.strip(),
                                shot_ref or '*',
                                cue_text,
                                Citation(assetId=aid, locator=locator),
                            )
                        )
                continue

            if 'shot' in col_map or ('visual' in col_map and ('duration' in col_map or 'dialogue' in col_map)):
                parsed_shot_table = True
                current_scene_title = table_label or copy['default_scene_title']
                shot_counter = 0
                for locator, cells in rows[header_idx + 1:]:
                    if is_total_row(cells):
                        continue

                    def get_col(role: str) -> str:
                        idx = col_map.get(role)
                        return cells[idx].strip() if idx is not None and idx < len(cells) else ''

                    scene_cell = get_col('scene')
                    if scene_cell:
                        current_scene_title = scene_cell
                    shot_num = get_col('shot')
                    visual = get_col('visual')
                    camera = get_col('camera')
                    dialogue_raw = get_col('dialogue')
                    speaker_raw = get_col('speaker')
                    chars_raw = get_col('characters')
                    sound = get_col('sound')
                    dur_raw = get_col('duration')
                    loc_raw = get_col('location')
                    props_raw = get_col('props')

                    if not any((shot_num, visual, dialogue_raw, sound)):
                        continue
                    shot_counter += 1
                    label_num = shot_num or f'{shot_counter:02d}'

                    shot_char_keys: list[str] = []
                    for cname in split_entity_names(chars_raw):
                        if not _SOUND_SOURCE_RE.match(cname):
                            ck = ensure_character(cname)
                            if ck not in shot_char_keys:
                                shot_char_keys.append(ck)

                    parsed_speakers: list[tuple[str, str]] = []
                    if dialogue_raw and not speaker_raw:
                        dlg_lines = [ln.strip() for ln in dialogue_raw.splitlines() if ln.strip()]
                        all_matched = True
                        for dln in dlg_lines:
                            m_sp = _DIALOGUE_LINE_RE.match(dln)
                            if m_sp and not _SOUND_SOURCE_RE.match(m_sp.group(1).strip()):
                                parsed_speakers.append((m_sp.group(1).strip(), m_sp.group(3).strip().strip('“”"\'')))
                            else:
                                all_matched = False
                                break
                        if not all_matched:
                            parsed_speakers.clear()
                    elif speaker_raw:
                        sp_names = [n for n in split_entity_names(speaker_raw) if not _SOUND_SOURCE_RE.match(n)]
                        dlg_lines = [ln.strip() for ln in dialogue_raw.splitlines() if ln.strip()]
                        if len(sp_names) > 1 and len(dlg_lines) == len(sp_names):
                            for sp_n, dln in zip(sp_names, dlg_lines):
                                m_sp = _DIALOGUE_LINE_RE.match(dln)
                                body = m_sp.group(3).strip().strip('“”"\'') if m_sp else dln.strip('“”"\'')
                                parsed_speakers.append((sp_n, body))
                        elif sp_names:
                            for sp_n in sp_names:
                                ck = ensure_character(sp_n)
                                if ck not in shot_char_keys:
                                    shot_char_keys.append(ck)
                            if len(sp_names) == 1 and dialogue_raw:
                                parsed_speakers.append((sp_names[0], dialogue_raw.strip().strip('“”"\'')))

                    distinct_speakers = list(dict.fromkeys(sp for sp, _ in parsed_speakers if sp))
                    for sp_n in distinct_speakers:
                        ck = ensure_character(sp_n)
                        if ck not in shot_char_keys:
                            shot_char_keys.append(ck)

                    speaker_key: str | None = None
                    speaker_name = ''
                    if len(distinct_speakers) == 1 and len(parsed_speakers) >= 1:
                        speaker_name = distinct_speakers[0]
                        speaker_key = ensure_character(speaker_name)
                        dialogue = ' '.join(body for _, body in parsed_speakers if body).strip()
                    elif len(distinct_speakers) > 1:
                        speaker_key = None
                        sep = copy['speaker_sep']
                        dialogue = '\n'.join(f'{sp}{sep}{body}' for sp, body in parsed_speakers if body).strip()
                    else:
                        dialogue = dialogue_raw.strip()

                    scene_asset_name = loc_raw or current_scene_title
                    s_asset_key = ensure_scene_asset(scene_asset_name) if scene_asset_name else None
                    shot_prop_keys: list[str] = []
                    for pname in split_entity_names(props_raw):
                        pk = ensure_prop(pname)
                        if pk not in shot_prop_keys:
                            shot_prop_keys.append(pk)
                    combined_shot_text = f'{visual} {dialogue}'
                    for known_pname, known_pspec in prop_keys.items():
                        if known_pname and known_pname in combined_shot_text and known_pspec.key not in shot_prop_keys:
                            shot_prop_keys.append(known_pspec.key)

                    dur_ms = parse_duration_ms(dur_raw)
                    if dur_ms is None:
                        if dialogue:
                            est = estimate_dialogue_duration_ms(dialogue)
                            dur_ms = max(2500, int(math.ceil((est + 600) / 500.0) * 500))
                        else:
                            dur_ms = 3000

                    join_sep = '，' if content_locale == 'zh-CN' else ', '
                    visual_clean = join_sep.join(p for p in (camera, visual) if p) or copy['fallback_visual'].format(
                        actor=speaker_name or copy['default_performer'],
                        scene=scene_asset_name,
                    )
                    text_lines = []
                    if camera:
                        text_lines.append(copy['framing_prefix'].format(value=camera))
                    if visual:
                        text_lines.append(copy['visual_prefix'].format(value=visual))
                    if dialogue:
                        if len(distinct_speakers) > 1:
                            text_lines.append(dialogue)
                        elif speaker_name:
                            text_lines.append(f"{speaker_name}{copy['speaker_sep']}{dialogue}")
                        else:
                            text_lines.append(copy['dialogue_prefix'].format(value=dialogue))
                    if sound:
                        text_lines.append(copy['sound_prefix'].format(value=sound))
                    if not text_lines:
                        text_lines.append(visual_clean)

                    shot_obj = Shot(
                        number=label_num[:100],
                        durationMs=dur_ms,
                        text='\n'.join(text_lines),
                        sources=(Citation(assetId=aid, locator=locator[:100]),),
                        characterKeys=tuple(shot_char_keys),
                        sceneKey=s_asset_key,
                        propKeys=tuple(shot_prop_keys),
                        visualPrompt=static_opening_frame(visual_clean),
                        motionPrompt=visual_clean,
                        speakerKey=speaker_key,
                        dialogue=dialogue or None,
                        soundCue=sound or None,
                    )
                    if doc_contiguous_tables and doc_contiguous_tables[-1][0] == current_scene_title:
                        doc_contiguous_tables[-1][1].append(shot_obj)
                    else:
                        doc_contiguous_tables.append((current_scene_title, [shot_obj]))

        for sc_t, sc_s in doc_contiguous_tables:
            raw_scene_segments.append(('table', sc_s, sc_t))

        is_docx_with_prose = isinstance(content, dict) and 'text' in content and bool(str(content.get('text') or '').strip())
        if (not parsed_shot_table and not parsed_sound_table) or is_docx_with_prose:
            doc_title_found, lines_with_loc = extract_narrative_lines(
                aid, content, char_keys, prop_keys, copy=copy, explicit_title=explicit_title
            )
            if doc_title_found and not inferred_title:
                inferred_title = doc_title_found
            if lines_with_loc and (
                (not parsed_shot_table and not parsed_sound_table)
                or any(_SCENE_HEADING_RE.match(ln) or _SHOT_HEADER_RE.match(ln) for _, _, ln in lines_with_loc)
            ):
                raw_scene_segments.append(('narrative', lines_with_loc, ''))

    scenes_out: list[Scene] = []
    global_idx = 0

    for seg_kind, seg_data, seg_title in raw_scene_segments:
        if seg_kind == 'table':
            sc_idx = len(scenes_out) + 1
            updated_shots: list[Shot] = []
            for sh in seg_data:  # type: ignore[union-attr]
                global_idx += 1
                extra_cues = [*sound_cues_by_shot.get(sh.number, []), *sound_cues_by_shot.get('*', [])]
                extra_sources = list(sh.sources)
                sound_val = sh.soundCue
                if extra_cues:
                    cue_texts = [c[0] for c in extra_cues]
                    sound_val = '；'.join([*([sound_val] if sound_val else []), *cue_texts])
                    for _, cit in extra_cues:
                        if cit not in extra_sources:
                            extra_sources.append(cit)
                updated_props = list(sh.propKeys)
                for kp_name, kp_spec in prop_keys.items():
                    if kp_name and kp_name in sh.text and kp_spec.key not in updated_props:
                        updated_props.append(kp_spec.key)
                updated_shots.append(
                    sh.model_copy(
                        update={
                            'shotKey': f's{sc_idx:02d}_sh{global_idx:03d}',
                            'soundCue': sound_val,
                            'sources': tuple(extra_sources),
                            'propKeys': tuple(updated_props),
                        }
                    )
                )
            scenes_out.append(Scene(title=seg_title[:100], shots=tuple(updated_shots)))
        else:
            narr_scenes = split_narrative_into_scenes(
                seg_data,  # type: ignore[arg-type]
                ensure_character=ensure_character,
                ensure_scene_asset=ensure_scene_asset,
                ensure_prop=ensure_prop,
                prop_keys=prop_keys,
                sound_cues_by_shot=sound_cues_by_shot,
                start_scene_index=len(scenes_out) + 1,
                start_shot_index=global_idx,
                copy=copy,
            )
            for ns in narr_scenes:
                global_idx += len(ns.shots)
                scenes_out.append(ns)

    if pending_sound_cues and scenes_out:
        def _norm_sc_label(val: str) -> str:
            return re.sub(r'[\s·—:：()（）]+', '', val.strip().lower())

        def _strip_sound_table_suffix(val: str) -> str:
            return re.sub(
                r'(?:[\s_\-·]*(?:sfx|sound|audio|cues|音效表|音效|声音表|声音))+$',
                '',
                val.strip(),
                flags=re.IGNORECASE,
            ).strip()

        def _matches_scene(query: str, sc_idx: int, sc: Scene) -> bool:
            q_norm = _norm_sc_label(query)
            if not q_norm:
                return False
            t_norm = _norm_sc_label(sc.title)
            sid_norm = _norm_sc_label(sc.sceneId or f'1-{sc_idx}')
            if q_norm in {t_norm, sid_norm, str(sc_idx), f'1-{sc_idx}'}:
                return True
            if q_norm in {f'scene{sc_idx}', f'场{sc_idx}', f'第{sc_idx}场'}:
                return True
            if t_norm and (q_norm == t_norm or t_norm.endswith(q_norm)):
                return True
            return False

        per_shot_cues: dict[tuple[int, int], list[tuple[str, Citation]]] = {}
        for explicit_sc, tbl_hint, shot_ref, cue_text, cit in pending_sound_cues:
            cand_scene_indices: list[int]
            target_shot = shot_ref
            cleaned_hint = _strip_sound_table_suffix(tbl_hint) if tbl_hint else ''
            has_scoped_scene = False
            if explicit_sc:
                has_scoped_scene = True
                cand_scene_indices = [
                    i for i, sc in enumerate(scenes_out) if _matches_scene(explicit_sc, i + 1, sc)
                ]
                if not cand_scene_indices:
                    raise storyboard_error('storyboard_sound_cue_unresolved', shot=f'{explicit_sc}:{shot_ref}')
            elif cleaned_hint and any(_matches_scene(cleaned_hint, i + 1, sc) for i, sc in enumerate(scenes_out)):
                has_scoped_scene = True
                cand_scene_indices = [
                    i for i, sc in enumerate(scenes_out) if _matches_scene(cleaned_hint, i + 1, sc)
                ]
            else:
                cand_scene_indices = list(range(len(scenes_out)))

            matched_targets: list[tuple[int, int]] = []
            if target_shot == '*':
                for s_i in cand_scene_indices:
                    for sh_i in range(len(scenes_out[s_i].shots)):
                        matched_targets.append((s_i, sh_i))
            else:
                for s_i in cand_scene_indices:
                    for sh_i, sh in enumerate(scenes_out[s_i].shots):
                        if sh.number == target_shot:
                            matched_targets.append((s_i, sh_i))
                if not matched_targets:
                    m_pref = re.match(r'^(?:(\d+)-)?(\d+)-(.+)$', target_shot)
                    if m_pref:
                        pref_sc_idx = int(m_pref.group(2)) - 1
                        local_num = m_pref.group(3).strip()
                        if pref_sc_idx in cand_scene_indices and 0 <= pref_sc_idx < len(scenes_out):
                            for sh_i, sh in enumerate(scenes_out[pref_sc_idx].shots):
                                if sh.number == local_num:
                                    matched_targets.append((pref_sc_idx, sh_i))
                if not matched_targets:
                    scope_prefix = explicit_sc or (tbl_hint if has_scoped_scene else '')
                    err_shot = f'{scope_prefix}:{target_shot}' if scope_prefix else target_shot
                    raise storyboard_error('storyboard_sound_cue_unresolved', shot=err_shot)
                if len(matched_targets) > 1:
                    raise storyboard_error('storyboard_sound_cue_ambiguous', shot=target_shot)

            for pos in matched_targets:
                per_shot_cues.setdefault(pos, []).append((cue_text, cit))

        if per_shot_cues:
            rebuilt_scenes: list[Scene] = []
            for s_i, sc in enumerate(scenes_out):
                sc_shots_updated: list[Shot] = []
                changed = False
                for sh_i, sh in enumerate(sc.shots):
                    cues = per_shot_cues.get((s_i, sh_i))
                    if not cues:
                        sc_shots_updated.append(sh)
                        continue
                    changed = True
                    cue_texts = [c[0] for c in cues]
                    sound_val = '；'.join([*([sh.soundCue] if sh.soundCue else []), *cue_texts])
                    extra_sources = list(sh.sources)
                    for _, cit in cues:
                        if cit not in extra_sources:
                            extra_sources.append(cit)
                    text_lines = sh.text.splitlines()
                    sound_line = copy['sound_prefix'].format(value=sound_val)
                    sound_head = copy['sound_prefix'].format(value='').rstrip()
                    replaced_line = False
                    if sound_head:
                        for ln_i, ln in enumerate(text_lines):
                            if ln.startswith(sound_head):
                                text_lines[ln_i] = sound_line
                                replaced_line = True
                                break
                    if not replaced_line:
                        text_lines.append(sound_line)
                    sc_shots_updated.append(
                        sh.model_copy(
                            update={
                                'soundCue': sound_val,
                                'sources': tuple(extra_sources),
                                'text': '\n'.join(text_lines),
                            }
                        )
                    )
                rebuilt_scenes.append(
                    sc.model_copy(update={'shots': tuple(sc_shots_updated)}) if changed else sc
                )
            scenes_out = rebuilt_scenes

    if not scenes_out:
        fallback_scene_key = ensure_scene_asset(copy['main_scene_name'])
        scenes_out = [
            Scene(
                title=copy['default_scene_title'],
                shots=(
                    Shot(
                        number='01',
                        durationMs=3000,
                        text=stem_title,
                        sources=(Citation(assetId=primary_id, locator='L1'),),
                        shotKey='s01_sh001',
                        sceneKey=fallback_scene_key,
                        visualPrompt=stem_title,
                        motionPrompt=stem_title,
                    ),
                ),
            )
        ]

    final_title = ((explicit_title or '').strip() or inferred_title or stem_title)[:100]
    all_assets = (*char_keys.values(), *scene_keys.values(), *prop_keys.values())
    total_shots = sum(len(s.shots) for s in scenes_out)
    total_sec = round(sum(sh.durationMs for s in scenes_out for sh in s.shots) / 1000.0, 1)
    if prop_keys:
        overview = copy['overview_with_props'].format(
            scenes=len(scenes_out),
            shots=total_shots,
            seconds=total_sec,
            chars=len(char_keys),
            scene_assets=len(scene_keys),
            props=len(prop_keys),
        )
    else:
        overview = copy['overview_no_props'].format(
            scenes=len(scenes_out),
            shots=total_shots,
            seconds=total_sec,
            chars=len(char_keys),
            scene_assets=len(scene_keys),
        )
    l1_const = build_l1_constitution(
        aspect_ratio=style.aspectRatio,
        style_preset=style.stylePreset,
        style_prompt=style.stylePrompt,
        min_clip_sec=min(style.minClipDurationMs, style.maxClipDurationMs) // 1000,
        max_clip_sec=style.maxClipDurationMs // 1000,
        max_reference_images=style.maxReferenceImages,
        target_episode_duration_sec=(
            style.targetEpisodeDurationSec if style.targetEpisodeDurationSec is not None else 90
        ),
        locale=content_locale,
    )
    enriched_assets = tuple(
        a.model_copy(update={'anchor': a.anchor or a.description})
        for a in all_assets
    )
    key_to_name = {a.key: a.name for a in enriched_assets}
    enriched_scenes: list[Scene] = []
    rule_segments: list[L3Segment] = []
    for s_idx, sc in enumerate(scenes_out, 1):
        sc_id = sc.sceneId or f'1-{s_idx}'
        seg_id = f'{sc_id}-seg1'
        sc_dur_sec = max(4, round(sum(sh.durationMs for sh in sc.shots) / 1000.0))
        rule_segments.append(
            L3Segment(
                id=seg_id,
                sceneId=sc_id,
                sceneTitle=sc.title,
                function='setup' if content_locale == 'en-US' else '铺垫',
                event=sc.title,
                emotionCurve='Start -> End' if content_locale == 'en-US' else '起点→落点',
                budgetSec=min(180, max(4, sc_dur_sec)),
                sourceLocators=tuple(
                    dict.fromkeys(
                        src.locator
                        for sh in sc.shots
                        for src in sh.sources
                        if src.locator
                    )
                ),
            )
        )
        new_shots: list[Shot] = []
        for sh in sc.shots:
            subj_refs = tuple(ShotAssetStateRef(assetKey=f'@{ck}') for ck in sh.characterKeys)
            env_ref = ShotAssetStateRef(assetKey=f'@{sh.sceneKey}') if sh.sceneKey else None
            pinned = {ck: 1 for ck in sh.characterKeys}
            if sh.sceneKey:
                pinned[sh.sceneKey] = 1
            for pk in sh.propKeys:
                pinned[pk] = 1
            dlg_spec = (
                ShotDialogueSpec(
                    speakerRef=f'@{sh.speakerKey}' if sh.speakerKey else None,
                    speakerLabel=key_to_name.get(sh.speakerKey or '', sh.speakerKey),
                    deliveryMode='on_screen',
                    line=sh.dialogue,
                )
                if sh.dialogue
                else None
            )
            new_shots.append(
                sh.model_copy(
                    update={
                        'segmentId': sh.segmentId or seg_id,
                        'shotSizeAndAngle': sh.shotSizeAndAngle or ('Medium shot · Eye level' if content_locale == 'en-US' else '中景·平视'),
                        'cameraMove': sh.cameraMove or ('Fixed' if content_locale == 'en-US' else '固定'),
                        'subjectRefs': sh.subjectRefs or subj_refs,
                        'environmentRef': sh.environmentRef or env_ref,
                        'firstFrame': sh.firstFrame or sh.visualPrompt,
                        'actionAndLanding': sh.actionAndLanding or sh.motionPrompt,
                        'dialogueSpec': sh.dialogueSpec or dlg_spec,
                        'soundAndEdit': sh.soundAndEdit or sh.soundCue,
                        'pinnedAssetRevisions': sh.pinnedAssetRevisions or pinned,
                    }
                )
            )
        enriched_scenes.append(
            sc.model_copy(
                update={
                    'sceneId': sc_id,
                    'shots': tuple(new_shots),
                }
            )
        )
    plan = Storyboard(
        title=final_title,
        overview=overview,
        episodeId='1',
        idsFrozen=False,
        l1Constitution=l1_const,
        l3Segments=tuple(rule_segments),
        scenes=tuple(enriched_scenes),
        style=style,
        assets=enriched_assets,
    )
    if all(kind == 'narrative' for kind, _, _ in raw_scene_segments) and any(
        sh.durationMs > style.maxClipDurationMs for sc in plan.scenes for sh in sc.shots
    ):
        plan, _ = auto_optimize_storyboard_timing(
            plan, enforce_limits_only=True, max_dialogue_subshot_ms=style.maxClipDurationMs,
        )
        return plan
    return with_derived_timecodes(plan)

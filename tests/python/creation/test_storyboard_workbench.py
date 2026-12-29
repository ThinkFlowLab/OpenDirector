"""End-to-end verification for short-drama storyboard contracts, CreationStoryboardService, HTTP routes, CLI, and built-in Agent tools."""
import asyncio
from io import BytesIO
import json
import shutil
import struct
import subprocess
from unittest.mock import Mock
from uuid import UUID, uuid4, uuid5
import wave

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
from typer.testing import CliRunner

from docx_fixture import docx_bytes
from opendirector import cli
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools, tools as agent_tool_schemas
from opendirector.application.creation.creation_canvas import asset_ref, current_asset
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_storyboard import CreationStoryboardService
from opendirector.application.library.creation_assets import CreationAssets
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.domain.creation.assets import AssetProvenance
from opendirector.domain.creation.base import ObjectVersion, digest
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.drama_l1_l5 import ShotAssetStateRef
from opendirector.domain.creation.editors import TimelineClip, TimelineResource, TimelineTextOverlay, TimelineTrack
from opendirector.domain.creation.storyboard import (
    Citation,
    DramaAssetSpec,
    DramaStyleSpec,
    Scene,
    Shot,
    ShotChange,
    Storyboard,
    StoryboardRevision,
    check_storyboard_dialogue_timing,
    estimate_dialogue_duration_ms,
    prepare_storyboard,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.main import create_app
from test_creation_canvas_service import make_project_case, send, ver
from xlsx_fixture import xlsx

pytestmark = pytest.mark.cpu


def _png_bytes(color: str = 'navy', size: tuple[int, int] = (72, 128)) -> bytes:
    buf = BytesIO()
    Image.new('RGB', size, color).save(buf, 'PNG')
    return buf.getvalue()


def _wav_bytes(duration_s: float = 1.5, sample_rate: int = 8000) -> bytes:
    frames = int(duration_s * sample_rate)
    buf = BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f'<{frames}h', *([320] * frames)))
    return buf.getvalue()


def _mp4_bytes(duration_s: float = 2.0, color: str = 'blue', size: str = '72x128') -> bytes:
    return subprocess.run(
        [
            'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color={color}:s={size}:r=24',
            '-t', str(duration_s), '-threads', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
            '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', 'pipe:1',
        ],
        check=True,
        capture_output=True,
    ).stdout


def _import_project_file(store: CreationProjects, pid: UUID, session: str, name: str, raw: bytes, expected_kind: str | None = None):
    inferred_kind = expected_kind or ('text' if name.lower().endswith(('.md', '.txt')) else 'file')
    if inferred_kind in {'image', 'video', 'audio'}:
        tool_assets = CreationToolAssets(store)
        rec = tool_assets.import_file(pid, uuid4(), name, raw, session, provenance=AssetProvenance(source='upload'))
        return tool_assets.assets.get(pid, rec['id'])
    handle = uuid4()
    assets = CreationAssets(store)
    writer = assets.uploads.begin(pid, handle, session, name, expected_kind=inferred_kind)
    writer.write(raw)
    writer.finish()
    receipt = send(store, pid, 'asset.import', session=session, uploadHandle=handle, name=name, expectedKind=inferred_kind)
    assert receipt.status == 'applied', receipt
    return store.snapshot(pid).assets[-1]


class _DeterministicMediaProvider:
    def __init__(self):
        self.calls: list = []
        self.video_color = 'blue'

    def validate(self, kind, config):
        pass

    async def generate(self, config, task, submitted, **_kwargs):
        self.calls.append(task)
        if config['kind'] == 'image':
            return 'png', _png_bytes('teal', (72, 128))
        if config['kind'] == 'audio':
            return 'wav', _wav_bytes(1.6)
        if config['kind'] == 'video':
            return 'mp4', _mp4_bytes(2.0, color=self.video_color)
        return 'md', b'generated'


def _agent_model(configs, model, token, url='http://127.0.0.1:19999/v1'):
    return configs.save('agent', url, model, token, connection_type='api', protocol='openai',
                        capability_auto_check=False)


def _router_model(configs, kind, model, token, **options):
    return configs.save(kind, 'https://openrouter.ai/api/v1', model, token, protocol='openrouter',
                        connection_type='api', capability_auto_check=False, **options)


def _local_model(configs, kind, model, url, protocol='openai', **options):
    return configs.save(kind, url, model, '', connection_type='self_hosted', protocol=protocol,
                        auth_mode='none', capability_auto_check=False, **options)


def _submit(pid, spec, item):
    return parse_command(dict(
        commandId=uuid4(), projectId=pid, type='generation.submit',
        expectedVersions=[ver('generation_spec', spec), ver('canvas_item', item)],
        payload=dict(specId=spec.id, expectedSpecRevision=spec.revision, originItemId=item.id),
    ))


def _start_pipeline(pid, item_ids):
    return parse_command(dict(
        commandId=uuid4(), projectId=pid, type='pipeline.start',
        payload=dict(scope=dict(kind='selection', itemIds=item_ids), cachePolicy='reuse'),
    ))


def _asset(key, kind, name, **fields):
    return DramaAssetSpec(key=key, kind=kind, name=name, **fields)


def _ref(key, **fields):
    return ShotAssetStateRef(assetKey=key, **fields)


def _shot(number, duration_ms, text, source_id, locator, *, speech=None, **fields):
    if speech is not None:
        fields.update(dialogue=speech.line, dialogueSpec=speech)
    return Shot(number=number, durationMs=duration_ms, text=text,
                sources=(Citation(assetId=source_id, locator=locator),), **fields)


def _one_scene(title, scene_title, *, shots, scene_id=None, **fields):
    scene = Scene(title=scene_title, shots=shots, sceneId=scene_id)
    return Storyboard(title=title, scenes=(scene,), **fields)


def _llm_asset(key, kind, name, **fields):
    return dict(key=key, kind=kind, name=name, **fields)


def _segment(segment_id, scene_id, title, **fields):
    return dict(id=segment_id, sceneId=scene_id, sceneTitle=title, **fields)


def _llm_shot(number, segment_id, duration_ms, sources, **fields):
    return dict(number=number, segmentId=segment_id, durationMs=duration_ms, segmentIds=sources, **fields)


def _sheet_bytes(*rows):
    from xml.sax.saxutils import escape

    sheet = []
    for i, row in enumerate(rows, 1):
        cells = ''.join(
            f'<c r="{col}{i}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'
            for col, text in zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', row) if text is not None
        )
        sheet.append(f'<row r="{i}">{cells}</row>')
    buf = BytesIO()
    xlsx(buf, ''.join(sheet))
    return buf.getvalue()


def _save_mock_configs(repo_path) -> tuple[ModelConfigs, dict[str, UUID]]:
    configs = ModelConfigs(repo_path)
    ids: dict[str, UUID] = {}
    for kind, model_name in (('image', 'MiniMax-H3-Image'), ('video', 'test-video-model'), ('audio', 'test-audio-model')):
        extra = (
            {
                'video_capabilities': {
                    'outputs': [{'resolution': '768P', 'durations': [3, 4, 5], 'width': 1344, 'height': 768}],
                    'defaultResolution': '768P',
                    'defaultDuration': 4,
                    'dimensionStep': 32,
                }
            }
            if kind == 'video'
            else {}
        )
        saved = _local_model(configs, kind, model_name, 'http://127.0.0.1:12345/v1', protocol=None, **extra)
        ids[kind] = UUID(saved['id'])
    return configs, ids


def test_text_only_backward_compatibility_and_timing_warnings(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script_asset = _import_project_file(
        store, pid, session, 'ep01.md',
        '# 雨夜重逢\n第一场 天台\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？\n'.encode('utf-8'),
    )
    service = CreationStoryboardService(store)

    legacy_plan = _one_scene(
        '雨夜重逢', '第一场 天台',
        overview='天台对峙开场。',
        shots=(
            _shot(
                '01', 2000,
                '画面：雨水顺着伞骨滑落\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？',
                script_asset.id, 'L3',
            ),
            _shot(
                '02', 1500,
                'Visual: Close-up on pocket watch.\n'
                'Gu Shen: Nobody leaves this rooftop tonight until every secret is finally laid bare on the table.',
                script_asset.id, 'L2',
            ),
        ),
    )

    snapshot_before = store.snapshot(pid)
    direct_batch, direct_preview = prepare_storyboard(snapshot_before, legacy_plan)
    svc_batch, svc_preview = service.preview_storyboard(pid, legacy_plan, mode='text_only')

    assert store.snapshot(pid) == snapshot_before
    assert digest(svc_batch) == digest(direct_batch)
    assert svc_preview['version'] == direct_preview['version'] == str(uuid5(pid, digest(direct_batch)))
    assert 'mode' not in svc_preview

    warnings = svc_preview['timingWarnings']
    assert len(warnings) == 2
    assert warnings[0]['shotIndex'] == 1 and warnings[0]['recommendedDurationMs'] > 2000
    assert warnings[0]['estimatedDurationMs'] == estimate_dialogue_duration_ms(
        '你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？'
    )
    assert warnings[1]['shotIndex'] == 2 and warnings[1]['recommendedDurationMs'] > 1500

    _, shot_only = service.preview_storyboard(pid, legacy_plan, shot=2, mode='text_only')
    assert shot_only['index'] == 2 and shot_only['shot']['number'] == '02'

    confirmed_ver = UUID(svc_preview['version'])
    op_id = uuid4()
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=confirmed_ver, mode='text_only', session=session, operation_id=op_id
    )
    assert receipt.status == 'applied'
    assert extra['mode'] == 'text_only'
    assert extra['readbackVerification']['passed'] is True
    replay_receipt, _ = service.place_storyboard(
        pid, confirmed_version=confirmed_ver, mode='text_only', session=session, operation_id=op_id
    )
    assert replay_receipt == receipt

    snapshot_after = store.snapshot(pid)
    assert len(snapshot_after.jobs) == 0
    groups = [i for i in snapshot_after.canvasItems if i.kind == 'group']
    texts = [i for i in snapshot_after.canvasItems if i.kind == 'text']
    assert len(groups) == 1 and len(texts) == 4

    shot1_card = next(i for i in texts if i.title.startswith('01'))
    shot2_card = next(i for i in texts if i.title.startswith('02'))
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', shot2_card)],
        itemId=shot2_card.id, locked=True,
    ).status == 'applied'

    diff_result = service.diff_storyboard(
        pid,
        version=confirmed_ver,
        revision=StoryboardRevision(
            changes=(
                ShotChange(itemId=shot1_card.id, text='画面：雨水顺着黑色伞骨急促滑落\n林晚：真相藏不住了。\n\n[1] L3'),
                ShotChange(itemId=shot2_card.id, text='Visual: Pocket watch snaps shut.\n\n[1] L2'),
            )
        ),
    )
    statuses = {row['itemId']: row['status'] for row in diff_result['changes']}
    assert statuses == {str(shot1_card.id): 'review', str(shot2_card.id): 'locked'}

    fresh_service = CreationStoryboardService(store)
    stale_receipt, _ = fresh_service.place_storyboard(
        pid,
        confirmed_version=confirmed_ver,
        storyboard=legacy_plan,
        mode='text_only',
        session=session,
        operation_id=uuid4(),
    )
    assert stale_receipt.status == 'rejected'
    assert stale_receipt.issues[0].code == 'preview_expired'


def test_draft_from_script_across_txt_docx_xlsx_and_csv(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)

    raw_script = (
        '# 霓虹追缉\n'
        '第一场 旧钟表铺（夜）\n'
        '人物：苏眠、陆沉\n'
        '道具：青铜怀表、旧钥匙\n'
        '△ 苏眠推开吱呀作响的木门，把青铜怀表放在柜台上。\n'
        '【门铃清脆响声】\n'
        '苏眠（冷声）：这块表停在十年前的零点零七分，陆沉，你当时就在现场。\n'
        '陆沉：你既然找到了旧钥匙，就该知道不该问的别问。\n'
    )
    draft_raw = service.draft_from_script(
        pid, text=raw_script, style=DramaStyleSpec(aspectRatio='9:16', stylePreset='suspense-noir'),
        session=session,
    )
    sb_raw = Storyboard.model_validate(draft_raw['storyboard'])
    assert sb_raw.title == '霓虹追缉'
    assert sb_raw.style is not None and sb_raw.style.aspectRatio == '9:16'
    char_names = [a.name for a in sb_raw.assets if a.kind == 'character']
    prop_names = [a.name for a in sb_raw.assets if a.kind == 'prop']
    scene_names = [a.name for a in sb_raw.assets if a.kind == 'scene']
    assert '苏眠' in char_names and '陆沉' in char_names
    assert '青铜怀表' in prop_names and '旧钥匙' in prop_names
    assert len(scene_names) >= 1
    assert len(sb_raw.scenes) == 1 and len(sb_raw.scenes[0].shots) == 2
    assert sb_raw.scenes[0].shots[0].dialogue.startswith('这块表停在十年前')
    assert sb_raw.scenes[0].shots[0].soundCue == '门铃清脆响声'
    assert all(sh.sources[0].assetId == UUID(draft_raw['sourceAssetId']) for sh in sb_raw.scenes[0].shots)

    docx_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>深海回响</w:t></w:r></w:p>'
        '<w:tbl>'
        '<w:tr><w:tc><w:p><w:r><w:t>角色</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>设定描述</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:p><w:r><w:t>叶澜</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>深潜工程师，短发深蓝工装</w:t></w:r></w:p></w:tc></w:tr>'
        '</w:tbl>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>第一场 潜艇舱室</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>△ 红色警报灯闪烁，叶澜紧盯声呐屏幕。</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>叶澜：三千米海底不可能有规律敲击声！</w:t></w:r></w:p>'
    )
    docx_asset = _import_project_file(store, pid, session, 'deep_sea.docx', docx_bytes(docx_xml))
    draft_docx = service.draft_from_script(pid, asset_id=docx_asset.id, session=session)
    sb_docx = Storyboard.model_validate(draft_docx['storyboard'])
    assert sb_docx.title == '深海回响'
    yelan = next(a for a in sb_docx.assets if a.kind == 'character' and a.name == '叶澜')
    assert '深潜工程师' in yelan.description
    assert sb_docx.scenes[0].title == '第一场 潜艇舱室'
    assert sb_docx.scenes[0].shots[0].speakerKey == yelan.key

    xlsx_bytes = _sheet_bytes(
        ('场次', '镜号', '时长', '景别', '画面', '角色', '台词', '道具'),
        (
            '第一场 宴会厅', 'S01', '1s', '特写', '沈知意举起香槟杯冷笑', '沈知意',
            '沈知意：各位今晚喝的这杯庆功酒，怕是用城南三百户拆迁户的血汗换来的吧！', '水晶香槟杯',
        ),
        ('合计', None, '1s'),
    )
    xlsx_asset = _import_project_file(store, pid, session, 'shots.xlsx', xlsx_bytes)
    draft_xlsx = service.draft_from_script(pid, asset_id=xlsx_asset.id, session=session)
    sb_xlsx = Storyboard.model_validate(draft_xlsx['storyboard'])
    assert len(sb_xlsx.scenes) == 1 and len(sb_xlsx.scenes[0].shots) == 1
    sh0 = sb_xlsx.scenes[0].shots[0]
    assert sh0.number == 'S01' and sh0.durationMs == 1000
    assert sh0.sources[0].locator == '分镜!R2'
    assert any(a.kind == 'prop' and a.name == '水晶香槟杯' for a in sb_xlsx.assets)
    assert len(draft_xlsx['timingWarnings']) == 1
    assert draft_xlsx['timingWarnings'][0]['shotNumber'] == 'S01'
    assert draft_xlsx['timingWarnings'][0]['recommendedDurationMs'] >= 8000

    csv_shots = '镜号,画面,台词,时长(秒)\n01,走廊尽头灯光忽明忽暗,顾言：谁在那边？,3\n'.encode('utf-8')
    csv_sfx = '镜号,音效\n01,电流滋滋声与脚步回声\n'.encode('utf-8')
    a_shots = _import_project_file(store, pid, session, 'scene1.csv', csv_shots)
    a_sfx = _import_project_file(store, pid, session, 'sfx.csv', csv_sfx)
    draft_csv = service.draft_from_script(pid, asset_ids=(a_shots.id, a_sfx.id), session=session)
    sb_csv = Storyboard.model_validate(draft_csv['storyboard'])
    merged_shot = sb_csv.scenes[0].shots[0]
    assert merged_shot.soundCue == '电流滋滋声与脚步回声'
    assert {c.assetId for c in merged_shot.sources} == {a_shots.id, a_sfx.id}


def test_workbench_workflow_places_drafts_and_references_with_zero_media_jobs(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = _save_mock_configs(store.local.repository)
    service = CreationStoryboardService(store)

    script_asset = _import_project_file(
        store, pid, session, 'drama.md', '第一场 雨夜天台\n林晚：怀表还在你手里。\n顾深：一直都在。\n'.encode('utf-8'),
    )
    existing_char_img = _import_project_file(store, pid, session, 'gushen_ref.png', _png_bytes('darkred'), expected_kind='image')

    plan = _one_scene(
        '时间怀表', '第一场 雨夜天台',
        overview='双人天台对手戏。',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='cinematic-noir', stylePrompt='电影级冷调雨夜光影，高对比度胶片质感',
            imageModelConfigId=model_ids['image'], videoModelConfigId=model_ids['video'],
            speechModelConfigId=model_ids['audio'],
        ),
        assets=(
            _asset(
                'char_linwan', 'character', '林晚', description='25岁女侦探，黑色风衣，短发利落', preset='three-view',
                defaultVoiceName='female-calm',
            ),
            _asset(
                'char_gushen', 'character', '顾深', description='28岁钟表师，深灰西装，金丝眼镜',
                existingAsset=asset_ref(existing_char_img), preset='three-view', defaultVoiceName='male-deep',
            ),
            _asset('scene_rooftop', 'scene', '雨夜天台', description='城市霓虹远景，积水地面倒映冷光'),
            _asset('prop_watch', 'prop', '青铜怀表', description='表盖刻有蔷薇纹样的旧怀表'),
        ),
        shots=(
            _shot(
                '01', 4000, '画面：林晚撑伞站在天台边缘，拿出青铜怀表。\n林晚：怀表还在你手里。', script_asset.id, 'L2',
                shotKey='s01_sh001', characterKeys=('char_linwan',), sceneKey='scene_rooftop',
                propKeys=('prop_watch',), visualPrompt='中近景，林晚撑黑伞站在天台边缘，低头看向青铜怀表',
                motionPrompt='镜头缓慢推近，雨丝飘落，林晚抬头直视前方', speakerKey='char_linwan',
                dialogue='怀表还在你手里。', soundCue='雨声与远处雷鸣',
            ),
            _shot(
                '02', 3500, '画面：顾深从阴影中走出，镜片反光。\n顾深：一直都在。', script_asset.id, 'L3',
                shotKey='s01_sh002', characterKeys=('char_gushen', 'char_linwan'),
                sceneKey='scene_rooftop', visualPrompt='正反打近景，顾深站在天台阴影处，林晚背影虚化在前景',
                motionPrompt='顾深向前迈出半步，雨水滑过镜框', speakerKey='char_gushen', dialogue='一直都在。',
            ),
        ),
    )

    before_preview = store.snapshot(pid)
    _, preview = service.preview_storyboard(pid, plan, mode='workbench_workflow')
    assert store.snapshot(pid) == before_preview
    assert preview['mode'] == 'workbench_workflow'
    assert preview['plannedNodes']['subjectCount'] == 2
    assert preview['plannedNodes']['imageDraftCount'] == 5
    assert preview['plannedNodes']['videoDraftCount'] == 2
    assert preview['plannedNodes']['audioDraftCount'] == 2
    assert preview['plannedNodes']['mediaJobsSubmitted'] == 0
    assert check_storyboard_dialogue_timing(plan) == []

    confirmed_version = UUID(preview['version'])
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=confirmed_version, mode='workbench_workflow', storyboard=plan, session=session,
    )
    assert receipt.status == 'applied'
    assert extra['mode'] == 'workbench_workflow' and extra['workflowId']

    snap = store.snapshot(pid)

    assert len(snap.jobs) == 0
    assert len(snap.results) == 0

    items_by_id = {i.id: i for i in snap.canvasItems}
    specs_by_id = {s.id: s for s in snap.generationSpecs}
    docs_by_id = {d.id: d for d in snap.editorDocuments}
    refs_by_target = {}
    for ref in snap.references:
        if ref.active:
            refs_by_target.setdefault(ref.targetSpecId, []).append(ref)

    asset_map = {entry['key']: entry for entry in extra['assetPlacements']}
    linwan_subj_item = items_by_id[UUID(asset_map['char_linwan']['subjectItemId'])]
    linwan_subj_doc = docs_by_id[linwan_subj_item.binding.objectRef.id]
    assert linwan_subj_doc.data.main is None
    assert linwan_subj_doc.data.defaultSpeechVoice.voiceName == 'female-calm'
    assert linwan_subj_doc.data.defaultSpeechVoice.modelConfigId == str(model_ids['audio'])

    linwan_anchor_item = items_by_id[UUID(asset_map['char_linwan']['anchorImageItemId'])]
    linwan_anchor_spec = specs_by_id[linwan_anchor_item.binding.objectRef.id]
    assert linwan_anchor_spec.parameters.preset == 'three-view'
    assert linwan_anchor_spec.parameters.aspectRatio == '9:16'
    assert '电影级冷调雨夜光影' in linwan_anchor_spec.prompt

    gushen_subj_item = items_by_id[UUID(asset_map['char_gushen']['subjectItemId'])]
    gushen_subj_doc = docs_by_id[gushen_subj_item.binding.objectRef.id]
    assert gushen_subj_doc.data.main == asset_ref(existing_char_img)
    assert asset_map['char_gushen']['anchorImageItemId'] is None
    assert asset_map['char_gushen']['referenceItemId'] == str(gushen_subj_item.id)

    shot1_meta, shot2_meta = extra['shotPlacements']
    shot1_img_item = items_by_id[UUID(shot1_meta['imageItemId'])]
    shot1_img_spec = specs_by_id[shot1_img_item.binding.objectRef.id]
    assert shot1_img_spec.parameters.aspectRatio == '9:16'
    assert '电影级冷调雨夜光影' in shot1_img_spec.prompt
    shot1_img_refs = [r.source.id for r in sorted(refs_by_target[shot1_img_spec.id], key=lambda r: r.order)]
    assert shot1_img_refs == [
        linwan_anchor_item.id,
        UUID(asset_map['scene_rooftop']['referenceItemId']),
        UUID(asset_map['prop_watch']['referenceItemId']),
    ]

    shot2_img_item = items_by_id[UUID(shot2_meta['imageItemId'])]
    shot2_img_spec = specs_by_id[shot2_img_item.binding.objectRef.id]
    shot2_img_refs = [r.source.id for r in sorted(refs_by_target[shot2_img_spec.id], key=lambda r: r.order)]
    assert shot2_img_refs == [
        gushen_subj_item.id,
        linwan_anchor_item.id,
        UUID(asset_map['scene_rooftop']['referenceItemId']),
    ]

    shot1_vid_item = items_by_id[UUID(shot1_meta['videoItemId'])]
    shot1_vid_spec = specs_by_id[shot1_vid_item.binding.objectRef.id]
    assert shot1_vid_spec.parameters.videoMode == 'first_frame'
    assert shot1_vid_spec.parameters.aspectRatio == '9:16'
    assert shot1_vid_spec.parameters.durationSeconds == 4.0
    shot1_vid_refs = refs_by_target[shot1_vid_spec.id]
    assert len(shot1_vid_refs) == 1
    assert shot1_vid_refs[0].binding == 'follow_current'
    assert shot1_vid_refs[0].role == 'first_frame'
    assert shot1_vid_refs[0].source.id == shot1_img_item.id

    shot1_aud_item = items_by_id[UUID(shot1_meta['audioItemId'])]
    shot1_aud_spec = specs_by_id[shot1_aud_item.binding.objectRef.id]
    assert shot1_aud_spec.parameters.speechSubjectId == linwan_subj_item.id
    assert shot1_aud_spec.prompt == '怀表还在你手里。'

    diff_wb = service.diff_storyboard(
        pid,
        version=confirmed_version,
        mode='workbench_workflow',
        storyboard=plan,
        revision=StoryboardRevision(
            changes=(ShotChange(itemId=UUID(shot1_meta['textItemId']), text='画面：林晚收起怀表。\n林晚：时间到了。\n\n[1] L2'),)
        ),
    )
    assert len(diff_wb['changes']) == 1
    assert diff_wb['changes'][0]['status'] == 'review'
    assert diff_wb['changes'][0]['itemId'] == shot1_meta['textItemId']


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires local FFmpeg for MP4 probing')
def test_sync_drama_timeline_animatic_incremental_video_upgrade_and_idempotency(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = _save_mock_configs(store.local.repository)
    provider = _DeterministicMediaProvider()
    runner = CreationGeneration(store, configs, provider)
    service = CreationStoryboardService(store)

    script_asset = _import_project_file(
        store, pid, session, 'ep02.md', '第一场 档案室\n苏眠：第一页被撕掉了。\n陆沉：看背面的铅笔印。\n'.encode('utf-8'),
    )
    su_img = _import_project_file(store, pid, session, 'su.png', _png_bytes('purple'), expected_kind='image')

    plan = _one_scene(
        '档案室迷踪', '第一场 档案室',
        overview='双镜头粗剪验证。',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='cinematic-realistic', stylePrompt='写实悬疑室内暖光',
            imageModelConfigId=model_ids['image'], videoModelConfigId=model_ids['video'],
            speechModelConfigId=model_ids['audio'],
        ),
        assets=(
            _asset(
                'char_su', 'character', '苏眠', description='短发女调查员', existingAsset=asset_ref(su_img),
                defaultVoiceName='female-1',
            ),
            _asset('scene_archive', 'scene', '旧档案室', description='木质高书架与台灯', existingAsset=asset_ref(su_img)),
        ),
        shots=(
            _shot(
                '01', 3000, '画面：苏眠翻开泛黄卷宗。\n苏眠：第一页被撕掉了。', script_asset.id, 'L2',
                shotKey='s01_sh001', characterKeys=('char_su',), sceneKey='scene_archive',
                visualPrompt='苏眠翻开泛黄卷宗', motionPrompt='苏眠手指划过纸页边缘', speakerKey='char_su',
                dialogue='第一页被撕掉了。',
            ),
            _shot(
                '02', 2500, '画面：台灯斜照纸页背面。\n苏眠：看背面的铅笔印。', script_asset.id, 'L3',
                shotKey='s01_sh002', characterKeys=('char_su',), sceneKey='scene_archive',
                visualPrompt='特写纸页背面的铅笔压痕', motionPrompt='镜头微推聚焦压痕字迹', speakerKey='char_su',
                dialogue='看背面的铅笔印。',
            ),
        ),
    )

    _, preview = service.preview_storyboard(pid, plan, mode='workbench_workflow')
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode='workbench_workflow', storyboard=plan, session=session
    )
    assert receipt.status == 'applied'
    shot1_meta, shot2_meta = extra['shotPlacements']

    async def run_node_generation(item_id_str: str):
        item_id = UUID(item_id_str)
        snap_now = store.snapshot(pid)
        item = next(i for i in snap_now.canvasItems if i.id == item_id)
        spec = next(s for s in snap_now.generationSpecs if s.id == item.binding.objectRef.id)
        submit_cmd = _submit(pid, spec, item)
        sub_receipt = await runner.execute(submit_cmd, session=session)
        assert sub_receipt.status == 'accepted', sub_receipt
        await asyncio.gather(*(job.future for job in list(runner.jobs.values())))
        done_snap = store.snapshot(pid)
        adopted_asset = current_asset(done_snap, next(i for i in done_snap.canvasItems if i.id == item_id))
        assert adopted_asset is not None
        return adopted_asset

    img1_asset = asyncio.run(run_node_generation(shot1_meta['imageItemId']))
    img2_asset = asyncio.run(run_node_generation(shot2_meta['imageItemId']))
    aud1_asset = asyncio.run(run_node_generation(shot1_meta['audioItemId']))
    asyncio.run(run_node_generation(shot2_meta['audioItemId']))
    store.open(pid, session)

    sync1 = service.sync_drama_timeline(pid, workflow_id=extra['workflowId'], session=session)
    assert sync1['status'] == 'applied'
    assert (sync1['width'], sync1['height'], sync1['fps'], sync1['aspectRatio']) == (1080, 1920, 24, '9:16')
    assert sync1['visualClipCount'] == 2
    assert sync1['videoClipCount'] == 0
    assert sync1['animaticImageClipCount'] == 2
    assert sync1['audioClipCount'] == 2
    assert sync1['subtitleOverlayCount'] == 2

    tl_doc_id = UUID(sync1['timelineEditorId'])
    tl_item_id = UUID(sync1['timelineItemId'])
    expected_v1_id = f"v-{uuid5(tl_doc_id, 's01_sh001')}"
    expected_v2_id = f"v-{uuid5(tl_doc_id, 's01_sh002')}"
    expected_a1_id = f"a-{uuid5(tl_doc_id, 's01_sh001')}"
    expected_s1_id = f"s-{uuid5(tl_doc_id, 's01_sh001')}"

    snap_tl1 = store.snapshot(pid)
    tl_doc1 = next(d for d in snap_tl1.editorDocuments if d.id == tl_doc_id)
    v_track1 = next(t for t in tl_doc1.data.tracks if t.kind == 'visual')
    a_track1 = next(t for t in tl_doc1.data.tracks if t.id == 'track-dialogue')
    assert [c.id for c in v_track1.clips] == [expected_v1_id, expected_v2_id]
    assert v_track1.clips[0].resource.asset == asset_ref(img1_asset)
    assert v_track1.clips[0].outPoint == 3.0
    assert v_track1.clips[1].resource.asset == asset_ref(img2_asset)
    assert v_track1.clips[1].outPoint == 2.5
    assert a_track1.clips[0].id == expected_a1_id and a_track1.clips[0].start == 0.0
    assert a_track1.clips[1].start == 3.0
    assert len(tl_doc1.data.fonts) == 1 and tl_doc1.data.fonts[0].title == 'NotoSansCJKsc-Regular.otf'
    assert tl_doc1.data.overlays[0].id == expected_s1_id
    assert tl_doc1.data.overlays[0].text == '第一页被撕掉了。'
    assert (tl_doc1.data.overlays[0].start, tl_doc1.data.overlays[0].end) == (0.0, 3.0)

    sync_noop = service.sync_drama_timeline(pid, timeline_item_id=tl_item_id, session=session)
    assert sync_noop['status'] == 'noop'
    assert sync_noop['timelineRevision'] == tl_doc1.revision == 1

    bgm_clip = TimelineClip(
        id='user-bgm-1',
        resource=TimelineResource(asset=asset_ref(aud1_asset), title='BGM', durationSeconds=aud1_asset.metadata.durationSeconds),
        start=0.0,
        inPoint=0.0,
        outPoint=1.5,
        volume=0.35,
    )
    user_overlay = TimelineTextOverlay(
        id='user-title-card',
        start=0.0,
        end=1.5,
        text='第一集 · 档案室迷踪',
        x=0.1,
        y=0.12,
        maxWidth=0.8,
        fontId=tl_doc1.data.fonts[0].id,
        style=tl_doc1.data.overlays[0].style,
    )
    edited_doc = tl_doc1.model_copy(
        update={
            'data': tl_doc1.data.model_copy(
                update={
                    'tracks': (*tl_doc1.data.tracks, TimelineTrack(id='track-bgm', kind='audio', title='配乐轨', clips=(bgm_clip,))),
                    'overlays': (*tl_doc1.data.overlays, user_overlay),
                }
            )
        }
    )
    assert send(
        store,
        pid,
        'editor.save',
        session=session,
        versions=[ObjectVersion(objectType='editor_document', id=tl_doc1.id, revision=tl_doc1.revision).model_dump(mode='json')],
        document=edited_doc.model_dump(mode='json'),
    ).status == 'applied'

    vid1_v1 = asyncio.run(run_node_generation(shot1_meta['videoItemId']))
    store.open(pid, session)

    sync2 = service.sync_drama_timeline(pid, timeline_item_id=tl_item_id, session=session)
    assert sync2['status'] == 'applied'
    assert sync2['videoClipCount'] == 1
    assert sync2['animaticImageClipCount'] == 1

    tl_doc2 = next(d for d in store.snapshot(pid).editorDocuments if d.id == tl_doc_id)
    v_track2 = next(t for t in tl_doc2.data.tracks if t.kind == 'visual')
    assert [c.id for c in v_track2.clips] == [expected_v1_id, expected_v2_id]
    assert v_track2.clips[0].resource.asset == asset_ref(vid1_v1)
    assert v_track2.clips[1].resource.asset == asset_ref(img2_asset)

    assert any(t.id == 'track-bgm' and len(t.clips) == 1 for t in tl_doc2.data.tracks)
    assert any(ov.id == 'user-title-card' for ov in tl_doc2.data.overlays)

    provider.video_color = 'green'
    vid1_v2 = asyncio.run(run_node_generation(shot1_meta['videoItemId']))
    assert vid1_v2.id != vid1_v1.id
    store.open(pid, session)

    sync3 = service.sync_drama_timeline(pid, timeline_item_id=tl_item_id, aspect_ratio='16:9', session=session)
    assert sync3['status'] == 'applied'
    assert (sync3['width'], sync3['height'], sync3['aspectRatio']) == (1920, 1080, '16:9')
    tl_doc3 = next(d for d in store.snapshot(pid).editorDocuments if d.id == tl_doc_id)
    v_track3 = next(t for t in tl_doc3.data.tracks if t.kind == 'visual')
    assert v_track3.clips[0].id == expected_v1_id
    assert v_track3.clips[0].resource.asset == asset_ref(vid1_v2)


def test_http_routes_cli_and_builtin_agent_tools_equivalence(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    store = CreationProjects(local)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='HTTP + Agent Workbench').status == 'applied'
    store.open(pid, session)
    img_asset = _import_project_file(store, pid, session, 'frame01.png', _png_bytes('coral'), expected_kind='image')

    app = create_app(local)
    client = TestClient(app, headers={'X-OpenDirector-Request': '1'})
    headers = {'X-OpenDirector-Session': session}

    draft_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/draft',
        headers=headers,
        json={
            'title': '午夜电梯',
            'text': '第一场 电梯轿厢\n陈默：楼层按键全部失灵了！\n',
            'style': {'aspectRatio': '9:16', 'stylePreset': 'thriller'},
        },
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft_body = draft_resp.json()
    storyboard_json = draft_body['storyboard']

    for entry in storyboard_json['assets']:
        entry['existingAsset'] = asset_ref(img_asset).model_dump(mode='json')

    preview_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/preview',
        json={'storyboard': storyboard_json, 'mode': 'workbench_workflow'},
    )
    assert preview_resp.status_code == 200, preview_resp.text
    preview_body = preview_resp.json()
    confirmed_ver = preview_body['version']
    assert preview_body['mode'] == 'workbench_workflow'

    place_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/place',
        headers=headers,
        json={
            'confirmedVersion': confirmed_ver,
            'mode': 'workbench_workflow',
            'storyboard': storyboard_json,
        },
    )
    assert place_resp.status_code == 200, place_resp.text
    place_body = place_resp.json()
    assert place_body['status'] == 'applied'
    assert place_body['workflowId']
    assert len(store.snapshot(pid).jobs) == 0

    for lang, expected_substr in [('en-US', 'changed'), ('zh-CN', '更改')]:
        stale_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/place',
            headers={**headers, 'Accept-Language': lang},
            json={
                'confirmedVersion': confirmed_ver,
                'mode': 'workbench_workflow',
                'storyboard': storyboard_json,
                'operationId': str(uuid4()),
            },
        )
        assert stale_resp.status_code == 409, stale_resp.text
        assert stale_resp.json()['code'] == 'preview_expired'
        assert expected_substr in stale_resp.json()['detail'].lower()

    placed_shot1_text_id = place_body['shotPlacements'][0]['textItemId']
    diff_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/diff',
        json={
            'version': confirmed_ver,
            'mode': 'workbench_workflow',
            'storyboard': storyboard_json,
            'changes': [{'itemId': placed_shot1_text_id, 'text': '画面：电梯灯骤灭。\n陈默：别乱动！\n\n[1] L2'}],
        },
    )
    assert diff_resp.status_code == 200, diff_resp.text
    assert len(diff_resp.json()['changes']) == 1
    assert diff_resp.json()['changes'][0]['status'] == 'review'

    sync_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/sync-timeline',
        headers=headers,
        json={'workflowId': place_body['workflowId'], 'storyboard': storyboard_json},
    )
    assert sync_resp.status_code == 200, sync_resp.text
    assert sync_resp.json()['status'] == 'applied'
    assert (sync_resp.json()['width'], sync_resp.json()['height']) == (1080, 1920)

    monkeypatch.setenv('OPENDIRECTOR_API_URL', 'http://testserver')
    monkeypatch.setenv('OPENDIRECTOR_SESSION', session)
    monkeypatch.delenv('OPENDIRECTOR_AGENT_SOCKET', raising=False)
    monkeypatch.delenv('OPENDIRECTOR_AGENT_HOST', raising=False)
    orig_httpx_client = httpx.Client

    def forward(req):
        res = client.request(req.method, req.url.path, headers=dict(req.headers), content=req.read())
        return httpx.Response(res.status_code, headers=res.headers, content=res.content)

    monkeypatch.setattr(cli.httpx, 'Client', lambda **kw: orig_httpx_client(**kw, transport=httpx.MockTransport(forward)))
    cli_runner = CliRunner()
    cli_draft = cli_runner.invoke(
        cli.app,
        ['--project', str(pid), 'canvas', 'storyboard-draft', '--asset-id', draft_body['sourceAssetId']],
    )
    assert cli_draft.exit_code == 0, cli_draft.output
    assert json.loads(cli_draft.output)['sourceAssetId'] == draft_body['sourceAssetId']

    cli_sync = cli_runner.invoke(
        cli.app,
        ['--project', str(pid), 'canvas', 'storyboard-sync-timeline', '--workflow-id', place_body['workflowId']],
    )
    assert cli_sync.exit_code == 0, cli_sync.output
    assert json.loads(cli_sync.output)['status'] == 'noop'

    registered_names = {entry['function']['name'] for entry in agent_tool_schemas()}
    assert {
        'storyboard_draft',
        'storyboard_preview',
        'storyboard_place',
        'storyboard_diff',
        'storyboard_sync_timeline',
    } <= registered_names

    with local.transaction() as db:
        proj_dir, _, _ = store._load(db, pid)
    agent_tools = AgentTools(store, None, ModelConfigs(tmp_path))

    planning_ctx = RunContext(
        runtime='default', project_id=pid, turn_id=uuid4(), session=str(uuid4()), directory=proj_dir,
        config=None, messages=[], selected_skills=[], mode='ask', task_stage='planning',
    )
    planning_gw = ToolGateway(agent_tools, planning_ctx)

    provider = Mock(side_effect=AssertionError('Unexpected model call'))
    monkeypatch.setattr(agent_tools.storyboard, '_llm_complete', provider)
    asset = {'assetId': draft_body['sourceAssetId']}
    for stage in ('planning', 'resuming', 'waiting_confirmation'):
        planning_ctx.task_stage = stage
        for mode in ({}, {'parseMode': 'auto'}, {'parseMode': 'llm'}):
            blocked = asyncio.run(planning_gw.call(str(uuid4()), 'storyboard_draft', asset | mode))
            assert blocked.value.get('code') == 'plan_confirmation_required'
    ro_draft = asyncio.run(planning_gw.call('c1', 'storyboard_draft', asset | {'parseMode': 'rule'}))
    assert ro_draft.error is None
    assert ro_draft.value['sourceAssetId'] == draft_body['sourceAssetId']
    provider.assert_not_called()
    preview = {'storyboard': ro_draft.value['storyboard'], 'mode': 'workbench_workflow'}
    for save in (False, True):
        ro_prev = asyncio.run(planning_gw.call(f'cli:{uuid4()}', 'storyboard_preview', preview | {'includeDraft': save}))
        assert ro_prev.error is None and ro_prev.value['version']
        assert ('draft' in ro_prev.value) == save

    gated_draft = asyncio.run(planning_gw.call('c3', 'storyboard_draft', {'text': '第一场 走廊\n陈默：快走！'}))
    assert gated_draft.value['code'] == 'plan_confirmation_required'

    gated_place = asyncio.run(
        planning_gw.call(
            'c4',
            'storyboard_place',
            {'confirmedVersion': ro_prev.value['version'], 'mode': 'workbench_workflow', 'storyboard': ro_draft.value['storyboard']},
        )
    )
    assert gated_place.value['code'] == 'plan_confirmation_required'

    gated_sync = asyncio.run(planning_gw.call('c5', 'storyboard_sync_timeline', {'workflowId': place_body['workflowId']}))
    assert gated_sync.value['code'] == 'plan_confirmation_required'

    exec_ctx = RunContext(
        runtime='default', project_id=pid, turn_id=uuid4(), session=session, directory=proj_dir, config=None,
        messages=[], selected_skills=[], mode='auto', task_stage='running',
    )
    exec_gw = ToolGateway(agent_tools, exec_ctx)
    fresh_prev = asyncio.run(
        exec_gw.call('e1', 'storyboard_preview', {'storyboard': ro_draft.value['storyboard'], 'mode': 'workbench_workflow'})
    )
    assert fresh_prev.error is None
    placed_via_agent = asyncio.run(
        exec_gw.call(
            'e2',
            'storyboard_place',
            {
                'confirmedVersion': fresh_prev.value['version'],
                'mode': 'workbench_workflow',
                'storyboard': ro_draft.value['storyboard'],
            },
        )
    )
    assert placed_via_agent.error is None
    assert placed_via_agent.value['status'] == 'applied'
    assert placed_via_agent.value['workflowId']
    assert placed_via_agent.value['readbackVerification']['passed']
    recovered = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path)))
    restored = recovered._load_workflow_plan(pid, placed_via_agent.value['workflowId'])
    assert restored and restored.idsFrozen
    assert restored.scenes == Storyboard.model_validate(ro_draft.value['storyboard']).scenes
    assert len(store.snapshot(pid).jobs) == 0

    synced_via_agent = asyncio.run(
        exec_gw.call('e3', 'storyboard_sync_timeline', {'workflowId': placed_via_agent.value['workflowId']})
    )
    assert synced_via_agent.error is None
    assert synced_via_agent.value['status'] == 'applied'
    assert synced_via_agent.value['timelineEditorId'] in exec_ctx.edited_documents


def test_storyboard_workbench_adapts_restricted_image_model_ratios_and_reference_caps(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(tmp_path)
    openai_img = _local_model(configs, 'image', 'fixture-openai-image', 'http://127.0.0.1:19999/v1')
    volc_img = configs.save(
        'image',
        'https://ark.cn-beijing.volces.com/api/v3',
        'doubao-seedream-3-0-t2i',
        'test-key',
        connection_type='api',
        protocol='volcengine',
        auth_mode='bearer',
        capability_auto_check=False,
    )
    z_turbo_img = _local_model(configs, 'image', 'Tongyi-MAI/Z-Image-Turbo', 'http://127.0.0.1:19999/v1')
    service = CreationStoryboardService(store, configs=configs)

    draft_openai = service.draft_from_script(
        pid,
        text='## 第一场 夜 内 办公室\n出场：沈知意、顾怀瑾\n镜头 01 · 3秒 · 特写：沈知意与顾怀瑾隔桌对视\n沈知意：你好',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='suspense-noir', stylePrompt='悬疑暗调',
            imageModelConfigId=UUID(openai_img['id']),
        ),
        session=session,
    )
    sb_openai = Storyboard.model_validate(draft_openai['storyboard'])

    assert not any(a.name == '特写' for a in sb_openai.assets)
    _, prev_openai = service.preview_storyboard(pid, sb_openai, mode='workbench_workflow')
    receipt_openai, _ = service.place_storyboard(
        pid, confirmed_version=UUID(prev_openai['version']), mode='workbench_workflow', storyboard=sb_openai,
        session=session,
    )
    assert receipt_openai.status == 'applied'
    snap_openai = store.snapshot(pid)
    img_specs = [s for s in snap_openai.generationSpecs if s.kind == 'image']
    assert img_specs

    assert {s.parameters.aspectRatio for s in img_specs} <= {'2:3', '3:2'}

    sb_zturbo = sb_openai.model_copy(
        update={'style': sb_openai.style.model_copy(update={'imageModelConfigId': UUID(z_turbo_img['id'])})}
    )
    batch_zturbo, _ = service.preview_storyboard(pid, sb_zturbo, mode='workbench_workflow')
    zturbo_img_ops = [
        op for op in batch_zturbo.payload.operations if op.type == 'canvas.createGeneration' and op.payload.spec.kind == 'image'
    ]
    assert zturbo_img_ops
    assert all(len(op.payload.references) <= 1 for op in zturbo_img_ops)

    sb_volc = sb_openai.model_copy(
        update={'style': sb_openai.style.model_copy(update={'imageModelConfigId': UUID(volc_img['id'])})}
    )
    batch_volc, _ = service.preview_storyboard(pid, sb_volc, mode='workbench_workflow')
    volc_img_ops = [op for op in batch_volc.payload.operations if op.type == 'canvas.createGeneration' and op.payload.spec.kind == 'image']
    assert volc_img_ops
    assert all(op.payload.spec.parameters.aspectRatio is None for op in volc_img_ops)


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires local FFmpeg for MP4 probing')
def test_sync_drama_timeline_target_ownership_lock_and_manual_cut_preservation(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from opendirector.domain.creation.editors import TimelineData, TimelineDocument, TimelineTextStyle

    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = _save_mock_configs(store.local.repository)
    runner = CreationGeneration(store, configs, _DeterministicMediaProvider())
    service = CreationStoryboardService(store)

    script_asset = _import_project_file(
        store, pid, session, 'ep_cut.md', '第一场 站台\n林夏：一。\n林夏：二。\n林夏：三。\n'.encode('utf-8')
    )
    img_a = _import_project_file(store, pid, session, 'a.png', _png_bytes('navy'), expected_kind='image')
    _import_project_file(store, pid, session, 'b.png', _png_bytes('maroon'), expected_kind='image')
    _import_project_file(store, pid, session, 'c.png', _png_bytes('darkgreen'), expected_kind='image')
    img_d = _import_project_file(store, pid, session, 'd.png', _png_bytes('goldenrod'), expected_kind='image')
    vo_wav = _import_project_file(store, pid, session, 'vo.wav', _wav_bytes(1.2), expected_kind='audio')

    def _make_plan(title: str, shots: tuple[Shot, ...]) -> Storyboard:
        return _one_scene(
            title, '第一场 站台',
            overview='手剪保留验证',
            style=DramaStyleSpec(
                aspectRatio='9:16', stylePreset='urban-realistic', imageModelConfigId=model_ids['image'],
                videoModelConfigId=model_ids['video'], speechModelConfigId=model_ids['audio'],
            ),
            assets=(
                _asset(
                    'char_lx', 'character', '林夏', description='主角', existingAsset=asset_ref(img_a),
                    defaultVoiceName='female-1',
                ),
            ),
            shots=shots,
        )

    plan_a = _make_plan(
        '工作流甲',
        (
            _shot(
                '01', 2000, '林夏：第一句', script_asset.id, 'L1', shotKey='shot_A', characterKeys=('char_lx',),
                speakerKey='char_lx', dialogue='第一句',
            ),
            _shot(
                '02', 2000, '林夏：第二句', script_asset.id, 'L2', shotKey='shot_B', characterKeys=('char_lx',),
                speakerKey='char_lx', dialogue='第二句',
            ),
            _shot(
                '03', 2000, '林夏：第三句', script_asset.id, 'L3', shotKey='shot_C', characterKeys=('char_lx',),
                speakerKey='char_lx', dialogue='第三句',
            ),
        ),
    )
    _, prev_a = service.preview_storyboard(pid, plan_a, mode='workbench_workflow')
    rec_a, extra_a = service.place_storyboard(
        pid, confirmed_version=UUID(prev_a['version']), mode='workbench_workflow', storyboard=plan_a, session=session
    )
    assert rec_a.status == 'applied'
    wf_a = extra_a['workflowId']

    plan_b = _make_plan(
        '工作流乙',
        (
            _shot(
                '01', 2500, '林夏：另一条工作流', script_asset.id, 'L1', shotKey='shot_other',
                characterKeys=('char_lx',), speakerKey='char_lx', dialogue='另一条工作流',
            ),
        ),
    )
    _, prev_b = service.preview_storyboard(pid, plan_b, mode='workbench_workflow')
    rec_b, extra_b = service.place_storyboard(
        pid, confirmed_version=UUID(prev_b['version']), mode='workbench_workflow', storyboard=plan_b, session=session
    )
    assert rec_b.status == 'applied'
    wf_b = extra_b['workflowId']

    ordinary_tl_doc_id = uuid4()
    ordinary_tl_item_id = uuid4()
    assert send(
        store,
        pid,
        'editor.create',
        session=session,
        document=TimelineDocument(
            id=ordinary_tl_doc_id,
            projectId=pid,
            kind='timeline',
            data=TimelineData(
                fps=24,
                width=1920,
                height=1080,
                tracks=(TimelineTrack(id='track-v1', kind='visual', title='画面轨'),),
            ),
        ).model_dump(mode='json'),
    ).status == 'applied'
    assert send(
        store,
        pid,
        'canvas.show',
        session=session,
        item={
            'id': str(ordinary_tl_item_id),
            'projectId': str(pid),
            'kind': 'timeline',
            'title': '用户普通时间线',
            'binding': {'role': 'editor', 'objectRef': {'objectType': 'editor_document', 'id': str(ordinary_tl_doc_id), 'kind': 'timeline'}},
        },
    ).status == 'applied'

    def _assert_rejected_without_side_effects(code: str, fn):
        before = store.snapshot(pid)
        with pytest.raises(ProjectError) as exc:
            fn()
        assert exc.value.code == code
        after = store.snapshot(pid)
        assert after.eventCursor == before.eventCursor
        assert after == before

    _assert_rejected_without_side_effects(
        'storyboard_workflow_ambiguous',
        lambda: service.sync_drama_timeline(pid, session=session),
    )

    _assert_rejected_without_side_effects(
        'storyboard_timeline_invalid',
        lambda: service.sync_drama_timeline(
            pid, workflow_id=wf_a, timeline_item_id=ordinary_tl_item_id, session=session
        ),
    )

    sync_op_1, sync_op_2 = uuid4(), uuid4()
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(service.sync_drama_timeline, pid, workflow_id=wf_a, session=session, operation_id=sync_op_1)
        f2 = pool.submit(service.sync_drama_timeline, pid, workflow_id=wf_a, session=session, operation_id=sync_op_2)
        r1, r2 = f1.result(), f2.result()
    assert r1['timelineItemId'] == r2['timelineItemId']
    assert {r1['status'], r2['status']} == {'applied', 'noop'}
    rough_cuts_a = [
        i
        for i in store.snapshot(pid).canvasItems
        if i.kind == 'timeline' and f'drama:{wf_a}' in (i.tags or ()) and 'drama-role:rough-cut' in (i.tags or ())
    ]
    assert len(rough_cuts_a) == 1
    tl_a_item_id = UUID(r1['timelineItemId'])
    tl_a_doc_id = UUID(r1['timelineEditorId'])

    applied_res, applied_op = (r1, sync_op_1) if r1['status'] == 'applied' else (r2, sync_op_2)
    replay_applied = service.sync_drama_timeline(pid, workflow_id=wf_a, session=session, operation_id=applied_op)
    assert replay_applied['status'] == 'applied'
    assert replay_applied['eventCursor'] == applied_res['eventCursor']
    fresh_noop = service.sync_drama_timeline(pid, workflow_id=wf_a, session=session, operation_id=uuid4())
    assert fresh_noop['status'] == 'noop'

    _assert_rejected_without_side_effects(
        'storyboard_timeline_mismatch',
        lambda: service.sync_drama_timeline(
            pid, workflow_id=wf_b, timeline_item_id=tl_a_item_id, session=session
        ),
    )

    tl_item_now = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.hide', session=session, versions=[ver('canvas_item', tl_item_now)], itemId=tl_a_item_id
    ).status == 'applied'
    _assert_rejected_without_side_effects(
        'storyboard_timeline_invalid',
        lambda: service.sync_drama_timeline(pid, timeline_item_id=tl_a_item_id, session=session),
    )
    tl_item_hidden = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.show', session=session, versions=[ver('canvas_item', tl_item_hidden)], item=tl_item_hidden.model_dump(mode='json')
    ).status == 'applied'

    tl_item_vis = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', tl_item_vis)], itemId=tl_a_item_id, locked=True
    ).status == 'applied'
    _assert_rejected_without_side_effects(
        'storyboard_timeline_locked',
        lambda: service.sync_drama_timeline(pid, timeline_item_id=tl_a_item_id, session=session),
    )
    tl_item_locked = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', tl_item_locked)], itemId=tl_a_item_id, locked=False
    ).status == 'applied'

    parent_grp_id = uuid4()
    assert send(
        store,
        pid,
        'canvas.show',
        session=session,
        item={'id': str(parent_grp_id), 'projectId': str(pid), 'kind': 'group', 'title': 'Locked Parent', 'locked': False},
    ).status == 'applied'
    tl_item_unlocked = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', tl_item_unlocked)],
        itemId=tl_a_item_id, parentId=parent_grp_id,
    ).status == 'applied'
    grp_item_unlocked = next(i for i in store.snapshot(pid).canvasItems if i.id == parent_grp_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', grp_item_unlocked)],
        itemId=parent_grp_id, locked=True,
    ).status == 'applied'
    _assert_rejected_without_side_effects(
        'storyboard_timeline_locked',
        lambda: service.sync_drama_timeline(pid, timeline_item_id=tl_a_item_id, session=session),
    )
    grp_item_locked = next(i for i in store.snapshot(pid).canvasItems if i.id == parent_grp_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', grp_item_locked)],
        itemId=parent_grp_id, locked=False,
    ).status == 'applied'
    tl_item_grouped = next(i for i in store.snapshot(pid).canvasItems if i.id == tl_a_item_id)
    assert send(
        store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', tl_item_grouped)],
        itemId=tl_a_item_id, parentId=None,
    ).status == 'applied'

    async def _gen_shot_frame(item_id_str: str):
        item_id = UUID(item_id_str)
        snap_cur = store.snapshot(pid)
        img_item = next(i for i in snap_cur.canvasItems if i.id == item_id)
        spec = next(s for s in snap_cur.generationSpecs if s.id == img_item.binding.objectRef.id)
        sub_cmd = _submit(pid, spec, img_item)
        sub_rec = await runner.execute(sub_cmd, session=session)
        assert sub_rec.status == 'accepted', sub_rec
        await asyncio.gather(*(job.future for job in list(runner.jobs.values())))

    sh_a, sh_b, sh_c = extra_a['shotPlacements']
    asyncio.run(_gen_shot_frame(sh_a['imageItemId']))
    asyncio.run(_gen_shot_frame(sh_a['videoItemId']))
    asyncio.run(_gen_shot_frame(sh_b['imageItemId']))
    asyncio.run(_gen_shot_frame(sh_c['imageItemId']))
    store.open(pid, session)

    synced_abc = service.sync_drama_timeline(pid, timeline_item_id=tl_a_item_id, session=session)
    assert synced_abc['status'] == 'applied'
    assert synced_abc['visualClipCount'] == 3
    assert synced_abc['subtitleOverlayCount'] == 3

    tl_doc = next(d for d in store.snapshot(pid).editorDocuments if d.id == tl_a_doc_id)
    v_id_a = f"v-{uuid5(tl_a_doc_id, 'shot_A')}"
    v_id_b = f"v-{uuid5(tl_a_doc_id, 'shot_B')}"
    v_id_c = f"v-{uuid5(tl_a_doc_id, 'shot_C')}"
    s_id_a = f"s-{uuid5(tl_a_doc_id, 'shot_A')}"
    s_id_b = f"s-{uuid5(tl_a_doc_id, 'shot_B')}"

    v_track = next(t for t in tl_doc.data.tracks if t.kind == 'visual')
    d_track = next(t for t in tl_doc.data.tracks if t.id == 'track-dialogue')
    intro_clip = TimelineClip(
        id='user-intro-card',
        resource=TimelineResource(asset=asset_ref(img_d), title='片头卡'),
        inPoint=0.0,
        outPoint=1.5,
    )
    split_clip = TimelineClip(
        id='user-split-insert',
        resource=TimelineResource(asset=asset_ref(img_d), title='手切空镜'),
        inPoint=0.0,
        outPoint=1.0,
    )
    new_v_clips = []
    for clip in v_track.clips:
        if clip.id == v_id_a:
            new_v_clips.append(intro_clip)
            new_v_clips.append(clip.model_copy(update={'speed': 1.25, 'volume': 0.6, 'muted': True}))
            new_v_clips.append(split_clip)
        else:
            new_v_clips.append(clip)

    user_vo_clip = TimelineClip(
        id='user-same-track-vo',
        resource=TimelineResource(asset=asset_ref(vo_wav), title='手加旁白', durationSeconds=vo_wav.metadata.durationSeconds),
        start=0.2,
        inPoint=0.0,
        outPoint=1.2,
        volume=0.85,
    )
    new_d_track = d_track.model_copy(update={'muted': True, 'clips': (*d_track.clips, user_vo_clip)})

    custom_style = TimelineTextStyle(fontSize=64, color='#ffcc00', align='center', lineHeight=1.4)
    new_overlays = []
    for ov in tl_doc.data.overlays:
        if ov.id == s_id_a:
            new_overlays.append(ov.model_copy(update={'style': custom_style}))
        else:
            new_overlays.append(ov)
    new_overlays.append(
        TimelineTextOverlay(
            id='s-user-manual-caption',
            start=0.0,
            end=1.5,
            text='导演手加字幕（s-前缀也绝不可误删）',
            x=0.1,
            y=0.2,
            maxWidth=0.8,
            fontId=tl_doc.data.fonts[0].id,
            style=custom_style,
        )
    )

    hand_edited_doc = tl_doc.model_copy(
        update={
            'data': tl_doc.data.model_copy(
                update={
                    'fps': 30,
                    'tracks': tuple(
                        v_track.model_copy(update={'clips': tuple(new_v_clips)})
                        if tr.id == v_track.id
                        else new_d_track
                        if tr.id == 'track-dialogue'
                        else tr
                        for tr in tl_doc.data.tracks
                    ),
                    'overlays': tuple(new_overlays),
                }
            )
        }
    )
    assert send(
        store,
        pid,
        'editor.save',
        session=session,
        versions=[ObjectVersion(objectType='editor_document', id=tl_doc.id, revision=tl_doc.revision).model_dump(mode='json')],
        document=hand_edited_doc.model_dump(mode='json'),
    ).status == 'applied'

    wf_a_shot_items = [
        i
        for i in store.snapshot(pid).canvasItems
        if f'drama:{wf_a}' in (i.tags or ()) and any(t.startswith('drama-shot:') for t in (i.tags or ()))
    ]
    for shot_item in wf_a_shot_items:
        cur_item = next(i for i in store.snapshot(pid).canvasItems if i.id == shot_item.id)
        assert send(
            store, pid, 'canvas.hide', session=session, versions=[ver('canvas_item', cur_item)],
            itemId=cur_item.id,
        ).status == 'applied'
    _assert_rejected_without_side_effects(
        'storyboard_timeline_empty',
        lambda: service.sync_drama_timeline(pid, timeline_item_id=tl_a_item_id, session=session),
    )

    for item in store.snapshot(pid).canvasItems:
        if item.id in {i.id for i in wf_a_shot_items}:
            tags = list(item.tags or ())
            if 'drama-shot:shot_B' in tags:
                continue
            restored = item.model_copy(update={'visible': True})
            assert send(
                store, pid, 'canvas.show', session=session, versions=[ver('canvas_item', item)], item=restored.model_dump(mode='json')
            ).status == 'applied'

    shot_d_img_id = uuid4()
    assert send(
        store,
        pid,
        'canvas.show',
        session=session,
        item={
            'id': str(shot_d_img_id),
            'projectId': str(pid),
            'kind': 'image',
            'title': '04 · 首帧',
            'tags': [
                f'drama:{wf_a}',
                'drama-aspect:9:16',
                'drama-order:0003',
                'drama-shot:shot_D',
                'drama-duration-ms:2000',
                'drama-role:shot-image',
            ],
            'binding': {'role': 'material', 'objectRef': asset_ref(img_d).model_dump(mode='json')},
        },
    ).status == 'applied'

    plan_cad = _make_plan(
        '工作流甲',
        (
            plan_a.scenes[0].shots[2],
            plan_a.scenes[0].shots[0],
            _shot(
                '04', 2000, '林夏：第四句', script_asset.id, 'L3', shotKey='shot_D', characterKeys=('char_lx',),
                speakerKey='char_lx', dialogue='第四句',
            ),
        ),
    )
    synced_cad = service.sync_drama_timeline(
        pid, timeline_item_id=tl_a_item_id, storyboard=plan_cad, session=session
    )
    assert synced_cad['status'] == 'applied'
    final_doc = next(d for d in store.snapshot(pid).editorDocuments if d.id == tl_a_doc_id)
    assert final_doc.data.fps == 30

    final_v_track = next(t for t in final_doc.data.tracks if t.kind == 'visual')
    final_v_ids = [c.id for c in final_v_track.clips]
    v_id_d = f"v-{uuid5(tl_a_doc_id, 'shot_D')}"
    assert v_id_b not in final_v_ids
    assert 'user-intro-card' in final_v_ids and 'user-split-insert' in final_v_ids

    managed_order = [cid for cid in final_v_ids if cid in {v_id_c, v_id_a, v_id_d}]
    assert managed_order == [v_id_c, v_id_a, v_id_d]

    clip_a_after = next(c for c in final_v_track.clips if c.id == v_id_a)
    assert (clip_a_after.speed, clip_a_after.volume, clip_a_after.muted) == (1.25, 0.6, True)

    final_d_track = next(t for t in final_doc.data.tracks if t.id == 'track-dialogue')
    assert final_d_track.muted is True
    assert any(c.id == 'user-same-track-vo' for c in final_d_track.clips)

    final_ov_ids = {ov.id for ov in final_doc.data.overlays}
    assert s_id_b not in final_ov_ids
    assert 's-user-manual-caption' in final_ov_ids
    ov_a_after = next(ov for ov in final_doc.data.overlays if ov.id == s_id_a)
    assert ov_a_after.style.fontSize == 64 and ov_a_after.style.color == '#ffcc00'


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='requires local FFmpeg for MP4 probing')
def test_pipeline_subject_and_material_binding_cache_isolation(tmp_path):
    from opendirector.application.creation.creation_pipeline import PipelineExecutor
    from opendirector.domain.creation.pipeline import SelectionPipelineScope, compile_pipeline

    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = _save_mock_configs(store.local.repository)
    provider = _DeterministicMediaProvider()
    generation = CreationGeneration(store, configs, provider)
    pipelines = PipelineExecutor(store, generation, configs)
    generation.pipelines = pipelines
    service = CreationStoryboardService(store, configs=configs)

    script_asset = _import_project_file(
        store, pid, session, 'p03.md', '第一场 候车室\n林夏：一。\n林夏：二。\n'.encode('utf-8')
    )
    hero_img_v1 = _import_project_file(store, pid, session, 'hero_v1.png', _png_bytes('navy'), expected_kind='image')
    hero_img_v2 = _import_project_file(store, pid, session, 'hero_v2.png', _png_bytes('crimson'), expected_kind='image')
    scene_img = _import_project_file(store, pid, session, 'hall.png', _png_bytes('darkslategray'), expected_kind='image')
    prop_img = _import_project_file(store, pid, session, 'ticket.png', _png_bytes('gold'), expected_kind='image')

    plan = _one_scene(
        '共享角色与静态场景道具', '第一场 候车室',
        overview='验证 Subject 与 MaterialBinding 缓存命中与单镜重跑零泄漏',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='urban-realistic', imageModelConfigId=model_ids['image'],
            videoModelConfigId=model_ids['video'], speechModelConfigId=None,
        ),
        assets=(
            _asset('char_hero', 'character', '林夏', description='主角', existingAsset=asset_ref(hero_img_v1)),
            _asset('scene_hall', 'scene', '候车室', description='旧候车室', existingAsset=asset_ref(scene_img)),
            _asset('prop_ticket', 'prop', '旧车票', description='泛黄车票', existingAsset=asset_ref(prop_img)),
        ),
        shots=(
            _shot(
                '01', 3000, '镜头1', script_asset.id, 'L1', shotKey='s01', characterKeys=('char_hero',),
                sceneKey='scene_hall', propKeys=('prop_ticket',), visualPrompt='镜头1林夏拿车票',
                motionPrompt='推近',
            ),
            _shot(
                '02', 3000, '镜头2', script_asset.id, 'L2', shotKey='s02', characterKeys=('char_hero',),
                sceneKey='scene_hall', propKeys=('prop_ticket',), visualPrompt='镜头2林夏转身',
                motionPrompt='拉远',
            ),
        ),
    )

    _, prev = service.preview_storyboard(pid, plan, mode='workbench_workflow')
    rec, extra = service.place_storyboard(
        pid, confirmed_version=UUID(prev['version']), mode='workbench_workflow', storyboard=plan, session=session
    )
    assert rec.status == 'applied'
    sh1, sh2 = extra['shotPlacements']
    s1_img_id, s1_vid_id = UUID(sh1['imageItemId']), UUID(sh1['videoItemId'])
    s2_img_id, s2_vid_id = UUID(sh2['imageItemId']), UUID(sh2['videoItemId'])
    subj_item_id = UUID(next(a['subjectItemId'] for a in extra['assetPlacements'] if a['key'] == 'char_hero'))

    async def _exercise():
        await generation.start()
        await pipelines.start()
        try:
            all_scope = SelectionPipelineScope(kind='selection', itemIds=(s1_img_id, s1_vid_id, s2_img_id, s2_vid_id))

            plan0 = await pipelines.plan(pid, all_scope, cache_policy='reuse')
            assert plan0['issues'] == []
            assert plan0['plannedNewJobs'] == 4

            cmd_all = parse_command(
                {
                    'type': 'pipeline.start',
                    'projectId': str(pid),
                    'commandId': str(uuid4()),
                    'payload': {'scope': all_scope.model_dump(mode='json'), 'cachePolicy': 'reuse'},
                }
            )
            await generation.execute(cmd_all, session=session)
            for _ in range(200):
                st = await pipelines.status(pid, cmd_all.commandId)
                if st['status'] in {'succeeded', 'failed'}:
                    break
                await asyncio.sleep(0.02)
            assert st['status'] == 'succeeded', st
            assert len(provider.calls) == 4

            plan_cached = await pipelines.plan(pid, all_scope, cache_policy='reuse')
            assert plan_cached['plannedNewJobs'] == 0
            assert all(step['cached'] for step in plan_cached['steps'])

            provider.calls.clear()
            jobs_before_partial = {j.id for j in store.snapshot(pid).jobs}
            snap_cur = store.snapshot(pid)
            s1_img_item = next(i for i in snap_cur.canvasItems if i.id == s1_img_id)
            s1_img_spec = next(s for s in snap_cur.generationSpecs if s.id == s1_img_item.binding.objectRef.id)
            assert send(
                store, pid, 'generationSpec.update', session=session,
                versions=[ver('generation_spec', s1_img_spec)],
                spec=s1_img_spec.model_copy(update={'prompt': '镜头1改词：雨夜特写旧车票'}),
            ).status == 'applied'

            shot1_only_scope = SelectionPipelineScope(kind='selection', itemIds=(s1_img_id, s1_vid_id))
            plan_partial = await pipelines.plan(pid, shot1_only_scope, cache_policy='reuse')
            assert plan_partial['plannedNewJobs'] == 2
            cmd_partial = parse_command(
                {
                    'type': 'pipeline.start',
                    'projectId': str(pid),
                    'commandId': str(uuid4()),
                    'payload': {'scope': shot1_only_scope.model_dump(mode='json'), 'cachePolicy': 'reuse'},
                }
            )
            await generation.execute(cmd_partial, session=session)
            for _ in range(200):
                st2 = await pipelines.status(pid, cmd_partial.commandId)
                if st2['status'] in {'succeeded', 'failed'}:
                    break
                await asyncio.sleep(0.02)
            assert st2['status'] == 'succeeded'
            assert len(provider.calls) == 2
            new_jobs = [j for j in store.snapshot(pid).jobs if j.id not in jobs_before_partial]
            assert {j.originItemId for j in new_jobs} == {s1_img_id, s1_vid_id}

            snap_subj = store.snapshot(pid)
            subj_item = next(i for i in snap_subj.canvasItems if i.id == subj_item_id)
            subj_doc = next(d for d in snap_subj.editorDocuments if d.id == subj_item.binding.objectRef.id)
            updated_subj_doc = subj_doc.model_copy(
                update={'data': subj_doc.data.model_copy(update={'main': asset_ref(hero_img_v2)})}
            )
            assert send(
                store,
                pid,
                'editor.save',
                session=session,
                versions=[ObjectVersion(objectType='editor_document', id=subj_doc.id, revision=subj_doc.revision).model_dump(mode='json')],
                document=updated_subj_doc.model_dump(mode='json'),
            ).status == 'applied'

            plan_after_subj_swap = await pipelines.plan(
                pid, SelectionPipelineScope(kind='selection', itemIds=(s2_img_id,)), cache_policy='reuse'
            )
            assert plan_after_subj_swap['plannedNewJobs'] == 1
            assert plan_after_subj_swap['steps'][0]['cached'] is False
        finally:
            await pipelines.close()

    asyncio.run(_exercise())

    with store.local.transaction() as db:
        proj_dir, _, _ = store._load(db, pid)
    for p in (proj_dir / 'assets').rglob(f'*{prop_img.id}*'):
        if p.is_file():
            p.unlink()
    compiled_missing = compile_pipeline(
        store.snapshot(pid),
        SelectionPipelineScope(kind='selection', itemIds=(s1_img_id,)),
        asset_available=lambda aid: any((proj_dir / 'assets').rglob(f'*{aid}*')),
    )
    assert any(issue.code == 'reference_invalid' for issue in compiled_missing.issues)


def test_cold_cache_place_replay_shot_key_collisions_cleared_dialogue_and_locked_subject(tmp_path):
    from opendirector.domain.creation.editors import SubjectData, SubjectDocument, SubjectSpeechVoice
    from opendirector.domain.creation.generation import VoiceSelection

    store, pid, session = make_project_case(tmp_path)
    configs2, model_ids = _save_mock_configs(store.local.repository)
    runner2 = CreationGeneration(store, configs2, _DeterministicMediaProvider())
    script_asset = _import_project_file(store, pid, session, 's.md', '第一场\n林夏：你好\n'.encode('utf-8'))
    subj_img = _import_project_file(store, pid, session, 'subj.png', _png_bytes('olive'), expected_kind='image')

    with pytest.raises(ValueError, match='shotKey'):
        _one_scene(
            '碰撞测试', '场1',
            overview='概览',
            shots=(
                _shot('01', 2000, 'A', script_asset.id, 'L1'),
                _shot('02', 2000, 'B', script_asset.id, 'L2', shotKey='shot_001_01'),
            ),
        )
    long_prefix = 'k' * 96
    with pytest.raises(ValueError, match='shotKey'):
        _one_scene(
            '截断碰撞测试', '场1',
            overview='概览',
            shots=(
                _shot('01', 2000, 'A', script_asset.id, 'L1', shotKey=f'{long_prefix}_alpha'),
                _shot('02', 2000, 'B', script_asset.id, 'L2', shotKey=f'{long_prefix}_beta'),
            ),
        )

    shared_subj_doc_id = uuid4()
    shared_subj_item_id = uuid4()
    assert send(
        store,
        pid,
        'editor.create',
        session=session,
        document=SubjectDocument(
            id=shared_subj_doc_id,
            projectId=pid,
            kind='subject',
            data=SubjectData(
                description='跨工作流共享主角',
                category='character',
                main=asset_ref(subj_img),
                defaultSpeechVoice=SubjectSpeechVoice(
                    modelConfigId=str(model_ids['audio']),
                    voiceName='orig-voice',
                ),
            ),
        ).model_dump(mode='json'),
    ).status == 'applied'
    assert send(
        store,
        pid,
        'canvas.show',
        session=session,
        item={
            'id': str(shared_subj_item_id),
            'projectId': str(pid),
            'kind': 'subject',
            'title': '林夏共享主体',
            'locked': True,
            'binding': {'role': 'editor', 'objectRef': {'objectType': 'editor_document', 'id': str(shared_subj_doc_id), 'kind': 'subject'}},
        },
    ).status == 'applied'
    orig_subj_doc = next(d for d in store.snapshot(pid).editorDocuments if d.id == shared_subj_doc_id)

    lib_voice_sel = VoiceSelection(
        connectionId='conn-voice-lib-1',
        voiceId='v_lib_09',
        name='磁性男声',
        source='uploaded',
        hasReferenceAudio=True,
        embeddingDim=256,
        refText='参考音频文本',
    )
    plan = _one_scene(
        '契约一致性', '第一场',
        overview='核验锁定Subject保护、音色库Selection、清空台词与冷缓存重放',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='urban-realistic', imageModelConfigId=model_ids['image'],
            videoModelConfigId=model_ids['video'], speechModelConfigId=model_ids['audio'],
        ),
        assets=(
            _asset(
                'char_shared', 'character', '林夏', description='共享主角',
                existingSubjectItemId=shared_subj_item_id, defaultVoiceName='override-voice',
            ),
            _asset(
                'char_new', 'character', '陈舟', description='新建角色含音色库', existingAsset=asset_ref(subj_img),
                defaultVoiceName='v_lib_09', defaultVoiceSelection=lib_voice_sel,
            ),
        ),
        shots=(
            _shot(
                '01', 3000, '林夏：用覆盖音色说话。', script_asset.id, 'L1', shotKey='sh_override_voice',
                characterKeys=('char_shared',), speakerKey='char_shared', dialogue='用覆盖音色说话。',
            ),
            _shot(
                '02', 3000, '林夏：这句旧台词已被用户在第四步清空', script_asset.id, 'L1',
                shotKey='sh_cleared_dialogue', characterKeys=('char_new',),
                visualPrompt='陈舟沉默凝视窗外雨幕', speakerKey='char_new', dialogue='',
            ),
        ),
    )

    svc1 = CreationStoryboardService(store)
    _, prev = svc1.preview_storyboard(pid, plan, mode='workbench_workflow')
    place_op = uuid4()
    rec1, extra1 = svc1.place_storyboard(
        pid,
        confirmed_version=UUID(prev['version']),
        mode='workbench_workflow',
        storyboard=plan,
        session=session,
        operation_id=place_op,
    )
    assert rec1.status == 'applied', rec1

    snap = store.snapshot(pid)

    subj_doc_after = next(d for d in snap.editorDocuments if d.id == shared_subj_doc_id)
    assert subj_doc_after == orig_subj_doc
    shared_placement = next(a for a in extra1['assetPlacements'] if a['key'] == 'char_shared')
    assert shared_placement['subjectLocked'] is True
    assert shared_placement['voicePolicy'] == 'per_shot_override'

    sh1_meta, sh2_meta = extra1['shotPlacements']
    sh1_aud_item = next(i for i in snap.canvasItems if i.id == UUID(sh1_meta['audioItemId']))
    sh1_aud_spec = next(s for s in snap.generationSpecs if s.id == sh1_aud_item.binding.objectRef.id)
    assert sh1_aud_spec.parameters.voice == 'override-voice'

    new_char_placement = next(a for a in extra1['assetPlacements'] if a['key'] == 'char_new')
    new_subj_item = next(i for i in snap.canvasItems if i.id == UUID(new_char_placement['subjectItemId']))
    new_subj_doc = next(d for d in snap.editorDocuments if d.id == new_subj_item.binding.objectRef.id)
    assert new_subj_doc.data.defaultSpeechVoice.voiceSelection == lib_voice_sel

    assert sh2_meta['audioItemId'] is None
    sh2_txt_item = next(i for i in snap.canvasItems if i.id == UUID(sh2_meta['textItemId']))
    assert 'drama-dialogue:empty' in (sh2_txt_item.tags or ())
    assert '旧台词' not in (sh2_txt_item.binding.manualText or '')

    sh2_img_item = next(i for i in snap.canvasItems if i.id == UUID(sh2_meta['imageItemId']))
    sh2_img_spec = next(s for s in snap.generationSpecs if s.id == sh2_img_item.binding.objectRef.id)

    async def _gen_sh2():
        sub_cmd = _submit(pid, sh2_img_spec, sh2_img_item)
        sub_rec = await runner2.execute(sub_cmd, session=session)
        assert sub_rec.status == 'accepted', sub_rec
        await asyncio.gather(*(job.future for job in list(runner2.jobs.values())))

    asyncio.run(_gen_sh2())
    store.open(pid, session)
    sync_res = svc1.sync_drama_timeline(pid, workflow_id=extra1['workflowId'], session=session)
    tl_doc = next(d for d in store.snapshot(pid).editorDocuments if d.id == UUID(sync_res['timelineEditorId']))
    assert not any(ov.id == f"s-{uuid5(tl_doc.id, 'sh_cleared_dialogue')}" for ov in tl_doc.data.overlays)

    cold_svc = CreationStoryboardService(store)
    rec_replay, extra_replay = cold_svc.place_storyboard(
        pid,
        confirmed_version=UUID(prev['version']),
        mode='workbench_workflow',
        storyboard=plan,
        session=session,
        operation_id=place_op,
    )
    assert rec_replay.commandId == place_op
    assert extra_replay == extra1

    with pytest.raises(ProjectError) as conflict_exc:
        cold_svc.place_storyboard(
            pid,
            confirmed_version=UUID(prev['version']),
            mode='text_only',
            storyboard=plan,
            session=session,
            operation_id=place_op,
        )
    assert conflict_exc.value.code == 'command_conflict'


def test_tabular_order_mixed_sources_standalone_cli_sessions_and_bilingual_templates(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    store = CreationProjects(local)
    configs, model_ids = _save_mock_configs(tmp_path)
    pid, owner_session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='CLI & Bilingual Suite').status == 'applied'
    store.open(pid, owner_session)
    service = CreationStoryboardService(store, configs=configs)

    csv_aba = (
        '场次,镜号,角色,台词,画面,道具\n'
        '第一场 候车厅,01,林夏 / 陈舟,林夏：等一下！ | 陈舟：来不及了。,林夏递出旧怀表,旧怀表\n'
        '第二场 站台,02,陈舟,快上车！,列车进站,\n'
        '第一场 候车厅,03,林夏,他把旧怀表落下了。,空荡候车厅长椅,旧怀表\n'
    ).encode('utf-8')
    aba_asset = _import_project_file(store, pid, owner_session, 'aba.csv', csv_aba)
    draft_aba = service.draft_from_script(pid, asset_id=aba_asset.id, session=owner_session)
    sb_aba = Storyboard.model_validate(draft_aba['storyboard'])
    assert [sc.title for sc in sb_aba.scenes] == ['第一场 候车厅', '第二场 站台', '第一场 候车厅']
    assert len(sb_aba.scenes[0].shots[0].characterKeys) == 2
    assert len(sb_aba.scenes[0].shots[0].propKeys) == 1

    narrative_md = _import_project_file(
        store, pid, owner_session, 'story.md',
        '第一场 书房\n道具：青玉印章\n△ 沈默拿起青玉印章仔细端详。\n沈默：印文是反的。\n'.encode('utf-8'),
    )
    pure_sfx_csv = _import_project_file(
        store, pid, owner_session, 'sfx_only.csv', '镜号,音效\n01,窗外闷雷声\n'.encode('utf-8'),
    )
    draft_mixed = service.draft_from_script(pid, asset_ids=(narrative_md.id, pure_sfx_csv.id), session=owner_session)
    sb_mixed = Storyboard.model_validate(draft_mixed['storyboard'])
    assert len(sb_mixed.scenes) == 1 and sb_mixed.scenes[0].title == '第一场 书房'
    assert sb_mixed.scenes[0].shots[0].soundCue == '窗外闷雷声'
    assert len(sb_mixed.scenes[0].shots[0].propKeys) == 1

    draft_en = service.draft_from_script(
        pid,
        title='Midnight Platform',
        text='## Scene 1 INT. PLATFORM - NIGHT\nCast: Erin, Cole\nProps: Brass Compass\nErin: The compass still points north.\n',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='suspense-noir', imageModelConfigId=model_ids['image'],
            videoModelConfigId=None, speechModelConfigId=None,
        ),
        session=owner_session,
        locale='en-US',
    )
    sb_en = Storyboard.model_validate(draft_en['storyboard'])
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in sb_en.overview)
    for asset_spec in sb_en.assets:
        assert not any('\u4e00' <= ch <= '\u9fff' for ch in asset_spec.description)

    _, prev_en = service.preview_storyboard(pid, sb_en, mode='workbench_workflow', locale='en-US')
    caps = prev_en['resolvedCapabilities']
    assert caps['imageModel']['status'] == 'configured'
    assert caps['videoModel']['status'] == 'configured'
    assert caps['videoModel']['modelConfigId'] == str(model_ids['video'])
    assert caps['speechModel']['status'] == 'disabled'

    rec_en, extra_en = service.place_storyboard(
        pid, confirmed_version=UUID(prev_en['version']), mode='workbench_workflow', storyboard=sb_en,
        session=owner_session, locale='en-US',
    )
    assert rec_en.status == 'applied'
    sync_en = service.sync_drama_timeline(pid, workflow_id=extra_en['workflowId'], session=owner_session, locale='en-US')
    tl_en_doc = next(d for d in store.snapshot(pid).editorDocuments if d.id == UUID(sync_en['timelineEditorId']))
    for tr in tl_en_doc.data.tracks:
        assert not any('\u4e00' <= ch <= '\u9fff' for ch in tr.title)
        assert ' / ' not in tr.title

    with local.transaction() as db:
        proj_dir, _, _ = store._load(db, pid)
    agent_cfg = _local_model(configs, 'agent', 'test-agent-model', 'http://127.0.0.1:12345/v1')
    agent_turn_id = uuid4()
    agent_tools = AgentTools(store, None, configs)
    exec_ctx = RunContext(
        runtime='default', project_id=pid, turn_id=agent_turn_id, session=owner_session, directory=proj_dir,
        config=agent_cfg, messages=[], selected_skills=[], mode='auto', task_stage='running',
    )
    gw = ToolGateway(agent_tools, exec_ctx)
    agent_draft_res = asyncio.run(
        gw.call('d1', 'storyboard_draft', {'title': 'Agent Script', 'text': '## Scene 1\nErin: Hello from agent.\n'})
    )
    assert agent_draft_res.error is None
    agent_src_asset = next(
        a for a in store.snapshot(pid).assets if str(a.id) == agent_draft_res.value['sourceAssetId']
    )
    assert agent_src_asset.provenance.source == 'agent_written'
    assert agent_src_asset.provenance.agentRunId == agent_turn_id

    local.release(owner_session)

    app = create_app(local)
    http_client = TestClient(app, headers={'X-OpenDirector-Request': '1'})
    request_log: list[tuple[str, str]] = []
    orig_httpx_client = httpx.Client

    def forward(req):
        request_log.append((req.method, req.url.path))
        res = http_client.request(req.method, req.url.path, headers=dict(req.headers), content=req.read())
        return httpx.Response(res.status_code, headers=res.headers, content=res.content)

    monkeypatch.setenv('OPENDIRECTOR_API_URL', 'http://testserver')
    monkeypatch.delenv('OPENDIRECTOR_SESSION', raising=False)
    monkeypatch.delenv('OPENDIRECTOR_AGENT_SOCKET', raising=False)
    monkeypatch.delenv('OPENDIRECTOR_AGENT_HOST', raising=False)
    monkeypatch.setattr(cli.httpx, 'Client', lambda **kw: orig_httpx_client(**kw, transport=httpx.MockTransport(forward)))
    cli_runner = CliRunner()

    request_log.clear()
    res_ro_draft = cli_runner.invoke(
        cli.app, ['--project', str(pid), 'canvas', 'storyboard-draft', '--asset-id', str(agent_src_asset.id)]
    )
    assert res_ro_draft.exit_code == 0, res_ro_draft.output
    assert not any(path.endswith('/open') for _, path in request_log)

    script_file = tmp_path / 'cli_ep.md'
    script_file.write_text('## Scene 1\nErin: Standalone CLI write.\n', encoding='utf-8')
    request_log.clear()
    res_file_draft = cli_runner.invoke(
        cli.app, ['--project', str(pid), 'canvas', 'storyboard-draft', '--file', str(script_file)]
    )
    assert res_file_draft.exit_code == 0, res_file_draft.output
    assert any(path.endswith('/open') for _, path in request_log)
    assert any(m == 'DELETE' and '/api/creation/sessions/' in path for m, path in request_log)

    plan_file = tmp_path / 'cli_plan.json'
    plan_file.write_text(json.dumps(json.loads(res_file_draft.output)['storyboard']), encoding='utf-8')
    request_log.clear()
    saved = tmp_path / 'workbench.json'
    res_wb_prev = cli_runner.invoke(
        cli.app,
        ['--project', str(pid), 'canvas', 'storyboard-preview', '--file', str(plan_file), '--mode', 'workbench_workflow', '--save', str(saved)],
    )
    assert res_wb_prev.exit_code == 0, res_wb_prev.output
    assert json.loads(res_wb_prev.output)['mode'] == 'workbench_workflow'
    assert any(path.endswith('/storyboard/preview') for _, path in request_log)
    assert not any(path.endswith('/open') for _, path in request_log)

    request_log.clear()
    res_noop_sync = cli_runner.invoke(
        cli.app, ['--project', str(pid), 'canvas', 'storyboard-sync-timeline', '--workflow-id', extra_en['workflowId']]
    )
    assert res_noop_sync.exit_code == 0, res_noop_sync.output
    assert json.loads(res_noop_sync.output)['status'] == 'noop'
    assert not any(path.endswith('/open') for _, path in request_log)

    for mode in ('workbench_workflow', 'progressive_workflow'):
        if mode == 'progressive_workflow':
            saved = tmp_path / 'progressive.json'
            res_wb_prev = cli_runner.invoke(cli.app, [
                '--project', str(pid), 'canvas', 'storyboard-preview', '--file', str(plan_file),
                '--mode', mode, '--save', str(saved),
            ])
            assert res_wb_prev.exit_code == 0, res_wb_prev.output
        version = json.loads(res_wb_prev.output)['version']
        args = ['--project', str(pid), 'canvas', 'storyboard-place', '--file', str(saved), '--confirmed-version', version]
        placed = cli_runner.invoke(cli.app, args)
        assert placed.exit_code == 0, placed.output
        result = json.loads(placed.output)
        assert result['readbackVerification']['passed'] and result['mode'] == mode
        recovered = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path)))
        restored = recovered._load_workflow_plan(pid, result['workflowId'])
        assert restored and restored.idsFrozen
        assert restored.scenes == Storyboard.model_validate_json(plan_file.read_text()).scenes
        count = len(store.snapshot(pid).canvasItems)
        assert json.loads(cli_runner.invoke(cli.app, args).output) == result
        assert len(store.snapshot(pid).canvasItems) == count
        assert not store.snapshot(pid).jobs


def test_llm_director_harness_anchoring_repair_and_bilingual_contracts(tmp_path):
    repo_dir = tmp_path / 'llm_harness_repo'
    local = LocalProjects(repo_dir)
    store = CreationProjects(local)
    configs = ModelConfigs(repo_dir)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='LLM Director Harness E2E').status == 'applied'
    store.open(pid, session)

    narrative_script = (
        '# 第1集 末班车对峙\n'
        '人物：\n'
        '林夏：25岁，穿深灰风衣，短发微湿。\n'
        '陈舟：27岁，穿黑色夹克，神情克制。\n\n'
        '## 第1场 夜 内 旧车站候车厅\n'
        '出场：林夏、陈舟\n'
        '道具：旧纸质车票\n'
        '【暴雨敲打高窗与广播检票提示音】\n'
        '△ 林夏把最后一张旧纸质车票推过木桌。\n'
        '陈舟（怔住）：你找了我整整三年，就是为了把这张票塞给我？\n'
        '林夏（低头）：三年前那趟车我没能上车，今晚你不能再错过了。\n'
    )
    script_asset = _import_project_file(store, pid, session, 'ep01_train.md', narrative_script.encode('utf-8'))

    svc_no_llm = CreationStoryboardService(store, configs)
    auto_no_llm = svc_no_llm.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', locale='zh-CN')
    assert auto_no_llm['breakdownMeta']['engine'] == 'rule'
    assert auto_no_llm['breakdownMeta']['harnessValidated'] is True

    app_no_llm = create_app(local)
    client_no_llm = TestClient(app_no_llm, headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
    res_unconf_zh = client_no_llm.post(
        f'/api/creation/projects/{pid}/storyboard/draft',
        headers={'Accept-Language': 'zh-CN'},
        json={'assetId': str(script_asset.id), 'parseMode': 'llm'},
    )
    assert res_unconf_zh.status_code == 409
    assert res_unconf_zh.json()['code'] == 'storyboard_llm_unconfigured'
    assert '语言模型' in res_unconf_zh.json()['detail']

    res_unconf_en = client_no_llm.post(
        f'/api/creation/projects/{pid}/storyboard/draft',
        headers={'Accept-Language': 'en-US'},
        json={'assetId': str(script_asset.id), 'parseMode': 'llm'},
    )
    assert res_unconf_en.status_code == 409
    assert res_unconf_en.json()['code'] == 'storyboard_llm_unconfigured'
    assert 'language model' in res_unconf_en.json()['detail'].lower()

    pro_cfg = _agent_model(configs, 'deepseek-v4-pro', 'sk-test-pro')
    flash_cfg = _agent_model(configs, 'deepseek-flash', 'sk-test-flash')
    img_cfg = _local_model(configs, 'image', 'MiniMax-H3-Image', 'http://127.0.0.1:19999/v1', protocol=None)

    with pytest.raises(ProjectError) as bad_model_exc:
        svc_no_llm.draft_from_script(
            pid,
            asset_id=script_asset.id,
            parse_mode='llm',
            llm_model_config_id=UUID(img_cfg['id']),
            locale='en-US',
        )
    assert bad_model_exc.value.status == 422
    assert bad_model_exc.value.code == 'storyboard_llm_invalid_model'

    llm_calls: list[tuple[str, list[dict]]] = []

    def repair_mock_completer(cfg: dict, req) -> str:
        messages = list(req.messages)
        llm_calls.append((cfg['modelId'], messages))
        anchored_json = json.loads(messages[1]['content'].split(':\n', 1)[1])
        seg_ids_by_kind: dict[str, list[str]] = {}
        for seg in anchored_json['segments']:
            seg_ids_by_kind.setdefault(seg['kind'], []).append(seg['id'])

        if len(llm_calls) == 1:
            bad_payload = {
                'title': '第1集 末班车对峙',
                'overview': '暴雨夜旧车站候车厅，林夏把唯一一张旧车票推给陈舟。',
                'assets': [
                    _llm_asset(
                        'char_linxia', 'character', '林夏',
                        description='25岁年轻女性，齐耳微湿黑短发，深灰色长款风衣，内搭米白高领针织衫',
                        voicePrompt='25岁清冷克制女声，语速偏缓，尾音微颤',
                    ),
                    _llm_asset(
                        'char_chenzhou', 'character', '陈舟', description='27岁青年男性，利落短发，黑色机能夹克，轮廓分明',
                        voicePrompt='27岁低沉沙哑男中音，情绪压抑紧绷',
                    ),
                    _llm_asset(
                        'scene_hall', 'scene', '旧车站候车厅',
                        description='90年代旧火车站候车大厅，高窗暴雨倒影，冷白顶灯与木桌暖光交织',
                    ),
                    _llm_asset(
                        'prop_ticket', 'prop', '旧纸质车票', description='边缘微卷泛黄的硬纸板旧火车票，印着南城末班车字样',
                    ),
                ],
                'scenes': [
                    {
                        'title': '第1场 夜 内 旧车站候车厅',
                        'shots': [
                            dict(
                                number='01', durationMs=3500, sceneKey='scene_hall',
                                characterKeys=['char_linxia', 'char_chenzhou'], propKeys=['prop_ticket'],
                                visualPrompt='竖屏9:16中景建立镜，旧车站候车厅木桌两侧，林夏右手食指按住桌面上的旧纸质车票，陈舟隔桌僵坐对视，高窗雨影斑驳',
                                motionPrompt='镜头从双人隔桌对峙中景缓慢推进至桌面车票与林夏指尖，林夏将旧纸质车票平稳推向陈舟一侧后停手落定',
                                speakerKey='char_chenzhou', dialogue='你找了我整整三年，就是为了把这张票塞给我？',
                                soundCue='暴雨敲打高窗与广播检票提示音', segmentIds=['seg_999'],
                            )
                        ],
                    }
                ],
            }
            return '<think>initial draft with errors</think>\n```json\n' + json.dumps(bad_payload, ensure_ascii=False) + '\n```'

        action_seg_ids = [
            *seg_ids_by_kind.get('scene_heading', []),
            *seg_ids_by_kind.get('sound_cue', []),
            *seg_ids_by_kind.get('action', []),
        ] or [anchored_json['segments'][0]['id']]
        dlg_seg_ids = seg_ids_by_kind['dialogue']

        fixed_payload = {
            'title': '第1集 末班车对峙',
            'overview': '暴雨夜旧车站候车厅，林夏把唯一一张旧纸质车票推给陈舟。',
            'assets': [
                _llm_asset(
                    'char_linxia', 'character', '林夏',
                    description='25岁年轻女性，齐耳微湿黑短发，深灰色长款风衣，内搭米白高领针织衫',
                    voicePrompt='25岁清冷克制女声，语速偏缓，尾音微颤',
                ),
                _llm_asset(
                    'char_chenzhou', 'character', '陈舟', description='27岁青年男性，利落短发，黑色机能夹克，轮廓分明',
                    voicePrompt='27岁低沉沙哑男中音，情绪压抑紧绷',
                ),
                _llm_asset(
                    'scene_hall', 'scene', '旧车站候车厅',
                    description='90年代旧火车站候车大厅，高窗暴雨倒影，冷白顶灯与木桌暖光交织',
                ),
                _llm_asset('prop_ticket', 'prop', '旧纸质车票', description='边缘微卷泛黄的硬纸板旧火车票，印着南城末班车字样'),
            ],
            'scenes': [
                {
                    'title': '第1场 夜 内 旧车站候车厅',
                    'shots': [
                        dict(
                            number='01', durationMs=3000, sceneKey='scene_hall',
                            characterKeys=['char_linxia', 'char_chenzhou'], propKeys=['prop_ticket'],
                            visualPrompt='竖屏9:16高机位中景，旧车站候车厅木桌前，穿深灰风衣的林夏指尖抵住旧纸质车票起点定格，冷白顶灯照亮雨夜桌面',
                            motionPrompt='固定机位微俯缓推，林夏把旧纸质车票顺着木桌推到穿黑色夹克的陈舟面前后缓缓收回手落定',
                            speakerKey=None, dialogue=None, soundCue='暴雨敲打高窗与广播检票提示音',
                            segmentIds=action_seg_ids,
                        ),
                        dict(
                            number='02', durationMs=5500, sceneKey='scene_hall',
                            characterKeys=['char_chenzhou', 'char_linxia'], propKeys=['prop_ticket'],
                            visualPrompt='竖屏9:16过肩近景，前景虚化林夏肩线，穿黑色夹克的陈舟垂眼盯着桌上的旧纸质车票神情怔住',
                            motionPrompt='镜头缓慢推近陈舟面部近景，陈舟猛然抬眼直视林夏并开口质问，胸口微幅起伏落定',
                            speakerKey='char_chenzhou', dialogue='你找了我整整三年，就是为了把这张票塞给我？',
                            soundCue=None, segmentIds=[dlg_seg_ids[0]],
                        ),
                        dict(
                            number='03', durationMs=5500, sceneKey='scene_hall', characterKeys=['char_linxia'],
                            propKeys=[], visualPrompt='竖屏9:16特写，穿深灰风衣微湿短发的林夏微垂眼帘，眼眶泛红，高窗雨影掠过侧脸',
                            motionPrompt='极缓推镜至林夏面部大特写，林夏低头轻声说完台词后抿紧嘴唇抬眼凝视落定',
                            speakerKey='char_linxia', dialogue='三年前那趟车我没能上车，今晚你不能再错过了。',
                            soundCue=None, segmentIds=[dlg_seg_ids[1]],
                        ),
                    ],
                }
            ],
        }
        return json.dumps(fixed_payload, ensure_ascii=False)

    svc_repair = CreationStoryboardService(store, configs, llm_complete=repair_mock_completer)
    draft_repaired = svc_repair.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', locale='zh-CN')

    assert len(llm_calls) == 2
    assert llm_calls[0][0] == 'deepseek-flash'
    first_anchored = json.loads(llm_calls[0][1][1]['content'].split(':\n', 1)[1])
    assert all('25岁，穿深灰风衣' not in s['text'] for s in first_anchored['segments'] if s['kind'] == 'dialogue')
    repair_feedback_msg = llm_calls[1][1][-1]['content']
    assert 'seg_999' in repair_feedback_msg
    assert '三年前那趟车我没能上车' in repair_feedback_msg
    meta = draft_repaired['breakdownMeta']
    assert meta['engine'] == 'llm'
    assert meta['modelName'] == 'deepseek-flash'
    assert meta['modelConfigId'] == flash_cfg['id']
    assert meta['harnessValidated'] is True
    assert meta['repairAttempts'] == 1

    sb = Storyboard.model_validate(draft_repaired['storyboard'])
    assert len(sb.scenes) == 1 and len(sb.scenes[0].shots) == 3
    chars_by_key = {a.key: a for a in sb.assets if a.kind == 'character'}
    assert chars_by_key['char_linxia'].voicePrompt == '25岁清冷克制女声，语速偏缓，尾音微颤'
    assert chars_by_key['char_linxia'].defaultVoiceName is None

    for sh in sb.scenes[0].shots:
        assert len(sh.sources) >= 1
        for src in sh.sources:
            assert src.assetId == script_asset.id
            assert src.locator and src.locator.startswith('L')

    _, wb_preview = svc_repair.preview_storyboard(pid, sb, mode='workbench_workflow', locale='zh-CN')
    assert wb_preview['shotCount'] == 3
    assert wb_preview['plannedNodes']['mediaJobsSubmitted'] == 0

    shot_xlsx_bytes = _sheet_bytes(
        ('场次', '镜号', '时长(秒)', '画面描述', '说话人', '台词'),
        (
            '第一场 候车厅', 'S1-A', '2s', '特写旧车票推过桌面', '林夏',
            '这张末班车票我替你留了整整三年，今天无论如何你都必须带着它离开这座城市！',
        ),
        ('第一场 候车厅', 'S1-B', '3.5s', '陈舟猛然抬头', '陈舟', '我不走。'),
    )
    table_asset = _import_project_file(store, pid, session, 'shots.xlsx', shot_xlsx_bytes)

    def table_mock_completer(cfg: dict, req) -> str:
        return json.dumps(
            {
                'title': '候车厅分镜表',
                'overview': '双镜紧凑对峙。',
                'assets': [
                    _llm_asset(
                        'char_linxia', 'character', '林夏', description='深灰风衣短发女青年', voicePrompt='坚定女声',
                    ),
                    _llm_asset('char_chenzhou', 'character', '陈舟', description='黑夹克男青年', voicePrompt='低沉男声'),
                    _llm_asset('scene_1', 'scene', '候车厅', description='旧车站候车厅木桌'),
                ],
                'scenes': [
                    {
                        'title': '第一场 候车厅',
                        'shots': [
                            dict(
                                number='S1-A', durationMs=9000, sceneKey='scene_1',
                                characterKeys=['char_linxia'], propKeys=[],
                                visualPrompt='竖屏9:16桌面特写，林夏手指按住旧车票边缘定格',
                                motionPrompt='固定特写镜头，林夏将车票推过木桌落定', speakerKey='char_linxia',
                                dialogue='这张末班车票我替你留了整整三年，今天无论如何你都必须带着它离开这座城市！',
                                segmentIds=['seg_001'],
                            ),
                            dict(
                                number='S1-B', durationMs=3500, sceneKey='scene_1',
                                characterKeys=['char_chenzhou'], propKeys=[],
                                visualPrompt='竖屏9:16近景，陈舟低头凝视桌面车票',
                                motionPrompt='快速缓推，陈舟猛然抬头直视前方开口落定', speakerKey='char_chenzhou',
                                dialogue='我不走。', segmentIds=['seg_002'],
                            ),
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )

    svc_table = CreationStoryboardService(store, configs, llm_complete=table_mock_completer)
    table_draft = svc_table.draft_from_script(
        pid,
        asset_id=table_asset.id,
        parse_mode='llm',
        llm_model_config_id=UUID(pro_cfg['id']),
        locale='zh-CN',
    )
    assert table_draft['breakdownMeta']['modelName'] == 'deepseek-v4-pro'
    table_sb = Storyboard.model_validate(table_draft['storyboard'])
    assert [sh.number for sh in table_sb.scenes[0].shots] == ['S1-A', 'S1-B']
    assert table_sb.scenes[0].shots[0].durationMs == 2000
    assert table_sb.scenes[0].shots[0].sources[0].locator == '分镜!R2'
    assert len(table_draft['timingWarnings']) == 1
    assert table_draft['timingWarnings'][0]['shotNumber'] == 'S1-A'

    def failing_completer(cfg: dict, req) -> str:
        raise RuntimeError('upstream timeout')

    svc_fail = CreationStoryboardService(store, configs, llm_complete=failing_completer)
    fallback_res = svc_fail.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', locale='zh-CN')
    assert fallback_res['breakdownMeta']['engine'] == 'rule_fallback'
    assert fallback_res['breakdownMeta']['modelName'] == 'deepseek-flash'
    assert len(fallback_res['breakdownMeta']['notes']) >= 1

    with pytest.raises(ProjectError) as strict_fail_exc:
        svc_fail.draft_from_script(pid, asset_id=script_asset.id, parse_mode='llm', locale='en-US')
    assert strict_fail_exc.value.code == 'storyboard_llm_failed'
    assert 'deepseek-flash' in str(strict_fail_exc.value)


def test_real_ndjson_streaming_storyboard_draft_and_incremental_scanner(tmp_path):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    repo_dir = tmp_path / 'stream_harness_repo'
    local = LocalProjects(repo_dir)
    store = CreationProjects(local)
    configs = ModelConfigs(repo_dir)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='LLM Stream Harness E2E').status == 'applied'
    store.open(pid, session)
    hub = ProjectEventHub()

    raw_script = (
        '# 第1集 末班列车\n'
        '## 第1场 夜 内 旧车站候车厅\n'
        '出场：林夏、陈舟\n'
        '道具：旧纸质车票\n'
        '△ 暴雨敲打高窗，林夏把最后一张旧纸质车票推过木桌。\n'
        '陈舟：你找了我整整三年，就是为了把这张票塞给我？\n'
        '林夏：三年前那趟车我没能上车，今晚你不能再错过了。\n'
    )
    script_asset = _import_project_file(store, pid, session, 'ep1_stream.md', raw_script.encode('utf-8'))

    app_no_llm = create_app(local)
    with TestClient(app_no_llm, headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}) as client_no_llm:
        res_409 = client_no_llm.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(script_asset.id), 'parseMode': 'llm'},
            headers={'Accept-Language': 'zh-CN'},
        )
        assert res_409.status_code == 409
        assert res_409.json()['code'] == 'storyboard_llm_unconfigured'

        res_rule = client_no_llm.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(script_asset.id), 'parseMode': 'rule'},
            headers={'Accept-Language': 'zh-CN'},
        )
        assert res_rule.status_code == 200
        assert 'application/x-ndjson' in res_rule.headers['content-type']
        rule_events = [json.loads(ln) for ln in res_rule.text.splitlines() if ln.strip()]
        assert [ev['type'] for ev in rule_events] == ['anchoring_done', 'verifying', 'l5_gate_report', 'complete']
        assert rule_events[0]['parseMode'] == 'rule'
        assert rule_events[0]['totalSegments'] >= 3
        assert rule_events[-1]['response']['breakdownMeta']['engine'] == 'rule'

    flash_cfg = _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

    stream_attempts: list[int] = []

    async def mock_token_stream(cfg: dict, req):
        attempt_no = len(stream_attempts) + 1
        stream_attempts.append(attempt_no)
        anchored_json = json.loads(req.messages[1]['content'].split(':\n', 1)[1])
        all_seg_ids = [s['id'] for s in anchored_json['segments']]
        dlg_seg_ids = [s['id'] for s in anchored_json['segments'] if s['kind'] == 'dialogue']
        early_seg_ids = [sid for sid in all_seg_ids if sid not in dlg_seg_ids] or [all_seg_ids[0]]

        yield {'type': 'thinking'}

        if attempt_no == 1:
            payload_obj = {
                'title': '第1集 末班列车',
                'overview': '暴雨夜候车厅对峙。',
                'assets': [
                    _llm_asset(
                        'char_01', 'character', '林夏', description='25岁年轻女性，深灰长风衣，微湿短发',
                        voicePrompt='清冷克制女声',
                    ),
                ],
                'scenes': [
                    {
                        'title': '第1场 夜 内 旧车站候车厅',
                        'shots': [
                            dict(
                                number='01', durationMs=4000, segmentIds=['seg_999'], sceneKey='旧车站候车厅',
                                characterKeys=['char_01'], propKeys=[],
                                visualPrompt='竖屏9:16中景，林夏手按桌面车票定格', motionPrompt='缓推镜头，林夏推过车票落定',
                                speakerKey=None, dialogue=None,
                            )
                        ],
                    }
                ],
            }
        else:
            payload_obj = {
                'title': '第1集 末班列车',
                'overview': '暴雨夜旧车站候车厅，林夏把最后一张车票推给陈舟。',
                'assets': [
                    _llm_asset(
                        'char_01', 'character', '林夏', description='25岁年轻女性，深灰长风衣，微湿短发',
                        voicePrompt='清冷克制女声',
                    ),
                    _llm_asset(
                        'char_02', 'character', '陈舟', description='27岁男性，黑色夹克，轮廓分明',
                        voicePrompt='低沉男中音',
                    ),
                    _llm_asset('scene_01', 'scene', '旧车站候车厅', description='90年代旧候车厅，高窗雨影与冷白顶灯'),
                    _llm_asset('prop_01', 'prop', '旧纸质车票', description='印有“南城 {末班}”字样的泛黄硬纸车票'),
                ],
                'scenes': [
                    {
                        'title': '第1场 夜 内 旧车站候车厅',
                        'shots': [
                            dict(
                                number='01', durationMs=3200, segmentIds=early_seg_ids, sceneKey='scene_01',
                                characterKeys=['char_01', 'char_02'], propKeys=['prop_01'],
                                visualPrompt='竖屏9:16中景建立镜，林夏指尖按住旧纸质车票定格',
                                motionPrompt='缓推桌面特写，林夏将旧纸质车票推向陈舟落定', speakerKey=None, dialogue=None,
                            ),
                            dict(
                                number='02', durationMs=5200, segmentIds=[dlg_seg_ids[0]], sceneKey='scene_01',
                                characterKeys=['char_02', 'char_01'], propKeys=['prop_01'],
                                visualPrompt='竖屏9:16过肩近景，陈舟垂眸凝视车票神情怔住',
                                motionPrompt='镜头缓推面部近景，陈舟抬眼开口质问后落定', speakerKey='char_02',
                                dialogue='你找了我整整三年，就是为了把这张票塞给我？',
                            ),
                            dict(
                                number='03', durationMs=5400, segmentIds=[dlg_seg_ids[1]], sceneKey='scene_01',
                                characterKeys=['char_01'], propKeys=[],
                                visualPrompt='竖屏9:16特写，林夏眼眶微红低垂眼帘',
                                motionPrompt='极缓推大特写，林夏轻声说完台词后抬眼凝视落定', speakerKey='char_01',
                                dialogue='三年前那趟车我没能上车，今晚你不能再错过了。',
                            ),
                        ],
                    }
                ],
            }

        full_json = '<think>拆解场次与分镜锚点...</think>\n' + json.dumps(payload_obj, ensure_ascii=False)

        step = 9
        for idx in range(0, len(full_json), step):
            yield full_json[idx:idx + step]

    svc_stream = CreationStoryboardService(store, configs, llm_stream=mock_token_stream)
    app_stream = FastAPI()
    app_stream.include_router(
        register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub, service=svc_stream, configs=configs)
    )

    with TestClient(app_stream) as client:
        res = client.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(script_asset.id), 'parseMode': 'llm', 'llmModelConfigId': flash_cfg['id']},
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': str(session)},
        )
        assert res.status_code == 200
        events = [json.loads(ln) for ln in res.text.splitlines() if ln.strip()]

    assert events[0]['type'] == 'anchoring_done'
    assert events[0]['modelName'] == 'deepseek-flash'
    total_segs = events[0]['totalSegments']
    assert total_segs >= 3
    assert len(events[0]['segments']) == total_segs

    assert any(ev['type'] == 'repairing' and ev['attempt'] == 2 for ev in events)
    assert events[-1]['type'] == 'complete'
    assert events[-1]['response']['breakdownMeta']['repairAttempts'] == 1
    assert len(events[-1]['response']['storyboard']['scenes'][0]['shots']) == 3

    attempt2_deltas = [ev for ev in events if ev['type'] == 'llm_delta' and ev['attempt'] == 2]
    assert len(attempt2_deltas) >= 6
    chars_seq = [ev['receivedChars'] for ev in attempt2_deltas]
    tokens_seq = [ev['receivedTokens'] for ev in attempt2_deltas]
    assert chars_seq == sorted(chars_seq) and chars_seq[-1] > 200
    assert tokens_seq == sorted(tokens_seq) and tokens_seq[-1] > 15

    asset_counts = [len(ev['latestAssets']) for ev in attempt2_deltas]
    shot_counts = [len(ev['latestShots']) for ev in attempt2_deltas]
    seg_progress = [ev['coveredSegmentIndex'] for ev in attempt2_deltas]

    assert asset_counts[0] == 0
    assert 1 in asset_counts and 2 in asset_counts and 3 in asset_counts and asset_counts[-1] == 4

    assert shot_counts[0] == 0
    assert 1 in shot_counts and 2 in shot_counts and shot_counts[-1] == 3

    assert seg_progress == sorted(seg_progress)
    assert seg_progress[0] == 0 and seg_progress[-1] == total_segs
    phases_seen = [ev['currentPhase'] for ev in attempt2_deltas]
    assert 'thinking' in phases_seen
    assert 'extracting_assets' in phases_seen
    assert 'staging_shots' in phases_seen

    async def broken_stream(cfg: dict, req):
        yield '{"title": "半截中断",'
        raise RuntimeError('upstream socket reset')

    svc_broken = CreationStoryboardService(store, configs, llm_stream=broken_stream)
    app_broken = FastAPI()
    app_broken.include_router(
        register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub, service=svc_broken, configs=configs)
    )
    with TestClient(app_broken) as client_broken:
        res_err = client_broken.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(script_asset.id), 'parseMode': 'llm'},
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': str(session)},
        )
        assert res_err.status_code == 200
        err_events = [json.loads(ln) for ln in res_err.text.splitlines() if ln.strip()]
        assert err_events[0]['type'] == 'anchoring_done'
        assert err_events[-1]['type'] == 'error'
        assert err_events[-1]['code'] == 'storyboard_llm_failed'


def test_director_tsv_preserves_multiline_cues_and_reports_missing_speakers(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import compile_shot_prompts
    from opendirector.domain.creation.storyboard import with_derived_timecodes

    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    table = (
        '1-1 观星台\t1-2 校准室\n'
        '镜号\t起始时码\t镜长（秒）\t景别与机位\t运镜\t起始画面\t动作与落点\t台词\t声音与剪辑\t画面文字\n'
        '1-1-01\t00:00\t2\t全景·俯拍\t固定\t米洛举手\t米洛指向北方\t"米洛（轻声）\n看，"\t海浪声\t米洛·安德森，观测员\n'
        '1-1-02\t00:02\t3\t近景·平视\t缓推\t瑞雅抬头\t瑞雅点头\t"米洛（画外续）\n北边那颗星又亮起来了。"\t风声\t延续上镜字幕\n'
        '1-1-03\t00:05\t4\t中景·侧拍\t固定\t瑞雅拿起相机\t瑞雅按下快门\t\t快门声\t瑞雅·森田，摄影师\n'
        '1-2-01\t00:09\t2\t特写·俯拍\t固定\t测绘员打开星图\t米洛看图\t"测绘员（认真）\n两次观测的位置恰好重合了。"\t纸声\n'
    )
    draft = service.draft_from_script(pid, text=table, session=session, locale='zh-CN')
    sb = Storyboard.model_validate(draft['storyboard'])
    platform, lab = sb.scenes
    assert '观星台' in platform.title and '校准室' in lab.title
    assert {a.name for a in sb.assets if a.kind == 'character'} == {'米洛', '瑞雅'}
    first, reply, last = platform.shots
    assert first.overlayText == reply.overlayText == '米洛·安德森，观测员'
    assert reply.overlayContinueFromPrev and not last.overlayContinueFromPrev
    assert reply.dialogueSpec.line == '北边那颗星又亮起来了。'
    assert reply.dialogueSpec.deliveryMode == 'off_screen' and reply.dialogueSpec.isContinuation
    assert reply.dialogueSpec.speakerRef == first.dialogueSpec.speakerRef == '@char_01'
    compiled = compile_shot_prompts(sb, reply, locale='zh-CN')
    assert '@米洛-常态' in compiled.l2Block and '@瑞雅-常态' in compiled.l2Block
    assert '画外' in compiled.l4VideoBlock and '闭口倾听' not in compiled.l4VideoBlock
    assert '闭唇' in compiled.l5RulesBlock and '禁 BGM、禁字幕' in compiled.l5RulesBlock

    assert lab.shots[0].startTimecode == '00:09' and sb.formattedDuration == '00:11'
    edited = first.model_copy(update={'durationMs': 5000})
    scene = platform.model_copy(update={'shots': (edited, reply, last)})
    updated = with_derived_timecodes(sb.model_copy(update={'scenes': (scene, lab)}))
    assert updated.scenes[0].shots[1].startTimecode == '00:05'
    assert updated.scenes[1].shots[0].startTimecode == '00:12' and updated.formattedDuration == '00:14'

    gate = draft['l5Checklist']
    assert gate['unregisteredCharacterNames'] == ['测绘员']
    assert gate['speechOverflowShotIds'] == ['1-2-01']
    assert gate['twoSecondFastCutCount'] == 2
    issues = [item for item in gate['items'] if item['code'] == 'l2_unregistered_asset_ref']
    assert len(issues) == 1 and issues[0]['actionParams']['shotIds'] == ['1-2-01']
    readback = draft['readbackVerification']
    assert not readback['passed'] and readback['checkedCounts']['shots'] == 4
    assert any('测绘员' in d['message'] or '测绘员' in (d.get('actual') or '') for d in readback['discrepancies'])
    _, preview = service.preview_storyboard(pid, sb, mode='progressive_workflow', locale='zh-CN')
    with pytest.raises(ProjectError) as exc:
        service.place_storyboard(
            pid, confirmed_version=UUID(preview['version']), mode='progressive_workflow',
            storyboard=sb, session=session, locale='zh-CN',
        )
    assert exc.value.code == 'storyboard_asset_reference'


def test_l1_l5_frozen_patch_ids_blast_radius_and_isolated_rebreak_segment(tmp_path):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from opendirector.domain.creation.drama_l1_l5 import next_patch_segment_id, next_patch_shot_id
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    assert next_patch_shot_id(['1-1-06'], '1-1-06', '1-1') == '1-1-06a'
    assert next_patch_shot_id(['1-1-06', '1-1-06a'], '1-1-06', '1-1') == '1-1-06b'
    assert next_patch_segment_id(['1-1-seg1'], '1-1-seg1', '1-1') == '1-1-seg1a'

    repo_dir = tmp_path / 'rebreak_repo'
    local = LocalProjects(repo_dir)
    store = CreationProjects(local)
    configs = ModelConfigs(repo_dir)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Rebreak & Blast Radius').status == 'applied'
    store.open(pid, session)
    flash_cfg = _agent_model(configs, 'deepseek-flash', 'sk-test')

    def mock_rebreak_call(cfg: dict, req):
        return json.dumps(
            {
                'shots': [
                    {
                        'durationMs': 3000,
                        'shotSizeAndAngle': '近景·平视',
                        'cameraMove': '固定',
                        'subjectRefs': [{'assetKey': '@char_01'}],
                        'environmentRef': {'assetKey': '@scene_01'},
                        'lighting': '冷白顶光',
                        'firstFrame': '@char_01 站在 @scene_01 桌前按住车票',
                        'actionAndLanding': '@char_01 推过车票落定',
                        'dialogue': {'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '拿好车票。'},
                        'soundAndEdit': '纸张摩擦声',
                    },
                    {
                        'durationMs': 2500,
                        'shotSizeAndAngle': '特写·俯拍',
                        'cameraMove': '缓推车票',
                        'subjectRefs': [{'assetKey': '@char_01'}],
                        'environmentRef': {'assetKey': '@scene_01'},
                        'lighting': '冷白顶光',
                        'firstFrame': '@char_01 指尖离开桌面边缘',
                        'actionAndLanding': '@char_01 收回右手落定',
                        'dialogue': None,
                        'soundAndEdit': '雨声渐强',
                    },
                ]
            },
            ensure_ascii=False,
        )

    svc = CreationStoryboardService(store, configs, llm_complete=mock_rebreak_call)
    draft_res = svc.draft_from_script(
        pid,
        text='# 末班车\n第一场 候车厅\n人物：林夏\n△ 林夏站在桌前。\n第二场 站台\n人物：林夏\n△ 林夏走向列车。',
        parse_mode='rule',
        session=session,
        locale='zh-CN',
    )
    sb_initial = Storyboard.model_validate(draft_res['storyboard']).model_copy(update={'idsFrozen': True})
    sc2_before = sb_initial.scenes[1].model_dump(mode='json')
    target_seg_id = sb_initial.l3Segments[0].id

    hub = ProjectEventHub()
    app = FastAPI()
    app.include_router(register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub, service=svc, configs=configs))
    with TestClient(app) as client:
        rb_res = client.post(
            f'/api/creation/projects/{pid}/storyboard/rebreak-segment',
            json={
                'storyboard': sb_initial.model_dump(mode='json'),
                'segmentId': target_seg_id,
                'instruction': '拆成两镜快切',
                'llmModelConfigId': flash_cfg['id'],
            },
            headers={'Accept-Language': 'zh-CN'},
        )
        assert rb_res.status_code == 200
        rb_body = rb_res.json()

    sb_rebroken = Storyboard.model_validate(rb_body['storyboard'])

    assert len(sb_rebroken.scenes[0].shots) == 2
    assert sb_rebroken.scenes[0].shots[1].number.endswith('a')
    assert sb_rebroken.scenes[1].shots[0].firstFrame == sc2_before['shots'][0]['firstFrame']
    assert sb_rebroken.scenes[1].shots[0].startTimecode == '00:06'

    _, prev = svc.preview_storyboard(pid, sb_rebroken, mode='progressive_workflow', locale='zh-CN')
    svc.place_storyboard(pid, confirmed_version=UUID(prev['version']), mode='progressive_workflow', storyboard=sb_rebroken, session=session)
    snap = store.snapshot(pid)
    subj_doc = next(ed for ed in snap.editorDocuments if ed.kind == 'subject')
    updated_subj_doc = subj_doc.model_copy(
        update={'data': subj_doc.data.model_copy(update={'description': '新换装设定'})}
    )
    assert send(
        store,
        pid,
        'editor.save',
        session=session,
        versions=[ObjectVersion(objectType='editor_document', id=subj_doc.id, revision=subj_doc.revision).model_dump(mode='json')],
        document=updated_subj_doc.model_dump(mode='json'),
    ).status == 'applied'

    _, prev_after_bump = svc.preview_storyboard(pid, sb_rebroken, mode='progressive_workflow', locale='zh-CN')
    assert prev_after_bump['blastRadius']['staleShotCount'] >= 1


def test_multipass_layered_streaming_auto_max_tokens_clamp_and_batch_truncation_continuation(tmp_path):
    import httpx
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from opendirector.application.creation.drama_llm_harness import (
        _resolve_drama_output_max_tokens,
        _stream_provider_sse_with_auto_clamp,
    )
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    flash_raw_cfg = {
        'id': str(uuid4()),
        'kind': 'agent',
        'url': 'https://api.deepseek.com/v1',
        'modelId': 'deepseek-flash',
        'apiKey': 'sk-test-clamp',
        'connectionType': 'api',
        'protocol': 'openai',
        'maxTokens': 2048,
    }
    assert _resolve_drama_output_max_tokens(flash_raw_cfg) == 32768

    seen_budgets: list[int] = []

    async def clamp_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode('utf-8'))
        req_max = int(body['max_tokens'])
        seen_budgets.append(req_max)
        if req_max > 8192:
            return httpx.Response(
                400,
                json={
                    'error': {
                        'message': 'Invalid max_tokens value, the valid range of max_tokens is [1, 8192]',
                        'type': 'invalid_request_error',
                    }
                },
            )
        sse_lines = (
            'data: {"choices":[{"delta":{"content":"{\\"ok\\":true}"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
            'data: [DONE]\n\n'
        )
        return httpx.Response(200, text=sse_lines, headers={'Content-Type': 'text/event-stream'})

    async def run_clamp_probe():
        evs = []
        async for ev in _stream_provider_sse_with_auto_clamp(
            flash_raw_cfg,
            ({'role': 'user', 'content': 'ping'},),
            transport=httpx.MockTransport(clamp_handler),
        ):
            evs.append(ev)
        return evs

    clamp_events = asyncio.run(run_clamp_probe())
    assert seen_budgets == [32768, 8192]
    assert any(ev.get('type') == 'delta' and ev.get('text') == '{"ok":true}' for ev in clamp_events)
    assert any(ev.get('type') == 'truncated' and ev.get('finishReason') == 'length' for ev in clamp_events)

    repo_dir = tmp_path / 'multipass_repo'
    local = LocalProjects(repo_dir)
    store = CreationProjects(local)
    configs = ModelConfigs(repo_dir)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Multipass Observatory E2E').status == 'applied'
    store.open(pid, session)

    flash_saved = _agent_model(configs, 'deepseek-flash', 'sk-multipass', url='http://127.0.0.1:19998/v1')

    three_scene_script = (
        '【第1集】\n'
        '场 1-1 内 夜 岬湾观星台\n'
        '出场人物：米洛·安德森（男主，天文观测站组长），瑞雅·森田（女主，星空摄影师），测绘员，志愿者们\n'
        '【字幕】岬湾，8月12日21:10。流星观测日。\n'
        '△薄云散开，米洛抬头看向北方。\n'
        '米洛（从容）：灯塔上方的星星出来了。\n'
        '瑞雅（惊喜，微笑）：快看！我的长焦相机拍到了两条亮线！\n'
        '米洛（沉吟，点头）：先去校准室看看星图。\n\n'
        '场 1-2 内 夜 星图校准室\n'
        '出场人物：米洛，测绘员，瑞雅，方辰（同事，北塔资料员）\n'
        '△米洛站在投影台边，测绘员调亮灯光。\n'
        '测绘员（平静）：北塔也拍到了这两条亮线。\n'
        '瑞雅（好奇）：两边拍到的画面一样吗？\n'
        '方辰（兴奋，点头）：我来把照片叠起来！\n'
        '△方辰展开坐标网，两条亮线重合。\n\n'
        '场 2-1 内 夜 星图校准室\n'
        '出场人物：米洛，方辰，瑞雅，测绘员，四名志愿者\n'
        '△米洛看向瑞雅手中的照片。\n'
        '米洛（诧异）：中间怎么还有个小亮点？\n'
        '方辰（指向星图）：那是附近的另一颗星！\n'
    )
    script_asset = _import_project_file(store, pid, session, 'observatory_3sc.txt', three_scene_script.encode('utf-8'))

    call_log: list[dict] = []
    truncated_once_for_sc2 = {'fired': False}

    async def multipass_mock_stream(cfg: dict, req):
        user_msg = req.messages[1]['content']
        payload_json = json.loads(user_msg.split(':\n', 1)[1])
        is_pass1 = 'segments' in payload_json and 'batchSourceSegments' not in payload_json
        call_log.append({'isPass1': is_pass1, 'maxTokens': req.max_tokens, 'payload': payload_json})

        if is_pass1:
            hint_names = [h['name'] for h in payload_json['knownCharacterHints']]
            assert '米洛·安德森' in hint_names
            assert '米洛' not in hint_names
            assert not any('天文观测站组长' in n for n in hint_names)

            segs = payload_json['segments']
            sc_bounds = [i for i, s in enumerate(segs) if s['kind'] == 'scene_heading']
            p1_obj = {
                'episodeId': '1',
                'title': '两条星轨',
                'overview': '观测员对比星空照片。',
                'assets': [
                    _llm_asset(
                        'char_01', 'character', '米洛·安德森', anchor='35岁观测员，短发方脸', baseOutfit='灰色防风衣',
                    ),
                    _llm_asset('char_02', 'character', '瑞雅·森田', anchor='29岁摄影师，齐肩短发', baseOutfit='蓝色夹克'),
                    _llm_asset('char_03', 'character', '方辰', anchor='40岁资料员，圆框眼镜', baseOutfit='浅绿衬衫'),

                    _llm_asset('char_04', 'character', '测绘员/志愿者群像', anchor='白衣测绘员与蓝衣志愿者'),
                    _llm_asset('scene_01', 'scene', '岬湾观星台', anchor='圆形观星平台', spatialTopology='圆顶位于左侧'),
                    _llm_asset('scene_02', 'scene', '星图校准室', anchor='带投影台的校准室', spatialTopology='投影台在中央'),
                    _llm_asset('prop_01', 'prop', '长焦相机', anchor='银色长焦相机'),
                    _llm_asset('prop_02', 'prop', '坐标网', anchor='半透明方格坐标网'),
                ],
                'l3Segments': [
                    _segment(
                        '1-1-seg1', '1-1', segs[sc_bounds[0]]['text'], function='钩子', event='瑞雅发现并排的两条亮线',
                        emotionCurve='平静→惊喜', budgetSec=16, segmentIds=[s['id'] for s in segs[:sc_bounds[1]]],
                    ),
                    _segment(
                        '1-2-seg1', '1-2', segs[sc_bounds[1]]['text'], function='反转',
                        event='方辰将两边拍摄的星轨重叠', emotionCurve='疑惑→惊讶', budgetSec=18,
                        segmentIds=[s['id'] for s in segs[sc_bounds[1]:sc_bounds[2]]],
                    ),
                    _segment(
                        '2-1-seg1', '2-1', segs[sc_bounds[2]]['text'], function='升级',
                        event='方辰指出两条亮线之间的星星', emotionCurve='疑问→确认', budgetSec=12,
                        segmentIds=[s['id'] for s in segs[sc_bounds[2]:]],
                    ),
                ],
            }
            raw_p1 = json.dumps(p1_obj, ensure_ascii=False)
            for idx in range(0, len(raw_p1), 14):
                yield raw_p1[idx:idx + 14]
            return

        sc_id = payload_json['sceneId']
        start_num = payload_json['nextShotStartNumber']
        start_idx = int(start_num.rsplit('-', 1)[-1])
        b_segs = payload_json['batchSourceSegments']
        l3_id = payload_json['batchL3Segments'][0]['id']
        sc_key = '@scene_01' if sc_id == '1-1' else '@scene_02'

        shots_for_batch = []
        cur_idx = start_idx
        for b_s in b_segs:
            if b_s['kind'] == 'scene_heading':
                continue
            text_ln = b_s['text']
            if text_ln.startswith('【字幕】'):
                shots_for_batch.append(
                    _llm_shot(
                        f'{sc_id}-{cur_idx:02d}', l3_id, 2500, [b_s['id']], shotSizeAndAngle='全景·高机位俯拍',
                        cameraMove='缓推圆顶', subjectRefs=[], counterpartRefs=[],
                        environmentRef={'assetKey': sc_key}, propStateRefs=[],
                        firstFrame=f'{sc_key} 星空与观测设备定格', actionAndLanding=f'{sc_key} 内志愿者架好仪器落定',
                        dialogueSpec=None, soundAndEdit='海浪声硬切',
                        overlayText=text_ln.replace('【字幕】', '').strip(), overlayContinueFromPrev=False,
                    )
                )
                cur_idx += 1
            elif b_s['kind'] == 'dialogue':
                sp_raw, _, spoken_rhs = text_ln.partition('：')
                sp_key = (
                    '@char_01'
                    if '米洛' in sp_raw
                    else '@char_02'
                    if '瑞雅' in sp_raw
                    else '@char_03'
                    if '方辰' in sp_raw
                    else '@char_04'
                )
                shots_for_batch.append(
                    _llm_shot(
                        f'{sc_id}-{cur_idx:02d}', l3_id, 4500, [b_s['id']], shotSizeAndAngle='近景·视线平视',
                        cameraMove='固定', subjectRefs=[{'assetKey': sp_key}], counterpartRefs=[],
                        environmentRef={'assetKey': sc_key},
                        propStateRefs=[{'assetKey': '@prop_01'}] if '长焦相机' in spoken_rhs else [],
                        firstFrame=f'{sc_key} 内，{sp_key} 目光紧锁前方定格',
                        actionAndLanding=f'{sp_key} 说完台词后神情落定',
                        dialogueSpec=dict(
                            speakerRef=sp_key, emotionTone='克制强烈', deliveryMode='on_screen',
                            isContinuation=False, line=spoken_rhs.strip(),
                        ),
                        soundAndEdit='对白尾音切', overlayText=None, overlayContinueFromPrev=False,
                    )
                )
                cur_idx += 1
            elif b_s['kind'] == 'action':
                shots_for_batch.append(
                    _llm_shot(
                        f'{sc_id}-{cur_idx:02d}', l3_id, 3000, [b_s['id']], shotSizeAndAngle='中景·侧面跟拍',
                        cameraMove='从门口跟移至桌前', subjectRefs=[{'assetKey': '@char_01'}], counterpartRefs=[],
                        environmentRef={'assetKey': sc_key},
                        propStateRefs=[{'assetKey': '@prop_02'}] if '坐标网' in text_ln else [],
                        firstFrame=f'{sc_key} 内，@char_01 动作起始瞬间定格',
                        actionAndLanding='@char_01 完成动作后姿态落定', dialogueSpec=None, soundAndEdit='动作音效切',
                        overlayText=None, overlayContinueFromPrev=False,
                    )
                )
                cur_idx += 1

        if sc_id == '1-2' and not truncated_once_for_sc2['fired']:
            truncated_once_for_sc2['fired'] = True
            partial_two_shots = shots_for_batch[:2]
            truncated_json = (
                '{"sceneId": "1-2", "shots": ['
                + ', '.join(json.dumps(s, ensure_ascii=False) for s in partial_two_shots)
                + ', {"number": "1-2-03", "firstFrame": "@scene_02 截断半截镜头...'
            )
            for idx in range(0, len(truncated_json), 15):
                yield truncated_json[idx:idx + 15]
            yield {'type': 'truncated', 'finishReason': 'length', 'budget': req.max_tokens}
            return

        batch_resp = json.dumps({'sceneId': sc_id, 'shots': shots_for_batch}, ensure_ascii=False)
        for idx in range(0, len(batch_resp), 15):
            yield batch_resp[idx:idx + 15]

    svc_mp = CreationStoryboardService(store, configs, llm_stream=multipass_mock_stream)
    hub = ProjectEventHub()
    app_mp = FastAPI()
    app_mp.include_router(
        register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub, service=svc_mp, configs=configs)
    )

    with TestClient(app_mp) as client_mp:
        res_mp = client_mp.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(script_asset.id), 'parseMode': 'llm', 'llmModelConfigId': flash_saved['id']},
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': str(session)},
        )
        assert res_mp.status_code == 200
        mp_events = [json.loads(ln) for ln in res_mp.text.splitlines() if ln.strip()]

    assert len(call_log) == 5
    assert call_log[0]['isPass1'] is True
    assert call_log[0]['maxTokens'] == 32768
    assert truncated_once_for_sc2['fired'] is True
    assert not any(ev['type'] == 'error' for ev in mp_events)
    assert mp_events[-1]['type'] == 'complete'

    ev_types = [ev['type'] for ev in mp_events]
    assert 'l2_assets_ready' in ev_types
    assert 'l3_segments_ready' in ev_types
    assert 'l4_segment_progress' in ev_types
    deltas_with_preview = [
        ev for ev in mp_events
        if ev['type'] == 'llm_delta' and isinstance(ev.get('streamingPreview'), dict)
    ]
    assert len(deltas_with_preview) >= 2

    final_sb = Storyboard.model_validate(mp_events[-1]['response']['storyboard'])
    char_names = [a.name for a in final_sb.assets if a.kind == 'character']
    assert '测绘员/志愿者群像' not in char_names
    assert '测绘员' in char_names
    assert '志愿者群像' in char_names
    assert len(final_sb.scenes) == 3
    assert mp_events[-1]['response']['breakdownMeta']['repairAttempts'] >= 1

    _, prog_preview = svc_mp.preview_storyboard(pid, final_sb, mode='progressive_workflow', locale='zh-CN')
    prog_receipt, prog_extra = svc_mp.place_storyboard(
        pid,
        confirmed_version=UUID(prog_preview['version']),
        mode='progressive_workflow',
        storyboard=final_sb,
        session=session,
        locale='zh-CN',
    )
    assert prog_receipt.status == 'applied'
    placed_asset_kinds = {entry['kind'] for entry in prog_extra['assetPlacements']}
    placed_asset_names = {entry['name'] for entry in prog_extra['assetPlacements']}
    assert 'prop' not in placed_asset_kinds
    assert '志愿者群像' not in placed_asset_names
    assert 4 <= len(prog_extra['assetPlacements']) <= 6
    snap_prog = store.snapshot(pid)
    wf_prog = prog_extra['workflowId']
    wf_items = [it for it in snap_prog.canvasItems if f'drama:{wf_prog}' in (it.tags or ())]
    assert len(wf_items) <= 25
    top_level_ys = [it.position.y + (it.height or 160.0) for it in wf_items if it.parentId is None]
    assert max(top_level_ys) <= 950.0

    from opendirector.domain.creation.drama_clip_planner import VideoCapabilityProfile, plan_capability_clips

    fine_grained_sb = Storyboard(
        title='30镜细拆不强并验证',
        overview='验证细粒度子镜完整保留并由能力规划器打包。',
        assets=(
            _asset('char_01', 'character', '米洛', description='灰衣观测员'),
            _asset('scene_01', 'scene', '观星台', description='实景平台'),
        ),
        scenes=tuple(
            Scene(
                sceneId=f'1-{sc_i}',
                title=f'场 1-{sc_i}',
                shots=tuple(
                    _shot(
                        f'1-{sc_i}-{sh_i:02d}', 2500, f'镜头 {sh_i}', script_asset.id, 'L1',
                        shotKey=f's0{sc_i}_sh{sh_i:02d}', segmentId=f'1-{sc_i}-seg1', characterKeys=('char_01',),
                        sceneKey='scene_01', firstFrame=f'@scene_01 镜头 {sh_i}',
                        actionAndLanding=f'@char_01 动作 {sh_i}',
                        dialogue=f'第{sc_i}场第{sh_i}句台词' if sh_i % 3 == 0 else None,
                    )
                    for sh_i in range(1, 11)
                ),
            )
            for sc_i in range(1, 4)
        ),
    )
    assert sum(len(sc.shots) for sc in fine_grained_sb.scenes) == 30
    packed_30 = plan_capability_clips(
        fine_grained_sb,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'scene_01'},
    )
    assert 6 <= len(packed_30) <= 12
    assert sum(len(cp.shots) for cp in packed_30) == 30


def test_two_layer_verification_three_script_archetypes_no_silent_fabrication(tmp_path):
    from fastapi import APIRouter, FastAPI
    from opendirector.domain.creation.drama_l1_l5 import (
        L3Segment,
        run_l5_gate_checklist,
        verify_draft_artifact_readback,
        verify_place_artifact_readback,
        verify_timeline_artifact_readback,
    )
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    repo_dir = tmp_path / 'pr10b_repo'
    local = LocalProjects(repo_dir)
    store = CreationProjects(local)
    configs, model_ids = _save_mock_configs(repo_dir)
    pid, session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='PR10B Three Archetypes').status == 'applied'
    store.open(pid, session)
    flash_saved = _agent_model(configs, 'deepseek-flash', 'sk-pr10b', url='http://127.0.0.1:19997/v1')

    compact_script = (
        '# 档案室夜访\n'
        '## 第1场 夜 内 旧档案室\n'
        '出场：沈岚、周叙\n'
        '道具：铜钥匙\n'
        '△ 沈岚推开铁门，手电光扫过积灰卷宗架。\n'
        '沈岚：这把铜钥匙能打开三号柜吗？\n'
        '周叙：十年前封存的底片就在里面。\n\n'
        '## 第2场 夜 外 档案楼走廊\n'
        '出场：沈岚、周叙\n'
        '△ 走廊尽头脚步声逼近，周叙把底片袋塞进沈岚风衣口袋。\n'
        '周叙：从消防梯走，别回头！\n'
        '沈岚：天亮前我们在江边码头碰头。\n'
    )
    compact_asset = _import_project_file(store, pid, session, 'compact_detective.txt', compact_script.encode('utf-8'))

    async def compact_llm_stream(_cfg: dict, req):
        user_txt = req.messages[-1]['content']
        payload = json.loads(user_txt.split(':\n', 1)[1]) if ':\n' in user_txt else json.loads(user_txt)
        if 'segments' in payload and 'batchSourceSegments' not in payload:
            segs = payload['segments']
            sc_bounds = [i for i, s in enumerate(segs) if s['kind'] == 'scene_heading']
            sc1_segs = segs[:sc_bounds[1]] if len(sc_bounds) > 1 else segs
            sc2_segs = segs[sc_bounds[1]:] if len(sc_bounds) > 1 else []
            resp = {
                'title': '档案室夜访',
                'assets': [
                    _llm_asset('char_01', 'character', '沈岚', anchor='30岁干练女调查员，短发，深灰风衣'),
                    _llm_asset('char_02', 'character', '周叙', anchor='42岁档案管理员，金丝眼镜，驼色毛衣'),
                    _llm_asset('scene_01', 'scene', '旧档案室', anchor='铁皮卷宗柜林立的地下档案室，冷白手电光'),
                    _llm_asset('scene_02', 'scene', '档案楼走廊', anchor='昏暗水磨石长走廊，安全出口绿光'),
                    _llm_asset('prop_01', 'prop', '铜钥匙', anchor='磨旧黄铜编号钥匙'),
                ],
                'l3Segments': [
                    _segment(
                        '1-1-seg1', '1-1', '第1场 夜 内 旧档案室', function='setup',
                        event='沈岚与周叙在旧档案室用铜钥匙确认封存底片位置', emotionCurve='警觉 -> 笃定', budgetSec=24,
                        segmentIds=[s['id'] for s in sc1_segs],
                    ),
                    _segment(
                        '1-2-seg1', '1-2', '第2场 夜 外 档案楼走廊', function='cliffhanger',
                        event='脚步声逼近时周叙交出底片催沈岚撤离', emotionCurve='紧迫 -> 决断', budgetSec=24,
                        segmentIds=[s['id'] for s in sc2_segs],
                    ),
                ],
            }
            yield json.dumps(resp, ensure_ascii=False)
            return

        sc_id = payload['sceneId']
        batch_sids = [s['id'] for s in payload['batchSourceSegments']]
        if sc_id == '1-1':
            shots = [
                _llm_shot(
                    '1-1-01', '1-1-seg1', 6000, batch_sids[:max(1, len(batch_sids) - 1)],
                    shotSizeAndAngle='中景·侧面平视', cameraMove='缓推至人物近景',
                    subjectRefs=[{'assetKey': '@char_01'}], counterpartRefs=['@char_02'],
                    environmentRef={'assetKey': '@scene_01'}, propStateRefs=[{'assetKey': '@prop_01'}],
                    firstFrame='@scene_01 卷宗铁架间，@char_01 举起 @prop_01 定格',
                    actionAndLanding='@char_01 将 @prop_01 对准三号柜锁孔落定',
                    dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '这把铜钥匙能打开三号柜吗？'},
                    soundAndEdit='金属锁扣轻响切',
                ),
                _llm_shot(
                    '1-1-02', '1-1-seg1', 6000, [batch_sids[-1]], shotSizeAndAngle='近景·过肩反打',
                    cameraMove='固定微摇', subjectRefs=[{'assetKey': '@char_02'}], counterpartRefs=['@char_01'],
                    environmentRef={'assetKey': '@scene_01'}, propStateRefs=[{'assetKey': '@prop_01'}],
                    firstFrame='@scene_01 三号柜旁，@char_02 扶住柜门目光凝重定格',
                    actionAndLanding='@char_02 拉开抽屉露出牛皮底片袋落定',
                    dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '十年前封存的底片就在里面。'},
                    soundAndEdit='铁抽屉滑轨声切',
                ),
            ]
        else:
            shots = [
                _llm_shot(
                    '1-2-01', '1-2-seg1', 6000, batch_sids[:max(1, len(batch_sids) - 1)],
                    shotSizeAndAngle='中近景·斜侧机位', cameraMove='急促手持跟拍',
                    subjectRefs=[{'assetKey': '@char_02'}], counterpartRefs=['@char_01'],
                    environmentRef={'assetKey': '@scene_02'}, propStateRefs=[],
                    firstFrame='@scene_02 绿光安全牌下，@char_02 侧耳听走廊拐角定格',
                    actionAndLanding='@char_02 把底片袋塞进 @char_01 口袋并推她转身落定',
                    dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                    soundAndEdit='远处皮鞋脚步回声切',
                ),
                _llm_shot(
                    '1-2-02', '1-2-seg1', 6000, [batch_sids[-1]], shotSizeAndAngle='特写·微仰平视',
                    cameraMove='从脸部特写缓拉至消防门', subjectRefs=[{'assetKey': '@char_01'}],
                    counterpartRefs=['@char_02'], environmentRef={'assetKey': '@scene_02'}, propStateRefs=[],
                    firstFrame='@scene_02 消防门边，@char_01 按住风衣口袋回望定格',
                    actionAndLanding='@char_01 推开消防门闪身入暗影落定',
                    dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '天亮前我们在江边码头碰头。'},
                    soundAndEdit='铁门合拢回响收尾',
                ),
            ]
        yield json.dumps({'sceneId': sc_id, 'shots': shots}, ensure_ascii=False)

    svc_a1 = CreationStoryboardService(store, configs, llm_stream=compact_llm_stream)
    hub_a1 = ProjectEventHub()
    app_a1 = FastAPI()
    app_a1.include_router(
        register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub_a1, service=svc_a1, configs=configs)
    )
    with TestClient(app_a1) as client_a1:
        res_a1 = client_a1.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={
                'assetId': str(compact_asset.id),
                'parseMode': 'llm',
                'llmModelConfigId': flash_saved['id'],
                'style': {
                    'aspectRatio': '9:16',
                    'stylePreset': 'none',
                    'stylePrompt': '',
                    'targetEpisodeDurationSec': 90,
                    'imageModelConfigId': str(model_ids['image']),
                    'videoModelConfigId': str(model_ids['video']),
                },
            },
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': str(session)},
        )
        assert res_a1.status_code == 200
        ev_a1 = [json.loads(ln) for ln in res_a1.text.splitlines() if ln.strip()]
        done_a1 = ev_a1[-1]['response']

    assert done_a1['breakdownMeta']['harnessValidated'] is True
    assert done_a1['readbackVerification']['passed'] is True
    assert done_a1['readbackVerification']['checkedCounts']['shots'] == 4
    assert done_a1['l5Checklist']['passed'] is True
    assert done_a1['l5Checklist']['qualityPassed'] is True
    assert done_a1['l5Checklist']['episodeOverBudget'] is False
    assert done_a1['l5Checklist']['targetDurationSec'] == 90
    assert done_a1['l5Checklist']['trimProposals'] == []
    assert done_a1['storyboard']['style']['stylePreset'] == 'none'
    assert '都市写实' not in done_a1['storyboard']['l1Constitution']['compiledText']

    anchor_png_a1 = _import_project_file(
        store, pid, session, 'anchor_a1.png', _png_bytes('slategray'), expected_kind='image'
    )
    sb_a1 = Storyboard.model_validate(done_a1['storyboard'])
    sb_a1 = sb_a1.model_copy(
        update={
            'assets': tuple(
                a.model_copy(update={'existingAsset': asset_ref(anchor_png_a1)})
                for a in sb_a1.assets
            )
        }
    )
    _, prev_a1 = svc_a1.preview_storyboard(pid, sb_a1, mode='progressive_workflow', locale='zh-CN')
    rec_a1, extra_a1 = svc_a1.place_storyboard(
        pid,
        confirmed_version=UUID(prev_a1['version']),
        mode='progressive_workflow',
        storyboard=sb_a1,
        session=session,
        locale='zh-CN',
    )
    assert rec_a1.status == 'applied'
    assert extra_a1['readbackVerification']['passed'] is True

    runner_a1 = CreationGeneration(store, configs, _DeterministicMediaProvider())
    store.open(pid, session)

    async def _gen_a1_frames():
        for sp in extra_a1['shotPlacements']:
            cur_snap = store.snapshot(pid)
            cur_it = next(i for i in cur_snap.canvasItems if str(i.id) == sp['imageItemId'])
            cur_sp = next(s for s in cur_snap.generationSpecs if s.id == cur_it.binding.objectRef.id)
            sub_cmd = _submit(pid, cur_sp, cur_it)
            sub_rec = await runner_a1.execute(sub_cmd, session=session)
            assert sub_rec.status == 'accepted', sub_rec
            await asyncio.gather(*(job.future for job in list(runner_a1.jobs.values())))

    asyncio.run(_gen_a1_frames())
    store.open(pid, session)
    tl_res_a1 = svc_a1.sync_drama_timeline(pid, workflow_id=extra_a1['workflowId'], storyboard=sb_a1, session=session, locale='zh-CN')
    assert tl_res_a1['readbackVerification']['passed'] is True
    assert tl_res_a1['visualClipCount'] == 4

    over_sb = _one_scene(
        '长对白豪门夜宴', '第1场 露台', scene_id='1-1',
        overview='3 场超预算测试',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=60),
        assets=(
            _asset('char_01', 'character', '陆泽', anchor='32岁西装男主'),
            _asset('char_02', 'character', '苏晚', anchor='28岁礼服女主'),
            _asset('scene_01', 'scene', '宴会露台', anchor='夜景露台'),
        ),
        l3Segments=(
            L3Segment(
                id='1-1-seg1', sceneId='1-1', sceneTitle='第1场 露台', function='conflict',
                event='陆泽与苏晚在露台对峙并陷入沉默', emotionCurve='克制 -> 决裂', budgetSec=60,
                shotIds=('1-1-01', '1-1-02', '1-1-03', '1-1-04'),
            ),
        ),
        shots=(
            _shot(
                '1-1-01', 24000, '空镜1', compact_asset.id, 'L1', sceneKey='scene_01',
                environmentRef=_ref('@scene_01'), shotSizeAndAngle='远景·俯拍', cameraMove='缓推',
                firstFrame='@scene_01 夜景栏杆定格', actionAndLanding='晚风吹动纱帘落定',
            ),
            _shot(
                '1-1-02', 26000, '对白镜', compact_asset.id, 'L2', characterKeys=('char_01',),
                sceneKey='scene_01', subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'),
                shotSizeAndAngle='近景·平视', cameraMove='固定',
                firstFrame='@scene_01 栏杆边，@char_01 握杯凝视定格', actionAndLanding='@char_01 放下酒杯落定',
                speakerKey='char_01', dialogue='这份协议我不会签。',
            ),
            _shot(
                '1-1-03', 18000, '反应镜A', compact_asset.id, 'L3', characterKeys=('char_02',),
                sceneKey='scene_01', subjectRefs=(_ref('@char_02'),), environmentRef=_ref('@scene_01'),
                shotSizeAndAngle='近景·过肩', cameraMove='缓推',
                firstFrame='@scene_01 灯影下，@char_02 垂眸定格', actionAndLanding='@char_02 攥紧手包落定',
            ),
            _shot(
                '1-1-04', 16000, '反应镜B', compact_asset.id, 'L4', characterKeys=('char_02',),
                sceneKey='scene_01', subjectRefs=(_ref('@char_02'),), environmentRef=_ref('@scene_01'),
                shotSizeAndAngle='特写·侧面', cameraMove='固定',
                firstFrame='@scene_01 侧光中，@char_02 指尖微颤定格', actionAndLanding='@char_02 转身迈步落定',
            ),
        ),
    )
    l5_over = run_l5_gate_checklist(over_sb, locale='zh-CN')
    assert l5_over.targetDurationSec == 60
    assert l5_over.actualDurationSec == 84.0
    assert l5_over.episodeOverBudget is True
    assert l5_over.overBudgetPct == 40.0
    assert l5_over.excessSec == 24.0
    assert len(l5_over.trimProposals) >= 2
    assert any(it.code == 'l1_episode_duration_over_budget' for it in l5_over.items)

    defect_calls: list[str] = []

    async def defective_llm_stream(_cfg: dict, req):
        user_txt = req.messages[-1]['content']
        payload = json.loads(user_txt.split(':\n', 1)[1]) if ':\n' in user_txt else json.loads(user_txt)
        if 'segments' in payload and 'batchSourceSegments' not in payload:
            defect_calls.append('pass1')
            segs = payload['segments']
            sc_bounds = [i for i, s in enumerate(segs) if s['kind'] == 'scene_heading']
            sc1_segs = segs[:sc_bounds[1]] if len(sc_bounds) > 1 else segs
            sc2_segs = segs[sc_bounds[1]:] if len(sc_bounds) > 1 else []
            yield json.dumps(
                {
                    'title': '档案室夜访',
                    'assets': [
                        _llm_asset('char_01', 'character', '沈岚', anchor='女调查员'),
                        _llm_asset('char_02', 'character', '周叙', anchor='档案管理员'),
                        _llm_asset('scene_01', 'scene', '旧档案室', anchor='地下档案室'),
                        _llm_asset('scene_02', 'scene', '档案楼走廊', anchor='长走廊'),
                    ],
                    'l3Segments': [
                        _segment(
                            '1-1-seg1', '1-1', '第1场 夜 内 旧档案室', function='setup', event='沈岚与周叙核对柜锁',
                            emotionCurve='警觉->确认', budgetSec=12, segmentIds=[s['id'] for s in sc1_segs],
                        ),
                        _segment(
                            '1-2-seg1', '1-2', '第2场 夜 外 档案楼走廊', function='cliffhanger', event='走廊撤离',
                            emotionCurve='紧迫->撤离', budgetSec=12, segmentIds=[s['id'] for s in sc2_segs],
                        ),
                    ],
                },
                ensure_ascii=False,
            )
            return

        if 'sceneSourceSegments' in payload:
            defect_calls.append('scene_repair')
            rep_sids = [s['id'] for s in payload['sceneSourceSegments']]

            yield json.dumps(
                {
                    'sceneId': '1-2',
                    'shots': [
                        _llm_shot(
                            '1-2-01', '1-2-seg1', 5000, rep_sids[:max(1, len(rep_sids) - 1)],
                            shotSizeAndAngle='近景·正面平视', cameraMove='固定',
                            subjectRefs=[{'assetKey': '@char_02'}], environmentRef={'assetKey': '@scene_02'},
                            firstFrame='@scene_02 走廊口，@char_02 严肃盯视前方定格',
                            actionAndLanding='@char_02 挥手催促落定',
                            dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                        ),
                        _llm_shot(
                            '1-2-02', '1-2-seg1', 5000, [rep_sids[-1]], shotSizeAndAngle='近景·正面平视',
                            cameraMove='固定', subjectRefs=[{'assetKey': '@char_02'}], environmentRef=None,
                            firstFrame='@char_02 仍站在原地定格', actionAndLanding='@char_02 点头落定',
                            dialogueSpec=None,
                        ),
                    ],
                },
                ensure_ascii=False,
            )
            return

        sc_id = payload['sceneId']
        batch_sids = [s['id'] for s in payload['batchSourceSegments']]
        defect_calls.append(f'l4_{sc_id}')
        if sc_id == '1-1':
            yield json.dumps(
                {
                    'sceneId': '1-1',
                    'shots': [
                        _llm_shot(
                            '1-1-01', '1-1-seg1', 5000, batch_sids[:max(1, len(batch_sids) - 1)],
                            shotSizeAndAngle='中景·平视', cameraMove='缓推', subjectRefs=[{'assetKey': '@char_01'}],
                            environmentRef={'assetKey': '@scene_01'},
                            firstFrame='@scene_01 架前，@char_01 举钥匙定格', actionAndLanding='@char_01 开锁落定',
                            dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '这把铜钥匙能打开三号柜吗？'},
                        ),
                        _llm_shot(
                            '1-1-02', '1-1-seg1', 5000, [batch_sids[-1]], shotSizeAndAngle='近景·反打',
                            cameraMove='固定', subjectRefs=[{'assetKey': '@char_02'}],
                            environmentRef={'assetKey': '@scene_01'},
                            firstFrame='@scene_01 柜旁，@char_02 指向抽屉定格',
                            actionAndLanding='@char_02 取出底片袋落定',
                            dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '十年前封存的底片就在里面。'},
                        ),
                    ],
                },
                ensure_ascii=False,
            )
        else:

            yield json.dumps(
                {
                    'sceneId': '1-2',
                    'shots': [
                        _llm_shot(
                            '1-2-01', '1-2-seg1', 5000, batch_sids[:max(1, len(batch_sids) - 1)],
                            shotSizeAndAngle='近景·正面平视', cameraMove='固定',
                            subjectRefs=[{'assetKey': '@char_02'}], environmentRef={'assetKey': '@scene_02'},
                            firstFrame='@scene_02 走廊口，@char_02 盯视前方定格', actionAndLanding='@char_02 催促落定',
                            dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                        ),
                        _llm_shot(
                            '1-2-02', '1-2-seg1', 5000, [batch_sids[-1]], shotSizeAndAngle='近景·正面平视',
                            cameraMove='固定', subjectRefs=[{'assetKey': '@char_02'}], firstFrame='',
                            actionAndLanding='@char_02 点头落定', dialogueSpec=None,
                        ),
                    ],
                },
                ensure_ascii=False,
            )

    svc_def = CreationStoryboardService(store, configs, llm_stream=defective_llm_stream)
    hub_def = ProjectEventHub()
    app_def = FastAPI()
    app_def.include_router(
        register_storyboard_routes(APIRouter(prefix='/api/creation'), store, hub_def, service=svc_def, configs=configs)
    )
    with TestClient(app_def) as client_def:
        res_def = client_def.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(compact_asset.id), 'parseMode': 'llm', 'llmModelConfigId': flash_saved['id']},
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': str(session)},
        )

        assert res_def.status_code == 200
        ev_def = [json.loads(ln) for ln in res_def.text.splitlines() if ln.strip()]
        done_def = ev_def[-1]['response']

    assert defect_calls == ['pass1', 'l4_1-1', 'l4_1-2', 'scene_repair']

    assert done_def['breakdownMeta']['harnessValidated'] is False
    all_returned_lines = ' '.join(
        str(sh.get('dialogue') or '')
        for sc in done_def['storyboard']['scenes']
        for sh in sc['shots']
    )
    assert '天亮前我们在江边码头碰头' not in all_returned_lines
    l5_codes_def = {it['code'] for it in done_def['l5Checklist']['items']}
    assert 'l4_missing_or_altered_dialogue' in l5_codes_def
    assert 'l4_unmotivated_static_jump_cut' in l5_codes_def
    assert 'l4_missing_scene_anchor' in l5_codes_def

    for note in done_def['breakdownMeta']['notes']:
        assert 'Script dialogue coverage failed' not in note
        assert 'is missing a non-empty firstFrame' not in note
    for item in done_def['l5Checklist']['items']:
        assert 'Script dialogue coverage failed' not in item['message']

    sb_def = Storyboard.model_validate(done_def['storyboard'])
    tampered_persisted_sb = sb_def.model_copy(update={'scenes': sb_def.scenes[:1]})
    rb_draft_mismatch = verify_draft_artifact_readback(
        sb_def,
        tampered_persisted_sb,
        store.snapshot(pid),
        expected_source_asset_ids=(compact_asset.id,),
        locale='zh-CN',
    )
    assert rb_draft_mismatch.passed is False
    assert any(d.code in {'draft_shot_sequence_mismatch', 'draft_total_duration_mismatch'} for d in rb_draft_mismatch.discrepancies)

    rb_place_mismatch = verify_place_artifact_readback(
        store.snapshot(pid),
        expected_meta=extra_a1,
        mode='progressive_workflow',
        expected_item_ids=(str(uuid4()),),
        locale='zh-CN',
    )
    assert rb_place_mismatch.passed is False
    assert any(d.code == 'place_canvas_node_missing' for d in rb_place_mismatch.discrepancies)

    rb_tl_mismatch = verify_timeline_artifact_readback(
        store.snapshot(pid),
        timeline_doc_id=uuid4(),
        timeline_item_id=uuid4(),
        expected_visual_clips=(),
        expected_overlays=(),
        expected_duration_sec=24.0,
        locale='zh-CN',
    )
    assert rb_tl_mismatch.passed is False
    assert any(d.code == 'timeline_doc_missing' for d in rb_tl_mismatch.discrepancies)


def test_trim_proposals_spoken_floor_natural_duration_and_zero_fake_warnings():
    import re

    from opendirector.domain.creation.drama_l1_l5 import (
        L3Segment,
        ShotDialogueSpec,
        build_l1_constitution,
        run_l5_gate_checklist,
    )
    from opendirector.domain.creation.storyboard import ExpectedSpokenLineSpec

    src_id = uuid4()
    assets = (
        _asset(
            'char_01', 'character', '米洛', description='观测组长', anchor='短发男观测员', baseOutfit='灰色防风衣与护目镜',
            stateOutfits={'initial': '灰色防风衣与护目镜', 'lab_goggles_off': '摘下护目镜，灰色衬衣'},
        ),
        _asset('char_02', 'character', '瑞雅', description='摄影师', anchor='卷发女摄影师', baseOutfit='蓝色夹克'),
        _asset(
            'scene_01', 'scene', '观星台', description='圆形观星平台', spatialTopology='北面栏杆，中央望远镜',
            timeStates={'day': '夏日阳光', 'night': '暗红灯光'},
        ),
        _asset('scene_02', 'scene', '校准室', description='环形校准室', spatialTopology='南面投影幕，中央投影台'),
        _asset(
            'prop_01', 'prop', '长焦相机', description='银色相机',
            stateVariants={'initial': '镜头完好', 'cracked': '镜片微裂'},
        ),
    )

    expected_lines = (
        ExpectedSpokenLineSpec(segmentId='seg_001', locator='L2', speaker='米洛', line='第一轮观测开始前请把所有设备的时钟校准，尤其要核对山顶和海边两组相机的时间。'),
        ExpectedSpokenLineSpec(segmentId='seg_002', locator='L3', speaker='瑞雅', line='收到！'),
        ExpectedSpokenLineSpec(segmentId='seg_063', locator='L24', speaker='米洛', line='刚才收到北塔发来的照片，虽然有一块镜片已经开裂，但两条轨迹仍然可以看得很清楚。'),
        ExpectedSpokenLineSpec(segmentId='seg_066', locator='L26', speaker='瑞雅', line='收到！'),
    )

    l3_segments = (
        L3Segment(
            id='1-1-seg1', sceneId='1-1', sceneTitle='场1 观星台', function='conflict',
            event='米洛要求校准时间，瑞雅回应', emotionCurve='担忧->确认', budgetSec=16.0, shotIds=('1-1-01', '1-1-02'),
        ),
        L3Segment(
            id='2-1-seg1', sceneId='2-1', sceneTitle='场2 校准室', function='reversal',
            event='米洛报告结果，瑞雅再次回应', emotionCurve='疑惑->宽心', budgetSec=18.0, shotIds=('2-1-01', '2-1-02'),
        ),
    )

    over_budget_plan = Storyboard(
        title='跨场去噪与精简核验',
        overview='测试多状态无假告警与精简留白',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=15),
        l1Constitution=build_l1_constitution(aspect_ratio='9:16', target_episode_duration_sec=15, locale='zh-CN'),
        assets=assets,
        l3Segments=l3_segments,
        expectedSpokenLines=expected_lines,
        scenes=(
            Scene(
                sceneId='1-1',
                title='场1 观星台',
                shots=(
                    _shot(
                        '1-1-01', 16000, '米洛提醒校时', src_id, 'L2', shotKey='s1_01', segmentId='1-1-seg1',
                        characterKeys=('char_01',), sceneKey='scene_01', propKeys=('prop_01',),
                        subjectRefs=(_ref('@char_01', stateKey='initial'),),
                        environmentRef=_ref('@scene_01', stateKey='day'),
                        propStateRefs=(_ref('@prop_01', stateKey='initial'),), shotSizeAndAngle='中近景·平视',
                        cameraMove='缓推', firstFrame='@scene_01 中央，@char_01 立于 @prop_01 旁定格',
                        actionAndLanding='@char_01 指向设备落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_01', speakerLabel='米洛', deliveryMode='on_screen',
                            line='第一轮观测开始前请把所有设备的时钟校准，尤其要核对山顶和海边两组相机的时间。',
                        ),
                    ),
                    _shot(
                        '1-1-02', 8000, '瑞雅回应', src_id, 'L3', shotKey='s1_02', segmentId='1-1-seg1',
                        characterKeys=('char_02',), sceneKey='scene_01', subjectRefs=(_ref('@char_02'),),
                        environmentRef=_ref('@scene_01', stateKey='day'), shotSizeAndAngle='近景·仰拍',
                        cameraMove='急推', firstFrame='@scene_01 栏杆边，@char_02 举起手定格',
                        actionAndLanding='@char_02 点头落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_02', speakerLabel='瑞雅', deliveryMode='on_screen', line='收到！',
                        ),
                    ),
                ),
            ),
            Scene(
                sceneId='2-1',
                title='场2 校准室',
                shots=(
                    _shot(
                        '2-1-01', 18000, '米洛报告观测结果', src_id, 'L24', shotKey='s2_01', segmentId='2-1-seg1',
                        characterKeys=('char_01',), sceneKey='scene_02',
                        subjectRefs=(_ref('@char_01', stateKey='lab_goggles_off'),),
                        environmentRef=_ref('@scene_02'), shotSizeAndAngle='中景·侧面', cameraMove='固定',
                        firstFrame='@scene_02 投影幕前，@char_01 举起照片定格', actionAndLanding='@char_01 放下照片落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_01', speakerLabel='米洛', deliveryMode='on_screen',
                            line='刚才收到北塔发来的照片，虽然有一块镜片已经开裂，但两条轨迹仍然可以看得很清楚。',
                        ),
                    ),
                    _shot(
                        '2-1-02', 8500, '瑞雅再次回应', src_id, 'L26', shotKey='s2_02', segmentId='2-1-seg1',
                        characterKeys=('char_02',), sceneKey='scene_02', propKeys=('prop_01',),
                        subjectRefs=(_ref('@char_02'),), environmentRef=_ref('@scene_02'),
                        propStateRefs=(_ref('@prop_01', stateKey='cracked'),), shotSizeAndAngle='特写·正面',
                        cameraMove='缓推', firstFrame='@scene_02 门口，@char_02 检查 @prop_01 定格',
                        actionAndLanding='@char_02 迈步上前落定',
                        speech=ShotDialogueSpec(
                            speakerRef='@char_02', speakerLabel='瑞雅', deliveryMode='on_screen', line='收到！',
                        ),
                    ),
                ),
            ),
        ),
    )

    l5 = run_l5_gate_checklist(over_budget_plan, locale='zh-CN')
    issue_codes = {it.code for it in l5.items}

    assert 'l2_state_transition_audit' not in issue_codes
    assert 'l4_fast_cut_model_trim_notice' not in issue_codes
    assert 'l4_dialogue_order_inverted' not in issue_codes

    for it in l5.items:
        assert not re.search(r'\bseg_\d+\b', it.message), it.message
        assert '1-1-seg1' not in it.message and '2-1-seg1' not in it.message
        assert '@char_' not in it.message and '@scene_' not in it.message and '@prop_' not in it.message
        assert 'lab_goggles_off' not in it.message and 'initial' not in it.message
        assert 'firstFrame' not in it.message and 'actionAndLanding' not in it.message

    assert l5.episodeOverBudget is True
    assert l5.spokenDialogueFloorSec > 15.0
    assert l5.totalTightenableSec >= 15.0
    over_issue = next(it for it in l5.items if it.code == 'l1_episode_duration_over_budget')
    assert '原句台词与基本动作底线共需约' in over_issue.message

    tighten_by_shot = {
        p.shotNumbers[0]: p.targetDurationMs
        for p in l5.trimProposals
        if p.action == 'tighten' and len(p.shotNumbers) == 1 and p.targetDurationMs is not None
    }
    assert len(tighten_by_shot) == 4
    tightened_scenes = tuple(
        sc.model_copy(
            update={
                'shots': tuple(
                    sh.model_copy(update={'durationMs': tighten_by_shot.get(sh.number, sh.durationMs)})
                    for sh in sc.shots
                )
            }
        )
        for sc in over_budget_plan.scenes
    )
    tightened_plan = over_budget_plan.model_copy(update={'scenes': tightened_scenes})
    l5_after_tighten = run_l5_gate_checklist(tightened_plan, locale='zh-CN')
    assert l5_after_tighten.actualDurationSec < l5.actualDurationSec
    assert l5_after_tighten.speechOverflowShotIds == ()
    assert l5_after_tighten.totalTightenableSec == 0.0

    capped_natural_scenes = tuple(
        sc.model_copy(update={'shots': tuple(sh.model_copy(update={'durationMs': min(15000, sh.durationMs)}) for sh in sc.shots)})
        for sc in tightened_plan.scenes
    )
    natural_l1 = build_l1_constitution(aspect_ratio='9:16', target_episode_duration_sec=0, locale='zh-CN')
    assert '自然时长' in natural_l1.compiledText
    natural_plan = tightened_plan.model_copy(
        update={
            'scenes': capped_natural_scenes,
            'style': DramaStyleSpec(aspectRatio='9:16', stylePreset='none', stylePrompt='', targetEpisodeDurationSec=0),
            'l1Constitution': natural_l1,
        }
    )
    l5_natural = run_l5_gate_checklist(natural_plan, locale='zh-CN')
    assert l5_natural.targetDurationSec == 0
    assert l5_natural.episodeOverBudget is False
    assert l5_natural.trimProposals == ()
    assert l5_natural.warningCount == 0
    assert l5_natural.qualityPassed is True


def test_storyboard_place_and_expand_adapts_openrouter_muse_video_2_without_frame_slots(tmp_path):
    from opendirector.application.creation.creation_canvas import current_generation_inputs
    from opendirector.domain.creation.generation import execution_spec, validate_generation
    from opendirector.domain.creation.models import ModelConfigPublic
    from opendirector.domain.input_rules import input_rules

    store, pid, owner_session = make_project_case(tmp_path)
    configs, frame_slot_ids = _save_mock_configs(tmp_path / 'repo')
    muse_saved = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-test-redacted')
    muse_vid_id = UUID(str(muse_saved['id']))
    service = CreationStoryboardService(store, configs)

    src_doc = _import_project_file(
        store, pid, owner_session, 'muse_short.md', '## 第一场 霓虹天台\n出场：林夏\n林夏：起风了。\n'.encode('utf-8'),
    )
    base_plan = _one_scene(
        '霓虹天台', '第一场 霓虹天台', scene_id='1-1',
        overview='林夏在天台迎风转身',
        assets=(
            _asset('char_01', 'character', '林夏', description='短发风衣女主'),
            _asset('scene_01', 'scene', '霓虹天台', description='雨夜城市天台'),
        ),
        shots=(
            _shot(
                '1-1-01', 2500, '林夏在天台转身望向镜头', src_doc.id, 'L1-L3', shotKey='s1_01',
                characterKeys=('char_01',), sceneKey='scene_01', speakerKey='char_01',
                visualPrompt='雨夜霓虹天台，林夏定格回眸', motionPrompt='林夏迎风转身，风衣微扬', dialogue='起风了。',
            ),
        ),
    )

    runner = CreationGeneration(store, configs, provider=_DeterministicMediaProvider())

    async def _gen_item(item_id: UUID) -> None:
        snap_now = store.snapshot(pid)
        c_item = next(i for i in snap_now.canvasItems if i.id == item_id)
        c_spec = next(s for s in snap_now.generationSpecs if s.id == c_item.binding.objectRef.id)
        sub_cmd = _submit(pid, c_spec, c_item)
        sub_rec = await runner.execute(sub_cmd, session=owner_session)
        assert sub_rec.status == 'accepted', sub_rec
        await asyncio.gather(*(job.future for job in list(runner.jobs.values())))

    def _materialize_shot_images(wf_id: str) -> None:
        snap_now = store.snapshot(pid)
        for role_tag in ('drama-role:character-anchor', 'drama-role:scene', 'drama-role:shot-image'):
            for c_item in snap_now.canvasItems:
                if f'drama:{wf_id}' in c_item.tags and role_tag in c_item.tags and c_item.binding.role == 'generation':
                    asyncio.run(_gen_item(c_item.id))
        store.open(pid, owner_session)

    def _assert_video_node_valid(
        wf_id: str,
        expected_model_id: UUID,
        expected_mode: str,
        expected_role: str,
        *,
        expected_ref_count: int = 1,
    ) -> None:
        snap_now = store.snapshot(pid)
        cfg = configs.resolve(str(expected_model_id), 'video')
        public_model = ModelConfigPublic.from_service(cfg, input_rules(cfg))
        vid_items = [
            it
            for it in snap_now.canvasItems
            if f'drama:{wf_id}' in it.tags and 'drama-role:shot-video' in it.tags
        ]
        assert len(vid_items) == 1
        vid_spec = next(sp for sp in snap_now.generationSpecs if sp.id == vid_items[0].binding.objectRef.id)
        assert vid_spec.modelConfigId == expected_model_id
        assert vid_spec.parameters.videoMode == expected_mode
        active_refs = [r for r in snap_now.references if r.active and r.targetSpecId == vid_spec.id]
        assert len(active_refs) == expected_ref_count
        assert all(r.role == expected_role for r in active_refs)
        eff_spec, resolved = current_generation_inputs(snap_now, vid_spec, public_model.inputRules)
        eff_spec = execution_spec(eff_spec, resolved, public_model.inputRules)
        validate_generation(eff_spec, public_model, resolved, submitting=True)
        assert len(resolved) == expected_ref_count
        assert all(r.role == expected_role and r.transmission == 'content' for r in resolved)

    muse_wb_plan = base_plan.model_copy(
        update={
            'style': DramaStyleSpec(
                aspectRatio='9:16', stylePreset='none', imageModelConfigId=frame_slot_ids['image'],
                videoModelConfigId=muse_vid_id,
            )
        }
    )
    _, prev_wb = service.preview_storyboard(pid, muse_wb_plan, mode='workbench_workflow')
    rec_wb, extra_wb = service.place_storyboard(
        pid, confirmed_version=UUID(prev_wb['version']), mode='workbench_workflow', storyboard=muse_wb_plan,
        session=owner_session,
    )
    assert rec_wb.status == 'applied'
    _materialize_shot_images(extra_wb['workflowId'])
    _assert_video_node_valid(extra_wb['workflowId'], muse_vid_id, 'reference', 'reference')
    wb_vid_spec = next(
        sp
        for it in store.snapshot(pid).canvasItems
        if f"drama:{extra_wb['workflowId']}" in it.tags and 'drama-role:shot-video' in it.tags
        for sp in store.snapshot(pid).generationSpecs
        if sp.id == it.binding.objectRef.id
    )
    assert wb_vid_spec.parameters.durationSeconds >= 4.0

    muse_prog_plan = muse_wb_plan.model_copy(
        update={'style': muse_wb_plan.style.model_copy(update={'progressivePlacement': True})}
    )
    _, prev_prog = service.preview_storyboard(pid, muse_prog_plan, mode='progressive_workflow')
    rec_prog, extra_prog = service.place_storyboard(
        pid, confirmed_version=UUID(prev_prog['version']), mode='progressive_workflow',
        storyboard=muse_prog_plan, session=owner_session,
    )
    assert rec_prog.status == 'applied'
    _materialize_shot_images(extra_prog['workflowId'])
    expanded = service.expand_workflow_shots(
        pid,
        workflow_id=extra_prog['workflowId'],
        storyboard=muse_prog_plan,
        session=owner_session,
    )
    assert expanded['status'] == 'noop'
    assert expanded['createdVideoCount'] == 0
    assert len(expanded['targetItemIds']) == 1
    _assert_video_node_valid(extra_prog['workflowId'], muse_vid_id, 'reference', 'reference', expected_ref_count=2)

    frame_plan = base_plan.model_copy(
        update={
            'style': DramaStyleSpec(
                aspectRatio='9:16', stylePreset='none', imageModelConfigId=frame_slot_ids['image'],
                videoModelConfigId=frame_slot_ids['video'],
            )
        }
    )
    _, prev_frame = service.preview_storyboard(pid, frame_plan, mode='workbench_workflow')
    rec_frame, extra_frame = service.place_storyboard(
        pid, confirmed_version=UUID(prev_frame['version']), mode='workbench_workflow', storyboard=frame_plan,
        session=owner_session,
    )
    assert rec_frame.status == 'applied'
    _materialize_shot_images(extra_frame['workflowId'])
    _assert_video_node_valid(extra_frame['workflowId'], frame_slot_ids['video'], 'first_frame', 'first_frame')

    snap_before_switch = store.snapshot(pid)
    frame_vid_item = next(
        it
        for it in snap_before_switch.canvasItems
        if f"drama:{extra_frame['workflowId']}" in it.tags and 'drama-role:shot-video' in it.tags
    )
    frame_vid_spec = next(sp for sp in snap_before_switch.generationSpecs if sp.id == frame_vid_item.binding.objectRef.id)
    sw_rec = send(
        store, pid, 'generationSpec.update', session=owner_session,
        versions=[ver('generation_spec', frame_vid_spec)],
        spec=frame_vid_spec.model_copy(update={'modelConfigId': muse_vid_id}).model_dump(mode='json'),
    )
    assert sw_rec.status == 'applied'
    norm_res = service.expand_workflow_shots(
        pid,
        workflow_id=extra_frame['workflowId'],
        session=owner_session,
    )
    assert norm_res['status'] == 'applied'
    _assert_video_node_valid(extra_frame['workflowId'], muse_vid_id, 'reference', 'reference')


@pytest.mark.parametrize('mode', ['workbench_workflow', 'progressive_workflow'])
def test_replacement_preserves_edited_draft_and_external_references(tmp_path, mode):
    from opendirector.domain.creation.storyboard import confirmed_storyboard
    from test_creation_canvas_service import image_material

    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    draft = service.draft_from_script(pid, text='场 1-1 花圃\n△ 花瓣微微颤动。', parse_mode='rule', session=session)
    plan = Storyboard.model_validate(draft['storyboard'])
    _, preview = service.preview_storyboard(pid, plan, mode=mode)
    receipt, _ = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode=mode, storyboard=plan, session=session,
    )
    assert receipt.status == 'applied'
    target = next(i for i in store.snapshot(pid).canvasItems if 'drama-role:shot-image' in i.tags)
    spec = next(s for s in store.snapshot(pid).generationSpecs if s.id == target.binding.objectRef.id)
    assert send(
        store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
        spec=spec.model_copy(update={'prompt': 'Keep the background in soft focus.'}),
    ).status == 'applied'
    source, _ = image_material((store, pid, session), 'Palette')
    edited = next(s for s in store.snapshot(pid).generationSpecs if s.id == spec.id)
    ref_id = uuid4()
    added = send(
        store, pid, 'reference.add', session=session, versions=[ver('generation_spec', edited), ver('canvas_item', target)],
        reference=dict(
            id=ref_id, projectId=pid, binding='follow_current', source=dict(id=source.id),
            targetSpecId=spec.id, order=sum(r.targetSpecId == spec.id for r in store.snapshot(pid).references),
        ),
    )
    assert added.status == 'applied', added.issues
    before = store.snapshot(pid)
    assert not before.jobs and not before.results and any(r.id == ref_id and r.active for r in before.references)
    batch, preview = service.preview_storyboard(pid, plan, mode=mode)
    receipt, _ = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode=mode, storyboard=plan, session=session,
    )
    assert receipt.status == 'applied'
    saved = CreationProjects(store.local).snapshot(pid)
    assert all(i in saved.canvasItems for i in before.canvasItems)
    assert all(r in saved.references for r in before.references)
    assert all(s in saved.generationSpecs for s in before.generationSpecs)
    assert all(d in saved.editorDocuments for d in before.editorDocuments)
    groups = [i for i in saved.canvasItems if i.kind == 'group']
    assert len(groups) == 2 and groups[1].position.x > groups[0].position.x + groups[0].width
    for operation in (
        dict(type='canvas.hide', payload=dict(itemId=target.id)),
        dict(type='reference.remove', payload=dict(referenceId=ref_id)),
    ):
        raw = batch.model_dump()
        raw['payload']['operations'] = [operation, *raw['payload']['operations']]
        modified = type(batch).model_validate(raw)
        with pytest.raises(ProjectError) as exc:
            confirmed_storyboard(modified.model_dump_json(), uuid5(pid, digest(modified)))
        assert exc.value.code == 'storyboard_draft'


def test_placement_preserves_previous_workflows_and_auto_binds_default_models_for_pipeline(tmp_path):
    from fastapi import APIRouter, FastAPI
    from opendirector.application.creation.creation_pipeline import PipelineExecutor
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    store, pid, owner_session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)

    fallback_img = _local_model(configs, 'image', 'MiniMax-H3-Image', 'http://127.0.0.1:12345/v1', protocol=None)
    muse_img = _router_model(configs, 'image', 'meta/muse-image-2', 'sk-or-fixture-redacted')
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-fixture-redacted')
    muse_img_id = UUID(str(muse_img['id']))
    muse_vid_id = UUID(str(muse_vid['id']))
    assert UUID(str(fallback_img['id'])) != muse_img_id

    class _FakeAvailability:
        def list(self):
            return {
                'models': [
                    {'configId': str(muse_img_id), 'status': 'available'},
                    {'configId': str(muse_vid_id), 'status': 'available'},
                ]
            }

    service = CreationStoryboardService(store, configs, availability=_FakeAvailability())
    provider = _DeterministicMediaProvider()
    runner = CreationGeneration(store, configs, provider=provider)

    user_note_id = uuid4()
    assert (
        send(
            store,
            pid,
            'canvas.show',
            session=owner_session,
            item={
                'id': str(user_note_id),
                'projectId': str(pid),
                'kind': 'text',
                'title': '用户原始创意备忘',
                'binding': {'role': 'empty', 'manualText': '保留不动'},
            },
        ).status
        == 'applied'
    )

    src_doc = _import_project_file(
        store, pid, owner_session, 'ep1.md', '## 第一场 校准室\n出场：瑞雅\n瑞雅：相机调好了！\n'.encode('utf-8'),
    )

    def _plan(title: str, img_id: UUID | None = None, vid_id: UUID | None = None) -> Storyboard:
        return _one_scene(
            title, '第一场 校准室', scene_id='1-1',
            overview='测试批次',
            style=DramaStyleSpec(
                aspectRatio='9:16', stylePreset='none', imageModelConfigId=img_id, videoModelConfigId=vid_id,
            ),
            assets=(
                _asset('char_01', 'character', '瑞雅', description='蓝衣摄影师'),
                _asset('scene_01', 'scene', '校准室', description='带投影台的校准室'),
            ),
            shots=(
                _shot(
                    '1-1-01', 4000, '瑞雅举起相机', src_doc.id, 'L1-L3', shotKey='s1_01',
                    characterKeys=('char_01',), sceneKey='scene_01', speakerKey='char_01',
                    visualPrompt='带投影台的校准室，瑞雅举起相机', dialogue='相机调好了！',
                ),
            ),
        )

    plan_with_output = _plan('已有产出批次', img_id=UUID(str(fallback_img['id'])))
    _, prev_1 = service.preview_storyboard(pid, plan_with_output, mode='progressive_workflow')
    rec_1, extra_1 = service.place_storyboard(
        pid, confirmed_version=UUID(prev_1['version']), mode='progressive_workflow', storyboard=plan_with_output,
        session=owner_session,
    )
    assert rec_1.status == 'applied'
    wf_1 = extra_1['workflowId']
    wf1_anchor = next(
        it
        for it in store.snapshot(pid).canvasItems
        if f'drama:{wf_1}' in it.tags and 'drama-role:character-anchor' in it.tags
    )
    wf1_spec = next(sp for sp in store.snapshot(pid).generationSpecs if sp.id == wf1_anchor.binding.objectRef.id)

    async def _run_one():
        cmd = _submit(pid, wf1_spec, wf1_anchor)
        r = await runner.execute(cmd, session=owner_session)
        assert r.status == 'accepted'
        await asyncio.gather(*(j.future for j in list(runner.jobs.values())))

    asyncio.run(_run_one())
    store.open(pid, owner_session)

    svc_no_cfg = CreationStoryboardService(store, configs=ModelConfigs(tmp_path / 'empty_repo'))
    plan_empty = _plan('零产出旧草稿', img_id=None, vid_id=None)
    _, prev_2 = svc_no_cfg.preview_storyboard(pid, plan_empty, mode='progressive_workflow')
    rec_2, extra_2 = svc_no_cfg.place_storyboard(
        pid,
        confirmed_version=UUID(prev_2['version']),
        mode='progressive_workflow',
        storyboard=plan_empty,
        session=owner_session,
    )
    assert rec_2.status == 'applied'
    wf_2 = extra_2['workflowId']
    assert any(
        it.visible and f'drama:{wf_2}' in it.tags for it in store.snapshot(pid).canvasItems
    )

    plan_latest = _plan('最新批次', img_id=None, vid_id=uuid4())
    batch, prev_3 = service.preview_storyboard(pid, plan_latest, mode='workbench_workflow')
    assert prev_3['resolvedCapabilities']['imageModel']['modelConfigId'] == str(muse_img_id)
    assert prev_3['resolvedCapabilities']['videoModel']['modelConfigId'] == str(muse_vid_id)
    assert all(op.type in {'canvas.show', 'editor.create', 'canvas.createGeneration'} for op in batch.payload.operations)

    rec_3, extra_3 = service.place_storyboard(
        pid, confirmed_version=UUID(prev_3['version']), mode='workbench_workflow', storyboard=plan_latest,
        session=owner_session,
    )
    assert rec_3.status == 'applied', rec_3
    assert extra_3['readbackVerification']['passed'] is True
    wf_3 = extra_3['workflowId']

    snap_after = store.snapshot(pid)

    user_note_now = next(it for it in snap_after.canvasItems if it.id == user_note_id)
    assert user_note_now.visible is True

    assert all(it.visible for it in snap_after.canvasItems if f'drama:{wf_1}' in it.tags)
    wf2_items = [it for it in snap_after.canvasItems if f'drama:{wf_2}' in it.tags]
    assert wf2_items and all(it.visible for it in wf2_items)
    wf2_spec_ids = {
        it.binding.objectRef.id
        for it in wf2_items
        if getattr(it.binding, 'role', None) == 'generation'
    }
    assert any(r.active for r in snap_after.references if r.targetSpecId in wf2_spec_ids)

    wf3_items = [it for it in snap_after.canvasItems if f'drama:{wf_3}' in it.tags]
    assert all(it.visible for it in wf3_items)
    for it in wf3_items:
        if getattr(it.binding, 'role', None) == 'generation':
            sp = next(s for s in snap_after.generationSpecs if s.id == it.binding.objectRef.id)
            if sp.kind == 'image':
                assert sp.modelConfigId == muse_img_id
                assert sp.parameters.size == 'auto'
            elif sp.kind == 'video':
                assert sp.modelConfigId == muse_vid_id
                assert sp.parameters.videoMode == 'reference'

    plan_null_placed = _plan('先落图后配模型批次', img_id=None, vid_id=None)
    wf3_anchor = next(it for it in wf3_items if 'drama-role:character-anchor' in it.tags)
    wf3_anchor_spec = next(s for s in snap_after.generationSpecs if s.id == wf3_anchor.binding.objectRef.id)

    async def _run_wf3_anchor():
        cmd = _submit(pid, wf3_anchor_spec, wf3_anchor)
        r = await runner.execute(cmd, session=owner_session)
        assert r.status == 'accepted'
        await asyncio.gather(*(j.future for j in list(runner.jobs.values())))

    asyncio.run(_run_wf3_anchor())
    store.open(pid, owner_session)

    _, prev_4 = svc_no_cfg.preview_storyboard(pid, plan_null_placed, mode='progressive_workflow')
    rec_4, extra_4 = svc_no_cfg.place_storyboard(
        pid,
        confirmed_version=UUID(prev_4['version']),
        mode='progressive_workflow',
        storyboard=plan_null_placed,
        session=owner_session,
    )
    assert rec_4.status == 'applied'
    wf_4 = extra_4['workflowId']
    snap_4_before = store.snapshot(pid)
    wf4_img_items = [
        it
        for it in snap_4_before.canvasItems
        if it.visible and f'drama:{wf_4}' in it.tags and getattr(it.binding, 'role', None) == 'generation'
    ]
    assert len(wf4_img_items) == 3
    for it in wf4_img_items:
        sp = next(s for s in snap_4_before.generationSpecs if s.id == it.binding.objectRef.id)
        assert sp.modelConfigId is None

    app = FastAPI()
    api_router = APIRouter(prefix='/api/creation')
    register_storyboard_routes(api_router, store, ProjectEventHub(), service=service)
    app.include_router(api_router)
    client = TestClient(app)

    bind_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/bind-models',
        headers={'X-OpenDirector-Session': owner_session},
        json={'workflowId': wf_4},
    )
    assert bind_resp.status_code == 200, bind_resp.text
    bind_body = bind_resp.json()
    assert bind_body['status'] == 'applied'
    assert bind_body['updatedSpecCount'] == 3
    assert bind_body['missingModelKinds'] == []

    anchor_ids = [
        it.id
        for it in store.snapshot(pid).canvasItems
        if it.visible
        and f'drama:{wf_4}' in it.tags
        and ('drama-role:character-anchor' in it.tags or 'drama-role:scene' in it.tags)
    ]
    assert len(anchor_ids) == 2

    async def _run_stage1_pipeline():
        stage1_runner = CreationGeneration(store, configs, provider=provider)
        stage1_pipe = PipelineExecutor(store, stage1_runner, configs)
        stage1_runner.pipelines = stage1_pipe
        await stage1_runner.start()
        await stage1_pipe.start()
        try:
            start_cmd = _start_pipeline(pid, [str(aid) for aid in anchor_ids])
            await stage1_runner.execute(start_cmd, session=owner_session)
            ex_state = None
            for _ in range(120):
                ex_state = await stage1_pipe.status(pid, start_cmd.commandId)
                if ex_state['status'] in {'succeeded', 'failed', 'canceled'}:
                    break
                await asyncio.sleep(0.03)
            assert ex_state is not None and ex_state['status'] == 'succeeded', [
                (st.get('status'), st.get('issue')) for st in (ex_state or {}).get('steps', ())
            ]
        finally:
            await stage1_pipe.close()
            await stage1_runner.close()

    asyncio.run(_run_stage1_pipeline())
    snap_4_done = store.snapshot(pid)
    for aid in anchor_ids:
        a_item = next(it for it in snap_4_done.canvasItems if it.id == aid)
        assert current_asset(snap_4_done, a_item) is not None


def test_direct_to_film_auto_timing_full_wave_pipeline_pause_resume_and_local_ffmpeg_render_cut(tmp_path, monkeypatch):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient
    from opendirector.application.creation.creation_canvas import visible_item_ids
    from opendirector.application.creation.creation_pipeline import PipelineExecutor
    from opendirector.domain.creation.drama_l1_l5 import ShotDialogueSpec
    from opendirector.domain.creation.storyboard import auto_optimize_storyboard_timing
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    local = LocalProjects(tmp_path / 'direct_to_film_repo')
    store = CreationProjects(local)
    pid, owner_session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Direct To Film E2E').status == 'applied'
    store.open(pid, owner_session)
    src_doc = _import_project_file(
        store, pid, owner_session, 'direct.md', '第一场 观星台\n瑞雅：台词测试。\n'.encode('utf-8'),
    )
    src_asset_id = src_doc.id

    configs = ModelConfigs(local.repository)
    muse_img = _router_model(configs, 'image', 'meta/muse-image-2', 'sk-fixture-only')
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-fixture-only')
    provider = _DeterministicMediaProvider()
    service = CreationStoryboardService(store, configs=configs)

    long_line = (
        '今天傍晚我们在岬湾装好了三台相机，从不同的角度记录了升起的第一颗明亮的星星。'
        '天亮后我们要把这些照片按拍摄时间依次排好，仔细比较每张照片里的每个亮点！'
        '也许这样就能找到那颗蓝星了。'
    )
    raw_shots = [
        _shot(
            '1-1-01', 2000, '瑞雅提问', src_asset_id, 'L1', shotKey='s01_sh001',
            firstFrame='观星台近景，瑞雅举起两张照片', actionAndLanding='向前一步抬头提问', characterKeys=('char_01',),
            sceneKey='scene_01', speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', deliveryMode='on_screen', line='这两张照片明明是在同时拍摄的，星星怎么会移动了呢？',
            ),
        ),
        _shot(
            '1-1-02', 4000, '瑞雅长独白', src_asset_id, 'L2', shotKey='s01_sh002', firstFrame='观星台特写，瑞雅目光坚定',
            actionAndLanding='转身指向远处的海平面', characterKeys=('char_01',), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', deliveryMode='on_screen', line=long_line),
            overlayText='八月 · 岬湾观星台',
        ),
        *(
            _shot(
                f'1-1-0{idx}', 8000 if idx == 3 else 3000, f'平台镜头 {idx}', src_asset_id, f'L{idx}',
                shotKey=f's01_sh00{idx}', firstFrame=f'观星台景别 {idx}', actionAndLanding=f'人物动作落点 {idx}',
                beatGroupId='pair' if idx in {3, 4} else None, clipSceneBlocking='左右两侧' if idx == 3 else None,
                clipAudioDirection='水滴声与钟声' if idx == 3 else None,
                soundAndEdit={3: '水滴声', 4: '钟声'}.get(idx), characterKeys=('char_01',), sceneKey='scene_01',
            )
            for idx in range(3, 7)
        ),
    ]
    raw_plan = _one_scene(
        '岬湾观星', '第一场 观星台', scene_id='1-1',
        overview='1 场 6 镜',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', targetEpisodeDurationSec=15),
        assets=(
            _asset('char_01', 'character', '瑞雅', description='专业摄影师', preset='three-view'),
            _asset('scene_01', 'scene', '观星台', description='海边圆形观星台', preset='none'),
        ),
        shots=tuple(raw_shots),
    )

    opt_plan, opt_summary = auto_optimize_storyboard_timing(
        raw_plan,
        max_clip_duration_ms=15000,
        adapt_target_to_natural_floor=True,
    )
    assert opt_summary['lengthenedCount'] >= 1
    assert opt_summary['splitShotCount'] == 1
    assert opt_summary['createdSubshotCount'] >= 2
    assert opt_summary['tightenedCount'] >= 1
    assert opt_summary['adaptedToNaturalDuration'] is True
    assert opt_plan.style.targetEpisodeDurationSec == 0
    opt_shots = opt_plan.scenes[0].shots
    assert len(opt_shots) == 6 + opt_summary['createdSubshotCount']
    assert opt_shots[0].durationMs >= 6500
    monologue_beats = [sh for sh in opt_shots if sh.number.startswith('1-1-02')]
    assert len(monologue_beats) >= 3
    assert all(sh.durationMs <= 6500 for sh in monologue_beats)
    assert ''.join(sh.dialogueSpec.line for sh in monologue_beats) == long_line

    _, prev = service.preview_storyboard(pid, opt_plan, mode='progressive_workflow', locale='zh-CN')
    rec, extra = service.place_storyboard(
        pid, confirmed_version=UUID(prev['version']), mode='progressive_workflow', storyboard=opt_plan,
        session=owner_session, locale='zh-CN',
    )
    assert rec.status == 'applied'
    wf_id = extra['workflowId']

    app = FastAPI()
    api_router = APIRouter(prefix='/api/creation')
    register_storyboard_routes(api_router, store, ProjectEventHub(), service=service)
    app.include_router(api_router)
    client = TestClient(app)

    exp_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/expand-shots',
        headers={'X-OpenDirector-Session': owner_session},
        json={'workflowId': wf_id, 'prepareOutputNodes': True},
    )
    assert exp_resp.status_code == 200, exp_resp.text
    exp_body = exp_resp.json()
    assert exp_body['createdVideoCount'] == 0
    snap_packed = store.snapshot(pid)
    packed_clip_items = [
        it for it in snap_packed.canvasItems if it.visible and 'drama-packed:1' in it.tags
    ]
    assert len(packed_clip_items) >= 2
    assert any('1-1-03' in t and '1-1-04' in t for it in packed_clip_items for t in it.tags if t.startswith('drama-subshot-nums:'))

    unpacked_total_created = 0
    for packed_clip_item in packed_clip_items:
        unpack_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/unpack-clip',
            headers={'X-OpenDirector-Session': owner_session},
            json={'workflowId': wf_id, 'clipItemId': str(packed_clip_item.id)},
        )
        assert unpack_resp.status_code == 200, unpack_resp.text
        unpack_body = unpack_resp.json()
        assert unpack_body['status'] == 'applied'
        assert unpack_body['readbackVerification']['passed'] is True
        unpacked_total_created += unpack_body['createdShotCount']
    assert unpacked_total_created >= 4

    exp_resp = client.post(
        f'/api/creation/projects/{pid}/storyboard/expand-shots',
        headers={'X-OpenDirector-Session': owner_session},
        json={'workflowId': wf_id, 'prepareOutputNodes': True},
    )
    assert exp_resp.status_code == 200, exp_resp.text
    exp_body = exp_resp.json()
    assert len(exp_body['targetItemIds']) == len(opt_shots)
    assert exp_body['timelineItemId']
    assert exp_body['finalCutItemId']
    all_gen_ids = exp_body['allGenerationItemIds']
    assert len(all_gen_ids) == 2 + len(opt_shots)

    snap_expanded = store.snapshot(pid)
    vis_expanded = visible_item_ids(snap_expanded)
    assert not [it for it in snap_expanded.canvasItems if it.id in vis_expanded and 'drama-role:shot-image' in it.tags]
    scene_group = next(
        it for it in snap_expanded.canvasItems if it.id in vis_expanded and 'drama-role:scene-group' in it.tags
    )
    group_children = [
        it for it in snap_expanded.canvasItems if it.id in vis_expanded and it.parentId == scene_group.id
    ]
    assert len(group_children) == len(opt_shots)

    for i, a in enumerate(group_children):
        assert a.position.y + a.height <= scene_group.height + 0.5
        for b in group_children[i + 1 :]:
            overlap_x = min(a.position.x + a.width, b.position.x + b.width) - max(a.position.x, b.position.x)
            overlap_y = min(a.position.y + a.height, b.position.y + b.height) - max(a.position.y, b.position.y)
            assert not (overlap_x > 1.0 and overlap_y > 1.0), f'Cards overlapped: {a.title} vs {b.title}'

    tl_item_pre = next(it for it in snap_expanded.canvasItems if str(it.id) == exp_body['timelineItemId'])
    fc_item_pre = next(it for it in snap_expanded.canvasItems if str(it.id) == exp_body['finalCutItemId'])
    anchor_items = [
        it
        for it in snap_expanded.canvasItems
        if it.id in vis_expanded and ('drama-role:character-anchor' in it.tags or 'drama-role:scene' in it.tags)
    ]
    assert max(a.position.x for a in anchor_items) < scene_group.position.x
    assert scene_group.position.x + scene_group.width < tl_item_pre.position.x
    assert tl_item_pre.position.x + tl_item_pre.width < fc_item_pre.position.x

    assert fc_item_pre.width >= 240 and fc_item_pre.height >= 320

    specs_map = {s.id: s for s in snap_expanded.generationSpecs}
    for vid_id_str in exp_body['targetItemIds']:
        vid_it = next(it for it in snap_expanded.canvasItems if str(it.id) == vid_id_str)
        vid_sp = specs_map[vid_it.binding.objectRef.id]
        assert vid_sp.modelConfigId == UUID(muse_vid['id'])
        assert vid_sp.parameters.videoMode == 'reference'
        assert vid_sp.parameters.aspectRatio == '9:16'
        if 'drama-shot:s01_sh003' in vid_it.tags:
            assert '水滴声' in vid_sp.prompt and '钟声' not in vid_sp.prompt and '左右两侧' not in vid_sp.prompt
        if 'drama-shot:s01_sh004' in vid_it.tags:
            assert '钟声' in vid_sp.prompt and '水滴声' not in vid_sp.prompt
    for a_it in anchor_items:
        assert specs_map[a_it.binding.objectRef.id].modelConfigId == UUID(muse_img['id'])

    async def _run_full_waves_and_verify_reuse():
        gen_runner = CreationGeneration(store, configs, provider=provider)
        pipe_exec = PipelineExecutor(store, gen_runner, configs)
        gen_runner.pipelines = pipe_exec
        await gen_runner.start()
        await pipe_exec.start()
        try:
            run1_cmd = _start_pipeline(pid, all_gen_ids)
            await gen_runner.execute(run1_cmd, session=owner_session)
            state1 = None
            for _ in range(300):
                state1 = await pipe_exec.status(pid, run1_cmd.commandId)
                if state1['status'] in {'succeeded', 'failed', 'canceled'}:
                    break
                await asyncio.sleep(0.03)
            assert state1 is not None and state1['status'] == 'succeeded', [
                (st.get('status'), st.get('issue')) for st in (state1 or {}).get('steps', ())
            ]
            calls_after_first = len(provider.calls)
            assert calls_after_first == len(all_gen_ids)

            plan_reuse = await pipe_exec.plan(
                pid,
                run1_cmd.payload.scope,
                cache_policy='reuse',
            )
            assert plan_reuse['plannedNewJobs'] == 0
            assert len(provider.calls) == calls_after_first
        finally:
            await pipe_exec.close()
            await gen_runner.close()

    asyncio.run(_run_full_waves_and_verify_reuse())

    if shutil.which('ffmpeg') and shutil.which('ffprobe'):
        operation_id = uuid4()
        render_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/render-cut',
            headers={'X-OpenDirector-Session': owner_session},
            json={'workflowId': wf_id, 'operationId': str(operation_id)},
        )
        assert render_resp.status_code == 200, render_resp.text
        render_body = render_resp.json()
        assert render_body['status'] == 'applied'
        assert render_body['readbackVerification']['passed'] is True
        assert render_body['videoClipCount'] == len(opt_shots)
        assert render_body['subtitleBurnedCount'] >= 2
        assert render_body['durationSeconds'] > 10.0

        snap_final = store.snapshot(pid)
        fc_node = next(it for it in snap_final.canvasItems if str(it.id) == render_body['finalCutItemId'])
        assert fc_node.visible is True
        assert fc_node.title == '岬湾观星 · 成片'
        assert fc_node.width >= 240 and fc_node.height >= 320
        fc_asset = current_asset(snap_final, fc_node)
        assert fc_asset is not None and fc_asset.kind == 'video'
        assert fc_asset.provenance.source == 'rendered'
        timeline = next(d for d in snap_final.editorDocuments if str(d.id) == render_body['timelineEditorId'])
        assert fc_asset.provenance.editorRevision == timeline.revision
        assert fc_item_pre.id not in visible_item_ids(snap_final)
        calls_before_recut = len(provider.calls)

        recut_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/render-cut',
            headers={'X-OpenDirector-Session': owner_session},
            json={'workflowId': wf_id, 'operationId': str(uuid4())},
        )
        assert recut_resp.status_code == 200, recut_resp.text
        recut_body = recut_resp.json()
        assert recut_body['finalCutItemId'] == render_body['finalCutItemId']
        assert recut_body['readbackVerification']['passed'] is True
        assert len(provider.calls) == calls_before_recut
        assert recut_body['finalCutAssetId'] != render_body['finalCutAssetId']

        from opendirector.application.creation import drama_timeline_projection as projection

        before_retry = store.snapshot(pid)
        reopened = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path / 'direct_to_film_repo')))
        retry = dict(workflow_id=wf_id, operation_id=operation_id, session=owner_session)
        monkeypatch.setattr(projection, 'sync_drama_timeline', lambda *a, **kw: pytest.fail('duplicate sync'))
        monkeypatch.setattr(projection, '_ffmpeg_run', lambda *a, **kw: pytest.fail('duplicate render'))
        assert reopened.render_drama_final_cut(pid, **retry) == render_body
        with pytest.raises(ProjectError) as conflict:
            reopened.render_drama_final_cut(pid, **retry, title='New cut')
        assert (conflict.value.status, conflict.value.code) == (409, 'command_conflict')
        assert store.snapshot(pid) == before_retry


def test_clean_room_prompt_compiler_zero_meta_words_and_muse_video_wins_over_self_hosted_pika(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import (
        CLEAN_ROOM_PROMPT_META_WORDS,
        L1Constitution,
        ShotDialogueSpec,
        compile_shot_prompts,
    )

    local = LocalProjects(tmp_path / 'clean_room_repo')
    store = CreationProjects(local)
    pid, owner_session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Clean Room Compiler').status == 'applied'
    store.open(pid, owner_session)
    configs = ModelConfigs(local.repository)
    from opendirector.application.providers.model_availability import ModelAvailability

    availability = ModelAvailability(configs)
    service = CreationStoryboardService(store, configs=configs, availability=availability)

    pika_vid = _local_model(configs, 'video', 'Pika-H3', 'http://192.168.50.10:8000/v1', protocol='vllm_omni')
    availability.record_execution_outcome(
        pika_vid['id'],
        status='unavailable',
        reason_code='connection_failed',
        ttl_seconds=300.0,
    )
    _router_model(configs, 'image', 'meta/muse-image-2', 'sk-or-test', proxy_mode='system')
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-test', proxy_mode='system')
    assert pika_vid['id'] != muse_vid['id']

    resolved_vid = service._resolve_default_model_config('video', None)
    assert resolved_vid is not None and resolved_vid['id'] == muse_vid['id']
    assert service._extract_model_clip_bounds_sec(resolved_vid) == (4, 30)

    src_asset = _import_project_file(store, pid, owner_session, 's.txt', '测试剧本'.encode('utf-8'))
    sb_dirty = _one_scene(
        '清净编译核验', '第一场 校准室', scene_id='1-1',
        overview='核验 0 元术语泄漏',
        l1Constitution=L1Constitution(
            aspectRatio='9:16', minClipDurationSec=4, maxClipDurationSec=30,
            narrativeArc='3s钩子 → 冲突升级 → 反转 → 留钩；保持知情差与正反打情绪递进高潮',
        ),
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none'),
        assets=(
            _asset(
                'char_01', 'character', '米洛', description='观测员', anchor='35岁观测员，短发方脸，黑色眼睛',
                baseOutfit='灰色防风衣配蓝色长裤',
            ),
            _asset(
                'scene_01', 'scene', '校准室', description='环形星图校准室',
                spatialTopology='南侧投影幕，中央圆台铺着星图，东侧有窗',
            ),
        ),
        shots=(
            _shot(
                '1-1-01', 8000, '米洛在圆台边核对坐标（3s钩子、知情差铺垫）', src_asset.id, 'L1',
                shotSizeAndAngle='中近景平视', cameraMove='推镜头',
                firstFrame='@scene_01 圆台边，@char_01 双手按着星图抬头看向投影幕，制造悬念与反差',
                actionAndLanding='@char_01 举起星图指向北极星提问，反应镜头衔接正反打，推向情绪递进高潮',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_01', emotionTone='惊讶发问', deliveryMode='on_screen',
                    line='这颗星星也出现在照片里了！',
                ),
                soundAndEdit='投影仪嗡鸣声，动作顺接', characterKeys=('char_01',), sceneKey='scene_01',
            ),
        ),
    )

    compiled = compile_shot_prompts(sb_dirty, sb_dirty.scenes[0].shots[0])
    for field_val in (compiled.imagePrompt, compiled.videoPrompt):
        for meta_word in CLEAN_ROOM_PROMPT_META_WORDS:
            assert meta_word not in field_val, f'Meta-word {meta_word!r} leaked into compiled prompt: {field_val}'
        assert 'L1 项目宪法' not in field_val
        assert '3s钩子' not in field_val

    _, prev = service.preview_storyboard(pid, sb_dirty, mode='progressive_workflow', locale='zh-CN')
    rec, _extra = service.place_storyboard(
        pid, confirmed_version=UUID(prev['version']), mode='progressive_workflow', storyboard=sb_dirty,
        session=owner_session, locale='zh-CN',
    )
    assert rec.status == 'applied'
    snap = store.snapshot(pid)
    vis = {it.id for it in snap.canvasItems if it.visible}
    for sp in snap.generationSpecs:
        for meta_word in CLEAN_ROOM_PROMPT_META_WORDS:
            assert meta_word not in sp.prompt, f'Meta-word {meta_word!r} leaked into spec.prompt: {sp.prompt}'

    vis_items = [it for it in snap.canvasItems if it.id in vis]
    assert not [it for it in vis_items if 'drama-role:shot-image' in it.tags]
    vid_items = [it for it in vis_items if 'drama-role:shot-video' in it.tags]
    assert len(vid_items) == 1
    vid_spec = next(s for s in snap.generationSpecs if s.id == vid_items[0].binding.objectRef.id)
    assert vid_spec.modelConfigId == UUID(muse_vid['id'])
    assert vid_spec.parameters.aspectRatio == '9:16'
    assert vid_spec.parameters.durationSeconds == 8.0


def test_runtime_health_feedback_bidirectional_symmetry_independent_pipelines_cluster_gap_and_at_id_hygiene(tmp_path):
    from opendirector.application.creation.creation_generation import CreationGeneration
    from opendirector.application.creation.creation_pipeline import PipelineExecutor
    from opendirector.application.providers.model_availability import ModelAvailability
    from opendirector.application.providers.model_catalog import ModelCatalog
    from opendirector.domain.creation.drama_l1_l5 import L1Constitution, ShotDialogueSpec, compile_shot_prompts
    from opendirector.domain.generation import GenerationError, GenerationFailure
    from opendirector.integrations.providers import GeneratedArtifact

    sb_at_ids = _one_scene(
        '@ID 彻底清洗核验', '校准室', scene_id='1-1',
        overview='核验 lighting 与 cameraResponse 零 @ID 泄漏',
        l1Constitution=L1Constitution(aspectRatio='9:16', minClipDurationSec=4, maxClipDurationSec=15),
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none'),
        assets=(
            _asset(
                'char_01', 'character', '米洛', description='观测员', anchor='35岁观测员，方脸短发',
                baseOutfit='灰色防风衣',
            ),
            _asset('scene_01', 'scene', '星图校准室', description='环形星图校准室', spatialTopology='北侧投影幕，东侧圆窗'),
            _asset('prop_01', 'prop', '蓝色星图', description='带刻度的星图', anchor='绘有星轨的蓝色星图'),
        ),
        shots=(
            _shot(
                '1-1-01', 5000, '米洛举起星图提问', uuid4(), 'L1',
                shotSizeAndAngle='绕过 @char_01 肩膀的中近景过肩仰拍',
                cameraMove='急摇跟拍快步走动的 @char_01 走向 @scene_01 投影幕',
                lighting='蓝色投影反射在 @char_01 脸上，侧光勾亮 @prop_01 边缘',
                firstFrame='@scene_01 中央，@char_01 双手拿起 @prop_01 抬头看向前方',
                actionAndLanding='@char_01 展开 @prop_01，平铺在台面',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_01', emotionTone='对着 @scene_01 同事好奇发问',
                    deliveryMode='on_screen', line='这两张照片的坐标怎么不同？',
                ),
                soundAndEdit='@prop_01 哗啦抖动声与 @scene_01 投影仪运转声', characterKeys=('char_01',),
                sceneKey='scene_01', propKeys=('prop_01',),
            ),
        ),
    )
    compiled = compile_shot_prompts(sb_at_ids, sb_at_ids.scenes[0].shots[0])
    for prompt_text in (compiled.imagePrompt, compiled.videoPrompt):
        assert '@char_' not in prompt_text, f'Leaked @char_ tag in prompt: {prompt_text}'
        assert '@scene_' not in prompt_text, f'Leaked @scene_ tag in prompt: {prompt_text}'
        assert '@prop_' not in prompt_text, f'Leaked @prop_ tag in prompt: {prompt_text}'
    assert '蓝色投影反射在米洛脸上，侧光勾亮蓝色星图边缘' in compiled.imagePrompt
    assert '蓝色投影反射在米洛脸上，侧光勾亮蓝色星图边缘' in compiled.videoPrompt
    assert '急摇跟拍快步走动的米洛走向星图校准室投影幕' in compiled.videoPrompt

    local = LocalProjects(tmp_path / 'agnostic_symmetry_repo')
    store = CreationProjects(local)
    pid, owner_session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Agnostic Symmetry & Dual Pipeline').status == 'applied'
    store.open(pid, owner_session)
    configs = ModelConfigs(local.repository)
    availability = ModelAvailability(configs)
    catalog = ModelCatalog(configs, availability=availability)
    service = CreationStoryboardService(store, configs=configs, availability=availability)

    cloud_img = _router_model(catalog, 'image', 'meta/muse-image-2', 'sk-or-test', proxy_mode='system')
    local_img = _local_model(catalog, 'image', 'FLUX.2-klein-4B', 'http://127.0.0.1:18099/v1')
    local_vid = _local_model(catalog, 'video', 'Pika-H3-Flex', 'http://127.0.0.1:18098/v1', protocol='vllm_omni')
    cloud_vid = _router_model(catalog, 'video', 'meta/muse-video-2', 'sk-or-test', proxy_mode='system')

    gate_event = asyncio.Event()

    class ControlledProvider:
        def __init__(self):
            self.fail_402_config_ids: set[str] = {cloud_img['id']}
            self.hold_video = True

        def validate(self, kind, config):
            return None

        async def generate_all(self, config, task, submitted, *, result_ready=None, recovery_cache=None):
            cid = str(config.get('id') or task.get('modelConfigId') or '')
            if cid in self.fail_402_config_ids:
                raise GenerationError(
                    GenerationFailure(
                        category='quota',
                        stage='submit',
                        httpStatus=402,
                        providerCode='insufficient_credits',
                        message='模型账户余额或套餐额度不足。',
                        suggestion='请核对账户余额和套餐额度。',
                    ),
                    402,
                )
            if task['kind'] == 'image':
                return [GeneratedArtifact('png', _png_bytes())]
            await submitted(f"vid_{task['id']}")
            if self.hold_video:
                await gate_event.wait()
            return [GeneratedArtifact('mp4', b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 64)]

        async def cancel(self, config, external_id, **kwargs):
            return 'confirmed'

    provider = ControlledProvider()
    generation = CreationGeneration(store, configs, provider=provider, availability=availability)
    pipelines = PipelineExecutor(store, generation, configs)
    generation.pipelines = pipelines

    src_asset = _import_project_file(store, pid, owner_session, 'script.txt', '第一场\n米洛：你好！'.encode('utf-8'))

    async def _exercise():
        await generation.start()
        await pipelines.start()
        try:
            def _make_two_shot_sb(title: str, explicit_img_id: UUID | None) -> Storyboard:
                return _one_scene(
                    title, '平台', scene_id='1-1',
                    overview='测试批次',
                    style=DramaStyleSpec(
                        aspectRatio='9:16', stylePreset='none', imageModelConfigId=explicit_img_id,
                        videoModelConfigId=UUID(local_vid['id']),
                    ),
                    assets=(
                        _asset('char_01', 'character', '米洛', description='观测员', anchor='35岁观测员，短发'),
                    ),
                    shots=(
                        _shot(
                            '1-1-01', 5000, '镜头一', src_asset.id, 'L1', firstFrame='米洛站在平台中央',
                            actionAndLanding='米洛向前迈步', characterKeys=('char_01',),
                        ),
                        _shot(
                            '1-1-02', 5000, '镜头二', src_asset.id, 'L2', firstFrame='米洛转身微笑',
                            actionAndLanding='米洛挥手致意', characterKeys=('char_01',),
                        ),
                    ),
                )

            sb_probe = _make_two_shot_sb('探针草稿', None)
            _, prev_probe = service.preview_storyboard(pid, sb_probe, mode='progressive_workflow', locale='zh-CN')
            wf_probe = prev_probe['workflowId']
            rec_probe, _ = service.place_storyboard(
                pid, confirmed_version=UUID(prev_probe['version']), mode='progressive_workflow',
                storyboard=sb_probe, session=owner_session, locale='zh-CN',
            )
            assert rec_probe.status == 'applied'
            snap_probe = store.snapshot(pid)
            probe_anchor = next(
                it for it in snap_probe.canvasItems if it.visible and f'drama:{wf_probe}' in it.tags and it.binding.role == 'generation'
            )
            p_probe_cmd = _start_pipeline(pid, [probe_anchor.id])
            rec_p0 = await generation.execute(p_probe_cmd, session=owner_session)
            p0_id = rec_p0.pipelineExecutionId
            for _ in range(100):
                st0 = await pipelines.status(pid, p0_id)
                if st0['status'] in {'failed', 'paused', 'succeeded', 'canceled'}:
                    break
                await asyncio.sleep(0.03)
            assert st0['status'] in {'failed', 'paused'}
            assert any(s['status'] == 'failed' for s in st0['steps'])

            avail_cat = {str(m['configId']): m for m in availability.list()['models']}
            assert avail_cat[cloud_img['id']]['status'] == 'unavailable'
            assert avail_cat[cloud_img['id']]['reasonCode'] == 'quota_exceeded'
            assert service._resolve_default_model_config('image')['id'] == local_img['id']

            catalog.save(
                'image',
                cloud_img['url'],
                cloud_img['modelId'],
                'sk-or-topped-up',
                cloud_img['id'],
                connection_type='api',
                protocol='openrouter',
                proxy_mode='system',
                capability_auto_check=False,
            )
            avail_after_patch = {str(m['configId']): m for m in availability.list()['models']}
            assert avail_after_patch[cloud_img['id']]['status'] == 'unknown'

            availability.record_execution_outcome(
                local_vid['id'],
                status='unavailable',
                reason_code='connection_failed',
                ttl_seconds=300.0,
            )
            availability.record_execution_outcome(
                cloud_vid['id'],
                status='available',
                reason_code='execution_verified',
                ttl_seconds=1800.0,
            )
            assert service._resolve_default_model_config('video')['id'] == cloud_vid['id']

            provider.fail_402_config_ids.clear()
            availability.record_execution_outcome(local_img['id'], status='available', reason_code='execution_verified')
            availability.record_execution_outcome(cloud_img['id'], status='available', reason_code='execution_verified')
            availability.record_execution_outcome(local_vid['id'], status='available', reason_code='execution_verified')

            sb1 = _make_two_shot_sb('第一批剧集', UUID(cloud_img['id']))
            _, prev1 = service.preview_storyboard(pid, sb1, mode='progressive_workflow', locale='zh-CN')
            wf1 = prev1['workflowId']
            rec1, _ = service.place_storyboard(
                pid, confirmed_version=UUID(prev1['version']), mode='progressive_workflow', storyboard=sb1,
                session=owner_session, locale='zh-CN',
            )
            assert rec1.status == 'applied'
            service.expand_workflow_shots(pid, workflow_id=wf1, prepare_output_nodes=True, session=owner_session, locale='zh-CN')

            snap_after_b1 = store.snapshot(pid)
            inherited_img = service._resolve_default_model_config('image', None, snapshot=snap_after_b1)
            assert inherited_img is not None and inherited_img['id'] == cloud_img['id']
            def _world_x(item, by_id):
                x = float(item.position.x)
                cur_pid = item.parentId
                while cur_pid is not None and cur_pid in by_id:
                    parent = by_id[cur_pid]
                    x += float(parent.position.x)
                    cur_pid = parent.parentId
                return x

            b1_by_id = {it.id: it for it in snap_after_b1.canvasItems}
            b1_items = [it for it in snap_after_b1.canvasItems if it.visible and f'drama:{wf1}' in it.tags]
            b1_gen_ids = [it.id for it in b1_items if it.binding.role == 'generation']
            b1_max_x = max(_world_x(it, b1_by_id) + it.width for it in b1_items)

            p1_cmd = _start_pipeline(pid, b1_gen_ids)
            rec_p1 = await generation.execute(p1_cmd, session=owner_session)
            p1_id = rec_p1.pipelineExecutionId
            for _ in range(150):
                cur_p1 = await pipelines.status(pid, p1_id)
                succeeded_steps = [s for s in cur_p1['steps'] if s['status'] == 'succeeded']
                running_steps = [s for s in cur_p1['steps'] if s['status'] == 'running']
                if len(succeeded_steps) >= 1 and len(running_steps) >= 1:
                    break
                await asyncio.sleep(0.03)
            snap_mid_p1 = store.snapshot(pid)
            adopted_specs_before = {
                s.id: s.currentResultId
                for s in snap_mid_p1.generationSpecs
                if s.currentResultId is not None
            }
            assert len(adopted_specs_before) >= 1

            sb2 = _make_two_shot_sb('第二批剧集', None)
            wf2 = ''
            rec2 = None
            for _ in range(5):
                _, prev2 = service.preview_storyboard(pid, sb2, mode='progressive_workflow', locale='zh-CN')
                wf2 = prev2['workflowId']
                rec2, _ = service.place_storyboard(
                    pid, confirmed_version=UUID(prev2['version']), mode='progressive_workflow', storyboard=sb2,
                    session=owner_session, locale='zh-CN',
                )
                if rec2.status == 'applied':
                    break
            assert rec2 is not None and rec2.status == 'applied'
            service.expand_workflow_shots(pid, workflow_id=wf2, prepare_output_nodes=True, session=owner_session, locale='zh-CN')
            snap_after_b2 = store.snapshot(pid)
            b2_by_id = {it.id: it for it in snap_after_b2.canvasItems}
            b2_items = [it for it in snap_after_b2.canvasItems if it.visible and f'drama:{wf2}' in it.tags]
            b2_min_x = min(_world_x(it, b2_by_id) for it in b2_items)

            assert b2_min_x - b1_max_x >= 1100.0, f'Expected >= 1100px gap, got {b2_min_x - b1_max_x}'

            specs_after_b2 = {s.id: s for s in snap_after_b2.generationSpecs}
            b2_img_specs = [
                specs_after_b2[it.binding.objectRef.id]
                for it in b2_items
                if it.binding.role == 'generation' and specs_after_b2[it.binding.objectRef.id].kind == 'image'
            ]
            assert b2_img_specs and all(s.modelConfigId == UUID(cloud_img['id']) for s in b2_img_specs)

            b2_gen_ids = [it.id for it in b2_items if it.binding.role == 'generation']
            p2_cmd = _start_pipeline(pid, b2_gen_ids)
            rec_p2 = await generation.execute(p2_cmd, session=owner_session)
            p2_id = rec_p2.pipelineExecutionId

            p1_after = await pipelines.status(pid, p1_id)
            assert p1_after['status'] == 'running'
            assert all(s['status'] != 'cancelled' for s in p1_after['steps'])

            snap_after_p2 = store.snapshot(pid)
            specs_after = {s.id: s for s in snap_after_p2.generationSpecs}
            for sid, res_id in adopted_specs_before.items():
                assert specs_after[sid].currentResultId == res_id

            pause_p2_cmd = parse_command(
                dict(
                    commandId=uuid4(),
                    projectId=pid,
                    type='pipeline.pause',
                    payload=dict(executionId=p2_id),
                )
            )
            await generation.execute(pause_p2_cmd, session=owner_session)
            assert (await pipelines.status(pid, p1_id))['status'] == 'running'
            gate_event.set()
        finally:
            gate_event.set()
            await pipelines.close()
            await generation.close()

    asyncio.run(_exercise())


def test_bind_workflow_models_http_route_bidirectional_availability_healing_and_saved_wfplan_update(tmp_path):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient
    from opendirector.application.providers.model_availability import ModelAvailability
    from opendirector_api.event_hub import ProjectEventHub
    from opendirector_api.storyboard import register_storyboard_routes

    local = LocalProjects(tmp_path / 'bind_models_regression_repo')
    store = CreationProjects(local)
    pid, owner_session = uuid4(), str(uuid4())
    assert send(store, pid, 'project.create', name='Bind Models Bidirectional').status == 'applied'
    store.open(pid, owner_session)
    configs = ModelConfigs(local.repository)
    availability = ModelAvailability(configs)
    service = CreationStoryboardService(store, configs=configs, availability=availability)

    app = FastAPI()
    router = APIRouter(prefix='/api/creation')
    register_storyboard_routes(router, store, EventHub := ProjectEventHub(), service=service)
    app.include_router(router)
    client = TestClient(app)

    cloud_img = _router_model(configs, 'image', 'cloud-image-a', 'sk-test', proxy_mode='system')
    local_img = _local_model(configs, 'image', 'local-image-b', 'http://127.0.0.1:18099/v1')
    cloud_vid = _router_model(configs, 'video', 'cloud-video-a', 'sk-test', proxy_mode='system')
    local_vid = _local_model(configs, 'video', 'local-video-b', 'http://127.0.0.1:18098/v1', protocol='vllm_omni')

    src_asset = _import_project_file(store, pid, owner_session, 'ep.txt', '第一场\n米洛：出发！'.encode('utf-8'))
    sb = _one_scene(
        '绑定回归测试', '平台', scene_id='1-1',
        overview='测试双向可用性修复',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='none', imageModelConfigId=UUID(cloud_img['id']),
            videoModelConfigId=UUID(cloud_vid['id']),
        ),
        assets=(
            _asset('char_01', 'character', '米洛', description='观测员', anchor='35岁观测员，短发'),
        ),
        shots=(
            _shot(
                '1-1-01', 5000, '镜头一', src_asset.id, 'L1', firstFrame='米洛站在平台中央',
                actionAndLanding='米洛向前迈步', characterKeys=('char_01',),
            ),
        ),
    )

    _, prev = service.preview_storyboard(pid, sb, mode='progressive_workflow', locale='zh-CN')
    wf_id = prev['workflowId']
    rec, _ = service.place_storyboard(
        pid, confirmed_version=UUID(prev['version']), mode='progressive_workflow', storyboard=sb,
        session=owner_session, locale='zh-CN',
    )
    assert rec.status == 'applied'
    service.expand_workflow_shots(pid, workflow_id=wf_id, prepare_output_nodes=True, session=owner_session, locale='zh-CN')

    availability.record_execution_outcome(cloud_img['id'], status='unavailable', reason_code='quota_exceeded')
    availability.record_execution_outcome(cloud_vid['id'], status='unavailable', reason_code='quota_exceeded')
    availability.record_execution_outcome(local_img['id'], status='available', reason_code='execution_verified')
    availability.record_execution_outcome(local_vid['id'], status='available', reason_code='execution_verified')

    resp_a = client.post(
        f'/api/creation/projects/{pid}/storyboard/bind-models',
        headers={'X-OpenDirector-Session': owner_session},
        json={'workflowId': wf_id},
    )
    assert resp_a.status_code == 200, resp_a.text
    body_a = resp_a.json()
    assert body_a['status'] == 'applied'
    assert body_a['updatedSpecCount'] >= 2
    snap_a = store.snapshot(pid)
    specs_a = {s.id: s for s in snap_a.generationSpecs}
    wf_items_a = [it for it in snap_a.canvasItems if it.visible and f'drama:{wf_id}' in it.tags and it.binding.role == 'generation']
    assert all(
        specs_a[it.binding.objectRef.id].modelConfigId
        == (UUID(local_img['id']) if specs_a[it.binding.objectRef.id].kind == 'image' else UUID(local_vid['id']))
        for it in wf_items_a
    )
    saved_wf_a = service._read_state_json(f'wfplan-{pid}-{wf_id}.json')
    assert saved_wf_a['storyboard']['style']['imageModelConfigId'] == local_img['id']
    assert saved_wf_a['storyboard']['style']['videoModelConfigId'] == local_vid['id']

    availability.record_execution_outcome(local_img['id'], status='unavailable', reason_code='connection_failed')
    availability.record_execution_outcome(local_vid['id'], status='unavailable', reason_code='connection_failed')
    availability.record_execution_outcome(cloud_img['id'], status='available', reason_code='execution_verified')
    availability.record_execution_outcome(cloud_vid['id'], status='available', reason_code='execution_verified')

    resp_b = client.post(
        f'/api/creation/projects/{pid}/storyboard/bind-models',
        headers={'X-OpenDirector-Session': owner_session},
        json={'workflowId': wf_id},
    )
    assert resp_b.status_code == 200, resp_b.text
    body_b = resp_b.json()
    assert body_b['status'] == 'applied'
    assert body_b['updatedSpecCount'] >= 2
    snap_b = store.snapshot(pid)
    specs_b = {s.id: s for s in snap_b.generationSpecs}
    wf_items_b = [it for it in snap_b.canvasItems if it.visible and f'drama:{wf_id}' in it.tags and it.binding.role == 'generation']
    assert all(
        specs_b[it.binding.objectRef.id].modelConfigId
        == (UUID(cloud_img['id']) if specs_b[it.binding.objectRef.id].kind == 'image' else UUID(cloud_vid['id']))
        for it in wf_items_b
    )
    saved_wf_b = service._read_state_json(f'wfplan-{pid}-{wf_id}.json')
    assert saved_wf_b['storyboard']['style']['imageModelConfigId'] == cloud_img['id']
    assert saved_wf_b['storyboard']['style']['videoModelConfigId'] == cloud_vid['id']
    _ = EventHub


def test_inverted_condition_structural_prop_and_occupation_registry_zero_blacklist():
    import re
    from opendirector.domain.creation.drama_l1_l5 import (
        ForeshadowingTag,
        ShotDialogueSpec,
        VideoCapabilityProfile,
        compile_clip_prompts,
        filter_structural_registry_props,
        lint_clean_room_prompt_leaks,
        plan_capability_clips,
        select_core_canvas_anchor_keys,
        should_admit_prop_to_registry,
    )

    doc_id = uuid4()
    raw_assets = (
        _asset(
            'char_01', 'character', '护工', description='45岁夜班男护工，深蓝工作服，左眉一道浅疤',
            anchor='45岁东亚男性，左眉浅疤，寸头', baseOutfit='深蓝工作服',
        ),
        _asset(
            'char_02', 'character', '护士', description='30岁急诊女护士，浅青洗手衣，马尾利落',
            anchor='30岁女性，高马尾，冷白肤色', baseOutfit='浅青色洗手衣',
        ),
        _asset(
            'scene_01', 'scene', '值班监控室', description='四面监视屏泛冷蓝光，中央长桌摆着值班登记簿',
            anchor='四面监视屏冷蓝光监控室', spatialTopology='左门右窗，中央长桌',
        ),
        _asset(
            'prop_cup', 'prop', '水杯', description='透明玻璃水杯，杯沿留有半枚暗红口红印', anchor='透明玻璃水杯',
            stateVariants={'initial': '满水透明玻璃杯', '1-1-03+': '水已倒空、杯沿露出暗红口红印'},
        ),
        _asset('prop_wipe', 'prop', '清洁纸巾', description='印有急诊科批号的铝箔包装清洁纸巾', anchor='银色铝箔包装清洁纸巾'),
        _asset(
            'prop_bin', 'prop', '回收箱', description='桌下灰黑色脚踏回收箱，箱沿卡着撕碎的值班签条', anchor='灰黑色脚踏回收箱',
            isPlotCritical=True,
        ),
        _asset('prop_kiosk', 'prop', '路边旧报亭', description='窗外一闪而过的铁皮旧报亭', anchor='绿色铁皮旧报亭'),
    )

    raw_scenes = (
        Scene(
            sceneId='1-1',
            title='第一场 值班监控室',
            shots=(
                _shot(
                    '1-1-01', 3000, '护工走进监控室，顺手把水杯放在桌角，手肘擦过桌上的清洁纸巾。', doc_id, 'L1',
                    shotKey='s01_sh001', characterKeys=('char_01',), sceneKey='scene_01',
                    propKeys=('prop_cup', 'prop_wipe', 'prop_kiosk'), shotSizeAndAngle='中景·正面平视',
                    cameraMove='固定', subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'),
                    propStateRefs=(_ref('@prop_cup', stateKey='initial'), _ref('@prop_wipe'), _ref('@prop_kiosk')),
                    firstFrame='@scene_01内，窗外可见@prop_kiosk，@char_01站在长桌右侧，手握@prop_cup，桌角摆着@prop_wipe。',
                    actionAndLanding='@char_01放下@prop_cup，手肘轻碰@prop_wipe滑至桌沿。',
                    foreshadowingTag=ForeshadowingTag(role='plant', pairId='dna-wipe'), tensionIntensity=3,
                    segmentArchetype='establish',
                ),
                _shot(
                    '1-1-02', 3500, '护士推门质问护工水杯里的残留物。', doc_id, 'L2', shotKey='s01_sh002',
                    characterKeys=('char_02', 'char_01'), sceneKey='scene_01', propKeys=('prop_cup', 'prop_bin'),
                    speakerKey='char_02', dialogue='这只水杯和回收箱里的签条，你打算怎么解释？',
                    shotSizeAndAngle='近景·越肩平视', cameraMove='固定', subjectRefs=(_ref('@char_02'),),
                    counterpartRefs=('@char_01',), environmentRef=_ref('@scene_01'),
                    propStateRefs=(_ref('@prop_cup'), _ref('@prop_bin')),
                    firstFrame='@char_02站在桌左紧盯@prop_cup，桌下露着@prop_bin。',
                    actionAndLanding='@char_02指尖敲向桌面，逼视@char_01。',
                    dialogueSpec=ShotDialogueSpec(
                        speakerRef='@char_02', speakerLabel='护士', emotionTone='冷静质问',
                        deliveryMode='on_screen', line='护士：“这只水杯和回收箱里的签条，你打算怎么解释？”',
                    ),
                    tensionIntensity=6, segmentArchetype='clash',
                ),
                _shot(
                    '1-1-03', 3000, '特写清洁纸巾被护工攥进掌心，水杯口红印暴露。', doc_id, 'L3', shotKey='s01_sh003',
                    characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                    propKeys=('prop_cup', 'prop_wipe'), speakerKey='char_01', shotSizeAndAngle='特写·桌面斜俯',
                    cameraMove='从杯沿移焦至攥紧的手指', subjectRefs=(_ref('@char_01'),),
                    environmentRef=_ref('@scene_01'),
                    propStateRefs=(_ref('@prop_cup', stateKey='1-1-03+'), _ref('@prop_wipe')),
                    firstFrame='@prop_cup杯沿露出暗红印记，旁边是铝箔@prop_wipe。',
                    actionAndLanding='@char_01五指收拢将@prop_wipe死死攥进掌心。',
                    speech=ShotDialogueSpec(
                        speakerRef='@char_01', speakerLabel='护工', emotionTone='低沉压抑',
                        deliveryMode='off_screen', isContinuation=True, line='你来晚了半小时。',
                    ),
                    foreshadowingTag=ForeshadowingTag(role='payoff', pairId='dna-wipe'), tensionIntensity=9,
                    segmentArchetype='climax',
                ),
            ),
        ),
    )

    assert should_admit_prop_to_registry(raw_assets[3], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[4], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[5], raw_scenes) is True
    assert should_admit_prop_to_registry(raw_assets[6], raw_scenes) is False

    kept_assets, cleaned_scenes = filter_structural_registry_props(raw_assets, raw_scenes)
    kept_names = {a.name for a in kept_assets}
    assert {'护工', '护士', '值班监控室', '水杯', '清洁纸巾', '回收箱'} == kept_names
    assert '路边旧报亭' not in kept_names

    assert '@prop_kiosk' not in (cleaned_scenes[0].shots[0].firstFrame or '')
    assert '路边旧报亭' in (cleaned_scenes[0].shots[0].firstFrame or '')

    sb = Storyboard(
        title='零点监控室',
        overview='急诊护士追查监控室水杯与纸巾线索。',
        visualMotifPolarity='冷蓝电子屏硬光 → 暗红玻璃反光',
        assets=kept_assets,
        scenes=cleaned_scenes,
    )

    core_keys = select_core_canvas_anchor_keys(sb)
    assert {'char_01', 'char_02', 'scene_01'} <= core_keys

    clips = plan_capability_clips(
        sb,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys=core_keys,
    )
    assert len(clips) == 1 and clips[0].isPackedMultiShot is True
    compiled = compile_clip_prompts(sb, clips[0], locale='zh-CN')
    assert '水杯' in compiled.videoPrompt
    assert '清洁纸巾' in compiled.videoPrompt
    assert '回收箱' in compiled.videoPrompt

    assert '护士：“护士：' not in compiled.videoPrompt
    assert not re.search(r'@(?:char|scene|prop)_', compiled.videoPrompt)
    assert lint_clean_room_prompt_leaks(compiled.videoPrompt) == ()


def test_four_stage_multi_archetype_capability_packing_3pass_audit_and_packed_timeline_sync(tmp_path):
    import re
    from opendirector.domain.creation.drama_l1_l5 import (
        ForeshadowingTag,
        L3Segment,
        ShotDialogueSpec,
        VideoCapabilityProfile,
        check_shot_pov_angle_consistency,
        compile_clip_prompts,
        lint_clean_room_prompt_leaks,
        plan_capability_clips,
        reconcile_clip_anchors,
        run_l5_gate_checklist,
    )

    store, pid, session = make_project_case(tmp_path)
    src_doc = _import_project_file(
        store, pid, session, 'multi_arch.md', '## 第一场 议事阁\n沈砚与陆昭隔案对峙。\n'.encode('utf-8'),
    )

    long_profile = VideoCapabilityProfile(
        minDurationMs=4000, maxDurationMs=15000, targetPackWindowMs=15000, maxReferenceImages=6,
        directReferenceVideo=True, aspectRatios=('9:16', '16:9'),
    )
    short_profile = VideoCapabilityProfile(
        minDurationMs=3000, maxDurationMs=5000, targetPackWindowMs=5000, maxReferenceImages=2,
        directReferenceVideo=False, aspectRatios=('9:16', '16:9'),
    )

    mystery_sb = _one_scene(
        '残印迷局', '1-1 议事阁', scene_id='1-1',
        overview='沈砚在议事阁借茶盏试探陆昭，暗格虎符浮出水面。',
        visualMotifPolarity='冷青石案硬光 → 烛火暖铜高光',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', progressivePlacement=True),
        assets=(
            _asset('char_01', 'character', '沈砚', anchor='28岁清瘦文官，乌木发簪', baseOutfit='玄青暗纹直裰'),
            _asset('char_02', 'character', '陆昭', anchor='35岁武将，颔下短须', baseOutfit='玄铁护腕绛紫劲装'),
            _asset(
                'scene_01', 'scene', '议事阁', anchor='挑高木构议事阁，青石长案居中',
                spatialTopology='北侧雕花格门，南侧高窗，长案横置中央',
            ),
            _asset('prop_01', 'prop', '残缺虎符', anchor='青铜错金半枚虎符，断口呈锯齿状', appearingScenes=('1-1',)),
        ),
        l3Segments=(
            L3Segment(
                id='1-1-seg1', sceneId='1-1', sceneTitle='议事阁', function='铺垫', segmentArchetype='establish',
                event='沈砚踏入议事阁落座并将虎符压入袖底', emotionCurve='静谧→试探', budgetSec=10,
            ),
            L3Segment(
                id='1-1-seg2', sceneId='1-1', sceneTitle='议事阁', function='反转', segmentArchetype='climax',
                event='陆昭拍案逼问时沈砚亮出残缺虎符令全场失声', emotionCurve='紧绷→爆发', budgetSec=18,
            ),
        ),
        shots=(

            _shot(
                '1-1-01', 3500, '全景议事阁，沈砚与陆昭隔案而立', src_doc.id, 'L1', shotKey='m_sh01',
                segmentId='1-1-seg1', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                shotSizeAndAngle='全景·室内平视', cameraMove='固定', cameraMovementKind='static',
                subjectRefs=(_ref('@char_01'),), counterpartRefs=('@char_02',),
                environmentRef=_ref('@scene_01'),
                firstFrame='@scene_01内，@char_01立于青石案左，@char_02立于案右。',
                actionAndLanding='@char_01缓步入席，衣袖轻拂案沿。', overlayText='子时 · 枢密议事阁',
                tensionIntensity=3, segmentArchetype='establish',
            ),
            _shot(
                '1-1-02', 3000, '中景沈砚整理袖口时自然掠过虎符一角', src_doc.id, 'L1', shotKey='m_sh02',
                segmentId='1-1-seg1', characterKeys=('char_01',), sceneKey='scene_01',
                propKeys=('prop_01',), shotSizeAndAngle='中景·侧面平视', cameraMove='固定',
                cameraMovementKind='static', subjectRefs=(_ref('@char_01'),),
                environmentRef=_ref('@scene_01'), propStateRefs=(_ref('@prop_01'),),
                firstFrame='@char_01的指尖搭在袖口，袖褶间隐约露出一角@prop_01。',
                actionAndLanding='沈砚，@char_01不动声色拢袖落座，将@prop_01收入袖底。',
                overlayText='子时 · 枢密议事阁', overlayContinueFromPrev=True,
                foreshadowingTag=ForeshadowingTag(role='plant', pairId='tiger-tally'),
                tensionIntensity=4, segmentArchetype='establish',
            ),

            _shot(
                '1-1-03', 4500, '陆昭拍案逼问，沈砚闭口倾听', src_doc.id, 'L2', shotKey='m_sh03',
                segmentId='1-1-seg2', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                speakerKey='char_02', dialogue='昨夜北门调兵的凭据，早随大火烧干净了！',
                shotSizeAndAngle='近景·陆昭肩后微俯', cameraMove='固定', cameraMovementKind='static',
                subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'),
                firstFrame='左前景虚化陆昭肩廓，@char_01端坐案左抬眼平视。',
                actionAndLanding='听到逼问，@char_01眸光微沉，指节轻叩石案。',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_02', speakerLabel='陆昭', emotionTone='冷厉逼问',
                    deliveryMode='off_screen', isContinuation=True,
                    line='陆昭：昨夜北门调兵的凭据，早随大火烧干净了！',
                ),
                tensionIntensity=7, segmentArchetype='clash',
            ),
            _shot(
                '1-1-04', 4500, '大特写残缺虎符拍上青石案', src_doc.id, 'L2', shotKey='m_sh04',
                segmentId='1-1-seg2', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_01', shotSizeAndAngle='大特写·桌面低机位',
                cameraMove='从衣袖缓推至虎符锯齿断口', cameraMovementKind='single',
                subjectRefs=(_ref('@char_01'),), counterpartRefs=('@char_02',),
                environmentRef=_ref('@scene_01'), propStateRefs=(_ref('@prop_01'),),
                firstFrame='@char_01手掌按在青石案心，掌下压着@prop_01。',
                actionAndLanding='@char_01移开五指亮出@prop_01断口，对面@char_02骤然僵住。',
                speech=ShotDialogueSpec(
                    speakerRef='@char_01', speakerLabel='沈砚', emotionTone='平静冷冽',
                    deliveryMode='on_screen', line='陆将军不妨看清这断口。',
                ),
                foreshadowingTag=ForeshadowingTag(role='payoff', pairId='tiger-tally'),
                tensionIntensity=9, segmentArchetype='climax',
            ),
            _shot(
                '1-1-05', 4000, '近景陆昭瞳孔骤缩', src_doc.id, 'L2', shotKey='m_sh05', segmentId='1-1-seg2',
                characterKeys=('char_02',), sceneKey='scene_01', shotSizeAndAngle='特写·正面微仰',
                cameraMove='从护腕上移至陆昭双眼', cameraMovementKind='single',
                subjectRefs=(_ref('@char_02'),), environmentRef=_ref('@scene_01'),
                firstFrame='烛光映在@char_02紧绷的下颌与瞳孔中。',
                actionAndLanding='@char_02呼吸一滞，按在刀柄上的拇指停在半寸处。', tensionIntensity=8,
                segmentArchetype='suspense',
            ),
        ),
    )

    packed_long = plan_capability_clips(
        mystery_sb, long_profile, available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert len(packed_long) == 2
    assert packed_long[0].subShotNumbers == ('1-1-01', '1-1-02')
    assert packed_long[1].subShotNumbers == ('1-1-03', '1-1-04', '1-1-05')

    assert packed_long[0].durationMs < packed_long[1].durationMs

    assert {'char_01', 'char_02', 'scene_01'} <= set(packed_long[0].attachedReferenceKeys)

    recon_missing = reconcile_clip_anchors(mystery_sb, packed_long)
    assert recon_missing.ready is False
    assert {m.assetKey for m in recon_missing.missingAnchors} == {'char_01', 'char_02', 'scene_01'}

    anchor_png = _import_project_file(store, pid, session, 'ready_anchor.png', _png_bytes('navy'), expected_kind='image')
    mystery_ready = mystery_sb.model_copy(
        update={
            'assets': tuple(
                a.model_copy(update={'existingAsset': asset_ref(anchor_png)})
                for a in mystery_sb.assets
            )
        }
    )
    recon_ok = reconcile_clip_anchors(mystery_ready, packed_long)
    assert recon_ok.ready is True and recon_ok.missingAnchors == ()

    l5_ok = run_l5_gate_checklist(mystery_ready, locale='zh-CN')
    assert l5_ok.passed is True
    assert not [it for it in l5_ok.items if it.code.startswith('l5_')]

    packed_short = plan_capability_clips(
        mystery_sb, short_profile, available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert len(packed_short) == 5
    assert all(not cp.isPackedMultiShot for cp in packed_short)
    assert all(len(cp.attachedReferenceKeys) <= 2 for cp in packed_short)

    for cp in packed_long:
        comp = compile_clip_prompts(mystery_sb, cp, locale='zh-CN')
        assert len(comp.videoPrompt) < 650
        assert '【场景与落位】' in comp.videoPrompt
        assert '【镜头序列】' in comp.videoPrompt
        assert '【声音要求】' in comp.videoPrompt
        assert '禁 BGM、禁字幕' in comp.videoPrompt
        assert not re.search(r'@(?:char|scene|prop)_', comp.videoPrompt)
        assert '沈砚，沈砚' not in comp.videoPrompt
        assert '陆昭：“陆昭：' not in comp.videoPrompt
        assert '人物与环境外观锚点' not in comp.videoPrompt
        assert '禁区：不得出现' not in comp.videoPrompt
        assert lint_clean_room_prompt_leaks(comp.videoPrompt) == ()

    comp_clip2 = compile_clip_prompts(mystery_sb, packed_long[1], locale='zh-CN')
    assert '位于画外' in comp_clip2.l2Block
    assert '画外' in comp_clip2.l4VideoBlock and '闭口倾听反应' not in comp_clip2.l4VideoBlock
    assert '闭唇' in comp_clip2.l5RulesBlock

    eclipse_en = _one_scene(
        'Eclipse Watch', '1-1 North Tower Dome', scene_id='1-1',
        overview='Finn and Iris align the telescope before the eclipse.',
        visualMotifPolarity='blue starlight -> amber light on the dial',
        style=DramaStyleSpec(aspectRatio='16:9', stylePreset='none', progressivePlacement=True),
        assets=(
            _asset(
                'char_01', 'character', 'Iris', anchor='30s astronomer, short dark hair',
                baseOutfit='blue cotton vest',
            ),
            _asset(
                'char_02', 'character', 'Finn', anchor='40s photographer, silver hair',
                baseOutfit='gray windbreaker',
            ),
            _asset('scene_01', 'scene', 'North Tower Dome', anchor='observatory dome with a retractable roof'),
            _asset(
                'prop_01', 'prop', 'Tracking Dial', anchor='silver dial with a red pointer', isPlotCritical=True,
            ),
        ),
        shots=(
            _shot(
                '1-1-01', 3000, 'Iris reaches for the dial as Finn calls out the time.', src_doc.id,
                'L1', shotKey='en_sh01', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_02',
                dialogue='Thirty seconds until the eclipse starts.',
                shotSizeAndAngle='Medium Shot · Eye-Level', cameraMove='Static',
                subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'),
                propStateRefs=(_ref('@prop_01'),),
                firstFrame='Inside @scene_01, @char_01 grips @prop_01 beside the telescope.',
                actionAndLanding='@char_01 adjusts @prop_01 while listening in silence.',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_02', speakerLabel='Finn', emotionTone='urgent',
                    deliveryMode='off_screen', line='Finn: "Thirty seconds until the eclipse starts."',
                ),
                overlayText='ECLIPSE · 00:30', tensionIntensity=7,
            ),
            _shot(
                '1-1-02', 3000, 'Extreme close-up on the red pointer moving.', src_doc.id, 'L2',
                shotKey='en_sh02', characterKeys=('char_01',), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_01', shotSizeAndAngle='Close-Up · Low Angle',
                cameraMove='Push in to the dial', subjectRefs=(_ref('@char_01'),),
                environmentRef=_ref('@scene_01'), propStateRefs=(_ref('@prop_01'),),
                firstFrame='@char_01 holds @prop_01 steady beside the eyepiece.',
                actionAndLanding='@char_01 turns @prop_01 until the pointer reaches zero.',
                speech=ShotDialogueSpec(
                    speakerRef='@char_01', speakerLabel='Iris', emotionTone='breathless',
                    deliveryMode='on_screen', line='Target centered.',
                ),
                tensionIntensity=9,
            ),
        ),
    )
    en_clips = plan_capability_clips(eclipse_en, long_profile, available_anchor_keys={'char_01', 'char_02', 'scene_01'})
    assert len(en_clips) == 1
    en_comp = compile_clip_prompts(eclipse_en, en_clips[0], locale='en-US')
    assert '[Scene & Blocking]' in en_comp.videoPrompt
    assert '[Shot Sequence]' in en_comp.videoPrompt
    assert '[Audio Direction]' in en_comp.videoPrompt
    assert 'No BGM, no burned-in subtitles' in en_comp.videoPrompt
    assert not re.search(r'[\u4e00-\u9fff]', en_comp.videoPrompt)
    assert 'Finn: "Finn:' not in en_comp.videoPrompt
    assert lint_clean_room_prompt_leaks(en_comp.videoPrompt) == ()

    bad_pov_shot = _shot(
        '1-1-01', 3000, '特写线索并配文字解说，瑞雅的主观视角仰拍站在台边的瑞雅', src_doc.id, 'L1', shotKey='bad_01',
        characterKeys=('c1',), sceneKey='s1', shotSizeAndAngle='特写·瑞雅的主观视角仰拍', cameraMove='推拉摇移环绕跟拍',
        cameraMovementKind='compound', firstFrame='站在台边的瑞雅抬头看向星空。', actionAndLanding='瑞雅架好相机。',
        foreshadowingTag=ForeshadowingTag(role='plant', pairId='orphan-clue'), overlayText='线索特写提示',
        tensionIntensity=5,
    )
    bad_extra_shots = tuple(
        _shot(
            f'1-1-0{i}', 3000, f'运动镜 {i}', src_doc.id, 'L1', shotKey=f'bad_0{i}', characterKeys=('c1',),
            sceneKey='s1', shotSizeAndAngle='中景·平视', cameraMove='横移跟拍至门口', cameraMovementKind='single',
            firstFrame='瑞雅立于门侧。', actionAndLanding='瑞雅转身走向仪器。', tensionIntensity=5,
        )
        for i in (2, 3, 4)
    )
    bad_sb = _one_scene(
        '审计负例验证', '大厅', scene_id='1-1',
        overview='验证三轮单焦审捕获违规项。',
        assets=(
            _asset('c1', 'character', '瑞雅', anchor='女主', existingAsset=asset_ref(anchor_png)),
            _asset('s1', 'scene', '大厅', anchor='大厅', existingAsset=asset_ref(anchor_png)),
        ),
        shots=(bad_pov_shot, *bad_extra_shots),
    )
    pov_issues = check_shot_pov_angle_consistency(
        bad_sb.scenes,
        {a.key: a for a in bad_sb.assets},
        locale='zh-CN',
    )
    assert len(pov_issues) >= 1 and pov_issues[0].code == 'l4_pov_angle_contradiction'
    bad_l5 = run_l5_gate_checklist(bad_sb, locale='zh-CN')
    bad_codes = {it.code for it in bad_l5.items}
    assert 'l4_foreshadowing_unpaired' in bad_codes
    assert 'l4_foreshadowing_overexposed_plant' in bad_codes
    assert 'l4_excessive_camera_motion_ratio' in bad_codes
    assert 'l4_compound_move_off_peak' in bad_codes
    assert 'l4_pov_angle_contradiction' in bad_codes
    assert 'l4_intra_clip_flat_scale' in bad_codes
    assert {it.auditPass for it in bad_l5.items} >= {'pass1_information', 'pass2_rhythm', 'pass3_immersion'}

    configs, _ = _save_mock_configs(store.local.repository)
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-fixture-redacted')
    svc = CreationStoryboardService(store, configs=configs)
    styled_mystery = mystery_ready.model_copy(
        update={
            'style': DramaStyleSpec(
                aspectRatio='9:16', stylePreset='none', progressivePlacement=True,
                videoModelConfigId=UUID(str(muse_vid['id'])),
            )
        }
    )
    _, prev_m = svc.preview_storyboard(pid, styled_mystery, mode='progressive_workflow', locale='zh-CN')
    assert len(prev_m['clipPlans']) == 2
    assert prev_m['anchorReconciliation']['ready'] is True
    rec_m, extra_m = svc.place_storyboard(
        pid,
        confirmed_version=UUID(prev_m['version']),
        mode='progressive_workflow',
        storyboard=styled_mystery,
        session=session,
        locale='zh-CN',
    )
    assert rec_m.status == 'applied'
    wf_m = extra_m['workflowId']

    snap_m = store.snapshot(pid)
    clip_nodes_m = sorted(
        [it for it in snap_m.canvasItems if it.visible and f'drama:{wf_m}' in it.tags and 'drama-role:shot-video' in it.tags],
        key=lambda x: x.position.x,
    )
    assert len(clip_nodes_m) == 2
    if shutil.which('ffmpeg'):
        runner_m = CreationGeneration(store, configs, _DeterministicMediaProvider())

        async def _gen_packed():
            for c_node in clip_nodes_m:
                cur_snap = store.snapshot(pid)
                cur_it = next(i for i in cur_snap.canvasItems if i.id == c_node.id)
                cur_sp = next(s for s in cur_snap.generationSpecs if s.id == cur_it.binding.objectRef.id)
                sub_cmd = _submit(pid, cur_sp, cur_it)
                sub_rec = await runner_m.execute(sub_cmd, session=session)
                assert sub_rec.status == 'accepted', sub_rec
                await asyncio.gather(*(j.future for j in list(runner_m.jobs.values())))

        asyncio.run(_gen_packed())
        store.open(pid, session)
        tl_sync = svc.sync_drama_timeline(pid, workflow_id=wf_m, session=session, locale='zh-CN')
        assert tl_sync['status'] == 'applied'
        assert tl_sync['visualClipCount'] == 2

        assert tl_sync['subtitleOverlayCount'] == 2

        assert tl_sync['screenOverlayCount'] == 1
        tl_doc = next(d for d in store.snapshot(pid).editorDocuments if str(d.id) == tl_sync['timelineEditorId'])
        sub_ovs = [ov for ov in tl_doc.data.overlays if ov.id.startswith('s-')]
        scr_ovs = [ov for ov in tl_doc.data.overlays if ov.id.startswith('ot-')]
        assert len(sub_ovs) == 2 and sub_ovs[0].start < sub_ovs[0].end <= sub_ovs[1].start + 1e-3 < sub_ovs[1].end
        assert all('陆昭：' not in ov.text and '沈砚：' not in ov.text for ov in sub_ovs)
        clip1_tl_dur = tl_doc.data.tracks[0].clips[0].duration()
        assert len(scr_ovs) == 1 and scr_ovs[0].text == '子时 · 枢密议事阁' and abs(scr_ovs[0].end - clip1_tl_dur) < 0.05


def test_live_breakdown_structural_regressions_entity_tokens_monologue_packing_and_state_audio_hygiene():
    import re
    from opendirector.application.creation.drama_llm_harness import (
        AnchoredScriptPlan,
        ExpectedDialogue,
        SourceSegment,
        _compile_llm_storyboard_with_diagnostics,
    )
    from opendirector.domain.creation.drama_l1_l5 import (
        ShotDialogueSpec,
        VideoCapabilityProfile,
        compile_clip_prompts,
        lint_clean_room_prompt_leaks,
        parse_entity_token,
        plan_capability_clips,
        run_l5_gate_checklist,
    )
    from opendirector.domain.creation.storyboard import ExpectedSpokenLineSpec, auto_optimize_storyboard_timing

    known = ('char_01', 'char_02', 'scene_01', 'prop_01', 'prop_06')
    assert parse_entity_token('@char_01:costume', known) == ('char_01', 'costume', None)
    assert parse_entity_token('@prop_01:pushed', known) == ('prop_01', 'pushed', None)
    assert parse_entity_token('@prop_06:used-常态', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@char_01@1', known) == ('char_01', None, 1)
    assert parse_entity_token('@char_01@v2:costume', known) == ('char_01', 'costume', 2)
    assert parse_entity_token('@char_01-换装态', known) == ('char_01', '换装态', None)
    assert parse_entity_token('prop_08_prop_06_used', known) == ('prop_06', 'used', None)
    assert parse_entity_token('@unregistered:路人甲', known) == ('unregistered:路人甲', None, None)

    doc_id = uuid4()
    seg1 = SourceSegment(segment_id='seg_001', asset_id=doc_id, locator='L1', kind='action', text='校准室里核对坐标。')
    seg2 = SourceSegment(
        segment_id='seg_002', asset_id=doc_id, locator='L2', kind='dialogue',
        text='瑞雅：快看！这幅星图上的亮线是蓝色的！这是不是一颗新的彗星？', speaker_hint='瑞雅',
        dialogue_hint='快看！这幅星图上的亮线是蓝色的！这是不是一颗新的彗星？',
    )
    anchored = AnchoredScriptPlan(
        content_locale='zh-CN',
        inferred_title='岬湾观测',
        stem_title='岬湾观测',
        input_mode='narrative_screenplay',
        segments=(seg1, seg2),
        segment_map={'seg_001': seg1, 'seg_002': seg2},
        character_hints={'米洛': '', '瑞雅': ''},
        prop_hints={},
        expected_shot_rows=(),
        expected_scene_headings=('场 1-1 内 夜 星图校准室',),
        expected_dialogues=(
            ExpectedDialogue(
                segment_id='seg_002',
                speaker='瑞雅',
                text='快看！这幅星图上的亮线是蓝色的！这是不是一颗新的彗星？',
            ),
        ),
    )

    raw_llm_json = {
        'episodeId': '1',
        'title': '岬湾观测',
        'overview': '米洛与瑞雅确认蓝色星轨。',
        'assets': [
            _llm_asset(
                'char_01', 'character', '米洛', anchor='35岁男观测员，方脸短发', baseOutfit='灰色防风衣与护目镜',
                stateOutfits={'1-1': '灰色防风衣与护目镜，眼镜带外露；后段护目镜被收入背包'},
            ),
            _llm_asset(
                'char_02', 'character', '瑞雅', anchor='29岁女摄影师，黑色短发', baseOutfit='蓝色夹克与运动裤',
                stateOutfits={'1-1': '蓝色夹克与运动裤，肩上挂相机；后段调整设备后衣领别上徽章'},
            ),
            _llm_asset(
                'scene_01', 'scene', '星图校准室', anchor='环形台面铺满星图',
                timeStates={'default': '台灯照亮坐标网；投影启动后台面可转为浅绿'},
            ),
            _llm_asset(
                'prop_01', 'prop', '蓝色星图', anchor='标有星轨的蓝色星图',
                stateVariants={'initial': '折叠收纳', 'pushed': '推至台面中央摊平'},
            ),
            _llm_asset(
                'prop_06', 'prop', '透明直尺', anchor='带毫米刻度的直尺',
                stateVariants={'initial': '刻线清晰', 'used': '边缘留有墨点'},
            ),
            _llm_asset('prop_disposable', 'prop', '角落文件柜', anchor='白色文件柜'),
        ],
        'scenes': [
            {
                'sceneId': '1-1',
                'title': '场 1-1 内 夜 星图校准室',
                'shots': [
                    dict(
                        number='1-1-01', durationMs=3500, segmentIds=['seg_001', 'seg_002'],
                        shotSizeAndAngle='中景·平视', cameraMove='固定',
                        subjectRefs=[{'assetKey': '@char_02@1:1-1'}], counterpartRefs=['@char_01:1-1'],
                        environmentRef={'assetKey': '@scene_01'},
                        propStateRefs=[{'assetKey': '@prop_01:pushed'}, {'assetKey': '@prop_disposable'}],
                        firstFrame='@scene_01 内，@prop_disposable 旁，@char_02-换装态 展开 @prop_01:pushed，画面左侧弹出人物字幕条',
                        actionAndLanding='@char_01@1 挪动台灯，@char_02 将 @prop_01:pushed 推到台面中央，光束照亮星轨，字幕定格',
                        dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '快看！这幅星图上的亮线是蓝色的！'},
                        soundAndEdit='纸张摩擦声，音乐骤停，画面左侧弹出人物字幕条',
                        overlayText={'screenText': '第1集 · 校准室'},
                    ),
                    dict(
                        number='1-1-02', durationMs=3500, segmentIds=['seg_002'], shotSizeAndAngle='特写·低机位',
                        cameraMove='固定', subjectRefs=[{'assetKey': '@char_01'}], counterpartRefs=['@char_02'],
                        environmentRef={'assetKey': '@scene_01'},
                        propStateRefs=[{'assetKey': '@prop_06:used'}, {'assetKey': '@prop_01:pushed'}],
                        firstFrame='@prop_06:used 平放在星图上，@char_01:costume 转头看向 @char_02',
                        actionAndLanding='@prop_08_prop_06_used 沿刻线移动，画面居中压上时间字幕',
                        dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'off_screen', 'isContinuation': True, 'line': '这是不是一颗新的彗星？'},
                        soundAndEdit='海浪声压在音乐上，广播结束时字幕音效轻响', overlayText='8月12日21:10',
                    ),
                ],
            }
        ],
    }

    sb_compiled, _, unresolved = _compile_llm_storyboard_with_diagnostics(
        json.dumps(raw_llm_json, ensure_ascii=False),
        anchored,
        explicit_title='岬湾观测',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none'),
        allow_unresolved=False,
    )

    assert unresolved == []

    asset_keys = {a.key for a in sb_compiled.assets}
    assert 'prop_disposable' not in asset_keys
    assert not any('prop_06:used' in a.name or 'prop_08_' in a.key for a in sb_compiled.assets)

    assert sb_compiled.scenes[0].shots[0].overlayText == '第1集 · 校准室'

    sh1_ff = sb_compiled.scenes[0].shots[0].firstFrame or ''
    assert '角落文件柜' in sh1_ff
    assert '@scene_01' in sh1_ff and '@char_02' in sh1_ff and '@prop_01' in sh1_ff
    assert '现场' not in sh1_ff and '物品' not in sh1_ff

    clips_1 = plan_capability_clips(
        sb_compiled,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert len(clips_1) == 1
    comp_1 = compile_clip_prompts(sb_compiled, clips_1[0], locale='zh-CN')
    vp = comp_1.videoPrompt

    assert '米洛' in vp and '瑞雅' in vp and '星图校准室' in vp and '蓝色星图' in vp and '透明直尺' in vp
    assert not re.search(r'(?:^|[，,；;。\s])(?:人物|物品|现场)(?:[，,；;。\s]|$)', comp_1.l4VideoBlock)
    assert ':pushed' not in vp and ':used' not in vp and '-pushed' not in vp and '-used' not in vp
    assert '@prop_06' not in vp and '@char_' not in vp and '@prop_' not in vp and '@scene_' not in vp

    assert '后段' not in vp and '投影启动后' not in vp and '收入背包' not in vp and '衣领别上徽章' not in vp
    assert '音乐' not in vp and '字幕条' not in vp and '时间字幕' not in vp and '字幕定格' not in vp and '字幕音效' not in vp
    assert '禁 BGM、禁字幕' in comp_1.l5RulesBlock
    assert lint_clean_room_prompt_leaks(vp) == ()

    confront_shots = (
        _shot(
            '1-1-01', 2500, '平台建立', doc_id, 'L1', shotKey='c01', firstFrame='@scene_01 薄云飘动',
            actionAndLanding='云层散开', sceneKey='scene_01', environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='全景·平视', tensionIntensity=3,
        ),
        _shot(
            '1-1-02', 2500, '进场', doc_id, 'L1', shotKey='c02', firstFrame='@char_01 走向平台',
            actionAndLanding='@char_01 举起相机', characterKeys=('char_01',), sceneKey='scene_01',
            subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'), shotSizeAndAngle='中景·平视',
            tensionIntensity=4,
        ),
        _shot(
            '1-1-03', 8000, '提醒', doc_id, 'L1', shotKey='c03', firstFrame='@char_01 抬眸提醒',
            actionAndLanding='@char_01 转身半步', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', line='云层散了。趁月亮没升，把北面所有的相机全部调到同一个方向。'),
            subjectRefs=(_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=6,
        ),
        _shot(
            '1-1-04', 2500, '取图', doc_id, 'L1', shotKey='c04', firstFrame='@char_02 走到台边展开 @prop_01',
            actionAndLanding='@char_02 打开台灯', characterKeys=('char_02',), sceneKey='scene_01',
            propKeys=('prop_01',), subjectRefs=(_ref('@char_02'),), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='中景·侧面', tensionIntensity=7,
        ),
        _shot(
            '1-1-05', 13500, '长提问', doc_id, 'L2', shotKey='c05', firstFrame='@char_02 指着 @prop_01',
            actionAndLanding='@char_02 望向 @char_01', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', line='快看！米洛，这两张照片都有两条并排的亮线！它们明明是在同一时间拍的，为什么颜色不同？',
            ),
            subjectRefs=(_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=8,
        ),
        _shot(
            '1-1-06', 15000, '解释', doc_id, 'L2', shotKey='c06', firstFrame='@char_01 俯身查看',
            actionAndLanding='@char_01 抬起下颌', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01',
                line='蓝线？我记得，上次调试这台相机，弧形的镜片把星光反射到边框上又留下了一道蓝影子。现在风速已经降下来了，瑞雅，换台相机再试试。',
            ),
            subjectRefs=(_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='近景·微俯', tensionIntensity=8,
        ),
        _shot(
            '1-1-07', 13000, '补充', doc_id, 'L2', shotKey='c07', firstFrame='@char_02 取出照片',
            actionAndLanding='@char_02 忽然停顿', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', line='可我昨天拍照的时候，也试过换镜头，两张照片上都有这样的蓝线！如果北塔拍到的也是——',
            ),
            subjectRefs=(_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='中近景·微仰', tensionIntensity=9,
        ),
        _shot(
            '1-1-08', 2200, '发现亮光', doc_id, 'L2', shotKey='c08', firstFrame='@char_01 收起 @prop_01',
            actionAndLanding='@char_01 示意 @char_02 抬头', characterKeys=('char_01', 'char_02'),
            sceneKey='scene_01', propKeys=('prop_01',), subjectRefs=(_ref('@char_01'), _ref('@char_02')),
            environmentRef=_ref('@scene_01'), shotSizeAndAngle='中景·动感平视', tensionIntensity=9,
        ),
        _shot(
            '1-1-09', 7500, '示意', doc_id, 'L2', shotKey='c09', firstFrame='@char_01 指向北方',
            actionAndLanding='@char_01 提高音量', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', line='摄影师，先别换镜头。快看，灯塔的上空又出现了两道光！'),
            subjectRefs=(_ref('@char_01'),), counterpartRefs=('@char_02',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='近景·平视', tensionIntensity=8,
        ),
        _shot(
            '1-1-10', 4500, '尾钩', doc_id, 'L2', shotKey='c10', firstFrame='@char_02 举起相机',
            actionAndLanding='@char_02 按下快门定格', characterKeys=('char_02', 'char_01'), sceneKey='scene_01',
            speakerKey='char_02',
            speech=ShotDialogueSpec(speakerRef='@char_02', line='米洛！我拍到它们了！真的看见两道亮光！'),
            subjectRefs=(_ref('@char_02'),), counterpartRefs=('@char_01',), environmentRef=_ref('@scene_01'),
            shotSizeAndAngle='特写·低角度', tensionIntensity=9,
        ),
    )
    bloated_sb = _one_scene(
        '岬湾星轨', '场 1-1 星图校准室', scene_id='1-1',
        overview='观测场景因果时序与多镜聚合验证。',
        assets=sb_compiled.assets,
        expectedSpokenLines=tuple(
            ExpectedSpokenLineSpec(segmentId=f'seg_{i:03d}', line=s.dialogue)
            for i, s in enumerate(confront_shots, 1)
            if s.dialogue
        ),
        shots=confront_shots,
    )
    opt_confront, opt_stats = auto_optimize_storyboard_timing(bloated_sb, max_clip_duration_ms=15000)
    assert opt_stats['splitShotCount'] >= 3
    opt_subshots = opt_confront.scenes[0].shots

    assert all(sh.durationMs <= 7500 for sh in opt_subshots), [f'{s.number}:{s.durationMs}' for s in opt_subshots]
    assert not any(sh.number.startswith('1-1-03a') for sh in opt_subshots)
    l5_opt = run_l5_gate_checklist(opt_confront, locale='zh-CN')
    assert l5_opt.missingDialogueCount == 0
    assert not [it for it in l5_opt.items if it.code == 'l4_monologue_shot_bloated']
    packed_confront = plan_capability_clips(
        opt_confront,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
        available_anchor_keys={'char_01', 'char_02', 'scene_01'},
    )
    assert 4 <= len(packed_confront) <= 6
    assert all(len(cp.shots) >= 2 for cp in packed_confront)
    assert sum(len(cp.shots) >= 3 for cp in packed_confront) >= 3
    total_confront_sec = sum(cp.durationMs for cp in packed_confront) / 1000.0
    assert 50.0 <= total_confront_sec <= 78.0


def test_jimeng_dramatic_unit_4plus5_causal_state_ensemble_and_cross_clip_speech_integrity():
    from opendirector.domain.creation.drama_l1_l5 import (
        ShotDialogueSpec,
        VideoCapabilityProfile,
        clean_visual_entity_name,
        compile_clip_prompts,
        lint_clean_room_prompt_leaks,
        plan_capability_clips,
        reconcile_clip_anchors,
        resolve_state_effective_shot_map,
        run_l5_gate_checklist,
        select_core_canvas_anchor_keys,
    )
    from opendirector.domain.creation.storyboard import auto_optimize_storyboard_timing

    assert clean_visual_entity_name('场 1-1 内 夜 星图校准室', kind='scene') == '星图校准室'
    assert clean_visual_entity_name('Scene 2-1 INT. NIGHT Projection Room', kind='scene') == 'Projection Room'

    doc_id = uuid4()
    assets = (
        _asset(
            'scene_01', 'scene', '场 1-1 内 夜 星图校准室', anchor='圆形校准室，天窗外星光明亮',
            spatialTopology='北侧投影幕，中央圆台，东侧是设备柜', baseStateLabel='基础场景',
            timeStates={'default': '深夜天窗开启，星光和蓝色投影交织'},
        ),
        _asset(
            'char_01', 'character', '米洛', anchor='35岁男观测员，方脸短发', baseOutfit='灰色防风衣与护目镜',
            baseStateLabel='灰色防风衣态',
        ),
        _asset(
            'char_02', 'character', '瑞雅', anchor='29岁女摄影师，黑色短发', baseOutfit='蓝色夹克与运动裤',
            baseStateLabel='蓝色夹克常态',
        ),
        _asset(
            'char_03', 'character', '蓝衣志愿者们', anchor='统一蓝色工作服与白鞋的多名志愿者', baseOutfit='统一蓝色工作服',
            baseStateLabel='统一蓝色工作服态', isEnsemble=True,
        ),
        _asset(
            'prop_01', 'prop', '手绘星图', anchor='标有星轨的方形星图', baseStateLabel='完好初态',
            stateVariants={'initial': '卷起放在瑞雅手边', 'gripped': '右上角被图夹夹住向外翘起', 'fallen': '滑落桌面盖住键盘'},
            stateEffectiveShots={'gripped': '1-1-06', 'fallen': '1-1-07'}, isPlotCritical=True,
        ),
    )

    shots = (
        _shot(
            '1-1-01', 3000, '全景推入校准室，蓝衣志愿者们架好相机', doc_id, 'L1', shotKey='j01', beatGroupId='1-1-clip1',
            characterKeys=('char_03',), sceneKey='scene_01', shotSizeAndAngle='远景→中景·高机位俯拍',
            cameraMove='自天窗斜向下摇推至圆台', blockingPosition='中央圆台两侧（画内中景），投影幕上方（画内后景高处）',
            facingDirection='面向中央圆台，前后错开', subjectRefs=(_ref('@char_03'),),
            environmentRef=_ref('@scene_01'), lighting='天窗星光与浅蓝投影交织', firstFrame='@char_03 们 展开脚架',
            actionAndLanding='@char_03 装好相机',
            shotProse='天窗外星光闪烁，镜头自高处斜摇推入 @scene_01 中央圆台，@char_03 们 展开脚架装好相机',
            soundAndEdit='投影仪低鸣，脚架卡扣轻响', tensionIntensity=5,
        ),
        _shot(
            '1-1-02', 3000, '米洛走向圆台查看坐标', doc_id, 'L2', shotKey='j02', beatGroupId='1-1-clip1',
            characterKeys=('char_01',), sceneKey='scene_01', shotSizeAndAngle='中景·低角度仰拍',
            cameraMove='沿台面匀速缓推', subjectRefs=(_ref('@char_01'),), environmentRef=_ref('@scene_01'),
            firstFrame='@char_01 走向圆台', actionAndLanding='@char_01 边迈步边核对坐标', soundAndEdit='脚步声与纸张翻动声',
            tensionIntensity=6,
        ),
        _shot(
            '1-1-03', 3000, '瑞雅取出手绘星图', doc_id, 'L3', shotKey='j03', beatGroupId='1-1-clip1',
            characterKeys=('char_02', 'char_03'), sceneKey='scene_01', propKeys=('prop_01',),
            shotSizeAndAngle='中近景·平视', cameraMove='固定', subjectRefs=(_ref('@char_02'),),
            counterpartRefs=('@char_03',), environmentRef=_ref('@scene_01'),
            propStateRefs=(_ref('@prop_01', stateKey='initial'),), firstFrame='@char_02 俯身取出 @prop_01',
            actionAndLanding='@char_02 抬头望向投影幕', soundAndEdit='纸张展开声', tensionIntensity=7,
        ),
        _shot(
            '1-1-04', 5000, '米洛一口气分配任务', doc_id, 'L4', shotKey='j04', beatGroupId='1-1-clip1',
            characterKeys=('char_01', 'char_03'), sceneKey='scene_01', speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', speakerLabel='米洛', emotionTone='沉稳坚定', deliveryMode='on_screen',
                line='云层散了。趁月亮没升，把北面所有的相机全部调到同一个方向。',
            ),
            shotSizeAndAngle='近景·微仰', cameraMove='固定', subjectRefs=(_ref('@char_01'),),
            counterpartRefs=('@char_03',), environmentRef=_ref('@scene_01'), firstFrame='@char_01 站在圆台旁注视屏幕',
            actionAndLanding='@char_01 指向窗外提醒众人', soundAndEdit='设备启动提示音', tensionIntensity=7,
        ),

        _shot(
            '1-1-05', 5000, '瑞雅提醒前半句', doc_id, 'L5', shotKey='j05', characterKeys=('char_02', 'char_01'),
            sceneKey='scene_01', propKeys=('prop_01',), speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', speakerLabel='瑞雅', emotionTone='专注提醒', deliveryMode='on_screen',
                line='等投影仪打开的时候，请把这张星图，',
            ),
            shotSizeAndAngle='中近景·平视', cameraMove='固定', subjectRefs=(_ref('@char_02'),),
            counterpartRefs=('@char_01',), environmentRef=_ref('@scene_01'),
            propStateRefs=(_ref('@prop_01', stateKey='initial'),), firstFrame='@char_02 摊开 @prop_01 沿边对齐',
            actionAndLanding='@char_02 点头示意 @char_01', tensionIntensity=8,
        ),
        _shot(
            '1-1-06', 4500, '米洛夹住星图，画外瑞雅的提醒中断', doc_id, 'L6', shotKey='j06',
            characterKeys=('char_01', 'char_02'), sceneKey='scene_01', propKeys=('prop_01',),
            speakerKey='char_02',
            speech=ShotDialogueSpec(
                speakerRef='@char_02', speakerLabel='瑞雅', emotionTone='担心偏移', deliveryMode='off_screen',
                isContinuation=True, line='对准右上角的那个小三角形！要是对不上——',
            ),
            shotSizeAndAngle='特写·低角度', cameraMove='固定', subjectRefs=(_ref('@char_01'),),
            counterpartRefs=('@char_02',), environmentRef=_ref('@scene_01'),
            propStateRefs=(_ref('@prop_01', stateKey='gripped'),), firstFrame='@char_01 伸手拿起图夹',
            actionAndLanding='@char_01 用图夹夹住 @prop_01 翘起的一角', soundAndEdit='图夹闭合声', tensionIntensity=9,
        ),
        _shot(
            '1-1-07', 4500, '星图滑落，米洛提示记录', doc_id, 'L7', shotKey='j07',
            characterKeys=('char_01', 'char_02'), sceneKey='scene_01', propKeys=('prop_01',),
            speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', speakerLabel='米洛', emotionTone='兴奋', deliveryMode='off_screen',
                line='光点重合了，快把坐标记下。',
            ),
            shotSizeAndAngle='特写·俯拍', cameraMove='固定', environmentRef=_ref('@scene_01'),
            propStateRefs=(_ref('@prop_01', stateKey='fallen'),), firstFrame='@prop_01 滑落到键盘上',
            actionAndLanding='@char_01 手指停在星图左侧定格', tensionIntensity=8,
        ),
    )

    sb = _one_scene(
        '星图校准', '场 1-1 内 夜 星图校准室', scene_id='1-1',
        overview='米洛和瑞雅尝试将星图与投影对齐。',
        assets=assets,
        shots=shots,
    )

    opt_sb, opt_meta = auto_optimize_storyboard_timing(sb, max_clip_duration_ms=15000)
    assert opt_meta['splitShotCount'] == 0
    assert len(opt_sb.scenes[0].shots) == 7

    core_keys = select_core_canvas_anchor_keys(opt_sb)
    assert {'char_01', 'char_02', 'char_03', 'scene_01'} <= core_keys

    long_cap = VideoCapabilityProfile(
        minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True,
    )
    clips_long = plan_capability_clips(opt_sb, long_cap, available_anchor_keys=core_keys)
    assert len(clips_long) == 2
    assert clips_long[0].subShotNumbers == ('1-1-01', '1-1-02', '1-1-03', '1-1-04')
    assert clips_long[0].durationMs == 14000
    assert clips_long[1].subShotNumbers == ('1-1-05', '1-1-06', '1-1-07')

    assert all(not (cp.shots[0].dialogueSpec and cp.shots[0].dialogueSpec.isContinuation) for cp in clips_long)

    recon = reconcile_clip_anchors(opt_sb, clips_long)
    assert recon.ready is False
    assert 'char_03' in {m.assetKey for m in recon.missingAnchors}

    eff_map = resolve_state_effective_shot_map(opt_sb)
    assert eff_map[('prop_01', 'gripped')] == (1, 1, 6, '')
    assert eff_map[('prop_01', 'fallen')] == (1, 1, 7, '')

    c1 = compile_clip_prompts(opt_sb, clips_long[0], locale='zh-CN')
    c2 = compile_clip_prompts(opt_sb, clips_long[1], locale='zh-CN')

    assert '@星图校准室-基础场景' in c1.l2Block
    assert '@场 1-1' not in c1.videoPrompt and '@场 1-1' not in c2.videoPrompt
    assert '@米洛-灰色防风衣态' in c1.l2Block
    assert '@蓝衣志愿者们-统一蓝色工作服态' in c1.l2Block
    assert '@手绘星图-完好初态' in c1.l2Block

    assert '@手绘星图-完好初态' in c2.l2Block
    assert '图夹夹住' not in c2.l2Block and '滑落桌面' not in c2.l2Block

    assert '蓝衣志愿者们 们' not in c1.videoPrompt and '蓝衣志愿者们们' not in c1.videoPrompt
    assert '米洛 走向圆台；米洛' not in c1.videoPrompt
    assert '禁 BGM、禁字幕；' in c1.l5RulesBlock
    assert lint_clean_room_prompt_leaks(c1.videoPrompt) == ()
    assert lint_clean_room_prompt_leaks(c2.videoPrompt) == ()

    short_cap = VideoCapabilityProfile(
        minDurationMs=3000, maxDurationMs=5000, maxReferenceImages=2, directReferenceVideo=False,
    )
    clips_short = plan_capability_clips(opt_sb, short_cap, available_anchor_keys=core_keys)
    assert len(clips_short) == 7
    assert all(not cp.isPackedMultiShot for cp in clips_short)

    bad_shots = list(opt_sb.scenes[0].shots)
    bad_shots[2] = bad_shots[2].model_copy(
        update={'propStateRefs': (_ref('@prop_01', stateKey='gripped'),)}
    )
    bad_sb = opt_sb.model_copy(update={'scenes': (opt_sb.scenes[0].model_copy(update={'shots': tuple(bad_shots)}),)})
    bad_l5 = run_l5_gate_checklist(bad_sb, locale='zh-CN')
    assert any(it.code == 'l5_premature_state_leak' and it.severity == 'blocker' for it in bad_l5.items)


def test_whole_scene_skill_first_no_microbatch_direct_clips_locale_isolation_and_no_contradictory_prop_parens():
    import re
    from opendirector.application.creation.drama_director_skill import (
        build_skill_l2_l3_messages,
        build_skill_whole_scene_messages,
    )
    from opendirector.application.creation.drama_llm_harness import (
        AnchoredScriptPlan,
        ExpectedDialogue,
        SourceSegment,
        _compile_llm_storyboard_with_diagnostics,
        _plan_l4_batches,
    )
    from opendirector.domain.creation.drama_l1_l5 import (
        ShotDialogueSpec,
        VideoCapabilityProfile,
        compile_clip_prompts,
        lint_clean_room_prompt_leaks,
        plan_capability_clips,
        run_l5_gate_checklist,
    )

    doc_id = uuid4()

    many_segs = tuple(
        SourceSegment(
            segment_id=f'seg_{i:03d}', asset_id=doc_id, locator=f'L{i}',
            kind='dialogue' if i % 3 == 0 else 'action', text=f'第{i}条动作或对白内容',
        )
        for i in range(1, 26)
    )
    big_plan = AnchoredScriptPlan(
        input_mode='narrative_screenplay',
        content_locale='zh-CN',
        inferred_title='测试剧集',
        stem_title='测试剧集',
        segments=many_segs,
        segment_map={s.segment_id: s for s in many_segs},
        expected_scene_headings=('场 1-1 校准室',),
        expected_shot_rows=(),
        expected_dialogues=(),
        character_hints={},
        prop_hints={},
    )
    whole_batches = _plan_l4_batches(
        big_plan,
        [
            _segment('1-1-seg1', '1-1', '场 1-1 校准室', segmentIds=[s.segment_id for s in many_segs[:12]]),
            _segment('1-1-seg2', '1-1', '场 1-1 校准室', segmentIds=[s.segment_id for s in many_segs[12:]]),
        ],
    )
    assert len(whole_batches) == 1
    assert len(whole_batches[0].source_segments) == 25

    en_seg = SourceSegment(
        segment_id='seg_001', asset_id=doc_id, locator='L1', kind='dialogue', text='Start the star tracker now!',
    )
    en_plan = AnchoredScriptPlan(
        input_mode='narrative_screenplay',
        content_locale='en-US',
        inferred_title='First Starlight',
        stem_title='First Starlight',
        segments=(en_seg,),
        segment_map={'seg_001': en_seg},
        expected_scene_headings=('Scene 1-1 North Tower Dome',),
        expected_shot_rows=(),
        expected_dialogues=(ExpectedDialogue(segment_id='seg_001', speaker='Iris', text='Start the star tracker now!'),),
        character_hints={'Iris': ''},
        prop_hints={},
    )
    en_style_5s = DramaStyleSpec(
        aspectRatio='16:9', stylePreset='urban-realistic', minClipDurationMs=3000, maxClipDurationMs=5000,
    )
    en_p1 = build_skill_l2_l3_messages(en_plan, explicit_title='First Starlight', style=en_style_5s)
    en_p2 = build_skill_whole_scene_messages(
        plan=en_plan,
        style=en_style_5s,
        l2_assets=[_llm_asset('char_01', 'character', 'Iris', anchor='34yo astronomer')],
        scene_id='1-1',
        scene_title='Scene 1-1 North Tower Dome',
        l3_segments=({'id': '1-1-seg1', 'sceneId': '1-1', 'event': 'Iris starts the tracker'},),
        source_segments=(en_seg,),
    )
    cjk_re = re.compile(r'[\u4e00-\u9fff]')
    assert not cjk_re.search(en_p1[0]['content']), 'en-US Pass 1 system prompt leaked Chinese!'
    assert not cjk_re.search(en_p2[0]['content']), 'en-US Pass 2 system prompt leaked Chinese!'
    assert 'SHORT-CLIP SINGLE-SHOT MODE' in en_p2[0]['content']

    s1 = SourceSegment(segment_id='seg_001', asset_id=doc_id, locator='L1', kind='action', text='志愿者们在校准室核对坐标。')
    s2 = SourceSegment(
        segment_id='seg_002', asset_id=doc_id, locator='L2', kind='dialogue', speaker_hint='米洛',
        dialogue_hint='北塔来电，请核对第二组坐标。', text='米洛：北塔来电，请核对第二组坐标。',
    )
    zh_plan = AnchoredScriptPlan(
        input_mode='narrative_screenplay',
        content_locale='zh-CN',
        inferred_title='北塔来电',
        stem_title='北塔来电',
        segments=(s1, s2),
        segment_map={'seg_001': s1, 'seg_002': s2},
        expected_scene_headings=('场 1-1 校准室',),
        expected_shot_rows=(),
        expected_dialogues=(ExpectedDialogue(segment_id='seg_002', speaker='米洛', text='北塔来电，请核对第二组坐标。'),),
        character_hints={'米洛': ''},
        prop_hints={},
    )
    skill_direct_json = {
        'episodeId': '1',
        'title': '北塔来电',
        'overview': '米洛提醒大家核对坐标。',
        'assets': [
            _llm_asset('scene_01', 'scene', '场 1-1 校准室', baseStateLabel='基础场景', anchor='圆形校准室'),
            _llm_asset('char_01', 'character', '米洛', baseStateLabel='灰色防风衣态', anchor='35岁观测员'),
            _llm_asset(
                'char_02', 'character', '蓝衣志愿者们', isEnsemble=True, baseStateLabel='统一蓝色制服态',
                anchor='统一蓝制服志愿者',
            ),
            _llm_asset(
                'prop_01', 'prop', '蓝色星图', isPlotCritical=True, anchor='蓝色星图，后段被铅笔标满数字',
                stateVariants={'initial': '空白星图平铺在台面', 'filled': '星图布满坐标'},
            ),
        ],
        'l3Segments': [
            _segment(
                '1-1-seg1', '1-1', '场 1-1 校准室', function='钩子', event='志愿者们核对坐标，米洛提醒。',
                emotionCurve='平静→好奇', budgetSec=9, segmentIds=['seg_001', 'seg_002'],
            ),
        ],
        'scenes': [
            {
                'sceneId': '1-1',
                'title': '场 1-1 校准室',
                'clips': [
                    {
                        'clipId': '1-1-clip1',
                        'sceneBlocking': (
                            '@校准室-基础场景；夜空星光明亮；空间结构：北侧投影幕与中央圆台；统一光色：白光与蓝色投影交织。\n'
                            '人物落位：@蓝衣志愿者们-统一蓝色制服态位于圆台右侧（画内中景），@米洛-灰色防风衣态站在投影幕前（画内后景），面向圆台'
                            '；关键道具：@蓝色星图-完好初态（空白星图平铺在台面）。'
                        ),
                        'audioDirection': '禁 BGM、禁字幕；投影仪低鸣与翻纸声；人声质感：米洛（平静沉稳）。',
                        'shots': [
                            {
                                'number': '1-1-01',
                                'segmentId': '1-1-seg1',
                                'durationMs': 4000,
                                'tensionIntensity': 6,
                                'segmentIds': ['seg_001'],
                                'shotSizeAndAngle': '远景→中景·高机位斜俯',
                                'cameraMove': '自天窗斜向下摇推入圆台',
                                'subjectRefs': [{'assetKey': '@char_02'}],
                                'environmentRef': {'assetKey': '@scene_01'},
                                'propStateRefs': [{'assetKey': '@prop_01', 'stateKey': 'initial'}],
                                'firstFrame': '@char_02 位于 @scene_01 圆台一侧',
                                'shotProse': '星光透过天窗，@char_02 在 @scene_01 圆台展开 @prop_01 开始核对坐标',
                            },
                            {
                                'number': '1-1-02',
                                'segmentId': '1-1-seg1',
                                'durationMs': 5000,
                                'tensionIntensity': 8,
                                'segmentIds': ['seg_002'],
                                'shotSizeAndAngle': '近景·低角度仰拍',
                                'cameraMove': '固定',
                                'subjectRefs': [{'assetKey': '@char_01'}],
                                'environmentRef': {'assetKey': '@scene_01'},
                                'firstFrame': '@char_01 在投影幕前',
                                'shotProse': '@char_01 站在投影幕前抬头提醒众人',
                                'dialogueSpec': {
                                    'speakerRef': '@char_01', 'emotionTone': '平静',
                                    'deliveryMode': 'on_screen', 'line': '北塔来电，请核对第二组坐标。',
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }
    sb_direct, _, diag_issues = _compile_llm_storyboard_with_diagnostics(
        json.dumps(skill_direct_json, ensure_ascii=False),
        zh_plan,
        explicit_title='北塔来电',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='urban-realistic'),
    )
    assert diag_issues == []
    clips_d = plan_capability_clips(
        sb_direct,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    assert len(clips_d) == 1
    comp_d = compile_clip_prompts(sb_direct, clips_d[0], locale='zh-CN')
    assert comp_d.l2Block.startswith('【场景与落位】@校准室-基础场景；夜空星光明亮')
    assert '标满数字' not in comp_d.l2Block
    assert '禁 BGM、禁字幕；投影仪低鸣与翻纸声' in comp_d.l5RulesBlock
    assert lint_clean_room_prompt_leaks(comp_d.videoPrompt) == ()

    no_direct_shots = tuple(sh.model_copy(update={'clipSceneBlocking': None, 'clipAudioDirection': None}) for sh in sb_direct.scenes[0].shots)
    sb_fallback = sb_direct.model_copy(update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': no_direct_shots}),)})
    clips_fb = plan_capability_clips(
        sb_fallback,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    comp_fb = compile_clip_prompts(sb_fallback, clips_fb[0], locale='zh-CN')
    assert '空白星图平铺在台面' in comp_fb.l2Block
    assert '标满数字' not in comp_fb.l2Block

    dup_shot = sb_direct.scenes[0].shots[1].model_copy(update={'number': '1-1-03', 'shotKey': 's01_sh003'})
    sb_dup = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (*sb_direct.scenes[0].shots, dup_shot)}),)}
    )
    l5_dup = run_l5_gate_checklist(sb_dup, locale='zh-CN')
    assert any(it.code == 'l5_duplicate_staged_dialogue' for it in l5_dup.items)
    l5_clean = run_l5_gate_checklist(sb_direct, locale='zh-CN')
    assert not any(it.code == 'l5_duplicate_staged_dialogue' for it in l5_clean.items)

    from opendirector.domain.creation.drama_registry import resolve_entity_state_tag
    from opendirector.domain.creation.drama_prompt_compiler import _trim_at_clause_boundary
    en_dome = _asset('scene_01', 'scene', 'North Tower Dome', baseStateLabel='North Tower Dome Under Soft Moonlight')
    en_iris = _asset('char_01', 'character', 'Dr. Iris Ash', baseStateLabel='Blue Cotton Vest with Silver Compass on Belt')
    dome_tag, _, _ = resolve_entity_state_tag(en_dome, shot_id='1-1-01', scene_id='1-1', locale='en-US')
    iris_tag, _, _ = resolve_entity_state_tag(en_iris, shot_id='1-1-01', scene_id='1-1', locale='en-US')
    assert dome_tag == '@North Tower Dome-Under-Soft-Moonlight'
    assert not iris_tag.endswith('-wit') and not iris_tag.endswith('-with')
    trimmed_note = _trim_at_clause_boundary('Camera fully focused and aligned beneath an open skylight', 48)
    assert not trimmed_note.endswith(' an') and not trimmed_note.endswith(' beneath')

    from opendirector.domain.creation.storyboard import auto_optimize_storyboard_timing
    long_3beat = '星轨？我记得，上次校准设备的时候，我们也在两张星空照片中发现了同一颗星星留下的亮线。这回拍到的星星有两颗，我们，需要分别标记它们。'
    mono_sh = _shot(
        '1-1-01', 14000, '独白', doc_id, 'L1', firstFrame='@char_01 用手指沿着星轨描了一遍',
        actionAndLanding='@char_01 视线移向投影幕', shotProse='@char_01 用手指沿着星轨描了一遍，随后视线移向投影幕',
        characterKeys=('char_01', 'char_02'), sceneKey='scene_01', speakerKey='char_01',
        speech=ShotDialogueSpec(speakerRef='@char_01', line=long_3beat), subjectRefs=(_ref('@char_01'),),
        counterpartRefs=('@char_02',),
    )
    mono_sb = _one_scene(
        '独白测试', '场 1-1 校准室', scene_id='1-1',
        overview='核验三段拆分不克隆画面文案',
        assets=sb_direct.assets,
        shots=(mono_sh,),
    )
    opt_mono, _ = auto_optimize_storyboard_timing(mono_sb, max_clip_duration_ms=15000)
    assert len(opt_mono.scenes[0].shots) >= 3
    assert '用手指沿着星轨描了一遍' not in (opt_mono.scenes[0].shots[2].shotProse or '')
    assert '用手指沿着星轨描了一遍' not in (opt_mono.scenes[0].shots[2].firstFrame or '')

    silent_with_bleed = sb_direct.scenes[0].shots[0].model_copy(
        update={'clipAudioDirection': '禁 BGM、禁字幕；投影仪低鸣；人声质感：米洛（平静沉稳）。'}
    )
    sb_silent = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (silent_with_bleed,)}),)}
    )
    comp_silent = compile_clip_prompts(
        sb_silent,
        plan_capability_clips(sb_silent, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='zh-CN',
    )
    assert '人声质感' not in comp_silent.l5RulesBlock and '投影仪低鸣' in comp_silent.l5RulesBlock

    cjk_prop_dangling = _asset('prop_09', 'prop', '手绘星图', stateVariants={'clipped': '被图夹同时夹住顶与底两端，边角翘起'})
    dangling_tag, _, _ = resolve_entity_state_tag(
        cjk_prop_dangling, shot_id='1-1-09', scene_id='1-1', explicit_key='clipped', locale='zh-CN'
    )
    assert not dangling_tag.endswith('与态') and dangling_tag.endswith('态')

    speaking_with_bleed = sb_direct.scenes[0].shots[1].model_copy(
        update={
            'clipSceneBlocking': sb_direct.scenes[0].shots[0].clipSceneBlocking,
            'clipAudioDirection': '禁 BGM、禁字幕；纸张轻响；人声质感：米洛（平静沉稳）、蓝衣志愿者们（喧哗大喊）。',
        }
    )
    sb_bleed = sb_direct.model_copy(
        update={'scenes': (sb_direct.scenes[0].model_copy(update={'shots': (speaking_with_bleed,)}),)}
    )
    comp_bleed = compile_clip_prompts(
        sb_bleed,
        plan_capability_clips(sb_bleed, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='zh-CN',
    )
    assert '米洛' in comp_bleed.l5RulesBlock and '蓝衣志愿者们' not in comp_bleed.l5RulesBlock

    over_budget_json = json.loads(json.dumps(skill_direct_json, ensure_ascii=False))
    over_budget_json['scenes'][0]['clips'][0]['shots'][0]['durationMs'] = 8000
    over_budget_json['scenes'][0]['clips'][0]['shots'][1]['durationMs'] = 8000
    sb_fitted, _, _ = _compile_llm_storyboard_with_diagnostics(
        json.dumps(over_budget_json, ensure_ascii=False),
        zh_plan,
        explicit_title='北塔来电',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='urban-realistic', maxClipDurationMs=15000),
    )
    fitted_clips = plan_capability_clips(
        sb_fitted,
        VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000, maxReferenceImages=6, directReferenceVideo=True),
    )
    assert len(fitted_clips) == 1 and fitted_clips[0].durationMs <= 15000

    en_speaking_none = _shot(
        '1-1-01', 4000, 'Shout', doc_id, 'L1', shotProse='Dr. Iris Ash calls out across the dome.',
        characterKeys=('char_01',), sceneKey='scene_01', speakerKey='char_01',
        speech=ShotDialogueSpec(
            speakerRef='@char_01', emotionTone='urgent, breathless', line='Start the star tracker!',
        ),
        clipSceneBlocking=(
            '@North Tower Dome-Under-Soft-Moonlight; moonlight falls across the lens.\n'
            'Cast blocking: @Dr. Iris Ash-Blue-Cotton-Vest.'
        ),
        clipAudioDirection='No BGM, no burned-in subtitles; motor hum, vocal texture: none.',
    )
    sb_en_none = _one_scene(
        'First Starlight', 'Scene 1-1 Dome', scene_id='1-1',
        overview='Check vocal texture none repair',
        assets=(en_dome, en_iris),
        shots=(en_speaking_none,),
    )
    comp_en_none = compile_clip_prompts(
        sb_en_none,
        plan_capability_clips(sb_en_none, VideoCapabilityProfile(minDurationMs=4000, maxDurationMs=15000))[0],
        locale='en-US',
    )
    assert 'vocal texture: none' not in comp_en_none.l5RulesBlock.lower()
    assert 'Dr. Iris Ash' in comp_en_none.l5RulesBlock


def test_animation_placement_keeps_motion_out_of_the_first_frame(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    draft = service.draft_from_script(
        pid, text='场 1-1 轨道舱\n△ 舱门紧闭，随后滑开。',
        style=DramaStyleSpec(stylePreset='animation', minClipDurationMs=3000, maxClipDurationMs=5000),
        parse_mode='rule', session=session,
    )
    plan = Storyboard.model_validate(draft['storyboard'])
    scene = plan.scenes[0]
    shot = scene.shots[0].model_copy(update={
        'firstFrame': '舱门紧闭', 'visualPrompt': '舱门紧闭', 'actionAndLanding': '舱门滑开',
        'shotProse': '舱门随后滑开，光束横穿。', 'clipSceneBlocking': '舱门紧闭，随后滑开。',
        'beatGroupId': 'clip-1', 'clipAudioDirection': '锁扣声',
    })
    plan = plan.model_copy(update={'scenes': (scene.model_copy(update={'shots': (shot,)}),)})
    _, preview = service.preview_storyboard(pid, plan, mode='workbench_workflow')
    receipt, _ = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode='workbench_workflow',
        storyboard=plan, session=session,
    )
    snapshot = store.snapshot(pid)
    assert receipt.status == 'applied' and not snapshot.jobs
    image = next(s.prompt for s in snapshot.generationSpecs if s.kind == 'image' and '舱门紧闭' in s.prompt)
    assert '动画' in image and all(word not in image for word in ('滑开', '光束', '锁扣声', '实拍'))
    video = next(s for s in snapshot.generationSpecs if s.kind == 'video')
    assert video.parameters.videoMode == 'first_frame'
    assert all(word in video.prompt for word in ('滑开', '光束', '锁扣声'))


@pytest.mark.parametrize('mode', ['workbench_workflow', 'progressive_workflow'])
def test_character_anchor_generation_keeps_the_ensemble_uniform(tmp_path, mode):
    store, pid, session = make_project_case(tmp_path)
    asset = _import_project_file(store, pid, session, 'scene.txt', b'The crew crosses the deck.')
    uniform = 'Ordinary unarmed deck uniforms, canvas shoes.'
    board = Storyboard(
        title='Arrival', overview='A quiet morning',
        assets=(_asset('crew', 'character', 'Crew', description='Three dock workers.', isEnsemble=True, baseOutfit=uniform),),
        scenes=(Scene(title='Pier', shots=(_shot('1-1-01', 4000, 'The crew crosses the deck.', asset.id, 'L1', characterKeys=('crew',)),)),),
    )
    batch, _ = prepare_storyboard(store.snapshot(pid), board, mode=mode)
    images = [op.payload.spec.prompt for op in batch.payload.operations
              if op.type == 'canvas.createGeneration' and 'drama-role:character-anchor' in op.payload.item.tags]
    assert len(images) == 1 and images[0].count(uniform) == 1
    assert 'Three dock workers. Ordinary unarmed' in images[0] and '；' not in images[0]


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='requires local FFmpeg')
@pytest.mark.parametrize('changed', ['edit', 'timeline', 'placeholder', 'output', 'after_import'])
def test_final_cut_rejects_edits_during_render(tmp_path, monkeypatch, changed):
    from opendirector.application.creation import drama_timeline_projection as timeline
    from test_creation_timeline_render import prepared

    store, pid, session = make_project_case(tmp_path)
    _, _, versions, payload = prepared((store, pid, session))
    if changed == 'output':
        receipt = send(store, pid, 'timeline.publishRender', session=session, versions=versions, **payload)
    else:
        receipt = send(store, pid, 'canvas.show', session=session, item=dict(
            id=uuid4(), projectId=pid, kind='video', tags=['drama-role:final-cut-placeholder'],
            binding=dict(role='empty'),
        ))
    assert receipt.status == 'applied', receipt
    before = store.snapshot(pid)
    doc = before.editorDocuments[0]
    item, target = before.canvasItems
    sync = dict(timelineItemId=item.id, timelineEditorId=doc.id, timelineRevision=doc.revision, visualClipCount=1)
    monkeypatch.setattr(timeline, 'sync_drama_timeline', lambda *args, **kwargs: sync)
    service = CreationStoryboardService(store)
    owner, action = (service.assets, 'register') if changed == 'after_import' else (timeline, '_ffmpeg_run')
    run = getattr(owner, action)
    edited = []

    def render_and_edit(*args, **kwargs):
        value = run(*args, **kwargs)
        if changed in {'edit', 'after_import'}:
            edit = doc.model_dump(mode='json')
            edit['data']['tracks'][0]['clips'][0].update(inPoint=1, outPoint=3, speed=1)
            result = send(store, pid, 'editor.save', session=session, document=edit,
                          versions=[ver('editor_document', doc)])
        else:
            node = item if changed == 'timeline' else target
            result = send(store, pid, 'canvas.update', session=session, itemId=node.id, title='Updated',
                          versions=[ver('canvas_item', node)])
        assert result.status == 'applied', result
        edited.append(store.snapshot(pid))
        return value

    monkeypatch.setattr(owner, action, render_and_edit)
    with pytest.raises(ProjectError) as caught:
        service.render_drama_final_cut(pid, session=session)
    assert (caught.value.status, caught.value.code) == (409, 'revision_conflict')
    after = store.snapshot(pid)
    assert after.canvasItems == edited[0].canvasItems
    assert after.editorDocuments == edited[0].editorDocuments
    assert timeline.timeline_duration(after.editorDocuments[0].data) == timeline.timeline_duration(doc.data)
    assert after.assets == edited[0].assets


def test_render_error_names_only_the_missing_executable_in_both_locales(monkeypatch):
    from opendirector.application.creation import drama_timeline_projection as timeline
    from opendirector.domain.creation.contract_messages import contract_message

    monkeypatch.setattr(timeline.shutil, 'which', lambda name: None if name == 'ffprobe' else name)
    with pytest.raises(ProjectError) as caught:
        timeline.render_drama_final_cut(None, uuid4())
    error = caught.value
    assert error.code == 'storyboard_render_ffmpeg_missing'
    for locale in ('zh-CN', 'en-US'):
        message = contract_message(error.code, locale, str(error))
        assert 'ffprobe' in message and 'ffmpeg' not in message


def test_progressive_video_materializes_only_the_clip_reference_budget_and_persists_edges(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script = _import_project_file(store, pid, session, 'flight.txt', b'A kite and a compass.')
    configs, _ = _save_mock_configs(store.local.repository)
    video = configs.save(
        'video', 'https://ws-fixture.cn-beijing.maas.aliyuncs.com/api/v1', 'happywan', 'disabled',
        protocol='happywan_video', connection_type='api', capability_auto_check=False,
    )
    common = dict(sources=(Citation(assetId=script.id, locator='L1'),), characterKeys=('crew',), sceneKey='pier')
    plan = _one_scene(
        '风起', '码头', scene_id='1-1',
        overview='海边，船员们等待风向改变。',
        style=DramaStyleSpec(videoModelConfigId=UUID(video['id']), maxReferenceImages=3),
        assets=(
            _asset('crew', 'character', '船员们', isEnsemble=True, description='三名年轻水手。', baseOutfit='蓝色棉布衫。'),
            _asset('pier', 'scene', '码头', anchor='青石堤岸。'),
            _asset('prop_1', 'prop', '风筝', isPlotCritical=True, anchor='红色菱形。'),
            _asset('prop_10', 'prop', '罗盘', isPlotCritical=True, anchor='黄铜外壳。'),
            _asset('bell', 'prop', '铜铃', isPlotCritical=True),
            _asset('bag', 'prop', '布袋'),
        ),
        shots=(
            Shot(number='1-1-01', text='迎风', durationMs=3000, beatGroupId='a',
                 clipAudioDirection='远处传来@bell的响声。', **common),
            Shot(number='1-1-02', text='举起', durationMs=3000, beatGroupId='a',
                 propTransitions=({'assetKey': '@prop_1', 'location': 'held', 'holderRef': '@crew'},), **common),
            Shot(number='1-1-03', text='指向', durationMs=5000, beatGroupId='b',
                 propKeys=('bag',), shotProse='@prop_10的指针慢慢转动。', **common),
        ),
    )
    svc = CreationStoryboardService(store, configs=configs)
    mode = 'progressive_workflow'
    restricted = plan.model_copy(update={'style': plan.style.model_copy(update={'maxReferenceImages': 1})})
    _, one = svc.preview_storyboard(pid, restricted, mode=mode)
    assert all(c['attachedReferenceKeys'] == ['crew'] for c in one['clipPlans'])
    assert [a['key'] for a in one['assets']] == ['crew']
    assert [a['assetKey'] for a in one['anchorReconciliation']['missingAnchors']] == ['crew']
    _, preview = svc.preview_storyboard(pid, plan, mode=mode)
    assert [c['attachedReferenceKeys'] for c in preview['clipPlans']] == [
        ['crew', 'pier', 'prop_1'], ['crew', 'pier', 'prop_10'],
    ]
    assert preview['clipPlans'][1]['droppedReferenceKeys'] == ['bag']
    expected = {'crew', 'pier', 'prop_1', 'prop_10'}
    assert {a['key'] for a in preview['assets']} == expected
    assert {a['assetKey'] for a in preview['anchorReconciliation']['missingAnchors']} == expected
    receipt, result = svc.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode=mode, storyboard=plan, session=session,
    )
    assert receipt.status == 'applied'
    snapshot = store.snapshot(pid)
    assert not snapshot.jobs
    items = {item.id: item for item in snapshot.canvasItems}
    specs = {spec.id: spec for spec in snapshot.generationSpecs}
    refs = {UUID(a['referenceItemId']): a['key'] for a in result['assetPlacements']}
    for item_id in refs:
        prompt = specs[items[item_id].binding.objectRef.id].prompt
        assert '。；' not in prompt
    for shot, clip in zip(result['shotPlacements'], preview['clipPlans'], strict=True):
        spec = specs[items[UUID(shot['videoItemId'])].binding.objectRef.id]
        attached = sorted((r for r in snapshot.references if r.active and r.targetSpecId == spec.id),
                          key=lambda r: r.order)
        assert [refs[r.source.id] for r in attached] == clip['attachedReferenceKeys']
        assert all(r.role == 'reference' for r in attached)
        assert spec.parameters.videoMode == 'reference' and spec.parameters.generateAudio
        blocking = spec.prompt.split('【镜头序列】', 1)[0]
        for prop, name in (('prop_1', '风筝'), ('prop_10', '罗盘')):
            assert (f'@{name}' in blocking) == (prop in clip['attachedReferenceKeys'])


def test_expansion_uses_the_packed_clip_duration_and_shot_range(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    draft = service.draft_from_script(
        pid, text='## Scene 1 Shore\nJo: Look!\nSam: A kite!\n',
        style=DramaStyleSpec(minClipDurationMs=4000, maxClipDurationMs=15000),
        parse_mode='rule', session=session, locale='en-US',
    )
    plan = Storyboard.model_validate(draft['storyboard'])
    _, preview = service.preview_storyboard(pid, plan, mode='progressive_workflow', locale='en-US')
    clip, = preview['clipPlans']
    assert len(clip['subShotNumbers']) == 2
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode='progressive_workflow',
        storyboard=plan, session=session, locale='en-US',
    )
    assert receipt.status == 'applied'
    service.expand_workflow_shots(pid, workflow_id=extra['workflowId'], session=session, locale='en-US')
    snapshot = store.snapshot(pid)
    video, = (item for item in snapshot.canvasItems if 'drama-role:shot-video' in item.tags)
    assert clip['clipLabel'] in video.title
    assert video.title.endswith(f"{clip['durationMs'] / 1000:g} s")
    assert not snapshot.jobs

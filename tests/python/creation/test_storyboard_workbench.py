"""End-to-end verification for short-drama storyboard contracts, CreationStoryboardService, HTTP routes, CLI, and built-in Agent tools."""
import asyncio
import json
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4, uuid5

import httpx
import pytest
from docx_fixture import docx_bytes
from drama_fixtures import (
    import_project_file,
    local_model,
    make_asset,
    make_shot,
    one_scene,
    png_bytes,
    save_mock_configs,
    sheet_bytes,
    state_ref,
)
from fastapi.testclient import TestClient
from opendirector import cli
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools, tools as agent_tool_schemas
from opendirector.application.creation.creation_canvas import asset_ref, current_asset
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_storyboard import CreationStoryboardService
from opendirector.domain.creation.assets import AssetRef
from opendirector.domain.creation.base import CanvasItemVersion, Point, digest
from opendirector.domain.creation.canvas import EditorBinding, EditorRef, SubjectCanvasItem
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.drama_canvas_projector import (
    _adapt_video_parameters,
    confirmed_storyboard,
    resolve_default_video_resolution,
    resolve_video_shot_frame_binding,
    storyboard_diff,
    storyboard_placement_mode,
)
from opendirector.domain.creation.drama_diagnostics import (
    run_l5_gate_checklist,
    verify_draft_artifact_readback,
    verify_place_artifact_readback,
)
from opendirector.domain.creation.drama_script import ShotDialogueSpec
from opendirector.domain.creation.editors import SubjectData, SubjectDocument
from opendirector.domain.creation.generation import PinnedReference
from opendirector.domain.creation.storyboard import (
    Citation,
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
from typer.testing import CliRunner

pytestmark = pytest.mark.cpu


class _ImageProvider:
    def validate(self, kind, config):
        assert kind == 'image'

    async def generate(self, config, task, submitted, **kwargs):
        assert config['kind'] == 'image'
        return 'png', png_bytes('teal')


async def _generate_anchor(store, configs, pid, session, item):
    runner = CreationGeneration(store, configs, _ImageProvider())
    spec = next(s for s in store.snapshot(pid).generationSpecs if s.id == item.binding.objectRef.id)
    command = parse_command(dict(
        commandId=uuid4(), projectId=pid, type='generation.submit',
        expectedVersions=[ver('generation_spec', spec), ver('canvas_item', item)],
        payload=dict(specId=spec.id, expectedSpecRevision=spec.revision, originItemId=item.id),
    ))
    try:
        receipt = await runner.execute(command, session=session)
        assert receipt.status == 'accepted', receipt
        job_id, = receipt.jobIds
        job = await runner.wait_for_job(pid, job_id)
        assert job.status == 'succeeded' and job.adopted
    finally:
        await runner.close()


def _route_cli(monkeypatch, client, session=None):
    request_log = []
    original_client = httpx.Client

    def forward(req):
        request_log.append((req.method, req.url.path))
        res = client.request(req.method, req.url.path, headers=dict(req.headers), content=req.read())
        return httpx.Response(res.status_code, headers=res.headers, content=res.content)

    monkeypatch.setenv('OPENDIRECTOR_API_URL', 'http://testserver')
    for key in ('OPENDIRECTOR_SESSION', 'OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_AGENT_HOST'):
        monkeypatch.delenv(key, raising=False)
    if session:
        monkeypatch.setenv('OPENDIRECTOR_SESSION', session)
    monkeypatch.setattr(cli.httpx, 'Client', lambda **kw: original_client(**kw, transport=httpx.MockTransport(forward)))
    return CliRunner(), request_log


def _router_model(configs, kind, model, token, **options):
    return configs.save(kind, 'https://openrouter.ai/api/v1', model, token, protocol='openrouter',
                        connection_type='api', capability_auto_check=False, **options)


def _availability(**by_status):
    availability = Mock()
    availability.list.return_value = {
        'models': [{'configId': str(key), 'status': status} for status, keys in by_status.items() for key in keys],
    }
    return availability


def test_text_only_backward_compatibility_and_timing_warnings(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script_asset = import_project_file(
        store, pid, session, 'ep01.md',
        '# 雨夜重逢\n第一场 天台\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？\n'.encode('utf-8'),
    )
    service = CreationStoryboardService(store)

    legacy_plan = one_scene(
        '雨夜重逢', '第一场 天台',
        overview='天台对峙开场。',
        shots=(
            make_shot(
                '01', 2000,
                '画面：雨水顺着伞骨滑落\n林晚：你以为把真相藏在旧怀表里，我这一辈子就永远查不到当年那场大火的幕后黑手了吗？',
                script_asset.id, 'L3',
            ),
            make_shot(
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
    docx_asset = import_project_file(store, pid, session, 'deep_sea.docx', docx_bytes(docx_xml))
    draft_docx = service.draft_from_script(pid, asset_id=docx_asset.id, session=session)
    sb_docx = Storyboard.model_validate(draft_docx['storyboard'])
    assert sb_docx.title == '深海回响'
    yelan = next(a for a in sb_docx.assets if a.kind == 'character' and a.name == '叶澜')
    assert '深潜工程师' in yelan.description
    assert sb_docx.scenes[0].title == '第一场 潜艇舱室'
    assert sb_docx.scenes[0].shots[0].speakerKey == yelan.key

    xlsx_bytes = sheet_bytes(
        ('场次', '镜号', '时长', '景别', '画面', '角色', '台词', '道具'),
        (
            '第一场 宴会厅', 'S01', '1s', '特写', '沈知意举起香槟杯冷笑', '沈知意',
            '沈知意：各位今晚喝的这杯庆功酒，怕是用城南三百户拆迁户的血汗换来的吧！', '水晶香槟杯',
        ),
        ('合计', None, '1s'),
    )
    xlsx_asset = import_project_file(store, pid, session, 'shots.xlsx', xlsx_bytes)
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
    a_shots = import_project_file(store, pid, session, 'scene1.csv', csv_shots)
    a_sfx = import_project_file(store, pid, session, 'sfx.csv', csv_sfx)
    draft_csv = service.draft_from_script(pid, asset_ids=(a_shots.id, a_sfx.id), session=session)
    sb_csv = Storyboard.model_validate(draft_csv['storyboard'])
    merged_shot = sb_csv.scenes[0].shots[0]
    assert merged_shot.soundCue == '电流滋滋声与脚步回声'
    assert {c.assetId for c in merged_shot.sources} == {a_shots.id, a_sfx.id}


def test_workbench_workflow_places_drafts_and_references_with_zero_media_jobs(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = save_mock_configs(store.local.repository)
    service = CreationStoryboardService(store)

    script_asset = import_project_file(
        store, pid, session, 'drama.md', '第一场 雨夜天台\n林晚：怀表还在你手里。\n顾深：一直都在。\n'.encode('utf-8'),
    )
    existing_char_img = import_project_file(store, pid, session, 'gushen_ref.png', png_bytes('darkred'), expected_kind='image')

    plan = one_scene(
        '时间怀表', '第一场 雨夜天台',
        overview='双人天台对手戏。',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='cinematic-noir', stylePrompt='电影级冷调雨夜光影，高对比度胶片质感',
            imageModelConfigId=model_ids['image'], videoModelConfigId=model_ids['video'],
            speechModelConfigId=model_ids['audio'],
        ),
        assets=(
            make_asset(
                'char_linwan', 'character', '林晚', description='25岁女侦探，黑色风衣，短发利落', preset='three-view',
                defaultVoiceName='female-calm',
            ),
            make_asset(
                'char_gushen', 'character', '顾深', description='28岁钟表师，深灰西装，金丝眼镜',
                existingAsset=asset_ref(existing_char_img), preset='three-view', defaultVoiceName='male-deep',
            ),
            make_asset('scene_rooftop', 'scene', '雨夜天台', description='城市霓虹远景，积水地面倒映冷光'),
            make_asset('prop_watch', 'prop', '青铜怀表', description='表盖刻有蔷薇纹样的旧怀表'),
        ),
        shots=(
            make_shot(
                '01', 4000, '画面：林晚撑伞站在天台边缘，拿出青铜怀表。\n林晚：怀表还在你手里。', script_asset.id, 'L2',
                shotKey='s01_sh001', characterKeys=('char_linwan',), sceneKey='scene_rooftop',
                propKeys=('prop_watch',), visualPrompt='中近景，林晚撑黑伞站在天台边缘，低头看向青铜怀表',
                motionPrompt='镜头缓慢推近，雨丝飘落，林晚抬头直视前方', speakerKey='char_linwan',
                dialogue='怀表还在你手里。', soundCue='雨声与远处雷鸣',
            ),
            make_shot(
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


def test_workbench_beat_group_shares_visuals_but_keeps_each_script_and_voice(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import ShotDialogueSpec

    store, pid, session = make_project_case(tmp_path)
    configs, ids = save_mock_configs(store.local.repository)
    video = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-fixture')
    service = CreationStoryboardService(store, configs)
    source = import_project_file(store, pid, session, 'duet.md', b'Jo: Ready?\nLee: Go!\nThe boat departs.')
    shots = (
        make_shot(
            '01', 4000, 'Jo waves.', source.id, 'L1', shotKey='ready', characterKeys=('jo',),
            shotSizeAndAngle='Close-up', dominantSubjectKey='jo', beatGroupId='dialogue',
            speakerKey='jo', dialogue='Ready?',
        ),
        make_shot(
            '02', 5000, 'Jo nods.', source.id, 'L2', shotKey='go', characterKeys=('jo', 'lee'),
            shotSizeAndAngle='Medium close-up', dominantSubjectKey='jo', beatGroupId='dialogue',
            speakerKey='lee', speech=ShotDialogueSpec(speakerRef='@lee', deliveryMode='off_screen', line='Go!'),
        ),
        make_shot('03', 6000, 'The boat departs.', source.id, 'L3', shotKey='exit', beatGroupId='departure',
                  clipSceneBlocking='The boat is at the pier.', shotSizeAndAngle='Wide shot'),
    )
    plan = one_scene(
        'Departure', 'Pier', shots=shots, overview='Two sailors leave.',
        assets=(make_asset('jo', 'character', 'Jo'), make_asset('lee', 'character', 'Lee')),
        style=DramaStyleSpec(imageModelConfigId=ids['image'], videoModelConfigId=UUID(video['id']),
                             speechModelConfigId=ids['audio']),
    )
    mode = 'workbench_workflow'
    ungrouped = tuple(sh.model_copy(update={'beatGroupId': None}) for sh in shots)
    separate = plan.model_copy(update={'scenes': (plan.scenes[0].model_copy(update={'shots': ungrouped}),)})
    _, single = service.preview_storyboard(pid, separate, mode=mode)
    assert single['packedClipCount'] == 3
    assert any(i['code'] == 'l5_cross_clip_jump_cut' and i['severity'] == 'blocker' for i in single['l5Checklist']['items'])

    _, preview = service.preview_storyboard(pid, plan, mode=mode)
    assert [c['subShotKeys'] for c in preview['clipPlans']] == [['ready', 'go'], ['exit']]
    assert not any(i['code'] == 'l5_cross_clip_jump_cut' for i in preview['l5Checklist']['items'])
    assert preview['plannedNodes']['videoDraftCount'] == preview['plannedNodes']['audioDraftCount'] == 2
    _, selected = service.preview_storyboard(pid, plan, mode=mode, shot=2)
    assert selected['version'] == preview['version']
    assert selected['id'] == preview['shots'][1]['textItemId']
    assert selected['shot']['shotKey'] == 'go'
    version = UUID(preview['version'])
    request = dict(confirmed_version=version, mode=mode, storyboard=plan, session=session)
    receipt, result = service.place_storyboard(pid, **request)
    assert receipt.status == 'applied' and result['readbackVerification']['passed']
    first, second, last = result['shotPlacements']
    assert [row['shotKey'] for row in result['shotPlacements']] == [shot.shotKey for shot in shots]
    assert first['imageItemId'] == second['imageItemId'] != last['imageItemId']
    assert first['videoItemId'] == second['videoItemId'] != last['videoItemId']
    assert first['textItemId'] != second['textItemId'] == selected['id']
    assert first['audioItemId'] != second['audioItemId'] and last['audioItemId'] is None

    snap = store.snapshot(pid)
    assert not snap.jobs
    items = {str(i.id): i for i in snap.canvasItems}
    specs = {s.id: s for s in snap.generationSpecs}
    subjects = {a['key']: a for a in result['assetPlacements']}
    shared = specs[items[first['videoItemId']].binding.objectRef.id]
    assert shared.parameters.durationSeconds == 9
    for row, placement in zip(shots[:2], (first, second), strict=True):
        assert placement['durationMs'] == row.durationMs
        assert shared.prompt.count(row.dialogue) == 1
        text = items[placement['textItemId']].binding.manualText
        assert row.text in text and row.dialogue in text and row.sources[0].locator in text
        subject = subjects[row.speakerKey]
        assert subject['name'] in text
        audio = specs[items[placement['audioItemId']].binding.objectRef.id]
        assert audio.prompt == row.dialogue and str(audio.parameters.speechSubjectId) == subject['subjectItemId']

    reopened = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path)))
    assert reopened.place_storyboard(pid, **request) == (receipt, result)
    revision = StoryboardRevision(changes=(ShotChange(itemId=UUID(selected['id']), text='Lee: Wait!'),))
    change, = reopened.diff_storyboard(pid, version=version, mode=mode, revision=revision)['changes']
    assert change['itemId'] == second['textItemId'] and change['status'] == 'review'
    assert store.snapshot(pid) == snap


def test_mixed_draft_sources_rejected_before_registration_or_model_selection(tmp_path, monkeypatch):
    store, pid, session = make_project_case(tmp_path)
    aid = str(import_project_file(store, pid, session, 'scene.txt', b'The tide rises.').id)
    client = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
    before = store.snapshot(pid)
    for suffix, source, lang, phrase in (('', {'assetId': aid}, 'en-US', 'one script source'),
                                         ('/stream', {'assetIds': [aid]}, 'zh-CN', '一种剧本来源')):
        res = client.post(f'/api/creation/projects/{pid}/storyboard/draft{suffix}', headers={'Accept-Language': lang},
                          json={**source, 'text': 'The tide falls.', 'parseMode': 'llm'})
        assert res.status_code == 422 and res.json()['code'] == 'storyboard_source_conflict'
        assert phrase in res.json()['detail']
    runner, requests = _route_cli(monkeypatch, client, session)
    args = ['--project', str(pid), 'canvas', 'storyboard-draft', '--asset-id', aid, '--file', '-']
    result = runner.invoke(cli.app, args, input='The tide falls.')
    assert isinstance(result.exception, ProjectError) and result.exception.code == 'storyboard_source_conflict'
    assert not requests and store.snapshot(pid) == before


def test_http_routes_cli_and_builtin_agent_tools_equivalence(tmp_path, monkeypatch):
    store, pid, session = make_project_case(tmp_path)
    local = store.local
    img_asset = import_project_file(store, pid, session, 'frame01.png', png_bytes('coral'), expected_kind='image')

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

    cli_runner, _ = _route_cli(monkeypatch, client, session)
    cli_draft = cli_runner.invoke(
        cli.app,
        ['--project', str(pid), 'canvas', 'storyboard-draft', '--asset-id', draft_body['sourceAssetId']],
    )
    assert cli_draft.exit_code == 0, cli_draft.output
    assert json.loads(cli_draft.output)['sourceAssetId'] == draft_body['sourceAssetId']

    registered_names = {entry['function']['name'] for entry in agent_tool_schemas()}
    assert {
        'storyboard_draft',
        'storyboard_preview',
        'storyboard_place',
        'storyboard_diff',
        'storyboard_rebreak_segment',
    } <= registered_names

    with local.transaction() as db:
        proj_dir, _, _ = store._load(db, pid)
    agent_tools = AgentTools(store, None, ModelConfigs(tmp_path))

    planning_ctx = RunContext(
        runtime='default', project_id=pid, turn_id=uuid4(), session=session, directory=proj_dir,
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
    plan = ro_draft.value['storyboard']
    rebreak = {'storyboard': plan, 'segmentId': plan['l3Segments'][0]['id']}
    gated = asyncio.run(planning_gw.call('c2', 'storyboard_rebreak_segment', rebreak | {'parseMode': 'llm'}))
    assert gated.value['code'] == 'plan_confirmation_required'
    provider.assert_not_called()
    preview = {'storyboard': plan, 'mode': 'workbench_workflow'}
    for save in (False, True):
        ro_prev = asyncio.run(planning_gw.call(f'cli:{uuid4()}', 'storyboard_preview', preview | {'includeDraft': save}))
        assert ro_prev.error is None and ro_prev.value['version']
        assert ('draft' in ro_prev.value) == save

    gated_draft = asyncio.run(planning_gw.call('c3', 'storyboard_draft', {'text': '第一场 走廊\n陈默：快走！'}))
    assert gated_draft.value['code'] == 'plan_confirmation_required'

    gated_place = asyncio.run(planning_gw.call('c4', 'storyboard_place', preview | {'confirmedVersion': ro_prev.value['version']}))
    assert gated_place.value['code'] == 'plan_confirmation_required'

    exec_ctx = RunContext(
        runtime='default', project_id=pid, turn_id=uuid4(), session=session, directory=proj_dir, config=None,
        messages=[], selected_skills=[], mode='auto', task_stage='running',
    )
    exec_gw = ToolGateway(agent_tools, exec_ctx)
    before = store.snapshot(pid)
    revised = asyncio.run(exec_gw.call('e0', 'storyboard_rebreak_segment', rebreak))
    assert revised.error is None, revised.value
    assert revised.value['segmentId'] == rebreak['segmentId']
    assert revised.value['breakdownMeta']['engine'] == 'rule'
    assert revised.value['readbackVerification']['passed']
    provider.assert_not_called()
    direct = client.post(
        f'/api/creation/projects/{pid}/storyboard/rebreak-segment', headers=headers, json=rebreak | {'parseMode': 'rule'},
    )
    assert direct.status_code == 200, direct.text
    assert direct.json()['storyboard'] == revised.value['storyboard']
    assert store.snapshot(pid) == before

    preview['storyboard'] = revised.value['storyboard']
    fresh_prev = asyncio.run(exec_gw.call('e1', 'storyboard_preview', preview))
    assert fresh_prev.error is None
    confirmed = preview | {'confirmedVersion': fresh_prev.value['version']}
    placed_via_agent = asyncio.run(exec_gw.call('e2', 'storyboard_place', confirmed))
    assert placed_via_agent.error is None
    assert placed_via_agent.value['status'] == 'applied'
    assert placed_via_agent.value['workflowId']
    assert placed_via_agent.value['readbackVerification']['passed']
    recovered = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path)))
    restored = recovered._load_workflow_plan(pid, placed_via_agent.value['workflowId'])
    assert restored and restored.idsFrozen
    assert restored.scenes == Storyboard.model_validate(revised.value['storyboard']).scenes
    assert len(store.snapshot(pid).jobs) == 0


def test_storyboard_workbench_adapts_restricted_image_model_ratios_and_reference_caps(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(tmp_path)
    openai_img = local_model(configs, 'image', 'fixture-openai-image', 'http://127.0.0.1:19999/v1')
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
    z_turbo_img = local_model(configs, 'image', 'Tongyi-MAI/Z-Image-Turbo', 'http://127.0.0.1:19999/v1')
    service = CreationStoryboardService(store, configs=configs)

    draft_openai = service.draft_from_script(
        pid,
        text='## 第一场 夜 内 办公室\n出场：沈知意、顾怀瑾\n镜头 01 · 3秒 · 特写：沈知意与顾怀瑾隔桌对视\n沈知意：你好',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='suspense-noir', stylePrompt='悬疑暗调',
            imageModelConfigId=UUID(openai_img['id']),
        ),
        session=session, locale='en-GB,en;q=0.8',
    )
    assert 'readback' in draft_openai['readbackVerification']['summary']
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

    video = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-fixture')
    style = sb_openai.style.model_copy(update={
        'imageModelConfigId': UUID(z_turbo_img['id']), 'videoModelConfigId': UUID(video['id']),
    })
    sb_zturbo = sb_openai.model_copy(update={'style': style})
    batch_zturbo, framed = service.preview_storyboard(pid, sb_zturbo, mode='workbench_workflow')
    _, direct = service.preview_storyboard(pid, sb_zturbo, mode='progressive_workflow')
    assert len(direct['clipPlans'][0]['attachedReferenceKeys']) > 1
    assert framed['resolvedCapabilities']['videoModel']['maxReferenceImages'] == 1
    clip = framed['clipPlans'][0]
    assert len(clip['attachedReferenceKeys']) == 1 and clip['droppedReferenceKeys']
    assert framed['shots'][0]['retainedReferenceKeys'] == clip['attachedReferenceKeys']
    assert framed['shots'][0]['droppedReferenceKeys'] == clip['droppedReferenceKeys']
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


@pytest.mark.parametrize(('first', 'second'), [
    (None, 'shot_001_01'),
    ('k' * 96 + '_alpha', 'k' * 96 + '_beta'),
])
def test_shot_key_collisions_after_defaulting_or_truncation(first, second):
    source = uuid4()
    with pytest.raises(ValueError, match='shotKey'):
        one_scene('Collision', 'A', overview='Test', shots=(
            make_shot('01', 2000, 'A', source, 'L1', shotKey=first),
            make_shot('02', 2000, 'B', source, 'L2', shotKey=second),
        ))


def test_cold_cache_place_replay_cleared_dialogue_and_locked_subject(tmp_path):
    from opendirector.domain.creation.editors import (
        SubjectData,
        SubjectDocument,
        SubjectSpeechVoice,
    )
    from opendirector.domain.creation.generation import VoiceSelection

    store, pid, session = make_project_case(tmp_path)
    _, model_ids = save_mock_configs(store.local.repository)
    script_asset = import_project_file(store, pid, session, 's.md', '第一场\n林夏：你好\n'.encode('utf-8'))
    subj_img = import_project_file(store, pid, session, 'subj.png', png_bytes('olive'), expected_kind='image')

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
    plan = one_scene(
        '契约一致性', '第一场',
        overview='核验锁定Subject保护、音色库Selection、清空台词与冷缓存重放',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='urban-realistic', imageModelConfigId=model_ids['image'],
            videoModelConfigId=model_ids['video'], speechModelConfigId=model_ids['audio'],
        ),
        assets=(
            make_asset(
                'char_shared', 'character', '林夏', description='共享主角',
                existingSubjectItemId=shared_subj_item_id, defaultVoiceName='override-voice',
            ),
            make_asset(
                'char_new', 'character', '陈舟', description='新建角色含音色库', existingAsset=asset_ref(subj_img),
                defaultVoiceName='v_lib_09', defaultVoiceSelection=lib_voice_sel,
            ),
        ),
        shots=(
            make_shot(
                '01', 3000, '林夏：用覆盖音色说话。', script_asset.id, 'L1', shotKey='sh_override_voice',
                characterKeys=('char_shared',), speakerKey='char_shared', dialogue='用覆盖音色说话。',
            ),
            make_shot(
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

    assert not snap.jobs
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
    assert store.snapshot(pid) == snap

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
    configs, model_ids = save_mock_configs(tmp_path)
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
    aba_asset = import_project_file(store, pid, owner_session, 'aba.csv', csv_aba)
    draft_aba = service.draft_from_script(pid, asset_id=aba_asset.id, session=owner_session)
    sb_aba = Storyboard.model_validate(draft_aba['storyboard'])
    assert [sc.title for sc in sb_aba.scenes] == ['第一场 候车厅', '第二场 站台', '第一场 候车厅']
    assert len(sb_aba.scenes[0].shots[0].characterKeys) == 2
    assert len(sb_aba.scenes[0].shots[0].propKeys) == 1

    narrative_md = import_project_file(
        store, pid, owner_session, 'story.md',
        '第一场 书房\n道具：青玉印章\n△ 沈默拿起青玉印章仔细端详。\n沈默：印文是反的。\n'.encode('utf-8'),
    )
    pure_sfx_csv = import_project_file(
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
    assert extra_en['readbackVerification']['passed']
    with local.transaction() as db:
        proj_dir, _, _ = store._load(db, pid)
    agent_cfg = local_model(configs, 'agent', 'test-agent-model', 'http://127.0.0.1:12345/v1')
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
    cli_runner, request_log = _route_cli(monkeypatch, http_client)
    res_ro_draft = cli_runner.invoke(
        cli.app, ['--project', str(pid), 'canvas', 'storyboard-draft', '--asset-id', str(agent_src_asset.id)]
    )
    assert res_ro_draft.exit_code == 0, res_ro_draft.output
    assert any(path.endswith('/open') for _, path in request_log)
    assert any(m == 'DELETE' and '/api/creation/sessions/' in path for m, path in request_log)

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
    for mode in ('workbench_workflow', 'progressive_workflow'):
        saved = tmp_path / f'{mode}.json'
        request_log.clear()
        preview = cli_runner.invoke(cli.app, [
            '--project', str(pid), 'canvas', 'storyboard-preview', '--file', str(plan_file),
            '--mode', mode, '--save', str(saved),
        ])
        assert preview.exit_code == 0, preview.output
        body = json.loads(preview.output)
        assert body['mode'] == mode
        assert any(path.endswith('/storyboard/preview') for _, path in request_log)
        assert not any(path.endswith('/open') for _, path in request_log)
        version = body['version']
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
        '1-2-01\t00:09\t2\t特写·俯拍\t固定\t@unregistered:测绘员 打开星图\t米洛看图\t"米洛（认真）\n两次观测的位置恰好重合了。"\t纸声\n'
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


@pytest.mark.parametrize(('mode', 'role', 'ref_count'), [
    ('workbench_workflow', 'reference', 1),
    ('progressive_workflow', 'reference', 2),
    ('workbench_workflow', 'first_frame', 1),
])
def test_placed_video_inputs_match_the_model_reference_slots(tmp_path, mode, role, ref_count):
    from opendirector.application.creation.creation_canvas import (
        current_generation_inputs,
    )
    from opendirector.domain.creation.generation import (
        execution_spec,
        validate_generation,
    )
    from opendirector.domain.creation.models import ModelConfigPublic
    from opendirector.domain.input_rules import input_rules

    store, pid, owner_session = make_project_case(tmp_path)
    configs, frame_slot_ids = save_mock_configs(tmp_path / 'repo')
    video_id = frame_slot_ids['video']
    if role == 'reference':
        video_id = UUID(_router_model(configs, 'video', 'meta/muse-video-2', 'sk-fixture')['id'])
    service = CreationStoryboardService(store, configs)

    src_doc = import_project_file(
        store, pid, owner_session, 'muse_short.md', '## 第一场 霓虹天台\n出场：林夏\n林夏：起风了。\n'.encode('utf-8'),
    )
    plan = one_scene(
        '霓虹天台', '第一场 霓虹天台', scene_id='1-1',
        style=DramaStyleSpec(
            aspectRatio='9:16', stylePreset='none', imageModelConfigId=frame_slot_ids['image'],
            videoModelConfigId=video_id, progressivePlacement=mode == 'progressive_workflow',
        ),
        overview='林夏在天台迎风转身',
        assets=(
            make_asset('char_01', 'character', '林夏', description='短发风衣女主'),
            make_asset('scene_01', 'scene', '霓虹天台', description='雨夜城市天台'),
        ),
        shots=(
            make_shot(
                '1-1-01', 2500, '林夏在天台转身望向镜头', src_doc.id, 'L1-L3', shotKey='s1_01',
                characterKeys=('char_01',), sceneKey='scene_01', speakerKey='char_01',
                visualPrompt='雨夜霓虹天台，林夏定格回眸', motionPrompt='林夏迎风转身，风衣微扬', dialogue='起风了。',
            ),
        ),
    )

    _, preview = service.preview_storyboard(pid, plan, mode=mode)
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode=mode, storyboard=plan, session=owner_session,
    )
    assert receipt.status == 'applied'
    snapshot = store.snapshot(pid)
    assert not snapshot.jobs
    items = [it for it in snapshot.canvasItems if f"drama:{extra['workflowId']}" in it.tags]
    for tag in ('drama-role:character-anchor', 'drama-role:scene', 'drama-role:shot-image'):
        for item in items:
            if tag in item.tags and item.binding.role == 'generation':
                asyncio.run(_generate_anchor(store, configs, pid, owner_session, item))

    store.open(pid, owner_session)
    snapshot = store.snapshot(pid)
    config = configs.resolve(str(video_id), 'video')
    model = ModelConfigPublic.from_service(config, input_rules(config))
    video, = (item for item in items if 'drama-role:shot-video' in item.tags)
    spec = next(sp for sp in snapshot.generationSpecs if sp.id == video.binding.objectRef.id)
    assert spec.modelConfigId == video_id
    assert spec.parameters.videoMode == role
    if role == 'reference':
        assert spec.parameters.durationSeconds >= 4
    refs = [r for r in snapshot.references if r.active and r.targetSpecId == spec.id]
    assert len(refs) == ref_count and all(r.role == role for r in refs)
    effective, resolved = current_generation_inputs(snapshot, spec, model.inputRules)
    validate_generation(execution_spec(effective, resolved, model.inputRules), model, resolved, submitting=True)
    assert len(resolved) == ref_count
    assert all(r.role == role and r.transmission == 'content' for r in resolved)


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


def test_placement_preserves_previous_workflows_and_selects_available_defaults(tmp_path):
    store, pid, owner_session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)

    fallback_img = local_model(configs, 'image', 'MiniMax-H3-Image', 'http://127.0.0.1:12345/v1', protocol=None)
    muse_img = _router_model(configs, 'image', 'meta/muse-image-2', 'sk-or-fixture-redacted')
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-fixture-redacted')
    muse_img_id = UUID(str(muse_img['id']))
    muse_vid_id = UUID(str(muse_vid['id']))
    assert UUID(str(fallback_img['id'])) != muse_img_id

    availability = _availability(available=(muse_img_id, muse_vid_id))
    service = CreationStoryboardService(store, configs, availability=availability)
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

    src_doc = import_project_file(
        store, pid, owner_session, 'ep1.md', '## 第一场 校准室\n出场：瑞雅\n瑞雅：相机调好了！\n'.encode('utf-8'),
    )

    def _plan(title: str, img_id: UUID | None = None, vid_id: UUID | None = None) -> Storyboard:
        return one_scene(
            title, '第一场 校准室', scene_id='1-1',
            overview='测试批次',
            style=DramaStyleSpec(
                aspectRatio='9:16', stylePreset='none', imageModelConfigId=img_id, videoModelConfigId=vid_id,
            ),
            assets=(
                make_asset('char_01', 'character', '瑞雅', description='蓝衣摄影师'),
                make_asset('scene_01', 'scene', '校准室', description='带投影台的校准室'),
            ),
            shots=(
                make_shot(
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
    asyncio.run(_generate_anchor(store, configs, pid, owner_session, wf1_anchor))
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
    assert all(sp.modelConfigId is None for sp in snap_after.generationSpecs if sp.id in wf2_spec_ids)
    assert current_asset(snap_after, wf1_anchor) is not None

    roots = [it for it in snap_after.canvasItems if it.visible and it.parentId is None]
    old_right = max(it.position.x + it.width for it in roots if f'drama:{wf_1}' in it.tags)
    new_left = min(it.position.x for it in roots if f'drama:{wf_2}' in it.tags)
    assert new_left - old_right >= 1100

    wf3_items = [it for it in snap_after.canvasItems if f'drama:{wf_3}' in it.tags]
    assert wf3_items and all(it.visible for it in wf3_items)
    for it in wf3_items:
        if getattr(it.binding, 'role', None) == 'generation':
            sp = next(s for s in snap_after.generationSpecs if s.id == it.binding.objectRef.id)
            if sp.kind == 'image':
                assert sp.modelConfigId == muse_img_id
                assert sp.parameters.size == 'auto'
            elif sp.kind == 'video':
                assert sp.modelConfigId == muse_vid_id
                assert sp.parameters.videoMode == 'reference'


def test_natural_speech_floor_and_split_dialogue_survive_placement(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import ShotDialogueSpec
    from opendirector.domain.creation.storyboard import auto_optimize_storyboard_timing

    store, pid, owner_session = make_project_case(tmp_path)
    src_asset_id = import_project_file(
        store, pid, owner_session, 'direct.md', '第一场 观星台\n瑞雅：台词测试。\n'.encode(),
    ).id
    configs = ModelConfigs(store.local.repository)
    _router_model(configs, 'image', 'meta/muse-image-2', 'sk-fixture-only')
    _router_model(configs, 'video', 'meta/muse-video-2', 'sk-fixture-only')
    service = CreationStoryboardService(store, configs=configs)
    long_line = (
        '今天傍晚我们在岬湾装好了三台相机，从不同的角度记录了升起的第一颗明亮的星星。'
        '天亮后我们要把这些照片按拍摄时间依次排好，仔细比较每张照片里的每个亮点！'
        '也许这样就能找到那颗蓝星了。'
    )
    raw_shots = [
        make_shot(
            '1-1-01', 2000, '瑞雅提问', src_asset_id, 'L1', shotKey='s01_sh001',
            firstFrame='观星台近景，瑞雅举起两张照片', actionAndLanding='向前一步抬头提问', characterKeys=('char_01',),
            sceneKey='scene_01', speakerKey='char_01',
            speech=ShotDialogueSpec(
                speakerRef='@char_01', deliveryMode='on_screen', line='这两张照片明明是在同时拍摄的，星星怎么会移动了呢？',
            ),
        ),
        make_shot(
            '1-1-02', 4000, '瑞雅长独白', src_asset_id, 'L2', shotKey='s01_sh002', firstFrame='观星台特写，瑞雅目光坚定',
            actionAndLanding='转身指向远处的海平面', characterKeys=('char_01',), sceneKey='scene_01',
            speakerKey='char_01',
            speech=ShotDialogueSpec(speakerRef='@char_01', deliveryMode='on_screen', line=long_line),
            overlayText='八月 · 岬湾观星台',
        ),
        *(
            make_shot(
                f'1-1-0{idx}', 8000 if idx == 3 else 3000, f'平台镜头 {idx}', src_asset_id, f'L{idx}',
                shotKey=f's01_sh00{idx}', firstFrame=f'观星台景别 {idx}', actionAndLanding=f'人物动作落点 {idx}',
                beatGroupId='pair' if idx in {3, 4} else None, clipSceneBlocking='左右两侧' if idx == 3 else None,
                clipAudioDirection='水滴声与钟声' if idx == 3 else None,
                soundAndEdit={3: '水滴声', 4: '钟声'}.get(idx), characterKeys=('char_01',), sceneKey='scene_01',
            )
            for idx in range(3, 7)
        ),
    ]
    raw_plan = one_scene(
        '岬湾观星', '第一场 观星台', scene_id='1-1',
        overview='1 场 6 镜',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', targetEpisodeDurationSec=15),
        assets=(
            make_asset('char_01', 'character', '瑞雅', description='专业摄影师', preset='three-view'),
            make_asset('scene_01', 'scene', '观星台', description='海边圆形观星台', preset='none'),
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
    assert extra['readbackVerification']['passed']
    assert not store.snapshot(pid).jobs


def test_clean_room_prompt_compiler_and_fallback_for_unavailable_video(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import (
        CLEAN_ROOM_PROMPT_META_WORDS,
        L1Constitution,
        ShotDialogueSpec,
        compile_shot_prompts,
        extract_video_capability_profile,
    )
    from opendirector.domain.input_rules import input_rules

    store, pid, owner_session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
    pika_vid = local_model(configs, 'video', 'Pika-H3', 'http://192.168.50.10:8000/v1', protocol='vllm_omni')
    service = CreationStoryboardService(store, configs, availability=_availability(unavailable=(pika_vid['id'],)))
    _router_model(configs, 'image', 'meta/muse-image-2', 'sk-or-test', proxy_mode='system')
    muse_vid = _router_model(configs, 'video', 'meta/muse-video-2', 'sk-or-test', proxy_mode='system')
    assert pika_vid['id'] != muse_vid['id']

    resolved_vid = service._resolve_default_model_config('video', None)
    assert resolved_vid is not None and resolved_vid['id'] == muse_vid['id']
    profile = extract_video_capability_profile(input_rules(resolved_vid))
    assert (profile.minDurationMs, profile.maxDurationMs) == (4000, 30000)

    src_asset = import_project_file(store, pid, owner_session, 's.txt', '测试剧本'.encode('utf-8'))
    sb_dirty = one_scene(
        '清净编译核验', '第一场 校准室', scene_id='1-1',
        overview='核验 0 元术语泄漏',
        l1Constitution=L1Constitution(
            aspectRatio='9:16', minClipDurationSec=4, maxClipDurationSec=30,
            narrativeArc='3s钩子 → 冲突升级 → 反转 → 留钩；保持知情差与正反打情绪递进高潮',
        ),
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none'),
        assets=(
            make_asset(
                'char_01', 'character', '米洛', description='观测员', anchor='35岁观测员，短发方脸，黑色眼睛',
                baseOutfit='灰色防风衣配蓝色长裤',
            ),
            make_asset(
                'scene_01', 'scene', '校准室', description='环形星图校准室',
                spatialTopology='南侧投影幕，中央圆台铺着星图，东侧有窗',
            ),
        ),
        shots=(
            make_shot(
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


def test_packed_clip_diagnostics_anchors_and_persisted_duration_tags(tmp_path):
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
    src_doc = import_project_file(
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

    mystery_sb = one_scene(
        '残印迷局', '1-1 议事阁', scene_id='1-1',
        overview='沈砚在议事阁借茶盏试探陆昭，暗格虎符浮出水面。',
        visualMotifPolarity='冷青石案硬光 → 烛火暖铜高光',
        style=DramaStyleSpec(aspectRatio='9:16', stylePreset='none', progressivePlacement=True),
        assets=(
            make_asset('char_01', 'character', '沈砚', anchor='28岁清瘦文官，乌木发簪', baseOutfit='玄青暗纹直裰'),
            make_asset('char_02', 'character', '陆昭', anchor='35岁武将，颔下短须', baseOutfit='玄铁护腕绛紫劲装'),
            make_asset(
                'scene_01', 'scene', '议事阁', anchor='挑高木构议事阁，青石长案居中',
                spatialTopology='北侧雕花格门，南侧高窗，长案横置中央',
            ),
            make_asset('prop_01', 'prop', '残缺虎符', anchor='青铜错金半枚虎符，断口呈锯齿状', appearingScenes=('1-1',)),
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

            make_shot(
                '1-1-01', 3500, '全景议事阁，沈砚与陆昭隔案而立', src_doc.id, 'L1', shotKey='m_sh01',
                segmentId='1-1-seg1', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                shotSizeAndAngle='全景·室内平视', cameraMove='固定', cameraMovementKind='static',
                subjectRefs=(state_ref('@char_01'),), counterpartRefs=('@char_02',),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01内，@char_01立于青石案左，@char_02立于案右。',
                actionAndLanding='@char_01缓步入席，衣袖轻拂案沿。', overlayText='子时 · 枢密议事阁',
                tensionIntensity=3, segmentArchetype='establish',
            ),
            make_shot(
                '1-1-02', 3000, '中景沈砚整理袖口时自然掠过虎符一角', src_doc.id, 'L1', shotKey='m_sh02',
                segmentId='1-1-seg1', characterKeys=('char_01',), sceneKey='scene_01',
                propKeys=('prop_01',), shotSizeAndAngle='中景·侧面平视', cameraMove='固定',
                cameraMovementKind='static', subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'), propStateRefs=(state_ref('@prop_01'),),
                firstFrame='@char_01的指尖搭在袖口，袖褶间隐约露出一角@prop_01。',
                actionAndLanding='沈砚，@char_01不动声色拢袖落座，将@prop_01收入袖底。',
                overlayText='子时 · 枢密议事阁', overlayContinueFromPrev=True,
                foreshadowingTag=ForeshadowingTag(role='plant', pairId='tiger-tally'),
                tensionIntensity=4, segmentArchetype='establish',
            ),

            make_shot(
                '1-1-03', 4500, '陆昭拍案逼问，沈砚闭口倾听', src_doc.id, 'L2', shotKey='m_sh03',
                segmentId='1-1-seg2', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                speakerKey='char_02', dialogue='昨夜北门调兵的凭据，早随大火烧干净了！',
                shotSizeAndAngle='近景·陆昭肩后微俯', cameraMove='固定', cameraMovementKind='static',
                subjectRefs=(state_ref('@char_01'),), environmentRef=state_ref('@scene_01'),
                firstFrame='左前景虚化陆昭肩廓，@char_01端坐案左抬眼平视。',
                actionAndLanding='听到逼问，@char_01眸光微沉，指节轻叩石案。',
                dialogueSpec=ShotDialogueSpec(
                    speakerRef='@char_02', speakerLabel='陆昭', emotionTone='冷厉逼问',
                    deliveryMode='off_screen', isContinuation=True,
                    line='陆昭：昨夜北门调兵的凭据，早随大火烧干净了！',
                ),
                tensionIntensity=7, segmentArchetype='clash',
            ),
            make_shot(
                '1-1-04', 4500, '大特写残缺虎符拍上青石案', src_doc.id, 'L2', shotKey='m_sh04',
                segmentId='1-1-seg2', characterKeys=('char_01', 'char_02'), sceneKey='scene_01',
                propKeys=('prop_01',), speakerKey='char_01', shotSizeAndAngle='大特写·桌面低机位',
                cameraMove='从衣袖缓推至虎符锯齿断口', cameraMovementKind='single',
                subjectRefs=(state_ref('@char_01'),), counterpartRefs=('@char_02',),
                environmentRef=state_ref('@scene_01'), propStateRefs=(state_ref('@prop_01'),),
                firstFrame='@char_01手掌按在青石案心，掌下压着@prop_01。',
                actionAndLanding='@char_01移开五指亮出@prop_01断口，对面@char_02骤然僵住。',
                speech=ShotDialogueSpec(
                    speakerRef='@char_01', speakerLabel='沈砚', emotionTone='平静冷冽',
                    deliveryMode='on_screen', line='陆将军不妨看清这断口。',
                ),
                foreshadowingTag=ForeshadowingTag(role='payoff', pairId='tiger-tally'),
                tensionIntensity=9, segmentArchetype='climax',
            ),
            make_shot(
                '1-1-05', 4000, '近景陆昭瞳孔骤缩', src_doc.id, 'L2', shotKey='m_sh05', segmentId='1-1-seg2',
                characterKeys=('char_02',), sceneKey='scene_01', shotSizeAndAngle='特写·正面微仰',
                cameraMove='从护腕上移至陆昭双眼', cameraMovementKind='single',
                subjectRefs=(state_ref('@char_02'),), environmentRef=state_ref('@scene_01'),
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

    anchor_png = import_project_file(store, pid, session, 'ready_anchor.png', png_bytes('navy'), expected_kind='image')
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

    bad_pov_shot = make_shot(
        '1-1-01', 3000, '特写线索并配文字解说，瑞雅的主观视角仰拍站在台边的瑞雅', src_doc.id, 'L1', shotKey='bad_01',
        characterKeys=('c1',), sceneKey='s1', shotSizeAndAngle='特写·瑞雅的主观视角仰拍', cameraMove='推拉摇移环绕跟拍',
        cameraMovementKind='compound', firstFrame='站在台边的瑞雅抬头看向星空。', actionAndLanding='瑞雅架好相机。',
        foreshadowingTag=ForeshadowingTag(role='plant', pairId='orphan-clue'), overlayText='线索特写提示',
        tensionIntensity=5,
    )
    bad_extra_shots = tuple(
        make_shot(
            f'1-1-0{i}', 3000, f'运动镜 {i}', src_doc.id, 'L1', shotKey=f'bad_0{i}', characterKeys=('c1',),
            sceneKey='s1', shotSizeAndAngle='中景·平视', cameraMove='横移跟拍至门口', cameraMovementKind='single',
            firstFrame='瑞雅立于门侧。', actionAndLanding='瑞雅转身走向仪器。', tensionIntensity=5,
        )
        for i in (2, 3, 4)
    )
    bad_sb = one_scene(
        '审计负例验证', '大厅', scene_id='1-1',
        overview='验证三轮单焦审捕获违规项。',
        assets=(
            make_asset('c1', 'character', '瑞雅', anchor='女主', existingAsset=asset_ref(anchor_png)),
            make_asset('s1', 'scene', '大厅', anchor='大厅', existingAsset=asset_ref(anchor_png)),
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

    configs, _ = save_mock_configs(store.local.repository)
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
    assert not snap_m.jobs
    for node, clip in zip(clip_nodes_m, prev_m['clipPlans'], strict=True):
        assert f"drama-duration-ms:{clip['durationMs']}" in node.tags
        if len(clip['subShotNumbers']) > 1:
            durations = next(t.split(':', 1)[1] for t in node.tags if t.startswith('drama-subshot-durs:'))
            assert sum(map(int, durations.split(','))) == clip['durationMs']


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
    asset = import_project_file(store, pid, session, 'scene.txt', b'The crew crosses the deck.')
    uniform = 'Ordinary unarmed deck uniforms, canvas shoes.'
    board = Storyboard(
        title='Arrival', overview='A quiet morning',
        assets=(make_asset('crew', 'character', 'Crew', description='Three dock workers.', isEnsemble=True, baseOutfit=uniform),),
        scenes=(Scene(title='Pier', shots=(make_shot('1-1-01', 4000, 'The crew crosses the deck.', asset.id, 'L1', characterKeys=('crew',)),)),),
    )
    batch, _ = prepare_storyboard(store.snapshot(pid), board, mode=mode)
    images = [op.payload.spec.prompt for op in batch.payload.operations
              if op.type == 'canvas.createGeneration' and 'drama-role:character-anchor' in op.payload.item.tags]
    assert len(images) == 1 and images[0].count(uniform) == 1
    assert 'Three dock workers. Ordinary unarmed' in images[0] and '；' not in images[0]


def test_progressive_video_materializes_only_the_clip_reference_budget_and_persists_edges(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    script = import_project_file(store, pid, session, 'flight.txt', b'A kite and a compass.')
    configs, _ = save_mock_configs(store.local.repository)
    video = configs.save(
        'video', 'https://ws-fixture.cn-beijing.maas.aliyuncs.com/api/v1', 'happywan', 'disabled',
        protocol='happywan_video', connection_type='api', capability_auto_check=False,
    )
    common = dict(sources=(Citation(assetId=script.id, locator='L1'),), characterKeys=('crew',), sceneKey='pier')
    plan = one_scene(
        '风起', '码头', scene_id='1-1',
        overview='海边，船员们等待风向改变。',
        style=DramaStyleSpec(videoModelConfigId=UUID(video['id']), maxReferenceImages=3),
        assets=(
            make_asset('crew', 'character', '船员们', isEnsemble=True, description='三名年轻水手。', baseOutfit='蓝色棉布衫。'),
            make_asset('pier', 'scene', '码头', anchor='青石堤岸。'),
            make_asset('prop_1', 'prop', '风筝', isPlotCritical=True, anchor='红色菱形。'),
            make_asset('prop_10', 'prop', '罗盘', isPlotCritical=True, anchor='黄铜外壳。'),
            make_asset('bell', 'prop', '铜铃', isPlotCritical=True),
            make_asset('bag', 'prop', '布袋'),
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


def test_progressive_first_frame_shows_the_packed_clip_duration_and_shot_range(tmp_path):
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
    _, detail = service.preview_storyboard(pid, plan, mode='progressive_workflow', shot=2, locale='zh-Hans')
    assert detail['version'] == preview['version'] and detail['placement'] == preview['shots'][0]
    assert detail['shot']['number'] == clip['subShotNumbers'][1]
    receipt, extra = service.place_storyboard(
        pid, confirmed_version=UUID(preview['version']), mode='progressive_workflow',
        storyboard=plan, session=session, locale='zh-Hans',
    )
    assert receipt.status == 'applied'
    assert extra['readbackVerification']['passed']
    assert '画布回读' in extra['readbackVerification']['summary']
    snapshot = store.snapshot(pid)
    image, = (item for item in snapshot.canvasItems if 'drama-role:shot-image' in item.tags)
    assert detail['id'] == str(image.id)
    assert clip['clipLabel'] in image.title
    assert image.title.endswith(f"{clip['durationMs'] / 1000:g} s")
    assert not snapshot.jobs


def test_packed_shot_ids_are_preserved_when_too_long_for_canvas_tags(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'source.md', b'A tide approaches.')
    keys = [str(uuid4()) for _ in range(3)]
    shots = tuple(make_shot(k, 2500, 'The tide rises.', src.id, 'L1', shotKey=k, beatGroupId='a') for k in keys)
    plan = one_scene('Tide', 'Beach', shots=shots, overview='On the shore.')
    batch, preview = CreationStoryboardService(store).preview_storyboard(pid, plan, mode='progressive_workflow')
    clip, = preview['clipPlans']
    assert clip['subShotKeys'] == clip['subShotNumbers'] == keys
    image, = (op.payload.item for op in batch.payload.operations if op.type == 'canvas.createGeneration')
    assert 'drama-packed:1' in image.tags
    assert not any(tag.startswith(('drama-subshots:', 'drama-subshot-nums:')) for tag in image.tags)


def _static_shot_plan(source_id, ids, *, blocker):
    shot = make_shot(
        '01', 4000, 'Day breaks.', source_id, 'L1', firstFrame='Day breaks.', actionAndLanding='Day breaks.',
        shotProse='Day breaks.' if blocker else None,
    )
    style = DramaStyleSpec(imageModelConfigId=ids['image'], videoModelConfigId=ids['video'])
    return one_scene('Dawn', 'A', overview='Dawn', shots=(shot,), style=style)


def test_cli_text_only_saved_preview_cannot_bypass_l5(tmp_path, monkeypatch):
    store, pid, session = make_project_case(tmp_path)
    _, ids = save_mock_configs(store.local.repository)
    src = import_project_file(store, pid, session, 'source.md', b'Day breaks.')
    plan, draft = tmp_path / 'plan.json', tmp_path / 'draft.json'
    plan.write_text(_static_shot_plan(src.id, ids, blocker=True).model_dump_json())
    client = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1'})
    runner, requests = _route_cli(monkeypatch, client, session)
    args = ['--project', str(pid), 'canvas']
    before = store.snapshot(pid)
    preview = runner.invoke(cli.app, [*args, 'storyboard-preview', '--file', str(plan), '--save', str(draft)])
    assert preview.exit_code == 0, preview.output
    version = json.loads(preview.output)['version']
    placed = runner.invoke(cli.app, [*args, 'storyboard-place', '--file', str(draft), '--confirmed-version', version])
    assert placed.exit_code != 0 and isinstance(placed.exception, ProjectError)
    assert placed.exception.code == 'storyboard_l5_blocked'
    assert any(path.endswith('/storyboard/place') for _, path in requests)
    assert store.snapshot(pid) == before


@pytest.mark.parametrize('mode', ['progressive_workflow', 'workbench_workflow', 'text_only'])
def test_placement_rechecks_all_l5_blockers_and_accepts_warnings(tmp_path, mode):
    store, pid, session = make_project_case(tmp_path)
    _, ids = save_mock_configs(store.local.repository)
    service = CreationStoryboardService(store)
    src = import_project_file(store, pid, session, 'source.md', b'Day breaks.')
    for blocker in (True, False):
        plan = _static_shot_plan(src.id, ids, blocker=blocker)
        service._save_draft_plan(pid, [src.id], plan)
        assert service._load_draft_plan(pid) == plan
        batch, preview = service.preview_storyboard(pid, plan, mode=mode, locale='zh-CN,zh;q=0.9')
        _, english = service.preview_storyboard(pid, plan, mode=mode, locale='en-GB')
        assert preview['version'] == english['version']
        for result, prefix in ((preview, '镜头'), (english, 'Shot')):
            issue = next(i for i in result['l5Checklist']['items'] if i['code'] == 'l4_no_causal_progression')
            assert issue['message'].startswith(prefix)
        for kwargs in ({}, {'draft': batch}, {'draft': batch, 'storyboard': plan}):
            def prepare():
                return service.build_place_command(pid, mode=mode, confirmed_version=UUID(preview['version']), **kwargs)

            if blocker:
                with pytest.raises(ProjectError) as exc:
                    prepare()
                assert exc.value.code == 'storyboard_l5_blocked'
            else:
                assert prepare()[0].type == 'creation.batch'
    assert not store.snapshot(pid).jobs


def _running_gateway(store, pid, session):
    with store.local.transaction() as db:
        directory, _, _ = store._load(db, pid)
    run = RunContext(
        runtime='default', project_id=pid, turn_id=uuid4(), session=session, directory=directory,
        config=None, messages=[], selected_skills=[], mode='auto', task_stage='running',
    )
    return ToolGateway(AgentTools(store, None, ModelConfigs(store.local.repository)), run)


@pytest.mark.parametrize('mode', ['progressive_workflow', 'workbench_workflow', 'text_only'])
def test_running_agent_and_http_reject_blocked_placement_without_writes(tmp_path, mode):
    store, pid, session = make_project_case(tmp_path)
    _, ids = save_mock_configs(store.local.repository)
    src = import_project_file(store, pid, session, 'source.md', b'Day breaks.')
    plan = _static_shot_plan(src.id, ids, blocker=True).model_dump(mode='json')
    gateway = _running_gateway(store, pid, session)
    before = store.snapshot(pid)
    preview = asyncio.run(gateway.call('review', 'storyboard_preview', {'storyboard': plan, 'mode': mode}))
    assert preview.error is None and preview.value['l5Checklist']['blockerCount'] > 0
    approved = {'confirmedVersion': preview.value['version'], 'mode': mode}
    blocked = asyncio.run(gateway.call('place', 'storyboard_place', approved))
    assert blocked.error and blocked.value['code'] == 'storyboard_l5_blocked'
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    with TestClient(create_app(store.local), headers=headers) as client:
        result = client.post(f'/api/creation/projects/{pid}/storyboard/place', json=approved | {'storyboard': plan})
    assert result.status_code == 422 and result.json()['code'] == 'storyboard_l5_blocked'
    assert store.snapshot(pid) == before


def test_streamed_script_flat_preview_and_revision_aliases_match_agent_diff(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    url = f'/api/creation/projects/{pid}/storyboard'
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    with TestClient(create_app(store.local), headers=headers) as client:
        stream = client.post(f'{url}/draft/stream', json={'text': 'Scene 1 Station\nIvy: Wait.', 'parseMode': 'rule'})
        assert stream.status_code == 200
        draft = json.loads(stream.text.splitlines()[-1])['response']
        assert [str(a.id) for a in store.snapshot(pid).assets] == [draft['sourceAssetId']]
        plan = draft['storyboard']
        preview = client.post(f'{url}/preview', json={**plan, 'includeDraft': True})
        assert preview.status_code == 200
        version = preview.json()['version']
        placed = client.post(f'{url}/place', json={'version': version, 'draft': preview.json()['draft']})
        assert placed.status_code == 200 and placed.json()['status'] == 'applied'
        before = store.snapshot(pid)
        item = next(i for i in before.canvasItems if i.kind == 'text' and i.parentId)
        changes = [{'itemId': str(item.id), 'text': 'Revised dialogue.\n\n[1] L2'}]
        for invalid in ([], {'version': version, 'changes': []}):
            assert client.post(f'{url}/diff', json=invalid).status_code == 422
        response = client.post(f'{url}/diff', json={'confirmedVersion': version, 'revision': {'changes': changes}})
        assert response.status_code == 200 and response.json()['changes'][0]['itemId'] == str(item.id)
    gateway = _running_gateway(store, pid, session)
    result = asyncio.run(gateway.call('diff', 'storyboard_diff', {'version': version, 'changes': changes}))
    assert result.error is None and result.value == response.json()
    assert not before.jobs and store.snapshot(pid) == before


def test_invalid_agent_storyboard_arguments_release_call_id_without_writing(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    gateway = _running_gateway(store, pid, session)
    before = store.snapshot(pid)
    for tool, args in (
        ('draft', {'text': '   '}),
        ('preview', {'storyboard': {}}),
        ('diff', {'version': str(uuid4()), 'changes': []}),
        ('place', {'confirmedVersion': 'invalid'}),
        ('place', {'confirmedVersion': str(uuid4()), 'draft': {'bad': True}}),
    ):
        result = asyncio.run(gateway.call('retry', f'storyboard_{tool}', args))
        assert result.error and result.release_id, result.value
    src = import_project_file(store, pid, session, 'exp.md', b'Scene 1\nJo: Hi.\n')
    exp_plan = one_scene('Exp', 'S1', overview='O', shots=(make_shot('01', 4000, 'Jo waves.', src.id, 'L1'),))
    expired = asyncio.run(
        gateway.call(
            'expired_place',
            'storyboard_place',
            {'confirmedVersion': str(uuid4()), 'storyboard': exp_plan.model_dump(mode='json')},
        )
    )
    assert expired.error and expired.value['code'] == 'preview_expired'
    assert store.snapshot(pid).canvasItems == before.canvasItems


def test_live_cli_draft_forwards_operation_and_rejects_missing_saved_payload(tmp_path, monkeypatch):
    pid, operation = uuid4(), uuid4()
    monkeypatch.setenv('OPENDIRECTOR_AGENT_SOCKET', 'in-process-test')
    monkeypatch.setenv('OPENDIRECTOR_API_URL', 'http://testserver')
    call = Mock(return_value={'version': str(uuid4())})
    monkeypatch.setattr(cli.Client, 'call', call)
    runner = CliRunner()
    args = ['--project', str(pid), '--operation-id', str(operation), 'canvas']
    draft = [*args, 'storyboard-draft', '--parse-mode', 'rule', '--file', '-']
    empty = runner.invoke(cli.app, draft, input='  ')
    assert isinstance(empty.exception, ProjectError) and empty.exception.code == 'storyboard_script_empty'
    call.assert_not_called()
    result = runner.invoke(cli.app, draft, input='Scene 1 Station')
    assert result.exit_code == 0, result.exception
    name, payload = call.call_args.args
    assert name == 'storyboard_draft' and payload['parseMode'] == 'rule'
    assert payload['operationId'] == str(call.call_args.kwargs['identity']) == str(operation)
    plan = one_scene('Day', 'A', overview='Dawn', shots=(make_shot('01', 4000, 'Day breaks.', uuid4(), 'L1'),))
    output = tmp_path / 'draft.json'
    missing = runner.invoke(cli.app, [*args, 'storyboard-preview', '--file', '-', '--save', str(output)],
                            input=plan.model_dump_json())
    assert isinstance(missing.exception, ProjectError) and missing.exception.code == 'storyboard_save'
    assert call.call_args.args[0] == 'storyboard_preview' and not output.exists()


@pytest.mark.parametrize('disconnect', [True, False])
def test_stream_stops_producer_on_disconnect_or_early_close(disconnect):
    from opendirector.application.creation.creation_storyboard import StoryboardDraftRequest
    from opendirector_api.storyboard import storyboard_routes

    async def check():
        stopped = asyncio.Event()

        async def events(prepared):
            try:
                if not disconnect:
                    yield {'type': 'thinking'}
                await asyncio.Event().wait()
            finally:
                stopped.set()

        service = Mock(prepare_draft_context=Mock(return_value={}), stream_prepared_draft=events)
        router = storyboard_routes(None, Mock(), service=service)
        endpoint = next(route.endpoint for route in router.routes if route.path.endswith('/draft/stream'))
        request = Mock(headers={}, is_disconnected=AsyncMock(side_effect=[False, True]))
        response = await endpoint(uuid4(), StoryboardDraftRequest(text='Scene 1'), request, None)
        body = response.body_iterator
        if disconnect:
            assert [line async for line in body] == []
        else:
            assert json.loads(await anext(body)) == {'type': 'thinking'}
            await body.aclose()
        assert stopped.is_set()

    asyncio.run(asyncio.wait_for(check(), timeout=3))


def test_noop_placement_does_not_publish_a_project_change():
    from fastapi import FastAPI
    from opendirector.domain.creation.commands import CommandReceipt
    from opendirector_api.storyboard import storyboard_routes

    pid = uuid4()
    receipt = CommandReceipt(projectId=pid, commandId=uuid4(), inputFingerprint='0' * 64, status='noop')
    hub, service = Mock(), Mock()
    service.place_storyboard.return_value = receipt, {}
    app = FastAPI()
    app.include_router(storyboard_routes(None, hub, service=service))
    with TestClient(app) as client:
        result = client.post(f'/api/creation/projects/{pid}/storyboard/place', json={'confirmedVersion': str(uuid4())})
    assert result.status_code == 200 and result.json()['status'] == 'noop'
    hub.publish_commit.assert_not_called()


def test_draft_readback_detects_dialogue_binding_and_per_shot_duration_drift(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'script.md', b'Lin speaks to Zhou.')
    plan = one_scene(
        'Signal',
        'Scene 1',
        scene_id='1-1',
        overview='Two characters in a room.',
        assets=(
            make_asset('char_01', 'character', 'Lin', description='Lead investigator'),
            make_asset('char_02', 'character', 'Zhou', description='Partner'),
            make_asset('scene_01', 'scene', 'Control Room', description='Blue console room'),
        ),
        shots=(
            make_shot(
                '1-1-01',
                3000,
                'Lin checks the panel.',
                src.id,
                'L1',
                characterKeys=('char_01',),
                sceneKey='scene_01',
                speakerKey='char_01',
                subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 medium shot of @char_01 standing by the panel.',
                actionAndLanding='@char_01 presses the blue switch.',
                speech=ShotDialogueSpec(speakerRef='@char_01', speakerLabel='Lin', line='Hold the line.'),
            ),
            make_shot(
                '1-1-02',
                3000,
                'Zhou watches the door.',
                src.id,
                'L2',
                characterKeys=('char_02',),
                sceneKey='scene_01',
                speakerKey='char_02',
                subjectRefs=(state_ref('@char_02'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 close-up of @char_02 by the doorway.',
                actionAndLanding='@char_02 turns toward the corridor.',
                speech=ShotDialogueSpec(speakerRef='@char_02', speakerLabel='Zhou', line='Someone is coming.'),
            ),
        ),
    )
    snap = store.snapshot(pid)
    clean_report = verify_draft_artifact_readback(
        plan,
        plan,
        snap,
        expected_source_asset_ids=(src.id,),
        locale='en-US',
    )
    assert clean_report.passed is True

    mutated_line_shot = plan.scenes[0].shots[0].model_copy(
        update={
            'dialogueSpec': ShotDialogueSpec(speakerRef='@char_01', speakerLabel='Lin', line='Cut the power.'),
        }
    )
    mutated_line_plan = plan.model_copy(
        update={'scenes': (plan.scenes[0].model_copy(update={'shots': (mutated_line_shot, plan.scenes[0].shots[1])}),)}
    )
    line_report = verify_draft_artifact_readback(plan, mutated_line_plan, snap, locale='en-US')
    assert line_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' and 'dialogueSpec' in (d.expected or '') for d in line_report.discrepancies)

    mutated_binding_shot = plan.scenes[0].shots[0].model_copy(
        update={
            'characterKeys': ('char_02',),
            'speakerKey': 'char_02',
            'subjectRefs': (state_ref('@char_02'),),
        }
    )
    mutated_binding_plan = plan.model_copy(
        update={'scenes': (plan.scenes[0].model_copy(update={'shots': (mutated_binding_shot, plan.scenes[0].shots[1])}),)}
    )
    binding_report = verify_draft_artifact_readback(plan, mutated_binding_plan, snap, locale='en-US')
    assert binding_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' for d in binding_report.discrepancies)

    swapped_dur_plan = plan.model_copy(
        update={
            'scenes': (
                plan.scenes[0].model_copy(
                    update={
                        'shots': (
                            plan.scenes[0].shots[0].model_copy(update={'durationMs': 2000}),
                            plan.scenes[0].shots[1].model_copy(update={'durationMs': 4000}),
                        )
                    }
                ),
            )
        }
    )
    dur_report = verify_draft_artifact_readback(plan, swapped_dur_plan, snap, locale='en-US')
    assert dur_report.passed is False
    assert any(d.code == 'draft_shot_fields_mismatch' and 'durationMs' in (d.expected or '') for d in dur_report.discrepancies)


def test_locked_subject_pinned_source_version_direct_video_mode_and_place_readback(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'episode.md', b'Lin enters the room.')
    ref_img = import_project_file(store, pid, session, 'lin.png', png_bytes('teal'), expected_kind='image')

    subj_doc_id = uuid4()
    subj_item_id = uuid4()
    subj_doc = SubjectDocument(
        id=subj_doc_id,
        projectId=pid,
        kind='subject',
        data=SubjectData(
            description='Lead character sheet',
            category='character',
            main=AssetRef(
                assetId=ref_img.id,
                kind='image',
                revision=ref_img.revision,
                fingerprint=ref_img.fingerprint,
            ),
        ),
    )
    subj_item = SubjectCanvasItem(
        id=subj_item_id,
        projectId=pid,
        kind='subject',
        title='Lin',
        position=Point(x=0, y=0),
        width=220,
        height=160,
        locked=True,
        binding=EditorBinding(role='editor', objectRef=EditorRef(id=subj_doc_id, kind='subject')),
    )
    assert send(store, pid, 'editor.create', session=session, document=subj_doc).status == 'applied'
    assert send(store, pid, 'canvas.show', session=session, item=subj_item, positionSpace='canvas').status == 'applied'

    locked_snap = store.snapshot(pid)
    persisted_subj = next(it for it in locked_snap.canvasItems if it.id == subj_item_id)

    plan = one_scene(
        'Signal',
        'Scene 1',
        scene_id='1-1',
        overview='Locked subject projection check.',
        style=DramaStyleSpec(stylePreset='none', progressivePlacement=True),
        assets=(
            make_asset(
                'char_01',
                'character',
                'Lin',
                description='Lead investigator',
                existingSubjectItemId=subj_item_id,
            ),
            make_asset('scene_01', 'scene', 'Hall', description='Concrete hall'),
        ),
        shots=(
            make_shot(
                '1-1-01',
                4000,
                'Lin steps into the hall.',
                src.id,
                'L1',
                characterKeys=('char_01',),
                sceneKey='scene_01',
                subjectRefs=(state_ref('@char_01'),),
                environmentRef=state_ref('@scene_01'),
                firstFrame='@scene_01 wide shot of @char_01 standing at the entrance.',
                actionAndLanding='@char_01 walks forward and stops.',
            ),
        ),
    )

    prog_batch, prog_preview = prepare_storyboard(locked_snap, plan, mode='workbench_workflow')
    assert prog_preview['mode'] == 'progressive_workflow'
    assert storyboard_placement_mode(prog_batch.payload) == 'progressive_workflow'
    confirmed_payload, _ = confirmed_storyboard(
        prog_batch.model_dump_json(),
        UUID(prog_preview['version']),
    )
    assert storyboard_placement_mode(confirmed_payload) == 'progressive_workflow'

    pinned_refs = [
        ref
        for op in prog_batch.payload.operations
        if op.type == 'canvas.createGeneration'
        for ref in op.payload.references
        if isinstance(ref, PinnedReference)
    ]
    assert len(pinned_refs) == 1
    assert pinned_refs[0].sourceVersion == CanvasItemVersion(
        objectType='canvas_item',
        id=persisted_subj.id,
        revision=persisted_subj.revision,
    )

    wb_plan = plan.model_copy(update={'style': DramaStyleSpec(stylePreset='none', progressivePlacement=False)})
    wb_batch, wb_preview = prepare_storyboard(locked_snap, wb_plan, mode='workbench_workflow')
    assert wb_preview['mode'] == 'workbench_workflow'
    assert storyboard_placement_mode(wb_batch.payload) == 'workbench_workflow'
    apply_receipt = send(
        store,
        pid,
        'creation.batch',
        session=session,
        operations=[op.model_dump(mode='json') for op in wb_batch.payload.operations],
    )
    assert apply_receipt.status == 'applied', apply_receipt
    after_wb = store.snapshot(pid)
    assert len(after_wb.jobs) == 0

    wb_readback = verify_place_artifact_readback(
        after_wb,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert wb_readback.passed is True

    vid_id = UUID(wb_preview['shots'][0]['videoItemId'])
    missing_video_snap = after_wb.model_copy(
        update={'canvasItems': tuple(it for it in after_wb.canvasItems if it.id != vid_id)}
    )
    missing_vid_report = verify_place_artifact_readback(
        missing_video_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert missing_vid_report.passed is False
    assert any(d.code == 'place_shot_node_missing' for d in missing_vid_report.discrepancies)

    missing_edges_snap = after_wb.model_copy(update={'references': ()})
    missing_edge_report = verify_place_artifact_readback(
        missing_edges_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert missing_edge_report.passed is False
    assert any(d.code == 'place_reference_edge_missing' for d in missing_edge_report.discrepancies)

    vid_item_obj = next(it for it in after_wb.canvasItems if it.id == vid_id)
    vid_spec_id = vid_item_obj.binding.objectRef.id
    tampered_prompt_snap = after_wb.model_copy(
        update={
            'generationSpecs': tuple(
                sp.model_copy(update={'prompt': 'Non-empty but incorrect replacement prompt.'})
                if sp.id == vid_spec_id
                else sp
                for sp in after_wb.generationSpecs
            )
        }
    )
    tampered_prompt_report = verify_place_artifact_readback(
        tampered_prompt_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert tampered_prompt_report.passed is False
    assert any(
        d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
        for d in tampered_prompt_report.discrepancies
    )

    img_id = UUID(wb_preview['shots'][0]['imageItemId'])
    img_item_obj = next(it for it in after_wb.canvasItems if it.id == img_id)
    wrong_bound_snap = after_wb.model_copy(
        update={
            'canvasItems': tuple(
                it.model_copy(update={'binding': img_item_obj.binding})
                if it.id == vid_id
                else it
                for it in after_wb.canvasItems
            )
        }
    )
    wrong_bound_report = verify_place_artifact_readback(
        wrong_bound_snap,
        expected_meta=wb_preview,
        mode='workbench_workflow',
        locale='en-US',
    )
    assert wrong_bound_report.passed is False
    assert any(
        d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
        for d in wrong_bound_report.discrepancies
    )

    for corrupt_patch in ({'title': 'Tampered Shot Title'}, {'parentId': None}):
        corrupted_meta_snap = after_wb.model_copy(
            update={
                'canvasItems': tuple(
                    it.model_copy(update=corrupt_patch) if it.id == vid_id else it
                    for it in after_wb.canvasItems
                )
            }
        )
        corrupted_meta_report = verify_place_artifact_readback(
            corrupted_meta_snap,
            expected_meta=wb_preview,
            mode='workbench_workflow',
            locale='en-US',
        )
        assert corrupted_meta_report.passed is False
        assert any(
            d.code == 'place_shot_node_corrupted' and d.targetId == str(vid_id)
            for d in corrupted_meta_report.discrepancies
        )

    text_node_id = UUID(wb_preview['shots'][0]['textItemId'])
    diff_res = storyboard_diff(
        after_wb,
        wb_batch.payload,
        StoryboardRevision(changes=(ShotChange(itemId=text_node_id, text='Updated shot text\n\n[1] L1'),)),
        lambda _aid: None,
    )
    assert len(diff_res['changes']) == 1
    assert diff_res['changes'][0]['status'] == 'review'

    from opendirector.domain.providers import higgsfield

    direct_video_model = {
        'id': str(uuid4()),
        'url': higgsfield.BASE,
        'kind': 'video',
        'modelId': higgsfield.MUSE,
        'protocol': 'higgsfield_open',
        'connectionType': 'api',
        'authMode': 'bearer',
    }
    direct_rules = {
        'allowedKinds': ('text', 'image', 'audio'),
        'maxImages': 4,
        'videoModes': ('reference', 'first_frame'),
        'generateAudioOptions': (True, False),
        'audioReferenceStandalone': True,
        'referenceImageResolutions': ('720P', '1080P'),
        'videoCapabilities': {
            'defaultResolution': '720P',
            'outputs': [{'resolution': '720P', 'durations': [5, 10]}],
        },
        'aspectRatios': ('16:9',),
    }
    assert resolve_video_shot_frame_binding(direct_rules) == ('reference', 'reference')
    assert resolve_default_video_resolution(direct_rules, video_mode='reference', has_image_refs=True) == '720P'
    assert _adapt_video_parameters('9:16', 4.0, direct_rules) == ('16:9', 5.0, True, 'model_capability_aligned')

    direct_batch, direct_preview = prepare_storyboard(
        locked_snap,
        plan,
        mode='progressive_workflow',
        video_model_config=direct_video_model,
    )
    assert direct_preview['resolvedCapabilities']['videoModel']['directReferenceVideo'] is True
    assert direct_preview['shots'][0]['imageItemId'] is None
    assert direct_preview['shots'][0]['videoItemId'] is not None
    direct_pinned = [
        ref
        for op in direct_batch.payload.operations
        if op.type == 'canvas.createGeneration'
        for ref in op.payload.references
        if isinstance(ref, PinnedReference)
    ]
    assert direct_pinned and direct_pinned[0].sourceVersion == CanvasItemVersion(
        objectType='canvas_item',
        id=persisted_subj.id,
        revision=persisted_subj.revision,
    )

    oversized_plan = one_scene(
        'Too Long',
        'Scene 1',
        scene_id='1-1',
        overview='Single 18s unsplittable shot.',
        shots=(
            make_shot(
                '1-1-01',
                18000,
                'Continuous 18-second aerial shot.',
                src.id,
                'L1',
                firstFrame='Aerial view over desert ridge.',
                actionAndLanding='Helicopter rises into the clouds.',
            ),
        ),
    )
    l5 = run_l5_gate_checklist(oversized_plan, snapshot=locked_snap, locale='en-US')
    assert l5.passed is False
    assert any(item.code == 'l5_clip_duration_infeasible' and item.severity == 'blocker' for item in l5.items)


def test_stream_unexpected_producer_error_emits_typed_localized_error_frame():
    from fastapi import FastAPI
    from opendirector_api.storyboard import storyboard_routes

    pid = uuid4()

    async def crashing_stream(_prepared):
        yield {'type': 'anchoring_done', 'parseMode': 'llm', 'totalSegments': 1}
        raise RuntimeError('unexpected provider serialization crash')

    service = Mock(
        prepare_draft_context=Mock(return_value={'wroteTextAsset': False}),
        stream_prepared_draft=crashing_stream,
    )
    app = FastAPI()
    app.include_router(storyboard_routes(None, Mock(), service=service))

    with TestClient(app) as client:
        en_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'text': 'Scene 1'},
            headers={'Accept-Language': 'en-US'},
        )
        assert en_resp.status_code == 200
        en_frames = [json.loads(line) for line in en_resp.text.splitlines() if line.strip()]
        assert [f['type'] for f in en_frames] == ['anchoring_done', 'error']
        assert en_frames[1]['code'] == 'storyboard_stream_failed'
        assert en_frames[1]['status'] == 500
        assert 'failed unexpectedly' in en_frames[1]['detail'].lower()
        assert not any('\u4e00' <= ch <= '\u9fff' for ch in en_frames[1]['detail'])

        zh_resp = client.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'text': 'Scene 1'},
            headers={'Accept-Language': 'zh-CN'},
        )
        zh_frames = [json.loads(line) for line in zh_resp.text.splitlines() if line.strip()]
        assert zh_frames[-1]['type'] == 'error'
        assert zh_frames[-1]['code'] == 'storyboard_stream_failed'
        assert '流式拆镜' in zh_frames[-1]['detail']

    async def verify_full_queue_disconnect():
        producer_finished = asyncio.Event()
        disconnect_event = asyncio.Event()
        emitted = 0

        async def flood_stream(_prepared):
            nonlocal emitted
            try:
                for idx in range(120):
                    emitted += 1
                    yield {'type': 'llm_delta', 'attempt': 1, 'receivedChars': idx}
                await asyncio.sleep(10)
            finally:
                producer_finished.set()

        flood_service = Mock(
            prepare_draft_context=Mock(return_value={'wroteTextAsset': False}),
            stream_prepared_draft=flood_stream,
        )
        flood_app = FastAPI()
        flood_app.include_router(storyboard_routes(None, Mock(), service=flood_service))

        request_sent = False

        async def receive():
            nonlocal request_sent
            if not request_sent:
                request_sent = True
                return {'type': 'http.request', 'body': b'{"text":"Scene 1"}', 'more_body': False}
            await disconnect_event.wait()
            return {'type': 'http.disconnect'}

        sent_chunks = 0

        async def send(message):
            nonlocal sent_chunks
            if message['type'] == 'http.response.body' and message.get('body'):
                sent_chunks += 1
                if sent_chunks == 1:
                    await asyncio.sleep(0.05)
                    disconnect_event.set()

        scope = {
            'type': 'http',
            'asgi': {'version': '3.0'},
            'http_version': '1.1',
            'method': 'POST',
            'scheme': 'http',
            'path': f'/api/creation/projects/{pid}/storyboard/draft/stream',
            'raw_path': f'/api/creation/projects/{pid}/storyboard/draft/stream'.encode(),
            'query_string': b'',
            'headers': [(b'content-type', b'application/json')],
            'client': ('127.0.0.1', 50000),
            'server': ('127.0.0.1', 8000),
        }
        await asyncio.wait_for(flood_app(scope, receive, send), timeout=2.0)
        await asyncio.wait_for(producer_finished.wait(), timeout=1.0)
        assert emitted > 64

    asyncio.run(verify_full_queue_disconnect())


def test_malformed_draft_payloads_and_invalid_ids_return_422_without_side_effects(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    src = import_project_file(store, pid, session, 'base.md', b'Scene 1\nLin: Hello.\n')
    llm_calls = 0

    def spy_completer(_cfg, _req):
        nonlocal llm_calls
        llm_calls += 1
        return '{}'

    configs = ModelConfigs(store.local.repository)
    configs.save(
        'agent',
        'http://127.0.0.1:19999/v1',
        'deepseek-flash',
        'sk-test',
        connection_type='api',
        protocol='openai',
        capability_auto_check=False,
    )
    app = create_app(store.local)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session, 'Accept-Language': 'en-US'}
    base_url = f'/api/creation/projects/{pid}/storyboard'
    before_assets = store.snapshot(pid).assets

    with TestClient(app, headers=headers) as client:
        for bad_draft in ({'bad': True}, 'not-json'):
            place_res = client.post(
                f'{base_url}/place',
                json={'confirmedVersion': str(uuid4()), 'draft': bad_draft},
            )
            assert place_res.status_code == 422
            assert place_res.json()['code'] == 'storyboard_draft'

            diff_res = client.post(
                f'{base_url}/diff',
                json={
                    'version': str(uuid4()),
                    'changes': [{'itemId': str(uuid4()), 'text': 'Updated\n\n[1] L1'}],
                    'draft': bad_draft,
                },
            )
            assert diff_res.status_code == 422
            assert diff_res.json()['code'] == 'storyboard_draft'

        for bad_draft_req in (
            {'assetIds': [str(src.id), 'not-a-uuid']},
            {'assetId': 'not-a-uuid', 'text': 'Scene 2\nLin: Unsaved.'},
            {'text': 'Scene 2\nLin: Unsaved.', 'llmModelConfigId': 'bad-model-id'},
            {'text': 'Scene 2\nLin: Unsaved.', 'style': {'imageModelConfigId': 'bad-image-id'}},
        ):
            r_sync = client.post(f'{base_url}/draft', json=bad_draft_req)
            assert r_sync.status_code == 422
            r_stream = client.post(f'{base_url}/draft/stream', json=bad_draft_req)
            assert r_stream.status_code == 422

    assert llm_calls == 0
    assert store.snapshot(pid).assets == before_assets


def test_saved_cli_drafts_recover_across_preview_cache_loss_and_legacy_text_only_files(tmp_path, monkeypatch):
    store, pid, session = make_project_case(tmp_path)
    _, ids = save_mock_configs(store.local.repository)
    src = import_project_file(store, pid, session, 'legacy.md', b'## Scene 1 Pier\nJo: Ready.\n')

    legacy_plan = one_scene(
        'Legacy Harbor',
        'Pier',
        overview='Harbor at dusk.',
        shots=(make_shot('01', 4000, 'Jo checks the mooring rope.', src.id, 'L1'),),
    )
    legacy_batch, legacy_preview = prepare_storyboard(store.snapshot(pid), legacy_plan, mode='text_only')
    legacy_file = tmp_path / 'legacy_text_draft.json'
    legacy_file.write_text(legacy_batch.model_dump_json(), encoding='utf-8')

    base_args = ['--project', str(pid), 'canvas']
    with monkeypatch.context() as warm_mp:
        fresh_client = TestClient(create_app(LocalProjects(tmp_path)), headers={'X-OpenDirector-Request': '1'})
        runner, _ = _route_cli(warm_mp, fresh_client, session)
        legacy_placed = runner.invoke(
            cli.app,
            [*base_args, 'storyboard-place', '--file', str(legacy_file), '--confirmed-version', legacy_preview['version']],
        )
        assert legacy_placed.exit_code == 0, legacy_placed.output
        assert json.loads(legacy_placed.output)['status'] == 'applied'

        blocked_legacy_plan = one_scene(
            'Blocked Harbor',
            'Pier',
            overview='Oversized single shot.',
            shots=(make_shot('01', 18000, 'Continuous 18-second take.', src.id, 'L1'),),
        )
        blocked_legacy_batch, blocked_legacy_prev = prepare_storyboard(
            CreationProjects(LocalProjects(tmp_path)).snapshot(pid),
            blocked_legacy_plan,
            mode='text_only',
        )
        blocked_legacy_file = tmp_path / 'blocked_legacy.json'
        blocked_legacy_file.write_text(blocked_legacy_batch.model_dump_json(), encoding='utf-8')
        blocked_res = runner.invoke(
            cli.app,
            [
                *base_args,
                'storyboard-place',
                '--file',
                str(blocked_legacy_file),
                '--confirmed-version',
                blocked_legacy_prev['version'],
            ],
        )
        assert blocked_res.exit_code != 0 and isinstance(blocked_res.exception, ProjectError)
        assert blocked_res.exception.code == 'storyboard_l5_blocked'

        wb_plan = _static_shot_plan(src.id, ids, blocker=False)
        wb_plan_file = tmp_path / 'wb_plan.json'
        wb_draft_file = tmp_path / 'wb_draft.json'
        rich_text_draft_file = tmp_path / 'rich_text_draft.json'
        wb_plan_file.write_text(wb_plan.model_dump_json(), encoding='utf-8')
        rich_text_prev = runner.invoke(
            cli.app,
            [*base_args, 'storyboard-preview', '--file', str(wb_plan_file), '--mode', 'text_only', '--save', str(rich_text_draft_file)],
        )
        assert rich_text_prev.exit_code == 0, rich_text_prev.output
        rich_text_ver = json.loads(rich_text_prev.output)['version']

        wb_prev = runner.invoke(
            cli.app,
            [*base_args, 'storyboard-preview', '--file', str(wb_plan_file), '--mode', 'workbench_workflow', '--save', str(wb_draft_file)],
        )
        assert wb_prev.exit_code == 0, wb_prev.output
        wb_ver = json.loads(wb_prev.output)['version']

    state_dir = store.local.repository / 'storyboard-state'
    for state_file in state_dir.glob('*.json'):
        if state_file.name.startswith(('preview-', 'draft-')):
            state_file.unlink()

    with monkeypatch.context() as cold_mp:
        cold_client = TestClient(create_app(LocalProjects(tmp_path)), headers={'X-OpenDirector-Request': '1'})
        cold_runner, _ = _route_cli(cold_mp, cold_client, session)
        rich_text_placed = cold_runner.invoke(
            cli.app,
            [*base_args, 'storyboard-place', '--file', str(rich_text_draft_file), '--confirmed-version', rich_text_ver],
        )
        assert rich_text_placed.exit_code == 0, rich_text_placed.output
        assert json.loads(rich_text_placed.output)['status'] == 'applied'

    store2, pid2, session2 = make_project_case(tmp_path / 'case2')
    _, ids2 = save_mock_configs(store2.local.repository)
    src2 = import_project_file(store2, pid2, session2, 'wb2.md', b'## Scene 1 Pier\nJo: Ready.\n')
    wb_plan2 = _static_shot_plan(src2.id, ids2, blocker=False)
    wb_plan2_file = tmp_path / 'wb_plan2.json'
    wb_draft2_file = tmp_path / 'wb_draft2.json'
    wb_plan2_file.write_text(wb_plan2.model_dump_json(), encoding='utf-8')
    base_args2 = ['--project', str(pid2), 'canvas']
    with monkeypatch.context() as warm2_mp:
        warm2_client = TestClient(create_app(LocalProjects(tmp_path / 'case2')), headers={'X-OpenDirector-Request': '1'})
        warm2_runner, _ = _route_cli(warm2_mp, warm2_client, session2)
        wb_prev2 = warm2_runner.invoke(
            cli.app,
            [*base_args2, 'storyboard-preview', '--file', str(wb_plan2_file), '--mode', 'workbench_workflow', '--save', str(wb_draft2_file)],
        )
        assert wb_prev2.exit_code == 0, wb_prev2.output
        wb_ver2 = json.loads(wb_prev2.output)['version']

    for preview_file in (store2.local.repository / 'storyboard-state').glob('preview-*.json'):
        preview_file.unlink()

    with monkeypatch.context() as cold2_mp:
        cold2_client = TestClient(create_app(LocalProjects(tmp_path / 'case2')), headers={'X-OpenDirector-Request': '1'})
        cold2_runner, _ = _route_cli(cold2_mp, cold2_client, session2)
        wb_placed = cold2_runner.invoke(
            cli.app,
            [*base_args2, 'storyboard-place', '--file', str(wb_draft2_file), '--confirmed-version', wb_ver2],
        )
    assert wb_placed.exit_code == 0, wb_placed.output
    wb_receipt = json.loads(wb_placed.output)
    assert wb_receipt['status'] == 'applied'
    assert wb_receipt['readbackVerification']['passed'] is True

    service_recover = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path / 'case2')))
    _, repreview = service_recover.preview_storyboard(pid2, wb_plan2, mode='workbench_workflow')
    assert repreview.get('committedPlacement') is not None
    assert repreview['committedPlacement']['confirmedVersion'] == wb_ver2

    store3, pid3, session3 = make_project_case(tmp_path / 'case3')
    _, ids3 = save_mock_configs(store3.local.repository)
    src3 = import_project_file(store3, pid3, session3, 'legacy_rich.md', b'## Scene 1 Pier\nJo: Ready.\n')
    legacy_rich_base = _static_shot_plan(src3.id, ids3, blocker=False)
    legacy_rich_shot = legacy_rich_base.scenes[0].shots[0].model_copy(
        update={
            'sources': (
                legacy_rich_base.scenes[0].shots[0].sources[0].model_copy(
                    update={'excerpt': 'Jo checks the rope by the pier.'}
                ),
            )
        }
    )
    legacy_rich_plan = legacy_rich_base.model_copy(
        update={'scenes': (legacy_rich_base.scenes[0].model_copy(update={'shots': (legacy_rich_shot,)}),)}
    )
    service3 = CreationStoryboardService(CreationProjects(LocalProjects(tmp_path / 'case3')))
    _, env_rich_prev = service3.preview_storyboard(pid3, legacy_rich_plan, mode='text_only', include_draft=True)
    env_rich_file = tmp_path / 'envelope_rich_text.json'
    env_rich_file.write_text(json.dumps(env_rich_prev['draft']), encoding='utf-8')

    blocked_style_plan = legacy_rich_plan.model_copy(
        update={
            'style': DramaStyleSpec(stylePreset='none', minClipDurationMs=4000, maxClipDurationMs=5000),
            'scenes': (
                legacy_rich_plan.scenes[0].model_copy(
                    update={'shots': (legacy_rich_shot.model_copy(update={'durationMs': 6000}),)}
                ),
            ),
        }
    )
    bare_blocked_batch, env_blocked_prev = service3.preview_storyboard(
        pid3,
        blocked_style_plan,
        mode='text_only',
        include_draft=True,
    )
    blocked_codes = {it['code'] for it in env_blocked_prev['l5Checklist']['items'] if it['severity'] == 'blocker'}
    assert {'l4_exceeds_max_clip_duration', 'l5_clip_duration_infeasible'} <= blocked_codes
    env_blocked_file = tmp_path / 'envelope_blocked_rich_text.json'
    env_blocked_file.write_text(json.dumps(env_blocked_prev['draft']), encoding='utf-8')
    bare_blocked_file = tmp_path / 'bare_blocked_rich_text.json'
    bare_blocked_file.write_text(bare_blocked_batch.model_dump_json(), encoding='utf-8')

    causal_blocked_plan = _static_shot_plan(src3.id, ids3, blocker=True)
    bare_causal_batch, causal_prev = service3.preview_storyboard(
        pid3,
        causal_blocked_plan,
        mode='text_only',
        include_draft=True,
    )
    assert any(
        it['code'] == 'l4_no_causal_progression' and it['severity'] == 'blocker'
        for it in causal_prev['l5Checklist']['items']
    )

    assert service3._state_dir is not None
    unlinked = list(service3._state_dir.glob('*.json'))
    assert len(unlinked) >= 3
    for state_file in unlinked:
        state_file.unlink()

    base_args3 = ['--project', str(pid3), 'canvas']
    with monkeypatch.context() as cold3_mp:
        cold3_client = TestClient(create_app(LocalProjects(tmp_path / 'case3')), headers={'X-OpenDirector-Request': '1'})
        cold3_runner, _ = _route_cli(cold3_mp, cold3_client, session3)

        blocked_env_res = cold3_client.post(
            f'/api/creation/projects/{pid3}/storyboard/place',
            headers={'X-OpenDirector-Session': session3},
            json={
                'confirmedVersion': env_blocked_prev['version'],
                'mode': 'text_only',
                'draft': env_blocked_prev['draft'],
            },
        )
        assert blocked_env_res.status_code == 422
        assert blocked_env_res.json()['code'] == 'storyboard_l5_blocked'

        for stripped_batch, stripped_ver in (
            (bare_blocked_batch, env_blocked_prev['version']),
            (bare_causal_batch, causal_prev['version']),
        ):
            stripped_res = cold3_client.post(
                f'/api/creation/projects/{pid3}/storyboard/place',
                headers={'X-OpenDirector-Session': session3},
                json={
                    'confirmedVersion': stripped_ver,
                    'mode': 'text_only',
                    'draft': stripped_batch.model_dump(mode='json'),
                },
            )
            assert stripped_res.status_code in {409, 422}
            assert stripped_res.json()['code'] == 'preview_expired'

        for bad_title in ('Shot · NaN s', 'Shot · inf s', 'Shot · invalid s'):
            malformed_dict = bare_blocked_batch.model_dump(mode='json')
            malformed_dict['payload']['operations'][-1]['payload']['item']['title'] = bad_title
            malformed_batch = type(bare_blocked_batch).model_validate(malformed_dict)
            malformed_ver = str(uuid5(malformed_batch.projectId, digest(malformed_batch)))
            for loc_header, expect_cjk in (('zh-CN', True), ('en-US', False)):
                malformed_res = cold3_client.post(
                    f'/api/creation/projects/{pid3}/storyboard/place',
                    headers={
                        'X-OpenDirector-Session': session3,
                        'Accept-Language': loc_header,
                    },
                    json={
                        'confirmedVersion': malformed_ver,
                        'mode': 'text_only',
                        'draft': malformed_batch.model_dump(mode='json'),
                    },
                )
                assert malformed_res.status_code == 422
                body_json = malformed_res.json()
                assert body_json['code'] == 'storyboard_draft'
                has_cjk = any('\u4e00' <= ch <= '\u9fff' for ch in body_json['detail'])
                assert has_cjk is expect_cjk

        env_rich_placed = cold3_runner.invoke(
            cli.app,
            [
                *base_args3,
                'storyboard-place',
                '--file',
                str(env_rich_file),
                '--confirmed-version',
                env_rich_prev['version'],
            ],
        )
    assert env_rich_placed.exit_code == 0, env_rich_placed.output
    env_rich_receipt = json.loads(env_rich_placed.output)
    assert env_rich_receipt['status'] == 'applied'
    assert env_rich_receipt['readbackVerification']['passed'] is True


def test_storyboard_draft_and_rebreak_enforce_editing_lease_for_existing_assets(tmp_path, monkeypatch):
    import opendirector.application.creation.creation_storyboard as creation_storyboard_module
    from opendirector.application.creation.creation_storyboard import StoryboardRebreakSegmentRequest

    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    script = import_project_file(store, pid, session, 'lease.md', '第一场 走廊\n陈默：快走！\n'.encode('utf-8'))
    draft = service.draft_from_script(pid, asset_id=script.id, parse_mode='rule', session=session)
    plan = Storyboard.model_validate(draft['storyboard'])
    rebreak = StoryboardRebreakSegmentRequest(
        storyboard=plan, segmentId=plan.l3Segments[0].id, parseMode='rule',
    )
    draft_path = service._state_dir / f'draft-{pid}.json'
    persisted_before = draft_path.read_bytes()

    for call in (
        lambda: service.draft_from_script(pid, asset_id=script.id, parse_mode='rule'),
        lambda: service.prepare_draft_context(pid, asset_id=script.id, parse_mode='rule'),
        lambda: service.rebreak_segment(pid, rebreak),
    ):
        with pytest.raises(ProjectError) as missing:
            call()
        assert missing.value.status == 409
    assert draft_path.read_bytes() == persisted_before

    http = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1'})
    denied = http.post(
        f'/api/creation/projects/{pid}/storyboard/rebreak-segment',
        json=rebreak.model_dump(mode='json'),
    )
    assert denied.status_code == 409
    assert draft_path.read_bytes() == persisted_before

    with store.local.transaction() as db:
        db.execute('UPDATE sessions SET expires=0 WHERE project_id=?', (str(pid),))
    for call in (
        lambda: service.draft_from_script(pid, asset_id=script.id, parse_mode='rule', session=session),
        lambda: service.prepare_draft_context(pid, asset_id=script.id, parse_mode='rule', session=session),
        lambda: service.rebreak_segment(pid, rebreak, session=session),
    ):
        with pytest.raises(ProjectError) as expired:
            call()
        assert expired.value.status == 409
        assert expired.value.code == 'session_expired'
    assert draft_path.read_bytes() == persisted_before

    stream_session = str(uuid4())
    store.open(pid, stream_session)
    ctx = service.prepare_draft_context(pid, asset_id=script.id, parse_mode='rule', session=stream_session)

    async def stream_after_expiry():
        events = service.stream_prepared_draft(ctx)
        first = await anext(events)
        assert first['type'] == 'anchoring_done'
        with store.local.transaction() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE project_id=?', (str(pid),))
        with pytest.raises(ProjectError) as expired_stream:
            async for _ in events:
                pass
        assert expired_stream.value.code == 'session_expired'

    asyncio.run(stream_after_expiry())
    assert draft_path.read_bytes() == persisted_before

    draft_session = str(uuid4())
    store.open(pid, draft_session)
    original_rule_build = creation_storyboard_module.build_rule_draft_storyboard

    def expire_during_rule_build(*args, **kwargs):
        with store.local.transaction() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE project_id=?', (str(pid),))
        return original_rule_build(*args, **kwargs)

    monkeypatch.setattr(creation_storyboard_module, 'build_rule_draft_storyboard', expire_during_rule_build)
    with pytest.raises(ProjectError) as expired_before_save:
        service.draft_from_script(pid, asset_id=script.id, parse_mode='rule', session=draft_session)
    assert expired_before_save.value.code == 'session_expired'
    assert draft_path.read_bytes() == persisted_before
    monkeypatch.setattr(creation_storyboard_module, 'build_rule_draft_storyboard', original_rule_build)

    rebreak_session = str(uuid4())
    store.open(pid, rebreak_session)
    original_rebreak = creation_storyboard_module.rebreak_l3_segment

    def expire_during_rebreak(*args, **kwargs):
        with store.local.transaction() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE project_id=?', (str(pid),))
        return original_rebreak(*args, **kwargs)

    monkeypatch.setattr(creation_storyboard_module, 'rebreak_l3_segment', expire_during_rebreak)
    with pytest.raises(ProjectError) as expired_rebreak:
        service.rebreak_segment(pid, rebreak, session=rebreak_session)
    assert expired_rebreak.value.code == 'session_expired'
    assert draft_path.read_bytes() == persisted_before


def test_rebreak_uses_submitted_storyboard_source_ids_not_saved_draft(tmp_path):
    from opendirector.application.creation.creation_storyboard import StoryboardRebreakSegmentRequest

    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    first = import_project_file(store, pid, session, 'first.md', b'# First\n## Scene 1\nAva: One.\n')
    second = import_project_file(store, pid, session, 'second.md', b'# Second\n## Scene 2\nBen: Two.\n')
    third = import_project_file(store, pid, session, 'third.md', b'# Third\n## Scene 3\nCara: Three.\n')
    draft_a = service.draft_from_script(pid, asset_id=first.id, parse_mode='rule', session=session)
    plan = Storyboard.model_validate(draft_a['storyboard'])
    scene = plan.scenes[0]
    first_shot = scene.shots[0].model_copy(update={
        'sources': (
            Citation(assetId=second.id, locator='L2'),
            Citation(assetId=first.id, locator='L1'),
        ),
    })
    plan = plan.model_copy(update={
        'scenes': (scene.model_copy(update={'shots': (first_shot, *scene.shots[1:])}),),
    })

    service.draft_from_script(pid, asset_id=third.id, parse_mode='rule', session=session)
    assert service._read_state_json(f'draft-{pid}.json')['sourceAssetIds'] == [str(third.id)]

    response = service.rebreak_segment(
        pid,
        StoryboardRebreakSegmentRequest(
            storyboard=plan, segmentId=plan.l3Segments[0].id, parseMode='rule',
        ),
        session=session,
    )
    saved = service._read_state_json(f'draft-{pid}.json')
    assert saved['sourceAssetIds'] == [str(second.id), str(first.id)]
    assert response['readbackVerification']['passed'] is True

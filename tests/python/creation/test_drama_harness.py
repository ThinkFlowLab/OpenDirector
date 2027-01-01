import asyncio
from contextlib import closing
import json
from uuid import UUID, uuid4

import httpx
import pytest
from drama_fixtures import (
    import_project_file,
    llm_asset,
    llm_segment,
    llm_shot,
    local_model,
    make_asset,
    make_shot,
    png_bytes,
    save_mock_configs,
    sheet_bytes,
)
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from opendirector.application.creation.creation_canvas import asset_ref
from opendirector.application.creation.creation_storyboard import CreationStoryboardService
from opendirector.domain.creation.base import ObjectVersion
from opendirector.domain.creation.storyboard import Storyboard
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.event_hub import ProjectEventHub
from opendirector_api.main import create_app
from opendirector_api.storyboard import register_storyboard_routes
from test_creation_canvas_service import make_project_case, send

pytestmark = pytest.mark.cpu


def _storyboard_client(service):
    app = FastAPI()
    app.include_router(register_storyboard_routes(
        APIRouter(prefix='/api/creation'), service.projects, ProjectEventHub(), service=service, configs=service.configs,
    ))
    return TestClient(app)


def _stream_events(service, pid, session, asset, **options):
    with _storyboard_client(service) as client:
        response = client.post(
            f'/api/creation/projects/{pid}/storyboard/draft/stream',
            json={'assetId': str(asset.id), 'parseMode': 'llm', **options},
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': session},
        )
        assert response.status_code == 200, response.text
        assert 'application/x-ndjson' in response.headers['content-type']
        return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def _agent_model(configs, model, token, url='http://127.0.0.1:19999/v1'):
    return configs.save('agent', url, model, token, connection_type='api', protocol='openai',
                        capability_auto_check=False)


@pytest.fixture
def station_script(tmp_path):
    store, pid, session = make_project_case(tmp_path)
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
    script_asset = import_project_file(store, pid, session, 'ep01_train.md', narrative_script.encode('utf-8'))
    return store, pid, session, ModelConfigs(store.local.repository), script_asset


def _station_reply(request, *, broken):
    segments = json.loads(request.messages[1]['content'].split(':\n', 1)[1])['segments']
    action = [s['id'] for s in segments if s['kind'] != 'dialogue']
    question, reply = [s['id'] for s in segments if s['kind'] == 'dialogue']
    shots = [
        dict(
            number='01', durationMs=3000, sceneKey='scene_hall', segmentIds=action,
            characterKeys=['char_linxia', 'char_chenzhou'], propKeys=['prop_ticket'],
            visualPrompt='旧车站候车厅，林夏的指尖抵住木桌上的旧纸质车票。',
            motionPrompt='镜头缓推，林夏把旧纸质车票顺着木桌推到陈舟面前后收回手。',
            soundCue='暴雨敲打高窗与广播检票提示音',
        ),
        dict(
            number='02', durationMs=5500, sceneKey='scene_hall', segmentIds=[question],
            characterKeys=['char_chenzhou', 'char_linxia'], propKeys=['prop_ticket'],
            visualPrompt='过肩近景，陈舟垂眼盯着桌上的旧纸质车票。',
            motionPrompt='镜头缓慢推近，陈舟猛然抬眼直视林夏并开口质问。',
            speakerKey='char_chenzhou', dialogue='你找了我整整三年，就是为了把这张票塞给我？',
        ),
        dict(
            number='03', durationMs=5500, sceneKey='scene_hall', segmentIds=[reply],
            characterKeys=['char_linxia'], propKeys=[], visualPrompt='特写，林夏微垂眼帘，眼眶泛红。',
            motionPrompt='林夏低头轻声说完台词后抿紧嘴唇，抬眼凝视。',
            speakerKey='char_linxia', dialogue='三年前那趟车我没能上车，今晚你不能再错过了。',
        ),
    ]
    if broken:
        shots[0]['segmentIds'] = ['seg_999']
        shots.pop()
    return json.dumps({
        'title': '第1集 末班车对峙', 'overview': '暴雨夜，林夏把旧纸质车票推给陈舟。',
        'assets': [
            llm_asset('char_linxia', 'character', '林夏', description='深灰风衣，短发微湿。',
                      voicePrompt='25岁清冷克制女声，语速偏缓，尾音微颤'),
            llm_asset('char_chenzhou', 'character', '陈舟', description='黑色夹克，轮廓分明。', voicePrompt='低沉男声'),
            llm_asset('scene_hall', 'scene', '旧车站候车厅', description='高窗雨影与冷白顶灯'),
            llm_asset('prop_ticket', 'prop', '旧纸质车票', description='印有“南城 {末班}”字样的泛黄硬纸车票'),
        ],
        'scenes': [{'title': '第1场 夜 内 旧车站候车厅', 'shots': shots}],
    }, ensure_ascii=False)


def test_unconfigured_and_wrong_kind_models_report_bilingual_errors(station_script):
    store, pid, session, configs, script_asset = station_script
    svc_no_llm = CreationStoryboardService(store, configs)
    auto_no_llm = svc_no_llm.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', session=session, locale='zh-CN')
    assert auto_no_llm['breakdownMeta']['engine'] == 'rule'
    assert auto_no_llm['breakdownMeta']['harnessValidated'] is True

    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    with closing(TestClient(create_app(store.local), headers=headers)) as client:
        for locale, term in [('zh-CN', '语言模型'), ('en-US', 'language model')]:
            response = client.post(
                f'/api/creation/projects/{pid}/storyboard/draft',
                headers={'Accept-Language': locale},
                json={'assetId': str(script_asset.id), 'parseMode': 'llm'},
            )
            assert response.status_code == 409
            assert response.json()['code'] == 'storyboard_llm_unconfigured'
            assert term in response.json()['detail'].lower()

    img_cfg = local_model(configs, 'image', 'MiniMax-H3-Image', 'http://127.0.0.1:19999/v1', protocol=None)

    with pytest.raises(ProjectError) as bad_model_exc:
        svc_no_llm.draft_from_script(
            pid,
            asset_id=script_asset.id,
            parse_mode='llm',
            llm_model_config_id=UUID(img_cfg['id']),
            session=session,
            locale='en-US',
        )
    assert bad_model_exc.value.status == 422
    assert bad_model_exc.value.code == 'storyboard_llm_invalid_model'


def test_repair_resolves_missing_dialogue_and_invalid_citations(station_script):
    store, pid, session, configs, script_asset = station_script
    _agent_model(configs, 'deepseek-v4-pro', 'sk-test-pro')
    flash_cfg = _agent_model(configs, 'deepseek-flash', 'sk-test-flash')
    llm_calls: list[tuple[str, list[dict]]] = []

    def repair_mock_completer(cfg: dict, req) -> str:
        messages = list(req.messages)
        llm_calls.append((cfg['modelId'], messages))
        initial = len(llm_calls) == 1
        payload = _station_reply(req, broken=initial)
        if initial:
            return '<think>initial draft with errors</think>\n```json\n' + payload + '\n```'
        return payload

    svc_repair = CreationStoryboardService(store, configs, llm_complete=repair_mock_completer)
    draft_repaired = svc_repair.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', session=session, locale='zh-CN')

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


def test_explicit_model_preserves_spreadsheet_rows_and_duration_warnings(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')
    pro_cfg = _agent_model(configs, 'deepseek-v4-pro', 'sk-test-pro')
    shot_xlsx_bytes = sheet_bytes(
        ('场次', '镜号', '时长(秒)', '画面描述', '说话人', '台词'),
        (
            '第一场 候车厅', 'S1-A', '2s', '特写旧车票推过桌面', '林夏',
            '这张末班车票我替你留了整整三年，今天无论如何你都必须带着它离开这座城市！',
        ),
        ('第一场 候车厅', 'S1-B', '3.5s', '陈舟猛然抬头', '陈舟', '我不走。'),
    )
    table_asset = import_project_file(store, pid, session, 'shots.xlsx', shot_xlsx_bytes)

    def table_mock_completer(cfg: dict, req) -> str:
        return json.dumps(
            {
                'title': '候车厅分镜表',
                'overview': '双镜紧凑对峙。',
                'assets': [
                    llm_asset(
                        'char_linxia', 'character', '林夏', description='深灰风衣短发女青年', voicePrompt='坚定女声',
                    ),
                    llm_asset('char_chenzhou', 'character', '陈舟', description='黑夹克男青年', voicePrompt='低沉男声'),
                    llm_asset('scene_1', 'scene', '候车厅', description='旧车站候车厅木桌'),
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
        session=session,
        locale='zh-CN',
    )
    assert table_draft['breakdownMeta']['modelName'] == 'deepseek-v4-pro'
    table_sb = Storyboard.model_validate(table_draft['storyboard'])
    assert [sh.number for sh in table_sb.scenes[0].shots] == ['S1-A', 'S1-B']
    assert table_sb.scenes[0].shots[0].durationMs == 2000
    assert table_sb.scenes[0].shots[0].sources[0].locator == '分镜!R2'
    assert len(table_draft['timingWarnings']) == 1
    assert table_draft['timingWarnings'][0]['shotNumber'] == 'S1-A'


def test_provider_failure_falls_back_only_in_auto_mode(station_script):
    store, pid, session, configs, script_asset = station_script
    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

    def failing_completer(cfg: dict, req) -> str:
        raise RuntimeError('upstream timeout')

    svc_fail = CreationStoryboardService(store, configs, llm_complete=failing_completer)
    fallback_res = svc_fail.draft_from_script(pid, asset_id=script_asset.id, parse_mode='auto', session=session, locale='zh-CN')
    assert fallback_res['breakdownMeta']['engine'] == 'rule_fallback'
    assert fallback_res['breakdownMeta']['modelName'] == 'deepseek-flash'
    assert len(fallback_res['breakdownMeta']['notes']) >= 1

    with pytest.raises(ProjectError) as strict_fail_exc:
        svc_fail.draft_from_script(pid, asset_id=script_asset.id, parse_mode='llm', session=session, locale='en-US')
    assert strict_fail_exc.value.code == 'storyboard_llm_failed'
    assert 'deepseek-flash' in str(strict_fail_exc.value)


def test_ndjson_streaming_storyboard_draft_and_incremental_scanner(station_script):
    store, pid, session, configs, script_asset = station_script

    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    with closing(TestClient(create_app(store.local), headers=headers)) as client_no_llm:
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

    attempts = 0

    async def mock_token_stream(cfg: dict, req):
        nonlocal attempts
        attempts += 1
        yield {'type': 'thinking'}
        payload = _station_reply(req, broken=attempts == 1)
        full_json = '<think>拆解场次与分镜锚点...</think>\n' + payload

        step = 9
        for idx in range(0, len(full_json), step):
            yield full_json[idx:idx + step]

    svc_stream = CreationStoryboardService(store, configs, llm_stream=mock_token_stream)
    events = _stream_events(svc_stream, pid, session, script_asset, llmModelConfigId=flash_cfg['id'])

    assert attempts == 2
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
    err_events = _stream_events(svc_broken, pid, session, script_asset)
    assert err_events[0]['type'] == 'anchoring_done'
    assert err_events[-1]['type'] == 'error'
    assert err_events[-1]['code'] == 'storyboard_llm_failed'


@pytest.mark.parametrize('bound', [True, False])
def test_rebreak_targets_only_the_requested_segment_with_repeated_shot_numbers(bound):
    from opendirector.application.creation.drama_llm_harness import rebreak_l3_segment
    from opendirector.domain.creation.drama_script import L3Segment, Scene

    def shot(key):
        return make_shot('01', 4000, key, uuid4(), key, shotKey=key, firstFrame=key,
                         actionAndLanding=key, segmentId=key if bound or key != 'B' else None)

    plan = Storyboard(
        title='Journey', overview='Journey', assets=(make_asset('char_01', 'character', 'Lin'),),
        scenes=(Scene(sceneId='1-1', title='East', shots=(shot('A'),)),
                Scene(sceneId='1-2', title='West', shots=(shot('B'), shot('C')))),
        l3Segments=tuple(L3Segment(id=k, sceneId=sc, sceneTitle=sc, event=k, shotIds=('01',))
                         for k, sc in [('A', '1-1'), ('B', '1-2'), ('C', '1-2')]),
    )
    line = 'We followed the river past the bridge and crossed the mountains. ' * 4

    def complete(_, request):
        payload = json.loads(request.messages[1]['content'])
        assert [row['firstFrame'] for row in payload['previousShotsInThisSegment']] == ['B']
        assert payload['precedingBoundaryShot']['actionAndLanding'] == 'A'
        assert payload['followingBoundaryShot']['firstFrame'] == 'C'
        return json.dumps({'shots': [{'number': '01', 'firstFrame': 'West bank', 'actionAndLanding': 'Lin speaks.',
                                      'dialogueSpec': {'speakerRef': '@char_01', 'line': line}}]})

    config = {'modelId': 'test', 'url': 'https://mock.invalid'}
    result, _ = rebreak_l3_segment(plan, 'B', config=config, parse_mode='llm', llm_complete=complete)
    rebuilt = result.scenes[1].shots[:-1]
    assert len(rebuilt) > 1 and all(sh.sources == plan.scenes[1].shots[0].sources for sh in rebuilt)
    assert [sh.shotKey for sc in result.scenes for sh in sc.shots if sh.segmentId != 'B'] == ['A', 'C']
    assert [seg.shotIds for seg in result.l3Segments] == [('01',), tuple(sh.number for sh in rebuilt), ('01',)]


def test_l1_l5_frozen_patch_ids_blast_radius_and_isolated_rebreak_segment(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import (
        next_patch_segment_id,
        next_patch_shot_id,
    )
    from opendirector.domain.creation.drama_registry import resolve_live_l2_revisions

    assert next_patch_shot_id(['1-1-06'], '1-1-06', '1-1') == '1-1-06a'
    assert next_patch_shot_id(['1-1-06', '1-1-06a'], '1-1-06', '1-1') == '1-1-06b'
    assert next_patch_segment_id(['1-1-seg1'], '1-1-seg1', '1-1') == '1-1-seg1a'

    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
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

    with _storyboard_client(svc) as client:
        rb_res = client.post(
            f'/api/creation/projects/{pid}/storyboard/rebreak-segment',
            json={
                'storyboard': sb_initial.model_dump(mode='json'),
                'segmentId': target_seg_id,
                'instruction': '拆成两镜快切',
                'llmModelConfigId': flash_cfg['id'],
            },
            headers={'Accept-Language': 'zh-CN', 'X-OpenDirector-Session': session},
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
    snap = store.snapshot(pid)
    unrelated = sb_rebroken.model_copy(update={'title': 'Other draft'})
    key = next(a.key for a in unrelated.assets if a.kind == 'character')
    assert resolve_live_l2_revisions(sb_rebroken, snap)[key] == 2
    assert resolve_live_l2_revisions(unrelated, snap)[key] == 1


def test_reused_scene_key_does_not_inherit_ready_media_from_another_placement(tmp_path):
    from drama_fixtures import one_scene
    from opendirector.domain.creation.storyboard import VideoCapabilityProfile, plan_capability_clips, reconcile_clip_anchors

    store, pid, session = make_project_case(tmp_path)
    svc = CreationStoryboardService(store, ModelConfigs(store.local.repository))
    source = import_project_file(store, pid, session, 'scene.txt', b'Morning')
    image = import_project_file(store, pid, session, 'room.png', png_bytes(), expected_kind='image')
    scene = make_asset('scene_01', 'scene', 'Room')
    plan = one_scene('Day', 'Room', overview='Morning', assets=(scene,),
                     shots=(make_shot('01', 4000, 'Morning', source.id, '1', sceneKey=scene.key),))
    ready = plan.model_copy(update={'assets': (scene.model_copy(update={'existingAsset': asset_ref(image)}),)})
    _, preview = svc.preview_storyboard(pid, ready, mode='workbench_workflow')
    svc.place_storyboard(pid, confirmed_version=UUID(preview['version']), mode='workbench_workflow',
                         storyboard=ready, session=session)
    snap = store.snapshot(pid)
    clips = plan_capability_clips(plan, VideoCapabilityProfile())
    assert reconcile_clip_anchors(ready, clips, snapshot=snap).readyAnchorKeys == (scene.key,)
    assert not reconcile_clip_anchors(plan, clips, snapshot=snap).ready
    assert not reconcile_clip_anchors(ready, clips, snapshot=snap.model_copy(update={'assets': (source,)})).ready
    _, other = svc.preview_storyboard(pid, plan, mode='workbench_workflow')
    assert not other['anchorReconciliation']['readyAnchorKeys']


def test_streaming_clamps_and_retries_excessive_output_tokens():
    from opendirector.application.creation.drama_llm_harness import (
        _resolve_drama_output_max_tokens,
        _stream_provider_sse_with_auto_clamp,
    )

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


def test_multipass_layered_streaming_continues_truncated_batches(tmp_path):
    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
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
    script_asset = import_project_file(store, pid, session, 'observatory_3sc.txt', three_scene_script.encode('utf-8'))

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
                    llm_asset(
                        'char_01', 'character', '米洛·安德森', anchor='35岁观测员，短发方脸', baseOutfit='灰色防风衣',
                    ),
                    llm_asset('char_02', 'character', '瑞雅·森田', anchor='29岁摄影师，齐肩短发', baseOutfit='蓝色夹克'),
                    llm_asset('char_03', 'character', '方辰', anchor='40岁资料员，圆框眼镜', baseOutfit='浅绿衬衫'),

                    llm_asset('char_04', 'character', '测绘员/志愿者群像', anchor='白衣测绘员与蓝衣志愿者'),
                    llm_asset('scene_01', 'scene', '岬湾观星台', anchor='圆形观星平台', spatialTopology='圆顶位于左侧'),
                    llm_asset('scene_02', 'scene', '星图校准室', anchor='带投影台的校准室', spatialTopology='投影台在中央'),
                    llm_asset('prop_01', 'prop', '长焦相机', anchor='银色长焦相机'),
                    llm_asset('prop_02', 'prop', '坐标网', anchor='半透明方格坐标网'),
                ],
                'l3Segments': [
                    llm_segment(
                        '1-1-seg1', '1-1', segs[sc_bounds[0]]['text'], function='钩子', event='瑞雅发现并排的两条亮线',
                        emotionCurve='平静→惊喜', budgetSec=16, segmentIds=[s['id'] for s in segs[:sc_bounds[1]]],
                    ),
                    llm_segment(
                        '1-2-seg1', '1-2', segs[sc_bounds[1]]['text'], function='反转',
                        event='方辰将两边拍摄的星轨重叠', emotionCurve='疑惑→惊讶', budgetSec=18,
                        segmentIds=[s['id'] for s in segs[sc_bounds[1]:sc_bounds[2]]],
                    ),
                    llm_segment(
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
                    llm_shot(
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
                    llm_shot(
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
                    llm_shot(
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
    mp_events = _stream_events(svc_mp, pid, session, script_asset, llmModelConfigId=flash_saved['id'])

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


def test_verified_multiscene_draft_and_placement_detect_missing_artifacts(tmp_path):
    from opendirector.domain.creation.drama_l1_l5 import (
        verify_draft_artifact_readback,
        verify_place_artifact_readback,
    )

    store, pid, session = make_project_case(tmp_path)
    configs, model_ids = save_mock_configs(store.local.repository)
    flash_saved = _agent_model(configs, 'deepseek-flash', 'sk-fixture')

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
    compact_asset = import_project_file(store, pid, session, 'compact_detective.txt', compact_script.encode('utf-8'))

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
                    llm_asset('char_01', 'character', '沈岚', anchor='30岁干练女调查员，短发，深灰风衣'),
                    llm_asset('char_02', 'character', '周叙', anchor='42岁档案管理员，金丝眼镜，驼色毛衣'),
                    llm_asset('scene_01', 'scene', '旧档案室', anchor='铁皮卷宗柜林立的地下档案室，冷白手电光'),
                    llm_asset('scene_02', 'scene', '档案楼走廊', anchor='昏暗水磨石长走廊，安全出口绿光'),
                    llm_asset('prop_01', 'prop', '铜钥匙', anchor='磨旧黄铜编号钥匙'),
                ],
                'l3Segments': [
                    llm_segment(
                        '1-1-seg1', '1-1', '第1场 夜 内 旧档案室', function='setup',
                        event='沈岚与周叙在旧档案室用铜钥匙确认封存底片位置', emotionCurve='警觉 -> 笃定', budgetSec=24,
                        segmentIds=[s['id'] for s in sc1_segs],
                    ),
                    llm_segment(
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
                llm_shot(
                    '1-1-01', '1-1-seg1', 6000, batch_sids[:max(1, len(batch_sids) - 1)],
                    shotSizeAndAngle='中景·侧面平视', cameraMove='缓推至人物近景',
                    subjectRefs=[{'assetKey': '@char_01'}], counterpartRefs=['@char_02'],
                    environmentRef={'assetKey': '@scene_01'}, propStateRefs=[{'assetKey': '@prop_01'}],
                    firstFrame='@scene_01 卷宗铁架间，@char_01 举起 @prop_01 定格',
                    actionAndLanding='@char_01 将 @prop_01 对准三号柜锁孔落定',
                    dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '这把铜钥匙能打开三号柜吗？'},
                    soundAndEdit='金属锁扣轻响切',
                ),
                llm_shot(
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
                llm_shot(
                    '1-2-01', '1-2-seg1', 6000, batch_sids[:max(1, len(batch_sids) - 1)],
                    shotSizeAndAngle='中近景·斜侧机位', cameraMove='急促手持跟拍',
                    subjectRefs=[{'assetKey': '@char_02'}], counterpartRefs=['@char_01'],
                    environmentRef={'assetKey': '@scene_02'}, propStateRefs=[],
                    firstFrame='@scene_02 绿光安全牌下，@char_02 侧耳听走廊拐角定格',
                    actionAndLanding='@char_02 把底片袋塞进 @char_01 口袋并推她转身落定',
                    dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                    soundAndEdit='远处皮鞋脚步回声切',
                ),
                llm_shot(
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
    ev_a1 = _stream_events(
        svc_a1, pid, session, compact_asset, llmModelConfigId=flash_saved['id'],
        style={
            'aspectRatio': '9:16', 'stylePreset': 'none', 'stylePrompt': '', 'targetEpisodeDurationSec': 90,
            'imageModelConfigId': str(model_ids['image']), 'videoModelConfigId': str(model_ids['video']),
        },
    )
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

    anchor_png_a1 = import_project_file(
        store, pid, session, 'anchor_a1.png', png_bytes('slategray'), expected_kind='image'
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

    assert not store.snapshot(pid).jobs

    defect_calls: list[str] = []

    async def defective_llm_stream(_cfg: dict, req):
        user_txt = req.messages[-1]['content']
        payload = json.loads(user_txt.split(':\n', 1)[1]) if ':\n' in user_txt else json.loads(user_txt)
        if 'segments' in payload and 'batchSourceSegments' not in payload:
            defect_calls.append('pass1')
            async for part in compact_llm_stream(_cfg, req):
                yield part
            return

        if 'sceneSourceSegments' in payload:
            defect_calls.append('scene_repair')
            rep_sids = [s['id'] for s in payload['sceneSourceSegments']]

            yield json.dumps(
                {
                    'sceneId': '1-2',
                    'shots': [
                        llm_shot(
                            '1-2-01', '1-2-seg1', 5000, rep_sids[:max(1, len(rep_sids) - 1)],
                            shotSizeAndAngle='近景·正面平视', cameraMove='固定',
                            subjectRefs=[{'assetKey': '@char_02'}], environmentRef={'assetKey': '@scene_02'},
                            firstFrame='@scene_02 走廊口，@char_02 严肃盯视前方定格',
                            actionAndLanding='@char_02 挥手催促落定',
                            dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                        ),
                        llm_shot(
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
                        llm_shot(
                            '1-1-01', '1-1-seg1', 5000, batch_sids[:max(1, len(batch_sids) - 1)],
                            shotSizeAndAngle='中景·平视', cameraMove='缓推', subjectRefs=[{'assetKey': '@char_01'}],
                            environmentRef={'assetKey': '@scene_01'},
                            firstFrame='@scene_01 架前，@char_01 举钥匙定格', actionAndLanding='@char_01 开锁落定',
                            dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': '这把铜钥匙能打开三号柜吗？'},
                        ),
                        llm_shot(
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
                        llm_shot(
                            '1-2-01', '1-2-seg1', 5000, batch_sids[:max(1, len(batch_sids) - 1)],
                            shotSizeAndAngle='近景·正面平视', cameraMove='固定',
                            subjectRefs=[{'assetKey': '@char_02'}], environmentRef={'assetKey': '@scene_02'},
                            firstFrame='@scene_02 走廊口，@char_02 盯视前方定格', actionAndLanding='@char_02 催促落定',
                            dialogueSpec={'speakerRef': '@char_02', 'deliveryMode': 'on_screen', 'line': '从消防梯走，别回头！'},
                        ),
                        llm_shot(
                            '1-2-02', '1-2-seg1', 5000, [batch_sids[-1]], shotSizeAndAngle='近景·正面平视',
                            cameraMove='固定', subjectRefs=[{'assetKey': '@char_02'}], firstFrame='',
                            actionAndLanding='@char_02 点头落定', dialogueSpec=None,
                        ),
                    ],
                },
                ensure_ascii=False,
            )

    svc_def = CreationStoryboardService(store, configs, llm_stream=defective_llm_stream)
    ev_def = _stream_events(svc_def, pid, session, compact_asset, llmModelConfigId=flash_saved['id'])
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


def test_stream_scanner_separates_partial_shots_from_completed_timing():
    from types import SimpleNamespace

    from opendirector.application.creation.drama_stream_scanner import IncrementalStoryboardStreamScanner

    scanner = IncrementalStoryboardStreamScanner(SimpleNamespace(segments=[SimpleNamespace(segment_id='seg_001')]))
    partial = ('{"scenes":[{"shots":[{"durationMs":3736,"segmentIds":["seg_001"]},'
               '{"firstFrame":"The moon')
    preview = scanner.scan(partial)
    assert [shot['durationMs'] for shot in preview['latestShots']] == [3736]
    assert preview['coveredSegmentIndex'] == 1
    assert preview['streamingPreview']['visualText'] == 'The moon'
    complete = scanner.scan(partial + ' rises","durationMs":"2.964s"}]}]}')
    assert [shot['durationMs'] for shot in complete['latestShots']] == [3736, 2964]
    assert complete['streamingPreview'] is None

    l3_scanner = IncrementalStoryboardStreamScanner(
        SimpleNamespace(
            segments=[
                SimpleNamespace(segment_id='1-1-seg1'),
                SimpleNamespace(segment_id='1-1-seg2'),
            ]
        )
    )
    l3_progress = l3_scanner.scan(
        '{"l3Segments":[{"id":"1-1-seg1","sceneId":"1-1","event":"Open"},'
        '{"id":"1-1-seg2","sceneId":"1-1","event":"Turn"}],'
        '"scenes":[{"shots":[{"number":"1-1-02","durationMs":4000,"segmentId":"1-1-seg2","firstFrame":"Hallway"}]}]}'
    )
    assert l3_progress['coveredSegmentIndex'] == 2
    assert l3_progress['activeSegmentId'] == '1-1-seg2'
    assert l3_progress['completedL3Count'] == 1
    assert l3_progress['latestShots'][0]['segmentIds'] == ['1-1-seg2']


def test_rebreak_rejects_unknown_structured_refs_and_missing_frames_without_false_verified():
    from opendirector.application.creation.drama_llm_harness import rebreak_l3_segment
    from opendirector.domain.creation.drama_script import L3Segment, Scene

    src_id = uuid4()
    plan = Storyboard(
        title='Signal',
        overview='Two investigators check a doorway.',
        assets=(
            make_asset('char_01', 'character', 'Lin', description='Lead investigator'),
            make_asset('scene_01', 'scene', 'Hallway', description='Concrete hallway'),
        ),
        scenes=(
            Scene(
                sceneId='1-1',
                title='Hallway',
                shots=(
                    make_shot(
                        '1-1-01',
                        4000,
                        'Lin waits by the door.',
                        src_id,
                        'L1',
                        shotKey='s1',
                        segmentId='1-1-seg1',
                        characterKeys=('char_01',),
                        sceneKey='scene_01',
                        firstFrame='@scene_01 medium shot of @char_01 standing by the door.',
                        actionAndLanding='@char_01 turns the handle.',
                    ),
                ),
            ),
        ),
        l3Segments=(
            L3Segment(
                id='1-1-seg1',
                sceneId='1-1',
                sceneTitle='Hallway',
                event='Lin checks the door',
                shotIds=('1-1-01',),
            ),
        ),
    )
    config = {'modelId': 'mock-director', 'url': 'https://mock.invalid'}

    calls_ref: list[list[dict]] = []

    def bad_refs_completer(_, request):
        calls_ref.append(list(request.messages))
        return json.dumps(
            {
                'shots': [
                    {
                        'number': '1-1-01',
                        'subjectRefs': [{'assetKey': '@char_01'}, {'assetKey': '@char_missing'}],
                        'environmentRef': {'assetKey': '@scene_01'},
                        'firstFrame': '@scene_01 medium shot of @char_01 by the door.',
                        'actionAndLanding': '@char_01 steps back.',
                    }
                ]
            }
        )

    with pytest.raises(ProjectError) as exc_strict:
        rebreak_l3_segment(
            plan,
            '1-1-seg1',
            config=config,
            parse_mode='llm',
            locale='en-US',
            llm_complete=bad_refs_completer,
        )
    assert (exc_strict.value.status, exc_strict.value.code) == (422, 'storyboard_llm_failed')
    assert len(calls_ref) == 2
    assert 'char_missing' in calls_ref[1][-1]['content']

    _, auto_meta = rebreak_l3_segment(
        plan,
        '1-1-seg1',
        config=config,
        parse_mode='auto',
        locale='en-US',
        llm_complete=bad_refs_completer,
    )
    assert auto_meta.engine == 'rule_fallback'
    assert auto_meta.harnessValidated is False
    assert auto_meta.repairAttempts == 1
    assert any('char_missing' in note for note in auto_meta.notes)

    def missing_frame_completer(_, _request):
        return json.dumps(
            {
                'shots': [
                    {
                        'number': '1-1-01',
                        'subjectRefs': [{'assetKey': '@char_01'}],
                        'environmentRef': {'assetKey': '@scene_01'},
                    }
                ]
            }
        )

    with pytest.raises(ProjectError) as exc_missing:
        rebreak_l3_segment(
            plan,
            '1-1-seg1',
            config=config,
            parse_mode='llm',
            locale='en-US',
            llm_complete=missing_frame_completer,
        )
    assert (exc_missing.value.status, exc_missing.value.code) == (422, 'storyboard_llm_failed')
    assert 'firstFrame' in str(exc_missing.value)


def test_multipass_streaming_catches_hallucinated_segment_ids_and_throttles_token_scans(tmp_path, monkeypatch):
    from opendirector.application.creation import drama_llm_harness

    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

    lines = ['## Scene 1-1 Hallway', 'Cast: Lin, Zhou']
    for idx in range(1, 14):
        speaker = 'Lin' if idx % 2 == 1 else 'Zhou'
        lines.append(f'{speaker}: Step {idx} confirmed.')
    script_asset = import_project_file(store, pid, session, 'long_ep.md', '\n'.join(lines).encode('utf-8'))

    stream_calls = 0

    async def multipass_streamer(_cfg: dict, req):
        nonlocal stream_calls
        stream_calls += 1
        user_content = req.messages[-1]['content']
        if stream_calls == 1:
            payload = {
                'episodeId': '1',
                'title': 'Hallway Check',
                'overview': 'Lin and Zhou verify each step.',
                'assets': [
                    llm_asset('scene_01', 'scene', 'Hallway', anchor='Concrete hallway'),
                    llm_asset('char_01', 'character', 'Lin', anchor='Investigator'),
                    llm_asset('char_02', 'character', 'Zhou', anchor='Partner'),
                ],
                'l3Segments': [
                    {
                        'id': '1-1-seg1',
                        'sceneId': '1-1',
                        'sceneTitle': 'Scene 1-1 Hallway',
                        'function': 'setup',
                        'event': 'Lin and Zhou confirm the steps',
                        'budgetSec': 45,
                        'segmentIds': [f'seg_{i:03d}' for i in range(1, 16)],
                    }
                ],
            }
        else:
            assert stream_calls == 2 or 'seg_999' in user_content
            shots = []
            for idx in range(1, 14):
                seg_id = f'seg_{idx + 2:03d}'
                speaker_ref = '@char_01' if idx % 2 == 1 else '@char_02'
                sids = [seg_id, 'seg_999'] if idx == 1 else [seg_id]
                shots.append(
                    {
                        'number': f'1-1-{idx:02d}',
                        'segmentId': '1-1-seg1',
                        'segmentIds': sids,
                        'durationMs': 3500,
                        'shotSizeAndAngle': 'Medium Shot · Eye Level' if idx % 2 == 1 else 'Close-Up · Slight Low Angle',
                        'cameraMove': 'Static',
                        'subjectRefs': [{'assetKey': speaker_ref}],
                        'environmentRef': {'assetKey': '@scene_01'},
                        'firstFrame': f'@scene_01 frame {idx} with {speaker_ref} standing still.',
                        'actionAndLanding': f'{speaker_ref} speaks and nods at beat {idx}.',
                        'dialogueSpec': {
                            'speakerRef': speaker_ref,
                            'deliveryMode': 'on_screen',
                            'line': f'Step {idx} confirmed.',
                        },
                    }
                )
            payload = {'shots': shots}

        encoded = json.dumps(payload, ensure_ascii=False)
        for pos in range(0, len(encoded), 3):
            yield {'type': 'delta', 'text': encoded[pos:pos + 3]}

    batch_scan_calls = 0
    orig_batch_scan = drama_llm_harness._scan_batch_shots_stream

    def counted_batch_scan(*args, **kwargs):
        nonlocal batch_scan_calls
        batch_scan_calls += 1
        return orig_batch_scan(*args, **kwargs)

    monkeypatch.setattr(drama_llm_harness, '_scan_batch_shots_stream', counted_batch_scan)

    service = CreationStoryboardService(store, configs, llm_stream=multipass_streamer)
    ctx = service.prepare_draft_context(
        pid,
        asset_id=script_asset.id,
        parse_mode='llm',
        session=session,
        locale='en-US',
    )

    async def collect_events():
        return [ev async for ev in service.stream_prepared_draft(ctx)]

    events = asyncio.run(collect_events())
    assert stream_calls == 3
    assert any(ev.get('type') == 'repairing' and 'seg_999' in (ev.get('issuesPreview') or '') for ev in events)
    assert batch_scan_calls < 40

    verifying_with_flag = [ev for ev in events if ev.get('type') == 'verifying' and 'verified' in ev]
    assert verifying_with_flag and verifying_with_flag[-1]['verified'] is False
    complete_ev = next(ev for ev in events if ev.get('type') == 'complete')
    assert complete_ev['response']['breakdownMeta']['harnessValidated'] is False
    assert any('seg_999' in note for note in complete_ev['response']['breakdownMeta']['notes'])


def test_ten_column_and_rule_stream_report_unverified_when_l5_has_blockers_and_english_errors_stay_english(tmp_path):
    from opendirector.application.creation.drama_llm_harness import _stream_provider_sse_with_auto_clamp

    store, pid, session = make_project_case(tmp_path)
    service = CreationStoryboardService(store)
    table = (
        '1-1 观星台\t1-2 校准室\n'
        '镜号\t起始时码\t镜长（秒）\t景别与机位\t运镜\t起始画面\t动作与落点\t台词\t声音与剪辑\t画面文字\n'
        '1-1-01\t00:00\t3\t全景·俯拍\t固定\t米洛举手\t米洛指向北方\t"米洛\n看那边。"\t海浪声\t米洛，观测员\n'
        '1-2-01\t00:03\t3\t特写·俯拍\t固定\t@unregistered:测绘员 打开星图\t米洛看图\t"米洛\n位置重合了。"\t纸声\t\n'
    )
    ctx_10col = service.prepare_draft_context(pid, text=table, session=session, locale='zh-CN')

    async def collect(svc_in, ctx_in):
        return [ev async for ev in svc_in.stream_prepared_draft(ctx_in)]

    events_10col = asyncio.run(collect(service, ctx_10col))
    verifying_10col = next(ev for ev in events_10col if ev.get('type') == 'verifying')
    l5_10col = next(ev for ev in events_10col if ev.get('type') == 'l5_gate_report')
    complete_10col = next(ev for ev in events_10col if ev.get('type') == 'complete')
    assert l5_10col['l5Checklist']['passed'] is False
    assert verifying_10col['verified'] is False
    assert complete_10col['response']['breakdownMeta']['harnessValidated'] is False

    configs = ModelConfigs(store.local.repository)
    raw_cfg = {
        'id': str(uuid4()),
        'kind': 'agent',
        'url': 'https://api.deepseek.com/v1',
        'modelId': 'deepseek-flash',
        'apiKey': 'sk-test',
        'connectionType': 'api',
        'protocol': 'openai',
    }

    async def filtered_handler(_request: httpx.Request) -> httpx.Response:
        sse = (
            'data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}\n\n'
            'data: [DONE]\n\n'
        )
        return httpx.Response(200, text=sse, headers={'Content-Type': 'text/event-stream'})

    async def probe_filtered():
        async for _ in _stream_provider_sse_with_auto_clamp(
            raw_cfg,
            ({'role': 'user', 'content': 'ping'},),
            transport=httpx.MockTransport(filtered_handler),
        ):
            pass

    with pytest.raises(ProjectError) as exc_filter:
        asyncio.run(probe_filtered())
    assert exc_filter.value.code == 'chat_content_filtered'
    assert 'content safety' in str(exc_filter.value).lower()

    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

    async def failing_streamer(_cfg: dict, _req):
        if False:
            yield {'type': 'delta', 'text': ''}
        raise exc_filter.value

    svc_en = CreationStoryboardService(store, configs, llm_stream=failing_streamer)
    en_src = import_project_file(store, pid, session, 'en.md', b'## Scene 1 Pier\nJo: Ready to sail.\n')
    ctx_en = svc_en.prepare_draft_context(pid, asset_id=en_src.id, parse_mode='auto', session=session, locale='en-US')
    en_events = asyncio.run(collect(svc_en, ctx_en))
    en_complete = next(ev for ev in en_events if ev.get('type') == 'complete')
    en_notes = ' '.join(en_complete['response']['breakdownMeta']['notes'])
    assert 'content safety' in en_notes.lower()
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in en_notes)

    svc_transport_en = CreationStoryboardService(store, configs)
    ctx_transport_en = svc_transport_en.prepare_draft_context(
        pid, asset_id=en_src.id, parse_mode='auto', session=session, locale='en-US',
    )
    transport_events = asyncio.run(collect(svc_transport_en, ctx_transport_en))
    transport_complete = next(ev for ev in transport_events if ev.get('type') == 'complete')
    transport_notes = ' '.join(transport_complete['response']['breakdownMeta']['notes'])
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in transport_notes)

    ctx_transport_llm_en = svc_transport_en.prepare_draft_context(
        pid, asset_id=en_src.id, parse_mode='llm', session=session, locale='en-US',
    )
    with pytest.raises(ProjectError) as exc_llm_en:
        asyncio.run(collect(svc_transport_en, ctx_transport_llm_en))
    assert exc_llm_en.value.code == 'storyboard_llm_failed'
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in str(exc_llm_en.value))

    with pytest.raises(ProjectError) as exc_sync_llm_en:
        svc_transport_en.draft_from_script(
            pid, asset_id=en_src.id, parse_mode='llm', session=session, locale='en-US',
        )
    assert exc_sync_llm_en.value.code == 'storyboard_llm_failed'
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in str(exc_sync_llm_en.value))

    zh_src = import_project_file(store, pid, session, 'zh.md', '## 第一场 书房\n林夏：把灯点亮。\n'.encode('utf-8'))
    with pytest.raises(ProjectError) as exc_sync_llm_zh:
        svc_transport_en.draft_from_script(
            pid, asset_id=zh_src.id, parse_mode='llm', session=session, locale='zh-CN',
        )
    assert exc_sync_llm_zh.value.code == 'storyboard_llm_failed'
    assert str(exc_sync_llm_zh.value).startswith('导演模型（')

    from opendirector.application.creation.creation_storyboard import StoryboardRebreakSegmentRequest

    zh_rule_draft = service.draft_from_script(pid, asset_id=zh_src.id, parse_mode='rule', session=session, locale='zh-CN')
    zh_sb = Storyboard.model_validate(zh_rule_draft['storyboard'])
    seg_id = zh_sb.l3Segments[0].id
    rebroken_en = svc_transport_en.rebreak_segment(
        pid,
        StoryboardRebreakSegmentRequest(storyboard=zh_sb, segmentId=seg_id, parseMode='auto'),
        session=session,
        locale='en-US',
    )
    assert rebroken_en['breakdownMeta']['engine'] == 'rule_fallback'
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in ' '.join(rebroken_en['breakdownMeta']['notes']))
    assert not any(
        '\u4e00' <= ch <= '\u9fff'
        for item in rebroken_en['l5Checklist']['items']
        for ch in item['message']
    )
    saved_draft_state = svc_transport_en._read_state_json(f'draft-{pid}.json')
    assert saved_draft_state['sourceAssetIds'] == [str(zh_src.id)]

    with pytest.raises(ProjectError) as exc_rebreak_llm_en:
        svc_transport_en.rebreak_segment(
            pid,
            StoryboardRebreakSegmentRequest(storyboard=zh_sb, segmentId=seg_id, parseMode='llm'),
            session=session,
            locale='en-US',
        )
    assert exc_rebreak_llm_en.value.code == 'storyboard_llm_failed'
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in str(exc_rebreak_llm_en.value))


def test_slow_token_stream_uses_geometric_character_stride_throttling(tmp_path, monkeypatch):
    from opendirector.application.creation import drama_llm_harness

    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

    lines = ['## Scene 1-1 Vault', 'Cast: Lin, Zhou']
    for idx in range(1, 16):
        speaker = 'Lin' if idx % 2 == 1 else 'Zhou'
        lines.append(f'{speaker}: Signal {idx} locked on the dial.')
    script_asset = import_project_file(store, pid, session, 'vault.md', '\n'.join(lines).encode('utf-8'))

    fake_clock = {'now': 100.0}

    def advancing_monotonic() -> float:
        fake_clock['now'] += 0.085
        return fake_clock['now']

    monkeypatch.setattr(drama_llm_harness.time, 'monotonic', advancing_monotonic)

    pass_idx = 0
    total_batch_chunks = 0

    async def slow_streamer(_cfg: dict, _req):
        nonlocal pass_idx, total_batch_chunks
        pass_idx += 1
        if pass_idx == 1:
            payload = {
                'episodeId': '1',
                'title': 'Vault Signal',
                'overview': 'Lin and Zhou lock signals.',
                'assets': [
                    llm_asset('scene_01', 'scene', 'Vault', anchor='Steel vault room'),
                    llm_asset('char_01', 'character', 'Lin', anchor='Engineer'),
                    llm_asset('char_02', 'character', 'Zhou', anchor='Operator'),
                ],
                'l3Segments': [
                    {
                        'id': '1-1-seg1',
                        'sceneId': '1-1',
                        'sceneTitle': 'Scene 1-1 Vault',
                        'function': 'setup',
                        'event': 'Lin and Zhou lock signals',
                        'budgetSec': 50,
                        'segmentIds': [f'seg_{i:03d}' for i in range(1, 18)],
                    }
                ],
            }
        else:
            shots = []
            for idx in range(1, 16):
                seg_id = f'seg_{idx + 2:03d}'
                speaker_ref = '@char_01' if idx % 2 == 1 else '@char_02'
                shots.append(
                    {
                        'number': f'1-1-{idx:02d}',
                        'segmentId': '1-1-seg1',
                        'segmentIds': [seg_id],
                        'durationMs': 3500,
                        'shotSizeAndAngle': 'Medium Shot · Eye Level' if idx % 2 == 1 else 'Close-Up · Slight Low Angle',
                        'cameraMove': 'Static',
                        'subjectRefs': [{'assetKey': speaker_ref}],
                        'environmentRef': {'assetKey': '@scene_01'},
                        'firstFrame': f'@scene_01 frame {idx} with {speaker_ref} by the steel dial.',
                        'actionAndLanding': f'{speaker_ref} turns the dial to notch {idx}.',
                        'dialogueSpec': {
                            'speakerRef': speaker_ref,
                            'deliveryMode': 'on_screen',
                            'line': f'Signal {idx} locked on the dial.',
                        },
                    }
                )
            payload = {'shots': shots}

        encoded = json.dumps(payload, ensure_ascii=False)
        for pos in range(0, len(encoded), 4):
            if pass_idx > 1:
                total_batch_chunks += 1
            yield {'type': 'delta', 'text': encoded[pos:pos + 4]}

    batch_scans = 0
    orig_scan = drama_llm_harness._scan_batch_shots_stream

    def counted_scan(*args, **kwargs):
        nonlocal batch_scans
        batch_scans += 1
        return orig_scan(*args, **kwargs)

    monkeypatch.setattr(drama_llm_harness, '_scan_batch_shots_stream', counted_scan)

    service = CreationStoryboardService(store, configs, llm_stream=slow_streamer)
    ctx = service.prepare_draft_context(pid, asset_id=script_asset.id, parse_mode='llm', session=session, locale='en-US')
    async def collect_slow():
        return [ev async for ev in service.stream_prepared_draft(ctx)]

    events = asyncio.run(collect_slow())
    assert any(ev.get('type') == 'complete' for ev in events)
    assert total_batch_chunks > 400
    assert batch_scans < 35


def test_rebreak_strict_structured_refs_and_honest_readback_gate(tmp_path):
    from opendirector.application.creation.creation_storyboard import StoryboardRebreakSegmentRequest
    from opendirector.application.creation.drama_llm_harness import rebreak_l3_segment
    from opendirector.domain.creation.drama_script import Citation, L3Segment, Scene, Shot

    doc_id = uuid4()
    base_board = Storyboard(
        title='Vault Cut',
        overview='Lin and Zhou check the dial.',
        assets=(
            llm_asset('scene_01', 'scene', 'Vault', anchor='Steel vault room'),
            llm_asset('char_01', 'character', 'Lin', anchor='Engineer'),
            llm_asset('char_02', 'character', 'Zhou', anchor='Operator'),
        ),
        l3Segments=(
            L3Segment(
                id='1-1-seg1',
                sceneId='1-1',
                sceneTitle='Scene 1-1 Vault',
                function='setup',
                event='Lin and Zhou check the dial',
                budgetSec=8.0,
                sourceLocators=('L1',),
                shotIds=('1-1-01',),
            ),
        ),
        scenes=(
            Scene(
                title='Scene 1-1 Vault',
                sceneId='1-1',
                shots=(
                    Shot(
                        number='1-1-01',
                        shotKey='1-1-01',
                        sceneId='1-1',
                        segmentId='1-1-seg1',
                        durationMs=4000,
                        text='Visual: @scene_01 Lin checks the dial.\nDialogue: Lin: Ready.',
                        sources=(Citation(assetId=doc_id, locator='L1'),),
                        characterKeys=('char_01',),
                        sceneKey='scene_01',
                        subjectRefs=({'assetKey': '@char_01'},),
                        environmentRef={'assetKey': '@scene_01'},
                        firstFrame='@scene_01 medium frame of @char_01 beside the steel dial.',
                        actionAndLanding='@char_01 turns the dial and holds.',
                        speakerKey='char_01',
                        dialogue='Ready.',
                        dialogueSpec={'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': 'Ready.'},
                    ),
                ),
            ),
        ),
    )
    llm_cfg = {
        'id': str(uuid4()),
        'name': 'double-chat',
        'modelId': 'deepseek-chat',
        'kind': 'chat',
        'protocol': 'openai_compatible',
        'connectionType': 'api',
        'authMode': 'none',
        'url': 'http://127.0.0.1:9/v1',
    }

    def base_valid_shot(**overrides):
        shot = {
            'number': '1-1-01',
            'durationMs': 4000,
            'shotSizeAndAngle': 'Medium Shot · Eye Level',
            'cameraMove': 'Static',
            'subjectRefs': [{'assetKey': '@char_01'}],
            'counterpartRefs': [],
            'environmentRef': {'assetKey': '@scene_01'},
            'firstFrame': '@scene_01 medium frame of @char_01 beside the steel dial.',
            'actionAndLanding': '@char_01 turns the dial and holds.',
            'dialogueSpec': {'speakerRef': '@char_01', 'deliveryMode': 'on_screen', 'line': 'Ready.'},
        }
        shot.update(overrides)
        return shot

    valid_obj_counterpart_board, valid_obj_meta = rebreak_l3_segment(
        base_board,
        segment_id='1-1-seg1',
        config=llm_cfg,
        parse_mode='llm',
        locale='en-US',
        llm_complete=lambda _cfg, _req: json.dumps(
            {'shots': [base_valid_shot(counterpartRefs=[{'assetKey': '@char_02'}])]}
        ),
    )
    assert valid_obj_meta.harnessValidated is True
    rebuilt_shot = valid_obj_counterpart_board.scenes[0].shots[0]
    assert rebuilt_shot.counterpartRefs == ('@char_02',)
    assert 'char_02' in rebuilt_shot.characterKeys

    for bad_payload in (
        {'shots': [base_valid_shot(subjectRefs=[{'assetKey': '@char_01'}, {'key': '@char_02'}])]},
        {'shots': [base_valid_shot(subjectRefs=[{'assetKey': '@char_01'}, {}])]},
        {'shots': [base_valid_shot(counterpartRefs=[{'bad': '@char_02'}])]},
        {'shots': [base_valid_shot(), 'stray_non_object_shot']},
    ):
        with pytest.raises(ProjectError) as exc_bad:
            rebreak_l3_segment(
                base_board,
                segment_id='1-1-seg1',
                config=llm_cfg,
                parse_mode='llm',
                locale='en-US',
                llm_complete=lambda _cfg, _req, payload=bad_payload: json.dumps(payload),
            )
        assert exc_bad.value.code == 'storyboard_llm_failed'

        _, auto_meta = rebreak_l3_segment(
            base_board,
            segment_id='1-1-seg1',
            config=llm_cfg,
            parse_mode='auto',
            locale='en-US',
            llm_complete=lambda _cfg, _req, payload=bad_payload: json.dumps(payload),
        )
        assert auto_meta.engine == 'rule_fallback'
        assert auto_meta.harnessValidated is False

    store, pid, session = make_project_case(tmp_path)
    configs = ModelConfigs(store.local.repository)
    saved_cfg = _agent_model(configs, 'deepseek-chat', 'sk-double')
    service = CreationStoryboardService(
        store,
        configs,
        llm_complete=lambda _cfg, _req: json.dumps({'shots': [base_valid_shot()]}),
    )
    rebreak_resp = service.rebreak_segment(
        pid,
        StoryboardRebreakSegmentRequest(
            storyboard=base_board,
            segmentId='1-1-seg1',
            parseMode='llm',
            llmModelConfigId=UUID(saved_cfg['id']),
        ),
        session=session,
        locale='en-US',
    )
    assert rebreak_resp['readbackVerification']['passed'] is False
    assert any(
        d['code'] == 'draft_source_asset_missing'
        for d in rebreak_resp['readbackVerification']['discrepancies']
    )
    assert rebreak_resp['breakdownMeta']['harnessValidated'] is False

    from opendirector.domain.creation.drama_registry import DramaAssetSpec

    hyphen_board = base_board.model_copy(
        update={
            'assets': (
                DramaAssetSpec(key='char_01', kind='character', name='Ava', description='Base Ava', revision=1),
                DramaAssetSpec(key='char_01-coat', kind='character', name='Ava in Coat', description='Raincoat Ava', revision=3),
                DramaAssetSpec(key='scene_01', kind='scene', name='Control Room', description='Day room', revision=2),
                DramaAssetSpec(key='scene_01-night', kind='scene', name='Control Room Night', description='Blackout room', revision=4),
                DramaAssetSpec(key='prop_01', kind='prop', name='Pocket Watch', description='Intact watch', revision=1),
                DramaAssetSpec(key='prop_01-used', kind='prop', name='Worn Pocket Watch', description='Cracked watch', revision=5),
            )
        }
    )
    hyphen_rebroken, hyphen_meta = rebreak_l3_segment(
        hyphen_board,
        segment_id='1-1-seg1',
        config=llm_cfg,
        parse_mode='llm',
        locale='en-US',
        llm_complete=lambda _cfg, _req: json.dumps(
            {
                'shots': [
                    base_valid_shot(
                        subjectRefs=[{'assetKey': '@char_01-coat'}],
                        counterpartRefs=[{'assetKey': '@char_01'}],
                        environmentRef={'assetKey': '@scene_01-night'},
                        propStateRefs=[{'assetKey': '@prop_01-used', 'stateKey': 'open'}],
                        dominantSubjectKey='@char_01-coat',
                        firstFrame='@scene_01-night medium frame of @char_01-coat holding @prop_01-used opposite @char_01.',
                        actionAndLanding='@char_01-coat snaps @prop_01-used shut and faces @char_01.',
                        dialogueSpec={'speakerRef': '@char_01-coat', 'deliveryMode': 'on_screen', 'line': 'Ready.'},
                    )
                ]
            }
        ),
    )
    assert hyphen_meta.harnessValidated is True
    hyphen_shot = hyphen_rebroken.scenes[0].shots[0]
    assert hyphen_shot.characterKeys == ('char_01-coat', 'char_01')
    assert hyphen_shot.sceneKey == 'scene_01-night'
    assert hyphen_shot.propKeys == ('prop_01-used',)
    assert hyphen_shot.dominantSubjectKey == '@char_01-coat'
    assert hyphen_shot.pinnedAssetRevisions == {
        'scene_01-night': 4,
        'char_01-coat': 3,
        'char_01': 1,
        'prop_01-used': 5,
    }

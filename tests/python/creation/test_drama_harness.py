import asyncio
import json
from uuid import UUID, uuid4

import httpx
import pytest
from drama_fixtures import (
    import_project_file,
    llm_asset,
    make_asset,
    make_shot,
    png_bytes,
    sheet_bytes,
)
from opendirector.application.creation.creation_canvas import asset_ref
from opendirector.application.creation.creation_storyboard import CreationStoryboardService
from opendirector.domain.creation.drama_script import Storyboard
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.model_configs import ModelConfigs
from test_creation_canvas_service import make_project_case

pytestmark = pytest.mark.cpu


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


def test_repair_resolves_missing_dialogue_and_invalid_citations(station_script):
    store, pid, _, configs, script_asset = station_script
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
    store, pid, _, configs, script_asset = station_script
    _agent_model(configs, 'deepseek-flash', 'sk-test-flash')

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


def test_reused_scene_key_does_not_inherit_ready_media_from_another_placement(tmp_path):
    from drama_fixtures import one_scene
    from opendirector.domain.creation.drama_clip_planner import VideoCapabilityProfile, plan_capability_clips
    from opendirector.domain.creation.drama_registry import reconcile_clip_anchors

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
    assert batch_scan_calls < 20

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

    store, pid, _ = make_project_case(tmp_path)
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

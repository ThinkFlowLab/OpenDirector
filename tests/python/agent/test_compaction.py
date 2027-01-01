import asyncio
from contextlib import aclosing
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from process_helpers import python_cli
import pytest

from opendirector.agent import compaction
from opendirector.agent import context_selector
from opendirector.agent import native
from opendirector.agent.context import RunContext, context_digest, session_fingerprints, text_digest
from opendirector.agent.context_selector import SUMMARY_SECTIONS, select_context
from opendirector.agent.model_gateway import ModelGateway
from opendirector.agent.tools import runtime_instructions
from opendirector.agent.runtime import AgentRuntimes
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api import agent
from opendirector_api.main import create_app

SYSTEM_BYTES = len(runtime_instructions('deepseek').encode('utf-8'))


def message(role, text, *, status='complete', message_id=None, **extra):
    return {
        'id': message_id or str(uuid4()),
        'role': role,
        'text': text,
        'status': status,
        **extra,
    }


def empty_snapshot():
    return SimpleNamespace(jobs=(), generationSpecs=(), eventCursor=1)


def valid_summary(**overrides):
    summary = {
        'id': 'summary-1',
        'version': 1,
        'throughTurnId': None,
        'turnCount': 1,
        'sections': {name: f'{name} content' for name in SUMMARY_SECTIONS},
    }
    summary.update(overrides)
    return summary


def test_compaction_config_defaults_and_overrides():
    default = compaction.compaction_config({})
    assert default.mode == 'off'
    assert default.window_known is False
    assert default.window_source == 'none'
    assert default.effective_window_tokens == 0
    assert default.effective_buffer_tokens() == 0
    assert default.effective_keep_tokens() == 0
    assert default.requested_mode == 'off'
    assert default.fail_closed_reason is None
    assert 'summaryModel' not in default.as_dict()
    fail_closed = compaction.compaction_config({'OPENDIRECTOR_COMPACTION_MODE': 'local'})
    assert fail_closed.mode == 'off'
    assert fail_closed.requested_mode == 'local'
    assert fail_closed.fail_closed_reason == 'context_window_unknown'
    assert fail_closed.window_known is False
    local_unknown = compaction.CompactionConfig(mode='local', window_known=False)
    assert local_unknown.effective_buffer_tokens() == 0
    assert local_unknown.effective_keep_tokens() == 0
    model_configured = compaction.compaction_config(
        {'OPENDIRECTOR_COMPACTION_MODE': 'local'},
        model={'contextWindowTokens': 1_000_000, 'outputReserveTokens': 4000})
    assert model_configured.mode == 'local'
    assert model_configured.window_source == 'model'
    assert model_configured.effective_window_tokens == 1_000_000
    assert model_configured.effective_buffer_tokens() == 150_000
    assert model_configured.effective_keep_tokens() == 15_000
    assert model_configured.output_reserve_tokens == 4000
    small = compaction.CompactionConfig(effective_window_tokens=200_000)
    assert small.mode == 'off'
    assert small.effective_buffer_tokens() == 30_000
    assert small.effective_keep_tokens() == 15_000
    configured = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_MODE': 'provider-native',
        'OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS': '200000',
        'OPENDIRECTOR_COMPACTION_BUFFER': '20%',
        'OPENDIRECTOR_COMPACTION_KEEP': '12000',
        'OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS': '4000',
    })
    assert configured.mode == 'native'
    assert configured.effective_buffer_tokens() == 40_000
    assert configured.effective_keep_tokens() == 12_000
    capped = compaction.compaction_config({
        'OPENDIRECTOR_CONTEXT_WINDOW_TOKENS': '50000',
        'OPENDIRECTOR_CONTEXT_BUFFER_TOKENS': '10000',
        'OPENDIRECTOR_CONTEXT_KEEP_TOKENS': '60000',
        'OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS': '5000',
    })
    assert capped.effective_keep_tokens() == 35_000
    smallest = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_MODE': 'local',
        'OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS': '200000',
    }, model={'contextWindowTokens': 50_000, 'outputReserveTokens': 2000})
    assert smallest.window_source == 'env+model'
    assert smallest.effective_window_tokens == 50_000
    assert smallest.effective_buffer_tokens() == 7_500
    assert smallest.effective_keep_tokens() == 15_000
    invalid = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_MODE': 'unknown',
        'OPENDIRECTOR_COMPACTION_BUFFER_TOKENS': '-1',
        'OPENDIRECTOR_COMPACTION_KEEP_TOKENS': 'bad',
    })
    assert invalid.mode == 'off'
    assert invalid.effective_buffer_tokens() == 0
    assert invalid.keep_tokens == 15_000



def test_compaction_mode_off_keeps_legacy_summary_without_local_events(tmp_path):
    history = []
    for index in range(7):
        history.append(message('user', f'request {index}', message_id=f'user-{index}'))
        history.append(message('assistant', f'reply {index}', message_id=f'reply-{index}'))
    history.append(message('user', 'current', message_id='current'))
    prior = valid_summary(throughTurnId='user-0', turnCount=1)
    config = compaction.CompactionConfig(
        mode='off', buffer_tokens=1, keep_tokens=0, effective_window_tokens=100)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[prior], compaction=config)
    assert selection.stats['compaction']['mode'] == 'off'
    assert selection.stats['compaction']['triggered'] is False
    assert selection.compaction_events == ()
    assert selection.summary is not None
    assert compaction.summary_problem(selection.summary) is None
    assert selection.summary['sections']['Goal'] == 'Goal content'
    assert 'request 1' in selection.summary['sections']['Progress(Done·In Progress·Blocked)']
    assert selection.stats['recentTurns'] == 4
    unknown = replace(config, mode='unknown')
    ignored = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[prior], compaction=unknown)
    assert ignored.compaction_events == ()
    assert ignored.summary is not None
    assert ignored.stats['compaction']['triggered'] is False


def test_legacy_v1_six_section_summary_and_rollback_to_off(tmp_path):
    legacy = valid_summary(throughTurnId='user-1', turnCount=2)
    legacy['sections'].pop('Reference Ledger')
    assert compaction.summary_problem(legacy) is None
    history = []
    for index in range(5):
        history.append(message('user', f'request {index}', message_id=f'user-{index}'))
        history.append(message('assistant', f'reply {index}', message_id=f'reply-{index}'))
    history.append(message('user', 'current', message_id='current'))
    local = compaction.CompactionConfig(
        mode='local', buffer_tokens=1, keep_tokens=100, effective_window_tokens=10_000)
    compacted = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[legacy], compaction=local)
    assert compacted.summary is not None
    assert compaction.summary_problem(compacted.summary) is None
    assert compacted.summary['version'] == 3
    assert set(compacted.summary['mandatory']) == set(compaction.MANDATORY_KEYS)
    assert compacted.summary_ref['throughTurnId'] == 'user-1'
    off = compaction.CompactionConfig(
        mode='off', buffer_tokens=1, keep_tokens=0, effective_window_tokens=100)
    rolled_back = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[compacted.summary], compaction=off)
    assert rolled_back.compaction_events == ()
    assert rolled_back.stats['compaction']['triggered'] is False
    assert rolled_back.summary is not None
    assert compaction.summary_problem(rolled_back.summary) is None
    assert rolled_back.summary['sections']['Goal'] == 'Goal content'
    assert rolled_back.summary_ref['throughTurnId'] == 'user-1'


def test_off_mode_summary_keeps_prior_snapshot_jobs_and_ignores_new_snapshot(tmp_path):
    running_job = SimpleNamespace(
        id='off-running-job', status='running', phase='poll',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id='off-running-spec')),
        originItemId=None, externalTaskId='off-running-task')
    snapshot = SimpleNamespace(jobs=[running_job], generationSpecs=(), eventCursor=1)
    history = []
    for index in range(6):
        history.append(message('user', f'off request {index}', message_id=f'off-u{index}'))
        history.append(message('assistant', f'off reply {index}', message_id=f'off-a{index}'))
    history.append(message('user', 'off current', message_id='off-current'))
    prior = valid_summary(throughTurnId='off-u0', turnCount=1)
    prior['sections']['Critical Context'] = 'unfinished job old-job: status=running; phase=poll; specId=old-spec'
    config = compaction.CompactionConfig(
        mode='off', buffer_tokens=1, keep_tokens=0, effective_window_tokens=100)
    selection = select_context(
        history, snapshot=snapshot, assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[prior], compaction=config)
    assert selection.compaction_events == ()
    assert selection.stats['compaction']['triggered'] is False
    critical = selection.summary['sections']['Critical Context']
    assert 'old-job' in critical
    assert 'off-running-job' not in critical
    assert selection.stats['recentTurns'] == 4


def test_off_mode_summary_failure_emits_no_local_events_and_keeps_legacy_rebuild(
        tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'off request {index}', message_id=f'off-u{index}'))
        history.append(message('assistant', f'off reply {index}', message_id=f'off-a{index}'))
    history.append(message('user', 'off current', message_id='off-current'))
    prior = valid_summary(throughTurnId='off-u0', turnCount=1)
    monkeypatch.setattr(
        context_selector, '_build_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('summary unavailable')))
    config = compaction.CompactionConfig(
        mode='off', buffer_tokens=1, keep_tokens=0, effective_window_tokens=100)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[prior], compaction=config)
    assert selection.summary is None
    assert selection.summary_changed is False
    assert selection.compaction_events == ()
    assert selection.stats['compaction']['triggered'] is False
    assert selection.stats['strategy'] == 'shrunk_recent'
    assert selection.rebuild is True


def test_off_mode_budget_dropped_summary_emits_no_local_events_and_keeps_legacy_rebuild(
        tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'request {index} ' + 'u' * 300,
                               message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300,
                               message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    prior = valid_summary(throughTurnId='u0', turnCount=1)
    big = valid_summary()
    big['sections']['Goal'] = 'G' * 10_000
    monkeypatch.setattr(context_selector, '_build_summary',
                        lambda *args, **kwargs: (big, True))
    config = compaction.CompactionConfig(
        mode='off', buffer_tokens=100, keep_tokens=100, effective_window_tokens=10_000)
    dropped = None
    for budget in range(2500 + SYSTEM_BYTES, 10 + SYSTEM_BYTES, -10):
        try:
            candidate = select_context(
                history, snapshot=empty_snapshot(), assets={},
                directory=tmp_path, preferences=None, runtime='deepseek',
                budget=budget, prior_summaries=[prior], compaction=config)
        except context_selector.ContextBudgetError:
            continue
        if 'dropped_summary' in candidate.stats['degradation']:
            dropped = candidate
            break
    assert dropped is not None
    assert dropped.summary is None
    assert dropped.compaction_events == ()
    assert dropped.stats['compactionEvents'] == []
    assert dropped.stats['compaction']['triggered'] is False
    assert dropped.rebuild is True
    with pytest.raises(context_selector.ContextBudgetError) as caught:
        select_context(
            history, snapshot=empty_snapshot(), assets={},
            directory=tmp_path, preferences=None, runtime='deepseek',
            budget=10 + SYSTEM_BYTES, prior_summaries=[prior], compaction=config)
    assert caught.value.stats['compactionEvents'] == []
    assert caught.value.stats['compaction']['triggered'] is False


def test_local_compaction_summary_excludes_cancelled_content_and_jobs(tmp_path):
    cancelled_job = SimpleNamespace(
        id='cancelled-job', status='cancelled', phase='render',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id='cancelled-spec')),
        originItemId=None, externalTaskId='task-cancelled')
    running_job = SimpleNamespace(
        id='running-job', status='running', phase='poll',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id='running-spec')),
        originItemId=None, externalTaskId='task-running')
    snapshot = SimpleNamespace(
        jobs=[cancelled_job, running_job], generationSpecs=(), eventCursor=1)
    history = [
        message('user', 'baseline request ' + 'b' * 200, message_id='u0'),
        message('assistant', 'baseline reply ' + 'b' * 200, message_id='a0'),
        message('user', 'CANCELLED SECRET', status='cancelled', message_id='u1'),
        message('assistant', 'cancelled reply', status='cancelled', message_id='a1'),
        message('user', 'active request ' + 'c' * 200, message_id='u2'),
        message('assistant', 'active reply ' + 'c' * 200, message_id='a2'),
        message('user', 'active request two ' + 'd' * 200, message_id='u3'),
        message('assistant', 'active reply two ' + 'd' * 200, message_id='a3'),
        message('user', 'current request', message_id='current'),
    ]
    prior = valid_summary(throughTurnId='u0', turnCount=1)
    prior['sections']['Critical Context'] = (
        'unfinished job cancelled-job: status=running; phase=render; specId=cancelled-spec')
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=50, keep_tokens=100, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=snapshot, assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[prior], conversation_id=uuid4(), compaction=config)
    assert selection.stats['compaction']['triggered'] is True
    rendered = '\n'.join(
        [item.get('content') or '' for item in selection.messages]
        + list(selection.summary['sections'].values()))
    assert 'CANCELLED SECRET' not in rendered
    assert 'cancelled reply' not in rendered
    assert 'cancelled-job' not in rendered
    assert 'running-job' in rendered
    assert 'running-spec' in rendered


def test_summary_schema_freezes_sections_and_rejects_truncation():
    schema = compaction.summary_schema()
    assert schema['version'] == 3
    assert schema['sections'] == list(SUMMARY_SECTIONS)
    assert schema['mandatory'] == [
        'references', 'referenceLines', 'vetoes', 'unfinishedJobs', 'tombstones',
        'providerCheckpoints']
    assert schema['incremental'] is True
    assert 'userVetoes' in schema['preserveVerbatim']
    assert 'providerCheckpoints' in schema['preserveVerbatim']
    assert compaction.summary_problem(valid_summary()) is None
    assert compaction.summary_problem(valid_summary(truncated=True)) == 'summary_truncated'
    assert compaction.summary_problem(valid_summary(complete=False)) == 'summary_truncated'
    missing = valid_summary()
    missing['sections'].pop('Critical Context')
    assert compaction.summary_problem(missing) == 'summary_section_missing:Critical Context'
    invalid = valid_summary()
    invalid['sections']['Goal'] = ['not a string']
    assert compaction.summary_problem(invalid) == 'summary_section_invalid:Goal'
    assert compaction.summary_problem(valid_summary(version=4)) == 'summary_version_unsupported'
    assert compaction.summary_problem(valid_summary(version=2)) == 'summary_basis_invalid'
    assert compaction.summary_problem(valid_summary(version=2, basis='sha256:short')) == 'summary_basis_invalid'
    assert compaction.summary_problem(
        valid_summary(version=2, basis='sha256:' + 'a' * 64)) is None
    v3 = valid_summary(version=3, basis='sha256:' + 'a' * 64)
    assert compaction.summary_problem(v3) == 'summary_mandatory_missing'
    v3['mandatory'] = {
        'references': [], 'referenceLines': [], 'vetoes': [], 'unfinishedJobs': [],
        'tombstones': [], 'providerCheckpoints': []}
    assert compaction.summary_problem(v3) is None
    v3['sections']['Constraints & Preferences'] = 'password: [REDACTED]\nsecret: hunter2'
    assert compaction.summary_problem(v3) == 'summary_secret_unredacted:Constraints & Preferences'
    assert compaction.summary_problem(None) == 'summary_not_object'


def test_keep_turn_count_cuts_only_complete_turn_boundaries():
    turns = [
        [message('user', 'u0', message_id='u0'), message('assistant', 'a0')],
        [message('user', 'u1', message_id='u1'), message('assistant', 'a1')],
        [message('user', 'u2', message_id='u2'), message('assistant', 'a2')],
    ]
    sizes = {id(turn): size for turn, size in zip(turns, (10, 20, 30))}
    measure = lambda turn: sizes[id(turn)]
    assert compaction.keep_turn_count(turns, 50, measure=measure) == 2
    assert compaction.keep_turn_count(turns, 5, measure=measure) == 1
    assert compaction.keep_turn_count(turns, 0, measure=measure) == 1
    assert compaction.keep_turn_count([], 0, measure=measure) == 0
    assert compaction.turn_boundary_cut(turns, 50, measure=measure) == 1
    assert compaction.turn_boundary_cut(turns, 0, measure=measure) == 2


def test_local_compaction_triggers_at_buffer_and_preserves_verbatim_facts(tmp_path):
    job_id, spec_id = uuid4(), uuid4()
    unfinished = SimpleNamespace(
        id=job_id,
        status='running',
        phase='poll',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id=spec_id)),
        originItemId=None,
        externalTaskId='task-1',
    )
    snapshot = SimpleNamespace(jobs=[unfinished], generationSpecs=(), eventCursor=9)
    history = [
        message('user', '不要删除主分支，必须保留资产。token: sk-abcdef123456',
                message_id='user-0',
                providerCheckpoint={'provider': 'deepseek', 'checkpointId': 'checkpoint-1'},
                assets=[{'id': 'asset-1', 'assetRef': {
                    'assetId': 'asset-1', 'revision': 2,
                    'fingerprint': 'sha256:' + 'b' * 64, 'kind': 'image'}}]),
        message('assistant', '已完成第一步 ' + 'a' * 4000, message_id='reply-0'),
        message('user', '继续第二步 ' + 'b' * 4000, message_id='user-1'),
        message('assistant', '', status='complete', message_id='empty-reply'),
        message('user', '继续第三步 ' + 'c' * 100, message_id='user-2'),
        message('assistant', '', message_id='recent-empty'),
        message('user', '当前请求', message_id='current'),
    ]
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=150, keep_tokens=120, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=snapshot, assets={}, directory=tmp_path, preferences=None,
        runtime='deepseek', budget=100_000, conversation_id=uuid4(), compaction=config)
    assert selection.stats['compaction']['triggered'] is True
    assert selection.stats['compaction']['mode'] == 'local'
    events = selection.compaction_events
    compacted = [event for event in events
                 if event['type'] == 'compaction' and event['phase'] == 'compacted']
    assert len(compacted) == 1
    assert compacted[0]['source'] == 'local'
    assert compacted[0]['reason'] == 'buffer'
    assert compacted[0]['counted'] is True
    assert compacted[0]['sessionRebuild'] is True
    assert compacted[0]['beforeTokens'] >= 150
    assert compacted[0]['afterTokens'] < compacted[0]['beforeTokens']
    assert [event['type'] for event in events].count('session.rebuild') == 1
    assert selection.summary is not None
    assert compaction.summary_problem(selection.summary) is None
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert '[empty reply]' not in rendered
    assert '不要删除主分支，必须保留资产' in rendered
    assert 'sk-abcdef123456' not in rendered
    assert '[REDACTED]' in rendered
    assert 'provider checkpoint provider=deepseek modelConfigId=- model=- runtimeModel=- checkpointId=checkpoint-1' in rendered
    assert selection.summary['version'] == 3
    assert selection.summary['mandatory']['providerCheckpoints'] == [
        {'provider': 'deepseek', 'checkpointId': 'checkpoint-1'}]
    assert 'asset-1' in rendered
    assert 'tombstone asset-1 [asset-1]: asset_missing' in rendered
    assert 'sha256:' + 'b' * 64 in rendered
    assert str(job_id) in rendered
    assert str(spec_id) in rendered
    assert 'unfinished job' in rendered
    assert selection.stats['recentTurns'] >= 1
    assert selection.stats['summaryTurns'] >= 1


def test_summary_failure_does_not_emit_half_summary_and_keeps_recent_window(
        tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'request {index} ' + 'u' * 300, message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    monkeypatch.setattr(context_selector, '_build_summary',
                        lambda *args, **kwargs: (valid_summary(truncated=True), True))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=150, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000, compaction=config)
    assert selection.summary is None
    assert selection.summary_changed is False
    failures = [event for event in selection.compaction_events
                if event.get('phase') == 'failed']
    assert len(failures) == 1
    assert failures[0]['source'] == 'local'
    assert failures[0]['reason'] == 'summary_failed'
    assert failures[0]['counted'] is False
    assert failures[0]['error'] == 'summary_truncated'
    assert not [event for event in selection.compaction_events if event.get('phase') == 'compacted']
    assert selection.rebuild is False
    assert selection.summary_ref is None
    assert selection.stats['strategy'] == 'shrunk_recent'
    assert selection.stats['compaction']['triggered'] is False
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert 'Rolling summary checkpoint:' not in rendered
    assert 'Earlier' in rendered and 'omitted' in rendered
    assert rendered.rstrip().endswith('current')


def test_summary_failure_then_budget_drops_oldest_complete_turns(tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'req-{index} ' + 'u' * 300, message_id=f'u{index}'))
        history.append(message('assistant', f'rep-{index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'now', message_id='current'))
    monkeypatch.setattr(context_selector, '_build_summary',
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('length limit')))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=350, effective_window_tokens=20_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=1200 + SYSTEM_BYTES, compaction=config)
    assert selection.summary is None
    assert selection.stats['strategy'] == 'shrunk_recent'
    assert selection.stats['recentTurns'] >= 1
    contents = [item['content'] for item in selection.messages]
    assert contents[-1].endswith('now')
    assert 'omitted' in contents[-1]
    kept_assistant = [content.split()[0] for content in contents
                      if content.startswith('rep-')]
    kept_user = [content.split()[0] for content in contents
                 if content.startswith('req-')]
    assert kept_user
    assert {value.split('-')[1] for value in kept_user} == {
        value.split('-')[1] for value in kept_assistant}
    assert any(event.get('phase') == 'failed' and event.get('error') == 'length limit'
               for event in selection.compaction_events)


def test_native_fallback_without_summary_emits_no_compaction_events(tmp_path):
    history = [
        message('user', 'previous request', message_id='u0', runtime='pi',
                modelConfigId='m1', model='model-a', runtimeModel='model-a'),
        message('assistant', 'previous reply', message_id='a0'),
        message('user', 'current', message_id='current', runtime='claude',
                modelConfigId='m2', model='model-b', runtimeModel='model-b'),
    ]
    config = compaction.CompactionConfig(
        mode='native', buffer_tokens=100, keep_tokens=100_000,
        effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='claude', budget=100_000, compaction=config)
    assert selection.summary is None
    assert selection.stats['compaction']['fallback'] == 'provider_changed'
    assert selection.stats['compaction']['triggered'] is False
    assert not [event for event in selection.compaction_events
                if event.get('source') == 'local']
    assert not [event for event in selection.compaction_events
                if event.get('type') == 'session.rebuild']


def test_budget_dropped_summary_rolls_back_local_compaction_events(tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'request {index} ' + 'u' * 300,
                               message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300,
                               message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    big = valid_summary()
    big['sections']['Goal'] = 'G' * 10_000
    monkeypatch.setattr(context_selector, '_build_summary',
                        lambda *args, **kwargs: (big, True))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=100, effective_window_tokens=10_000)
    dropped = None
    for budget in range(2500 + SYSTEM_BYTES, 10 + SYSTEM_BYTES, -10):
        try:
            candidate = select_context(
                history, snapshot=empty_snapshot(), assets={},
                directory=tmp_path, preferences=None, runtime='deepseek',
                budget=budget, compaction=config)
        except context_selector.ContextBudgetError:
            continue
        if 'dropped_summary' in candidate.stats['degradation']:
            dropped = candidate
            break
    assert dropped is not None
    assert dropped.summary is None
    assert dropped.stats['compaction']['triggered'] is False
    assert not [event for event in dropped.compaction_events
                if event.get('phase') in {'compacted', 'fallback'}
                or event.get('type') == 'session.rebuild']
    failures = [event for event in dropped.compaction_events
                if event.get('phase') == 'failed']
    assert len(failures) == 1
    assert failures[0]['error'] == 'summary exceeded context budget'
    assert failures[0]['counted'] is False
    with pytest.raises(context_selector.ContextBudgetError) as caught:
        select_context(
            history, snapshot=empty_snapshot(), assets={},
            directory=tmp_path, preferences=None, runtime='deepseek',
            budget=10, compaction=config)
    error_events = caught.value.stats['compactionEvents']
    assert not [event for event in error_events
                if event.get('phase') in {'compacted', 'fallback'}
                or event.get('type') == 'session.rebuild']
    assert caught.value.stats['compaction']['triggered'] is False
    assert any(event.get('error') == 'summary exceeded context budget'
               for event in error_events)


def test_native_mode_uses_provider_compaction_until_provider_or_model_changes(tmp_path):
    history = []
    for index in range(4):
        history.append(message('user', f'request {index} ' + 'u' * 300,
                               message_id=f'u{index}', runtime='pi', modelConfigId='m1',
                               model='model-a', runtimeModel='model-a'))
        history.append(message('assistant', f'reply {index}', message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current', runtime='pi',
                           modelConfigId='m1', model='model-a', runtimeModel='model-a'))
    config = compaction.CompactionConfig(
        mode='native', buffer_tokens=100, keep_tokens=150, effective_window_tokens=10_000)
    native_selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='pi', budget=100_000, compaction=config)
    assert native_selection.stats['compaction']['triggered'] is False
    assert not [event for event in native_selection.compaction_events
                if event.get('source') == 'local']

    switched = list(history)
    switched[-1] = dict(switched[-1], runtime='claude', modelConfigId='m2',
                        model='model-b', runtimeModel='model-b')
    fallback = select_context(
        switched, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='claude', budget=100_000, compaction=config)
    compacted = [event for event in fallback.compaction_events
                 if event.get('source') == 'local' and event.get('phase') == 'compacted']
    assert len(compacted) == 1
    assert compacted[0]['reason'] == 'provider_changed'
    assert compacted[0]['evidence']['fallbackReason'] == 'provider_changed'
    assert compacted[0]['counted'] is True
    assert fallback.summary is not None
    assert any(event['type'] == 'session.rebuild'
               for event in fallback.compaction_events)
    assert 'request 0' in fallback.summary['sections']['Progress(Done·In Progress·Blocked)']
    config_switched = [*history[:-1], dict(history[-1], modelConfigId='m2')]
    config_fallback = select_context(
        config_switched, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='pi', budget=100_000, compaction=config)
    config_events = [event for event in config_fallback.compaction_events
                     if event.get('source') == 'local' and event.get('phase') == 'compacted']
    assert len(config_events) == 1
    assert config_events[0]['reason'] == 'model_changed'
    assert config_events[0]['evidence']['fallbackReason'] == 'model_changed'
    assert any(event['type'] == 'session.rebuild'
               and event['reason'] == 'model_changed'
               for event in config_fallback.compaction_events)


def test_zero_keep_tokens_still_preserves_the_latest_complete_turn(tmp_path):
    history = []
    for index in range(3):
        history.append(message('user', f'request {index} ' + 'u' * 300, message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=0, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert selection.summary is not None
    assert selection.stats['recentTurns'] == 1
    assert selection.stats['summaryTurns'] == 2
    compacted = [event for event in selection.compaction_events
                 if event['type'] == 'compaction' and event['phase'] == 'compacted']
    assert len(compacted) == 1
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert 'request 2 ' + 'u' * 300 in rendered
    assert 'reply 2 ' + 'a' * 300 in rendered
    assert 'Rolling summary checkpoint:' in rendered


def test_keep_larger_than_buffer_with_room_for_all_history_is_a_noop(tmp_path):
    history = []
    for index in range(3):
        history.append(message('user', f'request {index}', message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index}', message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=1, keep_tokens=150_000, effective_window_tokens=200_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert selection.summary is None
    assert selection.summary_changed is False
    assert selection.rebuild is False
    assert selection.compaction_events == ()
    assert selection.stats['compaction']['triggered'] is False
    assert selection.stats['recentTurns'] == 3
    assert selection.stats['summaryTurns'] == 0
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert all(f'request {index}' in rendered for index in range(3))
    assert 'Rolling summary checkpoint:' not in rendered


def test_native_mode_without_fallback_delegates_summary_and_rebuild_to_harness(tmp_path):
    history = []
    for index in range(6):
        history.append(message('user', f'request {index} ' + 'u' * 300,
                               message_id=f'u{index}', runtime='pi', modelConfigId='m1',
                               model='model-a', runtimeModel='model-a'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current', runtime='pi',
                           modelConfigId='m1', model='model-a', runtimeModel='model-a'))
    prior = valid_summary(throughTurnId='u0', turnCount=1)
    config = compaction.CompactionConfig(
        mode='native', buffer_tokens=100, keep_tokens=150, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='pi', budget=100_000, prior_summaries=[prior],
        conversation_id=uuid4(), compaction=config)
    assert selection.summary is None
    assert selection.summary_ref is None
    assert selection.summary_changed is False
    assert selection.rebuild is False
    assert selection.compaction_events == ()
    assert selection.stats['compaction']['triggered'] is False
    assert selection.stats['recentTurns'] == 6
    assert selection.stats['summaryTurns'] == 0
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert all(f'request {index} ' + 'u' * 300 in rendered for index in range(6))
    assert 'Rolling summary checkpoint:' not in rendered


def test_summary_build_failure_preserves_prior_mandatory_ledger(tmp_path, monkeypatch):
    veto = '不要删除主分支 ' + 'v' * 40
    new_veto = '不要删除新回合约束 ' + 'n' * 40
    t0_user = message('user', veto, message_id='u0')
    t0_assistant = message('assistant', 'first reply', message_id='a0')
    t1_user = message('user', new_veto + ' request 1 ' + 'u' * 300, message_id='u1')
    t1_assistant = message('assistant', 'reply 1 ' + 'a' * 300, message_id='a1')
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=50, keep_tokens=100, effective_window_tokens=10_000)
    first = select_context(
        [t0_user, t0_assistant, t1_user, t1_assistant, message('user', 'second request', message_id='u2')],
        snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert first.summary is not None
    assert veto in first.summary['mandatory']['vetoes']
    monkeypatch.setattr(
        context_selector, '_build_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('summary build failed')))
    failed = select_context(
        [t0_user, t0_assistant, t1_user, t1_assistant,
         message('user', 'second request', message_id='u2'),
         message('assistant', 'second reply', message_id='a2'),
         message('user', 'current', message_id='current')],
        snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[first.summary], conversation_id=uuid4(), compaction=config)
    assert failed.summary is None
    assert failed.mandatory_ledger is not None
    assert veto in failed.mandatory_ledger
    assert new_veto in failed.mandatory_ledger
    rendered = '\n'.join(item['content'] for item in failed.messages)
    assert 'Mandatory summary ledger:' in rendered
    assert veto in rendered
    assert new_veto in rendered
    assert not any('Rolling summary checkpoint:' in item['content']
                   for item in failed.messages)


def test_summary_validation_failure_preserves_prior_mandatory_ledger(tmp_path, monkeypatch):
    veto = '不要删除主分支 ' + 'w' * 40
    t0_user = message('user', veto, message_id='v0')
    t0_assistant = message('assistant', 'first reply', message_id='va0')
    t1_user = message('user', 'request 1 ' + 'u' * 300, message_id='v1')
    t1_assistant = message('assistant', 'reply 1 ' + 'a' * 300, message_id='va1')
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=50, keep_tokens=100, effective_window_tokens=10_000)
    first = select_context(
        [t0_user, t0_assistant, t1_user, t1_assistant, message('user', 'second request', message_id='v2')],
        snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert first.summary is not None
    monkeypatch.setattr(
        context_selector, '_build_summary',
        lambda *args, **kwargs: ({'broken': True}, True))
    failed = select_context(
        [t0_user, t0_assistant, t1_user, t1_assistant,
         message('user', 'second request', message_id='v2'),
         message('assistant', 'second reply', message_id='va2'),
         message('user', 'current', message_id='current')],
        snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[first.summary], conversation_id=uuid4(), compaction=config)
    assert failed.summary is None
    assert failed.mandatory_ledger is not None
    assert veto in failed.mandatory_ledger
    rendered = '\n'.join(item['content'] for item in failed.messages)
    assert 'Mandatory summary ledger:' in rendered
    assert veto in rendered
    assert not any('Rolling summary checkpoint:' in item['content']
                   for item in failed.messages)


def test_first_summary_build_failure_preserves_omitted_turn_mandatory_ledger(
        tmp_path, monkeypatch):
    veto = '不要删除主分支 ' + 'x' * 40
    new_turn_veto = '不要丢失新回合约束 ' + 'y' * 40
    attachment = {
        'id': 'att-first',
        'name': 'first.png',
        'assetRef': {
            'assetId': 'att-first',
            'revision': 1,
            'fingerprint': 'sha256:' + '1' * 64,
            'kind': 'image',
        },
    }
    job = SimpleNamespace(
        id=UUID(int=5001), status='running', phase='render',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id=UUID(int=5002))),
        originItemId=None, externalTaskId='task-first')
    snapshot = SimpleNamespace(jobs=(job,), generationSpecs=(), eventCursor=5)
    history = [
        message('user', veto, message_id='f0', assets=[attachment]),
        message('assistant', 'first reply', message_id='fa0'),
        message('user', new_turn_veto + ' request ' + 'u' * 300, message_id='f1'),
        message('assistant', 'reply ' + 'a' * 300, message_id='fa1'),
        message('user', 'retained request ' + 'r' * 300, message_id='f2'),
        message('assistant', 'retained reply ' + 's' * 300, message_id='fa2'),
        message('user', 'current', message_id='current'),
    ]
    monkeypatch.setattr(
        context_selector, '_build_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('first summary build failed')))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=50, keep_tokens=100, effective_window_tokens=10_000)
    failed = select_context(
        history, snapshot=snapshot, assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert failed.summary is None
    assert failed.summary_changed is False
    assert failed.mandatory_ledger is not None
    assert veto in failed.mandatory_ledger
    assert new_turn_veto in failed.mandatory_ledger
    assert 'ref assetId=att-first' in failed.mandatory_ledger
    assert f'unfinished job {job.id}' in failed.mandatory_ledger
    rendered = '\n'.join(item['content'] for item in failed.messages)
    assert 'Mandatory summary ledger:' in rendered
    assert veto in rendered
    assert new_turn_veto in rendered
    assert 'ref assetId=att-first' in rendered
    assert f'unfinished job {job.id}' in rendered
    assert not any('Rolling summary checkpoint:' in item['content']
                   for item in failed.messages)
    with pytest.raises(context_selector.ContextBudgetError) as tight:
        select_context(
            history, snapshot=snapshot, assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=SYSTEM_BYTES + 20,
            conversation_id=uuid4(), compaction=config)
    assert tight.value.stats['strategy'] == 'budget_exceeded'
    assert tight.value.stats['summaryRef'] is None


def test_summary_failure_shrink_drop_preserves_dropped_turn_mandatory_ledger(
        tmp_path, monkeypatch):
    attachment = {
        'id': 'att-dropped',
        'name': 'dropped.png',
        'assetRef': {
            'assetId': 'att-dropped',
            'revision': 1,
            'fingerprint': 'sha256:' + '2' * 64,
            'kind': 'image',
        },
    }
    history = []
    for index in range(4):
        extra = {'assets': [attachment]} if index == 3 else {}
        history.append(message(
            'user', f'不要丢弃 turn-{index} ' + 'v' * 40 + ' ' + 'u' * 300,
            message_id=f'u{index}', **extra))
        history.append(message(
            'assistant', f'rep-{index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    monkeypatch.setattr(
        context_selector, '_build_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError('first summary build failed')))
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=500, effective_window_tokens=20_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=SYSTEM_BYTES + 2400,
        compaction=config)
    assert selection.summary is None
    assert selection.stats['strategy'] == 'shrunk_recent'
    assert selection.stats['recentTurns'] == 0
    assert selection.stats['omittedTurns'] == 4
    assert selection.mandatory_ledger is not None
    rendered = '\n'.join(item['content'] for item in selection.messages)
    for index in range(4):
        assert f'不要丢弃 turn-{index}' in selection.mandatory_ledger
        assert f'不要丢弃 turn-{index}' in rendered
    assert 'ref assetId=att-dropped' in selection.mandatory_ledger
    assert 'ref assetId=att-dropped' in rendered
    tombstone = 'tombstone dropped.png [att-dropped]: asset_missing'
    assert tombstone in selection.mandatory_ledger
    assert tombstone in rendered
    with pytest.raises(context_selector.ContextBudgetError) as tight:
        select_context(
            history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=SYSTEM_BYTES + 800,
            compaction=config)
    assert tight.value.stats['strategy'] == 'budget_exceeded'
    assert tight.value.stats['summaryRef'] is None


def test_summary_failure_after_initial_summary_removes_local_rebuild_events(
        tmp_path, monkeypatch):
    history = []
    for index in range(4):
        history.append(message('user', f'request {index} ' + 'u' * 300, message_id=f'u{index}'))
        history.append(message('assistant', f'reply {index} ' + 'a' * 300, message_id=f'a{index}'))
    history.append(message('user', 'current', message_id='current'))
    calls = {'count': 0}

    def build(*args, **kwargs):
        calls['count'] += 1
        if calls['count'] == 1:
            return valid_summary(throughTurnId='u2', turnCount=3), True
        raise ValueError('incremental summary failed')

    monkeypatch.setattr(context_selector, '_build_summary', build)
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=100, keep_tokens=350, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=1200 + SYSTEM_BYTES, compaction=config)
    assert calls['count'] >= 2
    assert selection.summary is None
    assert selection.summary_changed is False
    events = selection.compaction_events
    assert not [event for event in events
                if event.get('phase') in {'compacted', 'fallback'}]
    assert not [event for event in events if event.get('type') == 'session.rebuild']
    failures = [event for event in events if event.get('phase') == 'failed']
    assert len(failures) == 1
    assert failures[0]['error'] == 'incremental summary failed'
    assert failures[0]['counted'] is False
    rendered = '\n'.join(item['content'] for item in selection.messages)
    assert 'Rolling summary checkpoint:' not in rendered
    assert rendered.rstrip().endswith('current')


def test_harness_compaction_events_are_normalized_deduplicated_and_counted():
    tracker = compaction.CompactionTracker()
    tracker.observe('pi', {'type': 'compaction_start', 'reason': 'threshold',
                           'tokensBefore': 50000})
    tracker.observe('pi', {'type': 'compaction_end', 'reason': 'threshold',
                           'firstKeptEntryId': 'entry-9', 'aborted': False})
    assert tracker.count == 1
    assert len([event for event in tracker.events
                if event['type'] == 'session.rebuild']) == 1
    assert tracker.evidence[0]['kind'] == 'pi.end'
    assert tracker.evidence[0]['tokensBefore'] == 50000
    assert tracker.events[0]['counted'] is False

    entry = compaction.CompactionTracker()
    entry.observe('pi', {'type': 'compaction', 'summary': 'old', 'firstKeptEntryId': 'e1',
                         'tokensBefore': 800})
    assert entry.count == 1
    assert entry.evidence[0]['kind'] == 'pi.entry'

    opencode = compaction.CompactionTracker()
    raw_part = {'type': 'message.part.updated', 'properties': {'part': {
        'id': 'part-1', 'type': 'compaction', 'messageID': 'msg-1',
        'time': {'time_compacting': True},
        'usage': {'dedupInputTokens': 100, 'dedupCacheReadTokens': 900,
                  'dedupCacheCreationTokens': 1000}}}}
    opencode.observe('opencode', raw_part)
    opencode.observe('opencode', {'type': 'message.part.updated', 'part': {
        'id': 'part-1', 'type': 'compaction', 'messageID': 'msg-1'}})
    opencode.observe('opencode', {'type': 'session.status', 'sessionID': 's1',
                                  'time_compacting': 12, 'part': {'id': 'part-1'}})
    assert opencode.count == 1
    assert opencode.evidence[0]['partId'] == 'part-1'
    counted_event = next(event for event in opencode.events
                         if event['type'] == 'compaction')
    cost = counted_event['cacheCost']
    assert cost['dedupCacheReadTokens'] == 900
    assert cost['dedupCacheCreationTokens'] == 1000
    assert cost['dedupInputTokens'] == 100
    assert cost['cacheHitRatio'] == 0.45

    codex = compaction.CompactionTracker()
    codex.observe('codex', {'type': 'item.started', 'item': {'id': 'c1', 'type': 'compaction'}})
    codex.observe('codex', {'type': 'item.updated', 'item': {'id': 'c1', 'type': 'compaction'}})
    codex.observe('codex', {'type': 'item.completed', 'item': {'id': 'c1', 'type': 'compaction'}})
    assert codex.count == 1
    assert codex.evidence[0]['itemType'] == 'compaction'
    assert codex.evidence[0]['itemId'] == 'c1'

    claude = compaction.CompactionTracker()
    block_event = {'type': 'assistant', 'message': {'id': 'm1', 'content': [
        {'type': 'compaction', 'content': 'summary'}]}, 'session_id': 's1'}
    claude.observe('claude', block_event)
    claude.observe('claude', block_event)
    assert claude.count == 1
    assert claude.evidence[0]['messageId'] == 'm1'
    assert claude.evidence[0]['blockType'] == 'compaction'
    claude.observe('claude', {'type': 'system', 'subtype': 'compact_boundary',
                              'uuid': 'sys-1', 'session_id': 's1'})
    assert claude.count == 2
    assert claude.evidence[1]['subtype'] == 'compact_boundary'

    deepseek = compaction.CompactionTracker()
    update = {'method': 'session/update', 'params': {
        'sessionId': 's1', 'update': {'sessionUpdate': 'compaction',
                                      'time_compacting': 5}}}
    deepseek.observe('deepseek', update)
    deepseek.observe('deepseek', update)
    assert deepseek.count == 1
    assert deepseek.evidence[0]['timeCompacting'] == 5


HARNESS_COMPACTION_FIXTURES = [
    (
        'pi',
        [
            {'type': 'compaction_start', 'reason': 'threshold', 'tokensBefore': 8000,
             'usage': {'inputTokens': 200, 'cacheReadTokens': 600,
                       'cacheCreationTokens': 200}},
            {'type': 'compaction_end', 'reason': 'threshold', 'aborted': False,
             'willRetry': False, 'firstKeptEntryId': 'entry-1',
             'result': {'tokensBefore': 8000}},
        ],
        1,
        'pi.end',
        True,
    ),
    (
        'opencode',
        [
            {'type': 'message.part.updated', 'properties': {'part': {
                'id': 'prt_1', 'messageID': 'msg_1', 'sessionID': 'ses_1',
                'type': 'compaction', 'time': {'time_compacting': True},
                'usage': {'dedupInputTokens': 100, 'dedupCacheReadTokens': 900,
                          'dedupCacheCreationTokens': 1000}}}},
            {'type': 'session.status', 'properties': {
                'sessionID': 'ses_1', 'part': {'id': 'prt_1'},
                'time': {'time_compacting': 12}}},
        ],
        1,
        'opencode.compaction_part',
        True,
    ),
    (
        'codex',
        [
            {'type': 'item.started', 'item': {'id': 'item_1', 'type': 'compaction'}},
            {'type': 'item.updated', 'item': {'id': 'item_1', 'type': 'compaction'}},
            {'type': 'item.completed', 'item': {'id': 'item_1', 'type': 'compaction',
                                                'summary': 'condensed'}},
        ],
        1,
        'codex.compaction_item',
        True,
    ),
    (
        'claude',
        [
            {'type': 'system', 'subtype': 'compact_boundary', 'uuid': 'sys_1',
             'session_id': 'ses_claude', 'compact_metadata': {
                 'trigger': 'auto', 'pre_tokens': 12000}},
        ],
        1,
        'claude.system_compaction',
        True,
    ),
    (
        'workbuddy',
        [
            {'type': 'assistant', 'session_id': 'ses_wb', 'message': {
                'id': 'msg_wb', 'content': [{'type': 'compaction', 'content': 'summary'}]}},
        ],
        1,
        'workbuddy.compaction_block',
        True,
    ),
    (
        'deepseek',
        [
            {'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': 'ses_ds', 'update': {
                    'sessionUpdate': 'compaction', 'time_compacting': 5}}},
        ],
        1,
        'deepseek.compaction_update',
        False,
    ),
    (
        'antigravity',
        [
            {'event': 'compact', 'id': 'agy-compact-1', 'reason': 'context_window'},
            {'event': 'compaction', 'id': 'agy-compact-1', 'reason': 'context_window'},
        ],
        1,
        'antigravity.compaction',
        True,
    ),
]


@pytest.mark.parametrize(
    'runtime, events, expected_count, expected_kind, checks_event_like',
    HARNESS_COMPACTION_FIXTURES)
def test_realistic_harness_compaction_fixtures(
        runtime, events, expected_count, expected_kind, checks_event_like):
    tracker = compaction.CompactionTracker()
    for raw in events:
        if checks_event_like:
            assert native.event_like(runtime, raw)
        tracker.observe(runtime, raw)
    assert tracker.count == expected_count
    assert tracker.evidence[0]['kind'] == expected_kind
    assert sum(event['type'] == 'session.rebuild' for event in tracker.events) == 1
    if runtime == 'pi':
        cost = next(event['cacheCost'] for event in tracker.events
                    if event['type'] == 'compaction' and event['counted'])
        assert cost['cacheReadTokens'] == 600
        assert cost['cacheCreationTokens'] == 200
        assert cost['inputTokens'] == 200
        assert cost['cacheHitRatio'] == 0.6
    if runtime == 'opencode':
        cost = next(event['cacheCost'] for event in tracker.events
                    if event['type'] == 'compaction' and event['counted'])
        assert cost['cacheReadTokens'] == 900
        assert cost['cacheCreationTokens'] == 1000
        assert cost['inputTokens'] == 100
        assert cost['cacheHitRatio'] == 0.45


def test_compaction_report_separates_harness_local_and_session_rebuild():
    tracker = compaction.CompactionTracker()
    tracker.observe('pi', {'type': 'compaction_start', 'reason': 'threshold'})
    tracker.observe('pi', {'type': 'compaction_end', 'reason': 'threshold'})
    local_compaction = compaction.compaction_event(
        source='local', phase='compacted', harness='pi', reason='buffer',
        evidence={'source': 'local', 'summaryId': 's1'},
        session_rebuild=True, counted=True)
    local_rebuild = compaction.session_rebuild_event(
        source='local', harness='pi', reason='buffer',
        evidence={'source': 'local', 'summaryId': 's1'})
    report = compaction.compaction_report(
        [*tracker.events, local_compaction, local_rebuild],
        config=compaction.CompactionConfig(mode='local', buffer_tokens=150_000, keep_tokens=15_000),
        runtime='pi')
    assert report['mode'] == 'local'
    assert report['compactionCount'] == 1
    assert report['localCompactionCount'] == 1
    assert report['totalCompactionCount'] == 2
    assert len(report['compactionEvidence']) == 1
    assert len(report['localCompactionEvidence']) == 1
    assert report['sessionRebuildCount'] == 2
    assert report['cacheCost'] is None


def test_fingerprints_detect_rewrites_and_provider_changes():
    first = message('user', 'first', message_id='u1', runtime='pi', modelConfigId='m1',
                    model='a', runtimeModel='a')
    second = message('user', 'second', message_id='u2', runtime='pi', modelConfigId='m1',
                     model='a', runtimeModel='a')
    history = [first, message('assistant', 'one', message_id='a1'), second]
    current, resume = session_fingerprints(history, 'conv-1')
    assert current['conversationId'] == 'conv-1'
    assert current['lastUserMessageId'] == 'u2'
    assert current['turnCount'] == 2
    assert resume['lastUserMessageId'] == 'u1'
    assert resume['turnCount'] == 1
    empty_resume = session_fingerprints(history[:1], 'conv-1')[1]
    assert empty_resume['lastUserMessageId'] is None
    assert empty_resume['turnCount'] == 0
    edited = [dict(first, text='edited'), message('assistant', 'one', message_id='a1'), second]
    assert session_fingerprints(edited, 'conv-1')[1] != resume
    assert compaction.provider_change(history) is None
    switched = [first, message('assistant', 'one'), dict(second, runtime='claude')]
    assert compaction.provider_change(switched) == 'provider_changed'
    model_switched = [first, message('assistant', 'one'), dict(second, runtimeModel='b')]
    assert compaction.provider_change(model_switched) == 'model_changed'
    config_switched = [first, message('assistant', 'one'), dict(second, modelConfigId='m2')]
    assert compaction.provider_change(config_switched) == 'model_changed'


def test_cache_cost_subtracts_openai_cached_prompt_tokens():
    cost = compaction.cache_cost({
        'prompt_tokens': 1000,
        'prompt_tokens_details': {'cached_tokens': 750},
    })
    assert cost['inputTokens'] == 250
    assert cost['cacheReadTokens'] == 750
    assert cost['cacheHitRatio'] == 0.75


def test_cache_cost_does_not_subtract_anthropic_uncached_input_tokens():
    cost = compaction.cache_cost({
        'input_tokens': 100,
        'cache_read_input_tokens': 900,
    })
    assert cost['inputTokens'] == 100
    assert cost['cacheReadTokens'] == 900
    assert cost['cacheHitRatio'] == 0.9
    responses = compaction.cache_cost({
        'input_tokens': 1000,
        'input_tokens_details': {'cached_tokens': 750},
    })
    assert responses['inputTokens'] == 250
    assert responses['cacheReadTokens'] == 750
    assert responses['cacheHitRatio'] == 0.75


def test_cache_cost_preserves_zero_tokens():
    cost = compaction.cache_cost({
        'inputTokens': 0, 'cacheReadTokens': 0, 'cacheCreationTokens': 10})
    assert cost['inputTokens'] == 0
    assert cost['cacheReadTokens'] == 0
    assert cost['cacheCreationTokens'] == 10
    assert cost['cacheHitRatio'] == 0.0


def test_events_omit_cache_cost_when_usage_is_absent():
    event = compaction.compaction_event(
        source='local', phase='compacted', harness='pi', reason='buffer',
        evidence={'source': 'local'}, counted=True)
    rebuild = compaction.session_rebuild_event(
        source='local', harness='pi', reason='buffer', evidence={'source': 'local'})
    assert 'cacheCost' not in event
    assert 'cacheCost' not in rebuild
    priced = compaction.compaction_event(
        source='local', phase='compacted', harness='pi', reason='buffer',
        cache_cost_value={'inputTokens': 2})
    assert priced['cacheCost'] == {'inputTokens': 2}
    tracker = compaction.CompactionTracker()
    observed = tracker.observe('pi', {'type': 'compaction_start', 'reason': 'threshold'})
    assert all('cacheCost' not in record for record in observed)


def test_aborted_or_failed_pi_compaction_is_not_counted_or_rebuilt():
    for end in (
        {'type': 'compaction_end', 'reason': 'threshold', 'aborted': True},
        {'type': 'compaction_end', 'reason': 'threshold', 'aborted': False,
         'errorMessage': 'summarization failed'},
    ):
        tracker = compaction.CompactionTracker()
        tracker.observe('pi', {'type': 'compaction_start', 'reason': 'threshold',
                               'tokensBefore': 8000,
                               'usage': {'inputTokens': 200, 'cacheReadTokens': 600}})
        tracker.observe('pi', end)
        assert tracker.count == 0
        assert tracker.rebuild_required is False
        assert tracker.evidence == []
        assert not [event for event in tracker.events
                    if event.get('type') == 'session.rebuild'
                    or event.get('counted') is True]


def test_opencode_nested_properties_part_session_id():
    raw = {'type': 'message.part.updated', 'properties': {
        'part': {'sessionID': 'nested-part'}}}
    assert native._opencode_session_id(raw, None) == 'nested-part'
    assert native._opencode_session_id({'type': 'text'}, 'previous') == 'previous'


def test_pi_stray_end_and_deepseek_distinct_compactions_are_counted_once():
    pi = compaction.CompactionTracker()
    pi.observe('pi', {'type': 'compaction_start', 'reason': 'threshold'})
    pi.observe('pi', {'type': 'compaction_end', 'reason': 'threshold'})
    pi.observe('pi', {'type': 'compaction_end', 'reason': 'threshold'})
    pi.observe('pi', {'type': 'compaction_end', 'reason': 'threshold'})
    assert pi.count == 1
    assert sum(event['type'] == 'session.rebuild' for event in pi.events) == 1
    stray = compaction.CompactionTracker()
    stray.observe('pi', {'type': 'compaction_end', 'reason': 'threshold'})
    assert stray.count == 0
    assert not [event for event in stray.events if event['type'] == 'session.rebuild']

    deepseek = compaction.CompactionTracker()

    def update(payload):
        return {'method': 'session/update', 'params': {
            'sessionId': 's1', 'update': payload}}

    first = {'sessionUpdate': 'compaction', 'time_compacting': 5, 'tokensBefore': 1000}
    second = {'sessionUpdate': 'compaction', 'time_compacting': 9, 'tokensBefore': 2000}
    identified = {'sessionUpdate': 'compaction', 'compactionId': 'compact-2',
                  'time_compacting': True}
    deepseek.observe('deepseek', update(first))
    deepseek.observe('deepseek', update(first))
    assert deepseek.count == 1
    deepseek.observe('deepseek', update(second))
    deepseek.observe('deepseek', update(second))
    assert deepseek.count == 2
    deepseek.observe('deepseek', update(identified))
    deepseek.observe('deepseek', update(identified))
    assert deepseek.count == 3
    assert [entry['timeCompacting'] for entry in deepseek.evidence] == [5, 9, True]
    assert deepseek.evidence[2]['eventId'] == 'compact-2'
    assert deepseek.evidence[1]['tokensBefore'] == 2000


def test_model_gateway_usage_summary_reports_observed_cache_totals_only():
    gateway = ModelGateway({}, 'auto', 'token', 'project', 'turn')
    gateway._record_completion(200, {
        'promptTokens': 1000, 'cachedPromptTokens': 750,
        'cacheWritePromptTokens': 120, 'cacheMissPromptTokens': 250,
    })
    gateway._record_completion(400, None)
    summary = gateway.usage_summary()
    assert summary['promptTokens'] == 1000
    assert summary['cachedPromptTokens'] == 750
    assert summary['cacheWritePromptTokens'] == 120
    assert summary['cacheMissPromptTokens'] == 250
    assert summary['cacheHitRate'] == 0.75
    for unsupported in ('dedupCacheReadTokens', 'dedupCacheCreationTokens',
                        'dedupInputTokens', 'turnCacheReadMatchesResult', 'turnCostUsd'):
        assert unsupported not in summary
    cost = compaction.cache_cost(summary)
    assert cost['cacheReadTokens'] == 750
    assert cost['cacheCreationTokens'] == 120
    assert cost['inputTokens'] == 250
    assert cost['cacheHitRatio'] == 0.6696
    assert gateway.close() == summary


def test_run_context_fingerprint_resume_and_invalidation(tmp_path):
    selection = {'version': 1}
    directory = tmp_path / 'agent-runs' / 'pi-sessions' / str(uuid4())
    ctx = RunContext(
        runtime='pi', project_id=uuid4(), turn_id=uuid4(), session='s',
        directory=tmp_path, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=uuid4(),
        session_fingerprint={'turnCount': 1}, resume_fingerprint={'turnCount': 0})
    ctx.save_native_session('native-1', selection)
    saved = json.loads((ctx.native_session_path() / 'session.json').read_text())
    assert saved['fingerprint'] == {'turnCount': 1}
    next_ctx = RunContext(
        runtime='pi', project_id=ctx.project_id, turn_id=uuid4(), session='s',
        directory=tmp_path, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=ctx.conversation_id,
        resume_fingerprint={'turnCount': 1})
    assert next_ctx.native_session(selection)['sessionId'] == 'native-1'
    mismatch = RunContext(
        runtime='pi', project_id=ctx.project_id, turn_id=uuid4(), session='s',
        directory=tmp_path, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=ctx.conversation_id,
        resume_fingerprint={'turnCount': 2})
    assert mismatch.native_session(selection) is None
    next_ctx.invalidate_native_session()
    assert not (ctx.native_session_path() / 'session.json').exists()


PI_COMPACTION_CLI = r'''import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if '--version' in args:
    print('1.6.0')
    raise SystemExit(0)
if '--list-models' in args:
    print(os.environ['PI_TABLE'], end='')
    raise SystemExit(0)
if args[:2] == ['auth', 'check']:
    raise SystemExit(0)
sys.stdin.read()
record = os.environ.get('PI_COMPACTION_RECORD')
if record:
    Path(record).write_text(json.dumps({'argv': args, 'cwd': os.getcwd()}))
def emit(value):
    print(json.dumps(value), flush=True)
emit({'type': 'session', 'version': 3, 'id': 'pi-session-1', 'cwd': os.getcwd()})
emit({'type': 'agent_start'})
emit({'type': 'message_start', 'message': {'role': 'assistant', 'content': []}})
emit({'type': 'compaction_start', 'reason': 'threshold', 'tokensBefore': 8000})
emit({'type': 'compaction_end', 'reason': 'threshold', 'aborted': False, 'willRetry': False,
      'firstKeptEntryId': 'entry-1', 'result': {'summary': 'condensed', 'tokensBefore': 8000}})
emit({'type': 'message_update', 'assistantMessageEvent': {'type': 'text_delta', 'delta': 'ok'}})
emit({'type': 'message_end', 'message': {'role': 'assistant', 'stopReason': 'stop',
      'content': [{'type': 'text', 'text': 'ok'}]}})
emit({'type': 'agent_end', 'messages': [{'role': 'assistant', 'stopReason': 'stop',
      'content': [{'type': 'text', 'text': 'ok'}]}], 'willRetry': False})
emit({'type': 'agent_settled', 'aborted': False})
'''

PI_TABLE = '''provider       model                context  max-out  thinking  images
acme           think-fast           1M       32K      yes      yes
'''


def test_native_pi_compaction_trace_events_and_session_invalidation(
        tmp_path, monkeypatch):
    binary = python_cli(tmp_path / 'pi', PI_COMPACTION_CLI)
    monkeypatch.setattr('opendirector.agent.native.executable', lambda _: str(binary))
    monkeypatch.setattr('opendirector.agent.catalog.executable', lambda _: str(binary))
    monkeypatch.setenv('PI_COMPACTION_RECORD', str(tmp_path / 'record.json'))
    monkeypatch.setenv('PI_TABLE', PI_TABLE)
    directory = tmp_path / 'project'
    conversation_id = uuid4()
    selection = {'model': 'acme/think-fast', 'thinking': 'auto'}
    work_turn = uuid4()
    (directory / 'agent-runs' / str(work_turn) / 'work').mkdir(parents=True)
    first = RunContext(
        runtime='pi', project_id=uuid4(), turn_id=uuid4(), session='s',
        directory=directory, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=conversation_id,
        runtime_model='acme/think-fast', thinking='auto',
        session_fingerprint={'turnCount': 1}, resume_fingerprint={'turnCount': 1})
    first.save_native_session('pi-session-1', selection, work_turn_id=work_turn)
    assert first.native_session_id(selection) == 'pi-session-1'

    async def collect(run):
        events = []
        async with aclosing(AgentRuntimes(None, None, None).stream(run)) as stream:
            async for event in stream:
                events.append(event)
        return events

    events = asyncio.run(collect(first))
    assert any(event.get('type') == 'delta' for event in events)
    assert [event['type'] for event in first.compaction_events] == [
        'compaction', 'session.rebuild', 'compaction']
    assert first.compaction_events[0]['counted'] is False
    assert first.compaction_events[0]['evidence']['kind'] == 'pi.start'
    assert first.compaction_events[0]['sessionRebuild'] is False
    assert first.compaction_events[1]['type'] == 'session.rebuild'
    assert first.compaction_events[2]['evidence']['kind'] == 'pi.end'
    assert first.compaction_events[2]['counted'] is True
    assert first.compaction_events[2]['sessionRebuild'] is True
    assert first.compaction_events[2]['evidence']['tokensBefore'] == 8000
    assert not first.native_session_path().joinpath('session.json').exists()
    trace = next(directory.glob(
        f'agent-runs/{first.turn_id}.pi.jsonl')).read_text().splitlines()
    raw = [json.loads(line) for line in trace]
    assert any(record.get('native', {}).get('type') == 'compaction_start'
               for record in raw)
    assert sum(1 for record in raw if record.get('type') == 'compaction'
               and record.get('source') == 'harness') == 2
    assert sum(1 for record in raw if record.get('type') == 'session.rebuild') == 1

    second = RunContext(
        runtime='pi', project_id=first.project_id, turn_id=uuid4(), session='s',
        directory=directory, config=None, messages=[{'role': 'user', 'content': 'next'}],
        selected_skills=[], conversation_id=conversation_id,
        runtime_model='acme/think-fast', thinking='auto',
        session_fingerprint={'turnCount': 2}, resume_fingerprint={'turnCount': 1})
    assert second.native_session(selection) is None


OPENCODE_COMPACTION_CLI = r'''import json, sys
sys.stdin.read()
def emit(value):
    print(json.dumps(value), flush=True)
emit({'type': 'message.part.updated', 'properties': {'part': {
    'id': 'part-1', 'messageID': 'msg-1', 'sessionID': 'session-1',
    'type': 'compaction', 'time': {'time_compacting': True},
    'usage': {'inputTokens': 100, 'cacheReadTokens': 900, 'cacheCreationTokens': 1000}}}})
emit({'type': 'message.part.updated', 'properties': {'part': {
    'id': 'part-1', 'messageID': 'msg-1', 'sessionID': 'session-1',
    'type': 'compaction'}}})
emit({'type': 'session.status', 'properties': {
    'sessionID': 'session-1', 'part': {'id': 'part-1'},
    'time': {'time_compacting': 12}}})
emit({'type': 'text', 'sessionID': 'session-1', 'part': {'type': 'text', 'text': 'ok'}})
emit({'type': 'step_finish', 'sessionID': 'session-1', 'part': {'reason': 'stop'}})
'''


def test_native_opencode_compaction_events_runtime_path_and_trace(tmp_path, monkeypatch):
    binary = python_cli(tmp_path / 'opencode', OPENCODE_COMPACTION_CLI)
    monkeypatch.setattr('opendirector.agent.native.executable', lambda _: str(binary))
    directory = tmp_path / 'project'
    conversation_id = uuid4()
    selection = {'model': 'test-model', 'thinking': 'auto'}
    work_turn = uuid4()
    (directory / 'agent-runs' / str(work_turn) / 'work').mkdir(parents=True)
    first = RunContext(
        runtime='opencode', project_id=uuid4(), turn_id=uuid4(), session='s',
        directory=directory, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=conversation_id,
        runtime_model='test-model', thinking='auto',
        session_fingerprint={'turnCount': 1}, resume_fingerprint={'turnCount': 1})
    first.save_native_session('session-1', selection, work_turn_id=work_turn)
    assert first.native_session_id(selection) == 'session-1'

    async def collect(run):
        events = []
        async with aclosing(AgentRuntimes(None, None, None).stream(run)) as stream:
            async for event in stream:
                events.append(event)
        return events

    events = asyncio.run(collect(first))
    assert any(event.get('type') == 'delta' and event['text'] == 'ok' for event in events)
    assert [event['type'] for event in first.compaction_events] == [
        'compaction', 'session.rebuild', 'compaction', 'compaction']
    assert first.compaction_events[0]['counted'] is True
    assert first.compaction_events[0]['evidence']['kind'] == 'opencode.compaction_part'
    assert first.compaction_events[0]['evidence']['partId'] == 'part-1'
    assert first.compaction_events[0]['cacheCost']['cacheReadTokens'] == 900
    assert first.compaction_events[0]['cacheCost']['cacheCreationTokens'] == 1000
    assert first.compaction_events[0]['cacheCost']['inputTokens'] == 100
    assert first.compaction_events[0]['cacheCost']['cacheHitRatio'] == 0.45
    assert first.compaction_events[1]['type'] == 'session.rebuild'
    assert all(event['counted'] is False for event in first.compaction_events[2:])
    assert not first.native_session_path().joinpath('session.json').exists()
    trace = next(directory.glob(
        f'agent-runs/{first.turn_id}.opencode.jsonl')).read_text().splitlines()
    records = [json.loads(line) for line in trace]
    assert sum(1 for record in records
               if record.get('native', {}).get('type') == 'message.part.updated') == 2
    assert sum(1 for record in records
               if record.get('native', {}).get('type') == 'session.status') == 1
    assert sum(1 for record in records if record.get('type') == 'compaction'
               and record.get('source') == 'harness') == 3
    assert sum(1 for record in records if record.get('type') == 'session.rebuild') == 1
    assert not any(record.get('native', {}).get('type') == 'diagnostic'
                   for record in records)


ANTIGRAVITY_COMPACTION_CLI = r'''import json, os, sys
sys.stdin.read()
def emit(value):
    print(json.dumps(value), flush=True)
emit({'event': 'init', 'conversation_id': 'agy-compact-session',
      'init': {'cwd': os.getcwd(), 'tools': []}})
emit({'event': 'compact', 'id': 'agy-compact-1', 'reason': 'context_window'})
emit({'event': 'compaction', 'id': 'agy-compact-1', 'reason': 'context_window'})
emit({'event': 'result', 'result': {'conversation_id': 'agy-compact-session',
      'status': 'SUCCESS', 'response': 'ok', 'num_turns': 1}})
'''


def test_native_antigravity_compaction_runtime_path_and_trace(tmp_path, monkeypatch):
    binary = python_cli(tmp_path / 'agy', ANTIGRAVITY_COMPACTION_CLI)
    monkeypatch.setattr('opendirector.agent.native.executable', lambda _: str(binary))
    monkeypatch.setattr('opendirector.agent.catalog.executable', lambda _: str(binary))
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    directory = tmp_path / 'project'
    run = RunContext(
        runtime='antigravity', project_id=uuid4(), turn_id=uuid4(), session='s',
        directory=directory, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=uuid4(), runtime_model='test-model', thinking='auto',
        session_fingerprint={'turnCount': 1}, resume_fingerprint={'turnCount': 1})

    async def collect():
        events = []
        async with aclosing(AgentRuntimes(None, None, None).stream(run)) as stream:
            async for event in stream:
                events.append(event)
        return events

    events = asyncio.run(collect())
    assert any(event.get('type') == 'delta' and event['text'] == 'ok' for event in events)
    assert [event['type'] for event in run.compaction_events] == [
        'compaction', 'session.rebuild', 'compaction']
    assert run.compaction_events[0]['source'] == 'harness'
    assert run.compaction_events[0]['counted'] is True
    assert run.compaction_events[0]['evidence']['kind'] == 'antigravity.compaction'
    assert run.compaction_events[2]['counted'] is False
    assert not (run.native_session_path() / 'session.json').exists()
    trace = next(directory.glob(
        f'agent-runs/{run.turn_id}.antigravity.jsonl')).read_text().splitlines()
    records = [json.loads(line) for line in trace]
    assert sum(1 for record in records
               if record.get('native', {}).get('event') in {'compact', 'compaction'}) == 2
    assert sum(1 for record in records if record.get('type') == 'compaction'
               and record.get('source') == 'harness') == 2
    assert sum(1 for record in records if record.get('type') == 'session.rebuild') == 1
    assert not any(record.get('native', {}).get('type') == 'diagnostic'
                   for record in records)


async def empty_skills(*args):
    return []


@pytest.fixture
def compression_assistant(tmp_path, monkeypatch):
    contexts = []
    runs = []

    async def stream(self, run):
        contexts.append(run.messages)
        runs.append(run)
        yield {'type': 'delta', 'text': '已完成。'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    monkeypatch.setattr(agent, 'skills', empty_skills)
    from opendirector.infrastructure.model_configs import ModelConfigs
    config = {'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent',
              'url': 'http://models.test/v1', 'connectionType': 'api',
              'protocol': 'openai', 'authMode': 'none', 'apiKey': ''}
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args, **kwargs: dict(config))
    with TestClient(create_app(LocalProjects(tmp_path)), headers={
            'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        root = f'/api/creation/projects/{pid}'
        assert client.post(root + '/commands', json={
            'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'compaction'}}).status_code == 200
        assert client.post(root + '/open').status_code == 200
        yield client, root + '/assistant', contexts, runs


def send_turn(client, path, conversation_id, text, turn_id=None):
    response = client.post(path + '/turns', json={
        'id': turn_id or str(uuid4()), 'runtime': 'default',
        'conversationId': conversation_id, 'text': text})
    assert response.status_code == 200, response.text
    return response


def test_api_model_switch_does_not_resume_native_session(compression_assistant, monkeypatch):
    client, path, _, _ = compression_assistant
    resumed = []

    async def stream(self, run):
        saved = run.native_session({})
        resumed.append(saved['sessionId'] if saved else None)
        run.save_native_session('native-session', {})
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'off')
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    for runtime_model in ('model-a', 'model-b'):
        response = client.post(path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default', 'conversationId': cid,
            'runtimeModel': runtime_model, 'text': f'request {runtime_model}'})
        assert response.status_code == 200, response.text
    assert resumed == [None, None]


def test_api_records_local_compaction_timing_trace_and_summary_ref(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first request ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['summaryRef'] is not None
    assert 'Rolling summary checkpoint:' in '\n'.join(
        item['content'] for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    report = timing['summary']['compaction']
    assert report['mode'] == 'local'
    assert report['bufferTokens'] == 120
    assert report['keepTokens'] == 100
    assert report['localCompactionCount'] >= 1
    assert report['compactionCount'] == 0
    assert any(event['source'] == 'local' and event['phase'] == 'compacted'
               for event in report['events'])
    trace = next(tmp_path.glob(
        f'**/agent-runs/{turn_id}.{native.bundled_engine()}.jsonl')).read_text()
    records = [json.loads(line) for line in trace.splitlines() if line]
    assert any(record.get('type') == 'compaction' and record.get('source') == 'local'
               for record in records)
    assert any(record.get('type') == 'session.rebuild' and record.get('source') == 'local'
               for record in records)


def test_api_off_mode_summary_write_failure_keeps_legacy_context_without_local_events(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'off')
    writes = []

    def fail_summary(*args, **kwargs):
        writes.append((args, kwargs))
        raise OSError('disk full during summary write')

    monkeypatch.setattr(agent.Conversations, 'append_summary', fail_summary)
    cid = client.get(path).json()['conversationId']
    for index in range(5):
        send_turn(client, path, cid, f'request {index} ' + 'x' * 200)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'final request ' + 'y' * 200, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert writes
    assert runs[-1].rebuild_native_context is True
    assert any(item['content'].startswith('Rolling summary checkpoint:')
               for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    report = timing['summary']['compaction']
    assert report['mode'] == 'off'
    assert report['events'] == []
    assert report['localCompactionCount'] == 0
    assert report['sessionRebuildCount'] == 0
    for trace_path in tmp_path.glob(f'**/agent-runs/{turn_id}.*.jsonl'):
        records = [json.loads(line) for line in trace_path.read_text().splitlines() if line]
        assert not any(record.get('type') == 'compaction' for record in records)
    saved = client.get(path).json()
    assert all(not message.get('summaryRef') for message in saved['messages'])
    assert len([message for message in saved['messages']
                if message['role'] == 'user']) == 6


def test_api_off_mode_rejected_summary_emits_no_local_events(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'off')
    writes = []
    monkeypatch.setattr(
        agent.Conversations, 'append_summary',
        lambda *args, **kwargs: writes.append((args, kwargs)))
    real_select = agent.select_context
    rejected_ids = []

    def select_with_unpersistable_summary(*args, **kwargs):
        selection = real_select(*args, **kwargs)
        if selection.summary is None:
            return selection
        bad = {**selection.summary, 'complete': False}
        rejected_ids.append(bad['id'])
        return replace(selection, summary=bad, summary_ref={
            'id': bad['id'], 'throughTurnId': bad['throughTurnId'],
            'turnCount': bad['turnCount']}, summary_changed=True)

    monkeypatch.setattr(agent, 'select_context', select_with_unpersistable_summary)
    cid = client.get(path).json()['conversationId']
    for index in range(5):
        send_turn(client, path, cid, f'request {index} ' + 'x' * 200)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'final request ' + 'y' * 200, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert rejected_ids
    assert writes == []
    assert runs[-1].rebuild_native_context is True
    assert any(item['content'].startswith('Rolling summary checkpoint:')
               for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    report = timing['summary']['compaction']
    assert report['mode'] == 'off'
    assert report['events'] == []
    assert report['localCompactionCount'] == 0
    assert report['sessionRebuildCount'] == 0
    for trace_path in tmp_path.glob(f'**/agent-runs/{turn_id}.*.jsonl'):
        records = [json.loads(line) for line in trace_path.read_text().splitlines() if line]
        assert not any(record.get('type') == 'compaction' for record in records)
    saved = client.get(path).json()
    assert all(not message.get('summaryRef') for message in saved['messages'])


def test_api_summary_write_failure_preserves_mandatory_ledger_with_older_veto(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    monkeypatch.setattr(
        agent.Conversations, 'append_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError('disk full during summary write')))
    cid = client.get(path).json()['conversationId']
    veto = '不要删除主分支 ' + 'v' * 40
    send_turn(client, path, cid, veto + ' ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    system = '\n'.join(str(item.get('content') or '') for item in contexts[-1]
                       if item.get('role') == 'system')
    assert 'Mandatory summary ledger:' in system
    assert veto in system
    assert not any('Rolling summary checkpoint:' in str(item.get('content') or '')
                   for item in contexts[-1])
    assert any('omitted after summary failure' in str(item.get('content') or '')
               for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert budget['compaction']['triggered'] is False
    report = timing['summary']['compaction']
    assert report['localCompactionCount'] == 0
    assert any(event.get('phase') == 'failed' for event in report['events'])


def test_api_summary_write_failure_keeps_conversation_and_records_event(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')

    def fail_summary(*args, **kwargs):
        raise OSError('disk full during summary write')

    monkeypatch.setattr(agent.Conversations, 'append_summary', fail_summary)
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first request ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    session_directory = runs[-1].native_session_path()
    session_directory.mkdir(parents=True, exist_ok=True)
    session_file = session_directory / 'session.json'
    session_file.write_text(json.dumps({'sessionId': 'native-summary-failure'}))
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert 'first request' not in '\n'.join(item['content'] for item in contexts[-1])
    assert runs[-1].rebuild_native_context is False
    assert session_file.exists()
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    report = timing['summary']['compaction']
    failures = [event for event in report['events']
                if event.get('phase') == 'failed']
    assert len(failures) == 1
    assert failures[0]['reason'] == 'summary_failed'
    assert 'disk full during summary write' in failures[0]['error']
    assert failures[0]['counted'] is False
    assert report['localCompactionCount'] == 0
    assert report['sessionRebuildCount'] == 0
    assert not [event for event in report['events']
                if event.get('phase') in {'compacted', 'fallback'}
                or event.get('type') == 'session.rebuild']
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert budget['strategy'] in {'shrunk_recent', 'current_only'}
    assert budget['compaction']['triggered'] is False
    assert budget['summaryTurns'] == 0
    assert budget['tokensEstimate'] == budget['bytes'] // 4
    summary_message = next(
        item for item in contexts[-1]
        if item.get('role') == 'system'
        and 'omitted after summary failure' in str(item.get('content') or ''))
    expected_summary_bytes = len(json.dumps(summary_message, ensure_ascii=False).encode('utf-8'))
    assert budget['layers']['summary']['bytes'] == expected_summary_bytes
    assert budget['layers']['summary']['tokens'] == expected_summary_bytes // 4
    layer_total = sum(layer['bytes'] for layer in budget['layers'].values())
    for layer in budget['layers'].values():
        assert layer['share'] == round(layer['bytes'] / layer_total, 6)
        assert layer['ratio'] == layer['share']
    assert not [event for event in budget['compactionEvents']
                if event.get('phase') == 'compacted'
                or event.get('type') == 'session.rebuild']
    assert any(event.get('phase') == 'failed'
               for event in budget['compactionEvents'])
    trace = next(tmp_path.glob(
        f'**/agent-runs/{turn_id}.{native.bundled_engine()}.jsonl')).read_text()
    records = [json.loads(line) for line in trace.splitlines() if line]
    assert not [record for record in records
                if record.get('type') == 'session.rebuild'
                or record.get('phase') in {'compacted', 'fallback'}]
    assert any(record.get('phase') == 'failed' for record in records)
    saved = client.get(path).json()
    assert all(not message.get('summaryRef') for message in saved['messages'])
    assert [message['text'] for message in saved['messages']
            if message['role'] == 'user'] == [
        'first request ' + 'a' * 600, 'second request ' + 'b' * 600,
        'third request ' + 'c' * 600]


def test_api_summary_failure_rolls_back_compressed_summary_stats(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')

    def fail_summary(*args, **kwargs):
        raise OSError('disk full during compressed summary write')

    monkeypatch.setattr(agent.Conversations, 'append_summary', fail_summary)
    real_select = agent.select_context
    expected = {}

    def select_with_compressed_summary(*args, **kwargs):
        selection = real_select(*args, **kwargs)
        if selection.summary is None:
            return selection
        expected['tombstones'] = int(selection.stats.get('tombstones') or 0)
        sections = dict(selection.summary['sections'])
        critical = sections.get('Critical Context') or ''
        sections['Critical Context'] = (
            f'{critical}\ntombstone asset-1: asset_missing' if critical
            else 'tombstone asset-1: asset_missing')
        bad = {**selection.summary, 'sections': sections}
        messages = []
        for item in selection.messages:
            if (item.get('role') == 'system'
                    and str(item.get('content') or '').startswith('Rolling summary checkpoint:')):
                messages.append({**item, 'content': (
                    str(item.get('content') or '')
                    + '\ntombstone asset-1: asset_missing')})
            else:
                messages.append(item)
        selection.stats['strategy'] = 'compressed_summary'
        selection.stats['degradation'] = ['compressed_summary']
        selection.stats['tombstones'] = expected['tombstones'] + 1
        return replace(
            selection, summary=bad, messages=messages,
            summary_ref={'id': bad['id'], 'throughTurnId': bad['throughTurnId'],
                         'turnCount': bad['turnCount']},
            summary_changed=True)

    monkeypatch.setattr(agent, 'select_context', select_with_compressed_summary)
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first request ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert budget['strategy'] in {'shrunk_recent', 'current_only'}
    assert 'compressed_summary' not in budget['degradation']
    assert 'dropped_summary' in budget['degradation']
    assert budget['tombstones'] == expected['tombstones']
    assert budget['compaction']['triggered'] is False
    assert not any('tombstone asset-1' in str(item.get('content') or '')
                   for item in contexts[-1])
    assert any('omitted after summary failure' in str(item.get('content') or '')
               for item in contexts[-1])


def test_api_summary_failure_records_post_rollback_context_fingerprint(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    fingerprints = []
    captured = []
    resumed = []

    async def stream(self, run):
        captured.append(run)
        fingerprints.append((run.context_fingerprint, len(run.messages)))
        saved_session = run.native_session({})
        resumed.append((saved_session, run.resume_messages(saved_session)))
        run.save_native_session('native-rollback-fingerprint', {})
        yield {'type': 'delta', 'text': 'ok'}

    def fail_summary(*args, **kwargs):
        raise OSError('disk full during summary write')

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    monkeypatch.setattr(agent.Conversations, 'append_summary', fail_summary)
    cid = client.get(path).json()['conversationId']
    turn_ids = []
    for index, fill in enumerate(('a', 'b', 'c'), start=1):
        turn_id = str(uuid4())
        turn_ids.append(turn_id)
        send_turn(client, path, cid, f'{index} request ' + fill * 600, turn_id=turn_id)
    timing = json.loads(
        next(tmp_path.glob(f'**/agent-runs/timing/{turn_ids[-1]}.json')).read_text())
    failures = [
        event for event in timing['summary']['compaction']['events']
        if event.get('phase') == 'failed']
    assert len(failures) == 1
    assert captured[-1].rebuild_native_context is False
    assert fingerprints[-1][0] == context_digest(captured[-1].messages)
    fallback_summary = next(
        item['content'] for item in captured[-1].messages
        if 'omitted after summary failure' in str(item.get('content') or ''))
    assert captured[-1].context_summary == fallback_summary
    saved_before, resume_messages = resumed[-1]
    assert saved_before is not None
    assert saved_before['resumeMode'] == 'delta'
    assert any(item.get('content') == fallback_summary for item in resume_messages)
    assert not any('Rolling summary checkpoint:' in str(item.get('content') or '')
                   for item in resume_messages)
    budget = timing['summary']['contextBudget']
    assert budget['totalBytes'] == budget['bytes'] + budget['systemBytes']
    saved = json.loads((captured[-1].native_session_path() / 'session.json').read_text())
    assert saved['summaryDigest'] == text_digest(fallback_summary)
    assert saved['contextFingerprint'] == context_digest(captured[-1].messages)
    assert saved['messages'] == len(captured[-1].messages) + 1
    assert fingerprints[-1][1] == len(captured[-1].messages)


def test_api_rejected_summary_rolls_back_selection_and_keeps_native_session(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first request ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    session_directory = runs[-1].native_session_path()
    session_directory.mkdir(parents=True, exist_ok=True)
    session_file = session_directory / 'session.json'
    session_file.write_text(json.dumps({'sessionId': 'native-summary-rejected'}))
    writes = []
    monkeypatch.setattr(
        agent.Conversations, 'append_summary',
        lambda *args, **kwargs: writes.append((args, kwargs)))
    real_select = agent.select_context

    def select_with_unpersistable_summary(*args, **kwargs):
        selection = real_select(*args, **kwargs)
        assert selection.summary is not None
        bad = {**selection.summary, 'complete': False}
        return replace(selection, summary=bad, summary_ref={
            'id': bad['id'], 'throughTurnId': bad['throughTurnId'],
            'turnCount': bad['turnCount']}, summary_changed=True)

    monkeypatch.setattr(agent, 'select_context', select_with_unpersistable_summary)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert writes == []
    assert runs[-1].rebuild_native_context is False
    assert session_file.exists()
    assert 'first request' not in '\n'.join(item['content'] for item in contexts[-1])
    assert any('omitted after summary failure' in item['content']
               for item in contexts[-1])
    assert not any(item['content'].startswith('Rolling summary checkpoint:')
                   for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    report = timing['summary']['compaction']
    failures = [event for event in report['events']
                if event.get('phase') == 'rejected']
    assert len(failures) == 1
    assert failures[0]['reason'] == 'summary_failed'
    assert failures[0]['error'] == 'summary_truncated'
    assert failures[0]['counted'] is False
    assert report['localCompactionCount'] == 0
    assert report['sessionRebuildCount'] == 0
    assert not [event for event in report['events']
                if event.get('phase') in {'compacted', 'fallback'}
                or event.get('type') == 'session.rebuild']
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert budget['strategy'] in {'shrunk_recent', 'current_only'}
    assert budget['compaction']['triggered'] is False
    assert not [event for event in budget['compactionEvents']
                if event.get('phase') in {'compacted', 'fallback'}
                or event.get('type') == 'session.rebuild']
    assert any(event.get('phase') == 'rejected'
               for event in budget['compactionEvents'])
    trace = next(tmp_path.glob(
        f'**/agent-runs/{turn_id}.{native.bundled_engine()}.jsonl')).read_text()
    records = [json.loads(line) for line in trace.splitlines() if line]
    assert not [record for record in records
                if record.get('type') == 'session.rebuild'
                or record.get('phase') in {'compacted', 'fallback'}]
    assert any(record.get('phase') == 'rejected' for record in records)
    saved = client.get(path).json()
    assert all(not message.get('summaryRef') for message in saved['messages'])
    assert [message['text'] for message in saved['messages']
            if message['role'] == 'user'] == [
        'first request ' + 'a' * 600, 'second request ' + 'b' * 600,
        'third request ' + 'c' * 600]


def test_api_rejected_summary_preserves_mandatory_ledger_with_older_veto(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    writes = []
    monkeypatch.setattr(
        agent.Conversations, 'append_summary',
        lambda *args, **kwargs: writes.append((args, kwargs)))
    real_select = agent.select_context

    def select_with_unpersistable_summary(*args, **kwargs):
        selection = real_select(*args, **kwargs)
        assert selection.summary is not None
        bad = {**selection.summary, 'complete': False}
        return replace(selection, summary=bad, summary_ref={
            'id': bad['id'], 'throughTurnId': bad['throughTurnId'],
            'turnCount': bad['turnCount']}, summary_changed=True)

    monkeypatch.setattr(agent, 'select_context', select_with_unpersistable_summary)
    cid = client.get(path).json()['conversationId']
    veto = '不要删除主分支 ' + 'v' * 40
    send_turn(client, path, cid, veto + ' ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert writes == []
    system = '\n'.join(str(item.get('content') or '') for item in contexts[-1]
                       if item.get('role') == 'system')
    assert 'Mandatory summary ledger:' in system
    assert veto in system
    assert not any('Rolling summary checkpoint:' in str(item.get('content') or '')
                   for item in contexts[-1])
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert budget['compaction']['triggered'] is False
    report = timing['summary']['compaction']
    assert report['localCompactionCount'] == 0
    assert any(event.get('phase') == 'rejected' for event in report['events'])


ACCEPTANCE_CONVERSATION_ID = UUID('00000000-0000-0000-0000-000000000582')
ACCEPTANCE_JOB_ID = UUID('00000000-0000-0000-0000-000000000701')
ACCEPTANCE_SPEC_ID = UUID('00000000-0000-0000-0000-000000000702')
ACCEPTANCE_FINGERPRINT = 'sha256:' + 'b' * 64
ACCEPTANCE_RECEIPT = (Path(__file__).resolve().parents[3] / 'docs' / 'development'
                      / 'issue-653-evidence' / 'issue-582-deterministic-acceptance.json')


def _acceptance_turn(index):
    if index == 0:
        user = message(
            'user',
            '不要删除主分支，必须保留资产。token: sk-abcdef123456\n'
            'step 0 request ' + 'u' * 8000,
            message_id='accept-user-0',
            runtime='pi', modelConfigId='m1', model='model-a', runtimeModel='model-a',
            providerCheckpoint={
                'provider': 'pi', 'modelConfigId': 'm1', 'model': 'model-a',
                'runtimeModel': 'model-a', 'checkpointId': 'checkpoint-0'},
            assets=[{'id': 'asset-1', 'name': 'hero.png', 'assetRef': {
                'assetId': 'asset-1', 'revision': 2,
                'fingerprint': ACCEPTANCE_FINGERPRINT, 'kind': 'image'}}])
        assistant = message(
            'assistant', 'step 0 reply ' + 'a' * 8000,
            message_id='accept-assistant-0',
            tools=[{'id': 'call-1', 'name': 'generate_video', 'status': 'complete',
                    'arguments': {'jobId': str(ACCEPTANCE_JOB_ID), 'assetId': 'asset-1'},
                    'result': 'asset-1 ready'}])
        return user, assistant
    user = message(
        'user', f'step {index} request ' + 'u' * 8000,
        message_id=f'accept-user-{index}',
        runtime='pi', modelConfigId='m1', model='model-a', runtimeModel='model-a')
    assistant = message(
        'assistant', f'step {index} reply ' + 'a' * 8000,
        message_id=f'accept-assistant-{index}')
    return user, assistant


def _acceptance_receipt(tmp_path, monkeypatch):
    unfinished = SimpleNamespace(
        id=ACCEPTANCE_JOB_ID, status='running', phase='render',
        execution=SimpleNamespace(kind='video'),
        inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id=ACCEPTANCE_SPEC_ID)),
        originItemId=None, externalTaskId='task-acceptance')
    snapshot = SimpleNamespace(jobs=[unfinished], generationSpecs=(), eventCursor=7)
    config = compaction.CompactionConfig(mode='local', effective_window_tokens=200_000)
    native_config = compaction.CompactionConfig(mode='native', effective_window_tokens=200_000)
    conversation = []
    prior_summaries = []
    events = []
    metrics = []
    completed = 0
    selection = None
    max_turns = 40
    for index in range(max_turns):
        user, assistant = _acceptance_turn(index)
        history = [*conversation, user]
        full = select_context(
            history, snapshot=snapshot, assets={}, directory=tmp_path,
            preferences=None, runtime='pi', budget=10_000_000,
            conversation_id=ACCEPTANCE_CONVERSATION_ID, compaction=native_config)
        selection = select_context(
            history, snapshot=snapshot, assets={}, directory=tmp_path,
            preferences=None, runtime='pi', budget=10_000_000,
            prior_summaries=prior_summaries,
            conversation_id=ACCEPTANCE_CONVERSATION_ID, compaction=config)
        events.extend(dict(event) for event in selection.compaction_events)
        if selection.summary is not None:
            prior_summaries = [selection.summary]
        if selection.messages and selection.messages[-1].get('role') == 'user' \
                and selection.stats.get('strategy') != 'budget_exceeded':
            completed += 1
        metrics.append({
            'turn': index + 1,
            'fullHistoryTokens': full.stats['tokensEstimate'],
            'fullOccupancyPct': round(
                full.stats['tokensEstimate'] / config.effective_window_tokens * 100, 2),
            'selectedTokens': selection.stats['tokensEstimate'],
            'selectedOccupancyPct': round(
                selection.stats['tokensEstimate'] / config.effective_window_tokens * 100, 2),
            'strategy': selection.stats['strategy'],
            'recentTurns': selection.stats['recentTurns'],
            'summaryTurns': selection.stats['summaryTurns'],
            'summaryPresent': selection.summary is not None,
            'summaryId': (selection.summary or {}).get('id'),
            'throughTurnId': (selection.summary or {}).get('throughTurnId'),
            'compactionTriggered': selection.stats['compaction']['triggered'],
        })
        conversation.extend([user, assistant])
        if sum(1 for metric in metrics if metric['compactionTriggered']) >= 3:
            break
    triggered = [index for index, metric in enumerate(metrics)
                 if metric['compactionTriggered']]
    if not triggered:
        raise AssertionError('deterministic scenario did not trigger compaction')
    first = triggered[0]
    rendered = '\n'.join(item.get('content') or '' for item in selection.messages)
    summary = selection.summary
    invariants = {
        'summarySchemaValid': compaction.summary_problem(summary) is None,
        'summarySections': sorted((summary or {}).get('sections', {})) == sorted(SUMMARY_SECTIONS),
        'assetIdPreserved': 'asset-1' in rendered,
        'fingerprintPreserved': ACCEPTANCE_FINGERPRINT in rendered,
        'userVetoPreserved': '不要删除主分支' in rendered,
        'providerCredentialRedacted': (
            'sk-abcdef123456' not in rendered
            and 'sk-abcdef123456' not in json.dumps(summary)
            and '[REDACTED]' in rendered),
        'providerCheckpointPreserved': (
            'provider checkpoint provider=pi modelConfigId=m1 model=model-a '
            'runtimeModel=model-a checkpointId=checkpoint-0') in rendered,
        'mandatoryLedgerValid': (
            isinstance(summary, dict) and summary.get('version') == 3
            and isinstance(summary.get('mandatory'), dict)
            and compaction.summary_problem(summary) is None),
        'unfinishedJobPreserved': (
            str(ACCEPTANCE_JOB_ID) in rendered and str(ACCEPTANCE_SPEC_ID) in rendered),
        'toolIntentAndResultPreserved': (
            'generate_video' in rendered and 'asset-1 ready' in rendered),
        'latestCompleteTurnRetained': f'step {len(metrics) - 2} reply' in rendered,
        'noEmptyReplyPlaceholder': '[empty reply]' not in rendered,
    }
    local_report = compaction.compaction_report(events, config=config, runtime='pi')
    defaults_1m = compaction.compaction_config({})
    defaults_200k = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS': '200000'})

    directory = tmp_path / 'native-project'
    binary = python_cli(tmp_path / 'pi', PI_COMPACTION_CLI)
    monkeypatch.setattr('opendirector.agent.native.executable', lambda _: str(binary))
    monkeypatch.setattr('opendirector.agent.catalog.executable', lambda _: str(binary))
    monkeypatch.setenv('PI_COMPACTION_RECORD', str(tmp_path / 'record.json'))
    monkeypatch.setenv('PI_TABLE', PI_TABLE)
    harness_selection = {'model': 'acme/think-fast', 'thinking': 'auto'}
    native_project = UUID('00000000-0000-0000-0000-000000000703')
    native_conversation = UUID('00000000-0000-0000-0000-000000000704')
    native_turn = UUID('00000000-0000-0000-0000-000000000705')
    native_work = UUID('00000000-0000-0000-0000-000000000706')
    (directory / 'agent-runs' / str(native_work) / 'work').mkdir(parents=True)
    run = RunContext(
        runtime='pi', project_id=native_project, turn_id=native_turn, session='s',
        directory=directory, config=None, messages=[{'role': 'user', 'content': 'hi'}],
        selected_skills=[], conversation_id=native_conversation,
        runtime_model='acme/think-fast', thinking='auto',
        session_fingerprint={'turnCount': 1}, resume_fingerprint={'turnCount': 1})
    run.save_native_session('pi-session-1', harness_selection, work_turn_id=native_work)

    async def collect(context):
        observed = []
        async with aclosing(AgentRuntimes(None, None, None).stream(context)) as stream:
            async for event in stream:
                observed.append(event)
        return observed

    runtime_events = asyncio.run(collect(run))
    trace = next(directory.glob(
        f'agent-runs/{run.turn_id}.pi.jsonl')).read_text(encoding='utf-8').splitlines()
    records = [json.loads(line) for line in trace]
    resume = RunContext(
        runtime='pi', project_id=native_project, turn_id=UUID(
            '00000000-0000-0000-0000-000000000707'),
        session='s', directory=directory, config=None,
        messages=[{'role': 'user', 'content': 'next'}], selected_skills=[],
        conversation_id=native_conversation, runtime_model='acme/think-fast',
        thinking='auto', session_fingerprint={'turnCount': 2},
        resume_fingerprint={'turnCount': 1})
    harness_report = compaction.compaction_report(
        run.compaction_events, config=native_config, runtime='pi')
    triggers = [metrics[index] for index in triggered]
    return {
        'issue': 582,
        'deterministic': True,
        'evidenceClass': 'local-selector-and-fake-pi-harness',
        'realProviderLongTaskCalibration': 'open',
        'parameters': {
            'defaultRequestedMode': defaults_1m.requested_mode,
            'defaultWindowKnown': defaults_1m.window_known,
            'defaultWindowSource': defaults_1m.window_source,
            'defaultEffectiveWindowTokens': defaults_1m.effective_window_tokens,
            'defaultBufferTokens': defaults_1m.effective_buffer_tokens(),
            'defaultKeepTokens': defaults_1m.effective_keep_tokens(),
            'defaultRequestedKeepTokens': defaults_1m.keep_tokens,
            'window200kBufferTokens': defaults_200k.effective_buffer_tokens(),
            'window200kKeepTokens': defaults_200k.effective_keep_tokens(),
            'scenarioEffectiveWindowTokens': config.effective_window_tokens,
            'scenarioBufferTokens': config.effective_buffer_tokens(),
            'scenarioKeepTokens': config.effective_keep_tokens(),
            'harnessAutocompactBufferTokens': 33_000,
            'bufferDistinctFromHarnessBuffer': (
                defaults_200k.effective_buffer_tokens() != 33_000),
            'defaultMode': defaults_1m.mode,
            'mode': config.mode,
        },
        'completion': {
            'completedTurns': completed,
            'totalTurns': len(metrics),
            'completionRate': round(completed / len(metrics), 4),
        },
        'occupancy': {
            'effectiveWindowTokens': config.effective_window_tokens,
            'beforeTrigger': metrics[first - 1],
            'firstTriggered': metrics[first],
            'final': metrics[-1],
            'triggeredTurns': len(triggered),
            'triggeredMetrics': triggers,
        },
        'turnMetrics': metrics,
        'compaction': {
            'localCompactionCount': local_report['localCompactionCount'],
            'harnessCompactionCount': local_report['compactionCount'],
            'totalCompactionCount': local_report['totalCompactionCount'],
            'sessionRebuildCount': local_report['sessionRebuildCount'],
            'cacheCostOmittedWithoutUsage': all(
                'cacheCost' not in event for event in events),
            'eventsByTurn': [metric['turn'] for metric in metrics
                             if metric['compactionTriggered']],
        },
        'quality': {
            **invariants,
            'allInvariantsHold': all(invariants.values()),
        },
        'fakeHarness': {
            'runtime': 'pi',
            'completed': any(event.get('type') == 'delta' and event.get('text') == 'ok'
                             for event in runtime_events),
            'eventTypes': [event['type'] for event in run.compaction_events],
            'normalizedCompactionCount': harness_report['compactionCount'],
            'localCompactionCount': harness_report['localCompactionCount'],
            'totalCompactionCount': harness_report['totalCompactionCount'],
            'sessionRebuildCount': harness_report['sessionRebuildCount'],
            'cacheCostOmittedWithoutUsage': all(
                'cacheCost' not in event for event in run.compaction_events),
            'rawTraceCompactionRecords': sum(
                1 for record in records
                if record.get('native', {}).get('type') in {'compaction_start', 'compaction_end'}),
            'normalizedTraceCompactionRecords': sum(
                1 for record in records
                if record.get('type') == 'compaction' and record.get('source') == 'harness'),
            'normalizedTraceRebuildRecords': sum(
                1 for record in records if record.get('type') == 'session.rebuild'),
            'nativeSessionInvalidated': not run.native_session_path().joinpath(
                'session.json').exists(),
            'resumeReturnsNone': resume.native_session(harness_selection) is None,
        },
    }


def test_local_compaction_incremental_continuation_advances_one_checkpoint_per_trigger(tmp_path):
    conversation = []
    prior_summaries = []
    triggered = []
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=450, keep_tokens=300, effective_window_tokens=10_000)
    for step in range(18):
        user = message(
            'user', f'step {step} request ' + chr(97 + step % 26) * 220,
            message_id=f'u{step}')
        history = [*conversation, user]
        selection = select_context(
            history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=100_000,
            prior_summaries=list(prior_summaries),
            conversation_id=UUID('00000000-0000-0000-0000-000000000042'),
            compaction=config)
        events = selection.compaction_events
        if selection.stats['compaction']['triggered']:
            assert selection.summary is not None
            assert compaction.summary_problem(selection.summary) is None
            triggered.append((step, selection.summary['throughTurnId'],
                              selection.summary['id']))
            assert sum(1 for event in events
                       if event.get('type') == 'compaction'
                       and event.get('phase') == 'compacted') == 1
            assert sum(1 for event in events
                       if event.get('type') == 'session.rebuild') == 1
        else:
            assert not any(event.get('type') in {'compaction', 'session.rebuild'}
                           for event in events)
            assert selection.rebuild is False
            if prior_summaries:
                prior = prior_summaries[-1]
                assert selection.summary['id'] == prior['id']
                assert selection.summary['throughTurnId'] == prior['throughTurnId']
                rendered = '\n'.join(item['content'] for item in selection.messages)
                prior_index = int(prior['throughTurnId'].removeprefix('u'))
                for pending in range(prior_index + 1, step + 1):
                    assert f'step {pending} request' in rendered
                    if pending < step:
                        assert f'step {pending} reply' in rendered
        if selection.summary is not None:
            prior_summaries = [selection.summary]
        conversation.extend([
            user,
            message('assistant', f'step {step} reply ' + 'r' * 60, message_id=f'a{step}'),
        ])
    assert len(triggered) >= 2
    assert len({item[1] for item in triggered}) == len(triggered)
    assert len({item[2] for item in triggered}) == len(triggered)
    indexes = [int(item[1].removeprefix('u')) for item in triggered]
    assert indexes == sorted(indexes)
    final_summary = json.dumps(prior_summaries[-1], ensure_ascii=False)
    assert all(f'step {index}' in final_summary for index in range(indexes[-1] + 1))


def test_credentials_are_never_copied_into_summary_events_or_rendered_context(tmp_path):
    first_user = (
        '不要删除主分支 Authorization: Bearer sk-synthetic-user-123456789\n'
        'api_key=synthetic-api-key-value password: synthetic-password\n'
        + 'first request ' + 'u' * 500)
    history = [
        message(
            'user', first_user, message_id='u0', runtime='pi', modelConfigId='m1',
            model='model-a', runtimeModel='model-a',
            providerCheckpoint={
                'provider': 'pi', 'modelConfigId': 'm1', 'model': 'model-a',
                'runtimeModel': 'model-a', 'checkpointId': 'checkpoint-safe-1'},
            providerCheckpoints=[{
                'provider': 'pi', 'modelConfigId': 'm1', 'model': 'model-a',
                'runtimeModel': 'model-a', 'checkpointId': 'sk-synthetic-checkpoint-123456'}],
        ),
        message(
            'assistant',
            'handled token=sk-synthetic-assistant-987654 ' + 'a' * 500,
            message_id='a0',
            tools=[{
                'id': 'call-1', 'name': 'lookup', 'status': 'failed',
                'arguments': {'api_key': 'synthetic-tool-argument'},
                'result': 'secret=synthetic-tool-result', 'error': 'token=synthetic-tool-error',
            }]),
        message('user', 'second request ' + 'b' * 500, message_id='u1'),
        message('assistant', 'second reply ' + 'c' * 500, message_id='a1'),
        message('user', 'third request ' + 'd' * 500, message_id='u2'),
        message('assistant', 'third reply ' + 'e' * 500, message_id='a2'),
        message('user', 'current request', message_id='u3',
                runtime='pi', modelConfigId='m1', model='model-a', runtimeModel='model-a'),
    ]
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=150, keep_tokens=100, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='pi', budget=100_000,
        conversation_id=UUID('00000000-0000-0000-0000-000000000043'), compaction=config)
    assert selection.stats['compaction']['triggered'] is True
    assert selection.summary is not None
    assert compaction.summary_problem(selection.summary) is None
    rendered = '\n'.join(item['content'] for item in selection.messages)
    serialized = json.dumps({
        'summary': selection.summary,
        'messages': selection.messages,
        'events': list(selection.compaction_events),
        'messages_text': rendered,
        'stats': selection.stats,
    }, ensure_ascii=False)
    for credential in (
            'sk-synthetic-user-123456789', 'synthetic-api-key-value', 'synthetic-password',
            'sk-synthetic-checkpoint-123456', 'sk-synthetic-assistant-987654',
            'synthetic-tool-argument', 'synthetic-tool-result', 'synthetic-tool-error'):
        assert credential not in serialized
    assert '[REDACTED]' in rendered
    assert selection.summary['mandatory']['providerCheckpoints'] == [{
        'provider': 'pi', 'modelConfigId': 'm1', 'model': 'model-a',
        'runtimeModel': 'model-a', 'checkpointId': 'checkpoint-safe-1'}]

    def fail_with_secret(*args, **kwargs):
        raise ValueError('Authorization: Bearer sk-synthetic-failure-123456')

    original = context_selector._build_summary
    context_selector._build_summary = fail_with_secret
    try:
        failed = select_context(
            history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
            preferences=None, runtime='pi', budget=100_000,
            conversation_id=UUID('00000000-0000-0000-0000-000000000043'), compaction=config)
    finally:
        context_selector._build_summary = original
    assert 'sk-synthetic-failure-123456' not in json.dumps(
        list(failed.compaction_events), ensure_ascii=False)
    assert any('[REDACTED]' in str(event.get('error') or '')
               for event in failed.compaction_events
               if event.get('phase') == 'failed')


def test_high_cardinality_mandatory_facts_are_uncapped_and_fail_whole_lines(tmp_path):
    first_user = '\n'.join(
        [f'不要删除 asset-{index} 保留引用' for index in range(30)]
        + ['mandatory request ' + 'm' * 500])
    attachments = [{
        'id': f'att-{index}',
        'name': f'asset-{index}.png',
        'assetRef': {
            'assetId': f'att-{index}',
            'revision': 1,
            'fingerprint': 'sha256:' + f'{index:064x}',
            'kind': 'image',
        },
    } for index in range(30)]
    history = [
        message('user', first_user, message_id='u0', assets=attachments),
        message('assistant', 'first reply ' + 'a' * 500, message_id='a0'),
        message('user', 'second request ' + 'b' * 500, message_id='u1'),
        message('assistant', 'second reply ' + 'c' * 500, message_id='a1'),
        message('user', 'third request ' + 'd' * 500, message_id='u2'),
        message('assistant', 'third reply ' + 'e' * 500, message_id='a2'),
        message('user', 'current request', message_id='u3'),
    ]
    jobs = [
        SimpleNamespace(
            id=UUID(int=1000 + index), status='running' if index % 2 else 'queued',
            phase='render', execution=SimpleNamespace(kind='video'),
            inputSnapshot=SimpleNamespace(spec=SimpleNamespace(id=UUID(int=2000 + index))),
            originItemId=None, externalTaskId=f'task-{index}')
        for index in range(32)
    ]
    snapshot = SimpleNamespace(jobs=jobs, generationSpecs=(), eventCursor=5)
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=150, keep_tokens=100, effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=snapshot, assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=200_000,
        conversation_id=UUID('00000000-0000-0000-0000-000000000044'), compaction=config)
    summary = selection.summary
    assert summary is not None
    assert compaction.summary_problem(summary) is None
    mandatory = summary['mandatory']
    assert len(mandatory['vetoes']) == 30
    assert len(mandatory['references']) == 30
    assert len(mandatory['unfinishedJobs']) == 32
    for key in ('vetoes', 'references', 'unfinishedJobs'):
        assert len(mandatory[key]) == len(set(mandatory[key]))
    full_text = context_selector._summary_text(summary)
    for key in ('vetoes', 'references', 'unfinishedJobs'):
        for item in mandatory[key]:
            assert item in full_text.splitlines()
    low, high = 1, len(full_text.encode('utf-8'))
    while low < high:
        middle = (low + high) // 2
        try:
            context_selector._summary_text(summary, limit=middle)
        except compaction.SummaryBudgetError:
            low = middle + 1
        else:
            high = middle
    minimal_text = context_selector._summary_text(summary, limit=low)
    for key in ('vetoes', 'references', 'unfinishedJobs'):
        for item in mandatory[key]:
            assert item in minimal_text.splitlines()
    assert len(minimal_text.encode('utf-8')) < len(full_text.encode('utf-8'))
    with pytest.raises(compaction.SummaryBudgetError):
        context_selector._summary_text(summary, limit=low - 1)

    with pytest.raises(context_selector.ContextBudgetError) as tight:
        select_context(
            history, snapshot=snapshot, assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=SYSTEM_BYTES + 800,
            conversation_id=UUID('00000000-0000-0000-0000-000000000044'),
            compaction=config)
    stats = tight.value.stats
    assert stats['strategy'] == 'budget_exceeded'
    assert stats['summaryRef'] is None
    assert 'mandatory_summary_exceeded' in stats['degradation']
    assert stats.get('compaction', {}).get('triggered') is False
    assert not any(event.get('phase') in {'compacted', 'fallback'}
                   or event.get('type') == 'session.rebuild'
                   for event in stats.get('compactionEvents', []))
    assert sum(layer['bytes'] for layer in stats['layers'].values()) == (
        stats['bytes'] + stats['systemBytes'] - 4)


def test_mandatory_fallback_budget_failure_stats_include_ledger_and_tombstones(tmp_path):
    veto = '不要删除主分支 ' + 'v' * 40
    tombstone = 'tombstone asset-9 [asset-9]: asset_missing'
    t0_user = message('user', veto, message_id='s0')
    t0_assistant = message('assistant', 'first reply', message_id='sa0')
    t1_user = message('user', 'request 1 ' + 'u' * 300, message_id='s1')
    t1_assistant = message('assistant', 'reply 1 ' + 'a' * 300, message_id='sa1')
    config = compaction.CompactionConfig(
        mode='local', buffer_tokens=50, keep_tokens=100, effective_window_tokens=10_000)
    first = select_context(
        [t0_user, t0_assistant, t1_user, t1_assistant,
         message('user', 'second request', message_id='s2')],
        snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        conversation_id=uuid4(), compaction=config)
    assert first.summary is not None
    assert veto in first.summary['mandatory']['vetoes']
    prior = first.summary
    prior['mandatory']['tombstones'] = [tombstone]
    with pytest.raises(context_selector.ContextBudgetError) as tight:
        select_context(
            [t0_user, t0_assistant, t1_user, t1_assistant,
             message('user', 'second request', message_id='s2'),
             message('assistant', 'second reply', message_id='sa2'),
             message('user', 'current', message_id='current')],
            snapshot=empty_snapshot(), assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=SYSTEM_BYTES + 40,
            prior_summaries=[prior], conversation_id=uuid4(), compaction=config)
    stats = tight.value.stats
    assert 'mandatory_summary_exceeded' in stats['degradation']
    assert stats['layers']['summary']['bytes'] > 0
    assert stats['layers']['current']['bytes'] > 0
    assert sum(layer['bytes'] for layer in stats['layers'].values()) == (
        stats['bytes'] + stats['systemBytes'] - 4)
    assert stats['tombstones'] == 1


def test_api_local_below_threshold_reuses_native_session_without_rebuild(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '5000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '1500')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '100000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    sessions = []

    async def stream(self, run):
        saved = run.native_session({})
        sessions.append({
            'resumed': saved['sessionId'] if saved else None,
            'mode': saved.get('resumeMode') if saved else None,
            'rebuild': run.rebuild_native_context,
        })
        run.save_native_session('native-local-reuse', {})
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first local request ' + 'a' * 100)
    turn_id = str(uuid4())
    send_turn(client, path, cid, 'second local request ' + 'b' * 100, turn_id=turn_id)
    assert sessions[0]['resumed'] is None
    assert sessions[1]['resumed'] == 'native-local-reuse'
    assert sessions[1]['mode'] in {'append', 'delta'}
    assert all(item['rebuild'] is False for item in sessions)
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    assert timing['summary']['contextBudget']['compaction']['triggered'] is False
    assert timing['summary']['compaction']['events'] == []
    assert timing['summary']['compaction']['mode'] == 'local'
    assert timing['summary']['compaction']['localCompactionCount'] == 0
    assert timing['summary']['compaction']['sessionRebuildCount'] == 0


def test_api_local_compaction_uses_selected_model_window_and_recomputes_on_switch(
        compression_assistant, monkeypatch, tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    for name in ('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS',
                 'OPENDIRECTOR_COMPACTION_BUFFER_TOKENS',
                 'OPENDIRECTOR_COMPACTION_KEEP_TOKENS',
                 'OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS',
                 'OPENDIRECTOR_CONTEXT_WINDOW_TOKENS'):
        monkeypatch.delenv(name, raising=False)
    small_id, big_id = str(uuid4()), str(uuid4())

    def config(config_id, window, reserve):
        return {
            'id': config_id, 'modelId': f'model-{window}', 'kind': 'agent',
            'url': 'http://models.test/v1', 'connectionType': 'api',
            'protocol': 'openai', 'authMode': 'none', 'apiKey': '',
            'contextWindowTokens': window, 'outputReserveTokens': reserve,
        }

    configs = {small_id: config(small_id, 12000, 2000), big_id: config(big_id, 100000, 1000)}
    monkeypatch.setattr(
        ModelConfigs, 'resolve',
        lambda self, config_id, kind, **kwargs: dict(configs[config_id]))
    cid = client.get(path).json()['conversationId']
    turn_ids = []
    for config_id in (small_id, big_id):
        turn_id = str(uuid4())
        turn_ids.append(turn_id)
        response = client.post(path + '/turns', json={
            'id': turn_id, 'runtime': 'default', 'conversationId': cid,
            'modelId': config_id, 'text': f'request {config_id}'})
        assert response.status_code == 200, response.text
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith('data: ')]
        assert events[-1]['conversation']['messages'][-1]['status'] == 'complete'
    small_timing = json.loads(
        next(tmp_path.glob(f'**/agent-runs/timing/{turn_ids[0]}.json')).read_text())
    small_report = small_timing['summary']['compaction']
    assert small_report['mode'] == 'local'
    assert small_report['windowKnown'] is True
    assert small_report['windowSource'] == 'model'
    assert small_report['effectiveWindowTokens'] == 12000
    assert small_report['bufferTokens'] == 1800
    assert small_report['keepTokens'] == 8200
    assert small_report['outputReserveTokens'] == 2000
    big_timing = json.loads(
        next(tmp_path.glob(f'**/agent-runs/timing/{turn_ids[1]}.json')).read_text())
    big_report = big_timing['summary']['compaction']
    assert big_report['effectiveWindowTokens'] == 100000
    assert big_report['bufferTokens'] == 15000
    assert big_report['keepTokens'] == 15000
    assert big_report['outputReserveTokens'] == 1000


def test_api_summary_write_failure_preserves_non_summary_rebuild_reasons(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    monkeypatch.setattr(
        agent.Conversations, 'append_summary',
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError('disk full during summary write')))
    real_select = agent.select_context

    def select_with_tombstone_reason(*args, **kwargs):
        selection = real_select(*args, **kwargs)
        reasons = list(selection.stats.get('rebuildReasons') or [])
        if selection.summary is not None and 'tombstones' not in reasons:
            reasons.append('tombstones')
        return replace(
            selection,
            rebuild=bool(selection.rebuild or reasons),
            stats={**selection.stats, 'rebuildReasons': reasons})

    monkeypatch.setattr(agent, 'select_context', select_with_tombstone_reason)
    cid = client.get(path).json()['conversationId']
    send_turn(client, path, cid, 'first request ' + 'a' * 600)
    send_turn(client, path, cid, 'second request ' + 'b' * 600)
    turn_id = str(uuid4())
    response = send_turn(client, path, cid, 'third request ' + 'c' * 600, turn_id=turn_id)
    events = [json.loads(line[6:]) for line in response.text.splitlines()
              if line.startswith('data: ')]
    reply = events[-1]['conversation']['messages'][-1]
    assert reply['status'] == 'complete'
    assert 'summaryRef' not in reply
    assert runs[-1].rebuild_native_context is True
    timing = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn_id}.json')).read_text())
    budget = timing['summary']['contextBudget']
    assert budget['summaryRef'] is None
    assert 'tombstones' in budget['rebuildReasons']
    assert 'session_rebuild' not in budget['rebuildReasons']
    report = timing['summary']['compaction']
    assert report['localCompactionCount'] == 0
    assert report['sessionRebuildCount'] == 0
    assert any(event.get('phase') == 'failed' for event in report['events'])
    assert not any(event.get('phase') in {'compacted', 'fallback'}
                   or event.get('type') == 'session.rebuild' for event in report['events'])
    assert budget['compaction']['triggered'] is False


def test_api_redacts_credentials_from_summary_trace_and_provider_request(
        compression_assistant, monkeypatch, tmp_path):
    client, path, contexts, runs = compression_assistant
    monkeypatch.setenv('OPENDIRECTOR_MEMORY', 'off')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_MODE', 'local')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_BUFFER_TOKENS', '120')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_KEEP_TOKENS', '100')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS', '10000')
    monkeypatch.setenv('OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS', '0')
    credentials = (
        'sk-synthetic-user-123456789', 'synthetic-api-key-value',
        'synthetic-password', 'sk-synthetic-assistant-987654',
        'c3ludGhldGljOnNlY3JldA==', 'synthetic-env-secret',
        'synthetic-token-secret')
    first_text = (
        '不要删除资产 Authorization: Bearer sk-synthetic-user-123456789\n'
        'Authorization: Basic c3ludGhldGljOnNlY3JldA==\n'
        'Authorization: Token synthetic-token-secret\n'
        'OPENAI_API_KEY=synthetic-env-secret\n'
        'api_key=synthetic-api-key-value password: synthetic-password\n'
        + 'first request ' + 'a' * 600)
    cid = client.get(path).json()['conversationId']
    turn_ids = []
    for index, text in enumerate((
            first_text,
            'second request ' + 'b' * 600,
            'third request ' + 'c' * 600)):
        turn_id = str(uuid4())
        turn_ids.append(turn_id)
        response = send_turn(client, path, cid, text, turn_id=turn_id)
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith('data: ')]
        assert events[-1]['conversation']['messages'][-1]['status'] == 'complete'
    provider_request = json.dumps(contexts[-1], ensure_ascii=False)
    summaries = next(tmp_path.glob('**/agent-runs/conversations/summaries.json'))
    summary_text = summaries.read_text(encoding='utf-8')
    timing_path = next(tmp_path.glob(f'**/agent-runs/timing/{turn_ids[-1]}.json'))
    timing_text = timing_path.read_text(encoding='utf-8')
    trace_texts = [
        path.read_text(encoding='utf-8')
        for path in tmp_path.glob(f'**/agent-runs/{turn_ids[-1]}.*.jsonl')]
    assert trace_texts
    assert '[REDACTED]' in provider_request
    for credential in credentials:
        assert credential not in provider_request
        assert credential not in summary_text
        assert credential not in timing_text
        for text in trace_texts:
            assert credential not in text
    trace_path = next(tmp_path.glob(
        f'**/agent-runs/{turn_ids[-1]}.{native.bundled_engine()}.jsonl'))
    trace_records = [json.loads(line) for line in trace_path.read_text().splitlines() if line]
    assert any(record.get('type') == 'compaction' and record.get('source') == 'local'
               for record in trace_records)


def test_harness_compaction_event_evidence_redacts_credentials():
    tracker = compaction.CompactionTracker()
    tracker.observe('pi', {
        'type': 'compaction_start',
        'reason': 'threshold api_key=sk-harness-reason-123456',
        'tokensBefore': 50000,
    })
    tracker.observe('pi', {
        'type': 'compaction_end',
        'reason': 'threshold',
        'firstKeptEntryId': 'entry-1',
        'aborted': False,
        'errorMessage': 'password: harness-error-secret',
    })
    rendered = json.dumps(tracker.events, ensure_ascii=False)
    assert 'sk-harness-reason-123456' not in rendered
    assert 'harness-error-secret' not in rendered
    assert '[REDACTED]' in rendered
    assert all('sk-harness-reason-123456' not in json.dumps(event.get('evidence'))
               for event in tracker.events)


def test_rendered_retained_current_and_legacy_tombstones_redact_credentials(tmp_path):
    history = []
    for index in range(5):
        history.append(message(
            'user',
            f'request {index} token: sk-retained-user-{index}23456',
            message_id=f'user-{index}',
            attachments=[{'id': f'asset-{index}', 'name': f'token: sk-legacy-asset-{index}23456',
                          'assetRef': {'assetId': f'asset-{index}', 'revision': 1,
                                       'fingerprint': 'sha256:' + 'a' * 64, 'kind': 'image'}}],
            turnReferences=[{'id': f'ref-{index}', 'name': f'password: legacy-ref-secret-{index}',
                             'asset': {'assetId': 'missing', 'revision': 1,
                                       'fingerprint': 'sha256:' + 'b' * 64, 'kind': 'image'}}]))
        history.append(message(
            'assistant',
            f'reply {index} Authorization: Bearer sk-retained-reply-{index}23456',
            message_id=f'reply-{index}',
            tools=[{'id': f'tool-{index}', 'name': 'run',
                    'arguments': {'apiKey': f'sk-tool-argument-{index}23456'},
                    'result': f'secret=tool-result-secret-{index}', 'status': 'complete'}]))
    history.append(message(
        'user', 'current api_key=sk-current-request-123456', message_id='current'))
    config = compaction.CompactionConfig(mode='local', buffer_tokens=1, keep_tokens=50,
                                         effective_window_tokens=10_000)
    selection = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[valid_summary(throughTurnId='user-0', turnCount=1)],
        compaction=config)
    rendered = json.dumps([item['content'] for item in selection.messages], ensure_ascii=False)
    summary = json.dumps(selection.summary, ensure_ascii=False)
    for index in range(5):
        for secret in (f'sk-retained-user-{index}23456',
                       f'sk-retained-reply-{index}23456',
                       f'sk-legacy-asset-{index}23456',
                       f'legacy-ref-secret-{index}',
                       f'sk-tool-argument-{index}23456',
                       f'tool-result-secret-{index}'):
            assert secret not in rendered
            assert secret not in summary
    assert 'sk-current-request-123456' not in rendered
    assert '[REDACTED]' in rendered
    assert compaction.summary_problem(selection.summary) is None
    off = compaction.CompactionConfig(mode='off', buffer_tokens=1, keep_tokens=0,
                                      effective_window_tokens=100)
    rolled_back = select_context(
        history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
        preferences=None, runtime='deepseek', budget=100_000,
        prior_summaries=[selection.summary], compaction=off)
    rolled_text = json.dumps(
        [item['content'] for item in rolled_back.messages]
        + [rolled_back.summary], ensure_ascii=False)
    for marker in ('sk-current-request-123456', 'sk-legacy-asset-0', 'legacy-ref-secret-0'):
        assert marker not in rolled_text


def test_redaction_handles_bearer_json_keys_escaped_payloads_and_key_names():
    payload = (
        'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload-sig.key-123456\n'
        'authorization = Bearer opaque-token-999\n'
        '{"apiKey": "plain-json-secret-value", "password": "hunter2"}\n'
        '{\\"apiKey\\": \\"escaped-json-secret\\", \\"password\\": \\"hunter2\\"}\n'
        '{"payload": "{\\"apiKey\\": \\"nested-escaped-secret\\"}"}'
    )
    redacted = compaction.redact_credentials(payload)
    for secret in (
        'eyJhbGciOiJIUzI1NiJ9.payload-sig.key-123456',
        'opaque-token-999',
        'plain-json-secret-value',
        'hunter2',
        'escaped-json-secret',
        'nested-escaped-secret',
    ):
        assert secret not in redacted
    assert 'Authorization: [REDACTED]' in redacted
    assert 'authorization = [REDACTED]' in redacted
    assert '"apiKey": "[REDACTED]"' in redacted
    assert '\\"apiKey\\": \\"[REDACTED]\\"' in redacted
    assert compaction.redact_credentials(redacted) == redacted
    assert compaction.redact_value({
        'apiKey': 'supersecret',
        'password': {'x': 1},
        'nested': {'token': 'abc'},
        'totalTokens': 300,
        'list': [{'client_secret': 'nope'}],
    }) == {
        'apiKey': '[REDACTED]',
        'password': '[REDACTED]',
        'nested': {'token': '[REDACTED]'},
        'totalTokens': 300,
        'list': [{'client_secret': '[REDACTED]'}],
    }
    detected = compaction.detect_compaction('pi', {
        'type': 'compaction',
        'reason': 'Authorization: Bearer opaque-token-123',
        'errorMessage': '{"apiKey": "detected-secret"}',
    })
    serialized = json.dumps(detected, ensure_ascii=False)
    assert 'opaque-token-123' not in serialized
    assert 'detected-secret' not in serialized
    assert '[REDACTED]' in serialized


def test_redaction_handles_authorization_schemes_env_keys_escaped_nesting_and_dict_keys():
    nested = json.dumps({
        'payload': json.dumps({
            'payload': json.dumps(
                {'api_key': 'secretvalue6'}, separators=(',', ':')),
        }, separators=(',', ':')),
    }, separators=(',', ':'))
    payload = '\n'.join([
        'Authorization: Basic dXNlcjpwYXNz',
        'Authorization: Digest username="u", response="secret-response"',
        'Authorization: Token abcDEF123456',
        'Basic c3RhbmRhbG9uOnNlY3JldA==',
        'Token standaloneTOKEN9876',
        'Digest username="standalone", response="standalone-response"',
        'sk-standaloneSECRET1234',
        'basic authentication works',
        'token classification is fine',
        'Bearer: abcDEF123456',
        'OPENAI_API_KEY=secretvalue1',
        'secret_key=secretvalue2',
        'x-api-key: secretvalue3',
        'my_secret = secretvalue4',
        '{"api key": "secretvalue5"}',
        'password: longsecret with spaces',
        nested,
    ])
    redacted = compaction.redact_credentials(payload)
    for secret in (
        'dXNlcjpwYXNz', 'secret-response', 'abcDEF123456', 'secretvalue1',
        'secretvalue2', 'secretvalue3', 'secretvalue4', 'secretvalue5',
        'secretvalue6', 'longsecret with spaces',
        'c3RhbmRhbG9uOnNlY3JldA==', 'standaloneTOKEN9876',
        'standalone-response', 'sk-standaloneSECRET1234',
    ):
        assert secret not in redacted
    assert 'basic authentication works' in redacted
    assert 'token classification is fine' in redacted
    assert '[REDACTED]\n[REDACTED]\n[REDACTED]\n[REDACTED]' in redacted
    assert 'Authorization: [REDACTED]' in redacted
    assert 'Bearer: abc' not in redacted
    assert 'password: [REDACTED]' in redacted
    assert compaction.redact_credentials(redacted) == redacted
    assert compaction.redact_value({
        'secretKey': 'a',
        'secretAccessKey': 'b',
        'x-api-key': 'c',
        'my_api_key': 'd',
        'my_secret': 'e',
        'api key': 'f',
        'openaiApiKey': 'g',
        'totalTokens': 1,
        'token_count': 2,
    }) == {
        'secretKey': '[REDACTED]',
        'secretAccessKey': '[REDACTED]',
        'x-api-key': '[REDACTED]',
        'my_api_key': '[REDACTED]',
        'my_secret': '[REDACTED]',
        'api key': '[REDACTED]',
        'openaiApiKey': '[REDACTED]',
        'totalTokens': 1,
        'token_count': 2,
    }


def test_compaction_config_fails_closed_without_output_reserve():
    unknown = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_MODE': 'local',
        'OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS': '10000',
    })
    assert unknown.mode == 'off'
    assert unknown.requested_mode == 'local'
    assert unknown.fail_closed_reason == 'output_reserve_unknown'
    assert unknown.output_reserve_known is False
    known = compaction.compaction_config({
        'OPENDIRECTOR_COMPACTION_MODE': 'local',
        'OPENDIRECTOR_COMPACTION_EFFECTIVE_WINDOW_TOKENS': '10000',
        'OPENDIRECTOR_COMPACTION_OUTPUT_RESERVE_TOKENS': '0',
    })
    assert known.mode == 'local'
    assert known.output_reserve_known is True
    assert known.fail_closed_reason is None


def test_direct_config_with_unknown_window_or_output_reserve_never_compacts(tmp_path):
    history = []
    for index in range(8):
        history.append(message('user', f'request {index}', message_id=f'user-{index}'))
        history.append(message('assistant', f'reply {index}', message_id=f'reply-{index}'))
    history.append(message('user', 'current', message_id='current'))
    for config in (
        compaction.CompactionConfig(
            mode='local', window_known=False, output_reserve_known=True, buffer_tokens=1,
            keep_tokens=0, effective_window_tokens=100),
        compaction.CompactionConfig(
            mode='local', window_known=True, output_reserve_known=False, buffer_tokens=1,
            keep_tokens=0, effective_window_tokens=100),
    ):
        assert compaction.should_compact(10**9, config) is False
        selection = select_context(
            history, snapshot=empty_snapshot(), assets={}, directory=tmp_path,
            preferences=None, runtime='deepseek', budget=100_000, compaction=config)
        assert selection.stats['compaction']['triggered'] is False
        assert selection.compaction_events == ()


def test_issue_582_deterministic_acceptance_receipt(tmp_path, monkeypatch):
    receipt = _acceptance_receipt(tmp_path, monkeypatch)
    stored = json.loads(ACCEPTANCE_RECEIPT.read_text(encoding='utf-8'))
    assert stored == receipt
    assert receipt['deterministic'] is True
    assert receipt['realProviderLongTaskCalibration'] == 'open'
    assert receipt['completion']['completedTurns'] == receipt['completion']['totalTurns']
    assert receipt['completion']['completionRate'] == 1.0
    assert receipt['parameters'] == {
        'defaultRequestedMode': 'off',
        'defaultWindowKnown': False,
        'defaultWindowSource': 'none',
        'defaultEffectiveWindowTokens': 0,
        'defaultBufferTokens': 0,
        'defaultKeepTokens': 0,
        'defaultRequestedKeepTokens': 15_000,
        'window200kBufferTokens': 30_000,
        'window200kKeepTokens': 15_000,
        'scenarioEffectiveWindowTokens': 200_000,
        'scenarioBufferTokens': 30_000,
        'scenarioKeepTokens': 15_000,
        'harnessAutocompactBufferTokens': 33_000,
        'bufferDistinctFromHarnessBuffer': True,
        'defaultMode': 'off',
        'mode': 'local',
    }
    assert receipt['compaction']['localCompactionCount'] >= 3
    assert receipt['compaction']['harnessCompactionCount'] == 0
    assert receipt['compaction']['sessionRebuildCount'] == \
        receipt['compaction']['localCompactionCount']
    assert receipt['compaction']['cacheCostOmittedWithoutUsage'] is True
    assert receipt['quality']['allInvariantsHold'] is True
    assert receipt['occupancy']['beforeTrigger']['compactionTriggered'] is False
    assert receipt['occupancy']['firstTriggered']['compactionTriggered'] is True
    assert receipt['occupancy']['firstTriggered']['summaryPresent'] is True
    assert receipt['occupancy']['firstTriggered']['selectedTokens'] < \
        receipt['occupancy']['firstTriggered']['fullHistoryTokens']
    triggered_metrics = receipt['occupancy']['triggeredMetrics']
    assert len({metric['summaryId'] for metric in triggered_metrics}) == len(triggered_metrics)
    assert len({metric['throughTurnId'] for metric in triggered_metrics}) == len(triggered_metrics)
    assert all(metric['compactionTriggered'] for metric in triggered_metrics)
    assert receipt['fakeHarness']['completed'] is True
    assert receipt['fakeHarness']['normalizedCompactionCount'] == 1
    assert receipt['fakeHarness']['localCompactionCount'] == 0
    assert receipt['fakeHarness']['sessionRebuildCount'] == 1
    assert receipt['fakeHarness']['cacheCostOmittedWithoutUsage'] is True
    assert receipt['fakeHarness']['rawTraceCompactionRecords'] == 2
    assert receipt['fakeHarness']['normalizedTraceCompactionRecords'] == 2
    assert receipt['fakeHarness']['normalizedTraceRebuildRecords'] == 1
    assert receipt['fakeHarness']['nativeSessionInvalidated'] is True
    assert receipt['fakeHarness']['resumeReturnsNone'] is True

import asyncio
import hashlib
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from opendirector.agent import native, timing
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolResult, ToolGateway
from opendirector.agent.memory import build_turn_audit
from opendirector.agent.skill_snapshot import _fingerprint_with_digests
from opendirector.agent.skill_telemetry import (
    dependency_downgrades,
    native_skill_reads,
)

pytestmark = pytest.mark.cpu


def _mapping(name, body, dependencies=(), source='builtin'):
    document = f'---\nname: {name}\ndescription: {name} skill\n---\n\n{body}\n'
    guide = b'guide data\n'
    script = b'print("helper")\n'
    contract_document = document.encode('utf-8')
    contract = {
        'schemaVersion': 1,
        'name': name,
        'displayName': {'zh-CN': name, 'en-US': name},
        'description': {'zh-CN': name, 'en-US': name},
        'version': '1.0.0',
        'license': 'MIT',
        'compatibleRuntime': ['*'],
        'dependencies': list(dependencies),
        'resources': [
            {'path': 'references/guide.md', 'role': 'reference', 'load': 'turn',
             'executable': False, 'size': len(guide),
             'sha256': hashlib.sha256(guide).hexdigest()},
            {'path': 'scripts/helper.py', 'role': 'script', 'load': 'turn',
             'executable': True, 'size': len(script),
             'sha256': hashlib.sha256(script).hexdigest()},
        ],
        'entry': 'SKILL.md',
        'checksums': {
            'SKILL.md': hashlib.sha256(contract_document).hexdigest(),
            'references/guide.md': hashlib.sha256(guide).hexdigest(),
            'scripts/helper.py': hashlib.sha256(script).hexdigest(),
        },
        'surface': 'selectable' if dependencies else 'dependency',
        'promptOptimization': None,
    }
    contract_data = json.dumps(contract).encode('utf-8')
    resources = [
        {'path': 'skill.json', 'digest': hashlib.sha256(contract_data).hexdigest(),
         'size': len(contract_data), 'data': contract_data},
        {'path': 'references/guide.md', 'digest': hashlib.sha256(guide).hexdigest(),
         'size': len(guide), 'data': guide},
        {'path': 'scripts/helper.py', 'digest': hashlib.sha256(script).hexdigest(),
         'size': len(script), 'data': script},
    ]
    fingerprint = _fingerprint_with_digests(
        contract_document, [(item['path'], item['data']) for item in resources], [])
    return {
        'name': name,
        'description': f'{name} skill',
        'source': source,
        'layer': source,
        'skillId': str(uuid4()),
        'version': 1,
        'documentFingerprint': fingerprint,
        'contractDigest': 'sha256:' + hashlib.sha256(contract_data).hexdigest(),
        'scriptTrust': 'builtin',
        'document': document,
        'resources': resources,
        'scripts': ['scripts/helper.py'],
    }


def _fixture(runtime, trace, path):
    return {'runtime': runtime, 'trace': trace, 'path': path}


TRACES = [
    _fixture('opencode', {
        'type': 'tool_use',
        'part': {'tool': 'read', 'state': {'input': {
            'filePath': '/tmp/turn/work/.agents/skills/play/references/guide.md'}}},
    }, 'references/guide.md'),
    _fixture('opencode', {
        'type': 'tool_use',
        'part': {'tool': 'read', 'state': {'input': {
            'filePath': '/tmp/turn/work/.agents/skills/play/SKILL.md'}}},
    }, None),
    _fixture('claude', {
        'type': 'assistant',
        'message': {'content': [{'type': 'tool_use', 'name': 'Read', 'input': {
            'file_path': 'plugin/skills/play/scripts/helper.py'}}]},
    }, 'scripts/helper.py'),
    _fixture('codex', {
        'type': 'item.completed',
        'item': {'type': 'command_execution', 'command':
                 'cat .agents/skills/play/references/guide.md'},
    }, 'references/guide.md'),
    _fixture('pi', {
        'type': 'tool_execution_end',
        'toolCallId': 'read-helper', 'toolName': 'read',
        'args': {'path': '.agents/skills/play/scripts/helper.py'},
        'result': {'content': [{'type': 'text', 'text': 'ok'}]},
    }, 'scripts/helper.py'),
    _fixture('deepseek', {
        'method': 'session/update',
        'params': {'update': {
            'sessionUpdate': 'tool_call', 'toolCallId': 'read-guide', 'title': 'read',
            'rawInput': {'path': '.agents/skills/play/references/guide.md'},
            'status': 'completed',
        }},
    }, 'references/guide.md'),
]


@pytest.mark.parametrize('fixture', TRACES, ids=lambda item: item['runtime'])
def test_native_recorded_traces_map_to_frozen_skill_reads(fixture):
    play = _mapping('play', 'play body')
    records = native_skill_reads(fixture['runtime'], fixture['trace'], [play])
    assert len(records) == 1
    record = records[0]
    assert record['name'] == 'play'
    assert record['documentFingerprint'] == play['documentFingerprint']
    assert record['contractDigest'] == play['contractDigest']
    if fixture['path'] is None:
        assert record['kind'] == 'manifest'
        assert 'path' not in record
        assert record['digest'] == 'sha256:' + hashlib.sha256(play['document'].encode()).hexdigest()
    else:
        assert record['kind'] == ('script' if fixture['path'].startswith('scripts/') else 'resource')
        assert record['path'] == fixture['path']
        resource = next(item for item in play['resources'] if item['path'] == fixture['path'])
        assert record['digest'] == 'sha256:' + resource['digest']


def test_native_skill_tool_invocation_uses_manifest_without_path():
    play = _mapping('play', 'play body')
    trace = {
        'type': 'assistant',
        'message': {'content': [{'type': 'tool_use', 'name': 'Skill',
                                 'input': {'skill': 'opendirector:play'}}]},
    }
    records = native_skill_reads('claude', trace, [play])
    assert records == [{
        'kind': 'manifest',
        'name': 'play',
        'skillId': play['skillId'],
        'version': 1,
        'documentFingerprint': play['documentFingerprint'],
        'contractDigest': play['contractDigest'],
        'scriptTrust': 'builtin',
        'digest': 'sha256:' + hashlib.sha256(play['document'].encode()).hexdigest(),
    }]


def test_native_telemetry_ignores_unrelated_and_unsupported_events():
    play = _mapping('play', 'play body')
    assert native_skill_reads('antigravity', {'event': 'step_update'}, [play]) == []
    assert native_skill_reads('opencode', {'type': 'text', 'part': {'text': 'ok'}}, [play]) == []
    unrelated = {
        'type': 'tool_use',
        'part': {'tool': 'read', 'state': {'input': {
            'filePath': '/tmp/other/skills/play/SKILL.md'}}},
    }
    assert native_skill_reads('opencode', unrelated, [play]) == []
    lookalike = {
        'type': 'tool_use',
        'part': {'tool': 'read', 'state': {'input': {
            'filePath': '/tmp/other.agents/skills/play/SKILL.md'}}},
    }
    assert native_skill_reads('opencode', lookalike, [play]) == []
    assert native_skill_reads('opencode', {
        'type': 'tool_use', 'part': {'tool': 'read', 'state': {'input': {
            'filePath': '.agents/skills/play/../secret.txt'}}},
    }, [play]) == []


def test_dependency_downgrades_distinguish_missing_and_unmaterialized_stages():
    play = _mapping('play', 'play body', dependencies=('stage-a', 'stage-b'))
    stage_a = _mapping('stage-a', 'stage a')
    assert dependency_downgrades(['play'], [play, stage_a]) == [
        {'skill': 'play', 'stage': 'stage-b', 'reason': 'dependency_unavailable'}
    ]
    stage_b = _mapping('stage-b', 'stage b')
    assert dependency_downgrades(['play'], [play, stage_a, stage_b],
                                 {'play', 'stage-a'}) == [
        {'skill': 'play', 'stage': 'stage-b', 'reason': 'stage_not_materialized'}
    ]
    assert dependency_downgrades(['play'], [play, stage_a, stage_b],
                                 {'play', 'stage-a', 'stage-b'}) == []
    assert dependency_downgrades(['stage-a'], [play, stage_a]) == []


def test_native_telemetry_ignores_writes_searches_failures_and_undeclared_paths():
    play = _mapping('play', 'play body')
    ignored = [
        ('opencode', {
            'type': 'tool_use',
            'part': {'tool': 'write', 'state': {'input': {
                'filePath': '.agents/skills/play/SKILL.md'}}},
        }),
        ('opencode', {
            'type': 'tool_use',
            'part': {'tool': 'read', 'state': {'status': 'error', 'input': {
                'filePath': '.agents/skills/play/SKILL.md'}}},
        }),
        ('opencode', {
            'type': 'tool_use',
            'part': {'tool': 'read', 'state': {'status': 'running', 'input': {
                'filePath': '.agents/skills/play/SKILL.md'}}},
        }),
        ('claude', {
            'type': 'assistant',
            'message': {'content': [{'type': 'tool_use', 'name': 'Grep', 'input': {
                'pattern': '.agents/skills/play/SKILL.md'}}]},
        }),
        ('claude', {
            'type': 'assistant',
            'message': {'content': [{'type': 'tool_use', 'name': 'skill_writer', 'input': {
                'name': 'play'}}]},
        }),
        ('codex', {
            'type': 'item.completed',
            'item': {'type': 'command_execution',
                     'command': 'echo .agents/skills/play/SKILL.md > /tmp/out'},
        }),
        ('codex', {
            'type': 'item.completed',
            'item': {'type': 'command_execution',
                     'command': 'cat .agents/skills/play/SKILL.md', 'exit_code': 1},
        }),
        ('pi', {
            'type': 'tool_execution_end', 'toolName': 'read',
            'args': {'path': '.agents/skills/play/SKILL.md'}, 'isError': True,
        }),
        ('deepseek', {
            'method': 'session/update',
            'params': {'update': {
                'sessionUpdate': 'tool_call', 'title': 'search', 'rawInput': {
                    'query': '.agents/skills/play/SKILL.md'}}},
        }),
    ]
    for runtime, trace in ignored:
        assert native_skill_reads(runtime, trace, [play]) == [], (runtime, trace)
    started = {'type': 'item.started', 'item': {
        'type': 'command_execution', 'command': 'cat .agents/skills/play/SKILL.md'}}
    updated = {'type': 'item.updated', 'item': {
        'type': 'command_execution', 'command': 'cat .agents/skills/play/SKILL.md'}}
    assert native_skill_reads('codex', started, [play]) == []
    assert native_skill_reads('codex', updated, [play]) == []
    undeclared = {
        'type': 'tool_use',
        'part': {'tool': 'read', 'state': {'input': {
            'filePath': '.agents/skills/play/references/missing.md'}}},
    }
    assert native_skill_reads('opencode', undeclared, [play]) == []


def test_native_pi_reads_commit_only_successful_tool_end():
    play = _mapping('play', 'play body')
    state = {}
    start = {
        'type': 'tool_execution_start', 'toolCallId': 'c1', 'toolName': 'read',
        'args': {'path': '.agents/skills/play/SKILL.md'},
    }
    assert native_skill_reads('pi', start, [play], state) == []
    failed = {
        'type': 'tool_execution_end', 'toolCallId': 'c1', 'toolName': 'read',
        'isError': True, 'result': {'isError': True, 'content': []},
    }
    assert native_skill_reads('pi', failed, [play], state) == []
    assert state.get('pending') == {}
    again = {
        'type': 'tool_execution_start', 'toolCallId': 'c2', 'toolName': 'read',
        'args': {'path': '.agents/skills/play/SKILL.md'},
    }
    assert native_skill_reads('pi', again, [play], state) == []
    ok = {
        'type': 'tool_execution_end', 'toolCallId': 'c2', 'toolName': 'read',
        'result': {'content': [{'type': 'text', 'text': 'body'}]},
    }
    records = native_skill_reads('pi', ok, [play], state)
    assert [(item['kind'], item['name']) for item in records] == [('manifest', 'play')]


def test_native_pi_message_end_defers_until_successful_tool_end():
    play = _mapping('play', 'play body')
    state = {}
    message = {
        'type': 'message_end',
        'message': {'role': 'assistant', 'content': [{
            'type': 'toolCall', 'id': 'read-play', 'name': 'read',
            'arguments': {'path': '.agents/skills/play/SKILL.md'},
        }]},
    }
    assert native_skill_reads('pi', message, [play], state) == []
    assert ('pi', 'read-play') in state.get('pending', {})
    failed = {
        'type': 'tool_execution_end', 'toolCallId': 'read-play', 'toolName': 'read',
        'isError': True, 'result': {'isError': True, 'content': []},
    }
    assert native_skill_reads('pi', failed, [play], state) == []
    assert state.get('pending') == {}
    retry = {
        'type': 'message_end',
        'message': {'role': 'assistant', 'content': [{
            'type': 'toolCall', 'id': 'read-play-2', 'name': 'read',
            'arguments': {'path': '.agents/skills/play/SKILL.md'},
        }]},
    }
    assert native_skill_reads('pi', retry, [play], state) == []
    start = {
        'type': 'tool_execution_start', 'toolCallId': 'read-play-2', 'toolName': 'read',
        'args': {'path': '.agents/skills/play/SKILL.md'},
    }
    assert native_skill_reads('pi', start, [play], state) == []
    ok = {
        'type': 'tool_execution_end', 'toolCallId': 'read-play-2', 'toolName': 'read',
        'result': {'isError': False, 'content': [{'type': 'text', 'text': 'body'}]},
    }
    records = native_skill_reads('pi', ok, [play], state)
    assert [(item['kind'], item['name']) for item in records] == [('manifest', 'play')]
    assert state.get('pending') == {}


def test_native_deepseek_reads_commit_only_on_completed_status():
    play = _mapping('play', 'play body')
    state = {}
    pending = {
        'method': 'session/update',
        'params': {'update': {
            'sessionUpdate': 'tool_call', 'toolCallId': 'c1', 'title': 'read',
            'rawInput': {'path': '.agents/skills/play/SKILL.md'}, 'status': 'in_progress',
        }},
    }
    assert native_skill_reads('deepseek', pending, [play], state) == []
    failed = {
        'method': 'session/update',
        'params': {'update': {
            'sessionUpdate': 'tool_call_update', 'toolCallId': 'c1', 'status': 'failed',
        }},
    }
    assert native_skill_reads('deepseek', failed, [play], state) == []
    assert state.get('pending') == {}
    assert native_skill_reads('deepseek', pending, [play], state) == []
    title_only = {
        'method': 'session/update',
        'params': {'update': {
            'sessionUpdate': 'tool_call_update', 'toolCallId': 'c1',
            'title': 'read (retry)', 'status': 'in_progress',
        }},
    }
    assert native_skill_reads('deepseek', title_only, [play], state) == []
    assert state['pending'][('deepseek', 'c1')] == ('read', {'path': '.agents/skills/play/SKILL.md'})
    completed_title_only = {
        'method': 'session/update',
        'params': {'update': {
            'sessionUpdate': 'tool_call_update', 'toolCallId': 'c1',
            'title': 'read (retry)', 'status': 'completed', 'content': [],
        }},
    }
    records = native_skill_reads('deepseek', completed_title_only, [play], state)
    assert [(item['kind'], item['name']) for item in records] == [('manifest', 'play')]
    assert state.get('pending') == {}


@pytest.mark.parametrize('runtime', ['claude', 'workbuddy'])
def test_native_claude_reads_commit_only_successful_tool_results(runtime):
    play = _mapping('play', 'play body')
    state = {}
    tool_uses = {
        'type': 'assistant',
        'message': {'content': [
            {'type': 'tool_use', 'id': 'call-read', 'name': 'Read',
             'input': {'file_path': '.agents/skills/play/SKILL.md'}},
            {'type': 'tool_use', 'id': 'call-skill-fail', 'name': 'Skill',
             'input': {'skill': 'play'}},
            {'type': 'tool_use', 'id': 'call-skill-ok', 'name': 'Skill',
             'input': {'skill': 'play'}},
        ]},
    }
    assert native_skill_reads(runtime, tool_uses, [play], state) == []
    failed = {
        'type': 'user',
        'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'call-read', 'is_error': True},
            {'type': 'tool_result', 'tool_use_id': 'call-skill-fail', 'is_error': True},
        ]},
    }
    assert native_skill_reads(runtime, failed, [play], state) == []
    succeeded = {
        'type': 'user',
        'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'call-skill-ok', 'is_error': False},
        ]},
    }
    records = native_skill_reads(runtime, succeeded, [play], state)
    assert [(record['kind'], record['name']) for record in records] == [('manifest', 'play')]
    assert native_skill_reads(runtime, succeeded, [play], state) == []


def test_native_runtime_deduplicates_gateway_and_native_reads_in_both_orders(
        tmp_path, monkeypatch):
    play = _mapping('play', 'play body')
    events = [
        {'type': 'tool_use', 'part': {'tool': 'read', 'state': {'input': {
            'filePath': '.agents/skills/play/SKILL.md'}}}},
        {'type': 'text', 'part': {'text': 'ok'}},
    ]
    _capture_command(tmp_path, monkeypatch, 'opencode', events)

    async def closed():
        pass

    def make_run(reads):
        directory = tmp_path / f'project-{uuid4()}'
        directory.mkdir()
        return RunContext(
            runtime='opencode', project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
            directory=directory, config=None,
            messages=[{'role': 'user', 'content': 'Use the playbook'}],
            selected_skills=['play'], runtime_model='test-model', skills=[play],
            skill_reads=reads,
        )

    gateway_record = {
        'kind': 'manifest', 'name': 'play', 'skillId': play['skillId'], 'version': 1,
        'documentFingerprint': play['documentFingerprint'],
        'contractDigest': play['contractDigest'], 'scriptTrust': 'builtin',
        'digest': 'sha256:' + hashlib.sha256(play['document'].encode()).hexdigest(),
    }

    async def consume(run):
        return [item async for item in native.NativeRuntime().stream(
            run, SimpleNamespace(close=closed))]

    first = make_run([dict(gateway_record)])
    asyncio.run(consume(first))
    assert [(item['kind'], item['name']) for item in first.skill_reads] == [('manifest', 'play')]

    second = make_run([])
    original = native.native_skill_reads
    injected = []

    def interleaved(runtime, raw, catalog, state=None):
        if not injected:
            injected.append(True)
            gateway = ToolGateway.__new__(ToolGateway)
            gateway.run = second
            gateway._note_skill_read('skill_content', {'name': 'play'},
                                     ToolResult(value={'name': 'play', 'digest': gateway_record['digest']}))
        return original(runtime, raw, catalog, state)

    monkeypatch.setattr(native, 'native_skill_reads', interleaved)
    asyncio.run(consume(second))
    assert injected == [True]
    gateway = ToolGateway.__new__(ToolGateway)
    gateway.run = second
    gateway._note_skill_read('skill_content', {'name': 'play'},
                             ToolResult(value={'name': 'play', 'digest': gateway_record['digest']}))
    assert [(item['kind'], item['name']) for item in second.skill_reads] == [('manifest', 'play')]


def test_gateway_classifies_script_reads_and_skips_duplicates():
    play = _mapping('play', 'play body')
    gateway = ToolGateway.__new__(ToolGateway)
    gateway.run = SimpleNamespace(skills=[play], skill_reads=[])
    digest = 'sha256:' + 'b' * 64
    gateway._note_skill_read('skill_content', {'name': 'play', 'path': 'scripts/helper.py'},
                             ToolResult(value={'name': 'play', 'digest': digest}))
    assert gateway.run.skill_reads[0]['kind'] == 'script'
    assert gateway.run.skill_reads[0]['path'] == 'scripts/helper.py'
    assert gateway.run.skill_reads[0]['digest'] == digest
    gateway._note_skill_read('skill_content', {'name': 'play', 'path': 'scripts/helper.py'},
                             ToolResult(value={'name': 'play', 'digest': digest}))
    assert len(gateway.run.skill_reads) == 1


def test_audit_and_read_projection_preserve_downgrade_and_telemetry(tmp_path):
    play = _mapping('play', 'play body')
    read = {
        'kind': 'resource', 'name': 'play', 'path': 'references/guide.md',
        'digest': 'sha256:' + 'c' * 64, 'documentFingerprint': play['documentFingerprint'],
    }
    downgrade = {'skill': 'play', 'stage': 'stage-b', 'reason': 'stage_not_materialized'}
    audit = build_turn_audit(
        memory_mode='off', memory_context=None, capability=None, runtime='opencode',
        model=None, config_fingerprint=None, selected_skills=['play'],
        skill_reads=[read], skill_downgrades=[downgrade], skill_read_telemetry='available',
    )
    assert audit['skills']['downgrade'] == [downgrade]
    assert audit['skills']['readTelemetry'] == 'available'
    assert audit['skills']['reads'][0]['path'] == 'references/guide.md'
    turn = uuid4()
    timing.write(tmp_path, turn, {}, 1.0, audit=audit)
    projected = timing.read_audit(tmp_path, turn)
    assert projected['skills'] == {
        'selected': ['play'],
        'resolved': [],
        'reads': [{
            'name': 'play', 'documentFingerprint': play['documentFingerprint'],
            'kind': 'resource', 'path': 'references/guide.md', 'digest': 'sha256:' + 'c' * 64,
        }],
        'downgrade': [downgrade],
        'readTelemetry': 'available',
    }
    unavailable = build_turn_audit(
        memory_mode='off', memory_context=None, capability=None, runtime='jiuwenswarm',
        model=None, config_fingerprint=None, selected_skills=[], skill_reads=[],
        skill_downgrades=[], skill_read_telemetry='unavailable',
    )
    assert unavailable['skills']['readTelemetry'] == 'unavailable'
    script_read = {
        'kind': 'script', 'name': 'play', 'path': 'scripts/helper.py',
        'digest': 'sha256:' + 'd' * 64, 'documentFingerprint': play['documentFingerprint'],
        'scriptTrust': 'builtin',
    }
    script_audit = build_turn_audit(
        memory_mode='off', memory_context=None, capability=None, runtime='opencode',
        model=None, config_fingerprint=None, selected_skills=['play'],
        skill_reads=[script_read], skill_downgrades=[], skill_read_telemetry='available',
    )
    script_turn = uuid4()
    timing.write(tmp_path, script_turn, {}, 1.0, audit=script_audit)
    script_projected = timing.read_audit(tmp_path, script_turn)
    assert script_projected['skills']['reads'][0]['scriptTrust'] == 'builtin'


def _capture_command(tmp_path, monkeypatch, runtime, events):
    capture = tmp_path / 'capture.json'
    source = (
        'import json, os, sys\nfrom pathlib import Path\n'
        'sys.stdin.read()\n'
        f"Path({str(capture)!r}).write_text(json.dumps({{'cwd': os.getcwd()}}))\n"
        + '\n'.join(f'print(json.dumps({event!r}), flush=True)' for event in events)
    )
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'codex_isolation_flags', lambda _: ())
    monkeypatch.setattr(native, 'command', lambda *args, **kwargs: (
        [sys.executable, '-c', source], {'OPENDIRECTOR_AGENT_SOCKET': 'unused'}))
    return capture


@pytest.mark.parametrize('runtime', ['opencode', 'claude', 'codex'])
def test_native_runtime_materializes_stage_dependencies_and_records_reads(
        tmp_path, monkeypatch, runtime):
    play = _mapping('play', 'play body', dependencies=('stage-a',))
    stage = _mapping('stage-a', 'stage a')
    events = {
        'opencode': [
            {'type': 'tool_use', 'part': {'tool': 'read', 'state': {'input': {
                'filePath': '.agents/skills/stage-a/references/guide.md'}}}},
            {'type': 'text', 'part': {'text': 'ok'}},
        ],
        'claude': [
            {'type': 'assistant', 'session_id': 'sess', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Read', 'input': {
                    'file_path': 'plugin/skills/play/SKILL.md'}},
                {'type': 'text', 'text': 'ok'},
            ]}},
            {'type': 'result', 'subtype': 'success', 'session_id': 'sess',
             'is_error': False, 'result': 'ok'},
        ],
        'codex': [
            {'type': 'thread.started', 'thread_id': 'sess'},
            {'type': 'item.completed', 'item': {
                'type': 'command_execution',
                'command': 'cat .agents/skills/stage-a/scripts/helper.py'}},
            {'type': 'turn.completed'},
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'ok'}},
        ],
    }[runtime]
    _capture_command(tmp_path, monkeypatch, runtime, events)

    async def closed():
        pass

    async def exercise():
        directory = tmp_path / 'project'
        directory.mkdir(exist_ok=True)
        run = RunContext(
            runtime=runtime, project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
            directory=directory, config=None,
            messages=[{'role': 'user', 'content': 'Use the playbook'}],
            selected_skills=['play'], runtime_model='test-model', skills=[play, stage],
        )
        streamed = [item async for item in native.NativeRuntime().stream(
            run, SimpleNamespace(close=closed))]
        return run, streamed

    run, streamed = asyncio.run(exercise())
    assert any(event.get('type') == 'delta' for event in streamed)
    work = run.work_directory()
    assert (work / '.agents/skills/play/SKILL.md').read_text() == play['document']
    assert (work / '.agents/skills/stage-a/SKILL.md').read_text() == stage['document']
    assert run.skill_downgrades == []
    assert run.skill_read_telemetry == 'available'
    assert len(run.skill_reads) == 1
    expected = {
        'opencode': ('resource', 'stage-a', 'references/guide.md'),
        'claude': ('manifest', 'play', None),
        'codex': ('script', 'stage-a', 'scripts/helper.py'),
    }[runtime]
    assert (run.skill_reads[0]['kind'], run.skill_reads[0]['name'],
            run.skill_reads[0].get('path')) == expected
    assert run.skill_reads[0]['digest'] == (
        'sha256:' + hashlib.sha256(play['document'].encode()).hexdigest()
        if runtime == 'claude' else
        'sha256:' + next(item['digest'] for item in (
            play if runtime == 'claude' else stage)['resources']
            if item['path'] == (expected[2] or 'references/guide.md'))
    )


@pytest.mark.parametrize('runtime', ['opencode', 'claude', 'pi'])
def test_native_runtime_records_downgrade_for_restricted_catalog(
        tmp_path, monkeypatch, runtime):
    play = _mapping('play', 'inline fallback when stage unavailable',
                    dependencies=('stage-a',))
    trace = {
        'opencode': [
            {'type': 'tool_use', 'part': {'tool': 'read', 'state': {'input': {
                'filePath': '.agents/skills/play/SKILL.md'}}}},
            {'type': 'text', 'part': {'text': 'ok'}},
        ],
        'claude': [
            {'type': 'assistant', 'session_id': 'sess', 'message': {'content': [
                {'type': 'tool_use', 'name': 'Read', 'input': {
                    'file_path': 'plugin/skills/play/SKILL.md'}},
                {'type': 'text', 'text': 'ok'},
            ]}},
            {'type': 'result', 'subtype': 'success', 'session_id': 'sess',
             'is_error': False, 'result': 'ok'},
        ],
        'pi': [
            {'type': 'session', 'id': 'sess'},
            {'type': 'tool_execution_start', 'toolCallId': 'read-play', 'toolName': 'read',
             'args': {'path': '.agents/skills/play/SKILL.md'}},
            {'type': 'tool_execution_end', 'toolCallId': 'read-play', 'toolName': 'read',
             'result': {'content': [{'type': 'text', 'text': 'ok'}]}},
            {'type': 'message_end', 'message': {
                'role': 'assistant', 'content': [{'type': 'text', 'text': 'ok'}]}},
            {'type': 'agent_end', 'messages': [
                {'role': 'assistant', 'stopReason': 'stop',
                 'content': [{'type': 'text', 'text': 'ok'}]}]},
        ],
    }[runtime]
    _capture_command(tmp_path, monkeypatch, runtime, trace)

    async def closed():
        pass

    async def exercise():
        run = RunContext(
            runtime=runtime, project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
            directory=tmp_path, config=None,
            messages=[{'role': 'user', 'content': 'Use the playbook'}],
            selected_skills=['play'], runtime_model='test-model', skills=[play],
        )
        streamed = [item async for item in native.NativeRuntime().stream(
            run, SimpleNamespace(close=closed))]
        return run, streamed

    run, streamed = asyncio.run(exercise())
    assert any(event.get('type') == 'delta' for event in streamed)
    assert run.skill_downgrades == [{
        'skill': 'play', 'stage': 'stage-a', 'reason': 'dependency_unavailable',
    }]
    assert run.skill_read_telemetry == 'available'
    assert [(item['kind'], item['name']) for item in run.skill_reads] == [('manifest', 'play')]
    playbook = run.work_directory() / '.agents/skills/play/SKILL.md'
    assert playbook.read_text() == play['document']
    assert 'inline fallback when stage unavailable' in playbook.read_text()
    assert not (run.work_directory() / '.agents/skills/stage-a').exists()
    audit = build_turn_audit(
        memory_mode='off', memory_context=None, capability=None, runtime=runtime,
        model=None, config_fingerprint=None, selected_skills=['play'],
        skill_reads=run.skill_reads,
        skill_downgrades=run.skill_downgrades, skill_read_telemetry=run.skill_read_telemetry,
    )
    assert audit['skills']['downgrade'] == run.skill_downgrades
    assert audit['skills']['readTelemetry'] == 'available'
    assert audit['skills']['reads'][0]['name'] == 'play'


def test_agent_runtimes_codex_default_propagates_read_telemetry(tmp_path, monkeypatch):
    from opendirector.agent import runtime
    from opendirector.infrastructure.creation_projects import CreationProjects
    from opendirector.infrastructure.local_projects import LocalProjects
    from opendirector.infrastructure.model_configs import ModelConfigs

    play = _mapping('play', 'play body')
    events = [
        {'type': 'thread.started', 'thread_id': 'sess'},
        {'type': 'item.completed', 'item': {
            'type': 'command_execution',
            'command': 'cat .agents/skills/play/SKILL.md'}},
        {'type': 'turn.completed'},
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'ok'}},
    ]
    _capture_command(tmp_path, monkeypatch, 'codex', events)

    async def default_model(name, model):
        return 'gpt-default'

    monkeypatch.setattr(runtime, 'resolve_runtime_model', default_model)
    instance = runtime.AgentRuntimes(
        CreationProjects(LocalProjects(tmp_path)), None, ModelConfigs(tmp_path))
    directory = tmp_path / 'project'
    directory.mkdir()
    run = RunContext(
        runtime='codex', project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
        directory=directory, config=None,
        messages=[{'role': 'user', 'content': 'Use the playbook'}],
        selected_skills=['play'], runtime_model=None, skills=[play],
    )

    async def consume():
        return [item async for item in instance.stream(run)]

    streamed = asyncio.run(consume())
    assert {'type': 'model', 'model': 'gpt-default'} in streamed
    assert run.runtime_model is None
    assert run.skill_read_telemetry == 'available'
    assert [(item['kind'], item['name']) for item in run.skill_reads] == [('manifest', 'play')]

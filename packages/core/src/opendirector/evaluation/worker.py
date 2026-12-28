"""Isolated API worker for paired skill evaluation runs."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path


def _install_builtins(root: Path) -> None:
    from opendirector import installation
    from opendirector.agent import skills as agent_skills

    provider = lambda: root
    installation.builtin_skills = provider
    agent_skills.builtin_skills = provider
    installation.builtin_prompt_optimization_skills = lambda kind=None: {}


def _seed_model(source: str, root: Path) -> None:
    from opendirector.infrastructure.model_configs import ModelConfigs

    text = sys.stdin.read() if source == '-' else Path(source).read_text(encoding='utf-8')
    data = json.loads(text)
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict) and isinstance(data.get('providers'), list):
        entries = []
        seen = set()
        for item in [data.get('selected'), *data['providers']]:
            if not isinstance(item, dict):
                continue
            identity = item.get('id') or id(item)
            if identity in seen:
                continue
            seen.add(identity)
            entries.append(item)
    else:
        entries = [data]
    configs = ModelConfigs(root)
    existing = {item.get('id') for item in configs.list()}
    for entry in entries:
        if entry.get('id') and entry['id'] in existing:
            continue
        configs.save(
            entry.get('kind', 'agent'), entry['url'], entry['modelId'], entry.get('apiKey', ''),
            config_id=entry.get('id'),
            connection_type=entry.get('connectionType', 'api'),
            protocol=entry.get('protocol'),
            auth_mode=entry.get('authMode'),
            proxy_mode=entry.get('proxyMode'),
            video_adapter=entry.get('videoAdapter'),
            video_capabilities=entry.get('videoCapabilities'),
            capabilities_supplied=entry.get('videoCapabilities') is not None,
            input_modalities=(entry.get('inputModalities')
                              if entry.get('kind', 'agent') == 'agent' else None),
            capability_auto_check=False,
            next_labs_token=entry.get('nextLabsToken'),
            local_capabilities=entry.get('localCapabilities'),
            _create=True,
        )
        if entry.get('id') and isinstance(entry.get('storage'), dict):
            configs.save_storage(entry['id'], entry['storage'])


def _install_double(plan: dict) -> None:
    from opendirector.agent.gateway import ToolGateway
    from opendirector_api import agent as agent_module

    async def double_stream(self, run):
        run.skill_read_telemetry = 'available'
        gateway = ToolGateway(self.business, run)
        try:
            error_text = plan.get('error')
            if error_text:
                raise RuntimeError(str(error_text))
            prompt = str((run.messages[-1] if run.messages else {}).get('content', ''))
            lowered = prompt.casefold()
            trigger = plan.get('triggerSkill')
            tokens = [str(token).casefold() for token in plan.get('triggerTokens', []) if str(token)]
            triggered = bool(trigger and any(token in lowered for token in tokens))
            names = [trigger] if triggered else list(plan.get('selectedSkills') or [])
            for name in names:
                result = await gateway.call(f'skill-{name}', 'skill_content', {'name': name})
                if result.error:
                    raise RuntimeError(f'skill_content failed: {result.error}')
            if triggered:
                yield {'type': 'model', 'model': plan.get('modelLabel', 'eval-double')}
                yield {'type': 'delta', 'text': f'Triggered {trigger}.'}
                return
            if plan.get('readStages'):
                for stage in plan.get('stages', []):
                    result = await gateway.call(f'stage-{stage}', 'skill_content', {'name': stage})
                    if result.error:
                        raise RuntimeError(f'skill_content failed: {result.error}')
            for index, artifact in enumerate(plan.get('writeArtifacts') or []):
                call_id = f'write-{index}'
                arguments = {
                    'type': 'asset.writeText',
                    'payload': {'name': artifact['name'], 'text': artifact.get('text', '')},
                }
                yield {'type': 'tool', 'id': call_id, 'name': 'execute_command',
                       'status': 'running', 'arguments': arguments}
                result = await gateway.call(call_id, 'execute_command', arguments)
                if result.error:
                    yield {'type': 'tool', 'id': call_id, 'name': 'execute_command',
                           'status': 'failed', 'arguments': arguments, 'error': result.error}
                else:
                    yield {'type': 'tool', 'id': call_id, 'name': 'execute_command',
                           'status': 'complete', 'arguments': arguments}
            if plan.get('toolFailure'):
                failure_arguments = {
                    'type': 'artifact.publish',
                    'payload': {'path': 'missing.txt', 'name': 'missing.txt', 'expectedKind': 'text'},
                }
                result = await gateway.call('fail-tool', 'execute_command', failure_arguments)
                yield {'type': 'tool', 'id': 'fail-tool', 'name': 'execute_command',
                       'status': 'failed' if result.error else 'complete',
                       'arguments': failure_arguments,
                       **({'error': result.error} if result.error else {})}
            usage = plan.get('usage')
            if isinstance(usage, dict):
                folder = Path(run.directory) / 'agent-runs'
                folder.mkdir(parents=True, exist_ok=True)
                trace = folder / f'{run.turn_id}.model.jsonl'
                record = {
                    'event': 'turn.usage', 'turnId': str(run.turn_id),
                    'requestId': 'summary', 'timestamp': 1.0, **usage,
                }
                trace.write_text(json.dumps(record) + '\n', encoding='utf-8')
            runtime_source = plan.get('runtimeSource')
            if runtime_source:
                folder = Path(run.directory) / 'agent-runs'
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f'{run.turn_id}.{runtime_source}.jsonl').write_text(
                    json.dumps({'double': True}) + '\n', encoding='utf-8'
                )
            yield {'type': 'model', 'model': plan.get('modelLabel', 'eval-double')}
            yield {'type': 'delta', 'text': plan.get('reply', 'Evaluation turn complete.')}
        finally:
            await gateway.close()

    agent_module.AgentRuntimes.stream = double_stream
    agent_module.runtime_available = lambda runtime: True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--builtins', type=Path, required=True)
    parser.add_argument('--model-config', required=True)
    parser.add_argument('--double-plan', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    _install_builtins(args.builtins.resolve())
    _seed_model(str(args.model_config), root)
    if args.double_plan:
        _install_double(json.loads(args.double_plan.read_text(encoding='utf-8')))
    import uvicorn
    from opendirector.infrastructure.local_projects import LocalProjects
    from opendirector_api.main import create_app

    app = create_app(LocalProjects(root))
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()

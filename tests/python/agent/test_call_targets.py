from uuid import uuid4

import pytest

from opendirector.agent.call_targets import MAX_NAME, CallTargets, target_ids
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs


@pytest.fixture
def project(tmp_path):
    projects, project_id, session = CreationProjects(LocalProjects(tmp_path)), uuid4(), str(uuid4())

    def run(kind, payload, *versions):
        receipt = projects.execute(parse_command({
            'type': kind, 'projectId': project_id, 'commandId': uuid4(), 'payload': payload,
            'expectedVersions': [{'objectType': 'canvas_item', 'id': item, 'revision': revision}
                                 for item, revision in versions],
        }), session=session, source='ui')
        assert receipt.status == 'applied', receipt

    run('project.create', {'name': 'Names'})
    projects.open(project_id, session)
    return projects, project_id, session, run


def _show(run, project_id, title, binding):
    item = str(uuid4())
    run('canvas.show', {'item': {'id': item, 'projectId': str(project_id), 'kind': 'text', 'title': title, 'binding': binding}})
    return item


def test_a_target_is_named_as_it_was_when_called(project):
    projects, project_id, _, run = project
    item = _show(run, project_id, 'Opening', {'role': 'empty', 'manualText': 'Secret line'})
    targets = CallTargets(projects, project_id)
    move = {'type': 'canvas.move', 'payload': {'items': [{'itemId': item}]}}
    assert targets.name('execute_command', move) == 'Opening'
    run('canvas.update', {'itemId': item, 'title': 'Finale'}, (item, 1))
    assert targets.name('query', {'type': 'object.get', 'objectId': item}) == 'Finale'
    run('canvas.hide', {'itemId': item}, (item, 2))
    assert targets.name('execute_command', move) == 'Finale'


def test_a_shared_object_with_two_names_is_known_but_unnamed(project):
    projects, project_id, _, run = project
    spec, first = str(uuid4()), str(uuid4())
    run('canvas.createGeneration', {
        'spec': {'id': spec, 'projectId': str(project_id), 'kind': 'text', 'purpose': 'generation'},
        'item': {'id': first, 'projectId': str(project_id), 'kind': 'text', 'title': 'Shot  1\n',
                 'binding': {'role': 'generation', 'objectRef': {'id': spec}}},
        'references': [],
    })
    targets = CallTargets(projects, project_id)
    precheck = {'type': 'generation.precheck', 'specIds': [spec]}
    assert targets.name('query', precheck) == 'Shot 1'
    second = _show(run, project_id, 'S' * 200, {'role': 'generation', 'objectRef': {'id': spec}})
    assert targets.name('query', precheck) == ''
    assert targets.name('execute_command', {'payload': {'originItemId': first, 'specId': spec}}) == 'Shot 1'
    assert targets.name('query', {'objectId': second}) == 'S' * MAX_NAME


def test_an_untitled_node_never_borrows_a_name(project):
    projects, project_id, _, run = project
    spec = str(uuid4())
    run('canvas.createGeneration', {
        'spec': {'id': spec, 'projectId': str(project_id), 'kind': 'text', 'purpose': 'generation'},
        'item': {'id': str(uuid4()), 'projectId': str(project_id), 'kind': 'text', 'title': 'Ship',
                 'binding': {'role': 'generation', 'objectRef': {'id': spec}}},
        'references': [],
    })
    untitled = _show(run, project_id, '', {'role': 'empty'})
    targets = CallTargets(projects, project_id)
    assert targets.name('execute_command', {'payload': {'itemId': untitled, 'specId': spec}}) == ''
    assert targets.name('execute_command', {'type': 'canvas.show', 'payload': {'item': {'id': untitled}}}) == ''
    assert targets.name('execute_command', {'type': 'canvas.show', 'payload': {'item': {'id': str(uuid4())}}}) is None


@pytest.mark.parametrize('tool, arguments, expected', [
    ('execute_command', {'payload': {'originItemId': 'item', 'specId': 'spec'}}, ['item', 'spec']),
    ('execute_command', {'payload': {'items': [{'itemId': 'one'}, {'itemId': 'two'}]}}, []),
    ('execute_command', {'payload': {'reference': {'id': 'reference', 'targetSpecId': 'spec'}}}, ['spec']),
    ('execute_command', {'payload': 'text'}, []),
    ('query', {'objectIds': ['job']}, ['job']),
    ('query', {'objectIds': ['job', 'other']}, []),
    ('query', None, []),
    ('read', {'path': 'asset:id'}, ['id']),
    ('asset_download', {'assetId': 'id', 'path': 'asset:other'}, ['id']),
])
def test_only_one_clear_target_names_a_call(tool, arguments, expected):
    assert target_ids(tool, arguments) == expected


@pytest.mark.anyio
@pytest.mark.parametrize('anyio_backend', ['asyncio'])
async def test_a_name_that_cannot_be_read_does_not_stop_the_call(tmp_path):
    business = AgentTools(CreationProjects(LocalProjects(tmp_path)), None, ModelConfigs(tmp_path))
    gateway = ToolGateway(business, RunContext(
        runtime='codex', project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
        directory=tmp_path, config=None, messages=[], selected_skills=[]))
    assert await gateway.target_name('query', {'objectId': str(uuid4())}) is None

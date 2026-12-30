"""Offline delivery defaults: durable commands, frozen jobs and mocked HTTP only."""
import json
import subprocess
from uuid import uuid4

import httpx
import pytest

from opendirector.domain.creation.editors import SubjectData
from opendirector.domain.creation.generation import AudioParameters
from opendirector.domain.input_rules import input_rules
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from test_creation_canvas_service import project, send, ver
from test_creation_generation_service import anyio_backend
from test_creation_parameters import setup, submit, done

pytestmark = pytest.mark.cpu


def test_old_documents_do_not_gain_delivery_fields():
    assert 'defaultSpeechInstructions' not in SubjectData().model_dump()
    assert 'deliveryInstructions' not in AudioParameters().model_dump()
    assert 'deliveryMode' not in AudioParameters().model_dump()
    with pytest.raises(ValueError):
        AudioParameters(deliveryInstructions='a' * 2001)


def test_commands_inherit_override_disable_and_cold_reopen(project):
    store, pid, session = project
    doc, subject = uuid4(), uuid4()
    assert send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=dict(id=doc, projectId=pid, kind='subject',
             data=dict(defaultSpeechInstructions='Warm and unhurried.')))),
        dict(type='canvas.show', payload=dict(item=dict(id=subject, projectId=pid, kind='subject',
             binding=dict(role='editor', objectRef=dict(id=doc, kind='subject'))))),
    ]).status == 'applied'
    ids = [uuid4() for _ in range(3)]
    for spec_id in ids:
        assert send(store, pid, 'generationSpec.create', session=session, spec=dict(
            id=spec_id, projectId=pid, kind='audio', prompt='Hello.',
            parameters=dict(speechSubjectId=subject))).status == 'applied'
    specs = {s.id: s for s in store.snapshot(pid).generationSpecs}
    assert all(s.parameters.deliveryInstructions == 'Warm and unhurried.' for s in specs.values())
    for spec_id, mode, value in [(ids[1], 'override', 'Urgent.'), (ids[2], 'none', 'Must not survive')]:
        spec = specs[spec_id].model_dump(mode='json')
        spec['parameters'].update(deliveryMode=mode, deliveryInstructions=value)
        assert send(store, pid, 'generationSpec.update', session=session,
                    versions=[ver('generation_spec', specs[spec_id])], spec=spec).status == 'applied'
    cold = CreationProjects(LocalProjects(store.local.repository))
    snapshot = cold.snapshot(pid)
    actual = {s.id: s.parameters for s in snapshot.generationSpecs}
    assert actual[ids[0]].deliveryInstructions == 'Warm and unhurried.'
    assert actual[ids[1]].deliveryInstructions == 'Urgent.'
    assert actual[ids[1]].deliveryMode == 'override'
    assert actual[ids[2]].deliveryInstructions == '' and actual[ids[2]].deliveryMode == 'none'
    assert snapshot.editorDocuments[0].data.defaultSpeechInstructions == 'Warm and unhurried.'
    spec = next(s for s in snapshot.generationSpecs if s.id == ids[1])
    changed = spec.model_dump(mode='json')
    changed['parameters']['deliveryMode'] = 'inherit'
    assert send(cold, pid, 'generationSpec.update', session=session,
                versions=[ver('generation_spec', spec)], spec=changed).status == 'applied'
    assert next(s for s in cold.snapshot(pid).generationSpecs if s.id == spec.id).parameters.deliveryInstructions == 'Warm and unhurried.'
    document = cold.snapshot(pid).editorDocuments[0]
    changed_document = document.model_dump(mode='json')
    changed_document['data']['defaultSpeechInstructions'] = ''
    assert send(cold, pid, 'editor.save', session=session,
                versions=[ver('editor_document', document)], document=changed_document).status == 'applied'
    untouched = {s.id: s.parameters for s in cold.snapshot(pid).generationSpecs}
    assert untouched[ids[0]].deliveryInstructions == 'Warm and unhurried.'
    fresh_id = uuid4()
    assert send(cold, pid, 'generationSpec.create', session=session, spec=dict(
        id=fresh_id, projectId=pid, kind='audio', prompt='New line.',
        parameters=dict(speechSubjectId=subject))).status == 'applied'
    reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
    assert next(s for s in reopened.generationSpecs if s.id == fresh_id).parameters.deliveryInstructions == ''


@pytest.mark.anyio
async def test_delivery_reaches_mocked_http_and_frozen_execution(project):
    posted = []
    audio = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
        'anullsrc=r=24000:cl=mono', '-t', '0.2', '-threads', '1', '-f', 'mp3', 'pipe:1'],
        capture_output=True, check=True).stdout

    def handler(request):
        posted.append(json.loads(request.content))
        return httpx.Response(200, content=audio, headers={'content-type': 'audio/mpeg'})

    runner, target, spec_id = setup(project, 'audio', dict(voice='alloy', deliveryMode='override',
        deliveryInstructions='Warm and unhurried.'), handler, model='gpt-4o-mini-tts',
        url='https://api.openai.com/v1', connection_type='api')
    store, pid, _ = project
    try:
        _, receipt = await submit(project, runner, target, spec_id)
        assert receipt.status == 'accepted', receipt
        await done(runner)
        job = store.snapshot(pid).jobs[-1]
        assert job.status == 'succeeded', job.errorDetails
        assert posted == [dict(model='gpt-4o-mini-tts', input='Make an output', voice='alloy',
                               response_format='mp3', instructions='Warm and unhurried.')]
        assert job.execution.deliveryInstructions == 'Warm and unhurried.'
        reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
        assert reopened.jobs[-1].execution == job.execution
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_unsupported_model_rejects_before_provider_call(project):
    calls = []
    runner, target, spec_id = setup(project, 'audio', dict(voice='alloy', deliveryMode='override',
        deliveryInstructions='Warm.'), lambda request: calls.append(request), model='tts-1',
        url='https://api.openai.com/v1', connection_type='api')
    try:
        _, receipt = await submit(project, runner, target, spec_id)
        assert receipt.status == 'rejected', receipt
        assert 'speech_instructions_unsupported' in str(receipt) or '演绎说明' in str(receipt)
        assert not calls
    finally:
        await runner.close()


def test_instruction_support_is_not_inferred_from_compatible_protocol():
    config = dict(kind='audio', protocol='openai', url='http://localhost:8080/v1',
                  modelId='gpt-4o-mini-tts', connectionType='self_hosted')
    assert not input_rules(config).get('speechInstructions')

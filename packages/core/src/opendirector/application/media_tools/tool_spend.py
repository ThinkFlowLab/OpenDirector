from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid5

from opendirector.application.creation import creation_spend
from opendirector.application.media_tools.tool_context import concept_parts, local_concept
from opendirector.application.media_tools.tool_image_edits import PRESETS
from opendirector.application.media_tools.tool_image_segments import SMART_LAYERS
from opendirector.domain.creation.base import digest
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.spend import SpendCall, SpendObservation, SpendQuote, SpendRequest, ToolSpendInput, observed_call, price_line, video_units
from opendirector.domain.projects import ProjectError


def tool_quote(task, records):
    models = task['modelSnapshots']
    parameters = task['parameters']
    tool = task['tool']
    prompt = parameters.get('prompt', '')
    prompt = prompt.strip() if isinstance(prompt, str) else ''
    parts = concept_parts(prompt)
    boxes = task.get('boxes') or []
    counts = {capability: 1 for capability in models if capability != 'text.chat'}
    if 'image.segment' in counts:
        if tool == 'layer-decompose':
            mode = parameters.get('mode', 'smart')
            parts = parts if mode == 'description' else []
            boxes = boxes if mode == 'boxes' else []
        counts['image.segment'] = len(boxes) or len(parts) or len(SMART_LAYERS)
        if boxes:
            parts = []
    lines = []
    if 'text.chat' in models:
        translations = 0
        if 'image.segment' in counts or tool in {'video-matting', 'video-structure-reference'}:
            translations = sum(local_concept(part) is None for part in parts)
        elif tool in {'video-edit', 'video-partial-reshoot', 'video-subtitle-erasure', 'dynamic-poster'}:
            translations = int(bool(prompt) and not prompt.isascii())
        if translations:
            lines.extend([price_line(models['text.chat'], 'text.chat', {})] * translations)
    if tool == 'image-presets' and 'image.edit' in counts:
        preset = PRESETS.get(parameters.get('preset', 'three-view'))
        if preset is not None:
            counts['image.edit'] = len(preset.prompts)
    if tool == 'image-hd' and 'image.edit' in counts:
        counts['image.edit'] = len(task['sourceAssetIds'])
    execution = task.get('videoExecution') or {}
    pieces = execution.get('pieces', ())
    wire_requests = execution.get('requests', ())
    if pieces and 'video.edit' in counts:
        counts['video.edit'] = len(pieces)
    source = records[task['sourceAssetIds'][0]]
    for capability, count in counts.items():
        for index in range(count):
            units = {}
            if tool == 'video-blockout' and capability == 'video.body_capture':
                units['request'] = None
            if capability in {'video.matting', 'video.motion_capture'} and source.get('durationMs') is not None:
                units['input_second'] = Decimal(source['durationMs']) / 1000
            if capability == 'video.edit' and pieces:
                start, end = pieces[index]
                units['input_second'] = Decimal(str(round(end-start, 6)))
                units.update(video_units(wire_requests[index], units['input_second']))
            elif capability == 'video.first_frame' and tool == 'dynamic-poster':
                units.update(video_units(wire_requests[0] if wire_requests else {}, 5))
            passes = execution.get('passesPerPiece', 1) if capability == 'video.edit' else 1
            line = price_line(models[capability], capability, units)
            lines.extend([line] * passes)
    inputs = {key: value for key, value in task.items() if key in {
        'id', 'tool', 'sourceAssetIds', 'maskAssetId', 'annotationAssetId', 'boxes', 'parameters', 'modelConfigIds',
        'modelSnapshots', 'imageExecution', 'videoExecution', 'inputSnapshot', 'draftBinding', 'canvas'}}
    inputs['fingerprints'] = {key: records[key]['fingerprint'] for key in
        [*task['sourceAssetIds'], task.get('maskAssetId'), task.get('annotationAssetId')] if key}
    return SpendQuote(count=1, inputFingerprint=digest(ToolSpendInput(request=inputs)), lines=lines)


def pending_receipt(task, admission):
    return dict(id=task['id'], projectId=task['projectId'], status='awaiting_confirmation', spendRequestId=str(admission.id))


def admit(projects, value, task, records, session, review=None, *, agent_origin=None):
    owner = UUID(task['id'])
    pid = UUID(task['projectId'])
    command = parse_command(dict(type='spend.tool', projectId=pid, commandId=uuid5(owner, 'tool-spend'),
                                 payload=dict(request=value)))
    quote = tool_quote(task, records)
    if not quote.lines and review is None:
        return None
    def apply(before):
        decided = creation_spend.decide(before, command, quote, agent_origin, review)
        if review is not None:
            return decided.model_copy(update={'spendCalls': (*decided.spendCalls, *creation_spend.reserve_calls(owner, pid, quote))})
        if decided is before:
            record = SpendRequest(id=command.commandId, projectId=pid, versions=(), quote=quote, toolTask=task,
                status='accepted', createdAt=datetime.now(timezone.utc),
                agentRunId=agent_origin[0] if agent_origin else None, agentCallId=agent_origin[1] if agent_origin else None)
            return before.model_copy(update={'spendRequests': (*before.spendRequests, record),
                'spendCalls': (*before.spendCalls, *creation_spend.reserve_calls(owner, pid, quote))})
        queued = decided.spendRequests[-1].model_copy(update={'toolTask': task})
        return decided.model_copy(update={'spendRequests': (*decided.spendRequests[:-1], queued)})
    receipt = projects.commit(review or command, apply, session=session)
    if receipt.status == 'rejected':
        raise ProjectError(receipt.issues[0].message, 409, code=receipt.issues[0].code)
    return creation_spend.get_request(projects.snapshot(pid), command.commandId)


def begin_call(projects, project_id, task_id, capability, ordinal, model=None):
    snapshot = projects.snapshot(project_id)
    calls = [call for call in snapshot.spendCalls if str(call.ownerId) == task_id and call.line.operation == capability]
    request = next((r for r in snapshot.spendRequests if r.id == uuid5(UUID(task_id), 'tool-spend')), None)
    if (request is not None and request.status == 'accepted' and
            (request.toolTask or {}).get('tool') == 'video-blockout' and capability == 'video.body_capture' and
            calls and calls[0].line.quantity is None):
        return _begin_dynamic(projects, project_id, task_id, capability, ordinal, calls)
    if not calls and not any(r.id == uuid5(UUID(task_id), 'tool-spend') for r in snapshot.spendRequests):
        return None
    if ordinal >= len(calls) and model is not None:
        line = price_line(model(), capability, {})
        if line.amount == 0:
            owner = UUID(task_id)
            call = SpendCall(id=uuid5(owner, f'extra:{capability}:{ordinal}'), projectId=project_id, ownerId=owner,
                line=line, state='submitted', createdAt=datetime.now(timezone.utc))
            record = parse_command(dict(type='spend.observe', projectId=project_id, commandId=uuid5(call.id, 'submitted'),
                payload=dict(callId=call.id, state='submitted')))
            receipt = projects.commit(record, lambda before: before.model_copy(update={'spendCalls': (*before.spendCalls, call)}),
                source='background')
            if receipt.status != 'rejected':
                return call.id
    if ordinal >= len(calls):
        raise ProjectError('工具需要执行超出已确认报价的模型调用，请重新核对费用。', 409, code='spend_quote_changed')
    call = calls[ordinal]
    if call.state != 'reserved':
        raise ProjectError('该工具的模型调用已经提交，请查看工程费用记录。', 409, code='spend_call_submitted')
    creation_spend.observe(projects, project_id, call.id, 'submitted')
    return call.id


def _begin_dynamic(projects, project_id, task_id, capability, ordinal, calls):
    if ordinal >= len(calls) or calls[ordinal].state != 'reserved':
        raise ProjectError('该工具的模型调用已经提交，请查看工程费用记录。', 409, code='spend_call_submitted')
    call = calls[ordinal]
    observation = SpendObservation(callId=call.id, state='submitted')
    pending = SpendCall(id=uuid5(UUID(task_id), f'dynamic:{capability}:{ordinal + 1}'), projectId=project_id,
        ownerId=UUID(task_id), line=call.line, createdAt=datetime.now(timezone.utc))
    command = parse_command(dict(type='spend.observe', projectId=project_id, commandId=uuid5(call.id, 'submitted'),
        expectedVersions=[dict(objectType='spend_call', id=call.id, revision=call.revision)], payload=observation))
    def apply(before):
        values = tuple(observed_call(c, observation) if c.id == call.id else c for c in before.spendCalls)
        return before.model_copy(update={'spendCalls': (*values, pending)})
    receipt = projects.commit(command, apply, source='background')
    if receipt.status == 'rejected':
        raise ProjectError(receipt.issues[0].message, 409, code=receipt.issues[0].code)
    return call.id


def release_unused(projects, project_id, task_id):
    for call in projects.snapshot(project_id).spendCalls:
        if str(call.ownerId) == task_id and call.state == 'reserved':
            creation_spend.observe(projects, project_id, call.id, 'released')

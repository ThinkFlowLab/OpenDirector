from datetime import datetime, timezone
from uuid import UUID, uuid5

from opendirector.application import creation_groups, creation_spend
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.spend import SpendRequest
from opendirector.domain.creation.validation import ContractError, validate_command


def command_for(snapshot, execution_id, steps, ready):
    members = []
    versions = []
    for step in ready:
        item = next(item for item in snapshot.canvasItems if str(item.id) == step['itemId'])
        ref = item.binding.objectRef if item.binding.role == 'generation' else getattr(item.binding, 'draftSpec', None)
        if ref is None:
            raise ContractError('invalid_input', 'The pipeline item no longer owns a generation specification.', item.id)
        spec = next(spec for spec in snapshot.generationSpecs if spec.id == ref.id)
        members.append(dict(itemId=item.id, specId=spec.id))
        versions.extend(dict(objectType=kind, id=obj.id, revision=obj.revision)
                        for kind, obj in [('canvas_item', item), ('generation_spec', spec)])
    key = 'spend:' + ','.join(f"{step['itemId']}:{step['attempt']}" for step in ready)
    return parse_command(dict(type='spend.pipeline', commandId=uuid5(UUID(str(execution_id)), key),
        projectId=snapshot.project.id, expectedVersions=versions,
        payload=dict(executionId=execution_id, members=members,
            deferred=[step['itemId'] for step in steps if step['status'] == 'pending' and step not in ready],
            fromUpstream=any(step['status'] == 'succeeded' for step in steps))))


def quote(runtime, snapshot, command):
    _, estimate = creation_groups._price_members(runtime, snapshot, command.commandId,
        command.payload.members, command.payload.deferred, (), from_upstream=command.payload.fromUpstream,
        batch_id=command.payload.executionId)
    return creation_spend.quote_view(snapshot, estimate)


def prepare(runtime, command, *, review=None, session=None, agent_origin=None):
    replay = runtime.projects.replay(review or command)
    if replay is not None:
        return replay
    initial = runtime.projects.snapshot(command.projectId)
    members = command.payload.members
    checks = {member.itemId: runtime._submission_checks(
        creation_groups._member(initial, member, command.commandId, batch_id=command.payload.executionId), initial)
        for member in members}
    def accept(before):
        validate_command(command, before)
        if review is None and any(member.specId in creation_spend.pending_workflow_specs(before) for member in members):
            raise ContractError('spend_quote_changed', 'Review the pending request for these workflow members first.')
        draft, estimate = creation_groups._price_members(runtime, before, command.commandId,
            members, command.payload.deferred, (), checks=checks, origin=agent_origin,
            from_upstream=command.payload.fromUpstream, batch_id=command.payload.executionId)
        decision = creation_spend.decide(before, command, estimate, agent_origin, review)
        if review is None and decision is not before:
            pending = decision.spendRequests[-1].model_copy(update=dict(workflowId=command.payload.executionId,
                groupItems=tuple(member.itemId for member in members)))
            return decision.model_copy(update={'spendRequests': (*decision.spendRequests[:-1], pending)})
        requests = decision.spendRequests
        if review is None:
            requests = (*requests, SpendRequest(id=command.commandId, projectId=command.projectId,
                versions=command.expectedVersions, createdAt=datetime.now(timezone.utc), status='accepted',
                workflowId=command.payload.executionId, groupItems=tuple(member.itemId for member in members),
                agentRunId=agent_origin[0] if agent_origin else None, agentCallId=agent_origin[1] if agent_origin else None,
                quote=estimate))
        return draft.model_copy(update={'project': decision.project, 'spendRequests': requests})
    return runtime.projects.commit(review or command, accept, session=session, source='ui' if review else 'background')


def cancel(runtime, command):
    before = runtime.projects.snapshot(command.projectId)
    pending = next((r for r in before.spendRequests if r.id == command.commandId and r.status == 'pending'), None)
    if pending is None:
        return
    decision = parse_command(dict(type='spend.review', projectId=command.projectId,
        commandId=uuid5(command.commandId, 'pipeline-cancel'),
        expectedVersions=[dict(objectType='spend_request', id=pending.id, revision=pending.revision)],
        payload=dict(requestId=pending.id, fingerprint=pending.quote.fingerprint(), decision='cancel')))
    def apply(snapshot):
        current = creation_spend.get_request(snapshot, pending.id)
        if current.status != 'pending':
            return snapshot
        return creation_spend.resolve(snapshot, current, decision.commandId, 'cancelled')
    return runtime.projects.commit(decision, apply, source='background')

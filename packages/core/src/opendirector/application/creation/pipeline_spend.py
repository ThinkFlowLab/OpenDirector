from datetime import datetime, timezone
from uuid import UUID, uuid5

from opendirector.application.creation import creation_groups, creation_spend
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
            raise ContractError('invalid_input', '流水线节点已没有可执行的生成配置。', item.id)
        spec = next(spec for spec in snapshot.generationSpecs if spec.id == ref.id)
        members.append(dict(itemId=item.id, specId=spec.id))
        versions.extend(dict(objectType=kind, id=obj.id, revision=obj.revision)
                        for kind, obj in [('canvas_item', item), ('generation_spec', spec)])
    key = 'spend:' + ','.join(f"{step['itemId']}:{step['attempt']}" for step in ready)
    return parse_command(dict(type='spend.pipeline', commandId=uuid5(UUID(str(execution_id)), key),
        projectId=snapshot.project.id, expectedVersions=versions,
        payload=dict(executionId=execution_id, members=members,
            deferred=[step['itemId'] for step in steps if step['kind'] != 'assembly' and step['status'] == 'pending' and step not in ready],
            fromUpstream=any(step['status'] == 'succeeded' for step in steps))))


def quote(runtime, snapshot, command, *, active_harness=None, harness_model_id=None):
    _, estimate = creation_groups._price_members(runtime, snapshot, command.commandId,
        command.payload.members, command.payload.deferred, (), from_upstream=command.payload.fromUpstream,
        batch_id=command.payload.executionId, active_harness=active_harness, harness_model_id=harness_model_id)
    return creation_spend.quote_view(snapshot, estimate)


def check_members(runtime, command, record):
    initial = runtime.projects.snapshot(command.projectId)
    sources = {step['itemId']: step.get('source', {}) for step in record['steps']}
    checks = {}
    for member in command.payload.members:
        source = sources[str(member.itemId)]
        submit = creation_groups._member(initial, member, command.commandId, batch_id=command.payload.executionId)
        checks[member.itemId] = runtime._submission_checks(submit, initial, pipeline_source=source,
            active_harness=source.get('activeHarness', record.get('activeHarness', 'default')))
    return checks


def prepare(runtime, command, checks, *, review=None, session=None, agent_origin=None):
    members = command.payload.members

    def accept(before):
        validate_command(command, before)
        if review is None and not creation_spend.pending_specs(before).isdisjoint(m.specId for m in members):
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
    return creation_spend.cancel_pending(runtime.projects, command.projectId, command.commandId,
                                         uuid5(command.commandId, 'pipeline-cancel'))

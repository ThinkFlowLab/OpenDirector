"""Pure task rules shared by storage, resource guards and future host controls.

Capabilities come from a trusted executor registry, never a control payload.
Recovery bases are hints: the executor must recheck files/remote evidence before
continuing. These rules perform no execution and do not register public routes.
"""
from datetime import datetime

from opendirector_contracts import ContractError


TERMINAL = frozenset({'succeeded', 'failed', 'cancelled'})
TRANSITIONS = {
    'queued': frozenset({'running', 'cancelled'}),
    'running': frozenset({'succeeded', 'failed', 'cancelled', 'interrupted'}),
    'interrupted': frozenset({'running', 'succeeded', 'failed', 'cancelled'}),
    'succeeded': frozenset(),
    'failed': frozenset(),
    'cancelled': frozenset(),
}


def unsettled_remote(job):
    return (job['submission']['state'] in {'submitting', 'unknown'}
            or job['remoteCancellation'] in {'requested', 'unknown'})


def registering(job):
    return (job['status']=='running' and (job['phase']=='awaiting_registration' or
            job['phase']=='outputs_ready' and 'motionGeneration' in (job.get('checkpoint') or {}))
            and (job['checkpoint'] or {}).get('recovery',{}).get('mode')=='register_outputs')


def job_bucket(job):
    # A live request in submitting is ordinary work. After interruption it remains
    # unresolved remote evidence; do not change unsettled_remote's safety meaning.
    uncertain=(job['submission']['state']=='unknown'
               or job['submission']['state']=='submitting' and job['status']!='running'
               or job['remoteCancellation'] in {'requested','unknown'})
    if (uncertain or job['status']=='interrupted'
            or job.get('dispatch',{}).get('state')=='held' and job['status'] not in TERMINAL
            or any(c['state'] in {'pending','running'} for c in job.get('controlRequests',[]))):return 'attention'
    return 'finished' if job['status'] in TERMINAL else 'active'


def holds_resources(job):
    return (job['status'] not in TERMINAL or unsettled_remote(job)
            or any(c['state'] in {'pending','running'} for c in job.get('controlRequests',[])))


def adoption_reasons(snapshot, node, *, configuration_versions, input_fingerprint):
    """Compare semantic adoption baselines; moving/renaming a node is irrelevant."""
    if node is None:
        return ['TARGET_DELETED']
    if node['id'] != snapshot['targetNode']['nodeId'] or node['kind'] != snapshot['targetNode']['kind']:
        return ['TARGET_MISMATCH']
    guard = snapshot['adoptionGuard']
    reasons = []
    if node['locked']:
        reasons.append('TARGET_LOCKED')
    if node['selectionRevision'] != guard['selectionRevision']:
        reasons.append('SELECTION_CHANGED')
    if node['runEpoch'] != guard['runEpoch']:
        reasons.append('RUN_SUPERSEDED')
    def versions(items):
        return sorted((item['objectType'], item['id'], item['revision']) for item in items)
    if versions(configuration_versions) != versions(guard['configurationVersions']):
        reasons.append('CONFIGURATION_CHANGED')
    if input_fingerprint != snapshot['inputFingerprint']:
        reasons.append('INPUTS_CHANGED')
    return reasons


def recovery_reason(job):
    """Validate persisted recovery prerequisites, without claiming execution safety."""
    checkpoint = job['checkpoint']
    basis = checkpoint.get('recovery') if checkpoint else None
    # Registering existing bytes never submits or resumes generation, including
    # after a cancellation or while original remote facts need reconciliation.
    if basis and basis['mode']=='register_outputs':return None
    if job['cancelRequested']:
        return 'CANCELLATION_PENDING'
    if unsettled_remote(job):
        return 'JOB_RECONCILIATION_REQUIRED'
    if not basis:
        return 'JOB_RECOVERY_BASIS_MISSING'
    mode = basis['mode']
    if mode == 'restart_local':
        if job['submission']['state'] != 'not_submitted' or job['outputs']:
            return 'JOB_RESTART_UNSAFE'
    elif mode == 'poll_remote':
        if job['submission']['state'] != 'accepted' or not job['submission']['remoteTaskId']:
            return 'JOB_REMOTE_ID_MISSING'
    elif mode == 'download_outputs':
        if job['submission']['state'] != 'accepted':return 'JOB_DOWNLOAD_BASIS_MISSING'
    elif mode == 'continue_motion':
        from ..motion.generation_contract import local_recovery_ready
        if job['kind']!='generation' or not local_recovery_ready(job):return 'MOTION_GENERATION_RESPONSE_MISSING'
    elif mode != 'register_outputs':
        return 'JOB_RECOVERY_UNSUPPORTED'
    return None


def actions(job, capabilities=None):
    """Derive control eligibility; authorization/version/evidence are rechecked on use."""
    if job.get('archiveOrigin'):
        return {name:{'available':False,'reason':'JOB_ARCHIVED'} for name in ['cancel','reconcile','resume']}
    if registering(job):
        return {name:{'available':False,'reason':'JOB_REGISTRATION_IN_PROGRESS'} for name in ['cancel','reconcile','resume']}
    terminal = job['status'] in TERMINAL
    if terminal:
        cancel = 'JOB_FINISHED'
    elif job['cancelRequested']:
        cancel = 'CANCELLATION_PENDING'
    elif job['status'] == 'queued' or (job['status']=='interrupted' and
            job['submission']['state']=='not_submitted' and
            (job.get('checkpoint') or {}).get('recovery',{}).get('mode')!='register_outputs'):
        cancel = None  # No remote submission exists; local cancellation needs no adapter call.
    elif unsettled_remote(job):
        cancel = 'JOB_RECONCILIATION_REQUIRED'
    elif capabilities is None:
        cancel = 'EXECUTOR_UNAVAILABLE'
    else:
        cancel = None if capabilities['cancel'] else 'JOB_CANCEL_UNSUPPORTED'

    needs_reconcile = (unsettled_remote(job) and not (job['status']=='running' and
        job['submission']['state']=='submitting' and job['remoteCancellation']=='not_requested')) or (
        job['status'] == 'interrupted' and job['submission']['state'] == 'accepted')
    if not needs_reconcile:
        reconcile = 'JOB_RECONCILIATION_NOT_NEEDED'
    elif capabilities is None:
        reconcile = 'EXECUTOR_UNAVAILABLE'
    else:
        reconcile = None if capabilities['reconcile'] else 'JOB_RECONCILIATION_UNSUPPORTED'

    if terminal:
        resume = 'JOB_FINISHED'
    elif job['status'] == 'queued' and job.get('dispatch',{}).get('state') == 'held':
        resume = ('CANCELLATION_PENDING' if job['cancelRequested'] else
                  'EXECUTOR_UNAVAILABLE' if capabilities is None else None)
    elif job['status'] != 'interrupted':
        resume = 'JOB_NOT_INTERRUPTED'
    else:
        resume = recovery_reason(job)
        if resume is None:
            if capabilities is None:
                resume = 'EXECUTOR_UNAVAILABLE'
            elif job['checkpoint']['recovery']['mode'] not in capabilities['resumeModes']:
                resume = 'JOB_RECOVERY_UNSUPPORTED'
    if any(c['state'] in {'pending','running'} for c in job.get('controlRequests',[])):
        cancel=reconcile=resume='JOB_CONTROL_PENDING'
    return {name: {'available': reason is None, 'reason': reason}
            for name, reason in [('cancel', cancel), ('reconcile', reconcile), ('resume', resume)]}


def validate_control(command, job, capabilities=None, *, catalog):
    """Precondition check for future command handlers, after operation replay lookup."""
    base = 'urn:opendirector:contracts:v1:jobs#/$defs/'
    catalog.validate(base + 'ControlCommand', command)
    if capabilities is not None:
        catalog.validate(base + 'ExecutorCapabilities', capabilities)
    version = command['expectedVersions'][0]
    if command['projectId'] != job['projectId']:
        raise ContractError('CROSS_PROJECT_OBJECT', job['id'])
    if command['payload']['jobId'] != job['id'] or version['id'] != job['id']:
        raise ContractError('JOB_CONTROL_TARGET_MISMATCH', job['id'])
    if version['revision'] != job['revision']:
        raise ContractError('REVISION_CONFLICT', job['id'])
    availability = actions(job, capabilities)[command['command'].split('.')[1]]
    if not availability['available']:
        raise ContractError(availability['reason'], job['id'])


def validate_record(job):
    """Cross-field constraints not expressible as portable JSON Schema."""
    def timestamp(value):
        return datetime.fromisoformat(value.replace('Z', '+00:00'))

    times = [job[key] for key in ['createdAt', 'acceptedAt', 'startedAt', 'finishedAt', 'updatedAt'] if job[key]]
    if any(timestamp(a) > timestamp(b) for a, b in zip(times, times[1:])):
        raise ContractError('JOB_TIMESTAMP_ORDER', job['id'])
    if job['status'] == 'cancelled' and not job['cancelRequested']:
        raise ContractError('JOB_CANCEL_NOT_REQUESTED', job['id'])
    if job['remoteCancellation'] in {'requested', 'confirmed'} and not job['cancelRequested']:
        raise ContractError('JOB_CANCEL_NOT_REQUESTED', job['id'])
    ids=[c['operationId'] for c in job.get('controlRequests',[])]
    if len(ids)!=len(set(ids)):raise ContractError('JOB_CONTROL_ID_REUSED',job['id'])
    if sum(c['state'] in {'pending','running'} for c in job.get('controlRequests',[]))>1:
        raise ContractError('JOB_CONTROL_PENDING',job['id'])


def validate_update(before, after):
    """Protect execution identity and append-only output facts in every transaction."""
    from ..motion.generation_contract import validate_checkpoint_update
    validate_checkpoint_update(before,after)
    def require(condition, code):
        if not condition:
            raise ContractError(code, before['id'])

    for field in ['executorKey', 'acceptedAt', 'retryOfJobId','networkImport','outputNodeId','plan']:
        require(before.get(field) == after.get(field), 'JOB_IDENTITY_IMMUTABLE')
    if before['kind']=='task_plan':
        step_transitions={'pending':{'pending','submitted','completed','failed','blocked','attention'},
                          'attention':{'attention','submitted','completed','failed'},
                          'submitted':{'submitted','completed','failed'},
                          'completed':{'completed'},'failed':{'failed'},'blocked':{'blocked'}}
        for old in (before.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[]):
            rows=(after.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[])
            new=next((s for s in rows if s['stepId']==old['stepId']),None)
            require(new is not None and new['operationId']==old['operationId'],'TASK_PLAN_STEP_IMMUTABLE')
            require(new['status'] in step_transitions[old['status']],'TASK_PLAN_STEP_REGRESSION')
            if old['status'] in {'completed','failed','blocked'}:require(new==old,'TASK_PLAN_STEP_IMMUTABLE')
            for key in ['request','receipt']:
                if key in old:require(new.get(key)==old[key],'TASK_PLAN_STEP_IMMUTABLE')
            if old['jobIds']:require(new['jobIds']==old['jobIds'],'TASK_PLAN_STEP_IMMUTABLE')
    if 'delivery' in before:
        require(after.get('delivery',{}).get('target')==before['delivery']['target'],'JOB_DELIVERY_IMMUTABLE')
        if before['delivery']['file'] is not None:require(after['delivery']==before['delivery'],'JOB_DELIVERY_IMMUTABLE')
    else:require('delivery' not in after,'JOB_DELIVERY_IMMUTABLE')
    controls={c['operationId']:c for c in after.get('controlRequests',[])}
    transitions={'pending':{'pending','running','failed'},'running':{'running','completed','unknown','failed'},
                 'completed':{'completed'},'unknown':{'unknown'},'failed':{'failed'}}
    for old in before.get('controlRequests',[]):
        new=controls.get(old['operationId'])
        require(new is not None and all(new[k]==old[k] for k in ['operationId','action','createdAt']), 'JOB_CONTROL_IMMUTABLE')
        require(new['state'] in transitions[old['state']], 'JOB_CONTROL_REGRESSION')
        if old['state'] in {'completed','unknown','failed'}:require(new==old,'JOB_CONTROL_IMMUTABLE')
    require(after['status'] == before['status'] or after['status'] in TRANSITIONS[before['status']],
            'JOB_INVALID_TRANSITION')
    if before['status'] == 'queued' and after['status'] == 'running':
        require(not before['cancelRequested'], 'CANCELLATION_PENDING')
        require(before.get('dispatch',{}).get('state') != 'held', 'JOB_DISPATCH_HELD')
    claiming = before['status'] in {'queued','interrupted'} and after['status'] == 'running'
    if before.get('executionId') != after.get('executionId'):
        require(claiming and after.get('executionId') is not None, 'JOB_EXECUTION_IMMUTABLE')
    require(not before['cancelRequested'] or after['cancelRequested'], 'JOB_CANCEL_REGRESSION')
    for field in ['startedAt', 'finishedAt']:
        if before[field] is not None:
            require(before[field] == after[field], 'JOB_TIMESTAMP_IMMUTABLE')
    require(datetime.fromisoformat(after['updatedAt'].replace('Z', '+00:00')) >=
            datetime.fromisoformat(before['updatedAt'].replace('Z', '+00:00')), 'JOB_TIMESTAMP_ORDER')
    if before['status'] in TERMINAL:
        for field in ['phase', 'progress', 'error', 'checkpoint']:
            require(before[field] == after[field], 'JOB_TERMINAL_FACT_IMMUTABLE')
    old_outputs = {output['outputIndex']: output for output in before['outputs']}
    new_outputs = {output['outputIndex']: output for output in after['outputs']}
    require(all(new_outputs.get(index) == output for index, output in old_outputs.items()),
            'JOB_OUTPUT_IMMUTABLE')
    submission = before['submission']
    if submission['remoteTaskId'] is not None:
        require(submission['remoteTaskId'] == after['submission']['remoteTaskId'], 'JOB_REMOTE_ID_IMMUTABLE')
    submission_transitions = {
        'not_submitted': {'not_submitted', 'submitting'},
        'submitting': {'submitting', 'accepted', 'unknown'},
        'accepted': {'accepted', 'unknown'},
        'unknown': {'unknown', 'accepted'},
    }
    # Only a definitive upstream rejection may settle a no-ID submission as never
    # accepted. A timeout/connection error is not that evidence, and cannot retry.
    rejected = (submission['state'] in {'submitting', 'unknown'}
                and submission['remoteTaskId'] is None
                and after['submission'] == {'state':'not_submitted','remoteTaskId':None}
                and after['status'] == 'failed'
                and after['error'] is not None
                and after['error']['code'] == 'REMOTE_SUBMISSION_REJECTED')
    require(after['submission']['state'] in submission_transitions[submission['state']] or rejected,
            'JOB_SUBMISSION_REGRESSION')
    if before['remoteCancellation'] == 'confirmed':
        require(after['remoteCancellation'] == 'confirmed', 'JOB_CANCEL_REGRESSION')

    old_attempt = before['checkpoint']['attempt'] if before['checkpoint'] else 1
    new_attempt = after['checkpoint']['attempt'] if after['checkpoint'] else 1
    if before['status'] == 'interrupted' and after['status'] == 'running':
        require(recovery_reason(before) is None, 'JOB_RESUME_UNSAFE')
        require(new_attempt == old_attempt + 1, 'JOB_INVALID_ATTEMPT')
    else:
        require(new_attempt == old_attempt, 'JOB_INVALID_ATTEMPT')
    if before['checkpoint'] is not None:
        require(after['checkpoint'] is not None, 'JOB_CHECKPOINT_REGRESSION')
        checked={c['outputIndex']:c for c in (after['checkpoint'] or {}).get('outputChecks',[])}
        require(all(checked.get(c['outputIndex'])==c for c in before['checkpoint'].get('outputChecks',[])),
                'JOB_OUTPUT_CHECK_IMMUTABLE')

from collections import defaultdict
from dataclasses import dataclass
import json
import os
from uuid import UUID, uuid5

from opendirector.agent.conversations import _fold_blocks
from opendirector.domain.creation.base import agent_call_command_id, agent_command_id
from opendirector.domain.creation.commands import COMMAND_MODELS, CommandReceipt, command_fingerprint, parse_command
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import child, read_json


@dataclass(frozen=True)
class Link:
    source: str
    call: str | None
    fingerprint: str | None = None
    kind: str | None = None
    status: str | None = None
    jobs: tuple[UUID, ...] | None = None
    arguments: str | None = None

    def matches(self, record):
        receipt = record.receipt
        if ((self.fingerprint and self.fingerprint != receipt.inputFingerprint)
                or (self.kind and self.kind != record.command.type)
                or (self.jobs is not None and self.jobs != receipt.jobIds)
                or (self.status and self.status != receipt.status)):
            return False
        if not self.arguments or self.arguments == receipt.inputFingerprint:
            return True
        if self.kind in {'generation.submit', 'pipeline.start', 'pipeline.retry'}:
            payload = record.command.payload.model_copy(update={'harnessModelId': None})
            return command_fingerprint(record.command.model_copy(update={'payload': payload})) == self.arguments
        return False


def _identity(turn, call, command):
    return (isinstance(call, str) and 0 < len(call) <= 512
            and command in {agent_call_command_id(turn, call), agent_command_id(turn, call)})


def _plan_link(entry, turn, project_id):
    command = UUID(entry['commandId'])
    call = entry['callId']
    if not _identity(turn, call, command):
        return None
    fingerprint = entry.get('inputFingerprint')
    if 'command' in entry:
        pending = parse_command(entry['command'])
        if (pending.commandId != command or pending.projectId != project_id
                or pending.type != entry['type'] or command_fingerprint(pending) != fingerprint):
            return None
        return command, Link('plan', call, fingerprint, pending.type)
    receipt = CommandReceipt.model_validate(entry['receipt'])
    if (receipt.projectId != project_id or receipt.commandId != command
            or (fingerprint and fingerprint != receipt.inputFingerprint)):
        return None
    return command, Link('plan', call, receipt.inputFingerprint, entry['type'], receipt.status, receipt.jobIds)


_MAX_ENTRIES = 4096
_MAX_HISTORY = 256 * 1024 * 1024
_MAX_SOURCE = 16 * 1024 * 1024


def _check_history(path):
    remaining = _MAX_HISTORY
    with os.scandir(child(path, 'commits')) as entries:
        for count, entry in enumerate(entries, 1):
            remaining -= entry.stat(follow_symlinks=False).st_size
            if count > _MAX_ENTRIES or remaining < 0:
                raise ProjectError('工程历史超过执行证据查询上限。', 503, code='storage_unavailable')


def _version(file):
    try:
        stat = file.stat()
    except FileNotFoundError:
        return None
    if stat.st_size > _MAX_SOURCE:
        raise ValueError('Evidence source too large')
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _tools(path, turn):
    root = child(child(path, 'agent-runs'), 'conversations')
    state = child(root, 'state.json')
    publication = child(root, 'publication.json')
    migration = child(root, 'migration.json')
    if publication.exists() or migration.exists() or not state.exists():
        return None
    summary = child(root, 'summaries.json')

    versions = (_version(state), _version(summary))
    metadata = read_json(summary)
    current = read_json(state)
    if metadata['version'] != 3 or current['version'] != 3:
        return None
    reply_id = str(uuid5(turn, 'assistant'))
    cid = metadata['turnId'].get(str(turn))
    if not cid or cid not in metadata['items'] or cid != metadata['turnId'].get(reply_id) or cid in current['deletingIds']:
        return None
    stream = child(child(root, 'streams'), f'{UUID(cid)}.jsonl')
    before = _version(stream)
    with stream.open('rb') as src:
        def blocks():
            remaining = _MAX_SOURCE
            while line := src.readline(remaining + 1):
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError('Conversation grew during read')
                if not line.endswith(b'\n'):
                    raise ValueError('Incomplete conversation append')
                if line.strip():
                    yield json.loads(line)
        messages, _ = _fold_blocks(blocks())
    if (publication.exists() or migration.exists() or before != _version(stream)
            or versions != (_version(state), _version(summary))):
        return None
    replies = [m for m in messages if m.get('id') == reply_id and m.get('role') == 'assistant']
    return replies[0].get('tools', []) if len(replies) == 1 else None


def _references(decisions, path, turn, project_id, links, gaps):
    try:
        plan = decisions._file(path)
        before = _version(plan)
        tasks = decisions._read_raw(path)['tasks']
        if before != _version(plan):
            raise ValueError('Plan changed during read')
        for task in tasks.values():
            for key in ('acceptedReceipts', 'pendingWrites'):
                for entry in task.get(key, []):
                    if entry.get('turnId') != str(turn) or entry.get('receipt', {}).get('stepId'):
                        continue
                    if entry.get('type') not in COMMAND_MODELS or entry.get('retryable'):
                        gaps.add('unverified')
                        continue
                    if key == 'pendingWrites' and entry.get('dispatchState') == 'reserved':
                        gaps.add('unverified')
                        continue
                    pair = _plan_link(entry, turn, project_id)
                    if pair is None:
                        gaps.add('conflict')
                    else:
                        links[pair[0]].add(pair[1])
    except (ProjectError, OSError, ValueError, RecursionError, TypeError, KeyError, AttributeError):
        gaps.add('plan')
    try:
        tools = _tools(path, turn)
        if tools is None:
            gaps.add('conversation')
        for tool in tools or ():
            args = tool.get('arguments') or {}
            if not isinstance(args, dict) or args.get('type') not in COMMAND_MODELS:
                continue
            call = tool['id']
            if not isinstance(call, str) or not call:
                gaps.add('conversation')
                continue
            if tool.get('status') != 'complete' or tool.get('resultTruncated'):
                gaps.add('unverified')
                continue
            try:
                value = tool.get('result')
                if isinstance(value, str):
                    value = json.loads(value)
                receipt = CommandReceipt.model_validate(value)
            except (ValueError, TypeError):
                gaps.add('unverified')
                continue
            if (receipt.projectId != project_id or not _identity(turn, call, receipt.commandId)
                    or args.get('projectId', str(project_id)) != str(project_id)
                    or args.get('commandId', str(receipt.commandId)) != str(receipt.commandId)):
                gaps.add('conflict')
                continue
            try:
                submitted = parse_command({**args, 'projectId': project_id, 'commandId': receipt.commandId})
            except ValueError:
                gaps.add('unverified')
                continue
            links[receipt.commandId].add(Link(
                'tool', call, receipt.inputFingerprint, args['type'], receipt.status, receipt.jobIds,
                command_fingerprint(submitted)))
    except (ProjectError, OSError, ValueError, RecursionError, TypeError, KeyError, AttributeError):
        gaps.add('conversation')


_FAILURE_CODES = {
    'media_consent_required', 'media_input_unavailable', 'voice_not_found', 'harness_authentication',
    'harness_timeout', 'harness_connection_lost', 'harness_text_invalid', 'harness_image_invalid',
    'harness_image_missing', 'harness_model_unavailable', 'harness_settings_changed', 'harness_catalog_timeout',
}
_FAILURE_REASONS = {
    '供应商判定提示词或参考图片违反内容政策，已拒绝生成。': 'policy',
    '供应商判定参考图片可能包含真人，已拒绝生成。': 'privacy',
    '供应商判定输入内容涉及敏感信息，已拒绝生成。': 'sensitiveInput',
    '供应商判定生成内容涉及敏感信息，已拒绝交付。': 'sensitiveOutput',
    '所选音色不存在或不可用。': 'voiceNotFound',
    '生成结果地址解析为非公网地址，下载已停止。': 'downloadAddress',
    '生成结果地址无效或指向非公网地址，下载已停止。': 'downloadAddress',
    '供应商未找到该任务。': 'notFoundTask',
    '生成接口或模型不存在。': 'notFoundEndpoint',
    '供应商任务已取消。': 'cancelled',
    '供应商任务已过期。': 'expired',
}


def _job(job, results, selected):
    error = job.errorDetails
    if getattr(job, 'submission_unconfirmed', False) or (error and error.category == 'submission_unknown'):
        evidence = 'unknown'
    elif error and error.stage == 'submit' and error.providerCode == 'submission_not_sent':
        evidence = 'unsent'
    elif job.status in ('failed', 'interrupted') and job.recovery in ('local', 'download', 'remote', 'review'):
        evidence = job.recovery
    else:
        evidence = None
    return dict(jobId=job.id, originTurnId=job.agentRunId, status=job.status, phase=job.phase,
                evidence=evidence, cancelRequested=job.cancelRequested,
                remoteCancellation=job.remoteCancellation, adopted=job.adopted,
                asset=dict(assetId=job.asset.assetId, kind=job.asset.kind, revision=job.asset.revision)
                if job.asset else None,
                failure=dict(category=error.category, stage=error.stage, providerStatus=error.providerStatus,
                             httpStatus=error.httpStatus, reason=_FAILURE_REASONS.get(error.message),
                             providerCode=error.providerCode if error.providerCode in _FAILURE_CODES else None)
                if error else None,
                results=[dict(resultId=r.id, assetId=r.asset.assetId, revision=r.asset.revision, kind=r.asset.kind,
                              selected=selected.get(r.specId) == r.id) for r in results])


def _project(projects, decisions, path, manifest, turn):
    head, _ = projects._current_record(None, manifest.id, path, manifest)
    snapshot = head.snapshot
    if head.command.commandId != manifest.head or (snapshot.project.id, snapshot.project.name) != (manifest.id, manifest.name):
        raise ProjectError('工程提交身份不一致。', 409, code='storage_unavailable')
    jobs = {j.id: j for j in snapshot.jobs}
    selected = {s.id: s.currentResultId for s in snapshot.generationSpecs}
    results = defaultdict(list)
    for result in snapshot.results:
        results[result.jobId].append(result)
    try:
        _check_history(path)
        facts = projects._history_facts(path, manifest)
        return _operations(projects, decisions, path, manifest, turn, snapshot, jobs, selected, results, facts)
    except (ProjectError, OSError, ValueError, RecursionError):
        return dict(turnId=turn, head=manifest.head, coverage='partial', gaps=['history'], operations=[],
                    standaloneJobs=[_job(j, results[j.id], selected) for j in jobs.values() if j.agentRunId == turn])


def _operations(projects, decisions, path, manifest, turn, snapshot, jobs, selected, results, facts):
    committed = {f.command_id for f in facts}
    links = defaultdict(set)
    gaps = set()
    _references(decisions, path, turn, manifest.id, links, gaps)
    origins = defaultdict(list)
    for job in jobs.values():
        if job.agentRunId != turn:
            continue
        call = job.agentCallId
        legacy = agent_command_id(turn, call)
        current = agent_call_command_id(turn, call)
        command = legacy if (job.id == uuid5(legacy, 'job') or
                             (legacy in committed and current not in committed)) else current
        links[command].add(Link('job', call))
        origins[command].append(job.id)

    written = {a.id for a in snapshot.assets if a.provenance.source == 'agent_written'
               and a.provenance.agentRunId == turn}
    assets = defaultdict(list)
    if written:
        for fact in facts:
            if fact.event_source != 'agent' or fact.command_type not in ('asset.writeText', 'artifact.publish'):
                continue
            event = projects._record(path, fact.command_id).event
            for change in event.changed:
                if change.change == 'created' and change.version.objectType == 'asset' and change.version.id in written:
                    links[fact.command_id].add(Link('asset', None))
                    assets[fact.command_id].append(change.version.id)
                    written.remove(change.version.id)
            if not written:
                break
    if written:
        gaps.add('unverified')

    operations = []
    for command, refs in links.items():
        record = projects._record(path, command) if command in committed else None
        receipt = record.receipt if record else None
        ids = list(origins[command])
        conflict = False
        if receipt:
            conflict = not set(ids).issubset(receipt.jobIds) or any(not ref.matches(record) for ref in refs)
            if not conflict:
                ids = list(receipt.jobIds)
        if conflict:
            gaps.add('conflict')
        if not receipt or any(i not in jobs or (jobs[i].status == 'succeeded' and not results[i]) for i in ids):
            gaps.add('unverified')
        operations.append(dict(
            commandId=command,
            callIds=sorted({r.call for r in refs if r.call == f'cli:{command}'}),
            sources=sorted({r.source for r in refs}), assetIds=assets[command],
            commandType=record.command.type if record and not conflict else None,
            receiptStatus='conflict' if conflict else receipt.status if receipt else 'missing',
            missingJobIds=[i for i in ids if i not in jobs],
            jobs=[_job(jobs[i], results[i], selected) for i in ids if i in jobs]))
    return dict(turnId=turn, head=manifest.head, coverage='partial', gaps=sorted(gaps), operations=operations, standaloneJobs=[])


def turn_evidence(projects, decisions, project_id: UUID, turn_id: UUID):
    try:
        return _observe(projects, decisions, project_id, turn_id)
    except (OSError, ValueError, RecursionError):
        raise ProjectError('无法读取工程执行记录。', 503, code='storage_unavailable') from None


def _observe(projects, decisions, project_id, turn_id):
    journal = projects._journal(project_id)
    if not journal.exists():
        path, manifest = projects._find(None, project_id)
        file = child(child(path, 'commits'), f'{manifest.head}.json')
        before = file.stat()
        result = _project(projects, decisions, path, manifest, turn_id)
        after = file.stat()
        if (before.st_ino, before.st_size, before.st_ctime_ns, before.st_mtime_ns) != (
                after.st_ino, after.st_size, after.st_ctime_ns, after.st_mtime_ns):
            raise ProjectError('工程提交已改变。', 409, code='storage_unavailable')
        if (path, manifest) == projects._find(None, project_id) and not journal.exists():
            return result
    raise ProjectError('工程正在更新，暂时无法核对执行记录。', 409, code='storage_unavailable')

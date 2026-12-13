"""Registered command execution with durable replay and atomic business rejection."""
from __future__ import annotations

from copy import deepcopy
from contextlib import nullcontext
from dataclasses import dataclass
from hashlib import sha256
import logging
from threading import Lock
from typing import Callable
from uuid import UUID, uuid5

import rfc8785
from opendirector_contracts import ContractError
from ..modules.projects.service import utc_now

COMMANDS = 'urn:opendirector:contracts:v1:commands#/$defs/'
# Stable routing for the one command that runs before a project exists. This is not an authorization token.
CREATE_NAMESPACE = UUID('b663f89c-56ea-4f72-9db6-c63cc033996d')


def creation_project_id(operation_id: str) -> str:
    return str(uuid5(CREATE_NAMESPACE, operation_id))


def request_fingerprint(command: dict) -> str:
    projection = {key: deepcopy(command[key]) for key in ['contractVersion', 'command', 'payload', 'expectedVersions']}
    projection['expectedVersions'].sort(key=lambda version: (version['objectType'], version['id']))
    return 'sha256:' + sha256(rfc8785.dumps({'version': 'request-v1', **projection})).hexdigest()


class Rejection(ContractError):
    def __init__(self, code, message, *, violations=(), recovery='reread_and_resubmit'):
        super().__init__(code, message)
        self.violations, self.recovery = list(violations), recovery

    def payload(self):
        return {'code': self.code, 'message': self.message, 'violations': self.violations, 'recovery': self.recovery}


class ReceiptUnknown(ContractError):
    def __init__(self, command):
        super().__init__('RECEIPT_UNKNOWN', 'Query or retry the original operationId before submitting a new operation')
        self.operation_id, self.project_id = command['operationId'], command['projectId']


@dataclass(frozen=True)
class CommandResult:
    outcome: str = 'applied'
    job_ids: tuple[str, ...] = ()
    location: dict | None = None


@dataclass(frozen=True)
class CommandDefinition:
    name: str
    schema_ref: str
    handler: Callable | None
    required_versions: Callable = lambda _command, _tx: set()
    prepare: Callable | None = None
    after_commit: Callable | None = None
    guard: Callable | None = None
    release_prepared: Callable | None = None
    transaction_guard: Callable | None = None


class CommandDispatcher:
    def __init__(self, projects, definitions, *, queue_timeout=5):
        self.projects, self.catalog = projects, projects.store.registry.catalog
        profiles = list(definitions)
        self.definitions = {d.name: d for d in profiles}
        if len(self.definitions) != len(profiles):
            raise ContractError('INVALID_COMMAND_REGISTRY', 'Duplicate command name')
        for definition in profiles:
            self.catalog.schema(definition.schema_ref)
        self.queue_timeout, self.create_queue = queue_timeout, Lock()
        self.lifecycle = None
        self.admission = None

    def available_commands(self):
        return set(self.definitions) | (self.lifecycle.commands if self.lifecycle else set())

    def submit(self, command, *, origin='system'):
        command = deepcopy(command)
        if isinstance(command, dict) and command.get('contractVersion', 1) != 1:
            raise ContractError('UNSUPPORTED_VERSION', 'Unsupported command contract version')
        self.catalog.validate(COMMANDS + 'ReplayableCommand', command)
        identities = [(v['objectType'], v['id']) for v in command['expectedVersions']]
        if len(identities) != len(set(identities)):
            raise ContractError('INVALID_ARGUMENT', 'Duplicate expectedVersions identity', '/expectedVersions')
        if origin not in {'ui', 'agent', 'cli', 'system', 'http'}:
            raise ContractError('INVALID_ARGUMENT', 'Invalid trusted command origin')
        fingerprint = request_fingerprint(command)
        project_id = creation_project_id(command['operationId']) if command['command'] == 'project.create' else command['projectId']
        if self.lifecycle:self.lifecycle.emptying.require_available(project_id)
        if self.lifecycle and command['command'] in self.lifecycle.commands:
            return self.lifecycle.submit(command,fingerprint,origin)
        # Replay precedes current availability, entity existence and version checks.
        project_id = creation_project_id(command['operationId']) if command['command'] == 'project.create' else command['projectId']
        if self.lifecycle:
            previous=self.lifecycle.operation(project_id,command['operationId'])
            if previous:return self._replay(previous,fingerprint)
        try:
            previous = self.projects.store.operation(project_id, command['operationId'])
        except ContractError as error:
            if error.code == 'STORAGE_UNAVAILABLE':
                # A hot rollback journal may need a writer to recover before a read-only lookup.
                try:
                    previous = self.projects.open(project_id).operation(command['operationId'])
                except (ContractError, OSError) as recovery_error:
                    raise ReceiptUnknown(command) from recovery_error
            elif error.code in {'PROJECT_NOT_FOUND', 'PROJECT_MIGRATION_REQUIRED'}:
                previous = None
            else:
                raise
        if previous:
            receipt=self._replay(previous, fingerprint)
            self._after_commit(self.definitions.get(command['command']),command,receipt)
            return receipt
        self.projects.require_active(project_id)
        definition = self.definitions.get(command['command'])
        if definition is None:
            raise ContractError('CAPABILITY_UNAVAILABLE', command['command'])
        self.catalog.validate(definition.schema_ref, command)
        try:
            if command['command'] == 'project.create':
                return self._create(command, fingerprint, origin)
            session = self.projects.open(command['projectId'])
            with definition.guard(command) if definition.guard else nullcontext():
                prepared=None;reservation=None
                try:
                    if self.admission is not None:
                        try:reservation=self.admission.reserve(command,fingerprint)
                        except ContractError as error:prepared=error
                    if definition.prepare is not None and not isinstance(prepared,ContractError):
                        try:prepared=definition.prepare(command,fingerprint)
                        except ContractError as error:
                            if error.code in {'COMMAND_PENDING','PROJECT_BUSY','STORAGE_UNAVAILABLE','OPERATION_ID_REUSED'}:raise
                            prepared=error
                    with definition.transaction_guard(command) if definition.transaction_guard else nullcontext():
                        with session.transaction(timeout=self.queue_timeout) as transaction:
                            receipt=self._execute(transaction, command, fingerprint, origin, definition,prepared)
                finally:
                    if self.admission is not None:self.admission.release(reservation)
                    if definition.release_prepared is not None and prepared is not None and not isinstance(prepared,ContractError):
                        try:definition.release_prepared(prepared)
                        except (OSError,ContractError):
                            logging.getLogger(__name__).warning('Preparation cleanup pending for operation %s',command['operationId'])
            self._after_commit(definition,command,receipt)
            return receipt
        except ContractError as error:
            if error.code in {'COMMAND_PENDING', 'PROJECT_BUSY', 'STORAGE_UNAVAILABLE'}:
                raise ReceiptUnknown(command) from error
            if error.code == 'PROJECT_NOT_FOUND':
                raise ContractError('PROJECT_UNAVAILABLE', 'Project is unavailable') from error
            raise
        except OSError as error:
            raise ReceiptUnknown(command) from error

    def _replay(self, record, fingerprint):
        if record['requestFingerprint'] != fingerprint:
            raise ContractError('OPERATION_ID_REUSED', 'The operationId was already used for another request')
        return deepcopy(record['receipt'])

    def apply_in_transaction(self,transaction,command,fingerprint,origin,definition):
        return self._execute(transaction,command,fingerprint,origin,definition)

    def _after_commit(self,definition,command,receipt):
        if definition is not None and definition.after_commit is not None:
            try:definition.after_commit(command,receipt)
            except (OSError,ContractError):
                # The receipt is already committed. Keep the manifest for explicit recovery.
                logging.getLogger(__name__).warning('Post-commit cleanup pending for operation %s',command['operationId'])

    def _check_versions(self, transaction, command, definition):
        supplied = {(v['objectType'], v['id']): v for v in command['expectedVersions']}
        missing = definition.required_versions(command, transaction) - supplied.keys()
        if missing:
            raise Rejection('VERSION_REQUIRED', 'Required object versions were omitted', violations=[
                {'path': '/expectedVersions', 'code': 'VERSION_REQUIRED', 'objectId': identity} for _, identity in sorted(missing)])
        collections = {d['recordType']: d['collection'] for d in self.projects.store.registry.definitions() if d['mutable']}
        for index, version in enumerate(command['expectedVersions']):
            identity, kind = version['id'], version['objectType']
            try:
                if kind == 'project':
                    current = transaction.snapshot()['project']
                    if current['id'] != identity:
                        raise ContractError('OBJECT_NOT_FOUND', identity)
                else:
                    if kind not in collections:
                        raise Rejection('INVALID_ARGUMENT', 'Unsupported version object type')
                    current = transaction.get(collections[kind], identity)
            except ContractError as error:
                if error.code != 'OBJECT_NOT_FOUND':
                    raise
                raise Rejection('NOT_FOUND', 'Expected object no longer exists', violations=[
                    {'path': f'/expectedVersions/{index}', 'code': 'NOT_FOUND', 'objectId': identity,
                     'expectedRevision': version['revision'], 'actualRevision': None}]) from error
            if current['revision'] != version['revision']:
                raise Rejection('VERSION_CONFLICT', 'Object revision has changed', violations=[
                    {'path': f'/expectedVersions/{index}', 'code': 'VERSION_CONFLICT', 'objectId': identity,
                     'expectedRevision': version['revision'], 'actualRevision': current['revision']}])

    def _execute(self, transaction, command, fingerprint, origin, definition,prepared=None):
        previous = transaction.operation(command['operationId'])
        if previous:
            return self._replay(previous, fingerprint)
        error = None
        try:
            with transaction.business_scope():
                self._check_versions(transaction, command, definition)
                if self.admission is not None:self.admission.validate(transaction,command)
                if isinstance(prepared,ContractError):raise prepared
                result = definition.handler(transaction, command,prepared) if definition.prepare is not None else definition.handler(transaction, command)
                if not isinstance(result, CommandResult):
                    raise TypeError('Command handlers must return CommandResult')
                if result.outcome not in {'applied', 'accepted'}:
                    raise TypeError('Command handlers must apply or accept; reject with Rejection')
                if result.outcome == 'accepted':
                    if not result.job_ids:
                        raise TypeError('Accepted command must persist at least one Job')
                    for identity in result.job_ids:
                        if transaction.get('jobs', identity)['operationId'] != command['operationId']:
                            raise TypeError('Accepted Job must belong to this operation')
                from ..modules.canvas.history import journal
                journal(transaction, command, origin, result)
        except ContractError as failure:
            if failure.code in {'COMMAND_PENDING', 'STORAGE_UNAVAILABLE'}:
                raise
            mapped = {'OBJECT_NOT_FOUND': 'NOT_FOUND', 'REVISION_CONFLICT': 'VERSION_CONFLICT',
                      'PROJECT_REFERENCE_MISSING': 'DEPENDENCY_CONFLICT', 'SCHEMA_VALIDATION_FAILED': 'INVALID_ARGUMENT'}
            error = failure if isinstance(failure, Rejection) else Rejection(mapped.get(failure.code, failure.code), failure.message,
                violations=[{'path': failure.path, 'code': failure.code, 'objectId': None}])
            result = CommandResult()
        return self._finish(transaction, command, fingerprint, origin, result, error)

    def _finish(self, transaction, command, fingerprint, origin, result, error=None):
        now = utc_now()
        if error:
            from ..modules.canvas.history import journal
            journal(transaction, command, origin, result, error)
        receipt = {'contractVersion': 1, 'projectId': transaction.snapshot()['project']['id'],
            'operationId': command['operationId'], 'command': command['command'],
            'outcome': 'rejected' if error else result.outcome, 'changeCursor': transaction.pending_cursor(),
            'changes': transaction.changes(), 'jobIds': list(result.job_ids), 'location': result.location,
            'error': error.payload() if error else None}
        record = {'schemaVersion': 1, 'requestFingerprint': fingerprint, 'request': command, 'receipt': receipt,
                  'origin': origin, 'committedAt': now}
        change_set = {'contractVersion': 1, 'projectId': receipt['projectId'], 'cursor': receipt['changeCursor'],
            'operationId': command['operationId'], 'committedAt': now, 'changes': receipt['changes']} if receipt['changes'] else None
        transaction.record_operation(record, change_set)
        return receipt

    def _create(self, command, fingerprint, origin):
        if not self.create_queue.acquire(timeout=self.queue_timeout):
            raise ContractError('COMMAND_PENDING', 'Project creation queue is busy')
        try:
            identity = creation_project_id(command['operationId'])
            try:
                previous = self.projects.store.operation(identity, command['operationId'])
            except ContractError as error:
                if error.code != 'PROJECT_NOT_FOUND':
                    raise
                previous = None
            if previous:
                return self._replay(previous, fingerprint)
            now = utc_now()
            project = {'id': identity, 'schemaVersion': 1, 'revision': 1, 'name': command['payload']['name'],
                       'createdAt': now, 'updatedAt': now}
            receipt = None
            def initialize(session):
                nonlocal receipt
                with session.transaction() as transaction:
                    transaction.mark_project_created()
                    receipt = self._finish(transaction, command, fingerprint, origin, CommandResult())
            self.projects.store.create(project, initialize=initialize)
            return receipt
        finally:
            self.create_queue.release()

    def inspect_original(self, command):
        """Internal bounded inspection after the owner has fenced its submitter.

        No replay, prepare hook, business transaction or new receipt is created.
        Agent recovery inspects only registered, validated creation and control commands.
        """
        self.catalog.validate(COMMANDS+'Command', command)
        if command['command'] not in {'node.create','node.save_text','job.cancel','job.reconcile','job.resume','generation.save','reference.add','reference.remove','creation.submit','node.select_result','media.edit','timeline.create','timeline.edit','timeline.render','motion.edit','motion.render','motion.extract_frame','history.undo','history.redo','asset.import_url','nodes.import_files'}:
            raise ContractError('AGENT_RECOVERY_UNAVAILABLE', '该命令尚未接入 Agent 核对。')
        record = self.projects.open(command['projectId']).inspect_operation(command['operationId'])
        return self._replay(record, request_fingerprint(command)) if record else None

    def operation(self, query):
        self.catalog.validate(COMMANDS + 'OperationQuery', query)
        identity = query['projectId'] or creation_project_id(query['payload']['operationId'])
        if self.lifecycle:
            record=self.lifecycle.operation(identity,query['payload']['operationId'])
            if record:
                return self.catalog.validate(COMMANDS+'OperationResponse',{'contractVersion':1,'projectId':identity,
                    'operationId':query['payload']['operationId'],'status':'found','receipt':record['receipt']})
        try:
            record = self.projects.store.operation(identity, query['payload']['operationId'])
        except ContractError as error:
            if error.code != 'PROJECT_NOT_FOUND' or query['projectId'] is not None:
                raise
            record = None
        response = {'contractVersion': 1, 'projectId': identity if record else query['projectId'],
            'operationId': query['payload']['operationId'], 'status': 'found' if record else 'not_found',
            'receipt': record['receipt'] if record else None}
        return self.catalog.validate(COMMANDS + 'OperationResponse', response)

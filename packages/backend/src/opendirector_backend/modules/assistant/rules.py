"""Runtime ledger rules, independent of the Agent engine and project database."""
from hashlib import sha256
import json

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import check_json

ASSISTANT = 'urn:opendirector:contracts:v1:assistant#/$defs/'
ACTIVE = {'queued', 'running', 'waiting_jobs', 'reconciling', 'stopping'}
FINAL = {'succeeded', 'stopped', 'failed', 'needs_input'}
TRANSITIONS = {
    'queued': {'running', 'stopping', 'interrupted', 'failed'},
    'running': {'waiting_jobs', 'reconciling', 'stopping', 'interrupted', *FINAL},
    'waiting_jobs': {'running', 'reconciling', 'stopping', 'interrupted', 'failed'},
    'reconciling': {'running', 'waiting_jobs', 'stopping', 'interrupted', 'failed'},
    'stopping': {'stopped', 'interrupted'},
    'interrupted': {'reconciling', 'stopping', 'stopped', 'needs_input', 'failed'},
    **{state: set() for state in FINAL},
}
DEFAULT_BUDGET = dict(modelRequests=24, toolCalls=60, jobs=8,
                      modelTimeoutMs=120000, activeTimeMs=600000,
                      wallTimeMs=1800000, toolResultBytes=16384)
RECORD_SCHEMAS = dict(model_step='ModelStep', tool_call='ToolCall',
                      operation_link='OperationLink', job_link='JobLink',
                      read_basis='ReadBasis', job_observation='JobObservation', job_wait='JobWait', skill_evidence='SkillEvidence',
                      context_checkpoint='ContextCheckpoint', run_control='RunControl')
QUERIES = {
    'agent.session.thread':'Thread','agent.session.list':'SessionList', 'agent.session.get':'SessionGet',
           'agent.session.messages':'SessionMessages', 'agent.run.list':'RunList',
           'agent.run.get':'RunGet', 'agent.run.records':'RunRecords', 'agent.run.events':'RunEvents'}


def encoded(value):
    check_json(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value):
    return 'sha256:' + sha256(encoded(value).encode('utf-8')).hexdigest()


def settled_library_writes(calls):
    """Catalog writes have their own receipts rather than project OperationLinks."""
    return [call for call in calls if call['intent']['name'] in {'motion_library_save','motion_library_delete'} and
            call['status']=='succeeded' and (call.get('result') or {}).get('status')=='succeeded' and
            call['result'].get('operationId')]


def safe_record(value):
    """Protocol extensions are JSON, never a copy of HTTP/config credentials.

    This catches credential-shaped fields at the storage boundary. Provider
    adapters must additionally sanitize secrets embedded in free text/errors.
    """
    check_json(value)
    limit=(8 if isinstance(value,dict) and value.get('kind')=='model_step' else 2)*1024*1024
    if len(encoded(value).encode('utf-8')) > limit:
        raise ContractError('AGENT_RECORD_TOO_LARGE', 'Agent record exceeds its recorded size limit')

    def visit(item):
        if isinstance(item, dict):
            for key, child in item.items():
                normalized = key.lower().replace('_', '').replace('-', '')
                if normalized == 'authorization' and isinstance(child, dict) and set(child) == {'mode','toolNames'}:
                    # Product tool scope, not an HTTP Authorization header.
                    visit(child)
                    continue
                if normalized in {'apikey', 'authorization', 'proxyauthorization',
                                  'cookie', 'setcookie', 'password', 'clientsecret',
                                  'accesstoken', 'refreshtoken'}:
                    raise ContractError('AGENT_SECRET_FIELD', 'Credentials cannot enter Agent records')
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(value)


def require(condition, code, message):
    if not condition:
        raise ContractError(code, message)

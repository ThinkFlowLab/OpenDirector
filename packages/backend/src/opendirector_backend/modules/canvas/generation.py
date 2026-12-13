"""Saved generation intent; no model invocation, content adoption or reference replacement."""
from copy import deepcopy
from uuid import uuid4

import rfc8785

from ...kernel.commands import COMMANDS, CommandDefinition, Rejection
from ..projects.service import utc_now
from .commands import location, update
from .references import incoming, owned_spec, require_target, target_versions
from .sizing import normalize_node

FIELDS = ('promptParts', 'modelBinding', 'parameterSchemaKey', 'parameters')
MODEL_FIELDS = FIELDS[1:]


def projection(value, fields=FIELDS):
    return {key: deepcopy(value[key]) for key in fields}


def same(left, right):
    # JSON semantics: Python considers True == 1, which must not bypass parameter validation.
    return rfc8785.dumps(left) == rfc8785.dumps(right)


def bound_spec(tx, payload):
    node = tx.get('nodes', payload['nodeId'])
    spec = owned_spec(tx.snapshot(), node)
    if payload['specId'] != (spec['id'] if spec else None):
        raise Rejection('GENERATION_SPEC_CHANGED', '节点的生成配置已变化，请重新读取后保存。')
    return node, spec


def validate_model(payload, previous, *,kind=None,models=None):
    if payload['modelBinding'] is None:
        if payload['parameterSchemaKey'] is not None or payload['parameters']:
            raise Rejection('PARAMETERS_WITHOUT_MODEL', '未选择模型时，参数规则必须为空且参数必须为 {}。', recovery='explicit_action')
        return
    # Prompt edits preserve unavailable model blocks without silently replacing parameters.
    if previous and same(projection(previous, MODEL_FIELDS), projection(payload, MODEL_FIELDS)):
        return
    if models is not None:
        models.resolve(kind,payload)
        return
    raise Rejection('MODEL_UNAVAILABLE', '当前尚无可用模型参数目录；可以保留已有模型配置或清空模型，不能新增或修改模型参数。', recovery='explicit_action')


def validate_tokens(state, spec, parts):
    library_parts = [p for p in parts if p['type'] == 'motion_library']
    if library_parts and (spec is None or spec['kind'] != 'motion'):
        raise Rejection('MOTION_LIBRARY_REFERENCE_NOT_ALLOWED', '此节点不支持动效库参考。')
    if library_parts and len({(p['libraryId'], p['version']) for p in library_parts}) + len(incoming(state, spec)) > 64:
        raise Rejection('REFERENCE_LIMIT', '单次最多引用64个节点或动效库项。')
    refs = {r['id']: r for r in incoming(state, spec)}
    for index, part in enumerate(parts):
        if part['type'] != 'reference':
            continue
        reference = refs.get(part['referenceId'])
        if reference is None:
            raise Rejection('PROMPT_REFERENCE_INVALID', '提示词标记必须指向该节点配置中现存的参考。', violations=[{
                'path': f'/payload/promptParts/{index}/referenceId', 'code': 'PROMPT_REFERENCE_INVALID',
                'objectId': part['referenceId']}])


def definitions(models=None, library_bindings=None):
    def versions(command, tx):
        node, _spec = bound_spec(tx, command['payload'])
        return target_versions(tx.snapshot(), node)

    def save(tx, command, prepared=None):
        payload = command['payload']
        node, spec = bound_spec(tx, payload)
        require_target(node)
        validate_model(payload, spec,kind=node['kind'],models=models)
        if library_bindings:
            library_bindings.apply(tx, command, prepared)
        validate_tokens(tx.snapshot(), spec, payload['promptParts'])
        values = projection(payload)
        if spec is None:
            if payload['modelBinding'] is None and all(p['type'] == 'text' and p['text'] == '' for p in payload['promptParts']):
                return location(node['id'])
            now = utc_now()
            spec = {'id': str(uuid4()), 'projectId': node['projectId'], 'schemaVersion': 1, 'revision': 1,
                    'createdAt': now, 'updatedAt': now, 'ownerNodeId': node['id'], 'kind': node['kind'], **values}
            tx.insert('generationSpecs', spec)
            update(tx, 'nodes', node, {'binding': {**node['binding'], 'generationSpecId': spec['id']}})
        elif not same(projection(spec), values):
            tx.update('generationSpecs', {**deepcopy(spec), **values, 'revision': spec['revision'] + 1,
                                         'updatedAt': utc_now()}, spec['revision'])
        normalize_node(tx,node['id'])
        return location(node['id'])

    return [CommandDefinition('generation.save', COMMANDS + 'GenerationSaveCommand', save, versions,
        prepare=library_bindings.prepare if library_bindings else None,
        after_commit=library_bindings.finalize if library_bindings else None,
        guard=(lambda _command:models.guard()) if models else None)]


def read_configuration(state, node):
    spec = owned_spec(state, node)
    versions = [{'objectType': 'node', 'id': node['id'], 'revision': node['revision']}]
    if spec:
        versions.append({'objectType': 'generation_spec', 'id': spec['id'], 'revision': spec['revision']})
    return {'nodeId': node['id'], 'node': node, 'spec': spec, 'references': incoming(state, spec),
            'expectedVersions': versions, 'modelAvailability': {'available': False,
                'reason': 'not_configured' if spec is None or spec['modelBinding'] is None else 'model_unavailable'}}

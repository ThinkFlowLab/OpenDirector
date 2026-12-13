"""Current reference intent, independent of historical inputs and model adapters."""
from copy import deepcopy
from uuid import uuid4
import rfc8785

from ...kernel.commands import COMMANDS, CommandDefinition, Rejection
from ..projects.service import utc_now
from ..projects.records import ProjectView
from .commands import location, update


def target_issue(target):
    if target['locked']:
        return 'NODE_LOCKED'
    if target['binding']['role'] not in {'text', 'empty', 'generation'} and target['kind']!='motion':
        return 'CREATION_MODE_CONFLICT'
    return None


def connection_issue(types, source_kind, target_kind, *, target=None, references=(), source_id=None):
    """One participation/role policy; model input support is checked at generation."""
    if target_kind=='timeline':
        if source_kind not in types.get(target_kind).get('inputKinds',[]):return 'REFERENCE_TYPE_NOT_ALLOWED'
        return 'NODE_LOCKED' if target is not None and target['locked'] else None
    if source_kind=='timeline':return 'REFERENCE_TYPE_NOT_ALLOWED'
    if target is not None:
        issue = target_issue(target)
        if issue:
            return issue
    if target_kind not in types.get(source_kind).get('referenceTargets', []):
        return 'REFERENCE_TYPE_NOT_ALLOWED'
    if source_id is not None and any(r['sourceNodeId'] == source_id and r['role'] == 'reference' for r in references):
        return 'REFERENCE_DUPLICATE'
    return None


def require_target(target):
    issue = target_issue(target)
    if issue:
        raise Rejection(issue, '节点内容已锁定。' if issue == 'NODE_LOCKED' else '该节点的创作方式不接收生成参考。')


def owned_spec(state, node):
    return next((s for s in state['generationSpecs'] if s['id'] == node['binding'].get('generationSpecId')), None)


def incoming(state, spec):
    return sorted((r for r in state['references'] if spec and r['targetSpecId'] == spec['id']),
                  key=lambda r: (r['order'], r['id']))


def target_versions(state, node, *, refs=()):
    versions = {('node', node['id'])}
    spec = owned_spec(state, node)
    if spec:
        versions.add(('generation_spec', spec['id']))
    versions.update(('reference', r['id']) for r in refs)
    return versions


def touch_spec(tx, spec, *, remove_tokens=()):
    removed = set(remove_tokens)
    value = deepcopy(spec)
    value['promptParts'] = [p for p in spec['promptParts']
                            if p['type'] != 'reference' or p['referenceId'] not in removed]
    value.update(revision=spec['revision'] + 1, updatedAt=utc_now())
    tx.update('generationSpecs', value, spec['revision'])


def insert_prompt(parts, reference_id, insertion=None):
    """Positions use the editor's UTF-16 units; never split a surrogate pair."""
    def normalized(values):
        result=[]
        for part in values:
            if part['type']=='text' and not part['text']:continue
            if part['type']=='text' and result and result[-1]['type']=='text':result[-1]['text']+=part['text']
            else:result.append(deepcopy(part))
        return result
    parts=normalized(parts)
    size=lambda p:len(p['text'].encode('utf-16-le'))//2 if p['type']=='text' else 1
    length=sum(size(p) for p in parts)
    if insertion is None:start=end=length
    else:
        if rfc8785.dumps(normalized(insertion['expectedParts']))!=rfc8785.dumps(parts):
            raise Rejection('PROMPT_CHANGED','提示词插入依据已变化，未覆盖原内容，请重新选择参考。')
        start,end=insertion['start'],insertion['end']
        if not 0<=start<=end<=length:raise Rejection('INVALID_ARGUMENT','提示词插入位置无效。')
    before=[];after=[];cursor=0
    try:
        for part in parts:
            count=size(part);stop=cursor+count
            if stop<=start:before.append(deepcopy(part))
            elif cursor<start and part['type']=='text':before.append({'type':'text','text':part['text'].encode('utf-16-le')[:(start-cursor)*2].decode('utf-16-le')})
            if cursor>=end:after.append(deepcopy(part))
            elif stop>end and part['type']=='text':after.append({'type':'text','text':part['text'].encode('utf-16-le')[(end-cursor)*2:].decode('utf-16-le')})
            cursor=stop
    except UnicodeError:raise Rejection('INVALID_ARGUMENT','提示词插入位置不能拆分字符。') from None
    result=[]
    for part in [*before,{'type':'reference','referenceId':reference_id},*after]:
        if part['type']=='text' and not part['text']:continue
        if part['type']=='text' and result and result[-1]['type']=='text':result[-1]['text']+=part['text']
        else:result.append(part)
    return result


def adjust_parameters(tx,target_id,models):
    if models is None:return
    state=tx.snapshot();target=tx.get('nodes',target_id);spec=owned_spec(state,target)
    if not spec or not spec['modelBinding'] or target['kind']!='video':return
    binding=spec['modelBinding'];adapter=models.adapters.get((target['kind'],binding['capabilityKey']))
    if not adapter:return
    try:config=models.configuration(binding['modelConfigId'])
    except Rejection:return
    if config['modelName']!=binding['modelId'] or not models.compatible(adapter,config):return
    nodes={n['id']:n for n in state['nodes']}
    kinds=[nodes[r['sourceNodeId']]['kind'] for r in incoming(state,spec)]
    capability=models.describe(adapter,config,spec['parameters'],kinds)
    values=deepcopy(spec['parameters'])
    for key,rule in (capability['parameterSchema'] or {}).get('properties',{}).items():
        value=values.get(key)
        if ('enum' in rule and value not in rule['enum'] or isinstance(value,(int,float)) and not isinstance(value,bool) and
            (value<rule.get('minimum',float('-inf')) or value>rule.get('maximum',float('inf')))):
            values[key]=deepcopy(capability['defaults'][key])
    if values!=spec['parameters']:
        tx.update('generationSpecs',{**spec,'parameters':values,'revision':spec['revision']+1,'updatedAt':utc_now()},spec['revision'])


def add_reference(tx, types, target_id, source_id, *, role='reference', new_target=None, insertion=None, models=None):
    target = new_target if new_target is not None else tx.get('nodes', target_id)
    source = tx.get('nodes', source_id)
    require_target(target)
    if role != 'reference':
        raise Rejection('INVALID_REFERENCE_ROLE', '当前仅开放普通生成参考。')
    state = tx.snapshot()
    spec = owned_spec(state, target)
    refs = incoming(state, spec)
    issue = connection_issue(types, source['kind'], target['kind'], references=refs, source_id=source_id)
    if issue:
        raise Rejection(issue, '该类型不能作为目标节点的参考。' if issue == 'REFERENCE_TYPE_NOT_ALLOWED' else '相同参考已存在。')
    order = max((r['order'] for r in refs), default=-1) + 1
    if order > 9007199254740991:
        raise Rejection('INVALID_ARGUMENT', '参考添加序号已达上限，无法继续添加。')
    now = utc_now()
    if spec is None:
        spec = {'id': str(uuid4()), 'projectId': target['projectId'], 'schemaVersion': 1, 'revision': 1,
                'createdAt': now, 'updatedAt': now, 'ownerNodeId': target_id, 'kind': target['kind'],
                'promptParts': [], 'modelBinding': None, 'parameterSchemaKey': None, 'parameters': {}}
        tx.insert('generationSpecs', spec)
        binding = {**target['binding'], 'generationSpecId': spec['id']}
        if new_target is not None:
            # Connected creation inserts its final owned binding at revision 1.
            created={**target,'binding':binding}
            created=tx.store.registry.normalize_record('nodes',created,ProjectView(tx.snapshot()))
            tx.insert('nodes',created)
        else:
            update(tx, 'nodes', target, {'binding': binding})
    else:
        touch_spec(tx, spec)
    reference = {'id': str(uuid4()), 'projectId': target['projectId'], 'schemaVersion': 1, 'revision': 1,
                 'createdAt': now, 'updatedAt': now, 'sourceNodeId': source_id, 'targetSpecId': spec['id'],
                 'binding': 'follow_current', 'role': role, 'order': order}
    tx.insert('references', reference)
    current=tx.get('generationSpecs',spec['id'])
    parts=insert_prompt(current['promptParts'],reference['id'],insertion)
    tx.update('generationSpecs',{**current,'promptParts':parts,'revision':current['revision']+1,'updatedAt':utc_now()},current['revision'])
    adjust_parameters(tx,target_id,models)
    from .sizing import normalize_node
    normalize_node(tx,target_id)
    return reference


def definitions(types,models=None):
    def versions(command, tx):
        p = command['payload']
        state = tx.snapshot()
        if command['command'] == 'reference.add':
            target = tx.get('nodes', p['targetNodeId'])
            refs = []
        else:
            ref = tx.get('references', p['referenceId'])
            spec = tx.get('generationSpecs', ref['targetSpecId'])
            target = tx.get('nodes', spec['ownerNodeId'])
            refs = [ref]
        return target_versions(state, target, refs=refs)

    def add(tx, command):
        p = command['payload']
        add_reference(tx, types, p['targetNodeId'], p['sourceNodeId'], role=p['role'],insertion=p.get('promptInsertion'),models=models)
        return location(p['targetNodeId'])

    def remove(tx, command):
        p = command['payload']
        ref = tx.get('references', p['referenceId'])
        spec = tx.get('generationSpecs', ref['targetSpecId'])
        target = tx.get('nodes', spec['ownerNodeId'])
        require_target(target)
        tx.delete('references', ref['id'], ref['revision'])
        touch_spec(tx, spec, remove_tokens=[ref['id']])
        adjust_parameters(tx,target['id'],models)
        from .sizing import normalize_node
        normalize_node(tx,target['id'])
        return location(target['id'])

    return [CommandDefinition(name, COMMANDS + schema, handler, versions,guard=(lambda _c:models.guard()) if models else None) for name, schema, handler in [
        ('reference.add', 'ReferenceAddCommand', add),
        ('reference.remove', 'ReferenceRemoveCommand', remove),
    ]]

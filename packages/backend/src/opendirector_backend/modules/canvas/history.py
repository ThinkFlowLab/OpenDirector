"""Ordered, durable canvas actions. Recovery patches never replace a project snapshot."""
from copy import deepcopy
from uuid import uuid4, uuid5, NAMESPACE_URL

import rfc8785
from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS, CommandDefinition, CommandResult, Rejection
from ..projects.service import utc_now
from ..projects.records import ProjectView
from ..jobs.rules import holds_resources

CANVAS = 'urn:opendirector:contracts:v1:canvas#/$defs/'
LIMIT = 100
REVERSIBLE = {
    'node.create':'创建节点', 'node.create_connected':'关联创建节点', 'timeline.create':'创建时间线',
    'node.move':'移动节点', 'canvas.layout':'调整布局', 'node.rename':'重命名节点',
    'node.save_text':'修改正文', 'node.select_result':'采用结果', 'generation.save':'修改生成配置',
    'reference.add':'添加参考', 'reference.remove':'移除参考',
    'nodes.delete':'删除节点', 'group.create':'创建分组', 'group.delete':'解散分组',
    'node.set_group':'调整分组', 'group.rename':'重命名分组', 'group.move':'移动分组',
    'node.set_lock':'修改锁定', 'node.set_visibility':'修改可见性', 'node.resize':'调整节点尺寸',
    'node.import_file':'替换素材', 'nodes.import_files':'导入素材', 'nodes.add_assets':'添加素材节点',
    'motion.library_add':'添加动效节点',
}
BARRIERS = {
    'assets.delete':'删除素材', 'creation.submit':'提交生成', 'media.edit':'提交媒体编辑',
}
IGNORED_FIELDS = {'revision', 'updatedAt', 'selectionRevision', 'runEpoch'}
# These commands may change locked nodes' layout or their lock itself. Like their
# forward handlers, recovery must not invalidate a running creation's input epoch.
PRESENTATION_ACTIONS = {
    'node.move', 'canvas.layout', 'node.rename', 'node.resize', 'node.set_lock', 'node.set_visibility',
    'node.set_group', 'group.create', 'group.delete', 'group.move', 'group.rename',
}


def semantic(record):
    return None if record is None else {k:deepcopy(v) for k,v in record.items() if k not in IGNORED_FIELDS}


def same(a,b):
    return rfc8785.dumps(a) == rfc8785.dumps(b)


def head(state):
    rows=state.get('historyStates', [])
    if len(rows)>1 or rows and rows[0]['id']!=str(uuid5(NAMESPACE_URL,state['project']['id']+':canvas-history')):
        raise ContractError('HISTORY_STATE_INVALID','操作历史状态不完整，请检查工程记录。')
    return next(iter(rows),None)


def update_head(tx, undo, redo, *, operation_id=None, actions=0):
    identity=str(uuid5(NAMESPACE_URL, tx.session.project_id+':canvas-history'))
    try:old=tx.get('historyStates',identity)
    except ContractError as error:
        if error.code!='OBJECT_NOT_FOUND':raise
        old=None
    now = utc_now()
    branch={'branchRevision':(old['branchRevision'] if old else 0)+actions,
            'lastActionOperationId':operation_id if actions else old['lastActionOperationId'] if old else None}
    if old:
        tx.update('historyStates', {**old,'revision':old['revision']+1,'updatedAt':now,
                                   'undoIds':undo[-LIMIT:],'redoIds':redo[-LIMIT:],**branch}, old['revision'])
    else:
        tx.insert('historyStates', {'id':str(uuid5(NAMESPACE_URL, tx.session.project_id+':canvas-history')),
            'projectId':tx.session.project_id,'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'undoIds':undo[-LIMIT:],'redoIds':redo[-LIMIT:],**branch})


def changed_fields(before, after):
    fields=[]
    for key in sorted(set(before)|set(after)):
        if key in IGNORED_FIELDS:continue
        a,b=before.get(key),after.get(key)
        if same(a,b):continue
        if key=='presentation':
            for name in sorted(set(a)|set(b)):
                if not same(a.get(name),b.get(name)):
                    fields.append({'path':[key,name],'before':deepcopy(a.get(name)),'after':deepcopy(b.get(name)),
                                   'hadBefore':name in a,'hadAfter':name in b})
        else:
            fields.append({'path':[key],'before':deepcopy(a),'after':deepcopy(b),
                           'hadBefore':key in before,'hadAfter':key in after})
    return fields


def patches(tx):
    values=[]
    for (collection,identity),before in list(tx.before.items()):
        if collection not in {'nodes','groups','generationSpecs','references','editorDocuments'}:continue
        try:after=tx.get(collection,identity)
        except ContractError as e:
            if e.code!='OBJECT_NOT_FOUND':raise
            after=None
        if not same(semantic(before),semantic(after)) or collection=='generationSpecs' and before and after and before['revision']!=after['revision']:
            values.append({'collection':collection,'id':identity,'before':before,'after':after,
                           'fields':changed_fields(before,after) if before and after else []})
    return values


def classification(command):
    if command=='motion.edit':return 'motion','动效编辑'
    if command=='asset.import_url':return 'event','接受网络导入'
    if command in REVERSIBLE:return 'undoable', REVERSIBLE[command]
    if command.startswith('timeline.') and command!='timeline.create':return 'timeline','时间线编辑' if command=='timeline.edit' else '时间线导出'
    if command.startswith(('project.','job.','history.')):return 'event', {'history.undo':'撤销','history.redo':'重做'}.get(command,command)
    return 'barrier', BARRIERS.get(command, command)


def journal(tx, command, origin, result, error=None):
    name=command['command'];kind,summary=classification(name)
    if name.startswith('project.'):return
    delta=patches(tx) if error is None else []
    gestures=command['payload'].get('gestures') if name=='canvas.layout' else None
    if error is None and not tx.changes() and not gestures:return
    state=tx.snapshot();old=head(state);undo=list(old['undoIds']) if old else [];redo=list(old['redoIds']) if old else []
    if error or name.startswith('history.') or kind=='undoable' and not delta and not gestures:kind='event'
    data=[(command['operationId'],delta)]
    if gestures and not error:
        # Verify every gesture chain against actual transaction inputs and outputs.
        transient={(p['collection'],p['id']):deepcopy(p['before']) for p in delta}
        actual={(c,row['id']):row for c in ('nodes','groups') for row in state[c]}
        touched=set(transient)
        data=[];seen=set()
        for gesture in gestures:
            if gesture['id'] in seen:raise Rejection('INVALID_ARGUMENT','重复的手势身份。')
            seen.add(gesture['id']);part=[];objects=set()
            for collection,key in [('nodes','nodeId'),('groups','groupId')]:
                for item in gesture[collection]:
                    identity=item[key]
                    if (collection,identity) in objects:raise Rejection('INVALID_ARGUMENT','单次布局手势不能重复包含同一对象。')
                    objects.add((collection,identity));touched.add((collection,identity));before=deepcopy(transient.get((collection,identity),actual.get((collection,identity))))
                    if not before:raise Rejection('HISTORY_CONFLICT','布局动作对象不存在。')
                    field='presentation' if collection=='nodes' else 'position'
                    if set(item['before'])!=set(item['after']) or any(not same(before[field].get(k),v) for k,v in item['before'].items()):
                        raise Rejection('HISTORY_CONFLICT','布局手势的起点与正式依据不一致。')
                    after=deepcopy(before);after[field].update(item['after']);transient[collection,identity]=after
                    if not same(semantic(before),semantic(after)):
                        part.append({'collection':collection,'id':identity,'before':before,'after':after,'fields':changed_fields(before,after)})
            if part:data.append((gesture['id'],part))
        for key in touched:
            if not same(semantic(transient.get(key,actual.get(key))),semantic(actual.get(key))):
                raise Rejection('HISTORY_CONFLICT','布局手势未完整对应保存请求。')
    if not data:return
    specs={s['id']:s for s in state['generationSpecs']}
    for changed in delta:
        if changed['collection']=='generationSpecs':
            spec=changed['after'] or changed['before'];specs[spec['id']]=spec
    for identity,part in data:
        entry_state='event' if kind in {'event','timeline','motion'} else 'applied'
        owners=[]
        for key in ('nodeId','targetNodeId'):
            if command['payload'].get(key):owners.append(command['payload'][key])
        for patch in part:
            if patch['collection']=='nodes':owners.append(patch['id'])
            elif patch['collection']=='generationSpecs':owners.append((patch['after'] or patch['before'])['ownerNodeId'])
            elif patch['collection']=='references':
                spec=specs.get((patch['after'] or patch['before'])['targetSpecId'])
                if spec:owners.append(spec['ownerNodeId'])
        entry={'id':identity,'operationId':command['operationId'],'command':name,'origin':origin,
               'summary':summary,'createdAt':utc_now(),'state':entry_state,'kind':kind,
               'outcome':'rejected' if error else result.outcome,'error':error.message if error else None,
               'nodeIds':list(dict.fromkeys(owners)), 'patches':part}
        if tx.history_rows(ids=[identity]):raise Rejection('HISTORY_ID_REUSED','动作身份已经使用。')
        tx.append_history(entry)
        if kind in ('undoable','barrier'):
            for prior in tx.history_rows(ids=redo):
                prior['state']='abandoned';tx.replace_history(prior)
            redo=[];undo.append(identity)
    if error is None and not name.startswith('history.'):
        update_head(tx,undo,redo,operation_id=command['operationId'],actions=len(data) if kind in ('undoable','barrier') else 0)


def path_value(record,path):
    value=record
    for key in path:
        if not isinstance(value,dict) or key not in value:return False,None
        value=value[key]
    return True,value


def current(tx,part):
    try:return tx.get(part['collection'],part['id'])
    except ContractError as e:
        if e.code!='OBJECT_NOT_FOUND':raise
        return None


def mentions_source(value, node_id):
    if isinstance(value,dict):
        if isinstance(value.get('source'),dict) and value['source'].get('nodeId')==node_id:return True
        return any(mentions_source(v,node_id) for v in value.values())
    return isinstance(value,list) and any(mentions_source(v,node_id) for v in value)


def desired_record(record, part, desired):
    target=part[desired]
    if record is None or target is None:return deepcopy(target)
    value=deepcopy(record)
    for field in part['fields']:
        container=value
        for key in field['path'][:-1]:container=container[key]
        key=field['path'][-1]
        if field['had'+desired.title()]:container[key]=deepcopy(field[desired])
        else:container.pop(key,None)
    return value


def restored_selection(record, part, desired):
    if part['collection']!='nodes':return None
    value=desired_record(record,part,desired)
    selected=value['currentResultVersionId'] if value else None
    return selected if selected and (record is None or selected!=record['currentResultVersionId']) else None


def check_dependencies(state, entry, desired):
    """Check the combined recovery graph, including untouched dependants.

    A group or node can have acquired new children/references outside the captured
    fields. Restoring its old fields must neither discard those edits nor leave a
    dangling dependency. Fixed timeline asset references may outlive source nodes.
    """
    maps={c:{r['id']:r for r in state[c]} for c in ('nodes','groups','generationSpecs','references','editorDocuments')}
    for part in entry['patches']:
        rows=maps[part['collection']];value=desired_record(rows.get(part['id']),part,desired)
        if value is None:rows.pop(part['id'],None)
        else:rows[part['id']]=value
    def require(ok):
        if not ok:raise Rejection('HISTORY_DEPENDENCY','节点、分组或参考关系已变化，无法完整恢复该操作。')
    for node in maps['nodes'].values():
        require(not node['presentation']['groupId'] or node['presentation']['groupId'] in maps['groups'])
        binding=node['binding']
        if binding.get('generationSpecId'):
            spec=maps['generationSpecs'].get(binding['generationSpecId'])
            require(spec is not None and spec['ownerNodeId']==node['id'])
        if binding['role']=='editor':
            doc=maps['editorDocuments'].get(binding['documentId'])
            require(doc is not None and doc['ownerNodeId']==node['id'])
    for group in maps['groups'].values():
        seen=set();current=group
        while current is not None:
            require(current['id'] not in seen);seen.add(current['id'])
            parent=current['parentGroupId']
            require(parent is None or parent in maps['groups'])
            current=maps['groups'].get(parent)
    for spec in maps['generationSpecs'].values():
        owner=maps['nodes'].get(spec['ownerNodeId'])
        require(owner is not None and owner['binding'].get('generationSpecId')==spec['id'])
        for token in spec['promptParts']:
            if token['type']=='reference':
                ref=maps['references'].get(token['referenceId'])
                require(ref is not None and ref['targetSpecId']==spec['id'])
    for ref in maps['references'].values():
        require(ref['sourceNodeId'] in maps['nodes'] and ref['targetSpecId'] in maps['generationSpecs'])
    for doc in maps['editorDocuments'].values():require(doc['ownerNodeId'] in maps['nodes'])


def check(tx, entry, direction):
    if entry['kind']!='undoable':raise Rejection('HISTORY_BARRIER','该操作暂不支持撤销，不能越过它恢复更早的操作。')
    expected='after' if direction=='undo' else 'before'
    state=tx.snapshot();nodes={n['id']:n for n in state['nodes']}
    for part in entry['patches']:
        record=current(tx,part);source=part[expected]
        if source is None:
            if record is not None:raise Rejection('HISTORY_CONFLICT','原对象身份已被占用。')
        elif record is None:raise Rejection('HISTORY_CONFLICT','操作对象已被删除。')
        elif part['before'] is None or part['after'] is None:
            if not same(semantic(record),semantic(source)):raise Rejection('HISTORY_CONFLICT','对象已变化，不能恢复旧状态。')
        else:
            for field in part['fields']:
                exists,value=path_value(record,field['path'])
                if exists!=field['had'+expected.title()] or not same(value,field[expected]):
                    raise Rejection('HISTORY_CONFLICT','相关字段已被其他操作修改，未覆盖新内容。')
        if part['collection']=='nodes' and record:
            if record['kind']=='motion' and restored_selection(record,part,'before' if direction=='undo' else 'after'):
                from ..motion.working import require_clean
                require_clean(state,record)
            layout=entry['command'] in PRESENTATION_ACTIONS
            if record['locked'] and not layout:raise Rejection('NODE_LOCKED','节点已锁定，无法恢复内容。')
            desired=part['before' if direction=='undo' else 'after']
            if desired is None and entry['command']!='nodes.delete':
                if any(doc['ownerNodeId']!=part['id'] and mentions_source(doc['data'],part['id']) for doc in state['editorDocuments']):
                    raise Rejection('HISTORY_DEPENDENCY','节点仍被时间线或编辑文档使用，无法移除。')
                for job in state['jobs']:
                    if holds_resources(job) and (job['targetNodeId']==part['id'] or part['id'] in str(next((s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId']),{}))):
                        raise Rejection('HISTORY_DEPENDENCY','节点仍参与未结束任务，无法移除。')
        if part['collection']=='generationSpecs' and record:
            if nodes.get(record['ownerNodeId'],{}).get('locked'):raise Rejection('NODE_LOCKED','参考或配置所属节点已锁定。')
        if part['collection']=='references':
            ref=record or part['before'] or part['after']
            spec=next((s for s in state['generationSpecs'] if s['id']==ref['targetSpecId']),None)
            if spec and nodes.get(spec['ownerNodeId'],{}).get('locked'):raise Rejection('NODE_LOCKED','参考所属节点已锁定。')
        selected=restored_selection(record,part,'before' if direction=='undo' else 'after')
        if selected:
            from ..assets.lifecycle import require_available
            result=next((r for r in state['resultVersions'] if r['id']==selected),None)
            if result is None:raise Rejection('HISTORY_UNAVAILABLE','恢复所需的内容版本已不存在。')
            require_available(state,result['asset']['assetId'])
            if result['asset']['kind']=='motion':
                from ..motion.service import require_result_available
                require_result_available(state,result)
    check_dependencies(state,entry,'before' if direction=='undo' else 'after')


def recover(tx,command,direction):
    p=command['payload'];rows=tx.history_rows(limit=1)
    revision=rows[0]['sequence'] if rows else 0
    if p['historyRevision']!=revision:raise Rejection('HISTORY_CHANGED','操作历史已变化，请重新读取。')
    h=head(tx.snapshot());undo=list(h['undoIds']) if h else [];redo=list(h['redoIds']) if h else []
    source=undo if direction=='undo' else redo
    if not source or source[-1]!=p['actionId']:raise Rejection('HISTORY_ORDER','只能撤销或重做当前顺序中的下一项。')
    entries=tx.history_rows(ids=[p['actionId']])
    if not entries:raise Rejection('HISTORY_UNAVAILABLE','该操作的恢复依据不可用。')
    entry=entries[0];check(tx,entry,direction)
    desired='before' if direction=='undo' else 'after';now=utc_now();changed_nodes=set()
    for part in entry['patches']:
        record=current(tx,part);target=part[desired];collection=part['collection']
        if target is None:
            tx.delete(collection,part['id'],record['revision']);continue
        if record is None:
            tx.restore(collection,target)
            if collection=='nodes':
                restored=tx.get(collection,part['id']);changed_nodes.add(part['id'])
                if restored['currentResultVersionId']:
                    tx.insert('adoptionRecords',{'id':str(uuid4()),'projectId':restored['projectId'],'schemaVersion':1,'createdAt':now,
                        'nodeId':restored['id'],'operationId':command['operationId'],'jobId':None,'resultVersionId':restored['currentResultVersionId'],
                        'mode':'explicit','outcome':'adopted','previousResultVersionId':None,
                        'selectionRevisionBefore':restored['selectionRevision']-1,'selectionRevisionAfter':restored['selectionRevision'],'reasons':[]})
            continue
        value=desired_record(record,part,desired)
        value.update(revision=record['revision']+1,updatedAt=now)
        if collection=='nodes':
            changed_nodes.add(record['id'])
            if value['currentResultVersionId']!=record['currentResultVersionId']:
                selected=value['currentResultVersionId']
                if selected:
                    from ..assets.lifecycle import require_available
                    result=tx.get('resultVersions',selected);require_available(tx.snapshot(),result['asset']['assetId'])
                value['selectionRevision']=record['selectionRevision']+1
                tx.insert('adoptionRecords',{'id':str(uuid4()),'projectId':record['projectId'],'schemaVersion':1,'createdAt':now,
                    'nodeId':record['id'],'operationId':command['operationId'],'jobId':None,'resultVersionId':selected,
                    'mode':'explicit','outcome':'adopted','previousResultVersionId':record['currentResultVersionId'],
                    'selectionRevisionBefore':record['selectionRevision'],'selectionRevisionAfter':value['selectionRevision'],'reasons':[]})
            if entry['command'] not in PRESENTATION_ACTIONS:value['runEpoch']=record['runEpoch']+1
        tx.update(collection,value,record['revision'])
    # Re-evaluate derived sizes after restoring selections/specs; no old snapshot writeback.
    state=tx.snapshot()
    for part in entry['patches']:
        if part['collection']=='editorDocuments' and part[desired] is not None:
            from ..timeline.service import _version
            restored=tx.get('editorDocuments',part['id'])
            if restored['kind']=='motion':
                owner=tx.get('nodes',restored['ownerNodeId'])
                from .commands import update
                data=deepcopy(restored['data'])
                data.update(baseResultVersionId=owner['currentResultVersionId'],baseSelectionRevision=owner['selectionRevision'])
                update(tx,'editorDocuments',restored,{'data':data})
                restored=tx.get('editorDocuments',part['id'])
            _version(tx,restored,command['operationId'])
    from .commands import update
    for n in state['nodes']:
        if n['id'] in changed_nodes or any(p['collection']=='generationSpecs' and (p[desired] or {}).get('ownerNodeId')==n['id'] for p in entry['patches']):
            normalized=tx.store.registry.normalize_record('nodes',n,ProjectView(tx.snapshot()))
            update(tx,'nodes',n,{k:v for k,v in normalized.items() if k not in ('revision','updatedAt')})
    entry['state']='undone' if direction=='undo' else 'applied';tx.replace_history(entry)
    if direction=='undo':undo.pop();redo.append(entry['id'])
    else:redo.pop();undo.append(entry['id'])
    update_head(tx,undo,redo)
    return CommandResult(location={'nodeId':next(iter(entry['nodeIds']),None),'resultVersionId':None,'jobId':None})


def definitions(projects=None, publication=None):
    def prepare(command, _digest, direction):
        state, _rows, entries, _revision=projects.store.history(command['projectId'], limit=1)
        entry=next((e for e in entries if e['id']==command['payload']['actionId']),None)
        if entry is None:raise Rejection('HISTORY_ORDER','操作历史已变化，请重新读取。')
        desired='before' if direction=='undo' else 'after'
        nodes={n['id']:n for n in state['nodes']}
        result_ids={selected for p in entry['patches'] if (selected:=restored_selection(nodes.get(p['id']),p,desired))}
        for result in state['resultVersions']:
            if result['id'] in result_ids:
                if result['asset']['kind']=='motion':
                    from ..motion.service import Motions
                    from .content import NodeContent
                    Motions(projects,publication,publication.nodes,NodeContent(projects,publication)).read(command['projectId'],result)
                else:publication.open_content(command['projectId'],result['asset']['assetId']).close()
    return [CommandDefinition('history.'+key,COMMANDS+'History'+key.title()+'Command',
              (lambda tx,c,_prepared,k=key:recover(tx,c,k)) if publication else (lambda tx,c,k=key:recover(tx,c,k)),
              prepare=(lambda c,d,k=key:prepare(c,d,k)) if publication else None) for key in ('undo','redo')]


def query(projects,query):
    status=query['query']=='history.status';name='HistoryStatus' if status else 'HistoryList'
    catalog=projects.store.registry.catalog;catalog.validate(CANVAS+name+'Query',query)
    state,rows,heads,revision=projects.store.history(query['projectId'],before=query['payload'].get('before'),limit=0 if status else query['payload']['limit']+1)
    h=head(state);undo=h['undoIds'] if h else [];redo=h['redoIds'] if h else []
    class ReadView:
        def snapshot(self):return state
        def get(self,collection,identity):
            value=next((r for r in state[collection] if r['id']==identity),None)
            if value is None:raise ContractError('OBJECT_NOT_FOUND',identity)
            return value
    controls={}
    for key,stack in [('undo',undo),('redo',redo)]:
        entry=next((r for r in heads if stack and r['id']==stack[-1]),None)
        reason='该操作的恢复依据不可用。' if stack and entry is None else None
        if entry:
            try:check(ReadView(),entry,key)
            except ContractError as error:reason=error.message
        summary=entry['summary'] if entry else None
        if entry:
            created=[p['id'] for p in entry['patches'] if p['collection']=='nodes' and p['before'] is None]
            ids=created or entry['nodeIds'];names=[]
            for identity in ids:
                node=next((n for n in state['nodes'] if n['id']==identity),None)
                if node is None:node=next(((p['after'] or p['before']) for p in entry['patches'] if p['collection']=='nodes' and p['id']==identity),None)
                if node:names.append(node['title'])
            groups=[p for p in entry['patches'] if p['collection']=='groups']
            if groups:
                labels=([f'{len(ids)} 个节点'] if ids else [])+[f'{len(groups)} 个分组']
                summary+=' · '+((groups[0]['after'] or groups[0]['before'])['title'] if len(groups)==1 and not ids else '、'.join(labels))
            elif names:summary+=' · '+(names[0] if len(names)==1 else f'{len(names)} 个节点')
        controls[key]={'actionId':entry['id'] if entry else None,'summary':summary,'nodeIds':entry['nodeIds'] if entry else [],
                       'available':entry is not None and reason is None,'reason':reason}
    value={'contractVersion':1,'projectId':query['projectId'],'revision':revision,**controls}
    if not status:
        limit=query['payload']['limit'];items=rows[:limit]
        value.update(nextBefore=items[-1]['sequence'] if len(rows)>limit else None,
                     items=[{k:v for k,v in row.items() if k!='patches'} for row in items])
    return catalog.validate(CANVAS+name+'Response',value)

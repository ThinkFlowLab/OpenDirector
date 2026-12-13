"""Node and layout use cases shared by UI, CLI and tool callers."""
from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

import rfc8785

from ...kernel.commands import COMMANDS,CommandDefinition,CommandResult,Rejection
from ..projects.service import utc_now
from ..projects.records import ProjectView
from .sizing import initial_size
from .naming import NodeNames,require_title


def location(node_id):
    return CommandResult(location={'nodeId':node_id,'resultVersionId':None,'jobId':None})


def update(tx,collection,current,changes):
    value=deepcopy(current)
    for key,child in changes.items():value[key]=deepcopy(child)
    if value==current:return False
    value.update(revision=current['revision']+1,updatedAt=utc_now())
    tx.update(collection,value,current['revision'])
    return True


def node_versions(command,_tx):
    return {('node',command['payload']['nodeId'])}


def absolute_group(groups,identity):
    x=y=0
    seen=set()
    while identity:
        if identity in seen:raise Rejection('GROUP_CYCLE','分组层级不能成环。')
        seen.add(identity)
        group=groups.get(identity)
        if group is None:raise Rejection('NOT_FOUND','分组不存在。')
        x+=group['position']['x'];y+=group['position']['y'];identity=group['parentGroupId']
    return x,y


def delete_preview(state,node_ids):
    targets=set(node_ids)
    nodes={n['id']:n for n in state['nodes']}
    for identity in targets:
        if identity not in nodes:raise Rejection('NOT_FOUND','待删除节点不存在。',
            violations=[{'path':'/payload/nodeIds','code':'NOT_FOUND','objectId':identity}])
    specs={s['id']:s for s in state['generationSpecs']}
    owned_specs={s['id'] for s in specs.values() if s['ownerNodeId'] in targets}
    owned_docs={d['id'] for d in state['editorDocuments'] if d['ownerNodeId'] in targets}
    removed_refs=[r for r in state['references'] if r['sourceNodeId'] in targets or r['targetSpecId'] in owned_specs]
    affected_specs={r['targetSpecId'] for r in removed_refs}-owned_specs
    affected_nodes={specs[i]['ownerNodeId'] for i in affected_specs}
    versions={('node',i):nodes[i]['revision'] for i in targets|affected_nodes}
    for spec_id in owned_specs|affected_specs:versions[('generation_spec',spec_id)]=specs[spec_id]['revision']
    for ref in removed_refs:versions[('reference',ref['id'])]=ref['revision']
    for doc in state['editorDocuments']:
        if doc['id'] in owned_docs:versions[('editor_document',doc['id'])]=doc['revision']
    locked=sorted(i for i in targets|affected_nodes if nodes[i]['locked'])
    owned_results=[r for r in state['resultVersions'] if r['nodeId'] in targets]
    result_assets={r['asset']['assetId'] for r in owned_results}
    retained_assets=sorted(a['id'] for a in state['assets'] if a['provenance']['originNode']['nodeId'] in targets or a['id'] in result_assets)
    retained_results=sorted(r['id'] for r in owned_results)
    impact={'nodeIds':sorted(targets),'specIds':sorted(owned_specs),'documentIds':sorted(owned_docs),
        'referenceIds':sorted(r['id'] for r in removed_refs),'updatedSpecIds':sorted(affected_specs),
        'expectedVersions':[{'objectType':kind,'id':identity,'revision':revision}
                            for (kind,identity),revision in sorted(versions.items())],
        'lockedNodeIds':locked,'retainedAssetIds':retained_assets,'retainedResultVersionIds':retained_results}
    digest='sha256:'+sha256(rfc8785.dumps({'version':'impact-v1','impact':impact})).hexdigest()
    return {**impact,'impactFingerprint':digest,'canDelete':not locked}


def definitions(types,timelines=None,models=None,motions=None):
    def create(tx,command,*,source_node_id=None):
        payload=command['payload'];profile=types.get(payload['kind'])
        if payload['kind']=='motion' and motions is not None:
            return motions.create(tx,command,source_node_id=source_node_id)
        if profile.get('createCommand')=='timeline.create' and timelines is not None:
            return timelines.create(tx,command,source_node_id=source_node_id)
        initial=profile.get('initialBinding')
        if initial is None:raise Rejection('CAPABILITY_UNAVAILABLE','该类型尚未开放通用节点创建。',recovery='none')
        title=NodeNames(tx.snapshot()['nodes']).take(profile,payload.get('title'))
        now=utc_now();identity=str(uuid4())
        node={'id':identity,'projectId':command['projectId'],'schemaVersion':2,'revision':1,
            'createdAt':now,'updatedAt':now,'kind':payload['kind'],'title':title,
            'presentation':{**payload['position'],**initial_size(profile),'initialSize':initial_size(profile),
                            'zIndex':0,'groupId':None,'visible':True},
            'locked':False,'binding':deepcopy(initial),'currentResultVersionId':None,'selectionRevision':0,'runEpoch':0}
        if source_node_id is None:
            node=tx.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
            tx.insert('nodes',node)
        else:
            from .references import add_reference
            add_reference(tx,types,identity,source_node_id,new_target=node,insertion=payload.get('promptInsertion'),models=models)
        return location(identity)

    def connected_versions(command,tx):
        from .references import target_versions
        p=command['payload'];anchor=tx.get('nodes',p['anchorNodeId'])
        if p['direction']=='downstream' and p['kind']=='timeline':return {('node',anchor['id'])}
        return target_versions(tx.snapshot(),anchor) if p['direction']=='upstream' else set()

    def create_connected(tx,command):
        from .references import add_reference
        p=command['payload'];tx.get('nodes',p['anchorNodeId'])
        if p['direction']=='downstream':
            return create(tx,command,source_node_id=p['anchorNodeId'])
        result=create(tx,command)
        new_id=result.location['nodeId']
        add_reference(tx,types,p['anchorNodeId'],new_id,insertion=p.get('promptInsertion'),models=models)
        return result

    def edit(tx,command):
        p=command['payload'];node=tx.get('nodes',p['nodeId']);name=command['command']
        if name=='node.rename':
            require_title(p['title']);changes={'title':p['title']}
        elif name=='node.set_lock':changes={'locked':p['locked']}
        else:
            if name=='node.resize':check_resize(node,p)
            presentation=deepcopy(node['presentation'])
            keys={'node.move':['x','y'],'node.resize':['width','height'],'node.set_visibility':['visible']}[name]
            presentation.update({key:p[key] for key in keys});changes={'presentation':presentation}
        update(tx,'nodes',node,changes)
        return location(node['id'])

    def check_resize(node,fields):
        policy=types.get(node['kind']).get('sizing')
        if policy is None:return
        if policy['mode']!='free':raise Rejection('NODE_SIZE_FIXED','该节点的尺寸由内容或固定布局决定。',recovery='none')
        for key,minimum in [('width','minWidth'),('height','minHeight')]:
            if key in fields and fields[key]<policy.get(minimum,0):
                raise Rejection('INVALID_ARGUMENT','文本节点尺寸小于允许的最小值。')

    def group_versions(command,_tx):
        p=command['payload'];return {('group',p['groupId'])} if p['groupId'] else set()

    def set_group(tx,command):
        p=command['payload'];node=tx.get('nodes',p['nodeId'])
        if p['groupId']==node['presentation']['groupId']:return location(node['id'])
        groups={g['id']:g for g in tx.snapshot()['groups']}
        old=absolute_group(groups,node['presentation']['groupId']);new=absolute_group(groups,p['groupId'])
        presentation=deepcopy(node['presentation'])
        presentation.update(groupId=p['groupId'],x=presentation['x']+old[0]-new[0],y=presentation['y']+old[1]-new[1])
        update(tx,'nodes',node,{'presentation':presentation})
        return location(node['id'])

    def set_group_versions(command,_tx):
        p=command['payload'];return {('node',p['nodeId'])}|({('group',p['groupId'])} if p['groupId'] else set())

    def create_group(tx,command):
        p=command['payload'];require_title(p['title'])
        if p['parentGroupId']:tx.get('groups',p['parentGroupId'])
        now=utc_now();identity=str(uuid4())
        tx.insert('groups',{'id':identity,'projectId':command['projectId'],'schemaVersion':1,'revision':1,
            'createdAt':now,'updatedAt':now,'title':p['title'],'position':p['position'],'parentGroupId':p['parentGroupId']})
        groups={g['id']:g for g in tx.snapshot()['groups']}
        new=absolute_group(groups,identity)
        for node_id in p.get('nodeIds',[]):
            node=tx.get('nodes',node_id);presentation=deepcopy(node['presentation'])
            old=absolute_group(groups,presentation['groupId'])
            presentation.update(groupId=identity,x=presentation['x']+old[0]-new[0],y=presentation['y']+old[1]-new[1])
            update(tx,'nodes',node,{'presentation':presentation})
        return CommandResult()

    def create_group_versions(command,_tx):
        p=command['payload']
        return {('node',i) for i in p.get('nodeIds',[])}|({('group',p['parentGroupId'])} if p['parentGroupId'] else set())

    def layout_versions(command,_tx):
        p=command['payload']
        for collection,key in [('nodes','nodeId'),('groups','groupId')]:
            ids=[entry[key] for entry in p[collection]]
            if len(ids)!=len(set(ids)):raise Rejection('INVALID_ARGUMENT','同一对象不能重复布局。')
        return {('node',n['nodeId']) for n in p['nodes']}|{('group',g['groupId']) for g in p['groups']}

    def layout(tx,command):
        contexts=command['payload'].get('groupContexts',[])
        if contexts:
            state=tx.snapshot()
            for context in contexts:
                tx.get('groups',context['groupId'])
                if (set(context['nodeIds'])!={n['id'] for n in state['nodes'] if n['presentation']['groupId']==context['groupId']} or
                    set(context['childGroupIds'])!={g['id'] for g in state['groups'] if g['parentGroupId']==context['groupId']}):
                    raise Rejection('VERSION_CONFLICT','分组成员已变化，未覆盖新的分组布局。')
        for entry in command['payload']['nodes']:
            node=tx.get('nodes',entry['nodeId']);presentation=deepcopy(node['presentation'])
            if 'width' in entry or 'height' in entry:check_resize(node,entry)
            presentation.update({key:value for key,value in entry.items() if key!='nodeId'})
            update(tx,'nodes',node,{'presentation':presentation})
        for entry in command['payload']['groups']:
            group=tx.get('groups',entry['groupId'])
            update(tx,'groups',group,{'position':{'x':entry['x'],'y':entry['y']}})
        return CommandResult()

    def edit_group(tx,command):
        p=command['payload'];group=tx.get('groups',p['groupId'])
        if command['command']=='group.rename':require_title(p['title']);changes={'title':p['title']}
        else:changes={'position':{'x':p['x'],'y':p['y']}}
        update(tx,'groups',group,changes)
        return CommandResult()

    def delete_group_versions(command,tx):
        identity=command['payload']['groupId'];state=tx.snapshot()
        return {('group',identity)}|{('group',g['id']) for g in state['groups'] if g['parentGroupId']==identity}|{
            ('node',n['id']) for n in state['nodes'] if n['presentation']['groupId']==identity}

    def delete_group(tx,command):
        identity=command['payload']['groupId'];group=tx.get('groups',identity);state=tx.snapshot()
        for node in state['nodes']:
            if node['presentation']['groupId']==identity:
                presentation=deepcopy(node['presentation'])
                presentation.update(groupId=group['parentGroupId'],x=presentation['x']+group['position']['x'],
                                    y=presentation['y']+group['position']['y'])
                update(tx,'nodes',node,{'presentation':presentation})
        for child in state['groups']:
            if child['parentGroupId']==identity:
                update(tx,'groups',child,{'parentGroupId':group['parentGroupId'],
                    'position':{'x':child['position']['x']+group['position']['x'],
                                'y':child['position']['y']+group['position']['y']}})
        tx.delete('groups',identity,group['revision'])
        return CommandResult()

    def delete_versions(command,tx):
        preview=delete_preview(tx.snapshot(),command['payload']['nodeIds'])
        if preview['impactFingerprint']!=command['payload']['impactFingerprint']:
            raise Rejection('IMPACT_CHANGED','删除影响已经变化，请重新预览。')
        return {(v['objectType'],v['id']) for v in preview['expectedVersions']}

    def delete(tx,command):
        state=tx.snapshot();preview=delete_preview(state,command['payload']['nodeIds'])
        if preview['impactFingerprint']!=command['payload']['impactFingerprint']:
            raise Rejection('IMPACT_CHANGED','删除影响已经变化，请重新预览。')
        if preview['lockedNodeIds']:
            raise Rejection('NODE_LOCKED','删除会修改锁定节点，请先解锁。',violations=[
                {'path':'/payload/nodeIds','code':'NODE_LOCKED','objectId':identity} for identity in preview['lockedNodeIds']],recovery='explicit_action')
        removed=set(preview['referenceIds'])
        for spec in state['generationSpecs']:
            if spec['id'] in preview['updatedSpecIds']:
                parts=[part for part in spec['promptParts'] if part['type']!='reference' or part['referenceId'] not in removed]
                # Removing a reference is a spec change even if it has no prompt token.
                value=deepcopy(spec);value.update(promptParts=parts,revision=spec['revision']+1,updatedAt=utc_now())
                tx.update('generationSpecs',value,spec['revision'])
        for collection,key in [('references','referenceIds'),('editorDocuments','documentIds'),
                               ('generationSpecs','specIds'),('nodes','nodeIds')]:
            for identity in preview[key]:
                record=tx.get(collection,identity);tx.delete(collection,identity,record['revision'])
        return CommandResult()

    result=[CommandDefinition('node.create',COMMANDS+'Command',create),
            CommandDefinition('node.create_connected',COMMANDS+'NodeCreateConnectedCommand',create_connected,connected_versions,guard=(lambda _c:models.guard()) if models else None)]
    for name in ['node.move','node.rename','node.resize','node.set_visibility','node.set_lock']:
        result.append(CommandDefinition(name,COMMANDS+'Command',edit,node_versions))
    result += [CommandDefinition('node.set_group',COMMANDS+'NodeGroupCommand',set_group,set_group_versions),
        CommandDefinition('group.create',COMMANDS+'GroupCreateCommand',create_group,
            create_group_versions),
        CommandDefinition('canvas.layout',COMMANDS+'CanvasLayoutCommand',layout,layout_versions),
        CommandDefinition('group.rename',COMMANDS+'GroupRenameCommand',edit_group,group_versions),
        CommandDefinition('group.move',COMMANDS+'GroupMoveCommand',edit_group,group_versions),
        CommandDefinition('group.delete',COMMANDS+'GroupDeleteCommand',delete_group,delete_group_versions),
        CommandDefinition('nodes.delete',COMMANDS+'Command',delete,delete_versions)]
    return result

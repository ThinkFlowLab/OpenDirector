"""Consistent read projections; no implicit project opening or mutation."""
from opendirector_contracts import ContractError
from .commands import delete_preview
from ..projects.records import ProjectView

CANVAS='urn:opendirector:contracts:v1:canvas#/$defs/'
QUERIES={'history.status':'HistoryStatus','history.list':'HistoryList','node.get':'Get','node.search':'Search','node.results':'Results','node.capabilities':'Capabilities','nodes.delete_preview':'DeletePreview',
         'text.import_preview':'TextImportPreview','node.import_file_preview':'ImportFilePreview',
         'reference.status':'ReferenceStatus','reference.candidates':'ReferenceCandidates','creation.preflight':'CreationPreflight',
         'generation.get':'GenerationGet','generation.catalog':'GenerationCatalog','node.result_detail':'ResultDetail',
         'node.editor_context':'EditorContext','document.get':'DocumentGet','media.edit_context':'MediaEditContext','timeline.get':'TimelineGet','timeline.plan':'TimelinePlan',
         'motion.get':'MotionGet','motion.plan':'MotionPlan','motion.asset':'MotionAsset','motion.review':'MotionReview'}


def node_operations(projects,commands,state,node):
    keys=['node.move','node.rename','node.resize','node.set_visibility','node.set_group','node.set_lock',
          'nodes.delete','node.save_text','node.import_file','node.select_result','generation.save',
          'reference.add','reference.remove','creation.submit','media.edit','timeline.edit','timeline.render','motion.edit','motion.render','motion.extract_frame']
    available=commands.available_commands() if commands else set()
    operations=[]
    restrictions=projects.store.registry.operation_restrictions('nodes',node,ProjectView(state))
    for key in keys:
        reason=None
        if key not in available:reason='not_implemented'
        elif key in restrictions:reason=restrictions[key]
        elif (key.startswith('reference.') or key in {'node.save_text','node.import_file','node.select_result','generation.save'}) and node['locked']:reason='node_locked'
        elif (key.startswith('reference.') or key=='generation.save') and node['binding']['role'] not in {'text','empty','generation'} and node['kind']!='motion':reason='creation_mode'
        elif key.startswith('motion.') and (node['kind']!='motion' or node['locked']):reason='node_kind' if node['kind']!='motion' else 'node_locked'
        elif key.startswith('timeline.') and (node['kind']!='timeline' or node['locked']):reason='node_kind' if node['kind']!='timeline' else 'node_locked'
        elif key=='media.edit' and node['locked']:reason='node_locked'
        elif key=='media.edit' and (node['kind'] not in {'image','video','audio'} or node['binding']['role'] not in {'material','generation'} or not node['currentResultVersionId']):reason='creation_mode'
        elif key=='node.save_text' and node['kind']!='text':reason='node_kind'
        elif key=='node.import_file' and node['binding']['role'] not in {'empty','material'}:reason='creation_mode'
        elif key=='nodes.delete' and not delete_preview(state,[node['id']])['canDelete']:reason='node_locked'
        operations.append({'key':key,'available':reason is None,'reason':reason})
    return operations


def execute(projects,commands,query,*,content=None,types=None,editors=None,generation=None,motion_renders=None,timeline_renders=None):
    catalog=projects.store.registry.catalog
    kind=query['query'];name=QUERIES[kind]
    catalog.validate(CANVAS+name+'Query',query)
    state=projects.read(query['projectId']);p=query['payload']
    value={'contractVersion':1,'projectId':query['projectId'],'changeCursor':state['changeCursor']}
    if kind in {'motion.get','motion.plan','motion.asset','motion.review'}:
        from ..motion.service import Motions
        name={'motion.get':'Get','motion.plan':'Plan','motion.asset':'Asset','motion.review':'Review'}[kind]
        motions=Motions(projects,content.publication,types,content)
        value.update(motions.review(state,p) if kind=='motion.review' else motions.asset_query(state,p) if kind=='motion.asset' else motion_renders.plan(state,p) if kind=='motion.plan' and motion_renders else motions.query(state,p))
        if motion_renders:motion_renders.decorate(value)
        return catalog.validate('urn:opendirector:contracts:v1:motion#/$defs/'+name+'Response',value)
    if kind=='generation.catalog' and 'kind' in p:
        if generation is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
        value.update(generation.catalog_for_kind(state,p['kind'],parameters=p.get('parameters')))
    elif kind in {'timeline.get','timeline.plan'}:
        from ..timeline.service import Timelines
        timelines=Timelines(projects,content.publication,types)
        if kind=='timeline.get':value.update(timelines.read(state,p['nodeId']))
        else:value.update(nodeId=p['nodeId'],plan=timelines.plan(state,p['nodeId']),
                          matchingOutputs=timeline_renders.matching_outputs(state,p['nodeId']) if timeline_renders else [])
    elif kind=='media.edit_context':
        from ..media.context import edit_context
        value.update(edit_context(state,p['nodeId'],content.publication if content else None,commands.available_commands() if commands else set()))
    elif kind in {'node.editor_context','document.get'}:
        from .editor_queries import execute as editor_query
        node=next((n for n in state['nodes'] if n['id']==p['nodeId']),None)
        value.update(editor_query(state,p,commands,editors,kind,node_operations(projects,commands,state,node) if node else []))
    elif kind in {'reference.status','reference.candidates','creation.preflight'}:
        from .reference_queries import statuses,candidates,preflight
        publication=content.publication if content else None
        if kind=='reference.status':value.update(statuses(state,p,publication))
        elif kind=='reference.candidates':
            if types is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
            value.update(candidates(state,p,types))
        else:
            value.update(preflight(state,p,publication),inputBasisFingerprint=None)
            if generation and generation.available:
                value['issues']=[issue for issue in value['issues'] if issue['code']!='EXECUTION_NOT_IMPLEMENTED']
                try:
                    prepared=generation.acceptance.prepare(dict(projectId=query['projectId'],payload={'nodeId':p['nodeId'],'specId':value['specId'],'source':'generation'}),None)
                    try:value['inputBasisFingerprint']=generation.acceptance.input_basis_fingerprint(prepared.basis,prepared.profile)
                    finally:prepared.close()
                except ContractError as error:
                    if not any(i['code']==error.code for i in value['issues']):
                        value['issues'].append({'code':error.code,'nodeId':p['nodeId'],'referenceId':None})
                    if error.code=='MODEL_INPUT_NOT_SUPPORTED':value['inputsReady']=False
                value['executionAvailable']=not value['issues']
    elif kind=='node.result_detail':
        from .result_details import details
        value.update(details(state,p,content.publication if content else None))
    elif kind=='node.search':
        from .search import search
        value.update(search(state,p))
    elif kind in {'text.import_preview','node.import_file_preview'}:
        if content is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
        value.update(content.text_preview(state,p) if kind=='text.import_preview' else content.import_preview(state,p))
    elif kind=='nodes.delete_preview':value['impact']=delete_preview(state,p['nodeIds'])
    else:
        node=next((n for n in state['nodes'] if n['id']==p['nodeId']),None)
        if node is None:raise ContractError('NOT_FOUND','节点不存在。')
        if kind=='node.get':value['node']=node
        elif kind=='generation.get':
            from .generation import read_configuration
            value.update(read_configuration(state,node),operations=node_operations(projects,commands,state,node))
            if generation:
                value['modelAvailability']=generation.availability(node['kind'],value['spec'])
                if 'creation.submit' in commands.available_commands():
                    try:generation.acceptance.basis(state,{'nodeId':node['id'],'specId':value['spec']['id'] if value['spec'] else None,'source':'generation'})
                    except ContractError as error:
                        for operation in value['operations']:
                            if operation['key']=='creation.submit':operation.update(available=False,reason=error.code)
        elif kind=='generation.catalog':
            if generation is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
            value.update(generation.catalog_for(state,node,p.get('parameters')))
        elif kind=='node.results':
            if p.get('changeCursor') is not None and p['changeCursor']!=state['changeCursor']:
                raise ContractError('SNAPSHOT_CHANGED','历史分页期间工程已变化，请重新读取。')
            rows=sorted((r for r in state['resultVersions'] if r['nodeId']==node['id'] and r['sequence']>p.get('after',0)),
                        key=lambda r:(r['sequence'],r['id']))
            limit=p.get('limit',50);page=rows[:limit]
            value.update(nodeId=node['id'],results=page,nextAfter=page[-1]['sequence'] if len(rows)>limit else None)
        else:value.update(nodeId=node['id'],revision=node['revision'],operations=node_operations(projects,commands,state,node))
    return catalog.validate(CANVAS+name+'Response',value)

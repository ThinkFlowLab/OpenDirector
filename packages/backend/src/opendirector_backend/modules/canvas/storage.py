from ..projects.records import Dependency,RecordAdapter,fixed_asset
from .sizing import normalize_size,size_matches
from .references import connection_issue


def node_adapter(types):
    def dependencies(record,view):
        group=record['presentation']['groupId']
        if group:yield Dependency('groups',group,'presentation.groupId')
        if record['currentResultVersionId']:
            yield Dependency('resultVersions',record['currentResultVersionId'],'currentResultVersionId')
        binding=record['binding']
        if binding.get('generationSpecId'):yield Dependency('generationSpecs',binding['generationSpecId'],'binding.generationSpecId')
        if binding['role']=='editor':yield Dependency('editorDocuments',binding['documentId'],'binding.documentId')
    def validate(record,view):
        types.validate_node(record)
        definition=types.get(record['kind'])
        view.require(record['binding']['role'] in definition['allowedBindings'],'INVALID_NODE_BINDING',record['id'])
        selected=record['currentResultVersionId']
        if selected:
            result=view.get('resultVersions',selected)
            view.require(result['nodeId']==record['id'],'SELECTED_RESULT_OWNER',record['id'])
            view.require(result['asset']['kind'] in definition['resultKinds'],'SELECTED_RESULT_KIND',record['id'])
        if 'initialSize' in record['presentation']:
            view.require(size_matches(record,view,definition),'NODE_SIZE_POLICY',record['id'])
        binding=record['binding']
        if binding.get('generationSpecId'):
            spec=view.get('generationSpecs',binding['generationSpecId'])
            view.require(spec['ownerNodeId']==record['id'] and spec['kind']==record['kind'],'GENERATION_OWNER_MISMATCH',record['id'])
        # Undoing a first import restores the original empty node while keeping
        # immutable results/files for redo. Empty describes its current content,
        # not whether the node has ever had a published result.
        view.require(binding['role']!='empty' or selected is None,'EMPTY_HAS_RESULT',record['id'])
        if binding['role']=='editor':
            doc=view.get('editorDocuments',binding['documentId'])
            view.require(doc['ownerNodeId']==record['id'] and doc['kind'] in definition['primaryDocumentKinds'],
                         'DOCUMENT_OWNER_MISMATCH',record['id'])
    def restrictions(record,_view):
        policy=types.get(record['kind']).get('sizing')
        return {'node.resize':'size_policy'} if policy and policy['mode']!='free' else {}
    return RecordAdapter(dependencies,validate,lambda record,view:normalize_size(record,view,types.get(record['kind'])),restrictions)


def group_dependencies(record,view):
    if record['parentGroupId']:yield Dependency('groups',record['parentGroupId'],'parentGroupId')


def validate_group(record,view):
    visited=set()
    current=record
    while current:
        view.require(current['id'] not in visited,'GROUP_CYCLE',record['id'])
        visited.add(current['id'])
        current=view.get('groups',current['parentGroupId']) if current['parentGroupId'] else None


def spec_dependencies(record,view):
    yield Dependency('nodes',record['ownerNodeId'],'ownerNodeId')
    for index,part in enumerate(record['promptParts']):
        if part['type']=='reference':yield Dependency('references',part['referenceId'],f'promptParts/{index}')
        elif part['type']=='motion_library':
            from ..motion_library.bindings import input_asset_id
            asset=view.get('assets',input_asset_id(view.state['project'].get('archiveOrigin',{}).get('referenceNamespace',record['projectId']),part))
            yield fixed_asset(dict(assetId=asset['id'],kind=asset['kind'],fingerprint=asset['fingerprint']),f'promptParts/{index}')


def validate_spec(record,view):
    owner=view.get('nodes',record['ownerNodeId'])
    view.require(owner['binding'].get('generationSpecId')==record['id'] and owner['kind']==record['kind'],
                 'GENERATION_OWNER_MISMATCH',record['id'])
    if record['modelBinding'] is None:
        view.require(record['parameterSchemaKey'] is None and record['parameters']=={},'PARAMETERS_WITHOUT_MODEL',record['id'])
    for part in record['promptParts']:
        if part['type']=='motion_library':
            view.require(record['kind']=='motion','MOTION_LIBRARY_REFERENCE_NOT_ALLOWED',record['id'])
        if part['type']=='reference':
            reference=view.get('references',part['referenceId'])
            view.require(reference['targetSpecId']==record['id'],'PROMPT_REFERENCE_OWNER',record['id'])


def reference_adapter(types):
    def dependencies(record,view):
        yield Dependency('generationSpecs',record['targetSpecId'],'targetSpecId')
        yield Dependency('nodes',record['sourceNodeId'],'sourceNodeId')
    def validate(record,view):
        spec=view.get('generationSpecs',record['targetSpecId'])
        target=view.get('nodes',spec['ownerNodeId'])
        source=view.get('nodes',record['sourceNodeId'])
        view.require(target['binding']['role']!='material','MATERIAL_HAS_INCOMING',record['id'])
        view.require(connection_issue(types,source['kind'],target['kind']) is None,
                     'REFERENCE_TYPE_NOT_ALLOWED',record['id'])
        others=[r for r in view.maps['references'].values() if r['targetSpecId']==record['targetSpecId'] and r['id']!=record['id']]
        view.require(not any(r['sourceNodeId']==record['sourceNodeId'] and r['role']==record['role'] for r in others),
                     'REFERENCE_DUPLICATE',record['id'])
        view.require(not any(r['order']==record['order'] for r in others),'REFERENCE_ORDER_DUPLICATE',record['id'])
    return RecordAdapter(dependencies,validate)


def subject_dependencies(record,view):
    data=record['data']
    for key in ['primaryAsset','voiceAsset']:
        if data[key]:yield fixed_asset(data[key],'data.'+key)
    for index,asset in enumerate(data['auxiliaryAssets']):yield fixed_asset(asset,f'data.auxiliaryAssets/{index}')


def validate_subject(record,view):
    data=record['data']
    view.require(data['primaryAsset'] is None or data['primaryAsset']['kind']=='image','SUBJECT_ASSET_KIND',record['id'])
    view.require(all(a['kind']=='image' for a in data['auxiliaryAssets']),'SUBJECT_ASSET_KIND',record['id'])
    view.require(data['voiceAsset'] is None or data['voiceAsset']['kind']=='audio','SUBJECT_ASSET_KIND',record['id'])


def storage_adapters(types):
    return {'nodes':node_adapter(types),'groups':RecordAdapter(group_dependencies,validate_group),
            'generationSpecs':RecordAdapter(spec_dependencies,validate_spec),
            'references':reference_adapter(types)}

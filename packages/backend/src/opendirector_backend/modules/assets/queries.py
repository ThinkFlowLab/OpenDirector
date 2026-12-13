"""Read-only asset discovery, independent of whether its originating node survives."""
from base64 import urlsafe_b64decode,urlsafe_b64encode
from hashlib import sha256
import json

from opendirector_contracts import ContractError

FILES='urn:opendirector:contracts:v1:files#/$defs/'
QUERIES={'asset.list':'AssetList','asset.get':'AssetGet','asset.usages':'AssetUsages','asset.summary':'AssetSummary','assets.delete_preview':'AssetDeletePreview'}


def node_state(node):return 'deleted' if node is None else 'visible' if node['presentation']['visible'] else 'hidden'


def page(rows,p,scope,key):
    after=p.get('after')
    if after:
        if p.get('changeCursor') is None:raise ContractError('INVALID_ARGUMENT','分页必须携带观察游标。')
        try:
            value=json.loads(urlsafe_b64decode(after+'='*(-len(after)%4)))
            if set(value)!={'scope','key'} or value['scope']!=scope or not isinstance(value['key'],str):raise ValueError()
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError) as error:
            raise ContractError('INVALID_ARGUMENT','素材分页位置无效或不属于本次查询。') from error
        rows=[row for row in rows if key(row)>value['key']]
    limit=p.get('limit',50);selected=rows[:limit]
    cursor=urlsafe_b64encode(json.dumps({'scope':scope,'key':key(selected[-1])},separators=(',',':')).encode()).decode().rstrip('=') if len(rows)>limit else None
    return selected,cursor


def execute(projects,query,*,publication=None):
    catalog=projects.store.registry.catalog;kind=query['query'];name=QUERIES[kind]
    catalog.validate(FILES+name+'Query',query)
    state=projects.read(query['projectId']);p=query['payload']
    if kind=='assets.delete_preview':
        if publication is None:raise ContractError('CAPABILITY_UNAVAILABLE',kind)
        return catalog.validate(FILES+'AssetDeletePreviewResponse',{'contractVersion':1,'projectId':query['projectId'],'changeCursor':state['changeCursor'],
            'impact':publication.deletions.preview(state,p['assetIds'])})
    if p.get('changeCursor') is not None and p['changeCursor']!=state['changeCursor']:
        raise ContractError('SNAPSHOT_CHANGED','素材查询期间工程已变化，请重新读取。')
    nodes={n['id']:n for n in state['nodes']};results={r['id']:r for r in state['resultVersions']}
    from .lifecycle import deletion_map
    deleted=deletion_map(state)
    by_asset={};current={}
    for result in results.values():by_asset.setdefault(result['asset']['assetId'],[]).append(result)
    for node in nodes.values():
        result=results.get(node['currentResultVersionId'])
        if result:current.setdefault(result['asset']['assetId'],[]).append(node)
    def entry(asset):
        origin=asset['provenance']['originNode'];node=nodes.get(origin['nodeId'])
        return {'asset':asset,'origin':{'nodeId':origin['nodeId'],'titleAtCreation':origin['titleAtCreation'],
            'currentTitle':node['title'] if node else None,'state':node_state(node)},
            'currentUseCount':len(current.get(asset['id'],[])),'resultVersionCount':len(by_asset.get(asset['id'],[])),
            'deletion':deleted.get(asset['id']),'cleanupPending':publication.deletions.cleanup_pending(state,asset['id']) if publication else False}
    value={'contractVersion':1,'projectId':query['projectId'],'changeCursor':state['changeCursor']}
    scope=sha256(json.dumps([query['projectId'],kind,p.get('assetId'),p.get('kind'),p.get('search','').strip().casefold(),bool(p.get('includeDeleted'))],ensure_ascii=False).encode()).hexdigest()
    visible_assets=[a for a in state['assets'] if a['id'] not in deleted]
    if kind=='asset.summary':
        counts={}
        for asset in visible_assets:counts[asset['kind']]=counts.get(asset['kind'],0)+1
        covers=sorted((a for a in visible_assets if a['kind'] in {'image','video','motion'}),key=lambda a:({'image':0,'video':1,'motion':2}[a['kind']],a['createdAt'],a['id']))
        value.update(total=len(visible_assets),counts=counts,cover=entry(covers[0]) if covers else None)
    elif kind=='asset.list':
        search=p.get('search','').strip().casefold();rows=[]
        for asset in state['assets']:
            if asset['id'] in deleted and not p.get('includeDeleted'):continue
            if p.get('kind') and asset['kind']!=p['kind']:continue
            row=entry(asset)
            if search and not any(search in str(text or '').casefold() for text in [asset['name'],row['origin']['titleAtCreation'],row['origin']['currentTitle']]):continue
            rows.append(row)
        # Immutable creation time + identity gives a stable order, independent of node selection.
        key=lambda row:row['asset']['createdAt']+'|'+row['asset']['id']
        rows.sort(key=key);items,next_after=page(rows,p,scope,key)
        value.update(items=items,total=len(rows),nextAfter=next_after)
    else:
        asset=next((a for a in state['assets'] if a['id']==p['assetId']),None)
        if asset is None:raise ContractError('ASSET_NOT_FOUND','素材不存在于当前工程。')
        value['assetId']=asset['id']
        if kind=='asset.get':value['entry']=entry(asset)
        else:
            from .usages import index,usage_key
            indexed,_active=index(state,projects.store.registry);rows=indexed[asset['id']];key=usage_key
            rows.sort(key=key);items,next_after=page(rows,p,scope,key)
            value.update(scope='project_dependencies',items=items,total=len(rows),nextAfter=next_after)
    return catalog.validate(FILES+name+'Response',value)

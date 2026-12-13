"""Bounded creative projections of public project/asset queries."""
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .rules import encoded, fingerprint, require


def node_view(node):
    return dict(nodeId=node['id'], title=node['title'], kind=node['kind'], revision=node['revision'],
                locked=node['locked'], resultVersionId=node['currentResultVersionId'],
                selectionRevision=node['selectionRevision'], creationMode=node['binding']['role'])


def asset_view(asset):
    return dict(assetId=asset['id'], kind=asset['kind'], name=asset['name'],
                fingerprint=asset['fingerprint'], metadata=deepcopy(asset['metadata']))


def history_view(result):
    return dict(resultVersionId=result['id'], sequence=result['sequence'], kind=result['kind'],
                assetId=result['asset']['assetId'], createdAt=result['createdAt'])


def cursor_encode(scope, after, change_cursor):
    if after is None:return None
    return urlsafe_b64encode(encoded(dict(scope=fingerprint(scope),after=after,changeCursor=change_cursor)).encode()).decode().rstrip('=')


def cursor_decode(scope, cursor):
    if cursor is None:return {}
    try:
        value=loads(urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
        if set(value)!={'scope','after','changeCursor'} or value['scope']!=fingerprint(scope):raise ValueError()
        if not isinstance(value['changeCursor'],int) or isinstance(value['changeCursor'],bool):raise ValueError()
        return dict(after=value['after'],changeCursor=value['changeCursor'])
    except (ValueError,TypeError,KeyError,UnicodeError,ContractError) as error:
        raise ContractError('AGENT_CURSOR_INVALID','续读位置无效或不属于当前查询。') from error


class ToolReads:
    def __init__(self, queries, assets):
        self.queries, self.assets = queries, assets

    def query(self, project_id, name, payload):
        value=self.queries.execute(dict(contractVersion=1,projectId=project_id,query=name,payload=payload))
        require(value['projectId']==project_id, 'AGENT_RECORD_MISMATCH', '公共查询返回了其他工程。')
        return value

    def snapshot(self, project_id):
        state=self.query(project_id,'project.snapshot',{})['state']
        require(state['project']['id']==project_id,'AGENT_RECORD_MISMATCH','公共快照的工程身份不符。')
        return state

    def node_context(self, project_id, node_id):
        # One public snapshot fixes node selection, result and group evidence
        # together. It is projected locally, never sent whole to the model.
        state=self.snapshot(project_id)
        node=next((n for n in state['nodes'] if n['id']==node_id),None)
        require(node is not None,'NOT_FOUND','节点不存在于当前工程。')
        result=next((r for r in state['resultVersions'] if r['id']==node['currentResultVersionId']),None)
        asset=next((a for a in state['assets'] if result and a['id']==result['asset']['assetId']),None)
        return state,node,result,asset

    def node_basis(self, state, node, asset):
        groups={g['id']:g for g in state['groups']}
        versions=[];group_id=node['presentation']['groupId'];seen=set()
        while group_id:
            require(group_id not in seen and group_id in groups,'GROUP_CYCLE','分组依据无效。')
            seen.add(group_id);group=groups[group_id]
            versions.append(dict(objectType='group',id=group_id,revision=group['revision']))
            group_id=group['parentGroupId']
        return dict(scope='node_current',node=deepcopy(node),asset=asset_view(asset) if asset else None,
                    groupVersions=versions)

    def asset_entry(self, project_id, asset_id, change_cursor=None):
        payload={'assetId':asset_id}
        if change_cursor is not None:payload['changeCursor']=change_cursor
        value=self.query(project_id,'asset.get',payload)
        require(value['entry']['asset']['id']==asset_id,'AGENT_RECORD_MISMATCH','素材查询身份不符。')
        require(value['entry']['deletion'] is None,'ASSET_DELETED','素材已删除。')
        return value

    def text(self, project_id, asset):
        if asset['kind']!='text':return None
        content=self.assets.open_content(project_id,asset['id'])
        try:
            require(content.size<=1024*1024,'TEXT_TOO_LARGE','素材正文超过 1 MiB 读取上限。')
            require(content.fingerprint==asset['fingerprint'],'ASSET_FILE_CORRUPT','素材内容与固定指纹不符。')
            raw=content.handle.read(1024*1024+1)
            require(len(raw)<=1024*1024,'TEXT_TOO_LARGE','素材正文超过读取上限。')
            require('sha256:'+sha256(raw).hexdigest()==asset['fingerprint'],
                    'ASSET_FILE_CORRUPT','读取的正文与固定素材指纹不符。')
            try:return raw.decode('utf-8-sig')
            except UnicodeError as error:raise ContractError('INVALID_MEDIA','文本素材不是有效的 UTF-8 内容。') from error
        finally:content.close()

    @staticmethod
    def text_page(text, fmt, offset, limit):
        if text is None:return None
        require(offset<=len(text),'AGENT_CURSOR_INVALID','正文读取位置超过文本长度。')
        end=min(len(text),offset+limit)
        return dict(text=text[offset:end],format=fmt,offset=offset,totalCharacters=len(text),
                    nextOffset=end if end<len(text) else None)

    def overview(self, project_id, _args, _limit):
        state=self.snapshot(project_id)
        data=dict(projectId=project_id,name=state['project']['name'],changeCursor=state['changeCursor'],
                  nodeCount=len(state['nodes']),counts=dict(Counter(n['kind'] for n in state['nodes'])),
                  assetCount=len(state['assets'])-len(state.get('assetDeletions',[])),
                  activeJobCount=sum(j['status'] in {'queued','running'} for j in state['jobs']))
        basis=dict(scope='project_overview',changeCursor=state['changeCursor'])
        return data,basis,[],[]

    def search(self, project_id, args, limit, *, assets=False):
        query='asset.list' if assets else 'node.search'
        scope=[project_id,query,args.get('search',''),args.get('kind')]
        payload={k:args[k] for k in ['search','kind'] if k in args}
        payload.update(cursor_decode(scope,args.get('cursor')),limit=min(args.get('limit',10),limit))
        value=self.query(project_id,query,payload)
        items=[asset_view(row['asset']) if assets else node_view(row['node']) for row in value['items']]
        return dict(items=items,total=value['total'],nextCursor=cursor_encode(scope,value['nextAfter'],value['changeCursor']),
                    changeCursor=value['changeCursor']),None,[],[]

    def read_node(self, project_id, args, limit):
        state,node,result,asset=self.node_context(project_id,args['nodeId'])
        if asset:self.asset_entry(project_id,asset['id'],state['changeCursor'])
        body=self.text(project_id,asset) if asset else None
        page=self.text_page(body,asset['metadata'].get('format','plain') if asset else 'plain',
                            args.get('offset',0),min(args.get('limit',2048),limit))
        data=dict(node=node_view(node),asset=asset_view(asset) if asset else None,content=page,changeCursor=state['changeCursor'])
        return data,self.node_basis(state,node,asset),[dict(objectType='node',id=node['id'],revision=node['revision'])], [
            dict(nodeId=node['id'],resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'])]

    def history(self, project_id, args, limit):
        if args['mode']=='list':
            scope=[project_id,'node.results',args['nodeId']]
            payload=dict(nodeId=args['nodeId'],limit=min(args.get('limit',10),limit),**cursor_decode(scope,args.get('cursor')))
            value=self.query(project_id,'node.results',payload)
            return dict(mode='list',nodeId=args['nodeId'],items=[history_view(r) for r in value['results']],
                nextCursor=cursor_encode(scope,value['nextAfter'],value['changeCursor']),changeCursor=value['changeCursor']),None,[],[]
        value=self.query(project_id,'node.result_detail',dict(nodeId=args['nodeId'],resultVersionId=args['resultVersionId']))
        require(value['nodeId']==args['nodeId'] and value['result']['id']==args['resultVersionId'],
                'AGENT_RECORD_MISMATCH','历史版本身份不符。')
        asset=value['asset'];snapshot=value['snapshot'];source={'kind':value['result']['kind'],'evidenceState':value['evidenceState']}
        if snapshot:
            config=snapshot['configuration']
            source['configurationType']=config['type']
            spec=config.get('spec',{})
            if config['type']=='generation':
                source.update(modelName=config['model']['modelId'],
                    modelConfigId=(spec.get('modelBinding') or {}).get('modelConfigId'),
                    parameterSchemaKey=spec.get('parameterSchemaKey'),parameters=deepcopy(spec.get('parameters',{})))
            elif config['type']=='media_edit':
                source['operation']=deepcopy(config['operation'])
            prompt=''.join(p['text'] if p['type']=='text' else f'【动效库:{p["libraryId"]}:v{p["version"]}】' if p['type']=='motion_library' else '【参考:'+p['referenceId']+'】' for p in spec.get('promptParts',[]))
            source['prompt']=self.text_page(prompt,'plain',args.get('sourceOffset',0),min(args.get('limit',2048),limit))
            inputs=value['historicalInputs'];offset=args.get('inputOffset',0)
            require(offset<=len(inputs),'AGENT_CURSOR_INVALID','历史参考读取位置无效。')
            source['inputs']=[dict(nodeId=i['sourceNodeId'],title=i['sourceTitle'],resultVersionId=i['resultVersionId'],
                assetId=i['asset']['id'] if i['asset'] else None,role=i['role']) for i in inputs[offset:offset+min(8,limit)]]
            end=offset+len(source['inputs']);source['nextInputOffset']=end if end<len(inputs) else None
        body=self.text(project_id,asset) if value['assetStatus']=='available' else None
        data=dict(mode='detail',nodeId=args['nodeId'],result=history_view(value['result']),asset=asset_view(asset),
            assetStatus=value['assetStatus'],content=self.text_page(body,asset['metadata'].get('format','plain'),
            args.get('offset',0),min(args.get('limit',2048),limit)),source=source,changeCursor=value['changeCursor'])
        return data,dict(scope='node_history',nodeId=args['nodeId'],resultVersionId=args['resultVersionId']),[],[]

    def read_asset(self, project_id, args, limit):
        value=self.asset_entry(project_id,args['assetId']);entry=value['entry'];asset=entry['asset']
        scope=[project_id,'asset.usages',asset['id']]
        payload=dict(assetId=asset['id'],limit=min(5,limit),**cursor_decode(scope,args.get('usageCursor')))
        payload.setdefault('changeCursor',value['changeCursor'])
        uses=self.query(project_id,'asset.usages',payload)
        body=self.text(project_id,asset)
        data=dict(asset=asset_view(asset),origin=entry['origin'],currentUseCount=entry['currentUseCount'],
            resultVersionCount=entry['resultVersionCount'],usages=uses['items'],
            nextUsageCursor=cursor_encode(scope,uses['nextAfter'],uses['changeCursor']),
            content=self.text_page(body,asset['metadata'].get('format','plain'),args.get('offset',0),min(args.get('limit',2048),limit)),
            changeCursor=value['changeCursor'])
        return data,dict(scope='asset_read',assetId=asset['id'],fingerprint=asset['fingerprint']),[],[]

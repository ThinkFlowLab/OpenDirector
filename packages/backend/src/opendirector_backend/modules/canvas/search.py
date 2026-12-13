"""Current visible nodes and their adopted content, from one read-only observation."""
from base64 import urlsafe_b64decode,urlsafe_b64encode
from hashlib import sha256
import json
from opendirector_contracts import ContractError


def search(state,p):
    if p.get('changeCursor') is not None and p['changeCursor']!=state['changeCursor']:
        raise ContractError('SNAPSHOT_CHANGED','搜索期间工程已变化，请重新读取。')
    term=p.get('search','').strip().casefold()
    matching=[n for n in state['nodes'] if n['presentation']['visible'] and (not term or term in n['title'].casefold())]
    counts={}
    for node in matching:counts[node['kind']]=counts.get(node['kind'],0)+1
    nodes=[n for n in matching if not p.get('kind') or n['kind']==p['kind']]
    key=lambda n:n['createdAt']+'|'+n['id']
    nodes.sort(key=key);total=len(nodes)
    scope=sha256(json.dumps([state['project']['id'],term,p.get('kind')],ensure_ascii=False).encode()).hexdigest()
    if p.get('after'):
        if p.get('changeCursor') is None:raise ContractError('INVALID_ARGUMENT','搜索分页必须携带观察游标。')
        try:
            cursor=json.loads(urlsafe_b64decode(p['after']+'='*(-len(p['after'])%4)))
            if set(cursor)!={'scope','key'} or cursor['scope']!=scope or not isinstance(cursor['key'],str):raise ValueError()
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError) as error:
            raise ContractError('INVALID_ARGUMENT','搜索分页位置无效或不属于本次筛选。') from error
        nodes=[n for n in nodes if key(n)>cursor['key']]
    limit=p.get('limit',50);selected=nodes[:limit]
    after=urlsafe_b64encode(json.dumps({'scope':scope,'key':key(selected[-1])},separators=(',',':')).encode()).decode().rstrip('=') if len(nodes)>limit else None
    results={r['id']:r for r in state['resultVersions']};assets={a['id']:a for a in state['assets']}
    items=[]
    for node in selected:
        result=results.get(node['currentResultVersionId'])
        asset=assets.get(result['asset']['assetId']) if result else None
        items.append({'node':node,'asset':asset})
    return {'items':items,'counts':counts,'total':total,'nextAfter':after}

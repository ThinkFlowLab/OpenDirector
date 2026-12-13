from .test_timeline_commands import runtime,make,get,assert_ok,source
from .test_node_content import request,version


def test_generic_and_connected_creation_share_atomic_timeline_factory(runtime):
    r=runtime;pid=r.projects.create('时间线创建入口')['id']
    catalog=r.capabilities.describe();profile=next(n for n in catalog['nodeTypes'] if n['definition']['kind']=='timeline')
    assert profile['availability']['available'] and profile['definition']['createCommand']=='timeline.create'
    receipt=r.commands.submit(request(pid,'node.create',{'kind':'timeline','position':{'x':123,'y':456}}));assert_ok(receipt)
    q=get(r,pid,receipt['location']['nodeId']);assert q['node']['presentation']['x']==123
    assert q['document']['data']['visualTrack']['clips']==[] and q['subtitle']['data']['cues']==[]
    n=source(r,pid)
    receipt=r.commands.submit(request(pid,'node.create_connected',{'kind':'timeline','direction':'downstream','anchorNodeId':n['id'],'position':{'x':900,'y':456}},[version(n)]));assert_ok(receipt)
    linked=get(r,pid,receipt['location']['nodeId']);assert linked['subtitle']['data']['cues'][0]['source']['nodeId']==n['id']
    before=r.projects.read(pid)
    empty=r.commands.submit(request(pid,'node.create_connected',{'kind':'text','direction':'upstream','anchorNodeId':linked['nodeId'],'position':{'x':0,'y':0}},[version(linked['node'])]))
    assert empty['outcome']=='rejected'
    assert len(r.projects.read(pid)['nodes'])==len(before['nodes'])


def test_timeline_is_terminal_and_downstream_candidates_require_ready_source(runtime):
    r=runtime;pid=r.projects.create('时间线候选')['id'];nid=make(r,pid)
    n=source(r,pid)
    q=lambda anchor,direction:r.queries.execute({'contractVersion':1,'projectId':pid,'query':'reference.candidates','payload':{'anchorNodeId':anchor,'direction':direction}})
    assert next(c for c in q(n['id'],'downstream')['typeCandidates'] if c['kind']=='timeline')['allowed']
    assert not any(c['allowed'] for c in q(nid,'downstream')['typeCandidates'])
    assert not any(c['allowed'] for c in q(nid,'upstream')['typeCandidates'])
    assert next(c for c in q(nid,'upstream')['nodeCandidates'] if c['nodeId']==n['id'])['allowed']

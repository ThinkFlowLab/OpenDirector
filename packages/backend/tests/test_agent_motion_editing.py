"""7C: one public working document, frozen edits and one final publication."""
from copy import deepcopy
from .test_motion import runtime,new_node,sample,edit,working_edit,query,submit
from .test_agent_generation import agent,ok,invoke
from .test_agent_tools import records,pending
from opendirector_backend.modules.motion.program import FRAME
from opendirector_backend.modules.assistant.recovery import Reconciler


def fixture(r,*,text=False):
    bundle=sample()
    if text:bundle['source']=bundle['source'].rsplit('}',1)[0]+' api.text("card",10,30,24,"标题","#ffffff"); }'
    pid,nid=new_node(r);first=edit(r,pid,nid,dict(key='save',bundle=bundle))['location']['resultVersionId']
    return agent(r,pid),nid,first


def change(h,nid,operation,section='layers'):
    read=ok(h,'motion_get',dict(nodeId=nid,scope='working',section=section))
    return ok(h,'motion_edit',dict(nodeId=nid,basisRef=read['basisRef'],operation=operation))


def test_multiple_work_edits_publish_once_and_preserve_history(runtime):
    h,nid,first=fixture(runtime);pid=h['pid']
    out=change(h,nid,dict(key='transform',layerId='card',pose=dict(x=70,y=30,scale=.8,rotation=12)))
    assert out['data']['dirty'] and not out['data']['published'] and out['data']['workingRevision']
    change(h,nid,dict(key='trim',layerId='card',startSeconds=1,sourceInSeconds=.5,sourceOutSeconds=6))
    assert len(runtime.projects.read(pid)['resultVersions'])==1
    formal=ok(h,'motion_get',dict(nodeId=nid));assert formal['data']['items'][0]['pose']==sample()['scene']['layers'][0]['pose']
    published=change(h,nid,dict(key='publish'))
    assert published['data']['published'] and not published['data']['dirty'],published
    assert len(runtime.projects.read(pid)['resultVersions'])==2
    row=query(runtime,pid,'motion.get',nodeId=nid)['bundle']['scene']['layers'][0]
    assert row['pose']['rotation']==12 and row['start']==30*FRAME
    noop=change(h,nid,dict(key='publish'));assert noop['data']['noChange'] and not noop['data']['published']
    assert len(runtime.projects.read(pid)['resultVersions'])==2 and first!=published['data']['resultVersionId']


def test_motion_edit_requires_working_and_read_layer_and_rejects_stale(runtime):
    h,nid,_=fixture(runtime);pid=h['pid']
    formal=ok(h,'motion_get',dict(nodeId=nid));node=ok(h,'node_read',dict(nodeId=nid))
    op=dict(key='move',layerId='card',startSeconds=1)
    assert invoke(h,'motion_edit',dict(nodeId=nid,basisRef=node['basisRef'],operation=op))['error']['code']=='AGENT_BASIS_INVALID'
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working'))
    assert invoke(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation={**op,'layerId':'unread'}))['error']['code']=='AGENT_BASIS_INVALID'
    working_edit(runtime,pid,nid,dict(key='transform',layerId='card',pose=dict(x=90,y=20,scale=1,rotation=0)))
    before=deepcopy(runtime.projects.read(pid))
    assert invoke(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=op))['status']=='rejected'
    assert runtime.projects.read(pid)==before


def test_motion_work_local_undo_redo_and_discard_do_not_publish(runtime):
    h,nid,_=fixture(runtime);pid=h['pid']
    change(h,nid,dict(key='move',layerId='card',startSeconds=1))
    change(h,nid,dict(key='undo'));assert not query(runtime,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']
    change(h,nid,dict(key='redo'));assert query(runtime,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']
    change(h,nid,dict(key='discard'));assert not query(runtime,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']
    assert len(runtime.projects.read(pid)['resultVersions'])==1


def test_content_fields_use_checked_projection_and_atomic_public_patch(runtime):
    h,nid,_=fixture(runtime,text=True);pid=h['pid']
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working',section='content'))
    item=next(v for v in base['data']['items'] if any(f['kind']=='text' for f in v['fields']))
    field=next(f for f in item['fields'] if f['kind']=='text')
    op=dict(key='content',itemId=item['id'],path=field['path'],value='新标题')
    result=ok(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=op));assert result['data']['dirty']
    assert '新标题' in query(runtime,pid,'motion.get',nodeId=nid,scope='working')['bundle']['source']
    assert '新标题' not in query(runtime,pid,'motion.get',nodeId=nid)['bundle']['source']
    current=ok(h,'motion_get',dict(nodeId=nid,scope='working',section='content'))
    assert invoke(h,'motion_edit',dict(nodeId=nid,basisRef=current['basisRef'],operation={**op,'path':[999]}))['error']['code']=='AGENT_BASIS_INVALID'
    number=next((v,f) for v in current['data']['items'] for f in v['fields'] if f['kind']=='number')
    invalid=dict(key='content',itemId=number[0]['id'],path=number[1]['path'],value=True)
    assert invoke(h,'motion_edit',dict(nodeId=nid,basisRef=current['basisRef'],operation=invalid))['error']['code']=='INVALID_ARGUMENT'
    change(h,nid,dict(key='publish'));assert len(runtime.projects.read(pid)['resultVersions'])==2


def test_lost_motion_edit_receipt_reconciles_original_without_second_version(runtime,monkeypatch):
    h,nid,_=fixture(runtime);pid=h['pid'];rid=h['run']['runId']
    change(h,nid,dict(key='move',layerId='card',startSeconds=1))
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working'));original=h['bridge'].commands.submit
    def lost(*args,**kwargs):original(*args,**kwargs);raise OSError('lost response')
    monkeypatch.setattr(h['bridge'].commands,'submit',lost)
    out=invoke(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='publish')))
    assert out['status']=='unknown' and len(runtime.projects.read(pid)['resultVersions'])==2
    current=h['s'].query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=rid)))['run']
    h['s'].transition(pid,rid,'interrupted',expected_revision=current['revision'],reason='controlled')
    Reconciler(h['s'],h['bridge']).reconcile(pid,rid)
    settled=records(h,'tool_call')[-1];assert settled['status']=='succeeded' and settled['result']['data']['published']
    assert len(runtime.projects.read(pid)['resultVersions'])==2


def test_content_same_value_is_nochange_and_late_read_failure_keeps_committed_success(runtime,monkeypatch):
    h,nid,_=fixture(runtime);pid=h['pid']
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working',section='content'))
    item=base['data']['items'][0];field=item['fields'][0]
    result=ok(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='content',itemId=item['id'],path=field['path'],value=field['value'])))
    assert result['data']['noChange'] and not result['data']['dirty']
    base=ok(h,'motion_get',dict(nodeId=nid,scope='working'))
    original=h['bridge'].motion.query
    def unavailable(pid,key,payload):
        if key=='motion.get' and payload.get('includeBundle') is False:raise OSError('post-commit observation unavailable')
        return original(pid,key,payload)
    monkeypatch.setattr(h['bridge'].motion,'query',unavailable)
    result=ok(h,'motion_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='move',layerId='card',startSeconds=1)))
    assert result['data']['dirty'] is None and result['data']['workingRevision'] is None
    assert query(runtime,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']


def test_explicit_fixed_motion_reference_cannot_silently_follow_external_selection(runtime):
    h,nid,first=fixture(runtime);pid=h['pid'];rid=h['run']['runId']
    h['s'].save_basis(pid,rid,object_versions=[],selections=[],snapshot=dict(scope='input_reference',nodeId=nid,resultVersionId=first))
    edit(runtime,pid,nid,dict(key='transform',layerId='card',pose=dict(x=55,y=20,scale=1,rotation=0)))
    assert invoke(h,'motion_get',dict(nodeId=nid,scope='working'))['error']['code']=='AGENT_REFERENCE_CHANGED'
    assert ok(h,'motion_get',dict(nodeId=nid,resultVersionId=first))['data']['resultVersionId']==first


def test_publishing_an_explicit_undo_to_empty_reports_the_formal_selection_change(runtime):
    h,nid,_=fixture(runtime);pid=h['pid']
    change(h,nid,dict(key='undo'))
    work=query(runtime,pid,'motion.get',nodeId=nid,scope='working');assert work['bundle'] is None and work['working']['dirty']
    out=change(h,nid,dict(key='publish'));assert out['data']['published'] and out['data']['resultVersionId'] is None
    assert not out['data']['dirty'] and not out['data']['noChange']
    formal=query(runtime,pid,'motion.get',nodeId=nid);assert formal['resultVersionId'] is None
    assert len(runtime.projects.read(pid)['resultVersions'])==1

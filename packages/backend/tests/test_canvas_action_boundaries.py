"""Atomic prompt/reference changes through public commands, including UTF-16 carets."""
from copy import deepcopy
from uuid import uuid4

import pytest
from .test_canvas_history import runtime,history,recover,get
from .test_canvas_commands import request,version,create_project,create_node,query


def config(r,pid,nid):return query(r,pid,'generation.get',{'nodeId':nid})
def save(r,pid,nid,parts,**extra):
    base=config(r,pid,nid)
    return r.commands.submit(request(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':parts,'modelBinding':None,'parameterSchemaKey':None,'parameters':{},**extra},base['expectedVersions']))


@pytest.mark.parametrize('direction',['upstream','downstream'])
@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_connected_creation_includes_prompt_in_the_same_action(runtime,direction,kind):
    r=runtime;pid=create_project(r);anchor,_,_=create_node(r,pid,'text')
    out=r.commands.submit(request(pid,'node.create_connected',{'anchorNodeId':anchor['id'],'direction':direction,
        'kind':kind,'position':{'x':500,'y':20}},[version(anchor)] if direction=='upstream' else []))
    assert out['outcome']=='applied',out
    state=r.projects.read(pid);target=anchor['id'] if direction=='upstream' else out['location']['nodeId']
    saved=deepcopy(config(r,pid,target)['spec']);ref=state['references'][0]
    assert saved['promptParts']==[{'type':'reference','referenceId':ref['id']}]
    assert len(history(r,pid)['items'])==2
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert len(r.projects.read(pid)['nodes'])==1 and not r.projects.read(pid)['references']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    restored=config(r,pid,target)['spec']
    assert restored['id']==saved['id'] and restored['promptParts']==saved['promptParts']
    assert len(history(r,pid)['items'])==4


def test_reference_insertion_replaces_utf16_selection_and_recovers_exact_parts(runtime):
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'image');target,_,_=create_node(r,pid,'text')
    original=[{'type':'text','text':'前🙂@后'}];assert save(r,pid,target['id'],original)['outcome']=='applied'
    base=config(r,pid,target['id'])
    command=request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],'role':'reference',
        'promptInsertion':{'start':3,'end':4,'expectedParts':original}},base['expectedVersions'])
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    current=config(r,pid,target['id']);rid=current['references'][0]['id']
    expected=[{'type':'text','text':'前🙂'},{'type':'reference','referenceId':rid},{'type':'text','text':'后'}]
    assert current['spec']['promptParts']==expected and r.commands.submit(command)==out
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert config(r,pid,target['id'])['spec']['promptParts']==original and not r.projects.read(pid)['references']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    assert config(r,pid,target['id'])['spec']['promptParts']==expected


@pytest.mark.parametrize('insertion,code',[
    ({'start':0,'end':0,'expectedParts':[]},'PROMPT_CHANGED'),
    ({'start':1,'end':1,'expectedParts':[{'type':'text','text':'🙂@'}]},'INVALID_ARGUMENT'),
    ({'start':4,'end':4,'expectedParts':[{'type':'text','text':'🙂@'}]},'INVALID_ARGUMENT')])
def test_invalid_prompt_insertion_does_not_partially_add_the_reference(runtime,insertion,code):
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'image');target,_,_=create_node(r,pid,'text')
    assert save(r,pid,target['id'],[{'type':'text','text':'🙂@'}])['outcome']=='applied'
    base=config(r,pid,target['id']);before=r.projects.read(pid)
    out=r.commands.submit(request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],'role':'reference',
        'promptInsertion':insertion},base['expectedVersions']))
    assert out['error']['code']==code,out
    assert r.projects.read(pid)==before


def test_remove_undo_preserves_repeated_reference_positions_and_text(runtime):
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'image');target,_,_=create_node(r,pid,'text')
    assert r.commands.submit(request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],'role':'reference'},[version(target)]))['outcome']=='applied'
    base=config(r,pid,target['id']);ref=base['references'][0];token={'type':'reference','referenceId':ref['id']}
    original=[{'type':'text','text':'前'},token,{'type':'text','text':'中'},token,{'type':'text','text':'后'}]
    assert save(r,pid,target['id'],original)['outcome']=='applied'
    base=config(r,pid,target['id'])
    out=r.commands.submit(request(pid,'reference.remove',{'referenceId':ref['id']},[*base['expectedVersions'],version(ref,'reference')]))
    assert out['outcome']=='applied',out
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert config(r,pid,target['id'])['spec']['promptParts']==original


def test_reference_parameter_adjustment_is_part_of_removal_and_undo(runtime):
    from opendirector_backend.modules.models.video_generation import DEFAULTS,SCHEMA_KEY
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'image');target,_,_=create_node(r,pid,'video')
    saved=r.models.mutate({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],
        'config':{'id':None,'kind':'video','providerId':'minimax','modelName':'MiniMax-H3','keyAction':'replace','apiKey':'isolated-test-placeholder'},'testToken':None})
    model=saved['catalog']['models'][0]
    assert r.commands.submit(request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],'role':'reference'},[version(target)]))['outcome']=='applied'
    base=config(r,pid,target['id']);ref=base['references'][0]
    assert save(r,pid,target['id'],base['spec']['promptParts'],modelBinding={'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.video'},
        parameterSchemaKey=SCHEMA_KEY,parameters={**DEFAULTS,'ratio':'adaptive'})['outcome']=='applied'
    base=config(r,pid,target['id'])
    out=r.commands.submit(request(pid,'reference.remove',{'referenceId':ref['id']},[*base['expectedVersions'],version(ref,'reference')]))
    assert out['outcome']=='applied',out
    assert config(r,pid,target['id'])['spec']['parameters']['ratio']=='16:9'
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert config(r,pid,target['id'])['spec']['parameters']['ratio']=='adaptive'


def test_status_query_is_readonly_and_contains_only_next_actions(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image');before=r.projects.read(pid)
    value=query(r,pid,'history.status',{})
    assert set(value)=={'contractVersion','projectId','revision','undo','redo'}
    assert value['undo']['nodeIds']==[n['id']] and n['title'] in value['undo']['summary']
    assert value['redo']['nodeIds']==[] and r.projects.read(pid)==before


def test_status_summary_includes_both_nodes_and_groups_in_a_layout(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    out=r.commands.submit(request(pid,'group.create',{'title':'分组','position':{'x':30,'y':40},'parentGroupId':None}))
    assert out['outcome']=='applied',out
    group=r.projects.read(pid)['groups'][0]
    out=r.commands.submit(request(pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':200,'y':20}],
        'groups':[{'groupId':group['id'],'x':80,'y':40}],
        'groupContexts':[{'groupId':group['id'],'nodeIds':[],'childGroupIds':[]}]},[version(n),version(group,'group')]))
    assert out['outcome']=='applied',out
    assert query(r,pid,'history.status',{})['undo']['summary']=='调整布局 · 1 个节点、1 个分组'

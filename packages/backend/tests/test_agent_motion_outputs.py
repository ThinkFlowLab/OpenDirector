"""7D: original-size outputs, formal plan guards and durable task recovery."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from .test_motion import runtime,new_node,edit,sample,query,working_edit
from .test_motion_stage4_admission import enabled
from .test_motion_stage4_outputs import output_runtime,make,wait
from .test_agent_generation import agent,ok,invoke
from .test_agent_tools import records,pending
from opendirector_backend.modules.assistant.recovery import Reconciler


def configured(r):
    enabled(r);pid,nid=new_node(r);rid=edit(r,pid,nid,dict(key='save',bundle=sample()))['location']['resultVersionId']
    return agent(r,pid),nid,rid


def test_motion_plan_normalizes_real_frame_bounds_and_rejects_cross_delivery(runtime):
    h,nid,_=configured(runtime);pid=h['pid']
    p=ok(h,'motion_plan',dict(nodeId=nid,delivery='image_node',frames=['last',0,'last',.05,7.999]))
    assert p['data']['frames']==[239,0,239,2,239] and p['data']['width']==1280
    out=invoke(h,'motion_render',dict(nodeId=nid,basisRef=p['basisRef'],wait=False));assert out['error']['code']=='AGENT_BASIS_INVALID'
    assert invoke(h,'motion_plan',dict(nodeId=nid,delivery='image_node',frames=[8]))['error']['code']=='MOTION_FRAME_RANGE'
    assert invoke(h,'motion_plan',dict(nodeId=nid,delivery='video_node',frames=['first']))['error']['code']=='INVALID_ARGUMENT'
    assert not runtime.projects.read(pid)['jobs']


def test_dirty_draft_and_stale_plan_cannot_silently_export_old_content(runtime):
    h,nid,rid=configured(runtime);pid=h['pid'];plan=ok(h,'motion_plan',dict(nodeId=nid))
    working_edit(runtime,pid,nid,dict(key='move',layerId='card',start=35280000))
    stale=invoke(h,'motion_render',dict(nodeId=nid,basisRef=plan['basisRef'],wait=False));assert stale['error']['code']=='VERSION_CONFLICT'
    dirty=ok(h,'motion_plan',dict(nodeId=nid));assert not dirty['data']['canRender'] and dirty['data']['reason']=='MOTION_PUBLISH_REQUIRED' and dirty['basisRef'] is None
    explicit=ok(h,'motion_plan',dict(nodeId=nid,resultVersionId=rid));assert explicit['data']['canRender'] and explicit['basisRef']
    assert not runtime.projects.read(pid)['jobs']


def test_video_admission_creates_existing_placeholder_and_replay_charges_once(runtime):
    h,nid,rid=configured(runtime);pid=h['pid'];p=ok(h,'motion_plan',dict(nodeId=nid))
    out=ok(h,'motion_render',dict(nodeId=nid,basisRef=p['basisRef'],wait=False))
    state=runtime.projects.read(pid);job=state['jobs'][0];created=next(n for n in state['nodes'] if n['id']==job['outputNodeId'])
    assert created['kind']=='video' and created['currentResultVersionId'] is None and created['binding']['role']=='empty'
    cfg=state['inputSnapshots'][0]['configuration'];assert cfg['background']=='#000000' and cfg['output']['delivery']=='video_node' and cfg['output']['width']==1280
    assert out['location'] is None and out['data']['jobId']==job['id'] and not out['data']['waitingRequested']
    assert runtime.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=h['run']['runId'])))['run']['usage']['jobs']==1
    call=records(h,'tool_call')[-1];assert h['bridge'].execute(pid,h['run']['runId'],call['id'])==out
    assert len(runtime.projects.read(pid)['jobs'])==1 and len(runtime.projects.read(pid)['nodes'])==2


def test_real_motion_frames_wait_and_use_independent_owners_in_requested_order(output_runtime):
    r,_=output_runtime;pid,nid,rid=make(r);h=agent(r,pid);r.jobs.start()
    plan=ok(h,'motion_plan',dict(nodeId=nid,delivery='image_node',frames=['last','first','last']))
    out=ok(h,'motion_extract_frame',dict(nodeId=nid,basisRef=plan['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    task=out['data']['waitResult']['tasks'][0];assert len(task['outputs'])==3
    state=r.projects.read(pid);assert len(state['nodes'])==4 and len(state['jobs'])==1
    assert all(o['nodeId']!=nid and o['kind']=='image' for o in task['outputs'])
    assert out['location']['nodeId']==task['outputs'][0]['nodeId'] and out['location']['nodeId']!=nid
    assert query(r,pid,'motion.get',nodeId=nid)['resultVersionId']==rid
    assert len(records(h,'job_wait'))==len(records(h,'job_link'))==1 and not records(h,'job_link')[0]['waiting']
    cfg=state['inputSnapshots'][0]['configuration']['output'];assert cfg['frames']==[239,0,239] and (cfg['width'],cfg['height'])==(1280,720)


def test_lost_output_receipt_reconciles_and_resumes_same_job(runtime,monkeypatch):
    h,nid,_=configured(runtime);pid=h['pid'];rid=h['run']['runId'];p=ok(h,'motion_plan',dict(nodeId=nid));original=h['bridge'].commands.submit
    def lost(*args,**kwargs):original(*args,**kwargs);raise OSError('lost original receipt')
    monkeypatch.setattr(h['bridge'].commands,'submit',lost)
    out=invoke(h,'motion_render',dict(nodeId=nid,basisRef=p['basisRef'],wait=False));assert out['status']=='unknown'
    run=runtime.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=rid)))['run']
    h['s'].transition(pid,rid,'interrupted',expected_revision=run['revision'],reason='controlled')
    Reconciler(h['s'],h['bridge']).reconcile(pid,rid)
    result=records(h,'tool_call')[-1];assert result['status']=='succeeded'
    assert len(runtime.projects.read(pid)['jobs'])==1 and len(runtime.projects.read(pid)['nodes'])==2
    assert len(records(h,'job_link'))==1 and result['result']['data']['jobId']==runtime.projects.read(pid)['jobs'][0]['id']


def test_real_independent_mp4_wait_returns_output_owner_and_black_original_size(output_runtime):
    import json
    r,_=output_runtime;pid,nid,rid=make(r);h=agent(r,pid);r.jobs.start();plan=ok(h,'motion_plan',dict(nodeId=nid))
    out=ok(h,'motion_render',dict(nodeId=nid,basisRef=plan['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    task=out['data']['waitResult']['tasks'][0];assert task['kind']=='motion_render' and len(task['outputs'])==1
    owner=task['outputs'][0]['nodeId'];assert owner!=nid and out['location']['nodeId']==owner
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==out['location']['resultVersionId'])
    assert result['nodeId']==owner and result['sourceResultVersionId']==rid
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId']);assert (asset['metadata']['width'],asset['metadata']['height'])==(1280,720)
    path=r.projects.store.directory(pid)/'assets'/asset['id']
    probe=r.processes.run(['ffprobe','-v','error','-count_frames','-show_entries','stream=codec_name,nb_read_frames','-of','json',str(path)],30)
    assert json.loads(probe.stdout)['streams']==[dict(codec_name='h264',nb_read_frames='240')]
    assert state['inputSnapshots'][0]['configuration']['background']=='#000000'
    assert not any(j.get('delivery',{}).get('target')=='download' for j in state['jobs'])


def test_stop_assistant_wait_keeps_accepted_output_job_and_placeholder(runtime):
    from time import monotonic,sleep
    h,nid,_=configured(runtime);pid=h['pid'];rid=h['run']['runId'];plan=ok(h,'motion_plan',dict(nodeId=nid))
    call=pending(h,'motion_render',dict(nodeId=nid,basisRef=plan['basisRef']))
    with ThreadPoolExecutor() as pool:
        future=pool.submit(h['bridge'].execute,pid,rid,call['id']);until=monotonic()+5
        while not records(h,'job_wait') and monotonic()<until:sleep(.02)
        assert records(h,'job_wait');h['s'].request_stop(pid,rid);out=future.result(timeout=4)
    assert out['status']=='succeeded' and out['data']['waitResult']['outcome']=='stopped'
    state=runtime.projects.read(pid);assert len(state['jobs'])==1 and len(state['nodes'])==2
    assert not state['jobs'][0]['cancelRequested'] and state['jobs'][0]['status']=='queued'
    assert not records(h,'job_link')[0]['waiting']


def test_motion_job_budget_is_reserved_before_second_output_admission(runtime):
    from .test_agent_tools import start
    from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
    h,nid,_=configured(runtime);pid=h['pid'];old=h['run'];h['s'].finish(pid,old['runId'],status='succeeded',completion='complete',summary='setup')
    start(h,budget={**DEFAULT_BUDGET,'jobs':1})
    p=ok(h,'motion_plan',dict(nodeId=nid));ok(h,'motion_render',dict(nodeId=nid,basisRef=p['basisRef'],wait=False))
    p=ok(h,'motion_plan',dict(nodeId=nid));out=invoke(h,'motion_render',dict(nodeId=nid,basisRef=p['basisRef'],wait=False))
    assert out['error']['code']=='AGENT_BUDGET_EXHAUSTED'
    assert len(runtime.projects.read(pid)['jobs'])==1 and len(runtime.projects.read(pid)['nodes'])==2


def test_independent_outputs_keep_preplanned_bases_when_source_is_unchanged(runtime):
    h,nid,_=configured(runtime);pid=h['pid']
    before=deepcopy(runtime.projects.read(pid))
    image=ok(h,'motion_plan',dict(nodeId=nid,delivery='image_node',frames=['first']))
    video=ok(h,'motion_plan',dict(nodeId=nid))
    extracted=ok(h,'motion_extract_frame',dict(nodeId=nid,basisRef=image['basisRef'],wait=False))
    rendered=ok(h,'motion_render',dict(nodeId=nid,basisRef=video['basisRef'],wait=False))
    state=runtime.projects.read(pid)
    assert len(state['jobs'])==2 and extracted['data']['jobId']!=rendered['data']['jobId']
    assert all(job['targetNodeId']==nid for job in state['jobs'])
    assert next(n for n in state['nodes'] if n['id']==nid)==before['nodes'][0]
    assert state['editorDocuments']==before['editorDocuments']

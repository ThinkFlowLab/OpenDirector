"""Both runtime compositions share standalone video and temporary file delivery."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import pytest
from opendirector_contracts import ContractError
from .test_motion import runtime
from .test_timeline_commands import make,get,edit,assert_ok
from .test_node_content import request,version,current
from .test_text_generation import imported
from .test_generation_access import wait
from tests.e2e.test_node_content import png


def prepare(r):
    pid=r.projects.create('时间线输出交付验收')['id'];nid=make(r,pid)
    n=imported(r,pid,'image',png(160,90),'timeline.png');n=current(r,pid,n['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    r.jobs.start()
    return pid,nid


def submit(r,pid,nid,delivery):
    command=request(pid,'timeline.render',dict(nodeId=nid,delivery=delivery),get(r,pid,nid)['expectedVersions'])
    receipt=r.commands.submit(command);assert receipt['outcome']=='accepted',receipt
    return command,receipt


def finish(r,pid,receipt):
    task=wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status'] in {'succeeded','failed','interrupted'})['task']['job']
    assert task['status']=='succeeded',task
    return task


def test_export_creates_placeholder_then_independent_video_with_one_asset_and_timeline_history(runtime):
    r=runtime;pid,nid=prepare(r);before=r.projects.read(pid)
    command,receipt=submit(r,pid,nid,'video_node');accepted=r.projects.read(pid);job=accepted['jobs'][0]
    placeholder=next(n for n in accepted['nodes'] if n['id']==job['outputNodeId'])
    assert placeholder['kind']=='video' and placeholder['currentResultVersionId'] is None
    assert placeholder['presentation']['width']/placeholder['presentation']['height']==160/90
    assert len(accepted['nodes'])==len(before['nodes'])+1
    final=finish(r,pid,receipt);state=r.projects.read(pid)
    timeline_result=next(v for v in state['resultVersions'] if v['id']==final['outputs'][0]['resultVersionId'])
    video=next(n for n in state['nodes'] if n['id']==job['outputNodeId'])
    result=next(v for v in state['resultVersions'] if v['id']==video['currentResultVersionId'])
    assert timeline_result['nodeId']==nid and get(r,pid,nid)['node']['currentResultVersionId']==timeline_result['id']
    assert result['nodeId']==video['id'] and result['asset']==timeline_result['asset']
    assert result['sourceResultVersionId']==timeline_result['id'] and video['binding']['role']=='material'
    assert len(state['assets'])==len(before['assets'])+1
    assert r.commands.submit(command)==receipt
    r.projects.close(pid);assert r.projects.read(pid)==state


def test_download_registers_no_asset_node_or_history_and_keeps_verified_original_file(runtime):
    r=runtime;pid,nid=prepare(r);before=r.projects.read(pid)
    command,receipt=submit(r,pid,nid,'download');job=finish(r,pid,receipt);state=r.projects.read(pid)
    assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions']
    assert len(state['nodes'])==len(before['nodes']) and not job['outputs'] and 'outputNodeId' not in job
    assert get(r,pid,nid)['node']['currentResultVersionId'] is None
    file=job['delivery']['file'];service=r.jobs.output_consumer.downloads
    with closing(service.open(pid,job['id'],file['token'])) as content:
        body=b''.join(content.chunks())
    assert len(body)==file['sizeBytes'] and 'sha256:'+sha256(body).hexdigest()==file['fingerprint']
    assert r.commands.submit(command)==receipt
    with pytest.raises(ContractError):service.open(pid,job['id'],file['token'][:-1]+'!')
    r.projects.close(pid);assert r.projects.read(pid)==state


def test_download_does_not_supersede_an_inflight_timeline_export(runtime):
    from threading import Event
    r=runtime;pid,nid=prepare(r);ready=Event();release=Event()
    profile=r.jobs.executors._profiles['local.timeline']
    def execute(context):
        if context.snapshot['configuration']['delivery']=='video_node':
            ready.set();assert release.wait(30)
        profile.execute(context)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=execute)
    _,export=submit(r,pid,nid,'video_node')
    try:
        assert ready.wait(30)
        before=get(r,pid,nid)['node']
        _,download=submit(r,pid,nid,'download')
        assert get(r,pid,nid)['node']==before
        release.set();result=finish(r,pid,export);finish(r,pid,download)
        assert get(r,pid,nid)['node']['currentResultVersionId']==result['outputs'][0]['resultVersionId']
    finally:release.set()


def test_deleted_placeholder_is_not_recreated_when_export_finishes(runtime):
    r=runtime;pid,nid=prepare(r);_,receipt=submit(r,pid,nid,'video_node')
    state=r.projects.read(pid);target=state['jobs'][0]['outputNodeId']
    n=next(n for n in state['nodes'] if n['id']==target)
    # Public deletion observes the same pending job rules as motion output placeholders.
    plan=r.queries.execute(dict(contractVersion=1,projectId=pid,query='nodes.delete_preview',payload=dict(nodeIds=[target])))['impact']
    result=r.commands.submit(request(pid,'nodes.delete',dict(nodeIds=[target],impactFingerprint=plan['impactFingerprint']),plan['expectedVersions']))
    assert result['outcome']=='applied',result
    finish(r,pid,receipt)
    assert all(n['id']!=target for n in r.projects.read(pid)['nodes'])


def test_download_cancelled_after_encoding_does_not_publish_formal_results(runtime):
    r=runtime;pid,nid=prepare(r);before=r.projects.read(pid)
    profile=r.jobs.executors._profiles['local.timeline']
    def execute(context):
        profile.execute(context)
        context.coordinator.cancel(pid,context.job_id,context.job()['revision'])
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=execute)
    _,receipt=submit(r,pid,nid,'download')
    final=wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status'] in {'cancelled','failed','interrupted'})['task']['job']
    assert final['status']=='cancelled',final
    after=r.projects.read(pid)
    assert after['assets']==before['assets'] and after['resultVersions']==before['resultVersions']
    assert not final['outputs'] and final['delivery']['file'] is None

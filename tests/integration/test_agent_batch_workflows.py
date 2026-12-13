"""The two reported workflows on both compositions with controlled wire data."""
import asyncio
from copy import deepcopy
from io import BytesIO
import hashlib
import json
import shutil
from types import SimpleNamespace
import wave

import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_local.harmony_workbench import create_workbench_runtime
from packages.backend.tests.test_agent_stream_batches import configured,fragmented
from packages.backend.tests.test_agent_loop import request,wait,script,frames,records
from packages.backend.tests.test_network_import import Transfer
from packages.backend.tests.test_node_content import png,version,current,request as command
from packages.backend.tests.test_text_generation import imported
from packages.backend.tests.test_timeline_commands import make,get,edit
from opendirector_backend.modules.timeline.rules import TICKS


def close(r):
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


@pytest.fixture(params=['original','harmony'])
def workflow(request,tmp_path):
    for name in ['files','cache','media/bin']:(tmp_path/name).mkdir(parents=True)
    for name in ['ffmpeg','ffprobe']:(tmp_path/'media/bin'/name).symlink_to(shutil.which(name))
    def factory():
        if request.param=='harmony':
            from tests.fixtures.harmony.credentials import FileVault
            return create_workbench_runtime(tmp_path/'files',tmp_path/'cache',media_bundle=tmp_path/'media',
                                            credential_vault=FileVault(tmp_path/'isolated-test-vault.key'))
        return create_runtime(paths=HarmonyApplicationPaths(tmp_path/'files',tmp_path/'cache'),
            ffmpeg=shutil.which('ffmpeg'),ffprobe=shutil.which('ffprobe'))
    case=SimpleNamespace(r=factory())
    def reopen():
        close(case.r);case.r=factory();return case.r
    case.reopen=reopen
    try:yield case
    finally:close(case.r)


def results(body):
    return [json.loads(m['content']) for m in body['messages'] if m['role']=='tool']


def run_workflow(h,text):
    value=request(h,text);value['modelId']=h['model']['id']
    run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run,35)
    assert out['status']=='succeeded',(out['stopReason'],out['summary'],records(h,run,'tool_call'))
    return run,value


def test_photo_search_read_import_preview_source_and_reopen(workflow):
    r=workflow.r;h=configured(r);r.jobs.start();body=png(120,80)
    page='https://example.com/elon-musk';url='https://media.example/elon-musk.png'
    hits=dict(search=0,read=0)
    class Search:
        descriptor=dict(id='bing',label='Bing 网页搜索（免 Key）')
        async def search(self,http,args,**kw):
            hits['search']+=1;kw['on_bytes'](100)
            return [dict(title='马斯克照片来源（受控）',url=page,snippet='受控来源摘要',publishedAt=None)]
    class HTTP:
        async def fetch(self,address,**kw):
            assert address==page;hits['read']+=1;kw['check']()
            text=f'<html><title>照片来源</title><article>受控图片来源。<a href="{url}">图片原文件</a></article></html>'.encode()
            kw['on_bytes'](len(text));return dict(requestedUrl=address,url=address,body=text,headers={'content-type':'text/html; charset=utf-8'},wireBytes=len(text))
    r.web.search_provider=Search();r.web.http=HTTP();transfer=Transfer(body);r.downloads.http=transfer
    def respond(message,n):
        if n==1:return fragmented([('search','web_search','{"query":"马斯克照片"}'),('overview','project_overview','{}')],text='先查找真实来源。')
        outputs=results(message);assert all(o['status']=='succeeded' for o in outputs),outputs
        if n==2:
            found=next(o for o in outputs if o['tool']=='web_search')['data']['sources'][0]
            return fragmented([('read','web_read',json.dumps(dict(url=found['url'])))])
        if n==3:
            source=outputs[-1]['data'];assert any(v['url']==url for v in source['links'])
            return fragmented([('import','asset_import_url',json.dumps(dict(url=url,title='马斯克照片（受控回归）')))])
        assert n==4 and outputs[-1]['data']['outputs'][0]['created']
        return frames(dict(content='照片已作为正式素材添加到画布，来源保留。'))
    seen=script(h,respond);run,value=run_workflow(h,'搜索一张马斯克的照片并添加到画布中。')
    state=r.projects.read(h['pid']);assert len(state['nodes'])==len(state['assets'])==len(state['jobs'])==1
    asset=state['assets'][0];source=asset['provenance']['networkSource']
    assert asset['kind']=='image' and asset['provenance']['sourceKind']=='downloaded'
    assert source['sourcePage']==page and source['finalUrl']==url and source['sourceRef'] is not None
    content=r.assets.open_content(h['pid'],asset['id'])
    try:assert content.handle.read()==body
    finally:content.close()
    assert asset['fingerprint']=='sha256:'+hashlib.sha256(body).hexdigest()
    assert state['nodes'][0]['binding']['role']=='material' and state['jobs'][0]['status']=='succeeded'
    assert hits==dict(search=1,read=1) and transfer.calls==1 and len(seen)==4
    r=workflow.reopen();assert r.projects.read(h['pid'])==state
    assert r.agent_engine.submit(value)['run']['runId']==run['runId']
    assert hits==dict(search=1,read=1) and transfer.calls==1


def audio(seconds):
    buffer=BytesIO()
    with wave.open(buffer,'wb') as output:
        output.setnchannels(1);output.setsampwidth(2);output.setframerate(48000)
        output.writeframes(b'\x10\x00'*(seconds*48000))
    return buffer.getvalue()


def test_replace_audio_preserves_track_position_volume_other_clips_and_reopen(workflow):
    r=workflow.r;h=configured(r);pid=h['pid']
    new=imported(r,pid,'audio',audio(3),'音频1.wav');other=imported(r,pid,'audio',audio(2),'音频2.wav');old=imported(r,pid,'audio',audio(4),'音频3.wav')
    def named(node,title):
        node=current(r,pid,node['id'])
        receipt=r.commands.submit(command(pid,'node.rename',dict(nodeId=node['id'],title=title),[version(node)]))
        assert receipt['outcome']=='applied',receipt
        return current(r,pid,node['id'])
    new=named(new,'音频1');other=named(other,'音频2');old=named(old,'音频3')
    nid=make(r,pid)
    def seed(op,source=None):
        receipt=edit(r,pid,nid,op,[version(current(r,pid,source['id']))] if source else [])
        assert receipt['outcome']=='applied',receipt
    seed(dict(key='add',sourceNodeId=old['id'],start=int(2.5*TICKS)),old)
    track=get(r,pid,nid)['document']['data']['audioTracks'][0];old_id=track['clips'][0]['id'];tid=track['id']
    seed(dict(key='trim',clipId=old_id,sourceIn=TICKS//2,sourceOut=int(2.5*TICKS)))
    seed(dict(key='volume',clipId=old_id,volume=.35,muted=True));seed(dict(key='volume',trackId=tid,volume=.6,muted=False))
    seed(dict(key='track.add'));other_tid=get(r,pid,nid)['document']['data']['audioTracks'][1]['id']
    seed(dict(key='add',sourceNodeId=other['id'],trackId=other_tid,start=0),other)
    before=deepcopy(r.projects.read(pid));original=get(r,pid,nid);other_track=deepcopy(original['document']['data']['audioTracks'][1])
    memo={};stage=['add','trim','volume','remove','move'];edits=[]
    def call(name,args):return fragmented([('step-'+str(len(edits))+'-'+name,name,json.dumps(args,ensure_ascii=False))])
    def respond(message,n):
        if n==1:return fragmented([('audio','node_search','{"search":"音频1","kind":"audio"}'),('timeline','node_search','{"kind":"timeline"}')])
        outputs=results(message);assert all(o['status']=='succeeded' for o in outputs),outputs
        if n==2:
            assert outputs[-2]['data']['items'][0]['nodeId']==new['id'] and outputs[-1]['data']['items'][0]['nodeId']==nid
            return fragmented([('source','node_read',json.dumps(dict(nodeId=new['id']))),('timeline-read','timeline_get',json.dumps(dict(nodeId=nid)))])
        if n==3:memo['source']=outputs[-2]['basisRef']
        last=outputs[-1]
        if last['tool']=='timeline_edit':
            return call('timeline_get',dict(nodeId=nid))
        assert last['tool']=='timeline_get'
        if len(edits)==len(stage):return frames(dict(content='已将音频1替换原音频3片段，保留轨道、位置、音量及其他片段。'))
        basis=last['basisRef'];items=last['data']['items'];step=stage[len(edits)]
        if step=='add':
            target=next(i for i in items if i['clipId']==old_id);memo['target']=target
            free=max(i['endSeconds'] for i in items if i['trackId']==tid)
            operation=dict(key='add',sourceNodeId=new['id'],sourceBasisRef=memo['source'],trackId=tid,startSeconds=free)
        else:
            row=next(i for i in items if i['sourceNodeId']==new['id']);target=memo['target']
            if step=='trim':operation=dict(key='trim',clipId=row['clipId'],sourceInSeconds=0,sourceOutSeconds=target['durationSeconds'])
            elif step=='volume':operation=dict(key='volume',clipId=row['clipId'],volume=target['volume'],muted=target['muted'])
            elif step=='remove':operation=dict(key='remove',clipId=old_id)
            else:operation=dict(key='move',clipId=row['clipId'],startSeconds=target['startSeconds'])
        edits.append(operation);return call('timeline_edit',dict(nodeId=nid,basisRef=basis,operation=operation))
    seen=script(h,respond);run,value=run_workflow(h,'将音频1替换时间线1中的音频3，保持原位置、长度和音量，其他片段不变。')
    after=get(r,pid,nid);tracks=after['document']['data']['audioTracks'];assert len(tracks)==2
    target=tracks[0];replacement=target['clips'][0];assert target['id']==tid and len(target['clips'])==1
    assert target['volume']==.6 and not target['muted'] and tracks[1]==other_track
    assert replacement['source']['nodeId']==new['id'] and replacement['id']!=old_id
    assert replacement['start']==int(2.5*TICKS) and replacement['sourceIn']==0 and replacement['sourceOut']==2*TICKS
    assert replacement['volume']==.35 and replacement['muted']
    state=r.projects.read(pid);assert state['assets']==before['assets'] and not state['jobs']
    assert all(next(n for n in state['nodes'] if n['id']==src['id'])==src for src in [new,old,other])
    links=records(h,run,'operation_link');assert len(links)==5 and all(l['receipt']['outcome']=='applied' for l in links)
    assert 'timeline_get' in [c['intent']['name'] for c in records(h,run,'tool_call')]
    count=len(seen);r=workflow.reopen();assert r.projects.read(pid)==state
    assert r.agent_engine.submit(value)['run']['runId']==run['runId'] and len(seen)==count

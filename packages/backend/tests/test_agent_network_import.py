from copy import deepcopy
from uuid import uuid4
from threading import Thread
import time
import pytest
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
from .test_network_import import runtime,Transfer,png,observe
from .test_agent_tools import invoke,records,pending
URL='https://example.com/source.png'
def start(r,pid,mode='write',text='下载到画布 '+URL):
 s=r.assistant;b=r.agent_tools;session=s.create_session(pid);reg=b.registry.binding();run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=str(uuid4()),text=text,references=[],previousRunId=None),model=dict(modelId=str(uuid4()),connectionId=str(uuid4()),modelRevision=1,providerId='deepseek',modelName='controlled'),tool_catalog=reg,authorization=dict(mode=mode,toolNames=reg['toolNames']),budget={**DEFAULT_BUDGET,'jobs':1},network_snapshot=r.web.binding());run=s.transition(pid,run['runId'],'running',expected_revision=run['revision']);return dict(r=r,s=s,pid=pid,bridge=b,run=run)

def test_import_tool_returns_material_output_and_uses_separate_budget(runtime):
 r=runtime;pid=r.projects.create('助手下载')['id'];r.downloads.http=Transfer(png());r.jobs.start();h=start(r,pid)
 for _ in range(2):
  out=invoke(h,'asset_import_url',dict(url=URL));assert out['status']=='succeeded',out
  assert out['data']['waitResult']['outcome']=='completed' and len(out['data']['outputs'])==1 and out['data']['outputs'][0]['created']
 assert len(r.projects.read(pid)['nodes'])==2 and len(records(h,'job_link'))==2
 current=r.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=h['run']['runId'])))['run'];assert current['usage']['jobs']==0
 assert r.downloads.store.usage(pid,h['run']['runId'])['files']==2

def test_readonly_and_unproven_url_do_not_dispatch(runtime):
 r=runtime;pid=r.projects.create('导入权限')['id'];r.downloads.http=Transfer(png());h=start(r,pid,'read');assert invoke(h,'asset_import_url',dict(url=URL))['status']=='rejected';assert not r.projects.read(pid)['jobs']
 r.assistant.finish(pid,h['run']['runId'],status='succeeded',completion='complete',summary='讨论');h=start(r,pid,text='只讨论，不下载。');out=invoke(h,'asset_import_url',dict(url=URL));assert out['error']['code']=='DOWNLOAD_SOURCE_REQUIRED' and not r.projects.read(pid)['jobs']

def test_stop_assistant_does_not_cancel_accepted_download(runtime):
 r=runtime;pid=r.projects.create('停止等待')['id'];fake=Transfer(png());fake.release.clear();r.downloads.http=fake;r.jobs.start();h=start(r,pid);c=pending(h,'asset_import_url',dict(url=URL));values=[];thread=Thread(target=lambda:values.append(h['bridge'].execute(pid,h['run']['runId'],c['id'])));thread.start();assert fake.entered.wait(3)
 r.assistant.request_stop(pid,h['run']['runId']);thread.join(3);assert not thread.is_alive();job=r.projects.read(pid)['jobs'][0];assert not job['cancelRequested'] and not r.projects.read(pid)['nodes'];fake.release.set()
 end=time.monotonic()+10
 while time.monotonic()<end:
  job=observe(r,pid,job['id'])['task']['job']
  if job['status']=='succeeded':break
  time.sleep(.02)
 assert job['status']=='succeeded' and len(r.projects.read(pid)['nodes'])==1

def test_agent_lost_acceptance_recovers_original_job_without_second_download(runtime,monkeypatch):
 from opendirector_backend.modules.assistant.recovery import Reconciler
 r=runtime;pid=r.projects.create('助手接受丢响应')['id'];fake=Transfer(png());r.downloads.http=fake;r.jobs.start();h=start(r,pid);submit=r.commands.submit
 def lost(command,**kw):
  value=submit(command,**kw)
  if command['command']=='asset.import_url':raise ConnectionError('lost acceptance')
  return value
 with monkeypatch.context() as m:
  m.setattr(r.commands,'submit',lost);out=invoke(h,'asset_import_url',dict(url=URL,wait=False))
 assert out['status']=='unknown'
 current=h['s'].query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=h['run']['runId'])))['run'];h['s'].transition(pid,h['run']['runId'],'interrupted',expected_revision=current['revision'])
 reconciler=Reconciler(h['s'],h['bridge']);reconciler.reconcile(pid,h['run']['runId']);reconciler.reconcile(pid,h['run']['runId'])
 call=records(h,'tool_call')[0];assert call['status']=='succeeded' and call['result']['data']['jobId']
 end=time.monotonic()+10
 while fake.calls==0 and time.monotonic()<end:time.sleep(.01)
 assert fake.calls==1 and len(r.projects.read(pid)['jobs'])==1

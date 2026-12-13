"""6E: finite repairs and phase recovery with no duplicate model submissions."""
import asyncio
from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO
import json
from threading import Event
from time import monotonic

import httpx
from PIL import Image
import pytest

from opendirector_backend.modules.jobs.executors import Executor,ExecutionFailure,ExecutionInterrupted
from opendirector_backend.modules.motion.generation import MotionGeneration
from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
from .test_motion import runtime,new_node,query,submit
from .test_motion_stage2 import bind
from .test_motion_generation_inputs import enable_admission,admission
from .test_motion_stage4_outputs import wait,control
from .test_text_generation import configure
from .test_models import sse
from tests.support.motion_samples import sample


class Frames:
    def __init__(self,r):self.font=r.motion_frames.font;self.missing=False;self.sessions=[]
    @contextmanager
    def session(self,context,**_):
        if self.missing:raise ExecutionFailure('MOTION_RENDERER_UNAVAILABLE','受控宿主暂停。')
        self.sessions.append(context.execution_id)
        image=BytesIO();Image.new('RGBA',(1280,720),(0,0,0,0)).save(image,format='PNG');raw=image.getvalue()
        class Surface:
            def frame(self,n):context.check_stop();return raw
        yield Surface()


def test_probe_resource_wait_does_not_consume_the_candidate_execution_deadline(runtime,monkeypatch):
    from opendirector_backend.modules.motion import generation_run
    from .motion_author_fixtures import canonical
    advance=[0]
    monkeypatch.setattr(generation_run,'monotonic',lambda:monotonic()+advance[0])
    class WaitingFrames(Frames):
        @contextmanager
        def session(self,context,**kwargs):
            # Simulate another export holding the only surface longer than the
            # probe's execution deadline. Cancellation is still checked.
            advance[0]+=61
            context.check_stop()
            with super().session(context,**kwargs) as surface:yield surface
    value=canonical(sample('brand'))
    pid,nid,_,_,_,found=configured(runtime,lambda req:response(value),frames=WaitingFrames(runtime))
    job=done(runtime,pid,start(runtime,pid,nid))
    assert job['status']=='interrupted' and found,job
    assert job['checkpoint']['motionGeneration']['evidence']['passed']


def configured(r,handler,*,frames=None,publish=False):
    model=configure(r);pid,nid=new_node(r);bind(r,pid,nid)
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    assert submit(r,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],'promptParts':[{'type':'text','text':'制作软件介绍'}],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}},base['expectedVersions'])['outcome']=='applied'
    enable_admission(r);r.models.adapter.transport=httpx.MockTransport(handler)
    frames=frames or Frames(r);generator=MotionGeneration(r.models,r.jobs,frames=frames,credentials=r.generation.credentials);found=[]
    def attempt(ctx):
        if publish:return generator.execute(ctx,None)
        found.append(generator.produce(ctx,None));raise ExecutionInterrupted()
    r.jobs.executors._profiles['local.motion.generate']=Executor('local.motion.generate','1.0',('generation',),
        {'cancel':True,'reconcile':True,'resumeModes':['restart_local','continue_motion','register_outputs']},attempt,resume=attempt,
        reconcile=lambda snapshot,job:generator.reconcile(snapshot,job),cancel=lambda snapshot,job:generator.cancel(snapshot,job),
        recover_checkpoint=generator.recover_checkpoint)
    return pid,nid,model,generator,frames,found


def start(r,pid,nid):
    r.jobs.start();receipt=admission(r,pid,nid);assert receipt['outcome']=='accepted',receipt
    return receipt['jobIds'][0]


def done(r,pid,jid,attempt=1):
    import time
    until=monotonic()+30
    while monotonic()<until:
        job=query(r,pid,'job.get',jobId=jid)['task']['job']
        if job['status'] in {'interrupted','failed','succeeded','cancelled'} and (job.get('checkpoint') or {}).get('attempt',0)>=attempt:return job
        time.sleep(.02)
    raise AssertionError(job)


def response(bundle):
    from .motion_author_fixtures import author
    return sse(json.dumps(author(bundle) if bundle.get('formatVersion')==1 else bundle,ensure_ascii=False))


def test_invalid_candidate_is_repaired_in_one_job_without_intermediate_assets(runtime):
    from .motion_author_fixtures import author,canonical
    r=runtime;valid=canonical(sample('brand'));bad=author(valid);bad['layers'][0]['startFrame']=.5;calls=[]
    def model(req):calls.append(json.loads(req.content));return response(bad if len(calls)==1 else valid)
    pid,nid,_,_,_,found=configured(r,model);jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['status']=='interrupted' and len(calls)==2 and json.loads(found[0])==valid,job
    state=r.projects.read(pid);assert len(state['jobs'])==1 and not state['assets'] and not state['resultVersions']
    cp=job['checkpoint']['motionGeneration']
    assert len(cp['rounds'])==2 and len({r['requestId'] for r in cp['rounds']})==2
    assert all(r['state']=='completed' for r in cp['rounds']) and cp['evidence']['passed']
    assert 'startFrame' in json.dumps(calls[1],ensure_ascii=False)


@pytest.mark.parametrize('mode',['same','budget'])
def test_repair_stops_when_unchanged_or_request_budget_is_exhausted(runtime,mode):
    from .test_motion_author_generation import document
    variants=[]
    for count in range(5,0,-1):
        value=document();value['layers'][0]['content']=[dict(op='rect',x=0,y=9999,width=10,height=10,fill='#ffffff') for _ in range(count)];variants.append(value)
    calls=[]
    def model(req):calls.append(req);return response(variants[0] if mode=='same' else variants[len(calls)-1])
    pid,nid,_,_,_,_=configured(runtime,model);job=done(runtime,pid,start(runtime,pid,nid))
    assert job['status']=='failed' and job['error']['code']==('MOTION_REPAIR_NO_PROGRESS' if mode=='same' else 'MOTION_GENERATION_BUDGET'),job
    assert len(calls)==(2 if mode=='same' else 5)
    assert not runtime.projects.read(pid)['assets']


@pytest.mark.parametrize('missing',['none','candidate','response'])
def test_completed_candidate_resumes_locally_after_model_connection_changes(runtime,missing):
    r=runtime;calls=[];port=Frames(r);port.missing=True
    pid,nid,model,generator,_,found=configured(r,lambda req:(calls.append(req) or response(sample('brand'))),frames=port)
    jid=start(r,pid,nid);job=done(r,pid,jid);assert job['status']=='interrupted' and job['error']['code']=='MOTION_RENDERER_UNAVAILABLE',job
    cp=job['checkpoint']['motionGeneration']
    if missing!='none':
        artifact=cp['candidate'] if missing=='candidate' else cp['rounds'][0]['response']
        (generator.candidates.directory(pid,jid)/(artifact['token']+'.content')).unlink()
    # Device credentials change, while the fixed local bytes and output policy stay recoverable.
    import asyncio
    from uuid import uuid4
    asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],
        'config':{'kind':'text','id':model['id'],'providerId':'deepseek','modelName':model['modelName'],'keyAction':'replace','apiKey':'replacement-key'},'testToken':None}))
    assert query(r,pid,'job.get',jobId=jid)['task']['actions']['resume']['available']
    port.missing=False;control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    assert job['status']=='interrupted' and job['checkpoint']['motionGeneration']['evidence']['passed'],job
    assert len(calls)==1 and len(found)==1 and job['checkpoint']['attempt']==2


def test_full_response_receipt_recovers_lost_completion_without_a_second_request(runtime,monkeypatch):
    calls=[];r=runtime
    pid,nid,_,_,_,found=configured(r,lambda req:(calls.append(req) or response(sample('brand'))))
    original=MotionGenerationRun.change;failed=[]
    def crash(self,mutate,**kwargs):
        if kwargs.get('stage')=='parsing' and not failed:failed.append(True);raise ExecutionInterrupted()
        return original(self,mutate,**kwargs)
    monkeypatch.setattr(MotionGenerationRun,'change',crash)
    jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['submission']['state']=='unknown' and len(calls)==1,job
    control(r,pid,jid,'reconcile')
    until=monotonic()+10
    while monotonic()<until:
        detail=query(r,pid,'job.get',jobId=jid)
        if detail['task']['actions']['resume']['available']:break
        import time;time.sleep(.02)
    assert detail['task']['actions']['resume']['available'],detail
    control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    assert len(calls)==1 and len(found)==1 and job['checkpoint']['attempt']==2,job


def test_unknown_response_without_receipt_never_resends(runtime):
    calls=[]
    def model(req):calls.append(req);return httpx.Response(503,json={'error':{'message':'controlled unknown'}})
    r=runtime;pid,nid,_,_,_,_=configured(r,model);jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['submission']['state']=='unknown' and len(calls)==1
    assert not query(r,pid,'job.get',jobId=jid)['task']['actions']['resume']['available']
    control(r,pid,jid,'reconcile')
    r.jobs.notify()
    assert not query(r,pid,'job.get',jobId=jid)['task']['actions']['resume']['available'] and len(calls)==1


def test_cancel_closes_a_waiting_model_stream_without_claiming_remote_confirmation(runtime):
    ready=Event();closed=Event();calls=[]
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            ready.set();await asyncio.sleep(300);yield b''
        async def aclose(self):closed.set()
    def model(req):calls.append(req);return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Waiting())
    r=runtime;pid,nid,_,_,_,_=configured(r,model);jid=start(r,pid,nid)
    assert ready.wait(15);control(r,pid,jid,'cancel');job=done(r,pid,jid)
    assert closed.wait(5) and len(calls)==1 and job['status']=='interrupted',job
    assert job['remoteCancellation']=='unknown' and not r.projects.read(pid)['assets']


def test_cancel_after_output_bytes_are_prepared_prevents_manifest_and_publication(runtime,monkeypatch):
    r=runtime;pid,nid,_,_,_,_=configured(r,lambda _:response(sample('brand')),publish=True)
    ready=Event();release=Event();original=r.jobs.outputs.prepare
    def held(*args,**kwargs):
        result=original(*args,**kwargs);ready.set();assert release.wait(15);return result
    monkeypatch.setattr(r.jobs.outputs,'prepare',held)
    jid=start(r,pid,nid);assert ready.wait(20);control(r,pid,jid,'cancel');release.set();job=done(r,pid,jid)
    assert job['status']=='cancelled' and job['remoteCancellation']=='confirmed',job
    assert not r.jobs.outputs.recover(job) and not r.projects.read(pid)['assets']


def test_prepared_request_intent_resumes_once_without_replacing_identity(runtime,monkeypatch):
    r=runtime;calls=[];original=MotionGenerationRun.change;held=[]
    pid,nid,_,_,_,found=configured(r,lambda req:(calls.append(req) or response(sample('brand'))))
    def crash(self,mutate,**kwargs):
        result=original(self,mutate,**kwargs)
        if kwargs.get('stage')=='requesting' and not held:held.append(True);raise ExecutionInterrupted()
        return result
    monkeypatch.setattr(MotionGenerationRun,'change',crash)
    jid=start(r,pid,nid);job=done(r,pid,jid);row=deepcopy(job['checkpoint']['motionGeneration']['rounds'][0])
    assert row['state']=='not_submitted' and not calls
    control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    assert len(calls)==len(found)==1 and len(job['checkpoint']['motionGeneration']['rounds'])==1
    assert job['checkpoint']['motionGeneration']['rounds'][0]['requestId']==row['requestId']


def test_cancel_during_candidate_probe_confirms_local_stop(runtime):
    ready=Event();release=Event();r=runtime;frames=Frames(r);original=frames.session
    @contextmanager
    def held(context,**kwargs):
        ready.set();assert release.wait(15);context.check_stop()
        with original(context,**kwargs) as surface:yield surface
    frames.session=held;calls=[]
    pid,nid,_,_,_,_=configured(r,lambda req:(calls.append(req) or response(sample('brand'))),frames=frames)
    jid=start(r,pid,nid);assert ready.wait(20);control(r,pid,jid,'cancel');release.set();job=done(r,pid,jid)
    assert job['status']=='cancelled' and job['remoteCancellation']=='confirmed' and len(calls)==1,job
    assert not r.projects.read(pid)['assets']


def test_candidate_cleanup_expires_terminal_proof_but_preserves_interrupted_tasks(runtime):
    import time
    from uuid import uuid4
    r=runtime;pid,nid,_,generator,_,_=configured(r,lambda _:response(sample('brand')))
    jid=start(r,pid,nid);job=done(r,pid,jid);directory=generator.candidates.directory(pid,jid)
    orphan=generator.candidates.directory(pid,str(uuid4()));(orphan/'test').write_text('expired')
    foreign=directory.parent/'foreign';foreign.mkdir();(foreign/'test').write_text('keep')
    generator.candidates.cleanup(pid,now=time.time()+8*86400)
    assert directory.exists() and not orphan.exists() and foreign.exists()
    control(r,pid,jid,'cancel')
    until=monotonic()+10
    while monotonic()<until:
        job=query(r,pid,'job.get',jobId=jid)['task']['job']
        if job['status']=='cancelled':break
        import time;time.sleep(.02)
    assert job['status']=='cancelled',job
    generator.candidates.cleanup(pid,now=time.time()+8*86400)
    assert not directory.exists() and foreign.exists()

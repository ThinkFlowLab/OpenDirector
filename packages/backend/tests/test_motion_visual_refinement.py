"""One advisory pass, immutable fallback and ordinary Job recovery/publication."""
import json
from copy import deepcopy
import pytest
from opendirector_backend.modules.motion.program import read_source
from opendirector_backend.modules.motion.generation_contract import fingerprint
from .test_motion import runtime,query
from .test_motion_generation_recovery import configured,Frames,start,done,response
from .test_motion_stage4_outputs import control
from .test_models import sse
from tests.support.motion_samples import sample
from .motion_author_fixtures import canonical


def small_text():
    bundle=sample('brand');bundle['source']=bundle['source'].replace('0,50,42,','0,50,8,');return canonical(bundle)


@pytest.mark.parametrize('mode',['improve','noop','unrelated','malformed'])
def test_one_visual_round_preserves_good_base_and_never_adds_a_formal_intermediate(runtime,mode):
    r=runtime;base=small_text();calls=read_source(base['source']);index=next(i for i,(op,args) in enumerate(calls) if op=='text' and args[0]=='title')
    args=deepcopy(calls[index][1]);args[3]=48
    patch=dict(format='motion.patch.v1',baseFingerprint=fingerprint(base))
    if mode=='improve':patch['calls']=[dict(index=index,call=dict(op='text',args=args))]
    if mode=='unrelated':patch['layers']=[dict(layerId='card',changes={'label':'被错误修改'})]
    seen=[]
    def model(req):
        seen.append(json.loads(req.content))
        return response(base) if len(seen)==1 else sse('invalid' if mode=='malformed' else json.dumps(patch))
    pid,nid,_,_,_,found=configured(r,model);job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted' and len(seen)==2,(job.get('error'),job['checkpoint']['motionGeneration']['evidence']['review'])
    state=job['checkpoint']['motionGeneration'];assert [v['purpose'] for v in state['rounds']]==['generate','refine']
    assert state['visualBase']['candidate']['fingerprint']==fingerprint(base)
    final=json.loads(found[0]);review=state['evidence']['review']
    if mode=='improve':
        assert final['scene']==base['scene'] and final['resources']==base['resources']
        assert read_source(final['source'])[index][1][3]==48 and review['refinement']=='completed'
    else:
        assert final==base
        assert review['refinement']==('completed' if mode=='noop' else 'retained_technical_base')
    assert review['sourceFingerprint']==fingerprint(final) and review['visualPassed'] is None and review['sampledFrames']
    assert not r.projects.read(pid)['assets'] and len(r.projects.read(pid)['jobs'])==1
    assert '以下是建议而非必改错误' in json.dumps(seen[1],ensure_ascii=False)


def test_visual_host_failure_recovers_same_request_without_discarding_checked_base(runtime):
    r=runtime;base=small_text();seen=[];port=Frames(r)
    def model(req):
        seen.append(req)
        if len(seen)==2:port.missing=True
        return response(base) if len(seen)==1 else sse(json.dumps(dict(format='motion.patch.v1',baseFingerprint=fingerprint(base))))
    pid,nid,_,_,_,found=configured(r,model,frames=port);jid=start(r,pid,nid);job=done(r,pid,jid)
    assert job['status']=='interrupted' and job['error']['code']=='MOTION_RENDERER_UNAVAILABLE' and len(seen)==2,job
    assert job['checkpoint']['motionGeneration']['visualBase'] and job['checkpoint']['motionGeneration']['evidence'] is None
    port.missing=False;control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    assert len(seen)==2 and json.loads(found[0])==base and job['checkpoint']['motionGeneration']['evidence']['review']['refinement']=='completed'


def test_visual_budget_shortfall_keeps_original_result_without_sending(runtime,monkeypatch):
    from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
    from opendirector_contracts import ContractError
    original=MotionGenerationRun.request_budget;seen=[];base=small_text()
    def limited(self,payload,connection):
        if '以下是建议而非必改错误' in json.dumps(payload,ensure_ascii=False):raise ContractError('MOTION_CONTEXT_BUDGET','受控预算不足')
        return original(self,payload,connection)
    monkeypatch.setattr(MotionGenerationRun,'request_budget',limited)
    pid,nid,_,_,_,found=configured(runtime,lambda req:(seen.append(req) or response(base)))
    job=done(runtime,pid,start(runtime,pid,nid))
    assert len(seen)==1 and json.loads(found[0])==base
    assert job['checkpoint']['motionGeneration']['evidence']['review']['refinement']=='skipped_budget'


def test_prepared_visual_request_resumes_same_frozen_feedback_once(runtime,monkeypatch):
    from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
    from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
    r=runtime;base=small_text();seen=[];paused=[];original=MotionGenerationRun.change
    def model(req):
        seen.append(req)
        return response(base) if len(seen)==1 else sse(json.dumps(dict(format='motion.patch.v1',baseFingerprint=fingerprint(base))))
    def crash(self,*args,**kwargs):
        result=original(self,*args,**kwargs);state=self.state()
        if kwargs.get('stage')=='requesting' and state['rounds'][-1].get('purpose')=='refine' and not paused:
            paused.append(True);raise ExecutionInterrupted()
        return result
    monkeypatch.setattr(MotionGenerationRun,'change',crash)
    pid,nid,_,_,_,found=configured(r,model);jid=start(r,pid,nid);job=done(r,pid,jid)
    row=job['checkpoint']['motionGeneration']['rounds'][-1]
    assert row['purpose']=='refine' and row['state']=='not_submitted' and len(seen)==1
    identity=(row['requestId'],row['requestFingerprint']);control(r,pid,jid,'resume');job=done(r,pid,jid,2)
    final=job['checkpoint']['motionGeneration']['rounds'][-1]
    assert len(seen)==2 and (final['requestId'],final['requestFingerprint'])==identity and json.loads(found[0])==base


def test_production_publishes_once_and_public_review_tracks_the_qualified_candidate(runtime):
    from .test_motion_generation_publication import prepare,start as publish_start
    from .test_motion_stage4_outputs import wait
    from .test_motion import working_edit
    r=runtime;base=small_text();seen=[]
    def model(req):
        seen.append(req)
        return response(base) if len(seen)==1 else sse(json.dumps(dict(format='motion.patch.v1',baseFingerprint=fingerprint(base))))
    pid,nid,_,_=prepare(r,model);jid,_=publish_start(r,pid,nid);job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='succeeded' and len(seen)==2,job
    assert len(r.projects.read(pid)['resultVersions'])==1 and len(job['outputs'])==1
    report=query(r,pid,'motion.review',nodeId=nid)
    assert report['evidenceSourceJobId']==jid and report['review']['sourceFingerprint']==fingerprint(base)
    assert report['review']['sampledFrames'] and report['review']['refinement']=='completed'
    working_edit(r,pid,nid,dict(key='transform',layerId='title',pose=dict(x=50,y=50,scale=1,rotation=0)))
    draft=query(r,pid,'motion.review',nodeId=nid,scope='working')
    assert draft['review']['sampledFrames']==[] and draft['evidenceSourceJobId'] is None

"""6D: unpublished candidates use the same shipped drawing and frame ownership."""
from contextlib import contextmanager
import json
from uuid import uuid4
import httpx
import pytest
from opendirector_contracts import ContractError

from opendirector_backend.modules.jobs.executors import Executor,ExecutionFailure,ExecutionInterrupted
from opendirector_backend.modules.motion.candidates import MotionCandidates
from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
from opendirector_backend.modules.motion.validation import probe_frames
from opendirector_backend.modules.motion.program import compile_program
from .test_motion import runtime,new_node,query,submit
from .test_motion_stage2 import bind
from .test_motion_generation_inputs import enable_admission,admission
from .test_motion_stage4_frames import desktop
from .test_motion_stage4_outputs import wait
from .test_text_generation import configure
from .test_models import sse
from tests.support.motion_samples import sample
from .motion_author_fixtures import author


def execute(r,bundle,port):
    configure(r);pid,nid=new_node(r);bind(r,pid,nid)
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    assert submit(r,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],'promptParts':[{'type':'text','text':'制作二维动效'}],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}},base['expectedVersions'])['outcome']=='applied'
    enable_admission(r);seen=[]
    value=author(bundle) if bundle.get('formatVersion')==1 else bundle
    r.models.adapter.transport=httpx.MockTransport(lambda request:(seen.append(request) or sse(json.dumps(value,ensure_ascii=False))))
    artifacts=MotionCandidates(r.projects,r.assets.files)
    def attempt(context):
        run=MotionGenerationRun(context,r.models,artifacts,credentials=r.generation.credentials)
        run.request(r.generation.credentials(context.snapshot))
        try:run.parse()
        except (ContractError,ExecutionFailure) as error:
            run.diagnostic(error,'parse');raise
        run.check_candidate(port)
        raise ExecutionInterrupted()
    r.jobs.executors._profiles['local.motion.generate']=Executor('local.motion.generate','1.0',('generation',),
        {'cancel':False,'reconcile':False,'resumeModes':['continue_motion']},attempt,resume=attempt)
    r.jobs.start();receipt=admission(r,pid,nid);assert receipt['outcome']=='accepted',receipt
    job=wait(r,pid,receipt['jobIds'][0],{'interrupted','failed','succeeded'})
    assert len(seen)==1 and not r.projects.read(pid)['assets'] and not r.projects.read(pid)['resultVersions']
    return pid,job


@pytest.mark.parametrize('kind',['chart','transition'])
def test_real_trial_frames_have_bound_evidence_and_no_formal_result(runtime,kind):
    r=runtime;bundle=sample(kind);port=desktop(r);sessions=[];original=port.session
    @contextmanager
    def capture(context,**kwargs):
        sessions.append(context.execution_id)
        with original(context,**kwargs) as value:yield value
    port.session=capture
    _,job=execute(r,bundle,port)
    cp=job['checkpoint']['motionGeneration'];evidence=cp['evidence']
    assert job['status']=='interrupted' and cp['stage']=='publishing',job
    assert evidence['passed'] and evidence['frames']==probe_frames(compile_program(bundle))
    assert evidence['candidateFingerprint']==cp['candidate']['fingerprint']
    assert evidence['frames'][0]==0 and evidence['frames'][-1]==239
    assert len(sessions)==1 and sessions[0]!=job['executionId']


@pytest.mark.parametrize('problem',['size','resource','syntax'])
def test_static_failures_are_located_and_never_start_the_frame_host(runtime,problem):
    r=runtime;bundle=author(sample('brand'))
    if problem=='size':bundle['width']=1920
    elif problem=='resource':
        bundle['resources']['foreign']=str(uuid4())
        bundle['layers'][0]['content'].append(dict(op='image',resource='foreign',x=0,y=0,width=100,height=60))
    else:bundle['layers'][0]['content'].append(dict(op='fetch',url='https://example.invalid'))
    class Unused:
        def session(self,*_,**__):raise AssertionError('Static failures must not draw')
    _,job=execute(r,bundle,Unused())
    assert job['status']=='failed',job
    diagnostic=job['checkpoint']['motionGeneration']['diagnostics'][-1]
    assert diagnostic['repairable'] and diagnostic['stage']=='parse' and diagnostic['authorFingerprint']
    assert diagnostic['code']=={'size':'SCHEMA_VALIDATION_FAILED','resource':'MOTION_RESOURCE_NOT_ALLOWED','syntax':'SCHEMA_VALIDATION_FAILED'}[problem]


def test_runtime_effect_budget_preserves_actual_layer_and_frame(runtime):
    r=runtime;bundle=sample('brand');bundle['source']=bundle['source'][:-1]+(
        'api.blur("card",64);api.tween("card","zoom",1,8,0,60,"linear");}')
    _,job=execute(r,bundle,desktop(r));assert job['status']=='failed',job
    diagnostic=job['checkpoint']['motionGeneration']['diagnostics'][-1]
    assert diagnostic['code']=='MOTION_EFFECT_BUDGET' and diagnostic['repairable']
    assert diagnostic['layerId']=='card' and 0<=diagnostic['frame']<240
    assert job['checkpoint']['motionGeneration']['evidence'] is None


def test_host_unavailability_keeps_the_completed_candidate_recoverable(runtime):
    class Missing:
        @contextmanager
        def session(self,*_,**__):raise ExecutionFailure('MOTION_RENDERER_UNAVAILABLE','受控宿主未就绪。');yield
    pid,job=execute(runtime,sample('brand'),Missing())
    assert job['status']=='interrupted' and job['error']['code']=='MOTION_RENDERER_UNAVAILABLE',job
    cp=job['checkpoint']['motionGeneration']
    assert cp['candidate'] and cp['rounds'][-1]['state']=='completed' and cp['evidence'] is None
    assert query(runtime,pid,'job.get',jobId=job['id'])['task']['actions']['resume']['available']


def test_author_compilation_retains_actual_pixels_after_source_normalization(runtime):
    from .test_motion_stage4_frames import Context
    r=runtime;original=sample('chart');port=desktop(r);open_session=port.session;pixels={}
    @contextmanager
    def capture(context,**kwargs):
        with open_session(context,**kwargs) as surface:
            class Capture:
                def frame(self,n):
                    raw=surface.frame(n);pixels[n]=raw;return raw
            yield Capture()
    port.session=capture
    pid,job=execute(r,original,port);assert job['status']=='interrupted' and pixels,job
    with open_session(Context(r,pid),candidate=original) as surface:
        for frame in [0,120,239]:assert surface.frame(frame)==pixels[frame],frame

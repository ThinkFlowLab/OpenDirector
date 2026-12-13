"""The new author boundary uses the existing durable Job and strict publication."""
from copy import deepcopy
import json

from opendirector_backend.modules.motion.author_document import FORMAT, compile_author, project_author
from opendirector_backend.modules.motion.generation_contract import fingerprint
from .test_models import sse
from .test_motion import runtime, edit
from .test_motion_generation_recovery import configured, start, done
from tests.support.motion_samples import sample


def document():
    return dict(format=FORMAT, background='transparent', layers=[dict(id='subject', content=[
        dict(op='rect', x=0, y=0, width=300, height=100, fill='#ffffff')])])


def test_property_diagnostic_maps_to_author_field_and_repairs_stroke_progress(runtime):
    doc=dict(format=FORMAT,background='transparent',layers=[dict(id='stroke',content=[
        dict(op='line',points=[0,0,100,100],thickness=2,stroke='#ffffff'),
        dict(op='tween',property='pathProgress',**{'from':0,'to':1})])]);seen=[]
    def model(request):
        seen.append(json.loads(request.content))
        if len(seen)==1:return sse(json.dumps(doc))
        scope=json.loads(seen[-1]['messages'][-1]['content'].split('\n',1)[1])
        assert 'follow' in scope['diagnostics'][0]['message']
        assert any(v.get('fieldPath')=='/layers/0/content/1/property' for v in scope['sourceMap'])
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],
            changes=[dict(path='/layers/0/content/1/property',value='progress')])))
    pid,nid,_,_,_,found=configured(runtime,model);job=done(runtime,pid,start(runtime,pid,nid))
    assert job['status']=='interrupted' and found and len(seen)==2,job


def test_global_call_budget_repairs_without_a_layer_mapping_or_invalid_source_reparse(runtime):
    bad=document();rect=bad['layers'][0]['content'][0]
    bad['layers'][0]['content']=[deepcopy(rect) for _ in range(256)]
    bad['layers'].append(dict(id='extra',content=[deepcopy(rect) for _ in range(257)]))
    seen=[]
    def model(request):
        seen.append(json.loads(request.content))
        if len(seen)==1:return sse(json.dumps(bad))
        scope=json.loads(seen[-1]['messages'][-1]['content'].split('\n',1)[1])
        assert scope['diagnostics'][0]['code']=='MOTION_SOURCE_BUDGET'
        assert scope['sourceMap']==[]
        assert scope['callBudget']==dict(compiledCalls=514,maximum=512)
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],
            changes=[dict(path='/layers',value=document()['layers'])])))
    pid,nid,_,_,_,found=configured(runtime,model);job=done(runtime,pid,start(runtime,pid,nid))
    assert job['status']=='interrupted' and found and len(seen)==2,job
    assert job['checkpoint']['motionGeneration']['evidence']['passed']
    assert [r['purpose'] for r in job['checkpoint']['motionGeneration']['rounds']]==['generate','repair']


def test_author_response_compiles_to_private_candidate_with_bound_provenance(runtime):
    r=runtime;seen=[]
    def model(request):
        seen.append(json.loads(request.content));return sse(json.dumps(document()))
    pid,nid,_,generator,_,found=configured(r,model)
    job=done(r,pid,start(r,pid,nid));cp=job['checkpoint']['motionGeneration']
    assert job['status']=='interrupted' and cp['evidence']['passed'],job
    assert len(seen)==1 and len(found)==1
    assert cp['rounds'][0]['elapsedMilliseconds']>=0
    assert sum(cp['stageMilliseconds'].values())==cp['elapsedMilliseconds']
    assert set(cp['stageMilliseconds'])>={'requesting','parsing','checking','probing'}
    fixed=r.projects.read(pid)['inputSnapshots'][-1]['configuration']['motionGeneration']
    expected=compile_author(document(),fixed['output'],fixed['resources'])
    assert json.loads(found[0])==expected['bundle']
    evidence=json.loads(generator.candidates.read(pid,job['id'],cp['compilation']))
    assert evidence['candidateFingerprint']==cp['candidate']['fingerprint']==fingerprint(expected['bundle'])
    assert evidence['authorFingerprint']==cp['author']['fingerprint']
    assert not r.projects.read(pid)['assets']
    system=seen[0]['messages'][0]['content']
    assert FORMAT in system and 'totalFrames' in system and '不重复填写scene' in system


def test_author_validation_failure_preserves_author_and_requests_complete_author_repair(runtime):
    r=runtime;seen=[];bad=document();bad['layers'][0]['startFrame']=.5
    def model(request):
        seen.append(json.loads(request.content));return sse(json.dumps(bad if len(seen)==1 else document()))
    pid,nid,_,_,_,found=configured(r,model)
    job=done(r,pid,start(r,pid,nid));cp=job['checkpoint']['motionGeneration']
    assert job['status']=='interrupted' and cp['evidence']['passed'],job
    assert len(seen)==2 and len(found)==1
    assert '作者描述未通过' in seen[1]['messages'][-1]['content']
    assert cp['diagnostics'][0]['path'].endswith('startFrame')


def test_initial_internal_bundle_is_not_a_second_generation_protocol(runtime):
    r=runtime;seen=[]
    def model(request):
        seen.append(request);return sse(json.dumps(sample('brand') if len(seen)==1 else document()))
    pid,nid,_,_,_,_=configured(r,model);job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted',job
    cp=job['checkpoint']['motionGeneration']
    assert cp['diagnostics'][0]['code']=='MOTION_PACKAGE_INVALID' and len(seen)==2


def test_continue_reads_current_published_user_edits_in_author_projection(runtime):
    r=runtime;seen=[];current=sample('brand');current['scene']['layers'][1]['pose']['x']=257
    current['source']=current['source'].replace('OpenDirector 动效', '用户已改文案')
    def model(request):
        seen.append(json.loads(request.content));return sse(json.dumps(project_author(current)))
    pid,nid,_,_,_,found=configured(r,model)
    edit(r,pid,nid,dict(key='save',bundle=current))
    job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted',job
    assert json.loads(found[0])['scene']==current['scene']
    messages=json.dumps(seen[0]['messages'],ensure_ascii=False)
    assert '由当前规范化分镜投影' in messages and '257' in messages and '用户已改文案' in messages


def test_related_errors_are_fixed_by_one_fingerprint_bound_author_patch(runtime):
    r=runtime;seen=[];bad=document()
    bad['layers'][0]['content']=[dict(op='rect',x=0,y=9999,width=300,height=100,fill='#ffffff'),
                               dict(op='text',x=0,baseline=9999,size=32,text='OpenDirector',fill='#ffffff')]
    def model(request):
        payload=json.loads(request.content);seen.append(payload)
        if len(seen)==1:return sse(json.dumps(bad))
        scope=json.loads(payload['messages'][-1]['content'].split('\n',1)[1])
        assert len(scope['diagnostics'][0]['related'])==2 and scope['sourceMap']
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],changes=[
            dict(path='/layers/0/content/0/y',value=0),dict(path='/layers/0/content/1/baseline',value=40)])))
    pid,nid,_,_,_,found=configured(r,model);job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted' and len(seen)==2 and found,job


def test_progress_allows_two_additional_technical_rounds_without_new_generation(runtime):
    r=runtime;seen=[];bad=document()
    bad['layers'][0]['content']=[dict(op='rect',x=0,y=9999,width=10,height=10,fill='#ffffff') for _ in range(4)]
    def model(request):
        payload=json.loads(request.content);seen.append(payload)
        if len(seen)==1:return sse(json.dumps(bad))
        scope=json.loads(payload['messages'][-1]['content'].split('\n',1)[1])
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],changes=[
            dict(path=f'/layers/0/content/{len(seen)-2}/y',value=0)])))
    pid,nid,_,_,_,found=configured(r,model);job=done(r,pid,start(r,pid,nid))
    assert job['status']=='interrupted' and len(seen)==5 and found,job
    assert [v['purpose'] for v in job['checkpoint']['motionGeneration']['rounds']]==['generate',*['repair']*4]

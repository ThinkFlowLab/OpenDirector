"""Real local output registration and adoption; no provider or user model settings."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
from threading import Event
from time import monotonic,sleep

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.coordinator import JobCoordinator
from opendirector_backend.modules.jobs.executors import Executor,Executors,ExecutionFailure,ExecutionInterrupted
from opendirector_backend.modules.jobs.outputs import JobOutputs
from opendirector_backend.modules.jobs.queries import JobQueries
from opendirector_backend.modules.jobs.results import JobResults
from opendirector_backend.modules.jobs.rules import TERMINAL
from opendirector_backend.modules.canvas.commands import delete_preview
from .test_job_acceptance import harness,target,source,submission
from .test_job_coordinator import job,wait,accepted
from .test_asset_publication import media
from .test_node_content import current,request,version,text_request
from .test_references import add


@pytest.fixture
def execution(harness):
    h=harness;managers=[]
    def configure(run=None,*,start=True,consumer=True,capabilities=None,reconcile=None):
        caps=capabilities or {'cancel':True,'reconcile':False,'resumeModes':['restart_local']}
        profiles=[Executor('controlled-only.generate.v1','1.0',('generation',),caps,run,run,reconcile)] if run else []
        outputs=JobOutputs(h.r.projects,h.r.assets.files)
        results=JobResults(h.r.projects,h.r.assets,outputs,resolve_model=h.service.admissions.resolve)
        manager=JobCoordinator(h.r.projects,h.r.assets,Executors(h.catalog,profiles),outputs,poll_interval=0.03,
                               output_consumer=results if consumer else None)
        managers.append(manager)
        h.service.notify=manager.notify;h.service.accepting=lambda:manager.accepting
        h.service.validate_profile=manager.validate_admission
        if start:manager.start()
        return manager,results
    yield h,configure
    for manager in managers:manager.stop(timeout=2)


def done(h,pid,jid):return wait(h,pid,jid,lambda j:j['status'] in TERMINAL)


def cleaned(results,pid):
    deadline=monotonic()+5
    while list(results.directory(pid).glob('*.json')) and monotonic()<deadline:sleep(.02)
    assert not list(results.directory(pid).glob('*.json'))
    assert not list(results.outputs.directory(pid).glob('*.json'))
    assert not list(results.outputs.directory(pid).glob('*.content'))


@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_four_real_output_kinds_register_adopt_reopen_and_replay(execution,media,kind):
    h,configure=execution
    manager,results=configure(lambda ctx:ctx.output(0,kind,media[kind]))
    pid,node=target(h,kind);baseline=h.r.projects.read(pid)['changeCursor'];command,jid=accepted(h,pid,node)
    final=done(h,pid,jid);state=h.r.projects.read(pid)
    assert final['status']=='succeeded',(manager.issues,final)
    assert final['progress']==1 and final['error'] is None and len(final['outputs'])==1
    output=final['outputs'][0];asset=state['assets'][0];result=state['resultVersions'][0]
    assert output['technicalCheck']=={'status':'passed','synthetic':False}
    assert asset['provenance']['jobId']==result['jobId']==jid
    assert asset['provenance']['inputSnapshotId']==result['inputSnapshotId']==final['inputSnapshotId']
    assert asset['provenance']['operationId']==result['operationId']==command['operationId']
    assert result['kind']=='generated' and result['outputIndex']==0
    node=current(h.r,pid,node['id'])
    assert node['currentResultVersionId']==result['id'] and node['selectionRevision']==1 and node['runEpoch']==1
    assert node['binding']['role']==('text' if kind=='text' else 'generation')
    assert state['adoptionRecords'][0]['outcome']=='adopted'
    detail=h.r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.result_detail',
                               'payload':{'nodeId':node['id'],'resultVersionId':result['id']}})
    assert detail['evidenceState']=='recorded' and detail['assetStatus']=='available'
    assert detail['snapshot']['id']==final['inputSnapshotId']
    batch=h.r.projects.changes(pid,baseline,256)
    assert batch['status']=='ok' and [c['cursor'] for c in batch['changes']]==list(range(baseline+1,batch['headCursor']+1))
    events=[h.r.projects.open(pid).operation(c['operationId']) for c in batch['changes']]
    registration=[e for e in events if e['request']['command']=='job.record_event'
                  and e['request']['payload']['event']=='outputs_registered']
    assert len(registration)==1
    assert {c['objectType'] for c in registration[0]['receipt']['changes']}=={'asset','result_version','adoption_record','node','job'}
    assert b''.join(h.r.assets.open_content(pid,asset['id']).chunks())==media[kind]
    cleaned(results,pid)
    baseline=deepcopy(h.r.projects.read(pid))
    assert h.dispatcher.submit(command)['jobIds']==[jid]
    manager.recover_project(pid)
    assert h.r.projects.read(pid)==baseline
    manager.stop();h.r.projects.close_all()
    assert h.r.projects.read(pid)==baseline


@pytest.mark.parametrize('change,reason',[('lock','TARGET_LOCKED'),('edit','SELECTION_CHANGED'),
                                        ('config','CONFIGURATION_CHANGED'),('delete','TARGET_DELETED')])
def test_changed_target_retains_valid_result_without_overwrite(execution,change,reason):
    h,configure=execution;entered=Event();release=Event()
    def run(ctx):entered.set();assert release.wait(5);ctx.output(0,'text',b'generated')
    manager,results=configure(run)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    node=current(h.r,pid,node['id'])
    if change=='lock':
        out=h.r.commands.submit(request(pid,'node.set_lock',{'nodeId':node['id'],'locked':True},[version(node)]))
    elif change=='edit':out=h.r.commands.submit(text_request(pid,node,'my later edit'))
    elif change=='delete':
        preview=delete_preview(h.r.projects.read(pid),[node['id']])
        out=h.r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[node['id']],
            'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions']))
    else:
        spec=h.r.projects.read(pid)['generationSpecs'][0]
        out=h.r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':spec['id'],
            'promptParts':[{'type':'text','text':'new prompt'}],'modelBinding':spec['modelBinding'],
            'parameterSchemaKey':spec['parameterSchemaKey'],'parameters':spec['parameters']},[version(node),version(spec,'generation_spec')]))
    assert out['outcome']=='applied',out
    selected=next((n['currentResultVersionId'] for n in h.r.projects.read(pid)['nodes'] if n['id']==node['id']),None)
    release.set();final=done(h,pid,jid)
    assert final['status']=='succeeded',(manager.issues,final)
    state=h.r.projects.read(pid);decision=next(a for a in state['adoptionRecords'] if a['jobId']==jid)
    assert decision['outcome']=='retained' and reason in decision['reasons']
    if change=='delete':assert not state['nodes']
    else:assert current(h.r,pid,node['id'])['currentResultVersionId']==selected
    assert any(a['provenance']['jobId']==jid for a in state['assets'])
    cleaned(results,pid)


def test_deleted_then_restored_target_retains_late_output_without_readopting_or_resubmitting(execution):
    from .test_canvas_history import recover
    h,configure=execution;entered=Event();release=Event();runs=[]
    def run(ctx):
        runs.append(ctx.job_id);entered.set();assert release.wait(30);ctx.output(0,'text',b'late generated output')
    manager,results=configure(run)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    before=current(h.r,pid,node['id'])
    preview=delete_preview(h.r.projects.read(pid),[node['id']])
    deleted=h.r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[node['id']],
        'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions']))
    assert deleted['outcome']=='applied',deleted
    restored,_=recover(h.r,pid);assert restored['outcome']=='applied',restored
    node=current(h.r,pid,node['id'])
    assert node['runEpoch']>before['runEpoch'] and node['selectionRevision']>before['selectionRevision']
    release.set();final=done(h,pid,jid);assert final['status']=='succeeded',(manager.issues,final)
    state=h.r.projects.read(pid);decision=next(a for a in state['adoptionRecords'] if a['jobId']==jid)
    assert decision['outcome']=='retained' and 'RUN_SUPERSEDED' in decision['reasons']
    assert current(h.r,pid,node['id'])['currentResultVersionId'] is None
    redone,_=recover(h.r,pid,'redo');assert redone['outcome']=='applied',redone
    assert not h.r.projects.read(pid)['nodes'] and runs==[jid]
    assert len(h.r.projects.read(pid)['resultVersions'])==1
    cleaned(results,pid)


def test_generated_branch_after_undo_import_keeps_uploaded_history_and_checks_active_mode(execution):
    from .test_canvas_history import recover
    from .test_canvas_history_closure import imported
    from .test_node_content import png
    h,configure=execution
    manager,results=configure(lambda ctx:ctx.output(0,'image',png(32,18)))
    pid,node=target(h,'image');imported(h.r,pid,node['id'],png(18,32))
    uploaded=current(h.r,pid,node['id'])['currentResultVersionId']
    undone,_=recover(h.r,pid);assert undone['outcome']=='applied',undone
    _,jid=accepted(h,pid,current(h.r,pid,node['id']))
    final=done(h,pid,jid);assert final['status']=='succeeded',(manager.issues,final)
    state=h.r.projects.read(pid);node=current(h.r,pid,node['id'])
    assert node['binding']['role']=='generation' and node['currentResultVersionId']!=uploaded
    assert len(state['assets'])==len(state['resultVersions'])==2
    selected=h.r.commands.submit(request(pid,'node.select_result',{'nodeId':node['id'],'resultVersionId':uploaded},[version(node)]))
    assert selected['outcome']=='rejected' and selected['error']['code']=='RESULT_MODE_MISMATCH'
    assert current(h.r,pid,node['id'])['currentResultVersionId']==node['currentResultVersionId']
    cleaned(results,pid)


def test_layout_changes_do_not_prevent_adoption_and_candidate_order_is_stable(execution):
    h,configure=execution;entered=Event();release=Event()
    def run(ctx):
        ctx.output(2,'text',b'third');entered.set();assert release.wait(5)
        ctx.output(0,'text',b'first');ctx.output(1,'text',b'second')
    manager,results=configure(run)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    state=h.r.projects.read(pid);assert not state['resultVersions'] and not state['adoptionRecords']
    node=current(h.r,pid,node['id'])
    # Move/rename through an isolated owning transaction to avoid unrelated command details.
    with h.r.projects.open(pid).transaction() as tx:
        tx.update('nodes',{**node,'revision':node['revision']+1,'title':'moved title',
            'presentation':{**node['presentation'],'x':node['presentation']['x']+500}},node['revision'])
    release.set();final=done(h,pid,jid)
    assert final['status']=='succeeded',(manager.issues,final)
    state=h.r.projects.read(pid);selected=current(h.r,pid,node['id'])['currentResultVersionId']
    assert next(r for r in state['resultVersions'] if r['id']==selected)['outputIndex']==0
    assert [r['outputIndex'] for r in sorted(state['resultVersions'],key=lambda r:r['sequence'])]==[0,1,2]
    assert sum(a['outcome']=='adopted' for a in state['adoptionRecords'])==1
    assert all(a['reasons']==['OTHER_CANDIDATE_SELECTED'] for a in state['adoptionRecords'] if a['outcome']=='retained')
    cleaned(results,pid)


@pytest.mark.parametrize('fault',['failed','cancelled','interrupted','invalid'])
def test_partial_and_invalid_outputs_are_retained_without_automatic_adoption(execution,fault):
    h,configure=execution;entered=Event();release=Event()
    def run(ctx):
        ctx.output(0,'text',b'valid partial')
        if fault=='failed':raise ExecutionFailure('PRODUCER_FAILED','producer failed')
        if fault=='interrupted':raise ExecutionInterrupted()
        if fault=='invalid':ctx.output(1,'text',b'bad\xff')
        if fault=='cancelled':entered.set();assert release.wait(5);ctx.check_stop()
    manager,results=configure(run)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    if fault=='cancelled':
        assert entered.wait(5);value=job(h,pid,jid);manager.cancel(pid,jid,value['revision']);release.set()
    final=wait(h,pid,jid,lambda j:j['phase']=='outputs_registered' or j['status'] in TERMINAL)
    assert final['status']=={'failed':'failed','cancelled':'cancelled','interrupted':'interrupted','invalid':'failed'}[fault],(manager.issues,final)
    state=h.r.projects.read(pid)
    assert len(final['outputs'])==len(state['assets'])==len(state['resultVersions'])==1
    assert current(h.r,pid,node['id'])['currentResultVersionId'] is None
    assert state['adoptionRecords'][0]['outcome']=='retained'
    if fault=='invalid':
        assert final['error']['code']=='OUTPUT_VALIDATION_FAILED'
        assert [c['status'] for c in final['checkpoint']['outputChecks']]==['passed','failed']
    if fault=='failed':assert final['error']['code']=='PRODUCER_FAILED'
    cleaned(results,pid)


def test_recovery_registers_original_output_without_generator_or_live_model(execution):
    h,configure=execution;calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'original bytes')
    old,_=configure(run,consumer=False)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    wait(h,pid,jid,lambda j:j['phase']=='awaiting_registration');old.stop();h.r.projects.close_all()
    fresh,results=configure()
    final=done(h,pid,jid)
    assert final['status']=='succeeded' and calls==[jid],(fresh.issues,final)
    assert final['checkpoint']['attempt']==2  # Registration was explicitly reclaimed after restart.
    cleaned(results,pid)


@pytest.mark.parametrize('self_loop',[False,True])
def test_reference_baseline_and_self_loop_use_pre_adoption_content(execution,self_loop):
    h,configure=execution;entered=Event();release=Event()
    def run(ctx):entered.set();assert release.wait(8);ctx.output(0,'text',b'new generated content')
    manager,results=configure(run)
    pid,node=target(h)
    if self_loop:
        assert h.r.commands.submit(text_request(pid,node,'original self content'))['outcome']=='applied'
        upstream=current(h.r,pid,node['id'])
    else:upstream=source(h,pid,'original upstream')
    add(h.r,pid,upstream['id'],node['id']);node=current(h.r,pid,node['id'])
    _,jid=accepted(h,pid,node);assert entered.wait(5)
    if not self_loop:
        assert h.r.commands.submit(text_request(pid,upstream,'changed upstream'))['outcome']=='applied'
    release.set();final=done(h,pid,jid)
    assert final['status']=='succeeded',(manager.issues,final)
    state=h.r.projects.read(pid);decision=next(a for a in state['adoptionRecords'] if a['jobId']==jid)
    assert decision['outcome']==('adopted' if self_loop else 'retained')
    if not self_loop:assert 'INPUTS_CHANGED' in decision['reasons']
    snapshot=next(s for s in state['inputSnapshots'] if s['id']==final['inputSnapshotId'])
    generated=next(a for a in state['assets'] if a['provenance']['jobId']==jid)
    assert generated['provenance']['sourceAssets']==[snapshot['resolvedInputs'][0]['asset']]
    cleaned(results,pid)


def test_newer_run_retains_old_output_and_only_new_run_updates_selection(execution):
    h,configure=execution;entered=Event();release=Event();calls=[]
    def run(ctx):
        calls.append(ctx.job_id)
        if len(calls)==1:entered.set();assert release.wait(8)
        ctx.output(0,'text',ctx.job_id.encode())
    manager,results=configure(run)
    pid,node=target(h);_,first=accepted(h,pid,node);assert entered.wait(5)
    _,second=accepted(h,pid,current(h.r,pid,node['id']))
    release.set();done(h,pid,first);done(h,pid,second)
    state=h.r.projects.read(pid);old=next(a for a in state['adoptionRecords'] if a['jobId']==first)
    new=next(a for a in state['adoptionRecords'] if a['jobId']==second)
    assert old['outcome']=='retained' and 'RUN_SUPERSEDED' in old['reasons']
    assert new['outcome']=='adopted' and current(h.r,pid,node['id'])['runEpoch']==2
    cleaned(results,pid)


@pytest.mark.parametrize('table,event',[('records_assets','INSERT'),('records_resultVersions','INSERT'),
    ('records_adoptionRecords','INSERT'),('records_nodes','UPDATE'),('records_jobs','UPDATE'),('operations','INSERT')])
def test_registration_transaction_fault_rolls_back_and_recovers_original_ids(execution,monkeypatch,table,event):
    h,configure=execution;attempted=Event();calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'persisted before database commit')
    manager,results=configure(run)
    original=results._commit;observed=[]
    def commit(context,plan):
        session=h.r.projects.open(context.project_id)
        observed.append(deepcopy(plan))
        session.connection.execute(f'CREATE TEMP TRIGGER registration_fault BEFORE {event} ON "{table}" BEGIN SELECT RAISE(ABORT,\'fault\'); END')
        try:return original(context,plan)
        finally:attempted.set()
    monkeypatch.setattr(results,'_commit',commit)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert attempted.wait(8)
    wait(h,pid,jid,lambda j:manager.active_count==0)
    state=h.r.projects.read(pid)
    assert not state['assets'] and not state['resultVersions'] and not state['adoptionRecords']
    assert current(h.r,pid,node['id'])['selectionRevision']==0
    value=job(h,pid,jid)
    if table in {'records_jobs','operations'}:
        # The injected fault also blocks the error-state transaction. Keep the
        # last durable running state, fence controls and expose a host issue.
        assert value['status']=='running' and value['phase']=='awaiting_registration'
        assert {'projectId':pid,'code':'JOB_REGISTRATION_ERROR_PERSIST_FAILED'} in manager.issues
        assert all(not action['available'] for action in JobQueries(manager).observe(value,state)['actions'].values())
    else:
        assert value['status']=='interrupted' and value['checkpoint']['registrationError']
    planned=observed[0]['entries'][0]
    assert (h.r.projects.store.directory(pid)/'assets'/planned['asset']['id']).exists()
    report=h.r.assets.recover(pid,h.dispatcher)
    assert not any(item['code']=='UNREGISTERED_FILE' for item in report['items'])
    h.r.projects.open(pid).connection.execute('DROP TRIGGER registration_fault')
    monkeypatch.setattr(results,'_commit',original)
    manager.recover_project(pid)
    final=done(h,pid,jid)
    assert final['status']=='succeeded' and calls==[jid],(manager.issues,final)
    assert final['outputs'][0]['asset']['assetId']==planned['asset']['id']
    assert final['outputs'][0]['resultVersionId']==planned['resultVersionId']
    state=h.r.projects.read(pid);assert len(state['adoptionRecords'])==1
    saved=deepcopy(state);manager.recover_project(pid);assert h.r.projects.read(pid)==saved
    cleaned(results,pid)


def test_commit_before_cleanup_recovers_without_duplicate_adoption_or_file_resurrection(execution,monkeypatch):
    h,configure=execution;calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'committed before cleanup')
    manager,results=configure(run)
    original=results._cleanup
    def fail(*_):raise OSError('cleanup interrupted')
    monkeypatch.setattr(results,'_cleanup',fail)
    pid,node=target(h);_,jid=accepted(h,pid,node);done(h,pid,jid)
    wait(h,pid,jid,lambda j:manager.active_count==0)
    state=h.r.projects.read(pid);asset=state['assets'][0]
    assert list(results.directory(pid).glob('*.json')) and len(state['adoptionRecords'])==1
    # Users may delete a completed asset before leftover staging is recovered.
    from .test_asset_deletion import command as deletion_command
    receipt=h.r.commands.submit(deletion_command(h.r,pid,[asset['id']]))
    assert receipt['outcome']=='applied',receipt
    before=deepcopy(h.r.projects.read(pid))
    monkeypatch.setattr(results,'_cleanup',original)
    manager.recover_project(pid)
    assert h.r.projects.read(pid)==before and calls==[jid]
    assert not (h.r.projects.store.directory(pid)/'assets'/asset['id']).exists()
    cleaned(results,pid)


def test_user_edit_after_file_preparation_is_rechecked_in_adoption_transaction(execution,monkeypatch):
    h,configure=execution;prepared=Event();release=Event()
    manager,results=configure(lambda ctx:ctx.output(0,'text',b'generated before edit'))
    original=results._commit
    def commit(context,plan):prepared.set();assert release.wait(8);return original(context,plan)
    monkeypatch.setattr(results,'_commit',commit)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert prepared.wait(5)
    node=current(h.r,pid,node['id'])
    assert h.r.commands.submit(text_request(pid,node,'user edit during registration'))['outcome']=='applied'
    selected=current(h.r,pid,node['id'])['currentResultVersionId'];release.set()
    assert done(h,pid,jid)['status']=='succeeded'
    assert current(h.r,pid,node['id'])['currentResultVersionId']==selected
    decision=next(a for a in h.r.projects.read(pid)['adoptionRecords'] if a['jobId']==jid)
    assert decision['outcome']=='retained' and 'SELECTION_CHANGED' in decision['reasons']
    cleaned(results,pid)


def test_shutdown_fences_registration_and_new_host_recovers_same_output(execution,monkeypatch):
    h,configure=execution;prepared=Event();release=Event();calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'only execution')
    manager,results=configure(run);original=results._commit
    def commit(context,plan):prepared.set();assert release.wait(8);return original(context,plan)
    monkeypatch.setattr(results,'_commit',commit)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert prepared.wait(5)
    assert not manager.stop(timeout=.01)
    fresh,recovered=configure()
    assert done(h,pid,jid)['status']=='succeeded'
    before=deepcopy(h.r.projects.read(pid));release.set();assert manager.stop(timeout=2)
    assert h.r.projects.read(pid)==before and calls==[jid]
    assert len(before['adoptionRecords'])==1
    cleaned(recovered,pid)


@pytest.mark.parametrize('kind,body',[('text',b'  \n'),('text',b'bad\xff'),('image',b'bad image'),
                                   ('video',b'bad video'),('audio',b'bad audio')])
def test_invalid_complete_output_fails_without_registering_asset_or_result(execution,kind,body):
    h,configure=execution
    manager,results=configure(lambda ctx:ctx.output(0,kind,body))
    pid,node=target(h,kind);_,jid=accepted(h,pid,node);final=done(h,pid,jid)
    assert final['status']=='failed' and final['error']['code']=='OUTPUT_VALIDATION_FAILED',(manager.issues,final)
    state=h.r.projects.read(pid)
    assert not state['assets'] and not state['resultVersions'] and not state['adoptionRecords']
    assert final['checkpoint']['outputChecks'][0]['status']=='failed'
    cleaned(results,pid)


def test_pending_plan_tampering_never_registers_wrong_asset(execution,monkeypatch):
    h,configure=execution;attempted=Event();calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'original')
    manager,results=configure(run);original=h.r.assets.publish_verified_file
    def fail(*args):attempted.set();raise OSError('publish interrupted')
    monkeypatch.setattr(h.r.assets,'publish_verified_file',fail)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert attempted.wait(5)
    wait(h,pid,jid,lambda j:manager.active_count==0)
    path=results.directory(pid)/(jid+'.json');raw=path.read_bytes();plan=json.loads(raw)
    plan['entries'][0]['asset']['provenance']['originNode']['titleAtCreation']='tampered'
    path.write_text(json.dumps(plan))
    monkeypatch.setattr(h.r.assets,'publish_verified_file',original)
    with pytest.raises(ContractError,match='INVALID_PUBLICATION'):manager.recover_project(pid)
    assert not h.r.projects.read(pid)['assets'] and calls==[jid]
    path.write_bytes(raw);manager.recover_project(pid)
    assert done(h,pid,jid)['status']=='succeeded'
    cleaned(results,pid)


def test_hard_kill_between_file_publication_and_database_commit_recovers_without_regeneration(execution,tmp_path):
    h,configure=execution;calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'bytes survive process kill')
    manager,_=configure(run,consumer=False)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    wait(h,pid,jid,lambda j:j['phase']=='awaiting_registration');manager.stop();h.r.projects.close_all()
    ready=tmp_path/'published-before-commit'
    code='''import sys,time
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
r=create_runtime()
def pause(context,plan):
    Path(sys.argv[1]).write_text(plan['entries'][0]['asset']['id'])
    time.sleep(120)
r.jobs.output_consumer._commit=pause
r.jobs.start()
'''
    child=subprocess.Popen([sys.executable,'-c',code,str(ready)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        deadline=monotonic()+15
        while not ready.exists() and child.poll() is None and monotonic()<deadline:sleep(.05)
        assert ready.exists(),child.communicate(timeout=1) if child.poll() is not None else 'child did not publish'
        asset_id=ready.read_text();assert (h.r.projects.store.directory(pid)/'assets'/asset_id).exists()
        child.kill();child.wait(timeout=5)
        fresh,results=configure()
        final=done(h,pid,jid)
        assert final['status']=='succeeded' and final['outputs'][0]['asset']['assetId']==asset_id,(fresh.issues,final)
        assert calls==[jid] and len(h.r.projects.read(pid)['adoptionRecords'])==1
        cleaned(results,pid)
    finally:
        if child.poll() is None:child.kill();child.wait(timeout=5)


def test_completed_output_is_available_to_actual_cli_after_host_restart(execution,tmp_path):
    from opendirector_connection.control import HostControl
    h,configure=execution
    manager,results=configure(lambda ctx:ctx.output(0,'text',b'CLI reads actual generated bytes'))
    pid,node=target(h);command,jid=accepted(h,pid,node);final=done(h,pid,jid);cleaned(results,pid)
    asset_id=final['outputs'][0]['asset']['assetId'];result_id=final['outputs'][0]['resultVersionId']
    original=tmp_path/'accepted.json';original.write_text(json.dumps(command))
    manager.stop();h.r.projects.close_all()
    host=HostControl()
    def cli(*args,payload=None):
        process=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=json.dumps(payload) if payload else None,
                               capture_output=True,text=True,timeout=30)
        assert process.returncode==0,(process.stdout,process.stderr)
        return json.loads(process.stdout)
    try:
        host.start(timeout=30)
        detail=cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'node.result_detail',
            'payload':{'nodeId':node['id'],'resultVersionId':result_id}})
        assert detail['evidenceState']=='recorded' and detail['assetStatus']=='available'
        assert cli('command','retry','--file',str(original))['jobIds']==[jid]
        destination=tmp_path/'generated.txt'
        cli('asset','download','--project',pid,'--asset',asset_id,'--output',str(destination))
        assert destination.read_bytes()==b'CLI reads actual generated bytes'
    finally:host.stop(timeout=20)


@pytest.mark.parametrize('cancel',[False,True])
def test_existing_output_with_unknown_remote_facts_registers_but_waits_for_reconciliation(execution,cancel):
    h,configure=execution;entered=Event();calls=[]
    def run(ctx):
        calls.append('submit');ctx.submission('submitting')
        if cancel:ctx.submission('accepted','original-remote')
        ctx.output(0,'text',b'available bytes with unsettled remote facts')
        if cancel:
            entered.set()
            deadline=monotonic()+8
            while not ctx.cancel_requested and monotonic()<deadline:sleep(.02)
            ctx.check_stop()
    def reconcile(_snapshot,_job):
        calls.append('reconcile')
        return {'remoteCancellation':'confirmed'} if cancel else {'submission':{'state':'accepted','remoteTaskId':'original-remote'}}
    manager,results=configure(run,capabilities={'cancel':True,'reconcile':True,'resumeModes':['poll_remote']},reconcile=reconcile)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    if cancel:
        assert entered.wait(5);value=job(h,pid,jid);manager.cancel(pid,jid,value['revision'])
    retained=wait(h,pid,jid,lambda j:j['phase']=='awaiting_reconciliation' and j['outputs'])
    wait(h,pid,jid,lambda j:manager.active_count==0)
    assert retained['status']=='interrupted' and current(h.r,pid,node['id'])['currentResultVersionId'] is None
    assert not h.r.assets.deletions.preview(h.r.projects.read(pid),[retained['outputs'][0]['asset']['assetId']])['allowed']
    observed=manager.reconcile(pid,jid,retained['revision'])
    manager.resume(pid,jid,observed['revision'])
    final=done(h,pid,jid)
    assert final['status']==('cancelled' if cancel else 'succeeded'),(manager.issues,final)
    assert calls==['submit','reconcile'] and len(h.r.projects.read(pid)['adoptionRecords'])==1
    assert current(h.r,pid,node['id'])['currentResultVersionId'] is None
    cleaned(results,pid)


def test_legacy_recovery_hint_without_execution_identity_or_file_never_crashes_startup(execution):
    h,configure=execution
    old,_=configure(lambda ctx:None,start=False,consumer=False)
    pid,node=target(h);_,jid=accepted(h,pid,node);value=job(h,pid,jid)
    with h.r.projects.open(pid).transaction() as tx:
        tx.update('jobs',{**value,'revision':value['revision']+1,'status':'running','startedAt':value['acceptedAt'],
            'checkpoint':{'stage':'old_registration','attempt':1,'recovery':{'mode':'register_outputs','publicationIds':[jid]}}},value['revision'])
    old.stop();fresh,_=configure()
    restored=job(h,pid,jid)
    assert restored['status']=='interrupted' and not restored['outputs']
    assert {'projectId':pid,'code':'JOB_RECOVERY_BASIS_MISSING'} in fresh.issues
    assert not h.r.projects.read(pid)['assets']


def test_late_polled_outputs_preserve_prior_failed_checks_and_do_not_fake_success(execution):
    h,configure=execution;calls=[]
    def run(ctx):
        calls.append(ctx.mode)
        if ctx.mode is None:
            ctx.submission('submitting');ctx.submission('accepted','original-remote')
            ctx.output(0,'text',b'invalid\xff');ctx.output(2,'text',b'early valid')
            raise ExecutionInterrupted()
        assert ctx.mode=='poll_remote'
        ctx.output(1,'text',b'late valid')
    manager,results=configure(run,capabilities={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']},
        reconcile=lambda _s,_j:{'submission':{'state':'accepted','remoteTaskId':'original-remote'}})
    pid,node=target(h);_,jid=accepted(h,pid,node)
    partial=wait(h,pid,jid,lambda j:j['phase']=='outputs_registered' and j['outputs'])
    wait(h,pid,jid,lambda j:manager.active_count==0)
    observed=manager.reconcile(pid,jid,partial['revision']);manager.resume(pid,jid,observed['revision'])
    final=done(h,pid,jid)
    assert final['status']=='failed' and final['error']['code']=='OUTPUT_VALIDATION_FAILED',(manager.issues,final)
    assert calls==[None,'poll_remote']
    assert [(c['outputIndex'],c['status']) for c in final['checkpoint']['outputChecks']]==[(0,'failed'),(1,'passed'),(2,'passed')]
    assert len(final['outputs'])==2 and current(h.r,pid,node['id'])['currentResultVersionId'] is None
    cleaned(results,pid)

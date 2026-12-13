"""Queue capacity is atomic across public commands and durable plan handoffs."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import httpx
from .test_motion import runtime,submit
from .test_text_generation import configure,save
from .test_references import create
from .test_generation_access import submission
from .test_task_plans import plan,step,done


def limits(r,**options):
    value=replace(r.jobs.resources.policy,**options)
    r.jobs.resources.policy=value;r.commands.admission.policy=value


def configured(r,pid,model):
    node=create(r,pid);save(r,pid,node,model,[dict(type='text',text='容量隔离测试')]);return node


def test_global_and_project_limits_preserve_state_and_original_replay(runtime):
    r=runtime;limits(r,pending=2,project_pending=1);model=configure(r)
    pids=[r.projects.create('容量'+str(i))['id'] for i in range(3)]
    nodes=[configured(r,p,model) for p in pids];extra=configured(r,pids[0],model)
    command=submission(r,pids[0],nodes[0]['id']);first=r.commands.submit(command)
    assert first['outcome']=='accepted',first
    local=r.commands.submit(submission(r,pids[0],extra['id']));assert local['error']['code']=='PROJECT_TASK_QUEUE_FULL'
    assert r.commands.submit(submission(r,pids[1],nodes[1]['id']))['outcome']=='accepted'
    before=r.projects.read(pids[2]);full=r.commands.submit(submission(r,pids[2],nodes[2]['id']))
    assert full['error']['code']=='TASK_QUEUE_FULL' and r.projects.read(pids[2])==before
    assert r.commands.submit(command)==first and not r.commands.admission.reservations
    job=r.projects.read(pids[0])['jobs'][0]
    cancelled=submit(r,pids[0],'job.cancel',dict(jobId=job['id']),[dict(objectType='job',id=job['id'],revision=job['revision'])])
    assert cancelled['outcome']=='applied'
    assert r.commands.submit(submission(r,pids[2],nodes[2]['id']))['outcome']=='accepted'


def test_concurrent_cross_project_submissions_never_exceed_capacity(runtime):
    r=runtime;limits(r,pending=3,project_pending=3);model=configure(r)
    pids=[r.projects.create('并发'+str(i))['id'] for i in range(4)]
    commands=[submission(r,pid,configured(r,pid,model)['id']) for pid in pids for _ in range(2)]
    with ThreadPoolExecutor(max_workers=8) as pool:receipts=list(pool.map(r.commands.submit,commands))
    assert sum(v['outcome']=='accepted' for v in receipts)==3,receipts
    assert all(v['outcome']=='accepted' or v['error']['code']=='TASK_QUEUE_FULL' for v in receipts)
    assert sum(len(r.projects.read(p)['jobs']) for p in pids)==3
    assert not r.commands.admission.reservations


def test_full_queue_rejects_before_export_placeholder_and_download_quota(runtime,monkeypatch):
    from .test_motion import new_node,edit,sample
    from .test_motion_stage4_admission import enabled,request
    r=runtime;limits(r,pending=1,project_pending=1);model=configure(r)
    pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));enabled(r)
    text=configured(r,pid,model);assert r.commands.submit(submission(r,pid,text['id']))['outcome']=='accepted'
    before=r.projects.read(pid);out=r.commands.submit(request(r,pid,nid))
    assert out['error']['code']=='TASK_QUEUE_FULL' and r.projects.read(pid)==before
    calls=[];monkeypatch.setattr(r.downloads.store,'reserve',lambda *args:calls.append(args))
    out=submit(r,pid,'asset.import_url',dict(url='https://example.com/sample.mp4',scopeId=str(uuid4())))
    assert out['error']['code']=='TASK_QUEUE_FULL' and not calls and r.projects.read(pid)==before


def test_plan_reserves_steps_atomically_and_hands_slots_to_children(runtime):
    from .test_models import sse
    r=runtime;limits(r,pending=2,project_pending=2,workers=1);model=configure(r);pid=r.projects.create('交接')['id']
    nodes=[configured(r,pid,model) for _ in range(3)]
    steps=[step(submission(r,pid,n['id']),'s'+str(i)) for i,n in enumerate(nodes)]
    too_many=plan(r,pid,steps);assert too_many['error']['code']=='TASK_QUEUE_FULL' and not r.projects.read(pid)['jobs']
    r.models.adapter.transport=httpx.MockTransport(lambda request:sse('完成'))
    receipt=plan(r,pid,steps[:2]);assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='succeeded',job
    assert len(r.projects.read(pid)['jobs'])==3 and not r.commands.admission.reservations


def test_workspace_pressure_and_temporary_download_bytes_are_global(runtime):
    import pytest
    from opendirector_contracts import ContractError
    r=runtime;limits(r,working_disk_mb=1)
    pids=[r.projects.create('空间'+str(i))['id'] for i in range(2)]
    for pid in pids:
        directory=r.projects.store.directory(pid)/'staging'/'render-downloads';directory.mkdir(parents=True,exist_ok=True)
        (directory/'sample.mp4').write_bytes(b'x'*(600*1024))
    budget=r.jobs.work_budget;assert budget.footprint(refresh=True)>=1200*1024
    assert budget.download_bytes()==1200*1024
    with pytest.raises(ContractError,match='TEMP_WORKSPACE_BUDGET'):budget.check(pids[0])
    (r.projects.store.directory(pids[1])/'staging'/'render-downloads'/'sample.mp4').unlink()
    budget.footprint(refresh=True);budget.check(pids[0])


def corrupt_second_snapshot(r, pid, jobs):
    import json
    from opendirector_backend.infrastructure.project_store import connect
    path = r.projects.store.directory(pid) / 'project.sqlite3'
    with connect(path) as connection:
        identity = connection.execute('SELECT id FROM records_inputSnapshots ORDER BY rowid LIMIT 1 OFFSET 1').fetchone()[0]
        row = connection.execute('SELECT payload FROM records_inputSnapshots WHERE id=?', (identity,)).fetchone()
        value = json.loads(row[0])
        value['configuration'] = {'type': 'timeline_render'}
        connection.execute('UPDATE records_inputSnapshots SET payload=? WHERE id=?', (json.dumps(value), identity))
    # The light listing sees the first valid format; full reads reject history.
    assert pid in {p['id'] for p in r.projects.list_projects()['projects']}


def test_settled_project_with_invalid_unrelated_history_does_not_block_other_projects(runtime):
    import pytest
    from opendirector_contracts import ContractError
    r = runtime
    limits(r, pending=1, project_pending=1)
    model = configure(r)
    old = r.projects.create('失效历史但任务已结算')['id']
    for _ in range(2):
        target = configured(r, old, model)
        receipt = r.commands.submit(submission(r, old, target['id']))
        assert receipt['outcome'] == 'accepted', receipt
        job = next(j for j in r.projects.read(old)['jobs'] if j['id'] == receipt['jobIds'][0])
        assert submit(r, old, 'job.cancel', {'jobId':job['id']}, [{'objectType':'job','id':job['id'],'revision':job['revision']}])['outcome'] == 'applied'
    jobs = r.projects.read(old)['jobs']
    corrupt_second_snapshot(r, old, jobs)
    with pytest.raises(ContractError):r.projects.read(old)
    # A global temporary-delivery sweep must not decode unrelated snapshots.
    r.jobs.output_consumer.downloads.cleanup(old)
    with pytest.raises(ContractError):r.projects.read(old)
    pid = r.projects.create('正常工程')['id']
    target = configured(r, pid, model)
    assert r.commands.submit(submission(r, pid, target['id']))['outcome'] == 'accepted'
    another = configured(r, pid, model)
    assert r.commands.submit(submission(r, pid, another['id']))['error']['code'] == 'TASK_QUEUE_FULL'
    with pytest.raises(ContractError):r.projects.read(old)


def test_invalid_project_with_unsettled_jobs_still_blocks_global_admission(runtime):
    import pytest
    from opendirector_contracts import ContractError
    r = runtime
    model = configure(r)
    old = r.projects.create('失效历史且仍有任务')['id']
    for _ in range(2):
        target = configured(r, old, model)
        assert r.commands.submit(submission(r, old, target['id']))['outcome'] == 'accepted'
    jobs = r.projects.read(old)['jobs']
    corrupt_second_snapshot(r, old, jobs)
    pid = r.projects.create('不能忽略旧任务名额')['id']
    target = configured(r, pid, model)
    before = r.projects.read(pid)
    receipt = r.commands.submit(submission(r, pid, target['id']))
    assert receipt['outcome'] == 'rejected' and receipt['error']['code'] == 'TASK_QUEUE_CENSUS_UNAVAILABLE'
    assert r.projects.read(pid) == before
    with pytest.raises(ContractError):r.projects.read(old)

"""Production video polling yields workers and retains uncertain remote quota."""
from dataclasses import replace
from time import sleep
import httpx
from .test_motion import runtime
from .test_video_generation import configure,save
from .test_text_generation import configure as text_model,save as save_text
from .test_models import sse
from .test_references import create
from .test_generation_access import submission
from .test_task_plans import done


def policy(r,**values):
    p=replace(r.jobs.resources.policy,request_interval_seconds=0,**values)
    r.jobs.resources.policy=p;r.commands.admission.policy=p


def text_target(r,pid):
    config=text_model(r);node=create(r,pid);save_text(r,pid,node,config,[dict(type='text',text='独立任务')]);return node


def test_remote_video_waits_do_not_block_text_and_stop_preserves_original_ids(runtime,monkeypatch):
    from opendirector_backend.modules.models.video_generation import VideoExecution
    monkeypatch.setattr(VideoExecution,'poll_interval',.05)
    r=runtime;policy(r,workers=1,remote_tasks=2,connection_remote_tasks=2)
    config=configure(r);pid=r.projects.create('远端与本地并行')['id'];nodes=[create(r,pid,'video') for _ in range(3)]
    for n in nodes:assert save(r,pid,n,config)['outcome']=='applied'
    text=text_target(r,pid);posts=[]
    def response(request):
        if request.url.path.endswith('/video_generation'):
            posts.append(request);return httpx.Response(200,json=dict(task_id='original-'+str(len(posts))))
        if '/query/video_generation/' in request.url.path:
            return httpx.Response(200,json=dict(task=dict(id=request.url.path.rsplit('/',1)[1],status='running')))
        return sse('独立正文')
    r.models.adapter.transport=httpx.MockTransport(response);r.jobs.start()
    receipts=[r.commands.submit(submission(r,pid,n['id'])) for n in nodes]
    for receipt in receipts:assert receipt['outcome']=='accepted',receipt
    out=r.commands.submit(submission(r,pid,text['id']));job=done(r,pid,out['jobIds'][0]);assert job['status']=='succeeded',job
    sleep(.15);state=r.projects.read(pid)
    assert len(posts)==2 and next(j for j in state['jobs'] if j['id']==receipts[2]['jobIds'][0])['status']=='queued'
    ids={j['id']:j['submission']['remoteTaskId'] for j in state['jobs'] if j['kind']=='generation' and j['submission']['remoteTaskId']}
    assert len(ids)==2 and r.jobs.resources.used['remote']==2
    r.jobs.stop()
    assert not any(r.jobs.resources.used.values())
    after={j['id']:j for j in r.projects.read(pid)['jobs']}
    assert all(after[jid]['status']=='interrupted' and after[jid]['submission']['remoteTaskId']==identity for jid,identity in ids.items())
    assert len(posts)==2


def test_unknown_submission_keeps_remote_capacity_and_independent_work_progresses(runtime):
    r=runtime;policy(r,workers=2,remote_tasks=1,connection_remote_tasks=1)
    config=configure(r);pid=r.projects.create('未知远端配额')['id'];nodes=[create(r,pid,'video') for _ in range(2)]
    for n in nodes:assert save(r,pid,n,config)['outcome']=='applied'
    text=text_target(r,pid);posts=[]
    def response(request):
        if request.url.path.endswith('/video_generation'):
            posts.append(request);raise httpx.ReadTimeout('controlled unknown',request=request)
        return sse('独立正文')
    r.models.adapter.transport=httpx.MockTransport(response);r.jobs.start()
    first=r.commands.submit(submission(r,pid,nodes[0]['id']));unknown=done(r,pid,first['jobIds'][0])
    assert unknown['status']=='interrupted' and unknown['submission']['state']=='unknown',unknown
    second=r.commands.submit(submission(r,pid,nodes[1]['id']));other=r.commands.submit(submission(r,pid,text['id']))
    assert done(r,pid,other['jobIds'][0])['status']=='succeeded'
    assert len(posts)==1 and r.jobs.resources.used['remote']==1
    assert next(j for j in r.projects.read(pid)['jobs'] if j['id']==second['jobIds'][0])['status']=='queued'

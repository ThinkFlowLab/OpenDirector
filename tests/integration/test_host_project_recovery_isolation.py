"""A broken persisted project must not prevent the real host from becoming ready."""
import json
import sqlite3
from copy import deepcopy
from opendirector_local.bootstrap import create_runtime
from opendirector_connection.control import HostControl
from opendirector_local.platform import LinuxHostPlatform,WorkspaceState
from .test_task_closure import TaskHost,eventually
from tests.e2e.test_node_content import command,png
from tests.e2e.test_node_toolbar import imported
from tests.e2e.test_timeline_editor import read,edit
from packages.backend.tests.test_timeline_commands import make,source,edit as local_edit
from packages.backend.tests.test_node_content import request,version
from tests.support.project_recovery import repair_project,read_state


def test_launch_reports_invalid_snapshot_and_valid_project_can_render(tmp_path):
    r=create_runtime();bad=r.projects.create('旧快照校验失败')['id'];good=r.projects.create('正常工程')['id']
    try:
        r.jobs.start()
        nid=make(r,bad);text=source(r,bad)
        assert local_edit(r,bad,nid,dict(key='add',sourceNodeId=text['id']),[version(text)])['outcome']=='applied'
        base=r.queries.execute(dict(contractVersion=1,projectId=bad,query='timeline.get',payload=dict(nodeId=nid)))
        assert r.commands.submit(request(bad,'timeline.render',dict(nodeId=nid,delivery='video_node'),base['expectedVersions']))['outcome']=='accepted'
        eventually(lambda:r.projects.read(bad)['jobs'][0],lambda j:j['status'] in {'succeeded','failed'},timeout=40)
        assert r.projects.read(bad)['jobs'][0]['status']=='succeeded'
        path=r.projects.store.directory(bad)/'project.sqlite3'
    finally:r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()
    with sqlite3.connect(path) as c:
        sid,raw=c.execute('SELECT id,payload FROM records_inputSnapshots').fetchone();row=json.loads(raw)
        row['configuration'].pop('delivery')
        c.execute('UPDATE records_inputSnapshots SET payload=? WHERE id=?',(json.dumps(row,ensure_ascii=False),sid))
        # Reproduce missing metadata on a genuinely completed export.
        job_id,raw=c.execute('SELECT id,payload FROM records_jobs').fetchone();job=json.loads(raw)
        job.pop('outputNodeId')
        c.execute('UPDATE records_jobs SET payload=? WHERE id=?',(json.dumps(job),job_id))
        oid,raw=c.execute("SELECT operation_id,payload FROM operations WHERE json_extract(payload,'$.request.command')='timeline.render'").fetchone()
        operation=json.loads(raw);operation['request']['payload'].pop('delivery')
        from opendirector_backend.kernel.commands import request_fingerprint
        operation['requestFingerprint']=request_fingerprint(operation['request'])
        c.execute('UPDATE operations SET request_fingerprint=?,payload=? WHERE operation_id=?',
                  (operation['requestFingerprint'],json.dumps(operation),oid))
    WorkspaceState(r.paths.application_paths(),LinuxHostPlatform()).save({'formatVersion':1,'projectIds':[bad,good]})
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();status=HostControl().status()
        assert status['state']=='ready' and {'projectId':bad,'code':'SCHEMA_VALIDATION_FAILED'} in status['issues']
        c.enter_workspace(good)
        image=imported(c,good,'image',png(160,90),'healthy.png',100,100)
        nid=command(c,good,'timeline.create',dict(position=dict(x=600,y=300)))['location']['nodeId']
        edit(c,good,nid,dict(key='add',sourceNodeId=image));base=read(c,good,nid)
        receipt=command(c,good,'timeline.render',dict(nodeId=nid,delivery='video_node'),base['expectedVersions'])
        detail=eventually(lambda:c.query(dict(contractVersion=1,projectId=good,query='job.get',payload=dict(jobId=receipt['jobIds'][0]))),
            lambda q:q['task']['job']['status'] in {'succeeded','failed','interrupted'})
        assert detail['task']['job']['status']=='succeeded',detail['task']['job']
    finally:host.stop()
    # The explicit maintenance operation preserves nodes/history and is idempotent.
    registry=r.projects.store.registry
    with sqlite3.connect(path) as db:before=deepcopy(read_state(db,registry))
    repaired=repair_project(path,registry)
    assert repaired==dict(projectId=bad,snapshots=1,jobs=1,operations=1)
    with sqlite3.connect(path) as db:
        after=read_state(db,registry);registry.validate(after)
        assert all(after[k]==before[k] for k in before if k not in {'jobs','inputSnapshots'})
    assert repair_project(path,registry)==dict(projectId=bad,snapshots=0,jobs=0,operations=0)

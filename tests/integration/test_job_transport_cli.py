import json
import subprocess
import sys
from uuid import uuid4

import pytest
from opendirector_connection.control import HostControl
from opendirector_cli.client import LocalClient
from ..job_support import seed_tasks


def cli(*args,code=0):
    process=subprocess.run([sys.executable,'-m','opendirector_cli',*args],capture_output=True,text=True,timeout=40)
    assert process.returncode==code,(process.stdout,process.stderr)
    return json.loads(process.stdout)


def test_real_cli_queries_controls_wait_and_original_replay_across_restart(tmp_path):
    pid,rows=seed_tasks();host=HostControl()
    try:
        host.start(timeout=30);client=LocalClient()
        listing=cli('job','list','--project',pid,'--limit','2');assert len(listing['items'])==2
        next_page=cli('job','list','--project',pid,'--after',json.dumps(listing['nextCursor']))
        assert len(next_page['items'])==2
        completed=cli('job','get',rows['已完成任务']['jobId'],'--project',pid)
        assert completed['task']['job']['status']=='succeeded' and completed['adoptions'][0]['outcome']=='adopted'
        value=cli('job','get',rows['待处理任务一']['jobId'],'--project',pid);job=value['task']['job']
        assert not value['task']['actions']['resume']['available'] and value['task']['actions']['cancel']['available']
        before=client.snapshot(pid)
        waited=cli('job','wait',job['id'],'--project',pid,'--after-revision',str(job['revision']),'--wait-ms','15')
        assert waited['timedOut'] and client.snapshot(pid)==before
        operation_id=str(uuid4())
        args=('job','cancel',job['id'],'--project',pid,'--expected-revision',str(job['revision']),'--operation-id',operation_id)
        receipt=cli(*args);assert receipt['outcome']=='applied'
        assert cli(*args)==receipt
        stale=cli('job','cancel',job['id'],'--project',pid,'--expected-revision',str(job['revision']),code=3)
        assert stale['error']['code']=='VERSION_CONFLICT'
        final=cli('job','get',job['id'],'--project',pid);assert final['task']['job']['status']=='cancelled'
        assert not cli('job','wait',job['id'],'--project',pid,'--after-revision',str(final['task']['job']['revision']),'--wait-ms','30000')['timedOut']
        host.stop(timeout=20);host.start(timeout=30)
        assert cli(*args)==receipt
        assert cli('job','get',job['id'],'--project',pid)['task']['job']['status']=='cancelled'
        assert len(cli('job','list','--project',pid,'--bucket','attention')['items'])==1
        assert next(c for c in LocalClient().read('/api/v1/capabilities','CapabilityCatalog')['capabilities'] if c['key']=='creation.submit')['availability']['available']
    finally:host.stop(timeout=20)

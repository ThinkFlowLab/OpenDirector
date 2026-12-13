"""Bounded same-host API workload, separate from full runtime reconstruction."""

from tests.support.artifacts import artifact_directory
import json
from pathlib import Path
from threading import active_count
import time
from uuid import uuid4

from tests.integration.test_harmony_agent_5c import product_host
from tests.integration.test_harmony_workbench_5e import command

ROOT=Path(__file__).resolve().parents[2]


def test_same_host_twenty_project_switch_read_download_cycles_have_bounded_resources(tmp_path):
    calls=[]
    def provider(body):calls.append(body);raise AssertionError('No generation requested')
    def sample(cycle):
        rss=int(next(s.split()[1] for s in Path('/proc/self/status').read_text().splitlines() if s.startswith('VmRSS:')))
        return dict(cycle=cycle,fdCount=len(list(Path('/proc/self/fd').iterdir())),threadCount=active_count(),rssKiB=rss)
    # Bounds fixed before the workload: FD +4, threads +2, RSS +32 MiB.
    metrics=[];started=time.monotonic()
    with product_host(tmp_path,provider) as (r,c,link):
        pid=c.enter_workspace()['workspace']['projectId']
        other=command(c,None,'project.create',dict(name='连续切换的另一工程'))['projectId']
        nid=command(c,pid,'node.create',dict(kind='text',position=dict(x=0,y=0)))['location']['nodeId']
        node=next(n for n in c.snapshot(pid)['nodes'] if n['id']==nid)
        receipt=command(c,pid,'node.save_text',dict(nodeId=nid,text='同一宿主连续读取正文',format='plain',baseResultVersionId=node['currentResultVersionId'],baseSelectionRevision=node['selectionRevision'],importToken=None),[dict(objectType='node',id=nid,revision=node['revision'])])
        asset=next(x['id'] for x in receipt['changes'] if x['objectType']=='asset')
        model=c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=0,testToken=None,
            config=dict(id=None,kind='text',providerId='deepseek',modelName='retained-test',keyAction='replace',apiKey='isolated-steady-key')))['catalog']
        expected=c.snapshot(pid);target=tmp_path/'steady.txt'
        c.download(pid,asset,target);target.unlink();metrics.append(sample(0))
        for cycle in range(1,21):
            c.enter_workspace(other);c.enter_workspace(pid)
            assert c.snapshot(pid)==expected and c.model_list()==model
            c.download(pid,asset,target);assert target.read_text()=='同一宿主连续读取正文';target.unlink()
            assert r.processes.observation()['children']==[]
            metrics.append(sample(cycle))
        assert max(m['fdCount'] for m in metrics)<=metrics[0]['fdCount']+4,metrics
        assert max(m['threadCount'] for m in metrics)<=metrics[0]['threadCount']+2,metrics
        assert max(m['rssKiB'] for m in metrics)<=metrics[0]['rssKiB']+32768,metrics
        assert not calls
    (artifact_directory('harmony-7cdef')/'steady.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,sameHost=True,cycles=20,elapsedSeconds=round(time.monotonic()-started,3),metrics=metrics,limits=dict(fdIncrease=4,threadIncrease=2,rssIncreaseKiB=32768),externalModelRequests=0,longTermStabilityClaim=False),indent=2)+'\n')

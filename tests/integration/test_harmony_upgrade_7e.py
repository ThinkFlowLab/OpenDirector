"""Actual prior HNP data -> current shared services; bounded restart/resource run."""

from tests.support.artifacts import artifact_directory
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from threading import active_count
import time
from zipfile import ZipFile

from tests.integration.test_harmony_agent_5c import product_host
from tests.integration.test_harmony_workbench_5e import native_host

ROOT=Path(__file__).resolve().parents[2]
OUT=artifact_directory('harmony-7cdef')


def test_prior_signed_hnp_data_survives_upgrade_and_twelve_host_cycles(tmp_path):
    site=tmp_path/'prior-vendor';site.mkdir()
    # Minimal first-party sources extracted from the prior signed HNP. The HAP,
    # native runtime and historical media are deliberately not test dependencies.
    from hashlib import sha256
    archive=ROOT/'tests/fixtures/harmony/prior-025-python.zip'
    provenance=json.loads(archive.with_suffix('.json').read_text())
    assert sha256(archive.read_bytes()).hexdigest()==provenance['fixtureSha256']
    with ZipFile(archive) as vendor:
        for name in vendor.namelist():
            rel=Path(name);assert not rel.is_absolute() and '..' not in rel.parts
            path=site/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(vendor.read(name))
    subprocess.run([sys.executable,'-I',str(ROOT/'tests/fixtures/harmony/upgrade_seed_025.py'),str(site),str(tmp_path)],check=True,timeout=60)
    old=json.loads((tmp_path/'upgrade-baseline.json').read_text()); calls=[]; metrics=[]; started=time.monotonic()
    # Predeclared bounds: 12 full host reconstructions; FD <= first+4, final
    # threads <= first+2, process RSS increase <= 32 MiB. Not a long soak test.
    def provider(body): calls.append(body);raise AssertionError('Upgrade must not submit a model request')
    # Validate the retained private journal via its original service port.
    with product_host(tmp_path,provider) as (r,c,link):
        assert r.requests.get(old['request']['id'])==old['request']
        assert r.skills.action(old['skillRequest'])==old['skill']
    source=ROOT/'apps/harmony/entry/src/main/cpp';binary=tmp_path/'owner'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(source),str(ROOT/'tests/fixtures/harmony/native-tests/host_liveness_integration.cpp'),str(source/'host_supervisor.cpp'),str(source/'probe_runner.cpp'),'-o',str(binary)],check=True)
    wrapper='''import runpy
from pathlib import Path
import opendirector_local.harmony_workbench as composition
class Vault:
 def read(self,alias):return Path(KEY_PATH).read_bytes()
 def create(self,alias,key):raise AssertionError('Must retain old test master key')
original=composition.create_workbench_runtime
def create(*args,**kwargs):
 kwargs['credential_vault']=Vault()
 return original(*args,**kwargs)
composition.create_workbench_runtime=create
runpy.run_path(str(Path(__file__).with_name('runtime_host.py')),run_name='__main__')
'''.replace('KEY_PATH',repr(str(tmp_path/'isolated-test-vault.key')))
    for cycle in range(12):
        with native_host(tmp_path,binary,entry_wrapper=wrapper) as (c,record,owner,state):
            pid=old['projectId'];c.enter_workspace(pid)
            assert c.snapshot(pid)==old['snapshot']
            assert c.model_list()==old['models']
            for receipt in old['modelReceipts']:
                assert c.model_action(dict(contractVersion=1,action='operation',operationId=receipt['operationId']))['receipt']==receipt
            assert c.submit(old['command'])==old['receipt']
            result=c.agent_query(dict(contractVersion=1,projectId=pid,query='agent.session.get',payload=dict(sessionId=old['session']['sessionId'])))
            assert result['session']==old['session']
            assert c.skill_request('action',old['skillRequest'])==old['skill']
            asset=old['receipt']['changes']; asset_id=next(v['id'] for v in asset if v['objectType']=='asset')
            target=tmp_path/'download.txt';c.download(pid,asset_id,target)
            assert target.read_text()=='覆盖升级仍保留的正文\n第二行';target.unlink()
            rss=int(next(line.split()[1] for line in (Path('/proc')/str(record['pid'])/'status').read_text().splitlines() if line.startswith('VmRSS:')))
        assert not (Path('/proc')/str(record['pid'])).exists()
        metrics.append(dict(cycle=cycle+1,fdCount=len(list(Path('/proc/self/fd').iterdir())),threadCount=active_count(),rssKiB=rss))
    assert not calls
    assert max(m['fdCount'] for m in metrics)<=metrics[0]['fdCount']+4,metrics
    assert metrics[-1]['threadCount']<=metrics[0]['threadCount']+2,metrics
    assert max(m['rssKiB'] for m in metrics)-metrics[0]['rssKiB']<=32*1024,metrics
    (OUT/'upgrade-cycles.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,priorApplicationVersion='0.25.0',priorCodeSource='signed-HNP-first-party-vendor',cycles=12,realNativeAndPythonRestarts=True,memoryScope='each-new-Python-host-after-same-workload',fdAndThreadScope='controlling-test-process-after-host-reaped',elapsedSeconds=round(time.monotonic()-started,3),metrics=metrics,limits=dict(fdIncrease=4,threadIncrease=2,rssIncreaseKiB=32768),externalModelRequests=len(calls),projectAssetsVersionsPreserved=True,draftPreserved=True,skillsPreserved=True,modelIdsDefaultsAndReceiptsPreserved=True,systemAssetServiceExercised=False,longTermStabilityClaim=False),indent=2)+'\n')

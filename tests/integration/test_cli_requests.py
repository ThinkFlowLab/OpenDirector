from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_cli.journal import RequestJournal
from opendirector_cli.console import main


def request():
    return {'contractVersion':1,'projectId':None,'operationId':str(uuid4()),'command':'project.create',
        'expectedVersions':[],'payload':{'name':'外部 Agent 工程'}}


def test_retained_requests_are_private_immutable_scoped_and_concurrent():
    journal=RequestJournal();original=request()
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(journal.prepare,[original,deepcopy(original)]))
    assert results[0]==results[1]
    path=results[0][1]
    assert path.stat().st_mode&0o777==0o600 and path.parent.stat().st_mode&0o777==0o700
    changed=deepcopy(original);changed['payload']['name']='不同请求'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):journal.prepare(changed)
    assert json.loads(path.read_text())==original
    assert journal.listing()['requests'][0]['requestFile']==str(path)
    assert journal.scope(original['operationId']) is None
    identity=str(uuid4())
    another={'contractVersion':1,'projectId':identity,'operationId':original['operationId'],'command':'project.rename',
        'expectedVersions':[{'objectType':'project','id':identity,'revision':1}],'payload':{'name':'另一个范围'}}
    journal.prepare(another)
    with pytest.raises(ContractError,match='AMBIGUOUS_OPERATION'):journal.scope(original['operationId'])


def test_journal_preserves_foreign_paths_and_corrupt_files(tmp_path):
    journal=RequestJournal();original=request();_,path=journal.prepare(original)
    before=path.read_bytes();path.unlink()
    outside=tmp_path/'outside';outside.write_bytes(before);path.symlink_to(outside)
    with pytest.raises(ContractError):journal.prepare(original)
    assert outside.read_bytes()==before
    assert journal.listing()['issues']
    path.unlink();path.write_text('{bad');path.chmod(0o600)
    with pytest.raises(ContractError):journal.prepare(original)
    assert path.read_text()=='{bad'


@pytest.mark.parametrize('arguments',[
    ['project','rename','bad-id','--name','x','--expected-revision','1'],
    ['project','rename',str(uuid4()),'--name','x'],
    ['project','changes',str(uuid4()),'--after','-1'],
    ['project','watch',str(uuid4()),'--count','0'],
    ['--timeout','nan','health'],['project','unknown'],[],
])
def test_argument_errors_are_json_and_do_not_require_a_host(arguments):
    result=subprocess.run([sys.executable,'-m','opendirector_cli',*arguments],capture_output=True,text=True,timeout=10)
    assert result.returncode==2 and not result.stdout
    assert json.loads(result.stderr)['code']=='CLI_ARGUMENT_ERROR'


def test_no_network_submission_if_original_request_cannot_be_saved(monkeypatch,capsys):
    from opendirector_cli import console
    def failed(_self,_request):raise OSError('injected disk failure')
    monkeypatch.setattr(RequestJournal,'prepare',failed)
    monkeypatch.setattr(console,'LocalClient',lambda *_args,**_kwargs:pytest.fail('Submission must follow durable retention'))
    assert main(['project','create','--name','x'])==1
    output=capsys.readouterr();assert not output.out
    assert json.loads(output.err)['code']=='CLI_IO_ERROR'


def test_offline_schema_discovery_and_invalid_json_submission(tmp_path):
    result=subprocess.run([sys.executable,'-m','opendirector_cli','schema','show',
        'urn:opendirector:contracts:v1:commands#/$defs/ProjectRenameCommand'],capture_output=True,text=True,timeout=10)
    assert result.returncode==0 and json.loads(result.stdout)['properties']['command']['const']=='project.rename'
    path=tmp_path/'invalid.json';path.write_text('{"contractVersion":1,"contractVersion":1}')
    result=subprocess.run([sys.executable,'-m','opendirector_cli','command','submit','--file',str(path)],capture_output=True,text=True,timeout=10)
    assert result.returncode==2 and not result.stdout
    assert json.loads(result.stderr)['code']=='DUPLICATE_JSON_KEY'


def test_missing_host_reports_connection_failure_and_retains_the_request():
    result=subprocess.run([sys.executable,'-m','opendirector_cli','project','create','--name','离线请求'],capture_output=True,text=True,timeout=10)
    assert result.returncode==4 and not result.stdout
    error=json.loads(result.stderr);assert error['code']=='HOST_NOT_RUNNING'
    retained=json.loads(Path(error['requestFile']).read_text())
    assert retained['operationId']==error['operationId'] and retained['payload']['name']=='离线请求'
    listing=subprocess.run([sys.executable,'-m','opendirector_cli','operation','list'],capture_output=True,text=True,timeout=10)
    assert listing.returncode==0 and json.loads(listing.stdout)['requests'][0]['operationId']==error['operationId']


def test_data_client_cannot_reuse_a_legacy_workspace_record(monkeypatch):
    from opendirector_cli import client
    monkeypatch.setattr(client,'discover',lambda:{'dataKey':'legacy-workspace','url':'http://127.0.0.1:8765','token':'not-a-real-token'})
    monkeypatch.setattr(client,'verified_instance',lambda _record:pytest.fail('Do not connect to an incompatible workspace'))
    for url in [None,'http://127.0.0.1:8765']:
        with pytest.raises(ContractError,match='HOST_RESTART_REQUIRED'):client.LocalClient(url)

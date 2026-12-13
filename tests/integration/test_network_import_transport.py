import json
from uuid import uuid4
from opendirector_local.bootstrap import create_runtime
from .test_agent_recovery_transport import server,close,cli
from packages.backend.tests.test_network_import import Transfer,png,wait

def test_public_cli_import_original_receipt_job_get_and_replay(tmp_path):
 r=create_runtime(generation_adapters=());pid=r.projects.create('下载 CLI')['id'];fake=Transfer(png());r.downloads.http=fake
 try:
  with server(r):
   request=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='asset.import_url',expectedVersions=[],payload=dict(scopeId=str(uuid4()),url='https://example.com/image.png'))
   path=tmp_path/'import.json';path.write_text(json.dumps(request));receipt=cli('command','submit','--file',str(path));assert receipt['outcome']=='accepted'
   jid=receipt['jobIds'][0];done=wait(r,pid,jid);assert done['task']['job']['status']=='succeeded'
   assert cli('job','get',jid,'--project',pid)['task']['job']['kind']=='asset_import'
   assert cli('command','submit','--file',str(path))==receipt and fake.calls==1
   assert len(r.projects.read(pid)['nodes'])==1
 finally:close(r)

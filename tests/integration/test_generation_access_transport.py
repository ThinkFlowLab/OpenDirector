"""Actual CLI/HTTP configuration, public catalogue, output and production restart handoff."""
import json
from uuid import uuid4

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_contracts import ContractError
from .test_task_closure import TaskHost,cli,envelope,query,finished


def test_generation_catalog_save_execution_and_replay_across_production_restart(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.generation_host');production=HostControl()
    def command(value,name):
        path=tmp_path/(name+'.json');path.write_text(json.dumps(value))
        return cli('command','submit','--file',str(path))
    def catalog(pid,nid):
        path=tmp_path/'query.json';path.write_text(json.dumps({'contractVersion':1,'projectId':pid,'query':'generation.catalog','payload':{'nodeId':nid}}))
        return cli('query','--file',str(path))
    try:
        client=host.start();pid=client.submit(envelope(None,'project.create',{'name':'M4 公共交接'}))['projectId']
        client.enter_workspace(pid)
        client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,
            'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'isolated-model',
                      'keyAction':'replace','apiKey':'isolated-host-secret'},'testToken':None})
        typed=query(client,pid,'generation.catalog',kind='text');assert typed['nodeId'] is None and typed['kind']=='text' and typed['items']
        nid=client.submit(envelope(pid,'node.create',{'kind':'text','position':{'x':100,'y':100}}))['location']['nodeId']
        before=client.snapshot(pid);listing=catalog(pid,nid);assert client.snapshot(pid)==before
        model=listing['items'][0];capability=model['capabilities'][0]
        assert capability['execution']=={'available':True,'reason':None} and 'isolated-host-secret' not in json.dumps(listing)
        config=query(client,pid,'generation.get',nodeId=nid)
        saved=command(envelope(pid,'generation.save',{'nodeId':nid,'specId':None,'promptParts':[{'type':'text','text':'from CLI'}],
            'modelBinding':{'modelConfigId':model['modelConfigId'],'modelId':model['modelId'],'capabilityKey':capability['key']},
            'parameterSchemaKey':None,'parameters':{}},config['expectedVersions']),'save')
        assert saved['outcome']=='applied'
        config=query(client,pid,'generation.get',nodeId=nid)
        assert query(client,pid,'creation.preflight',nodeId=nid)['executionAvailable']
        request=envelope(pid,'creation.submit',{'nodeId':nid,'source':'generation','specId':config['spec']['id']},config['expectedVersions'])
        receipt=command(request,'submit');jid=receipt['jobIds'][0];detail=finished(client,pid,jid)
        assert detail['task']['job']['status']=='succeeded' and detail['adoptions'][0]['outcome']=='adopted'
        asset=detail['task']['job']['outputs'][0]['asset']['assetId'];output=tmp_path/'generated.txt'
        cli('asset','download','--project',pid,'--asset',asset,'--output',str(output));assert output.read_text()=='isolated:from CLI'
        assert 'isolated-host-secret' not in json.dumps(client.snapshot(pid))
        assert command(request,'replay')==receipt and (host.directory/'calls').read_text().splitlines()==[jid]
        host.stop();production.start(timeout=30);client=LocalClient()
        assert catalog(pid,nid)['items'][0]['capabilities'][0]['key']=='openai.text.deepseek'
        assert command(request,'replay-after-restart')==receipt
        assert cli('job','get',jid,'--project',pid)['inputSnapshot']==detail['inputSnapshot']
        assert not query(client,pid,'generation.get',nodeId=nid)['modelAvailability']['available']
        assert next(c for c in client.read('/api/v1/capabilities','CapabilityCatalog')['capabilities'] if c['key']=='creation.submit')['availability']['available']
    finally:
        if host.process and host.process.poll() is None:host.stop()
        try:production.stop(timeout=20)
        except ContractError:pass

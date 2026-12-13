"""Tool bridges write public facts observed by real CLI/HTTP after restart."""
import json
import subprocess
import sys
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_local.bootstrap import create_runtime


def uid():return str(uuid4())


def close(r):
    r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def test_real_cli_reads_and_edits_agent_results_and_schema_without_agent_calling_cli():
    r=create_runtime(generation_adapters=());s=r.assistant;pid=r.projects.create('M8-02 交接验收')['id']
    session=s.create_session(pid);binding=r.agent_tools.registry.binding()
    run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=uid(),
        text='创建分镜正文',references=[],previousRunId=None),
        model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),
        tool_catalog=binding,authorization=dict(mode='write',toolNames=binding['toolNames']))
    s.transition(pid,run['runId'],'running',expected_revision=run['revision'])
    def tool(name,args):
        step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=binding['version']))
        call=s.complete_model(pid,run['runId'],step['id'],response=dict(text='',reasoning='',providerFields={},usage={}),tools=[
            dict(providerCallId='test',name=name,arguments=json.dumps(args),basisRefs=r.agent_tools.registry.basis_refs(args))])[0]
        result=r.agent_tools.execute(pid,run['runId'],call['id'])
        assert result['status']=='succeeded',result
        return result
    try:
        made=tool('node_create',dict(kind='text',title='交接分镜'))
        saved=tool('text_save',dict(nodeId=made['location']['nodeId'],basisRef=made['basisRef'],text='来自公共工具的正式正文'))
        s.finish(pid,run['runId'],status='succeeded',completion='complete',summary='已保存分镜正文')
        before=r.projects.read(pid)
    finally:close(r)
    host=HostControl()
    def cli(*args,input=None):
        out=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=input,text=True,capture_output=True,timeout=30)
        assert out.returncode==0,(out.stdout,out.stderr)
        return json.loads(out.stdout)
    try:
        host.start(timeout=30)
        assert cli('project','show',pid)==before
        links=cli('agent','records',run['runId'],'--project',pid,'--kind','operation_link')['items']
        assert len(links)==2 and all(l['status']=='settled' for l in links)
        assert cli('agent','run',run['runId'],'--project',pid)['run']['status']=='succeeded'
        schema=cli('schema','show','urn:opendirector:contracts:v1:assistant-tools#/$defs/NodeCreateArguments')
        assert schema['properties']['kind']['enum']==['text','image','video','audio','motion'] and 'position' not in schema['properties']
        node=before['nodes'][0]
        change=dict(contractVersion=1,projectId=pid,operationId=uid(),command='node.rename',
            expectedVersions=[dict(objectType='node',id=node['id'],revision=node['revision'])],
            payload=dict(nodeId=node['id'],title='CLI 继续编辑'))
        assert cli('command','submit','--file','-',input=json.dumps(change))['outcome']=='applied'
        current=LocalClient().snapshot(pid)
        assert current['nodes'][0]['title']=='CLI 继续编辑'
        assert current['nodes'][0]['currentResultVersionId']==saved['location']['resultVersionId']
        # Terminal Agent facts stay fixed while normal public operations proceed.
        assert cli('agent','records',run['runId'],'--project',pid,'--kind','operation_link')['items']==links
        host.stop(timeout=20);host.start(timeout=30)
        assert LocalClient().snapshot(pid)==current
        assert cli('agent','run',run['runId'],'--project',pid)['run']['status']=='succeeded'
    finally:
        try:host.stop(timeout=20)
        except ContractError as error:
            if error.code!='HOST_NOT_RUNNING':raise

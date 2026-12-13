import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl


def run(*args,payload=None):
    result=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=json.dumps(payload,ensure_ascii=False) if payload else None,
        text=True,capture_output=True,timeout=30)
    assert result.returncode==0,(result.stdout,result.stderr)
    return json.loads(result.stdout)


def test_cli_asset_queries_survive_source_deletion_and_restart(tmp_path):
    host=HostControl();host.start(timeout=30)
    try:
        pid=run('project','create','--name','CLI 素材查询')['projectId']
        def command(key,payload,versions=()):return run('command','submit','--file','-',payload={
            'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
        def query(key,**payload):return run('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':key,'payload':payload})
        nid=command('node.create',{'kind':'text','title':'来源文本','position':{'x':0,'y':0}})['location']['nodeId']
        source=tmp_path/'正文.txt';source.write_text('CLI 正式素材\n',encoding='utf-8')
        upload=run('upload','--project',pid,'--kind','text','--file',str(source))
        assert query('asset.list')['total']==0  # Staging is not a formal asset.
        out=command('node.save_text',{'nodeId':nid,'text':source.read_text(),'format':'plain','importToken':upload['importToken'],
            'baseResultVersionId':None,'baseSelectionRevision':0},[{'objectType':'node','id':nid,'revision':1}]);assert out['outcome']=='applied'
        client=LocalClient();state=client.snapshot(pid);aid=state['assets'][0]['id']
        assert query('asset.list',search='来源')['total']==1
        assert query('asset.get',assetId=aid)['entry']['currentUseCount']==1
        assert query('asset.usages',assetId=aid)['total']==2
        assert client.snapshot(pid)==state
        impact=query('nodes.delete_preview',nodeIds=[nid])['impact']
        assert command('nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
        after=client.snapshot(pid);host.stop(timeout=20);host.start(timeout=30)
        assert query('asset.list')['total']==1 and query('asset.get',assetId=aid)['entry']['origin']['state']=='deleted'
        uses=query('asset.usages',assetId=aid);assert uses['total']==1 and uses['items'][0]['type']=='result_version'
        with LocalClient().open_content(pid,aid) as response:assert response.read()==source.read_bytes()
        target=tmp_path/'下载正文.txt';download=run('asset','download','--project',pid,'--asset',aid,'--output',str(target))
        assert download['fingerprint']==after['assets'][0]['fingerprint'] and target.read_bytes()==source.read_bytes()
        exists=subprocess.run([sys.executable,'-m','opendirector_cli','asset','download','--project',pid,'--asset',aid,'--output',str(target)],capture_output=True,text=True,timeout=30)
        assert exists.returncode==2 and json.loads(exists.stderr)['code']=='OUTPUT_EXISTS' and target.read_bytes()==source.read_bytes()
        (tmp_path/'projects'/pid/'assets'/aid).unlink()
        failed=tmp_path/'不应存在.txt'
        result=subprocess.run([sys.executable,'-m','opendirector_cli','asset','download','--project',pid,'--asset',aid,'--output',str(failed)],capture_output=True,text=True,timeout=30)
        assert result.returncode!=0 and not failed.exists() and not list(tmp_path.glob('.opendirector-download-*.part'))
        assert LocalClient().snapshot(pid)==after
    finally:host.stop(timeout=20)

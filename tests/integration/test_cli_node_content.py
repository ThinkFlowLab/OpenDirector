import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl


def run(*args,payload=None):
    result=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=json.dumps(payload,ensure_ascii=False) if payload else None,
        capture_output=True,text=True,timeout=30)
    assert result.returncode==0,(result.stdout,result.stderr)
    assert not result.stderr
    return json.loads(result.stdout)


def test_cli_upload_preview_formal_save_and_replay_after_restart(tmp_path):
    host=HostControl();host.start(timeout=30)
    try:
        pid=run('project','create','--name','CLI 正文')['projectId']
        def command(key,payload,versions=()):return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)}
        created=run('command','submit','--file','-',payload=command('node.create',{'kind':'text','title':'正文','position':{'x':0,'y':0}}))
        nid=created['location']['nodeId'];path=tmp_path/'script.md';path.write_bytes(b'\xef\xbb\xbf# script\n')
        upload=run('upload','--project',pid,'--kind','text','--file',str(path))
        assert not LocalClient().snapshot(pid)['resultVersions']
        preview=run('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'text.import_preview',
            'payload':{'nodeId':nid,'importToken':upload['importToken'],'fileName':path.name}})
        assert preview['text']=='# script\n' and preview['format']=='markdown'
        save=command('node.save_text',{'nodeId':nid,'text':preview['text'],'format':preview['format'],
            'importToken':upload['importToken'],'baseResultVersionId':None,'baseSelectionRevision':0},[{'objectType':'node','id':nid,'revision':1}])
        original=tmp_path/'save.json';original.write_text(json.dumps(save,ensure_ascii=False))
        receipt=run('command','submit','--file',str(original));assert receipt['outcome']=='applied'
        state=LocalClient().snapshot(pid);assert len(state['assets'])==len(state['resultVersions'])==1
        assert state['assets'][0]['metadata']['format']=='markdown' and state['resultVersions'][0]['kind']=='uploaded'
        host.stop(timeout=20);host.start(timeout=30)
        replay=run('command','retry','--file',str(original));assert replay==receipt
        assert LocalClient().snapshot(pid)==state
    finally:host.stop(timeout=20)

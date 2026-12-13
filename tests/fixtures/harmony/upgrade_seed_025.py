"""Developer-only seed using the actual 0.25.0 HNP's first-party Python files."""
import asyncio
import json
from pathlib import Path
import sys
from uuid import uuid4

site,root=[Path(p).resolve() for p in sys.argv[1:]]
sys.path.insert(0,str(site))
import opendirector_local
assert Path(opendirector_local.__file__).is_relative_to(site)
from opendirector_local.harmony_workbench import create_workbench_runtime


class Vault:
    def read(self,alias):
        path=root/'isolated-test-vault.key'
        return path.read_bytes() if path.exists() else None
    def create(self,alias,key):
        path=root/'isolated-test-vault.key'; path.write_bytes(key); path.chmod(0o600)
        return key


for name in ['files','cache']: (root/name).mkdir(exist_ok=True)
r=create_workbench_runtime(root/'files',root/'cache',media_bundle=root/'media',credential_vault=Vault())
def command(pid,name,payload,versions=()):
    value=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command=name,payload=payload,expectedVersions=list(versions))
    receipt=r.commands.submit(value); assert receipt['outcome']=='applied',receipt
    return value,receipt
try:
    models=[]
    for kind,provider,name in [('text','deepseek','retained-text'),('image','minimax','MiniMax-H3-Image'),('video','minimax','MiniMax-H3'),('audio','minimax','speech-2.8-hd')]:
        request=dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'],testToken=None,
                     config=dict(id=None,kind=kind,providerId=provider,modelName=name,keyAction='replace',apiKey='isolated-upgrade-key'))
        models.append(asyncio.run(r.models.action(request)))
    _,created=command(None,'project.create',dict(name='0.25 保留工程')); pid=created['projectId']
    _,created=command(pid,'node.create',dict(kind='text',title='覆盖升级原件',position=dict(x=0,y=0)))
    nid=created['location']['nodeId']; n=next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
    request,receipt=command(pid,'node.save_text',dict(nodeId=nid,text='覆盖升级仍保留的正文\n第二行',format='plain',baseResultVersionId=n['currentResultVersionId'],baseSelectionRevision=n['selectionRevision'],importToken=None),[dict(objectType='node',id=nid,revision=n['revision'])])
    retained=r.requests.prepare(request)
    session=r.assistant.create_session(pid,'旧版保留对话')
    session=r.assistant.save_draft(pid,session['sessionId'],dict(parts=[dict(type='text',text='旧版未发送的草稿')],modelId=models[0]['catalog']['models'][0]['id'],mode='write'),session['revision'])
    skill_request=dict(contractVersion=1,action='register',operationId=str(uuid4()),skillId=None,expectedVersion=None,
        document=dict(name='覆盖升级技能',description='保留用户技能',instructions='保留已有规范。',resources=[],requiredTools=[]))
    skill=r.skills.action(skill_request)
    baseline=dict(projectId=pid,snapshot=r.projects.read(pid),models=r.models.listing(),modelReceipts=models,command=request,receipt=receipt,request=retained,session=session,skillRequest=skill_request,skill=skill)
    (root/'upgrade-baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2)+'\n')
finally:
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()

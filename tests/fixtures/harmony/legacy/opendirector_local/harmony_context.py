"""Fixed, explicitly selected context test sessions; never changes ordinary policy."""
from copy import deepcopy
import json
from threading import RLock
from uuid import UUID,uuid5

from opendirector_backend.modules.assistant.composer import empty_draft
from opendirector_backend.modules.assistant.rules import fingerprint,require
from opendirector_backend.modules.projects.service import utc_now
from opendirector_connection.discovery import read_private_json
from .platform import PrivatePosixHostPlatform

OPTIONS=dict(working_tokens=32768,byte_limit=48*1024)
CONSTRAINT='3D 验收关键约束：只保留小猫与孩子，不增加新角色；正式成果必须保存为文本节点，修改沿用原节点。'


class ContextValidation:
    def __init__(self,ledger,paths):
        self.ledger=ledger;self.root=paths.application_paths().data/'validation'/'context-3d'
        self.platform=PrivatePosixHostPlatform();self.lock=RLock()

    def path(self,pid,sid):
        self.ledger.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',pid)
        self.ledger.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',sid)
        return self.root/pid/(sid+'.json')

    def describe(self,pid,sid):
        self.ledger._project(pid)
        with self.ledger.store.transaction() as db:self.ledger.store.session(db,pid,sid)
        profile=self.read(pid,sid)
        return dict(contractVersion=1,projectId=pid,sessionId=sid,profile=profile)

    def read(self,pid,sid):
        path=self.path(pid,sid)
        if not path.exists():
            with self.ledger.store.transaction() as db:
                seeded=db.execute("SELECT 1 FROM runs WHERE session_id=? AND json_extract(value,'$.origin')='internal' "
                    "AND json_extract(value,'$.model.modelName')='3D-controlled-history-no-network' LIMIT 1",(sid,)).fetchone() if db else None
            require(not seeded,'AGENT_CONTEXT_PROFILE_MISSING','验收会话的固定上下文配置丢失，未切换为普通预算。')
            return None
        value=read_private_json(path)
        require(value['projectId']==pid and value['sessionId']==sid and value['contextOptions']==OPTIONS
                and value['source']=='3D-fixed-context-validation','AGENT_RECORD_MISMATCH','上下文验收配置不符，未继续执行。')
        return value

    def options(self,run):
        value=self.read(run['projectId'],run['sessionId'])
        return deepcopy(OPTIONS) if value else {}

    def create(self,value):
        require(isinstance(value,dict) and set(value)=={'contractVersion','projectId','requestId'}
                and type(value['contractVersion']) is int and value['contractVersion']==1,
                'INVALID_ARGUMENT','上下文验收只接受固定请求身份和当前项目。')
        pid=value['projectId'];identity=value['requestId'];self.path(pid,identity);self.ledger._project(pid)
        sid=str(uuid5(UUID(identity),'3d-context-session'));now=utc_now()
        with self.lock:
            path=self.path(pid,sid);profile=self.read(pid,sid)
            if profile is None:
                profile=dict(source='3D-fixed-context-validation',projectId=pid,sessionId=sid,requestId=identity,
                    createdAt=now,contextOptions=OPTIONS,normalWorkingInputTokens=128000,controlledHistory=True,
                    seededRuns=[],seedLiveModelRequests=0,seedFormalProjectWrites=0,status='preparing')
                self.platform.write_private(path,profile)
            with self.ledger.store.transaction(write=True) as db:
                row=db.execute('SELECT project_id FROM sessions WHERE id=?',(sid,)).fetchone()
                if row:require(row[0]==pid,'AGENT_RECORD_MISMATCH','验收会话所属项目不符。')
                else:
                    session=dict(sessionId=sid,projectId=pid,revision=1,title='3D 上下文小预算验收（含受控历史）',
                        draft=empty_draft(),contextEpoch=0,createdAt=now,updatedAt=now)
                    self.ledger.store.validate('Session',session)
                    db.execute('INSERT INTO sessions(id,project_id,value) VALUES(?,?,?)',(sid,pid,json.dumps(session,ensure_ascii=False)))
            previous=None
            binding=dict(modelId=str(uuid5(UUID(identity),'fixture-model')),connectionId=str(uuid5(UUID(identity),'fixture-connection')),
                         modelRevision=1,providerId='deepseek',modelName='3D-controlled-history-no-network')
            catalog=dict(version=fingerprint({'fixture':'3D-no-tools'}),toolNames=[])
            for index in range(3):
                request=dict(contractVersion=1,projectId=pid,sessionId=sid,requestId=str(uuid5(UUID(identity),'fixture-input-'+str(index))),
                    text='受控历史样本 '+str(index)+'；'+CONSTRAINT,references=[],previousRunId=previous)
                run=self.ledger.accept(request,model=binding,tool_catalog=catalog,authorization=dict(mode='read',toolNames=[]),origin='internal')
                if not run['finishedAt']:
                    if run['status']=='queued':self.ledger.transition(pid,run['runId'],'running',expected_revision=run['revision'])
                    with self.ledger.store.transaction() as db:
                        rows=db.execute("SELECT value FROM records WHERE run_id=? AND kind='model_step' ORDER BY serial",(run['runId'],)).fetchall()
                    step=json.loads(rows[0][0]) if rows else self.ledger.begin_model(pid,run['runId'],dict(contextEpoch=0,
                        messages=[dict(role='system',content='3D 固定历史夹具，未调用任何模型，不代表真实服务商回复。')],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=catalog['version']))
                    text=CONSTRAINT+'\n受控背景摘录 '+str(index)+'\n'+('historical-background-'+str(index)+' ')*1400
                    self.ledger.complete_model(pid,run['runId'],step['id'],response=dict(text=text,reasoning='',
                        providerFields={'controlledFixture':True,'liveModelRequests':0},usage={}),tools=[])
                    self.ledger.finish(pid,run['runId'],status='succeeded',completion='complete',summary=text)
                previous=run['runId']
                if previous not in profile['seededRuns']:profile['seededRuns'].append(previous)
            profile['status']='ready';self.platform.write_private(path,profile)
        return self.describe(pid,sid)


def skill_fixture():
    import base64
    from io import BytesIO
    import zipfile
    markdown='---\nname: 3D分镜资源验收\ndescription: 鸿蒙迁移固定验收样本，按附属模板组织分镜\nrequired_tools: ["node_read", "node_create", "text_save"]\n---\n参考用户选择的正式剧本，按[镜头模板](templates/shot.md)生成分镜。保持原人物和关键约束，保存为正式文本节点。\n'
    resource='# 镜头模板\n每个镜头必须包含：镜头编号、画面、景别、时长、旁白。\n结尾列出“验收标记：3D-SHOT”。\n'
    output=BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('SKILL.md',markdown);archive.writestr('templates/shot.md',resource)
    return dict(contractVersion=1,source='3D-fixed-user-import-fixture-not-builtin',filename='3D分镜资源验收.zip',
                contentBase64=base64.b64encode(output.getvalue()).decode('ascii'),markdown=markdown)

"""Controlled generation workflow fixture; no standalone live-request entry point."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic,sleep
from uuid import uuid4


from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.paths import LinuxApplicationPaths
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.image_generation import DEFAULTS as IMAGE,SCHEMA_KEY as IMAGE_SCHEMA
from opendirector_backend.modules.models.video_generation import DEFAULTS as VIDEO,SCHEMA_KEY as VIDEO_SCHEMA
from opendirector_backend.modules.models.audio_generation import DEFAULTS as AUDIO,SCHEMA_KEY as AUDIO_SCHEMA


def command(pid,name,payload,versions=()):
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':name,'payload':payload,'expectedVersions':list(versions)}


def query(client,pid,name,**payload):return client.query({'contractVersion':1,'projectId':pid,'query':name,'payload':payload})


def run_workflow(*,name,report):
    from types import SimpleNamespace
    args=SimpleNamespace(name=name,report=Path(report))
    if args.report.exists():raise FileExistsError(args.report)
    original=dict(os.environ);paths=LinuxApplicationPaths(Path.home(),original).application_paths()
    with sqlite3.connect((paths.config/'models/settings.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        state=json.loads(db.execute('SELECT value FROM settings WHERE id=1').fetchone()[0])
    chosen={kind:next(m for m in state['models'] if m['id']==state['defaultModelIds'][kind]) for kind in ['text','image','video','audio']}
    report={'startedAt':datetime.now(timezone.utc).isoformat(),'projectName':args.name,'projectId':None,'cases':[],
        'status':'running','paidRequestLimit':4,'projectRetained':False}
    args.report.parent.mkdir(parents=True,exist_ok=True)
    def record():
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    def log(value):print(json.dumps(value,ensure_ascii=False),flush=True)
    def actual_cli(*arguments):
        out=subprocess.run([sys.executable,'-m','opendirector_cli',*arguments],capture_output=True,text=True,timeout=40)
        if out.returncode:raise RuntimeError('CLI failed: '+out.stderr)
        return json.loads(out.stdout)
    def submit_cli(value,folder):
        path=folder/(value['operationId']+'.json');path.write_text(json.dumps(value,ensure_ascii=False))
        receipt=actual_cli('command','submit','--file',str(path))
        assert receipt['outcome'] in {'applied','accepted'},receipt
        return receipt
    record()
    with TemporaryDirectory(prefix='opendirector-m406-live-') as private:
        private=Path(private)
        # Keep engineering files outside the temporary credential directory even if handoff fails.
        execution_root=args.report.parent/('execution-'+str(uuid4()));execution_root.mkdir()
        os.environ['OPENDIRECTOR_PROJECTS_DIR']=str(execution_root.resolve())
        report['executionRoot']=str(execution_root);record()
        for variable,name in [('XDG_DATA_HOME','data'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_RUNTIME_DIR','run')]:
            os.environ[variable]=str(private/name)
        settings=private/'config/opendirector/models/settings.sqlite3';settings.parent.mkdir(parents=True,mode=0o700)
        with sqlite3.connect(settings) as db:
            db.execute('CREATE TABLE settings(id INTEGER PRIMARY KEY,value TEXT NOT NULL)')
            db.execute('INSERT INTO settings VALUES(1,?)',(json.dumps(state),))
        settings.chmod(0o600)
        operations=private/'commands';operations.mkdir()
        host=HostControl();started=False;pid=None
        try:
            host.start(web_directory=Path(__file__).resolve().parents[2]/'apps/web/dist',timeout=30);started=True
            client=LocalClient(timeout=30)
            receipt=client.submit(command(None,'project.create',{'name':args.name}));assert receipt['outcome']=='applied',receipt
            pid=receipt['projectId'];report['projectId']=pid;record();client.enter_workspace(pid)
            log({'stage':'project-created','projectId':pid,'name':args.name,'models':{k:m['modelName'] for k,m in chosen.items()}})
            positions={'text':(200,280),'image':(700,280),'video':(1200,280),'audio':(700,820)}
            nodes={kind:client.submit(command(pid,'node.create',{'kind':kind,'position':{'x':xy[0],'y':xy[1]}}))['location']['nodeId'] for kind,xy in positions.items()}
            outputs={};snapshots={}
            for kind,model in chosen.items():
                nid=nodes[kind];parts=[{'type':'text','text':{
                    'text':'仅输出一句中文旁白，20至30个汉字，不要标题和说明，描述深蓝背景中一个蓝色圆球缓慢向右移动，语气平静。',
                    'image':'极简静物画面，纯深蓝背景，中间一个完整蓝色圆球，柔和侧光，无文字无水印。参考文字仅作为画面描述。',
                    'video':'固定镜头，保持参考图片构图与色彩，蓝色圆球缓慢向右移动，不出现文字。','audio':''}[kind]}]
                if kind!='text':
                    source=nodes['image' if kind=='video' else 'text'];base=query(client,pid,'generation.get',nodeId=nid)
                    ref_receipt=client.submit(command(pid,'reference.add',{'sourceNodeId':source,'targetNodeId':nid,'role':'reference'},base['expectedVersions']))
                    assert ref_receipt['outcome']=='applied',ref_receipt
                    spec_id=query(client,pid,'generation.get',nodeId=nid)['spec']['id']
                    ref=next(r for r in client.snapshot(pid)['references'] if r['targetSpecId']==spec_id and r['sourceNodeId']==source)
                    parts=([{'type':'reference','referenceId':ref['id']}] if kind=='audio' else parts+[{'type':'reference','referenceId':ref['id']}])
                schema,parameters={'text':(None,{}),'image':(IMAGE_SCHEMA,IMAGE),
                    'video':(VIDEO_SCHEMA,{**VIDEO,'mode':'frames','ratio':'adaptive'}),'audio':(AUDIO_SCHEMA,AUDIO)}[kind]
                key='openai.text.'+next(c['providerId'] for c in state['connections'] if c['id']==model['connectionId']) if kind=='text' else 'minimax.'+kind
                base=query(client,pid,'generation.get',nodeId=nid)
                saved=client.submit(command(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,'promptParts':parts,
                    'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':key},'parameterSchemaKey':schema,'parameters':parameters},base['expectedVersions']))
                assert saved['outcome']=='applied',saved
                base=query(client,pid,'generation.get',nodeId=nid)
                intent=command(pid,'creation.submit',{'nodeId':nid,'specId':base['spec']['id'],'source':'generation'},base['expectedVersions'])
                case={'kind':kind,'model':model['modelName'],'nodeId':nid,'operationId':intent['operationId'],'status':'not_submitted'}
                report['cases'].append(case);record();began=monotonic()
                if kind=='text':
                    from playwright.sync_api import sync_playwright,expect
                    from tests.e2e.test_node_content import opened
                    from tests.e2e.test_generation_panel import open_panel
                    with sync_playwright() as p:
                        browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
                        try:
                            page=opened(browser);page.get_by_role('combobox',name='当前缩放比例').select_option('50')
                            panel,_=open_panel(page,nid)
                            def capture(request):
                                if request.url.endswith('/commands') and request.post_data_json.get('command')=='creation.submit':
                                    case.update(operationId=request.post_data_json['operationId'],status='submitting');record()
                            page.on('request',capture)
                            with page.expect_response(lambda response:response.url.endswith('/commands') and response.request.post_data_json['command']=='creation.submit') as received:
                                panel.get_by_role('button',name='生成',exact=True).click()
                            receipt=received.value.json();assert receipt['outcome']=='accepted',receipt
                            intent=received.value.request.post_data_json;case['operationId']=intent['operationId']
                            page.close()  # Acceptance survives closing its actual composer and browser page.
                        finally:browser.close()
                else:receipt=submit_cli(intent,operations)
                assert receipt['outcome']=='accepted',receipt
                jid=receipt['jobIds'][0];case.update(jobId=jid,status='accepted');record();log({'stage':'accepted','kind':kind,'jobId':jid})
                snapshots[kind]=query(client,pid,'job.get',jobId=jid)['inputSnapshot']
                if kind=='video':
                    current=next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
                    moved=client.submit(command(pid,'node.move',{'nodeId':nid,'x':current['presentation']['x']+32,'y':current['presentation']['y']},
                        [{'objectType':'node','id':nid,'revision':current['revision']}]))
                    assert moved['outcome']=='applied',moved
                deadline=monotonic()+900;last=None;heartbeat=0
                while monotonic()<deadline:
                    detail=query(client,pid,'job.get',jobId=jid);job=detail['task']['job'];phase=(job['status'],job['phase'])
                    if phase!=last or monotonic()-heartbeat>15:
                        log({'stage':'task','kind':kind,'status':job['status'],'phase':job['phase']});last=phase;heartbeat=monotonic()
                    if job['status'] in {'succeeded','failed','cancelled','interrupted'}:break
                    sleep(.5)
                case.update(status=job['status'],seconds=round(monotonic()-began,2),error=job['error']);record()
                if job['status']!='succeeded':raise RuntimeError('Generation did not succeed; inspect original Job; no automatic paid retry')
                assert detail['inputSnapshot']==snapshots[kind] and detail['adoptions'][0]['outcome']=='adopted'
                assert actual_cli('job','get',jid,'--project',pid)==detail
                assert client.submit(intent)==receipt
                output=job['outputs'][0];asset=next(a for a in client.snapshot(pid)['assets'] if a['id']==output['asset']['assetId'])
                history=query(client,pid,'node.result_detail',nodeId=nid,resultVersionId=output['resultVersionId'])
                assert history['snapshot']==snapshots[kind]
                case.update(assetId=asset['id'],resultVersionId=output['resultVersionId'],metadata=asset['metadata'],adoption='adopted')
                outputs[kind]=output
                extension={'text':'txt','image':'jpg' if asset['metadata']['mimeType']=='image/jpeg' else 'png','video':'mp4','audio':'mp3'}[kind]
                destination=args.report.parent/(pid+'-'+kind+'.'+extension)
                actual_cli('asset','download','--project',pid,'--asset',asset['id'],'--output',str(destination))
                assert destination.stat().st_size>0
                case['downloadBytes']=destination.stat().st_size;record();log({'stage':'completed','kind':kind,'jobId':jid,'seconds':case['seconds']})
            saved=client.snapshot(pid)
            assert len(saved['jobs'])==4 and len(saved['assets'])==4 and len(saved['resultVersions'])==4 and len(saved['references'])==3
            report['status']='passed';report['finishedAt']=datetime.now(timezone.utc).isoformat();record()
        except BaseException as error:
            report['status']='failed';report['failureType']=type(error).__name__;record();raise
        finally:
            if started:host.stop(timeout=30)
            # Retain successful outputs even if a later paid request failed. Never overwrite a project.
            if pid:
                source=execution_root/pid;destination=paths.projects/pid
                if destination.exists():raise RuntimeError('Project identity already exists; original retained in '+str(source))
                staging=paths.projects/('.m406-handoff-'+str(uuid4()));staging.mkdir(parents=True)
                try:
                    shutil.copytree(source,staging/pid)
                    (staging/pid).rename(destination)
                finally:shutil.rmtree(staging)
                report.update(projectRetained=True,projectPath=str(destination));record()
            for variable in ['XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_RUNTIME_DIR','OPENDIRECTOR_PROJECTS_DIR']:
                if variable in original:os.environ[variable]=original[variable]
                else:os.environ.pop(variable,None)
    if pid:
        fresh=create_runtime()
        try:
            retained=fresh.projects.read(pid)
            if report['status']=='passed':assert retained==saved
            for case in report['cases']:
                if case['status']=='succeeded':
                    lease=fresh.assets.open_content(pid,case['assetId'])
                    try:assert lease.handle.read(1)
                    finally:lease.close()
            report['retainedProjectReopened']=True;record()
        finally:fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    log({'stage':'finished','status':report['status'],'projectId':pid,'projectPath':report.get('projectPath'),'report':str(args.report)})



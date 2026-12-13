"""Actual Chromium API, CLI and host restart, before the node cards are connected."""
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from playwright.sync_api import sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def cli(*args,input):
    result=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=json.dumps(input),
                          capture_output=True,text=True,timeout=20)
    assert result.returncode==0,(result.stdout,result.stderr)
    return json.loads(result.stdout)


def test_browser_cli_nodes_replay_queries_and_host_reopen():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page();errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
                page.get_by_role('button',name='平移工具',exact=True).wait_for()
                client=LocalClient();identity=client.workspace()['projectId']
                command={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'node.create',
                    'expectedVersions':[],'payload':{'kind':'text','title':'浏览器创建','position':{'x':100,'y':200}}}
                receipt=page.evaluate('''async command=>{
                    const session=await (await fetch('/api/v1/session')).json();
                    const response=await fetch('/api/v1/commands',{method:'POST',headers:{
                      'Content-Type':'application/json','X-OpenDirector-CSRF':session.csrfToken},body:JSON.stringify(command)});
                    if(!response.ok)throw new Error(await response.text());return await response.json();
                }''',command)
                assert receipt['outcome']=='applied'
                node_id=receipt['location']['nodeId']
                assert cli('command','retry','--file','-',input=command)==receipt
                read={'contractVersion':1,'projectId':identity,'query':'node.get','payload':{'nodeId':node_id}}
                node=cli('query','--file','-',input=read)['node']
                assert node['binding']=={'role':'text','generationSpecId':None}
                moved=cli('command','submit','--file','-',input={**command,'operationId':str(uuid4()),
                    'command':'node.move','expectedVersions':[{'objectType':'node','id':node_id,'revision':node['revision']}],
                    'payload':{'nodeId':node_id,'x':333,'y':444}})
                assert moved['outcome']=='applied'
                snapshot=page.evaluate('''async id=>{
                    const session=await (await fetch('/api/v1/session')).json();
                    return await (await fetch('/api/v1/query',{method:'POST',headers:{'Content-Type':'application/json',
                      'X-OpenDirector-CSRF':session.csrfToken},body:JSON.stringify({contractVersion:1,projectId:id,
                      query:'project.snapshot',payload:{}})})).json();
                }''',identity)
                assert snapshot['state']['formatVersion']==2 and snapshot['state']['nodes'][0]['presentation']['x']==333
                host.stop(timeout=20);host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
                reopened=LocalClient().snapshot(identity)
                assert reopened==snapshot['state']
                preview=cli('query','--file','-',input={'contractVersion':1,'projectId':identity,
                    'query':'nodes.delete_preview','payload':{'nodeIds':[node_id]}})['impact']
                removed=cli('command','submit','--file','-',input={**command,'operationId':str(uuid4()),
                    'command':'nodes.delete','expectedVersions':preview['expectedVersions'],
                    'payload':{'nodeIds':[node_id],'impactFingerprint':preview['impactFingerprint']}})
                assert removed['outcome']=='applied' and LocalClient().snapshot(identity)['nodes']==[]
                assert cli('command','retry','--file','-',input=command)==receipt
                assert LocalClient().snapshot(identity)['nodes']==[]
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)

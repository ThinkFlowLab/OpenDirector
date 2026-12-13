"""Public document reads and existing editor paths share the real Host and CLI."""
from pathlib import Path
import json
import runpy
import subprocess
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from opendirector_local.bootstrap import create_runtime

from .test_prompt_mentions import workbench,create
from .test_node_content import node,version,command,settle
from .test_generation_panel import open_panel,save_outside,WEB_DIRECTORY
from .test_reference_content_handoff import query


def test_editor_context_cli_existing_save_lock_and_reopen(workbench):
    client,pid,page,errors=workbench
    nid=create(client,pid,'text','现有入口',300);settle(page)
    observed=[]
    page.on('request',lambda request: observed.append(request.post_data_json.get('query'))
            if request.url.endswith('/api/v1/query') and request.method=='POST' else None)
    before=client.snapshot(pid)
    value=query(pid,'node.editor_context',{'nodeId':nid})
    assert value['state']=='not_bound' and value['documents']==[]
    assert client.snapshot(pid)==before
    dialog,editor=open_panel(page,nid);editor.fill('复用既有生成配置保存')
    save_outside(page)
    card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-content').dblclick(position={'x':25,'y':25})
    body=card.get_by_role('textbox',name='正文编辑');expect(body).to_be_visible();body.fill('复用既有正文保存')
    page.mouse.click(1450,870);expect(body).to_have_count(0);settle(page)
    assert len(client.snapshot(pid)['resultVersions'])==1
    saved=query(pid,'node.editor_context',{'nodeId':nid})
    assert saved['documents']==[] and saved['node']['currentResultVersionId']
    assert all(name not in {'node.editor_context','document.get'} for name in observed)
    assert page.get_by_role('menuitem',name='查看内容',exact=True).count()==0
    n=node(client,pid,nid)
    assert command(client,pid,'node.set_lock',{'nodeId':nid,'locked':True},[version(n)])['outcome']=='applied'
    locked=query(pid,'node.editor_context',{'nodeId':nid})
    assert next(o for o in locked['operations'] if o['key']=='node.save_text')['reason']=='node_locked'

    # Seed a declared owned-document type through the real repository, not a UI tool.
    runtime=create_runtime()
    try:
        other_pid,_=runpy.run_path(str(Path(__file__).resolve().parents[2]/'packages/backend/tests/test_references.py'))['seed_history'](runtime)
        before=runtime.projects.read(other_pid);document=before['editorDocuments'][0]
    finally:
        runtime.archives.close();runtime.processes.shutdown();runtime.projects.close_all()
    payload={'nodeId':document['ownerNodeId'],'documentId':document['id'],'revision':document['revision']}
    doc=query(other_pid,'document.get',payload)
    assert doc['document']==document and not doc['context']['editable']
    envelope={'contractVersion':1,'projectId':other_pid,'query':'document.get','payload':{**payload,'revision':document['revision']+1}}
    rejected=subprocess.run([sys.executable,'-m','opendirector_cli','query','--file','-'],
                            input=json.dumps(envelope),capture_output=True,text=True,timeout=30)
    assert rejected.returncode==3 and not rejected.stdout
    assert json.loads(rejected.stderr)['code']=='VERSION_CONFLICT'
    host=HostControl();port=urlsplit(page.url).port
    host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
    assert query(other_pid,'document.get',payload)==doc
    assert LocalClient().snapshot(other_pid)==before
    assert query(pid,'node.editor_context',{'nodeId':nid})==locked
    assert errors==[]

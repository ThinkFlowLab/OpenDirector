"""Exercise the shipped client in real Chromium; the HTML is only a test harness."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from uuid import uuid4

from playwright.sync_api import sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover


def test_real_chromium_sync_reconnect_truncation_and_local_draft(tmp_path):
    root = Path(__file__).resolve().parents[2]
    web = tmp_path / 'browser-client'
    web.mkdir()
    build = """
import {build} from 'vite';
await build({configFile:false,logLevel:'silent',build:{outDir:process.argv[1],emptyOutDir:false,minify:false,
  lib:{entry:process.argv[2],formats:['es'],fileName:()=> 'client.js'}}});
"""
    subprocess.run(['node', '--input-type=module', '-e', build, str(web), str(root / 'apps/web/src/client/index.ts')],
                   cwd=root, check=True, capture_output=True, timeout=30)
    (web / 'index.html').write_text('''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>工程同步验证</title><p id="name"></p><p id="status"></p><script type="module">
import * as client from '/client.js';window.client=client;
window.begin=(projectId)=>{window.statuses=[];window.sync=new client.ProjectSyncClient();
sync.subscribe(()=>{const state=sync.getState();statuses.push(state.status);
document.getElementById('name').textContent=state.snapshot?.project.name??'';
document.getElementById('status').textContent=state.status});sync.start(projectId)};
</script></html>''')
    control = HostControl()
    control.start(web_directory=str(web), timeout=30)
    client = LocalClient()
    identity = client.submit({'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()),
        'command': 'project.create', 'expectedVersions': [], 'payload': {'name': '初始工程'}})['projectId']
    def rename(name):
        revision = client.snapshot(identity)['project']['revision']
        return client.submit({'contractVersion': 1, 'projectId': identity, 'operationId': str(uuid4()),
            'command': 'project.rename', 'expectedVersions': [{'objectType': 'project', 'id': identity, 'revision': revision}],
            'payload': {'name': name}})
    errors = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                context = browser.new_context()
                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(str(error)))
                link = client._post('/api/v1/host/bootstrap', {'contractVersion': 1})['url']
                page.goto(link)
                page.wait_for_function('typeof window.begin === "function"')
                # Abort real browser HTTP reads explicitly: loopback SSE may stay
                # reachable despite Chromium's system-offline simulation.
                page.evaluate('''()=>{const nativeFetch=window.fetch.bind(window);window.transportBlocked=false;
                  window.networkFault=new AbortController();window.fetch=(input,init={})=>{
                    if(transportBlocked)return Promise.reject(new TypeError('test transport disconnected'));
                    return nativeFetch(input,{...init,signal:AbortSignal.any([networkFault.signal,...(init.signal?[init.signal]:[])])})}}''')
                page.evaluate('(id)=>window.begin(id)', identity)
                page.wait_for_function('window.sync.getState().status === "connected"')
                assert page.locator('#name').inner_text() == '初始工程'
                draft_node, draft_client = str(uuid4()), str(uuid4())
                page.evaluate('''({projectId,nodeId,clientId})=>{
window.drafts=new client.TextDraftStore(projectId,clientId);
window.draftNode=nodeId;drafts.save(nodeId,'离线期间仍保留的草稿 ',null)}''',
                    {'projectId': identity, 'nodeId': draft_node, 'clientId': draft_client})
                context.set_offline(True)
                page.evaluate('window.transportBlocked=true;window.networkFault.abort()')
                # The shipped SSE inactivity watchdog is 20 seconds; offline flags alone
                # do not invalidate a still-reachable local host.
                page.wait_for_function('window.sync.getState().status === "reconnecting"', timeout=25000)
                assert page.locator('#name').inner_text() == '初始工程'  # Retained but explicitly stale.
                rename('离线修改一'); rename('离线修改二')
                # Fault/retention injection affects only this isolated test project.
                database = Path(os.environ['OPENDIRECTOR_PROJECTS_DIR']) / identity / 'project.sqlite3'
                with sqlite3.connect(database) as connection:
                    connection.execute('DELETE FROM change_sets WHERE cursor<=2')
                context.set_offline(False)
                page.evaluate('window.transportBlocked=false;window.networkFault=new AbortController()')
                page.wait_for_function('window.sync.getState().status === "connected" && window.sync.getState().snapshot.changeCursor === 3', timeout=15000)
                assert page.locator('#name').inner_text() == '离线修改二'
                assert page.evaluate('window.statuses.includes("resyncing")')
                assert page.evaluate('window.drafts.read(window.draftNode).text') == '离线期间仍保留的草稿 '
                second = context.new_page()
                second.on('pageerror', lambda error: errors.append(str(error)))
                second.goto(discover()['url'])
                second.wait_for_function('typeof window.begin === "function"')
                second.evaluate('(id)=>window.begin(id)', identity)
                second.wait_for_function('window.sync.getState().status === "connected"')
                page.close()
                assert control.status()['state'] == 'ready'
                rename('其他观察页面仍可接收')
                second.wait_for_function('window.sync.getState().status === "connected" && window.sync.getState().snapshot.changeCursor === 4')
                assert second.locator('#name').inner_text() == '其他观察页面仍可接收'
                assert second.evaluate('''({projectId,clientId,nodeId})=>
new client.TextDraftStore(projectId,clientId).read(nodeId).text''',
                    {'projectId': identity, 'clientId': draft_client, 'nodeId': draft_node}) == '离线期间仍保留的草稿 '
                second.close()
                assert control.status()['state'] == 'ready'
                assert not errors
            finally:
                browser.close()
    finally:
        control.stop(timeout=20)
    output = root / '.local/m1-06'
    output.mkdir(parents=True, exist_ok=True)
    (output / 'browser-report.json').write_text(json.dumps({'status': 'passed', 'sandbox': True,
        'realClient': True, 'offlineReconnect': True, 'historyTruncationResync': True,
        'draftPreserved': True, 'independentObservers': True, 'pageCloseKeepsHost': True}, indent=2) + '\n')

"""Configuration API and real CLI interoperate while the generation panel remains unopened."""
import json

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json
from .test_reference_content_handoff import cli, envelope, query
from .test_node_content import ROOT, create, opened, settle, version


def browser_query(page, pid, nid):
    return page.evaluate('''async ({pid,nid})=>{
        const session=await(await fetch('/api/v1/session')).json();
        const response=await fetch('/api/v1/query',{method:'POST',headers:{'Content-Type':'application/json','X-OpenDirector-CSRF':session.csrfToken},
            body:JSON.stringify({contractVersion:1,projectId:pid,query:'generation.get',payload:{nodeId:nid}})});
        if(!response.ok)throw new Error(await response.text());return response.json();
    }''', {'pid': pid, 'nid': nid})


def browser_save(page, command):
    return page.evaluate('''async command=>{
        const session=await(await fetch('/api/v1/session')).json();
        try{const response=await fetch('/api/v1/commands',{method:'POST',headers:{'Content-Type':'application/json','X-OpenDirector-CSRF':session.csrfToken},body:JSON.stringify(command)});
            if(!response.ok)throw new Error(await response.text());return response.json();}
        catch{return {unknown:true}}
    }''', command)


def save(config, parts):
    return envelope(config['projectId'], 'generation.save', {'nodeId': config['nodeId'],
        'specId': config['spec']['id'] if config['spec'] else None, 'promptParts': parts,
        'modelBinding': None, 'parameterSchemaKey': None, 'parameters': {}}, config['expectedVersions'])


def test_browser_cli_configuration_conflicts_unknown_response_and_host_restart(tmp_path):
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                client = LocalClient()
                pid = client.workspace()['projectId']
                target, card = create(page, client, pid, '文本', 'text')
                nid = target['id']
                before = cli('project', 'snapshot', pid)
                config = browser_query(page, pid, nid)
                assert config == query(pid, 'generation.get', {'nodeId': nid})
                assert config['spec'] is None and client.snapshot(pid) == before
                original = save(config, [{'type': 'text', 'text': '浏览器的生成意图'}])

                def lose(route):
                    route.fetch()
                    route.abort('failed')

                page.route('**/api/v1/commands', lose)
                assert browser_save(page, original) == {'unknown': True}
                page.unroute('**/api/v1/commands', lose)
                path = tmp_path / 'original-configuration.json'
                path.write_text(json.dumps(original, ensure_ascii=False), encoding='utf-8')
                found = cli('operation', 'get', original['operationId'], '--project', pid)
                receipt = found['receipt']
                assert found['status'] == 'found' and receipt['outcome'] == 'applied'
                assert cli('command', 'retry', '--file', str(path)) == receipt
                config = query(pid, 'generation.get', {'nodeId': nid})
                assert config['spec']['promptParts'] == original['payload']['promptParts']
                assert config['node']['currentResultVersionId'] is None
                expect(card.locator('.node-history-trigger')).to_have_count(0)
                assert client.snapshot(pid)['assets'] == client.snapshot(pid)['resultVersions'] == []

                source = cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.create',
                    {'kind': 'image', 'title': '空白参考', 'position': {'x': 120, 'y': 200}}))['location']['nodeId']
                stale = save(config, [{'type': 'text', 'text': '不应覆盖新增参考'}])
                add = envelope(pid, 'reference.add', {'sourceNodeId': source, 'targetNodeId': nid,
                    'role': 'reference'}, config['expectedVersions'])
                assert cli('command', 'submit', '--file', '-', payload=add)['outcome'] == 'applied'
                rejected = browser_save(page, stale)
                assert rejected['error']['code'] == 'VERSION_CONFLICT'
                config = browser_query(page, pid, nid)
                assert len(config['references']) == 1
                ref = config['references'][0]
                parts = [{'type': 'text', 'text': '参考 '}, {'type': 'reference', 'referenceId': ref['id']},
                         {'type': 'text', 'text': ' 和 '}, {'type': 'reference', 'referenceId': ref['id']}]
                assert browser_save(page, save(config, parts))['outcome'] == 'applied'
                current = query(pid, 'generation.get', {'nodeId': nid})
                assert current['spec']['promptParts'] == parts and current['references'] == [ref]
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                settle(page)

                locked = envelope(pid, 'node.set_lock', {'nodeId': nid, 'locked': True}, [version(current['node'])])
                assert cli('command', 'submit', '--file', '-', payload=locked)['outcome'] == 'applied'
                readonly = browser_query(page, pid, nid)
                assert next(o for o in readonly['operations'] if o['key'] == 'generation.save')['reason'] == 'node_locked'
                assert browser_save(page, save(readonly, parts))['error']['code'] == 'NODE_LOCKED'
                assert cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.set_lock',
                    {'nodeId': nid, 'locked': False}, [version(readonly['node'])]))['outcome'] == 'applied'
                current = query(pid, 'generation.get', {'nodeId': nid})
                invalid = save(current, parts)
                invalid['payload']['parameters'] = {'notValidated': 1}
                assert cli('command', 'submit', '--file', '-', payload=invalid, code=3)['error']['code'] == 'PARAMETERS_WITHOUT_MODEL'
                saved = cli('project', 'snapshot', pid)
                assert saved['assets'] == saved['resultVersions'] == saved['jobs'] == []
                page.reload()
                settle(page)
                assert browser_query(page, pid, nid) == current
                host.stop(timeout=20)
                host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
                assert cli('command', 'retry', '--file', str(path)) == receipt
                assert cli('project', 'snapshot', pid) == saved
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
                settle(page)
                assert browser_query(page, pid, nid) == current
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)

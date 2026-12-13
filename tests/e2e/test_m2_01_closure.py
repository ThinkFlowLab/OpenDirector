"""Stage acceptance: real content and configuration cross UI/CLI boundaries together.

All runtime/project directories are isolated by the root fixtures. The opaque-model
case uses attributed contract history as a fixture, never as evidence of a model call.
"""
from copy import deepcopy
import json

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json
from .test_canvas_references import ROOT, seed_text_evidence
from .test_generation_panel import configuration, open_panel, panel, save_outside
from .test_node_content import history_item, node, opened, png, settle, upload, version
from .test_reference_content_handoff import cli, envelope, query


def create_cli(pid, kind, title, x, y):
    return cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.create',
        {'kind': kind, 'title': title, 'position': {'x': x, 'y': y}}))['location']['nodeId']


def test_content_configuration_conversion_delete_unknown_cli_and_restart(tmp_path):
    host = HostControl()
    host.start(web_directory=ROOT/'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        source = create_cli(pid, 'text', '源正文', 150, 150)
        target = create_cli(pid, 'image', '空白目标', 850, 150)
        consumer = create_cli(pid, 'text', '文本下游', 150, 600)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            page.set_viewport_size({'width':1600,'height':1400})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                source_card = page.get_by_test_id('canvas-node-'+source)
                source_card.locator('.node-content').dblclick(position={'x':25, 'y':25})
                body = source_card.get_by_role('textbox', name='正文编辑')
                body.fill('第一版正式正文')
                save_outside(page, 'node.save_text')
                first_result = node(client, pid, source)['currentResultVersionId']
                dialog, prompt = open_panel(page, source)
                prompt.fill('与正式正文独立的生成意图')
                save_outside(page)
                source_configuration = configuration(client, pid, source)['spec']['promptParts']
                upload(page, source_card, {'name':'第二版.txt', 'mimeType':'text/plain', 'buffer':'第二版正式正文'.encode()}, text=True)
                expect(body).to_have_value('第二版正式正文')
                assert len(client.snapshot(pid)['resultVersions']) == 1
                save_outside(page, 'node.save_text')
                assert configuration(client, pid, source)['spec']['promptParts'] == source_configuration

                dialog, prompt = open_panel(page, target)
                prompt.fill('前后')
                prompt.press('Home')
                prompt.press('ArrowRight')
                dialog.get_by_role('button', name='添加生成参考').click()
                page.get_by_role('dialog', name='选择生成参考').get_by_role('option', name='源正文').click()
                expect(prompt).to_have_text('前源正文后')
                save_outside(page)
                target_configuration = configuration(client, pid, target)
                incoming = target_configuration['references'][0]
                assert target_configuration['node']['binding']['role'] == 'empty'
                assert target_configuration['node']['currentResultVersionId'] is None
                assert not target_configuration['modelAvailability']['available']

                # Adopting source history changes resolved input, never the downstream intent.
                source_card.locator('.node-history-trigger').click()
                history_item(page, 1).locator('.history-info').click()
                expect(history_item(page, 1)).to_have_attribute('data-current', 'true')
                settle(page)
                page.keyboard.press('Escape')
                current = configuration(client, pid, target)
                assert current['spec'] == target_configuration['spec'] and current['references'] == [incoming]
                preflight = query(pid, 'creation.preflight', {'nodeId':target})
                assert preflight['inputsReady'] and not preflight['executionAvailable']
                assert preflight['resolvedInputs'][0]['resultVersionId'] == first_result

                dialog, prompt = open_panel(page, consumer)
                prompt.fill('沿用')
                prompt.press('End')
                dialog.get_by_role('button', name='添加生成参考').click()
                page.get_by_role('dialog', name='选择生成参考').get_by_role('option', name='空白目标').click()
                expect(prompt).to_have_text('沿用空白目标')
                save_outside(page)
                outgoing = configuration(client, pid, consumer)['references'][0]
                target_card = page.get_by_test_id('canvas-node-'+target)
                content = png(640, 640)
                upload(page, target_card, {'name':'正式图片.png', 'mimeType':'image/png', 'buffer':content})
                confirmation = page.locator('.canvas-notification').filter(has_text='上传将移除')
                expect(confirmation.get_by_role('button', name='确认', exact=True)).to_be_visible()
                assert configuration(client, pid, target)['references'] == [incoming]
                confirmation.get_by_role('button', name='确认', exact=True).click()
                expect(target_card.locator('img.node-media')).to_be_visible()
                settle(page)
                material = configuration(client, pid, target)
                assert material['node']['binding']['role'] == 'material'
                assert material['references'] == []
                assert material['spec']['promptParts'] == [part for part in target_configuration['spec']['promptParts'] if part['type'] == 'text']
                assert configuration(client, pid, consumer)['references'] == [outgoing]
                target_card.locator('.node-content').click(position={'x':25, 'y':25})
                expect(panel(page)).to_have_count(0)
                assert query(pid, 'creation.preflight', {'nodeId':consumer})['inputsReady']

                locked = node(client, pid, consumer)
                cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.set_lock',
                    {'nodeId':consumer, 'locked':True}, [version(locked)]))
                expect(page.get_by_test_id('canvas-node-'+consumer).locator('.node-lock')).to_have_count(1)
                dialog, prompt = open_panel(page, consumer)
                expect(prompt).to_have_attribute('contenteditable', 'false')
                expect(dialog.get_by_role('button', name='添加生成参考')).to_be_disabled()
                page.keyboard.press('Escape')
                before = client.snapshot(pid)
                impact = query(pid, 'nodes.delete_preview', {'nodeIds':[target]})['impact']
                assert not impact['canDelete'] and consumer in impact['lockedNodeIds']
                rejected = cli('command', 'submit', '--file', '-', code=3, payload=envelope(pid, 'nodes.delete',
                    {'nodeIds':[target], 'impactFingerprint':impact['impactFingerprint']}, impact['expectedVersions']))
                assert rejected['error']['code'] == 'NODE_LOCKED' and client.snapshot(pid) == before
                cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.set_lock',
                    {'nodeId':consumer, 'locked':False}, [version(node(client, pid, consumer))]))
                expect(page.get_by_test_id('canvas-node-'+consumer).locator('.node-lock')).to_have_count(0)

                dialog, prompt = open_panel(page, consumer)
                prompt.press('End')
                prompt.press_sequentially(' 待保留')
                retained = client.snapshot(pid)
                impact = query(pid, 'nodes.delete_preview', {'nodeIds':[target]})['impact']
                cli('command', 'submit', '--file', '-', payload=envelope(pid, 'nodes.delete',
                    {'nodeIds':[target], 'impactFingerprint':impact['impactFingerprint']}, impact['expectedVersions']))
                expect(target_card).to_have_count(0)
                expect(prompt).to_have_text('沿用 待保留')
                expect(dialog).to_have_attribute('data-status', 'conflict')
                after = client.snapshot(pid)
                assert after['references'] == []
                assert not any(spec['ownerNodeId'] == target for spec in after['generationSpecs'])
                for collection in ['assets', 'resultVersions', 'inputSnapshots', 'jobs', 'adoptionRecords']:
                    assert after[collection] == retained[collection]
                dialog.get_by_role('button', name='保留草稿并更新基线').click()
                expect(dialog).to_have_attribute('data-status', 'dirty')

                originals = []
                def lose(route):
                    value = route.request.post_data_json
                    if value['command'] == 'generation.save':
                        originals.append(value)
                        route.fetch()
                        route.abort('failed')
                    else:
                        route.continue_()
                page.route('**/api/v1/commands', lose)
                page.mouse.click(1450, 870)
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.unroute('**/api/v1/commands', lose)
                assert len(originals) == 1
                original = originals[0]
                path = tmp_path/'original-stage8-save.json'
                path.write_text(json.dumps(original, ensure_ascii=False), encoding='utf-8')
                saved = cli('project', 'snapshot', pid)
                receipt = cli('operation', 'get', original['operationId'], '--project', pid)['receipt']
                assert cli('command', 'retry', '--file', str(path)) == receipt
                assert cli('project', 'snapshot', pid) == saved
                page.reload()
                page.wait_for_function('()=>!!document.querySelector(".canvas-surface")')
                dialog, prompt = open_panel(page, consumer)
                expect(prompt).to_have_text('沿用 待保留')
                expect(dialog).to_have_attribute('data-status', 'unknown')
                dialog.get_by_role('button', name='核对原操作', exact=True).click()
                expect(dialog).to_have_attribute('data-status', 'saved')
                expect(dialog.get_by_role('button', name='生成', exact=True)).to_be_disabled()
                assert query(pid, 'generation.get', {'nodeId':consumer})['spec']['promptParts'] == [{'type':'text', 'text':'沿用 待保留'}]
                assert configuration(client, pid, source)['spec']['promptParts'] == source_configuration
                asset_id = next(r['asset']['assetId'] for r in saved['resultVersions'] if r['nodeId'] == target)
                output = tmp_path/'retained-stage8.png'
                cli('asset', 'download', '--project', pid, '--asset', asset_id, '--output', str(output))
                assert output.read_bytes() == content
                assert saved['jobs'] == saved['inputSnapshots'] == []
                host.stop(timeout=20)
                host.start(web_directory=ROOT/'apps/web/dist', timeout=30)
                client = LocalClient()
                assert cli('command', 'retry', '--file', str(path)) == receipt
                assert client.snapshot(pid) == saved
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion':1})['url'])
                settle(page)
                dialog, prompt = open_panel(page, consumer)
                expect(prompt).to_have_text('沿用 待保留')
                expect(dialog).to_have_attribute('data-status', 'saved')
                expect(page.locator('[data-reference-id]')).to_have_count(0)
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_opaque_model_configuration_survives_ui_cli_history_and_host_restart():
    state = seed_text_evidence()
    pid = state['project']['id']
    spec = state['generationSpecs'][0]
    target = spec['ownerNodeId']
    block = {key:deepcopy(spec[key]) for key in ['modelBinding', 'parameterSchemaKey', 'parameters']}
    assert block['modelBinding'] is not None
    host = HostControl()
    host.start(web_directory=ROOT/'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        client.enter_workspace(pid)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                before = client.snapshot(pid)
                dialog, prompt = open_panel(page, target)
                expect(dialog.get_by_role('button', name='生成', exact=True)).to_be_disabled()
                dialog.get_by_role('button', name='生成模型').click()
                expect(dialog.locator('.generation-model-popover')).to_contain_text(block['modelBinding']['modelId'])
                assert json.loads(dialog.locator('.generation-model-popover pre').inner_text()) == {
                    'model':block['modelBinding'], 'schema':block['parameterSchemaKey'], 'parameters':block['parameters']}
                page.keyboard.press('Escape')
                prompt.fill('只修改提示词，保留不可用模型配置')
                save_outside(page)
                config = query(pid, 'generation.get', {'nodeId':target})
                assert {key:config['spec'][key] for key in block} == block
                assert config['modelAvailability'] == {'available':False, 'reason':'model_unavailable'}
                changed = {**deepcopy(block), 'parameters':{**block['parameters'], 'unverifiedStage8Option':1}}
                rejected = cli('command', 'submit', '--file', '-', code=3, payload=envelope(pid, 'generation.save', {
                    'nodeId':target, 'specId':config['spec']['id'], 'promptParts':config['spec']['promptParts'], **changed}, config['expectedVersions']))
                assert rejected['error']['code'] == 'MODEL_UNAVAILABLE'
                card = page.get_by_test_id('canvas-node-'+target)
                card.locator('.node-history-trigger').click()
                history_item(page, 1).locator('.history-info').click()
                expect(history_item(page, 1)).to_have_attribute('data-current', 'true')
                settle(page)
                page.keyboard.press('Escape')
                current = query(pid, 'generation.get', {'nodeId':target})
                assert current['spec'] == config['spec'] and current['references'] == config['references']
                saved = client.snapshot(pid)
                for collection in ['assets', 'resultVersions', 'inputSnapshots', 'jobs', 'references']:
                    assert saved[collection] == before[collection]
                host.stop(timeout=20)
                host.start(web_directory=ROOT/'apps/web/dist', timeout=30)
                assert query(pid, 'generation.get', {'nodeId':target}) == current
                assert LocalClient().snapshot(pid) == saved
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion':1})['url'])
                settle(page)
                dialog, prompt = open_panel(page, target)
                expect(prompt).to_have_text('只修改提示词，保留不可用模型配置')
                expect(dialog.get_by_role('button', name='生成', exact=True)).to_be_disabled()
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)

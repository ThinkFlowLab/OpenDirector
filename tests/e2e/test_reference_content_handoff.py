"""Continuous local-content/reference acceptance through the UI and actual CLI processes."""
import json
import subprocess
import sys
from uuid import uuid4
import wave

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json
from .test_asset_browser import choose, enter, library, open_library
from .test_canvas_references import ROOT, begin, center, edge, port
from .test_node_content import create, history_item, node, opened, png, settle, upload, version


def cli(*args, payload=None, code=0):
    result = subprocess.run([sys.executable, '-m', 'opendirector_cli', *args],
                            input=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == code, (result.stdout, result.stderr)
    value = json.loads(result.stdout)
    if code:
        assert json.loads(result.stderr)['code'] == value['error']['code']
    else:
        assert result.stderr == ''
    return value


def envelope(pid, name, payload, versions=()):
    return {'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()),
            'command': name, 'payload': payload, 'expectedVersions': list(versions)}


def query(pid, name, payload):
    return cli('query', '--file', '-', payload={'contractVersion': 1, 'projectId': pid,
                                               'query': name, 'payload': payload})


def body_connect(page, source, target):
    begin(page, source, 'out')
    page.mouse.move(*center(page.get_by_test_id('canvas-node-' + target).locator('.node-content')), steps=10)
    page.mouse.up()
    settle(page)


def menu(page, card):
    card.locator('.node-card-heading').click(button='right')
    return page.get_by_role('menu', name='节点操作菜单')


def test_four_contents_references_lock_delete_cli_handoff_and_reopen(tmp_path):
    movie, sound = tmp_path / 'sample.mp4', tmp_path / 'sample.wav'
    result = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=teal:s=32x24:r=25:d=2',
                             '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(movie)],
                            capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    with wave.open(str(sound), 'wb') as output:
        output.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        output.writeframes(b'\0\0' * 16000)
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
                created = [create(page, client, pid, title, kind) for title, kind in
                           [('文本', 'text'), ('图片', 'image'), ('视频', 'video'), ('音频', 'audio')]]
                (text, tcard), (image, icard), (video, vcard), (audio, acard) = created
                state = client.snapshot(pid)
                coordinates = [(150, 160), (600, 160), (150, 650), (650, 650)]
                layout = envelope(pid, 'canvas.layout', {'nodes': [
                    {'nodeId': record['id'], 'x': x, 'y': y} for (record, _), (x, y) in zip(created, coordinates)], 'groups': []},
                    [version(n) for n in state['nodes']])
                assert cli('command', 'submit', '--file', '-', payload=layout)['outcome'] == 'applied'
                page.wait_for_function('(id)=>Math.abs(document.querySelector(`[data-node-id="${id}"]`).getBoundingClientRect().x-150)<1', arg=text['id'])

                # Local text import is a draft until an explicit outside click saves it.
                tcard.locator('.node-content').dblclick()
                editor = tcard.get_by_role('textbox', name='正文编辑')
                editor.fill('第一版正文')
                page.mouse.click(1350, 950)
                expect(editor).to_have_count(0)
                settle(page)
                upload(page, tcard, {'name': '第二版.txt', 'mimeType': 'text/plain', 'buffer': '导入的第二版正文'.encode()}, text=True)
                expect(editor).to_have_value('导入的第二版正文')
                assert len(client.snapshot(pid)['resultVersions']) == 1
                page.mouse.click(1350, 950)
                expect(editor).to_have_count(0)
                settle(page)

                # Blank input references survive until the user confirms material conversion.
                body_connect(page, text['id'], image['id'])
                incoming = client.snapshot(pid)['references'][0]
                first_image = png(16, 16)
                upload(page, icard, {'name': '第一张.png', 'mimeType': 'image/png', 'buffer': first_image})
                expect(page.locator('.canvas-notification').filter(has_text='上传将移除').get_by_role('button', name='确认', exact=True)).to_be_visible()
                expect(edge(page, incoming['id'])).to_have_count(1)
                page.locator('.canvas-notification').filter(has_text='上传将移除').get_by_role('button', name='确认', exact=True).click()
                expect(icard.locator('img')).to_be_visible()
                settle(page)
                expect(edge(page, incoming['id'])).to_have_count(0)
                assert node(client, pid, image['id'])['binding']['role'] == 'material'
                upload(page, icard, {'name': '第二张.png', 'mimeType': 'image/png', 'buffer': png(9, 9)})
                expect(icard.locator('.node-history-trigger')).to_have_text('2')
                settle(page)
                icard.locator('.node-history-trigger').click()
                history_item(page, 1).locator('.history-info').click()
                expect(history_item(page, 1)).to_have_attribute('data-current', 'true')
                settle(page)
                page.keyboard.press('Escape')
                before = client.snapshot(pid)
                upload(page, icard, {'name': '损坏.png', 'mimeType': 'image/png', 'buffer': b'not an image'})
                expect(page.locator('.notification--error')).to_be_visible()
                assert client.snapshot(pid) == before
                upload(page, vcard, str(movie))
                expect(vcard.locator('video')).to_have_count(1)
                settle(page)
                upload(page, acard, str(sound))
                expect(acard.locator('audio')).to_have_count(1)
                settle(page)
                for source in [image['id'], video['id'], audio['id'], text['id']]:
                    body_connect(page, source, text['id'])
                expect(page.locator('[data-reference-id]')).to_have_count(4)
                refs = client.snapshot(pid)['references']
                assert all(item['state'] == 'pending' for item in query(pid, 'reference.status', {'targetNodeId': text['id']})['items'])

                # A real CLI edit conflicts with a dirty browser draft, including after reload.
                tcard.locator('.node-content').dblclick()
                editor.fill('保留的本机草稿')
                current = node(client, pid, text['id'])
                original = envelope(pid, 'node.save_text', {'nodeId': text['id'], 'text': '真实 CLI 接手写入', 'format': 'plain',
                    'baseResultVersionId': current['currentResultVersionId'], 'baseSelectionRevision': current['selectionRevision'], 'importToken': None}, [version(current)])
                receipt = cli('command', 'submit', '--file', '-', payload=original)
                assert receipt['outcome'] == 'applied'
                expect(tcard.get_by_role('button', name='以当前版本继续编辑')).to_be_visible()
                expect(editor).to_have_value('保留的本机草稿')
                page.reload()
                settle(page)
                tcard.locator('.node-content').dblclick()
                expect(editor).to_have_value('保留的本机草稿')
                expect(tcard.get_by_role('button', name='以当前版本继续编辑')).to_be_visible()
                editor.press('Control+Enter')
                assert len([r for r in client.snapshot(pid)['resultVersions'] if r['nodeId'] == text['id']]) == 3
                tcard.get_by_role('button', name='以当前版本继续编辑').click()
                page.mouse.click(1350, 950)
                expect(editor).to_have_count(0)
                settle(page)
                expect(tcard.get_by_label('正文预览')).to_have_text('保留的本机草稿')
                assert query(pid, 'node.get', {'nodeId': text['id']})['node'] == node(client, pid, text['id'])
                for sequence in [1, 4]:
                    tcard.locator('.node-history-trigger').click()
                    history_item(page, sequence).locator('.history-info').click()
                    expect(history_item(page, sequence)).to_have_attribute('data-current', 'true')
                    settle(page)
                    page.keyboard.press('Escape')
                assert client.snapshot(pid)['references'] == refs

                menu(page, tcard).get_by_role('menuitem', name='锁定内容', exact=True).click()
                settle(page)
                expect(page.get_by_role('toolbar',name='节点工具栏').get_by_role('button', name='导入文本', exact=True)).to_be_disabled()
                tcard.locator('.node-content').dblclick()
                expect(editor).to_have_count(0)
                tcard.locator('.node-history-trigger').click()
                expect(history_item(page, 1)).to_have_attribute('aria-disabled', 'true')
                page.keyboard.press('Escape')
                before = client.snapshot(pid)
                locked = node(client, pid, text['id'])
                attempt = envelope(pid, 'node.save_text', {**original['payload'], 'text': '不应写入',
                    'baseResultVersionId': locked['currentResultVersionId'], 'baseSelectionRevision': locked['selectionRevision']}, [version(locked)])
                assert cli('command', 'submit', '--file', '-', payload=attempt, code=3)['error']['code'] == 'NODE_LOCKED'
                impact = query(pid, 'nodes.delete_preview', {'nodeIds': [image['id']]})['impact']
                assert not impact['canDelete'] and text['id'] in impact['lockedNodeIds']
                deletion = envelope(pid, 'nodes.delete', {'nodeIds': [image['id']], 'impactFingerprint': impact['impactFingerprint']}, impact['expectedVersions'])
                assert cli('command', 'submit', '--file', '-', payload=deletion, code=3)['error']['code'] == 'NODE_LOCKED'
                assert client.snapshot(pid) == before
                expect(menu(page, tcard).get_by_role('menuitem', name='删除选中节点')).to_be_disabled()
                page.keyboard.press('Escape')
                x, y = center(tcard.locator('.node-content'))
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x+20, y+15, steps=5)
                page.mouse.up()
                settle(page)
                assert node(client, pid, text['id'])['presentation']['x'] == 170
                current = node(client, pid, text['id'])
                assert cli('command', 'submit', '--file', '-', payload=envelope(pid, 'node.set_lock',
                    {'nodeId': text['id'], 'locked': False}, [version(current)]))['outcome'] == 'applied'
                expect(tcard.locator('.node-lock')).to_have_count(0)

                # UI deletion cleans all current references while every formal file/version survives.
                retained = client.snapshot(pid)
                menu(page, tcard).get_by_role('menuitem', name='删除选中节点').click()
                expect(tcard).to_have_count(0)
                settle(page)
                after = client.snapshot(pid)
                assert after['references'] == [] and not any(s['ownerNodeId'] == text['id'] for s in after['generationSpecs'])
                assert after['assets'] == retained['assets'] and after['resultVersions'] == retained['resultVersions']
                impact = query(pid, 'nodes.delete_preview', {'nodeIds': [image['id']]})['impact']
                assert cli('command', 'submit', '--file', '-', payload=envelope(pid, 'nodes.delete',
                    {'nodeIds': [image['id']], 'impactFingerprint': impact['impactFingerprint']}, impact['expectedVersions']))['outcome'] == 'applied'
                expect(icard).to_have_count(0)
                state = client.snapshot(pid)
                assert len(state['assets']) == len(state['resultVersions']) == 8
                image_asset = next(r['asset']['assetId'] for r in state['resultVersions'] if r['nodeId'] == image['id'] and r['sequence'] == 1)
                assert query(pid, 'asset.get', {'assetId': image_asset})['entry']['origin']['state'] == 'deleted'
                open_library(page)
                enter(page, state['project']['name'])
                expect(library(page).locator('[data-asset-id]')).to_have_count(8)
                choose(page, image_asset)
                expect(library(page).get_by_role('button', name='定位', exact=True)).to_be_disabled()
                expect(library(page).get_by_role('button', name='下载', exact=True)).to_be_enabled()
                downloaded = tmp_path / 'retained.png'
                cli('asset', 'download', '--project', pid, '--asset', image_asset, '--output', str(downloaded))
                assert downloaded.read_bytes() == first_image
                page.keyboard.press('Escape')
                saved = cli('project', 'snapshot', pid)
                page.close()
                assert cli('project', 'snapshot', pid) == saved
                host.stop(timeout=20)
                host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
                assert cli('project', 'snapshot', pid) == saved
                # Retrying an old successful text save after deletion cannot resurrect the node.
                assert cli('command', 'retry', '--file', '-', payload=original) == receipt
                assert LocalClient().snapshot(pid) == saved
                reopened = opened(browser)
                reopened.on('pageerror', lambda error: errors.append(str(error)))
                expect(reopened.locator('[data-node-id]')).to_have_count(2)
                expect(reopened.locator('[data-reference-id]')).to_have_count(0)
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_cli_takes_over_browser_unknown_connected_request_without_duplicate(tmp_path):
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            try:
                client = LocalClient()
                pid = client.workspace()['projectId']
                source, card = create(page, client, pid, '文本', 'text')
                sent = []

                def lose(route):
                    sent.append(route.request.post_data_json)
                    route.fetch()
                    route.abort('failed')

                page.route('**/api/v1/commands', lose)
                card.hover()
                port(page, source['id'], 'out').click()
                page.get_by_role('menu', name='添加下游节点').get_by_role('menuitem', name='图片', exact=True).click()
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.unroute('**/api/v1/commands', lose)
                assert len(sent) == 1 and sent[0]['command'] == 'node.create_connected'
                original = tmp_path / 'original.json'
                original.write_text(json.dumps(sent[0], ensure_ascii=False), encoding='utf-8')
                found = cli('operation', 'get', sent[0]['operationId'], '--project', pid)
                assert found['status'] == 'found' and found['receipt']['outcome'] == 'applied'
                before = cli('project', 'snapshot', pid)
                assert cli('command', 'retry', '--file', str(original)) == found['receipt']
                assert client.snapshot(pid) == before
                # The UI still resolves its own pending request from the ledger, not node counts.
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.reload()
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                target_id = found['receipt']['location']['nodeId']
                # The original command already saved its prompt; recovery is read-only.
                page.get_by_role('button', name='核对结果', exact=True).click()
                settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(2)
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                saved = cli('project', 'snapshot', pid)
                assert saved['changeCursor'] == before['changeCursor']
                for collection in ['nodes', 'references', 'assets', 'resultVersions', 'inputSnapshots', 'jobs', 'adoptionRecords']:
                    assert saved[collection] == before[collection]
                config = query(pid, 'generation.get', {'nodeId':target_id})
                assert config['spec']['promptParts'] == [{'type':'reference', 'referenceId':saved['references'][0]['id']}]
                assert config['spec']['revision'] == before['generationSpecs'][0]['revision']
                assert cli('command', 'retry', '--file', str(original)) == found['receipt']
                assert cli('project', 'snapshot', pid) == saved
                host.stop(timeout=20)
                host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
                assert cli('command', 'retry', '--file', str(original)) == found['receipt']
                assert cli('project', 'snapshot', pid) == saved
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
                settle(page)
                expect(page.locator('[data-reference-id]')).to_have_count(1)
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)

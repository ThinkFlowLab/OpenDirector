"""Real Chromium ports, reference transactions, evidence, and connection gestures."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json

ROOT = Path(__file__).resolve().parents[2]


def command(client, pid, name, payload, versions=()):
    return client.submit({'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()),
                         'command': name, 'payload': payload, 'expectedVersions': list(versions)})


def version(record, kind='node'):
    return {'objectType': kind, 'id': record['id'], 'revision': record['revision']}


def create(client, pid, kind, x, y):
    out = command(client, pid, 'node.create', {'kind': kind, 'title': kind, 'position': {'x': x, 'y': y}})
    assert out['outcome'] == 'applied'
    return out['location']['nodeId']


def opened(browser):
    page = browser.new_page(viewport={'width': 1600, 'height': 1050})
    page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page


def port(page, nid, side):
    return page.get_by_test_id('canvas-node-' + nid).locator(f'.node-port[data-handleid="{side}"]')


def center(locator):
    box = locator.bounding_box()
    assert box
    return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2


def begin(page, nid, side):
    expect(page.locator('.project-sync-status')).not_to_have_text(re.compile('正在保存|结果待核对|正在切换'))
    page.get_by_test_id('canvas-node-' + nid).hover()
    expect(port(page,nid,side)).to_have_attribute('aria-disabled','false')
    x, y = center(port(page, nid, side))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + (40 if side == 'out' else -40), y, steps=4)
    preview = page.get_by_test_id('reference-connection-preview')
    expect(preview).to_have_count(1)
    assert preview.locator('.react-flow__connection-path').evaluate('el=>el.getTotalLength()') > 20


def connect(page, nid, side, other, other_side):
    begin(page, nid, side)
    page.mouse.move(*center(port(page, other, other_side)), steps=12)
    page.mouse.up()


def edge(page, identity):
    return page.get_by_test_id('reference-edge-' + identity)


def path_point(locator, fraction=.5):
    return locator.evaluate('''(el,fraction)=>{const point=el.getPointAtLength(el.getTotalLength()*fraction);
        const result=new DOMPoint(point.x,point.y).matrixTransform(el.getScreenCTM());return [result.x,result.y]}''', fraction)


def self_preview_path(page, nid, ratio=.5):
    page.wait_for_function('''({nid,ratio})=>{const path=document.querySelector('[data-testid="reference-connection-preview"] .react-flow__connection-path');
        const body=document.querySelector(`[data-node-id="${nid}"] .node-card-body`);if(!path||!body)return false;
        const end=path.getPointAtLength(path.getTotalLength()).matrixTransform(path.getScreenCTM()),box=body.getBoundingClientRect();
        return Math.abs(end.x-box.x-box.width*ratio)<1.5&&Math.abs(end.y-box.y)<1.5}''', arg={'nid':nid,'ratio':ratio})
    return page.get_by_test_id('reference-connection-preview').locator('.react-flow__connection-path').get_attribute('d')


def test_ports_both_directions_self_loop_and_atomic_connected_menus():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        a, b = create(client, pid, 'text', 240, 240), create(client, pid, 'image', 900, 240)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors, requests = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda req: requests.append(req.post_data_json) if req.url.endswith('/commands') else None)
            try:
                # Empty nodes have both ports. Starting from the left still creates A -> B.
                expect(port(page, a, 'in')).to_have_count(1)
                initial = client.snapshot(pid)
                page.get_by_test_id('canvas-node-' + a).hover()
                port(page, a, 'out').click()
                expect(page.get_by_role('menu', name='添加下游节点').get_by_role('menuitem')).to_have_count(6)
                expect(page.get_by_role('menu', name='添加下游节点').get_by_role('menuitem', name='时间线', exact=True)).to_be_disabled()
                page.keyboard.press('Escape')
                assert client.snapshot(pid) == initial
                connect(page, b, 'in', a, 'out')
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                ref = client.snapshot(pid)['references'][0]
                spec = client.snapshot(pid)['generationSpecs'][0]
                assert ref['sourceNodeId'] == a and spec['ownerNodeId'] == b
                expect(edge(page, ref['id'])).to_have_attribute('data-reference-state', 'unavailable')
                assert edge(page, ref['id']).locator('title').text_content().endswith('参考内容尚未就绪')
                reference_request = next(request for request in reversed(requests) if request['command'] == 'reference.add')
                assert reference_request['payload']['sourceNodeId'] == a and reference_request['payload']['targetNodeId'] == b
                assert not any(v['id'] == a for v in reference_request['expectedVersions'])
                # The input-first preview's arrow points to the fixed input, not towards the moving pointer.
                begin(page, a, 'in')
                expect(page.get_by_test_id('reference-connection-preview')).to_have_attribute('data-direction', 'upstream')
                page.keyboard.press('Escape')
                expect(page.get_by_test_id('reference-connection-preview')).to_have_count(0)
                page.mouse.up()
                assert len(client.snapshot(pid)['references']) == 1
                # An explicit self-port preview matches the continuous right-to-top formal arc.
                begin(page, a, 'out')
                page.mouse.move(*center(port(page, a, 'in')), steps=12)
                preview_path = self_preview_path(page, a)
                page.mouse.up()
                expect(page.locator('[data-reference-id]')).to_have_count(2)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                self_ref = next(r for r in client.snapshot(pid)['references'] if r['sourceNodeId'] == a and r['id'] != ref['id'])
                path = edge(page, self_ref['id']).locator('.react-flow__edge-path')
                assert path.get_attribute('d') == preview_path
                assert path.evaluate('el=>el.getTotalLength()') < 600
                box = page.get_by_test_id('canvas-node-' + a).locator('.node-card-body').bounding_box()
                end = path_point(path, 1)
                assert abs(end[0]-box['x']-box['width']*.5) < 1.5 and abs(end[1]-box['y']) < 1.5
                # Both fixed-side plus menus derive their choices from the public candidate query.
                page.get_by_test_id('canvas-node-' + b).hover()
                port(page, b, 'in').click()
                upstream = page.get_by_role('menu', name='添加上游节点')
                expect(upstream.get_by_role('menuitem', name='视频', exact=True)).to_be_enabled()
                expect(upstream.get_by_role('menuitem', name='音频', exact=True)).to_be_enabled()
                before = client.snapshot(pid)
                page.keyboard.press('Escape')
                assert client.snapshot(pid) == before
                port(page, b, 'in').click()
                upstream.get_by_role('menuitem', name='文本', exact=True).click()
                expect(page.locator('[data-node-id]')).to_have_count(3)
                expect(page.locator('[data-reference-id]')).to_have_count(3)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                state = client.snapshot(pid)
                new_source = next(n for n in state['nodes'] if n['id'] not in {a, b})
                assert new_source['revision'] == 1
                assert next(r for r in state['references'] if r['sourceNodeId'] == new_source['id'])['targetSpecId'] == ref['targetSpecId']
                # Output -> blank pane creates one new target and reference in one operation.
                begin(page, b, 'out')
                page.mouse.move(1020, 820, steps=12)
                page.mouse.up()
                downstream = page.get_by_role('menu', name='添加下游节点')
                expect(downstream).to_be_visible()
                known_ids = {a, b, new_source['id']}
                # The target, reference and prompt chip are one atomic command.
                # Await its receipt rather than the optimistic edge or a second save.
                with page.expect_response(lambda response: response.url.endswith('/commands') and
                                          response.request.post_data_json['command'] == 'node.create_connected'):
                    downstream.get_by_role('menuitem', name='音频', exact=True).click()
                expect(page.locator('[data-node-id]')).to_have_count(4)
                expect(page.locator('[data-reference-id]')).to_have_count(4)
                connected = [r for r in requests if r['command'] == 'node.create_connected']
                assert [r['payload']['direction'] for r in connected] == ['upstream', 'downstream']
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                page.reload()
                expect(page.locator('[data-reference-id]')).to_have_count(4)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expect(page.locator('[data-reference-state="unavailable"]')).to_have_count(4)
                page.get_by_test_id('canvas-node-' + a).hover()
                output = ROOT / '.local/reference-canvas'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output / 'ports-and-self-loop.png'))
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_motion_input_port_reuses_upstream_creation_dragging_and_self_reference(tmp_path):
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=45)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        motion = create(client, pid, 'motion', 800, 300)
        source = create(client, pid, 'video', 240, 680)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                card = page.get_by_test_id('canvas-node-' + motion)
                tools = page.get_by_role('navigation', name='创作工具').locator('.creation-tools')
                assert tools.locator('button').evaluate_all('(els)=>els.map(el=>el.getAttribute("aria-label"))') == [
                    '文本', '图片', '视频', '音频', '动效', '时间线']
                motion_icon = tools.get_by_role('button', name='动效', exact=True).locator('svg').inner_html()
                assert card.locator('.node-card-heading > svg').inner_html() == motion_icon
                icon_sizes = tools.evaluate('''root => {
                    const size = label => {
                        const svg = root.querySelector(`button[aria-label="${label}"] svg`);
                        const box = svg.getBBox(), bounds = svg.getBoundingClientRect();
                        const stroke = parseFloat(getComputedStyle(svg.querySelector('path, rect')).strokeWidth);
                        return {width: bounds.width, height: bounds.height,
                            drawnHeight: (box.height + stroke) * bounds.height / svg.viewBox.baseVal.height,
                            center: (box.y + box.height / 2) * bounds.height / svg.viewBox.baseVal.height};
                    };
                    return {motion: size('动效'), video: size('视频')};
                }''')
                assert icon_sizes['motion']['width'] == icon_sizes['video']['width']
                assert icon_sizes['motion']['height'] == icon_sizes['video']['height']
                assert abs(icon_sizes['motion']['drawnHeight'] - icon_sizes['video']['drawnHeight']) < 1
                assert abs(icon_sizes['motion']['center'] - icon_sizes['video']['center']) < 1
                page.get_by_role('navigation', name='创作工具').screenshot(path=str(tmp_path / 'motion-toolbar.png'))
                expect(port(page, motion, 'in')).to_have_count(1)
                expect(port(page, motion, 'out')).to_have_count(1)
                card.hover()
                port(page, motion, 'in').click()
                menu = page.get_by_role('menu', name='添加上游节点')
                expect(menu.get_by_role('menuitem', name='文本', exact=True)).to_be_enabled()
                expect(menu.get_by_role('menuitem', name='时间线', exact=True)).to_be_disabled()
                assert menu.get_by_role('menuitem', name='动效', exact=True).locator('svg').inner_html() == motion_icon
                menu.get_by_role('menuitem', name='文本', exact=True).click()
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                state = client.snapshot(pid)
                spec = next(s for s in state['generationSpecs'] if s['ownerNodeId'] == motion)
                upstream = next(n for n in state['nodes'] if n['kind'] == 'text')
                assert any(r['targetSpecId'] == spec['id'] and r['sourceNodeId'] == upstream['id']
                           for r in state['references'])
                connect(page, source, 'out', motion, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(2)
                connect(page, motion, 'out', motion, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(3)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                state = client.snapshot(pid)
                assert any(r['sourceNodeId'] == motion and r['targetSpecId'] == spec['id']
                           for r in state['references'])
                node = next(n for n in state['nodes'] if n['id'] == motion)
                out = command(client, pid, 'node.set_lock', {'nodeId': motion, 'locked': True}, [version(node)])
                assert out['outcome'] == 'applied'
                expect(port(page, motion, 'in')).to_have_attribute('aria-disabled', 'true')
                expect(port(page, motion, 'out')).to_have_attribute('aria-disabled', 'false')
                assert not state['jobs']
                tools.get_by_role('button', name='动效', exact=True).click()
                expect(page.locator('[data-node-kind="motion"]')).to_have_count(2)
                expect(page.locator('[data-node-kind="motion"][data-pending-creation]')).to_have_count(0)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                assert len([n for n in client.snapshot(pid)['nodes'] if n['kind'] == 'motion']) == 2
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_edge_selection_context_actions_locks_and_drag_rejections():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        a, b = create(client, pid, 'video', 240, 240), create(client, pid, 'image', 900, 240)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)
                command(client, pid, 'node.set_lock', {'nodeId': b, 'locked': True}, [version(target)])
                expect(page.get_by_test_id('canvas-node-' + b)).to_have_class(re.compile('is-locked'))
                before = client.snapshot(pid)
                begin(page, a, 'out')
                page.mouse.move(*center(page.get_by_test_id('canvas-node-' + b).locator('.node-content')), steps=12)
                page.mouse.up()
                expect(page.locator('.notification-message').filter(has_text='目标节点已锁定')).to_be_visible()
                assert client.snapshot(pid) == before
                target = next(n for n in before['nodes'] if n['id'] == b)
                command(client, pid, 'node.set_lock', {'nodeId': b, 'locked': False}, [version(target)])
                expect(page.get_by_test_id('canvas-node-' + b)).not_to_have_class(re.compile('is-locked'))
                before = client.snapshot(pid)
                connect(page, a, 'out', b, 'out')
                expect(page.locator('.notification-message').filter(has_text='右侧输出端和左侧输入端')).to_be_visible()
                assert client.snapshot(pid) == before
                # Image -> video is supported, including with empty sources.
                connect(page, b, 'out', a, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                # An immediate local edge is not a durable receipt.
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                ref = client.snapshot(pid)['references'][0]
                # Node layout remains draggable with an edge present; ports and geometry follow it.
                body = page.get_by_test_id('canvas-node-' + b).locator('.node-content')
                x, y = center(body)
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 30, y + 20, steps=6)
                page.mouse.up()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expect(page.get_by_test_id('canvas-node-' + b)).to_have_count(1)
                assert len(client.snapshot(pid)['references']) == 1
                # Pan mode treats the edge as canvas, keeping selection and project data unchanged.
                point = path_point(edge(page, ref['id']).locator('.react-flow__edge-interaction'))
                canvas = page.get_by_test_id('workspace-canvas')
                old_x, old_y = float(canvas.get_attribute('data-viewport-x')), float(canvas.get_attribute('data-viewport-y'))
                before_pan = client.snapshot(pid)
                page.get_by_role('button', name='平移工具', exact=True).click()
                page.mouse.move(*point)
                page.mouse.down()
                page.mouse.move(point[0] + 20, point[1] + 15, steps=5)
                page.mouse.up()
                expect(canvas).to_have_attribute('data-viewport-x', str(int(old_x + 20)))
                expect(canvas).to_have_attribute('data-viewport-y', str(int(old_y + 15)))
                assert client.snapshot(pid) == before_pan
                page.get_by_role('button', name='选择工具', exact=True).click()
                # A reference menu only offers removal; there is no second inactive state.
                point = path_point(edge(page, ref['id']).locator('.react-flow__edge-interaction'))
                page.mouse.click(*point, button='right')
                menu = page.get_by_role('menu', name='参考操作菜单')
                expect(menu.get_by_role('menuitem')).to_have_count(1)
                expect(menu.get_by_role('menuitem', name='移除参考')).to_be_enabled()
                page.keyboard.press('Escape')
                page.mouse.click(*point)
                begin(page, b, 'out')  # Selecting an edge must not cover the node's port hit area.
                page.keyboard.press('Escape')
                page.mouse.up()
                # A context menu cannot silently rebase its captured target version.
                page.mouse.click(*point, button='right')
                expect(menu).to_be_visible()
                target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == a)
                command(client, pid, 'node.rename', {'nodeId': a, 'title': '更新的目标'}, [version(target)])
                expect(page.get_by_test_id('canvas-node-' + a).locator('.node-card-heading')).to_have_text('更新的目标')
                menu.get_by_role('menuitem', name='移除参考').click()
                expect(page.locator('.project-sync-status')).to_have_text('版本存在冲突')
                assert any(r['id'] == ref['id'] for r in client.snapshot(pid)['references'])
                target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == a)
                command(client, pid, 'node.set_lock', {'nodeId': a, 'locked': True}, [version(target)])
                expect(page.get_by_test_id('canvas-node-' + a).locator('.node-lock')).to_be_visible()
                page.mouse.click(*point, button='right')
                expect(menu.get_by_role('menuitem', name='移除参考')).to_be_disabled()
                page.keyboard.press('Escape')
                target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == a)
                command(client, pid, 'node.set_lock', {'nodeId': a, 'locked': False}, [version(target)])
                expect(page.get_by_test_id('canvas-node-' + a).locator('.node-lock')).to_have_count(0)
                page.mouse.click(*point)
                source = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)
                command(client, pid, 'node.set_visibility', {'nodeId': b, 'visible': False}, [version(source)])
                expect(edge(page, ref['id'])).to_have_count(0)
                hidden = client.snapshot(pid)
                page.keyboard.press('Delete')
                assert client.snapshot(pid) == hidden  # An invisible selected edge must not remain deletable.
                source = next(n for n in hidden['nodes'] if n['id'] == b)
                command(client, pid, 'node.set_visibility', {'nodeId': b, 'visible': True}, [version(source)])
                expect(edge(page, ref['id'])).to_have_count(1)
                point = path_point(edge(page, ref['id']).locator('.react-flow__edge-interaction'))
                page.mouse.click(*point)
                page.keyboard.press('Delete')
                expect(page.locator('[data-reference-id]')).to_have_count(0)
                assert len(client.snapshot(pid)['nodes']) == 2 and client.snapshot(pid)['references'] == []
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def seed_text_evidence():
    """Two text nodes with retained A1/A2 and attributed B1/B2 facts, no model calls."""
    from opendirector_contracts.catalog import data_directory, loads
    from opendirector_local.bootstrap import create_runtime
    runtime = create_runtime()
    state = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    state['project']['name'] = '参考历史验证'
    state['nodes'] = [n for n in state['nodes'] if n['kind'] in {'image', 'video'}]
    ids = {n['id'] for n in state['nodes']}
    state['resultVersions'] = [r for r in state['resultVersions'] if r['nodeId'] in ids]
    asset_ids = {r['asset']['assetId'] for r in state['resultVersions']}
    state['assets'] = [a for a in state['assets'] if a['id'] in asset_ids]
    state['adoptionRecords'] = [r for r in state['adoptionRecords'] if r['nodeId'] in ids]
    for key in ['groups', 'editorDocuments', 'documentVersions']:
        state[key] = []
    for n in state['nodes']:
        n['kind'] = 'text'
        n['binding']['role'] = 'text'
        n['presentation'].update(x=240 if n['title'] == 'A' else 900, y=240, width=300, height=300,
                                  initialSize={'width': 300, 'height': 300})
    assets = {a['id']: a for a in state['assets']}
    contents = {}
    for result in state['resultVersions']:
        owner = next(n for n in state['nodes'] if n['id'] == result['nodeId'])
        asset = assets[result['asset']['assetId']]
        data = f'{owner["title"]}{result["sequence"]}'.encode()
        contents[asset['id']] = data
        asset.update(kind='text', name=data.decode() + '.txt', fingerprint='sha256:' + sha256(data).hexdigest(),
                     metadata={'mimeType': 'text/plain', 'sizeBytes': len(data), 'encoding': 'utf-8', 'format': 'plain'})
        asset['provenance']['originNode']['kind'] = 'text'

    def patch(value):
        if isinstance(value, list):
            for child in value:
                patch(child)
        elif isinstance(value, dict):
            if 'assetId' in value:
                value.update(kind='text', fingerprint=assets[value['assetId']]['fingerprint'])
            if 'ownerNodeId' in value and 'promptParts' in value:
                value['kind'] = 'text'
            if 'sourceTrace' in value:
                value['sourceTrace']['kind'] = 'text'
                value['metadata'] = deepcopy(assets[value['asset']['assetId']]['metadata'])
            if 'targetNode' in value:
                value['targetNode']['kind'] = 'text'
            for child in value.values():
                patch(child)
    patch(state)
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    for snapshot in state['inputSnapshots']:
        snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    try:
        runtime.projects.store.create(state['project'])
        pid = state['project']['id']
        with runtime.projects.open(pid).transaction() as tx:
            for definition in runtime.projects.store.registry.definitions():
                for record in state[definition['collection']]:
                    tx.insert(definition['collection'], record)
        directory = runtime.projects.store.directory(pid) / 'assets'
        directory.mkdir(exist_ok=True)
        for identity, data in contents.items():
            (directory / identity).write_bytes(data)
        return state
    finally:
        runtime.projects.close_all()


def test_live_reference_evidence_history_and_manual_text_do_not_reuse_solid_lines():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        original = seed_text_evidence()
        client = LocalClient()
        pid = original['project']['id']
        client.enter_workspace(pid)
        a, b = [next(n for n in original['nodes'] if n['title'] == title) for title in ['A', 'B']]
        ar = sorted((r for r in original['resultVersions'] if r['nodeId'] == a['id']), key=lambda r: r['sequence'])
        br = sorted((r for r in original['resultVersions'] if r['nodeId'] == b['id']), key=lambda r: r['sequence'])
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                current = edge(page, original['references'][0]['id'])
                expect(current).to_have_attribute('data-reference-state', 'matched')
                assert current.locator('.react-flow__edge-path').evaluate('el=>getComputedStyle(el).strokeDasharray') == 'none'
                for av, bv, expected in [(0, 1, 'stale'), (1, 1, 'matched'), (0, 0, 'matched')]:
                    for nid, result in [(a['id'], ar[av]['id']), (b['id'], br[bv]['id'])]:
                        record = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == nid)
                        out = command(client, pid, 'node.select_result', {'nodeId': nid, 'resultVersionId': result}, [version(record)])
                        assert out['outcome'] == 'applied'
                    expect(current).to_have_attribute('data-reference-state', expected)
                # A visible text edit creates manual evidence, keeping its current reference configuration.
                card = page.get_by_test_id('canvas-node-' + b['id'])
                card.locator('.node-content').dblclick()
                card.get_by_role('textbox', name='正文编辑').fill('手动修改后的正文')
                page.mouse.click(720, 900)
                expect(card.get_by_role('textbox', name='正文编辑')).to_have_count(0)
                expect(current).to_have_attribute('data-reference-state', 'pending')
                assert current.locator('title').text_content().endswith('当前内容未使用生成参考')
                assert client.snapshot(pid)['generationSpecs'] == original['generationSpecs']
                page.reload()
                expect(edge(page, original['references'][0]['id'])).to_have_attribute('data-reference-state', 'pending')
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_recreated_reference_appends_and_stays_solid_with_a_different_insertion_sequence():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        original = seed_text_evidence()
        client = LocalClient()
        pid = original['project']['id']
        client.enter_workspace(pid)
        source = original['references'][0]['sourceNodeId']
        target = original['generationSpecs'][0]['ownerNodeId']
        old_ref = original['references'][0]

        def config():
            return client.query({'contractVersion':1,'projectId':pid,'query':'generation.get','payload':{'nodeId':target}})

        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                expect(edge(page, old_ref['id'])).to_have_attribute('data-reference-state', 'matched')
                other = create(client, pid, 'text', 1200, 650)
                assert command(client, pid, 'reference.add', {'sourceNodeId':other,'targetNodeId':target,'role':'reference'},
                               config()['expectedVersions'])['outcome'] == 'applied'
                assert command(client, pid, 'reference.remove', {'referenceId':old_ref['id']},
                               [*config()['expectedVersions'],version(old_ref,'reference')])['outcome'] == 'applied'
                expect(edge(page, old_ref['id'])).to_have_count(0)
                assert command(client, pid, 'reference.add', {'sourceNodeId':source,'targetNodeId':target,'role':'reference'},
                               config()['expectedVersions'])['outcome'] == 'applied'
                value = config()
                assert [item['sourceNodeId'] for item in value['references']] == [other, source]
                current = value['references'][-1]
                assert current['id'] != old_ref['id'] and current['order'] == 2
                expect(edge(page, current['id'])).to_have_attribute('data-reference-state', 'matched')
                assert edge(page, current['id']).locator('.react-flow__edge-path').evaluate('el=>getComputedStyle(el).strokeDasharray') == 'none'
                status = client.query({'contractVersion':1,'projectId':pid,'query':'reference.status','payload':{'referenceId':current['id']}})['items'][0]
                assert status['state'] == 'matched' and status['currentInput']['order'] == 2 and status['usedInput']['order'] == 0
                snapshot = client.snapshot(pid)
                assert snapshot['inputSnapshots'] == original['inputSnapshots'] and snapshot['resultVersions'] == original['resultVersions']
                page.reload()
                expect(edge(page, current['id'])).to_have_attribute('data-reference-state', 'matched')
                assert config()['references'] == value['references']
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_zoomed_reference_lost_receipt_and_host_restart_keep_one_relation():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        a, b = create(client, pid, 'text', 240, 350), create(client, pid, 'video', 900, 350)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            requests = []
            try:
                page.get_by_role('combobox', name='当前缩放比例').select_option('50')
                expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-viewport-zoom', '0.5')
                # A target changed during the gesture must reject the captured revision.
                begin(page, a, 'out')
                page.mouse.move(*center(port(page, b, 'in')), steps=8)
                target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)
                receipt=command(client, pid, 'node.rename', {'nodeId': b, 'title': '外部改名'}, [version(target)])
                # Gesture geometry is frozen until pointer-up; the stream cursor
                # can advance without moving its captured target underneath it.
                page.wait_for_function('(cursor)=>Number(document.querySelector(".canvas-surface").dataset.changeCursor)>=cursor',arg=receipt['changeCursor'])
                with page.expect_response(lambda response:response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')=='reference.add') as attempted:
                    page.mouse.up()
                expect(page.get_by_test_id('canvas-node-' + b).locator('.node-card-heading')).to_have_text('外部改名')
                submitted=attempted.value.request.post_data_json
                assert next(v['revision'] for v in submitted['expectedVersions'] if v['objectType']=='node' and v['id']==b)==target['revision'],submitted
                rejected=attempted.value.json()
                assert rejected['outcome']=='rejected' and rejected['error']['code']=='VERSION_CONFLICT',rejected
                # The stream can remain synced while a retained operation is
                # rejected. Require the actionable conflict notice, then discard
                # this rejected intention before starting the next gesture.
                expect(page.locator('.notification-message[role="alert"]').first).to_be_visible()
                page.get_by_role('button',name='取消未发送操作',exact=True).click()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                assert client.snapshot(pid)['references'] == []

                def lose(route):
                    requests.append(route.request.post_data_json)
                    route.fetch()
                    route.abort('failed')
                page.route('**/api/v1/commands', lose)
                connect(page, a, 'out', b, 'in')
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.unroute('**/api/v1/commands', lose)
                assert len(client.snapshot(pid)['references']) == 1
                assert len(requests) == 1 and requests[0]['command'] == 'reference.add'
                page.reload()
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.get_by_role('button', name='核对结果', exact=True).click()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                before = client.snapshot(pid)
                host.stop(timeout=20)
                host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                assert LocalClient().snapshot(pid) == before
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_upload_conversion_removes_input_port_and_keeps_outgoing_reference():
    from .test_node_content import png
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        a, b, c = create(client, pid, 'text', 180, 180), create(client, pid, 'image', 700, 180), create(client, pid, 'video', 1180, 650)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                connect(page, a, 'out', b, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(1)
                connect(page, b, 'out', c, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(2)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                before = client.snapshot(pid)
                incoming = next(r for r in before['references'] if r['sourceNodeId'] == a)
                outgoing = next(r for r in before['references'] if r['sourceNodeId'] == b)
                card = page.get_by_test_id('canvas-node-' + b)
                expect(port(page,b,'out')).to_have_attribute('aria-disabled','false')
                card.locator('.node-card-heading').click(position={'x':10,'y':10})
                expect(card).to_have_class(re.compile('is-selected'))
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_attribute('data-toolbar-node',b)
                with page.expect_file_chooser() as chooser:
                    page.get_by_role('toolbar',name='节点工具栏').get_by_role('button', name='上传素材', exact=True).click()
                chooser.value.set_files({'name': 'square.png', 'mimeType': 'image/png', 'buffer': png(16, 16)})
                expect(page.locator('.canvas-notification').filter(has_text='上传将移除').get_by_role('button', name='确认', exact=True)).to_be_visible()
                # The old edge is retained until the explicit confirmation commits.
                expect(edge(page, incoming['id'])).to_have_count(1)
                warning=page.locator('.canvas-notification').filter(has_text='上传将移除')
                assert warning.locator('.notification-actions button').all_text_contents()==['取消','确认']
                warning.get_by_role('button',name='取消',exact=True).click();expect(warning).to_have_count(0)
                assert client.snapshot(pid)==before
                with page.expect_file_chooser() as chooser:
                    page.get_by_role('toolbar',name='节点工具栏').get_by_role('button',name='上传素材',exact=True).click()
                chooser.value.set_files({'name':'square.png','mimeType':'image/png','buffer':png(16,16)})
                page.locator('.canvas-notification').filter(has_text='上传将移除').get_by_role('button', name='确认', exact=True).click()
                expect(edge(page, incoming['id'])).to_have_count(0)
                expect(edge(page, outgoing['id'])).to_have_attribute('data-reference-state', 'pending')
                expect(port(page, b, 'in')).to_have_count(0)
                expect(port(page, b, 'out')).to_have_count(1)
                # Output handles remain valid even when role changes without a dimension change.
                connect(page, b, 'out', a, 'in')
                expect(page.locator('[data-reference-id]')).to_have_count(2)
                assert next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)['binding']['role'] == 'material'
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)

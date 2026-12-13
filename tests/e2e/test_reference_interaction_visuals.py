"""Content-border routing, body drop targets, and transient directional feedback."""
import re
import pytest
from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from .test_node_content import settle
from .test_canvas_references import ROOT, begin, center, command, create, edge, opened, path_point, port, version, self_preview_path


@pytest.fixture
def canvas():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        client = LocalClient(timeout=30)
        pid = client.enter_workspace()['workspace']['projectId']
        yield client, pid
    finally:
        host.stop(timeout=20)


def drop_body(page, source, side, target):
    page.wait_for_timeout(200)
    begin(page, source, side)
    page.mouse.move(*center(page.get_by_test_id('canvas-node-' + target).locator('.node-content')), steps=12)


def close_to(actual, expected):
    assert all(abs(a-b) < 1.5 for a, b in zip(actual, expected)), (actual, expected)


def assert_path_geometry(path,planned):
    # Content borders can round by a fraction of a CSS pixel after persistence.
    expect(path).to_have_attribute('d',re.compile('^M '))
    numbers=lambda value:[float(v) for v in re.findall(r'-?\d+(?:\.\d+)?',value)]
    actual=numbers(path.get_attribute('d'));expected=numbers(planned)
    assert len(actual)==len(expected)
    close_to(actual,expected)


def assert_line_paint(path):
    paint = path.evaluate('''el=>{const id=el.style.stroke.match(/#([^)"]+)/)[1],gradient=document.getElementById(id);
        const stops=[...gradient.querySelectorAll('stop')],start=el.getPointAtLength(0),end=el.getPointAtLength(el.getTotalLength());
        return {colors:stops.map(s=>getComputedStyle(s).stopColor),opacity:stops.map(s=>Number(getComputedStyle(s).stopOpacity)),
        units:gradient.getAttribute('gradientUnits'),coords:['x1','y1','x2','y2'].map(k=>Number(gradient.getAttribute(k))),
        endpoints:[start.x,start.y,end.x,end.y]}}''')
    assert paint['colors'] == ['rgb(138, 143, 156)']*2
    assert paint['opacity'] == [.3, 1]
    assert paint['units'] == 'userSpaceOnUse'
    assert paint['coords'] == pytest.approx(paint['endpoints'], abs=.001)


def test_body_targets_border_endpoints_adaptive_routes_and_self_return(canvas):
    client, pid = canvas
    a, b, c = create(client, pid, 'text', 200, 160), create(client, pid, 'image', 900, 160), create(client, pid, 'video', 900, 650)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
        page = opened(browser)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        try:
            drop_body(page, a, 'out', b)
            expect(page.get_by_test_id('canvas-node-' + b)).to_have_class(re.compile('is-reference-target'))
            expect(page.get_by_test_id('reference-connection-preview')).to_have_attribute('data-drop-target', b)
            page.mouse.up()
            expect(page.locator('[data-reference-id]')).to_have_count(1)
            settle(page)
            ab = client.snapshot(pid)['references'][0]['id']
            path = edge(page, ab).locator('.react-flow__edge-path')
            for fraction, nid, side in [(0, a, 'right'), (1, b, 'left')]:
                box = page.get_by_test_id('canvas-node-' + nid).locator('.node-card-body').bounding_box()
                close_to(path_point(path, fraction), [box['x'] + (box['width'] if side == 'right' else 0), box['y'] + box['height']/2])
            assert_line_paint(path)
            assert page.get_by_test_id('canvas-node-' + a).locator('.node-card-body').evaluate('el=>getComputedStyle(el).backgroundImage').startswith('linear-gradient(145deg, rgb(32, 32, 32)')

            # Start at an input and release anywhere in the source body: B -> C, vertical.
            drop_body(page, c, 'in', b)
            page.mouse.up()
            expect(page.locator('[data-reference-id]')).to_have_count(2)
            settle(page)
            state = client.snapshot(pid)
            bc = next(r['id'] for r in state['references'] if r['sourceNodeId'] == b)
            expect(edge(page, bc)).to_have_attribute('data-route-axis', 'vertical')
            box = page.get_by_test_id('canvas-node-' + b).locator('.node-card-body').bounding_box()
            close_to(path_point(edge(page, bc).locator('.react-flow__edge-path'), 0), [box['x']+box['width']/2, box['y']+box['height']])

            # Locked targets still reject whole-body drops despite open type combinations.
            target = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)
            command(client, pid, 'node.set_lock', {'nodeId': b, 'locked': True}, [version(target)])
            expect(page.get_by_test_id('canvas-node-' + b)).to_have_class(re.compile('is-locked'))
            before = client.snapshot(pid)
            drop_body(page, c, 'out', b)
            expect(page.get_by_test_id('canvas-node-' + b)).to_have_class(re.compile('is-reference-rejected'))
            page.mouse.up()
            expect(page.locator('.notification-message').filter(has_text='目标节点已锁定')).to_be_visible()
            expect(page.get_by_role('menu')).to_have_count(0)
            assert client.snapshot(pid) == before
            target = next(n for n in before['nodes'] if n['id'] == b)
            command(client, pid, 'node.set_lock', {'nodeId': b, 'locked': False}, [version(target)])
            expect(page.get_by_test_id('canvas-node-' + b)).not_to_have_class(re.compile('is-locked'))
            before = client.snapshot(pid)

            # Crossing the drag threshold into its own body is not a deliberate self return.
            page.get_by_test_id('canvas-node-' + a).hover()
            x, y = center(port(page, a, 'out'))
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x-9, y, steps=3)
            page.mouse.move(*center(page.get_by_test_id('canvas-node-' + a).locator('.node-content')), steps=6)
            page.mouse.up()
            expect(page.get_by_test_id('reference-connection-preview')).to_have_count(0)
            assert client.snapshot(pid) == before
            # Returning after a deliberate departure establishes an explicit self relation.
            drop_body(page, a, 'out', a)
            preview_path = self_preview_path(page, a)
            page.mouse.up()
            expect(page.locator('[data-reference-id]')).to_have_count(3)
            settle(page)
            state = client.snapshot(pid)
            self_id = next(r['id'] for r in state['references'] if r['sourceNodeId'] == a and r['id'] != ab)
            loop = edge(page, self_id).locator('.react-flow__edge-path')
            expect(loop).to_have_attribute('d', preview_path)
            box = page.get_by_test_id('canvas-node-' + a).locator('.node-card-body').bounding_box()
            close_to(path_point(loop, 0), [box['x']+box['width'], box['y']+box['height']/2])
            close_to(path_point(loop, 1), [box['x']+box['width']*.5, box['y']])
            # Verify the actual continuous SVG arc, its tangents, and content avoidance.
            assert re.fullmatch(r'M [-\d.]+ [-\d.]+ C [-\d., ]+', preview_path)
            assert_line_paint(loop)
            points = loop.evaluate('''el=>{const length=el.getTotalLength();return Array.from({length:101},(_,i)=>{
                const p=el.getPointAtLength(length*i/100).matrixTransform(el.getScreenCTM());return [p.x,p.y]})}''')
            assert points[1][0] > points[0][0] and abs(points[1][1]-points[0][1]) < 1
            assert points[-1][1] > points[-2][1] and points[-1][0] < points[-2][0]
            assert all(x >= box['x']+box['width']-1 or y <= box['y']+1 for x, y in points)
            assert min(x for x, y in points) >= box['x']+box['width']*.45
            output = ROOT / '.local/reference-canvas'
            output.mkdir(parents=True, exist_ok=True)
            clip = {'x': box['x']-25, 'y': box['y']-85, 'width': box['width']+135, 'height': box['height']+110}
            page.mouse.click(650, 950)
            expect(page.locator('.reference-edge[data-motion-active="true"]')).to_have_count(0)
            page.screenshot(path=str(output / 'continuous-self-loop-static.png'), clip=clip)
            page.get_by_test_id('canvas-node-' + a).hover()
            head = edge(page, self_id).locator('.reference-comet--head')
            expect(head).to_have_count(1)
            assert head.evaluate('el=>getComputedStyle(el).stroke') == 'rgb(226, 247, 168)'
            assert edge(page, self_id).locator('.reference-comet--tail').evaluate('el=>getComputedStyle(el).stroke') == 'rgb(47, 139, 255)'
            page.evaluate('''()=>document.querySelectorAll('.reference-comet').forEach(el=>el.getAnimations().forEach(a=>{a.pause();a.currentTime=900}))''')
            page.screenshot(path=str(output / 'continuous-self-loop.png'), clip=clip)
            # Border routes remain aligned after zoom; they do not inherit external handle offsets.
            page.get_by_role('combobox', name='当前缩放比例').select_option('50')
            expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-viewport-zoom', '0.5')
            box = page.get_by_test_id('canvas-node-' + a).locator('.node-card-body').bounding_box()
            close_to(path_point(path, 0), [box['x']+box['width'], box['y']+box['height']/2])
            close_to(path_point(loop, 1), [box['x']+box['width']*.5, box['y']])
            record = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == b)
            assert command(client, pid, 'node.move', {'nodeId': b, 'x': 200, 'y': 650}, [version(record)])['outcome'] == 'applied'
            expect(edge(page, ab)).to_have_attribute('data-route-axis', 'vertical')
            box = page.get_by_test_id('canvas-node-' + a).locator('.node-card-body').bounding_box()
            close_to(path_point(path, 0), [box['x']+box['width']/2, box['y']+box['height']])
            assert errors == []
        finally:
            browser.close()


def test_hover_selection_motion_priority_menu_previews_and_reduced_motion(canvas):
    client, pid = canvas
    a, b, c = create(client, pid, 'text', 170, 160), create(client, pid, 'text', 740, 160), create(client, pid, 'text', 740, 650)
    for source, target in [(a, b), (b, c), (c, a)]:
        target_record = next(n for n in client.snapshot(pid)['nodes'] if n['id'] == target)
        assert command(client, pid, 'reference.add', {'sourceNodeId': source, 'targetNodeId': target,
                       'role': 'reference'}, [version(target_record)])['outcome'] == 'applied'
    state = client.snapshot(pid)
    assert len(state['references']) == 3
    ids = {r['sourceNodeId']:r['id'] for r in state['references']}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
        page = opened(browser)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        try:
            card = lambda nid: page.get_by_test_id('canvas-node-' + nid)
            page.mouse.move(1350, 900)
            expect(page.locator('.reference-edge[data-motion-active="true"]')).to_have_count(0)
            card(a).locator('.node-content').click()
            page.mouse.move(1350, 900)
            expect(edge(page, ids[a])).to_have_attribute('data-motion-active', 'true')
            expect(edge(page, ids[c])).to_have_attribute('data-motion-active', 'true')
            expect(edge(page, ids[b])).to_have_attribute('data-motion-active', 'false')
            card(b).hover()
            expect(edge(page, ids[b])).to_have_attribute('data-motion-active', 'true')
            expect(edge(page, ids[c])).to_have_attribute('data-motion-active', 'false')
            page.mouse.move(1350, 900)
            expect(edge(page, ids[c])).to_have_attribute('data-motion-active', 'true')
            card(b).locator('.node-content').click(modifiers=['Shift'])
            page.mouse.move(1350, 900)
            expect(page.locator('.reference-edge[data-motion-active="true"]')).to_have_count(3)
            expect(page.locator('.reference-edge .reference-motion')).to_have_count(3)

            # A port click previews the future node route independently of menu placement.
            card(a).hover()
            port(page, a, 'out').click()
            menu = page.get_by_role('menu', name='添加下游节点')
            expect(menu.get_by_role('menuitem')).to_have_count(6)
            preview = page.get_by_test_id('reference-menu-preview')
            expect(preview).to_have_count(1)
            expect(page.locator('.reference-edge[data-motion-active="true"]')).to_have_count(0)
            assert preview.locator('.react-flow__connection-path').evaluate('el=>el.getTotalLength()') > 20
            assert_line_paint(preview.locator('.react-flow__connection-path'))
            page.emulate_media(reduced_motion='reduce')
            assert preview.locator('.reference-motion').evaluate('el=>getComputedStyle(el).display') == 'none'
            page.emulate_media(reduced_motion='no-preference')
            assert preview.locator('.reference-comet--head').evaluate('el=>getComputedStyle(el).animationName') != 'none'
            page.keyboard.press('Escape')
            expect(preview).to_have_count(0)

            begin(page, c, 'out')
            expect(page.locator('.reference-edge[data-motion-active="true"]')).to_have_count(0)
            page.mouse.move(1370, 850, steps=12)
            page.mouse.up()
            expect(menu).to_be_visible()
            expect(preview).to_have_count(1)
            menu_box = menu.bounding_box()
            assert menu_box['x']+menu_box['width'] <= 1600
            page.keyboard.press('Escape')
            expect(preview).to_have_count(0)
            assert len(client.snapshot(pid)['references']) == 3
            page.wait_for_timeout(200)  # The previous drag's synthesized click is suppressed for 180 ms.
            card(a).hover()
            port(page, a, 'in').click()
            expect(preview).to_have_attribute('data-direction', 'upstream')
            assert preview.locator('.react-flow__connection-path').evaluate('el=>el.getTotalLength()') > 20
            page.evaluate('window.dispatchEvent(new Event("blur"))')
            expect(preview).to_have_count(0)

            # Removing a reference removes both its static path and motion, leaving the other incident edge active.
            point = path_point(edge(page, ids[a]).locator('.react-flow__edge-interaction'))
            page.mouse.click(*point, button='right')
            menu = page.get_by_role('menu', name='参考操作菜单')
            expect(menu.get_by_role('menuitem')).to_have_count(1)
            menu.get_by_role('menuitem', name='移除参考').click()
            expect(edge(page, ids[a])).to_have_count(0)
            card(a).hover()
            expect(edge(page, ids[c])).to_have_attribute('data-motion-active', 'true')
            output = ROOT / '.local/reference-canvas'
            output.mkdir(parents=True, exist_ok=True)
            card(b).hover()
            page.screenshot(path=str(output / 'gray-border-motion.png'))
            assert errors == []
        finally:
            browser.close()


def test_creation_menus_scale_fit_without_moving_the_planned_route(canvas):
    client, pid = canvas
    a = create(client, pid, 'text', 500, 300)
    initial = client.snapshot(pid)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
        page = opened(browser)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        try:
            zoom = page.get_by_role('combobox', name='当前缩放比例')
            zoom.select_option('50')
            begin(page, a, 'out')
            page.mouse.move(1540, 980, steps=12)
            page.mouse.up()
            menu = page.get_by_role('menu', name='添加下游节点')
            preview = page.get_by_test_id('reference-menu-preview')

            fixed_path = None

            def fitted_preview(percent):
                nonlocal fixed_path
                expect(menu.get_by_role('menuitem')).to_have_count(6)
                expect(menu).to_have_attribute('data-canvas-zoom', str(percent/100).removesuffix('.0'))
                page.wait_for_function('''percent=>{
                    const menu=document.querySelector('.canvas-context-menu');
                    const path=document.querySelector('[data-testid="reference-menu-preview"] .react-flow__connection-path');
                    if(!menu||!path)return false;
                    const box=menu.getBoundingClientRect();
                    return Math.abs(box.width-Math.min(224*percent/100,innerWidth-32))<1&&
                        box.left>=15&&box.top>=15&&box.right<=innerWidth-15&&box.bottom<=innerHeight-15;
                }''', arg=percent)
                box = menu.bounding_box()
                viewport = page.viewport_size
                assert abs(box['width']-min(224*percent/100, viewport['width']-32)) < 1
                assert box['x'] >= 15 and box['y'] >= 15
                assert box['x']+box['width'] <= viewport['width']-15
                assert box['y']+box['height'] <= viewport['height']-15
                expect(preview).to_have_count(1)
                path = preview.locator('.react-flow__connection-path')
                if fixed_path is None:
                    fixed_path = path.get_attribute('d')
                expect(path).to_have_attribute('d', fixed_path)

            fitted_preview(50)
            close_to(path_point(preview.locator('.react-flow__connection-path'), 1), [1540, 980])
            page.keyboard.press('Escape')
            page.wait_for_timeout(200)  # Suppress only the previous drag's synthesized click.
            page.get_by_test_id('canvas-node-'+a).hover()
            port(page, a, 'out').click()
            fixed_path = None
            for percent in [50, 100, 200, 400, 25]:
                zoom.select_option(str(percent))
                fitted_preview(percent)
            zoom.select_option('400')
            page.set_viewport_size({'width':640,'height':480})
            fitted_preview(400)
            assert menu.evaluate('el=>el.scrollHeight>el.clientHeight')
            menu.press('End')
            expect(menu.get_by_role('menuitem', name='时间线', exact=True)).to_be_disabled()
            expect(menu.get_by_role('menuitem', name='动效', exact=True)).to_be_focused()
            page.keyboard.press('Escape')
            expect(preview).to_have_count(0)

            page.set_viewport_size({'width':1600,'height':1050})
            zoom.select_option('50')
            for button in ['left', 'right']:
                if button == 'left':
                    page.mouse.dblclick(1420, 900)
                else:
                    page.mouse.click(1420, 900, button='right')
                plain = page.get_by_role('menu', name='添加节点', exact=True)
                expect(plain).to_have_attribute('data-canvas-zoom', '0.5')
                assert abs(plain.bounding_box()['width']-112) < 1
                page.keyboard.press('Escape')
            assert client.snapshot(pid) == initial
            assert errors == []
        finally:
            browser.close()


def test_connected_creation_keeps_transient_line_until_receipt_recovery(canvas):
    client, pid = canvas
    a = create(client, pid, 'text', 300, 300)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
        page = opened(browser)
        requests = []
        try:
            def lose(route):
                requests.append(route.request.post_data_json)
                route.fetch()
                route.abort('failed')
            page.route('**/api/v1/commands', lose)
            page.get_by_test_id('canvas-node-' + a).hover()
            port(page, a, 'out').click()
            page.get_by_role('menu', name='添加下游节点').get_by_role('menuitem', name='图片', exact=True).click()
            expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
            preview = page.locator('[data-reference-id]')
            expect(preview).to_have_count(1)
            expect(preview.locator('.react-flow__edge-path')).to_have_attribute('d',re.compile('^M '))
            expect(page.get_by_role('menu')).to_have_count(0)
            assert len(requests) == 1 and requests[0]['command'] == 'node.create_connected'
            page.unroute('**/api/v1/commands', lose)
            page.get_by_role('button', name='核对结果', exact=True).click()
            expect(page.locator('.project-sync-status')).to_have_text('已同步')
            expect(page.get_by_test_id('reference-menu-preview')).to_have_count(0)
            expect(page.locator('[data-reference-id]')).to_have_count(1)
            assert len(client.snapshot(pid)['nodes']) == 2
            assert len(client.snapshot(pid)['references']) == 1
        finally:
            browser.close()


@pytest.mark.parametrize('scale,side,point', [
    (100, 'out', (1250, 550)),
    (50, 'in', (120, 400)),
    (100, 'out', (650, 950)),
    (100, 'in', (650, 140)),
    (50, 'out', (1540, 980)),
    (100, 'out', None),
])
def test_creation_preview_matches_drop_pending_receipt_and_final_path(canvas, scale, side, point):
    client, pid = canvas
    anchor = create(client, pid, 'text', 500, 350)
    if point is None:
        # Force port-click placement to avoid another card before rendering its preview.
        create(client, pid, 'image', 900, 350)
    original_ids = {n['id'] for n in client.snapshot(pid)['nodes']}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
        page = opened(browser)
        held = []
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        try:
            page.get_by_role('combobox', name='当前缩放比例').select_option(str(scale))
            if point is None:
                page.get_by_test_id('canvas-node-'+anchor).hover()
                port(page, anchor, side).click()
                drag_path = None
            else:
                begin(page, anchor, side)
                page.mouse.move(*point, steps=12)
                line = page.get_by_test_id('reference-connection-preview').locator('.react-flow__connection-path')
                close_to(path_point(line, 1 if side == 'out' else 0), point)
                drag_path = line.get_attribute('d')
                page.mouse.up()
            menu = page.get_by_role('menu', name='添加下游节点' if side == 'out' else '添加上游节点')
            item = menu.get_by_role('menuitem', name='图片', exact=True)
            expect(item).to_be_enabled()
            item.hover()
            preview = page.get_by_test_id('reference-menu-preview').locator('.react-flow__connection-path')
            if drag_path is not None:
                expect(preview).to_have_attribute('d', drag_path)
            planned_path = preview.get_attribute('d')

            def hold(route):
                if route.request.post_data_json['command'] == 'node.create_connected':
                    held.append((route, route.fetch()))
                else:
                    route.continue_()
            page.route('**/api/v1/commands', hold)
            item.click()
            page.wait_for_function("document.querySelector('.canvas-context-menu')===null")
            expect(page.get_by_test_id('reference-menu-preview')).to_have_count(0)
            for _ in range(250):
                if held:break
                page.wait_for_timeout(20)
            assert len(held)==1
            # The command has committed while its HTTP receipt is deliberately withheld.
            expect(page.locator('[data-reference-id]')).to_have_count(1)
            state = client.snapshot(pid)
            created = next(n for n in state['nodes'] if n['id'] not in original_ids)
            final = edge(page, state['references'][0]['id']).locator('.react-flow__edge-path')
            assert_path_geometry(final,planned_path)
            if point is not None:
                close_to(path_point(final, 1 if side == 'out' else 0), point)
            else:
                assert created['presentation']['y'] > 650
            assert len(held) == 1
            route, response = held.pop()
            # Prompt initialization belongs to the same original creation receipt.
            route.fulfill(response=response)
            expect(page.get_by_test_id('reference-menu-preview')).to_have_count(0)
            assert_path_geometry(final,planned_path)
            expect(page.locator('.project-sync-status')).to_have_text('已同步')
            page.reload()
            expect(page.locator('.project-sync-status')).to_have_text('已同步')
            assert_path_geometry(edge(page, state['references'][0]['id']).locator('.react-flow__edge-path'),planned_path)
            assert errors == []
        finally:
            for route, response in held:
                route.fulfill(response=response)
            browser.close()

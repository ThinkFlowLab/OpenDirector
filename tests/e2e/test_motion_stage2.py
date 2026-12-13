"""Formal browser configuration and shared drawing, without production probe pages."""
from copy import deepcopy
from io import BytesIO
import json
import subprocess
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_contracts.catalog import data_directory
from .test_canvas_references import ROOT, create
from .test_generation_panel import open_panel, configuration
from .test_node_content import opened, settle, command, node, version, png
from ..integration.test_text_generation_transport import configure


def save_bundle(client, pid, nid, bundle):
    base = client.query({'contractVersion': 1, 'projectId': pid, 'query': 'motion.get', 'payload': {'nodeId': nid}})
    out = command(client, pid, 'motion.edit', {'nodeId': nid, 'baseResultVersionId': base['resultVersionId'],
                  'baseSelectionRevision': node(client, pid, nid)['selectionRevision'],
                  'operation': {'key': 'save', 'bundle': bundle}}, base['expectedVersions'])
    assert out['outcome'] == 'applied', out
    base = client.query({'contractVersion': 1, 'projectId': pid, 'query': 'motion.get', 'payload': {'nodeId': nid}})
    return command(client, pid, 'motion.edit', {'nodeId': nid, 'baseResultVersionId': base['resultVersionId'],
                   'baseSelectionRevision': node(client, pid, nid)['selectionRevision'], 'operation': {'key': 'publish'}}, base['expectedVersions'])


def test_motion_panel_parameters_references_persistence_and_unavailable_tools(tmp_path):
    host = HostControl(); host.start(web_directory=ROOT / 'apps/web/dist', timeout=60)
    try:
        client = LocalClient(); pid = client.enter_workspace()['workspace']['projectId']; model = configure(client)
        nid = create(client, pid, 'motion', 500, 140); source = create(client, pid, 'text', 1100, 700)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                page = opened(browser); errors = []; page.on('pageerror', lambda error: errors.append(str(error)))
                page.get_by_role('combobox', name='当前缩放比例', exact=True).select_option('100')
                panel, prompt = open_panel(page, nid)
                tools = page.locator(f'[data-toolbar-node="{nid}"]')
                expect(tools.get_by_role('button', name='取帧', exact=True)).to_be_disabled()
                expect(tools.get_by_role('button', name='导出为视频节点', exact=True)).to_be_disabled()
                expect(tools.get_by_role('button', name='下载 MP4', exact=True)).to_be_disabled()
                expect(tools.get_by_role('button', name='裁剪', exact=True)).to_have_count(0)
                panel.get_by_role('button', name='生成模型', exact=True).click()
                page.get_by_label('生成模型选择', exact=True).get_by_role('menuitemradio', name=model['modelName']).click()
                prompt.fill('透明卡片，保留原有内容。')
                panel.get_by_role('button', name='动效参数', exact=True).click()
                parameters = page.get_by_label('动效参数选择', exact=True)
                parameters.get_by_role('button', name='9:16', exact=True).click()
                durations = parameters.get_by_role('group', name='时长（秒）', exact=True)
                expect(durations.get_by_role('button')).to_have_count(11)
                expect(durations.get_by_role('button', name='8', exact=True)).to_have_attribute('aria-pressed', 'true')
                durations.get_by_role('button', name='5', exact=True).click()
                expect(durations.get_by_role('button', name='5', exact=True)).to_have_attribute('aria-pressed', 'true')
                durations.get_by_role('button', name='15', exact=True).click()
                expect(durations.get_by_role('button', name='15', exact=True)).to_have_attribute('aria-pressed', 'true')
                durations.get_by_role('button', name='12', exact=True).click()
                expect(parameters.get_by_text('30 fps', exact=False)).to_have_count(0)
                expect(parameters.get_by_text('配置保存后用于下一次生成', exact=False)).to_have_count(0)
                expect(panel).to_have_attribute('data-status', 'dirty')
                body = page.get_by_test_id('canvas-node-' + nid).locator('.node-card-body')
                page.wait_for_function('(el)=>Math.abs(el.getBoundingClientRect().height-512)<1', arg=body.element_handle())
                assert abs(body.bounding_box()['width'] - 288) < 1
                prompt.press('Escape') # Close only the parameters popover.
                panel.get_by_role('button', name='添加生成参考', exact=True).click()
                page.get_by_role('listbox', name='可用参考节点').get_by_role('option').filter(has_text='text').click()
                expect(panel.locator('.generation-reference')).to_have_count(1)
                # Production generation is now connected; only empty-content output tools remain unavailable.
                expect(panel.get_by_role('button', name='生成', exact=True)).to_be_enabled()
                prompt.press('Escape'); expect(panel).to_have_count(0); settle(page)
                saved = configuration(client, pid, nid)['spec']
                assert saved['parameters'] == {'ratio': '9:16', 'duration': 12, 'resolution':'720p', 'visualStyle':'none'}
                assert saved['modelBinding']['modelConfigId'] == model['id']
                assert node(client, pid, nid)['presentation']['width'] == 288
                assert node(client, pid, nid)['presentation']['height'] == 512
                assert len(client.snapshot(pid)['references']) == 1
                assert client.snapshot(pid)['jobs'] == []
                page.reload(); settle(page); panel, prompt = open_panel(page, nid)
                expect(prompt).to_contain_text('透明卡片')
                expect(panel.get_by_role('button', name='动效参数', exact=True)).to_contain_text('9:16 · 720p · 12 秒')
                prompt.press('Escape'); settle(page)
                bundle = json.loads((data_directory('examples') / 'motion.example.json').read_text())['valid'][0]['value']
                save_bundle(client, pid, nid, bundle); settle(page)
                panel, prompt = open_panel(page, nid)
                panel.get_by_role('button', name='动效参数', exact=True).click()
                page.get_by_label('动效参数选择').get_by_role('button', name='1:1', exact=True).click()
                assert abs(body.bounding_box()['width'] - 512) < 1
                prompt.press('Escape'); prompt.press('Escape'); settle(page)
                assert node(client, pid, nid)['presentation']['width'] == 512
                assert node(client, pid, nid)['presentation']['height'] == 288
                assert client.snapshot(pid)['jobs'] == []
                page.screenshot(path=str(tmp_path / 'motion-stage2-panel.png'))
                assert errors == []
            finally: browser.close()
    finally: host.stop()


def test_shared_motion_surface_pixels_resources_and_stale_loading(tmp_path):
    # Build the exact shared modules into a temporary test script, never a product page.
    entry = tmp_path / 'drawing.ts'
    files = {'renderer': ROOT / 'apps/web/src/motion/renderer.ts', 'resources': ROOT / 'apps/web/src/motion/resources.ts',
             'surface': ROOT / 'apps/web/src/motion/MotionSurface.tsx'}
    entry.write_text('\n'.join('export * from ' + json.dumps(str(path)) + ';' for path in files.values()) +
                     '\nexport {createRoot} from ' + json.dumps(str(ROOT / 'node_modules/react-dom/client.js')) + ';' +
                     '\nexport {createElement} from ' + json.dumps(str(ROOT / 'node_modules/react/index.js')) + ';')
    script = """import {build} from 'vite';await build({configFile:false,logLevel:'silent',define:{'process.env.NODE_ENV':'"production"'},build:{outDir:process.argv[2],emptyOutDir:false,minify:false,lib:{entry:process.argv[1],formats:['iife'],name:'MotionDrawing',fileName:()=> 'drawing.js'}}});"""
    subprocess.run(['node', '--input-type=module', '-e', script, str(entry), str(tmp_path)], cwd=ROOT, check=True, timeout=45)
    host = HostControl(); host.start(web_directory=ROOT / 'apps/web/dist', timeout=60)
    try:
        client = LocalClient(); pid = client.enter_workspace()['workspace']['projectId']
        nid = create(client, pid, 'motion', 500, 140); image = create(client, pid, 'image', 1100, 700)
        upload = client.upload(pid, 'image', BytesIO(png()))
        assert command(client, pid, 'node.import_file', {'nodeId': image, 'importToken': upload['importToken'], 'name': 'card.png',
                       'incomingPolicy': 'reject', 'impactFingerprint': None}, [version(node(client, pid, image))])['outcome'] == 'applied'
        asset = next(a for a in client.snapshot(pid)['assets'] if a['kind'] == 'image')
        fixture = json.loads((data_directory('examples') / 'motion.example.json').read_text())
        base = next(v['value'] for v in fixture['valid'] if v['schema'] == 'CompiledProgram')
        bundle = deepcopy(fixture['valid'][0]['value'])
        bundle['resources']['picture'] = {'assetId': asset['id'], 'kind': 'image', 'fingerprint': asset['fingerprint']}
        bundle['source'] = bundle['source'].replace(' }', ' api.text("card",5,45,20,"动效","#ffffff"); api.image("card","picture",60,10,32,20); }')
        save_bundle(client, pid, nid, bundle)
        compiled = client.query({'contractVersion': 1, 'projectId': pid, 'query': 'motion.get',
                                'payload': {'nodeId': nid, 'includeProgram': True, 'includeBundle': False}})['program']
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                page = opened(browser); page.route('**/assets/motion-drawing-test.js', lambda route: route.fulfill(
                    content_type='text/javascript', body=(tmp_path / 'drawing.js').read_bytes()))
                page.add_script_tag(url='/assets/motion-drawing-test.js')
                report = page.evaluate('''async ({pid,program,base})=>{
                  const {loadMotionResources,createMotionPainter,createRoot,createElement,MotionSurface}=MotionDrawing;
                  const resources=await loadMotionResources(pid,program),canvas=document.createElement('canvas');
                  canvas.width=1280;canvas.height=720;const painter=createMotionPainter(canvas,program,resources.images),ctx=canvas.getContext('2d');
                  const pixel=(x,y)=>Array.from(ctx.getImageData(x,y,1,1).data);
                  painter.draw(75);const half=pixel(110,70),first=canvas.toDataURL();
                  painter.draw(120);const image=pixel(95,40),background=pixel(500,400);
                  painter.draw(239);painter.draw(75);const repeated=canvas.toDataURL()===first;
                  painter.draw(180);const ended=pixel(110,70);painter.dispose();resources.dispose();
                  let fingerprintError='';const bad=structuredClone(program);bad.resources.picture.fingerprint='sha256:'+'0'.repeat(64);
                  try{await loadMotionResources(pid,bad)}catch(e){fingerprintError=e.code}
                  const container=document.createElement('div');document.body.append(container);const root=createRoot(container);
                  const wait=async condition=>{for(let i=0;i<1500;i++){if(condition())return;await new Promise(r=>setTimeout(r,10))}throw Error('surface did not settle')};
                  let decoderReady=false,finishBitmap,lateClosed=0;const originalDecoder=window.createImageBitmap;
                  window.createImageBitmap=(...args)=>originalDecoder(...args).then(bitmap=>new Promise(resolve=>{
                    decoderReady=true;finishBitmap=()=>{const close=bitmap.close.bind(bitmap);bitmap.close=()=>{lateClosed++;close()};resolve(bitmap)};
                  }));
                  const canceled=new AbortController(),loading=loadMotionResources(pid,program,canceled.signal).then(()=> 'unexpected',error=>error.name);
                  await wait(()=>decoderReady);canceled.abort();const cancelResult=await loading;
                  finishBitmap();await wait(()=>lateClosed===1);window.createImageBitmap=originalDecoder;
                  let held=false,release,ready=false,failed=[],original=window.fetch;
                  window.fetch=async (...args)=>{
                    const response=await original(...args);
                    if(String(args[0]).includes(program.resources.picture.assetId)&&!held){held=true;await new Promise(resolve=>release=resolve)}return response;
                  };
                  root.render(createElement(MotionSurface,{projectId:pid,program,frame:75,onFailure:e=>failed.push(e.code)}));
                  await wait(()=>held);
                  root.render(createElement(MotionSurface,{projectId:pid,program:base,frame:75,onReady:()=>ready=true,onFailure:e=>failed.push(e.code)}));
                  await wait(()=>ready);release();await new Promise(r=>setTimeout(r,50));
                  root.render(createElement(MotionSurface,{projectId:pid,program:base,frame:90,onFailure:e=>failed.push(e.code)}));
                  await wait(()=>container.querySelector('canvas')?.getContext('2d').getImageData(110,70,1,1).data[3]===255);
                  root.unmount();window.fetch=original;container.remove();
                  return {half,image,background,repeated,ended,fingerprintError,remaining:resources.images.size,failed,cancelResult,lateClosed};
                }''', {'pid': pid, 'program': compiled, 'base': base})
                assert report['half'][0:3] == [199, 0, 12] or report['half'][0:3] == [199, 0, 11]
                assert report['half'][3] in (127, 128)
                assert report['image'] == [112, 80, 160, 255]
                assert report['background'][3] == 0 and report['ended'][3] == 0
                assert report['repeated'] and report['remaining'] == 0
                assert report['fingerprintError'] == 'MOTION_RESOURCE_FAILED'
                assert report['failed'] == []
                assert report['cancelResult'] == 'AbortError' and report['lateClosed'] == 1
            finally: browser.close()
    finally: host.stop()

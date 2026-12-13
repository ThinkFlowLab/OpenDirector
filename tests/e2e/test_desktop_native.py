"""Native host + native browser + real media tools, with no external model call."""
from copy import deepcopy
from io import BytesIO
import json
import math
import os
from pathlib import Path
import struct
import sys
import time
from uuid import uuid4
import wave

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.paths import project_directory
from opendirector_contracts.catalog import data_directory
from opendirector_backend.infrastructure.desktop_resources import chromium_candidates

ROOT = Path(__file__).resolve().parents[2]
TICKS = 35280000


def submit(client, pid, name, payload, versions=(), outcome='applied'):
    receipt = client.submit(dict(contractVersion=1, projectId=pid, operationId=str(uuid4()),
                                 command=name, payload=payload, expectedVersions=list(versions)))
    if receipt['outcome'] != outcome:
        raise AssertionError(json.dumps(receipt, ensure_ascii=False))
    return receipt


def query(client, pid, name, **payload):
    return client.query(dict(contractVersion=1, projectId=pid, query=name, payload=payload))


def node(client, pid, nid):
    return query(client, pid, 'node.get', nodeId=nid)['node']


def version(value):
    return dict(objectType='node', id=value['id'], revision=value['revision'])


def finished(client, pid, total, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.snapshot(pid)
        assert not [job for job in state['jobs'] if job['status'] in {'failed', 'interrupted', 'cancelled'}], state['jobs']
        if len([job for job in state['jobs'] if job['status'] == 'succeeded']) >= total:return state
        time.sleep(.1)
    raise AssertionError(state['jobs'])


def bundle():
    value = deepcopy(json.loads((data_directory('examples') / 'motion.example.json').read_text())['valid'][0]['value'])
    value['scene'].update(width=320, height=180, duration=2*TICKS)
    layer = value['scene']['layers'][0]
    layer.update(start=0, sourceIn=0, sourceOut=2*TICKS, sourceDuration=2*TICKS, width=220, height=110)
    value['source'] = ('export default function motion(api) { api.background("transparent"); '
                       'api.rect("card",0,0,200,100,12,"#c7000b"); '
                       'api.text("card",12,52,24,"OpenDirector","#ffffff"); '
                       'api.tween("card","offsetX",0,60,0,60,"linear"); '
                       'api.tween("card","opacity",0,1,0,12,"linear"); }')
    return value


def test_native_workbench_motion_outputs_timeline_and_restart(tmp_path):
    configured = os.environ.get('OPENDIRECTOR_VALIDATION_ARTIFACTS')
    artifacts = Path(configured) / (sys.platform + '-' + uuid4().hex[:8]) if configured else tmp_path
    artifacts.mkdir(parents=True, exist_ok=True)
    host = HostControl()
    state = host.start(web_directory=ROOT / 'apps/web/dist', timeout=120)
    assert host.start(web_directory=ROOT / 'apps/web/dist')['instanceId'] == state['instanceId']
    try:
        client = LocalClient(timeout=30)
        pid = client.enter_workspace()['workspace']['projectId']
        nid = submit(client, pid, 'node.create', dict(kind='motion', title='原生平台动效验收', position=dict(x=420, y=120)))['location']['nodeId']
        for operation in (dict(key='save', bundle=bundle()), dict(key='publish')):
            value = query(client, pid, 'motion.get', nodeId=nid)
            submit(client, pid, 'motion.edit', dict(nodeId=nid, baseResultVersionId=value['resultVersionId'],
                   baseSelectionRevision=node(client, pid, nid)['selectionRevision'], operation=operation), value['expectedVersions'])
        plan = query(client, pid, 'motion.plan', nodeId=nid)
        assert plan['canRender'], plan

        with sync_playwright() as p:
            executable = os.environ.get('CHROMIUM_PATH') or next((str(path) for path in chromium_candidates() if path.is_file()), None)
            browser = p.chromium.launch(**({'executable_path': executable} if executable else {}), headless=True)
            try:
                page = browser.new_page(viewport=dict(width=1600, height=1000), accept_downloads=True)
                errors = [];page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(host.launch(print_url=True)['openUrl'])
                expect(page.locator('.project-sync-status')).to_have_text('已同步', timeout=30000)
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                expect(page.locator('.brand-mark img')).to_have_attribute('alt','OpenDirector')
                page.get_by_role('combobox', name='当前缩放比例', exact=True).select_option('100')
                card = page.get_by_test_id('canvas-node-' + nid)
                card.get_by_role('button', name='进入动效编辑器', exact=True).click()
                editor = page.get_by_role('dialog', name='动效编辑器', exact=True)
                expect(editor.get_by_label('动效画面', exact=True)).to_have_attribute('data-motion-frame', '0')
                editor.get_by_role('button', name='播放动效', exact=True).click()
                page.wait_for_function('el=>Number(el.dataset.motionFrame)>0', arg=editor.get_by_label('动效画面', exact=True).element_handle())
                editor.get_by_role('button', name='暂停动效', exact=True).click()
                editor.get_by_role('button', name='取帧', exact=True).click()
                capture = page.get_by_role('dialog', name='动效取帧', exact=True)
                expect(capture.get_by_role('button', name='首帧', exact=True)).to_be_enabled(timeout=30000)
                capture.get_by_role('button', name='首帧', exact=True).click()
                capture.get_by_role('button', name='尾帧', exact=True).click()
                capture.get_by_role('button', name='确定', exact=True).click()
                finished(client, pid, 1)
                editor.get_by_role('button', name='关闭动效编辑器', exact=True).click()
                expect(editor).to_have_count(0, timeout=20000)
                card.locator('.node-card-heading').click()
                toolbar = page.get_by_role('toolbar', name='节点工具栏', exact=True)
                toolbar.get_by_role('button', name='导出为视频节点', exact=True).click()
                rendered = finished(client, pid, 2)
                video = next(n for n in rendered['nodes'] if n['kind'] == 'video')
                result = next(r for r in rendered['resultVersions'] if r['id'] == video['currentResultVersionId'])
                client.download(pid, result['asset']['assetId'], artifacts / 'native-motion.mp4')
                before = (len(rendered['nodes']), len(rendered['assets']), len(rendered['resultVersions']))
                card.locator('.node-card-heading').click()
                with page.expect_download(timeout=120000) as download:
                    toolbar.get_by_role('button', name='下载 MP4', exact=True).click()
                download.value.save_as(artifacts / 'native-motion-download.mp4')
                rendered = finished(client, pid, 3)
                assert before == (len(rendered['nodes']), len(rendered['assets']), len(rendered['resultVersions']))
                page.screenshot(path=str(artifacts / 'native-workbench.png'))
                assert not errors, errors
                browser_version = browser.version
            finally:browser.close()

        # Compose picture, transparent motion, audio and subtitles through the
        # production timeline service. This exercises Windows filter path escaping.
        sources = []
        picture = BytesIO();Image.new('RGB', (320, 180), '#102060').save(picture, format='PNG')
        audio = BytesIO()
        with wave.open(audio, 'wb') as target:
            target.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            target.writeframes(b''.join(struct.pack('<h', round(3000*math.sin(i*2*math.pi*440/48000))) for i in range(144000)))
        for kind, content in [('image', picture.getvalue()), ('audio', audio.getvalue()), ('text', '原生验证'.encode())]:
            source = submit(client, pid, 'node.create', dict(kind=kind, title=kind, position=dict(x=1000, y=120)))['location']['nodeId']
            current = node(client, pid, source)
            if kind == 'text':
                submit(client, pid, 'node.save_text', dict(nodeId=source, text=content.decode(), format='plain',
                       baseResultVersionId=None, baseSelectionRevision=current['selectionRevision'], importToken=None), [version(current)])
            else:
                upload = client.upload(pid, kind, BytesIO(content))
                submit(client, pid, 'node.import_file', dict(nodeId=source, importToken=upload['importToken'],
                       name=kind, incomingPolicy='reject', impactFingerprint=None), [version(current)])
            sources.append(source)
        timeline = submit(client, pid, 'timeline.create', dict(position=dict(x=900, y=600)))['location']['nodeId']
        for source in [sources[0], nid, *sources[1:]]:
            value = query(client, pid, 'timeline.get', nodeId=timeline)
            submit(client, pid, 'timeline.edit', dict(nodeId=timeline, operation=dict(key='add', sourceNodeId=source)),
                   [*value['expectedVersions'], version(node(client, pid, source))])
        value = query(client, pid, 'timeline.get', nodeId=timeline)
        receipt = submit(client, pid, 'timeline.render', dict(nodeId=timeline, delivery='video_node'), value['expectedVersions'], outcome='accepted')
        rendered = finished(client, pid, 4)
        job = next(j for j in rendered['jobs'] if j['id'] == receipt['jobIds'][0])
        asset = next(a for a in rendered['assets'] if a['id'] == job['outputs'][0]['asset']['assetId'])
        assert asset['metadata']['hasAudio'] and (asset['metadata']['width'], asset['metadata']['height']) == (320, 180)
        client.download(pid, asset['id'], artifacts / 'native-timeline.mp4')
        # A download-only timeline must not add a node or formal history either.
        value = query(client, pid, 'timeline.get', nodeId=timeline)
        before = (len(rendered['nodes']), len(rendered['assets']), len(rendered['resultVersions']))
        submit(client, pid, 'timeline.render', dict(nodeId=timeline, delivery='download'), value['expectedVersions'], outcome='accepted')
        rendered = finished(client, pid, 5)
        assert before == (len(rendered['nodes']), len(rendered['assets']), len(rendered['resultVersions']))
        expected_assets = {a['id']: a['fingerprint'] for a in rendered['assets']}
        host.stop(timeout=60)
        restarted = host.start(web_directory=ROOT / 'apps/web/dist', timeout=120)
        assert restarted['instanceId'] != state['instanceId']
        restored = LocalClient().snapshot(pid)
        assert expected_assets == {a['id']: a['fingerprint'] for a in restored['assets']}
        assert len(restored['jobs']) == 5 and all(j['status'] == 'succeeded' for j in restored['jobs'])
        (artifacts / 'native-acceptance.json').write_text(json.dumps(dict(platform=sys.platform, python=sys.version,
            executable=sys.executable, browser=browser_version, projectId=pid, jobs=len(restored['jobs']),
            projectDirectory=str(project_directory(host.paths)/pid), assets=len(restored['assets']),
            nodes=len(restored['nodes']), passed=True), ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        host.stop(timeout=60)

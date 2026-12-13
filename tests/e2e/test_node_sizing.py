"""Actual persisted media facts and Chromium content-frame geometry."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
import subprocess
from uuid import uuid4
import wave
import zlib

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_local.bootstrap import create_runtime
from opendirector_contracts.catalog import data_directory,loads
from opendirector_backend.modules.projects.records import ProjectView
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def opened(browser,width=1600):
    page=browser.new_page(viewport={'width':width,'height':1000})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page


def test_square_creation_title_geometry_and_text_resize_only():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser,1920);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                for title in ['文本','图片','视频','音频']:
                    page.get_by_role('navigation',name='创作工具').get_by_role('button',name=title,exact=True).click()
                    expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name=title,exact=True)).to_be_enabled()
                expect(page.locator('[data-node-id]')).to_have_count(4)
                client=LocalClient();identity=client.workspace()['projectId'];state=client.snapshot(identity)
                profiles={row['definition']['kind']:row['definition'].get('sizing') for row in request_json(discover(),'/api/v1/capabilities')['nodeTypes']}
                nodes=state['nodes']
                command={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'canvas.layout',
                    'expectedVersions':[{'objectType':'node','id':n['id'],'revision':n['revision']} for n in nodes],
                    'payload':{'nodes':[{'nodeId':n['id'],'x':140+i*420,'y':200} for i,n in enumerate(nodes)],'groups':[]}}
                assert client.submit(command)['outcome']=='applied'
                for i,node in enumerate(nodes):
                    card=page.get_by_test_id('canvas-node-'+node['id']);body=card.locator('.node-card-body')
                    # Image/video placeholders follow the registered output-size
                    # prediction; all frames must match their authoritative size.
                    size=node['presentation']
                    assert size['initialSize']==profiles[node['kind']]['initialSize']
                    page.wait_for_function('''({id,width,height})=>{
                        const body=document.querySelector(`[data-node-id="${id}"] .node-card-body`);
                        if(!body)return false;const box=body.getBoundingClientRect();
                        return Math.abs(box.width-width)<.1&&Math.abs(box.height-height)<.1;
                    }''',arg=dict(id=node['id'],width=size['width'],height=size['height']))
                    page.wait_for_function('(args)=>Math.abs(document.querySelector(`[data-node-id="${args[0]}"]`).getBoundingClientRect().x-args[1])<1',arg=[node['id'],140+i*420])
                    heading=card.locator('.node-card-heading').bounding_box();frame=body.bounding_box()
                    assert heading['y']+heading['height']<=frame['y']+1
                    assert card.locator('.node-card-footer').count()==0 and card.locator('.node-content').inner_text()==''
                    body.click()
                    if node['kind']=='text':expect(card.locator('.react-flow__resize-control.handle')).to_have_count(4)
                    else:expect(card.locator('.react-flow__resize-control')).to_have_count(0)
                text=next(n for n in nodes if n['kind']=='text');card=page.get_by_test_id('canvas-node-'+text['id']);card.click()
                handle=card.locator('.react-flow__resize-control.bottom.right.handle');rect=handle.bounding_box()
                page.mouse.move(rect['x']+rect['width']/2,rect['y']+rect['height']/2);page.mouse.down()
                page.mouse.move(rect['x']+rect['width']/2+60,rect['y']+rect['height']/2+40,steps=8);page.mouse.up()
                expect(card.locator('.node-card-body')).to_have_css('width','360px')
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                saved=next(n for n in client.snapshot(identity)['nodes'] if n['id']==text['id'])
                assert saved['presentation']['width']==360 and saved['presentation']['height']==340
                assert saved['presentation']['initialSize']=={'width':300,'height':300}
                # Expanding the top/left corner moves the content origin, while keeping the title offset out of saved dimensions.
                handle=card.locator('.react-flow__resize-control.top.left.handle');rect=handle.bounding_box()
                page.mouse.move(rect['x']+rect['width']/2,rect['y']+rect['height']/2);page.mouse.down()
                page.mouse.move(rect['x']+rect['width']/2-20,rect['y']+rect['height']/2-10,steps=6);page.mouse.up()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expanded=next(n for n in client.snapshot(identity)['nodes'] if n['id']==text['id'])
                assert expanded['presentation']['width']==380 and expanded['presentation']['height']==350
                assert expanded['presentation']['x']==saved['presentation']['x']-20 and expanded['presentation']['y']==saved['presentation']['y']-10
                page.reload();expect(page.get_by_test_id('canvas-node-'+text['id']).locator('.node-card-body')).to_have_css('height','350px')
                output=ROOT/'.local/node-sizing';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'empty-nodes.png'))
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def png(width,height):
    def chunk(kind,data):
        body=kind+data;return struct.pack('!I',len(data))+body+struct.pack('!I',zlib.crc32(body))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x98\xbe'*width)*height))+chunk(b'IEND',b'')


def seed_media(tmp_path):
    runtime=create_runtime();state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    video=tmp_path/'preview.mp4'
    completed=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=16x12:r=25:d=2','-c:v','libx264','-pix_fmt','yuv420p','-threads','1','-movflags','+faststart',str(video)],capture_output=True,timeout=30)
    assert completed.returncode==0,completed.stderr
    buffer=BytesIO()
    with wave.open(buffer,'wb') as writer:
        writer.setparams((1,2,48000,0,'NONE','not compressed'));writer.writeframes(b'\0\0'*(48000*4))
    raw={};assets={a['id']:a for a in state['assets']}
    for index,asset in enumerate(state['assets']):
        kind=asset['kind'];data={'image':png(9,16),'video':video.read_bytes(),'audio':buffer.getvalue(),'text':'这是正式文本内容。\n节点保持用户设定的尺寸。'.encode()}[kind]
        path=tmp_path/f'probe-{index}';path.write_bytes(data)
        asset['metadata']=runtime.assets.probe.describe(path,kind,len(data));asset['fingerprint']='sha256:'+sha256(data).hexdigest();asset['storageKey']='assets/'+asset['id'];raw[asset['id']]=data
    def references(value):
        if isinstance(value,dict):
            if value.get('operationKey')=='image.crop':value['parameters']['rectangle'].update(x=0,y=0,width=9,height=16)
            if 'assetId' in value and value['assetId'] in assets:value['fingerprint']=assets[value['assetId']]['fingerprint']
            if isinstance(value.get('asset'),dict) and 'metadata' in value:value['metadata']=deepcopy(assets[value['asset']['assetId']]['metadata'])
            for child in value.values():references(child)
        elif isinstance(value,list):
            for child in value:references(child)
    references(state)
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    for snapshot in state['inputSnapshots']:snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    positions={'image':(140,160),'video':(540,160),'audio':(1080,160),'text':(540,560)}
    for node in state['nodes']:
        if node['kind'] in positions:
            x,y=positions[node['kind']];node['presentation'].update(x=x,y=y)
            if node['kind']=='text':node['presentation'].update(width=300,height=300)
        else:node['presentation']['visible']=False
    state['nodes']=[runtime.projects.store.registry.normalize_record('nodes',n,ProjectView(state)) for n in state['nodes']]
    identity=state['project']['id'];runtime.projects.store.create(state['project'])
    directory=runtime.projects.store.directory(identity)/'assets';directory.mkdir()
    for key,data in raw.items():(directory/key).write_bytes(data)
    with runtime.projects.open(identity).transaction() as tx:
        for definition in runtime.projects.store.registry.definitions():
            for record in state[definition['collection']]:tx.insert(definition['collection'],record)
    runtime.projects.close_all();return state


def test_current_media_uses_short_edge_and_real_content_preview(tmp_path):
    state=seed_media(tmp_path);host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                cards={n['kind']:page.get_by_test_id('canvas-node-'+n['id']) for n in state['nodes'] if n['presentation']['visible']}
                for kind,expected in [('image',(9*.4,16*.4)),('video',(16*.4,12*.4)),('audio',(300,300)),('text',(300,300))]:
                    body=cards[kind].locator('.node-card-body');expect(body).to_be_visible();box=body.bounding_box()
                    assert abs(box['width']-expected[0])<1 and abs(box['height']-expected[1])<1
                expect(cards['image'].locator('img')).to_be_visible()
                page.wait_for_function('()=>{const img=document.querySelector("img.node-media");return img?.complete&&img.naturalWidth>0}')
                expect(cards['text'].get_by_label('正文预览')).to_contain_text('这是正式文本内容')
                page.wait_for_function('()=>document.querySelector("video.node-media").readyState>=2&&document.querySelector("audio.node-audio-source").readyState>=1')
                output=ROOT/'.local/node-sizing';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'media-nodes.png'))
                before=LocalClient().snapshot(state['project']['id']);page.reload()
                expect(cards['image'].locator('.node-card-body')).to_be_visible()
                assert abs(cards['image'].locator('.node-card-body').bounding_box()['height']-16*.4)<1
                assert LocalClient().snapshot(state['project']['id'])==before and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)

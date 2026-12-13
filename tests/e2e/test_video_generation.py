"""Video controls, shared task pipeline, history and persisted CLI evidence."""
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,query,eventually,cli
from .test_canvas_references import create
from .test_generation_panel import open_panel,configuration
from .test_node_content import opened,settle


def configure(client,name):
    return client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':client.model_list()['revision'],
        'config':{'id':None,'kind':'video','providerId':'minimax','modelName':name,'keyAction':'replace','apiKey':'isolated-browser-key'},'testToken':None})['catalog']['models'][-1]


def test_video_model_parameter_normalization_generation_history_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.video_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client,'MiniMax-H3');configure(client,'MiniMax-H3-Max')
        target=create(client,pid,'video',450,80)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='生成模型',exact=True)).to_contain_text('MiniMax-H3')
                expect(panel.get_by_role('button',name='生成方式',exact=True)).to_have_text('全能参考')
                params=panel.get_by_role('button',name='视频参数',exact=True);expect(params).to_contain_text('16:9 · 768P · 5s')
                params.click();picker=panel.get_by_label('视频参数选择',exact=True)
                expect(picker.get_by_role('group',name='分辨率').get_by_role('button')).to_have_text(['768P','2K'])
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True)
                for value,scale in [('100','1'),('150','1.5'),('50','0.5'),('100','1')]:
                    zoom.select_option(value);expect(panel).to_have_attribute('data-canvas-zoom',scale)
                    expect(picker.get_by_text('画面比例',exact=True)).to_be_visible()
                    assert picker.evaluate('(el)=>el.scrollHeight<=el.clientHeight+1')
                    assert panel.evaluate('(el)=>getComputedStyle(el).overflow')=='visible'
                    popup_box=picker.bounding_box();panel_box=panel.bounding_box();canvas_box=page.locator('.canvas-surface').bounding_box()
                    assert popup_box['y']<panel_box['y']
                    assert popup_box['y']>=canvas_box['y']+15 and popup_box['y']+popup_box['height']<=canvas_box['y']+canvas_box['height']-15
                    label=picker.get_by_text('画面比例',exact=True)
                    assert label.evaluate('(el)=>{const r=el.getBoundingClientRect();return !!document.elementFromPoint(r.left+5,r.top+r.height/2)?.closest(".generation-video-popover")}')
                page.screenshot(path=str(tmp_path/'video-parameters-unclipped.png'))
                picker.get_by_role('button',name='2K',exact=True).click();picker.get_by_role('button',name='4',exact=True).click()
                prompt.press('Escape');panel.get_by_role('button',name='生成模型',exact=True).click()
                panel.get_by_role('menuitemradio').filter(has_text='MiniMax-H3-Max').click()
                expect(params).to_contain_text('16:9 · 768P · 5s')
                params.click();expect(picker.get_by_role('group',name='分辨率').get_by_role('button')).to_have_text(['480P','768P'])
                expect(picker.get_by_role('button',name='4',exact=True)).to_have_count(0)
                prompt.press('Escape');panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='首尾帧',exact=True).click()
                expect(params).to_contain_text('自适应');params.click();expect(picker.get_by_role('group',name='画面比例').get_by_role('button')).to_be_disabled()
                prompt.press('Escape');prompt.fill('生成视频');panel.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='首尾帧需要 1～2 张图片参考')).to_be_visible();assert not client.snapshot(pid)['jobs']
                panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='全能参考',exact=True).click();expect(params).to_contain_text('16:9')
                panel.get_by_role('button',name='生成',exact=True).click()
                job=eventually(lambda:query(client,pid,'job.list',targetNodeId=target)['items'],lambda rows:rows and rows[0]['job']['status']=='succeeded')[0]['job']
                expect(page.get_by_test_id('canvas-node-'+target).locator('video.node-media')).to_be_visible()
                assert cli('job','get',job['id'],'--project',pid)==query(client,pid,'job.get',jobId=job['id'])
                assert query(client,pid,'job.get',jobId=job['id'])['inputSnapshot']['configuration']['spec']['parameters']['duration']==5
                page.screenshot(path=str(tmp_path/'video-generated.png'));page.reload();settle(page);panel,prompt=open_panel(page,target)
                expect(params).to_contain_text('16:9 · 768P · 5s');prompt.press('Escape');eventually(lambda:configuration(client,pid,target)['spec'],lambda s:s and s['parameters']['mode']=='reference')
                page.get_by_test_id('canvas-node-'+target).locator('.node-content').click(button='right',position={'x':25,'y':25})
                page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
                history=page.get_by_label('历史模型参数',exact=True);expect(history).to_contain_text('全能参考');expect(history).to_contain_text('5s')
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_frame_badges_reference_removal_scaling_history_and_cli_restart(tmp_path):
    import json
    from io import BytesIO
    from ..image_generation_host import png
    from ..integration.test_task_closure import envelope,version
    from ..integration.test_text_generation_transport import submission
    host=TaskHost(tmp_path/'host',module='tests.video_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client,'MiniMax-H3-Highspeed');sources=[]
        for i in range(2):
            nid=create(client,pid,'image',100+i*350,-500);node=next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
            token=client.upload(pid,'image',BytesIO(png(256+i*16,256)))['importToken']
            assert client.submit(envelope(pid,'node.import_file',{'nodeId':nid,'importToken':token,'name':'frame.png','incomingPolicy':'reject','impactFingerprint':None},[version(node)]))['outcome']=='applied'
            sources.append(nid)
        target=create(client,pid,'video',450,80)
        for sid in sources:
            base=query(client,pid,'generation.get',nodeId=target)
            assert client.submit(envelope(pid,'reference.add',{'sourceNodeId':sid,'targetNodeId':target,'role':'reference'},base['expectedVersions']))['outcome']=='applied'
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);panel,prompt=open_panel(page,target)
                panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='首尾帧',exact=True).click()
                expect(panel.locator('.generation-reference-role')).to_have_text(['首','尾'])
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True);zoom.select_option('50');expect(panel).to_have_attribute('data-canvas-zoom','0.5')
                zoom.select_option('100');panel.locator('.generation-reference').first.hover();panel.locator('.generation-reference-remove').first.click()
                expect(panel.locator('.generation-reference-role')).to_have_text(['首'])
                prompt.fill('蓝色圆球缓慢移动');prompt.press('Escape');expect(panel).to_have_count(0)
                eventually(lambda:configuration(client,pid,target)['spec'],lambda s:s and s['parameters'].get('mode')=='frames')
                (host.directory/'hold-poll').touch();command=submission(client,pid,target);path=tmp_path/'submit-video.json';path.write_text(json.dumps(command))
                receipt=cli('command','submit','--file',str(path));jid=receipt['jobIds'][0]
                eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['phase']=='remote_running')
                host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start();(host.directory/'hold-poll').unlink()
                read=cli('job','get',jid,'--project',pid)['task'];assert read['job']['status']=='interrupted' and read['actions']['resume']['available']
                assert client.submit(envelope(pid,'job.resume',{'jobId':jid},[version(read['job'],'job')]))['outcome']=='applied'
                final=eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['status']=='succeeded')
                assert final['inputSnapshot']['configuration']['requestMapping']['referenceRoles'][0]['role']=='first_frame'
                assert cli('command','submit','--file',str(path))==receipt
                calls=[json.loads(line) for line in (host.directory/'requests.jsonl').read_text().splitlines()]
                assert sum(row['path']=='/v2/video_generation' for row in calls)==1
                asset=final['task']['job']['outputs'][0]['asset']['assetId'];download=tmp_path/'generated-video.mp4'
                cli('asset','download','--project',pid,'--asset',asset,'--output',str(download));assert download.stat().st_size>1000
                page.close();page=opened(browser);settle(page)
                page.get_by_test_id('canvas-node-'+target).locator('.node-content').click(button='right',position={'x':25,'y':25})
                page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
                expect(page.locator('.historical-reference .generation-reference-role')).to_have_text(['首'])
                page.screenshot(path=str(tmp_path/'video-frame-history.png'))
            finally:browser.close()
    finally:host.stop()

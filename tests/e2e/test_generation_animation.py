"""Four production adapters, actual retained files and browser motion, without provider billing."""
from copy import deepcopy
import pytest
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,query,eventually,envelope
from ..integration.test_text_generation_transport import configure as text_model,submission
from ..integration.test_image_generation_transport import configure as image_model
from ..integration.test_audio_generation_transport import configure as audio_model
from .test_video_generation import configure as video_model
from .test_canvas_references import create
from .test_node_content import opened,version
from opendirector_backend.modules.models.image_generation import DEFAULTS as IMAGE
from opendirector_backend.modules.models.video_generation import DEFAULTS as VIDEO
from opendirector_backend.modules.models.audio_generation import DEFAULTS as AUDIO


@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_real_jobs_retain_content_pause_motion_and_replace_only_after_adoption(kind,tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.'+kind+'_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        model={'text':lambda:text_model(client),'image':lambda:image_model(client),
            'video':lambda:video_model(client,'MiniMax-H3'),'audio':lambda:audio_model(client)}[kind]()
        nid=create(client,pid,kind,450,100)
        defaults={'text':{},'image':IMAGE,'video':VIDEO,'audio':AUDIO}[kind]
        def save(prompt):
            base=query(client,pid,'generation.get',nodeId=nid)
            result=client.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,
                'promptParts':[{'type':'text','text':prompt}],
                'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'openai.text.deepseek' if kind=='text' else 'minimax.'+kind},
                'parameterSchemaKey':None if kind=='text' else 'minimax.'+kind+'.parameters.v1','parameters':deepcopy(defaults)},base['expectedVersions']))
            assert result['outcome']=='applied'
        def wait_done(jid):return eventually(lambda:query(client,pid,'job.get',jobId=jid)['task']['job'],lambda j:j['status']=='succeeded')
        save('第一次生成');first=wait_done(client.submit(submission(client,pid,nid))['jobIds'][0]);old=first['outputs'][0]
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];writes=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:writes.append(r.post_data_json) if r.url.endswith('/commands') else None)
                page.get_by_role('button',name='适应视图',exact=True).click()
                preview=page.locator(f'[data-asset-preview="{old["asset"]["assetId"]}"]')
                expect(preview).to_be_visible()
                if kind in ['image','video']:expect(preview.locator('.node-media')).to_be_visible()
                page.evaluate('id=>window.oldNodePreview=document.querySelector(`[data-asset-preview="${id}"]`)',old['asset']['assetId'])
                save('WAIT 正在生成')
                if kind=='video':(host.directory/'hold-poll').touch()
                jid=client.submit(submission(client,pid,nid))['jobIds'][0]
                if kind=='video':eventually(lambda:query(client,pid,'job.get',jobId=jid)['task']['job']['phase'],lambda phase:phase=='remote_running')
                else:eventually(lambda:(host.directory/'waiting').exists(),bool)
                activity=page.get_by_test_id('generation-activity-'+nid)
                expect(activity).to_have_class('node-generation-overlay is-moving')
                expect(activity).to_contain_text('正在生成')
                assert preview.evaluate('el=>el===window.oldNodePreview')
                assert activity.evaluate('el=>getComputedStyle(el).pointerEvents')=='none'
                assert activity.locator('.node-generation-sheen').evaluate('el=>getComputedStyle(el).animationName')=='node-generation-sweep'
                page.emulate_media(reduced_motion='reduce')
                assert activity.locator('.node-generation-sheen').evaluate('el=>getComputedStyle(el).animationName')=='none'
                page.emulate_media(reduced_motion='no-preference')
                page.evaluate('''()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))}''')
                expect(activity.locator('.node-generation-sheen')).to_have_css('animation-play-state','paused')
                page.evaluate('''()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))}''')
                expect(activity.locator('.node-generation-sheen')).to_have_css('animation-play-state','running')
                if kind=='image':
                    page.get_by_role('button',name='平移工具',exact=True).click()
                    page.mouse.move(1400,700);page.mouse.down();page.mouse.move(180,700,steps=8);page.mouse.up()
                    expect(activity).to_have_count(0)
                    page.get_by_role('button',name='适应视图',exact=True).click()
                    page.get_by_role('button',name='选择工具',exact=True).click()
                    expect(activity).to_be_visible()
                # Animation produces no public write and leaves the formal adopted pointer unchanged.
                assert writes==[]
                assert next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)['currentResultVersionId']==old['resultVersionId']
                page.screenshot(path=str(tmp_path/(kind+'-generating.png')))
                page.evaluate('''()=>{window.resultFades=0;window.fadeObserver=new MutationObserver(()=>{
                    if(document.querySelector('.node-preview-layer.is-new-result'))window.resultFades++});
                    window.fadeObserver.observe(document.querySelector('.canvas-surface'),{subtree:true,childList:true,attributes:true,attributeFilter:['class']})}''')
                (host.directory/'release').touch();(host.directory/'hold-poll').unlink(missing_ok=True)
                second=wait_done(jid);new=second['outputs'][0]
                expect(activity).to_have_count(0)
                expect(page.locator(f'[data-asset-preview="{new["asset"]["assetId"]}"]:not(.is-preparing)')).to_be_visible()
                expect(preview).to_have_count(0)
                page.wait_for_function('window.resultFades>0')
                expect(page.locator('.node-preview-layer.is-new-result')).to_have_count(0)
                # Returning to historical output has no fresh-generation fade.
                node=next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
                result=client.submit(envelope(pid,'node.select_result',{'nodeId':nid,'resultVersionId':old['resultVersionId']},[version(node)]))
                assert result['outcome']=='applied'
                expect(page.locator(f'[data-asset-preview="{old["asset"]["assetId"]}"]:not(.is-preparing)')).to_be_visible()
                assert page.locator('.node-preview-layer.is-new-result').count()==0
                assert errors==[] and len(client.snapshot(pid)['resultVersions'])==2
                page.screenshot(path=str(tmp_path/(kind+'-generated.png')))
                if kind=='image':
                    # A completed but unadopted candidate must clear motion without replacing old pixels.
                    (host.directory/'release').unlink();save('WAIT 候选保留')
                    third=client.submit(submission(client,pid,nid))['jobIds'][0]
                    expect(activity).to_have_class('node-generation-overlay is-moving')
                    current=next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
                    assert client.submit(envelope(pid,'node.set_lock',{'nodeId':nid,'locked':True},[version(current)]))['outcome']=='applied'
                    (host.directory/'release').touch();wait_done(third);expect(activity).to_have_count(0)
                    assert next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)['currentResultVersionId']==old['resultVersionId']
                    assert page.locator('.node-preview-layer.is-new-result').count()==0
                    current=next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
                    assert client.submit(envelope(pid,'node.set_lock',{'nodeId':nid,'locked':False},[version(current)]))['outcome']=='applied'
                    save('FAIL 服务失败保留旧内容');failed=client.submit(submission(client,pid,nid))['jobIds'][0]
                    eventually(lambda:query(client,pid,'job.get',jobId=failed)['task']['job']['status'],lambda s:s=='failed')
                    expect(activity).to_have_count(0)
                    expect(page.locator(f'[data-asset-preview="{old["asset"]["assetId"]}"]:not(.is-preparing)')).to_be_visible()
                    assert page.locator('.node-preview-layer.is-new-result').count()==0

            finally:browser.close()
    finally:
        (host.directory/'release').touch();(host.directory/'hold-poll').unlink(missing_ok=True);host.stop()

def test_eight_large_generating_nodes_keep_controls_responsive_without_node_polling(tmp_path):
    import json
    from .test_generation_panel import configuration
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];model=image_model(c);ids=[];jobs=[]
        for i in range(8):
            nid=create(c,pid,'image',300+1800*(i%4),100+1800*(i//4));ids.append(nid)
            base=query(c,pid,'generation.get',nodeId=nid)
            assert c.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':None,'promptParts':[{'type':'text','text':'WAIT 多节点'}],
                'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.image'},
                'parameterSchemaKey':'minimax.image.parameters.v1','parameters':{**IMAGE,'area':'4K'}},base['expectedVersions']))['outcome']=='applied'
            jobs.append(c.submit(submission(c,pid,nid))['jobIds'][0])
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.get_by_role('button',name='适应视图',exact=True).click()
                expect(page.locator('.node-generation-overlay.is-moving')).to_have_count(8)
                requests=[];page.on('request',lambda r:requests.append(r.post_data_json) if r.url.endswith('/query') else None)
                page.evaluate('''()=>{window.controlTimes=[];window.toolStart=0;document.addEventListener('click',e=>{if(e.target.closest('[aria-label="选择工具"],[aria-label="平移工具"]'))toolStart=performance.now()},true);
                    new MutationObserver(()=>{if(toolStart){controlTimes.push(performance.now()-toolStart);toolStart=0}}).observe(document.querySelector('.canvas-surface'),{attributes:true,attributeFilter:['data-tool']})}''')
                for _ in range(3):
                    page.get_by_role('button',name='平移工具',exact=True).click();page.get_by_role('button',name='选择工具',exact=True).click()
                frames=page.evaluate('''()=>new Promise(resolve=>{let previous=performance.now(),samples=[];function frame(now){samples.push(now-previous);previous=now;if(samples.length===60)resolve(samples);else requestAnimationFrame(frame)}requestAnimationFrame(frame)})''')
                times=page.evaluate('controlTimes');assert len(times)==6 and max(times)<150,times
                assert max(frames)<200,frames
                assert not any(q['query'].startswith(('job.','generation.')) for q in requests),requests
                assert errors==[]
                report={'nodes':8,'estimatedPixelsPerNode':[4096,4096],'worldFramePerNode':[1638.4,1638.4],
                    'toolFeedbackMs':times,'frameIntervalsMs':frames,'independentNodeQueries':len([q for q in requests if q['query'].startswith(('job.','generation.'))]),'pageErrors':errors}
                (tmp_path/'large-animation-results.json').write_text(json.dumps(report,indent=2));page.screenshot(path=str(tmp_path/'eight-large-generation-nodes.png'))
            finally:browser.close()
        (host.directory/'release').touch()
        eventually(lambda:c.snapshot(pid)['jobs'],lambda rows:all(next(j for j in rows if j['id']==jid)['status']=='succeeded' for jid in jobs),timeout=60)
    finally:(host.directory/'release').touch();host.stop()

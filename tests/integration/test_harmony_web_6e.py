"""Original web scenarios plus voice/import closure in the Harmony composition."""
import hashlib
import json
from uuid import uuid4

from playwright.sync_api import expect
from opendirector_backend.modules.models.audio_voices import VOICES,DEFAULT_VOICE
from tests.integration.test_harmony_agent_5c import agent_web as harmony_agent_web
from tests.integration.test_harmony_generation_6a import production_entry
from tests.integration import test_model_generation_closure as closure
from tests.integration.test_task_closure import envelope,query
from tests.e2e.test_agent_web import assistant,sse
from tests.e2e.test_agent_web_research_web import test_fixed_network_has_no_settings_entry_and_search_read_sources_survive_refresh as original_search
from tests.e2e.test_network_import_web import test_assistant_download_creates_material_chip_task_and_fullscreen_preview as original_import


def test_original_search_read_sources_and_refresh(harmony_agent_web,tmp_path):
    from tests.web_research_fixture import install
    counter=tmp_path/'search-count';install(harmony_agent_web['runtime'],counter)
    original_search(harmony_agent_web,counter)


def test_original_assistant_import_preview_and_refresh(harmony_agent_web,tmp_path):
    from tests.network_import_fixture import install
    counter=tmp_path/'download-count';install(harmony_agent_web['runtime'],counter)
    original_import(harmony_agent_web,counter)


def test_sdk_search_read_download_uses_real_page_link_and_retains_provenance(harmony_agent_web,tmp_path):
    from tests.web_research_fixture import install as web_install,HTTP
    from tests.network_import_fixture import install as download_install
    h=harmony_agent_web;r=h['runtime'];web_install(r,tmp_path/'search')
    download_install(r,tmp_path/'downloads');url='https://example.com/reference.png'
    class Page(HTTP):
        async def fetch(self,*args,**kwargs):
            response=await super().fetch(*args,**kwargs)
            response['body']+=f'<a href="{url}">公开参考图片</a>'.encode()
            return response
    r.web.http=Page();seen=[]
    def respond(body):
        last=body['messages'][-1]
        if last['role']!='tool':return sse(tool='web_search',args=dict(query='公开参考图片'))
        result=json.loads(last['content']);assert result['status']=='succeeded',result
        seen.append(result['tool'])
        if result['tool']=='web_search':return sse(tool='web_read',args=dict(url=result['data']['sources'][0]['url']))
        if result['tool']=='web_read':
            assert any(v['url']==url for v in result['data']['links'])
            return sse(tool='asset_import_url',args=dict(url=url,title='真实来源参考图'))
        assert result['tool']=='asset_import_url' and result['data']['outputs'][0]['created']
        return sse('已根据读取网页中的公开链接下载图片。')
    h['state']['respond']=respond;panel,editor=assistant(h)
    # Do not give the model a media URL: admission must use the saved page proof.
    editor.fill('请搜索公开参考图片，读取来源页，再下载其中的图片到画布。')
    panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    assert seen==['web_search','web_read','asset_import_url']
    state=h['client'].snapshot(h['pid']);assert len(state['assets'])==1
    source=state['assets'][0]['provenance']['networkSource']
    assert source['sourcePage']=='https://example.com/guide' and source['finalUrl']==url
    h['page'].reload();expect(h['page'].locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert h['client'].snapshot(h['pid'])==state
    assert (tmp_path/'search').read_text()==(tmp_path/'downloads').read_text()=='1'
    assert len(h['requests'])==4 and not h['errors']


def test_sdk_voice_tool_uses_official_catalog_cache_and_survives_refresh(harmony_agent_web):
    h=harmony_agent_web;c=h['client']
    saved=c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),
        expectedRevision=c.model_list()['revision'],config=dict(kind='audio',id=None,
        providerId='minimax',modelName='speech-2.8-hd',keyAction='replace',apiKey='isolated-voice-key'),testToken=None))
    model=next(m for m in saved['catalog']['models'] if m['kind']=='audio');voice_queries=[]
    def respond(body):
        if body.get('voice_type'):
            voice_queries.append(body)
            import httpx
            return httpx.Response(200,json=dict(base_resp=dict(status_code=0),system_voice=[dict(voice_id=i,voice_name=n) for i,n in VOICES]))
        if body['messages'][-1]['role']!='tool':return sse(tool='audio_voices',args=dict(modelConfigId=model['id']))
        result=json.loads(body['messages'][-1]['content'])
        assert result['status']=='succeeded' and result['data']['defaultVoiceId']==DEFAULT_VOICE
        assert {v['id'] for v in result['data']['voices']}=={i for i,_ in VOICES}
        return sse('已查询官方六种音色，默认甜美女声。')
    h['state']['respond']=respond;before=c.snapshot(h['pid'])
    panel,editor=assistant(h);editor.fill('查询当前音频模型的可用音色，只讨论。')
    panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    assert len(voice_queries)==1
    cached=c.model_action(dict(contractVersion=1,action='voices',id=model['id']))
    assert cached['defaultVoiceId']==DEFAULT_VOICE and len(voice_queries)==1
    h['page'].reload();expect(h['page'].locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert len(voice_queries)==1 and c.snapshot(h['pid'])==before and not h['errors']


def test_production_entry_imports_three_formats_saves_sources_and_reopens_without_redownload(production_entry,tmp_path):
    host=closure.TaskHost(tmp_path/'host',module='tests.fixtures.harmony.web_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];commands=[];receipts=[]
        for kind,ext in [('image','png'),('video','mp4'),('audio','mp3')]:
            url='https://example.com/reference.'+ext
            command=envelope(pid,'asset.import_url',dict(scopeId=str(uuid4()),url=url,title='联网'+kind))
            receipt=c.submit(command);assert receipt['outcome']=='accepted',receipt
            result=closure.finish(c,pid,receipt['jobIds'][0]);output=result['task']['job']['outputs'][0]
            assert output['asset']['kind']==kind
            state=c.snapshot(pid);asset=next(a for a in state['assets'] if a['id']==output['asset']['assetId'])
            assert asset['provenance']['sourceKind']=='downloaded'
            assert asset['provenance']['networkSource']['finalUrl']==url
            with c.open_content(pid,asset['id']) as response:content=response.read()
            assert 'sha256:'+hashlib.sha256(content).hexdigest()==asset['fingerprint']
            material=next(n for n in state['nodes'] if n['currentResultVersionId']==output['resultVersionId'])
            history=query(c,pid,'node.result_detail',nodeId=material['id'],resultVersionId=output['resultVersionId'])
            assert history['result']['id']==output['resultVersionId']
            assert c.submit(command)==receipt
            commands.append(command);receipts.append(receipt)
        saved=c.snapshot(pid);assert len(saved['nodes'])==len(saved['assets'])==3
        transfers=(host.directory/'network-transfers.jsonl').read_text();assert len(transfers.splitlines())==3
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');c=host.start()
        assert c.snapshot(pid)==saved
        for command,receipt in zip(commands,receipts):assert c.submit(command)==receipt
        assert (host.directory/'network-transfers.jsonl').read_text()==transfers
    finally:host.stop()

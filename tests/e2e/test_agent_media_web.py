"""Browser media capability changes, real files and durable mixed references."""
import base64
import json
from pathlib import Path
import subprocess
import wave
from io import BytesIO

import pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse,uid
from .test_node_toolbar import imported
from .test_node_content import png,command,settle,node,version


def movie(tmp_path,*,webm=False):
    path=tmp_path/('reference.webm' if webm else 'reference.mp4')
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=256x256:r=12:d=2',
        '-c:v','libvpx-vp9' if webm else 'libx264','-threads','1','-pix_fmt','yuv420p',str(path)],check=True,capture_output=True,timeout=20)
    return path.read_bytes()


def configure(h):
    c=h['client'];return c.model_action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=c.model_list()['revision'],
        config=dict(kind='text',id=None,providerId='minimax',modelName='MiniMax-M3.1-Flash',keyAction='replace',apiKey='private-browser-test-key'),testToken=None))


def choose_model(h,panel,name):
    panel.get_by_role('button',name='对话模型',exact=True).click()
    h['page'].get_by_role('menuitemradio').filter(has_text=name).click()


def insert(h,editor,title,note):
    editor.press('End');editor.press('@')
    picker=h['page'].get_by_role('dialog',name='引用画布节点')
    option=picker.get_by_role('option').filter(has=h['page'].get_by_text(title,exact=True))
    expect(option.locator('small')).to_contain_text(note);option.click()


def test_video_capability_updates_with_model_and_mixed_input_survives_refresh(agent_web,tmp_path):
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page'];raw=movie(tmp_path)
    video=imported(c,pid,'video',raw,'reference.mp4',100,100)
    image=imported(c,pid,'image',png(),'reference.png',700,100)
    stream=BytesIO()
    with wave.open(stream,'wb') as out:out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(b'\0'*32000)
    sound=imported(c,pid,'audio',stream.getvalue(),'reference.wav',1100,100)
    text=command(c,pid,'node.create',dict(kind='text',title='文字参考',position=dict(x=1600,y=100)))['location']['nodeId']
    n=node(c,pid,text)
    saved=command(c,pid,'node.save_text',dict(nodeId=text,text='固定的文字参考正文',format='plain',baseResultVersionId=None,baseSelectionRevision=0,importToken=None),[version(n)])
    configure(h);settle(page);before=c.snapshot(pid)
    titles={n['id']:n['title'] for n in before['nodes']};panel,editor=assistant(h)
    editor.fill('请结合参考分析视频画面；音频只查询属性。')
    insert(h,editor,titles[video],'仅节点信息')
    expect(panel.locator('.agent-input-scope')).to_contain_text('不读取其内容')
    choose_model(h,panel,'MiniMax-M3.1-Flash')
    expect(panel.locator('.agent-input-scope')).to_contain_text('真实视频')
    insert(h,editor,titles[image],'图片内容');insert(h,editor,titles[sound],'暂未接通音频');insert(h,editor,titles[text],'文本内容')
    expect(editor.locator('.prompt-reference')).to_have_count(4)
    expect(panel.locator('.agent-input-scope')).to_contain_text('不理解音轨')
    expect(panel.locator('.agent-input-scope')).to_contain_text('尚未接通音频理解')
    def respond(body):
        if body['messages'][-1]['role']=='tool':
            assert '固定的文字参考正文' in body['messages'][-1]['content']
            return sse('已读取文字并分析视频和图片，音频仅有属性。')
        return sse(tool='node_history',args=dict(nodeId=text,resultVersionId=saved['location']['resultVersionId'],mode='detail'))
    h['state']['respond']=respond
    panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    assert len(h['requests'])==2
    for body in h['requests']:
        blocks=[b for m in body['messages'] if isinstance(m.get('content'),list) for b in m['content']]
        assert base64.b64decode(next(b['video_url']['url'] for b in blocks if b['type']=='video_url').split(',',1)[1])==raw
        assert any(b['type']=='image_url' for b in blocks) and not any(b['type'] in {'input_audio','audio_url'} for b in blocks)
    assert c.snapshot(pid)==before
    page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert len(h['requests'])==2 and not h['errors']


def test_rejected_video_format_keeps_entire_composer_and_uses_error_notification(agent_web,tmp_path):
    h=agent_web;c=h['client'];raw=movie(tmp_path,webm=True)
    nid=imported(c,h['pid'],'video',raw,'reference.webm',100,100)
    configure(h);settle(h['page']);panel,editor=assistant(h);choose_model(h,panel,'MiniMax-M3.1-Flash')
    editor.fill('请分析这段画面。');insert(h,editor,node(c,h['pid'],nid)['title'],'视频画面内容')
    original=editor.evaluate('(el)=>el.textContent');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(h['page'].locator('.notification-message')).to_contain_text('文件格式',timeout=15000)
    assert editor.evaluate('(el)=>el.textContent')==original;expect(editor.locator('.prompt-reference')).to_have_count(1)
    assert not h['requests'] and not h['errors']

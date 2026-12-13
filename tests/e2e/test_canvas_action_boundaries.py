"""Real gestures are the undo unit; querying and restoring do not create edits."""
from copy import deepcopy
from uuid import uuid4
import pytest
from playwright.sync_api import expect
from .test_prompt_mentions import workbench,create
from .test_canvas_references import begin,center
from .test_generation_panel import open_panel,save_outside,configuration
from .test_canvas_history import undo,redo,ready
from .test_node_content import command


def history(c,pid):return c.query({'contractVersion':1,'projectId':pid,'query':'history.list','payload':{'limit':30}})
def track(page):
    writes=[];queries=[]
    def request(r):
        if r.method!='POST':return
        if r.url.endswith('/api/v1/commands'):writes.append(r.post_data_json)
        if r.url.endswith('/api/v1/query'):queries.append(r.post_data_json['query'])
    page.on('request',request);return writes,queries


@pytest.mark.parametrize('kind,label',[('text','文本'),('image','图片'),('video','视频'),('audio','音频')])
@pytest.mark.parametrize('side',['in','out'])
def test_connected_creation_is_one_undo_and_redo(workbench,kind,label,side):
    c,pid,page,errors=workbench;anchor=create(c,pid,'text','起点',550,170);ready(c,pid,page)
    before=history(c,pid);writes,queries=track(page)
    begin(page,anchor,side);page.mouse.move(1080 if side=='out' else 130,450,steps=12);page.mouse.up()
    menu=page.get_by_role('menu',name='添加下游节点' if side=='out' else '添加上游节点')
    menu.get_by_role('menuitem',name=label,exact=True).click()
    expect(page.locator('[data-reference-id]')).to_have_count(1);expect(page.locator('.project-sync-status')).to_have_text('已同步')
    made=c.snapshot(pid);created=next(n for n in made['nodes'] if n['id']!=anchor)
    assert len(history(c,pid)['items'])==len(before['items'])+1
    assert [w['command'] for w in writes]==['node.create_connected']
    undo(page).hover();expect(page.get_by_role('tooltip').filter(has_text='关联创建节点')).to_contain_text(created['title'])
    undo(page).click();expect(page.get_by_test_id('canvas-node-'+created['id'])).to_have_count(0)
    assert len(c.snapshot(pid)['nodes'])==1 and not c.snapshot(pid)['references']
    expect(redo(page)).to_be_enabled();redo(page).click()
    expect(page.get_by_test_id('canvas-node-'+created['id'])).to_be_visible()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    restored=c.snapshot(pid)
    assert restored['references'][0]['id']==made['references'][0]['id']
    assert restored['generationSpecs'][0]['promptParts']==made['generationSpecs'][0]['promptParts']
    assert 'generation.save' not in [w['command'] for w in writes]
    assert 'history.list' not in queries and 'history.status' in queries
    expect(page.get_by_role('button',name='操作历史',exact=True)).to_have_count(0);assert errors==[]


def test_graph_reference_and_repeated_tag_recovery_do_not_resave(workbench):
    c,pid,page,errors=workbench;source=create(c,pid,'image','来源',180,160);target=create(c,pid,'text','目标',920,160);ready(c,pid,page)
    writes,_=track(page);begin(page,source,'out');page.mouse.move(*center(page.get_by_test_id('canvas-node-'+target).locator('.node-content')),steps=12);page.mouse.up()
    expect(page.locator('[data-reference-id]')).to_have_count(1);expect(page.locator('.project-sync-status')).to_have_text('已同步')
    assert history(c,pid)['items'][0]['command']=='reference.add'
    undo(page).click();expect(page.locator('[data-reference-id]')).to_have_count(0)
    redo(page).click();expect(page.locator('[data-reference-id]')).to_have_count(1)
    assert [w['command'] for w in writes]==['reference.add','history.undo','history.redo']
    base=configuration(c,pid,target);rid=base['references'][0]['id'];token={'type':'reference','referenceId':rid}
    original=[{'type':'text','text':'前'},token,{'type':'text','text':'中'},token,{'type':'text','text':'后'}]
    assert command(c,pid,'generation.save',{'nodeId':target,'specId':base['spec']['id'],'promptParts':original,
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},base['expectedVersions'])['outcome']=='applied'
    ready(c,pid,page);dialog,editor=open_panel(page,target);expect(editor.locator('[data-prompt-reference]')).to_have_count(2)
    thumb=dialog.locator('.generation-reference');thumb.hover();thumb.get_by_role('button',name='移除参考 来源',exact=True).click()
    expect(thumb).to_have_count(0);save_outside(page,expected_command=None)
    expect(undo(page)).to_be_enabled();undo(page).click()
    expect(page.locator('[data-reference-id]')).to_have_count(1);expect(page.locator('.project-sync-status')).to_have_text('已同步')
    assert configuration(c,pid,target)['spec']['promptParts']==original
    dialog,editor=open_panel(page,target);expect(editor.locator('[data-prompt-reference]')).to_have_count(2)
    save_outside(page,expected_command=None)
    assert 'generation.save' not in [w['command'] for w in writes] and errors==[]


@pytest.mark.parametrize('kind,provider,name',[('text','deepseek','deepseek-flash'),('image','minimax','MiniMax-H3-Image'),
    ('video','minimax','MiniMax-H3-Lite'),('audio','minimax','speech-2.8-turbo')])
def test_default_model_display_does_not_write_or_clear_redo(workbench,kind,provider,name):
    c,pid,page,errors=workbench
    # Do not query any real speech service for a display-only test.
    def voices(route):
        if route.request.post_data_json.get('action')=='voices':
            route.fulfill(status=400,json={'contractVersion':1,'code':'MODEL_REQUEST_FAILED','message':'隔离音色查询未启用','capability':None,'path':''})
        else:route.continue_()
    page.route('**/api/v1/models/actions',voices)
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':c.model_list()['revision'],
        'config':{'id':None,'kind':kind,'providerId':provider,'modelName':name,'keyAction':'replace','apiKey':'isolated-display-placeholder'},'testToken':None})
    target=create(c,pid,kind,'只查看',500,150);ready(c,pid,page)
    # A genuine, undone rename supplies a redo branch that opening a panel must preserve.
    n=next(n for n in c.snapshot(pid)['nodes'] if n['id']==target)
    assert command(c,pid,'node.rename',{'nodeId':target,'title':'已撤销名称'},[{'objectType':'node','id':target,'revision':n['revision']}])['outcome']=='applied'
    ready(c,pid,page);undo(page).click();expect(redo(page)).to_be_enabled()
    before=deepcopy(c.snapshot(pid));writes,queries=track(page)
    dialog,_=open_panel(page,target);expect(dialog.get_by_role('button',name='生成模型',exact=True)).to_contain_text(name)
    save_outside(page,expected_command=None)
    expect(redo(page)).to_be_enabled();assert c.snapshot(pid)==before and writes==[]
    assert 'history.list' not in queries and errors==[]


def test_new_mention_is_atomic_and_preserves_utf16_position(workbench):
    c,pid,page,errors=workbench;source=create(c,pid,'image','来源',150,150);target=create(c,pid,'text','目标',850,150);ready(c,pid,page)
    writes,_=track(page);dialog,editor=open_panel(page,target)
    editor.fill('前🙂@');picker=page.get_by_role('dialog',name='选择生成参考')
    expect(picker).to_be_visible();picker.get_by_role('option',name='来源').click()
    expect(editor.locator('[data-prompt-reference]')).to_have_count(1)
    save_outside(page,expected_command=None)
    saved=configuration(c,pid,target);rid=saved['references'][0]['id']
    assert saved['spec']['promptParts']==[{'type':'text','text':'前🙂'},{'type':'reference','referenceId':rid}]
    assert [w['command'] for w in writes]==['generation.save','reference.add']
    insertion=writes[-1]['payload']['promptInsertion'];assert insertion['start']==3 and insertion['end']==4
    undo(page).click();expect(page.locator('[data-reference-id]')).to_have_count(0)
    assert configuration(c,pid,target)['spec']['promptParts']==[{'type':'text','text':'前🙂@'}]
    redo(page).click();expect(page.locator('[data-reference-id]')).to_have_count(1)
    assert configuration(c,pid,target)['spec']['promptParts']==saved['spec']['promptParts'] and errors==[]

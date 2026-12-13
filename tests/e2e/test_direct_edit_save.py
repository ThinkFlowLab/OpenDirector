"""Direct edits share save-on-Escape, with import provenance and draft recovery intact."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect
from .test_prompt_mentions import workbench,create
from .test_node_content import command,node,settle,upload,version


def editor_for(page,nid):
    card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-card-body').dblclick()
    editor=card.get_by_role('textbox',name='正文编辑',exact=True)
    expect(editor).to_be_focused()
    return card,editor


def drafts(page,nid):
    return page.evaluate('''id=>Object.keys(localStorage).filter(key=>key.startsWith('opendirector:draft:v1:'))
      .map(key=>JSON.parse(localStorage.getItem(key))).filter(value=>value.nodeId===id)''',nid)



def current_result(client,pid,nid):
    state=client.snapshot(pid);target=next(item for item in state['nodes'] if item['id']==nid)
    return next(item for item in state['resultVersions'] if item['id']==target['currentResultVersionId'])


def watch_conflict_button(page):
    page.evaluate('''()=>{
      window.conflictButtonFrames=[];
      new MutationObserver(()=>{
        if([...document.querySelectorAll('.text-editor-status button')].some(button=>button.textContent==='以当前版本继续编辑'))
          window.conflictButtonFrames.push(document.querySelector('.text-editor-status').textContent);
      }).observe(document.body,{subtree:true,childList:true,characterData:true});
    }''')


@pytest.mark.parametrize('trigger',['Escape','Control+Enter','outside'])
def test_saved_snapshot_does_not_flash_conflict_while_save_is_finishing(workbench,trigger):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','保存状态',250);settle(page)
    card,editor=editor_for(page,nid);editor.fill('正常保存 '+trigger);watch_conflict_button(page)
    held=[]
    def hold_receipt(route):
        if route.request.post_data_json.get('command')!='node.save_text':return route.continue_()
        held.append((route,route.fetch()));page.evaluate('window.saveTailHeld=true')
    # The formal save and SSE update succeed; its HTTP receipt remains pending.
    # Content saves intentionally no longer refresh the unrelated project list.
    page.route('**/api/v1/commands',hold_receipt)
    if trigger=='outside':page.mouse.click(1400,850)
    else:editor.press(trigger)
    page.wait_for_function('()=>window.saveTailHeld===true')
    assert len(c.snapshot(pid)['resultVersions'])==1
    expect(editor).to_be_visible();expect(editor).to_have_attribute('readonly','')
    expect(card.locator('.text-editor-status')).to_have_text('正在保存')
    expect(card.get_by_role('button',name='以当前版本继续编辑',exact=True)).to_have_count(0)
    editor.press('Escape');editor.press('Control+Enter')
    for route,response in held:route.fulfill(response=response)
    page.unroute('**/api/v1/commands',hold_receipt)
    expect(editor).to_have_count(0);settle(page)
    assert page.evaluate('window.conflictButtonFrames')==[]
    assert len(c.snapshot(pid)['resultVersions'])==1 and not drafts(page,nid) and errors==[]


def test_rejected_save_reveals_real_conflict_and_preserves_original_input(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','真实冲突',250);settle(page)
    original=node(c,pid,nid)
    assert command(c,pid,'node.save_text',{'nodeId':nid,'text':'初始正文','format':'plain',
        'baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(original)])['outcome']=='applied'
    expect(page.get_by_test_id('canvas-node-'+nid).get_by_label('正文预览')).to_have_text('初始正文')
    card,editor=editor_for(page,nid);editor.fill('本机输入');held=[]
    def hold_command(route):
        held.append(route);page.evaluate('window.textSaveHeld=true')
    page.route('**/api/v1/commands',hold_command);editor.press('Escape')
    page.wait_for_function('()=>window.textSaveHeld===true')
    original=node(c,pid,nid)
    assert command(c,pid,'node.save_text',{'nodeId':nid,'text':'其他入口写入','format':'plain',
        'baseResultVersionId':original['currentResultVersionId'],'baseSelectionRevision':original['selectionRevision'],
        'importToken':None},[version(original)])['outcome']=='applied'
    # Wait for the concurrent version to reach the browser before rejecting the original request.
    expect(card.get_by_role('button',name='历史版本，共 2 个',exact=True)).to_have_count(1)
    expect(editor).to_have_value('本机输入')
    expect(card.get_by_role('button',name='以当前版本继续编辑',exact=True)).to_have_count(0)
    held[0].continue_()
    page.unroute('**/api/v1/commands',hold_command)
    rebase=card.get_by_role('button',name='以当前版本继续编辑',exact=True)
    expect(rebase).to_be_visible();expect(rebase).to_be_enabled();expect(editor).to_have_value('本机输入')
    assert len(c.snapshot(pid)['resultVersions'])==2 and drafts(page,nid)[0]['text']=='本机输入'
    rebase.click();editor.press('Escape');expect(editor).to_have_count(0);settle(page)
    assert len(c.snapshot(pid)['resultVersions'])==3 and errors==[]


def test_unknown_save_keeps_conflict_hidden_through_reload_and_reconciliation(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','核对状态',250);settle(page)
    card,editor=editor_for(page,nid);editor.fill('待核对正文');watch_conflict_button(page);sent=[]
    def lose_response(route):
        sent.append(route.request.post_data_json);route.fetch();route.abort('failed')
    page.route('**/api/v1/commands',lose_response);editor.press('Escape')
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(card.locator('.text-editor-status')).to_have_text('结果待核对')
    expect(editor).to_have_value('待核对正文')
    expect(card.get_by_role('button',name='以当前版本继续编辑',exact=True)).to_have_count(0)
    assert page.evaluate('window.conflictButtonFrames')==[]
    page.unroute('**/api/v1/commands',lose_response);page.reload()
    expect(editor).to_have_value('待核对正文');watch_conflict_button(page)
    expect(card.get_by_role('button',name='以当前版本继续编辑',exact=True)).to_have_count(0)
    page.get_by_role('button',name='核对结果',exact=True).click();expect(editor).to_have_count(0);settle(page)
    assert page.evaluate('window.conflictButtonFrames')==[]
    assert len(sent)==1 and len(c.snapshot(pid)['resultVersions'])==1 and not drafts(page,nid) and errors==[]


def test_escape_saves_body_once_and_keeps_empty_nodes_versionless(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','正文 Esc',220);settle(page)
    card,editor=editor_for(page,nid);expect(card.locator('.text-editor-status')).to_contain_text('点击外部或按 Esc 保存')
    editor.fill('第一行\n第二行');editor.dispatch_event('keydown',{'key':'Escape','isComposing':True,'bubbles':True})
    expect(editor).to_be_visible();assert not c.snapshot(pid)['resultVersions']
    submissions=[]
    def capture(route):
        if route.request.post_data_json['command']=='node.save_text':submissions.append(route.request.post_data_json)
        route.continue_()
    page.route('**/api/v1/commands',capture)
    editor.evaluate("element=>{for(let i=0;i<2;i++)element.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))}")
    expect(editor).to_have_count(0);settle(page)
    assert len(submissions)==1 and len(c.snapshot(pid)['resultVersions'])==1 and not drafts(page,nid)
    _,editor=editor_for(page,nid);expect(editor).to_have_value('第一行\n第二行');editor.press('Escape');expect(editor).to_have_count(0)
    assert len(c.snapshot(pid)['resultVersions'])==1
    empty=create(c,pid,'text','空白 Esc',850);settle(page)
    _,editor=editor_for(page,empty);editor.press('Escape');expect(editor).to_have_count(0)
    assert node(c,pid,empty)['currentResultVersionId'] is None and len(c.snapshot(pid)['resultVersions'])==1
    _,editor=editor_for(page,nid);editor.fill('');editor.press('Escape');expect(editor).to_have_count(0)
    assert len(c.snapshot(pid)['resultVersions'])==2
    assert errors==[]


def test_import_escape_automatic_source_and_missing_source_recovery(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','导入统一保存',250);settle(page);card=page.get_by_test_id('canvas-node-'+nid)
    editor=card.get_by_role('textbox',name='正文编辑',exact=True)
    upload(page,card,{'name':'original.md','mimeType':'text/plain','buffer':b'# original\n'},text=True)
    expect(editor).to_have_value('# original\n');expect(card.get_by_role('button',name='改为手动保存',exact=True)).to_have_count(0)
    editor.press('Escape');expect(editor).to_have_count(0)
    state=c.snapshot(pid);assert current_result(c,pid,nid)['kind']=='uploaded'
    upload(page,card,{'name':'edited.txt','mimeType':'text/plain','buffer':b'original'},text=True)
    expect(editor).to_have_value('original');editor.fill('edited after import');editor.press('Escape');expect(editor).to_have_count(0)
    assert current_result(c,pid,nid)['kind']=='manual'
    upload(page,card,{'name':'missing.txt','mimeType':'text/plain','buffer':b'recover this input'},text=True)
    expect(editor).to_have_value('recover this input')
    token=drafts(page,nid)[0]['importSource']['importToken']
    (Path(os.environ['OPENDIRECTOR_PROJECTS_DIR'])/pid/'staging/uploads'/(token+'.part')).unlink()
    editor.press('Escape')
    recovery=page.locator('.canvas-notification').filter(has_text='原导入暂存文件已不可用')
    expect(recovery).to_be_visible();expect(editor).to_have_value('recover this input')
    assert len(c.snapshot(pid)['resultVersions'])==2
    with page.expect_file_chooser() as chooser:recovery.get_by_role('button',name='重新导入',exact=True).click()
    chooser.value.set_files({'name':'replacement.txt','mimeType':'text/plain','buffer':b'new replacement'})
    replace=page.locator('.canvas-notification').filter(has_text='已有正文草稿，是否替换为导入内容？')
    expect(replace).to_be_visible()
    assert replace.locator('.notification-actions button').all_text_contents()==['取消','确认']
    replace.get_by_role('button',name='取消',exact=True).click();expect(editor).to_have_value('recover this input')
    recovery.get_by_role('button',name='按当前正文另存',exact=True).click();expect(editor).to_have_count(0)
    state=c.snapshot(pid);assert len(state['resultVersions'])==3 and current_result(c,pid,nid)['kind']=='manual'
    assert not drafts(page,nid)
    expect(recovery).to_have_count(0)
    assert errors==[]


def test_recovered_draft_replace_cancel_confirm_and_identical_import(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','恢复草稿',250);settle(page)
    card,editor=editor_for(page,nid);editor.fill('preserved original draft')
    page.reload();settle(page);card=page.get_by_test_id('canvas-node-'+nid)
    upload(page,card,{'name':'new.txt','mimeType':'text/plain','buffer':b'new imported draft'},text=True)
    replace=page.locator('.canvas-notification').filter(has_text='已有正文草稿，是否替换为导入内容？')
    expect(replace).to_be_visible()
    assert replace.locator('.notification-actions button').all_text_contents()==['取消','确认']
    replace.get_by_role('button',name='取消',exact=True).click()
    assert drafts(page,nid)[0]['text']=='preserved original draft' and not c.snapshot(pid)['resultVersions']
    upload(page,card,{'name':'new.txt','mimeType':'text/plain','buffer':b'new imported draft'},text=True)
    replace.get_by_role('button',name='确认',exact=True).click()
    editor=card.get_by_role('textbox',name='正文编辑',exact=True);expect(editor).to_have_value('new imported draft')
    editor.press('Escape');expect(editor).to_have_count(0);assert current_result(c,pid,nid)['kind']=='uploaded'
    _,editor=editor_for(page,nid)
    page.reload();settle(page)
    upload(page,card,{'name':'same.txt','mimeType':'text/plain','buffer':b'new imported draft'},text=True)
    expect(editor).to_have_value('new imported draft');expect(replace).to_have_count(0)
    editor.press('Escape');expect(editor).to_have_count(0)
    assert len(c.snapshot(pid)['resultVersions'])==1 and errors==[]


def test_node_group_and_canvas_name_escape_save_validation_and_ime(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'image','原节点名称',200);settle(page);card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-card-heading').dblclick();name=card.get_by_role('textbox',name='节点名称',exact=True)
    name.fill('Esc 节点名称');name.dispatch_event('keydown',{'key':'Escape','isComposing':True,'bubbles':True})
    expect(name).to_be_visible();assert node(c,pid,nid)['title']=='原节点名称'
    name.press('Escape');expect(name).to_have_count(0);assert node(c,pid,nid)['title']=='Esc 节点名称'
    card.locator('.node-card-heading').dblclick();name.fill(' ');name.press('Escape');expect(name).to_have_value(' ')
    assert node(c,pid,nid)['title']=='Esc 节点名称'
    name.fill('名称修正');name.press('Escape');expect(name).to_have_count(0)
    command(c,pid,'group.create',{'title':'原分组','position':{'x':850,'y':180},'parentGroupId':None})
    gid=c.snapshot(pid)['groups'][0]['id'];group=page.get_by_test_id('canvas-group-'+gid)
    group.locator('.group-heading').dblclick();group_name=group.get_by_role('textbox',name='分组名称',exact=True)
    group_name.fill('Esc 分组');group_name.press('Escape');expect(group_name).to_have_count(0)
    assert c.snapshot(pid)['groups'][0]['title']=='Esc 分组'
    page.get_by_role('button',name='重命名画布',exact=True).click();project_name=page.get_by_role('textbox',name='画布名称',exact=True)
    old=c.snapshot(pid)['project']['name'];project_name.fill('Esc 画布')
    project_name.dispatch_event('keydown',{'key':'Escape','isComposing':True,'bubbles':True})
    expect(project_name).to_be_visible();assert c.snapshot(pid)['project']['name']==old
    project_name.press('Escape');expect(project_name).to_have_count(0)
    expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('Esc 画布')
    assert c.snapshot(pid)['project']['name']=='Esc 画布' and errors==[]

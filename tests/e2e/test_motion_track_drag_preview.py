"""Held-pointer preview and one-command handoff over both production runtimes."""
from copy import deepcopy

from playwright.sync_api import expect

from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup, open_editor, work, count
from .test_node_content import settle
from tests.support.motion_acceptance import save_motion
from packages.backend.tests.test_motion import sample

TICKS=35280000


def clip(editor,label):
    return editor.get_by_role('button',name=label+' · 图层时间条',exact=True)


def start_drag(page,bar,edge=None):
    target=bar.locator(f'[data-edge={edge}]') if edge else bar.locator('span')
    b=target.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
    page.mouse.move(x,y);page.mouse.down()
    return x,y


def geometry(bar,left,width):
    expect(bar).to_have_css('left',f'{left:g}px')
    expect(bar).to_have_css('width',f'{width:g}px')


def intercept_edits(page,hold=False):
    edits=[];held=[]
    def intercept(route):
        body=route.request.post_data_json
        if body.get('command')=='motion.edit' and body['payload']['operation']['key'] in {'move','trim','transform'}:
            edits.append(body)
            if hold:held.append(route);return
        route.continue_()
    page.route('**/api/v1/commands',intercept)
    return edits,held


def test_move_and_both_trims_preview_before_release_and_do_not_bounce_while_saving(app):
    h=app;page=h['page'];nid=setup(h)
    page.evaluate('''()=>{
      window.motionPainterCreates=0;
      const original=HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext=function(...args){
        if(args[0]==='2d'&&this.closest('[role="dialog"][aria-label="动效编辑器"]')&&this.getAttribute('aria-label')==='动效画面')window.motionPainterCreates++;
        return original.apply(this,args);
      };
    }''')
    editor=open_editor(h,nid)
    label=sample()['scene']['layers'][0]['label'];bar=clip(editor,label)
    editor.get_by_role('button',name='自动吸附',exact=True).click()
    progress=editor.get_by_role('slider',name='动效播放进度',exact=True)
    progress.evaluate("e=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'75');e.dispatchEvent(new Event('input',{bubbles:true}))}")
    expect(editor.locator('canvas')).to_have_attribute('data-motion-frame','75')
    before=work(h,nid);undos=before['working']['undoCount'];versions=count(h,nid)
    edits,held=intercept_edits(page,True)
    cases=[(None,'move',[(35,175,280,'4.00s'),(70,210,280,'4.00s')]),
           ('left','trim',[(35,245,245,'3.50s'),(70,280,210,'3.00s')]),
           ('right','trim',[(35,280,245,'3.50s'),(70,280,280,'4.00s')])]
    for number,(edge,key,steps) in enumerate(cases,1):
        original=work(h,nid);x,y=start_drag(page,bar,edge)
        creates=page.evaluate('window.motionPainterCreates')
        for dx,left,width,duration in steps:
            page.mouse.move(x+dx,y,steps=4)
            geometry(bar,left,width);expect(bar.locator('small')).to_have_text(duration)
            assert len(edits)==number-1
            assert work(h,nid)['bundle']==original['bundle']
            assert page.evaluate('window.motionPainterCreates')==creates
        if edge is None:
            # The layer has moved past the current preview time before any command is sent.
            expect(editor.locator('.motion-selection-overlay polygon')).to_have_count(0)
        page.mouse.up()
        expect(editor.locator('header [role=status]')).to_have_text('操作待核对',timeout=15000)
        assert len(edits)==number and len(held)==1 and edits[-1]['payload']['operation']['key']==key
        # Keep the request unaccepted while verifying that release does not roll the row back.
        geometry(bar,steps[-1][1],steps[-1][2])
        assert work(h,nid)['bundle']==original['bundle']
        route=held.pop();response=route.fetch();assert response.status==200;route.fulfill(response=response)
        expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
        geometry(bar,steps[-1][1],steps[-1][2])
        assert work(h,nid)['working']['undoCount']==undos+number
        assert count(h,nid)==versions
    layer=work(h,nid)['bundle']['scene']['layers'][0]
    assert (layer['start'],layer['sourceIn'],layer['sourceOut'])==(4*TICKS,TICKS,5*TICKS)
    editor.get_by_role('button',name='撤销动效编辑',exact=True).click()
    geometry(bar,280,210)
    editor.get_by_role('button',name='重做动效编辑',exact=True).click()
    geometry(bar,280,280)
    assert not h['errors'],h['errors']


def test_held_drag_cancels_without_a_command_on_escape_pointer_cancel_or_page_exit(app):
    h=app;page=h['page'];nid=setup(h);editor=open_editor(h,nid)
    bar=clip(editor,sample()['scene']['layers'][0]['label'])
    editor.get_by_role('button',name='自动吸附',exact=True).click()
    original=work(h,nid);versions=count(h,nid);edits,_=intercept_edits(page)
    for mode in ['escape','pointercancel','pagehide','capturelost']:
        # Keep a property input focused: Escape still belongs to the active drag.
        editor.get_by_role('button',name='选择图层 '+sample()['scene']['layers'][0]['label'],exact=True).click()
        editor.get_by_role('spinbutton',name='X（像素）',exact=True).focus()
        page.evaluate("()=>document.addEventListener('pointerdown',e=>window.dragPointer=e.pointerId,{once:true,capture:true})")
        x,y=start_drag(page,bar);page.mouse.move(x+35,y,steps=4);geometry(bar,175,280)
        assert not edits
        if mode=='escape':page.keyboard.press('Escape')
        elif mode=='pointercancel':
            editor.locator('.motion-track-content').dispatch_event('pointercancel',dict(pointerId=page.evaluate('window.dragPointer')))
        elif mode=='pagehide':page.evaluate("()=>window.dispatchEvent(new PageTransitionEvent('pagehide'))")
        else:
            editor.locator('.motion-track-content').evaluate('e=>e.releasePointerCapture(window.dragPointer)')
            page.mouse.move(x+36,y)
        geometry(bar,140,280);page.mouse.up()
        expect(editor).to_be_visible();assert not edits
        assert work(h,nid)['bundle']==original['bundle']
    assert count(h,nid)==versions and not h['errors'],h['errors']


def test_group_and_children_preview_together_and_capture_survives_a_clipped_out_child(app):
    h=app;page=h['page'];nid=setup(h)
    bundle=sample();child=bundle['scene']['layers'][0];label=child['label']
    group=deepcopy(child);group.update(id='group',label='编组',parentId=None,start=0,sourceIn=0,sourceOut=6*TICKS,sourceDuration=8*TICKS)
    group['pose']=dict(x=0,y=0,scale=1,rotation=0)
    child['parentId']='group';bundle['scene']['layers'].insert(0,group)
    save_motion(h['client'],h['pid'],nid,bundle);page.reload();settle(page);editor=open_editor(h,nid)
    editor.get_by_role('button',name='自动吸附',exact=True).click()
    parent=clip(editor,'编组');bar=clip(editor,label);edits,_=intercept_edits(page)
    original=work(h,nid);undos=original['working']['undoCount'];versions=count(h,nid)
    x,y=start_drag(page,parent);page.mouse.move(x+35,y,steps=4)
    geometry(parent,35,420);geometry(bar,175,280);assert not edits
    page.mouse.move(x+70,y,steps=4);geometry(parent,70,420);geometry(bar,210,280)
    assert work(h,nid)['bundle']==original['bundle']
    page.mouse.up();expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    x,y=start_drag(page,parent,'right');page.mouse.move(x-210,y,steps=6)
    geometry(parent,70,210);geometry(bar,210,70);assert len(edits)==1
    page.mouse.up();expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    # The child's row persists, but its time bar is fully outside its group's visible window.
    original=work(h,nid);x,y=start_drag(page,bar);page.mouse.move(x+70,y,steps=4)
    expect(bar).to_have_count(0)
    page.mouse.move(x+140,y,steps=4);expect(bar).to_have_count(0)
    assert len(edits)==2 and work(h,nid)['bundle']==original['bundle']
    # Pointer capture belongs to the stable track container, so reversing still updates the row.
    page.mouse.move(x+35,y,steps=4);geometry(bar,245,35)
    page.mouse.up();expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    geometry(bar,245,35)
    assert len(edits)==3 and work(h,nid)['working']['undoCount']==undos+3
    assert work(h,nid)['bundle']['scene']['layers'][1]['start']==TICKS*5//2
    assert count(h,nid)==versions and not h['errors'],h['errors']

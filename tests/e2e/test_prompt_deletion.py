"""Native Chromium deletion must not turn a reference boundary into a saved blank line."""
import pytest
from playwright.sync_api import expect

from .test_prompt_mentions import workbench,create,choose
from .test_generation_panel import open_panel,save_outside,configuration
from .test_node_content import settle


def before_chip(editor,select_prefix=False):
    editor.evaluate('''(el,select)=>{const chip=el.querySelector('[data-prompt-reference]'),range=document.createRange();
      if(select){range.setStart(el,0);range.setEndBefore(chip)}else{range.setStartBefore(chip);range.collapse(true)}
      const value=getSelection();value.removeAllRanges();value.addRange(range);
    }''',select_prefix)


def assert_first_line(editor):
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    assert editor.evaluate('''el=>el.querySelector('.prompt-reference').getBoundingClientRect().top-el.getBoundingClientRect().top<10'''),editor.evaluate('el=>el.innerHTML')
    assert editor.evaluate('el=>el.firstChild?.nodeName!=="BR"')


@pytest.mark.parametrize('mode',['selection-backspace','selection-delete','characters','word'])
def test_delete_prefix_preserves_first_line_chip_and_saves_no_placeholder(workbench,mode):
    client,pid,page,errors=workbench
    create(client,pid,'image','图片参考',1100,100)
    target=create(client,pid,'text','目标文本',450,100);settle(page)
    dialog,editor=open_panel(page,target)
    prefix='prefix' if mode=='word' else '请描述图片'
    editor.fill(prefix);choose(page,dialog,'图片参考')
    editor.evaluate('el=>{window.originalPromptToken=el.querySelector("[data-prompt-reference]")}')
    before_chip(editor,mode.startswith('selection'))
    if mode.startswith('selection'):editor.press('Delete' if mode.endswith('delete') else 'Backspace')
    elif mode=='word':editor.press('Control+Backspace')
    else:
        for _ in prefix:editor.press('Backspace')
    expect(editor).to_have_text('图片参考');assert_first_line(editor)
    # At the document start Backspace does nothing, and typing stays on this line.
    editor.press('Control+Home');editor.press('Backspace');assert_first_line(editor)
    editor.press_sequentially('新描述')
    expect(editor).to_have_text('新描述图片参考')
    assert editor.evaluate('el=>el.querySelector("[data-prompt-reference]")===window.originalPromptToken')
    before_chip(editor,True);editor.press('Backspace');assert_first_line(editor)
    save_outside(page)
    config=configuration(client,pid,target)
    assert config['spec']['promptParts']==[{'type':'reference','referenceId':config['references'][0]['id']}]
    assert len(config['references'])==1
    page.reload();settle(page);dialog,editor=open_panel(page,target);assert_first_line(editor)
    assert errors==[]


def test_real_newlines_remain_editable_and_tag_deletion_does_not_remove_reference(workbench):
    client,pid,page,errors=workbench
    create(client,pid,'image','图片参考',1100,100)
    target=create(client,pid,'text','目标文本',450,100);settle(page)
    dialog,editor=open_panel(page,target);choose(page,dialog,'图片参考')
    editor.press('Control+Home');editor.press('Enter');editor.press('Enter')
    before_chip(editor);editor.press('Backspace')
    save_outside(page);value=configuration(client,pid,target)
    ref={'type':'reference','referenceId':value['references'][0]['id']}
    assert value['spec']['promptParts']==[{'type':'text','text':'\n'},ref]
    dialog,editor=open_panel(page,target)
    # Deleting the real newline from the beginning must keep the adjacent tag.
    editor.press('Control+Home');editor.press('Delete');assert_first_line(editor)
    editor.press('Control+End');editor.press('Backspace')
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    expect(dialog.locator('.generation-reference')).to_have_count(1)
    save_outside(page);value=configuration(client,pid,target)
    assert value['spec']['promptParts']==[] and len(value['references'])==1
    assert errors==[]


def test_undo_and_redo_keep_the_reference_after_prefix_deletion(workbench):
    client,pid,page,errors=workbench
    create(client,pid,'image','图片参考',1100,100)
    target=create(client,pid,'text','目标文本',450,100);settle(page)
    dialog,editor=open_panel(page,target)
    editor.fill('删除前的文字');choose(page,dialog,'图片参考');before_chip(editor,True)
    editor.press('Backspace');assert_first_line(editor)
    editor.press('Control+z');expect(editor).to_have_text('删除前的文字图片参考')
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    editor.press('Control+Shift+z');expect(editor).to_have_text('图片参考');assert_first_line(editor)
    assert len(client.snapshot(pid)['references'])==1 and errors==[]

    # Equal native DOM results can have different intent: preserve a real newline
    # when a later deletion selects only the text after it.
    editor.press('Control+Home');editor.press('Enter');editor.press_sequentially('前')
    expect(editor).to_have_text('\n前图片参考')
    before_chip(editor,True);editor.press('Backspace');expect(editor).to_have_text('图片参考');assert_first_line(editor)
    editor.press('Control+z');expect(editor).to_have_text('\n前图片参考')
    before_chip(editor);editor.press('Shift+ArrowLeft')
    editor.press('Backspace');expect(editor).to_have_text('\n图片参考')
    editor.press('Control+z');expect(editor).to_have_text('\n前图片参考')
    editor.press('Control+Shift+z');expect(editor).to_have_text('\n图片参考')


def test_unicode_cut_multiline_paste_and_composition_next_to_reference(workbench):
    client,pid,page,errors=workbench
    create(client,pid,'image','图片参考',1100,100)
    target=create(client,pid,'text','目标文本',450,100);settle(page)
    dialog,editor=open_panel(page,target)
    editor.fill('中👩‍👩‍👧‍👦e\u0301');choose(page,dialog,'图片参考');before_chip(editor)
    editor.press('Backspace');expect(editor).to_have_text('中👩‍👩‍👧‍👦图片参考')
    editor.press('Backspace');expect(editor).to_have_text('中图片参考')
    editor.press('Backspace');assert_first_line(editor)
    editor.press('Control+Home');editor.press_sequentially('剪切正文');before_chip(editor,True)
    copied=editor.evaluate('''el=>{const data=new DataTransfer();el.dispatchEvent(new ClipboardEvent('cut',
      {bubbles:true,cancelable:true,clipboardData:data}));return data.getData('text/plain')}''')
    assert copied=='剪切正文';assert_first_line(editor)
    editor.evaluate('''(el,text)=>{const data=new DataTransfer();data.setData('text/plain',text);
      el.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:data}))}''','第一行\r\n第二行\n')
    editor.press('Control+A')
    pasted=editor.evaluate('''el=>{const data=new DataTransfer();el.dispatchEvent(new ClipboardEvent('copy',
      {bubbles:true,cancelable:true,clipboardData:data}));return data.getData('text/plain')}''')
    assert pasted=='第一行\n第二行\n图片参考'
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    before_chip(editor,True);editor.press('Backspace');assert_first_line(editor)
    # Exercise real Chromium composition events rather than an ordinary type event.
    cdp=page.context.new_cdp_session(page)
    cdp.send('Input.imeSetComposition',{'text':'中文','selectionStart':2,'selectionEnd':2})
    cdp.send('Input.insertText',{'text':'中文'})
    expect(editor).to_have_text('中文图片参考')
    assert_first_line(editor)
    save_outside(page);value=configuration(client,pid,target)
    assert value['spec']['promptParts']==[{'type':'text','text':'中文'},{'type':'reference','referenceId':value['references'][0]['id']}]
    assert errors==[]

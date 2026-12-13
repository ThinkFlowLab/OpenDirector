"""Node switching must preserve saves and reject closes from an earlier editor session."""
from playwright.sync_api import expect

from .test_generation_panel import configuration, open_panel, panel, save_outside
from .test_node_content import settle
from .test_prompt_mentions import create, workbench


def flush_ui(page):
    page.evaluate('()=>new Promise(resolve=>setTimeout(()=>requestAnimationFrame(resolve),0))')


def test_single_click_switches_all_node_types_and_saves_the_previous_prompt(workbench):
    client, pid, page, errors = workbench
    page.set_viewport_size({'width':4000,'height':1200})
    nodes = [create(client,pid,kind,kind,100+900*index) for index,kind in enumerate(['text','image','video','audio'])]
    settle(page)
    dialog, editor = open_panel(page,nodes[0])
    editor.fill('文本节点的生成提示词')
    with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                              response.request.post_data_json.get('command') == 'generation.save'):
        dialog, editor = open_panel(page,nodes[1])
    flush_ui(page)
    expect(dialog).to_have_attribute('data-generation-node',nodes[1])
    expect(editor).to_have_text('')
    assert configuration(client,pid,nodes[0])['spec']['promptParts'] == [{'type':'text','text':'文本节点的生成提示词'}]

    editor.fill('图片节点的生成提示词')
    with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                              response.request.post_data_json.get('command') == 'generation.save'):
        open_panel(page,nodes[2])
    for nid in [nodes[3],nodes[0],nodes[1],nodes[2],nodes[3],nodes[0],nodes[0]]:
        dialog, editor = open_panel(page,nid)
        flush_ui(page)
        expect(dialog).to_have_attribute('data-generation-node',nid)
        expected = '文本节点的生成提示词' if nid == nodes[0] else '图片节点的生成提示词' if nid == nodes[1] else ''
        expect(editor).to_have_text(expected)
    assert configuration(client,pid,nodes[1])['spec']['promptParts'] == [{'type':'text','text':'图片节点的生成提示词'}]
    assert configuration(client,pid,nodes[2])['spec'] is None
    assert configuration(client,pid,nodes[3])['spec'] is None

    editor.fill('离开画布前的提示词')
    save_outside(page)
    page.reload()
    settle(page)
    dialog, editor = open_panel(page,nodes[0])
    expect(editor).to_have_text('离开画布前的提示词')
    page.keyboard.press('Escape')
    expect(panel(page)).to_have_count(0)
    assert errors == []


def test_old_close_callbacks_cannot_close_another_node_or_a_reopened_same_node(workbench):
    client, pid, page, errors = workbench
    first = create(client,pid,'text','节点 A',200)
    second = create(client,pid,'image','节点 B',1000)
    settle(page)
    open_panel(page,first)
    # Keep the actual outside-close callbacks so the test can replay them even after
    # clearTimeout. This checks the shared session guard as well as timer cleanup.
    page.evaluate('''()=>{
      const schedule=window.setTimeout,cancel=window.clearTimeout;
      window.delayedGenerationCloses=[];
      window.setTimeout=function(callback,delay,...args){
        const token=schedule.call(this,callback,delay,...args);
        if(delay===0&&typeof callback==='function'&&callback.toString().includes('state.close'))
          delayedGenerationCloses.push({callback,token,cancelled:false});
        return token;
      };
      window.clearTimeout=function(token){
        for(const task of delayedGenerationCloses)if(task.token===token)task.cancelled=true;
        return cancel.call(this,token);
      };
    }''')
    dialog, _ = open_panel(page,second)
    flush_ui(page)
    expect(dialog).to_have_attribute('data-generation-node',second)
    assert page.evaluate('()=>delayedGenerationCloses.length') == 1
    assert page.evaluate('()=>delayedGenerationCloses[0].cancelled')
    page.evaluate('()=>delayedGenerationCloses[0].callback()')
    flush_ui(page)
    expect(dialog).to_have_attribute('data-generation-node',second)

    dialog, _ = open_panel(page,first)
    flush_ui(page)
    page.evaluate('()=>{for(const task of delayedGenerationCloses)task.callback()}')
    flush_ui(page)
    expect(dialog).to_have_attribute('data-generation-node',first)
    page.keyboard.press('Escape')
    expect(panel(page)).to_have_count(0)
    assert configuration(client,pid,first)['spec'] is None
    assert configuration(client,pid,second)['spec'] is None
    assert errors == []

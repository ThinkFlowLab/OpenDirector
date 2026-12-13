"""Shared skill cards and per-file reading over desktop and Harmony production hosts."""
import base64
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile,ZIP_DEFLATED

from playwright.sync_api import expect,sync_playwright
from tests.e2e.test_audio_preview_completion import composition,launch,production_entry
from tests.e2e import test_local_media_edit as media
from tests.e2e.test_node_content import opened


def document(name='多文件技能',description='入口独有描述',instructions='# 入口正文\n\n[镜头模板](templates/shot.md)',resources=None):
    return dict(name=name,description=description,instructions=instructions,requiredTools=['node_read','text_save'],resources=resources or [])


def register(c,doc):
    return c.skill_request('action',dict(contractVersion=1,action='register',operationId=str(uuid4()),skillId=None,expectedVersion=None,document=doc))['skill']


def export(c,skill):
    value=c.skill_request('export',dict(contractVersion=1,skillId=skill['skillId'],version=skill['version']))
    with ZipFile(BytesIO(base64.b64decode(value['contentBase64']))) as z:return {n:z.read(n).decode() for n in z.namelist()}


def show(page):
    page.get_by_role('button',name='技能库',exact=True).click()
    return page.get_by_role('dialog',name='技能库',exact=True)


def resources():
    return [dict(path=p,content=text) for p,text in [
        ('templates/shot.md','# 镜头模板\n\n模板独有内容。\n\n[说明](../docs/guide.MD)'),
        ('docs/guide.MD','# 说明文档\n\n大写扩展名内容。\n\n[入口](../SKILL.md)'),
        ('docs/nested/shot.md','# 深层模板\n\n深层独有内容。'),
        ('notes/readme.txt','# literal text\n不应转成标题。'),
        ('data/input.json','{"key":"仅此JSON"}'),('data/table.csv','名称,值\n测试,1'),
        ('docs/long.md','# 长文档\n\n'+'长文内容\n\n'*150),
    ]]


def test_cards_align_clamp_filter_and_adapt_without_horizontal_overflow(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();c.enter_workspace()
        for name,description in [('短名称','短描述'),('long-unbroken-name-'*6,'长描述内容 '*120+'末尾检索词'),('中文长名称'*18,'三行描述 '*30)]:
            register(c,document(name,description,'正文'))
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);library=show(page);cards=library.locator('.skill-card');expect(cards).to_have_count(3)
                positions=cards.evaluate_all('es=>es.map(e=>{const r=n=>e.querySelector(n).getBoundingClientRect();return {top:r("strong").top,description:r("p").top,bottom:r("small").bottom,height:e.getBoundingClientRect().height}})')
                for key in ['top','description','bottom','height']:assert max(p[key] for p in positions)-min(p[key] for p in positions)<1,positions
                assert cards.locator('strong').evaluate_all('es=>es.every(e=>getComputedStyle(e).webkitLineClamp==="2")')
                assert cards.locator('p').evaluate_all('es=>es.every(e=>getComputedStyle(e).webkitLineClamp==="3")')
                library.get_by_role('textbox',name='搜索技能名称和描述').fill('末尾检索词');expect(cards).to_have_count(1)
                cards.click();expect(library.get_by_label('选中文件内容')).to_contain_text('末尾检索词')
                library.get_by_role('button',name='返回技能库').click();expect(library.get_by_role('textbox',name='搜索技能名称和描述')).to_have_value('末尾检索词')
                library.get_by_role('textbox',name='搜索技能名称和描述').fill('');expect(cards).to_have_count(3)
                for width in [900,650,390]:
                    page.set_viewport_size(dict(width=width,height=720))
                    assert library.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                    assert cards.evaluate_all('es=>es.every(e=>e.scrollWidth<=e.clientWidth+1)')
                out=Path('.local/skill-library-layout');page.set_viewport_size(dict(width=1440,height=1000));page.screenshot(path=str(out/f'cards-{composition}.png'))
            finally:b.close()
    finally:host.stop()


def test_directory_selects_only_files_and_displays_exact_own_content(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];skill=register(c,document(resources=resources()));before=c.snapshot(pid);members=export(c,skill)
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));library=show(page);library.locator('.skill-card').click()
                nav=library.get_by_role('navigation',name='技能文件');content=library.get_by_label('选中文件内容')
                expect(nav.locator('button')).to_have_count(len(resources())+1);expect(nav.locator('[aria-expanded],summary')).to_have_count(0)
                expect(nav.get_by_role('button',name='SKILL.md',exact=True)).to_have_attribute('aria-pressed','true')
                fields={line.split(': ',1)[0]:json.loads(line.split(': ',1)[1]) for line in members['SKILL.md'].split('\n---\n',1)[0].splitlines()[1:]}
                table=content.get_by_role('table',name='SKILL.md 元数据')
                for key in ['name','description']:expect(table.get_by_role('rowheader',name=key,exact=True).locator('..').get_by_role('cell')).to_have_text(fields[key])
                expect(table.locator('li')).to_have_text(fields['required_tools']);expect(content.get_by_role('heading',name='入口正文')).to_be_visible()
                expect(library.locator('.skill-description,.skill-capabilities,.skill-resources')).to_have_count(0)
                content.get_by_role('button',name='镜头模板',exact=True).click()
                expect(content.get_by_role('table',name='SKILL.md 元数据')).to_have_count(0)
                expect(nav.get_by_role('button',name='templates/shot.md',exact=True)).to_have_attribute('aria-pressed','true')
                expect(content).to_contain_text('模板独有内容');expect(content).not_to_contain_text('入口独有描述');expect(content).not_to_contain_text('required_tools')
                content.get_by_role('button',name='说明',exact=True).click();expect(content.get_by_role('heading',name='说明文档')).to_be_visible()
                nav.get_by_role('button',name='docs/nested/shot.md',exact=True).focus();page.keyboard.press('Enter');expect(content).to_contain_text('深层独有内容')
                for path in ['notes/readme.txt','data/input.json','data/table.csv']:
                    nav.get_by_role('button',name=path,exact=True).click();expect(content.locator('pre')).to_have_text(members[path]);expect(content.locator('h2')).to_have_count(0)
                nav.get_by_role('button',name='docs/long.md',exact=True).click();content.evaluate('e=>e.scrollTop=250');assert content.evaluate('e=>e.scrollTop')>100
                nav.get_by_role('button',name='templates/shot.md',exact=True).click();assert content.evaluate('e=>e.scrollTop')==0
                with page.expect_download() as saved:library.get_by_role('button',name='下载',exact=True).click()
                with ZipFile(saved.value.path()) as z:assert {n:z.read(n).decode() for n in z.namelist()}==members
                page.screenshot(path=f'.local/skill-library-layout/files-{composition}.png');assert not errors,errors
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_entry_metadata_is_a_scoped_table_with_literal_values_and_no_overflow(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();c.enter_workspace()
        desc='**原样描述** <img src=x onerror=alert(1)>\n换行内容 '+('长描述'*100)
        doc=document(name='元数据 "A"',description=desc,instructions='# 入口正文',resources=[dict(path='other.md',content='---\nname: 附属文件自己的元数据\n---\n# 附属正文')])
        register(c,doc)
        register(c,{**document(name='无工具技能',instructions='# 无工具正文'), 'requiredTools':[]})
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);library=show(page);library.locator('.skill-card').filter(has_text='元数据 "A"').click()
                content=library.get_by_label('选中文件内容');table=content.get_by_role('table',name='SKILL.md 元数据')
                expect(table.get_by_role('rowheader')).to_have_text(['name','description','required_tools'])
                cell=table.get_by_role('rowheader',name='description',exact=True).locator('..').get_by_role('cell')
                assert cell.text_content()==desc
                expect(cell.locator('img,strong,a,button')).to_have_count(0)
                expect(table.locator('li')).to_have_text(['node_read','text_save'])
                for width in [1280,390]:
                    page.set_viewport_size(dict(width=width,height=900))
                    assert content.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                    assert table.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                    assert table.get_by_role('rowheader').evaluate_all('es=>es.every(e=>{const r=new Range();r.selectNodeContents(e);return r.getBoundingClientRect().height<=parseFloat(getComputedStyle(e).lineHeight)+1})')
                    for row in table.get_by_role('row').all():
                        label=row.get_by_role('rowheader').bounding_box();value=row.get_by_role('cell').bounding_box()
                        assert value['x']>=label['x']+label['width']-1
                page.set_viewport_size(dict(width=1280,height=900))
                page.screenshot(path=f'.local/skill-library-metadata/metadata-{composition}.png')
                nav=library.get_by_role('navigation',name='技能文件');nav.get_by_role('button',name='other.md',exact=True).click()
                expect(content.get_by_role('table',name='SKILL.md 元数据')).to_have_count(0)
                expect(content.locator('pre')).to_have_text('---\nname: 附属文件自己的元数据\n---')
                expect(content).not_to_contain_text('node_read');expect(content.get_by_role('heading',name='附属正文')).to_be_visible()
                nav.get_by_role('button',name='SKILL.md',exact=True).click();expect(table).to_be_visible()
                library.get_by_role('button',name='返回技能库').click();library.locator('.skill-card').filter(has_text='无工具技能').click()
                table=library.get_by_role('table',name='SKILL.md 元数据')
                expect(table.get_by_role('rowheader',name='required_tools',exact=True)).to_have_count(0)
                expect(table.get_by_role('rowheader')).to_have_text(['name','description'])
                expect(table.locator('li')).to_have_count(0);expect(library.get_by_role('heading',name='无工具正文')).to_be_visible()
            finally:b.close()
    finally:host.stop()


def test_upload_extra_metadata_hides_empty_fields_and_roundtrips_after_update_and_reload(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];before=c.snapshot(pid)
        def source(author):
            return f'''---
name: 自定义元数据技能
description: 显示额外字段，保留执行规则
author: {author}
tags: [video, image]
options: {{platform: [desktop, harmony]}}
enabled: false
count: 0
empty_text: " "
empty_list: []
empty_object: {{}}
empty_null: null
required_tools: []
readOnly: true
source: builtin
literal: "<img src=x onerror=alert(1)> **literal**"
---
# 自定义正文
不改变执行权限。
'''
        path=tmp_path/'SKILL.md';path.write_text(source('第一版作者'))
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));library=show(page)
                library.get_by_role('button',name='上传技能',exact=True).click();library.get_by_label('上传技能文件').set_input_files(path)
                content=library.get_by_label('选中文件内容');table=content.get_by_role('table',name='SKILL.md 元数据')
                def cell(key):return table.get_by_role('rowheader',name=key,exact=True).locator('..').get_by_role('cell')
                expect(cell('author')).to_have_text('第一版作者');expect(cell('tags').locator('li')).to_have_text(['video','image'])
                assert json.loads(cell('options').locator('pre').text_content())==dict(platform=['desktop','harmony'])
                expect(cell('count')).to_have_text('0');expect(cell('enabled')).to_have_text('false')
                expect(cell('literal')).to_have_text('<img src=x onerror=alert(1)> **literal**');expect(cell('literal').locator('img,strong')).to_have_count(0)
                for key in ['empty_text','empty_list','empty_object','empty_null','required_tools']:
                    expect(table.get_by_role('rowheader',name=key,exact=True)).to_have_count(0)
                skill=c.skill_request('list',dict(contractVersion=1,source='user',search='',after=None,limit=20))['items'][0]
                assert skill['source']=='user' and not skill['readOnly'] and skill['requiredTools']==[]
                old=c.skill_request('get',dict(contractVersion=1,skillId=skill['skillId'],version=1))
                assert old['document']['extraMetadata']['empty_list']==[] and old['document']['extraMetadata']['empty_text']==' '
                page.screenshot(path=f'.local/skill-extra-metadata/fields-{composition}.png')
                path.write_text(source('第二版作者'));library.get_by_role('button',name='更新上传',exact=True).click();library.get_by_label('上传技能文件').set_input_files(path)
                page.get_by_role('alertdialog',name='更新同名技能').get_by_role('button',name='确认更新').click();expect(cell('author')).to_have_text('第二版作者')
                assert c.skill_request('get',dict(contractVersion=1,skillId=skill['skillId'],version=1))==old
                current=c.skill_request('get',dict(contractVersion=1,skillId=skill['skillId'],version=2))
                assert current['skill']['fingerprint']!=skill['fingerprint']
                with page.expect_download() as saved:library.get_by_role('button',name='下载',exact=True).click()
                from opendirector_backend.modules.skills.importer import parse_import
                decoded=parse_import('download.zip',base64.b64encode(Path(saved.value.path()).read_bytes()).decode())
                assert decoded==current['document']
                page.reload();library=show(page);library.locator('.skill-card').click();content=library.get_by_label('选中文件内容');table=content.get_by_role('table',name='SKILL.md 元数据')
                expect(cell('author')).to_have_text('第二版作者')
                page.set_viewport_size(dict(width=390,height=900));assert content.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                library.get_by_role('button',name='用于对话',exact=True).click()
                expect(page.get_by_role('complementary',name='AI 助手').get_by_role('textbox',name='创作想法')).to_have_text('自定义元数据技能',timeout=15000)
                assert not errors,errors
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_update_preserves_existing_file_and_falls_back_when_resource_is_removed(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();c.enter_workspace();skill=register(c,document(resources=resources()));old=export(c,skill)
        def package(version,with_resource):
            path=tmp_path/f'update-{version}.zip'
            with ZipFile(path,'w',ZIP_DEFLATED) as z:
                z.writestr('SKILL.md',f'---\nname: 多文件技能\ndescription: 版本{version}描述\n---\n# 版本{version}正文')
                if with_resource:z.writestr('templates/shot.md',f'# 版本{version}模板\n\n新内容')
            return path
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);library=show(page);library.locator('.skill-card').click();nav=library.get_by_role('navigation',name='技能文件');content=library.get_by_label('选中文件内容')
                nav.get_by_role('button',name='templates/shot.md',exact=True).click()
                for version,with_resource in [(2,True),(3,False)]:
                    library.get_by_role('button',name='更新上传',exact=True).click();library.get_by_label('上传技能文件').set_input_files(package(version,with_resource))
                    page.get_by_role('alertdialog',name='更新同名技能').get_by_role('button',name='确认更新').click()
                    expect(content.get_by_role('heading',name=f'版本{version}'+('模板' if with_resource else '正文'))).to_be_visible(timeout=15000)
                    expect(nav.get_by_role('button',name='templates/shot.md' if with_resource else 'SKILL.md',exact=True)).to_have_attribute('aria-pressed','true')
                expect(nav.locator('button')).to_have_count(1);expect(content).not_to_contain_text('版本2')
                assert export(c,skill)==old
            finally:b.close()
    finally:host.stop()


def test_directory_and_file_scroll_independently_with_pinned_actions_and_narrow_layout(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();c.enter_workspace();register(c,document(instructions='# 长正文\n\n'+'正文内容\n\n'*200,resources=[dict(path=f'folder/file-{i:02d}.txt',content='文件内容') for i in range(32)]))
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);library=show(page);library.locator('.skill-card').click();nav=library.get_by_role('navigation',name='技能文件');content=library.get_by_label('选中文件内容')
                expect(content.get_by_role('heading',name='长正文')).to_be_visible()
                nav.evaluate('e=>e.scrollTop=200');held=nav.evaluate('e=>e.scrollTop');assert held>100
                content.evaluate('e=>e.scrollTop=300');assert content.evaluate('e=>e.scrollTop')>100 and nav.evaluate('e=>e.scrollTop')==held
                for width,height in [(900,650),(390,650)]:
                    page.set_viewport_size(dict(width=width,height=height))
                    for label in ['返回技能库','下载','用于对话']:expect(library.get_by_role('button',name=label,exact=True)).to_be_in_viewport()
                    assert library.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
                    assert content.bounding_box()['height']>60
                assert nav.bounding_box()['y']+nav.bounding_box()['height']<=content.bounding_box()['y']+1
                page.screenshot(path=f'.local/skill-library-layout/narrow-{composition}.png')
            finally:b.close()
    finally:host.stop()


def test_pagination_return_scroll_and_deleting_whole_skill_from_a_resource(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];before=c.snapshot(pid)
        for i in range(41):register(c,document(name=f'分页技能{i:02d}',instructions='入口正文',resources=[dict(path='folder/a.md',content='# 资源正文')]))
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);library=show(page);cards=library.locator('.skill-card');expect(cards).to_have_count(40)
                library.get_by_role('button',name='加载更多技能',exact=True).click();expect(cards).to_have_count(41)
                last=cards.last;last.scroll_into_view_if_needed();scroll=library.locator('.skill-list');held=scroll.evaluate('e=>e.scrollTop');assert held>100
                last.click();library.get_by_role('navigation',name='技能文件').get_by_role('button',name='folder/a.md',exact=True).click()
                expect(library.get_by_role('heading',name='资源正文')).to_be_visible()
                library.get_by_role('button',name='返回技能库').click();expect(cards).to_have_count(41)
                assert abs(scroll.evaluate('e=>e.scrollTop')-held)<2
                cards.last.click();library.get_by_role('navigation',name='技能文件').get_by_role('button',name='folder/a.md',exact=True).click()
                library.get_by_role('button',name='删除技能',exact=True).click()
                page.get_by_role('alertdialog',name='删除技能',exact=True).get_by_role('button',name='确认删除',exact=True).click()
                expect(cards).to_have_count(40,timeout=15000)
                assert c.skill_request('list',dict(contractVersion=1,search='分页技能',source='user',after=None,limit=100))['total']==40
                assert c.snapshot(pid)==before
            finally:b.close()
    finally:host.stop()

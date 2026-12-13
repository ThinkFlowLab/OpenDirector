"""Built UI roundtrip, including a lost submission receipt, on both hosts."""
from pathlib import Path
from playwright.sync_api import expect
from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_node_content import settle
from .test_motion_editor import setup,open_editor


def menu(page,name):
 page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_role('menuitem',name=name,exact=True).click()


def test_project_menu_exports_and_imports_an_editable_independent_copy(app,tmp_path):
 h=app;page=h['page'];nid=setup(h);pid=h['pid'];before=h['client'].snapshot(pid)
 # A response lost after acceptance must recover the same accepted operation.
 operations=[];expected_filename='OpenDirector 宣传片.opendirector'
 def lost(route):
  assert route.request.post_data_json['filename']==expected_filename
  operations.append(route.request.post_data_json['operationId']);route.fetch();route.fulfill(status=503,body='lost receipt')
 page.route('**/api/v1/project-archives/export',lost)
 menu(page,'导出项目');dialog=page.get_by_role('dialog',name='导出项目',exact=True)
 expect(dialog.get_by_role('checkbox')).not_to_be_checked()
 filename=dialog.get_by_role('textbox',name='导出文件名',exact=True)
 expect(filename).to_have_value(before['project']['name'])
 filename.fill('CON');expect(dialog.get_by_role('button',name='开始导出',exact=True)).to_be_disabled()
 filename.fill('片名/错误');expect(dialog.get_by_role('button',name='开始导出',exact=True)).to_be_disabled()
 filename.fill('OpenDirector 宣传片.OPENDIRECTOR');expect(filename).to_have_value('OpenDirector 宣传片')
 page.screenshot(path=str(tmp_path/'project-archive-export-filename.png'))
 expect(dialog.get_by_role('button',name='关闭',exact=True)).to_have_count(0)
 downloads=[];page.on('download',lambda d:downloads.append(d))
 with page.expect_download(timeout=45000) as download:dialog.get_by_role('button',name='开始导出',exact=True).click()
 expect(dialog).to_have_count(0);assert len(operations)==1
 assert download.value.suggested_filename==expected_filename
 target=tmp_path/'portable.opendirector';download.value.save_as(target);assert target.stat().st_size>1000
 with page.expect_download() as repeated:page.get_by_role('button',name='重新保存',exact=True).click()
 assert repeated.value.suggested_filename==expected_filename
 repeated_path=tmp_path/'repeated.opendirector';repeated.value.save_as(repeated_path);assert repeated_path.read_bytes()==target.read_bytes()
 assert len(operations)==1
 # Completed recovery must offer explicit saving, never automatically download again.
 page.reload();settle(page);expect(page.get_by_role('button',name='重新保存',exact=True)).to_be_visible(timeout=15000)
 page.wait_for_timeout(1200);assert len(downloads)==2
 # A failed download is retried from the same completed archive, without re-exporting.
 def unavailable(route):
  if route.request.method=='HEAD':route.fulfill(status=503)
  else:route.continue_()
 page.route('**/api/v1/project-archives/tasks/*/download',unavailable)
 page.get_by_role('button',name='重新保存',exact=True).click()
 expect(page.get_by_role('alert').filter(has_text='工程包暂不可用或已过期')).to_be_visible()
 assert len(downloads)==2 and len(operations)==1
 page.unroute('**/api/v1/project-archives/tasks/*/download',unavailable)
 with page.expect_download() as retry:page.get_by_role('button',name='重新保存',exact=True).click()
 assert retry.value.suggested_filename==expected_filename
 retry_path=tmp_path/'retried.opendirector';retry.value.save_as(retry_path);assert retry_path.read_bytes()==target.read_bytes()
 assert len(operations)==1
 page.unroute('**/api/v1/project-archives/export',lost)
 menu(page,'导入项目');dialog=page.get_by_role('dialog',name='导入项目',exact=True)
 expect(dialog.get_by_role('button',name='关闭',exact=True)).to_have_count(0)
 expect(dialog.locator('input[type=file]')).to_be_hidden()
 expect(dialog).not_to_contain_text('未选择任何文件')
 choose=dialog.get_by_role('button',name='选择文件',exact=True)
 assert choose.evaluate('el=>el.parentElement.classList.contains("dialog-footer")')
 style=choose.evaluate('el=>({border:getComputedStyle(el).borderTopWidth,radius:getComputedStyle(el).borderRadius})')
 assert style==dict(border='0px',radius='8px')
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files(dict(name='fake.opendirector',mimeType='application/zip',buffer=b'not OpenDirector'))
 expect(dialog.get_by_role('alert')).to_contain_text('不是有效的 OpenDirector')
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files(target)
 expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_be_visible(timeout=45000)
 # Cancelling selection preserves the preview, and choosing the same file works again.
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files([])
 expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_value(h['client'].snapshot(pid)['project']['name'])
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files(target)
 expect(dialog.get_by_role('button',name='导入为新项目',exact=True)).to_be_enabled(timeout=15000)
 page.screenshot(path=str(tmp_path/'project-archive-import-preview.png'))
 for close_with in ['button','Escape']:
  dialog.get_by_role('textbox',name='新项目名称',exact=True).fill('关闭时应清空的名称')
  if close_with=='button':dialog.get_by_role('button',name='关闭导入项目',exact=True).click()
  else:page.keyboard.press('Escape')
  expect(dialog).to_have_count(0);menu(page,'导入项目')
  expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_count(0)
  expect(dialog.get_by_role('button',name='导入为新项目',exact=True)).to_be_disabled()
  assert dialog.locator('input[type=file]').evaluate('el=>el.files.length')==0
  with page.expect_file_chooser() as picker:choose.click()
  picker.value.set_files(target)
  expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_be_visible(timeout=15000)
 dialog.get_by_role('textbox',name='新项目名称',exact=True).fill('归档浏览器副本')
 dialog.get_by_role('button',name='导入为新项目',exact=True).click()
 expect(dialog.get_by_role('button',name='打开项目',exact=True)).to_be_visible(timeout=45000)
 expect(dialog.get_by_role('button',name='开始新操作',exact=True)).to_have_count(0)
 expect(dialog.locator('.dialog-footer button')).to_have_count(1)
 # Closing a finished import must not force reopening it before another import.
 dialog.get_by_role('button',name='关闭导入项目',exact=True).click();menu(page,'导入项目')
 expect(dialog.get_by_role('button',name='选择文件',exact=True)).to_be_enabled()
 expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_count(0)
 dialog.get_by_role('button',name='关闭导入项目',exact=True).click()
 page.get_by_role('button',name='打开项目',exact=True).click()
 expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('归档浏览器副本',timeout=20000)
 settle(page);assert h['client'].snapshot(pid)==before
 editor=open_editor(h,nid);expect(editor.locator('.motion-track-row')).not_to_have_count(0)
 editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();page.reload();settle(page)
 expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('归档浏览器副本')
 assert h['requests']==[] and h['errors']==[]
 page.screenshot(path=str(tmp_path/'project-archive-imported.png'))


def test_export_background_survives_panel_close_escape_and_project_switch(app,tmp_path):
 h=app;page=h['page'];setup(h);hold={'value':True};operations=[];cancellations=[]
 def submit(route):
  operations.append(route.request.post_data_json);route.continue_()
 def progress(route):
  response=route.fetch();value=response.json()
  if hold['value'] and response.status==200:value.update(status='running',phase='packing',progress=.4)
  route.fulfill(response=response,json=value)
 page.route('**/api/v1/project-archives/export',submit)
 page.route('**/api/v1/project-archives/tasks/*',progress)
 page.on('request',lambda request:cancellations.append(request.url) if request.url.endswith('/project-archives/cancel') else None)
 menu(page,'导出项目');dialog=page.get_by_role('dialog',name='导出项目',exact=True)
 dialog.get_by_role('button',name='开始导出',exact=True).click()
 expect(dialog.get_by_role('button',name='取消导出',exact=True)).to_be_enabled(timeout=15000)
 expect(dialog.get_by_role('button',name='关闭',exact=True)).to_have_count(0)
 style=dialog.get_by_role('button',name='取消导出',exact=True).evaluate('el=>({border:getComputedStyle(el).borderTopWidth,radius:getComputedStyle(el).borderRadius})')
 assert style==dict(border='0px',radius='8px')
 page.screenshot(path=str(tmp_path/'archive-export-progress.png'))
 dialog.get_by_role('button',name='关闭导出项目',exact=True).click();expect(dialog).to_have_count(0)
 expect(page.get_by_role('status').filter(has_text='项目正在后台导出。')).to_be_visible()
 page.get_by_role('button',name='查看进度',exact=True).click();expect(dialog).to_be_visible()
 page.keyboard.press('Escape');expect(dialog).to_have_count(0);assert not cancellations
 # This remounts the project-specific generation provider, but keeps archive observation alive.
 menu(page,'新建项目');settle(page)
 expect(page.get_by_test_id('canvas-node-'+h['client'].snapshot(h['pid'])['nodes'][0]['id'])).to_have_count(0)
 with page.expect_download(timeout=30000) as completed:hold['value']=False
 completed.value.save_as(tmp_path/'background.opendirector')
 expect(page.get_by_role('button',name='重新保存',exact=True)).to_be_visible()
 assert len(operations)==1 and operations[0]['projectId']==h['pid'] and not cancellations
 assert h['errors']==[]


def test_confirmed_cancel_does_not_download_and_refresh_waits_for_manual_save(app):
 from uuid import uuid4
 h=app;page=h['page'];uid=str(uuid4());downloads=[];calls=[]
 task=dict(contractVersion=1,operationId=uid,kind='export',status='running',phase='packing',progress=.3,error=None,errorCode=None,projectId=h['pid'],filename=None,sizeBytes=None)
 def submit(route):
  task['operationId']=route.request.post_data_json['operationId'];calls.append(task['operationId']);route.fulfill(status=202,json=task)
 def progress(route):route.fulfill(json=task)
 def cancel(route):
  assert route.request.post_data_json['operationId']==task['operationId'];task.update(status='cancelled',phase='cancelled');route.fulfill(json=task)
 page.route('**/api/v1/project-archives/export',submit);page.route('**/api/v1/project-archives/tasks/*',progress);page.route('**/api/v1/project-archives/cancel',cancel)
 page.on('download',lambda d:downloads.append(d))
 menu(page,'导出项目');dialog=page.get_by_role('dialog',name='导出项目',exact=True);dialog.get_by_role('button',name='开始导出',exact=True).click()
 expect(dialog.get_by_role('button',name='取消导出',exact=True)).to_be_enabled(timeout=15000);dialog.get_by_role('button',name='取消导出',exact=True).click()
 expect(page.get_by_role('status').filter(has_text='项目导出已取消。')).to_be_visible();page.wait_for_timeout(1100)
 assert downloads==[] and len(calls)==1
 # Restore an in-flight original request. A completion after reload is also explicit-save only.
 task.update(status='running',phase='packing');page.reload();settle(page)
 expect(page.get_by_role('status').filter(has_text='可查看上次的项目归档操作。')).to_be_visible(timeout=15000)
 task.update(status='succeeded',phase='complete',progress=1,filename='project.opendirector',sizeBytes=100)
 expect(page.get_by_role('button',name='重新保存',exact=True)).to_be_visible(timeout=15000)
 page.wait_for_timeout(1000);assert downloads==[] and len(calls)==1 and h['errors']==[]


def test_closing_import_clears_an_inflight_file_and_keeps_the_next_selection(app):
 h=app;page=h['page'];pending=[]
 def upload(route):pending.append(route)
 def preview(route,title):
  return dict(contractVersion=1,uploadId=route.request.url.rsplit('/',1)[-1],name=title,sourceProjectId=h['pid'],nodeCount=0,assetCount=0,totalBytes=100,includesAssistant=False,warnings=[])
 page.route('**/api/v1/project-archives/uploads/*',upload)
 menu(page,'导入项目');dialog=page.get_by_role('dialog',name='导入项目',exact=True);choose=dialog.get_by_role('button',name='选择文件',exact=True)
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files(dict(name='old.opendirector',mimeType='application/zip',buffer=b'controlled old upload'))
 expect(dialog.get_by_role('status')).to_have_text('上传并校验工程包…');assert len(pending)==1
 dialog.get_by_role('button',name='关闭导入项目',exact=True).click();menu(page,'导入项目')
 expect(choose).to_be_enabled();expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_count(0)
 with page.expect_file_chooser() as picker:choose.click()
 picker.value.set_files(dict(name='new.opendirector',mimeType='application/zip',buffer=b'controlled new upload'))
 expect(choose).to_be_disabled();assert len(pending)==2
 # A late response for the abandoned request cannot reintroduce its preview
 # or make controls ready while the replacement is still being checked.
 pending[0].fulfill(json=preview(pending[0],'旧文件预览'))
 page.wait_for_timeout(200);expect(choose).to_be_disabled();expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_count(0)
 pending[1].fulfill(json=preview(pending[1],'新文件预览'))
 expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_value('新文件预览')
 expect(dialog.get_by_role('button',name='导入为新项目',exact=True)).to_be_enabled()
 page.keyboard.press('Escape');menu(page,'导入项目')
 expect(dialog.get_by_role('textbox',name='新项目名称',exact=True)).to_have_count(0)
 expect(dialog.get_by_role('button',name='导入为新项目',exact=True)).to_be_disabled()
 assert h['errors']==[]

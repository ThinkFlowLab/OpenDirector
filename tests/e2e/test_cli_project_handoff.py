import json
from pathlib import Path
import subprocess
import sys

from playwright.sync_api import expect,sync_playwright

from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]
CLI=str(Path(sys.executable).parent/'opendirector')


def invoke(*arguments,code=0):
    for _ in range(5):
        result=subprocess.run([CLI,*arguments],capture_output=True,text=True,timeout=20)
        if result.returncode==3 and not result.stdout:
            error=json.loads(result.stderr)
            if error['code']=='PROJECT_BUSY':
                arguments=('command','retry','--file',error['requestFile']);continue
        assert result.returncode==code,(arguments,result.stdout,result.stderr)
        return json.loads(result.stdout)
    raise AssertionError('Host did not release lifecycle admission')


def test_actual_cli_and_web_manage_one_project_without_frontend_specific_writes():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    errors=[]
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':900})
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
                name=page.get_by_role('button',name='重命名画布',exact=True)
                expect(name).to_have_text('未命名画布')
                initial=invoke('project','list')['projectId']
                created=invoke('project','create','--name','CLI 创建画布');identity=created['projectId']
                expect(name).to_have_text('未命名画布')
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitemradio',name='CLI 创建画布',exact=True).click()
                expect(name).to_have_text('CLI 创建画布')
                invoke('project','rename',identity,'--name','CLI 修改名称','--expected-revision','1')
                expect(name).to_have_text('CLI 修改名称')
                name.click();editor=page.get_by_role('textbox',name='画布名称',exact=True)
                editor.fill('网页继续编辑');editor.press('Enter');expect(name).to_have_text('网页继续编辑')
                snapshot=invoke('project','show',identity)
                assert snapshot['project']['name']=='网页继续编辑' and snapshot['project']['revision']==3
                refused=invoke('project','rename',identity,'--name','过时写入','--expected-revision','2',code=3)
                assert refused['error']['code']=='VERSION_CONFLICT';expect(name).to_have_text('网页继续编辑')
                invoke('project','trash',initial,'--expected-revision','1');expect(name).to_have_text('网页继续编辑')
                entry=invoke('recycle','list')['items'][0]
                invoke('recycle','restore',entry['trashId'],'--project',initial,'--expected-revision','2')
                expect(name).to_have_text('网页继续编辑')
                invoke('project','trash',identity,'--expected-revision','3')
                expect(name).to_have_text('未命名画布')
                invoke('project','trash',initial,'--expected-revision','3')
                info=invoke('project','list');replacement=info['projectId']
                assert replacement not in {initial,identity} and len(info['projects'])==1
                page.get_by_role('button',name='画布菜单',exact=True).click()
                current=page.get_by_role('menuitemradio',name='未命名画布',exact=True)
                expect(current).to_have_attribute('aria-checked','true')
                expect(current).to_have_attribute('title','未命名画布\n'+replacement)
                assert not errors
                output=ROOT/'.local/m1-08';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'cli-web-handoff.png'))
            finally:browser.close()
    finally:host.stop(timeout=20)

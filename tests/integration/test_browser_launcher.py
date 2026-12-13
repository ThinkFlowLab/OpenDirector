import base64
import re
import subprocess

import pytest

from opendirector_contracts import ContractError
from opendirector_connection import launcher,control
from opendirector_connection.launcher import LinuxHostLauncher
from opendirector_connection.control import HostControl
from opendirector_local.platform import LinuxHostPlatform

URL='http://127.0.0.1:40401/bootstrap#code='+'a'*43


def wsl(monkeypatch):monkeypatch.setenv('WSL_DISTRO_NAME','Ubuntu')


def native(monkeypatch):
    monkeypatch.delenv('WSL_DISTRO_NAME',raising=False)
    monkeypatch.delenv('WSL_INTEROP',raising=False)
    monkeypatch.setattr(launcher.platform,'release',lambda:'6.6-linux')


def test_wsl_uses_encoded_powershell_url_as_data(monkeypatch):
    wsl(monkeypatch)
    monkeypatch.setattr(launcher.shutil,'which',lambda name:'/windows/powershell.exe' if name=='powershell.exe' else None)
    calls=[]
    def run(arguments,**options):
        calls.append(arguments)
        assert options['stderr']==subprocess.DEVNULL and not options.get('shell')
        return subprocess.CompletedProcess(arguments,0)
    monkeypatch.setattr(launcher.subprocess,'run',run)
    LinuxHostLauncher().open_browser(URL)
    assert len(calls)==1 and calls[0][0]=='/windows/powershell.exe'
    script=base64.b64decode(calls[0][-1]).decode('utf-16le')
    data=re.search(r"FromBase64String\('([^']+)'\)",script)[1]
    assert base64.b64decode(data).decode()==URL
    assert '-ErrorAction Stop' in script and '-EncodedCommand' in calls[0]


@pytest.mark.parametrize('viewer_success',[True,False])
def test_wsl_prefers_wslview_then_falls_back_to_powershell(monkeypatch,viewer_success):
    wsl(monkeypatch)
    monkeypatch.setattr(launcher.shutil,'which',lambda name:'/bin/'+name if name in {'wslview','powershell.exe'} else None)
    calls=[]
    def run(arguments,**_options):
        calls.append(arguments)
        return subprocess.CompletedProcess(arguments,0 if viewer_success or arguments[0].endswith('powershell.exe') else 1)
    monkeypatch.setattr(launcher.subprocess,'run',run)
    LinuxHostLauncher().open_browser(URL)
    assert calls[0]==['/bin/wslview',URL]
    assert len(calls)==(1 if viewer_success else 2)


def test_wsl_without_a_working_bridge_reports_failure_without_gio(monkeypatch):
    wsl(monkeypatch)
    monkeypatch.setattr(launcher.shutil,'which',lambda name:'/bin/gio' if name=='gio' else None)
    monkeypatch.setattr(launcher.webbrowser,'open',lambda *_a,**_k:pytest.fail('WSL must not use the unsupported Linux desktop fallback'))
    with pytest.raises(ContractError,match='BROWSER_OPEN_FAILED'):LinuxHostLauncher().open_browser(URL)


def test_native_linux_checks_desktop_helper_exit_status(monkeypatch):
    native(monkeypatch)
    monkeypatch.setattr(launcher.shutil,'which',lambda name:'/bin/gio' if name=='gio' else None)
    calls=[]
    def run(arguments,**_options):
        calls.append(arguments);return subprocess.CompletedProcess(arguments,1)
    monkeypatch.setattr(launcher.subprocess,'run',run)
    with pytest.raises(ContractError,match='BROWSER_OPEN_FAILED'):LinuxHostLauncher().open_browser(URL)
    assert calls==[['/bin/gio','open',URL]]


@pytest.mark.parametrize('url',['https://example.com','file:///tmp/test','http://127.0.0.1:1/bootstrap#code=x'])
def test_browser_launcher_rejects_unexpected_targets(url):
    with pytest.raises(ContractError,match='INVALID_BROWSER_URL'):LinuxHostLauncher().open_browser(url)


def test_manual_link_and_failed_browser_preserve_ready_host(monkeypatch):
    class BrokenLauncher:
        def open_browser(self,_url):raise ContractError('BROWSER_OPEN_FAILED','unavailable')
    host=HostControl(launcher=BrokenLauncher())
    monkeypatch.setattr(host,'start',lambda **_options:{'state':'ready','instanceId':'test','reused':True})
    monkeypatch.setattr(control,'discover',lambda _paths:{'url':'http://127.0.0.1:40401'})
    links=iter([URL,URL.replace('a'*43,'b'*43),URL.replace('a'*43,'c'*43)])
    monkeypatch.setattr(control,'request_json',lambda *_args:{'url':next(links)})
    failed=host.launch()
    assert failed['state']=='ready' and failed['browserOpened'] is False
    assert failed['openUrl'].endswith('b'*43) and failed['browserError']=='BROWSER_OPEN_FAILED'
    manual=host.launch(print_url=True)
    assert manual['openUrl'].endswith('c'*43) and 'browserError' not in manual


def test_foreground_host_uses_the_same_browser_adapter(monkeypatch):
    opened=[]
    monkeypatch.setattr(LinuxHostLauncher,'open_browser',lambda _self,url:opened.append(url))
    LinuxHostPlatform().open_browser(URL)
    assert opened==[URL]

from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
from threading import Thread
from urllib.request import Request,urlopen
from uuid import uuid4

import pytest

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover

CLI=[sys.executable,'-m','opendirector_cli']


def run(*arguments,code=0,input=None):
    result=subprocess.run([*CLI,*arguments],input=input,capture_output=True,text=True,timeout=20)
    assert result.returncode==code,(arguments,result.stdout,result.stderr)
    if code==0:assert not result.stderr,result.stderr
    return result,json.loads(result.stdout) if result.stdout else None


@pytest.fixture
def host():
    control=HostControl();control.start(timeout=25)
    try:yield control
    finally:control.stop(timeout=20)


def test_project_commands_share_receipts_versions_recycle_and_selection(host):
    _,listing=run('project','list');assert listing['projects']==[]
    operation=str(uuid4())
    _,created=run('project','create','--name','命令行画布','--operation-id',operation)
    identity=created['projectId']
    _,replayed=run('project','create','--name','命令行画布','--operation-id',operation)
    assert replayed==created
    changed,_=run('project','create','--name','其他内容','--operation-id',operation,code=3)
    assert json.loads(changed.stderr)['code']=='OPERATION_ID_REUSED'
    _,snapshot=run('project','show',identity);assert snapshot['project']['name']=='命令行画布'
    _,renamed=run('project','rename',identity,'--name','最新名称','--expected-revision','1')
    stale,refused=run('project','rename',identity,'--name','旧版本','--expected-revision','1',code=3)
    assert refused['outcome']=='rejected' and refused['error']['code']=='VERSION_CONFLICT'
    _,queried=run('operation','get',renamed['operationId']);assert queried['receipt']==renamed
    _,changes=run('project','changes',identity,'--after','0');assert changes['cursor']==2
    _,batch=run('project','watch',identity,'--after','0','--count','1');assert batch['cursor']==2
    _,check=run('project','delete-check',identity);assert check['allowed']
    _,removed=run('project','trash',identity,'--expected-revision','2')
    assert removed['outcome']=='applied'
    _,trash=run('recycle','list');entry=trash['items'][0];assert entry['project']['id']==identity
    unavailable,_=run('project','show',identity,code=3);assert json.loads(unavailable.stderr)['code']=='PROJECT_TRASHED'
    selected=LocalClient().workspace()['projectId'];assert selected!=identity
    _,restored=run('recycle','restore',entry['trashId'],'--project',identity,'--expected-revision','3')
    assert restored['outcome']=='applied' and LocalClient().workspace()['projectId']==selected
    _,snapshot=run('project','snapshot',identity);assert snapshot['project']['revision']==4
    _,receipt=run('command','retry','--file',json.loads(stale.stderr)['requestFile'],code=3)
    assert receipt==refused
    _,local=run('operation','list');assert len(local['requests'])==5 and not local['issues']
    _,listing=run('project','list');assert len(listing['projects'])==2


def test_generic_json_stdin_and_same_request_file_work_after_host_restart(host,tmp_path):
    request={'contractVersion':1,'projectId':None,'operationId':str(uuid4()),'command':'project.create',
        'expectedVersions':[],'payload':{'name':'JSON\n画布'}}
    _,created=run('command','submit','--file','-',input=json.dumps(request))
    _,saved=run('operation','list');path=Path(saved['requests'][0]['requestFile'])
    assert json.loads(path.read_text())==request
    assert all(word not in path.read_text() for word in ['token','http://'])
    old_url=discover()['url'];host.stop(timeout=20);host.start(timeout=25)
    assert discover()['url']!=old_url
    _,queried=run('operation','get',request['operationId']);assert queried['receipt']==created
    _,replayed=run('command','retry','--file',str(path));assert replayed==created
    assert len(LocalClient().workspace()['projects'])==1


@pytest.mark.parametrize('failure',['disconnect','malformed','wrong_identity'])
def test_lost_submission_keeps_original_envelope_and_reconciles_in_another_cli_process(host,failure):
    record=discover();upstream=record['url'];seen=[]
    class Relay(BaseHTTPRequestHandler):
        def log_message(self,*_args):pass
        def do_POST(self):
            body=self.rfile.read(int(self.headers['Content-Length']))
            with urlopen(Request(upstream+self.path,data=body,headers={'Content-Type':'application/json',
                'Authorization':'Bearer '+record['token']}),timeout=8) as response:payload=response.read()
            if self.path.endswith('/commands'):
                seen.append(json.loads(body))
                if failure=='disconnect':
                    self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                if failure=='malformed':payload=b'{bad'
                else:
                    value=json.loads(payload);value['operationId']=str(uuid4());payload=json.dumps(value).encode()
            self.send_response(200);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    relay=ThreadingHTTPServer(('127.0.0.1',0),Relay);worker=Thread(target=relay.serve_forever,daemon=True);worker.start()
    try:
        result,_=run('--url',f'http://127.0.0.1:{relay.server_port}','project','create','--name','未知响应',code=5)
        error=json.loads(result.stderr);assert error['code']=='RECEIPT_UNKNOWN'
        assert len(seen)==1
        path=Path(error['requestFile']);assert json.loads(path.read_text())==seen[0]
        _,queried=run('operation','get',error['operationId']);assert queried['status']=='found'
        _,replayed=run('command','retry','--file',str(path));assert replayed==queried['receipt']
        assert len(LocalClient().workspace()['projects'])==1 and len(seen)==1
    finally:relay.shutdown();relay.server_close();worker.join(timeout=5)


@pytest.mark.parametrize('phase',['before_send','after_commit'])
def test_process_exit_does_not_lose_the_original_operation(host,phase):
    identity=str(uuid4())
    code='''
import os,sys
from opendirector_cli import console
Original=console.LocalClient
class Crash(Original):
    def submit(self,request):
        if sys.argv[1]=='before_send':os._exit(81)
        super().submit(request);os._exit(82)
console.LocalClient=Crash
console.main(['project','create','--name','进程中断','--operation-id',sys.argv[2]])
'''
    result=subprocess.run([sys.executable,'-c',code,phase,identity],capture_output=True,text=True,timeout=20)
    assert result.returncode==(81 if phase=='before_send' else 82)
    _,listing=run('operation','list');entry=listing['requests'][0]
    assert entry['operationId']==identity
    query,queried=run('operation','get',identity,code=5 if phase=='before_send' else 0)
    assert queried['status']==('not_found' if phase=='before_send' else 'found')
    _,retried=run('command','retry','--file',entry['requestFile'])
    assert retried['outcome']=='applied' and len(LocalClient().workspace()['projects'])==1
    if phase=='after_commit':assert retried==queried['receipt']


def line(process):
    assert select.select([process.stdout],[],[],15)[0], 'Timed out waiting for CLI JSON stream'
    return json.loads(process.stdout.readline())


def test_watcher_resumes_after_host_restart_and_interrupt_does_not_stop_host(host):
    _,created=run('project','create','--name','观察画布');identity=created['projectId']
    watcher=subprocess.Popen([*CLI,'project','watch',identity,'--after','1','--count','3'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        assert line(watcher)['cursor']==1
        run('project','rename',identity,'--name','观察更新','--expected-revision','1')
        assert line(watcher)['cursor']==2
        host.stop(timeout=20);host.start(timeout=25)
        resumed=line(watcher);assert resumed['after']==2 and resumed['cursor']==2 and not resumed['changes']
        assert watcher.wait(timeout=10)==0
        assert all(json.loads(item)['status']=='reconnecting' for item in watcher.stderr.read().splitlines())
    finally:
        if watcher.poll() is None:watcher.kill();watcher.wait(timeout=5)
        watcher.stdout.close();watcher.stderr.close()
    watcher=subprocess.Popen([*CLI,'project','watch',identity],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        assert line(watcher)['cursor']==2
        watcher.send_signal(signal.SIGINT);assert watcher.wait(timeout=10)==130
        assert json.loads(watcher.stderr.read())['code']=='INTERRUPTED'
        assert host.status()['state']=='ready' and LocalClient().snapshot(identity)['project']['revision']==2
    finally:
        if watcher.poll() is None:watcher.kill();watcher.wait(timeout=5)
        watcher.stdout.close();watcher.stderr.close()

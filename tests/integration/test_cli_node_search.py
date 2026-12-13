import json
import subprocess
import sys
from uuid import uuid4
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl


def test_cli_node_search_is_public_read_only_and_survives_restart():
    host=HostControl();host.start(timeout=30)
    try:
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId']
        out=client.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.create','expectedVersions':[],
            'payload':{'kind':'text','title':'CLI 搜索节点','position':{'x':0,'y':0}}})
        nid=out['location']['nodeId'];before=client.snapshot(pid)
        def run(payload):
            result=subprocess.run([sys.executable,'-m','opendirector_cli','query','--file','-'],input=json.dumps({'contractVersion':1,'projectId':pid,'query':'node.search','payload':payload}),text=True,capture_output=True,timeout=30)
            assert result.returncode==0,(result.stdout,result.stderr);return json.loads(result.stdout)
        value=run({'search':'cli','kind':'text'})
        assert value['total']==1 and value['counts']=={'text':1} and value['items'][0]['node']['id']==nid and value['items'][0]['asset'] is None
        assert client.snapshot(pid)==before
        host.stop(timeout=20);host.start(timeout=30)
        assert run({})['items']==value['items'] and LocalClient().snapshot(pid)==before
    finally:host.stop(timeout=20)

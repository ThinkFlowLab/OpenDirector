"""Open graph references use the same durable public commands through the real CLI."""
import json
from .test_task_closure import TaskHost,cli,envelope,query


def test_cli_cross_kind_candidates_add_replay_and_host_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        nodes={kind:client.submit(envelope(pid,'node.create',{'kind':kind,'position':{'x':0,'y':0}}))['location']['nodeId']
               for kind in ['image','video','audio']}
        for kind in ['video','audio']:
            path=tmp_path/(kind+'.json')
            candidates={'contractVersion':1,'projectId':pid,'query':'reference.candidates',
                'payload':{'anchorNodeId':nodes['image'],'direction':'upstream','prospectiveKind':kind,'candidateNodeIds':[nodes[kind]]}}
            path.write_text(json.dumps(candidates))
            result=cli('query','--file',str(path))
            assert result['typeCandidates'][0]['allowed'] and result['nodeCandidates'][0]['allowed']
            base=query(client,pid,'generation.get',nodeId=nodes['image'])
            command=envelope(pid,'reference.add',{'sourceNodeId':nodes[kind],'targetNodeId':nodes['image'],'role':'reference'},base['expectedVersions'])
            path.write_text(json.dumps(command));receipt=cli('command','submit','--file',str(path))
            assert receipt['outcome']=='applied' and cli('command','submit','--file',str(path))==receipt
        before=client.snapshot(pid)
        assert len(before['references'])==2 and not before['jobs']
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        assert client.snapshot(pid)==before and not (host.directory/'requests.jsonl').exists()
    finally:host.stop()

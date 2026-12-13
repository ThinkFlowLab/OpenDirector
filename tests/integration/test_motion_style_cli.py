"""CLI uses the same annotated directory and persisted style parameter as the UI."""
import json
from .test_task_closure import TaskHost,cli,envelope,query
from .test_text_generation_transport import configure


def test_cli_saves_style_and_replays_the_original_operation(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];model=configure(c)
        made=c.submit(envelope(pid,'node.create',dict(kind='motion',position=dict(x=100,y=100))))
        nid=made['location']['nodeId'];directory=query(c,pid,'generation.catalog',nodeId=nid)
        cap=next(m for m in directory['items'] if m['modelConfigId']==model['id'])['capabilities'][0]
        assert len(cap['parameterSchema']['properties']['visualStyle']['oneOf'])==8
        base=query(c,pid,'generation.get',nodeId=nid)
        command=envelope(pid,'generation.save',dict(nodeId=nid,specId=base['spec']['id'],
            promptParts=[dict(type='text',text='介绍 OpenDirector')],
            modelBinding=dict(modelConfigId=model['id'],modelId=model['modelName'],capabilityKey=cap['key']),
            parameterSchemaKey=cap['parameterSchemaKey'],parameters={**cap['defaults'],'visualStyle':'storybook'}),base['expectedVersions'])
        path=tmp_path/'save-style.json';path.write_text(json.dumps(command))
        result=cli('command','submit','--file',str(path))
        assert result['outcome']=='applied'
        assert query(c,pid,'generation.get',nodeId=nid)['spec']['parameters']['visualStyle']=='storybook'
        assert cli('command','submit','--file',str(path))==result
        assert not c.snapshot(pid)['jobs'] and not c.snapshot(pid)['resultVersions']
    finally:host.stop()

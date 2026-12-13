"""7A: motion tool scope, bounded contracts and unchanged manual-download boundary."""
import pytest
from opendirector_contracts import ContractError
from .test_agent_tools import h,start,invoke

TOOLS='urn:opendirector:contracts:v1:assistant-tools#/$defs/'


def test_motion_creation_and_catalog_are_explicit_capabilities(h):
    catalog=h['bridge'].registry.describe();tools={v['name']:v for v in catalog['tools']}
    for name in ['node_create','generation_catalog']:
        assert 'motion' in tools[name]['inputSchema']['properties']['kind']['enum']
    assert tools['motion_get']['mode']==tools['motion_plan']['mode']=='read'
    assert all(tools[n]['mode']=='write' for n in ['motion_edit','motion_render','motion_extract_frame'])
    start(h);made=invoke(h,'node_create',dict(kind='motion',title='助手动效'))
    assert made['status']=='succeeded',made
    assert h['r'].projects.read(h['pid'])['nodes'][0]['kind']=='motion'


@pytest.mark.parametrize('name,args',[
 ('motion_edit',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002',operation=dict(key='publish'))),
 ('motion_render',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002')),
 ('motion_extract_frame',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002')),
])
def test_readonly_agent_cannot_dispatch_motion_writes(h,name,args):
    start(h,mode='read');before=h['r'].projects.read(h['pid'])
    out=invoke(h,name,args)
    assert out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_SCOPE',out
    assert h['r'].projects.read(h['pid'])==before


@pytest.mark.parametrize('name,args',[
 ('motion_plan',dict(nodeId='00000000-0000-4000-8000-000000000001',delivery='download')),
 ('motion_plan',dict(nodeId='00000000-0000-4000-8000-000000000001',delivery='image_node',frames=['first']*6)),
 ('motion_render',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002',delivery='download')),
 ('motion_render',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002',path='/tmp/hidden.mp4')),
 ('motion_edit',dict(nodeId='00000000-0000-4000-8000-000000000001',basisRef='00000000-0000-4000-8000-000000000002',operation=dict(key='save',bundle={}))),
])
def test_unexposed_download_and_unbounded_content_are_rejected_before_dispatch(h,name,args):
    start(h);before=h['r'].projects.read(h['pid'])
    out=invoke(h,name,args)
    assert out['status']=='rejected',out
    assert h['r'].projects.read(h['pid'])==before

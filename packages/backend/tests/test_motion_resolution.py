"""One size contract from authoring parameters through frozen frame delivery."""
from io import BytesIO
import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.parameters import dimensions,rules,estimate
from opendirector_backend.modules.motion.generation_contract import configuration,validate_configuration
from .test_motion import runtime,new_node,edit,query,sample
from .test_motion_stage4_admission import enabled,request
from .test_motion_stage4_frames import desktop,Context


@pytest.mark.parametrize('ratio,resolution,size',[
    ('16:9','720p',(1280,720)),('9:16','720p',(720,1280)),('1:1','720p',(960,960)),
    ('16:9','1080p',(1920,1080)),('9:16','1080p',(1080,1920)),('1:1','1080p',(1440,1440)),
    ('16:9','2K',(2560,1440)),('9:16','2K',(1440,2560)),('1:1','2K',(1920,1920)),
])
def test_resolution_has_one_geometry_for_schema_defaults_preview_and_generation(ratio,resolution,size):
    parameters=dict(ratio=ratio,resolution=resolution,duration=8)
    config=configuration(parameters,working_document={'id':'00000000-0000-4000-8000-000000000001','revision':1},font_fingerprint='sha256:'+'a'*64)
    validate_configuration(config,parameters)
    assert dimensions(parameters)==size==(config['output']['width'],config['output']['height'])
    assert estimate(parameters)==dict(width=size[0],height=size[1],basis='estimated')
    preset=next(v for v in rules()['presets'] if v['selection']==[ratio,resolution])
    assert (preset['width'],preset['height'])==size


def test_unregistered_resolution_is_rejected_at_configuration_boundary():
    with pytest.raises(ContractError):
        configuration(dict(ratio='16:9',duration=8,resolution='4K'),working_document={'id':'00000000-0000-4000-8000-000000000001','revision':1},font_fingerprint='sha256:'+'a'*64)


@pytest.mark.parametrize('size',[(2560,1440),(1440,2560)])
def test_formal_original_size_png_keeps_alpha_reverse_seek_and_source_history(runtime,size):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sample();bundle['scene'].update(width=size[0],height=size[1])
    rid=edit(r,pid,nid,dict(key='save',bundle=bundle))['location']['resultVersionId']
    receipt=r.commands.submit(request(r,pid,nid,'image_node'));assert receipt['outcome']=='accepted',receipt
    frozen=r.projects.read(pid)['inputSnapshots'][0]
    assert (frozen['configuration']['output']['width'],frozen['configuration']['output']['height'])==size
    with desktop(r).session(Context(r,pid)) as frames:
        first=frames.frame(90);frames.frame(180);assert frames.frame(90)==first
    image=Image.open(BytesIO(first)).convert('RGBA')
    assert image.size==size and image.getpixel((0,0))[3]==0 and image.getbbox()
    assert query(r,pid,'motion.get',nodeId=nid)['resultVersionId']==rid
    assert len(r.projects.read(pid)['resultVersions'])==1

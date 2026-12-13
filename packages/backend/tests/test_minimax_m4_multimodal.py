"""M4 uses the shared reference wire and actual visual-feedback image path."""
import base64
from io import BytesIO
import json

import httpx
from PIL import Image
import pytest

from opendirector_backend.modules.models.media_inputs import model_inputs
from .motion_author_fixtures import author,canonical
from opendirector_backend.modules.motion.generation_contract import fingerprint
from .test_motion import runtime,new_node,query,submit
from .test_motion_stage2 import bind
from .test_motion_generation_publication import start
from .test_motion_generation_recovery import Frames
from .test_motion_stage4_outputs import wait
from .test_text_generation import configure,imported
from .test_references import add
from .test_node_content import png
from .test_models import sse
from tests.support.motion_samples import sample


@pytest.mark.parametrize('url',['https://api.minimax.cn/v1','https://api.minimax.io/v1'])
def test_official_declaration_is_endpoint_scoped_and_discovery_takes_precedence(url):
    config=dict(providerId='minimax',modelName='MiniMax-M4',url=url)
    assert model_inputs(config)==['text','image','video']
    assert model_inputs({**config,'discoveredInputKinds':['text']})==['text']
    for custom in ['https://proxy.example/v1','http://api.minimax.io/v1','https://api.minimax.io:8443/v1']:
        assert model_inputs({**config,'url':custom}) is None
    assert model_inputs({**config,'modelName':'custom-MiniMax-M4'}) is None


def image_blocks(body):
    return [base64.b64decode(b['image_url']['url'].split(',',1)[1])
        for m in body['messages'] if isinstance(m['content'],list)
        for b in m['content'] if b['type']=='image_url']


def test_m4_reference_and_visual_contact_share_frozen_model_on_both_hosts(runtime):
    r=runtime;configure(r,'minimax','MiniMax-M4');pid,nid=new_node(r);bind(r,pid,nid)
    raw=png();image=imported(r,pid,'image',raw,'reference.png');add(r,pid,image['id'],nid)
    ref=next(v['asset'] for v in r.projects.read(pid)['resultVersions'] if v['nodeId']==image['id'])
    bundle=sample('brand',[ref]);bundle['source']=bundle['source'].replace('0,50,42,','0,50,8,')
    bundle=canonical(bundle)
    base=query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    assert submit(r,pid,'generation.save',dict(nodeId=nid,specId=spec['id'],
        promptParts=[dict(type='text',text='参考图片制作动效')],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}),base['expectedVersions'])['outcome']=='applied'
    seen=[]
    def respond(req):
        seen.append(json.loads(req.content))
        if len(seen)==1:return sse(json.dumps(author(bundle)))
        return sse(json.dumps(dict(format='motion.patch.v1',baseFingerprint=fingerprint(bundle))))
    frames=Frames(r);frames.available=lambda:True
    r.jobs.output_consumer.motion_generation.frames=frames
    r.models.adapter.transport=httpx.MockTransport(respond)
    jid,_=start(r,pid,nid);job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='succeeded',json.dumps({'job':job,'issues':r.jobs.issues},ensure_ascii=False)
    assert len(seen)==2 and image_blocks(seen[0])==[raw]
    contacts=image_blocks(seen[1]);assert len(contacts)==1 and contacts[0]!=raw
    with Image.open(BytesIO(contacts[0])) as contact:assert contact.size==(2304,1380)
    detail=query(r,pid,'job.get',jobId=jid);fixed=detail['inputSnapshot']['configuration']
    assert fixed['model']['inputKinds']==['text','image','video']
    assert fixed['motionGeneration']['resources']==[ref]
    cp=job['checkpoint']['motionGeneration']
    assert [v['purpose'] for v in cp['rounds']]==['generate','refine']
    assert [v['budget']['imageCount'] for v in cp['rounds']]==[1,1]
    assert all(v['budget']['imageTokens']==5000 for v in cp['rounds'])
    assert all(v['model']=='MiniMax-M4' and v['max_completion_tokens']==131072 for v in seen)
    assert all(v['thinking']=={'type':'adaptive'} and v['reasoning_effort']=='max' for v in seen)
    review=cp['evidence']['review'];assert review['refinement']=='completed' and len(review['sampledFrames'])==7
    state=r.projects.read(pid);assert len(state['resultVersions'])==2 and len(job['outputs'])==1
    assert query(r,pid,'motion.get',nodeId=nid)['bundle']==bundle

from copy import deepcopy
from uuid import uuid4
import pytest
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_backend.modules.media.operations import validate_operation

def test_media_edit_command_and_operation_schema_reject_invalid_geometry_and_count():
    catalog=ContractCatalog.builtin();identity=str(uuid4())
    operation={'key':'video.extract_frames','positions':[0,0,1000000,2000000,3000000],'ticksPerSecond':1000000}
    cmd={'contractVersion':1,'operationId':identity,'projectId':identity,'command':'media.edit','expectedVersions':[],
         'payload':{'nodeId':identity,'sourceResultVersionId':identity,'selectionRevision':0,'operation':operation}}
    catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',cmd)
    for positions in ([],[0]*6,[-1],[0.5]):
        invalid=deepcopy(cmd);invalid['payload']['operation']['positions']=positions
        with pytest.raises(ContractError):catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',invalid)

def test_trim_minimum_and_nonmutating_noop_detection():
    meta={'duration':{'ticks':5,'ticksPerSecond':1}}
    op={'key':'media.trim','sourceIn':0,'sourceOut':5000000,'ticksPerSecond':1000000}
    assert not validate_operation('audio',meta,op)
    assert validate_operation('video',meta,{**op,'sourceIn':2000000,'sourceOut':3000000})
    for start,end in [(0,999999),(4000000,5000001),(3000000,2000000)]:
        with pytest.raises(ContractError):validate_operation('audio',meta,{**op,'sourceIn':start,'sourceOut':end})

def test_rotated_crop_is_in_transformed_coordinates_and_duplicate_frames_are_preserved():
    op={'key':'image.transform','rotation':90,'flipHorizontal':False,'flipVertical':False,
        'rectangle':{'x':0,'y':0,'width':100,'height':200}}
    assert validate_operation('image',{'width':200,'height':100},op)
    with pytest.raises(ContractError):validate_operation('image',{'width':200,'height':100},{**op,'rectangle':{'x':0,'y':0,'width':200,'height':100}})
    frames={'key':'video.extract_frames','positions':[0,0],'ticksPerSecond':1000000}
    assert validate_operation('video',{'duration':{'ticks':1,'ticksPerSecond':2}},frames)

def test_edit_context_is_read_only_and_never_creates_documents():
    import json
    from copy import deepcopy
    from pathlib import Path
    from opendirector_backend.modules.media.context import edit_context
    state=json.loads((Path(__file__).resolve().parents[2]/'contracts/examples/complete-project.example.json').read_text())
    node=next(n for n in state['nodes'] if n['kind']=='image' and n['currentResultVersionId'])
    before=deepcopy(state);context=edit_context(state,node['id'],None,set())
    assert state==before and context['asset'] and context['operations'][0]['reason']=='not_implemented'
    ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:canvas#/$defs/MediaEditContextResponse',
        {'contractVersion':1,'projectId':state['project']['id'],'changeCursor':state['changeCursor'],**context})

def test_local_edit_fingerprint_excludes_trace_titles_and_captures_source_and_transform():
    from copy import deepcopy
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    value={'configuration':{'type':'media_edit','operation':{'key':'media.trim','sourceIn':0,'sourceOut':1000000,'ticksPerSecond':1000000},
        'sourceResultVersionId':str(uuid4()),'sourceRole':'material','processorVersion':'local-media-v1'},'resolvedInputs':[]}
    changed=deepcopy(value);changed['targetNode']={'title':'renamed','x':10}
    assert snapshot_fingerprint(value)==snapshot_fingerprint(changed)
    changed['configuration']['operation']['sourceOut']=2000000
    assert snapshot_fingerprint(value)!=snapshot_fingerprint(changed)

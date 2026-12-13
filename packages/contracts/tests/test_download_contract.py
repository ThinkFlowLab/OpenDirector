from copy import deepcopy
import json
from pathlib import Path
import pytest
from opendirector_contracts import ContractCatalog,ContractError
C='urn:opendirector:contracts:v1:'
def test_project_import_task_is_explicit_and_cannot_weaken_generation_job():
 catalog=ContractCatalog.builtin();examples=json.loads((Path(__file__).parents[1]/'examples/jobs.example.json').read_text());old=next(v['value'] for v in examples['valid'] if v['schema']=='Record');catalog.validate(C+'jobs#/$defs/Record',old)
 new=deepcopy(old);new['submission']=dict(state='not_submitted',remoteTaskId=None);new.update(kind='asset_import',targetNodeId=None,inputSnapshotId=None,executorKey='network.import',networkImport=dict(scopeId=old['id'],url='https://example.com/image.png',limits=dict(files=6,fileBytes=536870912,responseBytes=1073741824,timeoutSeconds=300)))
 catalog.validate(C+'jobs#/$defs/Record',new)
 for patch in [dict(kind='generation'),dict(targetNodeId=old['targetNodeId']),dict(inputSnapshotId=old['inputSnapshotId'])]:
  with pytest.raises(ContractError):catalog.validate(C+'jobs#/$defs/Record',{**new,**patch})
 del new['networkImport']
 with pytest.raises(ContractError):catalog.validate(C+'jobs#/$defs/Record',new)

def test_network_requests_are_closed_and_have_no_model_or_local_path_fields():
 catalog=ContractCatalog.builtin();base=dict(scopeId='00000000-0000-4000-8000-000000000001',url='https://example.com/video.mp4')
 catalog.validate(C+'downloads#/$defs/Input',base)
 for key in ['apiKey','headers','outputPath','modelId','replaceNodeId']:
  with pytest.raises(ContractError):catalog.validate(C+'downloads#/$defs/Input',{**base,key:'not-accepted'})

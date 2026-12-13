from copy import deepcopy
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.infrastructure.project_archive_store import capture,validate_document,publish
from opendirector_backend.modules.project_archives.model import clone_document
from opendirector_backend.modules.project_archives.codec import Reader,Writer
from opendirector_backend.modules.assets.publication import encoded
from .test_motion import runtime,new_node,edit,working_edit,sample,query,submit


def test_clone_preserves_working_history_and_scoped_ids(runtime):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()))
 # An unpublished save is distinct from the formal version.
 b=sample();b['source']=b['source'].replace('#c7000b','#0b00c7');working_edit(r,pid,nid,dict(key='save',bundle=b))
 tid=submit(r,pid,'timeline.create',dict(position=dict(x=0,y=0)))['location']['nodeId']
 before=capture(r.projects.open(pid));validate_document(before,r.projects.store.registry)
 target=str(uuid4());cloned=clone_document(before,target,'独立工程',r.projects.store.registry);validate_document(cloned,r.projects.store.registry)
 assert before==capture(r.projects.open(pid))
 assert {n['id'] for n in before['state']['nodes']}=={n['id'] for n in cloned['state']['nodes']}
 motion=next(x for x in cloned['state']['editorDocuments'] if x['kind']=='motion')
 assert motion['data']['bundle']==b and motion['data']['baseResultVersionId'] is not None
 assert query(r,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']
 assert cloned['state']['changeCursor']==0
 assert all(p[k] is None or p[k]['projectId']==target for h in cloned['history'] for p in h['patches'] for k in ['before','after'])


def test_archive_disallows_unsettled_jobs_and_corrupt_identity(runtime):
 from .test_text_generation import configure,save
 from .test_references import create
 from .test_generation_access import submission
 r=runtime;pid=r.projects.create('归档')['id'];n=create(r,pid);save(r,pid,n,configure(r),[dict(type='text',text='项目归档')]);out=r.commands.submit(submission(r,pid,n['id']));d=capture(r.projects.open(pid))
 with pytest.raises(ContractError,match='PROJECT_ARCHIVE_UNSETTLED'):clone_document(d,str(uuid4()),'副本',r.projects.store.registry)
 j=r.projects.read(pid)['jobs'][0];submit(r,pid,'job.cancel',dict(jobId=j['id']),[dict(objectType='job',id=j['id'],revision=j['revision'])]);d=capture(r.projects.open(pid));v=clone_document(d,str(uuid4()),'副本',r.projects.store.registry)
 from opendirector_backend.modules.jobs.rules import actions
 assert all(not a['available'] for a in actions(v['state']['jobs'][0]).values())
 v['identities']=[]
 with pytest.raises(ContractError,match='PROJECT_ARCHIVE_CORRUPT'):validate_document(v,r.projects.store.registry)


def test_manifest_identification_and_hashes(runtime,tmp_path):
 r=runtime;pid,nid=new_node(r);doc=capture(r.projects.open(pid));p=tmp_path/'project.opendirector'
 writer=Writer(p);writer.add('project/document.json',[encoded(doc)]);writer.finish(dict(format='opendirector-project',archiveVersion=1,producer=dict(application='OpenDirector',version='test'),createdAt='2026-12-10T00:00:00Z',projectName='归档',requiredCapabilities=['project-v1']))
 with Reader(p,r.nodes.catalog) as reader:reader.verify();assert reader.json('project/document.json')==doc
 with ZipFile(tmp_path/'fake.opendirector','w') as z:z.writestr('test.txt','not a project')
 with pytest.raises(ContractError,match='PROJECT_ARCHIVE_INVALID'):Reader(tmp_path/'fake.opendirector',r.nodes.catalog)
 with ZipFile(tmp_path/'bad.opendirector','w') as z:
  with ZipFile(p) as source:
   for name in source.namelist():z.writestr(name,b'changed' if name=='project/document.json' else source.read(name))
 with Reader(tmp_path/'bad.opendirector',r.nodes.catalog) as reader:
  with pytest.raises(ContractError,match='PROJECT_ARCHIVE_CORRUPT'):reader.verify()

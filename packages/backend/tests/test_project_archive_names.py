from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.project_archives.names import MAX_BASE_UNITS,default_filename,valid_filename
from .test_motion import runtime,new_node,submit
from .test_project_archive_export import finish


@pytest.mark.parametrize('name',['OpenDirector 宣传片.opendirector','版本 2.1.opendirector','片段🎬.opendirector','文'*MAX_BASE_UNITS+'.opendirector','🎬'*(MAX_BASE_UNITS//2)+'.opendirector'])
def test_portable_delivery_names(name):assert valid_filename(name)==name


@pytest.mark.parametrize('name',['.opendirector',' ../片段.opendirector','a/b.opendirector','a\\b.opendirector','a:b.opendirector','a"b.opendirector','a\nb.opendirector','CON.opendirector','com1.note.opendirector','LPT².opendirector','name..opendirector','a.opendirector.opendirector','文'*(MAX_BASE_UNITS+1)+'.opendirector','🎬'*(MAX_BASE_UNITS//2+1)+'.opendirector','\ud800.opendirector','cafe\u0301.opendirector'])
def test_nonportable_delivery_names_are_rejected(name):
 with pytest.raises(ContractError,match='PROJECT_ARCHIVE_FILENAME_INVALID'):valid_filename(name)


def test_default_delivery_names():
 assert default_filename('介绍/制作:总览')=='介绍_制作_总览.opendirector'
 assert default_filename('CON')=='_CON.opendirector'
 assert default_filename('...')=='项目.opendirector'
 assert default_filename('演示.opendirector')=='演示.opendirector'
 assert default_filename('🎬'*40)=='🎬'*(MAX_BASE_UNITS//2)+'.opendirector'


def test_default_filename_is_frozen_in_the_original_operation(runtime):
 r=runtime;pid,nid=new_node(r);service=r.project_archives
 req=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),includeAssistant=False)
 try:
  service.start('export',req);first=finish(service,req['operationId']);assert first['status']=='succeeded',first
  assert first['filename']=='动效.opendirector'
  project=r.projects.read(pid)['project'];submit(r,pid,'project.rename',dict(name='新的名称'),[dict(objectType='project',id=pid,revision=project['revision'])])
  assert service.start('export',req)['filename']=='动效.opendirector'
  other={**req,'operationId':str(uuid4())};service.start('export',other);second=finish(service,other['operationId'])
  assert second['status']=='succeeded' and second['filename']=='新的名称.opendirector',second
  with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):service.start('export',{**req,'filename':'替换.opendirector'})
  invalid={**req,'operationId':str(uuid4()),'filename':'CON.opendirector'}
  with pytest.raises(ContractError,match='PROJECT_ARCHIVE_FILENAME_INVALID'):service.start('export',invalid)
  assert not service.path(invalid['operationId'],'.task.json').exists()
 finally:service.close()

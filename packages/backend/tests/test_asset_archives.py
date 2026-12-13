from datetime import datetime,timedelta,timezone
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile
import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime

@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.archives.close();r.processes.shutdown();r.projects.close_all()
def command(r,pid,key,payload,versions=()):return r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def asset(r,pid,name,body=b'text'):
    nid=command(r,pid,'node.create',{'kind':'text','title':'source','position':{'x':0,'y':0}})['location']['nodeId']
    upload=r.assets.upload(pid,'text',BytesIO(body))
    out=command(r,pid,'asset.register_file',{'nodeId':nid,'name':name,'importToken':upload['importToken']},[{'objectType':'node','id':nid,'revision':1}])
    assert out['outcome']=='applied'
    return next(c['id'] for c in out['changes'] if c['objectType']=='asset')
def options(ids):return {'contractVersion':1,'assetIds':ids}


def test_archives_are_verified_safe_unicode_unique_and_read_only(runtime):
    r=runtime;pid=r.projects.create('source')['id'];ids=[asset(r,pid,'../重复.txt',b'first'),asset(r,pid,'dir\\重复.TXT',b'second'),asset(r,pid,'empty.txt',b'')]
    before=r.projects.read(pid);r.projects.close_all();ticket=r.archives.prepare(pid,options(ids))
    assert ticket['assetIds']==ids and r.projects.open_ids()==[] and r.projects.read(pid)==before
    token=ticket['downloadToken'];assert r.archives.open(pid,token,head=True)==ticket['sizeBytes']
    data=b''.join(r.archives.open(pid,token).chunks())
    with ZipFile(BytesIO(data)) as archive:
        assert archive.namelist()==['重复.txt','重复 (2).TXT','empty.txt']
        assert [archive.read(n) for n in archive.namelist()]==[b'first',b'second',b'']
    assert r.projects.read(pid)==before
    with pytest.raises(ContractError,match='NOT_FOUND'):r.archives.open(pid,token)
    assert not list(r.archives.cache.rglob('*.zip'))


def test_archive_failures_do_not_return_partial_downloads(runtime):
    r=runtime;pid=r.projects.create('bad')['id'];good=asset(r,pid,'good.txt');bad=asset(r,pid,'missing.txt');other=r.projects.create('other')['id']
    for value in [options([]),options([good,good]),{'contractVersion':1,'assetIds':[good],'path':'/tmp/file'}]:
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):r.archives.prepare(pid,value)
    with pytest.raises(ContractError,match='ASSET_NOT_FOUND'):r.archives.prepare(other,options([good]))
    path=r.projects.store.directory(pid)/'assets'/bad;path.unlink()
    with pytest.raises(ContractError,match='ASSET_FILE_MISSING'):r.archives.prepare(pid,options([good,bad]))
    assert not r.archives._tickets and not list(r.archives.cache.rglob('*.zip'))
    path.write_bytes(b'corrupted')
    with pytest.raises(ContractError,match='ASSET_FILE_CORRUPT'):r.archives.prepare(pid,options([good,bad]))
    assert not r.archives._tickets and not list(r.archives.cache.rglob('*.zip'))


def test_archive_expiry_scope_limits_and_shutdown_cleanup(runtime):
    r=runtime;pid=r.projects.create('scope')['id'];aid=asset(r,pid,'body.txt');other=r.projects.create('other')['id']
    r.archives.max_bytes=1
    with pytest.raises(ContractError,match='ARCHIVE_TOO_LARGE'):r.archives.prepare(pid,options([aid]))
    r.archives.max_bytes=1024;ticket=r.archives.prepare(pid,options([aid]));token=ticket['downloadToken']
    with pytest.raises(ContractError,match='NOT_FOUND'):r.archives.open(other,token)
    r.archives.max_pending=1
    with pytest.raises(ContractError,match='ARCHIVE_BUSY'):r.archives.prepare(pid,options([aid]))
    r.archives._tickets[token]['expires']=datetime.now(timezone.utc)-timedelta(seconds=1)
    with pytest.raises(ContractError,match='NOT_FOUND'):r.archives.open(pid,token)
    assert not list(r.archives.cache.rglob('*.zip'))
    r.archives.prepare(pid,options([aid]));r.archives.close()
    assert not list(r.archives.cache.rglob('*.zip'))
    with pytest.raises(ContractError,match='ARCHIVE_UNAVAILABLE'):r.archives.prepare(pid,options([aid]))


def test_project_asset_summary_is_read_only_and_counts_formal_assets(runtime):
    r=runtime;pid=r.projects.create('summary')['id'];asset(r,pid,'first.txt');asset(r,pid,'second.txt')
    before=r.projects.read(pid);r.projects.close_all()
    value=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'asset.summary','payload':{}})
    assert value['total']==2 and value['counts']=={'text':2} and value['cover'] is None
    assert r.projects.read(pid)==before and r.projects.open_ids()==[]


def test_prepared_archive_cannot_be_claimed_after_source_is_recycled(runtime):
    r=runtime;pid=r.projects.create('recycle')['id'];aid=asset(r,pid,'source.txt')
    ticket=r.archives.prepare(pid,options([aid]));revision=r.projects.read(pid)['project']['revision'];r.projects.close_all()
    out=command(r,pid,'project.trash',{},[{'objectType':'project','id':pid,'revision':revision}]);assert out['outcome']=='applied'
    with pytest.raises(ContractError,match='PROJECT_TRASHED'):r.archives.open(pid,ticket['downloadToken'])

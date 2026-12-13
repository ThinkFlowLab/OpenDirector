"""Real shared SQLite versions; the builtin catalog is empty by default."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.skills.service import SkillLibrary
from opendirector_backend.modules.skills.storage import SkillStore


def uid():return str(uuid4())
def document(name='规范分镜'):
    return dict(name=name,description='团队的固定分镜规范',instructions='每个镜头必须包含画面、动作、对白。',resources=[],requiredTools=[])
def query(**changes):
    value=dict(contractVersion=1,search='',source='all',after=None,limit=20);value.update(changes);return value
def register(doc=None,**changes):
    value=dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,document=doc or document())
    value.update(changes);return value


@pytest.fixture
def library(tmp_path):return SkillLibrary(SkillStore(tmp_path/'skills'/'library.sqlite3'),ContractCatalog.builtin())


def builtin(lib,**changes):
    entry=dict(skillId=uid(),version=1,document=document(),updatedAt='2026-11-22T00:00:00Z');entry.update(changes)
    return SkillLibrary(lib.store,lib.catalog,builtins=[entry]),entry


def test_empty_catalog_is_shared_metadata_and_does_not_create_storage(library):
    assert library.listing(query())==dict(contractVersion=1,items=[],total=0,nextCursor=None)
    assert not library.store.path.exists()


def test_register_replay_and_two_library_instances_read_one_global_catalog(library):
    request=register();out=library.action(request)
    assert library.action(request)==out and len(library.listing(query())['items'])==1
    other=SkillLibrary(SkillStore(library.store.path),library.catalog)
    assert other.listing(query())==library.listing(query())
    assert other.get(dict(contractVersion=1,skillId=out['skill']['skillId'],version=None))['document']==request['document']
    assert library.store.path.stat().st_mode&0o777==0o600
    assert library.store.path.parent.stat().st_mode&0o777==0o700
    bad=deepcopy(request);bad['document']['instructions']='different'
    with pytest.raises(ContractError,match='SKILL_OPERATION_ID_REUSED'):library.action(bad)


def test_builtin_name_is_reserved_and_copy_requires_an_available_name(library):
    lib,entry=builtin(library)
    with pytest.raises(ContractError,match='SKILL_BUILTIN_NAME_CONFLICT'):lib.action(register())
    for action in ['delete','register']:
        value=dict(contractVersion=1,operationId=uid(),action=action,skillId=entry['skillId'],expectedVersion=1)
        if action=='register':value['document']=document()
        with pytest.raises(ContractError,match='SKILL_READ_ONLY'):lib.action(value)
    copied=lib.action(dict(contractVersion=1,operationId=uid(),action='copy',skillId=entry['skillId'],version=1,name='我的独立规范'))['skill']
    assert copied['source']=='user' and copied['skillId']!=entry['skillId']
    assert lib.listing(query())['total']==2


def test_updates_are_explicit_and_old_versions_are_immutable(library):
    first=library.action(register())['skill'];sid=first['skillId']
    value=register(skillId=sid,expectedVersion=1);value['document']['instructions']='新版明确规范'
    second=library.action(value)['skill']
    assert second['version']==2 and second['fingerprint']!=first['fingerprint']
    assert library.get(dict(contractVersion=1,skillId=sid,version=1))['skill']==first
    assert library.get(dict(contractVersion=1,skillId=sid,version=None))['skill']==second
    value['operationId']=uid()
    with pytest.raises(ContractError,match='SKILL_VERSION_CONFLICT'):library.action(value)
    value['skillId']=uid();value['expectedVersion']=None
    with pytest.raises(ContractError,match='SKILL_NOT_FOUND'):library.action(value)


def test_deleted_user_never_falls_back_to_same_name_builtin_and_replay_survives(library):
    lib,entry=builtin(library);request=register(document('用户规范'));created=lib.action(request)
    deletion=dict(contractVersion=1,operationId=uid(),action='delete',skillId=created['skill']['skillId'],expectedVersion=1)
    assert lib.action(deletion)==lib.action(deletion)
    assert lib.listing(query())['items'][0]['skillId']==entry['skillId']
    with pytest.raises(ContractError,match='SKILL_NOT_FOUND'):lib.get(dict(contractVersion=1,skillId=created['skill']['skillId'],version=None))
    assert lib.action(request)==created
    with lib.store.transaction() as db:assert db.execute('SELECT COUNT(*) FROM versions').fetchone()[0]==1


def test_merged_pagination_has_one_stable_order_and_detects_changes(library):
    lib,entry=builtin(library)
    for name in ['Z','A','用户规范']:lib.action(register(document(name)))
    value=query(limit=1);seen=[]
    while True:
        page=lib.listing(value);seen+=page['items']
        if not page['nextCursor']:break
        value['after']=page['nextCursor']
    assert len(seen)==len({v['skillId'] for v in seen})==4
    assert seen==sorted(seen,key=lambda v:(v['name'].casefold(),v['skillId']))
    stale=lib.listing(query(limit=1))['nextCursor'];lib.action(register(document('B')))
    with pytest.raises(ContractError,match='SKILL_CURSOR_STALE'):lib.listing(query(after=stale))
    assert lib.listing(query(source='builtin'))['total']==1
    assert lib.listing(query(search='Z'))['total']==1
    assert all('instructions' not in v and 'resources' not in v for v in seen)


def test_concurrent_duplicate_registration_has_one_receipt_and_identity(library):
    request=register();barrier=Barrier(2)
    def act(_):
        local=SkillLibrary(SkillStore(library.store.path),library.catalog);barrier.wait();return local.action(request)
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(act,range(2)))
    assert results[0]==results[1] and library.listing(query())['total']==1


@pytest.mark.parametrize('change',[{'source':'builtin'},{'readOnly':False},{'unknown':1}])
def test_public_registration_cannot_forge_source_or_unknown_fields(library,change):
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):library.action({**register(),**change})
    assert not library.store.path.exists()


@pytest.mark.parametrize('path',['../x.md','/x.md','a/../../x.md','a\\x.md','script.py','SKILL.md'])
def test_resource_paths_and_unsupported_content_are_rejected(library,path):
    doc=document();doc['resources']=[dict(path=path,content='test')]
    with pytest.raises(ContractError,match='SKILL_RESOURCE_'):library.action(register(doc))


def test_selection_checks_declared_capabilities_and_exact_version(library):
    doc=document();doc['requiredTools']=['video_generate'];meta=library.action(register(doc))['skill']
    with pytest.raises(ContractError,match='SKILL_CAPABILITY_UNAVAILABLE'):library.resolve(dict(skillId=meta['skillId'],version=None),['node_read'])
    with pytest.raises(ContractError,match='SKILL_VERSION_NOT_FOUND'):library.get(dict(contractVersion=1,skillId=meta['skillId'],version=2))


def test_unknown_store_version_is_rejected_without_conversion(library):
    library.action(register())
    import sqlite3
    with sqlite3.connect(library.store.path) as db:db.execute('PRAGMA user_version=9')
    with pytest.raises(ContractError,match='SKILL_STORE_VERSION'):library.listing(query())


def test_future_builtin_cannot_shadow_an_existing_user_identity(library):
    meta=library.action(register())['skill'];lib,_=builtin(library,skillId=meta['skillId'])
    with pytest.raises(ContractError,match='SKILL_ID_CONFLICT'):lib.listing(query())
    with pytest.raises(ContractError,match='SKILL_ID_CONFLICT'):lib.get(dict(contractVersion=1,skillId=meta['skillId'],version=None))

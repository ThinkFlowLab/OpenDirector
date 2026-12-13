"""Extra front matter round-trips as data without changing skill authority."""
import base64
from io import BytesIO
from zipfile import ZipFile

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.rules import fingerprint
from opendirector_backend.modules.skills.importer import parse_markdown
from opendirector_backend.modules.skills.service import SkillLibrary
from opendirector_backend.modules.skills.storage import SkillStore
from .test_skills import library,document,register,uid
from .test_skill_imports import upload


BODY='---\nname: 扩展元数据\ndescription: 仍按原规则执行\n%s\n---\n# 正文\n保持原有指令。'


def test_existing_name_and_description_text_rules_do_not_adopt_extra_field_scalar_types():
    value=parse_markdown(b'---\nname: 2026\ndescription: true\ncount: 2026\nenabled: true\n---\nbody')
    assert value['name']=='2026' and value['description']=='true'
    assert value['extraMetadata']==dict(count=2026,enabled=True)


def test_additional_yaml_data_is_preserved_without_implicit_dates_or_legacy_booleans(library):
    raw=BODY%'''author: 开发者
license: MIT
version: 1.5
published: 2026-11-28
enabled: false
count: 0
on: yes
tags: [video, image]
options:
  platform: [desktop, harmony]
  blank: null
empty_text: " "
empty_list: []
empty_object: {}
source: builtin
readOnly: true
allowed_tools: [text_save]
"__proto__": {"safe": true}'''
    preview=library.preview_import(dict(contractVersion=1,filename='SKILL.md',contentBase64=base64.b64encode(raw.encode()).decode(),targetSkillId=None))
    assert not library.store.path.exists()
    request=upload(raw.encode());meta=library.action(request)['skill'];sid=meta['skillId']
    stored=library.get(dict(contractVersion=1,skillId=sid,version=1))['document'];extra=stored['extraMetadata']
    assert extra['on']=='yes' and extra['published']=='2026-11-28'
    assert extra['enabled'] is False and extra['count']==0 and extra['version']==1.5
    assert extra['options']==dict(platform=['desktop','harmony'],blank=None)
    assert extra['__proto__']==dict(safe=True) and extra['empty_text']==' '
    assert meta['source']=='user' and meta['readOnly'] is False and meta['requiredTools']==[]
    assert meta['fingerprint']==preview['documentFingerprint']==fingerprint(stored)
    assert library.action(request)['skill']==meta
    exported=library.export(dict(contractVersion=1,skillId=sid,version=1))
    with ZipFile(BytesIO(base64.b64decode(exported['contentBase64']))) as z:
        assert parse_markdown(z.read('SKILL.md'))==stored
    copy=library.action(dict(contractVersion=1,operationId=uid(),action='copy',skillId=sid,version=1,name='元数据副本'))['skill']
    assert library.get(dict(contractVersion=1,skillId=copy['skillId'],version=1))['document']=={**stored,'name':'元数据副本'}
    reopened=SkillLibrary(SkillStore(library.store.path),library.catalog)
    assert reopened.get(dict(contractVersion=1,skillId=sid,version=1))['document']==stored


def test_metadata_only_update_changes_version_fingerprint_and_keeps_old_content(library):
    first=library.action(upload((BODY%'author: 第一版').encode()))['skill']
    old=library.get(dict(contractVersion=1,skillId=first['skillId'],version=1))
    new=library.action(upload((BODY%'author: 第二版').encode(),skillId=first['skillId'],expectedVersion=1))['skill']
    assert new['version']==2 and new['fingerprint']!=first['fingerprint']
    assert library.get(dict(contractVersion=1,skillId=first['skillId'],version=1))==old
    selected,snapshot=library.resolve(dict(skillId=first['skillId'],version=1),[])
    assert selected['instructions']==old['document']['instructions'] and 'extraMetadata' not in selected
    assert snapshot==old


def test_existing_document_without_extras_keeps_its_fingerprint_and_receipt(library):
    request=register();saved=library.action(request)
    detail=library.get(dict(contractVersion=1,skillId=saved['skill']['skillId'],version=1))
    assert detail['document']==request['document'] and 'extraMetadata' not in detail['document']
    assert saved['skill']['fingerprint']==fingerprint(request['document'])
    assert library.action(request)==saved


@pytest.mark.parametrize('header',[
    'description: y', 'name: x', 'name: " "\ndescription: y', 'name: null\ndescription: y',
    'name: []\ndescription: y', 'name: x\ndescription: {}',
    'name: x\ndescription: y\nrequired_tools: [1]',
    'name: x\ndescription: y\nrequired_tools: node_read',
    'name: x\ndescription: y\nauthor: one\nauthor: two',
    'name: x\ndescription: y\noptions: {a: 1, a: 2}',
    'name: x\ndescription: y\noptions: &shared [x]\nauthor: *shared',
    'name: x\ndescription: y\nauthor: !!str text',
    'name: x\ndescription: y\nauthor: !python/object:bad {}',
    'name: x\ndescription: y\noptions: [',
    'name: x\ndescription: y\nnumber: .nan',
    'name: x\ndescription: y\nnumber: .inf',
    'name: x\ndescription: y\nnumber: 9007199254740992',
    'name: x\ndescription: y\noptions: '+('['*18)+'0'+(']'*18),
])
def test_unknown_field_names_are_allowed_but_invalid_data_is_not(library,header):
    with pytest.raises(ContractError):library.action(upload(('---\n'+header+'\n---\n正文').encode()))
    assert not library.store.path.exists() or library.listing(dict(contractVersion=1,search='',source='all',after=None,limit=20))['total']==0


@pytest.mark.parametrize('tools',['','required_tools:','required_tools: null','required_tools: " "','required_tools: []'])
def test_optional_empty_tools_normalize_without_weakening_nonempty_tools(tools):
    assert parse_markdown((BODY%tools).encode())['requiredTools']==[]


def test_json_registration_validates_extra_values_and_still_checks_declared_tools(library):
    doc={**document(),'extraMetadata':{'allowed_tools':['text_save'],'source':'builtin'},'requiredTools':['node_read']}
    meta=library.action(register(doc))['skill']
    with pytest.raises(ContractError,match='SKILL_CAPABILITY_UNAVAILABLE'):library.resolve(dict(skillId=meta['skillId'],version=1),[])
    for extra in [{}, {'name':'spoof'}, {'number':float('inf')}, {'number':2**60}]:
        with pytest.raises(ContractError):library.document({**document(),'extraMetadata':extra})
    deep=[];cursor=deep
    for _ in range(20):child=[];cursor.append(child);cursor=child
    with pytest.raises(ContractError):library.document({**document(),'extraMetadata':{'deep':deep}})

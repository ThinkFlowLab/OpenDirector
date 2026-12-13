"""Package parsing never extracts to caller paths or executes bundled programs."""
import base64
from io import BytesIO
import stat
import zipfile

import pytest
from opendirector_contracts import ContractError
from .test_skills import library, uid, query, document, register


MARKDOWN='---\nname: "团队分镜规范"\ndescription: 固定字段\nrequired_tools:\n  - node_read\n  - text_save\n---\n每个镜头包含画面、动作、对白。\n'


def upload(raw,filename='SKILL.md',**changes):
    value=dict(contractVersion=1,operationId=uid(),action='import',skillId=None,expectedVersion=None,
        filename=filename,contentBase64=base64.b64encode(raw).decode())
    value.update(changes);return value


def zipped(entries):
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,content in entries:z.writestr(name,content)
    return buf.getvalue()


def test_markdown_import_and_explicit_update_keep_original_versions(library):
    request=upload(MARKDOWN.encode());out=library.action(request);sid=out['skill']['skillId']
    assert library.action(request)==out
    detail=library.get(dict(contractVersion=1,skillId=sid,version=1))
    assert detail['document']['requiredTools']==['node_read','text_save']
    newer=upload(MARKDOWN.replace('画面','镜头画面').encode(),skillId=sid,expectedVersion=1)
    assert library.action(newer)['skill']['version']==2
    assert library.get(dict(contractVersion=1,skillId=sid,version=1))==detail


def test_zip_with_folder_and_local_text_resources_is_self_contained(library):
    body=MARKDOWN+'\n使用[模板](templates/shot.md)。'
    package=zipped([('example/SKILL.md',body),('example/templates/shot.md','模板：[入口](../SKILL.md)')])
    result=library.action(upload(package,'example.zip'))
    detail=library.get(dict(contractVersion=1,skillId=result['skill']['skillId'],version=None))
    assert detail['document']['resources']==[dict(path='templates/shot.md',content='模板：[入口](../SKILL.md)')]
    assert result['skill']['resourceCount']==1


@pytest.mark.parametrize('raw',[
    b'no header',b'---\nname: x\n---\nbody',b'---\nname: x\ndescription: y',
    b'---\nname: x\nname: y\ndescription: z\n---\nbody',
    b'---\nname: x\ndescription: !python/object:bad\n---\nbody',
    b'---\nname: x\ndescription: y\nauthor: one\nauthor: two\n---\nbody',
    b'---\nname: x\ndescription: y\n---\n\x00',b'\xff',
])
def test_invalid_metadata_or_encoding_cannot_be_registered(library,raw):
    with pytest.raises(ContractError):library.action(upload(raw))
    assert library.listing(query())['total']==0


@pytest.mark.parametrize('entries',[
    [('SKILL.md',MARKDOWN),('../escape.md','bad')],
    [('SKILL.md',MARKDOWN),('/abs.md','bad')],
    [('SKILL.md',MARKDOWN),('a\\bad.md','bad')],
    [('SKILL.md',MARKDOWN),('run.py','print(1)')],
    [('SKILL.md',MARKDOWN),('image.png',b'PNG')],
    [('SKILL.md',MARKDOWN),('other/SKILL.md',MARKDOWN)],
    [('SKILL.md',MARKDOWN),('a.md','a'),('A.md','b')],
    [('SKILL.md',MARKDOWN+'[缺失](missing.md)')],
    [('SKILL.md',MARKDOWN),('big.txt','a'*65537)],
])
def test_bad_zip_and_unsupported_resources_rejected(library,entries):
    with pytest.raises(ContractError):library.action(upload(zipped(entries),'skill.zip'))
    assert library.listing(query())['total']==0


def test_single_markdown_missing_resource_and_symlink_zip_are_rejected(library):
    with pytest.raises(ContractError,match='SKILL_RESOURCE_MISSING'):library.action(upload((MARKDOWN+'[缺失](x.md)').encode()))
    item=zipfile.ZipInfo('link.md');item.create_system=3;item.external_attr=(stat.S_IFLNK|0o777)<<16
    with pytest.raises(ContractError,match='SKILL_RESOURCE_INVALID'):
        library.action(upload(zipped([('SKILL.md',MARKDOWN),(item,'../outside')]),'skill.zip'))


def test_document_identity_fields_and_unsupported_resources_not_accepted_through_json(library):
    value=document();value['source']='builtin'
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):library.action(register(value))
    value=document();value['resources']=[dict(path='x.md',content='a')]*2
    with pytest.raises(ContractError,match='SKILL_RESOURCE_INVALID'):library.action(register(value))


def test_folded_description_and_unknown_capability_are_preserved(library):
    raw=b'---\nname: example\ndescription: >\n  first line\n  second line\nrequired_tools: ["video_generate"]\n---\nExample.\n'
    out=library.action(upload(raw))
    assert out['skill']['description']=='first line second line'
    with pytest.raises(ContractError,match='SKILL_CAPABILITY_UNAVAILABLE'):
        library.resolve(dict(skillId=out['skill']['skillId'],version=None),['node_read'])


def test_arbitrary_utf8_filename_preview_is_read_only_and_export_is_portable(library):
    request=upload(MARKDOWN.encode(),'我的技能.any')
    preview=library.preview_import(dict(contractVersion=1,filename=request['filename'],contentBase64=request['contentBase64'],targetSkillId=None))
    assert preview['match'] is None and not library.store.path.exists()
    saved=library.action(request)['skill'];assert saved['fingerprint']==preview['documentFingerprint']
    preview=library.preview_import(dict(contractVersion=1,filename=request['filename'],contentBase64=request['contentBase64'],targetSkillId=saved['skillId']))
    assert preview['match']==preview['target']==saved and preview['targetMatchesName']
    result=library.export(dict(contractVersion=1,skillId=saved['skillId'],version=1))
    from opendirector_backend.modules.skills.importer import parse_import
    decoded=parse_import(result['filename'],result['contentBase64'])
    assert result['filename']=='团队分镜规范.zip' and decoded==library.get(dict(contractVersion=1,skillId=saved['skillId'],version=1))['document']
    with zipfile.ZipFile(BytesIO(base64.b64decode(result['contentBase64']))) as z:
        assert z.namelist()==['SKILL.md'] and 'skillId' not in z.read('SKILL.md').decode()
    with pytest.raises(ContractError,match='SKILL_NAME_CONFLICT'):library.action(upload(base64.b64decode(result['contentBase64']),result['filename']))
    assert library.listing(query())['total']==1


def test_name_matching_normalizes_unicode_case_and_outer_whitespace(library):
    first=library.action(register(document(' Café ')))['skill']
    with pytest.raises(ContractError,match='SKILL_NAME_CONFLICT'):library.action(register(document('CAFE\u0301')))
    changed=register(document('不同名称'),skillId=first['skillId'],expectedVersion=1)
    with pytest.raises(ContractError,match='SKILL_NAME_CHANGED'):library.action(changed)
    assert library.action(register(document('CAFE\u0301'),skillId=first['skillId'],expectedVersion=1))['skill']['version']==2


def test_two_different_registration_operations_cannot_race_the_same_name(library):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from opendirector_backend.modules.skills.service import SkillLibrary
    from opendirector_backend.modules.skills.storage import SkillStore
    gate=Barrier(2)
    def act(_):
        local=SkillLibrary(SkillStore(library.store.path),library.catalog);gate.wait()
        try:return local.action(register())['skill']
        except ContractError as e:return e.code
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(act,range(2)))
    assert sum(isinstance(v,dict) for v in results)==1 and 'SKILL_NAME_CONFLICT' in results
    assert library.listing(query())['total']==1


def test_confirmation_commit_rechecks_name_and_target_version(library):
    request=upload(MARKDOWN.encode(),'anything.md')
    library.preview_import(dict(contractVersion=1,filename=request['filename'],contentBase64=request['contentBase64'],targetSkillId=None))
    saved=library.action(request)['skill']
    request['operationId']=uid()
    with pytest.raises(ContractError,match='SKILL_NAME_CONFLICT'):library.action(request)
    request.update(skillId=saved['skillId'],expectedVersion=1)
    library.action(request);request['operationId']=uid()
    with pytest.raises(ContractError,match='SKILL_VERSION_CONFLICT'):library.action(request)

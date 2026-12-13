from copy import deepcopy
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.composer import resolve_parts, empty_draft, check_parts
from .test_agent_ledger import harness, input_for, bindings, query, uid


def parts():
    node=uid();skill=uid()
    return [dict(type='text',text='根据'),dict(type='reference',nodeId=node,label='文本1',kind='text'),
            dict(type='text',text='修改'),dict(type='reference',nodeId=node,label='文本1',kind='text'),
            dict(type='skill',skillId=skill,version=2,label='镜头规范')]


def test_ordered_input_identity_dedup_and_single_skill():
    value=resolve_parts(parts())
    assert value['text']=='根据【参考：文本1】修改【参考：文本1】【技能：镜头规范】'
    assert len(value['references'])==1 and value['skill']['version']==2
    with pytest.raises(ContractError,match='AGENT_INPUT_INVALID'):resolve_parts(parts()+[parts()[-1]])


def test_structured_draft_cas_and_no_implicit_clear_on_accept(harness):
    _,service,pid,session=harness
    draft=dict(parts=parts(),modelId=None,mode='write')
    saved=service.save_draft(pid,session['sessionId'],draft,session['revision'])
    request=input_for(pid,session)
    service.accept(request,**bindings())
    assert query(harness,'agent.session.get',sessionId=session['sessionId'])['session']['draft']==draft
    with pytest.raises(ContractError,match='VERSION_CONFLICT'):
        service.save_draft(pid,session['sessionId'],empty_draft(),saved['revision'])


@pytest.mark.parametrize('field',['text','references','skill'])
def test_ordered_request_mismatch_is_rejected(field):
    p=parts();value=dict(parts=p,**resolve_parts(p))
    value[field]='其他内容' if field=='text' else [] if field=='references' else None
    with pytest.raises(ContractError,match='AGENT_INPUT_INVALID'):check_parts(value)


def test_plain_input_and_explicit_structured_input_are_distinct_identities(harness):
    _,service,pid,session=harness
    value=input_for(pid,session,'讨论方案')
    service.accept(value,**bindings())
    structured=deepcopy(value);structured['parts']=[dict(type='text',text=value['text'])]
    with pytest.raises(ContractError,match='AGENT_REQUEST_ID_REUSED'):service.accept(structured,**bindings())


def test_old_string_draft_and_unknown_parts_are_rejected(harness):
    _,service,pid,session=harness
    for draft in ['旧字符串草稿',dict(parts=[dict(type='file',path='/tmp/test')],modelId=None,mode='write')]:
        with pytest.raises(ContractError):service.save_draft(pid,session['sessionId'],draft,session['revision'])


def test_thread_returns_latest_window_and_pages_back_without_reordering(harness):
    _,service,pid,session=harness
    ids=[]
    for i in range(5):
        run=service.accept(input_for(pid,session,str(i)),**bindings());ids.append(run['runId'])
        service.transition(pid,run['runId'],'running',expected_revision=run['revision'])
        service.finish(pid,run['runId'],status='succeeded',completion='complete',summary=str(i))
    one=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=None,limit=2)
    two=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=one['nextBefore'],limit=2)
    three=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=two['nextBefore'],limit=2)
    assert [r['runId'] for r in three['items']+two['items']+one['items']]==ids
    assert three['nextBefore'] is None and one['activeRun'] is None

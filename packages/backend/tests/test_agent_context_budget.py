"""Model-aware token accounting, distinct from request and ledger byte guards."""
import importlib.util

import pytest
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_backend.modules.assistant.context import ContextAssembler
from opendirector_backend.modules.assistant.context_budget import ContextBudget,WORKING_INPUT_TOKENS
from opendirector_backend.modules.assistant.rules import encoded,safe_record
from opendirector_backend.modules.models.context_window import context_window,CHAT_OUTPUT_TOKENS

DEEP=dict(providerId='deepseek',modelName='deepseek-flash',url='https://api.deepseek.com')


@pytest.mark.skipif(importlib.util.find_spec('tokenizers') is None,reason='requires Agent tokenizer dependency')
def test_128k_tokens_can_carry_more_than_256kib_of_chinese_and_actual_tools():
    from opendirector_backend.modules.assistant.tools import ToolRegistry
    tools=[dict(type='function',function=dict(name=v['name'],description=v['description'],parameters=v['inputSchema']))
        for v in ToolRegistry(ContractCatalog.builtin()).describe()['tools']]
    messages=[dict(role='user',content='镜头中只有一名米白色宇航服的探索者，缓慢走向远处的蓝色行星。'*3500)]
    assert len(encoded(messages).encode())>256*1024
    assembler=ContextAssembler(None,tools=tools,config=DEEP);assembler.check(messages)
    value=assembler.budget.measure(messages,tools)
    assert value['workingInputTokens']==value['inputTokenLimit']==WORKING_INPUT_TOKENS==128000
    assert value['estimatedInputTokens']<128000 and value['counter']=='deepseek-v4'
    assert value['outputTokenReserve']==CHAT_OUTPUT_TOKENS==16384
    ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:assistant#/$defs/ContextBudget',value)


@pytest.mark.parametrize('changes',[dict(url='https://proxy.example/v1'),dict(modelName='private-alias'),dict(url='http://api.deepseek.com'),dict(url='https://api.deepseek.com:444')])
def test_official_context_window_is_not_assumed_for_other_endpoints_or_aliases(changes):
    config={**DEEP,**changes}
    assert context_window(config) is None
    b=ContextBudget(config)
    assert b.counter=='utf8-upper-bound' and b.measure([])['modelWindowTokens'] is None
    assert b.tokens('你好')>=len('你好'.encode())


def test_model_window_output_and_safety_reserve_can_reduce_working_budget(monkeypatch):
    monkeypatch.setattr('opendirector_backend.modules.assistant.context_budget.context_window',lambda _:dict(tokens=32768,counter='utf8-upper-bound',source='controlled',imageTokens=None))
    b=ContextBudget(DEEP)
    assert b.input_limit==32768-16384-8192==8192
    assembler=ContextAssembler(None,config=DEEP)
    with pytest.raises(ContractError,match='AGENT_CONTEXT_LIMIT'):
        assembler.check([dict(role='user',content='x'*9000)])


@pytest.mark.skipif(importlib.util.find_spec('tokenizers') is None,reason='requires Agent tokenizer dependency')
def test_160_messages_is_not_an_independent_model_limit_but_512_remains_a_record_guard():
    assembler=ContextAssembler(None,config=DEEP)
    messages=[dict(role='user',content='继续核对。') for _ in range(200)]
    assembler.check(messages)
    with pytest.raises(ContractError,match='AGENT_CONTEXT_LIMIT'):assembler.check(messages*3)


@pytest.mark.skipif(importlib.util.find_spec('tokenizers') is None,reason='requires Agent tokenizer dependency')
def test_verified_deepseek_image_bound_is_counted_separately_from_base64():
    b=ContextBudget(DEEP);plain=b.measure([]);images=b.measure([],media_count=3)
    assert images['estimatedInputTokens']-plain['estimatedInputTokens']==3*1024
    assert images['mediaTokenEstimate']==3072
    unknown=ContextBudget(dict(providerId='minimax',modelName='MiniMax-M3.1-Flash',url='https://api.minimax.cn/v1'))
    assert unknown.measure([],media_count=1)['mediaTokenEstimate'] is None


def test_larger_model_step_record_does_not_expand_other_tool_record_limits():
    value=dict(kind='model_step',payload='x'*(2*1024*1024))
    safe_record(value)
    with pytest.raises(ContractError,match='AGENT_RECORD_TOO_LARGE'):safe_record(dict(value,kind='tool_call'))


@pytest.mark.skipif(importlib.util.find_spec('tokenizers') is None,reason='requires Agent tokenizer dependency')
def test_changed_offline_tokenizer_data_is_rejected_before_model_request(monkeypatch):
    from opendirector_backend.modules.assistant import context_budget as module
    module.deepseek_tokenizer.cache_clear()
    try:
        with monkeypatch.context() as scoped:
            scoped.setattr(module,'TOKENIZER_SHA256','0'*64)
            with pytest.raises(ContractError,match='AGENT_CONTEXT_TOKENIZER_INVALID'):ContextBudget(DEEP).tokens('核对')
    finally:module.deepseek_tokenizer.cache_clear()

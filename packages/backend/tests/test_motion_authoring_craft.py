"""Shared prompt contracts guide design dimensions without prescribing a scene."""
from types import SimpleNamespace
import json,re
import pytest
from opendirector_backend.modules.motion.authoring import messages
from opendirector_backend.modules.motion.authoring_craft import design_guidance
from opendirector_backend.modules.motion.generation_contract import configuration
from opendirector_backend.modules.motion.generation_run import MotionGenerationRun
from opendirector_backend.modules.motion.program import RANGES,EASES,SCHEMA
from opendirector_contracts import ContractCatalog


def context(ratio='16:9',duration=8,resolution='720p'):
    config=configuration(dict(ratio=ratio,duration=duration,resolution=resolution),working_document={'id':'00000000-0000-4000-8000-000000000001','revision':1},font_fingerprint='sha256:'+'a'*64)
    return SimpleNamespace(snapshot=dict(configuration=dict(motionGeneration=config,spec=dict(promptParts=[dict(type='text',text='用户指定紫色背景，保留文案。')])),resolvedInputs=[]),check_stop=lambda:None,job=lambda:dict(checkpoint=None))


@pytest.mark.parametrize('ratio',['16:9','9:16','1:1'])
@pytest.mark.parametrize('resolution',['720p','1080p','2K'])
def test_prompt_uses_actual_geometry_and_contract_fields_without_visual_examples(ratio,resolution):
    ctx=context(ratio=ratio,duration=15,resolution=resolution);payload=messages(ctx);text=payload[0]['content']
    assert text.count('第一部分：')==text.count('第二部分：')==1
    fixed=json.loads(text.split('固定生成依据：\n',1)[1]);output=ctx.snapshot['configuration']['motionGeneration']['output']
    assert fixed['output']=={k:output[k] for k in ['width','height','frameRate']}|dict(totalFrames=450)
    assert fixed['authorProtocol']['format']=='motion.author.v1' and 'requiredFields' not in fixed
    assert fixed['tweenRanges']=={k:list(v) for k,v in RANGES.items()} and set(fixed['tweenEases'])==EASES
    assert '合法格式示例' not in text and '信息先行' not in text and '界面卡片' not in text
    assert not re.search(r'#[0-9a-fA-F]{6}',design_guidance('generate'))
    assert payload[1]['content'][0]['text']=='用户指定紫色背景，保留文案。'
    assert '不填resources默认{}' in text


@pytest.mark.parametrize('stage',['generate','continue'])
def test_full_design_considers_dimensions_and_allows_actual_choices(stage):
    text=design_guidance(stage)
    for label in ['表达目标与内容','信息层级','整体布局','文字排版','背景与配色','入场与开场','内容展开与主体动作','节奏与阅读停留','画面演变','退场与结束','首尾承接','可编辑性']:assert label in text
    for rule in ['允许没有独立退场','独立完整画面允许自主设计背景','不要求展示所有能力','未提供上下文时不假定']:assert rule in text
    if stage=='continue':assert '本轮继续创作' in text and '用户明确要求整体重新设计' in text


def test_repair_and_refinement_have_distinct_duties():
    ctx=context();run=MotionGenerationRun(ctx,None,None);feedback=[dict(role='user',content='实际问题与原候选范围')]
    repair=run.request_messages(feedback)[0]['content'];refine=run.request_messages(feedback,purpose='refine')[0]['content']
    assert '本轮技术修复职责' in repair and '本轮视觉优化职责' in refine
    assert '第二部分：分镜设计指导' not in repair+refine
    assert '保持原结果' in refine and '不重新规划背景' in repair
    with pytest.raises(ValueError):design_guidance('unknown')

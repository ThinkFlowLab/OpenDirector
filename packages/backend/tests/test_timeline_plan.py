from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.timeline.fonts import default_style, layout
from opendirector_backend.modules.timeline.plan import compile_plan
from opendirector_backend.modules.timeline.rules import TICKS, default_output


def fixture():
    a,b,c=(str(uuid4()) for _ in range(3))
    assets={a:{'id':a,'metadata':{'duration':{'ticks':2,'ticksPerSecond':1},'hasAudio':True}},b:{'id':b,'metadata':{'duration':{'ticks':4,'ticksPerSecond':1}}},c:{'id':c,'metadata':{}}}
    doc={'data':{'output':default_output(),'outputInitialized':False,'motionTrack':{'id':str(uuid4()),'clips':[]},'visualTrack':{'clips':[{'id':str(uuid4()),'kind':'video','asset':{'assetId':a},'sourceIn':0,'sourceOut':2*TICKS,'volume':.5,'muted':False}]},'audioTracks':[{'muted':False,'volume':.5,'clips':[{'id':str(uuid4()),'asset':{'assetId':b},'sourceIn':0,'sourceOut':4*TICKS,'start':TICKS,'volume':.5,'muted':False}]}]}}
    sub={'data':{'defaultStyle':default_style(),'cues':[{'id':str(uuid4()),'asset':{'assetId':c},'text':'结尾字幕','start':5*TICKS,'end':6*TICKS}]}}
    return doc,sub,assets


def test_plan_black_tail_mixing_and_fixed_subtitle_layout():
    d,s,a=fixture();plan=compile_plan(d,s,a)
    assert plan['duration']==6*TICKS and plan['visualEnd']==2*TICKS
    assert plan['audio'][0]['native'] and plan['audio'][0]['volume']==.5
    assert plan['audio'][1]['volume']==.25 and plan['audio'][1]['start']==TICKS
    assert plan['subtitles'][0]['text']=='结尾字幕' and not plan['issues']
    assert compile_plan(deepcopy(d),deepcopy(s),a)['fingerprint']==plan['fingerprint']
    d['data']['undoStack']=[{'irrelevant':'ui history'}]
    assert compile_plan(d,s,a)['fingerprint']==plan['fingerprint']


def test_unavailable_media_is_visible_as_issue_never_cached_as_valid():
    d,s,a=fixture();bad=next(iter(a))
    plan=compile_plan(d,s,a,availability={bad:'ASSET_DELETED'})
    assert not plan['visual'][0]['available']
    assert any(i['code']=='ASSET_DELETED' for i in plan['issues'])
    assert not compile_plan(d,s,a)['issues']


def test_font_layout_wraps_but_never_silently_truncates():
    style=default_style();output=default_output()
    result=layout('字'*60,output,style)
    assert result['text'].replace('\n','')=='字'*60 and result['text'].count('\n')==1
    with pytest.raises(ContractError,match='SUBTITLE_LAYOUT_OVERFLOW'):
        layout('字'*60,{**output,'width':608,'height':1080},style)
    with pytest.raises(ContractError,match='SUBTITLE_FONT_CHANGED'):
        layout('字幕',output,{**style,'fontFingerprint':'sha256:'+'0'*64})


def test_pure_audio_or_subtitles_keeps_total_duration():
    d,s,a=fixture();d['data']['visualTrack']['clips']=[]
    assert compile_plan(d,s,a)['duration']==6*TICKS
    d['data']['audioTracks']=[]
    assert compile_plan(d,s,a)['duration']==6*TICKS
    s['data']['cues']=[]
    assert compile_plan(d,s,a)['duration']==0


def test_visual_track_gain_and_mute_affect_native_audio_and_fingerprint():
    d,s,a=fixture();before=compile_plan(d,s,a)
    d['data']['visualTrack'].update(volume=.4,muted=False)
    adjusted=compile_plan(d,s,a)
    assert adjusted['audio'][0]['volume']==pytest.approx(.2)
    assert adjusted['audio'][1]==before['audio'][1]
    assert adjusted['fingerprint']!=before['fingerprint']
    d['data']['visualTrack']['muted']=True
    assert compile_plan(d,s,a)['audio'][0]['muted'] is True
    # Old documents/versions with no track gain retain their original sound.
    d['data']['visualTrack'].pop('volume');d['data']['visualTrack'].pop('muted')
    assert compile_plan(d,s,a)==before

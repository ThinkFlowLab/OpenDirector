from io import BytesIO
from uuid import uuid4

import pytest
from opendirector_local.bootstrap import create_runtime
from .test_node_content import create, request, version, text_request, current


@pytest.fixture
def runtime():
    r=create_runtime(); yield r
    r.archives.close();r.processes.shutdown();r.projects.close_all()


def make(r,pid):
    receipt=r.commands.submit(request(pid,'timeline.create',{'position':{'x':300,'y':200}}),origin='cli')
    assert receipt['outcome']=='applied',receipt
    return receipt['location']['nodeId']


def get(r,pid,nid):
    return r.queries.execute({'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':nid}})


def edit(r,pid,nid,operation,extra=(),baseline=None):
    data=baseline or get(r,pid,nid)
    return r.commands.submit(request(pid,'timeline.edit',{'nodeId':nid,'operation':operation},[*data['expectedVersions'],*extra]),origin='cli')


def assert_ok(receipt):
    assert receipt['outcome']=='applied',receipt


def source(r,pid,text='字幕'):
    _,n=create(r,'text',pid)
    assert_ok(r.commands.submit(text_request(pid,n,text)))
    return current(r,pid,n['id'])


def test_create_add_text_version_freeze_undo_reopen_redo(runtime):
    r=runtime;pid=r.projects.create('时间线')['id'];nid=make(r,pid);n=source(r,pid)
    original=get(r,pid,nid)
    assert original['duration']==0
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    added=get(r,pid,nid);cue=added['subtitle']['data']['cues'][0]
    assert cue['text']=='字幕' and added['duration']==3*35280000
    assert cue['source']['resultVersionId']==n['currentResultVersionId']
    assert_ok(r.commands.submit(text_request(pid,n,'新的正文')))
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['text']=='字幕'
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    r.projects.close(pid)
    assert get(r,pid,nid)['subtitle']['data']['cues']==[]
    assert_ok(edit(r,pid,nid,{'key':'redo'}))
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['id']==cue['id']


def test_reject_invalid_text_atomic_conflict_and_replay(runtime):
    r=runtime;pid=r.projects.create('时间线')['id'];nid=make(r,pid);n=source(r,pid,'长'*61)
    before=get(r,pid,nid)
    rejected=edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)])
    assert rejected['outcome']=='rejected' and rejected['error']['code']=='SUBTITLE_TOO_LONG'
    assert get(r,pid,nid)['document']==before['document']
    cmd=request(pid,'timeline.edit',{'nodeId':nid,'operation':{'key':'track.add'}},before['expectedVersions'])
    receipt=r.commands.submit(cmd);assert_ok(receipt)
    assert r.commands.submit(cmd)==receipt
    conflict=edit(r,pid,nid,{'key':'track.add'},baseline=before)
    assert conflict['error']['code']=='VERSION_CONFLICT'
    assert len(get(r,pid,nid)['document']['data']['audioTracks'])==1


def test_subtitle_timing_overlap_repeated_use_and_source_remove(runtime):
    r=runtime;pid=r.projects.create('时间线')['id'];nid=make(r,pid);n=source(r,pid)
    for _ in range(2):assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    q=get(r,pid,nid);cues=q['subtitle']['data']['cues']
    assert len(cues)==2 and q['duration']==6*35280000
    bad=edit(r,pid,nid,{'key':'move','clipId':cues[1]['id'],'start':0})
    assert bad['error']['code']=='INVALID_SUBTITLE_INTERVAL'
    assert len(get(r,pid,nid)['subtitle']['data']['cues'])==2
    bad=edit(r,pid,nid,{'key':'source.remove','sourceNodeId':n['id'],'confirmedCount':1})
    assert bad['error']['code']=='IMPACT_CHANGED'
    assert_ok(edit(r,pid,nid,{'key':'source.remove','sourceNodeId':n['id'],'confirmedCount':2}))
    assert not get(r,pid,nid)['subtitle']['data']['cues']
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    assert len(get(r,pid,nid)['subtitle']['data']['cues'])==2


def test_track_reorder_and_locked_timeline(runtime):
    r=runtime;pid=r.projects.create('时间线')['id'];nid=make(r,pid)
    for _ in range(2): assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    tracks=get(r,pid,nid)['document']['data']['audioTracks']
    assert_ok(edit(r,pid,nid,{'key':'track.reorder','trackId':tracks[1]['id'],'index':0}))
    assert get(r,pid,nid)['document']['data']['audioTracks'][0]['id']==tracks[1]['id']
    n=get(r,pid,nid)['node']
    assert_ok(r.commands.submit(request(pid,'node.set_lock',{'nodeId':nid,'locked':True},[version(n)])))
    bad=edit(r,pid,nid,{'key':'track.add'})
    assert bad['error']['code']=='NODE_LOCKED'


def test_image_order_size_trim_and_deleted_source_retains_fixed_clip(runtime):
    from .test_text_generation import imported
    from .test_node_content import png
    r=runtime;pid=r.projects.create('画面编排')['id'];nid=make(r,pid)
    a=imported(r,pid,'image',png(120,80),'wide.png')
    b=imported(r,pid,'image',png(80,120),'tall.png')
    for n in [current(r,pid,a['id']),current(r,pid,b['id'])]: assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    q=get(r,pid,nid);clips=q['document']['data']['visualTrack']['clips']
    assert q['document']['data']['output']['width']==120
    assert_ok(edit(r,pid,nid,{'key':'reorder','clipId':clips[1]['id'],'index':0}))
    assert get(r,pid,nid)['document']['data']['output']['width']==80
    assert edit(r,pid,nid,{'key':'split','clipId':clips[1]['id'],'position':35280000})['error']['code']=='TIMELINE_SPLIT_UNSUPPORTED'
    assert_ok(edit(r,pid,nid,{'key':'trim_left','clipId':clips[1]['id'],'position':35280000}))
    assert get(r,pid,nid)['duration']==5*35280000
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[a['id']]}})['impact']
    assert_ok(r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[a['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])))
    assert len(get(r,pid,nid)['document']['data']['visualTrack']['clips'])==2
    assert_ok(edit(r,pid,nid,{'key':'remove','clipId':clips[1]['id']}))
    assert get(r,pid,nid)['document']['data']['output']['width']==120
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    assert get(r,pid,nid)['document']['data']['output']['width']==80


def test_audio_append_split_cross_track_conflict_and_trim(runtime):
    import wave
    from .test_text_generation import imported
    r=runtime;pid=r.projects.create('声音编排')['id'];nid=make(r,pid)
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(48000);f.writeframes(b'\0\0'*96000)
    n=imported(r,pid,'audio',body.getvalue(),'voice.wav')
    n=current(r,pid,n['id'])
    for _ in range(2):assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    q=get(r,pid,nid);track=q['document']['data']['audioTracks'][0]
    assert [c['start'] for c in track['clips']]==[0,2*35280000]
    first=track['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'split','clipId':first['id'],'position':35280000}))
    assert len(get(r,pid,nid)['document']['data']['audioTracks'][0]['clips'])==3
    assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    q=get(r,pid,nid);target=q['document']['data']['audioTracks'][1]
    assert_ok(edit(r,pid,nid,{'key':'move','clipId':first['id'],'start':0,'trackId':target['id']}))
    other=q['document']['data']['audioTracks'][0]['clips'][1]
    bad=edit(r,pid,nid,{'key':'move','clipId':other['id'],'start':0,'trackId':target['id']})
    assert bad['error']['code']=='AUDIO_TRACK_OVERLAP'
    assert_ok(edit(r,pid,nid,{'key':'trim_left','clipId':first['id'],'position':35280000//2}))
    moved=get(r,pid,nid)['document']['data']['audioTracks'][1]['clips'][0]
    assert moved['start']==35280000//2 and moved['sourceIn']==35280000//2
    assert get(r,pid,nid)['duration']==4*35280000


def test_video_split_trim_and_shorter_source_update_is_rejected(runtime,tmp_path):
    import subprocess
    from .test_text_generation import imported
    r=runtime;pid=r.projects.create('视频编排')['id'];nid=make(r,pid)
    path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=30:d=2',
                    '-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.mp4');n=current(r,pid,n['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    clip=get(r,pid,nid)['document']['data']['visualTrack']['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'split','clipId':clip['id'],'position':35280000}))
    q=get(r,pid,nid);clips=q['document']['data']['visualTrack']['clips']
    assert clips[0]['sourceOut']==clips[1]['sourceIn']==35280000
    assert q['duration']==2*35280000
    assert_ok(edit(r,pid,nid,{'key':'trim_right','clipId':clips[0]['id'],'position':35280000//2}))
    assert get(r,pid,nid)['duration']==3*35280000//2
    short=tmp_path/'short.mp4'
    subprocess.run(['ffmpeg','-v','error','-i',str(path),'-t','0.25','-c:v','libx264','-threads','1',str(short)],check=True,capture_output=True)
    upload=r.assets.upload(pid,'video',BytesIO(short.read_bytes()))
    assert_ok(r.commands.submit(request(pid,'node.import_file',{'nodeId':n['id'],'importToken':upload['importToken'],
        'name':'short.mp4','incomingPolicy':'reject','impactFingerprint':None},[version(n)])))
    n=current(r,pid,n['id']);before=get(r,pid,nid)
    bad=edit(r,pid,nid,{'key':'source.update','clipId':clips[1]['id']},[version(n)])
    assert bad['error']['code']=='SOURCE_OUT_OF_BOUNDS'
    assert get(r,pid,nid)['document']==before['document']


def test_atomic_audio_left_boundary_updates_source_and_timeline_start(runtime):
    import wave
    from .test_text_generation import imported
    from .test_node_content import current
    r=runtime;pid=r.projects.create('音频边界原子保存')['id'];nid=make(r,pid);body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setparams((1,2,48000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*96000)
    n=imported(r,pid,'audio',body.getvalue(),'voice.wav');n=current(r,pid,n['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    q=get(r,pid,nid);clip=q['document']['data']['audioTracks'][0]['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':35280000,'sourceOut':70560000,'start':35280000}))
    after=get(r,pid,nid);assert after['document']['revision']==q['document']['revision']+1
    c=after['document']['data']['audioTracks'][0]['clips'][0]
    assert c['start']==c['sourceIn']==35280000
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    restored=get(r,pid,nid)['document']['data']['audioTracks'][0]['clips'][0]
    assert restored['start']==restored['sourceIn']==0


def test_visual_track_volume_persists_undo_and_audio_track_limit_is_public(runtime):
    r=runtime;pid=r.projects.create('轨道控制')['id'];nid=make(r,pid)
    b=get(r,pid,nid);track=b['document']['data']['visualTrack']
    assert b['capabilities']['maxAudioTracks']==3
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':track['id'],'volume':.4,'muted':True}))
    assert get(r,pid,nid)['document']['data']['visualTrack']['volume']==.4
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    assert get(r,pid,nid)['document']['data']['visualTrack']['volume']==1
    assert_ok(edit(r,pid,nid,{'key':'redo'}))
    for _ in range(3):assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    b=get(r,pid,nid);bad=edit(r,pid,nid,{'key':'track.add'})
    assert bad['error']['code']=='AUDIO_TRACK_LIMIT'
    assert get(r,pid,nid)['document']==b['document']
    identity=b['document']['data']['audioTracks'][0]['id']
    assert_ok(edit(r,pid,nid,{'key':'track.remove','trackId':identity}))
    assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    r.projects.close(pid)
    q=get(r,pid,nid)
    assert len(q['document']['data']['audioTracks'])==3
    assert q['document']['data']['visualTrack']['muted'] is True


def audio_source(r,pid,name='voice.wav'):
    import wave
    from .test_text_generation import imported
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(48000);f.writeframes(b'\0\0'*96000)
    return current(r,pid,imported(r,pid,'audio',body.getvalue(),name)['id'])


@pytest.mark.parametrize('removed_index',[0,1,2])
def test_track_names_follow_order_delete_add_undo_and_reopen(runtime,removed_index):
    r=runtime;pid=r.projects.create('连续音轨编号')['id'];nid=make(r,pid)
    for _ in range(3):assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    tracks=get(r,pid,nid)['document']['data']['audioTracks'];ids=[t['id'] for t in tracks]
    assert [t['name'] for t in tracks]==['音频1','音频2','音频3']
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':ids[1],'volume':.4,'muted':True}))
    before=get(r,pid,nid)
    assert_ok(edit(r,pid,nid,{'key':'track.remove','trackId':ids[removed_index]}))
    removed=get(r,pid,nid);remaining=removed['document']['data']['audioTracks']
    assert [t['id'] for t in remaining]==[v for i,v in enumerate(ids) if i!=removed_index]
    assert [t['name'] for t in remaining]==['音频1','音频2']
    assert removed['document']['revision']==before['document']['revision']+1
    assert_ok(edit(r,pid,nid,{'key':'undo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==before['document']['data']['audioTracks']
    assert_ok(edit(r,pid,nid,{'key':'redo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==remaining
    assert_ok(edit(r,pid,nid,{'key':'track.add'}));added=get(r,pid,nid)['document']['data']['audioTracks']
    assert [t['name'] for t in added]==['音频1','音频2','音频3'];assert len({t['id'] for t in added})==3
    assert edit(r,pid,nid,{'key':'track.add'})['error']['code']=='AUDIO_TRACK_LIMIT'
    assert_ok(edit(r,pid,nid,{'key':'track.reorder','trackId':added[-1]['id'],'index':0}))
    ordered=get(r,pid,nid)['document']['data']['audioTracks']
    assert [t['id'] for t in ordered]==[added[-1]['id'],*[t['id'] for t in remaining]]
    assert [t['name'] for t in ordered]==['音频1','音频2','音频3']
    if removed_index!=1:
        track=next(t for t in ordered if t['id']==ids[1]);assert track['muted'] and track['volume']==.4
    r.projects.close(pid);assert get(r,pid,nid)['document']['data']['audioTracks']==ordered


def test_deleting_last_audio_clip_cleans_only_emptied_track_as_one_undo(runtime):
    r=runtime;pid=r.projects.create('删除片段清理空轨')['id'];nid=make(r,pid);n=audio_source(r,pid)
    for _ in range(2):assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    for _ in range(2):assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    tracks=get(r,pid,nid)['document']['data']['audioTracks'];filled=tracks[0];empty_ids=[t['id'] for t in tracks[1:]]
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':filled['id'],'volume':1.6,'muted':True}))
    assert_ok(edit(r,pid,nid,{'key':'remove','clipId':filled['clips'][0]['id']}))
    before=get(r,pid,nid);assert len(before['document']['data']['audioTracks'])==3
    assert_ok(edit(r,pid,nid,{'key':'remove','clipId':filled['clips'][1]['id']}))
    after=get(r,pid,nid);remaining=after['document']['data']['audioTracks']
    assert [t['id'] for t in remaining]==empty_ids
    assert [t['name'] for t in remaining]==['音频1','音频2']
    assert after['document']['revision']==before['document']['revision']+1
    assert_ok(edit(r,pid,nid,{'key':'undo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==before['document']['data']['audioTracks']
    assert_ok(edit(r,pid,nid,{'key':'redo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==remaining
    assert_ok(edit(r,pid,nid,{'key':'track.add'}));assert [t['name'] for t in get(r,pid,nid)['document']['data']['audioTracks']]==['音频1','音频2','音频3']


def test_source_remove_cleans_multiple_affected_tracks_preserves_empty_and_other_source(runtime):
    r=runtime;pid=r.projects.create('来源删除与空轨')['id'];nid=make(r,pid);a=audio_source(r,pid,'a.wav');b=audio_source(r,pid,'b.wav')
    for _ in range(3):assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    ids=[t['id'] for t in get(r,pid,nid)['document']['data']['audioTracks']]
    for track in ids[:2]:assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':a['id'],'trackId':track},[version(a)]))
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':b['id'],'trackId':ids[1]},[version(b)]))
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':ids[1],'volume':.3,'muted':True}))
    before=get(r,pid,nid);snapshot=r.projects.read(pid)
    bad=edit(r,pid,nid,{'key':'source.remove','sourceNodeId':a['id'],'confirmedCount':1})
    assert bad['error']['code']=='IMPACT_CHANGED';assert get(r,pid,nid)['document']==before['document']
    assert_ok(edit(r,pid,nid,{'key':'source.remove','sourceNodeId':a['id'],'confirmedCount':2}))
    after=get(r,pid,nid);tracks=after['document']['data']['audioTracks']
    assert [t['id'] for t in tracks]==ids[1:];assert [t['name'] for t in tracks]==['音频1','音频2']
    assert tracks[0]['clips']==[before['document']['data']['audioTracks'][1]['clips'][1]]
    assert tracks[0]['clips'][0]['start']==2*35280000 and tracks[0]['volume']==.3 and tracks[0]['muted']
    assert tracks[1]['clips']==[];assert after['document']['revision']==before['document']['revision']+1
    saved=r.projects.read(pid);assert saved['assets']==snapshot['assets'] and saved['resultVersions']==snapshot['resultVersions']
    assert_ok(edit(r,pid,nid,{'key':'undo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==before['document']['data']['audioTracks']
    assert_ok(edit(r,pid,nid,{'key':'redo'}));assert get(r,pid,nid)['document']['data']['audioTracks']==tracks
    # A second source deletion removes the last occupied track, but keeps the manual empty track.
    assert_ok(edit(r,pid,nid,{'key':'source.remove','sourceNodeId':b['id'],'confirmedCount':1}))
    assert [t['id'] for t in get(r,pid,nid)['document']['data']['audioTracks']]==[ids[2]]


def test_cross_track_move_preserves_empty_origin_and_zero_track_add_restarts_at_one(runtime):
    r=runtime;pid=r.projects.create('保留移动空轨')['id'];nid=make(r,pid);n=audio_source(r,pid)
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    assert_ok(edit(r,pid,nid,{'key':'track.add'}));before=get(r,pid,nid)['document']['data']['audioTracks'];clip=before[0]['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'move','clipId':clip['id'],'trackId':before[1]['id'],'start':0}))
    tracks=get(r,pid,nid)['document']['data']['audioTracks']
    assert [t['id'] for t in tracks]==[t['id'] for t in before] and tracks[0]['clips']==[]
    assert tracks[1]['clips']==[clip]
    assert_ok(edit(r,pid,nid,{'key':'remove','clipId':clip['id']}));remaining=get(r,pid,nid)['document']['data']['audioTracks']
    assert len(remaining)==1 and remaining[0]['id']==before[0]['id'] and remaining[0]['name']=='音频1'
    assert_ok(edit(r,pid,nid,{'key':'track.remove','trackId':remaining[0]['id']}));assert get(r,pid,nid)['document']['data']['audioTracks']==[]
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    assert get(r,pid,nid)['document']['data']['audioTracks'][0]['name']=='音频1'

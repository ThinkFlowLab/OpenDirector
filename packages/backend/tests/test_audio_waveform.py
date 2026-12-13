from copy import deepcopy
from io import BytesIO
import math
import struct
import subprocess
from uuid import uuid4
import wave

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime


def audio_bytes(channels=1):
    buffer=BytesIO()
    with wave.open(buffer,'wb') as output:
        output.setparams((channels,2,8000,0,'NONE','not compressed'))
        for i in range(8000):
            value=0 if i<4000 else int(16383*math.sin(math.tau*440*i/8000))
            output.writeframesraw(struct.pack('<'+'h'*channels,*([value] if channels==1 else [value,-value])))
    return buffer.getvalue()


@pytest.fixture
def runtime():
    r=create_runtime()
    yield r
    r.processes.shutdown();r.projects.close_all()


def imported(r,body,kind='audio',pid=None):
    pid=pid or r.projects.create('波形验证')['id']
    def submit(key,payload,versions=()):
        return r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),
            'command':key,'payload':payload,'expectedVersions':list(versions)})
    out=submit('node.create',{'kind':kind,'title':'audio','position':{'x':0,'y':0}})
    nid=out['location']['nodeId'];upload=r.assets.upload(pid,kind,BytesIO(body))
    out=submit('asset.register_file',{'nodeId':nid,'importToken':upload['importToken'],'name':'audio'},
        [{'objectType':'node','id':nid,'revision':1}])
    assert out['outcome']=='applied',out
    return pid,out['changes'][0]['id']


@pytest.mark.parametrize('channels',[1,2])
def test_real_waveform_silence_peaks_cache_reuse_and_missing_source(runtime,monkeypatch,channels):
    r=runtime;body=audio_bytes(channels);pid,aid=imported(r,body);before=r.projects.read(pid)
    result=r.waveforms.read(pid,aid);data=result['waveform'];peaks=data['peaks']
    assert 490<=len(peaks)<=512 and max(peaks[:249])==0
    assert all(.49<v<.51 for v in peaks[251:])  # Opposite stereo phases must not cancel.
    assert result['projectId']==pid and result['assetId']==aid and data['duration']=={'ticks':1,'ticksPerSecond':1}
    assert r.projects.read(pid)==before
    def forbidden(*args):raise AssertionError('Cached audio decoded again')
    monkeypatch.setattr(r.waveforms.extractor,'extract',forbidden)
    assert r.waveforms.read(pid,aid)==result
    _,other=imported(r,body,pid=pid)
    reused=r.waveforms.read(pid,other)
    assert reused['assetId']==other and reused['waveform']==data
    (r.projects.store.directory(pid)/'assets'/aid).unlink()
    with pytest.raises(ContractError,match='ASSET_FILE_MISSING'):r.waveforms.read(pid,aid)


def test_corrupt_cache_regenerates_and_failed_analysis_does_not_change_project(runtime,monkeypatch):
    r=runtime;pid,aid=imported(r,audio_bytes());before=r.projects.read(pid)
    first=r.waveforms.read(pid,aid);cache=next(r.waveforms.cache.glob('*.json'));cache.write_text('{broken')
    assert r.waveforms.read(pid,aid)==first
    cache.unlink()
    def fail(*args):raise ContractError('WAVEFORM_UNAVAILABLE','simulated preview failure')
    monkeypatch.setattr(r.waveforms.extractor,'extract',fail)
    with pytest.raises(ContractError,match='WAVEFORM_UNAVAILABLE'):r.waveforms.read(pid,aid)
    assert r.projects.read(pid)==before
    content=r.assets.open_content(pid,aid)
    try:assert content.handle.read()==audio_bytes()
    finally:content.close()


def test_waveform_rejects_non_audio_and_invalid_peaks(runtime):
    r=runtime;pid,aid=imported(r,b'text','text')
    with pytest.raises(ContractError,match='ASSET_KIND_MISMATCH'):r.waveforms.read(pid,aid)
    valid={'algorithm':'peak-v1-512','fingerprint':'sha256:'+'0'*64,'duration':{'ticks':1,'ticksPerSecond':1},'peaks':[0,.5,1]}
    schema='urn:opendirector:contracts:v1:files#/$defs/AudioWaveformData'
    r.nodes.catalog.validate(schema,valid)
    for invalid in [[],[-.1],[1.1],[0]*513,[float('nan')]]:
        value=deepcopy(valid);value['peaks']=invalid
        with pytest.raises(ContractError):r.nodes.catalog.validate(schema,value)


def test_waveform_timeout_uses_owned_runner_and_keeps_preview_error_separate(runtime,monkeypatch):
    r=runtime;pid,aid=imported(r,audio_bytes());before=r.projects.read(pid)
    def timeout(arguments,seconds):raise subprocess.TimeoutExpired(arguments,seconds)
    monkeypatch.setattr(r.processes,'run',timeout)
    with pytest.raises(ContractError,match='WAVEFORM_TIMEOUT'):r.waveforms.read(pid,aid)
    assert r.projects.read(pid)==before and not list(r.waveforms.cache.glob('*.json'))

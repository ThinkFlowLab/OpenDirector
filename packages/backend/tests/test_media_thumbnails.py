from concurrent.futures import ThreadPoolExecutor
import struct
import subprocess

import pytest
from opendirector_contracts import ContractError
from .test_audio_waveform import runtime,imported
from .test_node_content import png


@pytest.mark.parametrize('kind',['image','video'])
def test_real_still_is_bounded_shared_readonly_and_never_masks_missing_content(runtime,tmp_path,monkeypatch,kind):
    r=runtime;body=png(1800,1200)
    if kind=='video':
        video=tmp_path/'source.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=1280x720:r=25:d=0.5',
            '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(video)],check=True,capture_output=True,timeout=20)
        body=video.read_bytes()
    pid,aid=imported(r,body,kind);before=r.projects.read(pid)
    original=r.thumbnails.extractor.extract;calls=[]
    def counted(path):calls.append(path);return original(path)
    monkeypatch.setattr(r.thumbnails.extractor,'extract',counted)
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:r.thumbnails.read(pid,aid),range(2)))
    data,key=results[0];assert results[1]==results[0] and len(calls)==1
    width,height=struct.unpack('>II',data[16:24]);assert max(width,height)==512
    assert 0<min(width,height)<=512
    if kind=='image':assert len(data)<len(body)
    assert r.projects.read(pid)==before
    source=r.projects.store.directory(pid)/'assets'/aid
    assert source.read_bytes()==body
    source.unlink()
    with pytest.raises(ContractError,match='ASSET_FILE_MISSING'):r.thumbnails.read(pid,aid)
    asset=next(a for a in before['assets'] if a['id']==aid)
    r.thumbnails.purge(pid,[asset]);assert not list(r.thumbnails.cache.glob('*.png'))


def test_broken_thumbnail_cache_is_disposable_and_original_corruption_is_reported(runtime):
    r=runtime;pid,aid=imported(r,png(120,80),'image');data,key=r.thumbnails.read(pid,aid)
    path=r.thumbnails.cache/(key+'.png');path.write_bytes(b'broken')
    assert r.thumbnails.read(pid,aid)[0]==data
    source=r.projects.store.directory(pid)/'assets'/aid;source.write_bytes(b'broken source')
    with pytest.raises(ContractError,match='ASSET_FILE_CORRUPT'):r.thumbnails.read(pid,aid)

"""Verified video frame timing and regenerable, bounded preview images."""
from bisect import bisect_right
from fractions import Fraction
from threading import RLock
import json
import shutil
from opendirector_contracts import ContractError
from .operations import TICKS,duration

class VideoFrames:
    def __init__(self,assets,runner,cache,*,ffprobe=None,ffmpeg=None):
        self.assets,self.runner,self.cache=assets,runner,cache;self.lock=RLock()
        self.ffprobe=ffprobe or shutil.which('ffprobe');self.ffmpeg=ffmpeg or shutil.which('ffmpeg')
        self._indices={}

    def timing(self,pid,aid):
        with self.lock:
            content=self.assets.open_content(pid,aid)
            try:
                if not content.metadata['mimeType'].startswith('video/'):raise ContractError('EDIT_SOURCE_KIND','只有视频支持帧查询。')
                key=content.fingerprint;cached=self._indices.get(key)
                if cached is None:
                    if not self.ffprobe:raise ContractError('MEDIA_TOOL_UNAVAILABLE','未找到 ffprobe。')
                    source=self.assets.projects.store.directory(pid)/'assets'/aid
                    result=self.runner.run([self.ffprobe,'-v','error','-protocol_whitelist','file','-select_streams','v:0',
                        '-show_entries','frame=best_effort_timestamp_time:format=start_time','-of','json',str(source)],120)
                    if result.returncode:raise ContractError('INVALID_MEDIA',result.stderr.decode(errors='replace'))
                    total=int(duration(content.metadata)*TICKS)
                    data=json.loads(result.stdout)
                    stamps=[Fraction(frame['best_effort_timestamp_time']) for frame in data.get('frames',[]) if frame.get('best_effort_timestamp_time') not in (None,'N/A')]
                    start=data.get('format',{}).get('start_time')
                    origin=Fraction(start) if start not in (None,'N/A') else (stamps[0] if stamps else Fraction(0))
                    values=[int((stamp-origin)*TICKS) for stamp in stamps if 0<=(stamp-origin)*TICKS<total]
                    cached={'positions':sorted(set(values)),'sourceOffsetTicks':int(origin*TICKS)}
                    if not cached['positions']:raise ContractError('INVALID_MEDIA','视频中没有可解码画面。')
                    if len(self._indices)>=16:self._indices.pop(next(iter(self._indices)))
                    self._indices[key]=cached
                return {'contractVersion':1,'projectId':pid,'assetId':aid,'fingerprint':key,'ticksPerSecond':TICKS,**cached}
            finally:content.close()

    def preview(self,pid,aid,tick):
        timing=self.timing(pid,aid);positions=timing['positions']
        if tick not in positions:raise ContractError('SOURCE_OUT_OF_BOUNDS','请选择视频中的实际帧。')
        with self.lock:
            content=self.assets.open_content(pid,aid)
            try:
                key=timing['fingerprint'].removeprefix('sha256:')+'-'+str(tick)+'-frame-v1';path=self.cache/(key+'.png')
                try:
                    with self.assets.files.read(path) as f:data=f.read(3*1024**2+1)
                    if len(data)>3*1024**2 or not data.startswith(b'\x89PNG'):raise ValueError()
                    return data,key
                except (OSError,ContractError,ValueError):pass
                source=self.assets.projects.store.directory(pid)/'assets'/aid
                if not self.ffmpeg:raise ContractError('MEDIA_TOOL_UNAVAILABLE','未找到 ffmpeg。')
                result=self.runner.run([self.ffmpeg,'-v','error','-nostdin','-threads','1','-filter_threads','1','-protocol_whitelist','file','-i',str(source),
                    '-ss',str(tick/TICKS),'-frames:v','1','-vf','scale=trunc(iw*sar):ih,setsar=1,scale=320:320:force_original_aspect_ratio=decrease','-threads','1','-f','image2pipe','-c:v','png','pipe:1'],120)
                if result.returncode or not result.stdout.startswith(b'\x89PNG'):raise ContractError('MEDIA_PREVIEW_FAILED',result.stderr.decode(errors='replace') or '取帧预览失败。')
                data=result.stdout
                checked=self.assets.open_content(pid,aid);checked.close()
                try:
                    self.cache.parent.mkdir(parents=True,exist_ok=True);self.assets.files.directory(self.cache)
                    if path.exists():self.assets.files.remove(path)
                    self.assets.files.write_once(path,data)
                    entries=sorted(self.cache.glob('*-frame-v1.png'),key=lambda p:p.stat().st_mtime)
                    for old in entries[:-256]:self.assets.files.remove(old)
                except (OSError,ContractError):pass
                return data,key
            finally:content.close()

    def purge(self,pid,assets):
        for asset in assets:
            fingerprint=asset['fingerprint'];self._indices.pop(fingerprint,None)
            if self.cache.exists():
                for path in self.cache.glob(fingerprint.removeprefix('sha256:')+'-*-frame-v1.png'):
                    try:self.assets.files.remove(path)
                    except (OSError,ContractError):pass

    def normalize(self,pid,aid,operation):
        from copy import deepcopy
        op=deepcopy(operation);positions=self.timing(pid,aid)['positions']
        def actual(t):return positions[max(0,bisect_right(positions,t)-1)]
        if op['key']=='video.extract_frames':op['positions']=[actual(t) for t in op['positions']]
        elif op['key']=='media.trim':
            op['sourceIn']=actual(op['sourceIn'])
            # Exclusive right endpoint remains the selected frame boundary (or the source end).
            content=self.assets.open_content(pid,aid)
            try:total=int(duration(content.metadata)*TICKS)
            finally:content.close()
            if op['sourceOut']<total:op['sourceOut']=actual(op['sourceOut'])
        return op

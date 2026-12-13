"""Content-based media facts. Formats are explicit and the probe is replaceable."""
from fractions import Fraction
from math import isfinite,isclose
import json
from pathlib import Path
import shutil
import subprocess
from typing import Protocol

from opendirector_contracts import ContractCatalog,ContractError


class MediaProbe(Protocol):
    def describe(self,path:Path,kind:str,size:int,*,browser_only:bool=False,check=None) -> dict: ...


def display_aspect_ratio(stream):
    ratio=Fraction(int(stream['width']),int(stream['height']))
    sar=Fraction(str(stream.get('sample_aspect_ratio','1:1')).replace(':','/')) if stream.get('sample_aspect_ratio') not in (None,'N/A','0:1','0/1') else Fraction(1)
    if sar<=0:raise ValueError('Invalid pixel aspect ratio')
    ratio*=sar
    rotation=next((s['rotation'] for s in stream.get('side_data_list',[]) if 'rotation' in s),stream.get('tags',{}).get('rotate',0))
    angle=float(rotation)
    if not isfinite(angle) or not isclose(angle/90,round(angle/90),abs_tol=1e-6):raise ValueError('Unsupported visual rotation')
    if round(angle/90)%2:ratio=1/ratio
    return {'numerator':ratio.numerator,'denominator':ratio.denominator}


def display_dimensions(stream):
    width,height=Fraction(int(stream['width'])),Fraction(int(stream['height']))
    sar=stream.get('sample_aspect_ratio')
    if sar not in (None,'N/A','0:1','0/1'):width*=Fraction(str(sar).replace(':','/'))
    rotation=next((s['rotation'] for s in stream.get('side_data_list',[]) if 'rotation' in s),stream.get('tags',{}).get('rotate',0))
    if round(float(rotation)/90)%2:width,height=height,width
    return {'width':float(width),'height':float(height)}


class FFprobeMediaProbe:
    def __init__(self,executable=None,timeout=30,runner=None,*,catalog=None):
        self.executable=executable or shutil.which('ffprobe')
        self.timeout=timeout
        self.runner=runner
        self._codec_policy=(catalog or ContractCatalog.shared_builtin()).schema(
            'urn:opendirector:contracts:v1:files#/$defs/FileImportPolicy')['const']['codecs']

    def describe(self,path,kind,size,*,browser_only=False,check=None):
        if kind=='motion':
            from ..modules.motion.program import inspect_bytes, MAX_BYTES
            with path.open('rb') as handle:
                return inspect_bytes(handle.read(MAX_BYTES+1))
        if kind=='text':
            # Strict UTF-8 and plain text; MIME and extension supplied by a client are not authoritative.
            import codecs
            decoder=codecs.getincrementaldecoder('utf-8')('strict')
            try:
                with path.open('rb') as handle:
                    while chunk:=handle.read(1024*1024):
                        if b'\0' in chunk:raise UnicodeError('NUL in text')
                        decoder.decode(chunk)
                    decoder.decode(b'',final=True)
            except UnicodeError as error:
                raise ContractError('INVALID_MEDIA','Expected plain UTF-8 text') from error
            return {'mimeType':'text/plain','sizeBytes':size,'encoding':'utf-8','format':'plain'}
        if not self.executable:raise ContractError('MEDIA_TOOL_UNAVAILABLE','ffprobe was not found')
        try:
            allowed={'image':'png_pipe,jpeg_pipe,webp_pipe','video':'mov,matroska,webm','audio':'wav,mp3,ogg,flac'}
            arguments=[self.executable,'-v','error','-protocol_whitelist','file','-format_whitelist',allowed[kind],'-show_streams','-show_format']
            if kind=='image':arguments+=['-show_frames','-read_intervals','%+#1']
            arguments+=['-of','json',str(path)]
            result=self.runner.run(arguments,self.timeout,**({'check':check} if check else {})) if self.runner else subprocess.run(arguments,capture_output=True,timeout=self.timeout,check=False)
        except subprocess.TimeoutExpired as error:
            raise ContractError('MEDIA_PROBE_TIMEOUT','Media probing timed out') from error
        except OSError as error:
            raise ContractError('MEDIA_TOOL_UNAVAILABLE','ffprobe could not be started') from error
        if result.returncode or result.stderr.strip():raise ContractError('INVALID_MEDIA','Media could not be probed')
        try:
            data=json.loads(result.stdout)
            streams=data['streams']
            visual=next((s for s in streams if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')),None)
            audio=next((s for s in streams if s.get('codec_type')=='audio'),None)
            container=data.get('format',{}).get('format_name','')
            def browser_codecs(mime):
                if not browser_only:return
                policy=self._codec_policy[mime]
                for stream in streams:
                    channel=stream.get('codec_type')
                    if channel not in {'video','audio'} or stream.get('disposition',{}).get('attached_pic'):continue
                    if stream.get('codec_name') not in policy.get(channel,[]):
                        raise ContractError('UNSUPPORTED_MEDIA_CODEC','当前暂不支持该音视频编码，请转换为支持的浏览器预览格式后重试。')
                    if channel=='video' and stream.get('codec_name')=='h264' and stream.get('pix_fmt') not in {'yuv420p','yuvj420p'}:
                        raise ContractError('UNSUPPORTED_MEDIA_CODEC','MP4 视频请使用 H.264 8 位 4:2:0 编码。')
            if kind=='image':
                codecs={'png':'image/png','mjpeg':'image/jpeg','webp':'image/webp'}
                if visual is None or visual.get('codec_name') not in codecs or audio is not None or 'pipe' not in container:
                    raise ValueError('Unsupported static image')
                # EXIF orientation is exposed on the decoded image frame, rather than its stream.
                frame=next((f for f in data.get('frames',[]) if f.get('media_type')=='video'),{})
                facts={**visual,'side_data_list':[*visual.get('side_data_list',[]),*frame.get('side_data_list',[])]}
                return {'mimeType':codecs[visual['codec_name']],'sizeBytes':size,'width':int(visual['width']),'height':int(visual['height']),
                        'displayAspectRatio':display_aspect_ratio(facts),'displaySize':display_dimensions(facts)}
            def duration(stream):
                if stream.get('duration_ts') is not None and stream.get('time_base'):
                    seconds=Fraction(str(stream['duration_ts']))*Fraction(stream['time_base'])
                else:seconds=Fraction(str(stream.get('duration',data.get('format',{}).get('duration','0'))))
                if seconds<=0:raise ValueError('Missing duration')
                return {'ticks':seconds.numerator,'ticksPerSecond':seconds.denominator}
            if kind=='video':
                if visual is None or not any(c in container.split(',') for c in ['mov','mp4','matroska','webm']):
                    raise ValueError('Unsupported video container')
                with path.open('rb') as handle:header=handle.read(4096)
                webm='matroska' in container and b'\x42\x82\x84webm' in header
                if 'matroska' in container and not webm:raise ValueError('Matroska is not a supported browser container yet')
                if not webm and (header[4:8]!=b'ftyp' or header[8:12]==b'qt  '):
                    raise ValueError('Expected an MP4 container')
                browser_codecs('video/webm' if webm else 'video/mp4')
                rate=Fraction(visual.get('avg_frame_rate','0/1'))
                if rate<=0:rate=Fraction(visual.get('r_frame_rate','0/1'))
                if rate<=0:raise ValueError('Missing frame rate')
                return {'mimeType':'video/webm' if webm else 'video/mp4',
                    'sizeBytes':size,'width':int(visual['width']),'height':int(visual['height']),
                    'displayAspectRatio':display_aspect_ratio(visual),'displaySize':display_dimensions(visual),
                    'duration':duration(visual),'frameRate':{'numerator':rate.numerator,'denominator':rate.denominator},'hasAudio':audio is not None}
            if kind=='audio':
                mime={'wav':'audio/wav','mp3':'audio/mpeg','ogg':'audio/ogg','flac':'audio/flac'}
                if audio is None or visual is not None or container not in mime:raise ValueError('Unsupported audio container')
                browser_codecs(mime[container])
                effective_duration=duration(audio)
                if audio.get('codec_name')=='opus':
                    # Ogg's final granule includes Opus pre-skip; trailing padding is already
                    # excluded. Count the declared initial skip once, not the container span.
                    arguments=[self.executable,'-v','error','-protocol_whitelist','file','-select_streams','a:0',
                        '-read_intervals','%+#1','-show_packets','-show_entries','packet=side_data_list','-of','json',str(path)]
                    first=self.runner.run(arguments,self.timeout,**({'check':check} if check else {})) if self.runner else subprocess.run(arguments,capture_output=True,timeout=self.timeout,check=False)
                    if first.returncode:raise ValueError('Cannot read Opus pre-skip')
                    packets=json.loads(first.stdout).get('packets',[])
                    skip=sum(int(side.get('skip_samples',0)) for packet in packets for side in packet.get('side_data_list',[]))
                    seconds=Fraction(effective_duration['ticks'],effective_duration['ticksPerSecond'])-Fraction(skip,int(audio['sample_rate']))
                    if seconds<=0:raise ValueError('Missing effective samples')
                    effective_duration={'ticks':seconds.numerator,'ticksPerSecond':seconds.denominator}
                return {'mimeType':mime[container],'sizeBytes':size,'duration':effective_duration,
                    'sampleRate':int(audio['sample_rate']),'channels':int(audio['channels'])}
            raise ValueError('Unsupported media kind')
        except ContractError:raise
        except (ValueError,KeyError,TypeError,ZeroDivisionError) as error:
            raise ContractError('INVALID_MEDIA','Unsupported or incomplete media facts') from error

"""Bounded, per-channel peak analysis using the existing owned process runner."""
from math import ceil, isfinite
import shutil
import subprocess

from opendirector_contracts import ContractError


class FFmpegWaveformExtractor:
    def __init__(self,runner,*,executable=None,timeout=60):
        self.runner=runner
        self.executable=executable or shutil.which('ffmpeg')
        self.timeout=timeout

    def extract(self,path,metadata,points):
        if not self.executable:raise ContractError('MEDIA_TOOL_UNAVAILABLE','ffmpeg was not found')
        duration=metadata['duration'];seconds=duration['ticks']/duration['ticksPerSecond']
        window=max(1,ceil(seconds*metadata['sampleRate']/points))
        # asetnsamples buffers one analysis window. Bound it even for very long,
        # high-rate multichannel inputs; a preview limit never prevents playback.
        if window*metadata['channels']>4*1024*1024:
            raise ContractError('WAVEFORM_LIMIT','音频分析窗口过大，仍可正常播放。')
        filters=(f'asetnsamples=n={window}:p=0,'
            'astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,'
            'ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-')
        arguments=[self.executable,'-nostdin','-v','error','-protocol_whitelist','file',
            '-format_whitelist','wav,mp3,ogg,flac','-i',str(path),'-map','0:a:0','-vn',
            '-af',filters,'-frames:a',str(points),'-f','null','-']
        try:result=self.runner.run(arguments,self.timeout)
        except subprocess.TimeoutExpired as error:
            raise ContractError('WAVEFORM_TIMEOUT','波形生成超时，仍可正常播放。') from error
        except OSError as error:
            raise ContractError('MEDIA_TOOL_UNAVAILABLE','ffmpeg could not be started') from error
        if result.returncode:raise ContractError('WAVEFORM_UNAVAILABLE','音频波形暂时无法生成。')
        peaks=[]
        try:
            for line in result.stdout.decode('utf-8').splitlines():
                if line.startswith('lavfi.astats.Overall.Peak_level='):
                    db=float(line.split('=',1)[1])
                    if db==float('-inf'):peaks.append(0.0)
                    elif isfinite(db):peaks.append(round(10**(min(0,db)/20),6))
                    else:raise ValueError('Nonfinite peak')
        except (UnicodeError,ValueError,OverflowError) as error:
            raise ContractError('WAVEFORM_UNAVAILABLE','音频波形数据无效。') from error
        if not 1<=len(peaks)<=points:raise ContractError('WAVEFORM_UNAVAILABLE','音频波形数据为空或超出范围。')
        return peaks

"""Timestamped checks for the fixed flash/beep clipping fixture, not a player.

Decode all small marker patches, correlate them with actual frame timestamps,
and compare both the retained source interval and the output audio clock. A
single seek at a requested boundary is not evidence of lost synchronization.
"""
import array
from fractions import Fraction
import json
from statistics import median

TICKS=1000000
PATCH_BYTES=20*20*3
AUDIO_RATE=48000
AUDIO_WINDOW=960  # 20 ms; unchanged energy threshold of the original fixture.


def _number(value):return float(Fraction(str(value)))


def _video(process,ffmpeg,ffprobe,path):
    facts=json.loads(process([ffprobe,'-v','error','-protocol_whitelist','file','-show_frames','-show_streams','-show_format',
        '-show_entries','frame=media_type,best_effort_timestamp_time,nb_samples:format=start_time:stream=codec_type,codec_name,time_base',
        '-of','json',path]))
    frames=[f for f in facts.get('frames',[]) if f.get('media_type')=='video']
    if not 2<=len(frames)<=300:raise ValueError('固定短样本帧数不在可验证范围内')
    times=[_number(f['best_effort_timestamp_time']) for f in frames]
    if any(b<=a for a,b in zip(times,times[1:])):raise ValueError('帧时间不单调')
    raw=process([ffmpeg,'-v','error','-nostdin','-threads','1','-filter_threads','1','-protocol_whitelist','file','-i',path,
        '-map','0:v:0','-an','-vf','crop=20:20:0:0','-fps_mode','passthrough','-pix_fmt','rgb24','-threads','1','-f','rawvideo','-'])
    if len(raw)!=len(frames)*PATCH_BYTES:raise ValueError('实际解码画面数量与帧时间记录不一致')
    means=[sum(raw[i:i+PATCH_BYTES])/PATCH_BYTES for i in range(0,len(raw),PATCH_BYTES)]
    period=median(b-a for a,b in zip(times,times[1:]))
    origin=_number(facts['format']['start_time']);events=[]
    for i,(time,level) in enumerate(zip(times,means)):
        if level<=220:continue
        end=times[i+1] if i+1<len(times) else time+period
        if i==0 or means[i-1]<=220:events.append(dict(start=time,end=end))
        else:events[-1]['end']=end
    audio=[f for f in facts.get('frames',[]) if f.get('media_type')=='audio' and 'best_effort_timestamp_time' in f]
    return dict(origin=origin,times=times,period=period,events=events,audioStart=_number(audio[0]['best_effort_timestamp_time']) if audio else None,
                minPatchMean=min(means),maxPatchMean=max(means))


def inspect_clip_alignment(process,ffmpeg,ffprobe,source,output,operation,*,source_origin=None):
    if operation.get('key')!='media.trim' or operation.get('ticksPerSecond')!=TICKS:raise ValueError('需要正式裁剪输入快照')
    start,end=operation['sourceIn']/TICKS,operation['sourceOut']/TICKS
    original=_video(process,ffmpeg,ffprobe,source);result=_video(process,ffmpeg,ffprobe,output)
    origin=original['origin'] if source_origin is None else source_origin
    expected=[]
    for interval in original['events']:
        first,last=interval['start']-origin,interval['end']-origin
        if first<end and last>start:expected.append(max(first,start)-start)
    # PCM output has no timestamps. Its first decoded sample belongs to the
    # first decoded audio frame, not necessarily format.start_time or zero.
    samples=array.array('h',process([ffmpeg,'-v','error','-nostdin','-protocol_whitelist','file','-i',output,'-map','0:a:0',
        '-vn','-f','s16le','-ar',str(AUDIO_RATE),'-ac','1','-']))
    if not samples or result['audioStart'] is None:raise ValueError('未读到可定位的实际音频样本')
    active=[sum(x*x for x in samples[i:i+AUDIO_WINDOW])/len(samples[i:i+AUDIO_WINDOW])>400**2 for i in range(0,len(samples),AUDIO_WINDOW)]
    audio_origin=result['audioStart']-result['origin']
    pulses=[i*AUDIO_WINDOW/AUDIO_RATE+audio_origin for i,on in enumerate(active) if on and (i==0 or not active[i-1])]
    flashes=[event['start']-result['origin'] for event in result['events']]
    # A 30 fps fixture has one frame of quantization, 20 ms audio windows and
    # millisecond container rounding. Bad/slow frame clocks never widen the cap.
    tolerance=min(.060,max(original['period'],result['period'])+.020+.002)
    problems=[]
    if not 0.030<=original['period']<=.035 or not 0.030<=result['period']<=.035:problems.append('固定 30fps 样本的帧周期异常')
    if len(expected)!=2:problems.append('源裁剪区间没有保留预期的两次闪光')
    if len(flashes)!=len(expected):problems.append('实际闪光次数与源裁剪区间不符')
    if len(pulses)!=len(expected):problems.append('实际提示音次数与源裁剪区间不符')
    errors=[]
    if len(expected)==len(flashes)==len(pulses):
        for wanted,video,audio in zip(expected,flashes,pulses):
            error=dict(expected=wanted,video=video,audio=audio,videoError=video-wanted,audioError=audio-wanted,avError=video-audio)
            errors.append(error)
            if max(abs(error[k]) for k in ['videoError','audioError','avError'])>tolerance:problems.append('实际标记时间超出帧／采样量化容差')
    retained=sum(start<=t-origin<end for t in original['times'])
    if abs(len(result['times'])-retained)>1:problems.append('输出实际帧数与源保留区间不符')
    decoded=len(samples)/AUDIO_RATE
    if abs(decoded-(end-start))>.09 or max(map(abs,samples),default=0)<500:problems.append('实际音频时长或能量不符')
    def clean(value):
        if isinstance(value,float):return round(value,6)
        if isinstance(value,list):return [clean(x) for x in value]
        if isinstance(value,dict):return {k:clean(v) for k,v in value.items()}
        return value
    return clean(dict(checkVersion='timestamped-markers-v2',passed=not problems,problems=problems,
        actualOperation=operation,sourceClockOrigin=origin,outputClockOrigin=result['origin'],firstAudioFrameTime=result['audioStart'],
        sourceFrames=len(original['times']),retainedSourceFrames=retained,outputFrames=len(result['times']),
        sourceFramePeriod=original['period'],outputFramePeriod=result['period'],audioWindowSeconds=.020,toleranceSeconds=tolerance,
        expectedMarkerSeconds=expected,flashStartsSeconds=flashes,pulseStartsSeconds=pulses,errors=errors,
        decodedSeconds=decoded,audioPeak=max(map(abs,samples)),minPatchMean=result['minPatchMean'],maxPatchMean=result['maxPatchMean']))

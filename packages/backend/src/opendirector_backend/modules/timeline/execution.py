"""Local, resumable 30 fps composition from the shared immutable timeline plan."""
import json
from contextlib import ExitStack
from fractions import Fraction
from hashlib import sha256
import shutil
from opendirector_contracts import ContractError
from ..jobs.executors import Executor,ExecutionFailure
from .plan import compile_plan,VERSION
from .rules import TICKS,FRAME
from .fonts import font_file,font_identity
from .composition import composition_intervals,motion_tile_box,motion_tile
from ..motion.timing import RenderTimings


def filter_path(path):return str(path).replace('\\','\\\\').replace(':',r'\:').replace("'",r"\'").replace(',',r'\,').replace('[',r'\[').replace(']',r'\]')


class TimelineExecution:
    def __init__(self,projects,publication,runner,video_frames,*,motion_frames=None,ffmpeg=None,ffprobe=None):
        self.projects,self.publication,self.runner,self.frames=projects,publication,runner,video_frames
        self.motion_frames=motion_frames
        self.ffmpeg=ffmpeg or shutil.which('ffmpeg');self.ffprobe=ffprobe or shutil.which('ffprobe')
    def execute(self,context):
        timings=RenderTimings()
        if not self.ffmpeg or not self.ffprobe:raise ExecutionFailure('MEDIA_TOOL_UNAVAILABLE','未找到 ffmpeg 或 ffprobe。')
        snapshot=context.snapshot;config=snapshot['configuration']
        if config['compilerVersion']!=VERSION:raise ExecutionFailure('TIMELINE_COMPILER_CHANGED','原时间线渲染器版本不可用。')
        if config['fonts'] and config['fonts']!=[font_identity()]:raise ExecutionFailure('SUBTITLE_FONT_CHANGED','原字幕字体已变化。')
        assets={row['asset']['assetId']:{'id':row['asset']['assetId'],'kind':row['asset']['kind'],'fingerprint':row['asset']['fingerprint'],'metadata':row['metadata']} for row in snapshot['resolvedInputs']}
        plan=compile_plan(config['document'],config['subtitles'][0],assets)
        if plan['issues']:raise ExecutionFailure(plan['issues'][0]['code'],plan['issues'][0]['message'])
        root=self.projects.store.directory(context.project_id);files=self.publication.files
        directory=root/'staging'/'local-media'/context.job_id
        for folder in [root/'staging',root/'staging'/'local-media',directory]:files.directory(folder)
        out=directory/'render.mp4';working=directory/'render.working.mp4';digest_path=directory/'render.sha256'
        for path in [out,working,digest_path]:
            if path.is_symlink():raise ExecutionFailure('INVALID_ASSET_PATH','渲染暂存路径不可用。')
        def digest(path):
            value=sha256()
            with files.read(path) as f:
                while block:=f.read(1024*1024):context.check_stop();value.update(block)
            return value.hexdigest().encode()
        valid=False
        if out.exists():
            try:
                with files.read(digest_path) as f:valid=f.read(65)==digest(out)
            except (OSError,ContractError):pass
        w,h=plan['output']['width'],plan['output']['height'];duration=plan['duration']/TICKS
        base=[self.ffmpeg,'-v','error','-nostdin','-y','-threads','1','-filter_threads','1','-filter_complex_threads','1']
        def run(args,temporary):
            def check():
                context.check_stop()
                if temporary.exists() and temporary.stat().st_size>context.coordinator.outputs.max_bytes:raise ExecutionFailure('OUTPUT_TOO_LARGE','渲染产物超过单文件大小限制。')
            with timings.measure('streamMilliseconds'):
                result=self.runner.run(args,3600,check=check)
            if result.returncode:raise ExecutionFailure('TIMELINE_RENDER_FAILED',result.stderr.decode(errors='replace').strip() or '时间线渲染失败。')
            context.check_stop()
        if not valid:
            context.report('processing');segments=[]
            intervals=list(composition_intervals(plan));completed_bytes=0
            sessions=ExitStack();session=None;session_asset=None
            try:
                for i,(clip,motion) in enumerate(intervals):
                    context.check_stop();part=directory/f'part{i}.mp4';segments.append(part.name);args=list(base)
                    if part.is_symlink():raise ExecutionFailure('INVALID_ASSET_PATH','渲染暂存路径不可用。')
                    count=(clip['end']-clip['start'])//FRAME
                    filters=[]
                    if clip['kind']=='color':args+=['-f','lavfi','-i',f'color=c={clip["color"]}:s={w}x{h}:r=30']
                    else:
                        source=root/'assets'/clip['assetId']
                        if clip['kind']=='image':args+=['-loop','1']
                        else:args+=['-copyts']
                        args+=['-protocol_whitelist','file','-i',str(source)]
                        if clip['kind']=='video':
                            timing=self.frames.timing(context.project_id,clip['assetId']);origin=timing['sourceOffsetTicks']/timing['ticksPerSecond']
                            start,end=origin+clip['sourceIn']/TICKS,origin+clip['sourceOut']/TICKS
                            filters+=[f'trim=start={start}:end={end}',f'setpts=PTS-{start}/TB','fps=30','tpad=stop_mode=clone:stop_duration=1']
                        else:filters+=['setpts=PTS-STARTPTS','fps=30','format=gbrap','premultiply=inplace=1','format=rgb24']
                        filters+=['scale=trunc(iw*sar):ih','setsar=1',f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2',f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black']
                    tile=motion_tile_box(motion,plan['output']) if motion else None
                    # Give concat a consistent range as well as pixel format;
                    # JPEG frame properties otherwise leak full-range tagging
                    # into later limited-range video/black segments.
                    final_filters=['scale=out_color_matrix=bt709:out_range=tv','format=yuv420p',
                              'setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709']
                    if tile:
                        args+=['-f','image2pipe','-framerate','30','-c:v','png','-i','pipe:0']
                        graph='[0:v]'+','.join([*filters,'format=rgb24'])+'[main];[main][1:v]overlay=x='+str(tile['x'])+':y='+str(tile['y'])+':shortest=1:format=rgb:alpha=straight,'+','.join(final_filters)+'[composed]'
                        args+=['-filter_complex',graph,'-map','[composed]']
                    else:args+=['-vf',','.join([*filters,*final_filters]),'-map','0:v:0']
                    args+=['-an','-frames:v',str(count),'-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-r','30','-threads','1',str(part)]
                    def check_part():
                        context.check_stop()
                        if part.exists() and completed_bytes+part.stat().st_size>context.coordinator.outputs.max_bytes:
                            raise ExecutionFailure('OUTPUT_TOO_LARGE','时间线临时片段超过磁盘预算。')
                    if tile:
                        if self.motion_frames is None:raise ExecutionFailure('MOTION_RENDERER_UNAVAILABLE','动效供帧器不可用。')
                        if session_asset!=motion['assetId']:
                            sessions.close();sessions=ExitStack()
                            source=next(row['asset'] for row in snapshot['resolvedInputs'] if row['role']=='motion' and row['asset']['assetId']==motion['assetId'])
                            session=sessions.enter_context(timings.session(self.motion_frames,context,source=source));session_asset=motion['assetId']
                        def chunks():
                            for frame in range(count):
                                check_part();local=(motion['sourceIn']+clip['start']-motion['start'])//FRAME+frame
                                raw=session.frame(local)
                                with timings.measure('compositionMilliseconds'):raw=motion_tile(raw,motion,tile)
                                yield raw
                                if frame%5==0:context.report('processing',.85*(i+(frame+1)/count)/max(1,len(intervals)))
                        with timings.measure('streamMilliseconds'):
                            result=self.runner.stream(args,chunks(),3600,check=check_part)
                        if result.returncode:raise ExecutionFailure('TIMELINE_RENDER_FAILED',result.stderr.decode(errors='replace')[-4000:] or '动效合成失败。')
                        check_part()
                    else:
                        sessions.close();sessions=ExitStack();session=None;session_asset=None
                        run(args,part);check_part()
                    completed_bytes+=part.stat().st_size
            finally:
                sessions.close()

            listing=directory/'concat.txt'
            if listing.exists():files.remove(listing)
            files.write_once(listing,''.join(f"file '{name}'\n" for name in segments).encode())
            args=[*base,'-f','concat','-safe','1','-i',str(listing),'-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
            filters=[];labels=['[1:a:0]'];index=2
            for row in plan['audio']:
                if row['muted'] or row['volume']==0:continue
                source=root/'assets'/row['assetId'];args+=['-copyts','-protocol_whitelist','file','-i',str(source)]
                if row['native']:
                    timing=self.frames.timing(context.project_id,row['assetId']);origin=timing['sourceOffsetTicks']/timing['ticksPerSecond']
                else:
                    probe=self.runner.run([self.ffprobe,'-v','error','-select_streams','a:0','-show_entries','stream=start_time','-of','json',str(source)],30,check=context.check_stop)
                    origin=float(json.loads(probe.stdout)['streams'][0].get('start_time',0))
                start,end=origin+row['sourceIn']/TICKS,origin+row['sourceOut']/TICKS
                samples=round(row['start']/TICKS*48000);label=f'a{index}'
                # adelay can emit padding with NOPTS when the delay exceeds
                # the input length. Give every mixed input a sample clock,
                # including that leading silence, instead of letting amix
                # anchor the padding to the last consumed input timestamp.
                filters.append(f'[{index}:a:0]atrim=start={start}:end={end},asetpts=PTS-{start}/TB,aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=duration={(row["end"]-row["start"])/TICKS},volume={row["volume"]},adelay={samples}S:all=1,asetpts=N/SR/TB[{label}]')
                labels.append(f'[{label}]');index+=1
            filters.append(''.join(labels)+f'amix=inputs={len(labels)}:normalize=0:duration=first,alimiter=limit=0.98:level=disabled,atrim=duration={duration}[mixed]')
            video='0:v:0'
            if plan['subtitles']:
                draw=[]
                for i,cue in enumerate(plan['subtitles']):
                    lines=cue['text'].split('\n')
                    for j,line in enumerate(lines):
                        textfile=directory/f'cue{i}-{j}.txt'
                        if textfile.exists():files.remove(textfile)
                        files.write_once(textfile,line.encode())
                        first=(cue['start']+FRAME-1)//FRAME;last=(cue['end']+FRAME-1)//FRAME-1
                        y=h-cue['margin']-(len(lines)-j)*cue['fontSize']*1.3
                        # Concat can change decoded pixel format (e.g. full-range
                        # JPEG to limited-range video), reinitializing drawtext
                        # and resetting its local frame counter. PTS remains the
                        # composition clock; half-frame bounds retain exact
                        # 30 fps cue boundaries across those reinitializations.
                        draw.append(f"drawtext=fontfile='{filter_path(font_file())}':textfile='{filter_path(textfile)}':expansion=none:fontsize={cue['fontSize']}:fontcolor=white:borderw={cue['outline']}:bordercolor=black:x=(w-text_w)/2:y={y}:enable='between(t,({first}-0.5)/30,({last}+0.5)/30)'")
                filters.append('[0:v:0]'+','.join(draw)+'[subbed]');video='[subbed]'
            args+=['-filter_complex',';'.join(filters),'-map',video,'-map','[mixed]','-t',str(duration),'-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-r','30','-c:a','aac','-b:a','192k','-ar','48000','-movflags','+faststart','-map_metadata','-1','-threads','1',str(working)]
            run(args,working)
            self.publication.probe.describe(working,'video',working.stat().st_size,browser_only=True)
            files.flush_file(working)
            files.replace(working,out)
            if digest_path.exists():files.remove(digest_path)
            files.write_once(digest_path,digest(out))
        with timings.measure('verificationMilliseconds'):
            facts=self.publication.probe.describe(out,'video',out.stat().st_size,browser_only=True)
        actual=facts['duration']
        if (facts['width']!=w or facts['height']!=h or facts['frameRate']!={'numerator':30,'denominator':1}
                or not facts['hasAudio'] or Fraction(actual['ticks'],actual['ticksPerSecond'])!=Fraction(plan['duration'],TICKS)):
            raise ExecutionFailure('TIMELINE_OUTPUT_MISMATCH','成片尺寸、帧率或时长与冻结编排不一致，未登记结果。')
        if not context.coordinator.outputs.recover(context.job()):
            with timings.measure('publicationMilliseconds'):
                with files.read(out) as f:context.output(0,'video',f)
        if plan['motion']:timings.persist(context)
    def profile(self):return Executor('local.timeline',VERSION,('timeline_render',),{'cancel':True,'reconcile':False,'resumeModes':['restart_local','register_outputs']},self.execute,resume=self.execute)

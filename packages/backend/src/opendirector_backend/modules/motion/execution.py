"""Common PNG and silent MP4 execution; providers only supply deterministic pixels."""
import json
import shutil
from fractions import Fraction
from ..jobs.executors import Executor,ExecutionFailure
from .program import VERSION
from .results import selected_frames
from .timing import RenderTimings


class MotionExecution:
    def __init__(self,projects,publication,frames,runner,*,ffmpeg=None,ffprobe=None):
        self.projects,self.publication,self.frames,self.runner=projects,publication,frames,runner
        self.ffmpeg=ffmpeg or shutil.which('ffmpeg');self.ffprobe=ffprobe or shutil.which('ffprobe')

    def execute(self,context):
        timings=RenderTimings()
        output=context.snapshot['configuration']['output'];delivery=output['delivery']
        context.report('motion_preparing',0)
        if delivery=='image_node':
            frames=selected_frames(output);existing={m['outputIndex'] for m in context.coordinator.outputs.recover(context.job())}
            with timings.session(self.frames,context) as session:
                for index,frame in enumerate(frames):
                    if index in existing:continue
                    context.report('motion_drawing',index/len(frames));raw=session.frame(frame);context.check_stop()
                    context.output(index,'image',raw)
            context.check_stop();timings.persist(context);return
        if delivery not in {'video_node','download'} or not self.ffmpeg or not self.ffprobe:
            raise ExecutionFailure('MEDIA_TOOL_UNAVAILABLE','未找到动效 MP4 编码工具。')
        files=self.publication.files;root=self.projects.store.directory(context.project_id)
        directory=root/'staging'/'local-media'/context.job_id
        for folder in (root/'staging',root/'staging'/'local-media',directory):files.directory(folder)
        target=directory/'render.mp4';working=directory/'render.working.mp4'
        for path in (target,working):
            if path.is_symlink():raise ExecutionFailure('INVALID_ASSET_PATH','动效编码暂存路径不可用。')
            if path.exists():files.remove(path)
        source=context.snapshot['resolvedInputs'][0]['metadata'];duration=source['duration'];count=duration['ticks']*30//duration['ticksPerSecond']
        w,h=output['width'],output['height'];bg=context.snapshot['configuration']['background']
        if bg=='transparent':bg='#000000'
        args=[self.ffmpeg,'-v','error','-nostdin','-y','-threads','1','-filter_complex_threads','1',
            '-f','image2pipe','-framerate','30','-c:v','png','-i','pipe:0',
            '-f','lavfi','-i',f'color=c={bg}:s={w}x{h}:r=30',
            '-filter_complex','[1:v][0:v]overlay=shortest=1:format=auto,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]',
            '-map','[v]','-an','-frames:v',str(count),'-r','30','-c:v','libx264','-preset','fast','-crf','18',
            '-pix_fmt','yuv420p','-movflags','+faststart','-map_metadata','-1','-threads','1',str(working)]
        def check():
            context.check_stop()
            if working.exists() and working.stat().st_size>context.coordinator.outputs.max_bytes:
                raise ExecutionFailure('OUTPUT_TOO_LARGE','动效编码超过单文件大小限制。')
        try:
            with timings.session(self.frames,context) as session:
                def chunks():
                    for frame in range(count):
                        check();yield session.frame(frame)
                        if frame%5==0 or frame==count-1:context.report('motion_drawing',.9*(frame+1)/count)
                    context.report('motion_encoding',.9)
                with timings.measure('streamMilliseconds'):
                    encoded=self.runner.stream(args,chunks(),3600,check=check)
            if encoded.returncode:raise ExecutionFailure('MOTION_ENCODE_FAILED',encoded.stderr.decode(errors='replace')[-4000:] or '动效 MP4 编码失败。')
            check();context.report('motion_validating',.95)
            with timings.measure('verificationMilliseconds'):
                facts=self.publication.probe.describe(working,'video',working.stat().st_size,browser_only=True)
                result=self.runner.run([self.ffprobe,'-v','error','-count_frames','-show_entries','stream=codec_type,codec_name,nb_read_frames','-of','json',str(working)],120,check=context.check_stop)
            streams=json.loads(result.stdout).get('streams',[])
            if (result.returncode or len(streams)!=1 or streams[0].get('codec_type')!='video' or streams[0].get('codec_name')!='h264'
                or int(streams[0].get('nb_read_frames',0))!=count or facts['hasAudio'] or facts['width']!=w or facts['height']!=h
                or facts['frameRate']!={'numerator':30,'denominator':1}
                or Fraction(facts['duration']['ticks'],facts['duration']['ticksPerSecond'])!=Fraction(duration['ticks'],duration['ticksPerSecond'])):
                raise ExecutionFailure('MOTION_OUTPUT_MISMATCH','动效视频的帧数、时长、尺寸或编码与冻结设置不一致。')
            files.flush_file(working)
            files.replace(working,target)
            context.check_stop()
            with timings.measure('publicationMilliseconds'):
                with files.read(target) as handle:context.output(0,'video',handle)
            timings.persist(context)
        finally:
            # Durable output handoff is managed by JobOutputs, never this transient encoder path.
            for path in (target,working):
                if path.exists() and not path.is_symlink():files.remove(path)
            try:directory.rmdir()
            except OSError:pass

    def profile(self):
        deliveries=['image_node']+(['video_node','download'] if self.ffmpeg and self.ffprobe else [])
        return Executor('local.motion',VERSION,('motion_render',),
            dict(cancel=True,reconcile=False,resumeModes=['restart_local','register_outputs'],motionDeliveries=deliveries),
            self.execute,resume=self.execute,available=self.frames.available)

"""Bounded FFmpeg editing using immutable inputs and recoverable local files."""
import json
from hashlib import sha256
import shutil
from pathlib import Path
from opendirector_contracts import ContractError
from ..jobs.executors import Executor,ExecutionFailure
from .operations import VERSION,TICKS

KEY='local.media'

class LocalMediaExecution:
    def __init__(self,projects,publication,runner,*,ffmpeg=None,ffprobe=None):
        self.projects,self.publication,self.runner=projects,publication,runner
        self.ffmpeg=ffmpeg or shutil.which('ffmpeg');self.ffprobe=ffprobe or shutil.which('ffprobe')

    def streams(self,path,check=lambda:None):
        if not self.ffprobe:raise ExecutionFailure('MEDIA_TOOL_UNAVAILABLE','未找到 ffprobe。')
        result=self.runner.run([self.ffprobe,'-v','error','-protocol_whitelist','file','-show_streams','-of','json',str(path)],30,check=check)
        if result.returncode:raise ExecutionFailure('INVALID_MEDIA',result.stderr.decode(errors='replace'))
        return json.loads(result.stdout)['streams']

    def audio_options(self,stream,mime):
        codec=stream['codec_name']
        if mime=='audio/wav':return ['-c:a',codec]
        if mime=='audio/flac':return ['-c:a','flac','-compression_level','5','-sample_fmt',stream['sample_fmt']]
        if mime=='audio/mpeg':return ['-c:a','libmp3lame','-q:a','2']
        if mime=='audio/ogg' and codec=='vorbis':return ['-c:a','libvorbis','-q:a','5']
        if mime=='audio/ogg' and codec=='opus':
            channels=int(stream['channels']);rate=96000 if channels==1 else 160000 if channels==2 else min(510000,channels*80000)
            return ['-c:a','libopus','-vbr','on','-b:a',str(rate),'-application','audio',*(['-mapping_family','1'] if channels>2 else [])]
        raise ExecutionFailure('UNSUPPORTED_MEDIA_CODEC','当前音频编码不支持保持原格式裁剪。')

    def execute(self,context):
        if not self.ffmpeg:raise ExecutionFailure('MEDIA_TOOL_UNAVAILABLE','未找到 ffmpeg。')
        snapshot=context.snapshot;row=snapshot['resolvedInputs'][0];op=snapshot['configuration']['operation'];kind=row['asset']['kind']
        root=self.projects.store.directory(context.project_id)
        source=root/'assets'/row['asset']['assetId']
        directory=root/'staging'/'local-media'/context.job_id
        files=self.publication.files
        files.check_directory(root)
        for folder in (root/'staging',root/'staging'/'local-media',directory):files.directory(folder)
        streams=self.streams(source,context.check_stop)
        audio=next((s for s in streams if s['codec_type']=='audio'),None)
        frames=op['key']=='video.extract_frames'
        positions=op['positions'] if frames else [None]
        suffix='.png' if frames else {'image/png':'.png','image/jpeg':'.jpg','image/webp':'.webp',
            'video/mp4':'.mp4','video/webm':'.webm','audio/wav':'.wav','audio/mpeg':'.mp3','audio/ogg':'.ogg','audio/flac':'.flac'}[row['metadata']['mimeType']]
        outputs=[]
        for index,position in enumerate(positions):
            context.check_stop();context.report('processing')
            out=directory/(str(index)+suffix);temporary=directory/(str(index)+'.working'+suffix)
            if out.is_symlink() or temporary.is_symlink():raise ExecutionFailure('INVALID_ASSET_PATH','编辑暂存路径不可用。')
            digest_path=directory/(str(index)+'.sha256')
            def digest(path):
                value=sha256()
                with files.read(path) as handle:
                    while block:=handle.read(1024*1024):context.check_stop();value.update(block)
                return value.hexdigest().encode()
            if out.exists():
                try:
                    with files.read(digest_path) as handle:expected=handle.read(65)
                    valid=expected==digest(out)
                except (OSError,ContractError):valid=False
                if not valid:
                    files.remove(out)
                    if digest_path.exists() or digest_path.is_symlink():files.remove(digest_path)
            if not out.exists():
                args=[self.ffmpeg,'-v','error','-nostdin','-y','-threads','1','-filter_threads','1','-protocol_whitelist','file','-i',str(source)]
                if frames:
                    args+=['-ss',str(position/TICKS),'-map','0:v:0','-frames:v','1','-vf','scale=trunc(iw*sar):ih,setsar=1','-an','-c:v','png']
                elif kind=='image':
                    filters=[]
                    if op['rotation']==90:filters+=['transpose=clock']
                    elif op['rotation']==180:filters+=['hflip','vflip']
                    elif op['rotation']==270:filters+=['transpose=cclock']
                    if op['flipHorizontal']:filters+=['hflip']
                    if op['flipVertical']:filters+=['vflip']
                    r=op['rectangle'];filters.append(f"crop={r['width']}:{r['height']}:{r['x']}:{r['y']}:exact=1")
                    args+=['-map','0:v:0','-vf',','.join(filters),'-frames:v','1','-an']
                    args+=['-c:v','libwebp','-lossless','1'] if suffix=='.webp' else ['-c:v','mjpeg','-q:v','2'] if suffix=='.jpg' else ['-c:v','png']
                else:
                    start,end=op['sourceIn']/TICKS,op['sourceOut']/TICKS
                    if kind=='video':
                        args+=['-map','0:v:0','-vf',f'trim=start={start}:end={end},setpts=PTS-{start}/TB','-fps_mode','passthrough']
                        args+=['-c:v','libx264','-preset','medium','-crf','18','-pix_fmt','yuv420p'] if suffix=='.mp4' else ['-c:v','libvpx-vp9','-crf','24','-b:v','0']
                    if audio:
                        args+=['-map','0:a:0','-af',f'atrim=start={start}:end={end},asetpts=PTS-{start}/TB']
                        args+=self.audio_options(audio,row['metadata']['mimeType']) if kind=='audio' else ['-c:a','aac','-b:a','192k'] if suffix=='.mp4' else ['-c:a','libopus','-b:a','160k']
                    if suffix=='.mp4':args+=['-movflags','+faststart']
                args+=['-sn','-dn','-map_metadata','-1','-threads','1',str(temporary)]
                def check():
                    context.check_stop()
                    if temporary.exists() and temporary.stat().st_size>context.coordinator.outputs.max_bytes:
                        raise ExecutionFailure('OUTPUT_TOO_LARGE','编辑产物超过单文件大小限制。')
                result=self.runner.run(args,1800,check=check)
                if result.returncode:raise ExecutionFailure('MEDIA_EDIT_FAILED',result.stderr.decode('utf-8',errors='replace').strip() or '本地媒体处理失败。')
                context.check_stop()
                # ffprobe may choose image2 from a .jpg suffix. Probe extensionless bytes
                # through the strict demuxer whitelist, as formal asset publication does.
                probe_path=directory/(str(index)+'.probe')
                if probe_path.exists() or probe_path.is_symlink():files.remove(probe_path)
                files.publish(temporary,probe_path)
                try:self.publication.probe.describe(probe_path,'image' if frames else kind,temporary.stat().st_size,browser_only=True)
                finally:files.remove(probe_path)
                files.flush_file(temporary)
                files.replace(temporary,out)
                if digest_path.exists() or digest_path.is_symlink():files.remove(digest_path)
                files.write_once(digest_path,digest(out))
            outputs.append(out)
        existing={m['outputIndex'] for m in context.coordinator.outputs.recover(context.job())}
        for index,out in enumerate(outputs):
            context.check_stop()
            if index not in existing:
                with out.open('rb') as content:context.output(index,'image' if frames else kind,content)

    def profile(self):
        return Executor(KEY,VERSION,('media_edit',),{'cancel':True,'reconcile':False,
            'resumeModes':['restart_local','register_outputs']},self.execute,resume=self.execute)

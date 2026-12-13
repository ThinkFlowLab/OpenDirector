"""One bounded still frame; original media and its metadata remain untouched."""
import shutil
import subprocess

from opendirector_contracts import ContractError


class FFmpegThumbnailExtractor:
    def __init__(self,runner,*,executable=None):
        self.runner=runner
        self.executable=executable or shutil.which('ffmpeg')

    def extract(self,path):
        if not self.executable:raise ContractError('MEDIA_TOOL_UNAVAILABLE','ffmpeg was not found')
        arguments=[self.executable,'-nostdin','-v','error','-threads','1',
            '-protocol_whitelist','file','-i',str(path),'-map','0:v:0','-an',
            '-vf',"scale=w='min(512,iw)':h='min(512,ih)':force_original_aspect_ratio=decrease",
            '-frames:v','1','-threads','1','-f','image2pipe','-c:v','png','-']
        try:result=self.runner.run(arguments,20)
        except (OSError,subprocess.TimeoutExpired) as error:
            raise ContractError('THUMBNAIL_UNAVAILABLE','缩略图暂时无法生成，仍可打开原始素材。') from error
        if result.returncode or not result.stdout.startswith(b'\x89PNG\r\n\x1a\n') or len(result.stdout)>3*1024*1024:
            raise ContractError('THUMBNAIL_UNAVAILABLE','缩略图暂时无法生成，仍可打开原始素材。')
        return result.stdout

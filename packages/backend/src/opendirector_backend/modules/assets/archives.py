"""Disposable, verified ZIP downloads. No project writes or cross-project dependencies."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import RLock,Timer
import unicodedata
from uuid import uuid4
from zipfile import ZipFile,ZIP_STORED

from opendirector_contracts import ContractError

FILES='urn:opendirector:contracts:v1:files#/$defs/'


def archive_name(name,used):
    name=re.split(r'[/\\]',name)[-1]
    name=re.sub(r'[\x00-\x1f\x7f<>:"|?*]','_',name).strip(' .') or 'asset'
    name=unicodedata.normalize('NFC',name)
    stem,suffix=Path(name).stem,Path(name).suffix
    if stem.upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:stem='_'+stem
    stem=stem[:160];suffix=suffix[:30];candidate=stem+suffix;index=2
    while candidate.casefold() in used:
        candidate=f'{stem} ({index}){suffix}';index+=1
    used.add(candidate.casefold());return candidate


class ArchiveContent:
    def __init__(self,path,cleanup):
        self.handle=path.open('rb');self.size=path.stat().st_size;self.cleanup=cleanup;self.closed=False
    def close(self):
        if self.closed:return
        self.closed=True;self.handle.close();self.cleanup()
    def chunks(self):
        try:
            while block:=self.handle.read(1024*1024):yield block
        finally:self.close()


class AssetArchives:
    def __init__(self,publication,cache,*,ttl=300,max_bytes=8*1024**3,max_pending=8):
        self.publication=publication;self.cache=cache;self.ttl=ttl;self.max_bytes=max_bytes;self.max_pending=max_pending
        self.catalog=publication.catalog;self._mutex=RLock();self._directory=None;self._tickets={};self._closed=False

    def _expire(self,token):
        with self._mutex:
            value=self._tickets.pop(token,None)
            if value:
                value['timer'].cancel();value['path'].unlink(missing_ok=True)

    def prepare(self,project_id,options):
        self.publication.identity(project_id);self.catalog.validate(FILES+'ArchivePrepareInput',options)
        with self._mutex:
            if self._closed:raise ContractError('ARCHIVE_UNAVAILABLE','下载服务已关闭。')
            if len(self._tickets)>=self.max_pending:raise ContractError('ARCHIVE_BUSY','待下载文件较多，请完成下载或稍后重试。')
            state=self.publication.projects.read(project_id);assets={a['id']:a for a in state['assets']}
            for identity in options['assetIds']:
                if identity not in assets:raise ContractError('ASSET_NOT_FOUND','所选素材不存在于来源工程，请刷新素材。')
            if sum(assets[i]['metadata']['sizeBytes'] for i in options['assetIds'])>self.max_bytes:
                raise ContractError('ARCHIVE_TOO_LARGE','所选素材超过单次打包大小限制，请分批下载。')
            if self._directory is None:
                self.cache.mkdir(parents=True,exist_ok=True)
                self._directory=TemporaryDirectory(prefix='archive-',dir=self.cache)
            token=str(uuid4());path=Path(self._directory.name)/(token+'.zip');used=set()
            release=self.publication.deletions.lease(project_id,options['assetIds'],state)
            try:
                with ZipFile(path,'w',compression=ZIP_STORED,allowZip64=True) as archive:
                    for identity in options['assetIds']:
                        asset=assets[identity]
                        try:
                            verified=self.publication.open_content(project_id,identity)
                            try:
                                with archive.open(archive_name(asset['name'],used),'w',force_zip64=True) as output:
                                    for block in verified.chunks():output.write(block)
                            finally:verified.close()
                        except ContractError as error:
                            raise ContractError(error.code,f'{asset["name"]}：{error.message}') from error
                expires=datetime.now(timezone.utc)+timedelta(seconds=self.ttl)
                timer=Timer(self.ttl,self._expire,args=(token,));timer.daemon=True
                self._tickets[token]={'projectId':project_id,'path':path,'timer':timer,'expires':expires,'assetIds':list(options['assetIds'])}
                timer.start()
                return self.catalog.validate(FILES+'ArchivePrepared',{'contractVersion':1,'projectId':project_id,
                    'assetIds':options['assetIds'],'downloadToken':token,'expiresAt':expires.isoformat().replace('+00:00','Z'),'sizeBytes':path.stat().st_size})
            except BaseException as error:
                self._expire(token);path.unlink(missing_ok=True)
                if isinstance(error,OSError):raise ContractError('ARCHIVE_IO_ERROR','素材打包失败，请检查可用磁盘空间后重试。') from error
                raise
            finally:release()

    def open(self,project_id,token,*,head=False):
        self.publication.identity(project_id);self.publication.identity(token)
        with self._mutex:
            value=self._tickets.get(token)
            if value is None or value['projectId']!=project_id:raise ContractError('NOT_FOUND','下载链接已失效，请重新下载。')
            if value['expires']<=datetime.now(timezone.utc):
                self._expire(token);raise ContractError('NOT_FOUND','下载链接已过期，请重新下载。')
            # Recycle access must still be respected after preparation.
            self.publication.projects.require_active(project_id)
            release=self.publication.deletions.lease(project_id,value['assetIds'])
            if head:
                try:return value['path'].stat().st_size
                finally:release()
            def cleanup():
                try:value['path'].unlink(missing_ok=True)
                finally:release()
            try:content=ArchiveContent(value['path'],cleanup)
            except BaseException:release();raise
            self._tickets.pop(token);value['timer'].cancel()
            return content

    def purge(self,project_id,assets):
        identities={a['id'] for a in assets}
        with self._mutex:
            for token,value in list(self._tickets.items()):
                if value['projectId']==project_id and identities.intersection(value['assetIds']):self._expire(token)

    def close(self):
        with self._mutex:
            self._closed=True
            for token in list(self._tickets):self._expire(token)
            if self._directory:self._directory.cleanup();self._directory=None

"""Bounded ZIP reader/writer. Package names never become extraction paths."""
from hashlib import sha256
from pathlib import PurePosixPath
import stat, unicodedata, zlib
from zipfile import ZipFile,ZIP_STORED,BadZipFile
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .model import SCHEMA,require

MAX_BYTES=8*1024**3
MAX_JSON=64*1024**2
MAX_FILES=100000
CAPABILITIES=['project-v1','motion-v1','timeline-v2','library-dependencies-v1','assistant-transcript-v1']


def safe_name(name):
    p=PurePosixPath(name)
    require(name and name==p.as_posix() and not p.is_absolute() and '\\' not in name and ':' not in name
            and all(v not in {'.','..',''} and not any(ord(c)<32 for c in v) for v in name.split('/')),
            'PROJECT_ARCHIVE_INVALID','工程包包含无效路径。')
    require(all(v==v.rstrip(' .') and not any(c in '<>"|?*' for c in v) and v.split('.')[0].upper() not in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for v in p.parts),'PROJECT_ARCHIVE_INVALID','工程包路径不支持跨平台使用。')
    require(len(name)<=240,'PROJECT_ARCHIVE_INVALID','工程包路径过长。')
    return unicodedata.normalize('NFC',name).casefold()


class Reader:
    def __init__(self,path,catalog):
        self.catalog=catalog
        try:self.zip=ZipFile(path)
        except (BadZipFile,OSError) as e:raise ContractError('PROJECT_ARCHIVE_INVALID','不是有效的 OpenDirector 项目文件。') from e
        try:
            infos=self.zip.infolist();require(len(infos)<=MAX_FILES,'PROJECT_ARCHIVE_TOO_LARGE','工程包文件数量过多。')
            seen=set();self.entries={};total=0
            for info in infos:
                key=safe_name(info.filename);mode=stat.S_IFMT(info.external_attr>>16)
                require(key not in seen and info.filename==info.orig_filename and mode in {0,stat.S_IFREG} and not info.flag_bits&1,
                        'PROJECT_ARCHIVE_INVALID','工程包包含重复、加密或特殊文件。')
                require(info.compress_type in {0,8},'PROJECT_ARCHIVE_INVALID','工程包压缩方式不受支持。')
                seen.add(key);self.entries[info.filename]=info;total+=info.file_size
                require(total<=MAX_BYTES,'PROJECT_ARCHIVE_TOO_LARGE','工程包解包总量超过 8 GiB。')
            require('manifest.json' in self.entries,'PROJECT_ARCHIVE_INVALID','不是有效的 OpenDirector 项目文件。')
            manifest=self.json('manifest.json');require(isinstance(manifest,dict),'PROJECT_ARCHIVE_INVALID','工程清单必须为对象。');require(manifest.get('format')=='opendirector-project','PROJECT_ARCHIVE_INVALID','不是有效的 OpenDirector 项目文件。')
            require(manifest.get('archiveVersion')==1,'PROJECT_ARCHIVE_UNSUPPORTED','当前版本无法导入此归档版本。')
            require(isinstance(manifest.get('requiredCapabilities'),list) and all(isinstance(c,str) and c in CAPABILITIES for c in manifest['requiredCapabilities']),'PROJECT_ARCHIVE_UNSUPPORTED','当前版本缺少工程所需能力。')
            catalog.validate(SCHEMA+'Manifest',manifest);self.manifest=manifest
            listed={v['path']:v for v in manifest['files']}
            require(len(listed)==len(manifest['files']) and set(listed)==set(self.entries)-{'manifest.json'} and 'project/document.json' in listed,
                    'PROJECT_ARCHIVE_CORRUPT','工程包文件清单不完整。')
            self.files=listed
        except BaseException:self.zip.close();raise
    def chunks(self,name):
        try:
            with self.zip.open(name) as f:
                while part:=f.read(1024*1024):yield part
        except (BadZipFile,EOFError,RuntimeError,zlib.error,NotImplementedError) as e:raise ContractError('PROJECT_ARCHIVE_CORRUPT','工程包内容已损坏。') from e
    def json(self,name):
        require(self.entries[name].file_size<=MAX_JSON,'PROJECT_ARCHIVE_TOO_LARGE','工程元数据超过限制。')
        try:return loads(b''.join(self.chunks(name)))
        except ContractError as e:raise ContractError('PROJECT_ARCHIVE_CORRUPT','工程元数据无效：'+e.code) from e
    def verify(self,check=lambda:None,progress=lambda _v:None):
        total=sum(v['sizeBytes'] for v in self.files.values());done=0
        for name,row in self.files.items():
            digest=sha256();size=0
            for part in self.chunks(name):check();digest.update(part);size+=len(part);done+=len(part);progress(done/max(total,1))
            require(size==row['sizeBytes'] and digest.hexdigest()==row['sha256'],'PROJECT_ARCHIVE_CORRUPT','工程文件摘要不符：'+name)
    def close(self):self.zip.close()
    def __enter__(self):return self
    def __exit__(self,*_args):self.close()


class Writer:
    def __init__(self,path):self.zip=ZipFile(path,'w',compression=ZIP_STORED,allowZip64=True);self.files=[];self.total=0;self.names=set()
    def add(self,name,chunks,check=lambda:None):
        key=safe_name(name);require(key not in self.names,'PROJECT_ARCHIVE_INVALID','重复归档路径。');self.names.add(key)
        require(len(self.names)<=MAX_FILES,'PROJECT_ARCHIVE_TOO_LARGE','归档文件数量过多。')
        digest=sha256();size=0
        with self.zip.open(name,'w',force_zip64=True) as out:
            for part in chunks:
                check();size+=len(part);self.total+=len(part);require(self.total<=MAX_BYTES,'PROJECT_ARCHIVE_TOO_LARGE','工程归档超过 8 GiB。');digest.update(part);out.write(part)
        self.files.append(dict(path=name,sizeBytes=size,sha256=digest.hexdigest()))
    def finish(self,manifest):
        manifest={**manifest,'files':list(self.files)}
        from ..assets.publication import encoded
        self.add('manifest.json',[encoded(manifest)]);self.zip.close();return manifest
    def close(self):self.zip.close()

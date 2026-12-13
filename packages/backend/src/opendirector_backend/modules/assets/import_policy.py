"""Shared contract policy and actual-content checks for external file imports."""
from pathlib import PurePath
from opendirector_contracts import ContractCatalog,ContractError

POLICY=ContractCatalog.shared_builtin().schema('urn:opendirector:contracts:v1:files#/$defs/FileImportPolicy')['const']


def file_kind(name):
    if not name or len(name)>255 or name.strip()!=name or any(c in name for c in '/\\\0\r\n'):
        raise ContractError('INVALID_FILE_NAME','文件名无效，请使用不含路径的原始文件名。')
    suffix=PurePath(name).suffix[1:].lower()
    for kind,extensions in POLICY['extensions'].items():
        if suffix in extensions:return kind
    raise ContractError('UNSUPPORTED_FILE_TYPE','暂不支持该文件格式。支持 TXT、MD、PNG、JPEG、WebP、MP4、WebM、WAV、MP3、OGG 和 FLAC。')


def describe_file(probe,path,size,name,*,check=None):
    kind=file_kind(name)
    if size>POLICY['maxFileBytes']:raise ContractError('UPLOAD_TOO_LARGE','单文件不能超过 2 GiB。')
    if kind=='text':
        with path.open('rb') as handle:header=handle.read(16)
        structured=(header.startswith(b'RIFF') and header[8:12] in {b'WAVE',b'WEBP',b'AVI '}) or (header.startswith(b'ID3') and header[3:4] in {b'\x02',b'\x03',b'\x04'}) or header.startswith((b'fLaC\0',b'fLaC\x80',b'OggS\0'))
        if (structured or header.startswith((b'%PDF-',b'PK\x03\x04',b'\x89PNG',b'\xff\xd8\xff',b'GIF8',b'\x1aE\xdf\xa3')) or header[4:8]==b'ftyp'):
            raise ContractError('ASSET_KIND_MISMATCH','该文件实际为媒体、文档或压缩包，不能作为纯文本导入。')
    metadata=probe.describe(path,kind,size,browser_only=True,**({'check':check} if check else {}))
    if kind=='text':metadata['format']='markdown' if name.lower().endswith('.md') else 'plain'
    return kind,metadata

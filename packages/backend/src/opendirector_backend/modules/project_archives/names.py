"""Portable delivery names, independent of package storage and project titles."""
import re
import unicodedata
from .model import require

EXTENSION='.opendirector'
MAX_BASE_UNITS=79-len(EXTENSION)
INVALID=re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]')
RESERVED=re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)',re.IGNORECASE)


def base_name(value):
    return re.sub(r'(?:\.opendirector)+$','',unicodedata.normalize('NFC',value).strip(),flags=re.IGNORECASE)


def valid_filename(value):
    require(isinstance(value,str) and value.endswith(EXTENSION),'PROJECT_ARCHIVE_FILENAME_INVALID','工程包文件后缀须为 .opendirector。')
    base=value[:-len(EXTENSION)]
    require(base and base==base.strip() and not INVALID.search(base) and base==base.rstrip(' .') and not RESERVED.search(base),
            'PROJECT_ARCHIVE_FILENAME_INVALID','文件名不能为空，也不能包含路径、非法字符或系统保留名称。')
    require(value==unicodedata.normalize('NFC',value) and not base.lower().endswith(EXTENSION),
            'PROJECT_ARCHIVE_FILENAME_INVALID','文件名应采用规范字符并且只包含一个 .opendirector 后缀。')
    require(len(base.encode('utf-16-le'))//2<=MAX_BASE_UNITS,'PROJECT_ARCHIVE_FILENAME_INVALID',f'文件名过长，请缩短至 {MAX_BASE_UNITS} 个字符以内。')
    return value


def default_filename(project_name):
    base=INVALID.sub('_',base_name(project_name)).rstrip(' .')
    if RESERVED.search(base):base='_'+base
    truncated=[];units=0
    for char in base:
        units+=2 if ord(char)>0xffff else 1
        if units>MAX_BASE_UNITS:break
        truncated.append(char)
    base=''.join(truncated).rstrip(' .') or '项目'
    return valid_filename(base+EXTENSION)

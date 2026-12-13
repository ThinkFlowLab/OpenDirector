"""Bounded data-only front matter; only known fields have execution semantics."""
import base64
import binascii
from io import BytesIO
import math
import re
import stat
import zipfile
import zlib
from pathlib import PurePosixPath

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.rules import require
from .service import MAX_DOCUMENT_BYTES, MAX_FILE_BYTES, resource_path

MAX_UPLOAD_BYTES=2*1024*1024


def text(raw):
    require(len(raw)<=MAX_FILE_BYTES,'SKILL_TOO_LARGE','单个技能文本文件超过 64 KiB。')
    try:value=raw.decode('utf-8-sig')
    except UnicodeError:raise ContractError('SKILL_FORMAT_INVALID','技能文件必须为 UTF-8 文本。') from None
    require('\x00' not in value,'SKILL_FORMAT_INVALID','技能文件不能包含二进制内容。')
    return value.replace('\r\n','\n')


class MetadataLoader(yaml.SafeLoader):
    """Compose a finite tree without aliases, explicit tags or date objects."""
    def __init__(self, value):
        super().__init__(value)
        self.depth=0;self.nodes=0

    def compose_node(self,parent,index):
        event=self.peek_event()
        require(not isinstance(event,yaml.events.AliasEvent) and getattr(event,'anchor',None) is None
                and getattr(event,'tag',None) is None,'SKILL_FORMAT_INVALID','技能元数据不支持标签、锚点或别名。')
        self.depth+=1;self.nodes+=1
        require(self.depth<=16 and self.nodes<=2048,'SKILL_FORMAT_INVALID','技能元数据嵌套或条目过多。')
        try:return super().compose_node(parent,index)
        finally:self.depth-=1


# YAML dates remain text, and words such as on/off/yes/no are not booleans.
MetadataLoader.yaml_implicit_resolvers={key:[(tag,pattern) for tag,pattern in entries
    if tag not in {'tag:yaml.org,2002:timestamp','tag:yaml.org,2002:bool'}]
    for key,entries in yaml.SafeLoader.yaml_implicit_resolvers.items()}
MetadataLoader.add_implicit_resolver('tag:yaml.org,2002:bool',re.compile(r'^(?:true|True|TRUE|false|False|FALSE)$'),list('tTfF'))


def metadata_value(node,loader,*,entry=False):
    if isinstance(node,MappingNode):
        result={}
        require(len(node.value)<=128,'SKILL_FORMAT_INVALID','技能元数据字段过多。')
        for key,value in node.value:
            require(isinstance(key,ScalarNode) and key.tag=='tag:yaml.org,2002:str'
                    and 0<len(key.value)<=256,'SKILL_FORMAT_INVALID','技能元数据字段名必须为非空字符串。')
            require(key.value not in result,'SKILL_FORMAT_INVALID','技能元数据字段重复。')
            if entry and key.value in {'name','description'}:
                require(isinstance(value,ScalarNode) and value.tag!='tag:yaml.org,2002:null',
                        'SKILL_FORMAT_INVALID','技能名称和说明必须为非空字符串。')
                # These existing text fields keep numeric/boolean-looking plain text as text.
                result[key.value]=value.value.strip() if value.style in {'|','>'} else value.value
            else:result[key.value]=metadata_value(value,loader)
        return result
    if isinstance(node,SequenceNode):
        require(len(node.value)<=256,'SKILL_FORMAT_INVALID','技能元数据列表过长。')
        return [metadata_value(item,loader) for item in node.value]
    require(isinstance(node,ScalarNode) and node.tag in {'tag:yaml.org,2002:'+tag for tag in ['str','null','bool','int','float']},
            'SKILL_FORMAT_INVALID','技能元数据仅支持字符串、数值、布尔值、空值、列表和对象。')
    value=loader.construct_object(node)
    require(not isinstance(value,float) or math.isfinite(value),'SKILL_FORMAT_INVALID','技能元数据数值必须为有限数。')
    require(isinstance(value,bool) or not isinstance(value,int) or abs(value)<=9007199254740991,
            'SKILL_FORMAT_INVALID','技能元数据整数超出可精确保存的范围。')
    return value


def parse_markdown(raw):
    value=text(raw)
    lines=value.split('\n')
    require(lines[0]=='---','SKILL_FORMAT_INVALID','技能文本必须以 --- 元数据区开头，并提供 name 和 description。')
    try:end=lines.index('---',1)
    except ValueError:raise ContractError('SKILL_FORMAT_INVALID','技能元数据区缺少结束分隔符。') from None
    loader=MetadataLoader('\n'.join(lines[1:end]))
    try:
        node=loader.get_single_node()
        require(isinstance(node,MappingNode),'SKILL_FORMAT_INVALID','技能元数据必须为字段映射。')
        data=metadata_value(node,loader,entry=True)
    except (yaml.YAMLError,ValueError,OverflowError,RecursionError):
        raise ContractError('SKILL_FORMAT_INVALID','技能元数据不是受支持的有效 YAML 数据。') from None
    finally:loader.dispose()
    require(set(data)>={'name','description'},'SKILL_FORMAT_INVALID','技能元数据需要 name 和 description。')
    require(all(isinstance(data[key],str) and data[key].strip() for key in ['name','description']),
            'SKILL_FORMAT_INVALID','技能名称和说明必须为非空字符串。')
    tools=data.get('required_tools')
    if tools is None or isinstance(tools,str) and not tools.strip():tools=[]
    require(isinstance(tools,list) and all(isinstance(item,str) and item.strip() for item in tools),
            'SKILL_FORMAT_INVALID','required_tools 必须是非空工具名组成的字符串数组。')
    document=dict(name=data['name'],description=data['description'],instructions='\n'.join(lines[end+1:]).strip(),
                  resources=[],requiredTools=tools)
    extra={key:value for key,value in data.items() if key not in {'name','description','required_tools'}}
    if extra:document['extraMetadata']=extra
    return document


def parse_import(filename, content_base64):
    require('/' not in filename and '\\' not in filename and '\x00' not in filename,'SKILL_FORMAT_INVALID','请提供文件名，不接受本机路径。')
    try:raw=base64.b64decode(content_base64,validate=True)
    except (ValueError,binascii.Error):raise ContractError('SKILL_FORMAT_INVALID','上传内容不是有效的 Base64。') from None
    require(len(raw)<=MAX_UPLOAD_BYTES,'SKILL_TOO_LARGE','技能上传文件超过 2 MiB。')
    if not zipfile.is_zipfile(BytesIO(raw)):return parse_markdown(raw)
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            entries=archive.infolist()
            require(len(entries)<=64,'SKILL_TOO_LARGE','技能包文件及目录项过多。')
            contents={};total=0;seen=set()
            for entry in entries:
                name=entry.filename
                path=name[:-1] if entry.is_dir() else name
                require(name==entry.orig_filename,'SKILL_RESOURCE_INVALID','ZIP 文件名含无效字符。')
                require(path and not path.startswith('/') and '\\' not in path and ':' not in path
                        and all(p not in {'','.','..'} for p in path.split('/')),
                        'SKILL_RESOURCE_INVALID','ZIP 条目必须使用包内相对路径。')
                mode=entry.external_attr>>16
                require(stat.S_IFMT(mode) in {0,stat.S_IFREG,stat.S_IFDIR} and not entry.flag_bits&1,
                        'SKILL_RESOURCE_INVALID','技能包不支持链接、特殊文件或加密条目。')
                require(path.casefold() not in seen,'SKILL_RESOURCE_INVALID','技能包包含重复路径。')
                seen.add(path.casefold())
                if entry.is_dir():continue
                require(entry.file_size<=MAX_FILE_BYTES,'SKILL_TOO_LARGE','技能包单个文件超过 64 KiB。')
                total+=entry.file_size
                require(total<=MAX_DOCUMENT_BYTES,'SKILL_TOO_LARGE','技能包文本合计超过 256 KiB。')
                content=archive.read(entry)
                require(len(content)==entry.file_size,'SKILL_FORMAT_INVALID','技能包条目长度不符。')
                contents[name]=content
            roots=[n for n in contents if PurePosixPath(n).name=='SKILL.md']
            require(len(roots)==1,'SKILL_FORMAT_INVALID','技能包必须包含唯一的 SKILL.md。')
            main=roots[0];prefix=main[:-len('SKILL.md')]
            require(all(n.startswith(prefix) for n in contents),'SKILL_RESOURCE_INVALID','技能文件必须位于同一个入口目录中。')
            document=parse_markdown(contents.pop(main))
            require(len(contents)<=32,'SKILL_TOO_LARGE','附属资源最多 32 个。')
            for name in sorted(contents):
                relative=resource_path(name[len(prefix):])
                document['resources'].append(dict(path=relative,content=text(contents[name])))
            return document
    except ContractError:raise
    except (ValueError,OSError,RuntimeError,EOFError,zlib.error,NotImplementedError,zipfile.BadZipFile):
        raise ContractError('SKILL_FORMAT_INVALID','无法解析技能 ZIP 包。') from None

"""One metadata catalog over packaged builtins and immutable user versions."""
from copy import deepcopy
import json
import math
import posixpath
import re
import unicodedata
from pathlib import PurePosixPath
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.rules import encoded, fingerprint, require
from opendirector_backend.modules.projects.service import utc_now

SKILLS = 'urn:opendirector:contracts:v1:skills#/$defs/'
TEXT_EXTENSIONS = {'.md', '.txt', '.json', '.csv'}
MAX_DOCUMENT_BYTES = 256 * 1024
MAX_FILE_BYTES = 64 * 1024


def name_key(value):
    return unicodedata.normalize('NFC', value.strip()).casefold()


def markdown(document):
    fields=[(key,document[field]) for key,field in [('name','name'),('description','description'),('required_tools','requiredTools')]]
    fields.extend((json.dumps(key,ensure_ascii=False),value) for key,value in document.get('extraMetadata',{}).items())
    header='\n'.join(key+': '+json.dumps(value,ensure_ascii=False,allow_nan=False) for key,value in fields)
    return ('---\n'+header+'\n---\n'+document['instructions']+'\n').encode('utf-8')


def validate_metadata(document):
    extra=document.get('extraMetadata',{})
    require(isinstance(extra,dict) and not set(extra)&{'name','description','required_tools'},
            'SKILL_DOCUMENT_INVALID','额外元数据不能覆盖 name、description 或 required_tools。')
    fields={**extra,**{key:document.get(field) for key,field in [('name','name'),('description','description'),('required_tools','requiredTools')]}}
    stack=[(fields,1)];nodes=0
    while stack:
        value,depth=stack.pop();nodes+=1
        require(depth<=16 and nodes<=2048,'SKILL_DOCUMENT_INVALID','技能元数据嵌套或条目过多。')
        if isinstance(value,dict):
            require(len(value)<=128 and all(isinstance(key,str) and 0<len(key)<=256 for key in value),
                    'SKILL_DOCUMENT_INVALID','技能元数据字段名或数量无效。')
            nodes+=len(value);stack.extend((item,depth+1) for item in value.values())
        elif isinstance(value,list):
            require(len(value)<=256,'SKILL_DOCUMENT_INVALID','技能元数据列表过长。')
            stack.extend((item,depth+1) for item in value)
        elif isinstance(value,bool) or value is None:continue
        elif isinstance(value,int):
            require(abs(value)<=9007199254740991,'SKILL_DOCUMENT_INVALID','技能元数据整数超出可精确保存的范围。')
        elif isinstance(value,float):
            require(math.isfinite(value),'SKILL_DOCUMENT_INVALID','技能元数据数值必须为有限数。')
        else:require(isinstance(value,str),'SKILL_DOCUMENT_INVALID','技能元数据必须为普通 JSON 数据。')
    require(nodes<=2048,'SKILL_DOCUMENT_INVALID','技能元数据条目过多。')


def resource_path(value):
    require(isinstance(value,str) and 0 < len(value) <= 512 and '\\' not in value and '\x00' not in value
            and ':' not in value and not any(ord(c)<32 for c in value), 'SKILL_RESOURCE_INVALID', '技能资源路径无效。')
    path=PurePosixPath(value)
    require(not path.is_absolute() and all(p not in {'','..','.'} for p in value.split('/')),
            'SKILL_RESOURCE_INVALID', '技能资源必须使用包内相对路径。')
    require(path.suffix.lower() in TEXT_EXTENSIONS, 'SKILL_RESOURCE_UNSUPPORTED', '首期仅支持 md、txt、json、csv 文本资源，不执行附带程序。')
    return value


class SkillLibrary:
    def __init__(self, store, catalog, *, builtins=()):
        self.store,self.catalog=store,catalog
        self.builtins={}
        for value in builtins:
            # Composition seam only. Public requests cannot supply source.
            document=self.document(value['document'])
            metadata=self.metadata(value['skillId'],'builtin',value['version'],document,value['updatedAt'])
            require(metadata['skillId'] not in self.builtins,'SKILL_ID_CONFLICT','内置技能身份重复。')
            require(not any(name_key(v['skill']['name'])==name_key(metadata['name']) for v in self.builtins.values()),
                    'SKILL_NAME_CONFLICT','内置技能名称重复。')
            self.builtins[metadata['skillId']]=dict(contractVersion=1,skill=metadata,document=document)

    def checked(self, name, value):
        if name=='Document' and isinstance(value,dict):validate_metadata(value)
        elif name=='Action' and isinstance(value,dict) and value.get('action')=='register' and isinstance(value.get('document'),dict):
            validate_metadata(value['document'])
        try:return self.catalog.validate(SKILLS+name,value)
        except ContractError as error:
            raise ContractError(error.code,'技能请求不符合公共契约，请检查字段。',error.path) from None

    def document(self, value):
        self.checked('Document',value)
        require(value['name'].strip() and value['description'].strip() and value['instructions'].strip(),
                'SKILL_DOCUMENT_INVALID','技能名称、说明和指令不能为空。')
        require(len(encoded(value).encode('utf-8'))<=MAX_DOCUMENT_BYTES,'SKILL_TOO_LARGE','技能正文及资源合计超过 256 KiB。')
        require(len(value['instructions'].encode('utf-8'))<=MAX_FILE_BYTES,'SKILL_TOO_LARGE','技能指令超过 64 KiB。')
        require(len(markdown(value))<=MAX_FILE_BYTES,'SKILL_TOO_LARGE','技能入口正文及元数据合计超过 64 KiB。')
        seen=set()
        for item in value['resources']:
            path=resource_path(item['path'])
            require(path.casefold() not in seen and path.casefold()!='skill.md','SKILL_RESOURCE_INVALID','技能资源路径重复或与入口冲突。')
            require(len(item['content'].encode('utf-8'))<=MAX_FILE_BYTES and '\x00' not in item['content'],
                    'SKILL_RESOURCE_INVALID','技能资源不是受支持的有界文本。')
            seen.add(path.casefold())
        known={'SKILL.md',*[r['path'] for r in value['resources']]}
        for owner,body in [('SKILL.md',value['instructions']),*[(r['path'],r['content']) for r in value['resources']]]:
            for target in re.findall(r'\]\(([^\s)]+)(?:\s+[^)]*)?\)',body):
                if target.startswith(('https://','http://','mailto:','#')):continue
                target=target.split('#',1)[0]
                resolved=posixpath.normpath(str(PurePosixPath(owner).parent/target))
                resource_path(resolved)
                require(resolved in known,'SKILL_RESOURCE_MISSING','技能引用的包内资源不存在。')
        return deepcopy(value)

    def _matching(self, db, name):
        items=[v['skill'] for v in self.builtins.values()]
        if db:items += [json.loads(r[0]) for r in db.execute('SELECT metadata FROM skills WHERE active=1')]
        matches=[v for v in items if name_key(v['name'])==name_key(name)]
        require(len(matches)<=1,'SKILL_NAME_CONFLICT','技能目录存在重复名称，无法确定目标。')
        return deepcopy(matches[0]) if matches else None

    def preview_import(self, request):
        self.checked('ImportPreviewRequest',request)
        from .importer import parse_import
        document=self.document(parse_import(request['filename'],request['contentBase64']))
        with self.store.transaction() as db:
            match=self._matching(db,document['name'])
            target=self._get(db,request['targetSkillId'])['skill'] if request['targetSkillId'] else None
        return self.checked('ImportPreviewResponse',dict(contractVersion=1,documentFingerprint=fingerprint(document),
            name=document['name'],description=document['description'],match=match,target=target,
            targetMatchesName=target is not None and name_key(target['name'])==name_key(document['name'])))

    def export(self, request):
        self.checked('ExportRequest',request)
        import base64
        from io import BytesIO
        import zipfile
        value=self.get(request);document=value['document'];buffer=BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('SKILL.md',markdown(document))
            for item in document['resources']:archive.writestr(item['path'],item['content'].encode('utf-8'))
        # Only the downloadable filename is sanitized; document names stay intact.
        filename=re.sub(r'[\x00-\x1f<>:"/\\|?*]','_',document['name']).strip(' .') or 'skill'
        return self.checked('ExportResponse',dict(contractVersion=1,skill=value['skill'],filename=filename+'.zip',
            contentBase64=base64.b64encode(buffer.getvalue()).decode('ascii')))

    def metadata(self, sid, source, version, document, updated):
        value=dict(skillId=sid,source=source,version=version,fingerprint=fingerprint(document),
            name=document['name'],description=document['description'],resourceCount=len(document['resources']),
            requiredTools=deepcopy(document['requiredTools']),readOnly=source=='builtin',updatedAt=updated)
        return self.checked('Metadata',value)

    def listing(self, request):
        self.checked('ListRequest',request)
        with self.store.transaction() as db:
            items=[json.loads(row[0]) for row in db.execute('SELECT metadata FROM skills WHERE active=1')] if db else []
        require(not any(v['skillId'] in self.builtins for v in items),'SKILL_ID_CONFLICT','技能目录存在身份冲突。')
        items += [deepcopy(v['skill']) for v in self.builtins.values()]
        search=request['search'].strip().casefold()
        items=[v for v in items if (request['source']=='all' or request['source']==v['source']) and
            (not search or search in (v['name']+'\n'+v['description']).casefold())]
        items.sort(key=lambda v:(v['name'].casefold(),v['skillId']))
        digest=fingerprint(dict(search=search,source=request['source'],items=items))
        after=request['after'];offset=after['offset'] if after else 0
        require(not after or after['fingerprint']==digest,'SKILL_CURSOR_STALE','技能目录已变化，请重新查询第一页。')
        require(offset<=len(items),'SKILL_CURSOR_INVALID','技能游标超过列表范围。')
        page=items[offset:offset+request['limit']];end=offset+len(page)
        return self.checked('ListResponse',dict(contractVersion=1,items=page,total=len(items),
            nextCursor=dict(offset=end,fingerprint=digest) if end<len(items) else None))

    def _get(self, db, sid, version=None):
        if sid in self.builtins:
            require(not db or not db.execute('SELECT 1 FROM skills WHERE id=?',(sid,)).fetchone(),
                    'SKILL_ID_CONFLICT','内置技能与已登记用户技能身份冲突，不能自动替换。')
            value=self.builtins[sid]
            require(version is None or version==value['skill']['version'],'SKILL_VERSION_NOT_FOUND','指定内置技能版本不可用。')
            return deepcopy(value)
        row=db.execute('SELECT * FROM skills WHERE id=? AND active=1',(sid,)).fetchone() if db else None
        require(row is not None,'SKILL_NOT_FOUND','技能不存在或已删除。')
        record=db.execute('SELECT metadata,document FROM versions WHERE id=? AND version=?',
            (sid,version if version is not None else row['version'])).fetchone()
        require(record is not None,'SKILL_VERSION_NOT_FOUND','指定技能版本不存在。')
        metadata=json.loads(record['metadata']);document=self.document(json.loads(record['document']))
        require(metadata==self.metadata(sid,'user',version if version is not None else row['version'],document,metadata['updatedAt']),
                'SKILL_CONTENT_CORRUPT','技能内容与固定版本或指纹不符。')
        return dict(contractVersion=1,skill=metadata,document=document)

    def get(self, request):
        self.checked('GetRequest',request)
        with self.store.transaction() as db:value=self._get(db,request['skillId'],request['version'])
        return self.checked('GetResponse',value)

    def action(self, request):
        self.checked('Action',request)
        digest=fingerprint(request)
        with self.store.transaction(write=True) as db:
            old=db.execute('SELECT * FROM operations WHERE id=?',(request['operationId'],)).fetchone()
            if old:
                require(old['fingerprint']==digest,'SKILL_OPERATION_ID_REUSED','技能操作身份已用于其他请求。')
                return self.checked('ActionResponse',json.loads(old['response']))
            action=request['action'];sid=request['skillId']
            if action=='delete':
                require(sid not in self.builtins,'SKILL_READ_ONLY','内置技能只读，可先复制为用户技能。')
                old=self._get(db,sid)
                require(old['skill']['version']==request['expectedVersion'],'SKILL_VERSION_CONFLICT','技能已更新，请核对版本。')
                metadata=old['skill'];db.execute('UPDATE skills SET active=0 WHERE id=?',(sid,))
            else:
                if action=='copy':
                    document=self._get(db,sid,request['version'])['document'];document['name']=request['name']
                    document=self.document(document);sid=None
                elif action=='register':document=self.document(request['document'])
                else:
                    from .importer import parse_import
                    document=self.document(parse_import(request['filename'],request['contentBase64']))
                if sid is None:
                    require(action=='copy' or request['expectedVersion'] is None,'SKILL_VERSION_CONFLICT','新技能不能携带更新版本条件。')
                    sid=str(uuid4());version=1
                    require(sid not in self.builtins,'SKILL_ID_CONFLICT','技能身份冲突。')
                else:
                    require(sid not in self.builtins,'SKILL_READ_ONLY','内置技能不能直接更新。')
                    old=self._get(db,sid)
                    require(request['expectedVersion']==old['skill']['version'],'SKILL_VERSION_CONFLICT','更新技能必须使用当前版本条件。')
                    require(name_key(document['name'])==name_key(old['skill']['name']),
                            'SKILL_NAME_CHANGED','更新文件的名称与当前技能不同，请作为新技能上传。')
                    version=old['skill']['version']+1
                match=self._matching(db,document['name'])
                require(not match or match['source']!='builtin','SKILL_BUILTIN_NAME_CONFLICT','该名称属于内置技能，不能上传同名技能。')
                require(not match or match['skillId']==sid,'SKILL_NAME_CONFLICT','已存在同名用户技能，请确认更新并指定当前身份及版本。')
                metadata=self.metadata(sid,'user',version,document,utc_now())
                db.execute('INSERT INTO skills VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,metadata=excluded.metadata',
                    (sid,version,encoded(metadata)))
                db.execute('INSERT INTO versions VALUES(?,?,?,?)',(sid,version,encoded(metadata),encoded(document)))
            response=self.checked('ActionResponse',dict(contractVersion=1,operationId=request['operationId'],action=action,skill=metadata))
            db.execute('INSERT INTO operations VALUES(?,?,?)',(request['operationId'],digest,encoded(response)))
        return response

    def resolve(self, selection, tool_names):
        self.checked('Selection',selection)
        value=self.get(dict(contractVersion=1,**selection))
        missing=set(value['skill']['requiredTools'])-set(tool_names)
        require(not missing,'SKILL_CAPABILITY_UNAVAILABLE','技能需要尚未开放或未获授权的工具：'+', '.join(sorted(missing)))
        document=value['document'];metadata=value['skill']
        return dict(skillId=metadata['skillId'],version=str(metadata['version']),source=metadata['source'],
            instructions=document['instructions'],resources=[dict(resourceId=v['path'],fingerprint=fingerprint(v['content'])) for v in document['resources']]),value

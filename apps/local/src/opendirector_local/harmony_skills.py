"""Keep original skill management requests across host origins and reply loss.

All validation, version/name rules and writes remain in the shared SkillLibrary.
Read-only receipt reconciliation never creates a version or replays an action.
"""
from copy import deepcopy
import json
from threading import RLock

from opendirector_backend.modules.assistant.rules import fingerprint,require,encoded
from opendirector_backend.modules.projects.service import utc_now
from opendirector_connection.discovery import read_private_json
from opendirector_contracts import ContractError
from .platform import PrivatePosixHostPlatform


class RetainedSkills:
    def __init__(self,library,paths):
        self.library=library;self.root=paths.application_paths().data/'skills'/'requests'
        self.platform=PrivatePosixHostPlatform();self.lock=RLock()

    def __getattr__(self,name):return getattr(self.library,name)

    def path(self,identity):
        self.library.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        return self.root/(identity+'.json')

    def read(self,path):
        record=read_private_json(path,max_bytes=4*1024*1024)
        require(self.path(record['request']['operationId'])==path and fingerprint(record['request'])==record['fingerprint'],
                'SKILL_RECORD_MISMATCH','保留的技能请求身份或指纹不符，未继续提交。')
        self.library.checked('Action',record['request'])
        with self.library.store.transaction() as db:
            row=db.execute('SELECT fingerprint,response FROM operations WHERE id=?',(record['request']['operationId'],)).fetchone() if db else None
        if row:
            require(row['fingerprint']==record['fingerprint'],'SKILL_OPERATION_ID_REUSED','技能回执与原请求不符。')
            result=self.library.checked('ActionResponse',json.loads(row['response']))
            record=dict(record,state='confirmed',response=result,error=None)
        else:
            require(record.get('response') is None,'SKILL_RECORD_MISMATCH','保留请求中的成功状态缺少正式回执，未作为成功返回。')
        return record

    def action(self,value):
        self.library.checked('Action',value);path=self.path(value['operationId']);digest=fingerprint(value)
        with self.lock:
            if path.exists():
                record=self.read(path)
                require(record['fingerprint']==digest,'SKILL_OPERATION_ID_REUSED','技能请求身份已用于不同内容。')
            else:
                record=dict(request=deepcopy(value),fingerprint=digest,state='prepared',response=None,error=None,createdAt=utc_now())
                self.platform.write_private(path,record)
            if record['response'] is not None:return record['response']
            record.update(state='unknown',error=None);self.platform.write_private(path,record)
            try:result=self.library.action(value)
            except ContractError as error:
                record.update(state='refused',error=error.code);self.platform.write_private(path,record);raise
            record.update(state='confirmed',response=result);self.platform.write_private(path,record)
            return result

    def request(self,identity):
        path=self.path(identity)
        require(path.exists(),'SKILL_REQUEST_NOT_FOUND','没有该技能原请求，原填写内容应保留供显式重试。')
        with self.lock:return dict(contractVersion=1,record=self.read(path))

    def requests(self):
        with self.lock:
            items=[];issues=[];size=0
            for path in sorted(self.root.glob('*.json')) if self.root.exists() else []:
                try:
                    record=self.read(path)
                    if record['state'] in {'confirmed','refused'}:continue
                    length=len(encoded(record).encode())
                    if len(items)>=20 or size+length>4*1024*1024:issues.append('另有保留请求，请处理当前批次后刷新。');break
                    items.append(record);size+=length
                except (ContractError,OSError,ValueError,KeyError):issues.append('有技能原请求无法读取，请保留原文件并核对。')
            return dict(contractVersion=1,items=items,issues=issues)

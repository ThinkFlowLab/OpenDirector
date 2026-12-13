"""File input and identities only. Skill parsing belongs to the shared backend."""
import base64
from pathlib import Path
import sys

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads


def skill_request(args):
    if args.action=='list':
        return 'list',dict(contractVersion=1,search=args.search,source=args.source,after=loads(args.after) if args.after else None,limit=args.limit)
    if args.action=='download':return 'export',dict(contractVersion=1,skillId=args.skill_id,version=args.version)
    if args.action=='show':return 'get',dict(contractVersion=1,skillId=args.skill_id,version=args.version)
    if args.action in {'copy','delete'}:
        value=dict(contractVersion=1,operationId=args.operation_id,action=args.action,skillId=args.skill_id)
        value.update(expectedVersion=args.expected_version) if args.action=='delete' else value.update(version=args.version,name=args.name)
        return 'action',value
    try:
        if args.file=='-':raw=sys.stdin.buffer.read(4*1024*1024+1)
        else:
            with Path(args.file).open('rb') as source:raw=source.read(4*1024*1024+1)
    except OSError:raise ContractError('REQUEST_FILE_UNAVAILABLE','Cannot read the skill input file') from None
    if len(raw)>4*1024*1024:raise ContractError('INVALID_ARGUMENT','Skill input exceeds 4 MiB')
    if args.action=='action':return 'action',loads(raw)
    if len(raw)>2*1024*1024:raise ContractError('INVALID_ARGUMENT','Skill file exceeds 2 MiB')
    if args.file=='-':raise ContractError('INVALID_ARGUMENT','Use skill action --file - for an exact JSON request')
    if args.action=='preview':return 'preview',dict(contractVersion=1,filename=Path(args.file).name,contentBase64=base64.b64encode(raw).decode('ascii'),targetSkillId=args.skill_id)
    return 'action',dict(contractVersion=1,operationId=args.operation_id,action='import',skillId=args.skill_id,
        expectedVersion=args.expected_version,filename=Path(args.file).name,contentBase64=base64.b64encode(raw).decode('ascii'))

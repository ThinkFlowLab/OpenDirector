"""Original command envelopes, independent of CLI process and host port lifetimes."""
from copy import deepcopy
from pathlib import Path

from opendirector_contracts import ContractCatalog,ContractError
from opendirector_connection.discovery import application_paths,data_key
from opendirector_connection.private_files import desktop_request_files

COMMAND='urn:opendirector:contracts:v1:commands#/$defs/ReplayableCommand'
ID='urn:opendirector:contracts:v1:core#/$defs/Id'


def validate_request(catalog,request):
    catalog.validate(COMMAND,request)
    identities=[(v['objectType'],v['id']) for v in request['expectedVersions']]
    if len(identities)!=len(set(identities)):
        raise ContractError('INVALID_ARGUMENT','Duplicate expectedVersions identity','/expectedVersions')
    return request


def equivalent(first,second):
    # The server also treats expectedVersions as an identity set and normalizes JSON numbers.
    def normalized(value):
        value=deepcopy(value)
        value['expectedVersions'].sort(key=lambda item:(item['objectType'],item['id']))
        return value
    return normalized(first)==normalized(second)


class RequestJournal:
    def __init__(self,paths=None,files=None):
        paths=paths or application_paths()
        self.root=paths.config/'hosts'/data_key(paths)/'cli-requests'
        self.files=files or desktop_request_files()
        self.catalog=ContractCatalog.builtin()

    def prepare(self,request):
        validate_request(self.catalog,request)
        self.files.directory(self.root)
        path=self.root/(request['projectId'] or 'creation')/(request['operationId']+'.json')
        self.files.publish_once(path,request)
        original=validate_request(self.catalog,self.files.read(path))
        if not equivalent(original,request):
            raise ContractError('OPERATION_ID_REUSED','A different request is already retained under this project and operation ID')
        return original,path

    def listing(self):
        items,issues=[],[]
        if self.root.is_symlink():raise ContractError('INVALID_REQUEST_PATH','Request directory is a symbolic link')
        if self.root.exists():
            for scope in sorted(self.root.iterdir()):
                if scope.name!='creation':
                    try:self.catalog.validate(ID,scope.name)
                    except ContractError:continue
                if scope.is_symlink() or not scope.is_dir():
                    issues.append({'path':str(scope),'code':'INVALID_REQUEST_PATH'});continue
                for path in sorted(scope.glob('*.json')):
                    try:
                        self.catalog.validate(ID,path.stem)
                        request=validate_request(self.catalog,self.files.read(path))
                        if request['operationId']!=path.stem or (request['projectId'] or 'creation')!=scope.name:
                            raise ContractError('REQUEST_ID_MISMATCH','Retained request identity mismatch')
                        items.append({'operationId':request['operationId'],'projectId':request['projectId'],
                            'command':request['command'],'requestFile':str(path)})
                    except (ContractError,OSError) as error:
                        issues.append({'path':str(path),'code':getattr(error,'code','REQUEST_FILE_UNAVAILABLE')})
        return {'contractVersion':1,'requests':items,'issues':issues}

    def scope(self,operation_id):
        self.catalog.validate(ID,operation_id)
        listing=self.listing()
        if listing['issues']:raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Inspect operation list: some retained requests could not be read')
        matches=[item for item in listing['requests'] if item['operationId']==operation_id]
        if len(matches)>1:raise ContractError('AMBIGUOUS_OPERATION','Specify --project: this operation ID occurs in multiple projects')
        return matches[0]['projectId'] if matches else None

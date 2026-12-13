"""Thin command-line adapters; original request envelopes are never rewritten on retry."""
import json
import os
from pathlib import Path
import sys
from threading import Event
from uuid import uuid4

from opendirector_contracts import ContractCatalog,ContractError
from opendirector_contracts.catalog import loads
from opendirector_connection.control import HostControl
from . import __version__
from .client import LocalClient
from .journal import RequestJournal,validate_request
from .parser import build_parser

ARGUMENT_CODES={'CLI_ARGUMENT_ERROR','INVALID_ARGUMENT','INVALID_JSON','DUPLICATE_JSON_KEY','INVALID_JSON_NUMBER',
    'INVALID_UNICODE','SCHEMA_VALIDATION_FAILED','UNKNOWN_SCHEMA','REQUEST_FILE_UNAVAILABLE','AMBIGUOUS_OPERATION','INVALID_LOCAL_URL','OUTPUT_EXISTS'}
BUSINESS_CODES={'OPERATION_ID_REUSED','CAPABILITY_UNAVAILABLE','PROJECT_NOT_FOUND','PROJECT_UNAVAILABLE','PROJECT_TRASHED',
    'PROJECT_BUSY','PROJECT_LIFECYCLE_PENDING','PROJECT_ALREADY_EXISTS','TRASH_ENTRY_UNAVAILABLE','VERSION_CONFLICT',
    'VERSION_REQUIRED','PROJECT_TASKS_ACTIVE','PROJECT_RECEIPT_PENDING','PROJECT_RECONCILIATION_REQUIRED','PROJECT_PUBLICATION_PENDING',
    'NOT_FOUND','SNAPSHOT_CHANGED','NODE_LOCKED','IMPACT_CHANGED','GROUP_CYCLE','INVALID_MEDIA','ASSET_KIND_MISMATCH',
    'TEXT_TOO_LARGE','UPLOAD_TOO_LARGE','CREATION_MODE_CONFLICT','CREATION_IN_PROGRESS','REFERENCE_IMPACT_REQUIRED','IMPORT_SOURCE_UNAVAILABLE',
    'GENERATION_SPEC_CHANGED','PROMPT_REFERENCE_INVALID','PARAMETERS_WITHOUT_MODEL','MODEL_UNAVAILABLE',
    'FILE_BATCH_INVALID','UNSUPPORTED_FILE_TYPE','UNSUPPORTED_MEDIA_CODEC','INVALID_FILE_NAME','IMPORT_TOKEN_IN_USE',
    'ASSET_DELETED','ASSET_DELETE_BLOCKED','ASSET_TASK_ACTIVE','ASSET_READ_ACTIVE','ASSET_PUBLICATION_PENDING','ASSET_RECOVERY_REQUIRED'}


def exit_code(error):
    if error.code=='MOTION_LIBRARY_ACTION_UNKNOWN':return 5
    if error.code.startswith('MOTION_LIBRARY_'):return 3
    if error.code in {'WEB_REQUEST_UNKNOWN','WEB_REQUEST_IN_PROGRESS'}:return 5
    if error.code.startswith(('AGENT_','WEB_')):return 3
    if error.code.startswith(('JOB_','EXECUTOR_')):return 3
    if error.code.startswith(('MODEL_','CHAT_')):return 3
    if error.code in {'RECEIPT_UNKNOWN','OPERATION_NOT_FOUND'}:return 5
    if error.code in ARGUMENT_CODES:return 2
    if error.code in BUSINESS_CODES:return 3
    if error.code.startswith(('HOST_','LOCAL_','INSTANCE_','INVALID_DISCOVERY')) or error.code in {'UNAUTHORIZED','ORIGIN_REJECTED'}:return 4
    return 1


def emit(value,*,diagnostic=False):
    print(json.dumps(value,ensure_ascii=False,allow_nan=False),file=sys.stderr if diagnostic else sys.stdout,flush=True)


def read_request(filename,*,query=False,schema=None):
    try:
        if filename=='-':raw=sys.stdin.buffer.read(8*1024*1024+1)
        else:
            with Path(filename).open('rb') as handle:raw=handle.read(8*1024*1024+1)
    except OSError as error:raise ContractError('REQUEST_FILE_UNAVAILABLE','Cannot read the requested JSON file') from error
    if len(raw)>8*1024*1024:raise ContractError('INVALID_ARGUMENT','Request file exceeds 8 MiB')
    value=loads(raw)
    if schema:
        try:return ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:models#/$defs/'+schema,value)
        except ContractError as error:raise ContractError(error.code,'Model request does not match the public schema',error.path) from None
    if query:return ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:canvas#/$defs/Query',value)
    return validate_request(ContractCatalog.builtin(),value)


def command_for(args):
    if args.group=='motion-library' and args.action=='add':
        return dict(contractVersion=1,projectId=args.project_id,operationId=args.operation_id or str(uuid4()),
            command='motion.library_add',expectedVersions=[],payload=dict(libraryId=args.library_id,version=args.version,position=None))
    if args.group=='job' and args.action in {'cancel','reconcile','resume'}:
        return {'contractVersion':1,'projectId':args.project_id,'operationId':args.operation_id or str(uuid4()),
            'command':'job.'+args.action,'expectedVersions':[{'objectType':'job','id':args.job_id,'revision':args.expected_revision}],
            'payload':{'jobId':args.job_id}}
    if args.group=='command':return read_request(args.file)
    if args.group=='project' and args.action in {'create','rename','trash','delete'}:
        kind='trash' if args.action=='delete' else args.action
        identity=None if kind=='create' else args.project_id
        return {'contractVersion':1,'projectId':identity,'operationId':args.operation_id or str(uuid4()),'command':'project.'+kind,
            'expectedVersions':[] if kind=='create' else [{'objectType':'project','id':identity,'revision':args.expected_revision}],
            'payload':{'name':args.name} if kind in {'create','rename'} else {}}
    if args.group=='recycle' and args.action=='restore':
        return {'contractVersion':1,'projectId':args.project_id,'operationId':args.operation_id or str(uuid4()),'command':'project.restore',
            'expectedVersions':[{'objectType':'project','id':args.project_id,'revision':args.expected_revision}],
            'payload':{'trashId':args.trash_id}}
    return None


def host_command(args):
    if args.group=='doctor':
        from opendirector_connection.platforms import desktop_support
        support=desktop_support()
        return {'version':__version__,'python':sys.version.split()[0],'platform':sys.platform,
            'supportedPlatform':support['supported'],'platformSupport':support,'contractDocuments':len(ContractCatalog.builtin().documents())}
    control=HostControl()
    if args.group in {'start','launch'}:
        from opendirector_connection.discovery import local_url
        options={'port':args.port,'web_directory':args.web_dir,'dev_origins':[local_url(v) for v in args.dev_origin]}
        return control.start(**options) if args.group=='start' else control.launch(print_url=args.print_url,**options)
    if args.group=='stop':return control.stop()
    try:return control.status()
    except ContractError as error:
        if error.code not in {'HOST_NOT_RUNNING','HOST_UNAVAILABLE'}:raise
        from opendirector_connection.discovery import owner_lock_held
        if owner_lock_held():raise
        return {'contractVersion':1,'state':'stopped'}


def watch_changes(args):
    cursor,count,failures=args.after,0,0
    stop=Event()
    while not stop.is_set():
        observer=None
        try:
            client=LocalClient(args.url,timeout=args.timeout)
            observer=client.watch(args.project_id,cursor,stop=stop)
            for batch in observer:
                emit(batch);count+=1;cursor=batch['cursor'];failures=0
                if args.count is not None and count>=args.count:return
                if batch['status']=='resync_required':break
            else:raise ContractError('LOCAL_HOST_UNAVAILABLE','Observation disconnected; resuming its confirmed cursor')
        except ContractError as error:
            if error.code not in {'LOCAL_HOST_UNAVAILABLE','HOST_NOT_RUNNING','HOST_UNAVAILABLE','HOST_RECOVERING','HOST_STARTING'}:raise
            emit({'contractVersion':1,'status':'reconnecting','code':error.code,'after':cursor},diagnostic=True)
            stop.wait(min(.25*2**min(failures,4),5));failures+=1
        finally:
            if observer is not None:observer.close()


def main(argv=None):
    original,path=None,None
    transport=False
    try:
        args=build_parser(__version__).parse_args(argv)
        original=command_for(args)
        if original is not None:
            original,path=RequestJournal().prepare(original)
            transport=True
            receipt=LocalClient(args.url,timeout=args.timeout).submit(original)
            emit(receipt)
            if receipt['outcome']=='rejected':
                emit({'contractVersion':1,'code':receipt['error']['code'],'message':receipt['error']['message'],
                    'operationId':receipt['operationId'],'projectId':receipt['projectId'],'requestFile':str(path),
                    'recovery':receipt['error']['recovery']},diagnostic=True)
                return 3
            return 0
        if args.group in {'doctor','start','launch','status','stop'}:value=host_command(args)
        elif args.group=='schema':
            catalog=ContractCatalog.builtin()
            value={'contractVersion':1,'schemas':[doc['$id'] for doc in catalog.documents()]} if args.action=='list' else catalog.schema(args.reference)
        elif args.group=='operation' and args.action=='list':value=RequestJournal().listing()
        elif args.group=='query':
            query=read_request(args.file,query=True)
            transport=True;value=LocalClient(args.url,timeout=args.timeout).query(query)
        elif args.group=='job':
            if args.action=='list':
                payload={'limit':args.limit}
                for key,val in [('statuses',args.statuses),('targetNodeId',args.node_id),('bucket',args.bucket)]:
                    if val is not None:payload[key]=val
                if args.after:payload['after']=loads(args.after)
            else:
                payload={'jobId':args.job_id}
                if args.action=='wait':payload.update(afterRevision=args.after_revision,timeoutMs=args.wait_ms)
            query={'contractVersion':1,'projectId':args.project_id,'query':'job.'+args.action,'payload':payload}
            transport=True
            value=LocalClient(args.url,timeout=max(args.timeout,args.wait_ms/1000+5) if args.action=='wait' else args.timeout).query(query)
        elif args.group=='model':
            request=read_request(args.file,schema='Action') if args.action!='list' else None
            transport=True;client=LocalClient(args.url,timeout=args.timeout)
            value=client.model_list() if args.action=='list' else client.model_action(request)
        elif args.group=='chat':
            request=read_request(args.file,schema='ChatRequest') if args.action!='state' else None
            transport=True;client=LocalClient(args.url,timeout=args.timeout)
            if args.action=='state':value=client.chat_state(args.project_id)
            else:
                for event in client.chat_send(request):
                    emit(event)
                    if event['type']=='finished' and event['session']['state']!='completed':
                        emit({'contractVersion':1,'code':'CHAT_REPLY_INCOMPLETE','message':event['session']['error'],
                              'requestId':event['session']['requestId']},diagnostic=True)
                        return 3
                return 0
        elif args.group=='web':
            request=None
            if args.action=='lookup':request=dict(contractVersion=1,projectId=args.project_id,requestId=args.request_id)
            elif args.action=='request':
                try:
                    if args.file=='-':raw=sys.stdin.buffer.read(16385)
                    else:
                        with Path(args.file).open('rb') as handle:raw=handle.read(16385)
                except OSError:raise ContractError('REQUEST_FILE_UNAVAILABLE','Cannot read the requested JSON file') from None
                if len(raw)>16384:raise ContractError('INVALID_ARGUMENT','Web request file exceeds 16 KiB')
                request=loads(raw)
            transport=True;value=LocalClient(args.url,timeout=args.timeout).web_request(args.action,request)
            if value.get('status')=='failed':emit(value);return 3
            if value.get('status')=='dispatched':emit(value);return 5
        elif args.group=='motion-library':
            action=args.action
            if action=='list':request=dict(contractVersion=1,search=args.search,source=args.source,after=loads(args.after) if args.after else None,limit=args.limit)
            elif action=='show':action='get';request=dict(contractVersion=1,libraryId=args.library_id,version=args.version)
            elif action=='check-name':action='preview';request=dict(contractVersion=1,name=args.name)
            elif action=='delete':request=dict(contractVersion=1,operationId=args.operation_id,libraryId=args.library_id,expectedVersion=args.expected_version)
            else:
                try:
                    if args.file=='-':raw=sys.stdin.buffer.read(1024*1024+1)
                    else:
                        with Path(args.file).open('rb') as handle:raw=handle.read(1024*1024+1)
                except OSError:raise ContractError('REQUEST_FILE_UNAVAILABLE','Cannot read motion library request') from None
                if len(raw)>1024*1024:raise ContractError('INVALID_ARGUMENT','Motion library request exceeds 1 MiB')
                request=loads(raw)
            transport=True;value=LocalClient(args.url,timeout=args.timeout).motion_library_request(action,request)
        elif args.group=='skill':
            from .skill_requests import skill_request
            action,request=skill_request(args)
            transport=True;value=LocalClient(args.url,timeout=args.timeout).skill_request(action,request)
            if args.action=='download':
                import base64
                try:
                    with Path(args.output).open('xb') as output:output.write(base64.b64decode(value['contentBase64'],validate=True))
                except FileExistsError:raise ContractError('OUTPUT_EXISTS','Output file already exists') from None
                except OSError:raise ContractError('OUTPUT_UNAVAILABLE','Cannot write the output file') from None
                value={k:v for k,v in value.items() if k!='contentBase64'}
        elif args.group=='agent':
            if args.action in {'new','draft','submit','stop','reconcile','resume'}:
                if args.action=='new':request=dict(contractVersion=1,projectId=args.project_id,title=args.title)
                elif args.action in {'stop','reconcile','resume'}:
                    request=dict(contractVersion=1,projectId=args.project_id,runId=args.run_id)
                    if args.action=='resume':request['requestId']=args.request_id
                else:
                    # This is an Agent request, never a public command envelope.
                    try:
                        if args.file=='-':raw=sys.stdin.buffer.read(8*1024*1024+1)
                        else:
                            with Path(args.file).open('rb') as source:raw=source.read(8*1024*1024+1)
                    except OSError:
                        raise ContractError('REQUEST_FILE_UNAVAILABLE','Cannot read the Agent request file') from None
                    if len(raw)>8*1024*1024:raise ContractError('INVALID_ARGUMENT','Request file exceeds 8 MiB')
                    request=loads(raw)
                    if args.action=='submit' and args.skill_version is not None and args.skill is None:
                        raise ContractError('INVALID_ARGUMENT','--skill-version requires --skill')
                    if args.action=='submit' and args.skill is not None:
                        if not isinstance(request,dict) or not isinstance(request.get('input'),dict):
                            raise ContractError('INVALID_ARGUMENT','Agent input must be an object')
                        selection=dict(skillId=args.skill,version=args.skill_version)
                        if request['input'].get('skill') not in (None,selection):
                            raise ContractError('INVALID_ARGUMENT','CLI skill selection differs from the original input')
                        request['input']['skill']=selection
                transport=True;value=LocalClient(args.url,timeout=args.timeout).agent_action(args.action,request)
                emit(value);return 0
            names={'thread':'agent.session.thread','sessions':'agent.session.list','session':'agent.session.get','messages':'agent.session.messages',
                'runs':'agent.run.list','run':'agent.run.get','records':'agent.run.records','events':'agent.run.events'}
            payload={}
            if args.action in {'session','messages','thread'}:payload['sessionId']=args.session_id
            if args.action in {'run','records','events'}:payload['runId']=args.run_id
            if args.action=='runs':payload['sessionId']=args.session_id
            if args.action=='records':payload['kind']=args.kind
            if args.action=='thread':payload.update(before=args.before,limit=args.limit)
            elif args.action not in {'session','run'}:payload.update(after=args.after,limit=args.limit)
            request={'contractVersion':1,'projectId':args.project_id,'query':names[args.action],'payload':payload}
            ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:assistant#/$defs/Query',request)
            transport=True;value=LocalClient(args.url,timeout=args.timeout).agent_query(request)
        elif args.group=='upload':
            with Path(args.file).open('rb') as source:
                transport=True;value=LocalClient(args.url,timeout=args.timeout).upload(args.project_id,args.kind,source)
        elif args.group=='asset':
            transport=True;client=LocalClient(args.url,timeout=args.timeout)
            value=client.download_bundle(args.project_id,args.asset_ids,args.output) if args.action=='bundle' else client.download(args.project_id,args.asset_id,args.output)
        elif args.group=='project' and args.action=='watch':transport=True;watch_changes(args);return 0
        else:
            if args.group=='project' and args.action=='changes':
                ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:sync#/$defs/ChangesQuery',
                    {'contractVersion':1,'projectId':args.project_id,'query':'project.changes',
                     'payload':{'after':args.after,'limit':args.limit}})
            if args.group=='operation':
                identity=None if args.creation else args.project_id if args.project_id is not None else RequestJournal().scope(args.operation_id)
            transport=True
            client=LocalClient(args.url,timeout=args.timeout)
            if args.group=='health':value=client.read('/api/v1/health','HealthResponse')
            elif args.group=='capabilities':value=client.read('/api/v1/capabilities','CapabilityCatalog')
            elif args.group=='recycle':value=client.trash_projects()
            elif args.group=='operation':
                value=client.operation(identity,args.operation_id)
                emit(value)
                if value['status']=='not_found':
                    emit({'contractVersion':1,'code':'OPERATION_NOT_FOUND','message':'No confirmed receipt; query again or retry the original request',
                        'operationId':args.operation_id,'projectId':identity,'recovery':'query_operation'},diagnostic=True)
                    return 5
                return 3 if value['receipt']['outcome']=='rejected' else 0
            elif args.action=='list':value=client.workspace()
            elif args.action in {'show','snapshot'}:value=client.snapshot(args.project_id)
            elif args.action=='delete-check':value=client.delete_check(args.project_id)
            else:value=client.changes(args.project_id,args.after,args.limit)
        emit(value);return 0
    except KeyboardInterrupt:
        value={'contractVersion':1,'code':'INTERRUPTED','message':'Observation or CLI execution interrupted'}
        if original is not None:value.update(operationId=original['operationId'],projectId=original['projectId'],
            requestFile=str(path) if path else None,recovery='query_operation')
        emit(value,diagnostic=True);return 130
    except ContractError as error:
        value={'contractVersion':1,'code':error.code,'message':error.message,'path':error.path}
        if original is not None:value.update(operationId=original['operationId'],projectId=original['projectId'],
            requestFile=str(path) if path else None,recovery='query_operation' if error.code=='RECEIPT_UNKNOWN' else 'explicit_action')
        emit(value,diagnostic=True)
        if transport and error.code in {'INVALID_JSON','DUPLICATE_JSON_KEY','INVALID_JSON_NUMBER','INVALID_UNICODE','SCHEMA_VALIDATION_FAILED'}:return 4
        return exit_code(error)
    except BrokenPipeError:
        with open(os.devnull,'w') as sink:os.dup2(sink.fileno(),sys.stdout.fileno())
        return 0
    except OSError as error:
        value={'contractVersion':1,'code':'CLI_IO_ERROR','message':str(error)}
        if original is not None:value.update(operationId=original['operationId'],projectId=original['projectId'],requestFile=str(path) if path else None)
        emit(value,diagnostic=True);return 1

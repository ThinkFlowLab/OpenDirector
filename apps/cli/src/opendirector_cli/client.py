"""Thin local client; submissions retain their original operation identity."""
import json
import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4,uuid5,UUID
from http.client import HTTPException
from copy import deepcopy
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit,urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from threading import Event

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import loads
from opendirector_connection.discovery import discover,verified_instance,local_url,data_key,application_paths
from .sync import SYNC, validate_batch, sse_batches


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ContractError("LOCAL_REDIRECT_REJECTED", "The local host must not redirect API calls")


def verify_workspace(record):
    if record['dataKey']!=data_key(application_paths()):
        raise ContractError('HOST_RESTART_REQUIRED','Stop the previous host and start the current projects workspace before issuing data commands')
    return verified_instance(record)


class LocalClient:
    def __init__(self, url: str | None = None, timeout: float = 5, *, token: str | None = None):
        record=None
        if url is None:
            record=discover();verify_workspace(record);url=record['url'];token=record['token']
        parsed = urlsplit(url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ContractError("INVALID_LOCAL_URL", "Use an HTTP loopback host without a path")
        try:
            parsed.port
        except ValueError as error:
            raise ContractError("INVALID_LOCAL_URL", "Invalid port") from error
        self.url = url.rstrip("/")
        if token is None:
            try:
                record=discover()
                expected=urlsplit(record['url'])
                if parsed.port==expected.port:
                    verify_workspace(record);token=record['token']
            except ContractError as error:
                if error.code not in {'HOST_NOT_RUNNING'}:raise
        self.token=token
        self.timeout = timeout
        self.catalog = ContractCatalog.builtin()

    def _headers(self,headers=None):
        value=dict(headers or {})
        if self.token:value['Authorization']='Bearer '+self.token
        return value

    def read(self, path: str, response_schema: str) -> dict:
        return self._get(path,"urn:opendirector:contracts:v1:runtime#/$defs/"+response_schema)

    def _http_error(self,error,*,submission=False):
        try:value=self.catalog.validate('urn:opendirector:contracts:v1:runtime#/$defs/ErrorResponse',loads(error.read()))
        except ContractError:value=None
        if value is not None and (not submission or error.code<500):
            raise ContractError(value['code'],value['message'],value['path']) from error
        raise ContractError('RECEIPT_UNKNOWN' if submission else 'LOCAL_HOST_UNAVAILABLE',
            'Query the original operationId' if submission else 'Cannot read the local workbench') from error

    def _get(self,path,schema):
        try:
            with build_opener(ProxyHandler({}), NoRedirects).open(Request(self.url + path,headers=self._headers()), timeout=self.timeout) as response:
                value = loads(response.read())
        except HTTPError as error:self._http_error(error)
        except (OSError,HTTPException) as error:
            raise ContractError("LOCAL_HOST_UNAVAILABLE", "Cannot read the local workbench") from error
        return self.catalog.validate(schema,value)

    def _post(self, path, payload, *, submission=False, client_hint=False):
        request = Request(self.url + path, data=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8'),
                          headers=self._headers({'Content-Type': 'application/json', 'Accept': 'application/json',
                              **({'X-OpenDirector-Client':'cli'} if submission or client_hint else {})}), method='POST')
        try:
            with build_opener(ProxyHandler({}), NoRedirects).open(request, timeout=self.timeout) as response:
                return loads(response.read())
        except HTTPError as error:
            self._http_error(error,submission=submission)
        except (URLError, TimeoutError, OSError, HTTPException, ContractError) as error:
            raise ContractError('RECEIPT_UNKNOWN' if submission else 'LOCAL_HOST_UNAVAILABLE',
                'Query the original operationId' if submission else 'Cannot query the local workbench') from error

    def web_request(self, action, request=None):
        prefix='urn:opendirector:contracts:v1:web#/$defs/'
        if action=='status':return self._get('/api/v1/web/status',prefix+'StatusResponse')
        schema,response={'request':('Request','RequestResponse'),'lookup':('LookupRequest','RequestResponse')}[action]
        try:self.catalog.validate(prefix+schema,request)
        except ContractError as error:raise ContractError(error.code,'Web request does not match the public schema',error.path) from None
        value=self.catalog.validate(prefix+response,self._post('/api/v1/web/'+action,request,submission=action!='lookup'))
        if action in {'request','lookup'}:
            for key in ['projectId','requestId']+(['scopeId'] if action=='request' else []):
                if value[key]!=request[key]:raise ContractError('WEB_RESPONSE_MISMATCH','Web response belongs to another request')
        return value

    def motion_library_request(self, action, request):
        prefix='urn:opendirector:contracts:v1:motion-library#/$defs/'
        schema,response={'list':('ListRequest','ListResponse'),'get':('GetRequest','GetResponse'),
            'preview':('SavePreviewRequest','SavePreviewResponse'),'save':('SaveRequest','ActionResponse'),'delete':('DeleteRequest','ActionResponse')}[action]
        self.catalog.validate(prefix+schema,request)
        try:raw=self._post('/api/v1/motion-library/'+action,request,client_hint=True,submission=action in {'save','delete'})
        except ContractError as error:
            if action in {'save','delete'} and error.code in {'LOCAL_HOST_UNAVAILABLE','RECEIPT_UNKNOWN'}:
                raise ContractError('MOTION_LIBRARY_ACTION_UNKNOWN','Replay the SAME request and operationId '+request['operationId']) from None
            raise
        value=self.catalog.validate(prefix+response,raw)
        if action in {'save','delete'}:
            version=request['expectedVersion'] if action=='delete' else request['expectedVersion']+1 if request['libraryId'] else 1
            if value['operationId']!=request['operationId'] or value['action']!=action or value['item']['source']!='user' or (request.get('libraryId') and value['item']['libraryId']!=request['libraryId']) or value['item']['version']!=version:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Motion library receipt differs from the original request')
        elif action=='get':
            if value['item']['libraryId']!=request['libraryId'] or request['version'] is not None and value['item']['version']!=request['version']:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Motion library detail identity differs')
        elif action=='list':
            items=value['items'];offset=request['after']['offset'] if request['after'] else 0
            if len(items)>request['limit'] or len({v['libraryId'] for v in items})!=len(items) or any(request['source']!='all' and v['source']!=request['source'] for v in items) or value['nextCursor'] and value['nextCursor']['offset']!=offset+len(items):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Motion library page differs from requested scope')
        return value

    def skill_request(self, action, request):
        prefix='urn:opendirector:contracts:v1:skills#/$defs/'
        schema,response={'list':('ListRequest','ListResponse'),'get':('GetRequest','GetResponse'),'action':('Action','ActionResponse'),'preview':('ImportPreviewRequest','ImportPreviewResponse'),'export':('ExportRequest','ExportResponse')}[action]
        try:self.catalog.validate(prefix+schema,request)
        except ContractError as error:raise ContractError(error.code,'Skill request does not match the public schema',error.path) from None
        try:raw=self._post('/api/v1/skills/'+action,request,client_hint=True)
        except ContractError as error:
            if action=='action' and error.code=='LOCAL_HOST_UNAVAILABLE':
                raise ContractError('SKILL_ACTION_UNKNOWN','Skill result is unknown; replay the SAME request and operationId '+request['operationId']) from None
            raise
        value=self.catalog.validate(prefix+response,raw)
        if action=='action':
            if value['operationId']!=request['operationId'] or value['action']!=request['action'] or value['skill']['source']!='user':
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill management response differs from the original request')
            if request['action'] in {'register','import','delete'} and request['skillId'] is not None and value['skill']['skillId']!=request['skillId']:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill management returned a different identity')
        elif action in {'get','export'}:
            if value['skill']['skillId']!=request['skillId'] or request['version'] is not None and value['skill']['version']!=request['version']:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill detail returned a different identity or version')
        elif action=='preview':
            if (value['target']['skillId'] if value['target'] else None)!=request['targetSkillId']:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill import target differs from preview request')
        else:
            items=value['items'];offset=request['after']['offset'] if request['after'] else 0
            if len(items)>request['limit'] or len({v['skillId'] for v in items})!=len(items) or any(
                    request['source']!='all' and v['source']!=request['source'] for v in items):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill page differs from requested scope')
            if value['nextCursor'] and value['nextCursor']['offset']!=offset+len(items):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Skill page cursor did not advance correctly')
        return value

    def agent_action(self, action, request):
        prefix='urn:opendirector:contracts:v1:assistant#/$defs/'
        names={'new':('session','SessionCreateRequest','SessionGetResponse'),'draft':('draft','DraftSaveRequest','SessionGetResponse'),
               'submit':('submit','SubmitRequest','RunGetResponse'),
               'stop':('stop','StopRequest','RunGetResponse'),
               'reconcile':('reconcile','ReconcileRequest','ReconcileResponse'),
               'resume':('resume','ResumeRequest','ResumeResponse')}
        path,schema,response=names[action]
        try:self.catalog.validate(prefix+schema,request)
        except ContractError as error:
            raise ContractError(error.code,'Agent request does not match the public schema',error.path) from None
        try:
            raw=self._post('/api/v1/agent/'+path,request,client_hint=True)
        except ContractError as error:
            if action=='submit' and error.code=='LOCAL_HOST_UNAVAILABLE':
                raise ContractError('AGENT_ACCEPTANCE_UNKNOWN',
                    'Agent acceptance is unknown; query runs or resubmit the SAME input.requestId; do not generate a new identity') from None
            if action=='resume' and error.code=='LOCAL_HOST_UNAVAILABLE':
                raise ContractError('AGENT_RESUME_UNKNOWN',
                    'Resume acceptance is unknown; query the run/control or retry the SAME requestId '+request['requestId']) from None
            raise
        value=self.catalog.validate(prefix+response,raw)
        pid=request['input']['projectId'] if action=='submit' else request['projectId']
        item=value['session'] if action in {'new','draft'} else value['run']
        if value['projectId']!=pid or item['projectId']!=pid:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent action belongs to another project')
        if action=='draft' and item['sessionId']!=request['sessionId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Draft response session differs')
        if action=='submit' and (item['input']!=request['input'] or item['authorization']['mode']!=request['mode'] or
                request['modelId'] is not None and item['model']['modelId']!=request['modelId']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent acceptance differs from the original request')
        if action in {'stop','reconcile','resume'} and item['runId']!=request['runId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent control belongs to another run')
        if action=='resume' and value['requestId']!=request['requestId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Resume control identity differs from the original request')
        return value

    def agent_query(self, query):
        prefix='urn:opendirector:contracts:v1:assistant#/$defs/'
        self.catalog.validate(prefix+'Query',query)
        names={'agent.session.thread':'Thread','agent.session.list':'SessionList','agent.session.get':'SessionGet',
            'agent.session.messages':'SessionMessages','agent.run.list':'RunList',
            'agent.run.get':'RunGet','agent.run.records':'RunRecords','agent.run.events':'RunEvents'}
        value=self.catalog.validate(prefix+names[query['query']]+'Response',self._post('/api/v1/agent/query',query))
        if value['projectId']!=query['projectId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent response belongs to another project')
        payload=query['payload']
        if query['query'] in {'agent.session.get','agent.session.thread'} and (value['session']['sessionId']!=payload['sessionId'] or value['session']['projectId']!=query['projectId']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent session identity differs')
        if query['query']=='agent.run.get' and (value['run']['runId']!=payload['runId'] or value['run']['projectId']!=query['projectId']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent run identity differs')
        for key in ['runId','sessionId','kind']:
            if key in payload and key in value and value[key]!=payload[key]:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Agent response scope differs')
        for item in value.get('items',value.get('events',[])):
            if item['projectId']!=query['projectId'] or any(
                    key in payload and payload[key] is not None and key in item and item[key]!=payload[key]
                    for key in ['runId','sessionId','kind']):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Agent response item scope differs')
        if 'limit' in payload and len(value.get('items',value.get('events',[])))>payload['limit']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent response exceeds the requested page')
        if value.get('nextCursor') is not None and value['nextCursor']<=payload['after']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Agent page cursor did not advance')
        if query['query']=='agent.session.thread':
            if value['activeRun'] is not None and value['activeRun']['projectId']!=query['projectId'] or value['nextBefore'] is not None and payload['before'] is not None and value['nextBefore']>=payload['before']:
                raise ContractError('QUERY_RESPONSE_MISMATCH','Thread run scope or backwards cursor differs')
        if query['query']=='agent.run.events':
            sequences=[item['eventSequence'] for item in value['events']]
            if (value['after']!=payload['after'] or sequences!=list(range(payload['after']+1,payload['after']+1+len(sequences)))
                    or value['nextSequence']!=(sequences[-1] if sequences else payload['after'])
                    or value['latestSequence']<value['nextSequence']
                    or value['hasMore']!=(value['nextSequence']<value['latestSequence'])):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Agent event sequence differs')
        return value

    def model_list(self):
        return self._model_catalog_identity(self._get('/api/v1/models','urn:opendirector:contracts:v1:models#/$defs/Catalog'))

    @staticmethod
    def _model_catalog_identity(value):
        models={m['id']:m for m in value['models']}
        if len(models)!=len(value['models']) or any(identity and (identity not in models or models[identity]['kind']!=kind)
                for kind,identity in value['defaultModelIds'].items()):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Model catalog category identity does not match')
        return value

    def model_action(self,value):
        prefix='urn:opendirector:contracts:v1:models#/$defs/'
        try:self.catalog.validate(prefix+'Action',value)
        except ContractError as error:raise ContractError(error.code,'Model action does not match the public schema',error.path) from None
        result=self.catalog.validate(prefix+'ActionResponse',self._post('/api/v1/models/actions',value))
        if result['action']!=value['action'] or 'operationId' in value and result.get('operationId')!=value['operationId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Model action identity does not match')
        if 'config' in value and 'kind' in result and result['kind']!=value['config']['kind']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Model discovery or test category does not match')
        if result['action']=='voices' and result['modelConfigId']!=value['id']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Voice catalog model identity does not match')
        if 'catalog' in result:self._model_catalog_identity(result['catalog'])
        if result['action']=='operation' and result['receipt']:self._model_catalog_identity(result['receipt']['catalog'])
        return result

    def chat_state(self,project_id):
        value=self._get('/api/v1/chat/state?'+urlencode({'projectId':project_id}),'urn:opendirector:contracts:v1:models#/$defs/ChatState')
        if value['session'] and value['session']['projectId']!=project_id:raise ContractError('QUERY_RESPONSE_MISMATCH','Chat project does not match')
        return value

    def chat_send(self,value):
        prefix='urn:opendirector:contracts:v1:models#/$defs/'
        self.catalog.validate(prefix+'ChatRequest',value)
        request=Request(self.url+'/api/v1/chat',data=json.dumps(value,ensure_ascii=False).encode(),
                        headers=self._headers({'Content-Type':'application/json','Accept':'text/event-stream'}),method='POST')
        started=False;finished=False
        try:
            with build_opener(ProxyHandler({}),NoRedirects).open(request,timeout=self.timeout) as response:
                data=[];size=0
                for raw in response:
                    size+=len(raw)
                    if size>8*1024*1024:raise ContractError('CHAT_STREAM_INVALID','Chat event exceeds the limit')
                    line=raw.decode('utf-8').rstrip('\r\n')
                    if line.startswith('data:'):data.append(line[5:].lstrip())
                    elif not line and data:
                        event=self.catalog.validate(prefix+'ChatEvent',loads('\n'.join(data)));data=[];size=0
                        if event['type']=='started':
                            if started or event['requestId']!=value['requestId'] or event['modelId']!=value['modelId'] or value['sessionId'] and event['sessionId']!=value['sessionId']:
                                raise ContractError('QUERY_RESPONSE_MISMATCH','Chat request identity does not match')
                            started=True
                        elif not started or finished:raise ContractError('CHAT_STREAM_INVALID','Unexpected chat event')
                        if event['type']=='finished':
                            if event['session']['projectId']!=value['projectId'] or event['session']['requestId']!=value['requestId']:
                                raise ContractError('QUERY_RESPONSE_MISMATCH','Chat session identity does not match')
                            finished=True
                        yield event
            if not finished:raise ContractError('CHAT_STREAM_INTERRUPTED','Read the saved conversation; the request will not be retried')
        except HTTPError as error:self._http_error(error)
        except (OSError,HTTPException,UnicodeError):raise ContractError('CHAT_STREAM_INTERRUPTED','Read the saved conversation; the request will not be retried') from None

    def submit(self, command):
        command = deepcopy(command)
        self.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/ReplayableCommand', command)
        value = self._post('/api/v1/commands', command, submission=True)
        try:
            self.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Receipt', value)
            if (value['operationId'] != command['operationId'] or value['command'] != command['command'] or
                    command['projectId'] is not None and value['projectId'] != command['projectId']):
                raise ContractError('RECEIPT_MISMATCH', 'Receipt does not match the submitted operation')
        except ContractError as error:
            raise ContractError('RECEIPT_UNKNOWN', 'Query the original operationId') from error
        self._acknowledge(value['projectId'],value['operationId'])
        return value

    def _acknowledge(self,project_id,operation_id):
        try:self._post('/api/v1/operations/acknowledge',{'contractVersion':1,'projectId':project_id,'operationId':operation_id})
        except ContractError:pass  # The command receipt remains authoritative even if its observation is lost.

    def operation(self, project_id, operation_id):
        query = {'contractVersion': 1, 'projectId': project_id, 'query': 'operation.get', 'payload': {'operationId': operation_id}}
        self.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/OperationQuery', query)
        value = self._post('/api/v1/query', query)
        self.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/OperationResponse', value)
        if value['operationId'] != operation_id or project_id is not None and value['projectId'] != project_id:
            raise ContractError('OPERATION_RESPONSE_MISMATCH', 'Query response does not match the requested identity')
        if value['receipt'] is not None and (value['receipt']['operationId'] != operation_id or value['receipt']['projectId'] != value['projectId']):
            raise ContractError('OPERATION_RESPONSE_MISMATCH', 'Query receipt does not match its identity')
        if value['projectId'] is not None:self._acknowledge(value['projectId'],operation_id)
        return value

    def query(self,query):
        prefix='urn:opendirector:contracts:v1:canvas#/$defs/'
        self.catalog.validate(prefix+'Query',query)
        names={'history.status':'HistoryStatus','history.list':'HistoryList','node.get':'Get','node.search':'Search','node.results':'Results','node.capabilities':'Capabilities','nodes.delete_preview':'DeletePreview',
               'text.import_preview':'TextImportPreview','node.import_file_preview':'ImportFilePreview',
               'reference.status':'ReferenceStatus','reference.candidates':'ReferenceCandidates','creation.preflight':'CreationPreflight',
               'generation.get':'GenerationGet','generation.catalog':'GenerationCatalog','node.result_detail':'ResultDetail',
               'node.editor_context':'EditorContext','document.get':'DocumentGet','media.edit_context':'MediaEditContext','timeline.get':'TimelineGet','timeline.plan':'TimelinePlan'}
        if query['query']=='project.delta':
            prefix='urn:opendirector:contracts:v1:sync#/$defs/'
            names['project.delta']='Delta'
        if query['query'].startswith(('asset.','assets.')):
            prefix='urn:opendirector:contracts:v1:files#/$defs/'
            names.update({'asset.list':'AssetList','asset.get':'AssetGet','asset.usages':'AssetUsages','asset.summary':'AssetSummary','assets.delete_preview':'AssetDeletePreview'})
        if query['query'].startswith('job.'):
            prefix='urn:opendirector:contracts:v1:jobs#/$defs/'
            names.update({'job.list':'List','job.get':'Get','job.wait':'Wait'})
        if query['query'].startswith('motion.'):
            prefix='urn:opendirector:contracts:v1:motion#/$defs/'
            names.update({'motion.get':'Get','motion.plan':'Plan','motion.asset':'Asset','motion.review':'Review','motion.repair_plan':'RepairPlan','motion.inspect_plan':'InspectPlan','motion.inspection':'Inspection'})
        value=self.catalog.validate(prefix+names[query['query']]+'Response',self._post('/api/v1/query',query))
        if value['projectId']!=query['projectId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Query response belongs to another project')
        if query['query'] in {'motion.get','motion.plan','motion.review'} and (value['nodeId']!=query['payload']['nodeId']
                or 'resultVersionId' in query['payload'] and value['resultVersionId']!=query['payload']['resultVersionId']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Motion content belongs to another node or result')
        if query['query']=='motion.asset' and (value['assetId']!=query['payload']['assetId'] or
                value['program']['sourceFingerprint']!=value['fingerprint']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Motion program belongs to another asset')
        if query['query']=='timeline.plan' and value['nodeId']!=query['payload']['nodeId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Timeline plan belongs to another node')
        if query['query']=='timeline.get':
            if (value['node']['id']!=query['payload']['nodeId'] or value['node']['projectId']!=query['projectId']
                    or value['document']['ownerNodeId']!=value['node']['id']
                    or value['document']['id']!=value['node']['binding'].get('documentId')
                    or value['subtitle']['ownerNodeId']!=value['node']['id']
                    or value['subtitle']['id'] not in value['document']['data']['subtitleDocumentIds']):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Timeline ownership differs')
        if query['query']=='media.edit_context':
            if (value['nodeId']!=query['payload']['nodeId'] or value['node']['id']!=value['nodeId']
                    or value['node']['projectId']!=query['projectId']
                    or value['sourceResultVersionId']!=value['node']['currentResultVersionId']
                    or value['selectionRevision']!=value['node']['selectionRevision']
                    or value['asset'] and value['asset']['projectId']!=query['projectId']):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Media editing source identity differs')
        if query['query']=='generation.catalog':
            identities=[m['modelConfigId'] for m in value['items']]
            if (value['nodeId']!=query['payload'].get('nodeId')
                    or 'kind' in query['payload'] and value['kind']!=query['payload']['kind']
                    or len(set(identities))!=len(identities)
                    or value['defaultModelConfigId'] is not None and value['defaultModelConfigId'] not in identities
                    or any(len({c['key'] for c in m['capabilities']})!=len(m['capabilities'])
                        or any(c['kind']!=value['kind'] for c in m['capabilities']) for m in value['items'])):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Generation catalog identity differs')
        if query['query'].startswith('job.'):
            observations=value['items'] if query['query']=='job.list' else [value['task']]
            if any(o['job']['projectId']!=query['projectId'] or query['query']!='job.list' and o['job']['id']!=query['payload']['jobId'] for o in observations):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Task response identity differs')
            if query['query']=='job.get':
                job=value['task']['job'];snapshot=value['inputSnapshot']
                if job['kind']=='task_plan':
                    if snapshot is not None or job['targetNodeId'] is not None or job['outputs'] or value['adoptions']:
                        raise ContractError('QUERY_RESPONSE_MISMATCH','Plan task evidence differs')
                    return value
                if job['kind']=='asset_import':
                    if snapshot is not None or job['targetNodeId'] is not None or any(a['projectId']!=job['projectId'] or a['jobId']!=job['id'] or not any(o['resultVersionId']==a['resultVersionId'] for o in job['outputs']) for a in value['adoptions']):
                        raise ContractError('QUERY_RESPONSE_MISMATCH','Import task evidence differs')
                    return value
                if snapshot is None:raise ContractError('QUERY_RESPONSE_MISMATCH','Task input snapshot is missing')
                if (snapshot['id']!=job['inputSnapshotId'] or snapshot['projectId']!=job['projectId'] or snapshot['jobKind']!=job['kind'] or snapshot['configuration']['type']!=job['kind']
                        or snapshot['targetNode']['nodeId']!=job['targetNodeId'] or snapshot['operationId']!=job['operationId']
                        or any(a['projectId']!=job['projectId'] or a['jobId']!=job['id'] or
                            a['nodeId']!=job['targetNodeId'] and job['kind']!='motion_render' and not (job['kind']=='media_edit' and
                            snapshot['configuration'].get('operation',{}).get('key')=='video.extract_frames' and
                            any(o['resultVersionId']==a['resultVersionId'] and a['nodeId']==str(uuid5(UUID(job['id']),'frame-node/'+str(o['outputIndex']))) for o in job['outputs'])) or not any(o['resultVersionId']==a['resultVersionId'] for o in job['outputs']) for a in value['adoptions'])):
                    raise ContractError('QUERY_RESPONSE_MISMATCH','Task evidence identity differs')
                if job['kind']=='timeline_render' and job.get('outputNodeId') and (snapshot['configuration']['delivery']!='video_node' or job['outputNodeId']!=str(uuid5(UUID(job['id']),'timeline-video-node/0'))):
                    raise ContractError('QUERY_RESPONSE_MISMATCH','Timeline output node differs')
                if job['kind']=='motion_render':
                    delivery=snapshot['configuration'].get('output',{}).get('delivery','video_node')
                    if job.get('outputNodeId') and (delivery!='video_node' or job['outputNodeId']!=str(uuid5(UUID(job['id']),'motion-video-node/0'))):
                        raise ContractError('QUERY_RESPONSE_MISMATCH','Motion output node differs')
                    for adoption in value['adoptions']:
                        output=next(o for o in job['outputs'] if o['resultVersionId']==adoption['resultVersionId'])
                        name=('motion-image-node/' if delivery=='image_node' else 'motion-video-node/')+str(output['outputIndex'])
                        if delivery=='download' or delivery=='video_node' and output['outputIndex']!=0 or adoption['nodeId']!=str(uuid5(UUID(job['id']),name)):
                            raise ContractError('QUERY_RESPONSE_MISMATCH','Motion output evidence differs')
        if query['query']=='node.search' and any(entry['node']['projectId']!=query['projectId'] or
                entry['asset'] is not None and entry['asset']['projectId']!=query['projectId'] for entry in value['items']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Search entries belong to another project')
        if query['query'] in {'asset.get','asset.usages'} and value['assetId']!=query['payload']['assetId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Query response belongs to another asset')
        if query['query']=='asset.get' and value['entry']['asset']['id']!=query['payload']['assetId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Asset detail identity does not match')
        entries=value['items'] if query['query']=='asset.list' else [value['entry']] if query['query']=='asset.get' else []
        if query['query']=='asset.summary' and value['cover'] is not None:entries=[value['cover']]
        if any(entry['asset']['projectId']!=query['projectId'] for entry in entries):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Asset belongs to another project')
        if query['query']=='node.get' and value['node']['id']!=query['payload']['nodeId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Query response belongs to another node')
        if query['query'] in {'node.editor_context','document.get'}:
            p=query['payload']
            if value['nodeId']!=p['nodeId']:raise ContractError('QUERY_RESPONSE_MISMATCH','Editor context belongs to another node')
            if query['query']=='node.editor_context' and (value['node']['id']!=p['nodeId'] or value['node']['projectId']!=query['projectId']):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Editor context belongs to another project')
            if query['query']=='document.get' and (value['documentId']!=p['documentId'] or value['document']['id']!=p['documentId'] or value['context']['documentId']!=p['documentId'] or value['document']['ownerNodeId']!=p['nodeId'] or value['document']['projectId']!=query['projectId'] or value['context']['revision']!=value['document']['revision'] or value['context']['kind']!=value['document']['kind'] or p.get('revision') is not None and value['document']['revision']!=p['revision']):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Document identity does not match')
        if query['query']=='node.result_detail' and (value['nodeId']!=query['payload']['nodeId'] or value['result']['id']!=query['payload']['resultVersionId'] or value['result']['nodeId']!=value['nodeId'] or value['asset']['id']!=value['result']['asset']['assetId'] or value['asset']['projectId']!=query['projectId']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','History detail belongs to another result')
        if query['query'] in {'node.results','node.capabilities'} and value['nodeId']!=query['payload']['nodeId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Query response belongs to another node')
        if query['query'] in {'text.import_preview','node.import_file_preview'} and value['nodeId']!=query['payload']['nodeId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Import preview belongs to another node')
        if query['query']=='node.import_file_preview' and value['upload']['importToken']!=query['payload']['importToken']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Import preview belongs to another upload')
        if query['query']=='assets.delete_preview' and value['impact']['assetIds']!=query['payload']['assetIds']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Delete preview belongs to another asset selection')
        if query['query']=='nodes.delete_preview' and sorted(value['impact']['nodeIds'])!=sorted(query['payload']['nodeIds']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Delete preview belongs to another node selection')
        if query['query']=='reference.status':
            p=query['payload']
            if ('targetNodeId' in p and value['targetNodeId']!=p['targetNodeId'] or
                'referenceId' in p and (len(value['items'])!=1 or value['items'][0]['reference']['id']!=p['referenceId']) or
                any(i['targetNodeId']!=value['targetNodeId'] or i['reference']['projectId']!=query['projectId'] for i in value['items'])):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Reference status belongs to another reference or target')
        if query['query']=='reference.candidates' and (value['anchorNodeId']!=query['payload']['anchorNodeId'] or
                value['direction']!=query['payload']['direction']):
            raise ContractError('QUERY_RESPONSE_MISMATCH','Reference candidates belong to another anchor or direction')
        if query['query']=='creation.preflight' and value['nodeId']!=query['payload']['nodeId']:
            raise ContractError('QUERY_RESPONSE_MISMATCH','Preflight belongs to another node')
        if query['query']=='generation.get':
            pid,nid=query['projectId'],query['payload']['nodeId']
            node,spec=value['node'],value['spec']
            expected=[('node',nid,node['revision'])]+([('generation_spec',spec['id'],spec['revision'])] if spec else [])
            supplied=[(v['objectType'],v['id'],v['revision']) for v in value['expectedVersions']]
            if (value['nodeId']!=nid or node['id']!=nid or node['projectId']!=pid or
                node['binding'].get('generationSpecId')!=(spec['id'] if spec else None) or
                spec is not None and (spec['ownerNodeId']!=nid or spec['projectId']!=pid or spec['kind']!=node['kind']) or
                sorted(expected)!=sorted(supplied) or
                len({r['id'] for r in value['references']})!=len(value['references']) or
                any(spec is None or r['projectId']!=pid or r['targetSpecId']!=spec['id'] for r in value['references'])):
                raise ContractError('QUERY_RESPONSE_MISMATCH','Generation configuration, references or versions belong to another target')
        return value

    def trash_projects(self):
        return self._get('/api/v1/projects/trash','urn:opendirector:contracts:v1:recycle#/$defs/List')

    def empty_recycle(self,request):
        self.catalog.validate('urn:opendirector:contracts:v1:recycle#/$defs/EmptyRequest',request)
        value=self._post('/api/v1/projects/trash/empty',request,submission=True)
        return self._empty_result(value,request['operationId'])

    def recycle_cleanup(self,operation_id):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',operation_id)
        return self._empty_result(self._get(f'/api/v1/projects/trash/empty/{operation_id}',
            'urn:opendirector:contracts:v1:recycle#/$defs/EmptyBatch'),operation_id)

    def retry_recycle_cleanup(self,operation_id):
        request={'contractVersion':1,'operationId':operation_id}
        self.catalog.validate('urn:opendirector:contracts:v1:recycle#/$defs/EmptyRetryRequest',request)
        return self._empty_result(self._post(f'/api/v1/projects/trash/empty/{operation_id}/retry',request,submission=True),operation_id)

    def _empty_result(self,value,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:recycle#/$defs/EmptyBatch',value)
        if value['operationId']!=identity:raise ContractError('RECEIPT_MISMATCH','清理结果身份不匹配，请核对原请求。')
        return value

    def delete_check(self,project_id):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',project_id)
        value=self._get(f'/api/v1/projects/{project_id}/delete-check','urn:opendirector:contracts:v1:recycle#/$defs/DeleteCheck')
        if value['projectId']!=project_id or value['project']['id']!=project_id:
            raise ContractError('SNAPSHOT_RESPONSE_MISMATCH','Deletion check belongs to another project')
        return value

    def trash_project(self,project_id,expected_revision,*,operation_id=None):
        from uuid import uuid4,uuid5,UUID
        return self.submit({'contractVersion':1,'projectId':project_id,'operationId':operation_id or str(uuid4()),
            'command':'project.trash','expectedVersions':[{'objectType':'project','id':project_id,'revision':expected_revision}],'payload':{}})

    def restore_project(self,project_id,trash_id,expected_revision,*,operation_id=None):
        from uuid import uuid4,uuid5,UUID
        return self.submit({'contractVersion':1,'projectId':project_id,'operationId':operation_id or str(uuid4()),
            'command':'project.restore','expectedVersions':[{'objectType':'project','id':project_id,'revision':expected_revision}],'payload':{'trashId':trash_id}})

    def upload(self, project_id, kind, source,*,name=None):
        """Stream a binary file object; no server-side arbitrary path is submitted."""
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',project_id)
        options={'kind':kind}
        if kind=='auto':options['name']=name or Path(getattr(source,'name','')).name
        else:self.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/UploadKind',kind)
        request=Request(self.url+f'/api/v1/projects/{project_id}/uploads?'+urlencode(options),data=source,
            headers=self._headers({'Content-Type':'application/octet-stream','Accept':'application/json'}),method='POST')
        try:
            with build_opener(ProxyHandler({}),NoRedirects).open(request,timeout=self.timeout) as response:
                value=loads(response.read())
        except HTTPError as error:self._http_error(error)
        except (OSError,ContractError) as error:
            raise ContractError('UPLOAD_FAILED','Upload did not produce a confirmed staging token') from error
        self.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/UploadReceipt',value)
        if value['projectId']!=project_id or kind!='auto' and value['kind']!=kind:
            raise ContractError('UPLOAD_RESPONSE_MISMATCH','Upload response belongs to another request')
        return value

    def snapshot(self, project_id):
        query = {'contractVersion': 1, 'projectId': project_id, 'query': 'project.snapshot', 'payload': {}}
        self.catalog.validate(SYNC + 'SnapshotQuery', query)
        result = self.catalog.validate(SYNC + 'SnapshotResponse', self._post('/api/v1/query', query))
        if result['projectId'] != project_id or result['state']['project']['id'] != project_id:
            raise ContractError('SNAPSHOT_RESPONSE_MISMATCH', 'Snapshot belongs to another project')
        return result['state']

    def workspace(self):
        return self._get('/api/v1/workspace','urn:opendirector:contracts:v1:host#/$defs/WorkspaceInfo')

    def enter_workspace(self, project_id=None):
        payload = {'contractVersion': 1, 'projectId': project_id}
        self.catalog.validate('urn:opendirector:contracts:v1:host#/$defs/WorkspaceEnterInput', payload)
        value = self.catalog.validate('urn:opendirector:contracts:v1:host#/$defs/WorkspaceEntered',
                                     self._post('/api/v1/workspace/enter', payload))
        state = value['state']
        if state is not None and (state['project']['id'] != value['workspace']['projectId']
                or project_id is not None and state['project']['id'] != project_id):
            raise ContractError('SNAPSHOT_RESPONSE_MISMATCH', 'Canvas selection identity mismatch')
        return value

    def changes(self, project_id, after, limit=128):
        query = {'contractVersion': 1, 'projectId': project_id, 'query': 'project.changes',
                 'payload': {'after': after, 'limit': limit}}
        self.catalog.validate(SYNC + 'ChangesQuery', query)
        return validate_batch(self.catalog, self._post('/api/v1/query', query), project_id, after)

    def watch(self, project_id, after=0, *, stop=None):
        """Observe one SSE connection. Closing the iterator does not cancel any work."""
        self.catalog.validate(SYNC + 'ChangesQuery', {'contractVersion': 1, 'projectId': project_id,
            'query': 'project.changes', 'payload': {'after': after, 'limit': 128}})
        request = Request(self.url + f'/api/v1/projects/{project_id}/changes?after={after}',
                          headers=self._headers({'Accept': 'text/event-stream'}))
        try:
            with build_opener(ProxyHandler({}), NoRedirects).open(request, timeout=max(15, self.timeout)) as response:
                if response.headers.get_content_type() != 'text/event-stream':
                    raise ContractError('INVALID_CHANGE_STREAM', 'Expected an SSE change stream')
                yield from sse_batches(response, self.catalog, project_id, after, stop or Event())
        except HTTPError as error:
            if error.code < 500:
                value = self.catalog.validate('urn:opendirector:contracts:v1:runtime#/$defs/ErrorResponse', loads(error.read()))
                raise ContractError(value['code'], value['message'], value['path']) from error
            raise ContractError('LOCAL_HOST_UNAVAILABLE', 'Cannot observe the local workbench') from error
        except (OSError, HTTPException, UnicodeDecodeError) as error:
            raise ContractError('LOCAL_HOST_UNAVAILABLE', 'Change stream disconnected') from error

    def follow(self, project_id, *, stop=None, retry_delay=.5, on_status=None):
        """Yield authoritative snapshots, reconnect from the last read cursor, and reset on truncation."""
        stop = stop or Event()
        state, reload, failures = None, True, 0
        def status(value, error=None):
            if on_status: on_status(value, error)
        while not stop.is_set():
            try:
                if reload:
                    status('loading' if state is None else 'resyncing')
                    updated = self.snapshot(project_id)
                    # Explicit resync replaces the cache, including a cursor ahead of the host.
                    # Normal incremental reads below still reject old snapshots.
                    state, reload = updated, False
                    yield deepcopy(state)
                status('connecting')
                observer = self.watch(project_id, state['changeCursor'], stop=stop)
                try:
                    for batch in observer:
                        if stop.is_set(): return
                        if batch['status'] == 'resync_required' or batch['after'] > state['changeCursor']:
                            reload = True
                            break
                        if batch['cursor'] > state['changeCursor']:
                            updated = self.snapshot(project_id)
                            if updated['changeCursor'] < max(state['changeCursor'], batch['cursor']):
                                raise ContractError('SNAPSHOT_RESPONSE_MISMATCH', 'Snapshot predates the observed change')
                            state = updated
                            yield deepcopy(state)
                        failures = 0
                        status('connected')
                finally:
                    observer.close()
                if reload: continue
                if stop.is_set(): return
                raise ContractError('LOCAL_HOST_UNAVAILABLE', 'Change stream ended')
            except ContractError as error:
                if stop.is_set(): return
                if error.code in {'UNAUTHORIZED', 'PROJECT_NOT_FOUND', 'PROJECT_TRASHED', 'UNSUPPORTED_STORAGE_VERSION',
                                  'UNSUPPORTED_COLLECTION_VERSION', 'UNSUPPORTED_VERSION'}:
                    status('error', error)
                    raise
                status('reconnecting', error)
                stop.wait(min(retry_delay * 2 ** min(failures, 4), 5))
                failures += 1

    def open_content(self,project_id,asset_id,*,byte_range=None):
        for identity in [project_id,asset_id]:self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        headers={'Range':byte_range} if byte_range is not None else {}
        request=Request(self.url+f'/api/v1/projects/{project_id}/assets/{asset_id}/content',headers=self._headers(headers))
        try:return build_opener(ProxyHandler({}),NoRedirects).open(request,timeout=self.timeout)
        except OSError as error:raise ContractError('ASSET_READ_FAILED','Cannot read registered asset content') from error

    def download(self,project_id,asset_id,output):
        asset=self.query({'contractVersion':1,'projectId':project_id,'query':'asset.get','payload':{'assetId':asset_id}})['entry']['asset']
        return self._save_download(project_id,output,lambda:self.open_content(project_id,asset_id),asset['metadata']['sizeBytes'],
            asset['fingerprint'],{'assetId':asset_id})

    def download_bundle(self,project_id,asset_ids,output):
        if Path(output).exists():raise ContractError('OUTPUT_EXISTS','Output file already exists')
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',project_id)
        options=self.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/ArchivePrepareInput',{'contractVersion':1,'assetIds':asset_ids})
        value=self.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/ArchivePrepared',self._post(f'/api/v1/projects/{project_id}/assets/archive',options))
        if value['projectId']!=project_id or value['assetIds']!=asset_ids:raise ContractError('QUERY_RESPONSE_MISMATCH','Archive identity does not match')
        def read():
            request=Request(self.url+f'/api/v1/projects/{project_id}/assets/archive/{value["downloadToken"]}',headers=self._headers())
            try:return build_opener(ProxyHandler({}),NoRedirects).open(request,timeout=self.timeout)
            except OSError as error:raise ContractError('ASSET_READ_FAILED','Cannot download the prepared archive') from error
        return self._save_download(project_id,output,read,value['sizeBytes'],None,{'assetIds':asset_ids})

    def _save_download(self,project_id,output,read,expected_size,expected_fingerprint,identity):
        target=Path(output).resolve();temporary=target.parent/('.opendirector-download-'+str(uuid4())+'.part')
        try:
            if target.exists():raise ContractError('OUTPUT_EXISTS','Output file already exists')
            digest=sha256();size=0
            with temporary.open('xb') as destination,read() as response:
                while block:=response.read(1024*1024):destination.write(block);digest.update(block);size+=len(block)
                destination.flush();os.fsync(destination.fileno())
            fingerprint='sha256:'+digest.hexdigest()
            if size!=expected_size or expected_fingerprint is not None and fingerprint!=expected_fingerprint:
                raise ContractError('ASSET_READ_FAILED','Downloaded bytes do not match the registered asset')
            os.link(temporary,target)  # Atomic publication without replacing an existing file.
            return {'contractVersion':1,'projectId':project_id,**identity,'output':str(target),'sizeBytes':size,'fingerprint':fingerprint}
        except FileExistsError as error:raise ContractError('OUTPUT_EXISTS','Output file already exists') from error
        except (OSError,HTTPException) as error:raise ContractError('DOWNLOAD_FAILED','Could not download the asset to the requested local path') from error
        finally:temporary.unlink(missing_ok=True)

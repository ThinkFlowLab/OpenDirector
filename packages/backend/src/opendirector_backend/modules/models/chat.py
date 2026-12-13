"""Basic persisted dialogue; no project tools, generation jobs or automatic retries."""
import asyncio
from copy import deepcopy
import json
from threading import RLock
import time
from uuid import uuid4

from opendirector_contracts import ContractError


class ChatService:
    def __init__(self,models,projects):
        self.models=models;self.store=models.store;self.projects=projects
        self.live=set();self.tasks={};self.lock=RLock()

    def cancel(self,value):
        self.models.checked('CancelRequest',value)
        with self.lock,self.store.transaction() as tx:
            row=tx.execute('SELECT c.value FROM chats c JOIN chat_requests r ON r.session_id=c.id WHERE r.id=? AND c.project_id=?',
                           (value['requestId'],value['projectId'])).fetchone()
            if not row:raise ContractError('NOT_FOUND','该回复请求不属于指定画布。')
            task=self.tasks.get(value['requestId'])
            if task:task.cancel()
        return {'contractVersion':1,'cancelled':bool(task)}

    def write(self,tx,session):
        tx.execute('INSERT OR REPLACE INTO chats VALUES(?,?,?,?)',
                   (session['id'],session['projectId'],json.dumps(session,ensure_ascii=False),time.time()))

    def read(self,project_id,session_id=None,request_id=None):
        self.projects.read(project_id)
        with self.lock,self.store.transaction() as tx:
            if request_id:
                row=tx.execute('SELECT c.value FROM chats c JOIN chat_requests r ON r.session_id=c.id WHERE c.project_id=? AND r.id=?',(project_id,request_id)).fetchone()
            elif session_id:row=tx.execute('SELECT value FROM chats WHERE project_id=? AND id=?',(project_id,session_id)).fetchone()
            else:row=tx.execute('SELECT value FROM chats WHERE project_id=? ORDER BY updated DESC LIMIT 1',(project_id,)).fetchone()
            session=json.loads(row[0]) if row else None
            if session and session['state']=='running' and session['requestId'] not in self.live:
                session.update(state='interrupted',error='上次连接已中断，保留已有回复；不会自动重发。');self.write(tx,session)
        return self.models.checked('ChatState',{'contractVersion':1,'session':session})

    def reserve(self,value):
        self.models.checked('ChatRequest',value);self.projects.read(value['projectId'])
        if not value['text'].strip():raise ContractError('INVALID_ARGUMENT','请输入消息。')
        config=self.models.config(value['modelId'])
        if config['kind']!='text':raise ContractError('MODEL_KIND_MISMATCH','对话仅能选择对话与文本类别的模型。')
        self.models.adapter.headers(config)
        with self.lock,self.store.transaction() as tx:
            if tx.execute('SELECT 1 FROM chat_requests WHERE id=?',(value['requestId'],)).fetchone():
                raise ContractError('CHAT_REQUEST_EXISTS','该回复请求已经提交；请重新读取会话，不会重复调用。')
            if value['sessionId']:
                row=tx.execute('SELECT value FROM chats WHERE id=? AND project_id=?',(value['sessionId'],value['projectId'])).fetchone()
                if not row:raise ContractError('NOT_FOUND','会话不属于当前画布。')
                session=json.loads(row[0])
                if session['requestId'] in self.live:raise ContractError('CHAT_BUSY','该会话仍在回复中。')
            else:session={'id':str(uuid4()),'projectId':value['projectId'],'modelId':None,'messages':[],
                          'state':'idle','requestId':None,'error':''}
            if len(session['messages'])>=200 or sum(len(m['content'])+len(m.get('reasoning_content','')) for m in session['messages'])>1000000:
                raise ContractError('CHAT_LIMIT','当前会话消息已达上限，请新建会话。')
            messages=[]
            rows=session['messages']
            for index in range(0,len(rows)-1,2):
                user,assistant=rows[index:index+2]
                if not assistant['complete']:continue
                messages.append({'role':'user','content':user['content']})
                response={'role':'assistant','content':assistant['content']}
                if assistant['modelId']==value['modelId'] and assistant.get('reasoning_content'):
                    response['reasoning_content']=assistant['reasoning_content']
                messages.append(response)
            messages.append({'role':'user','content':value['text']})
            if sum(len(m.get('content',''))+len(m.get('reasoning_content','')) for m in messages)>500000:
                raise ContractError('CHAT_LIMIT','当前上下文过长，请新建会话。')
            session['messages'] += [{'role':'user','content':value['text'],'modelId':value['modelId'],'complete':True},
                                    {'role':'assistant','content':'','reasoning_content':'','raw':{
                                        'model':config['modelName'],'providerId':config['providerId'],'url':config['url'],
                                        'configurationRevision':config['modelRevision'],'requestId':value['requestId']},'modelId':value['modelId'],'complete':False}]
            session.update(state='running',modelId=value['modelId'],requestId=value['requestId'],error='')
            tx.execute('INSERT INTO chat_requests VALUES(?,?)',(value['requestId'],session['id']))
            self.write(tx,session);self.live.add(value['requestId'])
        return session,config,messages

    async def events(self,reserved):
        session,config,messages=reserved;output=session['messages'][-1];usage={};reason=''
        self.tasks[session['requestId']]=asyncio.current_task()
        try:
            yield {'type':'started','sessionId':session['id'],'requestId':session['requestId'],'modelId':session['modelId']}
            async for frame in self.models.adapter.stream(config,messages):
                delta=frame['delta'];content=delta.get('content') or '';thinking=delta.get('reasoning_content') or ''
                output['content']+=content;output['reasoning_content']+=thinking
                # Preserve provider extension fields and assemble streamed tools,
                # even though this phase never offers or executes project tools.
                for key,value in delta.items():
                    if key not in {'content','reasoning_content','tool_calls'}:output['raw'][key]=value
                for fragment in delta.get('tool_calls') or []:
                    tools=output['raw'].setdefault('tool_calls',[]);index=fragment.get('index',0)
                    if not isinstance(index,int) or not 0<=index<128:raise ContractError('MODEL_RESPONSE_INVALID','工具调用片段格式无效。')
                    while len(tools)<=index:tools.append({'id':'','type':'function','function':{'name':'','arguments':''}})
                    tool=tools[index]
                    if fragment.get('id'):tool['id']+=fragment['id']
                    for key in ['name','arguments']:
                        part=fragment.get('function',{}).get(key,'')
                        if not isinstance(part,str):part=json.dumps(part,ensure_ascii=False)
                        tool['function'][key]+=part
                usage=frame['usage'] or usage;reason=frame['finishReason'] or reason
                with self.store.transaction() as tx:self.write(tx,session)
                if content or thinking:yield {'type':'delta','content':content,'reasoning':thinking}
            if reason=='tool_calls' or output['raw'].get('tool_calls'):
                raise ContractError('MODEL_TOOLS_UNAVAILABLE','模型返回工具调用；本阶段尚未开放工具执行，已保留回复。')
            if reason!='stop' or not output['content'].strip():
                raise ContractError('MODEL_REPLY_INCOMPLETE','模型未完整返回正文，已保留收到的内容；可新建消息继续。')
            output['complete']=True;session.update(state='completed')
        except asyncio.CancelledError:
            session.update(state='cancelled',error='已停止接收，保留已有内容；远端可能已产生用量。');raise
        except ContractError as error:session.update(state='failed',error=error.message)
        except Exception:session.update(state='failed',error='回复读取失败，保留已有内容；不会自动重发。')
        finally:
            if session['state']=='running':session.update(state='interrupted',error='回复连接已中断，不会自动重发。')
            with self.lock:
                try:
                    with self.store.transaction() as tx:self.write(tx,session)
                finally:
                    self.live.discard(session['requestId']);self.tasks.pop(session['requestId'],None)
        yield self.models.checked('ChatEvent',{'type':'finished','session':deepcopy(session),'usage':usage,'finishReason':reason})

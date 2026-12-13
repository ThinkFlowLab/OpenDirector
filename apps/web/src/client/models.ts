import type {ModelsAction,ModelsActionResponse,ModelsCatalog,ModelsChatEvent,ModelsChatRequest,ModelsChatState,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';
import {readSse} from './sse';
import {cachedQuery,invalidateRead} from './queryCache';

async function response<T>(result:Response,definition:string):Promise<T>{
  if(!result.ok){
    let value:RuntimeErrorResponse;try{value=checked<RuntimeErrorResponse>('RuntimeErrorResponse',await result.json())}catch{throw Error('本地模型服务响应异常，请保留当前输入后重试读取。')}
    throw new SubmissionError(value);
  }
  return checked<T>(definition,await result.json());
}
function catalogIdentity(value:ModelsCatalog){
  if(new Set(value.models.map(m=>m.id)).size!==value.models.length||Object.entries(value.defaultModelIds).some(([kind,id])=>id&&!value.models.some(m=>m.id===id&&m.kind===kind)))throw Error('模型目录身份不一致。');
  return value;
}
let catalogFailed=false;
export async function readModels(signal?:AbortSignal){
  try{
    const value=await cachedQuery('models:catalog',async()=>catalogIdentity(await response<ModelsCatalog>(await sessionFetch('/api/v1/models'),'ModelsCatalog')),signal);
    catalogFailed=false;if(revision===null)revision=value.revision;return value;
  }catch(error){if(!(error instanceof DOMException&&error.name==='AbortError'))catalogFailed=true;throw error}
}
export async function modelAction(value:ModelsAction,signal?:AbortSignal){
  checked('ModelsAction',value);
  let result:ModelsActionResponse;
  try{result=await response<ModelsActionResponse>(await sessionFetch('/api/v1/models/actions',{method:'POST',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify(value)}),'ModelsActionResponse')}
  catch(error){
    if(error instanceof SubmissionError&&error.code==='VERSION_CONFLICT'){invalidateRead('models:');invalidateRead('generation:')}
    throw error;
  }
  if(result.action!==value.action||'operationId' in value&&'operationId' in result&&value.operationId!==result.operationId)throw Error('模型操作回执身份不匹配。');
  if('config' in value&&'kind' in result&&result.kind!==value.config.kind)throw Error('模型发现或测试的类别不匹配。');
  if(result.action==='voices'&&value.action==='voices'&&result.modelConfigId!==value.id)throw Error('音色目录的模型身份不匹配。');
  if('catalog' in result)catalogIdentity(result.catalog);
  if('catalog' in result||['discover','save','delete','default','operation'].includes(value.action)){
    invalidateRead('models:');invalidateRead('generation:');
  }
  if(result.action==='operation'&&result.receipt)catalogIdentity(result.receipt.catalog);
  return result;
}

const watchers=new Set<()=>void>();let revision:number|null=null,timer:ReturnType<typeof setInterval>|null=null,checking=false;
async function checkModels(){
  if(checking||typeof document!=='undefined'&&document.hidden)return;checking=true;
  try{
    const value=await response<{revision:number}>(await sessionFetch('/api/v1/models/revision'),'ModelsRevisionResponse');
    if(revision!==null&&revision!==value.revision||catalogFailed){invalidateRead('models:');invalidateRead('generation:');for(const watcher of watchers)watcher()}
    revision=value.revision;
  }catch{/* Existing reads show errors; a revision probe never clears working data. */}finally{checking=false}
}
export function watchModels(refresh:()=>void){
  watchers.add(refresh);
  void checkModels();
  if(!timer){timer=setInterval(()=>void checkModels(),5000);window.addEventListener('focus',checkModels);document.addEventListener('visibilitychange',checkModels)}
  return ()=>{watchers.delete(refresh);if(!watchers.size&&timer){clearInterval(timer);timer=null;revision=null;window.removeEventListener('focus',checkModels);document.removeEventListener('visibilitychange',checkModels)}};
}
export async function readChat(projectId:string,signal?:AbortSignal,requestId?:string){
  checked('CoreId',projectId);
  if(requestId)checked('CoreId',requestId);
  const value=await response<ModelsChatState>(await sessionFetch('/api/v1/chat/state?projectId='+projectId+(requestId?'&requestId='+requestId:''),{signal}),'ModelsChatState');
  if(value.session?.projectId!==projectId&&value.session)throw Error('会话工程身份不匹配。');
  return value;
}
export async function cancelChat(projectId:string,requestId:string){
  const input={contractVersion:1,projectId,requestId};checked('ModelsCancelRequest',input);
  return response(await sessionFetch('/api/v1/chat/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)}),'ModelsCancelResponse');
}
export async function* sendChat(value:ModelsChatRequest,signal:AbortSignal){
  checked('ModelsChatRequest',value);
  const result=await sessionFetch('/api/v1/chat',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
  if(!result.ok)await response(result,'ModelsChatState');
  if(!result.body)throw Error('回复连接没有内容。');
  let started=false,finished=false;
  for await(const frame of readSse(result.body)){
    const event=checked<ModelsChatEvent>('ModelsChatEvent',JSON.parse(frame.data));
    if(event.type==='started'){
      if(started||event.requestId!==value.requestId||event.modelId!==value.modelId||value.sessionId&&event.sessionId!==value.sessionId)throw Error('回复请求身份不匹配。');
      started=true;
      invalidateRead('models:'); // A new conversation changes model usage counts.
    }else if(!started||finished)throw Error('回复事件顺序无效。');
    if(event.type==='finished'){
      if(event.session.projectId!==value.projectId||event.session.requestId!==value.requestId||event.session.modelId!==value.modelId)throw Error('回复会话身份不匹配。');
      finished=true;
      invalidateRead('models:');
    }
    yield event;
  }
  if(!finished)throw Error('回复连接已中断，正在重新读取已保存内容；不会自动重发。');
}

import type {AssistantQuery,AssistantSession,AssistantRun,AssistantSubmitRequest,AssistantRunGetResponse,AssistantSessionGetResponse,AssistantComposerDraft,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';

export async function agentPost<T>(path:string,value:unknown,definition:string,signal?:AbortSignal):Promise<T>{
  const response=await sessionFetch('/api/v1/agent/'+path,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  return checked<T>(definition,await response.json());
}
export async function agentQuery<T>(projectId:string,query:AssistantQuery['query'],payload:unknown,definition:string,signal?:AbortSignal):Promise<T>{
  const value={contractVersion:1,projectId,query,payload};checked('AssistantQuery',value);
  const out=await agentPost<T&{projectId:string}>('query',value,definition,signal);
  if(out.projectId!==projectId)throw Error('助手返回的工程身份不一致。');return out;
}
export async function createAgentSession(projectId:string){
  const out=await agentPost<AssistantSessionGetResponse>('session',{contractVersion:1,projectId,title:'新对话'},'AssistantSessionGetResponse');
  if(out.projectId!==projectId||out.session.projectId!==projectId)throw Error('助手会话身份不一致。');return out.session;
}
export async function saveAgentDraft(projectId:string,session:AssistantSession,draft:AssistantComposerDraft){
  const input={contractVersion:1,projectId,sessionId:session.sessionId,expectedRevision:session.revision,draft};checked('AssistantDraftSaveRequest',input);
  const out=await agentPost<AssistantSessionGetResponse>('draft',input,'AssistantSessionGetResponse');
  if(out.projectId!==projectId||out.session.sessionId!==session.sessionId)throw Error('助手草稿身份不一致。');return out.session;
}
export async function submitAgent(value:AssistantSubmitRequest){
  checked('AssistantSubmitRequest',value);
  const out=await agentPost<AssistantRunGetResponse>('submit',value,'AssistantRunGetResponse');
  if(out.projectId!==value.input.projectId||out.run.requestId!==value.input.requestId||out.run.sessionId!==value.input.sessionId)throw Error('助手接受结果身份不一致。');return out.run;
}
export async function controlAgent(projectId:string,runId:string,action:'stop'|'reconcile'|'resume',requestId?:string):Promise<AssistantRun>{
  const input={contractVersion:1,projectId,runId,...(requestId?{requestId}:{})};
  const def=action==='stop'?'AssistantRunGetResponse':action==='reconcile'?'AssistantReconcileResponse':'AssistantResumeResponse';
  const out=await agentPost<{projectId:string;run:AssistantRun}>(action,input,def);
  if(out.projectId!==projectId||out.run.runId!==runId)throw Error('助手控制结果身份不一致。');return out.run;
}

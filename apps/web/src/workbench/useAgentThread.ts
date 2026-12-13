import {useEffect,useRef,useState,useCallback} from 'react';
import type {AssistantComposerDraft,AssistantSession,AssistantRun,AssistantRunPresentation,AssistantSessionListResponse,AssistantThreadResponse,AssistantSessionGetResponse,AssistantSubmitRequest,AssistantRunGetResponse,RuntimeErrorResponse} from '@opendirector/contracts';
import {agentQuery,createAgentSession,saveAgentDraft,submitAgent,controlAgent} from '../client/agent';
import {sessionFetch,SubmissionError} from '../client/local';
import {checked} from '../client/contracts';
import {emptyAssistantDraft,resolveComposer,composerSignature} from './assistantComposer';
const active=(r:AssistantRun)=>['queued','running','waiting_jobs','reconciling','stopping'].includes(r.status);
const same=(a:unknown,b:unknown)=>composerSignature(a)===composerSignature(b);
const errorText=(e:unknown)=>e instanceof Error?e.message:'助手暂不可用。';
export function useAgentThread(projectId:string,scope:string,open:boolean,enabled:boolean){
  const prefix=`opendirector:agent:${scope}:${projectId}:`;
  const [sessions,setSessions]=useState<AssistantSession[]>([]),[session,setSession]=useState<AssistantSession|null>(null);
  const [draft,setDraftState]=useState<AssistantComposerDraft>(emptyAssistantDraft),[runs,setRuns]=useState<AssistantRun[]>([]),[projectActive,setProjectActive]=useState<AssistantRun|null>(null);
  const [presentations,setPresentations]=useState<Record<string,AssistantRunPresentation>>({}),[loadingEarlier,setLoadingEarlier]=useState(false);
  const earlier=useRef<AbortController|null>(null);
  const [loading,setLoading]=useState(false),[submitting,setSubmitting]=useState(false),[error,setError]=useState(''),[draftError,setDraftError]=useState('');
  const [submittingSessionId,setSubmittingSessionId]=useState<string|null>(null);
  const [engineReady,setEngineReady]=useState(false),[engineChecking,setEngineChecking]=useState(false),[engineError,setEngineError]=useState('');
  const engineCheck=useRef<AbortController|null>(null);
  const stopRequests=useRef(new Map<string,AssistantRun>()),[stoppingRunIds,setStoppingRunIds]=useState<ReadonlySet<string>>(()=>new Set());
  const [conflict,setConflict]=useState<AssistantSession|null>(null),[saveTick,setSaveTick]=useState(0),[nextSessions,setNextSessions]=useState<number|null>(null),[nextRuns,setNextRuns]=useState<number|null>(null);
  const [pending,setPending]=useState<AssistantSubmitRequest|null>(()=>{try{const value=JSON.parse(sessionStorage.getItem(prefix+'pending')??'null');if(value)checked('AssistantSubmitRequest',value);return value}catch{return null}});
  const current=useRef({session,draft}),generation=useRef(0),alive=useRef(true),saving=useRef(false),accepted=useRef(false),initialized=useRef(false),pendingRef=useRef(pending),savingDone=useRef<Promise<void>|null>(null),draftBase=useRef<AssistantComposerDraft|null>(null);
  current.current={session,draft};pendingRef.current=pending;
  function presentationMap(page:AssistantThreadResponse){
    if(page.presentations.length!==page.items.length||new Set(page.presentations.map(v=>v.runId)).size!==page.items.length||page.presentations.some(v=>!page.items.some(r=>r.runId===v.runId)))throw Error('会话展示记录身份不一致。');
    return Object.fromEntries(page.presentations.map(v=>[v.runId,v]));
  }
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;generation.current++;earlier.current?.abort()}},[]);
  async function checkEngine(){
    engineCheck.current?.abort();const abort=new AbortController();engineCheck.current=abort;setEngineChecking(true);
    try{
      const response=await sessionFetch('/api/v1/agent/readiness',{signal:abort.signal});
      if(response.status!==204){
        const value=checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json());
        throw Error(value.message);
      }
      if(!abort.signal.aborted&&alive.current){setEngineReady(true);setEngineError('')}
    }catch(e){if(!abort.signal.aborted&&alive.current){setEngineReady(false);setEngineError(errorText(e))}}
    finally{if(!abort.signal.aborted&&alive.current)setEngineChecking(false)}
  }
  useEffect(()=>{if(open&&enabled)void checkEngine();return()=>engineCheck.current?.abort()},[open,enabled]);
  function localKey(sid:string){return prefix+'draft:'+sid}
  function keepLocal(value:AssistantComposerDraft,sid=current.current.session?.sessionId){if(!sid)return;try{sessionStorage.setItem(localKey(sid),JSON.stringify({draft:value,baseDraft:draftBase.current??current.current.session?.draft??emptyAssistantDraft()}))}catch{setDraftError('草稿未能写入浏览器，已有输入仍在本页，请保留内容。')}}
  function edit(next:AssistantComposerDraft){checked('AssistantComposerDraft',next);current.current.draft=next;setDraftState(next);keepLocal(next)}
  function persistPending(value:AssistantSubmitRequest|null){
    try{if(value)sessionStorage.setItem(prefix+'pending',JSON.stringify(value));else sessionStorage.removeItem(prefix+'pending')}
    catch{setError('提交身份未能保存到浏览器，本次尚未发送，请保留草稿并检查浏览器存储。');if(value)return false}
    pendingRef.current=value;setPending(value);return true;
  }
  const updateRun=useCallback((run:AssistantRun)=>{
    if(!alive.current||run.projectId!==projectId)return;
    const stopping=stopRequests.current.get(run.runId);
    if(stopping&&stopping.revision>run.revision)return;
    if(stopping)stopRequests.current.set(run.runId,run);
    setProjectActive(old=>active(run)?run:old?.runId===run.runId?null:old);
    setRuns(old=>{if(current.current.session?.sessionId!==run.sessionId)return old;
      const at=old.findIndex(r=>r.runId===run.runId);if(at>=0){if(old[at].revision===run.revision)return old;return old.map(r=>r.runId===run.runId?run:r)}return [...old,run]});
  },[projectId]);
  useEffect(()=>{
    if(!open||!enabled||!projectActive||projectActive.sessionId===session?.sessionId)return;
    const abort=new AbortController();let timer:ReturnType<typeof setTimeout>;
    const observe=async()=>{try{if(!document.hidden){const out=await agentQuery<AssistantRunGetResponse>(projectId,'agent.run.get',{runId:projectActive.runId},'AssistantRunGetResponse',abort.signal);if(out.run.runId!==projectActive.runId)throw Error('运行身份不一致。');if(!abort.signal.aborted)updateRun(out.run);if(!active(out.run))return}if(!abort.signal.aborted)timer=setTimeout(()=>void observe(),1000)}catch(e){if(!abort.signal.aborted)setError(errorText(e))}};
    void observe();return()=>{abort.abort();clearTimeout(timer)};
  },[open,enabled,projectActive?.runId,session?.sessionId,projectId]);
  async function load(sid:string){
    earlier.current?.abort();earlier.current=null;setLoadingEarlier(false);
    const token=++generation.current;setLoading(true);setError('');
    try{
      const [s,rr]=await Promise.all([
        agentQuery<AssistantSessionGetResponse>(projectId,'agent.session.get',{sessionId:sid},'AssistantSessionGetResponse'),
        agentQuery<AssistantThreadResponse>(projectId,'agent.session.thread',{sessionId:sid,before:null,limit:30},'AssistantThreadResponse')]);
      if(!alive.current||token!==generation.current)return;
      if(s.session.sessionId!==sid||s.session.projectId!==projectId)throw Error('助手会话身份不一致。');
      let value=s.session.draft,remoteConflict:AssistantSession|null=null;draftBase.current=s.session.draft;
      try{const local=sessionStorage.getItem(localKey(sid));if(local){
        const cache=JSON.parse(local),saved=checked<AssistantComposerDraft>('AssistantComposerDraft',cache.draft),base=checked<AssistantComposerDraft>('AssistantComposerDraft',cache.baseDraft);
        if(!same(saved,base)&&!same(saved,s.session.draft)){value=saved;if(!same(base,s.session.draft)){remoteConflict=s.session;draftBase.current=base}}
      }sessionStorage.setItem(prefix+'selected',sid)}catch{setDraftError('本机草稿无法恢复，请核对保存内容。')}
      const display=presentationMap(rr);
      for(const run of [...rr.items,...(rr.activeRun?[rr.activeRun]:[])]){
        const stopping=stopRequests.current.get(run.runId);
        if(stopping&&run.revision>stopping.revision)stopRequests.current.set(run.runId,run);
      }
      current.current={session:s.session,draft:value};setSession(s.session);setDraftState(value);setConflict(remoteConflict);setRuns(rr.items.filter(r=>r.sessionId===sid));setPresentations(display);setNextRuns(rr.nextBefore);setProjectActive(rr.activeRun);
      const unknown=pendingRef.current;
      if(unknown){const known=rr.items.find(r=>r.requestId===unknown.input.requestId);if(known){persistPending(null);if(same(value.parts,unknown.input.parts))edit({...value,parts:[]})}}
    }catch(e){if(alive.current&&token===generation.current)setError(errorText(e))}
    finally{if(alive.current&&token===generation.current)setLoading(false)}
  }
  async function listMore(after=0){
    const out=await agentQuery<AssistantSessionListResponse>(projectId,'agent.session.list',{after,limit:100},'AssistantSessionListResponse');
    if(!alive.current)return out;setSessions(old=>after?[...old,...out.items.filter(s=>!old.some(o=>o.sessionId===s.sessionId))]:out.items);setNextSessions(out.nextCursor);return out;
  }
  async function fresh(){
    if(submitting)return;setLoading(true);setError('');
    try{const s=await createAgentSession(projectId);if(!alive.current)return;setSessions(old=>[...old,s]);await load(s.sessionId)}catch(e){if(alive.current){setError(errorText(e));setLoading(false)}}
  }
  useEffect(()=>{
    if(!open||!enabled||!projectId||initialized.current)return;
    initialized.current=true;setLoading(true);
    void listMore().then(async list=>{if(!alive.current)return;let sid:string|null=null;try{sid=sessionStorage.getItem(prefix+'selected')}catch{}
      
      const chosen=sid??list.items.at(-1)?.sessionId;if(chosen)await load(chosen);else await fresh();
    }).catch(e=>{if(alive.current){setError(errorText(e));setLoading(false);initialized.current=false}});
  },[open,enabled,projectId]);
  async function flush():Promise<boolean>{
    if(saving.current){await savingDone.current;return flush()}
    if(conflict)return false;
    const base=current.current.session,value=current.current.draft;if(!base||same(base.draft,value))return true;
    const token=generation.current;let finished:()=>void=()=>{};savingDone.current=new Promise<void>(resolve=>{finished=resolve});saving.current=true;setDraftError('');
    try{
      let saved:AssistantSession;
      try{saved=await saveAgentDraft(projectId,base,value)}catch(e){
        const fresh=await agentQuery<AssistantSessionGetResponse>(projectId,'agent.session.get',{sessionId:base.sessionId},'AssistantSessionGetResponse');
        if(token!==generation.current||!alive.current)return false;
        if(same(fresh.session.draft,value))saved=fresh.session;
        else if(e instanceof SubmissionError&&e.code==='VERSION_CONFLICT'&&same(fresh.session.draft,base.draft))saved=await saveAgentDraft(projectId,fresh.session,value);
        else {if(e instanceof SubmissionError&&e.code==='VERSION_CONFLICT')setConflict(fresh.session);throw e}
      }
      if(alive.current&&token===generation.current){current.current.session=saved;draftBase.current=saved.draft;keepLocal(current.current.draft,saved.sessionId);setSession(saved)}return true;
    }catch(e){if(alive.current&&token===generation.current)setDraftError('草稿已保留：'+errorText(e));return false}
    finally{saving.current=false;finished();if(alive.current&&token===generation.current&&!same(current.current.draft,value))setSaveTick(n=>n+1)}
  }
  useEffect(()=>{if(!session||!enabled||loading||conflict||same(session.draft,draft))return;const timer=setTimeout(()=>void flush(),650);return()=>clearTimeout(timer)},[JSON.stringify(draft),session?.sessionId,loading,saveTick,conflict,enabled]);
  async function submit(modelId:string|null,original?:AssistantSubmitRequest){
    if(accepted.current||!current.current.session||!enabled)return;
    accepted.current=true;setSubmitting(true);setError('');
    const sid=current.current.session.sessionId,token=generation.current,captured=structuredClone(current.current.draft);
    setSubmittingSessionId(original?.input.sessionId??sid);
    try{
      if(!original&&!await flush()){setError('请先处理草稿保存或冲突，再发送。');return}
      if(!alive.current||token!==generation.current)return;
      const value=original??{contractVersion:1 as const,input:{contractVersion:1 as const,projectId,sessionId:sid,requestId:crypto.randomUUID(),parts:captured.parts,...resolveComposer(captured.parts),previousRunId:null},modelId,mode:captured.mode};
      if(!value.input.text.trim())return;
      checked('AssistantSubmitRequest',value);
      if(!persistPending(value))return;
      let run:AssistantRun;
      try{run=await submitAgent(value)}catch(e){if(e instanceof SubmissionError)persistPending(null);else setError('接受结果尚未确认，请使用原请求核对；不会自动重发。');throw e}
      if(!alive.current||token!==generation.current)return;
      persistPending(null);updateRun(run);
      edit({...current.current.draft,parts:same(current.current.draft.parts,value.input.parts)?[]:current.current.draft.parts,modelId:current.current.draft.modelId===null?run.model.modelId:current.current.draft.modelId});
    }catch(e){if(alive.current&&token===generation.current)setError(errorText(e))}
    finally{accepted.current=false;if(alive.current){setSubmitting(false);setSubmittingSessionId(null)}}
  }
  async function control(run:AssistantRun,action:'stop'|'reconcile'|'resume'){
    if(action==='stop'){
      if(stopRequests.current.has(run.runId)||active(run)&&run.stopRequested)return;
      stopRequests.current.set(run.runId,run);setStoppingRunIds(new Set(stopRequests.current.keys()));
    }
    setError('');let key=prefix+'resume:'+run.runId,id:string|undefined;
    if(action==='resume'){try{id=sessionStorage.getItem(key)??undefined}catch{}id??=crypto.randomUUID();try{sessionStorage.setItem(key,id)}catch{}}
    try{const out=await controlAgent(projectId,run.runId,action,id);if(alive.current){updateRun(out);if(action==='resume')try{sessionStorage.removeItem(key)}catch{}}}
    catch(e){if(alive.current)setError(errorText(e)+(action==='resume'?'；恢复响应未知时保留原控制身份，请核对后重试。':''))}
    finally{if(action==='stop'){stopRequests.current.delete(run.runId);if(alive.current)setStoppingRunIds(new Set(stopRequests.current.keys()))}}
  }
  async function moreRuns(){
    if(nextRuns===null||earlier.current||!session)return;const sid=session.sessionId,token=generation.current,abort=new AbortController();earlier.current=abort;setLoadingEarlier(true);
    try{const out=await agentQuery<AssistantThreadResponse>(projectId,'agent.session.thread',{sessionId:sid,before:nextRuns,limit:30},'AssistantThreadResponse',abort.signal);
      if(alive.current&&token===generation.current&&current.current.session?.sessionId===sid){const display=presentationMap(out);setRuns(old=>[...out.items.filter(r=>!old.some(o=>o.runId===r.runId)),...old]);setPresentations(old=>({...old,...display}));setNextRuns(out.nextBefore);setProjectActive(out.activeRun)}
    }catch(e){if(!abort.signal.aborted&&alive.current&&token===generation.current)setError(errorText(e))}
    finally{if(earlier.current===abort){earlier.current=null;if(alive.current)setLoadingEarlier(false)}}
  }
  function resolveConflict(useServer:boolean){if(!conflict)return;current.current.session=conflict;draftBase.current=conflict.draft;setSession(conflict);if(useServer)edit(conflict.draft);else keepLocal(current.current.draft);setConflict(null);setDraftError('');setSaveTick(n=>n+1)}
  return {sessions,session,draft,runs,presentations,projectActive,loading,loadingEarlier,submitting,submittingSessionId,engineReady,engineChecking,engineError,checkEngine,stoppingRunIds,error,draftError,conflict,pending,nextSessions,nextRuns,edit,load,fresh,listMore,moreRuns,flush,submit,control,updateRun,resolveConflict,setError};
}

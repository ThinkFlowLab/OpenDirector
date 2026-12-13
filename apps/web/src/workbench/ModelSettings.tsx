import {useEffect,useId,useRef,useState} from 'react';
import type {ModelsAction,ModelsConnectionInput,ModelsModel,ModelsTestResponse} from '@opendirector/contracts';
import {Dialog} from '../ui/Dialog';
import {Icon} from '../ui/Icon';
import {modelAction} from '../client/models';
import {SubmissionError} from '../client/local';
import {useModels} from './useModels';
import {ProviderSelect} from './ProviderSelect';
import {ProviderIcon} from './ProviderIcon';
import {ModelNameInput} from './ModelNameInput';
import {useNotifications} from '../notifications/Notifications';
import type {NotificationLevel} from '../notifications/store';
import './models.css';

const pendingKey='opendirector:model-operation';
type ModelMutation=Extract<ModelsAction,{action:'save'|'default'|'delete'}>;
type ModelKind=ModelsConnectionInput['kind'];
const categories=[['text','对话与文本'],['image','图片'],['video','视频'],['audio','音频']] as const;
export function ModelSettings({onClose}:{onClose:()=>void}){
  const formId=useId();
  const notifications=useNotifications(),noticeSequence=useRef(0),loadErrorSeen=useRef(false);
  const keyInput=useRef<HTMLInputElement>(null);
  const {catalog,error:loadError,refresh}=useModels();
  const [kind,setKind]=useState<ModelKind>('text');
  const models=catalog?.models.filter(model=>model.kind===kind)??[],defaultId=catalog?.defaultModelIds[kind];
  const providers=catalog?.providers.filter(provider=>provider.kinds.includes(kind))??[];
  const category=categories.find(([id])=>id===kind)![1];
  const [form,setForm]=useState<ModelsConnectionInput|null>(null),[busy,setBusy]=useState(false);
  const [options,setOptions]=useState<{id:string;name:string}[]>([]),[test,setTest]=useState<ModelsTestResponse|null>(null);
  const [deleting,setDeleting]=useState<ModelsModel|null>(null);
  const deleteKey=`model-settings:${formId}:delete`,deleteRegion=deleting?`${formId}-delete-${deleting.id}`:undefined;
  const deleteTarget=useRef<ModelsModel|null>(null),deleteTrigger=useRef<HTMLButtonElement|null>(null),writing=useRef(false);
  const [formRevision,setFormRevision]=useState(0),[deleteRevision,setDeleteRevision]=useState(0),[conflict,setConflict]=useState(false);
  const [pending,setPending]=useState(()=>{try{return sessionStorage.getItem(pendingKey)}catch{return null}});
  const request=useRef<AbortController|null>(null),turn=useRef(0),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;++turn.current;request.current?.abort()}},[]);
  useEffect(()=>()=>notifications.dismissKey(deleteKey),[notifications,deleteKey]);
  function cancelDelete(restoreFocus=true){
    deleteTarget.current=null;setDeleting(null);notifications.dismissKey(deleteKey);
    if(restoreFocus)requestAnimationFrame(()=>{if(mounted.current&&deleteTrigger.current?.isConnected)deleteTrigger.current.focus({preventScroll:true})});
  }
  useEffect(()=>{
    if(!deleting||form||!catalog){notifications.dismissKey(deleteKey);return}
    const current=catalog.models.find(model=>model.id===deleting.id);
    if(!current&&!busy){cancelDelete();return}
    const fallback=catalog.models.find(model=>model.kind===deleting.kind&&model.id!==deleting.id);
    const heading=`删除 ${current?.modelName??deleting.modelName} 的模型配置？`;
    const message=(deleting.kind==='text'?`${current?.usageCount??0} 个会话使用过该模型。\n相关选择将显示失效，历史内容保留。`:'使用该模型的节点选择将显示失效，历史和任务记录保留。')+
      (catalog.defaultModelIds[deleting.kind]===deleting.id?'\n'+(fallback?`删除后将默认使用 ${fallback.modelName}。`:'删除后该类别将暂无默认模型。'):'');
    notifications.notify({key:deleteKey,level:'warning',persistent:true,message,
      confirmation:{id:deleteRegion!,title:'删除模型配置',heading,busy,onCancel:()=>cancelDelete()},
      actions:[{label:'取消',disabled:busy,run:()=>cancelDelete()},
        {label:'删除',disabled:busy||!!pending||conflict,run:()=>{
          if(mounted.current&&deleteTarget.current?.id===deleting.id&&!writing.current&&!busy&&!pending&&!conflict)write('delete',deleting.id);
        }}]});
  },[deleting,deleteRegion,deleteKey,form,catalog,busy,pending,conflict,deleteRevision,notifications]);
  useEffect(()=>{
    if(!loadError){loadErrorSeen.current=false;notifications.dismissKey('model-settings:catalog-read');return}
    if(!loadErrorSeen.current){loadErrorSeen.current=true;notifications.notify({key:'model-settings:catalog-read',level:'error',message:loadError})}
  },[loadError,notifications]);
  function notify(message:string,level:NotificationLevel='info'){
    if(mounted.current)notifications.notify({key:`model-settings:${formId}:${++noticeSequence.current}`,message,level});
  }
  function failure(error:unknown,fallback:string){
    const missingKey=error instanceof SubmissionError&&error.code==='MODEL_KEY_REQUIRED';
    notify(missingKey?'请填写 API Key。':error instanceof Error?error.message:fallback,missingKey?'warning':'error');
    if(missingKey)requestAnimationFrame(()=>{if(mounted.current)keyInput.current?.focus()});
  }
  function remember(id:string|null){if(mounted.current)setPending(id);try{id?sessionStorage.setItem(pendingKey,id):sessionStorage.removeItem(pendingKey)}catch{/* memory still holds the operation identity */}}
  function update(patch:Partial<ModelsConnectionInput>){++turn.current;request.current?.abort();setBusy(false);setForm(v=>v?{...v,...patch}:v);setTest(null);if(['apiKey','keyAction','providerId'].some(k=>k in patch))setOptions([])}
  function edit(model?:ModelsModel){cancelDelete(false);setConflict(false);setFormRevision(catalog!.revision);setOptions([]);setTest(null);
    const nextKind=model?.kind??kind,available=catalog!.providers.filter(p=>p.kinds.includes(nextKind));
    const provider=available.find(p=>p.id===model?.providerId)??available[0];
    setKind(nextKind);setForm({id:model?.id??null,kind:nextKind,providerId:provider.id,modelName:model?.modelName??'',keyAction:'keep'});
  }
  function closeForm(){++turn.current;request.current?.abort();setForm(null);setConflict(false);setTest(null);setOptions([])}
  async function probe(action:'discover'|'test'){
    if(!form)return;
    const saved=catalog?.models.find(model=>model.id===form.id&&model.providerId===form.providerId);
    const hasKey=form.keyAction==='replace'?!!form.apiKey?.trim():form.keyAction==='keep'&&!!saved?.hasKey;
    if(!hasKey&&form.kind==='text'){notify('请填写 API Key。','warning');keyInput.current?.focus();return}
    const current=++turn.current;request.current?.abort();const abort=request.current=new AbortController();
    setBusy(true);
    try{
      const result=await modelAction({contractVersion:1,action,config:form},abort.signal);
      if(current!==turn.current||!mounted.current)return;
      if(result.action==='discover'){setOptions(result.models);notify(`已发现 ${result.models.length} 个模型`,'success')}
      if(result.action==='test'){setTest(result);notify(result.state==='passed'?'连接测试通过。':result.message,result.state==='passed'?'success':'error')}
    }catch(e){if(mounted.current&&current===turn.current&&!abort.signal.aborted)failure(e,'请求失败。')}
    finally{if(current===turn.current&&mounted.current)setBusy(false)}
  }
  async function mutate(value:ModelMutation){
    if(writing.current)return;writing.current=true;
    setBusy(true);const id=value.operationId;
    try{
      await modelAction(value);remember(null);if(!mounted.current)return;
      await refresh();if(!mounted.current)return;window.dispatchEvent(new Event('opendirector-models'));
      setForm(null);cancelDelete(false);setConflict(false);
      notify({save:'模型配置已保存。',default:'已设为默认模型。',delete:'模型配置已删除。'}[value.action],'success');
    }catch(e){
      if(e instanceof SubmissionError){if(!mounted.current)return;if(e.code==='VERSION_CONFLICT'){setConflict(true);notify('模型设置已变化，请处理配置冲突。','warning');await refresh()}else failure(e,'保存失败。')}
      else{remember(id);notify('操作结果尚未确认，请核对；不会自动重发。','warning')}
    }finally{writing.current=false;if(mounted.current)setBusy(false)}
  }
  async function reconcile(){
    if(!pending)return;setBusy(true);
    try{const result=await modelAction({contractVersion:1,action:'operation',operationId:pending});
      if(result.action==='operation'){remember(null);if(!mounted.current)return;await refresh();if(!mounted.current)return;window.dispatchEvent(new Event('opendirector-models'));
        notify(result.receipt?'已确认原操作，目录已刷新。':'未查到已提交操作；当前输入已保留，可重新保存。',result.receipt?'success':'warning');if(result.receipt){setForm(null);cancelDelete(false);setConflict(false)}}}
    catch(e){if(mounted.current)failure(e,'核对失败。')}finally{if(mounted.current)setBusy(false)}
  }
  function write(action:'delete'|'default',id:string){if(catalog)void mutate({contractVersion:1,action,id,operationId:crypto.randomUUID(),expectedRevision:action==='delete'?deleteRevision:catalog.revision})}
  return <Dialog title="模型接入" onClose={()=>{cancelDelete(false);onClose()}} onEscape={()=>deleting?cancelDelete():onClose()}
    ownedRegionId={deleteRegion} busy={busy} className={`model-settings${form?' model-settings--form':''}`}
    headingExtra={form&&<nav className="model-breadcrumb" aria-label="模型配置位置">
      <button type="button" className="model-back" disabled={busy} onClick={closeForm}><Icon name="chevron"/>返回模型列表</button>
      <span className="model-breadcrumb-separator" aria-hidden="true">/</span><h2 className="model-current-category">{category}</h2>
    </nav>}>
    {!form&&<div className="model-tabs" role="tablist" aria-label="模型类别">{categories.map(([id,label])=>{
      const available=catalog?.providers.some(provider=>provider.kinds.includes(id))??false;
      return <button key={id} role="tab" aria-selected={kind===id} disabled={!available||busy||!!pending} title={!available?'尚未开放':undefined}
        onClick={()=>{cancelDelete(false);setConflict(false);setKind(id)}}>{label}{!available&&<small>未开放</small>}</button>;
    })}</div>}
    <div className="model-settings-content" key={form?'form':'list'}>
    {pending&&<div className="model-feedback" role="status">操作结果尚未确认，请核对。不会自动重发。<button disabled={busy} onClick={()=>void reconcile()}>核对操作</button></div>}
    {conflict&&catalog&&<div className="model-feedback model-conflict" role="status">模型设置已变化，当前输入已保留。{form?.id&&catalog.models.find(m=>m.id===form.id)&&<span>当前已保存：{catalog.models.find(m=>m.id===form.id)!.modelName} · {catalog.models.find(m=>m.id===form.id)!.url}。</span>}
      <p>更新基线后，密钥留空将保留当前已保存的密钥。</p>
      <button disabled={busy||!!(form?.id&&!catalog.models.some(m=>m.id===form.id))} onClick={()=>{setFormRevision(catalog.revision);setDeleteRevision(catalog.revision);setConflict(false)}}>保留输入并更新基线</button>
      {form?.id&&catalog.models.some(m=>m.id===form.id)&&<button disabled={busy} onClick={()=>edit(catalog.models.find(m=>m.id===form.id))}>重新载入已保存配置</button>}
    </div>}
    {!catalog?<p>{loadError?'模型设置暂不可用，正在重试…':'正在读取模型设置…'}</p>:form?<form id={formId} onSubmit={e=>{e.preventDefault();void mutate({contractVersion:1,action:'save',operationId:crypto.randomUUID(),expectedRevision:formRevision,config:form,testToken:test?.token??null})}}>
      <div className="model-fields">
        <div className="model-provider-field"><span>服务商</span><ProviderSelect providers={providers} value={form.providerId} disabled={busy}
          onChange={provider=>update({providerId:provider.id,keyAction:'clear',apiKey:'',modelName:''})}/></div>
        <label>API Key<input ref={keyInput} type="password" disabled={busy} autoComplete="new-password" value={form.apiKey??''} placeholder={form.keyAction==='clear'&&form.id?'保存后清除密钥':form.id&&catalog.models.find(m=>m.id===form.id)?.hasKey?'已配置，留空保留原密钥':'输入 API Key'} onChange={e=>update({apiKey:e.target.value,keyAction:e.target.value?'replace':'keep'})}/>
          {form.id&&form.keyAction==='clear'&&<small className="model-key-clearing">保存后将清除该连接的密钥。</small>}</label>
        {form.id&&<button className="model-clear" type="button" disabled={busy} onClick={()=>update({apiKey:'',keyAction:'clear'})}>清除已保存密钥</button>}
        <div className="model-name-field"><span>模型名称</span><ModelNameInput value={form.modelName} options={options} disabled={busy}
          onInvalid={()=>notify('请填写模型名称。','warning')} onChange={modelName=>update({modelName})}/></div>
      </div>
    </form>:<>
      <div className="model-section-heading"><h3>模型服务 <small>{models.length}</small></h3><button className="model-add" disabled={busy||!!pending||!providers.length} onClick={()=>edit()}><Icon name="plus"/>添加服务</button></div>
      <div className="model-list">{models.length===0&&<p className="model-empty">{kind==='text'?'尚未配置模型，添加服务后即可开始对话。':`尚未配置${category}模型。`}</p>}{models.map(model=><article className="model-card" key={model.id} data-model-id={model.id}>
        <div className="model-card-title"><ProviderIcon id={model.providerId}/><div className="model-card-info"><h3>{catalog.providers.find(p=>p.id===model.providerId)?.name} · {model.modelName}</h3><p>{model.url}</p></div>
          <div className="model-card-actions"><button className={`model-set-default${defaultId===model.id?' is-default':''}`} aria-pressed={defaultId===model.id}
            disabled={busy||!!pending||defaultId===model.id} onClick={()=>write('default',model.id)}>{defaultId===model.id?'默认':'设为默认'}</button>
            <button disabled={busy||!!pending} onClick={()=>edit(model)}>编辑</button><button className="model-delete" disabled={busy||!!pending} onClick={event=>{deleteTrigger.current=event.currentTarget;deleteTarget.current=model;setDeleting(model);setDeleteRevision(catalog.revision);setConflict(false)}}>删除</button>
          </div>
        </div>
      </article>)}</div>
    </>}
    </div>
    {form&&catalog&&<footer className="model-footer" aria-label="模型配置操作">
      <div className="model-probes"><button type="button" disabled={busy} onClick={()=>void probe('discover')}>{busy?'请求中…':'发现模型'}</button>{form.kind==='text'&&<button type="button" disabled={busy||!form.modelName.trim()} onClick={()=>void probe('test')}>测试连接</button>}</div>
      <div className="model-footer-actions"><button type="button" disabled={busy} onClick={closeForm}>取消</button><button form={formId} disabled={busy||!!pending||!form.modelName.trim()} type="submit">保存</button></div>
    </footer>}
  </Dialog>;
}

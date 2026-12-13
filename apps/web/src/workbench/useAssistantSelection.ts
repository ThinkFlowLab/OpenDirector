import {useLayoutEffect,useMemo,useRef,useState} from 'react';
import type {AssistantComposerParts,CoreNode} from '@opendirector/contracts';
import {composerLength} from './assistantComposer';
import {emptyCanvasSelection,insertSelectionReferences,selectionInsertionPoint,selectionReferences,type CanvasSelection} from './assistantSelection';

interface Batch {ids:string[];baseline:string;at:number;consumed:boolean}
interface State {sessionId:string|null;initialized:boolean;revision:number;batch:Batch|null}

export function useAssistantSelection(selection:CanvasSelection|undefined,scope:string,sessionId:string|null,loading:boolean,
  parts:AssistantComposerParts,caret:{start:number;end:number},nodes:Map<string,CoreNode>){
  const source=selection?.scope===scope?selection:emptyCanvasSelection,baseline=useMemo(()=>JSON.stringify(parts),[parts]);
  const [state,setState]=useState<State>({sessionId:null,initialized:false,revision:-1,batch:null});
  const current=useRef({state,source,sessionId,loading,parts,baseline,nodes});current.current={state,source,sessionId,loading,parts,baseline,nodes};
  useLayoutEffect(()=>{
    if(!sessionId||loading)return;
    setState(old=>{
      const batch=(at:number):Batch=>({ids:source.ids,baseline,at:selectionInsertionPoint(parts,at),consumed:false});
      if(old.sessionId!==sessionId)return {sessionId,initialized:true,revision:source.revision,batch:old.initialized?null:batch(composerLength(parts))};
      if(old.revision!==source.revision)return {...old,revision:source.revision,batch:batch(caret.end)};
      if(old.batch&&!old.batch.consumed&&old.batch.baseline!==baseline)return {...old,batch:batch(composerLength(parts))};
      return old;
    });
  },[sessionId,loading,source,baseline]);
  const tokens=useMemo(()=>state.sessionId===sessionId&&state.batch&&!state.batch.consumed?
    selectionReferences(state.batch.ids,nodes,parts):[],[state,sessionId,nodes,parts]);
  function take(){
    const value=current.current,batch=value.state.batch;
    if(value.loading||!value.sessionId||value.sessionId!==value.state.sessionId||!batch||batch.consumed||
      value.state.revision!==value.source.revision||value.baseline!==batch.baseline)return null;
    const next=insertSelectionReferences(value.parts,selectionReferences(batch.ids,value.nodes,value.parts),batch.at);
    if(!next.tokens.length)return null;
    const consumed={...value.state,batch:{...batch,consumed:true}};
    current.current={...value,state:consumed};setState(consumed);return next;
  }
  return {tokens,at:state.batch?.at??composerLength(parts),baseline:state.batch?.baseline,take};
}

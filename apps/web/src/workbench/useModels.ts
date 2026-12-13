import {useEffect,useRef,useState,useCallback} from 'react';
import type {ModelsCatalog} from '@opendirector/contracts';
import {readModels,watchModels} from '../client/models';

export function useModels(enabled=true){
  const [catalog,setCatalog]=useState<ModelsCatalog|null>(null),[error,setError]=useState('');
  const generation=useRef(0),request=useRef<AbortController|null>(null);
  const refresh=useCallback(async()=>{
    const turn=++generation.current;request.current?.abort();const abort=request.current=new AbortController();
    try{const next=await readModels(abort.signal);if(turn===generation.current){setCatalog(next);setError('')}return next}
    catch(e){if(turn===generation.current&&!abort.signal.aborted)setError(e instanceof Error?e.message:'模型设置读取失败。');return null}
  },[]);
  useEffect(()=>{if(!enabled)return;void refresh();const unwatch=watchModels(()=>void refresh());
    const changed=()=>void refresh();window.addEventListener('opendirector-models',changed);
    return()=>{++generation.current;request.current?.abort();unwatch();window.removeEventListener('opendirector-models',changed)};
  },[refresh,enabled]);
  return {catalog,error,refresh};
}

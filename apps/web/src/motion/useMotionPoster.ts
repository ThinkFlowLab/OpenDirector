import {useEffect,useMemo,useRef,useState} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {projectMotionSource,type MotionPreviewSource} from './previewSource';
import {useDeletedAssets} from '../workbench/AssetAvailability';
import {acquireMotionSourcePoster,type MotionPoster} from './previewCache';

export function useMotionPoster(asset:ProjectAsset,onReady?:()=>void,onFailure?:(failed:boolean)=>void){
  const deleted=useDeletedAssets(),source=useMemo(()=>projectMotionSource(asset),[asset.projectId,asset.id,asset.fingerprint]);
  const dependencies=[...deleted].filter(key=>key.startsWith(asset.projectId+':')).sort().join(',');
  return useMotionSourcePoster(source,dependencies,onReady,onFailure);
}
export function useMotionSourcePoster(source:MotionPreviewSource,dependencies='',onReady?:()=>void,onFailure?:(failed:boolean)=>void){
  const root=useRef<HTMLDivElement>(null),callbacks=useRef({onReady,onFailure});callbacks.current={onReady,onFailure};
  const [visible,setVisible]=useState(false),[foreground,setForeground]=useState(!document.hidden);
  const [poster,setPoster]=useState<MotionPoster|null>(null),[error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  useEffect(()=>{
    const observer=new IntersectionObserver(entries=>setVisible(entries.some(entry=>entry.isIntersecting)));
    if(root.current)observer.observe(root.current);
    const hidden=()=>setForeground(!document.hidden);document.addEventListener('visibilitychange',hidden);
    return()=>{observer.disconnect();document.removeEventListener('visibilitychange',hidden)};
  },[]);
  useEffect(()=>{
    setPoster(null);setError('');if(!visible||!foreground)return;
    let alive=true;callbacks.current.onFailure?.(false);const lease=acquireMotionSourcePoster(source,dependencies);
    void lease.task.then(value=>{if(alive){setPoster(value);callbacks.current.onReady?.()}}).catch(error=>{
      if(alive){setError(error instanceof Error?error.message:'动效暂时无法预览。');callbacks.current.onFailure?.(true)}
    });
    return()=>{alive=false;lease.release()};
  },[source.key,dependencies,visible,foreground,retry]);
  return {root,poster,error,visible:visible&&foreground,retry:()=>setRetry(n=>n+1)};
}

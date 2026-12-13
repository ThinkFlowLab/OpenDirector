import {useEffect,useMemo,useRef,useState} from 'react';
import {completeProjectStart,type WorkspaceController} from '../client/workspace';

type StartState='pending'|'complete';
const prefix='opendirector:project-start:';
const noProjects:readonly string[]=[];
/** Explicit UI receipts and host default-creation hints; never infer from an empty canvas. */
export function useProjectStart(root:string|undefined,projectId:string|undefined,controller:WorkspaceController,automaticPending:readonly string[]=noProjects){
  const memory=useRef(new Map<string,StartState>()),[revision,refresh]=useState(0);
  const key=root&&projectId?prefix+root+':'+projectId:'';
  const pending=useMemo(()=>{
    if(!key)return false;
    if(memory.current.has(key))return memory.current.get(key)==='pending';
    try{const stored=localStorage.getItem(key);if(stored==='pending'||stored==='complete')return stored==='pending'}catch{/* Use the host hint when storage is unavailable. */}
    return automaticPending.includes(projectId!);
  },[key,revision,automaticPending,projectId]);
  function write(target:string,state:StartState){
    memory.current.set(target,state);
    try{localStorage.setItem(target,state)}catch{/* Keep this page usable when device storage is unavailable. */}
    refresh(value=>value+1);
  }
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(root&&command.command==='project.create'&&receipt.outcome==='applied'&&receipt.projectId)
      write(prefix+root+':'+receipt.projectId,'pending');
  }),[root,controller]);
  useEffect(()=>{
    if(!root)return;
    for(const identity of automaticPending){
      const target=prefix+root+':'+identity;
      let complete=memory.current.get(target)==='complete';
      try{complete ||= localStorage.getItem(target)==='complete'}catch{/* The in-page choice remains authoritative. */}
      if(complete)void completeProjectStart(identity).catch(()=>{/* Retry on the next workspace refresh. */});
    }
  },[root,automaticPending,revision]);
  useEffect(()=>{
    const changed=(event:StorageEvent)=>{if(event.key===key){memory.current.delete(key);refresh(value=>value+1)}};
    window.addEventListener('storage',changed);return()=>window.removeEventListener('storage',changed);
  },[key]);
  return {pending,complete:()=>{if(key)write(key,'complete')}};
}

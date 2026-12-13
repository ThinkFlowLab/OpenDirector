import {useEffect,useRef} from 'react';
import type {WorkspaceView} from '../client/workspace';
import {sessionFetch} from '../client/local';
import type {PreviewCoordinator} from './previewPlayback';

/** Advisory device activity, independent of project facts or autosave. */
export function useWorkbenchActivity(view:WorkspaceView,playback:PreviewCoordinator,stopped:boolean){
  const latest=useRef({view,stopped});latest.current={view,stopped};
  useEffect(()=>{
    const clientId=crypto.randomUUID();let sequence=0,lastSent=0,lastBusy:boolean|undefined;
    let until=performance.now()+3000,disposed=false;const pointers=new Set<number>();
    const controllers=new Set<AbortController>();
    const send=(projectId:string|null,busy:boolean)=>{
      const controller=new AbortController();controllers.add(controller);
      const timer=setTimeout(()=>controller.abort(),5000);
      void sessionFetch('/api/v1/workspace/activity',{method:'POST',keepalive:projectId===null,
        signal:controller.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({contractVersion:1,clientId,projectId,busy,sequence:++sequence})
      }).catch(()=>{/* A lost activity hint cannot affect business saves. */}).finally(()=>{
        clearTimeout(timer);controllers.delete(controller);
      });
    };
    const tick=()=>{
      if(disposed)return;
      const {view,stopped}=latest.current,projectId=view.snapshot?.project.id;
      if(!projectId||stopped)return;
      const busy=!!(view.switching||view.saving||view.pending||view.intentPending||view.layoutPending||view.historyWorking||
        pointers.size||performance.now()<until||playback.getPlaying());
      if(busy!==lastBusy||performance.now()-lastSent>=10000){
        lastBusy=busy;lastSent=performance.now();send(projectId,busy);
      }
    };
    const interaction=()=>{until=performance.now()+3000;tick()};
    const down=(event:PointerEvent)=>{pointers.add(event.pointerId);interaction()};
    const up=(event:PointerEvent)=>{pointers.delete(event.pointerId);interaction()};
    const move=(event:PointerEvent)=>{if(event.buttons)interaction()};
    const hidden=()=>{pointers.clear();interaction()};
    for(const event of ['keydown','input','wheel'])document.addEventListener(event,interaction,{capture:true,passive:true});
    document.addEventListener('pointerdown',down,true);document.addEventListener('pointerup',up,true);
    document.addEventListener('pointercancel',up,true);document.addEventListener('pointermove',move,{capture:true,passive:true});
    document.addEventListener('visibilitychange',hidden);
    const release=playback.subscribe(tick),timer=setInterval(tick,500);tick();
    return()=>{
      disposed=true;clearInterval(timer);release();
      for(const event of ['keydown','input','wheel'])document.removeEventListener(event,interaction,true);
      document.removeEventListener('pointerdown',down,true);document.removeEventListener('pointerup',up,true);
      document.removeEventListener('pointercancel',up,true);document.removeEventListener('pointermove',move,true);
      document.removeEventListener('visibilitychange',hidden);
      for(const controller of controllers)controller.abort();
      send(null,false);
    };
  },[playback]);
}

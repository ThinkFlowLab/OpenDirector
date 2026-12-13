import {useEffect} from 'react';
import {readRecycle} from '../client/workspace';
import {getEmptyRecycle} from '../client/recycle';
import {SubmissionError} from '../client/local';
import {useNotifications} from './Notifications';
import {recycleCompletionTracker} from './recycleNotifications';

/** Keep watching accepted cleanup when its dialog has closed. */
export function useRecycleNotifications(scope:string|undefined,stopping:boolean){
  const center=useNotifications();
  useEffect(()=>{
    if(!scope||stopping)return;
    const tracker=recycleCompletionTracker(scope);
    let disposed=false,checking=false,again=false,timer:ReturnType<typeof setTimeout>|undefined;
    const poll=async()=>{
      if(disposed)return;
      checking=true;again=false;
      try{
        const value=await readRecycle();const batches=[...value.emptyBatches];
        for(const id of tracker.pending())if(!batches.some(b=>b.operationId===id)){
          try{batches.push(await getEmptyRecycle(id))}
          catch(reason){if(!(reason instanceof SubmissionError)||reason.code!=='RECYCLE_BATCH_NOT_FOUND')throw reason}
        }
        if(!disposed)tracker.observe(center,batches);
      }catch{ /* Existing connection feedback owns transport errors; keep pending IDs. */ }
      finally{
        checking=false;
        if(!disposed&&(again||tracker.pending().length))timer=setTimeout(()=>{void poll()},again?0:1200);
      }
    };
    const wake=()=>{if(disposed)return;if(checking){again=true;return}clearTimeout(timer);timer=setTimeout(()=>{void poll()},0)};
    const unsubscribe=tracker.subscribe(wake);
    void poll();
    return ()=>{disposed=true;clearTimeout(timer);unsubscribe()};
  },[scope,stopping,center]);
}

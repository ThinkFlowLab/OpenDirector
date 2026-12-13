import type {RecycleEmptyBatch} from '@opendirector/contracts';
import type {NotificationCenter} from './store';

type StoragePort=Pick<Storage,'getItem'|'setItem'>;
const identity=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Presentation state only: observing a result never acknowledges or changes cleanup. */
export class RecycleCompletionTracker {
  private waiting=new Map<string,string|null>();
  private seen=new Set<string>();
  private listeners=new Set<()=>void>();
  private key:string;
  constructor(private scope:string,private storage?:StoragePort){
    this.key='opendirector:recycle-notifications:v1:'+scope;
    try{
      const value=JSON.parse(storage?.getItem(this.key)??'null');
      if(value?.version===1){
        for(const id of value.seen??[])if(typeof id==='string'&&identity.test(id))this.seen.add(id);
        for(const [id,baseline] of value.waiting??[])if(identity.test(id)&&(baseline===null||typeof baseline==='string')&&!this.seen.has(id))this.waiting.set(id,baseline);
      }
    }catch{ /* A damaged display preference never changes business recovery. */ }
  }
  private save(){
    this.seen=new Set([...this.seen].slice(-1000));
    try{this.storage?.setItem(this.key,JSON.stringify({version:1,seen:[...this.seen],waiting:[...this.waiting]}))}catch{ /* Keep in-memory deduplication. */ }
  }
  pending(){return [...this.waiting.keys()]}
  subscribe(listener:()=>void){this.listeners.add(listener);return ()=>{this.listeners.delete(listener)}}
  begin(operationId:string,baseline:string|null=null){
    if(this.seen.has(operationId))return;
    this.waiting.set(operationId,baseline);this.save();
  }
  wake(){for(const listener of this.listeners)listener()}
  forget(operationId:string){this.waiting.delete(operationId);this.save()}
  observe(center:NotificationCenter,batches:readonly RecycleEmptyBatch[]){
    let changed=false;
    for(const batch of batches){
      const id=batch.operationId;
      if(batch.status==='running'){
        if(!this.seen.has(id)&&(!this.waiting.has(id)||this.waiting.get(id)!==null)){
          this.waiting.set(id,null);changed=true;
        }
      }else if(batch.status==='completed'){
        if(this.waiting.has(id)&&!this.seen.has(id))center.notify({key:`recycle-completed:${this.scope}:${id}`,
          level:'success',message:`已永久清理 ${batch.items.filter(i=>i.status==='deleted').length} 个工程。`});
        changed=this.waiting.delete(id)||changed;
        if(!this.seen.has(id)){this.seen.add(id);changed=true}
      }else if(this.waiting.has(id)){
        // Polling may see the unchanged partial result while retry is in flight.
        const baseline=this.waiting.get(id);
        if(baseline===null||baseline!==batch.updatedAt){this.waiting.delete(id);changed=true}
      }
    }
    if(changed){
      this.save();
      if(this.waiting.size)this.wake();
    }
  }
}

const trackers=new Map<string,RecycleCompletionTracker>();
export function recycleCompletionTracker(scope:string){
  let tracker=trackers.get(scope);
  if(!tracker){
    let storage:StoragePort|undefined;
    try{storage=localStorage}catch{ /* Work without durable display preferences. */ }
    tracker=new RecycleCompletionTracker(scope,storage);trackers.set(scope,tracker);
  }
  return tracker;
}

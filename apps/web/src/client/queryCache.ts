/** Reconstructible reads only. An invalidated in-flight result cannot refill the cache. */
const values=new Map<string,{at:number;value:unknown}>(),running=new Map<string,Promise<unknown>>();
let scope='';
function immutable<T>(value:T):T{
  if(value&&typeof value==='object'&&!Object.isFrozen(value)){
    Object.freeze(value);for(const item of Object.values(value))immutable(item);
  }
  return value;
}
export function queryScope(value:string){if(value!==scope){scope=value;invalidateQueries()}}
export function invalidateQueries(prefix=''){
  for(const map of [values,running])for(const key of map.keys())if(key.startsWith(prefix))map.delete(key);
}
export function cachedQuery<T>(key:string,read:()=>Promise<T>,signal?:AbortSignal,maxAge=30000):Promise<T>{
  if(signal?.aborted)return Promise.reject(new DOMException('Aborted','AbortError'));
  const name=scope+'|'+key,entry=values.get(name);
  let task:Promise<T>;
  if(entry&&Date.now()-entry.at<maxAge)task=Promise.resolve(entry.value as T);
  else {
    task=running.get(name) as Promise<T>;
    if(!task){
      task=Promise.resolve().then(read).then(value=>{
        immutable(value);
        if(running.get(name)===task){
          if(values.size>=256)values.delete(values.keys().next().value!);
          values.set(name,{at:Date.now(),value});
        }
        return value;
      }).finally(()=>{if(running.get(name)===task)running.delete(name)});
      running.set(name,task);
    }
  }
  if(!signal)return task;
  // Detaching a panel does not abort a read still used by another panel.
  return new Promise((resolve,reject)=>{
    const abort=()=>reject(new DOMException('Aborted','AbortError'));
    signal.addEventListener('abort',abort,{once:true});
    task.then(value=>{if(!signal.aborted)resolve(value)},error=>{if(!signal.aborted)reject(error)})
      .finally(()=>signal.removeEventListener('abort',abort));
  });
}

export function invalidateRead(prefix:string){
  for(const map of [values,running])for(const key of map.keys())if(key.startsWith(scope+'|'+prefix))map.delete(key);
}

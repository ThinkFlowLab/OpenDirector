/** Two bounded drawing leases per JS realm; waiters own no GL resources. */
let active=0;
const waiting:Array<{signal:AbortSignal;resolve:(release:()=>void)=>void;reject:(reason:unknown)=>void;abort:()=>void}>=[];
function lease(){
  active++;let released=false;
  return()=>{if(released)return;released=true;active--;drain()};
}
function drain(){
  while(active<2&&waiting.length){
    const next=waiting.shift()!;next.signal.removeEventListener('abort',next.abort);
    if(next.signal.aborted)next.reject(next.signal.reason);else next.resolve(lease());
  }
}
export function acquireSpatialSession(signal:AbortSignal):Promise<()=>void>{
  signal.throwIfAborted();
  if(active<2)return Promise.resolve(lease());
  return new Promise((resolve,reject)=>{
    const entry={signal,resolve,reject,abort:()=>{const at=waiting.indexOf(entry);if(at>=0)waiting.splice(at,1);reject(signal.reason)}};
    waiting.push(entry);signal.addEventListener('abort',entry.abort,{once:true});
  });
}
export function spatialSessionStatistics(){return {active,waiting:waiting.length}}

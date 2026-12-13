/** Bound metadata/file inspection work even when many project cards are visible. */
let active=0;
const queue:(()=>void)[]=[];
export async function libraryRequest<T>(signal:AbortSignal,read:()=>Promise<T>):Promise<T>{
  if(signal.aborted)throw new DOMException('Aborted','AbortError');
  await new Promise<void>((resolve,reject)=>{
    const start=()=>{signal.removeEventListener('abort',abort);active++;resolve()};
    const abort=()=>{const at=queue.indexOf(start);if(at>=0)queue.splice(at,1);reject(new DOMException('Aborted','AbortError'))};
    if(active<4)start();else{queue.push(start);signal.addEventListener('abort',abort,{once:true})}
  });
  try{if(signal.aborted)throw new DOMException('Aborted','AbortError');return await read()}
  finally{active--;queue.shift()?.()}
}

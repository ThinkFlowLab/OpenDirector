import {sessionFetch} from '../../../../apps/web/src/client/local';
export type PlaybackMode='single'|'export'|'timeline';
export type PlaybackEvent={id:string;at:number;kind:string;mode:PlaybackMode;detail:Record<string,unknown>};
export async function playbackApi(path:string,value?:unknown,keepalive=false){const response=await sessionFetch('/api/v1/validation/media-4d'+path,value?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value),keepalive}:{});const data=await response.json();if(!response.ok)throw Error(data.message??response.statusText);return data}
/** Keep original event identities on unknown responses; never replay playback or Jobs. */
export class PlaybackRecorder {
 requestId:string|null=null;queue:PlaybackEvent[]=[];private pending:Promise<void>|null=null;
 constructor(private failed:(error:unknown)=>void){}
 add(kind:string,mode:PlaybackMode,detail:Record<string,unknown>){if(!this.requestId)return;this.queue.push({id:crypto.randomUUID(),at:Date.now(),kind,mode,detail});if(this.queue.length>=4||kind==='cleanup'||kind==='lifecycle')void this.flush().catch(this.failed)}
 flush():Promise<void>{if(this.pending)return this.pending;if(!this.requestId||!this.queue.length)return Promise.resolve();
  const requestId=this.requestId;
  this.pending=(async()=>{while(this.queue.length){const batch=this.queue.slice(0,4);while(batch.length>1&&new TextEncoder().encode(JSON.stringify(batch)).length>28000)batch.pop();await playbackApi('/events',{contractVersion:1,requestId,events:batch},true);this.queue.splice(0,batch.length)}})().finally(()=>{this.pending=null});return this.pending;
 }
}

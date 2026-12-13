export type NotificationLevel='success'|'info'|'warning'|'error';
export interface NotificationAction {label:string;run:()=>void|Promise<unknown>;disabled?:boolean}
export interface NotificationInput {
  message:string;level?:NotificationLevel;key?:string;projectId?:string|null;
  anchorId?:string;singleLine?:boolean;
  durationMs?:number;
  persistent?:boolean;actions?:NotificationAction[];
  confirmation?:{id:string;title:string;heading?:string;onCancel:()=>void;busy?:boolean};
}
export interface NotificationItem extends NotificationInput {
  id:number;level:NotificationLevel;persistent:boolean;duration:number;timerVersion:number;
  phase:'queued'|'visible'|'exiting';
}
export const VISIBLE_NOTIFICATIONS=3;
export const notificationDuration=(message:string)=>Math.max(2000,Math.min(4000,Array.from(message).length*80));

/** UI feedback only. Dismissing a message never acknowledges or changes a business operation. */
export class NotificationCenter {
  private items:readonly NotificationItem[]=[];
  private listeners=new Set<()=>void>();
  private sequence=0;
  private projectId:string|null=null;
  getState=()=>this.items;
  subscribe=(listener:()=>void)=>{this.listeners.add(listener);return ()=>{this.listeners.delete(listener)}};
  private publish(items:NotificationItem[]){
    // Keep an explicit confirmation reachable even when recovery notices fill the queue.
    if(items.some(i=>i.confirmation&&i.phase==='queued')&&items.filter(i=>i.phase!=='queued').length>=VISIBLE_NOTIFICATIONS){
      const displaced=items.find(i=>i.phase==='visible'&&!i.confirmation&&!i.persistent)
        ??items.find(i=>i.phase==='visible'&&!i.confirmation);
      if(displaced)items=items.map(i=>i.id===displaced.id?{...i,phase:'queued'}:i);
    }
    const slots=VISIBLE_NOTIFICATIONS-items.filter(i=>i.phase!=='queued').length;
    // Recovery controls get the next slot before ordinary queued feedback.
    const waiting=items.filter(i=>i.phase==='queued').sort((a,b)=>Number(!!b.confirmation)-Number(!!a.confirmation)||Number(b.persistent)-Number(a.persistent)||a.id-b.id);
    const promoted=new Set(waiting.slice(0,Math.max(0,slots)).map(i=>i.id));
    this.items=Object.freeze(items.map(i=>promoted.has(i.id)?{...i,phase:'visible' as const}:i));
    for(const listener of this.listeners)listener();
  }
  setProject(projectId:string|null){
    if(projectId===this.projectId)return;
    this.projectId=projectId;
    this.publish(this.items.filter(i=>!i.projectId||i.projectId===projectId));
  }
  notify=(input:NotificationInput):number|null=>{
    if(!input.message.trim()||input.projectId&&input.projectId!==this.projectId)return null;
    const existing=input.key?this.items.find(i=>i.key===input.key&&(i.projectId??null)===(input.projectId??null)):undefined;
    const level=input.level??'info',persistent=!!input.confirmation||(input.persistent??(level==='error'&&(Array.from(input.message).length>160||input.message.includes('\n'))));
    const requestedDuration=input.durationMs??existing?.durationMs;
    const duration=typeof requestedDuration==='number'&&Number.isFinite(requestedDuration)?Math.max(2000,Math.min(4000,requestedDuration)):notificationDuration(input.message);
    if(existing){
      const changed=existing.message!==input.message||existing.persistent!==persistent||existing.level!==level||existing.duration!==duration||existing.phase==='exiting';
      const next={...existing,...input,level,persistent,actions:input.actions??[],confirmation:input.confirmation,duration,
        timerVersion:existing.timerVersion+Number(changed),phase:existing.phase==='exiting'?'visible' as const:existing.phase};
      this.publish(this.items.map(i=>i.id===existing.id?next:i));return existing.id;
    }
    const item:NotificationItem={...input,id:++this.sequence,level,persistent,duration,timerVersion:0,phase:'queued'};
    let items=[...this.items,item];
    // Make recovery actions available promptly even during a burst of ordinary messages.
    if(persistent&&!input.confirmation&&items.filter(i=>i.phase!=='queued').length>=VISIBLE_NOTIFICATIONS){
      const ordinary=items.find(i=>!i.persistent&&i.phase==='visible');
      if(ordinary)items=items.map(i=>i.id===ordinary.id?{...i,phase:'exiting'}:i);
    }
    this.publish(items);return item.id;
  };
  dismiss=(id:number)=>{
    this.publish(this.items.filter(i=>i.id!==id||i.phase!=='queued').map(i=>i.id===id?{...i,phase:'exiting'}:i));
  };
  dismissKey=(key:string)=>{for(const item of this.items)if(item.key===key&&item.phase!=='exiting')this.dismiss(item.id)};
  remove=(id:number)=>{this.publish(this.items.filter(i=>i.id!==id))};
}

interface CachedImage {image:HTMLImageElement;bytes:number;done:boolean;stop:()=>void}
/** Per-player, reconstructible decode cache. It owns no project assets or object URLs. */
export class TimelineImageCache {
  private entries=new Map<string,CachedImage>();
  private wanted:string[]=[];
  private pinned=new Set<string>();
  private active=0;
  private disposed=false;
  private url:(id:string)=>string;
  private limit:number;
  private capacity:number;
  constructor(url:(id:string)=>string,limit=64*1024*1024,capacity=12){this.url=url;this.limit=limit;this.capacity=capacity}
  stats(){return {entries:this.entries.size,pending:this.active,bytes:[...this.entries.values()].reduce((sum,e)=>sum+e.bytes,0)}}
  setWindow(ids:string[],pinned:string[]){
    if(this.disposed)return;this.wanted=ids.slice(0,this.capacity);this.pinned=new Set(pinned);
    for(const [id,entry] of this.entries)if(!this.wanted.includes(id)&&!this.pinned.has(id)){entry.stop();this.entries.delete(id)}
    this.pump();this.trim();
  }
  private trim(){
    let bytes=[...this.entries.values()].reduce((sum,e)=>sum+e.bytes,0);
    for(const id of [...this.entries.keys()].reverse()){if(bytes<=this.limit)break;const entry=this.entries.get(id)!;if(entry.done&&!this.pinned.has(id)){bytes-=entry.bytes;entry.stop();this.entries.delete(id);this.wanted=this.wanted.filter(v=>v!==id)}}
  }
  private pump(){
    for(const id of this.wanted){
      if(this.active>=2||this.disposed)break;if(this.entries.has(id))continue;
      const image=new Image();let live=true,finished=false;this.active++;
      const finish=()=>{if(finished)return;finished=true;this.active--;const entry=this.entries.get(id);if(entry){entry.done=true;entry.bytes=image.naturalWidth*image.naturalHeight*4}this.trim();this.pump()};
      const entry:CachedImage={image,bytes:0,done:false,stop:()=>{if(!live)return;live=false;image.onload=image.onerror=null;image.removeAttribute('src');if(!finished){finished=true;this.active--}}};
      this.entries.set(id,entry);image.decoding='async';image.onload=()=>{void image.decode().catch(()=>{}).then(()=>{if(live)finish()})};image.onerror=finish;image.src=this.url(id);
    }
  }
  dispose(){this.disposed=true;for(const e of this.entries.values())e.stop();this.entries.clear();this.wanted=[]}
}

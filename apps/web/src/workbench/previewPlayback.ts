import {createContext} from 'react';

interface Player {media:EventTarget&{readonly paused:boolean;readonly currentTime:number;pause:()=>void};root:HTMLElement}
/** One player across all preview entry points. Moving a node never recreates its player. */
export class PreviewCoordinator {
  private players=new Map<string,Player>();
  private active:string|null=null;
  private listeners=new Set<()=>void>();
  private suspended=new Set<HTMLElement>();
  subscribe=(listener:()=>void)=>{this.listeners.add(listener);return ()=>{this.listeners.delete(listener)}};
  getPlaying=()=>[...this.players.values()].some(p=>!p.media.paused);
  // Paused/finished positions also belong to the existing playback session.
  getRetained=()=>[...this.players.values()].some(p=>!p.media.paused||p.media.currentTime>0);
  private playbackChanged=()=>{for(const listener of this.listeners)listener()};
  dragging=false;
  private point:{x:number;y:number}|null=null;
  register(id:string,player:Player){
    this.players.set(id,player);
    for(const event of ['play','pause','ended','seeked'])player.media.addEventListener(event,this.playbackChanged);
    this.playbackChanged();
    return ()=>{
      for(const event of ['play','pause','ended','seeked'])player.media.removeEventListener(event,this.playbackChanged);
      player.media.pause();if(this.players.get(id)===player){this.players.delete(id);if(this.active===id)this.active=null}this.playbackChanged();
    };
  }
  moved(x:number,y:number){this.point={x,y}}
  activate(id:string){
    const player=this.players.get(id);
    if(player&&[...this.suspended].some(root=>root.contains(player.root)))return false;
    if(this.dragging&&this.active!==id)return false;
    for(const [key,p] of this.players)if(key!==id)p.media.pause();
    this.active=id;return true;
  }
  isActive(id:string){return this.active===id}
  pauseAll(){for(const p of this.players.values())p.media.pause();this.active=null}
  suspend(root:HTMLElement){
    this.suspended.add(root);
    for(const [id,player] of this.players)if(root.contains(player.root)){player.media.pause();if(this.active===id)this.active=null}
    return()=>{this.suspended.delete(root)};
  }
  begin(){this.dragging=true}
  end(){
    this.dragging=false;
    const player=this.active?this.players.get(this.active):null;
    if(player&&this.point&&!player.root.contains(document.elementFromPoint(this.point.x,this.point.y)))player.media.pause();
  }
}
export const PlaybackContext=createContext<PreviewCoordinator|null>(null);

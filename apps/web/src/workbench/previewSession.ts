/** Page-session UI preferences only; never saved as project content or browser storage. */
interface PreviewSound {volume:number;muted:boolean}
class PreviewSession {
  private sounds=new Map<string,PreviewSound>();
  private blocked=new Set<string>();
  sound(key:string,initialMuted:boolean):PreviewSound{return this.sounds.get(key)??{volume:1,muted:initialMuted}}
  rememberSound(key:string,sound:PreviewSound){this.sounds.set(key,{...sound})}
  warnBlocked(key:string){if(this.blocked.has(key))return false;this.blocked.add(key);return true}
  playedManually(key:string){this.blocked.delete(key)}
}
export const previewSession=new PreviewSession();

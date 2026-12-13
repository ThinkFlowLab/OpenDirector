/** Media-shaped adapter for the existing shared preview coordinator. */
export class MotionPreviewPlayback extends EventTarget {
  paused=true;
  currentTime=0;
  constructor(private stop:()=>void){super()}
  play(){if(this.paused){this.paused=false;this.dispatchEvent(new Event('play'))}}
  pause(){this.halt();this.stop()}
  halt(){if(!this.paused){this.paused=true;this.dispatchEvent(new Event('pause'))}}
  seek(time:number){this.currentTime=time;this.dispatchEvent(new Event('seeked'))}
  ended(){this.halt();this.currentTime=0;this.dispatchEvent(new Event('ended'))}
}

/** Actual media progress completes startup; play() resolving alone is not a clock origin. */
export function mediaProgress(element:HTMLMediaElement,initial:number){
  let timer:ReturnType<typeof setTimeout>|undefined,frame:number|undefined,done=false,resolve!:(value:boolean)=>void;
  const video=element instanceof HTMLVideoElement?element:null;
  const promise=new Promise<boolean>(r=>{resolve=r});
  const finish=(value:boolean)=>{if(done)return;done=true;if(timer!==undefined)clearTimeout(timer);if(frame!==undefined)video?.cancelVideoFrameCallback(frame);element.removeEventListener('ended',ended);resolve(value)};
  const ended=()=>finish(true);
  const check=()=>{if(done)return;if(element.ended||element.readyState>=2&&!element.seeking&&element.currentTime>initial+.001){finish(true);return}timer=setTimeout(check,24)};
  if(video&&typeof video.requestVideoFrameCallback==='function'){
    const presented=(_now:number,metadata:VideoFrameCallbackMetadata)=>{if(done)return;if(metadata.mediaTime>initial+.001&&element.currentTime>initial+.001){finish(true);return}frame=video.requestVideoFrameCallback(presented)};
    frame=video.requestVideoFrameCallback(presented);
  }
  element.addEventListener('ended',ended);check();
  return {promise,cancel:()=>finish(false)};
}

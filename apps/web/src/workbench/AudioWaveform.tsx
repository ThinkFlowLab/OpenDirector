import {useEffect,useRef,useState,type CSSProperties} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {readAudioWaveform} from '../client/waveform';
import {Icon} from '../ui/Icon';

export function AudioWaveform({asset,progress,range}:{asset:ProjectAsset;progress:number;range?:{start:number;end:number}}){
  const root=useRef<HTMLDivElement>(null),canvas=useRef<HTMLCanvasElement>(null);
  const [peaks,setPeaks]=useState<number[]|null>(null),[failed,setFailed]=useState(false);
  const [size,setSize]=useState({width:0,height:0});
  const played=Math.min(1,Math.max(0,progress));
  useEffect(()=>{
    const abort=new AbortController();let started=false;
    const observer=new IntersectionObserver(entries=>{
      if(started||!entries.some(entry=>entry.isIntersecting))return;
      started=true;observer.disconnect();
      void readAudioWaveform(asset,abort.signal).then(value=>{if(!abort.signal.aborted)setPeaks(value.waveform.peaks)})
        .catch(()=>{if(!abort.signal.aborted)setFailed(true)});
    });
    if(root.current)observer.observe(root.current);
    return ()=>{observer.disconnect();abort.abort()};
  },[asset.id]);
  useEffect(()=>{
    const observer=new ResizeObserver(entries=>{
      const box=entries[0]?.contentRect;if(box)setSize({width:box.width,height:box.height});
    });
    if(root.current)observer.observe(root.current);return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    const element=canvas.current;if(!element||!peaks||!size.width||!size.height)return;
    const ratio=window.devicePixelRatio||1,w=size.width,h=size.height;
    element.width=Math.round(w*ratio);element.height=Math.round(h*ratio);
    const context=element.getContext('2d');if(!context)return;
    context.scale(ratio,ratio);
    const from=Math.floor(Math.max(0,range?.start??0)*peaks.length),to=Math.max(from+1,Math.ceil(Math.min(1,range?.end??1)*peaks.length));
    const bars=Math.min(to-from,Math.max(1,Math.floor(w/4))),step=w/bars;
    const heights=Array.from({length:bars},(_,index)=>{
      const start=from+Math.floor(index*(to-from)/bars),end=Math.max(start+1,from+Math.floor((index+1)*(to-from)/bars));
      let peak=0;for(let i=start;i<end&&i<peaks.length;i++)peak=Math.max(peak,peaks[i]);
      return Math.max(1,peak*h*.75);
    });
    const draw=(color:string)=>{context.fillStyle=color;heights.forEach((height,index)=>context.fillRect(index*step,(h-height)/2,Math.min(2,step),height))};
    draw('#ffffff35');context.save();context.beginPath();context.rect(0,0,w*played,h);context.clip();draw('#fff');context.restore();
  },[peaks,size,played,range?.start,range?.end]);
  return <div ref={root} className="audio-waveform" role="img" aria-label={failed?'波形暂不可用':peaks?'音频波形':'波形加载中'}
    data-waveform-state={failed?'failed':peaks?'ready':'loading'} data-progress={played}
    style={{'--waveform-progress':`${played*100}%`} as CSSProperties}>
    {peaks?<><canvas ref={canvas}/><span className="waveform-cursor" aria-hidden="true"/></>:
      <div className="waveform-placeholder"><Icon name="audio"/><small>{failed?'波形暂不可用':'波形加载中'}</small></div>}
  </div>;
}

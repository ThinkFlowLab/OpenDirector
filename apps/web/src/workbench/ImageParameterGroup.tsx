import {Icon} from '../ui/Icon';
import {imageRatioLabel} from './imageParameters';

export function ImageParameterGroup({label,options,value,disabled,ratios,onChange}:{label:string;options:string[];value:unknown;
  disabled:boolean;ratios?:boolean;onChange:(value:string)=>void}){
  return <div className="image-parameter-group"><span>{label}</span><div role="group" aria-label={label} onKeyDown={event=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    const buttons=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')];if(!buttons.length)return;
    event.preventDefault();const at=buttons.indexOf(document.activeElement as HTMLButtonElement);
    const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(at+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;
    buttons[next].focus();buttons[next].click();
  }}>{options.map(option=>{
    const [w,h]=option.split(':').map(Number),width=w&&h?16*Math.min(1,w/h):16,height=w&&h?16*Math.min(1,h/w):16;
    return <button key={option} type="button" aria-pressed={value===option} disabled={disabled} onClick={()=>onChange(option)}>
      {ratios&&(['auto','adaptive'].includes(option)?<Icon name="fit"/>:<svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><rect x={(20-width)/2} y={(20-height)/2} width={width} height={height} rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.4"/></svg>)}
      <span>{ratios?option==='auto'?'智能':option==='adaptive'?'自适应':imageRatioLabel(option):option}</span>
    </button>;
  })}</div></div>;
}

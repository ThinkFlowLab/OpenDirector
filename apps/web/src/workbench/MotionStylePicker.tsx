import {useEffect,useRef} from 'react';
import {Icon} from '../ui/Icon';
import {motionStyleLabel,type MotionStyleChoice} from './motionParameters';

interface Props {choices:MotionStyleChoice[];value:unknown;disabled:boolean}
export function MotionStyleTrigger({choices,value,disabled,open,onToggle}:Props&{open:boolean;onToggle:()=>void}){
  const label=motionStyleLabel(choices,value);
  return <button type="button" className="generation-visual-style" aria-label="动效视觉风格" aria-haspopup="menu" aria-expanded={open}
    disabled={disabled||!choices.length} title={label} onClick={onToggle}><span>{label}</span><Icon name="chevron"/></button>;
}
export function MotionStyleMenu({choices,value,disabled,onSelect,onClose}:Props&{onSelect:(id:string)=>void;onClose:()=>void}){
  const root=useRef<HTMLElement>(null);
  useEffect(()=>{(root.current?.querySelector<HTMLButtonElement>('[aria-checked=true]:not(:disabled)')??root.current?.querySelector<HTMLButtonElement>('[role=menuitemradio]:not(:disabled)'))?.focus({preventScroll:true})},[]);
  return <section ref={root} className="generation-model-popover motion-style-menu" role="dialog" aria-label="动效风格选择">
    <header><strong>AI 视觉风格</strong><button type="button" aria-label="关闭风格选择" onClick={onClose}><Icon name="close"/></button></header>
    <div className="generation-model-list" role="menu" aria-label="预设风格" onKeyDown={event=>{
      if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;
      event.preventDefault();event.stopPropagation();
      const items=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role=menuitemradio]:not(:disabled)')];if(!items.length)return;
      const at=items.indexOf(document.activeElement as HTMLButtonElement),index=event.key==='Home'?0:event.key==='End'?items.length-1:(at+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;
      items[index].focus({preventScroll:true});items[index].scrollIntoView({block:'nearest'});
    }}>{choices.map(row=><button type="button" role="menuitemradio" key={row.id} aria-checked={row.id===(value??'none')} disabled={disabled}
      onClick={()=>onSelect(row.id)}><span><strong>{row.label}</strong><small>{row.description}</small></span>{row.id===(value??'none')&&<Icon name="check"/>}</button>)}</div>
  </section>;
}

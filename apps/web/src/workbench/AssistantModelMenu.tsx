import {useEffect,useId,useLayoutEffect,useRef,useState,type KeyboardEvent} from 'react';
import {createPortal} from 'react-dom';
import type {ModelsCatalog} from '@opendirector/contracts';
import {Icon} from '../ui/Icon';
import {ProviderIcon} from './ProviderIcon';

interface Props {catalog:ModelsCatalog|null;selected:string|null;loading:boolean;disabled:boolean;visible:boolean;onChange:(id:string)=>void;onSettings:()=>void}

export function AssistantModelMenu({catalog,selected,loading,disabled,visible,onChange,onSettings}:Props){
  const menuId=useId(),trigger=useRef<HTMLButtonElement>(null),menu=useRef<HTMLDivElement>(null),options=useRef<HTMLDivElement>(null);
  const buttons=useRef<(HTMLButtonElement|null)[]>([]),[open,setOpen]=useState(false),[active,setActive]=useState(0);
  const [placement,setPlacement]=useState({left:12,bottom:80,width:320,maxHeight:380});
  const models=catalog?.models.filter(item=>item.kind==='text')??[],model=models.find(item=>item.id===selected),selectedIndex=models.findIndex(item=>item.id===selected);
  const itemsKey=models.map(item=>item.id).join(':'),activeIndex=Math.min(active,models.length);
  const shown=open&&visible&&!disabled&&!loading&&models.length>0;
  const label=loading?'读取模型…':!models.length?'模型设置':model?.modelName??(selected?'重新选择模型':'选择模型');
  function close(focus=false){setOpen(false);if(focus)trigger.current?.focus({preventScroll:true})}
  function show(index=selectedIndex>=0?selectedIndex:0){
    if(disabled||loading)return;
    if(!models.length){onSettings();return}
    setActive(index);setOpen(true);
  }
  useEffect(()=>{if(disabled||loading||!visible||!models.length)setOpen(false)},[disabled,loading,visible,models.length]);
  useEffect(()=>{
    if(!shown)return;
    const outside=(event:PointerEvent)=>{
      if(event.target instanceof Node&&!trigger.current?.contains(event.target)&&!menu.current?.contains(event.target))close();
    };
    const escape=(event:globalThis.KeyboardEvent)=>{
      if(event.key!=='Escape')return;
      event.preventDefault();event.stopPropagation();close(true);
    };
    document.addEventListener('pointerdown',outside,true);window.addEventListener('keydown',escape,true);
    return()=>{document.removeEventListener('pointerdown',outside,true);window.removeEventListener('keydown',escape,true)};
  },[shown]);
  useLayoutEffect(()=>{
    if(!shown||!trigger.current)return;
    const button=trigger.current,area=button.closest('.assistant-composer-area');let frame=0;
    const until=performance.now()+300;
    const measure=()=>{
      cancelAnimationFrame(frame);
      const box=button.getBoundingClientRect(),width=Math.min(360,innerWidth-24);
      const next={width,left:Math.max(12,Math.min(box.left,innerWidth-width-12)),bottom:innerHeight-box.top+8,maxHeight:Math.max(0,Math.min(380,box.top-20))};
      setPlacement(old=>Object.keys(next).every(key=>old[key as keyof typeof next]===next[key as keyof typeof next])?old:next);
      if(performance.now()<until)frame=requestAnimationFrame(measure);
    };
    const observer=new ResizeObserver(measure);observer.observe(button);if(area)observer.observe(area);
    window.addEventListener('resize',measure);measure();
    return()=>{cancelAnimationFrame(frame);observer.disconnect();window.removeEventListener('resize',measure)};
  },[shown]);
  useLayoutEffect(()=>{
    if(!shown)return;const button=buttons.current[activeIndex];button?.focus({preventScroll:true});
    const container=options.current;
    if(!button||!container||activeIndex>=models.length)return;
    const top=button.offsetTop,bottom=top+button.offsetHeight;
    if(top<container.scrollTop)container.scrollTop=top;
    else if(bottom>container.scrollTop+container.clientHeight)container.scrollTop=bottom-container.clientHeight;
  },[shown,activeIndex,itemsKey,placement.maxHeight]);
  function keys(event:KeyboardEvent){
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      event.preventDefault();setActive((activeIndex+(event.key==='ArrowDown'?1:-1)+models.length+1)%(models.length+1));
    }else if(event.key==='Home'||event.key==='End'){
      event.preventDefault();setActive(event.key==='Home'?0:models.length);
    }else if(event.key==='Tab'){
      event.preventDefault();close();
      const owner=trigger.current?.closest('.assistant-composer');
      const controls=[...(owner?.querySelectorAll<HTMLElement>('textarea:not(:disabled),button:not(:disabled):not([tabindex="-1"])')??[])];
      const index=controls.indexOf(trigger.current!);(controls[index+(event.shiftKey?-1:1)]??trigger.current)?.focus({preventScroll:true});
    }
  }
  return <div className="assistant-model-picker">
    <button ref={trigger} type="button" className="assistant-model-trigger" data-testid="assistant-model-trigger" data-model-id={selected??undefined}
      aria-label={models.length||loading?'对话模型':'模型设置'} aria-haspopup={models.length?'menu':'dialog'} aria-expanded={models.length?shown:undefined}
      aria-controls={models.length?menuId:undefined} disabled={disabled||loading} title={model?`${model.modelName}\n${model.url}`:label}
      onClick={()=>shown?close():show()} onKeyDown={event=>{
        if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();show(selectedIndex>=0?selectedIndex:event.key==='ArrowUp'?models.length:0)}
      }}><span>{label}</span>{models.length>0&&<Icon name="chevron"/>}</button>
    {shown&&createPortal(<div ref={menu} id={menuId} className="assistant-model-menu" role="menu" aria-label="对话模型选择" style={placement} onKeyDown={keys}>
      <div ref={options} className="assistant-model-options">{models.map((item,index)=>{
        const provider=catalog?.providers.find(candidate=>candidate.id===item.providerId)?.name??item.providerId;
        return <button key={item.id} ref={element=>{buttons.current[index]=element}} type="button" role="menuitemradio" data-model-id={item.id}
          aria-checked={item.id===selected} aria-label={`${provider} · ${item.modelName}`} tabIndex={index===activeIndex?0:-1}
          className={`assistant-model-option${index===activeIndex?' is-active':''}`} title={`${provider} · ${item.modelName}\n${item.url}`}
          onFocus={()=>setActive(index)} onPointerMove={()=>setActive(index)} onClick={()=>{onChange(item.id);close(true)}}>
          <ProviderIcon id={item.providerId}/><span className="assistant-model-details"><span>{item.modelName}</span><small>{provider} · {item.url}</small></span>
          {item.id===catalog?.defaultModelIds.text&&<span className="assistant-model-default">默认</span>}{item.id===selected&&<Icon name="check"/>}
        </button>;
      })}</div>
      <div className="assistant-model-separator" role="separator"/>
      <button ref={element=>{buttons.current[models.length]=element}} type="button" role="menuitem" tabIndex={activeIndex===models.length?0:-1}
        className={`assistant-model-settings${activeIndex===models.length?' is-active':''}`} onFocus={()=>setActive(models.length)}
        onPointerMove={()=>setActive(models.length)} onClick={()=>{close();onSettings()}}><Icon name="settings"/>模型设置</button>
    </div>,document.body)}
  </div>;
}

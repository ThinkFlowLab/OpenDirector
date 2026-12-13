import {useEffect,useId,useRef,useState,type KeyboardEvent} from 'react';
import type {ModelsCatalog} from '@opendirector/contracts';
import {Icon} from '../ui/Icon';
import {ProviderIcon} from './ProviderIcon';

type Provider=ModelsCatalog['providers'][number];

export function ProviderSelect({providers,value,disabled,onChange}:{providers:Provider[];value:string;disabled:boolean;onChange:(provider:Provider)=>void}){
  const listId=useId(),root=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null);
  const [open,setOpen]=useState(false),[active,setActive]=useState(0);
  const selected=providers.findIndex(provider=>provider.id===value),provider=providers[selected];
  useEffect(()=>{if(disabled)setOpen(false)},[disabled]);
  useEffect(()=>{
    if(!open)return;
    const outside=(event:PointerEvent)=>{if(event.target instanceof Node&&!root.current?.contains(event.target))setOpen(false)};
    const escape=(event:globalThis.KeyboardEvent)=>{
      if(event.key!=='Escape')return;
      event.preventDefault();event.stopPropagation();setOpen(false);trigger.current?.focus({preventScroll:true});
    };
    document.addEventListener('pointerdown',outside,true);window.addEventListener('keydown',escape,true);
    return()=>{document.removeEventListener('pointerdown',outside,true);window.removeEventListener('keydown',escape,true)};
  },[open]);
  function choose(index:number){
    const next=providers[index];if(!next||disabled)return;
    setOpen(false);trigger.current?.focus({preventScroll:true});if(next.id!==value)onChange(next);
  }
  function keys(event:KeyboardEvent){
    if(disabled||!providers.length)return;
    if(event.key==='Tab'){setOpen(false);return}
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      event.preventDefault();const step=event.key==='ArrowDown'?1:-1;
      setActive(open?(active+step+providers.length)%providers.length:Math.max(0,selected));setOpen(true);
    }else if(event.key==='Home'||event.key==='End'){
      event.preventDefault();setActive(event.key==='Home'?0:providers.length-1);setOpen(true);
    }else if(event.key==='Enter'||event.key===' '){
      event.preventDefault();if(open)choose(active);else{setActive(Math.max(0,selected));setOpen(true)}
    }else if(event.key.length===1&&!event.ctrlKey&&!event.metaKey&&!event.altKey){
      const found=providers.findIndex(candidate=>candidate.name.toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()));
      if(found>=0){event.preventDefault();setActive(found);setOpen(true)}
    }
  }
  return <div ref={root} className="provider-select" onKeyDown={keys}>
    <button ref={trigger} type="button" className="provider-select-trigger" role="combobox" aria-label="服务商" disabled={disabled}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={listId} aria-activedescendant={open?`${listId}-${active}`:undefined}
      onClick={()=>{setActive(Math.max(0,selected));setOpen(current=>!current)}}>
      {provider&&<><ProviderIcon id={provider.id}/><span>{provider.name}</span></>}<Icon name="chevron"/>
    </button>
    {open&&<div id={listId} role="listbox" aria-label="服务商列表" className="provider-select-options">
      {providers.map((option,index)=><button key={option.id} id={`${listId}-${index}`} type="button" role="option" tabIndex={-1}
        aria-selected={option.id===value} className={`provider-select-option${active===index?' is-active':''}`}
        onPointerMove={()=>setActive(index)} onMouseDown={event=>event.preventDefault()} onClick={()=>choose(index)}>
        <ProviderIcon id={option.id}/><span>{option.name}</span>{option.id===value&&<Icon name="check"/>}
      </button>)}
    </div>}
  </div>;
}

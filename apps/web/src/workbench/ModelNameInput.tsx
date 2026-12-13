import {useEffect,useId,useLayoutEffect,useMemo,useRef,useState,type KeyboardEvent} from 'react';
import {Icon} from '../ui/Icon';

interface ModelOption {id:string;name:string}
interface Props {value:string;options:ModelOption[];disabled:boolean;onChange:(value:string)=>void;onInvalid:()=>void}

export function ModelNameInput({value,options,disabled,onChange,onInvalid}:Props){
  const listId=useId(),root=useRef<HTMLDivElement>(null),input=useRef<HTMLInputElement>(null),list=useRef<HTMLDivElement>(null);
  const ignoreFocus=useRef(false),[open,setOpen]=useState(false),[query,setQuery]=useState(''),[active,setActive]=useState(-1);
  const [placement,setPlacement]=useState({up:false,height:220});
  const candidates=useMemo(()=>{
    const search=query.trim().toLocaleLowerCase();
    return options.filter(option=>!search||option.id.toLocaleLowerCase().includes(search)||option.name.toLocaleLowerCase().includes(search));
  },[options,query]);
  function focusInput(){ignoreFocus.current=true;input.current?.focus({preventScroll:true});ignoreFocus.current=false}
  function show(all=false){
    if(disabled||!options.length)return;
    setQuery(all||options.some(option=>option.id===value)?'':value);setActive(-1);setOpen(true);
  }
  function choose(index:number){
    const option=candidates[index];if(!option||disabled)return;
    setOpen(false);onChange(option.id);focusInput();
  }
  useEffect(()=>{if(disabled||!options.length)setOpen(false)},[disabled,options]);
  useEffect(()=>{
    if(!open)return;
    const outside=(event:PointerEvent)=>{if(event.target instanceof Node&&!root.current?.contains(event.target))setOpen(false)};
    const escape=(event:globalThis.KeyboardEvent)=>{
      if(event.key!=='Escape')return;
      event.stopPropagation();if(event.isComposing||event.keyCode===229)return;
      event.preventDefault();setOpen(false);focusInput();
    };
    document.addEventListener('pointerdown',outside,true);window.addEventListener('keydown',escape,true);
    return()=>{document.removeEventListener('pointerdown',outside,true);window.removeEventListener('keydown',escape,true)};
  },[open]);
  useLayoutEffect(()=>{
    if(!open||!root.current)return;
    const control=root.current,body=control.closest<HTMLElement>('.model-settings-content');
    const measure=()=>{
      const box=control.getBoundingClientRect(),bounds=body?.getBoundingClientRect();
      const below=Math.max(0,(bounds?.bottom??innerHeight)-box.bottom-6),above=Math.max(0,box.top-(bounds?.top??0)-6);
      const desired=Math.min(220,Math.max(48,candidates.length*58+10)),up=below<desired&&above>below;
      const height=Math.min(220,up?above:below);
      setPlacement(old=>old.up===up&&old.height===height?old:{up,height});
    };
    const observer=new ResizeObserver(measure);observer.observe(control);if(body)observer.observe(body);
    body?.addEventListener('scroll',measure);window.addEventListener('resize',measure);measure();
    return()=>{observer.disconnect();body?.removeEventListener('scroll',measure);window.removeEventListener('resize',measure)};
  },[open,candidates.length]);
  useLayoutEffect(()=>{
    if(!open||active<0)return;
    const container=list.current,option=container?.children[active] as HTMLElement|undefined;
    if(!container||!option)return;
    const top=option.offsetTop,bottom=top+option.offsetHeight;
    if(top<container.scrollTop)container.scrollTop=top;
    else if(bottom>container.scrollTop+container.clientHeight)container.scrollTop=bottom-container.clientHeight;
  },[open,active,candidates,placement.height]);
  function keys(event:KeyboardEvent<HTMLInputElement>){
    if(event.nativeEvent.isComposing||event.nativeEvent.keyCode===229)return;
    if(event.key==='Tab'){setOpen(false);return}
    if((event.key==='ArrowDown'||event.key==='ArrowUp')&&options.length){
      event.preventDefault();const down=event.key==='ArrowDown';
      if(!open){setQuery('');setOpen(true);setActive(down?0:options.length-1)}
      else if(candidates.length)setActive(active<0?(down?0:candidates.length-1):(active+(down?1:-1)+candidates.length)%candidates.length);
    }else if(open&&active>=0&&(event.key==='Home'||event.key==='End')){
      event.preventDefault();setActive(event.key==='Home'?0:candidates.length-1);
    }else if(event.key==='Enter'&&open){
      if(active>=0&&candidates[active]){event.preventDefault();choose(active)}else setOpen(false);
    }
  }
  return <div ref={root} className="model-name-control">
    <input ref={input} role="combobox" aria-label="模型名称" aria-autocomplete="list" aria-haspopup="listbox" aria-expanded={open}
      aria-controls={listId} aria-activedescendant={open&&active>=0&&candidates[active]?`${listId}-${active}`:undefined}
      required disabled={disabled} value={value} maxLength={200} autoComplete="off" spellCheck={false}
      placeholder="选择或输入实际 API 模型 ID" onFocus={()=>{if(!ignoreFocus.current)show()}} onClick={()=>{if(!open)show()}} onKeyDown={keys}
      onInvalid={event=>{event.preventDefault();onInvalid();event.currentTarget.focus()}}
      onChange={event=>{const next=event.target.value;onChange(next);setQuery(next);setActive(-1);setOpen(!!options.length)}}/>
    <button type="button" className="model-name-toggle" aria-label="选择模型" tabIndex={-1} disabled={disabled||!options.length}
      aria-expanded={open} aria-controls={listId} title={options.length?'选择已发现的模型':'发现模型后可选择，也可直接输入'}
      onMouseDown={event=>event.preventDefault()} onClick={()=>{if(open)setOpen(false);else show(true);focusInput()}}><Icon name="chevron"/></button>
    {open&&<div ref={list} id={listId} role="listbox" aria-label="模型候选列表" className={`model-name-options${placement.up?' opens-up':''}`} style={{maxHeight:placement.height}}>
      {candidates.length?candidates.map((option,index)=><button key={option.id} id={`${listId}-${index}`} type="button" role="option" aria-label={option.id}
        aria-selected={option.id===value} tabIndex={-1} title={option.name===option.id?option.id:`${option.id} · ${option.name}`}
        className={`model-name-option${active===index?' is-active':''}`} onPointerMove={()=>setActive(index)} onMouseDown={event=>event.preventDefault()} onClick={()=>choose(index)}>
        <span className="model-name-option-text"><span>{option.id}</span>{option.name!==option.id&&<small>{option.name}</small>}</span>
        {option.id===value&&<Icon name="check"/>}
      </button>):<p className="model-name-no-match" role="status">未找到匹配模型，可继续手动输入。</p>}
    </div>}
  </div>;
}

import {useEffect,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {Icon} from './Icon';

export function Dialog({title,onClose,onEscape=onClose,busy=false,children,className='',id,headingExtra,ownedRegionId}:{title:string;onClose:()=>void;onEscape?:()=>void;busy?:boolean;children:ReactNode;className?:string;id?:string;headingExtra?:ReactNode;ownedRegionId?:string}) {
  const root=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const escape=(event:globalThis.KeyboardEvent)=>{
      if([...document.querySelectorAll('[aria-modal="true"]')].at(-1)!==root.current)return;
      const owned=ownedRegionId?document.getElementById(ownedRegionId):null;
      if(event.key==='Tab'&&owned){
        const selector='button:not(:disabled),input:not(:disabled),[tabindex="0"]';
        const items=[...root.current!.querySelectorAll<HTMLElement>(selector),...owned.querySelectorAll<HTMLElement>(selector)];
        const index=items.indexOf(document.activeElement as HTMLElement);
        event.stopPropagation();event.preventDefault();
        const next=index<0?(event.shiftKey?items.length-1:0):(index+(event.shiftKey?-1:1)+items.length)%items.length;
        const target=items[next]??root.current;target?.focus({preventScroll:!!target&&owned.contains(target)});return;
      }
      if(event.key==='Tab'&&!root.current?.contains(document.activeElement)){
        event.stopPropagation();event.preventDefault();root.current?.querySelector<HTMLElement>('button:not(:disabled),input:not(:disabled),[tabindex="0"]')?.focus();return;
      }
      if(event.key!=='Escape')return;
      event.stopPropagation();event.preventDefault();if(!busy)onEscape();
    };
    document.addEventListener('keydown',escape,true);return ()=>document.removeEventListener('keydown',escape,true);
  },[busy,onEscape,ownedRegionId]);
  useEffect(()=>{root.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({preventScroll:true})},[]);
  useEffect(()=>{if(busy)root.current?.focus({preventScroll:true})},[busy]);
  return createPortal(<div className="dialog-backdrop"><div ref={root} id={id} role="dialog" aria-modal="true" aria-label={title}
    className={`workspace-dialog ${className}`} aria-owns={ownedRegionId} tabIndex={-1} onKeyDown={event=>{
      if(event.key==='Escape'){event.stopPropagation();event.preventDefault();if(!busy)onEscape()}
      if(event.key==='Tab'){
        const items=[...root.current!.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),[tabindex="0"]')];
        const first=items[0],last=items.at(-1);
        if(!first){event.preventDefault();root.current?.focus()}
        else if(document.activeElement===root.current){event.preventDefault();(event.shiftKey?last:first)?.focus()}
        else if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
      }
    }}>
    <div className="dialog-heading"><h2>{title}</h2>{headingExtra}<button type="button" className="tool-button" disabled={busy}
      aria-label={`关闭${title}`} onClick={onClose}><Icon name="close"/></button></div>{children}
  </div></div>,document.body);
}

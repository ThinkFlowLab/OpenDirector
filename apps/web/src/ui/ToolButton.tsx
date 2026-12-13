import {useId, useLayoutEffect, useRef, useState, type Ref,type MouseEventHandler} from 'react';
import {createPortal} from 'react-dom';
import {Icon, type IconName} from './Icon';

interface Props {
  icon: IconName;
  label: string;
  disabled?: boolean;
  reason?: string;
  active?: boolean;
  pressed?: boolean;
  onClick?: MouseEventHandler<HTMLButtonElement>;
  expanded?: boolean;
  controls?: string;
  side?: 'top' | 'bottom' | 'right';
  kind?: string;
  buttonRef?: Ref<HTMLButtonElement>;
}

export function ToolButton({icon, label, disabled, reason, active, pressed, onClick, expanded, controls, side = 'bottom', kind, buttonRef}: Props) {
  const tooltip = useId();
  const tooltipElement=useRef<HTMLSpanElement>(null);
  const [position, setPosition] = useState<{left: number; top: number} | null>(null);
  useLayoutEffect(()=>{
    if(!position||side==='right'||!tooltipElement.current)return;
    const half=tooltipElement.current.getBoundingClientRect().width/2;
    const left=Math.max(half+8,Math.min(window.innerWidth-half-8,position.left));
    if(left!==position.left)setPosition({...position,left});
  },[position,side,label,reason]);
  function show(element: HTMLElement) {
    const rect = element.getBoundingClientRect();
    setPosition(side === 'right' ? {left: rect.right + 12, top: rect.top + rect.height / 2} :
      {left: rect.left + rect.width / 2, top: side === 'top' ? rect.top - 10 : rect.bottom + 10});
  }
  return <span className="tool-anchor" data-kind={kind} data-testid={kind ? 'node-type' : undefined}
    onPointerEnter={event => show(event.currentTarget)} onPointerLeave={() => setPosition(null)}
    onFocus={event => show(event.currentTarget)} onBlur={() => setPosition(null)}>
    <button ref={buttonRef} type="button" className={`tool-button${active ? ' is-active' : ''}`} aria-label={label} aria-pressed={pressed}
      disabled={disabled} aria-describedby={tooltip} aria-expanded={expanded} aria-controls={controls} onClick={onClick}>
      <Icon name={icon}/>
    </button>
    {createPortal(<span ref={tooltipElement} className={`tool-tooltip tool-tooltip--${side}`} role="tooltip" id={tooltip}
      hidden={!position} style={position ?? undefined}>{label}{reason && <small>{reason}</small>}</span>, document.body)}
  </span>;
}

import {useEffect,useRef,type RefObject} from 'react';
import {Icon} from '../ui/Icon';
import './project-start.css';

export function ProjectStart({disabled,onChoose,onSettings,settingsButton}:{disabled:boolean;onChoose:(mode:'canvas'|'chat')=>void;onSettings:()=>void;settingsButton:RefObject<HTMLButtonElement|null>}){
  const first=useRef<HTMLButtonElement>(null);
  useEffect(()=>{if(!disabled)first.current?.focus({preventScroll:true})},[disabled]);
  return <section className="project-start" aria-label="选择创作起点">
    <div className="project-start-options">
      <button ref={first} type="button" className="project-start-mode" disabled={disabled} onClick={()=>onChoose('canvas')}>
        <Icon name="canvas"/><span><strong>从画布开始</strong><small>通过节点编排内容</small></span>
      </button>
      <button type="button" className="project-start-mode" disabled={disabled} onClick={()=>onChoose('chat')}>
        <Icon name="lightbulb"/><span><strong>从对话开始</strong><small>通过对话完成创作</small></span>
      </button>
      <button ref={settingsButton} type="button" className="project-start-settings" disabled={disabled} onClick={onSettings}><Icon name="settings"/><span>模型设置</span></button>
    </div>
  </section>;
}

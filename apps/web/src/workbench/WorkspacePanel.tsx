import {useEffect, useRef, type ReactNode} from 'react';
import {Icon, type IconName} from '../ui/Icon';

interface Props {
  id: string;
  title: string;
  side: 'left' | 'right';
  onClose: () => void;
  children: ReactNode;
}

/** A shared host; domain-specific panels can supply their own content later. */
export function WorkspacePanel({id, title, side, onClose, children}: Props) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {close.current?.focus()}, [id]);
  return <aside id={id} className={`workspace-panel workspace-panel--${side}`} aria-labelledby={`${id}-title`}>
    <div className="panel-heading">
      <h2 id={`${id}-title`}>{title}</h2>
      <button ref={close} type="button" className="tool-button" aria-label={`关闭${title}`} onClick={onClose}><Icon name="close"/></button>
    </div>
    <div className="panel-content">{children}</div>
  </aside>;
}

export function PanelNotice({icon, title, children}: {icon: IconName; title: string; children: ReactNode}) {
  return <div className="panel-notice"><span className="panel-notice-icon"><Icon name={icon}/></span>
    <h3>{title}</h3><p>{children}</p></div>;
}

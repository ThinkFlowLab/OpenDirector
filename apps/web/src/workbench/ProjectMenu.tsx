import {useEffect, useRef, useState, type KeyboardEvent} from 'react';
import type {CoreProject} from '@opendirector/contracts';
import type {WorkspaceController, WorkspaceView} from '../client/workspace';
import {Icon} from '../ui/Icon';

function navigate(event: KeyboardEvent<HTMLDivElement>) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)')];
  if (!items.length) return;
  const current = items.indexOf(document.activeElement as HTMLButtonElement);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 :
    (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
  items[next].focus();
}

export function ProjectMenu({view, controller, disabled,onDelete,onArchive}: {view: WorkspaceView; controller: WorkspaceController; disabled: boolean;onDelete:(project:CoreProject)=>void;onArchive?:(mode:'export'|'import')=>void}) {
  const project = view.snapshot?.project ?? null;
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [baseline, setBaseline] = useState<CoreProject | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const arrow = useRef<HTMLButtonElement>(null);
  const nameButton = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const committing = useRef<Promise<boolean> | null>(null);
  const hadPending = useRef(false);
  const busy = disabled || view.switching || view.saving || !!view.pending;

  useEffect(() => {
    if (editing) {input.current?.focus(); input.current?.select()}
  }, [editing]);
  useEffect(() => {
    if (!open) return;
    (menu.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]:not(:disabled)') ??
      menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)'))?.focus();
    const outside = (event: PointerEvent) => {if (!root.current?.contains(event.target as Node)) setOpen(false)};
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);
  useEffect(() => {if (disabled) setOpen(false)}, [disabled]);
  useEffect(() => {
    const pending = view.pending;
    if (pending?.command === 'project.rename' && project && pending.projectId === project.id) {
      hadPending.current = true;
      setDraft(pending.payload.name);
      setBaseline({...project, revision: pending.expectedVersions.find(v => v.objectType === 'project')!.revision});
      setEditing(true);
    }
  }, [view.pending?.operationId, project?.id]);
  useEffect(() => {
    if (hadPending.current && !view.pending && !view.saving && draft === project?.name) {
      hadPending.current = false; setEditing(false);
    }
  }, [view.pending, view.saving, project?.name, draft]);

  function editName() {
    if (!project || busy) return;
    setOpen(false); controller.clearError();
    setBaseline(project); setDraft(project.name); setEditing(true);
  }
  function commit(): Promise<boolean> {
    if (!editing) return Promise.resolve(true);
    if (committing.current) return committing.current;
    if (!baseline || busy) return Promise.resolve(false);
    committing.current = Promise.resolve().then(() => controller.rename(draft, baseline)).then(ok => {
      if (ok) setEditing(false);
      else requestAnimationFrame(() => input.current?.focus({preventScroll: true}));
      return ok;
    }).finally(() => {committing.current = null});
    return committing.current;
  }
  async function toggleMenu() {
    if (busy || editing && !await commit()) return;
    setOpen(current => !current);
    if (!open) void controller.refreshList();
  }
  async function select(identity: string) {
    if (editing && !await commit()) return;
    if (await controller.select(identity)) {setOpen(false); arrow.current?.focus()}
  }
  async function create() {
    if (editing && !await commit()) return;
    if (await controller.create()) setOpen(false);
  }

  return <div ref={root} className="project-control project-identity">
    {editing ? <div className="project-name-edit">
      <input ref={input} className="project-name-input" aria-label="画布名称" value={draft} disabled={view.saving || !!view.pending}
        aria-invalid={!!view.error && !view.pending} onChange={event => setDraft(event.target.value)} onBlur={() => {void commit()}}
        onKeyDown={event => {
          if(event.key==='Escape')event.stopPropagation();
          if(event.nativeEvent.isComposing||event.keyCode===229)return;
          if (event.key === 'Enter') {event.preventDefault(); void commit()}
          if (event.key === 'Escape') {
            event.preventDefault(); event.stopPropagation();void commit().then(ok=>{
              if(ok)requestAnimationFrame(()=>nameButton.current?.focus({preventScroll:true}));
            });
          }
        }}/>
      {view.errorCode === 'VERSION_CONFLICT' && <button type="button" className="rebase-name"
        disabled={view.saving || !project || !baseline || project.revision <= baseline.revision} onMouseDown={event => event.preventDefault()}
        onClick={() => {setBaseline(project); controller.clearError(); input.current?.focus()}}>更新编辑基线</button>}
    </div> : <button ref={nameButton} type="button" className="project-name-button" aria-label="重命名画布" title={project ? '单击重命名画布' : ''}
      disabled={!project || busy} onClick={editName}>{project?.name ?? (view.switching ? '正在加载画布…' : '暂无可用画布')}</button>}
    <button ref={arrow} type="button" className="project-arrow" aria-label="画布菜单" aria-haspopup="menu" aria-controls="project-menu" aria-expanded={open}
      disabled={busy || !view.workspace} onMouseDown={event => {if (editing) event.preventDefault()}} onClick={() => {void toggleMenu()}}
      onKeyDown={event => {if (event.key === 'ArrowDown') {event.preventDefault(); void toggleMenu()}}}><Icon name="chevron"/></button>
    {open && <div ref={menu} id="project-menu" className="menu-popover canvas-menu" role="menu" aria-label="画布操作"
      onKeyDown={event => {
        if (event.key === 'Escape') {event.preventDefault(); event.stopPropagation(); setOpen(false); arrow.current?.focus()}
        else navigate(event);
      }}>
      <div className="menu-caption">本地画布<span>{view.workspace?.projects.length ?? 0}</span></div>
      <div className="canvas-project-list">{view.workspace?.projects.map(item => {
        const shown = item.id === project?.id ? project : item;
        return <div className="canvas-project-line" key={item.id}><button type="button" role="menuitemradio" className="canvas-project-row"
          aria-label={shown.name} aria-checked={item.id === project?.id} disabled={busy} title={`${shown.name}\n${item.id}`}
          onClick={() => {void select(item.id)}}>
          <span className="canvas-project-info"><strong>{shown.name}</strong><small>{new Date(shown.updatedAt).toLocaleString('zh-CN', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'})}</small></span>
        </button><button type="button" role="menuitem" className="canvas-delete-button" disabled={busy}
          aria-label={`删除画布“${shown.name}”`} title="删除画布" onClick={event=>{event.stopPropagation();setOpen(false);onDelete(shown)}}><Icon name="trash"/></button></div>;
      })}
      {!view.workspace?.projects.length && <p className="canvas-list-notice">暂无可用画布</p>}
      {view.workspace?.issues.map(issue => <p className="canvas-list-notice canvas-list-notice--error" key={issue.directory} title={issue.message}>{issue.directory}：无法读取</p>)}
      </div>
      <div className="canvas-menu-footer"><div className="menu-divider"/>
        <button type="button" role="menuitem" className="menu-item" disabled={busy} data-testid="create-project" onClick={() => {void create()}}><Icon name="plus"/><span>新建项目</span></button>
        <button type="button" role="menuitem" className="menu-item" disabled={busy||!onArchive} onClick={()=>{setOpen(false);onArchive?.('import')}}><Icon name="upload"/><span>导入项目</span></button>
        <button type="button" role="menuitem" className="menu-item" disabled={busy||!onArchive||!project} onClick={()=>{setOpen(false);onArchive?.('export')}}><Icon name="download"/><span>导出项目</span></button>
      </div>
    </div>}
  </div>;
}

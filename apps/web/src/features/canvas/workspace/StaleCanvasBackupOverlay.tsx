import { useEffect, useRef } from "react";
import { useT } from "../../../i18n/I18nProvider.tsx";
import "./node-conflicts.css";

export function StaleCanvasBackupOverlay({ onRestore, onDiscard }: {
  onRestore: () => void;
  onDiscard: () => void;
}) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  const restore = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    restore.current?.focus();
    return () => element.close();
  }, []);
  return (
    <dialog className="cw-conflicts cw-stale-backup" ref={dialog} aria-labelledby="cw-stale-backup-title"
      onCancel={(event) => event.preventDefault()} onKeyDown={(event) => event.stopPropagation()}>
      <h2 id="cw-stale-backup-title">{t("canvas.workspace.draft.staleTitle")}</h2>
      <p>{t("canvas.workspace.draft.staleBody")}</p>
      <div className="cw-stale-backup-actions">
        <button type="button" className="cw-stale-backup-restore" data-stale-canvas-restore ref={restore}
          onClick={onRestore}>{t("canvas.workspace.draft.restore")}</button>
        <button type="button" className="cw-stale-backup-discard" data-stale-canvas-discard
          onClick={onDiscard}>{t("canvas.workspace.draft.discard")}</button>
      </div>
    </dialog>
  );
}

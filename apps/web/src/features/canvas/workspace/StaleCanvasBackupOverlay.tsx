import { useEffect, useRef } from "react";
import { useT } from "../../../i18n/I18nProvider.tsx";
import "./node-conflicts.css";

export function StaleCanvasBackupOverlay({ onRestore, onDiscard }: {
  onRestore: () => void;
  onDiscard: () => void;
}) {
  const t = useT();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog className="cw-conflicts cw-stale-backup" ref={dialog} aria-labelledby="cw-stale-backup-title"
      onCancel={(event) => event.preventDefault()} onKeyDown={(event) => event.stopPropagation()}>
      <h2 id="cw-stale-backup-title">{t("canvas.workspace.draft.staleTitle")}</h2>
      <p>{t("canvas.workspace.draft.staleBody")}</p>
      <div className="cw-stale-backup-actions">
        <button type="button" data-stale-canvas-discard onClick={onDiscard}>{t("canvas.workspace.draft.discard")}</button>
        <button type="button" data-stale-canvas-restore onClick={onRestore}>{t("canvas.workspace.draft.restore")}</button>
      </div>
    </dialog>
  );
}

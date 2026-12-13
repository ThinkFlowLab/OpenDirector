import type {ProjectProjectState, SyncTextDraft,SyncTextDraftV2} from '@opendirector/contracts';
import {checked} from './contracts';

export type DraftStatus = 'current' | 'changed' | 'target_missing';
type StoragePort = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

/** Device-local input, never included in a project snapshot or a sync replacement. */
export class TextDraftStore {
  constructor(readonly projectId: string, readonly clientId: string, private storage: StoragePort = localStorage) {
    checked('CoreId', projectId); checked('CoreId', clientId);
  }
  private key(nodeId: string): string {
    checked('CoreId', nodeId);
    return `opendirector:draft:v1:${this.projectId}:${this.clientId}:${nodeId}`;
  }
  read(nodeId: string): SyncTextDraft | null {
    const raw = this.storage.getItem(this.key(nodeId));
    if (raw === null) return null;
    const draft = checked<SyncTextDraft>('SyncTextDraft', JSON.parse(raw));
    if (draft.projectId !== this.projectId || draft.clientId !== this.clientId || draft.nodeId !== nodeId)
      throw new Error('草稿身份不匹配，原数据已保留。');
    return draft;
  }
  save(nodeId: string, text: string, baseResultVersionId: string | null): SyncTextDraft {
    const draft: SyncTextDraft = {projectId: this.projectId, clientId: this.clientId, nodeId,
      text, baseResultVersionId, updatedAt: new Date().toISOString()};
    checked('SyncTextDraft', draft);
    this.storage.setItem(this.key(nodeId), JSON.stringify(draft));
    return draft;
  }
  remove(nodeId: string): void {this.storage.removeItem(this.key(nodeId))}
  saveContent(value:Omit<SyncTextDraftV2,'projectId'|'clientId'|'updatedAt'>):SyncTextDraftV2 {
    const draft={...value,projectId:this.projectId,clientId:this.clientId,updatedAt:new Date().toISOString()};
    checked('SyncTextDraftV2',draft);this.storage.setItem(this.key(value.nodeId),JSON.stringify(draft));return draft;
  }
  status(nodeId: string, state: ProjectProjectState): DraftStatus {
    if (state.project.id !== this.projectId) throw new Error('工程身份不匹配');
    const node = state.nodes.find(item => item.id === nodeId);
    if (!node) return 'target_missing';
    const draft = this.read(nodeId);
    return draft && (draft.baseResultVersionId !== node.currentResultVersionId||'baseSelectionRevision' in draft&&draft.baseSelectionRevision!==node.selectionRevision) ? 'changed' : 'current';
  }
}

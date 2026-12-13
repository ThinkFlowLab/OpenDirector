import { common } from '@kit.AbilityKit';
import { fileIo as fs, picker } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { webview } from '@kit.ArkWeb';

// Do not reclaim a cache file still owned by a previous page's settling save.
const liveDownloadFiles: Set<string> = new Set();
const liveBackupFiles: Set<string> = new Set();
// A second export must not replace a destination while the first is rolling back.
let saveQueue: Promise<void> = Promise.resolve();
const ownedDownloadName: RegExp = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// The Web engine owns the authenticated request. Native code only saves its
// completed bytes to the destination explicitly chosen by the user.
export function downloadFileName(suggested: string): string {
  const clean = suggested.replace(/[\\/\x00-\x1f\x7f]/g, '_').trim();
  if (!clean || clean === '.' || clean === '..') { return 'OpenDirector-file'; }
  if (clean.length <= 80) { return clean; }
  const dot = clean.lastIndexOf('.');
  const suffix = dot > 0 && clean.length - dot <= 12 ? clean.substring(dot) : '';
  let end = 80 - suffix.length;
  const last = clean.charCodeAt(end - 1);
  if (last >= 0xd800 && last <= 0xdbff) { end--; }
  return clean.substring(0, end) + suffix;
}

export function localDownload(url: string, origin: string): boolean {
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) { return false; }
  if (!url.startsWith(origin + '/')) { return false; }
  const path = url.substring(origin.length);
  return /^\/api\/v1\/project-archives\/tasks\/[0-9a-f-]{36}\/download$/.test(path) ||
    /^\/api\/v1\/projects\/[0-9a-f-]{36}\/assets\/(?:[0-9a-f-]{36}\/content\?download=true|archive\/[A-Za-z0-9_-]+)$/.test(path) ||
    /^\/api\/v1\/projects\/[0-9a-f-]{36}\/render-downloads\/[0-9a-f-]{36}\/[A-Za-z0-9_-]{32,128}$/.test(path) ||
    /^\/api\/v1\/skills\/[0-9a-f-]{36}\/versions\/[1-9][0-9]*\/download$/.test(path);
}

class DownloadTask {
  item: webview.WebDownloadItem;
  path: string;
  generation: number;
  saving: boolean = false;
  cancelled: Promise<void>;
  cancel: () => void = () => {};

  constructor(item: webview.WebDownloadItem, path: string, generation: number) {
    this.item = item;
    this.path = path;
    this.generation = generation;
    this.cancelled = new Promise<void>((resolve) => { this.cancel = resolve; });
  }
}

export class WorkbenchDownloads {
  private context: common.UIAbilityContext | null = null;
  private origin: string = '';
  private generation: number = 0;
  private tasks: Map<string, DownloadTask> = new Map();
  private notify: (message: string) => void = () => {};
  private delegate: webview.WebDownloadDelegate | null = null;

  attach(controller: webview.WebviewController, context: common.UIAbilityContext,
    notify: (message: string) => void): void {
    this.context = context;
    this.notify = notify;
    this.prepareCache(context);
    const delegate = new webview.WebDownloadDelegate();
    delegate.onBeforeDownload((item: webview.WebDownloadItem) => { this.begin(item); });
    delegate.onDownloadFinish((item: webview.WebDownloadItem) => {
      const task = this.tasks.get(item.getGuid());
      if (!task || task.saving) { return; }
      task.saving = true;
      saveQueue = saveQueue.then(() => this.save(task)).catch(() => {});
    });
    delegate.onDownloadFailed((item: webview.WebDownloadItem) => {
      const task = this.tasks.get(item.getGuid());
      if (!task || task.saving) { return; }
      this.clean(task);
      this.notify('文件下载失败，请重新选择原文件后重试。');
    });
    this.delegate = delegate;
    try {
      controller.setDownloadDelegate(delegate);
    } catch (error) {
      this.dispose();
      notify('文件保存暂不可用，请关闭应用后重新打开。');
    }
  }

  setOrigin(bootstrapUrl: string): void {
    const match = /^http:\/\/127\.0\.0\.1:\d+(?=\/)/.exec(bootstrapUrl);
    const origin = match ? match[0] : '';
    if (origin !== this.origin) {
      this.cancelTasks();
      this.origin = origin;
    }
  }

  dispose(): void {
    this.cancelTasks();
    this.context = null;
    this.origin = '';
    this.delegate = null;
  }

  private current(task: DownloadTask): boolean {
    return task.generation === this.generation && this.tasks.get(task.item.getGuid()) === task;
  }

  private prepareCache(context: common.UIAbilityContext): void {
    const directory = context.cacheDir + '/workbench-downloads';
    try {
      if (fs.accessSync(directory)) {
        for (const name of fs.listFileSync(directory)) {
          const path = directory + '/' + name;
          if (ownedDownloadName.test(name) && !liveDownloadFiles.has(path) && fs.lstatSync(path).isFile()) {
            try { fs.unlinkSync(path); } catch (error) {}
          }
        }
      }
    } catch (error) {}
    // An interrupted external write is not safe to replay: its URI grant may
    // have expired, or the user may have edited that file since the interruption.
    const backups = context.filesDir + '/workbench-save-backups';
    try {
      if (fs.accessSync(backups)) {
        let retained: boolean = false;
        for (const name of fs.listFileSync(backups)) {
          const path = backups + '/' + name;
          if (liveBackupFiles.has(path) || !fs.lstatSync(path).isFile()) { continue; }
          if (name.endsWith('.part') && ownedDownloadName.test(name.substring(0, name.length - 5))) {
            try { fs.unlinkSync(path); } catch (error) {}
          } else if (name.endsWith('.backup') && ownedDownloadName.test(name.substring(0, name.length - 7))) {
            retained = true;
          }
        }
        if (retained) { this.notify('发现上次保存留下的原文件备份，请核对目标文件并保留应用数据。'); }
      }
    } catch (error) {}
  }

  private begin(item: webview.WebDownloadItem): void {
    if (!this.context) { item.cancel(); return; }
    if (!localDownload(item.getUrl(), this.origin)) {
      item.cancel();
      this.notify('此文件不能通过当前工作台保存。');
      return;
    }
    if (this.tasks.has(item.getGuid())) { return; }
    const directory = this.context.cacheDir + '/workbench-downloads';
    let task: DownloadTask | null = null;
    try {
      if (!fs.accessSync(directory)) { fs.mkdirSync(directory, true); }
      task = new DownloadTask(item, directory + '/' + util.generateRandomUUID(), this.generation);
      this.tasks.set(item.getGuid(), task);
      liveDownloadFiles.add(task.path);
      item.start(task.path);
      this.notify('正在准备文件，完成后请选择保存位置。');
    } catch (error) {
      try { item.cancel(); } catch (cancelError) {}
      if (task) { this.clean(task); }
      this.notify('文件下载未能开始，请重试。');
    }
  }

  private async save(task: DownloadTask): Promise<void> {
    let destination: fs.File | null = null;
    let backup: string = '';
    let keepBackup: boolean = false;
    let changed: boolean = false;
    let originalSize: number = 0;
    const context = this.context;
    try {
      if (!this.current(task) || !context) { return; }
      const info = await fs.stat(task.path);
      const expected = task.item.getTotalBytes();
      if (expected >= 0 && info.size !== expected) { throw new Error('Incomplete download'); }
      if (!this.current(task) || !this.context) { return; }
      const name = downloadFileName(task.item.getSuggestedFileName());
      const documents = new picker.DocumentViewPicker(this.context);
      // A destroyed system picker is not guaranteed to settle immediately.
      // Release queued exports without waiting for a stale window's callback.
      const uris = await Promise.race([documents.save({ newFileNames: [name] }),
        task.cancelled.then((): string[] => [])]);
      if (!this.current(task)) { return; }
      if (uris.length === 0) { this.notify('已取消保存文件。'); return; }
      destination = await fs.open(uris[0], fs.OpenMode.READ_WRITE);
      if (!this.current(task)) { return; }
      originalSize = (await fs.stat(destination.fd)).size;
      if (originalSize > 0) {
        const directory = context.filesDir + '/workbench-save-backups';
        if (!fs.accessSync(directory)) { fs.mkdirSync(directory, true); }
        backup = directory + '/' + util.generateRandomUUID() + '.part';
        liveBackupFiles.add(backup);
        await fs.copyFile(destination.fd, backup);
        const copy = await fs.open(backup, fs.OpenMode.READ_WRITE);
        try {
          await fs.fsync(copy.fd);
          if ((await fs.stat(copy.fd)).size !== originalSize) { throw new Error('Incomplete backup'); }
        } finally { await fs.close(copy); }
        // Only complete, synced backups carry this suffix and survive startup.
        const complete = backup.substring(0, backup.length - 5) + '.backup';
        await fs.rename(backup, complete);
        liveBackupFiles.delete(backup);
        backup = complete;
        liveBackupFiles.add(backup);
      }
      if (!this.current(task)) { return; }
      changed = true;
      // SDK copyFile truncates the remainder. Do not destroy the old bytes
      // before a verified backup exists or before the copy even starts.
      await fs.copyFile(task.path, destination.fd);
      if (!this.current(task)) { throw new Error('Save cancelled'); }
      await fs.fsync(destination.fd);
      const saved = await fs.stat(destination.fd);
      if (saved.size !== info.size) { throw new Error('Incomplete save'); }
      if (!this.current(task)) { throw new Error('Save cancelled'); }
      await fs.close(destination);
      destination = null;
      if (this.current(task)) { this.notify('文件已保存。'); }
    } catch (error) {
      if (changed && destination) {
        try {
          if (backup) { await fs.copyFile(backup, destination.fd); }
          else { await fs.truncate(destination.fd, 0); }
          await fs.fsync(destination.fd);
          if ((await fs.stat(destination.fd)).size !== originalSize) { throw new Error('Incomplete restore'); }
        } catch (restoreError) { keepBackup = !!backup; }
      }
      if (this.current(task)) {
        this.notify(keepBackup ? '文件未能保存，目标文件可能不完整；原文件备份已保留，请保留应用数据。' :
          '文件未能保存，请重新下载并选择保存位置。');
      }
    } finally {
      if (destination) { try { await fs.close(destination); } catch (closeError) {} }
      if (backup && !keepBackup) { try { fs.unlinkSync(backup); } catch (error) {} }
      liveBackupFiles.delete(backup);
      this.clean(task);
    }
  }

  private clean(task: DownloadTask): void {
    if (this.tasks.get(task.item.getGuid()) === task) { this.tasks.delete(task.item.getGuid()); }
    try { fs.unlinkSync(task.path); } catch (error) {}
    liveDownloadFiles.delete(task.path);
  }

  private cancelTasks(): void {
    this.generation++;
    for (const task of this.tasks.values()) {
      task.cancel();
      try { task.item.cancel(); } catch (error) {}
      // An active file copy keeps its bytes until rollback/finally has settled.
      if (!task.saving) { this.clean(task); }
    }
    this.tasks.clear();
  }
}

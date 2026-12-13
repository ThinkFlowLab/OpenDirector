// Owns presentation and connection handoff only; no project commands or credentials are exposed.
export interface RecoveryHost { read(): string; start(): string; projectLink(): Promise<string>; }
export interface RecoveryPage { getUrl(): string; runJavaScript(script: string): Promise<string>; loadUrl(url: string): void; }
export interface RecoveryDownloads { setOrigin(url: string): void; }
interface HostState { state: string; running: boolean; code: string; startupPhase: string; livenessJson: string; statusJson: string; }
interface Identity { instanceId: string; }
interface PageReport { version: number; documentId: string; instanceId: string; phase: string; reason: string; reload: string; }
export interface RecoveryView { phase: string; message: string; }
function originOf(url: string): string {
  const match = url.match(/^http:\/\/127\.0\.0\.1:\d+(?=\/|$)/);
  return match ? match[0] : '';
}
function pageReport(raw: string): PageReport | null {
  if (!raw || raw === 'null' || raw === 'undefined') { return null; }
  const serialized = raw.startsWith('"') ? JSON.parse(raw) as string : raw;
  const report = JSON.parse(serialized) as PageReport | null;
  return report && report.version === 1 && report.documentId ? report : null;
}

export class WorkbenchRecovery {
  private host: RecoveryHost;
  private page: RecoveryPage;
  private downloads: RecoveryDownloads;
  private changed: (view: RecoveryView) => void;
  private now: () => number;
  private phase: string = 'starting';
  private attached: boolean = false;
  private disposed: boolean = false;
  private busy: boolean = false;
  private generation: number = 0;
  private origin: string = '';
  private instance: string = '';
  private oldDocument: string = '';
  private report: PageReport | null = null;
  private waitingAt: number = 0;
  private navigationPending: boolean = false;
  private pendingUrl: string = '';
  private pendingInstance: string = '';
  private autoAttempted: boolean = false;
  private held: boolean = false;
  private forceConnect: boolean = false;
  private waitForStop: boolean = false;
  private pageUnavailable: boolean = false;

  constructor(host: RecoveryHost, page: RecoveryPage, downloads: RecoveryDownloads,
    changed: (view: RecoveryView) => void, now: () => number = () => Date.now()) {
    this.host = host; this.page = page; this.downloads = downloads; this.changed = changed; this.now = now;
  }
  private show(phase: string, message: string): void {
    if (this.disposed) { return; }
    this.phase = phase; this.changed({ phase, message });
  }
  start(): void {
    this.waitingAt = this.now();
    this.show('starting', '正在准备工作台…');
    try {
      const current = JSON.parse(this.host.read()) as HostState;
      if (current.running && (current.state === 'stopping' || current.state === 'failed')) {
        this.waitForStop = true; return;
      }
      this.waitForStop = false;
      const result = JSON.parse(this.host.start()) as HostState;
      if (result.state === 'failed') { this.show('failed', '工作台暂时无法打开'); }
    } catch (error) { this.show('failed', '工作台暂时无法打开'); }
  }
  attach(): void { this.attached = true; }
  executionOrigin(): string {
    // The application execution surface survives control-page recovery and navigation.
    try {
      const host = JSON.parse(this.host.read()) as HostState;
      const identity = JSON.parse(host.livenessJson || host.statusJson) as Identity;
      return host.running && host.state === 'ready' && identity.instanceId === this.instance ? this.origin : '';
    } catch { return ''; }
  }
  foreground(): void {
    // A suspended UI cannot observe page readiness. Start a fresh bounded wait on return.
    if (this.phase === 'starting' || this.phase === 'connecting') { this.waitingAt = this.now(); }
  }
  dispose(): void { this.disposed = true; this.generation++; }
  pageFailed(url: string = ''): void {
    if (url && originOf(url) !== this.origin) { return; }
    this.generation++; this.busy = false; this.pageUnavailable = true;
    this.show('failed', '工作台页面暂时无法打开');
  }
  private evaluate(script: string): Promise<string> {
    let timer: number = -1;
    return new Promise<string>((resolve, reject) => {
      timer = setTimeout(() => { reject(new Error('Page response timeout')); }, 5000);
      this.page.runJavaScript(script).then(resolve, reject);
    }).finally(() => { if (timer >= 0) { clearTimeout(timer); } });
  }

  retry(): void {
    if (this.disposed || this.busy || this.phase === 'starting' || this.phase === 'connecting') { return; }
    if (this.phase === 'protected') {
      this.pendingUrl = ''; this.pendingInstance = ''; this.held = true; this.autoAttempted = false;
      void this.evaluate('window.__opendirectorWorkbench?.cancel();').catch(() => { this.pageFailed(); });
      this.show('connected', ''); return;
    }
    this.generation++; this.autoAttempted = false; this.held = false;
    this.forceConnect = true;
    this.pendingUrl = ''; this.pendingInstance = '';
    this.start();
  }

  async tick(): Promise<void> {
    if (!this.attached || this.disposed || this.busy) { return; }
    const attempt = this.generation;
    this.busy = true;
    try {
      const host = JSON.parse(this.host.read()) as HostState;
      if (!this.pageUnavailable && this.origin && originOf(this.page.getUrl()) === this.origin) {
        const raw = await this.evaluate('JSON.stringify(window.__opendirectorWorkbench?.report ?? null)');
        if (attempt !== this.generation || this.disposed) { return; }
        const report = pageReport(raw);
        if (report && (!this.navigationPending || report.documentId !== this.oldDocument)) { this.report = report; }
      }
      if (this.waitForStop) {
        if (!host.running) { this.start(); }
        else if (this.now() - this.waitingAt >= 30000) { this.waitForStop = false; this.show('failed', '工作台暂时无法打开'); }
        return;
      }
      if (!this.forceConnect && this.phase !== 'connecting' && this.report && this.report.phase === 'stopped') { this.show('stopped', '工作台已退出'); return; }
      if (host.state === 'failed' || host.state === 'stopped') {
        if (this.phase !== 'stopped') { this.show('failed', '工作台暂时无法打开'); }
        return;
      }
      if (host.state !== 'ready') {
        if (this.phase !== 'failed' && this.phase !== 'protected') {
          this.show('starting', host.startupPhase === 'recovering' ? '正在恢复工作台…' : '正在准备工作台…');
        }
        return;
      }
      if (this.phase === 'failed' || this.phase === 'protected' || this.phase === 'stopped') { return; }
      const identity = JSON.parse(host.livenessJson || host.statusJson) as Identity;
      if (!identity.instanceId) { this.show('failed', '工作台暂时无法打开'); return; }
      if (this.forceConnect) { this.forceConnect = false; await this.connect(identity.instanceId, attempt); return; }
      const report = this.report;
      if (report && originOf(this.page.getUrl()) === this.origin) {
          if (this.pendingUrl) {
            if (report.reload === 'blocked') { this.show('protected', '请先保留当前编辑内容，再重试'); return; }
            if (report.reload === 'allowed') {
              const url = this.pendingUrl; const instance = this.pendingInstance;
              this.pendingUrl = ''; this.pendingInstance = '';
              this.navigate(url, instance); return;
            }
            if (this.now() - this.waitingAt >= 30000) { this.show('failed', '工作台暂时无法打开'); }
            return;
          }
          if (report.phase === 'stopped' && this.phase !== 'connecting') { this.show('stopped', '工作台已退出'); return; }
          if (report.phase === 'ready' && report.instanceId === identity.instanceId && report.instanceId === this.instance) {
            this.navigationPending = false; this.autoAttempted = false;
            this.show('connected', ''); return;
          }
          if (report.phase === 'recover') {
            this.held = false;
            if (this.autoAttempted) { this.show('failed', '工作台暂时无法打开'); return; }
            this.autoAttempted = true;
            await this.connect(identity.instanceId, attempt); return;
          }
          if (report.phase === 'failed') { this.show('failed', '工作台暂时无法打开'); return; }
      }
      if (!this.origin || this.instance !== identity.instanceId && !this.held) {
        await this.connect(identity.instanceId, attempt); return;
      }
      if (this.phase === 'connecting' && this.now() - this.waitingAt >= 30000) {
        this.show('failed', '工作台暂时无法打开');
      }
    } catch (error) {
      if (attempt === this.generation && !this.disposed) { this.pageUnavailable = true; this.show('failed', '工作台暂时无法打开'); }
    } finally {
      if (attempt === this.generation) { this.busy = false; }
    }
  }

  private async connect(instance: string, attempt: number): Promise<void> {
    this.waitingAt = this.now(); this.show('connecting', '正在恢复工作台…');
    const url = await this.host.projectLink();
    if (attempt !== this.generation || this.disposed) { return; }
    const nextOrigin = originOf(url);
    if (!nextOrigin) { this.show('failed', '工作台暂时无法打开'); return; }
    if (!this.pageUnavailable && this.report && originOf(this.page.getUrl()) === this.origin) {
      if (nextOrigin === this.origin && this.report.phase !== 'stopped') {
        this.instance = instance;
        await this.evaluate('window.__opendirectorWorkbench.reconnect(' + JSON.stringify(url) + ',' + JSON.stringify(instance) + ');');
      } else {
        // A different origin cannot read this page's local drafts. Fail closed
        // rather than silently navigating away from pending or unsaved content.
        this.pendingUrl = url; this.pendingInstance = instance;
        await this.evaluate('window.__opendirectorWorkbench.prepareReload();');
      }
      return;
    }
    this.navigate(url, instance);
  }
  private navigate(url: string, instance: string): void {
    this.oldDocument = this.report ? this.report.documentId : '';
    this.report = null; this.navigationPending = true;
    this.pageUnavailable = false;
    this.origin = originOf(url); this.instance = instance;
    this.waitingAt = this.now(); this.show('connecting', '正在准备工作台…');
    this.downloads.setOrigin(url); this.page.loadUrl(url);
  }
}

import { common } from '@kit.AbilityKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import { webview } from '@kit.ArkWeb';
import { motionFrameStateJson } from './MotionFrameState';

interface FrameRequest {
  protocol: number;
  jobId: string;
  executionId: string;
  fingerprint: string;
  frame?: number;
}
interface FrameState {
  phase: string;
  error: string;
  jobId: string;
  executionId: string;
  fingerprint: string;
  frame: number;
  size: number;
  pngFingerprint: string;
  diagnostic?: FrameDiagnostic;
  metrics: FrameMetrics;
}
interface FrameMetrics {
  drawMilliseconds: number;
  pngMilliseconds: number;
  hashMilliseconds: number;
}
interface FrameDiagnostic {
  stage: string;
  code: string;
  message: string;
  layerId?: string;
  frame?: number;
  resourceId?: string;
}
const CHUNK: number = 262144;
function pause(ms: number): Promise<void> { return new Promise<void>(resolve => { setTimeout(resolve, ms); }); }

// Application-owned execution surface. It does not own or stop the Python host.
@Component
export struct MotionFrameHost {
  @Prop @Watch('originChanged') origin: string = '';
  private controller: webview.WebviewController = new webview.WebviewController();
  private root: string = '';
  private alive: boolean = false;
  private attached: boolean = false;
  private loaded: boolean = false;
  private active: string = '';
  private timer: number = -1;
  private failure: FrameDiagnostic | undefined = undefined;

  aboutToAppear(): void {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    this.root = context.filesDir + '/opendirector/motion-frames';
    if (!this.exists(this.root)) { fs.mkdirSync(this.root, true); }
    this.alive = true;
    this.timer = setInterval(() => this.poll(), 250);
  }
  aboutToDisappear(): void {
    this.alive = false; this.loaded = false;
    if (this.timer >= 0) { clearInterval(this.timer); this.timer = -1; }
    this.remove(this.root + '/host.json');
    void this.call('finish()').catch(() => {});
  }
  private exists(path: string): boolean { try { return fs.accessSync(path); } catch { return false; } }
  private remove(path: string): void { try { if (this.exists(path)) { fs.unlinkSync(path); } } catch {} }
  private write(path: string, text: string): void {
    const file = fs.openSync(path + '.tmp', fs.OpenMode.CREATE | fs.OpenMode.TRUNC | fs.OpenMode.WRITE_ONLY);
    try { fs.writeSync(file.fd, text); } finally { fs.closeSync(file); }
    fs.renameSync(path + '.tmp', path);
  }
  private originChanged(): void {
    this.loaded = false; this.remove(this.root + '/host.json');
    if (this.attached && /^http:\/\/127\.0\.0\.1:[0-9]+$/.test(this.origin)) {
      try { this.controller.loadUrl(this.origin + '/motion-host/index.html'); } catch {}
    }
  }
  private same(a: FrameRequest, b: FrameRequest): boolean {
    return a.protocol === 1 && b.protocol === 1 && a.executionId === b.executionId && a.jobId === b.jobId && a.fingerprint === b.fingerprint;
  }
  private current(request: FrameRequest): boolean {
    if (!this.alive || !this.loaded || !this.exists(this.root + '/request.json')) { return false; }
    try { return this.same(request, JSON.parse(fs.readTextSync(this.root + '/request.json')) as FrameRequest); } catch { return false; }
  }
  private poll(): void {
    if (!this.alive || !this.loaded) { return; }
    try {
      this.write(this.root + '/host.json', JSON.stringify({ protocol: 1, updatedAt: Date.now() }));
      if (this.active || !this.exists(this.root + '/request.json')) { return; }
      const request = JSON.parse(fs.readTextSync(this.root + '/request.json')) as FrameRequest;
      const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
      if (request.protocol !== 1 || !uuid.test(request.executionId) || !uuid.test(request.jobId) || !/^sha256:[a-f0-9]{64}$/.test(request.fingerprint)) { return; }
      const directory = this.root + '/' + request.executionId;
      if (!this.exists(directory) || this.exists(directory + '/claim')) { return; }
      this.active = request.executionId;
      void this.render(request, directory);
    } catch { this.remove(this.root + '/host.json'); }
  }
  private call(message: string): Promise<webview.JsMessageExt> {
    return this.controller.runJavaScriptExt('window.opendirectorMotionFrames.' + message);
  }
  private async claim(message: string): Promise<void> {
    const reply = await this.call(message);
    if (reply.getType() !== webview.JsMessageType.BOOLEAN || !reply.getBoolean()) { throw new Error('绘制实例拒绝请求。'); }
  }
  private async state(request: FrameRequest, phase: string, timeout: number): Promise<FrameState> {
    const deadline = Date.now() + timeout;
    while (this.current(request) && Date.now() < deadline) {
      const reply = await this.call('state()');
      if (reply.getType() !== webview.JsMessageType.STRING) { throw new Error('绘制状态格式不符。'); }
      const value = JSON.parse(motionFrameStateJson(reply.getString())) as FrameState;
      if (value.phase === 'error') { this.failure = value.diagnostic; throw new Error(value.error); }
      if (value.phase === phase) {
        if (value.jobId !== request.jobId || value.executionId !== request.executionId || value.fingerprint !== request.fingerprint) { throw new Error('绘制执行身份不符。'); }
        return value;
      }
      await pause(15);
    }
    throw new Error('绘制已停止或超过等待时间。');
  }
  private async capture(request: FrameRequest, directory: string, frame: number): Promise<void> {
    await this.claim('prepare(' + frame.toString() + ')');
    const state = await this.state(request, 'frame', 15000);
    if (state.frame !== frame || !Number.isInteger(state.size) || state.size < 33 || state.size > 33554432 || !/^sha256:[a-f0-9]{64}$/.test(state.pngFingerprint)) { throw new Error('帧号或 PNG 大小不符。'); }
    const target = directory + '/frame.png';
    const file = fs.openSync(target + '.tmp', fs.OpenMode.CREATE | fs.OpenMode.TRUNC | fs.OpenMode.WRITE_ONLY);
    try {
      let offset = 0;
      while (offset < state.size && this.current(request)) {
        const count = Math.min(state.size - offset, CHUNK);
        const chunk = await this.call(`chunk(${offset},${count})`);
        if (chunk.getType() !== webview.JsMessageType.ARRAY_BUFFER || chunk.getArrayBuffer().byteLength !== count || fs.writeSync(file.fd, chunk.getArrayBuffer()) !== count) { throw new Error('PNG 分块传输不完整。'); }
        offset += count;
      }
    } finally { fs.closeSync(file); }
    if (!this.current(request)) { return; }
    fs.renameSync(target + '.tmp', target);
    await this.claim('release(' + frame.toString() + ')');
    this.write(directory + '/frame.json', JSON.stringify({ protocol: 1, jobId: request.jobId, executionId: request.executionId,
      fingerprint: request.fingerprint, frame, size: state.size, pngFingerprint: state.pngFingerprint, metrics: state.metrics }));
  }
  private async render(request: FrameRequest, directory: string): Promise<void> {
    this.failure = undefined;
    try {
      this.write(directory + '/claim', request.jobId);
      const path = directory + '/input.json';
      if (fs.statSync(path).size > 134217728) { throw new Error('供帧输入超过预算。'); }
      const raw = fs.readTextSync(path);
      await this.claim('begin()');
      for (let offset = 0; offset < raw.length; offset += CHUNK) {
        if (!this.current(request)) { return; }
        await this.claim('append(' + JSON.stringify(raw.substring(offset, offset + CHUNK)) + ')');
      }
      await this.claim('commit()');
      await this.state(request, 'ready', 45000);
      this.write(directory + '/ready.json', JSON.stringify(request));
      while (this.current(request)) {
        const next = directory + '/next.json';
        if (!this.exists(next)) { await pause(20); continue; }
        const value = JSON.parse(fs.readTextSync(next)) as FrameRequest;
        this.remove(next);
        if (!this.same(request, value) || value.frame === undefined || !Number.isInteger(value.frame)) { throw new Error('目标帧请求身份不符。'); }
        await this.capture(request, directory, value.frame);
      }
    } catch (error) {
      if (this.current(request)) { this.write(directory + '/error.json', JSON.stringify({ message: (error as Error).message, diagnostic: this.failure })); }
    } finally {
      try { if (this.loaded) { await this.call('finish()'); } if (this.exists(directory)) { this.write(directory + '/released', request.jobId); } } catch {}
      this.active = '';
    }
  }
  build() {
    Web({ src: $rawfile('startup/index.html'), controller: this.controller })
      .width(1).height(1).opacity(0.01).hitTestBehavior(HitTestMode.None)
      .javaScriptAccess(true).fileAccess(false).onlineImageAccess(true)
      .onControllerAttached(() => { this.attached = true; this.originChanged(); })
      .onPageEnd(() => {
        try { this.loaded = this.origin !== '' && this.controller.getUrl() === this.origin + '/motion-host/index.html'; } catch { this.loaded = false; }
      })
      .onRenderExited(() => {
        this.loaded = false; this.remove(this.root + '/host.json');
        if (this.alive) { setTimeout(() => { if (this.alive) { this.originChanged(); } }, 500); }
      })
  }
}

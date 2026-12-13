import { webview } from '@kit.ArkWeb';
import { common } from '@kit.AbilityKit';
import { RuntimeHost } from '../services/RuntimeHost';
import { WorkbenchDownloads } from '../services/WorkbenchDownloads';
import { MotionFrameHost } from '../services/MotionFrameHost';
import { WorkbenchRecovery, RecoveryView, RecoveryHost, RecoveryPage, RecoveryDownloads } from '../services/WorkbenchRecovery';

class HostConnectionPort implements RecoveryHost {
  private host: RuntimeHost;
  constructor(host: RuntimeHost) { this.host = host; }
  read(): string { return this.host.read(); }
  start(): string { return this.host.start(); }
  projectLink(): Promise<string> { return this.host.projectLink(); }
}
class PageConnectionPort implements RecoveryPage {
  private controller: webview.WebviewController;
  constructor(controller: webview.WebviewController) { this.controller = controller; }
  getUrl(): string { return this.controller.getUrl(); }
  runJavaScript(script: string): Promise<string> { return this.controller.runJavaScript(script); }
  loadUrl(url: string): void { this.controller.loadUrl(url); }
}
class DownloadConnectionPort implements RecoveryDownloads {
  private downloads: WorkbenchDownloads;
  constructor(downloads: WorkbenchDownloads) { this.downloads = downloads; }
  setOrigin(url: string): void { this.downloads.setOrigin(url); }
}

@Entry
@Component
struct Index {
  private controller: webview.WebviewController = new webview.WebviewController();
  private host: RuntimeHost = new RuntimeHost();
  private downloads: WorkbenchDownloads = new WorkbenchDownloads();
  private timer: number = -1;
  private recovery: WorkbenchRecovery | null = null;
  @State phase: string = 'starting';
  @State message: string = '正在准备工作台…';
  @State private motionOrigin: string = '';
  @StorageLink('opendirectorForeground') @Watch('foregroundChanged') private foreground: boolean = true;

  private foregroundChanged(): void {
    if (this.foreground) { this.recovery?.foreground(); }
    const script = this.foreground ?
      "window.dispatchEvent(new CustomEvent('opendirector-visibility',{detail:{hidden:false}}))" :
      "window.dispatchEvent(new CustomEvent('opendirector-visibility',{detail:{hidden:true}}))";
    this.controller.runJavaScript(script).catch(() => {});
  }

  aboutToAppear(): void {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    this.host.configure(context.filesDir, context.cacheDir);
    this.recovery = new WorkbenchRecovery(new HostConnectionPort(this.host), new PageConnectionPort(this.controller),
      new DownloadConnectionPort(this.downloads), (view: RecoveryView) => {
      this.phase = view.phase; this.message = view.message;
      this.motionOrigin = this.recovery?.executionOrigin() ?? '';
    });
    this.recovery.start();
    this.timer = setInterval(() => { if (this.foreground) { void this.recovery?.tick(); } }, 500);
  }

  aboutToDisappear(): void {
    this.recovery?.dispose();
    this.downloads.dispose();
    if (this.timer >= 0) { clearInterval(this.timer); this.timer = -1; }
  }

  build() {
    Stack() {
      MotionFrameHost({ origin: this.motionOrigin })
      Web({ src: $rawfile('startup/index.html'), controller: this.controller })
        .javaScriptAccess(true)
        .domStorageAccess(true)
        .fileAccess(false)
        .onlineImageAccess(true)
        .onControllerAttached(() => {
          const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
          this.downloads.attach(this.controller, context, (message: string) => {
            this.getUIContext().getPromptAction().showToast({ message, duration: 3000 });
          });
          this.recovery?.attach();
        })
        .onErrorReceive((event) => {
          if (event && event.request.isMainFrame()) {
            this.recovery?.pageFailed(event.request.getRequestUrl());
          }
        })
        .onRenderExited(() => { this.recovery?.pageFailed(); })
        .width('100%').height('100%')
      if (this.phase !== 'connected') {
        Column({ space: 18 }) {
          Text('OpenDirector').fontSize(30).fontWeight(FontWeight.Medium).fontColor('#DFE1E8')
          Text(this.message).fontSize(15).fontColor('#A7AAB5').textAlign(TextAlign.Center)
          if (this.phase === 'starting' || this.phase === 'connecting') {
            LoadingProgress().width(24).height(24).color('#A7AAB5')
          } else {
            Button(this.phase === 'protected' ? '返回工作台' : this.phase === 'stopped' ? '打开工作台' : '重新打开工作台', { type: ButtonType.Normal })
              .fontSize(14).fontColor('#20232D').backgroundColor('#C4CAE0')
              .border({ width: 1, color: '#FFFFFF15' }).borderRadius(8)
              .padding({ left: 22, right: 22 }).height(40)
              .onClick(() => { this.recovery?.retry(); })
          }
        }.justifyContent(FlexAlign.Center).alignItems(HorizontalAlign.Center)
          .padding(28).width('100%').height('100%').backgroundColor('#101114')
      }
    }.width('100%').height('100%').backgroundColor('#101114')
  }
}


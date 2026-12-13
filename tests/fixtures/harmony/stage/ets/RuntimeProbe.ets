import { runDiagnostics, cancelDiagnostics, NativeResult } from 'libopendirectorprobe.so';
import { deviceInfo } from '@kit.BasicServicesKit';

// Only this fixed application-owned diagnostic can be started by the offline page.
export class RuntimeProbe {
  private filesDir: string = '';
  private running: boolean = false;
  private result: NativeResult | undefined = undefined;
  private error: string = '';

  configure(filesDir: string): void {
    this.filesDir = filesDir;
  }

  start(network: boolean): string {
    return this.begin(network, false);
  }

  agentStart(): string { return this.begin(false, true); }

  private begin(network: boolean, agent: boolean): string {
    if (this.running) { return '检查正在进行'; }
    if (!this.filesDir) { return '应用目录尚未就绪'; }
    this.running = true;
    this.result = undefined;
    this.error = '';
    try {
      runDiagnostics(JSON.stringify({ scope: 'device', network: network, agent: agent, sdkApiVersion: deviceInfo.sdkApiVersion }), this.filesDir)
        .then((result: NativeResult) => {
          this.result = result;
          this.running = false;
        })
        .catch((error: Error) => {
          this.error = error.message;
          this.running = false;
        });
    } catch (error) {
      this.error = '原生诊断调用失败';
      this.running = false;
    }
    return this.running ? '检查已启动' : '请查看检查结果';
  }

  read(): string {
    return JSON.stringify({ running: this.running, result: this.result, error: this.error });
  }

  cancel(): boolean {
    return cancelDiagnostics();
  }
}

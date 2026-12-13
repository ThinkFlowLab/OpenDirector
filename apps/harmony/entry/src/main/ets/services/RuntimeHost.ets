import { startHost, readHost, stopHost, runHostLink, NativeResult } from 'libopendirectorprobe.so';
import { deviceInfo } from '@kit.BasicServicesKit';

interface ProjectPageLink {
  url: string;
  instanceId: string;
  dataKey: string;
}
interface HostIdentity {
  instanceId: string;
  dataKey: string;
}

// Application lifecycle only. Project commands and connection secrets never pass this bridge.
export class RuntimeHost {
  private filesDir: string = '';
  private cacheDir: string = '';

  configure(filesDir: string, cacheDir: string): void {
    this.filesDir = filesDir;
    this.cacheDir = cacheDir;
  }

  start(): string {
    if (!this.filesDir || !this.cacheDir) { return '应用目录尚未就绪'; }
    try {
      return JSON.stringify(startHost(JSON.stringify({ cacheDir: this.cacheDir,
        sdkApiVersion: deviceInfo.sdkApiVersion }), this.filesDir));
    } catch (error) {
      return JSON.stringify({ state: 'failed', code: 'HOST_START_REJECTED' });
    }
  }

  projectLink(): Promise<string> {
    return runHostLink(JSON.stringify({ cacheDir: this.cacheDir }), this.filesDir)
      .then((result: NativeResult): string => {
        if (!result.ok) { throw new Error('工作台连接失败，请重新连接'); }
        const link = JSON.parse(result.output) as ProjectPageLink;
        const snapshot = readHost();
        const identity = JSON.parse(snapshot.livenessJson || snapshot.statusJson) as HostIdentity;
        if (snapshot.state !== 'ready' || link.instanceId !== identity.instanceId || link.dataKey !== identity.dataKey) {
          throw new Error('宿主已变化，请重新连接工作台');
        }
        return link.url;
      });
  }

  read(): string { return JSON.stringify(readHost()); }
  stop(): string { return JSON.stringify(stopHost()); }
}

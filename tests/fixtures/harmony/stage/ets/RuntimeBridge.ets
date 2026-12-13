import { RuntimeProbe } from './RuntimeProbe';
import { RuntimeHost } from './RuntimeHost';

// One ArkWeb proxy owns both diagnostics and host management, with distinct methods.
export class RuntimeBridge {
  private probe: RuntimeProbe = new RuntimeProbe();
  private host: RuntimeHost = new RuntimeHost();

  configure(filesDir: string, cacheDir: string): void {
    this.probe.configure(filesDir);
    this.host.configure(filesDir, cacheDir);
  }
  start(network: boolean): string { return this.probe.start(network); }
  agentStart(): string { return this.probe.agentStart(); }
  read(): string { return this.probe.read(); }
  cancel(): boolean { return this.probe.cancel(); }
  hostStart(): string { return this.host.start(); }
  projectLink(): Promise<string> { return this.host.projectLink(); }
  hostRead(): string { return this.host.read(); }
  hostStop(): string { return this.host.stop(); }
}

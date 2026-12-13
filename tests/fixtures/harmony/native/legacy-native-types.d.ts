export interface NativeResult {
  ok: boolean;
  stage: string;
  path: string;
  output: string;
  errorOutput: string;
  exitCode: number;
  signal: number;
  nativeError: number;
  elapsedMs: number;
  timedOut: boolean;
  truncated: boolean;
  cancelled: boolean;
}
export const runDiagnostics: (requestJson: string, filesDir: string) => Promise<NativeResult>;
export const takeEvents: () => string[];
export const cancelDiagnostics: () => boolean;

export interface HostSnapshot {
  state: string;
  statusJson: string;
  startupJson: string;
  livenessJson: string;
  probeJson: string;
  startupPhase: string;
  startupElapsedMs: number;
  phaseElapsedMs: number;
  code: string;
  running: boolean;
  exitCode: number;
  signal: number;
  nativeError: number;
}
export const startHost: (configJson: string, filesDir: string) => HostSnapshot;
export const readHost: () => HostSnapshot;
export const stopHost: () => HostSnapshot;

export const runHostLink: (requestJson: string, filesDir: string) => Promise<NativeResult>;

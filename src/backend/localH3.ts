/** Local MiniMax H3 runtime (managed ComfyUI + ModelScope weights). */
import { json, request } from "./api.ts";

export interface LocalH3InstallProgress {
  step?: string;
  downloaded?: number;
  total?: number;
  percent?: number;
}

export interface LocalH3Status {
  installed: boolean;
  root: string;
  platform_ok: boolean;
  source_version: string | null;
  env_ready: boolean;
  weights_ready: boolean;
  weights_bytes: number;
  missing: string[];
  running: boolean;
  port: number | null;
  pid: number | null;
  tier: string;
  license: string;
  totalBytes: number;
  modelsBytes: number;
  install: {
    running: boolean;
    error: string | null;
    progress: LocalH3InstallProgress | null;
  };
}

export function localH3Status() {
  return request<LocalH3Status>("/local-h3/status");
}

export function installLocalH3(acceptLicense: boolean) {
  return request<{ started: boolean }>(
    "/local-h3/install",
    json("POST", { acceptLicense }),
  );
}

export function startLocalH3() {
  return request<{ pid: number; port: number }>(
    "/local-h3/start",
    json("POST", {}),
  );
}

export function stopLocalH3() {
  return request<{ stopped: boolean }>("/local-h3/stop", json("POST", {}));
}

export function connectLocalH3() {
  return request<{ id: string }>("/local-h3/connection", json("POST", {}));
}

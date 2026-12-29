export function executable(
  name: string,
  env?: NodeJS.ProcessEnv,
  platform?: NodeJS.Platform,
): string;
export function pythonCandidates(
  env?: NodeJS.ProcessEnv,
  options?: { platform?: NodeJS.Platform; root?: string },
): string[];
export function pythonExecutable(
  env?: NodeJS.ProcessEnv,
  options?: { platform?: NodeJS.Platform; root?: string },
): string;
export function sourcePythonPath(
  root?: string,
  options?: {
    extra?: string[];
    inherited?: string;
    platform?: NodeJS.Platform;
  },
): string;

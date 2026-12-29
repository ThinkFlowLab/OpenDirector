import { accessSync, constants } from "node:fs";
import { isAbsolute, join, posix, resolve, win32 } from "node:path";

function pathDelimiter(platform) {
  return platform === "win32" ? win32.delimiter : posix.delimiter;
}

function pythonEntry(base, platform) {
  const windows = platform === "win32";
  return join(base, windows ? "Scripts" : "bin", windows ? "python.exe" : "python");
}

export function executable(name, env = process.env, platform = process.platform) {
  if (name === "node") return process.execPath;
  const path =
    Object.entries(env).find(([key]) => key.toUpperCase() === "PATH")?.[1] ?? "";
  const candidates =
    isAbsolute(name) || name.includes("/") || name.includes("\\")
      ? [resolve(name)]
      : path
          .split(pathDelimiter(platform))
          .flatMap((directory) =>
            (platform === "win32"
              ? [name, `${name}.exe`, `${name}.com`]
              : [name]
            ).map((value) => join(directory, value)),
          );
  for (const candidate of candidates) {
    try {
      accessSync(
        candidate,
        platform === "win32" ? constants.F_OK : constants.X_OK,
      );
      return resolve(candidate);
    } catch {}
  }
  throw new Error(`Python executable unavailable: ${name}`);
}

export function pythonCandidates(
  env = process.env,
  { platform = process.platform, root = process.cwd() } = {},
) {
  if (env.PYTHON !== undefined) return [env.PYTHON];
  return [
    env.VIRTUAL_ENV ? pythonEntry(env.VIRTUAL_ENV, platform) : null,
    pythonEntry(join(root, ".venv"), platform),
    "python3",
    "python",
  ].filter(Boolean);
}

export function pythonExecutable(
  env = process.env,
  { platform = process.platform, root = process.cwd() } = {},
) {
  if (env.PYTHON !== undefined) return executable(env.PYTHON, env, platform);
  for (const candidate of pythonCandidates(env, { platform, root })) {
    try {
      return executable(candidate, env, platform);
    } catch {}
  }
  throw new Error("Python unavailable; set PYTHON or install Python on PATH");
}

export function sourcePythonPath(
  root = process.cwd(),
  { extra = [], inherited, platform = process.platform } = {},
) {
  return [
    resolve(root, "packages", "core", "src"),
    resolve(root, "apps", "api", "src"),
    ...extra.map((part) => resolve(root, part)),
    inherited,
  ]
    .filter(Boolean)
    .join(pathDelimiter(platform));
}

import { spawn } from "node:child_process";
import { readFileSync, readlinkSync, writeSync } from "node:fs";

function emit(row) {
  writeSync(1, JSON.stringify(row) + "\n");
}

function processState(pid) {
  if (!pid) return "unknown";
  try {
    return readFileSync(`/proc/${pid}/stat`, "utf8").split(") ").at(-1).split(" ")[0];
  } catch (error) {
    return error.code === "ENOENT" ? "gone" : "unknown";
  }
}

function descriptorKind(pid, fd) {
  try {
    const target = readlinkSync(`/proc/${pid}/fd/${fd}`);
    if (target.startsWith("pipe:[")) return "pipe";
    if (target.startsWith("socket:[")) return "socket";
    return "other";
  } catch {
    return "unavailable";
  }
}

function trial(label, index, command) {
  return new Promise((resolve) => {
    const started = performance.now();
    const child = spawn("/bin/bash", ["-c", command], {
      detached: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    const events = {};
    let descriptorKinds;
    let exitCode;
    let settled = false;
    const stamp = (event) => {
      events[event] = Math.round(performance.now() - started);
    };
    function finish(outcome, closeCode) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      const state = processState(child.pid);
      const passed = outcome === "close" && closeCode === 0 && exitCode === 0 && state === "gone"
        && ["spawn", "exit", "stdoutEnd", "stderrEnd"].every((event) => event in events);
      emit({ label, index, outcome, passed, state, descriptorKinds, events });
      resolve(passed);
    }
    const timer = setTimeout(() => {
      finish("timeout");
      child.kill("SIGKILL");
      child.stdout.destroy();
      child.stderr.destroy();
    }, 3000);
    child.once("spawn", () => {
      stamp("spawn");
      descriptorKinds = [descriptorKind(child.pid, 1), descriptorKind(child.pid, 2)];
    });
    child.once("exit", (code) => {
      stamp("exit");
      exitCode = code;
    });
    child.stdout.once("end", () => stamp("stdoutEnd"));
    child.stderr.once("end", () => stamp("stderrEnd"));
    child.stdout.resume();
    child.stderr.resume();
    child.once("error", () => finish("error"));
    child.once("close", (code) => {
      stamp("close");
      finish("close", code);
    });
  });
}

emit({ runtime: process.versions.bun ? "bun" : "node", version: process.versions.bun ?? process.versions.node });
const fixture = "printf 'control\\n'; printf 'control\\n' >&2";
let passed = 0;
for (let index = 1; index <= 50; index++) {
  passed += Number(await trial("fast", index, fixture));
}
for (let index = 1; index <= 4; index++) {
  passed += Number(await trial("delayed", index, `sleep 1.7; ${fixture}`));
}
emit({ passed, total: 54 });
process.exitCode = passed === 54 ? 0 : 1;

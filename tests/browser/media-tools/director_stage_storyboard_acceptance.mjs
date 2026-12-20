import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const journey = fileURLToPath(new URL("./director_stage_storyboard.mjs", import.meta.url));
for (const locale of ["en-US", "zh-CN"]) {
  execFileSync(process.execPath, [journey, "--verify-mp4"], {
    env: { ...process.env, DIRECTOR_STAGE_LOCALE: locale },
    stdio: "inherit",
  });
}

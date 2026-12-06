# Desktop application

[中文](desktop.zh-CN.md)

See [Desktop architecture](../architecture/desktop.md) for the processes, project storage, and shutdown behavior.

## Build and check

Build on the target OS and architecture. Build prerequisites are Node.js from `.nvmrc`, npm, uv, and standalone FFmpeg/ffprobe binaries. End users do not need those development tools.

```bash
npm ci --prefix apps/desktop
npm test --prefix apps/desktop
OPENDIRECTOR_FFMPEG_DIR=/absolute/path/to/standalone-media npm run prepare:runtime --prefix apps/desktop
npm run pack --prefix apps/desktop
node apps/desktop/scripts/smoke.mjs /absolute/path/to/packaged/OpenDirector
```

The runtime preparation builds the Python wheel using the existing build backend, including Web assets, skills and the actual OpenCode executable. It installs the wheel and dependencies into a private standalone Python distribution, validates CLI help and both media binaries, and records the target in `runtime/manifest.json`. It never modifies system Python. Supply media binaries with their redistribution licenses for the target; system package-manager binaries with external shared-library dependencies are not portable.

The smoke check launches the packaged executable with isolated temporary data. It connects the bundled OpenCode, chooses Canvas mode, and imports a WAV through Welcome with a local media model configuration that needs no provider calls. It also drops local MP4, PNG, and WAV files, verifies the saved assets and nodes after reopening, checks authenticated API calls, renderer isolation and both locales, and hides the window while the Host stays running. With `OPENDIRECTOR_DESKTOP_SMOKE_CLIPBOARD=1` it also asserts that a renderer copy carrying user activation reaches the system clipboard and that the renderer cannot read the clipboard; the flag is off by default so an ordinary run does not replace the clipboard of the machine that launches it. The fullscreen assertion runs in every smoke. It makes no provider calls. It does not establish Agent-assisted creation, export quality, signing, or support on an untested platform.

On the first launch, the smoke test clicks the dropped video's fullscreen control, checks that the video and desktop window enter fullscreen, and presses Escape to return to the canvas. It also checks that Chromium refuses a fullscreen request without user activation. Set `OPENDIRECTOR_DESKTOP_EVIDENCE` to an output directory to capture screenshots of the transition.

The live trace fixture supplies the running flag for its own synthetic turn. The trace window reads incremental data from the packaged Host and renders the appended trace record.

Copy actions in the shared UI use `navigator.clipboard.writeText`. The shell grants only `clipboard-sanitized-write`, the name a write carrying user activation requests, to the main window's main frame at the `opendirector://app` origin, and denies the read/write clipboard name ([`permissions.mjs`](../../apps/desktop/src/permissions.mjs)). Measure the permission names in the shipped Electron build instead of inferring them from Chromium: in Electron 45 a scripted write without transient activation asks for `clipboard-read`, which also opens `navigator.clipboard.readText`, while a write carrying user activation asks for `clipboard-sanitized-write`. The packaged smoke issues the write with Chromium's gesture flag — the activation a click supplies — then checks that it reaches the system clipboard and that `readText` is refused with `NotAllowedError`; the clipboard assertions run only with `OPENDIRECTOR_DESKTOP_SMOKE_CLIPBOARD=1`. Fullscreen keeps the existing desktop policy: `fullscreen` is granted only to the main window's main frame at the application origin, while `automatic-fullscreen` and requests from other frames stay denied. Every smoke clicks the dropped video's fullscreen control and asserts that the video and window enter fullscreen, then presses Escape and asserts both exit; it also asserts that an activation-free request is refused with `TypeError`. A browser page cannot stand in for these checks, because Chrome grants the write itself, so only the packaged smoke run covers the shell policy.

## Terminal command

Use **Manage terminal command** in the application menu to install the launcher in `~/.local/bin`. Add that directory to PATH if needed. The app preserves existing entries. To uninstall or repair an old installation, check the path shown in the app and manually remove the OpenDirector entry. To repair it, run Install again. `opendirector desktop` opens this installation; `opendirector serve` runs the ordinary standalone API. Business CLI commands retain their existing `--url`, project, session and revision rules. Automatic attachment of an external CLI to the private desktop Host is not available.

## Delivery boundary

This is the shared application for #363. Platform installers, signing and distribution are #364–#366; automatic updates are #367. Browser rendering still requires the application process. Closing the application cannot finish a browser export in the background. Microphone access is not enabled in this initial shell.

Before release, run the complete clean-machine acceptance in #363 on each declared platform: Agent-assisted creation and tool use, editing, export, reopen, failure recovery, duplicate launch and locks. A successful smoke check alone is insufficient. OS/architecture support and signing status must be recorded with each platform's acceptance evidence.

## Release packages

[Desktop installer checks](../../.github/workflows/desktop-installers.yml) build and install an Apple Silicon DMG with an ad-hoc signed App and an unsigned Windows x64 NSIS installer. macOS verifies the installed App signature before and after the smoke test. Windows also tests silent uninstall.

[Release checks](../../.github/workflows/release-checks.yml) include both installer jobs when a PR, merge group or push changes packaging inputs, shared app code or the smoke fixtures. A failed installer job fails the aggregate check. CI stores the installers and checksums as workflow artifacts. [Desktop release](../../.github/workflows/desktop-release.yml) runs the same jobs at the release tag and attaches both verified packages and their SHA-256 files to the draft. Publish the draft after this workflow succeeds.

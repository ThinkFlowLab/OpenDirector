# Camera movement output acceptance

Earlier implementation evidence is preserved below; the latest combined review is
recorded under [Review integration acceptance](#review-integration-acceptance--2026-12-04).

This record covers the production browser camera-movement workflow and its frozen video output. The implementation and reproducible fixture are delivered with this document. The comparison baseline is `521a642a`; exact source and production bundle SHA-256 values, every latency sample and output fingerprints are retained in [the measurement record](camera-moves-validation.samples.json). The patched build was measured before committing; its source/bundle fingerprints identify that tree without attributing uncommitted changes to the baseline commit.

## Workload and boundaries

The tracked [production journey](../../tests/browser/director_stage_camera_moves_output.mjs) creates its own isolated project. It registers a real local GLB containing a magenta panel, adds a recognizable waving performer, a translating blue sphere, and red/green spatial landmarks. Three existing rigs carry a curved spiral rise, dolly zoom and roll. The spiral combines a 90° sweep and one metre rise; after the first acceptance a later edit changes it to 120°. The next accepted pinned render fixes that 120° recipe before another edit returns it to 90°.

Both English and Chinese complete the same journey: wizard cancellation without a content change, destination selection, focus restoration, keyboard preview-time adjustment, pointer scrubbing, dual-view playback advancing while playing, Apply, acknowledged editor closure, numeric duration editing, reopening, an Agent retime, two exports, historical publication, conversion to editable ordinary channels and reopening again. Public HTTP rejection of an out-of-range timing edit is readable in each locale. Each finished run has no page errors or requests for development source/test modules. Wizard and output screenshots were visually inspected in both languages.

The existing renderer runs in Chromium, using the browser GPU and H.264 encoder. The client must remain open. No paid model service, background renderer, remote rendering platform, new task engine or claim of rendering after browser closure is included. This is technical output verification; creative approval remains a separate decision.

## Frozen acceptance and publication

Rendering snapshots the effective stage before preparation. The browser test gates encoder capability preparation after that stage is accepted, queries the accepted revision, then changes the saved spiral recipe through the actual Agent command adapter before allowing frames to render. Frame expectations come from the public sampler on that exact accepted stage, at the same absolute timestamps.

A public project-command regression exposed publication requiring the old editor CAS version and comparing frozen data to the current editor. An accepted video now validates its exact source and canvas identity in the recoverable historical snapshot. Its recorded source revision and accepted cursor remain historical facts. The current canvas binding, canvas version, edit ownership, locks and asset validation still apply. The change does not substitute a newer editor revision or modify current stage content; still publication and operations without a historical video plan retain current-source checks.

Public tests additionally reject forged historical content, an unrelated cursor, a locked current target and a source/binding mismatch. They check unchanged state on rejection, identical receipt replay and reopening from disk. Browser publication proves that the stored execution document matches the accepted data while the editable document retains the later recipe.

## Actual media results

Each locale generated and decoded **two actual 1280 × 720 MP4 files**, one Storyboard output and one pinned spiral-camera output. Independent `ffprobe`/`ffmpeg` checks found **2.400000 seconds, 25/1 FPS and 60 decoded frames** for each. Storyboard cuts occur at 0.8 and 1.6 seconds, selecting spiral, dolly zoom and roll respectively; pinned output uses the spiral throughout.

Representative frame indices are `0, 5, 10, 19, 20, 25, 30, 39, 40, 45, 50, 59`, evaluated at `frame / 25` seconds, including both cut boundaries. At every timestamp, decoded red/green sphere centres and the moving blue centre are compared with independently projected public camera/up samples. The magenta registered-model pixels must additionally appear at their known physical centre in the first front-facing frame. A flat panel becomes edge-on during an orbit, so its physical visibility is not assumed at every later timestamp. The gray unloaded placeholder cannot satisfy the magenta test.

The declared acceptance tolerance is **less than 3 pixels at the 320 × 180 decoded analysis raster**, including antialiasing, H.264 chroma/quantization and downsampling. It is not the much tighter unencoded conversion tolerance. Spheres are grounded primitives: their local centre is 0.6 units above their root, scaled by the fixture's object scale. This physical offset is included in the projection oracle. The maximum measured displacement was **1.143768 pixels for Storyboard** and **2.475273 pixels for pinned spiral**, identical in both locale runs, over **37 observations per video**. This bounds the stated scene, projections and encoding settings; it does not establish a universal raster bound for arbitrary geometry, scales or GPUs.

The retained measurement JSON includes each MP4 SHA-256, plan, accepted cursor and source revision. In both locales Storyboard records revision 5/cursor 12 and pinned output revision 6/cursor 15, with distinct execution snapshots. Raw MP4s, PNGs, full project snapshots and failure traces were retained outside Git; regenerating them requires only the tracked fixture and ordinary local dependencies.

## Responsiveness

Environment: Linux x86_64, Node 25.2.1, Python 3.12.3, Chromium 159.0.8154.6 with SwiftShader, 1700 × 1100 viewport, DPR 1. Baseline and patched measurements use the same local API, registered-media scene, controls, browser options and production build mode, run serially without concurrent test/build/browser workloads. Initial loading and export completion are excluded from routine interaction statistics.

Each action retains 12 sequential pairs of feedback/readiness measurements. The first two are warmups; median and P90 use nearest-rank over the remaining ten. The clock starts on the trusted browser pointer/input event. Feedback requires the wizard or changed numeric time to have rendered, observed after a paint opportunity; readiness additionally requires both current preview images decoded, no pending refresh, and the captured timestamp matching the requested time. Keyboard arrows exercise the preview slider; pointer samples click alternating 30%/70% slider positions. Numeric duration editing is separately checked against stored state.

| Build / locale | Action | Feedback P90 ms | Ready median ms | Ready P90 ms |
| --- | --- | ---: | ---: | ---: |
| Baseline / EN | Open wizard | 211.0 | 200.7 | 211.0 |
| Baseline / EN | Keyboard time | 208.2 | 267.9 | 279.8 |
| Baseline / EN | Pointer scrub | 219.4 | 200.1 | 219.4 |
| Patched / EN | Open wizard | 9.7 | 81.1 | 89.6 |
| Patched / EN | Keyboard time | 30.5 | 102.7 | 127.9 |
| Patched / EN | Pointer scrub | 29.1 | 108.1 | 137.7 |
| Patched / ZH | Open wizard | 10.5 | 83.6 | 89.2 |
| Patched / ZH | Keyboard time | 32.9 | 108.7 | 137.0 |
| Patched / ZH | Pointer scrub | 28.9 | 107.5 | 129.0 |

The original feedback budget failed. A first change that merely deferred capture still failed (open 132.7 ms and keyboard 137.9 ms P90); it was not accepted. The final change also stops continuously rendering the covered main viewport while the movement modal owns its sampled views. One bounded capture task reads the latest request, allowing controls to paint first and preventing continuous clock updates from starving previews. Cancellation clears scheduled IDs, including React StrictMode effect replay. Captions retain the last captured time while a new frame is pending. The final distributions meet the unchanged budgets: feedback P90 ≤100 ms, readiness median ≤500 ms and P90 ≤1000 ms. They describe this loaded-view fixture, not cold opens, arbitrary heavy scenes, other machines or export throughput.

Earlier retained harness failures included a nonexistent CSS selector, synthetic range input rejected by the trusted-event probe, an exact label against a wrapped select, a raw Agent response bypassing HTTP localization, treating a grounded sphere root as its centre, expecting a flat panel to stay visible edge-on, and assuming an omitted optional recipe list remained `[]`. These were corrected at the test boundary; no raster/latency threshold was increased. A preceding complete English run also passed before the matched pointer/model-color extensions.

## Reproduction

Use local Playwright and Chromium installations as described in the [validation guide](validation.md); set `PLAYWRIGHT_MODULE` and `CHROMIUM_PATH` when they are not discoverable. `ffmpeg` and `ffprobe` must be available. Run from this repository, in separate terminals:

```sh
npm run build
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python tests/browser/creation_server.py --port 8065 --root /tmp/opendirector-creation-camera15-reproduce
OPENDIRECTOR_API_URL=http://127.0.0.1:8065 npm run preview -- --port 5265 --strictPort
```

Then run both locales serially, each with a separate output directory:

```sh
DIRECTOR_STAGE_LOCALE=en-US CREATION_API_URL=http://127.0.0.1:8065 CREATION_WEB_URL=http://127.0.0.1:5265 CREATION_SCREENSHOTS=/tmp/camera15-evidence-en node tests/browser/director_stage_camera_moves_output.mjs
DIRECTOR_STAGE_LOCALE=zh-CN CREATION_API_URL=http://127.0.0.1:8065 CREATION_WEB_URL=http://127.0.0.1:5265 CREATION_SCREENSHOTS=/tmp/camera15-evidence-zh node tests/browser/director_stage_camera_moves_output.mjs
```

`DIRECTOR_STAGE_PERF_ONLY=1` records raw timings without running exports or claiming that budgets passed; use it against an independently built baseline with the same fixture. The script writes success evidence only after every output and budget assertion passes. For a comparison, pin the baseline Git revision, build it in a separate directory and record its bundle hashes, without replacing the patched build during a run.

Focused verification commands:

```sh
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python -m pytest tests/test_creation_director.py tests/test_director_agent_chain.py tests/test_director_stage_assets.py tests/test_creation_media_publication.py tests/test_creation_contracts.py -q
node --test tests/creationClient.test.ts tests/creationEditorSession.test.ts tests/saveQueue.test.ts tests/stageCameraMoves.test.ts tests/stageTimeline.test.ts tests/stageStoryboardThumbnail.test.ts tests/directorStageViewState.test.ts tests/mediaPublication.test.ts
npm run check:i18n
npm run check:browser-manifest
npm run check:browser-locale
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python scripts/generate_contracts.py --check
npm run build
```

Final focused verification passed: **405 Python tests**, **179 TypeScript tests**, generated contracts, the production TypeScript/Vite build, i18n (3,861 matching keys; no problems), browser manifest (125 entries) and browser locale checks (115 pages/126 scripts; no problems). The build retained the existing npm configuration/chunk-size notices, and Python retained the existing Starlette/httpx deprecation warning. The post-check production bundle/source hashes match the recorded measured build. A fresh Vite development run additionally opened and cancelled twelve wizards with both decoded preview images under React StrictMode; its timing samples are development-only and are not included in the production budget claim.

## Whole-path orientation regression

The existing camera-movement browser fixture also has a focused, production-safe
orientation mode. It starts with horizontal up and a horizontal sightline: a
180° half arc has valid endpoints but an invalid midpoint. Both locales require
a readable rejection, disabled Apply and unchanged authoritative state after
preview and cancellation. An elevated target then makes the complete sweep
provably safe; the fixture checks two changing real preview images, one Apply
revision and the persisted recipe/up after reopening. This mode does not render
a video or measure latency; use the production output journey above for those.

Run against the isolated API and Vite dev or production preview described above,
using a separate output directory per locale:

```sh
DIRECTOR_STAGE_ORIENTATION_ONLY=1 DIRECTOR_STAGE_LOCALE=en-US CREATION_SCREENSHOTS=/tmp/camera-orientation-en node tests/browser/director_stage_camera_moves.mjs
DIRECTOR_STAGE_ORIENTATION_ONLY=1 DIRECTOR_STAGE_LOCALE=zh-CN CREATION_SCREENSHOTS=/tmp/camera-orientation-zh node tests/browser/director_stage_camera_moves.mjs
```

Set `CREATION_API_URL` and `CREATION_WEB_URL` to those servers. Public backend
regressions in `tests/test_creation_director.py` cover preview, command, Agent,
full-document save and atomic rejection. Frontend regressions in
`tests/stageCameraMoves.test.ts` cover shared validation, parsing, sampling and
export acceptance. Their analytic and convex-cone proofs cover the complete
path and held endpoint; selected output frames are supplementary evidence.


## Ordinary camera up rendering / 普通相机上方向渲染

Ordinary camera keys remain readable and editable when their authored up is zero
or interpolation passes through zero. Rendering uses world +Y for zero or
non-finite sampled up, independently of the preceding frame; it does not rewrite
keys or promise continuous roll across opposed directions. Finite nonzero up is
normalized after scaling, preserving the direction of huge and tiny components.
The viewport, split previews, camera helpers, Storyboard thumbnails, stills and
video output share this posing boundary.

普通相机关键帧的上方向为零或插值经过零点时，工程仍可打开并继续编辑。
渲染对零向量或非有限采样值使用世界 +Y 回退，且不依赖上一帧；此行为不会改写
关键帧，也不保证相反方向之间的滚转连续。有限非零向量先缩放再归一化，以保留
巨大或极小分量的方向。视口、分屏预览、机位辅助、分镜缩略图、静帧与视频共用
这一摆位边界。

The regression below uses an isolated fixture API and Vite development or preview
server configured as above. It saves an ordinary camera edit, opens disk storage
in a separate Python process, reloads both languages, then decodes and checks all
72 frames of an actual 24 fps Storyboard MP4, including the exact opposed-key
midpoint and huge authored up. It retains `storyboard.mp4`, decoded landmarks and
screenshots in `CREATION_SCREENSHOTS` (default `/tmp/director-camera-up-rendering`).

以下回归使用上述隔离 API 与 Vite 开发或预览服务：保存普通机位编辑，使用独立
Python 进程从磁盘打开工程，重载中英文界面，再解码检查真实 24 fps 分镜 MP4
的全部 72 帧，包括相反关键帧的零点及巨大上方向向量。视频、解码标记与截图
保存在 `CREATION_SCREENSHOTS`（默认 `/tmp/director-camera-up-rendering`）。

```sh
node --test tests/stageCameraUpRendering.test.ts tests/stageCameraMoves.test.ts
PYTHON=.venv/bin/python CREATION_API_URL=http://127.0.0.1:8065 CREATION_WEB_URL=http://127.0.0.1:5265 node tests/browser/director_stage_camera_up_rendering.mjs
```

## Preset catalog contract

The Python domain catalog owns preset metadata. Regenerate its checked-in JSON
and preset ID type using `python scripts/generate_camera_move_presets.py` after
changing metadata. `python scripts/generate_contracts.py --check` includes these
artifacts in the existing contract drift gate. The public
`director.cameraMove.presets` query test compares the actual query result with
the browser artifact, including bilingual names and descriptions.

With the isolated creation API and Vite running, set `CREATION_API_URL` and
`CREATION_WEB_URL`, then run:

```sh
DIRECTOR_STAGE_CATALOG_ONLY=1 DIRECTOR_STAGE_LOCALE=en-US node tests/browser/director_stage_camera_moves.mjs
DIRECTOR_STAGE_CATALOG_ONLY=1 DIRECTOR_STAGE_LOCALE=zh-CN node tests/browser/director_stage_camera_moves.mjs
```

This checks every preset's initial numeric values, bounds and enum options
through the real editor, then edits spiral height, applies the recipe, inspects
the authoritative project query and reopens its saved UI. Geometry sampling
remains runtime-specific; this contract does not replace path admission checks.

## Temporary draft geometry / 临时草稿几何控制

The public browser journey uses real THREE world-axis handles, shared rendered
scene/camera pictures, keyboard and numeric alternatives, and authoritative
project queries. Run against the isolated creation API and Vite development or
production preview server. No provider or remote model is involved.

该公共浏览器流程使用真实 THREE 世界轴手柄、共享场景与机位渲染图、键盘与
数值替代操作，并查询权威工程状态；针对隔离 API 和 Vite 开发或生产预览服务
运行，不调用远程模型。

```sh
DIRECTOR_STAGE_GEOMETRY_ONLY=1 DIRECTOR_STAGE_GEOMETRY_OUTPUT=1 DIRECTOR_STAGE_LOCALE=en-US node tests/browser/director_stage_camera_moves.mjs
DIRECTOR_STAGE_GEOMETRY_ONLY=1 DIRECTOR_STAGE_GEOMETRY_OUTPUT=1 DIRECTOR_STAGE_LOCALE=zh-CN node tests/browser/director_stage_camera_moves.mjs
# Invalid initial movement from a rolled source camera, with real handle correction.
DIRECTOR_STAGE_GEOMETRY_ONLY=1 DIRECTOR_STAGE_GEOMETRY_ROLLED_INVALID=1 node tests/browser/director_stage_camera_moves.mjs
# Separate production timing run; first two actions of each kind are warmups.
DIRECTOR_STAGE_GEOMETRY_ONLY=1 DIRECTOR_STAGE_GEOMETRY_PERF=1 node tests/browser/director_stage_camera_moves.mjs
```

The rolled-source variant also starts with a 30° rolled camera only 0.5 m from
its target, rejects the default 1 m push-in, and corrects it with two actual
camera-handle drags. A director scene framing is used even without an existing
movement; overlay and picture use the shared poseStagePreviewCamera contract.

滚转来源变体从滚转 30°、距离目标仅 0.5 米的相机开始，拒绝默认 1 米推近，
再用两次真实相机手柄拖动修正。即使没有现有运镜，场景仍使用导演取景；手柄
与图片共用 poseStagePreviewCamera 姿态契约。

The fixture checks actual camera and target drags, pointer-cancel/blur rollback,
keyboard world-axis edits, backward retention, invalid geometry correction,
independent playback time, one logical Apply receipt, newer focus preservation,
cancel/Escape/close without a project edit, independent disk reopening, twelve
repeated geometry opens, and a 24 fps MP4 from the saved geometry edit. Its
moving-cube landmarks are decoded at exact frame timestamps and compared with
an independent literal push-in projection. This unit cube is ground-anchored:
its physical centre is 0.5 m above its authored origin. The 5 px centroid bound
at 320 × 180 accounts for the projected cube's finite extent and video encoding;
it is a separate workload from the existing 3 px sphere-landmark output check.
Artifacts
include the actual recipe, before/after document queries, command receipts and
bilingual screenshots. Asset imports preparing Apply thumbnails are recorded
separately from its single logical project batch. Timing starts at trusted
pointer/key events; first feedback requires a changed draft field after paint,
and readiness requires changed, decoded dual views with no capture pending.
Raw samples and nearest-rank percentiles are retained in geometry-performance.json.

该夹具检查相机与目标真实拖动、指针取消/失焦回退、世界轴键盘调整、后退保留、
非法几何修正、独立播放时钟、单次正式应用、新焦点保留、取消/Escape/关闭不改
工程，以及保存重开。证据包含实际运镜配方、前后文档查询、操作回执与双语截图。
应用前缩略图准备的素材导入与单次逻辑工程批操作分别记录。计时从真实指针或
键盘事件开始，首反馈要求绘制后的草稿字段已变化，就绪要求双图已更新解码且
没有待处理捕获；geometry-performance.json 保留原始样本和最近秩百分位数。

Production draft geometry measurement (2026-12-04): headless Chromium 159,
SwiftShader, 1700 × 1100, DPR 1. Each action kind has twelve raw samples with
two warmups excluded from nearest-rank percentiles. The complete raw samples,
host, source and production bundle hashes are retained in
[camera-move-geometry.samples.json](camera-move-geometry.samples.json).

| Action | Feedback P90 | Ready median | Ready P90 |
| --- | ---: | ---: | ---: |
| World-X handle drag | 30.90 ms | 126.80 ms | 129.80 ms |
| Keyboard X nudge | 25.40 ms | 114.00 ms | 126.00 ms |

Both kinds satisfy the 100 / 500 / 1000 ms routine interaction budgets. These
are new geometry actions with no corresponding control in the archived
baseline; they establish absolute responsiveness, not a before/after speedup.
They do not replace the integrated output/performance acceptance run.

生产草稿几何测量（2026-12-04）：无头 Chromium 159、SwiftShader、1700 × 1100、
DPR 1。每类十二个原始样本，排除前两个预热后计算最近秩百分位数；上述 JSON
保留全部样本、主机、源码和生产包哈希。世界 X 轴拖动的首反馈 P90 / 就绪中位数 /
就绪 P90 为 30.90 / 126.80 / 129.80 毫秒；键盘 X 调整为 25.40 / 114.00 /
126.00 毫秒，均满足 100 / 500 / 1000 毫秒预算。归档基线没有该几何控制，
这些数值只证明绝对响应时间，不代表前后加速；集成后的输出与性能验收仍需单独运行。

## Review integration acceptance — 2026-12-04

This section records the combined orientation, ordinary-up rendering, shared
catalog and temporary geometry changes. Earlier sections and their original
samples remain historical evidence. The `reviewIntegration` record in
[camera-moves-validation.samples.json](camera-moves-validation.samples.json)
contains the new raw samples, project identities, environment, exact source and
production bundle hashes, accepted recipes, media fingerprints and output
summaries. The final runtime was built from integrated base
`44c5f9b504beeb6e7c2ef24b409f2b78e499cdce`; the expanded browser harness is
identified separately by SHA256. The independently built comparison baseline is
`1f478ff74a1f4c69bc179d4205e50d0c859080cb`.

The default production output journey now combines these capabilities in one
project per locale. It compares actual preset options, translated names,
spiral defaults and bounds with the live Agent catalog; drags real camera and
target world-X handles; changes numeric target height; and checks new decoded
scene and camera previews. Identical vertical, up-collinear geometry is rejected
by the UI, Agent preview and Agent put without changing the saved document.
Cancel preserves the formal document and main playhead. Reopening and explicitly
applying the geometry-derived values produces one logical movement batch;
thumbnail asset preparation and the later stage-close save are distinct.

While that saved recipe is open, an Agent changes the same clip and camera name.
The journey waits for the browser's real project-projection response containing
the newer document, observes that the mounted editor retains its original
basis, and verifies that Apply still sends that original revision. The explicit
`revision_conflict` preserves both the Agent's persisted edit and the user's
geometry draft. Close/reopen reads the confirmed recipe; it does not save the
stale parent editor to dismiss it. This exercised the existing protection and
did not require a separate UI conflict exception.

A fresh Python process/store independently reopens both the saved recipe and
converted keys from disk. Conversion compares positions, targets, FOV and up at
all 25 fps output timestamps, the endpoint, and an independent fractional time;
the declared 0.00003 m / 0.00003° / 0.0000003 vector bounds remain unchanged.
The original curved path, dolly zoom, roll and accepted-input publication
scenario is retained. Each render is accepted before a later Agent recipe edit;
published provenance and its execution document must equal the frozen source.

| Locale | Strategy | Accepted editor revision | Decoded frames | Maximum landmark error |
| --- | --- | ---: | ---: | ---: |
| en-US | Storyboard | 6 | 60 | 1.16082 px |
| en-US | Pinned spiral | 7 | 60 | 1.87928 px |
| zh-CN | Storyboard | 6 | 60 | 1.16082 px |
| zh-CN | Pinned spiral | 7 | 60 | 1.87928 px |

All four real H.264 MP4s are 1280 × 720, 25 fps and 2.4 seconds. At the same
absolute `frame / 25` times, 37 physical sphere/panel landmark comparisons per
video cover twelve frames, including both sides of the 0.8 / 1.6 second cuts.
The unchanged bound is **3 px at 320 × 180** after decoding. The registered GLB
bytes retain fingerprint
`sha256:672727744b8734a5ede57c3f9ae169126089e86830c4d6d22e2713d6cba3482f`.
Storyboard accepts the geometry-edited 75° spiral, then dolly and 70° roll;
pinned output accepts its subsequently edited 120° spiral. The flat panel is
checked front-facing at frame zero; the spheres remain checked throughout.
These checks establish representative technical motion, not creative approval.

The complementary ordinary-up journey ran against the same final production
bundle. It preserves authored zero, opposed and huge up keys through an ordinary
edit, independent disk reopening and Chinese/English reloads. A real 3 second,
24 fps, 72-frame Storyboard MP4 is decoded at every frame, including the exact
opposed-up midpoint. Zero/nonfinite sampled up uses world +Y without rewriting
keys; the nonfinite case is tested at the public Node renderer boundary because
project JSON cannot persist nonfinite numbers. No fallback camera was added to
the curved/dolly/roll comparison scene.

### Serial production responsiveness

The archived baseline and final builds ran serially on one browser with no
competing team build/test/browser workloads, from 14:34–14:39 UTC. Both use the
same 1700 × 1100, DPR 1, Chromium 159/SwiftShader environment and fixture on an
Intel i7-14650HX WSL2 host. Each kind retains twelve raw trials; the first two are
warmups and the remaining ten use nearest-rank percentiles. Comparable open,
keyboard preview scrub and pointer preview scrub measurements happen before the
added geometry edits. Geometry is an additional final-only workload; the
baseline has no corresponding control. No speedup is inferred from that added
workload or from normal variation between the other samples.

| Build / locale | Action | Feedback P90 | Ready median | Ready P90 |
| --- | --- | ---: | ---: | ---: |
| Baseline en-US | Open | 13.0 ms | 78.1 ms | 98.5 ms |
| Baseline en-US | Keyboard scrub | 32.7 ms | 131.8 ms | 147.9 ms |
| Baseline en-US | Pointer scrub | 29.0 ms | 112.6 ms | 129.4 ms |
| Baseline zh-CN | Open | 14.6 ms | 83.9 ms | 95.9 ms |
| Baseline zh-CN | Keyboard scrub | 32.5 ms | 110.7 ms | 132.8 ms |
| Baseline zh-CN | Pointer scrub | 28.9 ms | 112.1 ms | 126.9 ms |
| Final en-US | Open | 12.2 ms | 84.7 ms | 89.3 ms |
| Final en-US | Keyboard scrub | 31.7 ms | 109.7 ms | 132.1 ms |
| Final en-US | Pointer scrub | 29.2 ms | 105.2 ms | 124.3 ms |
| Final en-US | Geometry drag | 65.0 ms | 181.3 ms | 190.7 ms |
| Final zh-CN | Open | 12.4 ms | 81.8 ms | 89.1 ms |
| Final zh-CN | Keyboard scrub | 31.6 ms | 130.4 ms | 136.0 ms |
| Final zh-CN | Pointer scrub | 29.6 ms | 106.4 ms | 125.0 ms |
| Final zh-CN | Geometry drag | 64.8 ms | 181.8 ms | 197.5 ms |

All final workloads pass the unchanged feedback P90 ≤ 100 ms, ready median
≤ 500 ms and ready P90 ≤ 1,000 ms budgets. Geometry timers start on a trusted
pointerdown; first feedback requires a changed endpoint field after paint, and
readiness requires both new decoded pictures with no pending capture. Endpoint
values and trial identities are retained. The generic scrub output check is
not used as geometry feedback.

### Reproduce the integrated review

Use the existing reproduction prerequisites, then start the isolated API and
production preview (the fixture root must be directly under system temporary
storage):

```sh
npm run build
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python tests/browser/creation_server.py --port 8076 --root /tmp/opendirector-creation-camera-review05
OPENDIRECTOR_API_URL=http://127.0.0.1:8076 npm run preview -- --port 5276 --strictPort
```

Run sequentially with distinct evidence directories; set `PLAYWRIGHT_MODULE`
and `CHROMIUM_PATH` for the installed browser. The established tracked
Playwright/Chromium headless-shell workflow was used after the preferred
agent-browser CLI stalled in earlier stage inspection.

```sh
DIRECTOR_STAGE_LOCALE=en-US CREATION_API_URL=http://127.0.0.1:8076 CREATION_WEB_URL=http://127.0.0.1:5276 CREATION_SCREENSHOTS=/tmp/camera-review05-en node tests/browser/director_stage_camera_moves_output.mjs
DIRECTOR_STAGE_LOCALE=zh-CN CREATION_API_URL=http://127.0.0.1:8076 CREATION_WEB_URL=http://127.0.0.1:5276 CREATION_SCREENSHOTS=/tmp/camera-review05-zh node tests/browser/director_stage_camera_moves_output.mjs
PYTHON=.venv/bin/python CREATION_API_URL=http://127.0.0.1:8076 CREATION_WEB_URL=http://127.0.0.1:5276 CREATION_SCREENSHOTS=/tmp/camera-review05-up node tests/browser/director_stage_camera_up_rendering.mjs
```

Build the comparison revision separately and serve it on another port. Run this
checkout's output script with `DIRECTOR_STAGE_PERF_ONLY=1` against that preview
in each locale. This omits geometry, publishing and exports, preserves the same
common input sequence and records raw metrics without claiming output acceptance.
Do not replace either build while measuring. The earlier failed schema/selector
and stale-editor dismissal attempts, plus an informal overlapping-check run,
remain separate raw artifact directories; their timings are excluded here.

Focused shared verification passed: **422 Python tests**, **187 Node tests**
(including ordinary-up rendering), generated contracts, production build,
i18n (3,867 keys, zero problems), browser manifest (126 entries) and browser
locale checks (116 pages / 127 scripts, zero problems). Existing npm/chunk-size
notices and the Starlette/httpx deprecation warning remain. Final bilingual
geometry screenshots were visually inspected; translated controls fit and user
fixture names retain their authored values.

本节是审查补全后的联合验收，前文与旧样本保留为历史记录。中英文各在同一工程中
完成真实相机／目标几何拖动、数值编辑、目录对照、相同非法姿态拒绝、取消、单次
正式应用、同一配方的 Agent 并发编辑冲突、冻结导出版本、转换和独立磁盘重开。
四个真实视频各 60 帧，最大标记误差为 1.87928 像素，未放宽 320 × 180 下的
3 像素边界。最终所有交互均满足 100 / 500 / 1000 毫秒预算；新增几何操作没有
旧版对应项，不宣称前后加速。另一个普通上方向流程在同一生产包下逐帧解码检查
72 帧视频，保留原始关键帧及零点 +Y 回退。全部渲染使用现有浏览器参与模式，
不调用付费模型、不提供关闭浏览器后的后台渲染，也不代替创意验收。

Supplementary final regressions used the same isolated API and a Vite development
server on port 5278 for the existing source-module seams. Orientation and the
full thirteen-preset catalog passed in both languages; reviewed replacement,
held local-input recovery and later-Agent-response recovery passed in English.
Their `DIRECTOR_STAGE_ORIENTATION_ONLY`, `DIRECTOR_STAGE_CATALOG_ONLY`,
`DIRECTOR_STAGE_REPLACEMENT_ONLY`, `DIRECTOR_STAGE_RECOVERY_ONLY` and
`DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY` flags select the reproducible journeys
in `tests/browser/director_stage_camera_moves.mjs`. Set the selected flag to `1`,
`DIRECTOR_STAGE_LOCALE`, both server URLs and a distinct `CREATION_SCREENSHOTS`
directory. These development runs add no production latency claim. One
replacement attempt was interrupted by an unexplained clean SIGTERM of the
isolated API after all production runs had completed; its connection-refused
artifacts were retained, and a fresh project passed after restarting that API.
The focused run identities and outcomes are retained in `reviewIntegration`.

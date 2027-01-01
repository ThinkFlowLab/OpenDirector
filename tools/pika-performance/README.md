# Pika dialogue-driven shot performance (experimental)

[中文](README.zh-CN.md)

This gateway reuses an **existing, qualified Pika H3 eight-step installation**. It does not install dependencies, download weights or invoke TTS. The worker follows the tested `ref2va` path: video conditioning → encode the approved dialogue → eight video sampling steps with `frozen_audio_latents` → decode video → mux the original decoded dialogue waveform. Source-video audio is excluded from conditioning. Audio latents are checked after every step. No generated replacement voice is used.

Speaker identity and scene directions are **prompt/video-reference controls**, not tracked-person masks or a guarantee of correct lips, identity, emotion, gestures or silent listeners. One 124-frame GPU clip was accepted by the user; broader emotional ranges and casts remain unverified. Output is a new project result; the source asset is retained. Encoded output audio may differ byte-for-byte because of resampling and container encoding.

## Existing GPU runtime

After GPU acceptance is authorized, run in the existing Pika environment on Linux:

The gateway needs FastAPI, python-multipart, Uvicorn and httpx. Check their availability first; the gateway does not install them or repair the qualified model runtime automatically. If those packages live in the existing vLLM-Omni environment, run the gateway with that Python and pass `--worker-python "$PIKA_PYTHON"`. Only the worker loads the qualified Pika runtime. Offline flags and the thread limit are scoped to the worker child process.

```bash
OD_CHECKOUT=/absolute/path/to/OpenDirector
PIKA_INSTALL=/absolute/path/to/qualified-pika-installation
GATEWAY_PYTHON=/absolute/path/to/existing-gateway-env/bin/python
PIKA_PYTHON=/absolute/path/to/existing-pika-env/bin/python

"$GATEWAY_PYTHON" "$OD_CHECKOUT/tools/pika-performance/server.py" \
  --entry "$PIKA_INSTALL/road-a68-turbo.py" \
  --runtime-src "$PIKA_INSTALL/runtime/src" \
  --worker-python "$PIKA_PYTHON" \
  --jobs "$OD_CHECKOUT/.opendirector/pika-performance-jobs" --port 8094
```

Set the four paths above for your existing installation. Use the qualified entry filename and the directory containing its runtime imports. Runtime imports are scoped to the worker PYTHONPATH without changing sys.path. The existing process supervisor watches a parent pipe, stops the worker process group and retains an inherited directory lease; a replacement gateway cannot start before old-worker cleanup. Graceful shutdown also cancels and waits for children. Interrupted admissions retain failed receipts; an unknown original fingerprint returns 409 rather than regenerating. The gateway accepts up to 60,000 prompt characters, covering the shared 52,000-character video prompt plus all performance fields and fixed instructions.

The gateway binds loopback only. Access a remote instance through an SSH tunnel; do not expose an unauthenticated GPU gateway publicly. One process owns a job directory, with one active worker and at most four pending/active jobs. Repeated project job UUIDs return the existing receipt; changed inputs return 409. Worker failures and interrupted jobs are retained and not automatically regenerated.

In OpenDirector configure a self-hosted video endpoint (`http://127.0.0.1:8094/v1`, protocol `vllm_omni`, adapter `fasth3`, model `pika8-frozen-audio`). Explicitly enable the Pika frozen-audio capability in custom video capabilities. Ordinary FastH3/Pika audio references do not imply this capability. Use 480P/832×480 and eight steps. Connect one source shot and one approved dialogue clip, select their fixed assets, identify the speaker and describe the other people's silent reactions and whole-shot performance. Saved project commands and Agent commands share the same validation.

First scope: 4–15 seconds, matching source/dialogue durations within 50 ms, source already on the runtime H3 frame grid. Reference fitting is the qualified `crop` path; check composition when the source aspect ratio differs. Conditioning may pad/trim up to the allowed frame-grid tolerance; the output uses the original decoded dialogue waveform. Execution duration is resolved from the source, not a generic duration preset. Unsupported services, missing/replaced sources and mismatched durations fail explicitly.

The qualified runtime uses 24fps and `17n+5` frames (for example, 124 frames ≈5.167 seconds). Shared admission rejects an incompatible duration before creating a job or calling the provider. The accepted job fixes `numFrames` and `fps`; the gateway passes that frame count to the worker, which checks it against the installed runtime.

## Observed GPU sample

One real OpenDirector UI → HTTP gateway → GPU worker → project result run completed on an RTX PRO 6000 Blackwell Workstation Edition, using the same original shot and approved dialogue. The report records 124 frames, eight steps, 154.410 seconds including loading, 67.287 GiB peak allocated and 70.574 GiB peak reserved memory. Frozen audio checks, complete decoding, in-page playback and saved project reopen passed. At 16 kHz mono, the approved WAV and timeline-trimmed MP4 both decode to 82,667 samples. Decoding complete AAC frames (FFmpeg `-flags2 +skip_manual`, removing 1,024 priming samples at 32 kHz before downsampling) yields 82,944 samples including 277 trailing padding samples. Correlation is 0.99993 over the common first 82,667 samples. The project contains one successful job and one result. No TTS or additional inference was used for the playback walkthrough. This is a single-case observation, not a comparative speed claim or validation of arbitrary emotions/casts. Earlier mocked UI fixtures remain explicitly separate.

Input SHA-256: video `eae933bd9477e7a3371f1bba487a17ea8e23dcbd207fa03bb879d6c263f6c3ff`; dialogue `ee2a44a465574301d17f7986e538a50c0c3fe9a373f191e8965e767083787335`. The report's `audioGridAdjustmentSamples=-1` concerns conditioning only; the output receives the original decoded waveform. Original media, report and previews are supplementary PR evidence, not bundled model weights.

## CPU acceptance

```bash
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python -m pytest tests/python/creation/test_audio_performance.py -q
node --test tests/web/creation/audioPerformance.test.ts
```

These checks use HTTP doubles, synthetic silent media and a NumPy tensor substitute. They exercise submission, the dedicated `frozen_audio` multipart field, immutable accepted settings, replay, failure handling, cold project reopen and concurrent-edit choices. They do **not** load model weights or establish real GPU numerical/visual correctness.

The isolated UI fixture `tests/browser/audio_performance_server.py --port 8051` uses only mocked model HTTP. Its `/api/audio-performance-test-seed` endpoint creates a disposable example project (local request header required). Run Vite with `OPENDIRECTOR_API_URL=http://127.0.0.1:8051 npm run dev -- --port 5201`. This fixture produces a green placeholder clip, never a real performance.

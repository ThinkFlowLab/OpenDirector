# Local models

[简体中文](local-models.zh-CN.md)

Open **Settings → Model connections → Local models** on an Apple Silicon Mac
running macOS 15 or later. The application Host must use Python 3.12. Choose a model, inspect the device,
download size and free disk space, then select **Download and start**.

Every model uses the same pinned Python/vLLM/Omni/Metal/PyTorch environment.
The inference environment is separate from the application's Python Host.
On the first deployment, the Host prepares the shared environment. Later
deployments reuse it and download only the selected model's weights and declared
dependencies. Model revisions and the runtime dependency set are recorded.

Cards and deployment details show downloaded bytes, the total including required
models, a percentage and a recent network transfer speed. Cached and resumed
bytes contribute to completion, while network speed measures received bytes.
During startup, the page shows process launch, waiting for loading/service
response, health/model-identity checks and registration, with elapsed time for
the current phase.

Setup runs in the Host and continues after closing Settings or hiding the desktop
window. Canceling setup preserves the download cache; **Resume setup** continues
the same pinned revision. Quitting the application stops setup and owned model
processes. Restarted deployments are shown as stopped until started again.
The CLI keeps a parent-control pipe to its API process. Exiting the launcher
also shuts down the API; exiting the API closes each model supervisor's control
pipe. Shutdown stops models concurrently and allows workers a grace period
before forcing termination. Wait for the launcher to return before starting it
again. Model files and download caches are retained.

Multiple local models can download and run concurrently. Only preparation of the
shared runtime is serialized; after it is ready, each model owns its download,
process and port. Starting or stopping one model leaves the others running. Active
generation, transcription and voice requests prevent stopping that particular
model. Stop idle models when their memory is needed. A crashed service is marked
unavailable rather than being treated as a running model.

After the service reports health and the expected model identity, the application
registers its connection automatically. Select images or TTS in the existing media
model picker. Stopped entries can be started from that picker and become selectable
once ready. Managed connections are edited and removed on the Local models page.
Removing a deployment keeps its cached weights for later setup.

MOSS-TTS-Nano also needs MOSS-Audio-Tokenizer-Nano; both are downloaded. Add a
reference recording in the existing voice library and choose a compatible voice
before synthesizing speech. A `default` voice without reference audio is insufficient.

For recognition, choose **Transcribe speech** on one audio or video asset. The
transcription model is a tool model, separate from speech synthesis. The tool saves
the transcript as UTF-8 text and the original structured response as JSON, including
segment timestamps and speaker information. Tool tasks use the existing project
asset, cancellation and reopening mechanisms.

## Compatibility and diagnostics

The supplied MOSS image, TTS and recognition entries are experimental candidates.
The installer and service checks do not establish perceptual quality, acceptable
latency, or support on 16 GB devices. Verify each model on the intended device
before declaring a supported tier. Local MOSS image generation currently exposes
512×512 and 1024×1024 text-to-image requests, with 50 steps, CFG 3 and flow shift 5.
Image editing is not advertised for these checkpoints.
MOSS image requests allow up to 30 minutes for the synchronous image response.
The optional capability endpoint may return 404 on this pinned Omni version;
that means no capability declaration is available, rather than that image
generation is disabled. Invalid gateway credentials return `local_model_auth`
(403); an authenticated request to a stopped model returns `local_model_stopped`
(503). A timed-out synchronous request has no remote task ID to resume; check
the model log before starting a new attempt.

Initial development checks used a freshly installed shared runtime on one
48 GiB Apple Silicon Mac: MOSS-Image-Base returned a 512×512 PNG with 10 steps,
MOSS-TTS-Nano produced a decodable MP3 from a registered reference recording,
and MOSS-Transcribe-Diarize returned text and timestamped speaker segments from
a short single-speaker recording. The image request reported a peak near
28.2 GiB. SFT, 1024×1024 output, the default 50-step run, multi-speaker accuracy,
and 16 GB hardware still need separate real-device checks. Image weights were
already cached; these checks are not clean-device desktop-installer acceptance.
Nano and Transcribe were also started together and served concurrent real
requests; stopping Transcribe left Nano running. A separate fresh-cache download
checked byte accounting and network speed through the Nano codec dependency.

The Storage and logs disclosure shows the managed directory. The desktop default
is `~/Library/Application Support/OpenDirector/local-inference/`; source/API runs
use `<OPENDIRECTOR_ROOT>/.opendirector/local-inference/`. Logs live in `logs/`.
`runtime.log` diagnoses environment preparation; model-specific logs diagnose
downloads and startup. Disk shortage, interrupted downloads and startup failures
are reported separately.

The first implementation prepares the runtime on demand. It does not yet ship an
Omni runtime inside the desktop installer. A release that claims issue #706's
bundled-runtime acceptance also needs packaged-runtime delivery and clean-device
inference evidence.

## Development and configuration

`packages/core/src/opendirector/domain/local-model-recipes.json` owns the single
runtime pin set, checkpoint revisions, dependencies and launch arguments. The UI
submits recipe IDs; it cannot submit shell commands or arbitrary launch arguments.
`local-models.json` stores deployments and their stable model configuration IDs;
the existing `.opendirector/models.json` stores consumer connections. Never
persist a PID or a port as proof of readiness.

`OPENDIRECTOR_LOCAL_MODELS_ROOT` overrides the managed directory. For development
only, `OPENDIRECTOR_OMNI_PYTHON` can point at an already prepared inference Python.
Its core package versions must match the shared runtime manifest; the application
does not install into or change this external environment.

The installer follows Metal's staged Torch override: install vLLM/Omni/Metal
first, then the pinned MPS Torch build. The vLLM macOS wheel's Torch metadata
pin differs from this build, so pip reports that known conflict after the
override. Combining both installation stages into one resolver request fails.

The Host owns an authenticated loopback gateway and supervised model processes.
The gateway checks the current deployment before forwarding requests, tracks
active calls, and keeps the model's actual service port out of saved connections.
Each Host incarnation rotates gateway credentials. Closing the supervisor's
parent control pipe terminates the model's process group, including workers.

Run the focused checks with:

```sh
.venv/bin/python -m pytest tests/test_local_models.py tests/test_local_inference_transport.py tests/test_speech_transcription.py -q
npm run build
npm run check:i18n
.venv/bin/python scripts/generate_contracts.py --check
```

Transport and supervisor checks need loopback binding and permission to inspect
their own subprocesses. These tests use fake inference and real HTTP/media/assets;
they do not download models or establish GPU compatibility.

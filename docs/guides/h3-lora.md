# H3 LoRA and sampling on a vLLM-Omni connection

[中文](h3-lora.zh-CN.md)

A self-hosted [vLLM-Omni](https://github.com/vllm-project/vllm-omni) MiniMax-H3 or FastH3 video connection can declare the weights its server runs: LoRA adapters such as Pika Flex Turbo, LightX2V Turbo, FlashGen or PAI Acc, and the step count, flow shifts and sampler those adapters require. Every job of that connection sends them: generation nodes and the H3 video tools (Motion poster, Partial reshoot, Video edit, Subtitle erasure). The server stays the authority: it checks each request against the adapter it loaded and rejects a mismatch, and OpenDirector does not re-validate adapter files.

## The declaration

`videoWeights` is an optional field of a video model configuration. Omitted fields send nothing.

| Field | Values | Sent as |
| --- | --- | --- |
| `partition` | `fl2va`, `ref2va`, `combined` | Nothing; the server's `--task-type` |
| `tasks` | subset of `t2va`, `fl2va`, `ref2va` | Nothing; the tasks the active weights serve |
| `delivery` | `request` (default), `server_merged` | `server_merged` sends no `lora` |
| `lora` | one `{name, path, scale}`; `path` is a file on the server, `scale` 0–10 (default 1) | `lora` |
| `numInferenceSteps` | 1–1000 | `num_inference_steps` |
| `flowShift` | above 0 and at most 100 | `flow_shift` |
| `audioFlowShift` | above 0 and at most 100 | `extra_params.audio_flow_shift` |
| `sampler` | `euler`, `res_multistep`, `heun`, `dpmpp_2m` | `extra_params.sampler` |

The adapter is sent as the object `{"name", "path", "scale"}` used by the vLLM-Omni recipe. A declaration holds one adapter: vLLM-Omni documents an array form for several adapters, which OpenDirector has not yet run on a GPU server, so stacking adapters is not offered.

Request fields stay unchanged when the connection has no `videoWeights` and the node has no explicit `seed`. Native H3 sends an explicit seed even without a weight declaration. Base H3 needs no declaration, and OpenDirector does not add `num_inference_steps=50` to its requests. The vLLM-Omni MiniMax-H3 recipe calls the server default a 50-point schedule, and the vLLM-Omni LoRA guide counts `num_inference_steps` as denoising updates (an N-point schedule is N−1 updates), so an explicit 50 may not reproduce the default; this has not been measured.

Legacy FastH3 requests default to 8 steps, guidance 1 and audio shift 3 for multi-asset references, or 20 steps for paired frames. With service-default sampling or the unified H3 interface, OpenDirector leaves the step count, guidance scale, audio shift and sampler to the service. The optional ordinary LoRA is still sent. A FastH3 connection may declare an ordinary `lora` adapter only; every other field (steps, shifts, sampler, delivery, partition, tasks) is refused when the connection is saved, and a generation or a FastH3 video tool task is refused with the same code if the saved declaration was edited by hand.

To compare weight sets on one request, fix the node's `seed` (see [video model capabilities](video-model-capabilities.md)); FastH3 keeps drawing a seed per job.

## In model settings

Open Settings, Model connections, Video model, and manage a vLLM-Omni service. Open the model's capabilities. For a custom deployment that uses the native protocol, choose "Native H3" under "Video interface". Check the inputs, then expand "Output settings" and "H3 weights (LoRA and sampling)". The section appears for MiniMax-H3 and FastH3 models; FastH3 shows the adapter only, and switching a model to FastH3 keeps only its adapter and drops the errors of the fields it hides.

1. For a per-request adapter, enter its name and file path on the server. For a server running [Pika H3 Flex six-step](#pika-h3-flex-six-step-servers), skip the adapter and file preset. Choose the partition and task, enter 6 steps, video shift 12 and audio shift 3, and leave the sampler blank. The label “Server weights” means the request selects no adapter. The server still applies its fixed adapter.
2. The section names the preset the filename matches. "Fill from file name" reads the preset for the path as typed and fills the partition, tasks, steps, shifts, sampler and scale it publishes. The editor locks those fields and Save until the lookup finishes. A filename with a step count outside 1–1000 leaves the fields untouched and shows a warning. A preset that sets a partition keeps the tasks you ticked that the partition serves and clears the others, and a preset task the resulting partition does not serve is left out with the warning that the declared partition differs from the file's. Choosing another partition clears the ticked tasks it does not serve, and tasks outside the chosen partition cannot be ticked. A task outside the partition can only come from a declaration saved by hand: it stays ticked so it can be cleared, and an edit that keeps it is reported in the section with Save disabled. Steps are whole numbers up to 1000, shifts above 0 and at most 100, scales 0–10, adapter names up to 200 characters and file paths up to 4096.
3. The rules listed under the fields explain what the server checks: OpenDirector does not refuse a save for them, and the server decides. The FastH3 warning about an acceleration file is the exception: it names a rule OpenDirector enforces, so that save is refused (`h3_weights_fasth3_family`). Saving also applies OpenDirector's own rules described below, such as tasks within the partition and one partition per address. If the preset and rules cannot be read, the section stays open and says why, and when the first read for a saved declaration fails it shows the reason and "Read again"; when OpenDirector refuses the draft itself, Save stays disabled until it is fixed.
4. Choose "Done" to return to the service form, then "Save service". The canvas model picker shows the model as `MiniMax-H3 · <adapter name> · <n> steps`.
Closing the capability dialog cancels a pending fill. While the service form stays open, reopening the row restores the typed weight and output values, including invalid ones. Closing the dialog during a retry keeps the previous error until a new check succeeds. If you switch back to Auto with unsaved weights, the form checks the current draft even when the saved adapter was Standard. Correct the errors for the indicated model before saving. The same checks apply before you choose “Configure other modalities too”. If the video entry fails, go back, correct the weights for that same service and model, then retry the failed modalities. Entries saved successfully keep their connection. A new video alias on an existing native H3 service keeps the adapter shown for that row unless you select a different one. If the server rejects your draft, reopening the row loads the adapter rules separately so you can edit the rejected values. Saving stays disabled until you correct them. If the first read of saved weights fails or the adapter changes and its rules are unavailable, choose "Read again" before saving the declaration. Once the current adapter's rules are available, a later transient read failure still permits valid edits. Late responses for a previous adapter are ignored. When replacing the only model in a service with a new alias, the new model starts without the previous model’s weight declaration and custom output settings. Configure those fields on the new row if needed.

| Preset | Recognised file | Fills | Rules shown |
| --- | --- | --- | --- |
| Pika Flex Turbo | `pika_h3_flex_turbo_<n>step[_draft\|_hd]_<fl2va\|ref2va>[_lite_rK].safetensors` | partition of the file, `n` steps, flow shift 6 (FL2VA) or 12 (Ref2VA), audio shift 3 | needs a dedicated `--task-type` matching the file; full files raise the LoRA buffer rank to 768 |
| LightX2V Turbo | the nine published `minimax_h3_<fl2v\|ref2v>_turbo_…` files | steps; flow shift 6 for `_768p` files except `8step_v1.2` (12), 12 for the others; audio shift 3; `fl2v` tasks `t2va`, `fl2va` (on a Ref2VA server `ref2va` for `8step_v1.2` and no task for the others); `ref2v` partition and task `ref2va` | path must be the `--lora-path` file; scale multiplies the artifact's alpha; `ref2v` needs `--task-type ref2va`; a Ref2VA server refuses other `fl2v` files; ComfyUI exports are refused |
| FlashGen | `minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors` (T2VA v1); other files named `flashgen` are recognised as FlashGen only | v1: 4 steps, task `t2va` (none on a Ref2VA partition), partition `fl2va` when undeclared; other files: nothing, because the v2 filenames are not published | runtime application only and no stacking; enter a v2 export's scale 1.0, flow shift 12 and audio shift 3 yourself; step execution needs the step count |
| PAI Acc | `MiniMax-H3-<FL2VA\|Ref2VA>-Acc-8Step.safetensors` | partition of the file, 8 steps, flow shift 12, audio shift 3, `euler`, scale 1.0 | refused on a combined server, with step execution, merged application or `tea_cache`; keep the filename |
| Server-fixed schedule | no adapter, a step count | nothing | the server may refuse any `lora` field |
| Custom | any other file | nothing | the server may validate the adapter by its metadata |

`POST /api/model-configs/h3-weights` returns the same preset, prefill and warning codes for a draft connection; it reads nothing from the server and saves nothing.

## Accepted jobs keep their weights

When OpenDirector accepts a job, it saves any nonempty declaration in `h3Weights`. Dispatch checks the task implied by the prepared inputs against this snapshot and builds the request from it. Later connection edits do not change a queued job's limits. Older jobs without a snapshot keep the undeclared behavior.

Only delivery, LoRA, step count, shifts and sampler contribute to the weight identity. A snapshot with only `partition` or `tasks` has no `id` and keeps the same cache and continuation identity as an undeclared connection. Recovery and automatic adoption compare the accepted identity with the current one. If they differ, recovery stops for review and finished results remain candidates.

Accepted tool tasks retain their original connection and limits. A changed weight identity stops the task before execution and asks for a new attempt. OpenDirector will not query or cancel an earlier remote call through the changed connection.

## Several weight sets on one server

Each weight set has its own configuration. To switch between weight sets on one server, add two connections with the same address and model ID. The declared partitions must agree. The canvas picker shows the adapter name and any declared step count. It uses `Server weights` when a declaration names no adapter. Job history shows only the values frozen in `h3Weights`. For a new job with only a partition or task list, the picker and history both show `Server weights`. A job without a saved declaration keeps its original model label. On a fixed six-step deployment, `Server weights` means the request selected no additional adapter.

**Historical four-step experiment.** An earlier Ref2VA server loaded one Pika four-step file with `--lora-backend peft` and request execution. Alternating base and Pika requests with the same seed produced byte-identical outputs within each pair. This observation applies only to that deployment. The six-step Pika H3 Flex setup is described separately below.

## Server prerequisites

- Start the server with `--lora-backend peft` (the default) and runtime application. `--lora-application merged` rejects per-request adapters; declare `delivery: server_merged` for such a server.
- Start it with the `--task-type` you declare as `partition`. Pika Flex Turbo files and the dedicated LightX2V `ref2v` files need a dedicated `--task-type ref2va` or `fl2va` server matching the file.
- Send the adapter's own contract. Pika `pika_h3_flex_turbo_<n>step…` files take `n` steps, flow shift 6 (FL2VA files) or 12 (Ref2VA files) and audio shift 3. The server's flow shift default is 12, so a shift-6 file must declare 6.
- LightX2V Turbo: `path` must be the file the server preloaded with `--lora-path`; keep the published filename.
- A server started with `--step-execution` needs an explicit `numInferenceSteps` for adapters that carry their own schedule.

## Pika H3 Flex six-step servers

For the [Pika H3 Flex six-step adapter](https://github.com/vllm-project/vllm-omni/blob/e0841113be5cff57e77a968ec6f64247b1de8a0e/recipes/MiniMaxAI/MiniMax-H3.md#pika-h3-flex-six-step-adapter), the server loads a fixed adapter directory at startup. Leave the LoRA path and sampler empty. Use the default delivery setting. The server runs six steps with video shift 12 and audio shift 3. You can omit those three fields or declare them explicitly.

| Adapter directory | `partition` | `tasks` | Inputs |
| --- | --- | --- | --- |
| `fl2va/` | `fl2va` | `["t2va"]` | Text only, including text-only continuation. A first or last frame is unsupported. |
| `ref2va/` | `ref2va` | `["ref2va"]` | Reference inputs, including continuation with references. |

Use separate service addresses for the two partitions. For example, the declaration for the text-only server is `{"partition":"fl2va","tasks":["t2va"],"numInferenceSteps":6,"flowShift":12,"audioFlowShift":3}`. Pika Flex Turbo uses a separate adapter file and request format.

## Modes, continuation and reuse follow the weights

The configured inputs, `partition` and `tasks` jointly determine which modes a native H3 connection offers. An FL2VA server serves `t2va` and `fl2va`, a Ref2VA server serves `ref2va`, and a combined server or an undeclared partition serves all three; `tasks` can only narrow that set, and a save that lists a task outside the partition is refused with `h3_weights_task_partition`. First-frame mode is offered for `t2va` (no image) or `fl2va` (one first frame), reference mode for `ref2va` with media or guides, and continuation for `t2va` (cached source alone) or `ref2va` (with additional media). A reference request with only text uses `t2va` when the input settings allow text. A plan that offers only continuation, with or without text, cannot serve a Ref2VA-only declaration. Enable a supported reference input as well, or use a service that accepts T2VA. A submission outside the allowed tasks fails with `h3_weights_task_unsupported`. If no declared task supports continuation, for example when only `fl2va` is allowed, the mode itself is unavailable. Otherwise OpenDirector checks that the node has exactly one continuation source before checking the concrete task for its references. The H3 video tools follow the same set: Motion poster needs `fl2va`, and the native latent-mask edits (Partial reshoot, Video edit, Subtitle erasure) need `t2va`, so a Ref2VA connection does not offer them. Changing only the partition or task list preserves the limits of already accepted jobs and tool tasks. Without a declaration the modes are unchanged.

- The continuation source reuses the server’s cache. It does not require video uploads. To add a picture to a continuation, enable image references on that model. A first-frame slot only accepts a frame in first-frame mode. A disabled upload returns `video_input_media`.
- Continuation requires the previous clip to come from the same weights: its job's frozen identity must equal the connection's current one. A clip from another weight set, including base H3 on the same server, is refused with `h3_weights_continuation_mismatch`, because the server would continue it without complaint.
- One address can declare one `partition`: OpenDirector treats an address as one server, which has one `--task-type`, so native H3 connections to the same address that declare a partition must declare the same one. Connections without a declared partition do not participate in this comparison. Their own `tasks` lists still limit available modes and tools. The server may reject a task outside its `--task-type`. Declaring only `partition` or `tasks` adds no request fields and preserves the weight identity used for continuation and Pipeline reuse. New submissions must still meet the declared restrictions. A conflicting save is refused with `h3_partition_conflict`; FastH3 connections are not compared. To follow a server restarted with another `--task-type`, clear the partition of all but one of its connections, change that one, then declare the new partition on the others. Two URLs that address the same video endpoint share the partition constraint. Hostname case, explicit default ports, trailing slashes and an optional final `/videos` make no difference. Paths are case-sensitive. The model ID does not affect this check. Two different addresses for one server, such as a tunnel and a proxy or a host alias, are not recognised as one server. The other way round, the [video gateway](video-gateway.md) serves several backends from one address and picks them by model ID, and that address still counts as one server: leave the partition of native H3 connections through the gateway undeclared, or connect to each backend at its own address.
- A server with capability discovery (`GET /v1/omni/capabilities`) also reports which tasks its `--task-type` excludes; OpenDirector applies that report and the declared partition together, so either can refuse a task and a declaration never reopens a task the server reports unsupported. The declared partition is the fallback for servers that do not publish one. The loaded adapter and the tasks it serves are not in that report, so they are always declared here.
- A FastH3 connection refuses adapter files named like LightX2V Turbo, Pika Flex Turbo, FlashGen or PAI Acc (`h3_weights_fasth3_family`): the FastH3 checkpoint does not support these acceleration adapters. The settings editor shows a warning when you enter a matching filename.
- A Pipeline reuses a cached step only while the step's frozen weights match its connection's current declaration.
- If the saved LoRA omits `scale`, OpenDirector uses `1.0` without rewriting the file. If any declared task falls outside the partition, the connection offers no native video modes or tools until you correct the declaration.
- These rules apply when a connection is saved. A declaration saved by an earlier version or edited by hand stays readable; submitting a job on it is refused with the code of the per-connection rule it breaks (`h3_weights_task_partition`, `h3_weights_fasth3_family`, `h3_weights_task_unsupported`). The comparison between connections (`h3_partition_conflict`) runs only when a connection is saved: two hand-edited connections to one address with different partitions are not refused at submission, and the server then refuses a task its `--task-type` excludes.

## API and CLI

The model settings API accepts `videoWeights` on `POST /api/model-configs`, `PATCH /api/model-configs/{id}` and per model in `modelOptions` of `POST /api/model-configs/batch` and `POST /api/model-configs/connections`. When every entry of a connection is refused, the response keeps the code `connection_entries_rejected` and lists each entry's own code (such as `h3_partition_conflict`) in `details.rejected`. Omitting the field on an edit keeps the saved declaration; `null` removes it. The model settings section above edits it. The connection form shows each refused entry's own reason. `opendirector model list` and `opendirector model show <id>` print it with the rest of the configuration.

```json
{
  "kind": "video",
  "url": "http://gpu-box:8292/v1",
  "modelId": "MiniMaxAI/MiniMax-H3",
  "connectionType": "self_hosted",
  "protocol": "vllm_omni",
  "videoWeights": {
    "partition": "ref2va",
    "lora": [{"name": "pika-4step", "path": "/models/pika/pika_h3_flex_turbo_4step_ref2va.safetensors", "scale": 1.0}],
    "numInferenceSteps": 4,
    "flowShift": 12,
    "audioFlowShift": 3
  }
}
```

| Code | Meaning |
| --- | --- |
| `h3_weights_invalid` | A cross-field rule failed, or a stored or internal declaration is malformed. Over HTTP a field of the wrong type or range is refused earlier as `invalid_input` |
| `h3_weights_connection` | The model is not MiniMax-H3 or FastH3 on vLLM-Omni |
| `h3_weights_fasth3_sampling` | A FastH3 connection declared more than ordinary adapters |
| `h3_weights_single_model` | One declaration was sent for several models in a batch |
| `h3_weights_fasth3_family` | A FastH3 connection declared a distilled adapter family |
| `h3_partition_conflict` | Another connection to the same address, the video gateway's included, declares another partition |
| `h3_weights_task_partition` | The declared tasks are outside the declared partition |
| `h3_weights_task_unsupported` | The job's task is outside the declared partition and tasks |
| `h3_weights_continuation_mismatch` | The previous clip came from other weights |

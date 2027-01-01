# vLLM-Omni 连接上的 H3 LoRA 与采样

[English](h3-lora.md)

自部署 [vLLM-Omni](https://github.com/vllm-project/vllm-omni) 的 MiniMax-H3 或 FastH3 视频连接可以声明服务端运行的权重：Pika Flex Turbo、LightX2V Turbo、FlashGen、PAI Acc 等 LoRA，以及这些 LoRA 要求的步数、流偏移和采样器。该连接的每个任务都会带上这些字段，包括生成节点和 H3 视频工具（动态海报、局部重拍、视频编辑、字幕擦除）。以服务端为准：服务端按已加载的 LoRA 检查每个请求，不匹配就拒绝；OpenDirector 不重复校验 LoRA 文件。

## 声明内容

`videoWeights` 是视频模型配置的可选字段，未填写的项不发送。

| 字段 | 取值 | 发送为 |
| --- | --- | --- |
| `partition` | `fl2va`、`ref2va`、`combined` | 不发送；即服务端的 `--task-type` |
| `tasks` | `t2va`、`fl2va`、`ref2va` 的子集 | 不发送；当前权重能完成的任务 |
| `delivery` | `request`（默认）、`server_merged` | `server_merged` 不发送 `lora` |
| `lora` | 一项 `{name, path, scale}`；`path` 是服务端上的文件，`scale` 为 0–10（默认 1） | `lora` |
| `numInferenceSteps` | 1–1000 | `num_inference_steps` |
| `flowShift` | 大于 0 且不超过 100 | `flow_shift` |
| `audioFlowShift` | 大于 0 且不超过 100 | `extra_params.audio_flow_shift` |
| `sampler` | `euler`、`res_multistep`、`heun`、`dpmpp_2m` | `extra_params.sampler` |

LoRA 按 vLLM-Omni 部署文档的写法发送对象 `{"name", "path", "scale"}`。一份声明只填一个 LoRA：vLLM-Omni 文档为多个 LoRA 给出了数组写法，但 OpenDirector 还没有在 GPU 服务上跑过，所以暂不提供叠加多个 LoRA。

连接未声明 `videoWeights` 且节点未指定 `seed` 时，请求字段保持不变。即使没有权重声明，原生 H3 也会发送节点明确设置的种子。原版 H3 不需要声明，OpenDirector 也不会在请求中补发 `num_inference_steps=50`。vLLM-Omni 部署文档把服务端默认值称为 50 点采样表，vLLM-Omni 的 LoRA 文档把 `num_inference_steps` 计为去噪更新次数（N 点采样表对应 N−1 次更新），因此显式发送 50 可能与默认采样表不同；这一点尚未实测。

旧版 FastH3 多素材参考请求默认使用 8 步、guidance 1、音频流偏移 3，首尾帧模式默认使用 20 步。选择服务默认采样或统一 H3 接口时，步数、引导强度、音频流偏移和采样器由服务决定，已声明的普通 LoRA 仍会发送。FastH3 连接只能声明一个普通 LoRA，保存连接时填写其他任何字段（步数、流偏移、采样器、加载方式、分区、任务）都会被拒绝；若有人手工改过已保存的声明，生成任务和 FastH3 视频工具任务都会以同一错误码拒绝。

要在同一请求上比较不同权重，请固定节点的 `seed`（见[视频模型能力](video-model-capabilities.zh-CN.md)）；FastH3 仍为每个任务抽取一个种子。

## 在模型设置中填写

打开「设置 › 模型接入 › 视频模型」，管理一个 vLLM-Omni 服务。打开模型能力设置。使用原生协议的自定义部署可在「视频接口类型」中选「H3 原生接口」。核对输入类型，然后依次展开「输出规格」和「H3 权重（LoRA 与采样）」。MiniMax-H3 和 FastH3 模型会显示这一节；FastH3 只显示 LoRA，把模型切换为 FastH3 时只保留其 LoRA，被隐藏字段的错误也一并清除。

1. 按请求选择 LoRA 时，填写名称和服务端上的文件路径。使用 [Pika H3 Flex 六步服务](#pika-h3-flex-六步服务)时，跳过 LoRA 和文件名预设，选择分区和任务，填写 6 步、视频流偏移 12、音频流偏移 3，采样器留空。标签中的「服务端权重」表示请求没有选择适配器，服务仍会使用启动时加载的固定适配器。
2. 这一节会显示文件名匹配到的预设。「按文件名填写」按当前输入的路径读取预设，填入它公布的分区、任务、步数、流偏移、采样器和强度；读取期间暂时锁定字段和保存按钮，填好后仍可修改。文件名里的步数超出 1–1000 时会显示提示，已填的值保持不变。预设设定分区时，已勾选且该分区能服务的任务保留，其余取消；预设中最终分区不能服务的任务不会填入，并提示声明的分区与文件训练时的分区不同。改选分区时，新分区不能服务的已勾选任务会被取消，所选分区以外的任务不能勾选。分区以外的任务只会来自手工保存的声明：它保持勾选以便取消，保留它的修改会在这一节报错，在取消之前无法保存服务。步数为 1–1000 的整数，流偏移大于 0 且不超过 100，强度为 0–10，LoRA 名称最多 200 个字符，文件路径最多 4096 个字符。
3. 字段下方列出的规则说明服务端会检查什么：OpenDirector 不会因为这些规则拒绝保存，由服务端决定是否接受。FastH3 上关于加速 LoRA 文件的提示是例外：它对应 OpenDirector 自己执行的规则，这样的保存会被拒绝（`h3_weights_fasth3_family`）。保存时 OpenDirector 还会检查下文所述的自身规则，例如任务须在分区之内、一个地址只声明一个分区。读取不到预设和规则时，这一节仍然显示并说明原因；已保存声明的首次读取失败时，显示原因和「重新读取」；OpenDirector 拒绝这份草稿本身时，在改正之前无法保存服务。
4. 点击「完成」返回服务表单，再点「保存服务」。画布的模型选择会把它显示为 `MiniMax-H3 · <LoRA 名称> · <n> 步`。
关闭能力设置弹窗会取消待处理的填写。只要不关闭服务表单，重新展开该模型仍能看到权重和输出规格的原始输入，包括未通过校验的值。重试期间关闭弹窗时，会保留上次的错误，重新检查成功后才会解除。只要还有未保存的权重，切回自动识别时就会检查当前草稿，即使之前保存的是标准适配器。请修正提示中对应模型的错误后再保存。点击「同时配置其他模态」前也要通过相同的校验。如果视频项保存失败，请返回同一服务的模型行修正权重，再点「重试失败的模态」。已经成功的模态会保留原连接。在已有的原生 H3 服务中新添视频模型别名时，默认保留该行显示的适配器，也可以单独改选。如果服务端拒绝了草稿，重新展开时会单独读取适配器规则，让你继续编辑被拒绝的值。改正之前仍无法保存。首次读取已保存的权重或切换适配器后，如果当前适配器的规则尚未读到且读取失败，请点「重新读取」。读取成功后才能保存该声明。已读到当前适配器规则时，后续临时读取失败不会阻止保存有效输入。切换适配器后会忽略旧请求的结果。如果用新别名替换服务中唯一的模型，新模型不会继承旧模型的权重声明和自定义输出规格。如需沿用，请在新模型行中重新设置。

| 预设 | 识别的文件 | 填入 | 显示的规则 |
| --- | --- | --- | --- |
| Pika Flex Turbo | `pika_h3_flex_turbo_<n>step[_draft\|_hd]_<fl2va\|ref2va>[_lite_rK].safetensors` | 文件对应的分区、`n` 步、流偏移 6（FL2VA）或 12（Ref2VA）、音频流偏移 3 | 需要 `--task-type` 与文件一致的专用服务；完整版文件会把 LoRA 缓冲秩提高到 768 |
| LightX2V Turbo | 发布的 9 个 `minimax_h3_<fl2v\|ref2v>_turbo_…` 文件 | 步数；`_768p` 文件流偏移 6（`8step_v1.2` 为 12），其他为 12；音频流偏移 3；`fl2v` 任务为 `t2va`、`fl2va`（Ref2VA 服务上 `8step_v1.2` 为 `ref2va`，其他文件不填任务）；`ref2v` 分区和任务为 `ref2va` | 路径必须是 `--lora-path` 文件；强度乘在文件自带的 alpha 上；`ref2v` 需要 `--task-type ref2va`；Ref2VA 服务拒绝其他 `fl2v` 文件；ComfyUI 导出版会被拒绝 |
| FlashGen | `minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors`（T2VA v1）；其他名称含 `flashgen` 的文件只识别为 FlashGen | v1：4 步、任务 `t2va`（Ref2VA 分区上不填任务），未声明分区时填 `fl2va`；其他文件：不填，因为 v2 的文件名没有公布 | 只能运行时加载，不能叠加；v2 导出版的强度 1.0、流偏移 12、音频流偏移 3 需自行填写；分步执行需要填写步数 |
| PAI Acc | `MiniMax-H3-<FL2VA\|Ref2VA>-Acc-8Step.safetensors` | 文件对应的分区、8 步、流偏移 12、音频流偏移 3、`euler`、强度 1.0 | combined 服务、分步执行、合并加载或 `tea_cache` 下会被拒绝；保留文件名 |
| 服务端固定采样 | 不填 LoRA，只填步数 | 不填 | 服务端可能拒绝任何 `lora` 字段 |
| 自定义 | 其他文件 | 不填 | 服务端可能按文件元数据校验 |

`POST /api/model-configs/h3-weights` 为草稿连接返回同样的预设、填写内容和提示代码；它不访问服务端，也不保存任何内容。

## 已受理的任务保留自己的权重

受理任务时，OpenDirector 把非空声明保存到任务参数 `h3Weights`。派发时，系统用这份快照检查实际输入对应的任务类型，并按受理时的设置构建请求。之后修改连接不会改变排队中任务的限制。没有快照的旧任务沿用未声明权重时的行为。

只有影响请求的字段才参与权重标识的计算，包括加载方式、LoRA、步数、流偏移和采样器。只声明 `partition` 或 `tasks` 时，快照不含 `id`，缓存和接续仍沿用未声明时的标识。恢复任务和自动采用结果时，系统会比较受理时和当前的标识。标识变化后，恢复会停下等待确认，已完成的结果留作候选，不会自动替换当前结果。

已受理的工具任务沿用受理时的连接和限制。如果权重标识变了，任务会在运行前停止并提示新建尝试。系统不会通过已更改的连接查询或取消此前发出的远端调用。

## 同一服务上的多套权重

每套权重使用一个模型配置。要在同一服务上切换不同权重，可为同一地址、同一模型 ID 添加两条连接。分区可以不填，填写时须保持一致。画布选择器会显示声明中的 LoRA 名称和步数，未指定适配器时显示「服务端权重」，未指定步数时省略步数。任务记录只显示受理时保存在 `h3Weights` 中的信息。只声明分区或任务时，选择器和新任务的记录都会显示「服务端权重」。没有保存声明的任务仍显示原模型名称。固定六步服务的「服务端权重」仅表示请求未选择额外的 LoRA。

**历史四步实验。** 早期一次测试使用单个 Pika 四步文件、Ref2VA 服务、`--lora-backend peft` 和按请求执行模式。固定种子交替发送原版和 Pika 请求，两次原版输出逐字节相同，两次 Pika 输出也逐字节相同。该结果仅适用于当时的部署。六步 Pika H3 Flex 使用下文的独立配置。

## 服务端前提

- 用 `--lora-backend peft`（默认）和运行时加载启动服务。`--lora-application merged` 会拒绝按请求选择 LoRA；这种服务请声明 `delivery: server_merged`。
- 启动时的 `--task-type` 与声明的 `partition` 一致。Pika Flex Turbo 文件和 LightX2V 的 `ref2v` 专用文件需要与文件一致的专用 `--task-type ref2va` 或 `fl2va` 服务。
- 按 LoRA 自己的约定发送。Pika `pika_h3_flex_turbo_<n>step…` 文件使用 `n` 步，流偏移 6（FL2VA 文件）或 12（Ref2VA 文件），音频流偏移 3。服务端的流偏移默认是 12，所以流偏移为 6 的文件必须声明 6。
- LightX2V Turbo：`path` 必须是服务端用 `--lora-path` 预加载的那个文件，并保留发布时的文件名。
- 用 `--step-execution` 启动的服务，对自带采样表的 LoRA 需要显式声明 `numInferenceSteps`。

## Pika H3 Flex 六步服务

使用 [Pika H3 Flex 六步适配器](https://github.com/vllm-project/vllm-omni/blob/e0841113be5cff57e77a968ec6f64247b1de8a0e/recipes/MiniMaxAI/MiniMax-H3.md#pika-h3-flex-six-step-adapter)时，服务在启动时从目录加载固定适配器。请留空 LoRA 路径和采样器，保留默认发送方式。服务运行 6 步，视频偏移量为 12，音频偏移量为 3。这三项可以省略，也可以按上述值填写。

| 适配器目录 | `partition` | `tasks` | 输入 |
| --- | --- | --- | --- |
| `fl2va/` | `fl2va` | `["t2va"]` | 仅文生视频和纯文本接续，不支持首帧或尾帧。 |
| `ref2va/` | `ref2va` | `["ref2va"]` | 参考素材生成及带参考的接续。 |

两个分区分别使用不同的服务地址。文生视频服务的声明示例为 `{"partition":"fl2va","tasks":["t2va"],"numInferenceSteps":6,"flowShift":12,"audioFlowShift":3}`。Pika Flex Turbo 使用单独的适配器文件和请求格式。

## 模式、接续与复用跟随权重

原版 H3 连接提供哪些模式，由输入设置、`partition` 和 `tasks` 共同决定。FL2VA 服务提供 `t2va` 和 `fl2va`，Ref2VA 服务提供 `ref2va`，combined 服务或未声明分区时三种都提供；`tasks` 只能在此基础上缩小，保存时列出分区以外的任务会被拒绝，错误码 `h3_weights_task_partition`。首帧模式对应 `t2va`（无图片）或 `fl2va`（一张首帧），带素材或导帧的参考模式对应 `ref2va`，接续对应 `t2va`（只有缓存来源）或 `ref2va`（另带素材）。输入设置允许纯文字时，参考模式下仅输入文字会使用 `t2va`。只启用接续或只启用纯文字和接续时，无法在仅支持 Ref2VA 的服务上接续。请同时启用受支持的参考输入，或改用支持 T2VA 的服务。实际任务超出范围时，提交会返回 `h3_weights_task_unsupported`。如果所有可用任务都不支持接续（例如只允许 `fl2va`），则接续模式本身不可用。若支持接续，OpenDirector 会先检查是否恰好有一个接续来源，再根据参考素材检查实际任务。H3 视频工具遵循同一范围：动态海报需要 `fl2va`，原版的潜变量蒙版编辑（局部重拍、视频编辑、字幕擦除）需要 `t2va`，所以 Ref2VA 连接不提供这些工具。只修改分区或任务列表时，已受理的生成任务和工具任务仍使用原来的限制。没有声明时模式不变。

- 接续来源使用服务端缓存，无需开启视频上传。想在接续时另加图片，请在该模型的输入设置中启用图片参考。首帧槽位只用于首帧模式。提交未启用的参考素材会返回 `video_input_media`。
- 接续要求上一段视频来自同一套权重：其任务固定下来的标识必须与连接当前的标识相同。来自另一套权重的视频，包括同一服务上的原版 H3，会被拒绝，错误码 `h3_weights_continuation_mismatch`；否则服务端会照常接续而不提示。
- 一个地址只能声明一个 `partition`：OpenDirector 把一个地址视为一台服务，而一台服务只有一个 `--task-type`，所以地址相同且声明了分区的原版 H3 连接必须声明相同的分区。未声明分区的连接不参与比较，但其自身声明的 `tasks` 仍会限制可用模式和工具。服务端可能拒绝超出其 `--task-type` 范围的任务。只填 `partition` 或 `tasks` 不会增加请求字段，也不改变接续和 Pipeline 复用所依据的权重标识。新提交仍须满足声明的限制。冲突的保存会被拒绝，错误码 `h3_partition_conflict`；FastH3 连接不参与比较。服务改用另一个 `--task-type` 重启后，先清除其中除一个以外所有连接的分区，修改这一个，再在其他连接上声明新分区。指向同一视频接口的地址共用分区限制。比较时忽略主机名大小写、显式默认端口、结尾斜杠和可选的末段 `/videos`。路径区分大小写，模型 ID 不参与比较。同一台服务的两个不同地址（例如隧道和代理，或主机别名）不会被识别为同一台服务。反过来，[视频转发层](video-gateway.zh-CN.md)用一个地址按模型 ID 分流到多个后端，这个地址仍算作一台服务：经转发层接入的原版 H3 连接请不要声明分区，或改为分别连接各后端自己的地址。
- 支持能力发现（`GET /v1/omni/capabilities`）的服务也会报告其 `--task-type` 排除了哪些任务；OpenDirector 同时应用该报告和声明的分区，两者任一都可以拒绝任务，声明不会重新放开服务报告为不支持的任务。声明的分区用于没有发布分区信息的服务。已加载的 LoRA 及其可服务的任务不在该报告中，因此始终在这里声明。
- FastH3 连接拒绝按 LightX2V Turbo、Pika Flex Turbo、FlashGen 或 PAI Acc 命名的 LoRA 文件（`h3_weights_fasth3_family`）：FastH3 的检查点不支持这些加速 LoRA。设置页在填入这类文件时就会提示。
- 流水线只有在步骤固定下来的权重与其连接当前的声明一致时，才复用缓存的步骤。
- 读取配置时，省略的 LoRA 强度按 `1.0` 处理，原文件保持不变。如果声明包含分区外的任务，这条连接不会提供视频生成模式或工具。可在设置里更正声明。
- 这些规则在保存连接时检查。旧版本保存的或手工改过的声明仍可读取；在其上提交任务时，按它违反的单个连接规则返回对应错误码（`h3_weights_task_partition`、`h3_weights_fasth3_family`、`h3_weights_task_unsupported`）。连接之间的分区比较（`h3_partition_conflict`）只在保存连接时进行：手工改成同一地址、不同分区的两个连接在提交时不会被拒绝，服务端会拒绝其 `--task-type` 排除的任务。

## API 与命令行

模型设置 API 在 `POST /api/model-configs`、`PATCH /api/model-configs/{id}` 中接受 `videoWeights`，在 `POST /api/model-configs/batch` 和 `POST /api/model-configs/connections` 中按模型写在 `modelOptions` 里。一个连接的所有条目都被拒绝时，响应的错误码仍是 `connection_entries_rejected`，并在 `details.rejected` 中列出每个条目自己的错误码（例如 `h3_partition_conflict`）。编辑时省略该字段保留原声明，传 `null` 删除。上文的模型设置区块可以编辑它。连接表单会显示每个被拒绝条目自己的原因。`opendirector model list` 和 `opendirector model show <id>` 会和其他配置一起输出它。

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

| 错误码 | 含义 |
| --- | --- |
| `h3_weights_invalid` | 跨字段规则不满足，或已保存、内部传入的声明格式无效；经 HTTP 提交时，字段类型或取值范围不对会先以 `invalid_input` 拒绝 |
| `h3_weights_connection` | 该模型不是 vLLM-Omni 上的 MiniMax-H3 或 FastH3 |
| `h3_weights_fasth3_sampling` | FastH3 连接声明了普通 LoRA 以外的内容 |
| `h3_weights_single_model` | 批量保存时同一份声明发给了多个模型 |
| `h3_weights_fasth3_family` | FastH3 连接声明了蒸馏加速类 LoRA |
| `h3_partition_conflict` | 同一地址（包括视频转发层的地址）的另一个连接声明了不同的分区 |
| `h3_weights_task_partition` | 声明的任务不属于声明的分区 |
| `h3_weights_task_unsupported` | 任务不在声明的分区和任务范围内 |
| `h3_weights_continuation_mismatch` | 上一段视频来自另一套权重 |

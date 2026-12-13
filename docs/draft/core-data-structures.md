# 核心数据结构设计

本文将[核心对象与公共操作契约](core-objects-and-operation-contracts.md)及[素材、节点版本与参考状态规则](canvas-assets-reference-version-design.md)落实为逻辑对象、字段、关联和校验约束，供 M0 后续 Schema 及存储实验使用。

状态：逻辑结构设计 v1，配合 [M0 详细设计基线](../architecture/m0-detailed-design.md)使用。已形成 M0 完整工程、六类节点、四类编辑文档及相关历史/任务/素材的 Schema，代表命令与存储/媒体实验通过，见退出报告。正式应用实现按后续阶段推进；物理布局见[本地运行与存储](../architecture/local-runtime-and-storage.md)。

M2 四类基础节点的绑定与草稿按[详细设计](../architecture/basic-node-contracts.md)演进：文本使用统一 text 绑定，其他媒体绑定明确可空配置身份；首次正式结果登记固定方式。Node v2、工程 formatVersion=2 及 SQLite v3 已在节点公共基础接通。本页旧绑定表保留为 v1 基线；草稿与内容操作按对应阶段开放。

## 1 建模约束与通用类型

- 一个工程只有一个画布工作区，保留画布系统，不建立 Canvas 实体或 `canvasId`。
- 采用 `Node` 作为本草案中的节点名称，对应此前文档中的 CanvasItem；不另建一种并行节点身份。
- 每份生成配置和编辑文档由节点独占；素材结果归属来源节点，其他位置通过引用使用。
- 当前配置、当前采用、结果历史和实际执行快照分别保存。切换历史结果只改变当前采用。
- 任务接受时固定输入，有效结果默认自动采用；条件变化时保留结果及原因。
- 节点类型可扩展，六类为首期内置类型；类型定义及专属 Schema 集中注册，公共机制不使用固定六类名单作为扩展上限。

| 通用类型 | 草案定义 |
| --- | --- |
| Id | 小写规范 UUID 字符串；示例使用确定的 UUID，正式创建使用 UUID v4 |
| Revision | 从 1 开始的单调整数，用于可变对象修改校验 |
| Counter | 从 0 开始的单调整数，用于选择、执行请求和变更游标 |
| Timestamp | UTC ISO 8601 字符串 |
| Fingerprint | `sha256:` 加 64 位小写十六进制，表示内容或规范化输入摘要 |
| MediaKind | `text`、`image`、`video`、`audio` |
| NodeKind | 已注册类型的稳定标识；首期内置 text/image/video/audio/subject/timeline，可增加导演台等类型 |
| AssetRef | `{assetId, kind, fingerprint}`，固定一份内容 |
| ObjectVersion | `{objectType, id, revision}`，校验某个当前对象 |

跨入口传输整数限定在可精确表达的安全范围，超限明确拒绝，不静默损失精度。时长和帧率分别表达；媒体事实保留原始时间基准，时间线及字幕使用每秒 35,280,000 ticks，算法、支持帧率及待验证精度见[时间与编辑文档](../architecture/media-time-and-documents.md)。

所有当前业务对象有 `id`、`projectId`、`schemaVersion`。可变对象另有 `revision`、`createdAt`、`updatedAt`；不可变历史记录有 `createdAt`，没有可被覆盖的数据修订入口。Project 的工程身份由自身 `id` 表达，不重复保存 `projectId`。

## 2 对象关系与归属数量

```mermaid
flowchart TD
    P[Project] --> N[Node]
    P --> A[Asset 素材目录]
    N --> S[GenerationSpec 0..1]
    N --> D[EditorDocument 0..N]
    N --> V[ResultVersion 0..N]
    N -->|当前采用| V
    V -->|固定内容| A
    S --> R[Reference 0..N]
    R -->|跟随当前内容| N
    J[Job] --> I[InputSnapshot]
    I -->|实际输入| A
    V -->|执行依据| I
    D -->|明确用材| A
```

每个媒体节点最多拥有一份当前 GenerationSpec；历史生成参数保存在执行快照中，不为每次生成复制一份活动配置。一个节点可以拥有多份编辑文档，以支持不同编辑工具；主体和时间线各自有一份主文档，字幕是时间线节点拥有的附属文档。

节点对配置、主文档的绑定与被绑定对象的 `ownerNodeId` 必须相互一致。其他媒体编辑文档按 `ownerNodeId` 查询，不在节点中再维护一份可能失配的完整文档列表。节点版本同样按 `nodeId` 查询，节点只保存当前版本身份。

素材的 `originNode` 是历史来源，不是要求源节点存活的外键。ResultVersion 的 `nodeId` 是该条节点历史的归属；提取历史素材到新节点时，两者可以不同，但必须标为引用结果。

## 3 Project 与工程状态

### Project

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| id | Id | 稳定工程身份 |
| schemaVersion | 整数 | 当前对象结构版本，草案为 1 |
| revision | Revision | 工程名称等元信息修订，不因每次节点移动而强制增长 |
| name | 字符串 | 非空显示名称，重命名不改变身份 |
| createdAt / updatedAt | Timestamp | 创建及元信息更新时间 |

工程内各类记录分别有业务拥有者。读取及测试可汇总为 ProjectState，逻辑字段为 `formatVersion`、`project`、`changeCursor`、`nodes`、`groups`、`assets`、`resultVersions`、`generationSpecs`、`references`、`editorDocuments`、`documentVersions`、`inputSnapshots`、`jobs`、`adoptionRecords`。

ProjectState 是快照或传输组织方式，不新增领域实体，也不要求持久化为一个大 JSON 文件。`changeCursor` 表示已提交工程变更位置，与 Project 元信息 revision 区分。ViewState 和本机模型凭证不混入创作输入。

## 4 Node、绑定与选择

### 公共字段

| 字段 | 类型 | 约束与职责 |
| --- | --- | --- |
| id / projectId / schemaVersion / revision | 通用字段 | 稳定身份、工程归属及当前对象修改版本 |
| kind | NodeKind | 节点类型明确，不依据当前素材扩展名推断 |
| title | 字符串 | 显示名称，不参与参考内容比较 |
| presentation | 结构 | `x`、`y`、`width`、`height`、`zIndex`、`groupId`、`visible`；数值有限且尺寸为正 |
| locked | 布尔值 | 内容锁定，禁止配置、文档、参考、采用及删除；允许移动等展示调整 |
| binding | 类型明确的联合结构 | 见下表；不会因选择旧素材自动转换角色 |
| currentResultVersionId | Id 或 null | 当前采用的结果，存在时必须属于本节点 |
| selectionRevision | Counter | 当前结果选择的变化序号，历史切换不回退此序号 |
| runEpoch | Counter | 以该节点为采用目标的已接受创作请求顺序，防止旧任务晚到覆盖 |
| createdAt / updatedAt | Timestamp | 节点记录时间 |

### binding

| role | 字段 | 适用范围 |
| --- | --- | --- |
| `empty` | 仅角色 | 四类媒体节点的空白状态 |
| `material` | 仅角色 | 四类媒体节点，素材从当前 ResultVersion 解析，不重复保存 `assetId` |
| `generation` | `generationSpecId` | 四类媒体节点，配置可以尚未选模型或尚未就绪 |
| `editor` | `documentId` | 声明为文档编辑角色的节点；首期用于主体和时间线，必须绑定该类型声明允许的独占主文档 |

当前结果类型按节点类型定义中的允许素材类型校验。首期四类媒体节点的结果与自身类型一致，时间线节点可以采用渲染的 video 结果；这两种规则不写成覆盖所有未来节点的硬编码判断。主体通过槽位文档解析参考内容，首期不要求单一结果素材。新文档节点可复用 editor 绑定，专属字段进入独占文档；主文档 kind 和输入解析由类型定义声明。

正式类型定义、Schema 组合、未知类型处理及导演台扩展示例见[节点类型扩展契约](../architecture/m0-detailed-design.md#节点类型扩展契约)。当前六类 Schema 是该版本的支持范围，不表示长期类型集合封闭；不能通过放宽为任意字符串或任意 JSON 取消结构与归属校验。

`revision` 覆盖节点本身的修改；`selectionRevision` 专门表达采用意图，不能由 revision 推断。切换到任何已存在结果都只更新当前选择及相关版本，不修改配置、参考、文档或快照。用新的 operationId 显式重新选择同一结果也增长选择序号；同 operationId 重放仍只处理一次。

Group 是工程内布局对象，建议包含 `id`、`projectId`、`revision`、`title`、`parentGroupId` 和布局信息。Node.groupId 及 Group.parentGroupId 必须指向同工程分组，层级无环。组关系不改变节点及素材所有权。

## 5 Asset 与固定素材引用

| 字段 | 类型 | 约束与职责 |
| --- | --- | --- |
| id / projectId / schemaVersion | 通用字段 | 具体素材身份 |
| revision | Revision | 名称等允许修改的元信息修订，不表示内容被替换 |
| kind | MediaKind | 由实际内容确定 |
| name | 字符串 | 当前显示名称；历史名称在快照中独立记录 |
| fingerprint | Fingerprint | 文件或正式文本内容指纹，登记后不改变 |
| storageKey | 工程内相对键 | 由存储层产生，例如 `assets/<assetId>`；不接受任意外部路径作为工程身份 |
| metadata | 按 kind 区分的结构 | MIME、字节数、尺寸、时长、帧率、音轨、采样率等已探测事实 |
| provenance | 来源结构 | 见下文，内容来源登记后保持稳定 |
| createdAt / updatedAt | Timestamp | 素材登记及可变元信息时间 |

`provenance` 包含 `sourceKind`（upload/manual/generated/edited/rendered）、`originNode:{nodeId,kind,titleAtCreation}`、`operationId`、可选 `jobId` 和 `inputSnapshotId`、`sourceAssets:AssetRef[]`。从外部导入时可附声明的来源说明，但不能冒充本机已经执行的任务。

AssetRef 固定内容身份，不携带 Asset 名称修订号。快照需要保留当时名称时另存名称，不因素材改名使已固定引用失效。修改实际文本或媒体内容创建新 Asset；允许底层按字节去重，但不合并不同的来源身份。

metadata 的共同部分为 `mimeType`、`sizeBytes`；image 有 width/height，video 有 width/height、duration、frameRate、hasAudio，audio 有 duration、sampleRate、channels，text 有 encoding 和 format。帧率建议 `{numerator,denominator}`。媒体时长可以保留 `{ticks,ticksPerSecond}` 探测表示；这不决定时间线的统一刻度。

## 6 ResultVersion 与采用记录

ResultVersion 是不可变结果记录，建议所有节点素材历史统一使用该名称，包含上传和手动结果，不限于模型生成。

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| id / projectId / schemaVersion / createdAt | 通用字段 | 不可变记录身份及时间 |
| nodeId | Id | 本条历史的所属节点，历史保留时允许该节点已删除 |
| sequence | 正整数 | 节点内唯一的历史序号，选择旧版本不重新编号 |
| kind | 枚举 | uploaded/manual/generated/edited/rendered/referenced |
| asset | AssetRef | 结果内容；可用性校验及登记先于正式结果发布 |
| operationId | Id | 产生该历史记录的业务操作 |
| jobId / inputSnapshotId | Id 或 null | 执行产物必须有对应任务及输入依据 |
| outputIndex | 非负整数或 null | 任务内稳定候选顺序，不采用下载完成先后 |
| sourceResultVersionId | Id 或 null | 复制或提取的历史来源，用于 referenced 结果 |

uploaded/manual/generated/edited/rendered 结果的素材来源应与产出节点一致；referenced 结果允许引用其他来源节点的素材，保留原 provenance。提取后再次生成的新 Asset 和 ResultVersion 归属新节点。

ResultVersion 不保存会反复改动的 `isCurrent`；当前指针仅在 Node 中。候选与历史是查询用途：一个曾采用版本后来被切走仍是有效历史，不能将其原采用事实抹去。

AdoptionRecord 是独立的不可变采用决策，包含 `id`、`projectId`、`nodeId`、`operationId`、`jobId?`、`resultVersionId`、`mode:auto|explicit`、`outcome:adopted|retained`、`previousResultVersionId`、`selectionRevisionBefore/After`、`reasons[]`、`createdAt`。后续明确采用保留结果会新增记录，不改写此前未采用原因。具体保留原因使用结构化标识。

## 7 GenerationSpec 与 Reference

### GenerationSpec

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| id / projectId / schemaVersion / revision / 时间 | 通用字段 | 当前可变配置 |
| ownerNodeId | Id | 唯一所属媒体节点，与 Node.binding 相互匹配 |
| kind | MediaKind | 与所属节点类型一致 |
| promptParts | 有序结构数组 | `{type:text,text}` 或 `{type:reference,referenceId}`；完整 prompt 为查询投影，不另存第二份正文 |
| modelBinding | 结构或 null | 本机模型配置身份、模型及能力选择；null 允许保存未就绪草稿 |
| parameterSchemaKey | 字符串或 null | 对应能力参数 Schema 的稳定身份及版本 |
| parameters | 受 Schema 校验的对象 | 供应方差异由能力目录约束，不是允许任意业务字段的万能对象 |

Reference 建议字段为 `id`、`projectId`、`schemaVersion`、`revision`、`targetSpecId`、`sourceNodeId`、`binding:follow_current`、`role`、`order` 及时间。role 至少覆盖普通参考、首帧、尾帧和续接等实际能力；不支持的用途由能力校验拒绝。

order 仅为后端分配的只读添加序号，供展示和稳定枚举使用，不代表用途，也不参与历史输入匹配。来源、用途和实际素材相同的参考，删除重加后仍可匹配历史输入。

Reference 记录放在独立集合。目标配置的引用新增或删除时，同时增加 GenerationSpec.revision，令其代表该配置及参考集合的创作意图变更。Reference 自身 revision 用于单条修改检查；两者在同次提交中更新。

promptParts 中的引用必须属于该 GenerationSpec。Reference 可以先指向尚无产物的现存节点，执行时再检查来源是否可用。来源主体需要展开为主素材、辅助图或声音等实际输入；展开记录属于 InputSnapshot，不回写为另一套当前引用。

## 8 EditorDocument 及六类节点适配

EditorDocument 是当前可变文档，字段为 `id`、`projectId`、`schemaVersion`、`revision`、`ownerNodeId`、`kind`、`data`、时间。data 按 kind 使用明确结构和校验器；不把所有编辑工具的参数混放进 Node。

| 文档 kind | 最小 data 语义 |
| --- | --- |
| `subject` | 描述、主素材、辅助素材列表及声音槽位，槽位使用 AssetRef |
| `media_edit` | 操作身份及参数 Schema 版本、显式源素材、可选裁剪或选区、具体参数 |
| `timeline` | 时间基准、输出尺寸及帧率、画面及音频轨、片段、字幕文档关联 |
| `subtitle` | 时间基准、条目 ID、文本、起止时间、样式、字体引用及来源 |

图片、视频、音频节点按需要拥有 media_edit 文档；主体和时间线各自绑定主文档。字幕文档与所属时间线文档的 ownerNodeId 相同，不跨节点共享可变字幕文档。

时间线片段至少有稳定 ID、固定 AssetRef、明确源区间或图片停留、速度、音量及静音；音频另有位置。时间值使用统一整数刻度，具体区间、舍入及文档结构见[时间与编辑文档](../architecture/media-time-and-documents.md)，真实处理精度仍待媒体实验。媒体编辑、时间线及字幕操作在 M5 至 M7 细化；主体完整操作后续独立扩展，不作为当前阶段前置条件。

文档修订及恢复需要不可变的 DocumentVersion 依据，可包含 `id`、`projectId`、`documentId`、`ownerNodeId`、`kind`、`documentRevision`、`data`、`operationId`、`createdAt`；这是文档历史，不是 ResultVersion。具体何种保存需要归档及历史保留范围见建议默认值。执行快照始终保存实际使用的完整文档数据，不依赖当前文档或历史归档仍存活。

应用历史媒体结果只更新 Node 的采用选择，不恢复 EditorDocument。当前编辑器载入当前文档及其显式来源；需要基于历史素材重新编辑时，通过明确命令调整或创建文档。

## 9 InputSnapshot、Job 与自动采用

### InputSnapshot

快照是不可变记录，包含 `id`、`projectId`、`schemaVersion`、`operationId`、`jobKind`、`targetNode`、`configuration`、`resolvedInputs`、`inputFingerprint`、`fingerprintVersion`、`adoptionGuard` 和 `createdAt`。正式摘要版本为 input-v1，合成和真实工程样例均已按此声明验证。

- targetNode 保存接受时节点身份、类型及名称等来源事实，来源节点删除不使快照失效。
- configuration 为明确联合：generation 保存当时配置与模型公开执行描述；media_edit 保存实际文档；timeline_render 保存时间线、字幕、样式及字体依据。凭证不进入快照。
- resolvedInputs 保存参考 ID、来源节点及所选版本、实际 AssetRef、用途、顺序、主体槽位、媒体事实和必要传输含义。sourceTrace 的对象 revision 仅用于追溯，不直接判定内容变化。
- inputFingerprint 基于规范化的实际输入、参数、模型执行含义和必要文档内容计算；排除布局、名称、操作 ID、时间、凭证和采用计数。语义投影、JCS 规范化及参考比较见[详细设计基线](../architecture/m0-detailed-design.md)。
- adoptionGuard 保存目标 `selectionRevision`、本次 `runEpoch` 以及相关配置、引用和文档的 ObjectVersion；不加入无关编辑文档或上游节点的纯布局修订。

### Job

| 字段组 | 最小结构 |
| --- | --- |
| 身份及目标 | 通用字段、operationId、targetNodeId、kind、executorKey、inputSnapshotId |
| 执行 | status、phase、进度、acceptedAt、startedAt、finishedAt |
| 远端证据 | submission 状态、remoteTaskId、必要检查点、结构化 error、恢复依据 |
| 输出 | 按 outputIndex 排序的 `{asset,resultVersionId,technicalCheck}` 列表 |
| 取消 | cancelRequested 及远端取消的独立观察状态 |

status 使用 queued/running/succeeded/failed/cancelled/interrupted。submission 分别表达 not_submitted/submitting/accepted/unknown，不把远端未知等同于可安全重试。采用结果从 AdoptionRecord 查询，不在多个位置维护可独立修改的 adopted 布尔值。

### 接受与采用检查

1. 接受新任务时，在同次提交中增加目标 Node.runEpoch、固定输入及采用依据，建立操作到任务的映射。新计数使该目标旧任务失去默认自动采用资格，旧任务仍可产生有效保留结果。
2. 完成时登记有效素材及 ResultVersion，按稳定输出顺序选择首个有效候选。
3. 目标必须仍存在且允许采用，selectionRevision 和 runEpoch 满足接受依据，相关配置、引用及文档的创作版本未改变，当前实际输入仍匹配本次快照。
4. 检查和修改当前选择在同一次正式提交中协调。满足条件则更新 currentResultVersionId、selectionRevision 和 Node.revision，并保存采用记录；否则保留结果及原因。
5. 节点移动、改名只改变通用修订，不改变选择和执行顺序，不因此阻止采用。用户切换目标历史版本即使又切回，也有选择计数证据，不被后台悄悄覆盖。

上游 A 从 A1 切到 A2 再回到 A1 时，连线只根据当前实际内容重算，不受选择计数影响；目标节点 B 的选择计数用于保护 B 的后续采用意图。两类比较不混用。

## 10 ViewState、依赖与删除

ViewState 按 `projectId + clientId` 保存视口、选区、活动面板和编辑器、播放头及未提交草稿。草稿具有基线对象或结果版本，工程刷新不覆盖用户输入。它不是第二份可写工程，不参与生成参考解析。

素材使用查询从当前 ResultVersion、文档、任务快照、保留历史及撤销记录汇总。记录使用位置和历史用途，不能只统计画布可见节点。具体依赖索引是可重建投影或提交时维护的数据，由存储设计确定。

删除节点原子移除当前 Node、独占配置及文档，并解除当前节点级关系；其他文档固定用材及历史快照保留。历史记录中的来源、ownerNodeId 或 nodeId 不要求仍有活动节点；当前 GenerationSpec 和 EditorDocument 则必须有现存 owner。结果归属不转移，缺失目标任务输出从工程素材与任务入口发现。

撤销可保留删除前快照，但不会把节点继续留在当前集合。恢复对象需校验旧命令及版本不能覆盖新状态；对象修订和选择计数不得因恢复回退复用。具体撤销记录格式另由操作历史设计确定。

## 11 默认行为

锁定与手动文本行为已由用户确认；历史保留及文档归档使用以下实施默认值：

| 项目 | 默认值 |
| --- | --- |
| 锁定 | 保护内容、配置、参考、文档、采用及删除；允许读取、定位、移动等展示调整及明确解锁。后台任务可继续产出，完成时仍锁定则保留候选 |
| 手动文本 | 编辑输入是草稿；明确保存时创建新文本 Asset 和 ResultVersion，再采用。仅输入不改变下游可引用的正式文本，不按每个按键创建版本 |
| 历史保留 | 默认保留结果和必要输入；只在明确清理操作中按依赖预览删除，不按固定天数自动回收 |
| 文档归档 | 正式保存形成文档修订记录，草稿输入不逐字归档；对执行所用文档始终固定完整快照 |

文本相同正文正式保存返回 noChange；文档相同规范化内容同样不制造修订。契约采用 JSON Schema Draft 2020-12，工程采用 SQLite 与不可变素材文件，时间刻度及本机进程分工见详细设计；其故障和真实媒体行为需通过后续实验验证。

## 12 样例与后续校验

- [工程结构样例](examples/core-project.example.json)：A、B 两个节点、四份素材、结果历史、当前编辑文档、生成参考、J1/J2 快照及采用记录；采用 R14 的当前选择。
- [参考阶段样例](examples/reference-version-stages.example.json)：R01 至 R14 的操作、当前选择和预期线型；C/P/V 分支与既有设计文档继续配合校验。

样例中的素材为合成描述，指纹由固定示例字节产生，并未提供真实媒体文件；它们验证结构和关系，不代表通过媒体探测或可播放性检查。样例中的任务均为模拟事实，不接入真实模型。

临时样例生成与检查脚本检查早期 A/B 图的身份及归属、当前选择、固定引用、任务与结果、文档修订、采用序号和提取来源；四个非法变体分别触发约束，R01 至 R14 预期与快照一致。该脚本不代替正式 Schema 校验器。六类节点及其余文档已通过补充完整工程和 check_m0_project.py 验证，实际阶段执行由 check_m0_storage.py 验证。

正式校验至少覆盖：工程内身份唯一；引用存在且类型正确；配置和文档 owner 唯一；选择属于本节点；产出来源与任务匹配；引用提取不篡改来源；历史引用可保留已删除节点身份；当前配置不得悬空；旧快照不可变；R01 至 R14 的线型符合实际素材；自动采用与历史选择保护分别成立。

[正式声明](../../packages/contracts/schema/README.md)已覆盖 M0 完整 ProjectState、素材、结果、任务和四类文档，补充[完整六类节点工程](../../packages/contracts/examples/complete-project.example.json)。K01 至 K09 代表操作、实际 R01 至 R14、存储中断、真实媒体及重开实验已通过；具体验收边界见退出报告。临时参考实现不代替后续正式业务模块。

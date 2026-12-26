# 技能库契约

[English](skill-library.md)

全局技能库与单个工程解耦，用于保存可复用的技能。它在现有全局素材库、主体库和音色库旁提供三层发现/导入来源、不可变用户版本、只读预检与导出、幂等管理操作以及独立的应用级存储。

服务实现在 `packages/core/src/opendirector/application/library/skill_library.py`，领域契约在 `packages/core/src/opendirector/domain/creation/library_skills.py`，技能包契约解析在 `packages/core/src/opendirector/domain/creation/skill_contract.py`，存储适配器在 `packages/core/src/opendirector/infrastructure/skill_library_store.py`，HTTP 路由在 `apps/api/src/opendirector_api/skills.py`。应用层通过 `ports/gateway.py` 声明的 `skill_library` 端口访问存储，不直接 import infrastructure。生成的契约产物为 `apps/web/src/contracts/creation.schema.json` 与 `apps/web/src/contracts/generated.ts`。

## 来源与优先级

| 来源 | 位置 | 编辑能力 |
| --- | --- | --- |
| `builtin` | 随程序发布的 `packages/agent/skills/`（或安装后的内置资源目录） | 只读 |
| `user` | 应用级技能库存储中的条目 | 导入、更新、复制、导出、删除、确认脚本 |
| `project` | 来自工程目录 `<project>/.opendirector/skills/`（`layer=project`）与仓库数据目录 `<repository>/.opendirector/skills/`（`layer=workspace`）的覆盖层 | 只读发现、确认脚本 |

生效优先级为 `project > workspace > user > builtin`。多个层出现相同规范名称时，只有最高优先级的条目进入生效列表；低层条目不在生效列表中重复出现，并通过 `shadowedSources` 与 `shadowedLayers` 标明被覆盖来源。API 以 `source=project` 暴露两种只读工程层，用 `layer` 区分工程目录与工作区目录。只读发现完全由 Python 完成，不依赖 `opencode`、`pi`、CLI 可执行文件或子进程。

列表查询 `source=all` 在未提供工程上下文时返回 `builtin` 与 `user`；提供 `projectId` 时同时合并工程层与工作区层。`source=project` 必须携带 `projectId`，缺失时拒绝请求；`projectId` 指向不存在的工程时仍返回工作区层，不包含工程专属条目。只读条目使用由层、工程标识与规范名称派生的稳定 UUIDv5 身份；用户条目使用持久化的 UUIDv4 身份。

## 只读层与用户文档限制

只读的 `builtin` 与 `project`/`workspace` 条目保留完整资源树，包括 `.py` 脚本、`.yaml` 配置和大 JSON 文件，每个技能最多 512 个资源与 16 MiB 资源字节；超过上限的只读技能目录会在发现阶段被忽略。下面的导入限制仅适用于单文本与 ZIP 形式的用户可移植文档。列表通过路径扫描与 stat 发现条目，解析 `SKILL.md` 元数据并读取存在且不超过 16 KiB 的 `skill.json` sidecar，用于暴露契约元数据并在发现阶段跳过无效 sidecar；发现阶段不读取其他资源正文，也不读取技能库 blob 存储。只有当前返回页或显式请求的只读条目才会以与详情相同的规范化方式物化文档指纹与摘要；对有效 sidecar 的技能，页物化时会针对规范化文件校验全部声明资源的大小与校验和，因此列表摘要与详情及导出指纹保持一致，且未返回页的无效校验和不会导致读取无关资源正文。元数据与已物化指纹使用有界 LRU 缓存（256 项），按源文件签名缓存且不保留资源正文；源文件变化会使缓存条目和列表游标一并失效。按标识查找、内置名称检查与遮挡来源计算同样只扫描元数据，不加载无关资源树；同名低层候选若声明了契约，会在报告为遮挡前按页校验资源校验和，未声明契约的候选无需读取资源正文。每次只读根扫描都会捕获完整目录树快照（相对路径、设备/节点/模式、大小、mtime_ns、ctime_ns 与目录项），并在读取全部技能元数据后复核整棵根树；扫描期间任何技能目录或文件的新增、删除、变化或改名都会触发整次根扫描在有界重试预算内从头重来，绝不返回部分或混合视图。元数据读取、页指纹计算与完整物化会在读取后校验绑定的快照；完整物化还会在读取前校验，并复核由名称派生的身份与解析元数据。只读源在操作期间发生变化时，服务会在同一有界预算内从新快照重试：列表会重新扫描、重建视图并重新校验游标（视图变化后旧游标返回 `skill_cursor_stale`），预检匹配来自根级校验后的快照，详情/导出/复制会按请求标识重新解析，因此改名后的旧标识返回 `skill_not_found` 而不是新内容。持续变化返回受控错误 `skill_source_stale`，不会提交混合的文档/资源快照。

只读技能目录包含 `skill.json` 时，发现阶段仅读取有界 sidecar、解析契约 schema，并检查声明资源路径、校验和键覆盖以及 `SKILL.md` 校验和，不读取其他资源正文；资源大小与校验和会在返回页或请求详情物化该条目时校验。sidecar 非法、超限或声明路径/校验和键覆盖不一致的只读技能会从列表与发现中跳过，不会未校验地暴露；没有 `skill.json` 的只读技能继续以兼容默认值参与发现，但其中的脚本路径（含大小写混合的 `.py`）均视为未声明、不受信任。用户条目列表在读取分页外的已存 sidecar blob 缺失或损坏时，只降级该条目的契约元数据而不影响其他条目；显式读取该条目详情仍返回对应的 `skill_blob_missing` 或 `skill_blob_corrupt`。

即使只读条目包含用户导入规则不接受的大文件或扩展名，仍可被查看。复制或导出只读资源树时会校验转换后的规范化文档及全部资源是否都能落在用户文档规则内；任何资源无法表示时返回受控错误 `skill_export_unsupported`，不会静默丢弃文件。只读层资源路径超过契约 512 字符上限时，详情、复制与导出同样返回受控错误，生效列表仍可正常列举。

## 用户文档解析与校验

用户输入可以是单个 UTF-8 文本（带 YAML frontmatter 与正文的 `SKILL.md` 内容），或 ZIP 压缩包；ZIP 根目录必须只有一个 `SKILL.md`，可以位于单一嵌套根目录下，并包含相对路径资源。

| 规则 | 限制 / 行为 |
| --- | --- |
| 原始输入 | 单文本或 ZIP 不超过 2 MiB |
| ZIP 项数 | 含目录项在内不超过 64 项 |
| 资源数量 | 除 `SKILL.md` 外不超过 32 个资源 |
| 入口与单文本 | 规范化后的 `SKILL.md` 不超过 64 KiB |
| 单资源大小 | 每个规范化资源不超过 64 KiB；资源路径不超过 512 字符 |
| 规范化总量 | `SKILL.md` 与全部资源合计不超过 256 KiB |
| 资源扩展名 | 仅允许大小写不敏感的 `.md`、`.txt`、`.json`、`.csv`；`.py` 仅允许为 `scripts/<name>.py` 直接辅助脚本文件 |
| 文本规范化 | 支持带可选 BOM 的 UTF-8；CRLF 与 CR 统一规范化为 LF |
| 路径 | 仅允许相对 POSIX 路径；拒绝空路径、绝对路径、盘符、反斜杠、NUL、控制字符、`..`/越界路径、符号链接、特殊文件项以及重复或大小写/NFC 冲突路径 |
| YAML 元数据 | 按数据解析；拒绝缺失 `name`/`description`/正文、重复键、非字符串键、别名、锚点、显式标签、非有限数值、嵌套超过 16 层、语法树超过 2048 节点、每层对象超过 128 字段或每层数组超过 256 项 |
| 名称身份 | 规范名称为 `NFC(name.strip())`；唯一键为 `NFC(name.strip()).casefold()` |
| 元数据 | `requiredTools` 仅作为元数据保存与展示，不授予任何能力授权；额外 frontmatter 字段原样保留 |
| 契约 sidecar | 技能根目录可选 `skill.json`，不超过 16 KiB，必须是合法的 UTF-8 严格 JSON；拒绝未知字段、重复键与非有限数值 |
| 文档指纹 | 按排序后的规范化文件路径与内容摘要计算的确定性 SHA-256（`sha256:<hex>`） |

损坏或不支持的 ZIP 流（包括损坏的 deflate 数据、截断归档、不支持的压缩方式或 ZIP 版本）返回 `skill_format_invalid`。用户单文本/ZIP 中超长资源路径同样返回 `skill_format_invalid`。错误消息不回显上传的文档正文。

### 技能包契约

技能包可在根目录提供 `skill.json` 声明可安装契约。`schemaVersion` 必须为 `1`。必填字段包括与 `SKILL.md` frontmatter 一致的 `name`、完整的 `zh-CN` 与 `en-US` `displayName` 与 `description`、语义化 `version`、`license`、非空且唯一的 `compatibleRuntime`（或单独的通配符 `*`）、`entry`（仅允许 `SKILL.md`）、`checksums` 与 `resources`；`dependencies`（合法且唯一的技能名，不能依赖自身）、`surface`（`selectable` 或 `dependency`）与可选 `promptOptimization`（`kind` 为 `image` 或 `video`，带唯一且有界的 `profiles`）有安全默认值。每个声明资源包含 `path`、`role`（`document`、`reference`、`example`、`asset`、`template`、`script` 或 `agent`）、`load`（`turn` 或 `onDemand`）、`executable`、`size` 与 `sha256`。`SKILL.md` 与 `skill.json` 不能声明为资源，也不能按需读取。可执行资源必须满足 `role=script`、`executable=true`、`load=turn`，且是 `scripts/` 下的直接 Python 文件；任何含 `scripts/` 直接 `.py` 文件（忽略大小写）的新包、ZIP 或复制都必须提供有效契约，且该类文件必须声明为可执行脚本；声明路径忽略大小写后必须唯一，`checksums` 必须恰好包含 `SKILL.md` 与全部声明资源，并与上传文件的规范化内容 SHA-256 一致。未知字段会被拒绝，校验错误不回显上传内容。

`load=onDemand` 的资源仍会校验并保存在不可变版本与导出包中，但会存储在回合快照 blob 中，而不是复制到每回合的 `.agents/skills/<name>` 目录。playbook 通过 `opendirector skill read <skill> <path>` 读取这些资源，并核对返回摘要与声明资源，而不是使用相对链接。契约校验失败返回 `skill_contract_invalid`（422）；sidecar 超过 16 KiB 返回 `skill_too_large`（413）。没有 `skill.json` 的技能继续以兼容默认值读写（`contract=null`，无声明脚本）。离线 `opendirector skill list` 以相同方式校验技能包，并隐藏格式错误或过大的 sidecar 行与依赖阶段；`opendirector skill show` 会校验完整物理包（包括 `evals/`），对损坏的技能包返回 `skill_contract_invalid`（422）或 `skill_too_large`（413）。

预检（`POST /api/library/skills/preview`）执行相同解析但不写入存储、索引、blob 或 operation 回执。它返回规范化元数据、规范化文档、资源清单、文档指纹、跨层同名匹配项（并标明生效项）、契约与契约摘要以及可选的目标用户技能信息。

`packages/agent/skills/` 下的每个内置技能包都提供经过校验的 `skill.json`（含双语元数据、校验和、声明资源）与 `evals/evals.json`。`character-replacement` 与 `science-explainer` 保留原有可选名称作为路由 playbook，并通过 `surface: dependency` 阶段包声明阶段内容；阶段规则只保存一份，不在 playbook 中重复整段流程。`character-replacement` 的两个 ComfyUI 工作流 JSON 模板保留为 playbook 的 `load=onDemand` 声明资源，因此会被校验并可读取，但不会复制到每一回合。提示词优化的 profile 到技能映射以及 H3 图像/官方技能常量均由内置 `skill.json` 的 `promptOptimization` 声明派生，不再维护第二份 profile 表。`GET /api/creation/projects/{project_id}/assistant/skills` 会按请求的 `Accept-Language`（zh-CN，缺省回退 en-US）为带契约的技能行返回本地化的 `displayName` 与 `description`，并保持 `name` 与 `source` 不变；没有契约的旧技能行仍使用 frontmatter 描述。助手的技能选择器优先显示 `displayName`，并同时搜索名称、显示名和描述。`surface: dependency` 的阶段技能不进入 `/assistant/skills` 列表、技能选择器与离线 CLI 列表，但父技能仍可按名称读取其详情与资源；直接选择阶段技能会返回 `skill_stale`。父技能被选中时，会按生效（考虑遮蔽）的包把其完整传递 `dependencies` 闭包固化到回合快照；阶段缺失或无效时，新选择会以 `skill_stale` 拒绝回合，恢复已固化快照时会以 `skill_snapshot_unavailable` 拒绝。

## 独立存储

技能库使用独立的应用级存储 `<state_dir>/skill-library/`（通常为 `<repository>/.opendirector/skill-library/`）：

```text
<state_dir>/skill-library/
  index.json
  blobs/<sha256>
  skill-library.lock
```

技能库绝不写入 `library/blobs/`。既有素材库清理只检查自身索引引用的素材 blob，因此素材回收站清空与技能删除互不影响。blob 按 SHA-256 内容寻址；每次读取 blob 都校验实际字节与请求的 SHA-256，缺失返回 `skill_blob_missing`，内容不符返回 `skill_blob_corrupt`。

`index.json` 是唯一的原子提交文档，保存全部用户条目、不可变版本清单与持久 operation 回执。写入使用临时文件、`fsync` 与原子替换，并在读检查写事务外使用跨线程与跨进程文件锁。索引替换成功后若后续目录 `fsync` 失败，已提交索引及其新 blob 保持一致，不会删除已提交条目引用的 blob；替换前的失败只清理尚未被引用的新建 blob。

读取已存在的 `index.json` 会在进入业务前严格校验：根对象必须恰好包含 `version`、`revision`、`entries`、`operations`、`trust`，其中 `version` 必须为严格整数 `2`，`revision` 必须为严格正整数。所有持久化的条目、版本、元数据、资源、信任记录、operation 回执及嵌套摘要字段都必须存在且满足类型与取值约束；字段缺失、未知字段、布尔/浮点版本、非法 operation 回执或不支持的格式统一返回 `skill_storage_corrupt`，且不改写原文件字节。精确包含旧根字段的 `version: 1` 旧索引会在内存中归一化为空信任与旧版契约/摘要默认值，并在下一次写入时改写为 `version: 2`。索引文件不存在仍表示空的新存储。

## 版本、命名与删除

每个用户技能从 1 开始拥有连续的不可变版本号。导入新名称创建版本 1。显式更新必须提供 `skillId` 与等于当前最新版本的 `expectedVersion`，追加新版本并保留所有旧版本文档、资源、指纹与元数据。旧版本可通过显式 `?version=` 继续读取与导出。

更新不能改变规范名称（`skill_name_changed`），异名必须另行导入新技能。新导入不能静默覆盖已存在的同名活动用户技能（`skill_name_conflict`），也不能占用已有内置技能名称（`skill_builtin_name_conflict`）。过期版本的更新或删除返回 `skill_version_conflict`。对内置或工程只读条目的更新/删除返回 `skill_read_only`。

删除只把条目标记为已删除并移出活动目录，不删除版本和 blob。删除后不带版本的详情返回 `skill_not_found`；固定版本仍可读取和导出，供已接受运行记录使用，但已删除身份不能更新，也不能用于接受新运行。随后同名可以重新导入为具有新标识的新条目。

## 脚本信任

内置技能自动信任（`scriptTrust=builtin`）。声明了脚本的用户、工程与工作区技能初始为 `scriptTrust=untrusted`；没有声明脚本的旧技能同样报告 `untrusted` 但不暴露脚本。确认脚本需调用 `POST /api/library/skills/{skill_id}/trust`，提供 `operationId`、`expectedVersion` 与经审查的 `documentFingerprint`，工程/工作区条目可提供 `projectId`。缺少或错误的指纹会被拒绝；确认前会重新解析当前条目并比较 `documentFingerprint`，不一致（包括工程/工作区目录在校验后被换成另一有效包）返回 `skill_version_conflict`（409），且指纹纳入幂等键；没有脚本时返回 `skill_trust_not_required`（409），`expectedVersion` 过期返回 `skill_version_conflict`（409），脚本确认是只读工程/工作区条目唯一允许的写操作；更新、复制与删除仍拒绝只读层。保存的批准摘要绑定信任键（`user:{skillId}` 或 `readonly:{layer}:{projectId or ""}:{skillId}`）、层、工程范围、版本、文档指纹与排序后的声明脚本路径。因此更新、复制或只读内容变化都会把信任重置为 `untrusted`，删除用户技能会移除其信任记录。

未受信任技能的脚本（包括旧版无契约技能、v2 快照与大小写混合的 `.py` 路径）不会进入生成的 `.agents/skills` 目录与可读资源清单，读取资源或执行辅助脚本都返回 `skill_script_untrusted`（403）。已确认与内置脚本会以仅属主可读/可执行权限（`0500`）生成，普通文档与资源使用仅属主可读的 `0400`；返回辅助脚本前，会在不跟随链接的情况下重新读取其当前字节并对照快照/契约资源摘要校验，随后把已验证字节复制到每次调用独立、仅属主可访问的受保护临时文件再交给解释器，因此校验后替换回合目录中的脚本不会影响实际执行内容；篡改校验失败返回 `skill_script_forbidden`（403）。旧版无契约技能与 v2 快照继续以未受信任默认值读取，不暴露或执行脚本；内置旧版技能保留兼容信任。复制会携带重写名称与校验和后的契约，但信任状态重置。

## 幂等与并发

所有写操作都携带客户端 `operationId`。成功写入的完整响应回执与条目/版本变更在同一个原子索引提交中落盘。相同 `operationId` 与相同请求重放返回原始回执，即使之后发生更新、复制、删除或服务重启也保持成立。同一 `operationId` 携带不同请求内容返回 `skill_operation_conflict`。校验失败或被拒绝的写入不占用 operation ID。

事务仅在索引实际发生变化时才发布并 `fsync` `index.json`；重放已有回执或被拒绝的请求不会写入或 `fsync` 存储。并发同名导入由文件锁与进程内锁保护事务，同一名称只会有一个活动条目成功创建。并发的相同 `operationId` 请求重放同一已提交回执，不同请求并发时明确冲突，不丢失更新。

## 助手技能发现与回合快照

`GET /api/creation/projects/{project_id}/assistant/skills` 与带 `name` 查询参数的同一路由以纯 Python 从内置、用户、工程和工作区四层发现技能，优先级为 `project > workspace > user > builtin`。发现不调用 opencode、pi 或其他外部可执行文件；只读元数据按源签名缓存，文件变化时失效。列表响应只返回 `name`、`description` 与 `source`，详情查询才解析规范化指令、资源与脚本。

接受一个回合时，系统在一次技能库索引读取与有界逐根只读目录扫描内解析完整可见目录（沿用同一有界重试预算），并保存为 `agent-runs/skill-snapshots/` 下的不可变快照：紧凑清单 `<digest>.json` 仅包含模式版本 3 与按名称排序的紧凑引用（`name`、`description`、`source`、`layer`、`skillId`、`version`、`documentFingerprint`、`contractDigest`、`scriptTrust`、`scriptApproval`、`scriptProjectId`、`scripts`、`contentDigest`、`onDemandResources`），而每个技能正文独立保存为 `blobs/<contentDigest>.json` 下的内容寻址 blob；按需资源保存在独立的按内容寻址 blob 中，并通过 `onDemandResources`（路径、十六进制摘要、大小、blob 摘要）引用，不随回合复制。已接受用户消息只记录清单摘要与这些紧凑引用；文档与资源正文保存在 blob 中。接收回合前会仅基于紧凑目录引用（`name`、描述、来源、身份、版本、契约摘要、脚本与批准摘要等，不解析正文）先做完整清单大小预检，超过 64 MiB 时在解析任何正文或写入 blob 前返回 `skill_too_large`（413）；随后逐条流式写入并再次校验最终清单大小，发现溢出时不保留任何本次写入的 blob，且内存占用按条目有界；写入复用已验证的既有 blob，失败时保留可能被已接受快照共享的 blob。每个条目正文沿用只读技能 16 MiB 资源上限。模式版本 2 的清单继续以兼容默认值读取（`contractDigest=null`、无脚本、信任为 `untrusted`）。排队、重试和恢复的回合读取该快照、校验清单/正文/按需 blob 摘要及有界大小，校验契约 sidecar、资源校验和、声明脚本以及重新计算的脚本批准摘要（含工程范围）是否与快照一致，并从快照生成该回合的 `.agents/skills/<name>` 目录，使外部编码 Harness 读取的正是已接受版本。按需资源不会每回合生成，`skill_content` 在校验摘要后按需读取。信任状态在接受回合时冻结到快照中，之后的确认、更新或删除不会改变已接受回合。接受后更新或删除技能不会影响已接受回合；即使原始工程源文件被删除，恢复仍可从持久化 blob 成功执行；排队回合绑定其被接受时的当前目录。选择已不可用的技能返回 `skill_stale`，快照缺失（包括升级前消息未保存快照）、无效或被篡改返回 `skill_snapshot_unavailable`。未选中的技能若无法解析或序列化会被排除在快照之外，选中的不可用技能会在消息接受前失败；紧凑清单过大时在消息接受前返回 `skill_too_large`（413）。每个受支持的运行时都会写入空目录清单，即使当前没有可见技能。升级前已选择技能但没有 `skillSnapshot` 的排队消息，以及没有快照的升级前任务续跑，会明确返回 `skill_snapshot_unavailable`，而不会静默扫描当前源或替换为新内容；用户需要重新发送消息或新建任务。

运行时 `skill_content` 读取会把纯元数据证据追加到回合审计的 `skills.selected`、`skills.resolved`、`skills.reads`（`manifest` 或 `resource`，含名称、路径、技能身份、版本、指纹、契约摘要、脚本信任与摘要）及 `skills.snapshotDigest`；审计记录不包含文档与资源正文。

## 技能管理器界面

资产库的“技能”页签按来源筛选（全部、内置、用户库、工程、工作区）列出生效技能，展示遮挡、只读与脚本信任徽标，并支持分页、刷新和导入入口。导入接受 `SKILL.md`/文本/JSON 文档或技能包 ZIP 文件，先进行包含契约、资源与同名信息的预检，再按预检目标选择新建或携带乐观并发 `expectedVersion` 更新；版本过期时刷新目标并提示用户重新确认。详情页展示版本列表、导出 ZIP、更新、脚本确认、带确认步骤与持久回执的删除，以及元数据、资源、技能包契约与规范化文档。内置技能不提供更新、确认脚本或删除操作；只读的工程与工作区技能在脚本未确认时提供确认脚本操作，但不提供更新或删除。更新、确认脚本与删除始终针对最新版本，即使当前正在查看旧版本；版本冲突后会刷新最新详情再重试。聊天技能选择器会在管理器变更后刷新，按当前语言显示契约中的 `displayName`/`description`，旧文档回退到 frontmatter；缓存中已消失的选中项返回 `skill_stale` 错误提示，而已接受回合在技能删除后仍保留冻结快照与审计证据。

## HTTP API

所有路由沿用 `/api/*` 的本机/回环主机校验、跨站 Origin 拒绝、`X-OpenDirector-Request: 1` 要求、CSRF 约定与双语错误呈现。所有技能路由及技能错误响应都设置 `Cache-Control: no-store`。

| 方法与路径 | 契约 |
| --- | --- |
| `GET /api/library/skills` | 查询参数 `source=all\|builtin\|user\|project`、`layer=builtin\|user\|project\|workspace`、`search`、`projectId?`、`limit`（1–200，默认 50）、`cursor?`。返回按 `name.casefold()` 再按 ID 排序的生效条目及不透明 `nextCursor`。游标包含由条目身份、版本或只读源签名、遮挡关系与查询条件构成的视图指纹，目录或只读源变化后返回 `skill_cursor_stale` |
| `GET /api/library/skills/{skill_id}?version=` | 返回元数据、规范化文档、资源内容、指纹、契约与契约摘要、声明脚本与脚本信任、版本列表与遮挡来源；可选 `projectId` 辅助工程层查找 |
| `POST /api/library/skills/preview` | 只读预检。JSON 字段 `content`、`encoding=utf8\|base64`、`format=auto\|text\|zip`，可选 `projectId`/`skillId`；也支持原始文档请求体配合查询参数 |
| `POST /api/library/skills/import` | 创建或显式更新。JSON 字段包含 `operationId`、文档字段以及可选 `skillId`、`expectedVersion`；也支持原始文档请求体配合查询参数 `operationId`、`skillId`、`expectedVersion`、`format` |
| `POST /api/library/skills/{skill_id}/copy` | 将活动技能复制为指定新 `name` 的新用户条目，重写契约名称与校验和并重置信任；必须携带 `operationId`，支持 JSON 或查询参数 |
| `POST /api/library/skills/{skill_id}/trust` | 确认用户、工程或工作区技能的声明脚本；需要 `operationId`、`expectedVersion`、`documentFingerprint` 与可选 `projectId`。返回更新后的回执，并将持久信任与操作回执一并提交 |
| `DELETE /api/library/skills/{skill_id}` | 删除活动用户条目；通过 JSON 请求体或查询参数提供 `operationId` 与 `expectedVersion` |
| `GET /api/library/skills/{skill_id}/export?version=` | 返回 `application/zip`，根目录为 `SKILL.md`、可选 `skill.json` 契约与相对路径资源，并在附件文件名中包含 `<技能名称>.zip`（非 ASCII 名称按 RFC 5987 编码）。压缩包不注入宿主 ID、来源、内部版本或本机路径；重新导入后规范化文档指纹保持一致 |

请求体在 JSON 解码或文档解析前拒绝超限：原始文档请求体或 `Content-Length` 超过 2 MiB 时立即返回 `skill_too_large`（413）；JSON 包装请求体在解析前限制为 3 MiB。深层嵌套 JSON 触发递归限制时返回 `invalid_input`（422），不会产生内部错误。

### 错误码

稳定错误码统一使用小写 snake_case，并提供中文与英文（`ENGLISH_BY_CODE`）消息。主要错误码如下：

| 错误码 | 含义 |
| --- | --- |
| `skill_not_found` | 不存在活动技能或指定身份 |
| `skill_version_not_found` | 指定固定版本不存在 |
| `skill_version_conflict` | 乐观并发 `expectedVersion` 与最新版本不一致 |
| `skill_name_conflict` | 其他活动用户技能占用同一规范名称 |
| `skill_name_changed` | 更新尝试改变规范名称 |
| `skill_builtin_name_conflict` | 内置技能已使用该名称 |
| `skill_read_only` | 尝试更新或删除内置/工程只读技能 |
| `skill_format_invalid` | 文本、YAML、ZIP、路径或容器结构非法 |
| `skill_contract_invalid` | `skill.json` 格式错误、与文件/校验和不一致或违反技能包契约 |
| `skill_script_untrusted` | 未确认脚本信任时读取或执行声明脚本（含旧版无契约与大小写混合 `.py` 路径） |
| `skill_trust_not_required` | 对没有脚本的技能请求信任确认 |
| `skill_script_forbidden` | 辅助执行请求未声明或不支持的脚本路径 |
| `skill_too_large` | 输入、请求体、项数、资源数、规范化大小、契约 sidecar 大小或回合紧凑快照清单大小超过限制 |
| `skill_cursor_stale` | 游标格式错误或列表视图已变化 |
| `skill_source_stale` | 只读技能源文件在有界快照重试期间持续变化 |
| `skill_operation_conflict` | `operationId` 被用于不同请求内容 |
| `skill_storage_corrupt` | 已存在索引损坏、不完整或格式未知；原文件字节保持不变 |
| `skill_blob_missing` / `skill_blob_corrupt` | 存储 blob 缺失或 SHA-256 校验失败 |
| `skill_export_unsupported` | 只读资源树或路径无法在不丢失内容的前提下表示为可移植用户技能 |
| `skill_project_required` | 工程层查询缺少 `projectId` |
| `skill_stale` | 选中的助手技能或所需阶段依赖已不可用 |
| `skill_snapshot_unavailable` | 回合保存的技能快照缺失（包括升级前未保存快照的消息）、无效、被篡改或缺少所需阶段 |

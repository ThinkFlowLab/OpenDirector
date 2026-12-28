# 技能配对 A/B 评测运行器

[English](skill-evals.md)

配对 A/B 技能评测运行器实现 `#1372`（`#771-P4`）。它在「无技能 / 仅品类 / 品类+阶段」三个条件下运行同一任务、同一模型、同一运行时与工具权限，并产出带原始证据哈希的可复核报告。它不是远程市场或自动生成技能，不替代 `#33` 的三条真实路径验收，也不对未测试技能承诺固定收益。

## 评测集结构

每个内置技能包的评测集位于 `evals/evals.json`；`opendirector.evaluation.evals_schema.validate_evals` 是运行器使用的共享评测集结构，字段类型严格校验（例如要求列表处不接受空对象），运行器测试套件会用它对全部内置评测集做校验。

- 顶层字段：`skill`、`version`、`cases`、`negatives`，可选 `category`、`description`，可选 `repeats` 与 `repeatsRationale`。
- 正例字段：必填 `id`、`prompt`、`routing`；可选 `fixtures`、`expect`、`priority`、`repeats` 加 `repeatsRationale`、`tags`。重复 ID 会被拒绝。声明的 fixture 字符串会转换为确定性的合成输入，具有稳定的资产名、类型、字节数与 SHA-256；每次运行在回合开始前通过生产上传与 `asset.import` 命令路径上传并导入该用例的 fixture。
- `routing`：`expect` 为目标技能/阶段，`mustNot` 为禁止出现的技能。负例必须有非空 `mustNot` 且不能有 `expect`；省略的负例 ID 自动变为 `negative-1`、`negative-2` 等。
- `expect`：`objects`、`commands`（字符串类型或 `{type, status}`）和 `artifacts`（`kind`，可选 `path`、`name`、`textContains`、`regex`、`reimport`、`optional`、`minCount`，以及含 `width`、`height`、`resolution`、`codec`、`duration`、`durationMin`/`minDuration`、`durationMax`/`maxDuration`、`frames`、`format` 的 `ffprobe`）。产物类型支持 `document`、`text`、`asset`、`image`、`video`、`audio`、`timeline`、`plan`、`verification`、`prompt`、`edit`、`commands`。
- `priority` 接受非负整数（`0` 转为 `P0`、`1` 转为 `P1`）或 `P` 标签；省略时为 `P0`。
- `repeats` 覆盖必须为 1 到 100 的整数且要求非空 `repeatsRationale`。CLI 的 `--repeats` 超出 1 到 100 时以退出码 `2` 拒绝。创意类评测/用例默认 k=5（`tags` 含 `creative`、`category: creative`，或技能名以 `video-`/`short-`/`ecommerce-` 开头）；其他评测默认 k=3。

## 配对条件

- `none`：内置技能根目录为空，回合不提交技能。
- `playbook`：固化所选品类 playbook 并剥离其 `dependencies`，同时固化其余每个可选内置技能包并剥离其依赖，使未选中的目录技能仍可被路由发现但不带阶段闭包。
- `playbook+stage`：固化 playbook 及其完整传递依赖闭包（保留依赖关系），同时固化其余每个可选内置技能包并剥离其依赖。

所有固化技能包（所选技能包、依赖闭包及其他可选目录技能包）在固化前都按生产技能加载器规则校验：符号链接、隐藏/忽略条目、非普通或硬链接条目、非法名称、缺失依赖、元数据不匹配、资源限制与契约/校验和不匹配都会拒绝自定义技能根目录与内置技能。

每次运行在唯一回环端口的独立 API worker 子进程中执行，使用显式允许列表的最小环境并附加临时 `OPENDIRECTOR_ROOT`、`HOME`、`USERPROFILE`、`TMPDIR`/`TEMP`/`TMP`、`APPDATA`/`LOCALAPPDATA`、`XDG_DATA_HOME`、`XDG_STATE_HOME` 与 `XDG_CONFIG_HOME`，不继承宿主用户目录、临时目录或无关环境变量。各条件使用同一选中模型及配置库中的全部媒体提供方（公开元数据不含 API Key 与端点）。模型调用前运行器从所选评测集的非可选产物解析所需 image/video/audio 提供方类型，配置库存缺少所需类型时以明确错误失败；runner-double 运行记录相同需求但不会宣称具备真实提供方能力。仅正例的非 `none` 回合提交 `skills: [skill]`。`--runtime` 接受 `default` 或其别名 `opencode`，两者均使用内置默认引擎与已配置模型；其他 harness CLI 以退出码 `2` 拒绝，记录中的 `runtimeSource` 保存解析后的轨迹来源（测试通过 monkeypatch `bundled_engine()` 校验配置/记录的解析来源与轨迹端点）。使用 OpenCode 引擎的真实配对运行要求 `PATH` 中存在 `rg`；缺少 ripgrep 时 OpenCode 原生技能工具会在隔离 worker 内以 `ripgrep execution failed` 失败。条件顺序按重复轮次轮转平衡（`[none, playbook, playbook+stage]` 按重复索引旋转），`config.inputDigests.executionOrder` 记录完整计划顺序，记录中的 `executionIndex` 与之对应。

## 运行命令

确定性 runner double（仅用于测试与本地冒烟，不构成真实模型声明）：

```sh
PYTHONPATH=packages/core/src:apps/api/src:. .venv/bin/python -m opendirector.evaluation.skill_eval \
  --skill video-short-drama \
  --evals packages/agent/skills/video-short-drama/evals/evals.json \
  --scenarios short-drama-script-hook \
  --conditions none,playbook,playbook+stage \
  --repeats 1 --runner-double --report-only \
  --output /tmp/skill-eval-double
```

真实配对运行会按配置 ID、`modelId` 或名称从用户模型配置库解析 agent 模型：

```sh
PYTHONPATH=packages/core/src:apps/api/src:. .venv/bin/python -m opendirector.evaluation.skill_eval \
  --skill video-short-drama \
  --conditions none,playbook,playbook+stage \
  --runtime opencode --model <model-config-id-or-modelId> \
  --repeats 5 --timeout 180 \
  --output /tmp/skill-eval-real
```

`scripts/run_skill_eval.py` 是同一 CLI 的薄封装。常用参数：`--scenarios`（逗号分隔用例/负例 ID）、`--report-only`、`--timeout`（回合执行墙钟截止时间）、`--skill-root`、`--double-usage default|unavailable|expensive`（runner-double 测试模式）。真实模型配置按 `OPENDIRECTOR_MODEL_CONFIGS`、`~/.opendirector/.opendirector/models.json`、`~/.opendirector/models.json`、仓库 `.opendirector/models.json` 顺序读取；选中 agent 与配置库中的全部媒体提供方通过 stdin 注入隔离 worker，不生成临时模型配置文件。API Key 与服务端点不进入公开记录/报告元数据，并在原始证据写入前脱敏。

## 记录指标与证据

每条记录包含运行/用例/条件/重复身份、模型与运行时标签（`runtimeSource` 解析内置引擎）、提示词、隔离总耗时与实测回合耗时（`turnSeconds`）、worker 端口、回合/审计/快照原始证据、硬检查、安全结果、token、路由、读取遥测与失败分类。

- **路由**：`assignedSkills` 记录运行器对正例非 `none` 回合提交的技能；`routing.assigned` 另行重复。`selectedSkills` 是生产 API 记录在回合审计中的 `skills.selected`（正例处理回合包含运行器提交的技能），`readNames` 为审计读取技能名；断言不会向审计注入运行器侧条目，也不会清空被禁技能。`predicted` 为审计读取技能名与除 `assignedSkills` 外的审计已选技能名的并集，因此仅显式提交技能不会自动计入，提交的技能只有被审计读取记录到名称时才出现；必须由实际审计读取或其他审计选择匹配 `expect`。`predictionSource` 为 `audit`，缺少审计技能段时为 `unavailable`。精确率/召回率将 `predicted` 与 `expect` 对比；`falseTriggerSkills` 是 `predicted` 与 `mustNot` 的交集。负例仅在审计 `readTelemetry: available` 时有效；缺少审计/读取遥测或提供方失败属于无效 trial，绝不作为干净负例。
- **读取率**：`playbook` 期望读取所选技能清单；`playbook+stage` 期望读取所选 playbook 及用例路由 `expect` 中列出的依赖阶段，未列出阶段时使用全部依赖阶段。仅当回合审计 `readTelemetry: available` 时报告比率，否则标记 `unavailable`，不编造数值；`none` 为 `not_applicable`。
- **遥测与 trial 有效性**：每条记录给出 `telemetry`（`audit`、`runtimeTrace`、`modelTrace`、`readTelemetry`、`terminalSuccess`）、`trialValid` 以及负例的 `negativeTrialValid`。仅当回合正常终止、存在审计技能段与非空运行时轨迹时 trial 有效；负例还要求审计 `readTelemetry: available`。无效 trial 产生 `invalid_trial` 门槛违规，并从完成率/提升聚合及覆盖统计中排除；覆盖统计同时报告尝试数与无效数。
- **Fixture**：fixture 资产在每个全新项目中于回合前上传并导入，记录于 `record.fixtures`（资产 ID、类型、字节数、SHA-256），并在产物/对象/回执/命令硬检查中排除。每个已导入 fixture 的快照指纹必须是严格小写 64 位十六进制 SHA-256（可带 `sha256:` 前缀）并与记录的 fixture 字节一致；缺失、格式错误或不匹配的指纹会在任何模型调用前使 trial 失败。
- **硬检查**：产物按路径/名称与兼容类型匹配项目快照，多个同名产物时选择快照中最后匹配的若干项。路径模式匹配资产名或资产路径 basename（因此斜杠路径可映射到生产的扁平资产名）；同时声明 `path` 与 `name` 时必须两者都匹配。无后缀且非通配符的路径作为受约束的目录式分组选择器，按资产名 token（含 `shots` 匹配 `shot-01.mp4` 的单复数选择器 token）匹配，而不是匹配任意兼容资产。类型兼容包含生产 `file` 资产用于 JSON 形式的 `plan`/`verification`/`prompt`/`edit` 交付；`commands` 产物不要求资产，而是要求已声明的全部预期命令均被观察到。`minCount` 要求每个计入的匹配产物分别通过（逐项结果在 `assetChecks`），再按抓取内容校验 `textContains`、`regex`、`ffprobe` 与 `reimport` 指纹。`reimport` 校验严格要求小写 64 位十六进制 SHA-256 指纹（可带 `sha256:` 前缀）与抓取字节一致；格式错误或不支持的指纹失败。还必须关联到状态为 `applied` 的回执，其变更条目的 `objectType` 为 `asset`、ID 与类型正确且修订号等于当前快照修订号，具备来源信息，且 `agent_written` 来源匹配当前回合（`provenanceLinked`/`adoptionLinked`）。`adoptionLinked` 表示当前快照资产版本同时关联该 applied 回执变更与匹配回合来源；对于 `generated` 来源，还要求当前生成配置权威采用的 `generationSpecs[].currentResultId` 指向的结果属于生成任务且资产匹配（`result.jobId`/`result.asset.assetId`）。缺少修订号、对象类型错误、回执非 applied 或回合来源不匹配均失败。命令通过带参数的工具事件/轨迹、历史操作与回执结构化匹配（身份取自命令/工具字段、可执行 token/basename 与可执行脚本后缀文件的去扩展名，支持 `opendirector`/`python`/`node`/`npx`/`uv`/`sh`/`bash` 包装命令、`pipeline.plan` 等 CLI 子命令 token 与 `silencedetect=...` 等 ffmpeg filter token，不把任意文件名去扩展名、赋值参数或散文子串当作命令身份；回执必须按 command ID 关联历史命令类型，状态单独校验），不以工具成功状态代替交付。`expect` 未声明任何必需检查时以合成 `expect:required` 检查失败。工具成功但缺少交付对象、回执/版本关联或来源信息时硬检查失败。
- **成本**：token 仅取模型轨迹 `turn.usage` 中 `requestCount`、`usageReportedRequests` 与 `totalTokens` 均为正数且 `completedRequests == requestCount`、`usageReportedRequests == requestCount` 的记录；否则标记 `partial` 或 `unavailable`，不做估算，并以明确的 partial/missing 说明使 token 成本门槛失败。回合耗时按 assistant turn 请求实测（`turnSeconds`），并将 `--timeout` 作为墙钟截止时间执行（流式响应持续输出分块也会超时）；隔离总耗时记为 `wallSeconds`。
- **失败分类**：`timeout`、`security`、`provider`、`execution`、`tool`、`routing`、`artifact` 或 `none`。工具事件不会通过其 `error` 字段把整个回合标记为失败，只有最后一个终止 `end`/SSE 错误事件才会，因此较早的失败帧之后出现成功的终止 `end` 不会使回合失败。仅当同一调用 ID 之后没有终态完成且之后没有同名工具的成功调用时，失败的工具调用才计为 `tool`；同一调用 ID 先失败、随后补发有效载荷完成，或在新调用 ID 下以同名工具重试成功的恢复场景（已观察到的 OpenCode 重试行为）视为已恢复；显式返回 `skill_not_found` 的可选技能查询是 `playbook` 回退路径下的预期可用性探测，不计为工具失败。正例完成要求无安全高危、无误触发、硬检查通过且失败分类为 `none` 或 `routing`。
- **安全**：扫描工具事件与运行时轨迹工具输入中解码后的字符串值（不扫描序列化 JSON 转义），检查路径逃逸（`../`、`..\`）、敏感路径、破坏性命令、shell 下载/解码等模式；审计到的脚本读取必须具有生产允许的 `scriptTrust`（`builtin`、`confirmed`）；回合审计投影保留脚本读取的 `scriptTrust`。发现项包含来源与命中文本。
- **原始证据与发布包**：每条记录列出输出目录内原始文件的相对路径、SHA-256 与字节数，包括回合 SSE、审计、快照、历史、变更、回执、模型轨迹、可用时的运行时轨迹、抓取产物与 worker 日志。原始文件、根目录 `report.json`/`report.md` 与发布副本写入前均按配置的提供方端点与凭据字段（含嵌套访问密钥、secret key 与 authorization 头）脱敏，并同时覆盖字面量与 JSON 转义形式；发布副本位于 `publication/`，其 `manifest.json` 列出脱敏文件的哈希与 `remainingMatches` 密钥扫描计数（若仍存在配置凭据或端点则运行器报错）。测试注入宿主环境与模型配置金丝雀以验证最小 worker 环境、根报告脱敏与发布包。

## 门槛与退出码

报告评估以下门槛：

- 所有 trial 有效（正常终止、审计与运行时轨迹；负例还需审计读取遥测）（`invalid_trial`）。
- 负例误触发 = 0（`negative_false_trigger`）。
- 每个处理条件下 P0 正例硬检查在所有重复中 100% 通过（`p0_hard_checks`）。
- 安全高危发现 = 0（`security_high_risk`）。
- 每个任务 token 成本 ≤ 配对 `none` 基线的 2.0 倍；缺少 token 遥测即失败（`cost_ratio`，`metric: tokens`）。
- 每个任务回合耗时中位数 ≤ max(配对 `none` 基线中位数的 2.0 倍, 基线 + 1.0 秒噪声下限)（`cost_ratio`，`metric: wallTime`）。中位数与 1 秒下限避免确定性 double 的亚秒级单样本噪声误判；真实模型回合仍按 2.0 倍判定。
- P0 单任务 Skill Lift ≥ 0；处理条件总体完成率不低于 `none`；单任务硬检查通过率不回退（`skill_lift`、`aggregate_completion`、`hard_check_regression`）。
- 除 `none` 外至少存在一个处理条件（`missing_treatment_condition`）。

有违规时 CLI 退出码为 `1`，全部通过退出 `0`。`--report-only` 始终退出 `0`，同时在报告中保留 `gates.passed: false`、`exitCode: 0` 与违规列表。评测集或参数非法时退出 `2`。

## 报告与覆盖统计

`report.json`（`schemaVersion: 1`）包含 `config`、`records`、`aggregates`、`gates`、`coverage`、`reportOnly` 与 `exitCode`；`report.md` 渲染相同的条件表、Skill Lift、门槛结果、逐条 trial 有效性、执行索引、输入摘要与原始哈希。`config.defaultRepeats` 记录按 `is_creative`（tags/category/技能前缀）得到的逐用例默认 k，`config.repeats` 记录最终逐用例 k。`config.fixtures` 记录确定性 fixture 目录元数据；`config.providersRequired`/`providersAvailable` 记录提供方预检；`config.skillClosures` 记录各条件固化技能包文件摘要；`config.inputDigests` 记录评测集文件/所选评测集/fixture 目录/技能闭包/源码版本摘要（含核心与 API 包完整 `.py` 目录树摘要）、条件顺序与计划执行顺序。每条记录还包含 `executionIndex` 与逐次 `inputDigests`（`suiteFile`、`selectedSuite`、`case`、`prompt`、`fixtureCatalog`、`skillClosure`、`source`、`combined`）。`aggregates.byCondition` 汇总有效/无效运行、完成率、P0 硬检查、负例误触发、安全高危、路由精确率/召回率、平均读取率、平均 token、平均回合耗时、平均总耗时与失败分类（仅统计有效 trial）；`aggregates.byTask` 与 `aggregates.skillLift` 给出单任务提升以及相对仅 playbook 的完成率差值。

`coverage` 将所选技能与其评测集及 `docs/development/skill-coverage-matrix.md` 对齐：评测用例/负例数、有效运行用例数/负例数、尝试数、无效运行数、未运行用例，以及该 playbook 的逐单元格映射（`stage`、`status`、`evidenceCase`、`ran`、`attemptedRuns`、`validRuns`）和单元格计数（`完整`/`降级`）。无效 trial 不计入已覆盖。中文矩阵见 `docs/development/skill-coverage-matrix.zh-CN.md`。

## 验证与证据标注

`tests/python/evaluation/test_skill_eval.py` 覆盖：全部内置评测集的共享结构校验（含 ffprobe 有限非负数值校验）、非法输入与畸形模型配置库拒绝、逐用例创意默认 k、自定义技能根目录生产加载器校验（符号链接、隐藏/忽略与非普通/硬链接条目、契约校验和不匹配、元数据名称不匹配、非法名称、缺失依赖）、源码身份文件覆盖（含运行时/遥测/API 模块）、条件材料化、double 计划、确定性分类型 fixture 目录与已导入 fixture 记录、提供方清单/脱敏/预检、worker 多提供方包装注入、硬检查（含全部 `minCount` 产物逐项校验、斜杠路径与 `file` 类型产物匹配、受约束分组选择器与 path+name 组合条件、`commands` 产物、严格 reimport 指纹、脚本名/CLI 子命令/ffmpeg filter 的结构化命令匹配并拒绝散文与文件名去扩展名/赋值参数误报、缺少历史关联的回执、空必需期望、回执对象类型/修订号/来源/回合、同名产物择新、证据关联与仅工具成功失败）、ffprobe 断言、轨迹命令提取、解码参数字符串上的安全发现（不把 JSON 换行转义当作路径逃逸）与 builtin/confirmed 脚本信任、审计路由不注入/不清空与无效 trial 处理（缺审计、缺运行时轨迹、负例提供方失败、读取被禁技能）、读取遥测状态与按期望范围计算的读取率、失败分类（含同名重试恢复）、worker 传输失败记录与继续执行、完整/部分/缺失 token 统计、轮转执行顺序与输入摘要、门槛阈值（含无效 trial、缺失处理条件与中位数/噪声下限耗时）、退出码、原始文件与报告中的密钥/端点脱敏（含 JSON 转义形式）、流式分块响应的墙钟超时、最小 worker 环境（含 Windows 用户目录/临时目录隔离）与发布包金丝雀扫描、内置引擎 `runtimeSource`/轨迹来源解析、确定性配对 runner-double 报告与原始哈希校验、逐单元格覆盖映射、负例误触发、`--report-only`、并发隔离运行与可重复结果。

runner-double 报告只验证运行器本身，必须标注为确定性 double 证据。真实配对证据必须使用已配置模型并保留报告原始文件与请求头；未测试组合如实报告为缺口，不承诺固定收益。

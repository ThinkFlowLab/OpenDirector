# 技能配对 A/B 评测运行器

[English](skill-evals.md)

配对 A/B 技能评测运行器实现 `#1372`（`#771-P4`）。它在「无技能 / 仅品类 / 品类+阶段」三个条件下运行同一任务、同一模型、同一运行时与工具权限，并产出带原始证据哈希的可复核报告。它不是远程市场或自动生成技能，不替代 `#33` 的三条真实路径验收，也不对未测试技能承诺固定收益。

## 评测集结构

每个内置技能包的评测集位于 `evals/evals.json`；`opendirector.evaluation.evals_schema.validate_evals` 是运行器使用的共享评测集结构，运行器测试套件会用它对全部内置评测集做校验。

- 顶层字段：`skill`、`version`、`cases`、`negatives`，可选 `category`、`description`，可选 `repeats` 与 `repeatsRationale`。
- 正例字段：必填 `id`、`prompt`、`routing`；可选 `fixtures`、`expect`、`priority`、`repeats` 加 `repeatsRationale`、`tags`。重复 ID 会被拒绝。
- `routing`：`expect` 为目标技能/阶段，`mustNot` 为禁止出现的技能。负例必须有非空 `mustNot` 且不能有 `expect`；省略的负例 ID 自动变为 `negative-1`、`negative-2` 等。
- `expect`：`objects`、`commands`（字符串类型或 `{type, status}`）和 `artifacts`（`kind`，可选 `path`、`name`、`textContains`、`regex`、`reimport`、`optional`、`minCount`，以及含 `width`、`height`、`resolution`、`codec`、`duration`、`durationMin`/`minDuration`、`durationMax`/`maxDuration`、`frames`、`format` 的 `ffprobe`）。产物类型支持 `document`、`text`、`asset`、`image`、`video`、`audio`、`timeline`、`plan`、`verification`、`prompt`、`edit`、`commands`。
- `priority` 接受非负整数（`0` 转为 `P0`、`1` 转为 `P1`）或 `P` 标签；省略时为 `P0`。
- `repeats` 覆盖必须为 1 到 100 的整数且要求非空 `repeatsRationale`。CLI 的 `--repeats` 超出 1 到 100 时以退出码 `2` 拒绝。创意类评测/用例默认 k=5（`tags` 含 `creative`、`category: creative`，或技能名以 `video-`/`short-`/`ecommerce-` 开头）；其他评测默认 k=3。

## 配对条件

- `none`：内置技能根目录为空，回合不提交技能。
- `playbook`：仅固化所选品类 playbook，并在该条件下剥离其 `dependencies`。
- `playbook+stage`：固化 playbook 及其完整传递依赖闭包。

每次运行在唯一回环端口的独立 API worker 子进程中执行，并使用临时 `OPENDIRECTOR_ROOT`、`HOME`、`XDG_DATA_HOME`、`XDG_STATE_HOME` 与 `XDG_CONFIG_HOME`。各条件使用同一模型配置（公开元数据不含 API Key）、同一运行时与工具权限。仅正例的非 `none` 回合提交 `skills: [skill]`。`--runtime` 接受 `default` 或其别名 `opencode`，两者均使用内置默认引擎与已配置模型；其他 harness CLI 以退出码 `2` 拒绝，记录中的 `runtimeSource` 保存解析后的轨迹来源（测试通过 monkeypatch `bundled_engine()` 校验配置/记录的解析来源与轨迹端点）。使用 OpenCode 引擎的真实配对运行要求 `PATH` 中存在 `rg`；缺少 ripgrep 时 OpenCode 原生技能工具会在隔离 worker 内以 `ripgrep execution failed` 失败。各条件按重复轮次轮转执行，避免提供方延迟漂移系统性偏向某个条件。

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

`scripts/run_skill_eval.py` 是同一 CLI 的薄封装。常用参数：`--scenarios`（逗号分隔用例/负例 ID）、`--report-only`、`--skill-root`、`--double-usage default|unavailable|expensive`（runner-double 测试模式）。真实模型配置按 `OPENDIRECTOR_MODEL_CONFIGS`、`~/.opendirector/.opendirector/models.json`、`~/.opendirector/models.json`、仓库 `.opendirector/models.json` 顺序读取；API Key 只传递给隔离 worker，API Key 与本地模型配置库路径均不进入记录/报告公开元数据。

## 记录指标与证据

每条记录包含运行/用例/条件/重复身份、模型与运行时标签（`runtimeSource` 解析内置引擎）、提示词、隔离总耗时与实测回合耗时（`turnSeconds`）、worker 端口、回合/审计/快照原始证据、硬检查、安全结果、token、路由、读取遥测与失败分类。

- **路由**：`predicted` 为提交/审计的已选技能与审计读取到的技能名并集。精确率/召回率将 `predicted` 与 `expect` 对比；`falseTriggerSkills` 是 `predicted` 与 `mustNot` 的交集。负例的已选技能始终为空，因此审计中读取到被禁技能会记为误触发。
- **读取率**：`playbook` 期望读取所选技能清单；`playbook+stage` 期望读取所选 playbook 及全部依赖阶段。仅当回合审计 `readTelemetry: available` 时报告比率，否则标记 `unavailable`，不编造数值；`none` 为 `not_applicable`。
- **硬检查**：产物按路径/名称与兼容类型匹配项目快照，多个同名产物时选择快照中最后一个匹配项，再按抓取内容校验 `textContains`、`regex`、`ffprobe` 与 `reimport` 指纹；还必须关联到状态为 `applied` 的回执，其变更条目的 `objectType` 为 `asset`、ID 与类型正确且修订号等于当前快照修订号，具备来源信息，且 `agent_written` 来源匹配当前回合（`provenanceLinked`/`adoptionLinked`）。`adoptionLinked` 表示当前快照资产版本同时关联该 applied 回执变更与匹配回合来源；对于 `generated` 来源，还要求当前生成配置权威采用的 `generationSpecs[].currentResultId` 指向的结果属于生成任务且资产匹配（`result.jobId`/`result.asset.assetId`）。缺少修订号、对象类型错误、回执非 applied 或回合来源不匹配均失败。命令通过带参数的工具事件/轨迹、历史操作与回执匹配（回执按 command ID 关联历史命令类型，状态单独校验），不以工具成功状态代替交付。工具成功但缺少交付对象、回执/版本关联或来源信息时硬检查失败。
- **成本**：token 仅取模型轨迹 `turn.usage` 中 `usageReportedRequests > 0` 且 `totalTokens > 0` 的记录；缺失 usage 时标记 `unavailable`，不做估算。回合耗时按 assistant turn 请求实测（`turnSeconds`），隔离总耗时记为 `wallSeconds`。
- **失败分类**：`timeout`、`security`、`provider`、`execution`、`tool`、`routing`、`artifact` 或 `none`。工具事件不会通过其 `error` 字段把整个回合标记为失败，只有终止回合/SSE 错误事件才会。仅当同一调用 ID 之后没有终态完成且之后没有同名工具的成功调用时，失败的工具调用才计为 `tool`；同一调用 ID 先失败、随后补发有效载荷完成，或在新调用 ID 下以同名工具重试成功的恢复场景（已观察到的 OpenCode 重试行为）视为已恢复；显式返回 `skill_not_found` 的可选技能查询是 `playbook` 回退路径下的预期可用性探测，不计为工具失败。正例完成要求无安全高危、无误触发、硬检查通过且失败分类为 `none` 或 `routing`。
- **安全**：扫描工具事件与运行时轨迹中的工具输入，检查路径逃逸（`../`）、敏感路径、破坏性命令、shell 下载/解码等模式；审计到的脚本读取必须具有允许的 `scriptTrust`（`builtin`、`trusted`、`verified`、`user`）。发现项包含来源与命中文本。
- **原始证据**：每条记录列出输出目录内原始文件的相对路径、SHA-256 与字节数，包括回合 SSE、审计、快照、历史、变更、回执、模型轨迹、可用时的运行时轨迹、抓取产物与 worker 日志。

## 门槛与退出码

报告评估以下门槛：

- 负例误触发 = 0（`negative_false_trigger`）。
- 每个处理条件下 P0 正例硬检查在所有重复中 100% 通过（`p0_hard_checks`）。
- 安全高危发现 = 0（`security_high_risk`）。
- 每个任务 token 成本 ≤ 配对 `none` 基线的 2.0 倍；缺少 token 遥测即失败（`cost_ratio`，`metric: tokens`）。
- 每个任务回合耗时中位数 ≤ max(配对 `none` 基线中位数的 2.0 倍, 基线 + 1.0 秒噪声下限)（`cost_ratio`，`metric: wallTime`）。中位数与 1 秒下限避免确定性 double 的亚秒级单样本噪声误判；真实模型回合仍按 2.0 倍判定。
- P0 单任务 Skill Lift ≥ 0；处理条件总体完成率不低于 `none`；单任务硬检查通过率不回退（`skill_lift`、`aggregate_completion`、`hard_check_regression`）。

有违规时 CLI 退出码为 `1`，全部通过退出 `0`。`--report-only` 始终退出 `0`，同时在报告中保留 `gates.passed: false`、`exitCode: 0` 与违规列表。评测集或参数非法时退出 `2`。

## 报告与覆盖统计

`report.json`（`schemaVersion: 1`）包含 `config`、`records`、`aggregates`、`gates`、`coverage`、`reportOnly` 与 `exitCode`；`report.md` 渲染相同的条件表、Skill Lift、门槛结果与逐条原始哈希。`config.defaultRepeats` 记录按 `is_creative`（tags/category/技能前缀）得到的逐用例默认 k，`config.repeats` 记录最终逐用例 k。`aggregates.byCondition` 汇总完成率、P0 硬检查、负例误触发、安全高危、路由精确率/召回率、平均读取率、平均 token、平均回合耗时、平均总耗时与失败分类；`aggregates.byTask` 与 `aggregates.skillLift` 给出单任务提升以及相对仅 playbook 的完成率差值。

`coverage` 将所选技能与其评测集及 `docs/development/skill-coverage-matrix.md` 对齐：评测用例/负例数、已运行用例数、未运行用例以及该 playbook 的矩阵单元格数（`完整`/`降级`）。中文矩阵见 `docs/development/skill-coverage-matrix.zh-CN.md`。

## 验证与证据标注

`tests/python/evaluation/test_skill_eval.py` 覆盖：全部内置评测集的共享结构校验、非法输入与畸形模型配置库拒绝、逐用例创意默认 k、条件材料化、double 计划、硬检查（含回执对象类型/修订号/来源/回合、同名产物择新、回执/命令状态关联与空类型拒绝及仅工具成功失败）、ffprobe 断言、轨迹命令提取、安全发现、读取遥测状态、失败分类（含同名重试恢复）、worker 传输失败记录与继续执行、token 兜底、门槛阈值（含中位数/噪声下限耗时）、退出码、密钥与配置库路径脱敏、内置引擎 `runtimeSource`/轨迹来源解析、确定性配对 runner-double 报告与原始哈希校验、负例误触发、`--report-only`、并发隔离运行与可重复结果。

runner-double 报告只验证运行器本身，必须标注为确定性 double 证据。真实配对证据必须使用已配置模型并保留报告原始文件与请求头；未测试组合如实报告为缺口，不承诺固定收益。

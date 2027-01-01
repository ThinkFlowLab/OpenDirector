# 项目记忆决策记录（RFC #579 D3–D6）

本文记录 RFC #579「待确认」项的处理状态、已落地证据与仍需产品/标定决定的问题。实现契约见 [项目记忆 Sidecar](agent-memory.md)，基线见 #579。

## 状态总览

| 项 | 当前处理 | 状态 |
| --- | --- | --- |
| D3 触发与保留 | 标定脚本与校验已实现；保留临时参数，真实长任务运行需显式审批且尚未执行，不预设阈值结论 | 未收口 |
| D4 后台预写摘要 | 默认关闭；当前没有后台预写路径，摘要仅在回合请求内按需同步生成；开启需单独设计与审批 | 已收口 |
| D5 100 对话上限 | 既有删除/归档能力已覆盖，不需要新增实现 | 已解决 |
| D6 每人一线程 | 需要产品决定并补充用户身份/权限模型，不进入本轮 RFC 实施 | 待产品决定 |

## D3：触发与保留（未收口，标定入口已实现）

`buffer=15%` 与 `keep=15000` 仍是临时起点，不是已标定默认值；压缩模式默认 `off`，只有显式配置 `OPENDIRECTOR_COMPACTION_MODE=local|native` 才启用。标定入口为 `scripts/bench_compaction_calibration.py`：

- 确定性模式 `--mode deterministic` 用固定长任务、固定事件序列与 20 万窗口重复运行 3 次，输出字节一致的 JSON，覆盖阈值触发、压缩前后占用、缓存重建成本与任务检查；当前确定性场景 16 轮、在 8/12/16 轮产生 3 次边界推进的本地压缩。`--validate` 重新校验 receipt 并拒绝零压缩、脏工作区、非法代码 SHA、任务/质量检查失败、变量不一致、缺逐轮 usage 或夹带原始 trace 的样本。
- 真实 provider 模式 `--mode provider --approval-id ... --provider-config ... --raw-out PATH` 需要显式审批标识、provider 配置与本地原始输出路径，不进入 CI；任务 `compaction-dependent-long-task-v2` 包含 12 个依赖前序步骤代码的长任务步骤，要求每步长回复、逐轮 usage、精确审计行与完成标记；脚本同时运行 3 次压缩运行与 3 次无压缩配对基线，并记录代码 SHA、任务摘要、模型、harness、参数变量摘要、两组变量摘要、逐轮 usage、压缩事件与 before/after 指标、逐轮回复文本与客观质量检查、两组费用及合计、原始 trace 哈希（原始 trace 不入库；provider receipt 含合成任务回复文本，仅写入显式 `--raw-out` 本地文件，不作为普通提交附件发布）。provider 模式必须提供 `--raw-out`；stdout 只输出去除 `replyText` 的 sanitized 摘要（原 receipt 的 `validation` 改记为 `rawValidation`，因为该摘要本身会被 `--validate` 拒绝），并带 `export.kind=sanitized` 与原始 receipt 的 `rawReceiptSha256`，便于在分享前核对本地证据文件而不泄露逐轮回复文本。仅支持 `runtime=default`（内置 harness 才会产出逐轮 `turn.usage`）；非 default runtime 在 preflight 拒绝。上下文窗口从显式环境变量或所写模型配置的 `contextWindowTokens` 取得，未知窗口在 preflight fail-closed（`compaction_fail_closed:context_window_unknown`）；`outputReserveTokens` 同样必须由环境变量或模型配置显式提供，缺失时 fail-closed（`compaction_fail_closed:output_reserve_unknown`），不再静默按 0 启用。校验器从记录的逐轮回复文本独立重算完成状态、标记/审计行/字数/字符数并重算质量检查，再按已核 usage 与冻结 pricing 重算每次运行费用及合计，同时重算 usage 合计与压缩计数，拒绝自报字段与回复证据不符、费用与重算值不符（包括全部改成 0）、usage/压缩合计不符以及 `raw_trace` 等别名原始 trace 载荷。任一无效样本（零压缩、基线出现压缩、基线质量/变量漂移、缺少配对基线、marker-only 质量、缺 usage、证据矛盾）非零退出。
- 当前状态：确定性模式与无效运行拒绝测试已本地通过；真实 provider 运行未执行，因此 D3 保持开放，待真实长任务满足“至少 1 次可观察压缩、3 次一致、完成/质量不回归”后的证据再决定保留、调高或调低阈值。

## D4：后台预写摘要（已收口：默认关闭）

当前实现没有后台摘要预写任务、队列或定时器。回合路径在需要时读取既有摘要并调用选择器构建本地摘要：读取历史摘要通过 `asyncio.to_thread` 执行，摘要生成与 `append_summary` 写入在回合请求内同步完成并按失败回滚（见 [agent.py](../../apps/api/src/opendirector_api/agent.py) 的回合摘要段，以及 [context_selector.py](../../packages/core/src/opendirector/agent/context_selector.py)）。#582 测试覆盖默认 `off`、未知模式 fail-closed、摘要失败回滚、摘要校验拒绝与回滚后指纹一致（`tests/python/agent/test_compaction.py`）。因此后台预写摘要维持默认关闭；若要引入后台预写，需要单独设计、审批以及并发/一致性与回滚验收。

## D5：100 对话上限（已解决）

结论：不再需要为 100 对话上限单独实现「删除、移出主文件归档或提示清理」。旧的硬上限已在 `[feat] assistant: rename and delete conversations (#723)`（`ecd6b79d91`）移除；会话列表不再在 100 条处拒绝新建。既有回归 `check_empty_current_session_can_be_reused_when_history_is_full`（[test_assistant_conversations.py](../../tests/python/agent/test_assistant_conversations.py)）验证 100 条后复用空会话，并允许创建第 101 条。

现有删除与会话沉降链路：

- `DELETE /projects/{project_id}/agent/conversations/{conversation_id}`（[agent.py](../../apps/api/src/opendirector_api/agent.py#L1390)）先停止正在生成的运行、取消排队消息，再进入 `Conversations.delete`（[agent.py](../../apps/api/src/opendirector_api/agent.py#L788)）。删除会拒绝正在删除的会话上的新消息，删除后提升保留会话或为最后一个会话建立空替换，清理 harness session 目录，并在 `memory/.lock` 内移除该会话的 journal 与游标；工程级 records 保留，`off` 模式不触碰 sidecar。
- 会话存储 v3 将归档、草稿与消息 stream 分开，删除通过 journal 同步归档目标并支持失败恢复；`ConversationIndex.settle_streaming`（[conversations.py](../../packages/core/src/opendirector/agent/conversations.py#L1637)）在读取/删除路径把遗留的 `streaming` 回复沉降为 `interrupted`，避免删除后留下永远流式状态。
- 删除/抑制后的记忆 tombstone 门禁在 `tests/python/agent/test_memory_render.py` 与 `tests/python/agent/test_memory_api.py` 中；会话删除与存储恢复的既有回归包括 `test_delete_an_archived_conversation_keeps_the_active_one`、`test_delete_a_generating_conversation_stops_the_run_first`、`check_delete_the_last_conversation_starts_a_fresh_one`、`test_deleting_a_conversation_keeps_its_traces_and_project_assets`、`check_memory_conversation_delete_removes_journal_and_state_cursor`、`test_delete_syncs_archive_target_before_journal_removal`、`test_crash_during_delete_restores_archived_conversation`（`tests/python/agent/test_assistant_conversations.py`、`tests/python/agent/test_conversation_storage_v3.py`）。

因此 D5 以删除路径和现有测试为证据关闭；后续若产品要求「自动归档旧会话」或「列表分页/清理提示」，属于新的 UI/产品需求，不是本 RFC 的未实现项。

## D6：每人一线程（待产品决定）

这是产品决策，不是 RFC #579 的实施缺口；本轮不实现，也不影响选择器、压缩或记忆门禁的合并。产品未决定前保持现有「会话按工程共享」的行为。

### 现状约束与证据

- **会话属于工程，而不是人。** `ConversationIndex` 默认会话 id 由工程 id 派生（`uuid5(project_id, 'assistant')`，[conversations.py](../../packages/core/src/opendirector/agent/conversations.py#L566)），`activeId`、命名会话与历史消息都存放在工程目录的会话存储中。
- **草稿按客户端分区，但消息历史共享。** 存储 v3 将草稿写到按 `clientId` 分区的文件（`_draft_path`，[conversations.py](../../packages/core/src/opendirector/agent/conversations.py#L598)）；会话与消息没有经过认证的用户所有权维度。
- **记忆按工程存与查。** `MemoryRecord.projectId`、记录 id 与 sidecar 目录都以工程为边界，`scope` 当前只有 `project`；证据引用 `conversationId`，不记录用户。即使会话按人拆分，只要抽取结果仍写入工程级 active 记录，其他协作者仍可检索到该内容。
- **协作当前是串行编辑。** 同一工程同时只有一个编辑者（`take_edit_ownership`，[local_projects.py](../../packages/core/src/opendirector/infrastructure/local_projects.py#L539)），其他会话自动转 preview；本地/LAN 入口目前没有多用户账号身份。没有稳定用户身份时无法定义「每人」的 owner。

### 需要产品回答的问题

1. **目标场景**：要解决的是个人偏好与私人对话隔离，还是多人共享工程时区分各自的任务线程？是否允许同一工程内同时存在私有线程与共享线程？
2. **身份来源**：用户身份来自桌面本地账户、LAN 具名用户、云端账号还是仅浏览器 session？没有可验证身份前，按 session 分线程是否足够，是否接受换设备后无法归属？
3. **隐私与可见性**：私人线程的消息、工具轨迹、引用的素材和从中抽取的记忆，哪些对其他协作者可见？项目级 active 记忆是否会被扩散？删除、导出、审计与保留策略按人还是按工程？
4. **检索范围**：从个人线程抽取的记忆是仅本人可检索，还是可提升为工程共享记忆？跨用户引用/证据展示如何处理？选择器上下文预算和记忆注入需要按用户过滤而不是仅按工程过滤。
5. **会话归属与生命周期**：创建、重命名、删除、转移、成员移除后的会话归属；现有 `activeId`、按客户端草稿和默认 id 迁移如何处理；旧工程级会话视为共享历史还是归属某个默认用户？
6. **协作后果**：只有按人会话而 L3/L4 工程写入仍串行时，多人会误以为可以并行创作；是否同时需要消息作者、并发轮次约束、编辑锁/合并与通知？若只做私人对话隔离，是否明确说明项目状态仍按单一编辑者协作？

### 备选方向（尚未选择）

- **A. 保持工程级线程（现状，默认）**：不改 schema、API、权限和记忆范围；继续用命名会话/删除管理历史。适用于没有多用户身份与隐私要求的情况。
- **B. 每人私有线程 + 工程共享状态**：需要先有身份与权限模型，将会话 owner、消息可见性、私有/共享记忆范围、按用户检索过滤、删除与迁移纳入存储/API/UI 契约；不能只给 `conversationId` 加用户后缀。
- **C. 共享线程加作者标识**：允许同一共享线程内区分作者并协作，但需要消息作者、并发/流式冲突控制、编辑权与通知；与「每人一线程」是不同产品方向。

### 决定前的门槛

若产品选择 B 或 C，至少需要补充：用户身份与认证边界、隐私/保留政策、记忆的用户维度与检索规则、迁移和旧工程兼容方案、并发协作的编辑契约，以及对应验收测试。缺少这些输入时不在 #579 范围内实现 D6。

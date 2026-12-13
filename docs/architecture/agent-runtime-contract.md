# Agent 会话、运行与执行记录契约

日期：2026-11-22。覆盖 M8-01～M8-05。权威结构为 [assistant.schema.json](../../packages/contracts/schema/assistant.schema.json)，已纳入离线 Python／JavaScript 校验和生成的 TypeScript 类型。

本文落实 [M8 运行方案](../draft/m8-agent-runtime-architecture.md)中的运行账本。M8-01 交付存储及只读查询，M8-02 接通内部桥接，正式规则见[工具契约](agent-tool-contract.md)；M8-03 接通真实模型循环、运行提交 API／CLI、基础停止和上下文配对，M8-04 补齐结果核对、停止结算和显式恢复，见实施记录。M8-05 已交付上下文压缩、检查点及共享 Skill 调用，见[技能库契约](skill-library-contract.md)和验收记录，不公开任意工具执行入口。

## 1 身份与所有权

| 对象 | 身份与固定内容 |
| --- | --- |
| Session | sessionId、projectId、revision、显示标题、草稿、contextEpoch；消息独立追加，不逐 token 重写会话 |
| Input | requestId、projectId、sessionId、原文、明确节点／结果版本引用、可选 previousRunId 与 skill；接受前验证引用归属并固定快照 |
| Run | runId、原 Input 及指纹、可信来源、选定模型身份与版本、工具目录版本／名单、授权、固定预算、累计用量、状态与结束摘要 |
| ModelStep | 宿主 id、Run 内 sequence、请求上下文依据、正文／思考检查点、完整响应、服务商必要协议扩展及用量 |
| ToolCall | 宿主 id、stepId、批次内 sequence、providerCallId、工具名、原始 arguments 字符串、basisRefs、状态及结构化结果 |
| OperationLink | callId、从 0 开始的 subIndex、operationId、完整公共 Command、派发状态及正式 Receipt |
| JobLink | callId、operationId、jobId、是否等待、公共 job.get 的观察快照；任务完成及采用事实沿用原公共结构 |
| ReadBasis | 不可变 id、对象版本、节点结果选择及选择版本、固定读取快照、内容指纹 |
| SkillEvidence | 技能身份、版本、来源、固定指令、资源指纹与完整 snapshot（元数据、正文及文本资源） |
| ContextCheckpoint | contextEpoch、摘要、读取／Skill 依据、未完成调用、Job 身份及 coverage（分组、原记录指纹、用户输入和摘要步骤身份） |
| RunControl | 恢复 requestId、原请求及指纹、接受时的 executionEpoch；只证明恢复请求已接受，不冒充完成 |
| Message | 独立 messageId，关联 Session、Run 和工程，保存用户原输入及宿主提交的最终显示文本 |
| RunEvent | Run 内严格递增 eventSequence、明确事件类型及其专属 payload、提交时间 |

requestId 全库唯一。同一身份、同一 Input 返回已有 Run 的最新事实；不同 Input 拒绝为 `AGENT_REQUEST_ID_REUSED`。重试不会套用刚变化的模型配置或 Skill，也不重复添加用户消息。模型绑定只保存 modelId、connectionId、modelRevision、providerId、modelName，不复制密钥。

providerCallId 只在一个 ModelStep 内要求唯一；模型下一轮再次使用相同 ID 或参数仍产生新的宿主调用身份。OperationLink 的 operationId、子操作序号和原信封固定，正式回执必须匹配工程、操作身份与命令名。Job 必须来自该调用的正式 accepted 回执。现有生成／编辑／渲染命令每次接受一个 Job，不猜测未来多 Job 命令的映射。

读取依据、技能依据及上下文检查点必须属于同一个 Run；previousRunId 必须属于同一工程和会话。草稿采用 Session revision 校验，接受输入不清空其他未发送内容。

## 2 存储与提交边界

使用应用路径提供器的 `data/assistant/runs.sqlite3`，独立于工程库及模型凭据库。目录权限 0700，数据库 0600，当前 user_version=1；未知版本明确拒绝，不转换旧工程或旧聊天数据。空列表查询不创建数据库。

Session、Run、分类执行记录、消息、事件和用量条目分别存储，并为工程范围、原请求、调用顺序、操作身份及 Job 身份建立索引或唯一约束。活动 Run 的工程唯一性由 SQLite 唯一索引和事务共同保证，不只靠单进程内存锁。

下列事实在一个短事务内保存：

1. 接受 Input、创建 Run、固定 Skill、追加用户消息及 accepted 事件。
2. 模型额度预留、ModelStep 派发记录及事件。
3. 完整模型响应、有序工具批次、累计用量及 completed 事件；任何一项失败都回滚整批。
4. 原命令意图、派发记录、正式回执及对应事件分别在各自提交点落盘。
5. 最终状态、显示消息、未派发调用的结果及 finished 事件。

事务内不请求模型、不提交工程命令、不等待 Job，也不持有工程编辑锁。AgentStore 与工程数据库不宣称跨库原子性；后续桥接器必须先保存原信封和派发记录，提交公共命令，再保存正式回执。

模型部分文字约按 100 ms 或 4 KiB 新增内容合并持久化，结束时显式 flush。ModelStep 保存当前累计文字，`model.partial` 事件仅保存本次增量，避免每条事件复制全部前文。关键工具批次不经文字缓冲区。当前交付缓冲组件，实际生产模型流接入在 M8-03；原基础聊天没有切换存储方式。

单条记录最多 2 MiB。公共列表同时按条数和约 4 MiB 内容预算分页，完整记录不截断；数据库逐行读取，达到体积上限就返回续读游标。事件从 1 开始，本阶段不清理事件；超前游标明确报错，已读到末尾返回空列表和相同 nextSequence。

## 3 状态与中断规则

Run 活动状态为 `queued/running/waiting_jobs/reconciling/stopping`；`interrupted` 需要后续显式恢复；终态为 `succeeded/stopped/failed/needs_input`。活动或中断 Run 的 completion 为 pending，finishedAt 为 null；终态具有结束时间及 complete／partial／none 结果。succeeded 必须 complete。

状态迁移由服务统一检查。终态不能修改；相同终态提交可重复读取。succeeded 不允许遗留待执行调用或要求继续等待的 Job；用户只要求提交生成时，JobLink 可明确设置为不等待，运行完成不等于 Job 完成。

同一工程只允许一个活动 Run，等待 Job 也占用活动位置。其他工程独立接受；用户的普通工程操作继续可用。存在已派发或未知写回执时，新任务必须等待原操作核对，不能利用另建 Run 绕过未知写入。

停止方法持久化 stopRequested 闸门。后续模型、工具和新写命令不能派发；已派发操作仍能保存真实回执和 Job，不能冒充未执行。stop 入口取消正在接收的模型网络流，等待已派发公共写入独立结算，不硬取消整个 SDK 工具批次；重复停止不重复提交。结果未知时中断后续执行并保留原事实。M8-04 已接通正式核对与显式 resume，具体边界见第 8 节；仅查询或核对不会重放业务。

宿主启动将上次仍活动的 Run 标为 interrupted：模型保留部分文字，已派发未结算操作及调用标为 unknown，已有完整批次、原信封、回执、Job 和额度保留。重复启动不重复新增中断事件。此过程不重发模型、不提交工程命令、不自动轮询或取消 Job。只是读取记录本身不改变状态。

## 4 固定额度

| 字段 | 当前默认值 |
| --- | --- |
| modelRequests | 24 次；创建 ModelStep 前持久预留 |
| toolCalls | 60 次；完整返回批次统一计数，包括非法工具；超限批次全部标为 not_executed，不执行前缀 |
| jobs | 8 次任务提交预留；在派发 creation.submit／media.edit／timeline.render 原命令之前占用 |
| modelTimeoutMs | 120000；实际网络超时由 M8-03 执行器落实 |
| activeTimeMs | 600000；按稳定计量条目累计，重复结算不多计 |
| wallTimeMs | 1800000；从原 Run 接受时间计算，重开不清零 |
| toolResultBytes | 16384 UTF-8 字节；超长结果应投影并提供详情引用 |

预算在 Run 接受时固定。本阶段保留内部构造参数，不新增用户设置面板。提交被拒绝时保守保留 Job 预留，不能因响应未知释放后重复提交。正式回执与已接受 Job 的结算不因停止或额度耗尽被拒绝。

模型已经返回的超限批次仍完整记录并按实际数量计数，因此 toolCalls 可高于预算；后续不能继续派发该批次。实际已经消耗的活跃时间同样完整结算，不能只计到上限后丢失事实。额度耗尽不能阻止保存正式结果。

## 5 公共查询和 CLI

HTTP：`POST /api/v1/agent/query`，复用本机鉴权、Cookie CSRF、宿主工作准入和公共错误格式，响应 `Cache-Control: no-store`。该入口与已有工程 `/api/v1/query` 分开，七项能力纳入公共能力目录。

请求统一包含 contractVersion=1、projectId、query、payload。带分页的 payload 必须提供 after 与 limit（1～100）；RunList 另带可为 null 的 sessionId。

| query | payload 主体 | CLI |
| --- | --- | --- |
| agent.session.list | after、limit | `opendirector agent sessions --project PID` |
| agent.session.get | sessionId | `opendirector agent session SID --project PID` |
| agent.session.messages | sessionId、after、limit | `opendirector agent messages SID --project PID` |
| agent.run.list | sessionId、after、limit | `opendirector agent runs --project PID [--session SID]` |
| agent.run.get | runId | `opendirector agent run RID --project PID` |
| agent.run.records | runId、kind、after、limit | `opendirector agent records RID --project PID --kind model_step` |
| agent.run.events | runId、after、limit | `opendirector agent events RID --project PID --after 0` |

records.kind 可选 model_step、tool_call、operation_link、job_link、read_basis、skill_evidence、context_checkpoint、run_control。普通分页使用 nextCursor；事件使用 nextSequence、latestSequence、hasMore。CLI 同时核对响应工程、对象身份、记录范围、页大小、游标前进和事件连续性。

这些查询不增长工程 changeCursor，不产生撤销条目，不自动移动视角，也不扫描媒体或调用生成服务。现有基础聊天仍通过原 chat 接口；没有 Agent 运行的普通工程返回空列表，不虚构历史运行。

## 6 后续接入前提

M8-02 已实现工具参数严格校验、只读／写入授权、真实公共读取与 basisRef 的对应、公共版本条件及结果投影，见实施记录。账本继续保留原始 arguments，桥接器不把半截或错误 JSON 修复成可执行参数。读取依据的 selectionRevision 允许新空节点的初始值 0。

2026-11-22 收窄并接通的首批为八项创作工具（六项只读、两项写入），名单及边界见[运行方案第 5.2 节](../draft/m8-agent-runtime-architecture.md#52-首批八项创作工具)。独立节点移动、批量布局不交给模型，改名和操作撤销队列查询首期不独立开放；宿主确定新节点默认落点并在提交前固定到原命令信封，核对或重试不重新计算。现有运行账本、网页／CLI 能力和撤销基础保持已交付状态；M8-03 生产循环与公开提交接口已接通，原网页聊天未切换。

M8-03 已装配 openJiuwen、模型配置检查、生产输入准入、网络超时和基础循环。当前采用 PyPI 正式发布的 0.1.20，接受前检查框架可用性和固定发行版本；不再扫描 SDK 源码指纹。未安装或版本不匹配时明确拒绝，不创建无法执行的 Run。M8-04 用原 operationId 和命令信封核对未知事实，不能把中断标记视为已完成自动恢复。

M8-05 已由 ContextAssembler 消费固定 Skill 和检查点，提供共享技能导入及 API／CLI 指定调用，具体见第 9 节。记录入口拒绝凭据形字段，后续模型／工具适配器仍需处理错误或自由文本中夹带的秘密；不把字段检查宣传为任意文本的秘密识别器。

## 7 M8-03 运行准入与基础执行

| 公共请求 | HTTP | 关键字段／返回 |
| --- | --- | --- |
| SessionCreateRequest | `POST /api/v1/agent/session` | contractVersion、projectId、title；返回 SessionGetResponse |
| SubmitRequest | `POST /api/v1/agent/submit` | contractVersion、input、modelId、mode；202 返回 RunGetResponse，后续通过原查询观察 |
| StopRequest | `POST /api/v1/agent/stop` | contractVersion、projectId、runId；返回当前 RunGetResponse，已派发写入可能仍在结算 |

三项能力登记为 `agent.session.create`、`agent.run.submit`、`agent.run.stop`，不加入工程 Command 联合或工程撤销链。鉴权、Cookie CSRF、本机工作准入和 no-store 规则与只读 Agent 查询一致。

SubmitRequest.modelId 必须提供，可为 null；null 在首次接受时解析为默认文本模型，之后不随默认项变化。mode 为 read／write，由可信入口依据用户任务明确声明；read 只开放六项读取工具，write 开放八项工具，模型不能扩大权限。运行中再次核对固定连接与模型版本，变化时明确结束，不自动切换服务。

同一 requestId、Input 和原声明范围返回既有 Run，包括 queued、终态或 interrupted，不重复排队。配不同 Input、显式模型身份或 mode 拒绝为 AGENT_REQUEST_ID_REUSED；省略模型选择的重放不会套用新的默认项。CLI 接受响应未知时报告 AGENT_ACCEPTANCE_UNKNOWN，由调用方查询或以同一原请求重放，不能自动换身份重试。

ContextAssembler 从本会话正式账本组装历史和完整调用／结果对，实际发送消息先作为 ModelRequestBasis 保存，再请求服务；正文／思考和服务用量记录沿原 ModelResponse。2026-11-23 已按用户最终确认将初期48 KiB／160条策略替换为128,000 token工作预算及同会话自动压缩，详见第9节及[预算实现记录](../development/agent-context-budget-compression.md)。明确的节点／历史结果引用在接受前通过公共查询核对归属；新 Run 的写入仍需本次读取依据。

工具批次完整保存并通过严格校验后，框架按顺序派发；宿主再次核对原 JSON 和调用身份。非法、截断、额度超限批次不执行有效前缀，已知回执与未知事实不混淆。模型网络失败或终结不完整不自动重试；未知公共写入会中断运行并阻止新任务绕过核对。

正式创作文本的默认节点交付、直接保存与生成 Job 的区别，以及 API／CLI 验收依据见 M8-03 实施记录。

## 8 M8-04 核对、停止结算与显式恢复

| 请求 | HTTP／能力 | 结果 |
| --- | --- | --- |
| ReconcileRequest：contractVersion、projectId、runId | `POST /api/v1/agent/reconcile`；`agent.run.reconcile` | ReconcileResponse：当前 Run、RecoverySummary；不调用模型或提交新业务 |
| ResumeRequest：以上字段及 requestId | `POST /api/v1/agent/resume`；`agent.run.resume` | 202 ResumeResponse：requestId、当前 Run；接受不表示执行完成 |

恢复控制身份与原 Input.requestId 分开，全库唯一且持久。相同请求重放返回原接受事实和当前 Run，不再排队；换工程、Run 或载荷拒绝 `AGENT_CONTROL_ID_REUSED`。即使接受后立即崩溃，原请求重放也不能自动再启动；确认再次恢复须使用新的控制身份。CLI 响应丢失报告 `AGENT_RESUME_UNKNOWN` 并保留该身份，不自动换号重试。

RecoverySummary 按工具调用统计 completed、failed、notExecuted、pending、unknown，并返回 executionActive、canResume。unknown 包含仍无结论的关联写入；`canResume` 只表示事实与执行所有权满足恢复边界，实际准入仍检查原模型、目录和剩余额度。RunControl 可通过分类记录查询。正式定位在工具结果和 OperationLink.receipt 内，未提交证据在可选 recoveryEvidence 内，不伪造正式回执。

同一 Run 使用持久 ownerId 和递增 executionEpoch。唯一占有、状态迁移、控制接受记录原子提交；旧执行器不能派发或覆盖新状态。正式业务回执允许独立结算。核对先排除原执行者仍可能提交，再通过非阻塞工程队列／SQLite 写事务边界检查原操作；繁忙、不可访问或指纹不符保留未知，不能把一次 not_found 当作未执行证明。

找到回执后核对原请求指纹并补齐原结果。已完成调用直接复用；尚未提交的调用只有显式恢复才使用原信封、原 operationId、落点及版本条件继续。停止时将确定未提交的记录标为 not_executed，已提交成果继续保留。只读调用已执行但未保存结果时记为 `AGENT_READ_INTERRUPTED`，不虚构结果。恢复原写入发生版本／锁定／删除冲突时结束为 `needs_input / AGENT_RESUME_CONFLICT`，保留用户内容，后续以关联新任务继续。

仅 interrupted 且未 stopRequested 的 Run 可恢复；四种终态不重开。同会话尚有 interrupted Run 时拒绝新输入，防止新的历史上下文跨越未结清工具对。宿主退出停放为 interrupted，不替用户记录永久停止。启动只对已打开工程做一轮有界只读核对（至多 16 个 Run，在运行边界检查约两秒预算），不加载 SDK、不自动请求模型或提交新业务。

恢复从已持久化的完整模型／工具边界重新装配 ReAct，不恢复任意 SDK 协程栈。半截模型流仅保留记录，恢复可产生新的付费请求；最后完整回复已保存时直接完成，不重复调用模型。累计额度不重置，活跃时间按秒检查点及最终差额累计，不计离线时长；崩溃可能丢失不足一秒的未落盘间隔，不宣称精确计费。墙钟预算沿原 Run 起点。

本步不改网页界面，不开放生成、媒体编辑、时间线、Job 控制或网络工具。网页过程、停止和恢复反馈留在 M8-06。

## 9 M8-05 技能与上下文

Input 可选 skill={skillId,version}，version 可为 null，表示首次接受时解析当前版本；每次输入最多一个技能。选择参与原输入幂等指纹，原请求重放先返回已有 Run，不重新查询技能库。首次接受核对工具授权，在同一账本事务内保存完整 SkillEvidence.snapshot 和固定引用。库项更新或删除后恢复使用原版本及资源；后续输入不自动继承技能。共享目录的格式、管理路由和错误见[技能库契约](skill-library-contract.md)。

输入引用固定接受时的结果、素材与选择版本，记录 scope=input_reference，仅表达输入内容，不授权编辑。正文写入仍须本次 node_read 或新建回执提供的编辑依据。当前工程概况、授权目录、宿主工具事实及固定技能每轮重新组装，不以旧摘要取代正式事实。

历史按用户输入、完整执行步骤及其工具批次、最终显示文本分组。旧的大只读结果可投影为原记录定位并清空basisRef。当前Run最新完整工具批次始终保护，正常整理尽量保留最近两次工具批次，调用／结果和必要推理字段不拆对。工作预算128,000 token计入工具、系统规则、消息及可估算媒体；按已核对模型窗口扣除16,384输出预留及安全余量后收紧。未知分词器采用明确标记的保守估算，不虚构窗口。另设2 MiB文本JSON及512条消息资源保护，接近任一预算75%时自动整理旧轮次并继续同一会话。当前输入、必要技能／参考和最新结果本身仍无法容纳才明确AGENT_CONTEXT_LIMIT，不压缩掉最新依据以循环重读，不以新建会话作为常规处理。

摘要ModelStep.purpose=context_summary，ModelRequestBasis.compaction保存groupIds、sourceFingerprint、原输入runId及textFingerprint，summaryStepId=null；禁止摘要登记工具批次。较早用户输入与对应助手／工具轮次可共同整理，完整原文继续存档，不再把覆盖范围内全部原文加入后续请求。摘要沿原模型适配器、请求预留、超时、停止、实际用量与累计活跃时间，输出最多8 KiB。ContextCheckpoint.coverage必须指向同一Run已完成摘要步骤，覆盖范围、原始指纹、计划及响应严格一致；已完成响应在检查点失败后复用。ModelRequestBasis.contextBudget记录预算、计数器、估算及来源，实际用量仍以ModelResponse.usage为准。不承诺无限历史或绝对无损语义摘要。

摘要响应已保存但检查点未确认时中断等待显式恢复，复用原完整响应；检查点已提交而响应丢失同样复用，不重发摘要。半截流不形成检查点。摘要步骤不作为普通执行历史或最终任务回复，成功与否仍由正式工具结果判断。以上不重置预算、不扩大八项工具授权；网页入口仍待 M8-06。

## M8-06 网页输入与草稿

网页使用正式 Agent 接口；旧基础聊天保留独立 API／CLI 和数据，不迁移、不双发。当前模型工具仍是六项读取和两项文本写入。

ComposerDraft 为 `{parts, modelId, mode}`，parts 按原顺序包含 text、reference（nodeId／label／kind）、skill（skillId／version／label）。标签为原子输入，不以名称代替正式身份。只支持文本、当前画布节点引用和一个明确技能，未增加附件字段。

Input 可携带 parts；存在时 text、references、skill 必须与有序映射一致。参考文字为 `【参考：名称】`，技能文字为 `【技能：名称】`；重复引用保留标签位置但 references 按节点身份去重。纯文字 API／CLI Input 继续是独立有效格式，不转换旧记录或为旧字符串草稿提供兼容。

`POST /api/v1/agent/draft` 使用 DraftSaveRequest：contractVersion、projectId、sessionId、expectedRevision、draft；返回 SessionGetResponse。会话 revision 做 CAS，接受运行不消费或清空服务端草稿。网页获得已知接受结果后只清除本次仍未改变的输入，后续输入保留；未知响应保存完整原提交身份，手动核对，不自动重发。

浏览器按工程／会话缓存草稿和已确认的保存基线。比较内容不依赖 JSON 字段顺序；刷新检测外部修改，保留本页草稿并要求明确选择，不能用最新服务器基线直接覆盖。编辑器撤销历史按会话隔离，不跨会话恢复标签。

`agent.session.thread` 查询 ThreadQuery：sessionId、before（null 为最新窗口）、limit（1～50）；返回 session、按时间正序的 items、nextBefore 和当前工程 activeRun。以向前游标加载旧运行，不为打开网页读取全部历史。事件续接和分段记录查询只观察，不重新执行；收起、隐藏页面或切换工程停止观察，不自动取消运行。

CLI 可通过 `opendirector agent thread SESSION_ID --project PID --limit 30` 读取同一窗口，`opendirector agent draft --file draft-request.json` 写同一 CAS 草稿。

网页 `@` 只提供当前内容选择，接受时解析固定版本，不创建画布连线；引用不是写基线。图片与视频参考按模型及接入能力提交固定素材的真实内容，视频首期仅开放画面理解；音频、时间线和空白内容仍仅提供对象事实，不以元数据冒充画面／声音。已知不支持图片的模型仅提供图片属性；未知能力可实际提交图片，按服务响应报告，不自动降为纯文本重试。能力不足时不得伪造内容理解或依赖缺失内容继续创作；已接受输入完整保留，失败／停止后可恢复为草稿再调整。

成果根据成功正式回执按 Run／节点汇总，创建与后续保存合并为一个新增成果，部分成功仍如实展示。侧栏标签显式定位，全屏只读卡片固定本次 resultVersion／asset；后续人工改写不改变旧预览。卡片不提供节点历史、编辑、端口或额外大图，媒体沿共享播放协调器按需挂载，隐藏后暂停。正式媒体工具仍由后续阶段开放。

### M8-06 公共媒体输入补充（2026-11-22）

`ModelRequestBasis.mediaInputs` 为可选的媒体输入配方，每项包含 `messageIndex`、`runId`、`readBasisId`，指向同工程、同会话的固定输入 read_basis。纯文字与摘要步骤不添加此字段。read_basis 保存 resultVersionId、assetId、fingerprint、metadata 和 `contentAccess=image|video`，其指纹覆盖整个依据快照。派发前核对记录身份、指纹与原用户消息。历史轮次的媒体仍关联原用户消息，不能作为本轮写基线。

正式步骤记录保留完整文本消息和媒体配方；实际 HTTP 请求由同一配方重建为标准 `user.content` 文本与 `image_url`／`video_url` 数组。媒体字节只从公共素材读取入口获取，核对逻辑删除、大小、元数据及真实 SHA-256，再以本地 data URL 发送；不保存 Base64、不上传另一套远端文件、不使用临时路径代替正式素材。接受前完成当前显式媒体的格式／大小与可读性检查，失败保留草稿；后续步骤、跨轮次和恢复时重复校验原素材，不采用节点后来选中的新版本。

文本与工具采用128K token工作预算，不把Base64当作历史文字参与摘要。旧用户原文完整存档，固定媒体配方在原文压缩后通过只读参考投影保留，版本和文件校验不变。DeepSeek图片按官方1024 token／张上界计入，未接通媒体公式时标记估算未知，不冒充精确计数。媒体另沿用单文件及累计传输限制，并在发送前校验实际线载荷；过大时停止，不静默降采样或删图。已含媒体的会话切到无法提交对应类型的模型时停止相关请求，不偷偷丢弃历史媒体。

媒体读取、校验和编码在线程中执行，纳入原模型步骤超时与停止门禁；准备阶段停止后不得开始网络请求。模型目录统一提供 `capabilities.mediaInputs.image|video|audio`，移除独立的 imageInput 字段，不保留旧字段别名或迁移代码。每类包含：

- `model`：共享 model_inputs 的声明／发现结果，verified、unsupported、unknown。
- `adapter`：当前传输是否真正实现该类型提交。
- `status`：两者共同决定的有效能力；adapter=false 时固定 unsupported。
- `scope`：visual 或 none，当前视频只开放画面理解，不声称已理解声音。

unknown 仅在适配器有实际提交实现时允许请求服务商，不保证模型支持；缺少传输实现时不能因模型声明未知或支持而猜测请求格式。网页选择器与输入范围提示读取同一描述，不维护另一份模型白名单。当前 DeepSeek 对话传输开放图片，MiniMax 对话传输开放图片和视频；音频的模型能力与传输能力分别保留，adapter=false，不自动转写或提取音轨。

视频沿用共享文本生成接入的 MP4 内联格式、单文件 50 MiB 校验和累计 Base64 预算：MiniMax 累计估算不超过 60 MiB，实际请求连同工具和正文不超过 64 MiB 减去预留空间。图片和视频共同计入累计限制，不按类型各自重新获得一份额度。格式不符、超限、逻辑删除、文件缺失或指纹变化在可判定时拒绝接受，后续步骤失效则记录失败并保留正式输入及已有成果。仅提交原始固定视频，不自动截帧、转码或使用远端 Files API。视频音轨理解留作独立能力，不能把未开放音频伪装成已读取。

## M8-07 任务观察与等待检查点

2026-11-22：新增 `job_observation`／JobObservation 和 `job_wait`／JobWait 分类记录及对应事件，网页、API 和 CLI 共用。原 JobLink 继续要求本 Run 命令的 accepted 回执及提交额度预留；观察已有任务不伪造该关系，也不计入本 Run 的生成提交次数。

JobObservation 保存当前工程任务事实、来源 observed、最近调用及是否正在等待，版本不能倒退。JobWait 固定调用、任务集合、原 Run 截止时间和等待结果；完成结果不可修改。进入 waiting_jobs 前先保存任务依据与检查点，结果和工具消息结算后再继续模型。终态成功不允许遗留未结算的等待。

等待先订阅任务提交变化再批量读取，避免准备阶段丢失完成通知；按 500 ms 合并变化，5 秒兜底核对，不为每个任务开启高频全工程扫描。空闲期间只检查停止／所有权／原截止时间，不定期调用模型。网页对纯任务变化只读取任务记录，不反复加载完整模型上下文。

同工程仍只有一个活动 Run，waiting_jobs 占用该名额；普通画布和保存操作继续。停止助手结束等待与后续调度，不取消后台任务。到总墙钟上限结束运行并保留任务，之后用新请求继续查询；终态 Run 不重新打开。

宿主中断保留等待调用和原任务。核对只查询原任务与原控制回执：任务仍在运行时把原等待调用恢复为 pending，只有用户显式 resume 才继续等待；已完成的等待直接恢复已固定工具结果，不再次等待或重新提交。原任务异常／超时的检查点不会在恢复后继续依赖产物的调用。累计预算及截止时间不清零；原模型或工具目录改变继续按已有规则拒绝静默切换。

任务控制 OperationLink 使用既有准备、派发、回执及未知结果核对机制。`job.cancel/reconcile/resume` 已加入原操作检查允许列表；任务控制请求的远端 unknown 与 Agent 操作回执 unknown 分别表达，不相互冒充。实现和验证见 M8-07。

## M8-08 生成提交与等待恢复

`creation_submit` 通过公共命令接受正式生成 Job 后，先登记 JobLink 再结算工具；默认进入宿主等待，wait=false 则立即返回已接受任务。等待时间不计入活动执行时间，但沿用 Run 总时限。停止只停止助手等待。等待完成结果及其固定输出位置写入原工具结果，不能从稍后人工选择的其他节点版本冒领成果。

宿主中断或提交回执丢失时，先核对已冻结的原命令和回执。accepted 回执对应的 JobLink、原等待检查点可显式续接；已完成检查点直接恢复其固定结果。重复核对、恢复及调用不增加 Job，不使用新的模型／参数／参考重算原请求。等待发现 attention／timeout 时不继续依赖结果的自动流程，不重试付费生成。

固定框架执行仍使用 openJiuwen ReActAgent 顺序调度；模型原始批次与每次派发都由公共 JSON Schema 和宿主权限验证。SDK ToolCard 仅用于注册描述，工具 invoke 委托宿主读取原始正式参数，避免 SDK 的 Pydantic 参数转换损失 oneOf 或动态 parameters 字段；不修改 SDK 源码。详见 实施记录。

## M8-09 本地编辑与共用提交恢复

`media_edit_context`／`media_edit` 纳入原工具目录、读取依据、操作账本和额度，总目录为 25 项。Agent 直接调用公共 M5 媒体上下文与编辑命令；同类型追加历史，取帧登记多个新节点和 PNG 素材，不重新调用生成模型。几何／时间指令可仅依赖节点事实执行，不能据此宣称对话模型已理解画面或声音。

生成与本地编辑共用提交／等待／恢复协调：`creation_submit` 和 `media_edit` 的原 accepted 回执、JobLink 与等待检查点核对后，使用 `accepted_job_wait` 原因恢复等待调用。显式恢复继续原 Job 和累计预算；冻结信封、来源、操作及请求指纹必须一致。丢回执先核对原操作，核对不构造新命令。无变化的 applied 回执独立结算，不要求 accepted、JobLink 或等待；丢失该响应也不能改为重复编辑。

正式工具输出固定各成果所属的节点、结果版本和素材；多帧不是原视频节点的新内容。失败、停止、锁定、未采用及部分产出分别记录，不因一个节点未采用就丢弃其他成果。网页明确恢复原任务后可展示该 Job 的真实完成产物，普通只读查询不产生新增成果。当前采用提示可从最新画布选择核对，原工具回执和 JobObservation 不随之改写；详情被截断时不能把未知项报告成未采用。实现、真实原 M4 网页与重启／CLI 交接证据见 M8-09。


## M8-10 编排保存与成片交接

时间线写入沿既有读取依据、原操作信封和正式回执处理，timeline.create/edit/render 及 history.undo/redo 已纳入原操作只读核对范围。timeline_render 与生成／本地编辑共用 accepted_job_wait 检查点，恢复等待不重新提交渲染或重置预算。正式修改逐项保留，整轮不新增原子事务或回滚。

工具回执固定时间线／字幕的 documentVersionId；编排已保存不代表存在新成片。对话成果区区分未导出、旧成片需更新、固定成片已导出及当前未采用。全屏仅播放正式固定视频素材，旧回执不跟随手工编排漂移；用户可以进入原时间线编辑器接续。网页发送前结算当前打开时间线的详情及编辑队列，失败保留聊天草稿；其他对象仍可正常操作，服务端依据冲突拒绝覆盖外部变更。

上下文的完成调用及操作事实采用最近六项窗口，另保留未结算项和accepted任务；总数明确，完整原记录与历史覆盖检查不删除、不改写。M8-10阶段未扩大当时的文字预算；2026-11-23经用户确认调整为[128K token及自动压缩](../development/agent-context-budget-compression.md)，24次默认模型请求额度保持，不因扩大工具范围增加循环额度。

33 项工具只在模型／SDK 描述层精简重复 UUID 正则，宿主仍以权威 Schema 校验全部参数。摘要建议控制在 500 字内，实际输出上限保持 8 KiB；摘要请求计入同一运行的模型次数与额度。固定 SDK 回归验证完整批次配对、最新结算批次摘要、原输入保留及摘要失败后不执行写入。

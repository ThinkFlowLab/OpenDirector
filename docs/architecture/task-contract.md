# 公共任务契约与状态规则

M3-01 为模型生成、需要后台执行的媒体处理及渲染导出提供公共结构及纯状态校验，M3-02 已接通持久接受与输入冻结。权威声明为 [jobs.schema.json](../../packages/contracts/schema/jobs.schema.json) 和 [project.schema.json](../../packages/contracts/schema/project.schema.json)，服务端规则为 [rules.py](../../packages/backend/src/opendirector_backend/modules/jobs/rules.py)。M3-03 已接通宿主队列、执行器与检查点，M3-04 已接通正式输出登记与条件采用，M3-05 已接通公共查询控制、CLI 与任务面板。后续已接入真实模型与动效能力；当前受限并行、依赖和容量规则见[公共调度方案](../draft/task-scheduling-optimization-design.md)及验证记录。

## 公共调度更新（2026-12-09）

六类业务 Job 继续使用固定输入、正式执行器和原结果登记。新增 `task_plan` 仅跟踪 `task.plan.submit` 中的依赖步骤，目标和输入快照为空；计划成功表示全部步骤完成，不要求产生自己的 `outputs`。下文成功需正式输出的规则适用于产生素材的业务任务；检查及临时下载继续使用各自的报告、交付证据。

独立目标受限并行，同目标竞争写入保持顺序。动效独立输出、视频批量取帧与时间线下载仅读取固定来源，不增长来源 `runEpoch` 或使在途生成失去采用资格；时间线正式导出会追加来源历史，仍按同源写入处理。等待模型、供帧及编码资源与实际执行计时分开；远端轮询让出线程，保留原提交身份。队列容量在领域准备及占位节点创建之前预留，重放、控制和原产物补登记不重复占位。未知远端任务保守保留配额，不因重开或主状态变化自动重发。

计划绑定固定上游的具体输出槽位和确切结果版本；普通命令回执、检查报告及临时下载使用不同的类型，不伪造成素材。可用 `requireCurrent` 明确要求上游版本仍被采用，条件不满足时暂停相关分支并保留独立分支进度。取消计划阻止未提交步骤继续写入，已经接受的子任务保留。恢复重放原步骤操作身份，不新建第二次付费请求。

公共 Job 查询增加可选 `scheduling` 观察，既有任务面板展示等待原因和阶段耗时。阶段可能重叠，不能把各列相加当作总耗时。助手仍使用已有授权、提交工具和 `await_jobs`，不开放原始计划命令来绕过现有校验。原版与鸿蒙版共用以上实现。

## 任务适用范围

Job 表示需要独立跟踪执行、失败、取消、结果或恢复的后台工作。文本、图片、视频、音频及动效节点的模型生成使用 Job，耗时媒体处理及渲染导出复用同一基础；文本编辑、节点移动、裁剪框调整、时间线位置修改及编辑文档／参数／字幕保存使用普通命令，不自动创建任务或增长 runEpoch。

generation、media_edit、timeline_render 是执行类别，不是所有界面操作的分类。简单快速的处理可使用同步命令，不能据此绕过正式产物的来源、版本及发布规则。当前 edited／rendered 结果仍受既有任务证据校验保护，同步快速产物的专属契约在相应编辑阶段补齐，不为普通保存创建占位任务。完整定义和示例见[任务与普通编辑的边界](../draft/m3-task-foundation-design.md#11-任务定义与普通编辑的边界)。

## 身份与固定输入

领域提交命令校验输入，并原子登记 InputSnapshot、Job 与接受回执。operationId 是提交意图，jobId 是接受后的任务；同一操作身份与相同请求返回原回执，内容不同则拒绝。回执丢失先按原身份核对，不换身份重新提交。

InputSnapshot 已是不可修改、不可删除的记录，保存本次实际配置、固定素材／版本、输入指纹与采用基线。Job 的 operationId、targetNodeId、kind、inputSnapshotId 沿用集合级不可变约束；执行器身份 executorKey、接受时间 acceptedAt 及可选 retryOfJobId 由领域更新校验保护。retryOfJobId 指向同目标、同任务种类、不同提交意图的原任务，禁止自引用和成环。

核对、恢复及补登记产物沿用原 Job。用户明确重新执行则创建新意图和任务，通过 retryOfJobId 保留关系。状态、取消、提交、检查点与采用均不存入接受回执。

M3-02 的接受处理器在写事务外检查文件并持有读取租约，在事务内重查正式配置、参考、素材及能力声明，原子登记快照、queued Job、runEpoch、回执与依赖。接受不增长 selectionRevision、不固定空白节点生成方式，也不生成正式结果。临时读取租约在提交后交接给任务的持久依赖占用，失败路径释放；原命令入口继续负责重放和事务回滚。

input-v1 已由正式 inputs.py 实现，仓储重算验证指纹，并校验配置和来源结果归属。快照保存完整追溯字段，指纹只计算执行语义，不对整个快照直接求哈希；移动、改名及来源通用 revision 不进入摘要。

## 主状态迁移

同状态可以更新阶段或补充事实，但仍受身份、时间、提交、输出和检查点约束。下表列出全部允许的跨状态迁移，未列出的迁移均拒绝。

| 原状态 | 允许的后续状态 | 必要条件 |
| --- | --- | --- |
| queued | running | 尚未请求取消，设置 startedAt；由宿主实际开始执行 |
| queued | cancelled | 请求取消并设置 finishedAt；尚未提交远端工作 |
| running | interrupted | 保留 startedAt、已知提交及检查点，finishedAt 为空 |
| running | succeeded | 正式输出非空、技术校验均通过、progress=1、无错误，设置 finishedAt |
| running | failed | 保存明确错误并设置 finishedAt，保留已有输出 |
| running | cancelled | 设置取消请求及 finishedAt；已提交或提交未知的远端工作必须确认取消 |
| interrupted | running | 有安全恢复依据，无取消或未知远端状态；原任务 attempt 加一 |
| interrupted | succeeded／failed／cancelled | 核对已发生事实后收敛，分别满足对应完成、失败或取消条件 |

succeeded、failed、cancelled 是终态，禁止回到排队或执行中。终态的 phase、progress、error、checkpoint 和既有完成时间不可改写；允许补充核对后的提交／取消证据、控制记录及有效迟到输出，不撤销已记录事实。

queued 不允许 startedAt、finishedAt、输出、错误或执行检查点，其提交状态必须为 not_submitted。running／interrupted 必须有 startedAt 且无 finishedAt；succeeded／failed 必须有开始和结束时间；cancelled 可发生在开始前。日期按实际时间比较，顺序为 createdAt ≤ acceptedAt ≤ startedAt ≤ finishedAt ≤ updatedAt，忽略空值。已登记的开始／完成时间不可改写，更新时间不能倒退。

## 阶段 提交与取消

phase 是当前阶段，progress 为 0～1 或 null；null 表示未知，不以阶段编造百分比。阶段名称由具体执行器定义，不绑定通用节点类型。

submission.state 与主状态分别保存。正常路径为 not_submitted → submitting → accepted 或 unknown；submitting 可继续核对，unknown 可核对为 accepted，accepted 在证据丢失时可标为 unknown。accepted／unknown 不能重新进入 submitting，禁止把未知请求当作新请求重发。远端身份一旦取得便不可替换。

只有上游明确拒绝、没有远端任务身份，且任务以错误 REMOTE_SUBMISSION_REJECTED 进入 failed 时，才允许 submitting／unknown 收敛为 not_submitted。超时和断网不属于明确拒绝。M4 适配器负责核对权威拒绝证据并映射该错误，不能用普通网络失败生成这一事实。

cancelRequested 只表示用户请求，设为 true 后不得回退。remoteCancellation 分别表达 not_requested、requested、confirmed、unsupported 或 unknown；requested／confirmed 必须有取消请求，confirmed 不得退回未知。cancelled 必须有取消请求；远端已提交或提交未知时还必须有 confirmed。用户请求取消后任务实际先完成，可以记录 succeeded 并保留取消请求，不伪造取消成功。

关闭网页、停止聊天及等待超时不改变 Job。任务是否仍占用素材由统一 holds_resources 派生：非终态占用；终态若 submission 为 submitting／unknown，或远端取消为 requested／unknown，或仍有 pending／running 控制请求，仍占用。素材删除、工程回收及节点上传替换复用该规则，不能仅凭主状态释放风险。

## 检查点与可用操作

checkpoint 保留 stage、attempt，允许可选 recovery，未提供恢复依据的旧记录不被推定可恢复。recovery 只接受三个明确分支：

| mode | 持久依据及前置条件 |
| --- | --- |
| restart_local | 尚未提交远端、尚无已登记输出，执行器支持从固定输入安全重新执行 |
| poll_remote | 已接受的远端请求及非空 remoteTaskId，只继续观察／取回原执行结果 |
| register_outputs | 非空 publicationIds，继续验证和登记已存在的产物，不生成新内容 |

执行器从受信注册表提供 cancel、reconcile 和 resumeModes。恢复需满足主状态 interrupted、恢复依据有效及受信能力支持。restart_local／poll_remote 还要求未请求取消、无未确定远端工作；register_outputs 仅验证并登记已有字节，可在取消或远端未知时执行，不重新调用模型，也不因此推断远端已完成。明确继续时 attempt 必须恰好加一，其余更新不得改变 attempt；已存在检查点不得删除。宿主还须在使用时核对实际文件、发布清单和远端证据，结构有效不证明文件已经存在。

执行器读取固定快照，报告阶段、可信进度、远端身份、检查点、实际产物和错误证据；不自行重写配置、采用节点结果或通过长数据库事务等待网络。宿主协调器负责调度、持久状态更新及调用公共结果登记流程。M3-03 已实现受信注册表、执行调用及 staging 产物交接，M3-04 已接通正式登记和采用；不能由客户端指定任意执行器或恢复脚本。

| 操作 | 可用条件及限制 |
| --- | --- |
| cancel | queued 可在执行器缺失时本地取消；运行／中断任务需执行器支持且无待核对远端事实；重复请求返回 CANCELLATION_PENDING，终态返回 JOB_FINISHED |
| reconcile | 存在未确定远端状态，或 interrupted 且远端 accepted，并且执行器支持核对；沿原任务查询，不能发送新提交 |
| resume | 满足上述安全恢复前置条件；没有检查点、执行器或支持模式时分别给出不可用原因 |

actions 返回每项操作的 available 和 reason。可用时 reason=null，不可用时必须有原因；已有 pending／running 控制请求时所有新控制返回 JOB_CONTROL_PENDING。控制命令在回执重放查找之后、同一业务事务内校验工程、目标任务、唯一 Job 版本及当前动作可用性，并在外部执行时再次核对能力及证据。查询后状态已变化，公共入口返回 VERSION_CONFLICT，不继续操作；纯状态校验器的内部冲突码不代替公共回执约定。

## 输出与采用

已有输出按 outputIndex 只追加，不允许移除、替换素材或改绑结果版本。存储校验继续验证槽位唯一、AssetRef 指纹、ResultVersion 的 jobId／outputIndex／asset，以及任务种类、输入快照操作身份和目标归属。失败或取消不清除有效输出；成功必须有正式通过校验的输出，M3-04 已接通实际字节及媒体事实验证。checkpoint.outputChecks 保存逐槽位验证事实，只能追加；仓储检查与正式输出一致，不能将执行失败或验证失败伪造为成功。

adoption_reasons 作为纯基线比较规则，检查目标存在及身份／类型、锁定、selectionRevision、runEpoch、配置版本集合和当前语义输入指纹。不比较普通 Node.revision、名称或位置，也不以配置版本列表排列变化判定过期。配置版本和输入指纹由领域解析器从当前正式状态计算，不能取自客户端自报。

较旧运行的输出保留为候选，不能覆盖新运行或用户选择。目标删除后不重建节点。M3-04 已将实际文件登记、结果发布、采用条件复核和 AdoptionRecord 写入接入同一业务事务，文件检查仍在写事务外完成。

## 查询与控制的结构

以下查询及控制已在 M3-05 加入公共联合及运行时能力，网页／CLI 共用原 query／commands 传输及操作账本，不另建任意任务创建入口。

| 契约 | 结构及语义 |
| --- | --- |
| job.list | 可选 statuses、targetNodeId、bucket、limit 和 after；limit 默认 50、范围 1～100，按 acceptedAt／id 倒序，用排他游标继续，after=null 表示首页；bucket 为 active／attention／finished 派生筛选 |
| job.get | 指定 jobId；返回 Job、可用操作、占用、固定输入及原有采用记录，成功不等于采用 |
| job.wait | 指定 jobId、afterRevision 和 0～30000 毫秒 timeoutMs；状态变化或终态返回，否则到期 timedOut=true，不取消任务；超前版本须明确拒绝 |
| job.cancel／reconcile／resume | 独立 operationId、projectId、唯一 Job expectedVersions 及 payload.jobId；不能覆盖执行器、快照、检查点或模型配置 |

查询响应带 changeCursor，任务自身带 revision；详情中的采用事实仍来自 AdoptionRecord。具体执行需保留工程归属、响应身份、游标和输入／结果关联校验。任务提交通过生成、后台媒体处理或渲染的领域执行命令完成，不提供任意 Job 创建接口；普通编辑／配置保存命令不隐式提交任务。

控制回执 outcome=applied 只表示控制意图已登记，不创建新 Job，也不代表远端完成或确认取消。可选 Job.controlRequests 保存每次意图的 operationId、action、createdAt、state 和错误，state 为 pending、running、completed、unknown、failed；同任务最多一个 pending／running。身份及已结束控制事实不可改写，原请求重放返回原回执，不重复外部调用。

远端控制使用独立工作线程，在事务外调用，先持久登记 running，再核对返回前后的执行事实。宿主退出或失去原执行上下文后将未确认调用记为 unknown，迟到回调不写入；原请求重放不能重发该调用。新明确核对意图才允许再次查询原远端工作。尚未发出的 pending 请求可以继续处理。HTTP 长等待通过异步延时和短只读采样释放共享命令线程，观察取消不影响任务。

## 存储兼容与后续边界

本步骤扩大 progress 的合法表示，并新增可选 recovery 和 retryOfJobId；已有合法记录无需补字段。未改变集合定义、数据库表或 schemaVersion，不需要仓储迁移。既有数字进度、空检查点和已完成工程样例继续可校验、保存及重开；不静默改写历史以满足新规则。非法时间、终态回退和证据不匹配应明确拒绝。

仓储通过 RecordAdapter.validate_update 在 SQL 更新前执行领域前后状态校验，提交时继续校验完整工程依赖；错误回滚同一事务的其他修改。通用仓储不硬编码 jobs 集合，其余领域默认不增加更新限制。

宿主重启默认策略已[确认并实施](../draft/m3-01-public-contracts-design.md#8-已确认的宿主重启默认策略)：原排队及中断任务需明确继续；已有产物只核对和登记，未知远端提交不重发。网页关闭而宿主仍运行时任务继续。所有继续操作仍受相同状态、安全恢复和版本校验。


## M3-03 执行与交接补充

Job 可携带 dispatch={state:ready|held,reason} 和 executionId。held 任务不能领取；executionId 只在首次领取或合法恢复领取时改变。checkpoint.executionOutcome 可保留 completed、failed、cancelled、interrupted 执行事实。新增字段不改集合或数据库版本，旧记录无需批量补字段。

宿主内部 job.record_event 使用同一工程操作账本和 ChangeSet，记录 system 来源、任务版本、执行身份及事件类型，与 Job 更新原子提交。EventCommand 只属于 OperationRecord 的内部请求分支，不属于客户端可提交或重放的公共命令；M3-05 的外部控制过程新增内部 control 事件，公共任务控制命令独立注册。

OutputManifest 记录 Job／快照／executionId／稳定输出槽位、种类、大小、指纹及暂存凭证。真实字节和计划保存在 staging/job-outputs，可从文件已发布但清单未完成的中断恢复；相同槽位不得改写内容。已有产物持久交接后先为 interrupted／awaiting_registration，M3-04 已注册本地结果消费者，验证并登记正式输出及完成事实。首次生成方式固定与自动采用独立判断；未采用不影响合法成功。

运行时执行器版本不符会暂停调度，不能改用新版本悄悄执行旧快照。正常退出先停止接受及保存中断事实、隔离旧上下文，再终止受管子进程；迟到的阶段和产物写入均被拒绝。完整实现和限制见M3-03。


## M3-04 完成与采用补充

PublicationManifest 为已有生成输出保存稳定素材／结果身份、原交接、executionOutcome 及 OutputCheck；不包含任意路径。JobResults 在写事务外验证实际字节及媒体事实，复用文件发布边界后，原子登记素材、结果、Job.outputs、采用／保留记录及节点更新，并写入 outputs_registered 内部事件。

当前通用生成成功条件是执行器明确完成、至少一个有效输出、所有交付槽位验证通过和远端事实已确定。任一槽位内容不合法时，任务失败而其他有效槽位保留候选；取消及中断的有效产物也不自动采用。仅未通过采用保护不使合法成功变为失败。M4 适配器负责具体模型数量、完整性及其他完成要求。

register_outputs 是宿主本地能力，不依赖原生成执行器仍存在，也不会重新检查上游文件后丢弃已有产物。未知远端事实先保留候选并等待核对；核对后的本地收尾不重新生成、不重复登记，也不重新执行已经记录的自动采用决策。当前只注册 generation 结果，media_edit／timeline_render 在对应后续阶段补齐适配。完整边界及恢复机制见M3-04。

## M3-06 综合验收

2026-11-15 已完成综合验收并确认最小任务基础闭环：真实隔离宿主覆盖并发原身份提交、固定输入、素材占用、锁定／删除、执行与发布边界强制中断、未知提交核对，以及浏览器关闭重开和 CLI／历史采用交接。该结论不改变契约或开放真实生成；厂商协议及实际模型由 M4 接入。

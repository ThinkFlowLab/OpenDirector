# 公共命令、查询与通知契约

本契约供 UI、内置 Agent 与 CLI 共用，业务行为承接 [M0 详细设计基线](m0-detailed-design.md)。M1-03 已交付公共内核、工程创建/重命名和 operation.get；M1-06 已交付 project.snapshot/project.changes、SSE 和客户端恢复，见 同步实现。其他创作命令按后续阶段开放，见 M1-03 实现。

四类基础节点新增及调整的载荷、状态前置、配置归属、导入确认与候选错误详情，以[节点契约详细设计](basic-node-contracts.md)为实施依据。节点公共基础已接通创建、布局、分组、锁定、删除与查询；node.save_text、generation.save、上传与参考写入已开放；素材删除实施见专项说明。下文代表命令保留原 v1 描述作基线，实际开放状态以能力目录为准。

## 1 命令信封与前置条件

```json
{
  "contractVersion": 1,
  "operationId": "00000000-0000-4000-8000-000000000101",
  "projectId": "00000000-0000-4000-8000-000000000001",
  "command": "node.move",
  "expectedVersions": [
    {"objectType": "node", "id": "00000000-0000-4000-8000-000000000002", "revision": 15}
  ],
  "payload": {"nodeId": "00000000-0000-4000-8000-000000000002", "x": 240, "y": 80}
}
```

operationId 由发起方在第一次提交前生成，网络重试沿用；创建出来的业务 ID 由后端一次分配并写入回执。命令信封禁止来源、锁定绕过及任意表名字段。可信入口补充 origin（ui/agent/cli/system）和关联会话用于诊断，不参与业务授权或差异规则。

expectedVersions 中 `(objectType,id)` 不重复。修改现存对象必须携带该命令要求的版本；不能传空列表获得无条件覆盖。创建命令只校验其依赖对象，服务端内部变更集合由用例计算，客户端不能决定漏改哪些关联对象。当前 HTTP 诊断 origin 记为 http，客户端不可在信封中自行填写来源。

| 命令 | payload | 必要前置检查 | 提交结果 |
| --- | --- | --- | --- |
| `project.create` | name | projectId=null、expectedVersions=[]；后端稳定分配工程身份 | 发布前提交 Project、回执与 ChangeSet；原 ID 重试定位同一工程 |
| `project.rename` | name | Project.revision | 只修改元信息，同名 noChange |
| `asset.register_file` | importToken、nodeId、name | 来源节点版本、未锁定、类型匹配，暂存文件和指纹有效 | 登记归属于已有节点的文件素材；正式结果及采用由 M2 用例组合 |
| `node.create` | kind、position、可选 title | 工程存在、类型能力已启用；省略 title 时事务内分配默认名称 | empty 媒体节点；subject/timeline 必须使用各自创建用例原子创建主文档，未交付时拒绝 |
| `nodes.add_assets` | 可选 sourceProjectId；items: asset、position、可选 title | 固定素材依据、文件可用及批量校验；跨工程先复制发布 | 原子创建新节点及引用结果，默认命名共用；同工程保留原素材，跨工程创建目标素材并记录 importSource |
| `nodes.import_files` | items: importToken、name、position、可选 title | 同工程暂存凭证、真实类型／编码和资源限额；先准备全部文件 | 原子创建素材、节点、uploaded 结果及采用；统一命名与可恢复发布 |
| `node.move` | nodeId、x、y | Node.revision，坐标有限 | 修改展示位置；锁定节点允许 |
| `node.set_lock` | nodeId、locked | Node.revision | 明确锁定或解锁 |
| `node.save_text` | nodeId、text、baseResultVersionId | Node.revision、基线选择相同、内容未锁定、kind=text | 原子登记 UTF-8 文本 Asset、ResultVersion、采用记录及当前选择；完全相同正文返回 noChange，不制造版本 |
| `node.select_result` | nodeId、resultVersionId | Node.revision、结果属于本节点、类型匹配、未锁定 | 只切换采用；新操作明确重选也增加 selectionRevision |
| `generation.save` | nodeId、specId、promptParts、modelBinding、parameterSchemaKey、parameters | Node/Spec 版本、独占归属、未锁定 | 保存配置，不运行；Reference 变更另走专用命令 |
| `document.save` | documentId、data | Doc/Owner Node 版本、类型规则、未锁定 | 正式文档修订和 DocumentVersion；相同规范化数据 noChange |
| `creation.submit` | nodeId、source、specId 或 documentId | 目标及配置版本、锁定、模型/工具可用、输入可解析 | 固定输入、增加 runEpoch、建立 Job，返回 accepted |
| `nodes.delete` | nodeIds、impactFingerprint | 目标及受影响当前对象版本、影响摘要、内容锁定 | 一次事务移除节点及当前关系，保留素材/历史/任务 |

以上是代表命令面，不是把全部系统挤入单个通用 update。每个命令注册独立 Schema、校验及用例；后续模型、主体、剪辑、字幕命令按阶段扩充。未实现能力在能力目录中不提供可执行入口，直接请求返回 CAPABILITY_UNAVAILABLE。

普通新建、关联创建与素材添加的 title 可省略；默认名称按统一规则在公共创建事务中分配。显式名称保持原有自定义语义，原 operationId 重试不再次命名，不覆盖用户后续改名。

节点支持范围按已注册类型及能力确定，不以表中首期六类作为长期分发上限。新文档节点可提供专属创建命令，原子创建节点和类型定义声明的主文档；通用 document.save 根据文档类型查找专属 Schema/校验器，creation.submit 根据能力查找输入解析和执行器。UI、Agent 和 CLI 共享能力发现，不分别维护节点类型白名单。已有版本的明确 Schema 校验仍保留，新增类型同步升级契约和兼容处理，见[节点类型扩展契约](m0-detailed-design.md#节点类型扩展契约)。

文本输入草稿单独保存为 `{nodeId, clientId, baseResultVersionId, text, updatedAt}`。用户明确保存才调用 node.save_text。Agent/CLI 直接保存正式文本也需要同样基线检查，不能根据前端是否有焦点改变规则。显示名称变化不改变文本字节指纹；不自动 trim 用户正文。

普通 `reference.add` 和 `node.create_connected` 将参考关系、本次提示词标签及必要的视频参数联动纳入同一正式事务。可选 `promptInsertion` 提供 UTF-16 选区和 `expectedParts`，核对提示词基线，拒绝过期位置及拆分字符；省略时追加到末尾。网页不再在参考回执之后补发配置保存。公共只读 `history.status` 提供下一步撤销／重做的动作身份、摘要、节点身份及可用性；`history.list` 保留供 CLI／Agent 查询，不提供任意恢复。详见动作边界实施。

## 2 幂等与事务顺序

幂等键为 `(projectId, operationId)`。requestFingerprint 使用 `request-v1 + JCS` 投影，包含 contractVersion、command、规范化 payload、expectedVersions；版本数组按 objectType/id 排序。排除传输等待时间、调用来源和本地日志字段。请求必须先满足结构约束，才计算规范化摘要。

1. 校验可解析的信封、结构和版本支持，计算请求摘要。
2. 查询已记录 operationId：相同摘要直接回放原回执，包括已拒绝回执；不同摘要返回 OPERATION_ID_REUSED。回放先于当前对象存在性及 revision 检查。
3. 在本地短写事务中重新核对操作记录、版本、锁定及领域条件。领域拒绝写入 rejected 回执，工程事实不变。
4. 成功时将对象变更、操作回执和一个 changeCursor 对应的通知记录共同提交。事务外执行耗时处理及模型调用。
5. 提交后发送通知；通知丢失不影响已提交事实，可按游标补读或重新获取快照。

Schema 非法、版本不支持或能力未开放等执行前拒绝不进入账本；可执行用例的领域拒绝持久记录 rejected。SQL/磁盘故障发生在提交前则不伪造永久 rejected：客户端用原 ID 核对或重试。发现相同 ID 正在事务内处理时先等待短暂完成，超时提示核对原操作，不建立另一项。

noChange 返回 applied 回执、空变化集和当前游标，持久记录该操作，但不增长工程游标。异步 accepted 回执作为接受事实不随任务完成改变；后续查询 Job 获取最新执行及采用情况。op 查询 not_found 只表示此刻未见接受，客户端可用原请求重放，不能换新 ID 猜测生成。

M3-02 已实现生成任务接受与输入冻结，处理器按受信能力注册；生产尚无真实生成声明，仍返回能力不可用。prepare 可在写事务外检查文件并保留短期读取租约，release_prepared 在事务提交、拒绝或异常后释放已返回的准备资源；prepare 返回前失败则自行释放资源。文件哈希不持有数据库写事务，正式接受后由任务依赖接续素材占用。

M4-01 增加内部可选 transaction_guard，在准备结束后、工程写事务开始前锁定需要组合核对的设备模型配置；不让文件准备或外部调用占用该锁。正式接受重查配置版本及公开执行依据，准备期间变化则拒绝本次接受；原 operationId 的回执重放仍先于当前模型或能力检查。见公共生成接入。

## 3 回执与错误

回执公共字段：`contractVersion, projectId, operationId, command, outcome, changeCursor, changes, jobIds, location, error`。

| outcome | 含义 |
| --- | --- |
| applied | 短命令完成；changes 可为空表示 noChange |
| accepted | 已持久接受异步任务，jobIds 非空；不表示执行或采用完成 |
| rejected | 业务检查拒绝，error 非空，变化集和 jobIds 为空 |

changes 每项为 `{objectType,id,action:created|updated|deleted,revision}`，可变对象 deleted 的 revision 是删除版本，不可变记录的 revision 为 null；location 是可选 `{nodeId,resultVersionId,jobId}` 定位目标。当前对象查询是事实来源，回执不必包含整份工程。未知传输结果由客户端状态 receipt_unknown 表示，不能编造服务端 outcome 或假 Job。

error 为 `{code,message,violations,recovery}`。violations 使用 JSON Pointer 路径及对象身份，不靠解析 message 决策。recovery 取 reread_and_resubmit/query_operation/resolve_inputs/explicit_action/none；不能只提供含义模糊的 retryable=true。修正业务内容或基线产生新的 operationId。

| 错误码 | 含义及处置 |
| --- | --- |
| INVALID_ARGUMENT / UNSUPPORTED_VERSION | 字段或版本错误，修正后新请求 |
| NOT_FOUND / PROJECT_UNAVAILABLE | 当前对象或工程不可用，回读定位 |
| VERSION_CONFLICT | 返回冲突对象和实际 revision，不直接覆盖 |
| NODE_LOCKED | 修改触及内容锁定，明确解锁或调整操作 |
| OPERATION_ID_REUSED | 原 ID 对应不同摘要，核对原请求 |
| INPUT_NOT_READY / REFERENCE_UNAVAILABLE | 输入尚无有效内容，返回来源及已有任务，不重复生成 |
| DEPENDENCY_CONFLICT / IMPACT_CHANGED | 依赖或删除影响已变，重新预览 |
| INVALID_TIMELINE / INVALID_SUBTITLE | 整体文档不合法，原文档不变 |
| CAPABILITY_UNAVAILABLE | 版本、模型或工具不支持；不落入任意参数执行 |

自动采用保留原因单独使用 TARGET_DELETED、TARGET_LOCKED、SELECTION_CHANGED、NEWER_REQUEST、CONFIGURATION_CHANGED、INPUT_CHANGED、INPUT_UNAVAILABLE。返回全部适用原因，顺序固定；这些不把技术成功的 Job 改成 failed。部分候选技术无效另记候选检查，不以未采用解释无效文件。

## 4 查询、删除预览和一致性

查询包括 `project.snapshot`、`node.get`、`node.results`、`asset.usages`、`reference.status`、`operation.get`、`job.get`、`capabilities.list` 、`nodes.delete_preview` 和 `assets.delete_preview`。查询不隐式打开工程或移动视口，工程打开属于明确生命周期操作。

`project.snapshot` 在同一个数据库读快照中读取工程状态和 changeCursor。集合分页排序具有稳定的 ID 次序，分页令牌绑定查询条件及快照游标；游标变化导致分页失效则重读，不能遗漏或重复对象却不说明。

删除预览返回规范排序的目标、会被修改的当前关系及对象版本、保留的素材/历史数量、锁定或缺失条件，并计算 `impact-v1` 摘要。正式删除在事务内重算，与提交摘要不符则 IMPACT_CHANGED；摘要不是云端授权令牌，不增加额外审批轮次。因解绑将修改其他锁定节点的当前创作配置时拒绝整次删除，提示先解除锁定或显式调整依赖。

`reference.status` 返回 `state:matched|pending|stale|unavailable|unknown`、原因及当前/已用输入摘要。UI 映射 matched 为实线、pending/stale 为虚线，其他状态额外提示；不能持久保存一个会失真的 isStale 布尔值。参考的自动添加序号不参与匹配，只比较来源、用途和实际素材。

## 5 变化通知

每次改变工程事实的事务记录一个 ChangeSet：`contractVersion,projectId,cursor,operationId,committedAt,changes`。cursor 与工程 changeCursor 一致；进度、聊天 token 和视口通知不占工程变更游标。任务状态或正式检查点改变属于持久事实，可合并高频进度后提交，不能逐帧写数据库。

客户端先获得游标 C 的快照，再订阅 after=C；运行时发送所有 C 之后的保留通知，避免先读后订阅漏变更。按游标去重，连接断开用原游标续接。历史通知已截断则发送 resync_required 并重取快照。通知用于失效与回读，不是事件溯源的唯一数据。

前端对受影响对象回读；有未提交草稿时保留草稿和基线，提示对象已变化。M1-06 首先以通知失效后完整快照回读实现，同步接口与业务界面分离；对象级增量回读和大型工程性能优化后续按需扩展。不能把前端旧缓存整包反写工程。CLI 可查询或等待指定 jobId；退出等待、Ctrl-C 或浏览器关闭只结束观察，不调用取消。

## 6 验证样例

首批机器样例见 [命令样例](../../packages/contracts/examples/commands.example.json)。后续存储实验必须真正执行：同请求两次只改一次；旧 expectedRevision 冲突；同 ID 换 payload 被拒绝；提交成功后丢响应可回查；已删除节点的原成功操作仍可重放；锁定节点移动允许但内容保存拒绝；异步接受重复只产生一个 Job；通知重连或快照恢复不漏状态。

2026-11-14：assets.delete 使用同工程 assetIds、预检 impactFingerprint 及素材 expectedVersions，原子登记 assetDeletions 和回执后清理文件。普通历史依赖不阻止，当前锁定消费者、实际读取与未完成任务阻止；提交重算影响。字节访问返回 410 / ASSET_DELETED，保留 Asset、节点、历史、参考及标签。清理失败保留恢复清单，不改变正式成功回执。实现与错误边界见素材删除。

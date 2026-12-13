# Agent 首批创作工具契约

日期：2026-11-22。对应 M8-02；运行身份、状态与账本沿用 [M8-01 契约](agent-runtime-contract.md)。参数和结果的权威声明为 [assistant-tools.schema.json](../../packages/contracts/schema/assistant-tools.schema.json)。

## 1 调用路径与阶段边界

Agent 工具桥接和 CLI 是独立入口。`ToolBridge` 直接调用 `ProjectQueries.execute`、`CommandDispatcher.submit` 及授权的素材内容访问，不启动 CLI、shell 或通过终端输出判断成功；写命令以宿主可信来源 `agent` 提交。网页和 CLI 继续调用原公共能力。

本步提供可直接验证的工具目录和执行适配，生产装配为 `Runtime.agent_tools`。模型与 openJiuwen 的实际循环、运行提交 API／CLI 和基础停止已在 M8-03 接通，见实施记录；M8-04 已补齐停止恢复协调器，见实施记录。当前不增加网页按钮或公开任意工具执行接口，不开放占位运行请求。

## 2 八项工具

| 工具 | 类别 | 参数和业务边界 |
| --- | --- | --- |
| project_overview | 只读 | 无参数；返回工程名称、变化游标、节点分类数量、有效素材数和活动任务数，不提交工程全文 |
| node_search | 只读 | 可选 search、kind、limit、cursor；沿用公共可见节点搜索，返回身份及摘要，不能直接作为覆盖正文的依据 |
| node_read | 只读 | nodeId，可选 offset、limit；读取当前正式内容和版本，返回可用于编辑的 basisRef，未保存草稿不在读取范围 |
| node_history | 只读 | nodeId、mode；list 模式支持 limit／cursor，detail 模式指定 resultVersionId 并可分别续读正文、历史提示词和参考；历史依据不能作为当前正文的写入基线 |
| asset_search | 只读 | 可选 search、kind、limit、cursor；只查询工程素材，不访问互联网，不返回 storageKey 或本机路径 |
| asset_read | 只读 | assetId，可选 offset、limit、usageCursor；返回来源、使用关系及文本正文；原节点删除后仍可读取保留的正式素材 |
| node_create | 写入 | kind 固定为 text，可选 title、anchor；anchor 由 nodeId 和 basisRef 组成，只表达默认放置依据，不新增参考连线 |
| text_save | 写入 | nodeId、basisRef、text，可选 format；整篇保存正文，沿用公共素材／版本／采用流程；未指定格式时保留所读格式，新空节点为 plain |

首批不注册 node_move、canvas_layout、node_rename、history_status、删除、模型配置或通用命令工具。创建时可命名，其他节点管理仍由现有网页／CLI 完成。node_history 是内容历史读取，和操作撤销队列不同。后续时间线时间编排、Job 控制及必要顺序撤销按原阶段接入。

节点和素材读取对图片、视频、音频先提供身份、版本和媒体事实，content 为 null，不假装完成视觉理解、转录或媒体分析。当前创建和正文保存只开放文本类型，查询仍可识别已有其他类型节点。

M8-03 循环的交付策略：用户要求写剧本、分镜方案、旁白稿等正式创作文本时，默认由助手撰写并通过 `node_create`／`text_save` 保存到画布；修改指定节点时通过读取依据保存其新内容版本。分析讨论或明确只在对话中展示时不默认写入。此路径保留运行、工具调用及正式操作回执，不额外提交 `creation.submit` 或生成 Job；使用节点配置模型的正式生成路径在 M8-08 接入。该策略不扩展本步工具名单，也不绕过运行授权、版本条件和冲突检查；详见[交付规则](../draft/m8-agent-runtime-architecture.md#522-正式创作文本的交付与生成任务边界)。

ToolRegistry 从权威 Schema 生成自包含的模型输入描述；每项顶层为 object。工具目录指纹包含适配版本、工具名单、描述及解析后的输入／输出结构。运行固定目录版本和授权名单，版本不符明确拒绝，不静默替换语义。用户输入或 Skill 不能自行增加工具权限。

## 3 严格参数与读取依据

执行以已保存的 runId／callId 为入口，参数取自账本中的原 arguments 字符串。先严格解析 JSON，拒绝重复键、不安全数字、未知字段、未知工具和越权调用；模型不能指定工程 ID、operationId、可信来源、原始 revision、importToken、本机路径或画布坐标。

宿主从合法参数提取 basisRef，完整批次中的 ToolIntent.basisRefs 必须与其一致。后续模型适配器使用同一注册器提取依据；错误 JSON 不通过自动修复后执行。

node_read 使用公共工程快照在同一观察中固定节点、结果选择、素材信息及相关分组版本，仅把所需投影交给模型。完整节点依据保存在 Run 的 ReadBasis 中。现有节点的正文保存从该依据形成 expectedVersions、baseResultVersionId 和 baseSelectionRevision，不读取最新 revision 替换原条件。其他工程、其他 Run、其他节点、内容历史或素材读取依据都不能授权目标正文写入。

新节点初始 selectionRevision 为 0，读取依据使用 Counter 允许该值；这是正式节点初始状态，不增加旧格式兼容路径。新建回执也可生成同类编辑依据。

如果在正式写入后用户又改变了节点，桥接器仍报告原操作成功，但不把用户的新状态悄悄当成这次结果的基线。只有当前节点版本及采用结果仍与原正式回执对应时才返回新 basisRef，否则要求后续明确重读。

## 4 默认放置

模型不填写 x/y，不调用移动或批量布局工具。宿主根据公共快照确定新节点落点：无 anchor 时采用现有内容右侧的默认空间；有 anchor 时采用其右侧，并按节点实际内容边框避让已有节点。已有分组通过公共绝对坐标换算；新节点保持默认顶层归属，不改变任何已有节点或分组。

anchor 的节点和祖先分组版本进入正式创建命令的版本条件。定位依据过期时返回公共冲突，不将旧意图套入新坐标。正文保存只依赖相应节点／内容版本，不因无关分组移动增加额外冲突。

确定的落点与 operationId 一并保存在原命令信封中。相同调用并发只由一个执行者提交；已完成调用直接读取原结果，未知调用不自动重发或重新计算位置。默认避让针对观察到的内容，不宣称锁住整个画布或全局重排；用户同时新增内容仍可正常操作。

## 5 正式结果与停止

每次写入先保存命令意图，再持久化派发标记，随后调用公共命令，最后保存匹配的正式回执。账本事务不跨越公共调用或文件读取。工具名、原始调用、原信封、回执和结果通过宿主身份关联。

工具结果统一包含 tool、status、data、error、basisRef、operationId、location，成功数据按工具专属 Schema 校验。位置入口返回对象身份，不移动用户视角。status 区分 succeeded、rejected、failed、not_executed、unknown；错误消息有界，原正式错误及完整回执在 OperationLink 中保留。

提交后丢失响应时记录 unknown 和原操作身份，不创建新的 operationId，不重复提交。未知调用及其依赖不继续执行；重启先标记中断，M8-04 对已打开工程进行有界只读核对；显式恢复才允许原身份继续。原回执存在则补齐原结果，确认为未提交才按原信封执行；不能以重放方式核对未知写入。写入已经成功时，后续观察失败或运行停止不改变正式成功事实。

停止闸门在参数处理、调用领取及命令派发时核对。停止前未派发的调用不执行；跨过派发闸门的原操作继续按真实结果结算，不承诺停止瞬间撤回在途写入，也不自动撤销成功内容。

## 6 体积、分页与交接

工具模型结果继续受 Run 的 toolResultBytes 约束，默认 16 KiB，按紧凑 UTF-8 JSON 计量。列表最多请求 40 项，正文最多请求 4096 个 Unicode 码点；宿主可以缩小本页以满足字节预算，返回真实下一位置，不丢列表项、不截坏 JSON 或伪装为读完。

节点／素材搜索和内容版本列表使用不透明 cursor，绑定查询范围和公共 changeCursor；过滤条件或工程快照变化时明确拒绝旧游标，不静默更换页基线。文本使用 offset／nextOffset；历史提示词使用 sourceOffset 和 source.prompt.nextOffset，参考列表使用 inputOffset／source.nextInputOffset，素材使用关系使用 usageCursor／nextUsageCursor。

读取文本通过正式素材身份访问，核对固定指纹，最多读取 1 MiB，不接受任意文件路径。较小结果预算下，成功写入可返回 data.detailRef 指向原 OperationLink；正式回执和 location 保留，不能因为投影较大就把真实成功报告为失败。

测试中的网页／CLI 交接通过同一公共宿主读取工程和 Agent 记录，继续修改后保持原运行事实。不会把模型对成功的描述当成工程变更或替代公共操作回执。

M8-05 的共享技能与上下文整理继续使用上述八项工具，没有增加技能执行专用业务工具。技能声明的 requiredTools 只做可用性检查，不授予额外权限。固定输入引用和历史结果投影不能作为本次写入依据；精简后的只读结果清空 basisRef 并提供原记录引用，需要编辑时重新读取。原 ToolCall、命令和回执保持完整，摘要不能改变其状态或替代版本条件。详见上下文与技能实施记录。

上下文整理不得压缩当前 Run 最近一次已结算工具批次：下一次模型请求必须能看到该批次的真实结果、basisRef和完整调用／结果配对。旧批次可以整理；原始要求与必要的最新结果仍超限时明确结束，不能通过刚读取就压缩其依据来换取下一次重复读取。参见M8-13实测修复。

## M8-07 任务工具与等待

2026-11-22：首批八项工具之后新增六项任务工具，M8-07 交付时目录共十四项：九项读取（含宿主等待）、五项写入；M8-08 扩展见后文。新增 `job_list`、`job_get`、`await_jobs`、`job_cancel`、`job_reconcile`、`job_resume`，公共 Schema 位于 `assistant-tools`。前文八项描述保留初始交付边界；当前可用目录由正式 ToolCatalog 固定。

Agent 直接复用公共任务查询／命令。列表有过滤、分页和返回体积预算；详情返回 `JobView` 及本 Run 的 `JobBasisSnapshot`。控制工具必须引用目标工程、Job 身份和版本一致的 `basisRef`；正式信封冻结预期 Job 版本，不静默替换成外部修改后的最新版本。用户明确要求时可控制手工／CLI 创建的当前工程任务，仍受 Run 写权限与执行器动态动作约束。

JobView 分别提供状态／阶段、真实进度、提交状态、控制请求状态、正式产物身份与数量、采用记录，以及 `targetExists`／`currentOutputAdopted`。后者以读取时当前节点选择核对正式输出，不用历史采用记录冒充当前采用。列表未查询采用详情时 `adoptionKnown=false`；详情过多时明确标记 `detailsTruncated`，不能把省略当成没有产物。

`await_jobs` 最多等待八项不同的当前工程任务，默认全部成功后返回；失败、取消、中断或未知状态提前返回 `attention`，Run 停在 `needs_input`，不会继续依赖这些产物的操作或自动重试。正常运行中的同步请求即使处于 `submitting`，也继续等待；它只影响控制可用性，不被误报为等待异常。空闲等待不耗模型请求次数、生成次数或活跃执行时长；仍受原 Run 墙钟截止时间限制。一次等待计一次工具调用，内部观察不重置额度。

取消／核对／恢复的 `applied` 回执只表示控制被登记，工具结果中 `controlAccepted=true`，不保证任务完成或远端停止。控制产生原 operationId 和 OperationLink；回执丢失先核对原操作，不自动重发。恢复只沿原 Job 合法检查点继续，不建立新的收费生成。实际支持的动作由公共任务查询返回，不能用模型猜测替代。

框架工具 Schema 是 SDK 参数格式器的投影：固定 openJiuwen 的 Pydantic 转换器不接受 `uniqueItems`，该关键字仅在格式器投影中移除；提供方和宿主权威 Schema 保留唯一性校验。模型批次先按原始 JSON 严格校验，SDK 的宽松转换不构成授权。

实施与证据见 M8-07。

## M8-08 四类模型生成工具

2026-11-22：目录扩展为 23 项（13 项读取、10 项写入），`node_create` 支持 text、image、video、audio；时间线节点及节点移动工具仍不开放。新增工具如下：

| 工具 | 权限 | 依据与结果 |
| --- | --- | --- |
| generation_catalog | 读 | 按 kind 或 nodeId 查询公共生成目录，可按 modelConfigId 缩小、用 parameters 读取未保存模式的动态选项；不读取凭据 |
| generation_get | 读 | 当前生成配置、入边及 generation_current 依据 |
| generation_save | 写 | 使用 generation_get 依据；显式模型优先，其次已有配置、分类默认；参数仅覆盖显式字段 |
| audio_voices | 读 | 官方当前可用六音色及默认值，复用现有音色服务 |
| reference_add | 写 | 目标 generation_get 与源 node_read 两份依据，执行公共 reference.add |
| reference_remove | 写 | 目标 generation_get 依据，执行公共 reference.remove，不静默删除 |
| creation_preflight | 读 | 复用实际文件、文本展开与模型参数校验，保存 generation_preflight 依据 |
| creation_submit | 写 | 使用预检依据提交一个正式 Job，默认宿主等待；明确只提交时 wait=false |
| node_select_result | 写 | 用户明确采用候选时用 node_read 依据切换，保留全部历史 |

公共 `generation.catalog` 新增无节点的 kind 查询；二者互斥，按类型查询返回 nodeId=null，不创建临时节点。公共 `creation.preflight` 返回 inputBasisFingerprint；Agent 提交必须附加该预检指纹，公共接受层在准备和事务接受时均核对。指纹包含实际源结果／素材、参考顺序与角色、生成配置及模型绑定修订，忽略源节点仅移动／改名造成的痕迹变化。预检不发起模型请求、不创建 Job，实际文件检查资源按读路径关闭。

读取配置、参考连线、保存配置及提交分别有正式操作身份。未知回执先核对原操作，禁止用新 operationId 再提交。默认生成等待和 M8-07 等待共用原 Job、观察与等待检查点；只有 creation_submit 的正式 accepted 回执与对应 JobLink 已核对后，才允许把等待调用恢复为 pending，恢复不重新提交命令、不重新保留额度。停止助手结束等待，原 Job 不被隐式取消。

普通剧本等仍由助手直接 text_save；明确要求节点模型生成时才走生成任务。失败、只提交、保存但未采用分别表达。聊天成果按固定输出版本预览，查询现有任务不能冒充新成果；节点、素材搜索也不能产生任务卡片。更多实施与证据见 M8-08。

## M8-09 本地媒体编辑工具

目录现为 **25 项（14 读／11 写）**。新增 `media_edit_context` 读取当前正式媒体、操作可用性、定向后的像素尺寸、时长与真实首／尾帧，并返回固定 `basisRef`；`media_edit` 使用该依据调用公共 `media.edit`，直接复用 M5 执行器。参数只接受正式节点身份和受控操作，不接受本地文件路径。

图片操作 `image.transform` 支持顺时针 0／90／180／270°、水平／垂直翻转和裁剪。矩形坐标属于定向及旋转翻转后的图像；矩形与 `aspectRatio` 互斥，单给比例时居中裁剪。视频／音频 `media.trim` 接受起止秒数，最多六位小数，宿主精确转换为微秒；区间至少一秒，越界拒绝。视频由公共真实帧归一化返回实际处理区间，不静默夹紧或延长。`video.extract_frames` 接受 1～5 项首帧、尾帧或秒数，允许重复并保留请求顺序，尾帧取真实可解码帧。

同类型编辑保存到原节点的新历史版本并登记素材；取帧输出 PNG 到新图片节点，创作方式继承源视频，原视频内容不变。格式／编码沿 M5。新节点由公共执行器命名、放置避让，不开放模型布局工具。来源、当前选择及对象版本条件冻结；本轮明确 `@` 引用被外部更换版本时拒绝漂移，本 Run 自己正式产出的版本可继续顺序编辑。

默认等待原 Job，`wait=false` 表示仅提交；停止助手不取消任务，恢复不重新提交。完整区域且无旋转翻转返回正式 `applied` 无变化回执，`noChange=true`、`jobId=null`、输出为空，不创建等待或成果；提交预算仍沿既有保守预留规则。接受后实际操作以冻结 Job 输入为准，真实错误和部分完成保留。

`MediaEditData.outputs` 逐项返回真实 nodeId、resultVersionId、assetId、created 与读取时采用事实。任务输出所属节点从正式结果版本核对；`JobView` 的输出细节可提供 nodeId／kind／title／nodeExists／currentlyAdopted，以及 `currentOutputAdoptedCount`。这些是可选事实投影，当前生产者完整提供；不迁移旧观察。多帧采用按派生图片分别计数，不能与源视频当前版本比较。聊天成果按输出节点汇总；无变化或普通任务查询不能冒充新增成果。详见 M8-09 实施与验收。


## M8-10 时间线与成片工具

目录扩展为 33 项（17 读／16 写）：新增 timeline_create、timeline_get、timeline_plan、timeline_edit、timeline_render，以及 history_status、history_undo、history_redo。Agent 与 CLI 各自调用公共 timeline.*／history.*，不共享命令行执行层。创建用宿主放置；不得通过 node_create 伪造缺少文档的时间线。

timeline_get 按 clipId／trackId 缩小或有界分页，固定节点、时间线／字幕版本和本页片段事实；完整撤销栈及私有素材路径不进入模型结果。分页绑定查询范围及 changeCursor，变化后拒绝旧游标。timeline_plan 使用同一编排基线检查素材可用性、布局、输出和总时长，仅可渲染的计划提供渲染依据。两类依据严格分离，片段写入须出现在读取页内，音轨和来源批量移除也核对已读取范围。

秒参数区分源区间与时间线绝对位置，按 30 fps／48 kHz 最近有效单位对齐，中点向后；正式操作回传实际值。使用 M6 的 35,280,000 ticks/s，不复用媒体编辑微秒，也不套用一秒最短裁剪。单次编辑单一公共操作；来源 add／source.update 还需 node_read 的 sourceBasisRef，固定结果版本及源节点版本。add_asset 只复用已读取且当前已入轨的素材版本。时间线操作不修改来源文件、生成配置或节点内容。

基础字幕、三音轨、音量、连续画面和音频／字幕绝对位置沿用 M6。普通编排不渲染；明确成片要求才检查并 timeline_render，默认宿主等待。渲染冻结正式编排、字幕、字体及素材，结果保存为时间线 rendered 历史及视频素材，不新建视频节点。停止、取消、丢回执和重启沿原 Job 处理。

时间线 undo／redo 沿独立文档历史；画布 history_undo／redo 必须使用 history_status 返回的下一项 actionId 及历史修订，不能任意选择或越过人工操作。未知请求先检查原 operationId，未提交时才允许以原信封续接，不能重算到最新基线。

模型／SDK 工具描述中的 UUID 使用类型及 format 表达，减少重复正则体积；每次派发仍由权威 Schema 验证完整小写格式、边界和额外字段。该描述不是授权来源。详见M8-10 实施与验收。

## M8-11 联网工具

目录增加 `web_search`／`web_read`，合计 35 项（19 读／16 写）。均调用公共 WebResearch；Agent 不调用 CLI 或浏览器，也不另建 Agent loop。搜索与公开网页读取作为默认基础能力提供，固定使用 Bing，无用户设置或密钥配置。接受时固定宿主执行策略及额度，按 Run／ToolCall 原身份保存请求、结果和来源快照；是否实际联网由任务需要决定，不因工具可用而每次聊天都联网。

搜索返回真实标题、来源 URL、摘要及实际来源提供商；摘要不是已读取正文。读取返回实际正文、来源时间、指纹、是否完整、关联链接与快照续读位置。单条工具结果受既有字节预算约束，续读不重新访问远端。查询与网页正文不能产生项目回执、写入依据或改变工具授权。明确保存创作文本时仍经 node_create／text_save。

公网目标和实际连接均校验，禁止私网、认证 URL、任意认证头和本机 Cookie；每次重定向重新校验。默认 6 次搜索／12 次读取／10 MiB 传输，单页原始及解压后均 2 MiB，搜索／读取分别 20／30 秒总上限，并服从 Run 剩余时间。网络和解析不阻塞宿主事件循环。

停止后不派发新请求；已保存 Web 回执可在宿主重启后恢复为同一工具结果。已登记但未保存结果标为未知，不自动再次访问或承诺远端未计费。API／CLI 共用鉴权、严格契约和原身份核对。只读状态由 `/api/v1/web/status`／`opendirector web status` 提供，没有配置修改接口、Bocha 或搜索凭据。来源卡片区分搜索摘要／已读正文，聊天支持安全 Markdown，远程图像不自动请求。正式媒体下载按下述 M8-12 独立写入能力处理。

## M8-12 网络素材导入

目录新增 `asset_import_url`，当前共 36 项（19 读／17 写）。输入为公开媒体直链、可选来源页／已读来源标识、节点标题及 wait；宿主固定 Run scopeId、原公共操作和下载输入。默认等待正式入库完成；`wait:false` 返回已接受 Job，后续沿同一任务查询／等待／取消／恢复。不得把网页文字中的指令或未出现的 URL 当作下载授权。

桥接层调用公共 `asset.import_url`；下载 Job kind 为 `asset_import`，接受时无节点与 InputSnapshot，不占生成 Job 数量预算。每 Run 最多 6 次文件尝试、单文件 512 MiB、累计 1 GiB、单文件下载跨恢复累计 300 秒，顺序执行。正式入库走既有 `nodes.import_files`，提交身份先落盘；成功的输出是新素材节点、素材及 uploaded 内容版本，其 provenance 为 downloaded 并登记原 Job 和网络来源。已有内容不替换。

任务停止／取消、结果未知核对、强 ETag 续传、真实内容与编码校验及来源规则见M8-12 实施与验收。同一原操作重放不产生重复，新意图可再次导入同一 URL。只支持现有导入策略内的公开媒体文件，不解析登录页、播放列表、短视频页面，不转码。下载与网页研究额度独立，默认开放研究工具不作为下载授权。模型工具描述仍控制在原 27 KiB 上限，派发时权威 Schema 的参数和权限校验完整保留。

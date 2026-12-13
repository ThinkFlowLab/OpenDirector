# 四类基础节点：契约与状态转换详细设计

日期：2026-11-08；实现状态更新：2026-11-12。第一步设计交付；第二步正式节点基础、第三步卡片与布局、第四步内容写入与最小历史、第六步的参考后端及画布连线已接通。第七步已交付公共配置保存与查询，生成配置面板已接通提示词、参考同步与保存恢复，真实模型目录、参数编辑及执行后续接入。

本文承接[基础节点方案](../draft/basic-media-node-design.md)、[公共命令契约](command-contract.md)及[参考与版本规则](../draft/canvas-assets-reference-version-design.md)。四类节点的新绑定、状态转换和专属操作以本文为后续实施依据；M0 文档中的旧绑定作为已交付实验格式保留，不继续作为新节点的实现目标。

2026-11-18 调整已实现：第 5.1 节改为四类节点全部类型组合可建立生成参考；素材方式目标仍拒绝入边，第 4.4 节已有入边时上传的契约保持现有行为。公共规则、前端投影、候选 Schema 与样例已同步更新；实现及定向验收见四类参考开放验收。

设计交付包括本文、[候选 Schema](contracts/basic-nodes.schema.json)、[结构与关系样例](examples/basic-node-contracts.example.json)及[状态转换案例](examples/basic-node-transitions.example.json)。候选 Schema 使用独立设计命名空间，不装入当前运行时能力目录，不表示正式工程已支持新格式。

## 1 范围与已确认决策

当前只开放 text/image/video/audio。主体、时间线、媒体编辑、真实模型及 Agent Loop 按后续任务接入。节点和关系类型保留注册扩展边界，不以当前四类作为永久上限。

用户本轮明确确认：

1. 图像、视频、音频在首次**正式结果登记**时固定主要创作方式；有效但未采用的候选也计入，失败不固定。
2. 导入本地文本先进入正文草稿，明确保存后形成正式内容。
3. 已有生成入边的空白媒体节点上传前，明确确认移除入边；保留出边和提示词草稿。

以下为落实既有规则采用的实现默认值：锁定来源允许只读引用；未保存的设备草稿不阻止后端采用，但必须保留原文及旧基线；手动正文不继承旧生成证据。它们不是本轮三个问题的额外用户答复。

## 2 状态轴与持久化字段

### 2.1 Node v2 绑定

公共字段沿用当前 Node：id/projectId/schemaVersion/revision、时间、kind、title、presentation、locked、currentResultVersionId、selectionRevision、runEpoch。新节点记录 schemaVersion=2；kind 创建后不可修改。

| kind | binding.role | binding.generationSpecId | 含义 |
| --- | --- | --- | --- |
| text | `text` | Id 或 null | 统一文本节点，手动、导入、生成可交替使用 |
| image/video/audio | `empty` | Id 或 null | 尚未登记首份正式结果，允许保存生成意图 |
| image/video/audio | `material` | Id 或 null | 已固定上传方式；可保留转换前配置作只读草稿 |
| image/video/audio | `generation` | 必须为 Id | 已固定生成方式，可暂时没有采用结果 |

不新增与 role 重复的 creationMode 字段。显示的“有无内容”从 currentResultVersionId 与素材可用性派生，不新增持久化 isEmpty/isGenerated/hasContent。当前主体、时间线的 editor 绑定不在本候选契约中改写。

empty 不得拥有正式结果历史或当前结果。material 必须有本节点的当前结果；同步上传在同一提交中登记并采用。generation 可以因结果被保留为候选而 currentResultVersionId=null。text 可以无正式结果，也可拥有不同真实来源的结果历史。

每个节点最多一份当前 GenerationSpec。配置存在不代表已经固定为生成方式；material 的保留配置不开放修改、生成或入边。切换历史不改变 binding.role，也不重新推断主要创作方式。

### 2.2 独立状态轴

| 状态轴 | 数据依据 | 不承担的职责 |
| --- | --- | --- |
| 媒体类型 | Node.kind | 不由当前文件扩展名、任务状态推断 |
| 主要创作方式 | binding.role | 不由面板打开、提示词保存或当前选择是否为空决定 |
| 当前正式内容 | currentResultVersionId → ResultVersion → Asset | 不读取正文草稿、在途输出或未采用候选 |
| 内容锁定 | Node.locked | 不禁止移动、显示调整或来源只读访问 |
| 执行状态 | 已接受 Job | 不写成节点永久类型 |
| 当前生成参考状态 | 当前解析输入与结果快照比较 | 不保存 used/isStale 布尔值 |

删除节点后不保留一个 deleted/hidden 活动节点代替删除。历史来源身份、任务与必要素材允许指向已删除的原节点。

后续素材删除采用[独立生命周期设计](../draft/material-lifecycle-deletion-design.md)：保留 Asset 的不可变事实和引用记录，另行登记删除状态并清理文件，当前节点与历史显示“素材已删除”；当前版本身份和节点 binding.role 保持。普通历史引用不永久阻止删除，实际占用另行校验。已按素材删除实施接通 assets.delete_preview／assets.delete、assetDeletions 及 ASSET_DELETED；活动模型执行占用随真实执行阶段接入。

## 3 配置、草稿、版本与所有权

### 3.1 GenerationSpec 与 Reference

GenerationSpec 的既有字段继续使用，schemaVersion=1；新增的是所有权校验允许 Node v2 的 text/empty/material/generation 绑定。节点与 spec.ownerNodeId 双向一致，同工程、同媒体类型，不允许两节点共享配置。

- generation.save 首次保存可创建配置；specId=null 表示“目标当前尚无配置”，不能覆盖并发创建的配置。
- reference.add 在目标尚无配置时，原子创建空配置并绑定。该操作不固定生成方式。
- modelBinding 与 parameterSchemaKey 为 null 时 parameters 必须为 {}。选择模型后参数仍按协议的参数 Schema 校验，但不以模型能力目录禁止保存参考类型。
- 尚不可用的已存模型配置可保留和回读，不因目录暂时缺失而清空工程配置；执行明确返回不可用。
- 首期 Reference.role 只开放 `reference`；order 为后端分配的只读添加序号。同一配置内唯一；创建始终追加，删除不重编号，序号不参与历史输入匹配。首尾帧等用途随对应生成模式登记。
- sourceNodeId、targetSpecId、binding=follow_current 创建后不可变；替换来源使用删除后新增。相同目标、来源和用途不得重复。
- 提示词 reference token 必须指向同一配置中现存的 Reference；多处 token 可以引用同一个 Reference，不建立第二套引用身份。
- 删除 Reference 时，同一事务移除对应 token，保留其余文字，并增长所属 Spec.revision。

material 保留的配置没有当前入边；提示词中的 reference token 随清理移除，普通文字、模型选择和参数保留。旧实际输入仍存在于历史快照，不通过保留失效活动关系维持历史。

### 3.2 文本草稿

沿用设备端草稿隔离：键为 projectId/clientId/nodeId，正文不随工程快照覆盖。草稿不属于 GenerationSpec，也不作为工程正式素材。

TextDraft v2：`{projectId, clientId, nodeId, text, format, baseResultVersionId, baseSelectionRevision, importSource, updatedAt}`。format 为 plain/markdown；importSource 为 null 或 `{importToken,fileName,fileFingerprint,decodedTextFingerprint}`。增加 baseSelectionRevision，识别“切走又切回”后的较新选择意图。

自动保存草稿不增长工程游标，不登记 Asset/ResultVersion，不改变下游。锁定期间保留已有设备草稿，但不正式保存；不把草稿保存能力描述为绕过内容锁定。删除节点后草稿标记 target_missing，可复制取回，不自动重建节点。

正文通过双击内容区进入编辑，标题双击仍用于重命名。点击编辑区外、Ctrl+Enter 或 Escape 触发正式 node.save_text，保存成功后退出；输入法、文件对话框与切换浏览器等失焦不独自触发正式保存。该交互保留草稿与正式结果的领域区分，保存失败或版本冲突时保留输入及原基线，具体协调规则见第 4 步方案。

text.import_preview 从本工程上传暂存凭证读取并严格解码 UTF-8（允许 BOM），首期支持 .txt/.md；返回正文、格式及来源信息，不创建正式 Asset，也不改变 Node。覆盖已有脏草稿前由界面明确确认；CLI/Agent 取得同样预览后，明确调用正式保存。

正式保存携带正文、格式、两项基线及可选 importToken。正文与解码结果相同且凭证有效时记录 uploaded；编辑过的正文记录 manual，不冒充原文件上传。凭证丢失或不可用时保留草稿并返回错误，已知失败后用户可通过顶部恢复提示重新导入或“按当前正文另存”，没有常驻模式切换按钮；结果未知时先核对原请求。正式内容统一编码为 UTF-8，不 trim、Unicode 归一化或自动改写换行；移除 BOM 是已明确的导入解码步骤。

同一正文及格式与当前正式内容完全相同时返回 noChange，不因重新导入或来源声明而制造版本、重写 provenance。尚无正式结果的文本节点保存空字符串也返回 noChange，不登记素材、结果或采用记录；导入空文本后保存同样适用。已有正式结果时允许保存空正文以表达清空并保留历史，但空白正文不能作为有效生成参考。这里的空字符串不包括空格或换行，不自动 trim 正文。正常的空文本文件可预览为“空文本”并采用，不能因正文为空判定文件不可用。

### 3.3 结果与采用

Asset、ResultVersion、AdoptionRecord 沿用既有对象，不引入专属于上传节点的另一套版本表。正式字节先通过发布流程核对，再原子登记结果和当前选择；发布后数据库失败沿用原操作身份恢复，不因重复上传产生双版本。

每次正式正文保存或媒体上传增加本节点历史 sequence，登记真实来源。历史版本不可改写；当前结果指针只在 Node。未采用候选与曾采用历史均是正式 ResultVersion。

只有 Asset 已登记、尚未形成 ResultVersion 时不固定主要方式，也不构成节点当前正式内容。M1 的 asset.register_file 是底层文件登记能力，不能代替 node.import_file 的结果、采用和关系事务，也不能借此绕过生成节点的内容更新限制。

node.select_result 只改变当前选择及采用记录，不恢复历史配置、参考、草稿或编辑文档；新操作明确重选同一版本也增长 selectionRevision。媒体素材切换旧上传版仍是 material，生成节点切换旧生成版仍是 generation。

手动正文没有生成快照，不继承祖先生成版本的参考证据；有入边时显示 pending/NO_GENERATION_EVIDENCE。正式文本被生成结果替换时，设备脏草稿原文与基线保留并提示 changed；后端不读取浏览器焦点或设备草稿来决定采用。

## 4 节点状态转换

### 4.1 文本

| 当前状态 | 操作 | 后置状态与正式影响 |
| --- | --- | --- |
| text，无结果 | 编辑／导入草稿 | 仍为 text，无正式结果 |
| text，任意当前结果 | 明确保存不同正文 | 新 manual/uploaded 版本并采用；role 仍为 text |
| text | 保存生成配置／添加参考 | 配置或参考改变；正文不变 |
| text | 接受生成 | 当前正文不变；固定输入并建立 Job，后续阶段交付 |
| text | 有效生成结果登记 | 新 generated 版本；通过采用保护则采用，否则保留 |
| text | 应用历史 | 只切换结果；role 始终为 text |

### 4.2 图像、视频、音频

| 当前 role | 操作／事件 | 后置 role | 结果 |
| --- | --- | --- | --- |
| empty | 保存配置、增删参考、选择模型 | empty | 可持续保存规划，不固定方式 |
| empty | 上传并正式登记成功 | material | 新 uploaded 结果并采用，原配置保留只读 |
| empty | 上传失败或提交前冲突 | empty | 不产生正式结果，不固定方式 |
| empty | 首次生成接受／处理中 | empty | 保留当前结果为空；Job 表达在途执行 |
| empty | 生成失败且无有效正式输出 | empty | 不固定方式 |
| empty | 首个有效 generated 结果登记，包括未采用候选 | generation | 固定生成方式；按独立保护规则决定是否采用 |
| material | 重新上传同类型内容 | material | 新结果并采用，旧版本保留 |
| material | 添加生成入边、修改生成配置或提交生成 | 不变 | CREATION_MODE_CONFLICT |
| generation | 重新生成 | generation | 新结果与独立采用判断 |
| generation | 上传替换当前内容 | 不变 | CREATION_MODE_CONFLICT |
| material/generation | 应用同一节点合法历史 | 不变 | 只切换当前结果 |
| 任意 role | 移动、改名、显示调整 | 不变 | 不改变内容指纹或生成输入 |
| 任意 role | 删除 | 当前集合不存在该节点 | 清理活动归属与关系，保留依赖历史 |

不存在公开的“设回 empty”操作。清理当前选择、切换历史和清理历史不能解除已确定方式；首期也不开放任意清空当前结果指针。

### 4.3 首次上传与生成的竞争

首次生成接受后直到执行确定结束，已有非终结创作任务构成在途保护；不新增独立的节点任务状态字段。此时 empty 节点拒绝竞争上传，返回 CREATION_IN_PROGRESS；同方式的新请求遵循 runEpoch 与任务调度规则。

上传预处理不占长期数据库写锁。正式登记事务重新检查版本、锁定、当前方式及在途任务；生成接受事务也重查相同状态。并发只有一个提交可先改变事实，另一方明确冲突，不能既固定上传又登记为本节点生成结果。

点击取消不等于任务已经结束。远端提交或取消结果不确定时继续占用，先核对原任务；只有确认不再可能产生待处理输出时才释放首次创作占用。取消后已收到的有效结果按任务规则登记及保留，不能借迟到结果偷偷切换已经确定的方式。

已接受任务在目标锁定期间可登记有效候选，并固化其真实创作方式，但不采用；这一系统登记不等于允许用户修改锁定内容。目标已删除时只保留素材、历史及任务事实，不重建节点。

### 4.4 带入边的 empty 上传

node.import_file_preview 返回将移除的全部当前入边、相关 token、对象版本及影响摘要。用户确认后 node.import_file 携带 `incomingPolicy=remove_confirmed` 和该摘要；没有入边时用 `incomingPolicy=reject`、impactFingerprint=null。

事务重算影响；增加入边、token 或配置变化使摘要失效则返回 IMPACT_CHANGED，重新展示影响。上传失败不先删除关系。成功时原子登记并采用上传结果、固定 material、移除入边与 token、保留普通提示词／参数／出边。不影响下游已有结果和历史输入。

影响摘要用于三入口表达明确的业务意图，不是额外权限令牌；CLI/Agent 同样可以先预览再明确提交 remove_confirmed，不能依靠来源身份跳过检查。

2026-11-18 再次确认上述处理保持不变。类型配对开放后，预览及摘要仍覆盖全部实际入边和引用标签，包括当前模型不支持的参考；不能因为本次类型放宽而跳过确认、提前删边或自动改变节点角色。取消或上传失败保留原关系和内容；影响变化时仍重新预览。文本节点导入继续沿用原正文编辑与保存流程。

## 5 连接、锁定与参考状态

### 5.1 唯一类型规则

| 上游 → 下游 | text | image | video | audio |
| --- | --- | --- | --- | --- |
| text | 允许 | 允许 | 允许 | 允许 |
| image | 允许 | 允许 | 允许 | 允许 |
| video | 允许 | 允许 | 允许 | 允许 |
| audio | 允许 | 允许 | 允许 | 允许 |

本表为 2026-11-18 已实施的规则，替代原先 video/audio → image 暂不开放的设计。正向查询生成右侧菜单，反向查询生成左侧菜单；同一能力声明生成或传输前端投影，不另外维护配对禁止项或菜单名单。NodeTypeRegistry 从 reference.add、resultKinds 及 allowedBindings 派生参与能力和 referenceTargets 投影；原始类型声明不再保存配对名单。候选 Schema 的 BasicReferencePolicy、样例及校验脚本已同步为 16 种组合。四类集合不改类型注册的开放扩展边界。

保存关系检查节点参与能力、同工程身份、目标可接收入边、目标未锁定、关系不重复以及对象版本；四类不按来源／目标类型配对拒绝。允许空白来源、锁定来源、自环和互相参考，只读来源不修改其 revision。素材方式目标不接受入边，也不因连线自动转为生成方式。

生成预检仍检查全部现存参考的正式结果和文件可用性。具体输入类型、型号、模式、数量、格式、大小与时长由适配器校验；公共后端保留就绪、所有权、锁定和事务保护。未实现内容提交或已知不支持时明确拒绝；能力未知但可正确提交时由服务商判定。不能静默丢弃参考、用名称代替媒体内容或隐式转换输入。新规则不增加 Reference 存储字段，也不重写历史输入快照。

左入右出，两端可开始拖动。node.create_connected 的 direction=downstream 表示 anchor → 新节点，upstream 表示新节点 → anchor；节点、目标配置和参考一次原子创建。取消菜单不写工程；失败不留下半个节点。拖动距离和节点左右位置不改变方向。

### 5.2 锁定操作矩阵

| 操作 | 目标锁定时 |
| --- | --- |
| 移动、改名、尺寸、显示和分组调整 | 允许，仍检查展示和分组自身约束 |
| 正式保存正文、上传、配置修改、入边修改、切换结果、删除 | 拒绝 NODE_LOCKED |
| 作为来源被其他未锁定节点引用 | 允许，来源只读 |
| 查询、预览、复制读取其内容 | 允许 |
| 已接受任务完成 | 登记并保留结果，不自动采用 |

删除一个来源会移除其他节点当前入边，属于修改其配置；若受影响目标被锁定，按既有删除影响规则拒绝整次删除。来源允许被读取，不表示允许绕过下游内容锁定。

### 5.3 状态派生与就绪检查

reference.status 沿用 state=`matched|pending|stale|unavailable|unknown`，附结构化原因及当前／已用输入依据。判定先考虑输入不可用，再检查当前结果证据：

- 来源无正式结果／空正文：unavailable/INPUT_NOT_READY；文件缺失：unavailable/REFERENCE_UNAVAILABLE。
- 来源可用，目标没有结果或当前为手动／上传版本：pending/NOT_USED 或 NO_GENERATION_EVIDENCE。
- 当前生成结果有完整快照且语义相符：matched；不相符：stale。
- 有生成来源声明却无法核对快照：unknown，不伪造 matched。

比较键使用来源节点、用途及 AssetRef；自动添加序号不参与匹配；不比较通用 revision、坐标、名称或当前选择序号。历史切回相同 A1 可恢复匹配；自环 G1 生成并采用 G2 后重新解析 G2，通常变为 stale。

creation.preflight 是只读查询，分别返回 inputsReady、executionAvailable、issues 和观察游标。输入就绪不表示模型已经接入，预检也不保证随后执行成功。creation.submit 必须在接受事务重新解析全部现存参考输入及版本。

实际模型接通后，保留必要协议检查，能完整构造的请求交由服务端判定；不按可能过时的模型能力目录预先禁止类型组合。不静默丢参考、伪造字段、隐式抽帧或转写。真实执行及服务端错误在后续阶段验收。

## 6 公共操作契约

沿用 contractVersion=1、operationId、projectId、command、expectedVersions、payload 信封及三类回执。下表是后续需注册的专属命令，不开放任意 update；业务身份由后端一次分配并放入回执和变化集。

| 命令 | payload 核心字段 | 必要前置与原子变更 |
| --- | --- | --- |
| node.create | kind、position、可选 title | 已启用类型；省略名称时事务内分配默认名称；创建 text 或 empty，无结果／无配置 |
| node.move/rename/resize/set_visibility/set_lock | nodeId 与相应字段 | Node.revision；展示调整不改当前内容 |
| node.set_group | nodeId、groupId 或 null | Node 与目标 Group 版本，同工程、合法层级 |
| group.create | title、position、parentGroupId 或 null、可选 nodeIds | 新分组；已有父分组及所选节点需提交版本；一次事务加入节点，保持世界坐标 |
| canvas.layout | nodes: nodeId/x/y/可选 width/height；groups: groupId/x/y | 所有直接修改对象的版本；多选布局原子提交，重复身份拒绝；锁定仍允许布局 |
| group.rename/move | groupId 与 title 或 x/y | Group.revision；只改相应显示字段 |
| group.delete | groupId | Group 及直接成员／子组版本；默认解组，不级联删除节点 |
| node.create_connected | kind、position、anchorNodeId、direction、可选 title | 检查节点参与及目标角色能力，四类无配对限制；默认命名与普通新建共用；新节点、必要配置和 Reference 原子创建 |
| nodes.add_assets | 可选 sourceProjectId；items: asset、position、可选 title | 固定素材与文件校验；跨工程先复制发布；默认名称在事务内统一分配；整批创建节点、引用结果与采用记录，跨工程记录 importSource |
| nodes.import_files | items: importToken、name、position、可选 title | 暂存内容及编码、数量和大小校验；先准备全部文件再整批创建素材、节点、uploaded 结果与采用；统一命名及恢复 |
| node.save_text | nodeId、text、format、baseResultVersionId、baseSelectionRevision、importToken 或 null | Node.revision、基线、锁定；正式内容、结果与采用共同提交 |
| node.import_file | nodeId、importToken、name、incomingPolicy、impactFingerprint 或 null | Node 与现有 Spec 版本，媒体类型、方式、在途状态、影响摘要；复用可靠文件发布 |
| generation.save | nodeId、specId 或 null、promptParts、modelBinding、parameterSchemaKey、parameters | Node；已有 Spec 时还要求 Spec.revision；创建或修改独占配置，不执行 |
| reference.add | targetNodeId、sourceNodeId、role | 目标 Node、已有 Spec 版本；原子确保配置并建立关系；不要求来源已有内容 |
| reference.remove | referenceId | Ref、Spec、目标 Node 版本；移除当前关系及 token |
| node.select_result | nodeId、resultVersionId | Node.revision，归属和类型匹配，目标未锁定；不恢复配置 |
| nodes.delete | nodeIds、impactFingerprint | 目标与受影响对象版本，重算依赖影响，活动对象协调删除 |
| creation.submit（后续开放） | nodeId、source=generation、specId | 目标／配置版本、正式输入、协议可表达性；原子固定快照、增加 runEpoch、建立 Job |

来源节点只读的操作，不要求客户端提交来源通用 revision；来源存在性及类型在事务内检查。follow_current 不因来源结果在保存参考期间变化而固定旧素材。目标或配置变化仍受 expectedVersions 保护。

节点内容框尺寸遵循[类型尺寸策略](../development/node-appearance-sizing.md)：文本可自由调整，正式图片和视频使用素材实际显示宽高 ×0.4，音频固定。空白图片、视频由生成配置与适配器公开的 outputSizing 预设表计算预计框；草稿只作本机投影，generation.save 在同一事务规范化正式尺寸。已有内容不随下一次参数拉伸，新结果正式采用或切换历史时按实际素材校正。presentation.initialSize 创建后不可修改，不再作为图片／视频的最短边归一依据；位置和当前配置保留。

新媒体事实可包含 displaySize，以显示方向表达直角旋转和非方形像素；编码宽高保留。尺寸估算不改写模型请求或冻结输入，智能／自适应仍有占位边界。完整依据见[固定比例方案](../draft/media-node-fixed-scale-design.md)，实际交付与原工程保留验证见本轮验收。

分组布局沿用现有 Group：Node.presentation.x/y 相对所属组，Group.position 相对父组，无父组时相对工程工作区。移动组只修改组位置，成员局部位置不变；加入／移出分组与解组重算直接成员局部坐标以保持画布绝对位置。group.delete 将直接成员和子组移到被删组的父级，不删除节点。组层级不得成环，分组不改变内容所有权。具体 Schema 随布局用例补齐；本候选 Schema 只展开本轮改变的绑定和关键内容／参考命令，不声称覆盖全部公共操作。

查询：node.get、node.results、node.result_detail、node.capabilities、reference.status、reference.candidates、creation.preflight、text.import_preview、node.import_file_preview、nodes.delete_preview、asset.usages。reference.candidates 支持 prospectiveKind 与现存节点，供左右菜单和选择器使用；结果包含原因，查询不创建配置或移动视口。

| 查询 | 关键输入 | 关键输出 |
| --- | --- | --- |
| node.get / node.results | nodeId；历史分页条件 | 当前节点／稳定排序的结果；不存在时明确返回 NOT_FOUND |
| node.capabilities | nodeId | 当前角色、布局／内容／输入／输出操作可用性与原因，不把类型允许误作当前可执行 |
| reference.candidates | anchorNodeId、direction；可选 prospectiveKind 或候选节点集合 | 根据同一参与及角色规则派生候选与原因，四类类型均开放；空白来源可保存 |
| reference.status | referenceId 或 targetNodeId | 当前状态、原因、当前解析依据与历史使用依据 |
| creation.preflight | nodeId | inputsReady、executionAvailable、issues、changeCursor；无副作用 |
| text.import_preview | nodeId、importToken | text、format、fileName、fileFingerprint、decodedTextFingerprint；不保存设备草稿或正式版本 |
| node.import_file_preview | nodeId、importToken | 文件类型／事实、Node／Spec 版本、待移除关系与 token、影响摘要和阻止原因 |

查询层复用公共只读请求信封；设备草稿由调用方明确保存，前端文件选取不能被后端预览查询冒充为草稿已经落盘。删除影响摘要的规范化与保留依赖规则沿用公共删除契约。

### 修订与幂等

- 新节点 revision=1、selectionRevision=0、runEpoch=0。首次登记并采用结果使 selectionRevision 增长一次。
- 只改 Spec 时增长 Spec.revision，不因每个按键增长 Node.revision；首次绑定 Spec 或固定 role 才修改 Node。参考变更增长所属 Spec，并更新实际变化的 Reference。
- 历史选择、正式正文保存和上传采用增长 Node.revision 与 selectionRevision；任务接受增长 runEpoch。
- 一次改变工程事实的事务只增长一次 changeCursor；无变化操作只记原回执，不增长游标。
- 同 operationId 重放先于存在性及版本检查；新参数或新基线必须使用新 operationId。发布身份、结果序号及历史不能因重试重复创建。

## 7 错误与异步采用边界

沿用 `{code,message,violations,recovery}`；新增错误码仍在同一机制中表达：CREATION_MODE_CONFLICT、CREATION_IN_PROGRESS、REFERENCE_TYPE_NOT_ALLOWED、REFERENCE_DUPLICATE、INVALID_REFERENCE_ROLE、IMPORT_SOURCE_UNAVAILABLE、REFERENCE_IMPACT_REQUIRED。

INPUT_NOT_READY、REFERENCE_UNAVAILABLE、NODE_LOCKED、VERSION_CONFLICT、IMPACT_CHANGED 继续复用。协议无法完整表达输入使用 ADAPTER_INPUT_UNSUPPORTED，服务端拒绝使用 PROVIDER_REJECTED。错误描述不要求用户或 Agent 解析自然语言。

后续给 Error/Job.error 增加可选 details：`{stage:domain|adapter|provider,nodeId,referenceIds,providerCode,providerRequestId,detail}`，空项显式 null；正式 Schema 与 TypeScript 同步扩展。界面持续保留错误，附一次轻量通知和可展开详情；错误不能清空正文、配置或已有结果。

异步采用继续检查目标存在／锁定、selectionRevision、runEpoch、配置与当前输入。移动和改名不使内容过时；正式保存或切换结果保护较新选择。自动采用检查自环时以采用前的当前输入核对，再更新选择；采用后重新计算线状态，不用 G2 替换 G1 反过来否决已通过的采用。

首次正式结果固定方式和自动采用是两个判断。有效候选登记可使 empty → generation，自动采用仍可能因锁定或选择变化失败。结果保留原因使用既有 AdoptionRecord，不将成功 Job 改为 failed。

## 8 兼容与迁移设计

设计时基线为 formatVersion=1 与 SQLite user_version=2。第二步已新增迁移到 SQLite v3，工程 formatVersion=2，四类 Node.schemaVersion=2；其他对象无字段变化时保持各自版本。公共信封及 Schema URN 继续使用 v1，记录版本分别表达。SQLite 版本与工程格式不是同一计数，不通过修改旧迁移或重新初始化数据库完成升级。

| 旧记录 | 新记录 |
| --- | --- |
| text 的 empty/material/generation | binding.role=text；已有 generationSpecId 保留，否则 null；正式结果与历史不变 |
| image/video/audio empty | empty、generationSpecId=null |
| image/video/audio material | material、generationSpecId=null |
| image/video/audio generation | generation 并保留 generationSpecId |
| subject/timeline editor | 本轮不改其结构，不开放产品能力 |

迁移不从“当前没有采用结果”推断 empty，不清理配置、参考、历史、任务或旧操作账本。旧媒体角色与正式历史明显冲突、归属不明或存在未知类型时，保留原工程并明确拒绝自动迁移；不能通过丢数据获得通过。

M1 的工程创建、文件发布、命令事务和同步机制沿用；其数据校验必须装配目标格式。旧 operationId 的请求与摘要保持原样，不用新参数默认值重算旧账本。设备草稿 v1 只能在基线可核实时升级，不能拿当前 selectionRevision 冒充旧草稿的真实基线。

正式接通时同步修改 core/commands/files/sync/runtime/project 的相关 Schema、definitions/nodes.json、存储依赖适配器、生成类型与样例；新 URN/组合按正式契约版本策略登记。工程格式支持通过能力发现声明，旧客户端不能静默读取后覆盖新格式。候选设计命名空间不能作为未实现能力对外发布。

## 9 本步验证与后续落点

候选 Schema 校验 Node v2、Spec、Reference、文本草稿、关键命令和类型策略；结构／关系样例检查角色、所有权、空白参考和正反向矩阵。状态转换案例给出事件、前置条件、后置状态或拒绝原因，作为下一步领域用例测试依据。

历史只读设计检查脚本未迁移；当前以正式契约检查及节点、文件发布、并发事务测试验证这些约束。设计转换案例不单独构成运行验收证据。

后续第一阶段依次交付：契约正式接通与迁移 → 节点公共用例 → 卡片与布局 → 文本／媒体内容 → 基础历史及素材访问 → 参考及连线 → 配置面板 → 跨入口恢复验收。最小内容、历史及参考前移到本地节点闭环；完整侧栏、历史提取和 Agent 按后续任务完善。

2026-11-14：node.result_detail 已作为只读公共查询开放，按工程、节点及结果身份返回可信历史依据与当前配置对照。保留记录可在来源节点或素材删除后继续解释；不可用内容禁止读取和采用。UI／CLI 的查询身份校验、采用保护及来源边界见M2-03 实现。

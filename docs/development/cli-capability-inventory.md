# M8 接入前的 CLI 功能与命令清单

日期：2026-11-22。状态：当前实现盘点，作为后续 M8 工具设计、讨论与修改的依据。本清单根据 CLI 解析器、客户端路由及隔离运行时实际注册的能力核对，不把已有 Schema 声明等同于功能已经开放。原盘点后已完成 M8-01～M8-05，补充 Agent 查询、会话、运行提交、停止、核对、恢复及共享技能命令；M8-06 进一步增加结构化草稿、最新会话窗口、技能预检及 ZIP 下载，网页已接正式 Agent。

当前 CLI 已覆盖工程管理、四类模型生成、本地媒体编辑、时间线剪辑与导出、任务控制及撤销重做。使用方式分为两类：

- 便捷子命令：工程、任务、模型、聊天及文件传输等。
- 公共 JSON 命令／查询：节点、连线、生成、编辑及时间线等，与网页使用同一套后端规则。统一命令分发器当前已注册 38 个业务命令；模型配置和聊天另有公共接口。

以下 `PID`、`NID`、`JID`、`REV` 分别表示工程 ID、节点 ID、任务 ID 和对应版本号。所有身份占位符须替换为实际 UUID；JSON 示例中的版本及载荷也须按实际对象填写。

## 1 便捷子命令

| 功能 | 命令 |
| --- | --- |
| 查看帮助、版本 | `opendirector --help`、`opendirector --version` |
| 环境诊断、健康检查、宿主状态 | `opendirector doctor`、`opendirector health`、`opendirector status` |
| 启动后台宿主 | `opendirector start` |
| 启动并打开工作台 | `opendirector launch --web-dir apps/web/dist` |
| 停止宿主 | `opendirector stop` |
| 查询已开放能力 | `opendirector capabilities` |
| 查看契约目录、具体 Schema | `opendirector schema list`、`opendirector schema show 'SCHEMA_URN'` |
| 列出工程 | `opendirector project list` |
| 创建工程 | `opendirector project create --name "项目名称"` |
| 读取工程完整快照 | `opendirector project show PID`；`snapshot` 为同义命令 |
| 重命名工程 | `opendirector project rename PID --name "新名称" --expected-revision REV` |
| 检查工程能否回收 | `opendirector project delete-check PID` |
| 回收工程 | `opendirector project trash PID --expected-revision REV`；`delete` 为同义命令 |
| 查看回收区 | `opendirector recycle list` |
| 恢复工程 | `opendirector recycle restore TRASH_ID --project PID --expected-revision REV` |
| 读取工程变化 | `opendirector project changes PID --after CURSOR --limit 128` |
| 持续观察工程变化 | `opendirector project watch PID --after CURSOR` |
| 提交公共业务命令 | `opendirector command submit --file request.json` |
| 重试原请求 | `opendirector command retry --file original-request.json` |
| 执行公共只读查询 | `opendirector query --file query.json` |
| 查看本机保留的请求 | `opendirector operation list` |
| 核对原操作结果 | `opendirector operation get OPERATION_ID --project PID` |
| 列出模型配置及分类默认项 | `opendirector model list` |
| 执行模型配置相关动作 | `opendirector model action --file model-action.json` |
| 查询当前聊天会话状态 | `opendirector chat state --project PID` |
| 发送聊天并接收流式回复 | `opendirector chat send --file chat-request.json` |
| 列出／搜索共享技能 | `opendirector skill list [--search 文本] [--source all|builtin|user] [--after JSON] [--limit 50]` |
| 查看技能与固定版本 | `opendirector skill show SKILL_ID [--version N]` |
| 导入用户技能 | `opendirector skill import --file SKILL.md或ZIP --operation-id OID` |
| 更新用户技能 | `opendirector skill import --file SKILL.md或ZIP --operation-id OID --skill SKILL_ID --expected-version N` |
| 复制技能为新用户技能 | `opendirector skill copy SKILL_ID --name 新名称 --operation-id OID [--version N]` |
| 删除用户技能 | `opendirector skill delete SKILL_ID --operation-id OID --expected-version N` |
| 提交精确技能管理请求 | `opendirector skill action --file skill-action.json` |
| 创建 Agent 会话 | `opendirector agent new --project PID [--title 标题]` |
| 提交 Agent 运行 | `opendirector agent submit --file agent-request.json [--skill SKILL_ID --skill-version N]` |
| 停止 Agent 运行 | `opendirector agent stop RID --project PID` |
| 只读核对 Agent 原结果 | `opendirector agent reconcile RID --project PID` |
| 显式恢复中断 Agent | `opendirector agent resume RID --project PID --request-id CID` |
| 查询 Agent 会话与消息 | `opendirector agent sessions --project PID`、`opendirector agent session SID --project PID`、`opendirector agent messages SID --project PID` |
| 查询 Agent 运行 | `opendirector agent runs --project PID [--session SID]`、`opendirector agent run RID --project PID` |
| 查询 Agent 分类记录 | `opendirector agent records RID --project PID --kind model_step` |
| 续读 Agent 事件 | `opendirector agent events RID --project PID --after 0 --limit 50` |
| 上传本地文件到暂存区 | `opendirector upload --project PID --kind auto --file 文件路径` |
| 下载正式素材 | `opendirector asset download --project PID --asset ASSET_ID --output 输出路径` |
| 打包下载多个素材 | `opendirector asset bundle --project PID --asset ASSET_ID --asset ASSET_ID --output materials.zip` |

上传的 `--kind` 可选 `auto`、`text`、`image`、`video`、`audio`。上传只返回暂存依据，之后通过导入命令正式登记素材。下载输出路径必须是尚不存在的新文件，不覆盖已有文件。

Agent records.kind 可选 model_step、tool_call、operation_link、job_link、read_basis、skill_evidence、context_checkpoint、run_control。普通列表按 nextCursor 续读，events 按 nextSequence 续读。M8-03 开放会话创建、运行提交和基础停止；submit 接受固定 requestId、输入、可选模型身份及 read／write 范围，响应丢失时查询或使用原请求重放，不更换身份自动重发。M8-04 已补齐核对和恢复，现有基础聊天不自动转换为 Agent Run。详见 M8-03 与 M8-04。

`agent reconcile` 只核对原事实并返回已完成、失败、未执行、待执行及未知数量，不发模型或新业务。`agent resume` 仅恢复未要求停止的 interrupted Run，CID 是独立于原输入的新恢复请求身份；重复 CID 只查询原接受结果，不再次执行。CLI 丢失接受响应会报告 `AGENT_RESUME_UNKNOWN`，保留 CID；核对后重放同一请求，不自动换号。恢复保持原模型、授权、原操作信封及累计预算，可能产生新模型用量；终态通过 previousRunId 关联新任务继续。

M8-02 已接通八项内部工具桥接，直接调用公共查询／命令，不通过 CLI 执行业务。CLI 仍使用原公共入口，并能读取同一正式结果和运行记录；工具参数可通过 `opendirector schema show 'urn:opendirector:contracts:v1:assistant-tools#/$defs/NodeCreateArguments'` 等查看。不新增通用工具执行 CLI；真实运行提交已在 M8-03 接通，工具及正式回执仍沿工具实施记录的规则。

M8-05 的 `skill` 命令管理本机应用级共享目录，不接收 projectId，也不进入工程撤销链。内置机制保留，但默认清单为空；用户可导入 SKILL.md 或含只读文本资源的 ZIP。OID 必须为调用方稳定保存的 UUID；同一管理请求重放复用原结果，响应未知不自动换身份重试。更新、删除须核对版本，复制产生新身份；同名不覆盖。Agent 的技能参数写入 Input.skill 并参与输入幂等，固定资源用于原 Run 恢复，下一轮不自动启用。详见[技能库契约](../architecture/skill-library-contract.md)。

工程 `trash/delete` 是回收操作，不是永久删除。素材 ZIP 下载也不等于完整画布归档导出。

## 2 任务查询与控制

| 功能 | 命令 |
| --- | --- |
| 列出任务 | `opendirector job list --project PID` |
| 按节点和状态筛选 | `opendirector job list --project PID --node NID --status running` |
| 查看待处理任务 | `opendirector job list --project PID --bucket attention` |
| 查看任务详情、输出及可用控制 | `opendirector job get JID --project PID` |
| 等待任务版本变化 | `opendirector job wait JID --project PID --after-revision REV --wait-ms 30000` |
| 取消任务 | `opendirector job cancel JID --project PID --expected-revision REV` |
| 核对任务 | `opendirector job reconcile JID --project PID --expected-revision REV` |
| 继续可恢复任务 | `opendirector job resume JID --project PID --expected-revision REV` |

任务列表支持重复指定 `--status`，状态包括 `queued`、`running`、`succeeded`、`failed`、`cancelled`、`interrupted`；`--bucket` 可选 `active`、`attention`、`finished`，分页使用 `--limit` 和上一页返回的 `--after` JSON 游标。

`job wait` 等待一次状态变化，持续等待完成需要循环调用。退出等待不会取消任务。`reconcile/resume` 是否可用取决于任务当前状态和恢复依据；本地取消不承诺服务商远端生成同步停止。

## 3 公共业务命令

以下功能通过 `opendirector command submit --file request.json` 调用，没有另设 `opendirector node create` 一类便捷子命令。表中的名称是 JSON 信封的 `command` 值。

| 功能 | 公共命令 |
| --- | --- |
| 创建、重命名、回收、恢复工程 | `project.create`、`project.rename`、`project.trash`、`project.restore` |
| 创建节点、拖线关联创建节点 | `node.create`、`node.create_connected` |
| 移动、尺寸、批量布局 | `node.move`、`node.resize`、`canvas.layout` |
| 名称、可见性、内容锁定 | `node.rename`、`node.set_visibility`、`node.set_lock` |
| 调整节点分组 | `node.set_group` |
| 创建、改名、移动、解散分组 | `group.create`、`group.rename`、`group.move`、`group.delete` |
| 删除节点 | `nodes.delete` |
| 保存文本正文 | `node.save_text` |
| 导入或替换节点内容 | `node.import_file` |
| 登记文件、批量导入、从素材添加节点 | `asset.register_file`、`nodes.import_files`、`nodes.add_assets` |
| 添加、移除生成参考 | `reference.add`、`reference.remove` |
| 保存生成配置 | `generation.save` |
| 提交文本、图片、视频或音频生成 | `creation.submit` |
| 采用节点历史版本 | `node.select_result` |
| 删除素材 | `assets.delete` |
| 本地媒体编辑 | `media.edit` |
| 创建、编辑、导出时间线 | `timeline.create`、`timeline.edit`、`timeline.render` |
| 画布顺序撤销、重做 | `history.undo`、`history.redo` |
| 任务取消、核对、恢复 | `job.cancel`、`job.reconcile`、`job.resume` |

上述共 38 个已注册命令；项目和任务命令与便捷子命令调用的是同一业务能力。

### 3.1 生成、编辑与时间线范围

- 四类节点生成共用 `creation.submit`，根据节点类型和正式生成配置调用具体适配器，不分别建立四套 CLI 提交命令。
- `media.edit` 的操作包括 `image.transform`、`media.trim`、`video.extract_frames`，分别支持图片裁剪／旋转／翻转、视频及音频裁剪、视频取帧。操作字段以公共 `MediaEditOperation` Schema 为准。
- `timeline.edit` 支持添加素材、排序、裁切、视频／音频分割、字幕编辑、音轨管理、音量静音，以及时间线自身的撤销重做。
- `creation.submit`、`media.edit`、`timeline.render` 接受后返回任务，应继续通过 `job get/wait` 查询结果。`accepted` 不表示任务已完成或结果已采用。
- 画布全局撤销限定在已实现的可逆范围，仅支持顺序撤销／重做；删除、分组等操作不能通过它恢复。时间线使用独立撤销链。
- 新增普通参考和关联创建将参考关系、提示词标签及必要参数联动纳入同一动作，恢复不再通过补发配置保存完成。

### 3.2 统一命令信封

```json
{
  "contractVersion": 1,
  "projectId": "工程UUID",
  "operationId": "本次操作UUID",
  "command": "命令名称",
  "expectedVersions": [],
  "payload": {}
}
```

这是结构示意，不是可直接提交的具体命令。`projectId`、`expectedVersions` 和 `payload` 须按目标命令填写；工程创建使用空工程范围，修改已有对象通常必须携带其当前版本。不能通过传空版本列表绕过检查。

原请求在发送前保存在本机。结果未知时先使用 `operation get` 核对，重试使用同一原请求文件和 `operationId`；不能更换身份猜测重发。真正的新意图需在读取当前状态后构造新请求。

## 4 公共只读查询

以下通过 `opendirector query --file query.json` 调用。工程快照／变化、能力目录、模型目录及聊天状态另有第 1 节所列便捷入口，不将所有查询名称都理解为可直接放入通用 `query` 信封。

| 查询目的 | JSON 中的 `query` 值 |
| --- | --- |
| 节点详情、搜索、历史列表、历史详情 | `node.get`、`node.search`、`node.results`、`node.result_detail` |
| 节点能力与编辑入口 | `node.capabilities`、`node.editor_context` |
| 删除节点影响 | `nodes.delete_preview` |
| 文本导入、素材替换影响 | `text.import_preview`、`node.import_file_preview` |
| 参考候选及匹配状态 | `reference.candidates`、`reference.status` |
| 生成配置、模型能力与生成预检 | `generation.get`、`generation.catalog`、`creation.preflight` |
| 素材列表、详情、使用关系、汇总 | `asset.list`、`asset.get`、`asset.usages`、`asset.summary` |
| 素材删除影响 | `assets.delete_preview` |
| 本地媒体编辑依据 | `media.edit_context` |
| 正式文档、时间线及播放／渲染计划 | `document.get`、`timeline.get`、`timeline.plan` |
| 下一步撤销重做、公共操作历史 | `history.status`、`history.list` |
| 工程增量 | `project.delta` |
| 任务查询 | `job.list`、`job.get`、`job.wait`，亦有任务便捷子命令 |

示例结构：

```json
{
  "contractVersion": 1,
  "projectId": "工程UUID",
  "query": "generation.get",
  "payload": {"nodeId": "节点UUID"}
}
```

`operation list` 列出 CLI 本机保存的原请求；`history.list` 查询工程公共操作历史；`node.results` 查询节点内容版本。三者用途不同，不相互替代。

## 5 模型配置与基础聊天

模型动作统一使用 `opendirector model action --file model-action.json`，JSON 的 `action` 支持：

| 动作 | 功能 |
| --- | --- |
| `save`、`delete`、`default` | 保存、删除、设置分类默认模型 |
| `discover` | 发现模型 |
| `test` | 对话／文本模型连接测试；媒体模型不提供此测试 |
| `voices` | 查询当前开放的官方系统音色 |
| `operation` | 核对模型配置操作结果 |

模型默认项按文本、图片、视频、音频类别独立维护。模型动作有独立契约，不混入工程命令信封；含凭证的模型动作不通过普通命令请求日志保存。

`chat state` 查询当前会话状态；`chat send` 提交正式 `ChatRequest` 并输出流式事件。该入口保留基础聊天行为；Agent 工具循环、运行管理及 Skill 调用分别使用上列 agent／skill 命令。CLI 当前也没有 `chat cancel` 便捷子命令。

## 6 通用使用与自动化约定

- 已安装入口为 `opendirector`，也可使用 `python -m opendirector_cli`。
- 业务命令连接已有宿主，不隐式启动实例；先使用 `start` 或 `launch`。
- 通用 JSON 输入支持 `--file -` 从标准输入读取；精确字段通过 `schema show` 查看。
- 连接类命令支持 `--url` 和 `--timeout`，地址仅限本机 loopback；默认从本机发现取得地址与认证。
- 正式结果输出到 stdout，诊断输出到 stderr；聊天与工程变化观察逐条输出 JSON 事件，便于脚本消费。
- 成功接受任务和任务最终完成是两个阶段；业务拒绝、连接失败和结果未知使用不同的退出状态。
- `project watch` 按变化游标续接；历史截断时需重读快照。中断观察只结束观察，不取消任务或停止宿主。

退出码、请求保存位置、操作范围核对及观察续接细节见M1-08 CLI 说明。

## 7 M8 接入基础与未开放范围

现有 CLI 已具备“发现能力 → 读取状态 → 提交创作命令 → 等待任务 → 查询产物 → 核对或恢复”的基础。M8 可复用同一公共业务接口、正式身份、版本检查及任务恢复，不另建绕过领域校验的写入路径。

当前边界：

- Agent 循环、停止恢复、技能、生成、本地媒体编辑与时间线已交付；M8-11 接入联网研究，M8-12 接入网络媒体正式导入。Agent 目录当前为 36 项（19 读／17 写），实际开放范围受本次运行授权约束，联网研究默认开放。基础 `chat send` 保留原流程，统一助手使用 `agent submit`。
- `document.save` 虽有契约声明，目前未开放；时间线编辑使用 `timeline.edit`。
- 完整画布归档导入／导出尚未实现；素材打包下载不能代替工程归档。
- 全局撤销仅覆盖已实现的首批可逆操作，不支持任意历史恢复或整次 Agent 运行一键回滚。
- M7 字幕增强仍后置，现有基础字幕能力不包含自动语音识别、自动时间对齐或未实现的批量字幕功能。

本清单描述已有能力，不据此提前扩大[M8 设计](../draft/m8-agent-loop-design.md)的首期工具开放范围。扩大工具范围、网页交接和高级 Skill 能力仍需按 M8 方案实现和验收。

## 8 核对来源

- [CLI 参数解析器](../../apps/cli/src/opendirector_cli/parser.py)：便捷子命令与参数。
- [CLI 执行入口](../../apps/cli/src/opendirector_cli/console.py)：参数到公共命令／查询的映射及输出。
- [CLI 客户端](../../apps/cli/src/opendirector_cli/client.py)：实际可调用的公共接口。
- [运行时注册](../../apps/local/src/opendirector_local/bootstrap.py)：已注册业务命令与执行能力。
- [能力目录](../../packages/backend/src/opendirector_backend/capabilities.py)：已实现与未开放能力的区分。
- [公共命令契约](../architecture/command-contract.md)、动作边界实施、M5 实施、M6 实施。

前序核对通过 CLI `--help` 及隔离临时运行时读取注册目录完成，没有创建或修改用户验收画布，没有调用付费生成模型。

## M8-06 补充命令

| 功能 | 命令 |
| --- | --- |
| 当前会话最新运行窗口 | `opendirector agent thread SESSION_ID --project PID --limit 30`；旧页使用 `--before SERIAL` |
| 按版本保存有序草稿 | `opendirector agent draft --file draft-request.json` |
| 只读技能上传预检 | `opendirector skill preview --file ./规范.txt`；详情更新可带 `--skill SKILL_ID` |
| 下载固定版本 ZIP | `opendirector skill download SKILL_ID --version 1 --output ./规范.zip` |
| 复制为可用的新名称 | `opendirector skill copy SKILL_ID --name 新名称 --operation-id OPERATION_ID` |

草稿载荷见运行契约，预检不会提交，下载不覆盖文件。网页／Agent／CLI 各自调用公共服务，Agent 不调用 CLI。技能新规则统一约束直接 API 和 CLI：同名用户项须明确身份及版本更新，内置同名拒绝；不转换旧草稿或恢复旧同名并存行为。

M8-07 补充：Agent 工具目录已扩展为十四项，新增六项任务查询、等待与控制工具，仍直接调用公共能力而非 CLI。现有 `opendirector job list/get/wait/cancel/reconcile/resume` 命令保留；`opendirector agent records <runId> --project <projectId> --kind job_wait` 和 `--kind job_observation` 可读取等待检查点及任务观察。两家模型的网页运行已通过真实 CLI 读取验证，见M8-07 实施与验收。


M8-08 补充：Agent 目录现为 23 项（13 读／10 写），四类节点创建、生成目录与配置、参考增删、预检、提交及明确采用均直接调用公共能力，不经 CLI。公共 `generation.catalog` 除 nodeId 外也可通过 `opendirector query --file <查询文件>` 按 kind 查询；两者互斥，可附未保存的 parameters 上下文读取动态选项。正式生成仍共用 `creation.submit`，新增可选的预检输入指纹，Agent 路径必须携带；不增加四套生成提交命令。四类原 M4 网页生成、正式操作／Job／等待记录的 CLI 读取与重启交接已通过，见 M8-08 实施与验收。

M8-09 补充：Agent 当前目录为 25 项（14 读／11 写），新增 `media_edit_context`／`media_edit`。Agent 与 CLI 各自直接调用公共 `media.edit_context`／`media.edit`，共用 M5 任务、素材和历史；没有 Agent 调用 CLI 的包装层。Agent 工具时间参数使用秒，公共命令仍使用微秒 ticks，不另建编辑命令。CLI 原查询、操作回执和 Job 等待记录可完整读取本次四项网页本地编辑；宿主重启后仍为原操作及 Job，没有重复提交。见 M8-09 实施与验收。


M8-10 补充：Agent 当前 33 项工具（17 读／16 写），时间线与顺序历史直接复用现有 timeline.create/edit/render/get/plan、history.status/undo/redo。CLI 公共时间参数仍为 timeline ticks，Agent 的秒参数只在桥接层换算。正式编排、字幕、成片及操作／Job／等待记录可跨网页与 CLI 接续，不增加第二套文档或渲染引擎。见M8-10 实施与验收。

## M8-11 联网研究

| 功能 | 命令 |
| --- | --- |
| 查看固定来源及额度（只读） | `opendirector web status` |
| 搜索或读取正文／快照分页 | `opendirector web request --file web-request.json` |
| 核对原请求已保存结果，不重新联网 | `opendirector web lookup --project PID --request-id REQUEST_ID` |

请求契约：`urn:opendirector:contracts:v1:web#/$defs/Request`；只读状态用 `StatusResponse`。请求可 `--file -`，文件最多 16 KiB，网络命令默认超时 40 秒。公共调用原始文件需自行保留；未知结果先 lookup，重试必须沿原 requestId 与原内容，不能换身份冒充同一次调用。已登记但未保存结果返回未知，不静默重发；显式新请求重新计量。没有联网配置命令或搜索密钥输入。失败退出 3，结果未知退出 5。

搜索请求示例（替换 UUID）：

```json
{"contractVersion":1,"projectId":"工程UUID","scopeId":"本次研究UUID","requestId":"原请求UUID","operation":"web.search","arguments":{"query":"镜头语言","limit":5}}
```

读取将 operation 改为 `web.read`，arguments 使用 `{"url":"https://www.studiobinder.com/","limit":1024}`。续读用原返回的 cursor，保留 scopeId、新 requestId，并保持原 operation；复用原来源快照，不重新下载网页。Agent 以 Run ID／ToolCall ID 固定这两个身份；API／CLI 使用独立研究范围。搜索和公开网页读取固定开启，使用免 Key Bing，不提供来源切换或关闭入口。旧 `web settings`／`web configure` 命令已移除，不提供兼容别名。是否执行联网由具体请求决定。

## M8-12 网络素材下载与正式导入

不新增独立下载客户端，直接复用公共命令入口：

```sh
opendirector command submit --file network-import.json
opendirector job get JOB_ID --project PROJECT_ID
opendirector job list --project PROJECT_ID
```

`network-import.json` 示例（替换 UUID；同一次请求保留原完整文件）：

```json
{"contractVersion":1,"projectId":"工程UUID","operationId":"原操作UUID","command":"asset.import_url","expectedVersions":[],"payload":{"scopeId":"本次下载范围UUID","url":"https://media.w3.org/2010/05/sintel/poster.png","title":"网络参考图"}}
```

payload 支持可选 `sourcePage`、`sourceRef:{snapshotId,sourceId}`；sourceRef 必须属于同一工程且确实包含目标 URL。网络传输、校验及正式入库属于同一后台 `asset_import` Job。接受时没有占位节点／输入快照，完成后任务输出给出正式素材节点、素材和版本。停止／恢复使用既有 job cancel／resume 命令及其版本条件，详细参数可运行对应 `--help`。原操作结果未知时先核对原 operationId，再以完全相同信封重试；重放返回原 Job，不重复下载。

API、CLI 和 Agent 共用每范围 6 个文件／单文件 512 MiB／累计传输 1 GiB／单文件累计下载 300 秒限制。已接受任务不因退出 CLI 或停止助手而取消；显式取消下载 Job 才停止，已经入库的结果保留。当前支持公开媒体直链，不解析需要登录的页面或播放列表。见M8-12 实施及原 M4 验收。

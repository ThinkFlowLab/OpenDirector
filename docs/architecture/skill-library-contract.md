# 共享技能库与 Agent 技能调用契约

更新日期：2026-11-28。对应 M8-05、M8-06 及 0.27.8 额外元数据支持。权威结构为 [skills.schema.json](../../packages/contracts/schema/skills.schema.json) 与 [assistant.schema.json](../../packages/contracts/schema/assistant.schema.json)。网页方案见 [M8-06](../draft/m8-06-web-agent-skill-handoff-design.md)和[技能库布局](../draft/skill-library-card-layout.md)。

## 1 来源、名称与固定版本

应用级目录合并随程序发布的 `builtin_skills.json` 与用户 SQLite 存储。生产内置清单为 `[]`；保留内置注册、校验、读取、只读、导出和执行路径。存储独立于工程，位于应用数据目录 `skills/library.sqlite3`，目录 0700、文件 0600，私有格式版本为 1。空目录读取及上传预检不创建数据库；未知存储版本拒绝，不转换旧数据。

宿主目录元数据包含 UUID、name、description、version、fingerprint、source、resourceCount、requiredTools、readOnly、updatedAt。来源和只读状态由宿主决定。入口文件中同名的额外声明仅作为文档数据保存和展示，不赋予内置身份或只读权限。内置只读，用户项通过明确上传更新和删除。

名称比较使用 `NFC(name.strip()).casefold()`，内部空白不额外折叠。显示保留文档原名称。内置名称保留，上传同名项返回 `SKILL_BUILTIN_NAME_CONFLICT`。用户同名不能另建独立项，也不自动覆盖；预检返回已有身份，调用方确认后以该 skillId／expectedVersion 更新。所有写入在 SQLite 写事务内重新检查名称及版本；不同操作并发登记同名项只有一个成功。

新建版本为 1，更新必须指定当前身份及版本，成功后递增；旧版本不可变。更新不能借机更换规范化名称，异名返回 `SKILL_NAME_CHANGED`，应另行添加。删除移出目录，旧版本和已接受运行证据保留；不能以被删身份接受新运行，也不按名称回退到其他项。

列表按 name.casefold() 与 skillId 稳定排序，支持名称／说明搜索和 all／builtin／user 筛选。游标包含 offset 和视图指纹；目录变化返回 `SKILL_CURSOR_STALE`，须重读第一页。

## 2 文件格式和导出

单文本文件按内容校验，**不要求文件名或扩展名为 SKILL.md**。ZIP 按实际内容识别，必须在根目录或同一个包装目录内包含唯一 `SKILL.md` 入口。文档及资源存为 SQLite 规范化 Document，不按上传名称创建任意本机文件。

```markdown
---
name: 分镜格式规范
description: 每个镜头采用固定字段
required_tools: ["node_read", "node_create", "text_save"]
---
根据用户剧本整理分镜，按模板组织正文。
```

`name`、`description` 必须是非空字符串，正文非空。这两个字段沿用文本读取规则，包括数字或布尔值外观的未加引号标量，不按运行参数解释。`required_tools` 可省略，支持行内或缩进的字符串数组；缺失、null、空白字符串或空列表统一作为无声明工具，非空声明继续校验工具名和本次授权。

不按字段名白名单拒绝其他声明。额外字段支持字符串、数值、布尔值、null、列表和对象，并保存在 `extraMetadata`，仅作为文档数据，不改变模型选择、权限、来源或宿主版本。字符串支持普通文本、单／双引号及缩进多行 `|`／`>`；日期保持文本，on/off/yes/no 不隐式转换为布尔值，true/false 按布尔值保存。

元数据按数据型 YAML 解析，拒绝重复键（包括嵌套对象）、非字符串键、标签、锚点和别名。保留文件大小上限；另限制嵌套深度 16、语法树节点 2048、每层对象 128 个字段、每层数组 256 项、字段名 256 字符，入口至多 125 个额外字段。数字遵守共享 JSON 传输范围。不会执行模板、Python 或 Shell。

- 上传原文件至多 2 MiB，HTTP JSON 请求至多 4 MiB，使用 contentBase64。
- UTF-8 文本支持 BOM、规范化 CRLF。入口（含导出元数据）及每个资源至多 64 KiB。
- ZIP 至多 64 个文件／目录项、32 个附属资源；原始文本及规范化 Document 受 256 KiB 限制。
- 资源只支持 md、txt、json、csv。拒绝绝对／越界路径、重复及大小写冲突、链接、特殊文件、加密和程序文件。
- 包内 Markdown 链接验证目标存在。外部链接不自动下载；网页只读渲染不执行 HTML 或程序。

Document 为 name、description、instructions、resources（path／content）、requiredTools，以及可选的非空对象 `extraMetadata`。额外字段不能在该集合中覆盖 name、description 或 required_tools。没有额外字段时省略该集合，已有文档不补空字段、不修改内容和指纹。仍使用原 SQLite JSON 文档，不增加表或数据库版本迁移。

指纹是完整规范化 Document（含存在的额外元数据）的 SHA-256；仅修改额外元数据也会形成不同文档指纹。资源证据为规范化文本的 SHA-256，不冒充原文件字节指纹。

下载固定查看版本，统一为“技能名称.zip”，根目录含可重新导入的 SKILL.md 和原相对路径资源。导出保留已知及额外字段，包括界面隐藏的空值，不注入宿主 skillId、来源、内部版本或本机路径；用户原文声明的同名额外字段仍作为普通数据保留。仅下载文件名替换不适合的字符，不改变文档名称。复制保留额外元数据，仅按用户指定修改技能名称。重传继续执行同样的重名规则。

## 3 公共 API

以下均为 POST，复用本机鉴权、Cookie CSRF、宿主工作准入和 no-store，不需要工程身份。技能管理不增加 Agent 模型工具。

| 接口 | 请求 | 返回 |
| --- | --- | --- |
| `/api/v1/skills/list` | ListRequest：search、source、after、limit（1～100） | ListResponse：items、total、nextCursor |
| `/api/v1/skills/get` | GetRequest：skillId、version（null 为当前） | GetResponse：skill、document |
| `/api/v1/skills/preview` | ImportPreviewRequest：filename、contentBase64、targetSkillId（可 null） | ImportPreviewResponse：documentFingerprint、name、description、match、target、targetMatchesName |
| `/api/v1/skills/export` | ExportRequest：skillId、version（可 null） | ExportResponse：skill、filename、contentBase64（ZIP） |
| `/api/v1/skills/action` | Action：下列严格分支 | ActionResponse：operationId、action、skill |

每个请求／响应均含 contractVersion=1。match 是规范化名称匹配的现存项，target 是详情更新入口指定的项；两者可不同。预检只解析、校验和读取，不登记操作、不创建版本。确认后才提交完整原文件和正式操作身份；提交重新解析并在事务内重检，预检不是覆盖授权或事务锁。

| action | 其他字段 |
| --- | --- |
| register | operationId、skillId、expectedVersion（新建均 null）、document |
| import | operationId、skillId、expectedVersion（新建均 null）、filename、contentBase64 |
| copy | operationId、skillId、version、**name（新的可用名称）** |
| delete | operationId、skillId、expectedVersion |

详情异名上传先确认另行添加；如新名称已属于另一用户项，再确认更新该项，原详情项保持不变。内置重名不能经确认覆盖。网页没有复制入口；API／CLI 复制保留，必须指定新的可用名称。

管理写入和成功回执在同一事务提交。同一 operationId 和完整原请求重放返回原结果，即使该技能后来更新／删除；不同内容复用身份返回 `SKILL_OPERATION_ID_REUSED`。网页保留待核对请求，CLI 报 `SKILL_ACTION_UNKNOWN`；不自动更换身份重新操作。

典型错误：SKILL_READ_ONLY、SKILL_NOT_FOUND、SKILL_VERSION_NOT_FOUND、SKILL_VERSION_CONFLICT、SKILL_NAME_CHANGED、SKILL_NAME_CONFLICT、SKILL_BUILTIN_NAME_CONFLICT、SKILL_FORMAT_INVALID、SKILL_RESOURCE_INVALID／MISSING／UNSUPPORTED、SKILL_TOO_LARGE。结构错误不回显上传正文。

## 4 CLI

```bash
opendirector skill list --search 分镜 --source all --limit 20
opendirector skill show SKILL_ID --version 1
opendirector skill preview --file ./规范.txt
opendirector skill preview --file ./skill.zip --skill SKILL_ID
opendirector skill import --file ./规范.txt --operation-id OPERATION_ID
opendirector skill import --file ./skill.zip --skill SKILL_ID --expected-version 1 --operation-id OPERATION_ID
opendirector skill download SKILL_ID --version 1 --output ./规范.zip
opendirector skill copy SKILL_ID --version 1 --name 我的新规范 --operation-id OPERATION_ID
opendirector skill delete SKILL_ID --expected-version 2 --operation-id OPERATION_ID
opendirector skill action --file exact-action.json
opendirector agent submit --file agent-request.json --skill SKILL_ID --skill-version 1
```

占位符替换为 UUID。写管理命令要求 operation-id；通用 action 支持文件或 `-` 输入原 JSON。预检不自动提交，导入不自动更新同名项。下载只写客户端指定的新文件，不覆盖已有文件，不向服务器传本机路径。列表 after 接受 nextCursor JSON。客户端核对身份、版本、来源及游标。

## 5 网页与运行

技能库位于素材库下方；一级分类、搜索、刷新、上传，二级只读 Markdown／文本资源、下载和“用于对话”。返回保留列表筛选和滚动位置。内置无更新删除入口，用户通过管理菜单更新／删除；非法上传使用画布顶部消息。

原版和鸿蒙共用解析、契约和显示实现。详情目录完全展开，右侧仅显示选中文件；仅选中 SKILL.md 时在正文上方显示元数据表格。已知字段在前，其余字段跟随显示；列表按项目符号、对象按格式化 JSON 展示，字符串按字面文本显示。缺失、null、空白字符串、空列表和空对象不显示对应行，但保留存储和导出；0、false 正常显示。

“用于对话”与 `$` 选择均仅在光标处插入固定身份及版本标签，不粘贴正文、不自动发送。每次输入最多一个技能，换选会替换旧标签，普通正文和参考保留；版本更新由用户明确选择保留旧版或切换新版，删除／失效时保留草稿并提示。

Input 的可选 skill 为 `{skillId, version}`；API version=null 表示首次接受解析当前版本，网页标签使用明确版本。宿主接受前加载完整文档、校验 requiredTools 与本次授权，并保存 SkillInput 和 SkillEvidence 全文／资源快照。所需工具未开放则 `SKILL_CAPABILITY_UNAVAILABLE`，不会由技能扩权；未声明的正文依赖不保证可静态识别。

执行快照保存完整 Document（含额外元数据），参与完整文档指纹检查。业务上下文继续读取名称、说明、指令和资源，未知字段不作为模型参数或执行指令注入；库项更新或删除后，恢复仍使用固定快照中的原数据。

技能参与实际模型上下文及原预算，只作用于本 Run 和恢复，下一次输入不自动继承。无技能的剧本等正式创作仍是基础 Agent 能力。运行恢复使用原快照，库项更新、删除或内置内容变化不替换依据。同一 requestId 重放先返回原 Run，不重新解析或重复写入。

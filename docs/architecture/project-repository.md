# 正式工程仓储

M1-02 实现本地单用户工程的持久化基础。工程生命周期由 `ProjectService` 提供，`ProjectStore`、`ProjectSession`、`ProjectTransaction` 定义存储接口，`SQLiteProjectStore` 是当前实现。M1-03 已增加公共提交、操作回执与 ChangeSet，工程创建/重命名可经 HTTP 和 Python 调用，见 命令实现。工作台、Agent 和 CLI 的产品入口按相应阶段接通。

## 工程身份与目录

Linux 组合根通过 `ApplicationPathProvider` 提供固定工程根目录。源码安装默认位于本仓库 `./projects/<projectId>/project.sqlite3`，不随终端 cwd 改变；可用绝对 `OPENDIRECTOR_PROJECTS_DIR` 覆盖，常规 wheel 默认 `~/OpenDirector/projects`。凭证与设备配置继续独立保存在应用目录。工程名是元信息，重命名不改变目录、工程 ID 或对象 ID。一个工程只有一个创作工作区，数据库不增加 Canvas 实体。旧应用数据目录中的工程保留并提示迁移，详见画布管理。

生命周期包括创建、列表、打开、读取、重命名和关闭。列表同时返回可用工程和不可读取目录的结构化问题，不隐瞒损坏工程，也不自动重建。创建先在同级隐藏临时目录建库，完成后在父目录锁内发布工程目录；失败清理未发布的临时目录。创建后的工程初始没有节点。

每个打开的工程由 Linux 文件锁持有独占写入权；进程退出后操作系统释放锁，残留锁文件不表示仍被占用。第二次独立打开返回 `PROJECT_BUSY`。`ProjectService` 对同一工程复用已打开会话，关闭释放数据库连接和锁。只读检查使用短只读事务，不取得工程写入锁。工程锁的实例发现与用户提示由 M1-05 完善。

`ProjectFiles` 隔离锁、目录同步和可靠发布，当前只装配 `LinuxProjectFiles`。领域模块与 SQLite 通用读写不直接依赖 fcntl 或 Linux 目录同步原语，后续平台替换此适配器；当前不声明 Windows/macOS 已支持。

## 权威数据与物理表

SQLite 是结构化工程数据的权威。`ProjectState` 是从库中读取的一致投影，不是在每次操作后整体覆盖写入的文件。数据库从 M1-02 的 `user_version=1` 升级到 M1-03 的 v2，使用应用标识拒绝无关 SQLite 文件；当前采用 rollback journal、`synchronous=FULL`、`foreign_keys=ON` 和显式事务。

| 表 | 职责 |
| --- | --- |
| project_header | 单份 Project 元信息与工程 changeCursor |
| collection_manifest | 已物化存储集合的类型、Schema 引用、存储版本和修改约束 |
| records_各集合名 | 各类对象独立的记录表；ID、revision 与经专属 Schema 校验的 payload |
| record_identities | 工程内全局对象身份、删除标记、最后 revision 和单调计数水位 |
| record_dependencies | 从权威对象解析的使用位置、目标和当前/历史/来源类别；属于可重建的索引 |
| operations / change_sets | M1-03 操作请求指纹和不可变回执，以及同事务记录的变化通知来源 |

首批集合为 nodes、groups、assets、resultVersions、generationSpecs、references、editorDocuments、documentVersions、inputSnapshots、jobs、adoptionRecords。每类都有明确的 Schema 和注册声明，普通写入不接受未注册集合或任意 JSON 字段。

工程元信息与节点布局分别存储。设备视口、选择状态和客户端草稿不进入 Project；M1-06 已交付独立文本草稿存储适配，视图状态及输入界面随交互阶段实现。M1-04 已实现素材字节发布、指纹复核和 HTTP 内容读取。M1-02 的合成工程样例与 M1-04 真实文件验收各自记录依据。

## 事务和关系校验

会话提供 `transaction()`，一次事务可以插入、更新、删除多个对象或重命名工程。记录插入时检查结构和项目身份；提交前统一校验完整关联，因此同批新增的节点、配置、文档、结果和任务可以相互引用，不依赖插入顺序。

可变对象更新必须传入当前 `expected_revision`，新 revision 必须恰好增加 1；归属、创建身份、声明的不可变字段和素材内容事实不能修改。selectionRevision/runEpoch 等计数不能倒退。不可变历史和执行快照只能追加，普通接口不允许改写或删除。对象删除保留身份与版本水位，普通 insert 不能重新使用旧 ID；未来撤销恢复需要专属接口，在保留水位之上分配新版本。

提交前检查工程内身份唯一、所有者和绑定、当前结果归属、固定素材类型与指纹、来源/任务/快照对应、文档专属关联及首批媒体区间等。规则分别由画布、素材、媒体、时间线和任务模块提供适配器，通用 SQLite 层不维护节点类型或编辑操作 switch。模型参数能力校验、锁定动作规则、任务状态机和采用决策仍由后续业务用例实现；仓储不是完整的创作命令层。

当前关系必须存在；历史来源的节点身份可以在节点删除后保留。结果、文档历史、输入快照对素材的固定引用继续形成保留依赖。删除节点的上层用例需要同批清理当前配置、参考和文档，否则提交失败；仓储不会级联抹掉历史。保留的素材和历史可通过工程读取及使用位置查询发现，素材侧栏在后续界面实现。

SQL 只改动提交涉及的对象和它们的依赖索引，不重新插入其他对象。当前一致性检查会读取并校验整个结构化工程，首期以清晰、可靠为先；大型工程若出现性能问题，再在保持规则一致的前提下优化受影响范围。

任一修改失败即使被调用方捕获，事务也被标记失败，禁止部分提交。M1-03 的业务 savepoint 可以整体回滚该次业务修改，再持久保存拒绝回执。成功修改使 changeCursor 增加一次，空事务和同名重命名不增加。公共提交的对象、身份水位、依赖索引、cursor、账本与 ChangeSet 保持事务一致。M1-06 已接通只读查询、SSE 和客户端恢复；通知默认保留最近 1000 项，截断与原命令共同提交，不删除 operations 回执，详见同步说明。

## 内容扩展与迁移

新增内容按其关系选择接入方式：

1. 已有对象新增字段：更新权威 Schema、版本与样例，提供旧记录到新结构的显式迁移。
2. 新节点或编辑文档：增加专属 Schema，组合 NodeKind/Node 与文档联合类型，注册绑定、结果类型和文档关联校验。
3. 新独立内容：增加集合 Schema、`CollectionDefinition` 和领域关联适配器，通过组合根装配。新集合使用现有事务与序列化机制，不要求修改通用仓储读写。

内置集合声明位于 `packages/contracts/definitions/storage.json`。声明约束集合名、recordType、schemaRef、storageVersion、可变性、不可变字段和单调字段。扩展集合自动进入组合后的 ProjectState，mutable recordType 同时进入 ObjectVersion；原始公开集合不能被遗漏。新增集合在旧工程中尚未物化时读取为空，首次写入在事务内建表和登记 manifest，无需重写已有集合。

数据库 `user_version`、集合 `storageVersion`、对象 `schemaVersion` 和交换格式 `ProjectState.formatVersion` 各有职责。当前迁移执行器按 `user_version` 选择显式迁移链：已有记录结构或 manifest 改变时，应增加目标数据库版本，并在同一迁移中升级所涉对象和集合版本。不能只收紧 Schema 而省略旧记录转换，也不能仅提升版本号后丢弃无法解析的数据。

升级前使用 SQLite Backup API 留下数据库备份，再在独占事务中依次运行受信任的迁移、校验新工程及 SQLite 完整性。迁移函数不得自行提交事务；执行器拒绝迁移中的事务控制。失败回滚，保留原库和备份，不自动覆盖原工程。M1-03 的实际 v1→v2 迁移增加操作和变化记录表，另保留测试迁移及故障注入验证。

未知数据库版本、未知集合、集合声明/版本不兼容、未知对象版本或未知节点类型均明确拒绝，保留原始数据库。较旧程序不能打开含新特性的工程后静默丢弃新内容。完整工程归档、跨工程复制及导入导出仍在 M10。

扩展验收已覆盖测试导演台节点、专属场景文档及独立备注集合的保存、重开和增量修改，测试类型不属于已开放产品功能。用例见 `packages/backend/tests/test_storage_extensions.py`；详细结果见 M1-02 验收。

# JSON 契约 v1

本目录的 JSON Schema Draft 2020-12 是公共结构的权威声明。`$id` 使用本机注册的 `urn:opendirector:contracts:v1:*`，不联网查找 Schema。解析拒绝重复 JSON 键、NaN／Infinity、孤立代理字符和不安全整数，并启用格式断言。

契约覆盖节点、素材、参考、生成配置、命令回执、查询、任务及冻结输入、助手、动效、时间线、技能库、动效库、工程归档与宿主通信。内置节点包括文本、图片、视频、音频、动效、时间线及主体；运行注册表声明其能力与可用性，不能仅凭结构存在推断操作可执行。

`../definitions/` 提供节点、存储及能力声明，`../examples/` 保存正反例。领域层继续校验工程内对象、归属、指纹、当前结果、版本基线、锁定、依赖、跨对象事务与任务状态迁移；结构校验不能代替这些约束。增加类型必须同步显式声明和正反例，不放行任意 kind／data。

```bash
python -m opendirector_contracts check
npm run contracts:generate
npm run contracts:check
```

Python 包位于 `../src/opendirector_contracts/`。生成器导出离线 bundle 并生成 TypeScript；生成文件不手工修改，检查命令验证声明和生成结果是否漂移。正式格式变更按当前领域约束实施，不为品牌迁移新增旧格式兼容入口。

相关说明：[公共命令](../../../docs/architecture/command-contract.md)、[任务契约](../../../docs/architecture/task-contract.md)、[工程仓储](../../../docs/architecture/project-repository.md)。各领域 Schema、源码和测试为当前实现依据；历史临时检查脚本与原验收报告未迁移。

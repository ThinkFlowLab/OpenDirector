# OpenDirector 2.0

本地 AI 创作工作台，提供画布、助手、图片／视频／音频生成、可编辑动效、素材与技能库，以及时间线编排和工程归档。桌面与鸿蒙复用同一套业务核心、JSON 契约和 Web 界面。

## 安装与运行

桌面使用 Python 3.11 和 Node.js 24（版本范围见 package.json）；准备 FFmpeg、ffprobe 和 Chromium。使用独立环境，不与其他版本共享配置或工程目录。

```bash
python -m venv .venv
source .venv/bin/activate
python scripts/setup_python_environment.py
npm ci
npm run contracts:generate
npm run build
opendirector launch --web-dir apps/web/dist
```

Windows 在 PowerShell 中使用 `.venv\Scripts\Activate.ps1` 激活独立环境。首次启动可通过 `OPENDIRECTOR_APP_HOME` 和 `OPENDIRECTOR_PROJECTS_DIR` 指定独立的绝对目录。实际用户工程、模型密钥和设备签名不随源码分发。

## 开发与测试

```bash
npm run contracts:check
npm run typecheck
npm test
python -m pytest packages/contracts/tests packages/backend/tests tests/integration
python -m pytest tests/e2e
```

业务测试使用受控服务和临时工程；测试支持位于 `tests/support/` 及 `tests/fixtures/`。历史一次性验收脚本、报告、截图和参考视频不属于当前工程。

## 构建与平台

- JSON 契约：`packages/contracts/schema/`；生成类型：`packages/contracts/generated/`。
- 当前设计与平台边界：参见 [文档索引](docs/README.md)。
- 本次迁移结果、后续修复与平台待验项：参见 [迁移验证记录](docs/development/migration-validation.md)。
- 鸿蒙准备和构建：参见 [应用说明](apps/harmony/README.md)。第一方 wheels、Web、图标与资源库存需从当前代码重建。
- 当前支持范围：Linux／WSL、Windows x64、macOS Apple Silicon 与鸿蒙专用装配。各平台实际验收状态分别记录，不能用主机测试代替真机验收。
- 工程归档使用 `.opendirector`；不提供旧产品命令或旧工程格式兼容层。

代码遵循 [Apache-2.0](LICENSE)。第三方资源保留各自来源与许可证。

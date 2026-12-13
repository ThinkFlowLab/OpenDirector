# Windows 和 macOS 本机运行与验证

本说明用于源码或 wheel 安装后的原生桌面宿主。各平台继续共用前端、业务服务、工程格式和任务调度；平台适配集中在 `opendirector_connection` 的操作系统原语、后端文件及进程适配器，以及本地入口的 `PlatformServices` 装配中。推进范围与验收边界见[平台支持方案](../draft/desktop-platform-support-design.md)。

## 支持目标与验收状态

首批采用 Python 3.11、本地文件系统和本机 Chrome／受控 Chromium，不增加桌面壳或图形安装器。Windows 支持目标为 Windows 11 x64，本机验收覆盖实际 Windows 设备；macOS 支持目标为 macOS 14 及以上的 Apple Silicon，原生环境验收待执行。最低系统版本按当前浏览器执行依赖划定，安装器会在安装依赖前检查目标。[Playwright 系统要求](https://playwright.dev/python/docs/intro#system-requirements)

已由用户确认：Intel Mac 另列后续专项，不为其降低当前固定依赖版本。`cryptography` 从 49 起已移除 Intel Mac 支持，当前固定版本 50.0.2 仅提供 Apple Silicon 的 macOS wheel。Rosetta 下的 x86_64 Python 也不在首批范围。[cryptography 官方变更说明](https://cryptography.io/en/50.0.2/changelog/)

目标范围不等于全部系统版本已经验收，具体结果以平台验证报告为准。

网络盘和同步盘不纳入首批支持。Windows 应用状态不接受 UNC 路径或目录联接；文件路径中的空格和中文应由原生测试覆盖。Windows 浏览器访问 WSL 后端仍属于 Linux 后端运行方式。

## Python 安装

在目标系统准备原生 Python 3.11 和独立虚拟环境。随后在仓库根目录运行以下脚本，直接安装 PyPI 正式发布的 SDK wheel：

```text
python scripts/setup_python_environment.py --dependency-report /absolute/path/native-dependencies.json
```

Windows 路径按本机实际位置填写。脚本安装固定版本依赖和五个本地包，显式将同版本的本地 SDK 构建替换为 PyPI 官方 wheel，并执行 `pip check`、SDK 版本与加载检查；不再扫描 SDK 源码指纹。依赖报告另附 `.sdk.json`，记录官方制品的下载地址和哈希。平台标记只调整系统特有依赖。使用 `--local-wheels` 可安装预先构建的五个 OpenDirector wheel；否则为源码编辑安装。

[requirements.txt](../../requirements.txt) 是固定 Python 版本清单，包含 Linux／Windows 特有依赖的 PEP 508 标记。Linux Conda 显式锁不能用于 Windows 或 macOS。安装失败时保留日志和依赖报告，不通过静默省略业务模块获得表面成功。

`scripts/check_desktop_dependencies.py` 可查询固定依赖的目标架构 wheel 标签，例如 `--platform darwin --architecture arm64 --output /absolute/path/macos-wheels.json`。该预检只证明产物可用性，不替代目标系统上的依赖解析、安装和执行验收。

## 工具和资源

- 提供目标系统的 FFmpeg、ffprobe，验证 H.264、AAC、PNG、音频处理和字幕绘制所需能力。
- 媒体工具支持 PATH、受控资源目录，以及 Windows Conda 的 `Library/bin`。也可分别通过 `OPENDIRECTOR_FFMPEG`、`OPENDIRECTOR_FFPROBE` 指定现有可执行文件的绝对路径。
- `OPENDIRECTOR_RESOURCE_DIR` 可指向统一的绝对资源目录，布局为 `bin/` 与 `fonts/`。固定字体为 `fonts/NotoSansCJKsc-Regular.otf`。
- 后端 wheel 包含固定字体与许可证，安装后不依赖鸿蒙源码目录。源码开发继续复用现有固定字体字节；Linux 字幕的已有 Fontconfig 默认行为保持不变。`OPENDIRECTOR_SUBTITLE_FONT` 可以显式指定固定字体的绝对路径。
- 动效供帧支持 Playwright 管理的 Chromium，以及已安装的目标平台 Chrome。`CHROMIUM_PATH` 可显式指定执行路径。首次安装受控浏览器可运行 `python -m playwright install chromium`。
- 前端仍用同一套构建产物，包含 `motion-host/`。源码构建使用仓库声明的 Node 版本及 `npm ci`、`npm run build`；已有构建产物时，运行宿主不要求本机 Node。

## Windows PowerShell 验证环境

在独立 Windows 本地目录准备源码／wheel、虚拟环境、媒体工具和前端产物，不复用正在运行的 WSL 工程与配置。示例中的目录仅供验证：

```powershell
$root = 'D:\OpenDirectorPlatformValidation'
$python = "$root\venv\Scripts\python.exe"
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = '1'
$env:OPENDIRECTOR_APP_HOME = "$root\app"
$env:OPENDIRECTOR_PROJECTS_DIR = "$root\projects"
$env:OPENDIRECTOR_FFMPEG = "$root\tools\ffmpeg-9.1-essentials_build\bin\ffmpeg.exe"
$env:OPENDIRECTOR_FFPROBE = "$root\tools\ffmpeg-9.1-essentials_build\bin\ffprobe.exe"
$env:CHROMIUM_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
& $python -m opendirector_cli doctor
& $python -m opendirector_local --check
& $python -m opendirector_cli launch --web-dir "$root\source\apps\web\dist" --print-url
```

核对 `doctor` 的平台为 `win32`，再打开返回的一次性链接。路径、命令和状态均应来自 Windows 原生环境；不能改为 `wsl python`。验证结束后，在相同隔离环境中执行 `python -m opendirector_cli stop`。

平台契约测试可由本机 PowerShell 执行：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
Set-Location "$root\source"
& $python -m pytest tests/integration/test_desktop_platforms.py -q
```

该测试覆盖私有元数据、不可覆盖发布、跨进程文件锁、二进制管道、背压超时、并行与取消，以及 Windows ACL、目录联接拒绝和进程树清理。完整验收还需覆盖宿主启停、工程重开、真实供帧、媒体输出和工作台交互。

完整的原生工作台场景位于 `tests/e2e/test_desktop_native.py`：使用真实浏览器和媒体工具，完成预览、批量取帧、独立视频节点、下载、含音频字幕的透明合成以及宿主重启。该场景不调用外部模型。工程跨平台验证可运行 `scripts/validate_desktop_project.py`，通过 `--source-project`、`--output` 和 `--web-dir` 指定来源、全新隔离输出目录及前端目录；脚本只修改新副本，并核对来源数据库未改变。

## macOS 与鸿蒙验证边界

macOS 使用 `~/Library/Application Support/OpenDirector` 保存本机数据与配置，缓存位于 `~/Library/Caches/OpenDirector`。可通过 `OPENDIRECTOR_APP_HOME` 和 `OPENDIRECTOR_PROJECTS_DIR` 建立独立验收目录，运行相同的安装流程、平台契约和业务场景。

macOS 原生验收必须在实际 Mac、远程 Mac 或相应系统与架构的 CI 执行环境上开展。Linux 上的适配器装配检查和模拟测试不能替代原生执行结果。图形安装包、签名和公证属于后续产品分发范围。

桌面凭证继续保存在受本机访问控制保护的存储中：Windows 使用当前用户与 SYSTEM 的 ACL，Linux／macOS 使用 POSIX 私有目录及文件权限。本轮未新增 DPAPI 或 Keychain 凭证格式；凭证和实例发现状态不随工程迁移。

鸿蒙原生桥接、ArkWeb、ASSET 凭证和 HAP 生命周期接口保持原状。共享层修改需通过现有鸿蒙组合回归，设备行为继续按既定真机验收安排确认。

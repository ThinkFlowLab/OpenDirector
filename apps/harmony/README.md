# OpenDirector 鸿蒙 PC 应用

应用身份为 `com.opendirector.pc`，显示名称为 OpenDirector。目标为 API 26／Kernel 1.13.0／ARM64，compatible SDK 26.0.0、target SDK 26.0.1。ArkUI／ArkWeb 原生壳与私有 CPython 3.12.15 HNP 装配共享后端、契约和 Web 工作台，设备无需另装 Python、pip 或编译器。

## 准备与构建

第三方依赖来源、哈希、许可证和锁定版本分别记录在 `dependencies/manifest.json`、`dependencies/requirements.lock.txt`。106 个第三方分发包与 4 个第一方 wheel 独立管理；第一方制品从本仓库重建，不能复用其他应用的 wheel。SDK 为 PyPI 官方 openjiuwen 0.1.20；鸿蒙使用明确裁剪的运行依赖集合，不以此声称安装了完整 SDK 的全部可选能力。

```bash
python scripts/harmony/refresh_first_party.py
python scripts/harmony/build_app_icon.py
python scripts/harmony/build_workbench.py
```

具体参数与准备顺序见 [构建说明](../../docs/development/harmonyos-project-update-and-build.md)，命令行选项可通过各脚本的 `--help` 查询。媒体工具由 `scripts/harmony/build_media_tools.py` 构建，制品、源码及许可证库存位于 `media/`；固定字体采用 OFL-1.1，启用 x264 的工具按 GPL-2.0-or-later 交付。

在 Windows DevEco Studio 中打开本工程，使用 SDK 26.0.1。命令行构建从本目录执行，按本机安装位置设置 StudioHome：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Build-Stage01.ps1 -StudioHome 'D:\program\Huawei\DevEco Studio'
```

构建脚本同步 OHPM 依赖、核对运行时及 wheel 哈希、交叉编译原生桥接并准备 HNP，最后检查 HAP 的嵌入内容。`local.properties`、构建缓存、HAP／HNP 和设备签名不提交。

## 签名与数据隔离

不复制其他应用的密钥、Profile 或 `.sign`。`default` 产品关联同名签名方案；设备安装前须为 `com.opendirector.pc` 配置匹配的调试签名。unsigned HAP 仅用于构建检查，不能视为安装验收通过。新应用使用独立私有目录，不自动继承原应用的工程、系统 ASSET 主密钥或加密模型配置。

系统凭据、文件选择／保存、受管子进程、媒体与字体通过鸿蒙平台边界接入。桌面与鸿蒙继续使用同一套创作、助手、动效、时间线、调度及归档业务实现。

`python/untrusted-cert.pem` 与 `untrusted-key.pem` 是公开的本机 TLS 拒绝测试夹具，不是产品凭据或应用签名。公开 HTTPS 使用应用内 CA 并保持证书验证。

## 验证

主机运行 `node --test scripts/harmony/tests/*.test.cjs`，并执行共享 Python 回归与资源／制品清单校验。原生桥接、ArkWeb、设备文件保存、凭据和实际媒体输出需要新应用真机验收。固定诊断不调用计费模型；真实模型测试仅在用户显式配置并授权后运行。

本分支实际通过的检查及待验项见 [迁移验证](../../docs/development/migration-validation.md) 和 [平台状态](../../docs/development/platform-status.md)。历史阶段记录不作为新应用的设备验收结论。

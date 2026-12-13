# OpenDirector 鸿蒙工程更新与构建

本工作区源码是唯一维护入口；Windows DevEco 工程由源码和当前产物单向导出。旧阶段版本、文件数量和签名验收记录不作为本分支结果；当前结果见 [迁移验证](migration-validation.md)。

## 2 路径和目录对应关系

| 用途 | WSL 路径 | Windows 路径 |
| --- | --- | --- |
| 代码源仓库 | `/home/wuzhf9/workspace/ai_video/OpenDirector2.0` | 在 WSL 工作区维护 |
| DevEco 导出工程 | `/mnt/d/OpenDirector2Migration20261211/Harmony` | `D:\OpenDirector2Migration20261211\Harmony` |
| DevEco Studio 安装目录 | `/mnt/d/program/Huawei/DevEco Studio` | `D:\program\Huawei\DevEco Studio` |

具体文件对应关系如下。表中的导出工程路径均相对于 `D:\OpenDirector2Migration20261211\Harmony`。

| 仓库中的源码或准备目录 | 导出工程中的位置 | 作用 |
| --- | --- | --- |
| `apps/web/src` 和前端使用的契约生成物 | 经构建进入 `python/workbench` | 原版和鸿蒙版共用的前端界面与交互 |
| `packages/contracts`、`packages/connection`、`packages/backend`、`apps/local` | 经打包进入 `dependencies/wheels` | 共用契约、连接、后端和本机服务 |
| `apps/harmony/entry` | `entry` | 鸿蒙窗口、ArkWeb、原生桥接、图标等 |
| `apps/harmony/python` | `python` | 鸿蒙运行宿主及准备好的前端产物 |
| `apps/harmony/runtime` | `runtime` | Python 运行时和 HNP 配置 |
| `apps/harmony/media` | `media` | 鸿蒙 FFmpeg、ffprobe、字体等运行依赖 |
| `apps/harmony/scripts` | `scripts` | Windows 端构建、HNP 准备和注入脚本 |

前端先构建到 `apps/web/dist`，再复制到仓库 `apps/harmony/python/workbench`，随后导出到 D 盘工程。构建 HNP 时，前端进入包内 `app/workbench`，Python wheel 展开到 `app/vendor`，媒体依赖进入 `app/media`。

仓库中有两组用途不同的脚本：

- `scripts/harmony/`：在 **WSL** 中运行，负责准备产物、导出工程和检查安装包。
- `apps/harmony/scripts/`：随工程导出为 D 盘的 `scripts/`，在 **Windows** 中运行，负责构建和 HNP 处理。

日常代码修改应在当前仓库完成，再更新 D 盘工程。**仅在 DevEco 中点击构建，不会自动重新打包仓库中的前端或 Python 源码**；DevEco 消费的是已经导出的准备产物。

## 3 在 WSL 中更新导出工程

### 3.1 完整更新命令

在 WSL 中执行，三个准备和导出步骤应按顺序运行；前一步失败时先处理错误，再继续下一步。

```bash
cd /home/wuzhf9/workspace/ai_video/OpenDirector2.0
source .venv/bin/activate

# 更新共用 Python 代码的 wheel
python scripts/harmony/refresh_first_party.py

# 构建共用前端并准备鸿蒙前端产物
python scripts/harmony/build_workbench.py

# 更新已有的 DevEco 工程
python scripts/harmony/create_stage01_project.py \
  --destination /mnt/d/OpenDirector2Migration20261211/Harmony \
  --update
```

需要显式传入 `--destination`。脚本默认路径不是当前使用的 D 盘工程路径。

### 3.2 各步骤的职责

1. [refresh_first_party.py](../../scripts/harmony/refresh_first_party.py) 重建四个第一方 wheel，更新清单中的哈希和大小，并核对现有第三方 wheel；**不会升级或重新解析第三方依赖**。
2. [build_workbench.py](../../scripts/harmony/build_workbench.py) 执行前端构建，把产物放入 `apps/harmony/python/workbench`，更新 `workbench-manifest.json` 中的源码、产物哈希及应用版本。它自带前端构建，无需事先再执行一次 `npm run build`。
3. [create_stage01_project.py](../../scripts/harmony/create_stage01_project.py) 将准备好的 `apps/harmony/` 内容更新到 D 盘工程，并生成 `source-manifest.json`。

可以根据修改范围省略无需执行的准备步骤，但每次都需要导出后再构建。

| 修改范围 | 导出前需要执行 |
| --- | --- |
| 仅共用前端 | `build_workbench.py` |
| 仅共用 Python 后端 | `refresh_first_party.py` |
| 仅鸿蒙原生界面、资源或桥接 | 通常直接导出 |
| 同时修改前后端 | 两个准备脚本都执行 |
| 修改契约定义 | 先执行 `npm run contracts:generate`，再更新 Python wheel 和前端产物 |
| 修改应用版本 | 同步版本配置，并重新执行 `build_workbench.py` 更新产物清单中的应用版本 |

上述流程用于已经准备好运行时和依赖的当前工程。普通业务代码修改不需要重新交叉编译 FFmpeg 或重建全部第三方依赖。

### 3.3 本机文件保留和冲突处理

导出脚本按 `source-manifest.json` 管理文件，不是覆盖整个目标文件夹：

- 更新受管理且未在目标侧独立修改的文件。
- 删除新源码中已移除、且目标内容仍与上次清单一致的旧受管理文件。
- 保留 `.sign`、`.idea`、`.hvigor`、`oh_modules`、`node_modules`、`build`、`.hnp-work`、`hnp`、`local.properties` 和 `paths.local.json` 等本机配置或产物。
- 按当前 `product.json` 的正式产品策略排除开发验证载荷。

如果目标侧受管理文件出现独立修改，脚本在写入前停止并提示：

```text
Local modification needs review before updating: ...
```

此时先核对 D 盘修改，将需要保留的代码回收到仓库中，再执行导出。不要通过删除整个 D 盘工程或无条件覆盖目录绕过核对，以免丢失本机签名配置和需要保留的修改。

## 4 在 Windows 中构建鸿蒙安装包

### 4.1 构建命令

完成 WSL 中的更新后，在 **Windows PowerShell** 中执行：

```powershell
cd D:\OpenDirector2Migration20261211\Harmony

powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\Build-Stage01.ps1 `
  -StudioHome 'D:\program\Huawei\DevEco Studio'
```

也可以使用 DevEco Studio 打开这个 D 盘工程后构建。两种方式都应先完成仓库准备和工程导出。

[Build-Stage01.ps1](../../apps/harmony/scripts/Build-Stage01.ps1) 使用 DevEco Studio 自带的 Node、OHPM、Hvigor 和 JBR，设置 SDK 与 Java 路径，执行 `ohpm install --all`，随后以 `product=default`、`module=entry@default` 和 `buildMode=debug` 构建 HAP，默认禁用 Hvigor daemon。

脚本名中的 `Stage01` 是历史命名；当前 `product.json` 使用 `workbench` 产品配置，构建的是完整工作台。

### 4.2 自动执行的 HNP 处理

当前 Hvigor 构建流程会自动：

1. 准备 Python 运行时、业务 wheel、前端和媒体依赖。
2. 编译鸿蒙原生桥接。
3. 生成 HNP，并在 HAP 打包后、签名前注入。
4. 签名 HAP，并核对最终安装包内的 HNP。

不需要手动制作 HNP，也不需要修改签名后的 HAP。当前流程使用已有签名配置，生成 **debug 配置的签名 HAP**，不等同于应用商店发布流程。

### 4.3 输出位置

最终安装包：

```text
D:\OpenDirector2Migration20261211\Harmony\entry\build\default\outputs\default\entry-default-signed.hap
```

对应 WSL 路径：

```text
/mnt/d/OpenDirector2Migration20261211/Harmony/entry/build/default/outputs/default/entry-default-signed.hap
```

中间生成的 HNP：

```text
D:\OpenDirector2Migration20261211\Harmony\hnp\arm64-v8a\opendirectorruntime.hnp
```

## 5 构建后的交付检查

回到 WSL 仓库目录并使用 `opendirector` 环境，执行：

```bash
python scripts/harmony/verify_delivery.py \
  --project /mnt/d/OpenDirector2Migration20261211/Harmony \
  --signature-tool '/mnt/d/program/Huawei/DevEco Studio/sdk/default/openharmony/toolchains/lib/hap-sign-tool.jar' \
  --output /tmp/opendirector-harmony-delivery.json
```

[verify_delivery.py](../../scripts/harmony/verify_delivery.py) 核对导出文件、前端源码和产物、第一方 Python 源码和 wheel、包内 HNP、AArch64 原生文件、运行时版本及正式产品排除项。传入 SDK 签名工具后，还会检查 HAP 签名、摘要、原生代码签名和权限。

需要显式传入 `--project`，确保检查的是实际使用的 D 盘工程。示例把检查结果保存到 `/tmp`，避免覆盖之前的验收记录。

检查通过后，再安装到真机验证实际功能。覆盖安装应继续使用相同应用标识和签名，保留已有应用数据。

## 6 新版本的同步要求

发布新版本时同步修改以下三个位置：

| 文件 | 需要同步的字段或内容 |
| --- | --- |
| [AppScope/app.json5](../../apps/harmony/AppScope/app.json5) | `versionName`、递增的 `versionCode`、`buildVersion` |
| [runtime/hnp.json](../../apps/harmony/runtime/hnp.json) | 与应用对应的 HNP `version` |
| [probe_runner.cpp](../../apps/harmony/entry/src/main/cpp/probe_runner.cpp) | 原生加载路径中的 `opendirectorruntime_<版本号>` |

当前对应值分别为 `0.29.1`、`2901000`、`53`，运行时目录为 `opendirectorruntime_0.29.1`。

版本配置更新后，即使前端业务源码未修改，也应重新执行 `build_workbench.py`，更新产物清单中的应用版本，然后依次导出工程、构建 HAP、执行交付检查和真机验证。

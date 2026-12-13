# 鸿蒙应用图标与启动窗口最大化

日期：2026-11-28。当前版本：0.27.11／2711000／build 49。状态：应用图标底板已改为白色，SDK 构建、资源与签名核验通过；真机白底图标显示待确认。

本次只调整鸿蒙原生资源与启动配置。原版桌面及共用工作台、助手、项目数据、后端、契约和媒体链路继续沿用当前实现。

## 1 应用与系统启动图标

品牌来源为 [opendirector-logo.png](../../apps/web/src/assets/brand/opendirector-logo.png)，保留原有图案、颜色及高光。由开发脚本 [build_app_icon.py](../../scripts/harmony/build_app_icon.py) 等比生成资源，不调用图像生成模型；脚本不进入应用运行时。

唯一的图标资源组位于 `apps/harmony/AppScope/resources/base/media/`：

| 资源 | 用途 |
| --- | --- |
| `opendirector_icon_foreground.png` | 1024×1024 透明前景，同时用于系统启动窗口图标 |
| `opendirector_icon_background.png` | 1024×1024 RGB 不透明白色底板，颜色为 `#FFFFFF`，源 PNG 无 Alpha 通道 |
| `opendirector_icon.json` | 引用上述前后景的分层图标 |

`AppScope/app.json5.icon` 与 `EntryAbility.icon` 统一引用 `$media:opendirector_icon`，`startWindowIcon` 引用 `$media:opendirector_icon_foreground`。清理 AppScope 和 entry 中原有的同名模板图标，避免合并覆盖。系统启动窗口的默认及深色背景均为 `#101114`，与现有准备工作台界面一致。

前景按有效 Alpha 范围定位，保留高光边缘后等比居中；底板全幅不透明，由系统应用各场景遮罩。已检查小尺寸和圆形遮罩预览，实际系统图标效果仍以真机为准。

开发侧再生和检查：

```bash
python scripts/harmony/build_app_icon.py
python scripts/harmony/build_app_icon.py --check
```

脚本依赖开发环境已有 Pillow，生成文件随源码交付，不增加目标运行环境依赖。

## 2 主窗口默认最大化

在 `entry/src/main/module.json5` 的 `EntryAbility` 中配置：

```json
"supportWindowMode": ["fullscreen", "split", "floating"],
"metadata": [
  {
    "name": "ohos.ability.window.isMaximize",
    "value": "true"
  }
]
```

使用系统的普通最大化状态，保留标题栏、Dock 及用户还原、缩放、最小化和分屏的能力。配置在新建主窗口时生效；从后台返回时沿用用户当前窗口状态，不在 `onForeground` 中重复最大化，也不增加启动后的尺寸轮询。

当前原生代码未主动启用窗口尺寸记忆。官方窗口策略中，外部启动参数指定尺寸和显式开启的尺寸记忆优先级高于最大化元数据；后续如果调整这些策略，应重新核对启动行为。

## 3 验证与交付

开发侧核对图标来源、生成资源可再生性、1024 尺寸、前后景 Alpha、两处图标引用、SDK 配置 schema 和共用前端载荷。正式安装包使用现有 DevEco 工程和签名构建。

[verify_delivery.py](../../scripts/harmony/verify_delivery.py) 增加对最终 HAP 的图标资源及主窗口配置核验：应用和入口图标一致、启动图标正确、图标在资源索引中的名称／ID／路径关系正确、SDK 缩放后的图案与源图匹配、模板资源移除，以及最大化元数据和还原／分屏模式确实进入编译后的 `module.json`。

最终记录：功能与资源核验、安装包与签名、真机待验清单。开发机不代替鸿蒙 PC 真机的窗口管理与 Launcher 验收。

真机需覆盖安装后检查：

1. 桌面、Dock、应用列表、最近任务中的图标及小尺寸识别度。
2. 系统启动窗口使用 OpenDirector 标识，随后进入现有准备工作台流程。
3. 完全退出后重新打开，主窗口默认最大化，标题栏与 Dock 正常。
4. 手动还原、缩放、最小化恢复和分屏后，现有窗口操作正常。
5. 从后台返回保持当前窗口状态，原有项目与工作台操作正常。

## 4 官方依据

- [应用图标规范](https://developer.huawei.com/consumer/cn/doc/design-guides/application-icon-0000001953444009/)：电脑端采用 1024×1024 PNG 分层图标，背景不含透明像素，系统负责遮罩裁切。
- [配置应用图标和名称](https://developer.huawei.com/consumer/cn/doc/harmonyOS-guides/layered-image/)：应用与入口图标的资源引用及优先级。
- [窗口元数据配置](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-guides/window-config-m/)：`ohos.ability.window.isMaximize`、支持模式及窗口策略优先级。
- [窗口模式概述](https://developer.huawei.com/consumer/cn/doc/HarmonyOS-Guides/window-mode-overview/)：MAXIMIZE 为保留系统窗口装饰和 Dock 的最大化状态。

## 5 SDK 图标编译与核验方式

本机 SDK 的资源工具会把分层 JSON 中的 `$media:名称` 转换为数值资源 ID，同时将应用图标由源文件的 1024×1024 缩放为 512×512 PNG。这是资源编译过程；源码继续保留规范要求的 1024×1024 图标，未修改 SDK，也未在签名之后替换图片。

核验读取最终 HAP 内的 `resources.index`，关联应用图标、分层 JSON、前景、背景及系统启动图标的 ID 和实际路径；随后按编译后尺寸比较渲染图案。缩放会产生颜色和 Alpha 舍入差异，记录保留实际尺寸、Alpha 范围和图像误差。错误的路径、替换成背景的前景图和异常尺寸均须被核验拒绝。

SDK 行为依据：[OpenHarmony 资源工具的 ScaleImage 实现](https://github.com/openharmony/developtools_global_resource_tool/blob/master/src/compression_parser.cpp)，以及本机最终 HAP 的实际资源索引与 PNG。图标的真机外观仍按第 3 节验收。

## 6 交付结果

0.27.10／2710000／build 48 已通过 SDK 签名构建与独立核验。最终包中的应用／入口／启动图标引用、分层资源索引映射、SDK 缩放图案和普通最大化配置均已核对。源图标生成检查、SDK 配置格式检查和三项错误资源拒绝检查通过。

与 0.27.9 相比，HNP 内仅版本配置变化；共享前端、后端、契约、框架、第三方依赖和媒体文件内容一致。鸿蒙生命周期的 ArkTS 代码保持当前实现。签名 HAP 位于 `D:\DevEcoStudioProjects\OpenDirectorHarmony\entry\build\default\outputs\default\entry-default-signed.hap`，真实设备图标与窗口行为待覆盖安装后按清单确认。

## 7 白色图标底板调整

0.27.11／2711000／build 49 将应用图标的底板由深色 `#101114` 改为纯白 `#FFFFFF`。Logo 前景、缩放及位置沿用上一版；系统启动窗口继续使用透明 Logo 与原深色背景。主窗口默认最大化、还原／缩放／分屏及后台返回策略继续沿用 0.27.10。

本次记录：白底图标核验、安装包与签名。真机需覆盖安装后检查桌面、Dock、应用列表及最近任务中的白底图标。

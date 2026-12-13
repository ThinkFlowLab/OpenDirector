# OpenDirector 鸿蒙迁移第一步 固定平台与基础依赖

全程约束（2026-11-26 用户确认）：**保持原版正式产品功能与交互一致，尽可能复用原版代码；仅针对实际平台差异补最小适配，共享 bug 在公共实现修复。** 后端潜在能力和专项验证控件不自动变成新增产品功能。该要求适用于整个迁移的全部阶段，见全程迁移原则。下文历史开发及验收事实保留。

日期：2026-11-23。状态：**第一步已按本轮验收范围闭环：真机 16 项检查及重启、停止后重跑复验通过。启动耗时按用户要求暂不统计，内存保留主进程 76.81 MB 的 Profiler 观测；完整性能基线列入后续补测。** 工程源码位于 `apps/harmony/`，独立 DevEco 工程位于 `D:\DevEcoStudioProjects\OpenDirectorHarmony`。准备情况与检查结果见实施记录。承接鸿蒙 PC 迁移总调研与八步路线。本阶段建立 OpenDirector 自己的鸿蒙应用工程，固定运行环境，并验证现有基础依赖在目标设备上的实际行为，为常驻宿主、Agent 和完整工作台接入提供底座。

本期采用 ArkUI 外壳＋ArkWeb 混合界面，保留现有 React 工作台和 Python 公共业务核心，固定 API 26／Kernel 1.13.0。实现直接面向该基线，不增加旧平台或旧协议兼容分支；现有 Linux 实现继续保留，通过平台适配器与鸿蒙实现并存。

## 1 目标与阶段边界

完成后，用户能够安装并启动 OpenDirector 鸿蒙应用，在最小诊断页面查看 Python 和基础依赖的检查结果，无须自行安装 Python、配置 Conda 或执行 pip。

本阶段交付：

1. 具有 OpenDirector 独立身份、可以构建签名并安装的鸿蒙工程。
2. 固定版本和制品身份的 Python、标准库、基础第三方依赖与 CA 证书。
3. 受控的原生启动桥接、基础诊断入口与结果展示。
4. 覆盖实际行为的依赖检查，以及设备和构建环境记录。
5. 可复验的依赖清单、制品哈希、许可清单、构建步骤和验收报告。

完整 OpenDirector 常驻宿主、正式工程存储和公共命令在第二步接入；openJiuwen、工具调用和技能闭环在第三步验收；FFmpeg、字体和完整媒体合成在第四步验证；完整 React 工作台及交互在第五步接入。本步先登记后续依赖，检查基础环境选择是否与其冲突。

本阶段的最小 HTTP 服务仅用于验证网络和服务依赖，不代表正式宿主已接入。诊断使用临时数据，不调用付费生成模型，也不改写正式工程。

## 2 固定平台与构建基线

| 项目 | 本阶段方案 | 固化要求 |
| --- | --- | --- |
| 目标设备 | HarmonyOS PC | 记录设备型号、系统完整版本和实际内核信息 |
| 平台基线 | API 26／Kernel 1.13.0 | 作为本期目标，保留设备核对证据 |
| SDK | 沿用参考工程 compatible SDK 26.0.0、target SDK 26.0.1 配置 | 固定实际安装的 SDK、DevEco、Hvigor、CMake、Ninja 和交叉编译工具链版本 |
| CPU 与运行时 ABI | ARM64，`arm64-v8a`，OHOS／musl | 原生扩展与解释器、动态加载器匹配 |
| Python | CPython 3.12.15，沿用已验证运行时制品 | 保存来源、SHA256、载荷清单和许可证 |
| 应用结构 | ArkUI 外壳＋ArkWeb | 本阶段先加载最小诊断页面 |
| 分发 | Python、基础依赖及证书随应用离线打包 | 安装后的运行不依赖联网安装包或用户开发环境 |
| 应用身份 | OpenDirector 独立的 bundle、HNP 名称和版本 | 替换演示工程身份，使用本工程签名配置 |

CPython 参考制品为 `python-3.12.15-ohos-aarch64.tar.gz`，参考记录 SHA256 为 `2b392bb2145d7190acd28e735f2b51a852aa2773c3e798930edc97448bfacdc0`。实际打包必须再次核对制品及最终载荷，参考元数据中的安装脚本不作为应用安装流程直接照搬。

采用当前参考工程已跑通的 Windows DevEco 构建方式作为首个可复验入口，记录真实构建环境。Node、前端构建工具和打包工具属于开发机依赖，构建后的静态资源随应用分发，无须在目标设备部署 Node 服务。

已新增 `apps/harmony/` 保存 OpenDirector 鸿蒙工程，准备与导出脚本位于 `scripts/harmony/`，DevEco 内的构建辅助脚本随工程提供。工程基于 MyApplication 空白模板建立；HarmonyPythonCanvas 保留为运行时对照工程，不直接改造成 OpenDirector，也不复制其签名私钥、设备凭据或工程数据。本机工具链位置通过构建参数或环境变量提供。

依据：[运行时来源记录](../../../DevEcoStudioProjects/HarmonyPythonCanvas/runtime/upstream.json)、[参考构建配置](../../../DevEcoStudioProjects/HarmonyPythonCanvas/build-profile.json5)、[原生构建配置](../../../DevEcoStudioProjects/HarmonyPythonCanvas/entry/build-profile.json5)。

## 3 基础依赖范围与验证方式

### 3.1 本阶段必需依赖

| 依赖组 | 内容 | 实际验证 |
| --- | --- | --- |
| Python 标准库 | `ssl`、`sqlite3`、`asyncio`、线程、`fcntl`、子进程及基本文件操作 | TLS、事务、并发与取消、锁冲突、进程执行及文件写入等实际行为 |
| 公共契约 | `jsonschema`、`referencing`、格式校验器、`rfc8785` 及传递依赖 | 加载随包分发的 Schema／定义／示例，校验合法和非法数据，检查规范化结果 |
| 网络请求 | `httpx`、`httpcore` 及传递依赖 | 使用应用内 CA 完成 HTTPS 请求，保持证书校验，记录失败原因 |
| HTTP 服务基础 | FastAPI、uvicorn、Pydantic 及传递依赖 | 最小回环服务的请求、流式响应和关闭 |
| 图像与文本基础 | Pillow、`regex` 及其底层依赖 | PNG／JPEG 实际编解码，中文和 Unicode 文本处理 |
| OpenDirector 自有包 | contracts、connection、backend、local | 检查包和资源完整性、受控加载路径及本阶段所需模块，不以全部业务装配作为基础检查入口 |

参考工程当前 `site-packages` 基本为空，其 Python 和云端请求成功尚未覆盖上述第三方依赖。标准库扩展文件存在也不能代替实际行为验收。

### 3.2 原生扩展与版本策略

重点验证 `pydantic_core`、`rpds-py` 的 Rust 扩展，以及 Pillow、`regex` 的 C 扩展和动态库。第三步所需的 `tokenizers` 提前纳入依赖风险清单，完整 Agent 运行按第三步验收。

Linux wheel 即使同为 ARM64，也不能直接认定为鸿蒙可用制品。逐项核对 CPython 3.12 ABI、OHOS／musl、ELF 架构和动态库依赖；有原生代码的依赖优先查找匹配目标平台的社区制品，缺失时复用已有配方从源码构建目标制品。

以现有[联合依赖锁定文件](../../scripts/harmony/desktop-requirements.lock.txt)及各包声明为起点，提取鸿蒙基础依赖闭包并锁定版本、来源、源码哈希、构建参数和制品哈希。基础依赖单独成清单，后续 Agent 依赖再扩展；不能直接把整个开发环境或参考工程的宽范围依赖组装入应用。

优先保持现有已验证版本。遇到目标平台构建或运行失败时，保留具体错误，再评估局部适配；不静默降级、替换模型适配器或整体改写业务引擎。uvicorn 沿用当前普通依赖范围，不因参考工程使用 `uvicorn[standard]` 而额外引入不需要的原生扩展。

依据：[契约包依赖及资源打包](../../packages/contracts/pyproject.toml)、[后端依赖](../../packages/backend/pyproject.toml)、[宿主依赖](../../apps/local/pyproject.toml)。

### 3.3 社区适配仓库与证据边界

2026-11-23 补充调研：五类重点原生依赖均可找到社区适配记录或构建方案。第一步据此采用“优先审计和复用匹配制品，缺失部分再构建”的顺序。社区记录降低了可行性风险，OpenDirector 仍需完成固定版本、私有 HNP 环境下的真机验收。

| 仓库 | 可借鉴内容 | 证据边界 |
| --- | --- | --- |
| [HarmonyOS-Dev-Env-Skill](https://github.com/chenjh16/HarmonyOS-Dev-Env-Skill) | 商用鸿蒙 PC 的 Python 依赖测试记录、C／Rust 扩展构建、动态库及签名处理 | 维护者报告的环境为 Python 3.12.8／HongMeng Kernel 1.12.0／aarch64；不等于本工程 3.12.15／Kernel 1.13.0 私有 HNP 验收 |
| [ohos-wheel-build](https://gitcode.com/yp9522/ohos-wheel-build/blob/main/START-OHOS.md) | pydantic_core、rpds-py 等包的源码构建、wheel 安装和导入检查流程 | 构建指南和排障依据；其中的检查命令不自动构成通过记录 |
| [oh-edu-pkgs](https://github.com/SSRVodka/oh-edu-pkgs) | Pillow、regex、tokenizers 的源码级构建配方 | 面向 OpenHarmony；配方存在不代表商用鸿蒙 PC 应用内运行已通过 |

本次调研读取了公开文档和构建配方，未下载审计上述 wheel，也未在鸿蒙设备上复跑。依赖声明、构建方案、预编译制品、维护者功能测试和本项目真机验收分别记录。

### 3.4 五类依赖的社区记录与当前版本

| 依赖 | 社区记录 | 方法与具体边界 | OpenDirector 当前锁定版本 |
| --- | --- | --- | --- |
| pydantic_core | 通过 Pydantic 2.13.4 的模型、字段校验和序列化测试验证其底层能力 | maturin 构建 core，处理签名及扩展后缀；该测试条目未单独给出 core 版本 | pydantic_core 2.50.5，Pydantic 2.14.4 |
| rpds-py | 2026.5.1，多种持久化数据结构测试通过 | Rust／PyO3 构建及签名、后缀处理 | 2026.9.1 |
| Pillow | 12.2.0，图像处理分类标记通过 | 编译 libjpeg／libpng 等底层库 | 12.3.0 |
| regex | 2026.5.9，匹配与模糊搜索测试通过 | 使用鸿蒙预编译 wheel，调整扩展后缀 | 2026.11.19 |
| tokenizers | 0.23.1，编码、解码、批处理、保存等测试通过 | maturin 构建；使用 fancy-regex 替代 onig；完整 Agent 验收仍属第三步 | 0.23.3 |

以上通过项来自维护者的[逐包测试记录](https://github.com/chenjh16/HarmonyOS-Dev-Env-Skill/blob/main/harmonyos-dev-env/docs/python-adaptation/packages-detailed.md)和[分类与环境记录](https://github.com/chenjh16/HarmonyOS-Dev-Env-Skill/blob/main/harmonyos-dev-env/docs/python-adaptation/packages-overview.md)。构建方法见[扩展适配指南](https://github.com/chenjh16/HarmonyOS-Dev-Env-Skill/blob/main/harmonyos-dev-env/docs/python-adaptation/extension-guide.md)。当前版本依据本仓库联合锁定文件；不能因社区较旧版本通过而静默降级。

oh-edu-pkgs 的实际配方提供另一组源码构建参考：[Pillow 12.1.0](https://github.com/SSRVodka/oh-edu-pkgs/blob/main/python3-pillow/BUILD) 使用交叉环境及目标图像库，[regex 2026.6.28](https://github.com/SSRVodka/oh-edu-pkgs/blob/main/python3-regex/BUILD) 调用 Python 交叉构建辅助逻辑，[tokenizers 0.22.2](https://github.com/SSRVodka/oh-edu-pkgs/blob/main/python3-tokenizers/BUILD) 声明 PyO3／Rust 构建类型。可复用其方法，不直接将这些版本或编译产物视为当前依赖的替代品。

### 3.5 Linux wheel 与鸿蒙制品的适用范围

| 制品类型 | 对本项目的处理方式 |
| --- | --- |
| py3-none-any 等纯 Python 通用 wheel | 优先复用，检查 Python 版本、系统调用、资源及传递依赖 |
| manylinux ARM64 wheel | 面向 glibc Linux，不能作为当前 OHOS／musl 环境的默认可用制品 |
| musllinux ARM64 wheel | 面向 musl Linux；同用 musl 不保证鸿蒙的系统接口、动态加载及签名环境兼容 |
| 针对 OHOS 构建的 wheel 或动态库 | 优先候选，检查 Python ABI、架构、动态库、签名、加载位置和实际功能 |

标签格式及 manylinux／musllinux 的范围见 [Python 平台兼容标签规范](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)。修改 wheel 文件名只能影响安装器的标签匹配，不能转换二进制 ABI；修改扩展模块后缀也不能补齐缺失符号或底层库。abi3 表示一定范围的 CPython ABI 兼容，也不能据此推导跨操作系统兼容。

社区扩展指南包含重命名 Linux wheel 的尝试，同时也使用源码构建、动态库修复和签名；这类特殊复用须逐包验证，不推广为鸿蒙普遍兼容 Linux wheel 的结论。`aarch64-linux-ohos` 虽含 linux，仍是 OHOS 目标标识，不能与普通 `aarch64-linux-gnu` 混同。

### 3.6 现有验证工程的二进制来源

HarmonyPythonCanvas 当前已跑通的内容并非通过直接复制普通 Linux wheel 实现：

- Python 来自 `python-3.12.15-ohos-aarch64` 专用运行时，标准库扩展带有 `aarch64-linux-ohos` 后缀。
- 缺失的 libz.so 由鸿蒙 SDK 交叉编译固定 zlib 源码补齐。
- 云端图像和视频请求使用 Python 标准库 urllib、ssl 和应用内 CA。
- site-packages 当前只有说明文件，尚未包含本节五类第三方依赖。

依据：[运行时审计](../../../DevEcoStudioProjects/HarmonyPythonCanvas/docs/runtime-audit.json)、[HNP 构建脚本](../../../DevEcoStudioProjects/HarmonyPythonCanvas/scripts/Prepare-Hnp.ps1)、[zlib 源码记录](../../../DevEcoStudioProjects/HarmonyPythonCanvas/runtime/zlib-source.json)、[图像请求实现](../../../DevEcoStudioProjects/HarmonyPythonCanvas/python/image_service.py)。

JiuwenSwarm 的依赖声明提供技术栈参考，但目前不足以据此确认各包实际制品来源、是否使用 Linux wheel，以及当前版本的完整设备验收结果。

### 3.7 本阶段获取和验证制品的顺序

1. 从当前锁定版本及实际依赖闭包出发，检索社区对应的鸿蒙制品与构建配方。
2. 对候选制品核对来源、许可证、版本、哈希、CPython ABI、ELF 架构、动态库和签名要求；记录适用的系统及运行时。
3. 在 OpenDirector 自有私有 HNP 中执行基础检查及业务所需的实际功能，核对导入位置和动态库加载路径。
4. 无匹配制品或验证失败时，复用已有配方为当前版本构建，保留补丁、构建日志和失败原因。
5. 固化通过验证的制品清单和哈希，离线集成到安装包，并从干净安装复验。

终端、自签名开发环境和应用内私有 HNP 的加载要求分别验证，不将终端导入成功推广为应用分发已通过。第一步的依赖来源选择不改变后续功能范围，也不要求用户安装编译器或在设备上执行安装命令。

### 3.8 已确认的鸿蒙独立依赖锁

用户于 2026-11-23 确认：第一步采用满足当前依赖声明范围的社区版本，单独锁定并明确记录差异，保持桌面依赖不变；真机验证由用户执行。依据公开鸿蒙索引实际查询，采用如下版本：

| 包 | 桌面联合锁 | 鸿蒙基础验证锁 |
| --- | --- | --- |
| Pydantic | 2.14.4 | 2.14.3 |
| pydantic_core | 2.50.5 | 2.50.4 |
| rpds-py | 2026.9.1 | 2026.6.3 |
| regex | 2026.11.19 | 2026.11.15 |

Pillow 保持 12.3.0。该选择为已明确接受的平台依赖差异，不修改桌面联合锁，也不添加旧协议或旧工程兼容逻辑。28 个第三方包和 4 个自有包已准备为离线 wheel，清单、来源、哈希和传递依赖见[鸿蒙依赖清单](../../apps/harmony/dependencies/manifest.json)及[独立锁文件](../../apps/harmony/dependencies/requirements.lock.txt)。

原生 wheel 来自[鸿蒙社区 Python 索引](https://pypi.cnb.cool/OpenHarmonyPCDeveloper/pypi/-/packages/simple/)，纯 Python wheel 来自 PyPI。社区源说明见[Python 生态](https://ohpcd.atomgit.com/python)。制品已进行 SHA256、目标 ELF 和动态依赖静态检查，运行是否通过仍以用户设备结果为准；openJiuwen、tokenizers 和完整 Agent 环境保留在第三步准备与验收。

## 4 可直接复用的内容

“直接复用”指保留源码、协议或已固定目标平台资源，不代表当前 Linux 环境和二进制包可以直接迁入。所有运行行为仍以鸿蒙验收为准。

| 来源与位置 | 可保留内容 | 条件与边界 |
| --- | --- | --- |
| HarmonyPythonCanvas 的运行时载荷 | 已固定的 CPython、标准库及配套扩展 | 核对原始制品和载荷，补齐本应用依赖 |
| HarmonyPythonCanvas 的证书资源 | 固定 CA 证书及许可文件 | 资源可复用，客户端加载位置按 OpenDirector 配置 |
| HarmonyPythonCanvas 的 `scripts/zip.cjs` | 通用 ZIP 处理辅助逻辑 | 核对许可、调用条件与打包结果 |
| OpenDirector 的 `packages/contracts` | JSON Schema、定义、示例、数据校验与协议源码 | 必须打包资源目录，保持现有公共契约 |
| OpenDirector 的平台无关业务代码 | 数据结构、命令定义、业务规则及序列化逻辑 | 后续阶段逐步装配，不因迁移改变业务语义 |
| OpenDirector 的 `apps/web` | React、TypeScript、样式和前端业务代码 | 保留当前技术栈；完整加载和交互在第五步验收 |
| 第三方纯 Python 包 | 源码或匹配的通用 wheel | 检查完整传递依赖、Python 版本及资源加载 |

contracts 的依赖链中包含带原生扩展的 `rpds-py`，因此契约源码可保留不等于整个契约依赖栈均为纯 Python。

本阶段不复制演示工程的图像、视频业务服务替换 OpenDirector 模型适配器。后续真实生成继续使用 OpenDirector 当前配置的默认模型，参考工程的火山引擎成功记录仅作为平台能力依据。

## 5 需要适配和新增的代码

以下参考路径均相对于 HarmonyPythonCanvas；OpenDirector 自有路径单独注明。

| 位置 | 调整方案 |
| --- | --- |
| `AppScope/app.json5`、`entry/src/main/module.json5` 及构建配置 | 替换应用身份、资源、包名、版本和签名配置，保留目标设备与平台基线 |
| `runtime/hnp.json` | 改为 OpenDirector HNP 身份，统一安装包、启动路径和版本引用 |
| `scripts/prepare-runtime.cjs` | 保留载荷和证书校验逻辑；替换演示脚本列表及暂存目录，加入 OpenDirector 包、基础依赖和诊断入口 |
| `scripts/Prepare-Hnp.ps1` | 调整工程名、输入输出及工具定位；接入依赖制品，固定工具链和构建记录 |
| `scripts/inject-hnp.cjs`、`entry/hvigorfile.ts` | 保留 HNP 打包、注入、签名阶段和签后内容核对，替换包名、版本及内容要求 |
| `native/zlib/CMakeLists.txt` 及固定源码 | 复用交叉编译方法和源码，按本工程工具链构建目标制品并记录身份 |
| `entry/src/main/cpp/probe_runner.cpp` | 复用底层进程执行；修改运行时定位、搜索路径和固定诊断入口 |
| `entry/src/main/cpp/napi_init.cpp` 及原生构建声明 | 调整接口、库名与结果协议，提供有界的诊断调用，保持错误、取消和退出可核对 |
| `entry/src/main/ets/services/PythonBridge.ets` 与页面 | 参考桥接方法，新增 OpenDirector 诊断服务与最小页面，避免整份复制模型业务字段和演示 UI |
| OpenDirector 新增脚本、清单和报告 | 建立基础运行诊断、依赖锁定、载荷与许可清单、构建说明和真机验收记录 |

### 5.1 Python 搜索路径必须显式确定

参考工程以 `-s -S -B -u` 启动 Python，当前显式路径主要覆盖标准库。仅把依赖复制到 `site-packages` 不能保证可导入。

本阶段确定应用自有模块和第三方依赖目录，通过受控启动环境显式加载；固定解释器、诊断脚本和工作目录，避免依赖用户 Python 环境或对网页开放任意脚本执行能力。诊断结果应记录实际导入位置，核实加载的是随包分发的依赖。

### 5.2 基础诊断与正式宿主装配分开

OpenDirector 当前 [bootstrap.py](../../apps/local/src/opendirector_local/bootstrap.py) 限定 Linux，并装配完整工程存储、进程、媒体及 Agent 能力；[现有命令入口](../../apps/local/src/opendirector_local/__main__.py) 的 `--check` 也会先执行完整装配。

本步新增独立基础诊断入口，不直接放开 Linux 判断来冒充鸿蒙支持。第二步再新增鸿蒙路径和平台装配器，接入正式存储、通信、生命周期和常驻宿主。保留现有 [ApplicationPathProvider 接口](../../packages/connection/src/opendirector_connection/paths.py) 和 Linux 实现，鸿蒙路径由应用沙箱上下文明确提供。

参考工程的一次请求启动一个 Python 进程可用于有限时长的基础诊断；正式 OpenDirector 宿主仍按第二步设计为常驻服务，不照搬短 RPC 作为所有业务命令的执行方式。诊断桥接的消息大小限制也不作为后续 Agent 上下文预算。

## 6 实施顺序与分段验收

| 阶段 | 工作 | 通过后进入下一阶段的条件 |
| --- | --- | --- |
| 1A 最小应用工程 | 建立独立 OpenDirector 工程，完成构建、签名、安装及最小页面 | 真机可安装启动，应用身份和目标配置正确 |
| 1B 固定 Python 载荷 | 接入 HNP、Python、证书及受控启动桥接 | 核对版本、架构、动态库和路径；执行、超时、取消和退出结果可核对 |
| 1C 基础依赖逐组验证 | 优先审计匹配的社区制品，缺失时复用配方构建；按契约、网络、HTTP 服务、图像与文本顺序加入依赖 | 每组在本应用环境中的实际行为通过；原生扩展失败可单独定位 |
| 1D 固化制品与复验 | 完成依赖清单、哈希、许可、构建说明与报告 | 从干净安装重新验证，安装后的运行不依赖开发机环境 |

每段保留实际结果。未通过时先定位并修复本段问题，不将后续步骤标记为已验收。纯源码检查、宿主机测试与鸿蒙设备验证分别记录，参考工程的既有成功不计为 OpenDirector 新增依赖的设备验收。

## 7 最终验收清单

本轮按固定平台、离线依赖、真实功能和复验结果验收，依据见实施记录第 8 节。用户明确暂不统计启动耗时；已有内存观测按原口径保留，不要求先补齐整套性能统计才能进入第二步。

- [x] 使用固定工具链完成构建、签名和用户安装验证；HNP 声明及嵌入内容与预期一致。
- [x] 独立应用可安装启动，自带 Python 和依赖；真机解释器及模块路径指向本应用私有 HNP。
- [x] 解释器、架构、证书及所测模块加载符合基线，32 个锁定分发包版本匹配。
- [x] 社区制品来源、版本、许可信息和哈希已记录；重点原生扩展在私有 HNP 中执行实际功能。
- [x] SQLite 临时数据库完成提交、回滚、关闭和重新打开；文件锁验证实际冲突。
- [x] 临时目录完成基本写入、原子替换和文件／目录同步。
- [x] asyncio、线程和子进程检查通过，停止后重跑及关闭重开复验通过；进程回收和输出边界有宿主机回归证据。
- [x] httpx 使用应用内 CA 完成公开 HTTPS 请求，且拒绝本机不可信证书。
- [x] 最小 FastAPI／uvicorn 回环服务完成实际请求、SSE 及正常关闭。
- [x] 随包契约资源可加载，合法／非法输入和规范化结果符合规则。
- [x] Pillow 完成 PNG／JPEG 编解码，`regex` 完成中文与 Unicode 文本检查。
- [x] 已归档构建制品身份、依赖、运行时信息、完整用户真机输出及复验确认；未提供的系统完整版本和执行时间戳不补造。
- [x] 记录安装包体积与主进程 76.81 MB 的 Profiler 显示值；启动耗时暂不统计，完整内存及性能基线后续补测。
- [x] 改动限于独立鸿蒙工程、准备脚本及文档；现有 Linux 业务实现未修改，适用宿主机检查已通过。

第一步本轮验收已通过，可以按[第二步方案](harmonyos-pc-step-02-host-storage-communication.md)推进正式 OpenDirector 常驻宿主、工程存储和公共命令接入。完整工作台和完整创作流程分别按后续阶段独立验收。

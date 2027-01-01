# Pika 配音驱动整场表演（实验功能）

[English](README.md)

复用已安装并通过校验的 Pika H3 八步运行库，不安装依赖、不下载权重、不调用 TTS。流程为：原视频条件编码 → 编码已确认配音 → 用 `frozen_audio_latents` 执行八步视频采样 → 解码视频 → 混入原始解码配音。原视频声音不参与条件编码；每一步检查冻结音频未变。

说话人物、表情、动作和旁人反应依靠提示词与视频参考控制，**不是人物追踪蒙版，也不保证口型、人物形象或情绪准确**。已有一段 124 帧的 GPU 实测成片经用户验收，更多情绪范围与人物组合仍未验证。生成结果保存为新候选，原片保留。输出音频经过重采样及封装编码，不能要求文件字节一致。

## 有卡实测入口

得到实测授权后，在现有 Linux Pika 独立环境运行：

网关需要 FastAPI、python-multipart、Uvicorn 和 httpx。启动前先检查可用性；网关不会自动安装依赖或修复模型运行库。若这些依赖在现有 vLLM-Omni 环境中，可用该环境的 Python 启动网关，并传入 `--worker-python "$PIKA_PYTHON"`。只有子进程加载已验证的 Pika 运行库，离线标志与线程数也仅作用于模型子进程。

```bash
OD_CHECKOUT=/absolute/path/to/OpenDirector
PIKA_INSTALL=/absolute/path/to/qualified-pika-installation
GATEWAY_PYTHON=/absolute/path/to/existing-gateway-env/bin/python
PIKA_PYTHON=/absolute/path/to/existing-pika-env/bin/python

"$GATEWAY_PYTHON" "$OD_CHECKOUT/tools/pika-performance/server.py" \
  --entry "$PIKA_INSTALL/road-a68-turbo.py" \
  --runtime-src "$PIKA_INSTALL/runtime/src" \
  --worker-python "$PIKA_PYTHON" \
  --jobs "$OD_CHECKOUT/.opendirector/pika-performance-jobs" --port 8094
```

按实际安装位置填写四个路径，并核对入口文件名和运行库导入目录。运行库路径仅通过 worker 子进程的 PYTHONPATH 传入，不修改 sys.path。已有进程监督器通过父进程管道停止 worker 进程组，并持有继承的目录锁；旧 worker 清理完成前，新网关拒绝启动。正常停机也会取消并等待子进程。创建中断的目录保留为失败回执；无法确认原输入指纹的请求返回 409，禁止自动重新生成。提示词上限为 60,000 字符，覆盖共享视频提示词 52,000 字符和全部演绎字段及固定说明。

服务只绑定本机回环地址。远端通过 SSH 隧道访问，不要直接公开无认证的 GPU 服务。每个任务目录只允许一个网关进程，一次执行一个任务，最多四个排队/执行任务。同一任务编号重复提交返回已有记录；输入不同返回 409；失败或重启中断后保留记录，不自动重新生成。

OpenDirector 中配置自托管视频服务：地址 `http://127.0.0.1:8094/v1`、协议 `vllm_omni`、适配器 `fasth3`、模型 `pika8-frozen-audio`，在自定义视频能力中明确启用 Pika 锁配音接口。普通 FastH3/Pika 音频参考不代表支持此功能。输出为 480P/832×480、八步。关联一个原视频和一段已确认配音，选择固定素材，填写说话人物、旁人倾听反应及整场表演要求。页面与 Agent 共用项目命令和校验。

首版支持 4—15 秒，原片与配音时长差不超过 50 毫秒，原片需符合现有 H3 帧数网格。参考视频沿用已验证的裁切适配；原片比例不同时需核对构图。条件音频可在允许的网格误差内填充或裁切，输出仍使用原始解码配音。任务实际时长取自原片，不使用通用时长预设。服务不支持、素材丢失或变化、时长不匹配均明确拒绝。

已验证运行库采用 24fps、`17n+5` 帧，例如 124 帧约 5.167 秒。共享提交校验会在创建任务或调用提供方之前拒绝不兼容时长。已接受任务固定 `numFrames` 和 `fps`，网关将帧数传给运行器，与已安装运行库再次核对。

## 已观察到的 GPU 样例

已在 RTX PRO 6000 Blackwell Workstation Edition 上完成一次真实 OpenDirector 页面 → HTTP 网关 → GPU worker → 工程结果测试，复用同一原片与已确认配音。报告：124 帧、八步、含加载耗时 154.410 秒，峰值分配显存 67.287 GiB、峰值预留 70.574 GiB。冻结音频检查、完整解码、页面播放与保存重开通过。按 16 kHz 单声道解码，已确认的 WAV 和按播放时间线裁齐的 MP4 均为 82,667 个样本。解码完整 AAC 帧时（FFmpeg `-flags2 +skip_manual`，先在 32 kHz 下移除开头 1,024 个预填充样本，再降采样），共得到 82,944 个样本，其中包含末尾 277 个填充样本。前 82,667 个共同样本的相关系数为 0.99993。工程只有一个成功任务和一个结果。播放流程录像未调用 TTS，也未再次推理。这是单一样例，不是速度对比，也未验证任意情绪和多人组合。早期页面模拟用例单独标注。

输入 SHA-256：视频 `eae933bd9477e7a3371f1bba487a17ea8e23dcbd207fa03bb879d6c263f6c3ff`；配音 `ee2a44a465574301d17f7986e538a50c0c3fe9a373f191e8965e767083787335`。报告中的 `audioGridAdjustmentSamples=-1` 仅涉及条件编码，输出使用原始解码波形。原始素材、报告和预览作为 PR 补充证据，不随代码打包模型权重。

## 无卡验证

```bash
PYTHONPATH=packages/core/src:apps/api/src .venv/bin/python -m pytest tests/python/creation/test_audio_performance.py -q
node --test tests/web/creation/audioPerformance.test.ts
```

以上使用 HTTP 替身、合成静音素材及 NumPy 张量替身，检查专用 `frozen_audio` 字段、任务设置冻结、重复请求、失败处理、保存重开与并发冲突选择，不加载权重，不能证明真实 GPU 数值或画面效果。

页面验收服务：`tests/browser/audio_performance_server.py --port 8051`，模型 HTTP 全部模拟。携带本地应用请求头调用 `/api/audio-performance-test-seed` 可创建独立样例项目。前端运行 `OPENDIRECTOR_API_URL=http://127.0.0.1:8051 npm run dev -- --port 5201`。模拟结果仅为绿色占位视频，不是真实人物演绎。

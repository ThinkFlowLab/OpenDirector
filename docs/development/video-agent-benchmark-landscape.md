# 视频生成 Agent Benchmark 版图

调研时间 2026-11-29。**仅供选型与自建决策**，不含实现状态。

---

## 1. 两个物种，不能混

| | 模型榜 | Agent 榜 |
| --- | --- | --- |
| 测什么 | 一次调用的产物 | 多步交付的成片 |
| 判定 | 打分（Elo / MOS） | 达标（resolution rate） |
| 代表 | VBench、Artificial Analysis | Timeline-Bench、StudioBench |

**两者几乎不相关**：Timeline-Bench 里 96.3% 过格式、78.4% 过 brief 明写要求，**只有 15.9% 过质量线**。用 VBench 分数论证 Agent 能力是跨物种推断。

---

## 2. 四轴定位

- **A 控制层级**（2609.06758）：L0 固定管线 → L1 调输入 → L2 选操作 → **L3 观察中间产物并改后续** → L4 跨任务积累经验。多数「视频 Agent」停在 L2。
- **B 流水线**：脚本 → 分镜 → 关键帧/参考 → 镜头视频 → 音频 → 剪辑 → 交付
- **C 方法学**：自动指标 → VLM judge → 逐样本 checklist → agentic judge → 可执行测试 → 专家校准门槛
- **D 成本**：$/分钟、首抽率、重试、人工介入

---

## 3. 学术侧（按层）

**L0 生成质量**（已饱和）：VBench/VBench-2.0、T2V-CompBench、Video-Bench、AVGen-Bench、VTR-Bench、OmniVBench、Physics-IQ

**多镜/电影语言**（最活跃）：
- **MSBench** 脚本可控多镜头，14 系统，ρ=0.87；画质区分度小、多镜头控制区分度大
- **FilmBench** 北电共建，3 轴 12 构件 35 子指标，ρ=0.95
- **CutCraft** 唯一专测剪辑技法（J/L-cut），结论：连贯性 ≠ 技法执行
- **PersonaShot** 人物状态重置、情感突变
- **ProxyGenBench** 3D blockout 引导；代理更细 ≠ 补全更好

**端到端 Agent 榜**（直接对标）：
- **StudioBench** 160 任务/33 工具，评成片 + 重建 workflow 图。**工具调用多 ≠ 质量高**，瓶颈是「检查—选择—修改」闭环
- **Timeline-Bench** 56 任务，**四层阶梯**（格式→守卫→must-haves→质量门槛），2,582 次剪辑师盲判校准，留一法误差 3.0 点
- **VAHBench** 48 配置；**质量分高 ≠ 交付完整**（缺集/重复/静态填充）
- **DramaChain** 63 叶子维度全链路，agentic judge PLCC 0.918
- **DRAFT-Bench** 执行 / 需求合规 / 专业验收三分；结构满分≠验收通过

**编辑/时间线**：OmniEdit-Bench、CoVEBench、Goku、AVENUE、AVE-Compass、MEDit-Bench（**LLM judge 有严重位置偏差**）、Code2Video-Compass

**Judge 校准**：**AGC-Bench** 的 Judge Response Theory 对裁判宽松/严苛做心理测量学校准——比只报 Spearman 严格一级

**过程可解释性**：**ATP-Bench** 的 MAM 评工具调用精度与**漏用机会**，无需 ground truth

**成本**：**VidRouteBench** 16 arms/121× 成本跨度，per-prompt 专精可预测（oracle gap 0.642）

---

## 4. 工业侧

| 榜 | 方法 |
| --- | --- |
| **Artificial Analysis** | 6 个 board（3 带音频+3 静音），独立 Elo pool，锚定 Kling 3.0 Pro = 1000 |
| **LMArena / arena.ai** | T2V 89 万票/50 模型；**Video Edit Arena** 5.6 万票/12 模型 |
| **videomodels.ai** | 46 模型 × 同一批 64 prompt，8 维 rubric |

**分歧是结构性的**：AA 说 Wan 3.0 第一，Arena 说 Gemini Omni 1.2 Flash 第一，同模型两边差 5 名。自建榜必须公开锚点、样本量、CI。

---

## 5. 中文侧

**机构级（可引用）**：
- **晓天衡宇 SkyEval** 102.2 万局 Arena，8 内容 × 6 场景，**并列报成功率/首抽率/价格**
- **港大 AIEL** 12 模型，中文场景，唯一带安全维度；**发现加参考图反而变差**（Wan 2.6 −0.66）
- **火山引擎 MediaKit** 11 模块质检 API，输出秒级区间 + 证据帧，官方明说「可接入创作 Agent 形成闭环」
- **SuperCLUE / FlagEval** 中文原生模型榜，必须按期次引用（三代不可比）

**创作者级（不可作测量）**：B站/公众号/小红书横评——非盲、无 rubric、样本 5–6 条、带返利链接。唯一可靠产出是**失败模式清单**。

**要筛掉的错误**：VideoTemp-Bench 名称不存在（实为 VideoTemp-o3）；LongVideoBench 是「最大 1 小时」不是「平均 70 分钟」；OmniCompass 漏了 AV 轨 240/720；「SkyReels V4 在 AA 全球第二」是厂商自述，AA 有 6 个 board。

---

## 6. 五条结论

1. **重心从「生成质量」移到「可执行交付验证」**——只有打分没有门槛的榜测不出差异
2. **L3 质量闭环是唯一真瓶颈**，但**基础设施已就绪**（火山引擎已把它做成 API），缺的是 agent 会用并对反馈负责
3. **饱和 → 必须转逐样本 checklist + 可执行测试**；judge 本身必须被校准
4. **成本是一等指标**，且必须拆成 `模型 / harness / 工具 / 预算` 四项归因，否则「提升 X 分」无法解释
5. **中文 L0 榜已成熟，缺的是 L2+ agent 层**与中文特有失败模式（小字乱码、粤语口型、字幕排版）

---

## 7. 空白位（按纵×横矩阵）

| 格 | 现状 | 机会 |
| --- | --- | --- |
| **L4 × 视频创作** | 只有 CineForge/VOL-Agent 的方法，无榜 | ★★ |
| **L3 × 双语/本地化** | 有单点（VisualTalk、CultureVidBench），无体系 | ★★ |
| **L3 × 时间线编辑** | Timeline-Bench 是 CLI harness，无可编辑产物验收 | ★ |
| **L3 × 人机协作** | τ²-bench 的 dual-control 从未用于创作域 | ★ |

---

## 8. 若要自建

- **任务三层**：T1 单能力（回归）/ T2 多镜叙事 / T3 端到端
- **验证四层**：交付 → 内容守卫 → brief must-haves → **专家校准质量门槛**
- **指标**：任务解决率、**首抽率**、**单位可用素材总成本**、建议修订单数
- **负向指标**：静态填充率、素材重复率、幻觉引用率
- **防作弊**：held-out、任务版本化、单次一跑、grader 不可观测、receipt

详见 [评测集设计](video-agent-evaluation-set.md)。

---

## 9. 文献索引

**端到端 Agent**：2611.28902 StudioBench、2609.35143 Timeline-Bench、2611.20535 VAHBench、2609.00646 DramaChain、2611.08933 DRAFT-Bench
**多镜/技法**：2611.29417 MSBench、2607.24241 FilmBench、2609.08275 CutCraft、2608.16717 PersonaShot、2611.34457 ProxyGenBench
**方法学**：2609.06758 分层框架、2607.01152 AGC-Bench、2603.29902 ATP-Bench、2610.22466 Harness-Delta、2611.28099 VidRouteBench
**生成基础**：2503.21755 VBench-2.0、VBench++、T2V-CompBench、Video-Bench、AVGen-Bench、OmniVBench（2609.22069）、VComBench（2611.34680）
**编辑**：2608.05049 OmniEdit-Bench、2606.08415 CoVEBench、2609.04253 AVENUE、2607.24821 AVE-Compass、2607.25300 MEDit-Bench、2610.28416 Code2Video-Compass
**中文侧**：火山引擎 AI MediaKit、港大 AIEL、晓天衡宇 SkyEval、SuperCLUE/AIGVBench、FlagEval、imai.lol
**工业榜**：Artificial Analysis、arena.ai（含 Video Edit Arena）、videomodels.ai、peerBench、Labelbox

# MarketWorld 阶段性交付现状报告

**核查时间：2026-12-05 00:48 +08:00。** 本报告重新读取本地分支、GitHub PR/Actions、可用认证报告和当前代码；更早的同日快照不作为本报告的当前事实。

## 1. 硬件与执行边界

本机有 16 个逻辑处理器和 15.7 GiB 内存；检查时可用内存约 0.8 GiB。可以运行 100k 定点测试和短测试，不在本机启动百万级工作负载，规模认证使用 GitHub Windows/Linux runner。报告中的 RSS 和工作区是不同指标；工作区是 100ms 采样到的文件长度总和，不是硬限制或已分配磁盘块数。

## 2. 仓库、提交与 PR #6

- 本地及远端开发分支为 work/storage-next，远端最新提交为 d58d0d6adc584e6f7e1fe98c608518856fb041f9。提交 `743ae67` 修正报告布局、归档 100k 证据并收紧 batch/SDK 隐私边界；`d58d0d6` 降低高频资源 profiler 开销。
- origin/main 为 acad050ddfd65d9fbcec99abf5507799b5edf3ec；开发分支相对 main 为 ahead 915、behind 0。PR #6 仍 Open / Draft，base 是 work/timeline-layout-lab，head 为 work/storage-next。GitHub REST API 报告 557 commits、379 files、+136,763/-703；GitHub 的 mergeable=true 只说明当前 Git 快照可合并，不代表架构验收或范围合理。
- main 是 head 与 main 的共同祖先；当前开发线是线性堆叠在 timeline-layout-lab 上，不存在需要通过重写历史来“去重”的证据。风险在于 PR 跨越 555 个提交、多个架构和产品模块，且 base 本身比 main 多 358 个提交。
- 整合决策：不合并 main、不改 PR base、不重写远端历史。先完成可独立验收的阶段，再从 main 建立小型交付分支，明确承接需要的基础提交；PR #6 保留为开发线总览，分阶段提交的依赖与验证写入报告。

## 3. CI 当前状态

| 工作流/证据 | 最新可核实状态 | 结论 |
|---|---|---|
| quality，commit ed054af | [47362140446](https://github.com/111ignore6/marketworld/actions/runs/47362140446) 与 [47362151857](https://github.com/111ignore6/marketworld/actions/runs/47362151857) 均成功 | Linux/Windows 质量门通过。它们不认证百万负载。 |
| quality，commit 743ae67 | [47377481347](https://github.com/111ignore6/marketworld/actions/runs/47377481347) 与 [47377500908](https://github.com/111ignore6/marketworld/actions/runs/47377500908) 均成功 | 本轮已推送的报告、汇总、batch 环境和 SDK 修改通过 Linux/Windows 质量门。当前未提交的 profiler 采样改动不在这些 run 内。 |
| quality，commit d58d0d6 | [47379633747](https://github.com/111ignore6/marketworld/actions/runs/47379633747) queued | profiler 采样频率修复已推送；尚未得到 Windows/Linux CI 结论。 |
| zstd-lifecycle-screen，commit d58d0d6 | [47379633905](https://github.com/111ignore6/marketworld/actions/runs/47379633905) queued | 等待同一流程完成 100k、Zstd 3/5/9/19 生命周期对照；当前没有本次复测结果。 |
| online-storage-workload-screen，focused | [47362209824](https://github.com/111ignore6/marketworld/actions/runs/47362209824) 成功 | 只覆盖 100k long-ID/resting/Zstd5 的 V14/V16 配对和 lab-reservation-history-v1 检查点布局；跨平台汇总步骤按 focused 模式跳过。 |
| online-storage-workload-screen，完整矩阵 | 旧 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 已结束为 failure；修复版 [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 与 [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 的 run 状态仍 queued，已分别有 Linux/Windows workload job 运行，[47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628) pending | 旧 run 的 20 个矩阵 job 产出 80 份报告；最终汇总 job 因缺少 checkout/PYTHONPATH 无法导入 `marketworld`。当前严格汇总器本地接收 80/80 份并生成 40 格对照，但尚无修复版 workflow 汇总通过。修复版基于旧 profiler 采样策略，文件族和正确性数据可筛选，计时数据须在 d58d0d6 的 profiler 修正后重测。详见下方报告链接；不取消在途任务。 |
| 百万在线候选认证 | [47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017) 整体失败 | 基于旧提交 5ae2c8e；仅 matched，8 格中 4 格有报告、4 格失败/取消。不是当前格式或五类 workload 的认证。 |
| Zstd 生命周期筛选 | [47232303995](https://github.com/111ignore6/marketworld/actions/runs/47232303995) | 100k matched 样本的 Zstd 3/5/9/19 对照已完成；可用于压缩级别筛选，不是当前候选的百万级认证。 |

旧 run 的汇总失败不是峰值字段问题，而是 clean runner 未 checkout 源码且未设置 `PYTHONPATH`。在本地对其 80 份报告运行当前严格汇总器后，80/80 均被接受，形成 40 个完整 OS×ID×workload×codec 单元；V14 有 14/40 格、V16 有 24/40 格未达到 80% 缩减。严格汇总基于 [run 47305697705 的 80 份 workflow 报告](https://github.com/111ignore6/marketworld/actions/runs/47305697705)离线重算。可复核的汇总、阶段 profile 和压缩原始报告包保存在 [screen evidence README](online-storage-workload-screen-47305697705.md) 所链接的归档文件；归档含 80 份报告 SHA-256 清单，未发现 Windows 用户路径、常见令牌格式或密钥赋值。汇总器要求报告中的真实 `max_stage_peak_rss_bytes`；缺失、无效或报告不全都会失败，不会补默认值、跳过样本或伪造峰值。

## 4. 100k V14/V16 与检查点证据

### 当前 focused 重复实验

run 47357224899 与 47362209824 使用同一 100k long-ID/resting/Zstd5 输入、SQLite DELETE/FULL 和 V14/V16 两候选；在 Linux/Windows 交替候选顺序各测一次，共 4 份报告。输入 head 和 live state fingerprint 一致，候选源数据未修改，语义证据验证和独立恢复通过。

| 100k long-ID/resting/Zstd5 | 完整文件族 | 相对 V8 缩减 | 对 80% 门槛 |
|---|---:|---:|---|
| V8 基线 | 72,265,728 B | — | 基线 |
| V14 + lab-reservation-history-v1 | 13,778,944 B | 80.93% | 当前单格通过，余量约 674 KB |
| V16 默认检查点布局 | 26,181,632 B | 63.77% | 未通过 |

V14 的原始字节报告因检查点 marker/hash 有预期差异；语义证据、完整候选链和独立恢复的完整状态相符。不能把该项写成原始证据字节完全相等。V16 在该样本的原始及语义证据均相符。两者都是候选布局，未通过五类 workload 的完整认证，也没有生产升级。

跨平台、两轮测量的波动范围较大：V14 写入约 12.1–21.3 s、封存约 23.0–29.2 s、独立恢复约 11.0–14.5 s；V16 写入约 10.7–22.0 s、封存约 17.8–24.6 s、恢复约 9.3–13.4 s。P95/P99 也随 runner 和重复轮次明显变化，当前数据不足以建立稳定速度排名。采样工作区约 124–133 MB；V14 在线阶段 RSS 峰约 399–436 MB，V16 约 534–565 MB。该 100k 定点资源数据不能代替百万峰值。

此前完整 100k 屏幕对 40 个 workload/ID/codec/OS 单元重算后，V14 有 14/40 未达 80%，V16 有 24/40 未达 80%；其中 long-ID/resting 空间缺口最大。V14 八路 Locator 的一百万 matched 单格把 Locator 累计编码量从 V13 二叉合并约 8.82 倍降至约 3.49 倍，支持保留 fanout=8 候选，但不解决检查点与文件族空间不足。

### 检查点候选

- 字典检查点 100k long-ID/resting 文件族为 17,076,224 B，相对 V8 缩减 76.37%，比 80% 门槛多约 2.62 MB；其独立恢复中位时间约慢 4.5%，但 RSS 中位值约低 26.3%。仍不够晋升。
- lab-reservation-history-v1 当前单格越过 80%，依赖从检查点省略历史 seen_order_ids、再由已验证历史前缀重建。其恢复 profile 仍显示完整前缀状态回放；空间下降不等于快速恢复。
- 已有轮换、缺失/损坏基准和崩溃路径回归，但完整格式的跨平台、百万级、连续多检查点故障矩阵尚未通过。默认检查点格式保持不变。

## 5. 百万级失败与资源问题

run 47232304017 的 4 份有效 matched 证书里，V14/V16 在 short-ID 样本的文件族缩减约 83.0–86.9%；Ubuntu long-ID/Zstd19 为约 81.36%/80.08%。但该 long-ID 单元的认证工作区约 1.189 GB，超过 1 GB 限制；另一个 Windows short-ID/Zstd5 报告记录 V8 源生成阶段 RSS 约 13.23 GB。它们必须作为真实资源问题呈报，不能归到错误的候选阶段，也不能用单项文件大小掩盖。其余 4/8 单元没有有效报告，且运行没有覆盖 resting/cancel/multi/mixed。因此当前没有百万 finalist 通过结论。

同一批原始报告显示，Windows short-ID/matched/Zstd5 与 Linux 对应单元具有相同的源 head、状态 fingerprint 和 V8 文件大小（328,589,312 B），但 V8 生成阶段工作时间为 1,728.4 s 对 582.5 s，进程峰值工作集为 13,225,361,408 B 对 2,136,535,040 B。两边 `sqlite_commit_sync` 都计到 1,000,007 次；Windows 记录约 2,009,253 次 RSS 采样，Linux 约 2,003,694 次。源码审计确认，旧 `StageProfiler.measure` 在每个短事务 context 的进入和退出同步读取一次 RSS；Windows 每次还重复解析 ctypes 结构并获取 Win32 API 函数。它造成了可量化的测量器开销，可能放大 Windows wall/CPU 时间。高 RSS 由真实 OS 工作集计数器记录，当前不能归咎于采样器或宣布已修复。

工作树中已改为每个阶段首次采样、后台按 100 ms 周期采样、长于采样间隔的调用结束时补采，并缓存 Windows RSS API。1000 次短 stage context 的回归测试确认 RSS 查询只调用 1 次；相关测试 75 项通过，Ruff 和 Mypy 通过。该修改尚未进入 CI，也没有新的一百万 Windows 重测；等 CI 后先用小型同机对照测量采样开销，再重新跑原 Windows/Linux matched 单元，检查 RSS 是否仍达到 13 GB。旧报告原样保留，不能以新采样策略覆盖。

当前百万认证 workflow 一次只收一个 workload 参数；要覆盖五类 workload 需要五组受同一成功 100k screen commit/run 约束的矩阵，并且每组都要保留短/长 ID、Windows/Linux、候选、压缩级别、完整恢复和资源报告。运行成本和 runner 队列需要在完整 100k 结果出来后再安排，避免重复堆积超时任务。

## 6. 恢复瓶颈和架构状态

100k V14 focused profile 的独立恢复约 13.1–14.5 s；profile 中 state_replay 约 14.1–15.2 s，hash_verification 约 5.3–5.7 s，integrity_check 约 0.008–0.017 s。阶段计时调用可能嵌套，不能相加。证据支持将优化重点放在可信前缀认证、历史 journal/状态回放和对象物化，SQLite integrity_check 不是主要瓶颈。认证检查点、外部 HMAC/MMR 锚定、历史完整审计与独立恢复机制都必须保留。

V8 是兼容、正确性与性能参考基线；V10 是 work/storage-next 上常规 CLI/HTTP 入口。V10/V14/V16 的发布与迁移认证未完成。SQLite 仍是权威事务存储；候选压缩或影子格式不得隐式双写、迁移或删证据。

## 7. Benchmark 产品进度

- 已有确定性整数时钟、种子随机流、多标的订单簿、账本、检查点和重放；具备 HTTP/JSONL 参赛协议、私有订单/成交查询、合成场景与窗口执行。
- 已提交的 HTTP Python 参考 SDK 为 fddced6；它使用标准库、保留幂等键，不把密钥放入异常信息。
- 当前未提交的 batch 环境改动让参赛子进程只接收最小启动变量；转发 entrant 自有 API key 时必须声明安全的 environment_revision，并将它纳入计划指纹，禁止把密钥明文写入计划或报告。这个标签由操作者维护，未更新标签时 runner 无法识别密钥轮换或配置变化。SDK 也已拒绝 HTTP 重定向，避免转发 Bearer token。文件/网络隔离、资源配额和进程树控制仍未实现，不能把子进程当 sandbox。
- 批量实验已有独立目录、种子、失败记录和 per-trial 恢复；中断中的单个任意 Agent 进程不支持原位续跑。需要强化产物来源、运行配置、资源上限和完成态校验。
- 多维风险/收益指标已有基础实现；正式标定场景库、排行榜防泄漏策略、30 天模拟压到约 1 小时的实测和下载即用 Demo 尚未完成。

## 8. 阶段验收与下一步

**阶段 A：未完成。** 旧完整 100k 的 80 份源报告已严格重算、逐格列出并归档，但原 workflow 的 compare job 失败；三个修复版 workflow 在 2026-12-05 00:24 UTC 仍 queued/pending。当前修复后的 report schema 和跨平台归并仍需一次真实 CI 运行。之后再按相同数据/durability 完成 short/long ID 与五类 workload 的百万矩阵。

**阶段 B：未完成。** 围绕历史哈希、状态重放和对象创建做对照；完成检查点连续轮换、基准丢失/损坏、进程异常退出、原子发布和最终独立恢复。达到完整生命周期门槛前，候选不晋升。

**阶段 C：正在推进，尚未交付完整 Benchmark。** 已有参赛协议和 HTTP SDK；先完成稳定接口、隔离执行和可复现实验，再建立经过校准的场景集、评分报告和榜单。不得以 UI 代替后端验收。

已推送提交 `743ae67` 修正 V14/V16 检查点布局报告、归档严格重算的 100k 证据并收紧 batch/SDK 隐私边界；相关测试 72 项、Ruff 全仓、Mypy 155 个源文件通过，GitHub quality 的 Linux/Windows 两个 run 均成功。提交 `d58d0d6` 改进 profiler 采样，相关测试 75 项、Ruff 和 Mypy 通过；它的 GitHub quality 仍排队。完整 Pytest 和百万级复测都未在资源受限的本机运行。

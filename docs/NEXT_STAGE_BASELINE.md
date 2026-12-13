# MarketWorld 下一阶段基线审计

审计日期：2026-12-06（Asia/Shanghai）

## 本阶段性能运行基线与状态（2026-12-06）

本阶段 V14-layout 完整 100k 筛选使用代码/source SHA `ff9987eb5d62c19443acf3e3d80963b2045efb6a`，由 marker/workflow SHA `540f20fe6a2569883180c47ac7acabd778248c45` 触发，request ID 为 `V14-LAYOUT-FULL-100K-20261206-01`。Run [#47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234) 完成独立 V14-layout schema 的 20 配置筛选：`lab-reservation-history-v1` 有 40/40 平台/配置组达到相对 V8 文件族缩减 80%，default 有 26/40 达标。此筛选通过后，lab 可进入带 default 对照的百万 finalist 实验；这不是百万认证，也不代表正式格式晋级。

Run #18 是旧 V3 V14/V16 schema 的完整 100k screen，Run #47585452210 是此前三场景 focused 对照；两者都保留为独立历史证据。本次 Run #47594940234 是新的完整 V14-layout screen，不与 Run #18 的报告合并。其旧 V3 job 被跳过，百万路径也未运行；必须在百万实验中保留 default 对照并重新验证存储、正确性、RSS、workspace 和尾延迟。

`e4c057b` 增加了完整 push-screen 前置校验，focused `workflow_dispatch` 不能作为规模认证前置。`6d1ba8a` 为百万报告增加 all-worker-RSS gate，要求每个 worker stage 的 `peak_rss_bytes` 是正整数；这是报告完整性检查，不是 RSS 上限。1,000,000,000 B sampled-workspace gate 独立保留。

`journal_source_apply` 与 `journal_source_digest_verify` 只适用于 externalized journal 路径，分别记录 lazy source iteration/entry 校验/紧凑 journal 追加，以及摘要验收；内嵌 journal 的默认恢复不会产生这两个阶段。所有路径共用的 `journal_balance_reconcile` 和 `account_reservation_balance_reconcile` 记录账本余额与账户预约汇总核对；`live_order_reservation_reconcile` 记录预约与恢复后 resting order 字段及 live-order 索引的一致性检查。阶段时间和区间资源采样仍不等于整个 restore 的端到端归因，也不替代无 profiler/采样频率对照实验。

普通 quality CI [run 47532074933](https://github.com/111ignore6/marketworld/actions/runs/47532074933) 最终成功。Ubuntu job attempt 1 成功；Windows attempt 1 为 `918 passed, 46 skipped, 1 failed`，失败项是 `test_demo_core_result_is_reproducible_and_does_not_overwrite`。Windows attempt 2 [job](https://github.com/111ignore6/marketworld/actions/runs/47532074933/job/145714565671) 完整重跑成功：`919 passed, 46 skipped, 1 warning`，617.36 s；失败未复现，尚无根因结论。客户端包装隐藏 socket errno，且该测试在前一次 run 通过；目前只能记为疑似间歇、原因未知，不能写成已修复或断定端口冲突。attempt 2 的 Preview demo 为 `fills=53`、`agent_count=2`、`receipts=212`、`recovery_verified=true`，artifact guard 检查 manifest 与 `market.sqlite3` 成功。该 demo 使用两个独立 HTTP 客户端运行 deterministic local reference 流程，不代表隔离参赛沙箱或公平性认证。

代码 SHA `05ad03c` 的质量 CI [#47584381226](https://github.com/111ignore6/marketworld/actions/runs/47584381226) 在 Windows 与 Ubuntu 全部成功；本次 full V14-layout run 使用后续源码 SHA `ff9987e`，报告完整性与摘要 hash 已独立核验。当前仍没有百万认证。质量 CI 与 100k筛选都不能替代百万验收。`6d1ba8a` 未修改旧汇总 schema，只新增百万报告要求每个 worker stage 提供正整数 `peak_rss_bytes` 的完整性门槛。旧汇总有两次不同失败：[run 47232879933](https://github.com/111ignore6/marketworld/actions/runs/47232879933)，SHA `5ae2c8e`，因 `peak_rss_bytes` 与报告实际字段/schema 不匹配而失败；[run 47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705)，SHA `7d8bab7`，因 clean runner 未 checkout 源码且未设置 `PYTHONPATH` 而使汇总 job 无法导入 `marketworld`。`marketworld-state-audit-2026-12-04.md` 的 13:14 UTC 记录是第二个 run 仍在运行时的中间快照；`marketworld-phase-audit-2026-12-04.md` 后续记录了该 run 的最终失败。

目标仓库：[`111ignore6/marketworld`](https://github.com/111ignore6/marketworld)
本报告用途：为 Backend Preview 交付复核、统计性能观测和定向存储优化建立可追溯基线。报告记录的是审计时的代码、工作流与实验产物，不构成存储格式晋级或生产认证。

## 摘要

1. GitHub 上的 `work/backend-preview` 以 `work/storage-next` 为基础，多 7 个提交；Storage Next 比远端 `main` 多 917 个提交。PR #6 仍是开放草稿，559 个提交、379 个文件，目标分支是 `work/timeline-layout-lab`。本阶段不合并 PR #6，也不改 `main`。
2. 指定本地目录 `D:\aiuser\DeepSeekharness\benchmark\MarketWorld` 是另一份无法映射到 GitHub 历史的脏工作区：当前 `main` 为 `200c3b4`，有 14 个已修改文件和大量未跟踪实现、报告及测试；未配置 remote，本地 HEAD 和父提交均不在 GitHub。它已原样保留，不能把其中内容当成远端分支提交，也不能覆盖或整体移植。
3. Backend Preview 已扩展为受信任本机使用的单 run 浏览器切片：可创建/启动 run、读取当前状态与结果并恢复 session。质量工作流 #475320 在 SHA `1c424df` 的 Windows/Linux 检查通过；后续代码树 `2cb2fbf` 的 Run #18 通过完整 100k screen，但这不替代其 SHA 的完整 quality CI。该 Preview 仍不是多实验控制面或正式参赛环境。
4. V3 schema 的 Run #18（SHA `c64f3b9f`）与 Run #14（SHA `874067fa`）作为历史 V14/V16 full-screen 基线保留。Run #18 的 80 份原始报告覆盖 40 个 OS×ID×workload×codec 组、每组两次重复；V14 8-way 有 26/40 组达到相对 V8 文件族缩减 80%，V16 runless-row 有 16/40，合计 42/80。新的 Run #47594940234 是独立 V14-layout schema 的完整 100k screen：lab 为 40/40，default 为 26/40 达到 80%；其结果和 Run #18 不混合。此前 Run #47585452210 的三格 focused 对照也作为独立历史数据保留。各轮每格两次重复，不足以估计稳定运行间波动或认证尾部性能。
5. 早期 run #17 在 `ed054af9` 上调度了 20 个 Ubuntu/Windows 矩阵 job，但其中 18 个因矩阵条件跳过测试和基准步骤；只有 Linux、Windows 的 long-ID/resting 专项实际运行，并产生检查点归因摘要。该实验中 V14 的 `lab-reservation-history-v1` 检查点候选把文件族压到 13,778,944 B（比 V8 少 80.93%）。该旧数据不与后续 run 混算；V14 的候选 head hash 与 V8 不同，但语义比较和候选独立恢复通过，仍不足以晋级格式。
6. 第一优先级应从 Locator 转向检查点恢复与真实资源归因。本阶段已实现离线统计报告 CLI 与资源增长模型 CLI，并对 #14 做了旧 SHA 的回算。既有本地 10k actions / 5k fills V14-long/matched/Zstd 5 基线有三轮相同 source hash，语义与原始证据校验均通过；V14 文件族减少 80.06%，独立恢复中位数 1.391 s。该结果是旧 SHA 的单一 Windows 配置；Run #47594940234 提供新的完整 100k V14-layout screen。该结论使 lab 进入带 default 对照的百万 finalist 实验阶段，但正式格式与百万验收仍未完成。
7. `online-storage-workload-screen.yml` 不在默认分支 `main`，且 `main` 没有该工作流文件，因此默认分支仍无 `workflow_dispatch` 入口；`work/next-stage-observatory` 的 push 路由已完成 Run #18 V3 历史 screen、Run #47585452210 focused 对照和 Run #47594940234 完整 V14-layout screen。无需为这些验证修改 `main` 或合并 PR #6。
8. 对 V10 的 100k long-ID `run_slot` 副本，文件较原 V10 小 11.87%，但相对 V8 的总减量仅 79.28%，还差 484,967 B 才达到 80% 门槛；该布局也未通过在线全生命周期认证，不能记作存储目标已达成。

## 证据口径

| 等级 | 本报告中的证据 | 可支持的结论 |
|---|---|---|
| A：远端状态 | GitHub branches、PR、Actions REST 返回 | 分支 SHA、PR 状态、工作流结论和时间 |
| B：自动化实验产物 | CI artifact 内 JSON，包含 `code_commit`、workload、durability 和测量语义 | 该 SHA、该负载、该环境下的实验观察 |
| C：代码/文档审查 | 远端分支源码、README、API 和架构文档 | 已实现的行为与已声明限制；单独不证明实际运行 |
| D：未提交本地内容 | `D:\aiuser\DeepSeekharness\benchmark\MarketWorld` 的工作区差异 | 只说明存在未提交工作；不能代表 GitHub 当前代码或已通过测试 |

本轮没有在低可用内存的 Windows 主机运行 100k/百万级基准或完整测试套件。另进行了三轮受控的 10k actions / 5k fills 本地筛选，原始 profile 存于 `artifacts/performance/recovery-row-projection/`；这是单一 Windows 配置，不等同于跨平台或大规模认证。性能结果均保留对应代码基线、输入哈希和测量口径；没有把不同提交、数据规模或检查点布局的数值合并为同一个认证结论。

## 代码版本与分支关系

| 位置 | 审计基线 | 与其它分支的关系 | 状态 |
|---|---|---|---|
| GitHub `main` | `acad050ddfd65d9fbcec99abf5507799b5edf3ec` | Storage Next 的祖先 | 远端稳定基线；本阶段不修改 |
| GitHub `work/storage-next` | `c2c383bb41b2d9b6cee244936c131b3f99af8267` | 比远端 `main` ahead 917 / behind 0 | 当前存储开发线；PR #6 仍开放 |
| GitHub `work/backend-preview` | `38560066e0cf46d3c8d0961abe7e5b6c10a93076` | 比 `work/storage-next` ahead 7 / behind 0 | Preview 基于 Storage Next 的交付分支 |
| GitHub `work/next-stage-observatory` | 最新 V14-layout benchmark marker SHA `540f20fe6a2569883180c47ac7acabd778248c45`；来源代码 SHA `ff9987eb5d62c19443acf3e3d80963b2045efb6a` | 独立 V14-layout screen schema；V3 V14/V16 Run #18 保留为历史基线 | Run #47594940234 完成 40 个 OS/config 组；lab 40/40、default 26/40 达到 80%；百万认证未运行 |
| 指定本地 `MarketWorld` | `200c3b44e17d51517536ce579458b702bb29b36d` | GitHub API 查不到本地 HEAD 或父提交；没有 remote | 有用户未提交修改，原样保留，禁止盲目提交或移植 |

PR [#6](https://github.com/111ignore6/marketworld/pull/6) 是 draft/open，head=`work/storage-next`，base=`work/timeline-layout-lab`（`89a63bd`），559 commits / 379 changed files。它不是直接指向 `main` 的普通小型功能 PR。不得为缩小改动而盲目 cherry-pick，也不得未经授权合并。

**本阶段整合决策：** 新工作在独立克隆 `MarketWorld-next-stage` 上，从远端 `work/backend-preview` 的 `38560066` 创建并推送 `work/next-stage-observatory`。这样保留已集成的 Storage Next 依赖、绕开脏本地 `main`，也不改变 PR #6 或远端 `main`。本地未提交项目需另行完成来源比对后再决定是否吸收。

## 本阶段实现与本机验证

- 新增 `marketworld-observatory`：读取 workload-screen v3 JSON/ZIP，验证 source/workflow 元数据、来源 hash、耐久声明和 repeat 配对，再输出分层描述统计、配对 bootstrap 区间与 P99 样本不足警告。
- 新增 `marketworld-resource-growth`：读取独立的 `marketworld-resource-observations-v1`，输出 OLS/指定 hinge 的探索性估计和残差诊断；数值精度下的零残差会把区间标为不可估，不报告虚假的零宽置信区间。工具不执行百万级外推。
- 恢复热路径只减少事件字段重复投影和空成交临时列表；完整 hash 验证路径不变。当前仅有语义回归测试，尚无同 SHA 性能 A/B，不能声称恢复已提速。
- 新增可信本地单 run 浏览器 Preview：`marketworld preview --output <目录>` 可创建并启动本地 run、读取当前状态/结果、恢复同一 run session；复用 V10 SQLite 网关。服务绑定 loopback，采用一次性 bootstrap capability、HttpOnly/SameSite Strict session cookie、CSRF 与 Host/Origin 校验、JSON body 上限、无访问日志；token 仅持久化摘要；跨进程 operator/writer 锁使用稳定的 per-user 临时文件。该切片仍限定可信本机操作者，不能外露到 `0.0.0.0`。
- 本机定向测试：`tests/test_statistical_observatory.py`、`tests/test_observatory_report.py`、`tests/test_resource_growth.py`、`tests/test_hybrid_recovery.py` 共 **90 passed**；`python -m ruff check .` 和 `python -m mypy`（160 个 source files）通过，TOML、两个 CLI `--help` 通过。
- 根目录已跟踪的旧汇总 `docs/online-storage-workload-screen-2026-12-04.json` 对应 run `47285505453`、SHA `a7dbd4ce`，本机分析得到 40 格；它与本报告中单独分析的 run #14 `47354746628`、SHA `874067fa` 不是同一份数据，不能混用指标。
- 最新 CI #1157 已在推送后完成；本机没有重跑全套测试或大规模性能实验。本轮复核时 C 盘空闲约 24.7 GiB、D 盘约 81.6 GiB、可用物理内存约 1.31 GiB（总内存约 16 GiB）。`D:\Rust` 整棵目录约 665 MiB：其中 rustup、cargo 和可选 Python 工具约 651 MiB，下载缓存约 12 MiB、临时目录约 2 MiB；`D:\Rust\target` 为空，MarketWorld Rust 内核未在本机编译。工作树另有两份未跟踪性能实验数据，各约 40.6 MiB，以及未跟踪的 `uv.lock`；它们均未提交或删除。一次本地 Python Demo 尝试在生成最终报告前因资源余量不足而中断，观察到约 1.22 GiB Working Set（不是峰值 RSS），所以不计作成功 Demo。为控制磁盘和内存，后续如需编译 Rust，使用 `D:\Rust` 下的独立 target、单构建任务，并先复核可用内存；当前 Windows/Linux CI 的 Preview Demo 与独立恢复已经通过。

## 最近质量 CI 与专项工作流

最近 12 个相关质量工作流如下。失败和取消项保留在记录中，不以“最近有绿色 CI”替代完整状态：

| 运行 | 分支 / SHA | 结果 | 说明 |
|---|---|---|---|
| [#1157](https://github.com/111ignore6/marketworld/actions/runs/47525329526) | next-stage-observatory / `9e08c8f` | success | Ubuntu/Windows；各 910 passed、46 skipped、1 warning；Ruff、Mypy、wheel、安装后的本地 Preview Demo、212 receipts 与独立恢复检查通过 |
| [#1156](https://github.com/111ignore6/marketworld/actions/runs/47524472920) | next-stage-observatory / `ca50104` | failure | Linux 通过；Windows 因测试在 C: 与 D: 临时目录间计算相对路径失败；修正测试路径后由 #1157 重验通过 |
| [#1155](https://github.com/111ignore6/marketworld/actions/runs/47523934266) | next-stage-observatory / `4d4ddd5` | failure | Mypy 通过；双平台 pytest 各有 15 项失败，涉及确定性内部 token 与 OpenAPI 错误响应媒体类型；由 #1156/#1157 修正后重验 |
| [#1154](https://github.com/111ignore6/marketworld/actions/runs/47523598955) | next-stage-observatory / `a6c4118` | failure | 双平台 Mypy 暴露 Windows `msvcrt` 类型和 OpenAPI 响应映射类型问题；#1155 验证类型修正后通过 |
| [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926) | next-stage-observatory / `0f94260` | success | Ubuntu/Windows；各 853 passed、46 skipped、2 warnings；mypy、全量 pytest、wheel、Backend Preview Demo 与恢复产物检查通过 |
| [#475087](https://github.com/111ignore6/marketworld/actions/runs/47508783157) | next-stage-observatory / `e44a0ec` | failure | 双平台 mypy 发现 `_integer` 返回 Any；pytest 与 Demo 未运行。类型窄化后由 #475090 重验通过 |
| [#1150](https://github.com/111ignore6/marketworld/actions/runs/47432273770) | backend-preview / `3d3d147` | success | Ubuntu、Windows wheel/资源、Ruff、Mypy、全量 pytest、安装后的完整 Demo 与恢复产物检查 |
| [#1149](https://github.com/111ignore6/marketworld/actions/runs/47428705337) | backend-preview / `92218c2` | cancelled | 后续被更完整验证替代 |
| [#1148](https://github.com/111ignore6/marketworld/actions/runs/47381040292) | storage-next / `c2c383bb` | success | 质量工作流 |
| [#1147](https://github.com/111ignore6/marketworld/actions/runs/47381031029) | storage-next / `c2c383bb` | success | 质量工作流 |
| [#1146](https://github.com/111ignore6/marketworld/actions/runs/47380540642) | storage-next / `e7ae3141` | cancelled | Ubuntu Mypy 失败；Windows pytest 被取消 |
| [#1145](https://github.com/111ignore6/marketworld/actions/runs/47379649384) | storage-next / `d58d0d6a` | failure | Ubuntu Mypy 失败；Windows job 通过 |

专项工作流另行核对：

- [Storage workload screen #17](https://github.com/111ignore6/marketworld/actions/runs/47362209824)，提交 `ed054af9`：20 个 Ubuntu/Windows 矩阵 job 状态为 success，但 18 个因条件不满足跳过了测试、基准和 artifact 步骤；只有 Ubuntu 与 Windows 的 long-ID/resting 专项实际执行。该 artifact 不覆盖其余 18 个负载/ID 组合，也不构成完整多负载归因。
- [Storage workload screen #14](https://github.com/111ignore6/marketworld/actions/runs/47354746628)，提交 `874067fa`：完整 40 单元 V14/V16 矩阵成功，artifact 尚未过期；质量结论仅限该实验提交。
- [Backend Preview quality #1150](https://github.com/111ignore6/marketworld/actions/runs/47432273770)、早期 [quality #475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926) 与最新 [quality #1157](https://github.com/111ignore6/marketworld/actions/runs/47525329526) 证明各自代码 SHA 的 Preview 验收链通过，不证明存储达到百万级容量认证、沙箱安全或竞赛就绪。

## Backend Preview 能力与产品边界

### 已有且有验证证据

- `work/backend-preview` 提供一键 Demo：启动单进程、loopback V10/SQLite 服务，两个独立 `MarketWorldClient` 实例经真实 HTTP 交易，执行全场景 29 个 Agent 决策轮次，停服后独立 `recover_hybrid` 和 `integrity_check`，重启并比较参与者可见状态、成交、回执和评价。当前 `work/next-stage-observatory` 增加可信本地浏览器 create/start、session 恢复及当前状态/结果读取；#1157 的 Windows/Linux 安装后 Demo 均验证 212 receipts 和独立恢复。
- 运行时 OpenAPI、Python SDK 与前端接入文档已提供；OpenAPI TypeScript 声明生成命令已在临时 Windows 目录验证。
- wheel 安装后脱离源码路径加载默认场景的检查已进入双平台质量工作流。
- 单机 batch 支持 trial 边界取消、终态检查、按同一计划恢复；资源读数是约 500ms 采样观察值，不是子进程沙箱或硬配额。
- SQLite/V10 仍是该 Preview 的权威交易存储；V8 是参考基线，V14/V16 仍为候选。

### 仍缺的产品接口或发布边界

- 服务仍是一进程、一 worker、单 run 的 Preview，没有 Run Registry、多实验服务端控制面或完整实验管理。浏览器创建/启动有可信本机路径，但不支持远程 operator session、多参与者 run 隔离或服务端并行调度。
- 没有给参赛方使用的完整历史 read/report API、公开排行榜、SSE/WebSocket、远程 session 管理或 OS 级 Agent 隔离；完整证据文件仍应作为 operator 私有数据。
- API Protocol 1.1 沿用 `/api/v1`，但成交响应移除了 1.0 对手字段并泛化拒绝消息，属于响应兼容性变化；虽然文档已披露，但对外发布前仍要确定版本迁移/兼容策略。
- 订单 ID 仍存在运行级使用状态侧信道；当前只通过高熵 ID 建议降低猜测风险，尚未用参与者作用域的内部身份消除 oracle。
- 当前 Preview 的 29 轮 Demo 是可复现实验入口，不证明不同模型的公平调度、硬资源限制、排行榜可信度或 30 日一小时性能目标。硬杀进程后的残留 staging 清理、完整历史/报告 API、SSE/WebSocket、OS 级 Agent 隔离及百万级负载仍未认证。

因此，可信本机单 run Preview 的创建、启动、状态读取和恢复已有代码及 CI 证据；完整多实验控制面、对外参赛安全边界和完整历史结果 API 仍未完成，不能将该切片表述为完整 Benchmark 产品。

## 100k 存储证据

### Run #14：V14 8-way 与 V16 runless-row 筛选

实验 artifact 的 schema 为 `marketworld-online-workload-screen-v3`，代码 SHA=`874067fa01f49007a0aa7bfd2dfe19408bd219ca`。40 个配置单元由 2 平台 × 2 ID 长度 × 5 workload × 2 codec 组成；每个配置单元每候选 2 次重复，总计 80 个候选观测。所有候选采用相同 100k durable actions、50k pairs、SQLite `DELETE/FULL`、完整独立恢复；V14 fanout=8，V16 使用 runless rows；codec 覆盖 Zstd 5/19。实验说明候选顺序交替，平台间同一 workload/ID 的源 hash 一致。

| 指标 | 观察结果 | 解释边界 |
|---|---:|---|
| V14 达到相对 V8 文件族缩减 ≥80% | 26 / 40 单元 | 筛选比例，不是每类负载普遍达标 |
| V16 达到相对 V8 文件族缩减 ≥80% | 16 / 40 单元 | long-ID 多类负载明显失败 |
| V16 相对 V14 actions/s | 矩阵条件中位数约 +22% | 不同 workload/平台/ID/codec 混合后的描述值 |
| V16 相对 V14 文件族大小 | 中位数约 +10.8% | V14 更紧凑；V16 的速度收益要与占空间代价一起评估 |
| V16 相对 V14 封存/恢复时间 | 中位约快 18–19% / 7–8% | 仍是筛选证据，不能替代当前 SHA 的重复实验 |
| 独立重复 | 每格 2 次 | 不足以稳健估计运行间方差或置信区间 |
| group-commit P99 的原始观测 | 每次约 395 个样本 | P99 约由 4 个尾部观测决定，尾部估计不稳定 |

2026-12-05 使用 `marketworld-observatory` 对 run #14 原始汇总 artifact 做了离线回算（40 格、每臂每格 2 次独立运行）。以下为“每格先计算 V16/V14 的重复运行均值相对差，再对异质配置格取中位数”的描述性结果：

| 指标 | V16 相对 V14 的跨格中位差 | 改善格数 | 样本解释 |
|---|---:|---:|---|
| Actions/s | +22.494% | 40 / 40 | V16 更快，但每格仍只有 2 个独立运行 |
| Trades/s | +19.721% | 24 / 24 有成交格 | 无成交格不计算相对百分比 |
| 文件族字节 | +10.756% | 0 / 40 | V16 更大，空间收益归 V14 |
| 独立恢复时间 | −7.339% | 40 / 40 | V16 的中位恢复时间较短 |
| Seal 时间 | −18.614% | 40 / 40 | V16 较短 |
| 在线峰值 RSS | −0.917% | 39 / 40 | 一个格出现回退，整体差异很小 |
| 工作区峰值 | −3.750% | 40 / 40 | V16 较低 |
| 累计 Locator 编码字节 | −100% | 40 / 40 | V16 runless 布局不保留此编码量，属于布局定义差异 |

分析器按 repeat ID 配对并生成均值/中位数 Bootstrap 区间，但每格 `paired_units=2` 的区间均标为 `small_sample_exploratory` / `very_weak_evidence`，区间宽度不能用于格式晋级。每次 group-commit 只有 395 个原始时延样本；报告仅保存预计算的 P50/P95/P99，P99 上尾期望约 3.95 个观测，无法从 artifact 重算原始时延分布。回算来源是[工作流 #47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628)，代码 SHA=`874067fa`；这是旧提交的离线分析，不是当前开发提交的性能认证。

最差 long-resting 单元中，普通筛选版 V8 文件族约 72.27 MB、V14 约 25.33 MB、V16 约 26.18 MB；分别只缩减约 64.95% 和 63.77%，均未达到 80% 门槛。V14/V16 的定向差异不能用来掩盖这些失败单元。

### Run #18：历史 V3 schema 的完整 100k V14/V16 screen

[Run #18](https://github.com/111ignore6/marketworld/actions/runs/47534931917) 在分支 `work/next-stage-observatory`、SHA `c64f3b9f28d217947433fab80fd22fb5769dd967` 由 `push` 触发，20 个矩阵 job 与 `compare-platform-results` 均成功。矩阵为 2 OS × 2 ID 长度 × 5 workloads × 2 codec × 2 重复，共 **80 份原始报告**；汇总 artifact 有 40 个平台/ID/workload/codec 配置组，每组汇总两个重复。每份原始报告同时包含 V14/V16 两臂，因此得到 80 个候选配置组（每臂 40 组），各有两次重复，共 160 条 arm-repetition 观测。每格 100,000 durable actions，V14 fanout=8，V16 runless rows，SQLite `DELETE/FULL`，包括候选独立恢复。摘要 artifact `online-storage-workload-summary` 已用于本报告；20 份原始 workload ZIP 未下载到本机。

候选文件族 80% 筛选线按每组两次重复的缩减率中位数判定。该标志由汇总器报告，但不会使 workflow 失败，因此绿色 workflow 不等于候选通过 80% 目标：

| 候选 | 达到 ≥80% 的配置组 | 未达标配置组 | 缩减率范围 | 文件族中位数范围 |
|---|---:|---:|---:|---:|
| V14 8-way | 26 / 40 | 14 / 40 | 64.95%–86.49% | 4.15–24.15 MiB |
| V16 runless-row | 16 / 40 | 24 / 40 | 63.77%–83.81% | 4.97–24.97 MiB |

未达标的 V14 组为 long-ID/cancel、long-ID/resting、long-ID/mixed 的全部 OS/codec 组合，以及 short-ID/resting 的 Zstd 5 两个平台组合。V16 未达标组为 long-ID 的 matched、resting、cancel、multi、mixed 全部 OS/codec 组合，以及 short-ID/resting 的全部 OS/codec 组合。总计 42/80 个候选配置组达到筛选线；38 组未达到。V8 源文件族为 27,955,200–72,265,728 B；resting 尤其是 long-ID 是主要空间短板。

下表给出 paired 汇总。每个底层配对是相同 OS、ID、workload、codec 的 V14/V16 配置组；每组指标先对两次重复取中位数，再按 40 个组（或 workload 内 8 个组）计算候选中位数和配对变化中位数。缩减率变化以百分点表示；其余变化是相对 V14 的百分比。吞吐、Seal、恢复、RSS 与 workspace 均按候选在线阶段/报告口径，不是全生命周期的统计置信区间。

| 范围 | 文件族缩减率 V14/V16；配对差 | 文件族大小 V14/V16；配对差 | Actions/s V14/V16；配对差 | Write 秒 V14/V16；配对差 | Seal 秒 V14/V16；配对差 | 独立恢复秒 V14/V16；配对差 | Group commit P95 / P99 ms V14→V16；配对差 | Online RSS MiB V14/V16；配对差 | Online workspace MiB V14/V16；配对差 |
|---|---|---|---|---|---|---|---|---|---|
| 全部 40 组 | 81.14% / 79.85%；−1.97 pp | 8.71 / 9.52；+10.76% | 6,369 / 8,046；+23.12% | 15.72 / 12.45；−18.47% | 33.19 / 26.06；−19.63% | 10.79 / 9.98；−7.13% | 51.77→37.33 / 85.14→71.32；−24.55% / −12.32% | 200.8 / 200.4；−0.22% | 74.04 / 70.82；−3.75% |
| matched（8 组） | 83.21% / 81.23%；−1.98 pp | 8.28 / 9.10；+12.49% | 6,887 / 8,503；+21.80% | 15.05 / 12.12；−17.92% | 34.10 / 27.13；−15.66% | 11.21 / 10.32；−6.18% | 44.46→31.39 / 78.16→62.13；−28.27% / −12.64% | 197.6 / 196.1；+0.15% | 77.18 / 74.36；−3.18% |
| resting（8 组） | 72.39% / 70.31%；−2.08 pp | 14.76 / 15.57；+9.06% | 6,448 / 8,223；+27.57% | 15.54 / 12.20；−21.60% | 29.17 / 23.18；−22.21% | 13.79 / 12.63；−6.98% | 49.85→36.85 / 114.15→109.05；−29.10% / −2.59% | 490.7 / 489.6；−0.15% | 85.06 / 79.00；−5.79% |
| cancel（8 组） | 82.06% / 80.09%；−1.97 pp | 8.59 / 9.40；+12.10% | 6,970 / 8,806；+25.71% | 14.38 / 11.51；−19.48% | 27.39 / 21.01；−22.10% | 8.15 / 7.31；−10.31% | 60.93→52.28 / 84.50→104.95；−16.66% / −5.86% | 155.7 / 154.7；−0.45% | 74.09 / 71.16；−3.42% |
| multi（8 组） | 83.18% / 81.20%；−1.98 pp | 8.29 / 9.11；+12.47% | 5,598 / 6,913；+22.45% | 17.94 / 14.53；−18.34% | 35.26 / 29.51；−17.12% | 12.36 / 11.60；−6.57% | 56.80→41.75 / 76.70→60.03；−24.69% / −16.53% | 197.2 / 196.0；−0.82% | 77.17 / 74.35；−3.19% |
| mixed（8 组） | 80.71% / 78.71%；−2.00 pp | 9.29 / 10.10；+11.14% | 6,696 / 8,169；+22.02% | 15.17 / 12.34；−18.08% | 37.67 / 30.46；−19.93% | 10.18 / 9.23；−7.61% | 46.84→33.28 / 80.36→68.56；−24.33% / −11.86% | 222.4 / 222.2；−0.04% | 73.12 / 69.82；−3.90% |

V14 仅作为当前空间参考候选，V16 保留为吞吐对照；两者都仍是实验候选。由于不是所有配置组合达到 80% 文件族缩减目标，二者均不进入百万级认证或正式格式。V16 在 40/40 配对组 actions/s 较高、Write 与 Seal 较快，文件族也在 40/40 组更大；恢复时间较快 39/40 组。24 个有成交的 matched/multi/mixed 配对组中，V14/V16 trades/s 中位数为 2,678/3,181，V16 高 22.12% 且 24/24 组更高；resting/cancel 无成交，不纳入该相对值。P95 在 40/40 组较低，P99 在 30/40 组较低；P99 的中位改善不代表尾部分布已获认证。在线 RSS 配对中位差很小，V16 在 27/40 组较低。上述均为两次重复的描述性筛选结果，不能作为稳定性能或格式晋级证据。

资源峰值与口径：候选在线阶段的 RSS 中位数范围约为 V14 149.8–513.3 MiB、V16 148.6–512.7 MiB；online-stage workspace 中位数范围约为 V14 44.2–130.3 MiB、V16 43.0–116.5 MiB。全部认证 stage 的样本最大值约为 **513.4 MiB RSS / 142.8 MiB workspace**，这次 100k screen 未报告超过 1 GiB workspace 的配置。RSS 指子进程阶段峰值；workspace 是每 100 ms 采样的逻辑文件大小下界，不是完整进程内存，也不能代表 OS 实际分配的磁盘块数。独立恢复时间完整执行了候选恢复，但本 screen 不等于百万负载、完整审计成本或长期运行认证。

报告完整性校验通过，候选指标存在上述明确未达标格。该运行**不是百万认证**，未验证百万级写入/恢复、容量与峰值资源。百万 certification marker 未改、workflow 未触发。

一个较早的 long-resting 候选来自 focused run [#47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245)，SHA `c702f9f`，不属于 Run #18。该实验的 `lab-reservation-history-v1` V14 Linux 文件族缩减约 80.93%，只比 80% 文件族上限低约 674 KB；旧 run 的 SQLite 归因约为 checkpoints 16.22 MB、sealed blocks 13.24 MB、Locator 0.545 MB。该布局在 checkpoint 中省略 `seen_order_ids`、派生 `live_order_instrument`，并将 reservation dict 缩为现金金额；恢复依赖经认证的前缀重建 seen set，同时保留实际 live orders 与预约金额。Run #18 的完整 screen 仍要求 default checkpoint layout，汇总器会拒绝该 lab 布局；后续 focused run #47585452210 对该布局做了三种 100k 负载的双平台比较，数据见下文。旧 SHA 的单格结果不能替代新对照，也不能作为格式晋级证据。

### Focused V14 default vs lab checkpoint（run #47569583178）

[Workflow run #47569583178](https://github.com/111ignore6/marketworld/actions/runs/47569583178) 的 workflow commit SHA 为 `4535432f60fda24e4e4637fa281a4ba9f5055a9a`，benchmark source / parent base SHA 为 `16e3f0aafb31f739da95b3efa702399d50f3a731`。任务仅覆盖 100k long-ID/resting、Zstd 5。Windows 与 Ubuntu 两个平台 job 成功，各产出一份 JSON；每份 JSON 包含 2 个 paired comparisons，每个 comparison 包含 2 份原始认证报告（default 和 lab 各一份），因此共有 4 个 paired comparisons、8 份原始认证报告（每 OS 两次重复）。对应 artifact 为 [Windows `15953893872`](https://github.com/111ignore6/marketworld/actions/runs/47569583178/artifacts/15953893872) 和 [Ubuntu `15954641526`](https://github.com/111ignore6/marketworld/actions/runs/47569583178/artifacts/15954641526)。`sample_count=4` 表示 paired comparisons，不是原始认证报告数。workflow 总结 job 因原 summary 缺少 `workflow_commit_sha` 而失败。之后对两份 artifact 离线重算时，使用的是当时尚未提交的同一份聚合修复代码；该代码随后以修复提交 [`b7b3ed0`](https://github.com/111ignore6/marketworld/commit/b7b3ed040bd8e7b7472b22ec87f36c8cd0b69d08) 提交。离线重算确认可比较报告，但不改变原 workflow 的失败结论，也不等同于完整 screen。

以下只记录该轮 `matrix_decision_audit` 重算值，比较顺序为 **default → lab**：

| 指标 | V14 default | V14 lab | 配对变化 |
|---|---:|---:|---:|
| 相对 V8 文件族缩减 | 64.95494%（0/4 达到 80%） | 80.93295%（4/4 达到 80%） | 每格少 11,546,624 B（45.59275%） |
| Actions/s | 4,637 | 4,613.71 | −0.50% |
| Write 时间 | 22.610 s | 22.716 s | +0.106 s |
| Online seal | 35.080 s | 35.109 s | +0.029 s |
| 独立恢复 | 16.303 s | 16.664 s | +0.361 s（约 +2.2%） |
| Group-commit P95 | 70.894 ms | 71.847 ms | +0.953 ms |
| Group-commit P99 | 132.161 ms | 127.194 ms | −4.967 ms |
| Max-stage worker RSS | 508.9 MiB | 401.6 MiB | −21.1% |
| Sampled workspace | 116.3 MiB | 101.9 MiB | −12.4% |

Actions/s、write/seal/restore、P95/P99、RSS 和 workspace 数值均为 4 个 paired observations（每个 OS 两次重复）的算术均值。P95/P99 先按每次观测计算分位数，再对 4 个分位数取均值；它们不是合并请求样本后重算的 pooled quantile。Max-stage worker RSS 是每次观测中 `generate-v8`、`online-v14`、`verify-v14` 三个 worker stage high-water RSS 的最大值，再对四次观测取均值。Sampled workspace 是整个 workdir 每 100 ms 采样的最大逻辑文件长度下界，包含 V8 reference 与 sidecar，再对四次观测取均值。RSS 与 workspace 使用 MiB（1 MiB = 1,048,576 B）。

Lab 文件族仅比 80% 筛选上限多省约 0.93 个百分点，约 674 KB。两次重复/平台的性能方向不稳定：lab 的 RSS 与 workspace 较低，但吞吐略低、write/seal/恢复时间略高，P95 变差而 P99 变好；不能据此宣称稳定性能提升。Windows 环境没有可用的 `dbstat`，Linux 有该能力。本次 Linux 两次重复的对象页归因如下；不把它外推到 Windows：

| Linux V14 对象 | default | lab |
|---|---:|---:|
| `checkpoints` | 16,224,256 B | 4,689,920 B |
| `sealed_blocks` | 8,474,624 B | 8,474,624 B |
| Locator | 548,864 B | 548,864 B |

以上为本次 SHA 的 Linux dbstat 分项；没有借用旧 SHA run #47332151245 的 SQLite 对象体积数值。

这是隔离的 100k long-ID/resting focused 对照。lab 格式仍不符合完整 screen 的 default checkpoint layout 要求；该数据不代表全 workload screen、百万认证或正式格式验收。只有在更多重复、双平台完整语义/恢复验证和资源观察后，才考虑是否进入候选矩阵；不得将 4 个观测外推到其它负载。

### V14 default vs. lab 三场景 focused 比较（run #47585452210）

[Run #47585452210](https://github.com/111ignore6/marketworld/actions/runs/47585452210) 使用 marker/workflow SHA `5c18409f875588e20ebd9b60ca0dacba8eedadeb`，benchmark source/base SHA `05ad03ca5c3ab4d211d56298c401e6c476d9c224`，request ID `V14-LAYOUT-100K-CASES-20261206-02`。source SHA 的双平台质量 CI [#47584381226](https://github.com/111ignore6/marketworld/actions/runs/47584381226) 全部通过。运行采用 Zstd 5 与 SQLite `DELETE/FULL` durability；三个 case 均为 100,000 durable actions：long/cancel 为 50,000 pairs、0 fills；long/mixed 为 57,143 pairs、28,571 fills；short/resting 为 100,000 pairs、0 fills。每个 case 覆盖 Ubuntu/Windows、default 与 `lab-reservation-history-v1` 两种布局、每臂两次交替重复。

六份平台 JSON 经聚合器重建出的 canonical JSON 与 summary artifact 字节级一致；汇总包含 3 cases、12 paired comparisons（3 case × 2 OS × 2 repeats），共 24 份原始认证报告。所有报告的 request/base/workflow provenance 匹配；全部认证完成 exact independent restore，并确认 source bytes unchanged。short/resting 原始认证报告均使用 `order_identifiers="short"`。汇总 artifact 为 [`15962465177`](https://github.com/111ignore6/marketworld/actions/runs/47585452210/artifacts/15962465177)。

| Case | 文件族 default → lab | lab 相对 default | 相对 V8 缩减 default → lab | 80% 配对数 default / lab |
|---|---:|---:|---:|---:|
| long/cancel | 13,676,544 → 11,886,592 B | −13.0878% | 77.9633% → 80.8474% | 0/4 / 4/4 |
| long/mixed | 14,393,344 → 10,563,584 B | −26.6079% | 77.7665% → 83.6824% | 0/4 / 4/4 |
| short/resting | 5,644,288 → 5,185,536 B | −8.1277% | 79.8095% → 81.4505% | 0/4 / 4/4 |
| 合计 | — | — | — | **0/12 / 12/12** |

下表的性能和资源值按每个 case 的四个 paired observations（两个 OS × 两次重复）取算术均值，比较顺序为 default → lab：

| Case | Write (s) | Online seal (s) | Independent restore (s) | Actions/s | Group-commit P95 (ms) | Group-commit P99 (ms) | Peak RSS (MiB) | Sampled workspace (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| long/cancel | 19.596 → 20.388 | 28.805 → 29.268 | 9.274 → 9.399 | 5,662.3 → 5,545.2 | 62.67 → 67.94 | 80.47 → 91.89 | 237.0 → 229.2 | 92.27 → 90.57 |
| long/mixed | 19.660 → 19.699 | 43.328 → 43.179 | 12.902 → 12.869 | 6,219.4 → 6,195.7 | 60.07 → 60.55 | 83.74 → 84.26 | 272.1 → 270.6 | 91.46 → 91.46 |
| short/resting | 8.655 → 8.524 | 14.698 → 14.524 | 7.336 → 7.309 | 11,577.3 → 11,774.4 | 27.54 → 27.20 | 96.45 → 95.10 | 472.8 → 389.5 | 41.59 → 41.14 |

P95/P99 先在每个 observation 内计算，再对四个 observation 的分位数取均值；不是合并原始延迟样本后重算的 pooled quantile。RSS 是报告汇总的 stage worker peak，再按上述四个配对 observation 取均值。Workspace 是整个 workdir 每 100 ms 采样的逻辑文件长度高水位，包含 reference/verify 工作区和 sidecar；它是空间下界，不等同于 SQLite 文件大小或操作系统实际分配的磁盘块。RSS 与 workspace 使用 MiB（1 MiB = 1,048,576 B）。

本轮 lab 在三格的 12/12 配对观测中达到相对 V8 文件族缩减 80%，而 default 为 0/12；这是值得继续审查的存储收益。写入、封存、恢复、吞吐与延迟的方向随负载变化，不能从每格两次重复推断稳定性能提升或尾部表现。此前 failed attempt [#47579098284](https://github.com/111ignore6/marketworld/actions/runs/47579098284) 的根因是 case 比较器对所有 ID 长度都硬编码期待 SHA label；修复提交 `05ad03ca...` 改为按 case 验证 `order_identifiers`，并保留错标签拒绝。该旧 run 只有四份 long/cancel 与 long/mixed 报告；其 provenance 不同，未并入本轮统计。

该三场景 focused run 不是 Run #18 的 V3 full-screen，也没有运行百万认证。此后独立的 V14-layout full screen #47594940234 覆盖 20 个 workload 配置；该新结果记录在下节，不能与 Run #18 或此前 focused run 混合。即使通过该 V14-layout 筛选，lab 仍未完成百万规模、长期运行和全生命周期认证，不得据此晋级正式格式或替换默认布局。

### 完整 V14-layout 100k 筛选（run #47594940234）

[Run #47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234) 是与 V3 V14/V16 Run #18 分离的 V14-layout full screen。request ID 为 `V14-LAYOUT-FULL-100K-20261206-01`，benchmark source/code SHA `ff9987eb5d62c19443acf3e3d80963b2045efb6a`，marker/workflow SHA `540f20fe6a2569883180c47ac7acabd778248c45`。矩阵覆盖 2 种 ID 长度 × 5 workloads × 2 codecs，共 20 个 workload 配置；结合 Windows/Ubuntu 共 40 个 OS/config groups、80 个 default/lab paired observations、160 份原始认证报告。旧 V3 screen job 被跳过；不得把 Run #18 的 V14/V16 数据并入这组摘要。

汇总 artifact 的 canonical JSON 为 8,421,595 bytes，SHA256 `64f0eba7f6a1427487ff59448c8e36a7f12db7d2b41f1b244eb46bef27307953`，可从[本次 run 的 summary artifact `15976189985`](https://github.com/111ignore6/marketworld/actions/runs/47594940234/artifacts/15976189985)下载。Artifact 内保留 20 个配置的逐格结果。160/160 认证均 exact restore 且 source bytes unchanged；default 的 80/80 raw-evidence checks 与 lab 的 80/80 semantic-evidence checks 全部通过。

| 汇总指标 | V14 default | `lab-reservation-history-v1` | paired 变化 |
|---|---:|---:|---:|
| 相对 V8 文件族缩减 | 80.536% | 84.332% | +3.795 pp* |
| 文件族大小 | 10,267,648 B | 7,766,426 B | −2,501,222 B |
| Actions/s | 6,716.0 | 6,642.1 | 均值差 −73.9；差值中位数 −5.1 |
| Trades/s | 1,554.1 | 1,528.5 | 包含零 fills 观测 |
| Write | 16.735 s | 16.882 s | — |
| Online seal | 34.727 s | 34.702 s | — |
| Independent restore | 11.312 s | 11.411 s | — |
| Group-commit P50 | 40.848 ms | 40.840 ms | 均值差 −0.008 ms；差值中位数 +0.018 ms |
| Group-commit P95 | 54.025 ms | 57.235 ms | 均值差 +3.210 ms；差值中位数 −0.051 ms |
| Group-commit P99 | 89.993 ms | 97.915 ms | 均值差 +7.922 ms；差值中位数 +1.351 ms |
| Peak RSS | 302.86 MiB | 284.64 MiB | — |
| Sampled workspace | 72.03 MiB | 69.89 MiB | — |
| 累计 Locator segment 逻辑字节 | 1,408,428 B | 1,408,428 B | 每 pair 相同，差值 0 |

存储门槛按每个 OS/config group 内两次重复的文件族缩减率中位数判定：lab 为 40/40 config groups 通过，default 为 26/40。表中 `+3.795 pp*` 以未舍入的两臂总体缩减率计算；展示值分别四舍五入到三位小数，直接相减会得到 3.796 pp。整体吞吐均值略降，但配对差值中位数仅 −5.1 actions/s；Linux/Windows actions/s 平均配对差分别为 −94.2/−53.5。P95 平均配对差为 +6.28/+0.15 ms，P99 为 +7.96/+7.89 ms，RSS 为 −17.34/−19.12 MiB（Linux/Windows）。最差单 pair 回归：P95 +92.97 ms 与 P99 +159.32 ms，均为 Linux short/matched/Zstd 19；Write +3.612 s（Linux long/multi/Zstd 5）；Seal +2.407 s（Windows short/multi/Zstd 5）；restore +1.028 s（Windows long/matched/Zstd 5）。这些尾延迟回归需要在百万 finalist 阶段重点复核。

统计口径：80 pairs 对应 20 configs × 2 OS × 2 repeats。P50/P95/P99 在每份 certification report 内按 nearest-rank 算法计算，再在 pair 层汇总；不将原始 latency 样本池化后重算分位数。Actions/s 同时报告均值差与中位数差，以揭示跨平台方向差异。RSS 为 stage-worker peak 汇总。Workspace 为整个 workdir 每 100 ms 采样的逻辑文件长度高水位；它包含 reference/verify 文件及 sidecars，是空间下界，不是物理块分配。`locator_segment_bytes_written` 表示累计逻辑 segment bytes，未测量物理 device-write bytes，因此不能将其称为真实设备写入量或 Locator 写放大 I/O。

架构决策：该结果足以让 `lab-reservation-history-v1` 进入**带 V14 default 对照的百万 finalist 实验**。百万阶段仍须执行完整存储门槛、正确性与独立恢复、RSS/workspace 门槛，并额外审查本轮的尾延迟极端回归；本筛选不代表百万认证、长期运行认证或正式格式晋级。V14 lab 继续保留为实验候选，SQLite 仍为唯一权威事务存储。

### Run #17：long-resting 检查点归因候选

run #17 在 SHA=`ed054af987fdafdd71119e9d56866ab5e575b04f` 上调度 20 个矩阵 job，其中 18 个跳过测试和基准步骤；对象级归因摘要只含实际运行的两个平台各一个 `100k resting / long identifiers / Zstd 5` 样本。V14 使用 `lab-reservation-history-v1` 检查点布局，必须作为隔离实验候选看待。

| 平台 | V8 文件族 | V14 实验文件族 / 缩减 | V16 文件族 / 缩减 | 全流程最大 RSS（阶段） | 在线 V14 RSS | 在线 V16 RSS | 工作区峰值 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Linux | 72,265,728 B | 13,778,944 B / 80.93% | 26,181,632 B / 63.77% | 534,294,528 B（`online-v16`） | 398,999,552 B | 534,294,528 B | 124,232,580 B |
| Windows | 72,265,728 B | 13,778,944 B / 80.93% | 26,181,632 B / 63.77% | 2,065,158,144 B（`generate-v8`） | 436,314,112 B | 564,723,712 B | 133,022,608 B |

V14 候选 `exact_semantic_evidence_match=true`，但 `exact_raw_evidence_match=false`；此字段比较的是候选与 V8 的 chain head hash，不代表逐字节比较整份事件文件。V14 的完整候选链验证、逻辑事件与成交语义比较、独立状态恢复均通过；差异来自 checkpoint marker 编码及其派生哈希。V16 两项均为 true。V14 仍是隔离实验格式，不能据此晋级。Windows 的 2.07 GB 峰值来自 V8 基线生成阶段；候选在线 RSS 为 436/565 MB，Linux 在线 V16 峰值为 534 MB。workspace 样本峰值不能替代 RSS；基线生成阶段的 Windows 高峰仍需单独分析。

SQLite 页级归因说明 long-resting 的瓶颈已转向 checkpoint：

| 对象 | V8 | V14 实验布局 | V16 |
|---|---:|---:|---:|
| `checkpoints` | 16,224,256 B | 4,689,920 B | 16,224,256 B |
| Timeline / sealed blocks | V8 `timeline` 37,236,736 B | `sealed_blocks` 8,474,624 B | `sealed_blocks` 8,474,624 B |
| Timeline index / locator / fingerprint | V8 timeline index 18,681,856 B | locator segments 544,768 B | fingerprint index 1,404,928 B |

V14 检查点实验布局显著减少快照页，但该单格结果仅略低于 80% 文件族上限。`exact_raw_evidence_match=false` 表示候选与 V8 的 chain head hash 不同，不表示逐条事件/成交证据不匹配；候选链验证、语义记录比较和独立状态恢复均通过。差异来自 checkpoint marker 编码及其派生哈希。下一步应审查检查点字段差异、重放语义和内存画像，再决定是否修正或撤销该候选。仅继续压缩 Locator 不会解决 long-resting 的主要文件族预算。

## 统计观测与资源归因现状

- `create_app` 可通过显式 `request_observations_path` 参数或 `MARKETWORLD_REQUEST_OBSERVATIONS_PATH` 启用 opt-in HTTP JSONL 记录，按 ASGI 请求保存路由模板、状态、总耗时和结果完成标记，不读取内容或敏感字段；未配置默认关闭。该入口捕获真实 Preview/API HTTP 请求，尚未由 workload benchmark runner 自动启用或归档。写入通过共享的固定 8 worker 线程池，每进程最多 8 个在途任务；槽位在线程实际结束后释放，重复取消不能增加并发。单行上限 1 KiB、单文件 64 MiB，跨进程通过 sidecar OS 文件锁追加；满额或写任务饱和时丢弃新样本并告警，文件满后需操作者轮转。当前测试验证隐私、HTTP 成功/失败/未捕获异常 500、200 响应头后的流式异常、并发单行完整性、跨进程追加、容量边界、重复取消不释放运行线程槽和写入失败不影响响应。未捕获 API 异常的500由 Starlette 外层错误处理中间件返回，观测状态为未知并记录 null；只有完整响应且状态低于400才记success。未测量开关税或压力吞吐。具体时钟、错误语义、故障处理和测量边界见 [`STATISTICAL_PERFORMANCE_OBSERVATORY.md`](STATISTICAL_PERFORMANCE_OBSERVATORY.md)。
- 已有工作流 JSON 中记录 wall/CPU、输入/输出字节、压缩前后字节、阶段采样数、最大 RSS、sqlite sidecar 与 sampled workspace；这为统计观测提供了输入，但格式分散在 benchmark 报告里。
- 已实现纯标准库统计函数、`marketworld-observatory` 离线 CLI 和 `marketworld-resource-growth` 线性/指定 hinge 模型 CLI。统计 CLI 支持 `marketworld-online-workload-screen-v3` JSON/ZIP、分层统计、repeat 配对检查与 bootstrap CI；生成区间前会检查完整 commit 的格式、workflow run ID 与 HTTPS URL 路径一致、每格 source hash 及跨平台/codec 同源性。它不访问 GitHub 认证 commit 与 run 的真实关联。CLI 从 artifact 级 `sample_protocol` 解析唯一 SQLite journal/synchronous 声明；该 schema 没有逐格结构化 durability 字段，报告会明确这是协议声明而非逐样本实测。增长 CLI 使用独立的 `marketworld-resource-observations-v1` 输入契约。增长模块能输出参数和残差诊断，但目前没有同一 commit/环境下足够的多规模运行数据，因此还不能输出可信的项目资源增长模型结论。两项新工具已在 #475090 双平台质量 CI 中验证，尚无同 SHA 专项性能认证。
- 对 run #14 的 40 格 artifact 已做离线回算。每格仅 2 个独立运行，区间被标记为小样本、极弱证据；CV 和分位数只能作探索性描述，不能用于方案晋级。P99 仍只有 395 个原始 group-commit 观测/运行，且输入只留预计算分位数。
- CV 必须限定到均值远离零且比率尺度为正的数据；偏态/离群时同时展示 MAD、IQR 和分位数。模块区分独立运行数与 bootstrap draws；增加重采样次数不会增加独立实验单位。
- P99 必须依据足量原始请求或提交观测，而非 2 次总运行的中位数；当前 395 个 group-commit 观测对 P99 仍只提供少量尾部点。
- 阶段 Profile 已有数据，但没有无 Profiler / 开 Profiler / 不同采样频率的配对实验，当前测量税尚未量化；采样本身可能影响 CPU、RSS 与时间。尚无所有工作流共用的 raw-run schema 或自动资源归因管线。
- 空间归因已能按 SQLite 对象页区分 timeline、index、checkpoint、sealed block、locator/fingerprint，但其它全量负载还需建立统一、相同生命周期口径的汇总报告。

## 已知技术债务与实验可信度

1. **分支/来源隔离：** 本地 `main` 无 remote 且历史无法对应，必须保留用户未提交内容；远端分支才是可验证、可回推的代码来源。
2. **API/服务控制面：** Preview 仍服务单个 run；本任务书中的前端创建/启动、完整结果读取、真实公平排程和安全隔离尚未完成。
3. **采集与数据契约缺口：** 统计分析和增长模型 CLI 已有最小实现，API 可选记录逐请求 HTTP 样本，但各 benchmark 工作流仍使用分散 schema；尚无统一 raw-run 自动采集、HTTP 样本纳入 artifact、Profiler 税配对测量，也没有足够的当前 SHA 多尺度数据支撑项目增长模型结论。
4. **Checkpoint：** long-resting 文件主要由 checkpoint 和 sealed data 组成；V14 实验布局空间收益大，但原始 chain head hash 与 V8 不同且仍属 lab 格式。Windows 全流程最大 RSS 来自 V8 基线生成，候选在线峰值远低于该值；基线生成阶段的 Windows 高峰仍待分析。
5. **实验提交滞后：** run #14 (`874067fa`) 和 run #17 (`ed054af9`) 均早于 storage-next HEAD `c2c383bb`；质量 CI #1147/#1148 通过不代表新提交已重复性能矩阵。
6. **百万级认证：** 本阶段尚未在当前代码 SHA 上给出逐级规模、资源上限、完整独立恢复和长时间运行的结果。理论外推与旧版百万级报告不能当作最新 1M 验收。
7. **分布式或新引擎：** 当前证据指向 checkpoint 表示与恢复归因；没有证据支持引入新数据库、分布式服务或新的存储版本。

截至 2026-12-06，HTTP 观测 runner 保留原 `GET /api/v1/protocol` 对照，并新增真实 V10 参赛 HTTP 三臂候选：同一临时V10初始文件副本、认证 observation/order/cancel固定请求序列、逐响应精确比对及停止服务后的独立恢复/账本/证据摘要校验。该候选还没有loopback CI实测，#47657823208仍仅是只读协议端点实验。凭证和完整订单/数据库内容不进入artifact；完整运行须通过CI资源门禁。本机本轮可用内存约1.01GiB，禁止在本机触发真实HTTP实验。

## 下一阶段顺序与验收边界

1. **P0 Preview：** trusted-local 单 run 浏览器生命周期入口、token 幂等校验、状态/结果读取、会话恢复与双平台质量 CI 已完成。后续只追未验收的硬杀进程 staging 清理和完整结果 API；多 run 控制面作为 Benchmark 产品能力单独排期，不重复实现已有单 run 切片。
2. **P1 Statistical Observatory：** 将 opt-in HTTP JSONL 样本安全纳入 benchmark raw-run artifact，并输出容量耗尽/写入失败计数；对观测关闭/开启做同一 SHA、输入与 durability 的配对税测量，再保留逐请求尾延迟和失败状态。统计 CLI 与历史 run #14 的小样本限制保持不变；CV、P99 和增长区间继续注明适用边界。
3. **P1 Attribution：** 用 run #17 long-resting 明确划分 checkpoint、sealed block、locator/index 的占比；量化 checkpoint candidate raw/semantic 一致性差异，并进行 profiler 开/关及采样频率小样本对照。仅在确认系统空闲后运行低成本筛选。
4. **P2 Optimization：** 优先验证检查点中的长 ID、订单预约和历史余额/账本布局是否重复存储；保留 V14/V16 为不同候选，不新建 V17 等版本。每项更改配 exact semantic + raw evidence gate、回滚点和至少三次交替重复。
5. **P3 Scale：** 先 10k/25k/50k/100k；拟合存储/内存/恢复增长模型并做残差与上限估算。当前 Windows 主机可用内存约 1.31 GiB，D 盘剩余约 81.6 GiB；在内存余量恢复、预测峰值和缓存/工件清理策略审查通过前不启动本地 100k+ 或 Rust 全量编译。需要编译时把 `CARGO_TARGET_DIR` 放在 D 盘并限制单 job，避免仓库内生成构建缓存。250k/500k/1M 仅在上一级实测门槛通过后运行。

每个候选须附当前代码 SHA、输入 hash、durability、运行顺序、原始样本、样本统计、完整文件族、RSS、workspace 和恢复/正确性结果。质量 CI 通过、单平台 100k 成功或某个文件大小达标，都不单独构成存储格式晋级条件。


## 2026-12-12 Windows 紧凑恢复诊断

本机 i5-13500H，CPython 3.14，使用 test_state_stream 的 resting 构造器、seed 17、
10,000 笔挂单。输入为已解码的同一份状态，常规非消耗式恢复。每次计时前回收垃圾，
计时后比对完整导出，不包含数据库读写、解压、历史审计或后缀重放。

在 6e2d25c 之后的优化工作区，16 对交替执行，默认路径中位数 77.93 ms，
紧凑路径 74.70 ms，逐对耗时比中位数 0.9904。这个样本未复现此前明显的回退，
不足以推断总体提速。测试环境可用内存约 1.6 至 2 GB，大规模验收留给 Windows CI。

本轮将超大检查点的确定性大小下界检查移到完整导出前。两个布局都必须保存完整挂单行，
只有各行最小字节数总和已经超过 64 MiB 时才提前抛出原有容量异常。其余仍由原编码器
执行精确检查。独立恢复使用流式指纹，测试用完整导出计算预期值。紧凑模式只对指定的
V14 筛查和认证任务显式开启。历史百万级失败仍计入项目状态。


## 2026-12-12 多实验控制面

本机 Windows 使用独立临时工作目录启动仅监听 127.0.0.1 的控制服务。匿名访问返回
401。以同一请求 ID 两次提交相同配置，第二次返回同一实验。随后启动两个并行任务。
一个使用 4 tick 的演示场景，另一个休眠 10 秒，后者设置 0.4 秒超时。队列排空时
1 个完成，1 个因 worker_timeout 失败。两个参赛者的五项指标通过 HTTP 和 CLI 从
只读库复算后逐项相同。审计链 8 条记录验证通过。状态指纹为
`63d9508a2c67ad0bfa26df41f58c0c95e7cbda35eaff683c42775d339c9b35a1`。

另用完整演示场景单独测试，清空测试副本的 metrics.json 和 report.json 后仍能复算，
原 SQLite 文件 SHA-256 不变。损坏测试副本后评估请求返回 409。资源限制是轮询采样，
未测到的瞬时峰值和已退出子进程的 CPU 消耗可能遗漏。实验恢复会重新执行配置的命令，
进程内部状态能否续跑取决于具体 worker。

## 2026-12-12 — Windows private seed split

Two example plans × two paired entrants × two seeds. The initial eight
trials failed with DecisionProcessError before scoring. Windows resolved
python to the base installation outside the virtual environment. Pinning
the bare python command to the running interpreter gave 8/8 scored in fresh
directories, with recovery verified. Each attempt generated fresh seeds.
These are functional checks, not paired performance measurements.
Targeted batch, SDK, window and API tests passed (44). No private inputs
or trial evidence are published.

Read-only RunManager replay reproduced the state fingerprint and all five
metrics from each of the eight saved databases. Main-file SHA-256 remained
unchanged. A test that modified total return in both result.json and
world/report.json rejected resume. The scorer uses the same formula
implementation against recovered data. The expanded test selection passed
86 tests including online storage certification tests.

## 2026-12-12 — Partial Windows 100k screen

[Run 48928463053](https://github.com/111ignore6/marketworld/actions/runs/48928463053)
at source a0008b4. Both short matched cases completed two repetitions each.
Lab file family reductions were 85.507% (zstd-5) and 86.714% (zstd-19).
All eight arms reported state and semantic evidence agreement and unchanged
source bytes. The largest reported RSS was 105,529,344 bytes and the
largest sampled workspace was 48,533,887 bytes. In zstd-19 repetition 2,
group commit P99 rose from 57.27 ms to 87.28 ms. Retain the regression for
review with the complete matrix. No million-action conclusion follows.

## 2026-12-12 — Local portable smoke

CPython 3.14.4, Windows, i5-13500H. The first archive incorrectly excluded
anyio._core._testing. Restricting that filter to CPython test DLLs fixed
preflight. The second ZIP (20,800,129 bytes, SHA-256
8ea5801ac7c14242d63945dae8e85250212e2135140fb7347080e0edcb6d229f)
ran with only System32 and Windows on PATH and an invalid PYTHONHOME.
Doctor passed, two HTTP clients produced 53 fills and 212 verified receipts.
Closed trial, backup and restored database SHA-256 all matched. Direct V10
verification returned completed at head 249. The host has other interpreters
installed. No clean-machine or network-disconnected claim is made.

## 2026-12-12 — Thirty-session workload definition

The first 7,201-tick input was rejected before trading because 15-minute
equity sampling must divide the duration. The corrected scenario uses 7,200
active minutes plus one 15-minute terminal interval for a final sample.
Run the V10 demo with `--scenario scenarios/thirty-sessions-15m-v1.json`.
The workload concatenates 30 four-hour sessions, 16 decisions per session,
two HTTP agents and two instruments. It excludes overnight transitions,
auctions, external model inference and exchange calendar rules. No decision
is made in the terminal interval. Include the restart and recovery audit
in elapsed time. A single synthetic workload cannot establish general capacity.

## 2026-12-12 — Resting evidence and ledger candidate

The same Windows screen's short resting zstd-5 pair reduced file family
bytes by 79.810% for default and 81.451% for lab in both repetitions.
Default misses the space target. Lab recovery took 8.606 and 8.602 s.
Lab peak RSS reached 261,836,800 bytes. Neither repetition proves a
million-action bound.

Separate integration experiment, outside the frozen screen. Previously
compact book recovery silently reinstated a reference ledger. First-pass
compact ledger reconstruction took 118.44 ms vs 86.55 ms reference on
10k resting orders. Direct insertion of validated fields into presized
columns and inline account reconciliation reduced the medians to 89.68 ms
compact vs 80.18 ms reference over 12 alternating pairs. Median paired
ratio 1.124. Each export matched the original. Separate tracemalloc runs
reported 1,584,647 vs 4,978,467 bytes peak incremental Python allocations.
These exclude the prebuilt input and are not RSS. Local Windows CPython
3.14.4 under concurrent demo load, seed 17 via test_state_stream._build,
non-consuming ExperimentRun.from_state. The remaining slowdown rules out
a blanket speed claim. 115 targeted tests passed. Keep opt-in and require
new screening before applying to certification.

## 2026-12-12 — Supervisor crash boundary

The Windows-only supervisor test exits without shutdown while its worker
is suspended. Job Object teardown removed the worker, stale recovery marked
the run interrupted and audit validation succeeded. The 130 control tests
passed locally. Relaunch starts a new command and does not reconstruct a
worker instruction pointer.

## 2026-12-12 — Thirty-session V10 HTTP measurement

Local Windows 10 19045, i5-13500H, CPython 3.14.4 portable interpreter,
system-only PATH. Fixed scenario SHA-256
`63d0a9e842a6381daccb85fa26aad657430e9aad480a8c93138a3dc915c1c813`.
Two serial runs, one measurement per build. Both processed 480 decisions
per participant on two instruments with 3,840 verified action receipts,
960 trades and 1,920 private fills. Timing includes HTTP, storage, both
snapshots, service restart and independent recovery. One final sampling
interval follows 7,200 active minutes. No model inference or overnight events.

| Measurement | Before (5aef7b3 engine) | After (ca21893 engine) |
| --- | ---: | ---: |
| Wall seconds | 981.094 | 228.002 |
| Peak sampled working set, bytes | 1,916,817,408 | 286,199,808 |
| Process high water, bytes | unavailable | 286,203,904 |
| Peak sampled workspace, bytes | 10,495,851 | 10,504,917 |
| Samples at 500 ms nominal interval | 1,857 | 467 |

Local HTTP now avoids constructing TLS contexts and proxy handlers on each
call. HTTPS verification remains enabled. Both SDK and operator reject
redirects. Observed wall time ratio 4.30x. Other integration changes and
concurrent local test activity prevent attributing the exact ratio to one
change. Workspace sampling can miss transients. The before run exceeded
the 1 GB memory budget. The after run meets this workload's hour and memory
targets. This is separate from million-action certification.

Both runs had identical deterministic result SHA-256
`a75d16e3f0a53226fac3905a72247f5aab2a1bf33b643bc28a8cd9ed449ab093`
and state fingerprint
`d7d1bab22749dcb19748730176c59646b989b9e305d6de7c7c6dfe384ec0d78b`.
Read-only replay of each database independently checked five metrics from
482 observations per participant using decimal arithmetic. The eight saved
holdout trials passed the same cross-check. Database hashes were unchanged.

Reproduce with the [portable instructions](windows-portable.md) or
`python -m marketworld.benchmarks.thirty_sessions --scenario scenarios/thirty-sessions-15m-v1.json --workdir scratch/month-new`.
Read measurement.json and world/evidence-summary.json. CPU seconds in the
stage profile cover the calling thread only.

[Quality run 48931152758](https://github.com/111ignore6/marketworld/actions/runs/48931152758)
passed on both platforms at 0296e56, including the hosted Windows
portable smoke. The hosted machine has Python installed. The local Windows
Home machine does not provide Windows Sandbox.

## 2026-12-12 — External process integration

With only the copied decision_client.py and CPython -I -S, the standard
library example scored 4/4 trials across both example plans (v1.1 and v2.1,
two seeds each). Each trial accepted one order. The local interactive example
completed 29 rounds and one fill. The final JSONL response now excludes
operator-side hashes and paths. Targeted tests passed 32/32. This is a local
external process test, not an independently operated remote deployment.

## 2026-12-12 — Complete Windows 100k screen

[Run 48928463053](https://github.com/111ignore6/marketworld/actions/runs/48928463053)
used request V14-LAYOUT-WINDOWS-FULL-100K-20261212-01 at 3d26865,
source a0008b4. Artifact 16604492598, digest
`sha256:189037a1f1f29e3f31767d98d02fd8afdeab57c08d69ed87d64b4f188c9dc6a8`.
Summary SHA-256 `84e3d46c929c082198927b4af93b196e38709fc66898389d06387f09896527f7`.
[All 80 measurements](windows-100k-48928463053.csv) include both arms,
two repetitions per configuration, each with its own V8 reference.
The local archive includes request, raw pairs, summary and the CSV.

| Windows 100k measure | Default | Lab |
| --- | ---: | ---: |
| Configurations meeting 80% reduction twice | 13/20 | 20/20 |
| Reduction range | 64.955–86.494% | 80.847–86.714% |
| Maximum process peak RSS in bytes | 307,519,488 | 296,673,280 |
| Maximum sampled workspace in bytes | 123,522,393 | 106,832,362 |
| Median write actions/s | 6,348 | 6,311 |
| Median within-run group commit P95 in ms | 51.23 | 49.72 |
| Median within-run group commit P99 in ms | 59.55 | 58.55 |
| Median independent recovery in seconds | 10.73 | 10.62 |

State, business evidence and unchanged input/output bytes during verification
passed 80/80. The raw V8 chain head matched 40/40 default and 0/40 lab runs.
Lab checkpoint encoding differs and triggers the separate business evidence
comparison. Do not claim identical raw chains. Group percentiles refer to
commit batches, not individual actions. Summary medians describe this mix
only. Two repeats do not establish a performance ranking.

Long multi zstd-5 repeat 1 P99 rose from 89.87 to 1,082.11 ms, with SQLite
commit sync wall time increasing from 7.6 to 17.3 s. Repeat 2 measured
89.80 vs 87.07 ms. Attribution remains unresolved. The long resting
zstd-19 second repeat took 11.56 vs 10.56 s to recover. Retain both
regressions. Pilot [48945211894](https://github.com/111ignore6/marketworld/actions/runs/48945211894)
passed the screen provenance check on 2d10d91. The subsequent compact
ledger candidate is outside that proof.

## 2026-12-12 — Million long resting pilot, mixed attempts rejected

[Run 48945211894](https://github.com/111ignore6/marketworld/actions/runs/48945211894)
used 2d10d91 and zstd-5. In attempt 1 the second Windows job exited
during V8 generation. Runner file commands then reported a missing device
and diagnostics could not upload. Root cause remains undetermined.
Retrying only repetition 2 produced a passing cell, but the aggregator
correctly rejected combining attempts. These figures are diagnostics only.

| Repeat / attempt | Layout | Write actions/s | Commit P95 ms | P99 ms | Recovery s |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 / 1 | Default | 2660.23 | 111.29 | 164.22 | 236.18 |
| 1 / 1 | Lab | 2656.06 | 113.16 | 166.52 | 237.15 |
| 2 / 2 | Default | 2570.42 | 124.39 | 166.95 | 239.51 |
| 2 / 2 | Lab | 2563.71 | 123.17 | 170.06 | 239.60 |

Both layouts skipped the over-budget checkpoint and reduced storage by
83.835%. Maximum stage peak working sets were 347,246,592 / 349,458,432
bytes and sampled workspace maxima were 856,759,738 / 856,760,311 bytes.
No change to the 64 MiB budget, durability or same-attempt aggregation.
A fresh paired [pilot](https://github.com/111ignore6/marketworld/actions/runs/48966282445)
uses the same source.

## 2026-12-12 — Paired million pilot passed

[Run 48966282445](https://github.com/111ignore6/marketworld/actions/runs/48966282445)
at 2d10d91 passed both repetitions and the aggregate in one attempt.
Windows, 1,000,000 resting actions, long identifiers, zstd-5. All source,
recovery, evidence, chain, storage and resource gates passed per repetition.
File family reduction 83.835% for both arms. Maximum process peak working
set 354,775,040 bytes. Maximum sampled workspace 856,760,410 bytes.

| Repetition | Layout | Write actions/s | Commit P95 ms | P99 ms | Recovery s |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Default | 2573.89 | 115.84 | 166.51 | 239.44 |
| 1 | Lab | 2562.26 | 118.74 | 168.41 | 239.83 |
| 2 | Default | 4189.97 | 70.94 | 110.32 | 165.89 |
| 2 | Lab | 4175.11 | 70.80 | 111.59 | 167.08 |

Both layouts skipped the oversized checkpoint. This does not distinguish
their checkpoint encodings, demonstrate a sub-60-second recovery or establish
5,000 actions/s. Pilot coverage does not count towards the 20 batch IDs.

## 2026-12-12 — First matrix failures at 2d10d91

[Long mixed zstd-5](https://github.com/111ignore6/marketworld/actions/runs/48976019347)
failed lab verification twice. The reference and default skipped the
over-budget checkpoint at head 1,000,006. Lab wrote a checkpoint and
finished at 1,000,008. A new paired run checks a skipped reference against
the actual V8 head and absence of checkpoint markers before matching that
schedule. No skipped checkpoint is counted as an encoding success.

[Long matched zstd-5](https://github.com/111ignore6/marketworld/actions/runs/48976024604)
failed both repetitions at 1,031,210,251 and 1,031,210,246 workspace bytes.
The additional same-head failure was a projection bug. The verifier's
source-unchanged result was stored outside the individual arm and dropped by
the summary. Recomputing the projection restores the evidence check and
still rejects both workspace overruns. Original failures remain failures.

3626380 caps matched and multi seal prefixes at 60,032 pairs (469 groups of
256 actions) instead of 100,000 pairs at million scale. The smaller workload
screen does not exercise the cap. Commit group size and durability settings
are unchanged. Local targeted tests passed 136/136. The replacement
[Windows screen](https://github.com/111ignore6/marketworld/actions/runs/48988017560)
is required before a new paired pilot. Results from different sources cannot
be combined into a single matrix.

## 2026-12-13 — Verified offline copy and projection regression

The CLI copied all nine files of the saved 30-session world into a fresh
backup and restored to a separate path. Both verified at sequence 4,326,
tick 7,215 and state fingerprint
`d7d1bab22749dcb19748730176c59646b989b9e305d6de7c7c6dfe384ec0d78b`.
A wrong external digest, altered agent log, live sidecar, invalid database,
nested output or existing target failed without publishing a new result.
The 38 million certification tests include a reconstruction of the two
independent gates in failed run 48976024604. Verified alternate checkpoint
encoding cannot clear the workspace failure or a changed source.

## 2026-12-13 — Live operator resource readout

Local Windows HTTP service and separate supervisor, two concurrent workers.
The short two-agent V10 run completed while the other worker timed out.
The operator collected 11 live HTTP samples. The final registry observation
reported 47 supervisor samples and 98,852,864 bytes peak tree working set.
Final CLI and HTTP resources agreed, both evaluations agreed, and the
eight-event audit chain was intact. All 131 local control tests passed.
The updated OpenAPI types passed TypeScript strict checking.

## 2026-12-13 — Independent head binding and recovery timing

Product be47bf2 and certification c7b6106 separate the immutable V8 head
from the independent reader's candidate head. Writer and reader must agree,
and the online sequence must match V8. The default arm still needs the
original head. Both old pilot reports (48966282445) pass the projected
gates. Both matched failures (48976024604) retain the default and overall
workspace violations. This is a diagnostic replay only. The frozen reports
were left untouched.

Product-only checkpoint experiment against ed5a693, Windows CPython 3.14.
Use test_state_stream._build("resting", 10000, 17), include the journal,
restore without consuming the input and check each full export outside the
timer. After two warmups, alternate forward and reverse order for 12 rounds,
collecting garbage before each restore. Changed string-key validation and
skipped heap construction for already ordered single-price queues.

| Implementation | Median ms | Peak incremental Python bytes |
|---|---:|---:|
| Updated reference | 75.91 | 4,978,067 |
| Previous compact | 91.71 | 1,584,127 |
| Updated compact | 82.83 | 1,583,887 |

Median paired ratios were 0.916 vs previous compact and 1.103 vs updated
reference. Separate tracemalloc passes exclude input and interpreter memory.
A trial change to reservation overflow reads showed no consistent benefit
and was dropped. Compact selection remains opt-in. These changes are outside
the frozen Windows screen and require fresh measurements before promotion.

Offline triage of downloaded Windows artifacts is available with
`python -m marketworld.benchmarks.million_diagnostics <run-directory> ...`.
It separates run attempts, retains the recorded failure stage and status,
and reports the current projection alongside the original gates. For
48976019347 both repeats terminated at verify-v14-lab. No performance
measurements were inferred from those incomplete runs. Only the pinned
workflow can establish certification.

## 2026-12-13 — Windows x64 portable 30-session trial

ZIP built from 9b47627, 20,818,409 bytes, SHA256
`bcbad5e92b8fc2028eeb856e229956e6666cb566dd89d8bed3c38865749427c3`.
Used the bundled runtime from the extracted app, system-only PATH, invalid
PYTHONHOME and an external data directory containing Chinese characters
and spaces. Local Windows, no whole-machine network isolation. The launcher
smoke verified 212 receipts and 53 fills, generated HTML, restored a backup,
checked the database digest and ran independent recovery. Two separate
launches of ce3486f kept the earlier report unchanged. The 9b47627 change
selects UTF-8 for redirected CLI output. Smoke tests used --no-open.

The separate bundled thirty_sessions workload took 142.3293 s wall and
19.03125 s CPU. Process peak working set was 291,868,672 bytes. Across 299
samples, workspace peaked at 10,495,851 bytes. 480 rounds, 3,840 receipts,
960 trades and 1,920 private records passed the workload checks. The state
and deterministic result fingerprints matched the 228 s development run.
Reopened the database read-only and independently checked five metrics per
participant from 482 samples each. Database hash unchanged. No inference,
overnight simulation or claim of a causal speedup between hosts or runs.

## 2026-12-13 — Windows screen 48988017560 and pause

[80 observations](windows-100k-48988017560.csv) from 3626380, marker d8a28a5,
pinned on 1f235a7. Lab cleared the space gate 40/40, default 26/40.
All independent states, semantic comparisons and source/candidate integrity
checks passed. Default raw evidence matched 40/40. Lab raw evidence differed
40/40 with alternate checkpoint encoding. Lab median savings 85.139%,
6,119.684 actions/s, group P95/P99 medians 53.349/61.757 ms, recovery
10.336 s. Lab maximum RSS 296,701,952 bytes and sampled workspace
106,832,363 bytes. The local archive SHA256 is
`d39a0ec7dee03e90352b63cfa5c573a97537ff3d9cce5475d072f6afc679a701`.

Windows quality 49006142239 at 516fd0a passed 1,453 tests with 47 skips
and one warning. The packaged runtime received WSAEACCES 10013 before
the successful demo and restore. This covers application-scoped denial.
Certification branch quality is deferred to the Windows pilot workflow.
No pilot was dispatched at pause.

## 2026-12-13 — Windows million pilot on 1f235a7

[Run 49072870185](https://github.com/111ignore6/marketworld/actions/runs/49072870185)
passed Windows quality, pinned proof, both repetitions in attempt 1 and
aggregation. Reprojecting the downloaded stages found zero failed gates.
The local ZIP containing both raw reports and the summary has SHA256
`a5b18cf592de24518547903de80796c572160b0dc303a2152604353f020d2b3f`.

Resting, long IDs, zstd-5, one million actions. Each file family used
90,460,160 of 559,611,904 V8 bytes (83.835% reduction). Both repetitions
skipped checkpoint creation because the reference exceeded its budget.
These observations cannot distinguish checkpoint encodings.

| Repeat | Layout | Actions/s | Recovery s | Group P95 ms | Group P99 ms |
|---|---|---:|---:|---:|---:|
| 1 | Default | 2832.09 | 215.21 | 121.76 | 237.47 |
| 1 | Lab | 2686.58 | 213.36 | 129.23 | 230.88 |
| 2 | Default | 2609.18 | 236.60 | 117.79 | 166.69 |
| 2 | Lab | 2543.06 | 236.26 | 122.06 | 168.08 |

Maximum stage RSS and sampled workspace in bytes were 350,765,056 and
856,759,007 in repeat 1, then 349,839,360 and 856,760,094 in repeat 2.
Neither the 5,000 actions/s nor the 60 s recovery stretch target was met.
This pilot contributes no batch cells toward the 40 required repetitions.

## 2026-12-13 — Long IDs, zstd-5, source 1f235a7

[Matched 49081520765](https://github.com/111ignore6/marketworld/actions/runs/49081520765)
passed both repeats and aggregation. The default and Lab file families saved
81.381% and 86.520% respectively. Reprojection found no gate failures.
Maximum stage RSS was 359,407,616 bytes. Sampled workspace was 899,478,446
and 899,478,197 bytes, down from the earlier failure at 1,031,210,251 bytes.

| Repeat | Layout | Actions/s | Recovery s | Group P95 ms | Group P99 ms |
|---|---|---:|---:|---:|---:|
| 1 | Default | 1520.60 | 205.69 | 229.57 | 289.00 |
| 1 | Lab | 1471.30 | 206.12 | 243.50 | 368.34 |
| 2 | Default | 1856.99 | 158.31 | 182.49 | 264.42 |
| 2 | Lab | 1904.55 | 158.65 | 182.89 | 258.76 |

[Mixed 49081524086](https://github.com/111ignore6/marketworld/actions/runs/49081524086)
failed both Lab verifications. Both V8 and Default ended at sequence 1,000,006.
Lab skipped the explicit checkpoint but advance_run had already appended
one at 1,000,007. The archive of matched reports and mixed failure stages
has SHA256 `ae7ba7269a6567944729cf7e9a5e0729757b7c8b0cb516f16fd53122757ff96d`.

576 mixed pairs reproduced 1,014 vs 1,013 under a simulated V8 budget
failure. The fix checks V8 head and marker absence before advancing, aligning
automatic and explicit checkpoint decisions. The reproducer now verifies
identical raw heads and independent recovery. Normal manager defaults remain
unchanged. Product 9e86472 passed 149 targeted tests and Windows CI 49092001739.
Certification source 5941d58, marker 7aa91e9, Windows CI 49092073348.
The new screen 49092073346 must pass before repinning. No older pilot or
batch counts toward the new source.

## 2026-12-13 — Post-fix screen and pilot

[80 observations](windows-100k-49092073346.csv), source 5941d58,
marker 7aa91e9, screen 49092073346. Default cleared the size gate 26/40
and Lab 40/40. State, semantic evidence and source and candidate byte
integrity passed for all 80. Lab medians were 85.139% savings, 6,285.54
actions/s, 51.523 ms P95, 64.190 ms P99 and 9.947 s recovery. Lab peak
RSS reached 296,370,176 bytes and sampled workspace 106,832,365 bytes.
Local ZIP SHA256 `b36d0af02c5b125487f7c6ba282d656534bd3eecb2aa0c9a7fa4b0887f2fb9f9`.

[Windows pilot 49110221214](https://github.com/111ignore6/marketworld/actions/runs/49110221214)
at ad196f6 passed Windows quality, provenance, both repetitions in attempt 1,
and aggregation. Recomputed stage gates passed. Each layout saved 83.835%.
Maximum stage RSS 351,191,040 bytes, sampled workspace 856,760,532 bytes.
The 60 s recovery and 5,000 actions/s stretch goals remain unmet.

| Repeat | Layout | Actions/s | Recovery s | Group P95 ms | Group P99 ms |
|---|---|---:|---:|---:|---:|
| 1 | Default | 2538.13 | 240.84 | 123.15 | 169.61 |
| 1 | Lab | 2548.12 | 240.90 | 125.92 | 173.59 |
| 2 | Default | 2910.81 | 222.16 | 104.78 | 152.97 |
| 2 | Lab | 2909.21 | 218.58 | 103.96 | 155.05 |

## 2026-12-14 — Windows million matrix ad196f6

[Per-arm measurements](windows-million-ad196f6.csv) include the peak across
all stages of each repetition in both arm rows. Mixed long zstd-5
[49120497854](https://github.com/111ignore6/marketworld/actions/runs/49120497854)
passed twice with identical raw heads at sequence 1,000,006. Both Lab
runs skipped checkpoints to match the reference. Matched long zstd-5
[49120502079](https://github.com/111ignore6/marketworld/actions/runs/49120502079)
passed twice with actual alternate checkpoints at sequence 1,000,007,
different raw heads but equivalent semantic evidence. Both batch summaries
passed. Recomputed stage checks agreed. The pilot is excluded from this CSV.

Resting short zstd-5 [49132707572](https://github.com/111ignore6/marketworld/actions/runs/49132707572)
passed both repetitions and aggregation. Both layouts saved 82.919%.
Independent recovery took 140.06–165.73 seconds. At pause, multi long
zstd-5 (49134930745) and cancel long zstd-5 (49139879606) were running.
Check their results and pinned artifact validity before resuming.

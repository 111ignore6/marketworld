# MarketWorld 接管审计报告

**审计日期：** 2026-12-08（Asia/Shanghai）
**审计对象：** 仓库 `111ignore6/marketworld` 及其本地工作区
**权威代码线：** `D:\aiuser\DeepSeekharness\benchmark\MarketWorld-next-stage`，分支 `work/next-stage-observatory`，HEAD `f285b092044f1d77f4bf9e93ccaef5187f74856e`
**审计方式：** Git 状态与历史、GitHub API（分支/PR/Actions/artifact）、文档交叉核对、本地代码阅读、本地测试运行。文档宣称与实际状态不一致时，以代码和运行产物为准。

本报告回答三个问题：今天真正能跑的是什么，哪些只是实验原型，下一步该先动哪一块。计划中的功能一律不算完成。

---

## 0. 两个必须先纠正的前提

接管指令给出的本地路径与分支，与当前实际开发线不一致。核对如下。

**路径 `D:\aiuser\DeepSeekharness\benchmark\MarketWorld` 不是本项目当前的开发线。**
该目录没有配置 remote，HEAD 为 `200c3b4`，该提交及父提交在 GitHub 上都查不到（API 返回 422）。最后一次活动在 2026-11-28，之后停更。仓库自己的基线文档 `docs/NEXT_STAGE_BASELINE.md` 第 25 行已把它登记为「另一份无法映射到 GitHub 历史的脏工作区」，要求原样保留。它有 14 个已修改文件和约 30 个未跟踪文件，本轮没有触碰，也没有删除。

**当前开发线在 `MarketWorld-next-stage`。** 这是 `111ignore6/marketworld` 的克隆，分支 `work/next-stage-observatory`。审计开始时本地 HEAD 落后远端 20 个提交（本地 `84066a0`，远端 `f285b092`）；已用 `git merge --ff-only` 快进到远端，工作区保持干净。

```
本地 HEAD 84066a0  →  远端 f285b092（快进 20 个提交）
git rev-list --left-right --count HEAD...FETCH_HEAD  →  0  20
```

git 的 `origin` fetch refspec 只覆盖 `refs/heads/work/backend-preview`，因此 `origin/work/next-stage-observatory` 这个本地跟踪引用是**过期**的（指向 `2103db6`）。任何用该引用判断「本地领先远端」的结论都会错，必须以 `FETCH_HEAD` 或显式 fetch 后的新引用为准。这一点在本轮审计中实证过一次误判。

---

## 1. 仓库拓扑

`benchmark\` 下有四个互不相同的克隆，容易混用。

| 目录 | 角色 | 分支 / HEAD | 状态 |
|---|---|---|---|
| `MarketWorld-next-stage` | **当前开发线** | `work/next-stage-observatory` / `f285b092` | 488 个跟踪文件，1023 个提交，领先 `main` 1022 个提交；工作区干净（3 项未跟踪） |
| `MarketWorld-v10` | 旧克隆 | `work/backend-preview` / `38560066` | 435 个提交历史，未使用 |
| `MarketWorld` | 无法映射的脏工作区 | `main` / `200c3b4` | 无 remote，11-28 停更，14 改 + 约 30 未跟踪 |
| `MarketWorld-pr-v14-workflow` | PR #7 的干净仓库 | `codex/register-v14-layout-million-workflow` | 仅 2 个提交，只用于工作流注册 |

`main` 与开发分支有共同祖先 `acad050d`（“initialize clean MarketWorld repository”）。`main` 只有 2 个提交，内容仅 `README.md` 与 `.github/workflows/v14-layout-million-certification.yml`。产品代码、测试和文档全部只在 `work/*` 分支上。

**这意味着 `main` 目前不是可交付分支。** 任何「合并到 main」的发布动作都会一次性引入 488 个文件，不能当作常规小改动处理。

---

## 2. 今天真正完成、可实际使用的部分

以下每项都有对应的 CI 运行或有可复现命令，不是文档声明。

1. **单 run 可信本机 Backend Preview。** `marketworld preview` 能创建并启动一个本地实验，绑定 loopback，通过 HTTP 接入两个独立 participant 客户端，写入 SQLite，服务关闭后做独立恢复与完整性检查，重启后比对参与者可见状态。已由质量 CI 在 Ubuntu 与 Windows 上前后的安装包 Demo、恢复检查验证。
2. **确定性市场核心。** 整数逻辑时钟与离散事件内核、价格-时间优先订单簿（惰性撤单 + 有界过期压缩）、多标的共享现金与持仓账本、预约预检、幂等键从durable timeline 解析。
3. **持久化与恢复。** WAL + 外键 + 中心化 SQLite 配置；参与者动作与回执在同一事务提交；SHA-256 哈希链时间线；重启时校验哈希链、按原始时间线顺序重建、逐字段比对动作回执。这是确定性重放，不是每个动作的全状态快照。
4. **原生 V14 Lab 路径的 Windows 全量 100k 筛查已通过。** Run `47784325089`：20 个配置 × 2 次重复，40 组配对、80 份原始认证，Lab 20/20 组达到相对 V8 文件族缩减 80%，Default 13/20；80 份全部保留语义等价、独立状态一致与源字节未变。
5. **统计与资源观测 CLI。** `marketworld-observatory`、`marketworld-resource-growth` 能校验来源 hash、配对重复、输出分层描述统计与 bootstrap 区间，并在 P99 样本不足时给出警告。

---

## 3. 只有实验原型的部分

- **V14 / V16 存储候选。** 通过 100k 筛查不等于通过百万认证，也没有集成进 Preview。当前 Preview 仍走 V10。
- **`lab-reservation-history-v1` 检查点布局。** 是 V14 Lab 用的检查点表示，单独不能替代 API 网关、run 生命周期、事务层、journal、恢复管线。
- **字典编码 / 按需锚定证据（HMAC/MMR）。** 有隔离锚点和 codec，生命周期、密钥托管、中断恢复、完整审计都未认证。
- **Rust block kernel。** 本机从未编译，`D:\Rust\target` 为空。
- **DuckDB / LMDB / rocksdict 可选路径。** CI 跳过的 46 项里包含它们，不能记作通过。
- **统计分析结论。** 每组只有两次重复，只能作探索性证据，不足以支撑稳定排名。

---

## 4. 尚未实现（产品缺口）

后端 P0 全部缺失，这是「实验」与「产品」之间的分界：

- Run Registry、多 run 服务端生命周期、调度器、Worker Manager、Storage Adapter、Artifact Manager、Recovery Manager、Evaluation Service、Audit Service。
- 前端无法创建或启动实验。
- 没有远程认证、会话、TLS 部署边界、CSRF/Origin 防护策略（loopback Preview 只有本机一次性 bootstrap capability）。
- 没有不可信 Agent 的 OS 级进程、文件、网络、资源隔离与硬配额。
- 没有对外 SDK、公开参赛协议、排行榜与合规的多维评分。
- 没有 Windows 下载即用的安装与运维形态。

---

## 5. 当前性能数据

三次百万动作 run 都是同一条件：1,000,000 durable actions（= 500k fills）、matched 负载、long ID、Linux、V10 路径。**只保留这三个独立观测，不合并、不外推到 Windows。**

| 指标 | 第 1 次 `46614923134` | 第 2 次 `46636191125` | 第 3 次 `46703524748` |
|---|---|---|---|
| V8 文件族 | 331.878 MB | 331.878 MB | — |
| 冷归档 | 71.276 MB | 71.284 MB | — |
| V9 保留 | 147.444 MB | 156.336 MB | — |
| V10 保留 | 132.981 MB | 139.284 MB | 139.293 MB |
| 网关吞吐 | 4091 /s | 3324.72 /s | 4290 /s |
| V8 / V9 / V10 恢复 | 88.54 / 129.05 / 137.40 s | 49.28 / 68.04 / 1233.61 s | 31.98 / 47.43 / 47.10 s |
| V10 构建 | — | 1041.28 s | 33.31 s |
| 采样 lab 峰值 | 1.484 GB | 1.031 GB | 1.031 GB |
| 最大阶段 RSS | 314.09 MB | 284.94 MB | — |

第 2 次 V10 恢复 1233.61 s 与构建 1041.28 s 是已定案的规模回归（未分析 SQLite 上每 128 键批次全索引扫描，修复提交 `1bd46ec7`），第 3 次已端到端恢复。这三行数字不可当作「稳定趋势」，恢复时间的波动同样明显。

100k 层面的配对结果（Run `47784325089`，Windows，40 组配对）：Lab 文件族在每一对里都更小，等权平均相对缩减 15.6%，中位数 10.9%；写入吞吐没有稳健优势（配对相对变化中位数约 0）；恢复大致持平。效应集中在 long ID，short ID 改善更小。

---

## 6. 存储表现与门槛

| 候选 | 相对 V8 文件族 | 结论 |
|---|---|---|
| V14 Lab（原生路径，100k，Windows） | 20/20 组 ≥ 80% | 通过筛查，未通过百万认证 |
| V14 Default（同运行） | 13/20 组 ≥ 80% | 未达标 |
| V14 Lab（旧源 SHA 的 100k） | 40/40 组 ≥ 80% | 历史基线，不适用于当前原生路径 |
| V14 Default（旧源 SHA） | 26/40 组 | 未达标 |
| V10 `run_slot`（100k long） | 79.28% | 差 484,967 B，且未过在线全生命周期认证 |
| 弱单元重复检查点候选（100k） | 18,550,784 B ≈ 74.33% | 差 4.10 MB，已归档 |

现有认证门槛：文件族 ≤ V8 的 20%、RSS ≤ 1 GB、workspace ≤ 1 GB、完整性与独立恢复必须通过、durability 不得放宽。截至本轮，**没有任何存储格式通过这些门槛并完成百万认证**。

---

## 7. 已知瓶颈

1. **SQLite 提交同步是主成本。** 三轮 profile 显示 `sqlite_commit_sync` 占观测 wall time 的 84–86%。尚未把成本细分到 fsync、锁等待、WAL 检查点。
2. **恢复的四段成本。** 历史交易 journal 重建、RangeBlock 解码、市场状态物化、哈希链验证。最近的热路径改动（减少事件字段重复投影、去掉空成交临时列表）只有语义回归，**没有同 SHA 的端到端 A/B**，不能声称已提速。
3. **吞吐量级。** 网关在 3.3k–4.3k 动作/秒量级；30 秒完成百万动作的目标远未达到。
4. **资源门槛未全过。** 采样 lab 峰值 1.03–1.48 GB 已接近或超过 1 GB 线；long ID Linux 曾有 1 GB workspace 超限的历史记录。
5. **不可比实验过多。** 不同机器、不同 SHA、不同规模的数据混在一份文档里，读的时候必须逐条看条件。

---

## 8. 架构与工程风险

1. **认证器把代码边界钉死了。** `validate_screen_source_compatibility` 要求当前 SHA 是 screen SHA 的后代，且两者之间的差异只允许出现在 6 个固定路径（百万认证器、其工作流、marker、README、两个测试文件）和 `docs/` 下。任何对 `src/marketworld/{market,storage,runs,api}/**` 的改动都会让认证直接拒绝运行。这保证了「测的就是要交付的代码」，代价是**必须先把代码改完、再冻结 screen、再认证**。当前 `53a8d68d..f285b092` 的差异恰好只落在允许集合内，所以本轮 pilot 才能派发。
2. **一次 screen 有有效期。** 固定的 summary 摘要、artifact id/digest 都写死在代码与工作流里；artifact 默认保留 7–14 天（`16058775142` 于 2026-12-14 过期）。过期后必须重跑 screen 并更新钉子，否则认证链断裂。
3. **PR 积压。** 12 个 PR 中只有 3 个已合并（#8 #9 #10），其余 9 个是 draft，包括最大的 #6（559 commits / 379 files，目标分支 `work/timeline-layout-lab`）。这些草稿长期挂着，任何一次大重构都会让它们冲突到不可合并。
4. **`main` 不是交付分支。** 见 §1。产品代码在 work 分支上累积了 1022 个提交，没有发布形态。
5. **单写者 + loopback。** Preview 只支持一个进程、一个 worker、一个 SQLite writer、本机访问。这是有意的边界，但它决定了「多实验」必须先做控制面，不能靠加进程解决。
6. **本地还有一个未收复的工作区。** `benchmark\MarketWorld` 那 14 个修改和约 30 个未跟踪文件没有来源比对，既不能直接提交，也不能直接丢弃。

---

## 9. 本轮已执行

- 快进 `MarketWorld-next-stage` 到远端 `f285b092`，确认工作区干净。
- 核对 screen 兼容性链路：`53a8d68d` 为 screen 源，`47784325089` 成功，artifact `16058775142` 存在，摘要 SHA256 与代码常量一致；本地跑通 `validate_screen_source_compatibility` 前置校验。
- 确认百万 Pilot **此前从未成功运行**：该工作流历史只有一次运行 `47868395336`，27 秒在 branch-guard 失败，原因是有人从 `main` 派发了它（`refs/heads/main` ≠ `refs/heads/work/next-stage-observatory`）。这不是认证失败，是派发参数错误。
- 从 `work/next-stage-observatory` 派发 Pilot：Run [48070242503](https://github.com/111ignore6/marketworld/actions/runs/48070242503)，配置为 resting / long / zstd-5 / 两次重复，Windows 矩阵。`branch-guard` 与 `verify-pinned-screen` 已通过，两个 certify job 在执行。

---

## 10. 下一阶段优先级

按依赖排序，不按兴趣排序。

1. **等 Pilot 结果。** 通过则进入 20 配置百万矩阵；失败则按失败阶段定位根因，不放宽门槛。
2. **20 配置百万矩阵。** 5 workload × 2 ID profile × 2 codec，每配置两次重复，Windows 优先，同一 SHA、同一数据生成方式、同一 durability。逐个 batch 派发，受控并发，最后用 `full-aggregate` 汇总。
3. **存储定型文档。** 用矩阵结果写一份可执行的选型结论：保留哪个格式、淘汰哪个、各自适用条件、未证范围。
4. **Backend P0。** Run Registry + 生命周期 + 调度 + 隔离 + 产物管理，先在 Windows 单机多实验跑通。这是从实验平台变成产品的关键一步，且不受存储认证的代码冻结约束，可以并行在独立分支推进。
5. **Benchmark 体系。** 统一参赛协议、Python SDK、确定性场景、多维独立评分。
6. **Windows 产品化。** 下载即用、程序与数据分离、备份恢复、资源监控、稳定 OpenAPI。

具体排期、阶段门与交付定义见 [NEXT_STAGE_MASTER_PLAN.md](NEXT_STAGE_MASTER_PLAN.md)。

# MarketWorld 总规划（接管后）

**制定日期：** 2026-12-08
**适用范围：** 从当前代码线 `work/next-stage-observatory`（`f285b092`）起，到 Windows 可交付后端 + 完整 Benchmark 产品
**维护方式：** 本文件是唯一的阶段总规划。进度写在这里，实验证据写 `NEXT_STAGE_BASELINE.md`，状态表写 `PROJECT_STATUS.md`，不再新增平行报告。

---

## 2026-12-12 长期验收目标

2026-12-13 起仅验收 Windows。暂停其他平台的适配、测试和性能认证，保留历史数据。

P1 到 P5 全部达到出口条件后才结束。产品集成在 `work/product-integration`，
认证在 `work/next-stage-observatory`。每个阶段记录当前代码、测量机器、通过项、
失败项和未运行项。小样本仅供诊断。正式发布和修改 main 仍需单独决定。

P1 逐格记录组提交吞吐、P95/P99、封存与独立恢复开销，核实紧凑恢复的时间和
内存取舍。P4 独立复算总收益率、最大回撤、周期波动率、下行偏差和正收益周期占比。
P5 补充完整的 30 个模拟交易日约 1 小时实测，报告交易日长度、决策频率、参与者、
行动数量和墙钟时间，避免将压缩空闲时间当成有效吞吐。

## 0. 不变量

下面六条在任何阶段都不能被阶段性目标推翻。违反其中一条的「通过」不算通过。

1. durability 不降级：SQLite DELETE / FULL 与既有同步语义不因性能目标而放宽。
2. 证据不裁剪：哈希链、完整回执、独立恢复、源字节不变这四项检查不省略、不抽样。
3. 门槛不调松：文件族 ≤ V8 的 20%、RSS ≤ 1 GB、workspace ≤ 1 GB 维持不变。失败就定位根因，不改阈值。
4. `main` 在发布决定之前不动。业务代码不进 `main`，发布走单独评审。
5. 实验数据不混：不同机器、不同 SHA、不同规模、不同 durability 的数据不合并统计。
6. 角色分离：Profiler 与性能测量不同轮次；性能结论只认同一 SHA、同一负载、同一耐久性的对照。

---

## 1. 阶段划分与阶段门

每个阶段只有一个出口。出口条件全部满足才算通过，未满足就停在该阶段，不并行开下一条主线。

### P1 — 百万级存储认证（进行中）

**入口**　[Windows 100k 全矩阵](windows-100k-48988017560.csv) 已完成，候选 20/20、默认 13/20。认证提交 `1f235a7` 已绑定 `3626380` 的筛查证据。已复核制品有效期和摘要，已通过 [Windows pilot 49072870185](https://github.com/111ignore6/marketworld/actions/runs/49072870185)。

| 出口条件 | 现状 |
|---|---|
| Pilot 通过（resting / long / zstd-5 / 2 重复 / Windows） | [48966282445](https://github.com/111ignore6/marketworld/actions/runs/48966282445) 旧版同轮双重复及汇总通过，当前版本双重复和汇总均通过 |
| 20 配置矩阵完成（5 workload × 2 ID × 2 codec，每配置 2 重复） | 首轮长 ID mixed 和 matched 均失败，修复后 [重新筛查](https://github.com/111ignore6/marketworld/actions/runs/48988017560)，已通过。matched 49081520765 通过，mixed 49081524086 两次多写自动检查点。修复后重跑 [筛查 49092073346](https://github.com/111ignore6/marketworld/actions/runs/49092073346)，须重新认证 |
| 汇总报告含 Correctness、恢复、文件族、RSS、workspace、写入性能 | 未开始 |
| 全部配置与门限的逐项通过 / 失败清单 | 未开始 |

**Pilot 与矩阵的失败处置：** 失败的 job 保留 artifact 与日志；按失败阶段分类（建库、写入、封存、恢复、汇总、资源门），先定位到具体阶段，再决定修代码还是修实验设计。同一根因最多三次差异化修复，仍不通过就记录阻塞证据、转去做不受影响的阶段，不把整条线卡死。

### P2 — 存储架构定型（依赖 P1）

**产出：** `docs/STORAGE-DECISION.md`，一份可执行结论，不是综述。

必须回答：保留哪个格式作为默认、哪个作为可选布局、哪个淘汰、各自适用条件、以及**没有证到什么**。判据只有矩阵结果和既有正确性证据。没有性能证据的整体重写（Rust / C++ / RocksDB / LMDB / DuckDB）一律不做；确有 Python 热点时，先给出同输入、同输出、同正确性标准的对照。

### P3 — Backend P0（可与 P1/P2 并行，独立分支）

**目标：** Windows 单机多实验的完整控制面，从「可信操作员初始化一个 run」变成「可创建、调度、查询、终止、恢复多个实验」。

交付范围：

- Run Registry（持久化注册、唯一 ID、配置与来源记录、幂等创建）
- Run Lifecycle（创建 → 排队 → 运行 → 暂停/恢复 → 终止 → 存档，含失败态）
- Scheduler（串行与受限并行、资源配额、排队而非直接拒绝）
- Worker Manager（进程边界、退出码与超时归类、崩溃不传染）
- Storage Adapter（每 run 独立数据库目录，不共享 writer）
- Artifact Manager（产物归档、校验、清理策略、manifest）
- Recovery Manager（服务重启后状态还原与不可恢复标记）
- Evaluation Service（结果读取、多维独立指标计算）
- Audit Service（操作审计、幂等动作记录）

出口条件：多实验并行不互相污染；单实验失败不影响其他实验；服务重启后运行态可恢复或明确标记为中断；重复请求幂等；API 来自运行时 OpenAPI，前端据此生成类型。

2026-12-12 本机控制面 130 项测试通过，含暂停期间调度器异常退出、工作进程
清理和审计验证。中断后重启命令，任务内部断点由工作进程负责。

### P4 — Benchmark 体系

- 统一参赛协议（HTTP / JSONL 两条通道，版本化）
- Python SDK（最小依赖，可离线跑通一个示例）
- 确定性场景与可复现种子
- 多维独立评分（先各自定义清楚，不急于综合分）
- 隐藏测试集与防数据泄漏审查

出口条件：外部参赛者按文档即可接入并跑完一轮；同一场景同一决策序列产出同一结果；评分可复算。

2026-12-12 进度。JSONL v1.1 / v2.1 与 HTTP 共用回执过滤。两套示例在 Windows
完成 8/8 次隐藏种子试验。8 份数据库只读复算与原始指标一致，另以 50 位十进制算术交叉验证五项指标。独立标准库客户端两套协议 4/4 试验完成，仍待隔离主机验收。
[操作说明](scenario-events.md#private-seed-splits)

### P5 — Windows 产品化

2026-12-12 本机便携包通过双客户端演示、关闭后备份和恢复校验。
30 个交易日双客户端基准用时 228.00 秒，进程峰值工作集 286,203,904 字节。
2026-12-13 完成离线工作区备份、摘要核验、还原、实时资源查询和 HTML 报告生成。
便携包 `9b47627` 在 Windows 上独立复跑 30 日用时 142.33 秒，3,840 份回执及双方五项指标核验通过。仍待干净 Windows 断网验收。

- 下载即用，不要求预装数据库或运行时
- 程序目录与数据目录分离，可备份、可恢复
- 启停简单、失败有明确错误码与日志
- 资源监控与实验报告读取
- 稳定 OpenAPI 契约 + 前端集成文档

出口条件：在一台干净的 Windows 上从零安装到跑完一个实验，全程不查源码。

---

## 2. 分支与代码冻结策略

认证与业务开发在结构上会互相打断，所以分两条轨道。

**认证轨道（`work/next-stage-observatory`）：** 认证器要求 screen SHA 之后只允许改动 6 个固定路径和 `docs/`。因此该分支在认证窗口内**只接受**文档、认证器、认证工作流、marker 的改动。要改 `src/marketworld/{market,storage,runs,api}/**` 就必须结束当前认证窗口，重新跑 screen，更新钉子。

**产品轨道（`work/backend-p0`）：** Backend P0 从 `work/next-stage-observatory` 拉出，允许改 `api`、`runs`、新增控制面模块。这条轨道不做百万认证，只跑质量 CI 与集成测试。P1 完成后，把认证过的存储路径合回产品轨道，而不是反过来。

**合并规则：** 阶段任务完成 → PR → 评审 → 合并。不直接推 `main`。合并前必须有一次 Windows 质量 CI 通过。

---

## 3. 统计与证据规范

这些是从既有多轮实验里踩出来的，不是教科书复述。

1. **两次重复只能作探索性证据。** 报告里写清样本量，不给排名结论。
2. **CV 只在满足条件时报告**（正量纲、均值远离零、分布不严重偏斜）。否则报 MAD / IQR / 中位数。
3. **Bootstrap 不创造新样本。** 它给的是同一批观测的不确定性区间，不是独立重复。
4. **运行级尾延迟不是请求级尾延迟。** P95/P99 必须写清统计单元是 run 还是 request。
5. **配对比较优于跨组均值比较。** 同配置的两次重复先配对，再聚合。
6. **原始数据必须保留**：request、report、artifact 三者都要能从 run ID 追溯。
7. **失败用例计入覆盖度。** 只统计成功的格会把「跑挂的」变成「不存在的」。

---

## 4. 风险与缓解

| 风险 | 触发条件 | 缓解 |
|---|---|---|
| 认证 artifact 过期 | `16058775142` 于 2026-12-14 过期 | 在过期前完成 pilot + 矩阵；过期则重跑 screen 并更新钉子 |
| 认证窗口被业务改动打断 | 有人在认证分支改 `src/marketworld/api/**` | 产品改动走 `work/backend-p0`；认证分支设定冻结点 |
| 工作流成本失控 | 20 个 batch 并发派发 | 逐 batch 派发，用 concurrency group 串行，单次完成后再下一个 |
| PR 长期悬挂冲突 | 9 个 draft PR 已积压 | 每个阶段结束时就地收敛或关闭过时 PR，不新增平行草稿 |
| 本机内存不足 | 可用物理内存 < 1.5 GB | 大规模实验只在 CI 跑；本机只跑定向测试 |
| 仪表读数错误 | 用到过期 git 引用、被 Windows 同名程序劫持的 `find`/`sort` | 判据尽量取原始来源（API、artifact、退出码）；命名命令带绝对路径 |

---

## 5. 进度记录

| 日期 | 阶段 | 事件 | 证据 |
|---|---|---|---|
| 2026-12-08 | 接管 | 快进到 `f285b092`，确认 screen 兼容链路，确认 pilot 从未成功运行 | 本报告 §9 |
| 2026-12-08 | P1 | 派发 Pilot Run `48070242503` | `branch-guard` + `verify-pinned-screen` 通过 |
| 2026-12-08 | P1 | Pilot 在 `generate-v8` 阶段失败，两个 Windows 重复都失败，未产出报告文件 | Run `48070242503` 作业日志 |
| 2026-12-08 | P1 | 合入失败诊断（阶段标签 JSON + worker failure artifact），`50cd0f3`；screen 兼容性复核 PASS | `tests/test_v14_layout_million_certification.py` 30 passed |
| 2026-12-08 | P1 | 重派 Pilot Run `48075636076` | `branch-guard` + `verify-pinned-screen` 通过，certify 执行中 |
| 2026-12-08 | P1 | 重派后两次重复仍失败，诊断 artifact 显示 `failure_type: OtherError`、`worker_exit_code: null`，异常文本按设计不外露 | Run `48075636076` 的 `v14-layout-diagnostics-windows-latest-r2-attempt-1` |
| 2026-12-08 | P1 | 本机 Windows 复现同阶段可通过：10k 44 s、100k 527.6 s / 455.9 MB 峰值 RSS / 72 MB 数据库 ⇒ 失败与规模相关，未定位于具体动作索引 | `D:\aiuser\_mwlab\genv8-100k.out` |
| 2026-12-08 | P1 | 根因定位：检查点 64 MiB 预算 vs 每动作 467.6 字节；100k 实测 46,758,968 B，首个超限动作数 143,521 | 本机 300k 复现得到同一 `CheckpointError` |
| 2026-12-08 | P1 | 修复 `9413e21`：`CheckpointSizeBudgetError` + 参考生成记录 `checkpoint_skipped` 而非中止；其余 `CheckpointError` 仍然中止 | 107 个检查点/认证相关测试通过；ruff 与 strict mypy 干净 |
| 2026-12-08 | P1 | 以 `9413e21` 为底座重发 Windows 100k screen（`V14-LAYOUT-WINDOWS-FULL-100K-20261208-01`） | Run `48093313136`，完成前无法重钉百万认证 |
| 2026-12-08 | P3 | 控制面首批：注册表/生命周期、子进程监督、产物管理、工作区锁、CLI、HTTP 路由，分支 `work/backend-p0`，PR #13 | 控制面 70 passed；全量（排除 `test_batch.py`）1153 passed / 49 skipped；ruff 与 strict mypy 通过 |
| 2026-12-12 | P1 | 产品代码 `92c54e1`，认证代码 `a0008b4`，请求 `3d26865`，Windows 100k 筛查已启动 | [Run 48928463053](https://github.com/111ignore6/marketworld/actions/runs/48928463053) |
| 2026-12-12 | P3 | 控制面新增动作幂等、进程树采样限制、暂停态恢复、独立评分、运行时 OpenAPI 与 TypeScript 类型 | Windows 真机回环验证见 NEXT_STAGE_BASELINE.md |

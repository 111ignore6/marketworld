# MarketWorld 研发进展与状态报告

**报告日期：** 2026-12-07（Asia/Shanghai）  
**仓库：** [`111ignore6/marketworld`](https://github.com/111ignore6/marketworld)  
**当前分支：** `work/next-stage-observatory`  
**报告基线：** `60960a7db29e72f6cde401e80bbb67df3a2ae569`（本地与 GitHub 远端分支一致）

## 概要

本轮工作持续推进 Backend Preview、恢复与并发写入性能诊断、存储候选验证及双平台 CI。最新提交已推送到 GitHub，Quality CI 在 Ubuntu 和 Windows 均成功。安装包 Preview Demo、独立恢复及真实 Uvicorn 三臂微型 smoke 均通过。

这代表当前代码通过了对应质量和集成检查，**不代表 V10/V14/V16 已完成百万级存储认证，也不代表 Benchmark 已达到公开、多租户参赛服务的产品状态**。V14/V16 仍是候选格式；恢复速度是否改善也没有足够的同 SHA 端到端 A/B 数据证明。

## 代码与 CI 交付

当前分支最近提交：

| 提交 | 内容 |
|---|---|
| `60960a7` | 将已知 `sqlite_write` 阶段加入严格 Profile 安全白名单；失败原因改用固定子原因枚举，避免泄露任意异常文本。 |
| `663cf36` | 加固 Uvicorn worker 失败处理：保留进程句柄至退出、限制停止/终止/等待过程，并使用安全错误标记。 |
| `8cc16bc` | 基于 V10 时间线证据重建 admission 实验输入。 |
| `7c42a04` | 修复 Uvicorn smoke 的响应处理与资源门控。 |

最新 [Quality CI #47757172265](https://github.com/111ignore6/marketworld/actions/runs/47757172265) 在 Ubuntu 和 Windows 两个平台均成功。日志筛查未发现真实 Uvicorn smoke 被 skip；工作流执行完整 `pytest -q`，因此本次 smoke 已通过。Windows pytest、已安装包的 Preview Demo、artifact 与恢复检查也通过。该工作流是质量/集成检查，不是百万级存储认证或大规模性能矩阵。

## 性能与存储证据

### V14 与 V16：100k 筛选，不是规模认证

最新完整 V14-layout 100k screen [#47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234) 覆盖 40 个平台/配置组，每组两次重复：

- `lab-reservation-history-v1` 布局达到相对 V8 文件族缩减 80% 的配置为 **40/40**。
- V14 默认布局达到该线的配置为 **26/40**。
- 该测试通过了进入带 default 对照的百万 finalist 实验的前置筛选；百万测试本身尚未完成，候选也未晋级正式格式。

此前 V14/V16 完整 100k 候选对照的 40 组描述性数据中，V16 的 actions/s 中位数约高 23%，写入与 seal 时间更短；V14 文件族中位数约小 10.8%。空间、速度各有取舍，而且仍有配置未达 80% 文件族缩减线。该数据只有两次重复/组，不能证明长期稳定排名或百万规模行为。细节见 [`NEXT_STAGE_BASELINE.md`](NEXT_STAGE_BASELINE.md) 与对应实验 JSON。

### V10 run_slot 结果

隔离副本实验中，run_slot 布局相对原 V10 文件小约 **11.87%**；但相对 V8 的文件族总缩减约 **79.28%**，仍未达到 80% 门槛，也没有通过在线全生命周期认证。它是有价值的候选观察，不是正式格式结论。 :codex-annotation{index="1" id="c8bd4a4b-25b8-4d4c-92db-d1420871662d"}

### 写入与恢复瓶颈

- 在线 HTTP batch writer 的小型配对实验曾测得相对同步模式吞吐中位数约高 38.5%；只有 3 个配对块，P99 样本不足，不能据此认定线上吞吐收益。
- SQLite profile 的三轮样本显示 `sqlite_commit_sync` 约占观测 wall time 的 84–86%。这定位了值得继续测量的阶段，但尚未把成本进一步归因到 fsync、锁等待或历史异常，也没有形成稳健的优化结论。
- 已知恢复成本集中于历史交易 journal 重建、RangeBlock 解码、市场状态物化及历史哈希链验证。最近恢复热路径改动尚缺同一代码 SHA 的端到端性能 A/B，故目前没有证据宣称恢复显著提速。

## Backend Preview 与 Benchmark 产品状态

Backend Preview 已具备可信本机单 run 使用路径：初始化并运行本地实验、通过 HTTP 接入两个独立 participant client、写入 SQLite、独立恢复、服务重启后核对状态与结果。最新 CI 重跑了已安装包 Demo 和恢复检查。

当前 Preview 仍有明确边界：

- 服务面向 loopback 与可信本地操作者；没有不可信参赛者的 OS 沙箱、硬性 CPU/内存/磁盘配额或远程访问安全模型。
- 多 run 注册与调度、公开参赛服务、完整排行榜和远程实验控制面仍未交付。
- Batch runner 有 trial 边界恢复和失败记录能力，但不提供任意 AI 进程的中途 checkpoint。
- 市场和信息源目前是可复现的合成场景；真实市场机制丰富度、对抗公平性与防数据泄漏能力仍需持续认证。

## 尚未完成的主要验收

1. **百万级存储认证：** 尚未完成最新代码上的完整跨平台矩阵。需要覆盖 Short/Long ID、matched/resting/cancel/multi/mixed、候选与 default、完整文件族、写入和尾延迟、封存/独立恢复、峰值 RSS 与 workspace，并记录所有失败配置。
2. **架构选择：** V14/V16 仍属候选；需要同源、交替顺序、足够重复的完整生命周期比较，再确定收敛路径。不得因 100k 前置筛选通过就升格格式。
3. **恢复优化：** 需要对哈希验证、journal 处理、解码和状态物化分别归因，并在不削弱完整性审计和独立恢复的前提下做端到端 A/B。
4. **Benchmark 产品化：** 多实验控制、运行中断恢复、资源隔离、实验来源追踪、稳定 SDK/API、独立多维评分和可复现实验报告仍需交付。
5. **架构整合：** PR #6 和分支历史整合仍需单独审查；本轮没有合并 PR #6，也没有改动 `main`。

## GitHub、隐私与工作区说明

- 已核实 GitHub 的 `work/next-stage-observatory` 指向 `60960a7db29e72f6cde401e80bbb67df3a2ae569`，与本地 HEAD 一致。
- 本报告不包含凭证、参与者 token、原始账户信息或数据库副本。
- 工作区内 `artifacts/performance/recovery-row-projection/ab-10k/`、`artifacts/performance/recovery-row-projection/row-v2-ab-10k/` 与 `uv.lock` 是已有未跟踪项，未纳入本报告内容，仍保持原样；提交前应继续避免将本地实验副本或非必要文件推送到仓库。
- `main` 未被修改。本报告本身记录的是阶段状态，不构成生产发布、迁移批准或百万认证通过声明。

## 下一步

1. 在最新代码上启动并完成 V14 lab 与 default 对照的百万级认证；逐格记录结果与失败原因，保留资源门槛和独立恢复。
2. 根据百万数据决定 V14/V16 是否淘汰、保留为不同定位，或继续作为实验候选；不预设胜者。
3. 使用同一 workload 做恢复阶段分解和端到端对照，优先检查 journal、解码、状态物化与哈希验证。
4. 在底层接口完成阶段验收后，推进多实验控制与参赛协议产品化，并维持 Preview 的可信本地使用边界。
5. 随代码、CI 和实验结果更新架构文档，再评估 PR/分支整合；不直接合并到 `main`。

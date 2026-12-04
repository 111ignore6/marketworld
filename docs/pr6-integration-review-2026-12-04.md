# PR #6 整合审查（2026-12-04）

> **当前复核（2026-12-04 14:12 UTC）：** PR 仍 Open/Draft，base `work/timeline-layout-lab@89a63bd`、head `work/storage-next@1e27b91`；GitHub 显示 549 commits、369 files、+129,149/-703 行。开发分支相对 main ahead 907、behind 0。新提交仅含文档、合成指标 JSON 与完整 benchmark 请求，没有修改运行时源码。current-head full matrix [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 已排队；Linux/Windows quality run [47351569822](https://github.com/111ignore6/marketworld/actions/runs/47351569822) / [47351581175](https://github.com/111ignore6/marketworld/actions/runs/47351581175) 正在运行。保持 Draft，不合并、不 retarget、不改写历史。详见[最新状态审计第 14 节](marketworld-state-audit-2026-12-04.md#14-当前分支提交与完整筛选队列-2026-12-04-1412-utc)。

## 审查范围

目标仓库 `111ignore6/marketworld`。PR base 为 `work/timeline-layout-lab@89a63bd54e951221b07eb6823caa2fd181ab5434`，截至 2026-12-04 13:14 UTC，head 为 `work/storage-next@c702f9fd4eeaecd09ae412bf564284c55655b310`。GitHub 当前显示 546 个提交、367 个文件、+127,880/-703 行。审查采用 Standards 与 Spec 两个独立视角，抽查关键边界和提交范围；未逐行复核全部 367 个文件，也未运行整 PR 全量测试。该 head 的质量 CI 和跨平台 100k 定点归因已成功；完整 100k 汇总修复验证仍 pending，质量成功不等于性能认证。

## 分支与范围

- PR 为 open/draft，GitHub 当前显示 mergeable；这不等于审查通过或应合并。
- PR 的 base 不是 `main`。GitHub compare 显示 `work/storage-next` 比 `main` ahead 904 个提交、behind 0；PR 自身的 base→head 差异为 546 commits、367 files、+127,880/-703 行。
- 该分支是沿 `work/timeline-layout-lab` 堆叠的宽幅开发线；未发现 base/head 分叉或远端显示的 merge conflict。主风险是范围难以独立验收，而非 GitHub 当前报告了冲突。
- PR 覆盖存储版本、Locator、Rust/native、恢复、场景与实验、约 41 个工作流和大量长期实验文档，超过易于逐项验证的单一交付面。阶段性数据仍在变化，PR 内文档对百万级状态尚记为待完成；见[当前状态审计](marketworld-state-audit-2026-12-04.md)。

## 发现

### P1：PR #6 没有 PR 级质量门

审查时 `quality.yml` 的 `pull_request.branches` 只匹配 `main`，PR #6 的 base 是 `work/timeline-layout-lab`；当时 PR head 没有 checks。commit `c93e8cf` 已把该 base 加入触发条件。当前 head `c702f9f` 的质量 runs [47332140760](https://github.com/111ignore6/marketworld/actions/runs/47332140760) / [47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987) 均成功；存储认证仍独立未完成。

### P1：100k 汇总作业缺少源码运行环境

100k 对照 run [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453) 的 20 个矩阵 job 都成功并上传了 80 份报告，但汇总 job 在干净 runner 上导入 `marketworld` 失败：该 job 没有 checkout，也没有 `PYTHONPATH=src`。原始报告通过 exact evidence、source immutability 和独立恢复；本地 schema v3 汇总找到 V14 14/40、V16 24/40 个单元低于 80% 门槛。修复已提交为 `7ff706f`。旧 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 仍 queued，使用旧提交定义；修复版 [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 仍 pending。定点 run [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 已成功：100k `resting / long-ID / Zstd5` 下，V14/V16 文件族只缩减 58.35%/57.16%；Linux 页归因显示 checkpoints 与 sealed_blocks 占据绝大多数候选体积。详见[归因报告](storage-attribution-focus-2026-12-04.md)。

### P1 条件性安全门：Batch runner 不能运行不可信 entrant

`batch.py` 将参赛进程的 cwd 设为 `trial/agent`；`windows.py` 把 `manifest.json`、`market.sqlite3` 和报告写在同一 trial 下的 `world/`；`ProcessDecider` 没有建立 OS sandbox 或过滤父进程环境变量。因此 entrant 可尝试读取 `../world/manifest.json` 和 SQLite，发现 seed、future events 或数据库；它也能继承宿主环境变量。仓库现有说明已把隔离责任留给 operator，所以这不表示对受信任的本地 prototype 不可运行，但明确禁止把当前 runner 用于不可信参赛者或公平排行榜。

公开参赛前验收 Windows/Linux 文件系统隔离、环境变量 allowlist、网络策略、进程树终止和 CPU/内存配额；测试应尝试越权读取 world 文件、扫描宿主凭据、访问外网和派生子进程逃逸。只改变目录层级不能视为沙箱。

### P2：PR 的独立验收面过宽

存储/恢复认证、Benchmark 产品功能、基础设施和大量 CI/workflow 在同一个 PR 中。即使总测试通过，也难以判断每个格式是否达到自身的生命周期门槛。当前建议保留 draft，不改 base、不合并；继续在 `work/storage-next` 推进当前阶段，完成存储和安全边界后，再根据提交依赖拆成能单独复核的交付片段。

### P2：生命周期 runner 有重复实现

`archive_scale.py`、`million_certification.py`、`online_storage_certification.py`、`v11_migration_certification.py` 各自实现子进程运行、workspace/RSS 采样和报告收集，且各自的计时/磁盘语义不同。重复实现会让字段名和缺失值处理分叉，本次 `peak_rss_bytes` 汇总故障就是这类风险的一个实例。建议先记录每种 runner 的指标契约，待百万级认证结束后抽取小型共享采集层；应保留各 workload 和持久化范围的差异，避免为抽象而改变测量口径。

## 合并/整合建议

1. 不合并 PR #6、不改写历史、不把它当成 main 的直接交付。
2. 先修复并以干净 CI run 验证 100k 汇总环境，再按 V14/V16 每单元的空间门槛和恢复/资源成本筛选 finalist。run [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453) 的 80 份报告完整但汇总 job 失败；两候选仍分别有 14/40 与 24/40 个单元未达 80%。百万 matched run [47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017) 仅 4/8 格生成完整证书，另 4 格达到 120 分钟上限后取消。不能把这两次结果描述成当前 finalist 的百万认证。
3. Stage A/B 形成稳定架构决策后，把必需实现与仍属实验的格式分开，按依赖关系切分成可以单独测试的 PR/阶段。共享基础分支的 PR 保持显式依赖，不重复挑拣缺少上下文的历史提交。
4. 最终主线目标和整合顺序仍由维护者确认；当前审查没有执行 merge、rebase、retarget、Issue 创建或任何生产数据迁移。

## 相关证据

- [PR #6](https://github.com/111ignore6/marketworld/pull/6)
- 100k V14/V16 comparison: [run 47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453)，Linux/Windows × 五类 workload × short/long ID，Zstd 5/19 双轮交替；20 个矩阵 job 成功，80 份精确恢复报告已本地汇总，GitHub 汇总 job 因缺少源码环境失败。
- Follow-up screen: [run 47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705)，来自修复工作流之前的 `7d8bab7`；当前仍 queued，不会验证 summary fix。
- Fixed summary screen: [run 47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899)，来自 `7ff706f`；pending，等待旧筛选 run 释放并发组。
- Focused cross-platform attribution: [run 47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245)，来自 `c702f9f`；Windows/Linux 100k resting/long-ID/Zstd5 均成功，报告保留逐表/索引页分布、恢复、RSS 和工作区；候选未达到 80% 文件族缩减线。
- 1m online matrix: [run 47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017)，最终 4/8 个 matched/platform/ID/codec 报告完整，4 个 job 超时取消；跨平台汇总因缺报告失败。完成的四份报告中，部分 80% 文件族和 1 GB 工作区门槛失败。
- Zstd lifecycle: [run 47232303995](https://github.com/111ignore6/marketworld/actions/runs/47232303995)，16 个 OS/ID/级别组合，均通过精确恢复。
- Current PR quality: [run 47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987)，`c702f9f`，Windows/Ubuntu 均成功。
- Candidate checkpoint lab: local Windows 10k only; V14 file family shrank 20.37%, write time rose 7.2%, recovery time was 0.6% slower. It is not cross-platform or 100k-certified and has not changed the default format.

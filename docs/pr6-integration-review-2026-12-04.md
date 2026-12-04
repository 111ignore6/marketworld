# PR #6 整合审查（2026-12-04）

## 审查范围

目标仓库 `111ignore6/marketworld`。审查起始 head 为 `work/storage-next@60d8be281fbc6e1aaeb1f5e05c8717c9b5a01342`，base 为 `work/timeline-layout-lab@89a63bd54e951221b07eb6823caa2fd181ab5434`；后续分支已推进至 `a7dbd4c`，PR base/head 未改。当前 PR 显示 537 个提交、365 个文件、+105,453/-703 行。审查采用 Standards 与 Spec 两个独立视角，抽查关键边界和提交范围；未逐行复核全部 365 个文件，也未运行整 PR 全量测试。

## 分支与范围

- PR 为 open/draft，GitHub 当前显示 mergeable；这不等于审查通过或应合并。
- PR 的 base 不是 `main`。`main@acad050d` 是共同祖先；`work/timeline-layout-lab` 比 `main` ahead 358 个提交，`work/storage-next` 比 `main` ahead 895 个提交。PR 自身的 base→head 差异为 537 commits、365 files、+105,453/-703 行。
- 该分支是沿 `work/timeline-layout-lab` 堆叠的宽幅开发线；未发现 base/head 分叉或远端显示的 merge conflict。主风险是范围难以独立验收，而非 GitHub 当前报告了冲突。
- PR 覆盖存储版本、Locator、Rust/native、恢复、场景与实验、约 41 个工作流和大量长期实验文档，超过易于逐项验证的单一交付面。阶段性数据仍在变化，PR 内文档对百万级状态尚记为待完成；见[当前状态审计](marketworld-state-audit-2026-12-04.md)。

## 发现

### P1：PR #6 没有 PR 级质量门

审查时 `quality.yml` 的 `pull_request.branches` 只匹配 `main`，PR #6 的 base 是 `work/timeline-layout-lab`；因此当时 PR head 没有 checks。修复已推送到 `work/storage-next`，commit `c93e8cf` 把该 base 加入触发条件。后续 `quality` push run [47285450336](https://github.com/111ignore6/marketworld/actions/runs/47285450336) 与 PR run [47285459788](https://github.com/111ignore6/marketworld/actions/runs/47285459788) 在 `a7dbd4c` 的 Ubuntu/Windows 均通过，PR #6 现在有真实质量门。存储认证仍独立未完成。

### P1 条件性安全门：Batch runner 不能运行不可信 entrant

`batch.py` 将参赛进程的 cwd 设为 `trial/agent`；`windows.py` 把 `manifest.json`、`market.sqlite3` 和报告写在同一 trial 下的 `world/`；`ProcessDecider` 没有建立 OS sandbox 或过滤父进程环境变量。因此 entrant 可尝试读取 `../world/manifest.json` 和 SQLite，发现 seed、future events 或数据库；它也能继承宿主环境变量。仓库现有说明已把隔离责任留给 operator，所以这不表示对受信任的本地 prototype 不可运行，但明确禁止把当前 runner 用于不可信参赛者或公平排行榜。

公开参赛前验收 Windows/Linux 文件系统隔离、环境变量 allowlist、网络策略、进程树终止和 CPU/内存配额；测试应尝试越权读取 world 文件、扫描宿主凭据、访问外网和派生子进程逃逸。只改变目录层级不能视为沙箱。

### P2：PR 的独立验收面过宽

存储/恢复认证、Benchmark 产品功能、基础设施和大量 CI/workflow 在同一个 PR 中。即使总测试通过，也难以判断每个格式是否达到自身的生命周期门槛。当前建议保留 draft，不改 base、不合并；继续在 `work/storage-next` 推进当前阶段，完成存储和安全边界后，再根据提交依赖拆成能单独复核的交付片段。

### P2：生命周期 runner 有重复实现

`archive_scale.py`、`million_certification.py`、`online_storage_certification.py`、`v11_migration_certification.py` 各自实现子进程运行、workspace/RSS 采样和报告收集，且各自的计时/磁盘语义不同。重复实现会让字段名和缺失值处理分叉，本次 `peak_rss_bytes` 汇总故障就是这类风险的一个实例。建议先记录每种 runner 的指标契约，待百万级认证结束后抽取小型共享采集层；应保留各 workload 和持久化范围的差异，避免为抽象而改变测量口径。

## 合并/整合建议

1. 不合并 PR #6、不改写历史、不把它当成 main 的直接交付。
2. 先在 `work/storage-next` 收齐五类 workload 的百万级 finalist 证据与恢复/资源门槛。PR 质量门已在双平台真实 CI 通过；100k V14/V16 对照 run [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453) 尚在运行，百万 matched run [47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017) 仅 4/8 格生成完整证书，另 4 格达到 120 分钟上限后取消。
3. Stage A/B 形成稳定架构决策后，把必需实现与仍属实验的格式分开，按依赖关系切分成可以单独测试的 PR/阶段。共享基础分支的 PR 保持显式依赖，不重复挑拣缺少上下文的历史提交。
4. 最终主线目标和整合顺序仍由维护者确认；当前审查没有执行 merge、rebase、retarget、Issue 创建或任何生产数据迁移。

## 相关证据

- [PR #6](https://github.com/111ignore6/marketworld/pull/6)
- 100k screen: [run 47232879933](https://github.com/111ignore6/marketworld/actions/runs/47232879933)，20 个矩阵任务完成，汇总任务因 RSS 字段名不匹配失败。
- 100k V14/V16 comparison: [run 47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453)，Linux/Windows × 五类 workload × short/long ID，Zstd 5/19 双轮交替，运行中。
- 1m online matrix: [run 47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017)，最终 4/8 个 matched/platform/ID/codec 报告完整，4 个 job 超时取消；跨平台汇总因缺报告失败。完成的四份报告中，部分 80% 文件族和 1 GB 工作区门槛失败。
- Zstd lifecycle: [run 47232303995](https://github.com/111ignore6/marketworld/actions/runs/47232303995)，16 个 OS/ID/级别组合，均通过精确恢复。
- Current PR quality: [run 47285459788](https://github.com/111ignore6/marketworld/actions/runs/47285459788)，`a7dbd4c` 上 Windows/Ubuntu 均通过；另有 [push run 47285450336](https://github.com/111ignore6/marketworld/actions/runs/47285450336) 双平台通过。

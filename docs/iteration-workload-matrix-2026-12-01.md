# 迭代报告：MarketWorld 多形态负载基准

日期：2026-12-01  
仓库：`111ignore6/marketworld`  
开发分支：`work/benchmark-workload-matrix`  
当前分支提交：`35bb050286aa24bdf8a007d6c5b1377cec3a8a1f`  
堆叠 PR：[#2 — Benchmark workload matrix](https://github.com/111ignore6/marketworld/pull/2)  
目标基线分支：`work/clean-foundation`

## 1. 本轮目标

此前性能测试主要使用单标的、双参与者、连续成交的 matched workload。它适合测量撮合和持久化吞吐，但不能代表长期实验中的挂单、撤单及多标的状态。

本轮增加四种可重复的市场负载形态，并让它们统一经过内存引擎、SQLite 持久化、哈希链验证和进程重启恢复。目标是先建立不同状态形态的测量基线，再决定下一轮应优化的具体对象，而不是凭感觉修改存储格式。

## 2. 代码交付

### 2.1 新增 profile v5

文件：`src/marketworld/benchmarks/profile.py`

支持命令：

```bash
python -m marketworld.benchmarks.profile --pairs 1000 --workload matched
python -m marketworld.benchmarks.profile --pairs 1000 --workload resting
python -m marketworld.benchmarks.profile --pairs 1000 --workload cancel
python -m marketworld.benchmarks.profile --pairs 1000 --workload multi
```

| 模式 | 每个 pair 的动作 | 预期成交 | 结束时的关键状态 |
|---|---|---:|---|
| matched | 1 个卖单 + 1 个交叉买单 | 1 笔 | 订单完全撮合 |
| resting | 1 个卖单 | 0 笔 | 所有卖单继续挂在订单簿中 |
| cancel | 先挂卖单，再逐一撤销 | 0 笔 | 所有订单撤销、卖方预约释放 |
| multi | 1 个卖单 + 1 个交叉买单 | 1 笔 | 成交分布在 4 个标的 |

`pairs` 在 resting 模式下表示挂单数，在 cancel 模式下表示订单/撤单对数，在 matched 和 multi 模式下表示撮合对数。不同模式的动作总数不同，不能不经归一化直接比较吞吐。

每种模式均运行：
- 内存引擎基准；
- SQLite participant gateway 基准；
- 动作 P50/P95/P99 延迟；
- 主库、WAL、SHM 文件大小；
- SQLite 表/索引 page usage；
- 增量数据库字节数及每动作增量；
- 哈希链验证；
- 进程重启恢复；
- 账户持仓、预约数量和 market revision 一致性检查。

### 2.2 CI 扩展

`.github/workflows/performance.yml`：
- matched 1k、matched 5k；
- resting 1k；
- cancel 1k；
- multi 1k；
- checkpoint 1k、5k、10k。

`.github/workflows/long-cycle-stress.yml`：
- 保留 100k durable-action checkpoint/full-replay 测试；
- 增加 resting 10k、cancel 10k、multi 10k 中等规模压力测试；
- 使用触发 push 的 `github.sha` 固定被测代码，避免 checkout 到运行时变化的分支头；
- 相关源码和测试文件变更时触发。

### 2.3 文档

更新：
- `README.md`：加入四种 profile 使用命令；
- `docs/performance-baseline.md`：记录测试形态、首轮数据，并区分历史 checkpoint journal 外置前后的实现；
- `docs/roadmap.md`：记录小规模多形态 profile 已完成，长周期和 scenario-heavy 仍待认证；
- `AGENTS.md`：更新代码导航和当前验证状态。

## 3. 首轮实测结果

CI 环境：GitHub-hosted Ubuntu，2 vCPU，Python 3.12.16，SQLite 3.46.1。数据来自 [performance-baseline run #46508613273](https://github.com/111ignore6/marketworld/actions/runs/46508613273)，对应 profile-v5 产物。

| 负载 | 持久化动作 | 成交数 | 标的数 | DB 增量/动作 | 网关吞吐 | P95 动作延迟 | 恢复耗时 | 进程峰值 RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| matched 1k | 2,000 | 1,000 | 1 | 352.26 B | 1,250 actions/s | 1.026 ms | 1.280 s | 30.38 MB |
| resting 1k | 1,000 | 0 | 1 | 294.91 B | 1,770 actions/s | 0.618 ms | 0.431 s | 29.52 MB |
| cancel 1k | 2,000 | 0 | 1 | 333.82 B | 2,141 actions/s | 0.594 ms | 0.669 s | 30.72 MB |
| multi 1k | 2,000 | 1,000 | 4 | 362.50 B | 1,256 actions/s | 1.021 ms | 1.315 s | 30.18 MB |
| matched 5k | 10,000 | 5,000 | 1 | 356.76 B | 1,235 actions/s | 1.040 ms | 6.680 s | 37.94 MB |

全部 profile 均通过状态断言、哈希链验证和重启恢复。resting 结束时保留 1,000 个卖单，卖方 1,000 单位持仓全部处于预约状态；cancel 结束时预约数量归零。multi 将 1,000 个成交对分散到四个标的。

### 3.1 数据解释

1. matched 1k/5k 的 SQLite 增量分别约为 352.26 和 356.76 bytes/action，初步显示这一特定工作负载在该规模下较稳定。
2. resting 的单位动作增量较低，是因为没有生成规范化成交记录；但它增加了活跃订单簿和资产预约状态。其内存规模不能从 1k 线性外推到几十万挂单。
3. cancel 的动作包含挂单和撤单两类时间线记录，单位存储成本与 matched 不同。
4. multi 在本次样本中单位存储增量略高，但只有一个 CI 样本，不应据此断言多标的必然产生固定比例的额外开销。
5. 连接打开期间 WAL 约 4.13–4.17 MB，即使最终主库不到 4 MB。评估实时磁盘占用时必须同时统计主库、WAL 和 SHM，不能只看关闭后的主库大小。

以上均为小规模单次 CI 样本，不是性能承诺，不代表 30 天/1 小时目标已达成。

## 4. 验证状态

- 质量检查：[run #46509154037](https://github.com/111ignore6/marketworld/actions/runs/46509154037) — passed。
- Ruff — passed。
- Mypy — passed。
- Pytest：174 passed，1 warning。
- 性能基准：[run #46508613273](https://github.com/111ignore6/marketworld/actions/runs/46508613273) — passed。
- 最新 CI 配置变更后的质量检查：[run #46509394191](https://github.com/111ignore6/marketworld/actions/runs/46509394191) — passed。

本轮代码/测试通过的提交为 `a6a035163b1cf01509a8484056e9089af71d1307`。其后的提交主要更新文档和 CI 工作流，不改变 profile 的业务逻辑。

## 5. 长周期认证

### 5.1 多形态中等规模测试

**状态：已通过。** [long-cycle-stress run #46509394248](https://github.com/111ignore6/marketworld/actions/runs/46509394248)

CI 环境：GitHub-hosted Ubuntu，2 vCPU，Python 3.12.16，SQLite 3.46.1。四个负载全部通过，artifact：`marketworld-long-cycle-stress-46509394248`。

**100k matched checkpoint/full replay：**

| 指标 | 检查点恢复 | 完整重放 |
|---|---:|---:|
| 恢复时间 | 60.16 s | 77.44 s |
| 模拟动作重放 | 50,000 | 100,000 |
| 进程峰值 RSS | 97.38 MB | 97.29 MB |
| 哈希链验证 | 8.36 s | 8.48 s |

- 检查点创建耗时：6.08 s。
- 压缩前/后大小：579,843 B / 115,562 B。
- 检查点新增 SQLite page allocation：118,784 B。
- 两种恢复的完整导出状态完全一致，market revision 均为 100,000。
- 检查点恢复相对完整重放约快 22.3%。这是单次共享 runner 样本，不能视为稳定的绝对耗时承诺。

**100k SQLite 对象空间分布：** timeline 表约 24.16 MB（67.9%），规范化成交表约 5.77 MB（16.2%），幂等唯一索引约 5.49 MB（15.4%），检查点表约 0.12 MB（0.3%），其余对象约 24 KB。检查点不再是主要空间消耗；下一轮应研究 timeline 行表示、成交记录与幂等索引中的重复文本字段，但须先完成 1m 测试再决定 schema 变更。

**三种 10k 级市场形态：**

| 形态 | 持久化动作 | DB 增量/动作 | 网关吞吐 | P95 延迟 | 恢复耗时 | 峰值 RSS |
|---|---:|---:|---:|---:|---:|---:|
| resting | 10,000 | 294.91 B | 1,532/s | 0.695 ms | 4.94 s | 51.94 MB |
| cancel | 20,000 | 345.50 B | 1,834/s | 0.669 ms | 7.62 s | 53.42 MB |
| multi | 20,000 | 373.56 B | 1,180/s | 1.079 ms | 14.27 s | 50.99 MB |

三种模式均通过 hash-chain verification 和 restart recovery。Resting 最终保留 10,000 个挂单及对应预约；cancel 结束时预约归零；multi 将 10,000 个撮合对分散在四个标的。

### 5.2 一百万次持久化动作测试

[million-action-stress run #46507567298](https://github.com/111ignore6/marketworld/actions/runs/46507567298)

该认证通过独立分支触发，工作流代码固定 checkout `work/clean-foundation`。被测产品代码基线为 `272fadea8d989cd80ae8b58befa9e1b311a6a0c6`，不是本轮多形态 profile 分支。

目标负载：
- 500,000 matched pairs；
- 1,000,000 durable participant actions；
- 中点检查点；
- checkpoint recovery 与 full replay；
- 精确导出状态指纹一致性。

当前报告生成时仍在运行。未取得 artifact 和最终 workflow conclusion 前，不得声称百万级认证通过。

## 6. 当前限制

- profile v5 只实现了单 run、双参与者的四种基础负载形态。
- 多标的 profile 当前固定为四个标的；尚未覆盖高参与者数。
- resting/cancel/multi 的 10k 级 profile 已通过；更大规模、多参与者和更复杂订单簿形态仍待测试。
- scenario-heavy、事件密集、跨日长时运行、多 run 并发尚未覆盖。
- 尚未在 Windows 目标机器验证。
- 尚无独立归档恢复与外部签名锚定。

## 7. 下一步

1. 等待并检查 1m durable-action 认证报告。
2. 从实际 artifact 重新计算 Timeline、action_trades、幂等索引的空间占比，不沿用旧报告的外推。
3. 根据占比和写入/恢复成本选择一个具体存储优化切片；优先保持可迁移、可验证和完整证据。
4. 在完成形态测试后，再设计 scenario-heavy profile。
5. 完成 Windows 目标机验收后，才考虑把当前分支合入 `work/clean-foundation`。

本轮不合并至 `main`，不调整实验经济规则，不以减少历史证据换取体积或速度。

# Storage Next — 事务增量结算与阶段汇报

主开发分支 work/storage-next；V8 线上存储不变，Python 默认内核不变。日期 2026-12-01。

## 已确认成果
Previous 42620be: quality 46593864035, recovery comparison 46593864032, long-cycle 46593864018 and performance 46593864023 succeeded. Actual artifacts 15460369107/15459759750/15461190675 inspected. Paired recovery 20k actions/10k fills, four instruments, five alternating fresh subprocesses: 3.524848596→2.478579824s median (-29.68%, 1.422x throughput); hash 0.390288→0.390474s; full state fingerprint unchanged. 100k single instrument matched checkpoint profile (tracemalloc enabled): 33,079,352 B checkpointed DB; checkpoint/full recovery 24.515835/26.380414s, peak RSS 95,064,064/93,749,248 B, full exported state digest equal. 10k matched gateway profile: 1563.47 durable actions/s, in-memory 32229.91 actions/s, DB 3,354,624 B after close. These different workload and measurement scopes must not be compared directly. No million-scale Storage Next certification.

## 本轮实现
- _PreparedOrder 保存触及账户、预留集合及有序已验证 journal entries；沿用原 reserve_order/settle_trade/会计平衡校验，在独立候选状态计算一次。预演 journal 使用暂存列表，避免编码进临时 compact journal 再丢弃。
- owner + mutation epoch 防外部、陈旧或重复 plan；账户注册/预留/释放/结算/提交更新 epoch。运行时内部 fencing，不写入 checkpoint 或事件格式。Exchange 锁内先检查 plan，订单簿 _commit_preview 仍执行原引用检查，然后直接应用已验证账本 post-state，不二次计算。未涉及账户不复制/替换；已消费 reservation 删除，部分成交保留。所有原有 fee/fill/journal 顺序与整数语义保持。
- 测试五种手续费率（含 100%）、多笔成交、部分成交、剩余预留释放、未涉及账户、陈旧/外部计划、单次结算计数、订单簿拒绝后账本不变；既有拒绝、回放、检查点、历史兼容测试保留。
- 当前实现为私有内存 prepared plan，不是新的数据库事务协议；不可将 MemoryError 或未知内部异常宣称为可完全回滚。RunManager 持久化/quarantine 语义保持，后续应加强资源故障恢复测试。
- recovery-comparison 固定紧邻 baseline 42620be，实际同源完整状态五轮配对与历史 fixture；性能结果以 CI artifact 为准。常规压力回归独立执行。
- 更新 README/AGENTS/architecture/roadmap/storage-next/performance baseline/历史交接及本轮单一报告。

## 剩余交付
当前 Storage Next 尚未切换在线存储、.mwn 回收未集成、百万级归档/恢复及峰值资源未认证。完整市场世界（背景交易者、场景、信息披露、评分、批量运行、排行榜）尚不完整。性能研发应与可用 benchmark 主功能并行收敛。未自动删除源数据、合并 main 或宣称新 delta 加速幅度。

## 本轮正式验收与测量

Code 2c8e4ea. Quality 46595274753: Ruff/Mypy (40 files), 230 passed / 21 optional skips / 1 warning. Recovery comparison 46595274846 and ordinary performance 46595274789 success. Actual paired artifact 15460684149 inspected. Fixed baseline 42620be; same synthetic source 20k durable actions / 10k fills, four instruments; five alternating fresh subprocesses, full journal-inclusive state fingerprint equal across all runs. Recovery median 1.520956005→1.437258034 s (-5.503%, 1.0582x throughput); baseline samples [1.518027,1.556188,1.520956,1.519256,1.528486], candidate [1.541319,1.437258,1.418354,1.441691,1.433399], four of five pairs improved. Hash median 0.281541258→0.280226662 s. Independent profiling confirms settle_trade calls 10,000 (previous profile 20,000), journal append 10,002 (previous 20,002), preview_trades 20,000 calls / self 0.282744 s, heapq.heappop 327,900 calls. Profiling overhead not wall time. Historical writer 20590925 schema6/200 actions→V8→.mwn verified, original hashes and state unchanged. Long-cycle 46595274862: completed/success at report update; artifact not inspected. No controlled live gateway speed comparison, no cross-run causal comparison, no million-scale claim.

下一阶段重点：检查订单簿 heap stale-node/frontier traversal，设计严格 price-time priority/self-trade/partial-fill/cancel 差分测试及异构负载；在减少重复计算的基础上推进市场场景、背景交易者与评测。不得为了堆结构跑分降低撮合正确性。SN1/SN2 规模、峰值磁盘与 RAM、.mwn 回收及 SN3 在线事务仍未验收。

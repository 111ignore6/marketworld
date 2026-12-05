# MarketWorld 性能实验协议

状态：执行约束。统计分析文档见 [`STATISTICAL_PERFORMANCE_OBSERVATORY.md`](STATISTICAL_PERFORMANCE_OBSERVATORY.md)。`marketworld-observatory` 已能离线分析 `marketworld-online-workload-screen-v3` JSON/ZIP；本协议描述实验应怎样采集和保留证据，不表示已有统一的自动采集管线。

## 1. 实验前置条件

每次实验先固定问题、技术假设、候选和停止规则。至少记录：

- 要解释的性能/资源问题及被测阶段；预先选定主要指标和最小工程收益（MID）。
- 基线 arm、候选 arm、适用的 V8/V10/V14/V16 定位；候选不得被描述为正式格式。
- 当前 Git commit SHA、工作树是否干净、分支、实现开关和依赖版本。
- 相同的输入数据、数据内容 hash、随机种子、workload、ID 类型、durability、压缩参数、批大小和恢复/封存策略。
- OS 版本、CPU 型号/核心数、物理和可用内存、磁盘类型/剩余空间、Python/SQLite/依赖版本、电源/性能模式，以及是否存在其他重负载。
- 运行目录、文件族定义、临时空间预算、输出路径和失败清理/保留规则。

若候选不能使用同一输入、随机种子、durability 或软件环境，先拆成独立实验，不做配对结论。检查工作目录和数据源后再开始；不在用户数据上运行。正式性能测量不得与其他 benchmark 并发。

### 资源预算门

扩大规模前，使用上一级的实测数据预估运行 wall time、独立恢复时间、峰值 RSS、峰值工作区、保留文件族和临时盘占用。估算只用于决定是否安全启动，不构成更大规模认证。

默认保守门（经本项目真实测量后可修订）：

1. 可用内存至少满足 `1.5 × 预计峰值 RSS + 2 GiB 保留量`；缺少可信 RSS 估计时，不启动超过最近已验收规模的本机实验。
2. 可用磁盘至少满足 `2 × 预计峰值工作区 + 预计保留产物 + 5 GiB 保留量`。不得为满足门槛删除原始实验或用户文件。
3. 每次运行使用新的隔离目录，并在开始前保存剩余空间、系统可用内存和正在运行的实验清单。
4. 预测超限、输入源不一致、当前机器资源不足或有并发写入者时暂停本轮；记录暂停原因并等待资源恢复，不强行运行。

本轮复查硬件为 Intel Core i5-13500H、12 核/16 线程、15.73 GiB RAM；检查时约有 1.93 GiB 可用内存和 82.53 GiB 可用磁盘。可用内存仍不足以满足上述扩容门槛，本机不启动高规模存储基准。运行前必须重新测量，因为可用资源会变化。

## 2. 运行顺序与配对设计

1. **预热与测量分离。** 预热运行使用独立目录和相同代码路径，明确次数及是否计入缓存预热；预热结果不进入正式样本。若磁盘持久化或 OS 文件缓存会改变测量，预先选择冷/热缓存口径并在各 arm 中保持相同。
2. **配对块。** 对每个 workload/种子/平台/参数组创建一个 block。基线和候选使用同一逻辑输入、同一 durability 和等价初始状态；每个 arm 在独立新目录中运行，避免前一 arm 的 SQLite 文件、缓存或状态污染后一 arm。
3. **AB/BA 平衡。** 对每个 block 随机选择 `AB` 或 `BA`，并保持两种顺序在全体 blocks 中尽量平衡。随机种子、实际次序和运行开始时间写入原始结果；不能固定永远先跑基线或候选。
4. **同次序外的重复。** 每个重复是新的完整构建/运行/恢复流程；同一进程内的多次请求是请求级观测，不等于多个独立运行。不同 ID、workload、平台和压缩级别分别保留分层，不能先混为一组再计算 CV。
5. **配对推断。** 按 block 计算候选与基线的差值或比值，再对完整配对 block 做 bootstrap。缺少一侧的 block 保留为 `incomplete_pair`，不插值、不补零、不静默丢弃；可以用完整配对估计差异，但必须同时报告所有缺失、失败及其原因。

实验不应为了相同重复数而反复消耗资源。重复次数只是开始点，是否停止由区间精度和预先规定的 MID 决定。

## 3. 重复次数和停止规则

| 阶段 | 起始重复设计 | 用途与停止依据 |
|---|---:|---|
| 初筛 | 至少 3 个配对 block | 找明显回退、故障或大收益；不做正式尾延迟排名 |
| 重点候选 | 至少 10 个配对 block | 估计配对差异、区间和运行间离散程度；若区间仍宽于 MID，按批次增加 |
| 高波动场景 | 以 20 个配对 block 起步 | 继续采样直到区间宽度达到预先约定精度，或触及资源/时间上限 |

上述次数是起点，不是统计充分性的保证。开始前规定：

- 主要指标、配对统计量（如中位差或几何比值）、置信水平、bootstrap 方法/次数/随机种子、希望达到的区间半宽，以及最小工程收益 MID。
- 若区间完全落在 MID 内的“无实用差异”范围，停止并判为收益不足；若区间已完全超过 MID 且正确性/资源门通过，可进入候选；若区间仍跨越零或 MID 且宽度过大，增加一批 block 或重新检查测量设计。
- 若连续两批增加样本后区间宽度仍无实质收窄、候选没有可信收益，或达到预设资源/时间上限，暂停方向并复查假设。不得无限追加实验或按单次最佳结果选型。
- 任何正确性、原始证据、恢复、durability 或资源硬门失败都先判失败/阻断，不以统计显著性抵消。

每次中途查看都要记录；如按序贯规则停止，应在报告标注该规则，不能把反复查看后的常规 95% 区间误称为未调整的固定样本保证。

## 4. P99 与原始观测粒度

P99 必须从其声称的粒度的原始观测计算，并同时报告 `n_observations`、`n_runs`、工作负载、计时边界、单位、分位数算法和是否存在请求间相关性。API 请求延迟、订单动作延迟、group-commit latency、阶段 wall time、完整运行 wall time是不同指标，禁止互相替代。

- 经验 P99 的上尾约含 1% 观测；`n=395` 只有约 4 个观测落在上尾，标记 `exploratory_tail`，不得据此做候选排名。
- 默认至少 10,000 个符合粒度定义的原始观测（约 100 个上尾点）才允许把 P99 作为候选比较指标；不足时仍可报告数值，但必须标注 `insufficient_tail_samples` 或 `exploratory_tail`。
- 数千个请求若来自同一个高度相关阶段，不等于同样数量的独立运行；同时报告运行数和请求数。不要用多个 run 的平均 latency、每 run 的 P99 中位数或少量独立实验次数伪装总体 P99。
- 超时、失败、拒绝或删失请求要单独计数并按协议处理；不能只删除慢请求后计算 P99。

## 5. Profiler / 内存追踪开销

真实性能基线以无 tracing Profiler、无 `tracemalloc`、无逐事件日志运行。诊断工具单独运行并与无工具组形成同数据、同 seed、同机器、同 durability 的配对对照；每类工具一次只启用一种。

| 对照组 | 开关与记录内容 |
|---|---|
| 基线 | Profiler、`tracemalloc`、高频资源轮询均关闭；记录 wall/CPU、文件族、外部采样 RSS 和工作区峰值 |
| CPU Profile | 记录 profiler 类型、启停范围和采样/事件设置；比较 wall、CPU、RSS 的配对差异 |
| Python allocation | 单独开启 `tracemalloc`；报告 Python 分配峰值和外部 RSS，不把 Python heap 当作进程总内存 |
| RSS/workspace sampler | 比较关闭、低频和目标频率；记录轮询间隔、漏采风险、文件采样语义及 observer 进程开销 |

对每种工具分别估计测量税（绝对差、相对差及区间）。Profiler 改变执行路径或开销超过 MID 时，它只能用于定位，不得把开启 Profiler 的数据作为系统真实性能。若 Profiler 开/关结果差异不稳定，先调整采样范围/频率，不以更高采样频率替代验证。

## 6. 原始 run schema 与产物

每个完整 run 保存独立 JSON 原始记录；分析报告另存，不能覆盖原始数据。至少包含：

```json
{
  "schema_version": "marketworld-performance-run-v1",
  "run_id": "unique-id",
  "pair_block_id": "workload-seed-platform-block",
  "arm": "baseline-or-candidate",
  "arm_order": 1,
  "commit_sha": "full-commit-sha",
  "worktree_clean": true,
  "platform": {"os": "", "version": "", "cpu": "", "logical_cpus": 0,
               "ram_total_bytes": 0, "ram_available_before_bytes": 0,
               "disk_free_before_bytes": 0},
  "runtime": {"python": "", "sqlite": "", "dependencies": {}},
  "input": {"workload": "", "seed": 0, "input_sha256": "",
            "actions": 0, "trades": 0, "orders": 0},
  "config": {"durability": "", "codec": "", "codec_level": null,
             "checkpoint_policy": "", "batch_size": null},
  "schedule": {"warmup_runs": 0, "measured_repeat": 1,
               "randomization_seed": 0, "started_at_utc": ""},
  "instrumentation": {"cpu_profiler": false, "tracemalloc": false,
                      "rss_sampler_interval_ms": null},
  "observations": {"action_latency_ns": [], "stage_wall_seconds": {},
                   "stage_cpu_seconds": {}, "stage_input_bytes": {},
                   "stage_output_bytes": {}},
  "resources": {"peak_rss_bytes": null, "peak_workspace_bytes": null,
                "retained_file_family_bytes": {}, "sqlite_object_page_bytes": {}},
  "verification": {"online_write": "pass", "raw_evidence": "pass",
                    "semantic_recovery": "pass", "integrity_check": "pass"},
  "status": "completed",
  "exit_code": 0,
  "failure_reason": null
}
```

这是建议字段契约，不表示现有 benchmark 都已输出全部字段。缺字段必须显式为 `null`/`unavailable` 并说明原因，不能编造、沿用上次结果或静默填 0。失败、超时、崩溃、资源越界和不完整配对各自保留原始目录、状态、退出码及可用日志；原始输入、原始样本、汇总统计和结论分开保存，并关联 commit SHA 和 CI URL。

## 7. 规模阶梯与暂停门

从 `10k → 25k → 50k → 100k → 250k → 500k → 1M` 逐级推进。已有数据只有在输入、durability、代码路径、指标口径一致且可追溯时才可作跳级依据；不能因旧候选跑过某一规模就认证当前 SHA。

每个规模的启动门：

1. 上一级正确性、原始证据、耐久、完整恢复和文件族清单全部通过。
2. 用上一级实测率估算下一层的运行 wall、恢复 wall、峰值 RSS、峰值临时空间和保留文件族；保守上界留出安全余量。
3. 可用内存满足 `1.5 × 预计 RSS + 2 GiB`，磁盘满足 `2 × 预计工作区 + 预计保留产物 + 5 GiB`；资源监测路径已通过低规模采样对照。
4. 设定明确运行时限、workspace/RSS 上限、取消条件和失败产物位置。不得开启并行候选以缩短时间，除非已证明它们不会互相争用资源。

遇到预测或实测超过资源门、工作区接近 1 GB 限制、OOM/超时、写入/恢复不一致、profiler 开销不可控、无法确认输入/commit 时立即停止扩容。保留完整失败记录，回到上一规模定位。模型预测只决定是否安全启动，不得代替下一规模的实际测试。

## 8. 决策与报告模板

每项优化的最终记录按以下顺序给出：

1. 原始瓶颈及代码/阶段证据。
2. 技术假设和最小收益门槛。
3. 候选与基线、输入 hash、seed、durability、平台及提交 SHA。
4. 预热、AB/BA 顺序、独立配对数、原始观测粒度和 instrumentation 开关。
5. 失败/缺失样本清单；描述统计、配对差异、置信区间和 P99 适用性。
6. 存储、内存、CPU、恢复及 profiler 税归因。
7. 正确性和独立恢复结果、适用负载、残差/模型诊断。
8. 决策：进入候选、继续取样、暂停、回滚；记录回退方法与责任 commit。

CI 绿色、最优单次结果、100k 单个 workload 达标，均不能单独证明完整存储认证或百万级能力。

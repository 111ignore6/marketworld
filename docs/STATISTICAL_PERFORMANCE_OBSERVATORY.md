# Statistical Performance Observatory

状态：研究与实现约束，供本阶段统计观测 MVP 使用。本文不代表当前系统已经具备下述全部采集能力。

## 当前实现状态（2026-12-06）

- 当前分支代码 SHA `0f94260` 已通过 Windows/Linux 质量 CI [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926)，各平台 853 passed、46 skipped、2 warnings，包含 wheel 导入、mypy、完整 pytest 和 Backend Preview 恢复 Demo。这是代码质量/正确性门，不是新的性能基准或存储认证。
- `marketworld.benchmarks.statistical_observatory` 提供纯标准库描述统计、CV 边界、mean/median/P95/P99 percentile bootstrap 区间和配对差值区间。CV 只在有限、非负、均值远离零时返回，并明确说明还需调用方确认比率尺度。
- `marketworld-observatory --input <JSON-or-ZIP>` 当前读取 `marketworld-online-workload-screen-v3` 汇总，按平台、负载、ID 类型、codec 和规模分组；它检查完整 commit 的格式、workflow run ID 与 HTTPS URL 路径一致性、每格 source hash，以及同一 workload/ID/action/fill 组合跨平台和 codec 的同源性，再验证 arm repeat ID 配对并输出 JSON。它不会访问 GitHub 来认证 commit 与 run 的真实关联；repeat ID 本身也不足以证明可比性。v3 artifact 的耐久性只写在全局 `sample_protocol`，没有逐格结构化字段；报告只把它记录为 artifact-level protocol declaration。每个指标的观测单位是完整 benchmark run；同一个 run 的请求样本不会被当作独立运行。
- 新生成的 online-storage-certification 报告在原有 `group_commit_latency_ms` P50/P95/P99/`samples` 字段旁增加可选 `observations` 数组，每次 `writer.commit(tuple(commands))` 对应一条 `{status, latency_ms}` 记录；commit 调用异常时标记 failed，已返回的 rejected receipt 保持 commit status=success 并另计 rejection 数，沿用既有 run 失败行为。未采到的观测用 `status="missing", latency_ms=null` 表示。此测量单位是 group-commit acknowledgement，不是组内每个 action 或外部 API 请求。workload-screen v3 会原样传递该可选字段，旧 artifact 不要求升级。离线报告在所有 repeat 都带原始数组时，按成功记录以 nearest-rank 重算汇总 P50/P95/P99，并同时报告失败/缺失/rejected receipt 数量；只要任一 repeat 缺原始数组，就明确标为 unavailable/incomplete，不用其余样本冒充完整分布。
- HTTP 边界另有 opt-in 逐请求 JSONL 观测：`create_app(..., request_observations_path=Path(...))` 或环境变量 `MARKETWORLD_REQUEST_OBSERVATIONS_PATH` 启用；未设置时不安装观测中间件。每个完成/失败/取消的 HTTP 请求写入 UTC wall timestamp、`perf_counter_ns` 总耗时、method、路由模板、HTTP status、HTTP outcome 和 response-completed 标记。只测观测中间件包裹范围内 ASGI 应用的耗时，通常覆盖鉴权、队列等待、网关和序列化；不拆分内部阶段，也不代表单个 action 的 SQLite commit 耗时。只有响应 body 完整发送且 status<400 才记 success；HTTP 4xx/5xx 记 failed。Starlette `ServerErrorMiddleware` 在 FastAPI user middleware 外层；为保持 `create_app` 返回的 FastAPI 类型与既有 middleware/lifespan 构建方式，观测不包到该层之外。未捕获异常由外层 ServerErrorMiddleware 返回 500 并重抛，观测记录为 `outcome=failed`、`status_code=null`、`response_completed=false`，耗时止于异常重抛点；不把未知状态伪造成 500，也不计入外层 500 构造时间。若 streaming 已发送 200 headers 后抛错，观测记录 status=200、failed、response_completed=false。任务取消记 cancelled，状态可能为空且响应未完成。业务回执中的 `accepted=false` 仍可能是 HTTP 200，因此不能由此字段推断交易成功/拒绝。观测不读取请求/响应内容，不写 URL path 参数、query、header、token、run/action/order/participant ID；路由无法解析时固定写 `unknown`。每行上限 1 KiB，JSONL 文件上限 64 MiB；达到上限后停止采集，直到操作者轮转/替换文件。每个进程最多同时运行 8 个写入任务，饱和时丢弃样本并仅告警一次，不排入无界写队列；写槽由实际线程任务的完成回调释放，取消请求不会提前归还槽位。跨进程使用 sidecar 锁文件（Windows byte-range lock、POSIX `flock`），同进程内多个 middleware 实例通过路径级共享锁串行化；共享文件系统的锁语义取决于文件系统实现。写盘由固定 8 worker 的共享线程池卸载，避免同步文件 I/O 阻塞 event loop；外部测得的服务负载会包含线程池调度和打开/追加/关闭 I/O 成本，但记录的 `duration_ns` 在写日志前截止。记录写失败或容量耗尽只发固定告警并保持 HTTP 行为，不能保证保留该样本。`os.write` 完成不等于物理介质同步，突发断电可能丢失最近数据。此功能不会自动并入现有 benchmark artifact/schema，也未完成 Profiler 开关税测量。
- 三臂 request-observation overhead 实验已在 Ubuntu hosted runner 完成（源代码 `e722c497f24dd4ec0fb0833692b077c980846f9c`，marker `da396424d2c797de88127a50a7bd13e437800e49`，workflow [#47657823208](https://github.com/111ignore6/marketworld/actions/runs/47657823208)）。同一 loopback `/api/v1/protocol` 顺序请求比较 off/synchronous/batched，3 个轮换顺序配对块、每臂每块 500 个测量请求和 20 个预热请求；全部响应一致，无观测丢弃，flush/shutdown gate 通过。每臂中位吞吐为 1820.16/1035.94/1436.91 req/s（off/synchronous/batched）；按配对块汇总的吞吐差为 batched 对 synchronous +38.48%、batched 对 off -22.89%、synchronous 对 off -43.09%。每臂 P99 只有 500 个请求样本，标记 `insufficient_tail_samples`；只有 3 个独立配对块，结论仅是该单 runner、顺序 loopback、只读轻量路由上的探索结果，不能推广到远程网络、并发、鉴权/交易或存储工作负载。CPU 指请求窗口前后进程 CPU 时间差除以 wall 窗口；RSS 每 250 ms 采样，峰值可能漏采。强制终止时批处理队列可能丢失尚未写出的观测。详细分位数见性能基线记录。
- worker 捕获异常时会通过临时文件原子发布 `*-failure.json`，只含失败状态、受限的异常类型分类和已观测 commit 状态/耗时，不含异常消息；supervisor将其嵌入 stage JSON 后仍以非零状态失败，并把原始 worker stderr 丢弃。损坏/不完整故障 JSON 会隔离为 `.invalid`，supervisor 尝试写只含失败状态和退出码的 fallback。online-storage-certification workflow 的 `if: always()` 步骤用 workdir `*.json` glob 上传；workload-screen workflow 同一类步骤显式上传成功报告、`online-v*.json` 阶段观测与 `*-failure.json`。若 worker 被硬杀或本地故障 artifact 写入失败，supervisor只保存退出状态，无法保证保留此前内存中的逐 commit 样本；失败原因仍不会被解释为成功。
- `marketworld-observatory --profiles <v9.json> [<v9.json> ...]` 提供独立的 `online_storage_certification` `report_version=9` 离线汇总入口；它要求至少两份报告，并校验 workload/标识、codec、arm、Python、SQLite、平台、source hash 和阶段 profile 一致。输出保留每次报告的 basename 与 report_index、观测及验证布尔值，覆盖恢复、profile 阶段、RSS/workspace、文件族和写入吞吐。v9 的 `github_sha=null` 表示缺少结构化代码 SHA，不能据此认证代码修订；workload source hash 不替代代码 SHA。v9 没有结构化逐报告 durability 字段，分析器不会从自由文本 notes 推断 durability。三份报告只形成小样本探索性统计，不能视为性能认证；阶段 wall/CPU 计时嵌套且可能重叠，不能相加。该入口不改变 v3 `--input` 路径，也不代表已建成统一在线采集管线。
- `marketworld.benchmarks.resource_growth.analyze_resource_growth` 支持每个 `(workload, metric)` 组拟合 OLS 线性模型；可选的连续 hinge 模型只接受调用方指定的阈值，不搜索断点。输出系数、标准误、正态近似区间、R²、残差 MAD/RMSE、按规模与显式运行顺序的残差诊断，以及 observed-range-only 的适用范围。诊断提示是启发式，不执行晋级判断。
- `marketworld-resource-growth --input <JSON> [--output <JSON>]` 读取 `marketworld-resource-observations-v1` 并输出探索性报告。输入 `source` 应记录 commit、平台、负载数据指纹、durability 和测量设置；工具目前会保留这些元数据，但不强制字段存在，也不会阻止调用方混合不同条件。调用方必须按环境、负载和 durability 分组，不能把模型结果当成项目认证。
- run #14 的真实离线回算已产生 40 个配置格的描述统计与配对区间；每格只有 2 个独立 repeat，所有区间因此标为小样本探索性证据。它只能验证报告入口和解释口径，不能用于格式晋级。
- 尚未完成：所有 workload 工作流统一写出同一个 raw-run schema；把 HTTP JSONL 纳入原始运行 artifact；`tracemalloc` 与 RSS sampler 各自的开关税测量；在更多独立配对块上量化 StageProfiler 的稳定开销并完成 Linux 对照；满足同一 commit、输入、平台与 durability 的四个以上规模点；以及基于这些规模点的实际增长模型报告。当前不声称已具备统一采集管线或百万级认证。

安装项目后可直接重算已有工作流 artifact：

```bash
marketworld-observatory \
  --input artifacts/online-workload-screen-summary.zip \
  --output runtime/online-workload-statistics.json \
  --reference-arm v14 --candidate-arm v16 --seed 20261205
```

原始 v9 certification profile 使用独立的 `--profiles` 参数，输入需要来自同一 workload 和环境。报告会在 `source.input_reports` 中以 report_index 记录输入文件 basename，不输出绝对路径：

```bash
marketworld-observatory \
  --profiles artifacts/performance/recovery-row-projection/baseline-1.json \
             artifacts/performance/recovery-row-projection/baseline-2.json \
             artifacts/performance/recovery-row-projection/baseline-3.json \
  --output runtime/online-storage-certification-statistics.json
```

资源增长分析使用独立输入契约：顶层包含 `schema`、`source` 和 `groups`；每组提供 `workload`、`metric` 及 `{ "scale_n": ..., "value": ..., "run_order": ... }` 观测数组。示例：

```bash
marketworld-resource-growth \
  --input artifacts/resource-observations.json \
  --output runtime/resource-growth-report.json
```

报告会保留源 code commit 和 workflow run ID。对于 395 个 group-commit latency 样本，P99 的上尾期望约为 3.95 个观测；如果输入只含每次运行的预计算分位数，分析器会标记原始延迟不可用，不会重构或伪造逐请求分布。新增 raw 字段只允许重算 group-commit acknowledgement 分布，不能解释为逐 action/API 请求延迟。原始输入报告仍需单独保留。

## 1. 用途与证据边界

Observatory 用来回答三类问题：一次运行消耗了什么资源；不同方案的差异是否超过运行波动；资源随规模增长时，当前模型在哪些规模和负载上仍可信。它是离线实验分析层，不进入交易请求路径，也不替代原始实验报告、SQLite 完整性验证或独立恢复。

所有统计结果必须能回溯到原始观测、Git commit SHA、输入/种子指纹、durability、平台和软件版本。汇总值不得覆盖原始样本；失败、超时和无效运行要保留状态及原因，不能作为缺失值静默丢弃。

## 2. Cloudflare 案例：可以迁移的方法

Cloudflare 的案例先把一致性哈希负载分配抽象成随机区间长度，推导期望与标准差，再用 CV 表示相对分配误差；增加哈希点时，模型显示收益递减。随后他们用模拟检查连续环推导在有限 32 位哈希空间和碰撞条件下的偏差，并依据实际内存布局减少表示宽度。上线时新旧结构并存，分地域逐步放量，监视内存、启动时间、缓存行为和源站流量，并保留回退路径。[Cloudflare 原文](https://blog.cloudflare.com/saving-100-tb-of-ram-with-math/)

**对 MarketWorld 的迁移推断：**

- 先找实测浪费，再为该瓶颈建立模型；不要因为文章使用 Rust 就直接把 MarketWorld 迁移到 Rust。
- 对检查点、Locator、事件块分别拟合“单位负载的期望成本”和波动；若成本受阈值触发影响，再检查分段/阶梯模型。用模拟筛掉明显不合算的块大小、压缩级别或 compaction fanout，再做真实存储与恢复对照。
- 用边际收益决策：增加的代码/CPU/恢复复杂度，换来多少字节、毫秒和峰值内存；当收益低于预先定义的工程门槛时停止。
- Cloudflare 的“新旧并存、逐步迁移”可迁移为候选格式的隔离双读/双构建验证和可回滚切换思路，不能照搬成 SQLite 与外部文件的未验证双写协议。

Cloudflare 的哈希环公式只适用于其负载分配假设，不能直接用来预测 MarketWorld 的 SQLite 字节数或恢复时间。上面的应用方式是工程类比，需要用本项目数据重新验证。

## 3. 描述统计和解释规则

每个指标按 workload、ID 类型、平台、存储格式、压缩级别和 durability 分层报告。至少输出：样本量、mean、median、样本标准差、CV、MAD、IQR、P50/P95/P99、最大值，以及可计算时的置信区间。P50 与 median 相同，但同时保留便于指标消费的 P50 字段。报告必须记录分位数算法/插值约定，确保不同版本可复现。

| 指标 | 计算和使用规则 |
|---|---|
| Mean / Median | 同时展示；偏态或重尾指标不能只报告 mean。 |
| Standard deviation | 记录自由度约定；样本标准差用 `n - 1`。与 MAD/IQR 并列，标出受极端值影响的风险。 |
| CV | `sample_sd / mean`。仅在有意义零点的比率尺度、非负且均值远离零时解释；mean 接近零、为零或含负值时记为 `null` 并给出原因。不要用 CV 比较不同定义的指标，也不要单独用 CV 宣布优劣。 |
| MAD | 原始 `median(|x - median(x)|)` 必须报告。若另报告 `MAD / 0.67449`，标为“正态一致化 MAD”，只把它解释为正态假设下的标准差尺度近似。 |
| IQR | `Q75 - Q25`；对中心分布稳健，但不描述尾部极端值。 |
| P95 / P99 / Maximum | 必须附原始观测数、测量粒度、分位数方法和样本来源；尾部指标与运行次数不能混为一谈。 |

CV 定义依赖数据的比率尺度和有意义零点；NIST 也指出 CV 在非负、比率数据之外可能没有有意义解释。[NIST：CV 定义与适用条件](https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/coefvacl.htm) MAD 与 IQR 对重尾极端值比标准差稳健，但 IQR 关注中心 50% 区间，不能代替尾部分析。[NIST：离散程度量](https://www.itl.nist.gov/div898/handbook/eda/section3/eda356.htm)

### P99 的样本量约束

经验 P99 的上尾只有约 `1%` 观测。100 条观测平均只给出约 1 条落在真实 P99 以上；10,000 条才约有 100 条上尾观测。这是期望计数，不是可靠性保证；若请求/动作按时间相关，独立信息量会更少。报告不得用几个独立运行的平均延迟伪装成请求级 P99，也不得从少量运行样本强行估算尾部。至少输出每个分位数实际使用的原始观测数和运行数；样本不足时标记 `insufficient_tail_samples`，保留数值但不作候选排名。分位数是顺序统计量，应按实际秩和观测数解释。[NIST：Percentiles and order statistics](https://www.itl.nist.gov/div898/handbook/prc/section2/prc262.htm)

## 4. 配对比较、置信区间与重复测量

同一负载比较 V8/V10/V14/V16 时，以相同合成数据、种子、durability、机器和参数组成配对实验块。先独立完成预热，测量阶段按随机或平衡的 AB/BA 次序交替运行候选，减少温度、缓存、后台负载和时间趋势造成的偏差。保存每次顺序与环境，而不是只保存最终均值。Google Benchmark 文档提供预热、重复运行和随机交错的机制，并说明交错可降低运行间差异；这是实验设计参考，不代表其微基准参数可原样套用到 MarketWorld 端到端存储实验。[Google Benchmark 用户指南](https://github.com/google/benchmark/blob/main/docs/user_guide.md) [Random interleaving](https://github.com/google/benchmark/blob/main/docs/random_interleaving.md)

候选比较以每个配对块的差值/比值为统计对象，然后对**配对块**做 bootstrap；不能把两组独立重采样后再冒充配对比较。SciPy 的 `bootstrap(..., paired=True)` 使用同一组重采样索引保留多组样本间的对应关系；其默认 BCa 区间可能在退化样本上产生 NaN，因此分析器要检查退化并明确报告。[SciPy `stats.bootstrap`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html)

执行规则：

1. 初筛可从 3 次开始，但只用于发现明显差异/失败；不把它当成 P99、CV 或候选晋级的充分证据。
2. 重点方案至少 10 个独立配对块；高波动场景逐步增加。停止条件由预先约定的区间宽度或最小工程收益决定，而不是固定重复次数。
3. 任务单建议的 20 次重复适合作为高波动起点，不是通用样本量证明。动作级观测与运行级观测分别计数；同一次运行中的上千条操作不能自动算作上千个独立实验。
4. bootstrap 次数、置信水平、随机种子、区间算法和重采样单位写入报告。若小样本或高度相关导致区间不稳定，明确标记“证据不足”，不要用 p 值或单次最佳值替代。
5. 把统计显著性与实际收益分开：同时给出绝对差、相对差、区间及资源/维护代价。

## 5. 资源增长模型

### 5.1 建模单位和候选模型

先以每个**独立、完成并通过正确性验收的实验运行**为建模单位。自变量 `n` 必须明确定义为 actions、trades、events、orders 或 checkpoints 之一；不能把不同负载语义混为一个 `n`。对于同一运行随时间记录的点，采用 run/block 层级处理，不能按独立 IID 样本回归。

对存储、峰值 RSS、恢复 wall/CPU time 分别尝试：

- 常数加线性：`y = β0 + β1 n + ε`；将 `β0` 解释为测量与空库固定成本，将 `β1` 解释为观测区间内单位负载边际成本。
- 有已知阈值时的分段线性/阶梯模型，例如检查点或 sealed block 触发；优先使用架构已知的阈值，不通过反复搜索断点追逐噪声。
- 只有残差/预测证据支持时再尝试非线性或对数模型，并说明参数的工程含义。

模型输出：参数、标准误/置信区间、R²（仅作描述，不作单独选型标准）、拟合规模范围、训练/留出规模、残差统计与诊断结论。按 workload、格式、平台或作为显式因子建模；不要对 `short-ID` 与 `long-ID`、`matched` 与 `resting` 直接套一条无条件曲线。

### 5.2 残差检查和外推

至少检查残差随规模/拟合值图、运行顺序图、滞后图、极端残差与高杠杆点；确认是否出现曲率、阶梯、异方差、自相关和异常点。误差独立同分布等假设不成立时，普通 OLS 区间可能失真；可以采用稳健协方差、分层/按运行块 bootstrap，或重新定义模型。NIST 建议用残差运行图、滞后图、直方图和正态概率图检查回归误差结构；statsmodels 文档也强调诊断结论依赖模型假设。[NIST：Regression diagnostics](https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/regrdiag.htm) [statsmodels：Regression diagnostics](https://www.statsmodels.org/stable/diagnostic.html)

增长预测只允许用于观测范围内插值，或在有留出规模验证且误差有界时做保守的短程估算。每个预测标注训练规模区间、预测区间和假设；不得用回归预测冒充 250k/500k/1M 的实测认证。

## 6. 资源归因链条

| 资源 | 最小采集方式 | 解释边界 |
|---|---|---|
| 文件族 | 归档目录按扩展/逻辑角色累计物理字节：SQLite 主文件、WAL/SHM/journal、sealed blocks、locator、manifest、临时/验证文件分开；同时报告 retained bytes 与 peak workspace。 | 不能只用主 `.sqlite` 文件；记录文件关闭/检查点前后的取样时点和 durability。 |
| SQLite 页 | 报告 `page_count × page_size`、`freelist_count`；若运行时 SQLite 编译支持 `DBSTAT`，按 table/index B-tree 报 `pgsize/payload/unused`。 | `DBSTAT` 可能因编译选项不存在；它只描述 B-tree 页面，不覆盖全部数据库文件/伴随文件，必须与文件系统字节数并列。[SQLite PRAGMA](https://www.sqlite.org/pragma.html) [SQLite DBSTAT](https://www.sqlite.org/dbstat.html) |
| 内存 | 进程外采集 RSS 与高水位；若平台提供，再报 USS/PSS。另以 `tracemalloc` 做单独的 Python 分配快照，按阶段取差分。 | RSS 包含原生/映射内存等，不等同 Python heap；`tracemalloc` 追踪 Python 分配块，不能单独代表整个进程内存。[psutil memory metrics](https://psutil.readthedocs.io/stable/#memory-info) [Python tracemalloc](https://docs.python.org/3/library/tracemalloc.html) |
| CPU / wall time | 每个粗粒度生命周期阶段记录 wall time 与 process CPU time、输入/输出字节和阶段名；所有阶段之和与端到端值对账。 | 阶段计时器放在批次边界，避免逐记录计时引入热路径开销。 |
| CPU 热点 | 在与基准分开的诊断运行使用 cProfile 或采样 profiler，标记 Python/C/Rust 时间来源。 | `cProfile` 适合取得调用热点，但 Python 官方文档明确 profiler 面向执行剖析而非 benchmark；需另做 profiler 开/关配对测量。[Python profiling](https://docs.python.org/3/library/profile.html) |
| 核心状态 | 对活动订单、账户、journal、快照、压缩缓冲区、Locator 等维护显式对象数/字节计数或在诊断运行抽样。 | 归因标签应对应真实代码对象/表/文件，不能按总量差额猜测。 |

## 7. Profiler 和采样开销认证

基准真实性能运行必须关闭 tracing profiler、`tracemalloc`、高频 RSS 轮询和逐事件日志。对每种仪器分别做配对的“无仪器/开启仪器”对照，保留同输入、种子、commit、durability、预热、机器和执行顺序。报告 wall、CPU、峰值 RSS、I/O/临时空间的绝对和相对开销；采样频率至少比较低频/目标频率两个设置。若仪器开销大于本轮最小工程收益，不能用该仪器运行作为候选性能结论，只能用来定位热点。

不假定 cProfile 的“reasonable overhead”对 MarketWorld 负载足够小；Python 文档特别指出 profiler 会不均匀地影响 Python 与 C 函数，可能使两者对比失真。基准结论使用无 profiler 运行，Profiler 结果只用于归因。[Python profiling overhead](https://docs.python.org/3/library/profile.html)

### 已完成的局部 profiler 开关诊断（2026-12-07）

Windows hosted runner 的 [run #47707167275](https://github.com/111ignore6/marketworld/actions/runs/47707167275) 已对 SQLite 事务 `StageProfiler` 做 3 个有效 on/off 配对块；源代码 SHA 为 `0f4df191ad834c0e7c13b0e2c85c6a6e5705d520`，durability 为 DELETE/FULL。每臂每块 100 次测量循环、7 次预热；语义等价与独立恢复门通过。Profiler-on 每组 `sqlite_commit_sync` 200 次调用耗时 5.421 / 6.435 / 9.404 s（wall），事务工作线程 `thread_time` 为 0.141 / 0.172 / 0.172 s；其 wall 时间约占相应 arm elapsed 的 84–86%。四阶段各 200 次调用仅指 profile-on arm，profile-off 不采集阶段指标。详细阶段数值、顺序吞吐差异与限制见[HTTP/事务观测基准记录](http-request-observations-benchmark.md#sqlite-事务阶段诊断)。

三组配对的 on/off 吞吐变化方向不一致（+13.6%、−10.6%、−30.4%），3 个独立块只支持探索性诊断，不形成稳定的仪器税估计。每种请求延迟每臂只有 100 个观测，P99 样本不足；commit wall 高而事务工作线程 `thread_time` 低也不能确证 fsync/设备为根因，或解释此前约 45 秒长尾。RSS 每 250 ms 采样约 60 MB，workspace 同频采样峰值 313,892 B，短暂峰值可能漏过。该 run 仅覆盖 Windows，Linux profiler/性能仍未认证。

## 8. 实验记录格式与阶段门

每个原始 run 记录：`schema_version`、run/paired-block ID、commit SHA、工作树是否干净、OS/CPU/RAM/SQLite/Python 版本、输入/随机种子指纹、workload、ID 类别、durability、压缩级别、格式、预热和执行顺序、原始延迟样本或可重算直方图、各阶段 wall/CPU/bytes、进程 RSS 峰值、文件族 retained/peak bytes、正确性/恢复状态、退出码和失败原因。原始 run JSON 与汇总报告分开存放。

统计分析报告只在满足以下条件时给候选决策：基线和候选使用同一数据与环境；正确性、完整恢复、durability gate 全通过；配对差异的区间与工程最小收益门槛一致；内存、临时空间、恢复时间等没有被隐藏的回退。两轮重复都不能给出可信收益时，暂停该方向并复查假设。

## 9. 一手资料

- [Cloudflare: Saving another 100TB of RAM with math (and Rust)](https://blog.cloudflare.com/saving-100-tb-of-ram-with-math/)
- [NIST: Coefficient of variation](https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/coefvacl.htm)
- [NIST: Measures of scale](https://www.itl.nist.gov/div898/handbook/eda/section3/eda356.htm)
- [NIST: Percentiles and order statistics](https://www.itl.nist.gov/div898/handbook/prc/section2/prc262.htm)
- [SciPy: Bootstrap confidence intervals](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html)
- [Google Benchmark: User guide](https://github.com/google/benchmark/blob/main/docs/user_guide.md)
- [Google Benchmark: Random interleaving](https://github.com/google/benchmark/blob/main/docs/random_interleaving.md)
- [NIST: Regression diagnostics](https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/regrdiag.htm)
- [statsmodels: Regression diagnostics and specification tests](https://www.statsmodels.org/stable/diagnostic.html)
- [SQLite: PRAGMA statements](https://www.sqlite.org/pragma.html)
- [SQLite: DBSTAT virtual table](https://www.sqlite.org/dbstat.html)
- [Python: Profilers](https://docs.python.org/3/library/profile.html)
- [Python: tracemalloc](https://docs.python.org/3/library/tracemalloc.html)
- [psutil: process memory metrics](https://psutil.readthedocs.io/stable/#memory-info)

## 10. V14 百万级认证的统计汇总（2026-12-07）

V14 百万级认证汇总复用本文件定义的统计接口，不在交易热路径中增加 profiler 或高频采样。每个 workload × identifier profile × codec profile 独立形成一个统计组；每组包含两次 Windows 独立运行，每次运行内部对 Default 与 Lab 做配对比较。不同 workload、ID 类型和压缩级别不得合并成一个样本池。

汇总 schema v3 中的 `statistical_analysis` 提供：

- 每个候选的 run-level mean、median、sample standard deviation、CV、MAD、IQR、min 和 max。
- Lab 相对 Default 的配对均值差，以及 95% paired-bootstrap interval。
- 文件族字节数、相对 V8 的文件族缩减率、写入吞吐、封存时间、独立恢复时间、峰值 RSS、临时工作空间，以及每次运行报告的 Group Commit P50/P95/P99。
- 每个指标的单位、优劣方向、独立配对运行数和解释边界。

**两次重复一律标记为 exploratory。** Bootstrap 重采样不会增加独立实验单位；不能把两次运行包装成大量独立样本，也不能仅凭 CV 或区间宣布某个布局胜出。若差异接近工程收益门槛，应增加独立重复并结合正确性、durability、恢复、RSS 和 workspace gate 再判断。

Group Commit 的 P50/P95/P99 输入是每次运行内部计算出的分位数。汇总中的统计量描述这些 run-level quantile estimates 的跨运行波动，**不是**把不同运行的原始请求延迟合并后重新计算的总体 P50/P95/P99。

## 11. Native V14 full-screen 100k result (2026-12-07)

The Windows-only full-screen run #47784325089 completed all 20 fixed configurations, with two repetitions per configuration. Its aggregate contains 40 paired Default/Lab comparisons and 80 raw certifications. The exact evidence chain is:

- Request: `V14-LAYOUT-WINDOWS-FULL-100K-20261207-02`
- Measured benchmark source SHA: `53a8d68db6439c9acf190673758ed698596e6011`
- Workflow commit SHA: `b2e113ad78f4f7d09ba8f652ec3fdc5c1b6ecd82`
- Aggregate JSON SHA256: `23ad175a54e7da114620fe89befe4d1a332089f5c07e295d5a2d42d041e311c3`
- GitHub artifact ID: `16058775142`; artifact ZIP digest: `sha256:caec1843f4328ea1684fff6a4824718a04512172e76212b7edfe97045e8df627`

Lab cleared the 80% V8 file-family reduction screen in **20/20** groups; Default cleared it in **13/20**. Across the 80 certifications, all reports recorded semantic evidence equivalence, independent V8-state match and unchanged source bytes. Physical raw-evidence identity is not expected for the alternate Lab layout: Default was raw-identical in 40/40 certifications, while Lab was semantically equivalent but not byte-identical in 40/40.

Descriptive paired results from the 40 observations:

- Retained file-family bytes were lower for Lab in all 40 pairs. The equal-weight mean relative reduction was **15.6%**; the median relative reduction was **10.9%**. Long-ID workloads showed materially larger reductions (about 13.3%–45.6% by workload); short-ID workloads showed smaller reductions (about 0.7%–8.4%).
- Write-throughput differences were mixed; the median paired relative change was approximately zero. This screen does not establish a throughput win.
- Recovery was broadly similar; the median paired relative change was about +0.2% (slightly slower for Lab). The two-repeat design is not sufficient to rank small latency differences.
- RSS and temporary workspace tended to be lower for Lab, but cross-workload heterogeneity is substantial. Retain the per-configuration observations rather than treating the 40 pairs as IID replicates.

These calculations are descriptive screening evidence, not a pooled inferential test. Each configuration has only two independent paired runs; CV and bootstrap intervals at this sample size remain exploratory. The screen supports moving to the pinned long-ID/resting/Zstd-5 million-action pilot, but it does not authorize automatic format promotion.


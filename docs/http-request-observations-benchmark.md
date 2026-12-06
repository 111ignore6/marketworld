# HTTP request observations 开销基准

状态：低负载 loopback harness 保留 `GET /api/v1/protocol` 三臂基线。真实 V10 参赛请求已在 Windows hosted runner 完成一次三臂实验；该结果仅为探索性单平台证据，Linux 资源门失败使整个 workflow 失败，尚无跨平台性能认证。

## 测量对象和边界

`marketworld-request-observations` 每个 arm 都启动新的 Uvicorn 子进程，经真实 HTTP/1.1 loopback socket 顺序访问 `GET /api/v1/protocol`。关闭 arm 不挂载 middleware；开启 arm 默认使用有界批量 writer。`create_app(..., request_observations_mode="synchronous")` 和基准参数 `--observation-mode synchronous` 保留逐请求等待的历史实现，用于同环境对照。生产 app 不暴露 benchmark 控制路由；reset、flush 和 shutdown 控制端点只在 benchmark worker 中注册。该只读路由不访问数据库，确保各组执行相同应用逻辑和响应内容。

它测量真实本机 TCP/HTTP 请求路径，不能代表远程网络、TLS、并发客户、认证参与者 observation、生产部署、多 worker 或业务写请求性能。不得把旧 TestClient 测量当作网络性能。服务以单 worker、HTTP/1.1 keep-alive 运行，客户端依次发请求；每个请求的延迟包括客户端调用、loopback socket、Uvicorn/ASGI 和完整响应读取。吞吐是该顺序负载的请求数除以测量 wall time。

## 配对与复现

每个 block 的 off/synchronous/batched arm 使用新服务进程、相同路径、请求数、预热数、Python 环境和端点。固定性能 workflow 在同一个 runner 和 source commit 内运行全部三臂。三臂顺序从固定 seed 洗牌后循环轮换，使每个 arm 在 block 位置上尽可能平衡；marker schema 与触发路径保持不变。用 TCP connect 探测 readiness，不生成 HTTP 观测；warm-up 后的 reset barrier 有界等待预热记录完成后再清空，避免 warmup 延迟写入混入测量。测量结束的 flush barrier 有界等待请求完成入队/落盘，再要求 accepted、written 与预期请求数精确相等、drop 和未知在途数为零；同步 writer 以完整 JSONL 行数核对。启动探测、连接建立、预热和 flush tail 均不计入测量延迟。服务通过 worker 内部 shutdown 路由退出；报告记录 graceful shutdown、Uvicorn lifespan 完成证据及批量 writer close 计数。

固定 workflow 使用 3 个三臂 block，每个 arm 每 block 500 次测量请求与 20 次预热，总计 4,680 个 HTTP 请求（含 warmup）。单 arm 500 个样本的 P99 标为 `insufficient_tail_samples`。至少 10,000 个符合粒度的请求观测才可把 P99 用于候选比较；即便达到该数，独立 block 仍是系统间推断单位。该 CLI 对总请求数、每 arm 请求数、block 数和预热设置设硬上限，避免误触发无限负载。

```powershell
python -m marketworld.benchmarks.request_observations run `
  --output-dir runtime/request-observations-2026-12-06 `
  --requests 500 --pairs 3 --warmup 20 --seed 20261206
```

普通 CLI 仍保留旧的 off/on v2 报告和 `--observation-mode synchronous|batched` 用法。三臂对照通过 `--arms off synchronous batched` 启用，生成 v3 报告；每个 arm 都记录相同 source identity，report 记录实际顺序、响应一致性与 drain/drop 门禁。正式计时仍要求干净 worktree。真实 V10 integration test 启动服务前检查至少 4 GiB 可用内存和 5 GiB 磁盘空间，未达到或无法测量时会 skip；CI 另有 fail-closed 资源 gate，因此 CI runner 不满足条件时整个 job 会在测试前失败。资源受限的本机轻测可用 `-m "not integration"` 排除 integration tests。

指定目录必须是新目录或空目录。正式 benchmark 只允许干净 Git worktree；dirty 或无法读取 commit 时拒绝启动。每个 run 保存 `run.json` 和 `server.log`，顶层 `report.json` 汇集 pair 顺序、环境、代码身份和原始逐请求延迟。身份记录包含 commit、Python executable/version 及当前环境所有安装 distribution 的名称/版本和 SHA-256 指纹。不要把输出放进含原始证据的目录。

每个配对块自动核对请求输入指纹、逐请求 HTTP 状态序列、响应 body SHA-256 和累计 body 字节。任一值不一致时，两个 arm 都标为 `invalid_pair`，该 block 不进入有效对照。失败 arm 和缺失 arm 会保留失败 run 记录，整个 block 标为 incomplete。

## 输出指标与解释

- 每 run 记录逐请求延迟、nearest-rank P50/P95/P99、顺序负载吞吐、响应状态、响应 body 字节及 SHA-256。响应 body 和状态在 arm 间必须一致，否则该次运行不能支持开关归因。
- server CPU 差值和 CPU 百分比使用单独记录的 `cpu_window_wall_seconds`：从请求循环开始到最后响应后的 CPU 采样点，不包括 flush tail；RSS 以默认 250 ms 间隔在请求循环至最后响应后的 RSS 采样点之间外部抽样，也不包括 flush tail。`elapsed_seconds`/吞吐只计客户端请求循环。额外记录 `observation_flush_tail_seconds` 和 flush 完成状态；flush tail 不计入 CPU 百分比或 RSS 峰值。RSS 峰值是抽样下界，短暂峰值可能漏掉。CPU/RSS API 不支持的平台明确输出 `null`。
- 观察输出字节包含 JSONL 文件和锁 sidecar。丢样按 `max(0, 预期测量请求数 - 完整换行的非空 JSONL 记录数)` 计算；无换行的 partial tail 单独记录字节数、不能算已写样本，并令 run incomplete。warmup 后的 reset barrier 清空 JSONL 与批量 writer 的测量计数，因此 readiness 和 warmup 不计入请求数或 drop 分类。批量 writer 分别记录 queue full、record shape/encoded size、file size、encode/write/start error、post-close reject 和 shutdown timeout；关闭时未完成的在途记录单独记为 `shutdown_inflight_unknown`。同步基线依照 JSONL 完整行数核对预期测量数，文件接近配置上限时标 `probable_file_size_limit`，其他缺失记录标 `unclassified_append_or_capacity_failure`。`server.log` 留作人工诊断，不用跨越 warmup 边界的日志推断 drop 原因。
- 批量 writer 使用每 app 有界内存队列，进程强杀会丢失未落盘队列；优雅 lifespan shutdown 会停止接收并限时 drain。达到关闭时限后，writer 记录已确认排队丢弃数和在途未知数，不保证在操作系统卡住的文件写入中准确判定在途记录是否已落盘。观测仍是 best-effort，不改变 HTTP 响应。
- 文件上限按完整 batch 预检。若剩余容量不足以容纳整个 batch，writer 会丢弃该 batch 并按 `file_limit` 计数；最多会留下约一个 batch（32 KiB）未使用的尾部空间，以避免边界处出现半条 JSONL 记录。
- 计时不启用 profiler 或 `tracemalloc`。RSS 轮询在客户端控制进程内，采样间隔需原样记录；若要评估 sampler tax，应另做 RSS sampler 开/关配对，不能将本轮数据冒充无仪器基线。
- 原始 request latency 样本可在请求层计算分位数，但同一进程内样本相关，不能当作独立运行。结果仅适用于本机顺序 loopback 路径和该只读路由。

## 当前资源限制与后续

原始同步 writer 在 run #47648845964 的三组 loopback 配对中，比关闭观测的吞吐约低 40.6%；每组 500 个请求均无丢样。该数据只描述同步实现和当时的代码/环境，不能用于宣称批量候选已改善。历史 run JSON 在 `D:\Temp\mw-request-observations-47648845964\request-observations`。本地可用内存不足时不要启动真实服务或性能实验；Uvicorn smoke test 保留在 `integration` 标记下，适合资源充足的 CI 执行，但不构成负载测试。当前不声称已测量或认证批量候选的开销。

## 真实参赛 HTTP 候选

`--workload trading` 使用真实 Uvicorn 子进程、V10 SQLite 网关和 HTTP/1.1 loopback socket。每个合成周期按固定顺序执行已认证的 participant observation、提交一个 ACME 限价买单（99 ticks，初始价100）和撤销该单。工作负载不应成交；每周期应新增两条已提交动作。观测、订单和撤单各自保留原始客户端延迟数组和 nearest-rank P50/P95/P99。每类默认只有100个样本，故P99标为 `insufficient_tail_samples`。

runner 初始化一个新的 V10 genesis 库，使用随机合成参赛凭证；它只把凭证保留在runner进程内存，并在各arm间复用同一个已封存SQLite文件副本。凭证只通过 loopback Authorization header 发送，不进入命令行、环境变量、报告或日志。报告仅包含初始库 SHA-256、输入轨迹 SHA-256、逐请求类型延迟和响应/状态/恢复摘要；不包含请求体、订单标识、凭证、逐笔成交、账本明细或数据库。临时V10库在实验临时目录中，结束后清理。原始观测 JSONL 与服务日志不上传。

服务通过 V10 gateway 的 DELETE/FULL 配置写每笔订单与撤单，报告同时记录运行中的 `journal_mode`/`synchronous`。每个arm停止后，runner调用独立 `recover_hybrid` 验证证据并新建 gateway 重放；要求状态与完整账本摘要、timeline head、evidence head hash跨arm一致，账户现金回到初值、预约/持仓归零、所有测试订单撤销、成交数为零。配对比较对完整HTTP状态序列与响应字节摘要做精确比较，不对动态字段作归一化；run ID、订单 ID、请求 key 和初始数据库均由同一固定轨迹生成。

工作流在独立的 `RUNNER_TEMP` 目录运行，先检查至少4 GiB可用内存和5 GiB磁盘。runner还对benchmark输出及临时fixture目录采样workspace；分别对观测文件（64 MiB）、服务进程RSS（1 GB）、V10文件族（1 GB）、丢样、partial tail、flush和graceful shutdown设置门禁。RSS/workspace是区间采样值，仍可能漏掉短时峰值。实验为单客户端顺序负载，不表示并发吞吐、远程网络或生产服务开销。它使用单参赛者与非成交订单轨迹，不能代替成交撮合工作负载。

小规模候选命令（真实服务仅应在资源门禁通过的CI runner运行）：

```bash
python -m marketworld.benchmarks.request_observations run \
  --workload trading --output-dir "$RUNNER_TEMP/request-observations-trading" \
  --trading-cycles 100 --trading-warmup-cycles 7 --pairs 3 --seed 20261206 \
  --rss-sample-interval-ms 250 --arms off synchronous batched
```

首次真实 Windows loopback 结果见下方 run #47678360274；既有 protocol-only run #47657823208 不代表交易路由性能，也不与该候选合并统计。

### 首次真实 V10 三臂实验：Windows 成功、workflow 失败（2026-12-06）

GitHub Actions [run #47678360274](https://github.com/111ignore6/marketworld/actions/runs/47678360274) 的 marker/source 路由验证通过，实际测量 source commit 为 `ca963056d117b186ca8296211668a5c84789ae42`（run 的 marker/head commit 为 `6de397c4d1e69660db632596a341373cd050514a`）。Windows `trading-windows` job 成功；Linux `paired-measurement` job 在 “Check runner memory and disk budget” 资源门失败，安装、集成验证和测量步骤均跳过。该门禁报告 available RAM unknown，磁盘可用空间约 93.14 GB，空间充足；失败来自 v2 ancestor memory limit 缺失，不能据此推断 runner 实际内存不足。因此整个 workflow 结论为 **failure**，不能把 Windows job success 写成 workflow 通过或跨平台结果。

Windows 实际产物 `request-observations-windows-obs-trading-win-20261206-ca9630` 已独立读取并核验：报告状态 `completed`，3 个有效配对 block × 3 arms（off / synchronous / batched），每 arm 每 block 100 个测量周期；每个周期有 observation、submit_order、cancel_order 各 100 个样本，即每 run 每种操作 100、共 9 个 run。每 arm 每 block 另有 7 个预热周期。三臂循环平衡顺序，使用同一封存 V10 初始库及同一请求轨迹；三 block 的响应状态与 body 配对校验均通过。所有 run 的 SQLite durability 为 DELETE/FULL，独立恢复和 hash-chain verification 通过；state、ledger、evidence head fingerprints 在九个 run 间一致，最终无成交、活动订单、预约或持仓，现金余额回到 fixture。三臂观测均无丢样且 flush、graceful shutdown 通过。Windows runner 的资源门及报告内数据库文件族、采样 RSS、workspace、观察文件容量门也均通过。

| block | arm 顺序与测量耗时（秒） | 每臂吞吐（req/s） |
|---|---|---|
| 01 | synchronous 6.132 → off **45.182** → batched 6.625 | 48.924 / **6.640** / 45.284 |
| 02 | off 6.031 → batched 6.411 → synchronous 6.487 | 49.744 / 46.796 / 46.244 |
| 03 | batched 6.383 → synchronous 6.095 → off 6.305 | 46.996 / 49.221 / 47.584 |

Block 01 的 off arm 耗时 45.182 秒，另外两个 block 的 off arm 为 6.031 和 6.305 秒；该 run 中订单/撤单延迟数组有数百毫秒至约 2.1 秒的长尾。它是明显异常，不能静默删掉，也不能拿 3 个 block 的中位数消除影响后再排名。现有样本不足以确定原因；后续应保留异常并增加独立配对 block，先核对宿主噪声。每 run 每种操作仅 100 样本，因此所有操作 P99 均明确标为 `insufficient_tail_samples`；不得据此比较候选。三个 block 也不足以支持稳健的总体性能结论。

隐私核验限于已上传 JSON：报告没有请求体、token、订单 ID、账本明细或数据库；artifact 未上传 server log、观测 JSONL 或 SQLite 文件。报告的 `request_path` 为 null。artifact 中的九份 `run.json` 含 `server_log` 绝对路径元数据（形如 `D:\\a\\_temp\\...\\server.log`），身份记录还包含 `identity.python_executable` 的绝对路径（Windows hosted toolcache 下的 Python 可执行文件）；对应日志本身未上传。因此 artifact 仍含路径元数据。完整逐请求延迟数组和环境/指纹信息也仍在 JSON artifact 中。Windows 原始 JSON artifact 保留 7 天，以上证据记录来自 artifact 自主核验。

该实验证据仅覆盖一个 Windows hosted runner、单参与者、顺序 loopback HTTP/1.1、非成交订单与撤单轨迹。它不认证 Linux、远程网络、并发、撮合、跨平台一致性能或百万规模。详见 [run #47678360274](https://github.com/111ignore6/marketworld/actions/runs/47678360274) 与 [性能基线记录](performance-baseline.md#真实-v10-参赛请求三臂实验2026-12-06)。

### SQLite 事务阶段诊断

为定位后续交易路由长尾，现有 `StageProfiler` 启用时可分别记录 `sqlite_store_lock_wait`（等待进程内 `RLock`）、`sqlite_begin_immediate`（SQLite `BEGIN IMMEDIATE`，包含其锁等待）、`sqlite_transaction_body`（事务调用者执行区间）和 `sqlite_commit_sync`（SQLite commit 调用区间）。这些阶段边界不重叠；事务 body 汇总 SQL 与调用者的 Python 工作，不细分单条 SQL。启用时只记录阶段时间、CPU 和既有逻辑字节计数，不收集 SQL 文本、绑定参数、请求内容、订单标识或 token。阶段数据可帮助区分应用锁竞争、SQLite 写锁等待、事务体工作和提交延迟，但单次异常归因仍需重复实验及宿主噪声对照。

#### profiler 开关配对诊断（2026-12-07）

GitHub Actions [run #47707167275](https://github.com/111ignore6/marketworld/actions/runs/47707167275) 对同一 Windows hosted runner、干净源代码 `0f4df191ad834c0e7c13b0e2c85c6a6e5705d520`、DELETE journal / `synchronous=FULL` 和认证 V10 observation/order/cancel loopback trace，交替比较 StageProfiler off/on。共 3 个有效配对块，每臂每块 100 次循环、每臂 7 次预热，顺序为 on/off、off/on、off/on；语义等价、独立恢复、优雅退出和 1 GB 文件族/RSS/workspace 门均通过。该诊断用于观察仪器开销与阶段分布，不构成吞吐认证。

开启 profiler 的三组 arm 中，`sqlite_commit_sync` 各累计 200 次调用，wall time 分别为 **5.421 / 6.435 / 9.404 s**，对应事务工作线程 `thread_time` 为 **0.141 / 0.172 / 0.172 s**；这些 wall time 约占对应 arm 测量 elapsed 的 84–86%。另外三组分别为：`sqlite_transaction_body` 0.639 / 0.622 / 1.306 s（事务工作线程 `thread_time` 0.250 / 0.188 / 0.156 s），`sqlite_begin_immediate` 0.013 / 0.013 / 0.013 s，`sqlite_store_lock_wait` 0.0004 / 0.0004 / 0.0004 s。四阶段的 200 次调用数仅针对各 profile-on arm；profile-off 不采集阶段指标。commit wall time 显著高于其线程 CPU time，说明该调用的大部分经过时间不在当前事务工作线程执行；这不足以单独证明具体由 fsync、设备、宿主调度或某一 I/O 层导致。

按各配对块 profile-on 相对 profile-off 的顺序吞吐，变化为 **+13.6%、−10.6%、−30.4%**，方向不一致；这批数据无法给出稳定的 profiler 税估计，也无法确认此前约 45 秒长尾的根因。每类交易延迟每臂仅 100 个观测，P99 均标记 `insufficient_tail_samples`，不用于尾延迟排名；3 个配对块仅属探索性筛查。报告还记录 profile-on 服务进程 CPU 0.656 / 0.656 / 0.734 s、采样 RSS 约 59.8 / 59.9 / 60.3 MB。workspace 250 ms 采样峰值为 313,892 B（219 个采样点），属于采样下界，无法排除采样间隔内的短暂峰值。StageProfiler 首次阶段采样会在计时器外同步读取 RSS/workspace，但计入请求延迟；因此 on arm 的请求延迟包含该额外采样开销。

本 run 的 artifact 只提供受限汇总和运行 JSON；文档不保存逐请求延迟数组。结果只覆盖 Windows 上的短 loopback trace，不代表 Linux 已认证，也不能外推到长时间、高并发或百万级交易。完整资源门和配对条件见 workflow artifact `sqlite-transaction-profile-sqlite-profile-20261207-01`；尚需增加独立配对块并完成 Linux 对照，才能评估稳定的 profiler 税或解释宿主长尾。

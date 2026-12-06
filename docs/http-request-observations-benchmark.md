# HTTP request observations 开销基准

状态：可复现的低负载 loopback harness 已实现；尚无实测结果，当前未认证开关开销。

## 测量对象和边界

`marketworld-request-observations` 每个 arm 都启动新的 Uvicorn 子进程，经真实 HTTP/1.1 loopback socket 顺序访问 `GET /api/v1/protocol`。开关 arm 通过 `create_app(..., request_observations_path=...)` 挂载现有 middleware，关闭 arm 不挂载。该只读路由不访问数据库，确保两组执行相同应用逻辑和响应内容，并将测量聚焦在 middleware 记录开销。

它测量真实本机 TCP/HTTP 请求路径，不能代表远程网络、TLS、并发客户、认证参与者 observation、生产部署、多 worker 或业务写请求性能。不得把旧 TestClient 测量当作网络性能。服务以单 worker、HTTP/1.1 keep-alive 运行，客户端依次发请求；每个请求的延迟包括客户端调用、loopback socket、Uvicorn/ASGI 和完整响应读取。吞吐是该顺序负载的请求数除以测量 wall time。

## 配对与复现

每个 block 的 on/off arm 使用新服务进程、相同路径、请求数、预热数、Python 环境和端点。AB/BA 顺序由固定 seed 随机化，并在 blocks 间尽量平衡。预热请求不计入延迟样本和输出记录；服务启动、连接建立和预热都在计时区间外。测量请求使用一个持久 HTTP/1.1 连接。

默认运行是 3 个配对 block，每个 arm 每 block 500 次测量请求与 20 次预热。默认总计 3,000 个测量请求；这是低负载初筛配置，单 arm 500 个样本的 P99 标为 `insufficient_tail_samples`。至少 10,000 个符合粒度的请求观测才可把 P99 用于候选比较；即便达到该数，独立配对 block 仍是系统间推断单位。该 CLI 对总请求数、每 arm 请求数、block 数和预热设置设硬上限，避免误触发无限负载。

```powershell
python -m marketworld.benchmarks.request_observations run `
  --output-dir runtime/request-observations-2026-12-06 `
  --requests 500 --pairs 3 --warmup 20 --seed 20261206
```

指定目录必须是新目录或空目录。正式 benchmark 只允许干净 Git worktree；dirty 或无法读取 commit 时拒绝启动。每个 run 保存 `run.json` 和 `server.log`，顶层 `report.json` 汇集 pair 顺序、环境、代码身份和原始逐请求延迟。身份记录包含 commit、Python executable/version 及当前环境所有安装 distribution 的名称/版本和 SHA-256 指纹。不要把输出放进含原始证据的目录。

每个配对块自动核对请求输入指纹、逐请求 HTTP 状态序列、响应 body SHA-256 和累计 body 字节。任一值不一致时，两个 arm 都标为 `invalid_pair`，该 block 不进入有效对照。失败 arm 和缺失 arm 会保留失败 run 记录，整个 block 标为 incomplete。

## 输出指标与解释

- 每 run 记录逐请求延迟、nearest-rank P50/P95/P99、顺序负载吞吐、响应状态、响应 body 字节及 SHA-256。响应 body 和状态在 arm 间必须一致，否则该次运行不能支持开关归因。
- server CPU 差值和 CPU 百分比使用单独记录的 `cpu_window_wall_seconds`：从请求循环开始到最后响应后的 CPU 采样点，不包括 flush tail；RSS 以默认 250 ms 间隔在请求循环至最后响应后的 RSS 采样点之间外部抽样，也不包括 flush tail。`elapsed_seconds`/吞吐只计客户端请求循环。额外记录 `observation_flush_tail_seconds` 和 flush 完成状态；flush tail 不计入 CPU 百分比或 RSS 峰值。RSS 峰值是抽样下界，短暂峰值可能漏掉。CPU/RSS API 不支持的平台明确输出 `null`。
- 观察输出字节包含 JSONL 文件和锁 sidecar。丢样按 `max(0, 预期测量请求数 - 完整换行的非空 JSONL 记录数)` 计算；无换行的 partial tail 单独记录字节数、不能算已写样本，并令 run incomplete。warmup 后先清空 JSONL，因此 warmup 行和 warmup 期间的日志不会计入请求数或 drop 分类。只有测量阶段 JSONL 接近配置上限时才标 `probable_file_size_limit`；其他缺失记录标 `unclassified_append_or_capacity_failure`。`server.log` 留作人工诊断，不用全程日志推断 drop 原因，避免把 warmup warning 错归入测量区间。
- 计时不启用 profiler 或 `tracemalloc`。RSS 轮询在客户端控制进程内，采样间隔需原样记录；若要评估 sampler tax，应另做 RSS sampler 开/关配对，不能将本轮数据冒充无仪器基线。
- 原始 request latency 样本可在请求层计算分位数，但同一进程内样本相关，不能当作独立运行。结果仅适用于本机顺序 loopback 路径和该只读路由。

## 当前资源限制与后续

本地创建 harness 时可用内存约 0.99 GiB，复查时降至约 0.89 GiB，低于仓库性能协议的资源安全门，因此没有运行性能测量或真实 loopback 集成测试。测试套件包含单请求 Uvicorn 子进程 smoke test，适合由 CI 在资源充足时执行；它不是负载测试。目标机器应在无并发 benchmark 且内存满足资源门时先用默认轻负载初筛；保留全部 run 文件、SHA 和失败状态。任何更大重复数或并发压测都应先检查可用内存和磁盘并由独立远端 runner 执行。当前不声称已测量或已证明开关无显著开销。

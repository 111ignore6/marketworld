# V14 / Lab 产品化（Windows 优先）

2026-12-27：先完整交付后端，再开展性能升级。此切片不是启动新一轮存储
实验，也没有改变历史百万级认证的门槛。V14 是 schema 14 的 k-way
locator（fanout 8）；Lab 是它的 reservation-history 检查点编码，并非第三个
并行运行的引擎。

## 本次产品变更

- `marketworld init --engine v14-lab --manifest run.json --output market.sqlite3`
  创建真正 schema 14 数据库。仅有临时 genesis bootstrap V8；独立核验成功
  后发布一个文件，不做双写，也不改旧数据库。
- `marketworld serve --database market.sqlite3` 识别 schema 14，支持正常参赛
  协议、幂等、重启、检查点与封存；V14 新检查点使用 Lab，封存使用原有
  zstd-19、精确还原的紧凑事件编码和成交引用。保留 V10 可读写入口。
- `marketworld preview --engine v14-lab --output market.sqlite3` 对应可信本地
  控制入口；已存在的受支持数据库按其实际 schema 打开。
- `marketworld demo --engine v14-lab --output demo` 执行真实 HTTP 的两个
  独立参考客户端，并经检查点、封存、独立恢复、重启、回执、私有成交及
  评分复查。Windows 便携版 Start.cmd 使用此路径。
- 批量参赛计划可显式指定 `"storage_engine": "v14-lab"`，选项进入冻结
  批量承诺和 trial identity。每场参赛只保留一个 schema 14 数据库，完成
  后封存，评分复验实际格式、检查点编码和市场状态。旧 v1 计划省略字段
  仍按原 V8 参赛世界运行，保留既有承诺及历史结果。便携 Batch.cmd
  新样例使用 V14 Lab；不是让旧批次在恢复时偷偷换引擎。
- Windows CI 在便携验收成功后保留 ZIP 和 SHA-256，支持用户取得实际运行
  过的同一份包。后续 Windows control-host 草稿切换新建 CLI Demo、Init、Preview 默认为 V14 Lab，
  schema 2 批次默认 Lab；以显式 V10 和旧 schema 1 作为回归基准。两项 Windows CI
  验收前，仍不能把草稿分支当成正式发布。

## 验收与边界

产品门槛：独立写入/评分复验、两种协议、异常中断失败记录、封存后旧回执
和新订单、无覆盖、原始数据库不变、Windows 无系统 Python 及出站阻断。
V14 与 V8 业务状态/独立指标对照必须相同（字节/检查点/哈希链表征不要求
相同）。V14 Lab 依赖 zstandard，便携包已包含 storage-next 依赖。

历史 V14 100k 和百万级专项结果不能直接等同于此产品链性能。完整百万
矩阵未通过，检查点预算、长 ID 撤单、恢复时间与压力边界仍须在后续性能
阶段保留证据验证。封存后的 SQLite freelist 不等于已回收磁盘空间。
当前只承诺可信 Windows 本地实验，不宣称不可信远程运行环境或系统级
沙箱。正式默认切换及前端交接在 Windows 端到端验证通过并记录包哈希后
推进，不引入新存储格式。

## Independent acceptance extension

Independent reviews of the precise Windows product candidate add regression tests
for the V10/V14 HTTP demo, both batch schema versions, and a durable write fault
after sealing (503, no speculative receipt, unchanged recovered state, and same
idempotency key succeeds after reopening). A separate real CLI host test includes
authentication, duplicate registration, automatic scheduling of four external
trials, read-only replay, stopping an active worker, root-lock release, new
operator token on restart, new dispatch, and offline backup/restore. The
independent Linux source checks passed; they are not proof of the packaged
Windows console entry point. The Windows acceptance now runs the extracted
`ControlServer.cmd` using its bundled interpreter and exercises those same six
checks with bounded waits. This is an acceptance-only extension; no engine or
scoring production code changes.

Windows exact-artifact acceptance initially failed at the foreground control
host's Ctrl+Break: the CMD process returned exit code 3 before root-lock and
restart assertions. The packaged Uvicorn restores the Windows SIGBREAK
handler and replays the signal after ASGI graceful shutdown. A default CRT
termination may bypass Python context cleanup. The control CLI now temporarily
installs Python's interrupt handler for SIGBREAK so the outer root-lock and
registry scopes unwind, then restores the caller's previous handler. The
acceptance requires both ASGI shutdown messages, normal lock release,
interrupted worker evidence, restart and fresh dispatch; it still rejects
exit code 3. The precise fixed Windows candidate is rebuilt and tested before
publishing the portable archive. The prior #21 ZIP is a provisional build,
not the final delivery.

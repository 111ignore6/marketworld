# Storage Next — 原生内核与 SN1 兼容验证

日期 2026-12-01，主开发分支 work/storage-next。V8 在线权威存储不变。

## 交付
- Python _column 先按精确编码长度选择 plain/dictionary/FOR/delta（保持 v1 tie order），仅构造最终候选；重复标量仅编码一次。字节格式不变。
- 独立可选 Rust/PyO3 package native/block-kernel。u128 支持 v1 65 位差分，限制行数、位宽、长度与 padding。默认 Python，无 Rust 工具链或额外运行时依赖；显式 MARKETWORLD_BLOCK_KERNEL=rust 才启用。缺失/不兼容失败，不静默回退。不是 SIMD 或全 Rust 引擎。
- 增加固定 v1 字节向量、宽度边界差分、完整流字节等价和错误 padding 测试；SN1 增加 source/restored 完整 export_state 指纹（含 journal）及发布失败不修改源库、不残留目标的测试。
- 独立 Linux/Windows workflow 编译可选 wheel、运行完整 Python 测试及 Rust 模式 archive/codec 测试、同源 matched 10k actions 交替五次，统计中位数和独立 cProfile 热点。只上传 JSON；不提交 build/target。
- 上轮 f89c304 的专用 CI 46573574147、普通回归 46573574199 均已成功。

## 验收边界
当前提交尚需 CI 核对。测量仅覆盖事件块投影，不是整库恢复或撮合吞吐；不得宣称 Rust 必然更快或整个系统提速。默认生产路径保持 Python。构建锁文件、轮子发布、长周期高基数与 Windows 用户机器仍需完善。完整历史哈希版本兼容、真正故障注入、独立 run 归档/安全回收、百万级内存/时间认证仍未完成。后续根据热点决定 Rust 扩展、批量恢复或替代算法，避免重复构造对象。无实际清理或 main 合并。

## 已核对的验收状态

- 最终代码 cee8b63：[基础 quality 46574667079](https://github.com/111ignore6/marketworld/actions/runs/46574667079) 通过；Ruff、Mypy（39 files），211 passed / 18 skipped / 1 warning。新增 eager v1 对照通过。未安装 native/可选压缩库的差分用例按预期跳过。
- 初版 e7b3728 的 native workflow 配置失败（job env 中使用 runner 路径）；d0b31a0 调整至 step，7b448ec 修正 Ruff ContextVar 和 import 检查；2bbf812 的 profiling 类型访问仍触发 lint，cee8b63 修正为 cast，并增加原始编码对照。早期 [native 46574496341](https://github.com/111ignore6/marketworld/actions/runs/46574496341) 两平台 wheel build 已成功，但整个 workflow 因 Python 静态检查失败，不是原生验收通过。
- 最终 [native 46574667128](https://github.com/111ignore6/marketworld/actions/runs/46574667128) 运行中；[普通性能回归 46574667035](https://github.com/111ignore6/marketworld/actions/runs/46574667035) 运行中。截至本次记录没有有效配对数据，不宣称 Rust 加速倍数。CI 为原生 workflow 加入同分支取消旧任务，减少重复编译。
- 历史完整 SN1 上轮 f89c304 的专用测试和性能回归已通过（46573574147、46573574199）。下一轮必须先读最新 native artifact，分别评估跨语言对象转换、位循环、SQLite 与全恢复开销；位打包若不是主要瓶颈，应迁移更大的批处理单元，而非继续微优化小函数。

## Native results and portability follow-up

Linux CI 46574667128 / job 142394047750, tested code cee8b63: 229 passed / 1 warning; 23 Rust-mode archive/codec tests passed. Artifact 15452372134 read. Five alternating paired runs, same read-only source, 10,000 actions / 5,000 fills / 15,004 total rows. Python median export 121.455 ms, verified decode 62.681 ms; Rust 120.096 ms / 62.113 ms. Both 705,489 bytes and identical stream SHA-256. Roughly 1.12% and 0.91% lower time: not a material end-to-end speedup. Separate cProfile Python self time: row_input_bytes 85.930 ms, _column 71.110 ms, len 52.153 ms, Reader.take 46.471 ms, _scalar 40.224 ms, isinstance 37.081 ms, _read_scalar 34.082 ms. These instrumented samples are not wall-clock benchmark measurements. Bit loops are not dominant. Keep native opt-in; next native design should process whole columns/blocks with fewer crossings and eliminate duplicate row-budget scans, then compare full archive and recovery stages.

Windows job 142394048082 built its wheel, but mypy failed in pre-existing profile/checkpoints resource.getrusage/RUSAGE_SELF references (Windows has no resource module); tests and timings not executed. Explicit Windows guard added to both RSS helpers; return None rather than invent RSS, and native workflow triggers on those files. Latest rerun required before Windows acceptance. Installed wheel size, peak memory and full recovery timing remain outstanding. Python default remains unchanged. Do not claim a measured speedup from lazy encoding versus SN1 across different runners.

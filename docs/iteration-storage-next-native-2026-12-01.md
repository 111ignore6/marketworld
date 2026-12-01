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

# Storage Next — 完整列式块原生化

日期 2026-12-01。开发分支 work/storage-next；V8 在线权威数据库和 Python 默认不变。

## 本轮实现
- Rust/PyO3 kernel 0.2：每个块一次调用 encode_columns/decode_columns，原生实现 plain/dictionary/FOR/zigzag delta/bit packing，按 v1 精确长度及 tie order 选择。u128/i128 支持极端 int64 与 65-bit 差分。编码将拥有的数据移入 GIL-free 计算；解码创建 Python 值并复用字典对象。拒绝无效 tag、UTF-8、字典引用、padding、溢出、超限或截断。原生限制 64 列（现行 v1 表远低于此），16,384 行和 64 MiB 保守展开预算。解码仍需 GIL，未实现 SIMD。
- python（默认）、rust-bit（0.1 位循环）和 rust（ABI 2 全块）三路选择；缺失或不兼容模块报错，不自动回退。分块 writer 使用已预算检查路径，消除重复 Python 行遍历；独立公开 encode_rows 仍检查输入预算，native 再独立验证。
- 差分测试包含 int64 两端、Unicode、NULL/空字符串/空 BLOB、长随机序列、跨后端字节及类型等价、损坏列和超限字典。专用 CI 原生三路在同源数据轮转五次，报告投影中位数，并分开记录一次完整归档/恢复验证样本。
- 文档、代码、测试同提交；不改格式、API、交易规则、回收命令或主分支。

## 验收
前轮 b5b1d1f 基础 CI 46575058132 成功；Windows 复验 46575058183 及其它性能测试需按最终状态核对。本轮编译、测试、测量未完成时不得声称加速。已知边界：Python 和 Rust 维护两套 codec，需保持字节级差分；Rust 解码创建 Python 对象，恢复还有 SQLite 写入、校验及 RunManager 重放成本。完整冷档案单次耗时不等于稳定速度；Windows 本机、依赖安装体积、100k/1m 真实负载与峰值内存/磁盘仍待认证。新 .mwn 不用于热库清理。

## 下一阶段
基于实际数据决定 Rust 是否晋升；若收益有限，应定位 archive manifest/digest/SQLite/replay 等阶段，推进批量事务与统一状态恢复，避免仅优化编码。保持市场 benchmark 交付并行推进。
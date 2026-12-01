# Storage Next — 完整恢复链路优化

日期 2026-12-01，主分支 work/storage-next。线上 V8 与默认 Python 不变。

## 上轮验收
effba80: Linux/Windows 原生 CI 46575906882 success；quality 46575906927 success；performance 46575906873 success。原生可选轮子及全块差分已跨平台通过；不能视作用户本机或百万级认证。

## 本轮实现
- 压缩 member SHA-256/长度验证与解码同一读流，完整 footer、块哈希、外层 ZIP CRC 和 manifest stream digest 均验证，失败发生在暂存库事务提交前。仍保留完整逻辑摘要、checkpoint digest 和正常恢复/原始哈希链。创建档案时源库与重建库逐字段比较不变。
- 按固定表顺序生成一次 INSERT SQL；executemany 最多 1024 行、8 MiB 保守缓冲预算，单行超过缓冲阈值单独处理（仍受全局和块预算）。不禁用外键、唯一索引或 timeline anchor trigger。所有暂存写入同一事务，失败不发布。
- 摘要每行合并 update，哈希域和字节序不变；保留恢复前后两次独立逻辑摘要检查，未删除证据验证。
- restore_stage_seconds 分开报告 manifest、decode_insert_commit、pre_recovery_evidence、integrity_and_recovery、post_recovery_evidence；完整归档还包括导出、源库比对、发布等未纳入这五项的耗时。
- 拒绝目标 SQLite sidecar（wal/shm/journal），发布前复查；仍要求离线独占操作，外部进程创建 sidecar 的竞态不能由检查完全消除。
- 测试覆盖跨多个批次、正确块但错误整体摘要、已有 sidecar、晚期插入异常后不发布/清理暂存；原有全状态、逐行、跨语言、故障和检查点测试保留。无格式变更、无数据删除、无 main merge。

## 验收
实际结果以本轮代码 SHA / CI 为准。性能数据不能把不同 runner 的单次耗时当作因果加速，当前原生 workflow 记录单次全恢复和五轮投影；后续需同机旧/新实现对照、100k/1m、RSS/临时磁盘和阶段内部进一步拆分。当前实现未将 replay 移入 Rust，也未提前切换在线存储。原始 V4 历史 hash 兼容 fixture 仍是未解决的独立任务。

## 已核对的实测

Previous effba80 cross-platform CI 46575906882 passed; artifacts 15452269806 (Linux) and 15452418949 (Windows) inspected. Five paired projection samples, all original decoded rows/types and stream digests equal within each platform. Python/full Rust median export 106.183/62.307 ms Linux and 162.206/102.622 ms Windows; decode 62.070/10.313 ms Linux and 107.580/15.981 ms Windows. Wheel compressed sizes 213081 B Linux and 123223 B Windows. These are wheel bytes, not installed footprint or toolchain. Full archive and restore on each platform verified, single samples only.

Current 5932faa Linux native CI 46589295976 job 142442856330, artifact 15457724784 inspected. Default quality 46589296124: Ruff/Mypy passed (39 files), 215 passed/21 optional skips/1 warning. Linux native 236 passed/1 warning, explicit Rust archive/codec 26 passed. Same 10k actions/5k fills: all three projection streams 705721 B, equal digest, exact decoded rows/types. Five rotating repeats Python 86.087/53.459 ms, rust-bit 88.122/53.770 ms, full Rust 54.706/8.976 ms (export/decode). Single complete archive/restore for all three modes: 707475 B, verified; Python 1.65934/1.31827 s, rust-bit 1.54615/1.34490 s, Rust 1.45050/1.30275 s. Rust stages: manifest 0.219 ms, decode_insert_commit 156.795 ms, pre_recovery_evidence 61.574 ms, integrity_and_recovery 1017.905 ms, post_recovery_evidence 65.280 ms; other overhead ~0.98 ms. Integrity/recovery is 78.14% of total; must split further into SQLite integrity/FK, hash-chain verification, checkpoint reconstruction and simulation replay. Do not interpret cross-run single samples as before/after causal improvement. No same-machine legacy/current comparison yet.

截至本次记录，最新 Windows、常规回归和完整实验任务仍需确认最终状态。下一阶段优先拆解 RunManager 恢复及哈希链热点，研究批量回放与紧凑账本；保留所有原始验证，不盲目将整个市场引擎迁移至 Rust。
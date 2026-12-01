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

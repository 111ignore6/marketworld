# MarketWorld V8 回收验收与 Timeline 布局实验

日期 2026-12-01。分支 `work/timeline-layout-lab`，基于 V8 代码 7ed2ee0。产品 schema 不变。

## V8 实测回收结果
[quality](https://github.com/111ignore6/marketworld/actions/runs/46569448445) 189 passed / 1 warning，Ruff、Mypy 均通过。初次提交 6ccc809 的 CLI 变量复用导致 Mypy 失败，7ed2ee0 已修复。[end-to-end](https://github.com/111ignore6/marketworld/actions/runs/46569448498) passed，artifact 15449960634。10k participant actions / 5k fills，主数据库 3,391,488 B → 53,248 B；ZIP 单份 971,311 B，双副本和热库合计 1,995,870 B（减少约 41.15%）。不含 SHM/WAL 和临时文件，回收后测量时 WAL=0、SHM=32,768 B。保留 run tombstone，另一实验哈希链有效。检查 1 run、2 participants、10,006 timeline、5,000 fills、1 checkpoint。只允许离线、双副本、逐字段核对、明确 --apply 和 confirm id；两副本同设备不能防物理故障。无自动清理。大规模及 Windows 未验证。此前长周期 workflow 46569338030 尚需核对结果。

## 本轮工作
新增 storage_layout.py：使用相同的只读源文件与临时隔离 SQLite，三种布局：原始 TEXT；对 run/event/participant/instrument/buyer/seller 字典编码；再加入 timestamp 字典。覆盖 timeline、trade、幂等唯一索引，包含字典及其唯一索引；保留所有原始 BLOB、回执、action_id、订单 ID、交易 ID。逐字段与存储类等价比较，验证 FK、索引回执读取以及重复动作拒绝。每种布局三次测量、轮换顺序；输出每轮及中位数，包含 dbstat 对象空间（支持时）。临时文件不提交 Git。源库须停止写入；对照不模拟在线交易写入、触发器、网络、全库恢复。并非生产 schema 变更。CI 测 matched 5k / multi 1k 的实际合成记录。

## 下一步
完成实际 artifact 数据核对后确定是否值得实施生产整数键迁移。必须保留公开字符串 ID、哈希 v1–v4、幂等唯一性、旧档案恢复、事务 fencing；采用独立迁移试验及真实 gateway A/B。百万级 V8 认证与大规模归档尚未完成。不得自动合并 main 或清理真实数据。

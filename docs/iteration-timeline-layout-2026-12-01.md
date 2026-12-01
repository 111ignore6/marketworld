# MarketWorld V8 回收验收与 Timeline 布局实验

日期 2026-12-01。分支 `work/timeline-layout-lab`，基于 V8 代码 7ed2ee0。产品 schema 不变。

## V8 实测回收结果
[quality](https://github.com/111ignore6/marketworld/actions/runs/46569448445) 189 passed / 1 warning，Ruff、Mypy 均通过。初次提交 6ccc809 的 CLI 变量复用导致 Mypy 失败，7ed2ee0 已修复。[end-to-end](https://github.com/111ignore6/marketworld/actions/runs/46569448498) passed，artifact 15449960634。10k participant actions / 5k fills，主数据库 3,391,488 B → 53,248 B；ZIP 单份 971,311 B，双副本和热库合计 1,995,870 B（减少约 41.15%）。不含 SHM/WAL 和临时文件，回收后测量时 WAL=0、SHM=32,768 B。保留 run tombstone，另一实验哈希链有效。检查 1 run、2 participants、10,006 timeline、5,000 fills、1 checkpoint。只允许离线、双副本、逐字段核对、明确 --apply 和 confirm id；两副本同设备不能防物理故障。无自动清理。大规模及 Windows 未验证。[V8 长周期复验](https://github.com/111ignore6/marketworld/actions/runs/46569338030) 已通过，执行 SHA 6ccc809（后续 7ed2ee0 仅修复 CLI 类型变量冲突）。100k actions / 50k fills，checkpointed database 33,079,352 B，full replay 33,211,192 B；恢复 64.053/80.675 s；peak RSS 94,994,432/96,153,600 B；状态指纹一致。三种 10k 形态亦通过。单次共享 runner 数据不构成固定延迟承诺。

## 本轮工作
新增 storage_layout.py：使用相同的只读源文件与临时隔离 SQLite，三种布局：原始 TEXT；对 run/event/participant/instrument/buyer/seller 字典编码；再加入 timestamp 字典。覆盖 timeline、trade、幂等唯一索引，包含字典及其唯一索引；保留所有原始 BLOB、回执、action_id、订单 ID、交易 ID。逐字段与存储类等价比较，验证 FK、索引回执读取以及重复动作拒绝。每种布局三次测量、轮换顺序；输出每轮及中位数，包含 dbstat 对象空间（支持时）。临时文件不提交 Git。源库须停止写入；对照不模拟在线交易写入、触发器、网络、全库恢复。并非生产 schema 变更。CI 测 matched 5k / multi 1k 的实际合成记录。

## 下一步
完成实际 artifact 数据核对后确定是否值得实施生产整数键迁移。必须保留公开字符串 ID、哈希 v1–v4、幂等唯一性、旧档案恢复、事务 fencing；采用独立迁移试验及真实 gateway A/B。百万级 V8 认证与大规模归档尚未完成。不得自动合并 main 或清理真实数据。

## 本轮质量验证

[quality 46570013981](https://github.com/111ignore6/marketworld/actions/runs/46570013981)，代码 6664ece：Ruff、Mypy（33 个源文件）、pytest 190 passed / 1 warning。布局单元测试覆盖三种布局与两次测量，真实数据逐行相等、唯一索引拒绝重复动作。实际大样本布局测量见 [performance 46570013980](https://github.com/111ignore6/marketworld/actions/runs/46570013980)，已通过，artifact 15449354507 已实际读取。

## 布局实测（每种布局三次，同一 runner 轮换顺序）

| 负载 | TEXT | 字典 | 字典+时间戳 |
|---|---:|---:|---:|
| matched 5k (10006 timeline / 5000 fills) | 3325952 B | 2600960 B | 2437120 B |
| multi 1k (2004 timeline / 1000 fills) | 675840 B | 536576 B | 503808 B |

matched 的增强字典布局总文件减少 26.72%；multi 减少 25.45%。matched 对象占用：timeline 2170880→1695744 B；幂等索引 528384→299008 B；成交表 622592→430080 B；字典及其唯一索引合计 8192 B。matched 三次中位数：构建 40.45→41.28 ms；timeline 扫描 12.67→16.39 ms；成交扫描 5.28→5.61 ms；1000 次索引查询 10.57→11.31 ms。所有布局逐字段等价，重复动作拒绝检查通过。实验未包含在线事务、原始 trigger、全库恢复、长周期 timestamp 基数及高参与者规模，不得外推为生产容量或吞吐承诺。下一步先在候选迁移分支验证真实 gateway 的写入和恢复开销，尤其关注 timeline 连接扫描约 29% 的额外成本；考虑时间戳作为独立编码策略。生产 schema 仍为 V8。

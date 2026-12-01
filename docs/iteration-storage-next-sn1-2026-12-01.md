# SN1 — 完整逻辑归档与恢复

日期 2026-12-01，正式开发分支 work/storage-next。代码 fc7af115；后续同轮增加 manifest 严格校验及损坏源检查点测试。V8 仍为唯一线上权威存储。

## 本轮交付
- 冻结 wire_schema.py（独立于 benchmarks），保留 MWNEXT v1 事件投影，新增 MWARCH v1 六表逻辑流与 .mwn 容器。
- 以行数和保守字节预算共同分块；SQLite LENGTH limit 约束源行长度，严格拒绝超限。不是全进程 RSS 上限。
- archive-next 创建同源只读快照的全表流，清单记录完整流 SHA-256、逐表行数及逐字段摘要；ZIP_STORED 不重复压缩。临时独立 V8 数据库重建原索引、主键、FK 和 timeline head；原始哈希链、checkpoint blob digest、常规恢复与清单复核，创建端进一步逐字段与原库比对后无覆盖发布。
- restore-next 同样验证清单、流、块、顺序、大小、原始证据；失败不发布目标。源数据保留。包含 archived_runs 目录但不递归打包外部历史档案。默认 Zstd，可选 Deflate/LZ4；默认 2 GiB 存储流和保守解码字节上限，不等于磁盘/内存峰值。
- 新格式尚不可用于 reclaim-run；旧 ZIP 命令保持兼容。仅离线可信数据、同目录硬链接发布，Windows 和目录崩溃持久性未认证。
- 格式契约 docs/storage-next-format-v1.md；README/AGENTS/架构/路线同步。

## 验收
代码 fc7af115 的 [基础 CI](https://github.com/111ignore6/marketworld/actions/runs/46573170420) Ruff/Mypy 37 files、204 passed / 6 optional skips / 1 warning。专用 [CI 46573170453](https://github.com/111ignore6/marketworld/actions/runs/46573170453) 已成功完成（210 passed / 1 warning），artifact 15451445675 实际下载并读取。回归 [46573170406](https://github.com/111ignore6/marketworld/actions/runs/46573170406) 已成功。后续硬化提交 f89c304 的基础 CI 46573574105 已通过，206 passed, 6 skipped, 1 warning in 3.34s；专用 CI 46573574147 与性能回归 46573574199 截至此次更新仍在执行，须按最终状态核对。没有声称 SN1 全部验收或百万动作实测。

## 后续
先核对完整归档与旧 ZIP 的同源体积、恢复耗时；补充历史格式 fixture、完整状态指纹、异常故障注入、单实验归档和显式回收集成。再进入 SN2 的 Parquet/Vortex、规模、RSS/磁盘峰值与 Windows 认证。禁止自动清理、合并 main 或提前改线上存储。保留完整证据。

## 首次完整归档同源实测

代码 fc7af115，CI 46573170453，artifact 15451445675。原库 3,354,624 B；单 run（running/tick=0）、2 participants、10,004 timeline rows（10,000 durable actions）、5,000 fills、0 checkpoint、0 archived_runs。旧 ZIP 975,100 B，创建及验证 1.901960 s；新 .mwn 列式 Zstd 707,407 B，创建及验证 2.714201 s；新格式独立恢复 2.314487 s，restored database 3,354,624 B，verified=true，head 10004 / revision 10000。相对旧 ZIP 小 27.45%，相对原库小 78.91%。新格式创建流程额外构建独立库并核对所有原始行，时间不可直接视为单纯压缩算法比较；未对旧 ZIP 同口径独立恢复计时。带检查点和归档目录的 roundtrip 通过小规模单测，不属于本次性能样本。规模、RSS、WAL/临时峰值、Windows、跨版本历史 fixture 和故障注入仍未认证。不得用此数据宣称百万级完整档案大小或生产性能。

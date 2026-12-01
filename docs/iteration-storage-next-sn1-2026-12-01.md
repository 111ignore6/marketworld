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
代码 fc7af115 的 [基础 CI](https://github.com/111ignore6/marketworld/actions/runs/46573170420) Ruff/Mypy 37 files、204 passed / 6 optional skips / 1 warning。专用 [CI 46573170453](https://github.com/111ignore6/marketworld/actions/runs/46573170453) 已通过安装可选依赖和静态/测试阶段；端到端实测另见 artifact，最终结论尚未读取。回归 [46573170406](https://github.com/111ignore6/marketworld/actions/runs/46573170406) 已启动。后续硬化提交需重新验收。没有声称 SN1 全部验收或百万动作实测。

## 后续
先核对完整归档与旧 ZIP 的同源体积、恢复耗时；补充历史格式 fixture、完整状态指纹、异常故障注入、单实验归档和显式回收集成。再进入 SN2 的 Parquet/Vortex、规模、RSS/磁盘峰值与 Windows 认证。禁止自动清理、合并 main 或提前改线上存储。保留完整证据。

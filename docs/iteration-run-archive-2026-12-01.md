# MarketWorld 单实验归档与字典编码实验交接

日期：2026-12-01。分支 `work/run-archive-storage-lab`，基于 PR #3 分支 d55b305。产品 schema 保持 V7。

## 变更
- `59ef36a`：archive-run，限定 completed/failed，schema V7。只读源事务、显式字段、流式复制参与者/时间线/成交/检查点，保留原始 run anchor 与交易哈希，比较 head sequence/hash，正常恢复验证，ZIP 无覆盖发布。无其他 run 数据，无源文件删除。restore-db 生成新库，不合并到已有库。
- `5d05d65`：修正首轮 Ruff E501；新增隔离字典编码实验，比较真实成交记录的原始 TEXT layout 与 run/instrument/buyer/seller 的整数引用布局；包括字典及唯一索引成本。双向 EXCEPT 与行数验证精确相等。源库只读，临时库自动清理，未改生产格式。CI 将 5k 撮合数据转换为终态实验，添加另一个实验后测试独立归档、还原和字典布局。
- 当前归档使用单个事务复制全部选定实验；临时 DB/WAL 可能占用额外磁盘，仍需测量大型负载。仅信任本地档案，保留所有凭证摘要，非外部签名。

## 验收
- 前置 V7 最终 [100k 复验](https://github.com/111ignore6/marketworld/actions/runs/46567287236) 已通过。
- [本轮质量检查](https://github.com/111ignore6/marketworld/actions/runs/46568430085)：Ruff、Mypy、187 passed / 1 warning。新增测试覆盖单实验隔离、还原等价、非法状态/未知 run/损坏 head 拒绝，以及字典实验逐行等价、原库不变。
- [本轮端到端性能与归档实验](https://github.com/111ignore6/marketworld/actions/runs/46568430095)：已通过；artifact 15449695214 中的 archive-single-create-5k.json、archive-single-restore-5k.json、storage-dictionary-5k.json 已实际读取。

## 本地操作
停止 API 和其他写入者后执行：
```bash
marketworld archive-run --run-id experiment-001 --output archives/experiment-001.zip
marketworld restore-db --archive archives/experiment-001.zip --output runtime/experiment-001.sqlite3
python -m marketworld.benchmarks.storage_dictionary --database runtime/experiment-001.sqlite3 --json-output dictionary-profile.json
```
归档源库由 MARKETWORLD_DATABASE_PATH 指定。只支持当前 schema，旧库需要按现有迁移流程先升级。归档保留原始证据，不自动删除或覆盖。

## 未完成与下一步
1. 根据同机隔离字典实验结果决定是否值得进行完整生产 schema 设计；该实验仅针对成交表，不代表整个数据库节省量，未验证在线写入和恢复开销。
2. 独立归档实现后仍需要安全回收热库的流程：独立归档验证、源头精确核对、明确操作授权、事务化移除和页面回收。当前没有此删除功能。
3. V7 百万级认证、受控同机多轮性能对照、Windows 目标机与百万级归档仍待完成。保持所有审计和交易规则不变；PR 不自动合并。

## 实测数据（CI 46568430095，代码 5d05d65）

独立终态实验：10,000 actions / 5,000 fills，head_sequence=10006，status=completed，tick=10。源库同时含另一实验，归档仅含 profile-persisted。独立 SQLite 3,387,392 B，ZIP 971,266 B，压缩约 3.488 倍，减少 71.33%；创建含验证 0.7385 s，还原含验证 0.5498 s，verified=true，source_retained=true。

| 独立成交表 | TEXT | INTEGER 字典 |
|---|---:|---:|
| 成交行 | 5000 | 5000 |
| 文件字节 | 626688 | 434176 |
| 构建秒 | 0.012179 | 0.016541 |
| 扫描秒 | 0.006023 | 0.006415 |
| 解码等价 | true | true |

表空间减少约 30.72%，包含 4 个字典符号及字典索引；这是单标的双参与者下的隔离表实验，不是生产全库收益。构建、查询结果为单次短耗时样本，不用于确定吞吐回归。生产 schema 仍为 V7。

# MarketWorld — 存储 V7 与离线归档迭代交接报告

日期：2026-12-01。分支：`work/compact-receipts-v7`，基于 `work/benchmark-workload-matrix` 的 dc1febed。代码候选：be891f0。暂不合并 main 或前置 PR。

## 1. 百万级真实基线

[GitHub Actions 46507567298](https://github.com/111ignore6/marketworld/actions/runs/46507567298) 已成功。认证 workflow commit 87c447d、checkout 产品基线 272fade（基线分支未移动）。环境 Ubuntu / 2 vCPU / Python 3.12.16 / SQLite 3.46.1。单标的双参与者、100 万次持久化动作、50 万成交，profile v8。

- 检查点恢复报告 database_bytes 369,643,576 B；完整重放 370,809,536 B。两种恢复状态完全一致、revision 1,000,000。
- 检查点恢复 601.492 s / RSS 406,761,472 B；全重放 755.400 s / RSS 416,841,728 B；哈希验证 83.885 / 86.122 s。
- 500k 前缀动作快照生成 61.051 s，原始 6,279,856 B，压缩后 1,143,017 B；增加 page allocation 1,146,880 B。
- 对象占用：timeline 253,128,704 B；action_trades 58,470,400 B；幂等唯一索引 56,377,344 B；checkpoints 1,150,976 B。其余对象 24,576 B。重点不是检查点而是主表及索引。
- 注意：该测试的一百万是动作数，非成交笔数；未覆盖多标的、多参与者或真实时间推进。完整重放恢复时间较长，需要继续优化。

## 2. Schema V7 紧凑回执

提交 [2a7841a](https://github.com/111ignore6/marketworld/commit/2a7841ab0d2ddb933e0ca52c6417f4fca95b354c)。只将非负 int64 market_revision 单字段回执编码为 tag 1 + canonical uvarint，其他回执保留原始 JSON。SQLite TEXT affinity 列允许 BLOB。schema version 6 → 7，旧库升级只改版本、不会批量重写历史行；旧读取器拒绝新版数据库。哈希版本 4 的逻辑和已有摘要不改，校验时还原完全相同的 canonical JSON。异常 tag、截断、非最短编码或尾随字节拒绝。API、交易逻辑、证据、幂等索引不改。

[小规模对照测试](https://github.com/111ignore6/marketworld/actions/runs/46566845444) 与上一分支 46508613273 对照：

| 负载 | 旧 B/action | 新 B/action |
|---|---:|---:|
| matched 5k | 356.7616 | 330.5472 |
| matched 1k | 352.256 | 325.632 |
| resting 1k | 294.912 | 270.336 |
| cancel 1k | 333.824 | 321.536 |
| multi 1k | 362.496 | 329.728 |

matched 5k 增量减少 7.35%，但吞吐 1235→1149 actions/s、恢复 6.68→8.15 s。不同 CI runner 的单次样本不能确定因果。需要同机器重复 A/B，避免为了节省空间牺牲过多吞吐。

[100k 长周期结果 46566845572](https://github.com/111ignore6/marketworld/actions/runs/46566845572) 已通过：报告 DB 35,647,544→33,075,256 B（-7.22%），timeline 24,158,208→21,590,016 B，成交表和幂等索引不变。检查点/完整恢复 30.41/37.70 s，RSS 94.98/94.25 MB；状态完全一致。该时间与上一轮 60.16/77.44 s 波动明显，不宣称翻倍提速。10k resting/cancel/multi 亦通过。百万级新版未认证。

## 3. 离线归档 v1

提交 5f6217d + be891f0。新增 storage/archive.py、CLI archive-db/restore-db、三项归档测试。对源数据库执行只读 SQLite backup，归档副本执行 integrity_check、foreign_key_check、schema 检查、RunManager 完整恢复。ZIP 包含 database.sqlite3 + manifest.json，SHA-256、解压大小、run summaries；压缩完成复验字节流后使用同目录硬链接无覆盖发布。恢复先检查包布局与大小上限、流式解压并校验 SHA-256，再执行 SQLite 和 RunManager 恢复验证，比对 run summaries，最后无覆盖发布。

停止 API 及所有写入者后运行：

```bash
marketworld archive-db --output archives/experiment.zip
marketworld restore-db --archive archives/experiment.zip --output runtime/restored.sqlite3
```

源由 MARKETWORLD_DATABASE_PATH 指定。默认还原上限 2 GiB，--max-bytes 可配置。归档不删除源文件，不允许覆盖。ZIP 含 token hashes，须私有保存。只支持可信本地档案；checksum 不等同外部认证。整库备份而非单 run 导出；暂未自动清理。创建时临时磁盘需要额外约一份 DB + ZIP，恢复需要一份解压 DB。仅支持本地硬链接文件系统，Windows 未验收。全库恢复可能占用多个运行态的内存。

## 4. 验收与下一步

- [代码质量 46567287193](https://github.com/111ignore6/marketworld/actions/runs/46567287193)：Ruff、Mypy 通过；184 passed、1 warning。首次归档提交 Mypy 因 ZipFile.open 返回 IO[bytes] 而失败，已修复。归档测试覆盖源文件不变、恢复凭证/成交回执、禁止覆盖、checksum 错误、体积上限、损坏源证据拒绝。
- [归档 10k 实测及性能基准 46567287189](https://github.com/111ignore6/marketworld/actions/runs/46567287189)：已成功。原数据库 3,350,528 B，ZIP 974,732 B（3.44 倍压缩，减少 70.91%）；创建含验证耗时 1.224 s、还原含验证 1.163 s。恢复 revision 10,000、head 10,004、状态 running、verified=true，源文件保留。该 10k 合成负载结果不能作为百万级归档压缩率承诺；源数据库并未自动删除。最终代码 matched 5k 增量仍为 330.5472 B/action、吞吐 866 actions/s、恢复 5.20 s，进一步表明共享 runner 时延波动显著。
- [最终代码 100k 复验 46567287236](https://github.com/111ignore6/marketworld/actions/runs/46567287236)：已触发，完成后重新判断回执解码修改对恢复的影响。
- 下一步：同机器多次交替 A/B；百万动作 V7；整库归档大规模实测与 Windows；基于实际重复字段的 integer dictionary 设计、单 run 归档/验证和显式清理流程。完整审计证据保留。不得自动删除唯一原始副本，不以跳过完整证据验证换取速度。

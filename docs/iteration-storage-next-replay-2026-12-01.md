# Storage Next — 状态恢复内部优化与历史兼容

日期 2026-12-01；主开发分支 work/storage-next。上一轮 5932faa 的 native 46589295976、普通回归 46589296061、完整实验 46589295988 均成功。

## 实现
- 紧凑 revision-only receipt 直接解码为对象，避免重建 JSON 后再解析；保持 hash 使用的 canonical JSON 与非 canonical varint 拒绝条件。
- 回放阶段每参与者复用 principal，而非每事件构造 scopes/principal；逐动作权限、请求摘要、完整 receipt 和成交顺序仍验证。
- archive 恢复计时细分 SQLite integrity/FK、hash_chain、recovery_other（包含初始化、checkpoint 和 replay，不是纯撮合时间）。
- 核对历史 writer 20590925 的实际代码，修复 v4 同版本双公式兼容。raw v4 不匹配时才尝试旧语义公式，要求原始 canonical compact payload/request 和 TEXT response、合法身份；不改写证据或 schema。新增混合链/篡改拒绝测试。未来 hash 域升级须新版本，不宣称所有历史中间提交已认证。超大整数 payload 改为 JSON fallback，避免压缩 varint 失败。
- 专用恢复比较 workflow 固定 baseline 5bd11f4，实际 20k action 四标的数据，同源交替五次，独立进程，完整 export_state 含 journal SHA-256 一致；计时排除 DB open/状态哈希，非线上吞吐或 checkpoint-only 测量。仅离线合成源，恢复路径不应改变逻辑数据。
- README/AGENTS/架构契约/格式/路线同步。无生产迁移、无自动清理、无 main merge。

## 验收
当前提交需 CI；测量结果未核对前不宣称速度收益。剩余：历史实际跨版本完整归档 fixture、v5 明确域分隔、百万级/峰值资源，进一步细分 checkpoint 与撮合账本、批量回放，避免改变交易规则。

## 实测与进一步认证

代码 3ba255b，基础 quality 46592771539：Ruff/Mypy 40 files，220 passed / 21 optional skips / 1 warning。固定 baseline 5bd11f4 vs candidate 3ba255b，同源 20k durable actions / 10k fills、四标的、五次交替、独立子进程，[recovery-comparison 46592771659](https://github.com/111ignore6/marketworld/actions/runs/46592771659) success；artifact 15459554002 实际读取。中位恢复 1.79793577→1.743191656 s（-3.04%），hash 0.198532915→0.197189804 s，十次完整 export_state（含 journal）fingerprint 13668b30429918b3393a011d9271c3c7fbb1f25cd8a7ff1863b409a59769b880 一致。恢复计时不含 open/状态摘要。hash 约占 11.3%，进一步关注其他恢复路径。五对样本不足以宣称普遍收益或百万级承诺。

补充：独立 cProfile 样本输出 top30 自身 CPU 热点，不计入五轮对照；新 CI 固定真正历史 writer 20590925，生成 200 legacy v4 actions 的 schema6 DB，迁移 V8 后检查原摘要不变，.mwn Deflate 创建/恢复及完整状态一致性。历史 fixture 与 profiler 的最终运行状态待核对，不声称已通过。下一阶段基于热点评估撮合/账本原生化与 checkpoint 快速路径。

## 恢复阶段实测与最新状态

3ba255b Linux 原生 CI 46592771491 artifact 15460401053 已读取；Linux/Windows workflow 总体成功，完整实验 46592771525、普通性能回归 46592771589 均成功。10k actions / 5k fills 的 Rust full archive 707244 B；独立 restore 1.102050 s，verified。分解（单次）：manifest 0.183 ms，decode_insert_commit 138.319 ms，pre evidence 54.881 ms，SQLite integrity/FK 9.743 ms，hash_chain 97.275 ms，recovery_other 745.558 ms，post evidence 53.896 ms；剩余约 2.2 ms 为未计入细阶段的开销。recovery_other 占总 67.65%，包括初始化、checkpoint 和 replay；并非纯撮合。哈希链占 8.83%，SQLite integrity/FK 占 0.88%。不可跨 runner 将 1.102s 与上轮 1.303s 解释为因果提速。三路投影字节相等，705483 B；Python 74.276/45.197 ms，Rust full 47.778/8.153 ms 写入/读取中位，五轮。

历史 writer 实际兼容性与独立 profiler 复验 46593205270、最终 quality 46593205193 和普通性能回归 46593205208 在本次检查仍运行中；长周期 46592771532 尚未完成。不得提前宣布通过。


## 真实旧版迁移与交易预演热点

68306d2 实际历史 fixture / 独立 profiler workflow 46593205270，artifact 15459768896 已读取：真正旧 writer 20590925 生成 schema6 / 200 legacy v4 actions，迁移 schema8 保留原始摘要，.mwn 19,433 B，独立恢复 verified=true 且完整状态指纹一致。另一同机配对中位恢复 3.58723→3.47882 s（-3.02%）；与前一次机器不直接比较。独立 cProfile 样本中 deepcopy 1,199,980 次 / self 1.375586 s / cumulative 3.361428 s，_deepcopy_dict 160,000 次、_reconstruct 60,000 次；这些是 instrumentation 开销下的诊断指标，不能将累计耗时相加或直接等同于实际 wall time。20k actions 的调用集中在 ledger.validate_order_and_trades、account、reservation。

基于热点本轮追加显式 AccountState.detached_copy / OrderReservation.detached_copy，用两份独立字典副本和不可变标量复制替代通用 deepcopy。仍调用同一 reserve_order、settle_trade、journal append、所有余额和手续费验证，保留真实撮合预演隔离；并未跳过 dry-run 或取消会计平衡验证。新增公开观察结果/预留副本修改不得污染真实状态、两笔成交预演成功及第二笔异常后全状态和 journal 原样不变的测试。配对 workflow 改用紧邻优化前 baseline abae612，仅比较本次账本复制变更；后续 CI 结果需核对。不改交易语义、持久化格式、接口或默认内核。


## 最新验收状态

历史迁移与 profiler 46593205270 已成功结束；3ba255b 长周期 46592771532 也通过。账本优化初次 bcc6966 因 accounting.py 类内部返回类型前向引用未延迟求值导致质量和性能任务失败；42620be 已补 future annotations，复验 quality 46593864035、同机恢复 46593864032、长周期 46593864018、普通性能 46593864023 已启动。尚未读取复验结果，不宣称账本优化通过或确定提速。


## Final previous-round verification

Previous 42620be: quality 46593864035, recovery comparison 46593864032, long-cycle 46593864018 and performance 46593864023 succeeded. Actual artifacts 15460369107/15459759750/15461190675 inspected. Paired recovery 20k actions/10k fills, four instruments, five alternating fresh subprocesses: 3.524848596→2.478579824s median (-29.68%, 1.422x throughput); hash 0.390288→0.390474s; full state fingerprint unchanged. 100k single instrument matched checkpoint profile (tracemalloc enabled): 33,079,352 B checkpointed DB; checkpoint/full recovery 24.515835/26.380414s, peak RSS 95,064,064/93,749,248 B, full exported state digest equal. 10k matched gateway profile: 1563.47 durable actions/s, in-memory 32229.91 actions/s, DB 3,354,624 B after close. These different workload and measurement scopes must not be compared directly. No million-scale Storage Next certification.

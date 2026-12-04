# MarketWorld 恢复性能与认证检查点研究（2026-12-04）

## 结论

当前完整恢复的主要成本来自逐条业务状态回放，其次是全历史哈希/证据验证。解压和 SQLite 完整性检查在现有 100k 样本中占比很小。最有价值的新技术方向是把已有检查点与外部 HMAC/MMR 锚定组合成**可选的可信启动恢复**：启动时认证检查点并只验证、回放锚点之后的新后缀；同时保留周期性完整审计和最终独立完整恢复。

这项工作还没有实现，也不能缩减现有完整审计。首轮应先在 V10 隔离副本中验证收益和故障协议；没有实验结果前，不改变 V10 正常恢复路径，也不增加数据库产品或必需依赖。

## 当前恢复实测

- Windows、i5-13500H，同一份 100k durable-action 长 ID 数据、SQLite DELETE/FULL、五轮交替：Zstd 5 的独立恢复中位数为 **10.213 秒**，Zstd 19 为 **10.316 秒**。Zstd 5 恢复阶段的 `state_replay` 中位数为 **10.141 秒**，`hash_verification` 为 **4.272 秒**；这些阶段有嵌套计时，不应直接相加。完整结果见 [`storage-next.md`](storage-next.md) 的 P4 小节和 [`zstd-lifecycle-long-100k-2026-12-04.json`](zstd-lifecycle-long-100k-2026-12-04.json)。
- Windows/Linux 四种 Zstd 级别的 100k 屏幕中，恢复约为 Linux **12.3–12.5 秒**、Windows **13.1–13.8 秒**；不同压缩级别没有明显改变恢复时间。解压低于 50 ms，外键与 SQLite 完整性检查为毫秒级；`state_replay` 是最大阶段。参见 [`storage-lab-p3-p4-ci-2026-12-04.json`](storage-lab-p3-p4-ci-2026-12-04.json)。
- 当前百万级在线认证仍需完整 Windows/Linux 与短/长 ID 矩阵结果，不能从 100k 推断百万级恢复成绩。代码与质量作业通过，不等于认证矩阵完成。

因此，调低 Zstd 等级可减少封存 CPU，但不会显著加速恢复。把解码改写成 Rust 也不应先于回放路径实验：现有 Rust Locator 批处理确有局部加速，但并未证明它能降低整段状态回放成本。

## 100k Windows 热点诊断

为定位函数级成本，对代码提交 `5ae2c8efacfd093e638f8d96be73ce69a467f939` 生成的同一份 Windows 100k V14/V16 长 ID、Zstd 5 候选库各运行一次 `recover_hybrid` 并采集 Python `cProfile`。两份候选均精确恢复通过。V14 共约 117.0M 次函数调用，V16 约 109.9M 次；启用 profiler 后各耗时约 35 秒，约为未启用 profiler 时的三倍，因此这里只用调用树筛选热点，不把这些墙钟数当作正式恢复耗时或平台对比。

- 两格式热点排序相同：检查点候选验证、RangeBlock 解码、`restore_run_state` / `_restore_ledger`、历史交易 journal 重建和哈希链验证占主要累计时间。
- `_checkpoint_journal_source` 产生约 50,000 条交易分录，累计时间约 19 秒（含其下游调用）；恢复检查点仍需按全历史交易重建 journal 并比对摘要。
- `decode_range` 在 profiler 中累计约 28 秒，涉及 300 余个块；列解码、紧凑十六进制订单 ID 展开和 hashless range 重建是显著子热点。函数累计时间互相嵌套，不应相加。
- 完整哈希链验证在 profiler 中约 13–15 秒累计时间。它仍是历史证据认证成本；纯 Rust 数组/Locator 加速不会消除 Python 市场语义与 journal 恢复。

这个调用树支持先做**认证快照恢复的隔离原型**：有效外部锚点绑定检查点 blob 后，才可跳过对可信历史前缀的重复语义/journal 重建，将启动工作收敛到状态物化与锚点之后的尾部回放。第二条可测路线是降低块解码/历史行物化成本；只有在剖分后确认它是主导项时，才评估 Rust 批量解码。所有优化都必须保留完整独立审计与恢复路径。

## 代码路径与已有能力

1. [`src/marketworld/participants/service.py`](../src/marketworld/participants/service.py) 的 `RunManager._restore_from_store` 会尝试最新检查点；`_restore_checkpoint_candidate` 恢复检查点状态、重建会计 journal，并扫描检查点之前的 timeline 前缀以验证业务顺序和状态。之后只对检查点后的事件执行状态回放。若检查点无效，则回退到更早检查点或初始状态。
2. 当前检查点验证仍要触达整个历史前缀：哈希链和前缀业务语义都需验证，journal 也从参与者登记和历史成交重建。因此，即使状态重放从检查点继续，启动的历史工作仍近似 **O(历史记录数)**，不是 O(新增后缀)。这与 [`storage-next.md`](storage-next.md) 中“restart is not O(delta)”的既有结论一致。
3. [`src/marketworld/storage/incremental_anchor.py`](../src/marketworld/storage/incremental_anchor.py) 已提供外置 HMAC-SHA256 锚点与追加式 MMR；锚点包含 run、格式、封存序号、前缀 head 和源 head。初次建立/完整审计执行全量证据比较及语义恢复，增量维护只核验已认证前缀后的新后缀。
4. [`src/marketworld/storage/hybrid_anchored.py`](../src/marketworld/storage/hybrid_anchored.py) 已处理 SQLite 提交成功但新令牌丢失的重试：用旧令牌重新核验未确认后缀，再签发下一令牌。它仍是隔离离线候选接口，未接入 V10 的正常服务启动路径；现有锚点也没有认证检查点 blob 的摘要和可用于恢复的状态快照绑定字段。
5. 完整 `audit_incremental_anchor` 与独立恢复仍是识别历史前缀后来被修改的机制。外部锚点只在它所定义的信任边界内替代重复验证，不应被描述为对不可信数据库的逐次全量证明。

## 建议验证的技术方案

沿用 SQLite 为唯一权威事务库，复用现有 HMAC/MMR；在 V10 实验性外置恢复令牌中增加一份**与已认证事件 head 绑定的最新状态检查点承诺**，至少绑定：

- run ID、schema/version、配置摘要；
- 检查点 marker 序号、检查点基准事件序号与事件哈希；
- 检查点状态 blob 的 SHA-256、状态指纹和格式；
- 已认证前缀的 head/hash 与现有 MMR root/frontier。

启动流程候选：

1. 在一个只读 SQLite 事务快照内读取令牌对应的运行、检查点和 head；先验证外部 HMAC、版本、run/config 身份、blob 摘要、检查点 marker 及其基准哈希。
2. 从该快照恢复已认证状态，只读取并验证锚点之后的新事件哈希链、locator 与精确事件/成交证据，再按现有 Python `RunManager` 语义回放这段后缀。
3. 保留 `PRAGMA integrity_check`、外键检查、提交 head 检查和现有回放状态断言。它们不替代历史证据全审计。
4. 定期运行完整历史审计；冷归档和最终独立恢复仍从原始证据完整验证、回放并比较状态。若令牌缺失、陈旧、损坏或不匹配，回退到当前完整恢复，不得绕过验证继续服务。

现有持久化检查点将历史 journal 外置，仅保存其摘要；`restore_run_state` 当前必须获得完整 `journal_source`，恢复后的账本也保留历史 journal。因此，只给现有检查点增加认证并不能安全省去 journal 重建。原型还需要设计并验证可认证的紧凑 journal 快照，或支持按需读取的历史 journal 表示，保证后续记账、完整导出和摘要语义一致；其存储、创建时间和内存成本必须计入生命周期比较。在此缺口解决前，不能声称恢复复杂度只取决于新增后缀。

检查点和其 marker 必须在同一个 SQLite 事务中提交。外部令牌无法与数据库事务原子提交，应复用现有的“先提交数据库、再返回/替换外部 token；token 丢失时从旧 token 验证未确认后缀并重试”的协议。旧令牌不能被覆盖，直到新令牌已在调用方的受控存储中可靠写入。不要把密钥或令牌放入候选数据库、日志或 benchmark artifact。

## 一手技术资料与适用边界

- [SQLite 隔离文档](https://www.sqlite.org/isolation.html)：独立连接默认只能看到已提交事务；读事务在 WAL 下保持启动时快照。这支持在同一一致性快照中读取检查点与事件 head，但不提供跨数据库/外部令牌的原子提交。
- [SQLite 原子提交文档](https://www.sqlite.org/atomiccommit.html)：单个 SQLite 事务为其数据库内的多处写入提供原子提交语义，并说明该保证依赖底层文件系统/存储假设。因此检查点 blob 与时间线 marker 应放在同一 SQLite 事务里；外置令牌仍需崩溃重试协议。
- [SQLite Online Backup API](https://www.sqlite.org/backup.html)：可以获得调用开始时数据库内容的位级快照，并支持分步拷贝。这可用于一致的隔离实验副本；它复制数据库，不会省掉 `RunManager` 的状态回放，因此不是当前恢复瓶颈的直接解决方案。

## 隔离实验与验收门槛

先以 100k 多工作负载筛选，再对最优配置运行百万级；同一 SQLite 文件族、相同 FULL durability 和机器上，对照当前完整恢复与认证检查点恢复，至少五轮交替顺序。报告检查点间隔、状态 blob 大小、每次写入的检查点成本、恢复墙钟/CPU、峰值 RSS、工作区、历史审计摊销成本和最终完整恢复成本。

故障注入至少覆盖：SQLite 提交前中断、提交后令牌返回前中断、令牌写入失败、旧令牌重放、数据库落后于令牌、数据库有已提交未确认后缀、blob/marker/事件被篡改、配置/run/version 置换、锚点后的错误事件，以及周期完整审计发现旧前缀损坏。每种失败都要求安全拒绝或由旧令牌幂等恢复，之后可执行完整恢复。候选必须与当前路径恢复出相同状态指纹、head hash 和所有必要事件身份。

只有当百万级同口径实验显著缩短恢复时间、检查点维护开销可接受、Windows/Linux 与中断矩阵全部通过，并且周期完整审计的运行成本计入后仍有净收益，才考虑接入服务。完整性、恢复耐久性、原始证据和 SQLite 权威性保持不变。

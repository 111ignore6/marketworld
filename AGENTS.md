# Product resumption — 2026-12-27

Product development resumes from `work/product-integration` at 6ae4de4; frozen
Windows storage certification remains on `work/next-stage-observatory` at ad196f6.
Prioritize backend completeness, then frontend, then product performance/UX and
end-to-end Windows acceptance. Do not weaken the storage gates or restart the
million matrix simply to advance the product. Independent trusted entrants must
be able to complete scored, recoverable trials through the public protocol. The
optional artifact SHA-256 declaration binds non-secret declared build files;
check them at admission, launch and scoring, without claiming sandboxing or
attestation of arbitrary runtime/model code. See docs/scenario-events.md.

# Current controlling development decision — 2026-12-02

V10 is the sole normal operating backend in `work/storage-next`.
The user explicitly prioritizes a lean, usable product over preserving legacy
entry points. Do not wait for the user to repeat this direction: proactively
finish the highest-value incomplete milestones in docs/roadmap.md, batch
coherent changes, test and document them. New experiments use `marketworld
init`, services use `marketworld serve`; no dual-write, no runtime V8
selector, no V11 branch merely for optimization. Legacy V8 CLI is isolated in
`marketworld.legacy_cli` for migration/export and historical reference tests.
Prefer one shared implementation, delete redundant code when its replacement
is verified; no compatibility aliases simply to keep old commands working.
Do not delete user data, relax evidence correctness or claim unobserved CI.
This decision supersedes earlier default-V8 statements and historical
compatibility gates below. Development-branch promotion is not release
certification. Preserve public interfaces required by entrants, not internal
experimental implementation APIs.

# MarketWorld — 开发交接与 AI 工程规范

本文件是人类维护者和本地 AI/Harness 的统一入口。先阅读本文件，再根据任务读取对应的源码、测试和设计文档。不要把本文件当作已经通过验收的证明；以当前分支代码、实际测试结果和提交记录为准。

## 1. 项目目标与不可变约束

MarketWorld 是用于比较完整 AI 系统在受控模拟金融市场中表现的 Benchmark，而不是投资建议工具、真实证券交易系统或单纯的历史回测程序。
- 参赛者可自由使用模型、Harness、子代理、外部搜索及其他工具。只统一外部协议、权限、市场规则、实验条件和评测；不按参赛系统内部架构分赛道。
- 结果必须保留独立指标；综合分仅可选，权重和版本必须公开。
- 从零实现，不引入原项目的代码、数据、虚拟环境或生成物。当前阶段后端优先，未经用户授权不要重做前端。
- 存储与性能是持续约束：干净项目和常规运行初始预算目标低于 1 GB；长期增长必须测量并管理。30 个模拟交易日约 1 小时是目标，不是验收事实。加速实验不得改变相同逻辑时间下的市场规则。
- 不为假想规模引入 Redis、Kafka、Kubernetes、分布式服务。新增依赖需要实际证据；默认 Python 3.12、FastAPI、Pydantic、SQLite WAL；Storage Next 为正式主路线，Zstd/LZ4 在过渡期保持可选依赖。新技术必须有同口径实验、依赖体积、Windows 支持及维护成本依据。

## 2. 本地接管

仓库：111ignore6/marketworld；正式主开发分支：work/storage-next（用户于 2026-12-01 确认 Storage Next 为后续主路线）。work/clean-foundation 及其后续 V8 分支是历史兼容/回归基线；main 不代表最新开发状态。先检查远端 HEAD、未提交修改及已有 PR，避免覆盖用户的本地工作。

在 Windows PowerShell 中，从用户指定的工作目录执行（不要覆盖原有项目文件）：

    git fetch origin
    git switch work/storage-next
    git pull --ff-only
    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev,storage-next]"
    .\.venv\Scripts\python.exe -m pytest -q
    .\.venv\Scripts\python.exe -m ruff check .
    .\.venv\Scripts\python.exe -m mypy

首次克隆时使用 GitHub 账户已有访问权限，不要把 PAT 写入代码、文档或日志。不要把 .venv、runtime、测试库、性能结果或参赛 token 提交。运行前使用临时 SQLite 路径，避免污染真实实验。Windows 路径由操作者确认，所有测试使用 tmp_path 或内存库。

## 3. 代码导航

| 路径 | 职责 | 改动时重点检查 |
|---|---|---|
| src/marketworld/simulation/ | 整数时钟、稳定事件排序 | test_clock.py、test_kernel.py |
| src/marketworld/market/ | 订单簿、撮合、账本、冻结资产、市场估值 | test_order_book.py、test_accounting.py、test_exchange.py、test_market.py、test_multi_instrument.py、test_valuation.py |
| src/marketworld/runs/experiment.py | 实验生命周期、场景事件调度、权益采样 | test_experiment.py、test_equity_sampling.py |
| src/marketworld/runs/checkpoint.py | 版本化快照、增量压缩、低峰消耗式恢复、状态不变量校验 | test_checkpoints.py、test_checkpoint_persistence.py |
| src/marketworld/scenarios/ | 版本化事件定义、处理器、随机数流 | test_randomness.py、test_scenario_events.py |
| src/marketworld/participants/service.py | 参赛凭证、观察、订单、幂等、写入保护、恢复、自动检查点安全边界 | test_persistence.py、test_write_fencing.py、test_replay_certification.py、test_checkpoints.py、test_checkpoint_persistence.py、test_checkpoint_schedule.py、test_api.py |
| src/marketworld/storage/sqlite.py | 数据库、事务、证据链、规范化成交、单 blob 检查点读取与保留 | test_storage.py、test_persistence.py、test_write_fencing.py、test_checkpoint_persistence.py |
| src/marketworld/evaluation/metrics.py | 独立收益与风险指标 | test_evaluation.py、test_equity_sampling.py |
| src/marketworld/api/app.py | 参赛 HTTP 接口 | test_api.py |
| src/marketworld/cli.py | 本地操作者命令与检查点进度状态 | test_cli.py |
| src/marketworld/settings.py | API/CLI 共享运行设置与检查点调度环境变量 | test_settings.py |
| src/marketworld/benchmarks/profile.py | matched/resting/cancel/multi 市场形态的吞吐、存储与恢复基线 | test_benchmark_profile.py |
| src/marketworld/benchmarks/checkpoints.py | 检查点创建、压缩、完整重放与后缀恢复对比 | test_checkpoint_benchmark.py |
| src/marketworld/storage/wire_schema.py | 冻结 v1 字段/表 tag | test_archive_next.py |
| src/marketworld/storage/archive_next.py | 完整逻辑归档、独立验证恢复、无覆盖发布 | test_archive_next.py |
| src/marketworld/storage/event_blocks.py | Storage Next 分块编码、校验、有限制的解码 | test_event_blocks.py |
| src/marketworld/storage/incremental_anchor.py | 外部 HMAC 锚点、完整源/候选审计、追加式块摘要 | test_hybrid_anchored.py |
| src/marketworld/storage/hybrid_anchored.py | 隔离 V9/V10 外部锚定后缀同步与增量封存 | test_hybrid_anchored.py |
| src/marketworld/benchmarks/incremental_evidence_compare.py | 全量与外部锚定同步/封存对照 | 本机增长型 100k 报告 |
| src/marketworld/benchmarks/event_blocks.py | 同源行式/列式与压缩算法实测 | test_event_blocks.py |
| docs/storage-next.md | 当前主路线、兼容契约、阶段门槛 | 与实现及测试同步 |
| docs/ | 设计、规则、路线、基线数据 | 与源代码同步 |

数据流：参赛请求 -> RunManager -> ExperimentRun -> Market/Exchange/PortfolioLedger -> 持久化时间线和回执 -> 重放/评价。API 不是业务逻辑的归宿。运行中的状态所有权属于 RunManager；get_run 返回的是内部对象，不可绕开 RunManager 直接变更持久化实验。

## 4. 当前完成度与已知风险

代码已经实现整数时钟、价格时间优先撮合、多资产账本、冻结和费用、交易接口、幂等回执、SQLite 证据链和重启重放、类型化场景事件及停牌、初始估值、可选等间隔权益采样和五项独立指标。

最近的事务保护采用持久化 head_sequence 作为乐观写入栅栏。RunManager 从恢复时的持久化头开始，每次提交在同一个 BEGIN IMMEDIATE 事务内验证预期头。过期写入回滚；失败后隔离本地推测状态，不允许继续操作。此机制不是自动多进程所有权调度或完整的 Plan–Record–Apply。启动、暂停和恢复已改为先验证、持久化、再应用；启动使用不可变 StartPlan。重放复用在线指令执行器，比较完整回执、成交顺序、撤单结果、拒绝信息、推进结果，并按原始时间线恢复注册顺序。意外执行失败采用 last-committed-prefix-v1：记录最后提交的 tick 与尝试 tick，隔离本地推测状态，重启后仅恢复已提交前缀并标记失败。单个数据库目前仍只允许一个业务写入进程，禁止让 API 多 worker 与离线 CLI 同时写入。详见 docs/architecture.md。

已知未完成：
- Plan–Record–Apply 尚未覆盖交易、撤单、推进和场景应用。生命周期提交前/后故障、完整回执重放、部分事件失败与注册顺序的故障注入测试已通过 CI；交易路径仍需分阶段迁移。
- 检查点 v1 已实现 JSON/zlib 状态编解码、市场/订单簿/账本/随机流/事件队列/权益曲线恢复、SQLite 时间线锚定，以及只重放快照后缀。恢复使用消耗式 JSON 转换逐条释放原始账本/订单/采样记录；checkpoint blob 单个读取，编码增量送入 zlib。恢复后的账本仍保留完整会计 journal，但内部使用列式紧凑存储：账户/资产 ID 字典编码，posting 索引与常见 64 位 delta 使用数组，公共 JournalEntry 视图按需物化；超出 64 位的金额走溢出路径，不改变 Python 整数精度。耐久 SQLite 检查点不再嵌入历史 journal JSON，而是保存当前账户/预约状态与增量 SHA-256 摘要；恢复时从原始注册分配记录和规范化成交行流式重建分录，必须通过摘要、分录平衡和账户余额核对后才接受快照。公开内存 export_state 默认仍是自包含快照。存储事务默认只保留最新两个检查点 blob，旧 blob 在新检查点写入的同一事务内清理，时间线 marker 永久保留；恢复先试最新快照，再尝试前一个有效快照，均不可用才完整重放。SQLite 删除页先进入 freelist，需在无其他写入进程时运行 `marketworld optimize-db` 做增量回收。新增 checkpoint benchmark，比较有效检查点恢复与同一时间线的完整重放，并记录快照体积、创建时间、完整哈希链验证耗时和状态等价性。自动检查点现已按默认 1,000 条持久化时间线记录调度，但只在已提交的 `advance_run` 安全边界执行，绝不在参赛者下单/撤单请求中同步生成；可通过 `MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS` 配置，设为 `0` 禁用。耐久快照已改为外置历史 journal，快照不再因历史成交分录本身线性膨胀；仍包含账户/订单簿/权益采样等当前状态，摘要重建尚待 100k 长周期压力测试确认内存收益。离线整库 ZIP 归档与恢复 v1 已实现；单 run 终态归档已实现；自动清理、外部签名锚定仍未实现。
- 多进程 lease、fencing epoch、调度及接管还未实现；本轮保护仅避免基于旧序号的追加。
- 最后成交价/初始价的估值容易受薄流动性与操纵影响；排行榜最终估值策略未认证。
- 权益曲线是从原始日志重建的派生数据，不额外写入样本表。单 run 有 100 万参与者样本上限，但整体多 run 内存上限尚无。
- 尚无完整情景库、背景交易主体、信息不对称机制、统一批量运行器、正式排行榜或前端。
- 历史性能样本仅对应指定工作负载及代码版本。产品基线 `272fade` 已通过 1m durable-action 认证（500k 成交，369.64 MB 数据库，检查点/完整重放状态一致）；schema v7 候选分支 `work/compact-receipts-v7` 在 workload matrix 之上新增常见回执无损变长编码与离线整库 ZIP 归档/恢复。代码提交 `2a7841a` 的 100k 压力测试通过，数据库 33.08 MB；代码提交 `be891f0` 的 Ruff、Mypy、pytest 184 passed、1 warning，最终代码的 100k 复验与 10k 整库归档测试均已通过。旧版 1m 结果不能作为 schema v7 的认证。尚无自动清理、Windows 目标机验收、高参与者/事件密集/多 run 长周期、外部签名锚定和多进程 lease/fencing epoch。完整记录见 `docs/iteration-storage-archive-2026-12-01.md`。

## 5. 必须遵守的工程不变量

1. 逻辑时间只能单调前进。事件排序依赖 tick 与稳定序号；每个随机子系统使用稳定命名空间和固定种子，禁止 wall-clock 或随机化 hash 影响市场状态。
2. 价格、现金、数量、手续费、成交金额用整数。冻结资产仍属于账户，不能重复扣除；每笔账本分录按资产平衡，不允许跨标的超额承诺资金。
3. 所有持久化的市场变更都经过 RunManager；数据库头验证必须和写入发生于同一事务。幂等命中不能重复成交。失败状态不得伪造新的成功回执。
4. 场景版本、估值版本、采样及评价版本语义不能悄悄变化。未知版本显式失败。事件处理器不执行网络或不可重放的外部副作用。
5. 参赛者只能取得公开信息和自己的私有信息；不要把事件未来安排、随机种子、其他账户、隐藏状态或评委数据暴露给参赛端。
6. 不以性能为理由关闭审计、取消验证、删除原始证据、绕过权限或牺牲经济正确性。
7. 变更数据格式必须测试迁移和拒绝未知版本；无需维持旧原项目兼容，但不得默默改变当前开发分支已经记录的实验语义。

## 6. 续开发优先级和验收门槛

**主路线：Storage Next。** 优先按 `docs/storage-next.md` 的 SN1→SN4 交付门槛推进完整可恢复归档、真实负载认证及事务化热存储；下面的可靠性、市场世界和评估任务仍有效。不可因存储重构改变市场规则，也不可无限延后可玩市场的建设。V8 仅维护兼容/正确性及必要修复，不再把反复微调 SQLite 字段当作主要研发目标。

### P0 — 可靠性

A. 先执行完整测试/静态检查，修复真实失败。重点执行 tests/test_replay_certification.py：回执差异、成交、撤单、拒绝、推进、生命周期提交前后故障、应用失败、部分场景失败及注册顺序。检查 last-committed-prefix-v1 的失败恢复语义。

B. Plan–Record–Apply：设计不可变 command plan、版本前置条件、预期结果及 apply 边界。禁止通过复制整个市场和历史日志来获得原子性。简单生命周期命令及其故障注入测试已实现并通过 CI；下一步分阶段纳入订单、撤单、场景和采样。提交前/后异常、重复请求、接管与恢复均需有可复现测试。

C. 检查点 v1 已完成基础实现：`checkpoint-run` 通过 RunManager 生成版本化 JSON/zlib 快照，覆盖订单簿优先级、历史订单 ID、账户/预约/账本 journal、市场指标、逻辑时钟、待执行类型化事件、随机流、权益采样。SQLite 在同一事务中追加 `checkpoint_created` 锚点并保存 blob，锚点绑定前序时间线 hash 与 blob hash。恢复仍先验证完整 hash 链，再验证注册前缀、加载最近有效快照并重放后缀；快照损坏时回退完整重放。新增 `marketworld-checkpoint-benchmark`：在相同时间线副本上对比有效快照恢复与损坏快照触发的完整重放，记录创建耗时、压缩前后大小、哈希链验证时间、恢复时间和实际重放动作数，并要求导出状态完全一致。自动周期已初步实现，默认 1,000 条时间线记录，并在 `advance_run` 已持久化后触发；参赛下单/撤单路径只累计待处理事件，不同步快照。恢复优化已加入消耗式 JSON 转换、单 blob 读取、增量 JSON/zlib 编码；新增隔离进程峰值 RSS 指标。下一步用 100k durable action 负载测量恢复内存和 advance 边界延迟，再逐步扩展更大规模，不能为了加速而弱化证据验证。禁止 pickle。

D. 多进程运行：先明确每 run 的所有权、续租、超时和接管协议，事务内验证 fencing epoch；不同 run 可独立执行。不要用简单 PID 文件作为可靠分布式租约。运行服务与 CLI 通过同一控制入口，避免并发直接写 DB。

### P1 — 可玩的市场世界

E. 版本化 scenario manifest、背景交易主体、确定性噪声及基本流动性供给；测量价格形成、成交率、冲击恢复。增加制度/市场事件与信息渠道，先确保隐藏真值和公开观察隔离，再加入可控噪声、可靠性和错误信息。

F. 确定公平实验协议：同样的初始资产、种子、决策窗口、事件排序与时间预算；明确独立世界和多参赛者同一市场的区别。对不同系统的工具使用不额外限制。明确低流动性估值、最终持仓、公平基线和多种随机种子的统计汇总。

### P2 — 可正式测评

G. 统一运行器支持实验创建、接入、进度、完成、失败、恢复、结果导出。批次、随机种子、配置版本与环境记录必须可审计。独立评分、多维排行榜及可选综合分须等评估规则认证后再落地。

H. profile v5 已提供 matched、resting、cancel、multi 四种小规模负载，并在 CI 记录 P50/P95/P99 延迟、吞吐、RSS、数据库/WAL/SHM 文件大小、增量增长和恢复耗时。下一步完成 100k 级 resting/cancel/multi 及 1m matched 认证，再扩展事件密集、高参与者、多 run、Windows。以相同机器和负载比较多次样本。不要仅凭 Python traced memory 断言进程总内存。历史与最新数据见 docs/performance-baseline.md 和 docs/iteration-workload-matrix-2026-12-01.md。

## 7. 验收与交付方式

每轮选一个完整可验收的工程主题，不要只罗列大量未完成的功能，也不要在无关模块上扩大改动。
- 实现前读取当前文件和相关测试；保留原有未提交修改。
- 测试包含正常路径、边界、异常、重启、回放一致性；若涉及存储/并发，包含独立 SQLite 连接与故障注入。
- 运行 pytest、ruff、mypy；性能改动还需对照基线实验。无法执行时清楚写明未验证，禁止编造结果。
- 每次代码变更必须在同一交付中更新受影响的 README、AGENTS.md、docs/storage-next.md、docs/architecture.md、docs/roadmap.md 与格式/API/迁移契约；只更新确实受影响的文档。性能数据以代码 SHA、CI、样本和测量口径标注，不得覆盖历史实测。迭代结束提供一个集中交接报告；无需为每次微小修改新增报告。README 应可在全新环境指导使用。
- 提交代码、测试、文档；不要自动合并 main，不要提交环境/数据库/密钥。
- 每次交接报告只需一个文档：实际变更、提交号、测试结果（命令/环境/通过失败数量）、性能数据、仍有的问题及下一步最优任务。不要把规划写成已经实现。

推荐先读 docs/storage-next.md（当前架构决策和交付门槛）、docs/architecture.md、docs/roadmap.md，以及最新迭代报告 docs/iteration-storage-next-native-2026-12-01.md 和格式规范 docs/storage-next-format-v1.md 至 docs/storage-next-format-v3.md。v3 仅适用于显式启用的实验性 hashless range block，不改变默认归档格式；性能历史见 docs/performance-baseline.md。旧迭代报告作为历史证据，不能覆盖当前契约。

历史迭代 `work/run-archive-storage-lab`：单 run 归档与独立字典编码实验，代码提交 `5d05d65`；Ruff、Mypy 和 pytest 187 passed、1 warning。产品 SQLite schema 仍为 v7；字典实验仅对隔离成交表进行物理布局对比，不修改源库。性能结果以当前 CI artifact 为准。尚未实现热库自动清理，不得删除任何唯一原始证据。

历史迭代：`work/timeline-layout-lab` 基于 V8 回收实现。V8 代码 `7ed2ee0` 质量与端到端性能检查通过（189 tests / 1 warning）。10k 动作回收后热库 3,391,488→53,248 B；两份 ZIP 各 971,311 B，合计 1,995,870 B，不含临时空间。禁止自动清理；仅停写者、双副本验证、全字段一致、显式确认后允许回收。Schema 仍为 V8；布局实验不改产品存储。当前报告见 `docs/iteration-timeline-layout-2026-12-01.md`。

Storage Next 正式主开发分支 `work/storage-next`，实现见 `src/marketworld/storage/event_blocks.py` 和 `src/marketworld/benchmarks/event_blocks.py`。代码提交 `e2358fc`：基础 Ruff/Mypy/pytest 200 passed、4 skipped（未安装可选 codec）、1 warning；专用 workflow 46571687940 安装 storage-next extra，204 passed / 1 warning，性能测试完成；列式 Zstd 真实合成负载 10000/20000 动作分别 705668/1412424 B，仅 timeline 和 action_trades 投影，不可视作完整归档。原始 SQLite V8、归档/回收流程及交易规则不变。事件块仅含 timeline/action_trades，绝不是可独立还原的完整档案；禁止据此删除原始数据库。完整交接 `docs/iteration-storage-next-2026-12-01.md`。

SN1 当前实现：`archive-next` / `restore-next`，V8 六张表的完整逻辑归档；旧 archive-db / archive-run / reclaim-run 不改。仅归档目录记录保留外部旧档案引用，不打包历史 ZIP 内容。源库只读，独立恢复原始哈希/语义验证及逐字段相等后发布，不覆盖或自动清理。新 .mwn 尚不能用于 reclaim-run。代码 fc7af11 的基础质量检查 204 passed / 6 optional skips / 1 warning；专用 CI 46573170453 完成（210 passed / 1 warning），普通回归 46573170406 通过。同源 10k 动作：旧 ZIP 975100 B，新 .mwn 707407 B（-27.45%），独立恢复 verified=true；无检查点性能样本。f89c304 基础 CI 46573574105 通过；专用 46573574147 和回归 46573574199 均成功。当前格式详见 docs/storage-next-format-v1.md。SN1 后续门槛：历史兼容 fixture、完整状态指纹/故障注入、Windows、峰值资源与规模认证；不要误标 SN1 全部完成。

本轮：Python 列编码先计算精确候选长度再构造胜者；Rust/PyO3 独立可选 wheel（native/block-kernel）仅处理位打包/解包，兼容 v1 字节。默认 Python；MARKETWORLD_BLOCK_KERNEL=rust 显式选取，缺失/错误不静默回退。Windows/Linux 独立 CI 对同源字节和配对时间进行验收，结果以 artifact 为准。不得因语言替换改变交易规则、证据或引入默认 Rust 工具链。当前交接 docs/iteration-storage-next-native-2026-12-01.md。

本轮最终代码 `cee8b63` 的基础质量 CI 46574667079：211 passed / 18 optional skips / 1 warning，Ruff、Mypy 通过；此前两平台原生 wheel 已编译，未通过整套 CI。最终 native 46574667128、performance 46574667035 待核对；无提速承诺。详见本轮集中交接。

原生 Linux 配对实测完成（cee8b63 / 46574667128）：229 passed、Rust 模式专项 23 passed，705489 B 字节流完全一致，编码/解码仅约 1% 改善，不默认启用。热点是行预算、列选择、标量处理与字节读取；下一步扩大到完整批次原生处理。Windows 编译成功但旧 RSS 模块 mypy 失败，已添加平台判断，待复验；Windows RSS 暂报 null。详见本轮报告。

本轮主路线：Rust/PyO3 0.2 完整列式块候选，python / rust-bit / rust 三路显式对照，Python 仍默认；.mwn v1 和市场语义不变。流式写入只对预算检查过的块跳过重复 Python 行扫描，原生入口独立验证边界。实验测量包含单次完整归档/恢复及五轮投影，不能将单次样本视为稳定性能。当前交接 docs/iteration-storage-next-block-2026-12-01.md。

本轮 bfdbd19 Linux 实测（46575564367）：233 passed / 1 warning，Rust 模式 23 passed；完整块 1.67x 写、5.68x 解码，文件 705461 B 完全一致；完整归档/恢复单次约 1.353/1.194 s 对照 Python 1.430/1.246 s，均 verified，不能当作稳定全流程加速。Windows 上轮失败为可选 dbstat 未编译的测试假设，已修正而非跳过交易验证；最终平台复验待核对。下一步优化真实恢复阶段并测量峰值资源，不盲目改默认后端。

本轮完整恢复优化：压缩流边读边校验、按表有界 executemany（1024 rows / 8 MiB 缓冲预算，超阈值单行单独处理）、按行合并摘要 update；仍保留恢复前后全逻辑证据摘要、检查点、完整性和正常回放。新增 restore_stage_seconds。前轮 effba80 的 Linux/Windows 原生复验 46575906882、quality 46575906927、performance 46575906873 全部通过。当前交接 docs/iteration-storage-next-restore-2026-12-01.md；本轮结果以实际 CI 为准。

本轮 5932faa：基础质量 215 passed/21 optional skips；Linux 原生 236 passed、Rust 专项 26 passed。完整 Rust 单次 10k 恢复 1.303 s，其中完整性检查与状态恢复 1.018 s（78.14%），解码/写入/提交 0.157 s。上一轮 Linux/Windows 全部通过，wheel 分别 213081/123223 B；新一轮 Windows 等复验待核对。后续优先拆解恢复热点，保持市场语义和证据，不跨 runner 宣称因果提速。详细见本轮交接。

本轮恢复优化：直接解码 revision receipt，复用每个参与者 principal；拆分 SQLite integrity/FK、哈希链和其他恢复时间。早期 20590925 语义 v4 与现行 raw v4 兼容（严格限定原始 canonical 表示），不重写历史证据。新增同源、固定旧 SHA、独立子进程、完整含 journal 状态指纹对照。当前交接 docs/iteration-storage-next-replay-2026-12-01.md；CI 实测未读取前不宣称性能收益。

恢复同机实测 3ba255b：220 passed /21 optional skips；20k 四标五轮恢复中位 1.79794→1.74319 s（-3.04%），全部含 journal 状态指纹一致。hash 约 11.3%；后续新增独立 CPU 热点和实际历史 writer 20590925 → V8 → .mwn 恢复 workflow，待认证；不宣称普遍提速。见本轮交接。

本轮 3ba255b Linux/Windows native、完整归档及性能回归已通过；Linux 单次 10k Rust restore 1.10205s，integrity/FK 9.743ms、hash 97.275ms、其他恢复 745.558ms（67.65%）。当前实际旧 writer 与 profiler 复验 46593205270 待查；未完成 100k/1m 认证。Python 仍默认，线上 V8 不变。

实际历史 writer 20590925 → schema6 200动作 → V8 → .mwn 已通过 artifact 15459768896，摘要未改写、完整状态一致。独立 profiler 找到 deepcopy 近120万次；追加 ledger typed detached_copy，保留可变字典隔离与所有预演校验；基准改固定紧邻旧 SHA abae612。最新质量/配对结果需读取后再确认性能。

历史真实兼容性 CI 46593205270、上阶段长周期 46592771532 已成功。账本新优化 bcc6966 首次 CI 类型前向引用失败，42620be 修复；复验 46593864035/46593864032/46593864018/46593864023 尚待核对。未合并 main。

上一轮 42620be 全部 CI 成功：20k 四标同源恢复 3.52485→2.47858s（-29.68%），100k 压力及性能回归通过。本轮正式实现私有 prepared ledger post-state/delta，owner+mutation epoch 防陈旧/重复提交；完整预演结算只执行一次，随后在 Exchange 锁内先提交已验证订单簿再应用账本结果。所有原有约束与 journal ID 不变；不是持久化 ACID，异常资源故障仍需 fail-closed。最新交接 docs/iteration-storage-next-delta-2026-12-01.md。结果待 CI，不自动合并或迁移。

本轮 2c8e4ea 基础质量 230 passed / 21 optional skips，20k 四标配对恢复 1.520956→1.437258s（-5.50%，完整状态一致），历史 writer 兼容/普通性能通过；Long-cycle 46595274862: completed/success at report update; artifact not inspected.。独立 profiler 确认结算次数 20k→10k，下一步检查撮合预演堆遍历；完整市场场景与评测须并行收敛。见 docs/iteration-storage-next-delta-2026-12-01.md。

## 2026-12-01 接续开发：订单簿 frontier

基线 d907ba4，候选代码 11482d8，差分测试 942376d，配对 CI 9229e3c。保留 Python 撮合和 V8/Storage Next 契约，未合并 main。
- 预演直接检查原 heap 根；仅需更多成交时扩展 frontier，按有符号价格键裁掉不可能成交的子树（父键不大于子键，失效节点也满足此条件）。预演依然完全只读，保持价格时间优先、maker 价、成交 ID 和 self-trade 拒绝。
- 提交成交和撤单后清理失效根，内部失效节点继续使用有界惰性删除。此变更只影响内部 heap 形状。
- 增加 8 个固定种子的 600 步独立排序 oracle 测试，以及失效内部节点、先可成交后 self-trade 拒绝的定向测试。全量 CI 和 d907ba4 同源配对性能结果尚未确认，不宣称提升。下一步须确认匹配、撤单、resting、多标的不同形态的延迟、吞吐及完整回放等价，尤其防止提前清理根将成本转嫁到撤单路径。
- 已读取上一轮 2c8e4ea 的长周期 job 142462710117 日志（run 46595274862 成功）：100k matched 动作、50k/50k prefix/suffix，检查点 DB 33,079,352 B，检查点/完整重放 34.2049/34.3490 s，报告峰值 RSS 94,801,920/94,535,680 B，完整导出指纹一致。10k resting 动作 DB 2,740,224 B，20k cancel 动作 DB 6,692,864 B，20k multi 动作 DB 6,946,816 B。均为上一轮单次 Linux runner 结果，不能跨 runner 因果比较，也不是 .mwn 百万级认证。
- 下一优先级：确认当前 CI，完成同源多形态性能对照；推进 SN1 百万级完整 .mwn 归档恢复、空间与 RAM 峰值测量，再推进 SN2 双副本安全回收。市场场景与评测主功能并行，不继续无限微调撮合。

## 2026-12-01：全归档规模认证工具

新增 `src/marketworld/benchmarks/archive_scale.py`、`tests/test_archive_scale.py` 和 `.github/workflows/storage-next-scale.yml`，代码 5c152a6/03c87af、测试 3358ed8、workflow 9890ef3。运行 `python -m marketworld.benchmarks.archive_scale --workdir runtime/scale-100k --pairs 50000 --codec zstd`；百万级将 pairs 改为 500000，使用不同新目录。要求安装 storage-next extra。生成/归档（含内部恢复验证）/独立恢复/独立状态指纹四个子进程，分别记录 RSS、耗时、每100ms工作目录逻辑文件大小采样；包含临时 staging 与 sidecar，非硬性磁盘上限，Windows RSS 可为 null。要求六表摘要、run 摘要、实际文件尺寸、完整状态指纹（含 journal 摘要）相符；生成目录保留，不自动回收或迁移。CI 100k matched/multi、20k resting/cancel；1m 仍显式运行。上一轮 frontier CI 及本轮 CI 未获取结果；不得宣称通过或新提速。当前下一项：读取实际 CI、测量并修复失败，再运行 1m 和高参与者/长逻辑时间/带检查点等规模组合；随后推进 SN3 热存储事务协议和 P1 市场世界。详见 docs/storage-next.md。

## 2026-12-01：Storage Next 单实验归档与回收候选

本轮继续开发，不因未读取前轮 CI 停止。代码 21878e8/1536c90/780b110/db96733，测试 0a0ca71，合成回收 profiler a5b3a3e，Linux/Windows workflow e61bd9c。新增 `archive-next --run-id ID --output FILE.mwn`（只终态、同一快照内校验 V8 schema，独立六表恢复验证），`reclaim-run --format next`（默认旧 ZIP 不变）。复用双副本 SHA-256、独立恢复、live 事务内全字段与类型相等、归档目录和删除原子提交；默认预览，必须显式 apply 和 confirm-run-id；独立 optimize-db 释放物理空间。禁止真实数据应用直至验收，禁止自动删除档案，不改线上 V8/格式。当前实现需要额外单 run 临时快照和恢复 staging，后续需测峰值并优化。

合成测量 `python -m marketworld.benchmarks.reclaim_next --workdir runtime/reclaim-lab --pairs 5000 --codec zstd`：终态归档、独立副本、预览/应用/物理整理、从备份独立恢复并核对完整含 journal 摘要的状态指纹；报告 DB/WAL/SHM 前后、双冷档、稳态热+冷、分阶段耗时。保留全部测试文件，稳态不含恢复验证库和报告，不是峰值。当前远端 CI 尚未获取，容器 DNS 无法克隆 github.com，未执行全量测试，无新性能实测。继续并行 SN3 热前缀封存和 P1 场景主体，不等待 CI 才设计后续功能。旧交接中 '.mwn 不能回收' 指历史版本；本段为当前实现。

## 2026-12-01：SN3.0 在线封存基础

继续开发：013ad65/b6ec645 为有界单实验范围块（timeline+action_trades、原始字段与类型、连续序列/前后锚、独立摘要、列式压缩及精确原始行核对）；e64da9c/8df9da3/d7ddd97 为独立 SQLite shadow 目录，块发布与 head 同事务、整库完整校验后无覆盖发布；2c1620e 为四种负载、损坏/断裂/重复/元数据漂移/事务回滚测试；45029d6 为 seal_profile；8c38f1b 为 Windows/Linux CI。运行 `python -m marketworld.benchmarks.seal_profile --workdir runtime/seal-lab --pairs 5000 --workload multi --codec zstd`。报告实际 shadow SQLite 文件、源 timeline/trades/unique-index dbstat（可选）及耗时。它只估算封存候选空间，额外保存原始 V8，不是在线实际节省。原始语义哈希链并未被块摘要替代；单超预算范围失败，尚无自适应拆分。未进行 V9 迁移、未修改线上读写、未删除任何证据。容器实测 GitHub DNS 无法解析，未运行完整测试，CI 结果尚待核查。

下一步 SN3.1：隔离 V9 候选，统一 evidence reader 覆盖 timeline/action_trades、幂等 receipt（含拒绝）、注册顺序、检查点锚与 hash verification；精确 action key -> sequence 索引；单库事务下封存块、索引与热前缀移除原子化；旧版拒绝新 schema。先验证跨边界读、重放、重复请求与故障恢复，再实测实际物理空间。继续 P1 市场世界功能，不等待 CI 才进行独立模块开发。不得擅自将 shadow 作为权威存储。详见 docs/storage-next.md。

## 2026-12-01：SN3.1 隔离 V9 混合存储候选

代码 d2f9c13/9d9e496/79d9a98 evidence_reader，fd3b9b5/05a5a0e hybrid_candidate（单库候选封存 + 离线反向 V8 重建），090dd1b 未来版本拒绝且失败关闭连接，44524c4/3f6500b/99ccb1a 差分/拒绝回执/故障测试，dd91d64 hybrid_profile，6ffa6e8 Linux/Windows CI。V8 只读快照复制到临时库；事务内块、精确动作定位、重复 prefix 行移除（成交外键级联）、version=9 原子提交，原头不变；离线 VACUUM、完整 typed rows/locator 与原始证据比对、FK/integrity、无覆盖发布。V9 不进入现行 API/SQLiteStore/RunManager。读层提供 raw range/trades/anchor/action/registration；点查不是整链认证。rehydrate_hybrid 从 V9 重建新 V8 并正常语义恢复，benchmark 比较六表摘要及含 journal 的状态指纹。未实现直接 V9 恢复、增量封存、在线 append/fencing 或生产迁移。原始 V8 保留。

测量：`python -m marketworld.benchmarks.hybrid_profile --workdir runtime/hybrid-lab --pairs 5000 --workload multi --codec zstd --seal-percent 90`，新目录。候选物理体积含 locator 和 VACUUM，不含暂存/源/验证副本，RSS 为单进程非分阶段。CI 新结果未确认。当前重新运行 git ls-remote 仍为 Could not resolve host: github.com（本地开发容器问题；GitHub connector 写读正常）。独立简化 SQLite 样本已实际验证一致读快照 backup、DDL/版本回滚、级联删除、头保留、VACUUM、反向插入和 integrity check；不是完整项目测试。下一步 SN3.2 统一语义读层并直接恢复 V9，开发增量 seal/append 边界；继续并行市场功能。不因 CI 未读取停下独立开发，但不可宣称新性能或切换生产。

## 2026-12-01：持续三线开发（存储/性能/后端）

用户明确要求长期持续存储与性能优化，同时加快完整后端；独立工作不等待其他路线 CI。后端：0bb71f0/d92eaad strict manifest v1、b287325 reference runner、1f736b4 两标 halt pack、bf7241d 测试。执行 `python -m marketworld.scenarios.reference --manifest scenarios/reference-liquidity-halt-v1.json --workdir runtime/reference-demo`；通过普通 RunManager 身份/订单/成交/撤单/事件，不绕账本，报告独立指标和重启状态指纹，保留 operator manifest/DB，不导出 token。未来安排和种子不得暴露参赛者。仅合成参考环境，未实现外部 AI 决策窗口、正式公平比较、校准订单流或排行榜。预期示例 29轮×2标、ACME停牌5轮，212 actions/53 fills/82 volume；仅测试期望，非实测。

存储研究：65d0bdb/72cd065 entropy_profile 只读有界采样，经验边际/条件/差分/字节熵、基数与实际独立列压缩大小；不输出原值，不把估计当压缩下界或全库容量。性能：f3c8917/57b7cf1 隔离 V9 单块缓存（2 MiB raw/4096 rows，非 RSS 上限）完整块等价才复用，点查直接索引，变化重新验证；decode 次数测试待执行，不宣称新提速。e3951b6 专项 CI 已配置。当前容器实际 git ls-remote 仍报 Could not resolve host: github.com；GitHub connector 正常提交，未取得本轮完整项目运行结果。无新实测、无新增默认依赖、无生产迁移、无 main merge。下一步后端外部决策窗口/批次运行器与 SN3.2 语义读层并行；依据实测进一步探索 SIMD、紧凑索引及信息熵驱动编码。

## 2026-12-01：外部 AI 决策窗口 + 单遍证据读取

本轮 5070e45/4562373 新增 `scenarios/windows.py`，严格 JSONL protocol marketworld-decision-window-v1，单参赛者独立世界、背景报价、固定逻辑窗口、完整 reply 先验证 round/revision/schema/最多16 actions/65536字符，再按顺序通过正常网关执行。空动作 hold、真实拒绝回执、订单 ID 命名隔离、完整链及重启状态验证。92af595 测试、d74b65e 示例：`python examples/decision_client.py --manifest scenarios/reference-liquidity-halt-v1.json --workdir runtime/interactive-demo`；参赛系统内部不限制模型/Harness/工具。只传正常 participant observation 与自己上一窗口回执，不传种子/未来事件/后台凭证。操作者必须独立隔离私有 manifest/DB 和外部进程，当前无硬 wall-clock timeout、自动恢复窗口、异步成交推送或正式公平性认证。异常回复不执行 entrant batch，已提交背景记录保留；无成功报告。不是正式排行榜。

性能/存储：fe7be1b/2a31791 合并事件与成交读取，封存块一次 decode；4b4b616 接入 V9→V8 离线重建，组合批次1024行/8MiB（单超大动作例外），保持原事务和恢复校验；0c0336d paired read profiler、505f4bf/d9fed77/b5e989c 工作流/测试。四块预期 decode 8→4，非实测吞吐。命令 `python -m marketworld.benchmarks.hybrid_read_compare --database runtime/hybrid-lab/hybrid.sqlite3 --run-id profile-persisted --json-output runtime/hybrid-lab/read-compare.json`。无新空间比例或生产存储切换。当前实际 git ls-remote 仍 DNS 失败；最新 GitHub combined status 空，不能判定 CI 通过或失败；未在容器运行完整项目测试。继续 SN3.2 semantic adapter/直接 V9 恢复、紧凑索引与后端外部运行控制/批量调度并行。文档同步，未合并 main。

## 2026-12-01：大规模开发 — 直接恢复、精确紧凑索引、独立批次

已重新打通 CI 查询：使用 GitHub 允许的只读 workflow runs 集合 `/repos/111ignore6/marketworld/actions/runs?branch=work%2Fstorage-next&per_page=25` 获取真实 run/job，再读日志，不依赖 push combined status。当前本地容器实测 git ls-remote 仍为 DNS Could not resolve host，远程接口正常。实际历史 CI 已确认：46598854220 100k matched/multi、20k resting/cancel 成功，matched/multi .mwn 6995236/7040826 B，独立 restore 13.429/14.987s，状态一致；46600052908 双平台 reclaim 成功，Linux 10k 终态主库 3522560→53248 B，双 .mwn 各723356 B，保留总1499960 B；46607532612 双平台 294 passed，10k 90%封存 multi 3522560→1531904 B、cancel 3383296→1568768 B，六表+状态一致。完整来源/口径 docs/performance-baseline.md。

本轮 06d6017 共享原 V8 hash 检验，4dea999/1f5acc3/0c9be1c 只读 hybrid_recovery 直接原 RunManager + checkpoint + journal + receipt，不重建 V8；四负载/有无 checkpoint、损坏测试，46610921799 301 passed。e2dedec/4eb083b/98ca5dc/bcc5e07 ProcessDecider + BatchPlan：外部 argv 无 shell、单窗口发送接收 deadline、隔离独立市场/新进程、同预算种子矩阵、失败/超时/无分保留、独立指标统计，46611486959 308 passed。运行 `python -m marketworld.scenarios.batch --plan examples/batch-plan.json --workdir runtime/batch-demo`，激活 Python 或绝对解释器。非安全 sandbox，外部子孙进程可能残留；无硬整场资源上限、自动恢复或正式公平排行。协议只限制外部，不限制参赛内部模型或工具。

紧凑索引 c8bb274/baceba5/7617bfa/ef993c8/914db2c/665c2b9/b63e0c5：V10 独立候选，8字节 BLAKE2b 长度前缀原始 key fingerprint + seq，完整原始 ID 在块中，精确命中/冲突桶全比较、每原始映射/计数及 hot overlap 核对，>4096 collision bucket fail closed，原 V9 留存。a586752 原子提交测试/paired profiler/CI；46612329120 Linux/Windows 全通过 317 passed /15 skips/1 warning；46612328886 default 311 passed /21 skips。10k short V8/V9/V10 3198976/1515520/1388544 B，long 128 hex IDs 5939200/3485696/2293760 B；long index 1482752→294912 B。V10 额外全文件节约8.38%/34.20% 但初始点查慢84–89%，V9 direct 恢复比 V8 慢约42–48%；不晋升默认。ff4e14f 去除命中重复点查，单次调用回归及新 CI 复测。命令 `python -m marketworld.benchmarks.hybrid_advanced --workdir runtime/advanced-long --pairs 5000 --identifiers long`。真实数据不删除，V8 production authority 不变，V9/V10 可反向 V8，还未实现在线增量 seal/append。

下轮：优先读取最新配对结果，实测重复解码和索引范围定位成本，优化不牺牲原证据；继续在线封存与市场功能（私有挂单/异步成交、运行控制、信息渠道、正式多维评测）并行。当前百万级完整新格式未认证。不要自动合并 main；本轮后期使用原子 tree/commit + expected branch HEAD，减少多文件分散 CI 触发。

## 2026-12-01：百万级正式验收 + 批量索引优化

用户要求实际 100 万级验证。e8a51855 原子提交 `benchmarks/million_certification.py`、`hybrid_advanced._generate` 可选不带 tracemalloc 的计时/抽样延迟/live fingerprint、16-action 九阶段 smoke、独立 workflow。真实 run [46614923134](https://github.com/111ignore6/marketworld/actions/runs/46614923134) job 142529397388 已通过 Ruff/Mypy/Pytest、规模阶段进行中；固定此 commit，不被后续优化混入。1m durable actions=500k fills，4标，short IDs；同源生成一次，full .mwn archive/独立 V8 restore/V9/V10 90%封存、四种恢复结果与 live 含 journal 摘要一致，独立进程 stage RSS、100ms 可见工作区采样峰值，性能阈值与正确性独立，不伪造百万结果。基础 cold <=100MB/hybrid <=200MB/recovery <=60s/gateway >=5000/s，挑战70/150MB/30s/10000/s，lab sampled peak <=1GB 额外挑战；实验保留多个副本故与正常单布局容量不同。命令 `python -m marketworld.benchmarks.million_certification --workdir runtime/million-lab --pairs 500000 --codec zstd`。CI 仅上传 JSON。尚未完成真正百万级验收，运行中 job log REST 尚不可读，未宣称实测数字。

前一轮实际 rerun 46613201085 f4c539f 双平台318 passed/15 skips/1 warning，4个批次全 scored；Linux short V9/V10 point .067422/.069970s、long .120515/.122395s，Windows short .115927/.119654、long .237411/.219423，V10 初始近一倍的点查开销已收敛，同样本 V9 direct 仍比 V8 慢。完整原日志口径记录 performance-baseline.md。f319695 本轮后续提交 batch exact locator 128 keys CTE join，碰撞仍查完整原始 key，count、sequence、hot duplicate 和 bucket uniqueness 不变；本地独立 SQLite 3.46.1 100k synthetic keys 5轮交替实际 scalar .223306169s vs batch .086017308s，-61.48% /2.60x 仅 SQL verification 子步骤；新完整 CI 尚未确认，不能计入正在执行的百万基线。无生产切换/真实数据删除/main merge。下一步读取实际 run report，按落后指标定向迭代并复测。

## 2026-12-01：百万级运行期间独立推进

复查 pinned million run 46614923134，质量已过，规模仍 in_progress，运行日志未取得最终报告，不宣称百万结果。f319695 批量定位验证已完成双平台专项 46615268051（322 passed /15 skips /1 warning），实际10k配对结果记录 performance-baseline.md；恢复仍慢于 V8，不能将独立SQL微基准解释为整链加速。d45e0ea 添加 HTTP 私人挂单精确查询（既有 reservation O(1) 字典期望查找、锁内版本、仅本身份，已成交/撤单/非本人/缺失统一404，原 JSONL 不改），首次 CI 46616228426 Ruff I001 import 格式失败，本次修复，新增部分成交/取消/隐私测试待复测。fc5c81e 混合只读链校验时缓存本run最多4096注册 seq/id，成功后复用，超限回原扫描，不保存整历史、不弱化校验。实际收益待项目实测。继续完善随机历史块定位、在线封存及参赛运行控制；无真实数据删除、main merge 或生产版本迁移。

## 2026-12-01：百万级验收完成，针对峰值磁盘推进

实际 pinned run 46614923134 / job 142529397388 / artifact 15472011287 成功（319 passed/15 skips/1 warning）。e8a51855 1m durable actions /500k fills/4 instruments/short ID/Python block kernel/Zstd，live vs V8/restored/V9/V10 state fingerprint 含 journal digest 一致，六表一致。V8 331878400 B、cold 71276189 B、V9 147443712 B、V10 132980736 B。gateway 4091.045/s，loop244.436s、checkpoint23.219s、p50/p95/p99 227044/289230/383075ns (7814 sampled)。V8/V9/V10 recover+fingerprint 88.543/129.045/137.403s。archive146.374s、restore120.267s；restore decode/insert 27.987s，hash20.561s、other recovery48.706s、pre/post evidence10.359/10.829s。peak RSS314093568B，lab sampled peak1483641936B 于 V9 clone+seal+VACUUM。容量核心达标，cold70MB stretch、吞吐、恢复、实验峰值均未达标。完整表和限制见 performance-baseline.md。6c085ab 后续 46616583586 双平台成功，Linux326 passed，私有挂单/注册复用验收。

本轮 e7f5dd6 `storage/hybrid_direct.py` 直接构造单run候选，源一致快照、fresh canonical schema、全元数据/热尾/压缩块+索引，原 anchor trigger；拒绝多run，逐字段类型与原始证据验证，独占发布，保留旧 clone builder。6f1a99f 单遍 merge 原始 timeline/fills verifier，新增 `python -m marketworld.benchmarks.direct_build_compare --workdir runtime/direct-build --pairs 50000` 同源100k clone/direct 比较，初始文件差分的采样峰值；实际 CI 46634399136 运行中，不能宣称新实测收益。38278d8 私有新归档恢复 staged DB 使用 DELETE journal + FULL sync，避免单大事务 WAL 接近库大小；正式 SQLiteStore WAL 不变，新增测试检查 journal/sync，尚待验收。无真实数据删除/生产切换/main merge。下一步先读两平台对比，profile 大规模 hash/恢复/检查点瓶颈、减少临时空间，之后固定版本复跑百万门。仍要持续后端功能开发。

## 2026-12-01：十万构建实测、账本摘要原生化、百万复测

6f1a99f 46634399136 jobs142596984551/142596985001 双平台335 passed。100k actions/50k fills，同源 V8 32632832B；Linux clone/direct 额外采样峰73737920/15528388B（-78.94%），build5.161713/4.706907s，最终14655488/15527936B；Windows 73561496/15524290B，6.707010/5.483505s，14651392/15523840B。最终直接库约+6%，无 VACUUM；恢复状态完全相等。单样本、100ms采样、相对初始工作区，不是总峰值。私有 restore DELETE/FULL 质量、reclaim、native CI success（46634722443/46634469098），未独立大规模测峰值。

e038494 `runs/checkpoint.py` _JournalDigest 原生 JSONEncoder.encode 单entry保持精确原 v1 canonical bytes，externalized 重建同步摘要，不再遍历重建 journal；Unicode/escaping/空/多条 golden tests。默认46635834305 334 passed/21 skips/1 warning，long-cycle46635834318成功。容器独立代表性字典20k五轮交替旧.715527858s/新.228741946s，3.13x，仅摘要子步骤，不是全链或 Rust 实测。`benchmarks/journal_digest_compare.py` 实际 JournalEntry paired profiler。085b8fe direct single-run V10 compact=True，从源V8直接写 fingerprint 索引+blocks+hot，原始行/元数据逐字段类型相等、fingerprint+seq批量校验与count/collision uniqueness，强制碰撞测试，默认quality46636101704成功。无中间V9复制/转换VACUUM/重复V9语义恢复。仍只读隔离候选。

e870c715 第二次百万固定版本 workflow run [46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125) 已启动，原9阶段、1m actions/500k fills、同样Zstd/Python kernel、direct V9/V10 + journal 优化 + 私有restore，原正确性与性能阈值不变。clone仍CLI默认；命令 `python -m marketworld.benchmarks.million_certification --workdir runtime/million-direct-lab --pairs 500000 --codec zstd --construction direct`。全部实验副本保留，报告总峰和每阶段额外峰，不能通过删副本伪造总峰达标。当前run进行中，完整报告未有；先读实际结果再定下一轮。无生产迁移/真实数据删除/main merge。本轮集中底层，后端异步成交、运行控制和在线封存尚未推进。

## 2026-12-01：私有成交反馈与整体进度核对

a529c6f 新增 HTTP GET /api/v1/runs/{run_id}/fills，observation scope + 既有 bearer，V8 durable action_trades 原 PK range；inclusive (sequence,trade_index)，每页最多256匹配+1 lookahead，扫描最多2048 timeline sequences（单事件填充数非全局硬上限），已知 head/market_revision，返回 own order/side/price/qty/tick，不直接披露对手身份/订单，无新表/索引/重复通知；空页可能 has_more，保留 cursor 可重启轮询。不支持无store manager（503），不是推送、JSONL v1 不变。multifill/passive/restart/privacy tests，46636975661 job142605953356 默认339 passed/21 skip/1 warning；a26888f sparse empty-page regression 已提交。085b8fe 全部 advanced Linux/Windows CI 46636101653 各342 passed/15 skip/1 warning，四批次全scored。第二次百万 e870c715 46636191125 已通过 quality 和 canonical journal paired 阶段，规模运行中，暂无最终结果。本轮无存储格式或正式写路径修改，后端仍有 JSONL private execution、批量恢复、信息机制、过程隔离、在线封存、排行榜等缺口。整体定性 Alpha 后期，不使用未经定义的完成百分比。参见 docs/project-status.md。

## 2026-12-01：信息机制、参赛 V2、历史区间定位

cb1c7049/8242ecac：独立 strict InformationPlan v1（1024 events/16 messages per window/1MiB），release_tick 与 effect_tick 独立，public/entrant label，固定中枢冲击+原随机游走+价格带，停牌仍更新中枢。仅发送已发布消息，不直接给 effect_tick/shift/未来表。opt-in `marketworld-decision-window-v2`，v1默认请求不变；reply精确匹配协议/round/revision。V2 每窗口通过原 durable fills cursor 读最多256 own fills，去除 entrant: namespace，previous_receipts不含完整 trades 改 fill_count，可能 backlog，最终私有 report 留一页与 has_more。information.json + SHA256、batch case information path 与 report hash/protocol。命令 `python -m marketworld.scenarios.batch --plan examples/information-batch-plan.json --workdir runtime/information-batch-demo`。单entrant合成市场，不是多entrant真实信息隔离/校准；信息 sidecar/hash 未绑定 market chain 或独立 transcript；无 process sandbox/resume。默认46638495054 344 passed/21 skips/1 warning，cross-platform demo待确认。

5477ca83：query_only consistent snapshot 元数据目录全覆盖/无重叠/anchor检查后按PK predecessor+bounded range定位，原 block digest/decode 不变；_HybridReadStore仅完整hash+locator校验后复用一个已admitted reader，下一次验证清理；通用reader仍保守重叠查询。新增exact point/range差分与重叠拒绝测试，最新 CI/性能实测待确认。不增加存储索引、不改生产V8。第二次百万46636191125仍规模阶段，暂无最终结果。保持三线并行；后续在线封存/批量恢复/正式排行榜仍未完成。未合并main或删除真实数据。

## 2026-12-01：批量运行控制、恢复、成绩比较

0ac7602/5086c0d/48098cd/f8195ba/5d9465e/562638f/e8a4668：batch_state atomic result.json (file fsync+replace), batch-identity.json ordered plan/seeded manifest/info fingerprints (no raw argv), cooperative .operator-lock; --resume only identical identity, saved terminal results validated+world report/DB existence checked (not full replay), previously started directory w/o result -> terminal interrupted/no metrics/wall unknown, never silent retry; remaining unstarted trials only. Derived trials.jsonl rebuilt, final report atomic. Legacy no catalog cannot resume, hard kill lock requires operator verify process tree stopped before manual removal, no actual model state/power-loss/environment attestation or OS sandbox. batch_status read-only (not global snapshot). evaluation/comparison.py per-case matched seed matrix, finite verified metrics, full cohort only per-metric rank with exact ties/direction, incomplete no ranking, descriptive paired differences/win/tie/loss plus coverage, no composite/cross-case/inference. Commands `python -m marketworld.scenarios.batch --plan examples/information-batch-plan.json --workdir runtime/operator-demo`, `python -m marketworld.scenarios.batch_status --workdir runtime/operator-demo`, append --resume to original batch command. Tests interrupted/no rerun/lock/mismatch/status/rank. Initial static checks failed syntax/ruff/mypy; fixed. e8a46685 quality46641086558 actual351 passed/21 optional skips/1 warning; advanced46641086589 pending at last read. Previous 5477ca83 advanced46638711295 both OS success, V1/V2 each4 scored. Second million46636191125 still scale in_progress; no new final performance result. This round prioritized complete operator backend over new storage format, no production migration/main merge/real data deletion. Next measured performance, online sealing, realistic background behavior and official competition lifecycle.

## 2026-12-01：持久化热路径与增量封存

上一轮 operator advanced46641086589 双平台357 passed/15 skip/1 warning，V1/V2批量、status/resume成功。947f58e0 gateway record_action known_absent=True 内部路径：网关持锁已 action_record miss，expected_head 必填，BEGIN IMMEDIATE head fence +原 UNIQUE拒绝冲突，普通API默认 idempotent路径不变；compact revision receipt canonical JSON/empty trades优化，hash bytes/schema不变。46642358899 双平台359 passed/15 skip，20k durable actions 每样本/3 paired，Linux double_probe 9.176447147s/2179.49/s -> fenced 7.915371608s/2526.73/s (+15.93%)，Windows 4.9245415s/4061.29/s ->4.8469862s/4126.28/s (+1.60%)，所有恢复state一致。同runner相对比，baseline wrapper有小开销，不与旧百万绝对比，不宣称5k/s达标。recovery/longcycle/hybrid workflow success。容器独立10万 revision文本形成旧.179200793/new.011887103s, exact digest，排除varint与实际网关，不可用于整链提速。

4ab265ac/7f05558a/d19c3b8d/89ea47fa incremental offline V9/V10：`extend_sealed_prefix(source_path,candidate_path,run_id,through_sequence=...)` 同一single-run committed V8 head、source readonly，候选事务FULL/DELETE、旧block不重编码、不clone/VACUUM，只delta block+locator，原hot行/类型先对比再删除，完整catalog/head/metadata/raw/locator/integrity precommit，rollback。初版测试因首delta前驱在sealed而非hot失败，已改为anchor+range，随后lint/type修复。1c6c17ac profiler `python -m marketworld.benchmarks.incremental_seal_compare --workdir runtime/incremental-v10 --pairs 50000 --compact`，50%->90% vs fresh direct90%，100k 双OS 46643246952 pending，保留size/free pages与wall time，非峰值；不宣称节省物理空间或O(delta)，旧库仍有freelist。暂不能追加新交易，不是在线writer。第二百万46636191125仍 in_progress，无最终数据。继续针对真实瓶颈，先完成候选追加与增量验证设计、获取实测后再优化。V8权威不变，无main merge或真实数据删除。

## 2026-12-02：第二次百万完成、V10规模回退根因修复、候选增量同步

第二百万 e870c715 [46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125) job142603200186 完整成功，343 passed/15skip/1 warning，100k真实journal digest paired 2.46958x；1m actions/500k fills/1000007 timeline exact 6table + live fingerprint一致。V8 331878400B、cold 71284196B、V9 156336128B、V10 139284480B；stage generation325.499747s、gateway300.777312s/3324.718849/s（p50/p95/p99 132925/196267/344193ns，7814 samples），checkpoint8.484961s、archive120.771314s、restore89.084141s、V9 build43.246157s、V10 build1041.283073s、V8/V9/V10 recovery49.283460/68.038485/1233.614046s，restored V8 47.273235s。max RSS284938240B，sampled lab peak1030744909B；5文件合计1030661604B，不能将lab总峰和单次存储混淆。容量核心达标、cold70MB stretch/gateway/recovery/peak未过；跨runner不可严格因果。V10出现极严重规模回退，必须修复后复测，禁止promotion。

1bd46ec7 根因：SQLite fresh unanalysed 900k fingerprint index，普通 JOIN 执行 SEARCH a USING PK(run_id=?) 每128keys扫描全部索引，CROSS JOIN 强制wanted外循环+完整PK seek。容器SQLite3.46.1随机128×5 paired median .132135569/.000296842s，约445x；实际双OS locator-scale46702998999 jobs142841380997/142841380607 各369 passed/15 skip，Linux .131699132/.000256039 (514.37x)、Windows .133327/.0002298 (580.19x)，只SQL子步骤。所有text/fingerprint sealed/hot批量SQL修复、执行计划回归、900k profiler，原证据/碰撞验证不变。第三百万16c3c1e4 [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748) job142843275091已过quality/digest/900k plan preflight，规模in_progress，原门槛/保留策略不变，含前轮gateway fence；无最终数字。

上轮incremental 89ea47fa 46643246952 both367 passed；100k 50->90%: Linux V9 extend/rebuild3.243/3.819s、V10 12.770/13.334s；Windows3.726/4.552s、15.440/16.927s；各free13021184B但文件变大(28.55/27.03MB vs direct15.52/13.94MB)，V10旧join未修。2f876b2b `storage/hybrid_sync.sync_hybrid_suffix` committed V8 snapshot -> offline V9/V10 replica，同run固定participant/archive/config/created，ancestor fence, append only hot timeline/fills using trigger, retained old checkpoint overlap exact+source retention refresh, full raw/metadata/locator/catalog/FK/integrity precommit，rollback；保留原blocks，支持重复同步再封存，测试通过46703388171 366 passed/21skip/1warning。非独立live writer/非delta verification。3ea7f77c/904680f4 incremental reuse_pages=True 区间核验+locator insert+hot delete 后再下一块，同一事务保留最后全量验证；false延迟delete对照，PK sequence scan；首提交delete范围错误随后修正。100k identical initial copies comparison 46703789613 pending，不能宣称实际物理节省。最新质量/advanced待核对。V8不变，无main merge/真实数据删除。下一步读取第三百万和reclaim，聚焦原生恢复、真正append权威与bounded incremental verification。

## 2026-12-02：第三次百万通过，独立混合引擎闭环

第三百万16c3c1e4 [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748) job142843275091 success，372 passed/15skip/1warning；1m actions/500k fills/1000007 timeline all exact. V8 331878400B, cold71283415B, V9 156344320B, V10 139292672B. generate248.988277s, gateway233.079249s/4290.386235/s, checkpoint5.442235s, archive72.274760s, restore56.385495s, V9 build28.687406s, V10 build33.308426s, V8/V9/V10 recover31.979650/47.431206/47.102248s, restoredV8 31.603683s. peak1030760518B, max RSS314494976B. V10 second regression1041/1234s已实测消失；跨runner非严格因果。V9<=60s、容量core过；cold70MB stretch、gateway5k/s、V10<=30s、总峰<=1GB未过。5 retained files合计1030677207B，不是单run空间。

904680f4 [46703789613](https://github.com/111ignore6/marketworld/actions/runs/46703789613) both378 passed/15skip/1warning，100k 50->90% identical copy delayed/block/rebuild: Linux V9 3.270669/3.114039/3.866728s，bytes28545024/23502848 free7987200；V10 3.589694/3.676496/4.077710s，bytes27000832/22618112 free8646656；Windows V9 4.712283/4.756273/5.793324s bytes28549120/23498752 free7979008；V10 5.438072/5.700401/6.615194s bytes26996736/22614016 free8646656。~17.7%/16.2% less retained vs delayed，非总峰、非全部更快、未缩到初始以下。旧V10慢样本在join fix前。

ce94fec7/979bd705/7548a1ef：`storage/hybrid_writer.open_hybrid_manager(path)` context-managed independent V9/V10 single existing run，FULL/DELETE，read snapshot cache scope，RunManager original recovery/append/hash/checkpoint，runs head vs hot/fully sealed anchor，SQLiteStore._existing_action hook，hybrid exact cross-tier probe inside transaction even known_absent, V8 fast path unchanged，private fills sealed/hot. `seal_hybrid_hot(path,run_id,through_sequence=...)` separate offline session no V8 source, semantic recovery then full pre/post hash+locator+catalog, bounded exact codec roundtrip delta hot blocks with prefix anchors, locator insert/delete/update perblock, unchanged head/FK/integrity before commit. No source clone/VACUUM. Test rename original synthetic V8, independent append/cancel/private fill/checkpoint/seal/restart/rehydrate, injected fault after first hot delete rollback. Default 46721155020 375 passed/21 skip/1warning. Cooperative .writer-lock not OS-wide, must exclude raw/offline tools, no auto stale break, no live concurrent sealing/newrun creation/migration/powerloss certification. 049061f7 benchmark `python -m marketworld.benchmarks.hybrid_writer_compare --workdir runtime/writer-lab --pairs 2000 --cycles 3` initial4k+3x4k actions each independent V8/V9/V10, matched DELETE/FULL, fixed order, same fingerprint, seal/restart each cycle. First profiler lint error fixed; 46721434711 pending at handoff. Do not claim performance before results. V8 production unchanged. Next hard-crash tests, safe lifecycle/operator API, independent writer scale and bounded verification; no main merge/real data deletion.

## 2026-12-02：独立多周期验收、Group Commit 技术

049061f7 [46721434711](https://github.com/111ignore6/marketworld/actions/runs/46721434711) jobs142907616618 Linux /142907615705 Windows both382 passed/15 skips/1warning。same initial4k +3*4k actions =16k each independent V8/V9/V10，FULL/DELETE统一，fixed order；final exact fingerprint/head. final sizes V8 4575232B / V9 2781184B / V10 2744320B，~39.2/40.0% less。Linux V8 903.123/929.343/946.475 actions/s, V9 732.871/731.206/767.030, V10 701.387/733.616/733.782；Windows V8 406.126/435.578/433.447, V9 378.037/374.678/378.257, V10 372.943/367.288/372.424. FULL rollback per-action sync bottleneck, not comparable production WAL/NORMAL. No million independent writer/power loss cert.

72f7eb6f/f4c1c6ac/a1876afb `storage/group_commit.py` explicit operator 1..256 Submit/Cancel commands, token repr hidden, identifier/int bounds, outer _HybridWriteStore.action_group BEGIN IMMEDIATE, internal nested writes same txn, poison on nested error, no receipts escape until commit, original RunManager idempotency+hash+order, normal rejected receipts durable. auth/conflicting retry/exception rollback entire group and invalidate handle; close/recover/retry IDs, no arbitrary callbacks/mutable state API. Checkpoint separately committed. FULL/DELETE unchanged, no automated HTTP coalescing; action-count cap not hard fill/memory cap. Tests exact retry after standalone seal, auth/conflict rollback, real child os._exit before commit vs after successful commit, explicit stale lock removal only after exit. Not physical power failure. Initial mypy tuple inference and Ruff E501 fixed. [46728749222](https://github.com/111ignore6/marketworld/actions/runs/46728749222) group profiler 4k actions/sample, 3 alternating group-size order repeats, size1/8/32/128/256 same V10 seed, exact recovery state+head, p50/p95 group ack, unchanged durability. At first doc write quality46728749275 pytest in_progress; check actual logs before claiming pass. Keep V8 production authority; no main merge/real data deletion. Next inspect throughput/latency Pareto, consider adaptive batching/codec selection and lifecycle; don't make arbitrary new dependency.


### Group commit 验收更新

a1876afb [46728749222](https://github.com/111ignore6/marketworld/actions/runs/46728749222) Linux142933936076 Windows142933935316 success 各389 passed/15 skip/1warning；默认46728749275 383 passed/21 skip/1 warning。真实os._exit before/after commit tests passed、恢复后原ID幂等；非断电测试。V10同seed FULL/DELETE，4k actions/sample 三轮交替组大小，1/8/32/128/256组 Linux median actions/s 986.968/2869.210/4205.016/5121.807/5391.070，median p95 group ack ms 1.263/3.159/8.020/25.992/48.785；Windows944.478/3712.211/6538.997/8773.130/9131.088，1.251/2.431/5.960/15.593/32.048ms。相同fingerprint/head；256相对1 +5.46x/9.67x，128接近最大且较短ack，32适合低延迟。不是独立到达请求排队延迟、百万规模或HTTP吞吐。后续持续规模、多周期、真实异质工作负载与有界自适应组提交；V8仍默认，无main merge。


## 2026-12-02 StorageLab foundation

016d8d6d/5eddf1a3/dcb3c062 real same-source storage_lab.py SQLite/PG16/MySQL8.4/DuckDB, 10k/100k action CI matrix, group128, six raw typed tables binary mapping mixed T/B, original primary/unique indexes, no FK/head trigger on import; exact reconnect/row/count/point/agg checks, separate native V8/V10 generation/build/recover. Strict configured SQLite WAL FULL, PG fsync/synchronous_commit/full_page_writes on, InnoDB flush1/binlog sync1 when enabled/doublewrite on; DuckDB separate analytical profile. Server size scopes differ, before/after container apparent disk+memory snapshot not peak; one fixed-order screening sample per scale. Optional storage-lab extra only; no mandatory DB server, Docker or compiler in release. Dedicated empty mwlab_* DBs only, no drop. Initial E501 and mypy list annotation fixed, check latest CI. Read docs/storage-lab.md. Next actual S0/S1, repeat/rotate and resource/crash gates, LMDB/redb/RocksDB optional, then online writer adapter and portable Windows packaging. No main merge/real data deletion.


## 2026-12-02 StorageLab S0/S1, LMDB and DuckDB vector import

dcb3c062 [46732580328](https://github.com/111ignore6/marketworld/actions/runs/46732580328) jobs142947694309(10k)/142947693873(100k) success both395 passed/15skip/1warning. 4 engines exact6tables/count/point/agg; native V10 exact state. 10k events/s SQLite58589.48 PG18133.93 MySQL13035.32 DuckDB437.02; 100k57534.23/13587.43/16658.51/375.90. 100k p95 group ms2.159/11.496/8.569/354.608; point total ms7.239/102.360/199.732/2970.896; agg ms22.363/10.084/52.680/2.657. V8/V10 native 32632832/13938688B (-57.29%), build4.980612/recover8.227211s. MySQL stats196608/1703936B unreliable, NEVER rank. 737ec431 adds actual MySQL DB dir apparent+allocated and before/after server snapshots to logs/artifacts; 46734378944 pending. bcdd7ee6 [46733762389](https://github.com/111ignore6/marketworld/actions/runs/46733762389) both395 passed; DuckDB parameter multi_values 10k13.376171s,100k144.306899s vs22.898040/266.046413 previous different runners, all exact. c83c7b2a same-source paired executemany/multi_values/column_vectors equal length typed UNNEST, compare 2 reverse-order reps 10k, [46734703105](https://github.com/111ignore6/marketworld/actions/runs/46734703105) pending. Default multi_values stays.

66edad14/b3755b54 KV SQLite/LMDB same typed native row encoding, unique primary + action/token indexes, atomic head fence+event/fill groups; V8 intentionally omits previous_hash, corrected use prior source event hash. exact6table/index/count/head/point/duplicate-key rollback. Optional lmdb, no default dependency. Linux [46734280540](https://github.com/111ignore6/marketworld/actions/runs/46734280540) job142953775555 success397 passed/15skip/1warning. 10k SQLite/LMDB events/s34304.56/26755.38, bytes5292032/8724480; 100k26211.12/37678.42, bytes52981760/87576576, p95 group ms14.383/4.033, point total ms13.766/6.600, full verify3.587407/2.430938s; LMDB +43.75% speed but +65.3% file, fixed-order one sample; different KV layout not comparable normalized imports. LMDB map128MiB not RAM, Linux allocated87572480 at100k. Windows mypy stat_result.st_blocks missing fixed 130d4ff7 using getattr default None, rerun46734828282 pending; default b3755b54 quality389 passed/23skip/1warning. Follow docs/storage-lab.md. No redb/RocksDB implemented yet, no live writer/production migration. Next repeat/rotate, actual memory/peak/concurrency, crash gates, embedded KV shortlist, then full online adapter. No main merge or real data deletion.


Follow-up actual c83c7b2a 46734703105 job142955274337 success398/15/1; DuckDB same-source10k two reverse-order repeats median executemany18.088172s/multi12.457735/vector12.287718, 1.452x/1.472x vs old, vector only1.36% shorter vs multi default (no change). 130d4ff7 46734828282 Ubuntu142955731087 success398/15/1; repeat100k SQLite KV31483.88/LMDB37187.94 events/s (+18.12%) same52.982/87.577MB; 10k36392.86/37170.11. Windows142955731770 pending. default46734827998 389 passed/24 skip/1warning. MySQL 10k actual directory 46734378944 job142954128141 after22548480B apparent/22556672B allocated vs initial4096; stats196608B not valid, excludes shared service data/logs. 100k service footprint pending. Read docs/storage-lab.md, continue from actual CI, repeat randomized order and resource measurements; no redb/RocksDB yet.


## 2026-12-02：吸收数据库算法优势，压缩策略专项

LMDB 130d4ff7 46734828282 Windows142955731770 success398/15/1，10k SQLiteKV/LMDB45242.26/58381.44 events/s，100k27041.80/50256.73 (+85.85%)，100k point15.152/9.044ms；Windows LMDB apparent134225920B both scales (128MiB map+lock), allocated unknown (null), not physical/RAM; Linux87.577MB100k. SQLite KV52.982MB. exact row/index/head/rollback both OS，fixed-order，not live writer. b20ddc95 sealed_range build_range/build_hot_range optional codec="auto", encode columns once, trial zstd/deflate/lz4, min combined compressed bytes tie prefer zstd->deflate->lz4, persisted actual existing codec no format change, requires optional deps, full typed roundtrip/digest. Not guaranteed physical or throughput benefit, extra encoding CPU. `benchmarks.block_policy_compare` 100k same V8 90% sealed V10 zstd256/1024/4096, lz4-1024, auto-1024, uniform random whole-history point probes + misses, rotated2 recovery/query repeats, exact state/raw, report codec distribution/build/file/recovery/point, separate catalog admission excluded lookup, warm cache. [46736256098](https://github.com/111ignore6/marketworld/actions/runs/46736256098) pending; no claimed savings until actual. Default/production V8 unchanged, no main merge/mandatory dependencies. Next inspect result, adapt byte-budget block selection and native kernels, consider Bloom only as trusted verified hint, don't bypass exact identity checks.


## 2026-12-02：压缩块实测、局部性批量点查、分块位运算

b20ddc95 [46736256098](https://github.com/111ignore6/marketworld/actions/runs/46736256098) Linux142960826005/Win142960825420 both397 passed/18skip/1warning。100k same-source per OS V10 90% prefix; zstd256/1024/4096/lz4-1024/auto-1024 Linux bytes14503936/13942784/13504512/15798272/13942784, build5.263/5.021/4.997/5.560/5.354s, recovery median8.989/8.820/8.790/9.026/8.818s, point median1.278/4.735/19.431/4.753/4.739s. Windows bytes14503936/13938688/13504512/15798272/13938688, recovery7.667/7.379/7.267/8.911/7.853s, point1.246/4.932/21.613/5.212/5.111s. All exact, auto all88 Zstd same bytes, don't default auto. 256 +~4% file vs1024, point3.70x/3.96x faster; 4096 ~3.1% smaller, >4x slower point. Keep Zstd1024 default, no universal optimum.

162bb1f6/8eb3d40d/04807ed0 EvidenceReader.actions(keys) requires admitted query_only snapshot, max512 keys/4096 UTF8 bytes per component/16MiB distinct returned row wire bytes (not RSS), sort unique keys by earliest sealed locator sequence hint, still original exact action incl all collision/hot duplicate checks, preserve original order/repeats/misses, cache unchanged. Forced collision/corrupt locator/limits regressions. Ruff import and mypy re-export initial fixes. [46737956921](https://github.com/111ignore6/marketworld/actions/runs/46737956921) Linux142966898655/Win142966899365 both400 passed/18skip/1warning, same V10 100k/544 random points+misses, 3 paired alternating, exact row: median Linux scalar3.69543262/batch.978639108s (3.776x), Win5.9967779/1.6178774s (3.707x), both decode456->109 (-76.1%). Explicit batch, not single-request speed/HTTP scheduling.

ea881ca7 bounded 32-int chunk pack/unpack using int.to_bytes/from_bytes, same bitstream, native unchanged; all widths0..65 and counts0/1/7/8/31/32/33/63/64/65/129 exact + padding/truncation. [46738309122](https://github.com/111ignore6/marketworld/actions/runs/46738309122) both401 passed/18skip/1warning, 16384 ints/7 alternating reps, native disabled, initial chunk-only Linux pack width1/2/4 .804/.719/.930x (regression), width8/16/32/64/65 1.247/1.993/3.458/6.552/6.989x, unpack1.625/2.691/4.538/7.879/8.167x; Win corresponding pack1.373/2.141/3.654/6.294/6.822, unpack1.644/2.786/4.217/7.442/8.054. c1b80cf4 uses scalar packing <8, direct bytes/list ==8, chunks wider pack + remaining decode. Initial micro only, not full restore. d0ed451d/9aa0fdd0 paired full `benchmarks.codec_fallback_compare` same-source100k V10 90% Zstd1024 legacy vs dispatched Python fallback, native bit+column disabled, 2 alternating repeats, exact state/file length, CI [46738802789](https://github.com/111ignore6/marketworld/actions/runs/46738802789) pending; initial E501 fixed. Read actual result before claiming overall speed. V8 production default unchanged; no new file format/mandatory dependency/main merge. Next verify native compatibility and full paired results, research patched integer/string codecs and adaptive budget based on real column distribution.


## 2026-12-02：本机接管基线与惰性整数列候选验收

用户指定的 Windows 项目目录已从 public 仓库克隆到 `work/storage-next`；本地起始状态与远端交接提交 `568d70d` 一致，PR #6 保持 open，未合并其他研究分支或 main。代码提交 `4544de7` 已提交到本地分支，未推送。

Windows/Python 3.12.0（i5-13500H、16 GiB）完成 Ruff、Mypy（85 个源文件）和完整 Pytest：406 passed、18 optional skips、1 Starlette/HTTPX 弃用警告。测试中的全局 FastAPI app 现在使用 `:memory:`，防止导入测试模块时创建仓库默认数据库。可选 Rust 内核、LMDB、DuckDB 未安装，所以对应测试跳过。

`column_selection_compare` 现提供独立 tracemalloc 峰值列分配；六类整数列保持全部四种 v1 tag 的字节一致，局部峰值分配下降 3.46x–7.87x。Windows 100k V10 配对构建/完整恢复为 3.858/5.412 秒旧路径、3.832/5.445 秒候选，文件均 13,934,592 B，完整状态一致；构建时间约快 0.67%，恢复约慢 0.61%。进程峰值工作集约 90.5 MB，含源库和多份对照库的采样工作区峰值约 88.4 MB。精确口径见 `docs/iteration-local-storage-validation-2026-12-02.md` 和 `docs/performance-baseline.md`。

V8 仍是权威存储，V9/V10 未升权威。本机后续阶段已实现隔离的外部 HMAC 锚定 V8 后缀同步和增量封存；100k actions / 16 轮增长负载中，锚定轮次为 6.782 s，完整路径为 45.135 s；计入建锚和最终完整审计后为 17.908 s。完整审计仍是发现旧前缀事后变更的机制。MMR 历史包含证明、密钥/令牌托管、硬中断、长历史规模和生产迁移认证仍未完成。最新代码/质量/性能边界见 `docs/iteration-incremental-evidence-2026-12-02.md`；本机 Ruff、Mypy、Pytest 最终结果更新为 416 passed、18 skipped、1 warning。不得把候选解释为生产兼容或提升 V8 权威。

See [Storage Next locator range and historical authentication results](docs/iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.


### CI resource policy (2026-12-02)

Keep ordinary code pushes to one quality workflow (standard Ubuntu/Windows runners,
lint, typing and tests; stale runs on the same ref are cancelled). Documentation-only
pushes do not run quality. All specialized workflows now require explicit
operator selection; they no longer start merely because storage code changes.
Use `workflow_dispatch` when registered on the default branch. Until main is
integrated, edit only the corresponding
`.github/benchmark-requests/<workflow-file-stem>.txt` on work/storage-next to
request that workflow with its existing push/default configuration. The isolated
`work/next-stage-observatory` branch has a narrow exception for only
`online-storage-workload-screen` and `online-storage-certification`; use their
separate marker files only when deliberately requesting those workflows. This
does not authorize changes to other workflow markers on that branch. A request is
a deliberate benchmark launch, not a file to update on every commit. Never store
keys or private data there. A marker change for a million-action workflow can
launch a million-action job; check its default before requesting it. Standard
hosted runners only; avoid paid larger runners or external services. Retain small
benchmark artifacts for seven days where configured and archive important verified
JSON summaries in docs before expiration. Batch related edits into one
non-destructive commit, and do not claim CI passed until logs confirm completion.
Do not rewrite branch history or merge main solely to enable manual dispatch.


### Storage version discipline (2026-12-02)

V10 is the active Storage Next product and optimization line. Do not open a
V11 development branch simply to improve performance. Keep existing format
compatibility when possible; treat packed/segmented locators, memory mapping,
compaction, authenticated recovery and optional native kernels as V10
implementation work. Require an explicit incompatible-format proposal,
migration/export and differential certification before changing the persistent
schema. The V10 CLI lifecycle and acceptance tests are in
`storage/v10_operator.py` and `tests/test_v10_operator.py`; see
`docs/storage-next.md` for exact operations and boundaries. V8 stays default
until verified independent scale and service integration gates pass. Focus on
measured engine-level performance and usable end-to-end operations, not
separate version proliferation.

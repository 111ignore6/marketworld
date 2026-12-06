> **Current operating policy (updated 2026-12-06; V14-layout source `ff9987e`, marker/workflow `540f20f`):** SQLite remains authoritative; V10 remains the normal CLI/HTTP route on `work/storage-next`, without release certification. The independent V14-layout full 100k screen [#47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234) passed the 80% file-family threshold in 40/40 lab pairs and 26/40 default pairs. This qualifies `lab-reservation-history-v1` for a controlled million finalist experiment with a default control. It does not promote the format or certify million-scale operation. The older V3 V14/V16 screen #18 and the three-case focused run remain separate SHA/schema evidence. Million certification still requires a successful complete screen with matching branch identity, all worker RSS fields, the workspace ceiling, and its independent marker. Keep candidates experimental; see the [next-stage baseline](NEXT_STAGE_BASELINE.md).

> **Historical operating snapshot (2026-12-04 14:12 UTC; superseded):** V8 is the compatibility
> and correctness reference; V10 is the normal CLI/HTTP backend on
> `work/storage-next`, with no release or migration certification. PR #6 remains
> Draft and is not merged to `main`. V14/V16 and dictionary/checkpoint-history
> layouts remain candidates. The repeated 100k weak-cell `lab-reservation-history-v1`
> run produces 18,550,784 B on each OS, reducing the full V8 family by 74.33%
> and default V14 by 38.36%; it still exceeds the 80% ceiling by about 4.10 MB.
> Candidate semantic evidence, complete candidate-chain validation and exact
> independent state recovery pass. The current default repeat
> [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576)
> passed on both platforms. The prior 100k full-screen aggregate
> fix remains unverified: [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705)
> is running and [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899)
> is queued. The previous million finalist run remains incomplete with 4/8
> matched-only reports and one long-ID workspace above 1 GB. Quality CI success
> does not satisfy storage certification. See the [current state audit](marketworld-state-audit-2026-12-04.md)
> and [focused attribution report](storage-attribution-focus-2026-12-04.md).
> Current-head full workload screen [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020)
> is queued behind earlier runs. The current repository head is `1e27b91`; it
> updates reports and the benchmark request only, while measured implementation
> code remains unchanged from `70a1fae`.
> Older dated decisions below are historical snapshots.

> Newly generated online certification reports include SQLite object-page
> attribution after independent recovery timing. Platforms without SQLite
> `dbstat` expose a null diagnostic instead of inferred sizes.

# Storage Next — 正式架构决策与交付契约

状态：**主开发路线，尚未生产发布认证**。截至 2026-12-06，`work/storage-next` 的正常 CLI/HTTP 路由为 V10；V8 是兼容、正确性和回归基线。V10 的开发分支默认不等于发布或迁移认证。PR #6 仍为 Draft，不合并 `main`。新的独立 V14-layout 完整 100k screen 允许 `lab-reservation-history-v1` 进入带 default 对照的百万 finalist 实验；仍须完成百万认证，且不得据此宣称正式格式晋级。V14/V16 与字典检查点仍是候选。本文历史段落保留原验收快照，当前状态以本节、[下一阶段基线](NEXT_STAGE_BASELINE.md)和[状态审计](marketworld-state-audit-2026-12-04.md)为准。

## 1. 产品目标

MarketWorld 面向完整 AI 系统的公平、可复现模拟市场评测；参赛架构不受限制，只统一外部协议、市场规则、权限、实验条件和证据。存储新架构服务于这一目标，不是独立数据库产品。优先压低长期磁盘增长、恢复成本和活跃交易延迟；保持单机可部署、Python 3.12 和 Windows 可用。不得通过丢失证据、改变市场语义、跳过验证或降低未声明的耐久性实现数字改善。

## 2. 目标架构和技术决策

| 层 | 正式方向 | 当前实现状态 |
|---|---|---|
| 事务与活跃状态 | SQLite 权威事务、幂等、身份、head fencing、运行目录 | V10 是 `work/storage-next` 正常 CLI/HTTP 路由；V8 保留为兼容、正确性与回归基线；发布认证未完成 |
| 不可变历史事件 | 有版本的分块列式编码，原始类型、顺序和哈希不变 | SN0 投影；SN1 六表完整逻辑档案 |
| 冷归档 | Zstd 为初始首选；完整独立恢复、证据清单和校验 | SN1 archive-next / restore-next 已实现；规模与兼容验收未完 |
| 分析 | 历史列式只读数据源；Parquet/Vortex 与自研块同源比较，DuckDB 候选 | 未接入 |
| 加速 | 原生 Rust/PyO3 位打包候选；根据真实热点扩展 | 可选 kernel 已提交，性能与跨平台认证待核对 |

Zstd 优先不是不可撤销的承诺；按数据和真实代价选择编码。LZ4/Deflate 保留对照；热路径不得同步执行昂贵的全历史压缩。内部 SHA-256 校验只能检测损坏，不等于外部签名。保留逐事件原有摘要；隔离候选现用 SHA-256 MMR 累计封存块摘要并以外部 HMAC 认证，尚无历史块包含证明。任何正式格式变更都必须版本化，不得暗中改变现有哈希规范。

## 3. 不变契约

- 原始市场决策、整数金额、价格时间优先、随机数、逻辑时钟、完整回执、成交顺序、幂等与权限不变。
- 持久化格式独立版本化；固定字段顺序、类型、NULL/空字符串/空 BLOB 的区别、字节序、编码标签、大小限制、哈希域、版本拒绝策略。冻结后新增版本而非重新解释历史文件。
- 完整归档须涵盖运行配置、参与者凭证摘要及初始资产、原始时间线、规范化成交、检查点与其锚点，以及必要的运行目录元数据；保留所有原始字段。派生索引可以重建，但须验证索引查询和幂等语义。
- 每次读取/恢复必须验证完整文件清单、块摘要、完整范围、原始哈希链、语义回放和最终状态；失败不发布半成品。凭证摘要及隐藏场景数据仅供可信操作者使用。
- 资源边界：行数上限和字节上限共同约束块；在构造前限制输入预算，检测单记录超限，避免无界分配；测量真实 RSS、WAL、临时文件及峰值磁盘，不能仅凭压缩文件体积声称资源达标。
- 保持旧 V8 归档恢复与迁移能力；源数据默认保留。任何回收沿用现有双份验证及显式确认，不自动删除唯一证据。

## 4. 阶段与验收门槛

**SN0 已完成：** 同源行式/列式 × Deflate/Zstd/LZ4，三次轮换。代码 e2358fc，专用 CI 204 passed、1 warning；基础安装 200 passed、4 optional skips。10k/20k 动作列式 Zstd 事件投影分别 705,668/1,412,424 B；不是完整归档，更不是热库实测。普通性能回归 CI 46571687731 成功。见 [历史报告](iteration-storage-next-2026-12-01.md)。

**SN1 — 可交付完整归档（当前 P0）：** 先冻结独立 v1 schema（不能继续依赖 benchmark 常量），实现有预分配预算的分块构建器与严格读取限制；建立完整清单、索引范围及原始哈希保留；从新档案重建一个全新数据库，再通过原始记录、完整哈希链、RunManager 回放、账户/订单簿/随机流及回执等价验收。拒绝截断、乱序、重复块、未知版本、超限、损坏和覆盖目标。先完成此闭环，再允许新格式参与归档回收。

**SN2 — 规模与选型认证（P0）：** 同一数据、同机交替多次比较自研与 Parquet/Vortex（若兼容和依赖可行），分块大小、Zstd level/字典及其他编码；区分编码 CPU、压缩 CPU、解码、完整恢复、峰值 RSS、峰值磁盘和安装成本。覆盖 100k 与 1m actions、多标的、多参与者、高基数 ID、长逻辑时间、撤单/拒绝/事件密集负载及用户 Windows 机器。报告代码 SHA、实际环境、版本、重复次数、完整口径与失败。没有合格比较不得引入不可维护的原生依赖。

**SN3 — 热存储生产化（P0/P1）：** 建议先评估 SQLite 自身事务内的 sealed blob 与范围目录，避免数据库与外部文件双写。明确热尾部、封存前缀、提交点、幂等查询、统一流式回放、期望 head、检查点和迁移协议；封存、指针发布与热记录移除必须原子或有可证恢复协议。若改用外部文件，先定义 fsync、原子发布、引用提交和孤儿清理顺序。故障注入覆盖每个提交边界、截断、重复、磁盘满、进程中断、并发陈旧写入和重启；旧格式能独立读取。此为候选实现顺序，不是已经运行的事务协议。

**SN4 — 切换与交付：** 完整恢复/故障验证、性能与空间回归、Windows 兼容、迁移与回退文档通过后，才改变默认权威存储路径。此前 V8 保持可用。不自动合并 main。独立于存储的市场世界、信息环境和评估工作可并行推进，避免优化无休止阻塞可用 benchmark。

## 5. 挑战目标与测量规则

以 1m durable participant actions 为口径，500k fills 仅是 matched 合成负载的比例，不适用于所有市场。旧 V6 实测 369.64 MB 主数据库、601.49 s 检查点恢复；SN0 约 70.6 MB/1m 仅投影线性外推。目标：热存储 150–200 MB、单份完整冷归档 50–100 MB、完整验证恢复低于 60 s、持久化网关 5,000 actions/s 以上；均是挑战目标，非合格保证。若实测存在压缩下界或耐久性约束，报告原因、替代方案及可接受权衡。双副本、临时文件、索引、WAL、依赖与并发容量须分别核算。项目初始预算低于 1 GB、30 个模拟交易日约 1 小时仍为上层目标；不能用单纯撮合跑分证明达成。

## 6. 持续维护

每轮代码与受影响契约在同一交付中更新。README 给出可执行入口，AGENTS.md 给人类及本地 AI 当前分支、命令与禁止事项，architecture.md 区分现状和目标，roadmap.md 维护验收清单，本文件记录架构决策和当前阶段。每轮只需一份集中迭代交接报告，标注代码 SHA、实际测试、测量、未完成事项和下一项任务；旧报告保留历史口径，不反复复制整套计划。测试未运行/失败必须明确，禁止把计划当成果。

### SN1 当前实现与剩余门槛

完整六表逻辑档案已实现，固定规范见 [storage-next-format-v1.md](storage-next-format-v1.md)，迭代报告 [SN1](iteration-storage-next-sn1-2026-12-01.md)。当前可在新文件还原 V8 热库及归档目录记录；已经回收的历史实验内容仍在外部档案，不会被新格式自动收集。完整归档创建时对同一只读快照逐字段比对重建数据库；校验清单、完整流、逐块和检查点摘要、原始哈希链与 RunManager 恢复，不修改原始库。输入字节预算不是进程硬 RSS；restore 总逻辑字节上限不是实际磁盘上限。原有 ZIP 仍为默认回收格式；新增显式 .mwn 单实验回收候选，验收前不用于真实数据删除。SN1 尚需独立历史格式 fixture、状态指纹/故障注入和规模验收，不视为已全部通过。

### Native kernel decision

Keep Python as the reference and default. Optional Rust/PyO3 implements bounded v1 bit packing (including 65-bit zigzag deltas); explicit opt-in only. No new core dependency or wire format. A paired same-source benchmark includes Python/native conversion cost and records profiling hotspots separately. Promote only if byte equivalence, malformed input rejection, Windows/Linux, end-to-end performance and installed size justify it. Do not rewrite gateway or replay merely because Python is slower in microbenchmarks.

Native iteration status: code cee8b63, default quality 211 passed / 18 optional skips; Linux and Windows builds succeeded on preceding code but final native tests and paired performance are not yet certified. See docs/iteration-storage-next-native-2026-12-01.md.

Linux native paired result: byte-identical, only ~1% improvement in projection timings. Retain Python default and the optional reference-equivalent bit kernel. Next candidate moves whole column/block encoding/decoding and reduces repeated Python object traversal. Windows wheel compiled, existing RSS type check failed; platform guard submitted, acceptance pending. No change to production write path.

### Whole-block native candidate (kernel 0.2)

Rust now performs full column block encoding and decoding (plain, dictionary, FOR, zigzag delta, bit packing), preserving v1 selection and bytes. Python default stays unchanged; rust-bit isolates the original narrow kernel, rust selects ABI 2. Source stream batching avoids a duplicate scalar-budget scan; native entry validates independently. The native decoder reuses Python dictionary objects and bounds expanded scalar input before building tuples. Python and Rust now enforce the same 64 MiB expanded-input budget; when Rust rejects malformed columns, the Python reference parser supplies the public exception type and message. Windows Release extension differential tests pass locally; cross-platform CI remains pending. This does not add a new online transaction format.

Whole-block measured Linux baseline: bfdbd19, 1.67x projection export and 5.68x projection decode throughput; full archive/restore single samples improve much less. Keep Python default pending Windows/size/scale; prioritize complete restore stage profiling and fewer passes. See iteration-storage-next-block-2026-12-01.md.

### Restore pipeline stage accounting

The full archive reader verifies the compressed member in the same pass as decoding, before committing the disposable staging transaction. All table inserts are grouped in bounded batches; primary-key order, expected timeline heads, constraints and independent pre/post-recovery logical summaries remain mandatory. No unsafe bulk-load mode. Restore reports per-stage wall time; refuse existing SQLite sidecars. Native projection acceleration is not equivalent to end-to-end restore speed. Previous effba80 Linux/Windows native CI passed; Python remains default until scale and deployment gates.

Restoration measurement: on 5932faa Linux, a 10k-action single Rust full restore took 1.303 s, with 78.14% in combined integrity/recovery and 12.04% decode/insert/commit. Next work must separately profile integrity, hash chain, checkpoint and replay; cross-run timings are not a controlled old/new speedup. Previous effba80 Windows/Linux native acceptance passed. New Windows verification pending at report time.

### Recovery engine iteration

Detailed archive timings separate SQLite integrity/FK, chain hashing and other recovery. Reuse participant principals during deterministic replay; decode compact revision receipts directly without JSON roundtrip. Existing v4 semantic hash from historical writer 20590925 is accepted only on compact-byte mismatch and original canonical representation; no hash rewriting or schema change. New writers still use raw compact v4 (future incompatible hash specification must use a distinct version). Same-source pinned baseline recovery comparison runs fresh subprocesses and verifies complete exported states including journal. No unverified shortcut to replay.

Controlled recovery comparison 3ba255b vs 5bd11f4: 20k actions, same source, five alternating subprocess samples, 1.798→1.743 s median with full state fingerprint equality. Linux 10k single full Rust restore: 1.102s total, other recovery 0.746s (67.65%), hash 0.097s, integrity/FK 0.010s. Optimize checkpoint/replay/matching/accounting based on the separate profiler; historical real-writer fixture and long-cycle verification pending. No change to online authority or default kernel.

The actual historical writer fixture (20590925, 200 actions) migrated and restored with unchanged hashes and state fingerprint. Separate profiling identified generic deepcopy in ledger preflight/snapshots as a major hotspot. The new typed detached-copy path copies both mutable account maps and all immutable reservation fields, keeps all preflight settlement and balanced journal checks, and is subject to a new immediate-baseline paired comparison. No market rule changes.

### Prepared transaction delta

The exchange now prepares detached touched-account and reservation post-state plus validated journal entries, then commits the validated order-book preview and applies that private ledger plan under the exchange lock. No duplicate reserve/settle calculation or temporary compact journal encoding. Each plan is bound to its ledger owner and mutation epoch; stale and reused plans fail before commit. Market rules and journal IDs remain unchanged. This is a private in-memory transaction optimization, not a new durable commit protocol; unexpected allocation/internal failures still require fail-closed recovery and are not claimed to be fully rollback-safe. Pending controlled acceptance.

Prepared ledger candidate passed 230 default tests and controlled 20k-action replay comparison: 1.521→1.437 s median, full state equal; original compatibility and ordinary performance passed. Settlement calls halved. Long-cycle 46595274862: completed/success at report update; artifact not inspected. Next evaluate order-book frontier traversal and keep market functionality delivery alongside storage acceptance. No online authority switch or durable transaction change.

### Full archive scale certification harness

`python -m marketworld.benchmarks.archive_scale --workdir runtime/scale-100k --pairs 50000 --codec zstd` creates an exclusive synthetic workspace. Use 500000 matched pairs for 1m durable actions. No existing workspace is accepted, no files are deleted by the harness and no product state is migrated. Four fresh subprocesses measure generation, verified archive creation, standalone restore and independent comparison of canonical compact exported-state fingerprints (including the accounting journal digest). Archive/restore must verify and have identical six-table summaries, run summaries and actual sizes. Verification timing is separate from archive/restore.

Each stage records worker wall time, subprocess wall time, process peak RSS where available, sampled workspace logical file lengths and start/end/peak growth. Samples occur every 100ms and include staging files and SQLite sidecars inside the workspace; short-lived peaks may be missed, OS allocated blocks and external temp locations are excluded, and Windows RSS may be null. This is a lower bound, not a resource cap. Two-copy bytes is arithmetic, not an independently certified second copy. Generation includes existing profile tracing and is not a gateway throughput replacement. Final report retains all stages and evidence.

CI matrix: 100k matched, 100k multi, 20k resting, 20k cancel; 1m matched remains explicitly requested. The new harness does not certify checkpoint-heavy, realistic long-tick, high-participant or multi-run scenarios. SN1/SN2 gates remain open until actual results are inspected; no hot-storage authority switch or production evidence removal. The subsequent explicit per-run reclaim candidate is described below.


### SN1/SN2 terminal-run reclaim candidate

`archive-next --run-id ID --output FILE.mwn` copies exactly one completed/failed run into an isolated V8 snapshot, checks the source schema in the same read transaction, and reuses the full v1 verified encoder. No wire or SQLite schema change. The temporary snapshot increases staging space; optimize only after measuring it. Full database archives remain unchanged.

`reclaim-run --format next` uses the existing transaction and catalog protocol. It requires distinct non-hard-linked copies with identical SHA-256, a successful standalone .mwn restore, an isolated single-run archive with no external archive catalog rows, exact live schema and row/value-type equality under the live lock, unchanged archive file hashes and a terminal run. Preview is default. Apply requires the matching run ID; catalog insert and deletion commit together or roll back together. Physical page reclamation remains a separate optimize-db operation. Legacy ZIP remains the default; no format auto-detection, no archive deletion, no online writer changes. Offline trusted files and independent storage are operator prerequisites. Directory crash durability and million-action reclaim are not certified.

The new synthetic reclaim benchmark records before/after DB/WAL/SHM bytes, two archive copies, retained hot+cold bytes, six operation timings, and complete compact state fingerprint equality from a standalone backup restore. It retains all scratch outputs; boundary sizes are not peaks. Linux/Windows CI is configured, results not yet inspected. Do not apply the candidate to real runs before certification.

### SN3.0 — sealed ranges and transactional shadow prefix

Implementation candidate: `storage/sealed_range.py` and `storage/sealed_catalog.py`. A bounded range of one run carries first/last sequence, predecessor and head hashes, format version, codec, exact timeline and trade counts, uncompressed lengths, column-encoded compressed payloads and a domain-separated SHA-256 digest of all metadata and data. The V8 wire field definitions are reused unchanged. A source read transaction, row/count and byte budgets, contiguous sequences, predecessor checks, trade-index ordering, decoded type/row equality and digest checks are required. The block digest is not a replacement for the original semantic hash chain or external authenticity. A single oversized range fails closed; adaptive split and giant single-action handling remain future work.

The scratch SQLite catalog publishes blocks and advances its prefix head in one transaction; failed inserts/head updates roll back. Gaps, overlaps, duplicate ranges, stale anchors and changed source metadata are rejected. Complete shadow build verifies all blocks against the same source snapshot, then atomically publishes a new file without overwrite. No cross-file commit or directory crash-durability guarantee is claimed. All authoritative V8 rows remain. No V9 migration or extension of the live schema; older binaries and full .mwn archives remain unchanged.

The synthetic seal_profile reports physical SQLite logical file lengths (including catalog/metadata), optional source timeline/trade and unique-index pages from dbstat, and verified build time. This is a projection, not live savings; it excludes future idempotency lookup indexes and remaining V8 tables. The configured Windows/Linux CI runs full quality checks and 10k multi/cancel action projections; new results not yet confirmed.

**SN3.1 implementation gate:** design a single authoritative transaction with an explicit schema migration/version fence, hot tail and sealed prefix; move receipt lookup, timeline scans, registration order, normalized fills, checkpoint anchors and hash-chain verification behind a common evidence reader. Add exact persistent idempotency key -> sequence locator including rejected receipts, retained head and range coverage. Do not delete hot rows while any authoritative query still relies on them. Next build isolated V9 candidate and prove transactional append/seal, reader equivalence, restart and rollback under injected failures. Only after equivalence and actual retained-size comparison consider removing duplicated evidence. No production switching.

### SN3.1 — isolated V9 hybrid replacement and reversible reader

The implementation is deliberately fenced: production SQLiteStore remains schema 8. An offline V8 read snapshot is copied into an exclusive staging database, then one SQLite transaction creates sealed_prefix, sealed_blocks and sealed_actions, encodes a committed prefix using bounded range blocks, creates exact participant/action -> sequence locators, removes duplicate timeline rows and cascaded normalized trades **only in the copy**, preserves the run head, and sets user_version=9. Rollback covers DDL, locators, blocks, hot rows and version. After commit, offline VACUUM and typed source comparison plus SQLite FK/integrity checks must succeed before no-overwrite publication. VACUUM may temporarily require another DB-sized file. Source V8 remains intact. Current V8 constructor rejects future versions before changing persistent journal settings and closes on failure.

EvidenceReader reads raw typed timeline ranges, normalized trades, sequence anchors, exact action evidence (including rejected actions) and registration IDs across the prefix/tail boundary in a caller-owned snapshot. The locator is an exact persistent key, not a probabilistic membership test. It is not yet wired into RunManager, hash verification or gateway receipts; point reads validate the selected blocks, not the entire history. The offline rehydrate_hybrid bridge rebuilds original V8 rows with original head triggers, removes only the candidate-specific tables, validates normal V8 semantic recovery and pre/post recovery table summaries before publishing a new DB. The benchmark separately checks all six table digests and full compact exported state including journal digest against original V8. No direct V9 semantic replay or online append/seal is certified.

Run hybrid_profile with a new synthetic workspace and optional --seal-percent (default 90), --block-rows and codec. Actual compacted candidate file size includes exact action locator overhead, but excludes staging/source/verification copies; one-process RSS is not a per-stage peak. Linux/Windows CI configured for 10k multi/cancel, tests cover mixed reads, rejected receipts, retained checkpoint rows, version fence, injected rollback and corrupt-block no-publication. Full project execution not yet confirmed. A separate local simplified SQLite smoke passed backup from read snapshot, transactional DDL/version rollback, cascaded deletes, head retention, VACUUM, reinsertion and integrity check; this is not a project test.

Next SN3.2: extract a semantic evidence adapter for the V8 recovery engine and route all receipt/timeline/registration/trade/anchor verification through it; certify direct V9 recovery without rehydration. Design bounded incremental sealing and concurrent writer fencing before supporting live V9 writes. Keep old V8 authoritative, no production migration or deletion.

### Continuous storage research and read-path performance

Added `benchmarks/entropy_profile.py`: bounded read-only V8 event samples, empirical categorical and first-order conditional entropy, all-integer delta entropy, scalar-byte entropy, cardinality/singletons and actual independent scalar versus adaptive-column codec lengths. No raw values emitted. Use as a hypothesis generator for cross-field/reference coding and compact indexes, not an information-theoretic file-size bound; empirical entropy may severely underestimate unseen/high-cardinality data and excludes dictionary/index/container costs. No wire/schema change or codec promotion. Compare new algorithms using complete evidence, measured retained bytes, memory and end-to-end timings.

The isolated EvidenceReader now has a single verified decoded block cache, retained only when raw bytes <=2 MiB and total rows <=4096; this is an input-size limit, not RSS. Cache hit requires equality of all block metadata and payload bytes, not just a digest. Historical point reads select the containing range, reject overlap/missing/invalid boundary and index directly into decoded rows. A call-count test requires one decode for three same-block point lookups and fresh validation on changed payload. No measured latency/throughput gain yet; candidate only. The reference scenario runner provides additional multi-tick, fee, cancellation, event and valuation workload for future whole-product storage/performance comparisons.

### Single-pass hybrid evidence traversal

`EvidenceReader.events(first,last)` merges typed timeline rows with normalized fills. Each sealed range is decoded once, then validated for ordered contiguous sequence, adjacent anchors, prefix/committed heads and trade-index coverage. Hot suffix merges two ordered raw cursors. It yields one event plus associated fills and requires complete iterator consumption for full range checks. The offline V9-to-V8 reconstruction now inserts timeline rows before corresponding trade rows with combined 1024-row/8 MiB conservative batching (one exceptional oversized action is streamed directly without an extra batch copy). This is not an RSS cap; the reader may retain one large action's fills. All original triggers, verification and transaction rollback remain. No change to V8 authority, wire format or production gateway.

`benchmarks/hybrid_read_compare.py` alternates separate and merged scans with fresh readers on the same read-only V9 snapshot, compares typed stream digests and row counts, and reports decode counts and time (including identical digest computation). A four-block regression expects 8 versus 4 decode calls; full CI measurement pending. Existing hybrid workflow includes same-source 10k multi/cancel comparisons on Linux/Windows. Do not infer 2x wall-clock speed, direct V9 replay or new storage-size reduction from the decode-count expectation. Continue compact action-index research and exact semantic adapter next.

### SN3.2 direct semantic recovery and compact locator research

`storage/hybrid_recovery.py` uses an internal read-only SQLiteStore adapter with a consistent read snapshot, query_only and explicit schema fence. Original hash versions 1–4 and legacy compact-v4 compatibility are shared through SQLiteStore._matches_event_hash; no hash semantics changed. Raw event/fill iteration, point anchors, historical receipts, registration order, normalized journal reconstruction and retained checkpoints feed the original RunManager. Validate exact locator counts/mappings, hot/sealed identity collisions, full chain and original semantic replay; return run state fingerprints without materializing V8. Do not pass this private adapter to a writable API. Normal SQLiteStore remains V8. V8 rehydration remains available for independent restoration. V9 direct recovery differential tests and actual 10k same-source Windows/Linux benchmarks passed; direct V9 is slower than normal V8 recovery in this workload despite removing intermediate DB need.

`storage/compact_locator.py` builds an exclusive copy of V9, verifies direct recovery, atomically replaces text locator with V10 layout `sealed_action_fingerprints(run_id, fingerprint, sequence)`, vacuums, verifies exact direct recovery state again, publishes without overwrite. Eight-byte domain-separated BLAKE2b fingerprint of length-delimited UTF-8 participant/action key is only a search accelerator. All point hits verify full original IDs; collided buckets retain every sequence, check original fingerprint and key uniqueness; full direct verification checks every original mapping/cardinality and hot/sealed duplicates. The original V10 experiment used a 4,096-candidate bound; current V13/V14 online readers enforce a stricter 64-candidate budget. Tests force total collisions to verify exact hits/misses and reconstruct six original V8 tables. Existing V9 schema/layout and v1 event blocks remain unchanged. V10 is explicit incompatible research variant; no default promotion. Fingerprint collisions are not mistaken for identity, but this is not an external authenticity guarantee.

Measured 10k short/long synthetic workloads a586752 CI 46612329120: V10 1,388,544/2,293,760 B vs V9 1,515,520/3,485,696 B. Long locator page cost 1,482,752 -> 294,912 B, but point lookups initially slower; direct V9 recovery also slower than V8. Detailed timings in performance-baseline.md. ff4e14f reuses verified original point row rather than looking up twice; regression and paired rerun required. Keep text mode and Python default; next optimize indexed block range lookup and repeated replay passes, plus independent incremental seal/append transaction protocol. No live V9/V10 writing, real data deletion or automatic version migration.

Scale/reclaim backlog acceptance now read: 100k matched/multi .mwn ~6.995/7.041 MB, exact full state, 13.43/14.99s independent restore; 10k explicit per-run reclaim Linux two-copy retained total 1.499960 MB; previous dual-platform reclaim workflow success. Million-action current-format and peak target-machine certification remain open.

### Million-action single-source gate and batched locator verification

e8a51855 adds million_certification with one deterministic 4-instrument source, 1m durable actions/500k fills, full cold archive and independent restore, V9/V10 90% prefix variants and direct replay against live fingerprint. Stage processes independent; disk sampled, stage RSS reported, no duplicated source generation. Quality/performance gates distinct. Initial run 46614923134 in scale phase after quality passed; no result available yet. Retain all synthetic copies in fresh lab, no production data changed. See performance-baseline.md.

f319695 batches exact sealed/hot locator validation up to 128 original keys. Text mode matches full key and sequence via indexed join. Fingerprint mode matches fingerprint and sequence; hot candidate collisions still checked against original raw identities, complete collision bucket uniqueness check and total cardinality remain. No new file format, index, dependency or loss of original proof. Local isolated SQLite microbenchmark 100k keys scalar .223306 s vs batch .086017 s median; full project correctness and end-to-end latency pending. Pinned million test does not include this subsequent optimization. Continue separately benchmark batched verifier and memory/temporary disk.

### Verified registration reuse

During direct hybrid verification collect only ordered participant-registration sequence/ID pairs, up to 4096 for the current run. Publish the cache only after complete chain, locator and collision checks succeed; clear before new verification, fall back to full original scan on overflow. Read-only snapshot ensures no intervening evidence mutation. Journal reconstruction can avoid one registration-only traversal of the sealed history, without bypassing semantic checkpoint-prefix validation or trade reconstruction. No format/index/dependency change. Existing V8 writer unchanged. Batched locator verification f319695 now passed cross-platform CI; actual recovery comparison remains slower than V8, so no promotion.

### Million-scale result and direct construction

e8a51855 completed first one-million-action certification; actual cold 71.276 MB, V9 147.444 MB, V10 132.981 MB from V8 331.878 MB, exact evidence/state, but direct recovery 129/137s and gateway 4091/s miss targets. Peak measured lab workspace 1.484 GB during V9 build. Full report in performance-baseline.md.

`storage/hybrid_direct.py` is an explicit single-run offline construction candidate: fresh canonical schema, consistent read-only V8 source, typed metadata copy (including archived-run catalog), sealed blocks and exact locator written directly, prefix anchor and original trigger for hot suffix, no clone/delete/VACUUM. Candidate transaction rollback, six-table field/type evidence validation, FK/integrity and exclusive publication; multiple source runs rejected rather than silently dropped. Existing clone builder remains available. No V9 writer or online compaction yet. Raw verifier now merges event/fills in one scan, maintaining exact typed comparisons and locator equality. New benchmark `python -m marketworld.benchmarks.direct_build_compare --workdir runtime/direct-build --pairs 50000` uses same source, fresh processes, reports additional sampled workspace peak relative to each stage's initial retained files; 100k cross-platform CI pending. Private fresh .mwn restore uses DELETE journal + FULL synchronous to avoid large WAL accumulation in staging, retains same rollback and all semantic/evidence verification; normal SQLiteStore WAL unchanged.

### Direct V9/V10 and exact journal digest

100k cross-platform direct build comparison completed (46634399136, 335 passed): additional sampled disk ~73.7 MB ->15.5 MB, ~79% reduction; final direct file ~6% larger than vacuumed clone; exact state matches. See performance-baseline.md.

085b8fe extends single-run direct constructor with explicit compact=True, creates fingerprint locator directly rather than generating and converting V9. The raw verifier checks original event/fill bytes and types, all non-event metadata, exact fingerprint+sequence mapping for every original identity in bounded batches, count and collision uniqueness. Complete original identity stays in block. Tests force collisions. Direct candidate still offline; existing V8 and legacy clone/conversion paths remain available. No auto-promotion.

e038494 hashes canonical journal v1 JSON per entry with native encoder and updates the digest during validated externalized reconstruction, eliminating a separate journal traversal. Exact old byte contract including Unicode/escaping tested, no schema/hash format change. Local dictionary microbenchmark ~3.13x hashing-only speed; actual recovery gains pending. Second pinned million run 46636191125 uses direct V9/V10, journal optimization, private DELETE/FULL restore; preserve every original state gate and report both total and additional sampled disk, do not reinterpret target.

### Indexed historical range admission

5477ca83 adds a metadata-only contiguous block catalog admission for query-only stable snapshots. Check every block's first/last sequence, preceding anchor and final sealed prefix head, including unexpected extra blocks; only then use the primary-key predecessor seek and bounded first_sequence range instead of the general overlap scan. All accessed compressed bytes still undergo original block decode/digest validation. The internal read-only semantic adapter admits only after complete chain/locator verification and reuses one bounded EvidenceReader for one run; clears it at the next verification. General EvidenceReader remains conservative by default. No new index, schema or writing authority. New exact point/range equivalence and overlapping-catalog rejection tests submitted, CI and performance measurements pending.

### Incremental prefix extension on an offline candidate

`storage/hybrid_incremental.extend_sealed_prefix` is an explicit single-run V9/V10 offline mutation operation with the same committed V8 source snapshot (no source advancement). Reject same file, unsupported schema, wrong head, incompatible metadata, non-advancing range or non-DELETE journal candidate. FULL sync and BEGIN IMMEDIATE; source is read-only and metadata checked exactly. Verify old range catalog (coverage/anchors), build only delta blocks from V8; compare corresponding existing hot timeline/trades including storage classes before deleting candidate rows. First delta's predecessor is the existing sealed anchor, not a hot row. Insert exact text/fingerprint locators, remove only new sealed hot rows and cascading fills, update prefix and verify whole history against source before commit. Shared _verify supports caller transaction, validates complete range catalog, source head and no duplicate hot prefix. Rollback on any failure; old blocks retained. No clone or VACUUM, freed pages are reusable but physical file may grow. Single writer on operator-owned trusted offline file; no live append, changing source synchronization, delta-only verification or crash/power-loss certification. Existing V8 authority unchanged. 100k comparison command and CI in performance-baseline.md.

### Scale regression fix and committed suffix synchronization

Second million run 46636191125 exact correctness passed but V10 build 1041s and recovery 1234s revealed unfenced SQLite batch JOIN scanning whole run locator repeatedly. 1bd46ec7 fixes join order with CROSS JOIN; no new index/format or probabilistic shortcut. Both 900k fresh locator scale CI pass (514x/580x synthetic query substep), third pinned full million 46703524748 in progress. V10 not yet production-promoted. See performance-baseline.md.

`storage/hybrid_sync.sync_hybrid_suffix(source_path, candidate_path, run_id)` extends the offline candidate to a newer committed authoritative V8 snapshot, using read-only source and FULL/DELETE candidate transaction. Requires single source/candidate run, unchanged config/creation/participant/archive catalog, existing sealed prefix and source ancestry at prior committed head. Inserts only new timeline/fills with original anchor trigger; retained historical checkpoints must match, source retention can prune old snapshots and add newer ones. Refresh source run status/tick/updated time and retained checkpoint set. Before commit, compare complete raw history, locator, catalog, head, integrity/FK and every metadata field/type to the same source snapshot; rollback on divergence. Existing blocks remain byte-identical. Same-head call is idempotent on unchanged inputs. Tests exercise fully sealed old head, new fills, checkpoint retention, repeated sync, subsequent extension, exact direct recovery and divergent history rollback; default 366 passed at 2f876b2b. This is committed-source replication, not independent online write authority, live service, delta-only verification, untrusted-source certification or power-loss test.

Incremental sealing now supports block-local reclaim (reuse_pages=True default) inside the existing atomic transaction, so subsequent blocks can reuse pages freed by earlier verified hot ranges; reuse_pages=False delays deletion as comparison baseline. Still verify every raw row and metadata before commit, no full VACUUM. Physical size impact pending paired 100k CI 46703789613; file size can still grow. Never infer logical free-page bytes equal immediate disk savings.

### Independent experimental hybrid append authority

`storage/hybrid_writer.open_hybrid_manager(path)` is a context-managed operator-only single-existing-run candidate session. Recover using the original RunManager in one query-only snapshot, clear snapshot caches on transaction exit, then reuse canonical SQLiteStore append/receipt/checkpoint logic. The committed head is read from runs and checked against the latest hot row or sealed prefix anchor, so fully sealed history can be followed by fresh writes. Storage idempotency probe is now overridable; writer repeats exact cross-tier identity lookup inside BEGIN IMMEDIATE even when the gateway already checked it (hot UNIQUE alone cannot enforce sealed uniqueness). Existing V8 fast path stays unchanged. Private fill feed projects sealed and hot fills with the original cursor bounds. DELETE journal/FULL sync deliberately conservative, no writer throughput promotion. Existing run only; create V8 seed and build candidate explicitly. The current `operator_lock` uses OS-backed `flock`/`msvcrt.locking` on stable per-user temporary lock files; process exit releases ownership, but the coordination files intentionally remain. These locks exclude cooperating V10/Hybrid writers, not raw SQLite, replica sync, incremental sealing or other tools that bypass the lock protocol. Do not unlink or replace a lock file while any process may hold it open. No untrusted-file or power-loss certification.

`seal_hybrid_hot(path, run_id, through_sequence=..., block_rows=..., codec=...)` independently seals candidate hot history without original source: separate offline session, full semantic recovery, BEGIN IMMEDIATE, original full chain/locator verification, encode next hot block anchored to sealed prefix with bounded byte/row checks and exact codec roundtrip, add locators, delete only certified rows, update prefix, final full chain/locator/integrity/FK and unchanged head verification before commit. Reuse released pages block-by-block. Any exception rolls back. No VACUUM or copy; no concurrent in-session sealing or delta-only validation. Test moves original source aside, writes/cancels/polls/checkpoints/restarts, seals and repeats, rehydrates; separate injected fault after hot deletion verifies rollback. 375 default tests passed. Experimental API not production default.

Third million 46703524748 successful: V10 build33.31s, recovery47.10s, retained139.293MB, V9 recover47.43s, V8 recover31.98s; prior severe query regression absent. Per-block reclaim 100k confirmed ~17.7%/16.2% smaller than delayed reclaim final file; see performance-baseline.md. Independent cycles profiler 46721434711 pending. Next verify crash/process termination, independent writer scale, bounded verification, production-safe compaction and operator API before promotion.

### Explicit atomic group commit

`storage/group_commit.py` exposes `open_group_writer(path, run_id)`, `Submit`, `Cancel` and bounded GroupWriter.commit(commands). Only 1..256 ordered commands, bounded identifier lengths and integer storage bounds; no callback or speculative RunManager reference in the public API. One outer BEGIN IMMEDIATE with nested internal action writes sharing the transaction. Execute through the existing RunManager and exact cross-tier identity path, preserve hash/event order, ordinary rejected actions and idempotent retries. Return immutable tuple of receipts only after outer commit succeeds. Auth/identity conflict/exception aborts whole group, any nested persistence exception poisons the transaction; handle invalidated after failed/uncertain commit because memory may already reflect speculative actions. Close then recover prior durable head before retrying with the same action IDs. Group checkpoint is a separate atomic operation. FULL/DELETE stays unchanged; no automatic combining of independent client requests or HTTP API change, no time-based scheduler; maximum action count is not a hard bound on fills per action or total process memory. Operator lock restrictions still apply. Tests explicitly exit subprocess before commit and after successful commit (not a physical power-loss simulation); recover stale lock only when child has exited. No production promotion. Paired group size throughput/ack latency in performance-baseline.md.


Group commit cross-platform acceptance 46728749222 completed, 389 passed each, real subprocess exit tests and exact recovered states passed. Paired 4k-action workload FULL/DELETE 1->256 groups ~5.46x/~9.67x throughput, 128-group near maximum with lower confirmation delay. See performance-baseline.md. No automatic group policy or production change.


### Optional per-block compression policy

b20ddc95 adds opt-in codec="auto" to build_range and build_hot_range: encode existing column layout once, compress each block's timeline/fills with Zstd, Deflate, LZ4, retain the smallest combined compressed payload, ties prefer that order. Both optional codec dependencies required; failure is explicit. Only concrete existing codec labels persisted, no schema or reader format changes. Keeps all exact typed round-trip and digest checks. Objective is minimum payload bytes among tested codecs at fixed block boundary, NOT guaranteed smaller physical SQLite file or faster execution. Additional compression CPU and bounded temporary buffers, no default change.

### Hashless chain-field encoding (experimental v2)

Range block version 2 and Storage Next archive format v2 omit the per-row `event_hash` bytes and encode whether the source row explicitly stored its redundant `previous_hash`. Readers reconstruct those values from the ordered exact event and trade fields, verify the block/run head, then continue the original full chain, state, and table-digest checks. Archive v1 and range block v1 remain the default. The v2 path is opt-in with `build_range(..., omit_chain_hashes=True)`, `build_hot_range(..., omit_chain_hashes=True)`, `build_hybrid_direct(..., omit_chain_hashes=True)`, or `archive_next(..., omit_chain_hashes=True)`; the million certification exposes the same flag for direct V10 candidates. Wire and threat details are in `storage-next-format-v2.md`.

Range block version 3 keeps the v2 hashless chain contract and adds opt-in
lossless binary encoding for 128-character lowercase or uppercase hex strings.
It stores each as 64 bytes and restores the original case; column maps encode
NULLs and uniform upper/lower case without a per-value tag. Mixed-case and
non-hex strings keep their exact UTF-8 representation. Version 3 uses its own
digest domain and is rejected unless chain hashes are omitted; archive formats
are unchanged. Offline construction and online/prepared sealing support
`compact_hex_identifiers=True`, and the V10 operator exposes
`--compact-hex-identifiers`. The optional range codec label `zstd-19` is also
available for high-compression tests; standard archive codec tags are unchanged.
V1/v2 readers and bytes remain unchanged. The format is experimental until the
long-ID million-action storage, recovery, resource, append and cross-platform gates pass. See
[`storage-next-format-v3.md`](storage-next-format-v3.md).

The one-million V10 `dbstat` breakdown and v2 results are recorded in `performance-baseline.md`. At 90% sealing, the million candidate fell from 139,259,904 B in the previous v1 baseline to 108,003,328 B in CI run [46955583058](https://github.com/111ignore6/marketworld/actions/runs/46955583058), with exact raw evidence/metadata and independent state recovery. At 100% sealing, hashless V10 reached 83,148,800 B in run [46956537718](https://github.com/111ignore6/marketworld/actions/runs/46956537718), 74.95% below V8 and still 16.8 MB over the 80% limit. The scale gate supports either sealed-prefix percentage; both layouts remain offline candidates.

### Run-ID-free single-run locator layout v11 (experimental)

The 90%-sealed million report attributes 33,030,144 B to the compact fingerprint locator; full sealing leaves the locator at 36,814,848 B. The V10 direct builder admits one active run, so an opt-in v11 candidate stores `(fingerprint,sequence)` in a compact `WITHOUT ROWID` table and exposes `run_id` through a view joined to the one `sealed_prefix` row. Exact raw identities, collision buckets, independent recovery and V8 rehydration remain verified. On a same-source 10k full-prefix comparison, v11 used 720,896 B versus 884,736 B for v10 (-18.5%); the query plan used primary-key seeks. A post-build `VACUUM` on a copy saved another 2.84% at 10k with exact recovery. The dual-platform million-action migration matrix [46997582132](https://github.com/111ignore6/marketworld/actions/runs/46997582132) passed: V11 occupied 63,373,312 B versus 331,911,168 B for the matched V8 file family (-80.91%) on both Windows and Linux, with exact independent recovery and an unchanged V10 source. Maximum stage RSS was 460,451,840 B on Linux and 417,435,648 B on Windows; sampled workspace peak was 581,173,377 B on both. This migration result does not establish million-action online-writer performance.

`python -m marketworld.benchmarks.block_policy_compare --workdir runtime/block-policy` compares 100k actions from same V8, 90% sealed, V10 variants Zstd256/1024/4096, LZ4-1024 and auto-1024. Exact raw builds, full semantic recovery, uniform random identity probes across whole history plus misses, rotated two recovery/lookup repetitions, report actual codec distribution, payload/file size, build/recovery/point timings. Catalog admission excluded from point timing, warm cache; build measured once per policy. Cross-platform [46736256098](https://github.com/111ignore6/marketworld/actions/runs/46736256098) launched, no measured benefit claimed yet. Current V8 production and fixed default codec unchanged.


### Locality-aware read batches and bit kernel dispatch

`EvidenceReader.actions(keys)` is a bounded explicit query-only snapshot API, not a mutation or request scheduler. Requires prior indexed range admission. Up to 512 original (participant_id, action_id) pairs, each component <=4096 UTF-8 bytes, <=16 MiB distinct result wire bytes. Sort unique keys by earliest sealed locator sequence (hint only), execute exact existing action lookup for each key, restore input order and duplicates. All original collision and hot/sealed duplicate validation remains. Cache still one bounded block; no new index/format. 100k dual-OS 544-point paired 3.78x/3.71x, decode456->109. See performance-baseline.md. Not a process RSS cap or per-request latency guarantee.

Bit fallback now dispatches by width: old scalar pack <8, direct bytes/list at8, bounded 32-value integer chunks wider pack and remaining decode, exact previous byte format incl partial padding; Rust unchanged. Initial all-width chunk-only paired tests passed, low width pack regression motivated dispatch. Full V10 same-source 100k build/recovery paired experiment pending. Auto codec and block-size tests complete; keep Zstd1024 policy baseline, prefer smaller blocks only when random point workloads justify size tradeoff. No schema migration.


### Python integer-column candidate: allocation measurement

Commit `4544de7` adds a separate tracemalloc measurement to the paired integer-column microbenchmark and preserves the four v1 tags and byte oracle. On six 4096-value distributions, peak traced Python allocations fell by 3.46x–7.87x; time improved 1.04x–1.64x locally. The cross-platform 100k V10 build/recovery comparison changed end-to-end time by less than 1.9% and retained identical file lengths and recovered state. Keep the candidate for reduced temporary allocation, with no overall storage-engine speedup claim. Full details and the Windows process/workspace measurements are in [the local report](iteration-local-storage-validation-2026-12-02.md). V8 remains authoritative.

### Externally anchored incremental evidence candidate

`storage/incremental_anchor.py` builds or checks a caller-held HMAC-SHA256 token only after full V8 evidence comparison and semantic recovery for isolated V9/V10/V11/V12 snapshots. It commits the sealed block digest sequence into an append-only MMR frontier/root and records both the sealed prefix head and source V8 head. Keep the key and token outside the candidate DB. `storage/hybrid_anchored.py` adds opt-in `sync_hybrid_suffix_anchored` and `extend_sealed_prefix_anchored` for isolated V9/V10/V11 files: verify new source hash-chain rows, compare new hot/sealed evidence and locators, sync current metadata/checkpoints, and commit before returning the replacement token. V11 writes the exact runless fingerprint rows and admits them through its single-run locator view. Retry with the prior token validates and adopts a committed but unacknowledged suffix. Incremental extension and suffix synchronization remain unsupported for read-only V12.

This is not a production trust upgrade. The MMR has no historical membership-proof API, key custody is not integrated, and routine incremental operations trust previously anchored block bytes; only `audit_incremental_anchor` detects later modification of that older prefix through a new complete comparison and recovery. The API reports `production_compatible=False`; retain V8 authority. On the local 100k/16-round growing source, incremental sync/seal took 6.782s vs 45.135s full verification; including initial anchor and final full audit took 17.908s (2.52x lower than the full-path rounds). Recovered states matched; final V10 files differed by 0.78% in length due to page reuse history. See [the anchored evidence report](iteration-incremental-evidence-2026-12-02.md) for exact timings, sampled resources, and test boundaries.

See [Storage Next locator range and historical authentication results](iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.

### V11 million-action storage reduction and recovery follow-up (2026-12-03)

The 1,000,000-action direct V11 candidate now meets the requested 80% file-size reduction: 65,024,000 B versus the matched V8 source at 331,878,400 B (-80.4%). This run used a full sealed prefix, hashless v2 blocks and one-run fingerprint rows without post-build VACUUM. Independent state recovery, archive table digests and exact source evidence passed; V11 remains an offline candidate. Full metrics and CI evidence are in [performance-baseline.md](performance-baseline.md).

The same certification exposed 90.03 s direct recovery before the verified-catalog fast path. The fast path removes only duplicate per-event hash recomputation after catalog verification and full decoding of an all-v2 sealed prefix; it continues validating block digests and reconstructed chains, all locators, and every hot event. The million-action rerun [46965034460](https://github.com/111ignore6/marketworld/actions/runs/46965034460) completed with exact state and evidence: direct V11 recovery improved to 79.24 s (-12.0%) and 262,553,600 B peak RSS, but remains about twice V8 recovery at 39.67 s and misses the 30 s target. The offline V11 storage target passes; recovery performance remains an open engineering gate.

An earlier direct-candidate VACUUM comparison saved another 1,642,496 B but pushed that experiment's retained-workspace sample to 1,019,958,007 B, above the 1 GB gate. The no-VACUUM direct V11 candidate also meets the 80% storage goal. The new migration certification uses a fresh staged workspace, includes VACUUM, and measured a 581,173,377 B workspace peak. Treat VACUUM as an explicit operation with workflow-specific peak-disk accounting; do not transfer the older multi-artifact workspace result to this migration process.

The V11 locator now also has an explicit `marketworld migrate-v11 --database <v10-source> --output <new-v11-file>` operator path. It retains the V10 file, rewrites only a staged copy, checks SQLite integrity and foreign keys, vacuums, and requires exact independent recovery before non-overwriting publication. Existing schema-10 external anchors must be reissued. Local 500-pair smoke and source-byte/failure-injection tests pass; hosted Windows/Linux tests passed in [46993967504](https://github.com/111ignore6/marketworld/actions/runs/46993967504) and the million-action matrix [46997582132](https://github.com/111ignore6/marketworld/actions/runs/46997582132). The Windows and Linux migration results matched at 63,373,312 B versus 331,911,168 B for the complete V8 file family (-80.91%); both independently recovered exact state and retained unchanged V10 sources. This migration result does not establish million-action online-writer performance.

The dual-platform million-action follow-up [47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063) created and fully audited fresh V11 and V12 external HMAC/MMR snapshot anchors against the matching V8 source in separate worker processes. Both audited 977 blocks; temporary key/token files were removed before artifact collection, and JSON reports contain no secret bytes. V11 incremental suffix synchronization and sealing now support its runless locator schema; local exact-recovery, token-retry and full-audit tests pass. The separate high-entropy long-ID million-action matrix completed but missed the storage gates; its measurements and the follow-up compact-hex range format are recorded below.

The packed-locator experiment now has a versioned **read-only** V12 migration and reader. It copies a verified V11 database, stores the complete sorted `(fingerprint,sequence)` locator in a BLOB with a SHA-256 digest, checks format and dimensions on admission, and requires full independent recovery before non-overwriting publication. V8 rehydration and exact collision lookup are covered, while V12 remains excluded from `WRITABLE_VERSIONS`. The HMAC/MMR API supports full snapshot audits for schemas 9–12; opt-in incremental synchronization and sealing support writable V9/V10/V11 candidates, with V11 runless-locator regressions. Callers retain the token and key outside the candidate. A fresh full audit is still required to detect changes to older anchored bytes. The million-action external snapshot-anchor audit passed on Windows/Linux in [47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063); V11/V12 incremental growth and V12 crash/rollback guarantees remain open. The binary format and trust contract are defined in [storage-next-format-v12.md](storage-next-format-v12.md). The latest dual-platform file-family gates show 63,369,216/63,385,600 B for V11 (80.90%) and 55,574,528/55,590,912 B for V12 (83.25%) against 331,911,168 B V8; exact state recovery, unchanged sources and <607 MB sampled workspace passed.

The continuing 80% target is measured against the complete file family of the same V8 source, with matching action data and FULL durability: each online-writable V10 and V11 candidate must be at most 20% of V8. The fully sealed V10 candidate is 74.95% smaller, but it was directly constructed from V8 rather than built through a million-action online writer. The V11/V12 numbers above come from offline migration, and V12 remains read-only. A long-ID million-action run exposed 73.16%/76.50%/77.82% reductions for V10/V11/V12; the V11/V12 recovery and external-anchor checks passed while the 80% storage gates failed. Range v3 now compactly encodes 128-character hex IDs, but it has only passed local small-scale exact-recovery checks. The redesigned online certification writes both candidates from the same deterministic bootstrap, executes actions in GroupWriter transactions of up to 256 with batch absence prefetch, seals in two independently audited phases with incremental vacuum between them, and generates the V8 reference afterward to keep temporary storage below the 1 GB gate. The reference now recovers through a read-only SQLite connection so source-file verification covers recovery itself. Million-action Windows/Linux results are pending. Certification covers short and high-entropy IDs, retained database/WAL bytes, peak workspace, and exact independent post-seal recovery. Do not lower durability or recovery requirements to cross the size threshold.

The transaction group writer reads the committed append head once, advances a transaction-local `(sequence, hash)` after each inserted event, and checks the authoritative SQLite head/tail again before commit. A five-repeat 10k-action FULL/DELETE comparison measured 11,044 vs 10,602 actions/s median (+4.2%); one separate diagnostic run reduced fused head reads from 10,080 to 120. All independently recovered states matched. Same-transaction out-of-band head tampering fails the commit fence and rolls back. Reproduce the head comparison with `python -m marketworld.benchmarks.group_head_reuse_compare --workdir runtime/group-head-reuse --pairs 5000 --repeats 5`.

The bounded writer stages ordered timeline rows and emits groups of up to 64 in one multi-row INSERT, then batches normalized fills in chunks of 512. Same-group receipt/idempotency lookups use the pending action overlay; SQLite's authoritative append-head fence remains immediately before commit. A 10k-action paired benchmark covers matched trades and a mixed workload with cancels, stale-revision rejects and two fill sizes. The latest two-platform repetition [46977389523](https://github.com/111ignore6/marketworld/actions/runs/46977389523) measured +4.6%/+6.2% Linux and +16.9%/+18.4% Windows throughput; group acknowledgment P95/P99 also fell in all four cases. Exact independent recovery matched. An earlier hosted run had substantial variance, so keep this experimental until controlled cycles, RSS and larger workloads confirm the gains. Unique expanded timeline INSERT shapes fell from 10,000 to 157 (max 64 rows per statement). Reproduce with `python -m marketworld.benchmarks.group_persistence_compare --workdir runtime/group-persistence --pairs 5000 --repeats 5` and add `--scenario mixed`. API throughput, per-action network latency and million-action online writing remain unmeasured.


### Fenced recovery and standalone sealing (2026-12-02)

d06778b coalesces pre-seal semantic recovery and the original chain/locator check into a single BEGIN IMMEDIATE transaction. RunManager._restore_from_store already verifies the complete original chain; the recovery phase sets query_only=ON inside the write-reserved transaction, preserving indexed reader admission and preventing accidental mutation. After recovery, the store clears its admitted reader, marker and registration caches and switches query_only off. The transaction then performs the existing block construction, locator insertion, hot-row reclamation and full post-seal chain, locator, FK, integrity, head and optional anchor checks before commit. This supersedes the earlier separate recovery snapshot followed by another original-chain check. Full semantic recovery and both pre/post full chain checks remain; the intended count is two rather than three. No delta-only independent verification, wire change, durability change, default V8 switch, or online multi-writer capability is claimed. Recovery holds the SQLite writer reservation for longer; competing raw SQLite writers cannot enter during the admission phase, but operational contention still needs measurement.

78538f7 adds V9/V10 regression for exactly two chain passes, transaction/read-only guards, competing SQLite writer rejection, unchanged state, exact external audit, and rejection rollback with lock cleanup. 67e7c48 adds same-source paired complete-seal comparison against a deliberately repeated chain check within the new transaction (not an exact reproduction of old two-snapshot locking). Each sample checks identical token and restored state, then performs full source audit outside timing. 9610388 wires Windows/Linux CI and JSON artifacts.

An isolated local SQLite 3.46.1 experiment confirmed that BEGIN IMMEDIATE followed by query_only=ON blocks mutation and a second writer; switching query_only=OFF retains the transaction, with both rollback and commit verified. This is a transaction primitive check, not a full repository test. GitHub DNS resolution in the development container failed; latest full project and performance CI results are not yet verified.

Reproduce in a new directory:

```powershell
python -m marketworld.benchmarks.seal_admission_compare --workdir runtime/seal-admission-local --pairs 8000 --repeats 3
```

Next: measure full independent writer cycles, recovery and seal phases; investigate checkpoint/journal restoration and bounded incremental authentication without weakening historical corruption detection. Explicitly account for the full audit cost and lock hold time.


### Persistent independent group-writer sealing (2026-12-02)

The experimental GroupWriter can now perform repeated commit/checkpoint/seal cycles without closing its private recovered manager. The offline and persistent routes share the same transactional sealed-range rewrite. A session starts with full recovery; every write group, checkpoint and seal checks the connection's initial data_version under BEGIN IMMEDIATE and checks the manager's durable head. Unexpected commits through other SQLite connections invalidate the handle even when the head is unchanged. This is a cooperative single-writer contract, not a defense against file replacement, raw file modification or a malicious owner. Do not expose the private manager or modify the candidate outside the session.

Seal runs complete pre/post chain and locator checks, FK/integrity checks and anchored frontier validation; the persistent route avoids reconstructing the already-live market and reopening the operator store, not full history verification. Checkpoints and sealing remain separately committed. A failed/uncertain operation invalidates the handle; close/recover before retrying. Returned anchor tokens are published separately with the existing compare-and-replace state store; database commit and token publication are NOT cross-file atomic. Retry with the prior token after unacknowledged publication remains supported. V8 authority, wire formats and FULL/DELETE durability unchanged.

```powershell
python -m marketworld.benchmarks.persistent_writer_compare --workdir runtime/persistent-local --pairs 1000 --cycles 8 --repeats 2
```

Paired same-initial-source V10 paths use group size 128, alternate arm order, record per-cycle open/write/checkpoint/seal/publication timings, database and free page bytes, verify final full recovery and append consistency, and remove only their isolated synthetic temporary copies. No physical byte/token equality is expected across independently timestamped runs. Explicit group-commit workflow includes this experiment. Regressions cover V9/V10 multi-cycle, retry before external publication, external commits without head change, late verification failure rollback/invalidation and restart. Existing group and offline seal subprocess exit tests remain; persistent-specific process exit and full CI not yet certified. The development container confirmed SQLite 3.46.1 data_version unchanged on own commits and changed on another connection's commit; GitHub DNS still prevented full checkout. No measured engine speedup is claimed. Next gate: cross-platform test/benchmark evidence, then fixed-delta independent verification and resource-bounded checkpoint recovery.


### Mutable-suffix preflight with mandatory complete commit gate (2026-12-02)

GroupWriter.seal(..., hot_preflight=True) is an explicit experimental option. The same session ownership guard and manager head check apply. Within BEGIN IMMEDIATE, verify the original mutable suffix from the sealed head, including exact event hashes, sequence and fill ordering, committed head and cross-tier identity conflicts. Reject hot timeline/trade rows outside the committed hot range before moving them. The existing exact typed compression round-trip then rewrites the requested ranges. The existing complete post-seal verification of ALL sealed/hot evidence, locators, collisions, catalog, foreign keys, SQLite integrity, unchanged head and optional external commitment remains mandatory inside that transaction. Nothing is committed or returned if it fails; invalidate the manager on error. No historical cache is used as a substitute for that commit gate. Older corrupt blocks may be discovered later in the transaction than in full-preflight mode, so rollback is required.

Default remains full pre/post verification. Offline seal is unchanged. No new wire format, persistence policy, authentication token, index or storage overhead. The candidate removes one duplicate whole-history chain pass, but still has linear complete-post-verification cost; it is NOT a fully sublinear independent authenticated storage engine. Hot collision probes can access older blocks. External mutation through other connections remains rejected by the cooperative session guard; raw file modification/replacement is unsupported. No production promotion.

Differential tests use identical pre-seal copies, compare exact tables, tokens, recovery and lost-publication retry across V9/V10; tests inject old/hot corruption within the transaction and require rollback and invalidation. The persistent writer benchmark adds an optional third arm (hot preflight), fixed initial history size, and per-cycle mutable rows plus startup measurement. Final restart and append consistency remain required. Specialized workflow runs 8 rounds with 500 pairs per round and a second fixed initial 8k-pair history with 2 rounds, both repeated twice. No large certification requested here. No latest full CI results available through the connector; clone still fails DNS. These are implemented candidates and test definitions, not measured engine speedups.

```powershell
python -m marketworld.benchmarks.persistent_writer_compare --workdir runtime/hot-growth --pairs 500 --cycles 8 --repeats 2 --include-hot
python -m marketworld.benchmarks.persistent_writer_compare --workdir runtime/hot-fixed --initial-pairs 8000 --pairs 500 --cycles 2 --repeats 2 --include-hot
```

Next: confirm both persistent-writer rounds' CI, capture exact end-to-end timings and resources, extend failure injection and then study authenticated bounded post-rewrite verification with periodic independent audits as a separate trust contract. Do not weaken the current default or label the hot preflight as a full audit.


### Packed immutable fingerprint locator candidate (2026-12-02)

A separate research format in `storage/packed_locator.py` targets historical V10 locator space. It does not replace the authoritative SQLite index or change V8/V9/V10 files. Sorted eight-byte fingerprints are partitioned by zero, one or two high-order bytes. The bucket directory stores uint32 row offsets; records store only the remaining fingerprint bytes and a fixed-width big-endian sequence chosen from the maximum sequence. The writer chooses the smallest representation from these three layouts, streams sorted input with at most 262,148 directory bytes plus the current record, and rejects invalid order, duplicate pairs, counts and bounds. A fixed versioned header identifies the layout. Admission checks length, directory monotonicity, sequence bounds and full record ordering; queries binary-search within a bucket and return all candidate sequences or reject an over-limit collision bucket. The default collision bound is 64; the comparison uses the current V10 bound of 4096. An immutable in-memory bytes buffer is currently required. No claim of mmap, zero-copy or bounded total RSS. The format permits several fingerprints sharing a sequence and cannot establish semantic uniqueness, original-ID matching or completeness by itself.

Isolated Python 3.13.5 / SQLite 3.46.1 measurements, NOT a project checkout: deterministic sorted random 64-bit fingerprints and deliberately collided rows, compared with a compacted SQLite WITHOUT ROWID table keyed by (fingerprint,sequence), excluding even the repeated V10 run_id. 2,000 existing-key and 1,000 random queries, seven alternating warm samples, exact full-row and lookup candidate equality. Bytes are decimal.

| Locator rows | Packed bytes | SQLite file bytes | Packed/SQL warm median ms | Pack seconds | Format admission seconds |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 91,050 | 172,032 | 9.065 / 13.253 | 0.0038 | 0.0045 |
| 100,000 | 1,001,050 | 1,687,552 | 13.092 / 14.373 | 0.0552 | 0.0435 |
| 1,000,000 | 9,262,170 | 17,068,032 | 9.505 / 18.665 | 0.7188 | 0.4729 |

Million-row encoded footprint 45.7% smaller than the isolated SQLite file; warm candidate query approximately 1.96x. SQLite table/file overhead and cache behavior differ. Sorting, source generation, reading disk, evidence decoding, cryptographic checks and original-ID confirmation are not included in the reported query timings. Construction used an in-memory sorted list/BytesIO in this probe, not measured streaming file I/O or peak RSS. Seven isolated pytest cases passed for format round-trip, widths, empty input, 300k rows, collisions and malformed input. No engine throughput or whole-database space claim. A sidecar used alongside SQLite actually adds disk bytes.

```powershell
python -m marketworld.benchmarks.packed_locator_compare --workdir runtime/packed-real --pairs 10000 --repeats 5
python -m marketworld.benchmarks.packed_locator_compare --workdir runtime/packed-million --synthetic-rows 1000000 --repeats 7
```

The checked-in benchmark compares the actual V10 index (or a synthetic table with the same key layout), streams sorted rows, verifies every pair and query candidate, measures file build and format admission, reports dbstat table pages when available, reports process peak RSS and removes its isolated temporary databases. It is not the exact implementation of the earlier isolated timing probe. A local Windows layout-only probe on a 10k-action V11 migration copy encoded 10,000 locator pairs into 91,050 B; replacing the SQL table with a single packed BLOB reduced that experimental copy from 700,416 B to 626,688 B (-10.53%). This first copy had no V12 reader and was not recoverable by V11; the versioned read-only V12 implementation is now being certified separately.

The dual-platform run [46998693336](https://github.com/111ignore6/marketworld/actions/runs/46998693336) measured a 1,000,000-row synthetic locator plus a 20,000-action real V10 market profile, with exact candidate comparison, process peak RSS and segmented-locator regressions. At one million rows, packed bytes were 9,262,170 B; the synthetic SQLite candidate database was 35,328,000 B on both platforms. Warm candidate query median was 11.605 ms vs SQLite 11.783 ms on Ubuntu and 7.272 ms vs 13.969 ms on Windows. The real 20,000-action profile instead measured packed lookups at 15.049 ms vs SQLite 7.380 ms on Ubuntu and 9.080 ms vs 5.922 ms on Windows. The result supports evaluating V12 for large sealed histories, with an adaptive size threshold; it does not measure a million-action market engine or authorize packed storage as the new source of truth. V10 SQL remains authoritative.

Before optional use in lookup routing, bind the index to run, format, verified sealed range and independent authenticated commitment; verify all original identities and completeness; reject omissions and malformed data; design crash-safe publication; and evaluate segment append/merge, actual RSS, page cache, random/negative lookups and write amplification. Keep SQLite authoritative until separate differential and fault certification. Do not use a compact fingerprint lookup as proof that an original action is absent. Independent incremental post-seal verification remains a separate P0 item and must not weaken current complete audit gates.


### Segmented packed locator and authenticated derived snapshots (2026-12-02)

749f2d8 introduces immutable contiguous sequence-range segments, with sequence offsets relative to each segment's first sequence. Equal append-batch levels merge via sorted streaming binary carry, leaving at most 32 live segments and at most 10m rows. A snapshot can contain empty-action ranges. It is copy-on-write in memory, not mmap; merging may hold the old segments plus newly encoded buffers. Number of live segments is O(log rounds); logical cumulative encoding is O(N log rounds) for equal-size batches versus O(N rounds) for rebuild-every-round. Unequal batch sizes and worst-case merge latency require separate measurement. Queries visit all live segments, with exact collision candidates in sequence order and one shared collision budget.

b1fe83b6 adds a dedicated SQLite FULL/DELETE sidecar. HMAC-SHA256 binds ordered segment SHA-256 digests, range, run identity and an external anchor token's digest. Caller retains a trusted exact tag and key outside the derived DB. A transaction CAS writes changed segments, deletes only obsolete derived segments and commits the manifest. Same-tag publication verifies stored bytes and supports retry. Read admission revalidates format, digest and tag; stale tags, omitted or damaged segments and wrong keys fail closed. Old tag comparison is not a cryptographic append proof, and a holder of the key can sign arbitrary data; publication is only for rows certified by the caller. Neither database nor token publication is cross-file atomic; a jointly rolled-back sidecar and external tag cannot be detected by this mechanism. Existing segment bytes are read on publication, and digests recomputed, so physical writes can be incremental while verification cost is still linear in index bytes. No automatic VACUUM.

43aa915 implements the optional open_verified_locator V10 path. It performs full recovery in the same pinned read transaction, checks external anchor identity/head/frontier, extends a previous packed snapshot if needed and compares ALL rows with the authoritative SQL locator. Lookups are sealed-only, use bounded collision candidates and check the actual original participant/action ID and fingerprint before returning a sequence. Caller can load/publish snapshots separately; core V10 lookups and schema remain unchanged. A missing key in the sealed index is not proof of absence from hot actions. No new production trust assumption. Initial range query may scan the old locator index; full admission is intentionally not sublinear.

Isolated container probe (Python 3.13.5, SQLite 3.46.1; manually recreated upstream packed-format implementation and new module prototypes, NOT a complete repository checkout): 64 fixed batches of 2,000 random fingerprint rows, 128,000 total. Full rebuild vs binary carry produced identical final sorted rows and 1,281,050 encoded bytes. Cumulative encoder output 40,611,200 vs 8,325,350 bytes (79.50% lower); elapsed 5.284 vs 1.257s (4.20x). One paired sample, includes format validation, excludes physical I/O and workload generation. Separate derived-sidecar probe across 64 publications: cumulative publication 0.216s, final/load 0.058s, post-commit final/peak DB length 1,294,336 bytes. No journal peak or physical IO claim. Ten isolated prototype tests passed, including ranges, collision bounds, CAS, wrong keys, tampered payload and missing segments. Checked-in variants include additional validation; latest integration CI not confirmed. The actual V10 admission test and new repeatable synthetic benchmark are requested through the existing packed-locator dual-platform workflow.

```powershell
python -m marketworld.benchmarks.segmented_locator_compare --workdir runtime/segmented-local --rounds 64 --batch 2000
```

Next: validate full integration and persistent crash boundaries, measure read amplification at non-power-of-two levels, memory/file-backed mapping, segment filters, and actual physical rewrite/journal costs. Then consider a standalone format with compact immutable segments as authority only after verified completeness, rollback/recovery and hot uniqueness tests. Do not delete existing V10 locators or promote V8 replacement yet.

### Writable in-database packed locator v13 (2026-12-03)

The read-only V12 packed locator showed enough component-level space savings to merit a writable path. V13 reuses the existing packed segment and binary-carry implementation inside the same SQLite database. The new `sealed_locator_segments` table stores contiguous sequence ranges, packed `(fingerprint,sequence)` data, and per-segment digests. During a seal, the writer appends the newly admitted range, replaces only segments consumed by equal-level binary-carry merges, and commits segment changes atomically with sealed event blocks, hot-row deletion, and prefix advancement. Recovery admits the complete bounded directory, verifies segment digests and coverage, checks each locator against original IDs, and retains the full event-chain audit. V12 remains read-only and previous V10/V11 layouts remain readable.

V13 is an opt-in research candidate, not a service default. The operator can build, inspect, verify, checkpoint, seal, and export it; the normal HTTP gateway still accepts only V10/V11. Small-scale direct-build, collision, online append/seal, anchored audit, and recovery tests pass. The online million-action matrix now compares V10, V11, and V13 for short and high-entropy IDs on Windows/Linux, requiring each file family to retain at most 20% of its matched V8 source. Reports include retained segment bytes, cumulative packed bytes encoded during sealing, peak RSS, workspace, and independent recovery. No million-scale V13 reduction or write-amplification claim is made until those hosted reports complete. See [storage-next-format-v13.md](storage-next-format-v13.md).


### File-backed packed lookup and blocked Bloom segment probes (2026-12-02)

e548beb shares the exact packed-format parser between the existing immutable bytes API and a separate read-only mmap context. The mapped reader checks a caller-held SHA-256 digest and complete format, does not allocate a full Python bytes copy, and closes the mapping on context exit. This is a **borrowed operator-owned immutable file** API: external writes or truncation are unsupported and unsafe even with ACCESS_READ; a digest check at open is not a defense against concurrent mutation. It is not connected to SQLite BLOB sidecars, compaction publication or the authoritative writer. Mapping does not imply low RSS, because admission reads every page.

A 64-bit blocked Bloom filter uses eight bits per locator row, four bit probes, and multiply-high bucket selection from the existing uniform fingerprint. Filters are rebuilt from all rows of each immutable admitted segment, never deserialized from untrusted storage. Segments below 128 rows remain unfiltered. Negative probes skip that segment; positives execute the original exact candidate lookup. Preserve the shared collision limit and original sequence ordering. a31d92b exposes optional `open_verified_locator(..., filtered=True)` only AFTER the existing full pinned SQL/anchor admission. Original participant/action identity confirmation remains unchanged, and defaults remain off. Filters add approximately one byte of RAM per row; they are not persisted or included in the authentication tag.

Actual isolated container probe, Python 3.13.5, manually recreated upstream segmented implementation (not full repo): 31 rounds of 4,000 random records, 124,000 rows, 5 live segments, packed payload 1,121,250 B, filters 124,000 B, build 0.148 s. Nine alternating warm samples of 3,000 queries per workload; all candidate lists equal. Existing-key plain/filtered medians 52.356/29.468 ms (1.78x); random-key 48.352/14.311 ms (3.38x); mixed 1,000 existing and 2,000 random 52.188/20.938 ms (2.49x). For 3,000 random queries, 511 of 15,000 possible segment probes remained (96.59% skipped). This is a fingerprint candidate microbenchmark excluding SQL, block decoding and original identity checks.

Separate digest+format admission of a 1,241,050-byte single packed file: Python tracemalloc peak bytes-backed 1,245,588 B, mapped 6,380 B; elapsed with tracing 0.654/0.656 s respectively. No admission speedup claim; mmap pages and OS page cache excluded from tracemalloc. Nine isolated pytest cases passed for filtered equivalence, collision bounds, empty/small/large maps, digest mismatch, malformed files, closed map access and immutable bytes contract. Full repository cloning still fails DNS. New integration tests include a 160-action V10 cancel workload that actually activates the Bloom filter, and the existing packed workflow explicitly requests a bounded synthetic comparison on both OSes.

```powershell
python -m marketworld.benchmarks.locator_acceleration_compare --workdir runtime/locator-accel --rounds 31 --batch 4000 --repeats 9
```

Next: benchmark physical compaction and publication IO, design generation-pinned mapped segment files with explicit lifetime and crash recovery, compare filter space/latency across levels, and profile verified end-to-end lookup before selecting defaults. Existing SQLite index is authoritative; these optional structures add resources when used alongside it. No production switch.


## V10 convergence and operator lifecycle (2026-12-02)

Development decision: V10 remains the primary Storage Next engineering line. Do
not create a V11 branch merely because recovery, storage or throughput targets
are unmet. Keep schema version 10 stable where possible. Packed/segmented
locators, Bloom, mmap, streaming compaction, authenticated checkpoints, and
optional Rust kernels are V10 research tracks, not a separate product. If a
future incompatible durable representation is justified by evidence, propose a
versioned migration with explicit conversion, rollback/export and same-source
certification; do not change the schema number or authority silently.

The `marketworld v10` command group wraps existing single-run operations. Stop
all other writers first, work on disposable copies until certification, and
use explicit paths (the normal MARKETWORLD_DATABASE_PATH is not selected).
Default codec deflate requires no optional codec installation; Zstd/LZ4 require
the storage-next extra. Source and V10 files are retained; output paths must
not exist. A failed post-construction semantic verification leaves the
published candidate available for diagnosis and the command exits nonzero.
Do not treat inspect as verification. Seal and checkpoint acquire the existing
cooperative writer lock and require schema 10 in the writer snapshot.
The CLI is for ordinary local operations, not an external-anchor publication
protocol; for anchored experiments continue using GroupWriter.seal with the
explicit token and key plus publish_anchor. No key or token is printed by these
commands. No automatic migration, deletion, HTTP backend switch or V8 change.

```powershell
# Replace the example run ID, paths and sequence with your own committed values.
marketworld v10 build --source runtime/source.db --output runtime/v10.db --run-id experiment-001 --through-sequence 1000 --codec zstd
marketworld v10 inspect --database runtime/v10.db
marketworld v10 verify --database runtime/v10.db
marketworld v10 checkpoint --database runtime/v10.db
# Use the checkpoint sequence returned by the previous command, if it advances the prefix.
marketworld v10 seal --database runtime/v10.db --through-sequence 1001 --codec zstd
marketworld v10 export-v8 --database runtime/v10.db --output runtime/restored-v8.db
```

The standalone equivalent is `python -m marketworld.storage.v10_operator`.
The lifecycle regression constructs a V10 from a real V8 fixture, refuses an
existing output, writes two orders, inspects, checkpoints, seals, verifies,
exports V8 and checks the original head and hash chain. Additional tests reject
V8/V9 commands and a V9 writer session under the explicit V10 version fence.
No full checkout/CI result obtained for these additions. CLI does not yet offer
direct participant trading or run creation in V10; use the existing operator
Python API, and do not promote the default service until the integration and
scale gates below are met.

Priority: independent V10 multi-workload long-cycle certification, stable
operator APIs and full recovery/fault gates; then opt-in faster history lookup,
streaming compaction, incremental verified maintenance, and checkpoint/ledger
recovery. Finish service backend selection and single-run lifecycle integration
before expanding format research. V8 remains the default authority; V9 remains
a regression baseline. Preserve all prior benchmark evidence and do not
interpret local locator microbenchmarks as V10 whole-engine performance.


### V10 native locator and batched verified identity lookup (2026-12-02)

The V10 line remains the sole primary storage development line; no schema
migration or V11 branch. 8a5229e replaces Python packed-record format admission's
reconstruction of full fingerprint/sequence tuples with direct lexicographic
comparison of fixed-width big-endian suffix+sequence bytes. Each bucket still
checks monotonic directory bounds, positive sequence and maximum sequence,
strict row order, and complete coverage. The packed wire format is unchanged.

Actual isolated Python 3.13.5 test (not a complete checkout): 1,000,000 sorted
random fingerprint rows, 9,262,170 encoded bytes, 7 alternating warm samples.
The recreated original tuple validation loop median was 384.447 ms; direct
record comparison 157.552 ms (2.44x, 59.02% lower elapsed time). Both loops
rejected injected out-of-range directory, zero sequence and excessive sequence.
This measures the validation loop only; the old probe inlined record reads,
rather than using all of the original class method calls. No construction,
IO, recovery or overall V10 speedup claim.

Native extension 0.3.0 adds LOCATOR_API=1 alongside unchanged BLOCK_API=2 and
WIRE_VERSION=1. Python remains the default. Explicit
MARKETWORLD_LOCATOR_KERNEL=rust enables native validation of immutable packed
bytes and native candidate batches. Missing/incompatible extension fails closed.
The native parser independently checks canonical header, sizes, directory,
strict ordering and sequence bounds. The query function checks shape and
bounds and is used only on previously admitted immutable bytes; it is not a
complete admission of arbitrary buffers. No unsafe Rust code, no format change,
no mandatory native dependency, no mmap-to-bytes copy. The mmap context retains
the Python validator. At most 4096 fingerprints per candidate batch, 4096
collisions per fingerprint and 65536 total candidate sequences; retain exact
input order, duplicates and all candidates. Segmented and filtered batches
enforce the same aggregate budgets across segments. The verified V10 interface
`sealed_action_sequences(keys)` accepts at most 512 identity pairs, deduplicates
fingerprints, sorts candidate sequences to improve block locality, verifies
the fingerprint and original participant/action ID for every candidate, and
restores the original query order/duplicates. It is sealed-only, read-only,
and requires the existing pinned full admission. Not a writer uniqueness
shortcut or proof of hot absence. Existing SQL locator remains authoritative.

```powershell
python -m pip install "maturin>=1.8,<2"
maturin build --manifest-path native/block-kernel/Cargo.toml --release --out dist
# Install the matching 0.3.0 wheel for the host platform, then explicitly select:
$env:MARKETWORLD_LOCATOR_KERNEL = "rust"
python -m marketworld.benchmarks.native_locator_compare --rows 1000000 --repeats 7 --json-output runtime/native-locator.json
```

The dual-platform native workflow builds the wheel, checks the new ABI and
runs Python/native differential tests (including empty/malformed buffers,
collisions, limits, segmented/filtered queries and exact original-ID checks),
then compares admission and 3000 fingerprint lookups on the same bytes with
7 alternating repeats. Full checkout failed GitHub DNS in the development
container and rustc/cargo were absent; actual Rust compilation and integration
results are pending CI, not claimed. No million-action market run launched;
the million rows here are synthetic locator records. Native wheel packaging
is still a build/test path, not an installed release. Next: collect native
results, measure actual V10 verified lookup including block decoding, then
use profiles to target checkpoint and ledger restoration. Keep V8 default.


### Incremental canonical journal digest and sparse checkpoint reconciliation (2026-12-02)

The V10 development line remains the priority. Do not rewrite a hot loop in a
new language when eliminating duplicate work offers a larger and safer gain.
This change also benefits the V8 reference engine because both use the same
checkpoint and accounting implementation.

The shared JournalDigest maintains the original domain-separated SHA-256
commitment over the canonical v1 JSON array. CompactJournal now lazily caches
a private digest state and the number of immutable entries covered. An export
extends only the pending tail; the final closing bracket is hashed on a copy,
not the cached state. The first export is still linear; repeated unchanged
exports are constant-time for the journal hash alone. Failed encoding leaves
the cached prefix unchanged. No new durable fields, digest format, checkpoint
schema or ledger authority. The cache is process-local and never loaded
directly from disk. Ledger mutation/export must remain serialized by the owning
run. Detached preflight ledgers allocate no digest until used.

Externalized journal restoration still reconstructs and validates every entry,
checks balance invariants and compares the complete canonical digest to the
checkpoint. After matching, the already-computed digest is copied into the
restored compact journal, so final state fingerprinting or subsequent
checkpoints need not rehash the verified prefix. The existing checkpoint
helper names are preserved. Full chain verification, journal reconstruction,
checkpoint semantics and fallback remain intact; restart is not O(delta).

Sparse reconciliation groups the actual journal position keys and outstanding
sell reservation keys by owner once, then checks the union with recorded
account positions/reservations. Both sides have already been validated against
known instruments. This avoids scanning every posting relation per account and
avoids materializing a zero-valued reservation entry for every account x
instrument combination. Unknown assets, missing/excess balances and
reservations still fail. Reconcile complexity becomes proportional to the
populated relations and account count, rather than the dense cross product.

Actual isolated container experiments (Python 3.13.5; manually recreated
relevant class/loops, not a full checkout):

- Starting with 100,000 balanced five-posting journal entries, warm the
  incremental prefix once. Append 1,000 entries each round, five rounds,
  alternate full versus cached hashing on the same journal. All five
  SHA-256 commitments match. Full median 1.090323289 s, incremental median
  0.009760918 s, approximately 111.70x for digest maintenance. Full samples
  [0.977088,1.090323,1.071175,1.116892,1.110666]; incremental
  [0.009739,0.009761,0.010363,0.009283,0.010232]. Excludes append, initial
  warmup, disk IO, checkpoint serialization and full recovery. Independent
  canonical JSON checks covered Unicode, control characters, >64-bit amounts,
  empty/continued hashes and digest-copy/count checks.
- 1,000 accounts, 512 instruments, one actual position and reservation per
  account, five alternating sparse/dense loop comparisons. Median
  0.173137018 s -> 0.001344557 s (128.77x for the reconciliation loops).
  Dense reservation map reached 512,000 keys; sparse map retained 1,000.
  The new grouping sets have their own memory cost; no process RSS measured.
  Same valid balances checked; checked-in regression cases test missing
  positions and reservations in embedded and externalized checkpoints.

The dedicated dual-platform journal-recovery workflow runs the new and old
canonical digest tests, checkpoint persistence, V10 operator and hybrid
recovery tests. The same-source benchmark constructs a 4-instrument V10 with
8,000 actions, a valid checkpoint, and runs three alternating full-rehash and
cache-reuse recoveries. Exact recovered-state equality and hash call counts
(2*(pairs+2) vs pairs+2) are required; a fallback to full replay is not counted
as checkpoint reuse. Both arms retain complete evidence and accounting
verification, and use the same sparse reconciliation. Reproduce with:

```powershell
python -m marketworld.benchmarks.journal_recovery_compare --workdir runtime/journal-local --pairs 4000 --repeats 3
```

GitHub DNS prevented a complete checkout in this environment. Native
compilation from the prior round and new integration CI have not been
confirmed; no end-to-end V10 speedup or full test pass is asserted. V8 stays
default, V10 schema unchanged. Next: confirm recovery results, profile
remaining canonical event verification and checkpoint reconstruction,
then compare existing Rust column kernel with a C/C++ alternative only for
measured hotspots. Do not add required toolchains or a new format prematurely.


### Explicit V10 HTTP backend and operator lifecycle (2026-12-02)

V10 remains the active optimization line. The existing FastAPI v1 participant
protocol now supports a separately selected V10 single-run database. V8
remains the default; no conversion or fallback occurs at V10 startup.
Construct the V10 from a prepared, started V8 experiment using the explicit
CLI, preserving the participant bearer tokens and source database. For local
experiments use PowerShell (replace the database path):

```powershell
$env:MARKETWORLD_BACKEND = "v10"
$env:MARKETWORLD_DATABASE_PATH = "runtime/v10.db"
# Optional: use a distinct random operator secret, retained only for this session.
$env:MARKETWORLD_OPERATOR_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m uvicorn marketworld.api.app:app --host 127.0.0.1 --port 8000 --workers 1
```

No operator routes are registered without the separate 32–512 character
operator credential. Never reuse a participant credential for this purpose;
do not log or put secrets in URLs. Use the usual Authorization: Bearer header
with participant tokens on existing observation, order, cancel, own-order,
fill and receipt endpoints. The separate operator token authorizes:
`GET /api/v1/operator/run`,
`POST /api/v1/operator/advance` (JSON until_tick, max_events default 1000,
bounded 1..10000),
`POST /api/v1/operator/pause`,
`POST /api/v1/operator/resume`,
`POST /api/v1/operator/checkpoint`, and
`GET /api/v1/operator/evaluation/{participant_id}` (completed, equity-sampled
experiment only). Independent metrics remain uncombined.

The V10 lifespan opens a FULL/DELETE writer under the existing cooperative
directory lock, verifies schema 10 and exact single-run identity, performs
full recovery before serving, and releases the lock on normal shutdown.
Requests serialize through the gateway lock; reads pin a SQLite snapshot,
writes use an outer durable action-group transaction, and both check
data_version and committed head. HTTP responses are returned only after
successful write commit. Invalid authorization, preflight conflicts and
ordinary durable rejected receipts preserve their protocol meaning; unexpected
storage failures invalidate the service and return generic 503 rather than
speculative receipts or internals. Health checks readiness. V10 request ID
and integer bounds are checked before mutation. Explicit operator checkpoints
are used instead of auto-checkpointing in this first service integration.

Operate one process, one worker, no reload, on loopback; this is not a
publicly hardened multi-tenant service. Exclude external writers and file
replacement. The V10 writer uses OS-managed locks on stable files in a private
per-user temporary directory; lock files remain after shutdown, while the OS
releases ownership when the process exits. Do not remove or replace these
files while a process may hold or wait on them. Stop the service before
offline seal/export. `marketworld serve --database PATH` still opens an
existing run and does not expose HTTP creation. The separate
`marketworld preview --output PATH` local path can create and start one run;
it holds a second path-level OS lock for the Preview lifetime, including
before its database exists, then owns the ordinary V10 writer lock after
creation. This single-run local control path uses the existing V10 gateway
and SQLite store; it does not add multi-run orchestration, remote sessions,
or a public service. Service-owned sealing/anchor publication, background
maintenance, TLS, general rate limits, a global HTTP request quota and
operator-token rotation remain outside this adapter. Preview's local control
JSON bodies have their own bounded-size validation; that is not a quota for
the participant API. Neither new compact sidecars nor Rust are required or
made authoritative by the HTTP adapter. To resume a V8 service, explicitly
set MARKETWORLD_BACKEND=v8 and point MARKETWORLD_DATABASE_PATH at the correct
V8 file.

The real-candidate regressions cover authorization separation, matching,
idempotent retry/conflict, private order/fills/receipts, pause/resume/advance,
checkpoint, completed-run metrics, offline seal and restart, writer lock
exclusion, wrong schema, external same-head mutation and injected write
failure. A bounded two-platform workflow runs existing API and new V10 API/CLI
tests, then compares V8 versus V10 on identical source copies with equal
DELETE/FULL durability using in-process TestClient: 500 matched pairs,
three alternating repetitions. Record startup, request p50/p95, action
throughput, file size and exact final semantic fingerprint. This excludes
network transport and uses small initial history; no HTTP batch coalescing.
No latest execution result available because checkout DNS fails in this
development environment; code and test definitions are committed, not
certified. V8 stays default. See docs/roadmap.md for remaining product gates.


### V10 single-authority initialization and promotion policy (2026-12-02)

V10 is the intended sole normal operating backend after certification.
V8 is a migration/export/reference tool, not a permanent parallel live store.
No dual writes or mandatory retained V8 copy. Existing databases must never
be silently deleted or converted. The new `marketworld v10 init --manifest
run.json --output runtime/run.db` initializes and starts a single experiment.
Example manifest:

```json
{
  "run_id": "demo",
  "seed": 42,
  "duration_ticks": 30,
  "equity_sample_interval_ticks": 1,
  "instruments": [
    {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}
  ],
  "participants": [
    {"participant_id": "buyer", "cash_minor": 10000},
    {"participant_id": "seller", "positions": {"ACME": 10}}
  ]
}
```

Internally reuse a private temporary V8 genesis database for initial config,
registration, scenario scheduling, start and checkpoint only. Construct V10
in the same private workspace, fully recover and compare the initial state
fingerprint/head, and publish without overwrite. Remove the private workspace
on normal completion or handled failure. This is not a native empty-schema
V10 constructor: temporary V8 data exists during initialization, not during
trading. Abnormal process termination may leave staging files; never remove
unrelated user data. Only V10 is retained on successful return. The generated
participant tokens are returned once: save securely, avoid terminal logs or
CI output containing them. Interruption after publication but before token
receipt requires operator handling; no credential rotation implemented yet.
Input is bounded to a 4 MiB manifest, 512 instruments, 1024 participants,
10000 scenario events. Existing output and sidecars are refused.

The V10 promotion gate requires confirmed clean dual-platform initialization,
HTTP lifecycle/restart, idempotency, failure/rollback and seal/recover
regressions, same-durability performance comparison, and independent long-cycle
scale verification. Keep V8 as default only until gates pass; then switch
normal initialization/service defaults to V10, retain explicit V8 export and
legacy-reader compatibility as tools, and retire duplicated normal operation
paths. No live dual-write or automatic source deletion. The new test verifies
that only the V10 database and input manifest remain and a restarted service
retries actions without adding history. Full checkout still fails DNS and the
CI connector did not return confirmed push runs; no new certification or
default switch claimed.


### V10 single-engine promotion in the development branch (2026-12-02)

3e86549 replaces the public CLI with the V10 command group itself, removing
the extra `v10` prefix and relocating old V8 commands to the explicit
`python -m marketworld.legacy_cli` tool. The normal service has no V8
selector and does not open/create a database at import time. Injected
RunManager is retained for reference/differential tests only. Use
`marketworld init --manifest run.json --output runtime/run.db` and
`marketworld serve --database runtime/run.db`. Explicit V8 import/export
remain available; do not silently convert legacy files. Old commands are
intentionally not aliased. The optional operator credential is unchanged.

65c9f81 adds service-owned `POST /api/v1/operator/seal`, a synchronous
operator-only operation sealing the committed head in the same FULL/DELETE
transaction with pre/post full-chain checks. An already sealed head is
verified and returns zero new blocks. No restart, second database or external
anchor publication. No guarantee of immediate file shrinkage; free pages can
be reused. The regression exercises auth, seal retry, receipt retry after
seal and restart. e15d8a9 initializes only one staged SQLite file using the
shared hot schema, verifies genesis, writes exact compressed blocks and V10
fingerprint locators in place, removes sealed hot rows in the transaction,
recovers the resulting V10 and compares its head/state before publication.
No second V8 source file even during normal initialization. Staging uses the
existing non-overwrite hard-link publication; crash leftovers and filesystem
support limits remain. Temporary rollback journals are normal transactional
overhead, not a second live engine.

The default is changed in work/storage-next, not merged into main. This is
an intentional breaking operator CLI cleanup, not a certified release.
Latest CI has not been confirmed; direct GitHub clone still fails DNS in
the development container. The bounded V10 HTTP workflow is explicitly
requested with single-file initialization, default startup, live seal and
restart regression; no million-action workflow is requested by this change.
Next prioritize fixing observed integration failures and complete the
single-engine experiment catalog/scenario/action scheduling lifecycle, while
continuing measured V10 performance optimization. Avoid new parallel
candidate product paths; keep optional kernels and experimental algorithms
only when their benefits justify the maintenance cost.


### V10 bounded HTTP action admission (2026-12-02)

The previous full quality run [46913372115](https://github.com/111ignore6/marketworld/actions/runs/46913372115) at 4e70cd8 succeeded on both Linux and Windows: Ruff, strict Mypy (115 source files), 497 passed, 26 skipped, one warning on each runner. The previously certified HTTP baseline is recorded in performance-baseline.md.

The normal V10 participant submit/cancel routes now share one bounded FIFO
admission queue and one writer worker. Default maximum 32 actions per
transaction, 1 ms collection window, 256 waiting slots (in addition to
the in-flight group). No participant protocol change or second database.
Each request first passes the existing authentication and input validation;
the queue receives an operation with its own principal. The worker uses the
existing gateway lock, one FULL/DELETE action_group transaction, the ownership
and head fence, and sequential RunManager action semantics. Ordinary
authorization and idempotency conflicts are per-request outcomes; durable
rejected orders remain receipts. Unexpected mutation/commit failure fences
the gateway, rolls back when possible, and returns generic storage errors
to all requests in the affected group. No receipt escapes before commit.
An uncertain commit is resolved by recovery and idempotent retry, not
automatic resubmission. Queue overflow returns HTTP 429 before execution;
an admitted request may execute even if its client disconnects. Graceful
shutdown stops admission and drains accepted work before releasing the store.

Operator status includes process-local admission counters: groups, actions
(processed requests including conflicts/retries), largest_group, queue_depth,
queue_rejections. Reads and operator controls use the same writer lock; they
may execute between groups, not mid-transaction. Arrival order is FIFO at
admission, not a deterministic cross-agent scheduling policy. Operator clock
advance does not wait for all pending future actions; expected_revision still
applies at execution. There is no new global rate limiter or transport-level
connection cap. A single-threaded caller can incur up to the collection
window in additional waiting; actual throughput and latency must be measured.

`create_app(action_group_size=1, action_wait_seconds=0)` disables
coalescing for measurement while retaining the same queue and worker.
The bounded concurrent benchmark runs 8 clients, 500 noncrossing submit/cancel
pairs, 3 alternating repeats on copies of the same V10 genesis. It checks
full recovery, expected action count and equal final semantic state, not
equality of arrival-order timeline hashes. It reports actual group sizes,
number of transactions, throughput and request p50/p95. The previous
serial V8/V10 comparison explicitly disables the collection wait to keep
the original workload comparable. In-process TestClient excludes transport.
No claims yet about multi-agent fairness or million-action HTTP throughput.

Regression tests cover queue capacity/drain, concurrent idempotency conflicts,
private receipts, recovery and injected failure before transaction commit.
The new code has been pushed, and the existing dual-platform v10-http
workflow explicitly requested. Latest full and specialty results remain
pending at the time of this entry. No new storage format, V11 branch,
compatibility layer, or Rust dependency. After certification, prioritize
experiment catalog and deterministic action-window scheduling rather than
unbounded feature work.


### Transaction-local HTTP action authentication and admission policy comparison

Previous quality run [46915077424](https://github.com/111ignore6/marketworld/actions/runs/46915077424) is now confirmed green on both Linux and Windows: 500 passed, 26 skipped, one warning per platform; strict Mypy checked 117 files.

The participant mutation routes now defer bearer credential resolution to
the existing V10 action group. The prior per-action read snapshot, head
check and lock acquisition are redundant when the action is immediately
authenticated and applied within the fenced writer transaction. Read-only
endpoints retain their existing authentication and snapshot semantics.
Each queued credential envelope has a redacted repr; raw credentials are
held only in process for the pending request. Existing RunManager scope
checks, request fingerprint, evidence lookup, head and data_version fences
are preserved. Invalid tokens yield independent 401 outcomes, missing scopes
403, conflicting retries 409; none poisons otherwise valid grouped actions.
Unexpected errors still invalidate the gateway and roll back the group.
An invalid syntactically valid token can consume a queue slot, so the
bounded loopback service is not a public unauthenticated rate-limited
service. No credential is persisted by the queue.

The same-source concurrent benchmark now compares single transactions
(group 1, no wait), greedy coalescing (group 32, no wait), and timed
coalescing (group 32, 1 ms). Rotate the order over three repetitions;
run both 8-client 500-pair and 1-client 150-pair workloads. All arms use
transaction-local authentication and the same V10 code, full durability and
recovery; this isolates admission policy, not the effect of authentication
alone. Serial reference V8/V10 comparison remains a separate measurement.
The default is now greedy coalescing with zero collection wait. The Linux
three-arm trial showed 30.27% higher eight-client throughput than single
transactions, versus 34.73% for timed grouping; single-client greedy was
within 0.52% of single, whereas timed lost 23.53%. Prior Windows timed
experiment showed no material throughput improvement. New Windows three-arm
results are pending at this decision; reevaluate if measurements contradict it. No new persistent format or second live engine. Changes
4915344 and ef900b1 are submitted; new specialty and full quality runs
must be verified before claiming performance gains.

The default change retains a single production policy (max 32, zero wait). The timed
parameter is retained for bounded performance comparisons, not a second runtime
backend. A deterministic queue regression verifies greedy FIFO coalescing while
the writer is busy. No artificial delay when only one request is ready.


### V5 sealed ranges and compact V13 locator (2026-12-03)

The latest storage experiment keeps V8 as the matched reference and writes
V13's segmented locator in the same transaction as sealed evidence. Sealed
range V5 is enabled for high-entropy identifiers: it packs eligible lowercase
hex submit-order IDs into bytes, omits a request-hash copy only when it can be
rebuilt exactly from the canonical action payload, references same-range
trade orders by submit sequence, and reconstructs trade row coordinates and
other verified redundant fields. Decoding restores the original scalar types
and bytes before raw-evidence and hash-chain verification. The global trade-ID
counter uses a signed 63-bit varint bound; same-range reference offsets keep
their separate 16,383-sequence bound. V4 remains available as the compatibility
candidate.

New V13 segments use the versioned `MWPLI2` packed-locator encoding with a
32-bit BLAKE2b fingerprint instead of the `MWPLI1` 64-bit fingerprint. The
fingerprint is only an index hint: reads enumerate every candidate, check the
bounded collision bucket, decode its original action ID from sealed evidence,
and require exact participant/action equality. It never authenticates evidence
or authorizes a request. The outer schema remains version 13; packed-locator
magic versions the inner payload. Existing V13 `MWPLI1` segment sets remain
readable and continue appending at 64 bits; new empty V13 candidates start at
32 bits. A segment set cannot mix widths.

Local Windows 10,000-action long-ID certification completed byte-exact source
comparison, independent recovery, source-retention and restart/seal checks.
V13 used 1,351,680 B against 6,782,976 B for V8 (80.07% smaller), versus
1,388,544 B (79.53%) for the same V13 path with 64-bit locator fingerprints.
The compact locator contained 53,033 B instead of 93,033 B. V10 and V11
controls remained 1,638,400 B and 1,466,368 B, so they do not meet an 80%
reduction at this scale. This is a local screening result, not the required
million-action cross-platform acceptance. Next: run the complete workload
matrix on Windows/Linux, measure collision distributions and lookup tails at
scale, and keep 32-bit locator adoption only if the exact-recovery and resource
gates pass. V8 remains the production reference during that review.

### Anchored V13 locator verification follow-up (2026-12-03)

Anchored extension verifies newly written locator entries against source
evidence. The V13 format uses 32-bit fingerprints, so its append and verification
paths must use the width carried by the admitted segment set; using the default
64-bit fingerprint could reject valid V13 additions. When the source row
provides the sequence, verification now binary-searches the segment directory
and probes only the owning segment. Recovery's sealed-key batch check and the
reader's exact locator membership helper use the same sequence-directed path.
Fingerprint matches remain hints; exact original-ID comparison remains part of
action reads.

The 128,000-row, 32-bit in-memory screen retained exact results across four
segments and measured a 2.96x median membership speedup over scanning all
segments (five alternating repeats). It excludes database I/O and evidence
decoding. See [the screen report](storage-lab-segmented-locator-20261203.json)
and [the storage lab decision](storage-lab.md#sequence-directed-segmented-locator-verification-2026-12-03).

### P3: Rust batch Locator and V14 eight-way component results (2026-12-04)

The Windows/Linux `storage-next-native` workflow passed on code commit
`5ae2c8e`. For one million rows and 978 append batches, Python and Rust produced
byte-identical binary-carry and fanout-8 Locator outputs, with exact row
admission. Fanout 8 reduced cumulative encoding from 49,942,616 B to
19,009,539 B (8.84x to 3.51x write amplification), while final packed bytes
fell from 5,646,956 B to 5,411,330 B. The final directory grew from 6 to 12
segments and the peak published directory from 9 to 21. Candidate lookup P99
rose from 0.052 to 0.091 ms on Linux and 0.079 to 0.116 ms on Windows; the
sequence-directed membership path remained substantially faster than scanning
all segments.

Across Linux/Windows, Python fanout-8 build and compaction took 6.29/6.84 s;
Rust took 0.90/0.88 s. Binary-carry took 16.32/17.92 s in Python and
1.33/1.40 s in Rust. The separate seven-repeat packed-Locator screen confirmed
byte-identical encoding, candidate results and membership for both 32-bit and
64-bit fingerprints. For the 32-bit, one-million-row case, Rust reduced
admission from 264/269 ms to 5.4/5.5 ms, batch queries from 13.8/14.8 ms to
2.1/1.9 ms, and membership checks from 10.6/11.3 ms to 1.9/2.1 ms on
Linux/Windows. Python remains the default reference backend; this component
result does not promote V14 or establish end-to-end online/recovery gains.
The combined compaction-process RSS peak was about 525 MB Linux and 503 MB
Windows across both strategies, so it is not attributable to one arm. Full
metrics are in the [P3/P4 CI summary](storage-lab-p3-p4-ci-2026-12-04.json)
and [native workflow](https://github.com/111ignore6/marketworld/actions/runs/47232304008).

### P4: range Zstandard level screen (2026-12-04)

The range codec now accepts explicit Zstandard levels 3, 5, 9 and 19 without
changing the existing default or the V13/V14 format defaults. The labels select
the compressor level; decoding continues to validate frame content size,
bounded window and full raw length. Python remains the correctness reference.

On Windows/i5-13500H, four levels were compared on the same byte-identical V8
source (SHA-256 recorded in
[the five-repeat report](zstd-lifecycle-long-100k-2026-12-04.json)): 100,000
durable actions, 50,000 fills, long IDs, V14 8-way Locator, 1,024-row blocks,
SQLite DELETE/FULL, exact evidence checks and full independent recovery. All
five alternating measurements used the same source SHA and state fingerprint;
the candidate source was unchanged. Every level reduced the complete candidate
file family by more than 80% against this V8 sample. The repeat report records
stage-local wall/CPU/byte/RSS/workspace/SQLite-sidecar measurements for both
seal and independent recovery, including hash verification, state replay,
integrity checks and decompression.

Zstandard 5 had the lowest median seal-plus-independent-recovery time at
21.389 s (Zstandard 19: 29.060 s). Its compression stage used a median 0.312 s
CPU versus 7.781 s at level 19. Independent recovery medians were 10.213 s and
10.316 s respectively, so this screen does not show a meaningful recovery
speedup; nearly all lifecycle savings came from sealing. Level 9 matched
level 19's 12,673,024-byte database file family. Level 5 was 126,976 bytes
larger than level 9 but completed 0.445 s sooner in the five-run median while
still reducing the V8 file family by 80.88%.

For the Zstandard 5 restore phase, median `hash_verification` was 4.272 s wall
/ 4.250 s CPU and `state_replay` was 10.141 s / 10.062 s. Their sampled peak
RSS was 105,947,136 B and workspace 12,800,000 B; SQLite sidecars were 0 B.
`integrity_check` sampled 72,581,120 B RSS and the same workspace. The seal
profile separately records raw-row read (0.494 s), block encoding (1.108 s),
compression (0.375 s), locator build/merge (0.084/0.245 s), SQLite write
(0.028 s), commit/sync (0.010 s) and hash verification. These nested stage
times overlap; consult the JSON for each stage and repeat rather than summing
them.

Treat Zstandard 5 as the next online candidate, not as a promoted default. The
million-action online certification now compares Zstandard 5 and 19 across the
same V10/V11/V13/V14/V15 source workload on Windows/Linux short/long IDs, with
FULL/DELETE, exact evidence checks and independent recovery. Results are pending
the pushed CI run. The separate four-level hosted screen completed on Windows
and Linux for short and long IDs, with three alternating repeats per cell and
exact independent recovery. At 100k actions, long-ID file families were
12,673,024 B for all four levels; short-ID files were 4,399,104 B at level 19
and 4,800,512 B at levels 3/5/9. Recovery was 12.3–12.5 s on Linux and
13.1–13.8 s on Windows across levels; `state_replay` dominated, while
decompression stayed below 50 ms and SQLite integrity/foreign-key checks stayed
in the millisecond range. Level 5 sealed the long-ID candidate in 12.75–14.23 s
versus 19.25–22.29 s at level 19, with essentially unchanged restore time.
For short IDs, level 19 saved about 0.4 MB while taking roughly 6–8 s longer to
seal. These are 100k synthetic workload results; machine caches and sampled
resource peaks remain platform-specific. Full stage medians are in the
[P3/P4 CI summary](storage-lab-p3-p4-ci-2026-12-04.json) and [Zstandard
workflow](https://github.com/111ignore6/marketworld/actions/runs/47232303995).
V10 itself remains below the 80% storage gate in the existing 100k sample.
Incremental external
anchors also remain experimental: the 1k growth comparison was slower overall
after anchor bootstrap and mandatory final full audit, so full auditing and
independent restore remain required. No compaction work moves to a background
worker until the foreground end-to-end candidate passes the larger matrix.

The online certification workload generator now covers `matched`, `resting`,
`cancel`, `multi`, and deterministic `mixed` sequences. The mixed cycle includes
one single-instrument match, one resting ask, one submit/cancel pair, and one
four-instrument match. A new Windows/Linux screen runs at least 100,000 durable
actions for each scenario with both short and long IDs, V14 fanout 8, and two
alternating Zstandard 5/19 repetitions. Its JSON summary retains actions/s,
trades/s, group-commit P50/P95/P99, seal and independent-recovery times, complete
file-family bytes, cumulative Locator bytes encoded, RSS, and sampled workspace.
That earlier hosted screen used V14 to shortlist scenarios and codecs; its
results were pending when this paragraph was written. Run #18 later compared
V14 and V16 across the full 100k matrix (reported below). The full five-format
million-action certification remains a matched-pair matrix. It does not certify
every workload at million scale.

Partial hosted results for commit `5ae2c8efacfd093e638f8d96be73ce69a467f939`
show that the 80% gate is workload-dependent. On Ubuntu with 100,000 durable
actions, long IDs and the cancel scenario, both alternating repetitions retained
14,069,760 B with Zstd 19 (77.33% below V8) and 14,852,096 B with Zstd 5
(76.07% below V8). Both levels missed the gate despite exact evidence, state
recovery and source immutability checks passing. Seal times were 18.11–18.36 s
and 15.54–15.57 s respectively; independent recovery was 4.83–4.85 s. These
are two repetitions on one hosted platform, not a cross-platform conclusion.
The uploaded summaries do not contain the candidate database or SQLite page
ownership, so the cause of the remaining bytes needs a same-workload layout
measurement. This was the status of that partial run; the full cross-platform
100k matrix is now recorded below. The million-action run remains pending.

On Windows/i5-13500H, the same 100k long-ID cancel workload reproduced the
14,069,760 B V14 file and 77.33% reduction, with exact evidence and independent
recovery. A separately rebuilt candidate on the same source had zero freelist
pages. SQLite `dbstat` attributed 11,657,216 B to `sealed_blocks`, 1,798,144 B
to `checkpoints`, and 544,768 B to Locator segments. The blocks held 11,310,647 B
of compressed timeline payload; two checkpoint blobs held 1,787,432 B. The
80% threshold is 12,412,518.4 B for the 62,062,592 B V8 file, leaving a gap
of about 1.66 MB. Even eliminating every Locator page alone would not close
that gap. Prioritize a typed breakdown of cancel-event payloads and checkpoint
state, while preserving evidence and recovery semantics. This is one local
sample, not a repeat-based performance comparison. The first standard-library
SQLite build lacked `dbstat`; a second local Python SQLite build provided the
page attribution on the closed candidate.

Further inspection of those two checkpoint blobs found 50,000 `seen_order_ids`
in each and no resting orders; each blob compressed to about 894 KB. The seen
IDs enforce order-ID reuse rules and cannot simply be discarded. The sampled
sealed blocks were all range version 3. In `_encode_range`, the version 5
compact submit-ID and reconstructible request-hash candidate is constructed
only inside `if reference_trade_order_ids and trades`; a cancel workload has
no trades, so it never tries that candidate even though submit events exist.
An isolated new range candidate should measure compact action payloads for
trade-free blocks, preserve the frozen version semantics and exact typed
round-trip, and cover cancel payloads separately. This is a source-code
finding, not a measured saving or a format promotion.

A local diagnostic decoded all 101 blocks of the Windows 100k cancel candidate,
removed the redundant chain fields as in the existing hashless encoding, then
applied the existing compact submit-ID/request-hash transform and verified its
exact row round trip before recompressing with Zstd 19. It compacted 50,000
submit IDs and 50,000 reconstructible request hashes; timeline payload fell
from 11,310,647 B to 10,589,579 B, a saving of 721,068 B (6.38%). This is
one isolated payload experiment; it did not publish a new range version or
measure SQLite pages, full independent recovery, repeats or cross-platform
behavior. The saving alone is smaller than the approximately 1.66 MB file
gap, so checkpoint and cancel-action representation remain relevant.

On the same 101 blocks, an additional isolated transform replaced a cancel
request hash only when recomputing it from the original payload produced the
identical stored bytes. All 50,000 cancel hashes were reconstructible. Together
with compact submit IDs/hashes, Zstd 19 timeline payload was 8,843,402 B versus
11,310,647 B, saving 2,467,245 B. Each omitted cancel hash was checked against
the original; this diagnostic did not implement a decoder for a durable new
format or perform an independent recovery. Its payload saving exceeds the
observed file gap, but SQLite pages, version metadata and end-to-end costs must
be measured before claiming the 80% gate. Separately, packing the 50,000
fixed-width hexadecimal seen-order IDs into 16-byte values round-tripped exactly
and compressed to 800,030 B versus 892,331 B for their JSON array at Zstd 3;
this is a 92,301 B component saving per checkpoint, excluding new framing and
mixed-ID handling. No checkpoint format or retention policy changed.

Two further Ubuntu 100k long-ID workload cells at commit `5ae2c8e` expose a
larger gap for resting orders. Zstd 19 retained 28,831,744 B (60.10% below V8)
and Zstd 5 retained 30,097,408 B (58.35% below V8), identically in two
alternating repetitions. Independent recovery was 9.57–9.76 s and exact raw
evidence and state checks passed. The multi-instrument matched cell retained
12,623,872 B / 12,795,904 B (81.14% / 80.89% reduction) at levels 19 / 5,
with exact recovery in both repetitions. These are one-platform screens;
the resting candidate needs page and checkpoint-state attribution before
choosing an optimization. It is not covered by the cancel-hash estimate.

The Ubuntu 100k long-ID mixed cell also missed 80% in both repetitions:
Zstd 19 retained 14,372,864 B (77.80% reduction), and Zstd 5 retained
14,393,344 B (77.77%). Independent recovery took 15.27–15.37 s; exact raw
evidence, state and source immutability checks passed. At the time of this
focused older screen, the Ubuntu long-ID runs covered all five shapes and
Windows remained pending. Run #18 below later completed the cross-platform
100k matrix. This result further limits conclusions based on matched workloads
alone.

The corresponding local Windows 100k long-ID resting run reproduced the
28,831,744 B candidate, with exact independent state, raw evidence and source
immutability checks. A separately rebuilt candidate attributed 16,224,256 B
to checkpoints, 11,976,704 B to sealed blocks and 544,768 B to Locator segments;
freelist pages were zero. Two checkpoint blobs totalled 16,204,211 B. Each
decoded snapshot contained 100,000 seen order IDs, 100,000 resting orders and
100,000 live-order mappings. Compact JSON sizes before compression were about
20.26 MB for books, 18.50 MB for ledger, 4.50 MB for live-order mappings and
3.50 MB for seen IDs per snapshot. These component sizes overlap only through
compression, and their sum is not a file-size prediction. A compact, versioned
snapshot representation should preserve book priority, reservations, duplicate
order-ID rejection and fallback to prior valid checkpoints; any deduplication
must also preserve crash recovery. This single-run attribution does not yet
establish a safe encoding or a lifecycle performance gain.

An isolated inspection of the latest resting checkpoint reconstructed all
100,000 `live_order_instrument` mappings exactly from the resting books. Its
100,000 reservations also matched the corresponding book orders on owner,
instrument, side, limit price and remaining quantity; this observation does
not establish that every reservation field is generally derivable. Recompressing
the same decoded envelope with Zstd 3 after removing only the live mapping
reduced the synthetic blob from 8,078,971 B to 6,153,637 B (1,925,334 B),
excluding new format framing. Two retained snapshots could therefore have a
substantial opportunity, but this diagnostic did not implement serialization,
reconstruction, order-priority checks or corruption/fallback behavior. The
existing checkpoint format and retention policy remain unchanged.

The isolated `checkpoint_index_lab` implementation now verifies the mapping
before omission and reconstructs it from books, rejecting duplicate IDs and
instrument mismatches. A 100k resting envelope round-tripped exactly. Its
current defensive deep copies are too expensive to treat as the online design:
one Windows run with `tracemalloc` enabled measured 2.75 s / 103 MB traced
peak for compaction and 2.71 s / about 98 MB additional traced peak for
expansion. These are Python allocation diagnostics, exclude the initial
decoded envelope and are not process RSS or uninstrumented latency. A bounded
streaming or ownership-aware implementation and end-to-end comparison are
needed before integrating a versioned checkpoint codec.

The lab codec was additionally exercised inside the normal 100k resting
`recover_hybrid` call by intercepting checkpoint decode, encoding and decoding
the resulting envelope with the lab codec, and then continuing the existing
full chain, journal and semantic validation. The complete returned recovery
result matched an unmodified recovery; the selected checkpoint changed from
8,102,104 B to 6,169,851 B. This one-process intervention took 13.2 s including
re-encoding and is not a recovery-speed comparison. The database and its
checkpoint marker were not modified, so this does not certify an on-disk codec,
marker/hash migration, fallback or crash behavior.

On the same Windows 100k resting checkpoint, four alternating codec-only
comparisons at commit `a2b4a8e` recovered identical envelopes. The original
Zstd 3 blob was 8,102,104 B, with median encode/decode 4.844 / 0.249 s; the
lab blob was 6,169,851 B, with median 4.645 / 0.237 s. Encoding includes JSON
serialization and compression; decoding includes rebuilding the live index.
These are one-machine component samples without process RSS or actual SQLite
transactions, and do not establish a service recovery speedup.

A local 100k long-ID resting online experiment injected the lab checkpoint
codec into the existing writer transaction. The resulting V14 file was
24,961,024 B versus 28,831,744 B for the earlier same-workload candidate,
and independent `recover_hybrid` returned the same status, tick, revision,
head sequence and state fingerprint as the V8 reference. This is a single
Windows sample with a test-only codec injection, not a new supported format.
The certification harness did not finish: the direct worker invocation did
not write the expected `online-v14.json`, so the full source comparison was
not completed. A changed checkpoint codec also changes its authenticated
timeline marker and head hash; a valid comparison must explicitly distinguish
the unchanged business-evidence prefix from the newly created marker. No
full raw-evidence equivalence, fault certification or speedup is claimed.

Follow-up comparison of the same retained databases verified all 100,005 typed
timeline rows before the first checkpoint marker byte-for-byte and by SQLite
storage class; there were no trade rows in this workload. The two checkpoint
markers at sequences 100,006 and 100,007 intentionally differ because their
codec, blob length and digest differ. Both histories independently recovered
the same state. This establishes equality of the pre-checkpoint evidence for
this sample, not equality of the two full chains or certification for other
workloads and crash boundaries.

For the same 100k resting checkpoint, an isolated reservation representation
retained each reservation's cash value in order-ID-sorted order and rebuilt
its remaining fields from the corresponding resting order. All 100,000
reservation dictionaries reconstructed exactly in this sample. With both the
live index and redundant reservation fields removed, a single recompressed
JSON envelope was 4,092,770 B versus 8,078,971 B baseline, a 3,986,201 B
component saving before framing. This is a diagnostic, not an implementation:
partially filled buy orders, fees, mixed IDs, ordering and independent ledger
reconciliation need explicit validation. Even applying this observed saving
to two snapshots alone does not prove the full file reaches 80% reduction.

The million-action online matrix has produced its first Ubuntu short-ID cells
([workflow](https://github.com/111ignore6/marketworld/actions/runs/47232304017),
commit `5ae2c8e`). With DELETE/FULL, all six arms passed exact raw evidence,
independent state recovery and source immutability; sampled workspace stayed
below 1 GB. V8 occupied 328,589,312 B. Zstd 5 / 19 file-family reductions were
V10 76.21% / 77.42%, V11 81.65% / 82.87%, V13 85.62% / 86.84%, V14
85.65% / 86.87%, V15 81.29% / 82.51%, and V16 83.00% / 84.22%. V10 missed
the 80% gate at both levels. V14 independent recovery took 79.3 / 78.8 s and
sealing 228.9 / 266.0 s; V10 recovery took 69.8 / 70.4 s. These are single
measurements per level on a hosted machine, not paired repeat-based speed
claims. Long-ID and Windows cells are still pending; no format is promoted.

The external-prefix path already reuses the existing HMAC/MMR implementation:
it begins with a full source/candidate audit, verifies only newly appended
source and hot-row suffixes on later sync/seal calls, and returns the next
authenticated token only after the candidate SQLite transaction commits.
`audit_incremental_anchor` remains the complete periodic/final audit path, and
independent restore remains mandatory. On Windows, one 100k-action 16-round
growth run measured 45.135 s for full sync/seal rounds versus 17.908 s for the
anchored lifecycle including initial anchor creation and final full audit
(2.52× lower wall time); all final states and source evidence matched. A small
1k-action three-round cross-platform run lost time overall after the initial
audit and final audit were counted. Periodic audit cadence, hard process
termination and cross-file token publication recovery remain open, so this
candidate does not change the current full-audit default.

### P5: MPHF collision and tail-latency screen (2026-12-04)

The isolated Rust locator lab now compares PH FMPHGO, PHast Xor8/BinaryFuse8/
Pleated Ribbon8, and PtrHash Default/Compact with BinaryFuse8. It retains the
complete slot-to-sequence mapping and framing in reported locator bytes, then
checks the full 128-bit identity after every positive candidate. The query
screen includes random nonmembers and constructed nonmembers that collide with
each member's exact 64-bit PtrHash input. Window P95/P99, candidate checks, and
false accepts are recorded. The experiment is not in the runtime format.

At 100k synthetic keys on Windows, PH FMPHGO produced the smallest locator at
327,052 B, 45.59% below the 601,050 B packed V13 locator; its positive and
negative P99 windows were slower than the smaller-fingerprint alternatives.
All candidates had zero false accepts. Every crafted PtrHash-input collision
reached the exact-key guard, so this MPHF route adds a potentially expensive
evidence lookup on adversarial misses. The screen checks identities in memory
and does not yet measure SQLite evidence-read cost, updates, merges, or complete
database-family savings. Therefore no MPHF candidate is promoted.

The same P5 pass found a real collision in the current 32-bit BLAKE2b
fingerprint using deterministic synthetic IDs; the V13 reader correctly
returned each exact identity and rejected an absent key in that same bucket.
A separate all-colliding SQLite screen showed the former V13 4,096-candidate limit
allowed 4,096 exact evidence reads and about 124.6 ms median miss latency; a
64-candidate bucket took about 0.46 ms. The online query budget is now 64.
Larger buckets fail closed as a `SealError` before reading source evidence.
At 100k–1m rows, random 32-bit fingerprints have a tiny expected bucket size;
the forced collision storm remains an explicit fail-closed test. The experiment
and boundary tests distinguish true BLAKE2b collision handling from the
synthetic all-colliding load. Full measurements are in the
[`collision-budget report`](storage-lab-locator-collision-budget-2026-12-04.json).

The Windows/Linux 10k/100k/1m CI matrix passed on commit
`cabf72962418ea6781607a5b221a98fd11db763d`, with five repeats per cell and zero
false negatives or exact false accepts. At one million synthetic keys, the
complete FMPHGO Locator was 3,270,092 B, 37.86% below the 5,262,170 B packed
V13 reference. That saving covers only the Locator. Its crafted-miss query
returned a slot for 999,957 of 1,000,000 adversarial nonmembers, requiring
almost one million exact identity checks. PHast filters limited crafted-miss
identity checks to about 3,900 per million, with smaller miss-tail windows;
PtrHash Default/Compact reached the exact-key guard for all one million
crafted misses. All paths still rejected every nonmember exactly.

| Candidate | Complete Locator | Locator reduction | Positive query-window P99 Linux/Windows | Crafted-miss P99 Linux/Windows | Exact checks per million crafted misses Linux/Windows |
|---|---:|---:|---:|---:|---:|
| PH FMPHGO | 3,270,092 B | 37.86% | 211 / 242 ns | 284 / 321 ns | 999,957 / 999,957 |
| PHast Xor8 | 4,472,619 B | 15.00% | 210 / 222 ns | 67 / 74 ns | 3,859 / 3,859 |
| PHast BinaryFuse8 | 4,373,089 B | 16.90% | 199 / 214 ns | 63 / 66 ns | 3,916 / 3,950 |
| PHast Pleated Ribbon8 | 4,289,525 B | 18.48% | 224 / 255 ns | 125 / 150 ns | 3,977 / 3,977 |
| PtrHash Default + BinaryFuse8 | 4,504,734 B | 14.39% | 170 / 183 ns | 206 / 239 ns | 1,000,000 / 1,000,000 |
| PtrHash Compact + BinaryFuse8 | 4,427,818 B | 15.86% | 174 / 200 ns | 202 / 264 ns | 1,000,000 / 1,000,000 |

These are in-memory query windows, not SQLite request latency. The report
includes full function/filter, slot-to-sequence mapping, serialization and
validation costs, but it excludes SQLite evidence I/O, updates, segment merges,
and complete database-family savings. MPHF remains an isolated research path
and is not promoted. Full 10k/100k/1m results are in the
[P5 CI summary](storage-lab-p5-succinct-ci-2026-12-04.json) and
[workflow run](https://github.com/111ignore6/marketworld/actions/runs/47212305349).
The 100k Windows detail and index-design notes remain in
[`storage-mphf-research-2026-12-03.md`](storage-mphf-research-2026-12-03.md)
and [`storage-lab-succinct-adversarial-100k-windows-20261204.json`](storage-lab-succinct-adversarial-100k-windows-20261204.json).

### Commit-pinned adversarial rerun (2026-12-04)

After the shared query-timing refactor, the Windows Release screen was rerun on
commit `cabf72962418ea6781607a5b221a98fd11db763d` with five repeats. The new
report records the exact source tree, compiler, key model, and local/CI status:
[`commit-pinned 100k screen`](storage-lab-succinct-adversarial-100k-windows-20261204-cabf729.json).
Locator sizes and collision behavior matched the earlier sample. PH FMPHGO
remained smallest at 327,052 B; its positive median/P99 was 56.9/91.0 ns and
crafted-miss median/P99 was 74.6/148.6 ns, with 99,957 exact identity checks per
repeat. PtrHash Default/Compact triggered 100,000 exact checks on every crafted
miss repeat. These are local in-memory index timings; SQLite evidence I/O and
full file-family savings remain unmeasured. The subsequent Windows/Linux
10k/100k/1m matrix passed and is summarized in the
[P5 CI report](storage-lab-p5-succinct-ci-2026-12-04.json).

### Isolated schema 16: single-run row locator

Schema 16 is an opt-in writable experiment, not the normal V10 format and not
a production promotion. Build a new candidate with
`marketworld v10 build --single-run-row-locator`; append and seal it through
the existing V10 gateway and `GroupWriter` APIs. The source is retained, and
there is no in-place migration or multi-run support.

The candidate must contain exactly one `runs` row and its one matching sealed
prefix. Its locator is `sealed_action_fingerprint_single(fingerprint BLOB,
sequence INTEGER)`, with 4-byte BLAKE2b fingerprints, positive sequences, primary key
`(fingerprint, sequence)`, and `WITHOUT ROWID`. The database-level Run metadata
owns these rows; the locator stores no Run ID or slot. It has no locator view,
trigger, foreign key, or secondary index. Reads reject multiple Runs, a
missing/mismatched prefix, or a rowid table with the otherwise matching
columns. Original IDs remain in the sealed evidence and are compared after a
fingerprint hit; collisions do not establish identity.

The locator is a derived, append-only index. Actions such as cancel remain
timeline evidence and do not mutate or erase locator rows. Independent V8
rehydration builds a separate target and drops the V16 locator there. The
candidate passed two alternating 100k long-ID online rounds against V15 on
the same byte-identical V8 source with Zstd 5 and DELETE/FULL durability. V16
retained 13,500,416 B (79.83% reduction), 544,768 B below V15, and both rounds
passed exact independent recovery and source-immutability checks. It remains
112,231 B above the 80% file-family gate. Median online write/seal/recovery
times were 7,445 actions/s, 26.290 s, and 10.162 s; these two rounds show no
stable write or recovery speedup. Median trade throughput was 3,723 trades/s;
per-round group-commit P50/P95/P99 medians were 31.80/43.03/104.27 ms.
Candidate online-stage RSS was about 269 MB, restore RSS about 71 MB, and
sampled workspace peaked at 119 MB. See the
[alternating measurement report](storage-lab-v15-v16-100k-windows-2026-12-04.json).

In a second same-source, two-round V14 8-way/V16 comparison, V14 retained
12,644,352 B (81.11% reduction) and V16 retained 13,500,416 B (79.83%). V14
was 856,064 B smaller; V16 averaged about 18% more actions/s and sealed about
13.5% faster. The full stage profile, trades/s, and group-commit P50/P95/P99
are in the [V14/V16 comparison report](storage-lab-v14-v16-100k-windows-2026-12-04.json).

The online certification now passes its selected codec into the final hot-tail
seal as well as intermediate seals. A regression checks that every retained
V15/V16 sealed block uses the requested Zstd 5 or Zstd 9 level. Earlier small
online samples whose final tail used the default Zstd 19 are mixed-codec data;
do not use them as pure-level comparisons. V16 remains experimental: its
Windows/Linux million-action file-family gate, failure certification at scale,
and migration contract are still pending. Do not select it as the active
format until those gates pass.

### Isolated Zstandard dictionary checkpoint (2026-12-04)

An isolated lab codec writes a full compact checkpoint using the canonical JSON
bytes of a retained full checkpoint as a Zstandard raw-content dictionary. It
does not write a delta state and does not change the service's supported codec
set or normal checkpoint format. At 100k resting long-ID actions under
DELETE/FULL, the 17,076,224 B V14 candidate was 76.37% below the 72,265,728 B
V8 file; it was about 40.8% smaller than the same-source 28,831,744 B V14
full-checkpoint candidate. The requested 80% reduction remains unmet by about
2.62 MB. `dbstat` attributes 11.98 MB to sealed blocks, 4.48 MB to checkpoints,
and 0.54 MB to the 8-way Locator, so event-block encoding and checkpoint
retention remain the highest-value size targets.

In two alternating fresh-process recovery rounds, the dictionary candidate's
median wall time was 11.081 s versus 10.600 s for full V14, while median peak
working set fell from about 292 MB to 215 MB. Treat this as a small Windows
sample: the candidate reduced file size and memory but did not demonstrate
faster recovery. Existing recovery profiles identify state replay and full
history verification as larger costs than block decompression; see
[`recovery-authenticated-checkpoint-research-2026-12-04.md`](recovery-authenticated-checkpoint-research-2026-12-04.md).

The lab candidate binds a dictionary checkpoint to the retained base blob hash,
sequence and canonical JSON hash. Current storage keeps only the latest two
checkpoint blobs. After a third dictionary checkpoint, that policy prunes the
full base; a regression confirms recovery then falls back to full timeline
replay. This is correct but removes the fast-recovery benefit. Base-aware
retention/rebasing, five-round same-source comparisons, Windows/Linux recovery,
and the million-action gate remain open. Full measurements and limitations are
in [`iteration-checkpoint-dictionary-lab-2026-12-04.md`](iteration-checkpoint-dictionary-lab-2026-12-04.md).

### Controlled V14/V16 million-action finalist certification (2026-12-04)

`marketworld.benchmarks.online_storage_certification` keeps the six-arm path as
its default. The explicit `--finalist-pair` option selects exactly V14 and V16
from one generated V8 source; each candidate still has to meet the full-file-
family <=20% of V8 gate, exact independent state/evidence recovery, unchanged
source, and sampled workspace <=1,000,000,000 B. The report identifies
`selected_arms` and `certification_mode`; gates are emitted for each selected
arm. This option does not certify an unselected historical arm or promote a
format.

The online certification workflow exposes this mode and the five deterministic
workloads as explicit dispatch choices. Every million run requires a successful,
complete 100k screen run ID. The resolver checks the GitHub run and workflow
identity, requires the screen commit to be an ancestor, and rejects it if the
complete `src/marketworld` or `native` trees, either certification workflow, or
dependency configuration changed afterward. It refuses older screen runs whose
commit predates the preflight module, so the request validator and finalist
selection are covered by the same source comparison. Each million CLI run calls
the GitHub validator inside the certification API before creating its work
directory; the API accepts a screen run ID and explicit token, not a caller-
constructed validation proof. The CLI removes the token from its environment,
and worker subprocess creation filters it again. The cross-platform summarizer independently recomputes the 80%
file-family and 1,000,000,000 B workspace thresholds from report measurements.
Each report records both the prerequisite screen run ID and source commit SHA
for traceability. A screen commit that predates this resolver is rejected. The
complete Run #18 screen below uses the current resolver-capable source tree; it
has not been used to launch million certification and is not itself a million
result.
On the
current development branch, a marker-triggered run can request these values
with `MW_ONLINE_STORAGE_MODE`, `MW_ONLINE_STORAGE_WORKLOAD`,
`MW_ONLINE_STORAGE_PAIRS`, and `MW_ONLINE_STORAGE_SCREEN_RUN` entries in
`.github/benchmark-requests/online-storage-certification.txt`; absent mode and
workload entries retain all-arms/matched defaults, but the screen run ID remains
required. Artifact names include the resolved mode and workload; the screen run
ID is recorded in each JSON report. Matched, cancel, and multi workloads
need at least 500,000 pair units for one million durable actions; resting needs
1,000,000 and mixed needs 571,429. It rejects a request below one million before
building a source database. The 100k V14/V16 screening matrix must finish before
launching finalist certification. The new mode is a runner capability only;
no new million-action result is implied until its Windows/Linux reports and
cross-platform comparison complete.

The `6d1ba8a7` report gate additionally requires a positive integer
`peak_rss_bytes` for every worker stage in a million-scale report. This is a
measurement-completeness requirement only; it does not impose an RSS ceiling or
establish that a stage stayed below a memory limit. The independently measured
sampled-workspace gate remains at 1,000,000,000 B. The `journal_source_apply`
profile added at this head covers lazy source iteration, journal entry/posting
validation, balance accumulation, and compact journal/digest append. Final
journal digest acceptance and account reconciliation occur outside that
profile; it is not a full journal restore measurement or complete per-stage
memory attribution.

### Run #18: historical V3-schema 100k cross-platform V14/V16 screen (2026-12-06)

[GitHub Actions run #18](https://github.com/111ignore6/marketworld/actions/runs/47534931917)
completed successfully on `work/next-stage-observatory`, SHA
`c64f3b9f28d217947433fab80fd22fb5769dd967` (`push`). Its 20 Windows/Linux
matrix jobs ran 2 ID lengths × 5 workloads × 2 codecs × 2 repetitions. The
aggregator downloaded 20 workload artifacts, validated exactly 80 source
reports and uploaded the summary artifact. The summary has 40 OS/ID/workload/
codec groups, each combining two repetitions. Each source report contains both
V14 and V16, so there are 80 candidate cells (40 per arm), each measured twice:
160 candidate/repetition observations. This was a 100,000 durable-action
screen per cell using V14 fanout 8, V16 runless rows, SQLite `DELETE/FULL`, and
independent recovery. The million-certification marker was not changed and no
million run was started.

Workflow success records complete matrix and evidence validation; it does not
mean the candidates passed the file-family target. The per-group 80% flag is a
screening result and does not fail the workflow. V14 reached at least 80%
file-family reduction in 26/40 groups; V16 did so in 16/40. Across both arms,
42/80 candidate groups passed and 38/80 missed. V14 misses all long-ID cancel,
resting and mixed groups, plus short-ID/resting at Zstd 5 on both platforms.
V16 misses all long-ID matched, cancel, resting, multi and mixed groups, plus
short-ID/resting at both codecs on both platforms. Resting long-ID is the
largest gap: file-family reduction was about 64.95–64.97% for V14 and
63.77–63.79% for V16.

The following paired deltas compare each same OS/ID/workload/codec group; the
V14/V16 medians summarize the 40 groups overall or the eight groups within a
workload. Reduction deltas are percentage points; time, latency, RSS and
workspace deltas are relative to V14. They describe two-repeat screening data,
not confidence intervals.

| Workload | File-family reduction V14/V16; paired Δ | Actions/s paired Δ | Write time paired Δ | Seal time paired Δ | Independent restore paired Δ | Group-commit P95 / P99 paired Δ | Online RSS / workspace paired Δ |
|---|---|---:|---:|---:|---:|---:|---:|
| All 40 groups | 81.14% / 79.85%; −1.97 pp | +23.12% | −18.47% | −19.63% | −7.13% | −24.55% / −12.32% | −0.22% / −3.75% |
| matched | 83.21% / 81.23%; −1.98 pp | +21.80% | −17.92% | −15.66% | −6.18% | −28.27% / −12.64% | +0.15% / −3.18% |
| resting | 72.39% / 70.31%; −2.08 pp | +27.57% | −21.60% | −22.21% | −6.98% | −29.10% / −2.59% | −0.15% / −5.79% |
| cancel | 82.06% / 80.09%; −1.97 pp | +25.71% | −19.48% | −22.10% | −10.31% | −16.66% / −5.86% | −0.45% / −3.42% |
| multi | 83.18% / 81.20%; −1.98 pp | +22.45% | −18.34% | −17.12% | −6.57% | −24.69% / −16.53% | −0.82% / −3.19% |
| mixed | 80.71% / 78.71%; −2.00 pp | +22.02% | −18.08% | −19.93% | −7.61% | −24.33% / −11.86% | −0.04% / −3.90% |

For interpretation, the 40-group candidate medians were 6,369/8,046 actions/s,
15.72/12.45 s online write, 33.19/26.06 s seal, 10.79/9.98 s independent restore, 51.77/37.33 ms P95,
85.14/71.32 ms P99, and 200.8/200.4 MiB online-stage RSS for V14/V16. Median
file-family size was 8.71/9.52 MiB, so V16 was larger in all 40 pairs (+10.76%
paired median). V16 had higher throughput and faster seal in all pairs; restore
was faster in 39/40. P95 was lower in all pairs and P99 in 30/40.

V14 is retained only as the current space-reference candidate and V16 as the
throughput comparison; both remain experimental. Because many configurations
miss 80%, neither advances to million certification or a formal format. The
24 trade-bearing matched/multi/mixed pairs measured median V14/V16 throughput
of 2,678/3,181 trades/s (+22.12% paired), with V16 higher in all 24; resting
and cancel had no trades. The per-workload V14/V16 absolute medians, miss counts, and paired percentage
calculations are recorded in
[`NEXT_STAGE_BASELINE.md`](NEXT_STAGE_BASELINE.md).

Candidate online-stage RSS medians ranged about 149.8–513.3 MiB for V14 and
148.6–512.7 MiB for V16; corresponding workspace medians were 44.2–130.3 MiB
and 43.0–116.5 MiB. Across all measured certification stages the observed
maximum was about 513.4 MiB RSS and 142.8 MiB workspace; no 100k cell reported
workspace above 1 GiB. RSS is the subprocess stage peak. Workspace is sampled
every 100 ms and is a logical file-size lower bound, not process memory or
allocated disk blocks. Two repetitions and precomputed percentile summaries
do not provide a stable tail-latency estimate; in particular, this does not
certify P99. It is also not a million-scale, full-audit, or long-running
certification. Run #18 results are screening evidence only; V14 and V16 remain
candidates, and the 80% file-family objective remains unmet across many cells.

An older focused candidate should be kept separate from that full screen:
[run #47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245),
SHA `c702f9f`, measured the isolated `lab-reservation-history-v1` checkpoint
layout on Linux long-resting data. It reached about 80.93% file-family
reduction, with only about 674 KB of headroom below the 80% size ceiling; page
attribution was approximately 16.22 MB checkpoints, 13.24 MB sealed blocks and
0.545 MB Locator. The lab layout omits `seen_order_ids`, derives
`live_order_instrument`, compresses reservations to cash amounts, and rebuilds
the seen set from the authenticated prefix during recovery while retaining
live orders and reserved cash. Run #18's complete screen still requires the
default checkpoint layout and its aggregator rejects this lab format. A later
focused run compares the layout on three 100k cases; see the section below.
Neither the old single-cell result nor that focused subset promotes the layout
or replaces full-screen and million-scale validation.

### Focused V14 default vs. lab checkpoint comparison

[Workflow run #47569583178](https://github.com/111ignore6/marketworld/actions/runs/47569583178)
had workflow commit SHA `4535432f60fda24e4e4637fa281a4ba9f5055a9a` and
benchmark source / parent base SHA `16e3f0aafb31f739da95b3efa702399d50f3a731`.
It covered only 100k long-ID/resting with Zstd 5. The Windows and Ubuntu jobs
succeeded and each produced one JSON report. Each JSON contains two paired
comparisons, with two raw certification reports per comparison (one default,
one lab): four paired comparisons and eight raw certification reports total,
or two repetitions per OS. The report artifacts are [Windows
`15953893872`](https://github.com/111ignore6/marketworld/actions/runs/47569583178/artifacts/15953893872)
and [Ubuntu `15954641526`](https://github.com/111ignore6/marketworld/actions/runs/47569583178/artifacts/15954641526).
Here `sample_count=4` means paired comparisons, not raw certification reports.
The workflow summary job failed because its original summary lacked
`workflow_commit_sha`. The subsequent offline reprocessing used the same
aggregation fix code in its then-uncommitted working-tree state; that same
code was subsequently committed as [fix commit `b7b3ed0`](https://github.com/111ignore6/marketworld/commit/b7b3ed040bd8e7b7472b22ec87f36c8cd0b69d08).
That offline check validates the comparison report, but does not change the
original workflow conclusion or make this a full screen.

The values below are the independent `matrix_decision_audit` recomputation;
arrows show default → lab:

| Metric | V14 default | V14 lab | Paired change |
|---|---:|---:|---:|
| File-family reduction vs V8 | 64.95494% (0/4 at 80%) | 80.93295% (4/4 at 80%) | 11,546,624 B less per cell (45.59275%) |
| Actions/s | 4,637 | 4,613.71 | −0.50% |
| Write time | 22.610 s | 22.716 s | +0.106 s |
| Online seal | 35.080 s | 35.109 s | +0.029 s |
| Independent restore | 16.303 s | 16.664 s | +0.361 s (about +2.2%) |
| Group-commit P95 | 70.894 ms | 71.847 ms | +0.953 ms |
| Group-commit P99 | 132.161 ms | 127.194 ms | −4.967 ms |
| Max-stage worker RSS | 508.9 MiB | 401.6 MiB | −21.1% |
| Sampled workspace | 116.3 MiB | 101.9 MiB | −12.4% |

Actions/s, write/seal/restore, P95/P99, RSS and workspace values are arithmetic
means of the four paired observations (two repetitions per OS). P95/P99 are
calculated within each observation and then averaged; they are not pooled
quantiles. Max-stage worker RSS is the maximum high-water RSS across the
`generate-v8`, `online-v14` and `verify-v14` worker stages per observation,
then averaged over four observations. Sampled workspace is the 100 ms sampled
maximum logical file length lower bound for the entire workdir, including the
V8 reference and sidecars, then averaged over four observations. RSS/workspace
are reported in MiB (1 MiB = 1,048,576 B).

The lab layout clears the 80% line in all four observations, with about 0.93
percentage points or 674 KB of file-family headroom. Performance direction is
not stable with only two repeats per OS: RSS/workspace fell, while throughput
slightly decreased and write, seal, restore and P95 increased; P99 decreased.
Windows did not have `dbstat`; Linux did. Linux object-page attribution for the
two repetitions was:

| Linux V14 object | Default | Lab |
|---|---:|---:|
| `checkpoints` | 16,224,256 B | 4,689,920 B |
| `sealed_blocks` | 8,474,624 B | 8,474,624 B |
| Locator | 548,864 B | 548,864 B |

These are current-run Linux measurements; no SQLite page-size figures from
older SHA `c702f9f` / run #47332151245 are reused.

Treat lab as an isolated experimental layout. The complete screen requires the
default checkpoint layout, so this focused result is not a full-screen pass,
million certification or formal-format approval.

### Three-case V14 checkpoint comparison (2026-12-06)

[Focused run #47585452210](https://github.com/111ignore6/marketworld/actions/runs/47585452210)
used workflow/marker SHA `5c18409f875588e20ebd9b60ca0dacba8eedadeb`, benchmark
source/base SHA `05ad03ca5c3ab4d211d56298c401e6c476d9c224`, and request ID
`V14-LAYOUT-100K-CASES-20261206-02`. The source commit fixed workload identity
validation in the comparison runner: expected `order_identifiers` is now
derived from the ID profile (`short` or `sha256-128bit-hex`), while mismatched
labels still fail closed. Its Windows/Linux quality CI
[#47584381226](https://github.com/111ignore6/marketworld/actions/runs/47584381226)
passed.

The run compared V14 default with `lab-reservation-history-v1` using Zstd 5 and
SQLite `DELETE/FULL` durability. Each case contained 100,000 durable actions:
long/cancel used 50,000 pairs and 0 fills; long/mixed used 57,143 pairs and
28,571 fills; short/resting used 100,000 pairs and 0 fills. All three cases ran
on Ubuntu and Windows, with two alternating repetitions per layout. The six
platform JSON reports reconstructed a canonical summary byte-for-byte equal
to the uploaded summary artifact
[`15962465177`](https://github.com/111ignore6/marketworld/actions/runs/47585452210/artifacts/15962465177).
The summary contains 12 paired comparisons (3 cases × 2 OS × 2 repetitions),
or 24 raw certification reports. Request/source/workflow provenance matched;
all reports passed exact independent restore and source-byte immutability
checks. The short/resting raw reports used `order_identifiers="short"`.

| Case | File family default → lab | Lab size change | Reduction vs V8 default → lab | 80% passes default / lab |
|---|---:|---:|---:|---:|
| long/cancel | 13,676,544 → 11,886,592 B | −13.0878% | 77.9633% → 80.8474% | 0/4 / 4/4 |
| long/mixed | 14,393,344 → 10,563,584 B | −26.6079% | 77.7665% → 83.6824% | 0/4 / 4/4 |
| short/resting | 5,644,288 → 5,185,536 B | −8.1277% | 79.8095% → 81.4505% | 0/4 / 4/4 |
| All three cases | — | — | — | **0/12 / 12/12** |

Performance and resource numbers are arithmetic means over four paired
observations per case (two OS × two repetitions), default → lab:

| Case | Write (s) | Online seal (s) | Independent restore (s) | Actions/s | Group-commit P95 (ms) | Group-commit P99 (ms) | Peak RSS (MiB) | Sampled workspace (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| long/cancel | 19.596 → 20.388 | 28.805 → 29.268 | 9.274 → 9.399 | 5,662.3 → 5,545.2 | 62.67 → 67.94 | 80.47 → 91.89 | 237.0 → 229.2 | 92.27 → 90.57 |
| long/mixed | 19.660 → 19.699 | 43.328 → 43.179 | 12.902 → 12.869 | 6,219.4 → 6,195.7 | 60.07 → 60.55 | 83.74 → 84.26 | 272.1 → 270.6 | 91.46 → 91.46 |
| short/resting | 8.655 → 8.524 | 14.698 → 14.524 | 7.336 → 7.309 | 11,577.3 → 11,774.4 | 27.54 → 27.20 | 96.45 → 95.10 | 472.8 → 389.5 | 41.59 → 41.14 |

P95/P99 are calculated per observation and then averaged; they are not pooled
quantiles over raw requests. RSS is the report's stage-worker peak summary,
averaged over the four paired observations. Workspace is the 100 ms sampled
high-water logical file length for the entire workdir, including reference,
verify and sidecar files; it is a lower bound, not allocated disk blocks or
just the candidate database. RSS and workspace use MiB (1 MiB = 1,048,576 B).

The lab layout reached the 80% file-family screen in all 12 observations,
while default reached it in none. Throughput, write, seal, restore and latency
effects vary by workload; two repetitions per OS are too few to establish a
stable performance or tail-latency improvement. The preceding failed attempt
[#47579098284](https://github.com/111ignore6/marketworld/actions/runs/47579098284)
failed because the comparison validator expected the long-ID SHA label for
short IDs. Its four successful long/cancel and long/mixed reports belong to a
different request/source provenance and were not merged into this result.

This was a focused 100k comparison across three selected cases; its full-screen
and million paths were skipped. A later independent V14-layout full screen is
recorded below. This focused run does not count toward that screen and remains
separate by request and source SHA.

### Full V14-layout 100k screen (2026-12-06)

[Run #47594940234](https://github.com/111ignore6/marketworld/actions/runs/47594940234)
used request `V14-LAYOUT-FULL-100K-20261206-01`, source/code SHA
`ff9987eb5d62c19443acf3e3d80963b2045efb6a`, and marker/workflow SHA
`540f20fe6a2569883180c47ac7acabd778248c45`. This is an independent V14-layout
screen schema, not the older V3 V14/V16 Run #18. The matrix covered 20 workload
configurations (2 identifier lengths × 5 workloads × 2 codecs), 40
OS/configuration groups, 80 default/lab pairs and 160 raw certifications. The
old V3 screen job was skipped; its reports are not merged with this run.

The summary canonical JSON is 8,421,595 bytes with SHA256
`64f0eba7f6a1427487ff59448c8e36a7f12db7d2b41f1b244eb46bef27307953`. The
[summary artifact `15976189985`](https://github.com/111ignore6/marketworld/actions/runs/47594940234/artifacts/15976189985)
contains the per-configuration data. All 160 certifications passed exact
restore and source-immutability checks; all 80 default raw-evidence checks and
all 80 lab semantic-evidence checks passed.

Overall paired means, default → `lab-reservation-history-v1`:

| Metric | Default | Lab | Paired change |
|---|---:|---:|---:|
| Reduction vs V8 | 80.536% | 84.332% | +3.795 pp* |
| File-family bytes | 10,267,648 B | 7,766,426 B | −2,501,222 B |
| Actions/s | 6,716.0 | 6,642.1 | Mean delta −73.9; median delta −5.1 |
| Trades/s | 1,554.1 | 1,528.5 | Includes zero-fill observations |
| Write | 16.735 s | 16.882 s | — |
| Online seal | 34.727 s | 34.702 s | — |
| Independent restore | 11.312 s | 11.411 s | — |
| Group-commit P50 | 40.848 ms | 40.840 ms | Mean delta −0.008 ms; median delta +0.018 ms |
| Group-commit P95 | 54.025 ms | 57.235 ms | Mean delta +3.210 ms; median delta −0.051 ms |
| Group-commit P99 | 89.993 ms | 97.915 ms | Mean delta +7.922 ms; median delta +1.351 ms |
| Peak RSS | 302.86 MiB | 284.64 MiB | — |
| Sampled workspace | 72.03 MiB | 69.89 MiB | — |
| Cumulative logical Locator segment bytes | 1,408,428 B | 1,408,428 B | 0 per pair |

The 80% file-family pass count is determined from the median reduction across
the two repetitions in each OS/configuration group: lab passed 40/40 groups
and default passed 26/40. The `+3.795 pp*` overall reduction delta uses
unrounded arm values; subtracting the displayed three-decimal values yields
3.796 pp because of rounding. Mean throughput fell slightly, while the median
paired delta was −5.1 actions/s. By OS, mean deltas for Linux/Windows were −94.2/−53.5
actions/s, +6.28/+0.15 ms P95, +7.96/+7.89 ms P99, and −17.34/−19.12 MiB RSS.
Worst-pair regressions were P95 +92.97 ms and P99 +159.32 ms in Linux
short/matched/Zstd 19; write +3.612 s in Linux long/multi/Zstd 5; seal +2.407
s in Windows short/multi/Zstd 5; and restore +1.028 s in Windows
long/matched/Zstd 5. These tail outliers need explicit review in the million
finalist experiment.

There are 80 pairs (20 configurations × 2 OS × 2 repetitions). Each
certification report computes P50/P95/P99 using nearest-rank; aggregation is
performed over certificate/pair values, not by pooling raw latencies. Actions/s
reports both mean and median paired deltas to show the platform variation. RSS
is the stage-worker peak summary. Workspace is the 100 ms sampled logical
file-length high-water mark for the full workdir, including reference/verify
files and sidecars; it is not physical allocation. `locator_segment_bytes_written`
is cumulative logical segment bytes, not physical device writes, which were
not measured.

Architecture decision: the lab layout may enter a million finalist experiment
with the V14 default arm as a control. The million run must still pass the
complete storage, correctness/independent-recovery, RSS and workspace gates,
and review the tail-latency regressions above. This 100k result does not certify
million-scale or long-running operation and does not promote the lab layout to
the formal format or default. SQLite remains the sole authoritative
transaction store.

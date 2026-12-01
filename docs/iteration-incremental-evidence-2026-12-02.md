# MarketWorld 外部锚定增量证据验证（2026-12-02）

## 目标与实现范围

重复封存的完整验证成本会随历史增长。本轮在隔离 V9/V10 候选中实现外部认证锚点，让后续同步和封存只核验上次可信 head 之后的新证据；V8 仍为权威写入及恢复路径，未切换默认存储。

- `storage/incremental_anchor.py`：完整比对 V8 源与 V9/V10 候选、语义恢复并生成/审计 HMAC-SHA256 锚点。令牌保存运行与格式版本、封存 head、源 head、按顺序追加的 SHA-256 MMR frontier/root。键至少 32 字节，键和令牌由调用方保管在候选数据库之外。
- `storage/hybrid_anchored.py`：`sync_hybrid_suffix_anchored` 按锚点源 head 校验新增 V8 hash-chain 后缀并复制新增时间线、成交和元数据；`extend_sealed_prefix_anchored` 比对新增热行、生成范围块、验证新定位器并追加 MMR。两者在候选 SQLite 事务提交后才返回新令牌。
- 若事务已提交但响应/新令牌丢失，重试会从旧令牌校验并接纳已提交的未确认后缀，再签发替代令牌。候选 V9/V10 使用离线 DELETE journal 与 FULL synchronous，来源以只读事务读取。
- `audit_incremental_anchor` 重新执行完整源/候选证据比较和语义恢复，并检查令牌；它仍是发现历史改变的完整审计路径。

MMR 当前只提供对已封存块摘要的追加式累计根和外部 HMAC 认证，未实现任意历史块的 membership proof、范围证明 API 或独立可验证的 Merkle inclusion proof。令牌密钥托管/轮换和令牌持久化也由调用方负责。

## 信任边界与已知限制

HMAC 让调用方持有的认证状态独立于候选数据库，无法在不知道密钥时伪造另一个令牌。令牌记录的 MMR root 不会在每次增量操作中逐块重算来证明旧候选块仍与该 root 一致；此前块在锚点建立后的改动，必须通过完整 `audit_incremental_anchor` 才能发现。完整审计会将源和候选原始证据、元数据及语义恢复重新核对。若密钥与候选库一起泄露，令牌认证边界失效。

该接口适用于显式隔离的离线候选，返回结果标记 `production_compatible=False`。它没有证明硬断电、恶意 SQLite 文件、并发外部写入、跨进程排他、密钥服务或生产迁移安全。源 V8 继续保留，candidate 写入、标准 V8 路径和市场语义没有变更。

## 100k 增长型同机对照

在 Windows / Python 3.12.0、i5-13500H（16 逻辑处理器、16 GiB RAM）运行 50,000 个 matched 对，即 100,000 durable actions；一份 V8 源在 16 轮中持续增长，两个 V10 候选从相同的 25,002 序列封存前缀开始，使用 Zstandard 1024 行块。每轮先后次序交替。表中全量路径包括现有完整 suffix sync 和完整前缀封存验证；锚定路径单独列出初始全量锚点及最后完整审计。

| 路径 | 墙钟时间 | CPU 时间 |
|---|---:|---:|
| 16 轮完整 sync + seal | 45.135 s | 44.344 s |
| 16 轮锚定 sync + seal | 6.782 s | 6.469 s |
| 初始完整审计并创建锚点 | 3.072 s | 3.063 s |
| 末尾完整锚点审计 | 8.054 s | 8.000 s |
| 锚定轮次 + 创建 + 末尾完整审计 | 17.908 s | 17.531 s |

仅按增量轮次计，锚定路径快 6.66x；将建锚和末尾全量审计计入后，整组 16 轮仍快 2.52x。两个候选最终恢复状态一致，最后的完整审计通过并确认候选与 V8 源的原始证据一致。全量候选文件为 12,562,432 B，锚定候选为 12,660,736 B（锚定大 98,304 B / 0.78%）；两者 SQLite 页回收历史不同，因此本次没有文件长度相等结论。源生成约 20.962 s，为两臂共用，不计入 sync/seal 比值。

整个进程树按 200 ms 采样：峰值工作集 121,819,136 B，累计 CPU 95.438 s，实验目录文件长度峰值 63,582,400 B。它们是采样下界，不代表独立阶段 RSS、文件系统分配空间或硬性资源上限。机器开始时约有 3,748 MiB 可用物理内存、88.5 GiB 可用 D 盘空间。

复现命令：

```powershell
.\.venv\Scripts\python.exe -m marketworld.benchmarks.incremental_evidence_compare `
  --workdir runtime\anchored-growth-100k-repro --pairs 50000 --rounds 16 `
  --block-rows 1024 --growing-source
```

机器可读结果及资源样本保存在 `runtime/anchored-growth-100k/`，该目录被 Git 忽略。

## 验证与后续门槛

- `tests/test_hybrid_anchored.py`：10 passed，覆盖 V9/V10 封存、V8 增量同步、认证失败、源与候选损坏、陈旧锚点、token 丢失重试及事务回滚。
- 全项目最终检查：416 passed、18 skipped、1 Starlette/HTTPX deprecation warning；可选 Rust kernel、LMDB、DuckDB 未安装。Ruff 与 Mypy（88 个源文件）通过。
- 本机增长型 100k benchmark：精确恢复状态匹配、末尾全量审计成功。

下一步继续评估旧前缀审计频率与代价，扩展到更长历史、多种负载和更多轮次；实现可验证的历史块包含证明；验证进程强制终止、外部令牌持久化失败及恢复协调。未完成这些门槛前，V8 权威路径不变。

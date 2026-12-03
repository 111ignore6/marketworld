# Storage 深度迭代报告（2026-12-03）

代码提交：`0f86ec2`（`feat(storage): compact v5 ranges and v13 locator`）

分支：`work/storage-next`
本地硬件：Intel i5-13500H，12 核 / 16 线程，15.73 GiB RAM；实验时 D: 剩余约 87 GiB。

## 本轮完成

- 增加封存范围 V5 候选：压缩合格的小写十六进制订单 ID；只在可由原始请求负载精确重建时省去重复 request hash；将同一范围内可验证的成交订单引用编码为提交序号；紧凑保存可由范围坐标和订单恢复的成交字段。解码后仍按原始类型恢复，再执行证据及哈希链验证。V4 仍可读。
- 为空 V13 locator 增加 `MWPLI2` 32 位 BLAKE2b 指纹；保留 `MWPLI1` 64 位读取与追加。指纹只用于候选定位；所有结果继续从证据解码原始 ID 并逐项精确比较，碰撞有界，混合宽度拒绝。32 位路径当前使用 Python 查询回退，原生内核尚未覆盖。
- 修复 V5 变长整数边界：同范围引用偏移和全局成交 ID 计数器使用不同上限；新增 40,000 成交计数器回归。
- 修复 Windows 中文目录下 LMDB 实验适配器的路径问题；用 NTFS 短路径传给当前 Windows LMDB 绑定，并在卷无可用短路径时明确失败。没有把 LMDB 加入产品依赖。
- 持续保留 SQLite 为权威存储路线；未改变市场语义、耐久等级或生产后端。

## 存储样本与新技术筛选

本机合成样本为 10,000 条长 ID 动作、5,000 笔成交，FULL/DELETE，256 动作批次，Zstandard 19。V8 首先生成，候选独立构建与恢复；原始证据、最终状态及源文件字节均一致。

| 文件 | 字节 | 相对 V8 减少 |
|---|---:|---:|
| V8 | 6,782,976 | — |
| V10 | 1,638,400 | 75.8454% |
| V11 | 1,466,368 | 78.3816% |
| V13，32 位 locator | 1,351,680 | 80.0725% |
| V13，64 位 locator 对照 | 1,388,544 | 79.5290% |

这只是 1 万条本机筛选；V13 仅略过 80% 门槛，V10/V11 未达标，百万级 Windows/Linux 结果尚未产生。单次 V13 写入、封存、恢复时间仅作运行记录，不作为受控速度结论。

新技术筛选方面，LMDB/RocksDB/DuckDB 的 Windows KV/分析筛查见
[`storage-lab.md`](storage-lab.md)。同一 V13 负载的 Zstd 训练字典留出测试中，8 KiB 字典只令留出压缩负载下降 0.48%，计入单份字典后整组反而增加约 0.03%；512 B 字典净节省约 1.7 KiB，因此未采用。原始报告见
[`storage-lab-zstd-dictionary-20261203.json`](storage-lab-zstd-dictionary-20261203.json)。另完成 10,000 动作冷归档同源筛选：Parquet+Zstd-19 和 Vortex 0.96.0 均精确还原六表存储类型，但文件分别比 Storage Next `.mwn` 大 12.72% 和 19.59%；其筛选规模与语义验证不足以排除后续列投影/随机读取用途。Arrow 仅作为本轮内存互操作层，redb/MDBX 尚未测量。详见 [`storage-lab-columnar-20261203.json`](storage-lab-columnar-20261203.json) 和 [`storage-lab.md`](storage-lab.md)。

另对同源 10,000 动作长 ID V10 副本筛选 SQLite 页尺寸：将只读源备份到临时目录后分别执行 `VACUUM`，验证候选表行摘要一致、`integrity_check` 与 `foreign_key_check` 通过，源 SHA-256 不变。原 4 KiB 页文件为 1,613,824 B；2 KiB 最小，为 1,556,480 B（相对原文件少 3.55%，相对同样 VACUUM 的 4 KiB 候选少 2.31%）；1 KiB 为 1,558,528 B，8/16/32 KiB 分别增长 4.06%/8.63%/36.04%。2 KiB 候选仍比同源 V8 的 20% 上限 1,351,680 B 多 204,800 B（总减量 76.97%），且未测读写速度或完整在线生命周期；不改默认页尺寸，也不将它计为 80% 达标。该快速筛选是探索性结果，尚未做更大规模复测。

## 验证、安全与资源

- Windows 全量测试：627 passed、22 skipped、1 warning，71.18 秒。22 项跳过来自本机未构建的 Rust 扩展；唯一警告是 Starlette 对 HTTPX 测试客户端的弃用提示。
- Ruff 与 Mypy 均通过；`git diff --check` 无空白错误。
- 隐私检查未发现新增密钥、token 或凭证赋值。负载均为合成数据，完整数据库及实验文件留在 `D:\Temp`；计划中的 CI 只上传 JSON 报告。
- Windows SQLite 未编译 `dbstat` 虚表，故此轮不能报告逐表页占比。V8 与 V13 的页数分别为 1,656 和 330（每页 4,096 字节），两者 freelist 均为 0；V10/V11 候选文件已按工作流清理，无法从该目录读取其页级分布。
- 最近一次本机可用内存约 3.49 GiB，D: 剩余约 87 GiB；未启动百万级本机复制实验。百万级矩阵交由已配置的 GitHub Actions 分批、限并行运行。

## 未完成与下一步

1. 推送后读取四个 Windows/Linux × short/long 百万动作结果。V10、V11、V13 均要独立通过完整证据、状态恢复、源文件不变、FULL/DELETE、80% 文件族和 1 GB 工作区门槛；未通过时继续优化，不能用 V13 结果代替 V10/V11。
2. 扩大 Vortex/Parquet 冷归档筛选至混合 workload 与规模数据，补充投影/范围查询并执行哈希链及语义恢复；按统一 durability、Windows 支持、资源与维护成本筛 redb/MDBX/RocksDB 活跃存储候选。
3. 继续主任务中的 MMR 包含/范围证明、令牌持久化与真实进程中断、并发快照 fencing、增长型长期运行、混合负载 P95/P99、峰值内存和完整生命周期 profiling。当前提交不代表这些阶段完成。

## 持续验证补充（2026-12-03）

- 继续筛选结果见 [`storage-lab.md`](storage-lab.md)、[`storage-lab-codec-screen-20261203.json`](storage-lab-codec-screen-20261203.json) 与 [`storage-lab-range-layout-20261203.json`](storage-lab-range-layout-20261203.json)。Zstd 22、Brotli 11、XZ 9 extreme 均未显示足以承担新格式依赖的收益；2,048 行范围块在 10k 样本中比 1,024 行少 0.61% 压缩负载，但尚未推广到正式默认值。紧凑十六进制列改用通用字典也没有收益。
- 质量 CI [47058550946](https://github.com/111ignore6/marketworld/actions/runs/47058550946) 在 `576c7b0` 上 Linux 与 Windows 均成功，包含 Ruff、Mypy 和完整 pytest。该结果不等于线上存储规模认证通过。
- 旧认证 [47038581171](https://github.com/111ignore6/marketworld/actions/runs/47038581171) 的提交 `248b3cb` 使用范围块 V3，不能代表当前 V5 候选。其短 ID 1m 结果 V10/V11/V13 分别减少 75.64%/81.04%/83.76%；长 ID 结果分别减少 75.84%/78.88%/80.40%。四个平台/ID 组合的候选均通过独立恢复、原始证据与状态比较，V8 源字节保持不变。失败门槛为 V10 的 80% 门槛、V11 长 ID 的 80% 门槛，以及两个长 ID 工作区峰值（Ubuntu 1,245,794,990 B、Windows 1,232,094,737 B）。
- 包含 V5 范围编码和当前 locator 的认证 [47056502676](https://github.com/111ignore6/marketworld/actions/runs/47056502676) 已启动。Ubuntu 两个作业在 Ruff/Mypy 步骤失败，因为此矩阵位于修复 Linux `ctypes` 类型存根错误之前的 `778a498`；Windows short/long 仍在封存认证中。此次 Linux 失败不能视为 V5 存储结果，也没有把旧 V3 数字移作 V5 认证结论。
- 本机最新资源复核为可用内存约 2.76 GiB、D: 剩余约 93.5 GiB；仅运行了 10k 级只读存储筛选，没有在本机启动百万级数据库复制。
- 新技术候选新增 MPHF/PtrHash 研究方向；当前 Windows 会话缺少 Rust 工具链，因此未编译或引入依赖。仍需先在 CI 比较空间、构建与合并写放大、精确缺失键验证及 P95/P99，再决定是否采用。

## 本轮继续研发（2026-12-03）

- 修复 anchored V13 32 位 locator 增量路径：追加和对照校验都按已加载 locator 的指纹宽度计算；已知序号的 membership 先二分定位所属段，再只搜索该段。之前这条路径会把 8 字节默认指纹交给 4 字节 V13 locator，并且校验每项时扫描全部段。
- 扩展可复现 segmented locator screen：128,000 行、113 个追加批次、4 段、32 位确定性合成指纹，5 次交替重复。已知序号路径中位数 1.065 秒，全段扫描 3.155 秒，提速 2.96 倍；两者逐项返回精确相同。该微基准不含 SQLite、块解码或完整封存，不能作为端到端性能结论。机器报告见 [`storage-lab-segmented-locator-20261203.json`](storage-lab-segmented-locator-20261203.json)。
- 新增 V13 anchored 追加集成回归；针对定向测试 14 项通过。当前代码的全量 Windows 测试为 **628 passed、22 skipped、1 warning，71.63 秒**；Ruff 与 Mypy 通过。22 个跳过项均因本机未构建 Rust 扩展；唯一警告仍是 Starlette/HTTPX 弃用提示。最新质量 CI [47066395601](https://github.com/111ignore6/marketworld/actions/runs/47066395601) 已在 Linux/Windows 完成并通过。
- 新技术筛选继续考虑 PtrHash/MPHF，但没有照搬上游 bits/key 指标。随机序号映射还需维护 slot→sequence 置换；未收录键仍须做原始身份精确核对。以 128k 序号宽度估算，24 位指纹标签加 17 位序号需 41 bits/key，加入 MPHF 本体、序列化校验和证据读取后收益会进一步缩小。下一步只有通过实际键分布、缺失键负载、合并写放大及尾延迟对照，才考虑做格式候选。
- 本机硬件复核：Intel i5-13500H，12 核/16 线程；测试期间可用内存约 2.20 GiB，D: 剩余约 86.98 GiB。没有在本机启动百万行数据库副本。
- GitHub 认证方面，V5 旧提交 `778a498` 的两个 Windows 百万级封存作业仍在执行；Linux 作业在旧 `ctypes` 类型问题处停止。修复提交 `07a16e0` 的新四平台/ID 矩阵已排队等待旧矩阵结束；该新矩阵才覆盖类型修复后的 V5 Linux 数据。anchored 专项 [47066395546](https://github.com/111ignore6/marketworld/actions/runs/47066395546) 已在 Ubuntu 和 Windows 全部通过：包含 V13 32 位 locator 追加回归、固定增量增长、MMR frontier 和恢复投影比较。100 新动作 locator 样本的 VM steps 从全段扫描 5,016 降至序号索引 521；anchored 轮次快 2.60–2.78 倍，但仅 3 轮时计入建锚和最终全审计反而耗时更多，不能宣称长期摊销收益。16k frontier 完整审计只改善约 7–8%，恢复投影速度在 2.4% 范围内。跨平台摘要和精确数据见 [`anchored-evidence-ci-20261203.json`](anchored-evidence-ci-20261203.json)。
- 对 PtrHash 的初步技术考察依据其当前 Rust 文档与仓库：上游列出 CompactPtrHash 约 2.15 bits/key，并采用 MIT 许可；这不是 MarketWorld 的实测。关键限制是 MPHF 对未收录键也可能返回合法槽，必须继续做证据精确检查。[PtrHash 文档](https://docs.rs/ptr_hash/latest/ptr_hash/)；[PtrHash 许可与仓库说明](https://github.com/RagnarGrootKoerkamp/PTRHash)。

## 检查点存储算法迭代（2026-12-03）

- 增加可选 `zstd-json-v1` 检查点编码；安装 Storage Next 的 Zstandard 依赖时，新检查点使用 Zstd level 3，缺少依赖时仍写旧 `zlib-json-v1`。旧、新两种压缩标签都可恢复。新格式含版本标记、展开长度和 Zstd 校验和；流式编码先计数并声明精确 JSON 输入长度，让 Zstandard 按实际快照选择窗口；读取端独立检查 frame 声明并限制 64 MiB 展开/窗口，拒绝截断和尾随数据。
- 对一份 10,000 动作 V13 长 ID 合成数据库中的两个检查点做最终实现的只读、五轮交替压缩测试。Zlib 共 384,789 B；Zstd level 3 为 360,316 B（检查点 blob 少 6.36%），编码中位数 9.89 ms 对 21.56 ms，解码 0.97 ms 对 2.06 ms，所有候选精确恢复状态且源数据库 SHA-256 未变。level 19 把两 blob 减少 20.36%，但编码中位数 50.97 ms，故默认选择 level 3。原始数据见 [`storage-lab-checkpoint-codec-20261203.json`](storage-lab-checkpoint-codec-20261203.json)。
- 新 codec 已纳入一次 Windows 10,000 动作长 ID V8/V10/V11/V13 本机完整写入、封存和独立恢复筛选。V8 6,758,400 B；V10 1,613,824 B（减少 76.12%）；V11 1,441,792 B（减少 78.67%）；V13 1,327,104 B（减少 80.36%）。原始证据、元数据、恢复状态和 V8 源字节均精确匹配。每臂只测一次，不能作为吞吐因果比较；V10/V11 未达 80%，百万级 Windows/Linux 认证仍是门槛。运行产物只留在 `D:\Temp`，仓库仅收录不含数据库内容的压缩筛选 JSON。
- 将 Zstandard 写入改为声明精确的 JSON 输入长度、读取端检查 frame 声明后，再次运行同条件 10,000 动作长 ID 认证。四个 arm 的文件大小与前次一致，V8/V10/V11/V13 均通过原始证据、元数据、独立状态及源文件不变检查；状态指纹完全一致。三个候选阶段采样工作区峰值为 17,649,068–17,693,290 B。仍是单次本机筛选，不替代百万级跨平台认证，也不证明稳定吞吐差异。筛选 JSON 与合成数据库留在 `D:\Temp`，未加入版本库。
- 定向 checkpoint/recovery 测试 17 项通过。接入 Zstandard 后，完整 Windows 测试发现 profiler 仍假设 zlib；现已按存储 codec 统计规范 JSON 展开长度，并在 profile v10 中报告 codec。写入端先计数并声明准确帧长，读取端依据实际 Zstandard frame 元数据强制执行 64 MiB 窗口上限；另加入超限窗口与校验和破坏回归。当前代码全量测试 629 项通过、22 项因未构建 Rust 扩展跳过、1 项 Starlette/HTTPX 弃用警告；Ruff、143 个源文件的 Mypy 检查和 `git diff --check` 均通过。双平台质量 CI [47076023950](https://github.com/111ignore6/marketworld/actions/runs/47076023950) 已通过。
- PtrHash/MPHF 上游研究记录见 [`storage-mphf-research-2026-12-03.md`](storage-mphf-research-2026-12-03.md)。它仍是独立索引原型候选，不能单独满足整库 80% 缩减目标；后续继续围绕较大的封存事件块与检查点实测空间、生命周期耗时和峰值内存。

此前 locator 校验提交：`cf752b5484e21fe0c255472b070d073fda2f7861`（`perf(storage): route locator checks by sequence`）。它只修复并加速 V13 anchored locator 校验，不改变持久化格式、SQLite durability 或 V8 权威状态。

本轮检查点 codec 提交：`b02e9d9507598fee65af372a73e5266a7fee006b`（`feat(checkpoints): add bounded zstandard snapshots`），已推送到 `work/storage-next`；Linux/Windows 质量 CI 均通过。V10/V11/V13 的百万级 80% 文件族减量与 1 GB 工作区认证仍未完成。

## 100k 存储减量与新技术候选（2026-12-03）

- Windows 长 ID 合成负载 100,000 durable actions / 50,000 fills：V8 66,940,928 B，完整在线 V10 15,740,928 B（76.49% 减少）。独立恢复验证了状态、原始证据和源文件字节；V10 writer 单轮 4,651.7 actions/s，seal 68.26 s，独立恢复 13.98 s。吞吐和周期耗时均是单次观测，不作稳定速度差异结论。
- 将标准化 `run_slot` 布局应用于隔离 V10 副本，文件 13,873,152 B；相对 V10 再减少 11.87%，相对 V8 总减量 79.28%，比 80% 门槛多 484,967 B。精确 locator rows、增删改探针、SQLite 完整性和外键检查通过，源库未修改；候选尚未经过在线全生命周期认证。结果和复现工具见 [`storage-lab-succinct-locator.md`](storage-lab-succinct-locator.md)。
- 口径更正：11.87% 只表示 `run_slot` 候选比原 V10 文件再小 11.87%；它相对 V8 的总减量仍是 79.28%，多出 484,967 B，未达到 80% 目标。
- 新技术扩展加入 Fjall 3.x 嵌入式 LSM 到待筛选名单。其上游文档说明支持跨 keyspace 原子语义、可选事务和 LZ4；MarketWorld 尚无运行结果。后续只有在相同 typed rows、同步持久化、重启/崩溃一致性、压缩/合并峰值空间及 Windows/Linux 构建均通过后，才考虑其定位。候选依据与验收标准见 [`storage-lab.md`](storage-lab.md)。

## 百万级在线存储认证（2026-12-03）

认证运行：[47104341157](https://github.com/111ignore6/marketworld/actions/runs/47104341157)，认证代码 SHA `84461acf73b5a5217825d128cb2a2c462c8a15b4`；当前分支 HEAD 为 `dc7aa944f31acd9382f5f6460430cf0fbfe4611b`。对照确认这两提交间 `src/marketworld/storage/` 与在线认证脚本无差异。工作负载为 1,000,000 个 durable actions、500,000 fills、FULL/DELETE、256 动作组、同源只读 V8，长 ID 与短 ID 两种配置。

目前 Ubuntu 短 ID 已生成结果，Windows 短 ID与两个长 ID 任务仍在运行。短 ID Ubuntu 样本数据如下；每臂单次运行，耗时只用于描述当前 trade-off，不代表稳定的速度因果结论。

| 存储格式 | 完整数据库文件族 | 相对 V8 减量 | 在线写入 actions/s | 两段封存耗时 | 独立恢复耗时 |
|---|---:|---:|---:|---:|---:|
| V8 | 327,688,192 B | — | 2,135.9 | — | — |
| V10 | 74,231,808 B | 77.35% | 11,540.7 | 176.88 s | 61.38 s |
| V11 候选 | 56,336,384 B | 82.81% | 11,666.1 | 175.43 s | 61.22 s |
| V13 候选 | 43,294,720 B | 86.79% | 9,851.7 | 233.80 s | 68.87 s |

该短 ID 组合中，V10 的 80% 文件族门槛失败：目标上限为 65,537,638 B，当前还需减少 8,694,170 B。V11/V13 的体积门槛通过，但仍属候选格式，不能代替 V10 目标或全矩阵验收。三个候选均通过独立 V8 状态/原始证据核对，V8 源字节未改变。整个短样本工作目录采样峰值 710,820,821 B，低于 1,000,000,000 B 磁盘工作区门槛；跨全部阶段最大进程 RSS 为 2,130,087,936 B，这是内存峰值的另一项指标，不能与工作区门槛混为一谈。

V13 最终 locator 负载为 5,725,466 B，封存累计写入 50,749,268 B，约 8.86 倍；候选比 V10 小 41.68%，但这次单次样本的两段封存耗时多 32.18%、独立恢复多 12.20%。这项写放大和速度代价是下一轮段合并与原生索引筛选的重点。短 ID 的在线封存共生成 978 个 V4 范围块，V13 最终有 7 个 locator 段。

截至 2026-12-03 13:12 UTC，其余 Windows/长 ID 结果尚未完成，因此不宣布 80% 在线认证或格式晋级。实验只上传 JSON，不上传 SQLite 数据库、密钥或参赛 token。

# MarketWorld 存储空间归因与检查点候选（2026-12-04）

> 当前进度（2026-12-04 14:12 UTC）：隔离检查点历史布局和反向默认布局的第二轮 Linux/Windows 100k focused 认证均已通过。两轮 ABBA 顺序中，V14 文件大小跨平台稳定；计时则受运行器/平台波动影响，不能支撑稳定速度排名，V14 仍未达到相对 V8 的 80% 文件族缩减门槛。逐平台、逐候选的指标保存在[JSON 对照报告](checkpoint-history-focused-2026-12-04.json)。当前 head 的完整 100k matrix run [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 正排队执行；最新差异和 CI 队列见[状态审计第 14 节](marketworld-state-audit-2026-12-04.md#14-当前分支提交与完整筛选队列-2026-12-04-1412-utc)。

## 当前结论

100k `resting / long-ID / Zstd 5` 的 Linux/Windows 定点认证已完成，运行 [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 使用 `c702f9f`。V14/V16 完整文件族分别为约 30.10/30.96 MB，仅比 V8 小 58.35%/57.16%，远未达到 80% 缩减门槛。Linux `dbstat` 显示 V14 的 checkpoints 为 16.22 MB、sealed_blocks 为 13.24 MB、k-way Locator 为 0.54 MB；V16 另有 1.40 MB 的 single-run fingerprint 表。主要空间缺口来自检查点和事件块，不在 Locator。

独立恢复和状态相等检查均通过。Windows 的 SQLite 不含 `dbstat`，报告保留空值，不推算对象页。工作区峰值约 128–153 MB；全阶段进程峰值 RSS 为 Windows 2.07 GB、Linux 535 MB，峰值 RSS 包括 V8 源生成，不应归因于单一候选。

隔离的 `lab-reservation-history-v1` 候选从检查点中省略历史 `seen_order_ids`，并在已有的完整、认证前缀扫描中重建。10k 单次配对筛选中，V14 文件从 2,412,544 B 降至 1,921,024 B（候选自身减少 20.37%；相对 V8 的缩减率从 63.39% 提升到 70.85%）。写入从 1.078 s 增至 1.156 s，独立恢复从 1.095 s 增至 1.102 s；该样本不能外推到 100k/百万。候选仍未通过完整轮换、故障注入、跨平台和存储门槛认证，默认格式未改变。

## 100k 跨平台归因

工作负载为 100k durable actions、`resting / long ID / Zstd 5 / DELETE-FULL`。Linux 与 Windows 使用同一代码提交、相同确定性负载，V14/V16 执行顺序相反。

| 指标 | Linux V14 | Linux V16 | Windows V14 | Windows V16 |
|---|---:|---:|---:|---:|
| 完整文件族 | 30,097,408 B | 30,957,568 B | 30,097,408 B | 30,957,568 B |
| 相对 V8 缩减 | 58.35% | 57.16% | 58.35% | 57.16% |
| 独立恢复 | 8.002 s | 7.376 s | 14.250 s | 13.063 s |
| 采样工作区峰值 | 153,211,951 B | 同一运行峰值 | 128,098,888 B | 同一运行峰值 |

SQLite 对象页归因（Linux，Windows 运行时无 `dbstat`）：

| 对象 | V8 | V14 | V16 |
|---|---:|---:|---:|
| timeline | 37,236,736 B | — | — |
| timeline 索引 | 18,681,856 B | — | — |
| checkpoints | — | 16,224,256 B | 16,224,256 B |
| sealed_blocks | — | 13,242,368 B | 13,242,368 B |
| Locator / 指纹索引 | — | 544,768 B（k-way segments） | 1,404,928 B（single-run fingerprint） |

80% 文件族缩减门槛为 V8 的 20%（约 14.45 MB）。V14 与 V16 在该负载均差约 15.65/16.51 MB；即使消除全部 Locator 也不足以过线。应先压缩检查点冗余和 RangeBlock payload，再评估 Locator 的边际价值。

## 检查点历史订单 ID 实验

实现位于 `checkpoint_reservation_lab.py`，仅由认证 runner 的显式 `--checkpoint-layout lab-reservation-history-v1` 启用，且限 V14 worker。默认服务 codec 和持久化格式保持不变。

- 编码时验证 `seen_order_ids` 唯一、为非空字符串，并覆盖全部 live order ID；随后从快照中省略该历史集合并写入明确标记。
- 恢复时验证候选自身完整哈希链；在该已认证前缀中重建所有成功提交订单的 ID，检查重复提交历史，并验证重建集合包含快照中的全部 live ID，然后恢复运行态幂等集合。
- 基准 V8 与候选逻辑时间线和成交记录逐项比较。仅对 checkpoint marker 的 codec、大小、状态 digest 及由此派生的链哈希做规范化；候选自身链完整验证、V8 源不变、独立恢复状态精确相等仍为必须条件。
- marker JSON 的规范化比较逐层检查 JSON 类型和值，避免 Python 将 `true` 与 `1` 等同；对应回归覆盖布尔/整数和嵌套字段。
- 因 marker 编码变化，候选预期 `exact_raw_evidence_match=false`；这不等于省略普通业务证据。报告必须同时显示 `exact_semantic_evidence_match=true` 和完整候选链验证，不能把语义相等伪称为原始哈希相等。

10k 配对数据（Windows 单机、合成数据、每种模式单次，V14/V16 顺序反转）：

| 模式 | V14 文件族 | 相对 V8 缩减 | 写入 | 独立恢复 | 检查点阶段 |
|---|---:|---:|---:|---:|---:|
| 默认 | 2,412,544 B | 63.39% | 1.078 s | 1.095 s | 0.666 s |
| 历史 ID 外置候选 | 1,921,024 B | 70.85% | 1.156 s | 1.102 s | 0.426 s |

候选 V14 少 491,520 B；写入慢约 7.2%，恢复慢约 0.6%。V16 两种模式均为 2,473,984 B。候选峰值 RSS 241,528,832 B、采样工作区 12,964,866 B；缺少同轮默认模式的 RSS 对照，因此不对内存收益下结论。候选完整逻辑证据和独立恢复相等，源文件未变；marker hash 变化符合该实验设计。

这些数据只证明 10k 的编码路径和一次端到端恢复正确，不能证明 100k/百万性能、压缩率、并发安全、故障恢复或长期轮换。下一步是在同一提交、同一 runner、同一负载上交替运行默认与候选 100k；通过后再进入完整检查点轮换/损坏/强杀矩阵。候选在任何门槛通过前不得晋升。

## 运行与 CI 状态（2026-12-04 13:14 UTC）

- 质量 CI `c702f9f`：Ubuntu [47332140760](https://github.com/111ignore6/marketworld/actions/runs/47332140760) 与 Windows [47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987) 均成功。
- 跨平台 100k 定点归因 `c702f9f`：[47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 成功；仅覆盖 `resting / long-ID / Zstd 5`，不是完整 80 报告矩阵。
- 修复版完整 100k workflow [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 仍为 pending；更早的 [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 仍 queued。不会取消旧运行，也不把其视为修复版汇总通过。
- 上述 10k 检查点候选是本地 Windows 单次实验；在 100k 对照和故障生命周期检查完成前，不运行百万级候选认证或宣称正式采用。

## 本地回归与审查

- 当前候选实现的完整 Python suite：748 passed、44 skipped（115.71 s）；跳过项缺少可选的 `marketworld_block_kernel`、LMDB 或 RocksDB 依赖。
- 完成未知检查点版本号回归后，相关持久化/codec/认证汇总模块再跑：47 passed（44.67 s）。Ruff、154 个 source files 的 mypy、workflow YAML 解析与 `git diff --check` 通过。
- 独立 Spec 审查发现的 JSON `true`/`1` 相等风险已通过类型保留的递归比较和回归测试修复；Standards 审查提出的显式未知 magic 版本拒绝测试也已补上。审查确认本轮仍是 lab 候选，完整百万认证和检查点生命周期验收未完成。
- 本机为 Windows 10 / i5-13500H，测试前可用内存约 2.26 GiB；未在此机器上运行 100k/百万负载。本轮数据均为确定性合成 ID，工作流只上传 JSON 指标，不上传 SQLite 数据库、原始事件、令牌或密钥。


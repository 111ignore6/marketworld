# MarketWorld 存储空间归因与检查点候选（2026-12-05 更新）

> 最新定点结果（2026-12-04）：同一 100k long-ID/resting/Zstd5 输入、同一 durability 下，run [47357224899](https://github.com/111ignore6/marketworld/actions/runs/47357224899) 与 [47362209824](https://github.com/111ignore6/marketworld/actions/runs/47362209824) 完成 Linux/Windows 两轮交替。V14 `lab-reservation-history-v1` 完整文件族均为 13,778,944 B（比 V8 小 80.93%），该单格通过空间筛选线；V16 为 26,181,632 B（小 63.77%），未通过。V14 候选完整链验证、语义比较和独立状态恢复通过；`exact_raw_evidence_match=false` 表示候选与 V8 的 chain head hash 不同，不表示逐字节比较的事件/成交记录不等。差异来自 checkpoint marker 编码及派生哈希。V16 head hash 匹配。该结果只覆盖一格，不代表格式晋升。旧完整 100k run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 产出 80 份报告，但最终汇总 job 因缺少 checkout/PYTHONPATH 失败；严格汇总器本地接收 80/80 份并发现 V14 有 14/40、V16 有 24/40 格未达 80%。截至原报告记录时，修复版矩阵仍在排队；随后 workflow [47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628) 成功完成 40 格聚合，统计回算见下文。完整状态见[阶段现状审计](marketworld-phase-audit-2026-12-04.md)。


## Run #14 统计回算（2026-12-05）

通过 `marketworld-observatory` 对[工作流 #47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628) 的 `marketworld-online-workload-screen-v3` 汇总 artifact 离线重算。源代码 SHA=`874067fa01f49007a0aa7bfd2dfe19408bd219ca`；40 个异质配置格，每臂每格 2 个独立运行。下表的效果按每格先求两次运行均值，再计算 V16 相对 V14 的百分比，最后报告 40 格的中位数。正值只表示 V16 数值较大；性能优劣取决于指标方向。

| 指标 | V16 相对 V14 跨格中位差 | 变化方向较优格数 |
|---|---:|---:|
| actions/s | +22.494% | 40 / 40 |
| trades/s（仅有成交的格） | +19.721% | 24 / 24 |
| 完整文件族字节 | +10.756% | 0 / 40 |
| 独立恢复时间 | −7.339% | 40 / 40 |
| Seal 时间 | −18.614% | 40 / 40 |
| 在线峰值 RSS | −0.917% | 39 / 40 |
| 工作区峰值 | −3.750% | 40 / 40 |
| 累计 Locator 编码字节 | −100% | 40 / 40 |

每格 `paired_units=2`，报告虽生成 Bootstrap 区间，但都带 `small_sample_exploratory` 和 `very_weak_evidence` 警告；这组数据不支持格式晋级。Locator 编码量为零反映 V16 runless 布局定义，不等于文件族节省 100%。每次运行的 group-commit latency 来自 395 个观测，P99 上尾期望约 3.95 个点； artifact 只保存预计算 P50/P95/P99，未保留原始 latency 数组，因此只能标作探索值，不能重算总体尾部分布。

## 之前的空间归因（早期快照，详见下方历史数据）

100k `resting / long-ID / Zstd 5` 的 Linux/Windows 定点认证已完成，运行 [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 使用 `c702f9f`。V14/V16 完整文件族分别为约 30.10/30.96 MB，仅比 V8 小 58.35%/57.16%，远未达到 80% 缩减门槛。Linux `dbstat` 显示 V14 的 checkpoints 为 16.22 MB、sealed_blocks 为 13.24 MB、k-way Locator 为 0.54 MB；V16 另有 1.40 MB 的 single-run fingerprint 表。主要空间缺口来自检查点和事件块，不在 Locator。

独立恢复和状态相等检查均通过。Windows 的 SQLite 不含 `dbstat`，报告保留空值，不推算对象页。工作区峰值约 128–153 MB；全阶段进程峰值 RSS 为 Windows 2.07 GB、Linux 535 MB。Windows 2.07 GB 明确来自 `generate-v8` 基线生成，在线 V14/V16 峰值分别为 436/565 MB；Linux 在线 V14/V16 分别为 399/534 MB，其中全程最大值来自 `online-v16`。因此不能把 Windows 全程峰值归因于候选布局；V8 生成阶段的跨平台 RSS 差异仍需单独分析。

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

### run #17 阶段级恢复归因

run #17 的每个平台只有一份 focused profile，且代码 SHA 为 `ed054af9`。下表保留原始计时口径；wall 与 CPU 不能跨阶段直接相加，`sqlite_commit_sync` 还包含显著 I/O 等待。当前没有 profiler/采样开关配对，因此这些数值用于定位，不作为未经仪器影响的真实性能结论。

| 布局 | 阶段 | Linux wall / CPU | Windows wall / CPU | 阶段输入字节 |
|---|---|---:|---:|---:|
| V14 lab | `hash_verification` | 28.635 / 28.577 s | 28.799 / 28.688 s | 200,261,632 B |
| V14 lab | `state_replay` | 19.018 / 18.978 s | 19.662 / 19.547 s | 41,766,912 B |
| V14 lab | `checkpoint_prefix_restore` | 10.397 / 10.376 s | 10.603 / 10.547 s | 41,717,760 B |
| V16 | `hash_verification` | 20.616 / 20.580 s | 22.395 / 22.297 s | 239,632,384 B |
| V16 | `state_replay` | 16.522 / 16.491 s | 17.422 / 17.328 s | 54,697,984 B |
| V16 | `checkpoint_prefix_restore` | 8.693 / 8.679 s | 9.205 / 9.156 s | 54,648,832 B |

同一 run 中 RangeBlock 事件编码约 0.70–0.79 s，Zstd 5 压缩约 0.10–0.18 s；相比之下，认证哈希、历史状态回放和 checkpoint 前缀恢复占据主要 CPU/wall 时间。`hash_verification` 是下一轮恢复优化的首要测量对象；任何减少校验的候选都必须保留完整审计与独立恢复门槛。现有一轮数据不能证明这些阶段的变化在重复运行后仍稳定。

80% 文件族缩减门槛为 V8 的 20%（约 14.45 MB）。V14 与 V16 在该负载均差约 15.65/16.51 MB；即使消除全部 Locator 也不足以过线。应先压缩检查点冗余和 RangeBlock payload，再评估 Locator 的边际价值。

## 无成交负载的 RangeBlock compact-action 编码筛选（2026-12-04）

代码审计发现，现有 `_compact_submit_order_hex` 只在 `reference_trade_order_ids=True` 且当前块含成交记录时运行。`resting` 与 `cancel` 块没有成交，因此长订单 ID 和可从 payload 重建的 request hash 一直留在 V3 编码中。解码器已有紧凑 action 恢复能力，编码器却没有为这些块生成 V5/V6 候选。

在 Windows 本机用同一个 10,000-action、long-ID、resting SQLite 源文件做了筛选（源库 6,590,464 B，含 10,007 条时间线记录、无成交；Zstd 5、单次测量、FULL/DELETE）。RangeBlock 结果为：

| 编码 | timeline 压缩字节 | 原始 RangeBlock 字节 | 两块编码与内置往返校验耗时 |
|---|---:|---:|---:|
| V3 | 1,180,435 B | 1,637,303 B | 0.461 s |
| V5 | 819,942 B | 1,098,571 B | 1.009 s |

压缩 timeline 减少 **360,493 B（30.54%）**，未压缩范围 payload 减少 **538,732 B（32.90%）**。两个候选块都经 `build_range` 的逐行、类型精确往返验证，且另行与源 timeline 比较。V6 的省略 run_id 布局也有同样的无成交解码回归覆盖。完整参数、环境、hash 和限制见[机器可读筛选结果](no-trade-compact-action-screen-2026-12-04.json)。

这次筛选的候选编码耗时约为 V3 的 2.19 倍，表明保留与解码紧凑候选有额外 CPU 成本；该计时只包含两块构建和内部验证，不能代表端到端封存、恢复或服务延迟。未测 RSS、SQLite 整库文件族、事务提交或状态恢复，所以不会据此宣称生产性能改善。按 10k 字节差线性估算，100k 可节省约 3.60 MB；相对先前候选距 80% 门槛仍可能差约 0.49 MB，这只是筛选优先级估算。

实现保持 RangeBlock 版本号不变：无成交时，仅当 submit ID 确实被紧凑编码才生成 V5 候选；V6 以已有 submit payload 标记识别该变体。V5 与 V6 仍需在当前代码提交上通过 Windows/Linux 100k 的 `resting / long ID`、`cancel / long ID` 和完整矩阵；80% 文件族门槛、独立恢复、资源和吞吐须由认证报告共同判定。在认证完成前，这只是候选编码路径，不提升在线格式状态。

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

候选 V14 少 491,520 B；写入慢约 7.2%，恢复慢约 0.6%。V16 两种模式均为 2,473,984 B。候选峰值 RSS 241,528,832 B、采样工作区 12,964,866 B；缺少同轮默认模式的 RSS 对照，因此不对内存收益下结论。候选完整逻辑证据和独立恢复相等，源文件未变；marker 编码变化导致候选与 V8 的 chain head hash 不同，符合该实验设计。

这些数据只证明 10k 的编码路径和一次端到端恢复正确，不能证明 100k/百万性能、压缩率、并发安全、故障恢复或长期轮换。下一步是在同一提交、同一 runner、同一负载上交替运行默认与候选 100k；通过后再进入完整检查点轮换/损坏/强杀矩阵。候选在任何门槛通过前不得晋升。

## 运行与 CI 状态（2026-12-04 13:14 UTC）

- 质量 CI `c702f9f`：Ubuntu [47332140760](https://github.com/111ignore6/marketworld/actions/runs/47332140760) 与 Windows [47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987) 均成功。
- 跨平台 100k 定点归因 `c702f9f`：[47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 成功；仅覆盖 `resting / long-ID / Zstd 5`，不是完整 80 报告矩阵。
- 截至本节记录时间，修复版完整 100k workflow [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 与 [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 仍 queued；后续 [47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628) pending。此后 #47354746628 成功完成完整 40 格汇总；本节其余 CI 记录保留当时状态。旧 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 已结束，但汇总失败。本地严格重算仅用于完整观察其 80 份已生成报告，不能替代修复版 workflow 的通过状态。
- 上述 10k 检查点候选是本地 Windows 单次实验；在 100k 对照和故障生命周期检查完成前，不运行百万级候选认证或宣称正式采用。

## 本地回归与审查

- 当前候选实现的完整 Python suite：748 passed、44 skipped（115.71 s）；跳过项缺少可选的 `marketworld_block_kernel`、LMDB 或 RocksDB 依赖。
- 完成未知检查点版本号回归后，相关持久化/codec/认证汇总模块再跑：47 passed（44.67 s）。Ruff、154 个 source files 的 mypy、workflow YAML 解析与 `git diff --check` 通过。
- 独立 Spec 审查发现的 JSON `true`/`1` 相等风险已通过类型保留的递归比较和回归测试修复；Standards 审查提出的显式未知 magic 版本拒绝测试也已补上。审查确认本轮仍是 lab 候选，完整百万认证和检查点生命周期验收未完成。
- 本机为 Windows 10 / i5-13500H，测试前可用内存约 2.26 GiB；未在此机器上运行 100k/百万负载。本轮数据均为确定性合成 ID，工作流只上传 JSON 指标，不上传 SQLite 数据库、原始事件、令牌或密钥。


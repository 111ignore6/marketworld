# MarketWorld 当前状态审计（2026-12-04）

> **Current snapshot 2026-12-04 15:32 UTC:** this older report's detailed sections begin from a 13:14 UTC snapshot and have been superseded. Use the [latest phase audit](marketworld-phase-audit-2026-12-04.md) for the current branch, PR, CI, certification, resource and product status. Historical measurements below remain available as evidence tied to their original commits and runs.

本报告依据 2026-12-04 13:14 UTC 的开发分支、GitHub Actions 原始报告、PR 元数据、本机合成样本和仓库文档重建状态。它区分 100k 全量筛选、定点归因、百万级认证、候选实现和正式分支入口；实验结果不自动提升存储格式。当前分支仍是 `c702f9f`，本地包含检查点历史 ID 外置候选、对应恢复/汇总测试、手动认证参数和本文档更新，尚未提交。

## 1. 仓库、分支与 PR #6

- 当前分支为 `work/storage-next`；本地和远端 head 为 `c702f9fd4eeaecd09ae412bf564284c55655b310`。本轮候选实现和文档仍在本地未提交，提交后应以新 commit 的 CI 补齐验证。
- 最近提交依次为 `c702f9f`（现有筛选 workflow 增加手动弱单元诊断）、`6658aca`（V8/V14/V16 SQLite 对象页归因）、`d08eef8`（刷新认证快照）、`04124ea`（字典检查点基准重建生命周期回归）、`7ff706f`（修复 100k 汇总 runner 环境）。
- GitHub compare 显示 `work/storage-next` 相对当前 `main` ahead 904、behind 0。该比较说明提交关系，不表示已审查或应合并。
- [PR #6](https://github.com/111ignore6/marketworld/pull/6) 仍为 open/draft，head 为 `work/storage-next@c702f9f`，base 为 `work/timeline-layout-lab@89a63bd54e951221b07eb6823caa2fd181ab5434`，不是 `main`。当前 base→head 差异为 546 个提交、367 个文件、增加 127,880 行、删除 703 行。GitHub 报告可合并，只代表当前快照无冲突，不代表变更范围合理、架构验收通过或适合合并。
- PR #6 的 546 个提交覆盖面仍过宽，包含存储、恢复、Benchmark、文档等多个阶段。保留 Draft，不合并、不改写历史；等阶段 A/B 收敛后，依据依赖拆分成可独立验收的交付。当前没有改写 base/head。
- 最新质量 push/PR runs [47332140760](https://github.com/111ignore6/marketworld/actions/runs/47332140760) / [47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987) 在 `c702f9f` 的 Ubuntu/Windows 均成功；它们不是性能门。百万 run `47232304017` 基于更早的 `5ae2c8e`，只有 matched workload 的 4/8 格完整，不能代表当前 finalist 或五类 workload。
- `quality.yml` 原先只对 base=`main` 的 pull request 触发，而 PR #6 的 base 是 `work/timeline-layout-lab`；GitHub check-runs/statuses 均为空。已把该 base 加入质量 workflow 的 PR 过滤条件，并在 `a7dbd4c` 的 push/PR Windows、Ubuntu 检查中验证通过。

## 2. CI 与质量状态

| 工作流 | 真实状态 | 结论 |
|---|---|---|
| `quality`，run [47275871998](https://github.com/111ignore6/marketworld/actions/runs/47275871998)，commit `e08d724` | Ubuntu、Windows 均完成 | 每个平台 704 passed、46 optional skipped、1 warning。Rust 扩展、DuckDB 等可选能力未在这次质量作业中完整构建/运行；该结果不代表性能或百万认证。随后 `60d8be2` 是文档记录提交。 |
| `quality`，push/PR runs [47332140760](https://github.com/111ignore6/marketworld/actions/runs/47332140760) / [47332148987](https://github.com/111ignore6/marketworld/actions/runs/47332148987)，commit `c702f9f` | Ubuntu/Windows 均成功 | 验证的是 `c702f9f` 代码，不包含本轮尚未提交的 checkpoint-history lab；此前 `04124ea` 上两平台各 741 passed、46 skipped、1 warning。 |
| `quality`，runs [47282395606](https://github.com/111ignore6/marketworld/actions/runs/47282395606) / [47282403033](https://github.com/111ignore6/marketworld/actions/runs/47282403033)，commit `c93e8cf` | Ubuntu、Windows 均失败 | 新汇总模块的数值字段被 mypy 判定为返回 `Any`，未进入后续测试。`6686b76` 修正了类型收窄；其后的 `a7dbd4c` push/PR 质量作业已双平台通过。 |
| `online-storage-workload-screen`，run [47232879933](https://github.com/111ignore6/marketworld/actions/runs/47232879933)，commit `5ae2c8e` | 20 个矩阵任务完成；汇总任务失败 | 矩阵任务上传了全部 80 份报告，逐项 exact evidence 与 independent recovery 均通过。汇总器访问不存在的 `peak_rss_bytes`，实际报告字段为 `max_stage_peak_rss_bytes`，因此末尾出现 `KeyError`。没有证据表明矩阵恢复或输入一致性检查失败。对应字段修复与严格本地回放测试已完成；当前全矩阵改为同源 V14/V16 对照。 |
| `online-storage-workload-screen`，run [47282893130](https://github.com/111ignore6/marketworld/actions/runs/47282893130)，commit `6686b76` | 已取消 | 这是单测 V14 的过渡重跑；3 个 Ubuntu short 样本先完成，随后为切换到 V14/V16 同源对照而取消。汇总因其余样本缺失而失败，不属于候选恢复失败或完整矩阵结论。 |
| `online-storage-workload-screen`，run [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453)，commit `a7dbd4c` | 20 个矩阵任务成功，汇总 job 失败 | 80 份报告均完成同源写入、exact evidence 与独立恢复；汇总 runner 因未 checkout 源码、未设置 `PYTHONPATH` 而报 `ModuleNotFoundError: No module named 'marketworld'`。本地使用 schema v3 对 80 份原始报告完成严格汇总；失败的是 CI 汇总执行环境，矩阵证据没有缺失。 |
| `online-storage-workload-screen`，run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705)，commit `7d8bab7` | 根状态仍 queued | 使用旧汇总 job 定义；即使完成也不能验证 summary 修复，不取消旧任务。 |
| `online-storage-workload-screen`，run [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899)，commit `7ff706f` | pending | 已使用 checkout、Python 3.12 和 `PYTHONPATH=src` 修复；必须等完整 80 报告及 schema-v3 汇总成功，才能验证修复并用作百万 preflight。 |
| `online-storage-workload-screen`，手动诊断 run [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245)，commit `c702f9f` | Linux/Windows 两格成功；其余 18 格按定点模式跳过 | 100k `resting / long-ID / Zstd5`；V14/V16 完整文件族缩减仅 58.35%/57.16%。Linux 页归因显示 checkpoints 16.22 MB、sealed_blocks 13.24 MB、Locator 0.54 MB；Windows 无 dbstat。详见[归因报告](storage-attribution-focus-2026-12-04.md)。 |
| `zstd-lifecycle-screen`，run [47232303995](https://github.com/111ignore6/marketworld/actions/runs/47232303995)，commit `5ae2c8e` | Linux/Windows × short/long 四个任务成功 | Zstd 3/5/9/19 共 16 个配置、每个三次交替重复；100k durable actions，独立状态恢复、原始证据比对和输入不可变检查通过。完整指标已保存至 [Zstd 生命周期结果](zstd-lifecycle-screen-2026-12-04.json)。 |
| `online-storage-certification`，run [47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017)，commit `5ae2c8e` | 已完成，整体失败 | 这是 1,000,000 actions 的 matched 矩阵，仅覆盖 OS × short/long × Zstd 5/19 八格，并非五类 workload。4/8 格产出完整证书，另 4 格达到 120 分钟上限后取消；跨平台汇总因缺少四份报告失败。4 份证书中的六个候选均通过 exact evidence/state 检查，但 V10 都未达到 80% 完整文件族缩减；long-ID/Zstd19 中 V11/V15 也未达线，Ubuntu 该格工作区超过 1 GB。 |
| 百万级 V11/V12 migration，run [46997582132](https://github.com/111ignore6/marketworld/actions/runs/46997582132) | Windows、Ubuntu 成功 | 离线迁移达到短 ID 文件族门槛；它不认证百万级在线写入。 |
| 百万级外部锚定，run [47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063) | Windows、Ubuntu 成功 | V11/V12 完整锚定审计通过；不证明增量运行期的旧前缀不可变，也不覆盖在线写入、强杀及 V12 追加恢复。 |

汇总器使用实际发布的 `max_stage_peak_rss_bytes`，对缺字段或非数字指标直接失败；它不填零、不跳过样本、不降低 80 份报告完整性要求。commit `7ff706f` 已在汇总 job 增加 checkout、Python 3.12 和 `PYTHONPATH=src`；修复版全量 CI 仍 pending。commit `6658aca` 起，新报告在独立恢复计时之后追加 V8/V14/V16 SQLite 对象页分布，旧 80 份 artifact 没有这些字段。若 SQLite 无 `dbstat`，字段显式为 null。新手动诊断 run 单独汇总两个 OS 的弱单元，未改变完整 80 报告门槛。

## 3. 100k 五类 workload 筛选

最新可完整比较的 run 是 [47285505453](https://github.com/111ignore6/marketworld/actions/runs/47285505453)，代码 commit `a7dbd4c`。它覆盖 V14 fanout=8 与 V16 runless-row、SQLite DELETE/FULL、short/long ID、Linux/Windows、matched/resting/cancel/multi/mixed、Zstd 5/19；每组两轮反向顺序，共 80 份报告。每份报告至少 100k durable actions。全部报告的 source hash、状态指纹、原始证据和独立恢复均一致；空间按同一 V8 源的完整文件族计算。CI 汇总 job 因执行环境配置失败，以下数据是对下载原始报告用 schema v3 完整重算，不代表该 GitHub run 整体成功。

下表给出 40 个验收单元的压缩率。每行的 Linux/Windows 数值相同；分别列出以确认两个平台均有报告。任一候选值低于 80% 即该平台单元未通过。

| Workload | ID | Codec | Linux V14 | Linux V16 | Windows V14 | Windows V16 |
|---|---|---|---:|---:|---:|---:|
| matched | short | Zstd 5 | 85.28% | 82.60% | 85.28% | 82.60% |
| matched | short | Zstd 19 | 86.49% | 83.81% | 86.49% | 83.81% |
| matched | long | Zstd 5 | 81.11% | 79.83% | 81.11% | 79.83% |
| matched | long | Zstd 19 | 81.14% | 79.86% | 81.14% | 79.86% |
| resting | short | Zstd 5 | 79.81% | 76.84% | 79.81% | 76.84% |
| resting | short | Zstd 19 | 81.22% | 78.24% | 81.22% | 78.24% |
| resting | long | Zstd 5 | 58.35% | 57.16% | 58.35% | 57.16% |
| resting | long | Zstd 19 | 60.10% | 58.92% | 60.10% | 58.92% |
| cancel | short | Zstd 5 | 85.53% | 82.96% | 85.53% | 82.96% |
| cancel | short | Zstd 19 | 86.31% | 83.74% | 86.31% | 83.74% |
| cancel | long | Zstd 5 | 76.07% | 74.70% | 76.07% | 74.70% |
| cancel | long | Zstd 19 | 77.33% | 75.96% | 77.33% | 75.96% |
| multi | short | Zstd 5 | 85.22% | 82.54% | 85.22% | 82.54% |
| multi | short | Zstd 19 | 86.49% | 83.81% | 86.49% | 83.81% |
| multi | long | Zstd 5 | 80.88% | 79.63% | 80.88% | 79.63% |
| multi | long | Zstd 19 | 81.14% | 79.86% | 81.14% | 79.86% |
| mixed | short | Zstd 5 | 83.62% | 80.95% | 83.62% | 80.95% |
| mixed | short | Zstd 19 | 84.43% | 81.75% | 84.43% | 81.75% |
| mixed | long | Zstd 5 | 77.77% | 76.44% | 77.77% | 76.44% |
| mixed | long | Zstd 19 | 77.80% | 76.48% | 77.80% | 76.48% |

按每组两轮中位数汇总，再对 40 个 OS/workload/ID/codec 组取中位数：V14 有 14/40 单元低于 80%，整体中位缩减 81.14%，中位完整文件族 9,134,080 B；V16 有 24/40 单元低于 80%，整体中位缩减 79.85%，中位文件族 9,977,856 B。最弱单元均为 Linux / resting / long-ID / Zstd 5：V14 58.35%，V16 57.16%。V14 中位吞吐为 7,126.9 actions/s、交易 1,592.6 trades/s、写入 14.03 s、封存 28.62 s、独立恢复 9.58 s；group-commit P50/P95/P99 为 34.91/47.89/91.16 ms。V16 对应 9,050.4 actions/s、1,745.5 trades/s、11.08 s、21.57 s、8.78 s 和 26.23/35.67/75.22 ms。V14 的文件更小，V16 的吞吐、封存、恢复和组提交延迟更好；两者都未逐单元达到空间验收线。每格的文件族、阶段 Profile、RSS、工作区与指标样本在[可追溯汇总 JSON](online-storage-workload-screen-2026-12-04.json)中。

原始阶段记录的最大进程 RSS 为 2,062,671,872 B，发生于 Windows / resting / long-ID / Zstd 5 的 V8 源生成阶段；最大采样工作区为 158,355,158 B，发生于同一单元的 V14 在线阶段。100k screen 的工作区没有超过 1 GB，但这是采样文件大小，不是进程 RSS，也不能代表百万负载峰值。屏幕每单元仅两轮，cancel short 的 Linux P95/P99 在重复和 codec 间波动较大，尾延迟仍需更多重复。

空间失败的量级：100k resting / long-ID / Zstd 5 的 V8 文件族为 72,265,728 B，80% 门槛最多 14,453,145 B；完整筛选中的 V14 中位 30,097,408 B，V16 中位 30,957,568 B。筛选 artifact 本身不带 dbstat；仓库已有的 Windows 同负载本机复建将 V14 28,831,744 B 分解为 checkpoints 16,224,256 B、sealed_blocks 11,976,704 B、Locator 544,768 B。一次注入式检查点实验将文件降至 24,961,024 B，仍超过 80% 上限约 10.51 MB，且未通过完整格式/故障认证。新跨平台定点 run [47332151245](https://github.com/111ignore6/marketworld/actions/runs/47332151245) 用当前认证 runner 复核 V8/V14/V16 页分布；参见[归因报告](storage-attribution-focus-2026-12-04.md)。

## 4. 百万级在线候选：已完成部分和失败项

现有百万 workflow 只跑 matched workload、六个 Locator/存储候选、短/长 ID 和 Zstd 5/19。run `47232304017` 基于 `5ae2c8e`，最终仅留下四个完整格；其它四格达到 120 分钟上限并取消，因此总体认证失败，不能外推为当前 V14/V16 finalist 或五类 workload 的完整矩阵认证。

| 已完成样本 | 候选 | 文件族缩减 | 独立恢复 | 写入吞吐 | 工作区峰值 |
|---|---|---:|---:|---:|---:|
| Ubuntu / short / Zstd19 | V14 | 86.87% | 78.80 s | 8,318 actions/s | 571 MB |
| Ubuntu / short / Zstd19 | V16 | 84.22% | 74.53 s | 10,615 actions/s | 571 MB |
| Ubuntu / short / Zstd5 | V14 | 85.65% | 79.34 s | 8,239 actions/s | 578 MB |
| Ubuntu / short / Zstd5 | V16 | 83.00% | 74.92 s | 10,616 actions/s | 578 MB |
| Windows / short / Zstd5 | V14 | 85.65% | 105.80 s | 6,583 actions/s | 576 MB |
| Windows / short / Zstd5 | V16 | 83.00% | 103.52 s | 7,711 actions/s | 576 MB |
| Ubuntu / long / Zstd19 | V14 | 81.36% | 108.87 s | 7,142 actions/s | 1,189 MB（失败） |
| Ubuntu / long / Zstd19 | V16 | 80.08% | 104.66 s | 8,611 actions/s | 1,189 MB（失败） |

上述八行仅列 V14/V16；4 份已完成证书中的六个候选恢复均 exact，但 V10 都没有达到 80%。long-ID/Zstd19 的 V11、V15 也未达到 80%；V13/V14 达到约 81.35%，V16 仅以 80.08% 通过。Windows short/Zstd5 的 V8 生成阶段报告 RSS 达 13.23 GB；在线候选阶段约 1.52–1.60 GB。该高峰来自独立 V8 源生成进程，不应归到 V14/V16 候选自身，但它是真实资源风险。

Ubuntu / long-ID / Zstd19 的证书给出了具体资源拆分：V8 源文件族 669,798,400 B；`generate-v8` 峰值 RSS 约 2.08 GiB、工作区约 0.62 GiB；`online-v14` 峰值 RSS 约 1.53 GiB、工作区 1,031,412,076 B；`online-v16` 峰值 RSS 约 1.53 GiB、工作区 1,188,749,852 B。两候选在线阶段采样的 SQLite sidecar 峰值约 123.7 MiB / 132.6 MiB；V16 认证还保留 V15 文件用于直接对照。门槛按完整认证根目录计算，两个候选阶段都超 1,000,000,000 B，V16 超约 189 MB。不能把它解释成单次恢复所需内存。

同一证书的分阶段 Profile 显示，V14 在线路径 `state_replay` 累计约 210.9 秒、`hash_verification` 约 328.1 秒、`checkpoint_prefix_restore` 约 99.3 秒；这些是多次嵌套阶段调用的累计时间，不能相加为单次恢复时间。V14 的恢复单项约 108.9 秒。后续恢复优化应优先减少历史重放和重复完整哈希链扫描，并保留完整审计与最终独立恢复。

### V14 与 V16 的取舍

- 本地 Windows、100k matched long-ID、两轮交替实验：[完整报告](storage-lab-v14-v16-100k-windows-2026-12-04.json)。V14 文件族 12,644,352 B、缩减 81.11%、吞吐 6,386 actions/s、独立恢复 10.639 s；V16 为 13,500,416 B、缩减 79.83%、吞吐 7,548 actions/s、恢复 10.062 s。V16 吞吐约快 18.2%、恢复约快 5.4%，文件族大约多 6.8%；两者在线峰值 RSS 均约 0.27 GB、workspace 约 0.12 GB，均 exact。
- 部分百万 matched 样本保持相同取舍：V14 更省文件，V16 写入吞吐较高、恢复稍快。短 ID 两者均过 80%；long-ID/Zstd19 中 V16 仅余 0.08 个百分点空间余量，且 workspace 超标。当前证据不支持宣布任一格式为普遍胜者。
- 同一 Ubuntu / 1m matched / long-ID / Zstd19 证书还验证了 Locator 累计写放大：V13 二叉合并累计编码 50,499,720 B、最终 Locator 5,724,794 B，约 8.82×；V14 八路合并累计编码 19,570,080 B、最终 Locator 5,603,850 B，约 3.49×，累计写入量下降约 60%。V14 相对 V13 写入吞吐低约 9%，最终文件族相近。该结果支持继续保留 V14 fanout=8 作为候选，仍需用完整跨平台和 workload 矩阵复核。
- `online-v14` 在该百万样本的完整封存约 380.6 秒、写入约 140.0 秒、独立恢复约 108.9 秒、吞吐约 7,142 actions/s；V16 对应约 341.1 秒、116.1 秒、104.7 秒、8,611 actions/s。单格显示 V16 更快、V14 更省空间，不能代替重复交替实验。
- 先以 100k 全矩阵筛选，再完成五类 workload 的百万级 finalist 认证。V14/V16 的百万测试必须复用同源数据并保留 durability、完全恢复、workspace 和 P95/P99 门槛。

## 5. Zstandard 生命周期比较与恢复瓶颈

Zstd workflow 使用相同 100k matched 数据、SQLite DELETE/FULL、每格三次交替运行，比较 3/5/9/19。所有 16 个 OS/ID/codec 组合的原始证据、输入不可变与独立恢复检查通过。

| ID | Level | 文件族中位数 | Seal 墙钟范围 | Restore 墙钟范围 | 完整 seal+restore 墙钟范围 | 压缩 CPU 范围 |
|---|---|---:|---:|---:|---:|---:|
| short | 3 | 4.80 MB | 10.82–12.17 s | 12.37–13.79 s | 23.19–25.98 s | 0.08–0.16 s |
| short | 5 | 4.80 MB | 10.86–12.20 s | 12.51–13.70 s | 23.48–25.94 s | 0.15–0.22 s |
| short | 9 | 4.80 MB | 11.06–12.50 s | 12.39–13.77 s | 23.44–26.27 s | 0.31–0.52 s |
| short | 19 | 4.40 MB | 16.77–20.09 s | 12.45–13.76 s | 29.28–33.85 s | 5.97–7.86 s |
| long | 3 | 12.67 MB | 12.70–14.05 s | 12.34–13.11 s | 25.00–27.16 s | 0.16–0.30 s |
| long | 5 | 12.67 MB | 12.75–14.23 s | 12.37–13.06 s | 25.12–27.27 s | 0.23–0.45 s |
| long | 9 | 12.67 MB | 13.18–14.60 s | 12.42–13.18 s | 25.67–27.78 s | 0.48–0.86 s |
| long | 19 | 12.67 MB | 19.25–22.29 s | 12.48–13.20 s | 31.73–35.57 s | 6.62–8.55 s |

Level 19 对 short ID 文件族减少约 8.3%，但完整周期慢约 26–30%；对 long ID 文件族没有可见减少，完整周期慢约 27–31%。恢复解压约为数十毫秒且不同级别相近。100k profile 中主要恢复开销仍为 `state_replay`（约 13 秒）和历史哈希验证（约 5–6 秒）；这两个阶段计时有嵌套，不可求和。解压、外键和 integrity check 占比很小。当前证据支持将 Zstd 3/5 保留为在线优先候选、19 仅作为冷归档候选继续比较；在完整百万同口径测试前，不改变正式默认。

更多单轮/重复、CPU、RSS、workspace、分阶段解码和审计指标见[完整 Zstd 汇总](zstd-lifecycle-screen-2026-12-04.json)。另见[认证检查点与恢复瓶颈研究](recovery-authenticated-checkpoint-research-2026-12-04.md)：认证检查点、紧凑 journal 快照仍处于研究阶段，不能声称已将恢复降为后缀成本。

## 6. 检查点生命周期与认证边界

- Zstandard dictionary checkpoint 位于 `checkpoint_dictionary_lab.py`，仍是隔离 codec 候选；没有接入 SQLite 正式 checkpoint schema/恢复器。当前 codec 测试覆盖往返、错误 base 序号/哈希/内容、截断/多余 frame、非法 sequence 和缺失可选依赖。
- SQLite 正式 checkpoint 生命周期保留最近两份 blob、永久 timeline marker，并按 latest → previous → full replay 回退。commit `04124ea` 的隔离测试覆盖五个字典相关检查点：提交后进程退出、损坏最新、完整基准轮换、损坏的中间检查点、最新字典基准丢失后的完整重放、显式重建完整基准、以新基准恢复新字典检查点及最新损坏时退回新基准。Windows 本地 `tests/test_checkpoint_persistence.py` 为 13 passed、Ruff 通过；最新双平台质量 CI 741 passed/46 skipped。该测试只验证实验候选生命周期，不构成生产恢复性能认证。
- 测试中的基准重建由隔离测试显式触发，尚未实现成自动、事务安全的正式字典轮换策略。丢失基准的旧字典 checkpoint 仍必须拒绝解码并由完整时间线兜底；这验证正确性，不代表恢复加速。
- 当前 100k dictionary 实验文件族为 17,076,224 B，对同源 V8 的减少为 76.37%，仍未达到 80%；候选恢复约慢 4.5%，RSS 低约 26%。不升级格式或默认恢复路径。

## 7. 代码、架构与文档定位

当前实际入口已经是 `src/marketworld/cli.py` 转发到 V10 operator，`src/marketworld/api/app.py` 将 V10 作为正常服务后端。因此统一定位为：

1. **V8**：正确性、兼容、迁移与回归基线。
2. **V10**：`work/storage-next` 的正常 CLI/HTTP 开发后端；release certification 尚未完成。
3. **V14/V16**：在线存储候选；不得标成正式默认。
4. **SQLite**：当前唯一权威事务存储；外部锚点文件/令牌不构成第二数据库。

此前 README 和 `project-status.md` 的当前摘要与活动入口表述不一致；当前 README、project status、roadmap、storage-next、architecture 的开头已统一 V8/V10/V14/V16 定位。storage-next 与 project-status 中带日期的旧实验快照保留原文，并明确当前状态以本审计为准。

减少存储目标一律相对同源 **V8 完整文件族**（数据库及 SQLite sidecar）计算。“V10 文件约小 11.9%”来自独立 100k 长 ID 的布局候选比较，不能理解为达到了相对 V8 缩小 80%；当前在线 V10 在已完成百万报告中仍是约 76–77% 的缩减。继续把 run-slot/locator 编码、RangeBlock 列布局和检查点空间优化纳入计划，验收线保持 80%，并同时报告恢复、延迟和工作区。

## 8. Benchmark 产品主体

存储之外已有可复用基础，但产品尚未完成：

- **市场与场景**：确定性撮合、账户/会计账本、多标的、逻辑时钟和版本化合成场景已存在；市场状态族、突发事件、流动性/波动率调度、可信度不同的信息源与校准市场机制仍不完整。30 天压缩到约 1 小时尚无端到端验收数据。
- **Agent 接口与公平性**：HTTP 网关、JSONL 进程控制、订单/撤单与反馈已有原型；稳定 SDK、独立身份/状态协议、进程树与资源限制仍需完善。当前 Batch runner 将参赛进程的 `cwd` 设为 `trial/agent`，同级 `trial/world` 存放 `manifest.json`、SQLite 和报告；没有操作系统沙箱，子进程也继承父环境。参赛进程可尝试 `../world/manifest.json` 读取 seed/隐藏事件，或检查环境变量。代码和报告已明确说明它不是安全沙箱，因此目前只适用于受信任命令；不得用于不可信参赛者或公开排行榜。公开评测前必须实现并验证 Windows/Linux 隔离（文件、环境、网络、进程树、CPU/内存配额），并加入越权读取和逃逸测试。不得限制参赛者内部的模型、Harness、工具或子代理。
- **实验管理**：独立 seed/entrant 批量运行和明确失败结果已具备；断点恢复、配额、公平顺序平衡和完整来源追踪未闭环。
- **评价**：收益、风险等独立指标存在；跨市场状态稳健性、资源/执行效率的标准评分、反泄漏和官方排行榜仍未完成。
- **交付**：CLI、API 文档和示例已经存在；下载即用的端到端 Demo、稳定参赛协议、结果查看/排行榜和部署指南尚未形成产品验收。

存储认证达到明确验收线后，应转移研发重心到上述 Benchmark 产品。无需在 storage gate 未通过时并行扩建新的 V17+ 存储版本，也不必等所有压缩/Locator 的理论极限都验证后再做稳定 API 与 Demo。

## 9. 下一步执行与验收

1. **Stage A — 完成审计与认证**：当前提交 `04124ea` 的 Windows/Ubuntu 质量门通过。100k 汇总修复已提交；旧 run `47305697705` 仍占用同 workflow 并发组，修复版 `47326695899` pending。要求其 20 个矩阵任务和汇总任务全部成功；当前 80 份报告只能用于筛选分析，V14/V16 都未逐单元达到空间目标。之后先定位 resting/long-ID 文件大小缺口，再选择候选并完成百万级 workload/ID/平台/压缩级别认证。上一轮百万 matched 的 4/8 完整报告和 4 个超时格均保留；工作区、RSS、完整文件族、尾延迟或 exact restore 任一不满足，都如实标记失败。
2. **Stage B — 恢复与收敛**：按完整生命周期补齐 checkpoint rotation/fault matrix；以 SQLite 唯一事务库复用 HMAC/MMR，隔离试验认证检查点和 journal 快照，比较完整历史审计、认证后缀恢复和最终独立恢复的周期成本；据结果收敛格式并删减重复代码。未达到百万恢复显著改善及跨平台中断验收前不接入默认恢复。
3. **Stage C — Benchmark 交付**：在存储读写/恢复接口稳定后，先实现可审查的跨平台参赛进程沙箱，阻断对 manifest、seed、future events、数据库、父环境及外网的越权访问；再闭合参赛 HTTP/JSONL SDK 协议、确定性多场景和独立实验运行，最后补复现报告、多维评价与排行榜及下载即用 Demo。

## 10. 隐私与证据范围

本次纳入 Git 的新增基准数据均来自仓库内生成的合成市场；机器报告记录哈希和资源数字，没有提交本地 SQLite 数据库、人工交易记录、API 凭证、外部 HMAC 密钥或 token。远端 workflow 上传的 artifact 仅用于报告分析，密钥/令牌不在其中。远端仓库操作只提交到 `work/storage-next`，没有合并 PR #6 或 `main`。

## 11. V14/V16 百万级 finalist runner 更新（本地验收通过，远端待验收）

为避免在 100k 筛选后仍重复运行不再参与选择的历史 arm，百万级认证器保留原六候选默认模式，并增加显式 `--finalist-pair` 模式，恰好对 V14/V16 使用同一份 V8 输入。每个入选候选仍须独立满足完整文件族不高于 V8 的 20%、exact independent state/evidence recovery、V8 源字节不变及采样工作区不超过 1,000,000,000 B；模式只改变认证范围，不放宽单候选门槛。

`online-storage-certification` 工作流新增 finalist/all-arms 与五种 workload 的手动参数，并要求用户提供 screen run ID。预检模块校验 GitHub run 的 workflow path/id、分支、完成状态和成功结论，确认 screen commit 是当前代码的祖先，并拒绝完整 `src/marketworld`、`native`、两份认证 workflow 或依赖配置变化。旧 screen 若早于预检模块则直接拒绝，要求在当前代码上重新跑完整 100k 矩阵；这样候选选择、测量、门槛、汇总和前置校验都由同一源码提交固定。百万级 CLI 也会自行校验 screen run，并把内存中的验证证明传入认证 API；GitHub token 在 worker 启动前从环境移除。跨平台汇总器从每份报告重新计算完整文件族 80% 和 workspace 1,000,000,000 B 门槛，不只依赖报告内的 gate 布尔值。run ID 写入每份报告，汇总时再逐份核对。

本地验收：认证 runner 与 request resolver 目标测试为 **45 passed**；全套为 **743 passed、44 skipped（115.27 秒）**，跳过项因可选 `marketworld_block_kernel`、LMDB 和 Rocksdict 未安装。全仓 Ruff、Mypy、两份 workflow 的 YAML/Bash 与内嵌 Python 静态检查、`git diff --check` 均通过。提交 `7d8bab7` 已推送；GitHub quality run [47304931338](https://github.com/111ignore6/marketworld/actions/runs/47304931338) 的 Linux、Windows job 均通过。Actions 同时发出 `checkout@v4` / `setup-python@v5` Node 20 runtime deprecation 提示，不影响本次结果。

100k 全矩阵 run `47285505453`（[GitHub Actions](https://github.com/111ignore6/marketworld/actions/runs/47285505453)）的 20 个 workload job 全部成功，上传 80 份报告；汇总 job 因缺少源码 checkout/PYTHONPATH 失败。schema v3 本地汇总已保存至本报告链接 JSON。旧筛选 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 使用修复汇总工作流之前的提交；截至 11:49 UTC 有 3 格完成、2 格运行、15 格排队，最终不能验证汇总修复。修复已在 `7ff706f` 提交，固定工作流的 run [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 已触发但 pending，受旧 run 的同 workflow 并发组阻塞。`04124ea` 只增加检查点测试和文档，没有改动 100k 测量源码。当前没有启动新的百万认证。此前单独检查的 Ubuntu / short ID / resting / Zstd19 / 第 1 轮样本中，同源 V8 文件族为 27,955,200 B，V14 为 5,251,072 B（减少 81.22%、9,615 actions/s、恢复 9.85 s），V16 为 6,082,560 B（减少 78.24%、13,184 actions/s、恢复 9.13 s）。该样本不能代替完整矩阵，也不能用于架构定型。此 runner 变更本身不改变 V8/V10/V14/V16 的正式发布定位。

## 12. 远端仓库快照（`04124ea`，2026-12-04 11:49 UTC）

- `work/storage-next` 当前远端 HEAD 为 `04124ead04d8db4b42a97374f9d9ac3be9d79b1d`，相对 `main` ahead 901、behind 0。该分支关系不构成合并建议。
- PR #6 仍为 open/draft、未合并；head 为 `work/storage-next@04124ea`，base 为 `work/timeline-layout-lab@89a63bd54e951221b07eb6823caa2fd181ab5434`。GitHub 显示 543 commits、367 files、127,681 additions、703 deletions 和 mergeable。它跨越多个阶段；mergeable 只表示 GitHub 当前未检测到合并冲突，本轮没有合并 PR 或改动 `main`。
- 当前 head 的质量 push/PR runs [47327729477](https://github.com/111ignore6/marketworld/actions/runs/47327729477) / [47327737783](https://github.com/111ignore6/marketworld/actions/runs/47327737783) 已在 Linux、Windows 均通过，分别为 741 passed、46 skipped、1 warning。修复版 100k run [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 仍 pending；旧 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 尚未完成。百万认证仍未启动。

## 13. 当前状态复核（`70a1fae`，2026-12-04 14:08 UTC）

本节是本次重新核查后的最新状态；前面各节保留当时的证据快照。远端分支、运行状态和 PR 统计均于本时段从 GitHub 实际读取。当前提交只增加检查点历史轮换、损坏回退和异常退出测试；它没有改变候选实现或测量代码。

### 仓库与 PR #6

- `work/storage-next` 本地与远端 HEAD 为 `70a1fae738e90207568bda8fef0090da0cfe261c`，工作区在核查起点干净。最近提交为 `70a1fae`、`54009be`、`c702f9f`。
- PR #6 仍是 Open/Draft，base `work/timeline-layout-lab@89a63bd54e951221b07eb6823caa2fd181ab5434`，head `work/storage-next@70a1fae738e90207568bda8fef0090da0cfe261c`。GitHub 当前显示 **548 commits、368 files、+128,569/-703 行**；开发分支相对 `main` ahead 906、behind 0。提交历史和文件范围仍过宽，未合并、未改写或改动 main。

### 真实 CI 状态

- 当前 head 的 Linux 质量 run [47345804600](https://github.com/111ignore6/marketworld/actions/runs/47345804600) 与 Windows run [47345797048](https://github.com/111ignore6/marketworld/actions/runs/47345797048) 均成功；本地完整 suite 为 748 passed、44 optional skipped。质量 CI 不构成百万存储认证。
- 默认 focused 100k 基准 run [47342604178](https://github.com/111ignore6/marketworld/actions/runs/47342604178) 与首轮检查点候选 [47344175272](https://github.com/111ignore6/marketworld/actions/runs/47344175272) 成功。第二轮候选 [47346416571](https://github.com/111ignore6/marketworld/actions/runs/47346416571) 也在 Linux/Windows 完成且 summary job 成功。
- 反向配对的第二轮默认布局 run [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576) 已在 Linux/Windows 完成，结论 success，包含默认 V14/V16 文件诊断和独立恢复结果。
- 旧全矩阵 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 正在运行旧汇总逻辑；修复汇总环境的 [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 仍排队。两者均未取消。它们均不能验证 2026-12-04 当前 `70a1fae` 的完整 100k 矩阵。
- 百万 finalist 旧 run [47232304017](https://github.com/111ignore6/marketworld/actions/runs/47232304017) 只有 matched 的 4/8 单元完成，另有超时和 long-ID Linux workspace 超 1 GB；当前没有五类 workload 的完整百万候选认证。

### 100k 检查点候选复测

比较固定为 100k durable actions、`resting / long identifiers / Zstd 5 / DELETE-FULL`、同一 V8 source head hash `2aa9d04d090dab095838b237cc94b3f9526ba70e8712f7e0967823f52f8055d0`。两轮候选 V14 在 Linux 与 Windows 的文件族均为 **18,550,784 B**；默认 V14 为 **30,097,408 B**，V8 为 **72,265,728 B**。因此候选比默认 V14 小 **38.36%**，相对 V8 只减少 **74.33%**，比 80% 目标上限 **14,453,145 B** 多 **4,097,639 B**。V16 保持 **30,957,568 B / 57.16%**。

Linux `dbstat` 中候选 V14 的 checkpoints 为 **4,689,920 B**、sealed_blocks 为 **13,242,368 B**、8-way Locator segments 为 **544,768 B**；相同负载默认 V14 checkpoints 为 **16,224,256 B**。候选的文件减少来自历史 `seen_order_ids` 从检查点中移除并由认证历史重建；Locator 和事件块大小没有变化。Windows SQLite 构建没有 `dbstat`，保留 null。

候选两轮的顶层 exact semantic evidence、候选完整链验证、独立 V8 状态匹配及源字节不变均通过。V14 的 `exact_raw_evidence_match=false` 是该实验格式改变 checkpoint marker/链哈希后的预期；V16 原始证据匹配为 true。候选仍是隔离格式，不得晋升为正式 schema。

单次运行计时没有表现出稳定的恢复或吞吐收益：首轮候选 Linux/Windows 的 V14 写入为 18.12/29.64 s、封存 25.70/31.43 s、恢复 13.03/15.30 s；第二轮为 17.84/22.69 s、25.59/27.64 s、13.05/14.95 s。相同平台的首轮默认 V14 写入为 16.48/16.36 s、封存 20.19/21.08 s、恢复 9.59/10.61 s；反向配对默认布局为 Linux 10.02/13.92/6.77 s、Windows 26.78/27.77/13.51 s。V16 的 Linux 写入从首轮 16.79 s 到第二轮 7.77 s，Windows 从 14.28 s 到 21.62 s，尽管其布局不变，进一步显示托管运行器和平台波动。计时差异也不能单独归咎于候选布局；尚需更严格的隔离重复，当前不据此判定架构速度排序。

候选全阶段最大 RSS 包含 V8 源生成，Linux 约 535 MB、Windows 约 2.07 GB，不能归因给候选。候选采样工作区约 142 MB / 124–128 MB，低于 1 GB 门槛；这是采样文件工作区，不等同进程 RSS。四次 focused run 的逐平台、逐候选数值与证据门状态保存在[机器可读报告](checkpoint-history-focused-2026-12-04.json)。

此前“V10 文件约小 11.9%”是 100k 长 ID 隔离 run-slot 布局候选与其 V10 对照的差异，不是相对 V8 完整文件族缩小 80% 的结果。所有存储缩减率均以同源 V8 完整文件族计算。

### 100k Zstandard 重复筛选

本地文件 [zstd-lifecycle-long-100k-2026-12-04.json](zstd-lifecycle-long-100k-2026-12-04.json) 保留了另一组相同 V8 source 的五轮交替数据：100k durable actions、50k fills、长 ID、V14 8-way、RangeBlock V5、Windows 10 / Python 3.12、DELETE/FULL。V14 的 Zstd 3/5/9/19 文件中位数分别为 12,988,416 / 12,800,000 / 12,673,024 / 12,673,024 B；完整封存与恢复墙钟分别为 21.38 / 21.39 / 21.83 / 29.06 s，恢复为 10.22 / 10.21 / 10.21 / 10.32 s。Zstd 5 在该 matched 样本下接近 Zstd 19 的空间，完整成本约快 26%；该结果只覆盖单平台 matched workload，不能代表 resting 或跨平台默认选择。

### 架构与交付状态

- V8 为正确性/兼容参考；V10 为 `work/storage-next` CLI/HTTP 开发路由，尚无 release/migration 认证；V14/V16 和 checkpoint-history 均为候选。PR #6 保持 Draft。
- dictionary checkpoint 已通过若干轮换、损坏、基准清理/重建和强制退出回归，但缺少正式格式的跨平台全生命周期、百万规模和快速恢复验收；完整历史重放回退正确性不能当作快速恢复通过。
- Stage A 仍未通过：完整 100k clean aggregate 未在当前 head 验收，80% 失败单元未收敛，百万候选矩阵不完整。Stage B 的认证检查点研究不得跳过完整审计；Stage C 仍需受信任 entrant 原型之外的 Windows/Linux OS 隔离、稳定 SDK、可恢复批量实验和可复现排行榜。

## 14. 当前分支提交与完整筛选队列（`1e27b91`，2026-12-04 14:12 UTC）

- 当前 `work/storage-next` head 为 `1e27b910e82930831f7cc91d1b21b5693fd72b49`。该提交只更新报告、可追溯的合成指标 JSON 和完整矩阵请求文件；与 70a1fae 比较，未修改运行时代码。
- PR #6 为 Open/Draft，base 仍是 `work/timeline-layout-lab`；head 已更新为 `1e27b91`。GitHub 当前显示 **549 commits、369 files、+129,149/-703 行**；分支相对 `main` ahead 907、behind 0。没有执行 merge、rebase、retarget 或 main 写入。
- 当前 head 的完整五类 × 双 ID × 双平台 100k 筛选 [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 已由 push 请求触发，状态 **queued**。它会验证 20 个 workload jobs、80 份报告和 schema-v3 aggregate，并保留未过空间/资源门的单元。
- 更早的 run [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 仍占用筛选并发组：当前根状态显示 queued，Windows long/matched 与 long/resting 单元正在执行，long/cancel 也已 active，其余 long workload 排队。修复版 [47326695899](https://github.com/111ignore6/marketworld/actions/runs/47326695899) 仍 pending。三个完整矩阵都保留；未取消旧 run。
- 提交 `1e27b91` 的质量 push/PR runs [47351569822](https://github.com/111ignore6/marketworld/actions/runs/47351569822) 和 [47351581175](https://github.com/111ignore6/marketworld/actions/runs/47351581175) 当时均为 in progress；`70a1fae` 的双平台质量 runs 已成功。新 100k run 尚无性能/空间结论。
- [focused JSON 报告](checkpoint-history-focused-2026-12-04.json)包括四个跨平台 focused run、八份候选报告的文件族、写入、封存、恢复、尾延迟、RSS/工作区与证据状态；只含合成 workload 指纹和数值，没有数据库、事件 payload 或凭证。原始 SQLite 留在本地临时目录。

下一步先跟进新 full-screen run 与 quality CI。若 clean aggregate 正常完成，按原严格门槛复核每个 workload 的失败单元和剩余文件大小；80% 门槛、恢复正确性或资源门任一未通过，V14/V16 均继续保持候选。完成 100k 归因和候选筛选后，再决定百万认证范围；不重复启动现有队列已覆盖的矩阵。

## 15. 无成交 RangeBlock 编码修复与当前 head 认证（2026-12-04 14:38 UTC）

### 实际改动与本地验证

- 提交 `874067fa01f49007a0aa7bfd2dfe19408bd219ca` 已推送到 `work/storage-next`。`sealed_range.py` 现在会为无成交但含可紧凑 submit-order ID 的范围构造 V5 候选；V6 单 Run 省略 run_id 布局也支持该无成交变体。版本号、源 SQLite 格式和权威存储没有变化。
- 新增测试验证 resting/long-ID 范围在 V5 与 V6 的原始值、Python 类型和源时间线完全一致；既有有成交 V5/V6 路径保持通过。
- 本地 `.venv` 全 suite：**754 passed、40 skipped、1 warning，144.88 s**；Ruff、修改文件的 mypy 和 `git diff --check` 通过。跳过项均因可选 `marketworld_block_kernel` 没有安装；一个 warning 来自 Starlette TestClient 对 `httpx` 的弃用提示。
- 单机 Windows 筛选使用同一份 10,000-action、long-ID、resting、Zstd 5、FULL/DELETE 的源 SQLite（10,007 条时间线记录、0 成交），以 8,192 行切成两块。V3/V5 的 timeline 压缩量分别为 **1,180,435/819,942 B**（减少 **30.54%**）；未压缩范围 payload 分别为 **1,637,303/1,098,571 B**（减少 **32.90%**）。两种布局均由 `build_range` 内部逐行类型精确往返校验。构建加校验耗时为 **0.461/1.009 s**，候选约慢 2.19 倍；这是范围构建小样本，未测恢复整库、事务提交或 RSS。
- 参数、运行环境、合成源库 SHA-256、字节统计和限制已写入[机器可读报告](no-trade-compact-action-screen-2026-12-04.json)，报告不包含 SQLite 数据库或原始事件。
- 若按该字节差线性估算到 100k，范围编码约少 3.60 MB，先前候选距 80% 文件族上限仍可能剩约 0.49 MB。此数只用于排优先级，不能替代整库实测。V5 压缩运行增加的 CPU 成本也必须纳入全生命周期判断。

### GitHub 当前状态

- 当前分支 HEAD 与 `origin/work/storage-next` 一致，工作区干净。PR #6 为 Open/Draft、未合并，base `work/timeline-layout-lab`；当前为 **551 commits、369 files、+129,246/-703 行**。没有改写历史、合并 PR、改 base 或写入 main。
- 当前代码质量 push run [47354746591](https://github.com/111ignore6/marketworld/actions/runs/47354746591) 成功；包含同一代码和审计更新的 PR run [47355061462](https://github.com/111ignore6/marketworld/actions/runs/47355061462) 也成功。质量通过仅证明 CI 回归，不代表存储认证通过。
- 当前代码 head 的完整 Windows/Linux 100k matrix [47354746628](https://github.com/111ignore6/marketworld/actions/runs/47354746628) 在查询时为 pending，保留 20 个工作负载单元、两种 ID、五类负载、双平台、V14/V16、Zstd 5/19 与交替重复。另一个双平台 `resting / long-ID` 定点 workflow [47355114567](https://github.com/111ignore6/marketworld/actions/runs/47355114567) 在查询时为 queued。文档 head `e175717` 的先前矩阵 [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) 与旧矩阵 [47305697705](https://github.com/111ignore6/marketworld/actions/runs/47305697705) 当时仍有 Windows long-ID 单元运行；均未取消。它们不能验证 `874067f` 的改动。
- 百万认证没有因为这次 10k 筛选或 CI 质量任务而通过。当前仍未得到完整五类 workload、Windows/Linux 的百万级 V14/V16 文件族、恢复、资源、延迟和完整证据矩阵；80% 门槛未证明。

### 阶段影响

这项修复优先覆盖此前漏掉的 resting/cancel 无成交范围，可能显著缩小 V14/V16 剩余事件块空间，但以当前 CPU 构建耗时换空间。应先读取当前 head 的完整认证报告，确认实际文件族、封存耗时、恢复时间、RSS、工作区、精确独立状态与所有失败单元，再决定是否保留为候选。`874067f` 尚未通过在线 100k 端到端认证，也不是正式格式晋级；后续研发仍按“完成存储认证、检查点生命周期和恢复评估，然后再扩大 Benchmark 主体”推进。

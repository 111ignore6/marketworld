# 三个百万级 batch 的对照数据

三个 run 都跑 `.github/workflows/v14-layout-million-certification.yml` 的 `batch` 模式，
2026-12-09 15:35–15:36 UTC 派发，每个 run 含两次重复（`r1`、`r2`），`range_codec` 固定 `zstd-5`。
三个 run 报告里记的 `certification_source_sha` 都是 `dcf183733aa80c0a1c38115c07b3e341f3880e9c`。

| run id | workload | identifiers | 派发时间 (UTC) |
|---|---|---|---|
| `48338209921` | `matched` | `long` | 15:35:19Z |
| `48338246277` | `mixed` | `long` | 15:35:30Z |
| `48338285423` | `resting` | `short` | 15:35:41Z |

下载的产物放在系统临时目录 `D:\Temp\v14art\`，没有写进仓库：

| 目录 | 内容 | 报告字节 |
|---|---|---:|
| `matched-r1` | `v14-layout-million-report.json` | 2,381,523 |
| `matched-r2` | `v14-layout-million-report.json` | 2,383,104 |
| `mixed-r1` | 无报告产物 | — |
| `mixed-r2` | 无报告产物 | — |
| `resting-r1` | `v14-layout-million-report.json` | 2,376,919 |
| `resting-r2` | `v14-layout-million-report.json` | 2,381,042 |
| `matched-r1-diag` | `v14-layout-million-failure.json` | — |
| `matched-r2-diag` | `v14-layout-million-failure.json` | — |
| `mixed-r1-diag` | `v14-layout-million-failure.json`、`verify-v14-failure.json` | — |
| `mixed-r2-diag` | `v14-layout-million-failure.json`、`verify-v14-failure.json` | — |
| `resting-r1-diag` | `v14-layout-million-failure.json` | — |
| `resting-r2-diag` | `v14-layout-million-failure.json` | — |

表里的数直接读报告字段。凡是由两个报告字段算出来的，算式写在旁边。
凡是由源码场景定义推出来的量（期末活跃挂单数），单独标注，不当报告读数用。

## 一、三个 run 的终态

| run id | workflow 结论 | certify 的两次重复 | summarize job | 报告里的 `certification_status` |
|---|---|---|---|---|
| `48338209921` | failure | failure / failure | failure | failed / failed |
| `48338246277` | failure | failure / failure | failure | 无报告 |
| `48338285423` | failure | failure / failure | failure | failed / failed |

三个 run 全部 `completed` / `conclusion: failure`，没有一个 `success`。
`summarize` 在三个 run 上都失败，`v14-layout-million-summary` 产物不存在，原文见 7.2。

## 二、对照表

单元格写 `r1 / r2`；两次读数相同就只写一个。

### 尺寸与内存

| run id | 动作数 | 成交数 | `v8_source_file_family_bytes` | `max_stage_peak_rss_bytes` | `sampled_workspace_peak_bytes` |
|---|---:|---:|---:|---:|---:|
| `48338209921` | 1,000,000 | 500,000 | 669,798,400 | 1,226,985,472 / 1,278,681,088 | 1,031,210,225 / 1,031,210,221 |
| `48338246277` | — | — | — | — | — |
| `48338285423` | 1,000,000 | 0 | 271,286,272 | 2,670,776,320 / 2,673,303,552 | 416,570,859 / 416,571,850 |

| run id | `file_family_reduction_percent_vs_v8` default | lab | `retained_file_family_bytes` default | lab |
|---|---:|---:|---:|---:|
| `48338209921` | 81.36% | 86.50% | 124,833,792 | 90,415,104 |
| `48338246277` | — | — | — | — |
| `48338285423` | 82.92% | 82.92% | 46,338,048 | 46,338,048 |

`mixed` 那一行全是短横线：两次重复都在 `verify-v14-lab` 崩掉，没有报告产出，
这些字段一个都读不到。第七节有它的失败件。

### 吞吐与 checkpoint

| run id | `write_actions_per_second` default | lab | `checkpoint_skipped` default | lab | `checkpoint_seconds` default | lab |
|---|---:|---:|---|---|---:|---:|
| `48338209921` | 3876.5 / 4141.8 | 3902.5 / 4122.3 | `null` | `null` | 2.01 / 2.14 | 0.70 / 0.92 |
| `48338246277` | — | — | — | — | — | — |
| `48338285423` | 6766.4 / 8161.6 | 6730.1 / 8128.9 | `state_exceeds_budget` | `state_exceeds_budget` | `null` | `null` |

`checkpoint_skipped` 为 `null` 表示 checkpoint 正常取到，耗时在右侧两列；
为 `state_exceeds_budget` 表示活状态超过 64 MiB 未压缩预算，被跳过，秒数也是 `null`。

### 每个 stage 的 `peak_rss_bytes` / `subprocess_wall_seconds`

单元格是 `peak_rss_bytes / subprocess_wall_seconds`。

| run / 重复 | `generate-v8` | `online-v14-default` | `online-v14-lab` | `verify-v14-default` | `verify-v14-lab` |
|---|---|---|---|---|---|
| `48338209921` r1 | 1,226,985,472 / 1516.4 | 826,863,616 / 943.5 | 832,774,144 / 930.9 | 266,952,704 / 174.7 | 267,399,168 / 209.9 |
| `48338209921` r2 | 1,278,681,088 / 1370.0 | 850,694,144 / 938.2 | 866,131,968 / 939.1 | 266,379,264 / 176.6 | 267,251,712 / 213.5 |
| `48338246277` r1 | — | — | — | — | — |
| `48338246277` r2 | — | — | — | — | — |
| `48338285423` r1 | 2,344,333,312 / 1955.1 | 2,620,428,288 / 670.8 | 2,670,776,320 / 686.6 | 1,508,831,232 / 216.9 | 1,513,590,784 / 216.6 |
| `48338285423` r2 | 2,375,401,472 / 1308.0 | 2,593,148,928 / 572.6 | 2,673,303,552 / 592.4 | 1,510,805,504 / 178.4 | 1,511,133,184 / 178.3 |

### `gates` 中所有非 `true` 的项

**`48338209921`（matched / long）**：共 20 个闸门，非 true 的有 4 个。

| 闸门 | r1 | r2 |
|---|---|---|
| `all_worker_stage_peak_rss_le_1gb` | `False` | `False` |
| `same_v8_head_and_state` | `False` | `False` |
| `sampled_workspace_peak_le_1gb` | `False` | `False` |
| `v14-default_sampled_workspace_le_1gb` | `False` | `False` |

对应的读数：

- r1：`v14-default` 的 `peak_rss_bytes` 826,863,616，`v14-lab` 的 `peak_rss_bytes` 832,774,144；`sampled_workspace_peak_bytes` 报告值 1,031,210,225，其中 default 臂 1,031,210,225，lab 臂 997,329,778
- r2：`v14-default` 的 `peak_rss_bytes` 850,694,144，`v14-lab` 的 `peak_rss_bytes` 866,131,968；`sampled_workspace_peak_bytes` 报告值 1,031,210,221，其中 default 臂 1,031,210,221，lab 臂 997,330,253
- 阈值 `1,000,000,000` 字节，定义在 `online_storage_certification.py` 的 `MAX_SAMPLED_WORKSPACE_BYTES`。

**`48338246277`（mixed / long）**：没有报告，不存在 `gates`，见第七节。

**`48338285423`（resting / short）**：共 20 个闸门，非 true 的有 3 个。

| 闸门 | r1 | r2 |
|---|---|---|
| `all_worker_stage_peak_rss_le_1gb` | `False` | `False` |
| `v14-default_peak_rss_le_1gb` | `False` | `False` |
| `v14-lab_peak_rss_le_1gb` | `False` | `False` |

对应的读数：

- r1：`v14-default` 的 `peak_rss_bytes` 2,620,428,288，`v14-lab` 的 `peak_rss_bytes` 2,670,776,320；`sampled_workspace_peak_bytes` 报告值 416,570,859，其中 default 臂 416,035,323，lab 臂 416,570,859
- r2：`v14-default` 的 `peak_rss_bytes` 2,593,148,928，`v14-lab` 的 `peak_rss_bytes` 2,673,303,552；`sampled_workspace_peak_bytes` 报告值 416,571,850，其中 default 臂 416,035,318，lab 臂 416,571,850
- 阈值 `1,000,000,000` 字节，定义在 `online_storage_certification.py` 的 `MAX_SAMPLED_WORKSPACE_BYTES`。

## 三、同一个 run 两次重复之间的差

| run id | `max_stage_peak_rss_bytes` r1 | r2 | 相对 r1 |
|---|---:|---:|---:|
| `48338209921` | 1,226,985,472 | 1,278,681,088 | +4.21% |
| `48338246277` | — | — | — |
| `48338285423` | 2,670,776,320 | 2,673,303,552 | +0.09% |

| run id | `write_actions_per_second` default r1 → r2 | lab r1 → r2 |
|---|---:|---:|
| `48338209921` | 3876.5 → 4141.8（+6.8%） | 3902.5 → 4122.3（+5.6%） |
| `48338246277` | — | — |
| `48338285423` | 6766.4 → 8161.6（+20.6%） | 6730.1 → 8128.9（+20.8%） |

`resting` 的峰值重复性很紧：两次只差 2,527,232 字节（+0.09%）。
`matched` 松得多：差 51,695,616 字节（+4.21%）。
吞吐两头都松：`resting` 差 +20.6%，
`matched` 差 +6.8%（default 臂）。
所以比吞吐要拿两次的区间说，不能只引一个数；比峰值 RSS 时，`matched` 那一档要留 4% 的余量。

## 四、resting 与 matched / mixed 的 RSS 差

`max_stage_peak_rss_bytes` 两次重复取均值：

- `matched`（long）：(1,226,985,472 + 1,278,681,088) ÷ 2 = **1,252,833,280**
- `resting`（short）：(2,670,776,320 + 2,673,303,552) ÷ 2 = **2,672,039,936**
- 差：**1,419,206,656 字节（+113.28%）**

`mixed` 没有报告，进不了这个比较。

这个差不能只记在活跃挂单数头上。`resting` 跑 `short`，`matched` 跑 `long`，两个维度同时变了，
本批没有任何一次 run 在固定 `identifiers` 的前提下同时覆盖两种 workload。

不过第五节的结果能收窄范围：编号长度对峰值 RSS 的影响在那批数据里量不出来（跨配置差比
同一配置的重复差还小），而 `matched` 用的恰好是更费磁盘的 `long`。
`matched` 在磁盘上更贵、峰值却只有 `resting` 的四成多。
从这个方向看，+113.28% 的主项是活跃挂单数（`resting` 1,000,000 张 vs `matched` 0 张）。
这条归因是两组独立证据拼起来的，不是同一次实验里交叉验证出来的，写进结论时要把这个差别带上。
要坐实还得补 `resting` / `long` 与 `matched` / `short` 两个批次。

## 五、long 与 short 的差

先把长度说准。源码 `online_storage_certification.py` 里，`identifiers=long` 时：

- `_action_id` 返回 `sha512(...).hexdigest()`，**128 个十六进制字符**；
- `_order_id` 返回 `sha256(...).hexdigest()[:32]`，**32 个字符**；
- `identifiers=short` 时两者都是可读标签，动作号 13–17 个字符，订单号 12–16 个字符。

也就是 128 字符那根长度属于**动作号**，订单号在 `long` 下是 32 字符。
下面的对比同时包含这两种长度的变化，不区分是哪一根在起作用。

本批三个 run 里只有 `resting` 是 `short`，它的 `long` 对应批次是 pilot
（`resting` / `long` / `zstd-5`，run `48135936271`，另有两次重复）。为了让这一节有可比的两侧，
我把那份 pilot 的两次重复都下载下来读了：`D:\Temp\v14art\pilot-r1\`、`D:\Temp\v14art\pilot-r2\`。

两侧的测量代码同源：产出 `peak_rss_bytes`、`retained_file_family_bytes`、
`write_actions_per_second` 的 `online_storage_certification.py`，在两次 dispatch 的提交上
blob 完全相同（`78f417497a16ec6e475b820494a255dff625752c`）。certifier 的 blob 不同，
但差异只是一个拼聚合报错文案的辅助函数，闸门阈值和 stage 定义没动。
两侧仍是两次不同 dispatch、不同 runner，下面的差含 runner 之间的差异。

| 指标 | `resting` / long（pilot r1） | `resting` / short（本批 r1） | 差 |
|---|---:|---:|---:|
| `v8_source_file_family_bytes` | 559,611,904 | 271,286,272 | -288,325,632（-51.52%） |
| `retained_file_family_bytes`（两臂相同） | 90,460,160 | 46,338,048 | -44,122,112（-48.78%） |
| `sampled_workspace_peak_bytes` | 856,759,832 | 416,570,859 | -440,188,973（-51.38%） |
| `max_stage_peak_rss_bytes` | 2,775,080,960 | 2,670,776,320 | -104,304,640（-3.76%） |
| `generate-v8` 的 `peak_rss_bytes` | 2,388,090,880 | 2,344,333,312 | -43,757,568（-1.83%） |
| `online-v14-default` 的 `peak_rss_bytes` | 2,656,497,664 | 2,620,428,288 | -36,069,376（-1.36%） |
| `online-v14-lab` 的 `peak_rss_bytes` | 2,775,080,960 | 2,670,776,320 | -104,304,640（-3.76%） |
| `verify-v14-lab` 的 `peak_rss_bytes` | 1,521,717,248 | 1,513,590,784 | -8,126,464（-0.53%） |

磁盘侧：同一个 workload，`long` 的 V8 文件族是 `short` 的 2.06 倍，
采样的磁盘工作区也跟着少了一半。这一头幅度太大，不可能是噪声（见下）。

进程侧不能这么读。要判断一个差是不是噪声，得先看同一个配置自己两次重复能差多少：

| 同一配置两次重复 | r1 | r2 | 差 |
|---|---:|---:|---:|
| pilot `resting`/long：`online-v14-lab` `peak_rss_bytes` | 2,775,080,960 | 2,639,773,696 | -135,307,264（-4.88%） |
| pilot `resting`/long：`max_stage_peak_rss_bytes` | 2,775,080,960 | 2,639,773,696 | -135,307,264（-4.88%） |
| pilot `resting`/long：`v8_source_file_family_bytes` | 559,611,904 | 559,611,904 | 0（0.00%） |
| pilot `resting`/long：`sampled_workspace_peak_bytes` | 856,759,832 | 856,759,005 | -827（-0.00%） |
| 本批 `resting`/short：`online-v14-lab` `peak_rss_bytes` | 2,670,776,320 | 2,673,303,552 | 2,527,232（+0.09%） |
| 本批 `resting`/short：`v8_source_file_family_bytes` | 271,286,272 | 271,286,272 | 0（0.00%） |
| 本批 `matched`/long：`online-v14-lab` `peak_rss_bytes` | 832,774,144 | 866,131,968 | 33,357,824（+4.01%） |

跨 long/short 的 `online-v14-lab` 峰值差是 -104,304,640 字节（-3.76%）。
而同一个 `resting`/long 配置的两次重复之间就差了 -135,307,264 字节（-4.88%）。
跨配置的差比同一个配置自己的重复差还小。
所以这批数据**量不出**编号长度对峰值 RSS 的影响：正负和大小都在噪声里。

磁盘那一头不同：V8 文件族在 `resting`/long 的两次重复之间字节完全相同，
在本批 `resting`/short 的两次重复之间也完全相同；跨配置差 -51.52%。
这个差是真的。

这条只说 `resting`。`matched`、`mixed` 只有 `long` 的 run，不能直接搬过去。

## 六、这三个批次能回答和不能回答什么

### 实测，可以直接引用

**1. 三个批次全都没过，失败分两类。**
`matched` 与 `resting` 是验收闸门失败，`stage: acceptance-gates`，报告照常写出。
`mixed` 是 stage 崩溃：`stage: verify-v14-lab`、`failure_type: RuntimeError`，没有报告产出。
`mixed` 的两次重复死在同一处、同一异常类名，不是偶发抖动。
两类失败的可诊断程度差很远，见第七节。

**2. `resting` 在 100 万动作上，两个 arm 自己就 2.6 GB 级。**
`online-v14-default` 是 2,620,428,288，
`online-v14-lab` 是 2,670,776,320（r1 读数）。
两个 arm 的 `peak_rss_le_1gb` 都是 `false`。对 1,000,000,000 的预算，`max_stage_peak_rss_bytes` 是 2.67 倍。

**3. `matched` 顶破闸门的不是 arm，是参考生成器和磁盘。**
两个 arm 的 `peak_rss_bytes` 是 826,863,616 和 832,774,144，都在 1 GB 以内，
对应的两个 `peak_rss_le_1gb` 闸门都过。顶破的是 `generate-v8` 的 1,226,985,472
（计入 `all_worker_stage_peak_rss_le_1gb`），以及 default 臂的 `sampled_workspace_peak_bytes` 1,031,210,225
（计入 `sampled_workspace_peak_le_1gb` 与 `v14-default_sampled_workspace_le_1gb`）。
`matched` 卡在磁盘工作区，`resting` 卡在常驻内存，两条不同的线。

**4. 编号长度压磁盘是实打实的，对进程峰值却量不出来。**
`resting` 这一个 workload 上，`long` 的 V8 文件族 559,611,904，
`short` 是 271,286,272，差 -51.52%，两次重复都字节级相同。
进程峰值那头，跨配置差 -3.76%，
同一个 `resting`/long 配置两次重复自己就差 -4.88%。
跨配置的差比重复差还小，方向都读不出来。第五节有完整算式。

**5. 两种 checkpoint 布局在 `matched` 上分得开，在 `resting` 上分不开。**
`matched`：default 124,833,792、lab 90,415,104，lab 少 34,418,688 字节（27.57%），两次重复数值完全相同。
`resting`：两臂都是 46,338,048，字节级相同，
`checkpoint_skipped` 两臂都是 `state_exceeds_budget`。checkpoint 没留下，两种编码没有可差的地方。
这一点 pilot 上出现过，本批复现。

**6. `matched` 有一条闸门是读数对不上，与内存无关。**
`same_v8_head_and_state` 判 `false`。把值拉出来：
V8 参考的 `source_head_hash` 是 `96aba57de6fca46073513245019e7dc700228595235ec7b0922b810f712d179e`；
`v14-default` 臂的 `v8_source_head_hash` 与之相同，`v14-lab` 臂是 `a4a9f475a62ab6881b574e98446090a82cdc676e06b0a0b64eebaacc9a9d6bf9`，不等。
同一份报告里 `v14-lab_exact_independent_state_match` 与 `v14-lab_evidence_equivalent` 都是 `true`，
`exact_raw_evidence_match` 是 `false`。
`resting` 的同一项不失败：两臂 `v8_source_head_hash` 都等于 `63409bbadd0e9d9beaea6f1e07cc89a2563909edf93c532bfd9320f7ad221aba`，因为 checkpoint 被跳过，lab 的编码没参与。

下面这段是读源码得来的，不是报告字段，也没有改代码验证过。行号按 CI 实际跑的提交
`dcf1837` 核对：`online_storage_certification.py:1020` 把 `results[arm]["source_head_hash"]`
赋成**候选**的 head hash；`v14_layout_million_certification.py:1283` 把它存进 arm 的
`v8_source_head_hash`；同文件 `:1330` 的 `same_head` 再拿它去和 V8 源的 head 比。
default 布局两者的值恰好相同，lab 在保留 checkpoint 时不同，闸门就红了。
这算不算预期行为，本文件不判定。

工作区里这两份文件在本文件写出时还有别的未提交改动，行号与工作区当前版本不一致，
对不上时以上面这个提交为准。

**7. `resting` 的写入吞吐比 `matched` 高一倍左右。**
`matched` 两次 3877 与 4142，
`resting` 两次 6766 与 8162（default 臂，次/秒）。
`matched` 每对要先提交卖单再提交买单并撮合，`resting` 每对只提交一张卖单。

### 还不能推断

**1. 活跃挂单数对 RSS 的贡献没有单独测出来。**
三次 run 的 `identifiers` 没有和 `workload` 交叉：`resting` 只跑 `short`，
`matched`、`mixed` 只跑 `long`。第四节那个百分比是跨两个维度算出来的，
拆不开“挂单多”和“编号长”各占多少。第四节给的归因方向（挂单数是主项）是两组独立证据拼的，
不是同一次实验里交叉出来的。要坐实得补交叉批次。

**2. 报告里没有活跃挂单数字段，算不出每挂单字节成本。**
`workload` 里有 `pairs` / `durable_actions` / `fills`，没有期末挂单数。
能写出来的挂单数只能由场景从源码推：

| workload | 每对动作 | 期末活跃挂单（源码推） | 依据 |
|---|---:|---:|---|
| `resting` | 1，只提交卖单 | 1,000,000 | `_commands_for_pair` 里 `resting` 只返回 `ask`，无 cancel、无成交 |
| `matched` | 2，卖 + 买 | 0 | 同价同量，每对撮合 1 笔；报告 `fills` = 500,000 与 500,000 对相符 |
| `mixed` | 4 对一循环 7 个动作 | 142,857 | `MIXED_WORKLOAD_CYCLE` = matched/resting/cancel/multi，只有 resting 那 1/4 留挂单 |

这三行是确定性计数，不是报告读数。拿它们去算每挂单字节还要假定峰值全部由挂单结构占据，
报告不支持这个假定：`generate-v8` 和 verify 阶段的峰值里混着非挂单成分。

**3. `matched` 与 `mixed` 的 long / short 差没有数据。**
矩阵里这两个 workload 的 `short` 批次没派发，第五节那组数只属于 `resting`。

**4. `mixed` 这一行是空的。**
两次重复都死在 `verify-v14-lab`，报告在主流程末尾才写，崩了就没有 JSON 可读。
这一行除了“失败于哪个 stage”，给不出任何指标。

**5. 本批没有一个 run 通过，不能用来宣布任何布局合格。**
能说的是哪些闸门在哪一档动作数上过不去。

**6. `zstd-19`、`cancel`、`multi` 三个维度完全没有覆盖。**

**7. 一次 dispatch 只有一个 workload，跑不出交互效应。**
要回答“挂单数 × 编号长度”这类问题，得交叉派发，不能靠把这几次的数相减。

## 七、失败证据（原样保留）

三个 run 六次重复的失败件全部下载并列在下面，JSON 逐字节照抄，没有删字段。

### 7.1 六个失败件

#### `48338209921` r1（matched / long）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338209921", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "long", "mode": "batch", "range_codec": "zstd-5", "repetition": 1, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "matched"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "acceptance-gates", "status": "failed"}
```

#### `48338209921` r2（matched / long）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338209921", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "long", "mode": "batch", "range_codec": "zstd-5", "repetition": 2, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "matched"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "acceptance-gates", "status": "failed"}
```

#### `48338246277` r1（mixed / long）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338246277", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "long", "mode": "batch", "range_codec": "zstd-5", "repetition": 1, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "mixed"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "verify-v14-lab", "status": "failed"}
```

`verify-v14-failure.json`：

```json
{"schema":"marketworld-online-storage-worker-failure-v1","stage":"verify-v14","status":"failed","failure_type":"RuntimeError","worker_exit_code":null,"group_commit_latency":null}
```

#### `48338246277` r2（mixed / long）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338246277", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "long", "mode": "batch", "range_codec": "zstd-5", "repetition": 2, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "mixed"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "verify-v14-lab", "status": "failed"}
```

`verify-v14-failure.json`：

```json
{"schema":"marketworld-online-storage-worker-failure-v1","stage":"verify-v14","status":"failed","failure_type":"RuntimeError","worker_exit_code":null,"group_commit_latency":null}
```

#### `48338285423` r1（resting / short）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338285423", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "short", "mode": "batch", "range_codec": "zstd-5", "repetition": 1, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "resting"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "acceptance-gates", "status": "failed"}
```

#### `48338285423` r2（resting / short）

`v14-layout-million-failure.json`：

```json
{"certification_run_attempt": "1", "certification_run_id": "48338285423", "certification_source_sha": "dcf183733aa80c0a1c38115c07b3e341f3880e9c", "request": {"identifiers": "short", "mode": "batch", "range_codec": "zstd-5", "repetition": 2, "schema": "marketworld-v14-layout-million-request-v2", "screen_request_id": "V14-LAYOUT-WINDOWS-FULL-100K-20261208-02", "screen_run_id": "48095947879", "screen_source_sha": "70de7579a2fedd5b3bef7f836017ebf261bae770", "screen_summary_sha256": "4f5ac21733bacd4436ba82a578d4a90fc42c704a46697d6893e62b56497179db", "screen_workflow_sha": "5e1af0a3c05a1c340e619da7a9d5437b1cb42a16", "workload": "resting"}, "schema": "marketworld-v14-layout-million-failure-v1", "stage": "acceptance-gates", "status": "failed"}
```

`mixed` 那两份 `verify-v14-failure.json` 里 `worker_exit_code` 是 `null`，
说明 worker 自己写了失败件、被 supervisor 读到，不是被信号杀掉。
`failure_type` 只保留异常类名，异常正文不留；stage 的 stderr 被 `subprocess.DEVNULL` 丢弃。
这条限制在 `docs/V14-MILLION-CHECKPOINT-BUDGET-FINDING.md` 里已经记过一次。

`mixed` 还有一层损失：它走完了 `generate-v8`、`online-v14-default`、`online-v14-lab`、
`verify-v14-default` 四个 stage 才死在第五个，但每个 stage 的 JSON 只落在 runner 的临时目录，
workflow 只上传 `v14-layout-million-report.json` 和 `*-failure.json`，
所以那四个 stage 已经测出来的数一个都没留下。要保住这部分证据，上传规则得从两个文件扩到整个 workdir。

### 7.2 `summarize` job 的失败原文

三个 run 的 `summarize` 都停在 `Require the complete pilot or selected batch`：

```
matched  ValueError: million report has failed or missing acceptance gates (failed gates: all_worker_stage_peak_rss_le_1gb, same_v8_head_and_state, sampled_workspace_peak_le_1gb, v14-default_sampled_workspace_le_1gb; measured: {"certification_status": "failed", "max_stage_peak_rss_bytes": 1226985472, "sampled_workspace_peak_bytes": 1031210225})
resting  ValueError: million report has failed or missing acceptance gates (failed gates: all_worker_stage_peak_rss_le_1gb, v14-default_peak_rss_le_1gb, v14-lab_peak_rss_le_1gb; measured: {"certification_status": "failed", "max_stage_peak_rss_bytes": 2670776320, "sampled_workspace_peak_bytes": 416570859})
mixed    ValueError: no V14 layout million reports were supplied
```

`aggregate_reports` 拒绝任何带失败闸门的报告，因此 `v14-layout-million-summary` 产物不存在，
这一批没有跨 run 的汇总数字可用。


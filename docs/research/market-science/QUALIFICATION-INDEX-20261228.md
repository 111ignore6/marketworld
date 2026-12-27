# MarketWorld 科研有效性修正：独立证据索引

2026-12-28 北京时间 06:30 更新（保留各阶段原始结论）。此索引仅用于科研开发交接，**不是正式排行榜、生产默认策略变更、真实金融市场准确性或 LLM 能力认证**。原 Windows 后端交付 PR #23 与参赛界面 PR #24 仍冻结且未自动合并，用户可继续本地开发前端。

## 本轮已解决的实际问题

| 问题 | 有效对照与结果 | 可查证据 |
|---|---|---|
| 背景角色与产业分配发生周期混叠，未成交首价被误用为真实成交锚 | 60 场原生 Windows，15 组四臂配对全部通过。历史无成交股票从 8/20 降到 0/20；旧版每场 8 次正收益探针往返，联合修正没有符合预先定义条件的初始机会。历史成交均值 3062→4580。 | [PR25](https://github.com/111ignore6/marketworld/pull/25) · [60场原生证据](https://github.com/111ignore6/marketworld/tree/experiment/science-qualification-evidence/docs/research/market-science/native-factorial) |
| 盘口首笔数量被当作价格档总深度 | 显式首笔 FIFO 与同价档聚合数量；56 项原生测试通过，旧 wire、撮合和评分保持不变。 | [PR26](https://github.com/111ignore6/marketworld/pull/26) · [原生证据](https://github.com/111ignore6/marketworld/tree/evidence/best-price-depth-v1/docs/experiments/top-price-depth-v1/native-evidence) |
| 经济参考模型偏向单边上涨、成本不充分传导 | 真实成本支付机制，不直接指定价格；12 个单独成本场景与 12 个联合成本场景分别在 Windows 通过。联合 3 个种子中，改良市场正常买入持有均值 +1.7034%，严重成本冲击 −5.1347%，资金守恒。 | [PR27](https://github.com/111ignore6/marketworld/pull/27) · [PR32](https://github.com/111ignore6/marketworld/pull/32) · [联合原生证据](https://github.com/111ignore6/marketworld/tree/evidence/service-cost-qualification-20261228/docs/research/service-cost/native-joint) |
| 固定事件日历可猜测 | 独立随机流产生事件发生日、行业、强度、持续期、公开时点及更正；四个原生市场跨 V1/V2，真实供给冲击影响产量与结算；联合报价/角色四场原生验证也通过，与各自外生配对完全一致。 | [PR29](https://github.com/111ignore6/marketworld/pull/29) · [PR31](https://github.com/111ignore6/marketworld/pull/31) · [事件原生](https://github.com/111ignore6/marketworld/tree/experiment/stochastic-native-evidence/docs) · [联合原生](https://github.com/111ignore6/marketworld/tree/experiment/stochastic-joint-native-evidence/docs) |
| 背景特定价格接受者可产生异常成交 | 12 场原生交易意愿资格实验：旧流动性两类对抗臂高价卖出136→0、135→0；四个普通策略配对成交及收益相同。联合独立评分对抗186→0，不能据此宣称全局无套利。 | [PR30](https://github.com/111ignore6/marketworld/pull/30) · [原生证据](https://github.com/111ignore6/marketworld/tree/docs/market-willingness-native-proof/docs/experiments/bounded-willingness-v1/native-52152499103) · [PR33](https://github.com/111ignore6/marketworld/pull/33) · [联合原生](https://github.com/111ignore6/marketworld/tree/docs/market-joint-native-proof/docs/research/market-science/joint-candidate/native-52155090147) |
| 过度依赖最后成交价，重复末端风险期 | 原独立评分原生验证通过，正式决策 180 期而非重复终端结算后的181期；同时报告实际现金、可执行清算、剩余资产标记价值，未全清则清算收益空值。 | [PR28](https://github.com/111ignore6/marketworld/pull/28) · [原生证据](https://github.com/111ignore6/marketworld/tree/evidence/research-durable-score-native-52150854950/docs/research/market-science/scoring-native-52150854950) |
| 流动性指标被异常成交标记价污染 | 对抗组共同持仓以同一参考价格计量，全价格覆盖5.79→5.43%，参考价±1%覆盖2.75→5.43%。正常单种子 notional-v1 的可执行固定预算覆盖显著优于 legacy，研究约束在同配置普通路径无影响。既保留不利结果也保留改善。 | [独立流动性证据](https://github.com/111ignore6/marketworld/tree/evidence/liquidity-reference-band-audit-v1/docs/experiments/liquidity-reference-band-audit) |

上述实验含共同种子、重复运行、同源回归及不同研究目标。不要把场次数、成交次数、决策窗口当作独立样本数量。正收益本身不代表参赛能力；旧175场工程矩阵随机策略25/25跑赢现金，但仅4/25跑赢买入持有，5个独立种子簇全部平均落后买入持有。见[种子簇审计](https://github.com/111ignore6/marketworld/tree/experiment/science-qualification-evidence/docs/research/market-science/qualification)。

## 统一研究版与真实时钟

- [PR34](https://github.com/111ignore6/marketworld/pull/34) 精确源码 `b460a541d7ad20e7b02febac245ed5e15abd117a`、树 `63f38bd8e7cfda43785a622c3d124916530c9b20`：五种统一研究配置（普通 V1/V2、随机事件 V1/V2、成本冲击 V2），共用改良锚点、角色分配、交易意愿、notional-v1 及统一研究评分；禁止尚未验证的组合。旧版默认路径等价性独立通过，正式控制/矩阵拒绝研究报告。全部五场原生、77项测试和30个实际负面校验通过；单场数据库 3.32–3.34 MiB，峰值 RSS 约 90–98 MiB，单场执行约 46–79 秒。六窗/天及180个正式决策的工程资格，不是每5秒实际市场。 [完整13份原生ZIP证据](https://github.com/111ignore6/marketworld/tree/evidence/unified-native-full-proof-v1/docs/experiments/unified-native-full-proof)。
- 原5秒市场节奏：720次市场更新、180次决策（20秒间隔）。注入逻辑时钟的统一 V1 20/100 实际源端试验独立核验169,640项持久操作、31,902笔成交（含历史）、180笔真实参赛者成交，11项反例拒绝。约9 MiB DB、143 MiB sampled peak RSS。**不是实际一小时证明**。 [源端归档](https://github.com/111ignore6/marketworld/tree/evidence/unified-paced-source-proof-v1)。
- [PR35](https://github.com/111ignore6/marketworld/pull/35) 05:00前进行真实未加速3600秒原生 Windows 验收（历史记录，最终通过见下文），精确修正后源码 `e9f87ad8a078895a18d2c668026726a814d2f1e8`，[运行52162751158](https://github.com/111ignore6/marketworld/actions/runs/52162751158)。当时尚未完成；第一次运行在市场创建前 Git 浅克隆导致父提交校验失败，已仅修正完整检出和祖先校验，原失败保留，时间预算和原50ms节奏容差不变。同步基线单轮最终响应2秒，**不证明大模型推理公平性**。长预算冻结快照/固定应用延迟意图小规模40秒实际 V14 可行性与超时组另有独立研究，尚未接入统一引擎。

## 实验失败和盲测完整性

此前 Windows 的集中测试任务曾因总任务时间限制取消，已按原断言/原预算独立分片；CRLF/LF差异仅在原始哈希验证后对指定文本严格规范化；SQLite测试连接清理问题修复未放宽断言。原失败日志及证据保留在相关归档中。

独立策略工程比较的48场（2个共享种子簇×6场景×4策略）在冻结两个真实独立编写的自治 JSONL 策略后生成私密种子并发表[不含种子的预承诺](https://github.com/111ignore6/marketworld/tree/evidence/paired-engineering-tournament-precommit)。云执行器恢复后私有目录丢失，最后仅核实3个完成回执与3个已创建但未完成回执的目录，最终计数未知；因此不提交结果、不重新抽种子、不作能力结论。 [失败记录](https://github.com/111ignore6/marketworld/tree/evidence/paired-engineering-tournament-interrupted)；两份策略[冻结原始字节](https://github.com/111ignore6/marketworld/tree/evidence/frozen-engineering-pilot-entrants)。

下一期真实盲测必须先确认持久的操作者私有存储与可恢复回执、实际参与者隔离、冻结源/程序/种子承诺/公平预算，再运行；一旦发生失败不重新选择样本。盲测预注册原型与独立评分已准备，但不能凭承诺本身断言真实隔离。 [预注册原型](https://github.com/111ignore6/marketworld/tree/evidence/economic-holdout-preregistration-review)。

## 发布边界

所有 PR 均为研究或已验证的工程候选；没有自动合并 main、没有改变用户已交付前端或正式排名。本索引随真实时钟原生结果另行补充。工程内部有效性已取得具体证据；还需验证完整真实时钟、实际参与者可用的公平推理时限、独立未知种子及校准前的外部有效性。不能承诺真实股票市场投资盈利。

## 05:00 实时资格结果补记（未通过）

[原生运行 52162751158](https://github.com/111ignore6/marketworld/actions/runs/52162751158) 真实市场循环完成 **720 次市场窗口、180 个决策窗口**；失败包报告整个引擎耗时 3685.0403172 秒（含前史/启动/回放，不等同精确正式市场耗时）。最终独立核验器在检查原始单调时钟与进程耗时时报告 `native monotonic and process timing differ`，故**资格验证失败**，未产生成功研究结果。原始 ZIP CRC 和 GitHub SHA 已核验，[失败原件与完整日志归档](https://github.com/111ignore6/marketworld/tree/evidence/unified-paced-native-hour-failure)。由于失败时未保留逐行时钟数据，不能确定具体发生差异的行；不能用市场窗口完成数代替完整验收。源码发现两个时钟采样结束边界不同，局部真实进程受控延迟可复现原验证器的错误嵌套假设；拟改为同一单调时钟下四个原始嵌套时点，保留原有预算和容差，并加强失败证据保存，先做短原生诊断，不直接重跑整小时。

[长决策预算的小规模实际可行性证据](https://github.com/111ignore6/marketworld/tree/experiment/delayed-intent-actual-feasibility-evidence)：5/5 V14 Lab 市场真实40秒，外部进程约10.76秒返回，市场在5和10秒继续，订单固定第18秒应用；原限价未改写、重复撤单明确无操作；故意超时13秒的反例未产生参赛者操作。两组部分账本独立回放通过。这只是确定性外部进程的工程可行性，不是大模型公平性或长期/Windows/产品集成证明。

## 06:30 最终实时资格验收：通过

[PR35](https://github.com/111ignore6/marketworld/pull/35) 精确源码 `f516b1805401a6e2ae4f43676f887b4afdbdd415`、树 `0819d4c9632668a7ccf92e43b638020e8c8db911`。[Windows原生运行52173306751](https://github.com/111ignore6/marketworld/actions/runs/52173306751) 全绿，31项前置测试通过、4项按条件跳过，完整未加速市场和独立验证均成功。第三次实际运行之前，原时钟嵌套错误与 Windows Python 3.12 低精度单调时钟量化均得到短原生诊断的实际复现；所有原失败保留。仅将原生节拍及四个嵌套采样统一为实际高精度单调 QPC（100ns），保留原5秒节拍、2秒外层响应预算及50ms容差，不调低门槛。

| 指标 | 实测 |
|---|---:|
| 正式市场时间（高精度单调时钟） | 3600.0005084 秒 |
| 市场窗口 / 决策窗口 | 720 / 180 |
| 最大窗口开始延迟 / 最终关闭延迟 | 1.7695 / 0.5084 毫秒 |
| 最大实际外层响应 / 内层实际进程耗时 | 239.2187 / 239.2076 毫秒 |
| 窗口处理 P95 / P99 | 880.05 / 1072.77 毫秒 |
| 持久操作 / 成交记录（含历史） | 169640 / 31902 |
| 参赛者接受 / 成交 | 180 / 180 |
| 数据库 / 峰值 RSS / 工作区峰值 | 9.00 / 130.93 / 120.52 MiB |
| 全部引擎耗时（含启动、历史、回放） | 3765.6385522 秒 |

原始 ZIP 443422字节，SHA256 `a7f33ec4e2b35ec292260f2d5533bf16607c2146b07eda3670b0a23a86955def`、CRC、7个归档成员已独立核验。全部720条公开行情与情绪释放重新生成匹配，180条实际 QPC 嵌套采样、各项预算及源模块41个/参赛探针3个哈希均核验。180决策及720市场风险采样分开报告；两者终端收益−0.000344%，终端无剩余持仓。Windows 原生独立私有账本回放通过；公开归档中仅保留私有证据哈希与承诺，不声称外部重新回放了私有账本。[完整原件及独立可重验脚本](https://github.com/111ignore6/marketworld/tree/evidence/native-paced-real-hour-v3-success/docs/research/native-paced-real-hour-v3-success)，归档提交 `fe61c227ae3dc258b695753b1a433f8d3b461676`。

**判断：** 固定普通 V1 20家上市企业/100背景参与者的统一科研候选已完成原生一小时工程资格，实际节拍、持久化及回放均有证据。未验证所有场景/规模的原生实时时钟，更未证明真实大模型公平性、稳定区分能力或外部有效性。正式排行榜仍不可发布。盲测失败原件保留；下一轮须先保障持久操作者存储和真正隔离、冻结公平推理预算，再分别进行独立未知种子实验。稳定后端与用户本地前端不变，不自动合并或升格默认。

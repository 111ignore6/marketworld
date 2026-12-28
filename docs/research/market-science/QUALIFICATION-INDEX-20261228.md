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

## 17:00 第二阶段：公平时序、故障恢复与策略区分诊断

用户下午要求追加测试与分析。仍冻结稳定后端和用户本地前端；以下均为已知种子的科研工程测试，不是正式排名。

### 真实节奏下冻结快照与固定执行

[PR36](https://github.com/111ignore6/marketworld/pull/36) `12856c511896553a4860147eabcfa414067963e8`，原生 Windows [52258425855](https://github.com/111ignore6/marketworld/actions/runs/52258425855) 三臂全部成功。标准 20/100 真实 60.0000868 秒，12次市场更新；QPC 100ns，最大开窗迟滞0.5683ms。第一次实际进程响应10.7725秒，12.0208秒截止，固定18.00096秒应用（账本rev104→655）；第二次快响应20.14147秒，仍固定38.00086秒应用；第3次主动持有固定58.00061秒。真实订单限价不重写，重复过期撤单明确无操作，2138次背景操作、3次参赛者操作（第4、4、8市场窗口）、DB929792字节。超时及错误快照版本两臂各655次背景操作、0参赛者操作，部分封存只读回放成功。明确区分拒绝和主动持有。[三份原始ZIP及独立验证](https://github.com/111ignore6/marketworld/tree/experiment/delayed-intent-native-pilot-evidence)，归档 `86e0dd3d43fa159dd49fe1db03deb22349156873`。不是实际LLM推理，不是完整一小时延迟意图实验；仍待正式产品协议、真实模型预算及隔离。

### 故障恢复

原生[7项故障注入](https://github.com/111ignore6/marketworld/actions/runs/52258362463)通过，故意在领取任务后、提交回执事务前后杀进程，已完成记录不重复执行，状态不确定者标记中断而不是重新跑；预持可信检查点拒绝回退及错误回执。首次 Windows 测试因 SQLite 测试连接未关闭导致2项清理失败，原日志[留存](https://github.com/111ignore6/marketworld/tree/evidence/tournament-recovery-original-failure)，正确关闭后原生通过，[成功记录](https://github.com/111ignore6/marketworld/tree/evidence/tournament-recovery-native-success)。

进一步在同一公开已知种子42标准 20/100 V2完整120天历史+180决策真实世界，[原生实际封存恢复52258916366](https://github.com/111ignore6/marketworld/actions/runs/52258916366)成功：60609持久操作、11225笔成交、DB3489792字节。封存但尚未提交回执时故意杀死工作进程；存活操作者持有外部封存摘要，对原数据库独立只读回放并重新核验，一次性接受回执，错误外部摘要拒绝。[原生公开日志及摘要](https://github.com/111ignore6/marketworld/tree/evidence/tournament-recovery-native-actual-proof) `ef3342d0a71e5ea2e2a63b8ca18fb4a1a753808f`。这不是防止云磁盘消失、外部原子CAS/备份或敌对程序隔离的证明；原中断48场未做替换或重跑。

### 16场真实原生策略对照

精确研究代码 `86dabe73009c9913c6fb450ced5e29bfe47ce076`，父PR34 b460；[原生5个任务全绿](https://github.com/111ignore6/marketworld/actions/runs/52258284080)，两个预先公开种子314159265/271828182×normal/supply_crisis×4冻结策略，统一 stochastic-v2，20/100连续120+180。16/16独立世界通过；5个原始ZIP SHA/CRC和四个配对单元对总汇一致性均核验。[完整证据及逐场数据](https://github.com/111ignore6/marketworld/tree/evidence/unified-discrimination-pilot-v1/docs/research/discrimination-pilot-v1) `b50ede69f5b569eb3af5ced61038784a9dd541df`。以下是两种种子的描述性实际全清算收益均值（%），并非统计显著性或模型能力排名。

| 策略 | 普通市场 | 供给危机 |
|---|---:|---:|
| 现金 | 0.0000 | 0.0000 |
| 买入持有 | +1.6119 | +0.6820 |
| 动量 | +1.1333 | +0.9372 |
| 基本面 | +0.6150 | +0.1913 |

动量相对买入持有：普通 −0.5993/−0.3578pp，供给危机 +0.1301/+0.3803pp（两个公开种子）。两种场景两种种子均出现条件排序翻转，属于策略区分的初步正证据；不是广泛泛化证据。三种投资策略12/12配置仍获得正清算收益，危机的市场涨幅偏窄且多数回报离0不远。主动策略成交量远大于持有，不代表更强；正常场景动量收益更低且均值最大回撤更高，供给场景动量清算收益更高但均值最大回撤略高（0.5683% vs 0.5298%）。全部16场完整可清算，非现金标记收益较实际全清算高0.1316–0.1676pp。单场数据库3.336–3.391 MiB、RSS峰值86.0–102.9 MiB、工作区峰值46.13–46.63 MiB、耗时37.19–69.09s（加速工程模式，不是真实一小时）。

**下一阶段判断：** 不能把16臂当16个独立样本；这里仅有两个已知种子簇。应先合并经过审查的固定时序/回执恢复接口，使用操作者独立持久存储与外部原子提交检查点，测试模型与环境的实际隔离，并以少量真实大模型时序调用试验真实端到端预算。再预注册独立未知种子、主要指标和场景权重，按先导效应与方差规划样本量；报告相对现金/买入持有的配对收益、风险和拒绝/迟到，不以过度频繁操作或绝对正收益作为能力。避免仅靠正收益和单市场漂移制造高分，继续以独立负向经济条件及不同流动性验证稳健性。本轮不改变生产默认、原前端或榜单。

## 18:00 第三阶段：有效而不必完全理性的市场、操盘导演与真实体验

用户明确纠正验收目标：不是看系统能否运行，也不要求完全理性或完整复刻现实市场。非理性、错误定价、传言、羊群等可以存在，但信息、行动、执行、风险和相对策略能力之间应有可解释的关系。工程通过不等于科研/产品通过。以下分别记录已完成的经济机制、消息导演与实际操作体验；实时实体操盘仍在单独验证。

### 经济机制：收益漂移与信息价值

源端V2两组公开种子42、43的D0→D29等权公司参考估值分别上涨1.9347%、1.9349%，账面权益贡献1.9400、1.9463个百分点，20日平均利润的90倍估值项贡献−0.0062、−0.0140个百分点（微小舍入差）。V1也表现出权益累积主导。固定参考估值及做市商以约75%参考/25%上次实际成交为中心，缺少风险定价、资本融资和可调整组合的背景参与者。这不是随机数周期造成的证据。V2资金守恒但仍是简化经济，不要求为了拟真增加所有税务、债务等细节。

- 弱化锚定并非直接解法。八个实际源端公开seed42世界，普通/供给危机×75%/25%参考锚×持有/动量，前史+180决策、独立回放。降低锚重后，正常市场实际全清算持有+1.5124→+1.6626%、动量+1.1559→−0.5598%；供给危机持有+0.1398→+0.2760%、动量+0.3971→−0.9464%。价格偏离与波动增大并不意味着信息价值增强；两个场景均使动量落后持有，不推广该改动。[原始公开行情及证据](https://github.com/111ignore6/marketworld/tree/evidence/anchor-sensitivity-v1/docs/research/anchor-sensitivity-v1) `4f6f5de8606629174099716541bdd2b3858b93c0`。
- 六个原始PR35实际源端世界，预冻结公开seed42/43供给危机×识别公开消息影响行业/固定技术行业对照/始终持有。消息前动作逐一相同，完整实际回放，实际终局可清算收益seed42为+0.385899/+0.218572/+0.139806%，seed43为+0.067368/+0.632160/+0.591524%。同样的公开负面消息方向，在第一种子利用受影响行业减仓比持有增加246093最小货币单位；第二种子反而减少524156单位。事后操作员审计显示第一种子冲击D11开始持续11日，D13消息时历史披露利润仍强、后续财报恶化；第二种子冲击D9开始持续7日，D13消息前已披露财务恶化、后续恢复。简单看到利空就卖不是能力；先前披露与未来恢复的判断可以影响实际结果。对照是同一公开消息时点下忽略行业的算法消融，而不是真实隔离的信息不对称，种子仅两组，不推广统计结论。[全部原始公开轨迹](https://github.com/111ignore6/marketworld/tree/evidence/information-value-pilot-v1/docs/research/information-value-pilot-v1) `93f945fde4570f7d3305909bfe593788907d7696`。

### 运行中消息导演与真实使用反馈

- [PR38](https://github.com/111ignore6/marketworld/pull/38) 固定源码2f8a261...，真实标准20/100八窗消息导演；单独操作者凭证在市场运行中提交公开、指定单个参赛者私密传言及更正，当前revision校验，未来边界释放，不直接改价格。原生Windows [52266449896](https://github.com/111ignore6/marketworld/actions/runs/52266449896)通过，公开传言引起额外64个真实背景操作/成交，私密持有时市场指纹不变；定向反应进程真实买卖亏22最小货币单位。原始证据 `137b9d8ac8f6faef7a81e7ab3a09c48354187e09` [归档](https://github.com/111ignore6/marketworld/tree/experiment/director-information-pilot-evidence)。但独立第一人称验收发现更正表单包含无效headline时模糊409，两次失败；后续严格字段成功，原失败不覆盖。更严重的是参赛者只能浏览消息、无法看盘口账户并下单。[独立首次失败](https://github.com/111ignore6/marketworld/tree/evidence/director-first-user-pr38) · [更正复核](https://github.com/111ignore6/marketworld/tree/evidence/director-first-user-pr38-correction-followup)。
- [PR39](https://github.com/111ignore6/marketworld/pull/39) 6f01b03...提供操作者/参赛者权限分离、真实盘口和自身账户、限价提交/撤单/持有、精确版本/id幂等、精确拒绝原因。[原生52268238653](https://github.com/111ignore6/marketworld/actions/runs/52268238653)实际买入、撤剩余挂单、更正后卖出及独立再生通过，[证据](https://github.com/111ignore6/marketworld/tree/experiment/director-manual-participant-evidence) `1e16c5dbcda3f5eadb429bc159ffc74e308a9061`。独立代理真实买7股F08、挂11股部分成交7、撤4股、卖7股，最后尝试再卖时会话已关，持仓7股不能视为成交。还发现无公司行业映射、被动成交未清楚展示、缺倒计时/终局账户，是真实功能缺陷而非算力问题。[独立体验原件](https://github.com/111ignore6/marketworld/tree/evidence/director-pr39-independent-first-user) `5c0457cd0ec3c4cdc34ddde0bac07cf10837ec5a`。
- [PR41](https://github.com/111ignore6/marketworld/pull/41) 0e2215f...补同源公开映射、仅自身的真实持久成交游标、计时、精简摘要和单独终局账户结果；原生[52269944868](https://github.com/111ignore6/marketworld/actions/runs/52269944868)真实CLI及被动成交回归通过：F08被动实际填1+4+2、撤剩余4、终局14股按真实成交价标记而非强制清算。原始ZIP及跨平台一致证据[归档](https://github.com/111ignore6/marketworld/tree/experiment/director-issuer-visibility-evidence) `ab52849f3d42b3301a4e236b53e258ce5925e20c`。独立代理使用公开材料公司映射F01/F06/F11/F16，根据可见盘口自行选F11，买5股1699、挂9股1698，私密传言更正后取消未成交挂单、按截止主动持有；实际终局现金99991501、5股按最后真实成交1699计、标记权益99999996（−4费用），没有伪造成交或清算。独立结果[归档](https://github.com/111ignore6/marketworld/tree/evidence/director-pr41-independent-first-user) `8e3972925b62f10672e9dc9e9c07a15478df1764`。真正第一人称操作链比原版本实质改进，仍是单参赛者、短时、已知种子、研究工具；私密传言不改变未获知者的报价符合隔离设计，真正提前得知经济事实尚未连接。

独立导演事件日志合同在原生[52265858107](https://github.com/111ignore6/marketworld/actions/runs/52265858107)通过，区分预注册脚本配对和互动未排名、拒绝错误事件/跨臂回执/篡改，保留受众和时点；[日志基础设施](https://github.com/111ignore6/marketworld/tree/evidence/director-journal-research-v1) `34c97156aaf965e885e74869998968fe7ceed048`。实际导演工具目前未将完整独立应用/接收者回执合同接入，不应宣称已证明端到端安全。

### 实体经济干预与实际交易证据

[PR37](https://github.com/111ignore6/marketworld/pull/37) 固定测试头7fcec4f...真实会计经济未来分支：已完成D5的历史前缀相等，指定未来D8–17行业/企业容量、需求、实际服务成本，D10w0披露；10组公开已知种子×5机制的原生[52267612095](https://github.com/111ignore6/marketworld/actions/runs/52267612095)通过。真实生产/支付/财务及现金守恒，不写股价。组合材料冲击目标净利约少1061–1075万最小货币单位，两种子参考收益仍+0.879–0.976%，基准+2.007–2.096%；需求单冲击也可能因重新分配引起网络输出上升，成本单冲击提高真实支付但产量不变。此前两个原生前置失败（lint、Git祖先语法）全部保留。[原始证据](https://github.com/111ignore6/marketworld/tree/evidence/physical-director-forward-v1) `4edc633d39997be17d72d66bf0bdff47e211b57a`。

[PR40](https://github.com/111ignore6/marketworld/pull/40) 固定测试头6b97ad5...真实20/100 120+180的公开seed314159265两臂：[52269249456](https://github.com/111ignore6/marketworld/actions/runs/52269249456)独立回放成功，D10公告之前公共投影及36462次实际操作及成交的前缀完全相同；收到材料行业实际财务/冲击披露后冻结策略按实际可见买价5笔卖出全部真实成交，正常条件0笔此类卖出，毛卖出现金18103720最小单位（不是利润）；两臂可完全清算，实际收益正常+1.568249%、冲击+0.879911%。这是经济到信息再到实际决策/成交的可核验链，不含相同冲击下持有的反事实，不能证明卖出规则必然占优。[原生原件及初次lint失败](https://github.com/111ignore6/marketworld/tree/evidence/physical-director-exchange-pair-v1) `90e173a266cab4f7099048c38bbe7262070ca328`。该版本仍是预先选择经济命令的真实配对，并非此刻才由用户注入命令的实时交易；独立实时操作者原型在继续验证。

后续必须有真实操作者在运行中提交向未来生效的实体影响、匹配状态不改、公开/私密真相释放独立控制；达到此层后仍需多参与者可信隔离、真实模型时序与盲种子能力比较，不应自动把互动操盘结果加入正式排行榜。所有研究分支、已交付后端及本地前端保持不变。

## 18:20 运行中实体操盘原型：真实交易通过关键语义验证，原CI严格比较失败保留

[PR42](https://github.com/111ignore6/marketworld/pull/42) 固定实际测试源码 `d223b21fdd778e4a7dc22da7762f5aa87a92a708`、树 `79b1ebc9926c79eb2f4487c48aa1460733f08e35`。两次未进入实际市场的静态检查失败（37功能测试通过但Ruff、随后mypy阻断），原日志全部保留；最终 [52273656955](https://github.com/111ignore6/marketworld/actions/runs/52273656955) 37项测试、Ruff、mypy 前置均通过，**唯一一场实际原生验证执行完毕，但整体CI结果 `comparison-mismatch` 失败**。

在公开固定工程种子314159265，20/100市场120历史+180决策的真实进行中，独立可信操作者由独立进程在已完成第5天最后决策（decision36、tick156、rev31603、已持久化序号31893）收到当前状态绑定请求，使用私有受限通道提交签名的未来实体干预。申请和应用前后撮合状态、账本与已消耗公共信息保持精确一致（状态/日志承诺6d6776d3…），不替换撮合引擎，不重新生成交易历史。只将未来经济投影切换到经过前缀核验的方案，保留原私有账本与新投影账本摘要。后续真实财务与冲击在D10披露，5笔实际卖出全部和预设物理干预原生PR40相同。

最终实际53.36秒（工程快进，不是真实一小时），60831次持久操作、11215笔成交，独立恢复验证通过；与先前相同工程条件的预声明干预相比，完整有序操作/成交投影哈希6aa53efc…、全公共投影、前史与D10前前缀、经济账本、实际5笔反应成交、末端标记+1.012427%和全可清算+0.879911%等16项语义字段完全一致。原严格门槛唯一不匹配为独立账本密封链头摘要（历史预设1688c825…、运行中020bd22b…；序号均61296）。

独立源码审计确定这个跨运行门槛**结构性设计错误**：[v10_init.py](https://github.com/111ignore6/marketworld/blob/d223b21fdd778e4a7dc22da7762f5aa87a92a708/src/marketworld/storage/v10_init.py#L166-L176) 未提供参与者凭证时注册独立随机token；[service.py](https://github.com/111ignore6/marketworld/blob/d223b21fdd778e4a7dc22da7762f5aa87a92a708/src/marketworld/participants/service.py#L343-L350) `token_urlsafe(32)`并SHA256摘要；[sqlite.py](https://github.com/111ignore6/marketworld/blob/d223b21fdd778e4a7dc22da7762f5aa87a92a708/src/marketworld/storage/sqlite.py#L375-L414) 注册事件载荷包含凭证摘要且进入此前事件链摘要。独立核心源码小实验也证实同经济/动作、不同随机凭证可得到不同链头。正确性应要求各原生链自身独立通过且比较确定性业务语义；绝不删凭证摘要以求跨运行链相同。私有DB未归档，无法逐字节确认原实验凭证字段为唯一不同的原始事件。此处不改CI结果、不重新运行并不事后宣称原验收全绿。

[完整原始失败ZIP、四份作业日志、独立来源诊断和版本2离线比较](https://github.com/111ignore6/marketworld/tree/evidence/physical-live-boundary-v1/docs/research/physical-live-boundary-proof) `15d865966f0f04bd9cfcbab16f2f440ea62ac372`，原artifact18042530057 ZIP SHA256 `feb043cfc3b352651159f6005b441a2cea4baf7c77d7ea586eafd330070c017c`、CRC独立核验。离线比较原始两份ZIP精确核验16个语义字段，保留两原密封链头与 `original_ci_green=false`、`raw_private_chain_reverified_offline=false`；不声称离线重新打开原私有DB。运行中可信操作者未来干预的工程机制具备实质证据，原红色PR42和所有失败不覆盖。

**这一阶段的边界：** 消息导演PR41和实体导演PR42仍是两个独立科研入口；实时实体干预仅允许已固定的D5完成边界，以重新生成并切换未来投影证明可行性，并非任意时刻增量经济引擎，也没有真实敌对程序隔离、独立长期操作者持久存储或共享产品API。下一步可使用经过审查的事件合同统一两个入口并链接可信真实事件到提前私密事实发布，再验证同市场多参赛者的相对信息与动作影响。正式科学有效性及排行榜仍未验收；不追求完全理性、不强制负收益、不用性能数字掩盖体验及因果缺陷。用户原前端及稳定后端未改。

## 19:42 第四阶段：共同考试、Agent接入、独立判卷与安全

用户18:26要求持续直至完成，目标是有标准化能力考试味道的Benchmark，同时保留自由模拟器、人工操盘、场景及不同角色，不为榜单砍掉功能。18:29要求借鉴成熟代码及设计，固定9个公开工程参考、许可证元数据与可复用/不照搬的明确取舍见[BENCHMARK-DESIGN-20261228.md](BENCHMARK-DESIGN-20261228.md)；无上游代码复制或新依赖安装。用户此前已明确真实体验重于跑通和测试数量，不要求完全理性市场。

### 统一市场接口、提前事实与独立接入

- [PR43](https://github.com/111ignore6/marketworld/pull/43) `acc261db…`，Windows[52276857682](https://github.com/111ignore6/marketworld/actions/runs/52276857682)完成同一真实运行中物理冲击两组对照：公开信息组D10获得正常披露，合法授权组D6获得由已承诺实体行动衍生的事实（容量60%、需求80%、服务成本150%，生效D8–17，不泄漏未发生的实际财务或未来成交），独立控制和定向信息作用。相同31,603个先前持久操作/成交、完整经济账本与公开信息、相同4411股卖出，真实4/5笔成交分别在D6/D10；提前组最终全可执行清算收益0.828898%，公开组0.879911%，−5.1013基点。信息提供机会而非强制获利。[原生证据](https://github.com/111ignore6/marketworld/tree/evidence/physical-selective-fact-v1/docs/research/physical-selective-fact-proof) `bc44d237…`。
- [PR44](https://github.com/111ignore6/marketworld/pull/44) 联合初版独立实际安装失败，FastAPI富响应类型导致启动前拒绝，原CI及多名从零体验原件保留。修复后[PR45](https://github.com/111ignore6/marketworld/pull/45) `3d3d6237…` 原生[52280477432](https://github.com/111ignore6/marketworld/actions/runs/52280477432) 五个实际标准20/100连续120+180通过：自由操盘实体干预、公开谣言及更正、竞赛预演拒绝随意干预、提前事实和公开对照。原真实交易/公开账本与PR43一致，[独立事实及原件复核](https://github.com/111ignore6/marketworld/tree/evidence/product-fact-independent-review-v1/docs/research/product-fact-independent-review) `2e5e0d6…`。安全体验还发现Linux默认可选uvloop传输不兼容，原样失败保留；[PR46](https://github.com/111ignore6/marketworld/pull/46) `074e0469…`只对产品绑定已验证的标准asyncio事件循环，允许默认声明依赖完整安装，Windows/Ubuntu[52281880336](https://github.com/111ignore6/marketworld/actions/runs/52281880336)全市场实际180、终局ACK、边界和回放均成功，跨平台原件[归档](https://github.com/111ignore6/marketworld/tree/evidence/product-loop-native-v1/docs/research/product-loop-native) `c56a473…`。
- 独立首次使用A：PR45直接跨工具环境 localhost 不通；一次明确标记的同命名空间公开/自身信息转接，实际180次HTTP、9预提交人工判断窗口和171明确持有，共11真实操作、9实际成交、最后一轮真实卖出和终局ACK，账面+0.440879%仍有5持仓。[体验原件](https://github.com/111ignore6/marketworld/tree/evidence/independent-first-user-q-v1/docs/research/independent-first-user-q) `bacd4556…`。独立首次使用B：PR46默认依赖真实外部接入成功，180决策、7股买入及1股卖出、178持有、终局ACK；实际现金99975964+剩余6股F05标记24168=100000132，假设按真实终局盘口全清算100000112。独立复核导入实际成绩查询成功，但原提前锁定协议v1错误对实际v2，严格拒绝。另作同原始证据的回顾性诊断，不追认原资格或混入可比较榜单。[独立体验及回顾性导入](https://github.com/111ignore6/marketworld/tree/evidence/product-pr46-independent-rehearsal-receipt) `317d5b1…`。这是准参赛体验（非180轮实际大模型推理），不夸大远程接入，保留失败。

### 安全与篡改

实际独立标准用户的Windows托管CI测试证明：参赛身份与操作者SID不同，不能读写受保护的实际程序副本与合成操作者文件，但可合法HTTP180轮、真1股成交，重复请求无第二次成交，确认终局并独立恢复，临时身份及目录已清理。联合接口真实测试[52281513741](https://github.com/111ignore6/marketworld/actions/runs/52281513741)及原始证据[安全分支](https://github.com/111ignore6/marketworld/tree/evidence/security-native-proof-v1/docs/research/security-native-proof-v1) `f599434…`。实际合成同用户测试可读写操作者文件，环境过滤绝非安全沙盒；对复制DB初始现金+1、封存块单字节篡改均独立拦截。真实接口scope、异常JSON/超大/重复请求、旧版本、越权、并发及总截止、榜单写入/非法修改均有相应验证。新安全测试某原旧HTTP回归10s超时失败保留，唯一独立原样复测通过但原因未确定。此隔离是选定ACL路径/宿主测试，并非用户机器已设置或普遍恶意程序安全认证；自由模拟不被强制沙箱，正式竞赛需要可信隔离和操作者权限。

### 标准化题型及可比较成绩

12个已知种子原生实际案例按两种子×谣言/供应危机×全量反应/分级风控/持有，连续120+180且独立回放，Windows[52276685830](https://github.com/111ignore6/marketworld/actions/runs/52276685830)全部完成，Linux/Windows行为、真实成交、风险和收盘结果一致。两组谣言全量反应交易额约为分级风险4倍，降低回撤但牺牲净收益；确认冲击时两个主动策略动作及收益完全一致（正对照）。不给交易多/自动卖出加分。[原生题型](https://github.com/111ignore6/marketworld/tree/evidence/exam-policy-native-proof-v1/docs/research/exam-policy-diagnostic-v1/native-proof) `3c5df116…`。可选预测能力试验预先锁定公共参考估值问题（不是实际股票价格），两个公开种子×两种概率规则，120/120真实及时预测收据及4场交易回放。两规则实际交易完全一样，因此经济结果相同；供应10/30次下降，历史概率Brier0.28412、趋势0.11667、均衡0.25；谣言0/30下降，历史0.01415、趋势0.09，暴露题型基率过易，不能调分数制造区分。[原始预测证据](https://github.com/111ignore6/marketworld/tree/evidence/forecast-slice-v1) `285683b4…`；可复用严格[可选预测合同](https://github.com/111ignore6/marketworld/tree/experiment/optional-forecast-contract-v1) `8b02dcf2…`13测试，不是生产路由、强制考试项或正式模型评分。

独立实际成绩登记四个真实工程世界及只读榜单原生[52277215079](https://github.com/111ignore6/marketworld/actions/runs/52277215079)通过，冻结独立世界、策略、版本、预算、结果回执；修改程序、回执、原始报告及重算错误180期为181期的报告仍拒绝。[实际原生榜单原件](https://github.com/111ignore6/marketworld/tree/evidence/exam-cohort-registry-research-v1) docs child7804eb30…；允许独立维度和冻结可选综合，未默认综合分。

### 实际统一脚本考试及榜单

[PR47](https://github.com/111ignore6/marketworld/pull/47)固定情境合同19原生测试绿色，预注册命令、受众、发布时刻与种子承诺，不能自由改写过去；[PR48](https://github.com/111ignore6/marketworld/pull/48) S源 `0f733372a13e5a8f9928a3791f6064f0738170a7`、树`8285309a6981fc4b5783ca02bb8ce635794aa62e`，独立源文件图摘要29463df3…，实际安装、只读榜单查询和模式隔离，源端原生前置[52284112816](https://github.com/111ignore6/marketworld/actions/runs/52284112816)通过。先冻结实际S、public known seed314159265、同一场景plan、同30s/180/600s/1GiB预算和两名独立策略程序/argv，原B协议不符在赛前修正，仅改变传输版本身份，行为不改变，无世界已开。赛前[承诺](https://github.com/111ignore6/marketworld/tree/evidence/scripted-exam-two-entrant-precommit/docs/research/scripted-exam-precommit) `914a937…` launch SHAbe13cf42… 。原[52285419594](https://github.com/111ignore6/marketworld/actions/runs/52285419594)两场实际完成、严格判卷写板后漏import json阻断发布，原CI红及无可用榜单事实保留。只有一次单独命名的相同公共工程seed确定性复现，无改参/重选，额外独立样本数0；修CLI并增加先保存安全原始板/状态再查询的always上传。[原失败及复现承诺](https://github.com/111ignore6/marketworld/tree/evidence/scripted-exam-two-entrant-precommit)；复现承诺SHA2b92b405… 。

[真实复现52286564400](https://github.com/111ignore6/marketworld/actions/runs/52286564400)两名真实外部HTTP策略程序、实际同脚本、180决策、独立市场/台账/实际成交/终局ACK回放、只读榜单查询、修改拒绝及恢复全部通过。原始safe artifact18047136644 SHAa346754d…与查询18047515653 SHA5affb66a…均独立CRC/SHA核验；榜单canonical SHA3997f41a3c77f43408485ffb12e592b985c3ecdbf11792ada912e14535a6f507，receipt root ba1748bc…，[安全榜单及证明](https://github.com/111ignore6/marketworld/tree/evidence/scripted-exam-native-reproduction-proof/docs/research/scripted-exam-native-reproduction) `2360da25…`。

| 独立参赛策略 | 实际账面收益 | 终局盘口全可执行清算的假设收益 | 最大回撤 | 真实成交 |
|---|---:|---:|---:|---:|
| A risk-aware | +0.948457% | +0.845106% | 0.053811% | 20 |
| B reference-value | −0.000105% | −0.000105% | 0.002313% | 10 |

A实际现金55,365,413、剩余15,280股5家公司账面45,583,044，未真实全部卖出；B实际现金99,999,895且无持仓。显著活动与风险取舍；单个公开seed不能作统计归纳或正式模型比较，也不是新秘密盲测。两场DB 3,510,272/3,502,080B（约3.35MiB），wall111.87/108.95s、峰值RSS121.0/120.4MB（约115MiB）、工作区53.38/53.41MB（约51MiB）。榜单list/detail200，未知404，POST405，篡改409，恢复200。每条账本自身验证，公开只含安全原件和独立承诺，外部不能据此重开私密DB。

**仍在继续：** PR49可下载便携包实际验证、真实一小时HTTP模式而非当前加速180决策，保留旧模拟器入口及用户本地前端。此前PR35 V1真实720/180、PR36短时延迟并不能直接认证统一S V2。先分离720行情发布、180参赛决策，短原生HTTP V1实时2s基线，再独立固定较长预算/应用时点与V2 24窗/实体事件映射。预测合同与可用生产接口分开；没有正式真实模型/隐藏种子资格则不发布正式模型榜单。用户要求直至完成，以上是在进行中的产品交付里程碑，不是停止工作或正式考试有效性的笼统宣告。

## 20:09 Windows便携产品交付与完整加速时间网格

用户19:49明确每30分钟具体报告；19:52再次明确完整真实一小时正式验证暂缓以节省开发时间，但必须运行完整加速验证。此前原始V1真实一小时证据不变，不能用加速时间冒充真实一小时。

### 已交付的实际Windows便携版

[PR49最终包构建及原生独立解压](https://github.com/111ignore6/marketworld/actions/runs/52289944775)全部通过，最终包装源码 `a5ce9939e20e45eb45c2ca7a9e961c3b9b7617e7`，宿主兼容源码为[Doctor专用修复PR51](https://github.com/111ignore6/marketworld/pull/51) `3a3f03018c0801c684f2e74ea9674bfef9693767`（只修复中文路径编码误判），原S评测模块逐字节一致，榜单明确属于原S/T工程版本。两次构建前置红因原状态证据CRLF与Git文本属性冲突，保留原字节修复；第一次实际ZIP生成但新环境Doctor失败。独立同ZIP诊断确认真实导入已成功，旧自检打印含中文安装路径时Windows cp1252报UnicodeEncodeError，其他六项检查通过。仅去掉不必要的路径打印，保留实际所选解释器导入与非零失败门槛，增加真实中文路径/导入失败两项回归。原红证据完整留存。

最终内包 `MarketWorld-product-win-x64.zip` 21,133,639字节（20.15MiB），SHA256 `087d488ffa86752f82810ae4bbab6cf652c041bb3a4039ff0cc7a1d344f6fa31`，1649成员CRC、路径检查、44映射模块及Doctor/客户端精确字节由不同代理独立核验；无私有数据库、凭证或隐藏运行数据。用户文件库原件已发送（聊天附件超过20MiB，改以授权Library链接，不是另造包）。原 `Start.cmd`/`Batch.cmd`/`ControlServer.cmd` 等13个已有启动器/支持文件字节相同，当前新包原生实际验证旧Doctor/Start/Batch help，完整旧产品链证据在先前Windows包，不声称此重跑覆盖全部。新 `ProductSession.cmd`、`ProductClient.cmd`、`ProductBoard.cmd`、`ProductPrepareExam.cmd` 及 `PRODUCT.md` 保留独立自由模拟/竞赛预注册/榜单。真实干净Unicode中文路径，无系统Python PATH、错误赛前承诺在ready前拒绝、真实独立包装180决策、1笔真实1股成交、公开/私密正确释放、终局ACK、独立实际回放60,794次操作/11,193成交、DB3,510,272B、约78.85秒。此包装试验是额外工程交付烟测，不计原两人竞赛独立样本。[原生完整交付证据](https://github.com/111ignore6/marketworld/tree/evidence/windows-product-portable-verified-v1/docs/research/windows-product-portable-proof) `f2876a60bbab399152b04bb00b7bd5c174659451`；[独立库存与安全检查](https://github.com/111ignore6/marketworld/blob/evidence/security-native-proof-v1/docs/research/security-native-proof-v1/PR49-FINAL-PORTABLE-GREEN.md)。目前此前完整加速180独立决策及预注册同题竞赛可用；该已交付包不包含下面新开发的独立720行情版本，不能混为既验收。

### 新720行情/180决策HTTP路径

独立验收合同 `ffc9e2f…` [原生先前证据/测试](https://github.com/111ignore6/marketworld/tree/experiment/delayed-paced-acceptance-v1)，实际旧V1一小时审计及延迟12秒短时证据、19条验收测试。按最新用户优先级不再次运行整小时。新[PR50](https://github.com/111ignore6/marketworld/pull/50)真实Windows[52289132291](https://github.com/111ignore6/marketworld/actions/runs/52289132291) 20/100连续120天前史+实际60.0006965秒/12次5秒行情/240条实际证券报价、3个2秒决策、真实2笔成交与1次持有、2433背景正式操作、最大开始迟滞0.5418ms、关闭0.6965ms（原50ms门槛），三次实际响应27.29/18.43/51.07ms；独立回放/终局确认，源端原tuple/JSON比较失败完整保留。

V2生成器网格检查2公开种子×5场景：24窗与6窗同日实体账本/历史/企业/private event schedule，180个决策原点对齐到24窗中的1+4(r−1)，普通公开事件仅在原点释放。物理操盘不照搬旧tick156/157；24窗版本D5完成tick264、D6授权事实tick265，独立数据对照和场景版本明确。

两个已冻结公开工程计划的[PR52](https://github.com/111ignore6/marketworld/pull/52) source74eda85… ，V1与V2脚本各实际加速完整720行情/180HTTP决策/14,400证券报价，分别6/7真实成交、V1/V2实际wall约144.19/145.92s，无真实小时等待；V2预授权物理影响接受边界tick264，事实仅round37，公开谣言/更正w9/17、公知物理D10 w241、一笔事实驱动实际卖出；真实账户/行情/动作payload、独立第二进程全回放和ACK通过，独立公开/私密日志。原未compact DB63,451,136/63,688,704字节，在独立副本上用既有安全终局compact产生15,257,600/15,388,672字节，约−76%，原DB哈希不变且复制后独立回放720报价/终局状态成功，不宣称相比不同版本已无资源开销。独立公开诊断版板查询成功，不能比较不同经济世界作为正式排名。原生两组[52291800104](https://github.com/111ignore6/marketworld/actions/runs/52291800104)正在执行，暂不声称native通过。另正在准备真实用户可启动的独立paced可选入口及安装验收，不改已发包或原S，后续发布版本注明区别；完整真实一小时按用户要求暂缓。


## 20:28 双引擎 Windows 完整加速及真实首次接入

原生V2 [52291800104](https://github.com/111ignore6/marketworld/actions/runs/52291800104) 的 V2 实际组成功（273.36秒），V1在开场前的旧强制关闭socket检测因Windows错误10053而前置失败，因此该总run为红，原榜单步骤跳过；不是V1实际市场失败。仅测试承认Windows 10053/10054强制关闭等价，超时或未关闭仍失败，生产宿主、计划和参赛策略不变；[41a1cded子提交](https://github.com/111ignore6/marketworld/commit/41a1cded8287e7d2974463ab8dd43c52f64ccb69) 的V1实际组 [52293076249](https://github.com/111ignore6/marketworld/actions/runs/52293076249) 成功（333.74秒），并未重跑已经成功的V2。原生两个实际组各720个行情tick、180个HTTP决策、14,400条证券报价，分别6/7真实参赛成交，145,645/145,876正式背景操作，独立回放、终局ACK。原生原件artifact分别18048058878、18049072497。两个不同市场配置是诊断性证据，不能据此正式排名。另一次仅榜单的原生[52294833874](https://github.com/111ignore6/marketworld/actions/runs/52294833874) 因冗余Git提取JSON的CRLF使原始ZIP成员字节对照失败，未开市、未发布榜单；保留原红，下一步使用经过哈希验证的原始ZIP成员作为唯一权威来源，不放宽原件验证、不重复任何市场。

真实首次使用新版启动入口：独立代理首先发现120天前史未在HTTP暴露、最后成交/挂单等终局信息缺失。可选新入口补齐实际历史行情、本人账户、成交游标、最终订单回执及尚未成交挂单，保留原产品；首次独立外部客户端误用GET提交决策返回405（无成交），保留失败并只改POST运输层，冻结策略 `f288cef71ad780ed22a7b7c56408795364f8a3bc814291c4ab6ef82fc5f00f96`，原策略不变。实际本地安装入口V2完整运行144.68秒，独立客户端成功接入、获得120参考及2,400实际交易历史报价、720行情/180决策，最后round180真实两单即时买成交1股与仍剩1股挂单，真实接受回执、末笔成交和挂单独立返回，ACK200且不强制清算。原DB63,705,088B与独立compact副本15,425,536B（约−76%）。额外全私有成交验证首次未通过，由于封存后的hot-only SQL查询为空，而权威durable timeline仍有实际成交；必须从不可变封存日志独立重建并核对，不能视此为已验收。完整原生新入口和便携包仍待验证；旧交付包未更改，勿与此新功能版本混淆。用户要求暂缓整一小时正式运行，完整加速标准保持。


### 20:36 完整独立核验和新入口定版

[PR53](https://github.com/111ignore6/marketworld/pull/53) 精确安装入口源码 `e980884f9aaf5ef179850b83f6069233232c0907`，tree `e1b208cd78bdc3a1d270e3b0f87226af6e61ffe1`。独立原始客户端记录共180完整参赛包、202回执、720公开市场feed；120参考历史+2400实际历史成交价格中3条无成交为空（非假造价格）。真实13笔唯一参赛成交中8即时、5稍后被动成交，实际成交29股；最后一轮即时1股@3544成交，另1股@1770挂单未成交。独立首用代理以逐轮资金/持仓校验所有180观测：实际现金99,920,263=100,000,000+10,812卖额−90,504买额−45费用；可用99,918,493+预留1,770；5项未平仓持仓、账面权益100,000,531，非清算收益。严格唯一递增游标，终局返回未见成交、两实际回执、剩余挂单、ACK200。第二独立封存数据库读取现已成功从权威durable timeline重建并核对所有180私有页面和13实际成交；支持的恢复writer sealed-fill查询另在复制DB验证，内部hot-only只读辅助方法的问题在此次支持API不可达，保留说明，未改变市场原件。没有市场重跑。首次GET405和初版独立hot-only查询失败均留存。Windows新版带真实独立客户端便携包待最后一次完整加速实测，不重复一小时。

原始两引擎原生ZIP按不可变成员字节修复榜单验证，不重新开市，[52295343150](https://github.com/111ignore6/marketworld/actions/runs/52295343150) 全部通过；诊断榜单 canonical SHA56ce71d00…，实际安装只读HTTP list/detail200、unknown404、POST405、tamper409、restore200。原件安全CRC/hash及诊断榜单证据[独立归档](https://github.com/111ignore6/marketworld/tree/evidence/paced-http-full-native-board-verified-v1/docs/research/paced-http-full-native-proof) `94e0adad97d6c056911dde5472011c556b734cd5`，不替换原同题工程榜单、不是V1/V2排名，更不是正式盲测。原始CRLF红保留。现进行最后新入口Windows便携整合，已有PR51 Doctor UTF-8中文路径窄修将精确追踪合入新的候选包装源码；旧已交付包及旧启动入口不改。


## 20:47 新版便携完整原生验收及错误输入防护

在真实产品安全复验中，[独立证据](https://github.com/111ignore6/marketworld/blob/evidence/security-native-proof-v1/docs/research/security-native-proof-v1/PR53-PACED-SCOPE-AND-DUPLICATE.md) `af4fe59ac7ff6c4666894837e29cb7501179f2de`：28项实际HTTP范围/权限探测通过，没有公开历史、行情游标、账户、操盘权限或私有受控事实泄露。在原PR53真实短会话输入同一批两个相同submit ID，接收端返回202，第一项已经持久化tick121，第二项触发order ID reused使本参赛会话退出1，独立同级会话仍然200；没有完成报告。属于可诱发自己的异常会话而非跨世界篡改，但不符合稳定接入体验，保留红证据、不以文档规则掩盖。

独立窄修[PR55](https://github.com/111ignore6/marketworld/pull/55) `8019ed8b8146519301c964a3823962a8120cb22f` tree `732901d00f434b429eda97d76c428052c5504497`，在同一锁下先处理完全相同重试幂等，然后校验新submit ID在本批及全会话以前接收ID的唯一性，违规409先拒绝、不会消耗新ID或留下部分动作。四项实际HTTP回归、静态mypy/Ruff；独立真实5.574秒短实验：同批重复409、持久化0；正确同轮202且精确retry返回already_received、真实成交1；第二轮旧ID409、持久化仍1；正确不同ID202、真实成交1；恰两次durable动作tick121/125，第三轮待决策，host /contract200仍活跃。部分运行有意终止、没有完整成绩。纯校验此前180条真实合法决策全部仍通过（9唯一submit ID），不重跑市场。[修正独立真实证明](https://github.com/111ignore6/marketworld/blob/evidence/security-native-proof-v1/docs/research/security-native-proof-v1/PR53-DUPLICATE-CORRECTED-ACTUAL.md) `b9c6ac6dde46b93eb73c905e9259fc74e100afc4`。

[PR54](https://github.com/111ignore6/marketworld/pull/54) 原生完整新入口便携[52296689918](https://github.com/111ignore6/marketworld/actions/runs/52296689918) build和fresh均通过，包装源 `7fcde7cfc8f19a38c52bc5dadc254a444d6b3d41`、tree `291effb57813071bd4119df71022ca93a40d6535`，明确整合PR53+已验证Doctor兼容 `a73904f84e7ff97d179c638dfc10346f1328b3f7`，44+7源映射精确。原版待替换ZIP内件21,158,675B SHA256 `e6c3cb01002401bc400fe4c9b97242c7f91a1b851827a3305758c1ad4da736b2`，artifact18049693420，1660成员54,674,027B解压、独立CRC/路径、无敏感记录。旧启动/支持脚本保留原字节，新增独立paced入口；Windows实际中文干净路径、无系统Python、真实完整20/100 V2、120天前史、2400实际bar、720市场/180决策、13真实独立成交（8即时5延后被动）及最终一立即成交、一挂单残余、ACK与180全私有页面封存回放通过；实际host325.48秒，整体含独立复核386.82秒，数据库63,705,088→15,417,344B，双只读榜单查询通过。安全下载证明artifact18051840548 SHA256 `2b2a858364d7746a221fc9c4034405288ad3c2f273a32839fac5448bcb9dd081` CRC已独立核对。原版没有PR55重复订单防护，因此不作为最终交付；原证据保持原身份。

最终候选单独整合PR55窄修 host `2e85e07689dfcf980e0ce253c6f6d599839bd71f`，新包装子 `19579b385cd0b294ff8bf27329b3fed06f8d6696`，相对PR54仅8个文件（两个Guard源码、文档/测试、workflow/属性/证明及harness），其余不变。最后验收原生短真实2决策重复ID正反路径，复用上述原全720/180合法产品实际、180条原读数的guard纯校验及修正后短源实测；不冒称新guard包又跑过完整720或真实小时。当前正在执行最后guard包验收，成功才交付新ZIP，旧标准180交付包保持原件。


## 20:50 最终修正版 Windows 原生便携交付验收

最终[PR56](https://github.com/111ignore6/marketworld/pull/56) 独立[52297996959](https://github.com/111ignore6/marketworld/actions/runs/52297996959) 原生build/fresh均通过，精确包源码 `19579b385cd0b294ff8bf27329b3fed06f8d6696`，精确兼容+guard宿主 `2e85e07689dfcf980e0ce253c6f6d599839bd71f`。最终内ZIP `MarketWorld-paced-product-win-x64.zip` 21,159,779字节，SHA256 `637f83f5f9e72c744879b10857609d2690b85973d4ca85e770b325c88d888676`，外artifact18050623851 SHA256 `b784fa7d9b08796f26afcd9faf1d109504a9964962e74c35b6a96a4e9155092a`，全部1660成员CRC有效、总解压54,676,750字节，无不安全路径、SQLite/私密/凭证发现。对先前全程原生包逐成员比较相同集合、1655项字节一致，只差两paced guard模块、RECORD、PRODUCT-SOURCE.json、PACED-PRODUCT.md；44+7源映射与guarded宿主Git对象一致。

独立冻结真实原生短试验18.891秒：中文干净解压路径、无系统Python、旧Doctor/Start/Batch help及双榜单实际通过；同轮重复ID返回409且持久化0，正常修正202+真实成交1，精确重试202/already_received；第二轮旧ID409且仍只有1项持久化，正常新ID202+真实成交1；完整独立原生核对恰两项参赛持久化tick121/125且host contract200、第三轮pending，主动停在部分验证边界无完成报告。最终证明 artifact18050872805，SHA256 `7a0139d23cd688fdf13d90a3f2781bd71ca78ac3d3dfa81c5c6b6b2a575fcd3d`，独立ZIP CRC、安全库存、原生结果证据[归档](https://github.com/111ignore6/marketworld/blob/evidence/security-native-proof-v1/docs/research/security-native-proof-v1/PR54-FINAL-GUARDED-PORTABLE-GREEN.md) `8076cc01e3430d83eef315cffc07666c633ddefa`。原完整真实原生便携包[档案](https://github.com/111ignore6/marketworld/tree/evidence/windows-paced-portable-full-v1/docs/research/windows-paced-portable-full-proof) `081d9f0f15d14b2740c05029b5668993ccf194ae` 仍为独立原证据，不替换不覆盖；旧缺陷报告保留。最终guard版本是原全程真实Windows + 原180合法决策全通过新校验 + 精确最终原生正反短试组合资格，不声称最终版本另跑完整720/180，也不声称真实1小时或正式盲测。用户本地未改动，保留自由模拟和旧入口、新独立paced入口以及基线同题工程榜单和新版诊断榜单；用户前端自行设计不在本阶段修改。此版本适合后端工程交付/本地接入，正式隐藏seed外部模型排行榜和完整新实时一小时另有条件，不能以工程测试代替科学结论。


## 22:14 实际再验收：两独立参赛者与市场科研门槛重新打开

用户21:57明确前端自行开发，只推进后端；21:59要求两个独立代理真实使用临时市场。22:14明确拒绝用偶然成功/性能作为市场验收标准，重点转为跨种子、跨条件的真实市场有效性可靠性。先前Windows交付及工程验证仍然有效，但**科研市场验收尚未完成**。

[独立使用和后端接口验收档案](https://github.com/111ignore6/marketworld/tree/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience) head `7336942d8bed0be20a57c461499b4bb6af81f6b6`，exact guarded host2e85e076…，冻结两独立客户端及同已知工程V2计划的赛前承诺 `bbc66cd7cf2af6650efec6e1e8f8c31c68d6891762e3298e45a8927205fe8040`。Linux提取原最终便携源，不是新Windows原生；两个独立等条件世界各实际完整720行情/180决策及ACK，独立全部360客户端请求hash/host ingress、交易回执、资金/持仓、封存成交及回放一致；未调用外部模型或声称180次LLM。

| 实际指标 | A | B |
|---|---:|---:|
| 成交笔数 | 60 | 283 |
| 买卖合计股数 | 18,248 | 151,548 |
| 真实买额/卖额（minor） | 32,023,162 / 32,343,874 | 251,346,877 / 251,621,533 |
| 手续费（minor） | 32,162 | 251,352 |
| 实际终局现金与账面权益 | 100,288,550 | 100,023,304 |
| 已实现收益 | +0.288550% | +0.023304% |
| 最大账面回撤 | 0.3154% | 0.09845% |
| 实际运行 | 176.455s | 177.205s |
| 压缩DB | 15,429,632B | 15,466,496B |

二者均主动清仓、无剩余单，host未强制清算。真实手续费显著影响策略收益（B费用约占其毛交易剩余91.5%）。同120天前史、720公开外生行情输入及实体账本；首轮实际行动不同、第二tick报价不同。14,400证券×tick最佳买/卖**价格**差异分别910/743，实际last价差733（5.09%），价差中位0，最大last价差11tick/21.06bp；最终全部last价格相同。可观察市场成交量75,491/208,790股，参赛者占24.17%/72.58%，不是可忽略量级。真实匹配、价量、资金及成本非随机分配；但价格发现/行为反馈偏弱，单一已知种子无法判定总体有效性，更不能正式排名。[安全聚合](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience/safe-comparison.json)；[详细独立结论](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience/FINDINGS.md)。

同已知计划短配对冲击[实际安全结果](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience/impact-safe-result.json)，冻结规则脚本SHA70ab2cdd…，匹配same120前史及首报价，真实hold vs一单F01 4324@5267全部成交，资金100m→77,214,105，下一tick最佳价+last一致，后续0–3tick价差，仅第三轮后13个真实行情边界有意部分停止不发分。随后独立opt-in aggregate读取发现该最优价总量8650而FIFO首单4324，故真实冲击只消耗约50%最优价总量，不能称为吃穿价位/市场冲击失效。当前maker中心(3×公开参考价+last)/4+shading，库存偏移有界；价值参与者也用公开参考价，构成潜在强锚定机制，但因果强度仍需跨种子和真实剂量研究。

[后端对接单独契约](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience/BACKEND-INTEGRATION.md)明确实际/参考前史区别、bearer范围、实际回执/游标、终局主责、HTTP错误形状、无通用OpenAPI/CORS、不同localhost端口需同源反代；不改用户前端。原paced Plan固定已知seed/planSHA、2s实际决策预算，非通用新盲测。正进行三条研究：多seed的实际成交量级/价冲击匹配、供需及消息的实际传导匹配、冻结两策略+cash跨seed完整比较。必要独立版本化试验driver，不改默认、不用挑选种子/漂亮结果或强制盈利。综合科学门槛待这些试验及失败原因处理后再判定。另opt-in版本化聚合盘口只读旁路在独立源prototype实测（不改旧tuple语义、已交付包及默认评测），正在另行提交。


## 22:30 多种子真实市场研究：经济传导与微观冲击

按用户22:14最新要求，现阶段优先研究市场本身合理性/可靠性，不把后端速度、一次通过或一次赢家即当市场科研验收。

### 六种子 × 三经济环境：18场实际完整市场

[安全证据](https://github.com/111ignore6/marketworld/tree/evidence/economic-transmission-six-seed-v1/docs/research/economic-transmission-six-seed-v1) exact `914dbbd043bb47059b92b1d1377a8773ddd71778`，预承诺 SHA `d2e3ef7f9af4532919fccd12511893d394f1227ee351bc71853cc9af2b6408c7`，冻结driver340ca0c9…；SHA256固定标签独立导出6 seed，三组分别normal/supply_crisis/false rumor+correction。实际current guarded source V2 20/100、连续120天前史、6个窗口/日180完整实际决策 Linux（**不是24窗新版720或新原生Windows**）。18/18实际持久化、终局、网络经济、独立恢复均完成，第二独立成交时间线核对64,800实际quote/tick/OHLC/量/额观测完全一致；初始独立核对误把首笔成交当open失败保留，按预承诺initial_price_ticks修正独立核对，无市场重跑。安全ZIP116,138B SHA256 `181b87cfbaff18cf199531de2055bff4f7c20bc1c518ebd78bd906a80d2460c8`，远端内容逐字节复核，未上传raw私有账本/数据库。

| 预注册对照机制 | 六种子真实效果 | 注释 |
|---|---|---|
| 材料供应受损D5–12 | 实际产能约束96/192企业日生效；96/96实际产出减少；产出均值−51.88% [−54.71,−46.47]，支付−19.77% [−21.56,−18.55] | 实际资源与财务支付非指定股价 |
| 供给冲击公开后D7–14 | 材料last成交价比各自normal −270.28bp [−274.70,−264.99]，6/6负，公开后期−269.94bp | 参考价D7–14−111.92bp；真实成交与参考差异，lag0 corr .8878/lag6 .9075，仅该窗口 |
| 虚假消息及澄清 | 真实私有网络经济账本与参考字段6/6完全同normal；能源实际成交价−211.71bp [−222.56,−204.19]，6/6负；更正至D10−1.35bp，后期+.24bp | 消息改变真实交易行为，不凭空改变产值 |

谣言期实际spread14.62→18.04bp、匹配交易股数均值279.5→462.3；供应公告后spread14.54→17.16bp、748.5→1189.3。18场均观测双边盘口100%、背景提交0拒绝，公司/外部现金非负；流动性可能过于理想化，不能因通过就作真实市场外部统计校准。这个试验有实际经济/信息传导证据，不证明任意策略信息利用一定获利。

### 六种子 × 三真实订单剂量：18场实际短市场

[复现安全证据](https://github.com/111ignore6/marketworld/tree/evidence/matched-orderflow-dose-v1/docs/research/matched-orderflow-dose-v1) exact `e78cee11d6b52b98b5bd1ee0fb7fadb94d38c8f1`，冻结源driver SHA `70c006a9979062d8acde4f771664d2b7329e54e7e2d9deb3fcce3ecf87e23208`，6 seed314159265(旧anchor)/17/41/73/101/137，exact guarded market settings的独立V2研究driver（固定已知seed的发布Plan不声称多seed），20/100、24窗、同seed120天真实前史及首个背景tick字节相同，复制后hold/中等half FIFO/全部aggregate best ask三真实Durable匹配分支至13tick，18/18封存/只读状态、账本核验；有意部分运行无完整成绩。

中等单6/6成交1,515–2,895股，立即减少当价位数量、报价不变。大单6/6全实际成交6,066–11,612股，恰两个不同卖方FIFO订单（研究私有审计证实、不公开身份），消耗整个aggregate top且当时无更深卖价，立即没有ask/mid/spread（非0），未触发现金上限；真实订单额占初始现金约45.5%，整个13窗口成交量占82.59–90.84%中位88.72%。下个市场tick全6恢复卖盘，大单+1相较hold的mid高6/6、中位1tick，+4/+12高5/6、中位1.75tick；ask高4/6及5/6中位1.5tick，低剂量ask高2/3/4 of6、中位0/.5/1tick。方向与剂量存在可复核差异，价格持续影响很小。市场真实有效地响应流动性和费用/资金压力，但每次报价同一价位、逐tick撤单重报、75%市场参考锚有结构性微观局限。

新研究独立候选只改**报价层级**，仍75/25 anchor、相同基础库存和现金费率约束、拆分现有数量成最多3个价位、不注入免费流动性、稳定versioned slots/cancel/prefetch/group cap，禁止默认变更。冻结candidate SHAe1c12884…、diff b5a95647…、6新seed211/307/401/503/601/701、driver8b8bf0e…，同真实120前史，formal first refresh才改变profile，与base使用同instrument、绝对qty/limit (baseline ask+3 base spreads，≤50%cash)，hold/moderate/full 36对照及6独立relative-top辅助臂（42真实短分支计划）；1200单元生成案例old-off等价、总qty/fee/unique slots先验已过。对照包括相同剂量跨profile及mid/价位深度、流动性是否断层、恢复、费用、持续’impact，不调试seed/强制收益。此前25%锚定研究未证明策略分辨能力更好，故暂不同时改变锚权。候选思路参照开源[ABIDES AdaptiveMarketMakerAgent](https://github.com/abides-sim/abides/blob/master/agent/market_makers/AdaptiveMarketMakerAgent.py)多价位/成交量自适应spread及库存偏移，以及原[ABIDES论文](https://arxiv.org/abs/1904.12066)，未复制代码。

### 独立策略跨种子矩阵（仍运行）

[预注册研究档案](https://github.com/111ignore6/marketworld/tree/evidence/postdelivery-strategy-matrix-v1/docs/research/postdelivery-strategy-matrix-v1) SHA cdefe75b… ，4 fresh预冻结种子2026122801–04×原两冻结独立策略及cash=12完整真实V2 720/180世界。单独research Plan subclass仅允许seed变更及身份承诺并保留原V2事件/实体模板，不是已发布Plan支持多seed。22:30实际9/12完整/逐180 HTTP、持久化fill/fee/position、ACK及同seed外生账本全过；末组三臂在跑，不宣布最终。已完成的前三A +.524384/+ .384252/+.649368%，B −.137349/+.146583/+.095196%，cash0；差异真实但还未四组全，预设规则、不重挑。

### 新盘口API（独立可选，不替换已交付版）

[PR57](https://github.com/111ignore6/marketworld/pull/57) opt-in published same-tick aggregate-top-depth-v1 public sidecar: 默认原tuple/FIFO、旧projection/评分不变，bounded cursor/no private identities，gross含自己且halts非保证执行。实际20/100两源13 boundaries旧投影及前史完全一致，520side中370 FIFO≠aggregate，F01 FIFO4324 vs gross8650。原生首次前置[52313960585](https://github.com/111ignore6/marketworld/actions/runs/52313960585)红，因为普通pip wheel checkout默认bundled plan CRLF raw SHA不符，正确fail-closed、未开市。仅harness child47abd710…用独立repo canonical exact raw已冻结plan；[52314645705](https://github.com/111ignore6/marketworld/actions/runs/52314645705)真Windows原生短13 ticks paired green相同370/520；默认route404，optin正确cursor/retry、future409、synthetic 1+999 aggregate1000，side capture中位0.3837ms/最大0.9925ms仅短样。原proof误写Linux的label保留，workflow/x64 gate核验证明真实Windows；非完整720。便携已交付ZIP本来正确LF未改。另只pin fixture文本LF普通wheel原装默认短启动待确认，非新默认市场设计。


## 22:34 策略跨种子全程完成，多层流动性候选短对照完成

[完整策略矩阵安全报告](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-strategy-matrix-v1/docs/research/postdelivery-strategy-matrix-v1/FINDINGS.md) archive `3cc42847caafb451f64a88479565450028bb8b2e`。4冻结新种子2026122801–04×原独立冻结A/B与cash=12/12真实完整720/180 Linux exact guarded撮合/经济运行 + 单独研究Plan seed/identity适配，2160实际决策及HTTP/action/fee/position/真实fill/ACK独立吻合，各seed三臂120历史/720外生world/实体账本严格相同，无失败或重跑，不是发布版正式多seed/正式模型排名。

| seed | A真实已实现收益 | B真实已实现收益 | cash | A−B（百分点） |
|---|---:|---:|---:|---:|
| 2801 | +0.524384% | −0.137349% | 0 | +0.661733 |
| 2802 | +0.384252% | +0.146583% | 0 | +0.237669 |
| 2803 | +0.649368% | +0.095196% | 0 | +0.554172 |
| 2804 | +0.546485% | −0.035528% | 0 | +0.582013 |

均自行清仓。A平均+.526122%（样本SD.10914%），MDD均值.1678%，周转68.05%，费用平均34,010.75 minor；B平均+.017226%（SD.12844%），MDD.2934%，周转531.30%，费用265,503.5 minor，二正二负。等权last价指数各seed+.83–1.01%非可执行投资基准，两策略均未超过。这是可验证策略与成本差异，而非随机分发收益或能力正式排名；仅4个固定种子/同一场景族，两策略共享公共参考信息，不证明真实所有策略普遍有效。

**多层方案42/42真实短对照成功**，冻结候选e1c12884…、6新seed211/307/401/503/601/701、同一实际120前史，formal首次刷新才切side；36 matched same absolute dose+6单独relative-top诊断。1200生成单元off等价、数量/fee/slots先验通过；独立审查stable previous-level cancel/prefetch/group bound及fee-reservation/库存约束。实际maker初始每侧总数量在6/6相同（36→108 orders），buy reservation要少而非注入资金/库存；基线该选定instrument ask价位数1/1/2/1/1/1，candidate 3/3/4/3/3/3。同预冻结绝对大单6,438–10,710股、相同limit，两profile 6/6全成交；candidate跨3–4档/基线1档，VWAP相对基线真实滑价中位9.43bp（8.13–9.89），费用多16–22 minor。当消耗相同整个容量仍5/6两profile无卖盘属正常容量耗尽边界；candidate独立relative-top 6/6成交、后面6/6仍剩4,293–7,141股卖盘，best ask相对hold立即提高2–7tick。大单+1 mid差中位1→3.5tick，+4/+12趋同，持续price影响仍偏弱，不能仅此转正。实际formal actions约2.37×，raw DB9.88→11.19MB，用户本阶段首要经济有效性而非性能，资源代价如实保留。需对同冻结四种子/三个策略的完整720/180运行做candidate paired回归，仍保留75/25 anchor防混淆，不调整已见结果，不替代已交付包。

普通Windows wheel seed-plan raw LF问题另行[PR58](https://github.com/111ignore6/marketworld/pull/58) `9a884d146b20864b2663808f6ad409b2022a97dc`仅fixture文本属性、市场源码未改；真实[52315554545](https://github.com/111ignore6/marketworld/actions/runs/52315554545)新安装无override原计划exact raw 2f6…、contract200/history200 120/2400，在ready之前有意停止。PR57/58[完整独立原生安全ZIP证据](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-two-entrant-experience-v1/docs/research/postdelivery-two-entrant-experience/DEPTH-NATIVE-PROOF.md) archive4436b2452ebdced3aae5c6e12e045af9ec124e64，原失败保留；原便携包本来无此CRLF问题未改。版本分离，无默认推广。

用户22:32已收到90场实际完成、原因及仍需完整候选验证的明确进展；科研验收未宣告结束。


## 23:00 市场有效性专项结论

按22:14用户明确要求的可靠性/合理性，不以单一结果或性能当验收，本阶段额外150真实实验分支（42完整、108有意短，不是150独立种子）完成，见[中文专项报告](MARKET-VALIDITY-20261228.md)。此前双独立首次使用及原生产品烟测另计。所有各自限定范围的真实成交、账本/回放核验完成，仍不代表真实市场外部校准或正式模型排行榜。

持续需求[24分支归档](https://github.com/111ignore6/marketworld/tree/evidence/sustained-orderflow-v1/docs/research/sustained-orderflow-v1) exact3b50561cae9e02cfe14a60871febf440bffd1173，4新seed809/907/1009/1103×baseline/ladder×hold/one-shot/五次staggered，真实24tick；两种子同量完全成交，另外两在第5窗口后固定限价连hold对照卖价也超出，实际accept无成交/cancel且资金释放；在完全成交的两seed中分批不保证持久价格差，短期供求恢复正常，勿强迫盈亏。多档短42/42归档exact83a2ccbf18a9cb40315966cb28519af058fb565c（[证据](https://github.com/111ignore6/marketworld/tree/evidence/maker-ladder-research-v1/docs/research/maker-ladder-research-v1)）。

[多档全程12/12](https://github.com/111ignore6/marketworld/blob/evidence/postdelivery-ladder-matrix-v1/docs/research/postdelivery-ladder-matrix-v1/FINDINGS.md) exact5dc37be97133dbe2e09dbc1e4b1287e4f849afba，研究已冻结candidate、same四seed×三客户端，实际720/180及2160请求/成交/现金/ACK replay，各组基线候选120history/720world/实体账本相同。A四seed资金、成交费、风险和市场价量完全相同；B平均净收益.0172255→.0879835%，换手531.30→430.49%、费用265503.5→215098、最大回撤.29338→.22771%，仍1负；现金0。36组公告后价格变动完全一致。短研究真实跨价位滑价/深度改善，不是全程价格发现增强，禁止默认转正。最终安全matrix SHA4351e2d5d612b5791068a987807322cf77bb94c9dac98e3f79d32cdd6a2d44a3，paired SHAa8ea4a02c6aab83c43e6688a24113b3316fb72fdfa7886ab5960a0e1b645e26d，独立证据完整保留。

[非maker规模24分支](https://github.com/111ignore6/marketworld/tree/evidence/nonmaker-participation-sensitivity-v1/docs/research/nonmaker-participation-sensitivity-v1) exactf0694b3b952785a872156944d0838cc884ba0835，预冻结driver33583731…，4新seed1201/1301/1409/1511×1/4/16非maker lots only×hold/full，真实共同前史及原单层/anchor/有限资金持仓，不改变报价算法。背景实际成交量中位1188→4746→18852、参赛者占比89.68→68.49→35.29%。×16 14 noise SELL不足持仓拒单，2seed7个事件hold/full镜像复现；不是撮合失效，是有限库存，不能强行成交。价差/持续影响未明显改善。后续候选应以角色、资金、库存、交易意愿与异质性设量，而非固定放大默认。

[PR59可选多档](https://github.com/111ignore6/marketworld/pull/59) exact96977ee9d42b6f4659bc18f177b0ddd49ba8bbd5 parentPR58，`--market-shape maker-ladder-v1`仅V2-scripted, new shape commitment5a590c1f…，默认旧Plan哈希不变，真实前史仍原baseline、候选从正式tick121激活，candidate source e1c12884…未修改。真Windows [52318279200](https://github.com/111ignore6/marketworld/actions/runs/52318279200) 原装wheel两profile13市场边界及真实1股成交@5267、same120历史和世界、早期terminal/ACK409，故意短停；artifact18057834356 SHA cd563c20f392b36d8de3c463a86388800a12c9b5d65f02ce4cabcc0d4afa000c CRC verified，[原生独立档案](https://github.com/111ignore6/marketworld/tree/evidence/paced-maker-ladder-optin-native-v1/docs/research/paced-maker-ladder-native-proof) exacte66d4443a30ed4ba5305fedcb7de47578e07ea3b。本PR仅独立研究选择，不改主分支/现有ZIP/前端，不声称新原生完整720或真实1小时，当前阶段市场内部机制验收基本有效但正式模型盲测与外部校准仍另行。

# MarketWorld 独立缺陷审计登记（23:24 北京时间）

用户明确指出：已发现的角色与市场机制问题说明测试通过不等于系统设计正确。测试应以暴露未知缺陷、试图证伪关键假设为目的，不以通过数量、重复正常路径或宣布整个项目完成为目标。现将市场/Benchmark整体审计重新打开，并保留先前可复验的工程/科研阶段证据。

## 方法

1. 先描述要证伪的性质、对手或不利环境；再读真实实现/既有证据，决定最小的辨识实验。优先真正独立的反例、异常输入及不利场景，而不是复制已会通过的预期路径。
2. 记录**发现的问题、影响、真实触发条件、确切源码及复现、根因、修复/复核、剩余缺口**。没有发现问题只说明该范围没有反例，不代表无缺陷。故障、错误试验方法、无法运行的环境和原始失败证据保留。
3. 机制选项必须明确版本/预承诺/范围，保留旧模式与历史证据。不要为赢、对称、价格永久冲击、交易量或跑分调参数；研究结果不替代真实盲测或外部校准。
4. 性能、余额守恒、撮合成功、经济内部传导和形式公平性是独立维度。每项被关闭必须有自己的反例修复证据；不因其他试验通过就关闭。

## 当前已知问题和准确状态（23:24）

| 问题 | 实际证据及影响 | 当前状态 / 关闭口径 |
|---|---|---|
| 非maker订单规模偏小 | [×1/4/16实际对照](https://github.com/111ignore6/marketworld/tree/evidence/nonmaker-participation-sensitivity-v1/docs/research/nonmaker-participation-sensitivity-v1)显示参赛者量占89.68%→68.49%→35.29%，×16出现14次持仓不足噪声卖单。 | 新可选角色风险/持仓限量方案短对照成交中位1222→4998.5、占比87.5→64.3，无新增拒单/负余额；[独立实际24完整宏观对照](https://github.com/111ignore6/marketworld/tree/evidence/role-sizing-nonregression-v1/docs/research/role-sizing-nonregression-v1)经济传导保留，背景成交量+318%，原32拒单→0。但动量偏差被放大，因此**不能转正**。完整720策略对照运行。 |
| 动量引用genesis opening | exact `market.py`开盘值是整个运行初始化价，不每日更新；`background_market.py` momentum=last−open+shading。真实120天后F01 last5267而open仍3467。独立24全程宏观审计旧/候选均34,560实际动量买/0卖；供给冲击实际624动量动作全买，包括313个较一日前实际价下跌的观测。 | **开放缺陷**（角色语义非撮合引擎）。不改变旧OHLC字段。新候选只用已完成前一模拟日真实成交close及其tick，从持久化交易独立重建，若无成交carry标记或无信号；旧、规模、anchor、组合独立对照且无强制50/50。候选源码/实际重复审计待完成。 |
| 盘口层级与价格响应 | [多档42短](https://github.com/111ignore6/marketworld/tree/evidence/maker-ladder-research-v1/docs/research/maker-ladder-research-v1)同资金库存跨3–4级价格成交、真实滑价；[12完整配对](https://github.com/111ignore6/marketworld/tree/evidence/postdelivery-ladder-matrix-v1/docs/research/postdelivery-ladder-matrix-v1)未普遍改善价格发现。旧maker逐窗撤报、75%参考锚，价格快速回归。 | 可选多档PR59原生短证据，**不是充分的微观修复，不默认**；持续订单流实测表明暂时价格影响不必永久，不能强迫。后续独立审查其合理性及边界。 |
| 盘口FIFO被理解为总深度 | 1+999同价样本，真实F01首FIFO4324/总8650不同；520实际side cells有370不同。 | PR57显式聚合顶档可选，Windows原生短通过，原tuple不变。仍非完整L2公共报价梯。版本身份清楚，已交付旧包不覆盖。 |
| 背景行为规模与原生入口 | 可选角色新机制 exact439c79e4…冻结；V2角色规模独立shape与plan commitment。 | PR60 draft，短原生待证据，不改默认/交付ZIP；不能把入口通过说成市场科研有效性。 |
| 正式盲测与用时 | 已交付paced工程Plan固定已知seed/PLAN_SHA且实际2秒决策预算；此前实测独立Agent是冻结策略真实外部客户端而非每轮LLM。 | **未覆盖正式模型排名、隐藏高熵种子、外部校准与任意主机隔离**。用户明确暂缓新真实一小时；不能冒充通过。 |

## 独立未知风险调查

- 市场与经济模型独立审计：角色（非已知尺寸/动量）、队列优先与时序、账本、市场价格、适应性、信息/供需传导、约束、场景可预测性。报告高风险未知缺陷与能证伪的实际反例，记录未覆盖。
- Benchmark完整性独立审计：观察提前/时间穿越、信息与身份隔离、评分的实际可执行性和异常诱因、正式准入、退出/恢复/重放与用户使用。优先有意义真实反例，不增加无判别力的正常路径。
- 初步新假设（尚未证实）：每笔实际fill向下取整手续费可能产生碎片化不同结算量；要区分合法最小单位取整和可利用的评测偏差，核实真实可行金额、动作限制。固定每窗maker先、背景actor固定迭代是否产生不可接受的队列优势或状态信息不等价，需与真实时间优先规则区分并用针对性试验判明。
- 此登记不是验收通过声明，也不是穷尽性问题清单。未知风险必须由各审计员直接报告。后续优先根因/风险而非总测试数。


## 23:30 独立证伪：新增已复现的机制缺陷/边界及纠正计划

[独立经济/微观证伪审计](https://github.com/111ignore6/marketworld/tree/evidence/independent-market-falsification-v1/docs/research/independent-market-falsification-v1) safe report exact `b30bb54ae7020f0d872a326ceb156b6ccfc232c1`，实际counterexample与源码，不把所有模型简化当程序bug。下表尚未关闭；工程阶段通过权限不等于正式排名。

| ID / 风险 | 精确反例或证据 | 当前判断/修复路径 |
|---|---|---|
| INT-01 正式竞赛信息泄漏风险 | 不用session/token/原账本，仅用exact shipped公开demo Plan/seed和可读fixture，在1.3s重构720未来外生PublicWindow及预承诺私有实体动作 (capacity60%、demand80%、service150%，D8生效/D10公开) | 确认为公开已知种子工程demo（明确不入正式榜）不可能用作盲评；不是当前生产秘密泄漏。必须独立operator-private高熵seed+salt和私有manifest，赛前commit，赛后reveal独立回放，参赛者只持scope token/公开合法访问。不能把模型算法保密当唯一防线。新独立研究prototype准备中，正式rank gate保持false。 |
| INT-02 来源承诺范围不足 | paced source attestation仅7 wrapper文件，非完整市场/经济/存储/评分；旧standard scripted launch校验允许caller attested Git ID/solver digest伪造值，但实际44-file哈希检查和formal_gate强制false | 无当前正式排名绕过证据；部署级资格必须完整依赖/build/engine/codec/scoring attestation及solver隔离证明，不以调用者字符串作正式身份。 |
| INT-03 被动成交统计漏计 | exact guarded 实际RunManager/SQLite: 参赛者tick121限价买单挂起0成交，背景卖方tick122真实成交1，private fill feed=1/hash chain true；实际runtime原loop durable_actor_fills=0。独立原生PR54首次参赛真实13=8 immediate+5 passive | 仅full-evidence诊断字段误标，未发现public score/rank读取；另加明确 initiated count及全participant-party actual fill count、version semantics，保留旧字段，真实持久化被动负例回归。独立修补子分支进行。 |
| INT-04 终局ACK语义不充分 | exact已完成ProductPacedSessionBridge状态，未调用GET terminal直接POST terminal-ack?completed_rounds=180 returns200 ack true。未绕过提前完成（仍要求terminal ready） | 旧ACK仅轮数确认，非最终数据收取/核对证明；/ready同样仅history准备好。当前 formal gate关闭，不可据此宣称真实终局独立验证。新明确digest receipt、served GET、最终fill cursor/count绑定，exact retry及错误digest校验；echo仍不能证明用户实际理解/验证。独立可选版本进行。 |
| FIN-01 手续费碎片化 | exact guarded Exchange standard/compact：100@1000单一fill双边fee100 minor vs100×1双边fee0；实测真实F18 ask1972下单16份一次买16 fee15 vs16次一股份0，真实价5267 fee42→32。账本守恒 | integer minor-unit floor按fill，非现金错误；经济等价notional的手续费受自己/对手机械碎片影响。每轮16单的单fill上限节省&lt;2880 minor/180轮约0.00288%初始现金，非单凭此断言榜单崩坏，对手多fill可额外差。先明确公开协议 per-fill floor 规则。新累计r账户余数公式 fee=floor((r+n*f)/10000), r=(r+n*f)%10000；账户累计不变，保留ceil每lot限价手续费安全reserve，并版本化ledger/checkpoint/replay/fingerprint/scoring/估算。未实施，不应做快速不兼容补丁。 |
| MIC-01 固定做市刷新顺序偏置 | exact RunManager、execute_background_window group1 compact，两种maker同属性，13tick真实1股buyer，m1→m2 order实际卖方计数12/1，反向1/12，成交价路径5005,5006,5007×11完全相同。原FIFO正确。 | 每次窗口固定同角色ID刷新顺序，长期人为优先；当前不一定真实20/100偏差同程度。独立seeded-phase-permutation-v1：阶段内canonical sort后独立namespace序列，保持阶段/撤单/FIFO/旧默认不变。用具体反例验证输入roster任意重排的结果与同seed顺序一致，真实20/100短受约束角色分配，不强制50/50。 |
| ECON-01 底层实体账本先验盈利倾向 | 6 new seeds private V2 generator normal/supply/transition：normal120/120 formal issuer ref↑,3600/3600 issuer-day net income≥0/产出>0，均价ref+1.848–2.066%；transition仍全部净利润非负、118/120上涨，supply147亏损企业日、84/120上涨、ref+.962–1.067%。真实资金转移/存货消耗/账本守恒；不是随意赋股价。 | source genesis goods asks ≥ input+conversion+20%且固定、不随供需竞争；固定资产不折旧、无负债退出、idle无持续费用。已有严重service-cost模型真实负下行，故不是永远不亏；正常/转型利润过于稳定是需要研究的外部校准局限。独立competitive-ask研究候选只用前一实际成交日sell-through调整**商品**报价（非股票），0/无offer carry，50/80%阈值、±1%日变动、50–150%初始边界，无成本保底；同seed正常/转型实际匹配检查支付/产出/损失/现金及实际股价，预承诺，不强迫负股价、不默认。 |
| ECON-02 未验证机制源端局限 | 企业权益及市场交易账户只经参考信号相连，没有实际面向股东股利/回购/配股/破产收益，固定供应商网络无竞争替换，6与24窗背景动作次数差4倍虽市场资料映射一致 | 这些可能是简化而非错误；准确记录研究范围，正式真实市场校准前需要理论定位及对照。暂不同时重写全部经济机制。 |

## 已知动量问题的针对性纠正证据（非正式升级）

[prior-traded-close六种子两日安全证据](https://github.com/111ignore6/marketworld/tree/evidence/prior-traded-close-momentum-v1/docs/research/prior-traded-close-momentum-v1) exact `dff26c53253a69738ec3e6681fe9acd446cb419e`，candidate e16d28f…，六新seed2203/2309/2411/2503/2609/2711×old/size/anchor/both，实际48 formal ticks两模拟日，按day开始前已结束交易真实close+last_trade_tick捕获并冻结；960个anchor字段从durable trade独立还原。原old/size 4608/4608动量信号均buy，实际4565 buy/0 sell；anchor-only信号2831 buy/1204 sell/573 zero、实际2788 buy/1204 sell/616无下单；both信号2824/1214/570，实际2781/1214/613。比较非零可比请求约30%实际方向变化，不强制50/50。原size净买41449股→both13202，流动性未崩（该范围0拒单、有限现金持仓、无空盘、spread中位6ticks）。43非零信号未提交属于原有意愿/可用量门槛，未保存每actor前置盘口/账户无法逐个区分，明确保留边界。旧open字段不改；这是针对错误时间尺度的直接行为修复，不能泛化成全部角色正确。随后完整旧/size已有4seed×3场景，新增组合候选12完整匹配longitudinal只验证这一缺陷和真实宏观传导，不重复原基线；另原生可选anchor产品入口独立短两日边界测试。正式mode不变。

角色规模单独完整720策略矩阵[安全报告](https://github.com/111ignore6/marketworld/tree/evidence/postdelivery-role-sizing-matrix-v1/docs/research/postdelivery-role-sizing-matrix-v1) exact `47043b5cb3ba076dba581bcffe01186c7dc39f01`：12个完整实际matched worlds/2160外部HTTP决策、真实fee/cash/position及独立回放，各seed历史/world/physical exact。A参赛市场份额20.63→6.24%，B70.77→38.77%；cash-only market avg69,952.5→271,440.75；零背景拒绝，1,036,808正式submit、715,383 cancel，88库存不足sizing skip（noise85/value3），435 inventory caps。**全部12个30天世界138,132 momentum buys/0 sells，108无意图**；其他noise/liquidity大致双向。A均收益.52612→.40874%，B.01723→−.008883%，方向差异不代表策略本身更优或更差，表明背景参与会影响实际市场结果，且放大旧错误方向。A/B独立非模型排名、无强制盈利。价格发现依旧弱；不转正size-only。[PR60仅显式role-sizing可选](https://github.com/111ignore6/marketworld/pull/60) native52324945113真实13tick pair已过、安全证据4af317f3bb99843a38b5ec1abae20e1a764c58d9，不覆盖实际ZIP、不改变旧默认、不宣称组合完整验收。

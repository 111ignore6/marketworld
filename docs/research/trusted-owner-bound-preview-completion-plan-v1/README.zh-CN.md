# 技术修复计划：将可信本地 Bound Preview 的完成条件与工程资格分离

**仅设计，不修改源码、不运行市场、不替换已交付 ZIP。** 问题：原始 Stage12 是工程资格试验，不是以任意合法行为为终点的自由模拟器。此前便携包与资格证据都必须保留。

## 1. 已确认的真实限制与已有路径

确切 [Stage12 host f6158007](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_operator_runtime.py) 的 terminal receipt 在独立恢复、实际费用/risk/quote tape 重放后才发布。但在真实 ACK **之后**另有工程资格条件：

- `paid["positive_paid_receipts"] > 0`；
- terminal served digest 确实存在；
- `actual_terminal_acknowledged is True`。

即使 180 个明确 hold 全部有效、独立重放通过且 ACK 有效，正费用收据缺失仍会失败，没有 `public-result.json` 的合格结果。这是明确的资格条件，不是撮合市场无效，也不是客户端应强制交易的理由。原 [外部 B1 verifier](https://github.com/111ignore6/marketworld/blob/3bd5150bd2079bfbe3f2fcb456d5b2eb02840b99/tools/bound_external_verifier/verify_bound_external.py) 同时检查正费用收据、两个进程 exit0、完整 `private-full-qualified-research-evidence.json` 和 qualified public-result；不能只删 host 一行或把 0 成交填为虚假费用。

已有两套不必重造的普通运行方式：

1. [确切现有 product session 文档](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/docs/research/product-integration/README.md) / [run_product_research.py](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/run_product_research.py)：`marketworld-product-session <fresh-root> --mode simulator --decision-seconds <1..120> --wall <predeclared-seconds>`（普通 simulator；physical/rehearsal 特定模式要求 30s）。已有 public/participant/operator scopes，显式空 decision 是合法 hold，独立历史/账/订单/费及 terminal 验证，无上述 B1 positive-paid gate；支持受信 owner 事件/物理干预，benchmark-rehearsal 则拒绝任意干预。它是旧六窗口/180 决策研究模型，不等同新 nominal-physical+carry/720；旧客户端/CLI 安装也不等同于 Stage12 三个 CMD。无重做原 simulator 的理由。旧版 simulator 如要确认参与者真正完成，仍启用 v1 terminal capability 并实际 ACK；没有 ACK 的旧兼容结果明确未确认，不算完整接受。
2. 原 Windows [README 的 Preview / ControlServer](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/README.md) 已有独立一般 manifest、逻辑时钟推进、单/多运行控制、查询和独立评价工作流；原 Portable ControlServer/Terminal 调用原 API。它不是 bound Stage12 专用固定经济/费用资格。不要把控制面塞进 bound listener，或重新写一套 free simulator。

**最小交付建议：** 一般人工/Agent 模拟先使用已经存在的 simulator/ControlServer，保留它们的可变场景和干预能力；若用户需要当前已验收的更深 720-grid 经济/订单/费用视图，再增加一个显式新版本的 trusted-owner Bound local preview completion profile。它是同一 engine/协议的合法结果接受方式，不是重新建设自由模拟器。

## 2. 明确分成不同的完成语义

| 运行档 | 何时成立 | 必须保留 |
|---|---|---|
| 原 B1 engineering qualification | B0 提前无市场承诺验证；B1 真实独立重放 + 所有决策/页/ACK + **正费用收据** | 既有精确 B0/B1 源码、摘要、便携 ZIP、证据和外部 verifier 不变 |
| 新 trusted-owner local bound preview（拟议 `trusted-owner-bound-preview-completion-v1`） | 真实完整运行、独立费用/行情/风险/账重放、真实 ACK + 正常退出 | 允许观察得到的任何合法 own 成交/费用类型；无排名/分数/正式资格 |
| 独立 causal H/H0 | 冻结配对、明确空 hold、无 own order/fill/fee，真实反事实分支 | 现有 H/H0 [独立证据](https://github.com/111ignore6/marketworld/tree/2c3abb8aee46d7b3b2122abca17ad810bfd5c34f/docs/research/public-known-native-stage-b-independent-readback-v1) 仍是不同 in-process 控制路径，不改 hold gate |
| 正式盲测 | 完整隔离、盲种子/控制、独立统计、合格门 | 目前仍不能启用；新 local completion 不是资格捷径 |

新 profile 完成条件**不是** `positive_paid_receipts >= 0` 的静默阈值替换。必须重新明确验证以下终局类别，分类输入来自封存 DB 独立 own paid-cut replay（实际 receipt count, actual total notional, fee paid, final carry），纳入已承诺的终端 digest：

- `no-own-fills`：实际 own receipt count=0、own notional=0、paid=0；初始 carry=0 时终局 carry=0。允许明确全 hold，也可能有真实未成交/被拒/取消动作；不能由 accepted order count 推定成交，更不能假设所有无成交场次均无活动挂单或平仓。
- `own-fills-zero-paid-fee`：receipt count>0、positive paid receipts=0、cumulative actual fee=0、真实 carry 根据 `divmod(previous_remainder + notional * fee_bps, 10000)` 连续验证。对本 5bps 开始 carry=0 的正 notional 情形，若所有费用仍为0，则 carry 必须正且小于10000（不能手填）。若今后允许零费率，独立规则可给出 carry=0；不得把它与 5bps 情形混淆。
- `own-fills-positive-fee`：receipt count>0、positive paid receipts>0、累计 paid>0、真实 carry 连续。保持原费用/保留/订单验证。

对每一类保留实际 final cash、positions、reserved、orders、filled/rejected counts、fee/carry、实际回报 vs mark vs hypothetical，不推定实际收益（全 hold 现金不变是已验证状态，不是通用约束）；不强制交易、清仓、补费用、增流动性，缺少覆盖不能标作零。零 own fee 不代表背景市场零交易/零系统费用。

终端响应的 `execution_outcome` 在 ACK 前已由独立账重放得到；它并不声称客户端实际 ACK。最终 `completion_status` 后置于真实 ACK 成功回调、恢复一致和 host 正常退出，独立外部 verifier 再验 host/client exit0。未接收全部页、缺轮/晚到、digest 不匹配、未 ACK、恢复/保护失败均为失败结果，不能用 no-own-fills 洗白。无排名、无 qualification pass 字样；建议新的公开本地结果 schema/status 例如 `marketworld-trusted-owner-preview-result-v1` / `completed-local-preview-unranked`，与旧 qualified 结果不同。

## 3. 最小源码边界（将来实施，当前不改）

- **Host**：[bound_operator_runtime.py](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_operator_runtime.py) 是关键 seam。将独立状态重放与 terminal settlement/valuation 及实际 ACK 形成可共享内部组件，新增独立明确 entrypoint 只接收新 profile。原资格路径原有 `positive_paid_receipts>0`、结果命名、失败语义和冻结 artifacts 均保留；不加任意用户可切换 `skip_qualification` bool。任何新源锁需要其自己 precommit 和独立验证，不把旧资格证据套给新字节。
- **Commitment/admission**：[bound_policy_core.py](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_policy_core.py) / [bound_admission_bridge.py](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_admission_bridge.py) 的原 sealed core / envelope 当前 `qualification_only:true`；新 profile 应使用明示版本/模式和单独 terminal completion policy commitment（new core/admission，并更新 source/fee edition 绑定）；`qualification_only:false` 加 `trusted_owner_local:true`、rank/score false。原 fee rate/carry/manifest/720/180、2s decision、5s ACK、真实 history/role/evidence 不变；只有完成语义不同。新承诺不能自我批准，旧 SDK 因 exact key/version checks 应拒绝新 profile，而不是静默兼容。
- **API**：保留 `/contract, /history, /ready, /market-feed, /market-depth, /window, /private-fills, /decision, /status, /terminal, /terminal-ack` 路径、方法、scoped bearer、精确重发、分页、时钟、actual outcome/mark distinction；contract 明示新 profile 和 outcome schema，terminal body 加已验证 outcome，外层/terminal digest 完整绑定它。实际 ACK 仍回显 exact digest；不可用终局继续 409。不要增加任意操作员事件或 live rank endpoint 来解决 no-fill。
- **SDK**：[精确参考 SDK](https://github.com/111ignore6/marketworld/blob/6257d9c2da6f736d30f68efd69b636af655830df/docs/research/bound-admission-participant-sdk-terminal-ready-v1/bound_admission_sdk.py.txt) 的 `_contract/_terminal_financials/finish` 硬编码旧 core/qualification profile，复制其严格 transport、费用累积、页覆盖、digest 和 ACK 验证为新版本明确支持新 profile，校验分类与独立实际收据/fee。不要改参考 B policy 或全局降低原 SDK guard。
- **独立 verifier**：[verify_bound_external.py](https://github.com/111ignore6/marketworld/blob/3bd5150bd2079bfbe3f2fcb456d5b2eb02840b99/tools/bound_external_verifier/verify_bound_external.py) 保留旧 `no-positive-paid-settlement` 硬门；新版本独立绑定新 source/core/profile/expected contract+trace、181 own cuts、封存 DB/action、721 risk paid cuts、实际 180 decisions、ACK，重算上述分类并要求 host/client exit0。空 receipts 必须由实际完整 owner cursor/head 验证，不允许跳过页或伪造缺失文件。输出另命名，不能声称 B1。
- **Portable**：[现有精确 launcher](https://github.com/111ignore6/marketworld/blob/ee8a40cbb4eee08f4c1cddfbc5ec67ca46e6f3d7/docs/research/bound-stage12-preview-acl-fixed-source-v1/preview_session.py)、[原 CMD/README](https://github.com/111ignore6/marketworld/tree/eff3ef335c0a9c3fd98050d897be49ec3b7919a5/docs/research/bound-stage12-windows-preview-external-v1)。原 [ZIP 50,457,290 bytes SHA6dac1311…](https://github.com/111ignore6/marketworld/actions/runs/52375332441/artifacts/18084405673) 另名保持精确；新增单独 trusted-local-profile ZIP/CMD，Doctor verifies 此次 raw source/manifest/commitments，StartPreview 明示 profile，RunReference optional，默认手动可信 Agent。README 区别 qualification vs local outcome。保留 owner-only ACL、loopback，不新增外部权限或绕过尚未通过的恶意 Agent 隔离。用户 frontend 继续只读受控 API/SDK，无须改变前端。

## 4. 有判别力且最少的验收方案（无实际授权）

1. **小规模源检查/单元**：用实际整数 fee/carry/receipt logic 构造无收据、1 股低价且零费用但非零 carry、分笔累积最终付费的真实小账 fixture；对新分类逐一重算。零费用低价若在既有固定种子中没有自然出现，仅这独立小账验证该分支，不能为整场 retune 价格或逼单。错误如 missing cursor/fee mismatch/无成交却有无来源现金/费用变化/错误 digest/缺 ACK/两进程非零退出继续 RED；旧资格正费用 guard 测试仍拒绝 zero-paid。验证原 ZIP/hash、旧 B0/B1/H/H0 源/证据未被覆盖。
2. **一场新版本完整 Windows 原生 known-seed no-own-fills 真使用**：预注册新 package/source/profile、固定已知工程种子、外部独立 hold-only SDK（每轮明确 `actions:[]`，冻结 180 次策略而非故障 fallback），实际 Doctor+StartPreview+独立 participant，720/180/181 own cuts、841 tick、全市场成交、独立 paid/risk/tape/DB 重放、真实 terminal receipt 和 5s ACK、host/client exit0、新 public-result。具体期望此 hold fixture：初始/最后 cash100m、零 own order/position/reserves/transactions/fees/carry、actual outcome no-own-fills，背景市场真实成交照旧，rank/score false。拒绝填补 0 或缩减窗口。记录真实 resource/storage；若失败保留 RED，不能重试选结果。该单场测试针对**原已知限制**，不要求大矩阵。
3. 只有在需要宣称新版本正费用/零费用成交全路径通用时，再另行登记必要的边界实际 probe，原 B1 positive fee 仍是旧源码证据，不直接贴新版本。已完成的小账 carry-only 证据不能冒充全720 HTTP。H/H0 不重跑、不把 all-hold 当作 blind qualification。

**验收后交付**只称本地可信 owner preview 可合法不交易而完成。自由模拟器仍支持干预；比较 benchmark 仍需要独立身份/隔离、可信 seed 与 matched controls、实际统计区分能力；两者不能互相砍功能。当前正式盲测/官方榜单仍阻塞，无新增实际市场或代码。

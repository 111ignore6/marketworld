# MarketWorld Windows 后端预览 — 本地前端 / Agent 接入交接

**交付对象：** Windows x64 本地前端开发者和可信 Agent。唯一已实际验收的 portable 预览为 Stage12 bound-carry 版本；它可本地下载即用，但不是正式 Benchmark、自由模拟器的替代品或联网比赛服务器。本文件只记录这一实际交付 API，不改变后端、前端和旧版默认配置。

## 1. 获取、验证、启动

- 文件：`MarketWorld-Bound-Preview.zip`，50,457,290 bytes（48.12 MiB）；SHA-256 `6dac13115fa52c590053c74535f7e7a69414dc44048f5771c7d4fab73414026a`。已交付用户保存文件中的原始 ZIP，无需重新构建或安装 Python。
- [原始 GitHub Actions 二进制产物](https://github.com/111ignore6/marketworld/actions/runs/52375332441/artifacts/18084405673)（如使用 GitHub 下载，外层 ZIP 包含同名内层 ZIP；外层 50,245,617 bytes / SHA `e3354ce2b0ae707c30691ea2cb1475d5b04367daa7d0440bdb9cb06fecf4bf26`；到期 2027-03-28）。内层才是可解压运行的完整包。
- [原生安装验收](https://github.com/111ignore6/marketworld/blob/deaefb60716e967437450eb6347163dc3e6ac520/docs/research/bound-stage12-preview-native-install-proof-v1/README.md)与[独立实际使用验收](https://github.com/111ignore6/marketworld/blob/773ffb1fa60564157727ccfcade3e2a5e4ac4aa7/docs/research/bound-stage12-portable-preview-actual-proof-v1/README.md)。原始包全部 1050 个成员（1049 文件的 manifest + manifest 本身）逐文件校验，解压约 87.30 MB。

PowerShell 校验内层：

```powershell
Get-FileHash .\MarketWorld-Bound-Preview.zip -Algorithm SHA256
```

普通本地非 symlink/junction 目录解压（含空格路径已实际验收），进入包根目录，顺序执行：

```powershell
.\Doctor.cmd
.\StartPreview.cmd
```

- `Doctor.cmd` 检查原始 StageA、离线依赖、源码、确切 B0 承诺、原生扩展、Owner ACL，无市场、DB、端口及凭证；退出 0 才进入下一步。
- `StartPreview.cmd` 创建新的独立 session，重新验证后启动本地 operator，默认不启动参赛策略。等待控制台出现 `SESSION FILE (current Windows owner only):`，取得它显示的实际文件路径；当前窗口保持运行，另开终端启动 Agent。
- 如想先跑已验收、确定性参考策略 B：

```powershell
.\RunReference.cmd "<StartPreview 打印的完整 session.json 路径>"
```

实际包使用嵌入式 CPython 3.12.10 x64（operator `runtime/python.exe`，参赛端 `participant-runtime/python.exe` 仅 stdlib）。不要求系统 Python、Rust、在线 pip。RunReference 使用固定 SDK SHA，写受保护的 JSONL；每场新 session，不能用旧凭证复用。参考 B 是程序策略，不是直接运行 LLM。自己的 Agent 可取代 B，不能两个可写客户端同时抢同一决策流。

源码定位：[原始 CMD/README](https://github.com/111ignore6/marketworld/tree/eff3ef335c0a9c3fd98050d897be49ec3b7919a5/docs/research/bound-stage12-windows-preview-external-v1)（README 当时为未打包提案；其安装状态已被上述实际验收更新）、[实际包中修正后的 preview_session.py](https://github.com/111ignore6/marketworld/blob/ee8a40cbb4eee08f4c1cddfbc5ec67ca46e6f3d7/docs/research/bound-stage12-preview-acl-fixed-source-v1/preview_session.py)、[精确打包锁](https://github.com/111ignore6/marketworld/blob/e160f3660c26bd12ea14195699373d087eeddae2/docs/research/bound-stage12-preview-acl-fixed-install-precommit-v1/install-only-precommit.json)。

## 2. Session 与信任边界（前端不要保存 bearer）

只监听 `http://127.0.0.1:<随机端口>`。当前 Windows owner 的 `%LOCALAPPDATA%/MarketWorld-bound-preview-<随机目录>/session.json` 文件在真实 owner/SYSTEM DACL 验证成功后才公布。Schema `marketworld-bound-preview-local-session-v1`，内含 `mode: trusted-local-unranked-preview`、`ranking_eligible: false` 与 `environment` 字典：

```text
MW_PRODUCT_URL
MW_PRODUCT_ENTRANT_TOKEN
MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT
MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT
MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256
```

其余字段含 `actual_protocol_decision_seconds:2`、`terminal_ack_seconds:5`、`ready_wait_after_history_seconds:180`。后端连接管理器在可信本地进程读取五个值；不要在网页渲染进程、前端状态仓库、日志、命令行、URL 查询参数或聊天中保存 bearer。公有市场数据可分离展示。没有通配 CORS，也不是 LAN/public listener；浏览器前端应通过自己的受控本地后端/IPC 调用，避免开放交易凭证，并且只允许一个负责决策的客户端。不要读取 operator 私有文件或试图绕过接口。**同 owner 运行的恶意程序、管理员不被此 ACL 隔离**；正式恶意 Agent 沙箱（额外进程和标准句柄边界）未通过完整测试。不能把这个 preview 当作接收不可信程序的服务。

## 3. API（确切版本，统一 JSON/HTTP）

`GET /contract` 不带 bearer，返回版本 `marketworld-bound-carry-paced-http-research-v2`、模式 `bound-carry-paced-accelerated-research`、`model_family=economic-network-accounting-v2`、`economic_profile=economic-network-accounting-v2-nominal-physical-v1-research`、`public_contract_core`、`admission_envelope`、三个 SHA、`decision_schema`、费率、时钟、能力标识。必须以 session 外部预期三个承诺校验实际 contract（不是从响应自行接受新的摘要），失败停止；旧无 bound fee/admission 的客户端不兼容。精确 host [f6158007caf538964c08d5460d023205e730ce3a](https://github.com/111ignore6/marketworld/tree/f6158007caf538964c08d5460d023205e730ce3a)。

| 方法 / 路径 | 授权 | 成功 / 主要用途 |
|---|---|---|
| GET /contract | 公共 | 200，精确版本、类型和承诺 |
| GET /history | 公共 | 200，120 历史日；未准备好 409 |
| POST /ready | Bearer + 5 个承诺头 | 200，ready，必须先完成历史验证 |
| GET /market-feed?after=0 | 公共 | 200，已发布市场更新，最多 32 个/cursor 页 |
| GET /market-depth?after=0 | 公共 | 200，已发布最优价聚合深度，最多 32 个/cursor 页 |
| GET /window | Bearer | 200 当前唯一决策观测；204 尚无可用窗口 |
| GET /private-fills?snapshot_id=…&round=…&observed_revision=…&sequence=…&trade_index=… | Bearer | 200，同一决策窗口成交续页，必须全部读取 |
| POST /decision | Bearer | **202 仅表示接收**，不是撮合或成交 |
| GET /status | Bearer | 200，状态、round/tick/revision、remaining_ms、operator_phase |
| GET /terminal | Bearer | 200 真实终局；准备期间 409（不得当作成功） |
| POST /terminal-ack?completed_rounds=180&terminal_sha256=… | Bearer | 200，acknowledged，回显终端 receipt SHA |

`Authorization: Bearer <当前 session token>`，不允许 CORS 放宽。另继承公共 `/public` 最新市场摘要（waiting 或最新一帧，旧兼容视图未加外层承诺）；不要以它代替已加承诺的完整 feed。继承 `/participant` 静态资源路由，不是已验收前端，更不是参赛权限。旧 operator 路由 `/operator/state`、`/operator/events`、`/operator/physical` 属于独立 operator scope，实际 participant session 不提供 operator token；benchmark-rehearsal 下不允许任意干预。本包不是 ControlServer 的通用管理 API，也不含旧版 `Start.cmd/Batch.cmd/ControlServer.cmd` 启动器；旧模拟器保留原有独立工作流，不能把该预览端口当作旧控制面。

### 3.1 历史、行情与 readiness

`/history` 解包后：`reference_history`（day=-120…-1、reference_ticks、index_levels），`traded_history`（20×120 行，每行 symbol/day/open_ticks/high_ticks/low_ticks/close_ticks/trade_count/volume），`history_sessions=120`、`basis`、`history_sha256`。成交缺失为 null，参考价格不是实际成交价，不能强补 OHLC。历史正确并完整接收之后再 POST readiness，无 JSON 请求体，需要头：

```text
Authorization: Bearer <session token>
X-MarketWorld-Bound-Fee: v2
X-MarketWorld-Transport-Commitment: <session expected transport>
X-MarketWorld-Terminal-Ack: v1
X-MarketWorld-Admission: <session expected admission>
X-MarketWorld-Contract-Core: <session expected core>
```

成功内层含 `status:ready`、`terminal_ack:v1`、`bound_fee:v2`、`transport_commitment`。注意 capability v1 与最终 receipt v2 不冲突。

行情 feed 返回 `after,latest_market_window,windows,total_market_windows`。每帧 `market_window,logical_tick,market_revision,world,issuers,quotes,projection_sha256,published_elapsed_ns`，只读已发布帧。深度返回 `version=aggregate-top-depth-v1,after,latest_market_window,windows`；每帧 `market_window,logical_tick,market_revision,instruments,capture_elapsed_ns,version`，每个 instrument 的 `bid/ask` 可 null，非空含 `price_ticks,first_fifo_quantity,aggregate_quantity`。旧 `best_bid/best_ask` 的数量仅 FIFO 第一个订单，不等于聚合深度；aggregate 是最优价挂单总量，含自己，不保证可成交，不是多档盘口。按已收到的最后 market_window 前移 cursor，未发布 cursor 409；市场已成交数据不能用参考指数替代。

### 3.2 决策窗口、实际成交、费用

逻辑 720 市场窗口、180 决策，决策轮 n 的 `market_window=1+4*(n-1)`、`tick=121+4*(n-1)`；最终 tick=841。720 次是加速运行，不是每 5 秒真实等候。每次私有 `/window` 当前实际响应含：

- `protocol,round,tick,market_window,observation,world,previous_receipts,own_orders,public_company_profiles,max_actions,trading_rules,timing,plan_commitment,prior_traded_closes,transport_commitment`；
- 只有第 1 轮 `public_history` 指向已发布历史；该固定预览在第 37 轮有身份授权的可选 `private_physical_fact`，不能假定每轮存在、更不能伪造；
- `observation.market_revision,current_tick,account,instruments`；account 的 `cash_minor,available_cash_minor,reserved_cash_minor,positions`，positions 含 instrument_id/quantity/reserved_quantity。账面价格单位为整数 ticks，金额用 minor integer，数量单位股；
- `execution_fee_state` 与 `execution_updates` 实际已提交、已释放的 own 成交/费用，不是未来预测。fee_state 含 `fee_execution_binding,fee_policy,fee_bps,fee_denominator,reserve_rule,settlement_provenance,current_tick,market_revision,committed_head,committed_head_sha256,request_cursor,next_cursor,own_cash_minor,reserved_cash_minor,available_cash_minor,own_fee_remainder,own_cumulative_paid_fee_minor,source_cut_identity_sha256,source_cut_sha256,pages_sha256,fee_state_sha256` 及 version/plan/transport。

分页：`execution_updates` 第一页字段 `fills,has_more,next_sequence,next_trade_index,snapshot`；snapshot 含 `snapshot_id,round,observed_revision,committed_head,page_count,pages_sha256,fee_state_sha256,committed_head_sha256`。若 has_more，按当前 snapshot 与上页**实际** next_sequence/next_trade_index 请求续页（返回相同 snapshot identity 扁平化字段+page 编号+四个分页字段），直到 false；同一轮、完整覆盖才能提交，不可跳页、跨轮或倍加成交。最多 64 页、每页 256 条（SDK 校验）。每条费收据字段为 `sequence,trade_index,trade_id,instrument_id,order_id,side,price_ticks,quantity,executed_at,notional_minor,paid_fee_minor,remainder_before,remainder_after,passive`；remainder_before 必须对应上次收据。手续费 5 bps（0.05%），账户携带余数，`paid,remainder = divmod(previous_remainder + notional_minor*fee_bps,10000)`；不得以自己推算的费用覆盖已结算实际 receipt。现金、可用、冻结、持仓以最新 verified account/fee_state 更新，不根据 202 直接减现金。盘口支持、风险和 hypothetical liquidation 与实结算不同。

实际提交 body 只有四个键，严格类型，max 16 actions，最大 order_id 96 非空无空白字符，新 submit ID 会话内唯一（含已取消/成交），instrument_id 来源于当前符号，size/price 正整数最大 2^31−1，1 股 lot，实际账户资金/持仓仍决定订单拒绝或成交。以下是格式示意，不是要执行的交易：

```json
{"protocol":"marketworld-economic-window-v1","round":1,"observed_revision":123,"actions":[]}
```

空 actions=[] 是明确 hold（轮次、revision 必须实际替换）。提交或撤单：

```json
{"protocol":"marketworld-economic-window-v1","round":1,"observed_revision":123,"actions":[{"kind":"submit","order_id":"my-order-0001","instrument_id":"F01","side":"buy","price_ticks":1000,"quantity":1}]}
```

`{"kind":"cancel","order_id":"my-order-0001"}` 仅撤自身已存活动订单。202 `{"status":"received"}` 或相同最近已接收决策的精确重发 `{"status":"already_received"}`，不会重复入队。不同 body 重试、过期/未来轮次、重复 ID、未完成私页均失败。传输日志需区分 admitted、durable receipts、fills；不能将 202 算成交易次数或收益。单场全 hold 虽合法提交，但当前 **已打包的工程资格 host 在终端 ACK 后还要求至少一条真实正费用收据**，不足时会标失败；这不是一般 benchmark 的 hold 控制入口，不应通过强制买卖伪造科学合格。

### 3.3 终局与错误

`/status` 含 phase, round, logical_tick, observed_revision, remaining_ms, market_window, total_market_windows, total_decisions、operator_phase、terminal_preparation_failed、preterminal_readiness_wait_seconds。终局准备阶段依次 sealing、independent_engine_replay、independent_paid_risk_replay、terminal_ready；明确 failed 即停止。全逻辑 180 个决策收到最后 202 后可等待预提交 bound 1200s，host 总 wall budget 1200s 并非额外可延长。收到实际 `GET /terminal` 200 后 **5 秒内** 校验完整 receipt 并 ACK（SDK 预留 0.5 秒）；不要先做额外绘图或请求。其内层含 `actual_account,actual_mark_valuation,actual_terminal_settlement,actual_terminal_valuation,final_receipts,own_orders,final_unseen_fills,final_fee_page_boundaries,final_fill_cursor,execution_fee_state,latest_accepted_fill_snapshot`、状态/180/720/841/recovery 标志，外层还提供 terminal_receipt_sha256。核对剩余成交、页完整和 digest。终端查询未验证 409，不能拿上次缓存确认。

终端 `actual_terminal_settlement` 区分 settled cash change、持仓及订单是否平、实际 cash-only P&L/return（仅全部平仓且无挂单时非 null）、paid_fee/remainder。没有强制清仓；`actual_terminal_valuation` 的 last-trade mark、quote-supported 可空 mark、可立即执行 hypothetical full exit、partial cash、residual_unsold 是估值/投影，不是实际卖出或 realized return。数据显示 null 就表示不支持/没有实际值，不能转换成 0。最终 ACK 回显 digest，随后关闭 listener 并删除本场凭证。前端完成状态还须等待 operator-complete，而不仅是 ACK。

成功的 history、feed、depth、ready、window、续页、status、terminal JSON 使用 `marketworld-admission-payload-v1` 外层五字段（admission_receipt_version/admission_commitment/public_contract_core_sha256/admission_payload_sha256/admission_receipt_sha256）；contract 是直接承诺对象，decision/ACK 不是该外层。规范 SHA-256 为排序键、紧凑 JSON、ensure_ascii=True、禁 NaN 的 UTF8；outer payload 排除五字段（终端先排除 terminal_receipt_sha256），receipt digest 对象为 `{"version":"marketworld-admission-payload-v1","admission_commitment":…,"public_contract_core_sha256":…,"payload_sha256":…}`；terminal digest 为 `{"version":"terminal-receipt-v2","plan_commitment":…,"terminal":<完整 wrapped terminal 去掉 terminal_receipt_sha256>}` 的规范 digest。使用已实现的 SDK，而不是在 JS 中近似重建数值/签名。

错误重点：401 凭证错误；400 无效类型/未知 symbol/不支持 ack version；409 历史未完成/承诺不符/游标、轮次、截止时间、重复ID或不同重发；410 会话/ACK 已关闭；413 body >262145 bytes；408 body 接收超时；FastAPI 参数类型错误 422。204 不是错误，只表示没有待决策；仅有限等待或相同请求的受限重试，绝不自动换策略重发。实际服 2s 决策；SDK 本地得到窗口后按 1.8s 内完成续页+验证+提交，使用持久 HTTP/有界退避，避免 Windows 大量新连接。正常等待历史可 300s，历史完成后 readiness 等待 180s；不要在 2s 窗口临时发出长 LLM 请求。

## 4. 本地 Agent 最小接入

**优先直接复用包内 `assets/bound_admission_sdk.py`**（stdlib），源 [6257d9c2…](https://github.com/111ignore6/marketworld/blob/6257d9c2da6f736d30f68efd69b636af655830df/docs/research/bound-admission-participant-sdk-terminal-ready-v1/bound_admission_sdk.py.txt)，SHA `58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5`。实际 SDK 与 reference B 的策略可分离，前端采用自己的选择函数。以下骨架仅用于可信本地 Agent、非自动运行（choose_actions 由用户编写）：

```python
import json, os, runpy
from pathlib import Path
# SESSION_PATH / SDK_PATH 用实际路径；仅当前受控参赛进程。
session = json.loads(Path(SESSION_PATH).read_bytes())
os.environ.update(session["environment"])   # 不打印
ns = runpy.run_path(SDK_PATH, run_name="_local_agent_sdk")
with ns["BoundAdmissionSDK"].from_env(logger=lambda *a, **k: None) as sdk:
    opened = sdk.open()  # {"contract": ..., "history": ...}
    for _ in range(180):
        verified = sdk.next_window()  # window + execution_fee_state + actual_fee_receipts
        actions = choose_actions(verified["window"])  # own strategy
        receipt = sdk.submit(actions, "local-policy")  # received / already_received
    result = sdk.finish()  # terminal + execution_fee_state + actual_fee_receipts + ack
```

用于正式工程证据时，应保留 SDK trace 在 owner-only 目录；上例静默日志仅集成示范。前端公有行情抓取可另用只读本地 transport，不能阻塞决策时钟；SDK 的 `public_page(route, after=0)` 仅 ready 状态，若当前 pending 就不要调用。推荐单一 Agent 后端负责协议、凭证、校验和决策，前端只消费经脱敏的 typed 状态、行情、实际成交、终局、错误；不自行拼接订单私密授权。

该精确 listener 由 FastAPI `openapi_url=None` 创建，**没有可用的 /openapi.json 或 bundle 内生成 TS contract**；勿拿旧 ControlServer OpenAPI 类型硬套。实际 `GET /contract` 的 `decision_schema` 才是当前输入 schema。可从以下锁定源码读取更多字段、实际错误和类型：
[外层 admission](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_admission_bridge.py)；
[费用协议](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/paced_bound_fee_product.py)；
[分页、深度和历史](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/paced_http_product.py)；
[行情及 decision](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/paced_http_research.py)；
[基础动作类型](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/windows.py)；
[operator runtime](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_operator_runtime.py)；
[固定配置](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/bound_policy_core.py)。

## 5. 生命周期、资源和结果展示

配置：20 公司 / 100 背景交易者，120 历史日 + 30×24 窗口，180 决策，初始 cash=100,000,000 minor，1 股 lot、5bps 费用；正式角色 size/anchor 为 role-notional-sizing-v1 + prior-traded-close-v1。固定公开工程 seed/profile，不能修改 session 私有输入、政策参数或手动乱市后继续声称同一考核。每场独立 `%LOCALAPPDATA%/MarketWorld-bound-preview-*`，包含受保护 operator 数据、状态、安全摘要与可选 reference trace，非自动清理旧交易证据。正常/捕获失败删除 session.json；硬杀可能残留已失效凭证，严禁重新使用。关闭所有相关进程后由 owner 自行管理旧 session 空间；不要删除正在运行的 DB 或私有证据。状态文件 `preview-status.json`：doctor-no-market、operator-complete 或 failed；operator 的 `public-result.json` 是本地安全结果文件而非已提供 live leaderboard GET 路由。

当前 host observed budgets：wall 1200s、采样 RSS 1 GiB、采样 operator workspace 1 GiB（非系统硬配额/全进程树）。用户 Windows 实际表现需自行验收。已通过一次完整真实 native portable 路径（[run52377522105](https://github.com/111ignore6/marketworld/actions/runs/52377522105)）：

| 实际工程验收 | 数据 |
|---|---:|
| market windows / decisions | 720 / 180 |
| accepted actions / actual positive paid fills | 288 / 288 |
| 参考策略终局全部平仓、实际 settled cash | 102,762,856 minor（+2.762856%） |
| 实际 entrant fee / turnover | 248,106 / 496,212,104 minor |
| host accelerated elapsed | 437.35s |
| sampled operator RSS / root workspace | 214,171,648 B / 91,357,876 B |
| precompaction DB / verified sealed DB | 63,684,608 B / 15,818,752 B |

实际 Doctor、StartPreview、RunReference 和独立 verifier exit0，终端 receipt ACK，真实耐久账和 trace 独立重放通过。仅为固定公开工程种子，不保证策略收益、全机器性能或 real-hour、正式排名。报价覆盖 720×20 两侧有序，不等于可执行收益；quote-mark MDD 实际为 null（只有 83/721 支持），假想立即退出风险值不可替代实测实现收益。

**科学证据单独面板：** 最新原生公开 known-seed H/H0 匹配因果实验 [run52389712506](https://github.com/111ignore6/marketworld/actions/runs/52389712506)、[独立安全 readback](https://github.com/111ignore6/marketworld/tree/2c3abb8aee46d7b3b2122abca17ad810bfd5c34f/docs/research/public-known-native-stage-b-independent-readback-v1)。两臂同历史、720×180 实际空决策，无参赛者买卖/费用，真实物理 shock 与无 shock 对照；D10–12 目标实际 paid VWAP H−H0 −49.4341bp（参考 −46.3553bp），不是只有参考数字变化。一个已知 seed 内的模型因果证据，不是广泛有效市场、独立价格发现或真实世界校准结论。**不属于现有 portable 脚本可启动的控制组实验**，不是新增参赛者成绩。前端可展示单独 [CAUSAL-V1.md](https://github.com/111ignore6/marketworld/blob/5d93667d725e3dbe9bf12b4f6f1feeba66ab6edf/docs/research/bound-native-evidence-board-v1/CAUSAL-V1.md)及[结构化 sidecar JSON](https://github.com/111ignore6/marketworld/blob/5d93667d725e3dbe9bf12b4f6f1feeba66ab6edf/docs/research/bound-native-evidence-board-v1/causal-v1/causal-unranked-sidecar-v1.json)（离线证据，不是 HTTP route；大有理数分子/分母是十进制字符串，不要用 JS Number 丢精度）。保留单独工程证据行与未排名标签，不要与 participant P&L 平均，不构造综合分或正式榜单。

现阶段可以接本地前端、可信策略和可解释结果；不能声称盲测或恶意程序隔离、联网多 Agent 竞赛、真实一小时新配置已完成。旧模拟器和原控制面继续独立存在，不因本预览砍功能。

# MarketWorld 本地已完成会话对比导出器（预览）

单独的只读 JSON 导出工具，不改主产品 ZIP、不改 SDK、旧模拟器、原 ControlServer 或 REST 加装器，也不会启动任何市场。适用于已经实际独立复核结束、原始受保护证据仍保留的本地 owner 会话。**无正式评分、排名或模型能力结论。** 它不是传统公开排行榜。

## 使用方法（Windows）

1. 将本 ZIP 解压到独立目录，例如 `D:\comparison-addon`。保留原 `MarketWorld-endogenous-owner-win-x64.zip` 的完整解压目录不变。
2. 用主包原生工作流准备/运行场次。保存准备时输出的 `session`、`precommit_sha256`、`activation_sha256`。可以选取不同 Agent、不同种子的既有本地结果，最多 64 场。不能重复导入同一个场次。
3. 创建本地 `compare-input.json`（绝对路径、三个字段全部使用真实值，示例中的 ID 是自己选的简短显示名称，不填密钥或实际个人信息）：

```json
{
  "version": "marketworld-owner-comparison-input-v1",
  "sessions": [
    {
      "id": "agent-a-1",
      "session_path": "C:\\Users\\you\\AppData\\Local\\MarketWorld-local-a",
      "precommit_sha256": "<64位小写十六进制>",
      "activation_sha256": "<64位小写十六进制>"
    },
    {
      "id": "agent-b-1",
      "session_path": "C:\\Users\\you\\AppData\\Local\\MarketWorld-local-b",
      "precommit_sha256": "<64位小写十六进制>",
      "activation_sha256": "<64位小写十六进制>"
    }
  ]
}
```

文件路径必须是本机真实绝对路径。输入清单含本机受保护会话目录路径，不要共享它。可从原 CLI 准备输出获取目录；REST 加装器的本地目录由其 32 位 session_id 映射到同用户 LocalAppData 下的 `MarketWorld-owner-control-<session_id>`。REST GET 状态可提供两个承诺哈希，但不会向浏览器返回私有路径。

4. 从 **原主包目录** 打开 PowerShell：

```powershell
.\endogenous-runtime\python.exe -I -B -X utf8 "D:\comparison-addon\owner_local_comparison.py" `
  --package-root (Get-Location).Path `
  --input (Resolve-Path .\compare-input.json).Path `
  --output (Join-Path (Get-Location).Path "comparison.json")
```

输出必须是全新本地文件。无需系统 Python，无需运行 HTTP 服务，无需再次运行市场；没有额外 REST 端点。导出器只读取已指定的 owner 会话，核验原封存数据库与实际证据清单/SDK trace 哈希，不复制私有文件，不读取或输出明文 token，不改已完成证据。

## 输出 JSON（前端接入）

`version="marketworld-owner-local-comparison-v1"`，包含：

- `groups[]`：按实际验证的经济条件分组，`group_id` 为组哈希。只有 `semantic_group_verified=true` 才具有下述同组可比含义；无法明确验证语义的真实结果单独作为 singleton，不能与其他结果混比。
- 每个组的 `economic_scope`：种子、经济 profile、初始现金、窗口/决策规模、真实决策时限、费用/成本口径、锁定源版本。
- `wire_groups[]`：原始完整传输/承诺身份分组（排除参赛 Agent 身份后），`distinct_wire_identities`、`commitment_salts_may_differ` 标记不同会话承诺盐值。即使经济条件相同，黑盒 Agent 可能观察并使用不同承诺哈希；不能宣称逐字节相同公开输入或选手策略可复现。
- `rows[]`：仅独立复核成功的结果。包括实际 720/180/181/721/ACK、初始与已结算现金、实际现金 P&L/收益率（必须完全结清，否则 null）、最近成交价估值、假设退出估值、实际付费/成交额、受理/拒绝/成交与付费回执数、持仓与决策时点覆盖、风险 MDD 与市场公开流动性统计、封存数据库大小和主机记录墙钟。
- `cash_return_desc_session_ids`：**同一已验证经济组内、完全结清场次**按实际现金 P&L 从高到低的描述性展示顺序。没有名次或全局排序；非平仓不排序（`nonflat_not_sorted_session_ids`）。若两场无比较依据，请展示各自结果而不是拼榜单。
- `technical_or_unverified_sessions[]`：停止、失败、未完成、无法验证或保留证据已修改/清理的场次，单独展示，没有收益/评分的替代零值。

展示单位：金额 integer minor 除以 100；`actual_cash_only_return_percent` 已经是百分数；`market_grid.held_quote_coverage` 等是 0–1 比率，乘 100 展示百分比，持仓时点为 0 则 null。完整网格 MDD 为 null 时表示覆盖不足，**不要填零、补齐或给综合评分**。假设退出回撤不是实际卖出回撤。费用、成交额、主动/被动入账均来自实际回执/结算，不把受理当成交。

## 比较边界

原有 `/v1/research/leaderboards` 是旧实验安全发布快照，不支持自动导入此类新 owner 会话；旧 `/control/runs/economic-matrix/evaluate` 仍按其原注册表规则工作。因此本工具采用独立文件导出，而不重写原榜单/模拟器。

分组依据锁定版本的实际预提交：完整世界配置与后台策略、完整 typed stimulus 事件/物理冲击/事实授予、种子、名义基准与冲击账本、同一费用 genesis manifest、原始 source/wheel/runtime/SDK/验证器、风险政策、实际 2 秒决策规则、完整本地合约语义与存储分组。唯一剔除的是已明确核对的会话身份盐值和由其派生的 core/fee edition/contract/admission 等承诺链接；原始 wire 身份仍单独保留。实际费绑定 config fingerprint 与 risk_execution_sha 用原引擎的无市场 I/O 纯构造器重建验证，运行时 source lock 实际核验失败就不做语义合并。

这是可信本地所有者的描述性对比，不是不同模型的独立盲测排名。不同种子、市场参数、刺激、费用、风险政策、预算等必须分组。没有统一可交易宽基市场收益时不推断市场整体涨跌。不要将少量同种子正收益解释为技能。

## 已做验证

- 7 项自包含单元测试全部通过：重复身份拒绝、种子/刺激变化分组、费用/时限或篡改拒绝、现金 HOLD 和非平仓、MDD null、实际 ACK/回执一致性、同组排序和技术失败分离。
- 使用实际 Windows 已冻结的 [block1 StageA run52567641865](https://github.com/111ignore6/marketworld/actions/runs/52567641865) 原始包，在 Linux 纯计算中使用锁定源码 [2d1b98c4](https://github.com/111ignore6/marketworld/commit/2d1b98c4c33e10dd36eae12406fc0207dd77ea10) 重构真实 fee-bound config 和 risk hash；合法改变同种子 nonce 后重生成真实 fee genesis/edition 和 local admission，语义组不变、wire 组不同；改变 typed rumor 文字后得到不同语义组。没有启动交易所或创建交易 DB。
- 对 [实际四个 Windows 已独立复核结果](https://github.com/111ignore6/marketworld/tree/ca1b8696b358c18fc19f5d5d0a2d46cc8715d380/docs/research/endogenous-local-prospective-block1-native-readback-v1) 的原始安全 primary SHA 重新核对并投影，HOLD 无持仓覆盖 null，实际主动策略风险回撤 null 均保留，同组描述性现金展示顺序和失败隔离正确。上述公开研究样本不是排行榜。另对 [主包完整 owner 原生样本](https://github.com/111ignore6/marketworld/tree/67a19e933c2e09ea151c6042d21242c9f4976216/docs/research/windows-owner-portable-full-sample-green-v1) 的原始 primary SHA 核对并投影，确认实际现金 P&L −10 minor、费用 30 minor、2 条付费回执、4 个持仓点覆盖 4/4，selector/rank false。
- **此小工具尚未在 Windows 上对真实已完成 owner LocalAppData 目录做完整 CLI 端到端验收。** 主包的真实完整 CLI 独立复核和 REST 短停止此前已经原生验证；这次仅验证对比投影/分组和实际归档样本，未开展任何新市场。作为单独预览使用，不替代原产品结果。


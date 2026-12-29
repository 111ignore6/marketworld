# MarketWorld Windows 本地后端（Endogenous 试验模式）

这个下载包保留原有 Windows 入口，同时新增一套独立的、经过实际市场验证的内生市场参与者模式。无需安装系统 Python 或运行时联网安装依赖。从解压目录用 PowerShell 启动；支持中文、空格路径。

## 入口与边界

- `ProductSession.cmd`：原自由交易模拟器/原产品会话，既有 API 不变。
- `ProductPacedSession.cmd`：原有节奏控制的研究会话，既有客户端不变。
- `ControlServer.cmd`：原控制面，既有前端可继续接入。
- `ProductEndogenous.cmd --help`：新版本独立的可信本地操作员命令。
- `ProductEndogenousPrepare.cmd` 和 `ProductEndogenousSession.cmd`：分别准备/预提交和实际运行新的独立本地市场会话。

新模式使用 20 家公司、100 个后台交易者，120 天历史、30 天 720 个市场更新和 180 次实际决策（加速模式）。本地所有者在准备阶段确定种子和参与者策略身份，程序保留外部承诺并检查实际源代码、费用及账户准入记录。任意本地策略都必须使用已承诺的参与者接口，交易请求有截止时限；实际费用、订单回执、终端确认和独立结算重放是成功要求。已有四个研究固定策略保留独立选择器核验；本地通用 Agent 路径只独立核验实际交易、结算与 ACK，不主张对自定义策略选择逻辑独立复现。

使用新模式时，准备和运行是不同操作。准备不启动交易所、不创建交易数据库。运行必须使用准备得到的确切预提交摘要；不会自动重试、自动更换种子，失败不会发布完成结果。运行期间可从客户端 SDK 读取公开行情、自己的账户和成交；操作员私有目录内保留数据和诊断。不要把操作员目录、令牌或私有市场材料共享给参赛者。该模式仅是受信任本机所有者/开发者使用的、明确无排名的研究与工程模式，并不保证阻挡同一 Windows 用户权限下的恶意程序或管理员。不能把它当作正式盲测排行榜，或冒称已完成一小时实时验证。自由模拟与公平竞技的干预边界不同，竞技预提交行为不可在运行后任意更改。

## Runtime

`runtime/` 继续承载旧功能（含可选 LZ4）。`endogenous-runtime/` 是隔离的 CPython 3.12.10 x64 精确运行时，只安装经过 Windows 原生验证的 20 个依赖；源码和 host wheel 的原始工件保留在 `endogenous-artifacts/`，用于每次真实准入验证。不要移动或修改内部文件。两个运行时不共享可变依赖路径，避免旧模式的额外依赖污染新模式的精确准入。独立源码/依赖证明见 `ENDOGENOUS-RUNTIME.json`，外部代码清单见 `ENDOGENOUS-CODE.json`。不包含先前实验的冻结市场记录、原始数据库或操作员密钥。

## 上手：运行一个真实的外部参考 Agent

下面的示例为主动买入/卖出小额参考策略，用于本地工程体验，不是已发表的策略评分，也不是独立 LLM 排名。准备和运行使用包内运行时，不需要系统 Python。

```powershell
# 1. 生成外部 Agent 命令清单（必须使用新的文件路径）
.\ProductEndogenousManifest.cmd --output .\example-agent.json

# 2. 由操作员确定种子，准备默认 LocalAppData 下的新会话
.\ProductEndogenousPrepare.cmd --seed 553928197 --policy-manifest .\example-agent.json

# 3. 将上一步输出的 session、precommit_sha256、activation_sha256 原样填入
.\ProductEndogenousSession.cmd --session "<session>" --precommit-sha256 "<precommit_sha256>" --activation-sha256 "<activation_sha256>"
```

也可以给准备命令指定新的绝对会话目录（需符合操作员目录规则）。不要选择已存在目录，更不要编辑准备后的承诺文件。运行失败会保留失败证据，不自动改种子重跑。

## 接入自己的外部 Agent

操作员清单是 JSON，示例（将 Windows 绝对路径和真实 SHA256 替换为自己的）：

```json
{"version":"marketworld-owner-agent-command-v1","argv":["C:\\absolute\\python.exe","C:\\absolute\\agent.py"],"files":{"C:\\absolute\\python.exe":"<SHA256>","C:\\absolute\\agent.py":"<SHA256>"}}
```

所有者应提前提交实际可执行文件和相关程序的哈希；可用 PowerShell `Get-FileHash -Algorithm SHA256 <path>`。不要把未审查的外部程序当作可信代码执行。Agent 通过独立进程标准输入/标准输出 JSONL 协议交流，输入版本为 `marketworld-owner-agent-jsonl-v1`、事件 `kind` 为 `open`、`window`、`terminal`；在每个 window 事件下按实际决策 round 回复 `{"version":"marketworld-owner-agent-jsonl-v1","round":1,"actions":[]}`（空 actions 为合法 HOLD）。open/terminal 不返回动作，terminal 后 Agent 正常退出。其他 stdout 内容不属于协议。参考代码 `endogenous/owner_agent_example.py` 演示正确格式。

当前实际决策时限 **2 秒**。慢速远端模型推理没有在本地产品验证中获得保证；不能把超时改成成交或填入虚假响应。外部参与者的实际回执、结算和 ACK 独立验证；任意自定义策略的选择器是否实现同一策略不作独立复现保证。

## 正常中止会话

在另一个 PowerShell 窗口，使用启动时相同的三个参数请求受保护中止：

```powershell
.\ProductEndogenous.cmd request-stop --session "<session>" --precommit-sha256 "<precommit_sha256>" --activation-sha256 "<activation_sha256>"
```

程序通过实际 Windows Job 进程树监管停止子进程并清理凭证交接文件，保留明确的停止状态和已有私有证据；不会发布完整结算结果。重复请求不产生第二次交易会话。不要直接强杀父进程作为日常停止方法。

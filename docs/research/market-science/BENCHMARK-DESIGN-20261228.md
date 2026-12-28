# MarketWorld 完整模拟器与标准化能力 Benchmark：验收设计参考

2026-12-28 北京 18:30。设计方向由用户确认：Benchmark 是核心用途，交易模拟器是基础产品；不为了公平排名删除自由操盘、人工事件、角色、交易与场景。模式、权限和结果准入不同，底层共享。市场不必理性或真实股市的完整复制，但必须让不同信息、判断、执行和风险选择产生真实、可解释、可重复且并非固定收益的决策后果。该文档是当前设计依据及验收要求，不是已完成证明。

## GitHub 对照研究（固定源码快照）

以下只借鉴设计与失败教训，没有复制上游代码或添加第三方依赖。若后续复用具体实现，逐文件核对许可证/依赖，保留授权和归属说明。GitHub 元数据未识别许可证的仓库标为待核对，不推定可复制。

| 项目和固定参考 | 可用设计 | 应避免/不替换本项目 |
|---|---|---|
| [ABIDES ExchangeAgent](https://github.com/abides-sim/abides/blob/c4bf157678928934417aba6073eb0651aeaf6d15/agent/ExchangeAgent.py)；[README](https://github.com/abides-sim/abides/blob/c4bf157678928934417aba6073eb0651aeaf6d15/README.md) | 消息式交易所、队列、可配置延迟、独立策略角色和决策时刻。对每个参与者记录观察/动作/执行时点。 | 其开盘通过参考值初始化 last_trade；MarketWorld 已独立发现未成交参考被误用为成交价的问题，不照搬。GitHub 许可证 NOASSERTION，代码复用前需单独核对。 |
| [BristolStockExchange](https://github.com/davecliff/BristolStockExchange/tree/6ebc4155440b07c6102c888040899e6a01383f43) | 简明策略接口、公开盘口、交易回报、教学型对照实验。 | 单金融工具及零延迟假设不适合真实5秒市场与多资产；README声明MIT，但GitHub元数据NOASSERTION，需核对 LICENSE 原件才复制代码。 |
| [PettingZoo API test](https://github.com/Farama-Foundation/PettingZoo/blob/ecb0efc64316f6bdac70c117c04aecaca5bab1f2/pettingzoo/test/api_test.py)；[AEC](https://github.com/Farama-Foundation/PettingZoo/blob/ecb0efc64316f6bdac70c117c04aecaca5bab1f2/docs/api/aec.md) | 独立接入协议一致性测试：观察与行动合法性、种子reset、结束/截断以及终局可读取、同状态重放。 | Python环境API不是LLM外部接入必需依赖，保留统一HTTP/JSONL并以契约测试覆盖。GitHub MIT。 |
| [OpenSpiel Spiel API](https://github.com/google-deepmind/open_spiel/blob/4956843d7375e29a4c986425c66f897d7ac15340/open_spiel/spiel.h) | 明确私有信息状态、公开观察、合法动作和独立机会节点；非法动作不得污染有效状态。 | 不把股票市场改成固定单回报的棋类。Apache-2.0。 |
| [FinRL-Meta](https://github.com/AI4Finance-Foundation/FinRL-Meta/blob/fabd0077c1b6cb07d52d6de04315859705884696/README.md) | 训练、调整、测试隔离；市场数据层、环境层和Agent层分开；基线独立。 | 历史数据重放不能取代由参与者生成的市场真实撮合；不要依赖外部真实金融数据或自动实盘。MIT。 |
| [SWE-bench harness](https://github.com/SWE-bench/SWE-bench/blob/02e7a74ffd0b707aab73d203fe87bdc7c76afc8e/docs/reference/harness.md) | 答卷与判卷分离、环境固定、独立运行结果以及提交身份。其结果缓存仅用 run_id+instance_id 的已知配置限制表明本项目必须绑定策略/模型、版本、种子、实际产物哈希，而非只绑定显示ID。 | 不将 Docker 设为自由模拟必需，避免大镜像和机器限制；隔离必需的排名模式单独要求。MIT。 |
| [HELM code design](https://github.com/stanford-crfm/helm/blob/63754d05db6f874e41a395880fb573890a13e791/docs/code.md)；[tutorial](https://github.com/stanford-crfm/helm/blob/63754d05db6f874e41a395880fb573890a13e791/docs/tutorial.md) | scenario/run/metric 分层，单位样本原始统计和结果分维聚合。清晰测试集与训练集；每个seed/场景有明细，榜单按版本/资格和字段显示不确定性。 | 不用随意动态权重或只报一分。Apache-2.0；原项目处于维护模式，参考架构不依赖其运行。 |
| [Inspect AI Agent Bridge](https://github.com/UKGovernmentBEIS/inspect_ai/blob/6e8325a3844386809b006a88a42396f3dd56007c/docs/agent-bridge.qmd)、[sandboxing](https://github.com/UKGovernmentBEIS/inspect_ai/blob/6e8325a3844386809b006a88a42396f3dd56007c/docs/sandboxing.qmd)、[human-agent](https://github.com/UKGovernmentBEIS/inspect_ai/blob/6e8325a3844386809b006a88a42396f3dd56007c/docs/human-agent.qmd) | 外部 Agent 接入桥、数据/策略/独立评分边界、人工和模型使用相同任务及评分，可信隔离与证据；高风险执行使用强隔离。 | 同用户本地子进程、过滤环境变量和HTTP bearer并非安全沙盒。自由模拟可本地运行；不可信竞赛参与者应从隔离主体/网络接入，正式资格需可核验证据。Inspect AI MIT。 |
| [AISI sandboxing toolkit](https://github.com/UKGovernmentBEIS/aisi-sandboxing/tree/c9f2ea1b2a190b92fc2b69a97c237f3a33ee6bee) | 工具、宿主、网络边界分开考虑，测试攻击/泄漏的最小有效权限。 | 不是默认安装大型集群，更不能擅自改用户系统权限。GitHub 未报告识别许可，代码不用。 |

## 设计：共享产品核心，不删功能

1. 自由模拟器：本地人工或Agent接入，导演可按权限安排消息、角色、实体冲击、市场场景、交互交易和探索；结果完整可查看、复盘、导出。互动结果标为自由模拟/未排名，不能伪装固定考试。
2. 竞赛模式：冻结版本/源及策略身份、种子承诺、场景脚本、角色/信息受众、统一时序预算、评分和有效性规则。公平优先时使用独立同源市场配对；真正共享竞争市场只在参与者隔离与统一调度已验证后作为另一个版别。
3. 外部Agent桥：最小可学习协议，成功连接后有版本、可见证据、合法动作和时间边界，按同一协议手动/自动参与；独立凭证/隔离，不默认由后端执行任意参赛程序，不泄漏私有世界。终局可查，清楚区分超时、无效、主动持有、订单接收、实际成交、剩余资产。自由模式的可信本地权限不等于竞赛可信。
4. 操作者事实与消息：实体经济事件是受信任操作者的明确承诺，独立实际未来经济产销变化及公告；提前事实限授权字段，不能把事后真实产出/收益/价格暴露为提前已知。传言与更正保留原记录，不能追溯改写过去。市场互动的权限和评分准入分开。
5. 独立判卷：分开报告实际全可执行清算收益（不可全清为空值）、现金与残值、风险、信息决策/行为诊断、时间与可靠性，保留失败分母。仅可比较的完整预注册版别进入榜单；可选冻结综合权重及不确定性，绝不把未认证真实LLM或已知工程seed榜单当正式排名。避免以交易次数或绝对盈利作为能力。
6. 真实验收：独立参赛者依用户文档从零接入，做出基于公开/授权信息而不是隐藏真相的实际选择；测恶意输入、重复、超时、跨身份、断线、停止、持久回执、代码/数据篡改、资源/存储；强制无效状态不得进入正式评分。Windows实际端到端、原有模拟器功能与设计规模回归。独立体验的具体缺陷优先于统计测试数量，先修真实阻碍再重新实际体验。

## 当前样本与边界

18:20 的 PR41/PR42 证明了实际操作和固定边界操盘的部分功能；独立跨运行原始凭证链摘要不应要求字节相等（单链验证和16个业务字段相等，保留原红CI）。正在构建统一版本、真实早期事实连接、榜单和安全验收。当前工程公开种子不作为正式榜单，也不替换原48臂失败。真实大模型/独立未知种子之前先完成持久存储、可信隔离和实际时序验证，再预注册统计计划。参考工程的实现或提供的能力没有因此被实际安装/运行或扩展授权。

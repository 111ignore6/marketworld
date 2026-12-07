# Backend Preview 与产品发布就绪状态

**当前发布状态：** Backend Preview 的本地、可信单 run 可运行垂直切片已通过 Windows/Linux 质量验收。完整 AI Benchmark 产品的 P0 控制面与对外发布条件仍未完成。请勿把 Demo 验收表述为竞赛平台、远程服务或存储容量认证已就绪。

## 两种不同的验收结论

| 范围 | 状态 | 含义 |
|---|---|---|
| 单 run Backend Preview 垂直切片 | **通过** | 已安装的包可以运行 loopback HTTP Demo；两个独立参与者客户端完成场景决策与交易，服务关闭后执行独立恢复和 SQLite 完整性检查，再重启并比较恢复后的参与者可见状态。 |
| 完整 Benchmark 的 P0 产品接口 | **未完成** | 本地浏览器 Preview 能创建、启动、推进一个可信实验并查看结果；仍没有 Run Registry、多 run 服务端生命周期、完整历史/报告读取和远程用户会话。 |
| 对外或不可信参赛者服务 | **未就绪** | 没有 OS 级进程隔离、硬资源配额、远程认证与会话、浏览器安全策略或可信的公开排行榜。 |
| 存储与大规模性能认证 | **未完成** | Windows 原生 V14 路径已通过完整 100k 筛选；质量 CI 和 100k 筛选均不能替代当前代码上的 Windows 百万级试点和完整资源门槛。格式晋级状态见[阶段基线](NEXT_STAGE_BASELINE.md)。 |

因此，“P0 Demo 验收通过”只描述第一行；完整 Benchmark 产品的 P0 仍开放。

## 已验证的 Preview 切片

质量工作流 [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926) 在代码提交 `0f942603e3297d0f4f75f80ea6457999b636ce4b` 上，于 `ubuntu-latest` 与 `windows-latest` 均成功。两平台各报告 **853 passed、46 skipped、2 warnings**。工作流安装项目 wheel 与依赖，脱离源码目录加载打包的默认场景，执行 Ruff、Mypy、全量 pytest，运行安装后的 Backend Preview Demo，并检查数据库、报告和恢复标记。

该 Demo 通过真实 loopback HTTP 使用两个独立客户端，完成默认场景的决策轮次并产生成交；随后独立恢复 SQLite 证据、执行 `integrity_check`、重启服务并比较恢复后的参与者观察、成交、回执和评价。详见[Backend Preview 验收说明](backend-preview.md)和[前端集成契约](frontend-integration.md)。

上述是早期通过记录；接手代码基线 `f285b09` 的 [Quality #47851844597](https://github.com/111ignore6/marketworld/actions/runs/47851844597) 同样在 Windows 与 Ubuntu 通过。新里程碑见[总体开发计划](NEXT_STAGE_MASTER_PLAN.md)。

46 个 pytest 跳过项包含未安装的 `marketworld_block_kernel`、DuckDB、LMDB 和 `rocksdict` 可选依赖用例。它们不应被记作通过；CI 也没有构建或认证这些可选路径。质量 CI 的适用范围是该 SHA 上配置依赖下的包安装、静态检查、测试套件及单 run Demo，不包含真实外部 Agent、公平竞赛、前端浏览器完整流程、远程安全部署、压力/耐久测试或性能基准。CI 细节见[工作流定义](../.github/workflows/quality.yml)及[阶段基线中的 CI 记录](NEXT_STAGE_BASELINE.md)。

## 隐私与安全边界

- Demo 仅绑定 `127.0.0.1`，由一个进程、一个 worker 持有一个 SQLite writer；这限制了当前支持的部署方式，不能当作进程沙箱或远程访问保护。
- Demo 令牌只在进程内使用，不写入输出包；初始化时发放的参与者令牌只展示一次，数据库保存其摘要。独立的 operator token 不得放入浏览器代码、source map 或前端构建产物。
- 输出目录包含 SQLite 数据库、完整场景与 manifest、指标、全局成交标识和证据摘要。应当按操作员私有实验材料保管，不直接公开或交给竞争参与者。参与者视图会隐藏对手身份字段，但全局成交序号、时间线游标等仍可能泄露近似市场活动信息；重复订单 ID 也保留一个可探测的使用状态信号。
- 本地 Preview 有专用本机会话及 Origin/Host 和 CSRF 检查；普通 `serve` 和本地 Preview 均未提供远程身份、授权策略或 TLS 部署。批处理资源数据是采样观测，不是硬 CPU、内存、磁盘、进程树或网络限制；不得运行不可信 Agent 并据此声称已隔离。
- HTTP 协议 1.1 相比旧 1.0 响应有破坏性变化。对外发布前必须明确客户端迁移和兼容策略。

更完整的接口字段、可见性限制及运维约束见[前端集成契约](frontend-integration.md)；产品能力与存储状态见[项目状态](PROJECT_STATUS.md)、[路线图](roadmap.md)和[阶段基线](NEXT_STAGE_BASELINE.md)。

## 完整产品发布前的验收门槛

1. **P0 实验生命周期：** 建立串行化的 run 生命周期与持久化注册表；定义创建、启动、检查、终止和结果读取契约；覆盖重复请求、响应丢失、初始化中断、服务重启、单写者约束及安全的参与者凭证重新交付。前端生成的 API 类型应来自运行时 OpenAPI。
2. **远程安全边界：** 在开放远程入口前实现身份/会话管理、operator 授权、Origin/Host 与 CSRF 防护、TLS 部署边界、密钥轮换及审计；为 Agent 明确并实测进程树、文件、网络和 CPU/内存/磁盘限制。loopback Preview 本身不能满足这些要求。
3. **实验可复现与故障隔离：** 将配置、种子、版本、来源、失败状态和资源限制纳入正式实验记录；验证多个独立 run、批量中断恢复和失败隔离。现有本地 batch 能力不等于远程实验控制面。
4. **Benchmark 评测交付：** 完成可复现的市场场景、稳定参赛 SDK/协议、完整结果与报告读取、多维独立评分和防数据泄露审查。排行榜和综合分须经过公平性、完整 cohort 与失败覆盖验收。
5. **存储与性能认证：** 按[阶段基线](NEXT_STAGE_BASELINE.md)的门槛，在同一代码、输入、耐久性和平台条件下完成完整候选矩阵及百万级验证；一并报告文件族、吞吐、延迟、封存/恢复、RSS、工作区、完整性和失败用例。存储候选没有通过前，不得宣称已认证或默认晋级。

此文档记录发布边界，不替代[阶段基线](NEXT_STAGE_BASELINE.md)中的 CI、存储和性能数据，也不代表以上未完成门槛已开始或通过。

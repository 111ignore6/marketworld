# MarketWorld — 工程审查、公开准备与产品路线（2026-12-02）

状态：开发分支 work/storage-next，核查代码 9015e69；main 未合并，六个堆叠 Draft PR 保留。本文综合已有实测与当前仓库检查，不是新跑分或安全认证。V8 仍是默认权威存储，V9/V10 为明确 opt-in 候选。

## 1. 产品与技术架构

面向完整 AI 系统的可复现经济环境 Benchmark；不限制模型、Harness、工具或子代理，不区分 Model/Agent track。统一外部协议、权限、规则、实验条件和评价。
- Python 3.12/FastAPI/Pydantic/Uvicorn 模块化单体；确定性整数逻辑时钟、命名空间 RNG、类型化事件与多标的价格时间优先撮合。
- 整数资产、跨标的资金冻结、平衡账本、费用、结算/撤单、自成交拒绝、幂等回执与 expected revision。SQLite 事务内 head fencing，故障恢复与 hash chain。
- V8 SQLite WAL 作为权威事务存储，检查点、完整重放和终态归档/显式双份验证回收；默认无需服务器型数据库。
- Storage Next .mwn 六表完整归档，分块列式、字典、FOR、zigzag delta、位打包、Zstd；可选 Rust/PyO3 内核保留原字节契约。V9 全 ID locator，V10 紧凑 fingerprint + sequence 并核对完整原 ID，碰撞不能成为错误命中。候选已实现独立单 run 写入/重启/封存、原子显式组提交（1..256）；并非线上并发自动封存或默认 HTTP 调度。
- 参赛 HTTP 与 JSONL v1/v2；可选信息与报价冲击、独立世界/种子、背景报价主体、决策窗口、超时、私有订单/成交反馈。批次终态边界恢复、失败记录、状态查询和同种子独立指标对比已有实现；不等于任意 AI 中途状态恢复或安全沙箱。
- 估值、固定节奏权益曲线、独立收益/风险指标；尚无正式排行榜服务、远程管理员完整控制面、认证场景集或真实 Harness 端到端认证。

## 2. 已记录的实测

第三轮百万级 [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748)，16c3c1e4，Ubuntu、四标的、1,000,000 durable actions / 500,000 fills、短 ID、Zstd/Python kernel，372 passed/15 skips/1 warning。原始类型证据、账本及状态一致。
- 约 332 MB V8，约 71 MB 单份完整冷档案，V10 139.293 MB；V8/V9/V10 恢复 31.98/47.43/47.10 s，完整归档独立恢复 56.39 s，检查点 5.44 s，V10 构建 33.31 s。
- V8 网关 4290.39 actions/s；多表示与 staging 同时保留的实验工作区采样峰值 1,030,760,518 B，阶段峰值 RSS 314,494,976 B。不是日常单 run 占用。V10 30s、网关 5000/s、实验峰值 1GB、冷档案 70MB stretch 尚未达到。百万 Windows 待认证。
- 第二轮 V10 恢复 1233.61 s 的查询计划退化已解决；不同 CI runner 不支持将所有差异归因给单项优化。
- [组提交 46728749222](https://github.com/111ignore6/marketworld/actions/runs/46728749222)，a1876afb，同 seed 4k actions，三轮，FULL/DELETE 同耐久策略：V10 group1→256 Linux 986.97→5391.07/s，Windows 944.48→9131.09/s；两平台 389 tests，进程提交前/后中断重试验证。非实时 HTTP 百万级性能，也不是物理断电认证。
- [StorageLab 46732580328](https://github.com/111ignore6/marketworld/actions/runs/46732580328)，100k 合成同源导入：SQLite/PG/MySQL/DuckDB 57534/13587/16659/376 events/s（初始逐行导入口径）；DuckDB aggregate 2.657ms vs SQLite 22.363ms。DuckDB 后续批量优化已实现，LMDB KV 另行比较；不能将此视为通用数据库性能排名或生产吞吐。
- [块策略 46736256098](https://github.com/111ignore6/marketworld/actions/runs/46736256098)：256 行 Zstd 块约 +4% 体积，随机查询约 3.7–3.96x 快于 1024；仍保留 1024 基准。[位内核 46738309122](https://github.com/111ignore6/marketworld/actions/runs/46738309122) ea881ca7 两平台 401 passed/18 skips/1 warning，保持字节一致；低位宽性能回退后改用混合 dispatch，最新全流程配对尚未核实。
- 更完整测量及严格口径见 performance-baseline.md、project-status.md、storage-lab.md。不要将不同版本、耐久模式或子步骤跑分混为一谈。

## 3. 历史公开前审查快照（后续状态见第5节）

当前 GitHub metadata 为 private，admin 权限存在。八条分支、六个开放 Draft PR；main→work/storage-next 比较返回 209 个变更路径，未见 .env 实体、数据库、归档或密钥类文件名；不代表全仓库或历史扫描。.gitignore 排除运行数据和真实环境文件，.env.example 普通配置。抽查 quality、million-action-certification、storage-lab、advanced-hybrid-and-batch、group-commit-compare、storage-native、reference-world-and-entropy 工作流以及示例计划和信息场景；未见明显真实凭证，storage-lab 使用临时 CI 测试口令。若干工作流上传 artifact，历史内容尚未检查。当前分支 LICENSE 未找到；未擅自决定许可。
- [ ] 对所有 refs/历史执行凭证与敏感内容扫描，检查删除/重命名文件、私有路径/作者信息、第三方版权；发现真凭证先吊销轮换，必要时协调历史清理。
- [ ] 审核全部 Actions 历史日志、artifact、PR/issue、release 与附件；移除不适合公开的内容。
- [ ] 核对隐藏集、真实参赛 token、私有数据与公开合成样例隔离；真实评测在独立受控环境。
- [ ] 审核所有 workflow 的 fork 触发、默认只读权限、不可信输入、第三方 action 固定版本、artifact allowlist；核对仓库保护及公开后规则。
- [ ] 选择许可并核对第三方数据/代码授权；公开并不自动等于开源授权。
- [ ] 审查通过后由具备权限者在 Settings > Danger Zone 更改可见性；重新核对 metadata。GitHub 标准 hosted runner 公开仓库计算免费，其他使用限制仍存在。当前操作接口不支持更改 visibility；未公开、未合并、未删除真实数据。

## 4. 后续优先级与门槛

P0 可用闭环：冻结版本化市场/参赛/评价协议，完成管理员 run/batch API、可重复的安装/启动/停止、状态/恢复/导出、资源上限和保留策略。明确独立世界公平策略，实际接入至少两个不同 Harness 做完整 30 模拟日评测，报告总墙钟与 AI 等待；不把撮合吞吐当作 1 小时目标认证。
P0 存储安全：独立 writer 百万 action、不同市场形态、并发读/写/封存的事务界限、硬中断/磁盘满/陈旧所有者/校验失败；有界组提交队列、公平排序、确认时延预算与反压；Windows 实机、迁移/回退、峰值磁盘/RSS。只在门槛通过后提升 V10。
P1 市场环境：异质背景参与者、基本面/流动性/波动状态、新闻可信度和延迟、信息真值隔离、冲击恢复；场景校准及策略漏洞/不可兑现报价测试。
P1 科学评价：同种子配对、重复试验、独立收益/风险/决策/资源指标、失败覆盖率、不确定性、隐藏 holdout、版本与证据可追溯；不默认合成单榜。
P2 技术研究：分块自适应策略、局部性批量查询、增量证据认证、Rust 热点原生加速、可选 DuckDB/Parquet 历史分析、LMDB 对照；按真实端到端负载决定引入，保持默认 SQLite/server-free，不强制 PG/MySQL/原生工具链。
P2 发布与运行：Windows/Linux 可移植分发、操作管理 API/OpenAPI、轻量前端后续对接、签名结果包及可重复运行清单。长期完整 30 日评测、复杂百万动作和多 run 容量通过才宣称对应目标。

本次无代码修改或新测试；未重跑 CI。已有测试通过数为各固定历史提交及依赖组合，不是最新 HEAD 的新认证。

## 5. 后续决策与实现（2026-12-02）

用户确认直接公开，不再要求完整安全审查作为前置条件；随后 GitHub metadata 核查为 public。上文安全审查记录保留为历史，不代表当前可见性，也不代表通过完整安全认证。研发重心仍是基础设施、存储算法、数据库工程；市场场景及排行榜暂不抢占主要资源。

本轮提交整数列精确候选长度选择（0ea35ac）、差分测试（260fd67）、独立 profiler（38d6ea8）、V10 全路径对照（6e8ae39）与跨平台 CI（1a1015b）。完整结果与局部原型口径见 [performance-baseline.md](performance-baseline.md)。上一轮 bit dispatch 全路径对照已通过，收益很小。下一步确认新候选全量 CI 和真实端到端收益；优先研究增量证据验证与长期封存成本、索引布局和读放大，而不是继续孤立微优化。V8 默认不变。

接管后跨平台整数列 CI `46744180646` 两端通过；100k V10 构建/恢复变化不超过 1.9%。整数列 tracemalloc 峰值下降 3.46x–7.87x，但未形成全路径显著提速。后续本机增量证据阶段新增外部 HMAC 锚点、V8 后缀同步及 V9/V10 增量封存：100k actions、16 轮下，锚定轮次 6.782 s，全量轮次 45.135 s；计入建锚与末尾完整审计后为 17.908 s，恢复状态匹配。本机最终全量检查为 416 passed、18 optional skips、1 warning。硬中断、密钥/令牌托管、历史 MMR 包含证明和生产兼容验证仍未完成；V8 继续作为权威路径。旧整数列接管细节见[本机交接报告](iteration-local-storage-validation-2026-12-02.md)，新阶段数据见[增量证据迭代报告](iteration-incremental-evidence-2026-12-02.md)。

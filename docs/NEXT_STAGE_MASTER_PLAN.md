# MarketWorld 总体开发计划

以 Windows 本地交付为首要目标，Linux 保留次要兼容覆盖。用户负责前端，后端提供运行时 OpenAPI 和稳定契约。日常项目状态见 [PROJECT_STATUS](PROJECT_STATUS.md)，历史测量见 [NEXT_STAGE_BASELINE](NEXT_STAGE_BASELINE.md)；本文件记录工作顺序与放行条件。

## 当前基线

- 集成分支：`work/next-stage-observatory`，接手代码 `f285b092044f1d77f4bf9e93ccaef5187f74856e`；[Windows / Ubuntu 质量 CI](https://github.com/111ignore6/marketworld/actions/runs/47851844597) 均通过。开发快照为干净的远端副本，非用户 D 盘工作区。
- `main`（接手时 `9b06e3f`）只登记有分支守卫的百万动作工作流，未迁入业务引擎。通过小分支和 PR 向集成分支提交；不重写历史、不修改 `main` 的业务代码。
- V8 是正确性参考；V10 是可信本地单场 Preview 运行时；V14/V16 是 locator 候选；Lab 是 V14 可选检查点布局，未晋级也未替换 Preview。
- [V14 原生 Windows 100k](https://github.com/111ignore6/marketworld/actions/runs/47784325089)：20 配置 × 2 次，40 对、80 份原始报告。Lab 20/20、Default 13/20 达到相对 V8 文件族缩减 80% 的筛选门槛；40 对 Lab 文件族均更小（平均 15.6%，中位 10.9%），尚无稳定吞吐或恢复优势。旧路径 100k 不与本次合并。

## 阶段与放行条件

| 阶段 | 交付 | 放行条件 |
|---|---|---|
| 0 接手审计 | 核对分支、CI、工作流，统一当前文档 | 文档 PR；不改变任何引擎或认证输入 |
| 1 Windows 百万动作 | 先跑单配置试点；通过再分批 20 配置并汇总 | 固定输入和代码、DELETE/FULL、核对正确性和独立恢复，保留每次原始结果 |
| 2 统计与决策 | 给 V10、V14 Default/Lab、V16 标注采用、特定用途、继续实验或淘汰 | 分组报告实际差值、波动与不确定性；V16 需独立匹配认证 |
| 3 存储接口 | 分离事务、证据、检查点、索引、恢复验证 | SQLite 仍为权威；性能热点及同输入 A/B 支持变更，保持 Python 参考和 Windows 构建 |
| 4 本地 Backend P0 | Run Registry、生命周期、队列、Worker、独立存储、产物/恢复/评估/审计 | Windows 单机多实验可创建、排队、启动、终止、查询和重启恢复；并发/幂等、失败隔离、运行时 OpenAPI |
| 5 Benchmark / SDK | 统一外部参赛协议；市场、信息、推理任务可用各自实现 | 固定种子、复现证据、多维评分、隐藏场景、防泄露，不强制单一综合排名 |
| 6 Windows 产品化 | 下载即用，程序与数据分离，无外部数据库依赖 | 启动/停止/恢复、备份、资源诊断、契约与文档；对外托管前另验 OS 隔离与硬资源门槛 |

## 当前执行：Windows Pilot

[GitHub Actions](https://github.com/111ignore6/marketworld/actions/workflows/v14-layout-million-certification.yml)：仅向 `work/next-stage-observatory` 发起一次 `pilot`，固定 `resting / long / zstd-5`、两次重复、100 万 durable actions、0 fills，SQLite DELETE/FULL。先核对现有运行记录，避免重复触发；未记录 Run ID 不算启动。用同一 V8 参考及已固定 100k 证据，不重写历史工件或放宽门槛。

验收核对原始/语义证据、独立恢复状态、哈希链、源文件字节、文件族体积、逐阶段及峰值 RSS、临时工作区、退出码；沿用 1 GB 资源门槛，以工作流原值原单位判定。失败保留证据并区分正确性、恢复、体积、资源、性能及基础设施；只对确认的基础设施问题按同一代码与配置重试。引擎变更使筛选证据过期时重建对应证据链。通过后再按 5 workloads × 2 ID × 2 codecs 分批运行，每配置两次；保留 Run ID、输入指纹和原始 JSON，再运行 `full-aggregate`。

## 比较规则

以同机器、同配置、同耐久策略的独立配对运行计数；报告均值、中位数、样本标准差、适用时的 CV、MAD、IQR、最小/最大值、分位数、配对差值和配对 bootstrap 区间。保留指标采样层级和异常值，不把两次重复或请求样本当作充分独立证据。覆盖文件族、吞吐、检查点、封存、独立恢复、峰值 RSS、工作区、group commit 延迟、CPU 和空间利用率。最终候选的额外配对以 8–10 组作设计起点，依据波动和最小有意义差异调整，而非为显著性无限加测。

每轮记录实际修改、SHA、测试、Windows/次要 Linux CI、原始和汇总证据、判定与下一项可验收目标。没有证据支持时不替换默认格式、不放宽正确性、不增加复杂基础设施。

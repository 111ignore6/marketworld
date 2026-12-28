# MarketWorld Stage12 Windows 开发者预览：外部启动器候选（未打包、未发布）

**用途：**在本地 Windows 上使用已经完成一次完整原生工程验收的绑定费用/经济世界后端，并允许自己的 Agent 通过 HTTP 接入。单场公开固定种子工程预览，不是盲测、正式排名、联网多人竞赛或任意干预模拟器；旧模拟器和旧版功能完全不改。Stage12 qualified host f6158007caf538964c08d5460d023205e730ce3a，完整 [B1 原生证据](https://github.com/111ignore6/marketworld/tree/evidence/bound-native-stage12-b1-actual-proof-v1/docs/research/bound-native-stage12-b1-actual-proof-v1)。本目录是**独立外部启动器和打包源码提案**，未运行新市场，也未在用户 Windows 上安装任何软件。必须先通过下述 Windows 原生仅安装验收，再交付正式 ZIP。

## 目标包与使用路径

```text
MarketWorld-Bound-Preview/
  StartPreview.cmd                # 默认手动 Agent 接入
  Doctor.cmd                      # 无市场、无 DB 的安装/源锁/依赖/B0 验证
  RunReference.cmd                # 可选，启动独立冻结的参考客户端 B
  runtime/python.exe              # exact CPython 3.12.10 x64 embeddable
  runtime/Lib/site-packages/      # exact 20 runtime wheels + host wheel
  participant-runtime/python.exe  # stdlib-only，不含 MarketWorld
  bundle/                         # exact retained StageA 38-member bundle
  retained-stage-a.zip            # exact original raw StageA ZIP
  assets/
    preview_session.py            # 外部 operator handoff/Doctor
    run_reference.py
    artifact_manifest.py          # exact frozen helper
    derive_private_inputs_v1.py   # exact frozen no-market B0 derivation
    safe-private-commitments.json # exact public safe hash map only
    bound_admission_sdk.py        # exact reference SDK, optional
  assembly-provenance.json
  package-manifest.json           # build-stage all-file hash map, root-approved
```

1. 解压到本地普通非 junction/symlink 路径，先执行 `Doctor.cmd`。它重新验证原始 StageA ZIP、全部 manifest、安装包原始文件、确切 B0 承诺与原生扩展导入；不创建交易 DB，不打开监听器。
2. 执行 `StartPreview.cmd`。它重新执行同一严谨 preflight，然后调用原有 host `run_bound_operator`。默认**不运行任何参赛策略**。启动后窗口只显示受保护的本地 `session.json` 文件路径，不显示 bearer。用户自己的 Agent 可以读取该文件并接入。
3. 如希望观察冻结的参考 B，另开窗口 `RunReference.cmd "C:\完整\受保护路径\session.json"`；该脚本使用独立 stdlib-only interpreter，核对 exact SDK SHA 后仅传环境变量，日志写在同一 owner-only 目录，非强制。自己的 Agent 则使用自己的策略。
4. 正常完成/捕获失败后删除 bearer 文件，保留 owner-only `preview-status.json` 和操作员本地证据。硬杀可能留下已失效旧文件；新场次使用新目录和新凭证。该本地 preview 的成功仅表示 host 完成，**不冒充此前外部 B1 验收证据**；正式外部验证必须另行预先承诺并运行独立 verifier。

每次启动创建新 `%LOCALAPPDATA%/MarketWorld-bound-preview-<随机目录>`，对自己的 SID 和 LocalSystem 设置显式受保护 ACL，并实际检查 owner、访问规则及无继承。凭证只在该目录内写入，原子替换，其他用户未获授权；**同 Windows 用户运行的 Agent / 管理员能够接触环境和私有文件，这不是恶意代码沙箱**。只接受 HTTP 127.0.0.1 随机端口；不开放 LAN/public、远程凭证、通配 CORS。无需接触或修改用户机器直到用户选择自行运行已验证包。

## Agent 接入契约

`session.json` schema `marketworld-bound-preview-local-session-v1` 的 environment 中含五个键，仅在参赛进程内读取，不要打印或复制 bearer 到公开聊天/日志：

- MW_PRODUCT_URL
- MW_PRODUCT_ENTRANT_TOKEN
- MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT
- MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT
- MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256

以实际 `GET /contract` 为准，核对三个外部身份摘要，再读取公共 `GET /history`（120 历史日）。历史准备完再 `POST /ready`（Bearer + X-MarketWorld-Bound-Fee:v2、X-MarketWorld-Transport-Commitment:对应承诺、X-MarketWorld-Terminal-Ack:v1、X-MarketWorld-Admission:对应承诺、X-MarketWorld-Contract-Core:对应承诺）。注意 readiness capability 的 v1 不等于终端 receipt digest v2。现有 exact host 为 720 市场更新/180 决策；历史完成后 readiness 等待 180 秒，实际每决策 2 秒；完整终端 replay 期间 readiness 候候，不占用实际 5 秒 ACK；总 host wall budget 1200 秒。不是适合每轮现场慢速 LLM 推理的长窗口模式。

- 公共 `GET /market-feed?after=<cursor>`、`GET /market-depth?after=<cursor>`，以返回聚合深度与老 FIFO head 区分；公共 route 不带 bearer。
- 私有 Bearer `GET /window`；校验外层 admission receipt、观测 round/revision、实际已结算账户和 fee state/carry。若 `has_more`，根据同一 snapshot_id、round、observed_revision、sequence、trade_index 继续 `GET /private-fills?...`，直到同轮全部页已送达，不能跨轮跳页。
- 私有 `POST /decision` 必须用实际 round/revision 与 typed actions（空 actions 是明确 hold）。收到202是已接收，不是成交；exact retry 不重复执行；非预期错误应停止而非重生成策略。持久 HTTP、有限退避和明确 timeout，避免 Windows connection churn。
- 终局 Bearer `GET /terminal`，处理真实 preparation status，不把 204/409 当成功；核验完整终局 receipt digest 后在实际 ACK 窗口 `POST /terminal-ack?completed_rounds=180&terminal_sha256=<digest>`。真实终局现金/未平仓/假想退出区别。结束后不读取失效 bearer。
- 最简单可靠方法：**复用 exact SDK 的 BoundAdmissionSDK 类，替换自己的决策函数即可**。参考 B 的 choose 函数仅是可选策略，不是接入要求。SDK 源为 archive6257d9c2da6f736d30f68efd69b636af655830df `docs/research/bound-admission-participant-sdk-terminal-ready-v1/bound_admission_sdk.py.txt` SHA58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5。

示例结构（用户自己实现 choose_actions，避免在2秒窗口做长工具调用；不自动执行此示例）：
```python
import json, os, runpy
from pathlib import Path

session = json.loads(Path(OWNER_SESSION_PATH).read_bytes())
os.environ.update(session["environment"])  # never print
ns = runpy.run_path(SDK_PATH, run_name="_local_agent_sdk")
with ns["BoundAdmissionSDK"].from_env(logger=lambda *a, **k: None) as sdk:
    sdk.open()
    for _ in range(180):
        verified = sdk.next_window()
        actions = choose_actions(verified["window"])  # user's policy
        sdk.submit(actions, "local-agent-decision")
    sdk.finish()
```
此示例使用同 owner 的本地可信进程，不是通用 remote-agent admission。原始用户前端应调用后端 API，不应读取 operator 私有文件。

## 下载即用候选及严格验收

[Python 官方 3.12.10 release](https://www.python.org/downloads/release/python-31210/) 提供 Windows embeddable x64；[官方文档](https://docs.python.org/3.12/using/windows.html#the-embeddable-package) 特别说明 embedded distribution 的 pip 管理方式不受常规支持，应由应用安装器部署依赖。因此 **不运行内嵌 pip、不动态解析依赖**。本候选在独立构建机器上获取官方 3.12.10 x64 embed archive（需验官方签名/独立 SHA256，并将实际原始 ZIP SHA 固定进 release precommit；尚未获取/安装）。保留官方解释器和 stdlib 原始字节，只替换显式 `python312._pth`：operator 路径 python312.zip、.、Lib/site-packages，无 import site；participant 只含 python312.zip 和 .。独立复制原始 embed 二进制，而不是移动不可移植 venv。

实际只读 StageA ZIP SHA+CRC/member/manifest 重新校验：38 members；现有全部 21 wheels 没有 .data relocation、.pth 或跨 wheel Windows casefold 文件冲突，929 个 wheel 文件。已编写窄受控 extractor：只接受这一原始 artifact 及独立批准 interpreter ZIP SHA；CRC、文件/祖先/大小/路径/特殊成员约束，拒绝不支持的 wheel layout，不创建 .pyc。十个合成危险路径/casefold/祖先/symlink 样本被拒绝；源码 AST 检查通过。原生嵌入式运行尚未执行，不能视为可交付 ZIP。

```text
python -I -B assemble_embedded.py --stage-a-zip <original StageA retained ZIP> --python-embed-zip <verified official ZIP> --expected-python-embed-sha256 <externally approved SHA256> --output <fresh package directory>
```

构建随后复制这些确切资产（不能用改行尾 checkout；使用 raw Git source/ZIP extraction）：

| Asset | exact raw SHA256 / source |
|---|---|
| StageA retained ZIP | 28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d artifact18076524963 |
| source lock | 2f043d87fb23cd1c96840be30f6b6e3811b4d92b29b88d9b570e89266d949eaa |
| artifact_manifest.py | 967d14a73406e5cf41f051332ed7a18f64fae13672e18f14c3cb32a01376dea2, e4bdcaf6161d8e45255c2720f45f3274ec00bf9f docs/research/bound-native-qualification-v1 |
| derive_private_inputs_v1.py | 72a4f082059989a3ad5fb484fb7e29e8b24ab8efcda22e3929358c5b65d2fa97 same exact ref/path |
| safe-private-commitments.json | c698f5a0c165ce319f0b0618aa93ed41554954d322a8d2809c780e7fa2f478be exact archive4546f9f37266f6d9e5cedb3e848dc5131f78f86e docs/research/bound-native-stage12-b0-proof-v1 |
| reference SDK | SHA58bf7c... exact separate ref above |
| preview_session.py, run_reference.py, CMD and assembler | this external source candidate raw commitments |

**下一步仅安装原生验收，不开市场：** root review exact interpreter bytes and assembly artifact; fresh Windows CI package construction + fresh extraction different location (including path spaces), assert no reliance on system Python (invoke exact interpreter absolute paths), external all-file package-manifest checksum/CRC and host source/20 runtime wheel lock. Execute actual `Doctor.cmd`; host isolated flags exact, 297 package files/21 metadata inventory, actual native extensions (httptools parser pair, pydantic_core, yaml, watchfiles, websockets, zstandard.backend_c), B0 safe map identical. Verify participant Python no MarketWorld, no ambient distribution & exact SDK AST/hash, owner session DACL; test no DB/market/socket from Doctor, no credential written. No arbitrary user file changes. Preserve any failures and do not run a market before install-only gate and root approval. Separate optional actual future preview qualification with exact SDK and separately precommitted external diagnostic verifier can validate Start/RunReference usability and expose missing safe aggregate evidence; no new seed/outcome reroll.

Fallback if embed qualification fails: require **official full Windows CPython 3.12.10 x64** on user's local machine (same target exact). Use already qualified offline installation into fresh `venv --copies --without-pip` and host/20 wheel package artifacts; no dynamic network runtime resolution. Use `runtime\Scripts\python.exe -I -B assets\preview_session.py ...` (same CLI/paths) and a separate no-pip participant venv, not embedded CMD paths. This is a legitimate explicit prerequisite, **not download-and-use**. Do not ship a venv copied from CI: absolute pyvenv.cfg/base installation makes it non-portable. Current Python exact historic target is for offline research reproducibility; don't treat old interpreter as Internet-facing secure production platform.

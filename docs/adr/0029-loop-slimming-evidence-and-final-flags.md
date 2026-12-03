---
status: accepted
---

# loop 瘦身：严格举证判据与终态 flag 表

> 本 ADR 是 #151 瘦身 effort 的 S0 总纲，依据 #158 定稿；各片的实现规格、测试删改与
> 快照 diff 在实施票里，flag 终态以本 ADR 为准。旧 ADR 的手术清单见决定 7。
>
> 注记（ADR-0031，2026-12-03）：决定 5 的 S4 行「loop 永不 kill 会话」被**部分推翻**
> ——带 `--launch` 且同名 live 终端同时满足四闸（live、`loop=1` 标签、`status.app`
> 非空、状态 idle/done）时，loop 关闭旧终端、确认 finished 后同名重建（失败报
> `replace_failed`）。其余路径仍永不 kill；仅为换 cwd 仍走手动关 tab。本 ADR 原裁定
> 与 accepted 状态保留。

## 背景

ADR-0027 把 loop 收窄为纯传话工具（交回结果、呈报拍板、回传原话），但 CLI 与一轮
管线里仍留着一批没有生产调用方的旋钮和机制：18 个 flag、双产物通知（`notify.json`）、
代理诊断外壳、强制重建、`--expect-proc` 身份旁证、三态空间解析。它们的共同特征是：
测试在为测试而用，历史 ADR 在为历史作证，却没有一个真实调用方在生产配置里传参。
每留一个，就要多养一套校验、错误分支、快照与文档，loop 的主体因此比它的职责更重。

本 ADR 只定判据、底线、前提与终态；每片删改什么、测试怎么迁、快照 diff 几何，随
实施片（S1–S5、S7；编号沿用 #158，S6 不在本批）走。终态表是后续各片的唯一仲裁依据。

## 决定

（#151/#158 裁定，2026-11-30；S0 docs-only，不改代码、测试与面向调用方的文档。）

1. **严格举证判据**：一个 flag 或机制要留下，必须出示**生产调用方真在用**的证据——
   真实配置或真实放行命令里出现它，并能指出用它的场景。只有测试在用不算；历史 ADR
   提到它不算；「以后可能有人用」不算。举证责任在主张保留的一方，拿不出证据即默认
   删除。这不是一次性清洗，而是本轮每一片的裁决口径。本判据作用于**已有** flag／
   机制的保留，不适用于 #158 已明确裁定的终态形态：`--prestep` 是既有重置／切模型
   前置的合并形态、`--prompt-text` 是既有提示词通道的第二入口（见决定 3），二者不是
   待举证的既有机制，也不扩张职责边界。

2. **底线不可删**：瘦身不得触碰 ADR-0027 的三职责与安全契约。
   - 三职责：交回结果、呈报拍板、回传原话（GLOSSARY「传话助手」）。
   - 安全契约：放行唯一 id；一放行一轮（台账存在即不再重发）；blocked／弹框不吞、
     必须呈报；密钥不落盘；原文照发（逐字发送，不 `--force`、不替对方作答）。
   这些是 loop 的存在理由，不因减重而改写或降格。

3. **前提**：多 Bot × 多 agent，herdr 恒定不变，不因瘦身新增机制。
   - 机制必须跨调用方实例与 agent kind 站得住，不为单实例特化。
   - `hc`／`herdr-app` 是唯一后端，不为假想的第二后端加抽象。
   - 瘦身只做删除与合并，不引入新能力。`--prestep` 是既有「重置→切模型」前置的
     合并形态，`--prompt-text` 是既有提示词通道的第二种入口（S3 纯增量）；二者都
     不扩张 loop 的职责边界。

4. **终态 9 flag 表**：

| # | flag | 职责 | 终态形态 |
|---|---|---|---|
| 1 | `--target` | 目标会话地址 | 必填；推荐传会话名字面量（ADR-0025），名解析到 live 终端 |
| 2 | `--release-id` | 放行 id | 必填；一轮一 id，台账／结果／回读件路径的键 |
| 3 | `--prompt-file` | 已放行提示词文件 | 与 `--prompt-text` 二选一；原文照发 |
| 4 | `--prompt-text` | 内联提示词 | 与 `--prompt-file` 二选一（S3 新增）；落盘与 sha 同文件口径 |
| 5 | `--launch` | 创建／复活前置的 shell 启动命令 | 与 `--cwd` 成对必填；字面透传 |
| 6 | `--cwd` | 创建命名会话的工作目录 | 与 `--launch` 成对必填 |
| 7 | `--display-name` | 显示名 | 新鲜路径必传、复用轮可选（ADR-0010／0015） |
| 8 | `--space` | 领养落点空间 | 必传；终态只认名／id 两态（S5 收窄） |
| 9 | `--prestep` | 前置命令（可重复） | 按序逐条发送、每条等落定；取代 `--reset`／`--target-model`（S3） |

5. **被删项与去向**：

| 片 | 被删／变更 | 处置 | 去向 |
|---|---|---|---|
| S1 | `--wall-clock`、`--check-in`、`--settle-seconds`、`--settle-checks` | 删 | 改常量（墙钟 3600 上限必留、check-in 180、settle 10s×2）；测试只靠 `Deps` 时钟注入 |
| S1 | `--adopt-timeout`、`--adopt-poll` | 删 | 用现有常量 |
| S1 | `--loop-dir` | 删 | 读 `deps.env["TMPDIR"]`，回落 `gettempdir()`，再拼 `/loop` |
| S1 | `Timing` 类、`Request.loop_dir`、台账 `params` 段整段 | 删 | 各值改常量／推导；`params` 键为 `wall_clock`／`check_in`／`settle_seconds`／`settle_checks`／`lines`，整段删除；`loop_dir` 本就不入账 |
| S2 | `notify.json`、`notify_record_error` | 删 | POST 正文由 `result.json` 派生；读取契约收成单文件 |
| S2 | 五态代理来源枚举、直连兜底、`webhook_error_detail` 整块 | 删 | 代理决议缩为 env→系统代理→bypass；保 3 次重试（0.5s／1s 退避、4xx 不重试）；`webhook_error` 单字符串 |
| S2 | result 的 `webhook` 三态键 | 删 | 仅失败时出现 `webhook_error`（缺席＝正常） |
| S3 | `--reset`、`--target-model` | 删 | 并入新增 `--prestep`（见下一行）：`--prestep "/new"`、`--prestep "/model <名字>"` |
| S3 | （新增）`--prestep` | 增 | 合并 `--reset`／`--target-model`；可重复、按序、字面透传 |
| S3 | 「一轮至多发送成功三次」 | 改 | 每条前置与主任务各发送成功恰一次；所有前置共用一个 3600s 墙钟 |
| S3 | （新增）`--prompt-text` | 增 | 与 `--prompt-file` 二选一；纯增量 |
| S4 | `--rebuild`、`--expect-proc`、`identity_mismatch` | 删 | loop 永不 kill 会话（**部分推翻见 ADR-0031：带 `--launch` 且同名 idle/done 时关旧重建**）；身份改认 `loop=1` 标签＋`status.app` 非空；分流五路变四路（ADR-0031 再增 replace 成五路）；`identity_mismatch` 随 `--expect-proc` 退场，删后该 kind 无生产者 |
| S4 | `loop-agent` 标签、`rebuild_busy`／`rebuild_misuse` | 删 | 无替代；换 kind／cwd 由人手动关 tab（ADR-0031 起换程序可在复用轮带 `--launch` 自动替换；仅换 cwd 仍手动） |
| S5 | `--space` 路径态 | 删 | 只认名／id 两态；零匹配报错，不新增 error kind |
| S5 | 建空间、赠送 shell 清理、`gift_cleanup_warning`、`space_restore_warning`、`space_target_warning` | 删 | 新机器先手动建一次目标空间；保留 pane 落地硬闸、选中复核、还原竞态护栏；落地复核告警与 `space_restore_warning` 同批退场 |

18 → 9 的账：

| 阶段 | 变化 | flag 数（片后） |
|---|---|---|
| 基线 main `e0082ec` | — | 18 |
| S1 | −7 | 11 |
| S2 | ±0 | 11 |
| S3 | −2（`--reset`／`--target-model`）、+2（`--prestep`／`--prompt-text`） | 11 |
| S4 | −2 | 9 |
| S5 | ±0（`--space` 行为收窄） | 9 |
| S7 | ±0（文档对账） | 9 |

6. **变更纪律**：
   - 直接改，不留弃用期、不留别名（先例 #143、#150 的 `feat!`）。
   - 提交前缀：切片一律 `feat(loop)!:`；S0 用 `docs(loop):`；S7 用
     `refactor(loop):`／`docs(loop):`。
   - 旧 flag 硬切：新版收到被删 flag 接受 argparse 原生报错（rc 2、stderr 文本、
     无 JSON），不包装；S1／S3／S4 各加一条钉住测试——旧 flag → rc 2、零发送、
     不开台账、不消耗放行 id。
   - 调用方配置同批改，但只挂**部署门**、不挂合并门（仓库合并不依赖私有配置）。
   - 中间态可运行、可快照；每片自带 GLOSSARY／SKILL／REFERENCE／README 同步
     （ADR-0021 的护栏按 #158 改写后的验收门执行）。

7. **旧 ADR 手术**：留一篇「有效」ADR 描述已不存在的模块，比没有 ADR 更误导未来
   读者（ADR-0027 决定 8 原则）。本轮在 S0 一次做完；带「补」的行是写作时逐份
   对账补入的票面清单外缺漏：

| ADR | 手术 | 要点 |
|---|---|---|
| 0006 | superseded by ADR-0029 | `--target-model` 由 `--prestep` 取代；字面透传／零映射、只等落定、reset 纪律与 agent 对照表仍有效 |
| 0014 | superseded by ADR-0029 | `notify.json`／双产物退役；一次序列化、唤醒优先、早期 error 安全仍有效 |
| 0003 | 注记 | 代理解析顺序不变；五态 `source`、直连兜底、`webhook_error_detail` 退场 |
| 0004 | 注记 | 机械闸不变；`--reset` 改由 `--prestep` 首词判定 |
| 0007 | 注记 | `--expect-proc` 与强制重建退场 |
| 0009 | 注记 | 强制重建、`--expect-proc`、`loop-agent` 标签退场；分流五路变四路 |
| 0010 | 补·注记 | `--space` 路径态随 S5 退场；显示名决定不变 |
| 0011 | 注记 | `--space` 收窄为名／id 两态；建空间、赠送 shell、还原告警退场 |
| 0015 | 注记 | 换 kind 不再靠 `--rebuild`；新任务推荐改 `--prestep` |
| 0016 | 补·注记 | 通知记录写失败测试随 `notify.json` 退场 |
| 0017 | 补·注记 | 正文引用的 `--reset`／`--expect-proc` 已退役 |
| 0018 | 补·注记 | 引用的 `--adopt-timeout`／`--adopt-poll`、三态空间、`notify.json` 退场 |
| 0020 | 注记 | flag 数 20→9、`Timing` 删、前置改按序循环、新增 `prompt-text`、`notify_path` 删 |
| 0021 | 补·注记 | 纯重构批的「外部契约零 diff」不适用于本批；`--space` 实施票收窄 |
| 0022 | 注记 | 台账 `params` 段删除；通知记录写失败键随 S2 退场 |
| 0024 | 补·注记 | `notify_record_error` 随 S2 退场；`io_failed` 兜底不变 |
| 0027 | 注记 | 决定 4／5 的投递细节随 `notify.json` 退役；补记 `--prompt-text` 入口 |

## Considered Options

- **逐 flag 投票、保留「可能有用」的**：否——没有统一判据，测试与历史 ADR 会不断
  为死机制续命。
- **保留弃用期／别名**：否——部署副本整目录同步，弃用期只延长两种形态的维护成本；
  #143、#150 已用硬切先例。
- **只删 flag、不动机制**：否——flag 背后是 `Timing`、`notify.json`、三态空间、
  强制重建整套机制，只删参数会留下死代码与说谎的 ADR。
- **以测试覆盖为举证**：否——测试跟着实现走；只有测试在用，恰恰说明没有生产调用方。
- **瘦身顺手加新能力**：否——混淆减重与演进；无举证的新机制不得搭车。

## Consequences

- 终态 9 个 flag；机制退役清单见决定 5 与决定 7。S7 已在本 ADR 末尾补终态行数实测。
- 本 ADR 是终态仲裁表；`GLOSSARY.md` 的「一轮」「放行」「前置命令」词条已随各片
  改写为终态（每条前置与主任务各发送成功恰一次、`--prestep` 一并授权前置＋主任务）。
- 旧 ADR 状态与正文一致：superseded 的点名取代者，加注记的写清退场与仍有效部分。
- 调用方：S3／S4／S5 有配置动作（部署门），S1／S2 无动作；`--prompt-text` 不采用也
  不受影响。
- 中间态可运行、可快照；每片自带文档同步，main 在任何中间态面向调用方的文档都不说谎。
- 隐私：本 ADR 与相关实施记录遵守公开仓库红线，只用仓库相对路径与占位符。

## 终态行数实测（S7）

以 main `e0082ec` 为基线、最终集成分支 tip 实测（含审查修复；`git show <rev>:<path> |
wc -l`；tests 为 `tests/` 下全部 `.py` 逐文件求和；flag 数按 `parse_args` 里
`add_argument("--…")` 计）：
`dispatch.py` 779→585（−194，−24.9%）、`pipeline.py` 1614→1508（−106，−6.6%）、
`herdr.py` 672→550（−122，−18.2%）、`tests/*.py` 9637→8685（−952，−9.9%），
flag 18→9（−50%）；三个脚本合计 3065→2643（−422，−13.8%）。结论：**主体确实更小**，
但净减集中在被删 flag 背后的校验、错误分支与测试基建；剩余主体是 ADR-0027 三职责与
安全契约、以及 ADR-0016／0018 留下的 `Deps` 测试缝（S7 对账只删掉不再被替换的
`now`），继续压缩只会动底线，故瘦身到此为止。

---
status: accepted
---

# 会话起始 skill 必须重置目标会话

> 注记（ADR-0029）：本 ADR 的机械闸口径不变（行首会话起始 skill＋`turn > 0`＋未
> 重置拒发，`turn == 0` 豁免）。`--reset` 旗标由可重复的 `--prestep` 取代（S3），
> 闸改认「前置首词精确等于 `/clear`／`/new`／`/compact`」（带参数也算、区分大小写）；
> 新鲜会话对每条重置命中都跳过，`reset_skipped` 只记被跳过的。重置命令本身由调用方
> 经 `--prestep` 字面传入。

> 补记（ADR-0017，#61）：本 ADR 的机械闸（行首会话起始 skill＋turn>0＋none 拒发）不变；其前新增静态预检 `split_required`——命中触发器且提示词超体积或多行时先拒发（命令行必须单独单行一轮），先于 `reset_required`，口径与证据见 ADR-0017。

> 补记（ADR-0015，#62）：本 ADR 的机械闸（行首会话起始 skill＋turn>0＋none 拒发）不变；「新任务首轮推荐重置（不限起始 skill）」属建议层延伸纪律，不新增机械拒发，见 ADR-0015 决定 7。

## 背景

loop 的调用方（Grok Bot 等）把放行提示词发进 herdr 执行者会话。执行者跑的是
/ask-matt 工作流的 skill：wayfinder 的连续性在地图 issue 里（地图每会话加载一次），
grill-with-docs 的产出在 GLOSSARY/ADR 里，implement 按票自包含（ask-matt 明文
「/clearing context between each one」），implement-spec 每票全新 implementer
subagent，prototype 经 handoff 文件在全新会话里开场。这些 skill 的连续性都在工件里，
不在聊天里；带着旧上下文接着调，只会把上一票的余温混进这一票，还加速撑爆 smart zone。

此前 SKILL.md 只有一条护栏「先放行，后调用」，--reset 完全可选，调用方可以在
半截会话里继续调 wayfinder/implement，没有提醒也没有拦截。

## 决定

会话起始 skill 需要新鲜会话，或已按放行执行重置前置。当前清单与前缀见下文 #184 与 #190 补记。最初实施分两层：

1. **文字纪律**（SKILL.md「会话起始 skill」节＋护栏第二条＋「每轮循环」Step 1）：目标已有轮次（`turn > 0`）时，调用必须带 `--reset new/clear/compact` 先清目标执行者会话（Step 1 讨放行时一并确认，不先空跑撞拒发再回来二轮请示）；`turn == 0` 的全新空会话免 `--reset`；调用独占一行（行首斜杠命令）；点名 /ask-matt 为工作流出处，默认调用方已装 Matt 全套 skill。SKILL.md 同时写明已核实的 agent 命令对照（`agy`/`pi` 认 `/new`＋`/compact`、`claude` 认 `/clear`＋`/compact`、`codex` 三者都认、`grok` `/new`≡`/clear`）。
2. **机械预检**（dispatch.py）：放在 `hc get`＋身份预检之后、写台账与任何发送之前。提示词文件**行首**命中清单中的斜杠命令（允许行前空白；命令后须非词字符且非连字符；implement-spec 优先报长名）且 `--reset=none` 时：
   - 若 `hc get` 的 `turn` 为精确整数 `0`（全新空会话，无历史上下文可污染），**直接豁免放行**，省去无效重置与来回请示；
   - 若 `turn > 0` 或缺失，拒发：`error(kind=reset_required)`，退出码 2，message 带 skill 名、行号与当前 `turn` 值。放行 id 不消耗，补 `--reset` 同 id 可重试；台账已存在时 `duplicate_release` 优先，`not_idle`/`identity_mismatch` 先于 `reset_required`。

边界：`new`/`clear`/`compact` 都算重置，唯一拒发值是 `none`。中途 skill
（to-spec/to-tickets/tdd/code-review/retro 等）、回答提问的普通回复、行文中提及
都不触发——清完以 /grill-with-docs 开场后，grill→to-spec→to-tickets 保持一个
不间断窗口（ask-matt 的 Context hygiene）。调用方自己的会话不清；不强制开新标签页，
同一 target 重置即可。

## Considered Options

- **只写文字纪律，不加代码检查**：符合「程序只给工具定义、流程由提示词驱动」与
  最小形态，但调用方 LLM 可能滑掉纪律，无兜底。被否：用户要 a+b 结合，文字提醒＋
  机械拒发两层咬合。
- **compact 不算清空**（只认 new/clear）：compact 留摘要种子，不是彻底的空会话。
  被否：用户裁定纪律管「重置过」、不管彻底不彻底；smart zone 场景下 compact 是
  现实选项，留摘要可接受。
- **全文匹配斜杠命令**：任何位置出现 /skill 都触发，宁误杀不漏放。被否：讨论
  工作流的普通回复（「答完再跑 /implement」）、引用 ask-matt 原文的提示词都会被
  误拒；行首匹配＋「调用独占一行」的文字约定覆盖真实用法，缺口由纪律补。
- **强制开新标签页/新 target**：更彻底，但 target 地址管理、关旧标签、身份预检
  全变复杂，收益与 --reset 相同（都是空上下文）。被否：复用现有 --reset 机制。
- **清单更宽**（加 to-spec/to-tickets/prototype/research 等所有阶段 skill）：
  与 ask-matt 的 Context hygiene 冲突——grill→spec→tickets 须一个不间断窗口，
  中途清会话反而丢思考。被否：当时把 prototype 的 handoff 流程也纳入机械检查；#184 后保留 handoff 用法，移出闸清单。

## Consequences

- 调用方调会话起始 skill 时永远从工件（票/地图/文档/handoff）重新定向，上下文干净；
  放行提示词里的调用要写行首，行中提及不触发。
- dispatch 多一个预检拒发点（reset_required，退出码 2，有 JSON 与 result.json）；
  拒发在台账之前，放行 id 不消耗，重试无需重新放行。
- 机械检查只兜行首这一层：调用方把调用写在行中且不带 --reset 仍会漏过——那已先
  违反文字纪律，属调用方责任，脚本不再加复杂豁免逻辑（代码块/引用检测）。
- 清单是常量（SESSION_START_SKILLS），Matt 工作流演化时改清单＋测试即可；
  退出码 2 从「只有 argparse」扩为「参数类错误（含 reset_required）」，
  REFERENCE 的 error 契约已同步。

## 修订补记（2026-11-23）

实跑暴露一条摩擦：新开 `agy` 会话（`turn == 0`，刚就绪无任何历史对话）首条发送 `/wayfinder` 且 `--reset=none` 时被 `reset_required` 拦下，调用方停下来二轮请示用户选 `/new`/`/clear`/`/compact`，选择 `/new` 后又白等 ~26 秒重置前置；且 SKILL.md 仅写了 `claude/grok` 示例、未写 `agy` 认 `/new`。本次校准：
1. `reset_required` 预检移至 `hc get`＋身份检查之后（仍在写台账前），`turn == 0`（精确整数 `0`）自动豁免放行，`turn > 0` 或缺失才拒发且 message 带 `turn` 值（否决了「`turn > 0` 也按 agent 自动清」的 `auto` 方案——旧上下文清空仍须用户授权）；
2. SKILL.md 补充「`turn > 0` 复用旧会话在 Step 1 讨放行时一并带出推荐 `--reset`」并核实补全各 agent 命令对照（顺带修正先前对 `claude` 认 `/new` 的误写）。

## 修订补记（2026-11-27）

`SESSION_START_SKILLS` 常量已删（#133 R4）：它只被测试引用，生产判定的唯一出处是
`turn.py` 的 `SESSION_START_RE` 行首触发器。测试改为自带一份
外部真值清单，改漏一处即红。当时会话起始 skill 的口径与 `reset_required`
预检行为都没有变化。

## 修订补记（2026-12-03）

确认两条调用方纪律，机械闸判据与代码零改动：

1. **无豁免**：用户明确要求「复用当前会话、不清会话」时，会话起始 skill 在
   `turn > 0` 仍必须带重置前置，闸没有豁免旗标、也不认口头豁免（见 2026-11-23 修订「旧上下文清空仍须用户授权」；
   不新增「用户批准即免重置」分支，Consequences「脚本不再加复杂豁免逻辑」维持）。
   想留上下文的既有出口是 `/compact`（算重置、留摘要可接受，见 Considered Options）。
   讨放行时调用方必须把具体重置命令亮给用户确认（agy/pi 用 `/new`、claude 用
   `/clear`），不能只写「不清会话」；用户拒绝一切重置命令时本轮停下呈报，
   不静默加重置、不绕闸。
2. **中途 skill 禁带重置前置**：`/to-spec`、`/to-tickets` 等中途 skill 不在触发
   清单，调用方发它们时不清会话、不要加 `/clear`、`/new` 等重置前置——复用路径上
   重置前置会照发（只有新鲜会话才跳过），误加即真清，掐断 grill→spec→tickets 的
   不间断窗口（Considered Options「清单更宽」被否时保的就是这个窗口）；新任务首轮
   的重置推荐（ADR-0015 决定 7，建议层）不适用于中途 skill。

落点：SKILL.md「会话起始 skill」无豁免条目＋「中途不触发」条目、Step 1 与「命名与
任务边界」新任务条目同步；REFERENCE.md reset_required 表行与纪律节同步。

## 修订补记（2026-12-03，#184）

`wayfinder`、`grill-with-docs`、`implement`、`implement-spec` 共用两道闸。调用方按目标选前缀（Claude 用 `/`，Codex CLI 用 `$`），脚本按原文发送。任一行行首可有空格/tab，前缀须紧贴名字。斜杠沿用原边界（`/wayfinder#7` 命中），美元只接受名字后行尾或空格/tab（`$implement-spec 182` 命中，`$wayfinder#7`、`$implement.sh` 不命中）。两个前缀均区分大小写。

`prototype` 移出重置闸与单行闸，旧会话写 handoff、新会话读取的用法保留。调用其余清单内的 skill 须有新鲜会话，或已按放行执行重置前置。Codex 当时推荐 `/new`（#201 改为推荐 `/clear`，见 ADR-0029 补记），也认 `/clear`、`/compact`；`/compact` 留摘要仍合规。单行闸的优先级与 700 码元上限见 [ADR-0017](0017-split-required-single-line.md)。

## 修订补记（2026-12-10，#188）

用户裁定：`to-spec`／`to-tickets` 之前不许压缩、不许清空。grill→spec→tickets
必须共用一个不间断窗口（`to-spec` 以当前对话为输入，`to-tickets` 再从 spec 与
对话拆票）；ask-matt 的「Context hygiene」原文也要求到 `/to-tickets` 后才清理。

新增静态闸 `reset_forbidden`：提示词行首命中 `to-spec`／`to-tickets`（`/`、`$`
双前缀，词法边界与会话起始 skill 相同）且任一 `--prestep` 首词精确等于
`/compact`、`/clear`、`/new`（区分大小写、含带参）时，在 `duplicate_release`
之后、`split_required` 之前拒发（退出码 2、有 JSON、零 herdr 调用、零发送、
放行 id 不消耗）；带 `--launch` 的新建/复活/替换轮同样拒发，不设豁免（给全新
会话发 `to-spec` 本身没有 grill 上下文，属误用）。hints 只有一条：去掉重置前置
后用同一放行 id 重试。

本条不改变会话起始 skill 的口径：`/compact` 在那里仍是合规重置（留摘要可接受），
只是在 `to-spec`／`to-tickets` 的延续窗口内一并禁止。ask-matt 的 smart-zone
「可 `/compact` 后继续」与本工作流冲突，以本工作流为准；窗口将满时停下呈报用户，
由用户决定收窄范围重开 grill 或换新会话补齐上下文。用户口头「就压缩一下」不构成
例外。

纪律层与机械闸刻意不对称：闸只窄认 `to-spec`／`to-tickets`，纪律层覆盖
`tdd`、`code-review`、`retro` 等其他中途 skill——它们同样不得带重置前置或先清
会话，但不在静态闸清单内（正文/普通讨论误伤面大，识别责任在调用方）。

残留边界如实声明：先单独发一轮 `/compact`、再发一轮不带前置的 `to-spec`，静态闸
看不到「上一轮压缩过」，拦不住；提示词正文里内嵌的重置命令行也不扫。不为此引入
跨轮状态或正文扫描（turn 计数不会因 compact 可靠归零，herdr 也没有压缩标记）。

## 修订补记（2026-12-10，#190）

pi 调 skill 的语法与 Claude、Codex 都不同：Claude 用 `/名字`，Codex CLI 用
`$名字`，pi 用 `/skill:名字`。此前触发器只认前两种，`/skill:implement-spec`、
`/skill:to-spec` 等在三道静态闸（`reset_required`、`split_required`、
`reset_forbidden`）里全部静默跳过，pi 等于没有重置纪律兜底。补记如下：

1. **第三种前缀并入同一词法边界**：`/skill:名字` 与 `/名字`、`$名字` 并列，同时
   作用于会话起始 skill 与中途 skill 两份清单，判据、闸序与错误种类都不变。
2. **精确匹配边界**：pi 的 `/skill:` 调用要求名字后紧跟空格或行尾，与 `$` 同形
   （`/skill:to-spec.md`、`/skill:wayfinder#7`、`/skill:implement-spec-x`、
   `/skills:to-spec` 均不命中）。理由是与 pi 源码 `_expandSkillCommand` 的行为
   逐字对齐：整体先 trim，再从 `/skill:` 后切到第一个空格，与已装 skill 名做
   精确相等比对；不匹配就原样透传给模型（不报错）。因此名字里混入 `#`、`.`、
   多余后缀或换行都不构成调用。斜杠式仍沿用旧边界（Claude 真把 `wayfinder#7`
   当调用），不把 `/` 收窄，也不加宽成「任何 `/` 开头的词都算」。
3. **前缀字段返回完整字面量**：`SkillTrigger.prefix` 返回 `/`、`$` 或 `/skill:`，
   而非首字符。这样既有按前缀分支的文案自动分流：`split_required` 的
   「Claude Code 折叠」说明只对 `/` 生效，`/skill:` 与 `$` 一样不加解释；
   `reset_required` 的 hints 走既有通用文案。
4. **不新增解释文案、不改投递层**：pi 的拒发信息只陈述规则本身，不新增错误种类、
   不改闸序；`--prestep` 仍是字面斜杠命令（重置在 pi 上仍是不带 `skill:` 的
   `/new`、`/compact`），创建/替换/复活/发送/回读对齐一律不动。
5. **文档同步**：SKILL.md 的 agent 对照表与「会话起始 skill」「中途 skill」两节、
   REFERENCE.md「会话起始 skill 纪律」的词法边界均并列三前缀，并写明 pi 的
   名字后跟空格或行尾这一精确边界。

> 评审更正（2026-12-10）：上文第 3 点原称通用文案「已写明 pi 认 `/new`、`/compact`」
> 系错误前提——当时括注只写了 `agy/pi 认 /new`，未把 `/compact` 归因给 pi。现已补全
> 为 `agy/pi 认 /new／/compact`，测试断言也改为精确查该子串。票面验收「既有 `/`、`$`
> 快照逐字不变」经用户 2026-12-10 裁定让位于这一事实性更正：受影响快照仅该括注一行
> 变化，其余文案与快照零漂移。

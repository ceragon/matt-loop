---
name: loop
description: 走管道：把 Matt Pocock 工程 skill 的调用发进 herdr 目标会话，取回回复全文；每轮回复执行者都经此推回。首次使用前先跑 setup。
---

# loop：走管道

**走管道**：每一轮要发给执行者的回复，都经本 skill 的 `scripts/dispatch.py` 推回。**先放行，后调用**：和用户讨论定稿后，写放行文件、调 dispatch 发送＋取回、判读结果、再讨论——下一轮回复仍走管道。监听（`hc get`/`hc read` 只读）随时可；仅当 dispatch 报错才可直推，直推内容仍须用户放行。

dispatch 只做机械活：**发送 → 等落定 → 回读 → 断轮 → 剥回声 → 投递**，全程不调模型。交付的 `reply` 是回复全文（剥掉回声后的逐字原文，TUI 杂物原样保留）；判断回复里要不要用户拍板、结论是什么，识别责任全在你（调用方）。异常由脚本直接返回 error。架构决策见 `docs/adr/`，用词见根目录 `GLOSSARY.md`；error kind 表、机械保证、发布前检查见 `REFERENCE.md`。

## 每轮循环（走管道）

1. **讨论定稿**：和用户定出要回复执行者的全文。**先分清这一轮是复用还是启动/替换**：复用轮继续原会话，**禁传 `--launch`**（连同成对的 `--cwd` 一并省略）；只有目标可能不存在/已死/空闲 shell，或要结束旧上下文、以同一会话名重建（含换程序）时，才备 `--launch`＋`--cwd`＋`--display-name`。后一种情况放行时须明确告诉用户「同名空闲会话将被关闭，旧上下文丢失」。备参数：`--target` 照抄自己恒加载配置里的会话名字面量（见「命名与任务边界」）；`--space` 恒传同一值。若调会话起始 skill，先 `hc get` 看目标 `turn`：`turn == 0` 或本轮将创建/替换/复活（新鲜会话）不用带重置前置；`turn > 0`（复用旧会话）必须备重置前置（`--prestep "/clear"` 等，按目标 agent 认哪个挑，见「会话起始 skill」），且命令行单独单行一轮、只带短参数，长正文下一轮。发 `/to-spec`、`/to-tickets` 等中途 skill 不清会话、不带任何重置前置（`/compact`、`/clear`、`/new` 都禁止；窗口将满时停下呈报用户，ask-matt 的 smart-zone 压缩出口在本工作流不适用，见「会话起始 skill」）。本轮若切目标模型，备 `--prestep "/model <名字>"`。新任务首轮：换显示名＋推荐前置重置（见「命名与任务边界」；中途 skill 不适用重置推荐）。**讨放行**：把全文连同创建参数（会话名、启动命令、cwd）、显示名（同任务同名、新任务换名）、目标空间、所需重置/模型前置一并贴出，一声「发」授权创建＋前置＋主任务，绝无静默创建；重置前置与单行形态在这一步一并确认，首调直带。完成判据：用户对全文及参数说「发」，拿到唯一放行 id（对内容方向说「行」不算放行）。
2. **写放行文件（或内联）**：全文写成 UTF-8 文件，放 `$TMPDIR/loop/releases/<放行id>.txt`（目录不存在就建），放行后一字未改；短命令可内联，如 `--prompt-text '$implement-spec 182'`（单引号保留字面 `$`），脚本逐字落到同一路径。完成判据：提示词就绪（dispatch 核对 sha256，改动即拒发）。
3. **走管道推回**：调 dispatch 发送＋取回（见「调用」）。用 `--prestep` 时该放行一并授权全部前置＋主任务（每条都是字面斜杠命令，按给出次序发送）。按「交付」选择承载：有独立后台能力时提交后结束本轮；能力不存在或不可用时走退路。完成判据：后台已提交、已记录可获得的恢复所需标识并结束本轮；或提交动作立刻失败已呈报；或退路按「交付」处理。
4. **判读结果**：唤醒后或退路执行结束后，按「交付」读取可用的结果文件或通知投影（契约见「返回契约」），自行识别 `reply` 要不要拍板、结论为何。管道把回复全文交回调用方；怎么交给用户不由本 skill 规定；`complete:false` 按 `complete_reason` 如实呈报成色。error 按 REFERENCE 呈报，结果不可用时如实说明；能访问本机时过程审计/回看读台账（路径由放行 id 推导，见「本地记录」）。完成判据：已按要求交回新结果或 error；或已如实说明结果不可用；或重复／无新内容已保持安静。
5. 回到 1，下一轮回复仍走管道。

## 调用前

本管道用来把 Matt Pocock 工程 skill 的调用送进 herdr 里的执行会话。下一步用哪一个 skill，由 `ask-matt` 判断；管道只负责发送已放行的内容并取回回复全文，不代替那套 skill 做判断。首次使用前先跑 `setup`，确认依赖和 Matt Pocock 那套 skill 都在。

本机装有 `hc`、`herdr-app`（**窗口必须常开**，app 没开时所有轮次停摆；命名会话恒可见的硬依赖）与 Python ≥ 3.10 解释器。**零配置**：脚本本身装齐这三样即可跑，不调模型；Matt Pocock skill 不是脚本的运行条件，缺了它管道仍能发送普通提示词，但不再是这套工作流。唯一可选配置是 webhook 凭据（见「交付」）。`python3` 直跑；解释器 `<3.10` 时脚本自动经 uv 自举（见 REFERENCE「工具定位」）。工具先按 PATH 找，PATH 没有时脚本自动探常见目录，**不需手写 export PATH 包装脚本**；承载方式与回合纪律见「交付」。

## 调用

```bash
python3 scripts/dispatch.py \
  --target <会话名（推荐，成品字面量）或t号（仅逃生门/人工调试）> --release-id <放行id> \
  --prompt-file <提示词文件> --space <目标空间：名/id> \
  --prestep "<斜杠命令>" \
  --launch "<shell 启动命令>" --cwd <工作目录> --display-name <显示名>
```

**需要 webhook 唤醒的调用方**在以下两种轮次都须加 `--webhook env`，并在调用时整组注入凭据（见「交付」）。省略或传 `--webhook off` 即关闭。

`--prestep` 可选、可重复、按序发送；`--launch`/`--cwd`/`--display-name` 只在启动/替换轮带（display-name 新鲜路径必传、复用轮可选）。

**放行示例（两种轮次，别照抄错）**：

```bash
# 复用轮：继续原会话，禁传 --launch，也省略成对的 --cwd
python3 scripts/dispatch.py --target <会话名> --release-id <放行id> \
  --prompt-file <提示词文件> --space <目标空间> [--prestep "<斜杠命令>"]
# 启动/替换轮：目标缺失/已死/空闲 shell，或同名 idle/done 要换程序/干净重启
python3 scripts/dispatch.py --target <同名会话名> --release-id <放行id> \
  --prompt-file <提示词文件> --space <目标空间> \
  --launch "<shell 启动命令>" --cwd <工作目录> --display-name <显示名>
```

启动/替换轮对同名 live 终端会先核对四闸（live、`loop=1` 标签、`status.app` 非空、状态 idle/done）：全满足则关闭旧终端、确认 finished 后按原名重建（**不比对程序名**，同程序也重建）；不满足则走既有占位/拒绝路径，零 kill。换程序时把新的启动命令写进 `--launch` 即可；**仅为换 cwd 不要借这个机制关会话**（仍走手动关 tab）。

- **提示词入口二选一**：`--prompt-file <路径>` 原文照发；`--prompt-text '<内联原文>'` 由脚本逐字落盘到 `$TMPDIR/loop/releases/<放行id>.txt`、对落盘内容算 sha256 记台账，之后走同一受理轨道。同传报 `bad_args`（退出码 2、零发送、id 不消耗），都不传由 argparse 拒。
- `--target`：推荐传**会话名**（一名一 live，名字恒解析到最新 live 终端，不必追踪 t 号漂移；照抄成品字面量，见「命名与任务边界」）。预检 `hc get` 驱动 **get-or-create** 五路分流：
  - **not_found / finished** → **创建**：需 `--launch`＋`--cwd`＋`--display-name`；finished 旧条目按 t 号留审计，名字恒解析到最新 live。
  - **live＋空闲 shell（前台 shell＋status null）＋loop 标签符** → **复活**：原地重发启动命令，名字/cwd/终端级历史不动，会话是空的。
  - **live＋四闸（live、`loop=1` 标签、`status.app` 非空、状态 idle/done）＋本轮带了 `--launch`** → **替换**：关闭旧终端、确认 finished 后按原名重建；**不比对程序名**（同程序也重建）。四闸不全时落到下面的既有/占位/拒绝路径，零 kill。
  - **live＋loop 标签＋前台非 shell＋`status.app` 非空（未带 `--launch`）** → **既有路径**：核 pane/补领养→idle 核对→发送。
  - **占位（无 loop 标签／herdr 认不出前台／shell 异常态）** → `session_occupied` 停轮呈报占位者（地址、前台、turn、状态），不建不 kill；请用户在 herdr-app 手动关 tab，下一轮 finished→创建，或换 `--target` 到另一命名会话。
  - 创建/替换/复活的终端恒可见于 herdr-app 工作区（领养），进不了即 `adopt_failed` 停轮（见 REFERENCE）。需创建/替换/复活却没传 `--launch` → `launch_required`，缺 `--display-name` → `display_name_required`（补参同 id 重试，见 REFERENCE error 表）。替换失败报 `replace_failed`（退出码 1）；关闭后创建/领养失败沿用 `launch_failed`／`adopt_failed`，message 说明旧终端已关及新终端是否已建。
- `--launch <shell 启动命令>`＋`--cwd <目录>`：**成对必填、无默认**，单传报 `bad_args`。启动命令**字面透传**（如 `--launch "claude --dangerously-skip-permissions"`），脚本不映射 kind→命令、不感知 herdr 模板；启动命令是命令不是提示词，占前置发送槽。**复用轮禁传**（连同 `--cwd` 一起省略）：带上它即表示「愿在同一会话名上结束旧上下文并重建」，同名 live 终端 idle/done 时会被关闭重开（换程序也靠这一条）。`--cwd` 仅创建/替换时生效；复活沿用终端原 cwd。跨仓库任务靠提示词恒带目标仓库绝对路径，不靠 `--cwd`。
- `--prestep <斜杠命令>`（可重复、默认不传）：主任务前的通用前置命令。每条按给出次序在同一 target 先 `--if idle` 发字面命令，等落定（idle/done＋屏幕静置）再发下一条，最后发主任务；不设上限。名字**原样透传**，脚本不认识模型、不核实生效。受理期机械校验空/纯空白、含换行、去空白后不以 `/` 开头（`bad_args`）。任一步发不出即整轮停；所有前置共用一个 21600 秒（6 小时）墙钟截止。前置不落 run_record；`/clear` 是本地命令、可能不进 working，前置落定用屏幕静置而非 turn 判据。重置前置的豁免与拒发见「会话起始 skill」。
- `--space <名/id>`（**必传**，所有调用）：**空间定位**——领养 keep 的落点空间，落点意图每轮显式给出（多空间可共享同一 folder，不能从 cwd 推）。**两态解析**：`sp` 前缀→**id** 直配（不存在→`space_not_found`）；其余→**名**（`ls` 唯一匹配；重名→`bad_args`；不存在→`space_not_found`）。零匹配即报错，**不建空间**（新机器先手动建一次目标空间）；`/` 或 `~` 开头的值按名解析。与 `--cwd` 独立（空间 folder 未必等于终端 cwd）。只在需要 keep（pane 缺）时生效：目标≠当前选中才短暂切空间（约 1–2s，窗口内用户接管选中即让位，不抢回）；pane 已在提前返回、不抢焦点。已落错存量终端不移动（无跨空间挪 pane API），手动挪或 kill 重建。每轮恒传同一值（常驻空间，见「命名与任务边界」）。
- `--display-name <显示名>`：命名会话标签页上给人看的名字。**创建/替换/复活三条新鲜路径必传**（缺则 `display_name_required`）；复用轮可选——传了就更新 tab 名、不传保持旧值。机械校验：非空、1–64 字符、禁换行与控制字符（非法 `bad_args`）；**不校验式样**。落地失败不丢放行，台账记 `display_name_warning`，选项卡如实呈报。**传了就覆盖**（放行已授权名字本身）；复用轮传显示名前，调用方若知用户手工改过名，先向用户确认。每轮传纪律见「命名与任务边界」。

**agent 命令对照**（重置/模型前置按目标 agent 认哪个挑，脚本字面透传、不按 agent 映射）：

| agent | 认的重置 | 行内 `/model <名字>` |
| --- | --- | --- |
| `agy`／antigravity | `/new`、`/compact` | 认 name/slug/label 并存为默认；已是该模型报 `Model already set`、名字不认打印有效列表，都不弹框。**别传多词名字**（`/model <名字> <提示词>` 是其一次性语义，可能触发） |
| `claude` | `/clear`、`/compact`（不认 `/new`） | 认别名或完整模型 ID（如 `/model sonnet`） |
| `pi` | `/new`、`/compact` | 认 `/model [provider/model]` |
| `codex` | 推荐 `/clear`，也认 `/new`、`/compact` | **别传**：裸 `/model` 开选择器→blocked→`dialog_blocked` 停轮；换模型用启动旗标 `-m` 重开会话 |
| `grok` | `/new`≡`/clear` 都认 | 认 `/model <名字> [window] [effort]` |

主任务调用 skill：Claude 用 `/名字`（如 `/implement-spec 182`），Codex CLI 用 `$名字`（如 `$implement-spec 182`），pi 用 `/skill:名字`（如 `/skill:implement-spec 182`；名字后须紧跟空格或行尾）。重置仍用表中的斜杠命令。Codex 推荐 `/clear`，清屏并新开会话。

Codex 0.178 在 Git 仓库执行 `/new` 时可能弹出工作树选择框，会话仍显示 idle。`/new` 仍是合法重置命令，脚本按原文发送。前置落定复核识别到这个选择框时，若光标指向第 2 项（创建新工作树），脚本不按键，报 `dialog_blocked` 停轮。否则按一次回车选择默认第 1 项（留在当前工作树），重新复核。若仍见该框，也报 `dialog_blocked` 停轮，主任务不发。

## 命名与任务边界

约定靠调用方读本节生效，无机械强制；脚本只校验会话名 1–32 位 a-z0-9-_、不校验式样。

- **会话名＝人工指派的成品字面量**：可读、**全局唯一**、一经写死永不改、指派时即满足 1–32 位 a-z0-9-_；只能人工指派，不从 bot 名（可改可重名）或平台 id（超长）派生。写进该派发实例的**恒加载配置**（DS Bot 的 instructions／Grok Bot 的唤醒 routine 固定文本），**每轮照抄、禁止现场拼装**——禁借任务名、t 号、hostname 等任何运行时值拼名。一派发实例恒一条，跨仓库、跨 kind（同族副本实例字面量不同）；族名只留显示名前缀。改名＝换实例：新字面量＋旧会话按存量纪律自然结束。指派表由用户私有维护，不进公开仓库。
- **约定内禁裸 t 号**：常规派发必须传会话名（照抄成品字面量）；裸 t 号仅限约定外逃生门／人工调试。回传腿用自己恒加载配置里写死的会话名字面量。
- **任务区分＝显示名每轮覆盖**：`<bot 族>_<任务描述>`（如 `LoopEng_命名层设计`）、可中文，任务描述用短语（GUI 约 170px 截断、十几个汉字）。同任务各轮同名（幂等），新任务才换名。bot 族前缀表示「谁派的活」。**撞名警示**：显示名恰等于程序名（如 `claude`）会被 tabs mod 当自动名、继续跟随 live title；`<bot 族>_` 前缀天然避开。显示名不是会话名：寻址/复用仍用会话名。
- **新任务**：调用方判定任务意图切换后的首轮；同任务多轮不算。新任务首轮两件套：换显示名＋推荐前置重置（`--prestep "/clear"` 等，不限会话起始 skill，建议不是闸）。中途 skill（`to-spec`/`to-tickets` 等）延续当前窗口，既不清会话也不带任何重置前置（`/compact` 也禁），不适用本重置推荐（见「会话起始 skill」）。
- **cwd 与绝对路径纪律**：`--cwd` 仅创建生效、复用轮传了不改工作目录、复活沿用终端原 cwd；跨仓库任务提示词恒带目标仓库绝对路径，执行者跨目录干活。常驻仓库真的变更时：用户显式关 tab → finished → 下轮 get-or-create 带新 `--cwd` 重建。
- **常驻空间**：一 bot 一常驻空间，`--space` 每轮恒传同一值；pane 已在提前返回、不跨空间挪。
- **换程序＝复用轮带 `--launch` 自动替换；仅换 cwd＝人手动关 tab**：ADR-0031 给同名空闲会话一条例外——复用轮带上启动参数，且同名终端 idle/done（并满足 `loop=1` 标签与 `status.app` 非空）时，loop 关旧、确认 finished 后同名重建；**不比对程序名**，同程序干净重启也适用。其余情况 loop 不 kill 会话；仅为换 cwd 请用户在 herdr-app 手动关 tab → 终端 finished → 下一轮 get-or-create 带新 `--cwd` 自然创建。换 `--target` 到另一命名会话仍是约定外逃生门（旧会话保留可切回）。**复用轮禁传 `--launch`**——传了就是重建授权，旧上下文会丢。
- **存量不迁移**：`hc` 无 rename；旧名会话 get-or-create 到自然结束，旧 idle tab 用户手动关，不为改名杀在跑的工作。
- **herdr 模板在调用方侧持久配置仓库**：用时把启动命令抄出来字面传 `--launch`，loop 不感知模板、不自建配置文件。

## 会话起始 skill

会话起始 skill 包括 `wayfinder`、`grill-with-docs`、`implement`、`implement-spec`。调用它们需要新鲜会话，或已按放行执行重置前置。目标 `turn == 0` 或本轮刚创建、替换、复活时可直接发送。复用旧会话（`turn > 0` 或未知）时，在 Step 1 把具体重置命令连同主任务交给用户放行。Codex 推荐 `--prestep "/clear"`，也接受 `/new`、`/compact`；用 `/compact` 保留摘要也符合纪律。**`to-spec`／`to-tickets` 等中途 skill 不在本清单**，二者互斥：中途 skill 延续同一窗口，禁带任何重置前置（见下「中途 skill 禁重置」）。

- **命令单独一轮**：调用写在行首，只带短参数，例如 Claude 的 `/implement-spec 182`、Codex CLI 的 `$implement-spec 182` 或 pi 的 `/skill:implement-spec 182`。三种前缀（`/`、`$`、pi 的 `/skill:`）都受单行与体积限制；pi 的名字后须紧跟空格或行尾，`/skill:to-spec.md`、`/skill:wayfinder#7`、`/skill:implement-spec-x` 不算调用。超限或含内部换行时静态拒发 `split_required`，退出码 2，零 herdr 调用。改单行短命令可用同 id 重试；长正文需重新放行，用新 id 下一轮发。精确边界、阈值与优先级见 REFERENCE「会话起始 skill 纪律」。
- **旧会话必须重置**：前置缺少重置命令时，脚本在 `hc get` 之后、写台账前拒发 `reset_required`，消息带当前 turn，退出码 2，零发送。同一放行 id 可补已授权的重置前置重试。用户要求复用当前会话时仍须确认重置；若拒绝所有重置命令，本轮停下呈报。
- **中途 skill 禁重置**：清完以 `/grill-with-docs` 开场后，同会话接着跑 `to-spec`/`to-tickets` 不再清；`tdd`、`code-review`、`retro` 等其他中途 skill、回答提问的普通回复、行文中提及（如「答完再跑 /implement」）都不触发会话起始闸。**调用方发 `/to-spec`、`/to-tickets`（pi 为 `/skill:to-spec`、`/skill:to-tickets`，名字后须紧跟空格或行尾）时不清会话、不带任何重置前置——`/compact`、`/clear`、`/new`（含带参）都禁止**，也不得在同一窗口先单独压缩或清空再发；复用路径上重置前置会照发（只有新鲜会话才跳过），误加即真清或真压缩，掐断 grill→spec→tickets 的不间断窗口。行首命中且前置含重置时脚本静态拒发 `reset_forbidden`（见 REFERENCE error 表）。新任务首轮的重置推荐同样不适用于中途 skill。
- **窗口将满**：不压缩凑合，停下向用户呈报，由用户决定（收窄范围重开 grill，或换新会话补齐上下文）。ask-matt 的 smart-zone「可 `/compact` 后继续」在本工作流不适用，调用方以 loop 为准。
- **闸窄纪律宽**：机械闸只认 `to-spec`／`to-tickets`；`tdd`、`code-review`、`retro` 等其他中途 skill 不在闸清单内，但同样不得带重置前置或先清会话，识别责任在调用方。残留边界如实声明：先单独发一轮 `/compact`、再发不带前置的 `to-spec` 静态闸拦不住；提示词正文内嵌的重置命令也不扫，不为此引入跨轮状态或正文扫描。
- **prototype 的桥是 handoff**：旧会话写 handoff 文件，新会话用 `/prototype`、`$prototype` 或 pi 的 `/skill:prototype` 读取该文件。`prototype` 不触发上述两道闸。
- 新任务首轮推荐重置是建议不是闸（见「命名与任务边界」）；机械拒发范围只兜行首起始 skill＋turn>0＋前置无重置命中，以及行首中途 skill＋前置含重置；普通任务新任务首轮不重置不被拒发。

## 交付：承载与唤醒

**独立后台能力**指能提交一个独立任务，让它在当前回合结束后继续运行，且有平台支持的完成通知或恢复入口。具备此能力的调用方必须用它承载 dispatch：提交成功后记录可获得的恢复所需标识，**立即结束本轮**；判读与选项卡留到唤醒后的回合。前台阻塞、`wait`、循环轮询、反复读结果文件直到出现，都违反此规则；本轮只允许处理提交动作本身立刻失败。

平台明确报告进程已退出，才是读取本机结果的时机；完成通知本身不保证结果可用。文件存在或放行 id 相同不能证明它属于本次执行，同 id 重试时尤其可能残留旧结果；用本次 stdout 等可用证据核对，无法确认时如实说明。结果文件缺失、进程被杀或输出异常时，检查可用的 stdout/stderr 并如实呈报运行状态和可用结果。本机调用方以经核实属于本次执行的结果文件为完整交付事实源，过程审计/回看读台账（见「本地记录」）。

**通知丢失或迟到**不保证自动恢复；有后续唤醒或用户询问时，用放行 id、可访问的台账及任务状态只读核查，拿不到的如实说明。台账停在 `phase=waiting` 不能证明 dispatch 仍在运行，不得据此自动重发。重复或无新内容由调用方处理，不强制对号去重，也不保证恰好交回一次。

**退路**只适用于上述独立后台能力确实不存在或不可用的调用方。禁用会提前杀死 dispatch 及子进程的默认短超时包装器。前台执行前，确认外层工具和子进程生命周期足以覆盖：所有前置共用约 21600 秒（6 小时）、主任务另有约 21600 秒（6 小时），以及创建、回读、webhook 重试和调度余量；两段上限之和也不能保证总时长足够。若平台既无法提供足够运行时长，也没有独立后台承载，如实报告本轮无法可靠执行。

- **DSH 专用流程示意**：提交 DSH 原生后台任务 → 记录 job 标识与放行 id → 结束本轮 → job 完成通知唤醒后，确认进程已退出并读取结果。
- **Grok Bot**：按自身环境选择符合上述能力分层的承载方式；webhook 只负责唤醒，不能证明任务已独立于回合运行。需要唤醒时，每轮传 `--webhook env`，由调用方把自己的 Vault 凭据整组映射为本轮进程的 `LOOP_WEBHOOK_URL` 和 `LOOP_WEBHOOK_SECRET`。不要将密钥写进命令行、例程或提示词。webhook 唤醒时文件可能尚未落盘；云端传话助手只依据收到的通知投影交回，不声称核验过本机文件。

显式启用但凭据缺失或非法时，派发前返回 `bad_args`（退出码 2），不发通知，检查本轮 stdout。配置有效后，webhook 投递失败不连累整轮。出网代理、时序与失败边界见 REFERENCE「通知投影与 webhook」。

## 返回契约（每轮判读）

进入统一交付出口后，若已建立安全结果路径，脚本尝试把 result 写入 `$TMPDIR/loop/runs/<放行id>.result.json`；随后向 stdout 输出一行 JSON，写入成功时二者逐字一致。文件可能不存在或尚未写完，stdout 仍可能有结果；argparse 拒绝参数时无 JSON。时序与例外见 REFERENCE「通知投影与 webhook」。

**result 封闭白名单**：成功只 `ok`/`reply`/`release_id`，仅异常条件加 `complete:false`＋`complete_reason`；过程细节只进台账（路径由放行 id 推导）。**通知投影**是由内存中的 result 派生、作为 webhook POST 正文的唤醒载荷：成功恒带只 `ok`＋`reply` 两键；仅异常条件另带 `complete:false`＋`complete_reason`；error 只 `ok:false`＋`error{kind,message,hints}`。

成功（退出码 0）的 result：

```json
{"ok": true, "reply": "<回复全文>", "release_id": "<放行id>"}
```

异常条件（回声异常/截断）另加 `"complete": false`＋`"complete_reason": [...]`；干净成功这两键缺席。

- `reply`：**回复全文**——剥掉回声后、从本轮提示词之后到断轮段末尾的逐字原文；TUI 状态行等杂物原样保留，脚本不过滤、不改写；不设上限、不截断。识别责任在你：自行判断要不要用户拍板、结论为何。
- `complete`/`complete_reason`：完整性标记，**仅异常条件出现**（缺席＝完整且干净）。`complete:false` 时 `complete_reason` 是列表、可多值并存，三个值：`echo_degraded`（回声剥离发散，reply 退回含回声行的段全文）、`whole_segment`（回声完全没命中，reply 退回整段回读、可能混旧轮）、`truncated`（回读触及 1000 行上限，开头可能已滚出范围——保守标记）。`complete:false` 不阻断投递、不新增 error，复核责任在调用方。
- `webhook_error`：仅 webhook 发送失败时出现（缺席＝正常或关闭），单字符串诊断（如 `"HTTP 401"`、`"URLError:SSLEOFError"`），不影响本轮成败。

进入统一交付出口的失败（退出码 1；参数错误 2）result：`{"ok": false, "release_id": "<放行id>", "error": {"kind", "message", "hints"}}`（已知完整性标记时另带 `complete`/`complete_reason`）。未进入统一出口的例外见 `REFERENCE.md`「error 返回契约」；kind 含义与调用方动作见 error kind 表。

## 本地记录（`$TMPDIR/loop`，随 OS 临时清理）

根固定 `$TMPDIR/loop`（`TMPDIR` 缺省回落系统临时目录），CWD 无关、记录落同一处（路径由放行 id 推导），在哪跑都一样。

- `releases/<放行id>.txt`：放行提示词（调用方写文件或 `--prompt-text` 落盘；dispatch 原文照发）。
- `runs/<放行id>.raw.md`：回读全文（审计，含被断轮切掉的旧轮）。
- `runs/<放行id>.turn.md`：本轮原料（断轮段，剥回声的输入；台账 `turn_record` 与 `run_record` 都指它）。
- `runs/<放行id>.json`：台账，先记账后发送；台账存在即拒同 id 重发（`duplicate_release`）。记创建/替换/复活/领养各 phase，失败带部分状态；替换轮另有 `replace_intent`（旧名/地址/app/状态/turn/时间）、`replace_kill`（回执或错误）、`replace_finished_at`、`replace_new_address`。
- `runs/<放行id>.result.json`：封闭白名单结果（最终交付）＋发送诊断（仅失败时 `webhook_error`）。

记录与台账都随 OS 临时清理、不持久：事后审计与拒重发保护止于重启（放行 id 每次唯一，跨重启复用风险低）。要长期留存某轮，自行另存。

---
name: loop
description: 走管道：每轮要回复执行者的信息都经 loop 推回——把用户放行的提示词发进 herdr 目标会话并取回结果（发送→等落定→回读→断轮→剥回声，回复全文原样交回；全程不调模型，识别责任在调用方）；监听只读随时可，仅报错时可直推（仍须放行）。命名会话 get-or-create（ADR-0009）：--target 推荐传会话名（约定＝人工指派的成品字面量，写死调用方恒加载配置、每轮照抄、禁现场拼装，一派发实例恒一条、任务区分靠显示名，ADR-0025 supersede ADR-0015 形态段；约定内禁裸 t 号，仅逃生门/人工调试），目标缺失/已死/空闲 shell 时同一放行内创建或复活（--launch shell 启动命令＋--cwd 成对必填，--display-name 新鲜路径必传，缺参 launch_required/display_name_required 补参同 id 重试）；名字被占或前台认不出呈报 session_occupied（不建不 kill，换 kind／cwd 由人在 herdr-app 手动关 tab）；命名会话恒可见于 herdr-app 工作区（领养失败 adopt_failed 停轮，herdr-app 必须常开），--space 必传指定领养落点空间（名/id 两态解析，零匹配即报错、不建空间，ADR-0011／ADR-0029 S5）；换 --target 降为约定外逃生门（ADR-0015；换 kind／cwd 靠人手动关 tab，loop 永不 kill 会话）。可选 --prestep 可重复按序发前置字面命令（/clear /new /compact 或 /model <名字>），每条等落定再发下一条；调会话起始 skill（wayfinder/grill-with-docs/implement/implement-spec/prototype）时，全新空会话（turn == 0）或刚创建/复活的新鲜会话自动豁免，复用旧会话（turn > 0）必须带重置前置（--prestep "/clear" 等）；命令行必须单独单行一轮（超体积或多行 → split_required 静态拒发，ADR-0017）。手里有放行 id、提示词（文件或内联文本）、目标地址，要发送并取回新结果时用。
---

# loop：走管道

**走管道**：每一轮要发给执行者的回复，都经本 skill 的 `scripts/dispatch.py` 推回。和用户讨论定稿后，写放行文件、调 dispatch 发送＋取回、判读结果、再讨论——下一轮回复仍走管道。监听（`hc get`/`hc read` 只读）随时可；仅当 dispatch 报错才可直推，直推内容仍须用户放行。

dispatch 只做机械活：**发送 → 等落定 → 回读 → 断轮 → 剥回声 → 投递**，全程不调模型。交付的 `reply` 是回复全文（剥掉回声后的逐字原文，TUI 杂物原样保留）；判断回复里要不要用户拍板、结论是什么，识别责任全在你（调用方）。异常由脚本直接返回 error。架构见 `docs/adr/0013`、`docs/adr/0014`、`docs/adr/0027`、`docs/adr/0028`，用词见根目录 `GLOSSARY.md`；error kind 表、机械保证、发布前检查见 `REFERENCE.md`。

## 每轮循环（走管道）

1. **讨论定稿**：和用户定出要回复执行者的全文。`--target` 推荐传**会话名**（一名一 live，名字恒解析到最新 live 终端，不必追踪 t 号漂移；**照抄自己恒加载配置里的成品字面量，禁现场拼装**，ADR-0025）；目标可能不存在/已死/空闲 shell（首轮、agent 退出后）就备好 `--launch`（shell 启动命令）＋`--cwd`，**讨放行时把创建参数（会话名、启动命令、cwd）、显示名（每轮贴出：同任务各轮同名、新任务换名）与目标空间（`--space`，每轮必传）随全文一并贴出**，一声「发」授权创建＋主任务，绝无静默创建；新任务首轮两件套（ADR-0015，预测退役后由三件套收成两件）：换显示名＋推荐前置重置（`--prestep "/clear"` 等，不限会话起始 skill，建议不是闸）；换 kind／cwd 由人在 herdr-app 手动关 tab，下一轮 get-or-create 自然重建（loop 永不 kill 会话）。若准备调用会话起始 skill，**命令行必须单独单行一轮**（只带短参数，长正文下一轮，ADR-0017；超体积或多行会被 `split_required` 静态拒发，别先撞了再回来二轮请示），先 `hc get` 看一眼目标 `turn`：`turn == 0`（全新空会话）或本轮将创建/复活（新鲜会话视同 turn 0）不用带重置前置；`turn > 0`（复用旧会话）就在这一步向用户讨放行时**一并给出推荐的前置重置命令**（`--prestep "/clear"` 等），一次放行授权完，首调直带，别先不带前置去撞 `reset_required` 再回来二轮请示。本轮若要切目标模型，也在这一步一并确认 `--prestep "/model <名字>"` 与模型名（见「调用」）。完成判据：用户对全文（及需要时的创建参数、重置方式、模型名）说「发」，拿到唯一放行 id（对内容方向说「行」不算放行）。
2. **写放行文件（或内联）**：全文写成 UTF-8 文件，放 `$TMPDIR/loop/releases/<放行id>.txt`（目录不存在就建），放行后一字未改；短命令（如「确认」）可直接用 `--prompt-text "<原文>"` 内联，脚本逐字落到同一路径。完成判据：提示词就绪（dispatch 核对 sha256，改动即拒发）。
3. **走管道推回**：调 dispatch 发送＋取回（见「调用」「交付」）。完成判据：dispatch 返回、`.result.json` 生成。用 `--prestep` 时该放行一并授权全部前置＋主任务（每条都是字面斜杠命令，按给出次序发送）。
4. **判读结果**：读 `.result.json`（交付事实源）：成功恒带 `ok`＋`reply`（＋`release_id`），仅异常条件另带 `complete:false`＋`complete_reason`（缺席＝完整且干净）；error 只 `ok:false`＋`release_id`＋`error{kind,message,hints}`。需要过程审计/回看读台账（`.json`/`.turn.md`/`.raw.md`，路径由放行 id 推导；读取契约收成 result.json 单文件，ADR-0027/0029）。`reply` 是回复全文，你自行识别要不要拍板、结论为何，再走选项卡／一句话交回；`complete_reason` 三值判读见「返回契约」。完成判据：用户看到结果、给出下一轮方向。
5. 回到 1，下一轮回复仍走管道。

## 调用前

本机装有 `hc`、`herdr-app`（恒可见不变量的硬依赖，**窗口必须常开**，ADR-0009）与 Python ≥ 3.10 的解释器（脚本要求 `>=3.10`）。**零配置是唯一路径**：不打任何 `LOOP_API_*`/`LOOP_EXTRACT_BACKEND`/`LOOP_LEARNING*` env，也不传 `--extract-timeout`/`--pi-model`——这些开关随抽取与学习整线退役，脚本不再调模型。`uv` 只在解释器 `<3.10` 的自举路径里需要（见「调用」；#129/#130 的判断，不是每轮必需）。工具先按 PATH 找，PATH 没有时脚本自动探 `~/.local/bin`、homebrew、nvm node bin——后台 job 缺 PATH 也能起；`hc` 探不到才报 `missing_tool`。PATH 由脚本兜底，**不需手写 export PATH 包装脚本**；后台直接用调用方自己的 bg 机制（见「交付」）。

## 调用

```bash
python3 scripts/dispatch.py \
  --target <会话名（推荐，成品字面量）或t号（仅逃生门/人工调试）> --release-id <放行id> --prompt-file <提示词文件> \
  --space <目标空间：名/id> \
  --prestep "<斜杠命令>" \
  --launch "<shell 启动命令>" --cwd <工作目录> --display-name <显示名>   # 首轮/目标可能缺失时带（display-name 新鲜路径必传、复用轮可选）；--prestep 可选、可重复、按序发送
```

提示词入口二选一：`--prompt-file <路径>` 或 `--prompt-text "<内联原文>"`；同传报 `bad_args`，都不传沿用原缺参错误。

- `python3` 直跑：脚本无第三方依赖、头部声明 `requires-python = ">=3.10"`。版本门 `>=3.10` 直跑；`<3.10` 自动 `find_tool` 探 uv 并经 `uv run --no-python-downloads` 用已有 3.10+ 重跑（不下载），uv 探不到才报 `error(kind=python_too_old)`。后台精简 PATH 里 python3 也在，uv 退居内部兜底，调用方不用管 PATH、不需手写包装。
- `--prompt-file <路径>`／`--prompt-text "<内联原文>"`（二选一，ADR-0029 S3）：提示词入口。文件入口原文照发；内联入口把原文逐字落盘到 `$TMPDIR/loop/releases/<放行id>.txt`、对落盘内容算 sha256 记台账（`prompt_path`／`prompt_sha256` 语义相同），之后走同一受理轨道（非空、会话起始 skill 的单行形态检查）。同传报 `bad_args`（退出码 2、零发送、id 不消耗）。
- **身份判据（ADR-0029 S4）**：`loop=1` 标签＋`hc get` 的 `status.app` 非空即认；**不再区分 agent kind**，不读 `argv[0]` 与 `foreground.name`（claude 实测 name 为版本号），也不再用 `--expect-proc`／`loop-agent` 标签。非 shell 前台但 `status.app` 为空＝herdr 认不出这个前台程序，`session_occupied` 明文呈报（不静默拒发）。新增 agent 的前置条件是 herdr 认得出它（自报 `status.app`）。
- `--prestep <斜杠命令>`（可重复、默认不传，ADR-0029 S3）：主任务前的通用前置命令。每条按给出次序在同一 target 先 `--if idle` 发字面命令，等落定（idle/done＋屏幕静置）再发下一条，最后发主任务；不设上限。等价写法 `--prestep "/clear"`、`"/new"`、`"/compact"`、`"/model <名字>"`；名字**原样透传**（脚本不认识模型、不按 agent 映射、不核实生效、不预读跳过）。受理期机械校验空/纯空白、含换行、去空白后不以 `/` 开头（`bad_args`）。**发哪条重置由调用方按目标 agent 认哪个挑**（`agy`/antigravity、`pi` 认 `/new`＋`/compact`；`claude` 认 `/clear`＋`/compact`，不认 `/new`；`codex` 认 `/new`/`/clear`/`/compact`；`grok` 的 `/new`≡`/clear` 都认），脚本不按 agent 映射。前置不落 run_record；任一步发不出即整轮停，所有前置共用一个 3600 秒墙钟截止，台账 `prestep` 逐条记命令与发送/落定收据。`/clear` 是本地命令、可能不进 working，前置落定用屏幕静置而非 turn 判据。**提示词行首调用会话起始 skill 时：`turn == 0`（全新空会话）可不带重置前置直接发；`turn > 0` 或未知时必须带 `--prestep "/clear"`（或 `/new` `/compact`），否则 `reset_required` 拒发**（见「会话起始 skill」）。**哪些 agent 认行内 `/model <名字>`**（已核实）：`agy`/antigravity 认 name/slug/label 并存为默认（已是该模型报 `Model already set`、名字不认打印有效列表，都不弹框；注意 `/model <名字> <提示词>` 是其一次性语义，多词值按字面发出可能触发，别传多词名字）；`claude` 认别名或完整模型 ID（如 `/model sonnet`）；`pi` 认 `/model [provider/model]`；`grok` 认 `/model <名字> [window] [effort]`；**`codex` 的裸 `/model` 开选择器、行内名字未实证——别对 codex 带 `--prestep "/model <名字>"`**（选择器 → blocked → `dialog_blocked` 停轮），换 codex 模型用启动旗标 `-m` 重开会话。
- `--launch <shell 启动命令>`＋`--cwd <目录>`（ADR-0009，成对必填、无默认，单传报 `bad_args`）：命名会话 **get-or-create** 的创建参数。`--cwd` 仅创建时生效（`hc run` 消费）：复用轮传了不改工作目录，复活沿用终端原 cwd（ADR-0015）；跨仓库任务靠提示词恒带目标仓库绝对路径，不靠 `--cwd`。`--target` 推荐传会话名，预检 `hc get` 报错驱动分流：
  - **not_found / finished** → **创建**：`hc run --bg --keep --no-parent --name <名字> --cwd <目录> -- zsh -l`（单形态 **shell 包装**：持久 shell 终端＋send 启动命令；`--no-parent` 会话独立于调用方终端，调用方背景终端退出不连带杀，#46）→ 打 `loop=1` 标签 → 等 shell 就绪 → 裸 send 启动命令 → **领养（先于等就绪，#46：卡弹框也先可见）** → 等 agent 就绪 → 主任务。等就绪卡弹框→`dialog_blocked` 停轮但 `workspace:"adopted"`（会话可见，用户到屏幕前处理后新 id 重试）。finished 旧条目按 t 号留审计，名字恒解析到最新 live。
  - **live＋空闲 shell（前台 shell＋status null）＋loop 标签符** → **复活**：不 run、不重写标签，原地重发启动命令；名字/cwd/终端级历史不动，会话是空的。复活同样过预检 pane 闸（app 没开照样停轮）。
  - **占位（无 loop 标签／herdr 认不出前台／shell 但 status 非 null）** → `session_occupied` 停轮呈报占位者（地址、前台、turn、状态），不建不 kill；别人的会话绝不被静默收编，认不出前台时文案明说「herdr 认不出这个前台程序」。呈报后请用户在 herdr-app 手动关 tab，下一轮 finished → 创建；或用 `--target` 换到另一命名会话。
  - 需创建/复活却没传 `--launch` → `launch_required`（退出码 2、零发送、放行 id 不消耗），补参后**同 id 重试**即可。启动命令**字面透传**（如 `--launch "claude --dangerously-skip-permissions"`），脚本不映射 kind→命令、不感知 herdr 模板；启动命令是命令不是提示词：不落 run_record，占前置发送槽。
  - **新鲜豁免**：刚创建/复活的会话逐条跳过重置命中（台账 `reset_skipped` 只记被跳过的命令、`prestep` 逐条记字面命令），会话起始 skill 豁免视同 turn 0、**不看终端 turn**（turn 是终端级累计，复活会话 turn>0 但会话空）；`/model` 等其余前置照跑。
  - **恒可见（领养）**：自动创建的终端无条件进 herdr-app 工作区——`herdr-app status` 探测（绝不用裸 `herdr-app`，它会开窗）→ 只读 `ls` 核 pane → 缺则 `do terminal.keep` → `ls` 复核落地；`--space` 零匹配即报错、不建空间（新机器先手动建一次目标空间；路径态与赠送 shell 清理已随 ADR-0029 S5 退场）。领养进不了即 `adopt_failed` 整轮报错、不降级 headless：创建路径保留已建终端、放行 id 消耗（开 app 后**新 id** 重试走既有路径修复）；既有路径每轮预检核 pane、缺则补领养，失败零发送、**同 id** 重试。**herdr-app 必须常开**（app 没开时所有轮次停摆，已接受的代价）；关 tab＝杀终端，走 finished→重建。
- `--space <名/id>`（**必传**，所有调用，ADR-0011；ADR-0029 S5 收窄）：**空间定位**——领养 keep 的落点空间。keep 无空间定位参数（`place` 只管相对焦点 pane 的位置），无 pane 终端一律落进 herdr-app **当前选中的空间**；落点意图必须每轮显式给出，讨放行时随参数一并贴出。**两态解析**（匹配归一纯函数 `parse_space`，#70，领养共用）：`sp` 前缀→**id** 直配（不存在→`space_not_found`）；其余→**名**（`ls` 唯一匹配；重名→`bad_args`；不存在→`space_not_found`）。零匹配即报错，**不建空间**（新机器先手动建一次目标空间）；路径态已退场，`/` 或 `~` 开头的值按名解析。与 `--cwd` 独立（空间 folder 未必等于终端 cwd）。**不传参静默按 cwd 猜仍禁止**（多空间可共享同一 folder，静默路由会拆散既有组织）。只在需要 keep（pane 缺）时生效：目标≠当前 shown 才 `space.select`→keep→复核→还原选中（短暂抢焦点，基本仅创建时 1–2s；窗口内用户接管选中即让位，不抢回）；目标==shown 不 select；pane 已在提前返回不抢。落地所在空间记入 `space_landed`；还原失败只记 `space_restore=failed`——不丢放行。台账带 `space`（请求值）/`space_selected`/`space_landed`/`space_restore`。已落错存量终端不移动（无跨空间挪 pane API），手动挪或 kill 重建。常驻空间约定（ADR-0015）：一 bot 一常驻空间，调用方把固定 `--space` 值写死在自己配置里、每轮恒传同一值；pane 已在提前返回、不跨空间挪，落点与请求恒一致（见 GLOSSARY「常驻空间」）。
- `--display-name <显示名>`（ADR-0010）：命名会话标签页上给人看的名字。**创建/复活两条新鲜路径必传**（缺则 `display_name_required`，退出码 2、零发送、id 不消耗、补参同 id 重试，与 `launch_required` 同构）；复用轮可选——传了就更新 tab 名、不传保持旧值。机械校验：非空、1–64 字符、禁换行与控制字符（非法 `bad_args`）；**不校验式样**。落地：领养复核 pane 落地后、主任务发送前 `tab.rename`＋`ls` 复核名；**失败不丢放行**，台账记 `display_name_warning`，选项卡如实呈报。**传了就覆盖**（放行已授权名字本身）；复用轮传显示名前，调用方若知用户手工改过名，先向用户确认。每轮传纪律（ADR-0015）：同任务各轮传同一显示名（幂等覆盖）、新任务才换名。
- **换 kind／cwd（ADR-0029 S4）**：loop 永不 kill 会话。请用户在 herdr-app 手动关 tab → 终端 finished → 下一轮 get-or-create 带新 `--launch`／`--cwd` 自然创建；换 `--target` 到另一命名会话是约定外逃生门（get-or-create 机制仍在，旧会话保留可切回）。`--switch-agent`/`--exit-command`/`--exit-keys` 已整条移除（ADR-0007 superseded by ADR-0009）。
- **命名与任务边界（ADR-0015/0025）**：会话名＝成品字面量（照抄不拼装）、显示名每轮覆盖、新任务两件套、cwd/常驻空间/换 kind/存量纪律见下「命名与任务边界」小节。
- 等待参数固定：墙钟 3600 秒（主任务发送成功起计；所有前置共用另一个 3600 秒截止）、check-in 180 秒、落定静置 10 秒 × 2 次，均无覆盖口（ADR-0029）。读取固定 `hc read --lines 1000`（ADR-0013）：回读最近 1000 行拼接历史＋当前屏，再按提示词回声断轮切出本轮段。**超过 1000 行历史的回复开头仍不可得**——回读全文不等于无限完整历史，回复全文也不提供超出该范围的保证；触及 1000 行上限将标 `complete:false`＋`truncated`（保守标记）。hc 自报 `complete` 只记台账、不作完成判据。
- 本地记录根固定为 `$TMPDIR/loop`（`TMPDIR` 缺省回落系统临时目录，随 OS 临时清理、记录不持久）；文件入口 `--prompt-file` 传 `$TMPDIR/loop/releases/<放行id>.txt`，内联入口 `--prompt-text` 由脚本落到同一路径。

## 命名与任务边界（ADR-0015/0025）

约定靠调用方读本节生效，无机械强制；脚本只校验会话名 1–32 位 a-z0-9-_、不校验式样。违约的机械兜底（`not_idle`、`session_occupied`、`reset_required`）全部沿用既有。

- **会话名＝人工指派的成品字面量**（ADR-0025 supersede ADR-0015 形态段＋来源句）：不再规定 `<bot>-<machine>` 或任何结构。字面量可读、**全局唯一**、一经写死永不改、指派时即满足 1–32 位 a-z0-9-_；只能人工指派，不从 bot 名（可改可重名）或平台 id（超长）派生。写进该派发实例的**恒加载配置**（DS Bot 的 instructions／Grok Bot 的唤醒 routine 固定文本），**每轮照抄、禁止现场拼装**——禁借任务名、t 号、hostname 等任何运行时值拼名。一派发实例恒一条，跨仓库、跨 kind（同族副本实例字面量不同，如 LoopEng 与 LoopEng2 各一条）；族名只留显示名前缀。改名＝换实例：新字面量＋旧会话按存量纪律自然结束。已稳定的既有字面量直接追认（如 `loopeng-local`，结构不再被规定、只是历史成品）。指派表由用户私有维护，不进公开仓库。
- **约定内禁裸 t 号**（ADR-0025）：常规派发必须传会话名（照抄成品字面量）；裸 t 号仅限约定外逃生门／人工调试。不删能力、不加机械闸。回传腿用自己配置里的字面量，通知投影不再带 `target`。
- **任务区分＝显示名每轮覆盖**：`<bot 族>_<任务描述>`（如 `LoopEng_命名层设计`）、可中文，任务描述用短语（GUI 约 170px 截断、十几个汉字）。同任务各轮同名（幂等），新任务才换名。bot 族前缀表示「谁派的活」，kind 前缀冗余。**撞名警示**：显示名恰等于程序名（如 `claude`）会被 tabs mod 当自动名、继续跟随 live title；`<bot 族>_` 前缀天然避开。显示名不是会话名：寻址/复用仍用会话名。
- **新任务**（见 GLOSSARY）：调用方判定任务意图切换后的首轮；同任务多轮不算。新任务首轮两件套（预测退役后收成两件）：换显示名＋推荐前置重置（`--prestep "/clear"` 等，不限会话起始 skill，建议不是闸）。
- **cwd 与绝对路径纪律**：`--cwd` 仅创建生效、复用轮传了不改工作目录、复活沿用终端原 cwd；跨仓库任务提示词恒带目标仓库绝对路径，执行者跨目录干活。常驻仓库真的变更时：用户显式关 tab → finished → 下轮 get-or-create 带新 `--cwd` 重建（loop 永不 kill 会话）。
- **常驻空间**：一 bot 一常驻空间，`--space` 每轮恒传同一值（见 GLOSSARY「常驻空间」）；pane 已在提前返回、无跨空间挪 pane API。
- **换 kind／cwd＝人手动关 tab 后自然重建**（loop 永不 kill 会话）；换 `--target` 是约定外逃生门。
- **存量不迁移**：`hc` 无 rename；旧名会话 get-or-create 到自然结束，旧 idle tab 用户手动关，不为改名杀在跑的工作。
- **herdr 模板退居调用方侧持久配置仓库**：用时把启动命令抄出来字面传 `--launch`，loop 不感知模板、不自建配置文件。

## 会话起始 skill（工程纪律）

五个 skill 是**会话起始 skill**：`wayfinder`、`grill-with-docs`、`implement`、`implement-spec`、`prototype`。它们只能作为空会话的开场任务：若目标 `hc get` 的 `turn == 0`（尚未跑过任何轮次的全新空会话），脚本**自动豁免**，不带重置前置直接发（省去空等重置）；**刚创建/复活的新鲜会话视同 turn 0 豁免、不看终端 turn**（turn 是终端级累计计数，复活会话 turn>0 但会话是空的，ADR-0009）；若复用已有轮次的旧会话（`turn > 0` 或 `turn` 未知），则**必须带重置前置**（`--prestep "/clear"`、`"/new"` 或 `"/compact"`）先清目标执行者会话，且应在 Step 1 讨放行时一并把重置命令与推荐值带给用户确认；调用方自己的会话不动。出处是 `/ask-matt` 工作流（默认调用方已装 Matt 全套 skill）：连续性在工件里——地图 issue、GLOSSARY/ADR、票、handoff 文件——不在聊天里，清会话不丢东西。

- **调用独占一行**：放行提示词里，会话起始 skill 的斜杠命令写在行首（可带参数，如 `/wayfinder #7`）。脚本在 `hc get` 之后、写台账之前做机械检查：前置里没有重置命中且 `turn != 0`（或 `turn` 缺失）→ 写台账前拒发（`reset_required`，退出码 2，message 带当前 `turn` 值），零发送、放行 id 不消耗，补 `--prestep "/clear"` 同 id 重试；`turn == 0` 直接放行。
- **命令行单独单行一轮（ADR-0017，#61）**：Claude Code 把超体积或多行的粘贴折叠成 `[Pasted text #N +M lines]` 块，块内行首斜杠命令不展开（2.1.331 实证：UTF-16 码元 >800 或换行数 >2 即折叠，换行阈值随 pane 高度漂移）。机械闸比实证更严：提示词命中会话起始 skill 触发器且**归一化后 UTF-16 码元 >700 或含内部换行**（尾部换行不算；归一化＝CRLF/CR→`\n`、tab→4 空格），在 `hc get`/领养之前静态拒发（`split_required`，退出码 2，零发送零副作用，放行 id 不消耗）。**命令轮严格单行、只带短参数**（如 `/grill-with-docs #61`），长正文请用户重新放行、新 id 下一轮发；改文件为单行命令后同 id 重试。闸不分 agent kind、与前置命令独立；与 `reset_required` 双命中先报本错。
- **中途不触发**：清完以 `/grill-with-docs` 开场后，同会话接着跑 `to-spec`/`to-tickets` 不再清（ask-matt 的 Context hygiene：grill→spec→tickets 一个不间断窗口）；`tdd`、`code-review`、`retro` 等中途 skill、回答提问的普通回复、行文中提及（如「答完再跑 /implement」）都不触发。
- **prototype 的桥是 handoff**：旧会话写 handoff 文件，新会话以 `/prototype` 对着该文件开场。
- `compact` 也算重置（留摘要可接受）；拒发条件是前置里没有重置命中；选哪条命令仍按目标 agent 认哪个挑。
- 延伸纪律（ADR-0015，建议不是闸）：新任务首轮（见 GLOSSARY「新任务」）一律推荐前置重置（`--prestep "/clear"` 等），不限会话起始 skill——避免旧任务上下文渗进新任务；脚本机械拒发范围不变（仍只兜行首起始 skill＋turn>0＋前置无重置命中），普通任务新任务首轮不重置不被拒发。

## 运行形状（零配置）

loop 只有传话三职责：交回结果、呈报拍板、回传原话。识别回复内容的责任在调用方，脚本不调模型、不读学习数据：

- **无抽取后端**：不打 `LOOP_API_BASE/KEY/MODEL/MAX_TOKENS`、`LOOP_EXTRACT_BACKEND`，也没有 `--extract-timeout`/`--pi-model`；机器上不需要 `pi`。
- **无学习读写**：不打 `LOOP_LEARNING`/`LOOP_LEARNING_DIR`；脚本不产/不读学习案例与 few-shot。
- 装齐 `hc`＋`herdr-app`＋Python ≥ 3.10 即可跑，无任何配置面。

## 交付：后台跑＋完成通知

一轮最长约 3600 秒，脚本本身不调模型。用调用方自己的后台任务跑 dispatch、靠完成通知收结果。**单产物（ADR-0029 S2）**：dispatch 只写 `$TMPDIR/loop/runs/<放行id>.result.json`（封闭白名单结果＋发送诊断），不再生成 `.notify.json`。**读取契约收成单文件**：所有调用方都读 `result.json`（成功只 ok＋reply＋release_id，仅异常条件带 complete:false＋complete_reason；error 只 ok:false＋release_id＋error{kind,message,hints}），需要过程审计/回看读台账：

- **DS Bot（默认）**：`run_in_background` 跑 dispatch → job 完成通知唤醒 → 先读通知投影、需要细节再读 result/台账。
- **Grok Bot**：配 `LOOP_WEBHOOK_URL`＋`LOOP_WEBHOOK_SECRET`（示例见 `webhook.env.example`；也可把它们写进 `scripts/` 同级的 `webhook.env`，脚本自己读，进程环境变量优先），dispatch 完成时 POST **通知投影字节**（由 result 派生，去掉 `release_id` 与发送诊断）唤醒它 → 云端传话助手实际只取得 webhook 正文，需要过程审计/回看读台账。通知不再带 `target`：回传腿用你自己恒加载配置里写死的会话名字面量（ADR-0025）。
- **其他调用方**：仿 DS Bot（后台任务＋完成通知，同一读取契约）。

结果文件永远是交付事实源（过程事实源是台账）；webhook 只是通知，发失败不连累整轮：result 成功/关闭不记任何 webhook 键，只在失败时加 `webhook_error` 单字符串（HTTP 状态码如 `"HTTP 401"`，或 `"URLError:SSLEOFError"`；不含 URL/密钥），stderr 只打这个标签。发送诊断**只归 result**，不进 POST 正文。POST 正文只序列化一次，所有重试复用同一组字节。早期 error（非法放行 id 等未建立安全运行路径）不写结果文件，但 POST 正文仍是 error 三键投影。webhook POST 默认跟随本机系统代理：标准 `http_proxy`/`https_proxy` 显式配置时优先，否则读系统代理；系统例外表或 `no_proxy` 命中则直连（内网、localhost 不受影响）。选定出口对传输异常与 `HTTP 5xx` 最多试 3 次（退避 0.5s、1s），`4xx` 立刻失败不重不退，没有直连兜底。短超时包装器（`hc exec` 默认 60 秒/上限 600 秒、超时不够的 bash）会到点把 dispatch 连同子进程杀掉、留下 `phase=waiting` 台账——给不了足够超时就用上面的后台路径。

## 返回契约（每轮判读）

stdout 恰好一行 JSON，同一字符串写入 `$TMPDIR/loop/runs/<放行id>.result.json`（成功与 error 都写，逐字一致，是**最终交付**）；不再生成 `.notify.json`（ADR-0029 S2）。**通知投影**（ADR-0027 决定 4）是由 result 派生、作为 webhook POST 正文的唤醒载荷：成功恒带只 `ok`＋`reply` 两键；仅异常条件（`complete:false`）另带 `complete_reason`（列表、可多值并存，缺席＝完整且干净）；error 只 `ok:false`＋`error{kind,message,hints}`。`target`/`release_id`/`elapsed_s` 与全部抽取/学习字段不再随通知交付。`webhook_error` 发送诊断只在 result、不进 POST 正文。**result 封闭白名单**（ADR-0027 决定 5）：成功只 `ok`/`reply`/`release_id`，仅异常条件加 `complete:false`＋`complete_reason`；过程细节（phase、轮次标量、facts 部分状态、记录路径、前置部分状态）只进台账，路径由放行 id 推导。成功（退出码 0）的 result：

```json
{"ok": true, "reply": "<回复全文>", "release_id": "<放行id>"}
```

异常条件（回声异常/截断）另加 `"complete": false`＋`"complete_reason": [...]`；干净成功这两键缺席。

- `reply`：**回复全文**（ADR-0027）——剥掉回声后、从本轮提示词之后到断轮段末尾的逐字原文；TUI 状态行等杂物原样保留，脚本不过滤、不改写；不设上限、不截断。识别责任在你：自行判断要不要用户拍板、结论为何。
- `complete`/`complete_reason`：完整性标记，**仅异常条件出现**（缺席＝完整且干净）。`complete:false` 时 `complete_reason` 是列表、可多值并存，三个值：`echo_degraded`（回声剥离发散，reply 退回含回声行的段全文）、`whole_segment`（回声完全没命中，reply 退回整段回读、可能混旧轮）、`truncated`（回读触及 1000 行上限，开头可能已滚出范围——保守标记）。`complete:false` 不阻断投递、不新增 error，复核责任在调用方。折叠判据（ADR-0019）命中不再进值域，只写台账 `turn_fold_hits`（#149）。
- **过程细节只进台账**（`runs/<放行id>.json`，路径由放行 id 推导，ADR-0027 决定 5）：`phase`/`task_name`/`target`/`target_address`/`prestep`/`turn`/`status`/`chars`/`elapsed_s`/`prompt_sha256`/`anchor`，回读与断轮的 `echo_found`/`anchor_found`/`turn_cut_line`（1 起切点行号）/`turn_chars`/`turn_cut_layer`（断轮走的层：`aligned`／`anchor_fallback`／`whole`）/`turn_cut_skipped`（原文对齐实际跳过的行首装饰原文，按消耗次序）/`turn_fold_hits`（折叠判据命中行原文列表，未命中为空列表，#149）/`run_record`/`raw_record`/`turn_record`，以及全部 facts 部分状态（`launched`/`launch_sent`/`workspace`/`adopt_reason`/`pane_adopted`/`reset_skipped`/`display_name`/`display_name_warning`/`space`/`space_selected`/`space_landed`/`space_restore`）。这些不再随 result 交付，审计/回看读台账；部分状态（终端已建/启动已发/旧会话已死/pane 已落地/选中已还原）如实记。`turn` 是**终端级累计计数**（复活会话 turn>0 但会话空，ADR-0009）；`target` 恒为传入地址、`target_address` 为解析 t 号。记录文件：`runs/<放行id>.raw.md`（回读全文，最近 1000 行历史＋当前屏，含旧轮）、`runs/<放行id>.turn.md`（本轮原料，reply 的剥离输入；台账 `run_record`/`turn_record` 指它、`raw_record` 指 `.raw.md`）；`<id>.md` 不再写。前置部分状态看台账 phase 与 `prestep` 逐条记录（`command`、是否 `skipped`、`send`/`done_at` 收据）。
- `webhook_error`：仅 webhook 发送失败时出现（缺席＝正常或关闭），单字符串：HTTP 状态码（如 `"HTTP 401"`）或 `"URLError:SSLEOFError"`。由交付层追加进 result（封闭投影之外）；stderr 只打这个标签。

拿到结果整理成**选项卡**交给用户，原文不直接转给用户。**交回用户的形态**（调用方行为，脚本不参与判断）：

- 要用户拍板——需要选择、批准、补充，或你自己拿不准——就出选项卡，不要把整段回复丢给用户让他自己找问题；其余情况一句话说清结论与下一步。
- 选项标签直接标出推荐方：「执行侧推荐」「我的推荐」「（执行侧推荐，我不推荐）」等；没有推荐就明写「无推荐」。不得只写「推荐」二字，也不得替用户决定。
- 题干写清为什么问、不同选项的影响是什么；只写已核验的事实，未经验证的明写成假设。
- 用户已经答过、或本轮没有新内容的不重问、不重复汇报。
- 涉及界面的裁决，先展示实际画面再问，不凭记忆描述界面。
- 不替用户选择：选择权始终在用户，标出推荐方不等于代选。
- 不宣称读取了未读取的本机记录：通知只有 `ok`、`reply`、`complete`、`complete_reason`，或 `error{kind,message,hints}`；需要台账或原文时明说拿不到。
- 重复或无新内容保持安静，接受偶发重复通知导致重复交回一次的代价，不为此做强制对号与去重。
- `complete:false` 时按 `complete_reason` 如实呈报正文成色，不把混旧轮、含回声或截断的文本当干净正文交出。

失败（退出码 1；参数错误 2）的 result 返回 `{"ok": false, "release_id": "<放行id>", "error": {"kind", "message", "hints"}}`（已知完整性标记时另带 `complete`/`complete_reason`；过程细节看台账）；发 webhook 时只 POST `{"ok": false, "error": {"kind", "message", "hints"}}` 三键投影。kind 含义与调用方动作见 `REFERENCE.md`。监听只读随时可；仅报错时可直推（仍须放行）。

## 本地记录（`$TMPDIR/loop`，随 OS 临时清理）

- `releases/<放行id>.txt`：放行提示词（调用方写文件或 `--prompt-text` 落盘；dispatch 原文照发）。
- `runs/<放行id>.raw.md`：回读全文（审计，含被断轮切掉的旧轮）。
- `runs/<放行id>.turn.md`：本轮原料（断轮段，剥回声的输入；台账 `turn_record` 与 `run_record` 都指它）。
- `runs/<放行id>.json`：台账，先记账后发送；一个放行只跑一轮，每条前置与主任务各发送成功恰一次，台账存在即拒同 id 重发。台账记创建/复活/领养各 phase，失败带部分状态。
- `runs/<放行id>.result.json`：封闭白名单结果（最终交付）＋发送诊断（仅失败时 `webhook_error`）；过程审计/回看读台账；重发拒绝仍以台账为准。

记录与台账都随 OS 临时清理、不持久：事后审计与拒重发保护止于重启（放行 id 每次唯一，跨重启复用风险低）。要长期留存某轮，自行另存。

## 退役的学习数据

学习整线已退役（ADR-0027）：脚本不再读写学习数据。存量目录留置不删，可随时整目录清理：

```sh
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/matt-loop/learning/"
```

## 护栏

调用方要守的四条：**先放行，后调用**；**每轮必传 `--space`**（目标空间名/id，两态解析见「调用」、零匹配报错不建空间；落点意图是显式契约，不静默按 cwd 猜）；**复用旧会话（`turn > 0`）调会话起始 skill 必须带重置前置（`--prestep "/clear"` 等）**（见「会话起始 skill」，`turn == 0` 全新空会话与刚创建/复活的新鲜会话自动豁免，其余由脚本对行首调用机械兜底）；**创建参数（会话名、启动命令、cwd）、显示名（每轮贴出：同任务同名、新任务换名）、目标空间（`--space`）随放行一并贴出、一并授权**——loop 永不 kill 会话，换 kind／cwd 只由人在 herdr-app 手动关 tab。其余机械保证由脚本兜底，细节见 `REFERENCE.md`。

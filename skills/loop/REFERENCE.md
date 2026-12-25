# loop REFERENCE（按需查阅）

SKILL.md 的披露参考：只在对应分支才读。error kind 表在拿到 error 时查；机械保证是脚本兜底细节；发布前检查在把 `skills/loop/` 公开前跑。用词见根目录 `GLOSSARY.md`。

## error 返回契约

失败退出码 1；参数/配置类错误退出码 2（argparse 报错无 JSON；`reset_required`、`reset_forbidden`、`split_required`、`launch_required`、`display_name_required`、`bad_args` 是预检拒发，退出码 2、有 JSON）。result/stdout 字段契约见 SKILL.md「返回契约」。argparse 拒绝与 `python_too_old` 自举失败不走统一交付出口：前者无 JSON，后者只向 stdout 输出不含 `release_id` 的 error，不写结果文件、不发 webhook。统一交付出口的时序与例外见「通知投影与 webhook」。

过程细节与部分状态一律进台账（`runs/<放行id>.json`，路径由放行 id 推导）：`phase`/`task_name`/`target`/`target_address`/`prestep`/`turn`/`status`/`chars`/`elapsed_s`/`prompt_sha256`/`anchor`/`run_record`/`raw_record`/`turn_record`。前置部分状态逐条看台账 `prestep`（`command`、是否 `skipped`、`send`/`done_at` 收据，标明「前置已发／主任务未发」）；命名会话部分状态 `launched`（本轮已建终端）、`launch_sent`（启动命令已发）、`workspace`（`adopted`/`failed`）、`adopt_reason`（`app_closed`/`keep_error`/`no_pane`/`space_not_found`/`select_error`）、`pane_adopted`（pane 落地部分状态；keep 落地复核通过即报）、`reset_skipped`（新鲜会话被跳过的重置命令列表）；显示名 `display_name`（本轮传入显示名，尝试过 rename 就带）、`display_name_warning`（rename 失败告警，reason：`rename_error`/`rename_mismatch`/`no_tab`，不丢放行）；空间定位 `space`（本轮传入 `--space` 请求值）、`space_selected`（解析出的目标空间 id，解析成功才带）、`space_landed`（pane 实际落进的空间 id，落地复核通过才带）、`space_restore`（还原选中结果：`restored`/`user_switched`/`not_needed`/`failed`）；同名替换 `replace_intent`（旧名字/地址/app/状态/turn/时间）、`replace_kill`（`ok:true` 回执或 `ok:false` 的错误类别与 message）、`replace_finished_at`（观察到旧地址 finished 的时间）、`replace_new_address`（新建终端地址）、`replace_recheck`（复核发现的变化与观察）、`replace_error`（读数/等待失败）。已知完整性标记时（台账有 `complete` 键）result 另带 `complete`/`complete_reason`（回读后发生的错误不丢已判定的回读标记，只涉 `echo_degraded`／`whole_segment`／`truncated`）。

中途本地 IO 失败（磁盘满、权限变更、目录被清理等）由顶层兜底映射 `io_failed`：退出码恒 1，走与其他 error 相同的出口——尽力写终态台账（`error:<kind>`＋`failed_at`），再尝试 webhook、结果文件与 stdout；结果文件写失败降级到 stderr。hints 按台账是否已开（首版台账成功落盘）机械分两态：**未开**（runs 创建/首写失败）→放行 id 未消耗、环境修复后**同放行 id** 重试；**已开**→id 已消耗、部分状态如实带出、修复后**新放行 id**（同 id 重试撞 `duplicate_release`）。message 带操作（异常类名）＋路径＋`OSError` 原文。有现成语义的读取点不归 `io_failed`：发送前 sha 复核读提示词失败→`prompt_unreadable`。不重试、不缓冲补写；IO 失败只停本轮，不杀不重发目标会话。

## error kind 表

| kind | 含义 | 调用方动作 |
| --- | --- | --- |
| `python_too_old` | 解释器低于 3.10 且 uv 自举失败（uv 探不到或重 exec 失败） | 装 3.10+ 解释器，或装 uv（脚本自动经 `uv run --no-python-downloads` 重跑） |
| `duplicate_release` | 该放行 id 已有台账/落盘 | 查台账；重发须用户重新放行、新 id |
| `reset_required` | 提示词行首调用会话起始 skill、前置里没有重置命中（首词精确等于 `/clear`／`/new`／`/compact`，区分大小写、带参也算）且目标 `turn != 0`（或缺失）；在 `hc get`＋身份检查之后、写台账前拒发，零发送 | 补 `--prestep "/clear"`（或 `"/new"`／`"/compact"`，按目标 agent 认哪个挑）用**同一放行 id** 重试（id 不消耗）；闸无豁免旗标，用户要求「不清会话」不构成豁免——把具体重置命令（留上下文用 `/compact`）亮给用户确认，用户拒绝一切重置则停轮呈报；清单见 SKILL.md「会话起始 skill」，词法边界见下文 |
| `reset_forbidden` | 提示词行首命中中途 skill（`to-spec`／`to-tickets`，`/`、`$`、pi 的 `/skill:` 三前缀，词法边界同会话起始 skill）且任一 `--prestep` 首词精确等于 `/compact`／`/clear`／`/new`（区分大小写、带参也算）；`duplicate_release` 之后、`split_required` 之前静态拒发，零 herdr 调用、零发送（退出码 2，id 不消耗）；带 `--launch` 的新建/复活/替换轮同样拒发，无豁免 | 去掉重置前置后用**同一放行 id** 重试；`to-spec`／`to-tickets` 须延续当前窗口，窗口将满时停下呈报用户（ADR-0004）。残留边界：先单独发一轮重置、再发不带前置的中途 skill，静态闸看不到；正文内嵌重置不扫——识别责任在调用方 |
| `split_required` | 提示词行首命中会话起始 skill 且归一化 UTF-16 码元 >700 或含内部换行（尾部换行不算；归一化＝CRLF/CR→`\n`、tab→4 空格）；三种前缀共用 loop 发送上限；`hc get`/领养前静态拒发，零发送零副作用（退出码 2，id 不消耗） | 改提示词文件为单行命令（只带短参数）用**同一放行 id** 重试；长正文请用户重新放行、新 id 下一轮发；纪律见 SKILL.md「会话起始 skill」 |
| `bad_args` | `--webhook env` 凭据缺失或非法（见「通知投影与 webhook」）。其他静态旗标错误包括 `--launch`/`--cwd` 单传（须成对）；创建时 `--target` 不是合法会话名（1–32 位 a-z0-9-_，t 号保留；replace 同样要求 `--target` 是合法会话名，t 号不可）；`--display-name` 非法（空、超 64 字符、含换行或控制字符）；`--space` 空/纯空白、名重名命中多个空间（`--space` 缺失由 argparse 拒，无 JSON）；`--prestep` 空/纯空白、含换行、去空白后不以 `/` 开头；`--prompt-file` 与 `--prompt-text` 同传（二选一；都不传由 argparse 拒，无 JSON）。写台账前拒发（退出码 2，id 不消耗；名重名在领养解析时发现，预检路径同样零发送、id 不消耗） | 修复凭据映射或改正旗标后用同一放行 id 重试；`--target` 推荐传会话名（成品字面量、照抄不拼装） |
| `launch_required` | 目标 not_found/finished/空闲 shell，需创建/复活却没传 `--launch`（＋`--cwd`）；写台账前拒发，零发送（退出码 2，id 不消耗） | 补 `--launch <shell 启动命令> --cwd <目录>` 用**同一放行 id** 重试；创建参数须随放行一并贴出（SKILL.md） |
| `display_name_required` | 创建/复活新鲜路径缺 `--display-name`；写台账前拒发，零发送（退出码 2，id 不消耗） | 补 `--display-name <显示名>` 用**同一放行 id** 重试；显示名须随放行一并贴出（SKILL.md） |
| `session_occupied` | 同名 live 终端占位：无 `loop=1` 标签、herdr 认不出前台（非 shell 但 `status.app` 为空，message 明说「herdr 认不出这个前台程序」），或前台 shell 但 `status` 非 null；message 呈报占位者地址/前台/turn/状态，不建不 kill、零发送、id 不消耗 | 呈报占位者给用户；请用户在 herdr-app 手动关 tab 后重试（下一轮 finished→创建），或换 `--target` 到另一命名会话；除 ADR-0031 的同名空闲替换外，loop 不 kill 会话 |
| `replace_failed` | 同名空闲替换的关闭步骤失败或结果不明（退出码 1）：`hc kill` 报错、超时、回执丢失/异常、限时内无法确认旧地址 finished。message 带旧地址、失败步骤、原始错误类别（如有）与最后观测；整轮停、零创建。台账 `replace_intent`/`replace_kill`/`replace_error` 可追查已尝试的关闭 | 核对旧终端现状；换**新放行 id** 重新发起（同 id 已开账消耗）。旧终端可能仍 live，不要按「已关闭」继续 |
| `adopt_failed` | 领养失败，恒可见不变量破缺：`adopt_reason` 为 `app_closed`（herdr-app 没开/不可达）/`keep_error`（keep 写步失败）/`no_pane`（keep 后轮询窗口耗尽仍无 pane）/`space_not_found`（`--space` 名/id 在 ls 里找不到，或命中空间缺 id；零匹配不自动建空间）/`select_error`（space.select 失败或复核选中不符，keep 未发；复核不符时先走还原护栏，select 已生效也不把焦点留在目标空间）。**创建路径**：保留已建终端、台账 `launched:true`/`target_address`/`workspace:"failed"`、放行 id 消耗；**既有路径预检**：零发送、id 不消耗 | 创建路径：开 app 后**新放行 id** 重试走既有路径补领养修复；预检路径：开 app 后**同 id** 重试。`space_not_found`：核对目标空间名/id；零匹配不自动建空间，新机器先手动建一次目标空间。部分状态（pane 已落地/选中已还原）如实报 |
| `launch_failed` | 创建/替换/复活失败：hc run 失败（含 `name_taken` 并发竞态映射）、打标签失败、启动命令发送失败、等 shell/等 agent 超时或终端死亡；台账带部分状态（`launched`/`launch_sent`）。创建路径等就绪在领养之后，超时/死亡同样带台账 `workspace:"adopted"`/`pane_adopted:true`（会话已可见）。替换轮的 message 另说明「旧终端已关」及「新终端是否已建」 | 告知用户；经放行后另起一轮。`name_taken`＝同名 live 终端存在，不接管抢名者；创建路径不建不 kill |
| `not_idle` | 预检不过，未发送；替换路径在开账后、kill 前复核发现变化也抛 `not_idle`（零 kill，id 已消耗） | 整理成选项卡告知用户 |
| `send_refused` | 前置或主任务 hc 拒发且 done 补发不适用或仍失败；看台账 `prestep` 逐条收据判断哪些前置已发 | 同上 |
| `dialog_blocked` | 目标停在弹框（审批/提问/认证）。Codex 工作树选择框中光标指向第 2 项、回车后仍见该框，两种情况也报此错。创建路径等 agent 就绪时卡弹框：领养先于等就绪，会话已可见（台账 `workspace:"adopted"`＋`pane_adopted:true`），主任务未发、放行 id 消耗 | 告知用户去目标屏幕前处理（会话已可见于 herdr-app 目标空间）；不再按键、不代答；处理后用**新放行 id** 重新发起（走既有路径） |
| `timeout` | 墙钟到点（前置或主任务），目标仍未落定 | 告知用户；前置超时则主任务未发、原文未取回 |
| `not_started` / `target_exited` / `target_error` | 发出后未开工 / 程序退出 / 自报 error | 告知用户 |
| `missing_tool` | `hc` 在 PATH 与常见目录都找不到 | 安装 herdr 或修 PATH；装好后同 id 重试 |
| `tool_timeout` | `hc` 子进程超过护栏未退出 | 目标或模型可能挂起；本轮已停止，未再发送任何内容 |
| `io_failed` | 中途本地 IO 失败：runs 目录创建、台账 open＋中途写、回读原料/本轮原料落盘等整类 `OSError` 顶层兜底；退出码恒 1，message 带操作＋路径＋原文。hints 按台账已开与否分两态（未开→id 未消耗；已开→id 已消耗、部分状态如实带出） | 修本机环境（磁盘空间/权限/目录），**不是去目标屏幕前查看**；台账未开→环境修复后**同一放行 id** 重试，已开→修复后**新放行 id** 重新放行（同 id 重试撞 `duplicate_release`） |

**无完整性硬闸**。`complete:false` 不阻断投递、不新增 error，复核责任在调用方；三值含义见 SKILL.md「返回契约」。hc read 自报的 `complete` 字段只记台账、不作判据。

折叠判据命中不进 result／通知，只写台账诊断键 `turn_fold_hits`（命中行原文列表，未命中为空列表）：判据只查**本轮原料**（与提示词行去首尾空白后精确相同的回声行不参与），只认 claude 实证形态、两独立分支：① 去前导空白后行首 `… +N lines`（… 恒 U+2026，允许 `(~K KB)` 等后缀与单数 `+1 line`）；② 行内含 `ctrl+o to expand`（覆盖 `› Message from @X (…)` 与 `⎿ Backgrounded agent (…)` 形态）。旧轮已折叠内容不误报本轮；锚点找不到而整段使用时，本轮原料就是全部回读，旧轮折叠仍可命中——如实进台账。判据只覆盖 claude code 2.1.331 实证形态，其他 kind（grok「首行 + …」、qwen 等）与键位重映射场景可能漏检，不为未实证形态加猜测性判据。命中是工具块折叠（不可恢复、不影响回复正文），故不产 result 标记、不阻断投递。

## 机械保证（脚本兜底，调用方无需自查）

### 发送与前置

原文照发、每条前置与主任务各发送成功恰一次（被拒后的复核补发仍算同一次）、永不 `--force`、sha256 记账（只进台账）。等待常量固定、无覆盖口：主任务墙钟 21600 秒（6 小时，发送成功起计），所有前置共用另一个 21600 秒（6 小时）截止，check-in 180 秒，落定静置复核 10 秒 × 2 次。前置命令可重复、按序、字面透传，与主任务共用同一发送门，任一步发不出即整轮停。前置不落 run_record；新鲜会话逐条跳过重置命中（台账 `reset_skipped` 只记被跳过的命令、`prestep` 逐条记字面命令），其余前置（如 `/model`）照跑；`/model` 不能替代重置。启动命令是命令不是提示词：不落 run_record，占前置发送槽。

**Codex 工作树选择框（#201）**。推荐 `--prestep "/clear"`。Codex 0.178 在 Git 仓库执行 `/new` 时可能弹框，`/new` 仍按原文发送。前置落定复核时，若 `hc get` 报 `status.app=codex` 且状态为 idle/done，脚本只读当前屏（`hc read --lines 0`）。仅当同一屏同时包含 `Where should the new conversation run?`、`Use current Git worktree` 和 `Create new Git worktree`（第三处也接受 `git`）时，才认定为该框。若光标 `›` 指向第 2 项，直接报 `dialog_blocked`，不按键。光标在第 1 项或不可见时，用 `hc keys <target> enter` 选默认第 1 项，留在当前工作树。每条前置至多按一次，沿用原截止时间重新做两次静置复核。若再见该框，报 `dialog_blocked`。按键命令失败报 `hc_failed`，进程和输出错误保留原错误类型。上述错误均停轮，不发后续前置或主任务。其他场景不用 `hc keys`，状态为 blocked 时仍直接停轮。

查询护栏分两档：前置落定阶段（`wait_for_reset` 的 `hc get`、`reset_settle` 的 `hc get`／`hc read`）用 1800 秒；其余即时查询（主任务等待、创建就绪、发送被拒后的复核、领养、keep、rename 等）仍是 30 秒。理由：`/compact` 压缩期间查询可能长时间不返回，30 秒即时查询护栏会把一次慢查询误判成「目标或模型挂起」并停轮（#192）；超过 1800 秒仍立即停轮、不重试。查询护栏与墙钟仍是两个独立失败面：落定复核在复核入口（静置前）、每次静置后与每次查询返回后检查截止，到点即停止推进（不再复核、不再发下一条前置、不再发主任务、不再判成功）；在途查询允许自己返回，故实际停轮可能晚于 6 小时（最多一次查询护栏），**不承诺严格 6 小时上限**。

这两段截止不含创建、回读、webhook 重试及调度等开销，也不是整个进程的固定总超时。短超时包装器可能提前杀死 dispatch 及子进程、留下 `phase=waiting` 台账；该 phase 不能证明进程仍活着。独立后台与前台退路的选择、回合纪律和时长要求见 SKILL.md「交付」。

### 回读·断轮·剥回声

主任务落定后 `hc read --lines 1000` 回读最近 1000 行拼接历史＋当前屏（hc stitched 历史上限）。**超过 1000 行历史的回复开头仍不可得**，回读全文不等于无限完整历史，回复全文也不提供超出该范围的保证（如实声明，不自动滚动/按键/补发），触及上限标 `truncated`。回读全文逐字落 `.raw.md`（审计，含旧轮）；再按锚点（提示词第一个非空行前 24 字符，匹配沿用字面＋去空白折叠容错）做一次确定性**断轮**（两层）：干净层取「含锚点、且从该行起逐行归一能完整消耗整条提示词（原文对齐，允许不含字母且 ≤32 归一字符的行首装饰跳过）」的最后一行往后切——回复正文只引用锚点、不含全文时对齐失败，不误切回复开头；干净层全不命中时退化为含锚点的最后一行（剥回声判 `echo_degraded`），锚点完全找不到则整段使用；选中的回声行保留在段内。断轮是机械步，不用模型判轮次边界、不按回复长度/句首形态猜完整性、不因断轮失败新增错误。本轮段逐字落 `.turn.md`。台账 `raw_record` 指回读全文、`turn_record` 与 `run_record` 都指本轮原料 `.turn.md`；台账记 `echo_found`（是否找到锚点并切片）、`anchor_found`、`turn_cut_line`（1 起切点行号）、`turn_chars`（本轮段字符数）、`turn_cut_layer`（断轮走的层：`aligned`／`anchor_fallback`／`whole`）、`turn_cut_skipped`（原文对齐实际跳过的行首装饰原文，按消耗次序，供换 TUI 时排障）、`turn_fold_hits`；整段使用时 `echo_found:false`、切点 1、字符数＝全文；锚点命中只进台账，不阻断。

剥回声：从断轮切点起以**原文对齐**消耗回声——段首逐行去空白归一后与提示词归一文本做前缀匹配，首行与续行同规则跳过行首装饰（不得含字母、≤32 归一字符；不认任何渲染符号），消耗回声及其软换行续行，提示词被完整消耗后首个不匹配行即回复首行；**「提示词归一文本被完整消耗才算干净」**（行粒度：跳过装饰后该行剩余全部归一文本须为提示词前缀）。干净时 reply 为逐字原文、`complete_reason` 缺席；回声未命中→整段＋`whole_segment`；剥离发散→不猜，退回含回声行的段全文＋`echo_degraded`。行尾装饰（右边框等）scope 外，遇到即诚实降级。reply 不设上限、不截断、不过滤 TUI 杂物。

### 命名会话 get-or-create

`--target` 推荐传会话名（一名一 live，herdr 原生保证；名字恒解析到最新 live 终端），台账 `target` 恒为传入地址、另报 `target_address`（解析 t 号）。预检分流一律 `hc get`（不用 `hc ls` 的 `agent` 派生字段）：**not_found/finished→创建**（finished 同名重建、旧条目按 t 号留审计）；**live＋四闸（live、`loop=1` 标签、`status.app` 非空、状态 idle/done）＋本轮带 `--launch`→替换**（关旧、确认 finished、同名重建；不比对程序名）；**live＋loop 标签＋前台非 shell＋`status.app` 非空（未带 `--launch`）→既有路径**（核 pane/补领养→idle 核对→发送）；**live＋空闲 shell（前台 shell＋status null）＋loop 标签符→复活**（同样过预检 pane 闸）；**live＋无 loop 标签／herdr 认不出前台（`status.app` 为空）／shell 异常态→`session_occupied`** 停轮呈报（地址/前台/turn/状态；认不出前台时文案明说「herdr 认不出这个前台程序」，不静默拒发），不建不 kill。身份判据：`loop=1` 标签＋`hc get` 的 `status.app` 非空即认；新增 agent 的前置条件是 herdr 认得出它（自报 `status.app`）。标签绑定：创建成功即打 `loop=1`；无标签同名终端拒收编。创建序列（单形态 shell 包装，无直接起 agent 分支）：`hc run --bg --keep --no-parent --name <名字> --cwd <目录> -- zsh -l`（`--no-parent` 无父链、独立于调用方终端，调用方背景终端退出/被杀不连带杀会话，跨轮持久）→ 打标签 → 等 shell 就绪 → 裸 send 启动命令（shell 不报 idle，不带 `--if`）→ **领养（先于等就绪）** → 等 agent 就绪（前台非 shell 且 idle/done）→ 主任务。等就绪卡弹框（登录/授权/网络）：会话已领养可见，整轮停、主任务不发，台账 `workspace:"adopted"`＋`error=dialog_blocked`、放行 id 消耗，用户处理后新 id 走既有路径重试。复活序列：预检 pane 闸（写台账前，与既有路径同级）→ 不 run、不重写标签，send 启动命令 → 等就绪 → 主任务（名字/cwd/终端级历史不动）。`--launch` 永远只收 shell 命令字符串、字面透传、零映射。`--launch`/`--cwd` 成对必填无默认；需创建/复活缺参→`launch_required`（退出码 2、零发送、id 不消耗、补参同 id 重试）。并发创建竞态由 herdr `name_taken` 仲裁、映射 `launch_failed`，脚本不做第二套一名一 live 实现。除 ADR-0031 的同名空闲替换外 loop 不 kill 会话：仅为换 cwd 仍由人在 herdr-app 手动关 tab，下一轮 finished→创建自然重建。

同名空闲替换（ADR-0031，`replace_failed`）：分流满足四闸后，写台账前先验 `--launch`/`--cwd` 成对、`--display-name`、herdr-app 可达与 `--space` 可解析（失败零关闭零创建零发送、id 不消耗）。开账后先落 `replace_intent`，紧邻 kill 前再 `hc get` 旧地址核对地址/名字绑定/live/标签/前台 app/idle-done/turn，任一变化即停轮（`not_idle`，不 kill；自然结束也算变化）。kill 绑定旧地址、一轮至多一次；回执成功后只对旧地址做**有界只读等待**（固定约 5 秒、轮询 0.5 秒）确认 finished，超时/读取失败/回执异常均报 `replace_failed`（退出码 1，零创建）。确认 finished 后只调一次现有创建流程；`name_taken` 沿用 `launch_failed` 且不接管抢名者。创建拿到新地址后，打标签/等 shell/发启动命令/领养/前置/主任务/回读一律绑定该地址。

### 领养与空间定位

命名会话恒有 herdr-app pane，进不了即整轮 `adopt_failed` 报错、不降级 headless。所有 herdr-app 调用经单一 `app_json` 函数（镜像 `hc_json` 形状：子进程＋JSON＋超时＋错误映射，可注入桩点）；app 存活探测用 `herdr-app status` 退出码，**绝不用裸 `herdr-app`**（会打开窗口）。序列：status 探测 → 只读 `ls` 核 pane → 缺则 `do terminal.keep`（参数 terminal＋可选 `place`；`place` 语义是 `tab`(默认)/`right`/`down`——相对焦点 pane 的位置，**非空间定位**；无 pane 终端一律落进 herdr-app **当前选中的空间**）→ **带超时轮询** `ls` 复核 pane 落地（keep 后台异步落地，单次 ls 会跑在落地前误判 `no_pane`；窗口内反复只读 ls，pane 出现即成功、窗口耗尽才报 `no_pane`；窗口 30s、间隔 2s，固定常量无覆盖口；keep 真失败仍窗口耗尽后如实报）。目标空间按 `--space` 两态解析（见 SKILL.md「调用」），零匹配即报错、不建空间；keep 后轮询 ls 复核 pane 落地即成功，领养任一步失败 `adopt_failed` 带部分状态（pane 可能已落地，如实报）。**创建路径**领养在写台账后、启动命令发出即跑（先于等 agent 就绪）：失败保留已建终端、`launched:true`/`target_address`/`workspace:"failed"`＋原因、放行 id 消耗，开 app 后新 id 重试走既有路径修复；**既有路径**每轮预检（写台账前）核 pane、缺则补领养（park 等漂移自愈），失败零发送、id 不消耗、同 id 重试（与 `not_idle` 同级）。关 tab＝杀终端，走 finished→重建。

空间定位：`--space` **必传**（所有调用，argparse `required=True`，缺失 argparse 拒、无 JSON），把 keep 落点意图变成每轮显式契约——多空间可共享同一 folder，落点不能从 cwd 推。只在**需要 keep**（pane 缺）时生效；pane 已在 adopt 提前返回（不 select、不挪 pane）。两态解析对着领养已取的 `ls`，匹配归一纯函数 `parse_space`（唯一实现）：`sp` 前缀→**id** 直配（不存在→`space_not_found`）；其余→**名**（唯一匹配；重名→`bad_args` 退出码 2、id 不消耗；不存在→`space_not_found`）。零匹配即报错，**不建空间**（新机器先手动建一次目标空间）；`/` 或 `~` 开头的值按名解析。`--space` 与 `--cwd` 独立（空间 folder 未必等于终端 cwd）。序列：目标≠当前 shown 才 `space.select {"id"}` → `status` 复核选中（命令成功不算数；不符→先走还原护栏再 `select_error`，keep 不发——select 可能已生效只是复核抖动，焦点不滞留目标空间）；目标==shown 不 select（`space_restore:"not_needed"`）→ keep → 轮询 `ls` 复核 pane＋记 pane 所在空间（keep 异步落地，窗口内选中被切走时 pane 会落进别的空间：`space_landed` 如实报）→ **还原选中**。还原竞态护栏：还原前只读 `status` 核当前选中——仍是目标空间（用户没接管）才还原回原选中；用户已切走即跳过（`space_restore:"user_switched"`），绝不抢回用户的视图；keep 失败路径（keep_error/no_pane）也经 finally 还原。还原失败只记 `space_restore:"failed"`，不丢放行，pane 落地仍是硬闸。台账 `space` 回显请求值（含空串 `bad_args`）、`space_selected` 解析 id、`space_landed` 实际落点空间 id、`space_restore` 还原结果。

### 显示名

落地时序：领养复核 pane 落地后、前置/主任务发送前，`find_tab_id` 拿 tab id → `tab.rename` → `ls` 复核 `tab.name == 显示名`（命令成功不算数）；台账 `naming` phase。脚本不派生、不拼接、不理解显示名，只机械校验＋落地（校验边界与必传范围见 SKILL.md「调用」）。**失败降级告警不丢放行**：rename 失败/复核不符/无 tab → 台账 `display_name_warning`（reason：`rename_error`/`rename_mismatch`/`no_tab`），主流程继续，选项卡如实呈报；pane 落地仍是硬闸（`adopt_failed` 不变）。台账 `display_name` 回显本轮传入值（未传则无）。**不写 summary 标签**：机器可读靠自动跟随 tab 名的 `where` 标签。

### 预检顺序

预检顺序：`duplicate_release` → `reset_forbidden` → `split_required`（两者静态，先于工具查找）→ 分流（`hc get`，含身份判据）→ `launch_required` → `display_name_required` → 核 pane/补领养（既有/复活路径）＋app/`--space` 预检（替换路径），均写台账前 → 会话起始 skill 纪律（创建/替换/复活视同 turn 0 豁免）→ 写台账 → 前置 → 主任务。台账 launch/adopt/naming 各 phase（等 shell、发启动、等 agent、领养中、设显示名各步），失败部分状态进台账。

### 会话起始 skill 纪律

- **行首调用**：任一行开头允许空格或 tab，随后是 `/`、`$` 或 pi 的 `/skill:` 紧贴 SKILL.md 清单中的名字，区分大小写。斜杠调用的名字后须为行尾或非词字符且非连字符，所以 `/wayfinder#7` 命中，`/implement-foo` 不命中。美元调用与 pi 的 `/skill:` 调用名字后须为行尾、空格或 tab，所以 `$implement-spec 182`、`/skill:implement-spec 182` 命中，`$wayfinder#7`、`$implement.sh`、`$implementing`、`$Implement`、`/skill:to-spec.md`、`/skill:wayfinder#7`、`/skill:implement-spec-x`、`/skills:to-spec` 不命中。行中提及不触发。首处命中决定报错的前缀、完整名字与行号。
- **静态形态闸**：三种调用均将 CRLF/CR 归一为 LF、tab 展为 4 空格，按归一化全文计 UTF-16 码元（含尾部换行）。超过 700 码元，或去掉所有尾部 LF 后仍含换行，报 `split_required`。此检查在 `duplicate_release` 之后、工具查找与 `hc get` 之前，零 herdr 调用；对新鲜会话和带重置前置的调用同样生效。700 码元单行可通过形态闸。
- **重置闸**：目标身份、状态与分流检查通过后，创建、替换、复活轮或精确整数 `turn == 0` 的会话直接放行。其他会话须有已放行的重置前置（首词精确等于 `/new`、`/clear` 或 `/compact`，区分大小写，可带参数）；否则写台账前报 `reset_required`，消息带实际调用、行号和当前 turn，零发送、id 不消耗。两道闸双命中先报 `split_required`。调用方按目标选择前缀与重置命令，脚本逐字发送。`/compact` 留摘要也算重置。中途 skill 复用旧会话时请省略重置前置，以保留会话上下文。
- **中途 skill 禁重置（#188）**：`to-spec`／`to-tickets` 不在会话起始清单内，不触发 `reset_required`；但无论目标 turn 多少、是否带 `--launch`，只要行首命中且前置含重置命中（`/compact`、`/clear`、`/new`，含带参）就报 `reset_forbidden`，位置在 `duplicate_release` 之后、`split_required` 之前。`/compact` 在会话起始 skill 场景仍是合规重置（留摘要可接受），在 `to-spec`／`to-tickets` 窗口内一并禁止；ask-matt smart-zone 的压缩出口在本工作流不适用，窗口将满时停下呈报用户。闸窄（只认 `to-spec`／`to-tickets`）而纪律宽（`tdd`、`code-review`、`retro` 等其他中途 skill 同样不得清会话或带重置前置），见 ADR-0004。残留边界：先单独发一轮重置、再发不带前置的中途 skill，静态闸看不到「上一轮压缩过」；提示词正文内嵌的重置命令行也不扫。不引入跨轮状态或正文扫描。

### 发送门

首发只 `--if idle`；被拒（`status_mismatch`，零字节进入，不算重发）后 `hc get` 复核确认 `done`，补发前再核一次非 working/blocked，才不带 `--if` 补发一次；仍失败即 error。

### 通知投影与 webhook

`--webhook` 只接受 `off` 与 `env`，其他值由 argparse 拒绝（退出码 2，无 JSON）。默认 `off`，即使父进程有完整凭据也跳过通知。任何模式都不读取本机凭据文件。

显式传 `--webhook env` 时，CLI 在进入管线前一次性读取本轮进程的 `LOOP_WEBHOOK_URL` 与 `LOOP_WEBHOOK_SECRET`。两项都须非空、非纯空白、不含控制字符，按原值使用，不自动裁剪。URL 须为有效的 HTTP 或 HTTPS 绝对地址，包含主机，端口如有须合法。推荐 HTTPS，HTTP 会明文传输凭据和通知。预检不探测网络或鉴权。两项变量都从 `hc` 和 `herdr-app` 子进程环境移除。

凭据无效时，stdout 返回脱敏 `bad_args` JSON，退出码 2。此时未调用 herdr、未写台账或结果文件，也不 POST 错误通知。修复后可复用未消耗的放行 id。凭据通过预检后，本轮通知与重试共用该快照。

投影字段契约见 SKILL.md「返回契约」。统一交付出口先从**内存中的 result** 派生 POST 正文（去掉 `release_id` 与发送诊断），逐字来自本轮结果、不补造；只序列化一次，所有重试复用同一组字节。启用 webhook 时的时序是 **POST → 必要重试 → 写 result → stdout**；关闭时跳过 POST。由结果派生不等于结果文件先落盘，webhook 唤醒时文件可能还不存在。`webhook_error` 是 POST 后才产生的发送诊断，**只归 result**，绝不进 POST 正文；stderr 只打这个标签。

结果文件直接写入、非原子替换，文件出现不等于写完。进入统一交付出口的早期 error（如非法放行 id，未建立安全运行路径）不写文件，但 webhook 启用时仍 POST error 投影；结果文件写失败只在 stderr 记诊断，stdout 仍可能输出结果；进程被杀或输出异常也可能没有可用结果。同 id 可重试时，前次已写结果、本次在建立安全路径前退出或未能覆盖文件，可能残留旧结果（如 `split_required` 后同 id 重试遇到早期 `bad_args`）。成功写入时文件与 stdout 的 JSON 逐字一致。读取时机与调用方处理见 SKILL.md「交付」。

进入统一交付出口时，启用 webhook 即 POST 通知投影字节（成功或 error），鉴权走 `Authorization: Bearer <密钥>`，不进日志、不进 stdout，单次 ~10 秒超时。凭据来源与发送失败的处理见 SKILL.md「交付」及「返回契约」。

webhook 出网默认跟随本机系统代理：标准 `http_proxy`/`https_proxy` 显式配置时优先；否则读系统代理（macOS SystemConfiguration）；系统例外表或 `no_proxy` 命中则直连；都没配直连；探测失败按直连处理。不能用 `getproxies()` 直接判——只设了 `no_proxy` 或非标准 `*_proxy`（如 `JEV_UPSTREAM_PROXY`）时它也返回非空字典，却没有任何 http/https 键，urllib 实际会直连。选定出口对传输层异常与 `HTTP 5xx` 最多试 3 次（首发＋2 次重试，退避 `2s`、`6s`）；任何 `3xx` 均不跟随重定向、不重试，只记录状态码标签（如 `HTTP 302`），不输出 `Location`。`4xx` 立刻失败、不重试。没有直连兜底。该策略只作用于 webhook POST，不改进程全局代理、不关证书校验。

### 工具定位

`hc` 必需。先 `shutil.which`（尊重显式 PATH），找不到再探 `~/.local/bin`、`/opt/homebrew/bin`、`/usr/local/bin`、nvm node bin（`~/.nvm/versions/node/*/bin`）；后台 job 缺 PATH 也能起，探不到才报 `missing_tool`。`uv` 不每轮要求，只在解释器 `<3.10` 的自举路径里探（探不到报 `python_too_old`）。调用方 `python3` 直跑即可：版本门 `>=3.10` 直跑，`<3.10` 由 `handle_old_python` 探 uv 并 `os.execv` 经 `uv run --no-python-downloads` 自举重跑（env `LOOP_UV_REEXEC` 防循环），uv 是内部兜底，调用方不用管 PATH。

## 发布前检查

把 `skills/loop/` 公开到 GitHub 前，在仓库根目录跑一遍。第一行的 `-e` 里补上你环境里的机器名、主机名、内网域名、私有组织名、用户名；第二行是通用模式，直接可跑：

```bash
grep -rniE -e '<机器名>' -e '<主机名>' -e '<内网域名>' -e '<组织名>' -e '<用户名>' skills/loop/
grep -rnE '/Users/|/home/|[[:space:]](10|127)\.[0-9]+\.[0-9]+\.[0-9]+|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.' skills/loop/
```

命中即改：机器名、主机名换通用表述，绝对路径换占位符（`<工作目录>`、`<放行id>`），会话地址、账号一律不写。`herdr`、`hc` 这类公开产品名可以保留。扫描命令自身的模式串会命中自己，属预期误报。

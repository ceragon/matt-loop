#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""dispatch.py — loop skill 的分发脚本（ADR-0002，方案 C；ADR-0027 收窄为纯传话工具）。

运行方式：python3 scripts/dispatch.py …（脚本自带版本门：>=3.10 直跑；<3.10
自动经 uv run --no-python-downloads 用机器上已有的 3.10+ 解释器重跑，不下载。）

机械活：读放行提示词 → 核对目标 → hc send --if idle → hc wait 循环 →
hc read（回读最近 1000 行历史＋当前屏，ADR-0013）→ 断轮切出本轮段 → 完整性检查
→ 回读全文落盘 .raw.md＋本轮原料落盘 .turn.md → 剥掉回声得到回复全文（reply，
ADR-0027）→ 合并成一行 JSON。**全程不调模型**：识别责任在调用方；TUI 杂物原样
保留、脚本不过滤、不截断。异常直接返回 error（退出码非零）。只用 Python 标准库。

机械保证（不靠提示词）：
  - 原文照发：主任务提示词（--prompt-file 文件内容或 --prompt-text 内联原文，二选一）
    一字不改地作为 hc send 的位置参数；内联原文先逐字落盘到 releases/<放行id>.txt。
  - 前置命令（--prestep，可重复、按序逐条发，ADR-0029 S3）：放行一并授权全部前置＋
    主任务；每条先发字面斜杠命令、等落定（idle/done + 屏幕静置）再发下一条，最后主任务。
    等价写法 --prestep "/clear"、"/new"、"/compact"、"/model <名字>"；名字原样透传、
    不核实生效、不预读跳过、不按 agent 映射。受理期三条机械校验（空/纯空白、含换行、
    去空白后首字符非 /）报 bad_args。
  - 命名会话 get-or-create（ADR-0009）：--target 推荐传会话名（一名一 live 终端，名字恒解析
    到最新 live）。预检 hc get 分流：not_found/finished→创建（hc run --bg --keep --no-parent
    --name --cwd -- zsh -l 单形态 shell 包装，--no-parent 无父链、独立于调用方终端（#46，
    调用方背景终端退出不连带杀）→打 loop=1 标签→等 shell 就绪→裸 send --launch
    启动命令→领养（先于等就绪，#46）→等 agent 就绪）；live＋空闲 shell＋loop 标签→复活
    （原地重发启动命令，名字/cwd/终端级历史不动）；live 身份判据＝loop=1＋hc get 的
    status.app 非空（不区分 agent kind，认不出前台明文呈报）；其余→session_occupied 停轮
    呈报，不建不 kill。除 ADR-0031 的同名空闲替换外 loop 不 kill 会话：带
    `--launch` 且同名 live 终端满足四闸（live、`loop=1`、`status.app` 非空、
    idle/done）时，先关旧、确认 finished 再同名重建（不比对程序名）；仅为换 cwd
    仍由人在 herdr-app 手动关 tab。
    --launch 字面透传 shell 命令、
    --cwd 显式给目录（二者成对必填、无默认、脚本零映射）；需创建/复活却没传→launch_required
    （退出码 2、零发送、id 不消耗、补参同 id 重试）。启动命令是命令不是提示词：不抽取、不落
    run_record，占前置发送槽。换 kind／cwd＝由人在 herdr-app 手动关 tab 后自然重建
    （--switch-agent 已移除）。
  - 恒可见（领养，ADR-0009）：命名会话恒有 herdr-app pane。创建路径启动命令发出即领养
    （先于等 agent 就绪，#46：卡登录/授权/网络弹框也先可见，就绪失败另报状态不影响可见性）、
    既有/复活路径每轮预检（写台账前）经单一 app_json 咽喉：herdr-app status 探测（绝不用裸
    herdr-app，它会开窗）→只读 ls 核 pane→缺则按 --space 两态解析目标空间→
    do terminal.keep→ls 复核落地。进不了即 adopt_failed 整轮报错、不降级 headless：
    创建路径保留已建终端、id 消耗；预检路径零发送、id 不消耗。app 没开时所有轮次停摆
    （已接受的代价）。
  - 空间定位（--space 必传，ADR-0011；ADR-0029 S5 收窄为名/id 两态）：keep 无空间定位
    参数（place 只管相对焦点 pane 位置），无 pane 终端落进当前选中空间。--space 两态解析
    归一纯函数 parse_space（#70，唯一匹配实现）：sp 前缀→id 直配（不存在 space_not_found）；
    其余→名（ls 唯一匹配，重名 bad_args，不存在 space_not_found）。零匹配即报错，不建空间
    （新机器先手动建一次目标空间）；路径态已退场，/ 或 ~ 开头的值按名解析。与 --cwd 独立。
    只在需要 keep 时生效：目标≠当前 shown 才 space.select→status 复核（不符先走还原护栏再
    select_error，keep 不发）；目标==shown 不 select。keep→复核 pane 及其所在空间
    （space_landed 如实报）→还原选中。还原护栏：用户接管选中即跳过（user_switched）；
    keep 失败路径也还原；还原失败只记 space_restore=failed，不丢放行。pane 已在提前返回不抢。
  - 显示名层（ADR-0010）：--display-name 调用方显式传完整字符串，脚本不派生、不拼接、不理解、
    不校验式样，只机械校验（非空、1–64 字符、禁换行控制字符，非法 bad_args）＋落地。新鲜路径
    （创建/复活）必传，缺则 display_name_required（与 launch_required 同构：退出码 2、
    零发送、id 不消耗、补参同 id 重试；两参同缺 launch_required 先报）；复用轮可选，传了就覆盖、
    不传不碰。落地时序：领养复核 pane 落地后、前置/主任务发送前，ls 定位 tab id→tab.rename
    →ls 复核 tab.name==显示名（命令成功不算数）；台账 naming phase。失败降级告警不丢放行：
    rename 失败/复核不符/无 tab→display_name_warning（rename_error/rename_mismatch/no_tab），
    主流程继续；pane 落地仍是硬闸（adopt_failed 不变）。台账 display_name 回显本轮传入值
    （落地步骤一跑就带，含 no_tab/ls 失败等降级情形）。不写 summary 标签
    （机器可读靠自动跟随 tab 名的 where 标签）。
  - 每条前置与主任务各发送成功恰一次（被拒后的复核补发仍算同一次发送）；先写台账
    $TMPDIR/loop/runs/<放行id>.json 再发送；台账存在即拒绝。所有前置共用一个 21600 秒（6 小时）
    墙钟截止（主任务墙钟另从主任务发送成功起计）。新鲜会话逐条跳过重置命中，台账
    reset_skipped 只记被跳过的命令、prestep 逐条记字面命令与发送/落定收据。
  - 会话起始 skill 纪律（ADR-0004；ADR-0029 S3 改认前置）：提示词行首出现
    以 / 或 $ 调用的会话起始 skill（清单与词法边界见 REFERENCE.md）且前置
    里没有重置命中（首词精确等于 /clear、/new、/compact，区分大小写、带参也算）时，
    在 hc get 之后、写台账前校验：turn == 0（全新空会话）直接豁免放行；
    turn > 0 或缺失时拒发（reset_required，退出码 2），放行 id 不消耗，补
    --prestep "/clear" 等同 id 可重试。
    分流判定创建/替换/复活的新鲜会话视同 turn 0 豁免、不看终端 turn（turn 是终端级
    累计计数，复活会话 turn>0 但会话是空的，ADR-0009 修正 ADR-0007）。
    其前另有静态形态闸 split_required（ADR-0017，#61）：命中触发器且归一化 UTF-16
    码元 >700 或含内部换行（尾部换行不算）时，在工具查找/hc get 之前拒发（退出码 2、
    零发送零副作用、id 不消耗），先于 reset_required、不分 agent、与前置命令独立。
    更前还有中途 skill 重置禁忌闸 reset_forbidden（ADR-0004 的 #188 补记）：提示词
    行首命中 to-spec／to-tickets 且任一前置首词命中重置时拒发（退出码 2、零发送、
    id 不消耗），不设新鲜会话豁免，hints 只给去掉前置后用同一放行 id 重试。
  - 首发只用 --if idle；被拒（status_mismatch）且 hc get 复核为 done 时，
    再核一次非 working/blocked 后不带 --if 补发一次（被拒时零字节进入，不算重发）。
    永不 --force。仅前置落定复核识别到 Codex 工作树选择框时用 hc keys 按一次回车。
  - 台账记录实际发出内容的 sha256（prompt_sha256 只进台账，不再随 result 交付）。
  - 完整性判据（ADR-0019/ADR-0027；#149 收为三值）：折叠判据只查本轮段（与提示词行
    精确相同的回声行不参与），只认实证形态（行首 … +N lines／行内 ctrl+o to expand）；
    命中只写台账 turn_fold_hits（命中行原文列表）作诊断，不再进 result/complete_reason。
    `complete:false` 只表示回声层问题（echo_degraded／whole_segment）或回读触及 1000
    行上限（truncated），照常投递、照常出 result。锚点（提示词回声首行前缀）只进台账
    echo_found/anchor_found、不阻断。
  - 回复全文（ADR-0027）：断轮段剥掉回声后、从本轮提示词之后到段末的逐字原文；回声未命中→
    整段＋whole_segment，剥离发散→整段＋echo_degraded；不设上限、不截断、不过滤杂物。
  - 工具定位：hc 必需，先 shutil.which，PATH 找不到时自动探常见目录（~/.local/bin、
    homebrew、nvm node bin），后台 job 缺 PATH 也能起。uv 不每轮要求，只在解释器
    <3.10 的自举路径里探（探不到报 python_too_old；#129/#130）。
  - 本地记录归置：$TMPDIR/loop（TMPDIR 缺省回落 tempfile.gettempdir()/loop），runs/ 放
    记录、releases/ 放放行提示词；随 OS 临时清理、不留持久审计，台账拒重发保护止于
    重启（放行 id 每次唯一）。PATH 由 find_tool 兜底，不需手写包装脚本。

交付（ADR-0027 决定 5；ADR-0029 S2 收成单产物）：stdout 一行 JSON，同一字符串同时写
$TMPDIR/loop/runs/<放行id>.result.json（成功与 error 都写）。result 封闭白名单：成功只
ok/reply/release_id，仅异常条件加 complete:false＋complete_reason（缺席＝完整且干净）；
error 只 ok:false/release_id/error{kind,message,hints}，已知完整性标记时加
complete/complete_reason。过程细节（phase、轮次标量、facts 部分状态、记录路径、前置
部分状态）只进台账，路径可由 release_id 推导（runs/<放行id>.json、.raw.md 回读全文、
.turn.md 本轮原料）；<id>.md 不再写。webhook 失败时 result 另加 webhook_error 单字符串
（缺席＝正常或关闭），不进 POST 正文。台账记过程，结果文件记最终交付，重发拒绝仍以
台账为准。
中途本地 IO 失败（OSError）由顶层兜底映射 io_failed（退出码恒 1），走同一 error 出口；
hints 按台账已开与否分两态（未开→同 id 重试；已开→新放行 id），有现成语义的读取点
逐点包既有 kind（sha 复核→prompt_unreadable，ADR-0024）。
可选 webhook 完成通知：env LOOP_WEBHOOK_URL＋LOOP_WEBHOOK_SECRET 都配了才发，否则
整组回退到 `scripts/` 同级的 webhook.env（ADR-0030；进程环境变量优先、不混搭），
两处都不齐全就静默 off。成功/报错都 POST 通知投影字节——由 result 派生（去掉 release_id 与发送诊断），只序列化
一次、重试复用；鉴权走 Authorization: Bearer，发失败不连累整轮。传输异常与 HTTP 5xx
最多试 3 次（首发＋2 次重试，退避 2s、6s）；HTTP 4xx 立刻失败、不重试。全败时
webhook_error 只记一个标签（"HTTP 401" 或 "URLError:SSLEOFError"），stderr 只打这个
标签；不收 str(e)/repr(e)/字符串 reason/响应体，不含 URL、密钥、主机名、头内容。
出网默认跟随本机系统代理：标准 http_proxy/https_proxy 显式配置时优先，否则读
系统代理（macOS），系统例外表或 no_proxy 命中则直连；只作用于 webhook POST，
不改证书校验、不关代理、不换网络策略。长任务用调用方自己的后台任务跑、靠完成通知收结果
（DS Bot 用 job 完成通知、Grok Bot 用 webhook，见 SKILL.md 交付清单），
不要用 hc exec 或短超时包装器同步等。

固定等待参数（ADR-0029 决定 5，固定常量、不可覆盖）：墙钟 21600s（6 小时，主任务发送成功起计、
不重置；所有前置共用一个 21600s（6 小时）截止）、check-in 180s、落定静置 10s × 2 次、
hc read --lines 1000（ADR-0013）。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# 版本门必须先于任何兄弟模块 import（#135）：兄弟模块用 3.10+ 语法（如 `str | None`），
# 在 <3.10 的解释器上 import 会先 SyntaxError，永远走不到门里。下面三个函数因此只用
# 标准库、并在兄弟 import 之前定义。

def default_tool_dirs():
    """PATH 之外的常见工具目录：后台 job 常缺 PATH（hc 在 ~/.local/bin，node 工具在 nvm node bin）。
    只用通用位置，不含机器专属路径。"""
    home = Path.home()
    dirs = [home / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    nvm = home / ".nvm/versions/node"
    if nvm.is_dir():
        dirs += sorted(nvm.glob("*/bin"))
    return dirs


def find_tool(name, probe_dirs=None):
    """先 shutil.which（尊重显式 PATH）；找不到再探常见目录。probe_dirs 可覆盖供测试。
    返回可执行文件路径或 None。"""
    p = shutil.which(name)
    if p:
        return p
    dirs = default_tool_dirs() if probe_dirs is None else probe_dirs
    for d in dirs:
        cand = Path(d) / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def handle_old_python():
    """自身解释器 <3.10：探 uv 重跑（uv run --no-python-downloads 挑已有 3.10+，
    不下载）；探不到 uv 或已重 exec 过则报 python_too_old 退出。调用方只需
    python3 直跑，uv 退居内部兜底，后台精简 PATH 也能起。"""
    uv = find_tool("uv")
    if uv and not os.environ.get("LOOP_UV_REEXEC"):
        os.environ["LOOP_UV_REEXEC"] = "1"
        try:
            os.execv(uv, [uv, "run", "--no-python-downloads",
                          str(Path(__file__).resolve()), *sys.argv[1:]])
        except OSError:
            pass  # execv 失败（如 uv 不可执行），落到下面报错
    print(json.dumps({
        "ok": False,
        "error": {
            "kind": "python_too_old",
            "message": "需要 Python >= 3.10，当前 %d.%d.%d" % sys.version_info[:3],
            "hints": ["装一个 3.10+ 解释器，或装 uv（脚本会自动经 "
                      "uv run --no-python-downloads 用已有 3.10+ 重跑）"],
        },
    }, ensure_ascii=False))
    sys.exit(1)

# 版本门：写成 3.9 也能解析的形式。低于 3.10 先尝试经 uv 自举重跑，不成再报错
# （3.9 的 Path.write_text 没有 newline 参数，会在落盘时半路崩）。
if sys.version_info < (3, 10):
    handle_old_python()

# 兄弟模块（部署单元是 skills/loop/scripts/ 整目录）。依赖方向 dispatch → pipeline →
# {herdr, turn, errors}，无环；pipeline 不 import 本脚本。
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from errors import DispatchError  # noqa: E402,F401
from herdr import Herdr, HerdrFailure, NotFound  # noqa: E402,F401  （供测试重导出）
from pipeline import (  # noqa: E402,F401  （测试缝：测试经 dispatch 直调这些纯函数/类型，ADR-0016）
    Prestep, Route, SpacePlan,
    classify, gate_route, has_internal_newline, identity_ok,
    parse_space, plan_space, prestep_specs,
    RESERVED_ID_RE, SESSION_NAME_RE,
)
from turn import (  # noqa: E402,F401
    ALIGN_DECOR_MAX, FOLD_COUNT_RE, FOLD_HINT, SESSION_START_RE,
    align_echo, cut_turn, find_session_start_trigger, fold_hits,
    generate_short_task_name, normalize_paste, strip_echo, utf16_units,
    verbatim_present,
)

# 通知投影（ADR-0027 决定 4，supersede ADR-0026 决定 4 与 ADR-0014 决定 2/3）：
# 成功恒带只 `ok`＋`reply` 两键；仅异常条件（complete is False）另带
# `complete:false`＋`complete_reason`（列表、可多值并存，缺席＝完整且干净）；
# error 通知只 `ok:false`＋`error{kind,message,hints}` 三键。
# `target` 不再随通知交付——传话助手用自己恒加载配置里写死的会话名字面量新建放行
# （ADR-0025）。webhook_error 是 POST 后才产生的发送诊断，由交付层追加进 result，
# 绝不进投影。
NOTIFY_SUCCESS_FIELDS = ("ok", "reply")
# error 投影裁的是 error 子对象的键（外层恒 ok:false＋error），命名带上 OBJECT 防误读。
NOTIFY_ERROR_OBJECT_FIELDS = ("kind", "message", "hints")

# 可选 webhook 的 POST 超时：只是完成通知，短超时即可，发失败不连累整轮。
WEBHOOK_TIMEOUT_S = 10.0
# webhook 主出口重试退避（共 3 次：首发 + 2 次重试，无直连兜底）。
# 2s／6s 而非 0.5s／1s：Mini 经 Clash 出网时 TLS 握手 SSLEOFError 成片出现（2026-12-01
# 15:07／15:47 两轮 3 次尝试跨度仅 ~2s、全落在断流窗口内），退避总跨度须越过窗口。
# SSLEOFError 属传输层异常，已由 _is_retryable_webhook_error 判可重试。
WEBHOOK_RETRY_DELAYS = (2.0, 6.0)


def try_json(s):
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return None


def tool_timeout_error(argv0, timeout_s):
    """命令超时的统一错误（message／hints 是运行时契约；测试假世界复用同一事实源）。"""
    return DispatchError(
        "tool_timeout",
        f"{argv0} 子进程超过护栏 {timeout_s:.0f} 秒未退出",
        ["目标或模型可能挂起；本轮已停止，未再发送任何内容"],
    )


def run_cmd(argv, timeout_s):
    try:
        return subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except FileNotFoundError:
        raise DispatchError(
            "missing_tool",
            f"找不到可执行文件：{argv[0]}",
            ["确认 PATH；某些机器非交互 shell 的 PATH 不全，脚本已探常见工具目录"],
        )
    except subprocess.TimeoutExpired:
        raise tool_timeout_error(argv[0], timeout_s)


def hc_json(hc_bin, args, timeout_s, run=None):
    """跑一条 hc 命令并解析 --json 输出；非零退出抛 HerdrFailure。

    run 是命令执行器（Deps.run_cmd 注入）；不传走模块级 run_cmd。
    """
    # --json 必须紧跟子命令：send 用 `--` 保护以 - 开头的提示词文本，
    # `--` 之后的一切都被 clap 当位置参数，选项放后面会被吞掉。
    p = (run or run_cmd)([hc_bin, args[0], "--json", *args[1:]], timeout_s)
    if p.returncode != 0:
        detail = try_json(p.stdout) or try_json(p.stderr)
        kind = None
        if isinstance(detail, dict):
            kind = detail.get("kind") or (detail.get("error") or {}).get("kind")
        raise HerdrFailure(
            kind or "hc_failed",
            f"hc {' '.join(args)} 退出码 {p.returncode}"
            + (f"（{kind}）" if kind else ""),
            [s.strip()[:300] for s in (p.stderr, p.stdout) if s and s.strip()],
            p.returncode,
            op="hc_json", source="hc", native_kind=kind, detail=detail,
        )
    data = try_json(p.stdout)
    if not isinstance(data, dict):
        raise HerdrFailure(
            "hc_output",
            f"hc {' '.join(args)} 的 stdout 不是 JSON 对象",
            [p.stdout.strip()[:300]],
            op="hc_json", source="hc",
        )
    return data


def app_json(app_bin, args, timeout_s, run=None):
    """跑一条 herdr-app 命令并解析 JSON 输出；非零退出抛 HerdrFailure。
    所有 herdr-app 调用经此单一咽喉（与 hc_json 同为可注入桩点）。
    herdr-app 的 ls/status/do 原生输出 JSON，不插 --json；do 的错误形状是
    {"error": "..."}＋退出码 1。绝不用裸 herdr-app 作探针（它会打开窗口）。
    run 是命令执行器（Deps.run_cmd 注入）；不传走模块级 run_cmd。"""
    p = (run or run_cmd)([app_bin, *args], timeout_s)
    if p.returncode != 0:
        detail = try_json(p.stdout) or try_json(p.stderr)
        err = None
        if isinstance(detail, dict):
            err = detail.get("error")
            if isinstance(err, dict):
                err = err.get("kind") or err.get("message")
        raise HerdrFailure(
            "app_failed",
            f"herdr-app {' '.join(args[:2])} 退出码 {p.returncode}"
            + (f"：{str(err)[:200]}" if err else ""),
            [s.strip()[:300] for s in (p.stderr, p.stdout) if s and s.strip()],
            p.returncode,
            op="app_json", source="app", detail=detail,
        )
    data = try_json(p.stdout)
    if not isinstance(data, dict):
        raise HerdrFailure(
            "app_output",
            f"herdr-app {' '.join(args[:2])} 的 stdout 不是 JSON 对象",
            [p.stdout.strip()[:300]],
            op="app_json", source="app",
        )
    return data


def proxy_for(url):
    """webhook 出网代理（ADR-0003，ADR-0029 S2 收窄）：只认 http/https 键，
    环境变量显式配置优先，为空读系统代理；例外表或 no_proxy 命中、非 http(s)
    目标则直连。返回 proxies dict（空＝直连）；不报来源、不改全局、不动证书校验。
    注意不能用 getproxies() 直接判：只设了 no_proxy/非标准 *_proxy 时它也会返回
    非空字典，却没有任何 http/https 键。"""
    try:
        proxies = {k: v for k, v in urllib.request.getproxies_environment().items()
                   if k in ("http", "https")}
    except Exception:
        proxies = {}
    if not proxies:
        try:
            mac = getattr(urllib.request, "getproxies_macosx_sysconf", None)
            raw = mac() if mac is not None else urllib.request.getproxies()
        except Exception:
            return {}
        proxies = {k: v for k, v in raw.items() if k in ("http", "https")}
    parts = urllib.parse.urlsplit(url)
    scheme, host = parts.scheme.lower(), parts.hostname
    if not proxies or not host or scheme not in ("http", "https"):
        return {}
    if urllib.request.proxy_bypass(host):
        return {}
    return {scheme: proxies[scheme]} if scheme in proxies else {}


def webhook_open(req, timeout, proxies):
    """webhook 请求出口。proxies 非空时走该代理；为空 dict 时显式传
    ProxyHandler({}) 强制直连（不回退读取环境或系统代理）。独立函数便于测试替换，不碰全局 opener。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies or {}))
    return opener.open(req, timeout=timeout)


def _is_retryable_webhook_error(exc):
    """4xx（含 401/403/404）属于认证或请求错，不重试；传输层异常与 HTTP 5xx
    可重试。"""
    if isinstance(exc, urllib.error.HTTPError):
        return 500 <= exc.code < 600
    return True


def _webhook_error_label(exc):
    """失败只留一个脱敏标签：HTTP 状态码，或「外层类名[:reason 类名]」。
    字符串 reason 为可能带主机/地址的自由文本，不进标签。"""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    reason = getattr(exc, "reason", None)
    if isinstance(reason, BaseException):
        return f"{type(exc).__name__}:{type(reason).__name__}"
    return type(exc).__name__


def notify_projection(result):
    """通知投影（ADR-0027 决定 4，supersede ADR-0026/0014 的白名单段）。
    成功（ok=True）恒带只 `ok`＋`reply` 两键（结果缺某字段则不带，不补造）；仅异常
    条件（complete is False）另带 `complete:false`＋`complete_reason`——列表形态、
    可多值并存（echo_degraded/whole_segment/truncated），缺席＝完整且
    干净。折叠判据命中只进台账 turn_fold_hits，不进通知（#149）。error 通知只
    `ok:false`＋`error{kind,message,hints}` 三键，部分状态只进
    台账、发送诊断只归 result。`target` 不再随通知交付（ADR-0025）。投影在 POST 前
    由 result 派生，故天然不含 release_id 与 webhook_error 等发送诊断。"""
    if not result.get("ok"):
        err = result.get("error") or {}
        return {"ok": False,
                "error": {k: err[k] for k in NOTIFY_ERROR_OBJECT_FIELDS if k in err}}
    out = {k: result[k] for k in NOTIFY_SUCCESS_FIELDS if k in result}
    if result.get("complete") is False:
        out["complete"] = False
        out["complete_reason"] = result.get("complete_reason") or []
    return out


def default_webhook_env_path():
    """webhook 凭据文件的默认位置：`scripts/` 同级（部署单元 skills/loop/ 目录下）。
    由本文件位置推导，不依赖 cwd——从任何工作目录运行都读同一个文件。"""
    return Path(__file__).resolve().parent.parent / "webhook.env"


# 只认这两个键；其余行（含多余键）忽略且不回显内容。
WEBHOOK_ENV_KEYS = ("LOOP_WEBHOOK_URL", "LOOP_WEBHOOK_SECRET")


def parse_webhook_env_file(path):
    """解析 webhook.env：裸 `KEY=VALUE`，兼容 `export ` 前缀与成对单/双引号；
    忽略空行与 `#` 注释行；无法识别的行静默忽略；只取 `LOOP_WEBHOOK_URL` 与
    `LOOP_WEBHOOK_SECRET` 两键。不写 os.environ（避免子进程继承 secret）。
    文件缺失/不可读/解码失败一律返回 {}（视同未配置），不抛错、不新建文件。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        if key not in WEBHOOK_ENV_KEYS:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def resolve_webhook_credentials(deps):
    """整组解析 webhook 凭据（ADR-0030）：环境变量两键齐全就整组用环境变量；
    否则整组取 `scripts/` 同级的 webhook.env，文件缺任一键即视为未配置。
    不做键级混搭（不会出现 URL 来自环境变量、secret 来自文件）。返回 (url, secret)，
    未配置时两者皆 None。"""
    env_url = deps.env.get("LOOP_WEBHOOK_URL")
    env_secret = deps.env.get("LOOP_WEBHOOK_SECRET")
    if env_url and env_secret:
        return env_url, env_secret
    values = parse_webhook_env_file(deps.webhook_env_path)
    url = values.get("LOOP_WEBHOOK_URL")
    secret = values.get("LOOP_WEBHOOK_SECRET")
    if url and secret:
        return url, secret
    return None, None


def send_webhook(body, deps=None):
    """可选 webhook 完成通知（Grok Bot 等支持 webhook 唤醒的调用方用）。
    凭据整组取自进程环境变量（LOOP_WEBHOOK_URL＋LOOP_WEBHOOK_SECRET 都配了），
    否则整组取 `scripts/` 同级的 webhook.env（ADR-0030）；两处都不齐全就 off。
    body 是由 result 派生的通知投影字节（notify_projection → json.dumps 一次），
    本函数不再序列化、不改写：首发与所有重试复用同一组字节。
    鉴权走 Authorization: Bearer <密钥>，不进日志、不进 stdout。
    webhook 只是通知，结果文件才是事实源：发失败不连累整轮。
    出网跟随本机系统代理（见 proxy_for）：最多尝试 3 次（退避 2s、6s）；
    HTTP 4xx 立刻失败、不重试。失败只留一个脱敏标签（"HTTP 401" 或
    "URLError:SSLEOFError"），stderr 只打这个标签，不含 URL/密钥/主机名/头内容。
    返回 (off/sent/failed, webhook_error)。"""
    deps = deps if deps is not None else Deps()
    url, secret = resolve_webhook_credentials(deps)
    if not url or not secret:
        return "off", None
    headers = {"Content-Type": "application/json",
               "Authorization": "Bearer " + secret}
    proxies = deps.proxy_resolution(url)
    exc = None
    for i in range(1 + len(WEBHOOK_RETRY_DELAYS)):
        try:
            # 每次新建 Request：urllib ProxyHandler.proxy_open 会原地改写 req.host。
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with deps.http_open(req, WEBHOOK_TIMEOUT_S, proxies) as resp:
                resp.read()
            return "sent", None
        except Exception as e:
            exc = e
            if not _is_retryable_webhook_error(e):
                break
            if i < len(WEBHOOK_RETRY_DELAYS):
                deps.sleep(WEBHOOK_RETRY_DELAYS[i])
    err = _webhook_error_label(exc)
    # 不打印 URL/密钥/头内容；标签定位失败面，结果文件仍是事实源。
    sys.stderr.write("[dispatch] webhook 发送失败：%s（结果文件仍是事实源）\n" % err)
    return "failed", err


def emit_result(deps, obj, result_path):
    """交付（ADR-0027 决定 5；ADR-0029 S2 单产物）：由结果派生通知投影 → 只序列化
    一次 → 首次 POST → 必要重试（复用同一组字节）→ 写结果 result.json 并输出
    stdout（逐字一致）。webhook 失败时只在 result 追加 `webhook_error` 单字符串
    （缺席＝正常或关闭），不进通知投影。尚未建立安全运行路径的早期 error
    （result_path 为 None）保留既有 error 输出与发送行为。"""
    body = json.dumps(notify_projection(obj), ensure_ascii=False).encode("utf-8")
    _status, wh_err = send_webhook(body, deps)
    if wh_err is not None:
        obj["webhook_error"] = wh_err
    line = json.dumps(obj, ensure_ascii=False)
    if result_path is not None:
        try:
            result_path.parent.mkdir(parents=True, exist_ok=True)
            result_path.write_text(line + "\n", encoding="utf-8", newline="")
        except OSError as e:
            sys.stderr.write("[dispatch] 结果文件写入失败：%s\n" % e)
    print(line)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="loop 分发脚本：发送已放行提示词、等待落定、回读断轮、剥回声投递。",
    )
    ap.add_argument("--target", required=True, help="目标会话地址：会话名（推荐，一名一 live、"
                    "恒解析到最新 live 终端）或 t 号/machine/t7；缺失或已死时按会话名 get-or-create")
    ap.add_argument("--release-id", required=True, help="放行 id（唯一；一个放行只跑一轮）")
    ap.add_argument("--prompt-file", help="已放行的提示词文件路径（原文照发）；与 --prompt-text 二选一")
    ap.add_argument("--prompt-text", help="内联提示词原文（短命令用，如 \"确认\"、\"/wayfinder 151\"）；"
                    "与 --prompt-file 二选一。逐字落盘到 $TMPDIR/loop/releases/<放行id>.txt，"
                    "对落盘内容算 sha256，之后与文件入口走同一受理轨道")
    ap.add_argument("--prestep", action="append", default=[], metavar="COMMAND",
                    help="前置命令（ADR-0029 S3，可重复、按序逐条发、每条等落定再发下一条）："
                         "字面斜杠命令，如 --prestep \"/clear\"、--prestep \"/model <名字>\"。"
                         "重置闸认首词精确等于 /clear、/new、/compact（区分大小写、带参也算）；"
                         "新鲜会话逐条跳过重置命中，其余前置照跑")
    ap.add_argument("--launch", help="创建/替换/复活前置（ADR-0009；替换见 ADR-0031）：shell 启动命令字符串，"
                    "字面透传（脚本不映射 kind→命令、不感知 herdr 模板；模板退居调用方持久配置仓库，用时抄命令字面传）。"
                    "目标缺失/已死/空闲 shell 时在同一放行内创建或复活；同名 live 终端 idle/done（且 loop=1、"
                    "status.app 非空）时关闭旧终端、确认 finished 后同名重建（不比对程序名）。"
                    "复用轮禁传：带上即为重建授权。与 --cwd 成对必填、无默认。"
                    "启动命令是命令不是提示词：不抽取、不落 run_record，占前置发送槽")
    ap.add_argument("--cwd", help="创建/替换命名会话的工作目录（与 --launch 同时必填、无默认）；"
                    "复活沿用终端原 cwd，不重写")
    ap.add_argument("--display-name", help="显示名（ADR-0010）：命名会话标签页上给人看的名字，"
                    "调用方显式传完整字符串（脚本不派生、不拼接、不理解、不校验式样）。"
                    "创建/替换/复活三条新鲜路径必传（缺则 display_name_required，与 launch_required "
                    "同构：退出码 2、零发送、id 不消耗、补参同 id 重试）；复用轮可选——传了就覆盖 "
                    "tab 名、不传保持旧值。机械校验：非空、1–64 字符、禁换行与控制字符（非法 bad_args）。"
                    "落地 tab.rename＋ls 复核，失败降级 display_name_warning 不丢放行")
    ap.add_argument("--space", required=True,
                    help="空间定位（#43 grill 定稿，ADR-0011；ADR-0029 S5 收窄，必传）："
                    "领养 keep 的落点空间。两态解析（归一纯函数 parse_space，#70）："
                    "sp 前缀→id 直配；其余→名（ls 唯一匹配，重名 bad_args，不存在 "
                    "space_not_found）。零匹配即报错、不建空间（新机器先手动建一次目标空间）；"
                    "路径态已退场。与 --cwd 独立（空间 folder 未必"
                    "等于终端 cwd）。只在需要 keep（pane 缺）时生效：目标≠当前 shown 才 "
                    "space.select→keep→复核→还原选中（用户接管即跳过）；pane 已在提前返回不抢")
    args = ap.parse_args(argv)
    # 两个提示词入口都不传：保持原缺参错误（argparse 原生 rc 2、stderr、无 JSON）。
    if args.prompt_file is None and args.prompt_text is None:
        ap.error("the following arguments are required: --prompt-file")
    return args


class Deps:
    """外部世界的注入面（ADR-0016 决定 3；P2 收口残留洞）：hc_json / app_json 命令层、
    monotonic + sleep 时钟、只读 env、locate、http_open、run_cmd、proxy_resolution、
    webhook_env_path（webhook 凭据文件，ADR-0030）。
    默认实现在**调用时**才解析模块级函数（不在构造时绑定）。
    hc_bin / app_bin 由管线在原有解析点填入，调用链不再逐层透传。
    管线（pipeline.py）不 import 本脚本，只按鸭子类型读这些方法。"""

    def __init__(self, *, hc_json=None, app_json=None, monotonic=None, sleep=None,
                 env=None, locate=None, http_open=None, run_cmd=None,
                 proxy_resolution=None, webhook_env_path=None):
        self._hc_json = hc_json
        self._app_json = app_json
        self._monotonic = monotonic
        self._sleep = sleep
        self._env = env
        self._locate = locate
        self._http_open = http_open
        self._run_cmd = run_cmd
        self._proxy_resolution = proxy_resolution
        self._webhook_env_path = webhook_env_path
        self.hc_bin = None
        self.app_bin = None

    def hc_json(self, args, timeout_s):
        if self._hc_json is not None:
            return self._hc_json(self.hc_bin, args, timeout_s)
        return hc_json(self.hc_bin, args, timeout_s, self.run_cmd)

    def app_json(self, args, timeout_s):
        if self._app_json is not None:
            return self._app_json(self.app_bin, args, timeout_s)
        return app_json(self.app_bin, args, timeout_s, self.run_cmd)

    def monotonic(self):
        return (self._monotonic or time.monotonic)()

    def sleep(self, s):
        return (self._sleep or time.sleep)(s)

    @property
    def env(self):
        return self._env if self._env is not None else types.MappingProxyType(os.environ)

    def locate(self, name, probe_dirs=None):
        return (self._locate or find_tool)(name, probe_dirs)

    def http_open(self, req, timeout, proxies):
        return (self._http_open or webhook_open)(req, timeout, proxies)

    def run_cmd(self, argv, timeout_s):
        return (self._run_cmd or run_cmd)(argv, timeout_s)

    def proxy_resolution(self, url):
        return (self._proxy_resolution or proxy_for)(url)

    @property
    def webhook_env_path(self):
        return (self._webhook_env_path if self._webhook_env_path is not None
                else default_webhook_env_path())


def request_from_args(args):
    """CLI Namespace → 管线 Request（ADR-0020 决定 1）：argparse 只留在此层。"""
    return pipeline.Request(
        target=args.target,
        release_id=args.release_id,
        prompt_file=args.prompt_file,
        prompt_text=args.prompt_text,
        prestep=tuple(args.prestep),
        launch=args.launch,
        cwd=args.cwd,
        display_name=args.display_name,
        space=args.space,
    )


def main(argv=None, *, deps=None):
    """CLI 薄壳（ADR-0020 决定 1）：parse_args → Request → run → emit_result → 退出码。"""
    args = parse_args(argv)
    deps = deps if deps is not None else Deps()
    outcome = pipeline.run(request_from_args(args), deps)
    emit_result(deps, outcome.payload, outcome.result_path)
    return outcome.returncode


if __name__ == "__main__":
    sys.exit(main())

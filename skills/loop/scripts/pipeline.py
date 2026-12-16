#!/usr/bin/env python3
"""pipeline.py — 一轮管线：`run(request, deps) → Outcome`（P2，ADR-0020）。

从分发脚本整体搬入的一体编排：静态闸与分流、台账、前置与主任务发送、等待、
回读、断轮、剥回声与投递（ADR-0027：纯传话工具，全程不调模型）。`dispatch.py`
只剩 CLI adapter（parse_args、main、Deps 默认适配器、交付与 webhook）；本模块不
import 分发脚本，外部世界经鸭子类型的 `Deps` 注入。依赖方向：dispatch →
pipeline → {herdr, turn, errors}。

`RunState` 收口三套并行状态（局部标量、facts/ctx、台账），对管线只暴露三个
薄包装方法（ADR-0020 决定 12）；台账文件本身由兄弟模块 `Journal` 独占
（ADR-0022 决定 1）：
  - phase(name, **fields)：委托 Journal.phase（写台账 phase 与字段并原子落盘）；
    name=None 表示只落盘、不改 phase（基线里若干「只补字段」写点的原样保留）。
    台账未开（预检期）时不写——预检期领养沿用基线 `ledger=None` 语义。
  - fact(key, value, *, ledger=True)：写 facts（即 ctx）；ledger=True 时立即镜像进
    台账并原子落盘（ADR-0022 决定 5：基线约 5 处延后落盘改为立即落盘，只改中间态）。
  - project(ok)：把本轮交付投影成封闭白名单载荷（ADR-0027 决定 5 改判）：成功只
    ok/reply/release_id，异常条件加 complete/complete_reason；error 只
    ok:false/release_id/error{kind,message,hints}，已知完整性标记时加
    complete/complete_reason。过程细节（facts、轮次标量、路径）只进台账。
    纯函数式投影，留在 RunState。

台账未开时不做通用缓冲（ADR-0022 决定 2，#141 改判）：facts 本身就是预检期缓冲；
open 那一刻把已进 ctx 的 facts 全量补写进首版台账（键序稳定），此后 fact() 照旧
即时镜像。`run` 永不外抛 DispatchError：
顶层统一捕获取 `DispatchError` 转 error Outcome 并写台账 error 终态；非预期异常
照旧冒泡；中途本地 IO 的 OSError 顶层兜底映射 io_failed（ADR-0024）随迁不改。
"""
import enum
import hashlib
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# 与分发脚本同目录；直跑/经 importlib 加载时都能导入兄弟模块。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from errors import DispatchError  # noqa: E402
from herdr import PRESTEP_QUERY_GUARD_S, Herdr, HerdrFailure, NotFound  # noqa: E402
from journal import Journal  # noqa: E402
from turn import (  # noqa: E402
    SkillTrigger, cut_turn, find_midway_trigger,
    find_session_start_trigger, fold_hits, generate_short_task_name,
    normalize_paste, strip_echo, utf16_units, verbatim_present,
)

# 保留地址规则：t 号是保留地址、不能作会话名。
RESERVED_ID_RE = re.compile(r"^t\d+$")
# herdr 会话名规则（hc run --name：1–32 位 a-z 0-9 - _）；t 号是保留地址、不能作名字。
SESSION_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
# 显示名机械校验（ADR-0010）：非空、1–64 字符、禁换行与控制字符（C0＋DEL）。不校验式样。
DISPLAY_NAME_MAX = 64
DISPLAY_NAME_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

# 迁移前 hc_json 只把「非零退出」包成独立进程层失败类（现已并入 HerdrFailure）；进程/
# 输出层失败（run_cmd 的 missing_tool/tool_timeout 与 hc_json 的 hc_output）原样穿透。
# 网关把这些也收进 HerdrFailure，这里按 kind 恢复逐字穿透（G2，ADR-0018 决定 9）。
_HC_PASSTHROUGH_KINDS = frozenset({"missing_tool", "tool_timeout", "hc_output"})


# ---------------------------------------------------------------- 失败映射小表


# 同一网关操作在不同阶段映射到不同外部 kind（ADR-0020 决定 11）：不做全局大表，
# 每个阶段就近放一张小规则表，全管线共用 translate 拼文案，保证 .kind、hints 与现状
# 逐字一致。规则按 (op, stage) 匹配；stage=ANY_STAGE 是该表兜底；kind=None 是显式
# PASS（原样重抛，而不是漏写）。
ANY_STAGE = "*"


@dataclass(frozen=True)
class Rule:
    """一条失败映射规则：网关失败 → 外部 kind＋文案前缀/后缀＋附加 hints。"""

    op: str
    stage: str | None
    kind: str | None = None        # 外部 kind；None 表示 PASS
    prefix: str = ""               # 文案前缀（可含 {kind}）
    suffix: str = ""
    hints: tuple = ()
    match_kind: str | None = None  # 只在该原生 kind 上生效；否则继续下一条


def translate(failure, rules):
    """按规则表把网关失败映射成外部 DispatchError（ADR-0020 决定 11）。

    未命中任何规则、命中 PASS、或 hc 源进程层失败（missing_tool/tool_timeout/
    hc_output）时原样重抛——与基线 `_HC_PASSTHROUGH_KINDS` 守卫逐字一致；app 源
    不套这条（基线领养/命名从不放过进程层 kind）。
    """
    for rule in rules:
        if rule.op != failure.op:
            continue
        if rule.stage != ANY_STAGE and rule.stage != failure.stage:
            continue
        if rule.match_kind is not None and failure.kind != rule.match_kind:
            continue
        if rule.kind is None:
            raise failure
        if failure.source == "hc" and failure.kind in _HC_PASSTHROUGH_KINDS:
            raise failure
        message = rule.prefix.format(kind=failure.kind) + failure.message + rule.suffix
        return DispatchError(rule.kind, message,
                             list(failure.hints) + list(rule.hints))
    raise failure


# 回读范围（ADR-0013）：网关 read/readback 的 lines 实参共用这一份。
READ_LINES = 1000
# 单轮等待常量（ADR-0029 决定 5）：S1 删掉时间旋钮后固定为已裁定的生产默认值。
WALL_CLOCK_S = 21600.0       # 一轮墙钟上限（6 小时）；前置与主任务同值，发送成功起计、不重置
CHECK_IN_S = 180.0           # hc wait 每次 check-in
SETTLE_SECONDS = 10.0        # 落定复核每次静置
SETTLE_CHECKS = 2            # 落定复核次数
# 前置落定用短轮询而非 hc wait（/clear 可能不进 working）；working 时每 RESET_POLL_S 秒查一次。
RESET_POLL_S = 2.0
# 领养复核轮询默认窗口（#40；ADR-0029 决定 5：不再由旋钮覆盖）。
ADOPT_TIMEOUT_S = 30.0
ADOPT_POLL_S = 2.0
# 同名空闲替换（ADR-0031）：kill 回执成功后只对旧地址做有界只读等待，确认
# finished 才继续创建。初值约 5 秒（固定常量、无覆盖口）。
REPLACE_FINISH_TIMEOUT_S = 5.0
REPLACE_FINISH_POLL_S = 0.5
# 会话起始 skill 命令行形态闸：归一化后 UTF-16 码元上限（ADR-0017 留余量取 700）。
SPLIT_MAX_UTF16 = 700


def local_loop_dir(deps):
    """本地记录根（ADR-0029 决定 5）：TMPDIR 非空取 TMPDIR/loop，
    否则回落 tempfile.gettempdir()/loop。不新增 env 名、不新增注入点。"""
    tmp = deps.env.get("TMPDIR")
    if not tmp:
        tmp = tempfile.gettempdir()
    return Path(tmp) / "loop"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def has_internal_newline(text):
    """内部换行＝剥掉尾部换行（含连续多个）后仍含换行（尾换行豁免，ADR-0017 定案 A）。"""
    return "\n" in text.rstrip("\n")


# ---------------------------------------------------------------- 入口类型


@dataclass(frozen=True)
class Request:
    """一轮的请求：9 个 flag 的类型化值（ADR-0020 决定 1，ADR-0029 S3/S4）。

    `prestep` 是可重复前置命令的按序元组（取代旧 `reset`/`target_model`）；
    `prompt_file`/`prompt_text` 是二选一的提示词入口；时间与本地记录根不随请求传入。
    """

    target: str
    release_id: str
    prompt_file: str | None
    prompt_text: str | None
    prestep: tuple[str, ...]
    launch: str | None
    cwd: str | None
    display_name: str | None
    space: str


@dataclass(frozen=True)
class Outcome:
    """run 的交付面（ADR-0020 决定 2）；由 main 交给 emit_result。"""

    returncode: int
    payload: dict
    result_path: Path | None


# ---------------------------------------------------------------- RunState

# 台账缺键哨兵：`complete=False` 是合法值，判据是「键存在」而非真值（ADR-0022 决定 4）。
_MISSING = object()


class RunState:
    """一轮共享状态＋台账/上下文写入的三个薄包装方法（ADR-0020 决定 12）。

    台账文件由 `Journal` 独占（ADR-0022 决定 1）；三个方法仍是管线唯一调用点：
    phase 委托、fact 写 ctx 并立即镜像落盘、project 留在这里做纯投影。
    """

    def __init__(self, request, deps):
        self.request = request
        self.deps = deps
        self.facts = {}          # ctx：本轮部分状态（镜像进台账；不再投影进 result）
        self.loop_dir = local_loop_dir(deps)
        self.ledger_path = self.loop_dir / "runs" / f"{request.release_id}.json"
        # 墙钟由管线以 now_iso 注入（ADR-0022 决定 7；S7 对账删 Deps.now 注入点）；
        # 只有 Journal.fail 自盖 failed_at。
        self.journal = Journal(self.ledger_path, now=now_iso)
        self.result_path = None
        self.task_name = None
        self.started = None
        self.error = None        # 顶层捕获的 DispatchError，供 project(False) 取
        # 阶段间传递（ADR-0020 决定 5）：分流结果、落定会话、主任务 turn 基线、回读文本。
        self.route = None
        self.session = None
        # 运行期唯一寻址源（ADR-0031 附带修 bug）：locate 解析到 live 终端即绑定
        # 其地址，创建/替换再换成 `hc run` 返回的新地址；打标签、等 shell/agent、
        # 领养、前置、主任务与回读一律走这里。request.target 只在尚未解析前兜底。
        # 台账 `target_address` 只是这件事的镜像，不再另作寻址。
        self.target = request.target
        self.final = None
        self.baseline = None
        self.turn_text = None
        self.echo_found = None
        # 回答全文投递步（ADR-0027 决定 2/3）：断轮段剥回声后的回复全文，与
        # turn_text（含回声的本轮原料）不再逐字相同；异常经 complete_reason 判别。
        self.reply = None
        self.truncated = False
        # 完整性标记（readback/deliver_reply 填）：成功投影仅异常条件带出。
        self.complete = None
        self.complete_reason = None

    @property
    def ledger_opened(self):
        """首版台账成功落盘＝放行 id 已消耗（ADR-0024 两态 hints 判据）。"""
        return self.journal.opened

    def phase(self, name=None, **fields):
        """委托 Journal.phase：写台账 phase 与字段并原子落盘；name=None 只补字段。

        台账未开（预检期）时不写——与基线各调用点的 `if ledger is not None`
        守卫同义（预检期领养确实会走到这里）。Journal.phase 自身在 open 前调用
        是编程错误（Journal 单测钉死）。
        """
        if not self.journal.opened:
            return
        self.journal.phase(name, **fields)

    def fact(self, key, value, *, ledger=True):
        """写 facts（ctx）；ledger=True 时立即镜像进台账并原子落盘。

        ADR-0022 决定 5：基线约 5 处延后落盘统一改立即落盘（只改中间态，终态与
        phase 次序不变）。台账未开时只进 facts（Journal.fact 未开不写）。
        """
        self.facts[key] = value
        if ledger:
            self.journal.fact(key, value)

    def project(self, ok):
        """封闭白名单投影（ADR-0027 决定 5 改判）：成功/error 两份固定头部。

        过程细节（facts、轮次标量、记录路径、前置部分状态）只进台账，路径可由
        release_id 推导；交付层诊断（webhook 等）由 emit_result 追加，不在投影内。
        error 的完整性标记经 Journal.get 读台账（缺键哨兵区分 `complete=False`）。
        """
        return self._success_payload() if ok else self._error_payload()

    def _success_payload(self):
        payload = {
            "ok": True,
            "reply": self.reply,
            "release_id": self.request.release_id,
        }
        # 仅异常条件带 complete/complete_reason（缺席＝完整且干净），与通知投影同判据。
        if self.complete is False:
            payload["complete"] = False
            payload["complete_reason"] = self.complete_reason
        return payload

    def _error_payload(self):
        e = self.error
        out = {
            "ok": False,
            "release_id": self.request.release_id,
            "error": {"kind": e.kind, "message": e.message, "hints": e.hints},
        }
        # 完整性标记（ADR-0027 决定 3）：回读后发生的错误（如投递阶段的本地 IO 失败）
        # 不丢已判定的 echo_degraded／whole_segment／truncated 标记（折叠命中已退出值域，
        # #149）。
        # 判据是「键存在」：complete=False 是合法值（哨兵区分缺键）；未知则不带。
        complete = self.journal.get("complete", _MISSING)
        if complete is not _MISSING:
            out["complete"] = complete
            out["complete_reason"] = self.journal.get("complete_reason")
        return out


# ---------------------------------------------------------------- 静态闸/分流


def check_structure_and_tools(deps):
    # 静态闸只查任何轮次都必需的 hc（ADR-0020 决定 3/5 的文案与次序不变）。
    # ADR-0027：抽取整线退役，不再检查 prompts/extract.md；pi/uv 只在历史自举路径里
    # 出现，均不再每轮要求（#130）。
    if not deps.locate("hc"):
        raise DispatchError("missing_tool", "找不到 hc",
                            ["确认 PATH；脚本也会探 ~/.local/bin、homebrew、nvm node bin"])


class Route(enum.Enum):
    """五路分流结果（ADR-0020 决定 4；ADR-0029 S4；ADR-0031 增 replace）。

    replace 是「带 --launch 且同名 live 终端满足四闸」的替换路；它产出一个全新
    会话，故与 create/revive 同属 is_fresh（跳过重置前置、按新鲜路径校验参数）。
    """

    create = "create"
    revive = "revive"
    existing = "existing"
    occupied = "occupied"
    replace = "replace"

    @property
    def is_fresh(self):
        return self in (Route.create, Route.revive, Route.replace)


def identity_ok(terminal):
    """身份判据（ADR-0009；ADR-0029 S4）：herdr 认得出前台程序＝`status.app` 非空。

    不再区分 agent kind，不读 `argv[0]` 与 `foreground.name`（claude 实测 name 为
    版本号）。两份重复的 identity_ok 合并于此，herdr 网关不再自带一份。
    """
    status = (terminal or {}).get("status") or {}
    return bool(status.get("app"))


def classify(session, request):
    """五路分流纯函数（ADR-0020 决定 4；ADR-0029 S4；ADR-0031 增 replace）。

    session 为 None（not_found）或 state=="finished"→create；状态既非 live 也非
    finished 时抛 not_idle（原生语义不变）。live 按 `loop=1` 标签＋`status.app`
    非空判定，不再区分 agent kind。request 带 `--launch` 时，同名 live 终端若
    同时满足四闸（live、`loop=1` 标签、`status.app` 非空、状态 idle/done）走
    replace；否则沿用既有四路（占位只呈报、永不 kill）。不比较程序名。
    无 I/O、不碰 ctx。认不出前台（非 shell 且 status.app 为空）与 shell 异常态
    都归占位，gate_route 按后缀明文呈报。
    """
    if session is None or session.state == "finished":
        route = Route.create
    elif session.state != "live":
        raise DispatchError("not_idle", "目标终端已结束，不发送", [])
    elif session.labels.get("loop") != "1":
        route = Route.occupied    # 无 loop 标签，拒收编
    elif session.is_shell() and session.status_state is None:
        route = Route.revive      # 空闲 shell＋标签符→原地复活
    elif (request.launch
          and not session.is_shell() and identity_ok(session.raw)
          and session.status_state in ("idle", "done")):
        route = Route.replace     # 带 --launch＋四闸全满足→关旧重建
    elif not session.is_shell() and identity_ok(session.raw):
        route = Route.existing    # 前台非 shell＋status.app 非空→既有路径
    else:
        route = Route.occupied    # 认不出前台，或 shell 异常态
    return route


def gate_route(route, session, request):
    """分流后闸纯函数（ADR-0020 决定 4）：原次序逐字——

    占位报 session_occupied（后缀文案在此构造）→ 新鲜路径 launch_required →
    display_name_required → 非法会话名（create）。
    只读输入、只抛既有 DispatchError；不写 ctx/台账。
    """
    if route is Route.occupied:
        fg = session.foreground or {}
        argv = fg.get("argv") or []
        fg_desc = (argv[0] if isinstance(argv, list) and argv else "") \
            or fg.get("name") or "未知"
        # 三种占位后缀（ADR-0029 S4）：无标签 / 认不出前台 / shell 异常态。
        # 认不出前台必须明文写出，不静默拒发。
        suffix = ("（无 loop 标签，拒收编）" if session.labels.get("loop") != "1"
                  else "（前台 shell 但 status 非 null，异常态）"
                  if session.is_shell()
                  else "（herdr 认不出这个前台程序）")
        raise DispatchError(
            "session_occupied",
            f"会话名 {request.target} 被占用：{session.address or request.target} "
            f"前台={fg_desc} turn={session.turn} 状态={session.status_state or '未自报'}"
            + suffix,
            ["呈报占位者给用户；请用户在 herdr-app 手动关 tab 后重试（换 kind／cwd 同一做法）",
             "或换 --target 到另一命名会话；不建不 kill、零发送、id 不消耗"],
        )
    if not route.is_fresh:
        return
    why = {"create": "目标会话不存在或已死，创建",
           "revive": "目标是空闲 shell，复活",
           "replace": "同名空闲会话替换（关旧重建）"}[route.value]
    if not request.launch:
        raise DispatchError(
            "launch_required",
            f"{why}需要 --launch（＋--cwd）",
            ["补 --launch <shell 启动命令> --cwd <目录> 后用同一放行 id 重试（零发送、id 不消耗）",
             "创建参数（会话名、启动命令、cwd、显示名）须随放行一并贴出，见 SKILL.md"],
            returncode=2)
    if request.display_name is None:
        raise DispatchError(
            "display_name_required",
            f"{why}需要 --display-name",
            ["补 --display-name <显示名> 后用同一放行 id 重试（零发送、id 不消耗）",
             "显示名须随放行一并贴出，见 SKILL.md"],
            returncode=2)
    if route in (Route.create, Route.replace) and (
            not SESSION_NAME_RE.match(request.target)
            or RESERVED_ID_RE.match(request.target)):
        raise DispatchError(
            "bad_args",
            f"--target {request.target} 不是合法会话名（1–32 位 a-z0-9-_），无法创建",
            ["--target 推荐传会话名（<kind>-<repo> 或 bot slug）；t 号是保留地址、不能作名字"],
            returncode=2)


@dataclass(frozen=True)
class Prestep:
    """一条前置命令（ADR-0029 S3）：字面命令、新鲜会话是否跳过。"""

    command: str
    skipped: bool


# 重置闸判据（ADR-0029 S3）：去首尾空白后按空白切首词，精确等于这三条才算重置。
# 区分大小写；带参数（如 `/clear now`）也算；`/clear-all` 不算。
RESET_PRESTEP_WORDS = ("/clear", "/new", "/compact")


def is_reset_prestep(command):
    """前置是否命中重置闸：首词精确等于 /clear、/new、/compact（去首尾空白、区分大小写）。"""
    parts = command.strip().split()
    return bool(parts) and parts[0] in RESET_PRESTEP_WORDS


def reset_presteps(presteps):
    """挑出前置里的重置命令（去首尾空白、保给出次序）；判据见 is_reset_prestep。

    静态禁重置闸、纪律闸与前置计划共用的唯一形状（#188 审查）。
    """
    return [raw.strip() for raw in presteps if is_reset_prestep(raw)]


def prestep_specs(request, route):
    """前置按序计划（ADR-0029 S3）：可重复、按给出次序逐条产 spec，不设上限。

    每条记字面命令（去首尾空白）、新鲜会话是否跳过。新鲜会话
    （create/revive）只跳过重置命中，其余前置（如 /model）照跑。
    纯函数：无 I/O、不碰台账。
    """
    reset_commands = reset_presteps(request.prestep)
    specs = []
    for raw in request.prestep:
        command = raw.strip()
        specs.append(Prestep(command=command,
                             skipped=route.is_fresh and command in reset_commands))
    return tuple(specs)


# ---------------------------------------------------------------- 空间匹配


SPACE_NOT_FOUND_HINT = "核对目标空间名/id；空间不自动建，新机器先手动建一次目标空间"


def parse_space(space, spaces):
    """--space 两态解析（ADR-0011，ADR-0029 S5 收窄）：唯一匹配实现，领养路径使用。

    两态：sp 前缀→id 直配（不存在→space_not_found）；其余→名（唯一匹配；
    重名→bad_args；不存在→space_not_found，名不自动建空间）。路径态已随 S5
    退场：`/` 或 `~` 开头的值不再按 folder 匹配、不再给新建提案，按名解析。
    命中空间缺 id→space_not_found（不静默退化）。

    返回 {"target_id": 解析出的 id 或 None, "error": None 或
    {"reason", "message", "hint"}}：reason 为 space_not_found／bad_args（名重名），
    hint 是附加改正指引（可为 None）。纯函数：不做 I/O、不建空间、不 select、
    不抛错；错误映射（adopt_failed 还是 bad_args、retry 前缀）是调用方策略。
    """
    result = {"target_id": None, "error": None}
    if space.startswith("sp"):
        if any(sp.get("id") == space for sp in spaces):
            result["target_id"] = space
        else:
            result["error"] = {"reason": "space_not_found",
                               "message": f"--space id {space} 在 ls 里找不到",
                               "hint": None}
    else:
        matches = [sp for sp in spaces if sp.get("name") == space]
        if not matches:
            result["error"] = {
                "reason": "space_not_found",
                "message": f"--space 名 {space} 在 ls 里找不到",
                "hint": SPACE_NOT_FOUND_HINT}
        elif len(matches) > 1:
            result["error"] = {
                "reason": "bad_args",
                "message": f"--space {space} 重名命中 {len(matches)} 个空间，无法定夺",
                "hint": None}
        else:
            sid = matches[0].get("id")
            if sid:
                result["target_id"] = sid
            else:
                result["error"] = {
                    "reason": "space_not_found",
                    "message": f"--space {space} 命中的空间缺 id，无法定位",
                    "hint": None}
    return result


@dataclass(frozen=True)
class SpacePlan:
    """--space 两态匹配的策略结果（ADR-0020 决定 7；S5 收窄）：reuse／error。"""

    kind: str
    space_id: str | None = None
    reason: str | None = None
    message: str | None = None
    hint: str | None = None


def plan_space(space, layout):
    """parse_space 之上的薄包装（ADR-0011 匹配规则唯一实现，ADR-0020 决定 7）。

    只把两态结果映射成 reuse(space_id)／error(reason, message, hint)；不重写
    匹配规则、不建空间、不 select、不抛错。
    """
    parsed = parse_space(space, (layout.raw or {}).get("spaces") or [])
    if parsed["error"] is not None:
        err = parsed["error"]
        return SpacePlan(kind="error", reason=err["reason"],
                         message=err["message"], hint=err["hint"])
    return SpacePlan(kind="reuse", space_id=parsed["target_id"])


# ---------------------------------------------------------------- 会话/等待


def dialog_error(session):
    st = session.status or {}
    kind = st.get("kind")
    msg = st.get("msg") or ""
    return DispatchError(
        "dialog_blocked",
        "目标会话停在弹框等人决定" + (f"（kind={kind}）" if kind else "") + (f"：{msg}" if msg else ""),
        ["不按键、不代答；请用户到目标会话屏幕前处理，处理后用新放行 id 重新发起"],
    )


# ---------------------------------------------------------------- 等待小件


def _main_wall_clock_error():
    """主任务墙钟到点的既有 timeout 出口（等待与落定复核共用同一文案）。"""
    return DispatchError(
        "timeout", "墙钟超时：目标会话仍在工作",
        ["原文未取回；可稍后用 hc read 查看，或经用户放行后另起一轮"])


def _prestep_wall_clock_error():
    """前置墙钟到点的既有 timeout 出口（轮询与落定复核共用同一文案）。"""
    return DispatchError(
        "timeout", "前置墙钟超时：目标仍未落定",
        ["主任务未发送；本轮已停止，可经用户放行后另起一轮"])


def _check_deadline(deps, deadline, on_timeout):
    """到点即抛调用方给的 timeout 出口（落定复核统一判点，文案与 kind 由调用方给）。"""
    if deps.monotonic() >= deadline:
        raise on_timeout()


def poll(deps, step, *, deadline, interval, on_timeout):
    """重复的轮询骨架（ADR-0020 决定 8）：到 deadline 抛调用方给的 on_timeout；
    step 返回 None 表示继续，返回非 None 即返回值；每轮未落定后 sleep(interval)。
    时钟全走 Deps（monotonic/sleep）；六个就绪判据留在各具名等待函数里。"""
    while True:
        if deps.monotonic() >= deadline:
            raise on_timeout
        outcome = step()
        if outcome is not None:
            return outcome
        deps.sleep(interval)


def guard(session, *, exited, error):
    """重复六次的判读（ADR-0020 决定 8）：终端已结束 → 抛调用方传入的 exited；
    blocked → 既有 dialog_blocked；error → 抛调用方传入的 error。
    kind 与文案由各阶段传入（逐字不变），helper 不自造。"""
    if session.state != "live":
        raise exited
    state = session.status_state
    if state == "blocked":
        raise dialog_error(session)
    if state == "error":
        raise error


# await_result 阶段：wait_change 包装成 hc_failed；未包装的 get 是显式 PASS
# （ADR-0020 决定 11 的第二处原生 kind 穿透）。
_AWAIT_RESULT_RULES = (
    Rule("wait_change", None, kind="hc_failed", prefix="hc wait 失败："),
    Rule("session", None, kind=None),
)


def _await_session(herdr, target):
    """await_result 里的 hc get：失败按原生 kind 穿透（显式 PASS 规则）。"""
    try:
        return herdr.session(target)
    except HerdrFailure as e:
        raise translate(e, _AWAIT_RESULT_RULES)


def wait_for_result(deps, herdr, target, baseline, deadline):
    """hc wait 循环：状态变化即醒、到点 check-in、墙钟兜底。
    返回落定复核通过后的 Session。"""
    while True:
        remaining = deadline - deps.monotonic()
        if remaining <= 0:
            raise _main_wall_clock_error()
        t = min(CHECK_IN_S, remaining)
        try:
            w = herdr.wait_change(target, t)
        except HerdrFailure as e:
            raise translate(e, _AWAIT_RESULT_RULES)
        if w.reason == "exit":
            raise DispatchError(
                "target_exited",
                f"目标程序退出（exit_code={w.raw.get('exit_code')} signal={w.raw.get('signal')}）",
                ["确认目标会话状态后另起一轮"],
            )
        if w.reason == "not_started":
            raise DispatchError(
                "not_started",
                "提示词已发出，但目标没有进入 working",
                ["确认提示词是否真的提交给了目标程序；本轮不再发送"],
            )
        if w.reason == "status":
            state = w.status
            # 这里只有 wait 事件的 status 字符串、没有 Session，故不走 guard：
            # blocked 要额外 get 一次才拿得到弹框 kind/msg，而 error 路径基线不发 get
            # （命令序列是冻结契约）。blocked 仍经同一条 dialog_error 生成。
            if state == "blocked":
                # 未包装的原生 kind 穿透（ADR-0018 决定 2/9）：get 失败按原 kind 抛出。
                raise dialog_error(_await_session(herdr, target))
            if state == "error":
                raise DispatchError("target_error", "目标自报 error", ["到目标会话屏幕前查看"])
            if state in ("idle", "done") and (w.turn or 0) > baseline:
                outcome = settle(deps, herdr, target, w.turn, deadline)
                if outcome is not None:
                    return outcome
                continue
            # working、或 turn 未过基线：继续等
            continue
        # timeout（check-in）及其他 reason：用 hc get 兜底核对一次
        g = _await_session(herdr, target)
        guard(g,
              exited=DispatchError("target_exited", "目标终端已结束", ["hc get 查看 reason"]),
              error=DispatchError("target_error", "目标自报 error", ["到目标会话屏幕前查看"]))
        state = g.status_state
        if state in ("idle", "done") and (g.turn or 0) > baseline:
            outcome = settle(deps, herdr, target, g.turn, deadline)
            if outcome is not None:
                return outcome


def settle(deps, herdr, target, wait_turn, deadline):
    """落定复核：静置 SETTLE_SECONDS 后 hc get，连续 SETTLE_CHECKS 次
    状态仍 idle/done 且 turn 不变才算落定。回到 working 等则返回 None 继续等。
    复核入口（静置前）与每次静置后、每次查询返回后检查墙钟截止：到点即抛
    timeout（墙钟超时），不再判成功；在途查询允许自己返回，不中断。"""
    for _ in range(SETTLE_CHECKS):
        _check_deadline(deps, deadline, _main_wall_clock_error)
        deps.sleep(SETTLE_SECONDS)
        _check_deadline(deps, deadline, _main_wall_clock_error)
        g = _await_session(herdr, target)
        _check_deadline(deps, deadline, _main_wall_clock_error)
        guard(g,
              exited=DispatchError("target_exited", "落定复核时目标终端已结束", []),
              error=DispatchError("target_error", "落定复核时目标自报 error", []))
        state = g.status_state
        if state not in ("idle", "done") or (g.turn or 0) != wait_turn:
            return None
    return g


# send 阶段一张小表（ADR-0020 决定 11）：首发、补发、启动命令发送共用同一 op，
# 按 stage 区分——stage=send 首发、refused_not_done 复核、refused_before_resend／
# resend 补发、stage=None 启动命令。首发 blocked → send_refused、其余 → hc_failed；
# 复核 get 失败原生穿透（显式 PASS）；启动命令发送失败 → launch_failed。
_SEND_RULES = (
    Rule("send", "send", kind="send_refused", prefix="hc send 失败：",
         hints=("未再发送；台账已记录本次尝试",), match_kind="blocked"),
    Rule("send", "send", kind="hc_failed", prefix="hc send 失败：",
         hints=("未再发送；台账已记录本次尝试",)),
    Rule("send", "refused_not_done", kind="send_refused", match_kind="status_mismatch"),
    Rule("send", "refused_not_done", kind=None),
    Rule("send", "refused_before_resend", kind="send_refused",
         match_kind="status_mismatch"),
    Rule("send", "refused_before_resend", kind=None),
    Rule("send", "resend", kind="send_refused", prefix="done 补发仍失败：",
         hints=("本轮不再发送；台账已记录两次尝试",)),
    Rule("send", None, kind="launch_failed", prefix="启动命令发送失败：",
         hints=("主任务未发送；台账已记录本次尝试",)),
)


def do_send(state, herdr, text):
    """--if idle 首发；被拒（status_mismatch）且 hc get 复核为 done 才补发一次。
    返回 (send, resent)。前置与主任务共用同一套发送护栏（裁定 6）：
    永不 --force，发送只用 hc send；被拒时零字节进入，不算重发。
    首发与补发是两个网关操作（ADR-0018 决定 5/8 补记）：被拒且复核 done 时，
    本层在两次复核之间落账 phase=resending＋first_refusal（与基线逐字一致），
    再调 herdr.resend；外部 kind/文案/hints 映射仍在本调用点。"""
    try:
        receipt = herdr.send(state.target, text, guard="idle")
    except HerdrFailure as e:
        raise translate(e, _SEND_RULES)
    if receipt.first_refusal is None:
        return receipt.raw, False
    # 被拒且复核 done：先记账后补发（基线在两次 get 复核之间写盘）。
    state.phase("resending",
                first_refusal={"kind": receipt.first_refusal["kind"],
                               "returncode": receipt.first_refusal["returncode"]})
    try:
        resent = herdr.resend(state.target, text)
    except HerdrFailure as e:
        raise translate(e, _SEND_RULES)
    return resent.raw, True


class PrestepCheck(enum.Enum):
    retry = "retry"
    worktree = "worktree"
    settled = "settled"


def reset_settle(deps, herdr, target, deadline) -> PrestepCheck:
    """前置落定复核：idle/done 且屏幕连续 SETTLE_CHECKS 次静置不变。
    /clear 是本地命令、可能不进 working/不增 turn，故用屏幕内容稳定而非 turn 判据。
    屏幕变化或离开 idle/done 返回 retry，工作树选择框返回 worktree；blocked/error/退出照常抛错。
    落定阶段的 get／read 用 PRESTEP_QUERY_GUARD_S（见 skills/loop/REFERENCE.md）。
    复核入口（静置前）与每次静置后、每次查询返回后检查墙钟截止：到点即抛
    timeout（前置墙钟超时），不再复核、不再判落定；在途查询允许自己返回，不中断。"""
    prev = None
    for _ in range(SETTLE_CHECKS):
        _check_deadline(deps, deadline, _prestep_wall_clock_error)
        deps.sleep(SETTLE_SECONDS)
        _check_deadline(deps, deadline, _prestep_wall_clock_error)
        g = herdr.session(target, guard_s=PRESTEP_QUERY_GUARD_S)
        _check_deadline(deps, deadline, _prestep_wall_clock_error)
        guard(g,
              exited=DispatchError("target_exited", "前置落定复核时目标终端已结束", []),
              error=DispatchError("target_error", "前置落定复核时目标自报 error", []))
        state = g.status_state
        if state not in ("idle", "done"):
            return PrestepCheck.retry
        # Codex 只看当前屏，避免把历史里的弹框或讨论文本当作待选项。
        codex = (g.status or {}).get("app") == "codex"
        screen = herdr.read(target, 0 if codex else READ_LINES, guard_s=PRESTEP_QUERY_GUARD_S)
        _check_deadline(deps, deadline, _prestep_wall_clock_error)
        if (codex
                and "Where should the new conversation run?" in screen
                and "Use current Git worktree" in screen
                and re.search(r"Create new [Gg]it worktree", screen)):
            # 不要求当前屏保留光标，但明确选中第 2 项时不能按回车。
            if re.search(r"›\s*2\.\s*Create new [Gg]it worktree", screen):
                raise DispatchError(
                    "dialog_blocked", "Codex 工作树选择框已选中第 2 项（创建新工作树）",
                    ["主任务未发送；请到目标会话处理后用新放行 id 重新发起"])
            return PrestepCheck.worktree
        if prev is not None and screen != prev:
            return PrestepCheck.retry
        prev = screen
    return PrestepCheck.settled


_PRESTEP_RULES = (
    Rule("press_enter", None, kind="hc_failed", prefix="hc keys 失败："),
)


def wait_for_reset(deps, herdr, target, deadline):
    """等前置（/new /clear /compact /model）落定：短轮询 hc get 至 idle/done，再屏幕静置复核。
    不要求 turn 增长（/clear、/model 可能不增 turn）。前置不抽取、不落 run_record。
    轮询骨架走 poll（ADR-0020 决定 8）；落定判据在本函数里（idle/done＋屏幕静置）。
    落定阶段的查询用 PRESTEP_QUERY_GUARD_S（见 skills/loop/REFERENCE.md）；截止由 poll 每轮
    开始前与 reset_settle 复核入口/每次静置/查询返回后检查：到点即停止推进（不再复核、
    不再发下一条前置）。在途查询允许自己返回，故实际停轮点可能晚于 6 小时（最多一次
    查询护栏），不承诺严格上限。"""
    # 每条前置至多按一次，静置失败回到轮询也不重置（#201）。
    pressed_enter = False

    def step():
        nonlocal pressed_enter
        g = herdr.session(target, guard_s=PRESTEP_QUERY_GUARD_S)
        guard(g,
              exited=DispatchError("target_exited", "前置期间目标终端已结束",
                                   ["hc get 查看 reason"]),
              error=DispatchError("target_error", "前置期间目标自报 error",
                                  ["到目标会话屏幕前查看"]))
        if g.status_state not in ("idle", "done"):
            return None
        check = reset_settle(deps, herdr, target, deadline)
        if check is PrestepCheck.settled:
            return True
        if check is PrestepCheck.worktree:
            if pressed_enter:
                raise DispatchError(
                    "dialog_blocked", "Codex 回车后仍显示工作树选择框",
                    ["主任务未发送；请到目标会话处理后用新放行 id 重新发起"])
            try:
                herdr.press_enter(target)
            except HerdrFailure as e:
                raise translate(e, _PRESTEP_RULES)
            _check_deadline(deps, deadline, _prestep_wall_clock_error)
            pressed_enter = True
        # 屏幕仍在变或刚按过回车，回到轮询，重新做完整的落定复核。
        return None

    poll(deps, step, deadline=deadline, interval=RESET_POLL_S,
         on_timeout=_prestep_wall_clock_error())


# 等 shell / 等 agent 的 get 同是 (session, None)，文案不同，故各一张小表。
_SHELL_READY_RULES = (
    Rule("session", None, kind="launch_failed", prefix="等 shell 就绪时 hc get 失败："),
)
_AGENT_READY_RULES = (
    Rule("session", None, kind="launch_failed", prefix="等 agent 就绪时 hc get 失败："),
)


def wait_for_shell_ready(deps, herdr, target, deadline):
    """创建后等 shell 就绪：短轮询 hc get 至 state live＋前台是 shell。
    刚 run 完名字可能短暂未解析（not_found 继续等）；终端结束/超时→launch_failed。
    轮询骨架走 poll（ADR-0020 决定 8）；就绪判据在本函数里。"""
    def step():
        try:
            g = herdr.session(target)
        except NotFound:
            return None  # 名字片刻未解析：继续等
        except HerdrFailure as e:
            raise translate(e, _SHELL_READY_RULES)
        if g.state != "live":
            raise DispatchError("launch_failed", "新终端 shell 就绪前已结束",
                                ["hc get 查看 reason；经用户放行后另起一轮"])
        return g if g.is_shell() else None

    return poll(deps, step, deadline=deadline, interval=RESET_POLL_S,
                on_timeout=DispatchError(
                    "launch_failed", "等新终端 shell 就绪超时",
                    ["主任务未发送；本轮已停止，可经用户放行后另起一轮"]))


def wait_for_agent_ready(deps, herdr, target, deadline):
    """等 agent 就绪：前台不再是 shell 且状态 idle/done。超时/终端结束→launch_failed；
    弹框/error 照常抛（既有 kind 不动）。返回就绪时的 Session。
    轮询骨架走 poll（ADR-0020 决定 8）；就绪判据在本函数里。"""
    def step():
        try:
            g = herdr.session(target)
        except NotFound:
            # 名字只解析 live 终端：启动期间终端死亡即名字失解析。
            raise DispatchError("launch_failed", "agent 启动期间终端已结束（名字失解析）",
                                ["hc get 按 t 号查看 reason；经用户放行后另起一轮"])
        except HerdrFailure as e:
            raise translate(e, _AGENT_READY_RULES)
        guard(g,
              exited=DispatchError("launch_failed", "agent 启动期间终端已结束",
                                   ["hc get 查看 reason；经用户放行后另起一轮"]),
              error=DispatchError("target_error", "新 agent 自报 error",
                                  ["到目标会话屏幕前查看"]))
        if not g.is_shell() and g.status_state in ("idle", "done"):
            return g
        return None

    return poll(deps, step, deadline=deadline, interval=RESET_POLL_S,
                on_timeout=DispatchError(
                    "launch_failed", "等 agent 就绪超时（启动命令已发）",
                    ["主任务未发送；本轮已停止，可经用户放行后另起一轮"]))


# 启动命令用裸 send（guard=None，stage=None）：外部 kind 是 launch_failed；
# 规则本体在 send 阶段同一张 _SEND_RULES 里（stage=None 一条）。


def send_launch_command(state, herdr, text):
    """启动前置发送（创建/复活共用）：shell 不是 agent、不报 idle，用裸 send（不带 --if）。
    启动命令是命令不是提示词：不抽取、不落 run_record，占前置发送槽。
    只管发送不等就绪（#46 Bug3）：创建路径在发送与等就绪之间插领养（恒可见）。

    投递地址取 `state.target`（运行期唯一寻址源）：创建/替换是 `hc run` 返回的
    新地址，复活是 locate 解析出的旧地址。"""
    state.phase("launch_sending")
    try:
        receipt = herdr.send(state.target, text, guard=None)
    except HerdrFailure as e:
        raise translate(e, _SEND_RULES)
    state.fact("launch_sent", True)
    state.phase("launch_waiting_agent", launch_sent=True, launch_send=receipt.raw)


def wait_launch_agent(state, herdr):
    """等 agent 就绪（创建/复活共用）。创建路径在领养之后跑（#46 Bug3）：
    卡弹框/超时失败时会话已领养可见，就绪失败另报状态、不影响可见性。

    S4 起不再按 kind 核身份：就绪判据已要求前台非 shell 且 idle/done；身份判据
    （status.app 非空）只在分流阶段用，新起会话不再另比对进程名。
    投递地址取 `state.target`（运行期唯一寻址源）。"""
    state.phase("launch_waiting_agent")
    wait_for_agent_ready(state.deps, herdr, state.target,
                         state.deps.monotonic() + WALL_CLOCK_S)
    state.phase("launch_done", launch_done_at=now_iso())


# 创建命名会话（hc run）与打标签同属 bring_up 阶段，共用一张表（op 区分）。
_BRING_UP_RULES = (
    Rule("create_session", "missing_address", kind="launch_failed"),
    Rule("create_session", None, kind="launch_failed",
         prefix="hc run 创建命名会话失败（{kind}）：",
         hints=("同名 live 终端存在（name_taken）时不建不 kill；"
                "经用户放行后另起一轮或改用既有会话",)),
    Rule("label_session", None, kind="launch_failed", prefix="打 loop 标签失败：",
         hints=("终端已建（launched:true）；无标签终端下轮会被拒收编",)),
)


def do_create(state, herdr, request):
    """创建前置（ADR-0009，单形态 shell 包装）：hc run --bg --keep --no-parent --name
    --cwd -- zsh -l→打 loop=1 标签→等 shell 就绪→send 启动命令。
    等 agent 就绪拆在 wait_launch_agent（#46 Bug3：主流程在两者之间插领养，
    卡弹框也先可见）。名字唯一性由 herdr 仲裁（name_taken 竞态映射 launch_failed）。
    任一步失败整轮 launch_failed，ctx/台账带部分状态（终端已建/启动已发如实报）。"""
    state.phase("launch_running")
    try:
        # --no-parent（#46 Bug1）：命名会话无父链、独立于调用方终端——调用方背景
        # 终端退出/被杀不连带杀会话（die_with_parent 默认 true 会让会话活不过一轮），跨轮持久。
        created = herdr.create_session(request.target, request.cwd)
    except HerdrFailure as e:
        raise translate(e, _BRING_UP_RULES)
    addr = created.address
    # ADR-0031 附带修 bug：拿到新地址后，打标签/等 shell/发启动命令/后续投递
    # 一律绑定该地址，不再按请求名寻址（名字可能并发解析到别的 live 终端）。
    # replace_new_address 由 bring_up 的 replace 分支在创建返回后落盘：创建函数
    # 不该知道自己在替换哪一轮。
    state.target = addr
    state.fact("target_address", addr)
    state.fact("launched", True)
    state.phase("launch_labeling", target_address=addr, launched=True)
    try:
        herdr.label_session(state.target, ["loop=1"])
    except HerdrFailure as e:
        raise translate(e, _BRING_UP_RULES)
    state.phase("launch_waiting_shell")
    wait_for_shell_ready(state.deps, herdr, state.target,
                         state.deps.monotonic() + WALL_CLOCK_S)
    send_launch_command(state, herdr, request.launch)


# ---------------------------------------------------------------- 同名替换（ADR-0031）


def precheck_replace(state, herdr):
    """replace 的预检（写台账前，ADR-0031）：herdr-app 可达＋`--space` 可解析。

    不领养将被关闭的旧终端、不 keep；失败零关闭零创建零发送、放行 id 不消耗。
    app 不可达沿既有预检语义映射 `adopt_failed`（adopt_reason=app_closed）；空间
    重名仍属参数错误 `bad_args`，零匹配 `adopt_failed`（space_not_found）。
    """
    request = state.request
    herdr.require_app()
    # 只探一次 app 可达性：`layout`（ls）已覆盖 require_app 之外的读取路径；
    # 再调 selected_space 只取一个随后被丢弃的值，重复探活没有收益。
    try:
        layout = herdr.layout()
    except HerdrFailure as e:
        _replace_precheck_app_fail(state, e)
    plan = plan_space(request.space, layout)
    if plan.kind == "error":
        if plan.reason == "bad_args":
            raise DispatchError(
                "bad_args", plan.message,
                ["改传空间 id（sp…）或唯一名；改正后用同一放行 id 重试（零关闭、零发送、id 不消耗）"],
                returncode=2)
        state.fact("workspace", "failed")
        state.fact("adopt_reason", plan.reason)
        raise DispatchError(
            "adopt_failed", plan.message,
            ["对齐 herdr-app 与 --space 后用同一放行 id 重试（零关闭、零发送、id 不消耗）"]
            + ([plan.hint] if plan.hint else []))


def _replace_precheck_app_fail(state, failure):
    """app 预检失败映射：判据表与 adopt 共用（`_ADOPT_OPEN_RULES`），出口不共用。

    adopt 的 fail_mapped 是闭包：写 adopt 的 workspace/adopt_reason 部分状态并用
    补领养的 retry hints；替换预检不得进入 adopt 的 select/keep 路径，也不能带
    「已建终端保留」之类相反语义。共用只能共享 translate 一步，抽出来反而把两个
    调用点的重试语义绑死，故保留这个独立小函数。"""
    mapped = translate(failure, _ADOPT_OPEN_RULES)
    state.fact("workspace", "failed")
    state.fact("adopt_reason", mapped.kind)
    raise DispatchError(
        "adopt_failed", mapped.message,
        ["打开 herdr-app 后用同一放行 id 重试（零关闭、零发送、id 未消耗）"])


def _replace_intent(state):
    """关闭意图：旧名字、地址、app、状态、turn、时间（开账后、kill 前落盘）。

    名字取首观测终端的 `raw["name"]`，不拿 `request.target` 顶替：目标传 t 号
    （即使被闸挡住）时，台账也应记下真实绑定名，供中断后还原。"""
    old = state.session
    return {
        "old_name": old.raw.get("name"),
        "old_address": old.address,
        "old_app": (old.status or {}).get("app"),
        "old_state": old.status_state,
        "old_turn": old.turn,
        "intent_at": now_iso(),
    }


def _replace_observed(g):
    """一次复核观察到的可核对事实（进台账，供中断后还原）。"""
    return {"address": g.address, "name": g.raw.get("name"), "state": g.state,
            "status": g.status_state, "app": (g.status or {}).get("app"),
            "turn": g.turn, "labels": dict(g.labels)}


def _replace_changes(intent, g):
    """紧邻 kill 前的二次复核：地址/名字绑定/live/标签/前台 app/状态/turn 任一
    变化都算（ADR-0031「最后一次观察为空闲」语义）。返回变化描述列表。"""
    changes = []
    if g.address != intent["old_address"]:
        changes.append("地址")
    if g.raw.get("name") != intent["old_name"]:
        changes.append("名字绑定")
    if g.state != "live":
        changes.append(f"live（{g.state}）")
    if g.labels.get("loop") != "1":
        changes.append("loop 标签")
    app = (g.status or {}).get("app")
    if app != intent["old_app"]:
        changes.append(f"前台 app（{app!r}）")
    if g.status_state != intent["old_state"]:
        changes.append(f"状态（{g.status_state or '未自报'}）")
    if g.turn != intent["old_turn"]:
        changes.append(f"turn（{g.turn}）")
    return changes


def _replace_recheck_stop(state, changes, observed):
    """复核发现变化：停轮、不 kill。台账记变化与观察；error kind 沿用 not_idle
    （目标已不再是可安全关闭的那个空闲对象）。"""
    state.fact("replace_recheck", {
        "at": now_iso(), "changes": changes,
        "observed": _replace_observed(observed) if observed is not None else None})
    state.phase("replace_recheck_failed")
    raise DispatchError(
        "not_idle",
        f"同名替换复核发现目标在两次观察之间发生变化（{'、'.join(changes)}），"
        "未关闭；目标未 kill，请重新放行",
        ["旧终端未关闭、未创建、未发送；已开账的 id 已消耗",
         "确认目标现状后用新放行 id 重新发起"])


def _replace_last(g):
    """失败前最近一次观测的可核对摘要（落 replace_error、进 message）。"""
    return {"address": g.address, "state": g.state,
            "status": g.status_state, "turn": g.turn}


def _replace_last_desc(last):
    """`最后观测` 的统一文案：终端 state＋自报 status＋turn，缺项如实写。"""
    status = last.get("status")
    return (f"state={last.get('state')} "
            f"status={status if status is not None else '未自报'} "
            f"turn={last.get('turn')}")


_REPLACE_FAILED_HINTS = (
    "本轮未创建主任务；已尝试的关闭动作见台账（replace_intent/replace_kill）",
    "核对旧终端现状后用新放行 id 重新发起（同 id 已消费）",
)


def _replace_failed(message):
    """replace_failed 统一出口（退出码 1，整轮停、零创建）。"""
    raise DispatchError("replace_failed", message, list(_REPLACE_FAILED_HINTS))


def _replace_unobservable(state, step, message, *, last, failure=None,
                          phase="replace_unobservable"):
    """读取失败/无法确认 finished 的共用出口：记 replace_error 后走 replace_failed。

    step 是失败步骤；failure 是原始 HerdrFailure（超时传 None，记 reason=timeout）；
    last 是失败前最近一次观测（复核失败时是 locate 的观察，等待失败时是上一次
    hc get 的结果），如实落账并由调用方写进 message。message 仍由调用方构造，
    保留「失败步骤＋原始类别＋最后观测」三要素。"""
    record = {"step": step, "at": now_iso(), "last_observed": last}
    if failure is None:
        record["reason"] = "timeout"
    else:
        record["kind"] = failure.kind
        record["message"] = failure.message
    state.fact("replace_error", record)
    state.phase(phase)
    _replace_failed(message)


def _kill_receipt_problem(receipt, address):
    """kill 回执形状校验（ADR-0031）：正常回执必须是同一地址的 Terminal。

    回执正常但 state=live 仍允许——kill 是异步的，是否结束由后续有界等待确认。
    返回问题描述；None 表示回执可接受。"""
    raw = receipt.raw
    if not isinstance(raw, dict) or not raw:
        return "回执不是对象"
    if not receipt.address:
        return "回执缺地址"
    if receipt.address != address:
        return f"回执地址 {receipt.address} 与旧地址不符"
    if receipt.state not in ("live", "finished"):
        return f"回执状态 {receipt.state!r} 不在 live/finished"
    return None


def _wait_replace_finished(state, herdr, address):
    """kill 回执成功后只对旧地址做有界只读等待（ADR-0031，约 5 秒）。

    限时内观察到 finished 才返回；读取失败或超时都报 replace_failed（无法确认
    旧终端结束，绝不继续创建）。三个失败分支共用 `_replace_unobservable`。"""
    deps = state.deps
    deadline = deps.monotonic() + REPLACE_FINISH_TIMEOUT_S
    last = {"address": address, "state": "未观测"}
    while True:
        if deps.monotonic() >= deadline:
            _replace_unobservable(
                state, "wait_finished",
                f"替换失败：旧地址 {address} 在 {REPLACE_FINISH_TIMEOUT_S:.0f} 秒内"
                f"未确认 finished（最后观测 state={last.get('state')}、"
                f"turn={last.get('turn')}）；本轮未创建",
                last=last, phase="replace_wait_timeout")
        try:
            g = herdr.session(address)
        except NotFound as e:
            _replace_unobservable(
                state, "wait_finished",
                f"替换失败：旧地址 {address} 在等待 finished 时失解析"
                f"（not_found，最后观测 state={last.get('state')}）；本轮未创建",
                last=last, failure=e, phase="replace_wait_failed")
        except HerdrFailure as e:
            _replace_unobservable(
                state, "wait_finished",
                f"替换失败：旧地址 {address} 在等待 finished 时读取失败"
                f"（原始类别 {e.kind}，最后观测 state={last.get('state')}）；本轮未创建",
                last=last, failure=e, phase="replace_wait_failed")
        last = _replace_last(g)
        if g.state == "finished":
            state.fact("replace_finished_at", now_iso())
            state.phase("replace_finished")
            return g
        deps.sleep(REPLACE_FINISH_POLL_S)


def replace_old_terminal(state, herdr):
    """关闭旧终端（ADR-0031）：落关闭意图 → 紧邻 kill 前二次复核 → kill 一次 →
    有界只读等 finished。任一步不明确即停轮，绝不进入创建。

    所有失败 message/fact 用失败前最近一次观测（`last`），不用开账时的 intent
    值：若复核已成功，`last` 就是刚才那次 `hc get` 的事实。"""
    intent = _replace_intent(state)
    state.fact("replace_intent", intent)
    state.phase("replace_killing")
    # 复核失败时最近一次可核对事实是 locate 的首观测（state.session）。
    last = _replace_last(state.session)
    try:
        g = herdr.session(intent["old_address"])
    except NotFound:
        _replace_recheck_stop(state, ["旧地址已不存在（可能自然结束）"], None)
    except HerdrFailure as e:
        _replace_unobservable(
            state, "复核",
            f"替换失败：旧地址 {intent['old_address']} 的复核读取失败"
            f"（原始类别 {e.kind}）；最后观测 {_replace_last_desc(last)}；本轮未创建",
            last=last, failure=e)
    last = _replace_last(g)
    changes = _replace_changes(intent, g)
    if changes:
        _replace_recheck_stop(state, changes, g)
    try:
        receipt = herdr.kill(intent["old_address"])
    except HerdrFailure as e:
        state.fact("replace_kill", {
            "ok": False, "step": "kill", "address": intent["old_address"],
            "at": now_iso(), "kind": e.kind, "message": e.message})
        state.phase("replace_kill_failed")
        _replace_failed(
            f"替换失败：旧地址 {intent['old_address']} 的关闭步骤 kill 报错"
            f"（原始类别 {e.kind}）；最后观测 {_replace_last_desc(last)}；本轮未创建")
    problem = _kill_receipt_problem(receipt, intent["old_address"])
    if problem is not None:
        # 回执形状异常：不能当作关闭成功，也不该记 ok:true。
        state.fact("replace_kill", {
            "ok": False, "step": "kill", "address": intent["old_address"],
            "at": now_iso(), "reason": "bad_receipt", "detail": problem,
            "receipt": receipt.raw})
        state.phase("replace_kill_failed")
        _replace_failed(
            f"替换失败：旧地址 {intent['old_address']} 的关闭步骤 kill 回执异常"
            f"（{problem}）；最后观测 {_replace_last_desc(last)}；本轮未创建")
    state.fact("replace_kill", {
        "ok": True, "step": "kill", "address": intent["old_address"],
        "at": now_iso(),
        "receipt": {"state": receipt.state,
                    "reason": (receipt.raw or {}).get("reason")}})
    state.phase("replace_killed")
    _wait_replace_finished(state, herdr, intent["old_address"])


def replace_context_error(state, error):
    """关闭后创建/领养失败的上下文（ADR-0031）：说明旧终端已关、新终端是否已建。

    保留原 error kind（launch_failed／adopt_failed 等）与退出码，只在 message 前置
    两件事实；抢名（name_taken）即本轮停，不接管抢名者。"""
    intent = state.facts.get("replace_intent") or {}
    old = intent.get("old_address")
    created = state.facts.get("launched") is True
    new = state.target
    where = (f"新终端已建（{new}）" if created else "同名新终端未建成")
    return DispatchError(
        error.kind,
        f"同名替换：旧终端 {old} 已关；{where}。{error.message}",
        list(error.hints), returncode=error.returncode)


def apply_display_name(state, herdr, address, display_name):
    """显示名落地（ADR-0010）：网关 `rename_tab`（ls 定位 tab id → tab.rename → ls 复核
    tab.name==显示名；命令成功不算数）。时序在领养复核 pane 落地后、前置/主任务发送前。
    失败降级告警不丢放行：rename 失败/复核不符/无 tab → ctx/台账记 display_name_warning
    （reason：rename_error/rename_mismatch/no_tab，带详情），主流程继续；pane 落地仍是
    硬闸（adopt_failed 语义不变）。result display_name 回显本轮传入值：落地步骤一跑就带
    （含 no_tab/ls 失败等未真正发出 rename 的降级情形，审计「请求了什么名」），成功与 error 都带。
    不写 summary 标签：机器可读靠自动跟随 tab 名的 where 标签。"""
    herdr.require_app()
    state.fact("display_name", display_name)
    state.phase("naming", display_name=display_name)
    warning = None
    try:
        herdr.rename_tab(address, display_name)
    except DispatchError as e:
        stage = getattr(e, "stage", None)
        if stage == "no_tab":
            warning = {"reason": "no_tab", "detail": e.message}
        elif stage == "rename_mismatch":
            warning = {"reason": "rename_mismatch",
                       "actual": e.partial_facts.get("actual"),
                       "detail": e.message}
        else:
            warning = {"reason": "rename_error", "detail": e.message}
    if warning is not None:
        state.fact("display_name_warning", warning)
        state.phase(None, display_name_warning=warning)
    else:
        state.phase("naming_done", naming_done_at=now_iso())


# 领养：网关 stage → 外部 adopt_reason（外部 kind 恒为 adopt_failed）。同一 (op, stage)
# 在不同调用点文案不同，故按调用点分表；hints 由调用方换成 retry（基线如此）。
_ADOPT_OPEN_RULES = (
    Rule("selected_space", None, kind="app_closed",
         prefix="herdr-app 没开或不可达，领养失败："),
    Rule("layout", None, kind="app_closed", prefix="herdr-app ls 失败，领养失败："),
)
_KEEP_RULES = (
    Rule("keep", "keep_command", kind="keep_error", prefix="terminal.keep 失败："),
    Rule("keep", "keep_poll", kind="app_closed", prefix="keep 后 herdr-app ls 失败："),
    Rule("keep", "no_pane", kind="no_pane"),
    Rule("keep", ANY_STAGE, kind="keep_error", prefix="terminal.keep 失败："),
)
_FOCUS_RULES = (
    Rule("focus", "focus_select_mismatch", kind="select_error", suffix="，keep 未发"),
    Rule("focus", ANY_STAGE, kind="select_error", prefix="space.select 失败："),
)


def adopt(state, herdr, address, precheck):
    """领养（ADR-0009 恒可见不变量）：status 探测→只读 ls 核 pane→缺则按 --space
    两态解析目标空间→terminal.keep→带超时轮询 ls 复核 pane 落地（#40）。
    领养任一步失败抛 adopt_failed，ctx 记部分状态（workspace:"failed"＋
    adopt_reason＋pane_adopted 如实报）。
    空间定位（#43 grill 定稿，ADR-0011；ADR-0029 S5 收窄为名/id 两态）：只在需要
    keep 时解析——匹配归一纯函数 parse_space（#70，唯一实现，规则见该函数）；零匹配
    即报错（名重名 bad_args，其余 adopt_failed），不建空间。目标≠当前 shown 才进
    `focus`（select→status 复核→退出恒还原），不符即 select_error 停轮（keep 不发）；
    目标==shown 不 select。keep→复核 pane 及其所在空间（space_landed 如实报）。
    pane 已在则提前返回不抢。机械步骤走网关（layout/focus/keep）；
    要不要领养/两态选哪个/盘点时机/失败映射等策略仍在本函数。
    precheck=True（既有路径补领养）：写台账前，失败零发送、id 不消耗、同 id 重试；
    precheck=False（创建路径）：写台账后，失败保留已建终端、id 消耗、新 id 重试修复。"""
    request = state.request
    space = request.space
    adopt_timeout = ADOPT_TIMEOUT_S
    adopt_poll = ADOPT_POLL_S
    herdr.require_app()

    def fail(reason, message, hints):
        state.fact("workspace", "failed")
        state.fact("adopt_reason", reason)
        raise DispatchError("adopt_failed", message, hints)

    def record_restore(cm):
        # f.restore 结局写进 ctx 与台账（现行落点：keep 后的 finally，成功失败都记）。
        # ADR-0029 S5 删还原告警：失败只记 space_restore="failed"。
        state.fact("space_restore", cm.restore)
        if state.journal.opened:
            state.phase(None, space_restore=cm.restore)

    def keep_and_verify():
        # terminal.keep＋落地轮询复核在网关 `keep` 内（命令成功不算数，窗口内反复
        # 只读 ls，pane 出现即成功；窗口耗尽报 no_pane）。本处只把领域失败映射回
        # 基线的外部 kind/文案。
        try:
            placement = herdr.keep(address, within=adopt_timeout, poll=adopt_poll)
        except HerdrFailure as e:
            fail_mapped(e, _KEEP_RULES)
        # pane 已经本轮 keep 落地即如实报（#46：后续任一步失败——等就绪——
        # 都不再掩盖「已可见」这一部分状态）。
        state.fact("pane_adopted", True)
        # 落地所在空间如实报（#43）：keep 异步落地，窗口内选中被切走时 pane 会
        # 落进别的空间。ADR-0029 S5 删落地复核告警，只记 space_landed。
        state.fact("space_landed", placement.space_id)
        return placement

    retry = (["打开 herdr-app 后用同一放行 id 重试（零发送、id 未消耗）"] if precheck
             else ["已建终端保留；打开 herdr-app 后用新放行 id 重试，走既有路径补领养修复"])

    def fail_mapped(failure, rules):
        mapped = translate(failure, rules)
        fail(mapped.kind, mapped.message, retry)

    state.phase("adopting")
    try:
        original_space = herdr.selected_space()
    except HerdrFailure as e:
        fail_mapped(e, _ADOPT_OPEN_RULES)
    try:
        layout = herdr.layout()
    except HerdrFailure as e:
        fail_mapped(e, _ADOPT_OPEN_RULES)
    if layout.placement(address) is not None:
        state.fact("workspace", "adopted")
        state.phase("adopt_done", workspace="adopted")
        return
    # 空间定位两态解析（#43 grill 定稿，ADR-0011；ADR-0029 S5 收窄）：只在需要 keep
    # 时解析（pane 已在上面的 layout 提前返回）。匹配归一纯函数 parse_space（#70，
    # 唯一实现）；零匹配即报错，不建空间。--space 必传，无「不传参静默按 cwd 猜」
    # 分支（多空间可共享同一 folder，静默 cwd 路由会拆散既有组织——#43 关键约束）。
    plan = plan_space(space, layout)
    if plan.kind == "error":
        if plan.reason == "bad_args":
            # 名重名属参数错误：bad_args（退出码 2、id 不消耗），不走 fail 的部分状态。
            raise DispatchError(
                "bad_args", plan.message,
                ["改传空间 id（sp…）或唯一名；改正后用同一放行 id 重试（零发送、id 不消耗）"],
                returncode=2)
        fail(plan.reason, plan.message,
             retry + ([plan.hint] if plan.hint else []))
    space_target = plan.space_id
    # select 目标空间＋status 复核选中（命令成功不算数），不符即 select_error 停轮
    # （keep 不发，落点不会漂）。复核不符也先走还原护栏——select 可能已生效只是
    # 复核抖动，焦点不被留在目标空间。目标==当前 shown 不 select（不抢视图）。
    # 选中成功后 keep/复核包在 focus 里，失败路径也经 __exit__ 还原选中。
    state.fact("space_selected", space_target)
    state.phase(None, space_selected=space_target)
    selection_switched = space_target != original_space
    if selection_switched:
        state.phase("space_selecting")
    else:
        state.fact("space_restore", "not_needed")
        state.phase(None, space_restore="not_needed")
    focus_cm = None
    restore_recorded = False
    try:
        if selection_switched:
            # original 是本函数早先为策略/复核读到的事实（A/D 句），传给网关以免
            # 进入时再读一条 status；launch 前的台账写点（D 后、select 前）保持不变。
            focus_cm = herdr.focus(space_target, original=original_space)
            try:
                with focus_cm:
                    placement = keep_and_verify()
            except DispatchError as e:
                if e.kind == "adopt_failed":
                    raise       # keep/复核失败已按外部 kind 映射，原样上抛
                if getattr(e, "stage", None) == "focus_select_mismatch":
                    record_restore(focus_cm)
                    restore_recorded = True
                if isinstance(e, HerdrFailure):
                    fail_mapped(e, _FOCUS_RULES)
                fail("select_error", f"space.select 失败：{e.message}", retry)
        else:
            placement = keep_and_verify()
    finally:
        if (selection_switched and not restore_recorded
                and focus_cm is not None and focus_cm.restore is not None):
            record_restore(focus_cm)
    state.fact("workspace", "adopted")
    state.phase("adopt_done", workspace="adopted")


# ---------------------------------------------------------------- 顶层兜底


def io_failed_error(e, ledger_opened):
    """中途本地 IO OSError → DispatchError("io_failed")（ADR-0024，#111）。
    顶层兜底只此一处：原子写函数与台账写入原样抛 OSError，冒至 run 顶层由这里
    映射，走与 DispatchError 完全相同的 error 出口。退出码恒 1（环境故障不是
    静态旗标错，不进退出码 2 家族）。message 带操作（异常类名）＋路径＋OSError
    原文；hints 按「台账是否已开」机械分两态：未开→放行 id 未消耗、环境修复后
    同 id 重试；已开→id 已消耗、部分状态如实带出、修复后新放行 id。"""
    if ledger_opened:
        hints = [
            "放行 id 已消耗（台账已开）；修复本机环境（磁盘空间/权限/目录）后用新放行 id 重新放行，"
            "同 id 重试会撞 duplicate_release",
            "部分状态随 error 如实带出；目标会话不杀、不重发",
        ]
    else:
        hints = [
            "放行 id 未消耗（台账未开）；修复本机环境（磁盘空间/权限/目录）后用同一放行 id 重试",
        ]
    return DispatchError("io_failed", f"本地 IO 失败（{type(e).__name__}）：{e}", hints)


# ---------------------------------------------------------------- 一轮（15 阶段）


@dataclass(frozen=True)
class Admitted:
    """admit 阶段产出：本轮提示词文本、起始 skill 命中、首个非空行、锚点、sha 与落盘路径。"""

    text: str
    session_start: SkillTrigger | None
    first_line: str
    anchor: str
    sha: str
    prompt_path: Path
    raw_path: Path
    turn_path: Path


def check_reset_forbidden(normalized, presteps):
    """中途 skill 静态闸（#188）：行首命中 to-spec／to-tickets 且前置含重置 → 拒发。

    判据只认行首调用与 `--prestep` 首词精确命中重置（与 reset_required 共用
    `is_reset_prestep`）；正文内嵌的重置命令不扫。位于 duplicate_release 之后、
    split_required 之前，写台账与任何 herdr 调用之前。带 `--launch` 的新建/复活/
    替换轮同样拒发，不设豁免（分流不猜，给全新会话发 to-spec 本身没有 grill 上下文）。
    残留边界：先单独发一轮重置、再发不带前置的 to-spec 拦不住；识别责任在调用方。
    """
    midway = find_midway_trigger(normalized)
    if midway is None:
        return
    conflicting = reset_presteps(presteps)
    if not conflicting:
        return
    raise DispatchError(
        "reset_forbidden",
        f"提示词第 {midway.lineno} 行调用中途 skill {midway.command}，"
        f"但前置里含重置命令 {'、'.join(conflicting)}："
        "to-spec／to-tickets 之前不许压缩或清空"
        "（/compact、/clear、/new 与带参形式都禁止）",
        ["去掉重置前置后用同一放行 id 重试"],
        returncode=2)


def admit(state):
    """阶段 1 admit：全部静态闸，次序即契约（ADR-0020 决定 3）。

    `--launch`/`--cwd` 成对 → 显示名机械校验 → `--space` 机械校验 →
    结构与工具 → 放行 id → 任务名 → 提示词读取 → 锚点/sha →
    路径构造 → duplicate_release → reset_forbidden → split_required。
    首个命中即停。
    """
    request = state.request
    deps = state.deps
    # 提示词入口二选一（ADR-0029 S3）：同传报 bad_args；都不传在 argparse 层拒（原缺参错误）。
    if request.prompt_file is not None and request.prompt_text is not None:
        raise DispatchError(
            "bad_args", "--prompt-file 与 --prompt-text 只能二选一",
            ["保留其中一个入口后用同一放行 id 重试（零发送、id 不消耗）"],
            returncode=2)
    # 前置命令三条机械校验（ADR-0029 S3）：空/纯空白、含换行、去空白后首字符非 /。
    for raw in request.prestep:
        if not raw.strip():
            raise DispatchError("bad_args", "--prestep 非法（不能为空或纯空白）",
                                ["每条 --prestep 传一条非空命令，如 --prestep \"/clear\""],
                                returncode=2)
        if "\n" in raw or "\r" in raw:
            raise DispatchError("bad_args", "--prestep 非法（不能含换行）",
                                ["每条前置须是单独一行命令；多行请拆成多条 --prestep"],
                                returncode=2)
        if not raw.strip().startswith("/"):
            raise DispatchError("bad_args", "--prestep 非法（去空白后须以 / 开头）",
                                ["前置是字面斜杠命令，如 --prestep \"/model <名字>\""],
                                returncode=2)
    # 创建参数成对校验（ADR-0009）：--launch 与 --cwd 同时必填、无默认。
    if bool(request.launch) != bool(request.cwd):
        raise DispatchError("bad_args", "--launch 与 --cwd 须同时传（创建参数成对、无默认）",
                            ["补 --launch <shell 启动命令> --cwd <目录>，或两个都去掉"],
                            returncode=2)
    # 显示名机械校验（ADR-0010）：任何分流都校验。
    if request.display_name is not None:
        dn = request.display_name
        if not dn or len(dn) > DISPLAY_NAME_MAX or DISPLAY_NAME_CONTROL_RE.search(dn):
            raise DispatchError(
                "bad_args", "--display-name 非法（须非空、1–64 字符、禁换行与控制字符）",
                ["改正显示名后用同一放行 id 重试（零发送、id 不消耗）"],
                returncode=2)
    # --space 机械校验（#43 grill 定稿；ADR-0029 S5 收窄为名/id 两态）：必传
    # （argparse required）；空/纯空白 → bad_args。路径态已退场，不再有目录存在性预检。
    state.fact("space", request.space, ledger=False)   # 请求值回显（传了就带，成功与 error 都带）
    if not request.space.strip():
        raise DispatchError("bad_args", "--space 非法（须非空）",
                            ["传目标空间名/id"], returncode=2)
    check_structure_and_tools(deps)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", request.release_id):
        raise DispatchError("bad_release_id", "放行 id 只允许字母数字与 ._-，且不以符号开头", [])
    state.task_name = generate_short_task_name(request.release_id)
    # 提示词入口（ADR-0029 S3）：内联原文逐字落盘到 releases/<放行id>.txt，
    # 之后与 --prompt-file 走同一受理轨道（读取、sha256、非空、单行形态检查）。
    if request.prompt_text is not None:
        prompt_path = state.loop_dir / "releases" / f"{request.release_id}.txt"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(request.prompt_text, encoding="utf-8", newline="")
    else:
        prompt_path = Path(request.prompt_file)
    try:
        raw = prompt_path.read_bytes()
    except OSError as e:
        raise DispatchError("prompt_unreadable", f"读不到提示词文件：{e}", [])
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DispatchError("prompt_encoding", "提示词文件不是 UTF-8", [])
    nonempty = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not nonempty:
        raise DispatchError("prompt_empty", "提示词文件没有非空行", [])
    anchor = nonempty[0][:24]
    sha = hashlib.sha256(raw).hexdigest()

    runs = state.loop_dir / "runs"
    # raw_path = 回读原料；turn_path = 本轮原料（reply 的剥离输入，run_record 指它）。
    # ADR-0027：<id>.md 不再写。
    raw_path = runs / f"{request.release_id}.raw.md"
    turn_path = runs / f"{request.release_id}.turn.md"
    state.ledger_path = runs / f"{request.release_id}.json"
    state.result_path = runs / f"{request.release_id}.result.json"
    if state.ledger_path.exists() or raw_path.exists():
        raise DispatchError(
            "duplicate_release",
            f"放行 id {request.release_id} 已有台账或原文落盘，一个放行只跑一轮",
            ["查看台账确认上次结果；要重发须经用户重新放行、用新 id"],
        )
    normalized = normalize_paste(text)
    # 中途 skill 重置禁忌（#188）：写在形态闸前，两者都是零 herdr 的静态闸。
    check_reset_forbidden(normalized, request.prestep)
    # 静态形态闸（ADR-0017，#61）：会话起始 skill 命令行必须单独单行一轮。
    session_start = find_session_start_trigger(normalized)
    if session_start is not None:
        units = utf16_units(normalized)
        multiline = has_internal_newline(normalized)
        if multiline or units > SPLIT_MAX_UTF16:
            reasons = []
            if multiline:
                reasons.append("含内部换行（尾部换行不算）")
            if units > SPLIT_MAX_UTF16:
                reasons.append(f"归一化 UTF-16 码元 {units} > 闸值 {SPLIT_MAX_UTF16}")
            detail = "Claude Code 折叠超体积/多行粘贴致 slash 命令不展开，" if session_start.prefix == "/" else ""
            raise DispatchError(
                "split_required",
                f"提示词第 {session_start.lineno} 行调用会话起始 skill {session_start.command}，"
                + "、".join(reasons)
                + f"：{detail}命令行必须单独单行一轮",
                ["改提示词文件为单行命令（只带短参数）后用同一放行 id 重试（零发送、id 不消耗）",
                 "长正文请用户重新放行、新 id 下一轮发；纪律与证据见 SKILL.md「会话起始 skill」（ADR-0017）"],
                returncode=2)
    return Admitted(text=text, session_start=session_start, first_line=nonempty[0],
                    anchor=anchor, sha=sha, prompt_path=prompt_path,
                    raw_path=raw_path, turn_path=turn_path)


# locate 阶段：非 NotFound 的 session 失败原样穿透（ADR-0020 决定 11 的第一处显式 PASS）。
_LOCATE_RULES = (
    Rule("session", None, kind=None),
)


def _require_tools(state, herdr):
    """hc 查找；missing_tool 文案不变（ADR-0027：pi/uv 分支随抽取线退役）。

    网关 `require_hc` 的文案与基线不同；外部契约优先，这里保持基线的
    message/hints（kind 仍是 missing_tool，不经 HerdrFailure 层级）。
    """
    try:
        herdr.require_hc()
    except DispatchError:
        raise DispatchError("missing_tool", "PATH 与常见目录里都找不到 hc", [])


def locate(state, herdr):
    """阶段 2 locate：工具查找 → hc get → classify → gate_route（分流只发生一次）。"""
    request = state.request
    _require_tools(state, herdr)
    try:
        g = herdr.session(request.target)
    except NotFound:
        g = None
    except HerdrFailure as e:
        raise translate(e, _LOCATE_RULES)   # 显式 PASS：原生 kind 原样外泄
    if g is not None and g.state == "live" and g.address:
        # 运行期唯一寻址源：existing/revive 也绑定解析出的真实地址；台账
        # target_address 只是镜像，运行时不从这里取地址。
        state.target = g.address
        state.fact("target_address", g.address)
    route = classify(g, request)
    gate_route(route, g, request)
    state.route = route
    state.session = g


def preflight(state, herdr):
    """阶段 3 preflight：revive/replace 与 existing 先做预检（台账未开）；
    existing 再核 idle。

    replace 的预检只验 herdr-app 可达与 --space 可解析（ADR-0031）：不领养将被
    关闭的旧终端、不 keep，失败即零关闭零创建零发送、放行 id 不消耗。
    """
    route = state.route
    if route.is_fresh:
        if route is Route.revive:
            # 复活同样过预检 pane 闸（US26：app 没开时所有轮次停摆，无隐性例外）；
            # 启动机械本身不 run、不重写标签（Decision 5）。
            adopt(state, herdr, state.target, True)
        elif route is Route.replace:
            precheck_replace(state, herdr)
    else:
        # 身份已在分流核过（identity_ok）。恒可见（ADR-0009）：既有路径每轮预检
        # （写台账前）核 pane，缺则补领养（park 等造成的可见性漂移自愈）；补不成→
        # adopt_failed，零发送、id 不消耗、同 id 重试。
        adopt(state, herdr, state.target, True)
        st = state.session.status_state
        if st not in ("idle", "done"):
            raise DispatchError(
                "not_idle",
                f"目标状态是 {st or '未自报'}，不是 idle/done，不发送",
                ["--if idle 只认 idle；等目标落定或请用户处理后再来"],
            )


def discipline(state, admitted):
    """阶段 4 discipline（ADR-0004；ADR-0029 S3 改认前置重置命中）。"""
    request = state.request
    has_reset = bool(reset_presteps(request.prestep))
    if not has_reset and not state.route.is_fresh:
        hit = admitted.session_start
        if hit is not None:
            turn = state.session.turn
            is_fresh = isinstance(turn, int) and not isinstance(turn, bool) and turn == 0
            if not is_fresh:
                turn_desc = (
                    f"turn={turn}"
                    if isinstance(turn, int) and not isinstance(turn, bool)
                    else "turn 未知"
                )
                if hit.prefix == "$":
                    hint = ('Codex 推荐 --prestep "/clear"，也接受 /new 或 /compact'
                            '（保留摘要），补上前置后用同一放行 id 重试')
                else:
                    hint = ("补 --prestep \"/new\"／\"/clear\"／\"/compact\"（agy/pi 认 /new／/compact，"
                            "claude 认 /clear，codex 认 /new／/clear）后用同一放行 id 重试")
                raise DispatchError(
                    "reset_required",
                    f"提示词第 {hit.lineno} 行调用会话起始 skill {hit.command}，"
                    f"目标当前 {turn_desc}（非全新空会话）：必须先重置目标会话，"
                    "前置里没有重置命令",
                    [hint,
                     "清单与边界见 SKILL.md「会话起始 skill」；工作流出处 /ask-matt"],
                    returncode=2)


def open_ledger(state, admitted):
    """阶段 5 open_ledger：发送前再核文件未变，写首版台账（消耗放行 id 的唯一动作）。"""
    request = state.request
    # 复核读失败映射既有 prompt_unreadable（ADR-0024）：提示词中途消失保持既有语义。
    try:
        recheck = admitted.prompt_path.read_bytes()
    except OSError as e:
        raise DispatchError("prompt_unreadable", f"读不到提示词文件：{e}", [])
    if hashlib.sha256(recheck).hexdigest() != admitted.sha:
        raise DispatchError("prompt_changed", "提示词文件在预检期间被改动，不发送", [])
    # Journal.open 是消耗放行 id 的唯一动作：runs 目录在 open 里建、首版落盘。
    initial = {
        "release_id": request.release_id,
        "task_name": state.task_name,
        "target": request.target,
        "prompt_path": str(admitted.prompt_path),
        "prompt_sha256": admitted.sha,
        "anchor": admitted.anchor,
        "prestep": [{"command": spec.command}
                    for spec in prestep_specs(request, state.route)],
        "launch": request.launch,
        "cwd": request.cwd,
        "display_name": request.display_name,
        "space": request.space,
    }
    # 预检期 facts 全量补写（ADR-0022 决定 2 改判，ADR-0027 决定 5 配套）：预检领养
    # （既有/复活路径）在写台账前，无 phase 可记；open 时已进 ctx 的 facts
    # （target_address/workspace/pane_adopted/space_* 与各告警）全量写进首版台账，
    # 键序稳定（字典序）；同名键（space 请求回显）同值覆盖、位置不变。缺的键不补造
    # null，此后 fact() 照旧即时镜像。
    for key in sorted(state.facts):
        initial[key] = state.facts[key]
    initial.update({
        "phase": "sending",
        "created_at": now_iso(),
    })
    state.journal.open(initial)


def bring_up(state, herdr):
    """阶段 6 bring_up：Route 四条实现路（create 前置链、revive 原地复活、
    replace 关旧重建、existing 空）。

    ADR-0031 部分推翻 ADR-0029 S4：带 `--launch` 且同名 live 终端满足四闸时，
    replace 路先关旧、确认 finished、再同名创建；其余路径仍永不 kill。
    """
    request = state.request
    route = state.route
    if route is Route.create:
        do_create(state, herdr, request)
        adopt(state, herdr, state.target, False)
        wait_launch_agent(state, herdr)
    elif route is Route.revive:
        # 复活（ADR-0009）：不 run、不重写标签；原地重发启动命令→等 agent 就绪
        # （领养已在预检做过）。名字/cwd/终端级历史不动，会话是空的。
        send_launch_command(state, herdr, request.launch)
        wait_launch_agent(state, herdr)
    elif route is Route.replace:
        # 先关旧（意图→复核→kill→有界等 finished），再走一次现有创建流程。
        replace_old_terminal(state, herdr)
        try:
            do_create(state, herdr, request)
            # 新地址由创建流程绑定到 state.target；台账镜像在创建返回后落盘，
            # 创建函数不必知道自己在替换哪一轮。
            state.fact("replace_new_address", state.target)
            adopt(state, herdr, state.target, False)
            wait_launch_agent(state, herdr)
        except DispatchError as e:
            raise replace_context_error(state, e)


def name_tab(state, herdr):
    """阶段 7 name_tab（ADR-0010）：领养复核 pane 落地后、前置/主任务发送前。"""
    request = state.request
    if request.display_name is not None:
        apply_display_name(state, herdr, state.target, request.display_name)


def send_prestep(state, herdr):
    """阶段 8 send_prestep（ADR-0029 S3）：按序逐条发前置，每条等落定再发下一条。

    所有前置共用一个 21600 秒（6 小时）墙钟截止（主任务墙钟另从发送成功起计）；
    新鲜会话逐条跳过重置命中并记 `reset_skipped`（只记被跳过的），其余照发。台账
    `prestep` 逐条记字面命令、是否跳过与发送/落定收据。
    """
    request = state.request
    deps = state.deps
    specs = prestep_specs(request, state.route)
    records = [{"command": spec.command} for spec in specs]
    skipped = []
    deadline = deps.monotonic() + WALL_CLOCK_S
    for i, spec in enumerate(specs):
        if spec.skipped:
            records[i] = {"command": spec.command, "skipped": True,
                          "skip_reason": "fresh_launch"}
            skipped.append(spec.command)
            state.fact("prestep", records)
            state.fact("reset_skipped", skipped)
            continue
        state.phase("prestep_sending")
        pre_send, pre_resent = do_send(state, herdr, spec.command)
        records[i] = {"command": spec.command, "send": pre_send,
                      "resent": pre_resent}
        state.fact("prestep", records)
        state.phase("prestep_waiting")
        wait_for_reset(deps, herdr, state.target, deadline)
        records[i] = {"command": spec.command, "send": pre_send,
                      "resent": pre_resent, "done_at": now_iso()}
        state.fact("prestep", records)
        state.phase("prestep_done")


def send_main(state, herdr, admitted):
    """阶段 9 send_main：墙钟从主任务发送成功起计，不重置。"""
    deps = state.deps
    state.started = deps.monotonic()
    send, resent = do_send(state, herdr, admitted.text)
    state.baseline = send["turn"]
    state.phase("sent_waiting", sent_at=now_iso(), send=send, resent=resent)


def await_result(state, herdr):
    """阶段 10 await_result：hc wait 事件循环加落定复核。"""
    deadline = state.started + WALL_CLOCK_S
    state.final = wait_for_result(state.deps, herdr, state.target,
                                  state.baseline, deadline)


def _complete_reasons(echo_reason=None, truncated=False):
    """complete_reason 单一拼装（ADR-0027 决定 3；#149 收为三值）：次序 echo→truncated。

    列表形态、可多值并存；空列表＝完整且干净。折叠判据命中（ADR-0019）已退出值域、
    只进台账 turn_fold_hits（#149），不在本函数。readback 与 deliver_reply 共用，
    保证两个阶段对同一轮给出同一判据次序。
    """
    reasons = []
    if echo_reason:
        reasons.append(echo_reason)
    if truncated:
        reasons.append("truncated")
    return reasons


def readback(state, herdr, admitted):
    """阶段 11 readback：回读＋断轮＋折叠/截断判据，落盘 raw／turn。

    完整性判据（ADR-0027 决定 3；#149 收为三值）：回读触及 1000 行上限→truncated
    （保守标记，宁多标待复核、不静默丢开头）；回声未命中/剥离发散的标记由下一阶段
    剥回声补齐。折叠判据命中（ADR-0019）不再进 complete_reason，只进台账
    turn_fold_hits 作诊断（#149）。锚点命中与否只进台账（result 的 anchor_found 退役）。
    断轮过程键（ADR-0028 决定 5）：turn_cut_layer（aligned／anchor_fallback／whole）
    与 turn_cut_skipped（干净层实际跳过的行首装饰原文）只进台账，result/通知零新键。
    """
    deps = state.deps
    read = herdr.readback(state.target, READ_LINES)
    screen = read.text
    anchor_found = verbatim_present(admitted.anchor, screen)
    turn_text, echo_found, cut_line, cut_layer, cut_skipped = cut_turn(
        screen, admitted.anchor, admitted.text)
    # 触及上限＝返回行数达到请求的 1000 行；保守标 truncated（ADR-0027 决定 3）。
    truncated = len(screen.splitlines()) >= READ_LINES
    reasons = _complete_reasons(truncated=truncated)
    complete = not reasons
    elapsed = round(deps.monotonic() - state.started, 1)
    admitted.raw_path.write_text(screen, encoding="utf-8", newline="")
    admitted.turn_path.write_text(turn_text, encoding="utf-8", newline="")
    state.turn_text = turn_text
    state.echo_found = echo_found
    state.truncated = truncated
    state.complete = complete
    state.complete_reason = reasons
    state.phase(
        "read", read_at=now_iso(),
        turn=state.final.turn, status=state.final.status_state,
        elapsed_s=elapsed, chars=len(screen),
        echo_found=echo_found, turn_cut_line=cut_line, turn_chars=len(turn_text),
        turn_cut_layer=cut_layer, turn_cut_skipped=cut_skipped,
        turn_fold_hits=fold_hits(turn_text, admitted.text),
        hc_read={"complete": read.raw.get("complete"), "how": read.raw.get("how"),
                 "why": read.raw.get("why")},
        complete=complete, complete_reason=reasons, anchor_found=anchor_found,
        run_record=str(admitted.turn_path), raw_record=str(admitted.raw_path),
        turn_record=str(admitted.turn_path),
    )


def deliver_reply(state, admitted):
    """阶段 12 deliver_reply：剥回声＋投递（ADR-0027 决定 2/3，原 extract_verify）。

    回复全文＝断轮段剥掉回声后、从本轮提示词之后到段末的逐字原文；不设上限、不
    截断、不过滤 TUI 杂物。回声未命中→整段＋whole_segment；剥离发散→整段＋
    echo_degraded。与 truncated 合并成一条 complete_reason（可多值）；折叠命中只进
    台账、不在值域内（#149）。complete:false 不阻断投递、不新增 error。run_record
    指本轮原料 .turn.md。
    """
    if state.echo_found:
        reply, echo_reason = strip_echo(state.turn_text, admitted.text)
    else:
        reply, echo_reason = state.turn_text, "whole_segment"
    reasons = _complete_reasons(echo_reason, state.truncated)
    state.reply = reply
    state.complete = not reasons
    state.complete_reason = reasons
    state.phase("reply_stripped", reply_chars=len(reply),
                complete=state.complete, complete_reason=reasons,
                run_record=str(admitted.turn_path))


def finish(state):
    """阶段 13 finish：记 done 终态并投影出 Outcome（过程细节已由 readback 进台账）。"""
    state.phase("done", done_at=now_iso())
    return Outcome(0, state.project(True), state.result_path)


def run(request, deps):
    """跑完一轮，返回 Outcome；永不外抛 DispatchError（ADR-0020 决定 2）。

    只捕 DispatchError；非预期异常照旧冒泡。中途本地 IO 的 OSError 顶层兜底
    映射 io_failed（ADR-0024），走同一 error 出口。
    """
    state = RunState(request, deps)
    try:
        return _run(state)
    except DispatchError as e:
        return _error_outcome(state, e)
    except OSError as e:
        return _error_outcome(state, io_failed_error(e, state.ledger_opened))


def _error_outcome(state, e):
    """统一 error 出口：尽力写终态台账（Journal.fail 内部吞 OSError）、部分状态机械带出。"""
    state.journal.fail(e.kind, e.message)
    state.error = e
    return Outcome(e.returncode, state.project(False), state.result_path)


def _run(state):
    """一轮的直线编排；13 个具名阶段次序一步不动（ADR-0020 决定 5）。

    分流只发生一次（locate 的 Route），此后各路共用同一条直线。
    """
    herdr = Herdr(state.deps)
    admitted = admit(state)
    locate(state, herdr)
    preflight(state, herdr)
    discipline(state, admitted)
    open_ledger(state, admitted)
    bring_up(state, herdr)
    name_tab(state, herdr)
    send_prestep(state, herdr)
    send_main(state, herdr, admitted)
    await_result(state, herdr)
    readback(state, herdr, admitted)
    deliver_reply(state, admitted)
    return finish(state)

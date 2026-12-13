"""harness.py — 唯一 harness（T3，ADR-0016 决定 9）。

唯一知道 skills/loop/scripts 位置的地方：加载时放进 sys.path 并导出 dispatch。
run(...) 只做一件事：装配依赖对象、调用分发脚本入口、把返回码与产物整理成
测试可断言的东西。不解释业务含义。

全局副作用纪律（ADR-0016 决定 7）：时钟、环境变量、工具定位、命令层、webhook
出口与代理决议全走 Deps 注入；P2 已把残留的模块全局替换（hc_json/app_json/time/
find_tool/webhook_open/run_cmd/proxy_for）全部收口，harness 不再
赋值任何 dispatch 全局。harness 不作用域内改写 os.environ（ADR-0016 决定 7）。
"""
import contextlib
import io
import json
import sys
import types
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "loop" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import dispatch  # noqa: E402,F401  （导出给测试文件）
import pipeline  # noqa: E402,F401  （导出给测试文件）


class VirtualClock:
    """虚拟时钟：sleep 只推进虚拟时间，不真睡（ADR-0016 决定 3）。

    read_step > 0 时，每次 `monotonic()` 调用也推进同等秒数。只有墙钟超时场景需要
    这个可选模式：删掉时间旋钮后，超时靠固定上限＋「读即推进」在少量轮询内触发，
    不真睡、也不会把上千次轮询写进快照。默认 0 保持「读不推进」（既有用例不变）。
    """

    def __init__(self, *, read_step=0.0):
        self.t = 0.0
        self.read_step = read_step

    def monotonic(self):
        self.t += self.read_step
        return self.t

    def sleep(self, s):
        self.t += s


def _argv_value(argv, flag):
    """机械取 argv 里某 flag 的值（产物路径定位用，不解释业务）。"""
    argv = list(argv)
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def default_locate(name, probe_dirs=None):
    """默认工具定位桩：任何名字都返回假路径。需要「缺工具」的用例在自己的
    locate 里对目标名返回 None，其余委托这里（不重复假路径前缀）。"""
    return "/fake/" + name


def run(argv, *, world, env=None, locate=None, http_open=None,
        run_cmd=None, clock=None, proxy_resolution=None, webhook_env_path=None):
    """装配 Deps、跑一轮 dispatch.main、整理返回码与产物。

    world：FakeHerdr（两个命令层入口填进 Deps 的 hc_json/app_json 字段）。
    env：隔离环境变量映射（交给 Deps.env；不再改写 os.environ）。测试须带
    TMPDIR：本地记录根由生产同一推导从它得到（TMPDIR/loop），不落到真实 /tmp/loop。
    locate/http_open/run_cmd/proxy_resolution：可选依赖覆盖；clock 缺省虚拟时钟。
    webhook_env_path：凭据文件路径；缺省指到隔离 TMPDIR 下（不存在），测试不碰
    真实 checkout 里可能存在的 skills/loop/webhook.env。
    返 SimpleNamespace：rc、stdout、stderr、result（stdout JSON）、
    ledger（落盘 JSON，存在才读）、各产物路径与 loop_dir。
    """
    clock = clock if clock is not None else VirtualClock()
    env_map = dict(env or {})
    assert env_map.get("TMPDIR"), "harness.run 须经 env 注入 TMPDIR（隔离本地记录根）"
    locate = locate if locate is not None else default_locate
    if webhook_env_path is None:
        webhook_env_path = Path(env_map["TMPDIR"]) / "webhook.env"
    deps = dispatch.Deps(hc_json=world.hc_json, app_json=world.app_json,
                         monotonic=clock.monotonic, sleep=clock.sleep,
                         env=env_map, locate=locate, http_open=http_open,
                         run_cmd=run_cmd,
                         proxy_resolution=proxy_resolution,
                         webhook_env_path=webhook_env_path)
    out, err = io.StringIO(), io.StringIO()
    # 依赖全经 Deps 注入（含 env），不触碰任何模块全局或 os.environ。
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = dispatch.main(list(argv), deps=deps)
    stdout = out.getvalue()
    result = json.loads(stdout.strip()) if stdout.strip() else None
    loop_dir = str(pipeline.local_loop_dir(deps))
    rid = _argv_value(argv, "--release-id")
    runs = Path(loop_dir) / "runs" if loop_dir and rid else None
    ledger_path = runs / (rid + ".json") if runs else None
    result_path = runs / (rid + ".result.json") if runs else None
    raw_path = runs / (rid + ".raw.md") if runs else None

    def read_json(p):
        # is_file 而非 exists：IO 故障注入可能把产物路径变成目录（#111），
        # 不可读即视同不存在，harness 不崩、测试照常断言外部行为。
        if p is not None and p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    return types.SimpleNamespace(
        rc=rc, stdout=stdout, stderr=err.getvalue(), result=result,
        ledger=read_json(ledger_path),
        ledger_path=ledger_path, result_path=result_path,
        raw_path=raw_path, loop_dir=loop_dir)

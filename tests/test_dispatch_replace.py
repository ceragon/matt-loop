#!/usr/bin/env python3
"""test_dispatch_replace.py — 同名空闲会话替换（#182，ADR-0031）。

跑法：python3 tests/test_dispatch_replace.py
缝：唯一业务缝 harness.run（真实 CLI 参数 ＋ FakeHerdr ＋ 虚拟时钟）；断言只看
退出码、stdout/result、磁盘台账、假世界 sends/hc_calls/app_calls/command_log，
以及 SnapshotWorld 在命令到达时读到的台账时序。

覆盖 spec「Testing Decisions」六组：
  1 空闲替换成功（idle／done／同程序仍重建；先落关闭意图再 kill、只关旧地址一次、
    确认 finished 后才创建、启动命令与主任务各到新地址一次）
  2 预检拒绝（working/blocked/无标签/app 空/shell 异常；缺创建参数/缺显示名/GUI 未开）
  3 关闭前竞争（开工、turn 变化、自然结束、名字换绑 → 停轮，未 kill）
  4 关闭失败或结果不明（报错、回执形状异常、等待读数失败、延迟在限内落定、
    始终 live；重放 id 不再关）
  5 关闭后重建失败（第三方抢名 → launch_failed；建成后领养失败 → adopt_failed）
  6 未传 --launch 行为不变（原地址收主任务、零 kill/run）
"""
import tempfile
from pathlib import Path

import harness
from fake_herdr import FakeHerdr
from helpers import DISPLAY, LAUNCH, NAME, PROMPT, loop_root, tmp_env
import snapshot


def replace_world(*, status="idle", turn=5, app="claude-code", labels=None,
                  fg="agent", launch_effect="agent"):
    """live 同名 agent（默认四闸全满足）＋已落地 pane＋启动效果。"""
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg=fg, app=app, status=status,
                   turn=turn, labels={"loop": "1"} if labels is None else labels)
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t50"])
    w.will_launch(LAUNCH, launch_effect)
    return w


def run_round(w, rid, *, target=NAME, launch=LAUNCH, cwd="/proj",
              display_name=DISPLAY, space="main", td=None, clock=None,
              trace=False, world_factory=None, prompt=PROMPT):
    """装配 argv＋经唯一 harness.run 跑一轮；trace=True 时经 SnapshotWorld 记录
    每条命令到达时的台账（只观察，不比对金样）；world_factory 可包装世界（竞态注入）。
    返回 (harness 结果, td)。"""
    if td is None:
        td = tempfile.mkdtemp()
    pf = Path(td) / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    argv = ["--target", target, "--release-id", rid, "--prompt-file", str(pf)]
    if launch is not None:
        argv += ["--launch", launch]
        if cwd is not None:
            argv += ["--cwd", cwd]
    if display_name is not None:
        argv += ["--display-name", display_name]
    if space is not None:
        argv += ["--space", space]
    world = w
    if world_factory is not None:
        world = world_factory(w)
    if trace:
        ledger = loop_root(td) / "runs" / (rid + ".json")
        world = snapshot.SnapshotWorld(world, ledger, td)
    r = harness.run(argv, world=world, env=tmp_env(td), clock=clock)
    if r.ledger is not None:
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip()
    r.trace = getattr(world, "trace", None)
    return r, td


class MutateAfter:
    """世界包装：指定 hc 命令返回后注入一次世界变化，之后完全委派。

    command/argument 定位触发点：locate 的 `get`（按名字）构造「两次观察之间」的
    竞态；`kill` 构造第三方抢名等关闭后事件。"""

    def __init__(self, world, mutate, command, argument=None):
        self._world = world
        self._mutate = mutate
        self._command = command
        self._argument = argument
        self._fired = False

    def hc_json(self, hc_bin, args, timeout_s):
        ret = self._world.hc_json(hc_bin, args, timeout_s)
        if (not self._fired and args[0] == self._command
                and (self._argument is None or args[1] == self._argument)):
            self._fired = True
            self._mutate()
        return ret

    def app_json(self, app_bin, args, timeout_s):
        return self._world.app_json(app_bin, args, timeout_s)


def _kills(w):
    return [c for c in w.hc_calls if c[0] == "kill"]


def _runs(w):
    return [c for c in w.hc_calls if c[0] == "run"]


def _labels(w):
    return [c for c in w.hc_calls if c[0] == "label"]


def group1_success():
    # 1a idle：先落关闭意图再 kill，只关旧地址一次，确认 finished 后才创建
    w = replace_world(status="idle", turn=5)
    r, td = run_round(w, "rep-idle-1", trace=True)
    assert r.rc == 0 and r.result["ok"], r.result
    led = r.ledger
    intent = led["replace_intent"]
    assert intent["old_name"] == NAME and intent["old_address"] == "t50", intent
    assert intent["old_app"] == "claude-code" and intent["old_state"] == "idle", intent
    assert intent["old_turn"] == 5 and intent["intent_at"], intent
    assert [c for c in _kills(w)] == [["kill", "t50"]], w.hc_calls
    assert led["replace_kill"]["ok"] is True
    assert led["replace_kill"]["address"] == "t50"
    assert led["replace_finished_at"] and led["phase"] == "done", led
    assert w.hc_json(None, ["get", "t50"], 30)["state"] == "finished", "旧地址已结束"
    new_addr = led["target_address"]
    assert new_addr != "t50" and led["replace_new_address"] == new_addr, led
    # 命令序：kill 在 run 之前；kill 到达时台账已有关闭意图
    cmds = [c[0] for c in w.hc_calls]
    assert cmds.index("kill") < cmds.index("run"), cmds
    kill_entry = next(e for e in r.trace if e["command"] == "hc kill")
    assert kill_entry["phase"] == "replace_killing", kill_entry
    # 关闭意图在 kill 之前的命令收口处已落盘（复核 get 时可见），而非 kill 后才写
    intent_entry = next(e for e in r.trace
                        if "replace_intent" in (e["changes"] or {}))
    assert r.trace.index(intent_entry) < r.trace.index(kill_entry), r.trace
    run_entry = next(e for e in r.trace if e["command"] == "hc run")
    assert "replace_finished_at" in run_entry["changes"], "确认 finished 后才 run"
    # 启动命令、主任务各到新地址一次；旧地址零发送
    assert w.sends == [(new_addr, LAUNCH, False), (new_addr, PROMPT, True)], w.sends
    print("1a idle replace: intent->kill->finished->create, sends to new address ok")

    # 1b done 同样可替换
    w = replace_world(status="done", turn=9)
    r, td = run_round(w, "rep-done-1", prompt="$implement-spec 182")
    assert r.rc == 0 and r.result["ok"], r.result
    assert r.ledger["replace_intent"]["old_state"] == "done"
    assert r.ledger["replace_intent"]["old_turn"] == 9
    assert [c for c in _kills(w)] == [["kill", "t50"]]
    assert r.ledger["replace_finished_at"] is not None
    assert w.sends == [(r.ledger["target_address"], LAUNCH, False),
                       (r.ledger["target_address"], "$implement-spec 182", True)]
    print("1b done replace: idle/done both replaceable ok")

    # 1c 同程序仍重建：旧 app=claude-code，启动命令仍是 claude（不比对程序名）
    w = replace_world(status="idle", app="claude-code")
    r, td = run_round(w, "rep-same-1")
    assert r.rc == 0 and r.result["ok"], r.result
    assert [c for c in _kills(w)] == [["kill", "t50"]], "同程序也必须重建"
    assert r.ledger["replace_new_address"] != "t50"
    print("1c same program still rebuilt: program name never compared ok")

    # 1d 换程序同样走替换（旧 app=qoder，启动命令 claude）
    w = replace_world(status="idle", app="qoder")
    r, td = run_round(w, "rep-swap-1")
    assert r.rc == 0 and r.result["ok"], r.result
    assert [c for c in _kills(w)] == [["kill", "t50"]]
    print("1d different program replaced ok")


def _assert_no_side_effects(w):
    assert _kills(w) == [] and _runs(w) == [] and w.sends == [], \
        (w.hc_calls, w.sends)


def group2_precheck_rejects():
    # 2a working / blocked：走既有路径预检 not_idle，零 kill/run/send、id 不消耗
    for status in ("working", "blocked"):
        w = replace_world(status=status)
        r, _ = run_round(w, "rep-pre-%s" % status)
        assert r.rc == 1 and r.result["error"]["kind"] == "not_idle", r.result
        _assert_no_side_effects(w)
        assert r.ledger is None, "预检拒绝不开账（id 不消耗）"
    print("2a working/blocked: preflight not_idle, zero kill/run/send, id kept ok")

    # 2b 无 loop 标签 → session_occupied
    w = replace_world(labels={})
    r, _ = run_round(w, "rep-pre-nolabel")
    assert r.rc == 1 and r.result["error"]["kind"] == "session_occupied", r.result
    _assert_no_side_effects(w)
    assert r.ledger is None
    print("2b no loop label: session_occupied, no side effects ok")

    # 2c status.app 空（herdr 认不出）→ session_occupied
    w = replace_world(app="")
    r, _ = run_round(w, "rep-pre-noapp")
    assert r.rc == 1 and r.result["error"]["kind"] == "session_occupied", r.result
    assert "认不出" in r.result["error"]["message"]
    _assert_no_side_effects(w)
    print("2c empty status.app: session_occupied ok")

    # 2d shell 异常态（前台 shell 但 status 非 null）→ session_occupied
    w = replace_world(fg="shell")
    w.set_status("t50", "idle")
    r, _ = run_round(w, "rep-pre-shellabnormal")
    assert r.rc == 1 and r.result["error"]["kind"] == "session_occupied", r.result
    _assert_no_side_effects(w)
    print("2d shell abnormal: session_occupied ok")

    # 2e 缺创建参数（--launch 无 --cwd）→ bad_args rc2，零 hc 调用
    w = replace_world()
    r, _ = run_round(w, "rep-pre-pair", cwd=None)
    assert r.rc == 2 and r.result["error"]["kind"] == "bad_args", r.result
    assert w.hc_calls == [] and w.sends == [] and r.ledger is None
    print("2e missing --cwd: bad_args rc2, zero hc calls, id kept ok")

    # 2f 缺显示名 → display_name_required rc2，零 kill/run/send、id 不消耗
    w = replace_world()
    r, _ = run_round(w, "rep-pre-display", display_name=None)
    assert r.rc == 2 and r.result["error"]["kind"] == "display_name_required", r.result
    _assert_no_side_effects(w)
    assert r.ledger is None
    print("2f missing --display-name: display_name_required rc2, no side effects ok")

    # 2g GUI 未开 → 预检 adopt_failed，零关闭零创建零发送、id 不消耗
    w = replace_world()
    w.app_closed()
    r, _ = run_round(w, "rep-pre-appclosed")
    assert r.rc == 1 and r.result["error"]["kind"] == "adopt_failed", r.result
    _assert_no_side_effects(w)
    assert r.ledger is None
    print("2g GUI closed: precheck adopt_failed, zero close/create/send, id kept ok")

    # 2h 领养目标不可解析 → 预检 adopt_failed(space_not_found)，id 不消耗
    w = replace_world()
    r, _ = run_round(w, "rep-pre-nospace", space="no-such")
    assert r.rc == 1 and r.result["error"]["kind"] == "adopt_failed", r.result
    _assert_no_side_effects(w)
    assert r.ledger is None
    print("2h unresolvable --space: precheck adopt_failed, id kept ok")


def group3_recheck_races():
    cases = [
        ("started-working", lambda w: w.set_status("t50", "working")),
        ("turn-changed", lambda w: w.set_turn("t50", 6)),
        ("finished-naturally", lambda w: w.session_killed_externally("t50")),
        ("name-rebound", lambda w: (w.set_name("t50", None),
                                    w.add_terminal(address="t51", name=NAME))),
    ]
    for label, mutate in cases:
        w = replace_world()
        r, _ = run_round(w, "rep-race-%s" % label,
                         world_factory=lambda world, m=mutate: MutateAfter(
                             world, lambda: m(w), "get", NAME))
        assert r.rc == 1 and r.result["error"]["kind"] == "not_idle", (label, r.result)
        assert _kills(w) == [], (label, "旧地址不得被关闭")
        assert _runs(w) == [] and w.sends == [] and _labels(w) == [], label
        assert "两次观察之间" in r.result["error"]["message"], r.result
        assert r.ledger is not None and r.ledger["phase"] == "error:not_idle", r.ledger
        assert r.ledger["replace_intent"]["old_address"] == "t50", r.ledger
        assert r.ledger["replace_recheck"]["changes"], r.ledger
        if label == "name-rebound":
            # 新占用者（t51）零 kill/label/send；旧地址也未被误杀
            assert w.hc_json(None, ["get", "t51"], 30)["state"] == "live"
    print("3 recheck races: state/turn/finish/name change stops round, zero kill ok")


def group4_close_failures():
    # 4a kill 报错 → replace_failed rc1、零创建、台账可追查
    for kind in ("unavailable", "hc_output"):
        w = replace_world()
        w.fail("kill", "error", kind=kind)
        r, _ = run_round(w, "rep-kill-err-%s" % kind)
        assert r.rc == 1 and r.result["error"]["kind"] == "replace_failed", r.result
        msg = r.result["error"]["message"]
        assert "t50" in msg and "kill" in msg and kind in msg, msg
        assert len(_kills(w)) == 1, "kill 一轮至多一次"
        assert _runs(w) == [] and w.sends == [], "关闭失败零创建"
        led = r.ledger
        assert led["replace_intent"]["old_address"] == "t50"
        assert led["replace_kill"]["ok"] is False
        assert led["replace_kill"]["step"] == "kill"
        assert led["replace_kill"]["address"] == "t50"
        assert led["replace_kill"]["kind"] == kind
        assert "replace_finished_at" not in led
        assert led["phase"] == "error:replace_failed"
    print("4a kill error: replace_failed rc1, zero create ok")

    # 4b 成功但结束延迟：限时内落定 → 继续创建
    w = replace_world()
    w.delay("kill", "land_after", after=3)
    r, _ = run_round(w, "rep-kill-delayed")
    assert r.rc == 0 and r.result["ok"], r.result
    assert len(_kills(w)) == 1
    assert r.ledger["replace_finished_at"], r.ledger
    assert _runs(w) and _runs(w)[0][0] == "run"
    assert r.ledger["target_address"] != "t50"
    print("4b delayed finish within window: confirmed finished then create ok")

    # 4c 始终 live（回执成功但效果不落地）：超时报 replace_failed、零创建
    w = replace_world()
    w.fail("kill", "noop")
    r, _ = run_round(w, "rep-kill-never")
    assert r.rc == 1 and r.result["error"]["kind"] == "replace_failed", r.result
    assert "未确认 finished" in r.result["error"]["message"], r.result
    assert len(_kills(w)) == 1 and _runs(w) == [] and w.sends == []
    led = r.ledger
    assert "replace_finished_at" not in led
    assert led["replace_error"]["step"] == "wait_finished"
    assert led["replace_kill"]["ok"] is True
    print("4c always live: bounded wait times out -> replace_failed, zero create ok")

    # 4d 已消耗的 id 无法重做关闭：同 id 重跑撞 duplicate_release，零新 kill
    w = replace_world()
    r, td = run_round(w, "rep-replay-ok")
    assert r.rc == 0 and len(_kills(w)) == 1
    r2, _ = run_round(w, "rep-replay-ok", td=td)
    assert r2.rc == 1 and r2.result["error"]["kind"] == "duplicate_release", r2.result
    assert len(_kills(w)) == 1, "重放不得再次关闭"
    print("4d consumed id replay: duplicate_release, no second kill ok")

    # 4e 回执成功后、等待 finished 的 hc get 读取失败 → replace_failed、零创建
    # 第 1 次 get 是 locate（按名字），第 2 次是 kill 前复核（旧地址），第 3 次是
    # 等 finished 的首次读取。
    w = replace_world()
    w.fail("get", "error", nth=3)
    r, _ = run_round(w, "rep-wait-getfail")
    assert r.rc == 1 and r.result["error"]["kind"] == "replace_failed", r.result
    msg = r.result["error"]["message"]
    assert "t50" in msg and "等待 finished 时读取失败" in msg, msg
    assert "unavailable" in msg, msg
    assert len(_kills(w)) == 1 and _runs(w) == [] and w.sends == [], "零创建零发送"
    led = r.ledger
    assert led["replace_kill"]["ok"] is True
    assert "replace_finished_at" not in led
    assert led["replace_error"]["step"] == "wait_finished"
    assert led["replace_error"]["kind"] == "unavailable"
    assert led["replace_error"]["last_observed"]["state"] == "未观测"
    assert led["phase"] == "error:replace_failed"
    print("4e wait-finished read failure: replace_failed rc1, zero create ok")

    # 4f kill 回执形状异常 → replace_failed，不得记 replace_kill.ok=true
    bad_receipts = [
        ("not-object", "not-a-dict", "回执不是对象"),
        ("missing-address", {"state": "finished"}, "回执缺地址"),
        ("wrong-address", {"address": "t99", "state": "finished"}, "与旧地址不符"),
        ("bad-state", {"address": "t50", "state": "weird"}, "不在 live/finished"),
    ]
    for label, raw, want in bad_receipts:
        w = replace_world()
        w.kill_receipt(raw)
        r, _ = run_round(w, "rep-bad-receipt-%s" % label)
        assert r.rc == 1 and r.result["error"]["kind"] == "replace_failed", r.result
        msg = r.result["error"]["message"]
        assert "t50" in msg and "kill 回执异常" in msg and want in msg, (label, msg)
        # 最后观测取复核拿到的事实（live/idle/turn 5），不是开账时的 intent 值
        assert "state=live" in msg and "status=idle" in msg and "turn=5" in msg, \
            (label, msg)
        assert len(_kills(w)) == 1 and _runs(w) == [] and w.sends == [], label
        led = r.ledger
        assert led["replace_kill"]["ok"] is False, (label, led["replace_kill"])
        assert led["replace_kill"]["reason"] == "bad_receipt", led["replace_kill"]
        assert "replace_finished_at" not in led, label
        assert led["phase"] == "error:replace_failed"
    print("4f malformed kill receipts: replace_failed, ok:false, zero create ok")


def group5_rebuild_failures():
    # 5a 旧地址已关后第三方抢先同名创建 → launch_failed；抢名者零 label/send
    w = replace_world()

    def third_party(world):
        world.add_terminal(address="t60", name=NAME, fg="agent",
                           status="idle", turn=1)

    r, _ = run_round(w, "rep-taken", world_factory=lambda world: MutateAfter(
        world, lambda: third_party(w), "kill"))
    assert r.rc == 1 and r.result["error"]["kind"] == "launch_failed", r.result
    msg = r.result["error"]["message"]
    assert "旧终端 t50 已关" in msg, msg
    assert "未建成" in msg, msg
    assert "name_taken" in msg, msg
    assert len(_runs(w)) == 1, "只调一次创建流程"
    assert _labels(w) == [], "抢名者零 label"
    assert w.sends == [], "抢名者零 send"
    assert w.hc_json(None, ["get", "t60"], 30)["labels"] == {}
    led = r.ledger
    assert led["replace_kill"]["ok"] is True and led["replace_finished_at"]
    assert "launched" not in led and "replace_new_address" not in led
    print("5a third-party name_taken: launch_failed, winner zero label/send ok")

    # 5b 新地址已建但领养失败 → adopt_failed；message 说清旧已关、新已建
    w = replace_world()
    w.fail("terminal.keep", "noop")
    r, _ = run_round(w, "rep-adopt-fail")
    assert r.rc == 1 and r.result["error"]["kind"] == "adopt_failed", r.result
    msg = r.result["error"]["message"]
    led = r.ledger
    new_addr = led["target_address"]
    assert new_addr != "t50" and led["replace_new_address"] == new_addr
    assert "旧终端 t50 已关" in msg and ("新终端已建（%s）" % new_addr) in msg, msg
    assert led["launched"] is True and led["replace_finished_at"]
    assert w.sends == [(new_addr, LAUNCH, False)], w.sends
    assert led["phase"] == "error:adopt_failed"
    print("5b adopt failure after create: adopt_failed distinguishes partial state ok")


def group6_reuse_unchanged():
    # 6a 复用轮省略 --launch：原地址收主任务，零 kill/run
    w = helpers_world()
    r, _ = run_round(w, "rep-reuse-1", target="t99", launch=None,
                     display_name=None)
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", PROMPT, True)], w.sends
    assert _kills(w) == [] and _runs(w) == [] and _labels(w) == []
    assert r.ledger["phase"] == "done"
    print("6a reuse without --launch: main sent to old address, zero kill/run ok")

    # 6b 可识别的另一种 agent 仍走既有（不比较程序名）
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", fg="wrong", status="idle",
                   turn=3, labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    r, _ = run_round(w, "rep-reuse-grok", target="t99", launch=None,
                     display_name=None)
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", PROMPT, True)] and _kills(w) == [] and _runs(w) == []
    print("6b another recognizable agent: existing reuse, zero kill/run ok")

    # 6c 既有 working 会话沿用 not_idle 语义
    w = helpers_world(status="working")
    r, _ = run_round(w, "rep-reuse-working", target="t99", launch=None,
                     display_name=None)
    assert r.rc == 1 and r.result["error"]["kind"] == "not_idle", r.result
    assert _kills(w) == [] and _runs(w) == [] and w.sends == []
    print("6c existing working: not_idle unchanged, zero kill/run ok")


def helpers_world(*, status="idle"):
    """既有 idle agent t99＋pane 已在（复用轮回退基线）。"""
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", status=status,
                   labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    return w


def main():
    group1_success()
    group2_precheck_rejects()
    group3_recheck_races()
    group4_close_failures()
    group5_rebuild_failures()
    group6_reuse_unchanged()
    print("ALL REPLACE TESTS PASSED")


if __name__ == "__main__":
    main()

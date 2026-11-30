#!/usr/bin/env python3
"""test_dispatch_space.py — 空间定位测试（#43 grill 定稿，ADR-0011；ADR-0029 S5 收窄）。

跑法：python3 tests/test_dispatch_space.py
缝：唯一业务缝 harness.run（CLI 契约，T5b/ADR-0021）；场景用 FakeHerdr 世界方法与旋钮构造，
断言只认 stdout 一行 JSON、退出码、台账/result 文件、假世界 sends/hc_calls/app_calls 日志。
--space 必传，两态解析：sp 前缀→id 直配；其余→名（唯一匹配，重名 bad_args，不存在
space_not_found）。路径态已随 S5 退场：/ 或 ~ 开头的值按名解析、零匹配即报错，
不建空间、无 space.new。
覆盖：
  1 CLI 静态契约：--space 缺失 argparse 拒；空串 bad_args。
  2 名唯一：select→status 复核→keep→ls 复核（含所在空间）→还原；pane 落目标空间。
  3 id 直配（sp 前缀）；id 不存在 space_not_found。
  4 目标==当前 shown：不 select、不还原（not_needed）。
  5 还原失败：只记 space_restore=failed，无 space_restore_warning，不丢放行。
  6 用户切走不还原（user_switched），领养照常成功。
  7 pane 已在：adopt 提前返回，不 select、不挪 pane，台账回显 space。
  8 零空间＋名：space_not_found，不自动建空间。
  9 keep 失败（keep_error/no_pane）也还原选中（finally 护栏）。
  10 select 已生效但复核不符：先走还原护栏再 select_error（焦点不滞留）。
  11 落地所在空间如实报 space_landed；S5 删落地复核告警，不丢放行。
  12 复活路径＋--space：补领养走空间定位后才发启动命令。
  13 创建路径＋--space：落目标空间、台账留痕；空间解析失败保留已建终端、id 消耗。
  14 命中空间无 id：space_not_found，不静默退化为不定位。
  15 名重名 bad_args（退出码 2、零发送、id 不消耗）。
  16 路径形值按名解析零匹配：adopt_failed，零 space.new、id 不消耗。
"""
import contextlib
import io
import json
import tempfile
from pathlib import Path

import harness
from harness import dispatch
from fake_herdr import FakeHerdr
from helpers import PROMPT, LAUNCH, NAME, DISPLAY, tmp_env, loop_root


def run_round(w, rid, *, target=NAME, launch=None, cwd=None,
              reset=None, model=None, prompt=PROMPT,
              pre_ledger=False, td=None, display_name="auto", space="main"):
    """装配 argv＋经唯一 harness.run 跑一轮（不替换任何全局）。返回 (rc, result, ledger, td)。
    td 可传入复用（同 id 重试）。display_name="auto"：带 --launch 时自动补 DISPLAY。"""
    if td is None:
        td = tempfile.mkdtemp()
    pf = Path(td) / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    ld = loop_root(td)
    if pre_ledger:
        (ld / "runs").mkdir(parents=True, exist_ok=True)
        (ld / "runs" / (rid + ".json")).write_text("{}", encoding="utf-8")
    argv = ["--target", target, "--release-id", rid,
            "--prompt-file", str(pf)]
    if launch is not None:
        argv += ["--launch", launch]
    if cwd is not None:
        argv += ["--cwd", cwd]
    if display_name == "auto":
        display_name = DISPLAY if launch is not None else None
    if display_name is not None:
        argv += ["--display-name", display_name]
    if reset is not None:
        argv += ["--prestep", "/" + reset]
    if model is not None:
        argv += ["--prestep", "/model " + model]
    if space is not None:
        argv += ["--space", space]
    r = harness.run(argv, world=w, env=tmp_env(td))
    if r.ledger is not None:
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip(), \
            "result 文件与 stdout 不一致"
    return r.rc, r.result, r.ledger, td


def _existing(w, address="t50"):
    """既有 idle agent（loop 标签符）。"""
    w.add_terminal(address=address, name=NAME, turn=5,
                   labels={"loop": "1", "loop-agent": "claude"})


def _main_space(w, panes=()):
    """main 空间；panes 决定哪些终端已有 pane（空＝无标签页条目）。"""
    sp = w.add_space(name="main")
    if panes:
        w.add_tab(sp, terminals=list(panes))
    return sp


def _two_spaces(w, panes=(), *, sp1_folder="/home", sp2_folder="/proj", sp2_name="proj"):
    """两个空间：sp1（main，活动）＋sp2（proj，目标）；panes 决定谁已有 pane。"""
    sp1 = w.add_space(id="sp1", name="main", folder=sp1_folder)
    if panes:
        w.add_tab(sp1, id="tb1", terminals=sorted(panes))
    w.add_space(id="sp2", name=sp2_name, folder=sp2_folder)


def _kinds(w):
    return [(c[0], c[1] if c[0] == "do" else None) for c in w.app_calls]


def _shown(w):
    """跑后经命令层入口只读复核当前选中（T4 先例）。"""
    return w.app_json(None, ["status"], 30)["space"]


def _entry_spaces(w, address):
    """跑后经命令层入口只读复核：终端条目所在的空间 id 列表。"""
    ls = w.app_json(None, ["ls"], 30)
    return [sp["id"] for sp in ls["spaces"]
            if any(t["terminal"] == address
                   for tb in sp["tabs"] for t in tb["terminals"])]


def main():
    # 1 CLI 静态契约：--space 缺失 argparse 拒；空串 bad_args
    base = ["--target", NAME, "--release-id", "r1", "--prompt-file", "p.txt"]
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            dispatch.parse_args(base)
        raise AssertionError("--space 应必传")
    except SystemExit as e:
        assert e.code == 2, e.code
    a = dispatch.parse_args(base + ["--space", "proj"])
    assert a.space == "proj"
    w = FakeHerdr()
    _existing(w)
    _main_space(w, panes=("t50",))
    rc, res, led, td = run_round(w, "space-empty-1", space="")
    assert rc == 2 and res["error"]["kind"] == "bad_args", res
    assert "space" not in res, "预检拒发台账未开，请求值不再随 result 交付"
    assert w.sends == [] and led is None, "空串拒发、id 不消耗"
    print("1 CLI static: --space required, empty -> bad_args rc2 ok")

    # 2 名唯一：select→复核→keep→ls 复核→还原；pane 落进目标空间
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    rc, res, led, td = run_round(w, "space-name-1", space="proj")
    assert rc == 0 and res["ok"], res
    assert _kinds(w) == [("status", None), ("ls", None),
                         ("do", "space.select"), ("status", None),
                         ("do", "terminal.keep"), ("ls", None),
                         ("status", None), ("do", "space.select"), ("status", None)], _kinds(w)
    assert json.loads(w.app_calls[2][2]) == {"id": "sp2"}, w.app_calls[2]
    assert json.loads(w.app_calls[4][2]) == {"terminal": "t50"}, w.app_calls[4]
    assert json.loads(w.app_calls[7][2]) == {"id": "sp1"}, "还原到原选中空间"
    assert _entry_spaces(w, "t50") == ["sp2"], "keep 应落进选中的目标空间"
    assert _shown(w) == "sp1", "选中还原"
    assert led["space"] == "proj" and led["workspace"] == "adopted", res
    # 预检领养 facts 开账时全量补写进台账（ADR-0022 决定 2 改判）；result 仍不交付。
    assert led["pane_adopted"] is True and led["space_selected"] == "sp2", res
    assert led["space_landed"] == "sp2" and led["space_restore"] == "restored", res
    assert "space_selected" not in res and "space_landed" not in res and "space_restore" not in res, res
    assert w.sends == [("t50", PROMPT, True)], w.sends
    print("2 unique name: select->keep->restore, pane in target space ok")

    # 3 id 直配（sp 前缀）；id 不存在 → space_not_found
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    rc, res, led, td = run_round(w, "space-id-1", space="sp2")
    assert rc == 0 and res["ok"], res
    assert json.loads(w.app_calls[2][2]) == {"id": "sp2"}
    assert _shown(w) == "sp1" and "space_selected" not in res and "space_restore" not in res, res
    assert led["space_selected"] == "sp2" and led["space_restore"] == "restored", res
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    rc, res, led, td = run_round(w, "space-id-miss", space="sp999")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert "adopt_reason" not in res and "sp999" in res["error"]["message"], res
    assert _kinds(w) == [("status", None), ("ls", None)] and w.sends == [] and led is None
    print("3 id direct match; missing id -> space_not_found ok")

    # 4 目标==当前 shown：不 select、不还原（not_needed）
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    w.user_switches_space()   # 用户已切到目标空间 sp2
    rc, res, led, td = run_round(w, "space-shown-1", space="proj")
    assert rc == 0 and res["ok"], res
    assert _kinds(w) == [("status", None), ("ls", None),
                         ("do", "terminal.keep"), ("ls", None)], _kinds(w)
    assert "space_restore" not in res and "space_selected" not in res, res
    assert _shown(w) == "sp2"
    assert led["space_restore"] == "not_needed" and led["space_selected"] == "sp2", res
    assert led["pane_adopted"] is True, res
    print("4 target==shown: no select, no restore (not_needed) ok")

    # 5 还原失败：只记 space_restore=failed，无 space_restore_warning，不丢放行
    for mode in ("error", "noop"):
        w = FakeHerdr()
        _existing(w)
        _two_spaces(w)
        w.fail("space.select", mode, nth=2)   # 第二次 select＝还原
        rc, res, led, td = run_round(w, "space-restore-%s" % mode,
                                     space="proj")
        assert rc == 0 and res["ok"], (mode, res)
        # 还原失败：焦点滞留目标空间 sp2（_shown 复核）；告警已随 S5 退场。
        assert _shown(w) == "sp2", (mode, res)
        assert "space_restore" not in res and "space_restore_warning" not in res, (mode, res)
        assert led["workspace"] == "adopted", "pane 落地仍是硬闸，还原失败不丢放行"
        assert led["space_restore"] == "failed", (mode, led)
        assert "space_restore_warning" not in led, (mode, led)
        assert w.sends == [("t50", PROMPT, True)], mode
    print("5 restore failure: space_restore=failed only, release kept ok")

    # 6 用户切走不还原（user_switched），领养照常成功
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    w.user_switches_space(on="terminal.keep")
    rc, res, led, td = run_round(w, "space-userswitch-1",
                                 space="proj")
    assert rc == 0 and res["ok"], res
    assert "space_restore" not in res and "space_restore_warning" not in res, res
    assert _shown(w) == "sp1", "不抢回用户的视图"
    assert not any(c[0] == "do" and c[1] == "space.select"
                   and json.loads(c[2]) == {"id": "sp1"} for c in w.app_calls), "不发还原 select"
    assert led["workspace"] == "adopted" and w.sends == [("t50", PROMPT, True)]
    assert led["space_restore"] == "user_switched" and "space_restore_warning" not in led, res
    print("6 user took over: skip restore, adopt succeeds ok")

    # 7 pane 已在：adopt 提前返回，不 select、不挪 pane，result 回显 space
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w, panes=("t50",))
    rc, res, led, td = run_round(w, "space-noop-1", space="proj")
    assert rc == 0 and res["ok"], res
    assert _kinds(w) == [("status", None), ("ls", None)], "pane 已在只读探测"
    assert led["space"] == "proj" and "space_selected" not in res and "space_restore" not in res
    # pane 已在提前返回：没发生的步骤不补造键（补写只取已进 ctx 的 facts）。
    assert "space_selected" not in led and "space_restore" not in led, led
    assert _shown(w) == "sp1", "选中不动"
    assert w.sends == [("t50", PROMPT, True)]
    print("7 pane present: early return, no select, request echoed ok")

    # 8 零空间＋名：space_not_found 不自动建
    w = FakeHerdr()
    _existing(w)
    rc, res, led, td = run_round(w, "space-zero-name", space="proj")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert "adopt_reason" not in res, res
    assert not any(c[0] == "do" and c[1] == "space.new" for c in w.app_calls), "零匹配不建空间"
    assert w.sends == [] and led is None
    print("8 zero-space + name: space_not_found, no space.new ok")

    # 9 keep 失败（keep_error/no_pane）也还原选中（finally 护栏）
    for mode, reason in (("error", "keep_error"), ("noop", "no_pane")):
        w = FakeHerdr()
        _existing(w)
        _two_spaces(w)
        w.fail("terminal.keep", mode)
        rc, res, led, td = run_round(w, "space-%s-restore" % reason,
                                     space="proj")
        assert rc == 1 and res["error"]["kind"] == "adopt_failed", (mode, res)
        assert "adopt_reason" not in res and "space_restore" not in res, (mode, res)
        assert _shown(w) == "sp1", "失败路径也还原选中"
        assert w.sends == [] and led is None, mode
    print("9 keep failure paths restore selection (finally guardrail) ok")

    # 10 select 已生效但复核不符（status 抖动/用户秒切）：先走还原护栏再 select_error
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    w.delay("space.select", "land_after", after=2, nth=1)   # 只首次 select 复核抖动
    rc, res, led, td = run_round(w, "space-flaky-1", space="proj")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert "adopt_reason" not in res, res
    assert not any(c[0] == "do" and c[1] == "terminal.keep" for c in w.app_calls), "keep 未发"
    assert "space_restore" not in res, "select 已生效，护栏把焦点还原"
    assert _shown(w) == "sp1", "焦点不被留在目标空间"
    assert w.sends == [] and led is None
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    w.fail("space.select", "error")
    rc, res, led, td = run_round(w, "space-selerr-1", space="proj")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert "adopt_reason" not in res, res
    assert _shown(w) == "sp1" and w.sends == [] and led is None
    print("10 select verify mismatch: restore guardrail then select_error; command error ok")

    # 11 落地所在空间：用户切走＋pane 落进用户空间 → space_landed 如实报，无告警
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    w.user_switches_space(on="terminal.keep")
    w.pane_lands_elsewhere()
    rc, res, led, td = run_round(w, "space-drift-1", space="proj")
    assert rc == 0 and res["ok"], res
    # pane 落进用户空间 sp1（≠目标 sp2）；S5 删落地复核告警，只记 space_landed。
    assert _entry_spaces(w, "t50") == ["sp1"], res
    assert "space_landed" not in res and "space_target_warning" not in res, res
    assert "space_restore" not in res and led["workspace"] == "adopted", res
    assert led["space_landed"] == "sp1" and led["space_restore"] == "user_switched", res
    assert "space_target_warning" not in led, "S5 删落地复核告警"
    assert w.sends == [("t50", PROMPT, True)], "pane 已落地，恒可见满足，不丢放行"
    print("11 landing recheck: space_landed recorded, no warning, release kept ok")

    # 12 复活路径＋--space：pane 缺补领养走空间定位，之后才发启动命令
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                   labels={"loop": "1", "loop-agent": "claude"})
    _two_spaces(w)
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "space-revive-1", launch=LAUNCH, cwd="/proj",
                                 space="proj")
    assert rc == 0 and res["ok"], res
    assert "space_selected" not in res and "space_restore" not in res, res
    assert _shown(w) == "sp1", "复活补领养后还原选中"
    assert "sp2" in _entry_spaces(w, "t50"), "复活补领养也落进目标空间"
    assert led["space_selected"] == "sp2" and led["space_landed"] == "sp2", res
    assert led["space_restore"] == "restored" and led["pane_adopted"] is True, res
    assert w.sends == [("t50", LAUNCH, False), ("t50", PROMPT, True)], w.sends
    print("12 revive path --space: re-adopt targets space before launch ok")

    # 13 创建路径＋--space：落目标空间、台账留痕；空间解析失败保留已建终端、id 消耗
    w = FakeHerdr()
    _two_spaces(w)
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "space-create-1", launch=LAUNCH, cwd="/proj",
                                 space="proj")
    assert rc == 0 and res["ok"], res
    addr = led["target_address"]
    assert "sp2" in _entry_spaces(w, addr), "创建路径 keep 也落进目标空间"
    assert _shown(w) == "sp1" and led["space_restore"] == "restored", res
    assert "space" not in res and "space_selected" not in res
    assert led["space"] == "proj" and led["space_selected"] == "sp2", "台账留痕"
    assert led["space_restore"] == "restored"
    w = FakeHerdr()
    _two_spaces(w)
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "space-create-miss", launch=LAUNCH, cwd="/proj",
                                 space="no-such")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert led["adopt_reason"] == "space_not_found", res
    assert led["launched"] is True and led["launch_sent"] is True, res
    assert w.hc_json(None, ["get", led["target_address"]], 30)["state"] == "live", "保留已建终端"
    assert led["phase"] == "error:adopt_failed", "id 消耗"
    assert not any(c[0] == "do" and c[1] == "space.new" for c in w.app_calls), "不建空间"
    print("13 create path --space: lands in target; resolution failure keeps terminal ok")

    # 14 命中空间无 id：不静默退化为不定位，报 space_not_found
    w = FakeHerdr()
    _existing(w)
    w.add_space(name="proj")
    w.hide_space_ids()
    rc, res, led, td = run_round(w, "space-noid-1", space="proj")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert "adopt_reason" not in res, res
    assert not any(c[0] == "do" and c[1] == "terminal.keep" for c in w.app_calls)
    print("14 matched space without id: space_not_found, no silent fallback ok")

    # 15 名重名 bad_args（退出码 2、零发送、id 不消耗）
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w, sp2_name="main")
    rc, res, led, td = run_round(w, "space-name-dup", space="main")
    assert rc == 2 and res["error"]["kind"] == "bad_args", res
    assert _kinds(w) == [("status", None), ("ls", None)] and w.sends == [] and led is None
    print("15 duplicated name: bad_args rc2, id unconsumed ok")

    # 16 路径形值按名解析零匹配：adopt_failed，零 space.new、id 不消耗
    w = FakeHerdr()
    _existing(w)
    _two_spaces(w)
    rc, res, led, td = run_round(w, "space-path-shaped", space="/tmp/example-none")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert led is None and w.sends == []
    assert not any(c[0] == "do" and c[1] == "space.new" for c in w.app_calls)
    print("16 path-shaped value is a name miss: adopt_failed, no space.new ok")

    print("ALL SPACE TESTS PASSED")


if __name__ == "__main__":
    main()

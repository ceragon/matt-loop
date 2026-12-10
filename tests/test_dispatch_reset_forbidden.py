#!/usr/bin/env python3
"""test_dispatch_reset_forbidden.py — 中途 skill 禁重置前置静态闸测试（#188，FakeHerdr 假世界）。

跑法：python3 tests/test_dispatch_reset_forbidden.py
覆盖：
  1 中途 skill（to-spec／to-tickets）× 三前缀（/、$、pi 的 /skill:）× 三种重置前置（/compact、
    /clear、/new）：写台账前拒发 reset_forbidden，rc=2、message 带 skill/行号/冲突
    前置、hints 只有一条；零 herdr/app 调用、零发送、id 不消耗、result.json 与 stdout
    逐字一致。
  2 带参重置前置（/compact now、/clear now、/new -x）同样命中。
  3 带 --launch 的新建/复活/替换轮同样拒发，无豁免；闸在工具查找前，零 hc 调用。
  4 无前置、或仅 /model 前置 → 放行（中途 skill 不在会话起始重置闸内）。
  5 三前缀、大小写与词法边界：行首命中（含前导空白、行尾/空格/tab/# 边界；pi 的
    `/skill:` 须名字后跟空格或行尾），
    行中提及与近似名字不命中。
  6 既有会话起始 skill＋/compact 前置仍照常放行（reset_required 行为不变）。
  7 duplicate_release 优先于 reset_forbidden（台账已存在时第一闸）。
  8 reset_forbidden 先于 split_required（会话起始 skill 多行/超体积＋to-spec 行＋
    重置前置的双命中）。
"""
import tempfile
from pathlib import Path

import harness
from fake_herdr import FakeHerdr
from helpers import ANCHOR as ANCHOR_SRC, DISPLAY, LAUNCH, NAME, SCREEN, tmp_env

# 期望值独立声明：生产侧只有 turn.py 的 MIDWAY_SKILL_RE，本清单是测试的外部真值。
MIDWAY_SKILLS = ("to-spec", "to-tickets")
RESET_PRESTEPS = ("/compact", "/clear", "/new")
HINT = "去掉重置前置后用同一放行 id 重试"


def _world(turn=5):
    """既有 idle agent t99＋main 空间 pane 已在＋稳定屏幕。"""
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"}, turn=turn)
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    w.screen("t99", SCREEN)
    return w


def _revive_world():
    """live 空闲 shell＋loop 标签：不带 --launch 时复活分流。"""
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                   labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t50"])
    w.screen("t50", SCREEN)
    w.will_launch(LAUNCH, "agent")
    return w


def _replace_world():
    """live idle agent＋loop 标签：带 --launch 时替换分流。"""
    w = FakeHerdr()
    w.add_terminal(address="t60", name=NAME, labels={"loop": "1"}, turn=3)
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t60"])
    w.screen("t60", SCREEN)
    w.will_launch(LAUNCH, "agent")
    return w


def run_case(prompt, presteps, rid, td, w, *, target="t99", extra=()):
    """在给定临时目录里跑一轮 dispatch；返回 harness 结果。"""
    pf = Path(td) / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    argv = ["--target", target, "--release-id", rid,
            "--prompt-file", str(pf), "--space", "main"]
    for p in presteps:
        argv += ["--prestep", p]
    argv += list(extra)
    r = harness.run(argv, world=w, env=tmp_env(td))
    if r.result_path.exists():
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip(), \
            "result 文件与 stdout 不一致"
    return r


def _assert_forbidden(r, w, skill_command, reset):
    assert r.rc == 2, r.result
    assert not r.result["ok"] and r.result["error"]["kind"] == "reset_forbidden", r.result
    msg = r.result["error"]["message"]
    assert skill_command in msg and "第 " in msg and reset.split()[0] in msg, msg
    assert "禁" in msg and "压缩" in msg and "清空" in msg, msg
    assert r.result["error"]["hints"] == [HINT], r.result["error"]
    assert w.hc_calls == [] and w.app_calls == [], (w.hc_calls, w.app_calls)
    assert w.sends == [], w.sends
    assert not r.ledger_path.exists(), "拒发不应写台账（id 不消耗）"
    assert r.result_path.exists(), "拒发也要写 result.json"


def _assert_allowed(r, w, prompt, presteps):
    assert r.rc == 0 and r.result["ok"], r.result
    expected = [(addr, p, True) for addr, p in
                (("t99", p) for p in presteps)]
    assert w.sends == expected + [("t99", prompt, True)], w.sends
    assert r.ledger_path.exists(), "放行后应写台账"


def main():
    # 1/2 全矩阵：三前缀 × 两个中途 skill × 三种重置前置（含带参）
    cases = []
    for skill in MIDWAY_SKILLS:
        for prefix in ("/", "$", "/skill:"):
            for reset in RESET_PRESTEPS:
                cases.append((prefix + skill + " 182", reset))
    for skill in MIDWAY_SKILLS:
        for reset in ("/compact now", "/clear now", "/new -x"):
            cases.append(("$" + skill + " 7", reset))
    for i, (prompt, reset) in enumerate(cases):
        with tempfile.TemporaryDirectory() as td:
            w = _world()
            r = run_case(prompt, (reset,), "forbid-%02d" % i, td, w)
            _assert_forbidden(r, w, prompt.split()[0], reset)
    print("1-2 midway skill x reset prestep matrix (incl. params): reset_forbidden")

    # 3 带 --launch 的新建/复活/替换轮同样拒发，无豁免、零 hc 调用
    launch_extra = ["--launch", LAUNCH, "--cwd", "/proj",
                    "--display-name", DISPLAY]
    with tempfile.TemporaryDirectory() as td:
        w = FakeHerdr()
        w.add_space(name="main")
        r = run_case("$to-spec 182", ("/compact",), "forbid-create", td, w,
                     target=NAME, extra=launch_extra)
        _assert_forbidden(r, w, "$to-spec", "/compact")
    with tempfile.TemporaryDirectory() as td:
        w = _revive_world()
        r = run_case("/to-tickets 7", ("/clear",), "forbid-revive", td, w,
                     target=NAME, extra=launch_extra)
        _assert_forbidden(r, w, "/to-tickets", "/clear")
    with tempfile.TemporaryDirectory() as td:
        w = _replace_world()
        r = run_case("$to-tickets 7", ("/new",), "forbid-replace", td, w,
                     target=NAME, extra=launch_extra)
        _assert_forbidden(r, w, "$to-tickets", "/new")
    print("3 --launch create/revive/replace: still refused, no exemption")

    # 4 无前置、仅 /model 前置 → 放行（中途 skill 不在会话起始重置闸内）
    with tempfile.TemporaryDirectory() as td:
        w = _world()
        prompt = "$to-spec 182"
        r = run_case(prompt, (), "allow-none", td, w)
        _assert_allowed(r, w, prompt, ())
    with tempfile.TemporaryDirectory() as td:
        w = _world()
        prompt = "/to-tickets 7"
        r = run_case(prompt, ("/model sonnet",), "allow-model", td, w)
        _assert_allowed(r, w, prompt, ("/model sonnet",))
    print("4 no prestep / only /model prestep: allowed")

    # 5 三前缀、大小写与词法边界：命中
    hits = (
        "/to-spec#7",
        "  /to-spec 182",
        "\t$to-tickets\t7",
        "第一行\n第二行\n/to-spec 182",
        "  /skill:to-spec 182",
        "\t/skill:to-tickets\t7",
        "第一行\n第二行\n/skill:to-spec 182",
    )
    for i, prompt in enumerate(hits):
        with tempfile.TemporaryDirectory() as td:
            w = _world()
            r = run_case(prompt, ("/compact",), "hit-%02d" % i, td, w)
            assert r.rc == 2 and r.result["error"]["kind"] == "reset_forbidden", \
                (prompt, r.result)
            if prompt.count("\n") == 2:
                assert "第 3 行" in r.result["error"]["message"], r.result
            assert w.hc_calls == [] and w.sends == []
    # 不命中：大小写、近似名、行中提及
    misses = (
        "/To-Spec 182",
        "$TO-TICKETS 7",
        "/to-specs 182",
        "/to-spec-x",
        "$to-spec.sh",
        "$to-ticket",
        "/skill:to-spec.md 182",
        "/skill:to-specs 182",
        "/skill:to-spec-x",
        "/skills:to-spec 182",
        "/skill:To-Spec 182",
        "请先跑 /to-spec 182 再讨论",
        "讨论 $to-tickets 的用法",
        "请先跑 /skill:to-spec 182 再讨论",
        "讨论 /skill:to-tickets 的用法",
    )
    for i, prompt in enumerate(misses):
        with tempfile.TemporaryDirectory() as td:
            w = _world()
            r = run_case(prompt, ("/compact",), "miss-%02d" % i, td, w)
            _assert_allowed(r, w, prompt, ("/compact",))
    print("5 triple prefix / case / lexical boundaries: hits and misses ok")

    # 6 既有会话起始 skill＋/compact 前置：reset_required 行为逐字不变
    for prompt in ("/wayfinder #7", "$implement-spec 182"):
        with tempfile.TemporaryDirectory() as td:
            w = _world()
            r = run_case(prompt, ("/compact",), "start-compact", td, w)
            _assert_allowed(r, w, prompt, ("/compact",))
    print("6 session-start skill + /compact prestep: unchanged")

    # 7 duplicate_release 优先于 reset_forbidden：同 id 已有台账时第一闸先报
    with tempfile.TemporaryDirectory() as td:
        w = _world()
        r = run_case(ANCHOR_SRC, (), "forbid-dup", td, w)
        assert r.rc == 0 and r.result["ok"], r.result
        w2 = _world()
        r = run_case("$to-spec 182", ("/compact",), "forbid-dup", td, w2)
        assert r.rc == 1 and r.result["error"]["kind"] == "duplicate_release", r.result
        assert w2.hc_calls == [] and w2.sends == [], (w2.hc_calls, w2.sends)
    print("7 duplicate_release takes precedence over reset_forbidden")

    # 8 reset_forbidden 先于 split_required：会话起始 skill 多行/超体积＋to-spec 行＋重置前置
    double_hits = (
        ("/wayfinder #7\n请绘图\n/to-spec 182", "/to-spec"),
        ("/wayfinder " + "x" * 800 + "\n/to-tickets 7", "/to-tickets"),
    )
    for i, (prompt, command) in enumerate(double_hits):
        with tempfile.TemporaryDirectory() as td:
            w = _world()
            r = run_case(prompt, ("/new",), "forbid-split-%d" % i, td, w)
            _assert_forbidden(r, w, command, "/new")
    print("8 reset_forbidden reported before split_required on double hit")

    print("ALL RESET-FORBIDDEN TESTS PASSED")


if __name__ == "__main__":
    main()

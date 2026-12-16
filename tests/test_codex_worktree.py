#!/usr/bin/env python3
"""Codex 0.178 的 /new 工作树选择框（#201），经 CLI 与 hc 命令缝验证。"""
import tempfile

import harness
from helpers import PROMPT, SCREEN, argv, tmp_env, world

DIALOG = """Where should the new conversation run?
› 1. Use current Git worktree   Keep using the current working directory
  2. Create new Git worktree    Create a separate checkout of this repository
  enter select · esc back"""
ENTER = ["keys", "t99", "enter"]


def _run(w, extra=()):
    with tempfile.TemporaryDirectory() as td:
        return harness.run(argv(td, "worktree", ["--prestep", "/new", *extra]),
                           world=w, env=tmp_env(td))


def _keys(w):
    return [a for a in w.hc_calls if a[0] == "keys"]


def main():
    w = world()
    w.set_status("t99", "idle", app="codex")
    w.screen_sequence("t99", [DIALOG, "新会话", "新会话", SCREEN])
    r = _run(w)
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/new", True), ("t99", PROMPT, True)], w.sends
    assert _keys(w) == [ENTER], w.hc_calls
    # 回车后须重新读到两次稳定的当前屏，主任务之后才回读历史。
    assert [a[0] for a in w.hc_calls if a[0] in ("send", "keys", "read")] == [
        "send", "read", "keys", "read", "read", "send", "read"], w.hc_calls
    print("Codex /new: one Enter, fresh settle, then main task")

    second = DIALOG.replace("› 1.", "  1.").replace("  2.", "› 2.")
    for picker in (second, second.replace("Create new Git", "Create new git")):
        w = world()
        w.set_status("t99", "idle", app="codex")
        w.screen_sequence("t99", [picker, "新会话", "新会话", SCREEN])
        r = _run(w)
        assert r.rc == 1 and r.result["error"]["kind"] == "dialog_blocked", r.result
        assert not _keys(w), w.hc_calls
        assert w.sends == [("t99", "/new", True)], w.sends
    print("Create new worktree highlighted: stop without keys or main task")

    w = world(DIALOG)
    w.set_status("t99", "idle", app="codex")
    w.fail("keys", kind="unavailable")
    r = _run(w, ["--prestep", "/model demo"])
    assert r.rc == 1 and r.result["error"]["kind"] == "hc_failed", r.result
    assert _keys(w) == [ENTER], w.hc_calls
    assert w.sends == [("t99", "/new", True)], w.sends
    print("Enter failed: no retry, further prestep or main task")

    for screens in ([DIALOG, DIALOG, SCREEN],
                    [DIALOG, "重绘中", "重绘完成", DIALOG, SCREEN]):
        w = world()
        w.set_status("t99", "idle", app="codex")
        w.screen_sequence("t99", screens)
        r = _run(w)
        assert r.rc == 1 and r.result["error"]["kind"] == "dialog_blocked", r.result
        assert _keys(w) == [ENTER], w.hc_calls
        assert w.sends == [("t99", "/new", True)], w.sends
    print("Repeated picker, including after unstable screens: stop before main")

    w = world(DIALOG)
    r = _run(w)
    assert r.rc == 0 and r.result["ok"], r.result
    assert not _keys(w), w.hc_calls
    print("Non-Codex agent with identical text: no Enter")

    # 三条特征必须同屏，历史里即使有完整选择框也不能补齐当前屏缺失的任一条。
    for visible in (SCREEN, *[DIALOG.replace(line, "") for line in DIALOG.splitlines()[:3]]):
        w = world()
        w.set_status("t99", "idle", app="codex")
        w.screen("t99", visible, history=DIALOG)
        r = _run(w)
        assert r.rc == 0 and r.result["ok"], r.result
        assert not _keys(w), w.hc_calls
        assert w.sends == [("t99", "/new", True), ("t99", PROMPT, True)], w.sends
        assert w.hc_calls[-1] == ["read", "t99", "--lines", "1000"], w.hc_calls
    print("Dialog only in history or partial match: no Enter, full readback retained")

    w = world()
    w.set_status("t99", "idle", app="codex")
    no_cursor = DIALOG.replace("›", " ")
    lowercase = no_cursor.replace("Create new Git", "Create new git")
    w.screen_sequence("t99", [no_cursor, "一", "一", lowercase, "二", "二", SCREEN])
    r = _run(w, ["--prestep", "/new"])
    assert r.rc == 0 and r.result["ok"], r.result
    assert _keys(w) == [ENTER, ENTER], w.hc_calls
    assert w.sends == [("t99", "/new", True), ("t99", "/new", True),
                       ("t99", PROMPT, True)], w.sends
    print("Two presteps without a visible cursor: one Enter each, both Git and git spellings")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""test_classify.py — 四路分流纯函数 classify(session|None, request)（P1，ADR-0020 决定 4；ADR-0029 S4）。

跑法：python3 tests/test_classify.py
缝：dispatch.classify 纯函数直调（无 I/O、无全局替换、不碰 ctx）。
request 是鸭子类型：本函数只读 expect_proc（S4 第一个切片；身份判据的下一个切片会
一并收掉）。表驱动覆盖四路分流、标签/身份/shell 判定、非 live/finished → not_idle。
"""
from types import SimpleNamespace

import harness
from harness import dispatch
from herdr import Session


def sess(**over):
    """造一个 live claude agent 的 Session（默认既有路径的全部判据均满足）。"""
    raw = {"address": "t1", "state": "live", "turn": 5,
           "labels": {"loop": "1", "loop-agent": "claude"},
           "foreground": {"name": "2.1.331", "argv": ["claude"]},
           "status": {"app": "claude-code", "state": "idle"}}
    raw.update(over)
    return Session.from_raw(raw)


SHELL_FG = {"name": "zsh", "argv": ["/bin/zsh", "-l"]}
WRONG_FG = {"name": "grok", "argv": ["grok"]}
WRONG_STATUS = {"app": "grok", "state": "idle"}


def req(**over):
    kw = {"expect_proc": "claude"}
    kw.update(over)
    return SimpleNamespace(**kw)


NOT_IDLE = {"kind": "not_idle", "message": "目标终端已结束，不发送",
            "hints": [], "returncode": 1}

# (用例名, session, request, 期望 Route 名 或 期望错误 dict)
CASES = [
    ("目标不存在 → 创建", None, req(), "create"),
    ("同名终端已结束 → 创建（旧条目按 t 号留审计）",
     sess(state="finished"), req(), "create"),
    ("live 空闲 shell＋标签符 → 复活",
     sess(foreground=SHELL_FG, status=None), req(), "revive"),
    ("live 前台 agent 身份符＋标签符 → 既有", sess(), req(), "existing"),
    ("--expect-proc 为空时只认标签 → 既有",
     sess(), req(expect_proc=None), "existing"),
    ("无 loop 标签 → 占位", sess(labels={}), req(), "occupied"),
    ("loop 标签与 --expect-proc 不符 → 占位",
     sess(labels={"loop": "1", "loop-agent": "grok"}), req(), "occupied"),
    ("前台身份与 --expect-proc 不符 → 占位",
     sess(foreground=WRONG_FG, status=WRONG_STATUS), req(), "occupied"),
    ("前台 shell 但 status 非 null（异常态）→ 占位",
     sess(foreground=SHELL_FG, status={"app": "x", "state": "idle"}),
     req(), "occupied"),
    ("live 但状态既非 live 也非 finished → not_idle",
     sess(state="ended"), req(), NOT_IDLE),
]


def _check_error(exc, want):
    assert isinstance(exc, dispatch.DispatchError), type(exc)
    assert exc.kind == want["kind"], exc.kind
    assert exc.message == want["message"], exc.message
    assert exc.hints == want["hints"], exc.hints
    assert exc.returncode == want["returncode"], exc.returncode


def main():
    for i, (label, session, request, want) in enumerate(CASES, 1):
        if isinstance(want, str):
            got = dispatch.classify(session, request)
            assert isinstance(got, dispatch.Route), got
            assert got is dispatch.Route[want], (label, got)
        else:
            try:
                dispatch.classify(session, request)
            except dispatch.DispatchError as e:
                _check_error(e, want)
            else:
                raise AssertionError(f"{label}: 未抛错")
        print(f"{i} {label} ok")

    # fresh 派生：create/revive 为新鲜会话，existing/occupied 不是
    assert {r for r in dispatch.Route if r.is_fresh} == {
        dispatch.Route.create, dispatch.Route.revive}
    assert not dispatch.Route.existing.is_fresh
    assert not dispatch.Route.occupied.is_fresh
    print("fresh derivation (create/revive) ok")
    print("ALL CLASSIFY TESTS PASSED")


if __name__ == "__main__":
    main()

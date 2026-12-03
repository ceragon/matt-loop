#!/usr/bin/env python3
"""test_classify.py — 五路分流纯函数 classify(session|None, request=None)（P1，ADR-0020 决定 4；ADR-0029 S4；ADR-0031）。

跑法：python3 tests/test_classify.py
缝：dispatch.classify 纯函数直调（无 I/O、无全局替换、不碰 ctx）。
身份判据（ADR-0029 S4）：`loop=1` 标签＋`hc get` 的 `status.app` 非空，不再区分
agent kind。表驱动覆盖分流裁决、标签/身份/shell 判定、非 live/finished → not_idle，
以及 #182 的 replace 触发（--launch＋四闸）。
"""
import harness
from harness import dispatch
from herdr import Session


def sess(**over):
    """造一个 live claude agent 的 Session（默认既有路径的全部判据均满足）。"""
    raw = {"address": "t1", "state": "live", "turn": 5,
           "labels": {"loop": "1"},
           "foreground": {"name": "2.1.331", "argv": ["claude"]},
           "status": {"app": "claude-code", "state": "idle"}}
    raw.update(over)
    return Session.from_raw(raw)


SHELL_FG = {"name": "zsh", "argv": ["/bin/zsh", "-l"]}
GROK_FG = {"name": "grok", "argv": ["grok"]}
GROK_STATUS = {"app": "grok", "state": "idle"}
NO_APP_STATUS = {"app": "", "state": "idle"}
NO_STATUS = None

NOT_IDLE = {"kind": "not_idle", "message": "目标终端已结束，不发送",
            "hints": [], "returncode": 1}

# (用例名, session, 期望 Route 名 或 期望错误 dict)
CASES = [
    ("目标不存在 → 创建", None, "create"),
    ("同名终端已结束 → 创建（旧条目按 t 号留审计）", sess(state="finished"), "create"),
    ("live 空闲 shell＋loop 标签 → 复活",
     sess(foreground=SHELL_FG, status=NO_STATUS), "revive"),
    ("live 前台 agent status.app 非空＋loop 标签 → 既有", sess(), "existing"),
    ("不再区分 agent kind：前台是 grok、status.app=grok → 既有",
     sess(foreground=GROK_FG, status=GROK_STATUS), "existing"),
    ("残留 loop-agent 标签不影响判据 → 既有",
     sess(labels={"loop": "1", "loop-agent": "grok"}), "existing"),
    ("无 loop 标签 → 占位", sess(labels={}), "occupied"),
    ("标签符但前台非 shell、status.app 为空（herdr 认不出）→ 占位",
     sess(status=NO_APP_STATUS), "occupied"),
    ("标签符但前台非 shell、status 缺失（herdr 认不出）→ 占位",
     sess(status=NO_STATUS), "occupied"),
    ("前台 shell 但 status 非 null（异常态）→ 占位",
     sess(foreground=SHELL_FG, status={"app": "x", "state": "idle"}), "occupied"),
    ("live 但状态既非 live 也非 finished → not_idle",
     sess(state="ended"), NOT_IDLE),
]


def _check_error(exc, want):
    assert isinstance(exc, dispatch.DispatchError), type(exc)
    assert exc.kind == want["kind"], exc.kind
    assert exc.message == want["message"], exc.message
    assert exc.hints == want["hints"], exc.hints
    assert exc.returncode == want["returncode"], exc.returncode


def main():
    for i, (label, session, want) in enumerate(CASES, 1):
        if isinstance(want, str):
            got = dispatch.classify(session)
            assert isinstance(got, dispatch.Route), got
            assert got is dispatch.Route[want], (label, got)
        else:
            try:
                dispatch.classify(session)
            except dispatch.DispatchError as e:
                _check_error(e, want)
            else:
                raise AssertionError(f"{label}: 未抛错")
        print(f"{i} {label} ok")

    # fresh 派生（#182）：create/revive/replace 产出新会话，existing/occupied 不是
    assert {r for r in dispatch.Route if r.is_fresh} == {
        dispatch.Route.create, dispatch.Route.revive, dispatch.Route.replace}
    assert not dispatch.Route.existing.is_fresh
    assert not dispatch.Route.occupied.is_fresh
    print("fresh derivation (create/revive/replace) ok")

    # replace 触发（#182）：request 带 --launch 且四闸全满足；不带 --launch 仍既有
    from types import SimpleNamespace
    launch_req = SimpleNamespace(launch="claude --dangerously-skip-permissions",
                                 target="claude-test")
    assert dispatch.classify(sess(), launch_req) is dispatch.Route.replace
    assert dispatch.classify(sess(status={"app": "claude-code", "state": "done"}),
                             launch_req) is dispatch.Route.replace
    # 四闸缺一即不替换：working → 既有（预检 not_idle）；app 空 → 占位；
    # 无标签 → 占位；空闲 shell → 复活（不 kill）
    assert dispatch.classify(sess(status={"app": "claude-code", "state": "working"}),
                             launch_req) is dispatch.Route.existing
    assert dispatch.classify(sess(status={"app": "", "state": "idle"}),
                             launch_req) is dispatch.Route.occupied
    assert dispatch.classify(sess(labels={}), launch_req) is dispatch.Route.occupied
    assert dispatch.classify(sess(foreground=SHELL_FG, status=NO_STATUS),
                             launch_req) is dispatch.Route.revive
    # 复用轮（不带 --launch）仍是既有；request=None 同判
    assert dispatch.classify(sess(), SimpleNamespace(launch=None,
                                                     target="claude-test")) \
        is dispatch.Route.existing
    assert dispatch.classify(sess(), None) is dispatch.Route.existing
    print("replace trigger: --launch + four gates; otherwise existing/revive/occupied ok")
    print("ALL CLASSIFY TESTS PASSED")


if __name__ == "__main__":
    main()

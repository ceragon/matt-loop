#!/usr/bin/env python3
"""test_dispatch_identity.py — 身份判据（ADR-0009；ADR-0029 S4）。

跑法：python3 tests/test_dispatch_identity.py
缝：dispatch.identity_ok 纯函数 + 经 classify/gate_route 观察分流裁决。

S4 判据：herdr 认得出前台程序＝`hc get` 的 `status.app` 非空；不再区分 agent
kind，不读 `argv[0]`／`foreground.name`。认不出前台不静默拒发，呈报
`session_occupied` 且文案写明「herdr 认不出这个前台程序」。
"""
import harness  # noqa: F401  （把 skills/loop/scripts 放进 sys.path）
from harness import dispatch
from herdr import Session
from types import SimpleNamespace


def terminal(**over):
    raw = {"address": "t1", "state": "live", "turn": 5,
           "labels": {"loop": "1"},
           "foreground": {"name": "2.1.331", "argv": ["claude"]},
           "status": {"app": "claude-code", "state": "idle"}}
    raw.update(over)
    return raw


def main():
    # 1 status.app 非空 → 认出（不论 app 叫什么，不再区分 agent kind）
    for app in ("claude-code", "grok", "antigravity", "agy"):
        raw = terminal(status={"app": app, "state": "idle"})
        assert dispatch.identity_ok(raw) is True, app
    print("1 status.app non-empty -> recognized (any app name) OK")

    # 2 status.app 为空 / status 缺失 / status 无 app → 认不出
    for status in ({"app": "", "state": "idle"}, {"state": "idle"}, None, {}):
        raw = terminal(status=status)
        assert dispatch.identity_ok(raw) is False, status
    assert dispatch.identity_ok({"state": "live"}) is False, "status 键缺失"
    print("2 empty/missing status.app -> unrecognized OK")

    # 3 不读 argv[0]/foreground.name：它们怎么变都不影响判据
    raw = terminal(foreground={"name": "grok", "argv": ["grok"]})
    assert dispatch.identity_ok(raw) is True, "foreground 不作判据"
    raw = terminal(foreground={"name": "claude-fake", "argv": ["claude"]},
                   status={"app": "", "state": "idle"})
    assert dispatch.identity_ok(raw) is False, "foreground 不能兜底"
    print("3 foreground argv/name ignored OK")

    # 4 认不出前台 → classify 占位，gate_route 明文报错（不静默拒发）
    session = Session.from_raw(terminal(status={"state": "idle"}))
    assert dispatch.classify(
        session, SimpleNamespace(launch=None, target="claude-test")) \
        is dispatch.Route.occupied
    try:
        dispatch.gate_route(dispatch.Route.occupied, session,
                            SimpleNamespace(target="claude-test", launch=None,
                                            display_name=None))
    except dispatch.DispatchError as e:
        assert e.kind == "session_occupied", e.kind
        assert "herdr 认不出这个前台程序" in e.message, e.message
    else:
        raise AssertionError("认不出前台须明文报错")
    print("4 unrecognized foreground -> session_occupied with explicit message OK")

    print("全部通过")


if __name__ == "__main__":
    main()

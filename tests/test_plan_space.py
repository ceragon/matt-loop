#!/usr/bin/env python3
"""test_plan_space.py — 空间匹配策略纯函数 plan_space(space, layout)（P1，ADR-0020 决定 7；S5 收窄）。

跑法：python3 tests/test_plan_space.py
缝：dispatch.plan_space 纯函数直调（无 I/O、不建空间、不 select、不抛错）。
薄包装在 parse_space 之上，只把两态结果映射成 reuse(id)/error(reason, message,
hint)；匹配规则仍是 parse_space 唯一实现。S5 路径态退场后没有 create 分支：
路径形值按名解析、零匹配即 space_not_found 错误。
"""
import json

import harness
from harness import dispatch
from herdr import Layout


def layout(spaces):
    return Layout(raw={"spaces": spaces})


def _spaces():
    return [{"id": "sp1", "name": "main", "folder": "/tmp/example-a"},
            {"id": "sp2", "name": "proj", "folder": "/tmp/example-b"}]


def reuse(space_id):
    return dispatch.SpacePlan(kind="reuse", space_id=space_id)


def error(reason, message, hint):
    return dispatch.SpacePlan(kind="error", reason=reason,
                              message=message, hint=hint)


MISSING_HINT = "核对目标空间名/id；空间不自动建，新机器先手动建一次目标空间"


# (用例名, space, spaces, 期望 SpacePlan)
CASES = [
    ("名唯一 → reuse", "proj", _spaces(), reuse("sp2")),
    ("sp 前缀 id 直配 → reuse", "sp2", _spaces(), reuse("sp2")),
    ("路径形值按名解析 → space_not_found（路径态已退场）",
     "/tmp/example-b/", _spaces(),
     error("space_not_found", "--space 名 /tmp/example-b/ 在 ls 里找不到",
           MISSING_HINT)),
    ("id 不存在 → space_not_found", "sp999", _spaces(),
     error("space_not_found", "--space id sp999 在 ls 里找不到", None)),
    ("名不存在 → space_not_found（不自动建空间）", "no-such", _spaces(),
     error("space_not_found", "--space 名 no-such 在 ls 里找不到",
           MISSING_HINT)),
    ("名重名 → bad_args",
     "dup",
     [{"id": "sp1", "name": "dup", "folder": "/tmp/example-a"},
      {"id": "sp2", "name": "dup", "folder": "/tmp/example-b"}],
     error("bad_args", "--space dup 重名命中 2 个空间，无法定夺", None)),
    ("命中空间缺 id → space_not_found",
     "proj", [{"id": None, "name": "proj", "folder": "/tmp/example-b"}],
     error("space_not_found", "--space proj 命中的空间缺 id，无法定位", None)),
    ("layout 缺 spaces 键 → 按零匹配报名不存在",
     "proj", None,
     error("space_not_found", "--space 名 proj 在 ls 里找不到", MISSING_HINT)),
]


def main():
    for i, (label, space, spaces, want) in enumerate(CASES, 1):
        lay = Layout(raw={}) if spaces is None else layout(spaces)
        got = dispatch.plan_space(space, lay)
        assert got == want, (label, got, want)
        print(f"{i} {label} ok")

    # 纯函数：不建空间、不改 layout、重复调用同结果
    spaces = _spaces()
    lay = layout(spaces)
    snapshot = json.dumps(spaces, sort_keys=True)
    assert dispatch.plan_space("no-such", lay) == \
        dispatch.plan_space("no-such", lay)
    assert json.dumps(spaces, sort_keys=True) == snapshot
    # S5：SpacePlan 不再承载 create 参数
    assert not hasattr(dispatch.SpacePlan(kind="reuse", space_id="sp1"), "name")
    assert not hasattr(dispatch.SpacePlan(kind="reuse", space_id="sp1"), "folder")
    print("purity (no mutation, deterministic, no create fields) ok")
    print("ALL PLAN_SPACE TESTS PASSED")


if __name__ == "__main__":
    main()

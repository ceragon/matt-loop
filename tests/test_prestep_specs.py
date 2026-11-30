#!/usr/bin/env python3
"""test_prestep_specs.py — 前置按序计划纯函数 prestep_specs(request, route)（ADR-0029 S3）。

跑法：python3 tests/test_prestep_specs.py
缝：dispatch.prestep_specs 纯函数直调（无 I/O、不碰台账）。表驱动覆盖：
  - 可重复前置按给出次序保留，不设上限；
  - 重置闸判据：去首尾空白按空白切首词、精确等于 /clear /new /compact，
    区分大小写、带参数也算、首词不精确（/clear-all）不算；
  - 新鲜会话（create/revive/rebuild）逐条跳过重置命中，其余前置照跑。
"""
from types import SimpleNamespace

import harness
from harness import dispatch


R = dispatch.Route


def req(*presteps):
    return SimpleNamespace(prestep=tuple(presteps))


def spec(command, reset, skipped=False):
    return dispatch.Prestep(command=command, reset=reset, skipped=skipped)


# (用例名, request, route, 期望 specs 元组)
CASES = [
    ("无前置 → 空", req(), R.existing, ()),
    ("/clear → 重置命中", req("/clear"), R.existing,
     (spec("/clear", True),)),
    ("/new 带参数也算重置", req("/new now"), R.existing,
     (spec("/new now", True),)),
    ("/compact 去首尾空白后命中", req("  /compact  "), R.existing,
     (spec("/compact", True),)),
    ("/CLEAR 区分大小写、不算重置", req("/CLEAR"), R.existing,
     (spec("/CLEAR", False),)),
    ("/clear-all 首词不精确、不算重置", req("/clear-all"), R.existing,
     (spec("/clear-all", False),)),
    ("/model 非重置", req("/model opus"), R.existing,
     (spec("/model opus", False),)),
    ("多条前置按给出次序保留", req("/model opus", "/clear"), R.existing,
     (spec("/model opus", False), spec("/clear", True))),
    ("创建（新鲜）逐条跳过重置命中，其余照跑", req("/clear", "/model opus"), R.create,
     (spec("/clear", True, skipped=True), spec("/model opus", False))),
    ("复活（新鲜）只跳过重置命中", req("/model opus", "/new"), R.revive,
     (spec("/model opus", False), spec("/new", True, skipped=True))),
    ("强制重建（新鲜）同规则", req("/compact"), R.rebuild,
     (spec("/compact", True, skipped=True),)),
    ("新鲜会话没有重置命中 → 不记跳过", req("/model opus"), R.create,
     (spec("/model opus", False),)),
]


def main():
    for i, (label, request, route, specs) in enumerate(CASES, 1):
        plan = dispatch.prestep_specs(request, route)
        assert isinstance(plan, tuple), (label, type(plan))
        assert plan == specs, (label, plan)
        print(f"{i} {label} ok")
    print("ALL PRESTEP_SPECS TESTS PASSED")


if __name__ == "__main__":
    main()

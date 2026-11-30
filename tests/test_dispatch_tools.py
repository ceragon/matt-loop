#!/usr/bin/env python3
"""test_dispatch_tools.py — 受理阶段工具定位闸（#130，ADR-0020 决定 3/5；ADR-0027）。

跑法：python3 tests/test_dispatch_tools.py
缝：唯一业务缝 harness.run（CLI 契约）；工具定位经 `locate` 注入返回「找不到」。
默认装配的 locate 对任何名字都返回假路径，覆盖不到「缺工具」分支，故本文件显式注入：
  1 pi/uv 都定位不到：不影响（抽取整线退役，ADR-0027；只查 hc），一轮跑通。
  2 hc 定位不到：missing_tool，静态闸的文案与两阶段先后次序不变（ADR-0020 决定 3/5
    冻结契约）。
"""
import tempfile

import harness
from helpers import PROMPT, argv, world, tmp_env


def locate_missing(*missing):
    """工具定位注入：missing 里的名字返回 None（找不到），其余走 harness 默认假路径。"""
    def locate(name, probe_dirs=None):
        return None if name in missing else harness.default_locate(name, probe_dirs)
    return locate


def run_tools_case(rid, *, env=None, missing=()):
    """共用装配：新建 world 与临时目录，经唯一缝 harness.run 跑一轮。
    返回 (world, run 结果)；断言仍在各用例里。"""
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(argv(td, rid), world=w, env=tmp_env(td, **(env or {})),
                        locate=locate_missing(*missing))
    return w, r


def main():
    # 1 pi/uv 缺失不再影响：抽取线退役后只查 hc（ADR-0027）
    w, r = run_tools_case("tools-nopi-1", missing=("pi", "uv"))
    assert r.rc == 0, r.result
    assert r.result["ok"] is True, r.result
    assert w.sends == [("t99", PROMPT, True)], w.sends
    assert "extract_backend" not in r.result, r.result
    print("1 pi/uv absent no longer matters: round admitted and completed OK")

    # 2 缺 hc：missing_tool，静态闸文案与次序不变（ADR-0020 决定 3/5）
    w, r = run_tools_case("tools-nohc-1", missing=("hc",))
    assert r.rc == 1, r.result
    assert r.result["error"]["kind"] == "missing_tool", r.result
    assert r.result["error"]["message"] == "找不到 hc", r.result
    assert r.result["error"]["hints"] == [
        "确认 PATH；脚本也会探 ~/.local/bin、homebrew、nvm node bin"], r.result
    assert w.sends == [], "工具缺失须零发送"
    print("2 missing hc: missing_tool message/order unchanged OK")

    print("all dispatch-tools tests passed")


if __name__ == "__main__":
    main()

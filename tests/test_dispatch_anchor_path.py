#!/usr/bin/env python3
"""test_dispatch_anchor_path.py — 锚点降级＋工具路径探测测试（FakeHerdr 假世界，不打真实 agent）。

跑法：python3 tests/test_dispatch_anchor_path.py
覆盖（ADR-0027：result 的 anchor_found 退役，回声命中统一看 complete_reason；
台账 anchor_found/echo_found 不动；#149 折叠命中只进台账 turn_fold_hits）：
  1 锚点在屏、无折叠 → ok，result 不带 complete（缺席＝干净），reply 为剥回声后正文。
  2 锚点滚出屏、无折叠 → ok，complete:false＋whole_segment（整段投递，不再静默判完整）。
  3 折叠命中 → result 无 complete，台账 turn_fold_hits 非空（不阻断，ADR-0019/#149）。
  4 锚点缺失＋折叠 → 只出 whole_segment，折叠命中仅台账。
  5 find_tool：which 命中直接用；which 失效探到可执行文件；非可执行/空目录 → None。

T5a（ADR-0021，#99）：完整轮用例（1–4）迁 FakeHerdr＋harness.run（唯一 CLI 缝）；
find_tool 探测（5）不吃 Deps，保留直调，替换手法改对宿主模块 shutil 的作用域
mock.patch.object（退出无条件恢复，ADR-0016 决定 7 残留洞纪律）。
R（#104）：共享常量与 world/argv 构造器迁 helpers 单一出处。
"""
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import harness
from harness import dispatch
from helpers import PROMPT, world, argv, tmp_env


def run_round(screen, rid):
    """reply 由核心剥回声路径产出（ADR-0027）；聚焦完整性门与锚点降级。"""
    w = world(screen)
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(argv(td, rid), world=w, env=tmp_env(td))
        return r.rc, r.result, r.ledger


def main():
    # 1 锚点在屏、无折叠：干净剥离
    rc, res, led = run_round("❯ " + PROMPT + "\n功能已完成。", "ap-anchor-present")
    # 干净成功：result 封闭白名单不带 complete/complete_reason（缺席＝完整且干净）。
    assert rc == 0 and res["ok"] and "complete" not in res, res
    assert res["reply"] == "功能已完成。" and "complete_reason" not in res, res
    assert led["complete"] is True and led["complete_reason"] == []
    assert led["anchor_found"] is True and led["echo_found"] is True
    print("1 anchor present, no fold: ok, clean reply, ledger anchor_found=True ok")

    # 2 锚点滚出屏、无折叠 → whole_segment（绝不交白卷，不再静默判完整）
    rc, res, led = run_round("功能已完成，验收通过。", "ap-anchor-gone")
    assert rc == 0 and res["ok"], res
    assert res["reply"] == "功能已完成，验收通过。", res
    assert res["complete"] is False and res["complete_reason"] == ["whole_segment"], res
    assert led["anchor_found"] is False and led["echo_found"] is False
    print("2 anchor scrolled off: whole_segment reply, ledger anchor_found=False ok")

    # 3 折叠命中 → 只进台账（ADR-0019/#149）
    rc, res, led = run_round("❯ " + PROMPT + "\n回复\n… +36 lines", "ap-fold")
    assert rc == 0 and res["ok"], res
    assert "complete" not in res and "complete_reason" not in res, res
    assert led["complete"] is True and led["turn_fold_hits"] == ["… +36 lines"], led
    print("3 fold marker: ledger turn_fold_hits only, no result flag ok")

    # 4 锚点缺失＋折叠 → 只出 whole_segment
    rc, res, led = run_round("回复\n… +36 lines", "ap-fold-noanchor")
    assert rc == 0 and res["ok"] and res["complete"] is False, res
    assert res["complete_reason"] == ["whole_segment"], res
    assert led["anchor_found"] is False and led["turn_fold_hits"] == ["… +36 lines"], led
    print("4 anchor gone + fold: whole_segment only, fold hits ledger-only ok")

    # 5 find_tool（单元探针：对宿主模块 shutil 的作用域替换，退出无条件恢复）
    with mock.patch.object(shutil, "which", side_effect=lambda name: "/usr/bin/" + name):
        assert dispatch.find_tool("some-tool") == "/usr/bin/some-tool"
    with tempfile.TemporaryDirectory() as td:
        tool = Path(td) / "some-tool"
        tool.write_text("#!/bin/sh\n", encoding="utf-8")
        tool.chmod(0o755)
        with mock.patch.object(shutil, "which", return_value=None):
            assert dispatch.find_tool("some-tool", probe_dirs=[td]) == str(tool)
            tool.chmod(0o644)  # 非可执行 → 不认
            assert dispatch.find_tool("some-tool", probe_dirs=[td]) is None
            assert dispatch.find_tool("some-tool", probe_dirs=[]) is None
    print("5 find_tool: which-first, probe executable, skip non-exec/empty ok")

    print("all anchor/path tests passed")


if __name__ == "__main__":
    main()

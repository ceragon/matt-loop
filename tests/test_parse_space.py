#!/usr/bin/env python3
"""test_parse_space.py — --space 两态解析归一纯函数单元测试（#70，ADR-0011；ADR-0029 S5）。

跑法：python3 tests/test_parse_space.py
缝（预定，#70 验收；S5 收窄）：
  1 dispatch.parse_space 纯函数直调（无 I/O、无全局替换，棘轮天然干净）：
    两态匹配判定与消息——id（sp 前缀命中/不存在）、名（唯一/重名/不存在）、
    命中缺 id。路径态已随 ADR-0029 S5 退场：`/` 或 `~` 开头的值按**名**解析，
    零匹配即 space_not_found；不再有 folder 匹配与「新建提案」。
  2 harness.run CLI 缝：零匹配即报错——领养报 adopt_failed(space_not_found)，
    零 space.new、零发送、id 不消耗。
"""
import json
import tempfile
from pathlib import Path

import harness
from harness import dispatch
from fake_herdr import FakeHerdr
from helpers import PROMPT, NAME, tmp_env

MISSING_HINT = "核对目标空间名/id；空间不自动建，新机器先手动建一次目标空间"


def _spaces():
    """两个空间（占位 folder）：sp1 main / sp2 proj。"""
    return [{"id": "sp1", "name": "main", "folder": "/tmp/example-a"},
            {"id": "sp2", "name": "proj", "folder": "/tmp/example-b"}]


def test_name_states():
    # 名唯一 → 复用 id
    assert dispatch.parse_space("proj", _spaces()) == {
        "target_id": "sp2", "error": None}
    # 名不存在 → space_not_found，不自动建空间（提示新机器先手动建）
    assert dispatch.parse_space("no-such", _spaces()) == {
        "target_id": None,
        "error": {"reason": "space_not_found",
                  "message": "--space 名 no-such 在 ls 里找不到",
                  "hint": MISSING_HINT}}
    # 名重名 → bad_args（参数错误，区别于数据态）
    spaces = [{"id": "sp1", "name": "dup", "folder": "/tmp/example-a"},
              {"id": "sp2", "name": "dup", "folder": "/tmp/example-b"}]
    assert dispatch.parse_space("dup", spaces) == {
        "target_id": None,
        "error": {"reason": "bad_args",
                  "message": "--space dup 重名命中 2 个空间，无法定夺",
                  "hint": None}}


def test_id_states():
    # sp 前缀 → id 直配
    assert dispatch.parse_space("sp2", _spaces()) == {
        "target_id": "sp2", "error": None}
    # id 不存在 → space_not_found（id 不自动建空间）
    assert dispatch.parse_space("sp999", _spaces()) == {
        "target_id": None,
        "error": {"reason": "space_not_found",
                  "message": "--space id sp999 在 ls 里找不到", "hint": None}}
    # 两态优先级：sp 前缀恒按 id 解析，即使恰有空间叫这个名
    spaces = [{"id": "sp1", "name": "spooky", "folder": "/tmp/example-a"}]
    assert dispatch.parse_space("spooky", spaces)["error"]["reason"] == "space_not_found"
    assert dispatch.parse_space("spooky", spaces)["error"]["message"] == \
        "--space id spooky 在 ls 里找不到"


def test_missing_id():
    # 命中空间缺 id → space_not_found，不静默退化为不定位
    spaces = [{"id": None, "name": "proj", "folder": "/tmp/example-b"}]
    assert dispatch.parse_space("proj", spaces) == {
        "target_id": None,
        "error": {"reason": "space_not_found",
                  "message": "--space proj 命中的空间缺 id，无法定位", "hint": None}}
    assert dispatch.parse_space("sp2", spaces) == {
        "target_id": None,
        "error": {"reason": "space_not_found",
                  "message": "--space id sp2 在 ls 里找不到", "hint": None}}


def test_path_shaped_value_is_name_only():
    # S5：路径态退场——/ 或 ~ 开头的值不再按 folder 匹配、不再给新建提案，
    # 一律落到名态：零匹配即 space_not_found，且返回形状里没有 new_space 键。
    for value in ("/tmp/example-b", "~/example-home", "/tmp/example-none"):
        got = dispatch.parse_space(value, _spaces())
        assert "new_space" not in got, got
        assert got["target_id"] is None and got["error"]["reason"] == "space_not_found", \
            (value, got)
        assert got["error"]["message"] == f"--space 名 {value} 在 ls 里找不到", got


def test_purity():
    # 纯函数：不改动入参列表，重复调用结果相同
    spaces = _spaces()
    snapshot = json.dumps(spaces, sort_keys=True)
    r1 = dispatch.parse_space("no-such", spaces)
    r2 = dispatch.parse_space("no-such", spaces)
    assert r1 == r2 and json.dumps(spaces, sort_keys=True) == snapshot


def _cli_argv(td, rid, target, space, extra=()):
    """写提示词文件并装配基础 argv（虚拟墙钟 5、快速落定/领养轮询）。"""
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    return ["--target", target, "--release-id", rid, "--prompt-file", str(pf),
            "--space", space, *extra]


def test_caller_zero_match_is_error():
    # 零匹配的调用方策略（S5）：报 adopt_failed(space_not_found)，绝不建空间。
    # 既有 idle agent 无 pane → 补领养解析失败；零 space.new、零发送、id 不消耗。
    for value in ("no-such-space", "/tmp/example-none"):
        w = FakeHerdr()
        w.add_terminal(address="t50", name=NAME, turn=5,
                       labels={"loop": "1", "loop-agent": "claude"})
        w.add_space(id="sp1", name="main", folder="/tmp/example-other")
        with tempfile.TemporaryDirectory() as td:
            r = harness.run(_cli_argv(td, "ps-zero-miss", NAME, value), world=w,
                            env=tmp_env(td))
            assert r.rc == 1 and r.result["error"]["kind"] == "adopt_failed", (value, r.result)
            assert value in r.result["error"]["message"], (value, r.result)
            assert w.sends == [] and r.ledger is None, value
            assert not any(c[0] == "do" and c[1] == "space.new" for c in w.app_calls), \
                "零匹配不再建空间"


def main():
    test_name_states()
    print("1 name unique/missing/duplicated ok")
    test_id_states()
    print("2 id direct/missing, sp-prefix precedence ok")
    test_missing_id()
    print("3 matched space without id: space_not_found ok")
    test_path_shaped_value_is_name_only()
    print("4 path-shaped value falls back to name state (no proposal) ok")
    test_purity()
    print("5 purity (no mutation, deterministic) ok")
    test_caller_zero_match_is_error()
    print("6 caller zero-match: adopt_failed, never creates space ok")
    print("ALL PARSE_SPACE TESTS PASSED")


if __name__ == "__main__":
    main()

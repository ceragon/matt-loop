#!/usr/bin/env python3
"""test_settle_guard.py — 前置落定阶段的查询护栏（#192）。

跑法：python3 tests/test_settle_guard.py
缝：harness.run 一整轮（FakeHerdr 假世界，零实发）。FakeHerdr.slow 把某一次 hc
命令模拟成耗时 N 秒：调用方护栏短于 N 按 tool_timeout 失败（与 run_cmd 超时同形），
护栏不短于 N 则正常返回。用例只断言对外行为，不读网关私有实现：
  1 落定阶段（wait_for_reset 的 hc get）40 秒不超时，主任务照发；
  2 落定阶段静置复核（reset_settle 的 hc get／hc read）40 秒不超时，主任务照发；
  3 落定阶段查询超过 1800 秒仍 tool_timeout（退出码 1），主任务未发；
  4 非落定阶段的同一 get（主任务等待的落定复核）超过 30 秒仍 tool_timeout；
  5 回读的 hc read 超过 30 秒仍 tool_timeout（30 秒档未受 1800 秒放宽影响）。

hc 调用次序（既有世界、一条 /compact 前置）：
  0 get（分流）→ 1 send（前置）→ 2 get（wait_for_reset）
  → 3 get、4 read、5 get、6 read（reset_settle 两次静置）
  → 7 send（主任务）→ 8 wait → 9 get、10 get（主任务落定复核）→ 11 read（回读）
故 get 的 nth 与落定阶段对应：2 = wait_for_reset，3/5 = reset_settle；read 的
nth：1/2 = reset_settle，3 = 回读。nth 与既有 fail 旋钮同形（1 起）。
"""
import tempfile
from pathlib import Path

import harness
from helpers import PROMPT, world, tmp_env


def _argv(td, rid, presteps=()):
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    a = ["--target", "t99", "--release-id", rid,
         "--prompt-file", str(pf), "--space", "main"]
    for p in presteps:
        a += ["--prestep", p]
    return a


def _run(rid, configure):
    w = world()
    configure(w)
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, rid, ["/compact"]), world=w, env=tmp_env(td))
    return w, r


def main():
    # 1 落定阶段 40 秒 hc get：不报 tool_timeout，落定后主任务照发
    w, r = _run("settle-get-40", lambda w: w.slow("get", 40.0, nth=2))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/compact", True), ("t99", PROMPT, True)], w.sends
    assert r.ledger["phase"] == "done" and r.ledger["prestep"][0]["done_at"], r.ledger
    print("1 settle wait_for_reset: 40s hc get does not time out, main task sent ok")

    # 2a 静置复核的 hc get 40 秒：同样放宽到 1800 秒档
    w, r = _run("settle-recheck-get-40", lambda w: w.slow("get", 40.0, nth=3))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/compact", True), ("t99", PROMPT, True)], w.sends
    assert r.ledger["phase"] == "done", r.ledger
    print("2a settle recheck: 40s hc get does not time out, main task sent ok")

    # 2b 静置复核的 hc read 40 秒：同样放宽到 1800 秒档
    w, r = _run("settle-recheck-read-40", lambda w: w.slow("read", 40.0, nth=1))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/compact", True), ("t99", PROMPT, True)], w.sends
    assert r.ledger["phase"] == "done", r.ledger
    print("2b settle recheck: 40s hc read does not time out, main task sent ok")

    # 3 落定阶段查询超过 1800 秒：立即停轮、不重试，主任务未发
    w, r = _run("settle-get-over-1800", lambda w: w.slow("get", 1801.0, nth=2))
    assert r.rc == 1 and r.result["error"]["kind"] == "tool_timeout", r.result
    assert "1800" in r.result["error"]["message"], r.result["error"]["message"]
    assert w.sends == [("t99", "/compact", True)], w.sends
    print("3 settle query over 1800s: tool_timeout rc=1, main task not sent ok")

    # 4 非落定阶段的同一条 get（主任务等待的落定复核）超过 30 秒：30 秒档未受影响
    w, r = _run("await-settle-get-31", lambda w: w.slow("get", 31.0, nth=5))
    assert r.rc == 1 and r.result["error"]["kind"] == "tool_timeout", r.result
    assert "30" in r.result["error"]["message"], r.result["error"]["message"]
    assert w.sends == [("t99", "/compact", True), ("t99", PROMPT, True)], w.sends
    print("4 non-settle get over 30s: tool_timeout rc=1 (30s tier unchanged) ok")

    # 5 回读的 hc read 超过 30 秒：30 秒档未受 1800 秒放宽影响
    w, r = _run("readback-read-31", lambda w: w.slow("read", 31.0, nth=3))
    assert r.rc == 1 and r.result["error"]["kind"] == "tool_timeout", r.result
    assert "30" in r.result["error"]["message"], r.result["error"]["message"]
    print("5 readback read over 30s: tool_timeout rc=1 (30s tier unchanged) ok")

    print("all settle query guard tests passed")


if __name__ == "__main__":
    main()

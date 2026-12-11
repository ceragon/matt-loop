#!/usr/bin/env python3
"""test_settle_deadline.py — 落定复核期间的墙钟截止（#194）。

跑法：python3 tests/test_settle_deadline.py
缝：harness.run 一整轮（FakeHerdr 假世界，零实发）。虚拟时钟每次静置
（SETTLE_SECONDS）推进 11000 秒，两次静置累计 22000 秒，越过 21600 秒（6 小时）
的墙钟上限：
  1 前置落定复核期间越过 6 小时 → timeout（前置墙钟超时），下一条前置与主任务未发；
  2 主任务落定复核期间越过 6 小时 → timeout（墙钟超时），不把该次复核判成功。
"""
import tempfile
from pathlib import Path

import harness
from helpers import PROMPT, world, tmp_env


class SettleDeadlineClock(harness.VirtualClock):
    """每次静置推进 11000 秒：两次静置累计 22000 秒，越过 21600 秒墙钟。"""

    def sleep(self, s):
        self.t += 11000.0 if s == harness.pipeline.SETTLE_SECONDS else s


def _argv(td, rid, presteps=()):
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    a = ["--target", "t99", "--release-id", rid,
         "--prompt-file", str(pf), "--space", "main"]
    for p in presteps:
        a += ["--prestep", p]
    return a


def main():
    # 1 前置落定复核期间越过 6 小时：timeout，下一条前置不发送、主任务不发送
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "deadline-prestep-1", ["/model opus", "/compact"]),
                        world=w, env=tmp_env(td), clock=SettleDeadlineClock())
    assert r.rc == 1 and r.result["ok"] is False, r.result
    assert r.result["error"]["kind"] == "timeout", r.result
    assert "前置墙钟超时" in r.result["error"]["message"], r.result
    assert w.sends == [("t99", "/model opus", True)], w.sends
    assert r.ledger["phase"] == "error:timeout", r.ledger
    print("1 prestep settle crosses 6h: timeout, next prestep + main unsent ok")

    # 2 主任务落定复核期间越过 6 小时：timeout，该次复核不判成功
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "deadline-main-1"), world=w,
                        env=tmp_env(td), clock=SettleDeadlineClock())
    assert r.rc == 1 and r.result["ok"] is False, r.result
    assert r.result["error"]["kind"] == "timeout", r.result
    assert "墙钟超时" in r.result["error"]["message"], r.result
    assert "前置墙钟超时" not in r.result["error"]["message"], r.result
    assert w.sends == [("t99", PROMPT, True)], w.sends
    assert "reply" not in r.result, r.result
    assert r.ledger["phase"] == "error:timeout", r.ledger
    print("2 main settle crosses 6h: timeout, review not marked successful ok")

    print("all settle deadline tests passed")


if __name__ == "__main__":
    main()

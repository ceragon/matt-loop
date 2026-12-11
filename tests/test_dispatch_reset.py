#!/usr/bin/env python3
"""test_dispatch_reset.py — 前置命令（--prestep）流程测试（FakeHerdr 假世界，ADR-0029 S3）。

跑法：python3 tests/test_dispatch_reset.py
覆盖：
  1 不传 --prestep：只发主任务一条，台账 prestep 为空列表。
  2 --prestep "/clear"：先发字面命令、落定后再发主任务；台账逐条记命令与发送/落定收据。
  2b --prestep "/new"／"/compact" 发对应字面命令。
  2c --prestep "/clear now"：带参数的重置命中，命令原样发出。
  3 前置拒发（非 done）：整轮停，主任务未发，台账该前置无 send 收据。
  4 前置已发、主任务拒发：台账该前置有 send＋done_at 收据。
  5 前置落定复核：屏幕一直变→前置墙钟 timeout、主任务未发；先变后静置→落定 done。
  6 多条前置按给出次序逐条发、每条恰一次，主任务最后一条。
  7 所有前置共用一个 21600 秒（6 小时）墙钟：首条落定后第二条仍按同一截止点超时（主任务未发）。
  8 受理期三条机械校验：空/纯空白、含换行、去空白后不以 / 开头 → bad_args、零发送、id 不消耗。
"""
import tempfile
from pathlib import Path

import harness
from helpers import PROMPT, SCREEN, world, tmp_env


class _PrestepWallClock(harness.VirtualClock):
    """前置墙钟场景：每次静置（SETTLE_SECONDS）推进 6000 秒，两次静置累计 12000 秒；
    第一条前置可落定，累计越过 21600 秒后下一条（或下一轮）超时。"""

    def sleep(self, s):
        self.t += 6000.0 if s == harness.pipeline.SETTLE_SECONDS else s


def _argv(td, rid, presteps=()):
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    a = ["--target", "t99", "--release-id", rid,
         "--prompt-file", str(pf), "--space", "main"]
    for p in presteps:
        a += ["--prestep", p]
    return a


def main():
    # 1 不传 --prestep：只发主任务
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-compat-1"), world=w, env=tmp_env(td))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", PROMPT, True)], w.sends
    assert r.ledger["prestep"] == [], r.ledger
    assert "prestep" not in r.result and "reset_send" not in r.ledger, r.ledger
    print("1 no --prestep: single main send, empty prestep ledger ok")

    # 2 --prestep "/clear"：两条发送，前置在前
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-clear-1", ["/clear"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/clear", True), ("t99", PROMPT, True)], w.sends
    assert "prestep" not in r.result, r.result
    rec = r.ledger["prestep"][0]
    assert rec["command"] == "/clear" and rec["send"] and rec["done_at"], rec
    assert r.ledger["phase"] == "done"
    print("2 --prestep /clear: /clear then main, ledger records the prestep ok")

    # 2b /new /compact 发对应字面命令
    for literal in ("/new", "/compact"):
        w = world()
        with tempfile.TemporaryDirectory() as td:
            r = harness.run(_argv(td, "prestep-lit-" + literal.strip("/"), [literal]),
                            world=w, env=tmp_env(td))
        assert r.rc == 0 and w.sends[0] == ("t99", literal, True), (literal, w.sends)
        assert r.ledger["prestep"][0]["command"] == literal
    print("2b /new /compact: literal commands sent ok")

    # 2c 带参数的重置命中：命令原样发出
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-param-1", ["/clear now"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 0 and w.sends == [("t99", "/clear now", True),
                                     ("t99", PROMPT, True)], w.sends
    assert r.ledger["prestep"][0]["command"] == "/clear now"
    print("2c reset word with params: literal command sent, no refusal ok")

    # 3 前置拒发（复核非 done）：整轮停，主任务未发
    w = world()
    w.fail("send", "error", kind="status_mismatch", nth=1)
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-refuse-pre", ["/clear"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 1 and not r.result["ok"], r.result
    assert r.result["error"]["kind"] == "send_refused", r.result
    rec = r.ledger["prestep"][0]
    assert rec == {"command": "/clear"}, rec      # 未发出：无 send 收据
    assert "prestep" not in r.result["error"], r.result
    assert w.sends == [], w.sends
    assert r.ledger["phase"].startswith("error:")
    print("3 prestep refused: round aborts, main not sent, no send receipt ok")

    # 4 前置已发、主任务拒发：前置收据完整
    w = world()
    w.fail("send", "error", kind="status_mismatch", nth=2)
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-refuse-main", ["/clear"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 1 and not r.result["ok"], r.result
    assert r.result["error"]["kind"] == "send_refused", r.result
    rec = r.ledger["prestep"][0]
    assert rec["command"] == "/clear" and rec["send"] and rec["done_at"], rec
    assert w.sends == [("t99", "/clear", True)], w.sends
    print("4 prestep sent, main refused: prestep receipt kept ok")

    # 5 前置落定复核：屏幕一直变→timeout、主任务未发；先变后静置→done
    w = world()
    w.screen_sequence("t99", ["变一", "变二", "变三"])
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-settle-change", ["/clear"]),
                        world=w, env=tmp_env(td), clock=_PrestepWallClock())
    assert r.rc == 1 and r.result["error"]["kind"] == "timeout", r.result
    assert w.sends == [("t99", "/clear", True)], w.sends   # 主任务未发
    assert r.ledger["phase"] == "error:timeout", r.ledger
    w = world()
    w.screen_sequence("t99", ["变一", "变二", SCREEN])
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-settle-stable", ["/clear"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/clear", True), ("t99", PROMPT, True)], w.sends
    assert r.ledger["phase"] == "done" and r.ledger["prestep"][0]["done_at"], r.ledger
    print("5 settle recheck: changing->timeout/main unsent, settling->done ok")

    # 6 多条前置按给出次序、每条恰一次
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-order-1", ["/model opus", "/clear"]),
                        world=w, env=tmp_env(td))
    assert r.rc == 0 and r.result["ok"], r.result
    assert w.sends == [("t99", "/model opus", True), ("t99", "/clear", True),
                       ("t99", PROMPT, True)], w.sends
    assert [p["command"] for p in r.ledger["prestep"]] == ["/model opus", "/clear"]
    assert all(p.get("done_at") for p in r.ledger["prestep"]), r.ledger
    print("6 multiple presteps: ordered, each sent exactly once ok")

    # 7 所有前置共用同一墙钟截止：首条落定耗掉大半后，第二条按同一截止点超时。
    # 每条独立计时的实现会让第二条重新获得 21600 秒并成功，本断言即红。
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, "prestep-shared-wall", ["/clear", "/model opus"]),
                        world=w, env=tmp_env(td), clock=_PrestepWallClock())
    assert r.rc == 1 and r.result["error"]["kind"] == "timeout", r.result
    assert w.sends == [("t99", "/clear", True), ("t99", "/model opus", True)], w.sends
    assert ("t99", PROMPT, True) not in w.sends, w.sends   # 主任务未发
    print("7 presteps share one wall clock: second times out on the same deadline ok")

    # 8 受理期三条机械校验：空/纯空白、含换行、去空白后不以 / 开头 → bad_args、零发送、id 不消耗
    for i, bad in enumerate(("", "   ", "a\nb", "clear")):
        w = world()
        with tempfile.TemporaryDirectory() as td:
            r = harness.run(_argv(td, "prestep-bad-%d" % i, [bad]),
                            world=w, env=tmp_env(td))
        assert r.rc == 2 and r.result["error"]["kind"] == "bad_args", (bad, r.result)
        assert w.sends == [] and w.hc_calls == [], (bad, w.sends)
        assert r.ledger is None, (bad, "拒发不写台账")
    print("8 prestep mechanical checks: empty/blank/newline/non-slash -> bad_args, id unconsumed ok")

    print("all prestep tests passed")


if __name__ == "__main__":
    main()

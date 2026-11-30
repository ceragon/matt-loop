#!/usr/bin/env python3
"""test_dispatch_target_model.py — /model 作为通用前置（--prestep）的流程测试。

跑法：python3 tests/test_dispatch_target_model.py
--target-model 已退役（ADR-0029 S3），切模型改写成 `--prestep "/model <名字>"`。
覆盖（原 ADR-0006 契约平移到 --prestep）：
  1 不传 --prestep：只发主任务一条，台账 prestep 为空。
  2 --prestep "/model <名字>"：先发字面命令、落定后再发主任务；台账逐条记命令。
  3 重置＋切模型同传：顺序严格按给出次序 /clear → /model → 主任务。
  4 名字原样透传（provider/id:thinking 形状），脚本不映射不校验。
  5 切模型前置拒发：整轮停，主任务未发，台账无 send 收据。
  6 重置已发、切模型前置拒发：重置收据完整、切模型无 send。
  7 两前置已发、主任务拒发：两前置收据都完整（部分状态）。
  8 会话起始 skill＋turn>0＋无重置前置：切模型不能替代重置，仍 reset_required。
  9 turn==0 豁免＋切模型前置照跑。
 10 duplicate_release 优先于一切前置。
"""
import tempfile
from pathlib import Path

import harness
from fake_herdr import FakeHerdr
from helpers import PROMPT, SCREEN, tmp_env, loop_root


def _world(turn=5, refuse_nth=None):
    """既有 idle agent t99＋main 空间 pane 已在＋稳定屏幕；refuse_nth 定位第几次 send 拒发。"""
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"}, turn=turn)
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    w.screen("t99", SCREEN)
    if refuse_nth is not None:
        w.fail("send", "error", kind="status_mismatch", nth=refuse_nth)
    return w


def _argv(td, rid, presteps=(), prompt=PROMPT, pre_ledger=False):
    pf = Path(td) / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    ld = loop_root(td)
    if pre_ledger:
        (ld / "runs").mkdir(parents=True)
        (ld / "runs" / (rid + ".json")).write_text("{}", encoding="utf-8")
    a = ["--target", "t99", "--release-id", rid,
         "--prompt-file", str(pf), "--space", "main"]
    for p in presteps:
        a += ["--prestep", p]
    return a


def run_case(presteps, w, rid, prompt=PROMPT, pre_ledger=False):
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv(td, rid, presteps=presteps, prompt=prompt,
                              pre_ledger=pre_ledger),
                        world=w, env=tmp_env(td))
        return r.rc, r.result, r.ledger


def main():
    # 1 不传 --prestep
    w = _world()
    rc, res, led = run_case((), w, "tm-compat-1")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t99", PROMPT, True)], w.sends
    assert led["prestep"] == [] and "prestep" not in res, led
    print("1 no --prestep: single main send, empty prestep ledger ok")

    # 2 单独带 /model 前置：前置在前，主任务在后
    w = _world()
    rc, res, led = run_case(("/model sonnet",), w, "tm-standalone-1")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t99", "/model sonnet", True), ("t99", PROMPT, True)], w.sends
    assert led["prestep"][0]["command"] == "/model sonnet" and led["prestep"][0]["done_at"]
    assert "prestep" not in res and led["phase"] == "done"
    print("2 standalone /model prestep: /model then main ok")

    # 3 重置＋切模型同传：顺序严格按给出次序
    w = _world()
    rc, res, led = run_case(("/clear", "/model opus"), w, "tm-combo-1")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t99", "/clear", True), ("t99", "/model opus", True),
                       ("t99", PROMPT, True)], w.sends
    assert [p["command"] for p in led["prestep"]] == ["/clear", "/model opus"]
    print("3 reset+model presteps: order follows the command line ok")

    # 4 名字原样透传（provider/id:thinking 形状），不映射不校验
    w = _world()
    name = "anthropic/claude-sonnet-4-5:high"
    rc, res, led = run_case(("/model " + name,), w, "tm-literal-1")
    assert rc == 0 and w.sends[0] == ("t99", "/model " + name, True), w.sends
    assert led["prestep"][0]["command"] == "/model " + name
    print("4 literal passthrough (provider/id:thinking): no mapping, no validation ok")

    # 5 切模型前置拒发：整轮停，主任务未发
    w = _world(refuse_nth=1)
    rc, res, led = run_case(("/model sonnet",), w, "tm-refuse-pre")
    assert rc == 1 and not res["ok"], res
    assert res["error"]["kind"] == "send_refused", res
    assert led["prestep"] == [{"command": "/model sonnet"}], led
    assert "prestep" not in res["error"] and w.sends == [], w.sends
    assert led["phase"].startswith("error:")
    print("5 model prestep refused: round aborts, main not sent ok")

    # 6 重置已发、切模型前置拒发
    w = _world(refuse_nth=2)
    rc, res, led = run_case(("/clear", "/model opus"), w, "tm-refuse-model")
    assert rc == 1 and not res["ok"], res
    assert res["error"]["kind"] == "send_refused", res
    assert led["prestep"][0]["send"] and led["prestep"][0]["done_at"], led
    assert led["prestep"][1] == {"command": "/model opus"}, led
    assert w.sends == [("t99", "/clear", True)], w.sends
    print("6 reset sent, model prestep refused: reset receipt kept ok")

    # 7 两前置已发、主任务拒发
    w = _world(refuse_nth=3)
    rc, res, led = run_case(("/clear", "/model opus"), w, "tm-refuse-main")
    assert rc == 1 and not res["ok"], res
    assert res["error"]["kind"] == "send_refused", res
    assert all(p.get("send") and p.get("done_at") for p in led["prestep"]), led
    assert w.sends == [("t99", "/clear", True), ("t99", "/model opus", True)], w.sends
    print("7 both presteps sent, main refused: both receipts kept ok")

    # 8 会话起始 skill＋turn>0＋无重置前置：切模型不能替代重置
    w = _world(turn=5)
    rc, res, led = run_case(("/model opus",), w, "tm-discipline-1", prompt="/wayfinder #7")
    assert rc == 2 and not res["ok"], res
    assert res["error"]["kind"] == "reset_required", res
    assert "prestep" not in res and w.sends == [], w.sends
    assert led is None, "拒发应在写台账前，放行 id 不消耗"
    print("8 start-skill turn>0 without reset prestep: still reset_required ok")

    # 9 turn==0 豁免＋切模型前置照跑
    w = _world(turn=0)
    rc, res, led = run_case(("/model gemini-3-pro",), w, "tm-fresh-1",
                            prompt="/wayfinder #7")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t99", "/model gemini-3-pro", True),
                       ("t99", "/wayfinder #7", True)], w.sends
    assert led["prestep"][0]["command"] == "/model gemini-3-pro"
    print("9 turn==0 exempt + model prestep still runs ok")

    # 10 duplicate_release 优先于一切前置
    w = _world()
    rc, res, led = run_case(("/clear", "/model opus"), w, "tm-dup-1", pre_ledger=True)
    assert rc == 1 and not res["ok"], res
    assert res["error"]["kind"] == "duplicate_release", res
    assert w.sends == [], w.sends
    print("10 duplicate_release takes precedence over presteps ok")

    print("all prestep-model tests passed")


if __name__ == "__main__":
    main()

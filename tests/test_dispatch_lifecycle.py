#!/usr/bin/env python3
"""test_dispatch_lifecycle.py — 会话生命周期三 bug 测试（#46，ADR-0009/0011 修订，FakeHerdr 假世界）。

跑法：python3 tests/test_dispatch_lifecycle.py
缝：唯一业务缝 harness.run（CLI 契约，T5b/ADR-0021）；场景用 FakeHerdr 世界方法与旋钮构造，
断言只认 stdout 一行 JSON、退出码、台账/result 文件、假世界 sends/hc_calls/app_calls 日志。
覆盖：
  1 Bug1 命名会话独立于调用方：创建/重建的 hc run 必带 --no-parent（调用方背景终端退出不连带杀）。
  2 Bug3 创建路径领养先于等 agent 就绪：卡弹框（dialog）→ 会话已领养可见
    （workspace=adopted＋pane_adopted）＋error=dialog_blocked；主任务零发送、id 消耗；
    用户处理后新 id 走既有路径重试。

T5b（ADR-0021，#99）：完整轮用例迁 FakeHerdr＋harness.run（唯一 CLI 缝）；卡弹框经
will_launch(…, "dialog")。赠送 shell 清理随 ADR-0029 S5 退场，相关用例一并删除。
R（#104）：共享常量迁 helpers 单一出处。
"""
import tempfile
from pathlib import Path

import harness
from fake_herdr import FakeHerdr
from helpers import PROMPT, LAUNCH, NAME, DISPLAY, tmp_env, loop_root


def run_round(w, rid, *, target=NAME, launch=None, cwd=None,
              reset=None, model=None, prompt=PROMPT,
              pre_ledger=False, td=None, display_name="auto", space="main"):
    """装配 argv＋经唯一 harness.run 跑一轮（不替换任何全局）。返回 (rc, result, ledger, td)。
    td 可传入复用（同 id 重试）。display_name="auto"：带 --launch 时自动补 DISPLAY。"""
    if td is None:
        td = tempfile.mkdtemp()
    pf = Path(td) / "prompt.md"
    pf.write_text(prompt, encoding="utf-8")
    ld = loop_root(td)
    if pre_ledger:
        (ld / "runs").mkdir(parents=True, exist_ok=True)
        (ld / "runs" / (rid + ".json")).write_text("{}", encoding="utf-8")
    argv = ["--target", target, "--release-id", rid,
            "--prompt-file", str(pf)]
    if launch is not None:
        argv += ["--launch", launch]
    if cwd is not None:
        argv += ["--cwd", cwd]
    if display_name == "auto":
        display_name = DISPLAY if launch is not None else None
    if display_name is not None:
        argv += ["--display-name", display_name]
    if reset is not None:
        argv += ["--prestep", "/" + reset]
    if model is not None:
        argv += ["--prestep", "/model " + model]
    if space is not None:
        argv += ["--space", space]
    r = harness.run(argv, world=w, env=tmp_env(td))
    if r.ledger is not None:
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip(), \
            "result 文件与 stdout 不一致"
    return r.rc, r.result, r.ledger, td


def _runs(w):
    return [c for c in w.hc_calls if c[0] == "run"]


def _pane_landed(w, addr):
    """跑后经命令层入口只读复核 pane 已落地（T4 先例）。"""
    ls = w.app_json(None, ["ls"], 30)
    return any(t["terminal"] == addr and t["pane"]
               for sp in ls["spaces"] for tb in sp["tabs"] for t in tb["terminals"])


def main():
    # 1 Bug1：创建必带 --no-parent（命名会话无父链、跨轮持久，不随调用方终端死）
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "life-noparent-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 0 and res["ok"], res
    runs = _runs(w)
    assert len(runs) == 1 and "--no-parent" in runs[0], runs
    print("1 Bug1 no-parent: create hc run carries --no-parent ok")

    # 2 Bug3：卡弹框 → 领养先于等就绪执行，会话可见（恒可见不变量），整轮停、不发主任务
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "dialog")
    rc, res, led, td = run_round(w, "life-dialog-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 1 and res["error"]["kind"] == "dialog_blocked", res
    assert led["workspace"] == "adopted", "卡弹框也须领养可见，不随就绪失败丢可见性"
    assert led["launched"] is True and led["launch_sent"] is True, res
    assert led["pane_adopted"] is True, "pane 已经 keep 落地，如实报"
    new_addr = led["target_address"]
    assert any(c[:2] == ["do", "terminal.keep"] for c in w.app_calls), "领养须已经执行"
    assert _pane_landed(w, new_addr), "pane 已落地，用户看得见卡住的会话"
    assert w.sends == [(new_addr, LAUNCH, False)], "主任务零发送"
    assert led["phase"] == "error:dialog_blocked" and led["workspace"] == "adopted"
    # 放行 id 消耗（部分状态已发生）：同 id 重试拒；用户处理弹框后新 id 走既有路径
    rc, res2, _, _ = run_round(w, "life-dialog-1",
                               launch=LAUNCH, cwd="/proj", td=td)
    assert rc == 1 and res2["error"]["kind"] == "duplicate_release", res2
    w.set_status(new_addr, "idle")   # 用户到屏幕前处理了弹框
    rc, res3, led3, _ = run_round(w, "life-dialog-fix", td=td)
    assert rc == 0 and res3["ok"], res3
    assert led3["workspace"] == "adopted" and w.sends[-1] == (new_addr, PROMPT, True)
    print("2 Bug3 dialog-blocked: adopt before agent-ready, visible + dialog_blocked, new-id retry ok")

    print("ALL LIFECYCLE TESTS PASSED")


if __name__ == "__main__":
    main()

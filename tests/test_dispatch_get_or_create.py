#!/usr/bin/env python3
"""test_dispatch_get_or_create.py — 命名会话 get-or-create 分流测试（ADR-0009，mock hc/herdr-app）。

跑法：python3 tests/test_dispatch_get_or_create.py
缝：唯一业务缝 harness.run（CLI 契约，T4/ADR-0021）；场景用 FakeHerdr 世界方法与三类旋钮
构造，断言只认 stdout 一行 JSON、退出码、台账/result 文件、假世界 sends/hc_calls/app_calls 日志。
R（ADR-0021，#104）：残留兼容面（NamedFakeHc/run_case/从 reset 转口 FakeApp 的跨文件
import/import 期环境写入）已删，棘轮白名单条目随之删除；隔离由 harness.run 的
Deps.env 注入承担（默认空映射，不读 os.environ、不写模块全局）。
共享常量迁 helpers 单一出处；run_round/_runs/_labels 活助手留本地。
覆盖：
  1 CLI 静态契约：--launch/--cwd 成对（单传 bad_args rc2）；--switch-agent/--exit-command/
    --exit-keys 已移除（argparse 拒）。
  2 创建快乐路径：not_found → hc run --bg --keep --name --cwd -- zsh -l → 打 loop 标签
    → 等 shell → 裸 send 启动命令 → 等 agent 就绪 → 核身份 → 领养 → 主任务；
    台账 target=名字、target_address=解析 t 号、launched、workspace=adopted。
  2b 创建＋新鲜豁免：reset_skipped、切模型照跑、起始 skill 豁免、每条发送恰一次。
  3 复活快乐路径（不 run/不重写标签/终端级 turn 保留）；3b 复活新鲜豁免（turn>0 不看）；
    3c 复活 launch_required 同 id 重试。
  4 占位呈报（无标签/前台认不出）；4b 残留 loop-agent 标签不影响判据；
    4h 不再区分 agent kind（前台 grok、status.app=grok 照发）。
    （仅带 `--launch` 且同名空闲的替换路径会 kill（ADR-0031），其余路径永不 kill：
    重建路径与 --rebuild 已删。）
  5 finished→同名创建旧留审计；5b 创建 launch_required 同 id 重试；5c 非法会话名 bad_args；
    5d-5h launch_failed 各部分状态（发送失败/超时/终端死亡/身份不符/标签失败）；
    5i duplicate_release 优先；5j 复活 launch_failed 变体（发送失败/超时/死亡）。
"""
import contextlib
import io
import json
import tempfile
from pathlib import Path

import harness
from harness import dispatch
from fake_herdr import FakeHerdr
from helpers import PROMPT, LAUNCH, NAME, DISPLAY, timeout_clock, tmp_env, loop_root


def run_round(w, rid, *, target=NAME, launch=None, cwd=None,
              reset=None, model=None, prompt=PROMPT,
              pre_ledger=False, td=None, display_name="auto", space="main",
              clock=None):
    """装配 argv＋经唯一 harness.run 跑一轮（不替换任何全局）。返回 (rc, result, ledger, td)。
    td 可传入复用（同 id 重试）。display_name="auto"：带 --launch 时自动补 DISPLAY。
    clock 透传 harness.run：墙钟超时场景传 helpers.timeout_clock()。"""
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
    r = harness.run(argv, world=w, env=tmp_env(td), clock=clock)
    if r.ledger is not None:
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip(), \
            "result 文件与 stdout 不一致"
    return r.rc, r.result, r.ledger, td


def _runs(w):
    return [c for c in w.hc_calls if c[0] == "run"]


def _labels(w):
    return [c for c in w.hc_calls if c[0] == "label"]


def _gets(w, addr):
    return sum(1 for c in w.hc_calls if c[0] == "get" and c[1] == addr)


def main():
    # 1 CLI 静态契约
    base = ["--target", NAME, "--release-id", "r1", "--prompt-file", "p.txt", "--space", "main"]
    a = dispatch.parse_args(base + ["--launch", LAUNCH, "--cwd", "/proj"])
    assert a.launch == LAUNCH and a.cwd == "/proj"
    for removed in (("--switch-agent", LAUNCH), ("--exit-command", "/exit"),
                    ("--exit-keys", "ctrl+d")):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                dispatch.parse_args(base + list(removed))
            raise AssertionError("%s 应已被移除" % removed[0])
        except SystemExit as e:
            assert e.code == 2, e.code
    # --launch/--cwd 单传：bad_args rc2、零发送、id 不消耗
    for kw in ({"launch": LAUNCH}, {"cwd": "/proj"}):
        w = FakeHerdr()
        w.add_space(name="main")
        rc, res, led, td = run_round(w, "static-pair", **kw)
        assert rc == 2 and res["error"]["kind"] == "bad_args", res
        assert w.sends == [] and _runs(w) == []
        assert led is None
    print("1 CLI statics: --launch/--cwd paired, switch flags removed, bad_args rc2 ok")

    # 2 创建快乐路径：not_found → run → label → 等 shell → send 启动 → 等 agent → 领养 → 主任务
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "create-happy-1",
                                 launch=LAUNCH, cwd="/proj", prompt="$implement-spec 182")
    assert rc == 0 and res["ok"], res
    # run 形状：--bg --keep --name --cwd -- zsh -l（单形态 shell 包装）
    runs = _runs(w)
    assert len(runs) == 1, runs
    run_args = runs[0]
    assert run_args[0] == "run" and "--bg" in run_args and "--keep" in run_args
    assert "--no-parent" in run_args, "命名会话独立于调用方终端（#46 Bug1）"
    assert run_args[run_args.index("--name") + 1] == NAME
    assert run_args[run_args.index("--cwd") + 1] == "/proj"
    assert run_args[-3:] == ["--", "zsh", "-l"], run_args
    # 标签：只打 loop=1（S4 取消 loop-agent 标签）
    labels = _labels(w)
    assert labels and labels[0][2:] == ["loop=1"], labels
    # 发送：启动命令裸 send（shell 不报 idle、不带 --if）＋主任务 --if idle，共两条
    new_addr = led["target_address"]
    assert w.sends == [(new_addr, LAUNCH, False), (new_addr, "$implement-spec 182", True)], w.sends
    # 领养：status 探测 → ls 核 pane → keep → ls 复核；绝不用裸 herdr-app
    # 显示名落地（ADR-0010，run_round 自动注入 DISPLAY）：ls 定位 tab → tab.rename → ls 复核名
    assert [c[0] for c in w.app_calls] == ["status", "ls", "do", "ls", "ls", "do", "ls"], w.app_calls
    assert w.app_calls[2][1] == "terminal.keep"
    assert json.loads(w.app_calls[2][2]) == {"terminal": new_addr}
    assert w.app_calls[5][1] == "tab.rename"
    assert all(c for c in w.app_calls), "不许裸 herdr-app 探针"
    # 台账契约：target 恒传入名字、target_address 解析 t 号、launched、workspace
    assert led["target"] == NAME and led["target_address"] == new_addr, res
    assert led["launched"] is True and led["workspace"] == "adopted", res
    assert led["target_address"] == new_addr and led["launched"] is True
    assert led["launch"] == LAUNCH and led["cwd"] == "/proj"
    assert led["phase"] == "done"
    print("2 create happy path: run->label->shell->launch->agent->adopt->main, result fields ok")

    # 2c #40 领养复核轮询：keep 后 pane 延迟落地（land_after=3）→ 轮询等到→adopted。
    #    单次 ls（旧行为）会跑在落地前误判 no_pane；轮询须反复 ls 直到 pane 出现。
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    w.delay("terminal.keep", "land_after", after=3)
    rc, res, led, td = run_round(w, "adopt-delay-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 0 and res["ok"], res
    assert led["workspace"] == "adopted" and led["phase"] == "done", res
    keep_idx = next(i for i, c in enumerate(w.app_calls)
                    if c[:2] == ["do", "terminal.keep"])
    post_keep_ls = [c for c in w.app_calls[keep_idx + 1:] if c[0] == "ls"]
    assert len(post_keep_ls) >= 3, w.app_calls
    print("2c #40 adopt poll: delayed pane (land_after=3) -> adopted via polling ok")

    # 2d #40 窗口耗尽：keep 真失败（noop，pane 永不落地）→ 轮询窗口耗尽→
    #    adopt_failed/no_pane，部分状态不变（终端已建 launched、workspace failed）。
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    w.fail("terminal.keep", "noop")
    rc, res, led, td = run_round(w, "adopt-no-pane-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 1 and res["error"]["kind"] == "adopt_failed", res
    assert led["adopt_reason"] == "no_pane", res
    assert led["workspace"] == "failed" and led["launched"] is True, res
    assert led["phase"] == "error:adopt_failed"
    print("2d #40 adopt poll: keep no_pane -> window exhausted -> adopt_failed/no_pane ok")

    # 2b 创建＋新鲜豁免：/clear 被逐条跳过（reset_skipped 只记被跳过的）、切模型照跑、起始 skill 豁免
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "create-fresh-1", launch=LAUNCH, cwd="/proj",
                                 reset="clear", model="opus",
                                 prompt="/wayfinder #7")
    assert rc == 0 and res["ok"], res
    new_addr = led["target_address"]
    assert w.sends == [(new_addr, LAUNCH, False), (new_addr, "/model opus", True),
                       (new_addr, "/wayfinder #7", True)], w.sends
    assert led["reset_skipped"] == ["/clear"], res
    assert led["prestep"][0] == {"command": "/clear", "skipped": True,
                                 "skip_reason": "fresh_launch"}, led
    assert "reset_send" not in led and "prestep_send" not in led
    assert len(w.sends) == 3, "启动＋切模型＋主任务各发送成功恰一次"
    print("2b create fresh exemption: reset skipped, model runs, start-skill exempt, one send each ok")

    # 3 复活快乐路径：live＋空闲 shell＋loop 标签符 → 原地重发启动命令；不 run、不重写标签、
    #   名字/cwd/终端级历史不动（turn 保留）；台账无 launched（终端不是本轮建的）
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                   labels={"loop": "1", "loop-agent": "claude"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t50"])
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "revive-happy-1",
                                 launch=LAUNCH, cwd="/proj", prompt="$implement-spec 182")
    assert rc == 0 and res["ok"], res
    assert _runs(w) == [] and _labels(w) == [], "复活不 run/不重写标签"
    assert w.sends == [("t50", LAUNCH, False), ("t50", "$implement-spec 182", True)], w.sends
    assert led["target"] == NAME and led["target_address"] == "t50", res
    assert "launched" not in led and led["turn"] == 8, res
    g = w.hc_json(None, ["get", "t50"], 30)   # 跑后核终端级历史保留（cwd/turn）
    assert g["cwd"] == "/proj" and g["turn"] == 8
    assert led["phase"] == "done"
    print("3 revive happy path: in-place launch send, no run/label/kill, terminal turn kept ok")

    # 3b 复活＋新鲜豁免：turn=7（终端级累计）但会话空 → 起始 skill 视同 turn 0 豁免、
    #    /clear 被逐条跳过、切模型照跑
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                   labels={"loop": "1", "loop-agent": "claude"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t50"])
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "revive-fresh-1", launch=LAUNCH, cwd="/proj",
                                 reset="clear", model="opus",
                                 prompt="/implement #38")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t50", LAUNCH, False), ("t50", "/model opus", True),
                       ("t50", "/implement #38", True)], w.sends
    assert led["reset_skipped"] == ["/clear"], res
    print("3b revive fresh exemption: turn>0 ignored, reset skipped, model runs ok")

    # 3c 复活缺 --launch：launch_required rc2、零发送、id 不消耗；补参同 id 重试成功
    w = FakeHerdr()
    w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                   labels={"loop": "1", "loop-agent": "claude"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t50"])
    w.will_launch(LAUNCH, "agent")
    td = tempfile.mkdtemp()
    rc, res, led, _ = run_round(w, "revive-req-1", td=td)
    assert rc == 2 and res["error"]["kind"] == "launch_required", res
    assert w.sends == [] and led is None, "零发送、id 不消耗"
    rc, res, led, _ = run_round(w, "revive-req-1", launch=LAUNCH, cwd="/proj",
                                td=td)
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t50", LAUNCH, False), ("t50", PROMPT, True)], w.sends
    print("3c revive launch_required: rc2 id unconsumed, same-id retry with params ok")

    # 4 占位：live＋无 loop 标签 → session_occupied 停轮呈报（地址/前台/turn/状态），不建不 kill
    w = FakeHerdr()
    w.add_terminal(address="t60", name=NAME, fg="wrong", status="idle", turn=3, labels={})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t60"])
    rc, res, led, td = run_round(w, "occ-nolabel-1")
    assert rc == 1 and res["error"]["kind"] == "session_occupied", res
    msg = res["error"]["message"]
    assert "t60" in msg and "grok" in msg and "turn=3" in msg and "idle" in msg, msg
    assert w.sends == [] and _runs(w) == [] and led is None
    print("4 occupied (no loop label): session_occupied reports address/fg/turn/state, no side effects ok")

    # 4b 残留 loop-agent 标签不影响判据（S4 取消该标签）：loop=1＋status.app 非空 → 既有
    w = FakeHerdr()
    w.add_terminal(address="t60", name=NAME, fg="agent", turn=3,
                   labels={"loop": "1", "loop-agent": "grok"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t60"])
    rc, res, led, td = run_round(w, "occ-label-1")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t60", PROMPT, True)], w.sends
    print("4b stale loop-agent label ignored: existing path ok")

    # 4h 不再区分 agent kind：前台是 grok、status.app=grok → 既有路径，主任务照发
    w = FakeHerdr()
    w.add_terminal(address="t60", name=NAME, fg="wrong", status="idle", turn=3,
                   labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t60"])
    rc, res, led, td = run_round(w, "occ-fg-1")
    assert rc == 0 and res["ok"], res
    assert w.sends == [("t60", PROMPT, True)], w.sends
    print("4h agent kind not distinguished (grok foreground): existing path ok")

    # 4i 认不出前台：loop=1 但 status.app 为空 → session_occupied 明文报错，不静默拒发
    w = FakeHerdr()
    w.add_terminal(address="t60", name=NAME, fg="agent", app="", turn=3,
                   labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t60"])
    rc, res, led, td = run_round(w, "occ-noapp-1")
    assert rc == 1 and res["error"]["kind"] == "session_occupied", res
    assert "herdr 认不出这个前台程序" in res["error"]["message"], res
    assert w.sends == [] and _runs(w) == [] and led is None
    print("4i unrecognized foreground (status.app empty): explicit session_occupied ok")

    # 5 finished→同名创建：旧条目按 t 号留审计，名字解析到新 live
    w = FakeHerdr()
    w.add_terminal(address="t40", name=NAME, state="finished", fg="shell", turn=18)
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    rc, res, led, td = run_round(w, "finished-create-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 0 and res["ok"], res
    new_addr = led["target_address"]
    assert new_addr != "t40" and led["launched"] is True
    assert w.sends == [(new_addr, LAUNCH, False), (new_addr, PROMPT, True)]
    assert w.hc_json(None, ["get", "t40"], 30)["state"] == "finished", "旧条目留审计"
    print("5 finished -> same-name create: old entry kept for audit, name resolves to new ok")

    # 5b 创建缺 --launch：launch_required rc2、id 不消耗；补参同 id 重试
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "agent")
    td = tempfile.mkdtemp()
    rc, res, led, _ = run_round(w, "create-req-1", td=td)
    assert rc == 2 and res["error"]["kind"] == "launch_required", res
    assert _runs(w) == [] and led is None
    rc, res, led, _ = run_round(w, "create-req-1", launch=LAUNCH, cwd="/proj", td=td)
    assert rc == 0 and res["ok"] and led["launched"] is True, res
    print("5b create launch_required: rc2 id unconsumed, same-id retry ok")

    # 5c 非法会话名创建：bad_args rc2（t 号保留、大写非法），id 不消耗
    for bad in ("t99", "Bad_Name"):
        w = FakeHerdr()
        w.add_space(name="main")
        rc, res, led, td = run_round(w, "badname-%s" % bad, target=bad,
                                     launch=LAUNCH, cwd="/proj")
        assert rc == 2 and res["error"]["kind"] == "bad_args", (bad, res)
        assert _runs(w) == [] and led is None
    print("5c invalid session name for create: bad_args rc2, id unconsumed ok")

    # 5d 启动命令发送失败：launch_failed，终端已建（launched:true）、启动未发
    w = FakeHerdr()
    w.add_space(name="main")
    w.fail("send", "error", nth=1)
    rc, res, led, td = run_round(w, "launch-senderr-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 1 and res["error"]["kind"] == "launch_failed", res
    assert led["launched"] is True and "launch_sent" not in led, res
    assert led["phase"] == "error:launch_failed"
    print("5d launch send failure: launch_failed with launched partial state ok")

    # 5e 等 agent 就绪超时（前台 stuck shell）：launch_failed，启动已发
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "stuck_shell")
    rc, res, led, td = run_round(w, "launch-stuck-1", launch=LAUNCH, cwd="/proj",
                                 clock=timeout_clock())
    assert rc == 1 and res["error"]["kind"] == "launch_failed", res
    assert led["launched"] is True and led["launch_sent"] is True, res
    # 超时在第 1 次 agent-ready 轮询后触发：分流 1 次 get（按名字）＋ shell 就绪 1 次
    # ＋ agent-ready 1 次（#182 起后两者按 hc run 返回的新地址寻址）；
    # 墙钟上限若被改大，这里会多出轮询次数（变异验证的红点）。
    assert _gets(w, NAME) == 1, w.hc_calls
    assert _gets(w, led["target_address"]) == 2, w.hc_calls
    print("5e agent-ready timeout: launch_failed, launch_sent partial state ok")

    # 5f agent 启动期间终端死亡：launch_failed
    w = FakeHerdr()
    w.add_space(name="main")
    w.will_launch(LAUNCH, "die")
    rc, res, led, td = run_round(w, "launch-die-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 1 and res["error"]["kind"] == "launch_failed", res
    assert led["launch_sent"] is True
    print("5f terminal dies during agent start: launch_failed ok")

    # 5g 不再区分 agent kind：启动命令拉起 grok（status.app=grok）也照常发主任务
    for scenario in ("create", "revive"):
        w = FakeHerdr()
        sp = w.add_space(name="main")
        w.will_launch(LAUNCH, "wrong_agent")
        if scenario == "revive":
            w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                           labels={"loop": "1"})
            w.add_tab(sp, terminals=["t50"])
        rc, res, led, td = run_round(w, "launch-wrong-%s" % scenario,
                                     launch=LAUNCH, cwd="/proj")
        assert rc == 0 and res["ok"], (scenario, res)
        assert led["launch_sent"] is True
        addr = led.get("target_address", "t50")
        assert w.sends[-1] == (addr, PROMPT, True), (scenario, w.sends)
    print("5g wrong agent kind (grok) still receives main task: no kind distinction ok")

    # 5h 打标签失败：launch_failed，终端已建
    w = FakeHerdr()
    w.add_space(name="main")
    w.fail("label", "error")
    rc, res, led, td = run_round(w, "launch-labelerr-1",
                                 launch=LAUNCH, cwd="/proj")
    assert rc == 1 and res["error"]["kind"] == "launch_failed", res
    assert led["launched"] is True and "launch_sent" not in led
    print("5h label failure: launch_failed with launched partial state ok")

    # 5i duplicate_release 优先于一切新 kind（含 launch_required）
    w = FakeHerdr()
    w.add_space(name="main")
    rc, res, led, td = run_round(w, "dup-priority-1", pre_ledger=True)
    assert rc == 1 and res["error"]["kind"] == "duplicate_release", res
    assert _runs(w) == [] and w.sends == []
    print("5i duplicate_release takes precedence over launch_required ok")

    # 5j 复活失败变体：launch_failed 部分状态（发送失败/等就绪超时/终端死亡）；
    #    复活不建终端，无 launched 字段
    for effect in ("send_error", "stuck_shell", "die"):
        w = FakeHerdr()
        w.add_terminal(address="t50", name=NAME, fg="shell", turn=7,
                       labels={"loop": "1", "loop-agent": "claude"})
        sp = w.add_space(name="main")
        w.add_tab(sp, terminals=["t50"])
        if effect == "send_error":
            w.fail("send", "error", nth=1)
        else:
            w.will_launch(LAUNCH, effect)
        rc, res, led, td = run_round(w, "revive-fail-%s" % effect,
                                     launch=LAUNCH, cwd="/proj",
                                     clock=timeout_clock() if effect == "stuck_shell" else None)
        assert rc == 1 and res["error"]["kind"] == "launch_failed", (effect, res)
        assert "launched" not in led, "复活不建终端"
        if effect != "send_error":
            assert led["launch_sent"] is True, effect
        assert led["phase"] == "error:launch_failed"
    print("5j revive launch_failed variants: send error / timeout / death partial state ok")

    print("ALL GET-OR-CREATE TESTS PASSED")


if __name__ == "__main__":
    main()
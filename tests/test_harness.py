#!/usr/bin/env python3
"""test_harness.py — 唯一 harness 自身的测试（T3，ADR-0016 决定 9）。

跑法：python3 tests/test_harness.py
只测 harness 的机械职责：装配依赖对象、调用分发脚本入口、把返回码与产物
整理成可断言的东西；全局副作用作用域内替换并恢复；时钟虚拟不真睡。
不解释业务含义（不断言业务分支）。
P2 收口后 harness 不再赋值任何 dispatch 模块全局：命令层、时钟、locate、
http_open/run_cmd、proxy_resolution 全经 Deps 注入；环境映射也走 deps.env，
harness 不再作用域改写 os.environ。
ADR-0027 切片②：抽取整线退役，harness 不再有 extract 注入面。
"""
import json
import os
import tempfile
import time
from pathlib import Path

import harness
from harness import dispatch
from fake_herdr import FakeHerdr
from helpers import PROMPT, SCREEN


def world_with_terminal():
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])   # pane 已在：领养提前返回
    w.screen("t99", SCREEN)
    return w


def base_argv(td, rid, extra=()):
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    return ["--target", "t99", "--release-id", rid,
            "--prompt-file", str(pf), "--loop-dir", str(Path(td) / ".loop"),
            "--space", "main",
            "--wall-clock", "5", "--check-in", "1",
            "--settle-seconds", "0.01", "--settle-checks", "2", *extra]


class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"ok"


class BoomWorld:
    """命令层入口直接抛非 DispatchError：验证 harness 不吞异常、全局原样。"""

    def hc_json(self, hc_bin, args, timeout_s):
        raise RuntimeError("probe boom")

    def app_json(self, app_bin, args, timeout_s):
        raise AssertionError("unreachable")


def main():
    # 1 跑一轮：返回码与产物（stdout JSON、台账、result 文件）整理齐全
    w = world_with_terminal()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(base_argv(td, "harness-1"), world=w)
        assert r.rc == 0, r.result          # 装配正确：一轮跑通（不断言业务分支）
        assert json.loads(r.stdout.strip()) == r.result
        assert isinstance(r.ledger, dict)   # 台账产物被整理出来
        assert r.result_path.read_text(encoding="utf-8").strip() == r.stdout.strip()
        assert r.ledger_path.exists()
    print("1 run collects rc, stdout result, ledger, result file")

    # 2 全局副作用归零：harness 不再替换模块全局，跑后原样；os.environ 也恢复。
    before_env = dict(os.environ)
    saved = (dispatch.hc_json, dispatch.app_json, dispatch.find_tool,
             dispatch.webhook_open, dispatch.run_cmd,
             dispatch.webhook_proxy_resolution)
    w = world_with_terminal()
    with tempfile.TemporaryDirectory() as td:
        harness.run(base_argv(td, "harness-2"), world=w)
    assert (dispatch.hc_json, dispatch.app_json, dispatch.find_tool,
            dispatch.webhook_open, dispatch.run_cmd,
            dispatch.webhook_proxy_resolution) == saved
    assert dict(os.environ) == before_env
    print("2 module globals untouched, os.environ restored")

    # 3 虚拟时钟：settle 静置只推进虚拟时间，不真睡
    w = world_with_terminal()
    clock = harness.VirtualClock()
    with tempfile.TemporaryDirectory() as td:
        argv = base_argv(td, "harness-3",
                         extra=["--settle-seconds", "5"])
        t0 = time.monotonic()
        r = harness.run(argv, world=w, clock=clock)
        elapsed = time.monotonic() - t0
        assert r.rc == 0, r.result
        assert clock.t >= 10, clock.t     # 2 次静置 × 5 秒全记在虚拟时钟上
        assert elapsed < 2, elapsed       # 真实时间没睡
    print("3 virtual clock advances without real sleeping")

    # 4 前置路径全部经 Deps（不再有模块级 hc_json/time 残留）：--reset 跑通即证。
    w = world_with_terminal()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(base_argv(td, "harness-4", extra=["--reset", "clear"]),
                        world=w)
        assert r.rc == 0, r.result
    print("4 reset prestep runs entirely through Deps injection")

    # 5 env 注入到达分发脚本（Deps.env）：配 webhook env 后 http_open 被调用。
    calls = []
    def marker_open(req, timeout, proxies):
        calls.append(req.full_url)
        return FakeResp()
    w = world_with_terminal()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(base_argv(td, "harness-5"), world=w,
                        env={"LOOP_WEBHOOK_URL": "https://example.invalid/hook",
                             "LOOP_WEBHOOK_SECRET": "s3cret"},
                        http_open=marker_open,
                        proxy_resolution=lambda url: ({}, "none"))
        assert r.rc == 0 and r.result["webhook"] == "sent", r.result
    assert calls == ["https://example.invalid/hook"], calls
    assert dict(os.environ) == before_env
    print("5 env mapping reaches dispatch via Deps.env, os.environ restored")

    # 6 已随学习整线退役删除（ADR-0027 决定 1）：LOOP_LEARNING/LOOP_LEARNING_DIR
    #   不再有任何读取点，原「学习 env 到达 learning_dir」用例失去被测对象。

    # 7 http_open/run_cmd 经 Deps 注入（不再替换模块全局）：直接读注入面。
    saved_open, saved_cmd = dispatch.webhook_open, dispatch.run_cmd
    calls7 = []
    marker_open7 = lambda req, timeout, proxies: calls7.append(("open", req, proxies))
    marker_cmd7 = lambda argv, timeout_s: calls7.append(("cmd", list(argv), timeout_s))
    deps = dispatch.Deps(http_open=marker_open7, run_cmd=marker_cmd7)
    deps.run_cmd(["probe-cmd"], 7)
    deps.http_open("probe-req", 5, {"https": "p"})
    assert ("cmd", ["probe-cmd"], 7) in calls7, calls7
    assert ("open", "probe-req", {"https": "p"}) in calls7, calls7
    assert dispatch.webhook_open is saved_open and dispatch.run_cmd is saved_cmd
    print("7 injected http_open/run_cmd reach Deps surface, module globals untouched")

    # 9 proxy_resolution 经 Deps 注入（不再替换模块全局）：直接读注入面。
    saved_proxy = dispatch.webhook_proxy_resolution
    marker_proxy = lambda url: ({"https": "http://proxy.invalid:1"}, "env")
    deps = dispatch.Deps(proxy_resolution=marker_proxy)
    assert deps.proxy_resolution("https://example.invalid/x") == (
        {"https": "http://proxy.invalid:1"}, "env")
    assert dispatch.webhook_proxy_resolution is saved_proxy
    print("9 injected proxy_resolution reaches Deps surface, module global untouched")

    # 9c 异常退出也无条件恢复：轮内抛非预期异常时模块全局与 os.environ 仍原样，
    #    异常原样外抛（harness 已不写 os.environ，这里顺带守住）。
    before_env = dict(os.environ)
    saved_all = (dispatch.hc_json, dispatch.app_json, dispatch.find_tool,
                 dispatch.webhook_open, dispatch.run_cmd,
                 dispatch.webhook_proxy_resolution)
    with tempfile.TemporaryDirectory() as td:
        try:
            harness.run(base_argv(td, "harness-9c"), world=BoomWorld())
            raise AssertionError("异常须原样外抛")
        except RuntimeError as e:
            assert str(e) == "probe boom", e
    assert (dispatch.hc_json, dispatch.app_json, dispatch.find_tool,
            dispatch.webhook_open, dispatch.run_cmd,
            dispatch.webhook_proxy_resolution) == saved_all
    assert dict(os.environ) == before_env
    print("9c module globals and os.environ restored on exception exit")

    print("all harness tests passed")


if __name__ == "__main__":
    main()

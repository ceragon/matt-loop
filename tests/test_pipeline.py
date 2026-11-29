#!/usr/bin/env python3
"""test_pipeline.py — 管线入口 run(request, deps) 的直接测试（P2，ADR-0020 决定 1/2）。

跑法：python3 tests/test_pipeline.py
缝：pipeline.run(request, deps) 本身——不碰 stdout、webhook，也不读 result/notify 文件；
只看 Outcome（returncode/payload/result_path/notify_path）与台账落盘。既有 main 级
覆盖与 S 快照仍是回归主护栏，本文件只钉管线入口的对外契约：
  1 成功一轮 → Outcome.returncode=0、payload.ok=True、reply 在载荷、两个交付路径指向本轮产物；
  2 受理前早期 error（静态闸 bad_args）→ 两个交付路径均为 None（不建通知记录）；
  3 run 永不外抛 DispatchError，统一转 error Outcome 并写台账 error 终态；
  4 非预期异常（RuntimeError）照旧冒泡，不被宽容成 error Outcome；
  5 open_ledger 预检期 facts 全量补写（ADR-0022 决定 2 改判）：键序稳定、缺键不补造、
    open 后 fact 照旧即时镜像。

ADR-0027 切片②：抽取整线退役，Deps 不再有 extract 注入面；reply 由剥回声核心路径产出。
"""
import dataclasses
import hashlib
import json
import tempfile
from pathlib import Path

import harness  # noqa: F401  （把 loop/scripts 放进 sys.path）
import pipeline
from fake_herdr import FakeHerdr
from helpers import PROMPT, SCREEN, world, result_fields


def make_deps(fake_world, *, env=None):
    clock = harness.VirtualClock()
    return harness.dispatch.Deps(
        hc_json=fake_world.hc_json, app_json=fake_world.app_json,
        monotonic=clock.monotonic, sleep=clock.sleep,
        env=dict(env or {}), locate=lambda name, probe_dirs=None: "/fake/" + name,
        proxy_resolution=lambda url: ({}, "none"))


def make_request(td, rid, *, extra_launch=False):
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    return pipeline.Request(
        target="t99", release_id=rid, prompt_file=str(pf), reset="none",
        target_model=None,
        launch="claude --dangerously-skip-permissions" if extra_launch else None,
        cwd="/proj" if extra_launch else None, display_name=None,
        space="main", rebuild=False, expect_proc=None,
        loop_dir=str(Path(td) / ".loop"),
        timing=pipeline.Timing(
            wall_clock=5.0, check_in=1.0, settle_seconds=0.01, settle_checks=2,
            adopt_timeout=0.05, adopt_poll=0.001))


class BoomWorld:
    """命令层入口抛非预期异常：验证 run 不把它宽容成 error Outcome。"""

    def hc_json(self, hc_bin, args, timeout_s):
        raise RuntimeError("probe boom")

    def app_json(self, app_bin, args, timeout_s):
        raise AssertionError("unreachable")


def main():
    # 1 成功一轮：run 返回 Outcome，交付路径已定但文件不由 run 写
    w = world()
    with tempfile.TemporaryDirectory() as td:
        out = pipeline.run(make_request(td, "pipe-ok-1"), make_deps(w))
        assert out.returncode == 0, out.payload
        # 封闭白名单投影（ADR-0027 决定 5 改判）：干净成功只 ok/reply/release_id。
        assert out.payload["ok"] is True and "phase" not in out.payload, out.payload
        assert out.payload["reply"] == "已完成该功能。", out.payload
        assert set(out.payload) == result_fields(out.payload) == {"ok", "reply", "release_id"}, out.payload
        assert out.payload["release_id"] == "pipe-ok-1", out.payload
        assert "next_skill" not in out.payload, out.payload
        assert "extract_backend" not in out.payload and "run_record" not in out.payload
        assert out.result_path == Path(td) / ".loop/runs/pipe-ok-1.result.json"
        assert out.notify_path == Path(td) / ".loop/runs/pipe-ok-1.notify.json"
        ledger = Path(td) / ".loop/runs/pipe-ok-1.json"
        assert ledger.is_file(), "run 仍写台账"
        led = json.loads(ledger.read_text(encoding="utf-8"))
        assert led["phase"] == "done" and led["run_record"].endswith("pipe-ok-1.turn.md"), led
        assert not out.result_path.exists() and not out.notify_path.exists(), \
            "交付层归 main：run 不写 result/notify"
    print("1 run success: Outcome payload + reply + paths, delivery left to main OK")

    # 2 受理前早期 error：两个交付路径均 None
    with tempfile.TemporaryDirectory() as td:
        req = make_request(td, "pipe-early-1", extra_launch=True)
        req = dataclasses.replace(req, cwd=None)   # --launch 缺 --cwd
        out = pipeline.run(req, make_deps(world()))
        assert out.returncode == 2, out.payload
        assert out.payload["error"]["kind"] == "bad_args", out.payload
        assert out.result_path is None and out.notify_path is None, out
    print("2 early error: both delivery paths None OK")

    # 3 DispatchError 不外抛：转 error Outcome 并写台账 error 终态
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    w.screen("t99", SCREEN)
    w.fail("get", kind="bogus")     # 分流 get 异常（非 not_found）→ 原生 kind 穿透
    with tempfile.TemporaryDirectory() as td:
        out = pipeline.run(make_request(td, "pipe-err-1"), make_deps(w))
        assert out.returncode != 0 and out.payload["ok"] is False, out.payload
        ledger = Path(td) / ".loop/runs/pipe-err-1.json"
        # 分流在台账 open 之前失败 → 预检失败零写入（id 不消耗）
        assert not ledger.exists(), "预检失败零写入"
    print("3 DispatchError -> error Outcome, no exception OK")

    # 4 非预期异常照旧冒泡
    with tempfile.TemporaryDirectory() as td:
        try:
            pipeline.run(make_request(td, "pipe-boom-1"), make_deps(BoomWorld()))
            raise AssertionError("非预期异常须原样冒泡")
        except RuntimeError as e:
            assert str(e) == "probe boom", e
    print("4 unexpected exception bubbles OK")

    # 5 open_ledger 预检期 facts 全量补写（ADR-0022 决定 2 改判，ADR-0027 决定 5 配套）：
    #   open 那一刻已进 ctx 的 facts 全量进首版台账，键序稳定（字典序，与写入次序无关）；
    #   缺的键不补造 null；此后 fact() 照旧即时镜像。
    with tempfile.TemporaryDirectory() as td:
        req = make_request(td, "pipe-backfill-1")
        state = pipeline.RunState(req, make_deps(world()))
        state.task_name = "pipe-backfill"
        # 预检期（台账未开）facts 以非字典序进 ctx；open 前零写入。
        for k, v in (("workspace", "adopted"),
                     ("space_target_warning", {"reason": "landed_elsewhere"}),
                     ("target_address", "t50"), ("pane_adopted", True),
                     ("space_selected", "sp2"), ("space_landed", "sp1"),
                     ("space_restore", "restored")):
            state.fact(k, v)
        assert not state.ledger_path.exists(), "open 前整轮零写入"
        pf = Path(req.prompt_file)
        first = PROMPT.splitlines()[0]
        admitted = pipeline.Admitted(
            text=PROMPT, first_line=first, anchor=first[:24],
            sha=hashlib.sha256(pf.read_bytes()).hexdigest(), prompt_path=pf,
            raw_path=Path(td) / ".loop/runs/pipe-backfill-1.raw.md",
            turn_path=Path(td) / ".loop/runs/pipe-backfill-1.turn.md")
        pipeline.open_ledger(state, admitted)
        led = json.loads(state.ledger_path.read_text(encoding="utf-8"))
        keys = list(led)
        backfilled = ["pane_adopted", "space_landed", "space_restore", "space_selected",
                      "space_target_warning", "target_address", "workspace"]
        assert all(led[k] == state.facts[k] for k in backfilled), led
        pos = [keys.index(k) for k in backfilled]
        assert pos == sorted(pos), "补写键序稳定（字典序），与 facts 写入次序无关"
        assert keys.index("rebuild") < pos[0] and pos[-1] < keys.index("params"), \
            "补写段落在请求回显之后、params 之前"
        assert "adopt_reason" not in led, "缺的键不补造 null"
        # open 后 fact() 照旧即时镜像。
        state.fact("launched", True)
        led2 = json.loads(state.ledger_path.read_text(encoding="utf-8"))
        assert led2["launched"] is True, led2
    print("5 open_ledger backfills precheck facts, stable key order, no null pins OK")

    print("all pipeline tests passed")


if __name__ == "__main__":
    main()

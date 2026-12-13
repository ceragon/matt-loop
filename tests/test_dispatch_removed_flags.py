#!/usr/bin/env python3
"""test_dispatch_removed_flags.py — 已删 flag 的硬切验收（ADR-0029 决定 6）。

S1 删掉的 7 个时间/记录旋钮、S3 删掉的 `--reset`／`--target-model`，以及 S4
删掉的 `--rebuild`／`--expect-proc`：旧 flag 传给新版：argparse 原生 rc 2、
stderr 报 unrecognized argument、零发送、不开台账、不消耗放行 id；不包装成
loop 的 JSON error（stdout 为空）。
"""
import contextlib
import io
import tempfile
from pathlib import Path

import harness  # noqa: F401  （把 skills/loop/scripts 放进 sys.path）
from harness import dispatch
from helpers import argv, world

# 逐个删掉的 flag 及其示例 argv（值形态只用于让 argparse 走到「未知参数」；
# --rebuild 是原先的开关，无值）。
REMOVED = (
    ("--wall-clock", ["--wall-clock", "5"]),
    ("--check-in", ["--check-in", "1"]),
    ("--settle-seconds", ["--settle-seconds", "0.01"]),
    ("--settle-checks", ["--settle-checks", "2"]),
    ("--adopt-timeout", ["--adopt-timeout", "0.05"]),
    ("--adopt-poll", ["--adopt-poll", "0.001"]),
    ("--loop-dir", ["--loop-dir", "example-loop"]),
    # S3：前置命令合并为可重复的 --prestep（不留别名）。
    ("--reset", ["--reset", "clear"]),
    ("--target-model", ["--target-model", "example-model"]),
    # S4：loop 仅在带 --launch 且同名空闲的替换路径 kill（ADR-0031），其余路径永不
    # kill；身份判据不再吃前台进程名。
    ("--rebuild", ["--rebuild"]),
    ("--expect-proc", ["--expect-proc", "claude"]),
)


def main():
    for flag, extra in REMOVED:
        w = world()
        with tempfile.TemporaryDirectory() as td:
            a = argv(td, "removed-" + flag.lstrip("-"), extra=extra)
            # 即使 argparse 误收，也只在假世界里跑，绝不碰真实 hc/herdr。
            deps = dispatch.Deps(
                hc_json=w.hc_json, app_json=w.app_json,
                monotonic=lambda: 0.0, sleep=lambda s: None,
                env={"TMPDIR": str(td)},
                locate=lambda name, probe_dirs=None: "/fake/" + name,
                proxy_resolution=lambda url: {})
            out, err = io.StringIO(), io.StringIO()
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    dispatch.main(a, deps=deps)
                raise AssertionError("旧 flag 须由 argparse 拒绝：%s" % flag)
            except SystemExit as e:
                assert e.code == 2, (flag, e.code)
            # 不包装：stdout 零字节，错误只在 stderr（argparse 原生文本）。
            assert out.getvalue() == "", (flag, out.getvalue())
            assert "unrecognized arguments" in err.getvalue(), (flag, err.getvalue())
            # 零副作用：没有任何 hc/app 调用，台账未开（放行 id 不消耗）。
            assert w.sends == [] and w.hc_calls == [] and w.app_calls == [], flag
            assert not (Path(td) / "loop" / "runs").exists(), flag
        print("removed %s -> argparse rc 2, zero send/ledger OK" % flag)

    print("all removed-flag tests passed")


if __name__ == "__main__":
    main()

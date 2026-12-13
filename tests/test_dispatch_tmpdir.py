#!/usr/bin/env python3
"""本地记录根推导测试（ADR-0029 决定 5，取代旧的 --loop-dir 旋钮测试）。

TMPDIR 非空 → TMPDIR/loop；无 TMPDIR 键或空串 → 回落
tempfile.gettempdir()/loop。不新增 env 名、不新增注入点。
"""
import tempfile
from pathlib import Path

import harness  # noqa: F401  （把 skills/loop/scripts 放进 sys.path）
from harness import dispatch
import pipeline


def main():
    # 1) TMPDIR 非空：以它为根再拼 /loop
    deps = dispatch.Deps(env={"TMPDIR": "/custom/tmp"})
    assert pipeline.local_loop_dir(deps) == Path("/custom/tmp/loop"), \
        pipeline.local_loop_dir(deps)
    print("1 TMPDIR non-empty -> TMPDIR/loop OK")

    # 2) 无 TMPDIR 键 / 空串：回落 tempfile.gettempdir()
    expect = Path(tempfile.gettempdir()) / "loop"
    for env in ({}, {"TMPDIR": ""}):
        got = pipeline.local_loop_dir(dispatch.Deps(env=env))
        assert got == expect, (env, got, expect)
    print("2 missing/empty TMPDIR -> tempfile.gettempdir()/loop OK")

    # 3) 推导与 CWD 无关（纯函数只读注入的 env）
    import os
    cwd = os.getcwd()
    os.chdir(tempfile.gettempdir())
    try:
        got = pipeline.local_loop_dir(dispatch.Deps(env={"TMPDIR": "/custom/tmp"}))
        assert got == Path("/custom/tmp/loop"), got
    finally:
        os.chdir(cwd)
    print("3 derivation independent of CWD OK")

    print("全部通过")


if __name__ == "__main__":
    main()

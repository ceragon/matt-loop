#!/usr/bin/env python3
"""test_dispatch_prompt_text.py — 内联提示词入口 --prompt-text（ADR-0029 S3）。

跑法：python3 tests/test_dispatch_prompt_text.py
覆盖：
  1 内联提示词成功发送；原文逐字落盘到 $TMPDIR/loop/releases/<放行id>.txt，
    台账 prompt_sha256 是对落盘内容算的 sha256，prompt_path 指向该文件。
  2 与 --prompt-file 同传 → bad_args（rc 2、零发送、台账不开、id 不消耗）。
  3 两者都不传 → 保持原缺参错误（argparse 原生 rc 2、stderr、无 JSON、零副作用）。
  4 逐字落盘：首尾空白与换行不改写；sha 对落盘字节。
  5 落盘后照常过受理：多行会话起始 skill 仍拒 split_required（文件已落盘）。
  6 内联文本也参与会话起始 skill 纪律：turn>0 且无重置前置仍 reset_required。
"""
import contextlib
import hashlib
import io
import tempfile
from pathlib import Path

import harness
from harness import dispatch
from helpers import tmp_env, world

TEXT = "确认"


def _argv(rid, *, text=TEXT, extra=(), prompt_file=None):
    a = ["--target", "t99", "--release-id", rid, "--space", "main"]
    if prompt_file is not None:
        a += ["--prompt-file", prompt_file]
    if text is not None:
        a += ["--prompt-text", text]
    return a + list(extra)


def _landed(td, rid):
    return Path(td) / "loop" / "releases" / (rid + ".txt")


def main():
    # 1 成功：内联文本发送＋逐字落盘＋sha 对落盘内容
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv("pt-ok-1"), world=w, env=tmp_env(td))
        assert r.rc == 0 and r.result["ok"], r.result
        assert w.sends == [("t99", TEXT, True)], w.sends
        landed = _landed(td, "pt-ok-1")
        assert landed.is_file(), landed
        assert landed.read_bytes() == TEXT.encode("utf-8"), landed.read_bytes()
        assert r.ledger["prompt_path"] == str(landed), r.ledger
        assert r.ledger["prompt_sha256"] == hashlib.sha256(landed.read_bytes()).hexdigest()
        assert "prompt_text" not in r.result and "prestep" not in r.result
    print("1 inline text sent; verbatim file + sha256 match landed content ok")

    # 2 与 --prompt-file 同传 → bad_args、零发送、不开台账
    w = world()
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "prompt.md"
        pf.write_text(TEXT, encoding="utf-8")
        r = harness.run(_argv("pt-both-1", prompt_file=str(pf)),
                        world=w, env=tmp_env(td))
        assert r.rc == 2 and not r.result["ok"], r.result
        assert r.result["error"]["kind"] == "bad_args", r.result
        assert w.sends == [] and w.hc_calls == [], w.sends
        assert not (Path(td) / "loop" / "runs").exists()
    print("2 --prompt-file + --prompt-text: bad_args, zero send, id unconsumed ok")

    # 3 两者都不传 → 原缺参错误（argparse 原生）
    w = world()
    with tempfile.TemporaryDirectory() as td:
        deps = dispatch.Deps(
            hc_json=w.hc_json, app_json=w.app_json,
            monotonic=lambda: 0.0, sleep=lambda s: None,
            env={"TMPDIR": str(td)},
            locate=lambda name, probe_dirs=None: "/fake/" + name,
            proxy_resolution=lambda url: {})
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                dispatch.main(_argv("pt-none-1", text=None), deps=deps)
            raise AssertionError("两者都不传须由 argparse 拒绝")
        except SystemExit as e:
            assert e.code == 2, e.code
        assert out.getvalue() == "", out.getvalue()
        assert "required" in err.getvalue() and "--prompt-file" in err.getvalue(), err.getvalue()
        assert w.sends == [] and w.hc_calls == [] and w.app_calls == []
        assert not (Path(td) / "loop" / "runs").exists()
    print("3 neither prompt source: original missing-arg error, zero side effects ok")

    # 4 逐字落盘：首尾空白/换行不改写，sha 对落盘字节
    raw = "  确认\n第二行 \n\n"
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv("pt-verbatim-1", text=raw), world=w, env=tmp_env(td))
        assert r.rc == 0 and r.result["ok"], r.result
        landed = _landed(td, "pt-verbatim-1")
        assert landed.read_bytes() == raw.encode("utf-8"), landed.read_bytes()
        assert r.ledger["prompt_sha256"] == hashlib.sha256(raw.encode("utf-8")).hexdigest()
        assert w.sends == [("t99", raw, True)], w.sends
    print("4 verbatim landing: whitespace/newlines preserved, sha over bytes ok")

    # 5 落盘后照常过受理：多行会话起始 skill 拒 split_required；文件已落盘
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv("pt-split-1", text="/wayfinder #7\n请绘图"),
                        world=w, env=tmp_env(td))
        assert r.rc == 2 and r.result["error"]["kind"] == "split_required", r.result
        assert w.sends == [] and r.ledger is None      # 拒发不写台账，id 不消耗
        assert _landed(td, "pt-split-1").is_file(), "内联原文在受理前已落盘"
    print("5 inline text goes through admission: split_required after landing ok")

    # 6 会话起始 skill 纪律对内联文本同样生效
    w = world()
    with tempfile.TemporaryDirectory() as td:
        r = harness.run(_argv("pt-disc-1", text="/wayfinder #7"),
                        world=w, env=tmp_env(td))
        assert r.rc == 2 and r.result["error"]["kind"] == "reset_required", r.result
        assert w.sends == [] and r.ledger is None
    print("6 inline session-start skill obeys reset gate ok")

    print("all prompt-text tests passed")


if __name__ == "__main__":
    main()

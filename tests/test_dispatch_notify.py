#!/usr/bin/env python3
"""test_dispatch_notify.py — 通知投影与 webhook POST 正文测试（单产物，ADR-0029 S2）。

跑法：python3 tests/test_dispatch_notify.py
主测试缝＝唯一 harness.run（CLI 契约，T5c/ADR-0021）：FakeHerdr 假世界摆场景，
env / http_open / proxy_resolution / clock 注入，断言只认 rc、stdout JSON、
result.json 落盘产物与 POST 请求体字节。覆盖：
  1 webhook 关闭：不 POST，只写 result.json，不产 notify.json。
  2 纯成功与折叠命中的成功投影字段集（折叠命中只进台账 turn_fold_hits，
    result/通知仍是两键，不出现 complete/complete_reason；#149）。
  3 reply 逐字来自本轮结果；target/release_id/elapsed_s/complete 不进 POST 正文。
  4 error 投影只 ok:false＋error{kind,message,hints} 三键；部分状态只归台账。
  5 POST 正文由 result 派生（成功去掉 release_id；失败时 webhook_error 不进正文），
    且全程不产 notify.json。
  6 重试复用同一组字节。
  7 代理重试 3 次/退避 2.0、6.0，无直连兜底；正文一致、脱敏。
  8 结果文件写失败：stderr 诊断，stdout 仍交付，退出码与 ok 不变。
  9 非法放行 id 等早期 error 不写结果文件，POST 正文仍是 error 三键投影。
  10 URL/密钥/Authorization/代理地址/敏感异常消息不进通知/结果/stderr。
  11 干净全回声的成功投影只剩 ok＋reply 两键。
  12 回复全文投递：干净／whole_segment／echo_degraded／truncated 四态的条件标记与 reply 逐字。

ADR-0027 决定 4：成功恒带只两键 `ok`＋`reply`；仅异常条件带 `complete:false`＋
`complete_reason`（缺席＝完整且干净）；error 只 `ok:false`＋`error{kind,message,hints}`。
ADR-0029 S2：`notify.json` 整文件退役，POST 正文改由 result 派生；读取契约收成
result.json 单文件。
"""
import json
import shutil
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

import harness
from fake_herdr import FakeHerdr
from helpers import (ERROR_FIELDS, PROMPT, SCREEN, result_fields,
                     RESULT_DELIVERY_FIELDS, tmp_env, loop_root)

# 成功恒带两键（ADR-0027 决定 4）；异常条件另加 complete:false＋complete_reason。
# 测试侧字面钉死，不 import dispatch 常量——契约漂移即红。
ALWAYS = {"ok", "reply"}
ABNORMAL = {"complete", "complete_reason"}

URL = "https://example.invalid/hook"
SECRET = "s3cret-token"
SENTINELS = (URL, "example.invalid", SECRET, "Bearer", "Authorization",
             "reason-with-host-detail", "envproxy.corp", "hunter2", "3128")

CONCLUSION = "已完成该功能。"
CLEAN_SCREEN = "❯ " + PROMPT + "\n" + CONCLUSION
FOLD_SCREEN = CLEAN_SCREEN + "\n… +36 lines"
# 触摸 1000 行回读上限：断轮/剥回声仍成功，但 truncated 保守标记。
TRUNC_SCREEN = CLEAN_SCREEN + "\n" + "\n".join(
    "补足行 %d" % i for i in range(1004))


class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"ok"


class RecordingClock(harness.VirtualClock):
    """自带记录时钟：sleep 序列留痕供退避断言，仍只推进虚拟时间。"""

    def __init__(self):
        super().__init__()
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)
        super().sleep(s)


def _world(screen=None):
    """既有 idle agent t99＋main 空间 pane 已在（领养提前返回）＋稳定屏幕。"""
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    w.screen("t99", screen if screen is not None else SCREEN)
    return w


def assert_clean(*texts):
    for text in texts:
        for bad in SENTINELS:
            assert bad not in text, (bad, text)


def error_projection(res):
    """error 通知的期望形状：只 ok:false＋error{kind,message,hints}（ADR-0027 决定 4）。"""
    e = res["error"]
    return {"ok": False,
            "error": {k: e[k] for k in ERROR_FIELDS if k in e}}


def success_projection(res):
    """成功通知的期望形状：ok＋reply，异常条件加 complete/complete_reason。"""
    out = {"ok": True, "reply": res["reply"]}
    if res.get("complete") is False:
        out["complete"] = False
        out["complete_reason"] = res.get("complete_reason") or []
    return out


def run_round(rid, opener=None, env_on=True, extra_argv=(), w=None,
              proxy_res=None, clock=None, screen=None):
    """经唯一 harness.run 跑一轮完整 dispatch；返回观察项 dict。
    posted 收集每次 POST 的 (请求体字节, proxies)。result_text 为 None 表示文件不存在。"""
    td = tempfile.mkdtemp()
    try:
        pf = Path(td) / "prompt.md"
        pf.write_text(PROMPT, encoding="utf-8")
        ld = loop_root(td)
        argv = ["--target", "t99", "--release-id", rid,
                "--prompt-file", str(pf), "--space", "main", *extra_argv]
        posted = []
        if opener is None:
            def opener(req, timeout, proxies):
                posted.append((req.data, proxies))
                return FakeResp()
        env = tmp_env(td)
        if env_on:
            argv.extend(["--webhook", "env"])
            env.update(LOOP_WEBHOOK_URL=URL, LOOP_WEBHOOK_SECRET=SECRET)
        r = harness.run(
            argv, world=w if w is not None else _world(screen),
            env=env,
            http_open=opener,
            proxy_resolution=proxy_res if proxy_res is not None else (lambda url: {}),
            clock=clock)
        runs = ld / "runs"
        result_text = r.result_path.read_text(encoding="utf-8") if r.result_path.exists() else None
        notify_files = (sorted(p.name for p in runs.glob("*.notify.json"))
                        if runs.exists() else [])
        return {"rc": r.rc, "res": r.result,
                "stdout": r.stdout, "err": r.stderr,
                "result_text": result_text, "notify_files": notify_files,
                "posted": posted, "ld": ld}
    finally:
        shutil.rmtree(td, ignore_errors=True)


def main():
    # 1 webhook 关闭：只写结果，不 POST，不产 notify.json
    o = run_round("nf-off-1", env_on=False)
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    assert o["posted"] == [], o["posted"]
    assert o["notify_files"] == [], o["notify_files"]
    assert o["result_text"] is not None and o["result_text"].strip() == o["stdout"].strip()
    assert "webhook_error" not in o["res"], o["res"]
    print("1 webhook off: result only, no POST, no notify file ok")

    # 2 纯成功与折叠命中：折叠不产 result/通知标记，两态同为两键（#149）
    for tag, screen, want in (
            ("pure", CLEAN_SCREEN, ALWAYS),
            ("fold", FOLD_SCREEN, ALWAYS)):
        o = run_round("nf-11-" + tag, screen=screen)
        assert o["rc"] == 0 and o["res"]["ok"], o["res"]
        body = json.loads(o["posted"][0][0].decode("utf-8"))
        assert set(body) == want, (tag, body)
        assert body["reply"] == o["res"]["reply"], (tag, body)
        assert "complete" not in body and "complete_reason" not in body, (tag, body)
    print("2 pure success and fold hits: two keys, fold only in ledger ok")

    # 3 reply 逐字来自本轮结果；寻址/计时/完整性字段不进 POST 正文
    o = run_round("nf-verbatim-1", screen=CLEAN_SCREEN)
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    res = o["res"]
    assert body == {"ok": True, "reply": CONCLUSION}, body
    for k in ("release_id", "target", "elapsed_s", "complete", "run_record",
              "complete_reason", "next_skill", "rewritten"):
        assert k not in body, (k, body)
    assert "run_record" not in res, "result 封闭白名单，run_record 归台账"
    print("3 reply verbatim; addressing/timing fields not in POST body ok")

    # 4 error 通知只三键，部分状态只归全量结果
    w = _world()
    w.fail("send", "error", kind="status_mismatch", nth=1)   # 第 1 次 send 拒发＝前置
    o = run_round("nf-err-1", w=w, extra_argv=("--prestep", "/clear"))
    assert o["rc"] == 1 and not o["res"]["ok"], o["res"]
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert body == error_projection(o["res"]), (body, o["res"])
    assert set(body) == {"ok", "error"}, body
    assert set(body["error"]) == set(ERROR_FIELDS), body
    assert body["error"]["kind"] == "send_refused" and body["error"]["message"], body
    assert isinstance(body["error"]["hints"], list), body
    for k in ("release_id", "target", "task_name", "prestep", "prestep_sent"):
        assert k not in body, (k, body)
    assert "release_id" in o["res"], o["res"]
    for k in ("target", "task_name", "prestep"):
        assert k not in o["res"], (k, o["res"])
    assert "prestep_sent" not in o["res"]["error"], o["res"]
    assert set(o["res"]["error"]) == set(ERROR_FIELDS), o["res"]
    assert set(o["res"]) - RESULT_DELIVERY_FIELDS == result_fields(o["res"]), o["res"]
    print("4 error notify: ok:false + error{kind,message,hints} only, result closed whitelist ok")

    # 5 POST 正文由 result 派生：失败时 webhook_error 不进正文，也不产 notify.json
    posted5 = []
    def fail_open(req, timeout, proxies):
        posted5.append(req.data)
        raise OSError("connection refused")
    o = run_round("nf-diag-1", opener=fail_open)
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    assert o["res"]["webhook_error"] == "OSError", o["res"]
    assert "webhook" not in o["res"] and "webhook_error_detail" not in o["res"], o["res"]
    assert o["notify_files"] == [], o["notify_files"]
    assert set(json.loads(posted5[0].decode("utf-8"))) == ALWAYS, posted5[0]
    assert len(posted5) == 3, posted5                       # 失败照常重试 3 次
    print("5 POST body derived from result; webhook_error only in result, no notify file ok")

    # 6 重试复用同一组字节（重试 2 次后成功）
    posted6 = []
    def flaky_open(req, timeout, proxies):
        posted6.append(req.data)
        if len(posted6) < 3:
            raise OSError("transient")
        return FakeResp()
    o = run_round("nf-retry-1", opener=flaky_open)
    assert o["rc"] == 0 and "webhook_error" not in o["res"], o["res"]
    assert len(posted6) == 3, posted6
    assert all(b == posted6[0] for b in posted6), "重试须复用同一组字节"
    print("6 POST bytes identical across all retry attempts ok")

    # 7 代理重试：恰好 3 次（无直连兜底）、退避 2.0/6.0、字节一致、脱敏
    posted7 = []
    clock7 = RecordingClock()
    proxy = {"https": "http://envproxy.corp:8080"}
    def proxy_always_fail(req, timeout, proxies):
        posted7.append((req.data, proxies))
        raise urllib.error.URLError("reason-with-host-detail")
    o = run_round("nf-nofallback-1", opener=proxy_always_fail,
                  proxy_res=lambda url: dict(proxy), clock=clock7)
    assert o["res"]["webhook_error"] == "URLError", o["res"]
    assert [p for _, p in posted7] == [proxy, proxy, proxy], posted7
    assert clock7.sleeps[-2:] == [2.0, 6.0], clock7.sleeps   # 末尾两次＝webhook 退避
    assert all(b == posted7[0][0] for b, _ in posted7), "重试复用同一组字节"
    assert_clean(o["stdout"], o["err"], o["result_text"], posted7[0][0].decode("utf-8"))
    print("7 proxy retries: exactly 3 attempts, backoff, byte reuse, redaction ok")

    # 8 结果文件写失败：stderr 诊断，stdout 仍交付，退出码与 ok 不变
    real_write_text = Path.write_text
    def fail_result_write(self, data, *a, **k):
        if self.name.endswith(".result.json"):
            raise OSError("result disk full")
        return real_write_text(self, data, *a, **k)
    with mock.patch.object(Path, "write_text", fail_result_write):
        o = run_round("nf-wfail-1")
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    assert o["result_text"] is None, "结果文件写失败则不存在"
    assert "结果文件写入失败" in o["err"], o["err"]
    assert o["stdout"].strip(), "stdout 仍交付"
    print("8 result write failure: stderr diagnostic, stdout still delivered ok")

    # 9 早期 error（bad_release_id）：不写结果文件，POST 正文仍是 error 三键投影
    posted9 = []
    def ok_open9(req, timeout, proxies):
        posted9.append(req.data)
        return FakeResp()
    o = run_round("_bad-id", opener=ok_open9)
    assert o["rc"] == 1 and not o["res"]["ok"], o["res"]
    assert o["res"]["error"]["kind"] == "bad_release_id", o["res"]
    assert o["result_text"] is None, "早期 error 无可安全落盘的结果文件名"
    assert o["notify_files"] == [], o["notify_files"]
    assert len(posted9) == 1, posted9                       # 仍发 webhook
    body = json.loads(posted9[0].decode("utf-8"))
    assert body == error_projection(o["res"]), (body, o["res"])
    assert set(body) == {"ok", "error"} and "release_id" not in body, body
    print("9 early error (bad_release_id): no result file, error projection posted ok")

    # 10 脱敏：URL/密钥/头/代理/敏感消息不进通知/结果/stderr（失败 webhook 场景）
    posted10 = []
    def leak_open(req, timeout, proxies):
        posted10.append(req.data)
        raise urllib.error.URLError("reason-with-host-detail")
    o = run_round("nf-redact-1", opener=leak_open)
    assert o["res"]["webhook_error"] == "URLError", o["res"]
    assert_clean(o["stdout"], o["err"], o["result_text"],
                 posted10[0].decode("utf-8"))
    print("10 redaction: no URL/secret/header/proxy/sensitive msg in notify/result/stderr ok")

    # 附：webhook 开/关 POST 正文（开时）与成功投影逐字一致
    off = run_round("nf-parity-off", env_on=False)
    on = run_round("nf-parity-on", env_on=True)
    non = json.loads(on["posted"][0][0].decode("utf-8"))
    assert non == success_projection(off["res"]) == {"ok": True, "reply": CONCLUSION}, non
    print("extra: webhook on/off produce identical two-key projection ok")

    # 11 干净全回声：成功投影只剩 ok＋reply 两键
    o = run_round("nf-empty-1", screen=CLEAN_SCREEN)
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert set(body) == ALWAYS, body
    assert "run_record" not in o["res"]
    print("11 clean echo: only ok+reply remain ok")

    # 12 回复全文投递：干净／whole_segment／echo_degraded／truncated 四态
    o = run_round("nf-reply-clean", screen=CLEAN_SCREEN)
    assert o["rc"] == 0 and o["res"]["ok"], o["res"]
    res = o["res"]
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert set(body) == ALWAYS, body
    assert body["reply"] == CONCLUSION == res["reply"], body
    # 干净成功：result 不带 complete/complete_reason（缺席＝完整且干净）。
    assert "complete" not in res and "complete_reason" not in res
    assert "run_record" not in res, "run_record 归台账"
    # whole_segment：锚点完全未命中→整段投递＋标记（绝不交白卷）
    no_echo = "旧轮回复\n" + CONCLUSION
    o = run_round("nf-reply-whole", screen=no_echo)
    res = o["res"]
    assert o["rc"] == 0 and res["ok"], res
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert set(body) == ALWAYS | ABNORMAL, body
    assert body["complete"] is False
    assert body["complete_reason"] == res["complete_reason"] == ["whole_segment"]
    assert body["reply"] == no_echo, "整段投递（回读全文）"
    # echo_degraded：TUI 折叠回声（首行＋…）→不猜，退回首行起整段＋标记
    folded = "❯ " + PROMPT.splitlines()[0] + " … +1 line\n" + CONCLUSION
    o = run_round("nf-reply-degraded", screen=folded)
    res = o["res"]
    assert o["rc"] == 0 and res["ok"], res
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert body["complete"] is False
    assert body["complete_reason"] == res["complete_reason"] == ["echo_degraded"]
    assert body["reply"] == folded, "降级退回含回声行的段全文"
    # truncated：回读触及 1000 行上限→保守标记；reply 照常投递、不阻断
    o = run_round("nf-reply-trunc", screen=TRUNC_SCREEN)
    res = o["res"]
    assert o["rc"] == 0 and res["ok"], res
    body = json.loads(o["posted"][0][0].decode("utf-8"))
    assert body["complete"] is False
    assert body["complete_reason"] == res["complete_reason"] == ["truncated"]
    assert body["reply"].startswith(CONCLUSION), "截断只标记、reply 照常投递"
    print("12 reply projection: clean/whole/degraded/truncated conditional markers ok")

    print("all notify projection tests passed")


if __name__ == "__main__":
    main()

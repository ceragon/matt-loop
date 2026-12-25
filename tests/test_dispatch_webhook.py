#!/usr/bin/env python3
"""test_dispatch_webhook.py — 可选 webhook 完成通知测试（FakeHerdr 假世界，不打真实端点）。

跑法：python3 tests/test_dispatch_webhook.py
缝：唯一 harness.run（CLI 契约，T5c/ADR-0021）；env / http_open /
proxy_resolution / clock 注入，断言只认 rc、stdout JSON、result.json 与 POST 请求
（URL/头/正文/proxies）。覆盖：
  1 默认关：未配 env，不 POST，result 无 webhook 键、无 webhook_error。
  2 配 env＋POST 成功：Authorization: Bearer、无 X-Loop-Secret、POST 正文是结果派生
    的通知投影（成功只 ok＋reply 两键），result 无 webhook/webhook_error（缺席＝正常）。
  3 配 env＋POST 失败（OSError，无代理）：恰好重试 3 次，webhook_error="OSError"
    单字符串，整轮仍 ok；stderr 只打这一个标签。
  4 error 路径也发 webhook：正文只 ok:false＋error{kind,message,hints} 三键。
  5 只配 URL 或只配密钥：省略参数时关闭，显式 env 时预检拒发。
  6 HTTP 401：不重试（1 次），webhook_error="HTTP 401"，密钥/URL 不进 stdout/结果/stderr。
  7 URLError（字符串 reason）：只记类名，不记 str(e)；仍重试 3 次。
  8 早停 error（bad_release_id，未算 task_name）：正文同样只三键投影。
  9 瞬断重试成功（前 2 次 SSLEOFError，第 3 次成功）：退避 (2.0, 6.0)。
  10 HTTP 502 可重试：第 1 次 502、第 2 次成功。
  11 URLError 包 SSLEOFError：webhook_error 收成 "URLError:SSLEOFError" 单字符串。
  12 走代理 3 次全败：恰好 3 次、全部走代理（无直连兜底），失败只记标签。
  13 proxy_bypass 命中 → 直连（http_open 收到空 proxies），真实代理决议。
  14 webhook_open(..., {}) 即使 env 有 HTTPS_PROXY 也传 ProxyHandler({}) 强制真直连。
  15–18 拒绝重定向，隔离子进程环境，不读遗留文件，多调用方交错派发。
  19 固定退避跨越突发断流窗口。
  20 任务期间环境变化，首次交付与重试仍使用原始凭据。

S2（ADR-0029）：直连兜底与 fallback_direct／fallback_error／webhook_error_detail 退场；
失败只留 webhook_error 单字符串。变异验证钉子：`4xx` 不重试（6）、网络错重试 3 次（3/12）、
`proxy_bypass` 命中直连（13）。
"""
import io
import json
import os
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
import urllib.response
from email.message import Message
from pathlib import Path
from unittest import mock

import harness
from harness import dispatch
from helpers import (ERROR_FIELDS, argv, world, notify_fields, result_fields,
                     RESULT_DELIVERY_FIELDS, tmp_env)

URL = "https://example.invalid/hook"
SECRET = "s3cret-token"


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


def _backoff(clock):
    """sleep 序列里的 webhook 退避子序列：滤掉落定静置前缀后与契约值精确对照
    （原直调用例的全序列断言等强保留，CLI 缝下静置 sleep 不属退避契约）。"""
    return [s for s in clock.sleeps if s in (2.0, 6.0)]


def credentials_env(td, url, secret):
    env = tmp_env(td)
    if url is not None:
        env["LOOP_WEBHOOK_URL"] = url
    if secret is not None:
        env["LOOP_WEBHOOK_SECRET"] = secret
    return env


def run_round(rid, opener, *, env=(URL, SECRET), w=None, proxy_res=None,
              clock=None, mode="env", real_proxy=False):
    """注入本轮进程环境。None 表示缺键，mode=None 表示省略 CLI 参数。"""
    with tempfile.TemporaryDirectory() as td:
        extra = [] if mode is None else ["--webhook", mode]
        mapping = credentials_env(td, *env)
        injected = None if real_proxy else (
            proxy_res if proxy_res is not None else (lambda url: {}))
        return harness.run(argv(td, rid, extra), world=w if w is not None else world(),
                           env=mapping, http_open=opener,
                           proxy_resolution=injected, clock=clock)


def main():
    posted = []

    def ok_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        return FakeResp()

    def fail_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        raise OSError("connection refused")

    # 未授权时，即使父进程环境完整也不能通知。
    for mode in (None, "off"):
        proxies = []
        r = run_round("wh-default", ok_urlopen, mode=mode, proxy_res=proxies.append)
        assert r.rc == 0 and not posted and not proxies and "webhook_error" not in r.result

    # 1 默认关：未配 env
    posted.clear()
    r = run_round("wh-off-1", ok_urlopen, env=(None, None), mode=None)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert "webhook" not in res and "webhook_error" not in res, res
    assert posted == [], posted
    print("1 default off: no env -> no POST, no webhook keys ok")

    # 2 配 env＋POST 成功
    posted.clear()
    r = run_round("wh-sent-1", ok_urlopen)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert "webhook" not in res and "webhook_error" not in res, res
    assert len(posted) == 1, posted
    req, timeout, _p = posted[0]
    assert req.full_url == URL and timeout == dispatch.WEBHOOK_TIMEOUT_S
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer " + SECRET, req.headers
    assert req.get_header("X-loop-secret") is None, req.headers  # 旧头不再发送
    body = json.loads(req.data.decode("utf-8"))
    # 成功通知只 ok＋reply 两键（ADR-0027 决定 4）：寻址/过程字段归台账。
    assert body["ok"] is True and "reply" in body, body
    assert "release_id" not in body and "target" not in body, body
    assert res["release_id"] == "wh-sent-1" and "target" not in res, res
    assert r.ledger["target"] == "t99", r.ledger
    assert set(body) == notify_fields(res), body
    assert set(res) - RESULT_DELIVERY_FIELDS == result_fields(res), res
    assert "run_record" not in body, body
    assert "task_name" not in body and "task_name" not in res, body
    assert r.ledger["task_name"] == dispatch.generate_short_task_name("wh-sent-1"), r.ledger
    assert SECRET not in json.dumps(res, ensure_ascii=False)  # 密钥不进 stdout
    print("2 env set + POST ok: slim projection, Authorization Bearer ok")

    # 3 配 env＋POST 失败（OSError，无代理）：恰好重试 3 次，整轮仍 ok，单字符串标签
    posted.clear()
    r = run_round("wh-fail-1", fail_urlopen)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert "webhook" not in res, res
    assert res["webhook_error"] == "OSError", res
    assert isinstance(res["webhook_error"], str), res
    assert len(posted) == 3, posted
    errtext = r.stderr
    assert "OSError" in errtext and SECRET not in errtext and URL not in errtext, errtext
    assert "webhook_error_detail" not in res and "fallback_direct" not in res, res
    print("3 POST fails (direct): exactly 3 attempts, webhook_error=OSError ok")

    # 4 error 路径也发 webhook
    posted.clear()
    w = world()
    w.fail("send", "error", kind="status_mismatch", nth=1)   # 主任务拒发 → error 路径
    r = run_round("wh-err-1", ok_urlopen, w=w)
    res = r.result
    assert r.rc == 1 and not res["ok"], res
    assert "webhook_error" not in res, res
    assert len(posted) == 1
    body = json.loads(posted[0][0].data.decode("utf-8"))
    # error 通知只 ok:false＋error{kind,message,hints}（ADR-0027 决定 4）
    assert set(body) == {"ok", "error"} and body["ok"] is False, body
    assert set(body["error"]) == set(ERROR_FIELDS), body
    assert "release_id" not in body and "target" not in body, body
    assert "task_name" not in body and "prompt_sha256" not in body, body
    assert res["release_id"] == "wh-err-1" and "target" not in res, res
    assert r.ledger["target"] == "t99", r.ledger
    print("4 error path notifies webhook with error three-key projection ok")

    # 5 只配一半：仍不发
    for tag, u, s in (("url", URL, None), ("secret", None, SECRET)):
        posted.clear()
        r = run_round("wh-half-" + tag, ok_urlopen, env=(u, s), mode=None)
        assert r.rc == 0 and "webhook_error" not in r.result and posted == [], (tag, r.result)
    print("5 half-configured (only URL or only secret): still off ok")

    for invalid_mode in ("profile:alpha", "file", "ENV", ""):
        try:
            run_round("wh-invalid-mode", ok_urlopen, mode=invalid_mode)
        except SystemExit as e:
            assert e.code == 2 and not posted
        else:
            raise AssertionError("invalid webhook mode must fail in argparse")

    # 显式 env 必须在管线之前拒绝错误配置，尤其不能触发 --launch 的同名替换。
    for url, secret in (
        (None, None), (URL, None), (None, SECRET), ("", SECRET), (URL, ""),
        ("  ", SECRET), (URL, "   "), (URL, SECRET + "\n"), (URL, "bad\x7fkey"),
        ("\t" + URL, SECRET), (" " + URL, SECRET), (URL + "\r", SECRET),
        ("ftp://example.invalid", SECRET), ("http:///path", SECRET),
        ("http://[bad", SECRET), ("https://example.invalid:bad", SECRET),
        ("http://example.invalid:99999", SECRET), ("http://bad host/", SECRET),
    ):
        with tempfile.TemporaryDirectory() as td:
            w = world()
            probes = []
            args = argv(td, "wh-invalid", ["--webhook", "env", "--launch", "agent",
                                            "--cwd", td, "--display-name", "demo"])
            args[args.index("t99")] = "claude-test"
            mapping = credentials_env(td, url, secret)
            r = harness.run(args, world=w, env=mapping, http_open=ok_urlopen,
                            proxy_resolution=probes.append)
            assert r.rc == 2 and r.result["error"]["kind"] == "bad_args", r.result
            assert r.result["release_id"] == "wh-invalid" and not r.result["ok"]
            assert not w.hc_calls and not w.app_calls and not w.sends
            assert not posted and not probes and not r.ledger_path.exists()
            assert not r.result_path.exists() and "webhook_error" not in r.result
            assert SECRET not in r.stdout + r.stderr and "example.invalid" not in r.stdout + r.stderr
    print("invalid env refuses before herdr, ledger, result file and HTTP")

    # 6 HTTP 401：不重试，记状态码，密钥/URL/头内容不进 stdout/结果/stderr
    def http401_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        raise urllib.error.HTTPError(URL, 401, "Unauthorized", {}, None)

    posted.clear()
    clock6 = RecordingClock()
    r = run_round("wh-401-1", http401_urlopen, clock=clock6)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert res["webhook_error"] == "HTTP 401", res
    assert len(posted) == 1, posted
    assert _backoff(clock6) == [], clock6.sleeps
    dumped = json.dumps(res, ensure_ascii=False)
    assert SECRET not in dumped and URL not in dumped and "Bearer" not in dumped, res
    errtext = r.stderr
    assert "HTTP 401" in errtext, errtext
    assert SECRET not in errtext and URL not in errtext and "Bearer" not in errtext, errtext
    print("6 HTTP 401: no retry (1 attempt), no secret/URL in stdout/result/stderr ok")

    # 7 URLError：只记类名，不记 str(e)（reason 可能带主机信息）；仍重试 3 次
    def urlerror_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        raise urllib.error.URLError("reason-with-host-detail")

    posted.clear()
    r = run_round("wh-urlerr-1", urlerror_urlopen)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert res["webhook_error"] == "URLError", res
    assert len(posted) == 3, posted
    assert "reason-with-host-detail" not in json.dumps(res, ensure_ascii=False)
    assert "reason-with-host-detail" not in r.stderr
    print("7 URLError: webhook_error='URLError', str(e) never logged ok")

    # 8 早停 error（bad_release_id，未算 task_name）：正文只三键投影
    posted.clear()
    r = run_round("_bad-id", ok_urlopen)
    res = r.result
    assert r.rc == 1 and not res["ok"] and res["error"]["kind"] == "bad_release_id", res
    assert len(posted) == 1, posted
    body = json.loads(posted[0][0].data.decode("utf-8"))
    assert set(body) == {"ok", "error"} and body["ok"] is False, body
    assert set(body["error"]) == set(ERROR_FIELDS), body
    assert "release_id" not in body and "target" not in body, body
    assert "task_name" not in body, body
    assert res["release_id"] == "_bad-id" and "target" not in res, res
    print("8 early error (bad_release_id): error projection posted, result keeps release_id ok")

    # 9 瞬断重试成功（前 2 次 SSLEOFError，第 3 次成功），退避 (2.0, 6.0)
    proxy = {"https": "http://envproxy.corp:8080"}
    posted.clear()
    clock9 = RecordingClock()

    def flaky_eof_open(req, timeout, proxies):
        posted.append((req, timeout, proxies))
        if len(posted) < 3:
            raise urllib.error.URLError(ssl.SSLEOFError(8, "EOF"))
        return FakeResp()

    r = run_round("wh-eof-1", flaky_eof_open, proxy_res=lambda url: dict(proxy),
                  clock=clock9)
    res = r.result
    assert "webhook_error" not in res, res
    assert [p[2] for p in posted] == [proxy, proxy, proxy], posted
    assert _backoff(clock9) == [2.0, 6.0], clock9.sleeps
    print("9 transient SSLEOFError recovers on 3rd attempt with backoff (2.0, 6.0) ok")

    # 10 HTTP 502 可重试：第 1 次 502、第 2 次成功
    posted.clear()
    clock10 = RecordingClock()

    def flaky_502_open(req, timeout, proxies):
        posted.append((req, timeout, proxies))
        if len(posted) == 1:
            raise urllib.error.HTTPError(URL, 502, "Bad Gateway", {}, None)
        return FakeResp()

    r = run_round("wh-502-1", flaky_502_open, proxy_res=lambda url: dict(proxy),
                  clock=clock10)
    res = r.result
    assert "webhook_error" not in res, res
    assert len(posted) == 2 and _backoff(clock10) == [2.0], (posted, clock10.sleeps)
    print("10 HTTP 502 retries and succeeds on 2nd attempt ok")

    # 11 URLError 包 SSLEOFError：webhook_error 收成单字符串 "URLError:SSLEOFError"
    def ssl_eof_open(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        raise urllib.error.URLError(ssl.SSLEOFError(8, "EOF"))

    posted.clear()
    r = run_round("wh-label-1", ssl_eof_open)
    res = r.result
    assert res["webhook_error"] == "URLError:SSLEOFError", res
    assert len(posted) == 3, posted
    print("11 URLError(SSLEOFError) -> single string 'URLError:SSLEOFError' ok")

    # 12 走代理 3 次全败：恰好 3 次、全部走代理（无直连兜底）
    posted.clear()
    clock12 = RecordingClock()
    proxy_res12 = lambda url: dict(proxy)

    def proxy_always_fail(req, timeout, proxies):
        posted.append((req, timeout, proxies))
        raise urllib.error.URLError(ssl.SSLEOFError(8, "EOF"))

    r = run_round("wh-nofallback-1", proxy_always_fail, proxy_res=proxy_res12,
                  clock=clock12)
    res = r.result
    assert res["webhook_error"] == "URLError:SSLEOFError", res
    assert [p[2] for p in posted] == [proxy, proxy, proxy], posted
    assert _backoff(clock12) == [2.0, 6.0], clock12.sleeps
    print("12 proxy 3 failures: exactly 3 attempts, no direct fallback ok")

    # 13 proxy_bypass 命中 → 直连：真实代理决议 + 作用域替换宿主探测
    seen = []
    def ok_direct(req, timeout, proxies):
        seen.append(proxies)
        return FakeResp()

    with mock.patch.object(urllib.request, "getproxies_environment", lambda: {}), \
         mock.patch.object(urllib.request, "getproxies_macosx_sysconf",
                           lambda: {"https": "http://sysproxy.corp:3128"}, create=True), \
         mock.patch.object(urllib.request, "proxy_bypass",
                           lambda host: True, create=True):
        r = run_round("wh-bypass-1", ok_direct, real_proxy=True)
    res = r.result
    assert r.rc == 0 and res["ok"] and "webhook_error" not in res, res
    assert seen == [{}], seen
    print("13 proxy_bypass hit -> direct (empty proxies) ok")

    # 14 webhook_open(..., {}) 传空 proxies 时构造 ProxyHandler({}) 强制直连（不回退读环境）
    #   （单元探针：测真实 webhook_open 适配器本身；对宿主模块作用域替换，退出恢复）
    built = []

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeResp()

    def capture_build(*handlers):
        built.append(handlers)
        return FakeOpener()

    with mock.patch.object(urllib.request, "build_opener", capture_build):
        req = urllib.request.Request(URL, data=b"{}", method="POST")
        dispatch.webhook_open(req, 5.0, {})
        assert len(built) == 1
        assert isinstance(built[0][0], urllib.request.ProxyHandler)
        assert built[0][0].proxies == {}, built[0][0].proxies
    print("14 webhook_open(..., {}) builds ProxyHandler({}) forcing direct ok")

    # 15 只替换 HTTPS 传输，保留 urllib 的真实重定向处理与错误映射。
    destination = "https://other.invalid/private-location"
    for code in (301, 302, 303, 307, 308, 399):
        requests = []

        def transport(handler, req):
            requests.append(req.full_url)
            headers = Message()
            headers["Location"] = destination
            response = urllib.response.addinfourl(io.BytesIO(), headers, req.full_url,
                                                  code if len(requests) == 1 else 200)
            response.msg = "redirect"
            return response

        clock = RecordingClock()
        with mock.patch.object(urllib.request.HTTPSHandler, "https_open", transport):
            r = run_round("wh-redirect", dispatch.webhook_open, clock=clock)
        assert requests == [URL] and not _backoff(clock), (code, requests)
        assert r.rc == 0 and r.result["webhook_error"] == f"HTTP {code}", r.result
        for private in (URL, SECRET, destination):
            assert private not in r.stdout + r.stderr + json.dumps(r.ledger)
    print("15 redirects never followed or retried, status only")

    # 16 默认命令出口只移除 webhook 两键，父进程环境保持原样。
    parent = {"PATH": "/fake", "LOOP_WEBHOOK_URL": URL, "LOOP_WEBHOOK_SECRET": SECRET}
    with mock.patch.object(os, "environ", parent), mock.patch.object(subprocess, "run") as run:
        dispatch.run_cmd(["probe"], 1)
        assert run.call_args.kwargs.get("env") == {"PATH": "/fake"}
        assert parent["LOOP_WEBHOOK_URL"] == URL and parent["LOOP_WEBHOOK_SECRET"] == SECRET
    print("16 child processes do not inherit webhook credentials")

    # 17 拦截 pathlib 对历史文件的读取尝试。
    original_open = io.open

    def guard_open(path, *args, **kwargs):
        if str(path).endswith("webhook.env"):
            raise AssertionError("attempted to access legacy credentials")
        return original_open(path, *args, **kwargs)

    posted.clear()
    with mock.patch.object(io, "open", guard_open):
        for mode in (None, "off", "env"):
            r = run_round("wh-legacy", ok_urlopen, mode=mode, env=(None, None))
            assert r.rc == (2 if mode == "env" else 0) and not posted
    print("17 legacy file never read")

    # 18 同一进程交错跑 A、B 和关闭型 C。A 在工具定位时让出执行权。
    other_url = "http://example.invalid:8080/other"
    other_secret = " other-token "
    nested = []

    def locate(name, probe_dirs=None):
        if not nested:
            nested.append(run_round("wh-b", ok_urlopen, env=(other_url, other_secret)))
            nested.append(run_round("wh-c", ok_urlopen, mode="off"))
        return harness.default_locate(name)

    with tempfile.TemporaryDirectory() as td:
        args = argv(td, "wh-a", ["--webhook", "env"])
        w = world()
        refused = harness.run(args, world=w, env=tmp_env(td), http_open=ok_urlopen)
        assert refused.rc == 2 and not refused.ledger_path.exists()
        r = harness.run(args, world=w, env=credentials_env(td, URL, SECRET), locate=locate,
                        http_open=ok_urlopen, proxy_resolution=lambda url: {})
        assert r.rc == 0 and r.ledger and len(nested) == 2
        assert all(n.rc == 0 for n in nested)
        assert [(req.full_url, req.get_header("Authorization")) for req, _, _ in posted] == [
            (other_url, "Bearer " + other_secret), (URL, "Bearer " + SECRET)]
        for result in [r, *nested]:
            logs = result.stdout + result.stderr + json.dumps(result.ledger)
            assert all(value not in logs for value in (URL, SECRET, other_url, other_secret))
    print("18 isolated callers, HTTP and HTTPS, no trim, same-id retry after bad_args")

    # 19 突发断流窗口（2026-12-01 事故：Mini 经 Clash 出网，TLS 握手成片 SSLEOFError，
    # 15:07／15:47 两轮 3 次尝试跨度仅 ~2s 全落在窗口内）：退避总跨度须越过 ~5s 窗口，
    # 第 3 次（窗口外）成功；仍恰好 3 次、全程走代理。窗口按虚拟时钟计，不真睡。
    posted.clear()
    clock19 = RecordingClock()
    window = {}

    def burst_eof_open(req, timeout, proxies):
        posted.append((req, timeout, proxies))
        window.setdefault("end", clock19.t + 5.0)   # 首发起 5s 内握手一律断
        if clock19.t < window["end"]:
            raise urllib.error.URLError(ssl.SSLEOFError(8, "EOF"))
        return FakeResp()

    r = run_round("wh-burst-1", burst_eof_open, proxy_res=lambda url: dict(proxy),
                  clock=clock19)
    res = r.result
    assert "webhook_error" not in res, (res, clock19.sleeps)
    assert len(posted) == 3 and [p[2] for p in posted] == [proxy] * 3, posted
    assert _backoff(clock19) == [2.0, 6.0], clock19.sleeps
    print("19 5s handshake-EOF burst: backoff span outlasts window, recovers on 3rd attempt ok")

    # 20 在管线开始后和第一次 POST 后各轮换一次，两次请求都须使用预检时的值。
    with tempfile.TemporaryDirectory() as td:
        env = credentials_env(td, URL, SECRET)
        attempts = []

        def rotate_on_locate(name, probe_dirs=None):
            env.update(LOOP_WEBHOOK_URL=other_url, LOOP_WEBHOOK_SECRET=other_secret)
            return harness.default_locate(name, probe_dirs)

        def retry_open(req, timeout, proxies):
            attempts.append((req.full_url, req.get_header("Authorization")))
            if len(attempts) == 1:
                assert env["LOOP_WEBHOOK_URL"] == other_url
                del env["LOOP_WEBHOOK_URL"], env["LOOP_WEBHOOK_SECRET"]
                raise OSError("retry")
            return FakeResp()

        r = harness.run(argv(td, "wh-rotate", ["--webhook", "env"]), world=world(),
                        env=env, locate=rotate_on_locate, http_open=retry_open,
                        proxy_resolution=lambda url: {})
        assert r.rc == 0 and "webhook_error" not in r.result
        assert attempts == [(URL, "Bearer " + SECRET)] * 2
    print("20 credentials captured before pipeline and reused for retries")

    print("all webhook tests passed")


if __name__ == "__main__":
    main()

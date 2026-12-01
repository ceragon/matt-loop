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
  5 只配 URL 或只配密钥：仍不发。
  6 HTTP 401：不重试（1 次），webhook_error="HTTP 401"，密钥/URL 不进 stdout/结果/stderr。
  7 URLError（字符串 reason）：只记类名，不记 str(e)；仍重试 3 次。
  8 早停 error（bad_release_id，未算 task_name）：正文同样只三键投影。
  9 瞬断重试成功（前 2 次 SSLEOFError，第 3 次成功）：退避 (2.0, 6.0)。
  10 HTTP 502 可重试：第 1 次 502、第 2 次成功。
  11 URLError 包 SSLEOFError：webhook_error 收成 "URLError:SSLEOFError" 单字符串。
  12 走代理 3 次全败：恰好 3 次、全部走代理（无直连兜底），失败只记标签。
  13 proxy_bypass 命中 → 直连（http_open 收到空 proxies），真实代理决议。
  14 webhook_open(..., {}) 即使 env 有 HTTPS_PROXY 也传 ProxyHandler({}) 强制真直连。

文件回退（#171，ADR-0030）：
  15 env 缺失、`scripts/` 同级 webhook.env 两键齐全 → 用文件整组发；密钥/URL 不泄。
  16 文件格式：裸 KEY=VALUE、export 前缀、成对单/双引号、注释/空行/杂行/多余键。
  17 整组回退、不混搭：文件缺失/缺键/无法解析 → 静默 off；env 只一键而文件两键 →
     整组取文件；URL 来自 env、secret 来自文件的混搭永不发生。
  18 env 两键齐全时文件内容（哪怕合法）不被使用，行为与现状一致。
  19 文件来源的发送失败只留脱敏标签，secret/URL 不进 stdout/stderr/台账/result。
  20 解析只取两键、不写 os.environ；解析失败路径 secret/URL 不进 stdout/stderr/台账/
     result；默认路径由 `__file__` 推导，与 cwd 无关。
  21 端到端 cwd 无关：env 缺失、文件两键，换另一个 cwd 跑同一轮，result 与 POST 同原 cwd。

S2（ADR-0029）：直连兜底与 fallback_direct／fallback_error／webhook_error_detail 退场；
失败只留 webhook_error 单字符串。变异验证钉子：`4xx` 不重试（6）、网络错重试 3 次（3/12）、
`proxy_bypass` 命中直连（13）。
"""
import json
import os
import ssl
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import harness
from harness import dispatch
from helpers import (ERROR_FIELDS, PROMPT, world, notify_fields, result_fields,
                     RESULT_DELIVERY_FIELDS, tmp_env)

URL = "https://example.invalid/hook"
SECRET = "s3cret-token"
# 文件回退用例的独立值：与 env 值不同，才能证明整组取自哪一边、没有混搭。
FILE_URL = "https://example.invalid/file-hook"
FILE_SECRET = "file-s3cret-token"
# 两键齐全的合法文件正文（裸 KEY=VALUE），供多数回退用例复用。
FILE_BOTH = "LOOP_WEBHOOK_URL=%s\nLOOP_WEBHOOK_SECRET=%s\n" % (FILE_URL, FILE_SECRET)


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


def run_round(rid, opener, *, env=(URL, SECRET), w=None, proxy_res=None,
              clock=None, extra_argv=(), real_proxy=False, webhook_file=None):
    """经唯一 harness.run 跑一轮完整 dispatch；env=(url, secret)，None 成员＝该键不存在。
    webhook_file=str 或 bytes：写进隔离 TMPDIR 的 webhook.env（scripts 同级的测试替身）；
    None＝不创建文件（文件缺失路径）。real_proxy=True 时不注入 proxy_resolution，走真实
    代理决议（13 的被测对象）。返回 harness 观察对象（rc/result/stderr/产物路径）。"""
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "prompt.md"
        pf.write_text(PROMPT, encoding="utf-8")
        env_path = Path(td) / "webhook.env"
        if isinstance(webhook_file, bytes):
            env_path.write_bytes(webhook_file)
        elif webhook_file is not None:
            env_path.write_text(webhook_file, encoding="utf-8")
        argv = ["--target", "t99", "--release-id", rid,
                "--prompt-file", str(pf), "--space", "main", *extra_argv]
        injected = None if real_proxy else (
            proxy_res if proxy_res is not None else (lambda url: {}))
        return harness.run(
            argv, world=w if w is not None else world(),
            env=tmp_env(td, LOOP_WEBHOOK_URL=env[0], LOOP_WEBHOOK_SECRET=env[1]),
            http_open=opener,
            proxy_resolution=injected,
            clock=clock,
            webhook_env_path=env_path)


def main():
    posted = []

    def ok_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        return FakeResp()

    def fail_urlopen(req, timeout=None, proxies=None):
        posted.append((req, timeout, proxies))
        raise OSError("connection refused")

    # 1 默认关：未配 env
    posted.clear()
    r = run_round("wh-off-1", ok_urlopen, env=(None, None))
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
        r = run_round("wh-half-" + tag, ok_urlopen, env=(u, s))
        assert r.rc == 0 and "webhook_error" not in r.result and posted == [], (tag, r.result)
    print("5 half-configured (only URL or only secret): still off ok")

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
        assert len(built) == 1 and len(built[0]) == 1
        assert isinstance(built[0][0], urllib.request.ProxyHandler)
        assert built[0][0].proxies == {}, built[0][0].proxies
    print("14 webhook_open(..., {}) builds ProxyHandler({}) forcing direct ok")

    # 15 env 缺失、`scripts/` 同级 webhook.env 两键齐全 → 整组取文件发；密钥/URL 不泄
    posted.clear()
    r = run_round("wh-file-1", ok_urlopen, env=(None, None), webhook_file=FILE_BOTH)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert "webhook" not in res and "webhook_error" not in res, res
    assert len(posted) == 1, posted
    req, timeout, _p = posted[0]
    assert req.full_url == FILE_URL and timeout == dispatch.WEBHOOK_TIMEOUT_S
    assert req.get_header("Authorization") == "Bearer " + FILE_SECRET, req.headers
    leaks = "\n".join((r.stdout, r.stderr, json.dumps(r.ledger, ensure_ascii=False)))
    assert FILE_SECRET not in leaks and FILE_URL not in leaks, leaks
    assert set(res) - RESULT_DELIVERY_FIELDS == result_fields(res), res
    print("15 file fallback (no env): file group sends, secret/URL never leak ok")

    # 16 文件格式：裸 KEY=VALUE、export 前缀、成对单/双引号、注释/空行/杂行/多余键
    format_cases = (
        ("bare", "LOOP_WEBHOOK_URL=%s\nLOOP_WEBHOOK_SECRET=%s\n"
         % (FILE_URL, FILE_SECRET)),
        ("export", "export LOOP_WEBHOOK_URL=%s\nexport LOOP_WEBHOOK_SECRET=%s\n"
         % (FILE_URL, FILE_SECRET)),
        ("double", 'LOOP_WEBHOOK_URL="%s"\nLOOP_WEBHOOK_SECRET="%s"\n'
         % (FILE_URL, FILE_SECRET)),
        ("single", "LOOP_WEBHOOK_URL='%s'\nLOOP_WEBHOOK_SECRET='%s'\n"
         % (FILE_URL, FILE_SECRET)),
        ("noise", "# comment line\n\n   \nnot a key value line\nOTHER_KEY=ignored\n"
         "LOOP_WEBHOOK_URL=%s\nLOOP_WEBHOOK_SECRET=%s\nEXTRA=ignored\n"
         % (FILE_URL, FILE_SECRET)),
    )
    for label, text in format_cases:
        posted.clear()
        r = run_round("wh-file-fmt-" + label, ok_urlopen, env=(None, None),
                      webhook_file=text)
        assert r.rc == 0 and r.result["ok"], (label, r.result)
        assert len(posted) == 1, (label, posted)
        assert posted[0][0].full_url == FILE_URL, (label, posted[0][0].full_url)
        assert posted[0][0].get_header("Authorization") == "Bearer " + FILE_SECRET, label
        assert FILE_SECRET not in r.stdout + r.stderr, label
    print("16 file formats (bare/export/quotes/comments/blank/junk/extra) ok")

    # 17 整组回退、不混搭
    # 17a 文件缺失 → 静默 off，退出码与 result 与未配置一致
    posted.clear()
    r = run_round("wh-file-missing", ok_urlopen, env=(None, None))
    res = r.result
    assert r.rc == 0 and res["ok"] and posted == [], res
    assert "webhook" not in res and "webhook_error" not in res, res
    assert set(res) - RESULT_DELIVERY_FIELDS == result_fields(res), res
    # 17b 文件缺任一键 → off
    for label, text in (
        ("url-only", "LOOP_WEBHOOK_URL=%s\n" % FILE_URL),
        ("secret-only", "LOOP_WEBHOOK_SECRET=%s\n" % FILE_SECRET),
    ):
        posted.clear()
        r = run_round("wh-file-half-" + label, ok_urlopen, env=(None, None),
                      webhook_file=text)
        assert r.rc == 0 and r.result["ok"] and posted == [], (label, r.result)
        assert "webhook_error" not in r.result, (label, r.result)
    # 17c env 只一键而文件两键 → 整组取文件（不混搭）
    for label, half in (("url", (URL, None)), ("secret", (None, SECRET))):
        posted.clear()
        r = run_round("wh-file-env-half-" + label, ok_urlopen, env=half,
                      webhook_file=FILE_BOTH)
        assert len(posted) == 1, (label, posted)
        assert posted[0][0].full_url == FILE_URL, (label, posted[0][0].full_url)
        assert posted[0][0].get_header("Authorization") == "Bearer " + FILE_SECRET, label
    # 17d env 一键 + 文件缺另一键 → 不成组，off
    posted.clear()
    r = run_round("wh-file-mix-off", ok_urlopen, env=(URL, None),
                  webhook_file="LOOP_WEBHOOK_SECRET=%s\n" % FILE_SECRET)
    assert r.rc == 0 and r.result["ok"] and posted == [], r.result
    print("17 group fallback: missing/half file off; env half -> file whole; no mixing ok")

    # 18 env 两键齐全时文件内容（合法）不被使用，行为与现状一致
    posted.clear()
    r = run_round("wh-env-priority", ok_urlopen, env=(URL, SECRET),
                  webhook_file=FILE_BOTH)
    assert len(posted) == 1, posted
    assert posted[0][0].full_url == URL, posted[0][0].full_url
    assert posted[0][0].get_header("Authorization") == "Bearer " + SECRET
    assert FILE_SECRET not in r.stdout + r.stderr and FILE_URL not in r.stdout + r.stderr
    print("18 env both keys wins over file (file ignored) ok")

    # 19 文件来源的发送失败只留脱敏标签，secret/URL 不进 stdout/stderr/台账/result
    posted.clear()
    r = run_round("wh-file-fail", fail_urlopen, env=(None, None), webhook_file=FILE_BOTH)
    res = r.result
    assert r.rc == 0 and res["ok"], res
    assert res["webhook_error"] == "OSError", res
    assert len(posted) == 3, posted
    leaks = "\n".join((r.stdout, r.stderr, json.dumps(r.ledger, ensure_ascii=False)))
    assert FILE_SECRET not in leaks and FILE_URL not in leaks, leaks
    print("19 file-sourced send failure: redacted single tag, no secret/URL leak ok")

    # 20 解析只取两键、不写 os.environ；无法解码的文件静默 off；默认路径与 cwd 无关
    posted.clear()
    r = run_round("wh-file-invalid", ok_urlopen, env=(None, None),
                  webhook_file=("LOOP_WEBHOOK_SECRET=" + FILE_SECRET).encode()
                  + b"\xff\xfe\n")
    assert r.rc == 0 and r.result["ok"] and posted == [], r.result
    leaks = "\n".join((r.stdout, r.stderr,
                       json.dumps(r.result, ensure_ascii=False),
                       json.dumps(r.ledger, ensure_ascii=False)))
    assert FILE_SECRET not in leaks and FILE_URL not in leaks, leaks

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "webhook.env"
        p.write_text(
            'export LOOP_WEBHOOK_URL="%s"\n'
            "LOOP_WEBHOOK_SECRET='%s'\n"
            "OTHER=x\n# LOOP_WEBHOOK_URL=ignored\n" % (FILE_URL, FILE_SECRET),
            encoding="utf-8")
        before = (os.environ.get("LOOP_WEBHOOK_URL"),
                  os.environ.get("LOOP_WEBHOOK_SECRET"))
        values = dispatch.parse_webhook_env_file(p)
        after = (os.environ.get("LOOP_WEBHOOK_URL"),
                 os.environ.get("LOOP_WEBHOOK_SECRET"))
        assert values == {"LOOP_WEBHOOK_URL": FILE_URL,
                          "LOOP_WEBHOOK_SECRET": FILE_SECRET}, values
        assert before == after, (before, after)

        expected = Path(dispatch.__file__).resolve().parent.parent / "webhook.env"
        assert dispatch.default_webhook_env_path() == expected
        orig = os.getcwd()
        os.chdir(td)
        try:
            assert dispatch.default_webhook_env_path() == expected
        finally:
            os.chdir(orig)
    print("20 parse only two keys, no os.environ writes; default path cwd-independent ok")

    # 21 验收 #2 端到端：env 缺失、文件两键齐全；换一个 cwd 跑同一轮，结果与原 cwd 一致。
    #   文件位置经 Deps 注入为绝对路径，chdir 验证整条解析/发送链不依赖 cwd；harness 隔离
    #   本地记录根、凭据文件与 http_open，不碰真实文件系统与真实 webhook。
    posted.clear()
    base = run_round("wh-cwd-1", ok_urlopen, env=(None, None), webhook_file=FILE_BOTH)
    base_posts = list(posted)
    assert base.rc == 0 and base.result["ok"], base.result
    assert len(base_posts) == 1, base_posts

    orig = os.getcwd()
    with tempfile.TemporaryDirectory() as other_cwd:
        os.chdir(other_cwd)
        try:
            posted.clear()
            moved = run_round("wh-cwd-1", ok_urlopen, env=(None, None),
                              webhook_file=FILE_BOTH)
            moved_posts = list(posted)
        finally:
            os.chdir(orig)
    assert moved.rc == 0 and moved.result["ok"], moved.result
    assert moved.result == base.result, (base.result, moved.result)
    assert len(moved_posts) == 1, moved_posts
    for req, _timeout, _p in (base_posts[0], moved_posts[0]):
        assert req.full_url == FILE_URL, req.full_url
        assert req.get_header("Authorization") == "Bearer " + FILE_SECRET, req.headers
    print("21 end-to-end cwd independence: same result and POST from another cwd ok")

    # 22 突发断流窗口（2026-12-01 事故：Mini 经 Clash 出网，TLS 握手成片 SSLEOFError，
    # 15:07／15:47 两轮 3 次尝试跨度仅 ~2s 全落在窗口内）：退避总跨度须越过 ~5s 窗口，
    # 第 3 次（窗口外）成功；仍恰好 3 次、全程走代理。窗口按虚拟时钟计，不真睡。
    posted.clear()
    clock22 = RecordingClock()
    window = {}

    def burst_eof_open(req, timeout, proxies):
        posted.append((req, timeout, proxies))
        window.setdefault("end", clock22.t + 5.0)   # 首发起 5s 内握手一律断
        if clock22.t < window["end"]:
            raise urllib.error.URLError(ssl.SSLEOFError(8, "EOF"))
        return FakeResp()

    r = run_round("wh-burst-1", burst_eof_open, proxy_res=lambda url: dict(proxy),
                  clock=clock22)
    res = r.result
    assert "webhook_error" not in res, (res, clock22.sleeps)
    assert len(posted) == 3 and [p[2] for p in posted] == [proxy] * 3, posted
    assert _backoff(clock22) == [2.0, 6.0], clock22.sleeps
    print("22 5s handshake-EOF burst: backoff span outlasts window, recovers on 3rd attempt ok")

    print("all webhook tests passed")


if __name__ == "__main__":
    main()

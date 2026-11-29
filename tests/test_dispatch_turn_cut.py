#!/usr/bin/env python3
"""test_dispatch_turn_cut.py — 回读断轮、折叠判据、剥回声与回复全文投递（ADR-0013/0019/0027）。

跑法：python3 tests/test_dispatch_turn_cut.py
主测试缝＝唯一 harness.run（CLI 契约，T5d/ADR-0021）：FakeHerdr 假世界摆屏幕，
断言只认 rc、stdout JSON、台账、落盘产物（raw/turn/notify）与假世界日志
（hc_calls 核对 --lines 1000）。ADR-0027 切片②：抽取整线退役，剥回声从 caller 档
转正为唯一投递路径——reply＝断轮段剥掉回声后的逐字原文，异常经 complete_reason
（echo_degraded/whole_segment/truncated）判别；折叠判据命中只进台账
turn_fold_hits，不进 result/通知（#149）。

覆盖：
  1 断轮：❯ 回声优先／回复引用锚点不误切／无 ❯ 退化锚点最后出现行／无锚点整段。
  2 作用域：折叠只对本轮段；命中只写台账 turn_fold_hits，不进 result（#149）。
  3 三产物与结果：raw/turn 两件落盘、台账 run_record 指 .turn.md、.md 不再写；台账
    echo_found/切点/段字符数；reply 逐字为该轮正文。
  4 折叠判据（ADR-0019）：实证形态两分支、U+2026 码位、回声排除、命中只进台账（#149）。
  5 回声剥离（ADR-0027）：归一前缀匹配、软换行续行、降级不猜、main 级干净/降级。
  6 截断（ADR-0027 决定 3）：回读触及 1000 行上限→complete:false＋truncated；
    999 行不标（保守标记、不误伤）。
  7 agy 回声标记「>」（ADR-0027 决定 2 注记，mini 实测）：干净剥离、claude ❯ 不
    回归、echo_degraded 触发条件对 > 形态仍成立；main 级通知不带回声。
 15 原文对齐纯函数（ADR-0028 决定 2）：行粒度消耗、字符类硬闸、32 归一字符上限、
    对齐起点含首字母前位置、数字/标点开头提示词。
 16 8 种回声形态语料（ADR-0028 决定 7）：❯／>／›／▌／行号／时间戳／软换行／中英
    混排一律干净剥离（warning=None）。
 17 负样本与闸边界（ADR-0028 决定 3/4）：字母引导复述、行粒度残余、部分消耗、
    32/33 边界、行尾装饰降级、裸复述/纯装饰引导静默残余各钉行为。
 18 断轮两层（ADR-0028 决定 1）与台账两新键：aligned/anchor_fallback/whole、
    实际跳过的行首装饰原文；result/通知零新键。

T5d（ADR-0021，#99）：完整轮用例迁 FakeHerdr＋harness.run；fold_hits 纯函数直调
保留原位。R（#104）：共享常量与 world 构造器迁 helpers 单一出处。
"""
import json
import tempfile
from pathlib import Path

import harness
from harness import dispatch
from helpers import PROMPT, ANCHOR, world, notify_fields

OLD = "旧轮回复第一行\n旧轮回复第二行"
ECHO = "❯ " + PROMPT
NEW = "本轮回复第一行\n本轮回复第二行"


def run_round(screen, rid, prompt=PROMPT):
    """经唯一 harness.run 跑一轮完整 dispatch；返回 (rc, result, ledger, files, world)。
    files 按后缀收 .raw.md/.turn.md/.notify.json；.md 不再写（ADR-0027）。"""
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "prompt.md"
        pf.write_text(prompt, encoding="utf-8")
        ld = Path(td) / ".loop"
        argv = ["--target", "t99", "--release-id", rid,
                "--prompt-file", str(pf), "--loop-dir", str(ld),
                "--space", "main",
                "--wall-clock", "5", "--check-in", "1",
                "--settle-seconds", "0.01", "--settle-checks", "2"]
        w = world(screen)
        r = harness.run(argv, world=w)
        files = {}
        for suffix in (".raw.md", ".turn.md", ".notify.json", ".md"):
            p = ld / "runs" / (rid + suffix)
            if p.exists():
                files[suffix] = p.read_text(encoding="utf-8")
        return r.rc, r.result, r.ledger, files, w


def slice1_echo_cut():
    """多轮历史带 ❯ 回声：只保留本轮（含回声行），reply 为剥回声后正文，三产物如实。"""
    screen = OLD + "\n" + ECHO + "\n" + NEW
    turn = ECHO + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-echo-1")
    assert rc == 0 and res["ok"], res
    assert files[".raw.md"] == screen, "回读全文须逐字含旧轮"
    assert files[".turn.md"] == turn, "本轮原料须逐字只含断轮段（含回声行）"
    assert ".md" not in files, "<id>.md 不再写（ADR-0027）"
    assert res["reply"] == NEW, res["reply"]
    assert led["raw_record"].endswith("tc-echo-1.raw.md"), led
    assert led["turn_record"].endswith("tc-echo-1.turn.md"), led
    assert led["run_record"].endswith("tc-echo-1.turn.md"), "run_record 指本轮原料（归台账）"
    assert "raw_record" not in res and "turn_record" not in res and "run_record" not in res, res
    assert "anchor_found" not in res and "extract_backend" not in res, res
    assert "rewritten" not in res and "needs_user" not in res, res
    # 干净成功：result 不带 complete/complete_reason（缺席＝干净），台账仍记。
    assert "complete" not in res and "complete_reason" not in res, res
    assert led["complete"] is True and led["complete_reason"] == [], led
    assert led["turn_fold_hits"] == [], "干净轮台账折叠命中为空列表（#149）"
    assert led["echo_found"] is True and led["anchor_found"] is True, led
    assert led["turn_cut_line"] == 3, led
    assert led["turn_chars"] == len(turn), led
    assert led["chars"] == len(screen), led
    reads = [a for a in w.hc_calls if a[0] == "read"]
    assert reads, "须有 read 调用"
    for a in reads:
        assert a[a.index("--lines") + 1] == "1000", a
    print("1 echo cut: turn-only segment, reply stripped, no .md, --lines 1000 ok")


def slice2_echo_priority():
    """回复正文引用锚点但无 ❯ 前缀：仍从真正的回声行切，不误切回复开头。"""
    quote = "回复引用：" + ANCHOR
    screen = ECHO + "\n" + quote + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-echo-prio")
    assert rc == 0 and res["ok"], res
    assert files[".turn.md"] == screen, "回声行在首行时本轮段＝全文（含引用行）"
    assert led["turn_cut_line"] == 1 and led["echo_found"] is True, led
    assert res["reply"] == quote + "\n" + NEW, res["reply"]
    assert quote in res["reply"], "引用锚点的回复行须保留"
    print("2 echo priority over later anchor quote ok")


def slice3_fallback_last_anchor():
    """无 ❯ 形态回声：退化为含锚点的最后一行；剥离发散→整段＋echo_degraded。"""
    screen = ANCHOR + "\n旧回复\n" + ANCHOR + "\n" + NEW
    turn = ANCHOR + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-fallback")
    assert rc == 0 and res["ok"], res
    assert files[".turn.md"] == turn, files
    assert led["echo_found"] is True and led["turn_cut_line"] == 3, led
    assert led["turn_chars"] == len(turn), led
    assert res["reply"] == turn, "部分消耗不猜，退回段全文"
    assert res["complete"] is False and res["complete_reason"] == ["echo_degraded"], res
    print("3 no-echo fallback to last anchor + echo_degraded ok")


def slice4_no_anchor_whole():
    """锚点完全找不到：整段投递＋whole_segment；台账 echo_found 假、切点/字符数如实。"""
    screen = "没有锚点的回复\n第二行"
    rc, res, led, files, w = run_round(screen, "tc-noanchor")
    assert rc == 0 and res["ok"], res
    assert files[".turn.md"] == screen == files[".raw.md"], files
    assert led["echo_found"] is False and led["anchor_found"] is False, led
    assert led["turn_cut_line"] == 1, led
    assert led["turn_chars"] == led["chars"] == len(screen), led
    assert res["reply"] == screen, "绝不交白卷：整段投递"
    assert res["complete"] is False and res["complete_reason"] == ["whole_segment"], res
    print("4 no anchor: whole segment reply + whole_segment ok")


def slice5_fold_scope():
    """折叠判据作用域（ADR-0019/#149）：只对本轮段；命中只进台账 turn_fold_hits，
    不进 result/complete_reason，投递照常。"""
    # a 旧轮含折叠、本轮干净 → 本轮段无命中
    screen = "旧轮\n… +36 lines\n" + ECHO + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-fold-old")
    assert rc == 0 and res["ok"] and "complete" not in res, res
    assert led["complete"] is True, led
    assert led["turn_fold_hits"] == [], "旧轮折叠被断轮切掉，不计入本轮（#149）"
    assert "… +36 lines" in files[".raw.md"] and "… +36 lines" not in files[".turn.md"]
    # b 本轮含折叠 → 只进台账，result 缺席 complete/complete_reason，reply 照常投递
    screen = ECHO + "\n" + NEW + "\n… +25 lines (~2 KB)"
    rc, res, led, files, w = run_round(screen, "tc-fold-turn")
    assert rc == 0 and res["ok"], res
    assert "complete" not in res and "complete_reason" not in res, res
    assert led["complete"] is True and led["complete_reason"] == [], led
    assert led["turn_fold_hits"] == ["… +25 lines (~2 KB)"], led
    assert "turn_fold_hits" not in res, "折叠命中只进台账，result 零新键"
    assert res["reply"] == NEW + "\n… +25 lines (~2 KB)", res["reply"]
    assert "… +25 lines (~2 KB)" in files[".turn.md"]
    # c 整段使用（无锚点）＋旧轮折叠 → 只有 whole_segment，折叠命中仅台账
    screen = "旧轮\n… +36 lines\n无锚点回复"
    rc, res, led, files, w = run_round(screen, "tc-fold-whole")
    assert rc == 0 and res["ok"] and res["complete"] is False, res
    assert res["complete_reason"] == ["whole_segment"], res
    assert led["turn_fold_hits"] == ["… +36 lines"], led
    assert led["echo_found"] is False
    print("5 fold scope: old-turn excluded / turn hits ledger-only / whole+fold -> whole_segment ok")


def slice10_fold_criterion():
    """折叠判据纯函数（ADR-0019，#79）：两独立分支、U+2026 码位、单复数、回声排除、箭头回归。"""
    fh = dispatch.fold_hits
    P = "请实现某个功能"
    # 分支一：行首（允许前导空白）、单复数、KB 后缀
    assert fh("… +36 lines", P)
    assert fh("     … +36 lines", P)
    assert fh("… +25 lines (~2 KB)", P)
    assert fh("… +1 line", P)
    # 分支一不命中：行中散文、三个 ASCII 点（码位回归）、非数字 N
    assert not fh("如上文 … +36 lines 所示", P)
    assert not fh("... +36 lines", P)
    assert not fh("… +N lines", P)
    # 分支二：两种实证形态（⎿ 变体左括号后另有内容，字面不带左括号）
    assert fh("› Message from @X (ctrl+o to expand)", P)
    assert fh("⎿ Backgrounded agent (↓ to manage · ctrl+o to expand)", P)
    # #79 回归：那两个箭头字符（U+25B2/U+25BC）无折叠语义，行中行首都不命中
    assert not fh("回复引用 ▲▼ 折叠判据", P)
    assert not fh("▲ 行首也不命中", P)
    assert not fh("▼", P)
    # 回声排除：与提示词某行去首尾空白后精确相同的行不参与；非精确相同不排除
    prompt = "第一行\n… +36 lines\n第三行"
    assert not fh("… +36 lines", prompt)
    assert not fh("  … +36 lines  ", prompt)
    assert fh("… +37 lines", prompt), "不同行不被排除"
    assert fh("… +36 lines (~2 KB)", prompt), "非精确相同不排除"
    print("10 fold criterion: two branches, U+2026, plural, echo exclusion, arrow regression ok")


def slice11_fold_demotion_contract():
    """折叠降级契约（ADR-0019/#149）：命中只写台账 turn_fold_hits，result/通知不出现
    fold_markers，投递照常。"""
    screen = ECHO + "\n" + NEW + "\n… +36 lines"
    rc, res, led, files, w = run_round(screen, "tc-fold-notify")
    assert rc == 0 and res["ok"], res
    assert "complete" not in res and "complete_reason" not in res, res
    assert led["complete"] is True and led["complete_reason"] == [], led
    assert led["turn_fold_hits"] == ["… +36 lines"], led
    assert led["hc_read"]["complete"] is True, "hc 自报 complete 与折叠判据无关"
    assert res["reply"].startswith(NEW), "命中不阻断投递"
    notify = json.loads(files[".notify.json"])
    assert set(notify) == notify_fields(res) == {"ok", "reply"}, notify
    assert "complete" not in notify and "complete_reason" not in notify, notify
    assert notify["reply"] == res["reply"], "通知 reply 逐字取自结果"
    print("11 fold demotion: ledger turn_fold_hits only, result/notify two keys ok")


def slice12_echo_strip():
    """回声剥离（ADR-0027 决定 2/3）：归一前缀匹配消耗回声＋软换行续行；折叠/发散/
    空回复不猜，echo_degraded 退回段全文。"""
    se = dispatch.strip_echo
    # 干净剥离：完整回声（含第二行）＋回复
    turn = "❯ " + PROMPT + "\n" + NEW
    assert se(turn, PROMPT) == (NEW, None)
    # 软换行续行：首行超宽被 TUI 折行，逐行归一拼接仍完整消耗提示词
    long_prompt = "A" * 30 + "\n第二行说明"
    wrapped = "❯ " + "A" * 26 + "\n" + "A" * 4 + "第二行说明\n" + NEW
    assert se(wrapped, long_prompt) == (NEW, None)
    # 空白容忍：回声行内多空格/制表符归一后仍匹配
    assert se("❯  请实现 某个功能\n第二行\t说明\n" + NEW, PROMPT) == (NEW, None)
    # CRLF 提示词：归一后与 LF 回声匹配
    assert se("❯ 第一行\n第二行\n回复正文", "第一行\r\n第二行") == ("回复正文", None)
    # TUI 折叠回声（首行＋…）：匹配发散→不猜，整段＋echo_degraded
    folded = "❯ 请实现某个功能 … +1 line\n" + NEW
    assert se(folded, PROMPT) == (folded, "echo_degraded")
    # 首行命中但续行发散（折叠标记吞掉第二行）：部分消耗＝发散，不得当干净剥离
    partial = "❯ 请实现某个功能\n… +1 line\n" + NEW
    assert se(partial, PROMPT) == (partial, "echo_degraded")
    # 首行即不匹配（切点是引用锚点的回复行）：整段＋echo_degraded
    quote = "回复引用：" + ANCHOR + "\n" + NEW
    assert se(quote, PROMPT) == (quote, "echo_degraded")
    # 回声消耗完无剩余（空回复）：绝不交白卷，整段＋echo_degraded
    only_echo = "❯ " + PROMPT
    assert se(only_echo, PROMPT) == (only_echo, "echo_degraded")
    # main 级：软换行回声的轮，reply＝回复正文、无 complete_reason、
    # .turn.md 仍含回声（落盘原件与投递投影不再逐字相同）
    screen = OLD + "\n" + wrapped
    rc, res, led, files, w = run_round(screen, "tc-strip-1", prompt=long_prompt)
    assert rc == 0 and res["ok"], res
    assert res["reply"] == NEW and "complete_reason" not in res, res
    assert files[".turn.md"] == wrapped, "本轮原料仍含回声行"
    assert led["run_record"].endswith("tc-strip-1.turn.md"), led
    assert led["echo_found"] is True and led["turn_cut_line"] == 3, led
    # main 级降级：TUI 折叠回声→整段＋echo_degraded
    folded_screen = "❯ " + PROMPT.splitlines()[0] + " … +1 line\n" + NEW
    rc, res, led, files, w = run_round(folded_screen, "tc-strip-degraded")
    assert rc == 0 and res["ok"], res
    assert res["reply"] == folded_screen, "降级退回含回声行的段全文"
    assert res["complete_reason"] == ["echo_degraded"], res
    print("12 echo strip: normalized prefix consume, soft-wrap, degraded no-guess ok")


def slice13_truncated():
    """截断保守标记（ADR-0027 决定 3）：回读 1000 行→complete:false＋truncated；
    999 行不标。reply 照常投递、不截断。"""
    head = ["❯ 请实现某个功能", "第二行说明"]
    tail = ["最终回复"]
    screen_1000 = "\n".join(head + ["填充行%d" % i for i in range(997)] + tail)
    assert len(screen_1000.splitlines()) == 1000
    rc, res, led, files, w = run_round(screen_1000, "tc-trunc-1")
    assert rc == 0 and res["ok"], res
    assert res["complete"] is False and res["complete_reason"] == ["truncated"], res
    assert led["complete"] is False and led["complete_reason"] == ["truncated"], led
    assert res["reply"].startswith("填充行0") and res["reply"].endswith("最终回复"), res["reply"]
    assert len(res["reply"].splitlines()) == 998, "reply 不截断"
    # 999 行：未触上限，不标
    screen_999 = "\n".join(head + ["填充行%d" % i for i in range(996)] + tail)
    assert len(screen_999.splitlines()) == 999
    rc, res, led, files, w = run_round(screen_999, "tc-trunc-0")
    assert rc == 0 and res["ok"] and "complete" not in res, res
    assert "complete_reason" not in res and led["complete"] is True, res
    print("13 truncated: 1000-line cap flagged, 999 clean, reply uncut ok")


def slice14_agy_echo_prefix():
    """agy 回声标记「>」（mini 冒烟实测，ADR-0027 决定 2 注记）：「> 提示词」＋正文
    干净剥离、warning=None；claude ❯ 不回归；echo_degraded 三触发条件对 > 形态仍成立。"""
    se = dispatch.strip_echo
    # ① agy 形态：多行提示词，续行无标记，照既有规则逐行归一消耗
    turn = "> " + PROMPT + "\n" + NEW
    assert se(turn, PROMPT) == (NEW, None)
    # 软换行续行：首行超宽被 TUI 折行，归一拼接仍完整消耗
    long_prompt = "A" * 30 + "\n第二行说明"
    wrapped = "> " + "A" * 26 + "\n" + "A" * 4 + "第二行说明\n" + NEW
    assert se(wrapped, long_prompt) == (NEW, None)
    # 空白容忍：标记后多空格／行内制表符归一后仍匹配
    assert se(">  请实现 某个功能\n第二行\t说明\n" + NEW, PROMPT) == (NEW, None)
    # ② claude ❯ 形态不回归（降级各形态由 slice12 钉死，这里复核干净路径）
    assert se("❯ " + PROMPT + "\n" + NEW, PROMPT) == (NEW, None)
    # ③ echo_degraded 触发条件对 > 形态仍成立：
    # 首行即不匹配（剥标记后仍是引用锚点的回复行）
    quote = "> 回复引用：" + ANCHOR + "\n" + NEW
    assert se(quote, PROMPT) == (quote, "echo_degraded")
    # 提示词未消耗完（TUI 折叠回声「首行＋…」／续行发散）
    folded = "> 请实现某个功能 … +1 line\n" + NEW
    assert se(folded, PROMPT) == (folded, "echo_degraded")
    partial = "> 请实现某个功能\n… +1 line\n" + NEW
    assert se(partial, PROMPT) == (partial, "echo_degraded")
    # 消耗完无剩余行（空回复）：绝不交白卷
    only_echo = "> " + PROMPT
    assert se(only_echo, PROMPT) == (only_echo, "echo_degraded")
    # main 级：agy 回声整轮——reply＝正文、result/通知无 complete:false、通知恒两键
    # 不带我们发出去的提示词行；.turn.md 仍含回声行；断轮走「含锚点最后一行」退化
    # （> 不是 ❯，cut_turn 不动）。
    screen = OLD + "\n> " + PROMPT + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-agy-1")
    assert rc == 0 and res["ok"], res
    assert res["reply"] == NEW and "complete" not in res and "complete_reason" not in res, res
    assert files[".turn.md"] == "> " + PROMPT + "\n" + NEW, files
    assert led["echo_found"] is True and led["turn_cut_line"] == 3, led
    assert led["complete"] is True and led["complete_reason"] == [], led
    notify = json.loads(files[".notify.json"])
    assert set(notify) == notify_fields(res) == {"ok", "reply"}, notify
    assert notify["reply"] == NEW, "通知不得带回声（我们发出去的提示词行）"
    print("14 agy '>' echo prefix: clean strip, claude no regression, degraded triggers ok")


PN = "请实现某个功能第二行说明"   # PROMPT 去空白归一后的字面（测试侧独立重述）


def slice15_align_echo():
    """原文对齐纯函数（ADR-0028 决定 2）：行粒度消耗＋字符类硬闸＋32 归一字符上限，
    对齐起点可在首个字母之前（数字/标点开头提示词）。返回 (consumed, skipped)：
    consumed 是完整消耗整条提示词的整行数，对齐失败为 0。
    闸边界（32/33、行粒度、数字开头）以本切片为权威样本，其他切片不再重复。"""
    al = dispatch.align_echo
    cap = dispatch.ALIGN_DECOR_MAX  # 重导出常量：上限样本引用同一出处，不硬编码 32
    one = "请实现某个功能"
    # 符号/等宽符号装饰（Sm/So）逐行跳过；续行同规则，无首行特判
    assert al(["❯ 请实现某个功能", "第二行说明"], PN) == (2, ["❯ "])
    assert al(["> 请实现某个功能", "> 第二行说明"], PN) == (2, ["> ", "> "])
    assert al(["› 请实现某个功能", "第二行说明"], PN) == (2, ["› "])
    assert al(["▌ 请实现某个功能", "第二行说明"], PN) == (2, ["▌ "])
    assert al(["12→ 请实现某个功能", "13→ 第二行说明"], PN) == (
        2, ["12→ ", "13→ "])
    assert al(["[12:34:56] 请实现某个功能", "[12:34:57] 第二行说明"], PN) == (
        2, ["[12:34:56] ", "[12:34:57] "])
    # 单行提示词：完整消耗即 consumed=1
    assert al(["❯ " + one], one) == (1, ["❯ "])
    # 对齐起点可在首个字母之前：数字/标点开头提示词不错判死（含无装饰续行）
    assert al(["❯ 1. 请实现某个功能", "第二行说明"], "1." + PN) == (2, ["❯ "])
    assert al(["1. 请实现某个功能", "第二行说明"], "1." + PN) == (2, [])
    # 字符类硬闸：装饰含字母（汉字或英文字母）即止，不跳过
    assert al(["x请实现某个功能"], one) == (0, [])
    assert al(["好的，请实现某个功能"], one) == (0, [])
    # 行粒度不变量：跳过装饰后该行剩余全部归一文本须为提示词前缀——
    # 行尾剩正文不算（ADR 例：短提示词「继续」对「❯ 继续干活」不对齐）
    assert al(["❯ 继续干活"], "继续") == (0, [])
    # 行为钉（ADR-0028 决定 2 注记）：归一为空的行（纯空白装饰）按空串前缀被消耗、
    # 计入 consumed 且不推进 pos，不是对齐失败。
    assert al(["   ", "请实现某个功能", "第二行说明"], PN) == (3, [])
    # ALIGN_DECOR_MAX 归一字符上限：cap 可跳、cap+1 不可跳（无字母的纯符号装饰）
    assert al(["❯" * cap + " 请实现某个功能"], one) == (1, ["❯" * cap + " "])
    assert al(["❯" * (cap + 1) + " 请实现某个功能"], one) == (0, [])
    # 不完整消耗（续行发散）不算对齐成功
    assert al(["❯ 请实现某个功能", "… +1 line"], PN) == (0, [])
    print("15 align echo: row grain, letter gate, cap boundary, start-before-letter ok")


def slice16_echo_shapes():
    """8 种回声形态语料（ADR-0028 决定 7）：全部干净剥离、warning=None。
    `›`、`▌` 是未实证推测形态——新机制下只是行首装饰，不需要新分支。"""
    se = dispatch.strip_echo
    first, second = PROMPT.splitlines()
    shapes = {
        "❯ 符号": "❯ " + PROMPT,
        "> 符号": "> " + PROMPT,
        "› 符号": "› " + PROMPT,
        "▌ 符号": "▌ " + PROMPT,
        "行号": "1→ %s\n2→ %s" % (first, second),
        "时间戳": "[12:34:56] %s\n[12:34:57] %s" % (first, second),
        "中英混排": "❯ Fix the bug 修复这个功能\n第二行说明",
    }
    for label, echo in shapes.items():
        prompt = "Fix the bug 修复这个功能\n第二行说明" if label == "中英混排" else PROMPT
        assert se(echo + "\n" + NEW, prompt) == (NEW, None), label
    # 软换行：提示词首行超宽被 TUI 折成两行，逐行归一拼接仍完整消耗
    long_prompt = "A" * 30 + "\n第二行说明"
    wrapped = "❯ " + "A" * 26 + "\n" + "A" * 4 + "第二行说明"
    assert se(wrapped + "\n" + NEW, long_prompt) == (NEW, None), "软换行"
    # main 级：行号形态走 aligned 层，台账如实记装饰原文；result 零新键
    screen = OLD + "\n" + "1→ %s\n2→ %s" % (first, second) + "\n" + NEW
    rc, res, led, files, w = run_round(screen, "tc-shapes-1")
    assert rc == 0 and res["ok"], res
    assert res["reply"] == NEW and "complete_reason" not in res, res
    assert led["turn_cut_layer"] == "aligned", led
    assert led["turn_cut_skipped"] == ["1→ ", "2→ "], led
    assert led["turn_cut_line"] == 3, led
    assert "turn_cut_layer" not in res and "turn_cut_skipped" not in res, "result 零新键"
    print("16 eight echo shapes: all clean, line-number ledger aligned ok")


def slice17_alignment_negatives():
    """负样本（ADR-0028 决定 3/4）：字母引导复述、部分消耗、行尾装饰 scope 外、
    裸复述/纯装饰引导两类静默残余各钉行为。闸边界（32/33、行粒度、数字开头）的
    权威样本在 slice15 纯函数切片，这里不再重复断言同一判据。"""
    se = dispatch.strip_echo
    first = PROMPT.splitlines()[0]
    # 字母引导复述：含字母的“引导”不得跳过 → 不猜，整段＋echo_degraded
    letter_lead = "好的，" + PROMPT + "\n" + NEW
    assert se(letter_lead, PROMPT) == (letter_lead, "echo_degraded")
    # 完整消耗判据：首行消耗了提示词前缀但续行发散 → 不算干净
    partial = "❯ " + first + "\n… +1 line\n" + NEW
    assert se(partial, PROMPT) == (partial, "echo_degraded")
    # 行尾装饰 scope 外（ADR-0028 决定 4）：右边框 → 诚实降级
    tail = "❯ " + first + "│\n" + PROMPT.splitlines()[1] + "\n" + NEW
    assert se(tail, PROMPT) == (tail, "echo_degraded")
    # 静默残余（ADR-0028 决定 3）：裸复述整条提示词、纯装饰引导的复述照旧误切，
    # 无 warning——语料钉死行为，暴露面已严格更窄，不视为回归。
    assert se(PROMPT + "\n" + NEW, PROMPT) == (NEW, None)
    assert se("> " + PROMPT + "\n" + NEW, PROMPT) == (NEW, None)
    print("17 negatives: letter gate, partial, tail decor, residuals ok")


def slice18_cut_layers_and_ledger():
    """断轮两层（ADR-0028 决定 1）＋台账两新键（决定 5）：aligned／anchor_fallback／
    whole 三态、实际跳过装饰原文；echo_found/anchor_found 语义不动。"""
    ct = dispatch.cut_turn
    # aligned：最后一个可完整对齐（原文对齐）的锚点行
    screen = OLD + "\n" + ECHO + "\n" + NEW
    turn, echo_found, cut_line, layer, skipped = ct(screen, ANCHOR, PROMPT)
    assert (turn, echo_found, cut_line, layer, skipped) == (
        ECHO + "\n" + NEW, True, 3, "aligned", ["❯ "])
    # anchor_fallback：折叠回声对不齐 → 退回含锚点最后一行，装饰原文无能记
    folded = "旧轮\n❯ " + first_line() + " … +1 line\n" + NEW
    turn, echo_found, cut_line, layer, skipped = ct(folded, ANCHOR, PROMPT)
    assert (turn, echo_found, cut_line, layer, skipped) == (
        "❯ " + first_line() + " … +1 line\n" + NEW, True, 2,
        "anchor_fallback", [])
    # whole：锚点全无 → 整段
    plain = "没有锚点的回复\n第二行"
    assert ct(plain, ANCHOR, PROMPT) == (plain, False, 1, "whole", [])
    # main 级三态写台账；result/通知零新键（封闭白名单不破）
    rc, res, led, files, w = run_round(screen, "tc-layer-aligned")
    assert led["turn_cut_layer"] == "aligned" and led["turn_cut_skipped"] == ["❯ "], led
    rc, res, led, files, w = run_round(folded, "tc-layer-fallback")
    assert led["turn_cut_layer"] == "anchor_fallback" and led["turn_cut_skipped"] == [], led
    rc, res, led, files, w = run_round(plain, "tc-layer-whole")
    assert led["turn_cut_layer"] == "whole" and led["turn_cut_skipped"] == [], led
    assert led["echo_found"] is False and led["anchor_found"] is False, led
    assert res["complete_reason"] == ["whole_segment"], res
    print("18 cut layers + ledger keys: aligned/fallback/whole, zero result keys ok")


def first_line():
    return PROMPT.splitlines()[0]


def main():
    slice1_echo_cut()
    slice2_echo_priority()
    slice3_fallback_last_anchor()
    slice4_no_anchor_whole()
    slice5_fold_scope()
    slice10_fold_criterion()
    slice11_fold_demotion_contract()
    slice12_echo_strip()
    slice13_truncated()
    slice14_agy_echo_prefix()
    slice15_align_echo()
    slice16_echo_shapes()
    slice17_alignment_negatives()
    slice18_cut_layers_and_ledger()
    print("ALL TURN-CUT TESTS PASSED")


if __name__ == "__main__":
    main()

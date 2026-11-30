"""helpers.py — 测试目录唯一共享纯助手模块（R，ADR-0021 决定 1/6，#104）。

收 T4 起的重复助手去重债：共享常量单一出处＋逐字重复组（去重前按 AST 归一化核对）。
命名统一：world / argv 构造器。变体不强并——带场景旋钮的 _world 留本地。

纯模块纪律：零全局副作用、不直接 import dispatch（经 fake_herdr→harness 的传递导入
属 ADR-0016 决定 9 授权）、不写 os.environ；被棘轮扫描天然干净，不进白名单。
环境一律经 harness env 注入（Deps.env）。

ADR-0027（切片②）：抽取整线退役，脚本只做发送→等落定→回读→断轮→剥回声→投递；
本模块不再提供抽取桩／EXT 形状／api_env／FakeResp——测试经假世界屏幕直接驱动
回复全文（reply）。SCREEN 采用「完整回声＋回复」的实形态，好让默认世界走干净剥离
（未命中完整提示词即 echo_degraded，见 ADR-0027 决定 3）。

AST 核对备注（实施时实测）：
  - world：×4 组（reset/webhook/webhook_diag/…）去 docstring 后函数体逐字相同，收为
    一个构造器；anchor_path/turn_cut 的 _world(screen) 经显式 screen 参数吸收。
  - argv：×2 组（anchor_path/…）逐字；带场景旋钮的变体经显式 extra 参数吸收。
  - notify_fields：通知投影的期望字段集按 ADR-0027 决定 4 字面重述（成功 ok+reply
    两键，仅异常条件另带 complete/complete_reason），不 import dispatch 常量——
    契约漂移即红。
  - result_fields：result.json 管线投影的期望键集按 ADR-0027 决定 5 改判字面重述
    （成功 ok/reply/release_id，error ok/release_id/error，异常条件另带
    complete/complete_reason）；交付层发送诊断见 RESULT_DELIVERY_FIELDS，断言
    封闭性时先扣除。不 import dispatch 常量——契约漂移即红。
"""
from pathlib import Path

import harness
from fake_herdr import FakeHerdr

PROMPT = "请实现某个功能\n第二行说明"
ANCHOR = PROMPT.splitlines()[0][:24]
# 完整回声（含提示词两行）＋本轮回复：strip_echo 可干净剥离，reply＝「已完成该功能。」
SCREEN = "❯ " + PROMPT + "\n已完成该功能。"
LAUNCH = "claude --dangerously-skip-permissions"
NAME = "claude-matt-loop"
DISPLAY = "LoopEng_测试任务"


def world(screen=SCREEN):
    """既有 idle agent t99＋main 空间 pane 已在（领养提前返回）＋给定屏幕（默认稳定屏幕）。"""
    w = FakeHerdr()
    w.add_terminal(address="t99", name="claude-test", labels={"loop": "1"})
    sp = w.add_space(name="main")
    w.add_tab(sp, terminals=["t99"])
    w.screen("t99", screen)
    return w


def timeout_clock():
    """墙钟超时场景专用虚拟时钟：每次 monotonic 读推进 2500 秒（仍不真睡）。

    2500 的理由：小于单轮墙钟上限 3600，截止点后的第一次轮询仍能走一步；
    第二次读累计越过 3600，超时在 1–2 次轮询内触发，不刷爆快照命令流。
    """
    return harness.VirtualClock(read_step=2500.0)


def argv(td, rid, extra=()):
    """写提示词文件并装配基础 argv（t99/main 空间）。记录根不随 argv 传：
    测试经 tmp_env(td) 注入 TMPDIR，生产推导得 td/loop。"""
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    return ["--target", "t99", "--release-id", rid,
            "--prompt-file", str(pf), "--space", "main", *extra]


def tmp_env(td, **extra):
    """本机记录根隔离：TMPDIR 指向测试临时目录；生产推导再拼 /loop。"""
    env = {"TMPDIR": str(td)}
    env.update(extra)
    return env


def loop_root(td):
    """生产推导下的本地记录根：TMPDIR/loop。"""
    return Path(td) / "loop"


# error 通知里 error 子对象的键（ADR-0027 决定 4）：测试侧字面重述、不 import
# dispatch 常量——契约漂移即红。
ERROR_FIELDS = ("kind", "message", "hints")

# result.json 封闭白名单之外、由交付层 emit_result 追加的发送诊断（ADR-0014/0027）：
# 断言投影封闭性时先扣除这些键。测试侧字面重述、不 import dispatch 常量。
RESULT_DELIVERY_FIELDS = frozenset(
    {"webhook", "webhook_error", "webhook_error_detail", "notify_record_error"})


def result_fields(res):
    """result.json 管线投影的期望键集（ADR-0027 决定 5 改判；测试侧字面重述、不
    import dispatch 常量——契约漂移即红）。

    成功只 `ok`＋`reply`＋`release_id`，仅异常条件（complete is False）另带
    `complete:false`＋`complete_reason`（缺席＝完整且干净）。error 只
    `ok:false`＋`release_id`＋`error{kind,message,hints}`，已知完整性标记时另带
    `complete`＋`complete_reason`。过程细节（phase/轮次标量/facts/记录路径/前置
    部分状态）只进台账，不再随 result 交付。交付层发送诊断（webhook 等）由
    emit_result 追加，断言封闭性时先扣除 RESULT_DELIVERY_FIELDS。"""
    if not res.get("ok"):
        fields = {"ok", "release_id", "error"}
        if "complete" in res:
            fields |= {"complete", "complete_reason"}
        return fields
    fields = {"ok", "reply", "release_id"}
    if res.get("complete") is False:
        fields |= {"complete", "complete_reason"}
    return fields


def notify_fields(res):
    """通知投影的期望字段集（ADR-0027 决定 4；测试侧字面重述、不 import dispatch
    常量——契约漂移即红）。

    成功恒带只 `ok`＋`reply` 两键；仅异常条件（complete is False）另带
    `complete:false`＋`complete_reason`（缺席＝完整且干净）。error 只
    `ok:false`＋`error{kind,message,hints}`。target/release_id/elapsed_s 与全部
    抽取/学习字段不再随通知交付。"""
    if not res.get("ok"):
        return {"ok", "error"}
    fields = {"ok", "reply"}
    if res.get("complete") is False:
        fields |= {"complete", "complete_reason"}
    return fields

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
  - argv：×2 组（anchor_path/…）逐字；api_extract 的 _argv 仅多 *extra，经显式
    extra 参数吸收。
  - notify_fields：成功通知的期望字段集按中间态旧白名单（少字段版）字面重述，不
    import dispatch 常量——白名单漂移即红；切片③换两键契约时同步改写。
"""
from pathlib import Path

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


def argv(td, rid, extra=()):
    """写提示词文件并装配基础 argv（t99/main 空间、虚拟墙钟 5、快速落定）。"""
    pf = Path(td) / "prompt.md"
    pf.write_text(PROMPT, encoding="utf-8")
    return ["--target", "t99", "--release-id", rid,
            "--prompt-file", str(pf), "--loop-dir", str(Path(td) / ".loop"),
            "--space", "main", "--wall-clock", "5", "--check-in", "1",
            "--settle-seconds", "0.01", "--settle-checks", "2", *extra]


def notify_fields(res):
    """成功通知的期望字段集（ADR-0027 切片②中间态：旧白名单少字段版；测试侧字面
    重述、不 import dispatch 常量——白名单漂移即红）。

    恒带 6：ok/release_id/target/elapsed_s/complete/reply；complete_reason 有内容才带
    （缺席即空）。needs_user/questions/conclusion/blocked/rewritten/extract_backend
    随抽取整线退役；切片③再收成「ok＋reply 两键＋异常条件」。"""
    always = {"ok", "release_id", "target", "elapsed_s", "complete", "reply"}
    content = {"complete_reason"} if res.get("complete_reason") else set()
    return always | content

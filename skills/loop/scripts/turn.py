#!/usr/bin/env python3
"""turn.py — 回读、断轮与剥回声的纯文本函数（ADR-0020 决定 10，ADR-0027）。

自 `dispatch.py` 迁入：断轮、折叠判据、回声剥离、会话起始触发、粘贴归一与计量、
任务短名生成。纯函数、无 I/O、无子进程，不抛业务异常。
`dispatch.py` 兼容重导出本模块公开函数，既有调用点与测试零改动。

ADR-0027 切片②：抽取与逐字校验（`verify_extraction`/`verify_reply`/
`closest_fragment`）随抽取整线退役；剥回声从 caller 专属转正为核心投递步。
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass


def _strip_ws(s):
    """去空白归一（逐字搜索、最接近片段、回声剥离共用的单一实现）。"""
    return re.sub(r"\s+", "", s)


# ADR-0004：三种前缀共用清单。斜杠沿用旧边界（/wayfinder#7 算调用），
# 美元前缀只认完整名字（以行尾或空格/tab 分隔参数）；pi 的 `/skill:` 与美元同
# 用精确边界（名字后须紧跟空格或行尾），对齐 pi 源码的首空格切分＋精确相等。
def _line_start_skill_re(names):
    """行首 skill 触发器的唯一词法边界（ADR-0004；#188 中途 skill 复用；#190 pi）。"""
    return re.compile(
        rf"^[ \t]*(/skill:{names}(?=[ \t]|$)|/{names}(?![\w-])|\${names}(?=[ \t]|$))",
        re.MULTILINE)


_SESSION_START_NAMES = r"(?:implement-spec|implement|wayfinder|grill-with-docs)"
SESSION_START_RE = _line_start_skill_re(_SESSION_START_NAMES)
# 中途 skill（#188）：与会话起始 skill 共用行首/前缀/词法边界，但不参与重置豁免，
# 反而禁止任何重置前置（延续 grill→spec→tickets 的同一窗口）。
_MIDWAY_SKILL_NAMES = r"(?:to-spec|to-tickets)"
MIDWAY_SKILL_RE = _line_start_skill_re(_MIDWAY_SKILL_NAMES)


def generate_short_task_name(release_id: str) -> str:
    h = hashlib.sha256(release_id.encode("utf-8")).hexdigest()[:8]
    name = f"loop-{h}"
    return name[:32]


@dataclass(frozen=True)
class SkillTrigger:
    """行首 skill 调用：完整命令（含前缀）与所在行号，两类触发器形状相同。"""

    command: str
    lineno: int

    @property
    def prefix(self):
        """完整前缀字面量：`/`、`$` 或 pi 的 `/skill:`（ADR-0004 #190）。

        pipeline 按完整字面量分支（`== "/"` 的 Claude 文案、`== "$"` 的 Codex
        hint），所以 `/skill:` 天然走通用分支，不误套首字符语义。
        """
        if self.command.startswith("/skill:"):
            return "/skill:"
        return self.command[0]

    @property
    def skill(self):
        return self.command[len(self.prefix):]


def _find_trigger(regex, text):
    m = regex.search(text)
    if m is None:
        return None
    return SkillTrigger(m.group(1), text.count("\n", 0, m.start()) + 1)


def find_session_start_trigger(text):
    """返回首个行首会话起始 skill 调用及其行号，否则 None。"""
    return _find_trigger(SESSION_START_RE, text)


def find_midway_trigger(text):
    """返回首个行首中途 skill（to-spec／to-tickets）调用及其行号，否则 None。"""
    return _find_trigger(MIDWAY_SKILL_RE, text)


def normalize_paste(text):
    """复刻 Claude Code 2.1.331 粘贴归一化：CRLF/CR→LF、tab→4 空格。"""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")


def utf16_units(text):
    """UTF-16 码元数（中文 1、emoji 2）：UTF-16-LE 编码字节数除以 2。"""
    return len(text.encode("utf-16-le")) // 2


def verbatim_present(value, text):
    """去空白折叠的逐字子串校验（断轮锚点匹配用）。先按字面搜；屏幕会折行、把
    tab 展开成空格，字面搜不到时再做一次去空白折叠搜索（仍是确定性检查）。"""
    if value in text:
        return True
    return _strip_ws(value) in _strip_ws(text)


# 行首装饰归一字符上限（ADR-0028 决定 2）：纯常量，不按 kind 配置。
# 字符类才是真闸（跳过的装饰不得含字母），32 只防无限扫。
ALIGN_DECOR_MAX = 32


def _is_letter(ch):
    """Unicode L* 类（含汉字与英文字母）：行首装饰的硬闸判据。"""
    return unicodedata.category(ch).startswith("L")


def _first_letter_norm_index(norm):
    """归一文本里首个字母的下标；无字母时返回长度。调用方按 ALIGN_DECOR_MAX 封顶
    起点范围，字母远在 32 之后时实际只看前 32 个归一字符。"""
    for i, ch in enumerate(norm):
        if _is_letter(ch):
            return i
    return len(norm)


def _raw_index_after_skipping_norm_chars(line, n):
    """原文里跳过 n 个归一（非空白）字符、再跳过紧随空白后的下标。
    n=0 不跳（返回 0），供「无装饰」起点用。"""
    if n <= 0:
        return 0
    count = 0
    idx = 0
    while idx < len(line) and count < n:
        if not line[idx].isspace():
            count += 1
        idx += 1
    while idx < len(line) and line[idx].isspace():
        idx += 1
    return idx


def align_echo(lines, prompt_norm):
    """原文对齐（Prompt-Original Alignment，ADR-0028 决定 2）：断轮干净层与剥回声共用。

    以提示词归一文本为锚，从段首逐行消耗：每行在「0…首个字母位置（含）且 ≤32 归一
    字符」的起点范围内找可对齐起点，跳过不含字母（Unicode L*，含汉字与英文字母）
    的行首装饰；跳过装饰后该行剩余全部归一文本须为提示词剩余部分的前缀（行粒度，
    不允许行中间对齐、行尾剩正文）。首行与续行同一规则，无首行特判。
    返回 (consumed, skipped)：consumed＝被完整消耗、恰好拼出整条提示词的整行数，
    对齐失败（含未完整消耗、空输入）为 0；skipped＝逐行实际跳过的行首装饰原文
    （按消耗次序，只记非空装饰），供断轮台账诊断（决定 5）。不认任何渲染符号。
    """
    consumed = 0
    skipped = []
    pos = 0
    for raw in lines:
        rest = prompt_norm[pos:]
        if not rest:
            break
        norm = _strip_ws(raw)
        first_letter = _first_letter_norm_index(norm)
        chosen = None
        for norm_skip in range(min(first_letter, ALIGN_DECOR_MAX) + 1):
            raw_idx = _raw_index_after_skipping_norm_chars(raw, norm_skip)
            body = _strip_ws(raw[raw_idx:])
            if rest.startswith(body):
                chosen = (norm_skip, raw_idx, body)
                break
        if chosen is None:
            return 0, []
        norm_skip, raw_idx, body = chosen
        if norm_skip:
            skipped.append(raw[:raw_idx])
        pos += len(body)
        consumed += 1
    if consumed == 0 or pos != len(prompt_norm):
        return 0, []
    return consumed, skipped


def cut_turn(text, anchor, prompt_text):
    """断轮（Turn Cut，ADR-0013；两层与原文对齐判据 ADR-0028 决定 1）。

    干净层：在含锚点（预过滤）的行里从末行向前扫，取最后一个「从该行起原文对齐能
    完整消耗整条提示词」的位置为切点——回复正文只引用锚点、不含全文时对齐失败，
    不会误切回复开头。干净层全不命中退降级层：含锚点的最后一行（剥回声判
    echo_degraded，折叠回声仍能切到本轮）；锚点完全找不到则整段使用。`❯` 等符号
    枚举已删，诊断走返回值（台账，决定 5）。锚点匹配沿用 verbatim_present。
    选中的回声行保留在段内。返回 (turn_text, echo_found, cut_line, layer, skipped)：
    cut_line 是 1 起切点行号；layer ∈ aligned／anchor_fallback／whole；skipped 是
    干净层实际跳过的行首装饰原文（非干净层为空）。整段使用时 echo_found=False、
    cut_line=1、turn_text 逐字等于全文。
    """
    lines = text.splitlines(keepends=True)
    prompt_norm = _strip_ws(prompt_text)
    cut = None
    layer = "whole"
    skipped = []
    fallback = None
    # 单趟从末行向前：首个（即最末）含锚点行记为降级候选，继续向前直到首个可完整
    # 对齐的位置（即最后一个干净切点）。两趟倒扫同一批锚点行是重复，合并为一趟。
    for i in range(len(lines) - 1, -1, -1):
        if not verbatim_present(anchor, lines[i]):
            continue
        if fallback is None:
            fallback = i
        if not prompt_norm:
            continue
        consumed, aligned_skipped = align_echo(lines[i:], prompt_norm)
        if consumed:
            cut, layer, skipped = i, "aligned", aligned_skipped
            break
    if cut is None and fallback is not None:
        cut, layer = fallback, "anchor_fallback"
    if cut is None:
        return text, False, 1, "whole", []
    return "".join(lines[cut:]), True, cut + 1, layer, skipped


def strip_echo(turn_text, prompt_text):
    """回声剥离（ADR-0026 决定 3，ADR-0027 转正，ADR-0028 原文对齐）：确定性机械步。

    脚本手里有发送提示词原文：从断轮切点（回声行）起，用与断轮共用的 align_echo
    消耗回声及其软换行续行——首行与续行同规则跳过不含字母且 ≤32 归一字符的行首
    装饰，不认任何渲染符号（`❯`／`>` 枚举已删）。提示词被**完整消耗**且仍有剩余行
    时，首个不匹配行即回复首行。
    返回 (body, warning)：干净剥离 warning=None。
    不猜（echo_degraded）：首行即不匹配、提示词未消耗完（TUI 折叠回声「首行＋…」
    等发散）、或消耗完无剩余行（空回复）——退回含回声行的段全文，交调用方自识别。
    行尾装饰（右边框等）scope 外，遇到即诚实降级（ADR-0028 决定 4）。锚点完全未命中
    （whole_segment）由调用方按 echo_found 判定，不进本函数。
    """
    prompt_norm = _strip_ws(prompt_text)
    lines = turn_text.splitlines(keepends=True)
    consumed, _skipped = align_echo(lines, prompt_norm)
    if consumed and consumed < len(lines):
        return "".join(lines[consumed:]), None
    return turn_text, "echo_degraded"


# 折叠判据（ADR-0019，#79）：只认 claude 实证形态，两独立分支。
# … 恒 U+2026（真实语料 e2 80 a6 核过），不是三个 ASCII 点；行首允许前导空白，
# 单复数 lines?（模板有 +1 line 形态）。分支二字面不带左括号——
# ⎿ Backgrounded agent (↓ to manage · ctrl+o to expand) 变体左括号后另有内容。
FOLD_COUNT_RE = re.compile(r"… \+\d+ lines?\b")
FOLD_HINT = "ctrl+o to expand"


def fold_hits(turn_text, prompt_text):
    """折叠判据（ADR-0019）：返回命中行列表（空＝完整）。命中只写台账诊断。

    两独立分支：去前导空白后行首匹配 … +N lines；行内含 ctrl+o to expand。
    回声排除：本轮段里与提示词某行（去首尾空白后）精确相同的行不参与——
    自己发出去的已知文本不是 TUI 渲染证据。.turn.md 本身不动（逐字校验语料维持 ADR-0013）。
    命中结果只进台账键 turn_fold_hits（#149），不进 result/complete_reason、不进通知：
    判据抓到的是工具块折叠（不可恢复、不影响回复正文），原设计目标已由 1000 行回读覆盖。
    残余（降级吸收）：回声首行带 ❯ 前缀、超宽行软换行碎段无法精确匹配；
    其他 kind 与键位重映射形态可能漏检（ADR-0019 缺口声明）。
    """
    prompt_lines = {ln.strip() for ln in prompt_text.splitlines() if ln.strip()}
    hits = []
    for ln in turn_text.splitlines():
        s = ln.strip()
        if not s or s in prompt_lines:
            continue
        if FOLD_COUNT_RE.match(ln.lstrip()) or FOLD_HINT in ln:
            hits.append(ln)
    return hits

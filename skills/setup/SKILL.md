---
name: setup
description: 首次使用 loop 之前运行一次：引导安装 Herdr，确认执行者是命令行 Agent 并装有 Matt Pocock 那套 skill。全部必需检查通过后，设置才算完成。
---

# setup：首次使用前的安装与检查

在第一次使用 `loop` 之前运行一次。之后只有依赖可能缺失、或换了执行侧 agent 时再跑。本 skill 不发送提示词，也不代替 `loop` 走管道。

**声明**：调用者最好是 DS Bot 或 Grok Bot 这类 Bot 产品。执行者必须是 Claude Code、Codex 或 Pi 这类命令行 Agent。

`loop` 负责把已放行的内容发进 herdr 会话并取回回复全文。它区别于普通管道的地方，是这些调用用来驱动 Matt Pocock 那套工程 skill。没有 herdr，什么都发不了。没有 Matt Pocock 那套 skill，管道仍能发送普通提示词，但失去这套工作流的特色，设置也不算完成。

缺了必需项，要引导用户或用户的 Agent 补齐，不能只报告缺失就结束。可以自动完成的安装步骤，得到明确同意后可以执行；打开窗口、登录这类步骤留给用户。不要在用户同意前安装或改文件。补齐之后必须重新检查。

## 0. 确认调用者和执行者

1. 先问用户：常用的执行者是哪个 Agent。
2. 执行者必须是 Claude Code、Codex 或 Pi 这类命令行 Agent。如果不是，说明执行者不符合要求，引导换成这类命令行 Agent。在换成之前，设置不算完成。
3. 调用者最好是 DS Bot 或 Grok Bot 这类 Bot 产品。调用者最好同时有 `loop`、Matt Pocock 全套 skill 和 `advisor`，并且这些 skill 最好内置在这个 Bot 里。调用者不是这类 Bot，或缺少这些 skill 时，说明使用体验可能不好。这一项是建议，不单独判定设置失败。

## 1. 安装并检查 herdr

`hc` 和 `herdr-app` 是硬依赖。缺了它们，loop 拒绝运行，零发送。缺了必须引导用户或用户的 Agent 安装，不能只把缺失告诉用户就结束。

1. 检查 `hc`：`command -v hc`。PATH 很短时再看 `~/.local/bin`。没有 → 引导用户或用户的 Agent 按下面的步骤安装，等同意后再执行。
2. 检查桌面应用：`herdr-app status`，用退出码判断是否在运行。**不要用裸的 `herdr-app` 做探测，它会打开窗口。** 没安装 → 同样引导安装。已安装但没在运行 → 这是用户步骤：请用户打开 herdr-app、登录，并**保持窗口开着**。命名会话必须在工作区里可见，这是硬要求。

安装 Herdr（交给用户或用户的 Agent 看，同意后再运行）：

- macOS / Linux：

  ```sh
  curl -fsSL https://releases.herdr.dev/app/install.sh | sh
  ```

  安装脚本会校验 sha256。应用在 `~/Applications`，`hc` 在 `~/.local/bin`（确认该目录在 PATH 上）。
- Windows：用同一发布页的 `install.ps1`。

安装后仍由用户打开 herdr-app、登录，并在跑轮次期间保持窗口开着。然后重新检查本节。Herdr 仍不可用，或窗口仍未打开时，设置不算完成。

## 2. 检查运行环境

检查 `command -v python3`（需要 3.10 或更新）和 `command -v uv`。`python3` 低于 3.10 时，脚本会经 `uv run --no-python-downloads` 自举，所以 `uv` 是自举路径，不是可选项。缺 `python3`、版本低于 3.10、或缺 `uv` → 引导用户或用户的 Agent 安装，等同意后再执行，装好后重新检查。

把整个 `skills/loop/` 目录放到调用方选用的位置（`SKILL.md`、`REFERENCE.md`、`scripts/` 一起）。调用者是 Bot 类产品时，最好把 `loop`、`advisor` 和 Matt Pocock 全套 skill 内置进去。

**可选的 webhook 唤醒**默认关闭。仅靠后台任务完成通知的 Bot 无需配置，可显式传 `--webhook off`。

1. 需要唤醒时，在每个 Bot 的 Vault 各自保存 URL 与密钥。仅配置映射，不读取、复述或提交密钥。
2. 每次启动 dispatch 前，在本轮子进程环境中清除继承的同名变量，再把该 Bot 的两项凭据整组映射到 `LOOP_WEBHOOK_URL` 与 `LOOP_WEBHOOK_SECRET`。不要全局导出、用残值补键或在命令行拼接凭据。
3. 每轮调用加 `--webhook env`。配置错误时检查 stdout 的 `bad_args`，修复后用未消耗的同一放行 id 重试。
4. 从旧版升级时，先备好映射，再同步切换脚本、调用模板和云端 skill 副本。旧版不认新参数，新版不再读取 `webhook.env`，仅注入两项也不会自动开启。分别验收每个 Bot 的唤醒目的地及关闭型 Bot 的零发送。遗留文件由部署方处理。

脚本本身零配置，不调模型。没有抽取后端要设置。

## 3. 安装并检查执行侧的 Matt Pocock skill

按第 0 节问到的执行者，看它实际读取的 skill 目录，不要只看调用方自己的目录。常见位置：

- Claude Code：`~/.claude/skills/`
- Codex：`~/.codex/skills/`
- Pi：`~/.pi/agent/skills/`

执行侧如果是别的命令行 Agent，先确认它从哪里加载 skill，再检查那个目录。

至少确认这些目录存在，并且里面有 `SKILL.md`：

- `ask-matt`：决定下一步用哪个 skill
- `setup-matt-pocock-skills`：给目标仓库配置 issue tracker、triage 标签和领域文档
- `grill-with-docs`、`wayfinder`
- `to-spec`、`to-tickets`
- `implement`、`implement-spec`
- `tdd`、`code-review`、`retro`

缺了哪些，逐项告诉用户，并说明要装在哪个执行侧目录。然后引导用户或用户的 Agent 安装。安装来源以用户指定的为准；用户没指定时，问他从哪里安装，不要自行下载，也不要编造安装命令。装好后重新检查本节。

缺 Matt Pocock skill 时，设置不算完成。可以同时说明：这时 loop 仍能发送普通提示词，但只是普通管道，还没有 Matt Pocock 那套 skill 的特色。

## 4. 检查调用者

看当前调用者是不是 DS Bot 或 Grok Bot 这类 Bot 产品，以及它是否同时有 `loop`、Matt Pocock 全套 skill 和 `advisor`。

- 是这类 Bot，并且这些 skill 已内置或已具备：记为符合建议。
- 不是这类 Bot，或缺少其中任何一项：说明使用体验可能不好，并建议把这些 skill 内置到调用者中。不要把这一项当成设置失败。

不要在这一步改 DS Bot 或其他调用者的文件，除非用户明确同意。

## 5. 检查目标仓库的配置

Matt 的 `setup-matt-pocock-skills` 不负责安装 skill。它在第一次走工程流程之前，给当前仓库配置 issue tracker、triage 标签和领域文档。

看目标仓库是否已有 `docs/agents/issue-tracker.md`，以及 `AGENTS.md` 或 `CLAUDE.md` 里的 `## Agent skills` 段。都没有 → 提示用户：这个仓库还没配置，先跑一次 `setup-matt-pocock-skills`。不要在这一步替用户改目标仓库。还没配置时，设置不算完成。

## 6. 完成条件

下面各项都通过，才报告设置完成：

- herdr（`hc`、`herdr-app`）可用，窗口开着
- Python / uv 满足
- 执行者是 Claude Code、Codex 或 Pi 这类命令行 Agent
- 该执行侧的 Matt Pocock skill 都在
- 目标仓库已经配置，不再需要跑 `setup-matt-pocock-skills`

调用者是否为 Bot 类产品、是否具备 `loop`、Matt Pocock 全套 skill 和 `advisor`，要一并说明。这一项不符合建议时，写明使用体验可能不好，但不因此把设置判为未完成。

任何必需项没通过，就继续引导补齐，并明确说设置还没完成。没有得到用户同意的安装，不要执行。

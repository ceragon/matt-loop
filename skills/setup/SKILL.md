---
name: setup
description: 首次使用 loop 之前运行一次：检查 herdr、Python，以及执行侧是否装了 Matt Pocock 那套 skill；目标仓库还没配置时，再提示跑 setup-matt-pocock-skills。
---

# setup：首次使用前的依赖检查

在第一次使用 `loop` 之前运行一次。之后只有依赖可能缺失、或换了执行侧 agent 时再跑。本 skill 不发送提示词，也不代替 `loop` 走管道。

`loop` 负责把已放行的内容发进 herdr 会话并取回回复全文。它区别于普通管道的地方，是这些调用用来驱动 Matt Pocock 那套工程 skill。没有 herdr，什么都发不了。没有 Matt Pocock 那套 skill，管道仍能发送普通提示词，但失去这套工作流的特色。

缺了什么，先把完整步骤交给用户，得到明确同意后再安装。可以自动完成的安装步骤，同意后可以执行；打开窗口、登录这类步骤留给用户。不要在用户同意前安装或改文件。

## 1. 检查 herdr

`hc` 和 `herdr-app` 是硬依赖。缺了它们，loop 拒绝运行，零发送。

1. 检查 `hc`：`command -v hc`。PATH 很短时再看 `~/.local/bin`。没有 → 把下面的安装步骤交给用户，等他同意。
2. 检查桌面应用：`herdr-app status`，用退出码判断是否在运行。**不要用裸的 `herdr-app` 做探测，它会打开窗口。** 没安装 → 安装步骤见下。已安装但没在运行 → 这是用户步骤：请用户打开 herdr-app、登录，并**保持窗口开着**。命名会话必须在工作区里可见，这是硬要求。

安装 Herdr（交给用户看，同意后再运行）：

- macOS / Linux：

  ```sh
  curl -fsSL https://releases.herdr.dev/app/install.sh | sh
  ```

  安装脚本会校验 sha256。应用在 `~/Applications`，`hc` 在 `~/.local/bin`（确认该目录在 PATH 上）。
- Windows：用同一发布页的 `install.ps1`。

安装后仍由用户打开 herdr-app、登录，并在跑轮次期间保持窗口开着。然后重新检查本节。

## 2. 检查运行环境

检查 `command -v python3`（需要 3.10 或更新）和 `command -v uv`。`python3` 低于 3.10 时，脚本会经 `uv run --no-python-downloads` 自举，所以 `uv` 是自举路径，不是可选项。缺 `python3`、版本低于 3.10、或缺 `uv` → 把安装步骤交给用户，等同意。

把整个 `skills/loop/` 目录放到调用方选用的位置（`SKILL.md`、`REFERENCE.md`、`scripts/` 一起）。只有需要 webhook 唤醒时，才把 `webhook.env` 放到 `scripts/` 旁边并填入自己的值，权限 `chmod 600`。不要提交凭据，也不要读出或复述其中的密钥。

脚本本身零配置，不调模型。没有抽取后端要设置。

## 3. 检查 Matt Pocock 那套 skill

看执行侧 agent 实际读取的 skill 目录，不要只看调用方自己的目录。常见位置：

- Claude Code：`~/.claude/skills/`
- Codex：`~/.codex/skills/`
- Pi：`~/.pi/agent/skills/`

执行侧如果是别的 agent，先确认它从哪里加载 skill，再检查那个目录。

至少确认这些目录存在，并且里面有 `SKILL.md`：

- `ask-matt`：决定下一步用哪个 skill
- `setup-matt-pocock-skills`：给目标仓库配置 issue tracker、triage 标签和领域文档
- `grill-with-docs`、`wayfinder`
- `to-spec`、`to-tickets`
- `implement`、`implement-spec`
- `tdd`、`code-review`、`retro`

缺了哪些，逐项告诉用户，并说明装在哪个执行侧目录。安装来源以用户指定的为准；用户没指定时，问他从哪里安装，不要自行下载，也不要编造安装命令。

这一项缺失不阻止 loop 发送普通提示词。要明确告诉用户：现在它只是普通管道，还没有 Matt Pocock 那套 skill 的特色。

## 4. 检查目标仓库的配置

Matt 的 `setup-matt-pocock-skills` 不负责安装 skill。它在第一次走工程流程之前，给当前仓库配置 issue tracker、triage 标签和领域文档。

看目标仓库是否已有 `docs/agents/issue-tracker.md`，以及 `AGENTS.md` 或 `CLAUDE.md` 里的 `## Agent skills` 段。都没有 → 提示用户：这个仓库还没配置，先跑一次 `setup-matt-pocock-skills`。不要在这一步替用户改目标仓库。

## 5. 汇报

分别说明：

- herdr（`hc`、`herdr-app`）是否可用，窗口是否开着
- Python / uv 是否满足
- 执行侧缺了哪些 Matt Pocock skill；若有缺失，写明现在只是普通管道
- 目标仓库是否还需要跑 `setup-matt-pocock-skills`

没有得到用户同意的安装，不要执行。

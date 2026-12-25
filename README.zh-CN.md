# matt-loop

[English](./README.md) | 简体中文

通过 herdr 管道驱动 [Matt Pocock 的 skill](https://github.com/mattpocock/skills) 的一组 skill。

matt-loop 把用户已放行的提示词发进 herdr 会话，等执行者落定，再取回回复全文。和普通管道相比，它的特点是这些提示词用来调用 Matt Pocock 的工程 skill。没有那套 skill，管道仍能发送普通提示词，但就不再是这套工作流。

管道不决定下一步用哪个 Matt Pocock skill，这件事由 `ask-matt` 判断。`loop` 只负责发送和取回。`advisor` 是调用方和用户讨论返回回复的方式。`setup` 是首次使用前要跑的安装与检查。

## 安装

复制你需要的 skill 目录。每个 skill 目录都要保持完整。

```
skills/setup/      首次使用前的安装与检查
skills/loop/       管道：SKILL.md、REFERENCE.md、scripts/
skills/advisor/    和用户讨论执行者的回复
```

`skills/loop/` 是部署单位。`SKILL.md`、`REFERENCE.md` 和 `scripts/` 要一起复制。

你需要：

- Python 3.10 或更新；`python3` 低于 3.10 时还需要 `uv`
- `hc`，herdr 的命令行工具
- `herdr-app`，跑轮次期间保持打开

没有 herdr，`loop` 什么都发不了。

## 运行 setup

首次使用前，运行一次 [`setup`](./skills/setup/SKILL.md)。

调用者最好是 DS Bot 或 Grok Bot 这类 Bot 产品。执行者必须是 Claude Code、Codex 或 Pi 这类命令行 Agent。setup 先问用户常用的执行者是哪个命令行 Agent，再引导用户或用户的 Agent 安装 Herdr，并把 Matt Pocock 的 skill 装到这个执行者上。只有 Herdr 可用、运行环境就绪、执行者是这类命令行 Agent 且装有 Matt Pocock 的 skill，并且目标仓库不再需要跑 `setup-matt-pocock-skills` 时，setup 才算完成。如果调用者不是 Bot 类产品，或者没有 `loop`、Matt Pocock 的 skill 和 `advisor`，要说明使用体验可能不好。这一项是建议，不单独因此判定 setup 未完成。`setup-matt-pocock-skills` 配置的是 issue tracker、triage 标签和领域文档，它不负责安装 skill。

## 为什么有这些 skill

普通管道只能传递文本。它不说明该跑哪个工程 skill，也不帮助用户决定怎么回复执行者。

- **setup** 在第一轮之前引导安装，并且只在 Herdr、运行环境，以及命令行执行者上的 Matt Pocock skill 都就绪后才算完成。
- **loop** 把每一条已放行的提示词送进 herdr 会话，并把回复原样带回。
- **advisor** 把这条回复变成和用户的讨论：执行者问了什么，执行者推荐什么，调用方推荐什么，以及理由。

## 参考

### setup

- **[setup](./skills/setup/SKILL.md)**：首次使用前运行一次。引导安装 Herdr，以及命令行执行者上的 Matt Pocock skill。必需检查都通过才算完成。调用者最好是 DS Bot 或 Grok Bot 这类 Bot 产品。

### loop

- **[loop](./skills/loop/SKILL.md)**：用户放行后，把提示词发进 herdr 目标会话，并取回回复全文。每一轮回复执行者，都经这条管道推回。

### advisor

- **[advisor](./skills/advisor/SKILL.md)**：执行者回复后，向用户说明问题，给出执行者的推荐和你自己的推荐及理由，再一起定下要发回的内容。

## 仓库结构

```
skills/setup/      首次使用前的安装与检查：herdr、Python 和 Matt Pocock skill
skills/loop/       管道：SKILL.md、REFERENCE.md、scripts/
skills/advisor/    调用方如何和用户讨论执行者的回复
docs/adr/          架构决策记录（中文）
docs/agents/       给 agent 看的 issue tracker 和 triage 约定
GLOSSARY.md        领域词汇（中文）
```

参数约定、结果结构和错误类型在 `skills/loop/SKILL.md` 和 `skills/loop/REFERENCE.md` 里。

## 隐私边界（公开仓库）

- 不要提交真实的密钥或 token、带 token 路径的 webhook URL、机器相关的绝对路径、用户名、主机名或内网 IP。使用占位符（`<USER>`、`<HOST>`、`<KEY>`、`https://example.invalid`）。
- `.loop/` 运行台账和遗留的 `webhook.env` 仍由 Git 忽略。webhook 默认关闭。需要唤醒时，由调用方从 Vault 整组注入凭据，每轮加 `--webhook env`，见[安装说明](skills/setup/SKILL.md)。
- CI 会在每个 pull request 上扫描整个仓库。命中时只报告文件、行号和类别，不报告匹配到的内容，因为 CI 日志也是公开的。

## Issue 和 pull request

Issue 在 GitHub Issues 里；给 agent 看的约定在 `docs/agents/issue-tracker.md`。Issue 模板带有同样的隐私提醒。`main` 受保护：所有变更都通过 pull request 进入。

## 许可证

[MIT](LICENSE)

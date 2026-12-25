# matt-loop

English | [简体中文](./README.zh-CN.md)

Skills that drive [Matt Pocock's skills](https://github.com/mattpocock/skills) through a herdr pipe.

matt-loop sends a prompt the user has approved into a herdr session, waits for the executor to settle, and returns the reply text. Compared with a plain pipe, its point is that those prompts call Matt Pocock's engineering skills. Without that skill set, the pipe can still send ordinary prompts, but it is no longer this workflow.

The pipe does not decide which Matt Pocock skill comes next. `ask-matt` does that. `loop` only sends and retrieves. `advisor` is how the caller discusses the returned reply with the user. `setup` is the check to run before first use.

## Installation

Copy the skill directories you need. Keep each skill directory whole.

```
skills/setup/      first-use check
skills/loop/       the pipe: SKILL.md, REFERENCE.md, scripts/
skills/advisor/    discuss the executor reply with the user
```

`skills/loop/` is the deployment unit. Copy `SKILL.md`, `REFERENCE.md`, and `scripts/` together.

You need:

- Python 3.10+, and `uv` when `python3` is older than 3.10
- `hc`, the herdr CLI
- `herdr-app`, kept open while rounds run

Without herdr, `loop` cannot send anything.

## Run setup

Before the first use, run [`setup`](./skills/setup/SKILL.md) once.

The caller should preferably be a bot product such as DS Bot or Grok Bot. The executor must be a CLI agent such as Claude Code, Codex, or Pi. Setup asks which CLI agent the user commonly uses as the executor, then guides the user or the user's agent to install Herdr and to install Matt Pocock's skills on that executor. Setup is complete only when Herdr is available, the runtime is ready, the executor is such a CLI agent with Matt Pocock's skills, and the target repo no longer needs `setup-matt-pocock-skills`. If the caller is not a bot product, or does not have `loop`, Matt Pocock's skills, and `advisor`, say the experience may be worse. That preference does not by itself make setup incomplete. `setup-matt-pocock-skills` configures the issue tracker, triage labels, and domain docs. It does not install the skills.

## Why these skills exist

A plain pipe can move text. It does not say which engineering skill to run, and it does not help the user decide how to answer the executor.

- **setup** guides installation before the first round, and finishes only when Herdr, the runtime, and Matt Pocock's skills on the CLI executor are in place.
- **loop** carries each approved prompt into the herdr session and brings the reply back unchanged.
- **advisor** turns that reply into a discussion with the user: what the executor asked, what the executor recommends, and what the caller recommends, with the reason.

## Reference

### setup

- **[setup](./skills/setup/SKILL.md)**: Run once before first use. Guides installation of Herdr and of Matt Pocock's skills on the CLI executor. Complete only when the required checks pass. The caller should preferably be a bot product such as DS Bot or Grok Bot.

### loop

- **[loop](./skills/loop/SKILL.md)**: After the user approves, send the prompt into the herdr target session and return the reply text. Each reply to the executor goes back through this pipe.

### advisor

- **[advisor](./skills/advisor/SKILL.md)**: After the executor replies, explain the question to the user, give the executor's recommendation and your own with reasons, and agree on what to send back.

## Repository layout

```
skills/setup/      first-use check: herdr, Python, and Matt Pocock skills
skills/loop/       the pipe: SKILL.md, REFERENCE.md, scripts/
skills/advisor/    how the caller discusses the executor reply with the user
docs/adr/          architecture decision records (in Chinese)
docs/agents/       issue-tracker and triage conventions for agents
GLOSSARY.md        domain vocabulary (in Chinese)
```

The flag contract, result schema, and error kinds live in `skills/loop/SKILL.md` and `skills/loop/REFERENCE.md`.

## Privacy boundaries (public repo)

- Never commit real secrets or tokens, webhook URLs with token paths,
  machine-specific absolute paths, usernames, hostnames, or internal IP
  addresses. Use placeholders (`<USER>`, `<HOST>`, `<KEY>`,
  `https://example.invalid`).
- Runtime ledgers (`.loop/`) and legacy `webhook.env` files remain gitignored.
  Webhooks default to off. To enable one, inject both credentials from the
  caller’s vault and pass `--webhook env` on each invocation. See [setup](skills/setup/SKILL.md).
- CI runs a whole-repo hygiene scan on every pull request. Hits report
  file, line, and category only — never the matched content (CI logs are
  public too).

## Issues and pull requests

Issues live in GitHub Issues; agent-facing conventions are in
`docs/agents/issue-tracker.md`. Issue templates carry the same privacy
reminders. `main` is protected: all changes land through pull requests.

## License

[MIT](LICENSE)

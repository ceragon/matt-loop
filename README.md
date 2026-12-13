# matt-loop

**Loop engineering: one ticket, one loop.** A minimal dispatch loop that drives
terminal-based coding agents ticket by ticket — the end goal is an empty issue
tracker.

## Agent bootstrap checklist (agents: read this first)

First use: run the `setup` skill (`setup/SKILL.md`). It covers this checklist, and also checks that the executor has Matt Pocock's skills. Without those skills the pipe can still send ordinary prompts, but it is no longer this workflow.

An executable decision list for any caller agent picking up this repo. Probe in
order; **when anything is missing, present the full steps to the user and wait
for explicit approval before installing** — scriptable parts may then run
automatically, GUI steps stay with the human. `hc` and `herdr-app` are hard
dependencies: without them the skill refuses to run (zero sends); there is no
degraded round without Herdr.

1. **Probe `hc`** (the herdr CLI): `command -v hc` — also check `~/.local/bin`
   if PATH is minimal. Missing → go to "Installing Herdr" below, present the
   steps, wait for the user's nod.
2. **Probe the desktop app**: `herdr-app status` (exit code tells you whether
   the app is running). **Never invoke bare `herdr-app` as a probe — it opens a
   window.** Not installed → install steps below. Installed but not running →
   this is a human step: ask the user to open herdr-app, log in, and **keep the
   window open** (named sessions must stay visible in the workspace; this is a
   hard invariant, not a preference).
3. **No extraction configuration** (ADR-0027: zero-config is the only path).
   The script makes no model call and no network call except the optional
   webhook. There is nothing to set: no `LOOP_API_*`, no
   `LOOP_EXTRACT_BACKEND`, no `LOOP_LEARNING*`, and no `--extract-timeout` /
   `--pi-model` flags. The delivered `reply` is the verbatim reply text; judging
   what it means is the caller's job (read the reply contract in
   `loop/SKILL.md`).
4. **Obtain and place the whole `loop/` directory** — the deployment unit
   (`SKILL.md`, `REFERENCE.md`, and `scripts/` together). Copy it to a directory
   of your choice and **record that location in your own private persistent
   memory**; the routine, `SKILL.md`, and this repo stay path-free, and command
   templates keep the relative form (`python3 scripts/dispatch.py`).
5. **Probe the runtime dependencies**: `command -v python3` (needs 3.10+) and
   `command -v uv`. Both are prerequisites: when `python3` is older than 3.10,
   the script bootstraps itself through `uv run --no-python-downloads`, so `uv`
   is the bootstrap path, not an optional extra. Missing `python3`, a `python3`
   older than 3.10, or missing `uv` → present install steps and wait for
   approval.
6. **Place `webhook.env` (only for webhook wake-ups)**: copy
   `loop/webhook.env.example` to `webhook.env` **beside `scripts/`** in the
   `loop/` directory, fill in your own values, `chmod 600`. The script reads it
   when the two environment variables are absent; the process environment wins.
   It is gitignored — never commit it.

The full flag contract, result schema, and error kinds live in `loop/SKILL.md`
and `loop/REFERENCE.md` — not repeated here.

## Installing Herdr (present to the user; run only after approval)

Official installer (publicly available; verified at the time of writing with
app 0.1.18 / core 0.1.22):

- **macOS / Linux**:

  ```sh
  curl -fsSL https://releases.herdr.dev/app/install.sh | sh
  ```

  The script verifies sha256 checksums; the app lands in `~/Applications`,
  the `hc` CLI in `~/.local/bin` (make sure that directory is on PATH).
- **Windows**: use `install.ps1` from the same releases page.

Human-only steps after installation (list them for the user, do not pretend to
automate them): open herdr-app, log in, and keep the window open while rounds
run. Then re-run the probe checklist above.

## What this is

One skill directory plus one scripts directory (`loop/scripts/`), the deployment
unit — `dispatch.py` and its sibling modules are synced together as a whole. A
caller agent (any LLM agent that can run shell commands) uses it to:

1. send an explicitly released prompt into a running executor-agent terminal
   session (managed by herdr's `hc` CLI),
2. wait for the turn to settle,
3. read back the recent history, cut the current turn, and strip the echoed
   prompt to produce the **verbatim reply** (the script filters nothing and
   calls no model; figuring out what the reply means is the caller's job),
4. optionally POST a notification projection (derived from `result.json`, byte-identical
   across retries) to a webhook so the caller can be woken up. `result.json` is a
   closed whitelist (delivery facts plus an optional single-string `webhook_error`);
   the ledger is the process audit/review source of truth (paths derive from the
   release id). Callers read `result.json` for delivery facts.

The script does **mechanics only**. Every workflow decision lives in the
caller's prompts; the main program only controls the loop. No wrappers, no
tripwires, no audit logs, no outer polling.

## One round

```
release id + prompt (file or inline `--prompt-text`) + target session (name recommended)
  → prechecks (get-or-create triage, identity, visibility, idle state, session discipline)
  → optional presteps: --launch (create/replace/revive) / --prestep (repeatable literal command)
  → send prompt (never forced)
  → wait for settle → read back → cut turn → strip echo → result JSON
  → ledger entry + optional webhook notification
```

The success notification carries exactly `ok` + `reply`; only abnormal rounds
add `complete: false` + `complete_reason` (`echo_degraded` / `whole_segment` /
`truncated`, absent means complete and clean). Fold-criterion hits are a ledger
diagnostic (`turn_fold_hits`), not a result marker. Error notifications carry
exactly `ok: false` + `error{kind,message,hints}`.

Safety contract highlights:

- A prompt is sent only with a unique, explicit **release id**; one release
  runs exactly one round.
- Session-start skills (e.g. `/wayfinder` for Claude, `$wayfinder` for Codex CLI,
  or `/skill:wayfinder` for pi) require a fresh
  (`turn == 0`, or freshly created/replaced/revived) or explicitly reset session;
  otherwise the round is refused.
- Named sessions are always visible in the herdr-app workspace (adoption is a
  hard invariant; the app must stay open). Occupied names and unrecognized
  foregrounds are reported, never silently taken over. The loop never kills
  sessions **except the explicit ADR-0031 replacement**: a round that passes
  `--launch` against a same-name live session that is `idle`/`done` (with the
  `loop=1` label and a non-empty `status.app`) closes the old terminal, waits
  for `finished`, then recreates it under the same name (program names are never
  compared). Reuse rounds must omit `--launch` (and its paired `--cwd`);
  changing only the working directory still uses the manual close-tab path.
- `blocked` states stop the round and surface to the caller — never swallowed.
- Secrets never appear in stdout, result files, or stderr.

## Repository layout

```
loop/            the skill: SKILL.md, REFERENCE.md, scripts/
setup/           first-use check: herdr, Python, and Matt Pocock skills
advisor/         how the caller discusses the executor reply with the user
docs/adr/        architecture decision records (in Chinese)
docs/agents/     issue-tracker and triage conventions for agents
GLOSSARY.md      domain vocabulary (in Chinese)
```

## Quick start (humans)

Requirements: Python 3.10+, `herdr` (`hc`) managing the executor terminal,
`herdr-app` (the desktop window, kept open — visibility is a hard invariant),
and an executor agent (e.g. `claude`, `pi`, `codex`). **Zero configuration is
the only path**: the script makes no model call and needs no API endpoint,
extraction backend, or learning settings.

1. Put the whole `loop/` directory (the deployment unit) where you like. For
   webhook wake-ups, place and fill in `webhook.env` beside `scripts/` as
   described in bootstrap step 6 above; never commit real credentials.
2. Run one round:

   ```sh
   python3 loop/scripts/dispatch.py \
     --target <session-name-or-terminal> \
     --release-id <unique-id> \
     --prompt-file <path-to-released-prompt.md> \
     --space <workspace-space> \
     --display-name <display-name>   # required on create/revive; optional on reuse
   ```

   `--space` takes a workspace **space name or id** (`sp…`). The space must
   already exist — the loop never creates one, so create it once in herdr-app
   before the first round.

   Use exactly one of `--prompt-file` or `--prompt-text '$implement-spec 182'`.
   When the target must be created or revived (missing/finished/idle shell),
   also pass `--launch "<shell command>" --cwd <dir>`; `--display-name` is
   required on that fresh path. Repeat `--prestep "<slash command>"` for
   pre-steps sent in order before the main task.

   A **reuse round** (continuing the same session) must **not** pass `--launch`
   or `--cwd` — the existing session is reused as-is. A **launch/replace round**
   passes them; if a same-name live session is `idle`/`done`, the loop replaces
   it (this is also how you switch the executor program), otherwise it creates
   or revives as before.

The full flag contract, result schema, and error kinds are documented in
`loop/SKILL.md` and `loop/REFERENCE.md` (in Chinese).

Retired learning data (ADR-0027) is left untouched by the code; delete the
whole directory any time with
`rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/matt-loop/learning/"`.

## Privacy boundaries (public repo)

- Never commit real secrets or tokens, webhook URLs with token paths,
  machine-specific absolute paths, usernames, hostnames, or internal IP
  addresses. Use placeholders (`<USER>`, `<HOST>`, `<KEY>`,
  `https://example.invalid`).
- `.loop/` runtime ledgers and `webhook.env` are gitignored; only
  `webhook.env.example` is tracked.
- CI runs a whole-repo hygiene scan on every pull request. Hits report
  file, line, and category only — never the matched content (CI logs are
  public too).

## Issues and pull requests

Issues live in GitHub Issues; agent-facing conventions are in
`docs/agents/issue-tracker.md`. Issue templates carry the same privacy
reminders. `main` is protected: all changes land through pull requests.

## License

[MIT](LICENSE)

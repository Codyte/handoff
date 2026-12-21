# handoff

Save a compact, high-signal handoff of your current session — goal, state, decisions, next steps,
key files — so you can `/clear` and resume cheaply instead of dragging a huge context forward. A
`SessionStart` hook auto-loads the active handoff on your next session, so after `/clear` you
continue from exactly where you left off.

A dependency-free Python script + [Claude Code](https://claude.com/claude-code) skill (`SKILL.md`).

## Why

Long sessions at large context are the #1 cost driver. `/clear` fixes that but loses the thread.
This removes the downside: it writes a terse, git-versioned resume cue (`standing.md`, `plan.md`,
`active.md`) that the boot hook reads back automatically, so clearing is free.

### `/compact` vs `/handoff`

- **Same thread, same host, same model, lean boot** (e.g., Antigravity, where `/compact <next step>`
  drops `150k–235k → ~30k` and keeps prefix cache warm): use **`/compact <next step>`** around
  `~120k–150k` for `2–4` cycles — lower friction and comparable cost to a fresh tab.
- **Use `/handoff`** whenever state must outlive a single thread: switching hosts (`Claude Code ↔
  Antigravity ↔ Codex`), switching models, ending a work block, maintaining git-versioned
  `standing.md` / `plan.md` (`done when`), working on a heavy boot floor, or after `3–4`
  consecutive compacts (to prevent summary drift). See [`reference.md`](reference.md) for host
  details.

## Requirements

Python 3 (standard library only — no `pip install`).

## Install the hooks (once per machine)

The skill only *writes* handoffs; the hooks are what *read* them back and watch the context.

```
python load_handoff.py --ensure-hook
```

Registers three hooks in `~/.claude/settings.json`, using this machine's own absolute path, and
installs the workers-mode `worker` agent to `~/.claude/agents/worker.md`:

- `SessionStart` (matcher `startup|clear`) — injects the active handoff at startup and after
  `/clear`; on resume/compact the context already carries the thread, so it stays out.
- `UserPromptSubmit --check-context` — the **context checkpoint**: computes when a handoff starts
  paying for itself and stays silent (zero tokens) until it does. Each further turn re-sends
  `ctx - boot` tokens a fresh session would not, so the switch is worth it once
  `handoff cost / saving per turn` turns of work still remain — typically ~2-3 turns at 200k, ~5 at
  120k on opus. A huge context with the goal one turn away → keep going; that is the point. Context,
  model prices and `boot` (this session's own first turn = what a `/clear` really restarts from) come
  from the transcript; only "how many turns remain" is the agent's estimate. Advisory — it never
  blocks a prompt.
- `PostToolUse --check-worker` — the same checkpoint inside a worker subagent; silent on the main
  thread. It tells the worker (no user watches one) to write a track file and stop with PARTIAL.
  A Haiku worker gets the same nudge at 85k, before its 100k price step.

Idempotent: rerunning migrates older installs (adds the matcher, repairs a moved path); no-op if
already correct.

## Usage

The skill drives these, but the script stands alone:

| Command | What it does |
|---------|--------------|
| `load_handoff.py --path` | Print the active handoff file path for the current project |
| `load_handoff.py --plan-path` | Print the plan file path (plan mode; the file need not exist yet) |
| `load_handoff.py --archive` | Move the current active handoff into `archive/` before overwriting; fold fully closed plan sections there |
| `load_handoff.py --boot` | Print the exact boot injection — what hosts without a SessionStart hook (Codex, Cursor, Gemini, Antigravity) run at session start |
| `load_handoff.py --lint` | Check the active handoff: size vs the boot budget, missing sections, `HEAD:`, Session feedback, Briefing, read-only First call |
| `load_handoff.py --tick <id> <evidence>` / `--drop <id> <reason>` | Close a plan step as done (`[x]`) or dropped (`[-]`) |
| `load_handoff.py --open` | Show Next steps + Open/blockers of the active handoff (the live TODO) |
| `load_handoff.py --history` | Chronological digest of every archived handoff |
| `load_handoff.py --grep <term>` | `standing.md` (labelled LIVE) + archived handoffs mentioning `<term>`, with date + matching lines |
| `load_handoff.py --context` | Context size, measured boot context, $/turn wasted, and the handoff breakeven in turns |
| `load_handoff.py --spawn` | Open a new Claude Code session here, booted on the handoff (what `/handoff -f` calls). In the VS Code extension it prints the `Ctrl+Shift+P` > *New Conversation* keystroke instead — a console session there would be a different UI |

## Where files live

Automatic, derived from the current directory so the skill and hook always agree:

- **Inside a git repo** → `<repo>/.handoff/active.md`, versioned with the project (commit it so
  handoffs travel with the code).
- **Outside any repo** → `~/.claude/handoff/` (per machine).

Only the single active handoff is auto-loaded at boot. Past handoffs accumulate in `archive/`, read
on demand, never injected — so full history costs zero boot tokens. Prune old archive files freely.

### Levels

`.handoff/` holds injected files with different lifecycles:

- **`standing.md`** (level 0) — the project's persistent constraints. Edited in place, never
  rewritten by a handoff, never archived, injected even when there is no active handoff. A
  constraint therefore cannot be silently reworded or dropped by a copy-forward. Prune it: every
  line is re-sent on every turn of every future session (cap 4.5 KB / 30 lines; `--archive` nudges past it).
- **`plan.md`** (level 0.5, optional — `/handoff plan`) — a sequence that outlives the session, as a
  checklist whose steps each carry a verifiable `done when` plus the evidence that closed them.
  Edited one step at a time, injected **only while a step is open**, folded into the archive once
  the last one closes. No plan file → the skill behaves exactly as before.
- **`active.md`** (level 1) — the session that just ended. Overwritten each handoff, archived first.

**Boot budget.** The harness turns a SessionStart output over ~15.9 KB into a 2 KB preview, so
the whole injection is held to 14 KB (9 KB under Antigravity; `HANDOFF_BOOT_BUDGET` overrides):
NAV headers are stripped, the plan shows open steps only and degrades to one line per step, and a
`**Drift:**` line lists commits made after the handoff's recorded `HEAD`.

**Other hosts.** Claude Code and Antigravity auto-inject via `SessionStart` hooks (`--init` wires
both). Codex, Cursor and Gemini CLI have no `SessionStart` hook: a global or per-repo rule runs
`load_handoff.py --boot` at session start (see `SKILL.md` § Any agent host).

## Documentation

[`SKILL.md`](SKILL.md) — full spec: the handoff format, the archive/navigate commands, and the
boot-hook details; [`reference.md`](reference.md) holds the on-demand sections (context checkpoint,
split mode, history, notes). [`workers.md`](workers.md) — `/handoff workers`: a master session
runs `plan.md` through long-running worker subagents. Workers default to Sonnet. The master routes
scoped lanes to Haiku and live or ambiguous work to Opus, ranked by cost per success (§ Pick the model).
[`scripts/session_stats.py`](scripts/session_stats.py) — token profile of sessions and their
workers from the transcripts (boot, mean/peak context, total processed): measures whether a run
paid off. [`scripts/merge_lane.py`](scripts/merge_lane.py) — the master closes an offline lane in
one call: rebase if main moved, diff sanity, `--ff-only`, check, junction-safe worktree removal,
plan tick (`load_handoff.py --tick`), push.

## License

[MIT](LICENSE)

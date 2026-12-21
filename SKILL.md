---
name: handoff
description: Save a compact handoff of the current session (goal, state, decisions, session feedback, next steps, key files) so you can /clear and resume cheaply, AND navigate past handoffs. The SessionStart hook (or `load_handoff.py --boot` on hosts without hooks) auto-loads the active one on the next session. Use when switching tasks, before /clear, when context grows large (over ~150k tokens), when the user says "handoff"/"save state"/"/handoff", OR when the user asks what's still pending/open from before, to see handoff history, or to find something from a past session. Also writes a split handoff (router + one track file per agent) when the work is to continue on two agents running in parallel. With the `plan` argument (`/handoff plan`) it additionally opens an optional multi-session plan file whose steps each carry a verifiable "done when", so resuming means checking conditions instead of re-deriving what is already finished.
---

<!-- ====================== BEGIN NAV INDEX ====================== -->
<!-- NAV INDEX — auto-generated symbol map (refresh via the navindex skill: https://github.com/Codyte/navindex) -->
<!--   L17     1.5K  /handoff — save session state so `/clear` is free -->
<!--   L41     704B  Any agent host -->
<!--   L52     2.8K  Steps -->
<!--   L88     3.0K  Format (per-host cap — a briefing, not a log) -->
<!--   L149    1.8K  Levels: `standing.md` · `plan.md` · `inbox/` · `active.md` -->
<!--   L166    1.1K  Plan mode — `/handoff plan` -->
<!--   L188    261B  On demand — `reference.md` -->
<!-- ======================= END NAV INDEX ======================= -->

# /handoff — save session state so `/clear` is free

`/clear` cuts the cost of a long session but loses the thread. This skill writes a git-versioned
briefing (`standing.md`, `plan.md`, `active.md`) that the next session boots on automatically, with
no rediscovery.

**`/compact` vs `/handoff` (when to use which):**
- **Same thread, same host, same model, lean boot** (e.g., Antigravity, where `/compact <next step>`
  collapses `150k–235k → ~30k` near fresh-boot size and keeps prefix cache warm): prefer
  **`/compact <next step>`** around `~120k–150k` for `2–4` cycles.
- **Use `/handoff`** for cross-host / cross-machine resumes (`Claude Code ↔ Antigravity ↔ Codex`),
  model switches (`> 50k` cache bust), end-of-block persistence (`standing.md` / `plan.md`), heavy
  boot floors where `/compact` recovers little, or after `3–4` consecutive compacts (summary drift).
  Details and host measurements: [`reference.md`](reference.md) § `/compact` vs `/handoff`.

**Argument `init` (`/handoff init`)**: run `python ~/.agents/skills/handoff/load_handoff.py --init`
(or `--check` for read-only) to configure every detected agent host on this machine (Claude Code
hooks + worker agent, Antigravity `SessionStart` in `~/.gemini/config/hooks.json`, Codex rule +
skill junctions).

**Argument `workers`** (old name `orchestrate`): read [`workers.md`](workers.md) and follow it;
nothing else here is part of the master loop. Navigation: `~/.agents/skills/navindex`
([Codyte/navindex](https://github.com/Codyte/navindex.git)); without it, write `path:line`.

## Any agent host

Scripts are plain Python at `~/.agents/skills/handoff/` (`$H` below). Only the boot differs:
Claude Code and Antigravity inject it automatically from their `SessionStart` hook
(`~/.claude/settings.json` / `~/.gemini/config/hooks.json`); Codex, Cursor and Gemini CLI carry a
rule that runs `python $H/load_handoff.py --boot` at session start (global `~/.codex/AGENTS.md`,
per-repo `.cursor/rules/handoff.mdc` — never the shipped `AGENTS.md`). Run
`python $H/load_handoff.py --init` once per machine to wire all detected hosts idempotently.
`--boot` prints exactly what the hook injects. Write the handoff host-neutral:
commands that run in bash and pwsh, no tool another host lacks.

## Steps

0. **Once per machine (`/handoff init`):** `python $H/load_handoff.py --init` (idempotent; wires
   all detected hosts — Claude Code `SessionStart`/`UserPromptSubmit`/`PostToolUse` + `worker`
   agent, Antigravity `SessionStart` in `~/.gemini/config/hooks.json`, and Codex bootstrap rule +
   skill junctions; `--check` for read-only).
1. `python $H/load_handoff.py --path` → the active file.
2. `python $H/load_handoff.py --archive` → moves the outgoing handoff to `archive/`, folds fully
   closed plan sections there, and prints a prune nudge if `standing.md` is over its cap (act on
   it). **If it prints `.handoff/review.md`, run that checklist now**, before step 3.
3. **Harvest session feedback & interview your successor.**
   - **Mandatory — Session feedback:** scan every user message from this session for corrections,
     preferences, rejections, scope/priority/style adjustments, or explicit rules. Record each one
     in `## Session feedback` with how it was applied. Promote durable rules right now (project-wide
     → `standing.md` or `AGENTS.md`; cross-project user preference → host memory) and tag the bullet
     `(promoted -> standing.md|memory)`. Never skip this section: write `- None this session.` only
     if the user gave zero feedback.
   - **Interview your successor:** picture the next agent right after boot and its first `onecall`
     sweep, about to start step 1. List every question it would ask before acting: where is X,
     which call works, what was tried, what is unverified, what must not be touched. Each answer you
     hold goes into `## Briefing`, checked, with `path:line`. Only what changes by itself (git, a
     running process, a live app) becomes a piece of `## First call`. Goal: the successor's first
     edit needs no rediscovery.
4. **Write** the active file in the format below. English for agent-facing files; literal names,
   paths and quoted output stay as they are. Update `plan.md` in the same breath (`--tick` /
   `--drop`). Also sync **`.handoff/inbox/`**: delete any local inbox `.md` completed in this
   session, and if this session shipped a cross-CLI improvement (feedback, licensing, packaging,
   CLI UX), drop one short `<YYYY-MM-DD>-<slug>.md` file into each sibling CLI's `.handoff/inbox/`
   so their next boot surfaces it automatically. Two agents in parallel → **Split mode** in
   `reference.md`.
5. **`python $H/load_handoff.py --lint`** and fix what it reports: size, missing sections, no
   `HEAD:`, template-only Briefing or Session feedback, a write in First call.
6. Tell the user it is saved and they can `/clear`, with the **effort recommendation** for step 1
   and the model in use (the resume inherits it). `/handoff -f` also runs `--spawn`: a new Claude
   Code session here (in VS Code it prints the *New Conversation* keystroke instead).

## Format (per-host cap — a briefing, not a log)

Boot budgets are **modular per host** (`load_handoff.py --hosts`): `antigravity` (`9 KB` boot / `8 KB` active), `claude-hook` (`14 KB` / `8 KB`, under the ~15.9 KB `SessionStart` wall), and `claude` / `codex` / `cursor` / `gemini` shell `--boot` (`24 KB` / `14 KB`, matching `onecall`'s ~25 KB cap). Override per machine via `~/.handoff-hosts.json` (or `hosts.json` beside `load_handoff.py`), `HANDOFF_HOST` / `HANDOFF_BOOT_BUDGET`, or `--host <name>` / `--budget <bytes>`. Spend bytes on `## Briefing`; cut narrative first; overflow goes into a file named in `## Key files`.

```markdown
# Handoff · <project> · <date>

## Goal
<objective, 1-2 lines>

## State
- HEAD: `<short sha>` <!-- the boot prints a Drift line when commits land after it -->
- Live state: <what the resume inherits but cannot see: open app/project, running process, device
  or account in a non-default mode, data already written. Check before omitting>
- Done / In progress: <exactly where it stopped>

## Decisions (and why)
- <decision> — <reason>
- <tried and rejected> — <why it failed; a rejected path is worth as much as a chosen one>

## Session feedback
- <user correction, preference, rejection, or steering from this session> — <applied / promoted -> standing.md|memory>
- (required: list every user feedback from the session; write `- None this session.` only if truly none)

## Next steps (ordered)
1. <next concrete action>

## Briefing (step 1)
- Facts: <true, with `path:line`; quote the exact lines step 1 edits>
- Flow: <who calls what, end to end; every caller of the edited function>
- Works: <the exact command that succeeded, with its key output>
- Traps: <what cost a retry here, and how to avoid it>
- Unverified: <assumptions not checked, marked as such>

## Key files
- <path:line, URL, doc> — <what is there>; the `__navi__.md` of each folder step 1 touches

## First call
<one read-only command, built the `onecall` way: labelled pieces joined with `;`, each bounded,
sliced by text marker. Only what changes by itself; nothing the boot injected; no build, deploy or
write. Cap: ~25 KB Claude Code / Codex, ~9 KB Antigravity>

## Open / blockers
- <questions or blockers>

## Skills
- <skill step 1 needs>   - -<name> removes a machine default

## Effort
<low|medium|high> for step 1 — <reason>. Raise if <trigger>.
```

**Effort rules.** Judge step 1, not the session that ended. Lowest rung that plausibly works:
mechanical or documented → low; normal implementation → medium; only real unknowns (API against
its docs, irreversible change, open design choice) → high. Comprehension is the floor: low still
reads the flow and every caller. Name the escalation trigger. Say when builds, network or a device
are the bottleneck, so more thinking buys nothing. Split mode: one line per track.

**Skills section.** One bullet per skill the saved work needs; keep it small (each adds boot
cost). The boot cue is conditional: an unrelated new request is not forced onto those skills.

## Levels: `standing.md` · `plan.md` · `inbox/` · `active.md`

- **`.handoff/inbox/*.md` (level 0.75, optional):** cross-CLI mirrored pendencies (one short `.md` file per item, zero merge conflicts). `load_handoff.py --boot` injects a 1-line summary per file when non-empty (0 bytes when empty). **Ownership rule:** any agent may *drop* a new `<YYYY-MM-DD>-<slug>.md` into a sibling repo's `.handoff/inbox/` (never editing/deleting existing files there); **only the agent working inside that repo itself** may apply and delete files from its own `.handoff/inbox/`.
- **`.handoff/watch.txt` (level 0.75b, optional):** one `<glob> | <note>` per line, globs relative to the repo root. `--boot` counts matches live and prints one line per non-empty glob (0 bytes when none), so local gitignored queues (incoming reports, an unsent draft) surface at boot without a copy that goes stale. Declarative: the boot never runs repo code.

| | `standing.md` (level 0) | `plan.md` (level 0.5, optional) | `active.md` (level 1) |
|---|---|---|---|
| Scope | the project, all sessions | one undertaking, N sessions | the session that ended |
| Written | one entry at a time, when a verdict changes | one step at a time | overwritten each handoff |
| Archived | never (git keeps retired entries) | closed `# ` sections, on `--archive` | every handoff |
| At boot | always, cap 4.5 KB / 30 lines | open steps only, degrades to fit | always, cap 8 KB |

**standing.md** holds only verdicts that still bind future work: a floor not to cross, an approach
rejected with a measurement, a trap that will bite again. Narrative is level 1. Retire executed
decisions and entries another file already owns (CLAUDE.md, AGENTS.md); say so in `## Decisions`.
Facts about the user and cross-project preferences belong in the host's memory, not here.

## Plan mode — `/handoff plan`

For a sequence that outlives the session. `/handoff plan` creates `.handoff/plan.md`
(`--plan-path`); every later `/handoff` updates it.

```markdown
# Plan · <undertaking> · opened <date>
Gate: `<command whose exit 0 is acceptance>`   (optional)
- [x] 1. <step> — done when: <condition someone else could check>
      evidence: <what closed it, dated>
- [-] 2. <step> — done when: <condition>
      dropped: <why: parked, obsolete, superseded>
- [ ] 3. <step> — done when: <condition>
```

- **`done when` is a checkable condition**, never the step restated; resuming means checking it.
- **Close with the script, never rewrite the file:** `--tick <id> "<evidence>"` (`[x]`) or
  `--drop <id> "<reason>"` (`[-]`, closed, never injected). Ids match `6.`, `11b.`, `**Step 18 —`.
- **Check the first open step's `done when` before doing it**: another session may have met it.
- One file may hold several `# ` undertakings; `--archive` moves each fully closed one out.
- Don't open a plan for one session's work or for a list without conditions (`## Next steps`).

## On demand — `reference.md`

Context checkpoint, `--context`, and `/compact` vs `/handoff` · Split mode · history (`--open`,
`--history`, `--grep`) · notes (file locations, `review.md`, new machine) · `workers.md` (master
loop, lanes, `merge_lane.py`).

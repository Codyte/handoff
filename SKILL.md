---
name: handoff
description: Save a compact handoff of the current session (goal, state, decisions, next steps, key files) so you can /clear and resume cheaply, AND navigate past handoffs. The SessionStart hook auto-loads the active one on the next session. Use when switching tasks, before /clear, when context grows large (over ~150k tokens), when the user says "handoff"/"save state"/"/handoff", OR when the user asks what's still pending/open from before, to see handoff history, or to find something from a past session. Also writes a split handoff (router + one track file per agent) when the work is to continue on two agents running in parallel. With the `plan` argument (`/handoff plan`) it additionally opens an optional multi-session plan file whose steps each carry a verifiable "done when", so resuming means checking conditions instead of re-deriving what is already finished.
---

<!-- ====================== BEGIN NAV INDEX ====================== -->
<!-- NAV INDEX — auto-generated symbol map (refresh via the navindex skill: https://github.com/Codyte/navindex) -->
<!--   L19     534B  /handoff — save session state so `/clear` is free -->
<!--   L28     223B  Companion skill: navindex -->
<!--   L33     5.5K  Steps -->
<!--   L106    3.6K  Format (≤ 8 KB, checked by `--lint` — a briefing, not a log) -->
<!--   L181    2.5K  Levels: `standing.md` (persistent) · `plan.md` (optional) · `active.md` (this session) -->
<!--   L219    3.2K  Plan mode — `/handoff plan` (optional) -->
<!--   L274    838B  Skills for the next session (always write this section) -->
<!--   L287    2.0K  Effort recommendation -->
<!--   L317    634B  On demand — `reference.md` (read only the section you need) -->
<!-- ======================= END NAV INDEX ======================= -->

# /handoff — save session state so `/clear` is free

Long sessions at large context are the #1 cost driver. `/clear` fixes that but loses the thread —
this skill removes that downside: it writes a terse resume cue that the **SessionStart hook auto-loads**
on the next session, so after `/clear` you continue from exactly where you left off.

**Argument `workers`** (old name `orchestrate`, same mode; start or resume a master): read [`workers.md`](workers.md)
and follow it; nothing else in this file is part of the master loop.

## Companion skill: navindex

`~/.agents/skills/navindex` ([Codyte/navindex](https://github.com/Codyte/navindex.git)); clone it
there if missing. No navindex → write direct `path:line` references instead of folder maps.

## Steps

**Any agent host.** The scripts are plain Python; only the automatic boot is host-specific.
Claude Code gets it from the `SessionStart` hook (step 0). Codex, Cursor, Gemini CLI and
Antigravity have no such hook: their project instructions (`AGENTS.md`, `GEMINI.md`, a Cursor rule)
carry one line — *at session start run `python ~/.agents/skills/handoff/load_handoff.py --boot` and
treat its output as the handoff*. `--boot` prints exactly what the hook injects, sized to the host
(9 KB budget when `ANTIGRAVITY_*` is set; `HANDOFF_BOOT_BUDGET` overrides). Write the handoff
host-neutral: no tool names a different host lacks, commands runnable in both bash and pwsh.

0. **Claude Code only — ensure the hooks are installed** (makes the skill self-sufficient on a fresh machine —
   the skill only *writes*; the hooks are what *read* the handoff back and watch the context):
   ```
   python "$HOME/.agents/skills/handoff/load_handoff.py" --ensure-hook
   ```
   Idempotent: registers the hooks in `~/.claude/settings.json` only if missing, using this
   machine's own absolute path. `SessionStart` (matcher `startup|clear`) injects the handoff at
   boot — on resume/compact the context already carries the thread, so injecting there would waste
   tokens. `UserPromptSubmit --check-context` is the context checkpoint below;
   `PostToolUse --check-worker` is its twin inside workers-mode workers, and the `worker` agent
   is installed to `~/.claude/agents/`. Older installs are migrated in place. No-op if already correct.
1. Get the target path (keeps skill + hook in sync):
   ```
   python "$HOME/.agents/skills/handoff/load_handoff.py" --path
   ```
   (On Windows the same works via Git Bash; or use the printed absolute path directly.)
2. **Archive the outgoing handoff** (chronological history) before overwriting:
   ```
   python "$HOME/.agents/skills/handoff/load_handoff.py" --archive
   ```
   Moves the current active handoff (if non-empty) to `handoff/archive/<project>/<timestamp>.md`.
   The archive is **on-demand only** — the hook never loads it, so boot stays lean.
   This step also **lifts a legacy `## Standing decisions` section out into `standing.md`** the
   first time it runs on an old handoff, and prints a prune nudge if `standing.md` is over its cap
   — act on both before writing the new file (see **Levels** below). An unfinished `plan.md` is
   left alone; a fully closed one is folded into the archive and cleared.
   **If the project has `.handoff/review.md`, `--archive` prints it: run it now, before step 3,**
   and write its result where it says. It is the project's own end-of-session checklist (tia:
   harvest the session's CLI friction from telemetry and fix what is cheap), so each handoff
   improves the project instead of only summarizing it. Never injected at boot; absent → no-op.
3. **Interview your successor first.** Picture the next agent right after its boot and its first
   `onecall` sweep, about to start step 1. Write down every question it would ask before acting —
   where is X, which call works, what was tried, what is still unverified, what must not be
   touched. Each answer you already hold goes into `## Briefing`, already checked and with its
   `path:line`. Only what changes by itself (git, a running process, a live app) becomes a piece
   of `## First call`. The goal: the successor's first edit needs no rediscovery. Then **write**
   the active file (path from step 1) with the sections below — no transcript, no narrative of how
   you got there. Overwrite it (idempotent; one active handoff per project). **Then run
   `load_handoff.py --lint`**: it prints the size against the boot budget and missing sections. Splitting the work
   across two agents that run at the same time → see **Split mode** in `reference.md`.
   Write agent-facing handoff files in English (`active.md`, `standing.md`, `plan.md`, and track
   files), unless the user explicitly requests another language for those files. Preserve literal
   names, paths, commands, quoted output, and existing historical archives. Reply to the user in
   their language. This applies to new text; do not rewrite unrelated standing decisions.
   If `.handoff/plan.md` exists, **update it in the same breath** — tick the steps this session
   closed, each with the evidence that closed it. See **Plan mode** below; `/handoff plan` is what
   creates it in the first place.
4. Tell the user it's saved and they can now `/clear`; the next session resumes automatically.
   With **`/handoff -f`** (fast handoff), also run
   ```
   python "$HOME/.agents/skills/handoff/load_handoff.py" --spawn
   ```
   after writing the file: it opens a new Claude Code session in this same directory, which boots
   with the handoff via the `SessionStart` hook. Then tell the user to `/clear` or close this one —
   a skill cannot invoke the harness's own commands, so ending the old session stays manual; `-f`
   only removes the "start the next one and wait for it to load" half. Skip `-f` when the work is
   not actually continuing right now (nothing to resume into).
   **In the VS Code extension** (`CLAUDE_CODE_ENTRYPOINT=claude-vscode`) a spawned console would be
   a different UI, and VS Code cannot fire an extension command from outside — so `--spawn` prints
   the keystroke instead (`Ctrl+Shift+P` > *Claude Code: New Conversation*). Relay it as-is.
5. **Close with an effort recommendation** for step 1 of *Next steps* — see below. Name the model
   actually in use (the resume session inherits it), so the user can dial it before continuing.

## Format (≤ 8 KB, checked by `--lint` — a briefing, not a log)

The harness drops a SessionStart output past ~15.9 KB to a 2 KB preview, so the boot injection
(standing + open plan steps + this file) is held to 14 KB. Spend the bytes on `## Briefing`; cut
narrative first. Detail that does not fit goes into a file named in `## Key files`.

```markdown
# Handoff · <project> · <date>

## Goal
<the current objective in 1-2 lines>

## State
- HEAD: <`git rev-parse --short HEAD` at write time — on resume, compare against the current one
  to detect drift; omit outside a repo>
- Live state: <anything the resume inherits but cannot see: which app/file/project is open, what is
  running or deployed, a device or account left in a non-default mode, data already written.
  Skip the line when there is none — but check first; this is the state no diff records>
- Done: <what's finished>
- In progress: <what's mid-flight, and exactly where>

## Decisions (and why)
- <decision> — <reason>
- <what was tried and rejected — with the reason it failed. Without this the resume re-walks dead
  ends at full price; a rejected path is worth as much as a chosen one>

## Next steps (ordered)
1. <next concrete action>
2. ...

## Briefing (step 1)
<the answers from the successor interview, for step 1 only, each one already verified:>
- Facts: <what is true, with `path:line`; quote the exact lines when step 1 edits them>
- Flow: <who calls what, end to end, for the code step 1 touches — every caller of the edited function>
- Works: <the exact command or call that succeeded, with its key output>
- Traps: <what cost a retry this session and how to avoid it>
- Unverified: <assumptions not checked yet, marked as such — never let a guess read as a fact>

## Key files
- <path:line — or URL, doc, ticket, dataset, sheet: whatever the work actually lives in> — <what's there>
- <the `__navi__.md` of each folder the next steps touch — one read orients the resuming session
  instead of a blind grep sweep; regenerate it first if this session moved symbols around>

## First call
<one read-only shell command that re-orients this project in a single call: the few things step 1
actually needs — git state, the open plan step, the file it edits — joined with `;` and labelled.
The resuming session runs this before anything else. Omit the section when the project has no real
orientation sweep>

## Open / blockers
- <questions or blockers, if any>

## Skills
- <skill name step 1 needs — auto-injected next session AND named back in the resume cue>
- -<name> <— a leading dash removes a machine default instead of adding one>

## Effort
<low|medium|high> for step 1 — <reason>. Raise if <trigger>.
```

### `## First call` — the resume sweep is one command, not ten

The successor's orientation sweep (git state, the open plan step, the file step 1 edits) is where a
resume gives back what `/clear` saved: ten calls re-send the window ten times. Write it as one
read-only command, built by the `onecall` method (labelled pieces joined with `;`, each bounded,
slice by text marker, never by line number). Rules specific to the handoff:

- **Only what changes by itself.** A fact you already know goes into `## Briefing`, not into a
  command the successor must run to learn it again.
- **Nothing the boot already injected** (`active.md`, `standing.md`, the open plan steps).
- **Read-only, real paths, runnable verbatim.** No build, deploy or write verb: it runs before the
  agent has read the constraints.
- **Bound to the host's cap**: ~25 KB in Claude Code and Codex, ~9 KB in Antigravity
  (`run_command`). A piece of unknown size gets `head -c 400`.

## Levels: `standing.md` (persistent) · `plan.md` (optional) · `active.md` (this session)

Files in `.handoff/`, injected at boot, with different lifecycles:

| | `standing.md` — **level 0** | `plan.md` — **level 0.5**, optional | `active.md` — **level 1** |
|---|---|---|---|
| Scope | the project, across all sessions | one undertaking, across N sessions | the session that just ended |
| Written | **edited in place**, only when a verdict changes | **edited in place**, one step at a time | overwritten every handoff |
| Archived | never — it *is* the carry-forward | when the last step closes | yes, on every handoff |
| Injected | always | **only while a step is open** | always |

Level 0 holds only verdicts that **still constrain future work**: a floor not to cross, an approach
already rejected with a measurement behind it, a rule about where fixes go, a trap in the
environment that will bite again. Everything narrative — what happened, what shipped, what's next —
is level 1.

**Never rewrite `standing.md` wholesale.** Use `Edit` to add one entry or retire one entry; a `Write`
of the whole file is exactly the reword-and-drift this split exists to prevent. When you retire an
entry, say so in that session's `## Decisions`, so the reversal is visible instead of silent.

**Prune it.** Every line is re-sent on every turn of every future session, and boot is the floor
`/clear` lands on — an ever-growing level 0 eats the saving this skill exists to produce. Cap is
~30 non-empty lines (`STANDING_CAP`); `--archive` prints a nudge past it. An executed decision is
history, not a constraint — drop it: retiring is safe because the entry survives in git
(`git log -p .handoff/standing.md`), and the session that took it is in `archive/`, reachable with
`--grep <term>`. Do not paste past decisions here in bulk: a dump of every decision ever made is
larger than the context it was meant to save.

**Don't duplicate the machine's memory store.** `~/.claude/.../memory/` holds who the user is and
cross-project preferences. `standing.md` holds constraints on *this repo's* work, and is versioned
with it, so a clone carries them. If a fact fits both, it belongs in memory, not here.

A project with no constraints yet has no `standing.md` — that's normal; create it the first time a
verdict actually binds future work.

A handoff with a `## Standing decisions` section is the retired format: `standing.md` wins,
`--archive` lifts the section out, and the section never appears in a handoff you write.

## Plan mode — `/handoff plan` (optional)

`## Next steps` is one session's slice of the work. When the work is a **sequence that outlives the
session** — a migration, a phased build-out, a documented procedure run N times — the slice keeps
losing the frame: each resume re-derives which steps are already satisfied, and re-derivation is
where drift enters. Plan mode adds the frame as its own file.

**`/handoff plan` creates or reopens `.handoff/plan.md`.** From then on every `/handoff` updates it,
argument or not — a plan that only moves when someone remembers the magic word is worse than none.
Get the path with `load_handoff.py --plan-path`.

**The format is a checklist whose steps carry a verifiable condition, not a description:**

```markdown
# Plan · <undertaking> · opened <date>

Gate: `<command whose exit 0 is the acceptance>`     <- optional, one line
Recipe: `<path to the reusable procedure, if the plan is an instance of one>`

- [x] 1. <step> — done when: <condition someone else could check>
      evidence: <what actually closed it, with a date or a command output>
- [ ] 2. <step> — done when: <condition>
- [ ] 3. <step> — done when: <condition>
```

Three properties earn the extra file, and each one is a rule:

1. **`done when` is a condition, never a restatement of the step.** "done when: rebuild ALL PASS"
   works; "done when: the verbs are written" is the step again and checks nothing. This is what
   makes resuming idempotent — you *check* your way back to the frontier instead of re-reading.
2. **A closed step keeps its evidence and stays visible.** That is what stops the next session
   redoing it. Deleting done steps throws away the only proof the plan converged.
3. **Edit, never rewrite.** Close a step with `load_handoff.py --tick <step> "<evidence>"`, which
   flips `[ ]` to `[x]` and adds the evidence line in one call —
   same reason `standing.md` is never rewritten whole: a wholesale rewrite is where a `done when`
   quietly turns back into prose.

**Resuming:** the boot injection points at the first open step. Check its `done when` *before*
doing it — another session, or another machine, may already have satisfied it.

**Boot shows open steps only**, under their `# ` heading, and degrades to one line per
step to fit the budget. `--archive` moves every `# ` section whose steps are all closed into the
archive, so one plan file can host several undertakings without growing at boot.

**Cost is self-limiting.** The plan is injected only while some step is `[ ]`; a fully ticked plan
stops being injected from that turn on, and the next `--archive` folds it into the archived handoff
and clears the file. No plan.md at all → nothing about the skill changes.

**Don't open a plan** for work that fits one session, for a list with no verifiable conditions (that
is `## Next steps`, and it is fine), or for a standing rule (`standing.md`). And don't restate the
plan's steps in the handoff: the plan owns the sequence, `## Next steps` owns this session's slice
of it — usually one line pointing at the current step.

**`/handoff workers`** runs the open plan with long-running `worker` subagents under one master session: read [`workers.md`](workers.md) and follow it.

## Skills for the next session (always write this section)

Write one bullet per instruction or skill that the saved work actually needs next. A bare name
(`navindex`) or full path is allowed; `- -caveman` removes a machine default where that integration
supports defaults. Keep the list small: skill metadata and any loaded instruction add recurring
context cost.

The resume cue is deliberately conditional. It tells the next agent to load missing instructions
when it continues the saved handoff, but it does not claim that every client already injected the
full skill body. If the latest user request is unrelated to the saved work, those handoff-specific
skills must not be forced onto it. Claude Code may resolve this section through `session_inject.py`; other hosts load
the named skill from their own catalogue or read its path.

## Effort recommendation

Reasoning is the one cost `/clear` does **not** cut: a fresh session with a heavy default burns
thinking on work that doesn't need it. Say it in **both** places — they do different jobs:

- **In the file** (`## Effort`, one line). Survives the `/clear`; the resuming session reads it and
  can hold itself to that depth even if the harness level was never touched.
- **In the closing message**, naming the model actually in use (the resume inherits it). Only the
  user can dial the harness setting, and only before they continue — so it has to be said out loud,
  not just filed.

Rules:
- **Judge step 1 of Next steps, not the session that just ended.** A hard debugging session often
  hands off to mechanical work, and vice versa.
- **Lowest rung that plausibly works.** Mechanical edits, applying a decision already taken, running
  a documented sequence, flattening output → low. Normal implementation with edge cases → medium.
  Only genuine unknowns earn high: an API behaving against its docs, irreversible or
  wide-blast-radius changes, a design choice not yet made.
- **The floor is comprehension, never the diff.** Low effort must still buy reading the flow the
  change touches and every caller of what it edits. If step 1 touches something widely called,
  medium — "it's one line" is not a reason to go lower. Cheap thinking is fine; cheap *reading* is
  how a confident wrong fix ships.
- **Name the escalation trigger**, so the next session can raise it mid-flight instead of paying up
  front: "high if X's error contradicts its docs".
- **Say when reasoning isn't the bottleneck at all** — if the loop is dominated by builds, network,
  a device, or a slow test suite, more thinking buys nothing. Say so in the same line.
- **Write the file in English and the closing message in the user's language**, unless the user
  explicitly requests another language for the file.
- Split mode → one recommendation per track, since the tracks rarely need the same level.

## On demand — `reference.md` (read only the section you need)
- **Context checkpoint**: how the `UserPromptSubmit` hook computes the handoff breakeven;
  `load_handoff.py --context` prints it by hand.
- **Split mode**: two agents at once (router `active.md` + `trackN.md`, one owner per exclusive
  resource, the closing protocol).
- **Navigate the history**: `--open` (live TODO), `--history` (digest of archived handoffs),
  `--grep <term>` (standing.md + archive).
- **Notes**: where the files live, the archive, `review.md`, a new machine, no secrets.
- **Workers**: `workers.md` (master loop, lanes, `scripts/merge_lane.py`).

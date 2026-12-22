<!-- ====================== BEGIN NAV INDEX ====================== -->
<!-- NAV INDEX — auto-generated symbol map (refresh via the navindex skill: https://github.com/Codyte/navindex) -->
<!--   L18     898B  Workers mode — `/handoff workers` -->
<!--   L33     984B  Prerequisites (check once, at the first boot) -->
<!--   L45      11K  The master loop -->
<!--   L159   1000B  While a worker runs — map the next steps (user ruling 2026-12-22) -->
<!--   L172    2.4K  Reuse — a related step goes to the warm worker (user ruling 2026-10-16) -->
<!--   L205    2.0K  Concurrency — lanes -->
<!--   L229    6.1K  agy backend: every agent (user rulings 2026-11-26, 2026-11-30) -->
<!--   L308    3.1K  Two-tier masters — M1 / M2 / agy (user ruling 2026-11-30) -->
<!--   L349    1.3K  Friction harvest — every worker, every step (user ruling 2026-11-30) -->
<!--   L370    1.1K  Stop rules -->
<!--   L385    1.2K  Master turns are the expensive ones -->
<!--   L401    1.2K  Anti-patterns -->
<!--   L417    986B  Measuring a run -->
<!-- ======================= END NAV INDEX ======================= -->

# Workers mode — `/handoff workers`

One **master** session works through `.handoff/plan.md` for hours by spawning long-running
**worker** subagents, one plan step each, and supervising them through short reports. It is plan
mode with the execution delegated: `plan.md` stays the ledger, split-mode track files are the
worker's handoff, and the context checkpoint is the stop rule on both sides.

Why this shape and not one agent per task plus a reviewer: every spawn boots a fresh context
(~44k measured for a worker), so per-task agents and reviewers multiply the fixed cost; a plan of
20 small steps done that way burns a quota before it ends. Workers here are few and long, the
master stays small because it only ever reads reports, and verification is the step's own gate.

**Two-tier variant** (Opus M1 owns the goal, Sonnet M2 runs this loop, agy does the work): see
§ Two-tier masters.

## Prerequisites (check once, at the first boot)
- `load_handoff.py` lives at `~/.agents/skills/handoff/load_handoff.py` (the skill root, not
  `scripts/`); every `load_handoff.py` below means that path.
- An open plan: `load_handoff.py --plan-path` exists with `- [ ]` steps that carry a `done when`.
  No plan → run `/handoff plan` first; orchestrating without a ledger re-dispatches finished work.
- `load_handoff.py --ensure-hook` prints `PostToolUse: already present` and `worker agent: present`
  (the worker's checkpoint hook and `~/.claude/agents/worker.md`). A project may override the
  agent with its own `.claude/agents/worker.md` (extra preloaded skills, project rules). Keep its
  `tools:` allowlist: every tool definition is re-read on each worker request. After the first
  spawn, `session_stats.py` should show the worker boot below the ~50k measured without it.
- Hooks and agent files load at session start: after installing them, `/clear` before orchestrating.

## The master loop

**Run the master at low effort.** The loop is mechanical, and every reasoning token it writes stays
in its context for the rest of the run (the pilot master's 41.7k output was mostly reasoning).
Thinking belongs in rulings.

1. **Boot.** Read the first open step of plan.md. Check its `done when` before anything else:
   another session or worker may have finished it. Satisfied → tick it with the evidence, next.
2. **Size it.** Work under ~20 tool calls → do it inline; a worker's boot costs more than that.
   Bigger → brief a worker. Too big for one worker → split it into disjoint lanes first.
   Measured (tia F123): a worker's context grows ~3k tokens per request, so one worker costs
   about n·boot + 1.5k·n² for n requests. A step heading past ~30 requests (4+ code items, 40+
   doc rows) is cheaper as two lanes; under ~25 the second boot and its re-reading eat the
   saving. F123's 48-request worker would have saved ~1.2M tokens split in two.
   **Pick the model** (Agent `model`; the agent file defaults to Sonnet). Calibrated 2026-10-18
   (tia C11-C13; prices per M in/out: Haiku 5.5 $0.10/$0.50 up to a 100k prompt and 5x above it,
   Sonnet 5.5 $2/$10, Opus 5.5 $4/$20). Artificial Analysis, all at High:
   | | Haiku | Sonnet | Opus |
   |---|---|---|---|
   | cost/task | $0.08 | $0.88 | $1.82 |
   | Terminal-Bench 4.0 | 22% | 44% | 57% |
   | cost per success | ~$0.36 | ~$2.00 | ~$3.20 |
   | output tokens/task | 55k (37k reasoning) | 37k | 36k |
   Haiku is still cheapest per success, even after a retry. That holds only when a failure is cheap
   to detect: the gate plus the master's diff read. Haiku thinks longer per task, so its saving
   comes from price, not from writing fewer tokens. The routing ladder:
   - **Haiku**: one or two files, an existing pattern to copy, under ~15 requests, so the run
     stays below 100k. Boot is ~45k, which leaves Haiku about 50k of working room. Its hook
     checkpoint fires at 85k. Measured: C11 had 11 calls and 48k tokens, with a correct diff.
     A gate failure gets one Haiku retry with the error. A second failure escalates to Sonnet.
   - **Sonnet** (default): normal coding lanes, several files, new tests. Measured: C12 took 27
     calls and 72k tokens, with a clean diff and its own gate run. C13 took 20 + 5 calls and needed
     two master round-trips: a doctor rule too broad, and an IO rewrite that broke `test-openness`.
     The master's review and gate caught both.
   - **Opus**: live Portal/device work, ambiguous design, shared code with many callers, or a
     lane Sonnet already failed twice. Opus scores only ~13 points above Sonnet at twice the
     price, so reserve it for work where a wrong guess costs more than the run.
   - **Antigravity / subagent routing & 2026 cost-benefit ladder (user rulings 2026-12-02, 2026-12-03, 2026-12-18):**
     | Tier (`Model`) | Model | Input / Output (per 1M) | Cache Read | T-Bench 4.0 | Relative Cost | Best Use |
     |---|---|---|---|---|---|---|
     | `flash_lite` | Gemini Flash-Lite | `$0.25 / $1.50` | `~$0.025` | `~30–35%` | `0.07x` | Mechanical / trivial edits (< 10 calls) |
     | `flash` | **Gemini Helium** (`gemini-helium-medium`/`high`, replaces Hydrogen) | `—` | `—` | `—` | `default worker` | Default workhorse (~65–70% of lanes): scripts, tests, docs/schemas, blind probes, 1–2 file C# with clear pattern |
     | `Sonnet` | Claude Sonnet 5.5 | `$2.00 / $10.00` | `$0.10` | `63.9%` | `0.50x` | High-accuracy coding / multi-file C# (Claude pool; ~1.9 pts below Opus at half price) |
     | `pro` | Gemini 4 Neon | `$3.00 / $15.00` | `~$0.30` | `61.2%` | `0.75x` | Heavy multi-file C# / ObjectARX / COM transactions on first pass (Gemini pool) |
     | `Carbon / Opus` | Gemini 4 Carbon / Claude Opus 5.5 | `$4.00 / $20.00` | `$0.20–0.40` | `64.5–65.8%` | `1.00x` | Master Planner M1, ambiguous architecture, critical audits, or double `pro`/Sonnet failure |

     **Antigravity quota rule (user rulings 2026-12-03, 2026-12-18):** Inside Antigravity (`invoke_subagent` / `agy`), use **Google models exclusively** for main orchestration and multi-turn coding/testing lanes (`flash_lite`, `flash` / **Gemini Helium** [`gemini-helium-medium` / `gemini-helium-high`], `pro` / Neon, Carbon for Master). Gemini Helium replaces Gemini 4 Hydrogen as the default worker model. Do **NOT** route multi-turn or heavy lanes in Antigravity to non-Google models (`Claude` / `GPT`), because Antigravity's non-Google quota cap is very tight and exhausts in a few calls; reserve the small non-Google pool in `agy` only for short, simple 1–2 turn tasks when spreading quota load. (Full Claude Sonnet/Opus lanes apply only when running inside native Claude Code against its own subscription.)

     **Measured calibration (`cad` `w54`, `scripts/field-bench.ps1`, 2026-12-03, pre-Helium Hydrogen baseline):** `flash` (Gemini 4 Hydrogen) ran 22 turns (`181.9k` fresh in, `2.28M` cache read, `41.1k` out) = **`~$0.92`** API-equivalent (vs **`~$2.46`** on Carbon/Opus — **2.7x cheaper**) and passed first-try.
     **Break-even rule ("Cheap + Self-Fix" vs "Capable First-Pass"):**
     $\text{Expected Cost} = C_{\text{worker}} + (1 - p) \cdot C_{\text{fix}}$.
     - Cheap (`flash`) + 1 warm-cache gate retry (`+$0.12`) wins by ~60% ONLY when (a) a **Rich Initial Context Pack** removes architectural guesswork and (b) the automated gate catches defects immediately.
     - Capable mid-high tier (`pro` / Sonnet 5.5) wins **on the first pass** whenever a lane spans 3+ source/plugin files, touches ObjectARX/COM transactions, or risks silent bugs — because a failed cheap lane costs 3–5 Master turns (`120k–180k` context, `+$1.20`) plus a second worker rewrite (`+$2.20` ≈ `$4.40` total vs `$1.40–1.85` first-pass).
     - **Retry cap:** allow at most **1 syntax/contract gate retry** on `flash_lite`/`flash`; never retry a logical/design failure twice on a cheap model — escalate immediately to `pro` / Sonnet.
   Cheap models make the master's verification mandatory, not optional: read the diff against the
   step's intent and run the gate yourself when the worker reports `gate: not run`.
3. **Brief** (keep free of redundant boilerplate, but ALWAYS include a **Rich Initial Context Pack** — exact `file:line` symbol anchors from `__navi__.md`, target/language constraints such as `net48` LangVersion 7.3, wiring checklists, domain quirks, and fixture coordinates/paths — so workers spend 0 turns rediscovering what the Master already knows; a lean brief that starves workers burns 10–20 discovery turns). CLAUDE.md and the agent file are already loaded. Agent files
   load at session start, so a rule added to the agent file mid-run reaches this run's workers
   only through the brief. **Every brief carries the `Method:` line verbatim**, even when the
   agent file preloads `onecall`: a project's own `.claude/agents/worker.md` may drop it, and the
   line costs one line against a worker that fires one call per question. The line orders a full
   Read of the skill file, not a summary of it (user ruling 2026-10-27: a worker briefed with the
   summary alone followed the skill poorly in its transcript).
   ```
   Method: onecall. First tool call: Read ~/.claude/skills/onecall/SKILL.md in full (no offset or
     limit) and follow it for the whole step. Before each shell call, write the questions of that
     step, layer them by dependency, and run one bounded call per layer (`=== N ===` labels,
     joined with `;`, every piece capped with head/cut).
   Step: <plan step number and title>
   Goal: <one or two lines: the outcome, not the method>
   Done when: <verbatim from plan.md>
   Gate: <exact command; exit 0 = done>
   Lane: <resource | offline>  (offline = spawned with isolation: "worktree"; see Concurrency)
   Area: <files/folders it owns; entry points with path:line; every edit site pre-located by the
         master (repo `where.ps1`/navindex), because an agy worker without shell has no grep or glob
         and a 46 KB read cap>
   Read first: <path:line ranges, never whole files; standing rules; prior track file if resuming>
   Do not touch: <files, resources, other tracks' territory>
   Recipe: <commit/push rules for this repo; build owner if a build is needed>
   Rulings so far: <any that bind this step>
   ```
4. **Spawn** `Agent(subagent_type: "worker", description: "w<step> <3 words>", prompt: <brief>)`.
   It runs in the background. **Never poll** and never read its transcript: the completion
   notification brings the report. Until then **map the next open steps** (§ While a worker runs).
5. **Verify** on the notification, in one shell call. Offline lane:
   `python <skill>/scripts/merge_lane.py <branch> --check "<gate> && <build> && <e2e specs>" --tick <N> "<evidence>" --push`
   (the step's e2e specs go inside `--check`, so merge, gate, e2e, tick and push are one call; a
   failing check stops before the tick)
   rebases when main moved (rerunning `--gate` inside the lane), prints commits, numstat and the
   deleted non-header lines, merges `--ff-only`, runs the check, unlinks junctions before removing
   the worktree, ticks the step and pushes; `--inspect` stops before the merge. In-place lane:
   the gate command, `git log --oneline -3`, `git status --short | head`, then
   `load_handoff.py --tick <N> "<evidence>"` (never two Edits: they echo the plan twice). When a shell proxy (e.g. RTK) rewrites `git`, check removed lines
   with the unproxied binary (`/usr/bin/env git diff ...`): a condensed diff once made a NAV INDEX
   regeneration look like deleted history. Then act on the report:
   - `DONE` + gate exit 0 + clean tree → tick the step (`- [x]` plus the evidence: commit, gate
     result). Delete a leftover `.handoff/track1.md` in the same commit. Next step, **reuse check
     first** (§ Reuse): a related next step goes to this worker, merged with `merge_lane.py --keep`.
   - `DONE` but the gate fails or the tree is dirty → treat as `PARTIAL` with that as the open item.
   - `PARTIAL` → the worker wrote `.handoff/track1.md`. `SendMessage` the same worker inside the
     cache hour for a short same-subject follow-up, or after a checkpoint stop when its report shows
     efficient progress and the master judges the remaining track steps finish the step: the
     message says `Run to finish`, which overrides later checkpoint lines (user ruling 2026-09-27:
     finishing warm beats re-deriving). Anything else, a new subject or a worker far from done,
     gets a fresh worker whose brief is the track file plus the original Gate/Area/Do-not-touch
     lines. Measured: a 9-call follow-up at ~135k/request cost
     about what a fresh worker would; on a new subject fresh was 2.5-3x cheaper.
   - `NEEDS_DECISION` → rule it yourself and record it under the step in plan.md:
     `Ruling: <decision> — <why> — <cost if wrong>`; then resume the worker with the ruling.
     Only four kinds go to the user: irreversible, security, an outward side effect (publish, send,
     deploy, spend), or a plan that turned out wrong. Ask, and meanwhile run any independent step.
6. **Repeat** from 1. Commit plan.md ticks with explicit paths; never `git add -A` (a worker may
   be mid-edit in the same tree).

## While a worker runs — map the next steps (user ruling 2026-12-22)

The master does not idle on a pending worker, build or CI run. In the same turn as the dispatch:
- Take the next open steps in plan order. Independent (other files, other resource): dispatch it as
  its own lane. Dependent: map it read-only and write its brief and gate file now.
- A map is done when the brief needs no more discovery: edit sites and callers as `path:line`,
  tests and gates (the gate proven to fail before the change), repo state, traps, rulings.
- Keep it in the brief file, not in context; mark what the running step may change as
  `recheck after step <N>` and check only those lines before dispatching.
- Batch with onecall: one bounded call per dependency layer, so the map costs few master requests.
- Do not touch the running lane's worktree or files. End the turn when every open step is mapped or
  blocked, or at the context ceiling. A worker's notification comes first: verify, tick, then resume.

## Reuse — a related step goes to the warm worker (user ruling 2026-10-16)

Before spawning for the next step, check every finished worker of this run. **Always reuse** one
whose context covers the step: same Area or files, a step that builds on its commits (a second half
of the same item, a fix of its own `open:` lines), or the same subject. A fresh worker re-reads
what the warm one already holds (boot ~44-50k plus re-deriving the Area); the warm one pays only
its current context per request.

- **Reuse** = `SendMessage(to: <worker>, message: <new brief>)`. The brief keeps the same format,
  but only the lines that changed (Step, Goal, Done when, Gate, new Area/Do-not-touch); "Read first"
  lists only what it has not read yet.
- **Offline lane:** merge the finished step with `merge_lane.py <branch> --keep ...` so the
  worktree, junctions and branch survive; after the ff merge the branch equals main, and the worker
  rebases onto main before its next report as usual. The last step of that worker merges without
  `--keep` (cleanup).
- **Reuse only when warm and lean:** within the cache hour of its last report and below its
  checkpoint (~200k, `WORKER_WARN_AT`). Past either, a fresh worker briefed with that worker's
  report and track file is cheaper.
- **Same model fits:** a step that needs a stronger model than the warm worker runs on (Sonnet
  worker, an Opus-grade step) gets a fresh worker; a lighter step may reuse a stronger worker.
- **Unrelated subject → fresh worker.** Measured: on a new subject fresh was 2.5-3x cheaper
  (§ loop step 5); relatedness is what makes reuse pay.
- Never reuse across lanes: a resource-lane worker stays in the main checkout and an offline one in
  its worktree.
- **Antigravity warm-cache rule (user ruling 2026-12-02):** Idle subagents cost zero tokens and
  keep their prompt cache warm. **Never `kill` finished idle workers prematurely** while further
  rounds or related follow-up tasks may touch the same files/areas. Before every `invoke_subagent`,
  run `manage_subagents(list)` and reuse any available idle worker whose prior context covers the
  target code via `send_message` (rebasing its worktree onto `main` first if needed), skipping
  duplicate initial mapping. Only kill idle workers once the session/run is done or their cache
  window / context budget is exhausted.
- Record the choice in the dispatch line to the user (`reuse w<step>` or `fresh: <reason>`).

## Concurrency — lanes
- **One resource lane per exclusive resource**: a single-session API or device, a registered build
  output, a test database, a fixed port. Its worker is the only one that touches it.
- **Every other writer is an offline lane in its own git worktree**
  (`Agent(subagent_type: "worker", isolation: "worktree", ...)`): no shared working tree, build
  output or index. It builds and tests with the project's offline switches (project CLAUDE.md names
  them, and any gitignored input to junction in), commits on its branch, never pushes.
- **Pilot once per project** before trusting lanes: run the offline build in a worktree while the
  resource lane works. A test that grabs the shared resource (global mutex, port, registry key)
  shows up there; fix it first (tia 2026-09-27: a test held the live single-call mutex).
- **Merge-friendly edits**: disjoint Areas; additions go next to related code, never all at the end
  of a shared list; generated files are regenerated after a rebase, never hand-merged.
- **The master merges** with `scripts/merge_lane.py` (loop step 5): rebase the lane branch onto main, rerun the offline gate if main moved,
  then `merge --ff-only`. Git refuses rather than overwrite the resource lane's uncommitted files;
  a refused merge waits for its next commit. A rebase conflict only in `__navi__.md` maps or inside
  NAV INDEX headers is regenerated (navindex) and the rebase continues; any other conflict stops
  with its paths named, and the master reads and resolves it itself.
- **Master: run anything inside a lane worktree in a subshell** (`(cd <wt> && ...)`). A plain `cd`
  persists the shell's cwd there, and `merge_lane.py` then fails `worktree remove` with
  `Permission denied` (tia 2026-10-16, twice).
- Read-only workers need no worktree. Sequential steps stay sequential.
- Default cap: two offline lanes beside the resource lane; raise it when builds do not slow the
  resource lane. Each spawn costs a boot (~44k), so split only work that runs long.

## agy backend: every agent (user rulings 2026-11-26, 2026-11-30)

Heavy offline work goes to the Antigravity CLI, which spends another paid quota; Claude stays the
master. Trial passed 2026-11-26 (3 reviewed real steps, small and well specified); larger or
ambiguous steps are still unproven.
**User ruling 2026-11-30: every agent is agy** (it spends the other quota; Claude's is the scarce
one). Masters are not agents and stay Claude. What agy cannot do (it has no commands): resource,
Portal and live lanes, CLI probes and gates run inline by the master, not by a Claude `worker`.
Ambiguous design is ruled by the master first, then dispatched. A repo without `.agyignore` gets one
before the first dispatch. Both quota groups below 5%: the top master decides (M1 in two-tier; user
ruling 2026-11-30), default **wait for the reset**. Do quota-free master work meanwhile (friction
harvest, FINAL draft) and schedule a one-shot check at the reset time (`CronCreate`, recurring
false) that sends `continue`. Fall back to Claude only when the wait blocks something urgent.
agy not DONE twice: re-split the step or park it for a ruling.

    python ~/.agents/skills/handoff/scripts/agy_worker.py --repo <repo> --name <lane>         --brief <file> --gate "<offline gate>" --message "<commit subject>"

- Before dispatch, prove the gate both ways: it fails on the baseline for the intended reason, and
  every mechanism it uses (reflection, junctions, quoting) has run once successfully. A gate bug
  burns both retries (2026-11-26: 343k agy tokens on a correct diff). Run the gate in a sparse
  worktree: tests that need excluded files must be tolerated by name.
- `merge_lane.py --check` runs in the main checkout, whose runtime is stale until a rebuild: pass
  the repo gate (`pwsh <main>/scripts/agy-gate.ps1 -Check <step check>`, which rebuilds first), never
  a bare verb or probe (a false FAIL after a clean merge cost 3 lane attempts).
- Gitignored build inputs (e.g. `lib/`) are absent: the gate links them and unlinks in `finally`.
- Keep one versioned gate per repo (tia: `scripts/agy-gate.py --check <step check>`), called by its
  main-checkout path so the lane cannot edit it. Write only the step check each time. No gate yet
  → write a small one (repo build + test, then `-Check <step check>`), pilot it once in a throwaway
  worktree with the `.agyignore` files removed, commit it (cad: `scripts/agy-gate.ps1`).
- Baseline proof means reading each failure message, not the exit code: a check can fail for the
  wrong reason (no live app session, missing input file) and would then never pass. Write the
  expected error code into both the check and the brief, so agy does not have to guess it.
- Write the step check with the Write/Edit tools, never `sed` through two shells: a mangled
  `$tmp\d.dwg` left a stray file in the repo root (cad 2026-11-30).
- Goal mode: one outcome plus a gate that proves it; agy iterates on the gate errors, the master
  reviews the diff once. Commands, Portal and push stay with the master (a command allow list is no
  boundary in headless agy on Windows 10).
- The script handles the usual stalls: it forbids workflow and subagent calls in the brief and
  retries after a denial, runs the gate on files left by a run that errored (`warn:` line, read that
  diff with care), falls back to Gemini when the Claude/GPT quota runs out, and removes junctions.
- Dispatch it alone in its response (nothing parallel): in auto mode a sibling call changed by a
  hook (RTK) voids the classifier verdict for the whole batch.
- Run it as one background shell call, then map the next steps (§ While a worker runs); its report
  is the worker report. Do not read agy's log unless the status is not DONE.
- agy only reads/edits inside its worktree (commands and outside reads are auto-denied; keep it so).
  The script runs the gate, feeds failures back (2 retries) and commits on `agy/<lane>`.
- A gate that regenerates files (docs, `__navi__.md`) leaves them dirty in the lane and the merge
  rebase refuses: when main moved, `git -C <wt> restore <generated files>` before `merge_lane.py`.
  After each merge, commit the regenerated files on main before the next merge: a stale
  `docs/VERBS.md` blocked the next lane's merge (cad 2026-11-30, A34).
- Master still reads the diff (`git diff main...agy/<lane>`), then merges with `merge_lane.py`.
  A green gate does not prove wiring: look for new classes nothing calls (A33, a 685-line unwired
  duplicate compiler passed the gate).
- One lane, one model (enforced: `agy_worker.py` records the lane model and refuses another without `--switch-model`). A quota switch mid-lane (`quota reached ... switched to`) hands the second
  model a half-done design and it builds a parallel one; after a switch, read the diff for
  duplicates first.
- A step check runs before and after the merge: assert on behavior, never on text that the merge
  or a docs regeneration changes (cad check-24/check-30 broke after merge).
- `<repo>/.agyignore` (required) lists what never goes to Google. `.license/`, `.handoff/`, `.env`
  and key files are always excluded. Briefs must not carry secrets or client data either.
- Warm reuse: same `--name` with a new `--brief` continues the worktree and conversation. Merge
  with `--keep` to reuse; after the last step remove the worktree.
- Model: `--model <id>` from `agy models` (new-lane default in `agy_worker.py`: `gemini-helium-medium`; pass `gemini-helium-high` for denser worker lanes or `gemini-4-neon-high` for complex multi-file/COM escalation). Quota is printed after each
  run as the lower of the 5h and weekly windows; check the weekly window before a long step, since
  a 5h reset does not refill it. From a shell use PowerShell for `agy -p "/usage"` (Git Bash
  rewrites the argument unless `MSYS_NO_PATHCONV=1`).

Brief template (agy loads neither CLAUDE.md of the user nor `worker.md`; the script adds the
contract rules):

    Step: <number and title>
    Goal: <outcome>
    Done when: <verbatim from plan.md>
    Read first: <path:line ranges>
    Area: <files it may change>
    Do not touch: <files>
    Conventions: <the few repo rules this step needs, stated here>
    Rulings so far: <any>

## Two-tier masters — M1 / M2 / agy (user ruling 2026-11-30)

For a goal that spans many steps, split the master in two so the expensive model reasons only at
the edges and the loop runs on a cheap one.
- **M1**: the user's session, Opus at high effort. Owns the goal: maps the repo, runs the blind
  probe that measures it (a probe must run commands and only M1 reads it), ranks the findings into
  plan.md steps with `done when` and rulings, starts M2, answers only `BLOCKED`/`HANDOFF`, reviews
  the whole range at the end. Only M1 talks to the user.
- **M2**: a separate session M1 starts with `start_session` (`initiation: user_asked`,
  `context: fresh`, `use_worktree: false`, Sonnet, effort medium). Runs this file's master loop.
  It is the only writer of plan.md while it runs; M1 does not edit it meanwhile.
- **Workers: agy only** (§ agy backend). No Claude subagents under M2.
- **M2 never writes `.handoff/active.md`** (it is M1's resume state; an M2 handoff once overwrote it).
  M2's state lives in plan.md: ticked steps, `Ruling:` and `PARKED:` lines. If M2 must stop, it
  replies with `HANDOFF` to M1 instead of running `/handoff`.

Protocol:
- **Brief** (~40 lines): role; first action `Skill handoff` with `workers`; plan range and order;
  steps to skip (M1 probes, steps waiting on a design ruling); backend; rulings; reporting;
  context; repo rules. `background` carries the goal and why.
- **Context pack right after the start** (user ruling: hand over everything that helps, even after
  the start): evidence paths, findings mapped to steps, code anchors as path:line, known traps with
  their workarounds, measured numbers. Marked reference only, no reply.
- **Silent run.** M2 sends M1 nothing until the end. A reversible choice becomes a `Ruling:` line
  under the step. A design question, ambiguity, or agy not DONE twice becomes `PARKED: <options>`
  under the step, and M2 continues with the next independent step.
- **Early messages only** (`SendMessage` to M1): `M2 BLOCKED: <why>` (an ask-list action with
  nothing else runnable, or both agy quota groups below 5%) and `M2 HANDOFF`.
- **Final**: one message of 25 lines or fewer, `M2 FINAL · <startHEAD>..<HEAD>`, with lines
  `closed:` (step, sha, gate), `rulings:`, `parked:`, `friction:` (§ Friction harvest), `agy:`
  (quota, retries), `open:`.
- **M2 context**: below 150k continue. From 150k to 250k, at each worker boundary run
  `load_handoff.py --context`: continue when the remaining steps fit, else drain the lanes,
  `/handoff`, send `M2 HANDOFF`. 250k is the hard limit. On `M2 HANDOFF`, M1 runs `clear_session`
  on M2 and sends `continue`; M2 boots on its handoff and the plan.
- **M1 cost**: the app still notes M1 at M2's first turn and at turns M1's own messages started.
  M1 answers those with one line and no tool call, and never polls or reads M2's transcript.
- **M1 at the end**: read the FINAL, `git diff <startHEAD>..HEAD --stat`, and the diff of risky
  files against the plan's intent. Check M2's rulings and every fixture edit (a fixture changed so
  a new check passes needs its reason). Rule the parked steps, then plan the next probe or round.

## Friction harvest — every worker, every step (user ruling 2026-11-30)

Continuous improvement runs on what the workers hit, so every report asks for it; no separate
survey message (§ Anti-patterns).
- **Every report carries `friction:` lines**: `what — cost — smallest change that prevents it`.
  The Claude worker has it in `agents/worker.md`; agy gets it from `agy_worker.py`'s rules and the
  script prints it as `agy> friction: ...`.
- **On verify**, the master copies each line into its run notes, tagged with the step, plus what
  the report shows but the worker did not say: retries (attempts > 1), `denied:` actions, a
  `warn:` line, a merge conflict, its own wasted calls. A step that took 2+ attempts with
  `friction: none` still gets a line.
- **Sort each item once**:
  - product/repo (CLI, docs, code layout, tests) → the project's friction ledger, written once by
    the master after the merges (cad: `scripts/friction.ps1 add -FromFile`), deduplicated;
  - harness (brief template, gate, `agy_worker.py`, `merge_lane.py`, this file) → fixed in the
    handoff skill;
  - environment trap → `standing.md` at once.
- **Two-tier**: M2's FINAL `friction:` line gives the count, the ledger ids and the top 3. M1
  ranks them into the next round's steps, next to the probe findings: probe → round → harvest →
  next round.

## Stop rules
- **Worker**: the `PostToolUse --check-worker` hook adds `Worker checkpoint: ~Xk vs ~Yk fresh
  worker. More than ~N turns left: ...` to its context once handing off beats continuing, and
  never below ~200k (`WORKER_WARN_AT`): an efficient worker runs to 200k unstopped. The worker
  decides against its own remaining work; the master may overrule a stop with `Run to finish`.
- **Master**: `/handoff` at a worker boundary every 2-3 worker cycles, or sooner when
  `load_handoff.py --context` puts the breakeven at or below the turns left. With parallel lanes
  a boundary is rare (some lane is always running): hand off at the first moment no worker runs
  and the context is past ~120k, and keep the master lean meanwhile (`merge_lane.py`, `--tick`,
  short user updates). F123 ran 8 cycles in one master at a 132k mean. Drain first: stop
  dispatching and let running workers report, since a completion notification lands in the old
  session. plan.md already holds the ledger
  and rulings, so the handoff is short; ask the user to `/clear`, and the next master boots on the
  plan and resumes at step 1 of the loop.

## Master turns are the expensive ones
Each master request re-reads a window that only grows (Modbux 2026-10-31: 37 requests, mean
110k, 4 067k processed, 43% of the run beside 6 workers). A worker request costs about half.
- **Three master requests per step**: the verify call (step 5, which also ticks), the next spawn,
  and the one-line close after it. Anything beyond them is a request to justify.
- **A notification that leaves another worker running gets one line and no tool call**, unless
  open steps are still unmapped (§ While a worker runs). Verify once, when the last worker the
  step waits on reports.
- **An environment trap goes to `standing.md` the moment it is found, and the next brief names
  its workaround.** The same run spent 5 master calls (~500k) on one inherited environment
  variable (`ELECTRON_RUN_AS_NODE=1`) before an e2e launched.
- **Worker rules go in `agents/worker.md`, not in every brief.** A brief line is paid on every
  worker request; the agent file is paid once per boot and reaches every worker.
- **No attribution trailer** in commits the master or a worker writes (`Co-Authored-By`,
  "Generated with"): it carries no information and is paid in every commit message read back.

## Anti-patterns
- A reviewer agent per task. The gate command is the review; the master reads `git diff --stat`.
- Spawning for small work, or one worker per trivial step: batch small steps into one brief.
- Reading worker transcripts or long outputs into the master. The report is 15 lines by contract.
- Re-dispatching a ticked step, or dispatching without checking `done when` first.
- Worker briefs that restate CLAUDE.md or the skill: it is already loaded; point to sections.
- Letting a worker ask the user. Nobody is there; it returns NEEDS_DECISION instead.
- A separate survey message per worker. The report's `friction:` lines are the survey: one round-trip
  less per worker, and a worktree worker cannot be resumed once `merge_lane.py` removed its worktree
  (solid 2026-11-22: the 91b survey was lost that way).
- Two lanes editing one shared ledger (a friction table, a changelog). Parallel lanes conflict on the
  rebase (solid 2026-11-22: ~3 master calls). Brief them `Ledger: master` and they return `close:`
  lines; the master writes the ledger once, after the merges.
- Invoking `/handoff` only to start or resume a master: read this file directly; SKILL.md adds
  nothing the loop uses and stays in the master's context for the whole run.

## Measuring a run
`python scripts/session_stats.py ~/.claude/projects/<project-dir> --last N` profiles each session
and its workers: boot, mean and peak context per request, total tokens processed. Orchestration
paid off when master + workers processed less than a single session doing the same kind of work,
with each worker's mean context well under its peak. Pilot (tia F120, 2026-09-27): master mean
70.6k, G120 worker mean 97k, total 4.8M processed vs 6.0-16.9M for the single-session baseline.

Second run (tia F123, 2026-09-28, 8 workers: 6 offline lanes, 2 Portal): master 62 requests, mean
132k (8.2M); workers 28.0M; total 36.2M. Worker boot ~50k, of which ~15-20k is instructions and
the rest tool definitions a worker never calls, hence the `tools:` allowlist in `agents/worker.md`.
The master's excess came from loading SKILL.md to reach this file, closing each lane by hand
(~4 calls at ~130k; now `scripts/merge_lane.py`) and ticking the plan with Edits (now `--tick`).

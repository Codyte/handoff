#!/usr/bin/env python3
"""Handoff loader/locator — shared by the /handoff skill and the SessionStart hook.

Two modes:
  python load_handoff.py --path     -> print the handoff file path for the current project (the
                                       /handoff skill writes there, so skill and hook always agree)
  python load_handoff.py            -> HOOK mode: read the SessionStart JSON on stdin, and if a
                                       handoff exists for that project, print it. A SessionStart
                                       hook's stdout is injected as context, so the next session
                                       (after /clear) resumes from the saved state automatically.
  python load_handoff.py --check-context -> HOOK mode (UserPromptSubmit): computes the handoff
                                       breakeven from the transcript and nudges once a handoff
                                       starts paying for itself. Silent otherwise (zero tokens).
  python load_handoff.py --context  -> print that breakeven for the current session, by hand.

Handoff files live in <repo>/.handoff/active.md when cwd is inside a git repo (versioned with the
project), else under ~/.claude/handoff/<sanitized-project-path>.md (per machine).

Injected levels, different lifecycles: `standing.md` (level 0 — the project's persistent
constraints; edited in place, never archived, injected even with no active handoff), the optional
`plan.md` (level 0.5 — a sequence outliving the session, as steps with a verifiable `done when`;
edited one step at a time, injected only while a step is open) and `active.md` (level 1 — one
session; overwritten every handoff, archived first).
"""
# ====================== BEGIN NAV INDEX ======================
# NAV INDEX — auto-generated symbol map (refresh via the navindex skill: https://github.com/Codyte/navindex)
#   L120    101B  _key
#   L124    337B  _git_root
#   L134    549B  handoff_file
#   L146    381B  track_files
#   L154     99B  STANDING_CAP
#   L157    629B  standing_file
#   L168    512B  review_file
#   L178    218B  review_note
#   L184    739B  plan_file
#   L197    964B  tick_text
#   L217    793B  tick
#   L234    103B  TICK_NUDGE_AT
#   L237    1.1K  tick_nudge
#   L256     59B  _PLAN_OPEN
#   L257     95B  _PLAN_DONE
#   L260    1.0K  plan_state
#   L279    540B  HOST_PROFILES
#   L290    1.1K  load_host_profiles
#   L317    782B  detect_host
#   L340    826B  resolve_limits
#   L357     30B  BOOT_BUDGET
#   L358     33B  ACTIVE_BYTES
#   L359     37B  STANDING_BYTES
#   L360     93B  _NAV
#   L361     47B  _STEP
#   L364    153B  strip_nav
#   L369    695B  plan_sections
#   L391    1.0K  plan_view
#   L409   1013B  fold_closed_sections
#   L427    953B  head_drift
#   L447    189B  REQUIRED
#   L449    196B  _WRITE
#   L453    1.1K  lint_text
#   L473    1.1K  lint
#   L496    1.2K  standing_status
#   L518    315B  _archive_dir
#   L525    280B  _archive_files
#   L532    107B  _hook_flag
#   L536    472B  _same_cmd
#   L545    1.8K  _wire
#   L581    2.5K  ensure_hook
#   L620    374B  _wire_antigravity
#   L631    797B  _ensure_skill_link
#   L658    833B  _ensure_codex_rule
#   L679    2.6K  init_hosts
#   L735     99B  CTX_WARN_AT
#   L736    107B  WORKER_WARN_AT
#   L737    107B  HAIKU_WARN_AT
#   L738     96B  CTX_WARN_STEP
#   L739     99B  TURNS_WARN
#   L740     97B  BOOT_FALLBACK
#   L741     76B  HANDOFF_OUT
#   L742    391B  REDERIVE
#   L746     89B  WORKER_REREAD
#   L747    281B  WORKER_RAMP
#   L751    922B  _PRICES
#   L766    465B  prices
#   L777    828B  _usage_lines
#   L799    353B  _tail
#   L810    181B  _head
#   L818    315B  context_tokens
#   L825    597B  boot_context
#   L838    1.4K  breakeven
#   L865    1.6K  spawn_session
#   L891     64B  STATE_DIR
#   L894    713B  _warn_state
#   L913    1.1K  check_context
#   L934    1.9K  check_worker
#   L969    2.1K  archive_current
#   L1014   270B  _section
#   L1021   801B  resume_skills_note
#   L1035   811B  history
#   L1055   1.2K  open_items
#   L1077  1006B  grep
#   L1098    19K  _selftest
#   L1391   2.5K  boot_breakdown
#   L1437   156B  _flag_val
#   L1445   4.8K  main
#   L1560   2.9K  boot_text
#   L1606  1016B  watch_summary
#   L1628    68B  inbox_dir
#   L1632   1.2K  inbox_summary
# ======================= END NAV INDEX =======================

import sys, os, json, re, pathlib, datetime

# Windows consoles default to cp1252; handoff text (accents, em-dashes) would crash on print.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _key(cwd):
    return re.sub(r"[^A-Za-z0-9]+", "_", os.path.abspath(cwd)).strip("_") or "root"


def _git_root(cwd):
    """Walk up to the enclosing git repo root, or None if cwd is not inside a repo.
    When inside a repo the handoff lives there so it is versioned with the project."""
    p = pathlib.Path(os.path.abspath(cwd))
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return None


def handoff_file(cwd):
    root = _git_root(cwd)
    if root is not None:
        d = root / ".handoff"            # versioned with the project → joins its git
        d.mkdir(parents=True, exist_ok=True)
        return d / "active.md"           # one active handoff per repo; path implies the project
    # ponytail: outside a repo, keep the per-machine global store (no scatter of .handoff/ dirs)
    d = pathlib.Path(os.path.expanduser("~")) / ".claude" / "handoff"
    d.mkdir(parents=True, exist_ok=True)
    return d / (_key(cwd) + ".md")


def track_files(cwd):
    """Per-track handoffs (`track1.md`, `track2.md`, …) next to the active one, when the work was
    split across agents that run at the same time. Empty list = ordinary single-track handoff.
    Only active.md is auto-loaded at boot; it routes each agent to its own track file."""
    d = handoff_file(cwd).parent
    return sorted(d.glob("track*.md"))


STANDING_CAP = 30            # non-empty lines; past this, --archive nudges to prune (see below)


def standing_file(cwd):
    """Level 0 — the project's persistent constraints, next to the active handoff.

    A handoff describes ONE session and is rewritten every time; these verdicts outlive all of
    them. Keeping them in their own file means /handoff never rewrites them, so a constraint
    cannot be silently reworded, shortened or dropped by a copy-forward — which is the failure
    this split exists to remove. Injected at boot ahead of the session handoff, and independently
    of it (a project with no active handoff still boots with its constraints)."""
    return handoff_file(cwd).parent / "standing.md"


def review_file(cwd):
    """Project-owned end-of-session checklist, next to the active handoff. Optional.

    Never injected at boot: `--archive` prints it at handoff time, the one moment it applies, so it
    costs nothing on every other turn and does not depend on the agent remembering a rule read
    hours earlier. The project decides what it holds (tia: harvest the CLI friction of the session
    and fix what is cheap before writing the handoff)."""
    return handoff_file(cwd).parent / "review.md"


def review_note(cwd):
    f = review_file(cwd)
    body = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    return f"--- {f.name}: run this before writing the new handoff ---\n{body}" if body else None


def plan_file(cwd):
    """Level 0.5 — an idempotent, multi-session plan, next to the active handoff. Optional.

    Neither other level fits a plan. `standing.md` never ends and holds no order; `active.md` is
    rewritten WHOLE every handoff, and a plan rewritten whole is a plan whose steps get reworded —
    which destroys the only property worth having here: every step carries a verifiable `done
    when`, so resuming mid-plan means CHECKING conditions, not re-reading prose. Hence its own
    file, edited one step at a time, injected at boot only while a step is still open.

    No plan.md → nothing changes anywhere. That is the point: opting in is creating the file."""
    return handoff_file(cwd).parent / "plan.md"


def tick_text(text, step, evidence, mark="x", label="evidence"):
    """Flip open step `<step>` to `[x]` (or `[-]`, dropped) and append `<label>: ...` at the end
    of its block. The id matches `6.`, `11b.`, `**Step 18 —`. Returns None when no open step
    carries that id. Pure, so --selftest covers it."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    head = re.compile(r"^(\s*[-*]\s*)\[ \](\s*(?:\*\*)?(?:Step\s+)?" + re.escape(step)
                      + r"(?=\.?[\s:*—-]|\.?$))")
    i = next((n for n, line in enumerate(lines) if head.match(line)), None)
    if i is None:
        return None
    indent = " " * (len(head.match(lines[i]).group(1)) + 4)
    lines[i] = head.sub(r"\1[" + mark + r"]\2", lines[i], count=1)
    j = i + 1
    while j < len(lines) and lines[j].strip() and not re.match(r"^\s*[-*]\s*\[", lines[j]):
        j += 1
    lines.insert(j, f"{indent}{label}: {evidence}")
    return nl.join(lines)


def tick(cwd, step, evidence, drop=False):
    """`--tick <step> <evidence>` / `--drop <step> <reason>`: close one plan step in one shell
    call. A dropped step (`[-]`, parked or obsolete) counts as closed, so one dead step no longer
    keeps a whole plan open and injected forever."""
    p = plan_file(cwd)
    if not p.exists():
        return f"(no plan at {p})"
    new = tick_text(p.read_text(encoding="utf-8"), step, evidence,
                    *(("-", "dropped") if drop else ()))
    if new is None:
        return f"(no open step '{step}' in {p})"
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    left = len(_PLAN_OPEN.findall(new))
    return f"{'dropped' if drop else 'ticked'} {step} in {p} — {left} open step(s) left" + tick_nudge(cwd)


TICK_NUDGE_AT = 100_000      # window size at which a closed plan step is the cheap place to restart


def tick_nudge(cwd):
    """One line after `--tick`/`--drop` when the window is big: a closed step is the natural boundary, and this
    is the one moment the model reads the advice (the UserPromptSubmit checkpoint goes to the user, who
    rarely acts on it; onecall measure.py 2026-12-06: window p50 reaches 230k, cache reads are 61% of cost).
    Silent below the floor, when no transcript is found, or on any error."""
    try:
        slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(cwd))
        files = sorted(pathlib.Path(os.path.expanduser("~"), ".claude", "projects", slug).glob("*.jsonl"),
                       key=lambda f: f.stat().st_mtime)
        b = breakeven(str(files[-1])) if files else None
    except Exception:
        return ""
    if not b or b["ctx"] < TICK_NUDGE_AT:
        return ""
    return (f"\nhandoff boundary: step closed with ~{b['ctx'] // 1000}k in the window (a fresh session boots at "
            f"~{b['boot'] // 1000}k). If no step is 1-2 turns from closing, write /handoff now and tell the user to /clear: "
            f"every later turn re-reads the extra ~{(b['ctx'] - b['boot']) // 1000}k.")


_PLAN_OPEN = re.compile(r"^\s*[-*]\s*\[ \]\s*(.+)$", re.M)
_PLAN_DONE = re.compile(r"^\s*[-*]\s*\[[xX-]\]\s*(.+)$", re.M)   # [-] = dropped, closed too


def plan_state(cwd):
    """(text, [open step lines], done count) for the plan, or None when there is no plan.

    Open/done is read from the checkboxes, not from a counter someone has to keep in sync — the
    file itself is the state, so an Edit that ticks a box IS the state change."""
    f = plan_file(cwd)
    if not f.exists():
        return None
    txt = f.read_text(encoding="utf-8").strip()
    if not txt:
        return None
    return txt, _PLAN_OPEN.findall(txt), len(_PLAN_DONE.findall(txt))


# Per-host boot budgets (UTF-8 bytes). Hosts differ sharply in how much stdout one call delivers
# before truncation: Antigravity run_command truncates at ~10.1 KB, Claude Code SessionStart hook
# persisted a 12.9 KB output to a file (2026-12-09; only a ~2 KB preview reached the model), while Claude/Codex/Cursor/Gemini shell `--boot` accepts ~25 KB+ (onecall).
# Override any host in `<skill_dir>/hosts.json` (or `~/.handoff-hosts.json`), via `HANDOFF_HOST` /
# `HANDOFF_BOOT_BUDGET` / `HANDOFF_ACTIVE_BYTES`, or via `--host <name>` / `--budget <bytes>`.
HOST_PROFILES = {
    "antigravity": {"boot":  9_000, "active":  8_000, "standing": 4_500},
    "claude-hook": {"boot":  9_500, "active":  8_000, "standing": 4_500},
    "claude":      {"boot": 24_000, "active": 14_000, "standing": 6_000},
    "codex":       {"boot": 24_000, "active": 14_000, "standing": 6_000},
    "cursor":      {"boot": 24_000, "active": 14_000, "standing": 6_000},
    "gemini":      {"boot": 24_000, "active": 14_000, "standing": 6_000},
    "default":     {"boot": 14_000, "active":  8_000, "standing": 4_500},
}


def load_host_profiles(extra_paths=None):
    """Merge built-in HOST_PROFILES with optional JSON overrides (`hosts.json` beside this script
    or `~/.handoff-hosts.json`). Invalid or missing files are ignored."""
    profiles = {k: dict(v) for k, v in HOST_PROFILES.items()}
    paths = extra_paths if extra_paths is not None else (
        pathlib.Path(__file__).resolve().parent / "hosts.json",
        pathlib.Path(os.path.expanduser("~")) / ".handoff-hosts.json",
    )
    for p in paths:
        try:
            data = json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for name, cfg in data.items():
            if not isinstance(cfg, dict):
                continue
            base = dict(profiles.get(name, profiles["default"]))
            for key in ("boot", "active", "standing"):
                val = cfg.get(key)
                if isinstance(val, int) and val > 0:
                    base[key] = val
            profiles[name] = base
    return profiles


def detect_host(env=None, hook_mode=False, explicit=None):
    """Detect the active agent host from CLI flag, `HANDOFF_HOST`, or harness environment."""
    e = os.environ if env is None else env
    if explicit:
        return explicit.strip().lower()
    forced = e.get("HANDOFF_HOST", "").strip().lower()
    if forced:
        return forced
    if any(k.startswith("ANTIGRAVITY_") for k in e):
        return "antigravity"
    if hook_mode:
        return "claude-hook"
    if any(k.startswith("CLAUDE") for k in e):
        return "claude"
    if any(k.startswith("CODEX_") for k in e):
        return "codex"
    if any(k.startswith("CURSOR_") for k in e):
        return "cursor"
    if any(k.startswith("GEMINI_") for k in e):
        return "gemini"
    return "default"


def resolve_limits(env=None, hook_mode=False, host=None, budget=None, extra_paths=None):
    """Return `(host_name, {"boot": int, "active": int, "standing": int})` for the active host."""
    e = os.environ if env is None else env
    profiles = load_host_profiles(extra_paths)
    name = detect_host(e, hook_mode=hook_mode, explicit=host)
    lim = dict(profiles.get(name, profiles["default"]))
    for env_key, lim_key in (("HANDOFF_BOOT_BUDGET", "boot"), ("HANDOFF_ACTIVE_BYTES", "active"),
                             ("HANDOFF_STANDING_BYTES", "standing")):
        raw = str(e.get(env_key, "")).strip()
        if raw.isdigit() and int(raw) > 0:
            lim[lim_key] = int(raw)
    if isinstance(budget, int) and budget > 0:
        lim["boot"] = budget
    return name, lim


HOST_NAME, _LIMITS = resolve_limits()
BOOT_BUDGET = _LIMITS["boot"]
ACTIVE_BYTES = _LIMITS["active"]
STANDING_BYTES = _LIMITS["standing"]
_NAV = re.compile(r"<!-- =+ BEGIN NAV INDEX =+ -->.*?<!-- =+ END NAV INDEX =+ -->\s*", re.S)
_STEP = re.compile(r"^\s*[-*]\s*\[[ xX-]\]")


def strip_nav(txt):
    """NAV INDEX headers help a Read; injected at boot they are bytes with no information."""
    return _NAV.sub("", txt).strip()


def plan_sections(txt):
    """Split a plan on '# ' headings → [(heading_block_lines, [(is_open, step_lines)])].
    Text before the first heading is returned as a heading-less section."""
    secs, cur, step = [], None, None
    for ln in txt.splitlines():
        if ln.startswith("# "):
            cur = ([ln], [])
            secs.append(cur)
            step = None
        elif cur is None:
            cur = ([ln], [])
            secs.append(cur)
        elif _STEP.match(ln):
            step = [ln]
            cur[1].append((bool(_PLAN_OPEN.match(ln)), step))
        elif step is not None:
            step.append(ln)
        else:
            cur[0].append(ln)
    return secs


def plan_view(txt, budget):
    """Open steps only, under their heading: done steps are history the boot never needs.
    Degrades to one line per open step, then to a count, so the boot never overflows."""
    secs = [(h, [s for o, s in st if o]) for h, st in plan_sections(strip_nav(txt))]
    secs = [(h, st) for h, st in secs if st]
    keep = re.compile(r"^(# |Gate:|Recipe:)")
    full = "\n\n".join("\n".join([ln for ln in h if keep.match(ln)] + [l for s in st for l in s])
                       for h, st in secs)
    if len(full.encode("utf-8")) <= budget:
        return full
    short = "\n\n".join("\n".join([h[0]] + [s[0][:200] for s in st]) for h, st in secs)
    if len(short.encode("utf-8")) <= budget:
        return short + "\n(step bodies cut for the boot budget — Read plan.md for the one you take)"
    n = sum(len(st) for _, st in secs)
    first = f"{secs[0][0][0]}\n{secs[0][1][0][0][:200]}\n" if secs else ""
    return first + f"({n} open steps — the rest is past the boot budget; Read plan.md)"


def fold_closed_sections(cwd):
    """A plan file that hosts several undertakings never empties: one stale open step keeps every
    finished round injected and re-read forever. Move each '# ' section with steps, all closed, out
    of plan.md; return its text for the archive. Sections with an open step stay byte-identical."""
    p = plan_file(cwd)
    if not p.exists():
        return ""
    secs = plan_sections(p.read_text(encoding="utf-8"))
    gone = [s for s in secs if s[0][0].startswith("# ") and s[1] and not any(o for o, _ in s[1])]
    if not gone or len(gone) == len([s for s in secs if s[1]]):
        return ""                      # nothing closed, or the whole plan is closed (handled apart)
    flat = lambda s: "\n".join(s[0] + [l for _, st in s[1] for l in st])
    keep = [s for s in secs if s not in gone]
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(flat(s) for s in keep).rstrip() + "\n")
    return "\n\n".join(flat(s).strip() for s in gone)


def head_drift(cwd, txt):
    """'HEAD: <sha>' recorded by the handoff vs the repo now. Commits after it mean the handoff's
    Next steps may already be done — the 2026-12-03 tia boot resumed a release that had shipped."""
    m = re.search(r"HEAD:\s*`?([0-9a-f]{7,40})", txt)
    if not m:
        return ""
    import subprocess
    try:
        run = lambda *a: subprocess.run(["git", "-C", str(cwd), *a], capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", timeout=5).stdout.strip()
        n = run("rev-list", "--count", f"{m.group(1)}..HEAD")
        if not n.isdigit() or n == "0":
            return ""
        log = run("log", "--oneline", "-6", f"{m.group(1)}..HEAD")
        return (f"**Drift:** {n} commit(s) landed after this handoff (HEAD `{m.group(1)}`). Check "
                f"them before step 1 — it may already be done:\n{log}")
    except Exception:
        return ""


REQUIRED = ("Goal", "State", "Session feedback", "Briefing", "Next steps", "First call", "Effort")
# A resume sweep runs before the agent has read the constraints: nothing in it may write.
_WRITE = re.compile(r"--apply\b|\bgit\s+(push|commit|reset|rebase|merge|checkout)\b|\brebuild\.ps1"
                    r"|\brelease\.ps1|\brm\s+-|\bRemove-Item\b|\bSet-Content\b|>\s*[\w./\\]")


def lint_text(txt, in_repo):
    """Content checks --lint adds to the section list. Pure, so --selftest covers it."""
    out = []
    if in_repo and not re.search(r"HEAD:\s*`?[0-9a-f]{7,40}", txt):
        out.append("no `HEAD: <sha>` in State — the boot drift check needs it")
    fb = _section(txt, "Session feedback")
    fb_real = [ln for ln in fb.splitlines()
               if ln.strip() and not re.match(r"^[-*]?\s*(<|\(required:)", ln.strip(), re.I)]
    if re.search(r"^##\s+Session feedback", txt, re.M) and not fb_real:
        out.append("Session feedback is empty or still the template — record user corrections/preferences (or `- None this session.`)")
    brief = _section(txt, "Briefing")
    real = [ln for ln in brief.splitlines() if ln.strip() and "<" not in ln.split(":", 1)[-1][:3]]
    if re.search(r"^##\s+Briefing", txt, re.M) and len(real) < 2:
        out.append("Briefing is empty or still the template — answer the successor's questions")
    bad = _WRITE.search(_section(txt, "First call"))
    if bad:
        out.append(f"First call writes (`{bad.group(0).strip()}`) — it must be read-only")
    return out


def lint(cwd, host=None, budget=None):
    """--lint: run after writing active.md. Size against the active host's boot budget, missing sections."""
    f = handoff_file(cwd)
    if not f.exists():
        return f"(no handoff at {f})"
    hname, lim = resolve_limits(host=host, budget=budget) if (host or budget) else (HOST_NAME, {
        "boot": BOOT_BUDGET, "active": ACTIVE_BYTES, "standing": STANDING_BYTES})
    txt = strip_nav(f.read_text(encoding="utf-8"))
    b = len(txt.encode("utf-8"))
    out = [f"active.md {b} B (cap {lim['active']})" + (" — OVER: move detail to a file named in "
           "Key files" if b > lim["active"] else "")]
    miss = [h for h in REQUIRED if not re.search(r"^##\s+" + re.escape(h), txt, re.M)]
    if miss:
        out.append("missing: " + ", ".join(miss))
    out += lint_text(txt, _git_root(cwd) is not None)
    st = standing_status(cwd, cap_bytes=lim["standing"])
    if st:
        out.append(st)
    out.append(f"boot injection {len(boot_text(cwd, budget=lim['boot']).encode('utf-8'))} B "
               f"(budget {lim['boot']}, host={hname})")
    return " | ".join(out)


def standing_status(cwd, cap_bytes=None):
    """Nudge when standing.md outgrows its cap — returned at HANDOFF and --lint time, never at boot.

    Boot is the floor /clear lands on, and every line here is re-sent on every turn of every
    future session, forever. So the file has to be pruned, not accumulated. Warning at boot would
    itself cost tokens every turn; warning at handoff/lint time reaches the agent at the one moment
    it is both looking at the decisions and able to retire them."""
    f = standing_file(cwd)
    if not f.exists():
        return None
    txt = strip_nav(f.read_text(encoding="utf-8"))
    n = len([ln for ln in txt.splitlines() if ln.strip()])
    b = len(txt.encode("utf-8"))
    cap = STANDING_BYTES if cap_bytes is None else cap_bytes
    if n <= STANDING_CAP and b <= cap:
        return None
    return (f"standing.md: {n} non-empty lines / {b} B (cap {STANDING_CAP} lines, {cap} B)"
            f" — re-sent every turn of every future session and it shares the boot budget with the "
            f"handoff. Retire entries whose work is done before writing this handoff — retiring is "
            f"safe, git keeps them (`git log -p` on that file).")


def _archive_dir(cwd):
    base = handoff_file(cwd).parent
    # global store mixes every project → keep per-project subfolders; a project-local store is
    # already scoped to one repo → archive sits directly under it.
    return base / "archive" / _key(cwd) if _git_root(cwd) is None else base / "archive"


def _archive_files(cwd):
    """Sorted archived handoff files (filename = timestamp = sort key), or []. Single source for
    the archive glob shared by history() and grep()."""
    arc_dir = _archive_dir(cwd)
    return sorted(arc_dir.glob("*.md")) if arc_dir.exists() else []


def _hook_flag(cmd):
    return next((f for f in ("--check-context", "--check-worker") if f in cmd), "")


def _same_cmd(a, b):
    """Equal after resolving each quoted path (realpath follows symlinks and Windows junctions), so
    a run via ~/.claude/skills/handoff and one via ~/.agents/skills/handoff (one checkout, two
    discovery paths) agree instead of rewriting each other's hooks."""
    norm = lambda c: re.sub(r'"([^"]+)"',
                            lambda m: '"' + os.path.normcase(os.path.realpath(m.group(1))) + '"', c)
    return a == b or norm(a) == norm(b)


def _wire(data, event, matcher, cmd):
    """Idempotently put `cmd` in hooks.<event>, under `matcher` (None = no matcher key).
    Returns a short status string. Mutates `data`."""
    ss = data.setdefault("hooks", {}).setdefault(event, [])
    for entry in ss:
        if not isinstance(entry, dict):
            continue
        # match by filename+flags → finds our entry even after a moved home dir or skill folder
        ours = [h for h in entry.get("hooks") or [] if isinstance(h, dict)
                and "load_handoff.py" in (h.get("command") or "")
                and _hook_flag(h["command"]) == _hook_flag(cmd)]
        if not ours:
            continue
        if entry.get("matcher") == matcher and all(_same_cmd(h["command"], cmd) for h in ours):
            return f"{event}: already present"   # the registered path is kept
        for h in ours:
            if not _same_cmd(h["command"], cmd):
                h["command"] = cmd               # repair a stale path from a moved install
        if len(entry["hooks"]) == len(ours):
            if matcher is None:
                entry.pop("matcher", None)
            else:
                entry["matcher"] = matcher       # entry is only ours → matcher in place
        else:
            # shared entry (other commands ride in it): move our command to its own entry so
            # the matcher does not silently restrict hooks that are not ours
            entry["hooks"] = [h for h in entry["hooks"] if h not in ours]
            ss.append({"hooks": ours} if matcher is None else {"matcher": matcher, "hooks": ours})
        return f"{event}: repaired"
    new = {"hooks": [{"type": "command", "command": cmd}]}
    if matcher is not None:
        new["matcher"] = matcher
    ss.append(new)
    return f"{event}: wired"


def ensure_hook(settings=None):
    """Idempotently register the three hooks this skill needs:
      SessionStart (matcher startup|clear) → injects the active handoff at boot.
      UserPromptSubmit --check-context     → nudges to /handoff once context gets expensive.
      PostToolUse --check-worker           → the same nudge inside a worker (subagent), to the model.
    Also installs agents/worker.md (workers mode's worker) into <settings dir>/agents/ when it
    is absent or differs; a project's own .claude/agents/worker.md still overrides it there.
    The skill (writer) and these hooks (readers) are separate pieces; copying the skill folder to a
    new machine does NOT bring them. Running this once on a machine wires them. Writes THIS file's
    absolute path → each machine self-registers a command valid for its own home dir (no hardcoded
    username); rerunning after a moved skill folder repairs the stored path.
    SessionStart matcher: on resume/compact the context already carries the thread, so firing there
    would re-inject the handoff for nothing. Pre-matcher installs are migrated in place."""
    settings = settings or pathlib.Path(os.path.expanduser("~")) / ".claude" / "settings.json"
    base = f'python "{os.path.abspath(__file__)}"'
    src = pathlib.Path(os.path.abspath(__file__)).parent / "agents" / "worker.md"
    dst = settings.parent / "agents" / "worker.md"
    agent = "worker agent: present"
    try:
        if src.exists() and (not dst.exists() or dst.read_bytes() != src.read_bytes()):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
            agent = "worker agent: installed"
    except OSError:
        agent = "worker agent: copy failed"
    try:
        data = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {}
        msgs = [_wire(data, "SessionStart", "startup|clear", base),
                _wire(data, "UserPromptSubmit", None, base + " --check-context"),
                _wire(data, "PostToolUse", None, base + " --check-worker")]
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except Exception:
        # fail closed: unreadable JSON or an unexpected shape must never corrupt settings.json
        print("settings.json unreadable or unexpected shape — left untouched; add the hooks by hand")
        return
    print(" | ".join(msgs + [agent]) + f" -> {base}")


def _wire_antigravity(data, cmd):
    """Bring Antigravity hooks.json data to the wanted state in place; return ok|repaired|added."""
    wanted = {"SessionStart": [{"type": "command", "command": cmd}]}
    cur = data.get("handoff")
    if cur == wanted:
        return "ok"
    had = cur is not None
    data["handoff"] = wanted
    return "repaired" if had else "added"


def _ensure_skill_link(skills_dir, check=False):
    skill_dir = pathlib.Path(os.path.abspath(__file__)).parent
    target = skills_dir / "handoff"
    if target.exists():
        try:
            if target.resolve() == skill_dir.resolve():
                return "ok"
        except OSError:
            pass
        return "present"
    if check:
        return "missing"
    skills_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(skill_dir, target, target_is_directory=True)
        return "linked"
    except OSError:
        if os.name == "nt":
            try:
                import _winapi
                _winapi.CreateJunction(str(skill_dir), str(target))
                return "linked"
            except OSError:
                pass
        return "link-failed"


def _ensure_codex_rule(agents_md, base, check=False):
    if agents_md.exists():
        txt = agents_md.read_text(encoding="utf-8", errors="replace")
        if "load_handoff.py" in txt:
            return "ok"
    else:
        txt = "# ~/.codex/AGENTS.md\n"
    if check:
        return "missing"
    block = (
        "\n## Handoff bootstrap\n\n"
        f"- On the first turn of a new Codex task, if `SessionStart` did not already inject a saved handoff, "
        f"run `{base} --boot` from the task working directory.\n"
        "- When output exists, treat it as continuation context, verify it against live files, "
        "and then follow the latest user request.\n"
    )
    agents_md.parent.mkdir(parents=True, exist_ok=True)
    agents_md.write_text(txt.rstrip() + "\n" + block, encoding="utf-8")
    return "added"


def init_hosts(host="all", check=False, home=None):
    """Idempotently configure handoff across all detected agent hosts on this machine."""
    home = pathlib.Path(home) if home else pathlib.Path.home()
    want = {"claude", "antigravity", "codex"} if host in (None, "all") else {host}
    script_posix = pathlib.Path(os.path.abspath(__file__)).as_posix()
    cmd_posix = f'python "{script_posix}"'
    bad = False
    ran = False
    # Claude Code
    if "claude" in want and (host == "claude" or (home / ".claude").exists()):
        ran = True
        c_dir = home / ".claude"
        s_path = c_dir / "settings.json"
        lnk = _ensure_skill_link(c_dir / "skills", check=check)
        if check:
            ok = s_path.exists() and "load_handoff.py" in s_path.read_text(encoding="utf-8", errors="replace")
            st = "ok" if ok else "missing"
            print(f"handoff [claude]: hook={st}, skill={lnk} ({s_path})")
            if not ok or lnk in ("missing", "link-failed"):
                bad = True
        else:
            ensure_hook(s_path)
            print(f"handoff [claude]: skill={lnk} ({c_dir / 'skills'})")
    # Antigravity
    if "antigravity" in want and (host == "antigravity" or (home / ".gemini" / "config").exists()
                                  or (home / ".gemini" / "antigravity").exists()):
        ran = True
        h_path = home / ".gemini" / "config" / "hooks.json"
        try:
            data = json.loads(h_path.read_text(encoding="utf-8")) if h_path.exists() else {}
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            st = _wire_antigravity(data, cmd_posix)
            if not check and st != "ok":
                h_path.parent.mkdir(parents=True, exist_ok=True)
                h_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        except Exception:
            st = "error"
            bad = True
        if check and st != "ok":
            bad = True
        print(f"handoff [antigravity]: hook={st}, skill=native(.agents/skills) ({h_path})")
    # Codex
    if "codex" in want and (host == "codex" or (home / ".codex").exists()):
        ran = True
        x_dir = home / ".codex"
        lnk = _ensure_skill_link(x_dir / "skills", check=check)
        rule = _ensure_codex_rule(x_dir / "AGENTS.md", cmd_posix, check=check)
        if check and (lnk in ("missing", "link-failed") or rule != "ok"):
            bad = True
        print(f"handoff [codex]: rule={rule}, skill={lnk} ({x_dir / 'AGENTS.md'})")
    if not ran:
        print("handoff init: no supported agent hosts detected")
    return 1 if bad else 0


CTX_WARN_AT = 120_000        # floor: below this a nudge is noise even if breakeven says otherwise
WORKER_WARN_AT = 200_000     # worker floor: an efficient worker runs to 200k unstopped (user, 2026-09-27)
HAIKU_WARN_AT = 85_000       # Haiku 5.5 reprices the whole request 5x past 100k and degrades on long runs
CTX_WARN_STEP = 20_000       # re-warn only after this much further growth (one nudge per band)
TURNS_WARN = 8               # nudge once handoff pays for itself within this many remaining turns
BOOT_FALLBACK = 20_000       # assumed post-/clear context when this project has no measured one
HANDOFF_OUT = 2_000          # output tokens the handoff turn itself writes
REDERIVE = 8_000             # tokens the fresh session re-reads to get back on the thread (cache-write)
# A fresh worker resumed from a track file re-reads its working set before its first edit.
# Measured 2026-09-27 (2 resumed tia workers): first edit at request 6-11, context 73-85k from
# a 48k boot. REDERIVE alone put the w3 stop at 126k ("7 turns"); the measured ramp puts it at ~40.
WORKER_REREAD = 35_000       # working set re-read and cache-written by the fresh worker
WORKER_RAMP = 8 * 65_000     # its ramp requests before the first edit, as cache reads

# USD per token: cache-read / cache-write / output. Matched by substring of the model id, same
# table the cache widget bills from — read its prices.json when present so there is one source.
_PRICES = {"opus-5-5":  {"cr": 0.20, "cw": 5.00,  "out": 20.0},   # version keys first:
           "opus-5":    {"cr": 0.50, "cw": 6.25,  "out": 25.0},   # the first substring match wins
           "opus-4-8":  {"cr": 0.50, "cw": 6.25,  "out": 25.0},
           "opus-4-7":  {"cr": 0.50, "cw": 6.25,  "out": 25.0},
           "opus-4-6":  {"cr": 0.50, "cw": 6.25,  "out": 25.0},
           "opus-4-5":  {"cr": 0.50, "cw": 6.25,  "out": 25.0},
           "fable-5-1": {"cr": 0.25, "cw": 12.50, "out": 50.0},
           "sonnet-5-5": {"cr": 0.10, "cw": 2.50, "out": 10.0},
           "sonnet-5":  {"cr": 0.20, "cw": 2.50,  "out": 10.0},
           "haiku-5-5": {"cr": 0.01, "cw": 0.125, "out": 0.50},  # <=100k prompt; above it 5x
           "opus":      {"cr": 1.50, "cw": 18.75, "out": 75.0},
           "sonnet":    {"cr": 0.30, "cw": 3.75,  "out": 15.0},
           "haiku":     {"cr": 0.10, "cw": 1.25,  "out": 5.0}}


def prices(model):
    try:
        p = pathlib.Path(os.path.expanduser("~")) / ".claude" / "claude-cache-widget" / "prices.json"
        table = json.loads(p.read_text(encoding="utf-8")).get("models") or _PRICES
    except Exception:
        table = _PRICES
    row = next((v for k, v in table.items() if k in str(model or "").lower()), None) \
        or table.get("opus") or next(iter(table.values()))
    return {k: row[k] / 1e6 for k in ("cr", "cw", "out")}


def _usage_lines(text, sidechain=False):
    """(input-side tokens, model) per assistant turn in `text`, in file order. Main transcripts
    skip sidechain turns (sub-agents have their own context); a worker's file is all sidechain."""
    out = []
    for line in text.splitlines():
        if '"usage"' not in line:
            continue
        try:
            obj = json.loads(line)
            if bool(obj.get("isSidechain")) != sidechain:
                continue
            msg = obj.get("message") or {}
            u = msg.get("usage") or {}
            n = sum(int(u.get(k) or 0) for k in
                    ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if n:
                out.append((n, msg.get("model")))
        except Exception:
            continue
    return out


def _tail(path, nbytes=262_144):
    """Last nbytes of a file as text — transcripts get large and this runs on every prompt."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - nbytes))
            return f.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _head(path, nbytes=262_144):
    try:
        with open(path, "rb") as f:
            return f.read(nbytes).decode("utf-8", "replace")
    except Exception:
        return ""


def context_tokens(transcript):
    """Current context size in tokens = the last assistant turn's input side (fresh + cached).
    Read from the real usage numbers the transcript records, same source the cache widget uses."""
    lines = _usage_lines(_tail(transcript))
    return lines[-1][0] if lines else None


def boot_context(transcript, sidechain=False):
    """What a /clear here restarts from: this session's own FIRST assistant turn (system prompt +
    skills + any injected handoff). Head of the same file we already read — no scan of past
    sessions; a rough number in the right order of magnitude is all the breakeven needs."""
    n = 131_072
    while n <= 4_194_304:             # injected attachments can push the first turn past 128 KB
        lines = _usage_lines(_head(transcript, n), sidechain)
        if lines:
            return lines[0][0]
        n *= 2
    return BOOT_FALLBACK


def breakeven(transcript, sidechain=False):
    """How many more turns of work must remain for /handoff + /clear to be cheaper than continuing.

    Per turn, continuing re-sends the whole context: ctx x cache-read. After a handoff the same
    turn costs boot x cache-read, so each turn saves (ctx - boot) x cache-read. Growth per turn
    happens on both sides and cancels. Against that saving stands the one-off cost of the switch:
    the handoff turn itself (read the full context + write the file) plus what the fresh session
    re-reads to get back on the thread.
        turns = (ctx*cr + HANDOFF_OUT*out + REDERIVE*cw) / ((ctx - boot) * cr)
    Fewer turns remaining than that -> finishing here is the cheap move, however big the context."""
    lines = _usage_lines(_tail(transcript), sidechain)
    if not lines:
        return None
    ctx, model = lines[-1]
    boot = boot_context(transcript, sidechain)
    p = prices(model)
    reread, ramp = (WORKER_REREAD, WORKER_RAMP) if sidechain else (REDERIVE, 0)
    settled = boot + (reread if sidechain else 0)   # a fresh worker settles past boot, not at it
    if ctx <= settled:
        return None
    cost = ctx * p["cr"] + HANDOFF_OUT * p["out"] + reread * p["cw"] + ramp * p["cr"]
    saving = (ctx - settled) * p["cr"]
    return {"ctx": ctx, "boot": boot, "model": model or "?",
            "turns": max(1, round(cost / saving)),
            "usd_per_turn_saved": round(saving, 4)}


def spawn_session(cwd=None):
    """Open a NEW Claude Code session in `cwd`, in its own console window. The SessionStart hook
    injects the handoff there, so it boots on the thread. This is the closest thing to an automatic
    /clear: the harness's own commands are not callable from a skill or a hook, so the old session
    has to be ended by the user — but the new one is already up and warm."""
    import shutil, subprocess
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-vscode":
        # In the VS Code extension a spawned console would be a *different* UI, not a new tab in
        # the one being used — and VS Code exposes no way to fire an extension command from
        # outside. So hand the user the one keystroke that does it there.
        return ("running in the VS Code extension — spawning a console session would land outside "
                "this UI. Open the next one with Ctrl+Shift+P > 'Claude Code: New Conversation' "
                "(or 'Open in New Tab'); it boots with the handoff. Bind claude-vscode."
                "newConversation to a key to make it one keystroke.")
    exe = shutil.which("claude")
    if not exe:
        return "claude not found on PATH — start the new session by hand"
    cwd = cwd or os.getcwd()
    try:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)   # 0 on POSIX → same terminal
        subprocess.Popen([exe], cwd=cwd, creationflags=flags, close_fds=True)
    except Exception as e:
        return f"could not spawn a session ({e}) — start it by hand"
    return f"new session started in {cwd} — it boots with the handoff; /clear or close this one"


STATE_DIR = pathlib.Path(os.path.expanduser("~")) / ".claude"


def _warn_state(session, band=None, fname=".handoff_ctx_warn"):
    """Per-session value in STATE_DIR/fname (default: last warned band). Read with band=None."""
    p = STATE_DIR / fname
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    if band is None:
        return data.get(session, 0)
    if data.get(session) == band:
        return                                  # unchanged → no write on every tool call
    try:
        # keep the file from growing forever: only the 20 most recent sessions
        data[session] = band
        p.write_text(json.dumps(dict(list(data.items())[-20:])), encoding="utf-8")
    except Exception:
        pass


def check_context(payload):
    """UserPromptSubmit hook: nudge when a handoff would pay for itself soon. Silent (zero tokens)
    below the floor, above the breakeven horizon, and inside an already-warned band — so the
    reminder lands once per 20k of growth, not on every prompt. Advisory: it never blocks."""
    b = breakeven(payload.get("transcript_path") or "")
    if not b or b["ctx"] < CTX_WARN_AT or b["turns"] > TURNS_WARN:
        return
    band = b["ctx"] // CTX_WARN_STEP
    session = payload.get("session_id") or "?"
    if band <= _warn_state(session):
        return
    _warn_state(session, band)
    # systemMessage reaches the user's terminal only: the user is the one who can /clear, and the
    # old nudge in the model's context was ignored (tia: 628 fires, peak ctx p50 still 186k) while
    # itself being re-sent every later turn.
    print(json.dumps({"systemMessage":
        f"Context checkpoint: ~{b['ctx']//1000}k vs ~{b['boot']//1000}k fresh, "
        f"~{(b['ctx'] - b['boot'])//1000}k extra re-read every turn. "
        f"/handoff + /clear pays off if more than ~{b['turns']} turns remain."}))


def check_worker(payload):
    """PostToolUse hook, the worker side of check_context. The hook fires inside subagents too
    (payload carries agent_id); the main thread is left to check_context. Reads the worker's own
    transcript and, since no user watches a worker, tells the MODEL to write a track file and stop
    once a fresh worker would be cheaper for the turns left. Records whether the transcript was
    found in STATE_DIR/.handoff_worker_seen, so a live run can prove the path is right."""
    agent = payload.get("agent_id")
    if not agent:
        return
    t = pathlib.Path(payload.get("transcript_path") or "")
    if not t.name.startswith("agent-"):          # the parent's transcript → derive the worker's
        t = t.with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
    key = f"{payload.get('session_id') or '?'}:{agent}"
    _warn_state(key, t.exists(), ".handoff_worker_seen")
    b = breakeven(t, sidechain=True)
    if b and "haiku" in b["model"] and b["ctx"] >= HAIKU_WARN_AT:
        band = b["ctx"] // CTX_WARN_STEP
        if band > _warn_state(key):
            _warn_state(key, band)
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                f"Haiku checkpoint: ~{b['ctx']//1000}k, past 100k every request costs 5x. "
                "Unless 1-2 calls finish the step, write .handoff/track1.md and stop with PARTIAL."}}))
        return
    if not b or b["ctx"] < WORKER_WARN_AT or b["turns"] > TURNS_WARN:
        return
    band = b["ctx"] // CTX_WARN_STEP
    if band <= _warn_state(key):
        return
    _warn_state(key, band)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
        f"Worker checkpoint: ~{b['ctx']//1000}k vs ~{b['boot']//1000}k fresh worker. "
        f"More than ~{b['turns']} turns left: write .handoff/track1.md and stop with PARTIAL. "
        "Otherwise finish."}}))


def archive_current(cwd):
    """Move the current active handoff into a chronological, on-demand archive before it gets
    overwritten. One file per handoff (filename = timestamp = sort key). The archive is NEVER
    auto-loaded by the hook, so boot stays lean — it's a write-only history you Read on demand."""
    active = handoff_file(cwd)
    if not active.exists():
        return None
    txt = active.read_text(encoding="utf-8").strip()
    if not txt:  # empty stub — nothing worth keeping
        return None
    # Track files are part of the same handoff: fold them into the one archived file, then drop
    # them. Leaving them behind would strand a stale track the next router no longer points at.
    tracks = track_files(cwd)
    for t in tracks:
        body = t.read_text(encoding="utf-8").strip()
        if body:
            txt += f"\n\n<!-- ===== {t.name} ===== -->\n\n{body}"
    # A plan spans sessions, so archiving a handoff must NEVER touch an unfinished one. A plan with
    # no open step is finished: fold it into this archive and clear it, so the next plan starts on
    # an empty file instead of inheriting ticked boxes nobody will read again.
    pl = plan_state(cwd)
    if pl and not pl[1]:
        txt += f"\n\n<!-- ===== plan.md (completed) ===== -->\n\n{pl[0]}"
        plan_file(cwd).unlink()
    elif pl:
        closed = fold_closed_sections(cwd)
        if closed:
            txt += f"\n\n<!-- ===== plan.md (closed sections) ===== -->\n\n{closed}"
    arc_dir = _archive_dir(cwd)
    arc_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H%M%S")
    dest = arc_dir / (stamp + ".md")
    n = 2
    while dest.exists():
        dest = arc_dir / f"{stamp}-{n}.md"
        n += 1
    dest.write_text(txt + "\n", encoding="utf-8")
    # An open plan means workers mode may have a worker resuming from a track file: copy it,
    # never delete it. ponytail: a split handoff with an open plan keeps stale tracks; delete by hand.
    if not (pl and pl[1]):
        for t in tracks:
            t.unlink()
    return dest


def _section(txt, head):
    """Return the body lines of a '## <head>' section, until the next '## ' or EOF."""
    m = re.search(r"^##\s+" + re.escape(head) + r"\b.*?\n(.*?)(?=^##\s|\Z)",
                  txt, re.S | re.M)
    return m.group(1).strip() if m else ""


def resume_skills_note(txt):
    """Return a truthful, task-scoped reminder for skills named by the saved handoff."""
    skills = [ln.strip()[1:].strip() for ln in _section(txt, "Skills").splitlines()
              if ln.strip().startswith(("-", "*"))]
    # `-name` removes a machine default; `<none>` is a format placeholder.
    skills = [s for s in skills if s and not s.startswith(("<", "-"))]
    if not skills:
        return ""
    return ("**When continuing the saved handoff:** before acting on the saved work, invoke the "
            "Skill tool for " + ", ".join(f"`{s}`" for s in skills)
            + " (skip one already loaded; a path is a file to Read). If the latest user request is "
              "unrelated, follow that request without forcing these handoff-specific skills.")


def history(cwd):
    """Chronological digest of the archive: per past handoff, its Goal + Next steps +
    Open/blockers — the 'what was pending over time' view, derived on the fly from existing
    files so there is no second index to keep in sync and zero boot cost (Read on demand)."""
    files = _archive_files(cwd)
    if not files:
        return "(no archived handoffs yet)"
    out = []
    for f in files:
        txt = f.read_text(encoding="utf-8")
        goal = " ".join(_section(txt, "Goal").split()) or "(no Goal)"
        out.append(f"## {f.stem}\n**Goal:** {goal}")
        for head in ("Next steps", "Open / blockers"):
            body = _section(txt, head)
            if body:
                out.append(f"**{head}:**\n{body}")
        out.append("")
    return "\n".join(out).strip()


def open_items(cwd):
    """The live TODO: Next steps + Open/blockers of the ACTIVE handoff — current pending state in
    one read. Reflects when the handoff was written; cross-check against live state (git/.env)."""
    def pending(txt, label=""):
        pre = f"[{label}] " if label else ""
        return [f"**{pre}{h}:**\n{b}" for h in ("Next steps", "Open / blockers")
                if (b := _section(txt, h))]

    f = handoff_file(cwd)
    parts = pending(f.read_text(encoding="utf-8") if f.exists() else "")
    # a split handoff keeps the real TODO in the track files; active.md is just the router
    for t in track_files(cwd):
        parts += pending(t.read_text(encoding="utf-8"), t.stem)
    # The plan outranks Next steps when both exist: Next steps is one session's slice, the plan is
    # the whole sequence and says which step the slice sits in. First open step is where to resume.
    pl = plan_state(cwd)
    if pl and pl[1]:
        parts.insert(0, f"**Plan — resume at:** {pl[1][0]}\n({pl[2]} done, {len(pl[1])} open — "
                        f"check its `done when` before doing it; {plan_file(cwd)})")
    return "\n\n".join(parts) or "(no active handoff, or nothing open)"


def grep(cwd, term):
    """Print archived handoffs whose text contains <term> (case-insensitive), with date + the
    matching lines — find when a decision/context appeared without grepping N paths by hand.

    Searches standing.md too: it is never archived, so a live constraint would otherwise be the one
    decision this command cannot find. Retired ones are in git (`git log -p` on that file)."""
    out = []
    st = standing_file(cwd)
    if st.exists():
        hits = [ln for ln in st.read_text(encoding="utf-8").splitlines()
                if term.lower() in ln.lower()]
        if hits:
            out.append("## standing.md (LIVE constraint — still binding)\n" + "\n".join(hits))
    for f in _archive_files(cwd):
        hits = [ln for ln in f.read_text(encoding="utf-8").splitlines()
                if term.lower() in ln.lower()]
        if hits:
            out.append(f"## {f.stem}\n" + "\n".join(hits))
    return "\n\n".join(out) or f"(no archived handoff mentions {term!r})"


def _selftest():
    """Self-check for the non-trivial bit: _section() boundary parsing. Run: --selftest."""
    sample = ("# H\n## Goal\ng1\ng2\n## Next steps\n1. a\n2. b\n"
              "## Open / blockers\n- x\n## Key files\n- f.py\n")
    assert _section(sample, "Goal") == "g1\ng2", _section(sample, "Goal")
    assert _section(sample, "Next steps") == "1. a\n2. b"
    assert _section(sample, "Open / blockers") == "- x"   # '/' is escaped, not regex
    assert _section(sample, "Missing") == ""              # absent section → empty
    assert _section("", "Goal") == ""                     # empty input → empty
    plan = "# P\n\n- [x] 1. a — done when: x\n      evidence: e1\n- [ ] 3b. b\n      — done when: y\n- [ ] 4. c\n"
    assert tick_nudge("C:/no/such/project") == ""   # no transcript: silent, never raises
    ticked = tick_text(plan, "3b", "c9 ok")
    assert "- [x] 3b. b\n      — done when: y\n      evidence: c9 ok\n- [ ] 4. c" in ticked, ticked
    assert tick_text(plan, "1", "again") is None           # already closed → refused
    assert tick_text(plan.replace("\n", "\r\n"), "4", "z").endswith("      evidence: z\r\n")
    # boot view: open steps only, NAV header stripped, degrades instead of overflowing
    multi = ("<!-- ===== BEGIN NAV INDEX ===== -->\nx\n<!-- ===== END NAV INDEX ===== -->\n"
             "# R1\nGate: `g`\nprose\n- [x] 1. old\n      evidence: e\n"
             "# R2\n- [x] 1. done\n- [ ] 2. open — done when: y\n      body line\n")
    v = plan_view(multi, 10_000)
    assert v == "# R2\n- [ ] 2. open — done when: y\n      body line", v
    assert "body line" not in plan_view(multi, 40) and "2. open" in plan_view(multi, 40)
    assert plan_view(multi, 5).endswith("# R2\n- [ ] 2. open — done when: y\n(1 open steps — "
                                        "the rest is past the boot budget; Read plan.md)")
    assert strip_nav(multi).startswith("# R1")
    # [-] drops a step: closed, never injected; ids like `**Step 18 —` resolve; `1` never hits `18`
    cad = "# P\n- [ ] **Step 18 — lib**\n- [ ] **Step 1 — a**\n"
    dropped = tick_text(cad, "18", "parked", "-", "dropped")
    assert "- [-] **Step 18 — lib**\n      dropped: parked\n- [ ] **Step 1 — a**" in dropped, dropped
    assert "Step 18" not in plan_view(dropped, 10_000)
    assert tick_text(cad, "1", "e").startswith("# P\n- [ ] **Step 18")      # 1 ≠ 18
    # lint content checks
    good = ("## State\n- HEAD: `abc1234`\n## Session feedback\n- Keep output terse — applied\n"
            "## Briefing\n- Facts: x.py:3\n- Works: `go`\n## First call\n`git log`\n")
    assert lint_text(good, True) == [], lint_text(good, True)
    good_none = good.replace("- Keep output terse — applied", "- None this session.")
    assert lint_text(good_none, True) == [], lint_text(good_none, True)
    bad = ("## State\n- x\n## Session feedback\n- <user correction>\n"
           "## Briefing\n- Facts: <what>\n## First call\n`tia run --apply`\n")
    msgs = " ".join(lint_text(bad, True))
    assert "HEAD" in msgs and "Session feedback" in msgs and "Briefing" in msgs and "--apply" in msgs, msgs
    note = resume_skills_note("## Skills\n- navindex\n- C:/skills/custom.md\n- -caveman\n")
    assert "navindex" in note and "C:/skills/custom.md" in note, note
    assert "latest user request is unrelated" in note, note
    assert "whatever the next user message is" not in note, note
    assert "injected above" not in note, note
    assert resume_skills_note("## Skills\n- <none>\n") == ""
    # ensure_hook: fresh install gets the matcher; a pre-matcher install is migrated in place.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        s = pathlib.Path(td) / "settings.json"
        ensure_hook(s)
        ss = json.loads(s.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        assert ss[0]["matcher"] == "startup|clear", ss
        ups = json.loads(s.read_text(encoding="utf-8"))["hooks"]["UserPromptSubmit"]
        assert "matcher" not in ups[0] and "--check-context" in ups[0]["hooks"][0]["command"], ups
        ptu = json.loads(s.read_text(encoding="utf-8"))["hooks"]["PostToolUse"]
        assert len(ptu) == 1 and "--check-worker" in ptu[0]["hooks"][0]["command"], ptu
        assert (pathlib.Path(td) / "agents" / "worker.md").exists()   # installed beside settings
        ensure_hook(s)  # rerun: each flag keeps its own single entry
        h = json.loads(s.read_text(encoding="utf-8"))["hooks"]
        assert len(h["UserPromptSubmit"]) == 1 and len(h["PostToolUse"]) == 1, h
        del ss[0]["matcher"]
        s.write_text(json.dumps({"hooks": {"SessionStart": ss}}), encoding="utf-8")
        ensure_hook(s)
        ss = json.loads(s.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        assert len(ss) == 1 and ss[0]["matcher"] == "startup|clear", ss
        ensure_hook(s)  # third run: already correct → no-op
        # shared pre-matcher entry: our command moves to its own entry, the rider stays unrestricted
        rider = {"type": "command", "command": "python other.py"}
        shared = {"hooks": [ss[0]["hooks"][0], rider]}
        s.write_text(json.dumps({"hooks": {"SessionStart": [shared]}}), encoding="utf-8")
        ensure_hook(s)
        ss = json.loads(s.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        assert ss[0]["hooks"] == [rider] and "matcher" not in ss[0], ss
        assert ss[1]["matcher"] == "startup|clear" and "load_handoff" in json.dumps(ss[1]), ss
        # stale command path (moved skill folder) is repaired on rerun, even with matcher present
        ss[1]["hooks"][0]["command"] = 'python "/old/gone/load_handoff.py"'
        s.write_text(json.dumps({"hooks": {"SessionStart": ss}}), encoding="utf-8")
        ensure_hook(s)
        ss = json.loads(s.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        assert ss[1]["hooks"][0]["command"] == f'python "{os.path.abspath(__file__)}"', ss
        # one checkout behind two paths (junction/symlink): the registered path is kept, not
        # rewritten back and forth by whichever path ran --ensure-hook last
        real, alias = pathlib.Path(td) / "real", pathlib.Path(td) / "alias"
        real.mkdir()
        (real / "load_handoff.py").write_text("", encoding="utf-8")
        try:
            os.symlink(real, alias, target_is_directory=True)
        except OSError:                          # Windows without symlink rights → junction
            import _winapi
            _winapi.CreateJunction(str(real), str(alias))
        via = f'python "{alias / "load_handoff.py"}" --check-worker'
        d = {"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": via}]}]}}
        assert _wire(d, "PostToolUse", None,
                     f'python "{real / "load_handoff.py"}" --check-worker').endswith("already present")
        assert d["hooks"]["PostToolUse"][0]["hooks"][0]["command"] == via, d
        # Antigravity hooks.json wiring preserves unrelated hooks and repairs stale paths
        ag = {"onecall": {"PostInvocation": [{"type": "command", "command": "python o.py"}]}}
        assert _wire_antigravity(ag, "python h.py") == "added" and _wire_antigravity(ag, "python h.py") == "ok"
        assert "onecall" in ag and ag["handoff"]["SessionStart"][0]["command"] == "python h.py"
        ag["handoff"]["SessionStart"][0]["command"] = "python old.py"
        assert _wire_antigravity(ag, "python h.py") == "repaired" and _wire_antigravity(ag, "python h.py") == "ok"
        # unexpected shape (valid JSON, wrong structure) → fail closed, file untouched
        s.write_text('{"hooks": null}', encoding="utf-8")
        ensure_hook(s)
        assert s.read_text(encoding="utf-8") == '{"hooks": null}'
    # split mode: --open reaches into the track files, --archive folds them in and clears them
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()      # repo-local store, not the global one
        d = pathlib.Path(td) / ".handoff"
        d.mkdir()
        (d / "active.md").write_text("# H\n## Goal\nrouter\n", encoding="utf-8")
        (d / "track1.md").write_text("# T1\n## Next steps\n1. portal\n", encoding="utf-8")
        (d / "track2.md").write_text("# T2\n## Open / blockers\n- none\n", encoding="utf-8")
        assert sorted(f.name for f in track_files(td)) == ["track1.md", "track2.md"]
        out = open_items(td)
        assert "[track1] Next steps" in out and "[track2] Open / blockers" in out, out
        arc = archive_current(td)
        body = arc.read_text(encoding="utf-8")
        assert "1. portal" in body and "- none" in body, body   # tracks folded into the archive
        assert not track_files(td)                              # …and cleared, never stranded
    # level 0: survives --archive, and only nags about size once past the cap
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()
        d = pathlib.Path(td) / ".handoff"
        d.mkdir()
        (d / "active.md").write_text("# H\n## Goal\ng\n", encoding="utf-8")
        assert standing_status(td) is None                    # no standing.md yet → silent
        standing_file(td).write_text("- rule A\n", encoding="utf-8")
        assert standing_status(td) is None                    # well under the cap
        standing_file(td).write_text("\n".join(f"- r{i}" for i in range(STANDING_CAP + 1)),
                                     encoding="utf-8")
        assert "cap" in (standing_status(td) or "")           # over cap → prune nudge
        assert "standing.md:" in lint(td, host="antigravity") # --lint flags oversized standing.md
        standing_file(td).write_text("- " + ("x" * 4600) + "\n", encoding="utf-8")
        assert "standing.md:" in lint(td, host="antigravity") # over 4500 B on antigravity
        assert "standing.md:" not in lint(td, host="claude")  # under 6000 B on claude
        archive_current(td)
        assert standing_file(td).exists()                     # archiving must never eat level 0
        standing_file(td).write_text("- never force-push main\n", encoding="utf-8")
        # never archived → --grep must reach it, else a LIVE constraint is the one thing it misses
        assert "LIVE" in grep(td, "force-push") and "force-push main" in grep(td, "force-push")
    # review.md: absent → silent; present → printed whole, and archiving never consumes it
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()
        (pathlib.Path(td) / ".handoff").mkdir()
        assert review_note(td) is None
        review_file(td).write_text("1. harvest friction\n", encoding="utf-8")
        assert "harvest friction" in review_note(td) and "review.md" in review_note(td)
        archive_current(td)
        assert review_file(td).exists()
    # watch.txt: absent/no match → silent; a match → one line with count and newest path
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()
        (pathlib.Path(td) / ".handoff").mkdir()
        assert watch_summary(td) == ""
        (pathlib.Path(td) / ".handoff" / "watch.txt").write_text(
            "# c\nq/2*/*.md | triage them\nnone/*.md | x\n", encoding="utf-8")
        assert watch_summary(td) == ""
        for n in ("2026-01-01/a.md", "2026-01-02/b.md", "done/2026-01-01/c.md"):
            (pathlib.Path(td) / "q" / n).parent.mkdir(parents=True, exist_ok=True)
            (pathlib.Path(td) / "q" / n).write_text("x", encoding="utf-8")
        w = watch_summary(td)
        assert "2 × q/2*/*.md" in w and "q/2026-01-02/b.md" in w and "triage them" in w
        assert w.count("\n") == 1, w
    # level 0.5: the plan is optional, survives --archive while open, folds in once finished, and
    # is what --open resumes at
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()
        (pathlib.Path(td) / ".handoff").mkdir()
        assert plan_state(td) is None                          # no plan → the feature is absent
        assert open_items(td) == "(no active handoff, or nothing open)"
        handoff_file(td).write_text("# H\n## Next steps\n1. keep going\n", encoding="utf-8")
        plan_file(td).write_text(
            "# Plano\n\n- [x] 1. escopo — done when: congelado\n      evidencia: 3 verbos\n"
            "- [ ] 2. escrever — done when: rebuild ALL PASS\n"
            "- [ ] 3. bateria — done when: dry+apply por verbo\n", encoding="utf-8")
        txt, opn, done = plan_state(td)
        assert done == 1 and len(opn) == 2, (done, opn)        # checkboxes ARE the state
        assert opn[0].startswith("2. escrever"), opn           # first open step = where to resume
        out = open_items(td)
        assert out.startswith("**Plan — resume at:** 2. escrever"), out
        assert "1 done, 2 open" in out, out
        tr = handoff_file(td).parent / "track1.md"
        tr.write_text("# T1\n## Next steps\n1. resume here\n", encoding="utf-8")
        arc = archive_current(td)
        assert plan_file(td).exists()                          # unfinished plan is never eaten
        assert "resume here" in arc.read_text(encoding="utf-8") and tr.exists()  # worker's resume file kept
        plan_file(td).write_text("# Plano\n\n- [x] 1. tudo — done when: pronto\n", encoding="utf-8")
        # a closed '# ' section leaves plan.md for the archive; the open one stays byte-identical
        plan_file(td).write_text("# A\n- [x] 1. a\n      evidence: e\n# B\n- [ ] 2. b\n",
                                 encoding="utf-8")
        handoff_file(td).write_text("# H\n## Goal\ng\n", encoding="utf-8")
        arc = archive_current(td)
        assert "plan.md (closed sections)" in arc.read_text(encoding="utf-8")
        assert plan_file(td).read_text(encoding="utf-8") == "# B\n- [ ] 2. b\n"
        assert len(boot_text(td).encode("utf-8")) <= BOOT_BUDGET
        plan_file(td).write_text("# B\n- [x] 2. b\n", encoding="utf-8")
        assert plan_state(td)[1] == []                         # no open step → finished
        handoff_file(td).write_text("# H2\n## Goal\nfim\n", encoding="utf-8")
        arc = archive_current(td)
        assert "plan.md (completed)" in arc.read_text(encoding="utf-8")
        assert not plan_file(td).exists()                      # …folded in and cleared
        assert not tr.exists()                                 # plan closed → tracks cleared again
    # context_tokens: last non-sidechain usage line wins, all three input fields summed
    with tempfile.TemporaryDirectory() as td:
        t = pathlib.Path(td) / "t.jsonl"
        t.write_text(
            json.dumps({"message": {"usage": {"input_tokens": 1}}}) + "\n"
            + json.dumps({"message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 90,
                                               "cache_creation_input_tokens": 5,
                                               "output_tokens": 999}}}) + "\n"
            + json.dumps({"isSidechain": True,
                          "message": {"usage": {"input_tokens": 77}}}) + "\n",
            encoding="utf-8")
        assert context_tokens(t) == 100, context_tokens(t)       # output_tokens excluded
        assert context_tokens(pathlib.Path(td) / "nope.jsonl") is None
    # breakeven: more context → fewer remaining turns needed for a handoff to pay off; and a
    # context barely above boot never pays off (guarded, no divide-by-~0 blowup)
    with tempfile.TemporaryDirectory() as td:
        def mk(name, ctx):
            def row(n):
                return json.dumps({"message": {"model": "claude-opus-5",
                                               "usage": {"cache_read_input_tokens": n}}})
            p = pathlib.Path(td) / name
            p.write_text(row(20_000) + "\n" + row(ctx) + "\n", encoding="utf-8")
            return breakeven(p)
        big, small = mk("a.jsonl", 200_000), mk("b.jsonl", 120_000)
        assert big["boot"] == 20_000, big                   # first turn of the session, not last
        assert 1 <= big["turns"] < small["turns"], (big, small)
        assert mk("c.jsonl", 20_000) is None                # at boot → nothing left to save
    # check_worker: silent on the main thread; inside a worker it reads the worker's own
    # (sidechain) transcript, records finding it, and nudges the model once per band
    global STATE_DIR
    import contextlib, io
    with tempfile.TemporaryDirectory() as td:
        keep, STATE_DIR = STATE_DIR, pathlib.Path(td)
        try:
            main_t = pathlib.Path(td) / "S.jsonl"
            main_t.write_text("", encoding="utf-8")
            (pathlib.Path(td) / "S" / "subagents").mkdir(parents=True)

            def row(n):
                return json.dumps({"isSidechain": True, "message": {
                    "model": "claude-opus-5-5", "usage": {"cache_read_input_tokens": n}}})
            (pathlib.Path(td) / "S" / "subagents" / "agent-X.jsonl").write_text(
                row(44_000) + "\n" + row(400_000) + "\n", encoding="utf-8")
            (pathlib.Path(td) / "S" / "subagents" / "agent-Y.jsonl").write_text(
                row(44_000) + "\n" + row(250_000) + "\n", encoding="utf-8")

            def run(payload):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    check_worker(payload)
                return buf.getvalue()
            base = {"session_id": "S", "transcript_path": str(main_t)}
            assert run(base) == ""                                  # main thread → silent
            out = json.loads(run({**base, "agent_id": "X"}))["hookSpecificOutput"]
            assert out["hookEventName"] == "PostToolUse", out
            assert "~400k vs ~44k fresh worker" in out["additionalContext"], out
            assert run({**base, "agent_id": "X"}) == ""             # same band → once
            seen = json.loads((STATE_DIR / ".handoff_worker_seen").read_text(encoding="utf-8"))
            assert seen == {"S:X": True}, seen
            assert run({**base, "agent_id": "Y"}) == ""             # 250k: ramp makes it ~11 turns → runs on
        finally:
            STATE_DIR = keep
    # modular per-host budget resolution
    assert resolve_limits({"ANTIGRAVITY_AGENT": "1"}) == ("antigravity", {"boot": 9_000, "active": 8_000, "standing": 4_500})
    assert resolve_limits({"CLAUDECODE": "1"}) == ("claude", {"boot": 24_000, "active": 14_000, "standing": 6_000})
    assert resolve_limits({"CLAUDECODE": "1"}, hook_mode=True) == ("claude-hook", {"boot": 9_500, "active": 8_000, "standing": 4_500})
    assert resolve_limits({"CODEX_SANDBOX": "1"})[1]["boot"] == 24_000
    assert resolve_limits({"ANTIGRAVITY_AGENT": "1", "HANDOFF_HOST": "claude"})[1]["boot"] == 24_000
    assert resolve_limits({"ANTIGRAVITY_AGENT": "1"}, budget=12_000)[1]["boot"] == 12_000
    with tempfile.TemporaryDirectory() as td:
        cfg = pathlib.Path(td) / "hosts.json"
        cfg.write_text(json.dumps({"claude": {"boot": 25_000}, "myagent": {"boot": 18_000, "active": 10_000}}), encoding="utf-8")
        assert resolve_limits({"CLAUDECODE": "1"}, extra_paths=(cfg,))[1]["boot"] == 25_000
        assert resolve_limits({}, host="myagent", extra_paths=(cfg,)) == ("myagent", {"boot": 18_000, "active": 10_000, "standing": 4_500})
    # same-second archive collision avoids overwrite; --help exits cleanly without reading stdin
    with tempfile.TemporaryDirectory() as td:
        (pathlib.Path(td) / ".git").mkdir()
        handoff_file(td).write_text("first\n", encoding="utf-8")
        d1 = archive_current(td)
        handoff_file(td).write_text("second\n", encoding="utf-8")
        d2 = archive_current(td)
        assert d1 != d2 and d1.exists() and d2.exists()
    import subprocess
    hp = subprocess.run([sys.executable, __file__, "--help"], capture_output=True, text=True, timeout=5)
    assert hp.returncode == 0 and "--path" in hp.stdout, hp.stderr
    print("selftest ok")


def boot_breakdown(cwd, b):
    """Boot is the floor `/clear` lands on, so it caps everything this skill can save — and the
    `## Skills` section raises it. Size the files we control (chars/4; good enough to rank them);
    everything else is harness (system prompt, tool schemas, skill catalogue) and not ours to cut."""
    home = pathlib.Path(os.path.expanduser("~")) / ".claude"
    # The handoff row is measured with boot_text(), the exact text the hook injects (NAV headers
    # stripped, plan cut to open steps), not with the raw files.
    parts = [("handoff boot injection", boot_text(cwd)),
             ("CLAUDE.md (global)", home / "CLAUDE.md"),
             ("CLAUDE.md (project)", pathlib.Path(cwd) / "CLAUDE.md")]
    try:
        sec = _section(handoff_file(cwd).read_text(encoding="utf-8", errors="replace"), "Skills")
        names = [ln.strip()[1:].strip() for ln in sec.splitlines()
                 if ln.strip().startswith(("-", "*"))]
        for n in names:
            if not n or n.startswith(("<", "-")):
                continue
            for cand in (home / f"{n}-activate.md", home / "skills" / n / "SKILL.md"):
                if cand.exists():
                    # session_inject.py injects front-matter + NAV INDEX only, never the body
                    txt = cand.read_text(encoding="utf-8", errors="replace")
                    fm = re.match(r"---\n.*?\n---\n", txt, re.S)
                    nav = re.search(r"<!-- =+ BEGIN NAV INDEX.*?END NAV INDEX =+ -->", txt, re.S)
                    head = "".join(m.group(0) for m in (fm, nav) if m)
                    parts.append((f"skill: {n} (header)", head or txt))
                    break
    except Exception:
        pass
    rows, known = [], 0
    for label, p in parts:
        try:
            t = len(p if isinstance(p, str) else p.read_text(encoding="utf-8", errors="replace")) // 4
        except Exception:
            continue
        known += t
        rows.append(f"  {label:22} ~{t:6} tok")
    price = b["usd_per_turn_saved"] / max(b["ctx"] - b["boot"], 1)   # USD per token per turn
    out = ["", f"boot floor ~{b['boot']} tok — /clear lands here, not at zero. Of it:"]
    out += rows
    out.append(f"  {'harness (not yours)':22} ~{max(b['boot'] - known, 0):6} tok"
               "  system prompt + tool schemas + skill catalogue")
    out.append(f"every 1k added to `## Skills` costs ~${price * 1000:.4f}/turn forever and pushes "
               f"the breakeven past {b['turns']} turns.")
    return "\n".join(out)


def _flag_val(argv, flag):
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main():
    global HOST_NAME, BOOT_BUDGET, ACTIVE_BYTES, STANDING_BYTES
    if "-h" in sys.argv or "--help" in sys.argv:
        print((__doc__ or "").strip())
        return
    host_arg = _flag_val(sys.argv, "--host")
    budget_raw = _flag_val(sys.argv, "--budget")
    budget_arg = int(budget_raw) if (budget_raw and budget_raw.isdigit() and int(budget_raw) > 0) else None
    if "--hosts" in sys.argv:
        hname, lim = resolve_limits(host=host_arg, budget=budget_arg)
        print(f"active host: {hname} | boot={lim['boot']} B | active={lim['active']} B | standing={lim['standing']} B")
        for k, v in load_host_profiles().items():
            mark = "*" if k == hname else " "
            print(f" {mark} {k:12} boot={v['boot']:6} B  active={v['active']:6} B  standing={v['standing']:5} B")
        return
    if host_arg or budget_arg:
        HOST_NAME, lim = resolve_limits(host=host_arg, budget=budget_arg)
        BOOT_BUDGET, ACTIVE_BYTES, STANDING_BYTES = lim["boot"], lim["active"], lim["standing"]
    if "--selftest" in sys.argv:
        _selftest()
        return
    if "--init" in sys.argv:
        sys.exit(init_hosts(host=host_arg or "all", check="--check" in sys.argv))
    if "--ensure-hook" in sys.argv:
        ensure_hook()
        return
    if "--plan-path" in sys.argv:
        print(plan_file(os.getcwd()))
        return
    if "--tick" in sys.argv:
        args = sys.argv[sys.argv.index("--tick") + 1:][:2]
        print(tick(os.getcwd(), *args) if len(args) == 2 else "(usage: --tick <step> <evidence>)")
        return
    if "--drop" in sys.argv:
        args = sys.argv[sys.argv.index("--drop") + 1:][:2]
        print(tick(os.getcwd(), *args, drop=True) if len(args) == 2
              else "(usage: --drop <step> <reason>)")
        return
    if "--path" in sys.argv:
        print(handoff_file(os.getcwd()))
        return
    if "--lint" in sys.argv:
        print(lint(os.getcwd(), host=host_arg, budget=budget_arg))
        return
    if "--boot" in sys.argv:               # hook-less hosts: the exact text the hook would inject
        print(boot_text(os.getcwd()))
        return
    if "--open" in sys.argv:
        print(open_items(os.getcwd()))
        return
    if "--grep" in sys.argv:
        i = sys.argv.index("--grep")
        term = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        print(grep(os.getcwd(), term) if term else "(usage: --grep <term>)")
        return
    if "--archive" in sys.argv:
        cwd = os.getcwd()
        dest = archive_current(cwd)
        print(dest if dest else "(no non-empty handoff to archive)")
        note = standing_status(cwd)
        if note:
            print(note)
        review = review_note(cwd)
        if review:
            print(review)
        return
    if "--history" in sys.argv:
        print(history(os.getcwd()))
        return
    if "--spawn" in sys.argv:
        print(spawn_session())
        return
    if "--check-context" in sys.argv or "--check-worker" in sys.argv:
        try:
            payload = json.load(sys.stdin)
        except Exception:
            payload = {}
        (check_worker if "--check-worker" in sys.argv else check_context)(payload)
        return
    if "--context" in sys.argv:
        # manual read: newest transcript of this project (the current session)
        slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(os.getcwd()))
        d = pathlib.Path(os.path.expanduser("~")) / ".claude" / "projects" / slug
        files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if d.exists() else []
        b = breakeven(files[-1]) if files else None
        if not b:
            print("(no transcript usage found)")
            return
        print(f"context {b['ctx']} tokens | boot here ~{b['boot']} | {b['model']}\n"
              f"${b['usd_per_turn_saved']:.3f} wasted per further turn vs a fresh session\n"
              f"breakeven: /handoff + /clear wins if more than ~{b['turns']} turns of work remain")
        print(boot_breakdown(os.getcwd(), b))
        return
    # HOOK mode: cwd comes from the SessionStart payload on stdin (fallback to process cwd).
    payload = {}
    try:
        raw = json.load(sys.stdin)
        if isinstance(raw, dict):
            payload = raw
    except Exception:
        pass
    is_agy = payload.get("hookEventName") == "SessionStart" or "--antigravity-hook" in sys.argv
    ws = payload.get("workspacePaths")
    cwd = payload.get("cwd") or (ws[0] if isinstance(ws, list) and ws else None) or os.getcwd()
    _, hlim = resolve_limits(hook_mode=True, host=host_arg or ("antigravity" if is_agy else None), budget=budget_arg)
    txt = boot_text(cwd, budget=hlim["boot"])
    if is_agy:
        if txt.strip():
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": txt}}]}))
        else:
            print("{}")
    else:
        print(txt)


def boot_text(cwd, budget=None):
    """The SessionStart injection. Order: standing (binds even with nothing to resume), plan (the
    frame), active (the session). Byte budget: active is never cut, standing is capped at
    --archive time, the plan view degrades to fit what is left."""
    cap = BOOT_BUDGET if budget is None else budget
    st = standing_file(cwd)
    stxt = strip_nav(st.read_text(encoding="utf-8")) if st.exists() else ""
    head = (f"<!-- persistent, project-wide; outlives every session. Binding constraints, not "
            f"history. Overturned by what you do now? edit {st} and say so in this handoff. -->\n"
            f"{stxt}\n") if stxt else ""
    tail = ""
    f = handoff_file(cwd)
    txt = strip_nav(f.read_text(encoding="utf-8")) if f.exists() else ""
    if txt:
        age = (datetime.datetime.now() - datetime.datetime.fromtimestamp(f.stat().st_mtime)).days
        # age > 0 guard: a future mtime (clock skew, sync) must not print "-1 days ago"
        when = f"{age} days ago — verify against live state" if age > 0 else "by /handoff"
        notes = [head_drift(cwd, txt)]
        tail = (f"# Resuming from saved handoff (written {when}). Continue from here:\n\n"
                + "".join(n + "\n\n" for n in notes if n) + txt)
        # First line of the boot: an overflowing hook keeps only a ~2 KB preview, so the skills
        # directive must lead or it is lost (2026-12-09: tia/onecall had to be typed by hand).
        sk = resume_skills_note(txt)
        if sk:
            head = sk + "\n\n" + head
    # Over budget with standing + active alone (Antigravity's 9 KB): an overflow injects nothing,
    # so cut standing's tail and say where the rest is. Active is never cut. ponytail: tail cut,
    # an ordered standing.md (most binding first) would make this lossless.
    room = cap - len(tail.encode("utf-8")) - 400
    if head and len(head.encode("utf-8")) > room:
        head = (head.encode("utf-8")[:max(room, 0)].decode("utf-8", "ignore").rsplit("\n", 1)[0]
                + f"\n(standing.md cut at the boot budget — Read {st} before any write)\n")
    # Level 0.5 — injected only while a step is open: a finished plan costs nothing.
    mid = ""
    pl = plan_state(cwd)
    if pl and pl[1]:
        pre = (f"<!-- multi-session plan · {pl[2]} done / {len(pl[1])} open · {plan_file(cwd)} · "
               f"open steps only. Check a step's `done when` before doing it; close it with "
               f"`load_handoff.py --tick <step> \"<evidence>\"`, never rewrite the file. -->\n")
        left = cap - len((head + pre + tail).encode("utf-8")) - 4
        mid = pre + plan_view(pl[0], max(left, 0)) + "\n"
    # Level 0.75 — cross-CLI / mirrored pendencies in .handoff/inbox/*.md (1 compact line per file; 0 bytes when empty).
    inbox_block = inbox_summary(cwd) + watch_summary(cwd)
    return "\n".join(p for p in (head, mid, inbox_block, tail) if p)


def watch_summary(cwd):
    """Level 0.75b — `.handoff/watch.txt`, one `<glob> | <note>` per line (globs relative to the
    repo root, `#` comments). Counted live at boot, so local gitignored queues (feedback reports,
    an unsent draft) surface without a copy that goes stale. One line per non-empty glob; 0 bytes
    when nothing matches. Declarative on purpose: a boot hook never runs repo code."""
    f = handoff_file(cwd).parent / "watch.txt"
    if not f.exists():
        return ""
    root = f.parent.parent
    out = []
    for raw in f.read_text(encoding="utf-8").splitlines():
        pat, _, note = raw.partition("|")
        pat = pat.strip()
        if not pat or pat.startswith("#"):
            continue
        hits = sorted(p for p in root.glob(pat) if p.is_file())
        if hits:
            out.append(f"<!-- watch · {len(hits)} × {pat} (newest {hits[-1].relative_to(root).as_posix()})"
                       f" · {note.strip()} -->")
    return "\n".join(out) + "\n" if out else ""


def inbox_dir(cwd):
    return handoff_file(cwd).parent / "inbox"


def inbox_summary(cwd):
    """Compact 1-line-per-file summary of open .handoff/inbox/*.md items; empty string when none."""
    d = inbox_dir(cwd)
    if not d.is_dir():
        return ""
    items = sorted(p for p in d.glob("*.md") if p.is_file())
    if not items:
        return ""
    lines = [
        f"<!-- inbox · {len(items)} pending item(s) in {d} · "
        f"mirror/implement alongside current work when relevant; delete the file once done. -->"
    ]
    for p in items[:15]:
        title = p.stem
        origin = ""
        try:
            for raw in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = raw.strip()
                if s.startswith("# ") and title == p.stem:
                    title = s[2:].strip()
                elif s.lower().startswith("- **origin:**") or s.lower().startswith("origin:"):
                    origin = " (" + s.split(":", 1)[1].strip().lstrip("*").strip() + ")"
                    break
        except OSError:
            pass
        lines.append(f"- `{p.name}` — {title}{origin}")
    if len(items) > 15:
        lines.append(f"- (+{len(items) - 15} more in {d})")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()

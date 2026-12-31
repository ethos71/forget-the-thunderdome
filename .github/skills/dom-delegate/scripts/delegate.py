#!/usr/bin/env python3
"""dom delegate — @dom's task-delegation engine.

@dom is a planner/governor: it NEVER implements. It delegates by writing
structured tasks into each subordinate bot's TODO.md (repo root) or memory.
The owning bot reads its tasks (`dom intake`), implements them, checks them
off, and commits. This script is the write/read machinery.

Registry: .github/dom-bots.json (bot -> dir/todo/memory/owner).
Bot repos resolve under the workspace root: $DOM_WORKSPACE, else the dom
repo's parent directory.

Commands:
  delegate.py bots
  delegate.py add <bot> "task text" --model <tier> [--priority P1|P2|P3]
                                    [--verify "cmd"] [--memory] [--tag NAME]
  delegate.py list [<bot>]          # open + done counts across bots
  delegate.py intake <bot>          # bot-side: print MY open @dom tasks
  delegate.py fleet [--json] [--md] # version drift + task age + rule compliance

--model is REQUIRED for TODO.md tasks (ollama/haiku/sonnet/opus/auto, or a
tier-chain like "sonnet -> haiku") and gets stamped into the task line as a
**(Model: <tier>)** tag — without it, a consumer running test_todo_model_tier.py
fails the moment the task lands (found live 2026-09-01: DOM-20260901-1 shipped
untagged, the consumer's own gate went red on receipt). Not required with
--memory, since that eval only checks TODO.md.

Task line format (machine-parseable, human-readable):
  - [ ] `DOM-20260710-1` **(P1)** **(Model: sonnet)** <text>
        ↳ verify: `<cmd>`
        ↳ set by @dom 2026-07-10
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Universal evals that are pure file-inspection (stdlib only, no bot-specific
# imports, no writes) — safe to run as a read-only subprocess against a
# BOT'S OWN already-installed copy from here. `test_capture_privacy.py` and
# `test_toolkit_smoke.py` import the bot's own agent_tools.py and need that
# bot's dependencies installed, so `dom fleet` does not run them — see
# FLEET_SKIPPED_EVALS below, surfaced rather than silently omitted.
FLEET_EVALS = [
    "test_skill_shape",
    "test_role_shape",
    "test_prompt_shape",
    "test_memory_architecture",
    "test_script_placement",
    "test_todo_model_tier",
    "test_boss_contract",
    "test_prompt_golden_shape",
    "test_vendored_skills",
    "test_context_floor",
]
FLEET_SKIPPED_EVALS = ["test_capture_privacy", "test_toolkit_smoke"]

# Same vocabulary + tokenizing rule as test_todo_model_tier.py's
# MODEL_TAG_RE/ALLOWED_MODEL_PINS check — kept in sync by hand since this
# script never imports the eval (it must work standalone, evals bucket may
# not exist yet on a bot mid-install).
ALLOWED_MODEL_PINS = {"ollama", "haiku", "sonnet", "opus", "auto"}


def _validate_model(model: str) -> str:
    tokens = re.split(r"[^a-zA-Z]+", model.lower())
    if not any(t in ALLOWED_MODEL_PINS for t in tokens if t):
        raise SystemExit(
            f"--model {model!r} has no recognized tier — use one of "
            f"{sorted(ALLOWED_MODEL_PINS)}, or a chain like 'sonnet -> haiku'"
        )
    return model

SECTION = "## 📋 @dom delegated tasks"
BLURB = (
    "<!-- Managed by `dom delegate`. @dom writes these; this bot implements, "
    "checks them off, and commits. `dom intake` lists your open ones. -->"
)


def _dom_root() -> Path:
    """Walk up from this script to the dom repo root (holds .github/dom-bots.json)."""
    p = Path(__file__).resolve()
    for cand in [p, *p.parents]:
        if (cand / ".github" / "dom-bots.json").exists():
            return cand
    # Fallback: assume <root>/.github/skills/dom-delegate/scripts/delegate.py
    return p.parents[4]


def _load_registry(root: Path) -> dict:
    reg = json.loads((root / ".github" / "dom-bots.json").read_text(encoding="utf-8"))
    import os
    ws_env = os.environ.get("DOM_WORKSPACE")
    workspace = Path(ws_env).expanduser() if ws_env else (root / reg.get("workspace_default", "..")).resolve()
    reg["_workspace"] = workspace
    return reg


def _bot(reg: dict, name: str) -> dict:
    bots = reg.get("bots", {})
    if name not in bots:
        raise SystemExit(f"unknown bot '{name}'. Known: {', '.join(sorted(bots))}")
    return bots[name]


def _target_file(reg: dict, bot: dict, use_memory: bool) -> Path:
    base = reg["_workspace"] / bot["dir"]
    rel = bot.get("memory") if use_memory else bot.get("todo")
    if use_memory and not rel:
        raise SystemExit(f"bot has no memory file; drop --memory to use {bot.get('todo')}")
    return base / rel


def _git(repo: Path, *args: str) -> str | None:
    """Run a read-only git command in `repo`; return stripped stdout or None on any failure."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _assert_target_fresh(path: Path) -> None:
    """Refuse to write if the bot repo is a stale checkout (behind its upstream).

    delegate is a faithful read-modify-write of the working tree: if that tree is
    behind origin (e.g. a subagent worktree branched off a pre-prune main and left
    the checkout stale), delegate would persist the OLD file + the new task, which
    reads as "delegate reverted my TODO". It never clobbers — it just writes back
    whatever it read. Abort here so the stale content can't be resurrected.
    No-op when the target isn't a git repo or has no upstream (nothing to compare).
    """
    repo = _git(path.parent, "rev-parse", "--show-toplevel")
    if repo is None:
        return  # not a git working tree — nothing to guard
    if _git(Path(repo), "rev-parse", "--abbrev-ref", "@{u}") is None:
        return  # no upstream configured — can't judge staleness
    behind = _git(Path(repo), "rev-list", "--count", "HEAD..@{u}")
    if behind and behind.isdigit() and int(behind) > 0:
        raise SystemExit(
            f"refusing to write {path.name}: {repo} is {behind} commit(s) behind its "
            f"upstream — a stale checkout. Sync it first (git -C {repo} pull --ff-only), "
            f"then re-run so the task appends to the current file (not a resurrected one)."
        )


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _next_id(text: str, day: str) -> str:
    prefix = f"DOM-{day}-"
    n = sum(1 for line in text.splitlines() if prefix in line) + 1
    return f"{prefix}{n}"


def _insert_task(content: str, task_block: str) -> str:
    lines = content.splitlines()
    # find managed section
    hdr = next((i for i, ln in enumerate(lines) if ln.strip() == SECTION), None)
    if hdr is None:
        sep = "" if content.endswith("\n\n") or not content else "\n"
        tail = "" if content.endswith("\n") else "\n"
        return f"{content}{tail}{sep}\n{SECTION}\n\n{BLURB}\n\n{task_block}\n"
    # find end of section (next '## ' header or EOF)
    end = len(lines)
    for i in range(hdr + 1, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    # trim trailing blanks inside the section, then append the task
    j = end
    while j > hdr + 1 and lines[j - 1].strip() == "":
        j -= 1
    new = lines[:j] + [task_block] + lines[j:end] + lines[end:]
    return "\n".join(new) + ("\n" if content.endswith("\n") else "")


def cmd_add(reg: dict, args) -> int:
    bot = _bot(reg, args.bot)
    path = _target_file(reg, bot, args.memory)
    if not path.parent.exists():
        raise SystemExit(f"bot repo not found: {path.parent} (set $DOM_WORKSPACE?)")
    _assert_target_fresh(path)
    content = path.read_text(encoding="utf-8") if path.exists() else f"# {args.bot} TODO\n"
    tid = _next_id(content, _today())
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if args.memory:
        block = f"- [ ] `{tid}` **({args.priority})** {args.text}"
    else:
        if not args.model:
            raise SystemExit(
                "--model is required for a TODO.md task (test_todo_model_tier.py "
                f"will fail it on receipt otherwise) — use one of {sorted(ALLOWED_MODEL_PINS)}"
            )
        model = _validate_model(args.model)
        block = f"- [ ] `{tid}` **({args.priority})** **(Model: {model})** {args.text}"
    if args.tag:
        block += f"  _[{args.tag}]_"
    extra = [f"      ↳ verify: `{args.verify}`"] if args.verify else []
    extra.append(f"      ↳ set by @dom {day} (owner {bot.get('owner', '?')})")
    block = "\n".join([block, *extra])
    path.write_text(_insert_task(content, block), encoding="utf-8")
    dest = "memory" if args.memory else "TODO.md"
    print(f"✓ delegated {tid} ({args.priority}) → {args.bot} [{dest}]")
    print(f"  {args.text}")
    print(f"  file: {path}")
    return 0


def _scan(path: Path) -> tuple[int, int, list[str]]:
    """Return (open, done, open_task_lines) for a file's managed section."""
    if not path.exists():
        return 0, 0, []
    opn = dn = 0
    open_lines: list[str] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s.startswith("- [ ] `DOM-"):
            opn += 1
            open_lines.append(s[6:])  # strip "- [ ] "
        elif s.startswith("- [x] `DOM-") or s.startswith("- [X] `DOM-"):
            dn += 1
    return opn, dn, open_lines


def _dom_published_version(root: Path) -> str | None:
    """DOM_VERSION from dom's own install.sh — no network call, we're already
    inside the dom repo."""
    install = root / "install.sh"
    if not install.exists():
        return None
    m = re.search(r'^DOM_VERSION="([^"]+)"', install.read_text(encoding="utf-8"), re.MULTILINE)
    return m.group(1) if m else None


def _vercmp(a: str, b: str) -> int:
    """Field-by-field NUMERIC compare of YYYY.MM.DD[.N] versions — a string
    compare sorts 2026.07.28.10 below 2026.07.28.2. Mirrors dom-tools.sh's
    _dom_vercmp exactly (bash and Python don't share a runtime to import
    from, so this is a deliberate, small, load-bearing port, not drift)."""
    fa = (a.split(".") + ["0"] * 4)[:4]
    fb = (b.split(".") + ["0"] * 4)[:4]
    for x, y in zip(fa, fb):
        xi, yi = int(x or 0), int(y or 0)
        if xi != yi:
            return -1 if xi < yi else 1
    return 0


def _verdays(a: str, b: str) -> int | None:
    """Whole days between two YYYY.MM.DD[.N] versions' date portions."""
    try:
        da = datetime.strptime(".".join(a.split(".")[:3]), "%Y.%m.%d")
        db = datetime.strptime(".".join(b.split(".")[:3]), "%Y.%m.%d")
    except ValueError:
        return None
    return (db - da).days


def _version_drift(bot_dir: Path, published: str | None) -> str:
    vfile = bot_dir / ".dom" / "VERSION"
    if not vfile.exists():
        return "no .dom/VERSION"
    m = re.search(r"^dom_version=(\S+)", vfile.read_text(encoding="utf-8"), re.MULTILINE)
    if not m:
        return "no .dom/VERSION"
    here = m.group(1)
    if not published:
        return f"v{here} (unknown vs @dom)"
    cmp = _vercmp(here, published)
    if cmp == 0:
        return f"v{here} (current)"
    if cmp < 0:
        days = _verdays(here, published)
        return f"v{here}, {days}d behind" if days is not None else f"v{here}, behind"
    return f"v{here} (ahead)"


def _task_age(open_lines: list[str]) -> int | None:
    """Oldest open task's age in days, read off its DOM-YYYYMMDD-N id."""
    dates = re.findall(r"DOM-(\d{8})-", " ".join(open_lines))
    if not dates:
        return None
    oldest = min(dates)
    try:
        d = datetime.strptime(oldest, "%Y%m%d")
    except ValueError:
        return None
    return (datetime.now(timezone.utc).replace(tzinfo=None) - d).days


def _compliance(bot_dir: Path) -> dict[str, bool | None]:
    """Run each fleet-safe eval as a read-only subprocess against the bot's
    OWN already-installed copy. Never writes anything, never touches git —
    reading a bot's files is fine; changing them is the violation."""
    results: dict[str, bool | None] = {}
    for name in FLEET_EVALS:
        path = bot_dir / ".github" / "evals" / "skills" / f"{name}.py"
        if not path.exists():
            results[name] = None  # not installed — a drift signal, not a pass
            continue
        try:
            out = subprocess.run(
                [sys.executable, str(path)],
                capture_output=True, text=True, timeout=10,
            )
            results[name] = out.returncode == 0
        except (OSError, subprocess.SubprocessError):
            results[name] = None
    return results


SPEND_WINDOW_DAYS = 7


def _fleet_spend(root: Path) -> dict:
    """{project: cost_usd} for the last SPEND_WINDOW_DAYS, from the session
    ledger. `dom fleet` is a status command, so this must be cheap and must
    never be the reason the command fails.

    Returns {} when the ledger is absent (a consumer has no bin/session-usage.py),
    when there are no transcripts (CI), or on any error. The column then reads
    '—' rather than '$0', because "we don't know" and "nothing was spent" are
    very different answers and only one of them is good news.

    The ledger's own byte-cursor cache keeps this around a second; without it
    a full rescan is ~12 s, which is why the cache exists at all.
    """
    ledger = root / "bin" / "session-usage.py"
    if not ledger.exists():
        return {}
    try:
        out = subprocess.run(
            [sys.executable, str(ledger), "--scope", "all",
             "--since", str(SPEND_WINDOW_DAYS), "--fleet-json"],
            capture_output=True, text=True, timeout=120,
        )
        if out.returncode != 0:
            return {}
        data = json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v.get("cost_usd") for k, v in data.items() if isinstance(v, dict)}


def _fleet_row(reg: dict, name: str, bot: dict, published: str | None,
               spend: dict | None = None) -> dict:
    bot_dir = reg["_workspace"] / bot["dir"]
    o1, d1, open_lines = _scan(bot_dir / bot["todo"]) if bot.get("todo") else (0, 0, [])
    if bot.get("memory"):
        o2, d2, mem_open = _scan(bot_dir / bot["memory"])
        open_lines = open_lines + mem_open
        o1, d1 = o1 + o2, d1 + d2
    compliance = _compliance(bot_dir) if bot_dir.exists() else {}
    passed = sum(1 for v in compliance.values() if v is True)
    checked = sum(1 for v in compliance.values() if v is not None)
    return {
        "bot": name,
        "dir": str(bot_dir),
        "version": _version_drift(bot_dir, published) if bot_dir.exists() else "repo not found",
        "open_tasks": o1,
        "done_tasks": d1,
        "oldest_open_days": _task_age(open_lines),
        "open_preview": open_lines[0][:100] if open_lines else None,
        "compliance_passed": passed,
        "compliance_checked": checked,
        "compliance_failing": [k for k, v in compliance.items() if v is False],
        "compliance_missing": [k for k, v in compliance.items() if v is None],
        # Keyed by the bot's DIRECTORY name, which is what the transcript
        # slug carries — the roster key ("media") and the dir ("media-box")
        # differ for some bots, and looking up the wrong one reports $0.
        "spend_7d_usd": (spend or {}).get(bot["dir"]),
    }


def cmd_fleet(reg: dict, args) -> int:
    root = _dom_root()
    published = _dom_published_version(root)
    spend = _fleet_spend(root)
    rows = [_fleet_row(reg, name, bot, published, spend)
            for name, bot in reg["bots"].items()]

    if args.json:
        print(json.dumps({"published": published, "bots": rows}, indent=2))
    else:
        print(f"@dom fleet status  (dom v{published or '?'}, workspace: {reg['_workspace']})")
        print("─" * 78)
        for r in rows:
            age = f", oldest {r['oldest_open_days']}d" if r["oldest_open_days"] is not None else ""
            money = ("—" if r["spend_7d_usd"] is None
                     else f"${r['spend_7d_usd']:,.0f}/wk")
            print(f"  {r['bot']:<16} {r['version']:<24} open {r['open_tasks']:>2}{age}"
                  f"{'':<2}{money:>11}")
            if r["open_preview"]:
                print(f"    → {r['open_preview']}")
            comp = f"{r['compliance_passed']}/{r['compliance_checked']} checked"
            if r["compliance_failing"]:
                comp += f" — FAILING: {', '.join(r['compliance_failing'])}"
            if r["compliance_missing"]:
                comp += f" — not installed: {', '.join(r['compliance_missing'])}"
            print(f"    compliance: {comp}")
        print("─" * 78)
        known = [r["spend_7d_usd"] for r in rows if r["spend_7d_usd"] is not None]
        if known:
            print(f"  session spend, last {SPEND_WINDOW_DAYS}d at list rates: "
                  f"${sum(known):,.0f} across {len(known)} bot(s) "
                  f"— `dom usage` for the breakdown")
        else:
            print("  session spend: no transcript data (bin/session-usage.py absent or empty)")
        print(f"  not fleet-checked (need the bot's own deps): {', '.join(FLEET_SKIPPED_EVALS)}")

    if args.md:
        out = root / "docs" / "fleet-status.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Fleet status",
            "",
            f"Generated by `dom fleet --md` · dom v{published or '?'} · "
            f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            "",
            f"| bot | version | open tasks | oldest (d) | ${SPEND_WINDOW_DAYS}d spend | "
            "compliance | failing | not installed |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            lines.append(
                f"| {r['bot']} | {r['version']} | {r['open_tasks']} | "
                f"{r['oldest_open_days'] if r['oldest_open_days'] is not None else '—'} | "
                f"{'—' if r['spend_7d_usd'] is None else '$' + format(r['spend_7d_usd'], ',.0f')} | "
                f"{r['compliance_passed']}/{r['compliance_checked']} | "
                f"{', '.join(r['compliance_failing']) or '—'} | "
                f"{', '.join(r['compliance_missing']) or '—'} |"
            )
        lines.append("")
        lines.append(f"Not fleet-checked (need the bot's own deps): {', '.join(FLEET_SKIPPED_EVALS)}")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nwrote {out}")

    return 0


def cmd_list(reg: dict, args) -> int:
    names = [args.bot] if getattr(args, "bot", None) else list(reg["bots"])
    print(f"@dom delegated tasks  (workspace: {reg['_workspace']})")
    print("─" * 60)
    tot_o = tot_d = 0
    for name in names:
        bot = reg["bots"][name]
        o1, d1, _ = _scan(reg["_workspace"] / bot["dir"] / bot["todo"])
        o2 = d2 = 0
        if bot.get("memory"):
            o2, d2, _ = _scan(reg["_workspace"] / bot["dir"] / bot["memory"])
        o, d = o1 + o2, d1 + d2
        tot_o += o
        tot_d += d
        flag = "" if (o or d) else "  (none)"
        print(f"  {name:<20} open {o:>2}  done {d:>2}   {bot.get('status','')}{flag}")
    print("─" * 60)
    print(f"  {'TOTAL':<20} open {tot_o:>2}  done {tot_d:>2}")
    return 0


def cmd_intake(reg: dict, args) -> int:
    bot = _bot(reg, args.bot)
    print(f"@dom tasks for {args.bot} ({bot.get('owner','?')}) — implement highest priority first")
    print("─" * 60)
    found = False
    for rel, label in [(bot.get("todo"), "TODO.md"), (bot.get("memory"), "memory")]:
        if not rel:
            continue
        _, _, open_lines = _scan(reg["_workspace"] / bot["dir"] / rel)
        for ln in open_lines:
            found = True
            print(f"  [{label}] {ln}")
    if not found:
        print("  (no open @dom tasks — nothing delegated, or all done)")
    print("─" * 60)
    print("  When done: check the box (- [x]), commit, then `dom usage` if telemetry-related.")
    return 0


def cmd_bots(reg: dict, args) -> int:
    print(f"@dom bot roster  (workspace: {reg['_workspace']})")
    print("─" * 60)
    for name, b in reg["bots"].items():
        print(f"  {name:<20} {b.get('owner',''):<14} {b['dir']:<24} {b.get('status','')}")
    if reg.get("retired"):
        print("  retired:", ", ".join(reg["retired"]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="@dom task delegation via bot TODO.md / memory")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="delegate a task to a bot")
    a.add_argument("bot")
    a.add_argument("text")
    a.add_argument("--priority", default="P2", choices=["P1", "P2", "P3"])
    a.add_argument("--verify", default="", help="acceptance/verify command")
    a.add_argument("--tag", default="", help="optional short tag")
    a.add_argument("--memory", action="store_true", help="write to the bot's memory instead of TODO.md")
    a.add_argument(
        "--model",
        default="",
        help="REQUIRED unless --memory: model tier this task needs "
        "(ollama/haiku/sonnet/opus/auto, or a chain like 'sonnet -> haiku') "
        "— stamped into the task line so test_todo_model_tier.py passes on receipt",
    )

    lp = sub.add_parser("list", help="open/done counts across bots")
    lp.add_argument("bot", nargs="?")

    ip = sub.add_parser("intake", help="print a bot's open @dom tasks (bot-side)")
    ip.add_argument("bot")

    sub.add_parser("bots", help="print the bot roster")

    fp = sub.add_parser("fleet", help="version drift + task age + rule compliance across bots")
    fp.add_argument("--json", action="store_true", help="machine-readable output")
    fp.add_argument("--md", action="store_true", help="also write docs/fleet-status.md")

    args = ap.parse_args()
    root = _dom_root()
    reg = _load_registry(root)
    return {
        "add": cmd_add, "list": cmd_list, "intake": cmd_intake, "bots": cmd_bots, "fleet": cmd_fleet,
    }[args.cmd](reg, args)


if __name__ == "__main__":
    sys.exit(main())

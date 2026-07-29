#!/usr/bin/env python3
"""Universal eval — every bot carries a readable, leak-free chain of command.

`.dom/BOSS.md` names @dom as the boss and states the delegation boundary
(@dom writes TODO + memory; the owning bot implements). It only works if it
is actually *reachable*, so this eval checks three things against real file
content — never exit-code-only:

  1. SHAPE     — .dom/BOSS.md exists and carries every required section.
  2. TRACKED   — .gitignore does not swallow it. `.dom/` is ignored wholesale
                 by default (it holds usage.jsonl + agent_tools backups), so
                 an un-negated ignore makes BOSS.md invisible to a fresh
                 clone, to CI, and to any cold-starting agent. That is the
                 exact failure this file exists to prevent.
  3. NO LEAK   — BOSS.md carries no roster. Some repos that ship it are
                 PUBLIC (Decision A, 2026-07-12: dom install is skipped on
                 public repos precisely because .github/dom-bots.json would
                 leak). Chain of command is safe to publish; the roster is
                 not, and must never be quoted or reconstructed in BOSS.md.

A bot that fails (3) has published its siblings. Treat it as a ship-block,
not a warning.
"""

import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
BOSS = PROJECT_ROOT / ".dom" / "BOSS.md"
VERSION = PROJECT_ROOT / ".dom" / "VERSION"
GITIGNORE = PROJECT_ROOT / ".gitignore"
ROSTER = PROJECT_ROOT / ".github" / "dom-bots.json"

# Headings BOSS.md must carry. Substring match on the rendered text, so
# wording can evolve without churning the eval on every copy edit.
REQUIRED_SECTIONS = [
    "Chain of Command",
    "The rule that matters most",
    "How work reaches this repo",
    "Where to read next",
]

# The delegation boundary must be stated, not merely implied.
REQUIRED_PHRASES = [
    "does not implement in this repo",
    "github.com/ethos71/dom",
]

VERSION_KEYS = ["dom_version", "bot", "branch"]


def check_shape() -> list[str]:
    if not BOSS.exists():
        return [".dom/BOSS.md missing — run `@<bot> --update` to have install.sh generate it"]
    text = BOSS.read_text(encoding="utf-8", errors="ignore")
    issues = [f"BOSS.md missing section: {s!r}" for s in REQUIRED_SECTIONS if s not in text]
    issues += [f"BOSS.md missing required phrase: {p!r}" for p in REQUIRED_PHRASES if p not in text]
    if len(text.strip()) < 400:
        issues.append(f"BOSS.md is {len(text.strip())} chars — too thin to state a chain of command")
    if not VERSION.exists():
        issues.append(".dom/VERSION missing — drift against @dom becomes undetectable")
    else:
        vtext = VERSION.read_text(encoding="utf-8", errors="ignore")
        issues += [f".dom/VERSION missing key: {k}=" for k in VERSION_KEYS if f"{k}=" not in vtext]
    return issues


def check_tracked() -> list[str]:
    """BOSS.md must survive .gitignore. A blanket `.dom/` hides it."""
    if not GITIGNORE.exists():
        return []  # nothing ignored at all — BOSS.md is reachable
    lines = [ln.strip() for ln in GITIGNORE.read_text(encoding="utf-8", errors="ignore").splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("#")]
    blanket = any(ln in {".dom/", ".dom", "/.dom/", "/.dom"} for ln in lines)
    negated = {ln.lstrip("!").lstrip("/") for ln in lines if ln.startswith("!")}
    if blanket:
        return [
            "`.gitignore` ignores `.dom/` wholesale — BOSS.md is invisible to a fresh "
            "clone, to CI, and to cold-starting agents. Narrow it to:\n"
            "          .dom/*\n          !.dom/BOSS.md\n          !.dom/VERSION"
        ]
    issues = []
    if any(ln == ".dom/*" or ln == "/.dom/*" for ln in lines):
        for want in (".dom/BOSS.md", ".dom/VERSION"):
            if want not in negated:
                issues.append(f"`.gitignore` has `.dom/*` but never negates `!{want}` — it stays ignored")
    return issues


def _roster_names() -> set[str]:
    """Bot dir names + keys from the private roster — none may appear in BOSS.md."""
    if not ROSTER.exists():
        return set()
    try:
        data = json.loads(ROSTER.read_text(encoding="utf-8", errors="ignore"))
    except (json.JSONDecodeError, OSError):
        return set()
    names: set[str] = set()
    for group in ("bots", "archived", "retired", "not_owned"):
        section = data.get(group) or {}
        if not isinstance(section, dict):
            continue
        for key, val in section.items():
            if key.startswith("_"):
                continue
            names.add(key)
            if isinstance(val, dict) and isinstance(val.get("dir"), str):
                names.add(val["dir"])
    # This repo's own identity is legitimately named in its own BOSS.md.
    names.discard(PROJECT_ROOT.name)
    names.discard("dom")
    return {n for n in names if len(n) > 3}


def check_no_leak() -> list[str]:
    if not BOSS.exists():
        return []
    text = BOSS.read_text(encoding="utf-8", errors="ignore")
    issues = []
    for name in sorted(_roster_names()):
        if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE):
            issues.append(
                f"BOSS.md names sibling bot {name!r} — BOSS.md is tracked and some "
                f"repos carrying it are PUBLIC. Remove it; the roster stays private."
            )
    if "dom-bots.json" in text and "must never be summarized" not in text:
        issues.append("BOSS.md references dom-bots.json outside the do-not-publish warning")
    for pat, why in ((r"/home/[a-z]", "absolute home path"), (r"[A-Z]:\\\\Users", "absolute Windows path")):
        if re.search(pat, text):
            issues.append(f"BOSS.md leaks an {why} — keep it machine-agnostic")
    return issues


def main() -> int:
    print("=" * 60)
    print("boss-contract eval — chain of command is readable and leak-free")
    print("=" * 60)

    failed = False
    for label, issues in (
        ("shape", check_shape()),
        ("tracked in git", check_tracked()),
        ("no roster leak", check_no_leak()),
    ):
        if issues:
            failed = True
            print(f"  ✗ {label}: {len(issues)} issue(s)")
            for i in issues:
                print(f"      → {i}")
        else:
            print(f"  ✓ {label}")

    print("=" * 60)
    if failed:
        print("FAILED: .dom/BOSS.md does not hold the chain-of-command contract.")
        print("        Fix the generator in dom/install.sh, then `@<bot> --update`.")
        return 1
    print("PASSED: @dom is named, reachable from a cold start, and no roster leaked")
    return 0


if __name__ == "__main__":
    sys.exit(main())

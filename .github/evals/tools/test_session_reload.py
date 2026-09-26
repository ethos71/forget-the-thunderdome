#!/usr/bin/env python3
"""Eval — the SessionStart reload hook surfaces open @dom-delegated tasks.

Regression test for two real bugs found LIVE 2026-08-31 while monitoring
fleet adoption: three consumers had a `dom update` task sitting
open in TODO.md since 2026-07-29/08-11, through weeks of /clear cycles,
and the hook never once surfaced it (it only ever reloaded BOSS.md + the
🔴 memory tier — TODO.md wasn't read at all). Fixed, then found a SECOND
bug fixing the first: the read had a 20000-char limit that silently
truncated a consumer's real 23.7KB TODO.md before reaching its open task at byte
20930. Fixed that too, then found a THIRD: the new section was appended
AFTER the 🔴 memory tier, so a verbose tier (a consumer's, in production)
could consume the whole MAX_CONTEXT_CHARS budget and starve the warning
out entirely — reordered so it's emitted before memory, not after.

Runs the real script as a subprocess against real fixture files — no
reimplementation of the parsing here, or this eval would pass while the
shipped hook is broken.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
HOOK = PROJECT_ROOT / ".github" / "scripts" / "dom-session-reload.py"

BOSS_MD = "# Chain of Command\n\n**Boss:** `@dom`\n"

DELEGATED_SECTION_HEADER = (
    "## 📋 @dom delegated tasks\n\n"
    "<!-- Managed by `dom delegate`. -->\n\n"
)


def _run(cwd: Path, source: str = "startup") -> dict:
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"source": source, "cwd": str(cwd)}),
        capture_output=True, text=True, timeout=10,
    )
    if not result.stdout.strip():
        return {}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"_raw": result.stdout, "_stderr": result.stderr}


def _context(payload: dict) -> str:
    return payload.get("hookSpecificOutput", {}).get("additionalContext", "")


def _make_repo(tmp: Path, todo_body: str = "", memory_tier: str = "") -> Path:
    (tmp / ".dom").mkdir(parents=True, exist_ok=True)
    (tmp / ".dom" / "BOSS.md").write_text(BOSS_MD)
    (tmp / "docs" / "robots").mkdir(parents=True, exist_ok=True)
    memory = "# Memory\n\n## 🔴 Short-Term Memory\n\n" + (memory_tier or "current.") + "\n\n## 🟡 Mid-Term\n\nstuff.\n"
    (tmp / "docs" / "robots" / "MEMORY.md").write_text(memory)
    if todo_body:
        (tmp / "TODO.md").write_text(todo_body)
    return tmp


def check_surfaces_open_task() -> list[str]:
    issues = []
    with tempfile.TemporaryDirectory() as td:
        todo = DELEGATED_SECTION_HEADER + "- [ ] `DOM-X` **(P2)** dom update to vX.  _[tag]_\n"
        repo = _make_repo(Path(td), todo_body=todo)
        ctx = _context(_run(repo))
        if "open @dom-delegated task" not in ctx:
            issues.append("open delegated task in TODO.md never surfaced in additionalContext")
        elif "DOM-X" not in ctx:
            issues.append("delegated-task section present but the task ID itself is missing")
    return issues


def check_survives_a_large_todo() -> list[str]:
    """Regression: a consumer's real TODO.md put the open task at byte 20930 —
    past a naive small read-limit. Pad past that here too."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        padding = "x" * 21000
        todo = f"<!-- {padding} -->\n\n" + DELEGATED_SECTION_HEADER + "- [ ] `DOM-Y` **(P2)** padded past 20KB.\n"
        repo = _make_repo(Path(td), todo_body=todo)
        ctx = _context(_run(repo))
        if "DOM-Y" not in ctx:
            issues.append("open task past byte 20000 in TODO.md was truncated away before parsing")
    return issues


def check_survives_verbose_memory() -> list[str]:
    """Regression: a verbose 🔴 memory tier alone can exceed
    MAX_CONTEXT_CHARS and must not starve the delegated-task warning out."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        todo = DELEGATED_SECTION_HEADER + "- [ ] `DOM-Z` **(P2)** must survive a huge memory tier.\n"
        huge_tier = "This sprint did a lot. " * 500  # comfortably > MAX_CONTEXT_CHARS on its own
        repo = _make_repo(Path(td), todo_body=todo, memory_tier=huge_tier)
        ctx = _context(_run(repo))
        if "DOM-Z" not in ctx:
            issues.append("delegated-task warning was starved out by a verbose 🔴 memory tier")
    return issues


def check_no_open_tasks_prints_nothing() -> list[str]:
    issues = []
    with tempfile.TemporaryDirectory() as td:
        todo = DELEGATED_SECTION_HEADER + "- [x] `DOM-DONE` already shipped.\n_None open._\n"
        repo = _make_repo(Path(td), todo_body=todo)
        ctx = _context(_run(repo))
        if "open @dom-delegated task" in ctx:
            issues.append("no OPEN tasks exist, but the hook still printed the warning section")
    return issues


def check_missing_todo_degrades_cleanly() -> list[str]:
    """Some consumer repos have no @dom-delegated-tasks section at all
    (a bespoke TODO.md shape) — must not error, must not print the section."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        repo = _make_repo(Path(td))  # no TODO.md at all
        result = _run(repo)
        if "_raw" in result or not result:
            issues.append(f"hook produced no/invalid JSON with no TODO.md present: {result}")
            return issues
        if "open @dom-delegated task" in _context(result):
            issues.append("warning section appeared with no TODO.md on disk")
    return issues


CHECKS = [
    check_surfaces_open_task,
    check_survives_a_large_todo,
    check_survives_verbose_memory,
    check_no_open_tasks_prints_nothing,
    check_missing_todo_degrades_cleanly,
]


def main() -> int:
    if not HOOK.is_file():
        print(f"⚠️  Skipping — {HOOK} not found")
        return 0

    print("=" * 60)
    print("session-reload eval — open @dom-delegated tasks surface on /clear")
    print("=" * 60)

    all_issues: list[str] = []
    for check in CHECKS:
        issues = check()
        name = check.__name__
        if issues:
            print(f"  ✗ {name}")
            for i in issues:
                print(f"      → {i}")
            all_issues.extend(issues)
        else:
            print(f"  ✓ {name}")

    print("=" * 60)
    if all_issues:
        print(f"FAILED: {len(all_issues)} issue(s)")
        return 1
    print(f"PASSED: all {len(CHECKS)} checks — real subprocess, real fixtures")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Universal eval — no stray shell scripts at the repo root.

dom's script-placement convention (a HARD rule every consumer ships against):
  - Scripts called from `.github/workflows/*.yml`  → `.github/scripts/`
  - Operator / human / cron scripts (systemd, manual) → `bin/`
  - Shell commands sourced/run as tools            → `.github/commands/`
  - The installer entry point (`install.sh`) is the ONLY `*.sh` allowed at root.

A `*.sh` sitting at the repo root is almost always a misplaced operator script.
This eval fails and names each offender with where it belongs — checking the
real root listing, never exit-code-only.
"""

# fmt: off
# ^ Deliberate, and load-bearing. This file is vendored into consumer repos and
#   hash-pinned in MANIFEST.sha256, so a consumer's own formatter rewriting it
#   breaks test_toolkit_smoke's freshness check on the very commit that installs
#   it (a consumer, 2026-08-31). No single formatting is stable across configs —
#   verified 2026-09-02, an 88-formatted file is not clean at 100 or 120 — so the
#   file opts out of formatting entirely rather than chasing one line length.


import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

# The only *.sh basenames permitted at the repo root. A project with a genuine
# extra root-level installer adds it here (mirrors the skill-shape exempt list).
ROOT_SH_ALLOWLIST = {"install.sh"}


def _workflow_referenced(name: str) -> bool:
    wf = PROJECT_ROOT / ".github" / "workflows"
    if not wf.is_dir():
        return False
    for y in list(wf.glob("*.yml")) + list(wf.glob("*.yaml")):
        try:
            if name in y.read_text(encoding="utf-8", errors="ignore"):
                return True
        except OSError:
            pass
    return False


def check_root_scripts() -> list[str]:
    """Return one issue string per misplaced root *.sh (empty = clean)."""
    issues = []
    for p in sorted(PROJECT_ROOT.glob("*.sh")):
        if not p.is_file() or p.name in ROOT_SH_ALLOWLIST:
            continue
        if _workflow_referenced(p.name):
            dest, why = ".github/scripts/", "workflow-called"
        else:
            dest, why = "bin/", "operator/human/cron script"
        issues.append(
            f"{p.name} at repo root → move to {dest} ({why}); "
            f'update references + any `cd "$(dirname "$0")"` to resolve repo root'
        )
    return issues


def main() -> int:
    print("=" * 60)
    print("script-placement eval — no stray *.sh at repo root")
    print("=" * 60)
    issues = check_root_scripts()
    if issues:
        print(f"  ✗ {len(issues)} misplaced root script(s):")
        for i in issues:
            print(f"      → {i}")
        print("=" * 60)
        print("FAILED: a root *.sh must live in bin/ (operator) or .github/scripts/ (workflow).")
        print(f"        Only {sorted(ROOT_SH_ALLOWLIST)} may sit at the repo root.")
        return 1
    print("  ✓ no stray shell scripts at repo root")
    print("=" * 60)
    print("PASSED: script placement clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())

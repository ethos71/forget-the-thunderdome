#!/usr/bin/env python3
"""TODO model-tier eval — every open, top-level item in the repo-root
`TODO.md` must carry a `**(Model: <tier>)**` tag naming which model tier
should implement it (or a tier-by-subtask breakdown, e.g.
`**(Model: sonnet -> haiku x2)**`, when one tier can't do the whole thing).

Reuses the same tier vocabulary as `test_prompt_shape.py` and
`test_role_shape.py` (`ollama` / `haiku` / `sonnet` / `opus` / `auto`) —
deliberately not a second copy of the concept. Without this rule a TODO
list only ever grows: every item reads the same regardless of whether it's
a free rename or a $2/task architecture call, so nothing routes to the
cheapest capable tier by default (see `docs/routing-guide.md`).

Only TOP-LEVEL open items (`- [ ] ` at column 0) are checked — nested
sub-bullets (nested nice-to-haves, breakdown steps under an already-tagged
parent) are exempt, same "index, not exhaustive spec" posture the rest of
this toolkit's TODO conventions already take.

Closed items (`- [x]`) are never checked — retrofitting shipped history
isn't the point.

Skips cleanly if the repo-root `TODO.md` doesn't exist (greenfield/fresh
project, same posture as the other shape evals).
"""

# fmt: off
# ^ Deliberate, and load-bearing. This file is vendored into consumer repos and
#   hash-pinned in MANIFEST.sha256, so a consumer's own formatter rewriting it
#   breaks test_toolkit_smoke's freshness check on the very commit that installs
#   it (a consumer, 2026-08-31). No single formatting is stable across configs —
#   verified 2026-09-02, an 88-formatted file is not clean at 100 or 120 — so the
#   file opts out of formatting entirely rather than chasing one line length.


import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TODO_PATH = PROJECT_ROOT / "TODO.md"

ALLOWED_MODEL_PINS = {"ollama", "haiku", "sonnet", "opus", "fable", "auto"}

MODEL_TAG_RE = re.compile(r"\*\*\(Model:\s*([^)]+)\)\*\*", re.IGNORECASE)
TOP_LEVEL_OPEN_RE = re.compile(r"^- \[ \] (.*)$")
TOP_LEVEL_ANY_RE = re.compile(r"^- \[[ xX]\] ")


def _split_items(text: str) -> list[tuple[int, str, str]]:
    """Return (line_no, first_line, block_text) for each TOP-LEVEL item —
    a `- [ ]`/`- [x]` line at column 0. block_text runs until the next
    top-level item or a heading, so a Model tag on a wrapped second line
    of the same item still counts."""
    lines = text.splitlines()
    items: list[tuple[int, str, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if TOP_LEVEL_ANY_RE.match(line):
            start = i
            block = [line]
            i += 1
            while i < len(lines) and not TOP_LEVEL_ANY_RE.match(lines[i]) and not lines[i].startswith("#"):
                block.append(lines[i])
                i += 1
            items.append((start + 1, line, "\n".join(block)))
        else:
            i += 1
    return items


def _check_item(line_no: int, first_line: str, block: str) -> str | None:
    m = MODEL_TAG_RE.search(block)
    if not m:
        return f"line {line_no}: no **(Model: <tier>)** tag — {first_line.strip()[:70]}..."
    tokens = re.split(r"[^a-zA-Z]+", m.group(1).lower())
    if not any(t in ALLOWED_MODEL_PINS for t in tokens if t):
        return (
            f"line {line_no}: Model tag {m.group(1)!r} has no recognized tier "
            f"— use one of {sorted(ALLOWED_MODEL_PINS)}"
        )
    return None


def main() -> int:
    if not TODO_PATH.is_file():
        print(f"⚠️  Skipping — {TODO_PATH} not found")
        return 0

    text = TODO_PATH.read_text(encoding="utf-8")
    items = [(n, first, block) for n, first, block in _split_items(text) if TOP_LEVEL_OPEN_RE.match(first)]

    if not items:
        print(f"⚠️  Skipping — no open top-level items in {TODO_PATH}")
        return 0

    print("=" * 60)
    print(f"todo-model-tier eval — {len(items)} open top-level items")
    print("=" * 60)

    failed = 0
    for line_no, first_line, block in items:
        issue = _check_item(line_no, first_line, block)
        if issue:
            failed += 1
            print(f"  ✗ {issue}")
        else:
            print(f"  ✓ line {line_no}: {first_line.strip()[:70]}...")

    print("=" * 60)
    if failed:
        print(f"FAILED: {failed} open TODO item(s) missing a valid model-tier tag")
        print("Reference: .github/prompts/tackle-todo-item.md and docs/routing-guide.md.")
        return 1
    print(f"PASSED: all {len(items)} open top-level items carry a model-tier tag")
    return 0


if __name__ == "__main__":
    sys.exit(main())

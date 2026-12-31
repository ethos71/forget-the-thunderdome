#!/usr/bin/env python3
"""Universal eval — the startup context floor stays small.

Everything Claude Code loads before the first message is re-read, as cache
reads, on EVERY call of the session. Measured over 30 days (2026-11-22 →
2026-12-22): cache reads were 66% of session cost, output 8%. The bot with
a 240 KB CLAUDE.md (~60K tokens) started each session at a ~124K-token
median before doing any work. Shrinking what auto-loads is the single
biggest lever on the bill, and nothing stops it creeping back up — so this
eval does.

Checks, against the real files (never exit-code-only):
  - FAIL when the auto-loaded instruction files — CLAUDE.md, CLAUDE.local.md,
    .claude/CLAUDE.md, plus every file they @-import (followed recursively,
    as Claude Code does) — total more than BUDGET_BYTES. Each file and its
    size is printed so the offender is obvious.
  - WARN (no fail) for .mcp.json servers that mostly duplicate Claude Code's
    built-in tools: every server's tool definitions ride along on every call.

The fix for a FAIL is to move reference material out of CLAUDE.md into
docs/ and leave a one-line pointer: rules stay, lookups move. Raising the
budget is not the fix (same rule as skill shape: never soften to ship).
"""

# fmt: off
# ^ Deliberate, and load-bearing. This file is vendored into consumer repos and
#   hash-pinned in MANIFEST.sha256, so a consumer's own formatter rewriting it
#   breaks test_toolkit_smoke's freshness check on the very commit that installs
#   it. No single formatting is stable across configs, so the file opts out of
#   formatting entirely.


import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

# ~10K tokens at ~4 bytes/token. Target is ~25 KB; 40 KB is the hard line.
BUDGET_BYTES = 40_000
TARGET_BYTES = 25_000

# Instruction files Claude Code auto-loads from the project.
ENTRY_FILES = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")

# Claude Code follows @-imports up to 5 hops deep.
MAX_IMPORT_DEPTH = 5

# MCP servers whose job Claude Code's built-ins already do
# (WebFetch, Read/Write/Glob/Grep, memory files, extended thinking).
BUILTIN_DUPLICATES = {
    "fetch": "WebFetch",
    "filesystem": "Read/Write/Edit/Glob/Grep",
    "memory": "CLAUDE.md + docs/robots/MEMORY.md",
    "sequential-thinking": "the model's own thinking",
}

# `@path` not preceded by a word char or backtick; code fences are stripped first.
IMPORT_RE = re.compile(r"(?<![\w`])@((?:~/|\.{1,2}/|/)?[\w./-]+)")
FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def _imports(path: Path) -> list[Path]:
    """Existing files @-imported by `path` (code blocks and spans ignored)."""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    text = INLINE_CODE_RE.sub("", FENCE_RE.sub("", text))
    found = []
    for m in IMPORT_RE.finditer(text):
        ref = m.group(1).rstrip(".")
        target = Path(ref).expanduser() if ref.startswith(("~", "/")) else path.parent / ref
        if target.is_file():
            found.append(target.resolve())
    return found


def loaded_files() -> list[tuple[Path, int]]:
    """Every auto-loaded instruction file with its size, imports followed."""
    seen: dict[Path, int] = {}
    frontier = [(PROJECT_ROOT / e).resolve() for e in ENTRY_FILES if (PROJECT_ROOT / e).is_file()]
    for depth in range(MAX_IMPORT_DEPTH + 1):
        nxt = []
        for p in frontier:
            if p in seen:
                continue
            seen[p] = p.stat().st_size
            if depth < MAX_IMPORT_DEPTH:
                nxt.extend(_imports(p))
        frontier = nxt
    return list(seen.items())


def mcp_duplicates() -> list[str]:
    cfg = PROJECT_ROOT / ".mcp.json"
    if not cfg.is_file():
        return []
    try:
        servers = json.loads(cfg.read_text(encoding="utf-8")).get("mcpServers", {})
    except (OSError, ValueError):
        return []
    return [f"{s} (built-in: {BUILTIN_DUPLICATES[s]})" for s in servers if s in BUILTIN_DUPLICATES]


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(PROJECT_ROOT))
    except ValueError:
        return p.name  # outside the repo (e.g. ~/ import): never print a local path


def main() -> int:
    print("=" * 60)
    print("context-floor eval — auto-loaded instructions stay small")
    print("=" * 60)
    files = loaded_files()
    if not files:
        print("  ✓ no CLAUDE.md — nothing auto-loads")
        print("=" * 60)
        print("PASSED: context floor clean")
        return 0
    total = 0
    for p, size in files:
        total += size
        print(f"    {size:>8,} B  {_rel(p)}")
    print(f"    {total:>8,} B  total (~{total // 4:,} tokens; budget {BUDGET_BYTES:,} B, target {TARGET_BYTES:,} B)")
    for d in mcp_duplicates():
        print(f"  ⚠ .mcp.json server duplicates a built-in: {d}")
    print("=" * 60)
    if total > BUDGET_BYTES:
        print(f"FAILED: auto-loaded instructions are {total:,} B, over the {BUDGET_BYTES:,} B budget.")
        print("        Every byte is re-read on every call. Move reference material")
        print("        (tables, histories, how-tos) into docs/ and leave one-line pointers.")
        return 1
    note = "" if total <= TARGET_BYTES else f" (over the {TARGET_BYTES:,} B target)"
    print(f"PASSED: context floor {total:,} B{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

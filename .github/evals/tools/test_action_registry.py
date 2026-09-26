#!/usr/bin/env python3
"""Eval — the `kind: action` discovery layer agrees with the code it describes.

ACTIONS-PROMPTS-UNIFY (TODO.md) unified DISCOVERY, not execution: a prompt is
natural language a session reads, an action is a `dom` subcommand or MCP tool it
invokes, and `dom prompt` lists both. The action half has no authored files on
purpose — `dom-actions.py` derives it from `.github/commands/dom`'s own header
and `agent_tools.py`'s tool signatures, precisely so a registry can't drift from
the code the way a hand-written `.github/actions/*.md` set would.

That design decision is exactly what needs a gate. Nothing else pins the
`# dom <invoke> :: <description>` header format, so an ordinary edit to dom's
header — reflowing a line, dropping the `::` — silently empties the action
listing, and `dom prompt` gets quieter rather than louder. The failure mode is
invisible: a capability stops being discoverable while every command still works.

What this checks, all against real parsed output (never an exit code alone):

1. `dom-actions.py` still produces well-formed rows: name, invoke, description,
   all non-empty.
2. **Registry vs. dispatcher, both directions.** Every subcommand the `dom`
   script actually dispatches is discoverable in the header, and every header
   entry maps to a real dispatcher branch. A command added to the code but not
   the header is undiscoverable; one left in the header after its code is gone
   is a documented dead end.
3. `dom prompt <action>` resolves a real action to `kind:` / `description:` /
   `invoke:`, with the description matching what the registry reports.
4. The MCP tools are discovered with non-empty descriptions when
   `agent_tools.py` is present.

Skip-safe: a consumer without `dom-actions.py` (pre-v2026.08.31.1) or without
the `dom` command skips cleanly, same posture as the other tools/ evals.
"""

# fmt: off
# ^ Not manifest-pinned, but vendored into consumer repos all the same — the
#   same formatter-rewrite that broke test_toolkit_smoke's freshness check
#   (a consumer, 2026-08-31) would churn this file on every dom update.

import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DOM_CMD = PROJECT_ROOT / ".github" / "commands" / "dom"
ACTIONS_PY = PROJECT_ROOT / ".github" / "commands" / "dom-actions.py"
AGENT_TOOLS = PROJECT_ROOT / ".github" / "mcp" / "tools" / "agent_tools.py"
MCP_TOOLS = ("delegate_task", "ask_local", "get_context")

# Outer `case` labels in the dom script: exactly two spaces of indent, then the
# alternatives. Nested option parsing sits deeper and is skipped by the indent.
CASE_LABEL = re.compile(r"^ {2}([A-Za-z*][^)]*)\)")


def _registry() -> tuple[list[tuple[str, str, str]], list[str]]:
    """Rows from dom-actions.py, plus any malformed-row complaints."""
    result = subprocess.run(
        [sys.executable, str(ACTIONS_PY), str(PROJECT_ROOT)],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        return [], [f"dom-actions.py exited {result.returncode}: {result.stderr.strip()[:200]}"]

    rows, issues = [], []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            issues.append(f"row is not name<TAB>invoke<TAB>description: {line!r}")
            continue
        name, invoke, desc = (p.strip() for p in parts)
        if not (name and invoke and desc):
            issues.append(f"row has an empty field: {line!r}")
            continue
        rows.append((name, invoke, desc))
    if not rows and not issues:
        issues.append(
            "dom-actions.py listed NOTHING — the `# dom <invoke> :: <description>` "
            "header block in .github/commands/dom no longer parses"
        )
    return rows, issues


def _dispatcher_subcommands() -> list[set[str]]:
    """One set of aliases per dispatcher branch (flags and the default dropped)."""
    branches = []
    for line in DOM_CMD.read_text(encoding="utf-8").splitlines():
        m = CASE_LABEL.match(line)
        if not m:
            continue
        alts = {a.strip() for a in m.group(1).split("|")}
        alts = {a for a in alts if a and not a.startswith("-") and a != "*"}
        if alts:
            branches.append(alts)
    return branches


def check_registry_shape(rows, issues) -> list[str]:
    return list(issues)


def check_registry_matches_dispatcher(rows) -> list[str]:
    """Both directions — undiscoverable commands AND documented dead ends."""
    if not rows:
        return []  # already reported by the shape check; don't double-count
    listed = {name for name, _, _ in rows}
    branches = _dispatcher_subcommands()
    if not branches:
        return ["no dispatcher branches found in .github/commands/dom — did its `case` change shape?"]

    problems = []
    for alts in branches:
        if not (alts & listed):
            problems.append(
                f"`dom {sorted(alts)[0]}` is dispatched but appears in no header entry — "
                "it will never show up in `dom prompt`"
            )
    dispatched = set().union(*branches)
    for name in sorted(listed - dispatched):
        if name in MCP_TOOLS:
            continue  # MCP tools are not dom subcommands
        problems.append(
            f"header advertises `dom {name}` but the script dispatches no such "
            "subcommand — a documented dead end"
        )
    return problems


def check_prompt_lookup(rows) -> list[str]:
    """`dom prompt <action>` prints the action's card, not a prompt body."""
    subcommands = [(n, i, d) for n, i, d in rows if n not in MCP_TOOLS]
    if not subcommands:
        return []
    prompt_files = {p.stem for p in (PROJECT_ROOT / ".github" / "prompts").glob("*.md")}
    pick = next(((n, i, d) for n, i, d in subcommands if n not in prompt_files), None)
    if pick is None:
        return []  # every action name is shadowed by a prompt file; nothing to assert
    name, invoke, desc = pick

    result = subprocess.run(
        [str(DOM_CMD), "prompt", name],
        capture_output=True, text=True, timeout=30, cwd=str(PROJECT_ROOT),
    )
    out = result.stdout
    problems = []
    if result.returncode != 0:
        problems.append(f"`dom prompt {name}` exited {result.returncode}: {result.stderr.strip()[:160]}")
    for want in ("kind: action", "description:", "invoke:"):
        if want not in out:
            problems.append(f"`dom prompt {name}` output has no {want!r} line; got: {out.strip()[:160]!r}")
    if desc not in out:
        problems.append(
            f"`dom prompt {name}` description disagrees with the registry — "
            f"registry says {desc[:60]!r}"
        )
    if invoke not in out:
        problems.append(f"`dom prompt {name}` does not print the invoke syntax {invoke[:60]!r}")
    return problems


def check_mcp_tools(rows) -> list[str]:
    if not AGENT_TOOLS.is_file():
        return []
    found = {name: desc for name, _, desc in rows if name in MCP_TOOLS}
    return [
        f"MCP tool {t} is not discoverable via dom-actions.py (its docstring's first "
        "line is the description — is it missing?)"
        for t in MCP_TOOLS
        if not found.get(t)
    ]


def main() -> int:
    print("=" * 64)
    print("action-registry eval — dom prompt's action half matches the code")
    print("=" * 64)

    if not ACTIONS_PY.is_file() or not DOM_CMD.is_file():
        print("  dom-actions.py / dom command not installed — skipping")
        print("=" * 64)
        return 0

    rows, shape_issues = _registry()
    print(f"  registry: {len(rows)} action(s) discovered")

    failed = False
    for label, problems in (
        ("registry rows are well-formed", check_registry_shape(rows, shape_issues)),
        ("registry matches the dispatcher (both directions)", check_registry_matches_dispatcher(rows)),
        ("`dom prompt <action>` resolves to the action's card", check_prompt_lookup(rows)),
        ("MCP tools discoverable with descriptions", check_mcp_tools(rows)),
    ):
        if problems:
            failed = True
            print(f"  ✗ {label}: {len(problems)} issue(s)")
            for p in problems:
                print(f"      → {p}")
        else:
            print(f"  ✓ {label}")

    print("=" * 64)
    if failed:
        print("FAILED: a capability is undiscoverable or misdescribed.")
        print("Fix site: the `# dom <invoke> :: <description>` header in "
              ".github/commands/dom, or the dispatcher that drifted from it.")
        return 1
    print(f"PASSED: all {len(rows)} actions discoverable and consistent with the code")
    return 0


if __name__ == "__main__":
    sys.exit(main())

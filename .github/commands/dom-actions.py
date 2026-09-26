#!/usr/bin/env python3
"""dom-actions.py — list `kind: action` capabilities for `dom prompt`.

Prints one TSV line per action: name<TAB>invoke<TAB>description. Two
sources, per TODO.md's ACTIONS-PROMPTS-UNIFY (2026-08-31) — deliberately
NOT hand-authored .md files, that would recreate the registry-vs-code
drift gen_manifest.py exists to prevent for evals:

1. `.github/commands/dom`'s own header comment — one line per subcommand,
   `^#\\s+dom\\s+(\\S.*?)\\s+::\\s+(.+)$`. This script re-derives the same
   regex `dom help` and the README document, rather than importing it from
   anywhere, since it's a 2-line pattern, not worth a shared-module split.
2. `agent_tools.py`'s 3 MCP tools (`delegate_task`, `ask_local`,
   `get_context`) — static AST parse, NOT an import. Importing would
   execute module-level code and require optional deps (e.g. `openai`)
   that a bare `dom prompt` listing has no business depending on.

Stdlib only, by design — this runs on every `dom prompt` call with no
arguments, so it must never be the reason that command fails.
"""

import ast
import re
import sys
from pathlib import Path

ACTION_LINE = re.compile(r"^#\s+dom\s+(\S.*?)\s+::\s+(.+)$")
MCP_TOOLS = ("delegate_task", "ask_local", "get_context")


def _dom_header_actions(dom_cmd: Path) -> list[tuple[str, str, str]]:
    if not dom_cmd.is_file():
        return []
    out = []
    for line in dom_cmd.read_text(encoding="utf-8").splitlines():
        m = ACTION_LINE.match(line)
        if not m:
            continue
        invoke, desc = m.group(1), m.group(2)
        name = invoke.split()[0]
        out.append((name, f"dom {invoke}", desc))
    return out


def _mcp_tool_actions(agent_tools: Path) -> list[tuple[str, str, str]]:
    if not agent_tools.is_file():
        return []
    tree = ast.parse(agent_tools.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.FunctionDef) and node.name in MCP_TOOLS):
            continue
        args = node.args.args
        defaults = [None] * (len(args) - len(node.args.defaults)) + list(node.args.defaults)
        sig_parts = [a.arg if d is None else f"{a.arg}={ast.unparse(d)}" for a, d in zip(args, defaults)]
        invoke = f"MCP tool: {node.name}({', '.join(sig_parts)})"
        doc = ast.get_docstring(node) or ""
        desc = doc.strip().splitlines()[0] if doc.strip() else ""
        out.append((node.name, invoke, desc))
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: dom-actions.py <repo-root>", file=sys.stderr)
        return 1
    root = Path(sys.argv[1])
    actions = _dom_header_actions(root / ".github" / "commands" / "dom") + _mcp_tool_actions(
        root / ".github" / "mcp" / "tools" / "agent_tools.py"
    )
    for name, invoke, desc in actions:
        print(f"{name}\t{invoke}\t{desc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

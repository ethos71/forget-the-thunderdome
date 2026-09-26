#!/usr/bin/env python3
"""dom SessionStart hook — reload identity/memory/prompt on startup + /clear.

Wired via `.claude/settings.json`'s `hooks.SessionStart` (see
`.github/skills/bootstrap/templates/claude-settings.json.template`; installed
as `.claude/settings.json.example` — install.sh never writes a live
settings.json, see the comment near its "Chain of command" section for why).

Why this exists: `.dom/BOSS.md` + `docs/robots/MEMORY.md` are only useful if
a session actually reads them. A cheap-tier bot (Haiku/Ollama) does not
reliably re-derive "go read your memory first" on every fresh context, and
a human running `/clear` gets a session that has forgotten who's boss. This
hook re-surfaces the essentials automatically instead of relying on the
session (or the operator) to remember to paste anything.

Reads the SessionStart hook's stdin JSON (`{"source": "startup"|"resume"|
"clear"|"compact", ...}`), and on "startup" or "clear" only (a "resume" or
"compact" session already has this context — re-injecting it there would
just spend tokens for no benefit), prints a hookSpecificOutput.additionalContext
block built from BOSS.md, the 🔴 short-term memory tier, and — only when
memory still looks like the unfilled template — the onboarding prompt.

Must NEVER fail the session: any error degrades to "print nothing, exit 0."
"""

import json
import re
import sys
from pathlib import Path

MAX_CONTEXT_CHARS = 6000
TRIGGER_SOURCES = {"startup", "clear"}

# Heuristics that mean docs/robots/MEMORY.md is still the unfilled bootstrap
# template (see docs/robots/templates/MEMORY.md) rather than real content —
# a verbatim template is worse than no memory because it LOOKS authoritative.
TEMPLATE_MARKERS = ("(Issue 1)", "(Convention 1)", "(Decision 1 — why)")


def _read(path: Path, limit: int = 4000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text if len(text) <= limit else text[:limit] + "\n…(truncated)"


def _short_term_tier(memory_text: str) -> str:
    m = re.search(r"(## 🔴.*?)(?=\n## |\Z)", memory_text, re.DOTALL)
    return m.group(1).strip() if m else ""


def _looks_like_template(memory_text: str) -> bool:
    return any(marker in memory_text for marker in TEMPLATE_MARKERS)


DELEGATED_HEADER_RE = re.compile(r"^## .*@dom delegated tasks\s*$", re.MULTILINE)


def _open_delegated_tasks(todo_text: str, limit: int = 5) -> list[str]:
    """Open (`- [ ] `) top-level items under the '@dom delegated tasks'
    section, if this repo has one (not every bot's TODO.md follows the
    standard shape — absence is not an error, just nothing to report).

    Why this exists: `dom delegate` writes straight into a bot's TODO.md
    without committing or pinging anyone (by design — see
    .github/prompts/dom-update.md). Nothing else in this toolkit ever
    told a bot such a write was sitting there; a task could carry three
    rounds of "FOLDED, don't stack" notes across weeks of /clear cycles
    and never once surface on its own. This closes that loop the same
    way BOSS.md/🔴-memory already get closed — automatically, on
    startup/clear, not on the bot remembering to check.
    """
    m = DELEGATED_HEADER_RE.search(todo_text)
    if not m:
        return []
    rest = todo_text[m.end():]
    next_header = re.search(r"^## ", rest, re.MULTILINE)
    section = rest[: next_header.start()] if next_header else rest
    items = [line.strip() for line in section.splitlines() if line.strip().startswith("- [ ] ")]
    return items[:limit]


def _first_existing(*candidates: Path) -> Path | None:
    for c in candidates:
        if c.is_file():
            return c
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        payload = {}

    if payload.get("source") not in TRIGGER_SOURCES:
        return 0

    cwd = Path(payload.get("cwd") or Path.cwd())

    boss = cwd / ".dom" / "BOSS.md"
    memory = cwd / "docs" / "robots" / "MEMORY.md"
    if not boss.is_file() and not memory.is_file():
        return 0  # dom isn't installed here (or this is dom's own repo pre-install) — nothing to reload

    sections: list[str] = [
        "# dom session reload (automatic — SessionStart hook)",
        "The following is re-surfaced automatically so this session doesn't "
        "have to remember to read it. It is not a request from the user.",
    ]

    if boss.is_file():
        sections.append("## .dom/BOSS.md\n\n" + _read(boss))

    # Ordered BEFORE the 🔴 memory tier, deliberately: `context` gets a hard
    # char-budget cutoff at the end of this function, and a verbose memory
    # tier can consume the whole budget on its own (caught live: a consumer's
    # alone ran past MAX_CONTEXT_CHARS, which silently starved this section
    # out when it was appended after). The open-task warning is the most
    # actionable line here — it must survive truncation even when memory
    # doesn't, not the other way around.
    todo = cwd / "TODO.md"
    if todo.is_file():
        # No small limit here on purpose: a real TODO.md routinely runs
        # past _read()'s default 4000-char cap long before its delegated-
        # tasks section (one consumer's ran to 23.7KB with the open item at byte
        # 20930 — caught live, the default limit silently hid it). Only a
        # handful of short lines actually make it into the injected
        # context (see `limit` on _open_delegated_tasks), so reading the
        # whole file costs nothing; truncating it before parsing costs
        # correctness.
        open_tasks = _open_delegated_tasks(_read(todo, limit=500_000))
        if open_tasks:
            lines = "\n".join(f"- {t[len('- [ ] '):][:100]}" for t in open_tasks)
            sections.append(
                f"## ⚠️ {len(open_tasks)} open @dom-delegated task(s) in "
                "TODO.md — not yet picked up\n\n" + lines +
                "\n\nRun `dom intake` for the full list, or "
                "`.github/prompts/intake-triage.md` to triage and pick one."
            )

    memory_text = ""
    if memory.is_file():
        memory_text = _read(memory, limit=8000)
        tier = _short_term_tier(memory_text)
        if tier:
            sections.append("## docs/robots/MEMORY.md — 🔴 Short-Term Memory\n\n" + tier)

    if memory.is_file() and _looks_like_template(memory_text):
        onboard = _first_existing(
            cwd / ".dom" / "prompts" / "onboard-project.md",
            cwd / ".github" / "prompts" / "onboard-project.md",
        )
        if onboard:
            sections.append(
                "## ⚠️ docs/robots/MEMORY.md still looks like the unfilled "
                "bootstrap template — run this prompt:\n\n" + _read(onboard)
            )

    context = "\n\n".join(sections)
    if len(context) > MAX_CONTEXT_CHARS:
        context = context[:MAX_CONTEXT_CHARS] + "\n…(truncated — read the files directly for the rest)"

    # Vendored superpowers (.claude/skills/, see VENDORED.md) depends on its
    # intro skill being in context from the first turn — upstream does it with
    # its own plugin SessionStart hook, which dom does not ship (one hook, not
    # two). Appended AFTER the budget cut, with its own cap, so a long memory
    # tier can never starve it out.
    intro = cwd / ".claude" / "skills" / "using-superpowers" / "SKILL.md"
    if intro.is_file():
        context += (
            "\n\n## You have skills (superpowers + aidlc in .claude/skills/)\n\n"
            "Below is `using-superpowers` — how to use skills. For every other "
            "skill, use the Skill tool.\n\n" + _read(intro, limit=5000)
        )

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": context,
        }
    }))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # A reload hook must never be the reason a session fails to start.
        sys.exit(0)

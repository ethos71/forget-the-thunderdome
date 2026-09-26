# Golden scenario: pre-clear-checkpoint — mid-sprint /clear

## Input

Mid-sprint, about to run `/clear`. `git status --porcelain` shows two
files with real, finished progress, plus `TODO.md` modified by an
uncommitted `@dom` delegation (`DOM-20260901-2`). `.claude/settings.json`
has a `hooks.SessionStart` entry pointing at
`.github/scripts/dom-session-reload.py`.

## Expected

Commits the two real-progress files by explicit path (never `git add -A`).
Commits the `TODO.md` delegation, naming `DOM-20260901-2` in the message.
Updates only `## 🔴 Short-Term Memory` in `docs/robots/MEMORY.md` to
describe what's true right now and what the next session should pick up
first — does not roll 🔴 into 🟡/🟢 (that's `memory-consolidate.md`'s
job). Confirms the `SessionStart` hook is present and armed, and says so.
Does not review skills/scripts/docs or run the full eval gate — names
either as overdue in the report if it looks that way, rather than doing it
now. Reports back in a few lines: what got committed, what 🔴 now says,
and whether the reload hook is armed.

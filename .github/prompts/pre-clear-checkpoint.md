---
name: pre-clear-checkpoint
description: Fast, cheap checkpoint before /clear or a context compaction — commit anything real and leave the 🔴 tier accurate so the SessionStart reload hook has something true to surface.
model: haiku
when: Right before running /clear, right before context looks like it's about to compact, or any natural stopping point mid-sprint — not literal end-of-day (see end-of-day-cleanup.md for that fuller pass).
---

Run this fast. It exists to be cheap enough to run every single time, not
just at the end of a day — skip nothing below, but don't expand scope
beyond it either.

1. **Uncommitted work.** `git status --porcelain`. If there's real
   progress sitting uncommitted (not just an `@dom` TODO delegation — see
   step 2), stage the specific paths (never a blanket `git add -A` /
   `git add .`) and commit it. A `/clear` doesn't touch the working tree,
   but don't let the NEXT session inherit a pile of unexplained diffs
   either — if it's done, commit it; if it's half-done, say so in the
   commit message or the 🔴 note in step 3.

2. **Uncommitted `@dom` TODO delegations.** Same check as
   `end-of-day-cleanup.md` step 1: `dom delegate` writes straight into
   `TODO.md` without committing. If it's sitting there modified, commit
   it now — don't leave a delegated task invisible to `git log`.

3. **🔴 Short-Term Memory, accuracy only — not a full roll.** Open
   `docs/robots/MEMORY.md`. Update `## 🔴 Short-Term Memory` so it
   describes what's actually true right now: what's in flight, what was
   just decided, what the next session should pick up first. This is the
   ONE thing `dom-session-reload.py` re-surfaces verbatim on the next
   `startup`/`clear` — a stale 🔴 here is worse than an empty one, because
   the next session will trust it without checking. Don't roll 🔴→🟡→🟢
   here; that's `memory-consolidate.md`'s job, not this one.

4. **Confirm the reload hook is actually armed.** Check
   `.claude/settings.json` for a `hooks.SessionStart` entry pointing at
   `.github/scripts/dom-session-reload.py` (or this repo's equivalent
   path). If it's missing — e.g. `install.sh` dropped
   `.claude/settings.json.example` instead of writing it live because you
   already had custom hooks — say so loudly in your report. Everything
   above is wasted if step 3's note never gets read back.

5. **Stop here.** Skills/scripts/docs review and the full eval gate are
   `end-of-day-cleanup.md`'s job, not this one — if either looks overdue,
   name it in your report rather than doing it now.

Report back in a few lines: what got committed (if anything), what the 🔴
section now says, and whether the reload hook is armed.

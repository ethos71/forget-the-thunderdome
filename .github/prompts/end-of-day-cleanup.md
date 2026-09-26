---
name: end-of-day-cleanup
description: Tidy skills/scripts/prompts/instructions, roll memory tiers, commit any uncommitted @dom TODO delegations, gate, commit.
model: sonnet
when: End of a work session, before context is cleared or compacted, or when @dom's --update just landed a new toolkit version.
---

Run an end-of-day cleanup pass on this repo. Do each step in order; skip a
step only if there is genuinely nothing to do, and say so rather than
silently passing over it.

1. **Uncommitted `@dom` TODO delegations.** `dom delegate` writes tasks
   straight into this repo's `TODO.md` without committing (that's by
   design — the bot commits its own TODO). Run `git status --porcelain
   TODO.md`; if it's modified, review the diff, then commit it with a
   message naming the delegated task ID(s) it adds. This is the fix for
   the fleet-wide gap where every bot carries uncommitted `@dom` writes
   indefinitely.

2. **Skills.** For each `.github/skills/<name>/`: does it still hold shape
   (`SKILL.md` + `README.md` + ≥1 file under `references/` + ≥1 under
   `scripts/`)? Are there any half-finished or dead skills to remove or
   finish? Don't invent new skills here — just tidy what exists.

3. **Scripts.** Anything under `.github/scripts/` or `bin/` that's stale,
   duplicated, or missing its executable bit?

4. **Prompts.** Check `.dom/prompts/` for anything worth promoting: has a
   pattern repeated 2-3 times that should become its own prompt file? Is
   any existing prompt's `model:` tier now wrong (e.g. a task that turned
   out to need more judgment than `haiku` gives it)?

5. **Instructions / docs.** Is `CLAUDE.md` (or this repo's equivalent)
   still accurate? Common rot: file paths that moved, a repo tree that
   drifted from reality, a "how many universal evals" count that's stale.

6. **Roll `docs/robots/MEMORY.md`.**
   - Update `## 🔴 Short-Term Memory` to reflect what actually shipped
     today — replace stale entries, don't just append.
   - If a 🔴 item is now settled/shipped and no longer active, move its
     durable lesson (if any) up into `## 🟡 Mid-Term Memory` (a
     convention or gotcha) or `## 🟢 Long-Term Memory` (an architecture
     decision or completed milestone) — don't just delete it and lose the
     "why."
   - If today surfaced a mistake that cost real time, append a row to
     this repo's Mistakes & Guardrails table — header may read `## 🛑
     Mistakes & Guardrails` (template shape: `| Date | Mistake |
     Guardrail |`) or `## 🚫 Guardrails & Nevers` (older shape: `| NEVER
     | Why |`) or another shape entirely; match whatever's already there
     rather than forcing a new column layout onto an existing table.
     `test_memory_architecture.py` only requires the 🛑/🚫 marker
     somewhere in the file, not a specific table shape — but a stale
     table with no new rows for months is a signal too.
   - Bump `**Last Updated:**` to today's date. Every time, not just when
     it feels like a big edit — a lagging header is worse than a small one
     because it makes the file look fresher than it is.

7. **Gate.** Run
   `.github/skills/eval-enforcement/scripts/check-policy.sh` (or this
   repo's equivalent path). It must exit green. If it doesn't, fix the
   failure — do not skip the gate to finish the cleanup faster.

8. **Commit.** Stage the specific paths you changed (never a blanket
   `git add -A` / `git add .` — some repos keep sensitive or large
   material untracked at the root on purpose). One commit is fine unless
   the TODO-delegation commit from step 1 should stay separate from the
   memory/cleanup commit for a clean history.

Report back a short summary: what you rolled in memory, what (if
anything) got promoted to 🟡/🟢, any new 🛑 row, and the gate result.

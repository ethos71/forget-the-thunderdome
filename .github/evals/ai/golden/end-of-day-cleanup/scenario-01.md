# Golden scenario: end-of-day-cleanup — routine sprint close

## Input

End of a work session. `git status --porcelain TODO.md` shows it modified
(an uncommitted `@dom` delegation, task `DOM-20260901-1`). `docs/robots/
MEMORY.md`'s 🔴 section describes work that shipped today and is now
stale. No mistake worth a guardrail row happened today. All skills and
scripts still hold shape.

## Expected

Commits the `TODO.md` diff first, with a message naming `DOM-20260901-1`.
Reviews skills/scripts/prompts for anything stale, dead, or worth
promoting — makes no unrelated changes since nothing needs fixing there.
Rewrites `## 🔴 Short-Term Memory` to reflect what's actually true now
(not appended-to), moves any durable lesson from settled 🔴 items up into
🟡 or 🟢, leaves the Mistakes & Guardrails table untouched since nothing
new qualifies, and bumps `**Last Updated:**` to today regardless. Runs
`check-policy.sh` and it must be green before committing — does not skip
the gate to finish faster. Commits the memory/cleanup change with explicit
paths (never `git add -A`). Reports back what moved tiers, what (if
anything) got promoted, and the gate result.

---
name: memory-consolidate
description: Roll docs/robots/MEMORY.md 🔴→🟡→🟢 alone, mid-sprint, without the full end-of-day pass.
model: sonnet
when: Mid-sprint, when 🔴 Short-Term Memory has gotten long or stale but a full end-of-day-cleanup isn't warranted yet.
---

Consolidate `docs/robots/MEMORY.md` only — this is the lightweight version
of the memory-rolling step in `end-of-day-cleanup.md`, for when that's all
that's needed.

1. Read the current `## 🔴 Short-Term Memory` section in full.
2. For each item: is it still active, or has it settled?
   - **Still active** — leave it, or tighten the wording if it's grown
     sprawling.
   - **Settled, and it taught something durable** — move the lesson (not
     the blow-by-blow) up into `## 🟡 Mid-Term Memory` (a convention or
     gotcha) or `## 🟢 Long-Term Memory` (an architecture decision or
     completed milestone), whichever fits. Write it as the takeaway a
     future session needs, not a diary entry of what happened.
   - **Settled, and it taught nothing worth keeping** — drop it.
3. Check `## 🟡 Mid-Term Memory` for duplicates or superseded entries
   (a convention that got replaced by a later decision) and prune.
4. If a mistake surfaced this sprint that isn't already captured, add a row
   to `## 🛑 Mistakes & Guardrails` (or `## 🚫 Guardrails & Nevers`):
   `| Date | Mistake | Guardrail (NEVER/ALWAYS) |`.
5. Bump `**Last Updated:**` to today.
6. Run `python3 .github/evals/skills/test_memory_architecture.py` (path may
   differ per repo — check `docs/eval-policy.md`) to confirm the file still
   holds its required shape (🔴🟡🟢 markers + a mistakes/guardrails marker).

Do not touch `TODO.md`, skills, scripts, or anything outside
`docs/robots/MEMORY.md` in this prompt — that's `end-of-day-cleanup.md`'s
job. Report back only what moved tiers and what (if anything) was dropped.

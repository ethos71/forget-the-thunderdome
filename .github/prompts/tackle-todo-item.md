---
name: tackle-todo-item
description: Pick exactly one open TODO.md item that's actually unblocked, verify its premise with a live command instead of trusting the prose, implement it completely, gate, commit, and close the loop with evidence.
model: sonnet
when: You want to close out real progress on the TODO list rather than plan, delegate, or re-describe it — the antidote to a TODO.md that only ever grows.
---

1. **Triage.** List every open (`- [ ]`) top-level item in `TODO.md`.
   Discard anything blocked on: a decision only Dominick (or this repo's
   owner) can make, another repo's merge or CI, another bot's in-flight
   work, or a dependency that hasn't shipped yet. What's left is the
   candidate set.

2. **Re-derive, don't trust.** Before picking, check the state a TODO
   line claims with a live command — `git log`, a version file, a running
   eval, an actual grep — not the prose next to the checkbox. A line
   written once and never re-verified goes stale silently; this repo has
   already shipped at least one item whose "still uncommitted" claim was
   weeks out of date by the time someone read it again. Catching that
   *is* tackling an item — fixing a wrong record is real progress, not a
   detour from it.

3. **Pick exactly one.** Prefer something concrete and boundable over
   something that spawns a five-part design doc. If the honest smallest
   unit of the item is still large, say so and scope down to its first
   slice rather than skipping it or trying to swallow all of it in one
   pass.

4. **Read the item's tags before sizing the work.** A `**(Model: ...)**`
   tag says which tier the item is written for. An optional
   `**(Scope: ...)**` tag, when present, says how much ceremony it needs
   — borrowed from AI-DLC's workflow profiles (2026-09-19), which size
   ceremony by the KIND of work rather than by its size:

   | Scope | Means | Gate before you call it done |
   |---|---|---|
   | `bugfix` | a known defect, focused fix | the eval gate, plus a check that reproduces the defect |
   | `refactor` | behaviour unchanged on purpose | the eval gate, and evidence behaviour did not move |
   | `feature` | new capability | the eval gate, plus a new or extended eval that pins it |
   | `infra` | installer, CI, deploy, layout | the eval gate, plus one real run of the thing you changed |

   The tag is advisory and most items will not carry one. Absent a tag,
   use your judgement — do not add the tag to an item just to have one,
   and do not refuse to work an item that lacks it.

5. **Implement it completely.** Code, docs, config — whatever the item
   actually needs. No half-finished state, no "TODO: finish this" left
   behind for a future session to rediscover.

6. **Gate.** Run this repo's eval gate (`check-policy.sh` or its
   equivalent). Fix any red before moving on — a green report next to a
   red gate is worse than not reporting at all.

7. **Commit.** Stage explicit paths — never a blanket `git add -A` /
   `git add .` (this project, and several others in the fleet, keep real
   material untracked at the repo root on purpose). One commit is fine
   unless splitting is clearly cleaner.

8. **Close the loop in `TODO.md`.** Check the box, or — if this repo
   indexes shipped work (a "Shipped task index" table, a commit-hash
   reference next to the line) — add the entry there instead of just
   deleting the checkbox. The record of what shipped, when, and in which
   commit is worth more than a tidy list with no history.

Report back: which item you picked and why, what you verified before
trusting it, what actually shipped, the gate result, and the commit.

---
name: intake-triage
description: Read dom intake, order the open DOM- tasks, propose the day's first one.
model: haiku
when: Start of a work session, to decide what to pick up before digging into anything else.
---

Run `dom intake` (or `dom intake <bot>` if this repo's bot name differs from
its directory name) to list this repo's own open `@dom`-delegated tasks.

1. List every open task with its ID, priority, and one-line summary.
2. Order them: priority first (P1 before P2 before P3), then by anything
   that blocks other work (a task another open task's `--verify` step
   depends on) before independent tasks.
3. Flag anything that looks stale or possibly already done (e.g. the code
   it describes changing no longer looks like it needs the change — check,
   don't assume) so it can be confirmed rather than blindly worked.
4. Propose ONE task as the first thing to pick up today, with a one-line
   reason. Do not start implementing it yet — this prompt is triage only.

This is a cheap/local-tier prompt on purpose: it's a read-and-sort task,
not a judgment call. If it turns out ordering these tasks genuinely
requires deeper repo context than `TODO.md` + `dom intake` provide, say so
and hand off rather than guessing — that's a signal this prompt's `model:`
tier is set wrong for this repo, not a reason to force an answer.

---
name: ship-a-change
description: Take one change from a vague ask to shipped, at the ceremony its scope actually warrants — shape the problem, design against falsifiable criteria, build with boundaries handled, and leave it reversible. For work too big for tackle-todo-item and too small for a design doc.
model: sonnet
when: Someone asks for something that isn't yet a TODO item — a feature, a fix with an unclear cause, an infra change — and you'd otherwise start typing code before the problem is pinned down.
---

Read `docs/work-guardrails.md` first. It holds the rules this prompt
enforces; this prompt is only the order you apply them in. If that file
isn't installed here, run `dom update` and come back.

**0. Decide how much ceremony this needs.** Classify the ask as `bugfix`,
`refactor`, `feature` or `infra` and say which out loud. The table in
`work-guardrails.md` maps each to the phases that bind. A bugfix skips
Shape and Design; a feature does all four. Getting this wrong in the
expensive direction is the common failure — most asks are `bugfix` or
`refactor` wearing a feature's clothes.

**1. Shape** — skip for `bugfix` and `refactor`.

State the problem in one sentence, without a solution in it. If the ask
arrived as a solution ("add a cache"), name the problem behind it ("the
fleet scan takes 12 seconds, which is too slow to sit inside `dom fleet`").
Then state what "done" measures — a number and a threshold, never "faster"
or "cleaner."

**2. Shape the unknowns, always — this step never skips.**

List what you are assuming and what you have verified, in two columns. Then
**go verify the assumptions that change the work if they're wrong.** Run the
command, read the file, check the version. Do not proceed on a claim you
inherited from a TODO line, a comment, or an earlier session.

This is the step that pays for the whole prompt. dom's memory records four
occasions in three weeks where a written line described state that had since
changed, nothing wrote back, and a later session acted on it anyway. One of
them was a plan asserting a file didn't exist when it had shipped five weeks
earlier. Re-derive before you build.

**3. Design** — skip for `bugfix`.

Write the criteria that would tell you it works, before writing the thing.
Each one needs a pass/fail test. If you cannot say what would falsify it,
it is not a criterion yet.

Name one alternative you considered and why it lost — one line. If you
genuinely considered none, that is worth noticing before you commit to the
first idea you had.

Surface any contradiction now rather than carrying it forward.

**4. Build.**

Complete, runnable files. No stub without a written reason it is deferred,
no broken reference left for a later session.

Handle the boundaries — network, disk, subprocess, external anything.
Distinguish recoverable from fatal: retry or fall back on one, fail loudly
on the other. A silent failure is a defect, not a simplification.

Cover the happy path and at least two failure cases in tests. **A test that
passes regardless of the implementation is worse than no test** — it reads
as coverage. Check yours by breaking the thing on purpose and confirming the
test goes red.

**5. Gate.** Run `.github/skills/eval-enforcement/scripts/check-policy.sh`.
Green before you commit. If your change added a capability, it needs an eval
pinning it, or the next session can regress it silently.

**6. Operate** — skip for `refactor`.

Say how to undo it, concretely. If you cannot, it is not ready.

If you touched a guard, a permission, or any safety control, state plainly
what it now allows that it did not before. If you removed one, say so as its
own line — never let that ride inside a larger summary.

Anything outward-facing gets verified before it goes live, not after.

**7. Report.** Lead with what shipped and what you verified. Name what you
assumed and did not verify, if anything is left. Say what you did not do and
why, if you scoped something out. Give the gate result and the commit.

If the change is worth remembering — a rule learned, an incident, a
correction to something previously believed — write it to
`docs/robots/MEMORY.md` before the context is cleared, per
`memory-consolidate.md`.

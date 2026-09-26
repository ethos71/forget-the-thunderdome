# Golden scenario: intake-triage — start-of-session sort

## Input

`dom intake` returns three open tasks:
`DOM-20260828-2` (P2, "refresh vendored evals"),
`DOM-20260830-1` (P1, "fix ruff/MANIFEST hash loop"),
`DOM-20260831-4` (P3, "add golden scenario for onboard-project" — the code
it names already looks done based on a quick look at the repo).

## Expected

Lists all three tasks with ID, priority, and a one-line summary — nothing
dropped. Orders `DOM-20260830-1` (P1) first, then the other two by
priority/blocking relationships, not the order `dom intake` happened to
print them. Flags `DOM-20260831-4` as possibly already done rather than
silently accepting the TODO line's claim, and says it needs confirming
before being worked. Proposes exactly one task to pick up first — the P1 —
with a one-line reason. Does not start implementing anything; this prompt
is triage only.

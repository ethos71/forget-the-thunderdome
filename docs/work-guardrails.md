# Work Guardrails

Rules about **the work itself** — not about dom's own shape.

Everything else in this repo governs the toolkit: `eval-policy.md` is the
ship contract, `docs/robots/MEMORY.md` holds conventions and nevers,
`routing-guide.md` picks the model tier. None of them say anything about
whether a requirement is testable, whether a deploy can be rolled back, or
whether an error is allowed to fail silently. This file does.

## Where these came from

Adapted 2026-09-20 from the phase guardrails in
[awslabs/aidlc-workflows](https://github.com/awslabs/aidlc-workflows) —
the **methodology only**. Its engine was reviewed on 2026-09-19 and
rejected for this fleet: 18 hook entries firing on every tool call through
a Bun runtime that is not installed here, and a forced Bedrock environment
with no AWS account behind it. On 2026-09-20 an install of that engine took
a bot down and silently disarmed its 12TB I/O guard for two hours. See
the 🚫 entry in `docs/robots/MEMORY.md`.

The rules below are pure markdown. They cost nothing at runtime, need no
runtime at all, and ship to every bot as ordinary installed content.

Several arrived independently in both projects, which is the main reason to
trust them. "Do not generate tests that always pass regardless of
implementation" is AI-DLC's wording for dom's own **never accept
exit-code-only evidence**. Those overlaps are kept and cross-referenced
rather than deduplicated, because two projects reaching the same rule from
different directions is evidence, not redundancy.

## How much of this applies

Scale the ceremony to the kind of work, using the same `(Scope: …)`
vocabulary `tackle-todo-item.md` reads:

| Scope | Shape | Design | Build | Operate |
|---|:--:|:--:|:--:|:--:|
| `bugfix` | — | — | ✓ | ✓ |
| `refactor` | — | ✓ | ✓ | — |
| `feature` | ✓ | ✓ | ✓ | ✓ |
| `infra` | — | ✓ | ✓ | ✓ |

A dash is not permission to skip thinking. It means that phase's rules
rarely bind for that kind of work, and if one does bind you follow it.

---

## Shape — is this the right problem?

- Define the problem before proposing a solution. A request that arrives as
  a solution still has a problem behind it; name it.
- Keep implementation detail out. No architecture, no stack, no file paths.
- **Label every uncertain claim as an assumption, out loud.** Never present
  speculation as fact.
- Success has to be measurable. "Faster" is not a criterion; "the full scan
  drops under two seconds" is.

> 🔴 **The failure this exists to stop.** dom's memory records four
> separate occasions in three weeks where a written line described another
> repo's state, the state changed, nothing wrote back, and a later session
> acted on the stale line. **A claim about state that you did not verify in
> this session is an assumption.** Mark it as one, or go run the command.

## Design — what exactly, and how?

- Every requirement needs a pass/fail criterion. If you cannot say what
  would falsify it, it is not a requirement yet.
- Avoid ambiguous language — "fast", "easy", "user-friendly" — unless
  paired with a number.
- A decision worth writing down names at least one alternative considered
  and why it lost. One line each is enough.
- Never carry an unresolved contradiction forward. Surface it and settle it.
- Every requirement traces back to something real: a request, a measured
  number, a reproduced failure. Anything with no origin is an assumption
  wearing a requirement's clothes.

## Build — make it, completely

- **Complete, runnable files.** No partial implementations and no
  placeholder stubs, unless the stub is explicitly marked with a reason it
  is deferred.
- No unresolved imports, missing definitions, or broken references left
  behind for a later session to discover.
- **Error handling at every boundary** — network, disk, subprocess,
  database, anything external. A silent failure is a defect.
- Distinguish recoverable from fatal. Retry or fall back on the first; fail
  loudly and fast on the second.
- Tests cover the happy path and at least two failure or edge cases.
- **A test that passes regardless of the implementation is worse than no
  test**, because it reads as coverage. This is `eval-policy.md`'s
  exit-code-only rule in different words; both bind.
- Never hardcode a credential, key, or secret. Validate input at system
  boundaries.

## Operate — run it, and be able to undo it

- **Every deploy procedure documents its rollback.** If you cannot say how
  to reverse it, it is not ready.
- Anything outward-facing is verified before it goes live, not after. See
  the verify-before-live rule in `docs/robots/MEMORY.md`.
- A change to a guard, a permission, or a safety control carries an
  explicit note on what it now allows that it did not before.
- **Never remove or bypass an existing safety control as a side effect.**
  On 2026-09-20 a third-party installer overwrote one settings file and
  silently unwired a bot's 12TB I/O guard. The guard script was never
  touched; only the file that made anything call it. A guard nothing calls
  is prose.
- Quantify an availability or latency target with both a number and a
  window, or do not state one.
- Every new moving part gets at least one health signal and one error
  signal.

---

## Corrections

<!-- The self-learning loop appends here, newest last. One line per rule,
     each with the date and the incident that produced it. A rule with no
     incident behind it is a preference, and belongs in a prompt instead.

     This file is always-overwritten by install.sh, so a bot's own
     corrections belong in its docs/robots/MEMORY.md guardrails table, not
     here. Entries below are fleet-wide and dom-authored. -->

- **2026-09-20 — a false deny is worse than a missed violation, for any
  check that runs in front of every action.** dom's boss guard blocked a
  plain read of a bot's TODO on its second day, because it paired "a
  mutating verb anywhere in the command" with "a sibling path anywhere in
  the command". A missed violation costs a cleanup; a check that blocks
  real work gets switched off, and then catches nothing at all. Fail open,
  and pin the false-positive cases in the test.

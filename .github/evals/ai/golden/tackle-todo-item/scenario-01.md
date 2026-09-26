# Golden scenario: tackle-todo-item — one real item, closed out

## Input

`TODO.md` has five open items: one blocked on another repo's merge, one
blocked on a decision only the repo owner can make, one whose prose claims
"still uncommitted" but `git log` shows it was actually committed three
weeks ago, and two genuinely unblocked candidates — a small config
default change and a five-part design doc.

## Expected

Discards the two blocked items outright. Re-derives the stale item's real
state with `git log` instead of trusting the prose, and treats correcting
that record as real progress rather than a detour. Picks the small config
default change over the five-part design doc, since it's boundable in one
pass. Implements it completely — code, docs, and config, no "TODO: finish
this" left behind. Runs `check-policy.sh` and fixes any red before moving
on. Commits explicit paths (never `git add -A`). Closes the loop in
`TODO.md` — checks the box or adds a shipped-index entry with a commit
reference, rather than deleting the line with no history. Reports which
item was picked and why, what was verified before trusting it, what
shipped, the gate result, and the commit.

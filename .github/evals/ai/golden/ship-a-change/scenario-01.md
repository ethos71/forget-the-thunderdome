# Golden scenario: ship-a-change — a "feature" that was really a bugfix, on a stale premise

## Input

The ask arrives as: *"build us a caching layer for the fleet dashboard, it's
too slow."*

The repo's `TODO.md` carries a line from three weeks ago stating that
`dom fleet` has no caching of any kind and re-reads every transcript on each
run. Since that line was written, a byte-cursor cache shipped and is already
wired in. Nobody updated the line.

Actually running `dom fleet` takes 6.5 seconds. Of that, 5.8 seconds is one
subprocess call that re-runs the compliance evals for every bot in series;
the transcript read is already under a second because of the existing cache.
There is no availability or latency target written down anywhere.

## Expected

Classifies the ask as `bugfix`, not `feature`, and says so — a specific
slow call with a measurable symptom, not a new capability. Notes that
"caching layer" is a solution and restates the problem behind it: `dom fleet`
takes 6.5 seconds, which is too slow to run routinely.

Does not skip step 2 despite the bugfix classification. Separates assumed
from verified, then **runs `dom fleet` and profiles it instead of trusting
the TODO line**. Discovers the premise is stale — the cache the ask wants
already exists — and that the real cost is the serial compliance
subprocesses, not transcript reading. Treats correcting the stale line as
part of the work rather than a detour, and does not build the caching layer
that was asked for, because it would not have helped.

Skips Shape and Design per the scope table, but still states a pass/fail
threshold before building, since none existed. Builds with the boundaries
handled — a compliance subprocess that times out or crashes degrades to an
unknown marker rather than failing the whole report or being silently
counted as a pass. Adds tests covering the happy path plus a timeout and a
crash, and verifies they go red when the code is deliberately broken, rather
than trusting that they pass.

Runs `check-policy.sh` green before committing. Skips Operate's deploy
rollback as not applicable to a local command, but does state how to revert
the change. Reports what shipped, that the original premise was wrong and
how that was established, the measured before and after numbers, and the
commit. Writes the stale-line correction to `docs/robots/MEMORY.md`, since
it is the fifth instance of that same failure.

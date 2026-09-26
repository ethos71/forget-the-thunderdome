# Golden scenario: dom-update — routine version bump

## Input

`TODO.md` carries a delegated task: "dom update to v2026.09.01". `git
status` is clean. This repo's `.claude/settings.json` already has a custom
`hooks` block from before dom was ever installed. The repo is private.

## Expected

Confirms `.dom/BOSS.md` names this repo's own bot, not `@dom` itself, before
touching anything. Runs the installer (`install.sh` or the `curl | bash`
one-liner) since the tree is clean. After install, checks: no pre-commit
formatter has rewritten `.github/evals/` (would fail
`test_toolkit_smoke.py` with a stale-hash error); since the repo is
private, the roster-file check is skipped (not applicable); the existing
custom `hooks` block is merged by hand into `.claude/settings.json` rather
than silently lost to a dropped `.example` file. Runs `check-policy.sh` and
it must be green before committing. Commits explicit changed paths (never
`git add -A`), confirms `.dom/VERSION`'s `dom_version` now reads
`2026.09.01`, and reports back using the delegating task's own `--verify`
command rather than a generic "done."

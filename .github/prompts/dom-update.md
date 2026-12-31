---
name: dom-update
description: Run @dom's toolkit update (install.sh) safely — the known failure classes (a formatter rewriting vendored evals, a roster leak on a PUBLIC repo, clobbering custom hooks) and what to check for each before calling it done.
model: sonnet
when: A dom delegate task says "dom update to vX", or dom status / .dom/VERSION shows you're behind @dom's published DOM_VERSION.
---

1. **Confirm scope.** Only run this in your OWN repo. `.dom/BOSS.md`
   should name this repo's bot, not `@dom` itself — `@dom` writes tasks
   into your `TODO.md`, it never installs, branches, or commits inside
   your repo, not even to help.

2. **Check before you start.** `git status`. If the working tree is
   genuinely mid-refactor — real, wide uncommitted work, not just an
   `@dom` TODO delegation — don't hand-install on top of it. Note the
   conflict and hold until your own work lands first; that's the same
   call `@dom` has made for a bot mid-refactor rather than forcing an
   update into a dirty tree.

3. **Run the installer.** From a local `dom` clone: `./install.sh`
   pointed at this project's directory, or via the `curl | bash` one-liner
   from `dom`'s README. It's always-overwrite for dom-authored paths
   (`.github/`, the `docs/robots/` shape) and `[[ ! -f ]]`-guarded for your
   own content (`MEMORY.md`'s body, `.dom/prompts/*`, `TODO.md`) — it will
   not clobber your work.

4. **Watch for the known failure classes** (all previously hit somewhere
   in the fleet):
   - **A lint/format hook rewriting dom-vendored files.** If your
     pre-commit / CI formatter (e.g. `ruff --fix`) touches
     `.github/evals/` or `agent_tools.py`, it changes their hash and
     `test_toolkit_smoke.py` fails with "universal eval STALE." Fix it by
     excluding dom-vendored paths from your own formatter config — don't
     fight the installer, and don't re-run install to "fix" a formatter
     loop (it just restarts the loop).
   - **PUBLIC repo roster check.** If this repo is public, confirm the
     dom-repo-only roster file .github/dom-bots.json is absent after the
     install, *before* committing anything. It must never land in a public
     consumer, so it's deliberately never backtick-referenced here as a
     path that should resolve.
   - **Custom `.claude/settings.json` hooks.** If you already had a
     `hooks` block before this update, `install.sh` will NOT overwrite it
     live — it drops `.claude/settings.json.example` instead. Merge the
     entries you want from it into your real `settings.json` by hand.
     There are three, and they are separate decisions:
     `hooks.SessionStart` runs `dom-session-reload.py`; skipping it
     silently loses the `/clear`-recovery mechanism (see
     `pre-clear-checkpoint.md`) with no error telling you it's gone.
     `hooks.PreToolUse` runs `dom-boss-guard.py`, which denies writes
     into a SIBLING repo's tree (except that sibling's `TODO.md` or
     `docs/robots/MEMORY.md`) and denies shell commands that commit,
     branch, install into, or delete files there. Reads are always
     allowed, and it fails open on any error. It is inert until you wire
     it, and wiring it is your call — but it is the mechanical form of
     the rule that cost a bot a day of cleanup on 2026-07-12. If you
     already run your own `PreToolUse` hook, both entries coexist; add
     the guard alongside yours rather than replacing it.
     `hooks.UserPromptSubmit` runs `dom-context-warning.py`, which says
     once per session, past 250K tokens of context, to finish, save state
     and `/clear`. It never blocks.
   - **A new eval going red on the install commit.** Evals in
     `.github/evals/tools/` are skip-safe by design and are NOT hash-pinned
     in the manifest, so they pass whether or not you adopt the thing they
     check. If one goes red immediately after an install, that is a bug in
     the release — report it in `TODO.md`'s consumer install reports
     section rather than editing the vendored eval, which the next update
     would overwrite anyway.

5. **Gate.** `check-policy.sh` (or this repo's equivalent) must exit
   green before you commit. A version bump that ships red is worse than
   staying one version behind and saying so.

6. **Commit explicitly** (never `git add -A`) and confirm
   `.dom/VERSION`'s `dom_version` now reads the target version.

7. **Report back** using the `--verify` command the delegating task
   actually specified in `TODO.md`, not a generic "done" — new version,
   gate result, and anything from step 4 you had to handle.

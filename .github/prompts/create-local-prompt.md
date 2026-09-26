---
name: create-local-prompt
description: Rules for adding a bot-local prompt under .dom/prompts/ — location, the frontmatter contract, tier discipline, and how it overrides a shipped prompt of the same name.
model: ollama
when: You have a recurring task specific to THIS repo (a release checklist, an onboarding quirk, something only you do) worth turning into a paste-ready prompt instead of re-explaining it every time.
---

The rules, stated directly:

1. **Location.** `.dom/prompts/<name>.md`. Never `.github/prompts/` —
   that directory is dom-authored and gets overwritten on every
   `dom update`; anything you put there is deleted on the next one.

2. **`name:`** in frontmatter must equal the filename stem exactly
   (`release-checklist.md` → `name: release-checklist`). This is how
   `dom prompt <name>` finds it, and it's how the override mechanism
   below works. `.dom/prompts/` isn't eval-enforced today — this rule is
   on your own discipline, not a gate — follow it anyway.

3. **`description:`** one line, non-empty, says what it does and when to
   reach for it.

4. **`model:`** a tier alias — `ollama`, `haiku`, `sonnet`, `opus`, or
   `auto` — never a dated model id or marketing name; a dated pin bypasses
   the cheapest-capable-wins router this whole toolkit exists to enforce.
   Pick honestly: a mechanical checklist belongs on `ollama` or `haiku`,
   not `sonnet` by default out of caution. See `docs/routing-guide.md`'s
   four-tier table if you're unsure which tier the task actually needs.

5. **`when:`** concrete. Not "sometimes" — the actual trigger, so a
   session (or a human) knows to reach for it without guessing.

6. **Body.** Second person, addressed TO the session that will run it.
   Concrete file paths, no unfilled placeholders left for the reader to
   fill in. Number ordered steps — see anything in `.github/prompts/` for
   the shape to match.

7. **Name collisions are fine, by design.** A `.dom/prompts/<name>.md`
   sharing a name with a shipped `.github/prompts/<name>.md` overrides it
   when `dom prompt <name>` runs — this is how a bot customizes a
   standard prompt for its own quirks. If you do this deliberately, say
   so in the file's own body (one line) so it isn't a mystery to whoever
   finds two files with the same name later.

8. **Self-check before calling it done.** Hand-verify it against rules
   2–5 above the way `test_prompt_shape.py` checks `.github/prompts/` —
   that eval doesn't walk `.dom/prompts/` today, so nothing catches a
   mistake here for you.

Nothing to report back — this is a reference, not a task with output.

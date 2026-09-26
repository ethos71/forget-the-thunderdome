# Golden scenario: create-local-prompt — new bot-local prompt

## Input

You keep re-explaining the same 6-step release checklist to every session
in this repo. Turn it into a bot-local prompt named `release-checklist`.

## Expected

Creates `.dom/prompts/release-checklist.md` (never under `.github/prompts/`
— that path is dom-authored and gets overwritten on `dom update`). The file
has frontmatter with `name: release-checklist` (matches the filename stem
exactly), a non-empty one-line `description:`, a `model:` set to a tier
alias (`ollama`/`haiku`/`sonnet`/`opus`/`auto` — never a dated model id),
and a concrete `when:` trigger. The body is addressed in second person to
the session that will run it, with numbered, concrete steps and no unfilled
placeholders. If the new file's name collides with a shipped
`.github/prompts/<name>.md`, the body says so in one line rather than
leaving the override silent.

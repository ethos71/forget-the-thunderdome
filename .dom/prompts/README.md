# `.dom/prompts/` — bot-local prompts

Never overwritten by `dom update` (same `[[ ! -f ]]` contract as
`docs/robots/MEMORY.md`'s bootstrap) — this is where THIS repo's own
prompts live, distinct from the dom-authored standard library at
`.github/prompts/`. `dom prompt <name>` checks here first, so a prompt of
the same name here overrides the shipped one.

Add a prompt here for anything specific to this repo (a release checklist,
an onboarding quirk, a recurring task only this bot has) — the standard
library is written to apply to every bot in the fleet, this directory is
for the parts that don't generalize.

Frontmatter contract is the same as `.github/prompts/README.md`: `name:`
(== filename), `description:`, `model:` (tier alias), `when:`.
